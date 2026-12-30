#!/usr/bin/env bash
# Symlinks tracked git hooks into .git/hooks/ so local commits execute all gates.
set -euo pipefail

repo_root="$(git rev-parse --show-toplevel)"
for hook in "$repo_root"/scripts/hooks/*; do
    name="$(basename "$hook")"
    target="$repo_root/.git/hooks/$name"
    ln -sf "../../scripts/hooks/$name" "$target"
    echo "installed: $name -> .git/hooks/$name"
done
