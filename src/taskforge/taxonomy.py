"""Task variation: a controlled taxonomy plus measurable distance between tasks.

The hackathon requires tasks that differ in behaviour, rules or interactions,
not in wording. TaskForge makes that measurable:

* every feature is tagged on four axes (subsystem, change kind, interaction,
  rule type) from fixed vocabularies;
* the distance between two tasks combines axis disagreement, how much of the
  source they touch in common, and how similar their requirement texts are;
* candidates are chosen farthest-first, so each new task maximises its minimum
  distance to the tasks already chosen;
* a variation report (pairwise matrix + minimum distance) is part of the
  evidence.
"""

from __future__ import annotations

import re
from itertools import combinations
from typing import Any, Sequence

AXES: dict[str, tuple[str, ...]] = {
    "subsystem": (
        "command-dispatch", "parameter-types", "parameter-validation", "argument-preprocessing",
        "interactive-prompts", "help-formatting", "shell-completion", "testing-utilities",
        "terminal-output", "context-configuration",
    ),
    "change_kind": ("new-public-api", "extend-existing-api", "behaviour-change"),
    "interaction": (
        "command-resolution", "value-conversion", "parameter-sources", "filesystem", "stdin",
        "stdout-stderr", "environment-variables", "shell-integration",
    ),
    "rule_type": (
        "name-resolution", "parsing-grammar", "cross-parameter-validation", "input-expansion",
        "retry-limit", "formatting", "state-tracking",
    ),
}
AXIS_WEIGHTS = {"subsystem": 0.35, "change_kind": 0.10, "interaction": 0.30, "rule_type": 0.25}
_WORD = re.compile(r"[a-z][a-z0-9_]{2,}")
_STOP = set("the and for with that this are not when from into each must its it's has have use used "
            "uses using any all one two new option options command commands value values click "
            "returns return given".split())


def validate_taxonomy(tags: dict[str, str]) -> list[str]:
    problems = []
    for axis, vocabulary in AXES.items():
        value = tags.get(axis)
        if value not in vocabulary:
            problems.append(f"{axis}={value!r} is not one of {', '.join(vocabulary)}")
    return problems


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def task_features(item: dict[str, Any]) -> dict[str, Any]:
    """Normalise a spec/proposal dict into what the distance needs."""
    text = " ".join([item.get("title", ""), item.get("summary", "")] +
                    [f"{r.get('title', '')} {r.get('text', '')}" for r in item.get("requirements", [])
                     if isinstance(r, dict)] +
                    [r for r in item.get("requirements", []) if isinstance(r, str)])
    return {
        "id": item.get("task_id") or item.get("id"),
        "taxonomy": item.get("taxonomy", {}),
        "words": _words(text),
        "files": set(item.get("source_files") or item.get("touched_files") or []),
    }


def distance(a: dict[str, Any], b: dict[str, Any]) -> dict[str, float]:
    axis = sum(w for k, w in AXIS_WEIGHTS.items() if a["taxonomy"].get(k) != b["taxonomy"].get(k))
    text = 1.0 - _jaccard(a["words"], b["words"])
    files = 1.0 - _jaccard(a["files"], b["files"]) if (a["files"] or b["files"]) else 1.0
    total = 0.5 * axis + 0.3 * text + 0.2 * files
    return {"axis": round(axis, 3), "text": round(text, 3), "files": round(files, 3), "total": round(total, 3)}


def select_diverse(candidates: Sequence[dict[str, Any]], k: int,
                   chosen: Sequence[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Farthest-first selection of ``k`` candidates (dicts with taxonomy etc.)."""
    pool = [(c, task_features(c)) for c in candidates]
    picked = [task_features(c) for c in chosen]
    result: list[dict[str, Any]] = []
    while pool and len(result) < k:
        def score(entry):
            feats = entry[1]
            if not picked:
                return (len(set(feats["taxonomy"].values())), len(feats["words"]))
            return (min(distance(feats, p)["total"] for p in picked), 0)
        best = max(pool, key=score)
        pool.remove(best)
        result.append(best[0])
        picked.append(best[1])
    return result


def variation_report(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    feats = [task_features(i) for i in items]
    pairs = []
    for a, b in combinations(feats, 2):
        pairs.append({"a": a["id"], "b": b["id"], **distance(a, b)})
    distinct = {axis: len({f["taxonomy"].get(axis) for f in feats}) for axis in AXES}
    min_pair = min(pairs, key=lambda p: p["total"]) if pairs else None
    return {
        "tasks": [f["id"] for f in feats],
        "distinct_values_per_axis": distinct,
        "pairwise": pairs,
        "min_distance": min_pair["total"] if min_pair else None,
        "closest_pair": [min_pair["a"], min_pair["b"]] if min_pair else None,
        "max_text_similarity": round(max((1 - p["text"] for p in pairs), default=0.0), 3),
    }
