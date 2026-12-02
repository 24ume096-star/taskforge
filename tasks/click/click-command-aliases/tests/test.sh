#!/usr/bin/env bash
# TaskForge verifier entrypoint (Harbor 0.25.x, verifier shares the agent's container).
#
# Grades the repository in /app with the hidden feature tests in ./feature and
# the regression list in ./pass_to_pass.json, then writes
# /logs/verifier/reward.txt (plus grading.json with per-test details).
#
# The grader runs on the system Python rather than the project's virtualenv,
# so an agent that breaks the project environment still gets graded (as 0.0).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PY="${TF_GRADER_PYTHON:-}"
if [ -z "$PY" ]; then
  for candidate in /usr/bin/python3 /usr/local/bin/python3 "$(command -v python3 2>/dev/null || true)"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      PY="$candidate"
      break
    fi
  done
fi

if [ -z "$PY" ]; then
  echo "[taskforge] environment error: no python3 available to run the grader" >&2
  exit 2
fi

exec "$PY" "$HERE/taskforge/grade.py"
