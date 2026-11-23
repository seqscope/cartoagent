# The Report notebook: cell forms, the words file, the findings of a Draft

For a Runbook on the Report route (it has `summary/claims.yaml`). `cartoagent notebook new --report --runbook
<name>` writes a starter of both files; its first note shows the same forms.

## The cells

All paths are relative to `summary/`. Every form is a call of the helper `nb`, so the cell is a step cell and
its code is not flagged as untested.

| Cell | What it defines | What the cell shows |
|---|---|---|
| `nb = notebook(needs=["claims.yaml", "../common/<NN>-<what>/results/*", "../items/<NN>-<name>/item.json", "../items/<NN>-<name>/results/*"], makes=[])` | the first cell, as in every notebook | the working folder |
| `nb.number("<id>", "<table>.tsv", row={"<column>": "<value>"}, col="<column>", format=".3f", label="...")` | one number: one cell of one table. Exactly one row must match (`row` may also be a row number from 0). Also `unit=`, `note=` | id, the value as shown, table, row number, column |
| `nb.figure("<id>", item="<NN>-<name>")` | a figure that is a Display item | the image, its caption, the state of the item's check |
| `nb.figure("<id>", "../common/<NN>-<what>/results/<plot>.png")` | a figure that is an image of a common group | the image, its caption, the sentence "It is not a Display item, so a new image is not compared with the old one." |
| `nb.sankey("<id>", "<flow>.sankey.json", image="<flow>.sankey.png")` | a flow diagram: the JSON is drawn in the page, the image is shown in the notebook | the image |
| `nb.data_table("<id>", "<table>.tsv", columns=[...], max_rows=200)` | a table the Report shows in full (`nb.table` shows first rows in the notebook only) | the first rows |
| `nb.judgement("<saved file>", claims=["<claim id>", ...])` | a saved file (names, approvals, verdicts) those claims rest on; `claims=None`: every claim | the first rows, read-only |
| `nb.claim("<claim id>")` | nothing new: shows one claim of `claims.yaml` with its numbers filled in | status, title, statement, evidence |
| `nb.lead()` | nothing new: shows the lead text, context, sections and questions. The last cell | that text |

Rules:

- Several `nb.number` lines may share a cell; one cell for each source table reads well.
- Put the cells of numbers, figures, flows and tables above the cells of the claims. `nb.claim` and `nb.lead`
  fail when the words cite an id that no cell above defined.
- **The needs list.** Every file a cell reads must be on it, or the notebook counts as reading something it
  does not declare and the Report stays a Draft:

  | Cell | Files it reads |
  |---|---|
  | `nb.number` | the table |
  | `nb.figure(id, item=...)` | the item's image, the Record beside it, `item.json`, the image's `.caption.md` |
  | `nb.figure(id, path)` | the image, the Record beside it, its `.caption.md` when there is one |
  | `nb.sankey` | the JSON, the image, the Records beside them |
  | `nb.data_table` | the table, the Record beside it when there is one |
  | `nb.judgement` | the saved file, the Record beside it when there is one |
  | `nb.claim`, `nb.lead` | `claims.yaml` |

  A pattern covers a whole folder (`*` stays inside one folder).
- The checks run in these cells: a caption that lacks "draft names" for a figure drawn with draft names, an
  image that is not a Display item or an item that is not verified, the print check of a figure the figures
  manifest lists, a percentage typed into the words. Each is a warning in the cell and in what the export
  prints. One exception: an image that is not a Display item gets a plain sentence in its cell, and the export
  warns about it only in a Runbook that has at least one Display item.
- Code of your own in a cell is allowed and is listed in the Report as code that is not a cartoagent command
  (not tested). A value it computes cannot be cited: only `nb.number` defines a number.
- No cell reads `claims.checked.json`.

## The words file, `summary/claims.yaml`

```yaml
title: "<runbook>: <one line>"       # also: subtitle, round, date
round: 2                             # raise each round; the Report shows what changed since the previous one
lead: |                              # a little markdown: **bold**, *italic*, `code`, [a](url), - lists
  What was asked, what was done this round, the headline with {{num:frac_a}}.
context: {Layers: "<model>, <cell layer>"}   # the Dataset rows (Alias, address, Sample) are added from runbook.yaml
claims:
  - id: c1
    title: "<a question of the prompt answered, in the user's words>"   # nothing the prompt did not ask
    status: partial                  # supported | partial | not-supported | open
    statement: "... {{num:frac_a}} ... see {{item:maps}}"
    evidence: [{item: maps, note: "why it matters"}, {number: frac_a}]
    interpretation: "what it means, kept apart from what was measured"
    caveats: ["coverage ...", "names are AI-generated (DRAFT)", "ROI chosen by largest area of N"]
    next: ["the analysis that would settle it"]
sections: [{title: "Background", text: "..."}]
questions: [{text: "Which ROI is representative?", claim: c1}]
figures:                             # words about figures, flows and tables, by the id its cell gives
  maps: {title: "...", short: "the map of both regions", caption: "...", group: "<region>"}
steps:                               # one per notebook, in the order of a run: the Front page and the first
  - notebook: common/01-regions/notebooks/01-regions.ipynb     # cell of the Report notebook
    result: "{{num:n_glom}} glomeruli found from marker genes alone"   # optional
```

- No file path and no typed number. `{{num:ID}}`, `{{item:ID}}` and `{{claim:ID}}` refer to what the cells
  define.
- The order of claims is their order here; the order of figures is the order of their cells.
- A step's title is its notebook's first heading; `result` may use `{{num:ID}}` and `{{item:ID}}`.
- A figure's caption defaults to the image's `.caption.md`.
- A figure's `short:` is optional: the words a sentence uses for it. `{{item:maps}}` is then shown as those
  words, on the Front page and in the Report, linked to the figure. Without it the whole title is shown.
- What a claim "cites" for the Draft check: every `{{num:}}` and `{{item:}}` in its statement, interpretation,
  caveats, `next` and evidence notes, plus its `evidence` entries. The lead text, sections and questions are
  checked the same way under the id `lead`.

## The findings of a Draft

One printed line for each: claim, kind, what, was -> now. A finding that belongs to no claim is listed under
"(whole Report)".

| Kind | What happened | What to do |
|---|---|---|
| `never-checked` | no re-check by the agent is stored for the claim: a new claim, a renamed id, the first export, or a claim only the user re-checked | read the claim against its numbers and figures, then re-check |
| `number-changed` | a cited number reads differently at the digits shown | look at the new value; does the statement, the comparison and the status still hold? Edit if not; re-check |
| `number-source-changed` | same digits, read from another table, row or column | confirm the cell reads the number the claim means; re-check |
| `quotes-changed` | the claim cites a number or figure it did not cite at its last check, or no longer cites one | read the claim with what it cites now; re-check |
| `number-gone` | the table, column or row is missing, several rows match, or the words cite a number no cell defines (the page shows MISSING) | reword the claim or bring the number back, then export; a re-check cannot clear it |
| `figure-data-changed` | a figure, flow or full table the claim cites was made again from different data (inputs or options other than drawing options) | Open the new image and look at it; does it still show what the claim says? Fix caption or claim if not; re-check |
| `judgement-older` | a saved file the claim rests on (for example a Names table) is older than what it was based on | read what changed in the basis; ask the user whether the saved file should be made again, or say why the claim holds as it is; re-check. Found only when the command that made the saved file wrote its Record; without it the export warns that a change of the evidence behind the file cannot be found |
| `judgement-changed` | the content of a saved file the claim rests on changed, or the claim started or stopped resting on it | read the file as it is now against the claim; re-check |
| `status-by-hand` | the status in `claims.yaml` is not the one stored at the last check | say in the note what evidence stands behind the new status; re-check |
| `claim-removed` | a claim that was checked before is no longer in `claims.yaml` | `cartoagent report recheck --removed <id> --note "..."`, only when it was taken out on purpose; never for a claim the user raised |
| `not-clean` | a required notebook is out of date, fails or reads something it does not declare; a Display item is not verified; a result was changed by hand | run or fix it (`cartoagent notebook run --out-of-date --all --runbook <name>`, `cartoagent figures verify --runbook <name>`), then export; a re-check cannot clear it |

What is not a finding: a change of drawing options only (colours, size, fonts, legend, title, labels, scale
bar, output format); a reworded claim that cites what it cited; captions; the order of claims; a new
cartoagent version; an exploration notebook.

Limits to say when they matter:

- Changed numbers and figures are found only after the notebooks ran again. Before that a changed input shows
  as `not-clean`.
- A figure made by a saved script counts as made from different data whenever the script or its command line
  changed, also when only its drawing changed. That gives a Draft more often than needed, never less.
- A figure or table made by code typed straight into a cell counts as changed whenever that notebook's code or
  inputs changed, and a hand edit of it is not found. The page marks it "made by code that is not a cartoagent
  command".
- `claims.checked.json` is a plain tracked file. An edit of it by hand is not found; its history in version
  control is the only trace. Never edit it.

## What the export writes

| Nothing pending | Something pending |
|---|---|
| `summary/results/report.html` | `summary/results/report.draft.html` |
| its Record `report.report.provenance.json` | its own Record `report.draft.report.provenance.json` |
| the round snapshot in `summary/results/report/history/` | no snapshot |
| removes the Draft and the Draft's Record | puts one line at the top of the kept `report.html` saying newer results exist; leaves that page's Record as it is |

`--out` gives another place for the Report; the Draft, the Records and the snapshots go beside it.
