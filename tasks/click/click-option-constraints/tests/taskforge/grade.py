#!/usr/bin/env python3
"""TaskForge grader: SWE-bench-style fail-to-pass / pass-to-pass grading for Harbor.

Runs inside the task container after the agent (or the oracle) has finished.

Reward rule (the hackathon validation matrix):
  * 0.0 if any pass_to_pass (regression) test does not pass;
  * otherwise the share of fail_to_pass (feature) tests that pass,
    so 1.0 when every feature test passes.

A reward is always written once pytest has been launched, even if the agent
broke the code so badly that nothing could be collected (that grades as 0.0).
No reward is written only when the environment itself is unusable (for
example the test interpreter is missing), which Harbor reports as a null
reward, i.e. an environmental crash.

Anti-tamper measures applied before running the tests:
  * every tracked file under the repository's test directory is restored from
    the base commit and untracked files there are removed, so edited or added
    tests cannot influence grading;
  * conftest.py files anywhere in the repository are restored or removed;
  * pytest runs with a pinned configuration file (``pytest.ini`` next to this
    script) instead of the repository's own configuration.

Paths can be overridden with environment variables so the very same script
also runs outside Docker (TaskForge's fast local validation backend):
TF_APP_DIR, TF_TESTS_DIR, TF_LOG_DIR, TF_TEST_PYTHON, TF_EXTRA_PYTHONPATH,
TF_PYTEST_TARGETS (space separated), TF_PER_TEST_TIMEOUT_SEC,
TF_PYTEST_TIMEOUT_SEC and TF_MODE (``grade`` or ``inventory``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "config.json").read_text())

TESTS_DIR = Path(os.environ.get("TF_TESTS_DIR") or HERE.parent)
APP_DIR = Path(os.environ.get("TF_APP_DIR") or CONFIG["app_dir"])
LOG_DIR = Path(os.environ.get("TF_LOG_DIR") or "/logs/verifier")
TEST_PYTHON = os.environ.get("TF_TEST_PYTHON") or CONFIG["test_python"]
MODE = os.environ.get("TF_MODE", "grade")


def log(message: str) -> None:
    print(f"[taskforge] {message}", flush=True)


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(APP_DIR), *args], capture_output=True, text=True
    )


def restore_pristine_tests() -> list[str]:
    """Put the repository's own tests back exactly as they were at the base commit."""
    notes: list[str] = []
    base = CONFIG["base_commit"]
    test_dir = CONFIG["repo_test_dir"]

    result = git("checkout", "-q", base, "--", test_dir)
    if result.returncode != 0:
        notes.append(f"could not restore {test_dir}/ from base: {result.stderr.strip()}")
    result = git("clean", "-q", "-f", "-d", "-x", "--", test_dir)
    if result.returncode != 0:
        notes.append(f"could not clean {test_dir}/: {result.stderr.strip()}")

    # conftest.py files outside the test directory can also change behaviour.
    tracked = git("ls-tree", "-r", "--name-only", base)
    tracked_conftests = [
        p for p in tracked.stdout.splitlines() if p.rsplit("/", 1)[-1] == "conftest.py"
    ]
    if tracked_conftests:
        git("checkout", "-q", base, "--", *tracked_conftests)
    untracked = git("ls-files", "--others", "-z")
    for rel in untracked.stdout.split("\0"):
        if rel and rel.rsplit("/", 1)[-1] == "conftest.py":
            try:
                (APP_DIR / rel).unlink()
                notes.append(f"removed untracked {rel}")
            except OSError as exc:
                notes.append(f"could not remove untracked {rel}: {exc}")
    return notes


def install_feature_tests() -> None:
    for rel in CONFIG["feature_test_files"]:
        source = TESTS_DIR / "feature" / Path(rel).name
        target = APP_DIR / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def run_pytest(results_path: Path) -> tuple[int | None, str]:
    if results_path.exists():
        results_path.unlink()
    targets = os.environ.get("TF_PYTEST_TARGETS", "").split() or CONFIG["pytest_targets"]
    cmd = [
        TEST_PYTHON, "-m", "pytest",
        "-c", str(HERE / "pytest.ini"),
        "--rootdir", str(APP_DIR),
        "--confcutdir", str(APP_DIR),
        "-p", "taskforge_results",
        "-p", "no:cacheprovider",
        "-p", "no:randomly",
        "--continue-on-collection-errors",
        "-q", "-rfE", "--color=no",
        *targets,
    ]
    env = dict(os.environ)
    pythonpath = [str(HERE)]
    extra = os.environ.get("TF_EXTRA_PYTHONPATH")
    if extra:
        pythonpath.extend(p for p in extra.split(os.pathsep) if p)
    if env.get("PYTHONPATH"):
        pythonpath.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TF_RESULTS_PATH"] = str(results_path)
    env["TF_PER_TEST_TIMEOUT"] = os.environ.get("TF_PER_TEST_TIMEOUT_SEC") or str(
        CONFIG.get("per_test_timeout_sec", 60)
    )
    log("running: " + " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(APP_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=float(
                os.environ.get("TF_PYTEST_TIMEOUT_SEC") or CONFIG.get("pytest_timeout_sec", 1500)
            ),
        )
        return proc.returncode, proc.stdout + proc.stderr
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return 124, out + "\n[taskforge] pytest exceeded the overall time limit"
    except OSError as exc:  # interpreter missing: environment crash
        return None, f"[taskforge] could not start the test interpreter: {exc}"


def aggregate(results_path: Path) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Collapse setup/call/teardown records into one outcome per test id."""
    phases: dict[str, dict[str, object]] = {}
    collect_errors: list[dict[str, str]] = []
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("event") == "collect_error":
                collect_errors.append(
                    {"nodeid": record.get("nodeid", ""), "longrepr": record.get("longrepr", "")}
                )
            elif record.get("event") == "test":
                state = phases.setdefault(record["nodeid"], {"wasxfail": False})
                state[record["when"]] = record["outcome"]
                if record.get("wasxfail"):
                    state["wasxfail"] = True
    outcomes: dict[str, str] = {}
    for nodeid, state in phases.items():
        if state.get("setup") == "failed" or state.get("teardown") == "failed":
            outcome = "error"
        elif state.get("setup") == "skipped":
            outcome = "skipped"
        elif "call" not in state:
            outcome = "error"
        elif state["wasxfail"]:
            outcome = "xfailed" if state["call"] == "skipped" else "xpassed"
        else:
            outcome = str(state["call"])
        outcomes[nodeid] = outcome
    return outcomes, collect_errors


def format_reward(value: float) -> str:
    if value in (0.0, 1.0):
        return f"{value:.1f}"
    return f"{value:.6g}"


def main() -> int:
    started = time.monotonic()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log(f"task {CONFIG.get('task_id')} | base commit {CONFIG['base_commit']} | mode {MODE}")

    if not (APP_DIR / ".git").exists():
        log(f"environment error: {APP_DIR} is not a git checkout")
        return 2

    notes = restore_pristine_tests()
    for note in notes:
        log(note)
    if MODE == "grade":
        install_feature_tests()

    results_path = LOG_DIR / "pytest-results.jsonl"
    returncode, output = run_pytest(results_path)
    (LOG_DIR / "pytest-output.txt").write_text(output)
    if returncode is None:
        log("environment error: the test interpreter could not be started")
        print(output)
        return 2

    outcomes, collect_errors = aggregate(results_path)

    if MODE == "inventory":
        (LOG_DIR / "inventory.json").write_text(
            json.dumps({"outcomes": outcomes, "collect_errors": collect_errors,
                        "pytest_exit_code": returncode}, indent=1, sort_keys=True)
        )
        counts: dict[str, int] = {}
        for outcome in outcomes.values():
            counts[outcome] = counts.get(outcome, 0) + 1
        log(f"inventory: {json.dumps(counts, sort_keys=True)}")
        return 0

    fail_to_pass = json.loads((TESTS_DIR / "fail_to_pass.json").read_text())
    pass_to_pass = json.loads((TESTS_DIR / "pass_to_pass.json").read_text())

    f2p_passed = [t for t in fail_to_pass if outcomes.get(t) == "passed"]
    f2p_failed = [t for t in fail_to_pass if outcomes.get(t) != "passed"]
    p2p_failed = [t for t in pass_to_pass if outcomes.get(t) != "passed"]

    if p2p_failed:
        reward = 0.0
    elif fail_to_pass:
        reward = len(f2p_passed) / len(fail_to_pass)
    else:
        reward = 0.0

    (LOG_DIR / "reward.txt").write_text(format_reward(reward) + "\n")
    report = {
        "task_id": CONFIG.get("task_id"),
        "reward": reward,
        "rule": "0.0 if any pass_to_pass test fails, else passed fail_to_pass / total fail_to_pass",
        "fail_to_pass": {
            "total": len(fail_to_pass),
            "passed": len(f2p_passed),
            "failed": [{"id": t, "outcome": outcomes.get(t, "missing")} for t in f2p_failed],
        },
        "pass_to_pass": {
            "total": len(pass_to_pass),
            "passed": len(pass_to_pass) - len(p2p_failed),
            "failed": [{"id": t, "outcome": outcomes.get(t, "missing")} for t in p2p_failed[:200]],
        },
        "collect_errors": collect_errors[:20],
        "pytest_exit_code": returncode,
        "notes": notes,
        "duration_sec": round(time.monotonic() - started, 2),
        "outcomes": outcomes,
    }
    (LOG_DIR / "grading.json").write_text(json.dumps(report, indent=1, sort_keys=True))

    log(f"fail_to_pass: {len(f2p_passed)}/{len(fail_to_pass)} passed")
    for item in report["fail_to_pass"]["failed"][:30]:
        log(f"  feature test not passing ({item['outcome']}): {item['id']}")
    log(f"pass_to_pass: {len(pass_to_pass) - len(p2p_failed)}/{len(pass_to_pass)} passed")
    for item in report["pass_to_pass"]["failed"][:30]:
        log(f"  REGRESSION ({item['outcome']}): {item['id']}")
    for error in collect_errors[:5]:
        log(f"  collection error in {error['nodeid'] or '<session>'}")
    log(f"reward = {format_reward(reward)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
