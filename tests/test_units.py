"""Unit tests for the deterministic building blocks."""

from __future__ import annotations

import json
import textwrap

import pytest

from taskforge import gitops, lints, mutation, taxonomy
from taskforge.blueprint import Blueprint, Spec
from taskforge.editblocks import apply_edit_blocks, parse_edit_blocks
from taskforge.llm.base import extract_file, extract_json


# ----------------------------------------------------------------- edit blocks


def test_edit_blocks_parse_and_apply(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x = 1\ny = 2   \nz = 3\n")
    text = textwrap.dedent("""
        Here is the change.

        ```python
        pkg/a.py
        <<<<<<< SEARCH
        y = 2
        =======
        y = 20
        >>>>>>> REPLACE
        ```

        pkg/new.py
        <<<<<<< SEARCH
        =======
        def f():
            return 1
        >>>>>>> REPLACE
    """)
    blocks = parse_edit_blocks(text)
    assert [b.path for b in blocks] == ["pkg/a.py", "pkg/new.py"]
    assert apply_edit_blocks(tmp_path, blocks) == []
    assert (tmp_path / "pkg" / "a.py").read_text() == "x = 1\ny = 20\nz = 3\n"
    assert "return 1" in (tmp_path / "pkg" / "new.py").read_text()


def test_edit_block_failures_are_explained(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\na = 1\n")
    blocks = parse_edit_blocks("a.py\n<<<<<<< SEARCH\na = 1\n=======\na = 2\n>>>>>>> REPLACE\n"
                               "a.py\n<<<<<<< SEARCH\nb = 9\n=======\nb = 1\n>>>>>>> REPLACE\n")
    failures = apply_edit_blocks(tmp_path, blocks)
    assert "matches 2 places" in failures[0].reason
    assert "not found" in failures[1].reason
    assert apply_edit_blocks(tmp_path, parse_edit_blocks(
        "../x.py\n<<<<<<< SEARCH\n=======\nx\n>>>>>>> REPLACE\n"))[0].reason.startswith("path must")


# ------------------------------------------------------------------ llm parsing


def test_extract_json_variants():
    assert extract_json('text\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('prefix [1, 2] suffix') == [1, 2]
    with pytest.raises(Exception):
        extract_json("nothing here")


def test_extract_file_prefers_named_block():
    text = "tests/test_x.py\n```python\nA = 1\n```\n\nother\n```python\nB = 2222222\n```"
    assert extract_file(text, "tests/test_x.py") == "A = 1\n"


# ------------------------------------------------------------------------ lints


TEST_SOURCE = textwrap.dedent('''
    import click

    TAIL = "is not valid."

    def test_one(runner):
        """R1: does one thing."""
        result = runner.invoke(cli, ["--x", "abc"])
        assert result.output == "Error: 'abc' " + TAIL

    def test_two():
        """R1, R2: does two things."""
        assert "Option '--a' requires option '--b'." in out

    def test_untagged():
        """No tag here."""
''')


def _blueprint(tmp_path, instruction: str, tests: str = TEST_SOURCE) -> Blueprint:
    spec = Spec.from_dict({
        "task_id": "toy-x", "title": "X", "summary": "s",
        "taxonomy": {"subsystem": "parameter-types", "change_kind": "new-public-api",
                     "interaction": "value-conversion", "rule_type": "parsing-grammar"},
        "requirements": [{"id": "R1", "title": "a"}, {"id": "R2", "title": "b"}, {"id": "R3", "title": "c"}],
        "feature_test_file": "tests/test_taskforge_x.py",
    })
    return Blueprint(tmp_path, spec, instruction, "diff --git a/src/x.py b/src/x.py\n",
                     {"tests/test_taskforge_x.py": tests}, {})


def test_traceability_reports_gaps(tmp_path):
    result = lints.traceability(_blueprint(tmp_path, "# T\n"))
    assert result.status == "fail"
    assert result.data["untagged_tests"] == ["test_untagged"]
    assert result.data["uncovered_requirements"] == ["R3"]
    assert result.data["coverage"]["R1"] == ["test_one", "test_two"]


def test_hidden_requirements_uses_templates(tmp_path):
    specified = "## Requirements\nFails with `<value> is not valid.` and `Option <a> requires option <b>.`\n"
    assert lints.hidden_requirements(_blueprint(tmp_path, specified), corpus="").status == "pass"
    vague = "## Requirements\nIt should fail somehow.\n"
    result = lints.hidden_requirements(_blueprint(tmp_path, vague), corpus="")
    assert result.status == "warn"
    assert any("requires option" in u["fragment"] for u in result.data["unexplained"])


ANSI_TESTS = textwrap.dedent('''
    import click

    def test_secho(runner):
        """R1: secho styles each message."""
        click.secho("list", bg=[0, 128, 0])
        assert out == "\\x1b[48;2;0;128;0mlist\\x1b[0m"

    def test_secret():
        """R1: something the instruction never mentions."""
        assert out == "\\x1b[1mundocumented fallback\\x1b[0m"
''')


def test_hidden_requirements_ignores_ansi_escapes(tmp_path):
    # Regression from the live DeepSeek run: the "m" ending "\x1b[...m" glued onto
    # the message and "list" was scored as the unknown word "mlist".
    instruction = "## Requirements\nAn RGB background emits `ESC[48;2;<R>;<G>;<B>m`.\n"
    result = lints.hidden_requirements(_blueprint(tmp_path, instruction, ANSI_TESTS), corpus="")
    fragments = [u["fragment"] for u in result.data["unexplained"]]
    assert fragments == ["\x1b[1mundocumented fallback\x1b[0m"]  # words never specified still warn
    assert lints._words("'\\x1b[31mred\\x1b[0m' and \x1b[1mbold") == ["red", "and", "bold"]


def test_instruction_quality_flags_leaks(tmp_path):
    bp = _blueprint(tmp_path, "# Title\n\n## Requirements\nR1 R2 R3 see tests/test_taskforge_x.py and fail_to_pass\n")
    result = lints.instruction_quality(bp)
    assert result.status == "fail"
    assert "hidden test file" in result.detail and "fail_to_pass" in result.detail


# --------------------------------------------------------------------- mutation


def test_mutants_only_on_added_lines():
    source = textwrap.dedent("""
        def f(x, y):
            if x > 0 and y:
                return x + 1
            raise ValueError("no")

        def untouched(a):
            return a == 1
    """).lstrip()
    mutants = mutation.generate_mutants("m.py", source, added_lines={2, 3, 4})
    operators = {m.operator for m in mutants}
    assert {"compare-flip", "boolop-swap", "condition-negate", "return-none", "raise-removal",
            "arith-swap", "int-change"} <= operators
    assert all(m.line in {2, 3, 4} for m in mutants)
    for m in mutants:
        compile(m.mutated_source, "m.py", "exec")


def test_added_lines_by_file():
    patch = textwrap.dedent("""
        diff --git a/a.py b/a.py
        --- a/a.py
        +++ b/a.py
        @@ -1,3 +1,4 @@
         one
        -two
        +TWO
        +three
         four
    """).lstrip()
    assert gitops.added_lines_by_file(patch) == {"a.py": {2, 3}}


# --------------------------------------------------------------------- taxonomy


def test_variation_and_selection():
    a = {"id": "a", "title": "aliases for commands", "taxonomy": {"subsystem": "command-dispatch",
         "change_kind": "extend-existing-api", "interaction": "command-resolution", "rule_type": "name-resolution"}}
    b = dict(a, id="b", title="aliases for groups")
    c = {"id": "c", "title": "duration parsing type", "taxonomy": {"subsystem": "parameter-types",
         "change_kind": "new-public-api", "interaction": "value-conversion", "rule_type": "parsing-grammar"}}
    picked = taxonomy.select_diverse([a, b, c], 2)
    assert {p["id"] for p in picked} == {"a", "c"} or {p["id"] for p in picked} == {"b", "c"}
    report = taxonomy.variation_report([a, c])
    assert report["min_distance"] > 0.6
    assert taxonomy.validate_taxonomy({"subsystem": "nope"})
