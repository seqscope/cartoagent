# The notebooks are the report; unchecked substantial changes make it a draft

> **Superseded in part (2026-12-15)** by [0024](0024-no-draft-report-the-export-always-writes-the-report.md):
> there is no Draft report and no re-check any more, and `report export` always writes the Report. What this
> page says about the Draft report, `report recheck`, `claims.checked.json` and `report.draft.html` is kept as
> the history of the decision; the sections it concerns are marked. Everything else stands: the notebooks are
> the report, `claims.yaml` holds the words, numbers are read by cells, and the export runs the Report notebook
> clean.

Until now a Runbook's HTML report was built from a hand-written spec (`report.yaml`): claims with a status, numbers
re-read from tables, and images. With notebooks as the analysis ([0011](0011-notebooks-are-the-analysis.md)) that
spec would be one more description of the same results. The user decided (2026-11-14) that the notebooks are the
report.

- **One Report notebook per Runbook** states the findings: claims, each with a status; numbers filled in by cells
  that read result tables, never typed; figures shown by pointing to Display items, each with its caption and a
  link to the item's notebook.
- **The HTML Report is made on request,** by running the Report notebook clean and exporting it to a local file.
  Nothing is uploaded. The Report notebook is in `summary/notebooks/` and the exported file in
  `summary/results/` ([0012](0012-notebooks-share-through-files.md)); the exported file is tracked in git by
  default, and the user can opt out (2026-11-15).
- **`report.yaml` goes away.** The one in the existing Runbook is converted.
- **The checks move, they are not dropped.** Draft-name labels and the print checks go into the helper functions
  the notebooks call.

## Substantial changes and the Draft report

> Superseded by [0024](0024-no-draft-report-the-export-always-writes-the-report.md). The Report is always
> written. A change of the first four kinds below is printed by the export and shown under "Changes"; the last
> kind ("not clean") and a number whose row is gone are warnings, each with the command that fixes it.

A change is substantial when any one of these holds:

- a number quoted in a claim changed at the digits displayed, or its row is gone;
- a figure supporting a claim was re-made from different data (its inputs differ, not only its drawing options);
- a Judgement is older than what it was based on ([0014](0014-judgements-are-not-steps.md));
- a claim's status was changed by hand;
- anything is not clean: a notebook out of date or failing, or an item failing its check
  ([0013](0013-state-is-judged-from-disk.md)).

Not substantial: a change of drawing options only; a wording edit that leaves status and numbers as they were;
notes, captions and order. Editing only text cells does not count as changing a notebook
([0013](0013-state-is-judged-from-disk.md), 2026-11-15), so such an edit of the Report notebook leaves it clean.

When substantial changes exist and the agent has not re-checked the affected claims, the export is a Draft report:
a large warning banner at the top and the bottom, a mark on each affected claim saying what changed, and "draft"
in the file name. The unmarked Report is produced only when nothing substantial is pending. When the agent
re-checks a claim, that re-check is recorded.

## Decided when the Report was built (2026-11-16)

These points were open, or were not foreseen, when the decision above was taken.

- **How the page is made.** The page is drawn by the renderer the `report.yaml` page already used, from what the
  cells of the Report notebook found in a clean run. The notebook file itself is not converted to HTML: that
  would lose the flow diagrams drawn in the page, the sortable tables, the image compare and the changes from
  round to round.
- **Where a claim's wording and status are kept.** In one saved file, `summary/claims.yaml`
  ([0014](0014-judgements-are-not-steps.md)), with the lead text, the questions and the title and caption of
  each figure. The cells of the Report notebook hold everything that points at results: which table, row and
  column a number comes from, which item or file a figure is. The Report notebook shows each claim read-only;
  its text cells are notes for its reader and do not go into the Report. The cost, stated plainly: the id of a
  number or figure is written in two files, the cell that defines it and the words that use it. No path and no
  number is repeated, and the cells fail when the two files do not agree. Words in cells were not chosen,
  because every wording edit would then be a notebook edit and so a Draft report.
- **The values of a claim's status:** supported, partial, not-supported, open.
- *(The six points from here to "The last Report while a Draft report is the newest export", and the names
  `report recheck`, `claims.checked.json` and `report.draft.html` below, are superseded by
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md).)*
- **The record of a re-check.** One command records it, in the saved file `summary/claims.checked.json`: for
  each claim the date, who recorded it, a required note, and what the claim rested on at that moment (its
  status, the numbers as displayed, a hash of the data behind each figure, the hash of each Judgement file and
  of its basis). The Report shows the note beside the claim. The agent may record a re-check on its own during
  a round and says so in its reply.
- **A re-check clears only what an export has shown.** When anything changed since the last export, the
  re-check is refused until the export has run again. It never clears "not clean" (a notebook out of date or
  failing, an item failing its check, a result changed by hand) or a number whose row is gone: those are run,
  fixed or reworded.
- **How "a claim's status was changed by hand" is found.** The status in `claims.yaml` is compared with the
  status stored at the claim's last re-check. Any status that no re-check stands behind counts as changed by
  hand, whoever typed it.
- **A claim that was never re-checked makes a Draft report** (a new claim, or a renamed id). So the first export
  of every Report is a Draft report.
- **Who may clear the Draft.** Only the agent's re-check. A re-check recorded by the user is stored and shown in
  the Report as the user's, and the page stays a Draft report until the agent has re-checked the claim too.
  (The build plan recommended that the user's re-check also clear it; that was not taken.) The command cannot
  prove who typed it.
- **Figures that are not Display items.** A claim may rest on an image, flow or table of a common group. The
  Report shows it with the note "not a Display item".
- **Drawing options against data.** There is one written list of drawing options (colours, size, fonts, legend,
  title, labels, scale bar, output format). Every other option of a step counts as data, so an option the list
  does not know makes a Draft report too often and never hides a change. For a figure made by a saved script,
  any change of the script or of its command line counts as a change of the data.
- **The last Report while a Draft report is the newest export.** It stays on disk, with one visible line at its
  top saying that newer results exist, so links to it keep working. The Draft report is not put on the docs
  site. The next export with nothing pending removes the Draft report.
- **The README's small image copies** stay in `summary/` and are written by the export, named on each figure's
  cell, and written again only when the image changed. A file of that name that the tool did not write is left
  as it is.
- **The print checks.** The cell of a figure runs the figures manifest's own print check for a figure the
  manifest lists and shows the result as a warning; `figures check` stays as it is.
- **The `report.yaml` route stays** for a page with no Runbook and for a Runbook of the earlier layout, and in a
  Runbook with notebooks until its `report.yaml` is converted. `report.yaml` goes away only in a Runbook that
  has the Report notebook's words file.
- **Names.** Commands `report export`, `report recheck`, `report convert`; files `claims.yaml`,
  `claims.checked.json`, `report.draft.html`; cells `nb.number`, `nb.figure`, `nb.sankey`, `nb.data_table`,
  `nb.judgement`, `nb.claim`, `nb.lead`. The notebook is called the Report notebook and is made with
  `notebook new --report`; its folder `summary/` and its file `summary.ipynb` keep their names.
- **What the export runs, exploration notebooks, results kept as not reproducible, results of free cell code:**
  see [0011](0011-notebooks-are-the-analysis.md) and [0013](0013-state-is-judged-from-disk.md).

(Superseded by [0024](0024-no-draft-report-the-export-always-writes-the-report.md): the file is no longer
read.) What the disk cannot show: `claims.checked.json` is a plain tracked file. An edit of it by hand makes a change
pass as checked, and only its history in version control shows it. Nothing checks that a note is true.

## Open

- **How long one export may take.** The plan allowed 15 seconds on the example Runbook. One export there takes
  about 13 seconds when nothing changed and about 18 seconds when every small image copy is written again; most
  of that time is spent encoding images. Whether that is acceptable, or the images are to be encoded once and
  reused, is not decided.
- **A Judgement with no Record.** A claim that rests on a Judgement file for which no Record exists (the command
  that wrote it ran before Records stored the basis) cannot be found older than its basis. Whether such a
  Judgement is to be made again before a Report counts, or is noted in the page, is not decided.

## Considered Options

The reasons are the writer's summary, not the user's words.

- Keeping the report built from `report.yaml`, with a last notebook step that builds it: rejected; the spec repeats
  what the notebooks already hold and has to be kept in step by hand.
- Exporting the executed notebooks without the report's checks: rejected; the checks are kept by moving them into
  the helper functions.
- Typing numbers into the text: rejected; a typed number drifts from its table.
- Refusing nothing and marking nothing after a partial re-run: rejected; old claims would stand beside new numbers
  with no sign of it.
- Treating every change as substantial: rejected; drawing options, wording, captions and order do not change what
  a claim rests on, and marking them would make the draft mark meaningless.

## Consequences

- "Report" now means the export of the Report notebook; the Summary of a Runbook (the small tracked part of its
  results) is not the Report notebook. What the Summary means in the layout of 2026-11-15 is not decided
  ([0012](0012-notebooks-share-through-files.md), Open).
- `CLAUDE.md` said to summarize findings as an HTML report in `summary/`. With the Report notebook built, its
  wording becomes: export the Report (`cartoagent report export`) and give its path; say so when it is a Draft. (There is no Draft since
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md).)
- The Report notebook comes last in the build order, after the notebooks and the interactive map.
