# Several notebooks per Runbook, sharing only through files; the order of work is derived and checked

With the notebook as the analysis ([0011](0011-notebooks-are-the-analysis.md)), the user decided (2026-11-14) how
a Runbook is cut into notebooks and how cartoagent knows which depends on which. The layout below is the user's
decision of 2026-11-15.

- **Layout of a Runbook.** Every unit of work has the same four folders: `notebooks/` (the notebooks),
  `scripts/` (saved scripts), `results/` (what the unit produces for others) and `cache/` (working files a
  re-run refills, never tracked). (Amended 2026-11-27 by [0021](0021-one-cache-directory-per-runbook.md): `cache` in a unit is a link into one
  cache directory of the Runbook, and a unit also has `previews/`.)

  ```
  runbooks/<name>/
    README.md  runbook.yaml  prompts/  names/      as before
    common/<group>/   notebooks/ scripts/ results/ cache/
    items/<name>/     notebooks/ scripts/ results/ cache/   item.json  rebuild.sh
    summary/          notebooks/ scripts/ results/ cache/
  ```

  - `common/<group>/` holds set-up, exploration and shared results. There can be several groups, added as the
    request evolves, and a later group may read an earlier group's results.
  - `items/<name>/` is one Display item; its `results/` holds the item itself (image, caption, table), ready to
    copy ([0011](0011-notebooks-are-the-analysis.md)).
  - `summary/` holds the Report notebook, with the exported Report in `summary/results/`
    ([0015](0015-notebooks-are-the-report.md)).

  This replaces the Runbook's top-level `results/` and an item's `inputs/`.
- **What is tracked** (2026-11-15). `cache/` never. An item's `results/` and the exported Report are tracked by
  default, and the user can opt out. A common group's `results/` is tracked when small and left out when large.
  A fresh clone therefore has the items; a common group whose results were left out has to be re-run before an
  item that reads it can be rebuilt ([0011](0011-notebooks-are-the-analysis.md)).
- **Names of common groups and items carry a number and a description** (2026-11-15), for example
  `common/01-regions`, `common/02-de-lesion`, `items/01-factor-maps`. The number is the order in which the group
  or item was added, so the user can see what came first. It never changes: a new group gets the next number even
  when it reads less than an older one, and nothing is renumbered. The order in which things run still comes from
  what each reads. A group whose place in the order is naturally unclear may go without a number. An item's number
  is not its figure number, which stays in the figures manifest and may change.
- **Several notebooks per Runbook.** A shared-step notebook lives in a common group, covers one piece of work
  that several Display items or later groups use, and writes named result files. Each Display item has one small
  notebook in `items/<name>/notebooks/` that reads the result files it needs and draws the item.
- **Who reads what.** A later common group may read an earlier group's results, an item reads the results of
  common groups, and the summary shows the items. (A fixed order is proposed, not confirmed; see Open.)
- **Notebooks share only through files,** never through variables in memory.
- **The dependency graph is derived by cartoagent, not kept by hand.** Each notebook declares what it needs and
  what it makes in its first cell, and cartoagent checks that declaration against what the run really read and
  wrote, warning on a mismatch.
- **After an edit** the edited notebook re-runs. Only an edit of a code cell counts; editing text cells alone
  does not change a notebook (2026-11-15). cartoagent then shows what else is out of date, with a rough time
  for each, and re-runs those on the user's word (all, or the ones chosen).
- **Out-of-date figures are marked,** in `figures status` and in the Report. The previous version of a figure is
  kept until the new one is accepted, with old and new shown side by side. The new one waits in the item's
  `cache/` and replaces the one in `results/` only when it passes the check or the user accepts it
  (2026-11-15). A failed Step leaves the old result in place.
- **A Display item can be verified and out of date at once** (2026-11-15): verified against its own notebook,
  and out of date because a result it reads has changed. The mark is separate from the check states (unchecked,
  verified, differs, failed).

## Open

- How the files a run really read and wrote are observed is not decided here.
- **Which status categories count as out of date.** The category "something it reads has changed since its
  results were made" ([0013](0013-state-is-judged-from-disk.md)) is out of date. It was not decided whether
  "the notebook was edited" and "a result was changed or deleted by hand" also count as "out of date".
- **What in a common group must come from a notebook** (proposed, not confirmed by the user): every file in a
  common group's `results/` that an item or another group reads is made by a notebook of that group that passes
  a clean run. Anything else in `common/` may stay loose and is only listed by the status check as "a result no
  notebook makes" ([0013](0013-state-is-judged-from-disk.md)). Until this is settled it is also not decided
  what `figures add` does when the new item reads a common result that no notebook makes (refuse, or write the
  missing common notebook from the Records): a clean run could not re-make that result
  ([0011](0011-notebooks-are-the-analysis.md)).
- **Items and each other, and the order** (proposed, not confirmed by the user): items never read from each
  other; something two items need moves to `common/`, so that an Item folder together with `common/` is enough
  to rebuild that item. The order of work is common groups, then items, then the summary. Common groups may
  depend on earlier groups only, with no cycles. Also not decided: what "earlier" means when groups are not
  numbered (no cycle in the derived graph, or more); whether a common notebook may need something under
  `items/` or `summary/`, or an item something under `summary/`; and whether breaking such a rule is an error
  or a warning.
- **The Summary.** The glossary's Summary was the small tracked part of the top-level `results/`, which is
  gone, and `summary/` is now the folder of the Report notebook. What is tracked is decided (above). Not
  decided: what "Summary" means in this layout, and the size above which a common group's `results/` counts as
  large.
- **Collecting the items for sharing** (proposed, not decided): a command that copies every item's `results/`
  into one folder.

## Considered Options

The reasons are the writer's summary, not the user's words.

- One notebook per Runbook: not chosen; an item's notebook sits in its Item folder and must be enough, with the
  result files it reads, to draw that item.
- A hand-kept graph (a workflow file, or the declarations alone): rejected; a list kept by hand drifts from what
  the code does. The declaration is kept because it says what a notebook is meant to read and write before it has
  run, and the check against the real run catches the drift.
- A graph derived only from what past runs read and wrote, with no declaration: not chosen; an undeclared read or
  write could then never be told from an intended one.
- Sharing variables between notebooks in one session: rejected; the result would depend on what happened to be in
  memory, which a clean run does not have.
- Re-running everything downstream automatically after an edit: rejected; the user sees the cost first and
  chooses.
- Replacing an affected figure automatically: rejected; a Display item is an image the user designated, so the old
  one stays until the user accepts the new one.

## Consequences

- A Display item gains a mark, out of date, shown in `figures status` and in the Report, beside its check state.
- A warm full run of `runbooks/compare-models-kidney` took about 2 min 20 s in the survey and a cold one 10 to
  15 min. The warm time applies to the everyday re-run; a clean run of the whole Runbook redoes everything and
  costs the cold time. The rough times shown after an edit matter mostly for Runbooks with fits.
- What each state of a notebook or result is called, and how it is found, is in
  [0013](0013-state-is-judged-from-disk.md).
