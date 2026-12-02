#!/usr/bin/env bash
# Reference implementation (oracle): apply the gold patch to the repository.
set -euo pipefail

APP_DIR="${TF_APP_DIR:-/app}"
SOLUTION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$APP_DIR"
git apply --whitespace=nowarn "$SOLUTION_DIR/solution.patch"
echo "[taskforge] reference solution applied"
git status --short
