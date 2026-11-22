"""`cartoagent notebook`: the notebooks of a Runbook in the notebook layout (ADR 0011 to 0015).

A Runbook in the notebook layout keeps its analysis in notebooks: `common/<NN>-<what>/notebooks/`,
`items/<NN>-<name>/notebooks/` and `summary/notebooks/`. Each notebook says in its first code cell what it
needs and what it makes; the state of everything is judged from the files on disk.

- status   what is up to date, edited, out of date or not declared; reads only
- run      a clean run of notebooks in a fresh session (by name, --out-of-date, --all), or chosen cells (--cells)
- show     the code and notes of one notebook, cell by cell
- graph    which notebook needs what another makes, and the order of a run
- new      a new unit (common group, item or summary) with a starter notebook
- backup   copy units before a repair, list the copies, put one back
- made-by  which notebook and which cell made a file, or a figure, table or number of the Report; reads only
- open     start JupyterLab on this computer with the Runbook folder as its top folder and one notebook open

Every subcommand takes `--runbook NAME` (default: $CARTOAGENT_RUNBOOK, else the Runbook a named notebook or
the current folder lies in). A NOTEBOOK is the path of an .ipynb file, or the name of a unit that has one
notebook (`01-regions`, `05-flows-dotplots`). Running needs the extra: pip install 'cartoagent[notebook]';
`notebook open` needs the extra: pip install 'cartoagent[lab]'.
"""

from cartoagent.cli import add_group
from cartoagent.plugins import register_subcommands

HELP = "the notebooks of a Runbook: their state, clean runs, the graph, new units, backups, JupyterLab"


def register(subparsers):
    sub = add_group(subparsers, "notebook", help=HELP)
    register_subcommands(sub, "cartoagent.commands._notebook")
