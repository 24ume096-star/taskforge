"""Execution-grounded review: a model's claims about the code are tested, not trusted.

The review stage asks the model which parts of the instruction are ambiguous.
Some of its issues rest on a claim about how the unmodified repository behaves
today ("current Click treats True as palette index 1"). In the live DeepSeek run
exactly such a claim was false, and the revise stage turned it into a false
sentence in the instruction ("bool is newly rejected").

So every claim about current behaviour must come as a probe: a short snippet
whose last line is an expression, plus the claimed result. TaskForge runs each
probe on a clean worktree of the base commit and compares:

* a claim the base commit contradicts drops its issue before the instruction
  is revised (the premise is false, so the fix would be too);
* every measured result is handed to the reviser as a fact, so behaviour that
  already exists is described as existing behaviour, not as a change.
"""

from __future__ import annotations

import ast
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from taskforge.config import Profile
from taskforge.util import LOG, run

MAX_CLAIMS = 12
PROBE_TIMEOUT_SEC = 30

PROBE_RUNNER = r'''
import ast, json, sys
code = sys.stdin.read()
try:
    tree = ast.parse(code)
except SyntaxError as exc:
    print(json.dumps({"invalid": f"SyntaxError: {exc}"}))
    raise SystemExit(0)
last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
namespace = {"__name__": "__probe__"}
try:
    exec(compile(tree, "<probe>", "exec"), namespace)
    value = eval(compile(ast.Expression(last.value), "<probe>", "eval"), namespace) if last else None
    result = {"raised": None, "repr": repr(value)}
except BaseException as exc:
    result = {"raised": type(exc).__name__, "message": str(exc),
              "mro": [c.__name__ for c in type(exc).__mro__]}
print("\n" + json.dumps(result))
'''

RAISE_RE = re.compile(
    r"^\s*(?P<explicit>raises?\s+)?(?P<type>[A-Za-z_][\w.]*)\s*(?:[:(]\s*(?P<msg>.*?)\)?)?\s*$",
    re.DOTALL | re.IGNORECASE,
)
EXCEPTION_SUFFIXES = ("Error", "Exception", "Exit", "Abort", "Warning", "Interrupt", "Iteration")
PREFIX_RE = re.compile(r"^\s*(?:returns?|evaluates to|->|=>|==)\s*:?\s*", re.IGNORECASE)


def run_probe(python: Path, src_paths: list[Path], code: str, *, timeout: float = PROBE_TIMEOUT_SEC) -> dict[str, Any]:
    """Evaluate ``code`` with ``src_paths`` first on the path; never raises."""
    with tempfile.TemporaryDirectory(prefix="tf-probe-") as tmp:
        runner = Path(tmp) / "probe_runner.py"
        runner.write_text(PROBE_RUNNER)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(str(p) for p in src_paths)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        result = run([str(python), str(runner)], cwd=tmp, env=env, timeout=timeout, input=code)
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    try:
        return json.loads(lines[-1])
    except (IndexError, json.JSONDecodeError):
        return {"invalid": f"probe produced no result (exit {result.returncode}): {result.tail(5)}"}


def describe(actual: dict[str, Any]) -> str:
    if actual.get("invalid"):
        return f"(probe invalid: {actual['invalid'][:200]})"
    if actual.get("raised"):
        return f"raises {actual['raised']}: {actual.get('message', '')}"
    return f"returns {actual.get('repr')}"


def claim_holds(expect: str, actual: dict[str, Any] | None) -> bool | None:
    """True/False when the measured result confirms/contradicts the claim,
    None when the claim cannot be judged (invalid probe, unparsable claim)."""
    if not actual or actual.get("invalid"):
        return None
    expect = PREFIX_RE.sub("", expect.strip())
    raised = actual.get("raised")
    names = actual.get("mro") or ([raised] if raised else [])
    match = RAISE_RE.match(expect)
    name = match["type"].split(".")[-1] if match else ""
    # An exception claim says "raises X", names an exception class, or names
    # the class the code really raised; anything else claims a value
    # (``Foo(bar=1)`` may be a dataclass repr, not an exception).
    if match and (match["explicit"] or name.endswith(EXCEPTION_SUFFIXES) or name in names):
        if raised is None:
            return False
        if name not in names:
            return False
        message = (match["msg"] or "").strip().strip("'\"")
        if message and message not in actual.get("message", "") and actual.get("message", "") not in message:
            return False
        return True
    if raised is not None:
        return False  # a value was claimed, the code raises
    try:
        return ast.literal_eval(expect) == ast.literal_eval(actual["repr"])
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        pass
    squash = lambda text: re.sub(r"\s+", "", text).replace('"', "'")  # noqa: E731
    return True if squash(expect) == squash(actual["repr"]) else None


def ground_issues(local, profile: Profile, issues: list[dict[str, Any]]) -> tuple[list[dict], list[dict], list[dict]]:
    """Run every issue's base_claims on the base commit.

    Returns (kept issues, refuted issues, measured facts). An issue is refuted
    when any of its claims is contradicted; issues without claims are kept.
    """
    kept: list[dict] = []
    refuted: list[dict] = []
    facts: list[dict] = []
    budget = MAX_CLAIMS
    worktree = local.worktree("probe-base") if local is not None else None
    src_paths = [worktree / p for p in profile.local.pythonpath] if worktree else []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        claims = issue.get("base_claims")
        checked = []
        for claim in claims if isinstance(claims, list) else []:
            if not isinstance(claim, dict) or not str(claim.get("code", "")).strip() or budget <= 0:
                continue
            budget -= 1
            code, expect = str(claim["code"]), str(claim.get("expect", ""))
            actual = run_probe(local.venv_python, src_paths, code) if worktree else None
            holds = claim_holds(expect, actual)
            row = {"code": code, "expect": expect, "actual": describe(actual) if actual else None, "holds": holds}
            checked.append(row)
            if actual and not actual.get("invalid"):
                facts.append({"code": code, "actual": row["actual"]})
        issue = {**issue, "base_claims": checked} if checked else issue
        if any(row["holds"] is False for row in checked):
            refuted.append(issue)
            LOG.warning("review issue dropped, its claim about the base commit is false: %s",
                        [(r["code"], r["expect"], r["actual"]) for r in checked if r["holds"] is False])
        else:
            kept.append(issue)
    unique = {(f["code"], f["actual"]): f for f in facts}
    return kept, refuted, list(unique.values())


def render_facts(facts: list[dict]) -> str:
    if not facts:
        return "(no probes were run)"
    return "\n".join(f"- `{f['code'].strip()}` {f['actual']}" for f in facts)
