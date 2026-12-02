"""Execution backends that run a task's verifier exactly as Harbor would.

Both backends execute the *packaged* ``tests/test.sh`` and ``solution/solve.sh``
scripts, so what is validated is byte-for-byte what Harbor will run:

* ``LocalBackend``: git worktrees plus a local virtualenv with the same pinned
  test tooling. Fast (a full-suite grading takes seconds), used for the inner
  generation loop and mutation testing.
* ``DockerBackend``: builds the task's ``environment/Dockerfile`` and runs the
  verifier in a fresh container with networking disabled, copying the task's
  ``tests/`` and ``solution/`` in the way Harbor uploads them. This is the
  source of truth for the pass_to_pass inventory.

``taskforge harbor-check`` then runs the real ``harbor run`` nop/oracle agents.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from taskforge import gitops
from taskforge.config import Profile
from taskforge.package import TEMPLATES, render_dockerfile
from taskforge.util import LOG, TaskForgeError, Timer, run, sha256_text, write_json, write_text


@dataclass
class VerifierRun:
    mode: str
    reward: float | None
    grading: dict[str, Any] | None
    log: str
    duration: float
    error: str | None = None
    outcomes: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        grading = self.grading or {}
        return {
            "mode": self.mode,
            "reward": self.reward,
            "fail_to_pass": {k: v for k, v in grading.get("fail_to_pass", {}).items() if k != "failed"}
            | {"failed": [f["id"] for f in grading.get("fail_to_pass", {}).get("failed", [])]},
            "pass_to_pass": {k: v for k, v in grading.get("pass_to_pass", {}).items() if k != "failed"}
            | {"failed": [f["id"] for f in grading.get("pass_to_pass", {}).get("failed", [])]},
            "collect_errors": len(grading.get("collect_errors", [])),
            "duration_sec": self.duration,
            "error": self.error,
        }


def _write_inventory_verifier(profile: Profile, dest: Path) -> Path:
    """A minimal tests/ dir that runs the grader in inventory mode."""
    grader = dest / "taskforge"
    write_text(grader / "grade.py", (TEMPLATES / "verifier" / "grade.py").read_text())
    write_text(grader / "taskforge_results.py", (TEMPLATES / "verifier" / "taskforge_results.py").read_text())
    write_text(grader / "pytest.ini", profile.tests.pytest_ini)
    write_text(dest / "test.sh", (TEMPLATES / "verifier" / "test.sh").read_text(), executable=True)
    write_json(
        grader / "config.json",
        {
            "task_id": "baseline-inventory",
            "base_commit": profile.repo.base_commit,
            "app_dir": profile.environment.workdir,
            "test_python": profile.test_python,
            "repo_test_dir": profile.tests.test_dir,
            "feature_test_files": [],
            "pytest_targets": list(profile.tests.pytest_targets),
            "per_test_timeout_sec": profile.tests.per_test_timeout_sec,
            "pytest_timeout_sec": profile.tests.pytest_timeout_sec,
        },
        sort_keys=True,
    )
    return dest


def _parse_logs(mode: str, logs: Path, output: str, duration: float, error: str | None) -> VerifierRun:
    reward = None
    grading = None
    reward_file = logs / "reward.txt"
    if reward_file.exists():
        try:
            reward = float(reward_file.read_text().strip())
        except ValueError:
            error = (error or "") + " unparseable reward.txt"
    grading_file = logs / "grading.json"
    if grading_file.exists():
        grading = json.loads(grading_file.read_text())
    outcomes = (grading or {}).get("outcomes", {})
    inventory_file = logs / "inventory.json"
    if inventory_file.exists():
        outcomes = json.loads(inventory_file.read_text())["outcomes"]
    return VerifierRun(mode, reward, grading, output, duration, error, outcomes)


class Backend:
    name = "base"

    def __init__(self, profile: Profile, workspace: Path):
        self.profile = profile
        self.workspace = Path(workspace).resolve() / profile.id
        self.workspace.mkdir(parents=True, exist_ok=True)

    def prepare(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def verify(
        self,
        task_dir: Path,
        *,
        mode: str,
        apply_solution: bool,
        extra_patch: Path | None = None,
        targets: list[str] | None = None,
    ) -> VerifierRun:  # pragma: no cover - interface
        raise NotImplementedError

    def inventory(self) -> VerifierRun:  # pragma: no cover - interface
        raise NotImplementedError


class LocalBackend(Backend):
    """Worktrees + local virtualenv. Mirrors the container layout via env vars."""

    name = "local"

    @property
    def repo_dir(self) -> Path:
        return self.workspace / "repo"

    @property
    def venv_dir(self) -> Path:
        return self.workspace / "venv"

    @property
    def venv_python(self) -> Path:
        override = os.environ.get("TASKFORGE_LOCAL_PYTHON")
        if override:
            return Path(override)
        return self.venv_dir / "bin" / "python"

    def prepare(self) -> None:
        gitops.ensure_clone(self.profile.repo.url, self.repo_dir)
        if not gitops.has_commit(self.repo_dir, self.profile.repo.base_commit):
            gitops.git(self.repo_dir, "fetch", "-q", "origin", self.profile.repo.base_commit)
        if os.environ.get("TASKFORGE_LOCAL_PYTHON"):
            return  # caller provides an interpreter with the test tooling
        marker = self.venv_dir / ".taskforge-pins"
        pins = "\n".join(self.profile.environment.pip_requirements)
        if marker.exists() and marker.read_text() == pins and self.venv_python.exists():
            return
        python = shutil.which(self.profile.local.python) or sys.executable
        LOG.info("creating local test venv with %s", python)
        if self.venv_dir.exists():
            shutil.rmtree(self.venv_dir)
        run([python, "-m", "venv", str(self.venv_dir)], check=True, timeout=600)
        run(
            [str(self.venv_python), "-m", "pip", "install", "-q",
             *self.profile.environment.pip_requirements],
            check=True, timeout=1200,
        )
        # Install the project once (non-editable) so its package metadata exists;
        # each worktree's own source shadows it through PYTHONPATH.
        base_tree = self.worktree("metadata")
        run(
            [str(self.venv_python), "-m", "pip", "install", "-q", "--no-deps",
             "--no-build-isolation", str(base_tree)],
            check=True, timeout=1200,
        )
        marker.write_text(pins)

    def worktree(self, name: str) -> Path:
        path = self.workspace / "wt" / name
        if (path / ".git").exists():
            gitops.reset_worktree(path, self.profile.repo.base_commit)
        else:
            gitops.add_worktree(self.repo_dir, path, self.profile.repo.base_commit)
        return path

    def _env(self, worktree: Path, tests_dir: Path, logs: Path) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            TF_APP_DIR=str(worktree),
            TF_TESTS_DIR=str(tests_dir),
            TF_LOG_DIR=str(logs),
            TF_TEST_PYTHON=str(self.venv_python),
            TF_GRADER_PYTHON=sys.executable,
            TF_EXTRA_PYTHONPATH=os.pathsep.join(
                str(worktree / p) for p in self.profile.local.pythonpath
            ),
        )
        return env

    def run_in_worktree(
        self,
        worktree: Path,
        task_dir: Path,
        *,
        mode: str,
        apply_solution: bool,
        extra_patch: Path | None = None,
        targets: list[str] | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> VerifierRun:
        timer = Timer()
        task_dir = Path(task_dir).resolve()
        worktree = Path(worktree).resolve()
        logs = Path(tempfile.mkdtemp(prefix=f"tf-{mode}-"))
        env = self._env(worktree, task_dir / "tests", logs)
        if targets:
            env["TF_PYTEST_TARGETS"] = " ".join(targets)
        if extra_env:
            env.update(extra_env)
        output = []
        if apply_solution:
            solve = run(["bash", str(task_dir / "solution" / "solve.sh")], env=env, timeout=300)
            output.append(solve.output)
            if not solve.ok:
                return VerifierRun(mode, None, None, "\n".join(output), timer.elapsed(),
                                   error=f"solve.sh failed: {solve.tail(10)}")
        if extra_patch is not None:
            applied = gitops.apply_patch(worktree, extra_patch)
            if not applied.ok:
                return VerifierRun(mode, None, None, applied.output, timer.elapsed(),
                                   error=f"extra patch failed: {applied.tail(10)}")
        result = run(
            ["bash", str(task_dir / "tests" / "test.sh")], env=env,
            cwd=worktree, timeout=self.profile.tests.pytest_timeout_sec + 300,
        )
        output.append(result.output)
        verdict = _parse_logs(mode, logs, "\n".join(output), timer.elapsed(),
                              None if result.ok else f"test.sh exited {result.returncode}")
        shutil.rmtree(logs, ignore_errors=True)
        return verdict

    def verify(self, task_dir, *, mode, apply_solution, extra_patch=None, targets=None):
        worktree = self.worktree(f"verify-{task_dir.name}")
        return self.run_in_worktree(
            worktree, task_dir, mode=mode, apply_solution=apply_solution,
            extra_patch=extra_patch, targets=targets,
        )

    def inventory(self) -> VerifierRun:
        return self.suite_in_worktree(self.worktree("inventory"))

    def suite_in_worktree(self, worktree: Path) -> VerifierRun:
        """Run the repository's own suite on ``worktree`` as it is (no reset of
        source files; tests are restored to the base commit by the grader)."""
        with tempfile.TemporaryDirectory(prefix="tf-inventory-") as tmp:
            fake_task = Path(tmp)
            _write_inventory_verifier(self.profile, fake_task / "tests")
            worktree = Path(worktree).resolve()
            timer = Timer()
            logs = fake_task / "logs"
            env = self._env(worktree, fake_task / "tests", logs)
            env["TF_MODE"] = "inventory"
            result = run(["bash", str(fake_task / "tests" / "test.sh")], env=env,
                         cwd=worktree, timeout=self.profile.tests.pytest_timeout_sec + 300)
            return _parse_logs("inventory", logs, result.output, timer.elapsed(),
                               None if result.ok else f"inventory exited {result.returncode}")


class DockerBackend(Backend):
    """Builds the task environment image and runs the verifier in containers."""

    name = "docker"

    def __init__(self, profile: Profile, workspace: Path, *, network: str = "none"):
        super().__init__(profile, workspace)
        self.network = network
        dockerfile = render_dockerfile(profile)
        self.dockerfile = dockerfile
        self.image = f"taskforge/{profile.id}-env:{sha256_text(dockerfile)[:12]}"

    def prepare(self) -> None:
        if run(["docker", "image", "inspect", self.image]).ok:
            return
        with tempfile.TemporaryDirectory(prefix="tf-env-") as tmp:
            Path(tmp, "Dockerfile").write_text(self.dockerfile)
            LOG.info("building environment image %s (first build takes a few minutes)", self.image)
            result = run(["docker", "build", "-t", self.image, tmp],
                         timeout=self.profile.task_defaults.build_timeout_sec)
            if not result.ok:
                raise TaskForgeError(f"docker build failed:\n{result.tail(40)}")

    def _run_container(self, mode: str, script: str, copies: list[tuple[Path, str]],
                       env: dict[str, str]) -> VerifierRun:
        timer = Timer()
        name = f"taskforge-{mode}-{uuid.uuid4().hex[:10]}"
        args = ["docker", "create", "--name", name, "--network", self.network]
        for key, value in env.items():
            args += ["-e", f"{key}={value}"]
        args += [self.image, "bash", "-c", script]
        created = run(args, timeout=120)
        if not created.ok:
            raise TaskForgeError(f"docker create failed: {created.tail()}")
        logs = Path(tempfile.mkdtemp(prefix=f"tf-docker-{mode}-"))
        try:
            for source, target in copies:
                copied = run(["docker", "cp", f"{source}/.", f"{name}:{target}"], timeout=120)
                if not copied.ok:
                    raise TaskForgeError(f"docker cp failed: {copied.tail()}")
            started = run(["docker", "start", "-a", name],
                          timeout=self.profile.tests.pytest_timeout_sec + 600)
            run(["docker", "cp", f"{name}:/logs/verifier/.", str(logs)], timeout=120)
            verdict = _parse_logs(mode, logs, started.output, timer.elapsed(),
                                  None if started.ok else f"container exited {started.returncode}")
        finally:
            run(["docker", "rm", "-f", name], timeout=120)
            shutil.rmtree(logs, ignore_errors=True)
        return verdict

    def verify(self, task_dir, *, mode, apply_solution, extra_patch=None, targets=None):
        task_dir = Path(task_dir).resolve()
        steps = ["set -e", "mkdir -p /logs/verifier"]
        copies = [(task_dir / "tests", "/tests")]
        if apply_solution:
            copies.append((task_dir / "solution", "/solution"))
            steps.append("bash /solution/solve.sh")
        tmp_patch_dir = None
        if extra_patch is not None:
            tmp_patch_dir = Path(tempfile.mkdtemp(prefix="tf-patch-"))
            shutil.copyfile(extra_patch, tmp_patch_dir / "extra.patch")
            copies.append((tmp_patch_dir, "/taskforge-extra"))
            steps.append("git -C /app apply --whitespace=nowarn /taskforge-extra/extra.patch")
        steps.append("bash /tests/test.sh")
        env = {"TF_PYTEST_TARGETS": " ".join(targets)} if targets else {}
        try:
            return self._run_container(mode, " && ".join(steps), copies, env)
        finally:
            if tmp_patch_dir:
                shutil.rmtree(tmp_patch_dir, ignore_errors=True)

    def inventory(self) -> VerifierRun:
        with tempfile.TemporaryDirectory(prefix="tf-inventory-") as tmp:
            tests = _write_inventory_verifier(self.profile, Path(tmp) / "tests")
            script = "mkdir -p /logs/verifier && bash /tests/test.sh"
            return self._run_container("inventory", script, [(tests, "/tests")], {"TF_MODE": "inventory"})


def make_backend(name: str, profile: Profile, workspace: Path) -> Backend:
    if name == "local":
        return LocalBackend(profile, workspace)
    if name == "docker":
        return DockerBackend(profile, workspace)
    raise TaskForgeError(f"unknown backend {name!r} (expected 'local' or 'docker')")
