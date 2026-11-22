# Only notebooks that were run are handed over, and only the export writes the Report

Decided 2026-11-22:

- **Only notebooks that were run are handed over.** The file of every notebook of a Runbook, Required or not,
  holds the outputs of a Clean run: every code cell is numbered, every cell that shows something has its
  output, and the last run stored them (not `--no-save`). `runbook check` gives an error for a notebook that
  was never run as a whole or that lacks outputs, so a commit and a Promotion refuse it; `report export`
  writes no page, neither a Report nor a Draft; `notebook status` ends with "Not ready to hand over" and
  `--strict` fails; the Front page says how many notebooks were never run, and marks the findings "Not
  confirmed" when something reads what such a notebook makes. One rule answers the question for all of them
  (`cartoagent/notebook/stored.py`, applied by `runbook.without_outputs`), and one command clears the list:
  `notebook run --out-of-date --all`. A notebook nothing reads may stay Out of date, but it is run or deleted
  before the Runbook is handed over. A notebook that holds its outputs and was edited afterwards is Out of
  date, not "without outputs".
- **The Report of a Runbook with notebooks is written only by `report export`.** `report build` refuses to
  write into the `summary/` of a Runbook that has `summary/claims.yaml`, with or without a spec path; in a
  Runbook that has notebooks and neither `claims.yaml` nor `report.yaml`, `report init` and `report build`
  refuse too; and a `report.html` whose Record shows another writer, or that has no Record, is an error. A
  Runbook that had a `report.yaml` before it got notebooks keeps building from it until `report convert`.
- **A session that cannot start is a stated stop, not a way round.** Where a shell refuses local connections
  the notebook is run without one (a child process reached over pipes), with the same notebook file and
  results. When that is not possible either, the command stops with exit 5 (`NoLocalConnection`) and says what
  the user must change. The agent then stops and tells the user; it never writes the Report or the notebooks
  another way.
- **A figure or table that a cartoagent command makes is made with that command.** A script of the agent's
  own is only for work no command does. The list is kept in one place (`cartoagent/figure_commands.py`) and
  shown by `cartoagent agents figures` and in the core skill; the `--help` of each command on it ends with an
  example.

Clearing the outputs is no longer a way to pass a check: the size limits on stored outputs stay, and their fix
is to show less in a cell and run again. Whether stored outputs should include the images themselves is not
decided; today a cell stores a link to each image.

This sharpens ADR 0011 and ADR 0015, which said that the notebooks are the analysis and the Report but did not
say that a notebook file must hold its outputs.
