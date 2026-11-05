# Building the tools

cartoagent drives four external tools. When several can do a job, the priority is punkst > spatula > pmpoint, and
statistical tests come from punkst:

| Tool | Source | Used for |
|---|---|---|
| punkst | submodule `extern/punkst` ([docs](https://yichen-si.github.io/punkst/)) | extracting regions from PMTiles (`export-pmtiles`), DE and conditional DE, pixel maps, tile operations |
| pmpoint | submodule `extern/pmpoint` | polygon PMTiles (cell boundaries, hexagons): `export-polygon` |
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

## CPU portability

punkst defaults to `-march=native` (`ENABLE_NATIVE_ARCH=ON`), so a binary built on one machine can crash with
SIGILL on an older CPU. On clusters with mixed node types, build on the oldest node type, or build portably:

```bash
PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON -DENABLE_LTO=OFF" scripts/build-tools.sh punkst
```

The Docker image uses exactly these flags on amd64 and `-DENABLE_PORTABLE_BUILD=ON` on arm64.

## Using tools installed elsewhere

cartoagent looks for tool X in this order: `$CARTOAGENT_<X>`, then `extern/<x>/bin/<x>`, then `PATH`.
`cartoagent doctor` shows which binary each tool resolves to, and its version: the submodule's `git describe`,
or `pmtiles version`.

## Updating a tool

The submodules are pinned. To move one forward:

```bash
git -C extern/punkst fetch && git -C extern/punkst checkout <commit-or-tag>
scripts/build-tools.sh punkst
make test
git add extern/punkst && git commit -m "Update punkst to <version>"
```

Never patch the tools inside `extern/`; fix them upstream.
