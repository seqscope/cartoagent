# Compare models: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent compare-models`, `plot similarity` and `colors match` on a compare-models table run the same calculation
as the lite scripts (`compare_models.py`, `match_colors.py`): the same tables for the same models and settings, and
with `--spatial` the same sums over the molecules. They add what cartoagent has: Aliases of the Runbook, Samples of
a Multi-sample dataset, Records, Figure specs, scipy's matching and row order (the heatmap's row order can differ
from the lite script's; the pairs are the same unless two similarities tie), and for `--spatial` models of two
Datasets joined on their molecules, the fic Route and punkst's p-values (`--pvalue`). In `SKILL.md`, "agreement in
space" is
`compare-models --spatial`, "choosing K" is `models qc`, "serial sections" is `align`, and "colour model B like
model A" is `colors match`.

**Scope in full.** Find correspondences between factor models with cartoagent `compare-models`: different K on one
Sample (the vetted K against every other published K), a single-Sample fit vs a joint fit, models of different
Datasets or platforms, serial sections put in one frame (`align`), and programs vs external labels. Gene-profile
similarity with one-to-one (Hungarian) matching, spatial co-occurrence when both models decode the same molecules
(`--spatial`), heatmaps (`plot similarity`), colours carried across models (`colors match`). Explains matched /
weak / unmatched, margins, many-to-one refinements, empty factors. Choosing K with `models qc` and its step rule.
Use for "do these models find the same programs", "match factors across Models / Datasets / platforms", "which
coarse factor becomes which fine factors", "is program X reproduced in Dataset Y", "serial section", "compare
models", "similarity heatmap", "which K", "choose K", "is a larger K better".

Factor ids are Model-specific: K of one Model has nothing to do with K of another, even on the same tissue. Programs
are matched by evidence (gene profiles, spatial co-occurrence, markers). `compare-models` is descriptive: no
p-values. Reading the tables in detail: [cartoagent/reading-matches.md](cartoagent/reading-matches.md).
`<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell
variables); a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a
Runbook of the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## Choose the evidence

| Situation | Command |
|---|---|
| two models of **one Sample** (e.g. K=24 vs K=48) | `compare-models -d <ds> [-s <sample>] --models <A>,<B> --spatial` with `-r <roi>` or `--bbox ...` |
| same tissue, **two Datasets** (a single-Sample fit vs a Multi-sample joint fit) | `compare-models --a <ds1>:<A> --b <ds2>:<sample>:<B> [--spatial --bbox ...]` (spatial works when the molecules join, `--min-join` 0.9) |
| **different Datasets / platforms / patients** | `compare-models --a <ds1>[:<s1>]:<A> --b <ds2>[:<s2>]:<B> --genes panel` (gene profiles only) |
| programs vs an **external** layer (projected scRNA) | `compare-models -d <ds> -s <sample> --models <model>,<external> --genes panel --spatial --bbox ...`; lead with the spatial columns |
| several models (Layers) of **one Sample compared in regions**: dot plots of marker genes by label: skill `marker-dotplot`; crosstabs, Sankey flows, composition; a cell layer vs programs: skill `compare-annotations` (`crosstab`, `sankey`) |
| **which K** among the published Models of one Dataset | `models qc <ds> [-s <sample>\|--sample all] --params <pf> -o <out>.kqc`; add `--cells -r <roi>` for the step rule on segmented cells |
| the **vetted K against every other published K** (after `annotate evidence --vet`) | one `compare-models -d <ds> --models <vetted>,<other> --transform sqrt` per other K (section "The vetted K against every other K") |
| **serial sections** of one tissue in two Samples or Datasets (often two platforms) | gene profiles with `--genes panel`; the spatial side through `align search` / `align apply` (section "Serial sections") |

**Model level vs per Sample.** A model of a Multi-sample dataset is fitted jointly: one matrix for every Sample, so
`<ds>:<S1>:<model>` vs `<ds>:<S2>:<model>` compares a matrix with itself. Compare Samples of one Model through
their decodes instead: per-Sample published DE (`markers --published sample` in each Sample), composition, and
`de samples` (skill `compare-conditions`). A model fitted per Sample needs `:<sample>` (exit 3 lists them).

## Run

```bash
cartoagent compare-models -d <ds> --models <A>,<B> --spatial --bbox <x0>,<y0>,<x1>,<y1> -o <out>.AvB
cartoagent compare-models --a <ds1>:<A> --b <ds2>:<sample>:<B> --genes panel -o <out>.xds
cartoagent plot similarity <out>.AvB.compare-models.tsv --value spatial_frac_of_a -o <out>.AvB.spatial
cartoagent colors match <out>.AvB.compare-models.tsv -o <out>.colors/B_by_A     # colour B by its match in A
```
- `--spatial` extracts both decodes: restrict it to an ROI or `--bbox` (a ~2 mm box takes ~20 s; a whole Sample
  is a large extract).
- **Genes:** `shared` (default, both matrices), `panel` (also on both spatial panels: use across platforms and
  for scRNA-based matrices), or a gene-list file. Report `n_genes`.
- **Stability:** rerun with one alternative `--transform` (`clr` or `enrich`) or `--metric`; report whether
  the matches hold. With `--spatial` prefer the setting with the higher spatial agreement (logged) and report both.

## Read the matching

- `status`: `matched` (Hungarian pair ≥ `--min-similarity`, 0.5), `weak` (forced by one-to-one: **not a
  correspondence**), `unmatched_a/_b` (left over from the larger model).
- Confident = `mutual_best` with a clear `margin` over `second_sim`. A **negative margin** means the Hungarian
  pair is not A's best: A's best is `second_b` (many-to-one). Report ambiguous pairs with their top two.
- **Many-to-one** happens at different and at equal K: read rows (A → B) and columns (B → A) of
  `compare-models.tsv`, not only the pairs. `--value spatial_frac_of_a` shows how a coarse program splits.
- **Spatial:** `spatial_agrees` = the gene match is also the spatial best partner; the log gives the agreement
  rate (pairs and share of A's mass). Gene-high + spatial-low = same genes, different places; both low = a
  program only one model has.
- **Empty factors** (`empty_factor`, logged; no decoded mass in the region) pair by force: drop them before
  counting. Gene-only runs do not flag them; near-uniform profiles pair at similarity ≈ 1 and inflate counts.
- **Names:** both sides' names are AI-generated (DRAFT) and can be wrong in the same way across Models; describe matches by
  `top_genes_a/b` and `shared_top_genes`, not by names.

## Confirm and show

Check top genes on both sides (`markers -k K` in each model); show side-by-side maps of a shared frame with the
matched colours (`draw factors --colors <B>:<out>.colors/B_by_A.colors.tsv`, skill `spatial-maps`); heatmaps:
`--value similarity` boxes one-to-one pairs, `--value spatial_frac_of_a` boxes each row's spatial best.

## Which K (`models qc`)

Say the rule of thumb first (`SKILL.md`, *Which K*): prefer the larger K and check its near-empty Factors. In
`<out>.kqc.models.tsv` they are the column `tiny` (per Factor: `tiny` in `<out>.kqc.factors.tsv`); `incoherent` is
"scattered", `twins` the near-duplicate pairs, and `noise` counts the Factors that are tiny, incoherent or, with
`--artefact`, artefact-dominated. The 6-NN coherence, the noise layers, the near-duplicate pairs and the two K rules
are the ones the lite script `k_report.py` reports (cartoagent-lite's `ksuggest.py`; one implementation): the same
numbers for the same Models and values. `models qc` adds seed stability (`--seed-groups`), artefact genes, block
maps, the screen, the step rule on cells, the Parameter file and the Record.

`models qc` reads every factor Model of one hexagon width (exit 3 lists the widths when there are several). Per
Model it reports coherence (block and 6-NN), noise layers, near-duplicate factor pairs, xk (best sqrt gene-profile cosine to the
neighbouring K: a cross-K stability proxy, not refit recovery) and best r against the neighbouring K on the same
hexagons, and two K rules: the region rule (K_low: coherence, near-duplicate pairs; the K for tissue regions) and the
programs rule (K_fine: coherence only, looser tolerance; the K for programs). Without `--cells` the accepted K is
the programs rule's pick; report the region rule's pick beside it. With `--cells` (one molecule Extract with every
decode Layer and the cell ids; sample tiles with `-r` or `--bbox` and lower `--min-cells` for a small region) each
step to a larger K is judged on cells: a Factor that splits into SEPARATE cells is a real gain; one that splits the
SAME cells is a sub-state. The K rules do not gate the step rule; `--gate-k-rule` makes the programs rule a gate,
only when the user asks for it. Report the accepted K with its rule and reasons, the `not_measured` list (seed
stability is not measured with one fit per Model, the artefact check without `--artefact`) and the 27-setting
sensitivity.

The step rule, in the order to report it. The walk starts at the smallest K and judges each larger K against the
last accepted one. In each step every substantial Factor of the smaller K is KEPT (one child takes most of it),
SPLIT, DISSOLVED (into non-substantial Factors) or SCATTERED; each extra child of a split covers SEPARATE cells (a
new population: a real gain), the SAME cells (the parent's molecules divided: a sub-state, no gain) or PARTLY
separate ones. The larger K is accepted only when its real gain (new substantial Factors plus separate-cell
children) reaches `--min-gain` and is at least the number of same-cell partitions, the lost substantial mass stays
under `--max-lost` and every Sample keeps enough molecules on substantial Factors (`--max-ghost`). A rejected K
does not end the walk: the next K is judged against the last accepted one. `<out>.kqc.steps.tsv` has one row per
pair of Models (smaller K first) with the fates and split classes; the steps the walk took also carry `real_gain`,
`accepted` and `why_not` (`<out>.kqc.splits.tsv` lists each split child with its mixing index). Quote these, not
only the accepted K. A step judged on a sampled region (`-r`, `--bbox`) speaks for that region: say which. The thresholds have no
default: the first run exits 4 and names every missing one. Start the Runbook's
Parameter file from the repository's example of the carto-ops starting values (`cartoagent params init --from
docs/reference/params/models_qc.example.yaml -o <runbook>/params/models_qc.yaml`), tell the user they were set on
other datasets, record any value the user changes there (module `models_qc`), and pass it with `--params`. The user
chooses K.

## The vetted K against every other K

`annotate evidence --vet` already gives each Factor, for every other factor Model fitted on the same hexagon width,
its best match (`xk_<model>`, the partner in `xk_<model>_match`) and the runner-up (`xk_<model>_second`) in
`vetting.tsv`; `xk_min` is the lowest of those best matches. Read those columns first. When a Dataset publishes
several K, look at each other K in full before calling a Factor unstable:

```bash
cartoagent compare-models -d <ds> --models <vetted>,<other K> --transform sqrt -o <out>.xk.<other K>   # once per other K
```
- `--transform sqrt` with the default cosine is the same measure as xk (cosine of sqrt P(gene|factor)). List the
  other Models with `cartoagent info <ds>`; compare only Models fitted on the same hexagon width, as xk does.
- Per vetted Factor read its best partner and the runner-up in `<out>.xk.<other K>.compare-models.tsv`: its rows
  with `rank_in_a` 1 and 2 (`K_b`, `similarity`; margin = the difference). These are unconstrained best matches,
  the same numbers as the `xk_<model>`, `_match` and `_second` columns of `vetting.tsv`. Do not take them from
  `matched.tsv`: it holds the one-to-one (Hungarian) pairs, so when several fine Factors share one coarse best
  match only one of them gets it there, and the others show a worse partner that makes a merge look like
  instability. Use `matched.tsv` only for the one-to-one view (`status`, its margin). A low match at one K and a
  clean match at another is a K-specific split or merge, not instability.
- The reverse view: count, per Factor of the other K, the vetted Factors whose best match it is (rows of
  `compare-models.tsv` with `rank_in_a` 1). A coarse Factor that takes several fine ones is a merge, not
  instability; several coarse Factors feeding one fine Factor is a refinement.
- Report the table per vetted Factor across all other K, with the transform and `n_genes`. These are descriptive
  similarities: they inform the Verdict, never set it.

## Serial sections (two Samples of one tissue)

Two Samples cut from one block (serial sections, often on two platforms) share no molecules, so `--spatial` cannot
join them. Compare gene profiles across them with `--genes panel`, and put the Samples in one frame to compare where
the matched programs lie:

```bash
cartoagent align search --fixed <ds1>[:<s1>] --moving <ds2>[:<s2>] [-l <layer> --moving-layer <layer2> --groups <g>.tsv] -o <out>.align
cartoagent align apply <out>.align.rigid.json -r <roi in moving frame>.geojson -o <roi>.in_fixed.geojson   # --inverse: fixed -> moving
cartoagent draw factors -d <ds2> [-s <s2>] -m <model2> --rigid <out>.align.rigid.json --bbox <fixed box> -o <out>.moving_in_fixed
```
- Look at `<out>.align.overlay.png` and the runner-up margins in `<out>.align.rigid.json` before using the transform;
  a small margin means the angle or mirror is not pinned down. Show the overlay to the user and ask before relying
  on it. Scale is checked, never applied.
- `--groups` (a groups file mapping both Samples' labels to shared groups, skill `compare-annotations`) gives the
  search more than the tissue outline; without it only the tissue mask is matched.
- Then compare per region: the same structure as an ROI in each Sample (one drawn, one moved with `align apply`),
  `composition` of each Model in its own Sample, and the matched colours (`colors match` on the gene-profile
  table) on both maps. Serial sections are neighbouring cuts, not the same cells: say "the same structure in the
  next section", never "the same cells".

## Ask the user when

- The goal is unclear: a 1:1 correspondence, the refinement hierarchy, or presence of one program.
- `n_genes` is small, or matches change with `--transform`/`--metric`: show both, don't pick silently.
- A match would rename a program (names stay DRAFT; skill `characterize-programs`).

## Pitfalls

- Platforms: binned platforms carry UMI counts (`count` > 1), imaging platforms one molecule each; never compare
  raw factor abundances across platforms as if calibrated; compare ranks and shares within each Sample.
- External labels: check what the source is (a developmental atlas label on adult tissue is a red flag).
