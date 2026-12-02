"""Upstream novelty guard: a generated feature must not already exist upstream.

Two independent checks:

* **Names.** The public identifiers a feature introduces. An identifier that is
  absent at the base commit but present in the upstream branch's source means
  the feature (or a close variant) was implemented after the base commit, so
  the task would be leakable and is rejected.
* **Behaviour.** Names can change; behaviour cannot hide. The hidden
  fail_to_pass tests are run against the upstream branch's source. A feature
  upstream already implemented, under any name, passes its tests there. This
  also decides features that add no new identifiers (a new accepted value
  format, say), where the name check is inconclusive.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from taskforge import gitops
from taskforge.config import Profile
from taskforge.util import LOG, run


def upstream_ref(profile: Profile, repo: Path, *, fetch: bool = True) -> tuple[str, str | None]:
    branch = profile.repo.upstream_branch
    if fetch:
        gitops.git(repo, "fetch", "-q", "origin", branch, check=False, timeout=600)
    ref = f"origin/{branch}"
    result = gitops.git(repo, "rev-parse", "--verify", "-q", ref, check=False)
    return ref, (result.stdout.strip() or None) if result.ok else None


def novelty_check(
    profile: Profile, repo: Path, identifiers: list[str], *, fetch: bool = True
) -> dict[str, Any]:
    ref, sha = upstream_ref(profile, repo, fetch=fetch)
    paths = [profile.analysis.source_root]
    rows = []
    verdict = "novel"
    for ident in identifiers:
        at_base = gitops.grep_identifier(repo, profile.repo.base_commit, ident, paths)
        upstream = gitops.grep_identifier(repo, ref, ident, paths) if sha else []
        if at_base:
            status = "exists-at-base"  # not a new name; cannot judge novelty from it
        elif upstream:
            status = "exists-upstream"
            verdict = "exists-upstream"
        else:
            status = "novel"
        rows.append({
            "identifier": ident,
            "status": status,
            "base_hits": len(at_base),
            "upstream_hits": len(upstream),
            "upstream_examples": upstream[:3],
        })
    if rows and all(r["status"] == "exists-at-base" for r in rows):
        # Every "new" name already exists at the base commit: the feature is
        # not new (or the proposal named the wrong identifiers).
        verdict = "exists-at-base"
    elif not rows:
        verdict = "inconclusive"
    if not sha:
        LOG.warning("upstream ref %s not available; novelty check limited to the base commit", ref)
        verdict = "inconclusive" if verdict == "novel" else verdict
    return {"upstream_ref": ref, "upstream_commit": sha, "verdict": verdict, "identifiers": rows}


# ------------------------------------------------------------------ behaviour

PLUGIN_DIR = Path(__file__).resolve().parent / "templates" / "verifier"


def _outcomes(results: Path) -> tuple[dict[str, str], int]:
    """Per-test outcome from the grader plugin's JSON lines: passed only when
    every phase passed; ``error`` when setup failed (missing fixture etc.)."""
    outcomes: dict[str, str] = {}
    collect_errors = 0
    if not results.exists():
        return outcomes, collect_errors
    for line in results.read_text().splitlines():
        record = json.loads(line)
        if record.get("event") == "collect_error":
            collect_errors += 1
            continue
        if record.get("event") != "test":
            continue
        node, when, outcome = record["nodeid"], record["when"], record["outcome"]
        if outcome == "failed":
            outcomes[node] = "error" if when == "setup" else "failed"
        elif outcome == "skipped":
            outcomes.setdefault(node, "skipped")
        elif when == "call" and outcomes.get(node) not in ("failed", "error"):
            outcomes[node] = "passed"
    return outcomes, collect_errors


def behaviour_probe(
    profile: Profile,
    repo: Path,
    worktree: Path,
    python: Path,
    commit: str,
    feature_tests: dict[str, str],
    fail_to_pass: list[str],
) -> dict[str, Any]:
    """Run the hidden fail_to_pass tests against ``commit`` (the upstream head).

    The feature test files are copied into a detached worktree of ``commit``
    and run with the project's own conftest, with that worktree's source first
    on the path. Verdicts: ``exists-upstream`` when at least half of the
    fail_to_pass tests pass there, ``partial`` when some do, ``novel`` when none
    do, ``inconclusive`` when most of them cannot even run (fixtures missing).
    """
    if (worktree / ".git").exists():
        gitops.reset_worktree(worktree, commit)
    else:
        gitops.add_worktree(repo, worktree, commit)
    for rel, source in feature_tests.items():
        target = worktree / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source)
    with tempfile.TemporaryDirectory(prefix="tf-upstream-probe-") as tmp:
        ini = Path(tmp) / "pytest.ini"
        ini.write_text("[pytest]\n")  # the probe asks "does it behave so?", not "is it warning-clean?"
        results = Path(tmp) / "results.jsonl"
        env = dict(os.environ)
        env.update(
            PYTHONPATH=os.pathsep.join([*(str(worktree / p) for p in profile.local.pythonpath), str(PLUGIN_DIR)]),
            TF_RESULTS_PATH=str(results),
            TF_PER_TEST_TIMEOUT=str(profile.tests.per_test_timeout_sec),
            PYTHONDONTWRITEBYTECODE="1",
        )
        result = run(
            [str(python), "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "taskforge_results",
             "-c", str(ini), "--rootdir", str(worktree), "--confcutdir", str(worktree),
             *sorted(feature_tests)],
            cwd=worktree, env=env, timeout=profile.tests.pytest_timeout_sec,
        )
        outcomes, collect_errors = _outcomes(results)
    gitops.reset_worktree(worktree, commit)
    passed = [t for t in fail_to_pass if outcomes.get(t) == "passed"]
    errors = [t for t in fail_to_pass if outcomes.get(t) in ("error", None)]
    total = len(fail_to_pass)
    if total and len(passed) * 2 >= total:
        verdict = "exists-upstream"
    elif passed:
        verdict = "partial"
    elif not total or len(errors) * 2 > total:
        verdict = "inconclusive"
    else:
        verdict = "novel"
    return {
        "commit": commit,
        "verdict": verdict,
        "fail_to_pass": total,
        "passed_upstream": len(passed),
        "not_runnable_upstream": len(errors),
        "collect_errors": collect_errors,
        "examples": passed[:5],
        "pytest_exit": result.returncode,
    }


def combine(names: str, behaviour: dict[str, Any] | None) -> tuple[str, str]:
    """Gate status and verdict from the name check and the behaviour probe."""
    if names in ("exists-upstream", "exists-at-base"):
        return "fail", names
    if behaviour is None:
        return ("warn" if names == "inconclusive" else "pass"), names
    probe = behaviour["verdict"]
    if probe == "exists-upstream":
        return "fail", "exists-upstream (behaviour)"
    if probe == "partial":
        return "warn", "partially present upstream (behaviour)"
    if probe == "novel":
        return "pass", "novel" if names == "novel" else "novel (behaviour)"
    return ("warn" if names == "inconclusive" else "pass"), names
