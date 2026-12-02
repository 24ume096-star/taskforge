"""Repository profiles: the only repository-specific input to the factory."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from taskforge.util import TaskForgeError

SHA_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class RepoSection:
    id: str
    name: str
    url: str
    web_url: str
    base_ref: str
    base_commit: str
    upstream_branch: str
    license: str
    language: str
    package: str
    description: str


@dataclass(frozen=True)
class EnvironmentSection:
    base_image: str
    apt_packages: tuple[str, ...]
    venv: str
    workdir: str
    pip_requirements: tuple[str, ...]
    install_command: str


@dataclass(frozen=True)
class TestsSection:
    framework: str
    test_dir: str
    pytest_targets: tuple[str, ...]
    per_test_timeout_sec: int
    pytest_timeout_sec: int
    baseline_runs: int
    pytest_ini: str


@dataclass(frozen=True)
class AnalysisSection:
    source_root: str
    source_files: tuple[str, ...]
    changelog: str
    docs_dir: str


@dataclass(frozen=True)
class LocalSection:
    python: str
    pythonpath: tuple[str, ...]


@dataclass(frozen=True)
class TaskDefaults:
    org: str = "taskforge"
    agent_timeout_sec: int = 3600
    verifier_timeout_sec: int = 1800
    build_timeout_sec: int = 1200


@dataclass(frozen=True)
class Profile:
    path: Path
    repo: RepoSection
    environment: EnvironmentSection
    tests: TestsSection
    analysis: AnalysisSection
    local: LocalSection
    task_defaults: TaskDefaults = field(default_factory=TaskDefaults)

    @property
    def id(self) -> str:
        return self.repo.id

    @property
    def test_python(self) -> str:
        return f"{self.environment.venv}/bin/python"


def _tuple(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TaskForgeError(f"profile field {name!r} must be a list of strings")
    return tuple(value)


def load_profile(path: str | Path) -> Profile:
    path = Path(path).resolve()
    if not path.is_file():
        raise TaskForgeError(f"profile not found: {path}")
    data = tomllib.loads(path.read_text())
    try:
        repo = data["repo"]
        env = data["environment"]
        tests = data["tests"]
        analysis = data["analysis"]
        local = data.get("local", {})
        defaults = data.get("task_defaults", {})
        profile = Profile(
            path=path,
            repo=RepoSection(
                id=repo["id"],
                name=repo["name"],
                url=repo["url"],
                web_url=repo.get("web_url", repo["url"].removesuffix(".git")),
                base_ref=repo["base_ref"],
                base_commit=repo["base_commit"],
                upstream_branch=repo.get("upstream_branch", "main"),
                license=repo["license"],
                language=repo["language"],
                package=repo["package"],
                description=repo.get("description", repo["name"]),
            ),
            environment=EnvironmentSection(
                base_image=env["base_image"],
                apt_packages=_tuple(env["apt_packages"], "environment.apt_packages"),
                venv=env["venv"],
                workdir=env.get("workdir", "/app"),
                pip_requirements=_tuple(
                    env["pip_requirements"], "environment.pip_requirements"
                ),
                install_command=env["install_command"],
            ),
            tests=TestsSection(
                framework=tests["framework"],
                test_dir=tests["test_dir"],
                pytest_targets=_tuple(tests["pytest_targets"], "tests.pytest_targets"),
                per_test_timeout_sec=int(tests.get("per_test_timeout_sec", 60)),
                pytest_timeout_sec=int(tests.get("pytest_timeout_sec", 1500)),
                baseline_runs=int(tests.get("baseline_runs", 3)),
                pytest_ini=tests["pytest_ini"].strip() + "\n",
            ),
            analysis=AnalysisSection(
                source_root=analysis["source_root"],
                source_files=_tuple(analysis["source_files"], "analysis.source_files"),
                changelog=analysis.get("changelog", "CHANGES.md"),
                docs_dir=analysis.get("docs_dir", "docs"),
            ),
            local=LocalSection(
                python=local.get("python", "python3"),
                pythonpath=_tuple(local.get("pythonpath", []), "local.pythonpath"),
            ),
            task_defaults=TaskDefaults(**defaults),
        )
    except KeyError as exc:
        raise TaskForgeError(f"profile {path} is missing field {exc}") from None

    if not SHA_RE.match(profile.repo.base_commit):
        raise TaskForgeError(
            "repo.base_commit must be the full 40-character commit hash, "
            f"got {profile.repo.base_commit!r}"
        )
    if profile.tests.framework != "pytest":
        raise TaskForgeError(
            f"test framework {profile.tests.framework!r} has no adapter yet "
            "(TaskForge ships the pytest adapter)"
        )
    return profile
