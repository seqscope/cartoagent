---
name: session-report
description: >
  Write up the findings of a cartoagent Runbook or session as a LOCAL HTML page, the Report: claims with honest
  statuses, numbers and figures defined by notebook cells, `report export`, and the Draft report until changed
  claims are read again (`report recheck`). Use for "summarize the findings", "make a report", "export the
  report", "why is it a draft", "re-check the claims", "what changed since last round".
---

# Session report (the Report)

**Scope in full.** Write up the findings of a cartoagent Runbook (or an exploratory session) as a LOCAL HTML page.
In a Runbook with notebooks this is the Report: claims with honest statuses (supported / partial / not-supported /
open) in `summary/claims.yaml`, numbers and figures defined by cells of the Report notebook, the page written by
`cartoagent report export`; when results changed since a claim was last checked it is a Draft report until the
claim is read again and `report recheck` records that with a note. Covers starting or converting a Report
(`notebook new --report`, `report convert`), the round, the findings a Draft lists, the writing rules (keep the
uncertainty, never soften a verdict), "draft names" captions, Display item marks, and the `report.yaml` route
(`report init / check / build`) with no Runbook or in the earlier layout. Use for "summarize the findings", "make a
report", "export the report", "why is it a draft", "re-check the claims", "what changed since last round", or at
the end of a round.

The page is a **local file**. Never upload or publish it (no Artifacts, gists, shared docs, S3). If sharing
seems useful, offer it in one line and wait. In the final message give the path, and say so when the page is a
Draft; do not paste the HTML.

## Which route

| The work is in | The page is made by | Read |
|---|---|---|
| a Runbook with `summary/claims.yaml` | `cartoagent report export` (the Report notebook) | this page, and [reference/cells-and-claims.md](reference/cells-and-claims.md) |
| a Runbook that has notebooks and no `summary/claims.yaml` yet | `cartoagent notebook new --report --runbook <name>`, then as above. Never write a new `report.yaml` into it: `report init` and `report build` stop there (exit 4) | the same |
| a Runbook that already had a `summary/report.yaml` before it got notebooks | `cartoagent report convert --runbook <name>` once (on the user's word), then as above; until then `report check` and `report build` keep working on that spec | *Converting*, below |
| no Runbook yet, or a Runbook of the earlier layout (one with `run.sh`) | `cartoagent report init`, `report check`, `report build` on a `report.yaml` | *The report.yaml route*, below, and [reference/spec-format.md](reference/spec-format.md) |

A Runbook with `summary/claims.yaml`, and a Runbook that has notebooks and no `summary/report.yaml`, are on the
Report route. There the Report is written only by `cartoagent report export`, which runs the notebooks and
checks every number against them. `cartoagent report build` stops (exit 4, "nothing was written: ...")
whenever its page would land in that Runbook's `summary/`, with or without a spec path; in a Runbook with
notebooks and no claims file `report init` stops the same way. Run the command the message gives; if that one
stops, tell the user what it says. `runbook check` fails on a `report.html` that the export did not write. A
page built from a spec of your own somewhere else is not the Report, and you never hand one over in its place.
An exploratory session without a Runbook: keep it in scratch; do not create a Runbook uninvited, but offer to.

## Where things live (Report route)

| What | Where | Written by |
|---|---|---|
| the words: title, lead text, context, claims with their status, sections, questions, the title, caption and group of each figure | `summary/claims.yaml` | the agent, by editing it, on the user's word |
| where each number, figure, flow and table comes from | the cells of `summary/notebooks/summary.ipynb` | the agent |
| the record of re-checks, with their notes | `summary/claims.checked.json` | `cartoagent report recheck` only; never edit it |
| the Report | `summary/results/report.html`, its Record `report.report.provenance.json` and the round snapshots in `summary/results/report/history/` | `cartoagent report export`, nothing pending |
| a Draft report | `summary/results/report.draft.html` and its own Record `report.draft.report.provenance.json` | `cartoagent report export`, something pending |
| what made each figure, flow, table and number: its file, the notebook and step, the Display item, the Judgement files a table rests on, the claims it stands behind | `summary/sources.json` (tracked; no date, no cell number, no machine path) | `cartoagent report export`; never edit it |
| the steps of the analysis, one per notebook, each with an optional `result:` line | `steps:` in `summary/claims.yaml` | the agent |
| the pages for a person's web browser: the Front page, the Prompt page; and the first cell of the Report notebook | `index.html`, `prompt.html`; the cell between cartoagent's marker comments | `cartoagent report export` and `cartoagent runbook index` (skill `runbooks`, *The pages for people*) |

`claims.yaml` holds no file path and no typed number. Its wording and statuses are Judgements: no run re-makes
them, and a person changes them by asking the agent. The notes in the Report notebook are for the reader of the
notebook; they are not carried into the Report. Its first cell is written by cartoagent (the prompt in brief and
the steps, each linked to its notebook): never edit it by hand. No note links to an `.html` page (a page opened
from inside JupyterLab does not work).

## What the page shows (Report route)

- **Figures** is the section with every figure, flow and table in full. "Display item" is said only of a kept
  image that is checked pixel by pixel. The last section is **Notebooks, in the order of a run**, each with
  the line that runs it. (On the `report.yaml` route the two sections keep their names, "Display items" and
  "Commands".)
- **"made by"** under each figure (on its card and in its enlarged view) and under each table names, as plain
  text, the notebook that made the file, the cell and the heading the step is under. A table that rests on Judgement files says so and names them. In a Runbook that has at least
  one Display item, a figure that is not one says "Rebuilt by its notebook; not pixel-checked."; a figure made
  by Free cell code says "made by code that is not a cartoagent command".
- **A number** in the words links to the row of its table and frames the cell it was read from.
- The page links to `index.html` and `prompt.html` (its top bar: Front page, Prompt, Report), and never to an
  `.ipynb`.
- **In JupyterLab** each figure, flow, table and number cell of the Report notebook ends with "Made by:", a
  link that opens the notebook that made the file.

To find the step behind an id of the Report without reading the page: `cartoagent notebook made-by <id>
--runbook <name>` (skill `runbooks`, *When the user asks to change one figure or number*).

## Each round

1. **Collect:** the user's prompt and key messages verbatim (`prompts/`), the choices written in the notes of
   the notebooks, and the tables and images the notebooks made (the `results/` folders of `common/` and `items/`).
   **Open and look at every image you will cite.** Read `cartoagent notebook status --runbook <name>` first: a notebook that
   is out of date makes a Draft, so run what is out of date before writing
   (`cartoagent notebook run --out-of-date --all --runbook <name>`; ask first when that takes long, but a
   notebook whose file holds no outputs of a run is always run, also one that nothing reads).
2. **Claims answer the questions of the prompt, and nothing else:** one per question or key message, in the
   user's words. Do not add side findings nobody asked for; tell the user about an observation of your own in
   your reply, and make it a claim only when they ask. Also fill `steps:` (one entry per notebook, in the order
   of a run; skill `runbooks`).
3. **Status, honestly:** the user's message is a hypothesis; if the evidence contradicts it, say
   `not-supported` or `partial`. Never upgrade without new evidence; never delete a claim the user raised.
4. **Numbers from tables:** every number in the words is `{{num:<id>}}`, and a cell `nb.number("<id>", <table>,
   row={...}, col="...", format="...")` reads it; exactly one row must match. A count no command writes: a
   small `metric value` table made by a step of a notebook (counts only, no statistics). Cite only files in a
   `results/` folder, never in `cache/`, and put each on the needs list of the Report notebook.
5. **Figures:** one cell for each: `nb.figure` (a Display item by `item=`, or an image of a common group by
   path), `nb.sankey`, `nb.data_table`. Its title, caption and group go in `claims.yaml` under `figures:`, with
   an optional `short:`, the words a sentence uses for the figure ("the infiltrate dot plot"). A
   saved file that claims rest on (a Names table, a table of verdicts) gets `nb.judgement(<file>,
   claims=[...])`. Then one `nb.claim("<id>")` cell for each claim, and `nb.lead()` last.
   **Each caption stands alone:** a figure can be opened by itself (enlarged, or from another page), so the
   caption says what its own figure shows. A caption that begins "As above" or "As the ..." gets a "note for
   the author" among the warnings of the export (never a finding, never a Draft): propose a full sentence to
   the user and write it on their word.
6. **Caveats:** coverage and missing labels, DRAFT factor names (AI-generated in the Catalog), how ROIs were
   chosen and how many, panel gaps, which baseline was compared. Put a caveat before the conclusion it
   undercuts. **Names:** an item made with `--draft-names` gets "draft names" in its caption and in every claim
   citing it (the figure's cell warns when the caption lacks it). Without approved names captions say
   "AI-generated name (DRAFT)" or the item shows K only. Only names the user approved (`names approve`) appear
   without a qualifier.
7. **Questions:** what the user must decide, each linked to its claim; once answered, remove it and record the
   answer where it belongs (the claim, or the note above the step it changed).
8. **Export:**
   ```bash
   cartoagent report export --runbook <name>
   ```
   It first looks at the other notebooks, also those nothing reads. When one was never run, or does not hold
   the outputs of its run, it writes no page (exit 4, "no page was written: ...") and gives the command: run
   it, then export again. When no notebook session can start (exit 5, "nothing was run: this shell may not
   open a local connection"), stop and tell the user; never write the page another way. A line "Warning: FILE
   was drawn by the script ..., not by a cartoagent command" names a figure to draw with the command when it is
   a dot plot, crosstab, Sankey, composition chart or map (`cartoagent agents figures`).
   Then it runs the Report notebook in a fresh session, only that notebook, and prints `Report: <path>` or
   `DRAFT report: <path>  (N of M claims marked)` with one line for each finding and the commands to run next.
   Fix every error and justify or fix each warning. For the next round raise `round:` in `claims.yaml`; the
   Report then shows what changed since the previous round. The export also writes `summary/sources.json` and
   brings the Front page, the Prompt page and the first cell of the Report notebook up to date (it creates the
   pages in a Runbook that has none).
9. **When it says DRAFT,** follow *A Draft report* below, then export again.
10. **Report back:** the path, whether it is the Report or a Draft (and why), status counts, changes since the
    last round, open questions, each re-check you recorded with its note, and the state of each Display item
    the page shows (and each image that is not one yet). Say where to start: `index.html` in the Runbook
    folder, opened by double-click. Offer, do not perform, any sharing.

`cartoagent report check --runbook <name>` on this route does the same without writing a page (`--numbers`
lists every number with its table, row and column; with a notebook that holds no outputs it stops with
"nothing was checked: ..." and the command to run). It does run the Report notebook, so it rewrites that
notebook's run file and stored outputs.

## A Draft report

The first export of any Report is a Draft: no claim has been checked yet, and each claim and the lead text
(id `lead`) is listed as `never-checked`. After that, a Draft means results changed since a claim was last
checked. The Draft says DRAFT at the top, at the bottom, on each claim concerned and in its file name. The
last Report stays on disk with one line at its top saying that newer results exist.

For each line the export prints (claim, kind, what, was -> now):

1. **Read the claim again against the results as they are now:** the number, the image (open it and look), the
   saved file named. Kinds and what each asks for: [reference/cells-and-claims.md](reference/cells-and-claims.md).
2. **Does the claim still stand as written?** If not, do not edit it yet: the wording and the status of a
   claim change only on the user's word. Show the user the claim as it is, the result as it is now, and the
   wording or status you propose, and wait. After their word, edit `claims.yaml` (the writing rules below
   hold) and export again, so the export lists the change. A claim that stands as written needs no question:
   go to step 3.
3. **Record the re-check, with a note for each claim:**
   ```bash
   cartoagent report recheck --runbook <name> --claim <id> --note "<what changed, and why the claim still stands or how it was changed>"
   cartoagent report export --runbook <name>
   ```
   Record one claim at a time, each after you looked at its numbers and figures as they are now.
   `--removed <id> --note "..."` is for a claim taken out on purpose. Several `--claim`/`--note` pairs,
   `--notes <file>.yaml` (id to note) and `--all` exist for claims that really were read again one by one.

Rules for the re-check:

- **The note is shown in the Report** beside the claim, with the date and "by the agent". Write one or two
  plain sentences a reader can check: what changed (old and new value), and why the status holds or changed.
- **The first export of a session stays a Draft** unless the user asks for the Report. Hand over the Draft and
  say that no claim was checked yet; do not turn it into the Report by yourself in the same turn.
- **A re-check by the agent that wrote the claim, in the same turn, is not an independent check.** When the
  user asked for the Report and you record such re-checks, say so to the user in those words, claim by claim.
  Never record one for a claim you did not read again.
- **A re-check clears only what the last export listed.** When anything changed since (the words, a number, a
  notebook), the command stores nothing and exits 4: export again, read the lines, then record.
- **It cannot clear** a notebook that is out of date or failing, a Display item failing its check
  (kind `not-clean`: run or fix it; the export prints the command), or a number whose row is gone
  (`number-gone`: reword the claim or bring the number back).
- **A changed status always costs export, re-check, export.**
- **The user's own re-check** (`--by user`, only when the user says they read the claim) is stored and shown
  as "by the user", and the page stays a Draft until the agent has re-checked the claim as well.
- Nothing on disk proves a note is true or who typed it. That is why the note must be checkable.

`cartoagent report export --strict` exits 4 for a Draft (the page is still written): for scripts that must not
go on with one. A Draft is never the page to quote from, link or promote.

## Converting

`cartoagent report convert --runbook <name>` reads `summary/report.yaml` and writes `summary/claims.yaml` and
the Report notebook (one cell for each table of numbers, figure, flow and table). `report.yaml` is left as it
is. Nothing is written when a part cannot be converted; the message names each. When the notebook that is
there holds cells that are not carried over, `summary/` is first copied to a new folder under `backups/`
(`cartoagent notebook backup --list --runbook <name>`). A small copy in `summary/` whose source the command
cannot find is named with `--figure <copy>=<image>`. Try it first with the global `--dry-run`
(`cartoagent --dry-run report convert --runbook <name>`). Afterwards export (the first export is a Draft),
compare the page with the old one, and remove the old `report.yaml` and page only on the user's word.

## The report.yaml route

For a session with no Runbook and for a Runbook of the earlier layout; never start it in a Runbook that has
notebooks (`report init` and `report build` stop there, exit 4: use `cartoagent notebook new --report`). The words, the number sources and the
paths are all in one hand-written spec ([reference/spec-format.md](reference/spec-format.md)). There is no
Draft mark and no re-check on this route: the checks below are all there is.

| What | Runbook of the earlier layout | No Runbook |
|---|---|---|
| spec | `<runbook>/summary/report.yaml` | `<scratch>/report.yaml` (`report init -o`) |
| HTML | `<runbook>/summary/report.html` | `report build -o <scratch>/report.html` |
| round snapshots | `<runbook>/summary/report/history/` | next to the HTML |
| paths in the spec | relative to the Runbook folder | relative to `base:` (`report init -o` writes `base: "."`; keep that key) |

Steps 1 to 3, 6 and 7 of *Each round* hold. Then:

```bash
cartoagent report init --runbook <name>               # first round; later edit the spec and raise round:
cartoagent report check --runbook <name> --numbers    # fix every ERROR; justify or fix each WARNING
cartoagent report build --runbook <name>
```

Every number is `{{num:<id>}}` defined in the spec by `tsv` + `row` + `col` + `format`; a literal `value:` is
flagged as unchecked. `build` re-reads every number, so on a fresh checkout make the tables first (earlier
layout: `bash run.sh`). `--keep-going` only for a preview (say so); `--no-history` for a throwaway one.

## Print items and Display items (both routes)

- **Print items:** when a figure is also a manuscript figure of the Runbook's figures manifest (skill
  `display-items`), run `cartoagent figures check --runbook <name>` and give each such figure's PASS / WARN /
  FAIL in the page. On the Report route the figure's cell also shows the print check as a warning. A failing
  print item is reported as failing, never left out silently.
- **Display items:** every image the page shows should be a Display item, so a reader can rebuild it without
  an agent (skill `display-items`, section 10). Offer it for each image; on the user's word run
  `cartoagent figures add <image>.png --runbook <name>`, then `cartoagent figures verify --runbook <name>`. An
  image of a common group may be shown and a claim may rest on it. On the Report route its cell says "It is not
  a Display item, so a new image is not compared with the old one." In a Runbook that has at least one Display
  item, the page also says beside it "Rebuilt by its notebook; not pixel-checked." and `report export` returns
  a warning for it: report it to the user. In a Runbook with no Display item, the page and the export say
  nothing about it. (On the `report.yaml` route it carries the note "not a Display item".)
  The page marks each Display item verified (with the date of the check), unchecked, differs or failed. A
  differs or failed mark stays visible: say in the caption or a caveat what differs, and never drop the image
  to hide the mark. On the Report route a Display item that is not verified also makes a Draft.
- `cartoagent figures verify` leaves `item.json` as it is when the check finds what the last check found (the
  item was verified and is verified again), so the Report notebook stays up to date. When the check says
  something new (another result, or another version of the tools) it writes `item.json`, the Report notebook
  is then out of date, and one more export brings it up to date; that export needs no new re-check.
- The export's note "N saved file(s) ... have no Record of what they were made from" asks for nothing to be
  run: a file written by hand has no Record, and a Names table or a verdicts table gets its Record from the
  command that writes it, typed in a terminal (`annotate apply --names-out`, `annotate verify --merge`), never
  from a notebook cell. Do not re-run notebooks to make the note go away.
- A saved file a claim rests on (a Names table, a table of verdicts) is compared with what it was made from
  only when the command that made it wrote its Record (`cartoagent annotate apply --names-out`, `annotate
  verify`, `roi review merge`). Without that Record `judgement-older` cannot be found for the file: the export
  prints one warning that names the files and the claims, and the page carries the same note. Tell the user
  when you see it; a change of the file itself is still found (`judgement-changed`).

## Writing rules

Two rules outrank the rest:

1. **Keep the uncertainty.** A hedge, a stated confidence, a Verifier's issue note, an open question and a class
   disagreement are content. Never drop one to make the page cleaner. A claim resting on unverified evidence says
   so in the same sentence.
2. **Never soften a verdict.** A `not-supported` claim, a NOISE Verdict, an "unclear" label or a failing check
   reads the same after every revision. Softening a negative result is worse than clutter or jargon.

Then:

- **Decision first.** Order the page by what the reader decides: the claim and its status (and any decision the user
  recorded) first, the evidence that discriminates second, context last and labelled as context. Mass and
  composition shares are context for a claim about identity, not evidence for it.
- **Define before first value.** Explain every metric, threshold and status where it first appears (in the caption
  or the sentence beside it), with the column name once in parentheses: "share outside cells
  (`unsegmented_share`)". A code shown in a figure is decoded in its caption.
- **Quote agent and user text verbatim.** An Annotator or Verifier sentence, a user's key message, a note typed on a
  review page: mark it as a quote, say whose it is, and never rewrite it to fit these rules.
- **Plain sentences.** Spell out abbreviations at first use (Dataset ids, model ids and factor numbers are the
  reader's own words). Put the action in a verb. No sentence starts with a bare "This", "It" or "There is". Cut
  "Importantly", "Notably", "It is worth noting". Name the cause instead of "driven by". One claim, then one limit,
  in separate sentences. Every recommendation names an action and who takes it.
- **After a correction, re-read only the sections it touched** and remove what the patch left behind: a stale
  neighbouring value, a sentence still arguing the old claim, a cross-reference to the old state. That pass adds no
  new number (each number it drops must survive in a table or item the page names), keeps every hedge and softens no
  verdict.

## Status

| Status | When | Minimum evidence |
|---|---|---|
| `supported` | the evidence shows it, in the regions and layers it is about | one viewed item + one number read from a table; caveats |
| `partial` | true only in some regions / layers / with a qualifier | evidence for both sides |
| `not-supported` | the evidence contradicts it | the contradicting item or number |
| `open` | not tested, or the data cannot answer it | `next:` says what would test it |

## Pitfalls

- A percentage typed into the words gets a warning: cite `{{num:}}` instead (thresholds and quotes may stay).
- A cell of the Report notebook fails when the words cite a number or figure that no cell above defined, when
  `claims.yaml` has words for a figure no cell defined, or when a row filter matches no row or several.
- A file a cell reads that is not on the needs list makes the notebook "not declared", which is not clean: a
  Draft that no re-check clears. Add the file (or a pattern for its folder) to the needs list.
- Editing a code cell of the Report notebook, or renaming a claim's id, makes a Draft; editing wording,
  captions or order in `claims.yaml` does not, as long as status and cited numbers stay.
- A result table or image edited by hand makes a Draft that no re-check clears: run the notebook that makes it.
- A figure or table made by code typed straight into a cell (not a cartoagent command or saved script) may be
  shown; the page says "made by code that is not a cartoagent command", it counts as changed whenever that
  notebook's code or any of its inputs changed, and a hand edit of it is not found.
- Over `--warn-mb` (10 MB, the Runbook size warning): lower `--max-px`, show fewer large figures. `--no-cdn`
  for flow diagrams that work fully offline.
- Statistics are never computed for the page: cite the tables cartoagent wrote.
- A status upgraded or a negative call reworded between rounds without new evidence: the round changes show
  it; restore the earlier wording.
- An image redrawn after it became a Display item: change the item by editing its notebook and verify again
  (skill `display-items`); the mark on the page is about the kept image.
- An exploration notebook (one nothing reads) that is out of date never makes a Draft; one whose file holds no
  outputs of a run stops the export until it is run or deleted. A new cartoagent version and a result kept
  though it cannot be made again do not either; the page says so in a plain note.
- Run-specific facts belong in the Runbook's `claims.yaml` and notebooks, not in this skill.
