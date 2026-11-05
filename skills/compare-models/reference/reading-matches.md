# Reading `cartoagent compare-models` outputs

## Files (next to `--out`)

| File | What |
|---|---|
| `<out>.compare-models.tsv` | every (A, B) pair: `similarity rank_in_a rank_in_b mutual_best n_genes metric transform`; with `--spatial` also `spatial_joint spatial_frac_of_a spatial_frac_of_b spatial_log2oe spatial_mass_a/_b` |
| `<out>.compare-models.matched.tsv` | one row per A factor (and leftover B): `status K_a K_b similarity mutual_best second_b second_sim margin top_genes_a top_genes_b shared_top_genes`; with `--spatial` also `spatial_best_b spatial_best_frac_of_a spatial_agrees empty_factor` |
| `<out>.spatial.crosstab.tsv` | with `--spatial`: the joint-mass crosstab of the two decodes (as `cartoagent crosstab`; `--pvalue` adds punkst prob-dot) |
| `<out>.similarity.{pdf,png}` | heatmap (redraw with `plot similarity`) |

## Columns that decide a call

- `similarity`: cosine (default) of the two per-factor gene distributions on the compared genes.
- `margin` = `similarity` − `second_sim`, where `second_b`/`second_sim` is A's best B other than the Hungarian
  partner. Positive and large: a clean 1:1. Near 0: ambiguous, report both. Negative: the Hungarian assignment
  gave A a worse partner because its best B was taken: A really maps to `second_b` (many-to-one).
- `spatial_frac_of_a`: share of A's decoded mass on the same molecules labelled B; `spatial_best_b` the B that
  holds most of it; `spatial_agrees` whether that is also the gene-profile match.

## Verdicts

| Evidence | Say |
|---|---|
| `matched`, mutual best, margin ≥ ~0.2, `spatial_agrees` | same program |
| `matched`, small or negative margin | A ≈ `K_b` or `second_b`; list both with similarities |
| `weak` | no counterpart at this threshold (the pair is forced); check `second_b` before calling it unmatched |
| high gene similarity, low spatial share | same genes, different places (often a generic or background program absorbing mass) |
| low gene similarity, high spatial share | different profiles on the same molecules (one model mixes, or platform effects) |
| `empty_factor=True` | the factor has no mass in the region: not a correspondence; drop it from counts |
| unmatched | Model-specific, platform-specific or a mixture: say which, with markers and a map |

## Refinement trees (different K)

Rows of `compare-models.tsv` with `--value spatial_frac_of_a` show how each coarse program splits into fine
ones; columns (`spatial_frac_of_b`) show which coarse programs feed a fine one. A fine program whose best coarse
partner holds < 25% of it has no counterpart in the coarse Model.

## Cross-K table for vetted Factors

One `--transform sqrt` run per other published K gives, per vetted Factor and other K: the best partner and its
similarity (the xk of that K), the runner-up and the margin, and the fan-in of the partner (how many vetted Factors
have it as their best match: the `rank_in_a` 1 rows of `compare-models.tsv` per `K_b`). Take the best partner and
the runner-up from `compare-models.tsv` (rows with `rank_in_a` 1 and 2), not from `matched.tsv`: the matched table
is one-to-one, so in a merge only one fine Factor keeps the shared coarse partner there. The `rank_in_a` rows equal
the `xk_<model>`, `xk_<model>_match` and `xk_<model>_second` columns of `vetting.tsv`.

| Pattern across the other K | Say |
|---|---|
| clean match (mutual best, clear margin) at every K | stable across K |
| low match at a coarser K, partner fan-in > 1 | merged at the coarser K, not unstable |
| low match at a finer K, the Factor's mass split over two or more fine Factors (`spatial_frac_of_a` when both decode the same molecules) | refined at the finer K |
| low match at every K, and no clear partner anywhere | a Model-specific Factor: read it with the neighbour and territory columns of the vetting before any Verdict |

`xk_min` alone hides which of these holds; the table shows it. None of it is a test.

## Sanity checks

- `n_genes`: small targeted panels (a few hundred genes) make every similarity rest on those genes.
- Uniformly high similarities (e.g. `--transform enrich` giving 0.7–0.9 everywhere) do not discriminate: check
  the spread and prefer `none` or `clr`.
- Near-empty factors with near-uniform profiles pair with each other at ≈ 1.0 in gene-only runs; drop them by
  mass (composition or crosstab marginals) before counting matches.
- A comparison of one Multi-sample dataset's joint model across its Samples returns similarity 1.000 for every
  pair: it is the same matrix. Compare those Samples through their decodes instead.
