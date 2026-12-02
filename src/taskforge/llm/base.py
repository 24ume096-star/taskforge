"""Shared model-client interface, transcript recording and output parsing."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from taskforge.util import TaskForgeError, now_iso, sha256_text, write_json


@dataclass
class LLMResponse:
    text: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    stop_reason: str | None = None
    duration_sec: float = 0.0


class LLMClient(Protocol):
    name: str
    model: str

    def complete(self, *, system: str, prompt: str, stage: str,
                 max_tokens: int = 32000) -> LLMResponse: ...


class CallRecorder:
    """Wraps a client and records every call as a numbered JSON file.

    The directory doubles as a transcript for ``ReplayClient``, so a live
    generation run can be replayed byte-for-byte without model access.
    """

    def __init__(self, inner: LLMClient, directory: Path):
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.counter = len(list(self.directory.glob("*.json")))
        self.usage: dict[str, int] = {}

    def complete(self, *, system: str, prompt: str, stage: str,
                 max_tokens: int = 32000) -> LLMResponse:
        response = self.inner.complete(system=system, prompt=prompt, stage=stage, max_tokens=max_tokens)
        self.counter += 1
        for key, value in response.usage.items():
            if isinstance(value, int):
                self.usage[key] = self.usage.get(key, 0) + value
        write_json(
            self.directory / f"{self.counter:03d}-{stage}.json",
            {
                "stage": stage,
                "backend": self.inner.name,
                "model": response.model,
                "recorded_at": now_iso(),
                "system_sha256": sha256_text(system),
                "prompt_sha256": sha256_text(prompt),
                "system": system,
                "prompt": prompt,
                "response": response.text,
                "usage": response.usage,
                "stop_reason": response.stop_reason,
                "duration_sec": response.duration_sec,
            },
        )
        return response

    def __getattr__(self, item: str) -> Any:  # agent capabilities of the inner client
        return getattr(self.inner, item)


FENCE_RE = re.compile(r"```([\w.+-]*)[^\n]*\n(.*?)```", re.DOTALL)


def extract_fenced(text: str, lang: str | None = None) -> list[str]:
    blocks = []
    for found_lang, body in FENCE_RE.findall(text):
        if lang is None or found_lang.lower() == lang.lower():
            blocks.append(body)
    return blocks


def extract_json(text: str) -> Any:
    """Parse the first JSON value in a response (fenced ```json or bare)."""
    for body in extract_fenced(text, "json") + extract_fenced(text, ""):
        try:
            return json.loads(body)
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char in "[{":
            try:
                value, _ = decoder.raw_decode(text[index:])
                return value
            except ValueError:
                continue
    raise TaskForgeError("model response contains no parseable JSON")


def extract_json_array_items(text: str) -> list[Any]:
    """Complete elements of the first JSON array in ``text``, even when the
    array itself was cut off (for example by an output limit)."""
    decoder = json.JSONDecoder()
    start = text.find("[")
    while start != -1:
        items: list[Any] = []
        index = start + 1
        while True:
            while index < len(text) and text[index] in " \t\r\n,":
                index += 1
            if index >= len(text) or text[index] == "]":
                break
            try:
                value, index = decoder.raw_decode(text, index)
            except ValueError:
                break
            items.append(value)
        if items:
            return items
        start = text.find("[", start + 1)
    return []


def extract_file(text: str, filename: str) -> str | None:
    """Content of the fenced block that follows a line naming ``filename``."""
    pattern = re.compile(
        rf"{re.escape(filename)}[`*:\s]*\n```[\w.+-]*\n(.*?)```", re.DOTALL
    )
    match = pattern.search(text)
    if match:
        return match.group(1)
    python_blocks = extract_fenced(text, "python")
    return max(python_blocks, key=len) if python_blocks else None
