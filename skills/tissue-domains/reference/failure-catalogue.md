# Failure catalogue

Read the message first: most refusals name the file, the stage or the `module.key` involved. Never delete a stage
directory, move a kit aside or change a value without the user's word.

## Full route (`tissue-domains`)

| Symptom | Cause | Action |
|---|---|---|
| exit 4 naming `<module>.<key>` | a gate value is in neither a flag nor the Parameter files | ask the user where it comes from; `params init --from` copies values as INHERITED; never invent one |
| `dry-run` lists several problems | config, prep or fit files missing or inconsistent | fix them all, rerun `dry-run`; never run past an ERROR |
| `measured pitch ... off by > 25 %` | wrong `lattice_um` or `units_per_um` (an expansion assay without its Expansion factor) | fix the units; a pitch too small links nothing and ends as a false NO-CLEAN-CUT |
| zero domains at the kit's floor | wrong units (floor too large), or a pilot cropped by rows | fix the units; crop pilots spatially (an ROI), never by row count |
| `kit ... NO-CLEAN-CUT`, the run stops after the kit | too few domains in the gap rule's band even after floor descent, or no gap large enough | a completed result: report it with the gap lines of `kit_report.txt`; never set a cut |
| exit 3, `descended-kit` | the kit cut at a lower floor | show `kit_report.txt`, `class_sections.tsv`, `class_seed_ari.tsv`; `--proceed-descended` only on the user's ruling |
| `kit: ... built under the single-floor rule` / `... under floor descent` | the kit was built under the other `floor_descent` setting | rebuild the kit under the current rule, or set `floor_descent` to match it, on the user's word |
| exit 3, `sections-review` | detection found several Tissue sections | look at `sections/review.png`; accept, pin a file, or set `"none"` with the user |
| `sections file ...: N ids for M hex rows` | the sections file is not in `prep/hex.txt` row order or length | rebuild it by joining on hexagon centres |
| `gene index ... >= F` in the kit | the features file is a training subset | keep the prep's own feature file; put the subset in `fit_features` |
| `rows without a result` / `have no result row` | a seed fit came from another hex file | refit the seed on this prep |
| `rows have no hex row within pitch / 4`, low mapping share | the fine fit and the prep are on different lattices or frames | one prep for every fit |
| `Spearman(theta mass, beta column mass) ... < ...` | the fine results and model come from different fits | point `fine` at one fit; a projected theta turns the check off by itself |
| `results rows left over after the hex file ended` (or two hex rows `both lie within` one results row) in the census | the fine results are not in hex-file order, or come from another hex file | the fine fit must come from this prep |
| `... molecules have no theta row, more than home_check.untheta_mass_max` | the fit dropped many non-trivial hexagons (the bar is a Parameter-file value) | check the fit's filters before trusting any label; never raise the bar to pass |
| exit 3, STALE | a config entry, Parameter value or input file a stage reads changed, or an upstream stage was rebuilt | show the user which stage; `--remove-stale` on their word |
| exit 3, DAMAGED | a file the stage wrote was deleted, truncated or rewritten (a scratch purge, a partial copy) | restore the files byte for byte, or remove the stage on the user's word |
| exit 3, `UNFINISHED build from a different config` | a job died mid-stage and the config changed since | remove that stage on the user's word; resuming would reuse fits made under the old config |
| `peel drawN ... is STALE` | one draw was built under another config | remove that draw on the user's word and rerun it; the draw of record waits for both |
| `--draw applies to the peel` | `--draw` on the tree route | run without it |
| `calibration`: UNDERPOWERED | no controls file, or too few positive controls supported | expected on a new Dataset: report every label as descriptive |
| `calibration`: MISCALIBRATED | a negative or known-noise control was supported, or a positive control had no evidence | report it; do not rely on the kept programs until the user rules |
| punkst not found | the residue fits need punkst | `cartoagent doctor`; build the tools (Building the tools Guide) |

## Tree route

| Symptom | Cause | Action |
|---|---|---|
| exit 3, clean cuts never reach `--min-classes` | the Sample holds fewer separable tissues than asked | show `lambda_path.tsv`; lower `--min-classes` only with the user's reason, or pick a grid λ |
| `too many regions (N)` at a fine λ | more regions than `tree_regions.maxreg` | expected at the fine end of the grid; the chosen λ must not be such a row |
| `no clean cut` at every λ | too few regions reach the band, or no admissible gap | NO-CLEAN-CUT: a completed result |
| a seed refused: its factors do not match seed 1's | seeds and models in another order, or a model from another fit | give the seeds in order; read `seed_alignment` in `tree_report.json` |
| a technical factor survives | the pattern does not match the platform's gene names, or its usage is spread over the sections | give the technical genes for this platform; read `technical_candidates` |

## Quick route (`domains`)

| Symptom | Cause | Action |
|---|---|---|
| `domains tree` exits 4 on the anchor check | the replayed cut does not reproduce every domain's class | report it; rerun the partition before building on its tree |
| `domains compose` refuses: a polygon part is lost | the frontier or simplification would drop a part | lower the simplification (`--max-kb` higher, still under 400) or expand fewer groups |
| duplicate ROI titles | two labels map to one title | fix the labels file; CartoScope keys ROIs by title |
| a payload over 400 KB | too many vertices for one Bookmark item | `compose --max-kb 300`, or split the set over several Bookmarks with the user |
| most hexagons unassigned | the floor is too high for this Sample's structures, or the Model too fine | show the sub-floor table and the map; change values with the user, never to hit a coverage number |
