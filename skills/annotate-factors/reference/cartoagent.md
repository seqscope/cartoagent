# Annotate factors: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the script of `lite.md` by yourself: inside a Runbook it
would leave results with no Record and names outside the Labels store. Use it only when the user asks for that.

`cartoagent annotate evidence` and `annotate apply` compute with the same code as the lite script
(`annotate_labels.py` with `annotate_scheme.py` and `annotate_review.py`): cartloader's evidence, prompt and
post-processing, the checks of the answer, and the review, diff and validation tables. For the same Dataset, model,
organism, tissue and options the prompt is the same text up to cartoagent's rules 14-16 and the output lines, and the
tables hold the same rows and numbers. cartoagent's alone: the spatial additions, vetting, the reference projection,
per-Sample shares and Scope, profiles counted from molecules, the Verifier, the review page and the HTML report, the
Names table with its Labels store and Records, `names approve`, rounds and the Label release, and API mode. In
`SKILL.md`, "build the evidence" is `annotate evidence`, "the check" is `annotate apply`, "the names table" is the
Names table written with `--names-out`, and "candidate labels" is `annotate candidates`. A names table written by
the lite script has the same columns; `cartoagent names` commands read it, but it has no Labels store until
`annotate apply --names-out` or `annotate ingest --from` records one.

**Scope in full.** Name every label of one Layer at once with cartoagent (LDA programs, Cell-model clusters or
external labels), following cartloader's joint annotation scheme (prompt joint.v2) with the agent as the Annotator:
`annotate evidence` (marker genes, abundance, DE support, specificity, per-Sample spread, plus cartoagent
additions: ROI shares, cell context, neighbours, vetting checks, a single-cell reference), the agent's annotations
JSON, `annotate apply --names-out` (checks, a diff against the names in use, DRAFT rows in the Names table), an
optional adversarial `annotate verify`, the review page `annotate view`, and `names approve` only on the user's
word. API mode only when the user asks. Use for "name all factors", "re-annotate / refine the AI names", "name the
new fit", "name the segmentation clusters", "vet the names", "are these names right" (a whole layer), "check the
names adversarially". One factor in depth: characterize-programs; regions and domains: spatial-annotation.

This skill names **every label of one Layer jointly**: the Factors of an LDA model (`t{w}-f{n}`), the clusters of
a Cell model or square-bin model (`<cm>` and `<cm>-cell` give the same evidence), or the labels of an external
model. It follows cartloader's `annotate_factors_with_llm.py` (prompt joint.v2): the same evidence, the same prompt
text, the same response schema and the same post-processing, with the agent (you) in place of the API call.
No API key is needed. Every output is a local file, and every name stays draft until the user approves it.

This is the breadth pass. For one label in depth (maps, ROI markers, which cells carry it) use
`characterize-programs`. To name regions and domains against the user's Marker reference, see
[cartoagent/marker-reference.md](cartoagent/marker-reference.md) for the formats and the `spatial-annotation` skill for
the loop.

Placeholders: `<ds>` the Dataset (an Alias of the Runbook), `<sample>` only for a Multi-sample dataset, `<model>`
and `<layer>` as `cartoagent info` lists them, `<out>` = `<runbook>/common/<NN>-<what>/results/annotate/<layer>`
(the `results/` of a common group, not its `cache/`: the files `annotate apply` and `annotate verify --merge`
write are Judgements and must not be emptied with the cache; list them under `judgements:` in `runbook.yaml`,
and put the `annotate evidence` command into a notebook step of that group; in a Runbook of the earlier layout,
one with `run.sh`, `<runbook>/results/annotate/<layer>`; skill `cartoagent`, *Where outputs go*),
`<names>` = `<runbook>/names/<alias>.<model>.tsv` (a per-Sample cell model:
`names/<alias>.<sample>.<model>.tsv`), `<store>` = the Labels store beside it
(`names/<alias>.<model>.labels.json`). Write paths out in full; no shell variables.

## 1. Prepare

1. `cartoagent info <ds> [-s <sample>]`: the models with their **family**. Do not print the factor names yet
   (`info --factors`, `names show`): you would anchor on them.
2. Pick the Layer. The family sets the default mode (`--mode` overrides; the evidence records `mode_source`):

   | Family | Layers | Read labels as | Default mode |
   |---|---|---|---|
   | `lda` | `t{w}-f{n}` | transcriptional programs learned without segmentation; they may coincide with cell types or be state, niche, subcellular or disease programs | `either` |
   | `cell`, `square` | `<cm>`, `<cm>-cell` | cell types; mixed clusters are common (spillover, doublets, a square spanning several cells) | `cell_type` |
   | `external` | `<model>` | cell types or programs, depending on the source: **ask the user when unclear** | `either` |

3. **Organism and tissue: ask the user; never guess.** Record the answer in `runbook.yaml`, or pass `--organism`,
   `--tissue`, `--sample-tissue SAMPLE=TISSUE`. A missing value exits 3: ask, then re-run.

   ```yaml
   organism: {<alias>: <human|mouse|...>}
   tissue: {<alias>: "<tissue (condition)>", "<alias>/<sample>": "<this Sample's tissue>"}
   ```
4. **Candidate labels** (optional; default an open list):
   - `cartoagent annotate candidates --organism <o> --tissue "<tissue>" --mode <mode>` writes cartloader's
     candidate prompt (candidates.v1) and its schema. Answer it (80-200 candidates, UpperCamelCase labels, 5-10
     canonical markers as official symbols, a few low-information labels), write the JSON to the path it names, then
     run the `--ingest RAW.json` command it prints. Use the same `--mode` as for `evidence`.
   - Then `--candidates auto` (the cached list of each tissue) or `--candidates FILE` (cartloader's format).
   - `--closed`: labels only from the candidates, or Unresolved.
5. **ROI groups** (optional, recommended for structures): `-r NAME=FILE`, one GeoJSON per structure type, all ROIs
   of a file pooled (`define-regions`). Prefer ROIs **not** detected from the Layer you annotate. Check that every
   ROI is what its name says (`roi show`, `composition -r`) and drop outliers into a new file first.
6. **Vetting** (`--vet`, LDA models): stability across the Dataset's other factor models (xk), empty slots, model
   territory, concentration, hotspot neighbours, and with `--focus` / `--partition` focus enrichment and class
   shares. `--empty-slot-frac` and `--xk-bands` have no default: ask the user or read them from the Runbook's
   Parameter file (`--params`); without them the command exits 4. How to read the columns:
   [cartoagent/vetting.md](cartoagent/vetting.md).
7. **Single-cell reference** (optional): `--reference REF.tsv` (a local Reference profile the user supplies) with
   `--min-r`, `--min-margin`, `--min-weight` from the user or the Parameter file, or `--no-call`. The reference is
   a cohort, not this tissue's donors.
8. **Multi-sample dataset:** each label also gets per-Sample shares and a Scope (none / unique / subset / shared).
   `--scope-unit FIELD` counts over a Sample sheet field (donor, condition). `--single-sample` uses fit-level
   profiles only.
9. **Large models:** `--batch-size 40` writes one prompt per batch; each lists the other labels for contrast.

## 2. Evidence

```bash
cartoagent annotate evidence <ds> [-s <sample>] -l <layer> [--candidates auto] [--closed] \
   [-r <name>=<rois>.geojson ...] [--vet --empty-slot-frac <F> --xk-bands <S,L> | --params <file>] \
   [--reference <ref>.tsv --no-call] [--batch-size N] -o <out>
```

- Profiles by family: an LDA model's model matrix and its published DE; a cell or square model's cluster
  pseudobulk and its DE; an external model the Catalog's tables, else the Layer's PMTiles pseudobulk.
- Labels with fewer than `--min-markers` (5) marker genes are not sent (cartloader); `apply` records them as
  Unresolved.
- A large Sample exits 3 asking for `--context-region sample|rois|none` (which molecules the spatial additions
  read). Show the choices to the user.
- Outputs: `<out>.evidence.json`, `<out>.evidence.tsv`, `<out>.schema.json`, `<out>[.batchNN].prompt.md`,
  `<out>.names.json`, `<out>.columns.md` (every column of every table), and with the options `<out>.vetting.tsv`,
  `<out>.samples.tsv`, `<out>.reference.tsv`.
- `--no-extensions` writes cartloader's text alone (fidelity checks, API mode).

## 3. Annotate (you are the Annotator)

**Do not open `<out>.names.json`, the Names table, the Catalog's alias tables, `info --factors` or `names show`
before you have written the annotations.** The prompt leaves the current names out on purpose.

Read the whole prompt, in parts when it is long. Up to "Return only the JSON object required by the schema." it is
cartloader's text, byte for byte; after it come cartoagent's rules 14-16 and the output path. Write
`<out>.annotations.json` (or `<out>.batchNN.annotations.json`, one batch at a time, with one label style across
batches): `dataset_summary` and one object per listed label. The rules (cartloader's 1-13 and cartoagent's 14-16)
are in [cartoagent/cartloader-rules.md](cartoagent/cartloader-rules.md). The ones that decide most calls:

- **Every listed label exactly once**, by its id. Two labels with one identity get labels that say what separates
  them (state, program, subtype, Sample of origin).
- **Unresolved** only when the markers support no coherent identity (kind `unresolved`, low confidence). A trace
  label with a coherent identity gets that label with low confidence.
- **marker_specificity decides identity**: exclusive and highest genes define the label; shared genes are context.
- **Never cite a gene that is not shown for that label** (marker_genes, markers_by_sample,
  cartoagent.decoded_markers). `apply` rejects a key gene off the panel or not shown for the label.
- **Panel limits.** When the defining marker of a type is not on the panel, say so in the rationale and lower the
  confidence. Watch look-alike symbols.
- **Spatial context supports, markers decide.** ROI shares, cell context (other layers' labels shown by their top
  genes, never by name) and neighbours can separate alternatives; say in the rationale when they did. A neighbour
  many labels cite (`cited_by`) is common company, not a structure.
- **Family.** For an LDA model name a cell type only when one type is clearly marked; for clusters say when a
  cluster is mixed.
- A value that cannot be right (a structure share, a coverage): check it with `composition` or `pseudobulk` before
  naming, and tell the user.

## 4. Apply, then verify (optional)

```bash
cartoagent annotate apply <out>.annotations.json --names-out <names>     # batched: list every batch file
```

- Exit 4 on validation errors (a label missing or answered twice, an invented gene, a key gene not shown for the
  label): fix the JSON and re-run. Annotations written against an older evidence file can fail; annotate again
  from the new prompt rather than editing genes until they pass.
- Outputs beside `<out>`: cartloader's `.annotations.tsv` and `.alias.tsv`; `.review.tsv`, `.diff.tsv`,
  `.validation.tsv` and a local report `.annotations.html`.
- `--names-out` merges the new names into the Names table as **draft** rows (approved and rejected rows are never
  overwritten; a differing proposal goes into their note) and records the pass in the Labels store beside it.
  It also writes the table's Record beside it (`names/<alias>.<model>.provenance.json`).
- **Type this command in the shell, in the Workspace folder, never in a notebook cell.** Inside a Runbook its
  Records store paths relative to the Runbook; `--runbook <name>` names the Runbook when the files lie outside it.
- **Genes the Dataset does not measure** (profiles made from other data, an `external` model): `annotate
  evidence` warns "N of the M genes in the profiles of LAYER are not measured in this Dataset (not on its gene
  panel)", lists them in the prompt under NOT MEASURED HERE and in the column `not_measured` of
  `<out>.evidence.tsv`. Read them as a hint only: never put one in a label or an alias, and never cite it as
  seen in these data. `apply` warns for each label that names one ("take it out of the label and the alias").

The adversarial check is worth running for an LDA model with `--vet` evidence, and whenever the names feed figures:

```bash
cartoagent annotate verify <out>            # writes the anchor prompt and one verify prompt per batch
cartoagent annotate verify <out> --merge    # after every <out>.batchNN.review.json is written
```

Answer `<out>.verify.anchor.prompt.md` first, then each batch prompt as the Verifier: told to refute, re-reading
the evidence itself, never opening the Names table, `<out>.names.json` or earlier verdicts. Its corrections are
final; where its class differs from the Annotator's, the label is flagged for the user. Rules:
[cartoagent/verification.md](cartoagent/verification.md).

## 5. Show the user

1. Build the local review page and serve it on loopback:

   ```bash
   cartoagent annotate view build <store> --evidence <out> [--verdicts <out>.verdicts.tsv] \
      [--maps <out>.maps] [--probes <out>.probes] -o <out>.view
   cartoagent annotate view serve <out>.view            # http://127.0.0.1:8765, this machine only
   ```

   The page orders labels by doubt (Verifier corrections and class disagreements first, then former Unresolved,
   then low confidence). Maps for the cards: `roi show -d <ds> -m <model> -k <K>` and `draw factors --channels
   <K>`, written into the `--maps` folder; look at each one. What a review page must and must not do: [cartoagent/review-pages.md](cartoagent/review-pages.md).
   Notes the user types on the page are merged with `cartoagent names merge <store> --labels <out>.view/notes.json
   --pass N`.
2. Read `<out>.diff.tsv` row by row (`vs_current` / `vs_ai_alias` = same / similar / different is only a triage by
   shared words) and write the change table for the user, `K | current | AI alias | new | confidence | why`,
   grouped as:
   - **renamed**: a different identity;
   - **refined**: the same identity, made more specific (subtype, state, compartment);
   - **now unresolved**: a name the evidence no longer supports;
   - **AI alias wrong**: the Catalog's AI name is contradicted by the genes.

   Lead with changes that touch the user's figures or stated messages. Give the paths of the page,
   `<out>.annotations.html` and `<out>.diff.tsv`. Never upload them.

## 6. Approval

- The draft rows are proposals. **Ask the user** to approve, rename or reject. For a rename, edit the label in the
  annotations JSON and re-run `apply --names-out`.
- Approve only the rows the user approved in their own words:
  `cartoagent names approve <names> --k <K,K> --by <who> [--note <why>]` (`--all` only when the user approved every
  draft row); `names reject` likewise. Record the decision (who, when, why) in the note above the step that reads
  the Names table. Format, precedence and wiring: [cartoagent/names-table.md](cartoagent/names-table.md).
- Names are read when a figure is drawn: re-run the `plot` / `draw` commands of every display item, or pass
  `--names <layer>:<names>`. Draft names show only with `--draft-names`, and every caption then says "draft names".

## 7. Probes: look at a factor in the user's region

When the user draws a region to check a label (in CartoScope, exported or read with `roi from-bookmark`, which is
opt-in; see `define-regions`):

```bash
cartoagent composition -d <ds> [-s <sample>] -m <model> -r <roi>.geojson -o <out>.probes/<roi>
cartoagent markers -d <ds> [-s <sample>] -m <model> -r <roi>.geojson -o <out>.probes/<roi>
cartoagent composition -d <ds> [-s <sample>] -m <model> -r <roi>.geojson --hard -o <out>.probes/<roi>.top
```

The page pairs `<p>.composition.tsv` with `<p>.markers.tsv` of the same prefix `<p>`, so give `composition` and
`markers` the same `-o`. The first table is the local composition (posterior-weighted over each molecule's top
factors), the second what each label holds in that region (punkst de-chisq, one label against the rest), and the
optional third the top-factor share (`--hard`), shown as a probe of its own. To pin a probe to the label it was drawn
for, write `<out>.probes/probes.tsv` (tab-separated, columns `probe K note`, one row per probe and label); without it a probe
shows on the cards of the labels in its top 8. Then rebuild the page with `--probes <out>.probes`.

**Probes never change a verdict or a name.** They inform the user's review. A new single-label annotation runs only
when the user asks for it, with the probe tables attached and the request recorded.

## 8. Rounds, the stop rule and the Label release

For the loop over regions and domains, see the `spatial-annotation` skill.

- After each naming round: `cartoagent annotate status <store> [--verdicts <pair_verdicts>.tsv] [--ref <ref>.tsv]
  -o <dir>`. It gives each name's support (supported or provisional, with reasons), its home and abroad lights
  (grey without a verdict table) and its Label status from the Names table. With `--ref` it proposes a Marker
  reference diff; it never writes into the reference.
- `cartoagent annotate round <store> --round <n>` records the round (0, 1, 2, ...).
  `cartoagent annotate stop <store> --budget <b>` says stop (stable, or budget reached) or why to continue. The
  budget is the user's choice: ask for it.
- `cartoagent annotate combine <store> -k <a,b> --label <text> --pass <n> --regions <layer>=<partition>.geojson`
  only when the user asked for those factors to be read as one. Their dependent regions and domains become stale
  until they are tagged again.
- `cartoagent annotate subfactorize <store> --prep <dir> -k <K> --k-child <n> --seeds <1,2,3>
  [--regions <layer>=<partition>.geojson] [--dry-run] -o <out>` refits one or a few programs locally at a child K
  (punkst, command line only). The fits go under `<out>`; the lineage goes beside the store (`--lineage` to put
  it elsewhere). A dry run neither creates nor changes the store. Gate values come from flags or the `subfactor`
  module of a Parameter file, with no defaults. The children are a local model, so they get no Names table row.
  Stale labels keep their text until the next naming pass.
- When the rule says stop and the user asks for it: `cartoagent names release <store> --version <n> --budget <b>
  -o <dir>` writes a local, versioned Label release (`release_v<n>/`; `--allow-open` only on the user's word).
  Record the folder in the note above the step that wrote it. Nothing is uploaded.

## API mode (only when the user asks)

Use it only when the user asks for an unattended run (or the Lambda) and has set `ANTHROPIC_API_KEY`. Never ask for
the key's value and never print it.

```bash
cartoagent annotate run <ds> -l <layer> --api [--model-name claude-sonnet-5-5] --names-out <names> -o <out>
```

It sends cartloader's exact request; the default model is claude-opus-5-5, and claude-sonnet-5-5 is the cheaper
choice. Details, the step-by-step form and what is recorded: [cartoagent/modes.md](cartoagent/modes.md).

## Report

- Layer, family and mode (with its source), the evidence command, candidates (files or cached lists, open or
  closed), ROI groups (and any ROI dropped, and why), vetting values and where they came from, the Annotator (and
  Verifier) recorded.
- Counts: assigned, low confidence, unresolved; validation result; Verifier corrections and class disagreements.
- The change table, then the open questions: low-confidence calls, mixed clusters, external models whose reading
  the user should confirm, and every disagreement as "N of M remain open" with what would close each one.
- Paths of the page, the HTML report, the diff and the Names table. Cite every number from a TSV, never from memory.

## Ask the user when

- The organism or tissue (or a Sample's tissue) is not recorded.
- The source of an external model is unclear, or the mode is not obvious from the family.
- A vetting band, an empty-slot fraction or a reference threshold is needed and no Parameter file has it.
- A name would change in the Names table, or the Verifier and the Annotator disagree on the class of a label.
- The user wants unattended runs (API mode) or a new pass after probes.

## Pitfalls

- Opening the current names before annotating: the answer then copies them. The same holds for the Verifier.
- Treating a name that agrees with the Catalog's AI alias as confirmed. Agreement is not approval.
- Reading `xk` as refit recovery, or a band as a gate. Both are descriptive.
- Calling a label NOISE on one failure. NOISE needs an unstable container **and** no coherent company.
- Softening a verdict or dropping a hedge when you summarise it for the user.
- Approving rows because they look right. Only the user approves.
