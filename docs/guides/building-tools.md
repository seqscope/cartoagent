# Building the tools

cartoagent drives four external tools. When several can do a job, the priority is punkst > spatula > pmpoint, and
statistical tests come from punkst:

| Tool | Source | Used for |
|---|---|---|
| punkst | submodule `extern/punkst` ([docs](https://yichen-si.github.io/punkst/)) | extracting regions from PMTiles (`export-pmtiles`), DE and conditional DE, pixel maps, tile operations |
| pmpoint | submodule `extern/pmpoint` | hexagons only when a hexagon file stores no centres (cartoagent reads hexagons and, since 2026-12-02, cell outlines in Python) |
| spatula | submodule `extern/spatula` | steps on downloaded files, e.g. `pseudobulk-from-decode` |
| go-pmtiles | release binary, `extern/pmtiles/install.sh` | raster PMTiles (DAPI, H&E basemaps), which punkst does not read |

All three C++ tools read `s3://` and `https://` PMTiles directly through libcurl, fetching only the byte ranges
a region needs.

## Build

```bash
scripts/build-tools.sh                 # all three, into extern/<tool>/bin/<tool>
scripts/build-tools.sh punkst          # one tool
JOBS=16 scripts/build-tools.sh
PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON" scripts/build-tools.sh punkst
extern/pmtiles/install.sh              # go-pmtiles
```

pmpoint and spatula first build their vendored htslib and qgenlib (`submodules/`). Build directories stay inside
each submodule; `.gitmodules` sets `ignore = dirty`, so they do not show up as changes.

## Dependencies

| Library | Ubuntu / Debian | macOS (Homebrew) |
|---|---|---|
| compiler, CMake | `build-essential cmake` | Xcode command line tools, `cmake` |
| autotools (htslib) | `autoconf automake libtool pkg-config` | `autoconf automake libtool pkg-config` |
| TBB | `libtbb-dev` | `tbb` |
| zlib, bzip2, xz | `zlib1g-dev libbz2-dev liblzma-dev` | `xz` |
| libpng | `libpng-dev` | `libpng` |
| libcurl, OpenSSL | `libcurl4-openssl-dev libssl-dev` | (system) |
| libdeflate | `libdeflate-dev` | `libdeflate` |

## TBB

punkst needs oneTBB 2021 or newer. Older TBB has no `tbb/parallel_pipeline.h`, so the build stops with
`fatal error: tbb/parallel_pipeline.h: No such file or directory`. Ubuntu 20.04's `libtbb-dev` (TBB 2020) and
CentOS/RHEL 7–8's `tbb-devel` are too old. Ubuntu 22.04 and newer, and Homebrew's `tbb`, are fine.

`scripts/build-tools.sh` checks this before building punkst. It compiles a small test program against the TBB that
CMake finds:

- If the program compiles, punkst uses that TBB.
- If not, the script says what it found and builds oneTBB from source together with punkst. This uses punkst's
  `-DFETCH_TBB=ON`, needs git and internet access, and adds a few minutes. The oneTBB library then lives in
  `extern/punkst/build/`, so keep that folder.

`PUNKST_TBB=system` or `PUNKST_TBB=fetch` forces one of the two. To use a oneTBB you installed yourself, without
root, do one of these, then run `scripts/build-tools.sh punkst`:

```bash
# oneTBB release package (x86_64 Linux; the version punkst's own guide uses); source its vars.sh in the same shell before building
wget https://github.com/uxlfoundation/oneTBB/releases/download/v2023.0.0/oneapi-tbb-2023.0.0-lin.tgz
tar -xzf oneapi-tbb-2023.0.0-lin.tgz
source oneapi-tbb-2023.0.0/env/vars.sh

# or conda / mamba
conda install -c conda-forge tbb-devel
export PUNKST_CMAKE_FLAGS="-DCMAKE_PREFIX_PATH=$CONDA_PREFIX"
```

If an earlier build of punkst failed, the script starts its configuration again when the TBB choice changes. You do
not need to delete `extern/punkst/build/` yourself. If the build fails during link-time optimisation and you did
not set `ENABLE_LTO`, the script builds once more with `-DENABLE_LTO=OFF`.

## CPU portability

punkst defaults to `-march=native` (`ENABLE_NATIVE_ARCH=ON`), so a binary built on one machine can crash with
SIGILL on an older CPU. On clusters with mixed node types, build on the oldest node type, or build portably:

```bash
PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON -DENABLE_LTO=OFF" scripts/build-tools.sh punkst
```

The Docker image uses exactly these flags on amd64 and `-DENABLE_PORTABLE_BUILD=ON` on arm64.

## Using tools installed elsewhere

cartoagent looks for tool X (punkst, pmpoint, spatula, pmtiles) in this order:

1. the variable `CARTOAGENT_<X>`, for example `CARTOAGENT_PUNKST`;
2. the checkout: `extern/<x>/bin/<x>`, where `scripts/build-tools.sh` puts it;
3. `<x>` on `PATH`;
4. when there is none it stops with one sentence that says what to run (`cannot find 'punkst': run
   scripts/build-tools.sh punkst or set CARTOAGENT_PUNKST`).

cartoagent never downloads a tool, also when one of its commands calls a function of cartoagent-lite, and it never
looks in the working folder of a lite script. The lite scripts have their own order, which ends in a download of the
punkst release (`lite/README.md`, section *punkst*). Both read the one name `CARTOAGENT_PUNKST`, so setting it gives
both packages the same punkst. cartoagent does not read lite's older name `CARTOAGENT_LITE_PUNKST`.

`cartoagent doctor` shows which binary each tool resolves to, and its version: the submodule's `git describe`,
or `pmtiles version`. punkst has no version option, so `doctor` also asks the punkst it found for each sub-command
cartoagent runs and prints one line per sub-command that punkst lacks ("this punkst is too old: it has no ...").
punkst v0.1.5 or newer is needed: `doctor` prints "this punkst is older than v0.1.5 ..." when the punkst it found
writes the label of a three-molecule test file empty (an older punkst loses the labels of whole tiles).

## Updating a tool

The submodules are pinned. To move one forward:

```bash
git -C extern/punkst fetch && git -C extern/punkst checkout <commit-or-tag>
scripts/build-tools.sh punkst
make test
git add extern/punkst && git commit -m "Update punkst to <version>"
```

Never patch the tools inside `extern/`; fix them upstream.
