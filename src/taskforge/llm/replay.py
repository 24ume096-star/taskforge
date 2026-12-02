"""Replay a recorded transcript (see ``CallRecorder``) without model access.

Responses are served per stage in recording order, so a recorded generation
run replays deterministically, which makes the generative half of the
pipeline as repeatable as the deterministic half.
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path

from taskforge.llm.base import LLMResponse
from taskforge.util import TaskForgeError


class ReplayClient:
    name = "replay"

    def __init__(self, transcript_dir: Path):
        self.directory = Path(transcript_dir)
        files = sorted(self.directory.glob("*.json"))
        if not files:
            raise TaskForgeError(f"no recorded calls in {self.directory}")
        self.queues: dict[str, deque[dict]] = defaultdict(deque)
        models = set()
        for path in files:
            record = json.loads(path.read_text())
            self.queues[record["stage"]].append(record)
            models.add(record.get("model", "unknown"))
        self.model = "replay:" + ",".join(sorted(models))

    def complete(self, *, system: str, prompt: str, stage: str, max_tokens: int = 32000) -> LLMResponse:
        queue = self.queues.get(stage)
        if not queue:
            raise TaskForgeError(f"transcript {self.directory} has no more responses for stage {stage!r}")
        record = queue.popleft()
        return LLMResponse(record["response"], record.get("model", "replay"), record.get("usage", {}),
                           record.get("stop_reason"))
