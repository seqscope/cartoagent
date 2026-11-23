"""Records of the annotate commands that are typed in the shell (`annotate apply`, `annotate verify`).

These commands write Judgement files, so no notebook step runs them and nothing sets the Runbook folder for
their Record. Without it a Record holds the working folder of this machine, and `cartoagent runbook check`
warns about every one. Here the Runbook is found from the files themselves, and the Record stores its paths
relative to that Runbook, as the Record of a notebook step does:

    root = runbook_folder(out, runbook=args.runbook)       # the Runbook the output lies in, or None
    write(out, root, inputs={"evidence": full(root, evi_path), ...}, outputs=[...], ...)

A file outside the Runbook keeps its path as it is. Outside any Runbook nothing changes: the Record is the one
`tools.write_provenance` always wrote.
"""

import os
from pathlib import Path

from cartoagent import tools


def runbook_folder(out, runbook=None):
    """The Runbook folder a command's files belong to, or None: `runbook` (a Runbook's name or its folder, as
    --runbook takes it; an unknown name exits 4), else the Runbook the output prefix `out` lies in."""
    from cartoagent import runbook as rbmod
    if runbook:
        folder = Path(os.path.expanduser(str(runbook)))
        if (folder / "runbook.yaml").is_file():
            return folder.resolve()
        return Path(rbmod.find(str(runbook).strip())[1]).resolve()
    found = rbmod.runbook_above(Path(os.path.expanduser(str(out))).parent)
    return Path(found).resolve() if found is not None else None


def full(root, path):
    """`path` as the Record should hold it: the whole path when there is a Runbook (`tools.write_provenance`
    then stores it relative to the Runbook), else as it was given. None stays None."""
    if path is None or root is None:
        return None if path is None else str(path)
    return str(Path(os.path.expanduser(str(path))).resolve())


def write(out_prefix, root, inputs, outputs, params=None, notes=None, kind=None):
    """`tools.write_provenance` for a command typed in the shell: with a Runbook folder `root` every path
    inside it, the working folder included, is stored relative to it. In a notebook step the step's own rule
    applies (the cell helper has set the Runbook folder already)."""
    if root is None or tools.in_notebook_step():
        return tools.write_provenance(out_prefix, kind=kind, inputs=inputs, outputs=outputs, params=params,
                                      notes=notes)
    return tools.write_provenance(out_prefix, kind=kind, inputs=inputs,
                                  outputs=[full(root, o) for o in outputs or []], params=params, notes=notes,
                                  relative_to=root)
