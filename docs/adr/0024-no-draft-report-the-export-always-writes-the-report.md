# No Draft report; the export always writes the Report

Decided 2026-12-15. This replaces the part of [0015](0015-notebooks-are-the-report.md) on the Draft report and
the record of re-checks, and the sentences of [0011](0011-notebooks-are-the-analysis.md),
[0013](0013-state-is-judged-from-disk.md), [0014](0014-judgements-are-not-steps.md) and
[0021](0021-one-cache-directory-per-runbook.md) that rest on it. The rest of those decisions stands.

Since 0015, `cartoagent report export` wrote a Draft report (`report.draft.html`, with a banner and a mark on
each affected claim) whenever a claim was new or something behind a claim had changed, and wrote the Report only
after `cartoagent report recheck` had recorded that each such claim was read again. The first export of every
Runbook was a Draft, and so was every export after a re-run.

The user's words:

> cartoagent is annoyingly asking me to "approve" the draft before generating the final report. I think this is
> unnecessary cautious. I think everything just need to be built and updated without asking for explicit
> approval.

> There should be no draft report. Claims do not need approval. It's pointless.

## What is decided

- **`report export` always writes the Report** (`summary/results/report.html`), its Record, the snapshot of the
  round, the small copies and the pages of the Runbook. There is no Draft report: no `report.draft.html`, no
  banner, no mark on a claim, no line "newer results exist" on an older page, no list of things that wait.
- **There is no re-check.** The command `report recheck` is removed. `summary/claims.checked.json` is no longer
  read or written, the Report has no "checked by" line, and a claim has no "never checked" state.
- **The agent writes and updates the claims itself,** wording and status, when the results change, and tells the
  user afterwards what it changed. It does not ask for approval before building or updating the Report, and it
  does not hand over a draft.
- **The honesty rules stay.** A claim keeps its uncertainty, a verdict is never softened, a status says what the
  evidence supports, and every number is read from a table by a cell and checked against it.

## What replaced what

| Before | Now |
|---|---|
| A changed number, a figure made again from other data, a status or a Judgement that changed made a Draft report | The Report is written. The command prints what changed since the last export (numbers that moved, claims that are new or gone, a status or a statement that changed), and the page shows the changes since the round before under "Changes". |
| A notebook out of date or failing, a Display item failing its check, a table or image changed by hand, or a number whose row is gone made a Draft report that no re-check could clear | The Report is written, with a warning for each: printed by the command and listed in the warnings block at the top of the page, each with the command that fixes it. A number that cannot be read shows as MISSING. |
| `report export --strict` exited 4 for a Draft report | `--strict` exits 4 when the export has such a warning. The page is still written. It is for scripts that must not go on with a Report whose results are not in order. |
| `runbook check` warned about a Draft report, and gave an error for re-checks recorded in another Runbook | Neither. It still warns when there is no Report, and when a sentence quotes a number the Report does not show. |
| The Front page showed the findings of a first Draft marked "Draft", and linked a Draft that waited | The Front page shows the findings of the Report and links the Report. |

## What was kept, and why

- **The "Changes" part of the page and the printed lines on what changed.** They are information, not a gate:
  after a re-run the user sees at once which numbers moved and which claims were reworded.
- **The check of what stands behind the Report** (which notebook is out of date or fails, which Display item
  fails its check, which file was changed by hand, which number cannot be read, and which claims each of these
  stands behind). It is what the warnings are made from. A Report whose notebooks are out of date shows numbers
  that a run would change, and the reader should be told.
- **The note on a Judgement that is older than what it was based on**
  ([0014](0014-judgements-are-not-steps.md)): it stays a plain note on the page.
- **The round snapshots** and the Record of the export. The Record lists what was not in order when the page was
  written.

## Files an earlier version left

The next export removes `summary/results/report.draft.html`, its Record, and the list the export kept in the
cache (`report.pending.json`). `summary/claims.checked.json` is a tracked file of the user's Runbook: nothing
reads it, nothing reports it as a problem, and nothing deletes it; the user may delete it.

## Not changed

Names of factors, clusters and regions stay DRAFT until the user approves them (`cartoagent names approve`).
A Display item is still checked with `figures verify`, and a difference is accepted with `figures accept` only
on the user's word. The approvals for actions in the user's browser, and Promotion to a Public Runbook, are as
they were.

## Considered Options

The reasons are the writer's summary, not the user's words.

- Keeping the Draft report only for what no re-check could clear (a notebook out of date, a missing number):
  not taken; the user asked for no Draft report at all, and a warning with the command that fixes it says the
  same without holding the page back.
- Keeping `report recheck` as an optional note beside a claim: not taken; a record that nothing requires is not
  kept up, and a stale "checked" line would say more than is true.
- Removing `--strict`: not taken; a script that publishes or copies a Report needs one exit code that says
  "something behind this page is not in order".

## Consequences

- The first export of a new Runbook is the Report.
- A Report can be written while a notebook behind it is out of date. The warning at the top of the page and in
  the terminal is then the only sign; `notebook status --strict` and `runbook check` before a hand-over
  ([0019](0019-notebooks-are-handed-over-run.md)) still keep such a Report from being handed over unnoticed.
- When `claims.yaml` names its round (`round:`), an export writes that round again. The printed lines then
  compare with that round as the export before left it; the "Changes" part of the page compares with the round
  before, as it did.
