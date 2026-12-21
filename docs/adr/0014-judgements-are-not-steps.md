# Judgements are saved files, not steps

Some parts of an analysis are not computations: the agent's Annotation of the Factors, the user's verdicts on
reviewed cells (review sheets), the names the user approved, and the wording and status of the claims. Re-running a notebook must not re-make them. The user
decided (2026-11-14) that Judgements are not runnable steps.

- A Judgement is a saved file. Cells read it as an input, and the notebook shows it read-only from the file.
- Judgement files stay where they are today (2026-11-15): names in the Runbook's `names/`, review sheets
  beside the results they refer to. The status check does not list them as "a result that no notebook makes".
- Changing a Judgement means asking the agent. Approval of names stays the user's
  ([0004](0004-annotation-agent-first-api-optional.md)); `names approve` is never a cell.
- The status command ([0013](0013-state-is-judged-from-disk.md)) reports when a Judgement is older than what it
  was based on. Nothing re-runs because of it.

## Decided with the Report (2026-11-16)

- **The Verifier's Verdicts are Judgements too** (the glossary's Verdict, recorded in the verdicts table), beside
  the user's own verdicts on reviewed cells. The Records of the commands that write them (`annotate verify`,
  `roi review`) store the hash of each input, so the status command can tell when one is older than what it was
  based on, as it does for names.
- **The wording and status of the claims are one saved file,** `summary/claims.yaml`, beside the Report notebook.
  It holds everything a person wrote for the Report (title, lead text, claims with their status, captions,
  questions) and no file path and no typed number. The Report notebook shows each claim read-only from it; the
  agent changes it by editing the file when asked.
- **The record of re-checks is a second saved file,** `summary/claims.checked.json`, written only by the
  re-check command ([0015](0015-notebooks-are-the-report.md)). (Removed by
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md): there is no re-check, and the file is no
  longer read.)
- **A claim rests on a Judgement** when a cell of the Report notebook says so, when one of its numbers or figures
  is read from the Judgement file, or when a notebook behind its numbers and figures needs the file. A
  Judgement older than its basis that no claim rests on is listed for the whole Report.

## Open

Nothing is open.

## Considered Options

The reasons are the writer's summary, not the user's words.

- Re-running everything, Annotation included: rejected; in the survey the agent's Annotation of the example
  Runbook took about 14 minutes, and a re-run would replace names and verdicts the user had already reviewed.
- Judgements as a kind of step that re-runs only when asked: not chosen; a cell that sometimes runs and sometimes
  does not makes a clean run ([0011](0011-notebooks-are-the-analysis.md)) mean two things.
- Keeping Judgements out of the notebooks altogether: not chosen; the notebook shows them, read-only, so a reader
  sees which names and verdicts the numbers rest on.

## Consequences

- A clean run never calls an Annotator and never changes a Names table or a Labels store.
- A Judgement older than its basis is a substantial change for the Report
  ([0015](0015-notebooks-are-the-report.md)): the affected claims are marked until the agent has re-checked them.
  So is a Judgement file whose own content changed since the claim was last re-checked. (Since
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md) nothing is marked and nothing is
  re-checked: the Report says in a plain note that the Judgement is older than what it was based on.)
- The Names table and the Labels store keep their formats; they become inputs that notebooks
  declare under "needs" ([0012](0012-notebooks-share-through-files.md)).
