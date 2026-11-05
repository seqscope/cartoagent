#!/usr/bin/env bash
# Download the prebuilt go-pmtiles CLI (https://github.com/protomaps/go-pmtiles) for this platform into
# extern/pmtiles/bin/pmtiles (pmtiles.exe on Windows), where cartoagent looks first (tools.find_binary("pmtiles")).
# Not a submodule: only the release binary is fetched. Supported: macOS (arm64, x86_64), Linux (arm64,
# x86_64) and Windows (Git Bash / MSYS2; native PowerShell: install.ps1).
#   extern/pmtiles/install.sh              # pinned version below; no-op if it is already installed
#   extern/pmtiles/install.sh --force      # re-download
#   PMTILES_VERSION=1.30.1 extern/pmtiles/install.sh
set -euo pipefail
VERSION="${PMTILES_VERSION:-1.31.2}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

case "$(uname -s)" in
  Darwin) OS=Darwin ;;
  Linux) OS=Linux ;;
  MINGW*|MSYS*|CYGWIN*) OS=Windows ;;
  *) echo "[pmtiles] unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ARCH=arm64 ;;
  x86_64|amd64) ARCH=x86_64 ;;
  *) echo "[pmtiles] unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

# Release asset names (v1.31.x): the macOS zips use "go-pmtiles-", the others "go-pmtiles_".
case "$OS" in
  Darwin) ASSET="go-pmtiles-${VERSION}_${OS}_${ARCH}.zip" ;;
  Linux) ASSET="go-pmtiles_${VERSION}_${OS}_${ARCH}.tar.gz" ;;
  Windows) ASSET="go-pmtiles_${VERSION}_${OS}_${ARCH}.zip" ;;
esac
EXE=pmtiles
[[ "$OS" == Windows ]] && EXE=pmtiles.exe
BIN="$DIR/bin/$EXE"

if [[ -x "$BIN" && $FORCE -eq 0 ]] && "$BIN" version 2>/dev/null | grep -q "pmtiles ${VERSION},"; then
  echo "[pmtiles] $("$BIN" version | head -1): $BIN"
  exit 0
fi

URL="https://github.com/protomaps/go-pmtiles/releases/download/v${VERSION}/${ASSET}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "[pmtiles] downloading $URL" >&2
if command -v curl >/dev/null; then
  curl -fL --retry 3 -o "$TMP/$ASSET" "$URL"
elif command -v wget >/dev/null; then
  wget -q -O "$TMP/$ASSET" "$URL"
else
  echo "[pmtiles] need curl or wget" >&2; exit 1
fi

mkdir -p "$TMP/x"
case "$ASSET" in
  *.zip) unzip -q -o "$TMP/$ASSET" -d "$TMP/x" ;;
  *.tar.gz) tar -xzf "$TMP/$ASSET" -C "$TMP/x" ;;
esac
FOUND="$(find "$TMP/x" -type f -name "$EXE" | head -1)"
[[ -n "$FOUND" ]] || { echo "[pmtiles] $EXE not found in $ASSET" >&2; exit 1; }

mkdir -p "$DIR/bin"
mv -f "$FOUND" "$BIN"
chmod +x "$BIN"
# macOS: drop the quarantine flag so Gatekeeper does not block the downloaded binary.
[[ "$OS" == Darwin ]] && xattr -d com.apple.quarantine "$BIN" 2>/dev/null || true
echo "[pmtiles] $("$BIN" version | head -1): $BIN"
