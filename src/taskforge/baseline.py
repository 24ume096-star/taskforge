"""Baseline verification: prove the base commit is green and build the
pass_to_pass inventory inside the real task environment."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from taskforge.config import Profile
from taskforge.runners import Backend
from taskforge.util import LOG, TaskForgeError, now_iso, read_json, write_json


def compute_baseline(profile: Profile, backend: Backend, runs: int | None = None) -> dict[str, Any]:
    runs = runs or profile.tests.baseline_runs
    backend.prepare()
    passing_sets: list[set[str]] = []
    run_summaries = []
    all_outcomes: dict[str, set[str]] = {}
    for index in range(runs):
        LOG.info("baseline run %d/%d on %s backend", index + 1, runs, backend.name)
        result = backend.inventory()
        if not result.outcomes:
            raise TaskForgeError(
                f"baseline run produced no test results ({result.error}):\n{result.log[-3000:]}"
            )
        counts = Counter(result.outcomes.values())
        run_summaries.append({"run": index + 1, "counts": dict(sorted(counts.items())),
                              "duration_sec": result.duration})
        passing_sets.append({n for n, o in result.outcomes.items() if o == "passed"})
        for nodeid, outcome in result.outcomes.items():
            all_outcomes.setdefault(nodeid, set()).add(outcome)

    stable = set.intersection(*passing_sets)
    flaky = sorted(n for n, seen in all_outcomes.items() if "passed" in seen and len(seen) > 1)
    failing = sorted(n for n, seen in all_outcomes.items()
                     if seen & {"failed", "error"} and "passed" not in seen)
    skipped = sorted(n for n, seen in all_outcomes.items() if seen <= {"skipped", "xfailed"})
    report = {
        "repo": profile.repo.name,
        "base_ref": profile.repo.base_ref,
        "base_commit": profile.repo.base_commit,
        "backend": backend.name,
        "created_at": now_iso(),
        "runs": run_summaries,
        "collected": len(all_outcomes),
        "all_existing_tests_pass": not failing and not flaky,
        "pass_to_pass_count": len(stable),
        "flaky": flaky,
        "failing_at_base": failing,
        "skipped_or_xfail": len(skipped),
        "pass_to_pass": sorted(stable),
    }
    if failing:
        LOG.warning("%d tests fail at the base commit in this environment; they are "
                    "excluded from pass_to_pass", len(failing))
    if flaky:
        LOG.warning("%d flaky tests excluded from pass_to_pass", len(flaky))
    return report


def baseline_path(evidence_root: Path, profile: Profile) -> Path:
    return evidence_root / profile.id / "baseline.json"


def load_pass_to_pass(evidence_root: Path, profile: Profile) -> list[str]:
    path = baseline_path(evidence_root, profile)
    if not path.exists():
        raise TaskForgeError(
            f"no baseline inventory at {path}; run `taskforge baseline --profile {profile.path}` first"
        )
    data = read_json(path)
    if data.get("base_commit") != profile.repo.base_commit:
        raise TaskForgeError(f"{path} was computed for a different base commit; re-run baseline")
    return list(data["pass_to_pass"])


def save_baseline(evidence_root: Path, profile: Profile, report: dict[str, Any]) -> Path:
    path = baseline_path(evidence_root, profile)
    write_json(path, report)
    return path
