"""The novelty gate's behaviour probe: hidden tests are run against upstream.

The probe is what decides features that add no new names (live-run case:
`#rrggbb` colors in click.style) and what catches a feature that upstream
already shipped under a different name.
"""

from __future__ import annotations

import subprocess
import textwrap

from taskforge.novelty import behaviour_probe, combine

FEATURE = {
    "tests/test_taskforge_probe.py": textwrap.dedent('''
        from toylib import greet


        def test_excited():
            """R1: excited greeting."""
            assert greet("Ann", excited=True) == "Hello, Ann!!!"


        def test_whisper():
            """R2: whispered greeting."""
            assert greet("Ann", whisper=True) == "hello, ann"


        def test_needs_fixture(no_such_fixture):
            """R3: cannot run anywhere."""
            assert no_such_fixture
    '''),
}
EXCITED = "tests/test_taskforge_probe.py::test_excited"
WHISPER = "tests/test_taskforge_probe.py::test_whisper"
BROKEN = "tests/test_taskforge_probe.py::test_needs_fixture"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def _upstream_with_excited(toy_repo, tmp_path):
    """A clone whose main gained `excited` (under the same behaviour) after the base."""
    repo, base = toy_repo
    upstream = tmp_path / "upstream"
    subprocess.run(["git", "clone", "-q", str(repo), str(upstream)], check=True)
    source = upstream / "src" / "toylib" / "__init__.py"
    source.write_text(source.read_text().replace(
        'def greet(name: str) -> str:\n    """Return a greeting."""\n    return f"Hello, {name}!"',
        'def greet(name: str, excited: bool = False) -> str:\n'
        '    """Return a greeting."""\n'
        '    return f"Hello, {name}!" + ("!!" if excited else "")',
    ))
    _git(upstream, "commit", "-q", "-am", "upstream: excited greetings")
    return upstream, base, _git(upstream, "rev-parse", "HEAD")


def test_probe_flags_behaviour_that_exists_upstream(toy_repo, toy_profile, tmp_path, local_python):
    upstream, base, head = _upstream_with_excited(toy_repo, tmp_path)
    worktree = tmp_path / "wt" / "probe"

    at_head = behaviour_probe(toy_profile, upstream, worktree, local_python, head, FEATURE, [EXCITED, WHISPER])
    assert at_head["verdict"] == "exists-upstream"  # 1 of 2 hidden tests already pass upstream
    assert at_head["passed_upstream"] == 1 and at_head["examples"] == [EXCITED]

    at_base = behaviour_probe(toy_profile, upstream, worktree, local_python, base, FEATURE, [EXCITED, WHISPER])
    assert at_base["verdict"] == "novel" and at_base["passed_upstream"] == 0

    broken = behaviour_probe(toy_profile, upstream, worktree, local_python, head, FEATURE, [BROKEN])
    assert broken["verdict"] == "inconclusive"  # a test that cannot run proves nothing
    assert broken["not_runnable_upstream"] == 1
    mixed = behaviour_probe(toy_profile, upstream, worktree, local_python, head, FEATURE, [BROKEN, WHISPER])
    assert mixed["verdict"] == "novel"  # the runnable half still fails upstream

    # The probe leaves the worktree clean for the next task.
    assert _git(worktree, "status", "--porcelain") == ""


def test_combine_names_and_behaviour():
    assert combine("exists-upstream", {"verdict": "novel"}) == ("fail", "exists-upstream")
    assert combine("inconclusive", None) == ("warn", "inconclusive")
    assert combine("inconclusive", {"verdict": "novel"}) == ("pass", "novel (behaviour)")
    assert combine("novel", {"verdict": "novel"}) == ("pass", "novel")
    assert combine("novel", {"verdict": "exists-upstream"}) == ("fail", "exists-upstream (behaviour)")
    assert combine("novel", {"verdict": "partial"})[0] == "warn"
    assert combine("novel", {"verdict": "inconclusive"}) == ("pass", "novel")
