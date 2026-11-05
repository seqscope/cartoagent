#!/usr/bin/env bash
# Symlink each skills/<name>/ into .claude/skills/<name> so Claude Code started in this checkout loads them,
# and remove links whose target no longer exists (renamed or deleted skills). Run after adding, renaming or
# removing a skill (setup.sh runs it). The links are tracked (relative), so a fresh clone has them already.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="$ROOT/.claude/skills"
mkdir -p "$DEST"

for d in "$ROOT"/skills/*/; do
  [[ -f "$d/SKILL.md" ]] || continue
  name="$(basename "$d")"
  ln -sfn "../../skills/$name" "$DEST/$name"
  echo "[skills] linked $name"
done

# Prune dangling symlinks only; never touch real files or directories in .claude/skills.
for l in "$DEST"/*; do
  [[ -L "$l" ]] || continue
  if [[ ! -e "$l" ]]; then
    rm -- "$l"
    echo "[skills] removed dangling link $(basename "$l")"
  fi
done
