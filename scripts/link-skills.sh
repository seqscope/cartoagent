#!/usr/bin/env bash
# Symlink each skills/<name>/ into the three folders coding agents look in, so that an agent started in this
# checkout finds the skills:
#   .claude/skills   Claude Code
#   .agents/skills   Codex, Antigravity, Cursor, Gemini CLI, Copilot CLI
#   .github/skills   Copilot in VS Code
# Links whose target no longer exists (renamed or deleted skills) are removed. Run after adding, renaming or
# removing a skill (setup.sh runs it). The links are tracked (relative), so a fresh clone has them already.
# A Workspace gets its links from `cartoagent workspace init`, not from this script.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

for folder in .claude/skills .agents/skills .github/skills; do
  DEST="$ROOT/$folder"
  mkdir -p "$DEST"
  made=0
  kept=0

  for d in "$ROOT"/skills/*/; do
    [[ -f "$d/SKILL.md" ]] || continue
    name="$(basename "$d")"
    target="../../skills/$name"
    if [[ -L "$DEST/$name" && "$(readlink "$DEST/$name")" == "$target" ]]; then
      kept=$((kept + 1))
      continue
    fi
    if [[ -e "$DEST/$name" && ! -L "$DEST/$name" ]]; then
      echo "[skills] $folder/$name is a real file or folder, not a link; left as it is"
      continue
    fi
    ln -sfn "$target" "$DEST/$name"
    echo "[skills] linked $folder/$name"
    made=$((made + 1))
  done

  # Prune dangling symlinks only; never touch real files or directories in the folder.
  for l in "$DEST"/*; do
    [[ -L "$l" ]] || continue
    if [[ ! -e "$l" ]]; then
      rm -- "$l"
      echo "[skills] removed dangling link $folder/$(basename "$l")"
    fi
  done

  echo "[skills] $folder: $((made + kept)) links ($made new or changed)"
done
