# Inference levels

One factor Model of a Dataset reaches you at five levels. Each level is a different object, computed differently, and
each supports a different kind of claim. A claim about tissue (a domain, a thin structure, where a program is at home,
how coherent it is) rests on the hexagon level and nowhere else; a claim about which program the molecules of one cell
carry rests on the per-molecule decode. Neither stands in for the other. Before writing a sentence, check that the
command behind it reads the level the sentence is about.

| Level | Object | In the Catalog | In CartoScope | cartoagent commands | Supports |
|---|---|---|---|---|---|
| 1. Model | the gene x factor matrix (P(gene\|factor), column sums = the factor's mass), the published DE table, the alias tables | `<model>-model.tsv`, `<model>-de.tsv`, `<model>-info.tsv`, alias tables | the factor panel and its exports | `info --factors`, `markers` (published DE), `compare-models`, `plot similarity`, `annotate evidence` (cartloader's evidence, model territory), `models qc` | naming, gene modules, factor-to-factor similarity, which K to use |
| 2. Hexagon layer | one posterior vector per hexagon at the fit's hexagon width | the model's hexagon PMTiles: the file listed as `hex`, else as `hex_coarse` (older Catalogs; never `hex_fine`, whose hexagons overlap) | the coarse hexagon layer | `draw hex`, `hosts`, `domains partition / tree / compose / subfloor`, `tissue-domains`, `annotate evidence --vet` (concentration, neighbours, focus enrichment, class shares), `roi from-hex` | every tissue-level claim: domains, Tissue regions, small program domains, beds, coherence, where a program is present |
| 3. Pixel decode | the top factors of each molecule, with their probabilities | the decode Layer `<model>` on the molecules | the pixel / raster layer | `composition`, `crosstab`, `pseudobulk`, `markers -r` (punkst de-chisq), `de region`, `de samples`, `sankey`, `draw factors`, `draw molecules` | the label mix of the molecules in a region, which program a cell's molecules carry, differential expression within a factor; never a tissue object |
| 4. Gene layer | the molecules of one gene | `genes_all.pmtiles`, `genes_bin*.pmtiles` | gene search | `info -g`, `draw genes`, `genes ...`, `de genes`, `profile` | marker checks, panel gaps, a stain by transcripts, label-free gene contrasts |
| 5. Segmentation | cell or square-bin outlines and their clusters, the `<cm>-cell` Layer | `*-cells.pmtiles`, `*-boundaries.pmtiles`, the cell model's tables | the cell layer | `draw cells`, `crosstab --a <cm>-cell`, `roi from-cells`, `roi review`, `sc mex`, `de cells`, `marker-ceiling` | per-cell claims and the per-cell review loop; how segmentation changes a reading |

## Why the levels are not interchangeable

- **A per-molecule label mixes the gene with its neighbourhood.** The decode gives a molecule the factor its
  surroundings favour, so a housekeeping transcript inside a cell can carry the label of the program around it. Two
  decodes of the same model agree on far fewer molecules than on hexagons. Use the decode to ask what a region's or a
  cell's molecules carry; use the hexagons for anything about the shape or extent of tissue.
- **The hexagon posterior is what the tissue commands compute on** and what the coarse hexagon layer in CartoScope
  shows, so a reviewer looking at CartoScope sees the same object the numbers describe.
- **The model matrix is the model's view, not measured counts.** A territory read from P(gene\|factor) says what the
  model believes the factor is made of. To check it in the tissue, go to level 3 or 4 (`markers -r`,
  `pseudobulk`, `draw genes`).
- **Segmentation answers a different question.** A cell cluster is a cell type by construction, with the errors of
  segmentation (spillover from neighbours, merged cells). Comparing a Cell model's two Layers (`<cm>-cell` and the
  decode of the same clusters, `<cm>`) separates segmentation from decoding; comparing either with an LDA Model
  separates clustering from unsupervised programs (`compare-annotations` skill).

## Writing a claim

| You want to say | Read | Not |
|---|---|---|
| "factor K is the X program" | level 1 (genes, DE, specificity), checked at level 3 or 4 in a region | a map alone |
| "K forms a domain / lines a structure / is at home in tissue T" | level 2 (`domains`, `tissue-domains`, `hosts`, `--vet`) | molecule shares from `composition` |
| "region R holds a% of K" | level 3 (`composition`, with its coverage) | hexagon counts read as molecules |
| "the cells of type C carry K" | level 5 against level 3 (`crosstab --a <cm>-cell --b <model>`) | hexagon co-location, which holds neighbouring cells |
| "gene G is on the panel / localised in R" | level 4 (`info -g`, `draw genes`, `genes`) | a factor's territory |

Every output records the Layer it read in its provenance. When a caption describes a level the command did not read,
fix the caption or run the right command.
