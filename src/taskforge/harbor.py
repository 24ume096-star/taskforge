"""Run the real Harbor CLI against task packages and collect the evidence.

``harbor_check`` executes the hackathon's validation matrix on one task::

    harbor run -p <task_dir> -a nop    -k 1 -o <out_dir> --no-delete -y   -> expect 0.0
    harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y   -> expect 1.0

and ``harbor lint`` for static checks, then parses Harbor's job/trial
``result.json`` files into a compact evidence record.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from taskforge.util import LOG, Timer, now_iso, run, sha256_tree

EXPECTED = {"nop": 0.0, "oracle": 1.0}


def find_harbor() -> str | None:
    """$TASKFORGE_HARBOR, else ``harbor`` next to this interpreter, else on PATH."""
    if os.environ.get("TASKFORGE_HARBOR"):
        return os.environ["TASKFORGE_HARBOR"]
    sibling = Path(sys.executable).parent / "harbor"
    if sibling.exists():
        return str(sibling)
    return shutil.which("harbor")


def harbor_version(harbor: str) -> str:
    result = run([harbor, "--version"], timeout=60)
    return (result.stdout or result.stderr).strip().splitlines()[-1] if result.output else "unknown"


def harbor_lint(harbor: str, task_dir: Path) -> dict[str, Any]:
    result = run([harbor, "lint", str(task_dir)], timeout=300)
    return {
        "command": f"harbor lint {task_dir}",
        "returncode": result.returncode,
        "clean": result.ok,
        "output": result.output.strip()[-4000:],
    }


def _newest_job(out_dir: Path, before: set[Path]) -> Path | None:
    jobs = [p.parent for p in out_dir.glob("*/result.json") if p.parent not in before]
    if not jobs:
        return None
    return max(jobs, key=lambda p: p.stat().st_mtime)


def _trial_records(job_dir: Path) -> list[dict[str, Any]]:
    trials = []
    for result_file in sorted(job_dir.glob("*/result.json")):
        data = json.loads(result_file.read_text())
        verifier = data.get("verifier_result") or {}
        rewards = verifier.get("rewards") or {}
        exception = data.get("exception_info")
        trials.append({
            "trial": result_file.parent.name,
            "reward": rewards.get("reward"),
            "exception": None if not exception else {
                k: exception.get(k) for k in ("exception_type", "exception_message") if k in exception
            } or str(exception)[:500],
            "verifier_stdout_tail": _tail(result_file.parent / "verifier" / "test-stdout.txt", 12),
        })
    return trials


def _tail(path: Path, lines: int) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(errors="replace").strip().splitlines()[-lines:]


def harbor_run(
    harbor: str, task_dir: Path, agent: str, out_dir: Path, *, k: int = 1,
    timeout: float = 3600, extra_args: list[str] | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    before = {p.parent for p in out_dir.glob("*/result.json")}
    cmd = [harbor, "run", "-p", str(task_dir), "-a", agent, "-k", str(k),
           "-o", str(out_dir), "--no-delete", "-y", *(extra_args or [])]
    timer = Timer()
    LOG.info("harbor run %s -a %s", task_dir.name, agent)
    result = run(cmd, timeout=timeout)
    job = _newest_job(out_dir, before)
    trials = _trial_records(job) if job else []
    rewards = [t["reward"] for t in trials]
    record = {
        "agent": agent,
        "command": " ".join(cmd),
        "returncode": result.returncode,
        "job_dir": str(job) if job else None,
        "trials": trials,
        "rewards": rewards,
        "duration_sec": timer.elapsed(),
    }
    if not trials:
        record["output_tail"] = result.output.strip().splitlines()[-30:]
    return record


def harbor_check(harbor: str, task_dir: Path, out_root: Path, *, agents=("nop", "oracle"),
                 lint: bool = True) -> dict[str, Any]:
    task_dir = Path(task_dir).resolve()
    record: dict[str, Any] = {
        "task_id": task_dir.name,
        "harbor": harbor_version(harbor),
        # Ties this evidence to the exact package content that was run.
        "package_sha256": sha256_tree(task_dir),
        "checked_at": now_iso(),
        "runs": {},
    }
    if lint:
        record["lint"] = harbor_lint(harbor, task_dir)
    ok = True
    for agent in agents:
        run_record = harbor_run(harbor, task_dir, agent, out_root / task_dir.name / agent)
        expected = EXPECTED.get(agent)
        if expected is not None:
            run_record["expected"] = expected
            run_record["matches"] = bool(run_record["rewards"]) and all(
                r == expected for r in run_record["rewards"]
            )
            ok &= run_record["matches"]
        record["runs"][agent] = run_record
    record["verdict"] = "pass" if ok else "fail"
    return record
