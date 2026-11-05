# Tree regions (the tree route)

With `regions: tree` (`tissue-domains init --regions tree`, or `run --regions tree`), the Tissue regions come from a
tree instead of the peel. The coarse, thin and home stages after it are the same code; only the region map differs.
Use the tree when the peel is too slow for the Sample, when the user wants to choose how many Tissue classes to
resolve, or to compare the two routes (see "Comparing the peel and the tree" in [pipeline.md](pipeline.md)).

## Steps

1. **Consensus.** The domain model's seed fits are joined onto the prep's hex rows. Each seed's factors are matched
   to seed 1's (Hungarian assignment on the cosine of their gene profiles); the consensus is the mean of the aligned
   posteriors. Every match's profile cosine and posterior r are recorded; factors under `tree_regions.align_min` are
   logged and a seed whose median is under `align_refuse` is refused (usually seeds given in another order, or a
   model from another fit). With one seed the consensus is that seed and seed agreement is "not measured".
2. **Technical factors.** A seed factor is dropped from the consensus when enough of its top genes match the
   technical-gene pattern or list (`tech_genes`, `tech_extra`, `tech_top`, `tech_min_hits`) AND one Tissue section
   holds most of its usage, concentrated there (`tech_section_share`, `tech_section_enrich`). A factor used evenly by
   two sections is kept. Without technical gene names the detector is UNMEASURED: nothing is excluded and the report
   says so, never "none found". The gene names are platform- and species-specific: ask the user.
3. **In-tissue rows**: molecules at or above `peel.dense_frac` of the row's section mean.
4. **Tree.** Per Tissue section, a connectivity-constrained Ward tree on the consensus, merging only neighbouring
   clusters. Sections with fewer than `min_section_rows` in-tissue rows get no tree and are listed.
5. **λ path.** Cost-complexity pruning on the grid `lams_logspace` (µm² × squared Hellinger per region): one region
   map per λ, nested across λ.
6. **Harmonize.** At each λ, regions of at least `min_region_um2` are grouped into slide-wide classes by the kit's gap
   rule, searched within each section and across sections; the higher cut wins and `lambda_path.tsv` records which
   rule set it (`rule`), both cuts and both band counts. More than `maxreg` regions, or no clean cut: no classes at
   that λ.
7. **Choose λ.**
   - `--lam auto --min-classes N`: the coarsest λ with a clean cut and at least N classes. N has no default: it is the
     number of Tissue classes the Sample should resolve, and a Sample with fewer tissues needs a lower value. Ask the
     user.
   - `--target-classes N`: the clean-cut λ whose class count is nearest N on a log scale, searched on the coarse
     branch only. Grid steps are coarse, so the count lands near N, not on it.
   - `--lam N`: a value on the grid, as `lambda_path.tsv` lists it. A fixed λ without a clean cut is NO-CLEAN-CUT.
   When no λ reaches `--min-classes` the run exits 3 with the clean-cut λ values as choices.

## Read before anything downstream

`<dir>/tree/tree_report.json`: the outcome (`chosen`, `NO-CLEAN-CUT`, `needs-choice`), the chosen λ and which rule set
its cut, the excluded technical factors and every candidate's per-section usage, the seed alignment with each match's
cosine and r, the skipped sections, and every Parameter value with its origin. `lambda_path.tsv`: what every λ gives
(regions, kept regions, cut, classes, status). Region files are written for the chosen λ and its two grid neighbours;
the finer neighbour is the tree's noise floor when comparing routes.

## Known behaviour

- A tree class under the kit's area floor makes no Large program domain: a fine λ can give more classes than coarse
  domains. Compare the class count in `tree_report.json` with the coarse stage's `coarse_domains.tsv`.
- The tree stage's key covers its options and Parameter values, so a changed option stales it and every stage after.
- File names carry λ with no decimals (`tree_<lam>_rows.npz`); find files by that tag, not by matching the TSV's
  six-digit value.

## What the tree does not establish

- That a class is a tissue: classes are regions harmonized across sections at a profile-similarity cut. A person names
  them, from their composition.
- That one route is right: agreement above both noise floors says the routes find the same partition; agreement under
  them says nothing about which is better.
