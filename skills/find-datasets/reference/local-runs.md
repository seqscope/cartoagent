# Local Run directories: what works with which files

A **Run directory** is the output root of one cartloader run on this machine: its **FICTURE2 output** in `fic/`
and, usually, the Catalog cartloader built from it in `cartl/`. cartoagent reads it in place, never writes into it,
and decides the **Access mode** when the Dataset opens (`docs/adr/0010-local-ficture2-route.md`). Read the mode
before the first analysis command:

```bash
cartoagent --json info -d <dir> [-s <sample>]     # result.access.mode, result.capabilities, result.assets.fic
```

## Layout and the `-d` forms

```text
<dir>/
  fic/                                   FICTURE2 output
    <m>.model.tsv                        a Model's matrix (shared by the run's Samples)
    samples/<s>/ficture.params.json      one parameter file per Sample (what makes <dir> a Run directory)
    samples/<s>/<s>.tiled.tsv, .index    the molecules
    samples/<s>/<s>.<m>_pixel.bin, .index    a Model's decode (single-molecule or pixel mode)
    samples/<s>/<s>.<m>.results.tsv.gz   the Model's hexagons (exact theta)
    samples/<s>/<s>.hex_<N>.txt, .json   hexagon units of width N
    samples/<s>/<s>.<c>.leiden.tsv.gz, .leiden.xy.tsv.gz, .sptsv.*   a Cell model's per-cell tables
  cartl/                                 the Catalog: catalog.yaml (or multi-catalog.yaml), PMTiles, rasters
    samples/<s>/catalog.yaml
```

- These all open the same Dataset: `<dir>`, `<dir>/fic`, `<dir>/cartl`, `<dir>/cartl/samples/<s>` and
  `<dir>/cartl/samples/<s>/catalog.yaml`. Other folders beside them (copies such as `fic1/`, `custom/`, `tsv/`) are
  ignored; a Catalog under one of them opens on its own as `local-catalog`.
- **Nested `<dir>/fic/fic/`:** `-d <dir>` exits 4 with the hint; pass `-d <dir>/fic`.
- **A `cartl/` with no catalog file** (for example only rasters) counts as no Catalog. There is no per-file fallback
  to a remote Catalog: the local Catalog is the record when it exists.
- **Samples.** `-s` takes the Catalog's Sample; for a single-sample run the FICTURE2 Sample folder name
  (`fic/samples/<s>`) is also accepted. Catalog Sample folders map to the FICTURE2 Sample folders by name or by the
  `-<s>` ending; when that is ambiguous, or a
  run holds several Catalogs and no `multi-catalog.yaml`, the command exits 3 with the choices: ask the user.

## The four Access modes

| `access.mode` | Input | Catalog used (file list, factor tables) | Routes | CartoScope |
|---|---|---|---|---|
| `remote` | CartoStore id, `s3://` or `https://` URL, CartoScope link | the remote Catalog | `pmtiles` | `self` |
| `local-run` | a Run directory with a `cartl/` Catalog | the local `cartl/` Catalog | `fic` where the files exist, else local PMTiles | through a verified public copy only |
| `local-catalog` | a local Catalog with no `fic/` | the local Catalog | `pmtiles` (local files) | through a verified public copy only |
| `local-fic` | a Run directory with `fic/` and no `cartl/` Catalog | its public copy (remote; its model tables must match `fic/`'s, checked on first use) | `fic`; the public copy's PMTiles for what `fic/` lacks | through the public copy |

A `local-fic` run needs a paired public Catalog: an Alias `public:`, the `source.catalog` of a local
`metainfo.yaml`, or its id in the CartoStore index. Without one it exits 4 naming those three ways; cartoagent never
builds a Catalog from `fic/`. Ask the user for the public Catalog rather than guessing one.

## What each file enables

| Files | What works on the fic route |
|---|---|
| `<s>.tiled.tsv/.index` | the molecule table (`extract`, `composition`, `crosstab`, `pseudobulk`, `sankey`, `profile`, `de genes`, `draw molecules`, `draw genes` with genes checked against the run's feature list) |
| `<s>.<m>_pixel.bin/.index` | the decode Layer `<m>`: `composition` (for single-molecule decodes, the per-factor totals punkst `tile-op --prob-dot` computes from the decode itself; `--from-molecules` adds up the molecule table instead), `markers`, `draw factors` (the decode itself), `de region` and `de samples` (punkst `--anno`; pixel-mode decodes add `--pts`), `roi detect`, `roi show`, `compare-models --spatial` |
| every `decode_params` entry of a Model other than the one the Catalog names | its own Layer `<m>-<decode>`, listed in `capabilities.local_only_layers` |
| `<s>.<m>.results.tsv.gz` | the Model's hexagons (`draw hex`, `extract --hex`, and the commands that read hexagons, such as `models qc`, `hosts` and `domains partition`) |
| `<s>.hex_<N>.*` and `fic/<m>.model.tsv` | `de samples --method pois\|nb` and `fit prep` reuse them, only when `--hex-size` equals N (the width still comes from the user or the model id) |
| `<s>.<c>.leiden.tsv.gz`, `.leiden.xy.tsv.gz` | the `<c>-cell` Layer and cell centroids |
| `<s>.<c>.sptsv.*` | `sc mex --whole` on real cells (spatula `sptsv2mex`) |

Always from the Catalog, on every route: cell polygons and boundaries (`draw cells`, `roi from-cells`), rasters
(`draw raster`, `raster *`, `extract --raster`), per-gene bins, factor names and colours, `metainfo.yaml`,
`info --check-genes-all`, and the hexagon PMTiles of a Model without `results.tsv.gz`. AWS Lambda never takes the fic
route.

## Choosing the route

- `--source auto` (the default) takes the fic route when the files the command needs exist, else the Catalog's
  PMTiles. `--source pmtiles` reproduces the public Catalog's numbers (`align search` and `sections detect` use
  `--source` for their input kind and always read on the auto route); `--source fic` exits 4 with the reason when
  it cannot be met (remote input, a missing `.bin`, a 3D index).
- Each output's `.provenance.json` records the concrete route under `inputs.dataset` (with the run's files read and
  their fingerprints). Say the route next to every number you report.
- Comparisons never mix routes: fic coordinates are raw, PMTiles coordinates are quantized (up to about 0.03 µm
  apart), so `compare-models --spatial`, `markers --compare` and multi-Sample runs read one route for both sides.
- A Layer only the run holds (`capabilities.local_only_layers`, or a Model absent from `cartl/`) cannot be read with
  `--source pmtiles`, shown in CartoScope, or treated as a Catalog Model in a Names table until it is deployed.

## How the routes differ (measured on a Xenium Run directory)

- **Single-molecule decodes:** the same molecules and the same mass per gene and Factor (to rounding);
  coordinates within 0.03 µm. Every command reads a decode from the same molecule table on both routes, so
  molecules the decode left unlabelled are counted on both.
- **ROI edges:** on the fic route punkst rounds an ROI outline to a 0.1 µm grid, so a few molecules lying up to
  about 0.085 µm outside the ROI can be counted in it (and a few just inside left out). This is accepted: it moves
  a handful of molecules at the edge, never the inside of a region.
- **Pixel-mode decodes:** the fic route labels molecules on pixel edges that the published PMTiles lose (a few
  percent more labelled molecules), so composition, DE and markers of such a Layer differ slightly between
  `--source auto` and `--source pmtiles`. This is expected; report the route.
- **`-cell` Layers:** a Catalog's cells PMTiles can leave some cells without a label (about 1% of cells seen); the
  fic route labels them from the run's cluster table.
- **`sc mex --whole` on the fic route** uses the per-cell table FICTURE2 made, which keeps only the genes and
  cells that passed that run's count filter (genes with too few counts in cells first, then cells with too few
  counts). cartoagent reads the filter from the run's own Makefiles (the `spatula pixel2sptsv` command) and states
  it in the output, `per_cell_table_filter` of the result and `notes.sptsv_filter` of the provenance, with the
  cells and genes kept against every cell with molecules and every gene; it says "filter unknown" when the
  Makefiles do not have it. Every kept cell's counts equal the molecule route's. This is a choice of parameters,
  like a gene or cell count filter in Seurat or scanpy: say which filter was used next to the numbers, and use
  `--source pmtiles` to build the table from every cell.
- **Composition on the fic route** leaves `n_molecules` empty unless `--from-molecules`.
- **Cost:** a whole Xenium Sample of about 3 million molecules read in about 4 s on the fic route against about 14 s
  from a local Catalog (cold); a whole-Sample composition in about 1 s. Whole-Sample reads of local files need no
  `--allow-remote-whole` (a `local-fic` run reading its public copy's PMTiles still does).

## CartoScope for local data

CartoScope reads only public buckets. A local Dataset opens there only through a verified **public copy**: a public
Catalog with the same id, found through the Alias `public:`, the local `metainfo.yaml` `source.catalog`, or the
CartoStore index, that shares its Models and whose bbox (the local one at most 1 µm outside it, the public copy's at
most 1% beyond the local one) and catalog checksum (when recorded) agree; in a Run directory the FICTURE2 output's
Models and coordinate range must agree too. When the browser is asked for (`cartoscope url`, `stage`,
`script review-session`, `script alias-upload`), the model tables are compared as well: for every Model both hold, the local table
(`fic/<m>.model.tsv` in a Run directory, else the local Catalog's) and the public copy's must have the same genes,
the same number of Factors and the same values, allowing only for rounding in the files (0.001, plus one part in
a million of the value). A difference exits 4 naming the Model and how it differs; the result is kept in
`public_copy.checks.model_values`. Analysis commands make it only on a `local-fic` run, the first time they read a
model, DE or info table (those come from the public copy, the factor labels from `fic/`); a difference exits 4.
`capabilities.browser` says `public_copy` when it was accepted and false otherwise; `access.public_copy_problem` says
why not. `cartoagent cartoscope url` then prints the public copy's Launch URL with a warning; the page shows the public
copy, and Layers only the run holds are refused. Without a public copy, use the headless commands (skill
`cartoscope-browser`).

## In a Runbook

Give local data an Alias with both keys, so the Runbook's notebooks (or `run.sh`, in a Runbook of the earlier
layout) run on any machine:

```yaml
datasets:
  <alias>:
    local: <path to the Run directory, relative to the Runbook folder>
    public: <CartoStore id or Catalog URL of the public copy>
```

The local path is used where it exists, else the public reference with a warning. `runbook check` warns about an
Alias with only `local:`; Promotion requires `public:` and lists the results that only the fic route makes, to be
marked local-only in the note above the step that makes each (skill `runbooks`).
