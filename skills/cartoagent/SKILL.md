---
name: cartoagent
description: >
  Core skill for cartoagent: answering scientific questions about spatial-omics Datasets deployed in the
  CartoScope ecosystem (CartoStore s3://cartostore/ or another public bucket), or about a local cartloader Run
  directory and its FICTURE2 output, with the `cartoagent` CLI and punkst / pmpoint / spatula / go-pmtiles. Load
  it first for any cartoagent request: it sets the ground rules (read-only data: public Catalogs or the user's
  Run directory; private-by-default Runbooks; punkst-first statistics), the environment check, a check of what the
  input allows (`info --json`: whether FICTURE2 output can be read and whether CartoScope can show it), the
  vocabulary, the exit-code contract, and points to the request-type skills. Trigger phrases: "cartoagent", "CartoStore", "CartoScope dataset", "catalog.yaml", "run directory",
  "fic/", "analyse this dataset", "which datasets have", "look at this region".
---

# cartoagent (core)

## Ground rules

1. **Local outputs only.** Nothing is uploaded or published: no S3 writes, no claude.ai artifacts or docs,
   unless the user explicitly asks for that specific item. Findings go into the Runbook's `summary/`, preferably
   as a self-contained HTML report. In CartoScope (the user's own browser only), reads are free; ROI upload,
   rename or delete, burst draw and alias upload are confirmed once per batch; each Bookmark save needs the user's
   approval for that Bookmark and is always Unlisted.
2. **Private by default; the user states the tier.** Work happens in a Private Runbook in the Workspace: personal
   (`personal/<name>`) or group (`groups/<repo>/runbooks/<name>`), as the user says. Never create a Public Runbook
   or promote one unless the user says the analysis is public; commit only when asked; never run `git clone`,
   `fetch`, `pull` or `push` (give the user the commands, with `https://github.com/...` URLs); ask when unsure.
   **`<runbook>`** in every skill is the Runbook's folder as `cartoagent runbook new` or `runbook list` prints it;
   write it out literally in commands.
3. **Read-only data: public Catalogs, or the user's own Run directory.** Remote Catalogs are read anonymously;
   never ask for or use credentials. A local Run directory the user names (cartloader output with `fic/` and,
   usually, `cartl/`) is read too, including its FICTURE2 output (`docs/adr/0010-local-ficture2-route.md`).
   Never write into a Catalog or a Run directory: outputs go under the Runbook.
4. **punkst first.** Use punkst for extraction and statistics whenever it can do them (its conditional DE
   corrects for inflation). Python only aggregates tool output, except for a test punkst lacks; flag such a test
   to the user as a candidate for punkst.
5. **Scientific decisions belong to the user.** Which Dataset or Sample, which model, which region, what to call a
   factor: give the evidence and a recommendation, then wait. Names stay DRAFT until the user approves them;
   run `cartoagent names approve` only on the user's word.
6. **Look at every figure you make** before reporting it, and check numbers against the source tables.
7. **Make figures from recorded steps.** Every step behind a figure the user may keep is a cartoagent command or
   a saved script that calls `cartoagent.record.write`, never `python -c`: only then can the figure become a
   display item (`display-items` skill). Call a display item reproduced only after `figures verify` says verified.

## Before the first command

```bash
cartoagent doctor            # checkout, Workspace (personal/, group repositories), cache, tools, CartoStore
cartoagent runbook list      # existing Runbooks: tier and folder
```

- **A tool is missing:** point the user to `scripts/setup.sh` or `scripts/build-tools.sh <tool>`.
- **`cartoagent: command not found`:** `scripts/setup.sh` links the command into `~/.local/bin`; that directory
  must be on the user's PATH. **`doctor` says the Workspace is out of date:** ask the user to run
  `cartoagent workspace init` in it and restart Claude Code.
- **No Workspace** (`doctor` says so; `runbook new` exits 4): Claude Code runs in the checkout or a plain folder.
  Ask the user to run `cartoagent workspace init <folder>` and restart Claude Code there; only a Public Runbook can
  be made without one.
- **A group repository is named but not in the Workspace:** give the user the command to run themselves:
  `git clone https://github.com/<org>/<repository>.git <workspace>/groups/<repository>` (cartoagent never clones).
- **`doctor` shows a checkout the user did not expect** (for example a test copy): tell them; moving to another
  checkout is `scripts/setup.sh` there plus `cartoagent workspace init` in the Workspace, and the old one is removed
  with `cartoagent uninstall` (Getting started, section 7). Never run `uninstall` without being asked.

**Then open the Dataset once and read what its input allows:**

```bash
cartoagent --json info -d <ds> [-s <sample>]   # result.access (Access mode) and result.capabilities
```

| `access.mode` | Given as | Routes (`capabilities.routes`) | CartoScope (`capabilities.browser`) |
|---|---|---|---|
| `remote` | CartoStore id, `s3://` / `https://` Catalog URL, CartoScope link | `pmtiles` | `self` |
| `local-run` | a Run directory (`<dir>`, `<dir>/fic`, `<dir>/cartl`, a Sample's `catalog.yaml` in it) | `fic`, `pmtiles` | `public_copy` (a verified public copy) or `false` |
| `local-catalog` | a local `catalog.yaml` / folder with no `fic/` | `pmtiles` (local files) | `public_copy` or `false` |
| `local-fic` | a Run directory with `fic/` and no `cartl/` Catalog, paired with its public copy | `fic`, `pmtiles` (the public copy's) | `public_copy` |

- **Route.** Molecule commands take `--source auto|pmtiles|fic`. `auto` takes the fic route wherever the FICTURE2
  output has the files (faster; every decode of the run; no labels lost on export), else the Catalog's PMTiles.
  `--source pmtiles` reproduces the numbers of the public Catalog; say which route a result used (its provenance
  records it). Never mix routes in one comparison: fic coordinates are raw, PMTiles ones quantized.
- **Browser.** `capabilities.browser` false: no CartoScope for this Dataset; use the headless commands
  (skill `cartoscope-browser`, Headless first). `public_copy`: the page shows the public copy, so Layers in
  `capabilities.local_only_layers` cannot be shown there.
- **Exit 4 when opening a Run directory** names what is missing: a FICTURE2 output nested one level deeper (pass
  the folder the message names), or a Run directory without a `cartl/` Catalog and no public copy (give an Alias
  `public:`, skill `find-datasets`). Details: `skills/find-datasets/reference/local-runs.md`.

## Vocabulary (CONTEXT.md)

- **Dataset:** what `-d` names: the data and models one Catalog describes, either a single sample
  (`catalog.yaml`) or a Multi-sample dataset (`multi-catalog.yaml`); named by its CartoStore id or Catalog URL, or
  opened from a local Run directory.
- **Multi-sample dataset:** several Samples under one `multi-catalog.yaml`. Only the Models that file lists were
  fitted jointly and mean the same in every Sample; a Model only in one Sample's `catalog.yaml` (e.g. the
  platform's cell clustering) was fitted on that Sample alone and its Factors do not carry over.
- **Sample:** one member of a Multi-sample dataset (`--sample`); its own id also names it as a single-sample Dataset.
- **Collection:** independent Datasets grouped together, with no shared models.
- **Catalog:** `catalog.yaml` / `multi-catalog.yaml` plus the files it references.
- **Alias:** a Runbook-local short name for a Dataset; for local data it may hold `local:` (used where it exists)
  and `public:` (the public copy).
- **Run directory:** one cartloader run on this machine: the FICTURE2 output `fic/` and, usually, its Catalog
  `cartl/`. **FICTURE2 output:** that `fic/` folder; it is not part of a Catalog.
- **Route:** where a command reads molecules and Layers: the Catalog route (PMTiles) or the fic route.
- **Access mode:** what the input allows (`remote`, `local-run`, `local-catalog`, `local-fic`; table above).
- **Public copy:** the public Catalog of the same Dataset as local data, checked (id, Models, bbox, checksum); the
  only way a local Dataset opens in CartoScope.
- **Model:** a fitted annotation in a Catalog. Its family says how to read its labels: pixel-level LDA `t{w}-f{n}`
  (programs), Cell model (cell types), external (either; check the source). `cartoagent info` prints the family.
- **Factor:** one label K of a Model; K means nothing outside its Model, and means the same in every Sample
  only for a jointly fitted Model.
- **Layer:** how a Model labels molecules: the decode Layer `<model>` (top Factors with probabilities) or the
  `<cell>-cell` Layer (each molecule takes its cell's cluster). Unlabelled molecules are missing, not a Factor.
- **Cell model:** a Model whose Factors are clusters of segmented cells.
- **ROI:** a region of interest on one Sample, as CartoScope GeoJSON in µm.
- **Extract:** the molecules, hexagons, cells or raster crops of an ROI pulled from a Catalog or, on the fic route,
  from the FICTURE2 output (cached locally, per route).
- **Names table:** the Runbook's own names for one Model's Factors, each with its label status (draft, approved,
  rejected). Approved names replace the Catalog's in every command; draft names only with `--draft-names`.
- **Labels store:** the record of every naming pass over one Model, beside its Names table; a refitted Model is
  refused.
- **Parameter file:** tuned gate values with their class and source, kept in the Runbook and read with
  `--params`; a command that needs a tuned value and gets none exits 4 and names it.
- **Display item:** an image the user designates (a figure or a panel of one) that a person with cartoagent
  installed must be able to rebuild without an agent; its tracked folder `items/<name>/` holds the image as
  made, its record, a note, `rebuild.sh` and its inputs (`display-items` skill). Other images are not display
  items.
- **Runbook, Private/Public Runbook, Promotion, Transcript, Summary:** see the `runbooks` skill.

Use these words exactly. If the user says "collection" for something with shared models, confirm whether it is a
Multi-sample dataset.

**Factor and cluster names from a Catalog are AI-generated.** Present them as DRAFT (unreviewed), for example
"K (DRAFT: <name>)", until the user approves a name; check the genes before relying on one.

## Calling the CLI

- Prefer `cartoagent --json <command> …` when you need to parse the result. One JSON object goes to stdout:
  `ok`, `exit_code`, `result`, `warnings`, or `error`, `message`, `choices`.
- What each exit code means:

  | Code | Meaning | What you do |
  |---|---|---|
  | 2 | usage error | fix the call |
  | 3 | ambiguous | ask the user, showing `choices` |
  | 4 | user-fixable | read the message; fix, or ask the user. This includes an incomplete genes_all.pmtiles or decode labels lost on export: on a `local-run` or `local-fic` Dataset rerun with `--source fic` (the FICTURE2 output has neither problem); otherwise `CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1` reads them anyway, only if the user accepts partial counts or labels, and the report must say so. Also a route that cannot be met (`--source fic` on a remote Dataset, a Layer only the run holds on `--source pmtiles`): the message says why |
  | 5 | a tool failed | read the tool's stderr tail in the message |

- `--dry-run` prints the tool commands without running them, which is useful to show the user a plan.
- Outputs go under the Runbook: `-o <runbook>/results/<prefix>`. Every output gets a
  `.provenance.json`.

## Routing

| Request | Skill |
|---|---|
| start, record, check or promote an analysis; export a transcript | `runbooks` |
| find Datasets (also from CartoScope dataset or gallery links); open a local Run directory; describe one; pick a Sample, Model (`models qc`) or Layer; organism, tissue, Sample sheet and `local:`/`public:` Aliases in runbook.yaml | `find-datasets` |
| ROIs: make from coordinates, detect structures or fields, copy, buffer, rings, choose, review, export; the ROIs of a saved Bookmark; one ROI per Tissue section (route), domain ROI sets (`domains compose`), staging ROIs for CartoScope (`cartoscope stage`) | `define-regions` |
| CartoScope itself in the user's browser: open a Dataset or Bookmark, download or upload ROIs, rename or delete ROIs, burst draw, factor names (aliases), save an Unlisted Bookmark; which browser numbers have a headless command (needs `capabilities.browser`; when it is false, only the headless commands) | `cartoscope-browser` |
| cells or regions checked by eye in CartoScope: review set, review Bookmark, verdicts merged back (needs `capabilities.browser`; otherwise maps of each ROI from `roi show` / `draw`) | `review-in-cartoscope` |
| Tissue sections on a slide or chip: detect, review, pin, map to reference ids; one ROI per section | `section-identification` |
| tissue domains of a Sample: Domain partition (no new fit) or the tissue-domain pipeline (Tissue regions, Large and Small program domains, home check); sub-floor sweep; naming regions and program domains from their composition | `tissue-domains` |
| maps of Factors, genes, cells, hexagons, rasters, molecules; locators; is DAPI / H&E on the transcripts (`raster register`) | `spatial-maps` |
| "what is factor K", "which factor is X", name a Factor | `characterize-programs` |
| "name all factors", "name the clusters", "vet the names", "are these names right" (a whole Layer), "re-annotate the AI names"; naming rounds, the stop rule, a Label release | `annotate-factors` |
| name the tissue regions / label the regions / name the domains; the annotation loop over regions and factors (round 0, evidence packets, the anatomy gate, the review page with regions, the stop rule); release the labels | `annotate-regions` |
| Layers in the same ROIs: segmentation vs pixel decode vs external labels; marker shares and the marker ceiling; marker dot plots across methods | `compare-annotations` |
| ROI vs ROI, Sample vs Sample, condition vs condition; DE | `compare-conditions` |
| how labels or genes change along a line through the tissue, across a layered band, or with the distance to a structure; zones along an axis | `gradient-profiles` |
| Visium HD / SpaceRanger Datasets: 2 µm bin records, square-bin and SpaceRanger cell layers, H&E, jittered molecule maps, pixel-mode vs single-molecule decodes, coverage below 1 | `visium-hd` |
| match Factors across Models, Datasets or platforms; which published K to use | `compare-models` |
| make a figure / panel / display item, print size, number or assemble figures, figure legends; make an image rebuildable without an agent (designate, verify, rename, remove a display item) | `display-items` |
| local HTML Summary of the findings of a round | `session-report` |

Most requests chain several skills: `find-datasets`, then `define-regions`, then the analysis skill, then
`session-report`. A request no skill covers: use the command map below and ask the user when a step is a
scientific decision.

## Command map

Exact options: `cartoagent <command> [<sub>] --help`. Never invent an option.

| Question | Command |
|---|---|
| which Datasets have X? which Samples does a Multi-sample dataset have? | `datasets search`, `datasets collections`, `datasets show` |
| what Models, Layers, Factors, genes and rasters does this Dataset have? | `info` (`--factors LAYER`, `--genes`) |
| where is the region? | `roi make` (coordinates, copy, buffer, ring), `roi detect` (structures, fixed-size fields), `roi show` (review); `roi from-cells`, `roi from-hex`, `roi pack`, `roi concordance`; `roi review` (cells by eye), `roi export` (collaborator package); `roi from-bookmark` (a saved Bookmark's ROIs, opt-in) |
| how many Tissue sections does this Sample hold? one ROI per section | `sections detect` (then `sections pin`, `sections catalog`) |
| give me the molecules, hexagons, cells or image crops of a region | `extract`, `raster show`, `raster crop` |
| which Factors make up this region, and how much is labelled? | `composition` (report coverage) |
| which label does each Layer give to known marker genes? how far could one label per cell go? | `composition --gene-sets`, `marker-ceiling`; `plot marker-shares`, `plot ceiling` |
| how do two Layers relate here? | `crosstab`, `sankey`; `groups` to align labels across Layers first |
| marker genes of a Factor (published, or within an ROI) | `markers` |
| gene x Factor counts of a region (for punkst or elsewhere) | `pseudobulk` |
| what differs within each Factor between two ROIs or Samples? which genes differ between two regions, without labels? | `de region`, `de samples` (`--method pois\|nb`: whole Samples on hexagon units with the model's mixture); `de genes` (label-free, two regions of one Sample) |
| which genes differ within one cell type between two groups of Samples (segmented cells)? | `sc mex`, then `de cells` |
| does a Factor's share differ between groups of Samples? does it follow the donor? | `da samples` (Sample sheet groups), `plot da`; `samples profile` for evidence about each Sample |
| which Factors carry a Factor's signal or a gene? how localized is a gene? surrogate markers for an off-panel gene? | `hosts`, `genes count / score / enrich`; `genesets ora` for gene sets in a ranked table (`genesets fetch msigdb` downloads MSigDB collections) |
| how do labels and genes change along a line through the tissue? with the distance to a structure? across a curved band? | `profile axis`, `plot profile`; `profile axis-options` / `axis-pick` to choose the line; `profile distance` (then `profile meta` across donors); `profile band` (`gradient-profiles` skill) |
| tissue domains from a model's hexagons (no new fit) | `domains partition`, then `domains subfloor`, `domains tree`, `domains compose` (`tissue-domains` skill) |
| a new topic-model fit from Catalog data (local, or a SLURM job file) | `fit prep`, `fit lda`, `fit transform`, `fit sbatch` (CLI only, not in Lambda) |
| the resumable tissue-domain pipeline on new seed fits of a small-K domain model | `tissue-domains init`, `dry-run`, `run`, `status`, `figures` (CLI only, not in Lambda; exit 3 stops for Tissue sections to review, a descended kit, a tree λ choice or a stale stage; `tissue-domains` skill); `plot presence` for the home check's enriched pairs |
| which published K to use for regions or programs | `models qc` (`--cells -r ROI` for the step rule on segmented cells; thresholds from a Parameter file, no defaults) |
| does a gene pile up on nuclei? is a gene ambient or chip-lawn RNA? | `qc nuclear`, `qc artefact` (gene lists and thresholds from the user or the Parameter file; 'unassessable' is not a pass) |
| name every Factor of a Layer from its evidence | `annotate evidence` (`--vet` adds the vetting checks: cross-model stability, empty slots, territory, concentration, neighbours, class shares; `--candidates auto` after `annotate candidates`), then `annotate apply --names-out` (DRAFT names). API mode only when the user asks for it: `annotate call OUT.evidence.json` (evidence made with `--no-extensions`) or `annotate run ... --api`; never ask for or print the key |
| check the names adversarially; read inherited names or verdicts into the Labels store | `annotate verify OUT` (agent mode; `--annotator api` only when the user asks), then `annotate verify OUT --merge`; `plot verdicts`; `annotate ingest` (`--audit` against a fresh verify pass) |
| which reference cell type does each label look like? | `annotate reference --reference REF.tsv` (a local Reference profile, or one built with `annotate reference build` from the CELLxGENE Census; thresholds from the user), or `annotate evidence --reference` |
| review the names on one local page; the naming rounds and when to stop; read factors as one; refit a few programs at a child K | `annotate view build / serve` (notes back with `names merge --labels`), `annotate status`, `annotate round`, `annotate stop` (the round budget is the user's choice), `annotate combine` (only on the user's word), `annotate subfactorize` (local punkst fits; marks dependent labels stale); `names release` (a local, versioned Label release, when the stop rule says stop and the user asks) |
| name regions and domains against the user's Marker reference | `annotate markers-ref`, `annotate packets` (then the agent's proposals, `annotate packets merge`), `annotate gate run` (the anatomy gate never confirms a name); `annotate view build --regions` shows the regions on the review page, `annotate view handoff` queues one region's outline for CartoScope (local files only) (`annotate-regions` skill) |
| which Factor of Model A is which Factor of Model B? | `compare-models` |
| the cells of a region or Sample as single-cell data (MEX), or per-cell factor counts | `sc mex` |
| the rigid transform between two Samples of one tissue; move ROIs between them | `align search`, `align apply`; `draw <kind> --rigid` draws the moving Sample in the fixed frame |
| the Runbook's names for a Model's Factors: show, approve or reject one row (on the user's word), check, export | `names show / approve / reject / check / export / merge / release` |
| tuned gate values for a Dataset: print them, or start a Parameter file from another | `params show`, `params init` |
| show it on the tissue | `draw factors / genes / cells / hex / raster / molecules`; `colors` for colour tables; `raster register` before overlaying on DAPI / H&E |
| open this Dataset in CartoScope (remote, or a local Dataset with a verified public copy); stage ROIs or a session for the user's browser | `cartoscope url`, `cartoscope stage`, `cartoscope script review-session`, `cartoscope script alias-upload` (approved names into a restored Bookmark's factor layers; draft names only with `--allow-draft`); saving a Bookmark: `cartoscope script save-bookmark`, only after the user approves that Bookmark; always Unlisted (`cartoscope-browser` skill) |
| a figure from the tables | `plot composition / crosstab / markers / de / similarity / panel / dotplot / marker-shares / ceiling / da / profile / verdicts`; `--names LAYER:TSV` relabels from a Names table (`--draft-names` adds draft rows; the caption must then say "draft names") |
| a print figure: size, fonts, panel letters, numbering, assembly, legends | `plot panel --print-width-mm`, `figures status / check / build / record / assemble / legends / label` (`display-items` skill) |
| keep an image as a display item that anyone can rebuild without an agent; check that it still rebuilds the same | `figures add` (then `figures verify`, `--from-source`, `--recompute`), `figures items / refresh / rename / remove`; a custom step is a saved script calling `cartoagent.record.write`, never `python -c` (`display-items` skill) |
| the Summary of a round | `report init`, `report check`, `report build` |

Every analysis command reads the Catalog where it lives, or on the fic route the Run directory's FICTURE2 output;
ROI Extracts are cached per route, so later commands on the same ROI are fast. On a Multi-sample dataset pass `--sample` to per-Sample commands (exit 3 lists the choices);
`de samples` names its Samples with `--samples A,B` instead and refuses `--sample`.

## Bash discipline

- Never start a command with `cd`; use repository-relative or absolute paths.
- Do not build file paths from variables or `$(...)`.
- Edit files with Edit/Write, not `sed` or `awk` scripts.
- Repeat these rules in subagent prompts.
