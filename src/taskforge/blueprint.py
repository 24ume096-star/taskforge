"""Blueprints: the contract between the generative and deterministic stages.

A blueprint is everything a model produced for one task, before packaging::

    blueprints/<repo>/<task_id>/
      spec.json            feature spec: requirements (R1..Rn), taxonomy, API
      instruction.md       the agent-facing requirement document
      solution.patch       reference implementation (source/docs only)
      tests/<file>.py      hidden feature tests (become fail_to_pass)
      provenance.json      which generator/model produced it, attempts, notes

Everything downstream of a blueprint (validation, mutation testing, packaging,
Harbor checks) is deterministic and re-runnable without any model access.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from taskforge.util import TaskForgeError, read_json, write_json, write_text

REQ_ID_RE = re.compile(r"^R\d+$")
TAXONOMY_KEYS = ("subsystem", "change_kind", "interaction", "rule_type")


@dataclass
class Requirement:
    id: str
    title: str
    text: str = ""


@dataclass
class Spec:
    task_id: str
    title: str
    summary: str
    taxonomy: dict[str, str]
    requirements: list[Requirement]
    public_api: list[str] = field(default_factory=list)
    new_identifiers: list[str] = field(default_factory=list)
    feature_test_file: str = ""
    category: str = "feature"
    difficulty_hint: str = "medium"
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Spec":
        known = {
            "task_id", "title", "summary", "taxonomy", "requirements", "public_api",
            "new_identifiers", "feature_test_file", "category", "difficulty_hint",
        }
        reqs = [Requirement(**r) for r in data.get("requirements", [])]
        return cls(
            task_id=data["task_id"],
            title=data["title"],
            summary=data.get("summary", ""),
            taxonomy=dict(data.get("taxonomy", {})),
            requirements=reqs,
            public_api=list(data.get("public_api", [])),
            new_identifiers=list(data.get("new_identifiers", [])),
            feature_test_file=data.get("feature_test_file", ""),
            category=data.get("category", "feature"),
            difficulty_hint=data.get("difficulty_hint", "medium"),
            extra={k: v for k, v in data.items() if k not in known},
        )

    def to_dict(self) -> dict[str, Any]:
        data = {
            "task_id": self.task_id,
            "title": self.title,
            "summary": self.summary,
            "category": self.category,
            "difficulty_hint": self.difficulty_hint,
            "taxonomy": self.taxonomy,
            "public_api": self.public_api,
            "new_identifiers": self.new_identifiers,
            "feature_test_file": self.feature_test_file,
            "requirements": [r.__dict__ for r in self.requirements],
        }
        data.update(self.extra)
        return data

    @property
    def requirement_ids(self) -> list[str]:
        return [r.id for r in self.requirements]


@dataclass
class Blueprint:
    root: Path
    spec: Spec
    instruction: str
    solution_patch: str
    feature_tests: dict[str, str]  # repo-relative path -> content
    provenance: dict[str, Any]

    @property
    def task_id(self) -> str:
        return self.spec.task_id

    @classmethod
    def load(cls, root: Path) -> "Blueprint":
        root = Path(root)
        if not (root / "spec.json").is_file():
            raise TaskForgeError(f"{root} is not a blueprint (no spec.json)")
        spec = Spec.from_dict(read_json(root / "spec.json"))
        tests_dir = root / "tests"
        feature_tests = {}
        for path in sorted(tests_dir.glob("*.py")):
            rel = spec.feature_test_file if spec.feature_test_file.endswith(path.name) else f"tests/{path.name}"
            feature_tests[rel] = path.read_text()
        provenance = read_json(root / "provenance.json") if (root / "provenance.json").exists() else {}
        return cls(
            root=root,
            spec=spec,
            instruction=(root / "instruction.md").read_text(),
            solution_patch=(root / "solution.patch").read_text(),
            feature_tests=feature_tests,
            provenance=provenance,
        )

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        write_json(self.root / "spec.json", self.spec.to_dict())
        write_text(self.root / "instruction.md", self.instruction)
        write_text(self.root / "solution.patch", self.solution_patch)
        tests_dir = self.root / "tests"
        if tests_dir.exists():
            for old in tests_dir.glob("*.py"):
                old.unlink()
        for rel, content in self.feature_tests.items():
            write_text(tests_dir / Path(rel).name, content)
        write_json(self.root / "provenance.json", self.provenance)

    def structural_problems(self) -> list[str]:
        problems: list[str] = []
        if not self.spec.requirements:
            problems.append("spec has no requirements")
        for req in self.spec.requirements:
            if not REQ_ID_RE.match(req.id):
                problems.append(f"requirement id {req.id!r} must look like R1, R2, ...")
        ids = self.spec.requirement_ids
        if len(ids) != len(set(ids)):
            problems.append("requirement ids are not unique")
        missing_tax = [k for k in TAXONOMY_KEYS if not self.spec.taxonomy.get(k)]
        if missing_tax:
            problems.append(f"taxonomy missing keys: {', '.join(missing_tax)}")
        if not self.feature_tests:
            problems.append("no feature test files")
        for rel in self.feature_tests:
            name = Path(rel).name
            if not (name.startswith("test_") and name.endswith(".py")):
                problems.append(f"feature test file {rel!r} must be named test_*.py")
        if not self.solution_patch.strip().startswith("diff --git"):
            problems.append("solution.patch is not a git diff")
        if len(self.instruction.strip()) < 400:
            problems.append("instruction.md is too short to be a complete requirement document")
        return problems


def list_blueprints(root: Path) -> list[Path]:
    return sorted(p.parent for p in Path(root).glob("*/spec.json"))
