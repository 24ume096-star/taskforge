"""Fixtures: a tiny git repository + profile so the whole pipeline can be
exercised quickly and offline (the test interpreter doubles as the project's
test interpreter via TASKFORGE_LOCAL_PYTHON)."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

TOY_FILES = {
    "pyproject.toml": """
        [project]
        name = "toylib"
        version = "0.1.0"
    """,
    "CHANGES.md": """
        ## Version 0.1.0

        - First release.
    """,
    "src/toylib/__init__.py": '''
        """A tiny library used to test TaskForge."""


        def greet(name: str) -> str:
            """Return a greeting."""
            return f"Hello, {name}!"


        def shout(text: str) -> str:
            return text.upper()
    ''',
    "tests/conftest.py": """
        import pytest


        @pytest.fixture
        def who():
            return "world"
    """,
    "tests/test_greet.py": """
        from toylib import greet, shout


        def test_greet(who):
            assert greet(who) == "Hello, world!"


        def test_shout():
            assert shout("hi") == "HI"
    """,
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(scope="session")
def toy_repo(tmp_path_factory) -> tuple[Path, str]:
    repo = tmp_path_factory.mktemp("toyrepo")
    for rel, content in TOY_FILES.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "toy")
    return repo, git(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="session")
def toy_profile(toy_repo, tmp_path_factory):
    from taskforge.config import load_profile

    repo, sha = toy_repo
    path = tmp_path_factory.mktemp("profile") / "toy.toml"
    path.write_text(textwrap.dedent(f'''
        [repo]
        id = "toy"
        name = "example/toylib"
        url = "{repo}"
        base_ref = "v0.1.0"
        base_commit = "{sha}"
        upstream_branch = "main"
        license = "MIT"
        language = "python"
        package = "toylib"

        [environment]
        base_image = "ubuntu:24.04"
        apt_packages = ["git", "python3", "python3-venv"]
        venv = "/opt/venv"
        pip_requirements = ["pytest==9.0.2"]
        install_command = "pip install -e /app"

        [tests]
        framework = "pytest"
        test_dir = "tests"
        pytest_targets = ["tests"]
        per_test_timeout_sec = 20
        pytest_timeout_sec = 300
        baseline_runs = 1
        pytest_ini = """
        [pytest]
        filterwarnings =
            error
        """

        [analysis]
        source_root = "src/toylib"
        source_files = ["__init__.py"]
        changelog = "CHANGES.md"

        [local]
        python = "python3"
        pythonpath = ["src"]
    '''))
    return load_profile(path)


@pytest.fixture
def local_python(monkeypatch):
    monkeypatch.setenv("TASKFORGE_LOCAL_PYTHON", sys.executable)
    return sys.executable
