#!/usr/bin/env sh
# Cross-platform SessionStart hook for the ontology plugin.
# Never blocks the host: always exits 0.

if [ -n "${HOME:-}" ]; then
  PATH="$HOME/.local/bin:$PATH"
fi

if [ -n "${USERPROFILE:-}" ] && command -v cygpath >/dev/null 2>&1; then
  WIN_LOCAL_BIN="$(cygpath -u "$USERPROFILE")/.local/bin"
  PATH="$WIN_LOCAL_BIN:$PATH"
fi
export PATH

PROJECT_DIR="$(cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null && pwd || printf '%s' "${CLAUDE_PROJECT_DIR:-.}")"

if ! command -v ontology-mcp >/dev/null 2>&1; then
  printf '{"systemMessage": "ontology-toolkit: ontology-mcp is not installed on PATH. Install it with: uv tool install /path/or/git-url (or run ./install.sh)."}\n'
  exit 0
fi

SEARCH_DIR="$PROJECT_DIR"
DEPTH=0
while [ "$DEPTH" -le 4 ]; do
  if [ -f "$SEARCH_DIR/.ontology/config.yaml" ]; then
    printf '{"systemMessage": "ontology-toolkit: .ontology/ is active in this project. Call get_domain_slice before planning or making cross-context edits."}\n'
    exit 0
  fi
  PARENT_DIR="$(dirname "$SEARCH_DIR")"
  if [ "$PARENT_DIR" = "$SEARCH_DIR" ]; then
    break
  fi
  SEARCH_DIR="$PARENT_DIR"
  DEPTH=$((DEPTH + 1))
done

exit 0
