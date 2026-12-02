"""Emit Harbor task packages from validated blueprints.

Packaging is deterministic: the same blueprint, profile and test inventories
always produce byte-identical task directories (no timestamps, sorted JSON),
which TaskForge checks by hashing the tree on every build.
"""

from __future__ import annotations

import json
import shutil
import string
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from taskforge import __version__
from taskforge.blueprint import Blueprint
from taskforge.config import Profile
from taskforge.util import sha256_tree, write_json, write_text

TEMPLATES = resources.files("taskforge") / "templates"


def _template(*parts: str) -> str:
    node = TEMPLATES
    for part in parts:
        node = node / part
    return node.read_text()


def toml_str(value: str) -> str:
    # JSON string escaping is a subset of TOML basic-string escaping.
    return json.dumps(value, ensure_ascii=False)


def toml_list(values: list[str]) -> str:
    return "[" + ", ".join(toml_str(v) for v in values) + "]"


@dataclass
class PatchStats:
    files: list[str]
    source_files: list[str]
    added: int
    removed: int
    source_added: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "source_files": self.source_files,
            "lines_added": self.added,
            "lines_removed": self.removed,
            "source_lines_added": self.source_added,
        }


def patch_stats(patch: str, source_root: str) -> PatchStats:
    files: list[str] = []
    added = removed = source_added = 0
    prefix = source_root.rstrip("/") + "/"
    current = ""
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            path = line.split()[-1]
            current = path[2:] if path.startswith("b/") else path
            files.append(current)
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
            source_added += current.startswith(prefix)
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    source = [f for f in files if f.startswith(prefix)]
    return PatchStats(files, source, added, removed, source_added)


def estimate_difficulty(stats: PatchStats, n_requirements: int, n_f2p: int) -> tuple[str, float]:
    """Heuristic difficulty proxy from the reference change and the spec.

    Size of the library change, how many modules it spans and how many precise
    rules the spec has. It is a proxy only: the real measure is the solve rate
    of agents (``harbor run -a <agent> -k N``).
    """
    score = (
        stats.source_added / 40.0
        + 0.5 * max(len(stats.source_files) - 1, 0)
        + 0.15 * n_requirements
    )
    level = "easy" if score < 3.5 else "medium" if score < 4.5 else "hard"
    return level, round(score, 2)


def render_dockerfile(profile: Profile) -> str:
    env = profile.environment
    template = string.Template(_template("environment", "Dockerfile.tmpl"))
    return template.substitute(
        base_image=env.base_image,
        repo_url=profile.repo.url,
        base_ref=profile.repo.base_ref,
        base_commit=profile.repo.base_commit,
        apt_packages=" ".join(env.apt_packages),
        workdir=env.workdir,
        venv=env.venv,
        pip_requirements=" ".join(env.pip_requirements),
        install_command=env.install_command,
    )


def verifier_config(profile: Profile, blueprint: Blueprint) -> dict[str, Any]:
    return {
        "task_id": blueprint.task_id,
        "base_commit": profile.repo.base_commit,
        "app_dir": profile.environment.workdir,
        "test_python": profile.test_python,
        "repo_test_dir": profile.tests.test_dir,
        "feature_test_files": sorted(blueprint.feature_tests),
        "pytest_targets": list(profile.tests.pytest_targets),
        "per_test_timeout_sec": profile.tests.per_test_timeout_sec,
        "pytest_timeout_sec": profile.tests.pytest_timeout_sec,
    }


def render_task_toml(
    profile: Profile,
    blueprint: Blueprint,
    *,
    n_f2p: int,
    n_p2p: int,
    difficulty: str,
    stats: PatchStats,
    difficulty_score: float = 0.0,
) -> str:
    spec = blueprint.spec
    defaults = profile.task_defaults
    tax = spec.taxonomy
    generator = blueprint.provenance.get("generator", {})
    lines = [
        'schema_version = "1.4"',
        "",
        "[task]",
        f"name = {toml_str(f'{defaults.org}/{spec.task_id}')}",
        f"description = {toml_str(spec.title)}",
        f"keywords = {toml_list([profile.repo.id, profile.repo.language, spec.category, tax.get('subsystem', '')])}",
        "",
        "[metadata]",
        f"repo = {toml_str(profile.repo.name)}",
        f"repo_url = {toml_str(profile.repo.web_url)}",
        f"base_ref = {toml_str(profile.repo.base_ref)}",
        f"base_commit = {toml_str(profile.repo.base_commit)}",
        f"license = {toml_str(profile.repo.license)}",
        f"language = {toml_str(profile.repo.language)}",
        f"test_runner = {toml_str(profile.tests.framework)}",
        f"category = {toml_str(spec.category)}",
        f"difficulty = {toml_str(difficulty)}",
        f"difficulty_heuristic_score = {difficulty_score}",
        f"subsystem = {toml_str(tax.get('subsystem', ''))}",
        f"change_kind = {toml_str(tax.get('change_kind', ''))}",
        f"interaction = {toml_str(tax.get('interaction', ''))}",
        f"rule_type = {toml_str(tax.get('rule_type', ''))}",
        f"requirements = {len(spec.requirements)}",
        f"fail_to_pass = {n_f2p}",
        f"pass_to_pass = {n_p2p}",
        f"solution_lines_added = {stats.added}",
        f"solution_files = {toml_list(stats.files)}",
        f"generator = {toml_str('taskforge ' + __version__)}",
        f"generator_model = {toml_str(str(generator.get('model', 'unknown')))}",
        "",
        "[metadata.harbor.lint]",
        "# SWE-style grading needs the agent's working tree, so the verifier runs in",
        "# the agent's container (Harbor's default for single-step tasks).",
        'ignore = ["shared-verifier"]',
        "",
        "[verifier]",
        f"timeout_sec = {float(defaults.verifier_timeout_sec)}",
        "",
        "[agent]",
        f"timeout_sec = {float(defaults.agent_timeout_sec)}",
        "",
        "[environment]",
        f"build_timeout_sec = {float(defaults.build_timeout_sec)}",
        "",
    ]
    return "\n".join(lines)


def render_readme(
    profile: Profile,
    blueprint: Blueprint,
    *,
    n_f2p: int,
    n_p2p: int,
    difficulty: str,
    stats: PatchStats,
) -> str:
    spec = blueprint.spec
    reqs = "\n".join(f"- **{r.id}** — {r.title}" for r in spec.requirements)
    tax = spec.taxonomy
    return f"""# {spec.title}

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

{spec.summary}

| | |
|---|---|
| Repository | [{profile.repo.name}]({profile.repo.web_url}) |
| Base | `{profile.repo.base_ref}` @ `{profile.repo.base_commit}` |
| Category | {spec.category} · {tax.get('subsystem', '')} · {tax.get('change_kind', '')} |
| Interaction / rule type | {tax.get('interaction', '')} · {tax.get('rule_type', '')} |
| Difficulty (heuristic) | {difficulty} |
| Feature tests (fail_to_pass) | {n_f2p} |
| Regression tests (pass_to_pass) | {n_p2p} |
| Reference change | {stats.added} lines added, {stats.removed} removed in {', '.join(f'`{f}`' for f in stats.files)} |

## Requirements covered by the hidden tests

{reqs}

## Layout

- `instruction.md`: the requirement document given to the agent.
- `environment/Dockerfile`: {profile.repo.name} at the base commit, test tooling pinned.
- `solution/solve.sh` + `solution/solution.patch`: reference implementation (oracle).
- `tests/test.sh`: verifier entrypoint; `tests/taskforge/grade.py` restores the
  pristine test suite, adds `tests/feature/*`, runs pytest with a pinned config
  and writes `/logs/verifier/reward.txt`.
- `tests/fail_to_pass.json` / `tests/pass_to_pass.json`: SWE-bench-style lists.

## Validate

```bash
harbor run -p . -a nop    -k 1 -o /tmp/harbor-nop    --no-delete -y   # expect 0.0
harbor run -p . -a oracle -k 1 -o /tmp/harbor-oracle --no-delete -y   # expect 1.0
```
"""


def build_package(
    profile: Profile,
    blueprint: Blueprint,
    out_dir: Path,
    *,
    fail_to_pass: list[str],
    pass_to_pass: list[str],
) -> dict[str, Any]:
    """Write the Harbor task directory and return packaging metadata."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    stats = patch_stats(blueprint.solution_patch, profile.analysis.source_root)
    heuristic, difficulty_score = estimate_difficulty(
        stats, len(blueprint.spec.requirements), len(fail_to_pass)
    )
    # The generator's own judgement wins when it gave one; the heuristic is kept too.
    difficulty = blueprint.spec.difficulty_hint or heuristic

    write_text(out_dir / "instruction.md", blueprint.instruction.rstrip() + "\n")
    write_text(
        out_dir / "task.toml",
        render_task_toml(
            profile, blueprint, n_f2p=len(fail_to_pass), n_p2p=len(pass_to_pass),
            difficulty=difficulty, stats=stats, difficulty_score=difficulty_score,
        ),
    )
    write_text(
        out_dir / "README.md",
        render_readme(
            profile, blueprint, n_f2p=len(fail_to_pass), n_p2p=len(pass_to_pass),
            difficulty=difficulty, stats=stats,
        ),
    )
    write_text(out_dir / "environment" / "Dockerfile", render_dockerfile(profile))
    write_text(out_dir / "solution" / "solve.sh", _template("solution", "solve.sh"), executable=True)
    write_text(out_dir / "solution" / "solution.patch", blueprint.solution_patch)

    tests_dir = out_dir / "tests"
    write_text(tests_dir / "test.sh", _template("verifier", "test.sh"), executable=True)
    write_json(tests_dir / "fail_to_pass.json", sorted(fail_to_pass))
    write_json(tests_dir / "pass_to_pass.json", sorted(pass_to_pass))
    for rel, content in sorted(blueprint.feature_tests.items()):
        write_text(tests_dir / "feature" / Path(rel).name, content)
    grader = tests_dir / "taskforge"
    write_text(grader / "grade.py", _template("verifier", "grade.py"), executable=True)
    write_text(grader / "taskforge_results.py", _template("verifier", "taskforge_results.py"))
    write_text(grader / "pytest.ini", profile.tests.pytest_ini)
    write_json(grader / "config.json", verifier_config(profile, blueprint), sort_keys=True)

    return {
        "task_dir": str(out_dir),
        "content_sha256": sha256_tree(out_dir),
        "difficulty": difficulty,
        "difficulty_heuristic": heuristic,
        "difficulty_score": difficulty_score,
        "patch": stats.to_dict(),
        "fail_to_pass": len(fail_to_pass),
        "pass_to_pass": len(pass_to_pass),
    }
