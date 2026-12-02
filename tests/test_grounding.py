"""Execution-grounded review: the reviewer's claims about today's behaviour are
run on the base commit before the instruction is revised."""

from __future__ import annotations

import json

from taskforge.generate import GenerationContext, review_instruction
from taskforge.grounding import claim_holds
from taskforge.llm import CallRecorder
from taskforge.llm.replay import ReplayClient
from taskforge.runners import LocalBackend


def test_claim_holds_judges_values_and_exceptions():
    returned = {"raised": None, "repr": "'Hello, x!'"}
    raised = {"raised": "ValueError", "message": "Unknown color True", "mro": ["ValueError", "Exception"]}
    assert claim_holds("'Hello, x!'", returned) is True
    assert claim_holds('returns "Hello, x!"', returned) is True
    assert claim_holds("'Hi, x'", returned) is False
    assert claim_holds("ValueError: Unknown color True", raised) is True
    assert claim_holds("raises Exception", raised) is True  # superclasses count
    assert claim_holds("TypeError: bad", raised) is False
    # The live-run case: the reviewer believed fg=True renders palette index 1.
    assert claim_holds("'\\x1b[38;5;1mx\\x1b[0m'", raised) is False
    assert claim_holds("ValueError", returned) is False
    assert claim_holds("<object at 0x1>", {"raised": None, "repr": "<object at 0x2>"}) is None
    assert claim_holds("'x'", {"invalid": "SyntaxError"}) is None
    # Exception classes without a telltale suffix, and reprs that look like calls.
    bad = {"raised": "BadParameter", "message": "'x' is not one of 'a'.",
           "mro": ["BadParameter", "UsageError", "ClickException", "Exception"]}
    assert claim_holds("BadParameter: 'x' is not one of 'a'.", bad) is True
    assert claim_holds("raises UsageError", bad) is True
    assert claim_holds("raises NoSuchOption", bad) is False
    item = {"raised": None, "repr": "CompletionItem(value='a', help=None)"}
    assert claim_holds("CompletionItem(value='a', help=None)", item) is True
    assert claim_holds("CompletionItem(value='b', help=None)", item) is None  # not refuted on a guess


REVIEW = {
    "verdict": "needs_changes",
    "issues": [
        {"test": "test_greeting", "problem": "Today greet() says Hi, so the new text is unspecified.",
         "fix": "state the greeting", "base_claims": [{"code": "import toylib\ntoylib.greet('x')",
                                                      "expect": "'Hi, x'"}]},
        {"test": "test_shout", "problem": "Upper-casing is not described.", "fix": "describe shout",
         "base_claims": [{"code": "import toylib; toylib.shout('a')", "expect": "'A'"}]},
        {"test": "test_order", "problem": "Ordering is unspecified.", "fix": "specify the order"},
    ],
}


def test_review_drops_issues_whose_claims_are_false(toy_profile, tmp_path, local_python):
    transcript = tmp_path / "transcript"
    transcript.mkdir()
    (transcript / "001-review.json").write_text(json.dumps(
        {"stage": "review", "response": f"```json\n{json.dumps(REVIEW)}\n```"}))
    (transcript / "002-revise.json").write_text(json.dumps(
        {"stage": "revise", "response": "<instruction>\n# Revised\n</instruction>"}))
    local = LocalBackend(toy_profile, tmp_path / "ws")
    local.prepare()
    ctx = GenerationContext(
        profile=toy_profile, local=local, llm=CallRecorder(ReplayClient(transcript), tmp_path / "rec"),
        pass_to_pass=[], tasks_root=tmp_path, evidence_root=tmp_path, blueprints_root=tmp_path,
        run_dir=tmp_path / "run",
    )

    instruction, issues = review_instruction(ctx, "# Original\n", "def test_x(): pass\n", task_id="toy")

    assert instruction == "# Revised\n"
    assert [i["test"] for i in issues] == ["test_shout", "test_order"]  # false premise dropped
    assert issues[0]["base_claims"][0]["holds"] is True
    log = json.loads((tmp_path / "run" / "generation-log.json").read_text())
    refuted = [e for e in log if (e["stage"], e["outcome"]) == ("review", "refuted")]
    assert refuted and "test_greeting" in refuted[0]["detail"] and "Hello, x!" in refuted[0]["detail"]
    revise = json.loads(next((tmp_path / "rec").glob("*-revise.json")).read_text())
    # The reviser is told what the base commit actually does, including the refuted case.
    assert "returns 'Hello, x!'" in revise["prompt"] and "returns 'A'" in revise["prompt"]
    assert "test_greeting" not in revise["prompt"]


def test_review_with_only_false_claims_keeps_the_instruction(toy_profile, tmp_path, local_python):
    review = {"verdict": "needs_changes", "issues": [REVIEW["issues"][0]]}
    transcript = tmp_path / "transcript"
    transcript.mkdir()
    (transcript / "001-review.json").write_text(json.dumps(
        {"stage": "review", "response": f"```json\n{json.dumps(review)}\n```"}))
    local = LocalBackend(toy_profile, tmp_path / "ws")
    local.prepare()
    ctx = GenerationContext(
        profile=toy_profile, local=local, llm=ReplayClient(transcript), pass_to_pass=[],
        tasks_root=tmp_path, evidence_root=tmp_path, blueprints_root=tmp_path, run_dir=tmp_path / "run",
    )
    # No revise call happens: the transcript has none, so one would raise.
    assert review_instruction(ctx, "# Original\n", "", task_id="toy") == ("# Original\n", [])
