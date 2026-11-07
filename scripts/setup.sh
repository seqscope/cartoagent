#!/usr/bin/env bash
# One-time setup of a cartoagent checkout (laptop or server):
#   1. fetch the C++ tool submodules (extern/punkst, pmpoint, spatula) if they are not checked out
#   2. build the tools that are missing (scripts/build-tools.sh); skip with SKIP_BUILD=1
#   3. download the go-pmtiles binary (extern/pmtiles/install.sh)
#   4. create .venv with uv and install cartoagent editable with the dev and docs extras
#   5. link skills into .claude/skills
#   6. link the cartoagent command into ~/.local/bin (only that command, not the venv's python), so every
#      terminal finds it; set CARTOAGENT_BIN_DIR to use another directory, or CARTOAGENT_BIN_DIR= to skip
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
say() { echo "[setup] $*"; }

for t in punkst pmpoint spatula; do
  # Only fetch a submodule that is not checked out yet; never reset an existing checkout.
  if [[ -z "$(ls -A "extern/$t" 2>/dev/null)" ]]; then
    git submodule update --init --recursive "extern/$t" || say "could not fetch extern/$t"
  fi
done

if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  for t in punkst pmpoint spatula; do
    if [[ -x "extern/$t/bin/$t" ]]; then
      say "$t: extern/$t/bin/$t"
    else
      say "building $t (scripts/build-tools.sh $t; SKIP_BUILD=1 to skip)"
      scripts/build-tools.sh "$t" || say "WARNING: building $t failed; see docs/guides/building-tools.md"
    fi
  done
fi
extern/pmtiles/install.sh || say "note: could not download go-pmtiles (needed for raster basemaps only)"

if command -v uv >/dev/null; then
  [[ -d .venv ]] || uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python -e '.[dev,docs]'
else
  say "uv not found; falling back to python3 -m venv + pip (install uv: https://docs.astral.sh/uv/)"
  [[ -d .venv ]] || python3 -m venv .venv
  .venv/bin/pip install -e '.[dev,docs]'
fi

scripts/link-skills.sh

BIN_DIR="${CARTOAGENT_BIN_DIR-$HOME/.local/bin}"
if [[ -n "$BIN_DIR" ]]; then
  mkdir -p "$BIN_DIR"
  if [[ -e "$BIN_DIR/cartoagent" && ! -L "$BIN_DIR/cartoagent" ]]; then
    say "WARNING: $BIN_DIR/cartoagent is a real file, not a link; left as it is"
  else
    old="$(readlink "$BIN_DIR/cartoagent" 2>/dev/null || true)"
    ln -sfn "$ROOT/.venv/bin/cartoagent" "$BIN_DIR/cartoagent"
    say "linked $BIN_DIR/cartoagent -> $ROOT/.venv/bin/cartoagent"
    if [[ -n "$old" && "$old" != "$ROOT/.venv/bin/cartoagent" ]]; then
      say "NOTE: it pointed to $old before; run 'cartoagent workspace init' again in each Workspace"
    fi
  fi
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) say "NOTE: $BIN_DIR is not on PATH; add to ~/.zshrc or ~/.bashrc:  export PATH=\"$BIN_DIR:\$PATH\"" ;;
  esac
  # Another cartoagent earlier on PATH (e.g. an old copy in a virtual environment an editor activates) shadows it.
  first="$(command -v cartoagent 2>/dev/null || true)"
  if [[ -n "$first" && "$first" != "$BIN_DIR/cartoagent" ]]; then
    say "WARNING: in this shell 'cartoagent' runs $first, which comes before $BIN_DIR on PATH."
    say "  Remove that old copy (e.g. <its environment>/bin/python -m pip uninstall cartoagent) or put $BIN_DIR first;"
    say "  an editor such as VS Code may activate that environment in every terminal (python.defaultInterpreterPath)."
  fi
fi

.venv/bin/cartoagent doctor || true
say "done. Start your work in a Workspace: cartoagent workspace init <folder>, then claude in that folder"
