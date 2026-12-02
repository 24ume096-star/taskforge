"""Claude through the Anthropic Messages API (standard library HTTP, streaming).

Configuration (environment):
  ANTHROPIC_API_KEY             required
  ANTHROPIC_BASE_URL            optional, default https://api.anthropic.com
  TASKFORGE_MODEL               default model (claude-opus-5-5)
  TASKFORGE_ANTHROPIC_VERSION   anthropic-version header (default 2026-10-21)

Streaming is used so long generations (full implementations, test files) are
not cut off by HTTP timeouts. Rate limits, overload and server errors are
retried with exponential backoff, honouring ``retry-after``.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from taskforge.llm.base import LLMResponse
from taskforge.util import LOG, TaskForgeError

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_VERSION = "2026-10-21"
RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}


class AnthropicClient:
    name = "anthropic"

    def __init__(self, model: str | None = None, *, api_key: str | None = None,
                 base_url: str | None = None, version: str | None = None,
                 timeout: float = 900, max_retries: int = 6):
        self.model = model or os.environ.get("TASKFORGE_MODEL") or DEFAULT_MODEL
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise TaskForgeError("ANTHROPIC_API_KEY is not set (needed for --llm anthropic)")
        self.base_url = (base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        self.version = version or os.environ.get("TASKFORGE_ANTHROPIC_VERSION") or DEFAULT_VERSION
        self.timeout = timeout
        self.max_retries = max_retries

    def _request(self, body: dict) -> urllib.request.Request:
        return urllib.request.Request(
            f"{self.base_url}/v1/messages",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": self.version,
                "content-type": "application/json",
                "accept": "text/event-stream",
            },
            method="POST",
        )

    @staticmethod
    def _read_stream(response) -> tuple[str, dict, str | None, str]:
        text: list[str] = []
        usage: dict = {}
        stop_reason = None
        model = ""
        event = None
        for raw in response:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("event:"):
                event = line[6:].strip()
                continue
            if not line.startswith("data:"):
                continue
            payload = json.loads(line[5:].strip() or "{}")
            kind = payload.get("type", event)
            if kind == "message_start":
                message = payload.get("message", {})
                model = message.get("model", model)
                usage.update(message.get("usage", {}))
            elif kind == "content_block_delta":
                delta = payload.get("delta", {})
                if delta.get("type") == "text_delta":
                    text.append(delta.get("text", ""))
            elif kind == "message_delta":
                stop_reason = payload.get("delta", {}).get("stop_reason", stop_reason)
                usage.update(payload.get("usage", {}))
            elif kind == "error":
                error = payload.get("error", {})
                raise TaskForgeError(f"API stream error: {error.get('type')}: {error.get('message')}")
        return "".join(text), usage, stop_reason, model

    def complete(self, *, system: str, prompt: str, stage: str, max_tokens: int = 32000) -> LLMResponse:
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
        }
        delay = 5.0
        for attempt in range(1, self.max_retries + 1):
            started = time.monotonic()
            try:
                with urllib.request.urlopen(self._request(body), timeout=self.timeout) as response:
                    text, usage, stop_reason, model = self._read_stream(response)
                if stop_reason == "max_tokens":
                    LOG.warning("%s: response hit max_tokens=%d", stage, max_tokens)
                return LLMResponse(text, model or self.model, usage, stop_reason,
                                   round(time.monotonic() - started, 2))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:500]
                if exc.code not in RETRYABLE or attempt == self.max_retries:
                    raise TaskForgeError(f"Anthropic API error {exc.code} at {stage}: {detail}") from None
                retry_after = exc.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt == self.max_retries:
                    raise TaskForgeError(f"Anthropic API unreachable at {stage}: {exc}") from None
                wait = delay
            LOG.warning("%s: API attempt %d failed, retrying in %.0fs", stage, attempt, wait)
            time.sleep(wait)
            delay = min(delay * 2, 120)
        raise TaskForgeError("unreachable")
