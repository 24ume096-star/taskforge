"""SEARCH/REPLACE edit blocks: the format models use to change source files.

    src/click/core.py
    <<<<<<< SEARCH
    exact lines currently in the file
    =======
    the lines that replace them
    >>>>>>> REPLACE

An empty SEARCH section creates a new file. Edits are applied in order; each
SEARCH text must match exactly one place (an exact match is tried first, then
a match that ignores trailing whitespace on each line). Failures come back with
a hint (the closest region of the file) so the repair loop can fix them.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

SEARCH = "<<<<<<< SEARCH"
DIVIDER = "======="
REPLACE = ">>>>>>> REPLACE"
_PATH_CLEAN_RE = re.compile(r"^(?:file:|path:)?\s*[`*]*([^`*]+?)[`*:]*\s*$", re.IGNORECASE)


@dataclass
class EditBlock:
    path: str
    search: str
    replace: str


@dataclass
class EditFailure:
    block: EditBlock
    reason: str
    hint: str = ""

    def describe(self) -> str:
        text = f"- {self.block.path}: {self.reason}"
        if self.hint:
            text += f"\n  closest existing text:\n{_indent(self.hint, '    ')}"
        return text


def _indent(text: str, prefix: str) -> str:
    return "\n".join(prefix + line for line in text.splitlines())


def parse_edit_blocks(text: str) -> list[EditBlock]:
    lines = text.splitlines()
    blocks: list[EditBlock] = []
    i = 0
    while i < len(lines):
        if lines[i].strip() != SEARCH:
            i += 1
            continue
        # The path is the closest preceding non-empty line that is not a fence.
        path = ""
        j = i - 1
        while j >= 0:
            candidate = lines[j].strip()
            if candidate and not candidate.startswith("```"):
                match = _PATH_CLEAN_RE.match(candidate)
                path = match.group(1).strip() if match else candidate
                break
            j -= 1
        search: list[str] = []
        replace: list[str] = []
        i += 1
        while i < len(lines) and lines[i].strip() != DIVIDER:
            search.append(lines[i])
            i += 1
        i += 1
        while i < len(lines) and lines[i].strip() != REPLACE:
            replace.append(lines[i])
            i += 1
        i += 1
        if path:
            blocks.append(EditBlock(path, "\n".join(search), "\n".join(replace)))
    return blocks


def _find_unique(content: str, search: str) -> tuple[int, int] | str:
    # Exact match anchored to whole lines (a SEARCH line never matches part of a line).
    anchored = re.compile(r"(?m)^" + re.escape(search.rstrip("\n")) + r"$")
    matches = list(anchored.finditer(content))
    if len(matches) == 1:
        return matches[0].start(), matches[0].end()
    if len(matches) > 1:
        return f"SEARCH text matches {len(matches)} places; include more surrounding lines"
    # Whitespace-tolerant match: compare lines with trailing whitespace stripped.
    content_lines = content.splitlines(keepends=True)
    search_lines = [l.rstrip() for l in search.splitlines()]
    n = len(search_lines)
    hits = []
    for start in range(len(content_lines) - n + 1):
        window = [l.rstrip() for l in content_lines[start:start + n]]
        if window == search_lines:
            hits.append(start)
    if len(hits) == 1:
        begin = sum(len(l) for l in content_lines[:hits[0]])
        end = begin + sum(len(l) for l in content_lines[hits[0]:hits[0] + n])
        if content_lines[hits[0] + n - 1].endswith("\n") and not search.endswith("\n"):
            end -= 1
        return begin, end
    if len(hits) > 1:
        return f"SEARCH text matches {len(hits)} places; include more surrounding lines"
    return "SEARCH text not found in the file"


def _closest(content: str, search: str) -> str:
    lines = content.splitlines()
    target = search.splitlines()
    if not lines or not target:
        return ""
    n = len(target)
    best, best_score = 0, 0.0
    for start in range(0, max(1, len(lines) - n + 1)):
        score = difflib.SequenceMatcher(None, "\n".join(lines[start:start + n]), search).quick_ratio()
        if score > best_score:
            best, best_score = start, score
    return "\n".join(lines[best:best + n])


def apply_edit_blocks(root: Path, blocks: list[EditBlock], *, allowed_prefixes: tuple[str, ...] = ()) -> list[EditFailure]:
    failures: list[EditFailure] = []
    for block in blocks:
        rel = block.path.lstrip("./") if block.path.startswith("./") else block.path
        if rel.startswith("/") or ".." in Path(rel).parts:
            failures.append(EditFailure(block, "path must be relative to the repository root"))
            continue
        if allowed_prefixes and not rel.startswith(allowed_prefixes):
            failures.append(EditFailure(block, f"edits are only allowed under {', '.join(allowed_prefixes)}"))
            continue
        path = root / rel
        if not block.search.strip():
            if path.exists() and path.read_text().strip():
                failures.append(EditFailure(block, "empty SEARCH but the file already exists"))
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(block.replace.rstrip("\n") + "\n")
            continue
        if not path.exists():
            failures.append(EditFailure(block, "file does not exist"))
            continue
        content = path.read_text()
        found = _find_unique(content, block.search)
        if isinstance(found, str):
            failures.append(EditFailure(block, found, _closest(content, block.search)))
            continue
        start, end = found
        path.write_text(content[:start] + block.replace + content[end:])
    return failures
