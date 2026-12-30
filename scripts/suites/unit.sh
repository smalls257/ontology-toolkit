#!/usr/bin/env bash
# Runs first-party unit/integration tests and enforces the ONT-FLOOR-R001 test floor.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

PY="$repo_root/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

log_file="$(mktemp)"
trap 'rm -f "$log_file"' EXIT

PYTHONPATH="$repo_root/src:$repo_root" "$PY" -m pytest tests "$@" | tee "$log_file"
"$PY" "$repo_root/scripts/gates/assert_suite_floor.py" unit "$log_file"
