# Four external tools, punkst first

cartoagent drives four external tools: punkst, pmpoint and spatula (git submodules under `extern/`) and go-pmtiles
(a release binary downloaded per machine). When more than one can do a job the priority is punkst > spatula > pmpoint.
pmpoint stays because punkst cannot yet replace `export-polygon` for cell boundaries (see below; hexagons are read in Python since 2026-11-30, ADR 0022, and with pmpoint only when a hexagon file stores no centres); spatula stays for
steps such as `pseudobulk-from-decode` that run on files downloaded first; go-pmtiles stays because punkst does not
read raster PMTiles (DAPI, H&E basemaps).

Statistical tests come from punkst whenever punkst can do them: it is faster and often more accurate than a Python
re-implementation (its conditional DE, for example, corrects for inflation). A test punkst lacks may be implemented in
Python, kept in one place, and, when it has good use cases, proposed to the punkst developers so it can
move upstream; the exact hypergeometric gene-set tail and the Poisson count tail ported from earlier analysis code are the first
such tests.

**Where a test written in Python lives** (amended 2026-12-02). A statistical test comes from punkst when punkst has
it. A test written in Python lives in one file: cartoagent-lite's (`lite/cartoagent_lite/stat_tests.py`) when both
packages need it, else `cartoagent/stats.py`. Until then every Python test was in `cartoagent/stats.py`; the
lite scripts that compare the Samples of a Multi-sample dataset need the same tests as `da samples`, and lite
cannot import cartoagent (ADR 0022). `stat_tests.py` needs numpy only (lite's new code uses no scipy) and holds
`bh`, `bh_from_log10p`, `perm_ranksum`, `icc_oneway` and, since the same day, `poisson_trend_score` and
`empirical_p` (the normal tail is computed without scipy; a p far in the tail can differ in its last printed
digit); `cartoagent/stats.py` hands them on under the same
names, so results are the same to the last digit, and keeps the tests that only cartoagent runs (the ones that
need scipy among them). The module docstring of `cartoagent/stats.py` lists every test, its callers and its
upstream status; `tests/test_stats.py` and `lite/tests/test_stat_tests.py` test each one.

## Consequences

- The Docker image builds three C++ tools and downloads one binary.
- A pmpoint or spatula use, or a Python test, is a candidate for removal once punkst gains the equivalent.
- The Python tests reached through `cartoagent/stats.py` are: Benjamini-Hochberg (`bh`, `bh_from_log10p`; in
  cartoagent-lite's `stat_tests.py`, as are `perm_ranksum` and `icc_oneway` below), the hypergeometric
  and Poisson count tails (`hypergeom_tail`, `poisson_tail`), the single-cell Wilcoxon rank-sum test with Seurat
  parity (`wilcox_sparse`), the region tests (`pooled_binomial`, `quasi_poisson_block`), the Sample-level tests
  (`perm_ranksum`, `icc_oneway`), the gradient test (`poisson_trend_score`, with `quasi_poisson_scale`) and the
  meta-analysis (`fixed_effect`, `dersimonian_laird`, `heterogeneity`) and the empirical permutation p
  (`empirical_p`). Candidates for punkst: `hypergeom_tail`, `poisson_tail`, `wilcox_sparse`, `pooled_binomial`,
  `quasi_poisson_block`, `quasi_poisson_scale` and `poisson_trend_score`. One exception: the home check's Monte Carlo
  random-core null (`tissue/home.py` `v1_null`, `small_core_chance`) draws from arrays only the home check builds and
  stays beside them (named in the stats.py docstring). No other module of either package implements a statistical
  test (cartoagent-lite's home check calls `stat_tests.bh`; its exact hypergeometric tail is `catalog.hyper_tail`,
  which `stats.hypergeom_tail` calls).
- For the punkst developers (found while porting `de genes` and `de samples --method pois|nb`, punkst 0294f8d):
  `conditional-de-region-pixel` / `multi-conditional-de-pixel` accumulate a union-of-factors statistic over grid
  units (`statUnion`) but never write it; written as one row per gene it would be a label-free region test with
  robust standard errors, and `de genes` would wrap it instead of `quasi_poisson_block`. `multi-conditional-de-pois`
  names auto-pairwise contrasts `<A>v<B>` in the code while its docs say `<A>_vs_<B>` (cartoagent accepts both).
- Polygons move to `punkst export-pmtiles --polygon` once it can replace `pmpoint export-polygon` on Catalog files
  (decided 2026-11-04). Tried that day on the bull2024 Catalog: it read the cell boundaries PMTiles from S3, but it
  ignored `--extract-region-geojson` and the bounding-box filters in polygon mode and exported the whole Sample
  (30,802 cells in 18 s, where an ROI needs a few hundred); it asked for `--tile-size` whenever a region file was
  given; and it stopped on the hexagon PMTiles with "inconsistent polygon schema across PMTiles tiles". These go
  to the punkst developers.
