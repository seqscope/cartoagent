# cartoagent-lite is the base; cartoagent is built on it

Decided 2026-11-28, amended 2026-11-30 (below). Status: steps 1 to 4 and 7 are done, step 6 is under way, step 5 is dropped (2026-11-29:
claude.ai chat is no longer a target; Claude Code on the web is the hosted target).

Two packages serve two ways of working, and one is a subset of the other.

- **cartoagent-lite** is a set of skills with no installed command: a Claude plugin (Claude Code, including
  Claude Code on the web, and Cowork) and, since 2026-12-02, also for OpenAI Codex (its `AGENTS.md`, the skill
  links in `.agents/skills/`, and a Codex plugin manifest and marketplace; lite's README, *Use with Codex*). It
  works on Datasets deployed in CartoStore and on other
  public resources reached over https. It replaces the earlier code base it grew from, which gets no more changes.
- **cartoagent** is a package that is installed, for Claude Code, Codex or Gemini on a laptop or an HPC
  server. It holds cartoagent-lite as a git submodule and adds what needs a server or a kept analysis: model
  fits and pipelines, Runbooks, notebooks, Records, Display items and Reports.

## What is decided

- **Lite is the base.** A piece both packages need is kept once, in cartoagent-lite; cartoagent imports it.
  cartoagent's own adapted copies (sections, tissue domains, ROI tools) are replaced one at a time.
  cartoagent imports lite through `cartoagent/lite.py` from `<checkout>/lite`, with no second install.
- **"Lite" means no install and no command line, not small.** Nothing is taken out of lite. The heavy work
  it holds (seed fits, the fit harness, SLURM templates, the tissue-domain pipeline) stays there, and each
  skill says in one line where it can run: anywhere, or only with a server and local data. Skills of the
  second kind cannot run in a hosted session.
- **Authorship and licence.** ChangHee Lee stays the primary author of cartoagent-lite. Both packages are under
  the MIT licence (decided 2026-11-30; cartoagent was Apache-2.0 until then, and its owners relicensed it, which
  covers the code lite took from it earlier). Code moved between the two packages keeps its licence and needs no note beyond a
  row in the `PROVENANCE.tsv` of the package it moved into, naming where it came from.
- **One outside program: punkst** (decided 2026-11-30). punkst is the only program outside Python that
  cartoagent-lite may need; everything else is done in Python. Molecules and pixels are read with punkst. Cell
  outlines and hexagons are read in Python (`cartoagent_lite/pmtiles_read.py`), and lite calls no pmpoint any more
  (2026-11-30; `lite/tests/test_only_punkst.py` fails when a lite script or skill starts another program). The
  reader of image PMTiles is still to come.
- **Reading data.** Both packages read PMTiles with punkst. Where no punkst is installed, lite downloads the
  punkst release for the machine (Linux x86_64), checks it against the release's checksums and runs it; where no
  binary can be had, it stops with one sentence that says what to do. punkst v0.1.5 or newer is needed
  (2026-12-02): a lite script stops with one sentence when the punkst it found is older, and `cartoagent doctor`
  says so. There is no Python reader of molecule PMTiles.
  cartoagent never downloads punkst: it stops with an error when punkst is missing.
- **Where punkst is found** (decided 2026-11-30). One variable name for both packages, `CARTOAGENT_PUNKST`, so
  that setting it gives both the same program. Two ordered rules, each stated in one place for users:
  - **lite** (`lite/README.md`, section *punkst*; the commands pages of the skills that need punkst): the option
    `--punkst PATH`; `CARTOAGENT_PUNKST`, then the older name `CARTOAGENT_LITE_PUNKST` (still read, no longer
    advertised); `<work>/punkst/bin/punkst` from an earlier download; `punkst` on `PATH`; a download of the release
    build for this machine into `<work>/punkst/`; a stop with one sentence when the release lists no build for it.
    `PATH` comes before a download.
  - **cartoagent** (`docs/guides/building-tools.md`): `CARTOAGENT_PUNKST`; `<checkout>/extern/punkst/bin/punkst`;
    `punkst` on `PATH`; a stop with one sentence. It never downloads, also when a cartoagent command calls a lite
    function (`cartoagent/lite.py` sets `cartoagent_lite.punkst_run.ALLOW_DOWNLOAD` to false on import), never
    looks in a lite working folder, and does not read lite's older name.
  punkst has no version option. A lite script asks the punkst it found for the sub-commands it needs
  (`punkst_run.require`), and `cartoagent doctor` prints one line per sub-command cartoagent runs that the punkst
  it found lacks. Both also tell a punkst older than v0.1.5 by what it writes for a three-molecule file kept in
  `punkst_run` (`keeps_labels`, about 0.03 s, no network): the label of the first molecule comes back empty. lite
  passes over a download of another release left in a working folder and downloads again.
- **One skill name, one task.** A skill both packages have has one `SKILL.md`, kept in cartoagent-lite. The
  commands are in `reference/`: `reference/lite.md` (the lite scripts) and, in cartoagent's copy only,
  `reference/cartoagent.md` (the `cartoagent` commands). `SKILL.md` says: if `reference/cartoagent.md` is in
  this folder, follow it; otherwise follow `reference/lite.md`. A lite-only install has no
  `reference/cartoagent.md`, so there is nothing to choose.
- **The check in `reference/cartoagent.md`.** It opens with a check that the `cartoagent` command runs. If it
  does not, the agent stops and tells the user; it uses the lite scripts only when the user asks, because
  inside a Runbook they would leave results with no Record.
- **How cartoagent's skill folders are made.** `skills/<name>/` in cartoagent keeps its own
  `reference/cartoagent.md`; `SKILL.md` and `reference/lite.md` are copied from the submodule by a build
  step, and `scripts/check-skills.py` fails on a stale copy. Copies, not links, so that Windows and a pip
  install work. Skills only cartoagent has (runbooks, display-items, session-report) stay whole in cartoagent.
  The rule: every file under `lite/skills/<name>/` is copied to the same path under `skills/<name>/`; in that
  folder cartoagent owns only `reference/cartoagent.md` (and anything under `reference/cartoagent/`), which
  must not exist in lite. `scripts/shared-skills.txt` lists the shared skills, `scripts/build-skills.py` makes
  the copies (tracked files), and `make skills` runs it and then the check.
- **No Records in lite.** Lite writes plain result files into one results folder that can be zipped as it
  is; working files are kept apart so they are left out. Being able to make a result again is not a goal of
  lite: the chat session is the account of how it was made. The cartoagent command that calls a lite
  function writes the Record. Since 2026-12-02 a lite script run as a file also adds one line per run to
  `results.log.jsonl` in the results folder, and `--step` numbers the folders of the runs, so that the results
  read in order and `report.py` can lay them out on one local page (`lite/docs/presenting_results.md`). That log
  is a list of what was made, not a Record: nothing is run again from it, and cartoagent's commands do not write it.

## Changes of 2026-11-30

- **Two cartoagent skills retired.** `cartoscope-browser` and `review-in-cartoscope` are gone. Lite's
  `cartoscope-roi-geojson` (ROIs out and in, rename, delete, and the rules for the user's browser) and
  `cartoscope-burst-draw` are shared skills now, beside `cartoscope-bookmark`. cartoagent's own pages moved into
  their `reference/cartoagent.md` and `reference/cartoagent/`; the per-cell review is a page of skill
  `define-regions`, the alias upload a page of skill `cartoscope-bookmark`, and the hand-off from the local
  annotation page a page of skill `annotate-regions` (a Bookmark file first). Lite's `cartoscope-annotate-roi` and
  `cartoscope-xr-segmentation` stay lite-only: cartoagent's headless commands do their work.
- **punkst is the only outside program** of lite (above, under *What is decided*).
- **Next shared skills:** `find-datasets` and `spatial-maps` move to lite as shared skills (`spatial-maps`: stage 1
  done, below). `find-datasets` is done
  (2026-11-30): the search and lookup rules of the CartoStore index are in `cartoagent_lite.cartostore`, read with
  `cartoagent_lite.parquet_read`, a small reader of the two Parquet index files that needs no pyarrow (CartoStore
  publishes no JSON copy of its index); the script is `cartoagent_lite/datasets.py`; the lite scripts that take a
  Dataset address also take a CartoStore id. Lite keeps no copy of the index between runs. `cartoagent/cartostore.py`
  keeps the cache, the offline switch and the exit codes and calls lite for the rest; what `cartoagent datasets`
  prints stayed byte for byte the same (`scripts/compare-datasets-output.sh`).
- **Licence:** both packages MIT (above). lite's licence did not change.
- **`spatial-maps` is a shared skill, stage 1** (done 2026-11-30). `cartoagent_lite/maps.py` draws the factor map
  of one model, or up to 4 genes, for an ROI or a box of a deployed Dataset, with the ROI outline, a scale bar, a
  legend table, a sidecar and the map with its legend as one figure. The pixel grid (`Frame`, the scale rules,
  `fit_image`), the outline and scale-bar drawing, the legend rows and the two punkst argument lists moved from
  `cartoagent/commands/draw.py` to lite; `cartoagent/maps.py` hands them back with cartoagent's errors and log
  lines, and `draw factors` / `draw genes` build their punkst commands from lite's lists and still run them through
  `tools.run`, so dry runs and Records are unchanged. Checked on the public IgAN kidney Dataset: images, sidecars
  and legends of `draw factors` and `draw genes` are byte for byte what they were (an ROI, a box, with and without
  an outline, chosen factors, `--top-only`, majority mode, `--orient yup`, two and three genes), and the lite
  script gives the same image, sidecar and legend bytes as cartoagent for the same box and scale. Stays in
  cartoagent: Records, orientation, `--rigid`, `--mask-roi`, `--fill-empty`, `--grow`, majority mode, colour and
  Names tables, the fic Route, cells, hexagons, rasters, molecules, `plot panel`, notebooks and the interactive
  map. Later stages, in this order: whole-Sample factor maps, majority mode and `--mask-roi`; orientation;
  molecule maps; image rasters; `plot panel`; hexagons and cells. A molecule table read for one box is kept in
  the working folder and shared by the lite scripts (`regions.read_molecules`).
- **One rule for where punkst is found** (above, under *What is decided*). The release download no longer tests
  for Linux: it reads the release's `SHA256SUMS` and takes the build listed for this machine
  (`punkst-<version>-<linux|macos|windows>-<cpu>[-glibc<min>].tar.gz` or `.zip`), so a release that gains macOS
  or Windows files needs no code change; a download writes `<work>/punkst/RELEASE.txt`. Not part of this change:
  a Record field for the punkst binary (path, sha256, release), and a script that fetches a release build into
  `extern/punkst/bin`.
- **cartoagent counts each hexagon once** (done 2026-11-30). `molecules.load_hexes` on the pmtiles Route reads the
  hexagon PMTiles with lite's `pmtiles_read.hexagons` (through `cartoagent/lite.py`): one row per hexagon, at the
  centre the file stores for it (the attributes `lon` and `lat`), in the order of first appearance in the file,
  with the posteriors at six decimals. No outside program runs; a dry run lists the read as a line that starts
  with `# `. The table is kept in the cache as `<model>-hexagons.tsv`; the older `<model>-hex.tsv` (pmpoint's
  table of pieces) is no longer read.
  Why: a hexagon that crosses a tile edge is stored as several pieces. The old route (`pmpoint export-polygon`)
  united pieces that had the same attribute values and took the centroid of the union as the centre. Touching
  hexagons with the same values (one factor at posterior 1) then came back as one row between them. On the public
  IgAN kidney Dataset, model t12-f48, 32,386 stored pieces are 25,726 hexagons; the old route gave 25,704 rows: 37
  hexagons had been united into 15 rows, 14 of them up to 6 µm (half a pitch) off the lattice, which is why
  `roi from-hex` refused the whole Sample and a 2 mm box ("not one hexagon lattice"). Every other centre moved by
  at most 0.018 µm (it had been computed from the drawn outline, which is snapped to the 0.037 µm tile grid).
  A hexagon file without `lon` and `lat` is still read with pmpoint, with a warning, so that commands that worked on
  such a file go on working. The fic Route (a Run directory's results table) did not change. Results made from
  hexagons before this date can differ slightly; `docs/guides/analysis-commands.md` (*Results from hexagons made
  before 2026-11-30*) says how.
- **Several layers in one picture** (2026-11-30): `cartoagent draw overlay` runs lite's `overlay.py` code (`cartoagent/overlay.py`) with cartoagent's Dataset arguments, cache, punkst rule, exit codes and a Record; on the
  public IgAN kidney Dataset its pictures are byte for byte the lite script's. Since 2026-12-01 it also draws
  hexagons and cells filled by cluster, and the view of a Bookmark (`--from`, lite's `read_bookmark`; the Dataset
  is the Bookmark's, the Record names the file and its sha256).
- **`compare-models` is a shared skill** (2026-12-01): `cartoagent_lite/compare_models.py` (the gene-profile comparison, a numpy one-to-one matching and row order, the heatmap) and `match_colors.py` (model B coloured like model A); `cartoagent compare-models`, `plot similarity` and `colors match` call them with scipy's matching and order, and their files on the public IgAN kidney Dataset are byte for byte what they were; `models qc`, `align` and the crosstab form of `colors match` stay in cartoagent; `--spatial` followed the same day (lite reads one molecule table with both models' labels; cartoagent keeps the join of two Datasets and the p-values).
- **`compare-conditions` is a shared skill, composition first** (2026-12-01): `cartoagent_lite/composition.py` holds the weights of a molecule (weighted over its three most probable factors, the default, or hard), the composition table, its summary and the choice of the bar segments, and reads the molecules inside ROIs or boxes with the labels of several pixel models (one punkst export per region); `cartoagent composition` and `plot composition` call it, and their files on the public IgAN kidney Dataset are byte for byte what they were. Gene sets, label groups, whole Samples, the fic Route and every test stay in cartoagent (cell clusters followed the same day, with the crosstab).
- **`compare-annotations` is a shared skill, the crosstab first** (2026-12-01): `cartoagent_lite/crosstab.py` holds the joint mass of two layers, the crosstab table, the agreement of the two layers (NMI and ARI of the joint table, a description and not a test), the choice of the rows and columns a figure shows, and a plain heatmap; `composition.py` gained the join of a cell model's clusters to the molecules (`<cell model>-cell`: the molecule's `cell_id` against the cells file's `topK`, both read with punkst). `cartoagent crosstab`, `plot crosstab`, the cell-label join and `compare-models --spatial` call them, and their files on the public IgAN kidney Dataset are byte for byte what they were. Lite's table also has rows for the molecules in no cell and in a cell without a cluster. punkst's p-values, `--pool`, label groups, whole Samples, the dot style, marker shares, the ceiling, the Sankey and the fic Route stay in cartoagent.
- **Genes that differ between two regions are in lite** (2026-12-01): `cartoagent_lite/region_de.py` runs punkst's `conditional-de-region-pixel` for two regions (one ROI or a set of ROIs each) and one factor model, writes the table per factor and gene, the abundance table, a plain volcano figure with a caption file and a settings file with every threshold, and with `--screen` the quick screen (punkst `de-chisq` with two count tables). The argument lists are in `punkst_run` (`conditional_de_region_args`, `pixel_source_args`, `de_chisq_pair_args`). `cartoagent de region`, `plot de` and `markers --compare` call them: the tidy tables (`tidy_pixel`, `tidy_da`, `tidy_compare`), which rows a volcano colours, which genes it names, the top of its axis and where the names go are lite's; cartoagent passes its own false discovery rate (`stats.bh_from_log10p`; lite has a numpy one that gives the same values) and keeps the drawing of `plot de`, Records, the fic Route, one ROI against the whole Sample, `--perm`, `--rest`, Samples (`de samples`, `da samples`), `de genes` and cell types. On the public IgAN kidney Dataset cartoagent's files are byte for byte what they were, and lite's tables are byte for byte cartoagent's. No Python test moved.
- **Label groups, marker shares and Sankey flows are in lite** (2026-12-01): `cartoagent_lite/groups.py` holds the
  groups table (reading, checking, the rules), the remapping of a molecule table's label slots and the group columns of
  the composition and crosstab tables, and `composition.py`, `crosstab.py` and `marker_shares.py` take `--groups`;
  `cartoagent_lite/marker_shares.py` holds the gene sets, their matching labels and the shares table (`composition
  --gene-sets`), with a plain bar figure; `cartoagent_lite/sankey.py` holds the alluvial drawing, the lumping and the
  order of the nodes, and draws a crosstab table as flows between two layers. `cartoagent groups show`, `composition
  --groups | --gene-sets`, `crosstab --groups`, `plot marker-shares --match` and `sankey` call them; on the public IgAN
  kidney Dataset their files are byte for byte what they were (128 files), except two crashes that are now fixed
  (`groups draft` when no label matches a rule; `plot marker-shares --match` on a table whose match column is empty).
  `groups draft`, the colour tables of `draw --groups`, the grouping of finished tables by `plot`, the marker ceiling,
  gene sets from outside sources, three-layer Sankeys, `--group-mode color` and the Sankey's molecule sums stay in
  cartoagent (its Sankey shares each molecule's probabilities so that they add up to 1 and keeps `Unlabeled` nodes; a
  lite Sankey of a crosstab differs by well under 1 % of the molecules).
- **The Samples of a Multi-sample dataset are in lite** (2026-12-02): `cartoagent_lite/samples.py` opens a
  Multi-sample dataset and its Samples (`datasets.sample_addresses`; `bookmark_file.load_catalog` takes one Sample's
  Catalog when asked), reads a Sample sheet file, and holds every Sample-level table that was in
  `cartoagent/samplestats.py` (shares, contrasts, the test between groups, patterns, pairs, replicates, the Sample
  profiles) and the strip figure of `plot da`; its script writes a first Sample sheet, the abundance tables with the
  figure, and the profile. `cartoagent_lite/sample_de.py` runs punkst's `multi-conditional-de-pixel` for two groups
  of Samples with one region per Sample, on `region_de.py`'s tables and volcano; the contrast file and the argument
  list (`punkst_run.multi_conditional_de_args`) moved from `commands/de.py`. The tests written in Python that both
  packages need are in one lite file, `cartoagent_lite/stat_tests.py` (ADR 0002, amended the same day);
  `region_de.fdr_from_log10p` and the home check's `bh` call it. `cartoagent da samples`, `samples profile`,
  `plot da` and `de samples` call lite; on two public Multi-sample datasets their files are byte for byte what they
  were (97 files), and lite's abundance and profile tables are byte for byte cartoagent's. Whole Samples, pois / nb,
  `--blocks`, `--composition`, the Sample sheet in `runbook.yaml` and cell types stay in cartoagent. The lite
  scripts for one Sample still refuse a Sample of a Multi-sample dataset.
- **The hexagon file of a model** (2026-11-30): the Catalog's `hex`, else `hex_coarse` (older Catalogs; hexagons that
  do not overlap), never `hex_fine` (they overlap); one rule, lite's `datasets.hexagon_file`, used by both packages.

## Changes of 2026-12-02: three things punkst v0.1.6 does itself

Decided by the owner ("These 3 changes are all good. Speed is important."). punkst v0.1.5 stays the oldest punkst
both packages accept; a script tells v0.1.6 by one option of a sub-command's `--help` (`punkst_run.has_v016`).

- **Sums per region come from `punkst tiles2rois`** (`lite/cartoagent_lite/roi_sums.py`): one call sums every ROI
  by gene and by factor (hard counts and the probability-weighted mass over three ranks) for several pixel models,
  and no molecule table is downloaded to Python. lite: `composition.py` (pixel models), `dotplot.py --rois`,
  `region_names.py`; cartoagent: `composition`, `pseudobulk` and `markers --roi` for decode Layers inside ROIs on
  the pmtiles Route (one cached call per ROI). **Which molecules are inside a region is now punkst's decision, and
  it is the reference**: corners and molecules on a 0.01 µm grid, a molecule on the outline is inside, a hole is
  left out, a molecule inside two ROIs counts in both. The route before (`export-pmtiles`, a 0.1 µm grid, no holes)
  counted up to about 0.5 % more or fewer molecules of a small region (56,365 against 56,324 and 66,280 against
  66,217 in the two example regions of the public IgAN kidney Dataset; shares equal to three digits). Neither was
  "the correct one"; results made before this date can differ by that much. lite's Python reader follows the same
  rule where no punkst can run, so the sums do not depend on whether punkst was there. What needs each molecule (a
  layer of cell clusters, label groups, `coloc`, profiles, marker shares, whole Samples) still reads the molecule
  table, by the older rule. With punkst v0.1.5 the molecule table is read, with one line that says so. The time
  per region about halves in lite (parsing the table was the cost); the bytes downloaded are the same, since the
  same tiles are read.
- **Two pixel models are compared with punkst's own test** (`tile-op --prob-dot --prob-dot-paired --geojson ROI`):
  `crosstab.py` and `compare_models.py --spatial` in lite, `cartoagent crosstab` for two decode Layers inside ROIs.
  The table gains `log2or` (named `log2fc` since 2026-12-03: log2 of observed over expected, not an odds ratio) beside `log10p`. The joint mass is the same quantity as lite's sum (it differs only by
  the molecules on the outline). It is the test `cartoagent crosstab` already ran on a table of its own
  (`summaries.probdot_cross`), which stays for cell-cluster layers, `--hard`, `--groups`, `--pool`, whole Samples
  and `compare-models --spatial --pvalue` (two Datasets are joined there).
- **Genes near a gene** (`lite/cartoagent_lite/gene_neighbours.py`, skill `characterize-programs`): observed and
  expected pairs of molecules within a few radii from `punkst cooccurrence --radii`, with no test of our own.
  cartoagent has no command for it and runs the lite script, as for `shell_surface.py`.
- **Skill `present-results`** is lite-only: it carries `lite/docs/presenting_results.md` to Claude Code, which does
  not read a plugin's `AGENTS.md`. cartoagent keeps its own rules for Runbooks and Reports.

## Steps

1. Rename the earlier code base to cartoagent-lite (package `cartoagent_lite`, variables `CARTOAGENT_LITE_*`), importable on its own. Done; its 39 test files pass unchanged.
2. Add cartoagent-lite to cartoagent as a submodule. Done: it is at `lite/`.
3. Carry one skill all the way through as the worked example (section-identification): one function in
   lite, cartoagent calling it, one `SKILL.md`, two commands files, the build step. Done.
4. Lite reading from PMTiles: fetch and run the punkst release, and the plain Python reader for where no
   binary can be had. Results folder and the zip of it. Done as built (2026-11-29), with skill `define-regions`
   as its worked example:
   - `cartoagent_lite.punkst_run` finds punkst (`--punkst`, `CARTOAGENT_LITE_PUNKST`, since 2026-11-30
     `CARTOAGENT_PUNKST` first, an earlier download, `PATH`)
     or downloads the release build for the machine (v0.1.4 since 2026-11-30, v0.1.5 since 2026-12-02, v0.1.6 since 2026-12-03: Linux x86_64 and macOS), uses it only when it matches the release's
     `SHA256SUMS`, and runs `export-pmtiles` and `de-chisq`. Elsewhere it stops with one sentence. There is no
     plain Python reader of molecules (see *Reading data*).
   - `cartoagent_lite.regions` finds regions where chosen factors dominate with numpy alone (no scipy, no
     shapely) and writes the ROI files, the table, the review figure and the settings of a Bookmark file into one
     results folder; working files (punkst, the molecule table, the count grid) go into a separate folder.
     `cartoagent_lite.region_counts` counts the molecules inside ROIs, and the lite dot plot draws them
     (`--rois`).
   - cartoagent's `roi detect` calls the same detection and passes its own shapely outline step and inside test,
     so its files stayed byte for byte what they were (checked on the public IgAN kidney Dataset: detection,
     pseudobulk, markers, dot plots, `roi make`, `roi show`, `composition`). Lite's numpy outline finds the same
     regions; its blob outlines differ from cartoagent's by a few per cent of the area. The ROI writers, the
     review figure, the table reader, the label check and the hard pseudobulk counts are lite's too.
   - Run in a hosted session (Claude Code on the web) by the owner on 2026-11-30, with the interim punkst release:
     region detection, the dot plot and a Bookmark file, then Dataset search and the factor and gene maps.
5. Dropped (2026-11-29): packing each lite skill as one folder for claude.ai chat. claude.ai chat is no longer a
   target; Claude Code on the web is the hosted target, and it runs the plugin as it is.
6. Replace cartoagent's remaining copies of lite code skill by skill.
   The marker dot plot is the first: its drawing, numbers and style are in lite; lite draws it for a deployed
   Dataset from the published tables. Region detection (step 4) is the second; skill `define-regions` is shared.
7. Bookmarks as files. The CartoScope at test.cartoscope.app can download a Bookmark as a JSON file and
   upload one from its catalog page, with no account. The file form was read from the site on 2026-11-28
   (`format: cartoscope-bookmark`, `version: 1`; ROIs as GeoJSON in micrometres; links taken from
   `catalog.yaml`; unknown keys are ignored; only the time field differs between two downloads). Decided:
   - The code lives in lite and is shared by both packages. The site is test.cartoscope.app for now, with
     one setting to change it.
   - **Write.** A small settings file (YAML: the Dataset, the layers to show, the ROI files, the view) is
     turned into a Bookmark file with no browser. The file carries one key of ours that says what made it:
     the settings, the ROI files and the tool version.
   - **Check.** A Bookmark typically loads ROIs, gene layers and factor layers. A command checks a Bookmark
     file, ours or one downloaded from CartoScope, against what the Runbook provides: the same Dataset, each
     layer present in its Catalog with the links the Catalog gives, each ROI equal to an ROI file of the
     Runbook, factor names and colours as the Runbook has them. This is what "reproducible" means here.
   - **Upload and download by browser**, and reading a downloaded Bookmark into ROI GeoJSON and settings.
   - The skills that now need a signed-in account (review in CartoScope, saving a Bookmark) are reworked to
     use files.
   Known limits of the test build: rotation and flip are not restored from a file; a file whose Dataset
   was changed by hand is accepted without a warning.
   Built as `cartoagent_lite.bookmark_file` (with `cartoagent_lite.miniyaml`), called by `cartoagent
   bookmark write | check | read | script`; skill `cartoscope-bookmark` is shared. The first version refuses
   or reports, never guesses: gene groups, hidden factors, Multi-sample datasets, Datasets outside S3,
   rotation and flip, and online Bookmarks are not written.
   Live test on the test site, not signed in, 2026-11-28, with the public IgAN kidney Dataset: written files
   opened with the Dataset, the view, both kinds of background, a factor layer in the RASTER and HEX modes, a gene
   layer, ROIs (titles, colours, a hole) and given factor names and colours; a file downloaded from each restored
   session checked clean against its settings. What the site showed and what is still untested is in the limits
   section of skill `cartoscope-bookmark`.
- **One set of K rules, in lite** (2026-12-02): ChangHee Lee's `cartoagent_lite/ksuggest.py` (K_low and K_fine from
  repeated local fits) also judges one published model per K: `suggest` and `rule_text` take no stability column,
  `k_rules` applies both rules to a table of models, `twin_pairs` gives the near-duplicate pairs of one model, and
  the 6 nearest hexagons are found in numpy (`cartoagent_lite/nearest.py`). `cartoagent/modelqc.py` had an adapted
  copy of these rules; it now calls them, and its `align_hexes` is `k_report.common_hexagons`.
  `cartoagent_lite/k_report.py` is the script for the published models of a Dataset: near-empty factors first
  (the owner's rule of thumb: the fits saturate, so prefer the larger K and check its near-empty factors), then
  coherence, near-duplicate pairs and the two rules, with a table, a plain figure and a settings file; it reads the
  model tables and the hexagon files, no punkst. On the public IgAN kidney Dataset `models qc` gives the counts,
  flags and verdicts it gave; only the 6-NN coherence moves, by at most 0.002 per Model, because a third of the
  hexagons have two hexagons equally far in sixth place and numpy takes them in the order of their coordinates where scipy's
  tree took either. Seed groups, artefact genes, the block maps, the screen, the step rule on cells, Parameter files and
  Records stay in cartoagent.
- **`characterize-programs` is a shared skill** (2026-12-02): `cartoagent_lite/coloc.py` (do two labels sit next to each other: the whole of `cartoagent/coloc.py`, with a script for soft and hard labels, the calls and a plain figure), `hosts.py` (where a factor's signal sits, which factors carry a gene) and `programs.py` (every label with its size and published marker genes) are lite's; `coloc`, `coloc calls`, `plot neighbours`, `hosts` and `markers` (published table) call them and write byte for byte what they wrote on the public IgAN kidney Dataset. Whole Samples, the grid of the calls, vetting, the reference projection and the Names table stay in cartoagent.
- **`gradient-profiles` is a shared skill** (2026-12-02): `cartoagent_lite/axis_profile.py` (the axis and its projection, the band, the bins, the profile tables, the summary, the zone rows, the table helpers of `plot profile`, and the band and zone outlines drawn with numpy, which cartoagent now uses too) and `axis_trace.py` (the candidate axes through a factor mask and the picked axis); `profile axis`, `axis-options`, `axis-pick` and `plot profile` call them, and their tables, figures and axis files on the public IgAN kidney Dataset are byte for byte what they were (zone and band ROI files: the same outlines, the ring starts at another vertex). `profile band`, `profile distance`, `profile meta`, the heatmap and label groups of `plot profile`, zones cut to ROIs and several sections in one run stay in cartoagent.
- **`annotate-factors` is a shared skill** (2026-12-02): `cartoagent_lite/annotate_scheme.py` (cartloader's scheme for naming all labels jointly: the whole of `cartoagent/annotate/scheme.py`), `annotate_review.py` (the checks of an answer and the review tables: the whole of `review.py`) and `annotate_labels.py` (the texts and batches around cartloader's prompt, the evidence table, and a script that reads a model's published tables and writes the evidence, the prompt, the checked tables and a plain names table with draft rows); `annotate evidence` and `annotate apply` call them, and their prompts and tables on the public IgAN kidney Dataset are byte for byte what they were. Per-Sample evidence, the spatial additions, vetting, the reference projection, the Verifier, the review page and HTML report, the Names table with its Labels store and Records, rounds, the Label release and API mode stay in cartoagent.
- **`spatial-annotation` is a shared skill; `annotate-regions` is retired** (2026-12-02): one name for the naming loop over regions, fine domains and factors. ChangHee Lee's lite skill is the shared one (its commands moved to `reference/lite.md`, which points to `runbooks/annotation_loop.md`); cartoagent's `annotate-regions` is its `reference/cartoagent.md` with two pages under `reference/cartoagent/`. cartoagent's copies of the pure parts now call lite: the lights, the marker overlap, the home and abroad rows and the check of proposals (`catalog.py`), how a label resolves to a term, the gate's verdict, the terms that keep failing and the expected neighbours (`anatomy_gate.py`), the changed labels and the stop rule (`factor_catalog.py`), and the gene tables of sub-factorize children (`annotview.py`); on the public IgAN kidney Dataset every file of a three-round loop is what it was. Kept apart on purpose: stale is a flag in cartoagent's Labels store and a confidence value in lite; neighbours are outlines within a given distance in cartoagent and neighbouring hexagons in lite; section ids are text in cartoagent. The lite loop still needs a region run from local fits; a deployed Dataset with a quick partition is the installed command's.
- **`tissue-domains` is one shared skill for both routes** (2026-12-02): the quick partition is `cartoagent_lite/partition.py` (a deployed Dataset's hexagons, each once; domains, classes, the groups under the floor, a plain map; no punkst) on the steps of ChangHee Lee's `domains.py`, which gained `components` and a stable order of size ties as an option; `domains partition` and `domains subfloor` call them, and their files on the public IgAN kidney Dataset are byte for byte what they were. The full pipeline stays two drivers (lite's config and dataset profile; cartoagent's Parameter files, stops and Records): `cartoagent/tissue/` now takes from lite the 69 functions that are the same code (the tree, the kit's and the peel's set and class steps, the presence rule's scores, stage manifests), and keeps the rest. `domains tree`, `domains compose` and the pipeline from a deployed Dataset stay in cartoagent.
- **`visium-hd` is a shared skill** (2026-12-02): mostly text, now in lite with a table of what the scripts do on a Visium HD Dataset. One gap was closed: lite's `composition.py` and `crosstab.py` refused square-bin layers and left SpaceRanger cells unlabelled (Visium HD records carry no cell id); `cartoagent_lite/position_labels.py` (the point-in-square and point-in-polygon tests of `cartoagent/molecules.py`, in numpy, with the outlines read in Python) now places them by position, and cartoagent's `attach_polygon_layer` calls it: its tables and maps on the public Visium HD human kidney Dataset are byte for byte what they were. Jittered molecule maps, the H&E crop and registration, `info --check-genes-all`, `sc mex` and a Run directory's second decode stay in cartoagent.
- **What lies around a factor is punkst's measurement, wrapped once** (2026-12-02): `cartoagent_lite/shell_surface.py` runs `punkst tile-op --shell-surface` on a Dataset's molecule file (whole Sample, a box or ROIs), takes lengths in µm, and writes tidy tables, plain figures and a settings file (`punkst_run.shell_surface_args`); neither package counts factor-to-factor proximity a second time, and cartoagent has no command for it and uses this script (skill `characterize-programs`).
- **Genes by the distance to structures are in lite** (2026-12-02): `cartoagent_lite/distance_profile.py` holds the grid, the structures and their distance fields, the units, the band profile and the draws of the shuffled null of `profile distance`, with numpy image steps that give what scipy.ndimage gives, structures also as polygons (ROI files or punkst's factor outlines), and a script for one region with stated defaults for the values tuned on one study; the trend test and the empirical p moved to `stat_tests.py`. `profile distance` calls them with scipy's image steps and sparse counts; on a public pancreas Dataset its files are what they were but for 3 to 4 p-values far in the tail in the sixth digit. Whole Samples, cells as units, covariates, the other estimates, shape fits, `profile band` and `profile meta` stay in cartoagent.
- **Views across Samples are in lite** (2026-12-02): `cartoagent_lite/sample_views.py` picks one window per Sample of a Multi-sample dataset where a program is strongest (hexagons; `box_sum` and `pick_windows` moved from `cartoagent/roi.py`, which now calls them), draws every window at one scale with `overlay.py` into one grid, and draws the whole section of one Sample at a coarse scale with boxes as locators (skill `spatial-maps`). A whole Sample drawn from its molecules, hosts and gene scores of the window search, panels and Records stay in cartoagent.
- **Four new analyses start in lite** (2026-12-30): `edge_profile.py` (labels by the signed distance from an edge: `profile edge`, and the label panels of `plot profile`), `explained.py` (how much of the gene changes the label composition explains: `explained`), the masks, parts of a region, holes, overlapping regions put together, relative shares and tables of several Samples in `molecules.py` and `composition.py` (`composition`, `crosstab`, `pseudobulk`; the mask also in `profile edge`), and the charts of `plots.py` (`plot table`). Hexagons and cells as units, the platform's outline tables, Parameter files, Figure specs and Records stay in cartoagent.

## Open

- The Python reader of polygon PMTiles is built (2026-11-30): `cartoagent_lite/pmtiles_read.py`, standard library
  and numpy, read over https with urllib. Its `polygon_table` writes the table `pmpoint export-polygon` writes, byte
  for byte (it keeps pmpoint's y values, which lie 0.0093 µm south of the true ones; `polygons`, `cells` and
  `hexagons` give the true ones), checked on the public IgAN kidney Dataset and on the whole Xenium Prime mouse pup
  Sample. `xr_boundaries.py` and `domains.py` read through it and no longer call pmpoint (2026-11-30; their ROI
  files and partition are byte for byte what they were). `pmpoint.py` is renamed `roi_annotate.py`; it and
  `conditional.py` read the molecules with punkst (2026-11-30).
  cartoagent reads hexagons with the same reader since 2026-11-30 (below, *cartoagent counts each hexagon once*). Checked against pmpoint on five ROIs each of the public mouse pup
  and of the public IgAN kidney Dataset, one ROI over a tile corner and one
  with a side on a tile edge: every count that differs is a molecule within 0.01 µm of the ROI outline (at most 17
  of 162,473 molecules of an ROI; pmpoint wrote every y 0.0093 µm too far south), and the largest change of a
  factor's share is 0.03 %. The script that repeats the comparison where a pmpoint is given, `scripts/compare_roi_annotation.py`,
  is kept since 2026-12-04 with the development files of cartoagent-lite (the folder `development/` of its guide
  repository). `CARTOAGENT_LITE_PMPOINT` and the pmpoint finder are gone; `--pmpoint-bin` is accepted and ignored with a
  note. Not done yet: image tiles are not read. Since 2026-12-02 cartoagent reads cell outlines with the same reader
  (`molecules.read_cell_outlines`; cached as `<model>-outlines.tsv`, so the tables pmpoint wrote are not read). pmpoint
  left out every cell stored as pieces that do not touch (17 of 1,958 SpaceRanger cells in a 400 µm box of the
  public Visium HD mouse kidney Dataset: a cell with a lone 2 µm bin); the reader keeps each piece. cartoagent keeps
  pmpoint only for hexagon files without stored centres.
- punkst v0.1.5 or newer is needed (2026-12-02). The three ways around an older punkst were taken out the same
  day: lite's Python reader of molecules (`pmtiles_read.molecule_table`, used by `roi_annotate.py` and
  `conditional.py`), the option `--fill-cell-labels`, and the automatic use of the Catalog's ready-made factor
  picture by `overlay.py` (`source=ready` stays as a choice). The stop "Most molecules read from ... have no label
  of the model" stays.
- punkst v0.1.4 (2026-11-30) has builds for Linux x86_64 and macOS and holds the https fix. Since 2026-12-03 lite
  downloads v0.1.6 (v0.1.5 on 2026-12-02); the oldest punkst it accepts stays v0.1.5. Three things need v0.1.6 and
  fall back or stop without it (*Changes of 2026-12-02*). punkst v0.1.6 counts a pair at exactly the radius in `cooccurrence` (v0.1.5: below the radius) and
  has distance rings (`--radii`); `coloc` counts in Python and is not changed by it.
  It has no Windows build, so on Windows lite uses a punkst the user already has. The file name of a future
  Windows build (`punkst-<version>-windows-x86_64.zip`) is lite's assumption.
- A Record does not say which punkst ran beyond its path in `external_commands` and the git description of
  `extern/punkst`. A field for it (path, sha256, release) and a `runbook check` warning when one Runbook used two
  are a later job, since they change every Record.
- A hosted session (Claude Code on the web) reaches only the web hosts it allows; the release download from
  github.com and CartoStore (`*.amazonaws.com`) have to be among them.
