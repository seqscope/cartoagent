# The Report notebook: cell forms, the words file, what the export says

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
  does not declare and every export warns about it:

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

## The words file, `summary/claims.yaml`

```yaml
title: "<the question, understandable alone>"       # also: subtitle, round, date
round: 2                             # raise each round; the Report shows what changed since the previous one
lead: |                              # a little markdown: **bold**, *italic*, `code`, [a](url), - lists
  The answer: one short paragraph of paper prose, **key phrases** bold, numbers as {{num:frac_a}}.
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
- What a claim "cites" (so that a warning of the export can name the claims it stands behind): every `{{num:}}` and `{{item:}}` in its statement, interpretation,
  caveats, `next` and evidence notes, plus its `evidence` entries. The lead text, sections and questions are
  read the same way, as "the Summary text".

## The optional parts of the page

Every key below is optional. A `claims.yaml` without them gives the page it always gave; a key that is not one
of these or of the example above is an error ("unknown key").

```yaml
kicker: "<topic> · <tissue> · <method>"          # one line above the title
key_counts:                                      # the few counts that size the study, under the lead text
  - {value: "{{num:n_donors}}", label: "donors (5 control, 5 disease)"}
  - {value: 464, label: genes}                   # a count that no table holds may be typed
source: "Preprint: <authors, year, title>, [doi](https://doi.org/...)"    # one line under them
introduction:
  question: |                 # absent: the page shows the summary of the saved prompt (runbook.yaml, prompt: summary:)
    <the background a newcomer needs, then the question that was asked>
  approach: |                 # absent: the page lists the `result:` lines of `steps:`
    <the data, then the steps taken, as prose>
  follows: |                  # "Finding 2" becomes a link to the second claim; {{claim:c2}} works too
    <the story of the findings, in order>
terms:                        # a fold "Terms used on this page" at the end of the introduction
  Program: "a group of genes found together in the same small spots of tissue"
claims:
  - id: c1
    # ... title, status, statement, evidence as above ...
    glance: "<one full sentence for the row of this claim at the top of the page>"
    strength: suggestive      # solid | suggestive | exploratory, shown beside the status
    figure: maps              # the id of one figure: shown at full width under the statement
    look: "<what to look at in it: rows, colours, the scale bar>"
    crop: "0-0.55"            # show this part of the figure's width (two numbers from 0 to 1); a click opens all
limits:                       # "What these results do not show", for the whole page
  - "**Sample size.** <one or two sentences>"
questions:                    # shown as Next steps
  - text: "<the open question, in one line>"
    claim: c1
    settles: "<what an answer would settle>"
    prompt: "<the request as the user would type it to the agent>"      # in a box with a Copy button
```

- `terms` may also be a list of `{term, meaning}`. `limits` and every text above take `**bold**`, `` `code` ``,
  links and `{{num:ID}}`.
- `figure:` must be the id of a figure or of a flow that has an image; the figure is embedded once and also
  stays in the Figures part. Its small picture leaves the claim's fold. `look` and `crop` need `figure`.
- The numbers and figures these texts cite count as cited: by the claim for `glance`, `look` and `figure`, by
  "the Summary text" for the rest.
- The page order is fixed: summary, introduction, claims, your `sections:`, figures, tables, limits, next
  steps, then changes, notebooks and provenance.

## What the export says

Every export writes the Report. It prints two kinds of lines before the line `Report written: <path>`.

**What changed** ("What changed since round N:", or "since the last export:" when `claims.yaml` names its round
and the export writes that round again). One line for each:

| Line | What to do |
|---|---|
| a number: old value -> new value | read every claim that cites it: does the statement, the comparison and the status still hold? Edit `claims.yaml` if not, export again, and tell the user what you changed |
| a new number, or one no longer quoted | nothing, when that is what you meant |
| a claim that is new or taken out, a status that changed, a statement or title that was reworded | nothing to do; say it in your report to the user. Never take out a claim the user raised |
| figures and tables that are new or taken out; next steps added or taken out | the same |

The page shows the changes since the round before under "Changes", with the old and the new words of a
statement.

**Warnings that something behind the Report is not in order.** Each names the claims it stands behind and the
command that fixes it. The page lists the same at its top. In the JSON result they are `problems`, each with a
`kind`:

| Kind | What happened | What to do |
|---|---|---|
| `number-gone` | the table, column or row is missing, several rows match, or the words cite a number no cell defines (the page shows MISSING) | point the cell at the right table, row and column, or reword what quotes the number; export again |
| `not-clean` | a required notebook is out of date, fails or reads something it does not declare; a Display item is not verified; a table or image was changed by hand after its notebook made it | run or fix it (`cartoagent notebook run --out-of-date --all --runbook <name>`, `cartoagent figures verify --runbook <name>`, or the command the warning gives), then export again |

`cartoagent report export --strict` exits 4 when there is one (the page is still written).

**Notes for the author.** The export and `report check` print a note that begins "note for the author" when
the page has no question (no `introduction: question:` and no `prompt: summary:` in `runbook.yaml`), no
`limits:`, a lead text of more than about 110 words, or more than 6 claims of which some have no `strength:`.
A note is advice: it is not shown on the page, it is not one of `problems`, and `--strict` does not count it,
neither on the export nor on `report check`.

What gives no warning: a change of drawing options (colours, size, fonts, legend, title, labels, scale bar,
output format); a reworded claim; captions; the order of claims; a new cartoagent version; an exploration
notebook. A saved file a claim rests on (for example a Names table) that is older than what it was based on is
a plain note on the page, when the command that made the file wrote its Record; ask the user whether the file
should be made again.

Limits to say when they matter:

- Changed numbers are printed only after the notebooks ran again. Before that a changed input shows as a
  `not-clean` warning.
- A figure that was made again from other data is not listed among the changes: open and look at every figure
  a claim cites after a run that changed its inputs.
- A figure or table made by code typed straight into a cell: a hand edit of it is not found. The page marks it
  "made by code that is not a cartoagent command".

## What the export writes

- `summary/results/report.html` and its Record `report.report.provenance.json` (the Record lists what was not
  in order);
- the round snapshot in `summary/results/report/history/`;
- `summary/sources.json`, the small copies in `summary/`, the Front page and the Prompt page.

It removes a `report.draft.html` and its Record that an earlier version of cartoagent left.

`--out` gives another place for the Report; its Record and the snapshots go beside it.
