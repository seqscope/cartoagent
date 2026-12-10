# Drafting names for labels

Catalog names (`info --factors`, every table and legend) are usually AI-generated. They stay DRAFT until the user
approves a name; a name is never "confirmed" by agreeing with the AI-generated name alone.

Where Catalog names come from: a Catalog's `alias_ai` table is written by cartloader's `annotate_bulk_de_with_ai.py`,
which sends the top bulk-DE genes of one factor at a time to a language model and keeps the short name it returns
(duplicates get `_1`, `_2`). Each name saw only its own factor's genes, never the other factors, the tissue layout or
the panel, so treat every one as an AI-generated DRAFT. `cartoagent annotate` re-annotates all labels of a layer
jointly, with the evidence shown side by side, and writes its proposals into the Names table as draft rows. A
Catalog's manual `alias` table (source `catalog_alias`) was written by the data owner and wins over `alias_ai`.

## Rules for a draft name

1. **Cell-type name** ("B cell"): only when the top genes are canonical for that type, the markers are on the
   panel, and the crosstab against a cell-cluster layer agrees.
2. **Type plus genes** ("Macrophage (CD163+ LYVE1+)"): a subtype supported by specific genes.
3. **Genes only** ("GENE1+ GENE2+"): mixed evidence, a program spread over several cell types, or one seen in
   several contexts. Add "(X-like)" when location and cell mix suggest a type the panel cannot confirm.
4. **Two biologies in one label** ("pDC + proliferating"): name both and add a note.
5. **Unclear**: very small (< ~0.5% of the Sample) or nonspecific labels: top genes plus "unclear".
6. **AI-generated name**: keep it only when the genes support it. Flag every such name the genes contradict.

Family matters: an `lda` program may be a state, a niche or a subcellular program, so "Genes only" is often the
honest name; a `cell` cluster is a cell type by construction, but read its genes before trusting it (mixed
clusters and neighbour spillover are common); for an `external` model ask what the source labels mean.

## The Names table

Keep it in the Runbook at `names/<alias>.<model>.tsv` (`<alias>` is the Runbook's Alias for the Dataset; a cell
model fitted per Sample of a Multi-sample dataset uses `names/<alias>.<sample>.<model>.tsv`), tab-separated:

```text
K	name	status	evidence_top_genes	evidence_source	note
<K>	<GENE1>+ <GENE2>+ (<type>-like)	draft	<top genes>	published; ROI <roi>	AI-generated name contradicted by genes
```

`status` is `draft`, `approved` or `rejected`. Wire the table into `runbook.yaml` so every command uses it:

```yaml
names:
  <alias>:
    <model>: names/<alias>.<model>.tsv        # also covers the layer <model>-cell
  <alias>/<sample>:
    <cell model>: names/<alias>.<sample>.<cell model>.tsv
```

- Cover every K of the model: `runbook check` and `names check` fail on a missing K. Give labels you have not
  looked at a row with the Catalog name and status `draft`, so no unchecked AI-generated name passes as approved.
- Show the table with its evidence and flag every change from the AI-generated name; ask the user to approve or
  rename.
- Approve only on the user's word: `cartoagent names approve names/<alias>.<model>.tsv --k 0,3,5 --by <who>
  [--note <why>]`, with exactly the rows the user approved (`--all` only when the user approved every draft row). It sets `status` to `approved`, dates the row's note and writes
  a human pass into the labels store beside the table (`names/<alias>.<model>.labels.json`). The first approve
  creates the store and records the rows already approved in the table. If the model was refitted since the
  store was written, approve refuses (exit 4): tell the user, and move the old store away only on their word.
  `names reject` marks a name the user turned down. Neither touches other rows. Also record the decision (who,
  when, why) in the note above the step that reads the names.
- What outputs show: approved rows of the Runbook's tables override the Catalog's names in every table, map and
  legend (`names show <alias> -l <layer>` lists each name with its source and status; so does `info --factors`).
  Draft rows apply only with `--draft-names`; then every figure caption and summary must say "draft names".
  `--names LAYER:TSV` applies another table for one command (same status rule). Without approved names, write
  "AI-generated name (DRAFT)" in captions, or plot with `--label-mode K` and give the names in the caption.
- `cartoagent names check --runbook <name>` checks coverage, columns and status values, checks that each labels
  store matches the current model, compares approved rows with the store, and lists the rows still DRAFT. An
  approved row the store does not hold is a warning; `names approve --k K` records it without changing the table. `names export <tsv> --format cartoscope-alias -o <file>`
  writes the approved names as a local alias file (`cartloader-alias` for cartloader's `Name Alias` layout); it
  uploads nothing.

## Evidence checklist per label

| Question | Command | Read |
|---|---|---|
| top genes, Model level | `markers -k K` (published DE) | `fold_change`, `log10p` |
| top genes, this Sample | `markers --published sample -k K` (Multi-sample) | same, per Sample |
| top genes in a structure | `markers -r <roi> -k K` | `fold_change`, `frac_in_K` |
| what separates look-alikes | `markers -r <roi> --neighbors 3` | `<out>.neighbors.markers.tsv` |
| markers on the panel? | `info -g G1,G2` | `in_panel` |
| size | `composition -l <model>` (whole Sample) | `fraction` |
| carried by which cells | `crosstab --a <cm>-cell --b <model> --no-pvalue` | `frac_of_b`, `log2oe`, `both_coverage` |
| other Models | `crosstab --a <model2> --b <model>` / `compare-models` | `frac_of_b`; matched pairs |
