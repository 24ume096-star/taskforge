"""Any OpenAI-compatible Chat Completions endpoint (standard library HTTP).

Works with Nebius AI Studio / Token Factory, OpenAI, OpenRouter, Together,
vLLM, Ollama and similar servers. Two entry points:

* ``--llm openai``: generic; configure with ``--base-url`` / ``--api-key-env``
  or the environment variables below.
* ``--llm nebius``: a preset for Nebius Token Factory with DeepSeek V4.1 Flash.

Configuration (environment):
  TASKFORGE_OPENAI_BASE_URL     base URL ending in /v1 (default https://api.openai.com/v1)
  TASKFORGE_OPENAI_API_KEY_ENV  name of the variable holding the key
                                (default: OPENAI_API_KEY; NEBIUS_API_KEY for --llm nebius)
  TASKFORGE_MODEL               model id
  TASKFORGE_MAX_OUTPUT_TOKENS   starting max_tokens per request (default: the stage's
                                request, capped at 16384 for --llm openai; at least
                                65536 for --llm nebius, see below)
  TASKFORGE_REASONING_EFFORT    optional ``reasoning_effort`` (e.g. low, high) for
                                reasoning models; dropped if the server rejects it
  TASKFORGE_EXTRA_BODY          optional JSON object merged into every request body,
                                e.g. '{"chat_template_kwargs": {"thinking": false}}'
  TASKFORGE_TEMPERATURE         optional sampling temperature

Reasoning models (DeepSeek V4.x and similar) spend ``max_tokens`` on their
reasoning trace first. With a small budget the trace consumes all of it and the
reply comes back empty with ``finish_reason=length``. The nebius preset
therefore starts at 65536 tokens, and any preset doubles the budget (up to
262144) and retries when a reply is empty because the budget ran out.

Responses are streamed so long generations are not cut off by idle
connection timeouts; servers that reject streaming fall back to a normal
request. Reasoning models are handled: ``reasoning_content`` deltas and
``<think>...</think>`` blocks are kept out of the returned text, so they can
never be mistaken for a code block. Rate limits and server errors are retried
with exponential backoff, and a ``max_tokens`` value the server rejects is
lowered automatically.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from taskforge.llm.base import LLMResponse
from taskforge.util import LOG, TaskForgeError

RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)

NEBIUS_BASE_URL = "https://api.tokenfactory.eu-south1.nebius.com/v1"
NEBIUS_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"

PRESETS: dict[str, dict[str, Any]] = {
    # floor: minimum max_tokens per request (room for a reasoning trace);
    # cap: maximum starting max_tokens; ceiling: limit for automatic escalation.
    "openai": {"base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY", "model": "",
               "floor": 0, "cap": 16384, "ceiling": 131072},
    "nebius": {"base_url": NEBIUS_BASE_URL, "key_env": "NEBIUS_API_KEY", "model": NEBIUS_MODEL,
               "floor": 65536, "cap": 262144, "ceiling": 262144},
}


def strip_reasoning(text: str) -> str:
    """Remove <think> blocks (and an unterminated leading one) from a reply."""
    text = THINK_RE.sub("", text)
    if text.lstrip().lower().startswith("<think>") and "</think>" not in text.lower():
        return ""
    return text.strip("\n")


class OpenAICompatibleClient:
    def __init__(self, preset: str = "openai", *, model: str | None = None,
                 base_url: str | None = None, api_key_env: str | None = None,
                 api_key: str | None = None, timeout: float = 900, max_retries: int = 6):
        if preset not in PRESETS:
            raise TaskForgeError(f"unknown OpenAI-compatible preset {preset!r}")
        defaults = PRESETS[preset]
        self.name = preset
        self.base_url = (
            base_url or os.environ.get("TASKFORGE_OPENAI_BASE_URL") or defaults["base_url"]
        ).rstrip("/")
        self.key_env = api_key_env or os.environ.get("TASKFORGE_OPENAI_API_KEY_ENV") or defaults["key_env"]
        self.api_key = api_key or os.environ.get(self.key_env)
        if not self.api_key:
            raise TaskForgeError(f"{self.key_env} is not set (needed for --llm {preset})")
        self.model = model or os.environ.get("TASKFORGE_MODEL") or defaults["model"]
        if not self.model:
            raise TaskForgeError(f"--model is required for --llm {preset}")
        override = os.environ.get("TASKFORGE_MAX_OUTPUT_TOKENS")
        self.output_override = int(override) if override else None
        self.output_floor = int(defaults["floor"])
        self.output_cap = int(defaults["cap"])
        self.output_ceiling = max(int(defaults["ceiling"]), self.output_override or 0)
        temperature = os.environ.get("TASKFORGE_TEMPERATURE")
        self.temperature = float(temperature) if temperature else None
        self.reasoning_effort = os.environ.get("TASKFORGE_REASONING_EFFORT") or None
        extra = os.environ.get("TASKFORGE_EXTRA_BODY")
        try:
            self.extra_body: dict[str, Any] = json.loads(extra) if extra else {}
        except ValueError:
            raise TaskForgeError("TASKFORGE_EXTRA_BODY must be a JSON object") from None
        self.timeout = timeout
        self.max_retries = max_retries
        self.streaming = True

    # ------------------------------------------------------------------ HTTP

    def _request(self, body: dict[str, Any]) -> urllib.request.Request:
        return urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "authorization": f"Bearer {self.api_key}",
                "content-type": "application/json",
                "accept": "text/event-stream" if body.get("stream") else "application/json",
            },
            method="POST",
        )

    @staticmethod
    def _read_stream(response) -> tuple[str, dict[str, Any], str | None, str, int]:
        text: list[str] = []
        reasoning_chars = 0
        usage: dict[str, Any] = {}
        finish_reason = None
        model = ""
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            payload = json.loads(data)
            if "error" in payload:
                error = payload["error"]
                message = error.get("message") if isinstance(error, dict) else error
                raise TaskForgeError(f"API stream error: {message}")
            model = payload.get("model") or model
            if payload.get("usage"):
                usage.update(payload["usage"])
            for choice in payload.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(reasoning, str):
                    reasoning_chars += len(reasoning)
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
        return "".join(text), usage, finish_reason, model, reasoning_chars

    @staticmethod
    def _read_plain(response) -> tuple[str, dict[str, Any], str | None, str, int]:
        payload = json.loads(response.read().decode("utf-8", "replace"))
        choice = (payload.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        reasoning = message.get("reasoning_content") or ""
        return (message.get("content") or "", payload.get("usage") or {},
                choice.get("finish_reason"), payload.get("model") or "", len(reasoning))

    # ------------------------------------------------------------------ API

    def initial_budget(self, requested: int) -> int:
        if self.output_override:
            return self.output_override
        return max(min(requested, self.output_cap), self.output_floor)

    def complete(self, *, system: str, prompt: str, stage: str, max_tokens: int = 32000) -> LLMResponse:
        cap = self.initial_budget(max_tokens)
        delay = 5.0
        attempt = 0
        escalations = 0
        while True:
            attempt += 1
            body: dict[str, Any] = {
                "model": self.model,
                "max_tokens": cap,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
            if self.temperature is not None:
                body["temperature"] = self.temperature
            if self.reasoning_effort:
                body["reasoning_effort"] = self.reasoning_effort
            body.update(self.extra_body)
            if self.streaming:
                body["stream"] = True
                body["stream_options"] = {"include_usage": True}
            started = time.monotonic()
            try:
                with urllib.request.urlopen(self._request(body), timeout=self.timeout) as response:
                    reader = self._read_stream if self.streaming else self._read_plain
                    text, usage, finish_reason, model, reasoning_chars = reader(response)
                text = strip_reasoning(text)
                if finish_reason == "length":
                    LOG.warning("%s: response hit max_tokens=%d (%d answer chars, %d reasoning chars)",
                                stage, cap, len(text), reasoning_chars)
                    if not text.strip() and cap < self.output_ceiling and escalations < 3:
                        escalations += 1
                        cap = min(cap * 2, self.output_ceiling)
                        LOG.warning("%s: the reasoning trace used the whole budget; retrying with "
                                    "max_tokens=%d", stage, cap)
                        continue
                if reasoning_chars:
                    usage = dict(usage, reasoning_chars=reasoning_chars)
                usage = {
                    "input_tokens": usage.get("prompt_tokens", usage.get("input_tokens")),
                    "output_tokens": usage.get("completion_tokens", usage.get("output_tokens")),
                    **{k: v for k, v in usage.items() if k not in (
                        "prompt_tokens", "completion_tokens", "input_tokens", "output_tokens")},
                }
                usage = {k: v for k, v in usage.items() if v is not None}
                return LLMResponse(text, model or self.model, usage,
                                   "max_tokens" if finish_reason == "length" else finish_reason,
                                   round(time.monotonic() - started, 2))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:800]
                lowered = detail.lower()
                if exc.code in (400, 422) and "max_tokens" in lowered and cap > 2048:
                    cap = max(2048, cap // 2)
                    self.output_cap = min(self.output_cap, cap)
                    self.output_floor = min(self.output_floor, cap)
                    self.output_ceiling = min(self.output_ceiling, cap)
                    LOG.warning("%s: server rejected max_tokens, retrying with %d", stage, cap)
                    continue
                if exc.code in (400, 422) and self.reasoning_effort and "reasoning" in lowered:
                    LOG.warning("%s: server rejected reasoning_effort, dropping it", stage)
                    self.reasoning_effort = None
                    continue
                if exc.code in (400, 422) and self.streaming and ("stream" in lowered):
                    LOG.warning("%s: server rejected streaming options, using plain requests", stage)
                    self.streaming = False
                    continue
                if exc.code not in RETRYABLE or attempt >= self.max_retries:
                    raise TaskForgeError(
                        f"{self.name} API error {exc.code} at {stage} ({self.base_url}): {detail}"
                    ) from None
                retry_after = exc.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else delay
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt >= self.max_retries:
                    raise TaskForgeError(f"{self.name} API unreachable at {stage} ({self.base_url}): {exc}") from None
                wait = delay
            LOG.warning("%s: API attempt %d failed, retrying in %.0fs", stage, attempt, wait)
            time.sleep(wait)
            delay = min(delay * 2, 120)
