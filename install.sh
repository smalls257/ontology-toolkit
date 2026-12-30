#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
MODE="local"
REPO_URL=""
REF="main"
HAS_REF="false"

usage() {
  cat <<'EOF'
Usage: ./install.sh [--local] [--repo <git-url> [--ref <branch-or-tag>]]

Options:
  --local            Install ontology-toolkit from the current checkout (default)
  --repo <git-url>   Install ontology-toolkit from a Git URL via uv tool install
  --ref <ref>        Git branch, tag, or commit when using --repo (default: main)
  -h, --help         Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --local)
      MODE="local"
      shift
      ;;
    --repo)
      MODE="repo"
      REPO_URL="${2:-}"
      if [[ -z "$REPO_URL" ]]; then
        echo "ERROR: --repo requires a git URL." >&2
        exit 1
      fi
      shift 2
      ;;
    --ref)
      REF="${2:-}"
      HAS_REF="true"
      if [[ -z "$REF" ]]; then
        echo "ERROR: --ref requires a branch, tag, or commit." >&2
        exit 1
      fi
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$HAS_REF" == "true" && "$MODE" != "repo" ]]; then
  echo "ERROR: --ref requires --repo." >&2
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: 'uv' is required but not found on PATH. Install uv from https://docs.astral.sh/uv/" >&2
  exit 1
fi

if [[ "$MODE" == "local" ]]; then
  echo "Installing ontology-toolkit from local checkout: $SCRIPT_DIR"
  uv tool install --force "$SCRIPT_DIR"
  MARKETPLACE_SRC="$SCRIPT_DIR"
else
  if [[ "$REPO_URL" == git+* ]]; then
    INSTALL_SPEC="${REPO_URL}@${REF}"
  else
    INSTALL_SPEC="git+${REPO_URL}@${REF}"
  fi
  echo "Installing ontology-toolkit from git: $INSTALL_SPEC"
  uv tool install --force "$INSTALL_SPEC"
  MARKETPLACE_SRC="${REPO_URL#git+}"
fi

uv tool update-shell >/dev/null 2>&1 || true

BIN_DIR="$HOME/.local/bin"
export PATH="$BIN_DIR:$PATH"

if ! command -v ont >/dev/null 2>&1; then
  echo "ERROR: 'ont' was not found on PATH after installation (checked $BIN_DIR)." >&2
  exit 1
fi

if ! command -v ontology-mcp >/dev/null 2>&1; then
  echo "ERROR: 'ontology-mcp' was not found on PATH after installation (checked $BIN_DIR)." >&2
  exit 1
fi

ONT_BIN="$(command -v ont)"
echo "Verified binaries:"
echo "  ont:          $ONT_BIN"
echo "  ontology-mcp: $(command -v ontology-mcp)"

echo "Verifying/fetching SHA256-pinned TLC jar into ~/.ontology-toolkit/tools/..."
"$ONT_BIN" setup --fetch-tlc >/dev/null || echo "WARN: TLC jar fetch/verify failed; BFS engine still works without Java/TLC." >&2

cat <<EOF

Installation complete!

Add the marketplace and install the plugin in Claude Code:
  /plugin marketplace add $MARKETPLACE_SRC
  /plugin install ontology@ontology-toolkit

(For architecture/elicitation sessions, also install:)
  /plugin install ontology-architect@ontology-toolkit

Or load directly for local testing without marketplace registration:
  claude --plugin-dir $SCRIPT_DIR/plugin/ontology
EOF
