"""Static quality gates for blueprints: traceability, instruction quality,
hidden-requirement detection, leakage and patch hygiene."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any

from taskforge.blueprint import Blueprint
from taskforge.config import Profile

REQ_TAG_RE = re.compile(r"^\s*(R\d+(?:\s*,\s*R\d+)*)\s*:")
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
# Terminal control sequences, as a raw ESC character or as the escape an
# instruction writes in prose (`\x1b[31m`, `\033[0m`). They are formatting, not
# words: without this, the final "m" of "\x1b[0m" glues onto the next word and
# "\x1b[31mlist" scores as the unknown word "mlist".
ANSI_CSI_RE = re.compile(r"(?:\x1b|\\x1b|\\033|\\e)\[[0-9;?]*[A-Za-z]")


def _words(text: str) -> list[str]:
    return WORD_RE.findall(ANSI_CSI_RE.sub(" ", text))
FORBIDDEN_IN_INSTRUCTION = ("fail_to_pass", "pass_to_pass", "taskforge", "hidden test")


@dataclass
class LintResult:
    status: str  # pass | warn | fail
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- tests


def iter_test_functions(tree: ast.Module):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node.name, node
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    yield f"{node.name}.{item.name}", item


def test_requirement_tags(source: str) -> dict[str, list[str]]:
    """Map each test function to the requirement ids at the start of its docstring."""
    tree = ast.parse(source)
    tags: dict[str, list[str]] = {}
    for name, node in iter_test_functions(tree):
        doc = ast.get_docstring(node) or ""
        match = REQ_TAG_RE.match(doc)
        tags[name] = [t.strip() for t in match.group(1).split(",")] if match else []
    return tags


def traceability(blueprint: Blueprint) -> LintResult:
    req_ids = blueprint.spec.requirement_ids
    coverage: dict[str, list[str]] = {r: [] for r in req_ids}
    untagged: list[str] = []
    unknown: dict[str, list[str]] = {}
    n_tests = 0
    for rel, source in blueprint.feature_tests.items():
        for test, tags in test_requirement_tags(source).items():
            n_tests += 1
            if not tags:
                untagged.append(test)
            for tag in tags:
                if tag in coverage:
                    coverage[tag].append(test)
                else:
                    unknown.setdefault(test, []).append(tag)
    uncovered = [r for r, tests in coverage.items() if not tests]
    data = {
        "tests": n_tests,
        "requirements": len(req_ids),
        "coverage": coverage,
        "untagged_tests": untagged,
        "unknown_tags": unknown,
        "uncovered_requirements": uncovered,
    }
    problems = []
    if untagged:
        problems.append(f"{len(untagged)} tests without requirement tags")
    if unknown:
        problems.append(f"{len(unknown)} tests reference unknown requirement ids")
    if uncovered:
        problems.append(f"requirements without tests: {', '.join(uncovered)}")
    if problems:
        return LintResult("fail", "; ".join(problems), data)
    return LintResult(
        "pass",
        f"{n_tests} tests trace to {len(req_ids)} requirements; every requirement is tested",
        data,
    )


# ------------------------------------------------------------ hidden requirements


def _string_value(node: ast.AST, constants: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _string_value(node.left, constants)
        right = _string_value(node.right, constants)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                inner = _string_value(value.value, constants)
                parts.append(inner if inner is not None else "\0")
        return "".join(parts)
    return None


def expected_literals(source: str) -> list[str]:
    """String literals a test asserts on (compare operands, raises(match=))."""
    tree = ast.parse(source)
    constants: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            value = _string_value(node.value, constants)
            if value is not None:
                constants[node.targets[0].id] = value
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            for sub in ast.walk(node.test):
                if isinstance(sub, ast.Compare):
                    for operand in (sub.left, *sub.comparators):
                        value = _string_value(operand, constants)
                        if value:
                            found.append(value)
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "match":
                    value = _string_value(keyword.value, constants)
                    if value:
                        found.append(value)
    return found


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fragments(literal: str) -> list[str]:
    """Split a literal into checkable fragments (lines; f-string holes)."""
    fragments = []
    for line in literal.split("\n"):
        for piece in line.split("\0"):
            piece = _normalize(piece)
            if len(piece) >= 12:
                fragments.append(piece)
    return fragments


def _own_templates(tree: ast.AST) -> list[re.Pattern[str]]:
    """Regexes for the strings a test's own code produces (f-strings become
    patterns with wildcards), e.g. ``f"parent saw {name}"`` -> ``parent saw .+``."""
    patterns = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts, literal_chars = [], 0
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    text = _normalize(value.value)
                    literal_chars += len(text)
                    parts.append(re.escape(text))
                else:
                    parts.append(".+?")
            if literal_chars >= 4:
                patterns.append(re.compile("".join(parts).replace("\\ ", "\\s*")))
    return patterns


PLACEHOLDER_RE = re.compile(r"<[A-Za-z_][\w ./-]*>")


def instruction_templates(instruction: str) -> list[re.Pattern[str]]:
    """Message templates written with <placeholders> in the instruction,
    e.g. ``Option <option> requires option <other>.``, as regexes."""
    patterns = []
    for line in instruction.splitlines():
        for chunk in re.findall(r"`([^`]+)`", line) or [line]:
            if not PLACEHOLDER_RE.search(chunk):
                continue
            pieces = PLACEHOLDER_RE.split(_normalize(chunk))
            literal = "".join(pieces)
            if len(literal.strip()) < 8:
                continue
            patterns.append(re.compile(".+?".join(re.escape(p) for p in pieces)))
    return patterns


def hidden_requirements(blueprint: Blueprint, corpus: str) -> LintResult:
    """Flag asserted texts that neither the instruction nor existing behaviour explains.

    A fragment is explained when it appears verbatim in the instruction, in the
    repository at the base commit (existing behaviour, e.g. 'Usage:' lines), or
    in the non-assert code of the test itself (values the test's own command
    echoes); when it matches a message template the instruction writes with
    <placeholders>; or when at least 80% of its words appear in the instruction
    or in the test's own code.
    """
    instruction = _normalize(blueprint.instruction)
    instruction_words = {w.lower() for w in _words(blueprint.instruction)}
    message_templates = instruction_templates(blueprint.instruction)
    corpus_norm = _normalize(corpus)
    unexplained: list[dict[str, Any]] = []
    checked = 0
    for rel, source in blueprint.feature_tests.items():
        tree = ast.parse(source)
        for node in ast.walk(tree):  # drop asserts to get the test's own code
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                node.body = [s for s in node.body if not isinstance(s, ast.Assert)]
        own_code = _normalize(ast.unparse(tree))
        own_words = {w.lower() for w in _words(own_code)}
        templates = _own_templates(tree) + message_templates
        known_words = instruction_words | own_words
        for literal in expected_literals(source):
            for fragment in _fragments(literal):
                checked += 1
                if fragment in instruction or fragment in corpus_norm or fragment in own_code:
                    continue
                if any(t.search(fragment) for t in templates):
                    continue
                words = [w.lower() for w in _words(fragment)]
                # Words of the test's own command (names, inputs) are explained
                # by the test itself; the rest must come from the instruction.
                score = sum(w in known_words for w in words) / len(words) if words else 1.0
                if score >= 0.8:
                    continue
                unexplained.append({"file": rel, "fragment": fragment, "word_coverage": round(score, 2)})
    data = {"fragments_checked": checked, "unexplained": unexplained}
    if unexplained:
        return LintResult(
            "warn",
            f"{len(unexplained)}/{checked} asserted text fragments are not explained by the instruction",
            data,
        )
    return LintResult("pass", f"all {checked} asserted text fragments are specified or pre-existing", data)


# ------------------------------------------------------------------- instruction


def _added_code_lines(patch: str) -> list[str]:
    lines = []
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            text = line[1:].strip()
            if len(text) >= 30 and not text.startswith(("#", '"', "'", "-", "*", ":", "..")):
                lines.append(text)
    return lines


def instruction_quality(blueprint: Blueprint) -> LintResult:
    text = blueprint.instruction
    lowered = text.lower()
    problems: list[str] = []
    warnings: list[str] = []
    if not text.lstrip().startswith("# "):
        problems.append("instruction must start with a '# ' title")
    if "## requirements" not in lowered:
        problems.append("instruction has no '## Requirements' section")
    missing_ids = [
        r for r in blueprint.spec.requirement_ids
        if not re.search(rf"(^|\W){re.escape(r)}(\W|$)", text)
    ]
    if missing_ids:
        problems.append(f"requirement ids not described: {', '.join(missing_ids)}")
    for word in FORBIDDEN_IN_INSTRUCTION:
        if word in lowered:
            problems.append(f"instruction mentions {word!r}")
    for rel in blueprint.feature_tests:
        name = rel.rsplit("/", 1)[-1]
        if name in text:
            problems.append(f"instruction names the hidden test file {name}")
    if len(text) < 1500:
        warnings.append(f"instruction is short ({len(text)} chars)")
    if len(text) > 20000:
        warnings.append(f"instruction is very long ({len(text)} chars)")
    leaked = [line for line in _added_code_lines(blueprint.solution_patch) if line in text]
    if len(leaked) >= 8:
        problems.append(f"instruction contains {len(leaked)} lines of the reference solution")
    elif len(leaked) >= 3:
        warnings.append(f"instruction repeats {len(leaked)} lines of the reference solution")
    data = {
        "chars": len(text),
        "words": len(text.split()),
        "requirements_described": len(blueprint.spec.requirement_ids) - len(missing_ids),
        "solution_lines_in_instruction": leaked,
        "warnings": warnings,
    }
    if problems:
        return LintResult("fail", "; ".join(problems + warnings), data)
    if warnings:
        return LintResult("warn", "; ".join(warnings), data)
    return LintResult(
        "pass",
        f"{len(text.split())} words, all {len(blueprint.spec.requirement_ids)} requirements described, no leakage",
        data,
    )


# ------------------------------------------------------------------------- patch


def patch_hygiene(profile: Profile, blueprint: Blueprint) -> LintResult:
    files = []
    for line in blueprint.solution_patch.splitlines():
        if line.startswith("diff --git "):
            path = line.split()[-1]
            files.append(path[2:] if path.startswith("b/") else path)
    test_prefix = profile.tests.test_dir.rstrip("/") + "/"
    source_prefix = profile.analysis.source_root.rstrip("/") + "/"
    touched_tests = [f for f in files if f.startswith(test_prefix)]
    source_files = [f for f in files if f.startswith(source_prefix)]
    binary = "GIT binary patch" in blueprint.solution_patch
    data = {"files": files, "source_files": source_files}
    problems = []
    if touched_tests:
        problems.append(f"solution modifies test files: {', '.join(touched_tests)}")
    if not source_files:
        problems.append(f"solution changes no file under {source_prefix}")
    if binary:
        problems.append("solution contains a binary patch")
    if problems:
        return LintResult("fail", "; ".join(problems), data)
    return LintResult("pass", f"touches {len(files)} files ({len(source_files)} source), no tests", data)
