# Reference data: single-cell references and gene sets

Some evidence needs data the Catalog does not hold: a single-cell reference (which cell type does a label look
like?) and gene sets (which pathways do its top genes hit?). cartoagent ships none. There are three ways to get
them, all local or public, and none uploads anything (docs/adr/0008).

| What | Where it comes from | Command | Read by |
|---|---|---|---|
| single-cell reference | a local TSV the user supplies | none | `annotate reference`, `annotate evidence --reference` |
| single-cell reference | the CELLxGENE Census (anonymous read) | `annotate reference build` | the same |
| gene sets | a local GMT or JSON file the user supplies | none | `genesets ora --sets` |
| gene sets | MSigDB (public HTTPS download) | `genesets fetch msigdb` | the same |

## A local single-cell reference

A TSV: first column genes, then one column per cell type of counts or normalised expression (not log). A type x
gene table is transposed when the genes are in the header. Optionally a sidecar `<ref>.json` beside `<ref>.tsv`
with `{"types": {"<type>": {"nuclei": n, "donors": d}}}`, which `--min-nuclei` needs. Columns named
`<type> | normal` and `<type> | disease` give the disease-minus-normal hint. Keep the file in the Runbook (under
`ref/`) or say where it came from.

## A reference built from the CELLxGENE Census

```bash
cartoagent annotate reference build DATASET --genes catalog --layer MODEL \
    --census RELEASE --organism homo_sapiens --collection "COLLECTION NAME PREFIX" [--title "TITLE PREFIX"] \
    [--split disease] [--blocks 30 --block 20000] -o RUNBOOK/ref/NAME
```

- Needs the optional dependency: `pip install '.[census]'` (cellxgene-census, with tiledbsoma). It is not in the
  Docker image; without it the command exits 4 and says so.
- `--census` is the release date, the folder name under `s3://cellxgene-census-public-us-west-2/cell-census/`.
  There is no default: pick a release and name it in the Runbook.
- `--organism` is `homo_sapiens` or `mus_musculus`, matching the panel.
- `--collection` and `--title` select Census datasets by the start of their collection name and dataset title. Only
  primary nuclei are read: an atlas often repeats its nuclei in per-tissue datasets that are not primary, so pick
  the dataset that holds the primary copy (the command says when a selection holds none).
- `--genes catalog` reads the genes of the Dataset (of the model given with `--layer`, else of the Sample); a file
  with one gene per line also works. Genes missing from the Census are listed in the sidecar.
- Random contiguous blocks of nuclei are read (fixed `--seed`); with enough blocks every nucleus is read. A block
  spans a few donors, so check the donors per type in the sidecar before trusting a rare type.
- `--min-nuclei` is optional here; every type is kept and its nuclei are recorded, so `annotate reference
  --min-nuclei N` can leave sparse types out later. A type with few nuclei is mostly ambient RNA and can win a
  projection spuriously.

It writes `NAME.tsv` (gene x cell type, counts per 10k over the genes read), the sidecar `NAME.json` (release,
organism, collection, title, datasets with ids and titles, nuclei and donors per type, missing genes) and a
provenance JSON. Then:

```bash
cartoagent annotate reference DATASET --layer MODEL --reference RUNBOOK/ref/NAME.tsv --no-call -o OUT
```

Cite the Census release and the datasets in the sidecar when the projection is reported.

## Gene sets from MSigDB

```bash
cartoagent genesets fetch msigdb --release RELEASE --species human --collections H,C2:CP:REACTOME,C5:GO:BP \
    -o RUNBOOK/ref/msigdb
cartoagent genesets ora STATS.tsv --score-col z --top 50 \
    --sets RUNBOOK/ref/msigdb/h.all.vRELEASE.Hs.symbols.gmt -o OUT
```

- `--release` has no default (e.g. `2026.2`; the species suffix is added; `7.5.1` for an older human release).
- Human codes are `H`, `C1` to `C9` with sub-collections joined by `:` (`C2:CP:REACTOME`); mouse codes are `MH`,
  `M1`, `M2`, `M3`, `M5`, `M7`, `M8` (`M5:GO:BP`). `ALL` is the whole release.
- The GMT files are written unchanged, with `msigdb.sources.json` beside them (URL, release, sha256, number of sets,
  licence note). A file whose sha256 still matches is not downloaded again; downloads are also cached under the
  cartoagent cache. With `CARTOAGENT_OFFLINE` set only cached files are used.
- `genesets ora` records the source, release and sha256 of each fetched file and the licence note in its
  provenance, and flags a file edited since the download.
- The command prints the MSigDB licence terms. Read them before using the sets: MSigDB is CC BY 4.0, and some
  collections (KEGG, BioCarta) carry further terms. Check the current terms on the MSigDB licence page.

## What the Runbook records

Name every reference with its source and version in the README's *How the prompt was handled* and in the Summary:
"Census RELEASE, collection X (N datasets), types with at least M nuclei" or "MSigDB RELEASE Hs, H and
C2:CP:REACTOME". Keep local reference files in the Runbook, or name where they came from; the provenance JSONs
hold the sha256 of what was read.

## How to read the evidence

A reference is a cohort, not this tissue's donors. A projection says a label resembles a reference cell type; a
program shared across cell types, a spatial niche or a technical factor has no single-type match. Gene-set hits
support a name, they do not make it: report the overlap genes, and say when a set is large or generic.
