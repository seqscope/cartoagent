# The Names table: format, precedence, approval

A Names table is a Runbook's own names for the labels of one Model. `annotate apply --names-out` writes its
proposals there as draft rows; only the user turns a row into an approved one. The drafting rules for a single
name are in `skills/characterize-programs/reference/cartoagent/naming.md`.

## Where it lives

| File | Holds |
|---|---|
| `names/<alias>.<model>.tsv` | the Names table of a Model; a Model fitted jointly on the Samples of a Multi-sample dataset has this one table, shared by all its Samples |
| `names/<alias>.<sample>.<model>.tsv` | the table of a cell model fitted on one Sample of a Multi-sample dataset (its K differ between Samples) |
| `names/<alias>.<model>.labels.json` | the Labels store beside the table: every naming pass, with history and independent checks |

A Runbook tracks `names/` (tables, Labels stores, and the annotations JSON the agent wrote). API responses
(`<out>.llm/`) stay untracked (`*.llm/` is in the ignore list) beside the files they belong to, with their
sha256 in the provenance.

## Format

Tab-separated, one row per label K, header:

```text
K	name	status	evidence_top_genes	evidence_source	note
```

| Column | Meaning |
|---|---|
| `K` | the label number in its Model |
| `name` | the name shown in tables, maps and legends |
| `status` | `draft`, `approved` or `rejected` (any letter case is read) |
| `evidence_top_genes` | the genes the name rests on (from `apply`: the key genes, else the marker genes) |
| `evidence_source` | where the evidence came from (`annotate apply <out>`, published DE, an ROI) |
| `note` | free text: `apply` writes the confidence, the name it replaces (`was: ...`) and the first alternative; `names approve` appends `approved <date> by <who>[: note]` |

A table without `evidence_source` (the older 5-column layout) is read and kept as it is.

## Wiring it in

```yaml
# runbook.yaml
names:
  <alias>:
    <model>: names/<alias>.<model>.tsv            # also covers the layer <model>-cell
  <alias>/<sample>:
    <cell model>: names/<alias>.<sample>.<cell model>.tsv
```

Cover every K of the Model: `names check` fails on a missing K. A label nobody has looked at gets a row with the
Catalog's name and status `draft`, so no unchecked AI-generated name passes as approved.

## Precedence: which name a command shows

From strongest to weakest:

1. `--names LAYER:TSV` on the command line (approved rows; draft rows only with `--draft-names`);
2. the Runbook's Names table: approved rows (draft rows only with `--draft-names`);
3. the Catalog's manual alias (written by the data owner; counts as published);
4. the Catalog's AI alias (`alias_ai`; always draft);
5. the label number K.

Rejected rows never apply. A row applied from a Names table keeps its status, so an output built with
`--draft-names` says "draft names" in its provenance, and its caption must say so too. `cartoagent names show <ds>
-l <layer>` lists each label's name with its source and status.

## Approval

- Approve only the rows the user approved in their own words:
  `cartoagent names approve <names> --k 0,3,5-7 --by <who> [--note <why>]`. `--all` only when the user approved every
  draft row. `names reject` marks names the user turned down. Neither touches any other row.
- Approving also writes a human pass into the Labels store. A store written for another build of the Model (a
  refitted model) refuses (exit 4): tell the user, and move the old store away only on their word.
- Record each decision (who, when, why) in the note above the step that reads the Names table.
- A rename the user asks for: edit the label in the annotations JSON and re-run `annotate apply --names-out`, then
  approve. `apply` never overwrites an approved or rejected row; a different proposal for such a row goes into its
  note.
- Notes typed on the review page become a pass with `cartoagent names merge <store> --labels <view>/notes.json
  --pass N`. A merge is not an approval.
- `cartoagent names check --runbook <name>` checks columns, status values, coverage and the Labels store, and lists
  the rows still draft.

## After approval

- Names are read when a figure is drawn. Re-run the `plot` and `draw` commands of every display item, or pass
  `--names <layer>:<names>` to one command.
- `cartoagent names export <names> --format cartoscope-alias -o <file>` writes the approved names as a local alias
  file for CartoScope (`cartloader-alias` for cartloader's layout; `--draft` adds draft rows, which must then be
  called draft names). It uploads nothing; an upload goes through the `cartoscope-roi-geojson` skill and the user's
  confirmation.
