---
name: cartoagent
description: >
  Core skill for cartoagent, the CLI for questions about spatial-omics Datasets of CartoStore or a local
  cartloader Run directory. Load it first for any cartoagent request: ground rules, environment check,
  vocabulary, exit codes, which skill fits. Use for "cartoagent",
  "CartoStore", "CartoScope dataset", "catalog.yaml", "run directory", "analyse this dataset".
---

# cartoagent (core)

**Scope in full.** Core skill for cartoagent: answering scientific questions about spatial-omics Datasets deployed
in the CartoScope ecosystem (CartoStore s3://cartostore/ or another public bucket), or about a local cartloader Run
directory and its FICTURE2 output, with the `cartoagent` CLI and punkst / pmpoint / spatula / go-pmtiles. Load it
first for any cartoagent request: it sets the ground rules (read-only data: public Catalogs or the user's Run
directory; private-by-default Runbooks; punkst-first statistics), the environment check, a check of what the input
allows (`info --json`: whether FICTURE2 output can be read and whether CartoScope can show it), the vocabulary, the
exit-code contract, and points to the request-type skills. Trigger phrases: "cartoagent", "CartoStore", "CartoScope
dataset", "catalog.yaml", "run directory", "fic/", "analyse this dataset", "which datasets have", "look at this
region".

## Ground rules

1. **Local outputs only.** Nothing is uploaded or published: no S3 writes, no hosted pages, shared documents,
   gists or pastes of any service (your own vendor's included), unless the user explicitly asks for that specific
   item. Findings go into the Runbook's Report, a self-contained
   local HTML page (`cartoagent report export`, which always writes it; give its path). In CartoScope (the user's own browser only), reads are free; ROI upload,
   rename or delete, burst draw and alias upload are confirmed once per batch; each Bookmark save needs the user's
   approval for that Bookmark and is always Unlisted.
2. **Private by default; the user states the tier.** Work happens in a Private Runbook in the Workspace: personal
   (`personal/<name>`) or group (`groups/<repo>/runbooks/<name>`), as the user says. Never create a Public Runbook
   or promote one unless the user says the analysis is public; commit only when asked; never run `git clone`,
   `fetch`, `pull` or `push` (give the user the commands, with `https://github.com/...` URLs); ask when unsure.
   **`<runbook>`** in every skill is the Runbook's folder as `cartoagent runbook new` or `runbook list` prints it;
   write it out literally in commands. **`<checkout>`** is the folder cartoagent was installed from
   (`cartoagent doctor` prints it on its `checkout:` line). A path a skill gives as `skills/...`, `docs/...` or
   `scripts/...` is inside it: in a Workspace, write `<checkout>/...` out in full.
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
6. **Look at every figure you make** before reporting it: open the image and look at it. If you cannot view
   images, say so, report only what the tables show, and ask the user to open the file (give its path). Never
   describe a figure you did not see. Check numbers against the source tables.
7. **Use the command that makes the figure.** A figure or table that a cartoagent command makes is made with that
   command; a script of your own is only for work no command does. Before you write any plotting code, look at the
   table *Which command makes which figure or table* below (`cartoagent agents figures` prints it). Never
   draw a dot plot, crosstab, Sankey, composition chart or map with your own plotting code; when the command cannot do
   what is asked, say so to the user. To change how a figure looks or reads, try a Figure spec (`--spec`, `--set`,
   `--text`; `cartoagent spec keys "<command>"`, `--list-texts`) before asking for a new option (`display-items` skill).
   A step no command does is a saved script that calls `cartoagent.record.write`, never `python -c`: only a
   recorded step can stand behind a display item (`display-items` skill). Call a display item reproduced only
   after `figures verify` says verified.
8. **Explore in the shell; what counts lives in a notebook. Hand over only notebooks that were run.** A result
   that something else reads is made by a step of a notebook, and an image the user keeps becomes a display item
   with `figures add`, which writes its notebook (section *Where outputs go*, skill `runbooks`). Write the
   cell, then run it: never write cells for commands you already typed in the shell and leave them unrun.
   Before you hand over, run `cartoagent notebook run --out-of-date --all --runbook <name>`, without asking: it
   runs every notebook that is out of date or whose `.ipynb` file does not hold the outputs of a run. Then
   `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check <name>` must pass. This
   holds for every notebook of the Runbook: one that nothing reads may stay out of date after an edit, but it is
   never handed over unrun: run it or delete it. When a notebook session cannot start, stop and tell the user:
   never write the Report or the notebooks another way.
9. **A Runbook starts with the prompt.** Before `cartoagent runbook new`, read skill `runbooks`, sections
   *Start* and *What a finished Runbook has*: save the user's prompt word for word in `prompts/` (`runbook new
   --prompt-file FILE` does it) and summarize it under `prompt:` in `runbook.yaml`. The Front page (`index.html`), which the user opens first, is written
   from it, from `summary:` in `runbook.yaml` and from `summary/claims.yaml`; give its path when you report.

## Routing

| Request | Skill |
|---|---|
| start, record, check or promote an analysis; export a transcript; the notebooks of a Runbook: run, re-run what an edit touched, status, repair after hand edits; change one figure or number and bring the Report up to date; the pages for a web browser (`index.html`, `prompt.html`) | `runbooks` |
| find Datasets (also from CartoScope dataset or gallery links); open a local Run directory; describe one; pick a Sample, Model (`models qc`) or Layer; organism, tissue, Sample sheet and `local:`/`public:` Aliases in runbook.yaml | `find-datasets` |
| ROIs: make from coordinates, detect structures or fields, copy, buffer, rings, choose, review, export; the ROIs of a saved Bookmark; one ROI per Tissue section (route), domain ROI sets (`domains compose`), staging ROIs for CartoScope (`cartoscope stage`) | `define-regions` |
| a Bookmark file: write one from a settings file (no browser), check one against the analysis ("is this bookmark reproducible"), read a downloaded one back into ROI files, open or download one in CartoScope with no account | `cartoscope-bookmark` |
| CartoScope itself in the user's browser: open a Dataset or Bookmark, download or upload ROIs, rename or delete ROIs, factor names (aliases); the rules for the user's browser; which browser numbers have a headless command (needs `capabilities.browser`; when it is false, only the headless commands) | `cartoscope-roi-geojson` |
| many ROIs drawn by hand in CartoScope (burst draw), and checking their positions | `cartoscope-burst-draw` |
| make a Help video of CartoScope from a Step file | `cartoscope-video` |
| write up a likely CartoScope bug as a local note | `cartoscope-bug-report` |
| cells or regions checked by eye in CartoScope: review set, review Bookmark file, verdicts merged back (needs `capabilities.browser`; otherwise maps of each ROI from `roi show` / `draw`) | `define-regions` (`reference/cartoagent/per-cell-review.md`) |
| Tissue sections on a slide or chip: detect, review, pin, map to reference ids; one ROI per section | `section-identification` |
| tissue domains of a Sample: Domain partition (no new fit) or the tissue-domain pipeline (Tissue regions, Large and Small program domains, home check); sub-floor sweep; naming regions and program domains from their composition | `tissue-domains` |
| maps of Factors, genes, cells, hexagons, rasters, molecules; locators; is DAPI / H&E on the transcripts (`raster register`) | `spatial-maps` |
| "what is factor K", "which factor is X", name a Factor | `characterize-programs` |
| "name all factors", "name the clusters", "vet the names", "are these names right" (a whole Layer), "re-annotate the AI names"; naming rounds, the stop rule, a Label release | `annotate-factors` |
| name the tissue regions / label the regions / name the domains; the annotation loop over regions and factors (round 0, evidence packets, the anatomy gate, the review page with regions, the stop rule); release the labels | `spatial-annotation` (the skill `annotate-regions` until 2026-12-02) |
| Layers of one Sample in the same ROIs (also when the user calls them "models" or "projections"): segmentation vs pixel decode vs external labels; crosstabs, Sankey flows, composition; marker shares and the marker ceiling | `compare-annotations` |
| dot plot of marker genes by label, for one layer or several: the whole Sample from the tables the Catalog publishes (`plot dotplot --published`), or counts in regions | `marker-dotplot` |
| ROI vs ROI, Sample vs Sample, condition vs condition; DE | `compare-conditions` |
| how labels or genes change along a line through the tissue, across a layered band, across an edge (inside and outside), or with the distance to a structure; zones along an axis | `gradient-profiles` |
| Visium HD / SpaceRanger Datasets: 2 µm bin records, square-bin and SpaceRanger cell layers, H&E, jittered molecule maps, pixel-mode vs single-molecule decodes, coverage below 1 | `visium-hd` |
| match Factors across Models, Datasets or platforms; which published K to use | `compare-models` |
| make a figure / panel / display item, print size, number or assemble figures, figure legends; make an image rebuildable without an agent (designate, verify, rename, remove a display item) | `display-items` |
| the Report: a local HTML page of the findings of a round; updating it after results changed; what its export warns about | `session-report` |

## Which command makes which figure or table

How do I draw a dot plot, a crosstab, a Sankey, a bar chart, a heatmap, a volcano, a map? Find the request in
the left column, run the commands in the middle one, and read the recipe in the skill on the right.

<!-- figure-commands:begin (written by `cartoagent agents figures --markdown`; do not edit by hand) -->
| Asked for | Commands, in order | Recipe in skill |
|---|---|---|
| dot plot of marker genes by label, for one or several models (layers) in a region | `pseudobulk --hard --pool`, then `markers --pseudobulk`, then `plot dotplot` | `marker-dotplot` |
| top marker genes of one layer, picked by rank (dot plot or heatmap); to choose the genes yourself or to show several models, use the row above | `markers`, then `plot markers` | `characterize-programs` |
| crosstab: a table of how the labels of two layers overlap, per region or for several regions together, with two agreement numbers (NMI, ARI) | `crosstab` | `compare-annotations` |
| crosstab figure: heatmap, or dot plot with share bars | `crosstab`, then `plot crosstab --style dot` | `compare-annotations` |
| flows between the labels of two or three layers (Sankey): one figure per region, or one for several regions together | `sankey` | `compare-annotations` |
| composition: the share of each label in a region, with the coverage | `composition` | `compare-annotations` |
| stacked bars of composition, per region and layer; or of a crosstab, one bar per label of the first layer | `composition`, then `plot composition` | `compare-annotations` |
| marker shares: which labels receive the molecules of known marker genes | `composition --gene-sets`, then `plot marker-shares` | `compare-annotations` |
| marker ceiling: the largest marker share any labelling could reach | `marker-ceiling`, then `plot ceiling` | `compare-annotations` |
| do two labels sit next to each other (co-localize, neighbourhood): a table of label pairs within a radius, per region, against a spatial null | `coloc` | `characterize-programs` |
| which labels sit next to one label, region by region: a grid of partners by regions with the calls and how many regions repeat them | `coloc --soft`, then `coloc --hard`, then `coloc calls`, then `plot coloc` | `characterize-programs` |
| which labels sit next to which, all labels at once (the co-localization matrix): one plain label x label dot plot for a disk (sphere) or a ring (shell), dot size = share of a label's neighbours, colour = log2 fold over chance; or a heatmap of the fold alone (`--style heatmap`) | `coloc --contacts-table`, then `plot neighbours` | `characterize-programs` |
| similarity heatmap between the factors of two models | `compare-models`, then `plot similarity` | `compare-models` |
| differential expression between two regions or two Samples: volcano or dot plot | `de region` or `de samples`, then `plot de` | `compare-conditions` |
| abundance of each factor across Samples: test and strip plot | `da samples`, then `plot da` | `compare-conditions` |
| how much of the gene changes between two regions, or two groups of Samples, the label composition explains: a table, and a figure of the observed against the predicted change, one dot per gene | `pseudobulk --samples`, then `explained`, then `plot table scatter` | `compare-conditions` |
| profile lines: how labels or genes change along an axis in the tissue | `profile axis`, then `plot profile` | `gradient-profiles` |
| how labels change with the distance from an edge (nuclei, a tumour border, a drawn region), inside and outside: shares per distance, and log2 ratios between named zones | `profile edge`, then `plot profile` | `gradient-profiles` |
| map of factors or clusters, pixel by pixel | `draw factors` | `spatial-maps` |
| map of chosen genes, one colour each | `draw genes` | `spatial-maps` |
| stain image of a region (DAPI, H&E) | `draw raster` | `spatial-maps` |
| map of cell outlines coloured by cluster | `draw cells` | `spatial-maps` |
| map of single molecules as points | `draw molecules` | `spatial-maps` |
| hexagon map of a whole Sample, or one factor as a heat map | `draw hex` | `spatial-maps` |
| several layers in one picture: DAPI or H&E under factors, hexagons, genes or cells; the view of a Bookmark | `draw overlay` | `spatial-maps` |
| several images side by side at one scale, with titles, a scale bar and legends | `plot panel` | `display-items` |
| one page from finished panels: rows, stacked panels, letters, US letter or another page size, margins, a figure tag, PNG / TIFF / PDF | `figures compose` | `display-items` |
| a chart of any result table that no other row draws: bars, lines, forest, heatmap, volcano, box, violin, ridge, UpSet, scatter, or a dot per replicate with the median | `plot table` | `display-items` |
| review map of regions (ROIs) on the tissue | `roi show` | `define-regions` |

A figure or table on this list is made with its command. A saved script is only for work that no command does. The `--help` of each command ends with an example; put your own names in place of DS and OUT. `cartoagent agents figures` prints this list with one example for each row.
<!-- figure-commands:end -->

`plot verdicts` draws the checks of a naming round (skill `annotate-factors`). On every `plot` command, `--names
LAYER:TSV` relabels from a Names table; `--draft-names` adds draft rows, and the caption must then say "draft
names".

Most requests chain several skills (table *Routing*): `find-datasets`, then `define-regions`, then the analysis skill, then
`session-report`. A request no skill covers: use the command map below and ask the user when a step is a
scientific decision.

**A skill is a file.** Skill `<name>` is `<checkout>/skills/<name>/SKILL.md`, with its longer material in
`reference/` beside it. When a skill is named here and your tool did not load it, read that file yourself.
`cartoagent agents skills` prints every skill with one line and its path.

## Before the first command

```bash
cartoagent doctor            # checkout, Workspace (personal/, group repositories), cache, tools, CartoStore
cartoagent runbook list      # existing Runbooks: tier and folder
```

- **A public Runbook in that list shows the layout only.** Never copy its files or take its regions, gene sets,
  scripts, names, notebooks, claims or numbers. When it already answers what the user asks, say so and ask how
  to go on (skill `runbooks`).

- **`doctor` prints `notebooks can run here:`.** `yes`: go on (it may add that this shell may not open local
  connections and that notebooks run without one; the results are the same). `no`: no notebook can run in this
  shell, so no Runbook can be finished here. Tell the user what the line says before any analysis.

- **A tool is missing:** point the user to `<checkout>/scripts/setup.sh` or
  `<checkout>/scripts/build-tools.sh <tool>`. cartoagent never downloads a tool. The order in which a tool is
  looked for (`CARTOAGENT_<TOOL>`, the checkout, `PATH`) is in `docs/guides/building-tools.md`. **`doctor` says
  "this punkst is too old":** the commands that need the sub-command it names will fail; same fix.
- **`cartoagent: command not found`:** `<checkout>/scripts/setup.sh` links the command into `~/.local/bin`; that
  directory must be on the user's PATH. **`doctor` says the Workspace is out of date:** ask the user to run
  `cartoagent workspace init` in it and start a new session of their agent.
- **No Workspace** (`doctor` says so; `runbook new` exits 4): you were started in the checkout or a plain folder.
  Ask the user to run `cartoagent workspace init <folder>` and start a new session of their agent there; only a
  Public Runbook can be made without one.
- **A group repository is named but not in the Workspace:** give the user the command to run themselves:
  `git clone https://github.com/<org>/<repository>.git <workspace>/groups/<repository>` (cartoagent never clones).
- **`doctor` shows a checkout the user did not expect** (for example a test copy): tell them; moving to another
  checkout is `<checkout>/scripts/setup.sh` there plus `cartoagent workspace init` in the Workspace, and the old one is removed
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
  output has the files (faster; every decode of the run), else the Catalog's PMTiles.
  `--source pmtiles` reproduces the numbers of the public Catalog; say which route a result used (its provenance
  records it). Never mix routes in one comparison: fic coordinates are raw, PMTiles ones quantized.
- **Browser.** `capabilities.browser` false: no CartoScope for this Dataset; use the headless commands
  (skill `cartoscope-roi-geojson`, `reference/cartoagent.md`, Headless first). `public_copy`: the page shows the public copy, so Layers in
  `capabilities.local_only_layers` cannot be shown there.
- **Exit 4 when opening a Run directory** names what is missing: a FICTURE2 output nested one level deeper (pass
  the folder the message names), or a Run directory without a `cartl/` Catalog and no public copy (give an Alias
  `public:`, skill `find-datasets`). Details: `skills/find-datasets/reference/cartoagent/local-runs.md`.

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
  | 4 | user-fixable | read the message; fix, or ask the user. This includes an incomplete genes_all.pmtiles: on a `local-run` or `local-fic` Dataset rerun with `--source fic`; otherwise `CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1` reads it anyway, only if the user accepts partial counts, and the report must say so. "Have no decode label": punkst v0.1.5 or newer is needed (`cartoagent doctor`). Also a route that cannot be met (`--source fic` on a remote Dataset, a Layer only the run holds on `--source pmtiles`): the message says why |
  | 5 | a tool failed | read the tool's stderr tail in the message. When it is a failed read of a public bucket, run the command once more before changing anything. `NoNetwork` ("no command can read the data from here"), `doctor` saying "CartoStore: NOT reachable", or "operation not permitted" when you start cartoagent: your tool runs commands in a sandbox. Stop and tell the user which setting of the tool allows it; do not work around it, and never copy a cache or results from another folder. `NoLocalConnection` ("nothing was run: this shell may not open a local connection"): no notebook session can start in this shell. Stop. Tell the user to allow local network access for commands in their tool, or to run the command the message gives in their own terminal. Never write the Report or the notebooks another way |

- `--dry-run` prints the tool commands without running them, which is useful to show the user a plan.
- Outputs go under the Runbook (next section). Every output gets a `.provenance.json`, its Record.
- A step inside a notebook that exits 3 stops the notebook and shows the choices in the cell: ask the user, then
  edit the cell and run it again.

## Where outputs go

This is the one path rule; the request-type skills refer to it as `<out>`.

- **While exploring**, write to the `cache/` of the common group the work belongs to:
  `-o <runbook>/common/<NN>-<what>/cache/<prefix>`. Make the group first when it is not there:
  `cartoagent notebook new --common <what> --runbook <name>` (it prints the folder). `cache/` is never tracked and
  `notebook run --all` empties it, so nothing that must last, or that takes long to make again (a model fit, a
  pipeline run), stays only there: such output goes to the group's `results/`.
- **When something else must read a result** (another notebook, a display item, the Report), move its making
  into a notebook of that group: add a cell with the same command and `out="results/..."`, list the file under
  `makes` in the first code cell, and run the notebook (`cartoagent notebook run <notebook> --runbook <name>`).
  The Record beside the explored file holds the exact command line (`argv`). Inside a notebook, paths are
  relative to the unit folder: `results/<prefix>`, `cache/<prefix>`, `../../common/<NN>-<what>/results/<file>`.
- **When the user keeps an image**, `cartoagent figures add <image> --runbook <name>` makes it a display item
  with its own notebook under `items/` (skill `display-items`).
- **Judgement files never stay in `cache/`.** What the agent or the user decided (the files `annotate apply`
  and `annotate verify --merge` write, a review sheet with the user's verdicts) is not made again by a run, and
  `notebook run --all` empties `cache/`. Write such files to the `results/` of the common group beside the
  evidence they refer to, and list them in `runbook.yaml` under `judgements:` (a list of path patterns relative
  to the Runbook), so that the status does not report them as results no notebook makes. Names tables and the
  annotations JSON go to `names/`.
- **Hand-made inputs** (marker lists, group tables, Parameter files, ROIs drawn in CartoScope) stay at the top of
  the Runbook or in `names/`, as before.
- **In a Runbook of the earlier layout** (it has `run.sh` and a top-level `results/`, no `common/`), keep
  writing to `<runbook>/results/<prefix>` and keep `run.sh` in step.

Notebook commands (skill `runbooks`, with `reference/notebooks.md`): `notebook new` (a unit with a starter
notebook), `notebook show` (read a notebook cell by cell), `notebook run` (a fresh-session run, or chosen cells
with `--cells`), `notebook status` (what is up to date, never run, edited, out of date or not declared; runs
nothing; its last line says when the Runbook is not ready to hand over, and `--strict` then exits 4),
`notebook graph` (which notebook reads what, and the order of a run), `notebook backup` (a copy before a repair),
`notebook made-by` (which notebook and cell made a file or a part of the Report; runs nothing), `notebook open`
(starts JupyterLab at the Runbook folder for the user; give them the line, and start it only when they ask).
`runbook index` writes the pages a person opens in a web browser (`index.html`, `prompt.html`) and the first cell
of the Report notebook: they are for people, are local files that are never published, and you never read or
edit them.

## Command map

Exact options: `cartoagent <command> [<sub>] --help`; the `--help` of each figure or table command ends with an
example (put your own names in place of DS and OUT). Never invent an option.

| Question | Command |
|---|---|
| which Datasets have X? which Samples does a Multi-sample dataset have? | `datasets search`, `datasets collections`, `datasets show` |
| what Models, Layers, Factors, genes and rasters does this Dataset have? | `info` (`--factors LAYER`, `--genes`) |
| where is the region? | `roi make` (coordinates, copy, buffer, ring), `roi detect` (structures, fixed-size fields), `roi show` (review); `roi from-cells`, `roi from-hex`, `roi pack`, `roi concordance`; `roi review` (cells by eye), `roi export` (collaborator package); `roi from-bookmark` (a saved Bookmark's ROIs, opt-in) |
| how many Tissue sections does this Sample hold? one ROI per section | `sections detect` (then `sections pin`, `sections catalog`) |
| give me the molecules, hexagons, cells or image crops of a region | `extract`, `raster show`, `raster crop` |
| which Factors make up this region, and how much is labelled? only the molecules of some labels, or several Samples at once? | `composition` (report coverage); `--mask`, `--by`, `--pool`, `--samples` (`compare-annotations` skill) |
| which label does each Layer give to known marker genes? how far could one label per cell go? | `composition --gene-sets`, `marker-ceiling`; `plot marker-shares`, `plot ceiling` |
| how do two Layers relate here? | `crosstab`, `sankey`; `groups` to align labels across Layers first |
| marker genes of a Factor (published, or within an ROI) | `markers` |
| gene x Factor counts of a region (the input of the marker dot plot; also for punkst or elsewhere) | `pseudobulk` (`--hard --pool` for the dot plot) |
| what differs within each Factor between two ROIs or Samples? which genes differ between two regions, without labels? | `de region`, `de samples` (`--method pois\|nb`: whole Samples on hexagon units with the model's mixture); `de genes` (label-free, two regions of one Sample) |
| which genes differ within one cell type between two groups of Samples (segmented cells)? | `sc mex`, then `de cells` |
| does a Factor's share differ between groups of Samples? does it follow the donor? | `da samples` (Sample sheet groups), `plot da`; `samples profile` for evidence about each Sample |
| do two labels sit next to each other (co-localize)? what is in the neighbourhood of a label, region by region? | `coloc` (co-localization: labels in different pixels within a distance; run it `--soft` and `--hard`, keep `-k all`; `--self` adds how much a label sits next to itself), `coloc calls`, `plot coloc` (`characterize-programs` skill, section 2a; formerly `coexp`, which still works) |
| which labels sit next to which, all labels at once (the co-localization matrix, a label x label picture of the neighbourhoods)? | `coloc --contacts-table`, then `plot neighbours` (`characterize-programs` skill, section 2a) |
| which Factors carry a Factor's signal or a gene? how localized is a gene? surrogate markers for an off-panel gene? | `hosts`, `genes count / score / enrich`; `genesets ora` for gene sets in a ranked table (`genesets fetch msigdb` downloads MSigDB collections) |
| how do labels and genes change along a line through the tissue? with the distance to a structure? across a curved band? | `profile axis`, `plot profile`; `profile axis-options` / `axis-pick` to choose the line; `profile distance` (then `profile meta` across donors); `profile band` (`gradient-profiles` skill) |
| how do the labels change across an edge, inside and outside: around nuclei, at a tumour border, in and out of a drawn region? | `profile edge`, then `plot profile` (`gradient-profiles` skill); `roi from-cells --one-file` for the platform's outlines |
| how much of the gene changes between two regions or groups of Samples does the label composition explain? | `pseudobulk` for the tables, then `explained` (`compare-conditions` skill) |
| tissue domains from a model's hexagons (no new fit) | `domains partition`, then `domains subfloor`, `domains tree`, `domains compose` (`tissue-domains` skill) |
| a new topic-model fit from Catalog data (local, or a SLURM job file) | `fit prep`, `fit lda`, `fit transform`, `fit sbatch` (CLI only, not in Lambda) |
| the resumable tissue-domain pipeline on new seed fits of a small-K domain model | `tissue-domains init`, `dry-run`, `run`, `status`, `figures` (CLI only, not in Lambda; exit 3 stops for Tissue sections to review, a descended kit, a tree λ choice or a stale stage; `tissue-domains` skill); `plot presence` for the home check's enriched pairs |
| which published K to use for regions or programs | `models qc` (`--cells -r ROI` for the step rule on segmented cells; thresholds from a Parameter file, no defaults) |
| does a gene pile up on nuclei? is a gene ambient or chip-lawn RNA? | `qc nuclear`, `qc artefact` (gene lists and thresholds from the user or the Parameter file; 'unassessable' is not a pass) |
| name every Factor of a Layer from its evidence | `annotate evidence` (`--vet` adds the vetting checks: cross-model stability, empty slots, territory, concentration, neighbours, class shares; `--candidates auto` after `annotate candidates`), then `annotate apply --names-out` (DRAFT names). API mode only when the user asks for it: `annotate call OUT.evidence.json` (evidence made with `--no-extensions`) or `annotate run ... --api`; never ask for or print the key |
| check the names adversarially; read inherited names or verdicts into the Labels store | `annotate verify OUT` (agent mode; `--annotator api` only when the user asks), then `annotate verify OUT --merge`; `plot verdicts`; `annotate ingest` (`--audit` against a fresh verify pass) |
| which reference cell type does each label look like? | `annotate reference --reference REF.tsv` (a local Reference profile, or one built with `annotate reference build` from the CELLxGENE Census; thresholds from the user), or `annotate evidence --reference` |
| review the names on one local page; the naming rounds and when to stop; read factors as one; refit a few programs at a child K | `annotate view build / serve` (notes back with `names merge --labels`), `annotate status`, `annotate round`, `annotate stop` (the round budget is the user's choice), `annotate combine` (only on the user's word), `annotate subfactorize` (local punkst fits; marks dependent labels stale); `names release` (a local, versioned Label release, when the stop rule says stop and the user asks) |
| name regions and domains against the user's Marker reference | `annotate markers-ref`, `annotate packets` (then the agent's proposals, `annotate packets merge`), `annotate gate run` (the anatomy gate never confirms a name); `annotate view build --regions` shows the regions on the review page, `annotate view handoff` queues one region's outline for CartoScope (local files only) (`spatial-annotation` skill) |
| which Factor of Model A is which Factor of Model B? | `compare-models` |
| the cells of a region or Sample as single-cell data (MEX), or per-cell factor counts | `sc mex` |
| the rigid transform between two Samples of one tissue; move ROIs between them | `align search`, `align apply`; `draw <kind> --rigid` draws the moving Sample in the fixed frame |
| the Runbook's names for a Model's Factors: show, approve or reject one row (on the user's word), check, export | `names show / approve / reject / check / export / merge / release` |
| tuned gate values for a Dataset: print them, or start a Parameter file from another | `params show`, `params init` |
| show it on the tissue | `draw factors / genes / cells / hex / raster / molecules`; `colors` for colour tables; `raster register` before overlaying on DAPI / H&E |
| open this Dataset in CartoScope (remote, or a local Dataset with a verified public copy); stage ROIs or a session for the user's browser | `cartoscope url`, `cartoscope stage`, `cartoscope script review-session`, `cartoscope script alias-upload` (approved names into a restored Bookmark's factor layers; draft names only with `--allow-draft`); a Bookmark file first: `bookmark write | check | read | script` (no account, no approval; `cartoscope-bookmark` skill); saving an online Bookmark: `cartoscope script save-bookmark`, only when the user asks for a link and approves that Bookmark; always Unlisted (`cartoscope-bookmark` skill; browser rules in `cartoscope-roi-geojson`) |
| a figure or a table of a kind people ask for by name (dot plot, crosstab, Sankey, bars, heatmap, volcano, map) | the table *Which command makes which figure or table*, above |
| a print figure: size, fonts, panel letters, numbering, assembly, legends | `plot panel --print-width-mm`, `figures status / check / build / record / assemble / legends / label` (`display-items` skill) |
| keep an image as a display item that anyone can rebuild without an agent; check that it still rebuilds the same | `figures add IMAGE` or `figures add --item NAME` (then `figures verify`, `--from-source`), `figures accept` (only on the user's word), `figures items / collect / refresh / rename / remove`; a custom step is a saved script calling `cartoagent.record.write`, never `python -c` (`display-items` skill) |
| the notebooks of a Runbook: what is up to date, run them, read one, the order of a run, a copy before a repair | `notebook status / run / show / graph / new / backup` (`runbooks` skill) |
| which notebook and cell made this figure, table or number? what must run again after a change to it? | `notebook made-by FILE-OR-ID` (a file path, or an id of the Report once `report export` has run), then `notebook run UNIT --cells N` to try and `notebook run --out-of-date --all` to make it count (`runbooks` skill, *When the user asks to change one figure or number*) |
| the pages of a Runbook for a web browser: the Front page, the Prompt page; are they behind? | `runbook index NAME` (`--check` writes nothing and exits 4 when a page is behind); the commands that change a Runbook bring them up to date by themselves (`runbooks` skill) |
| open a notebook in JupyterLab (for the user) | `notebook open [NOTEBOOK] --runbook NAME`, NOTEBOOK by its short name or its path in the Runbook folder (needs the extra `cartoagent[lab]`; runs until stopped, on this computer only) |
| look at a view live, with pan and zoom, beside its static image (JupyterLab only) | in a notebook cell: `viewer.describe`, `nb.draw`, `viewer.show_map`; `viewer.to_html` for one local page (`spatial-maps` skill) |
| the findings of a round as one local HTML page | in a Runbook with a Report notebook: `report export` (it always writes the Report, prints what changed and warns when something behind it is not in order; `--strict` exits 4 on such a warning); `notebook new --report` starts one, `report convert` changes a Runbook over from `report.yaml`. With no Runbook, or a Runbook of the earlier layout: `report init`, `report check`, `report build` (`session-report` skill) |

Every analysis command reads the Catalog where it lives, or on the fic route the Run directory's FICTURE2 output;
ROI Extracts are cached per route, so later commands on the same ROI are fast. On a Multi-sample dataset pass `--sample` to per-Sample commands (exit 3 lists the choices);
`de samples` names its Samples with `--samples A,B` instead and refuses `--sample`.

## Shell commands

- The user must be able to check a command before approving it. Never start a command with `cd`; use absolute
  paths, or paths relative to the folder you were started in.
- Do not build file paths from variables or `$(...)`.
- Edit files with your file-editing tool, or with a saved Python script run with `<checkout>/.venv/bin/python`;
  not with `sed`, `awk` or `perl` scripts. A notebook (`.ipynb`) is edited with your notebook tool, or with a
  saved Python script that uses `nbformat` (it is in the checkout's `.venv`).
- When you write names or verdicts, record them under your own name: pass `--annotator "<tool> agent"` to
  `annotate apply` (`--author` to `annotate candidates`, the `verifier` field of a review file).
- If you start helper agents, give them these rules.
