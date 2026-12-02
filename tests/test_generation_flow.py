"""The generative pipeline end to end with a recorded (replayed) model.

The transcript below plays the model: it proposes a spec, first returns a
broken edit (exercising the repair loop), then a correct implementation, then
the tests, then a clean review. Everything else is the real pipeline: edit
block application, regression runs, capture, gauntlet, mutation testing.
"""

from __future__ import annotations

import json
import textwrap

from taskforge.generate import GenerationContext, generate_task
from taskforge.llm import CallRecorder
from taskforge.llm.replay import ReplayClient
from taskforge.runners import LocalBackend

INSTRUCTION = textwrap.dedent("""
    # Excited greetings for toylib

    You are working in the repository of toylib, checked out at v0.1.0 in /app.
    The source is in src/toylib/ and the tests in tests/.

    ## Goal

    Users want an enthusiastic variant of the greeting without formatting it themselves.

    ## Requirements

    ### R1. The `excited` flag

    `toylib.greet(name, excited=False)` accepts a new keyword argument `excited`.
    When it is true the greeting ends with three exclamation marks:
    `greet("Ann", excited=True)` returns `Hello, Ann!!!`.

    ### R2. Default behaviour

    Without `excited` (or with `excited=False`) the function returns exactly what it
    returns today, for example `Hello, world!`.

    ## Example

    ```python
    >>> import toylib
    >>> toylib.greet("Ann", excited=True)
    'Hello, Ann!!!'
    ```

    ## Constraints

    - Keep every existing behaviour that is not mentioned above unchanged; the existing
      test suite must keep passing.
    - Do not add new third-party dependencies.
""").strip() + "\n" + ("\nThis paragraph pads the instruction to a realistic length. " * 20)

SPEC = {
    "task_id": "toy-excited-greeting",
    "title": "Excited greetings",
    "summary": "greet() gains an excited flag.",
    "category": "feature",
    "difficulty_hint": "easy",
    "taxonomy": {"subsystem": "parameter-types", "change_kind": "extend-existing-api",
                 "interaction": "value-conversion", "rule_type": "formatting"},
    "public_api": ["toylib.greet(name, excited=False)"],
    "new_identifiers": ["excited"],
    "requirements": [{"id": "R1", "title": "excited flag", "text": "..."},
                     {"id": "R2", "title": "default unchanged", "text": "..."}],
}

BAD_EDIT = """src/toylib/__init__.py
<<<<<<< SEARCH
def greet(name):
=======
def greet(name, excited=False):
>>>>>>> REPLACE
"""

GOOD_EDIT = '''src/toylib/__init__.py
<<<<<<< SEARCH
def greet(name: str) -> str:
    """Return a greeting."""
    return f"Hello, {name}!"
=======
def greet(name: str, excited: bool = False) -> str:
    """Return a greeting, with three exclamation marks when ``excited``."""
    if excited:
        return f"Hello, {name}!!!"
    return f"Hello, {name}!"
>>>>>>> REPLACE

CHANGES.md
<<<<<<< SEARCH
## Version 0.1.0
=======
## Unreleased

- `greet()` accepts `excited`.

## Version 0.1.0
>>>>>>> REPLACE
'''

TESTS = '''tests/test_taskforge_excited_greeting.py
```python
import pytest

import toylib


@pytest.mark.parametrize("name", ["Ann", "Bo", "Zoe"])
def test_excited(name):
    """R1: excited greetings end with three exclamation marks."""
    assert toylib.greet(name, excited=True) == f"Hello, {name}!!!"


def test_explicit_false(who):
    """R2: excited=False keeps the plain greeting."""
    assert toylib.greet(who, excited=False) == "Hello, world!"


def test_positional_flag():
    """R1: the flag can be passed positionally too."""
    assert toylib.greet("Cy", True) == "Hello, Cy!!!"
```
'''


HARDENED = TESTS.replace(
    "\n```\n",
    '''

def test_default_is_plain():
    """R2: without the flag the greeting is unchanged."""
    assert toylib.greet("Dee") == "Hello, Dee!"
```

```json
{"equivalent": []}
```
''',
)


def write_transcript(directory):
    calls = [
        ("specify", f"```json\n{json.dumps(SPEC)}\n```\n\n<instruction>\n{INSTRUCTION}\n</instruction>\n"),
        ("implement", BAD_EDIT),
        ("implement", GOOD_EDIT),
        ("tests", TESTS),
        ("review", '```json\n{"verdict": "clear", "issues": []}\n```'),
    ]
    directory.mkdir(parents=True)
    for index, (stage, response) in enumerate(calls, 1):
        (directory / f"{index:03d}-{stage}.json").write_text(
            json.dumps({"stage": stage, "model": "recorded-model", "response": response})
        )


def test_generate_task_with_replayed_model(toy_profile, tmp_path, local_python):
    transcript = tmp_path / "transcript"
    write_transcript(transcript)
    local = LocalBackend(toy_profile, tmp_path / "ws")
    local.prepare()
    p2p = sorted(n for n, o in local.inventory().outcomes.items() if o == "passed")
    llm = CallRecorder(ReplayClient(transcript), tmp_path / "recorded")
    ctx = GenerationContext(
        profile=toy_profile, local=local, llm=llm, pass_to_pass=p2p,
        tasks_root=tmp_path / "tasks", evidence_root=tmp_path / "evidence",
        blueprints_root=tmp_path / "blueprints", run_dir=tmp_path / "run",
    )
    proposal = {"id": "excited-greeting", "touched_files": ["src/toylib/__init__.py"],
                "taxonomy": SPEC["taxonomy"], "new_identifiers": ["excited"]}

    blueprint = generate_task(ctx, proposal)

    assert blueprint.task_id == "toy-excited-greeting"
    assert "excited: bool = False" in blueprint.solution_patch
    assert "tests/" not in "".join(l for l in blueprint.solution_patch.splitlines() if l.startswith("+++"))
    log = json.loads((tmp_path / "run" / "generation-log.json").read_text())
    stages = [(e["stage"], e["outcome"]) for e in log]
    assert ("implement", "retry") in stages and ("implement", "ok") in stages
    assert stages[-1] == ("done", "accepted")
    validation = json.loads((tmp_path / "evidence" / "toy" / "toy-excited-greeting" / "validation.json").read_text())
    assert validation["verdict"] == "accepted"
    assert validation["mutation"]["score"] >= 0.75
    assert len(validation["fail_to_pass"]) == 5
    # Every call was recorded, so the run can itself be replayed.
    assert len(list((tmp_path / "recorded").glob("*.json"))) == 5


def test_harden_response_parsing(toy_profile, tmp_path, local_python):
    from taskforge.generate import harden_tests

    transcript = tmp_path / "t"
    transcript.mkdir()
    (transcript / "001-harden.json").write_text(json.dumps({"stage": "harden", "response": HARDENED}))
    ctx = GenerationContext(
        profile=toy_profile, local=None, llm=ReplayClient(transcript), pass_to_pass=[],
        tasks_root=tmp_path, evidence_root=tmp_path, blueprints_root=tmp_path, run_dir=tmp_path / "run",
    )
    tests, equivalent = harden_tests(ctx, INSTRUCTION, "tests/test_taskforge_excited_greeting.py", "old", [])
    assert "def test_default_is_plain" in tests
    assert equivalent == []
