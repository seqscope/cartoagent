---
name: session-report
description: >
  Write up the findings of a cartoagent Runbook or session as a LOCAL HTML page, the Report: claims with honest
  statuses, numbers and figures defined by notebook cells, written and updated by `report export` with no
  approval step. Use for "summarize the findings", "make a report", "export the report", "update the report",
  "what changed since last round", "why does the export warn".
---

# Session report (the Report)

**Scope in full.** Write up the findings of a cartoagent Runbook (or an exploratory session) as a LOCAL HTML page.
In a Runbook with notebooks this is the Report: claims with honest statuses (supported / partial / not-supported /
open) in `summary/claims.yaml`, numbers and figures defined by cells of the Report notebook, the page written by
`cartoagent report export`. Every export writes the Report: there is no draft of it and nothing to approve. You
write and update the claims yourself when the results change, and tell the user afterwards what you changed.
Covers starting or converting a Report (`notebook new --report`, `report convert`), the round, what the export
prints (what changed, and warnings when something behind the Report is not in order), the writing rules (keep
the uncertainty, never soften a verdict), "draft names" captions, Display item marks, and the `report.yaml`
route (`report init / check / build`) with no Runbook or in the earlier layout. Use for "summarize the
findings", "make a report", "export the report", "update the report", "what changed since last round", "why
does the export warn", or at the end of a round.

The page is a **local file**. Never upload or publish it (no Artifacts, gists, shared docs, S3). If sharing
seems useful, offer it in one line and wait. In the final message give the path, and name each warning the export gave about
results that are not in order; do not paste the HTML.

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
| the words: title, lead text, context, claims with their status, sections, questions, the title, caption and group of each figure | `summary/claims.yaml` | the agent, by editing it (no approval needed; say afterwards what changed) |
| where each number, figure, flow and table comes from | the cells of `summary/notebooks/summary.ipynb` | the agent |
| the Report | `summary/results/report.html`, its Record `report.report.provenance.json` and the round snapshots in `summary/results/report/history/` | `cartoagent report export`, every time |
| what made each figure, flow, table and number: its file, the notebook and step, the Display item, the Judgement files a table rests on, the claims it stands behind | `summary/sources.json` (tracked; no date, no cell number, no machine path) | `cartoagent report export`; never edit it |
| the steps of the analysis, one per notebook, each with an optional `result:` line | `steps:` in `summary/claims.yaml` | the agent |
| the pages for a person's web browser: the Front page, the Prompt page; and the first cell of the Report notebook | `index.html`, `prompt.html`; the cell between cartoagent's marker comments | `cartoagent report export` and `cartoagent runbook index` (skill `runbooks`, *The pages for people*) |

`claims.yaml` holds no file path and no typed number. Its wording and statuses are Judgements: no run re-makes
them. You write them, and you update them when the results change (*Keeping the claims up to date*, below). The notes in the Report notebook are for the reader of the
notebook; they are not carried into the Report. Its first cell is written by cartoagent (the prompt in brief and
the steps, each linked to its notebook): never edit it by hand. No note links to an `.html` page (a page opened
from inside JupyterLab does not work).

## What the page shows (Report route)

The page reads from the answer down to the record of the work, in this order. A part in *italics* is shown
only when `claims.yaml` gives its key (*The optional parts*, below); a file without those keys gives the page it
always gave.

1. **Summary: the top answers the question.** *The kicker* (one line: topic, tissue, method), the title, the
   subtitle, then the lead text as the answer in large type, and beside it **Claims at a glance**: one row per
   claim with its title, *one sentence (`glance:`)* and its status as a coloured tag that always carries its
   word (Supported, Partial, Not supported, Open); a click goes to the claim. Under them *the key counts* and
   *the source line*. The Dataset rows and `context:` are folded under "Datasets and context".
2. **Introduction,** for a reader who was not in the session: **The question**, **The approach**, **What
   follows**, and *the terms* in a fold. When `introduction:` has no `question:`, the summary of the saved
   prompt (`prompt: summary:` of `runbook.yaml`) stands there; when it has no `approach:`, the `result:` lines
   of `steps:` stand there as a list. Written prose reads better than either.
3. **The claims,** each with its number, title, status tag, *strength tag* and statement, then *its figure at
   full width on a white plate with the line that says what to look at*. Evidence, interpretation, caveats and
   next steps are folded under one line and open on a click, or when the claim is opened by a link (from the
   glance rows, the Front page, "Finding 2" in the introduction, or another claim). So the statement must make
   sense without the fold.
4. Your own `sections:`, then **Figures** and **Tables**.
5. *What these results do not show* (`limits:`), then **Next steps** (`questions:`); *a step with a `prompt:`
   shows it in a box with a Copy button*.
6. The record of the work: Changes, Notebooks, Provenance.

More about the parts:

- The bar at the top lists the parts of the page and marks the one in view. Its button switches between the
  light and the dark theme; the page starts in the system's setting and the three pages share the choice.
  Every figure stands on a white plate in both themes; a click enlarges it.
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
   **Open and look at every image you will cite.** Read `cartoagent notebook status --runbook <name>` first: the Report
   shows the results as they are on disk, and the export warns about each notebook that is out of date, so run
   what is out of date before writing
   (`cartoagent notebook run --out-of-date --all --runbook <name>`; ask first when that takes long, but a
   notebook whose file holds no outputs of a run is always run, also one that nothing reads).
2. **Claims answer the questions of the prompt, and nothing else:** one per question or key message of the
   user, keeping their terms; the title states what was found (*Writing rules*). Do not add side findings nobody asked for; tell the user about an observation of your own in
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
   the author" among the warnings of the export: write a full sentence in its place.
6. **Caveats:** coverage and missing labels, DRAFT factor names (AI-generated in the Catalog), how ROIs were
   chosen and how many, panel gaps, which baseline was compared. Put a caveat before the conclusion it
   undercuts. **Names:** an item made with `--draft-names` gets "draft names" in its caption and in every claim
   citing it (the figure's cell warns when the caption lacks it). Without approved names captions say
   "AI-generated name (DRAFT)" or the item shows K only. Only names the user approved (`names approve`) appear
   without a qualifier.
7. **Questions:** what the user must decide or could ask next, each linked to its claim. The page shows them
   as **Next steps**, so write each as something the user can act on, with `prompt:` (the request as the user
   would type it to you, complete enough to paste) and `settles:` (one line: what an answer would settle).
   Once answered, remove it and record the answer where it belongs (the claim, or the note above the step it
   changed).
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
   Then it runs the Report notebook in a fresh session, only that notebook, writes the page and prints
   `Report written: <path>`. Before that line it prints what changed since the last export (each number that
   moved with its old and new value, each claim that is new, gone, or whose status or statement changed), and a
   warning for each thing behind the Report that is not in order, with the command that fixes it (*When the
   export warns*, below). Fix every error and justify or fix each warning. A round is one hand-over to the
   user: exports within a round write the same round again. When you start on a new request after a Report was
   handed over, raise `round:` in `claims.yaml` by one; the Report then shows under "Changes" what changed
   since the previous round. The export also
   writes `summary/sources.json` and brings the Front page, the Prompt page and the first cell of the Report
   notebook up to date (it creates the pages in a Runbook that has none).
9. **Read what it printed.** For each number that moved and each warning, do what *Keeping the claims up to
   date* and *When the export warns* say, then export again.
10. **Report back:** the path, status counts, what changed since the last round, every claim whose wording or
    status you changed in this round (old and new, and why), each warning that is left, open questions, and the
    state of each Display item the page shows (and each image that is not one yet). Say where to start:
    `index.html` in the Runbook folder, opened by double-click. Offer, do not perform, any sharing.

`cartoagent report check --runbook <name>` on this route does the same without writing a page (`--numbers`
lists every number with its table, row and column; with a notebook that holds no outputs it stops with
"nothing was checked: ..." and the command to run). It does run the Report notebook, so it rewrites that
notebook's run file and stored outputs.

## The optional parts

All are keys of `claims.yaml` (the same keys work in a `report.yaml`); the full list with an example is in
[reference/cells-and-claims.md](reference/cells-and-claims.md). Write them for every Report that someone other
than you will read. The lengths are advice, not limits: some analyses are long and some short.

| Key | What to write |
|---|---|
| `kicker` | one line above the title: topic, tissue, method |
| `key_counts` | three or four counts that size the study, `{value, label}` each (donors, sections, genes); a value may be `{{num:<id>}}` |
| `source` | one line: the study or data the page is about, with a link |
| `introduction: question` | the background a newcomer needs in two or three sentences, then the question or questions that were asked |
| `introduction: approach` | the data, then the steps taken, as prose: what was compared with what and how it was checked. No file names and no step numbers |
| `introduction: follows` | the story of the findings in their order, one clause each. Write "Finding 2" (the page makes it a link to the second claim) or `{{claim:<id>}}` |
| `terms` | `term: meaning` for each word a biologist outside the group would not know |
| claim `glance` | one full sentence that gives the result with its main number; it stands under the title in the strip at the top |
| claim `strength` | `solid`, `suggestive` or `exploratory`: how far to trust the claim, judged by independent donors, samples or sections. It is not the status: a claim can be Supported and still exploratory. Give it to every claim or to none |
| claim `figure`, `look`, `crop` | the id of the one figure that carries the claim; `look` says what to look at in it (which row, which colour means what, the scale bar); `crop: "0-0.55"` shows that part of its width when only some panels matter, and a click opens the whole figure. Without `figure:` the claim's figures stay small pictures in its fold |
| `limits` | what the results do not show, for the whole page: each entry `**A short name.** One or two sentences.` (sample size, what was not tested, names not reviewed, how the comparison differs from the study's). A caveat of one claim stays in that claim's `caveats` |
| question `prompt`, `settles` | step 7 of *Each round* |

`cartoagent report export` and `report check` add a "note for the author" among their notes when the page has
no question (no `introduction: question:` and no summary of the prompt in `runbook.yaml`), no `limits:`, a lead
text of more than about 110 words, or more than 6 claims of which some have no `strength:`. A note stops
nothing and is not shown on the page; do what it says, or tell the user why not.

## Keeping the claims up to date

The Report is built and updated without asking: no claim, no wording and no status waits for an approval, and
there is no draft of the Report. That makes it your job to keep the words true.

1. **After every run that changed results, export** and read the lines under "What changed since ...".
2. **For each number that moved and each figure that was made again, read the claims that quote it** against
   the results as they are now: the number in its table, the image (open it and look), the saved file named.
3. **Does the claim still say what the evidence shows?** If it does, leave it. If it does not, edit
   `claims.yaml` yourself: the statement, the evidence, the caveats and, when the evidence no longer supports
   it, the status (the table under *Status*, and the two writing rules that outrank the rest). Export again.
4. **Tell the user afterwards what you changed,** claim by claim: the old and the new wording or status, the
   number or figure that caused it. Do this in your reply; do not ask first and do not wait.

What stays as it was:

- **A status follows the evidence, never the wish.** Lower it when a result stops supporting the claim; raise
  it only when new evidence supports it. Never delete a claim the user raised.
- **A scientific choice is still the user's:** which Dataset, model or region, how to group, what a factor is
  called (names stay DRAFT until the user approves them). Ask about those as before; do not ask about the
  wording or the status of a claim.

## When the export warns

The page is always written. Some warnings say that something behind the Report is not in order; each names the
claims it stands behind and the command that fixes it:

| The warning says | What to do |
|---|---|
| a notebook is out of date, or its last run failed | run it (`cartoagent notebook run <notebook> --runbook <name>`, or `--out-of-date --all`), then export again |
| a Display item fails its check, or was not checked | `cartoagent figures verify <item> --runbook <name>`; look at the difference; `figures accept` only on the user's word |
| a table or image was changed by hand after its notebook made it | run the notebook that makes it, then export again |
| a number could not be read (the page shows MISSING) | point its cell at the right table, row and column, or reword what quotes it |

Do not hand over a Report with such a warning without saying so: name each one that is left, in plain words.
`cartoagent report export --strict` exits 4 when the export gave such a warning (the page is still written):
for scripts that must not go on with a Report whose results are not in order.

A Runbook made with an earlier version may hold `summary/results/report.draft.html` (the next export removes
it) and `summary/claims.checked.json` (no longer read; it may be deleted).

## Converting

`cartoagent report convert --runbook <name>` reads `summary/report.yaml` and writes `summary/claims.yaml` and
the Report notebook (one cell for each table of numbers, figure, flow and table). `report.yaml` is left as it
is. Nothing is written when a part cannot be converted; the message names each. When the notebook that is
there holds cells that are not carried over, `summary/` is first copied to a new folder under `backups/`
(`cartoagent notebook backup --list --runbook <name>`). A small copy in `summary/` whose source the command
cannot find is named with `--figure <copy>=<image>`. Try it first with the global `--dry-run`
(`cartoagent --dry-run report convert --runbook <name>`). Afterwards export,
compare the page with the old one, and remove the old `report.yaml` and page only on the user's word.

## The report.yaml route

For a session with no Runbook and for a Runbook of the earlier layout; never start it in a Runbook that has
notebooks (`report init` and `report build` stop there, exit 4: use `cartoagent notebook new --report`). The words, the number sources and the
paths are all in one hand-written spec ([reference/spec-format.md](reference/spec-format.md)). The checks below are all there is on this route: its build does not look at notebooks.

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
  to hide the mark. On the Report route a Display item that is not verified also gives a warning of the export.
- `cartoagent figures verify` leaves `item.json` as it is when the check finds what the last check found (the
  item was verified and is verified again), so the Report notebook stays up to date. When the check says
  something new (another result, or another version of the tools) it writes `item.json`, the Report notebook
  is then out of date, and one more export brings it up to date.
- The export's note "N saved file(s) ... have no Record of what they were made from" asks for nothing to be
  run: a file written by hand has no Record, and a Names table or a verdicts table gets its Record from the
  command that writes it, typed in a terminal (`annotate apply --names-out`, `annotate verify --merge`), never
  from a notebook cell. Do not re-run notebooks to make the note go away.
- A saved file a claim rests on (a Names table, a table of verdicts) is compared with what it was made from
  only when the command that made it wrote its Record (`cartoagent annotate apply --names-out`, `annotate
  verify`, `roi review merge`). With that Record the page notes when the file is older than what it was made
  from. Without it nothing can say so: the export prints one warning that names the files and the claims, and
  the page carries the same note. Tell the user when you see it.

## Writing rules

Two rules outrank the rest:

1. **Keep the uncertainty.** A hedge, a stated confidence, a Verifier's issue note, an open question and a class
   disagreement are content. Never drop one to make the page cleaner. A claim resting on unverified evidence says
   so in the same sentence.
2. **Never soften a verdict.** A `not-supported` claim, a NOISE Verdict, an "unclear" label or a failing check
   reads the same after every revision. Softening a negative result is worse than clutter or jargon.

Then, the voice. The page is read by a scientist who was not in the session and uses it to choose the next
request. Write it as the abstract and the Results section of a good paper:

- **The title is the question,** understandable alone ("Which reported effects of the disease appear in the
  spatial data?"), not a label of the work done. `subtitle:` is one sentence: what was compared with what.
- **The lead is the answer:** one short paragraph (about 110 words at most) in connected sentences, past tense
  for what was observed, the biology as the subject, "we" where natural. Put `**bold**` on the two or three
  key phrases; the page sets them in the accent colour. Methods, thresholds and counts of what was run belong
  in `context:`, a section or a claim's fold, not in the lead.
- **Each claim's title states the result** ("Neurons are preserved in donors with dementia"), and its
  **statement is two to four sentences** with one or two numbers a sentence. Details (more numbers, source
  tables, how it was computed) go to `evidence`, `interpretation` and `caveats`, which the page folds. More
  than about six claims is a sign that some are details of others.
- **The reader was not in the session.** The introduction says what the question was, what was done and what
  story follows; `terms:` defines the words of the group. Nothing on the page may need the conversation to be
  understood.
- **No tallies as prose and no fragments.** Not "Of five claims tested, two hold, one holds in part, one runs
  the other way, and one cannot be checked with this dataset." Not "Same number, 28 genes shifted." Write the
  finding: "Fast-spiking interneurons were as abundant in dementia as in controls, but 28 of their genes
  changed expression."
- **No codes in running text:** no step numbers, file names, model ids, mode names or internal labels; name
  the thing in words, and give a model or factor id once, in parentheses, where the reader needs it to find
  the thing. Say which study, Dataset or model before "the preprint", "the dataset", "the model". Define each
  term a biologist outside the group would not know.
- **Results, not procedure:** say what was found where a result belongs, not what was run. No stacked hedges:
  one hedge, placed on the claim it limits. "in four of the five donors", not "4/5 donors".
- **Strength comes from independent donors, samples or sections,** not from small p values on units that are
  not independent. A negative result is a finding. Say once, in a caveat, that draft (AI-written) names are
  unreviewed.
- **Check absence and quantifiers:** a statement that something is absent, and the words most, every, never,
  are checked against the tables before they are written.
- **Conciseness over completeness:** some analyses are long and some short, but every page leads with the
  answer and folds the detail.

Then the order and the wording of the parts:

- **Decision first.** Order the page by what the reader decides: the claim and its status (and any decision the user
  recorded) first, the evidence that discriminates second, context last and labelled as context. Mass and
  composition shares are context for a claim about identity, not evidence for it.
- **Define before first value.** Explain every metric, threshold and status where it first appears (in the caption
  or the sentence beside it), with the column name once in parentheses: "share outside cells
  (`unsegmented_share`)". A code shown in a figure is decoded in its caption.
- **Quote agent and user text verbatim.** An Annotator or Verifier sentence, a user's key message, a note typed on a
  review page: mark it as a quote, say whose it is, and never rewrite it to fit these rules.
- **Plain sentences.** Spell out abbreviations at first use. Put the action in a verb. No sentence starts with a bare "This", "It" or "There is". Cut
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
- A file a cell reads that is not on the needs list makes the notebook "not declared", which is not clean: the
  export warns about it every time. Add the file (or a pattern for its folder) to the needs list.
- A result table or image edited by hand gives a warning at every export until the notebook that makes it
  is run again.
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
- An exploration notebook (one nothing reads) that is out of date gives no warning of the export; one whose
  file holds no outputs of a run stops the export until it is run or deleted. A new cartoagent version and a
  result kept though it cannot be made again give no warning either; the page says so in a plain note.
- Run-specific facts belong in the Runbook's `claims.yaml` and notebooks, not in this skill.
