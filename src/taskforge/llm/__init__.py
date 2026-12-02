"""Model backends used by the generative stages.

* ``anthropic``: Claude through the Anthropic Messages API (streaming, retries).
* ``openai``: any OpenAI-compatible Chat Completions endpoint (``--base-url``).
* ``nebius``: preset for Nebius Token Factory (DeepSeek V4.1 Flash by default).
* ``claude-code``: the Claude Code CLI in headless mode (``claude -p``), both as
  a text model and as a coding agent working inside a git worktree.
* ``replay``: deterministic replay of a recorded transcript (every live call is
  recorded, so any generation run can be replayed without model access).
"""

from __future__ import annotations

from pathlib import Path

from taskforge.llm.base import (
    CallRecorder,
    LLMClient,
    LLMResponse,
    extract_fenced,
    extract_json,
    extract_json_array_items,
)
from taskforge.util import TaskForgeError


def make_llm(name: str, *, model: str | None = None, transcript: Path | None = None,
             record_dir: Path | None = None, base_url: str | None = None,
             api_key_env: str | None = None) -> LLMClient:
    if name == "anthropic":
        from taskforge.llm.anthropic_api import AnthropicClient
        client: LLMClient = AnthropicClient(model=model)
    elif name in ("openai", "nebius"):
        from taskforge.llm.openai_compat import OpenAICompatibleClient
        client = OpenAICompatibleClient(name, model=model, base_url=base_url, api_key_env=api_key_env)
    elif name == "claude-code":
        from taskforge.llm.claude_code import ClaudeCodeClient
        client = ClaudeCodeClient(model=model)
    elif name == "replay":
        from taskforge.llm.replay import ReplayClient
        if transcript is None:
            raise TaskForgeError("--transcript is required with --llm replay")
        client = ReplayClient(transcript)
    else:
        raise TaskForgeError(f"unknown model backend {name!r} (anthropic, openai, nebius, claude-code, replay)")
    if record_dir is not None:
        client = CallRecorder(client, record_dir)
    return client


__all__ = [
    "make_llm", "LLMClient", "LLMResponse", "CallRecorder", "extract_json", "extract_fenced",
    "extract_json_array_items",
]
