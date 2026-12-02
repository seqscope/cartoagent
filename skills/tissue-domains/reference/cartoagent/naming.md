# Names: what to call each layer, and how names are built

## The naming table

The code's terms stay in file names and table columns. Reports, figures and legends use the names in the second
column, and say what each layer is the first time it appears.

| In the code and files | Name in reports | What it is | Drawn by |
|---|---|---|---|
| peel bed `P<b>` (`peel/draw<n>/peel_<name>_beds.tsv`, `peel/beds_of_record.tsv`); tree class (`tree/tree_<lam>_beds.tsv`) | **Tissue region** | an area of similar overall gene make-up, stable across seed fits | the domain model (peel or tree) |
| RESIDUE bed; tree rows with bed −1 in tissue | **unassigned tissue** | tissue no stable region took | the domain model |
| `draw_dependent = 1` | **draw-dependent** region | a region that needed more than one attempt, or does not return in the other draw | the domain model |
| kit class (`kit/classes.tsv`) | **Tissue class** | the slide-wide class a region belongs to; one tissue is one class on every Tissue section | the domain model's seed fits |
| coarse domain (`coarse/coarse_domains.tsv`), bed `L<f>` (`home/large_domains.tsv.gz`) | **Large program domain** | an area at or above the area floor where one fine program dominates | the fine model |
| coarse family `CF<f>` (`rescued = 1`) | **rescued** Large program domain | a Large program domain of a program its Tissue region's average hides | the fine model |
| thin unit `T<f>` (`thin/thin_units.tsv`; ROI titles `THIN.<name>/T###`), kind `thin`, `compact`, `interface`, `zone`, `embedded` | **Small program domain** (and its kind) | under the floor: a thin layer, sheath, front, nerve or compact body where one program is concentrated | the fine model |
| kind `satellite` | **satellite** (flagged by the nulls) | a piece of a program that has a Large program domain in the same Tissue section; not a structure of its own | the fine model |
| kind `background` | **background** (flagged by the nulls) | the nulls admit about as much as the data; not a structure | the fine model |
| `kept`, `presence_v1 = program supported` | **program supported** | its own core genes pass the region line by vote, beat abundance-matched random cores, survive the rare-probe background, and most of their molecules are credited to it (presence rule v1) | fine model + molecules |
| `presence_v1` other values | **genes only: GENE1, GENE2** / **no qualifying core evidence** / **unassessable** | see "Honest labels" in the skill | fine model + molecules |
| `verdict` (GENUINE, MIDDLE, INCONCLUSIVE, NOTPROG-..., AMBIENT-DECLARED) | not used in reports | descriptive record codes; GENUINE never means 'program supported' | — |
| fragment pool, `kind = structure_fragments` | **structure fragments** of program X | pieces too small or too cut to stand alone, of a program with a kept domain on the Sample (a proposal) | the fine model |
| fragment pool, `kind = dispersed` | **dispersed cells** of program X | scattered cells of a program with no kept domain: a cell type or state (a proposal) | the fine model |
| `borderline` | **borderline** | a pool whose null ratio sits near the bar, or that is barely over the unit minimum | — |
| `background_flag` (`home/background_flags.tsv`) | **background-flagged** program | a program owning many of the panel's rarest genes: it collects counts no program explains | the fine model |
| partition `DOM.<LABEL>` / `DOM.<LABEL>/D###` | **class** / **domain** of the Domain partition | a group of domains by posterior similarity / a Large program domain of the Catalog Model | a Catalog Model |
| sub-floor component (domain 0 in the assignments) | **sub-floor candidate** | an area the floor dropped; never a finding | a Catalog Model |
| `SUP.<A+B>` | **supergroup** | a display grouping of classes | — |

Figures (`tissue-domains figures`) give every element an id numbered by area: R1 ... for Tissue regions, L1 ... for
Large and S1 ... for Small program domains (one id per program and size). Legends say "top program" and its share of
the element's molecules, never "mostly": the top program often holds well under half.

## Naming rules

1. **Tissue regions are named by tissue.** Their borders come from the domain model; their name comes from their
   composition in the fine programs (`home/region_composition.tsv`: each region's enriched programs with their shares),
   read with the Runbook's Names table. The user gives the tissue name; keep the suggestion beside it. Never name a
   region from its top genes by raw count: ubiquitous genes lead nearly every region. A Tissue class keeps one name on
   every Tissue section. The residue is "unassigned tissue".
2. **Program domains and pools carry the program's name**, from the Runbook's Names table (approved rows; draft rows
   only when asked, and then the output says "draft names"), with the layer: "K · <name>, Small program domain",
   "K · <name>, structure fragments". A figure states the fine Model once; tables carry the full id
   (`<model>:<K>`).
3. **A program's name says what it is.** A cell type gets a cell-type name, a state a state name, a shared program a
   program name. A name for a tissue absent from the Sample is wrong whatever the genes suggest. A background-flagged
   program gets no biological name until the user rules on it.
4. **Record codes stay out of figures.** Write the presence label; flag `small_core` where that exception applied;
   always name the genes behind 'genes only'. Home and abroad are places, not verdicts: a second site must be
   'program supported' by the same test. Spill-over from a neighbouring home is a "boundary-pattern candidate".
5. **Pools are reported apart from program domains**, with their kind and, when set, borderline.

## The naming loop

Names are built, not given. To run the loop over the regions this skill makes (round 0, region labels, the anatomy
gate, the review page with the Tissue regions, the stop rule and the Label release), use the
`spatial-annotation` skill. Each pass:

1. **Guess** from the genes: top genes by specificity give a provisional name (`characterize-programs`; Catalog names
   are AI-generated drafts).
2. **Localize**: Large or Small program domains, structure fragments, dispersed cells, or nowhere coherent; which
   Tissue regions hold the program.
3. **Test**: the program's own pair under presence rule v1, and the background flag.
4. **Revise** the draft row in the Names table: a cell type that sits as dispersed cells; a program that lines a known
   structure; a name withdrawn when its tissue is absent or the program is background. Region names follow.
   `annotate packets <store> --verdicts <dir>/home/pair_verdicts.tsv` puts each program's home and abroad beds into
   the next naming round's packets.
5. **Repeat** on the next Tissue section, Sample or Dataset. A name that holds across them is a finding.

Every name carries its standing: provisional (named from its gene list) or supported (localized, and its own pair
'program supported'). Never present a provisional name as an identity. `cartoagent names approve` runs only for the
rows the user approved in their own words.
