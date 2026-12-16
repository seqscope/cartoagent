# The state of a Runbook is judged from what is on disk; the agent's repairs are bounded

Users may edit and run anything by hand, in any order, and then ask the agent for help. The user decided
(2026-11-14) that cartoagent therefore judges the state of a Runbook from the files on disk, never from a memory
of what cartoagent itself did.

One status command sorts every notebook and every result into one of seven (the seventh was added on
2026-11-15):

- up to date;
- the notebook was edited since its results were made;
- something it reads has changed since its results were made;
- a result was changed or deleted by hand;
- the notebook reads or writes something it does not declare
  ([0012](0012-notebooks-share-through-files.md));
- the notebook fails to run;
- a result that no notebook makes.

Three rules for the sorting (2026-11-15):

- **"Changed" means the content of a file changed** (its hash), not its date. A file re-made with the same
  content has not changed.
- **Only code cells count as an edit of a notebook.** Editing text cells alone leaves it as it was.
- **Which common notebooks are required notebooks is derived:** a required notebook must pass a clean run for
  the Runbook to be clean. A notebook in a common group is required when it makes something another notebook
  reads. The other notebooks in `common/` are exploration and may stay out of date (since ADR 0019, one
  whose file holds no outputs of a run is still run before the Runbook is handed over).

Judgement files ([0014](0014-judgements-are-not-steps.md)) are not listed as "a result that no notebook makes".

A result that was edited by hand and that its notebook cannot reproduce is reported, and the user chooses: keep it,
marked not reproducible, or overwrite it.

## Repairs

Before any repair the agent copies the `notebooks/`, `scripts/` and `results/` folders of the units of work
being repaired to a dated backup (the snapshot). `cache/` is not copied, because a re-run refills it. (Decided
2026-11-15; where the cache is kept since 2026-11-27: [0021](0021-one-cache-directory-per-runbook.md).)

- **By default** the agent may fix the needs / makes list and plain breakage (a renamed file, a path, a column
  name), and shows a diff of every cell it touched. Anything that changes what the analysis does (a threshold, a
  filter, a method, the regions compared) is proposed, and applied only on the user's word.
- **On an explicit request** ("just make it run") the agent may change whatever is needed without stopping. The
  snapshot and one list of the changes at the end are still kept. (The user did not object to this when it was
  proposed; it is treated as agreed.)

## Decided with the Report (2026-11-16)

Since [0024](0024-no-draft-report-the-export-always-writes-the-report.md) there is no Draft report. Read "makes
a Draft report" below as "gives a warning of the export", and "no re-check clears it" as "the warning stays".

- **Exploration notebooks do not count when a Report is exported.** An exploration notebook that was edited, or
  that reads something that has changed, does not make the Report a Draft report: nothing reads what it makes,
  so no claim can rest on it.
- **A kept, not-reproducible result does not make a Draft report.** A result the user chose to keep, marked not
  reproducible, is shown in the Report as a plain note that names it. Counting it as not clean would make every
  later export a Draft report for ever.
- **A result changed by hand does.** A table or image whose content is not what its step wrote is "not clean"
  for the Report ([0015](0015-notebooks-are-the-report.md)), and no re-check clears it; only running the
  notebook that makes it does.

## Open

- **The snapshot.** Where it is kept and how the user gets back to it were not decided.
- **The categories.** Not decided: whether a notebook or result can carry several categories at once (a
  notebook can be edited and also fail to run).

## Considered Options

The reasons are the writer's summary, not the user's words.

- Tracking state in a log of what cartoagent ran: rejected; the log is wrong as soon as the user edits or runs
  something by hand, which is allowed.
- Letting the agent read the notebooks and re-run what it judges necessary: rejected; that is guessing, and it
  leaves old numbers in place.
- Always re-running everything: not the default; cheap for a small Runbook, hours for one with fits. It remains
  what a clean run does.
- Overwriting a hand-edited result silently, or keeping it silently: rejected; it is reported and the user chooses.
- Letting the agent change anything by default to make a notebook run: rejected; a changed threshold or method is
  a scientific decision and is the user's.
- Forbidding the agent to touch notebooks: not chosen; plain breakage is safe to fix when every touched cell is
  shown.

## Consequences

- "Up to date" rests on the tie between a result and its parameters and input files
  ([0011](0011-notebooks-are-the-analysis.md)), so that tie, with the hash of each input file, has to be
  readable from disk. A change of the cartoagent version is reported by the status command and makes
  nothing out of date (2026-11-15).
- Loose files in a common group are listed as "a result that no notebook makes" (proposed, not confirmed by the
  user; see [0012](0012-notebooks-share-through-files.md), Open).
- A notebook that is out of date or fails, and an item failing its check, count as not clean when a Report is
  exported ([0015](0015-notebooks-are-the-report.md)).
- The status command also reports a Judgement that is older than what it was based on
  ([0014](0014-judgements-are-not-steps.md)); nothing re-runs because of it.
