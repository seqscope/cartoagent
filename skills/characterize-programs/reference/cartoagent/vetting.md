# Vetting factors before naming them

`cartoagent annotate evidence --vet` adds per-factor checks to the annotation evidence. This page says how to read
them and how to report the result. The checks never decide on their own; they are evidence for the annotator and
for the user.

## Verdict rubric

| Verdict | When |
|---|---|
| RELIABLE-PROGRAM | stable across models (xk band) + coherent territory + coherent neighbours |
| REAL-BUT-UNSTABLE | unstable across models, but coherent territory and neighbours: real biology, kept |
| UNCERTAIN | not shown to be noise, and these columns cannot resolve it (an allowed answer) |
| NOISE | unstable across models AND incoherent or attractor-only neighbours: both failures are required |

- Mass and class profile are never the deciding columns: on their own they did not separate real programs from
  noise.
- Neighbour composition is the main discriminator. Company that many factors share (high `cited_by`, the attractor
  baseline) does not count as coherence.
- Neighbour enrichments are lower at coarse K than at fine K. Judge coherence by the biological identity of the
  company at this model's scale, not by a fixed fold.
- The Verifier of `annotate verify` reads the full rubric in `cartoagent/annotate/prompts/rubric.md`; this table
  is its summary.

## Stability across models (xk)

- `xk` is the best cosine of a factor's sqrt P(gene|factor) against each other factor model of the same Dataset
  (shared genes, sqrt then L2: the square root matters, plain-P cosine misses the difference). `xk_min` is the
  lowest of these.
- It stands in for refit recovery (the same model fitted again with other seeds). It separates stable from
  unstable factors, but it does not separate real-but-unstable factors from noise: neighbours do that.
- Bands are descriptive and come from the Parameter file or `--xk-bands`; say where they came from.
- An empty slot (a near-uniform factor, `eff_genes` close to the panel size) matches across models because
  near-uniform profiles match anything. Read xk with `empty_slot`.

## Matched universes and bases

Every cross-model number rests on a universe (which items enter the comparison) and a basis (the space they are
compared in), and either can carry a conclusion by itself.

- **Name the universe and basis next to every cross-model number.** "Same factors" is not enough when weighting,
  masking or scale differ between the two sides. Examples: class shares are fractions of total hexagon mass, not of
  classified mass; xk is on sqrt-then-L2 vectors.
- **When a headline contrast could depend on the universe, compute it on both and show both.** A contrast
  recomputed on the matched universe can reverse, and nothing in the mismatched version looks wrong from inside.
- **Name a filter by what it was checked to select, not by what it is assumed to do.** A filter taken from another
  table (an alias file, a hotspot rule, a verdict list) arrives with its producer's selection. Check against the
  data what it keeps before describing it (for example, an "enrichment" filter that removes uniform items is not a
  size cut).

## Decompose the misses

Any list of disagreements, misses or exceptions gets a reason per item, with "open" as an allowed class. One shared
reason that covers every item is a complete decomposition; a summary number over an undecomposed list is not. State
the residue ("N of M remain open"), and for every open item give the observation that would close it.

## Second-best label

Give a second-best label only when a different identity genuinely competes, not a softer wording of the first. Leave
it empty when nothing credible competes.

## Caveats to repeat in the report

- `model_territory_top20` is the model's view (P(gene|factor)), not measured counts in the tissue.
- `class_shares` depend on the partition: classes under its size floor fall into UNASSIGNED. Run
  `cartoagent domains subfloor` on the same partition before reading a low share as absence.
- All names stay DRAFT until the user approves them.
