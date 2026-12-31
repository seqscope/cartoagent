"""Records for your own scripts: the same `.provenance.json` every cartoagent command writes.

A display item may need a step that no cartoagent command does (a custom layout, a table reshaped for a plot).
Such a step must be a saved Python script that writes a record through this module, so that
`cartoagent figures add` can trace the item back through it, copy the script into the item and rebuild it:

    from cartoagent import record

    record.write("results/maps/panel_a",                     # writes results/maps/panel_a.provenance.json
                 inputs=["results/maps/a.png", "names/kid.t12-f48.tsv"],
                 outputs=["results/maps/panel_a.png"],
                 params={"dpi": 300},
                 script=__file__)

Call it at the end of the script, after the outputs are written. The record holds the command line that ran the
script (python + the script path + its arguments), the script's path and sha256, each input with its sha256 and
size, each output with its sha256, the cartoagent commit (and any uncommitted edits), the versions of punkst,
spatula, pmpoint, pmtiles and the Python libraries. `python -c` code cannot be recorded: save it as a script.
Code typed in a notebook cell, IPython or the `python` prompt cannot be recorded either (record.write refuses
there): run a cartoagent command, or save the code as a .py file and run that file as its own process.
Format: docs/reference/display-items-format.md.
"""

import sys
from pathlib import Path

from cartoagent import tools
from cartoagent.errors import UserFixableError

ROLES = ("build", "choice")


def _live_session():
    """What kind of long-lived Python session this is ('a notebook or IPython session', 'an interactive Python
    session'), or None when a saved script or a command is running. There the code that made the outputs is
    what was typed, not a file: sys.argv[0] is the kernel launcher or empty."""
    ipython = sys.modules.get("IPython")      # imported already when a kernel or IPython is running; never import it
    try:
        if ipython is not None and ipython.get_ipython() is not None:
            return "a notebook or IPython session"
    except Exception:   # noqa: BLE001 - an odd IPython must not break a script's record
        pass
    if hasattr(sys, "ps1"):   # set only at the interactive prompt (not by `python -i` while the script runs)
        return "an interactive Python session"
    return None


def _script_path(script):
    if script is None:
        script = sys.argv[0] if sys.argv and sys.argv[0] else None
    if script in (None, "", "-c", "-", "<stdin>", "<string>"):
        raise UserFixableError("record.write needs a saved script (script=__file__): code run with `python -c` or "
                               "from standard input cannot be rebuilt; save it as a .py file")
    p = Path(script).resolve()
    if not p.is_file():
        raise UserFixableError(f"record.write: script {script} is not a file")
    return p


def _file_entry(x):
    if isinstance(x, dict):
        d = dict(x)
        if "file" in d:
            d["file"] = str(Path(d["file"]).resolve())
        return d
    return {"file": str(Path(x).resolve())}


def write(out_prefix, inputs=(), outputs=(), params=None, script=None, kind=None, notes=None, dataset=None,
          role="build"):
    """Write <out_prefix>[.<kind>].provenance.json for a custom script and return its path.

    inputs: files the script read (paths, or dicts with a `file` key and anything else worth keeping); outputs:
    the files it wrote; params: the settings that decide the output; script: the script file (default: the
    running script, sys.argv[0]); dataset: a cartoagent Dataset it read (its record goes to inputs.dataset);
    role: 'build' (rebuilt every time) or 'choice' (its outputs are a choice, e.g. ROIs picked by a rule: the
    display item keeps them and replays them; `figures verify --recompute` reruns the script and compares)."""
    if role not in ROLES:
        raise UserFixableError(f"record.write: role must be one of {', '.join(ROLES)}")
    session = _live_session()
    if session:
        raise UserFixableError(
            f"record.write cannot be used in {session}: there is no saved script file to point to, so the "
            "result could not be rebuilt. Either run the step as a cartoagent command, or save the code as a .py "
            "file that calls record.write(..., script=__file__) and run that file with python as its own process "
            "(from a notebook cell: `!python my_step.py ...`)")
    sp = _script_path(script)
    argv = ["python"] + [str(Path(sys.argv[0]).resolve()) if sys.argv and sys.argv[0] and
                         Path(sys.argv[0]).is_file() else str(sp)] + list(sys.argv[1:])
    ins = {"files": [_file_entry(f) for f in inputs or ()]}
    if dataset is not None:
        ins["dataset"] = dataset.provenance_record()
    outs = [str(Path(o).resolve()) for o in outputs or ()]
    missing = [o for o in outs if not Path(o).exists()]
    if missing:
        raise UserFixableError("record.write: outputs not written yet: " + ", ".join(missing)
                               + " (call it after the script wrote them)")
    return tools.write_provenance(out_prefix, kind=kind, inputs=ins, outputs=outs, params=params or {}, notes=notes,
                                  argv=argv, script={"path": str(sp), "sha256": tools.sha256_file(sp),
                                                     "role": role})
