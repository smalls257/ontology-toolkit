#!/usr/bin/env bash
# Run the semgrep version pinned in .semgrep/VERSION, or fail loudly.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pinned="$(tr -d '[:space:]' < "$repo_root/.semgrep/VERSION")"

candidates=()
if [ -n "${SEMGREP_BIN:-}" ]; then
    IFS=':' read -r -a candidates <<< "$SEMGREP_BIN"
else
    common_git_dir="$(git -C "$repo_root" rev-parse --git-common-dir 2>/dev/null || true)"
    case "$common_git_dir" in
        /*) main_root="$(cd "$(dirname "$common_git_dir")" && pwd)" ;;
        ?*) main_root="$(cd "$repo_root/$(dirname "$common_git_dir")" && pwd)" ;;
        *) main_root="$repo_root" ;;
    esac
    candidates=(
        "$repo_root/.venv/bin/semgrep"
        "$main_root/.venv/bin/semgrep"
        "$HOME/.local/bin/semgrep"
    )
    on_path="$(command -v semgrep || true)"
    [ -n "$on_path" ] && candidates+=("$on_path")
fi

found=()
for candidate in ${candidates[@]+"${candidates[@]}"}; do
    [ -x "$candidate" ] || continue
    bin_dir="$(dirname "$candidate")"
    version="$(PATH="$bin_dir:$PATH" SEMGREP_ENABLE_VERSION_CHECK=0 "$candidate" --version 2>/dev/null | tail -n 1 | tr -d '[:space:]')" || version=""
    if [ "$version" = "$pinned" ]; then
        PATH="$bin_dir:$PATH" exec "$candidate" "$@"
    fi
    found+=("$candidate=${version:-unknown}")
done

echo "[semgrep-pinned] need semgrep $pinned (.semgrep/VERSION); found: ${found[*]:-none}" >&2
echo "[semgrep-pinned] install via: uv tool install semgrep==$pinned (or point SEMGREP_BIN at one)" >&2
exit 1
