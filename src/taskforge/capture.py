"""Capture a blueprint from a worktree that a generator (an LLM using edit
blocks, a coding agent such as Claude Code, or a human) has modified.

Everything under the repository's test directory becomes hidden feature tests;
everything else becomes the reference solution patch.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from taskforge import gitops
from taskforge.blueprint import Blueprint, Spec
from taskforge.config import Profile
from taskforge.util import TaskForgeError


def capture_blueprint(
    profile: Profile,
    worktree: Path,
    out_dir: Path,
    *,
    spec: dict[str, Any],
    instruction: str,
    provenance: dict[str, Any],
    feature_test_glob: str = "test_taskforge_*.py",
) -> Blueprint:
    test_dir = profile.tests.test_dir
    patch = gitops.diff_against(
        worktree, profile.repo.base_commit,
        exclude=[test_dir, "INSTRUCTION.md", "SPEC.json", ".taskforge"],
    )
    if not patch.strip():
        raise TaskForgeError(f"no source changes found in {worktree}")

    tests = sorted((worktree / test_dir).glob(feature_test_glob))
    if not tests:
        raise TaskForgeError(f"no feature tests matching {feature_test_glob!r} in {worktree / test_dir}")
    feature_tests = {f"{test_dir}/{p.name}": p.read_text() for p in tests}

    spec_obj = Spec.from_dict(spec)
    if not spec_obj.feature_test_file:
        spec_obj.feature_test_file = next(iter(feature_tests))

    blueprint = Blueprint(
        root=out_dir,
        spec=spec_obj,
        instruction=instruction.rstrip() + "\n",
        solution_patch=patch,
        feature_tests=feature_tests,
        provenance=provenance,
    )
    problems = blueprint.structural_problems()
    if problems:
        raise TaskForgeError("captured blueprint is malformed: " + "; ".join(problems))
    blueprint.save()
    return blueprint
