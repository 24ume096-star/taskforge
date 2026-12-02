"""Claude Code (``claude -p``) as a text model and as a coding agent.

As a text model, a single non-interactive call returns the response text.
As an agent, Claude Code works inside a git worktree of the target repository
with edit permissions and a narrow set of allowed shell commands (running the
repository's tests), and can be resumed with feedback from the validation
gauntlet (``--resume <session_id>``).

Configuration (environment):
  TASKFORGE_CLAUDE_BIN    path to the claude executable (default: on PATH)
  TASKFORGE_CLAUDE_BARE   "1" to pass --bare (scripted runs with ANTHROPIC_API_KEY)
  TASKFORGE_MODEL         optional model override passed as --model
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from taskforge.llm.base import LLMResponse
from taskforge.util import LOG, TaskForgeError, Timer, run


@dataclass
class AgentRun:
    result: str
    session_id: str | None
    cost_usd: float | None
    turns: int | None
    is_error: bool
    duration_sec: float


class ClaudeCodeClient:
    name = "claude-code"

    def __init__(self, model: str | None = None, *, claude_bin: str | None = None):
        self.model = model or os.environ.get("TASKFORGE_MODEL") or "claude-code-default"
        self._model_flag = model or os.environ.get("TASKFORGE_MODEL")
        self.bin = claude_bin or os.environ.get("TASKFORGE_CLAUDE_BIN") or shutil.which("claude")
        if not self.bin:
            raise TaskForgeError("the `claude` CLI was not found (install Claude Code or set TASKFORGE_CLAUDE_BIN)")
        self.bare = os.environ.get("TASKFORGE_CLAUDE_BARE") == "1"

    def _base_cmd(self, prompt: str, system: str) -> list[str]:
        cmd = [self.bin, "-p", prompt, "--output-format", "json", "--append-system-prompt", system]
        if self.bare:
            cmd.append("--bare")
        if self._model_flag:
            cmd += ["--model", self._model_flag]
        return cmd

    @staticmethod
    def _parse(output: str) -> dict:
        for line in reversed(output.strip().splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except ValueError:
                    continue
        try:
            return json.loads(output)
        except ValueError:
            raise TaskForgeError(f"unexpected claude output: {output[-500:]}") from None

    def complete(self, *, system: str, prompt: str, stage: str, max_tokens: int = 32000) -> LLMResponse:
        timer = Timer()
        cmd = self._base_cmd(prompt, system) + ["--max-turns", "4", "--permission-mode", "dontAsk"]
        result = run(cmd, timeout=1800)
        data = self._parse(result.stdout)
        if data.get("is_error") or not result.ok:
            raise TaskForgeError(f"claude -p failed at {stage}: {str(data.get('result'))[:500]}")
        usage = {k: v for k, v in (data.get("usage") or {}).items() if isinstance(v, int)}
        if data.get("total_cost_usd") is not None:
            usage["cost_usd_micros"] = int(float(data["total_cost_usd"]) * 1_000_000)
        return LLMResponse(str(data.get("result", "")), self.model, usage, None, timer.elapsed())

    def run_agent(self, *, workdir: Path, prompt: str, system: str, allowed_tools: list[str],
                  max_turns: int = 80, resume: str | None = None, timeout: float = 5400) -> AgentRun:
        timer = Timer()
        cmd = self._base_cmd(prompt, system) + [
            "--permission-mode", "acceptEdits",
            "--allowedTools", ",".join(allowed_tools),
            "--max-turns", str(max_turns),
        ]
        if resume:
            cmd += ["--resume", resume]
        LOG.info("claude-code agent working in %s%s", workdir, f" (resume {resume[:8]})" if resume else "")
        result = run(cmd, cwd=workdir, timeout=timeout)
        data = self._parse(result.stdout)
        return AgentRun(
            result=str(data.get("result", "")),
            session_id=data.get("session_id"),
            cost_usd=data.get("total_cost_usd"),
            turns=data.get("num_turns"),
            is_error=bool(data.get("is_error")) or not result.ok,
            duration_sec=timer.elapsed(),
        )
