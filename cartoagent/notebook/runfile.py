"""The run file of a notebook, `notebooks/<stem>.run.json`: what each step read and wrote, by content hash.

The shape is fixed in `cartoagent.notebook` (see its text; `runfile_problems` checks it). This module only reads
and writes the file and hashes what goes into it. It is written by the cell helper (`cartoagent.nb`) after every
step and by a clean run (`notebook.runner`) at its end. During a clean run the steps are collected in
`<stem>.run.json.partial`; `finish_clean` puts that file in place of the run file, so entries of cells that are
gone disappear; `set_failure` keeps the old run file and notes what failed.

    load(notebook, partial=False)        the run file as a dict, or None
    save(notebook, obj, partial=False)   written whole to a temporary file, then renamed into place
    empty(notebook_rel)                  a run file with no steps
    path_of(notebook, partial=False)     where the run file of a notebook is
    rel_path(path, root)                 a path as every run file writes it: relative to the Runbook, a cache
                                         file at its real place (cache/<unit path>/...)
    file_entry(path, root)               {path, sha256, size}; path relative to the Runbook, the whole file hashed
    dataset_entry(root, alias)           {alias, sha256[, catalog_sha256]}
    put_steps(obj, cell_sha256, entries) replaces every entry of that cell
    finish_clean(notebook, clean)        the partial file becomes the run file, with its clean block
    set_failure(notebook, failure)       keeps the old steps, sets last_failure
    runbook_name(root)                   the name of the Runbook, as a clean run writes it into its clean block
    made_in(obj)                         the Runbook a run file says its last clean run was made in, or None
"""

import hashlib
import json
import os
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent import tools
from cartoagent.notebook import layout


def path_of(notebook, partial=False):
    """The run file beside a notebook (`<stem>.run.json`), or the file a clean run collects its steps in."""
    notebook = Path(notebook)
    name = notebook.stem + NBK.RUN_SUFFIX + (NBK.PARTIAL_SUFFIX if partial else "")
    return notebook.with_name(name)


def empty(notebook_rel):
    """A run file with no steps for the notebook at this path (relative to the Runbook)."""
    return {"format": NBK.RUN_FORMAT, "format_version": NBK.RUN_FORMAT_VERSION,
            "notebook": Path(notebook_rel).as_posix(), "steps": [], "clean": None, "last_failure": None}


def load(notebook, partial=False):
    """The run file of a notebook as a dict, or None when there is none or it cannot be read."""
    p = path_of(notebook, partial)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def save(notebook, obj, partial=False):
    """Write the run file whole (a temporary file beside it, then renamed) and return its path."""
    p = path_of(notebook, partial)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def rel_path(path, root):
    """`path` relative to the Runbook folder `root`, with forward slashes; a file outside the Runbook keeps its
    absolute path. A file of a unit's cache is written at its real place, cache/<unit path>/..., whether the
    path came through the unit's link or not (`layout.runbook_rel`, the one spelling of a recorded path). A
    path that is not absolute is taken from the current folder."""
    return layout.runbook_rel(root, os.path.abspath(str(path)))


def file_entry(path, root):
    """{path, sha256, size} of a file as it is now. The whole file is hashed, whatever its size."""
    p = Path(path)
    return {"path": rel_path(p, root), "sha256": tools.sha256_file(p), "size": p.stat().st_size}


def _sha_json(obj):
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def dataset_entry(root, alias):
    """{alias, sha256} of a Dataset a step named with -d / --dataset: the hash of the Alias's entry in
    runbook.yaml (as JSON with sorted keys), or of the text itself when it is not an Alias of this Runbook. A
    local Catalog adds catalog_sha256, the hash of its catalog.yaml (or multi-catalog.yaml). A remote Catalog is
    not read: public Catalogs have dated ids and are taken as fixed."""
    import yaml
    root = Path(root)
    try:
        meta = yaml.safe_load((root / "runbook.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        meta = {}
    datasets = meta.get("datasets") if isinstance(meta, dict) else None
    known = isinstance(datasets, dict) and alias in datasets
    value = datasets[alias] if known else str(alias)
    out = {"alias": str(alias), "sha256": _sha_json(value)}
    local = value.get("local") if isinstance(value, dict) else value
    if isinstance(local, str) and local.strip() and "://" not in local:
        p = Path(os.path.expanduser(local.strip()))
        if not p.is_absolute():
            p = root / p
        cands = [p] if p.is_file() else [p / "catalog.yaml", p / "multi-catalog.yaml"]
        for c in cands:
            if c.is_file():
                out["catalog_sha256"] = tools.sha256_file(c)
                break
    return out


def runbook_name(root):
    """The name of the Runbook at `root`: the `name:` of its runbook.yaml, else the name of its folder. A clean
    run writes it into the clean block of the run file (`clean.runbook`), so that a run file copied into
    another Runbook with its notebook and results can be told from one made there."""
    import yaml
    root = Path(root)
    try:
        meta = yaml.safe_load((root / "runbook.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        meta = None
    name = meta.get("name") if isinstance(meta, dict) else None
    return str(name) if name not in (None, "") else root.resolve().name


def made_in(obj):
    """The name of the Runbook a run file (a dict, or None) says its last clean run was made in, or None: no
    clean run on record, or a run file written before the name was kept (nothing can be said about it)."""
    clean = obj.get("clean") if isinstance(obj, dict) else None
    name = clean.get("runbook") if isinstance(clean, dict) else None
    return name if isinstance(name, str) and name else None


def put_steps(obj, cell_sha256, entries):
    """The run file `obj` with every entry of the cell `cell_sha256` replaced by `entries` (they take the place
    of the cell's first old entry; a cell that had none is added at the end). Returns `obj`."""
    steps = obj.get("steps") or []
    at = next((i for i, s in enumerate(steps) if s.get("cell_sha256") == cell_sha256), None)
    kept = [s for s in steps if s.get("cell_sha256") != cell_sha256]
    if at is None:
        at = len(kept)
    else:
        at = sum(1 for s in steps[:at] if s.get("cell_sha256") != cell_sha256)
    obj["steps"] = kept[:at] + list(entries) + kept[at:]
    return obj


def finish_clean(notebook, clean):
    """End of a clean run that went through: the steps collected in the partial file become the run file, with
    `clean` as its clean block and no last failure. Returns the path of the run file."""
    notebook = Path(notebook)
    obj = load(notebook, partial=True)
    if obj is None:
        old = load(notebook)
        if old is None:
            raise FileNotFoundError(f"{path_of(notebook, partial=True)}: no steps were collected for this run")
        obj = empty(old["notebook"])
    obj["clean"] = dict(clean) if clean is not None else None
    obj["last_failure"] = None
    out = save(notebook, obj)
    path_of(notebook, partial=True).unlink(missing_ok=True)
    return out


def set_failure(notebook, failure, notebook_rel=None):
    """End of a clean run that failed: the old run file stays as it was (its steps and clean block) and gets
    `failure` as last_failure; the partial file is removed. With no old run file, one with no steps is written
    (notebook_rel: the notebook's path relative to the Runbook, else taken from the partial file). Returns the
    path of the run file."""
    notebook = Path(notebook)
    obj = load(notebook)
    if obj is None:
        part = load(notebook, partial=True) or {}
        rel = notebook_rel or part.get("notebook")
        if not rel:
            raise ValueError(f"{notebook}: say where the notebook is in the Runbook (notebook_rel)")
        obj = empty(rel)
    obj["last_failure"] = dict(failure) if failure is not None else None
    out = save(notebook, obj)
    path_of(notebook, partial=True).unlink(missing_ok=True)
    return out
