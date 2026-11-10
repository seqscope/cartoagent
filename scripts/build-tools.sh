#!/usr/bin/env bash
# Build the C++ tools from the pinned submodules into extern/<tool>/bin/<tool>, where cartoagent looks first.
#
#   scripts/build-tools.sh                  # punkst, pmpoint, spatula
#   scripts/build-tools.sh punkst           # one tool
#   JOBS=16 scripts/build-tools.sh          # parallel jobs (default: number of CPUs)
#   PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON" scripts/build-tools.sh punkst
#   PUNKST_TBB=fetch scripts/build-tools.sh punkst   # build oneTBB with punkst (default auto: only when needed)
#
# Needs: a C++17 compiler, cmake >= 3.15, autoconf/automake/libtool (htslib), and the libraries
# TBB (oneTBB 2021 or newer; built from source when the installed one is older), zlib, bzip2, xz/lzma, libpng, libcurl, libdeflate, openssl. See docs/guides/building-tools.md.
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

tbb_probe() {   # can CMake find a oneTBB (2021 or newer) that compiles and links? Prints what it found.
  local p rc=0
  p="$(mktemp -d "${TMPDIR:-/tmp}/cartoagent-tbb.XXXXXX")"
  cat > "$p/CMakeLists.txt" <<'EOF'
cmake_minimum_required(VERSION 3.15)
project(tbbprobe CXX)
set(CMAKE_CXX_STANDARD 17)
find_package(TBB QUIET)
if (NOT TBB_FOUND)
  message(STATUS "cartoagent-tbb: none")
  message(FATAL_ERROR "no TBB")
endif()
message(STATUS "cartoagent-tbb: TBB ${TBB_VERSION} (${TBB_DIR})")
add_executable(probe probe.cpp)
target_link_libraries(probe TBB::tbb)
EOF
  cat > "$p/probe.cpp" <<'EOF'
#include <tbb/parallel_pipeline.h>
#include <tbb/global_control.h>
#include <tbb/parallel_for.h>
int main() {
  tbb::global_control c(tbb::global_control::max_allowed_parallelism, 1);
  tbb::parallel_for(0, 2, [](int) {});
  return 0;
}
EOF
  if cmake -S "$p" -B "$p/b" "$@" > "$p/log" 2>&1 && cmake --build "$p/b" >> "$p/log" 2>&1; then
    rc=0
  else
    rc=1
  fi
  grep -o 'cartoagent-tbb: .*' "$p/log" | head -1 | sed 's/^cartoagent-tbb: //'
  rm -rf "$p"
  return "$rc"
}

build_punkst() {
  # TBB: punkst needs oneTBB 2021 or newer (tbb/parallel_pipeline.h). Older TBB, such as Ubuntu 20.04's
  # libtbb-dev (2020), is found by CMake but fails at compile time. PUNKST_TBB=auto (default) uses the TBB CMake
  # finds when a test program compiles against it, otherwise punkst's own -DFETCH_TBB=ON (downloads oneTBB and
  # builds it with punkst; a few minutes more). PUNKST_TBB=system or PUNKST_TBB=fetch forces one of the two.
  local d="$ROOT/extern/punkst" b="$ROOT/extern/punkst/build" extra=() flags=(-DCMAKE_BUILD_TYPE=Release)
  local mode="${PUNKST_TBB:-auto}" found
  read -r -a extra <<< "${PUNKST_CMAKE_FLAGS:-}"
  case "$mode" in
    auto)
      if found="$(tbb_probe ${extra[@]+"${extra[@]}"})"; then
        mode=system; say "TBB: using $found"
      else
        mode=fetch
        if [[ -n "$found" && "$found" != none ]]; then
          say "TBB: found $found, but punkst needs oneTBB 2021 or newer (tbb/parallel_pipeline.h)"
        else
          say "TBB: no TBB found"
        fi
        say "TBB: building oneTBB from source with punkst (-DFETCH_TBB=ON; needs git and internet, a few minutes)."
        say "  To use an installed oneTBB instead, see docs/guides/building-tools.md (TBB)."
      fi ;;
    system|fetch) say "TBB: PUNKST_TBB=$mode" ;;
    *) say "PUNKST_TBB must be auto, system or fetch (got '$mode')"; exit 2 ;;
  esac
  # CMAKE_DISABLE_FIND_PACKAGE_TBB keeps punkst from picking up the old TBB again, so FETCH_TBB takes effect.
  if [[ "$mode" == fetch ]]; then flags+=(-DFETCH_TBB=ON -DCMAKE_DISABLE_FIND_PACKAGE_TBB=ON); fi
  # A build folder configured with another TBB keeps it in its cache: configure that folder afresh.
  if [[ -f "$b/CMakeCache.txt" && "$(cat "$b/.cartoagent-tbb" 2>/dev/null)" != "$mode" ]]; then
    say "TBB choice changed; configuring $b afresh"
    rm -f "$b/CMakeCache.txt"
  fi
  mkdir -p "$b"
  if ! cmake -S "$d" -B "$b" "${flags[@]}" ${extra[@]+"${extra[@]}"}; then
    say "configuring punkst failed; the libraries it needs are listed in docs/guides/building-tools.md"
    return 1
  fi
  echo "$mode" > "$b/.cartoagent-tbb"
  if cmake --build "$b" --parallel "$JOBS" 2>&1 | tee "$b/cartoagent-build.log"; then
    return 0
  fi
  # Link-time optimisation is unreliable with some toolchains (punkst docs, Performance and portability):
  # when the failure mentions LTO and the user did not set ENABLE_LTO, build once more without it.
  if grep -qiE 'lto|lto-wrapper|plugin needed to handle' "$b/cartoagent-build.log" \
     && [[ " ${extra[*]-} " != *"ENABLE_LTO"* ]]; then
    say "the build failed in link-time optimisation; building again with -DENABLE_LTO=OFF"
    cmake -S "$d" -B "$b" "${flags[@]}" ${extra[@]+"${extra[@]}"} -DENABLE_LTO=OFF
    cmake --build "$b" --parallel "$JOBS" && return 0
  fi
  say "building punkst failed; see $b/cartoagent-build.log and docs/guides/building-tools.md"
  return 1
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
