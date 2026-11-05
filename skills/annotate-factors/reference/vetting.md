# Vetting: is each factor a real, stable program?

`annotate evidence --vet` adds per-factor checks to the evidence (a fenced block in the prompt and
`<out>.vetting.tsv`). They are evidence for the Annotator, the Verifier and the user. None of them decides alone,
and none is a gate. The Verifier reads the full rubric in `cartoagent/annotate/prompts/rubric.md`; this page is the
reading guide.

## Why vet before naming

A Catalog's AI-generated names are hypotheses, and many are wrong. Region and domain work that reads factor names
inherits every wrong one. Vetting first tells the reader which names rest on a stable, coherent program and which
rest on a container that may not survive another fit.

## The rubric

| Verdict | When |
|---|---|
| RELIABLE-PROGRAM | a stable container (cross-model band) with a coherent territory and coherent neighbours |
| REAL-BUT-UNSTABLE | an unstable container, but a coherent territory and coherent neighbours: real biology, kept |
| UNCERTAIN | not shown to be noise, and these columns cannot resolve it; an allowed answer, not a failure |
| NOISE | an unstable container **and** an incoherent or attractor-only neighbourhood: both failures are required |

| Unit | What the factor is |
|---|---|
| CELL-IDENTITY | a cell type or subtype; one cell type found in many places is still a cell identity |
| CELL-STATE-PROGRAM | a program any of several cell types can run (cell cycle, interferon, hypoxia, stress, activation) |
| TISSUE-NICHE | a place: a structure, an interface or a neighbourhood whose genes come from several cell types |
| TECHNICAL | an artefact: an empty slot, an edge or background effect, a specimen or processing effect, ambient signal |

The one-line test between identity and program: **could a different lineage run this?** If yes, it is a program.
Under real doubt prefer the program reading: a program name that turns out to be a cell type is mild imprecision, a
cell-type name that is really a cross-tissue program hides biology. That preference does not apply when the shared
content is only ambient or housekeeping genes; then the honest name is the genes, or Unresolved.

- Mass and class profile never decide real versus noise. On their own they did not separate the two.
- Neighbour composition is the main discriminator. Company that many factors share (a high `cited_by`, the attractor
  baseline) does not count as coherence.
- Neighbour folds are lower at coarse K than at fine K. Judge coherence by the identity of the company at this
  model's scale, never by a fixed fold carried over from another model.
- A second-best name is a genuinely competing identity, not a softer wording of the first. Leave it empty when
  nothing credible competes.

## The columns (`<out>.vetting.tsv`)

| Column | Meaning |
|---|---|
| `mass_frac` | the factor's share of the model's total mass |
| `xk_<model>`, `xk_<model>_match`, `xk_<model>_second` | best cosine of the factor's sqrt P(gene\|factor) against each other factor model of the Dataset (shared genes), the factor it matched and the runner-up |
| `xk_min`, `xk_band` | the lowest of those best cosines, and its band (stable / marginal / low) from `--xk-bands` or the Parameter file |
| `eff_genes`, `empty_slot` | exp(entropy of P(gene\|factor)); an empty slot when it reaches `--empty-slot-frac` of the genes in the matrix |
| `model_territory_top20` | the 20 genes with the highest P(gene\|factor), per 10,000 |
| `conc_top1` | the share of the factor's hexagon mass in its top 1% of hexagons (high = compact) |
| `neighbours`, `cited_by` | the factors enriched in this factor's hotspots, and how many factors list this one (the attractor baseline) |
| `focus_enrich`, `focus_neighbours`, `focus_cited_by` | with `--focus`: mean posterior inside the focus ROIs over outside, and the hotspot neighbours within the focus |
| `class_shares`, `unassigned` | with `--partition`: the share of the factor's total hexagon mass in each class, and in no class |

Hexagon columns read the model's hexagon Layer for the whole Sample, never a per-molecule decode. A column that could
not be computed reads "not measured": a missing input, never a low value. `<out>.columns.md` documents every column
from the files' own headers.

## Caveats to repeat whenever the columns are used

- **xk is a proxy.** It compares a factor with the Dataset's other published models, not with refits of the same
  model at other seeds. It separates stable from unstable containers; it does not separate real-but-unstable
  factors from noise (neighbours do that). With no other model it reads "not measured", which is not low.
- **The bands are descriptive.** They were calibrated on one model of one Dataset, so they have no default; they come
  from the user or a Parameter file, and the report says where.
- **Empty slots match everything.** A near-uniform factor (eff_genes close to the panel size) scores a high xk
  because near-uniform profiles look alike. Read xk with `empty_slot`.
- **The territory is the model's view** (P(gene\|factor)), not measured counts in the tissue. Say so with every name
  that rests on it.
- **Class shares are fractions of total hexagon mass.** Divide by (1 - unassigned) for a share of classified mass.
  Structures under the partition's size floor sit in unassigned: run `cartoagent domains subfloor` on the same
  partition before reading a low share as absence.
- **A few-gene factor's local DE repeats its own genes everywhere**, including where it is only spillover. For such
  a factor, per-Sample markers say little about whether it is present.
- **Profile shape cannot prove presence.** The decoder gives a factor the molecules that look like it in every Sample,
  so a factor's pseudobulk resembles its own profile wherever it is read. Presence comes from abundance above a
  floor set by controls, not from shape.

## Matched universes and bases

Every cross-model number rests on a universe (which items enter the comparison) and a basis (the space they are
compared in), and either can carry a conclusion by itself.

- **Name the universe and basis next to every cross-model number.** "Same factors" is not enough when weighting,
  masking or scale differ between the two sides. Examples: class shares are fractions of total hexagon mass, not
  of classified mass; xk is on sqrt-then-L2 vectors, and a plain-P cosine misses the difference.
- **When a headline contrast could depend on the universe, compute it on both and show both.** A contrast recomputed
  on the matched universe can reverse, and nothing in the mismatched version looks wrong from inside.
- **Name a filter by what it was checked to select, not by what it is assumed to do.** A filter taken from another
  table (an alias file, a hotspot rule, a verdict list) arrives with its producer's selection. Check what it keeps
  against the data before describing it.

## Decompose the misses: "N of M remain open"

Any list of disagreements, misses or exceptions (Verifier corrections, class disagreements, an audit against
inherited verdicts) gets a reason per item, with "open" as an allowed class. One shared reason that covers every
item is a complete decomposition; a summary number over an undecomposed list is not, because it hides exactly the
items that would change the reading. State the residue as "N of M remain open", and give every open item the
observation that would close it.

## What earlier use of the rubric showed

The rubric and its reading rules were used on a whole-organism factor model with an earlier, manual vetting of the
same factors, and on an integrated multi-sample model. There, a re-run of the rubric on a held-out set of the
manually vetted factors agreed on the clear classes, and every miss had UNCERTAIN on one side. That is evidence that
the rubric's classes transfer, not a calibration: its numbers came from one Dataset and are not repeated here. Two
limits were recorded: the held-out isolation rested on an instruction not to open the earlier verdicts, and the
cross-model proxy was checked against refits only on that one model. Treat any new Dataset as unchecked until the
same comparison is made there.

## In the report

- The Verdict and unit counts, with the source of the bands and the empty-slot fraction.
- Verifier corrections and class disagreements first, then UNCERTAIN, then low confidence.
- Every caveat above that a name or a number in the report relies on, in the sentence that relies on it.
- All names stay draft until the user approves them.
