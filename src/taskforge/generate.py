"""Generative stages: ideate -> specify -> implement -> test -> review -> harden.

Every stage is a model call whose output is checked by a deterministic gate,
and every gate failure is fed back to the model (repair loop) a bounded number
of times. Nothing reaches ``blueprints/`` unless the full validation gauntlet
accepts it afterwards.

Two generation modes share the gates:

* ``generate_task`` uses any text model (Anthropic API, Claude Code as a text
  model, or a replayed transcript) with SEARCH/REPLACE edit blocks;
* ``generate_task_with_agent`` lets Claude Code work as an agent inside a git
  worktree (it can read the code and run the tests itself), resumed with the
  gauntlet's feedback when a gate fails.
"""

from __future__ import annotations

import json
import re
import string
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from taskforge import analysis, gitops, grounding, lints, taxonomy
from taskforge.blueprint import Blueprint, Spec
from taskforge.capture import capture_blueprint
from taskforge.config import Profile
from taskforge.editblocks import apply_edit_blocks, parse_edit_blocks
from taskforge.llm.base import LLMClient, extract_file, extract_json, extract_json_array_items
from taskforge.novelty import novelty_check
from taskforge.runners import LocalBackend
from taskforge.util import LOG, TaskForgeError, now_iso, slugify, write_json, write_text
from taskforge.validate import GauntletOptions, run_gauntlet

PROMPTS = resources.files("taskforge") / "prompts"
INSTRUCTION_RE = re.compile(r"<instruction>\s*\n(.*?)\n\s*</instruction>", re.DOTALL)


def render(name: str, **values: Any) -> str:
    return string.Template((PROMPTS / f"{name}.md").read_text()).safe_substitute(
        {k: str(v) for k, v in values.items()}
    )


def system_prompt(profile: Profile) -> str:
    return render(
        "system", repo=profile.repo.name, base_ref=profile.repo.base_ref,
        base_commit=profile.repo.base_commit, language=profile.repo.language,
        test_framework=profile.tests.framework,
    )


def extract_instruction(text: str) -> str:
    match = INSTRUCTION_RE.search(text)
    if not match:
        raise TaskForgeError("response has no <instruction>...</instruction> section")
    return match.group(1).strip() + "\n"


@dataclass
class GenerationContext:
    profile: Profile
    local: LocalBackend
    llm: LLMClient
    pass_to_pass: list[str]
    tasks_root: Path
    evidence_root: Path
    blueprints_root: Path
    run_dir: Path
    max_rounds: int = 3
    mutation_threshold: float = 0.75
    log: list[dict[str, Any]] = field(default_factory=list)

    def note(self, task: str, stage: str, outcome: str, detail: str = "") -> None:
        entry = {"task": task, "stage": stage, "outcome": outcome, "detail": detail[:2000], "at": now_iso()}
        self.log.append(entry)
        LOG.info("[%s] %s: %s %s", task, stage, outcome, detail[:200])
        write_json(self.run_dir / "generation-log.json", self.log)


# --------------------------------------------------------------------- ideation


def ideate(ctx: GenerationContext, *, count: int, existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    profile = ctx.profile
    rmap = analysis.repo_map(profile, ctx.local.repo_dir)
    write_json(ctx.run_dir / "repo_map.json", {k: v for k, v in rmap.items() if k != "rendered"})
    existing_summary = json.dumps(
        [{"title": e.get("title"), "taxonomy": e.get("taxonomy")} for e in existing], indent=1
    ) if existing else "(none)"
    prompt = render(
        "ideate", repo=profile.repo.name, count=count,
        subsystems=", ".join(taxonomy.AXES["subsystem"]),
        change_kinds=", ".join(taxonomy.AXES["change_kind"]),
        interactions=", ".join(taxonomy.AXES["interaction"]),
        rule_types=", ".join(taxonomy.AXES["rule_type"]),
        existing=existing_summary, api_map=rmap["rendered"],
        test_files="\n".join(rmap["test_files"]), changelog=rmap["recent_changes"],
        source_root=profile.analysis.source_root,
    )
    raw: Any = None
    last_error = ""
    wanted = count
    for attempt in range(1, ctx.max_rounds + 1):
        text = prompt if not last_error else (
            prompt + f"\n\n## Your previous answer was rejected\n{last_error}\n"
            f"Reply again with only a JSON array of {wanted} proposals in one ```json block, "
            "no other text.\n"
        )
        response = ctx.llm.complete(system=system_prompt(profile), prompt=text, stage="ideate", max_tokens=24000)
        try:
            raw = extract_json(response.text)
            if isinstance(raw, dict):  # tolerate {"proposals": [...]} wrappers
                raw = next((v for v in raw.values() if isinstance(v, list)), raw)
            if not isinstance(raw, list) or not raw:
                raise TaskForgeError("ideation must return a non-empty JSON array of proposals")
            break
        except TaskForgeError as exc:
            salvaged = [i for i in extract_json_array_items(response.text) if isinstance(i, dict)]
            if len(salvaged) >= 2:
                ctx.note("ideation", "ideate", "salvaged",
                         f"kept {len(salvaged)} complete proposals from a cut-off reply")
                raw = salvaged
                break
            last_error = str(exc)
            if response.stop_reason == "max_tokens":
                wanted = max(3, wanted // 2)
                last_error += (f" (your reply was cut off at the output limit after {len(response.text)} "
                               "characters; keep every field short)")
            ctx.note("ideation", "ideate", "retry", last_error)
    else:
        raise TaskForgeError(f"could not obtain proposals: {last_error}")
    proposals = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or not item.get("id") or item["id"] in seen:
            continue
        seen.add(item["id"])
        problems = taxonomy.validate_taxonomy(item.get("taxonomy", {}))
        novelty = novelty_check(profile, ctx.local.repo_dir, list(item.get("new_identifiers", [])))
        item["screening"] = {
            "taxonomy_problems": problems,
            "novelty": novelty["verdict"],
            "accepted": not problems and novelty["verdict"] not in ("exists-upstream", "exists-at-base"),
        }
        proposals.append(item)
    write_json(ctx.run_dir / "proposals.json", proposals)
    return proposals


def choose(proposals: list[dict[str, Any]], k: int, existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    eligible = [p for p in proposals if p.get("screening", {}).get("accepted")]
    return taxonomy.select_diverse(eligible, k, chosen=existing)


# ------------------------------------------------------------------ helpers


def _sources(profile: Profile, repo: Path, files: list[str], limit: int = 400_000) -> str:
    chosen = []
    package_init = f"{profile.analysis.source_root}/__init__.py"
    for rel in [*files, package_init]:
        if rel in chosen:
            continue
        if analysis.module_source(profile, repo, rel) is not None:
            chosen.append(rel)
    if not chosen:
        chosen = [f"{profile.analysis.source_root}/{profile.analysis.source_files[0]}"]
    parts, total = [], 0
    for rel in chosen:
        text = analysis.module_source(profile, repo, rel) or ""
        if total + len(text) > limit:
            text = text[: max(0, limit - total)] + "\n# ... truncated ...\n"
        parts.append(f"### {rel}\n```python\n{text}\n```")
        total += len(text)
        if total >= limit:
            break
    return "\n\n".join(parts)


def _test_excerpt(profile: Profile, repo: Path, files: list[str]) -> str:
    base = profile.repo.base_commit
    conftest = gitops.show_file(repo, base, f"{profile.tests.test_dir}/conftest.py") or ""
    excerpt = ""
    for rel in files:
        stem = Path(rel).stem
        candidate = gitops.show_file(repo, base, f"{profile.tests.test_dir}/test_{stem}.py")
        if candidate:
            excerpt = "\n".join(candidate.splitlines()[:120])
            break
    return f"# {profile.tests.test_dir}/conftest.py\n{conftest}\n\n# example test module\n{excerpt}"


def _test_file_name(profile: Profile, task_id: str) -> str:
    slug = task_id.removeprefix(f"{profile.id}-").replace("-", "_")
    return f"{profile.tests.test_dir}/test_taskforge_{slug}.py"


def _failure_summary(report: dict[str, Any]) -> str:
    lines = []
    for gate in report.get("gates", []):
        if gate["status"] in ("fail", "warn"):
            lines.append(f"- {gate['name']}: {gate['status']}: {gate['detail']}")
            data = gate.get("data") or {}
            for key in ("unexplained", "untagged_tests", "uncovered_requirements", "demoted"):
                if data.get(key):
                    lines.append(f"  {key}: {json.dumps(data[key])[:1500]}")
    for mode in ("oracle-staging", "nop-staging", "oracle", "nop"):
        run = report.get("runs", {}).get(mode)
        if run and (run.get("fail_to_pass", {}).get("failed") or run.get("pass_to_pass", {}).get("failed")):
            lines.append(f"- {mode} failing tests: {json.dumps(run)[:2000]}")
    return "\n".join(lines) or "unknown failure"


def _validate_spec(profile: Profile, data: dict[str, Any], proposal: dict[str, Any]) -> dict[str, Any]:
    data = dict(data)
    task_id = slugify(data.get("task_id") or proposal["id"])
    if not task_id.startswith(f"{profile.id}-"):
        task_id = f"{profile.id}-{task_id}"
    data["task_id"] = task_id
    data.setdefault("taxonomy", proposal.get("taxonomy", {}))
    data.setdefault("new_identifiers", proposal.get("new_identifiers", []))
    problems = taxonomy.validate_taxonomy(data["taxonomy"])
    reqs = data.get("requirements") or []
    if not reqs or not all(isinstance(r, dict) and re.match(r"^R\d+$", str(r.get("id", ""))) for r in reqs):
        problems.append("requirements must be a list of {id: R<n>, title, text}")
    if problems:
        raise TaskForgeError("invalid spec: " + "; ".join(problems))
    data["feature_test_file"] = _test_file_name(profile, task_id)
    return data


# ---------------------------------------------------------- text-model generation


def specify(ctx: GenerationContext, proposal: dict[str, Any]) -> tuple[dict[str, Any], str]:
    profile = ctx.profile
    prompt = render(
        "specify", proposal=json.dumps(proposal, indent=2), repo_id=profile.id,
        base_ref=profile.repo.base_ref,
        sources=_sources(profile, ctx.local.repo_dir, proposal.get("touched_files", [])),
    )
    last_error = ""
    for attempt in range(1, ctx.max_rounds + 1):
        text = prompt if not last_error else prompt + f"\n\n## Your previous answer was rejected\n{last_error}\n"
        response = ctx.llm.complete(system=system_prompt(profile), prompt=text, stage="specify", max_tokens=24000)
        try:
            spec = _validate_spec(profile, extract_json(response.text), proposal)
            instruction = extract_instruction(response.text)
            return spec, instruction
        except TaskForgeError as exc:
            last_error = str(exc)
            ctx.note(proposal["id"], "specify", "retry", last_error)
    raise TaskForgeError(f"could not obtain a valid spec: {last_error}")


def implement(ctx: GenerationContext, spec: dict[str, Any], instruction: str, worktree: Path,
              touched: list[str]) -> str:
    """Return the solution diff after edits apply and the existing suite passes."""
    profile = ctx.profile
    prompt = render(
        "implement", instruction=instruction, changelog=profile.analysis.changelog,
        test_dir=profile.tests.test_dir, sources=_sources(profile, ctx.local.repo_dir, touched),
    )
    feedback = ""
    last_response = ""
    for attempt in range(1, ctx.max_rounds + 1):
        gitops.reset_worktree(worktree, profile.repo.base_commit)
        text = prompt if not feedback else render(
            "repair", artifact="implementation (edit blocks against the base commit)",
            failure=feedback, instruction=instruction, current=last_response,
        ) + "\n\nReturn edit blocks against the unmodified base commit again.\n\n" + _sources(
            profile, ctx.local.repo_dir, touched)
        response = ctx.llm.complete(system=system_prompt(profile), prompt=text, stage="implement", max_tokens=64000)
        last_response = response.text
        blocks = parse_edit_blocks(response.text)
        if not blocks:
            feedback = "No SEARCH/REPLACE edit blocks were found in the response."
            ctx.note(spec["task_id"], "implement", "retry", feedback)
            continue
        failures = apply_edit_blocks(worktree, blocks)
        test_edits = [b.path for b in blocks if b.path.startswith(profile.tests.test_dir + "/")]
        if failures or test_edits:
            feedback = "\n".join(f.describe() for f in failures)
            if test_edits:
                feedback += f"\n- edits under {profile.tests.test_dir}/ are not allowed: {test_edits}"
            ctx.note(spec["task_id"], "implement", "retry", feedback)
            continue
        suite = ctx.local.suite_in_worktree(worktree)
        broken = [t for t in ctx.pass_to_pass if suite.outcomes.get(t) != "passed"]
        if broken:
            feedback = (f"{len(broken)} existing tests fail with your change, e.g. {broken[:10]}.\n"
                        f"pytest output (tail):\n{suite.log[-6000:]}")
            ctx.note(spec["task_id"], "implement", "retry", feedback)
            continue
        ctx.note(spec["task_id"], "implement", "ok", f"{len(blocks)} edit blocks, existing suite green")
        return gitops.diff_against(worktree, profile.repo.base_commit, exclude=[profile.tests.test_dir])
    raise TaskForgeError(f"implementation failed after {ctx.max_rounds} rounds: {feedback[:500]}")


def write_tests(ctx: GenerationContext, spec: dict[str, Any], instruction: str, patch: str,
                touched: list[str], feedback: str = "", current: str = "") -> str:
    profile = ctx.profile
    test_file = spec["feature_test_file"]
    if feedback:
        prompt = render("repair", artifact=f"test file {test_file}", failure=feedback,
                        instruction=instruction, current=f"```python\n{current}\n```")
        prompt += f"\n\nReturn the complete file in one ```python fence, preceded by the line `{test_file}`."
    else:
        prompt = render(
            "tests", test_file=test_file, test_framework=profile.tests.framework,
            min_tests=12, max_tests=40, instruction=instruction, patch=patch,
            test_excerpt=_test_excerpt(profile, ctx.local.repo_dir, touched),
        )
    response = ctx.llm.complete(system=system_prompt(profile), prompt=prompt, stage="tests", max_tokens=48000)
    content = extract_file(response.text, test_file)
    if not content:
        raise TaskForgeError("no test file in the response")
    return content.rstrip() + "\n"


def review_instruction(ctx: GenerationContext, instruction: str, tests: str,
                       task_id: str = "") -> tuple[str, list[dict]]:
    """Review the instruction against the hidden tests and revise it.

    Claims the reviewer makes about today's behaviour are executed on the base
    commit first (see taskforge.grounding): an issue whose claim is false is
    dropped, and every measured result reaches the reviser as a fact.
    """
    profile = ctx.profile
    response = ctx.llm.complete(system=system_prompt(profile),
                                prompt=render("review", instruction=instruction, tests=tests),
                                stage="review", max_tokens=16000)
    verdict = extract_json(response.text)
    issues = verdict.get("issues", []) if isinstance(verdict, dict) else []
    if not issues or verdict.get("verdict") == "clear":
        return instruction, []
    issues, refuted, facts = grounding.ground_issues(ctx.local, profile, issues)
    if refuted:
        ctx.note(task_id, "review", "refuted", "; ".join(
            f"{issue.get('test', '?')}: " + ", ".join(
                f"`{c['code']}` claimed {c['expect']!r}, actually {c['actual']}"
                for c in issue["base_claims"] if c["holds"] is False)
            for issue in refuted))
    if not issues:
        return instruction, []
    response = ctx.llm.complete(
        system=system_prompt(profile),
        prompt=render("revise_instruction", issues=json.dumps(issues, indent=1), instruction=instruction,
                      facts=grounding.render_facts(facts)),
        stage="revise", max_tokens=24000,
    )
    return extract_instruction(response.text), issues


def harden_tests(ctx: GenerationContext, instruction: str, test_file: str, tests: str,
                 survivors: list[dict[str, Any]]) -> tuple[str, list[dict]]:
    response = ctx.llm.complete(
        system=system_prompt(ctx.profile),
        prompt=render("harden", survivors=json.dumps(survivors, indent=1)[:20000], instruction=instruction,
                      test_file=test_file, tests=tests),
        stage="harden", max_tokens=48000,
    )
    content = extract_file(response.text, test_file) or tests
    equivalent: list[dict] = []
    try:
        data = extract_json(response.text.split("```python", 1)[-1].split("```", 1)[-1])
        equivalent = data.get("equivalent", []) if isinstance(data, dict) else []
    except TaskForgeError:
        pass
    return content.rstrip() + "\n", equivalent


def _provenance(ctx: GenerationContext, mode: str, extra: dict[str, Any]) -> dict[str, Any]:
    usage = getattr(ctx.llm, "usage", {})
    return {
        "generator": {"kind": mode, "backend": ctx.llm.name, "model": ctx.llm.model},
        "pipeline_version": __import__("taskforge").__version__,
        "captured_at": now_iso(),
        "base_commit": ctx.profile.repo.base_commit,
        "usage": usage,
        **extra,
    }


def _capture(ctx: GenerationContext, worktree: Path, spec: dict[str, Any], instruction: str,
             tests: str, provenance: dict[str, Any]) -> Blueprint:
    write_text(worktree / spec["feature_test_file"], tests)
    return capture_blueprint(
        ctx.profile, worktree, ctx.blueprints_root / ctx.profile.id / spec["task_id"],
        spec=spec, instruction=instruction, provenance=provenance,
        feature_test_glob=Path(spec["feature_test_file"]).name,
    )


def _gauntlet(ctx: GenerationContext, blueprint: Blueprint, *, mutation: bool) -> dict[str, Any]:
    return run_gauntlet(
        ctx.profile, blueprint, backend=ctx.local, local=ctx.local, pass_to_pass=ctx.pass_to_pass,
        tasks_root=ctx.tasks_root, evidence_root=ctx.evidence_root,
        options=GauntletOptions(flake_runs=1, mutation=mutation, fetch_upstream=False,
                                mutation_threshold=ctx.mutation_threshold),
    )


def generate_task(ctx: GenerationContext, proposal: dict[str, Any]) -> Blueprint:
    """Text-model generation with edit blocks and gate-driven repair loops."""
    name = proposal["id"]
    spec, instruction = specify(ctx, proposal)
    task_id = spec["task_id"]
    ctx.note(task_id, "specify", "ok", f"{len(spec['requirements'])} requirements")
    touched = [f for f in proposal.get("touched_files", []) if f.endswith(".py")]
    worktree = ctx.local.worktree(f"gen-{task_id}")
    patch = implement(ctx, spec, instruction, worktree, touched)

    tests = write_tests(ctx, spec, instruction, patch, touched)
    rounds = {"tests": 1, "review": 0, "harden": 0}
    blueprint = None
    for attempt in range(1, ctx.max_rounds + 2):
        blueprint = _capture(ctx, worktree, spec, instruction, tests,
                             _provenance(ctx, "text-model", {"proposal": name, "rounds": rounds}))
        report = _gauntlet(ctx, blueprint, mutation=False)
        if report["verdict"] == "accepted":
            break
        feedback = _failure_summary(report)
        ctx.note(task_id, "tests", "repair", feedback)
        if attempt > ctx.max_rounds:
            raise TaskForgeError(f"{task_id}: tests still failing validation: {feedback[:500]}")
        tests = write_tests(ctx, spec, instruction, patch, touched, feedback=feedback, current=tests)
        rounds["tests"] += 1

    revised, issues = review_instruction(ctx, instruction, tests, task_id=task_id)
    if issues:
        rounds["review"] += 1
        instruction = revised
        ctx.note(task_id, "review", "revised", f"{len(issues)} issues fixed in the instruction")

    for attempt in range(ctx.max_rounds):
        blueprint = _capture(ctx, worktree, spec, instruction, tests,
                             _provenance(ctx, "text-model", {"proposal": name, "rounds": rounds}))
        report = _gauntlet(ctx, blueprint, mutation=True)
        mutation = report.get("mutation") or {}
        if report["verdict"] == "accepted" or not mutation.get("survivors"):
            break
        survivors = [{k: s[k] for k in ("id", "file", "line", "operator", "original", "replacement")}
                     for s in mutation["survivors"]]
        tests, equivalent = harden_tests(ctx, instruction, spec["feature_test_file"], tests, survivors)
        rounds["harden"] += 1
        ctx.note(task_id, "harden", "round", f"{len(survivors)} survivors, {len(equivalent)} declared equivalent")
    if report["verdict"] != "accepted":
        raise TaskForgeError(f"{task_id}: rejected by the gauntlet: {_failure_summary(report)[:800]}")
    ctx.note(task_id, "done", "accepted", f"mutation score {report.get('mutation', {}).get('score')}")
    return blueprint


# --------------------------------------------------------- agent generation


AGENT_TOOLS = [
    "Read", "Edit", "Write", "Glob", "Grep",
    "Bash(bash .taskforge/run-tests.sh *)", "Bash(git diff *)", "Bash(git status *)",
]

AGENT_PROMPT = """You are implementing a feature in this repository ({repo} at {base_ref}) to create a
benchmark task. Read INSTRUCTION.md (the requirement document) first.

1. Implement the feature in the library source (not under {test_dir}/), matching the
   project's style, with a changelog entry in {changelog}.
2. Write the hidden tests in {test_file}: every test docstring starts with the
   requirement ids it checks (e.g. \"\"\"R1, R3: ...\"\"\"), every requirement is tested,
   every test fails without your change and passes with it, assertions only check
   behaviour INSTRUCTION.md specifies, no network/time/randomness, no module-level
   imports of new names.
3. Run `bash .taskforge/run-tests.sh` (whole suite) and
   `bash .taskforge/run-tests.sh {test_file}` until everything passes.
Do not edit INSTRUCTION.md and do not modify existing tests.
"""


def _write_test_helper(ctx: GenerationContext, worktree: Path) -> None:
    helper = worktree / ".taskforge" / "run-tests.sh"
    pythonpath = ":".join(str(worktree / p) for p in ctx.profile.local.pythonpath)
    write_text(helper, f"""#!/usr/bin/env bash
cd "$(dirname "$0")/.."
PYTHONPATH="{pythonpath}" exec "{ctx.local.venv_python}" -m pytest -q -p no:cacheprovider "${{@:-{ctx.profile.tests.test_dir}}}"
""", executable=True)


def generate_task_with_agent(ctx: GenerationContext, proposal: dict[str, Any]) -> Blueprint:
    """Claude Code works in a worktree; the gauntlet's verdict is fed back via --resume."""
    agent = getattr(ctx.llm, "run_agent", None)
    if agent is None:
        raise TaskForgeError("agent generation needs --llm claude-code")
    spec, instruction = specify(ctx, proposal)
    task_id = spec["task_id"]
    worktree = ctx.local.worktree(f"gen-{task_id}")
    write_text(worktree / "INSTRUCTION.md", instruction)
    _write_test_helper(ctx, worktree)
    profile = ctx.profile
    prompt = AGENT_PROMPT.format(
        repo=profile.repo.name, base_ref=profile.repo.base_ref, test_dir=profile.tests.test_dir,
        changelog=profile.analysis.changelog, test_file=spec["feature_test_file"],
    )
    session = None
    report: dict[str, Any] = {}
    blueprint = None
    for attempt in range(1, ctx.max_rounds + 1):
        result = agent(workdir=worktree, prompt=prompt, system=system_prompt(profile),
                       allowed_tools=AGENT_TOOLS, resume=session)
        session = result.session_id or session
        ctx.note(task_id, "agent", "round", f"turns={result.turns} cost={result.cost_usd}")
        test_path = worktree / spec["feature_test_file"]
        if not test_path.exists():
            prompt = f"The test file {spec['feature_test_file']} does not exist yet. Write it."
            continue
        blueprint = _capture(ctx, worktree, spec, instruction, test_path.read_text(),
                             _provenance(ctx, "coding-agent", {"proposal": proposal["id"], "rounds": attempt,
                                                               "agent_session": session}))
        report = _gauntlet(ctx, blueprint, mutation=True)
        if report["verdict"] == "accepted":
            ctx.note(task_id, "done", "accepted", f"mutation score {report.get('mutation', {}).get('score')}")
            return blueprint
        feedback = _failure_summary(report)
        survivors = (report.get("mutation") or {}).get("survivors") or []
        if survivors:
            feedback += "\nSurviving mutants (add tests that kill them):\n" + json.dumps(survivors, indent=1)[:8000]
        prompt = "The validation gauntlet rejected the task:\n" + feedback + "\nFix the tests or the implementation."
    raise TaskForgeError(f"{task_id}: agent could not produce an accepted task: {_failure_summary(report)[:800]}")
