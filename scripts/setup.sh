#!/usr/bin/env bash
# One-time setup of a cartoagent checkout (laptop or server):
#   1. fetch the C++ tool submodules (extern/punkst, pmpoint, spatula) and lite/ (cartoagent-lite, the package
#      cartoagent is built on) if they are not checked out
#   2. build the tools that are missing (scripts/build-tools.sh); skip with SKIP_BUILD=1
#   3. download the go-pmtiles binary (extern/pmtiles/install.sh)
#   4. create .venv with uv and install cartoagent editable with the dev, docs, notebook and lab extras
#      (lab is JupyterLab, which `cartoagent notebook open` starts)
#   5. link skills into the folders coding agents look in: .claude/skills, .agents/skills, .github/skills
#   6. link the cartoagent command into ~/.local/bin (only that command, not the venv's python), so every
#      terminal finds it; set CARTOAGENT_BIN_DIR to use another directory, or CARTOAGENT_BIN_DIR= to skip
#
# Options (scripts/setup.sh --help lists them):
#   --video  also install the optional extra "video" (playwright and imageio-ffmpeg, for the Help videos of
#            `cartoagent video`) and then run .venv/bin/playwright install chromium, which downloads a browser of
#            about 230 MB. If that download fails, the rest of the setup still finishes and says what to run by hand.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
say() { echo "[setup] $*"; }

usage() {
  cat <<'EOF'
Usage: scripts/setup.sh [--video] [--help]

One-time setup of a cartoagent checkout: the C++ tools, go-pmtiles, .venv with cartoagent, the skill links and the
cartoagent command in ~/.local/bin. Safe to run again.

Options:
  --video   also install the optional extra "video" (for the Help videos of `cartoagent video`) and then run
            .venv/bin/playwright install chromium, which downloads a browser of about 230 MB
  --help    show this message and stop

Settings (environment variables): SKIP_BUILD=1, CARTOAGENT_NO_UV=1, CARTOAGENT_PYTHON_IN_CHECKOUT=1,
CARTOAGENT_BIN_DIR; see the comments at the top of this script.
EOF
}

# Read the options before doing anything, so --help and a mistyped option change nothing.
VIDEO=0
for arg in "$@"; do
  case "$arg" in
    --video) VIDEO=1 ;;
    -h|--help) usage; exit 0 ;;
    *) say "ERROR: unknown option '$arg'"; usage >&2; exit 2 ;;
  esac
done

for t in punkst pmpoint spatula; do
  # Only fetch a submodule that is not checked out yet; never reset an existing checkout.
  if [[ -z "$(ls -A "extern/$t" 2>/dev/null)" ]]; then
    git submodule update --init --recursive "extern/$t" || say "could not fetch extern/$t"
  fi
done
# cartoagent-lite (lite/): the same rule, fetched only when the folder is empty.
if [[ -z "$(ls -A lite 2>/dev/null)" ]]; then
  git submodule update --init lite || say "could not fetch lite/ (cartoagent needs it)"
fi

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

# Python environment. uv resolves the dependencies in seconds and fetches Python 3.12 when the machine has no
# Python 3.11+. Plain pip can spend a very long time trying older versions of packages ("pip is looking at
# multiple versions of ..."), especially an old pip such as the one a system Python's venv starts with.
# Without uv on PATH, install it into extern/.uv (a private environment, nothing system-wide), then use it.
py_ok() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; }
# A script does not see shell aliases or functions, nor PATH entries added only for interactive shells, so also
# look where the uv installer puts it.
UV="$(command -v uv 2>/dev/null || true)"
for c in "${UV_INSTALL_DIR:-}/uv" "${XDG_BIN_HOME:-}/uv" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "$ROOT/extern/.uv/bin/uv"; do
  if [[ -z "$UV" && -x "$c" ]]; then UV="$c"; fi
done
if [[ -n "$UV" ]]; then say "uv: $UV"; fi
if [[ -z "$UV" && "${CARTOAGENT_NO_UV:-0}" != 1 ]]; then
  say "uv not found from this script (a shell alias or an interactive-only PATH entry is not visible here);"
  say "  installing it into extern/.uv (CARTOAGENT_NO_UV=1 to use plain pip instead)"
  if python3 -m venv extern/.uv && extern/.uv/bin/python -m pip install -q --upgrade pip uv; then
    UV="$ROOT/extern/.uv/bin/uv"
  else
    say "could not install uv (python3 -m venv needs the python3-venv package on Ubuntu); using plain pip"
    rm -rf extern/.uv
  fi
fi
if [[ -d .venv ]] && ! py_ok .venv/bin/python; then
  say "ERROR: .venv uses $(.venv/bin/python --version 2>&1 || echo 'a broken Python'); cartoagent needs Python 3.11 or newer."
  say "  Remove it (rm -rf $ROOT/.venv) and run scripts/setup.sh again."
  exit 1
fi
# uv keeps the Pythons it downloads under the home folder (~/.local/share/uv) and .venv/bin/python is a link to
# one of them. Where commands run in a sandbox that hides the home folder (a coding agent on a cluster), that link
# cannot be followed and every command fails with "bad interpreter". CARTOAGENT_PYTHON_IN_CHECKOUT=1 keeps the
# Python in extern/.python, inside the checkout, instead (a UV_PYTHON_INSTALL_DIR of your own is respected).
if [[ "${CARTOAGENT_PYTHON_IN_CHECKOUT:-0}" == 1 && -z "${UV_PYTHON_INSTALL_DIR:-}" ]]; then
  export UV_PYTHON_INSTALL_DIR="$ROOT/extern/.python"
  export UV_PYTHON_PREFERENCE=only-managed
  say "Python is kept inside the checkout: $UV_PYTHON_INSTALL_DIR"
fi
if [[ -n "$UV" ]]; then
  [[ -d .venv ]] || "$UV" venv --python 3.12 .venv
  "$UV" pip install --python .venv/bin/python -e '.[dev,docs,notebook,lab]'
else
  if [[ ! -d .venv ]]; then
    PY=""
    for c in python3.13 python3.12 python3.11 python3; do
      if command -v "$c" >/dev/null && py_ok "$(command -v "$c")"; then PY="$(command -v "$c")"; break; fi
    done
    if [[ -z "$PY" ]]; then
      say "ERROR: no Python 3.11 or newer found (python3 is $(python3 --version 2>&1)). Install uv"
      say "  (https://docs.astral.sh/uv/getting-started/installation/), which brings its own Python, and run setup again."
      exit 1
    fi
    "$PY" -m venv .venv
  fi
  .venv/bin/python -m pip install -q --upgrade pip   # an old pip resolves far more slowly
  .venv/bin/pip install -e '.[dev,docs,notebook,lab]'
fi

# --video: the optional extra "video" and the browser it drives. A failure here is reported, not fatal, so the
# rest of the setup (skill links, the cartoagent command) still happens.
if [[ "$VIDEO" == 1 ]]; then
  say "--video: installing the optional extra \"video\" (playwright, imageio-ffmpeg)"
  if [[ -n "$UV" ]]; then
    install_video_extra() { "$UV" pip install --python .venv/bin/python -e '.[video]'; }
  else
    install_video_extra() { .venv/bin/pip install -e '.[video]'; }
  fi
  if install_video_extra; then
    say "--video: downloading the Chromium browser for playwright (about 230 MB)"
    if ! .venv/bin/playwright install chromium; then
      say "WARNING: the browser download failed; the rest of the setup goes on. Run it by hand later:"
      say "  $ROOT/.venv/bin/playwright install chromium"
    fi
  else
    say "WARNING: installing the extra \"video\" failed; the rest of the setup goes on. Run by hand later:"
    if [[ -n "$UV" ]]; then
      say "  $UV pip install --python $ROOT/.venv/bin/python -e '$ROOT[video]'"
    else
      say "  $ROOT/.venv/bin/pip install -e '$ROOT[video]'"
    fi
    say "  $ROOT/.venv/bin/playwright install chromium"
  fi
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
say "done. Start your work in a Workspace: cartoagent workspace init <folder>, then start your coding agent"
say "  in that folder (claude, codex, agy, or the chat panel of VS Code; see docs/coding-agents.md)"
