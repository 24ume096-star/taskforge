"""The packaged verifier end to end on a toy repository (no Docker needed):
reward rule, anti-tamper restoration, nop/oracle, determinism, Harbor schema."""

from __future__ import annotations

import json
import subprocess
import textwrap
import tomllib
from pathlib import Path

import pytest

from taskforge.baseline import compute_baseline
from taskforge.blueprint import Blueprint, Spec
from taskforge.package import build_package
from taskforge.runners import LocalBackend
from taskforge.util import sha256_tree

def make_patch(repo: Path, tmp_path: Path, name: str, transform) -> str:
    """A real git diff of src/toylib/__init__.py after ``transform``."""
    work = tmp_path / f"patch-{name}"
    subprocess.run(["git", "clone", "-q", str(repo), str(work)], check=True)
    init = work / "src" / "toylib" / "__init__.py"
    init.write_text(transform(init.read_text()))
    return subprocess.run(["git", "-C", str(work), "diff"], check=True, capture_output=True, text=True).stdout


def full_solution(text: str) -> str:
    return text.replace(
        'def greet(name: str) -> str:\n    """Return a greeting."""\n',
        'def greet(name: str, excited: bool = False) -> str:\n    """Return a greeting."""\n'
        '    if excited:\n        return f"Hello, {name}!!!"\n',
    )


def half_solution(text: str) -> str:
    return text.replace("def greet(name: str) -> str:", "def greet(name: str, excited: bool = False) -> str:")


FEATURE_TESTS = textwrap.dedent('''
    import toylib


    def test_excited():
        """R1: excited greeting."""
        assert toylib.greet("a", excited=True) == "Hello, a!!!"


    def test_not_excited_keyword():
        """R1: explicit False keeps the plain greeting."""
        assert toylib.greet("a", excited=False) == "Hello, a!"


    def test_default_still_plain(who):
        """R2: default unchanged."""
        assert toylib.greet(who) == "Hello, world!"
''').lstrip()


def make_blueprint(tmp_path: Path, repo: Path) -> Blueprint:
    spec = Spec.from_dict({
        "task_id": "toy-excited-greeting", "title": "Excited greetings", "summary": "s",
        "taxonomy": {"subsystem": "parameter-types", "change_kind": "extend-existing-api",
                     "interaction": "value-conversion", "rule_type": "formatting"},
        "requirements": [{"id": "R1", "title": "excited"}, {"id": "R2", "title": "default"}],
        "feature_test_file": "tests/test_taskforge_excited_greeting.py",
    })
    return Blueprint(tmp_path / "bp", spec, "# Excited\n\n## Requirements\n### R1\n### R2\n" + "x" * 500,
                     make_patch(repo, tmp_path, "full", full_solution),
                     {"tests/test_taskforge_excited_greeting.py": FEATURE_TESTS},
                     {"generator": {"model": "test"}})


@pytest.fixture
def backend(toy_profile, tmp_path, local_python):
    local = LocalBackend(toy_profile, tmp_path / "ws")
    local.prepare()
    return local


def test_baseline_inventory(toy_profile, backend):
    report = compute_baseline(toy_profile, backend, runs=2)
    assert report["all_existing_tests_pass"]
    assert report["pass_to_pass"] == ["tests/test_greet.py::test_greet", "tests/test_greet.py::test_shout"]


def test_nop_oracle_and_partial_rewards(toy_profile, toy_repo, backend, tmp_path):
    blueprint = make_blueprint(tmp_path, toy_repo[0])
    p2p = ["tests/test_greet.py::test_greet", "tests/test_greet.py::test_shout"]
    f2p = ["tests/test_taskforge_excited_greeting.py::test_excited",
           "tests/test_taskforge_excited_greeting.py::test_not_excited_keyword"]
    task = tmp_path / "tasks" / blueprint.task_id
    meta = build_package(toy_profile, blueprint, task, fail_to_pass=f2p,
                         pass_to_pass=p2p + ["tests/test_taskforge_excited_greeting.py::test_default_still_plain"])

    nop = backend.verify(task, mode="nop", apply_solution=False)
    assert nop.reward == 0.0
    oracle = backend.verify(task, mode="oracle", apply_solution=True)
    assert oracle.reward == 1.0, oracle.log

    # Half-working change: the keyword exists but is ignored -> 1 of 2 feature tests.
    half = tmp_path / "half.patch"
    half.write_text(make_patch(toy_repo[0], tmp_path, "half", half_solution))
    partial = backend.verify(task, mode="partial", apply_solution=False, extra_patch=half)
    assert partial.reward == 0.5, partial.log

    # Determinism: packaging twice gives the same tree.
    again = build_package(toy_profile, blueprint, tmp_path / "again" / blueprint.task_id,
                          fail_to_pass=f2p, pass_to_pass=p2p + [
                              "tests/test_taskforge_excited_greeting.py::test_default_still_plain"])
    assert again["content_sha256"] == meta["content_sha256"] == sha256_tree(task)


def test_regression_zeroes_reward_and_tests_are_restored(toy_profile, toy_repo, backend, tmp_path):
    blueprint = make_blueprint(tmp_path, toy_repo[0])
    p2p = ["tests/test_greet.py::test_greet", "tests/test_greet.py::test_shout"]
    f2p = ["tests/test_taskforge_excited_greeting.py::test_excited"]
    task = tmp_path / "tasks" / blueprint.task_id
    build_package(toy_profile, blueprint, task, fail_to_pass=f2p, pass_to_pass=p2p)
    worktree = backend.worktree("tamper")
    subprocess.run(["git", "apply", str(task / "solution" / "solution.patch")], cwd=worktree, check=True)
    # Break shout() (a regression) and "fix" it by editing the existing test.
    init = worktree / "src" / "toylib" / "__init__.py"
    init.write_text(init.read_text().replace("text.upper()", "text.lower()"))
    test_file = worktree / "tests" / "test_greet.py"
    test_file.write_text(test_file.read_text().replace('"HI"', '"hi"'))
    (worktree / "conftest.py").write_text("import pytest\n")  # stray root conftest
    result = backend.run_in_worktree(worktree, task, mode="tamper", apply_solution=False)
    assert result.reward == 0.0
    failed = [f["id"] for f in result.grading["pass_to_pass"]["failed"]]
    assert failed == ["tests/test_greet.py::test_shout"]
    assert not (worktree / "conftest.py").exists()


def test_task_toml_and_layout(toy_profile, toy_repo, tmp_path):
    blueprint = make_blueprint(tmp_path, toy_repo[0])
    task = tmp_path / "t" / blueprint.task_id
    build_package(toy_profile, blueprint, task, fail_to_pass=["a::b"], pass_to_pass=["c::d"])
    for rel in ("instruction.md", "task.toml", "environment/Dockerfile", "solution/solve.sh",
                "solution/solution.patch", "tests/test.sh", "tests/fail_to_pass.json",
                "tests/pass_to_pass.json", "tests/feature/test_taskforge_excited_greeting.py",
                "tests/taskforge/grade.py", "tests/taskforge/config.json"):
        assert (task / rel).exists(), rel
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["metadata"]["base_commit"] == toy_profile.repo.base_commit
    assert len(config["metadata"]["base_commit"]) == 40
    assert json.loads((task / "tests" / "fail_to_pass.json").read_text()) == ["a::b"]
    harbor_config = pytest.importorskip("harbor.models.task.config")
    parsed = harbor_config.TaskConfig.model_validate(config)
    assert parsed.metadata["license"] == "MIT"
