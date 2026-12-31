# A local FICTURE2 route, chosen by the input; public copies for the browser

The user decided (2026-11-08) that cartoagent reads a cartloader Run directory on this machine directly, including
its FICTURE2 output, and that the input decides what is possible. This supersedes the "no FICTURE2 binary route"
clause of [0001](0001-public-catalogs-only.md) (its anonymous-read, no-credentials and no-S3-writes rules stand) and
amends [0005](0005-local-punkst-fits-on-catalog-extracts.md).

The Access mode is decided once, when the Dataset opens:

| Input | Access mode | Catalog of record | Route | CartoScope |
|---|---|---|---|---|
| s3://, https://, CartoStore id, CartoScope link | `remote` | the remote Catalog | PMTiles only | yes |
| a Run directory with fic/ and a cartl/ Catalog | `local-run` | the local cartl/ Catalog | fic when its files exist, else local PMTiles | only through a public copy |
| a local catalog.yaml with no fic/ | `local-catalog` | the local Catalog | PMTiles (local files) | only through a public copy |
| a Run directory with fic/ and no cartl/ Catalog | `local-fic` | its public copy | fic; the public copy's PMTiles for what fic lacks | through the public copy |

- **Route.** `--source auto|pmtiles|fic` is the one option; `auto` takes the fic route when the needed files exist
  (punkst `tile-op` on `<s>.tiled.*` and `<s>.<m>_pixel.bin/.index`). Provenance records the concrete route, and
  `--source pmtiles` reproduces the public numbers. For single-molecule decodes the two routes give the same
  per-(gene, K) masses; pixel-mode decodes label a few percent more molecules on the fic route (the PMTiles lose
  molecules on pixel edges), so local and public numbers may differ slightly there. Per-molecule decode labels are
  always read from the molecule table, which joins `<s>.tiled` with the decode (2026-11-09: a decode's `.bin` is no
  longer dumped on its own), so molecules a decode left unlabelled are counted on both routes. The one direct read
  of a `.bin` is `composition` of a single-molecule decode, which sums punkst `tile-op --prob-dot` per-factor totals
  and takes the total count from `<s>.tiled`; the masses equal the molecule table's (`--from-molecules` uses the
  table instead). The fic route rounds an ROI outline to a 0.1 µm grid, so a few molecules up to about
  0.085 µm outside an ROI can be included; accepted. `sc mex --whole` on the fic route uses the run's per-cell
  table and its count filter, read from the run's Makefiles and stated with every result (accepted: a choice of
  parameters, like a count filter in Seurat or scanpy). The fic route is faster and
  keeps every decode of the run (each `decode_params` entry is a Layer; the one the Catalog names is the model's
  Layer, as cartloader keeps the last decode of a model with several).
- **Public copy.** A local Dataset gets a Launch URL only from a verified public copy: a public Catalog with the same
  id, found through the Runbook Alias `public:`, the local metainfo.yaml `source.catalog`, or the id in the
  CartoStore index, whose models, bbox (the local one at most 1 µm outside the public copy's, the public copy's at most
  1% of its size beyond the local one) and sha256 (when recorded, however the public copy was found) agree; in a Run
  directory the FICTURE2 output's models and coordinate range are checked too. When the browser is asked for (alias
  upload included), and in `local-fic` when an analysis command first reads a model, DE or info table of the public
  copy (2026-11-09: those tables then sit next to local decodes), the model tables of every shared model must also
  agree (2026-11-09): same
  genes, same number of factors, values within the files' rounding (`PUBLIC_COPY_MODEL_ATOL`, `PUBLIC_COPY_MODEL_RTOL`),
  the local table being `fic/<m>.model.tsv` in a Run directory, else the local Catalog's; recorded in
  `checks.model_values`.
  Layers only the local run holds are refused in the browser. A failed check exits 4 with the difference.
- **fic-only runs** need a paired public Catalog (Alias `public:`, metainfo source, or the id in the index);
  otherwise exit 4 naming those ways. No catalog is synthesized from fic/.
- **No silent per-asset fallback.** A local cartl/ Catalog is the record when it exists; a cartl/ without a catalog
  counts as absent.
- **Runbook Aliases** gain `local:` and `public:`: the local path when it exists on this machine, else the public
  reference with a warning. Promotion requires `public:`.
- **CLI only.** AWS Lambda and remote inputs never use the fic route.
- **[0005](0005-local-punkst-fits-on-catalog-extracts.md) amended:** fit prep and `de --method pois|nb` may reuse
  the run's hexagon units and model matrix when the requested width equals the run's (the width still comes from a
  flag or Parameter file). Fits stay local. fic models not in the cartl/ Catalog are not Catalog models for Names
  tables or the Labels store until deployed.

## Considered Options

- Keeping the PMTiles route only (0001): rejected; the user wanted the speed and the extra decodes of local output.
- Opt-in fic route: rejected; `auto` picks it, and provenance plus `--source pmtiles` keep public numbers
  reproducible.
- No browser at all for local input (the literal request): replaced by the verified public copy.
- Synthesizing a catalog from `ficture.params.json` for fic-only runs: rejected for now.
- Falling back to the remote Catalog asset by asset when cartl/ is partial: rejected; it hides what was read.
- Restoring the earlier toolkit's `--source bin|tsv|tiled` and `--remote`: rejected; one `--source` and the input decide.
- Config-defined extra decodes and layers (the earlier toolkit's `extra_decodes`, `extra_layers`): deferred.

## Consequences

- `ds.access` (mode, fic, browser, launch_from, public_copy, lambda) and `Dataset.provenance_record()` tell commands,
  skills and provenance which input and route a result came from; a record of local data no longer looks like the
  CartoStore one.
- Coordinates differ by up to 0.03 µm between routes (raw vs quantized): caches are route-specific and comparisons
  never mix routes.
- The bundled punkst must read `.bin`/`.index` files written by older builds; an unknown index header or a 3D index
  is refused.
- A nested `<dir>/fic/fic` is opened as `-d <dir>/fic`; `-d <dir>` exits 4 with that hint.
