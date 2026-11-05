# extern/pmtiles: go-pmtiles CLI

Prebuilt release binary of [go-pmtiles](https://github.com/protomaps/go-pmtiles), downloaded per machine
(not a submodule; `bin/` is gitignored). cartoagent uses it for raster PMTiles (DAPI, H&E basemaps), which punkst
does not read. Lookup order: `$CARTOAGENT_PMTILES`, `extern/pmtiles/bin/pmtiles`, then `pmtiles` on PATH.

```bash
extern/pmtiles/install.sh                     # macOS / Linux / Windows Git Bash (scripts/setup.sh runs it)
extern/pmtiles/install.sh --force             # re-download
PMTILES_VERSION=1.30.1 extern/pmtiles/install.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File extern\pmtiles\install.ps1   # Windows PowerShell (-Force, -Version X)
```

Platforms: macOS (arm64, x86_64), Linux (arm64, x86_64), Windows (arm64, x86_64). The pinned version is the
default `VERSION` in `install.sh` / `install.ps1`.
