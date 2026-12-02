"""Repository analysis: a compact map of the public API that grounds ideation.

For Python repositories the map lists, per module, the public classes (bases,
constructor signature, public methods) and functions with their signatures,
plus the test files and the most recent changelog entries (so the model does
not propose features that were just added).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from taskforge import gitops
from taskforge.config import Profile


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = node.args
    parts: list[str] = []
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults):
        if arg.arg in ("self", "cls"):
            continue
        parts.append(arg.arg if default is None else f"{arg.arg}={ast.unparse(default)[:30]}")
    if args.vararg:
        parts.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        parts.append(arg.arg if default is None else f"{arg.arg}={ast.unparse(default)[:30]}")
    if args.kwarg:
        parts.append(f"**{args.kwarg.arg}")
    return f"{node.name}({', '.join(parts)})"


@dataclass
class ModuleSummary:
    path: str
    doc: str
    classes: list[dict[str, Any]] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"## {self.path}" + (f" — {self.doc}" if self.doc else "")]
        for cls in self.classes:
            bases = f"({', '.join(cls['bases'])})" if cls["bases"] else ""
            lines.append(f"- class {cls['name']}{bases}: {cls['init']}")
            if cls["methods"]:
                lines.append(f"  methods: {', '.join(cls['methods'])}")
        if self.functions:
            lines.append(f"- functions: {', '.join(self.functions)}")
        return "\n".join(lines)


def summarize_module(path: str, source: str) -> ModuleSummary:
    tree = ast.parse(source)
    doc = (ast.get_docstring(tree) or "").strip().splitlines()
    summary = ModuleSummary(path, doc[0] if doc else "")
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            init = "()"
            methods = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name == "__init__":
                        init = _signature(item).replace("__init__", node.name, 1)
                    elif not item.name.startswith("_"):
                        methods.append(item.name)
            summary.classes.append({
                "name": node.name,
                "bases": [ast.unparse(b) for b in node.bases],
                "init": init,
                "methods": methods,
            })
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            summary.functions.append(_signature(node))
    return summary


def repo_map(profile: Profile, repo: Path, *, changelog_chars: int = 6000) -> dict[str, Any]:
    base = profile.repo.base_commit
    modules = []
    for name in profile.analysis.source_files:
        rel = f"{profile.analysis.source_root}/{name}"
        source = gitops.show_file(repo, base, rel)
        if source is not None:
            modules.append(summarize_module(rel, source))
    tracked = gitops.git(repo, "ls-tree", "-r", "--name-only", base).stdout.split()
    tests = sorted(f for f in tracked if f.startswith(profile.tests.test_dir + "/") and f.endswith(".py"))
    changelog = gitops.show_file(repo, base, profile.analysis.changelog) or ""
    return {
        "repo": profile.repo.name,
        "base_ref": profile.repo.base_ref,
        "base_commit": base,
        "modules": [m.__dict__ for m in modules],
        "rendered": "\n\n".join(m.render() for m in modules),
        "test_files": tests,
        "recent_changes": changelog[:changelog_chars],
    }


def module_source(profile: Profile, repo: Path, rel_path: str) -> str | None:
    return gitops.show_file(repo, profile.repo.base_commit, rel_path)
