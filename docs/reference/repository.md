# Repository layout

```text
cartoagent/                       Python package
  cli.py                          dispatcher: auto-discovers commands/*.py; --json, exit codes
  plugins.py                      subcommand plugins: a group loads commands/_<group>/*.py, one file per subcommand
  errors.py                       error kinds with stable exit codes (3 ambiguous, 4 user-fixable, 5 tool failure)
  paths.py                        where things live: checkout, Workspace, Runbook tiers, cache
  agents.py                       the coding agents cartoagent is set up for: where each reads its instructions and skills, the skill index, the name recorded for the agent
  tools.py                        locate and run punkst > spatula > pmpoint and go-pmtiles; record provenance
  dataset.py                      Dataset resolver (Alias, Run directory, local Catalog, URL, CartoStore id -> files); Access mode, public copy, provenance record; Model families
  fic.py                          a Run directory's FICTURE2 output: discovery, Sample mapping, manifest rebasing, punkst index headers (the local FICTURE2 route: read when the files are there; `--source pmtiles` gives the public numbers)
  cartostore.py                   the CartoStore index (metadb/ parquet files, cached)
  roi.py                          ROI geometry I/O (CartoScope GeoJSON), circles/rects, rings, hashing, auto-detection; the detection steps, the punkst ring check and the ROI writers are cartoagent-lite's (lite/cartoagent_lite/regions.py), called with cartoagent's shapely outline
  roi_build.py                    ROIs from cell boundaries and hexagon labels, bookmark upload packs, anchor concordance
  domains.py                      domain partition of a model's hexagons: smoothing, components, alpha shapes, classes, tree, compose, sub-floor sweep
  bookmark.py                     opt-in headless read of a saved CartoScope Bookmark (anonymous guest identity): ROIs, colours, cleaned record
  review.py                       per-cell ROI review: cell polygons -> CartoScope ROIs + verification sheet; verdicts merged back
  hexgrid.py                      hexagon lattices: exact region outlines, coordinate joins, fit-prep hex/results/model files
  fitprep.py                      punkst-format fit inputs from Catalog data: fit prep, hexagon units, punkst fit calls
  molecules.py                    ROI Extracts (molecules, hexagons, cells, boundaries) and the Extract cache; the table reader, label shares and the punkst export arguments are cartoagent-lite's (lite/cartoagent_lite/region_counts.py, punkst_run.py)
  layers.py                       per-molecule Layer labels (top-k K, P pairs)
  groups.py                       label groups that make the labels of different Layers comparable (the table, rules and remapping are cartoagent-lite's groups.py)
  names.py                        Names tables: read, check, approve/reject single rows, export; factor-name precedence
  labels.py                       Labels store: naming passes, independent checks, notes, build keys
  params.py                       Parameter files: tuned gate values with class and source; flag > file > default
  summaries.py                    per-ROI composition, crosstab, pseudobulk (+ punkst/spatula checks); the composition and crosstab sums are cartoagent-lite's (lite/cartoagent_lite/composition.py, crosstab.py); hard pseudobulk counts are cartoagent-lite's (lite/cartoagent_lite/region_counts.py), the weighted ones too (composition.gene_mass); the tidy tables of `de region` and `markers --compare` and what a volcano shows are cartoagent-lite's (lite/cartoagent_lite/region_de.py)
  profile.py                      gradient profiles along an Axis: s, d projection, band and Zone polygons, per-bin label mass
  profile_distance.py             distance-to-structure profiles: structure mask and distance fields, units, quasi-Poisson trend tests, shuffled null, band shapes, meta-analysis; curved-band depth/arc coordinates
  axis_options.py                 axis options: candidate centre lines (chains) through a point mask per link distance and section; the chosen chains as one LineString
  profile_edge.py                 `profile edge`: molecules, hexagons (with their transcript counts) or cells as units, and the structures (outline files, with the Sample, region and tissue they name); the distances, sums, ratios and check map are cartoagent-lite's (lite/cartoagent_lite/edge_profile.py)
  outlines.py                     the platform's own cell and nucleus outline tables (.parquet, .csv.gz) for `roi from-cells --boundaries`
  markershares.py                 marker shares: gene-sets files (set, gene, match, class), shares of marker molecules per label, match share (cartoagent-lite's marker_shares.py)
  ceiling.py                      marker ceiling: per-unit majority oracle on cells or square bins vs a Layer's actual share
  hosts.py                        where a Factor's signal sits in one Layer: whole-signal hosts, compartment means, gene hosts
  coloc.py                        co-localization, labels next to each other: pixel tokens, pair counts within radii and rings, the quasi-independence null, self pairs against random labelling, windows and bootstrap, the directed label x label table (contacts), calls and replication
  coexp.py                        the earlier name of coloc.py: a re-export, so that a saved script that imports cartoagent.coexp still runs
  genestats.py                    gene statistics without labels: Catalog counts, localization, surrogate markers, ROI enrichment, gene-set ORA
  genesets_fetch.py               MSigDB gene-set downloads (`genesets fetch msigdb`): release and collection names, HTTPS download, sha256 manifest and cache, licence note
  singlecell.py                   cells as single-cell data: 10x MEX I/O, per-cell accumulation, DE sample groups
  compare.py                      correspondence between two Models (compare-models; descriptive)
  modelqc.py                      choosing among published K: coherence, noise layers, near-duplicate factors and the region and programs K rules (cartoagent-lite's ksuggest.py, called here), best r on the same hexagons, cell fates of each step (SEPARATE / SAME cells), step rule
  align.py                        rigid alignment of two Samples (serial sections): Rigid, FFT search, rigid_to_orient
  sections.py                     Tissue sections: the code of cartoagent-lite (lite/cartoagent_lite/sections.py) with exit-4 errors and cartoagent's review figure style
  bookmark_file.py                Bookmark files: the code of cartoagent-lite (lite/cartoagent_lite/bookmark_file.py) with exit-4 / exit-5 errors and a fetcher over cartoagent's cache
  video.py                        Help videos of CartoScope: the Step file, the recorder (browser, frames, captions, voice-over), the steps that rebuild a Bookmark file
  lite.py                         imports cartoagent-lite from the lite/ submodule (no second install); says what to run when lite/ is empty; switches lite's punkst download off
  maps.py                         the pixel grid (Frame), outline, scale bar, legend rows and punkst arguments of `draw factors|genes`: cartoagent-lite's (lite/cartoagent_lite/maps.py) with exit-4 errors and notes on cartoagent's logger
  overlay.py                      `draw overlay`: cartoagent-lite's layered picture (lite/cartoagent_lite/overlay.py) read through cartoagent's cache and punkst, with exit-4 / exit-5 errors
  sections_io.py                  Catalog inputs of `sections detect` (hexagons, raster PMTiles, cell centroids, user .npz) and the per-section ROIs
  stats.py                        the Python statistical tests punkst lacks (BH, count tails, cell Wilcoxon, region, Sample-level, gradient); BH, the rank-sum permutation test and the ICC are cartoagent-lite's (lite/cartoagent_lite/stat_tests.py)
  samplestats.py                  Sample-level analyses (one Sample = one observation; the functions are cartoagent-lite's samples.py): Factor shares, abundance shift between
                                  groups, blocks, pairs, replicate ICC classes; whole-Sample profiles and sex check
  raster.py                       raster PMTiles crops (DAPI, TopACT, pixel-factor rasters) as PNG
  qc.py                           descriptive quality checks: nuclear pile-up of genes on a stain crop (Otsu nuclei, anchor registration shift), lawn artefact genes (lawn ratio, share correlations with a reference set)
  cartoscope.py                   CartoScope sessions: Launch URL, ROI upload sets, Playwright script configs, loopback server
  points.py                       jittered molecule points and their rasterisation (draw molecules)
  colors.py                       colour tables per Layer: Catalog tables, palettes, punkst --in-color
  orient.py                       image orientation of maps (--orient, --rotate-deg)
  plotting.py                     matplotlib helpers: PDF+PNG save, scale bars, legends; the figure style, mm sizes and dot matrix are cartoagent-lite's (lite/cartoagent_lite/figstyle.py)
  trim.py                         --trim: a figure saved with no blank border (measuring, cutting, an exact width kept by laying out again)
  page.py                         --page {light,dark}: the page a figure is saved on, white or black; the colour swap is cartoagent-lite's (lite/cartoagent_lite/figstyle.py: set_page, paged)
  legend_corner.py                the keys of a figure (dot sizes, colour bar, a note) in its empty lower-left corner, measured after drawing; --legend-pos and --legend-rotate
  figures.py                      print-size figures: fonts (Arial > Liberation Sans > DejaVu Sans), panel letters, Pillow pages with live PDF text, mm pages with byte-stable saves, the figures manifest (numbering, build record, pypdf print checks, assembly, legends)
  panel_print.py                  print additions of `plot panel`: empty space of a map, legend inside the map, scale bar in print units, inset and its box, connectors to both sides, letter-and-title strip
  overlays.py                     marks drawn over a map from a YAML file (`plot panel --overlay FILE`): lines, polygons, circles and markers in the image's µm frame and orientation
  dotplot.py                      marker dot plot (`plot dotplot`): the code of cartoagent-lite (lite/cartoagent_lite/dotplot.py) with exit-4 errors and warnings on cartoagent's logger
  figure_commands.py              which command makes which figure or table: the one list behind `agents figures`, the table in the core skill and the example at the end of each `--help`
  figspec.py                      figure specs: `--spec`, `--set`, `--text`, `--dump-spec`, `--list-texts` on every figure command (option values typed by the option's own argparse action; drawn text reworded before each save), the Record's `params.spec` and `inputs.spec`
  images.py                       compact images for Summaries and reports (lossless WebP)
  items.py                        display items: trace an image back through the records to its data, items/<name>/ (item.json, note, rebuild.sh, inputs), verify by rebuilding and comparing pixels
  item_notebook.py                display items of the notebook layout: an item made by its own notebook (item.json format 2), add --item, add IMAGE, verify by a clean run into cache/rebuilt/, accept, collect
  item_review.py                  the review page of `figures review`: one local HTML page (review/index.html) for the images of display items that wait to be accepted
  record.py                       records (.provenance.json) for custom scripts, so display items can trace through them
  record_index.py                 reading Records: find the Record that made a file, read one Record as a step, list the files a step read (used by display items and notebooks)
  nb.py                           the cell helper of a notebook: each call (a cartoagent command or a saved script) runs as one step in its own process and writes its Record; the cells of the Report notebook (number, figure, sankey, data_table, judgement, claim, lead)
  notebook/                       the notebook core: parse.py (reading a notebook's cells and steps), hashing.py, layout.py (the folders of a Runbook in the notebook layout), runfile.py (the run file beside a notebook), status.py (the state of each notebook, judged from disk), stored.py (the one rule for whether a notebook file holds the outputs of a run), runner.py (a run in a fresh session), pipes.py (a session that needs no local connection, for a shell that may not open one)
  viewer/                         the interactive map of a notebook: description.py (the view description and its draw commands), coords.py, resolve.py (the files and styles of a description), widget.py (the map shown in a cell), host.py, js/ (sources of the map), static/ (the built bundle)
  tsv.py                          TSV helpers (read by header name): cartoagent-lite's (lite/cartoagent_lite/tables.py)
  runbook.py                      Runbook create, check, promote
  pages/                          the pages of a Runbook for a web browser: front_page.py (index.html), prompt_page.py (prompt.html), report_cell.py (the first cell of the Report notebook), context.py (the notebooks, prompt and claims of one Runbook, read once), write.py (writes them and removes the files of earlier versions)
  transcript.py                   a Runbook's Transcript: a Claude Code session or another agent's JSON-lines log -> Markdown; any other export is kept as it is
  lambda_handler.py               AWS Lambda entry point (one command per invocation)
  report/                         `cartoagent report` library. The page: spec.py (the report.yaml spec and the checks both routes share), render.py, history.py (round snapshots), sankey.py, assets/. The Report of a Runbook with notebooks: shapes.py (the files and their shapes), claims.py (claims.yaml), collect.py (from what the Report notebook's cells found to a page), changes.py (what is not in order behind the Report, and the claims it stands behind), export.py (`report export`: the Report, what changed, the warnings), convert.py (`report convert`, from report.yaml)
  annotate/                       factor annotation: scheme.py (cartloader's joint.v2 and candidates.v1 scheme, verbatim),
                                  evidence.py (the evidence of every label of a Layer, and the annotator's prompt),
                                  context.py (spatial additions to the evidence: ROI shares, cell context, neighbours,
                                  decoded markers), review.py (checks of an annotations JSON, review tables, Names table
                                  rows), report.py and assets/annotations.html (the local report of `annotate apply`),
                                  llm.py (API mode: cartloader's Claude request, saved responses in <out>.llm/, refusal
                                  and overflow handling), vetting.py (the --vet columns: cross-model stability xk, empty
                                  slots, territory, concentration, focus, hotspot neighbours, class shares),
                                  verify.py (the verify pass: bundle and batch evidence, prompts, the sha-pinned
                                  manifest, the verifier-final merge into OUT.verdicts.tsv, confusion counts,
                                  inherited-verdict ingest), prompts/ (generic templates of the verify pass: rubric,
                                  anchor, verify, synthesize, system), markerref.py (Marker reference and Anatomy
                                  reference loaders, evidence packets, hypergeometric overlap, proposals merged into
                                  the Labels store), gate.py (the anatomy gate: contradicted region and domain names,
                                  persistence over passes), refproj.py (projection of labels onto a local Reference
                                  profile: best type, r, margin, NNLS mixture), census.py (`annotate reference build`:
                                  a Reference profile built from the CELLxGENE Census, anonymous reads, optional
                                  dependency `census`), schema.py (column documentation of the
                                  evidence tables; multi-sample shares, Scope and the multi-sample verdict record),
                                  view.py (`annotate view`: one local review page, queue by doubt, factor cards, probes,
                                  notes saved on 127.0.0.1; region mode with `--regions` and the local CartoScope
                                  hand-off queue), nametable.py (support per name, rounds, the stop rule,
                                  combine, the Label release), subfactor.py (local refits of a few programs at a child
                                  K, the lineage beside the store, dependent labels marked stale)
  tissue/                         tissue-domain maps on a `fit prep` directory: kit.py (domain kit, Tissue classes),
                                  peel.py (Tissue regions, residue refits, two draws), thin.py (thin tier: Small program
                                  domains and Fragment pools on top of a partition, kit or peel), home.py (home check:
                                  beds, census of a fit prep, presence rule v1 'program supported', home table), tree.py
                                  (tree regions: consensus of the seed fits, per-section Ward tree, lambda path, gap-rule
                                  classes), pipeline.py (the resumable tissue-domain pipeline: stages, keys, gates),
                                  figures.py (overview and zoom figures of a finished run, ids R/L/S by area)
  js/                             browser code: cartoscope/ (fiber, ui, roi_io, flows, burst: modules loaded into a live
                                  CartoScope page), playwright/ (review_session, save_bookmark, alias_upload: script
                                  templates)
  templates/                      new Runbook and group repository files; fit/ = the punkst fit sbatch template;
                                  annotate/ = the page of `annotate view`
  data/expansion.tsv              Expansion factors by platform or Dataset id (shipped with the package)
  R/                              R scripts run through an external Rscript (optional): de_cells.R (edgeR / limma
                                  pseudobulk), seurat_findmarkers.R (Seurat FindMarkers) for `de cells`
  commands/                       one module per command or group, each with register(subparsers);
                                  a group (plot, roi, de, draw, annotate, notebook, figures, profile) also loads one file per extra
                                  subcommand from commands/_<group>/, each with register(sub):
    agents.py                     `agents check|skills|figures`: what a folder gives each coding agent; every skill with one line and its path; which command makes which figure
    doctor.py                     `doctor`: check tools, paths, Workspace and group repositories, CartoStore reachability, Bookmark read set up
    repo.py                       `repo list`: group repositories the user cloned into a Workspace's groups/ (local only)
    uninstall.py                  `uninstall`: remove the command link and the Workspace setup that use this checkout
    workspace.py                  `workspace init|remove`: a folder outside the checkout made ready for your coding agent
    runbook.py                    `runbook new|list|check|index|share|commit|promote|transcript`
    notebook.py                   `notebook status|run|show|graph|new|backup`: the notebooks of a Runbook in the notebook layout (one file per subcommand in _notebook/)
    datasets.py                   `datasets`: search the CartoStore index (Datasets, Multi-sample datasets, Collections)
    info.py                       `info`: Samples, Models, Layers, bbox, assets; factor table; gene bins
    params.py                     `params show|init`: print a Parameter file; start one from another (INHERITED)
    roi.py                        `roi make|detect|show`: write, auto-detect and draw ROIs (circles, blobs, fixed-size
                                  fields, rings); plugins in _roi/: from-cells, from-hex, pack, concordance, review, export,
                                  from-bookmark; the review figure and detect's ROI files are cartoagent-lite's
                                  (lite/cartoagent_lite/regions.py)
    sections.py                   `sections detect|pin|catalog`: Tissue sections, the pinned grouping, the reference-id catalog
    video.py                      `video record|check|from-bookmark`: record a Help video from a Step file, replay it without recording, write the Step file that rebuilds a Bookmark file
    domains.py                    `domains partition|tree|compose|subfloor`: tissue domains from a Catalog model's hexagons (no fit), as ROIs
    extract.py                    `extract`: molecules of ROIs and Layers, plus hexagons, cells, raster crops
    fit.py                        `fit prep|lda|transform|sbatch`: punkst topic-model fits, local or as a SLURM sbatch file
    tissue_domains.py             `tissue-domains init|dry-run|run|status|figures`: the resumable tissue-domain pipeline on a fit prep (sections, kit, peel or tree, coarse, thin, home) and its figures
    raster.py                     `raster show|crop|register`: raster PMTiles of a Sample (basemaps, model rasters); registration check
    qc.py                         `qc nuclear|artefact`: does a gene pile up on nuclei; is a gene ambient / chip-lawn RNA (unassessable without off-tissue molecules)
    draw.py                       `draw factors|genes|cells|hex|raster|molecules`: pixel-aligned PNG maps
                                  (plugin in _draw/: overlay, several layers in one picture over cartoagent/overlay.py)
    composition.py                `composition`: label mass, fraction and coverage per ROI and Layer
    crosstab.py                   `crosstab`: two Layers per ROI, log2(obs/exp) and punkst p-values
    pseudobulk.py                 `pseudobulk`: gene x label counts of one Layer within ROIs
    sc.py                         `sc mex`: cells x genes counts (10x MEX) and a cells table per Sample, from the molecules
    sankey.py                     `sankey`: label flows across several Layers within ROIs (the drawing is cartoagent-lite's sankey.py)
    spec.py                       `spec check|keys`: check a figure spec; list the options of a figure command that a spec may set
    figures.py                    `figures status|check|build|record|assemble|legends|label`: a Runbook's figures from figures.yaml;
                                  `figures add|remove|rename|verify|refresh|items`: display items
                                  (plugins in _figures/: compose, review, accept, collect)
    groups.py                     `groups draft|show`: label groups across Layers
    names.py                      `names show|approve|reject|check|export|merge|release`: a Runbook's Names tables and the Label release
    colors.py                     `colors`: colour tables (K name hex) for the labels of a Layer
    markers.py                    `markers`: marker genes per Factor (Catalog table or punkst de-chisq)
    de.py                         `de region|samples`: differential expression within each Factor (punkst; `de samples
                                  --method pois|nb` on hexagon units); plugins in _de/: cells (cell-level DE on a `sc mex`
                                  Cell matrix), genes (label-free gene DE between two regions)
    da.py                         `da samples`: differential abundance of every Factor between groups of Samples (Sample sheet);
                                  blocks, pairs, replicate ICC, --descriptive
    explained.py                  `explained`: how much of the gene changes between two regions or groups of Samples the label composition explains (cartoagent-lite's explained.py)
    samples.py                    `samples profile`: per-Sample marker levels, enriched genes, Sample similarity, XIST / Y-gene sex check
    compare_models.py             `compare-models`: correspondence between two Models (no p-values)
    models.py                     `models qc`: per-Model quality and what each step to a larger K buys; an accepted K with reasons, or None
    profile.py                    `profile axis` (label and gene profiles along an Axis, s x d bins, Zone ROIs), `profile distance` / `meta` (gene trends with the distance to a structure, across donors), `profile band` (depth and arc along a curved band), `profile axis-options` / `axis-pick` (choose an Axis through a factor mask); plugin in _profile/: edge (labels by the signed distance from the edge of a structure)
    marker_ceiling.py             `marker-ceiling`: upper bound on marker molecules in the matching class, one label per cell or bin
    hosts.py                      `hosts`: Factors hosting a Factor's signal (hexagons) or a gene's counts (pseudobulk)
    coloc.py                      `coloc` (formerly `coexp`, kept as an alias): label pairs within a radius per region against a spatial null, `--self` for a label's pairs with itself; `coloc calls`: calls and replication for one focus label, over the regions of one or several Samples (`plot coloc` in _plot/coloc.py, `plot neighbours` in _plot/neighbours.py)
    genes.py                      `genes count|score|enrich`: gene counts per Dataset, localization, surrogate markers, ROI enrichment
    genesets.py                   `genesets ora`: hypergeometric over-representation of a ranked gene table in local gene sets; `genesets fetch msigdb`: public MSigDB GMT downloads
    align.py                      `align search|apply`: rigid transform of a moving Sample onto a fixed one; move ROIs
    plot.py                       `plot composition|crosstab|markers|de|similarity|panel`: PDF + PNG figures
                                  (plugins in _plot/: dotplot, marker-shares, ceiling, da, profile, verdicts, presence, coloc, neighbours, table: a chart of any result table, drawn by cartoagent-lite's plots.py)
    report.py                     `report export|convert`: the Report of a Runbook with notebooks, the change-over from report.yaml; `report init|check|build`: a page from a report.yaml spec; `report image`: compact copies of images. All local self-contained HTML
    cartoscope.py                 `cartoscope url|stage|script|serve`: Launch URL, ROI upload set, Playwright scripts, loopback server
    bookmark.py                   `bookmark write|check|read|script`: Bookmark files from settings, checked against the analysis, read back; upload / download steps
    annotate.py                   `annotate <subcommand>`: name every Factor of a Layer jointly from its evidence
                                  (plugins in _annotate/: evidence, call, run, candidates, apply, verify, ingest,
                                  reference, markers-ref, packets, gate, view, status / round / stop, combine,
                                  subfactorize)
    _<group>/                     plugin packages of plot, roi, de, draw, annotate, notebook, figures, profile: one file per extra subcommand
skills/<name>/SKILL.md            skills for the agent (+ reference/, scripts/); linked into .claude/skills/,
                                  .agents/skills/ and .github/skills/ (scripts/link-skills.sh); the skills listed in
                                  scripts/shared-skills.txt (section-identification, cartoscope-bookmark, marker-dotplot,
                                  define-regions, find-datasets, spatial-maps and others) are copies of lite/skills/<name>/
                                  (scripts/build-skills.py) plus
                                  cartoagent's own reference/cartoagent.md
runbooks/<name>/                  Public Runbooks: common/<group>/ = the notebooks that are the analysis and their
                                  results; items/<name>/ = one display item each, with its notebook
                                  (docs/guides/notebooks.md, docs/guides/reproducible-display-items.md); cache/ and
                                  backups/ at any depth are untracked
private/                          left by versions before Workspaces held private work (ignored here); private work
                                  now lives in a Workspace, outside the checkout
docs/                             MkDocs sources; docs/hooks/ = generated pages; docs/adr/ = notes for maintainers (not on the site);
                                  docs/reference/params/ = example Parameter files (starting values, not shipped in the package)
extern/                           punkst, pmpoint, spatula (submodules); pmtiles/ (installer for go-pmtiles)
lite/                             cartoagent-lite (submodule): the Python code both packages share, loaded by
                                  cartoagent/lite.py (no second install), and the shared skills that
                                  scripts/build-skills.py copies into skills/
docker/                           entrypoint, smoke test, Lambda local test
scripts/                          setup.sh, build-tools.sh, link-skills.sh; refresh-annotate-goldens.py (rebuild
                                  tests/fixtures/annotate/goldens/ and llm/ from a cartloader checkout, $CARTOAGENT_CARTLOADER)
tests/                            pytest; tests/helpers/ = synthetic Catalogs and fake Extract frames for tests;
                                  tests/js/ = node unit tests of the browser modules (node 18+, run by tests/test_js.py);
                                  tests/fixtures/mex/ = a synthetic `sc mex` folder (5 Samples) for `de cells`
CONTEXT.md                        the glossary (also the docs Glossary page)
AGENTS.md                         rules for agents working in this repository, read by every coding agent
CLAUDE.md                         one line, `@AGENTS.md`: how Claude Code reads the same rules
PROVENANCE.tsv                    where ported code came from (earlier analysis code, cartloader)
Dockerfile  Makefile  mkdocs.yml  pyproject.toml
```

## Tracked or not

| Path | Tracked here? | Why |
|---|---|---|
| `private/` | no | an earlier version's nested private repository; private work now lives in Workspaces |
| `runbooks/*/common/`, `runbooks/*/items/` | yes | the notebooks, their run files, scripts and results; a display item's kept image, `item.json` and `rebuild.sh`. The `results/` of a large common group is left out (`runbook check` says which) |
| `runbooks/*/**/cache`, `runbooks/*/review/`, `runbooks/*/**/previews/`, `runbooks/*/backups/` | no | working files, logs and the newest rebuild of each item; copies made before a repair |
| `runbooks/*/results/` | no | only in a Runbook of the earlier layout: rebuilt by its `run.sh` |
| `cache/`, `.cache/`, `.venv/`, `site/` | no | per machine |
| `.playwright-mcp/` | no | Playwright scripts and ROI upload sets staged for one browser session |
| `extern/<tool>/build`, `bin/` | no (`ignore = dirty`) | built per machine |
| `extern/pmtiles/bin/` | no | downloaded per machine |
| `.claude/skills/`, `.agents/skills/`, `.github/skills/` | yes (relative symlinks) | each coding agent finds the skills where it looks, from a fresh clone |
| `.claude/settings.local.json` | no | per machine |
| `.mcp.json` | no | the browser tool settings of one machine |
| `lite/` | yes (a submodule: the commit is recorded here) | cartoagent cannot run without it; `git submodule update --init lite` fetches it |

## Where ported code came from

`PROVENANCE.tsv` lists each file ported from earlier analysis code (not distributed) or from cartloader, with the source
path and commit and how it was changed.

## Licences

cartoagent's own code is under the MIT licence. The submodules and the tools it downloads keep their own licences:
punkst is CC BY-NC 4.0 (non-commercial use only), pmpoint and spatula are Apache-2.0, go-pmtiles is BSD-3-Clause,
and cartoagent-lite (`lite/`) is MIT. `THIRD_PARTY_NOTICES.md` in the repository lists them with their notices.
