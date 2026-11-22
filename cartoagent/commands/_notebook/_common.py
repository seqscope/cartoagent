"""What the `cartoagent notebook` subcommands share: finding the Runbook and the notebooks a user named."""

import os
from pathlib import Path

from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout

RUNBOOK_HELP = ("the Runbook, by name or folder (default: $CARTOAGENT_RUNBOOK, else the Runbook a named notebook "
                "or the current folder lies in)")
NOTEBOOK_HELP = ("the path of an .ipynb file, or the name of a unit that has one notebook "
                 "(01-regions, 05-flows-dotplots)")


def add_runbook_arg(p):
    p.add_argument("--runbook", default=None, metavar="NAME", help=RUNBOOK_HELP)


def runbook_root(args, near=()):
    """The Runbook folder: --runbook / $CARTOAGENT_RUNBOOK (a name or a folder), else the Runbook one of the
    `near` paths lies in (a notebook the user named), else the Runbook the current folder lies in."""
    name = getattr(args, "runbook", None) or os.environ.get("CARTOAGENT_RUNBOOK")
    if name:
        rb = Path(name)
        if not (rb / "runbook.yaml").is_file():
            from cartoagent import runbook as rbmod
            _, rb = rbmod.find(name)
        return rb.resolve()
    for start in [n for n in near if n and Path(n).exists()] + [Path.cwd()]:
        found = layout.runbook_of(start)
        if found is not None:
            return found
    raise UserFixableError("give --runbook NAME, or run it inside the Runbook")


def need_layout(root):
    """Refuse a Runbook that has no notebooks to speak of."""
    if not layout.is_notebook_layout(root):
        raise UserFixableError(
            f"the Runbook {root.name} is not in the notebook layout (it has no common/ folder and no "
            "items/<name>/notebooks/). Start a unit with: cartoagent notebook new --common WHAT")
    return root


def find(root, text):
    """The notebook a user named, as a path relative to the Runbook."""
    return layout.rel_to_root(root, layout.resolve(root, text))


def cell_numbers(text):
    """`--cells 3,4` as a list of numbers."""
    try:
        cells = sorted({int(t) for t in str(text).replace(" ", "").split(",") if t})
    except ValueError as e:
        raise UserFixableError(f"--cells takes cell numbers with commas between them, e.g. --cells 3,4 "
                               f"(got '{text}')") from e
    if not cells:
        raise UserFixableError("--cells takes cell numbers with commas between them, e.g. --cells 3,4")
    return cells


def rough_time(seconds):
    """The time of the last clean run as a rough text: 'about 40 s', 'about 3 min', 'time not known'."""
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        return "time not known"
    if seconds < 90:
        return f"about {max(1, round(seconds))} s"
    if seconds < 90 * 60:
        return f"about {round(seconds / 60)} min"
    return f"about {seconds / 3600:.1f} h"
