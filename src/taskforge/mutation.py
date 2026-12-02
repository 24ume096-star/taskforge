"""Patch-scoped mutation testing.

Mutants are generated only on the lines the reference solution adds, so the
score answers one question: do the hidden feature tests detect a deliberately
broken implementation of *this feature*? Each mutant is a single AST-level
change (flipped comparison, negated condition, swapped boolean operator,
altered constant, dropped raise/call, return None, ...). A mutant is *killed*
when a graded test stops passing (failure, error or timeout): first the hidden
feature test files are run alone (fast); survivors then get the full grading
suite, so a mutant caught only by the regression tests also counts as killed.
The report gives both the overall score and the feature-tests-only score.
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator

from taskforge import gitops
from taskforge.util import LOG, Timer

COMPARE_SWAP = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE, ast.GtE: ast.Lt,
    ast.Gt: ast.LtE, ast.LtE: ast.Gt,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}


@dataclass
class Mutant:
    id: str
    file: str
    line: int
    operator: str
    original: str
    replacement: str
    mutated_source: str

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("mutated_source")
        return data


class _Positions:
    """Convert (line, utf-8 column) AST positions to string offsets."""

    def __init__(self, source: str):
        self.source = source
        self.lines = source.splitlines(keepends=True)
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line))

    def offset(self, lineno: int, col_utf8: int) -> int:
        line = self.lines[lineno - 1]
        prefix = line.encode("utf-8")[:col_utf8].decode("utf-8", "ignore")
        return self.starts[lineno - 1] + len(prefix)

    def span(self, node: ast.AST) -> tuple[int, int]:
        return (
            self.offset(node.lineno, node.col_offset),
            self.offset(node.end_lineno, node.end_col_offset),
        )


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def _candidates(tree: ast.AST, source: str, added: set[int]) -> Iterator[tuple[ast.AST, str, str]]:
    """Yield (node, operator, replacement source) for nodes on added lines."""
    skip = _docstring_nodes(tree)
    formatted: set[int] = set()
    annotations: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            formatted.update(id(n) for n in ast.walk(node))
        for attr in ("annotation", "returns"):
            ann = getattr(node, attr, None)
            if isinstance(ann, ast.AST):
                annotations.update(id(n) for n in ast.walk(ann))

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if lineno is None or lineno not in added or id(node) in skip or id(node) in annotations:
            continue
        segment = ast.get_source_segment(source, node)
        if segment is None:
            continue

        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE_SWAP:
            flipped = ast.Compare(node.left, [COMPARE_SWAP[type(node.ops[0])]()], node.comparators)
            yield node, "compare-flip", f"({ast.unparse(flipped)})"
        elif isinstance(node, ast.BoolOp):
            other = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            yield node, "boolop-swap", f"({ast.unparse(ast.BoolOp(other, node.values))})"
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield node, "not-removal", f"({ast.unparse(node.operand)})"
        elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
            test_src = ast.get_source_segment(source, node.test)
            if test_src is not None:
                yield node.test, "condition-negate", f"(not ({test_src}))"
        elif isinstance(node, ast.Constant) and id(node) not in formatted:
            value = node.value
            if isinstance(value, bool):
                yield node, "bool-flip", repr(not value)
            elif isinstance(value, int):
                yield node, "int-change", repr(value + 1)
            elif isinstance(value, float):
                yield node, "float-change", repr(value + 1.0)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            other = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
            yield node, "arith-swap", f"({ast.unparse(ast.BinOp(node.left, other, node.right))})"
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Add, ast.Sub)):
            other = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
            yield node, "augassign-swap", ast.unparse(ast.AugAssign(node.target, other, node.value))
        elif isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and node.value.value is None
        ):
            yield node, "return-none", "return None"
        elif isinstance(node, ast.Raise):
            yield node, "raise-removal", "pass"
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            yield node, "call-removal", "pass"
        elif isinstance(node, ast.Continue):
            yield node, "continue-to-break", "break"
        elif isinstance(node, ast.Break):
            yield node, "break-to-continue", "continue"


def generate_mutants(rel_path: str, source: str, added_lines: set[int]) -> list[Mutant]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    positions = _Positions(source)
    seen: set[str] = set()
    mutants: list[Mutant] = []
    for node, operator, replacement in _candidates(tree, source, added_lines):
        start, end = positions.span(node)
        original = source[start:end]
        if original == replacement:
            continue
        mutated = source[:start] + replacement + source[end:]
        digest = hashlib.sha1(mutated.encode()).hexdigest()
        if digest in seen:
            continue
        try:
            compile(mutated, rel_path, "exec")
        except SyntaxError:
            continue
        seen.add(digest)
        mutants.append(
            Mutant(
                id=f"{Path(rel_path).stem}:{node.lineno}:{node.col_offset}:{operator}",
                file=rel_path,
                line=node.lineno,
                operator=operator,
                original=original if len(original) < 200 else original[:200] + "...",
                replacement=replacement,
                mutated_source=mutated,
            )
        )
    return mutants


def select(mutants: list[Mutant], limit: int) -> list[Mutant]:
    """Deterministic, evenly spread sample when there are too many mutants."""
    ordered = sorted(mutants, key=lambda m: (m.file, m.line, m.id))
    if len(ordered) <= limit:
        return ordered
    step = len(ordered) / limit
    return [ordered[int(i * step)] for i in range(limit)]


def _failing(run, prefixes: tuple[str, ...]) -> list[tuple[str, str]]:
    """(test id, outcome) of graded tests that did not pass; ``prefixes`` limits
    the check to tests in those files (empty: every graded test)."""
    grading = run.grading or {}
    outcomes = grading.get("outcomes", {})
    graded = [f["id"] for f in grading.get("fail_to_pass", {}).get("failed", [])]
    graded += [f["id"] for f in grading.get("pass_to_pass", {}).get("failed", [])]
    if prefixes:
        ids = [i for i in outcomes if i.startswith(prefixes)]
        return [(i, outcomes[i]) for i in ids if outcomes[i] != "passed"]
    return [(i, outcomes.get(i, "missing")) for i in graded]


def run_mutation_testing(
    local_backend,
    task_dir: Path,
    solution_patch: str,
    feature_files: list[str],
    fail_to_pass: list[str],
    *,
    source_root: str,
    limit: int = 80,
    per_test_timeout: int = 10,
) -> dict[str, Any]:
    """Apply the solution in a scratch worktree, then run each mutant against
    the fail_to_pass tests through the task's own verifier."""
    timer = Timer()
    added = gitops.added_lines_by_file(solution_patch)
    worktree = local_backend.worktree(f"mutation-{task_dir.name}")
    applied = gitops.apply_patch(worktree, task_dir / "solution" / "solution.patch")
    if not applied.ok:
        return {"status": "error", "detail": f"solution does not apply: {applied.tail()}"}

    all_mutants: list[Mutant] = []
    for rel, lines in sorted(added.items()):
        if not rel.endswith(".py") or not rel.startswith(source_root.rstrip("/") + "/"):
            continue
        source = (worktree / rel).read_text()
        all_mutants.extend(generate_mutants(rel, source, lines))
    chosen = select(all_mutants, limit)
    LOG.info("mutation testing %s: %d mutants generated, running %d",
             task_dir.name, len(all_mutants), len(chosen))

    extra_env = {
        "TF_PER_TEST_TIMEOUT_SEC": str(per_test_timeout),
        "TF_PYTEST_TIMEOUT_SEC": str(max(120, per_test_timeout * 20)),
    }
    results = []
    killed = survived = errors = killed_by_feature = 0
    prefixes = tuple(f"{f}::" for f in feature_files)
    for mutant in chosen:
        path = worktree / mutant.file
        original = path.read_text()
        path.write_text(mutant.mutated_source)
        try:
            # Fast pass: only the hidden feature test files.
            run = local_backend.run_in_worktree(
                worktree, task_dir, mode="mutant", apply_solution=False,
                targets=feature_files, extra_env=extra_env,
            )
            failed = _failing(run, prefixes)
            killer = "feature-tests" if failed else None
            # Second chance for survivors: the full grading suite, regressions included.
            if run.grading is not None and not failed:
                full = local_backend.run_in_worktree(
                    worktree, task_dir, mode="mutant-full", apply_solution=False, extra_env=extra_env,
                )
                failed = _failing(full, ())
                killer = "regression-suite" if failed else None
        finally:
            path.write_text(original)
        if run.grading is None:
            status = "error"
            errors += 1
        elif failed:
            status = "killed"
            killed += 1
            killed_by_feature += killer == "feature-tests"
        else:
            status = "survived"
            survived += 1
        entry = mutant.public() | {"status": status}
        if failed:
            entry["killed_by"] = killer
            entry["failing_tests"] = sorted({i.split("::", 1)[-1] for i, _ in failed})[:5]
            entry["kill_outcomes"] = sorted({o for _, o in failed})
        results.append(entry)

    scored = killed + survived
    score = round(killed / scored, 4) if scored else None
    feature_score = round(killed_by_feature / scored, 4) if scored else None
    by_operator: dict[str, dict[str, int]] = {}
    for entry in results:
        stats = by_operator.setdefault(entry["operator"], {"killed": 0, "survived": 0, "error": 0})
        stats[entry["status"] if entry["status"] in stats else "error"] += 1
    return {
        "status": "ok",
        "generated": len(all_mutants),
        "executed": len(chosen),
        "killed": killed,
        "survived": survived,
        "errors": errors,
        "score": score,
        "feature_test_score": feature_score,
        "killed_by_feature_tests": killed_by_feature,
        "by_operator": by_operator,
        "survivors": [r for r in results if r["status"] == "survived"],
        "mutants": results,
        "duration_sec": timer.elapsed(),
    }
