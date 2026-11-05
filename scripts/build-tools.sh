#!/usr/bin/env bash
# Build the C++ tools from the pinned submodules into extern/<tool>/bin/<tool>, where cartoagent looks first.
#
#   scripts/build-tools.sh                  # punkst, pmpoint, spatula
#   scripts/build-tools.sh punkst           # one tool
#   JOBS=16 scripts/build-tools.sh          # parallel jobs (default: number of CPUs)
#   PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON" scripts/build-tools.sh punkst
#
# Needs: a C++17 compiler, cmake >= 3.15, autoconf/automake/libtool (htslib), and the libraries
# TBB, zlib, bzip2, xz/lzma, libpng, libcurl, libdeflate, openssl. See docs/guides/building-tools.md.
# Build directories stay inside each submodule (gitignored there or ignored via `ignore = dirty`).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JOBS="${JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}"
TOOLS=("$@")
[[ ${#TOOLS[@]} -eq 0 ]] && TOOLS=(punkst pmpoint spatula)

say() { echo "[build-tools] $*" >&2; }

ensure_checkout() {
  local t="$1"
  if [[ -z "$(ls -A "$ROOT/extern/$t" 2>/dev/null)" ]]; then
    say "extern/$t is empty; fetching the submodule"
    git -C "$ROOT" submodule update --init --recursive "extern/$t"
  fi
}

build_htslib_qgenlib() {   # pmpoint and spatula vendor htslib + qgenlib under submodules/
  local sub="$1/submodules"
  if [[ ! -f "$sub/htslib/libhts.a" ]]; then
    say "building htslib in $sub/htslib"
    (cd "$sub/htslib" && autoreconf -i && ./configure && make -j"$JOBS" lib-static)
  fi
  if [[ ! -f "$sub/qgenlib/lib/libqgen.a" ]]; then
    say "building qgenlib in $sub/qgenlib"
    cmake -S "$sub/qgenlib" -B "$sub/qgenlib/build" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$sub/qgenlib/build" --parallel "$JOBS"
  fi
}

build_punkst() {
  local d="$ROOT/extern/punkst"
  # shellcheck disable=SC2086
  cmake -S "$d" -B "$d/build" -DCMAKE_BUILD_TYPE=Release ${PUNKST_CMAKE_FLAGS:-}
  cmake --build "$d/build" --parallel "$JOBS"
}

build_htslib_tool() {
  local t="$1" d="$ROOT/extern/$1"
  build_htslib_qgenlib "$d"
  cmake -S "$d" -B "$d/build" -DCMAKE_BUILD_TYPE=Release
  cmake --build "$d/build" --parallel "$JOBS"
}

for t in "${TOOLS[@]}"; do
  case "$t" in
    punkst) ensure_checkout punkst; build_punkst ;;
    pmpoint|spatula) ensure_checkout "$t"; build_htslib_tool "$t" ;;
    *) say "unknown tool: $t (expected punkst, pmpoint or spatula)"; exit 2 ;;
  esac
  bin="$ROOT/extern/$t/bin/$t"
  [[ -x "$bin" ]] || { say "build finished but $bin is missing"; exit 1; }
  say "$t: $bin"
done
