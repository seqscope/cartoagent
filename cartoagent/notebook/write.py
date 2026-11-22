"""Writing a notebook file from code: the cells cartoagent itself writes (`figures add IMAGE` writes an item
notebook from the Records behind an image). Standard library only; nothing is run.

    cells = [note("# Panel"), declaration(needs=[...], makes=[...]),
             run_args(["plot", "panel", "a.png", "--out", "results/p"]), show("results/p.panel.png")]
    write(path, cells)

note(text)                      a text cell
declaration(needs, makes)       the first code cell: the needs / makes list, one entry on each line
run_args(argv)                  one step: nb.run_args([...]) with the argument list as it is, one word on each line
script(path, args, out=None)    one step that runs a saved script of the unit's scripts/ folder: nb.script(...)
show(path)                      nb.show("...")
notebook(cells)                 the notebook as a dict (nbformat 4.5); cell ids are c0, c1, ...
write(path, cells)              write it; returns the path
describe(metadata)              put the fixed description of the Python behind a notebook into its metadata
                                (KERNELSPEC, LANGUAGE_INFO); `notebook run` does this on every save
dumps(nb)                       the text of a notebook file, laid out as JupyterLab lays it out

Every text that goes into a cell is written with `json.dumps`, which gives a Python text literal for any
argument (quotes, backslashes and non-ASCII letters included), so a cell says exactly the words it was given.

Words for notes (text only; a note is no part of what `notebook status` compares, so adding one to a notebook
leaves it up to date):

accept_note(item)               the sentences of an item notebook's first note about the kept image and
                                `figures verify` / `figures accept`
STEP_NOTE_RULE                  the rule for the note above a step whose options are short codes
step_example(command)           one example sentence for such a note (`plot dotplot`, `sankey`, `plot panel`),
                                or None for another command
"""

import copy
import json
from pathlib import Path

HELPER_NAME = "nb"

# ---- the description of the Python behind a notebook, the same in every notebook cartoagent writes and after
# every `notebook run`, on every computer.
# KERNELSPEC is word for word what JupyterLab 4 writes for the Python of an environment, so opening a notebook
# changes nothing there. LANGUAGE_INFO is what JupyterLab writes too, less one entry: "version", the Python
# version of the computer that saved the file (3.12.4 on one, 3.12.14 on the next), which is left out so that
# the file is the same wherever it was run. JupyterLab adds that entry back whenever it opens a notebook, and
# for that alone marks the notebook as not saved (tested in JupyterLab 4.6: only a file that already names the
# exact Python version of this computer is left unmarked). So the mark cannot be avoided; what counts is that
# a save by JupyterLab then adds that one line and nothing else, and that the next run takes it out again.
KERNELSPEC = {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"}
LANGUAGE_INFO = {"codemirror_mode": {"name": "ipython", "version": 3}, "file_extension": ".py",
                 "mimetype": "text/x-python", "name": "python", "nbconvert_exporter": "python",
                 "pygments_lexer": "ipython3"}


# ---- words for notes. The examples use made-up titles, numbers and genes; a note in a Runbook uses its own.
STEP_NOTE_RULE = (
    "Above each step, say in a note what the step does. When one of its options is a short code (several "
    "parts joined by `:`, `,`, `;` or `=`, as in `plot dotplot`, `sankey` and `plot panel`), read one of "
    "them out in that note, part by part, so that a reader can change it without the manual.")
STEP_EXAMPLES = {
    "plot dotplot": (
        "In `rows=[\"Pixels:13,22,others\"]`, `Pixels` is the title of a block of rows, `13` and `22` are the "
        "labels shown in it, in that order, and `others` adds one row for all the labels not shown. In "
        "`genes=\"T cell:CD3E,TRAC;B cell:MS4A1\"`, the words before each `:` are a heading, the genes after "
        "it are its columns, and `;` starts the next heading. In "
        "`block=[\"Pixels=a:counts.pseudobulk.tsv:genes.markers.tsv\"]`, the parts are title=layer:gene counts "
        "table:markers table, one entry for each block; leave out `rows=` to show every label."),
    "sankey": (
        "In `layers=\"a,b-cell,c\"` each name is one column of the flow, from left to right, and `titles=` "
        "gives the headings of the columns in the same order. `min_node=0.02` puts every label that holds "
        "less than 2% of its column into one band called 'Other labels'."),
    "plot panel": (
        "The images are placed in the order they are listed, `ncol=4` of them in a row, and `titles=` names "
        "them in the same order, separated by commas. In `legend=[\"a:colours.tsv:13,22\"]` the three parts "
        "are the layer, its colour table and the labels the legend lists."),
}


def accept_note(item):
    """The sentences of an item notebook's first note about the kept image. `item` is the item's folder name
    (e.g. 02-glom-panel)."""
    return (
        "**The kept image.** Once the image of this item is a Display item (`cartoagent figures add`), a run "
        "of this notebook does not replace the kept image in `results/`: the new image goes to "
        f"`cache/rebuilt/`. `cartoagent figures verify {item}` compares the two. `cartoagent figures accept "
        f"{item}` makes the new image the kept one; run it only after you have looked at the difference.")


def step_example(command):
    """One example sentence for the note above a step of this command, or None when it has none."""
    return STEP_EXAMPLES.get(" ".join(str(command).split()))


def _text(value):
    """A Python text literal for `value`."""
    return json.dumps(str(value), ensure_ascii=False)


def _list(values, indent):
    """The lines of a list literal's entries, one on each line."""
    return "".join(f"{indent}{_text(v)},\n" for v in values)


def note(text):
    return ("md", str(text))


def declaration(needs=(), makes=()):
    """The cell that holds the needs / makes list (cartoagent.notebook.parse reads it without running it)."""
    return ("code",
            "from cartoagent.nb import notebook\n"
            "\n"
            f"{HELPER_NAME} = notebook(\n"
            + ("    needs=[\n" + _list(needs, "        ") + "    ],\n" if needs else "    needs=[],\n")
            + ("    makes=[\n" + _list(makes, "        ") + "    ],\n" if makes else "    makes=[],\n")
            + ")")


def run_args(argv):
    """One step from a ready argument list (everything after `cartoagent`)."""
    return ("code", f"{HELPER_NAME}.run_args([\n" + _list(argv, "    ") + "])")


def script(path, args=(), out=None):
    """One step that runs a saved script with these words after its name; `out`: its --out value."""
    words = [path, *args]
    return ("code", f"{HELPER_NAME}.script(\n" + _list(words, "    ")
            + (f"    out={_text(out)},\n" if out is not None else "") + ")")


def show(path):
    return ("code", f"{HELPER_NAME}.show({_text(path)})")


def notebook(cells):
    """The notebook as a dict. A cell is ("md", text) or ("code", text)."""
    out = []
    for i, (kind, text) in enumerate(cells):
        source = str(text).splitlines(keepends=True)
        if kind == "md":
            out.append({"cell_type": "markdown", "id": f"c{i}", "metadata": {}, "source": source})
        else:
            out.append({"cell_type": "code", "id": f"c{i}", "metadata": {}, "execution_count": None,
                        "outputs": [], "source": source})
    return {"cells": out, "metadata": describe({}), "nbformat": 4, "nbformat_minor": 5}


def describe(metadata):
    """Put the fixed description of the Python behind a notebook (KERNELSPEC, LANGUAGE_INFO) into a notebook's
    `metadata`, in place, and return it. Everything else in it is left as it is."""
    metadata["kernelspec"] = copy.deepcopy(KERNELSPEC)
    metadata["language_info"] = copy.deepcopy(LANGUAGE_INFO)
    return metadata


def dumps(nb):
    """The text of a notebook file, laid out the way JupyterLab lays it out when it saves (one space of
    indent, the names of each entry in alphabetical order, one line break at the end), so that a save in
    JupyterLab does not move lines around."""
    return json.dumps(nb, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def write(path, cells):
    """Write the notebook file and return its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(notebook(cells)), encoding="utf-8")
    return path
