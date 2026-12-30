#!/usr/bin/env bash
# ONT-COMP-R001 — Python cyclomatic complexity cap, CCN <= 15, per-function waivers.
set -euo pipefail

ROOT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ -z "$ROOT" ]; then
  ROOT="$(git rev-parse --show-toplevel)"
fi
cd "$ROOT"

WHITELIST="$ROOT/.lizard-whitelist.txt"
[ -f "$WHITELIST" ] || { echo "missing $WHITELIST — gate would silently exempt nothing"; exit 2; }

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="python3"; fi
fi
"$PY" -c 'import lizard' 2>/dev/null || { echo "lizard not importable via $PY"; exit 2; }

set +e
OUTPUT=$("$PY" -m lizard src/ontology_toolkit scripts \
  --CCN 15 \
  -x '*/venv/*' \
  -x '*/.venv/*' \
  -x '*/tests/*' \
  -x '*/.worktrees/*' \
  -x '*/worktrees/*' \
  -W "$WHITELIST" \
  -w 2>&1)
STATUS=$?
set -e

if [ $STATUS -ne 0 ] || [ -n "$OUTPUT" ]; then
  echo "$OUTPUT"
  echo ""
  echo "ONT-COMP-R001: a function exceeds cyclomatic complexity 15 (God Method)."
  echo "Extract named helpers. Do NOT edit .lizard-whitelist.txt (delete-only)."
  exit 1
fi

echo "ONT-COMP-R001: OK — zero functions over CCN 15."
