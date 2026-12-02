"""Sample-level analyses of a Multi-sample dataset: one Sample is one observation.

Used by `cartoagent da samples` (abundance shift of every Factor between groups of Samples, replicate-aware) and
`cartoagent samples profile` (whole-Sample marker profiles, similarity and a sex check). The functions are
cartoagent-lite's (cartoagent_lite/samples.py; docs/adr/0022-cartoagent-lite-is-the-base.md): its script
`samples.py` and these commands compute the same tables. They are pure (tables in, tables out); the commands open
the Catalogs. The statistical tests themselves (the rank-sum permutation p, Benjamini-Hochberg q and the one-way
ICC) are cartoagent-lite's `stat_tests.py`, which `cartoagent/stats.py` hands on
(docs/adr/0002-four-tools-punkst-first.md).

Abundance shift (ported from carto-ops-custom scripts/ms_condition_shift.py and the descriptive
skills/compare-conditions/scripts/composition_shift.py of miniagent):

- a Sample's share of Factor K is its mass in K over its total mass (pixel pseudobulk `post`, or a composition
  table's fraction);
- per group: n Samples, mean and median share (in %);
- per contrast A_vs_B (every pair of groups in --order, and each group against the rest when there are three or
  more groups): log2 fold of the medians, log2((median_B + 1e-5) / (median_A + 1e-5)), so > 0 means higher in B
  (the direction convention of punkst and `de`); a two-sided rank-sum permutation p (stats.perm_ranksum) and a BH
  q over the Factors of that contrast (stats.bh);
- spatial blocks (block_shares): the same test over square blocks of hexagons of the Tissue sections instead of
  over Samples. Blocks are regions of the same sections, not replicates: the test then says a difference is
  consistent across the tissue, not that it generalises beyond these Samples ('within-section');
- the pattern of each Factor along the group order (pattern);
- paired Samples (paired_folds): the per-pair log2 fold for pairs that share a field value (a donor);
- replicates (replicate_table, from carto-ops-custom scripts/ms_replicates.py): the ICC of the log10 share by
  unit (donor), optionally on residuals of a composition covariate, and a class per Factor.

Profiles (ported from carto-ops-custom scripts/ms_bulk_markers.py): a Sample's bulk is its gene totals, either
the pixel pseudobulk summed over Factors or the raw panel counts (genes_bin_counts.json).
"""

from cartoagent import lite as _lite

_S = _lite.load("samples", needs=("abundance_shift", "replicate_table", "sex_table_raw", "shares_long",
                                  "draw_strips"))

PSEUDO, LOG_PSEUDO, FOLD_PSEUDO_PCT, COV_CLIP, REST = _S.PSEUDO, _S.LOG_PSEUDO, _S.FOLD_PSEUDO_PCT, _S.COV_CLIP, _S.REST
DEFAULT_MARKERS, SEX_F, SEX_Y = _S.DEFAULT_MARKERS, _S.SEX_F, _S.SEX_Y

shares_from_profile = _S.shares_from_profile
share_matrix = _S.share_matrix
shares_from_composition = _S.shares_from_composition
block_shares = _S.block_shares
contrasts = _S.contrasts
contrast_name = _S.contrast_name
contrast_mask = _S.contrast_mask
min_design_p = _S.min_design_p
unreplicated = _S.unreplicated
log2_fold = _S.log2_fold
abundance_shift = _S.abundance_shift
patterns = _S.patterns
find_pairs = _S.find_pairs
paired_folds = _S.paired_folds
add_pair_summary = _S.add_pair_summary
shares_long = _S.shares_long
summarize = _S.summarize
covariate_logit = _S.covariate_logit
replicate_table = _S.replicate_table
bulk_matrix = _S.bulk_matrix
per10k = _S.per10k
match_genes = _S.match_genes
markers_table = _S.markers_table
enriched_table = _S.enriched_table
similarity = _S.similarity
pooled_raw = _S.pooled_raw
sex_table_raw = _S.sex_table_raw
sex_table_pseudobulk = _S.sex_table_pseudobulk
_sex_genes = _S._sex_genes
_upper_half_median = _S._upper_half_median
