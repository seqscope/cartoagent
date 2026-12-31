# Notebooks are the analysis: thin cells, one process per step

Until now a Runbook's steps were written down in several places (its `run.sh`, its README, the scripts and notes of
each Display item, the report spec), and only the Display item files were generated from one source. A user who
wanted to change one part and re-run it had no single place to edit. The user decided (2026-11-14) that the
notebook is the analysis: the thing that runs, not a picture of what ran. Some points were changed by the user on
2026-11-15; they are marked.

- **Thin cells.** Each cell calls one cartoagent command or function, or runs one saved script, and that call is
  a Step. The heavy work stays in the package. Each Step saves its result to files.
- **One process per Step.** A cell runs its cartoagent command as a separate process, exactly as a shell would,
  so the Record of the Step is the same as from the command line. This costs about one second per Step. (For a
  cell that calls a function, see Open.)
- **A result counts as "run clean: yes" only after a clean run:** the notebook run top to bottom in a fresh
  session, started by one command, with no Jupyter front end needed. What a user sees after running cells by hand
  in any order is "run clean: no".
- **A clean run redoes everything** (2026-11-15); it reuses no saved result. Re-running chosen cells or
  notebooks, and re-running what the status check shows as out of date
  ([0013](0013-state-is-judged-from-disk.md)), is the everyday route.
- **Rebuilding or checking one Display item trusts the common results on disk** (2026-11-15). `figures verify`
  and `rebuild.sh` run the item's notebook clean and use the results of the common groups as they are, when the
  status check shows them up to date. When the status check shows clear evidence that one of them needs
  re-running, the command stops and names what to re-run first. Only a clean run of the whole Runbook redoes
  the common groups too.
- **One command runs the notebooks; the Runbook's own `run.sh` goes away** (2026-11-15).
- **A saved result is tied to what made it:** its parameters and its input files. It is out of date when any of
  them changes. "Changed" means the content of a file changed (its hash), not its date (2026-11-15), so a file
  re-made with the same content has not changed. A change of the cartoagent version is detected and reported,
  and does not make saved results out of date; the user may choose to re-run everything.
  (2026-11-15; before, the tool version was part of the tie.)
- **Display items keep the pixel check.** `figures verify` now runs the item's notebook clean and compares the
  image with the one kept. An item with no notebook that reproduces it is not a Display item.
- **A rebuilt image goes to the item's `cache/` first** (2026-11-15). It replaces the image in `results/` only
  when it passes the check or the user accepts it; until then `results/` keeps the previous image.
  (Where the cache is, and the `review/` folder for what is looked at meanwhile: [0021](0021-one-cache-directory-per-runbook.md).)
- **Free code typed in a cell is allowed.** It is to be recorded (see Open), and the Report flags its results as
  untested.
- **Saved scripts are allowed** (2026-11-15), in the `scripts/` folder of the unit of work
  ([0012](0012-notebooks-share-through-files.md)), for complex one-time code that would be unreadable in a cell.
  A cell runs the script as a Step, and a saved script can already write a proper Record. This replaces the
  earlier rules that the notebook replaces `scripts/` and that code longer than about a screen belongs in the
  package.
- **When notebooks are written.** The agent explores with commands as before, and dead ends stay in the
  Transcript. Exploration lives in `common/` and may include notebooks (2026-11-15; before, no notebook was
  written while exploring). When a result becomes a Display item (`figures add`), its notebook is written at
  that moment, and a clean run of it must reproduce the image before the item counts as a Display item. Renaming
  or removing an item renames or removes its notebook.
- **Item folder** (2026-11-15). `items/<name>/` holds `notebooks/`, `scripts/`, `results/` and `cache/`, like
  every unit of work ([0012](0012-notebooks-share-through-files.md)). `results/` holds the Display item itself
  (image, caption, table), ready to copy. `item.json` stays in `items/<name>/` as a short machine-readable
  record, and `rebuild.sh` stays there as one line that runs the notebook. The notebook replaces
  `<name>.reproduce.md`. `inputs/` goes away: its role is taken by `cache/` and by the results of the common
  groups, so an item does not rebuild from its own folder alone. Whether the Item folder together with `common/`
  is always enough depends on a rule that is not confirmed ([0012](0012-notebooks-share-through-files.md), Open).
- **Format.** Notebooks are `.ipynb` files, tracked, keeping small text outputs. The Display item's image
  exists once, in the item's `results/` folder (a rebuilt one not yet accepted waits in `cache/`); the notebook
  shows it by pointing to that file and does not store it, unless the user
  turned on the one marked line per notebook, off by default, that embeds images (proposed 2026-11-15; the user
  did not object, treated as agreed). `runbook check` refuses notebooks with large outputs or with absolute
  paths in outputs. The agent reads a notebook through a cartoagent command that prints its code and notes only.

## Decided with the Report (2026-11-16)

These points were open until the Report notebook was built ([0015](0015-notebooks-are-the-report.md)).

- **What the Report export runs.** Only the Report notebook, clean. Nothing the Report notebook reads is run by
  the export. A notebook behind it that is out of date makes the export a Draft report, and the export names
  the command that runs what is out of date. (Since
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md) there is no Draft report: the export
  writes the Report and warns, with that command.) The other choice, running every notebook the Report notebook
  reads, was not taken: it can take hours and would change results at the moment of export.
- **A clean run of the whole Runbook does not export the Report.** The Report is made on request, by its own
  command.
- **Results of free cell code in the Report.** The Record kind is still not built (Open, below). Until it is, a
  claim may rest on a figure or table that free cell code made. The Report marks it "made by code that is not
  a cartoagent command", and it counts as changed whenever the code of its notebook or any file that notebook
  needs changed. That can mark a Draft too often, never too seldom. A hand edit of such a file is not found,
  because no step stored its hash.
- **The cells of the Report notebook run in the notebook session,** not as one process each. They read result
  files and write no result, so there is no Record to get wrong; each still notes in the run file what it read.
- **`runbooks/compare-models-kidney` as the conversion test:** done for its Display items (every item passes
  `figures verify` with zero pixels different) and for its Report (the converted Report shows the same numbers,
  words, images, flows and tables as the page built from `report.yaml`).

## Open

- **Records from a notebook session.** Done: a Record now carries the command line the command was invoked with,
  not that of the host process, and `record.write` refuses in a notebook or interactive session instead of
  writing a wrong Record. What remains is the Record kind for free cell code (next point).
- **Free cell code has no Record kind yet.** A new kind (notebook, cell, hash of the cell text) is needed before a
  result of free cell code can become a Display item. It is not built. Whether free cell code counts as a Step was
  not decided.
- **A clean run of one notebook and its `cache/`.** Not decided: whether a clean run of one notebook empties and
  refills its `cache/`.
- **Values passed to a saved script** (proposed, not confirmed by the user): the values a user would want to
  tweak (thresholds, regions, model, colours) are passed from the cell to the script, never fixed inside it.
- **Function calls.** A cell may call a cartoagent function instead of a command. Whether such a call also runs as
  a separate process, or in the notebook session, was not decided in general (the cells of the Report notebook
  are decided, above).
- **Item folder.** Not decided: whether `item.json` is still edited by hand.

## Considered Options

The options are those put to the user in the interview. The reasons are the writer's summary, not the user's
words, unless the entry names the user or a research note.

- The notebook as a generated view of what ran, edited elsewhere: rejected; the user's edit would be overwritten at
  the next regeneration, which defeats the purpose.
- A separate step list as the source, with the notebook generated from it: rejected; reading free edits of the
  notebook back into a second file is a hard problem with no gain.
- Running commands inside the notebook session instead of as separate processes: rejected; it writes wrong Records
  today, and one second per Step is an acceptable price for Records that match the command line.
- Cells limited to cartoagent commands, with no free code: not chosen; free code is allowed, but recorded and
  flagged as untested; complex one-time code goes in a saved script.
- Snakemake or another workflow engine: not doing (the user's decision, 2026-11-14). The survey called it "a
  second workflow language; not a notebook" (research note 04). The order of work is derived from the notebooks
  instead ([0012](0012-notebooks-share-through-files.md)).
- marimo: not doing (the user's decision, 2026-11-14). In the survey its cache ignored a changed input file and a
  deleted output file (research note 04).
- Paired `.py` files beside the notebooks: not doing (the user's decision, 2026-11-14). In the survey the pairing
  kept an old output on an edited cell (research note 04).
- Untracked notebooks, or tracked with every output stripped: not chosen; small text outputs are kept so the
  tracked notebook can be read, and `runbook check` guards against large outputs and absolute paths.

## Consequences

- The Runbook entry of the glossary changes: notebooks, not a script, reproduce a Runbook.
- The Display item rule in `CLAUDE.md` and the shared format page `docs/reference/display-items-format.md`
  still describe the earlier Item folder (`scripts/`, `<name>.reproduce.md`, `inputs/`); they change when the
  layout is built. cartoagent's Item folders then differ from the earlier toolkit's on purpose (the user confirmed,
  2026-11-15), and the format page's "kept identical with the earlier toolkit" sentence is to be removed at that point. The
  page is not edited before, because it describes the code as it is.
- The agent keeps working in the shell with commands; skills stay command chains.
- Build order: groundwork (the Record fix, and the tunnel tests named in
  [0016](0016-one-view-description-two-drawings.md)), then notebooks and the interactive map side by side, then
  the Report notebook and the Report ([0015](0015-notebooks-are-the-report.md)).
