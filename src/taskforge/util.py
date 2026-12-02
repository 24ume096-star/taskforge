"""Small shared helpers: subprocess execution, JSON IO, hashing, logging."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

LOG = logging.getLogger("taskforge")


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )


class TaskForgeError(RuntimeError):
    """A pipeline error with a message meant for humans."""


@dataclass
class CmdResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def output(self) -> str:
        return (self.stdout or "") + (self.stderr or "")

    def tail(self, n: int = 40) -> str:
        lines = self.output.strip().splitlines()
        return "\n".join(lines[-n:])


class CommandError(TaskForgeError):
    def __init__(self, result: CmdResult):
        self.result = result
        cmd = " ".join(result.args)
        super().__init__(
            f"command failed ({result.returncode}): {cmd}\n{result.tail(30)}"
        )


def _decode(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def run(
    args: Sequence[str | os.PathLike[str]],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    check: bool = False,
    input: str | None = None,
) -> CmdResult:
    """Run a command, capturing output. Never raises on timeout; reports it."""
    argv = [str(a) for a in args]
    LOG.debug("$ %s (cwd=%s)", " ".join(argv), cwd)
    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            env=dict(env) if env is not None else None,
            timeout=timeout,
            capture_output=True,
            text=True,
            input=input,
        )
        result = CmdResult(
            argv, proc.returncode, proc.stdout, proc.stderr, time.monotonic() - start
        )
    except subprocess.TimeoutExpired as exc:
        result = CmdResult(
            argv,
            124,
            _decode(exc.stdout),
            _decode(exc.stderr) + f"\n[taskforge] timed out after {timeout}s",
            time.monotonic() - start,
            timed_out=True,
        )
    except FileNotFoundError as exc:
        result = CmdResult(argv, 127, "", str(exc), time.monotonic() - start)
    if check and not result.ok:
        raise CommandError(result)
    return result


def write_json(path: Path, data: Any, *, sort_keys: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=sort_keys, ensure_ascii=False) + "\n")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def write_text(path: Path, text: str, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if executable:
        path.chmod(0o755)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_tree(root: Path, *, exclude: Iterable[str] = ()) -> str:
    """Deterministic content hash of a directory (paths + bytes + exec bit)."""
    excluded = set(exclude)
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if any(part in excluded for part in rel.split("/")):
            continue
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(b"x" if os.access(path, os.X_OK) else b"-")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return re.sub(r"-{2,}", "-", slug)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


@dataclass
class Timer:
    started: float = field(default_factory=time.monotonic)

    def elapsed(self) -> float:
        return round(time.monotonic() - self.started, 2)
