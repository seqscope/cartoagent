"""Reading Records: the `*.provenance.json` files that every cartoagent command and every custom script
(cartoagent.record) writes beside its outputs.

This module finds the Record that made a file (`Records`), reads one Record as a step (`Step`) and lists the files
a step read (`file_refs`). Display items (cartoagent.items) and notebooks (cartoagent.nb, cartoagent.notebook) both
build on it. It was moved out of cartoagent.items, which still offers the same names.
"""

import json
import os
from pathlib import Path

from cartoagent import paths

ITEMS_DIR = "items"
REBUILT_DIR = "rebuilt"
CACHE_DIR = "cache"                    # <runbook>/cache/<unit path>/: the cache folder of every unit (ADR 0021)
# commands whose outputs are choices (ROI outlines, colour tables, label groups): kept in inputs/ and replayed;
# `figures verify --recompute` reruns them and compares
CHOICE_COMMANDS = (("roi",), ("sections",), ("domains",), ("tissue-domains",), ("colors", "match"),
                   ("groups", "draft"))
# commands whose outputs are judgements or hand-kept tables (annotation, Names tables): kept and replayed, never rerun
SAVED_COMMANDS = (("annotate",), ("names",))
_DATASET_OPTS = ("-d", "--dataset")
_OUT_OPTS = ("-o", "--out")
# options whose value is text, never a file: --set OPTION=VALUE, --text MATCH=NEW and --hide-text MATCH of a figure
# spec (a file that an option set this way names is listed in the Record under inputs.spec, cartoagent.figspec)
_TEXT_OPTS = ("--set", "--text", "--hide-text")


# ================================================================ small helpers

def _load_json(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def _abs(token, cwd):
    """The canonical absolute path of a recorded path (relative ones against the step's cwd; symbolic links of
    existing folders resolved, e.g. /var -> /private/var on macOS), so that every lookup agrees. A text that
    cannot be a path (a NUL, a part longer than the file system allows) is only made absolute."""
    try:
        p = Path(token).expanduser()
    except (OSError, ValueError, RuntimeError):
        p = Path(token)
    if not p.is_absolute():
        p = Path(cwd or ".") / p
    p = Path(os.path.normpath(str(p.absolute())))
    try:
        return p.resolve()
    except (OSError, ValueError, RuntimeError):
        return p


def _is_url(t):
    return "://" in str(t)


def _is_file(p, exists=False):
    """Whether `p` is a file (exists=True: is there at all). A text that cannot be a file name (a long --genes
    list: the file system answers "File name too long") is none."""
    try:
        return Path(p).exists() if exists else Path(p).is_file()
    except (OSError, ValueError):
        return False


def _is_dir(p):
    try:
        return Path(p).is_dir()
    except (OSError, ValueError):
        return False


def record_inputs(rec):
    """The `inputs` of a Record as a dict. Every command writes a dict (its input files under `files`); an earlier
    `coexp calls` and `figures compose` wrote a list of {file} instead, which is read as {"files": that list}.
    Any other value names no input: {}."""
    ins = rec.get("inputs") if isinstance(rec, dict) else None
    if isinstance(ins, list):
        return {"files": ins}
    return ins if isinstance(ins, dict) else {}


def _cmd_key(argv):
    """('draw', 'factors') for a cartoagent command, ('script',) for a custom script, ('other',) otherwise."""
    if not argv:
        return ("other",)
    if Path(str(argv[0])).name.startswith("cartoagent"):
        rest = [str(a) for a in argv[1:]]
        # a global option given with its value as the next word (--threads 4) is not the command name
        rest = [a for i, a in enumerate(rest) if not (i and rest[i - 1] in ("--threads", "-t"))]
        words = [a for a in rest if not a.startswith("-")][:2]
        return tuple(words)
    if Path(str(argv[0])).name.startswith("python"):
        return ("script",)
    return ("other",)


def _is_choice(key):
    return any(key[:len(c)] == c for c in CHOICE_COMMANDS)


def _is_saved(key):
    return any(key[:len(c)] == c for c in SAVED_COMMANDS)


# ================================================================ the records of a Runbook

class Records:
    """Every `*.provenance.json` under the Runbook (outside items/ and the cache folders of items,
    cache/items/), indexed by the files they list as outputs; the newest record wins when several list the same
    file."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self._by_out = None
        self._scanned = set()

    def _scan(self, folder, recursive=True):
        folder = Path(folder).resolve()
        if folder in self._scanned or not folder.is_dir():
            return
        self._scanned.add(folder)
        it = folder.rglob("*.provenance.json") if recursive else folder.glob("*.provenance.json")
        for p in it:
            rel = p.relative_to(folder).parts
            of_item = folder == self.root and (rel[:1] == (ITEMS_DIR,) or rel[:2] == (CACHE_DIR, ITEMS_DIR))
            if of_item or REBUILT_DIR in rel[:-1]:
                continue
            rec = _load_json(p)
            if not isinstance(rec, dict):
                continue
            for o in rec.get("outputs") or []:
                op = _abs(o, rec.get("cwd") if Path(str(rec.get("cwd") or "")).is_absolute() else p.parent)
                self._by_out.setdefault(str(op), []).append((str(rec.get("time") or ""), str(p)))

    def producer(self, path):
        """The record (path) that made `path`, or None."""
        if self._by_out is None:
            self._by_out = {}
            self._scan(self.root)
        key = str(_abs(path, None))
        if key not in self._by_out:
            self._scan(Path(key).parent, recursive=False)
        cands = self._by_out.get(key)
        if not cands:
            return None
        return sorted(cands)[-1][1]


# ================================================================ one Record as a step

class Step:
    def __init__(self, record_path, rec):
        self.record = Path(record_path)
        if not isinstance(rec.get("inputs"), (dict, type(None))):    # an earlier Record's list: read as files
            rec = dict(rec, inputs=record_inputs(rec))
        self.rec = rec
        self.argv = [str(a) for a in rec.get("argv") or []]
        cwd = rec.get("cwd")
        self.cwd = cwd if cwd and Path(cwd).is_absolute() else str(self.record.parent)
        self.key = _cmd_key(self.argv)
        script = rec.get("script") or {}
        self.script = script.get("path")
        if _is_saved(self.key):
            self.role = "saved"        # kept as made (annotation, Names tables): replayed, never rerun
        elif _is_choice(self.key) or script.get("role") == "choice":
            self.role = "choice"       # kept and replayed; rerun by `figures verify --recompute`
        else:
            self.role = "build"
        self.outputs = [str(_abs(o, self.cwd)) for o in rec.get("outputs") or []]
        self.refs = []          # files this step read (absolute)
        self.missing = []       # files it names that are gone
        self.deps = []          # records of the steps that made its inputs
        self.id = None

    @property
    def command(self):
        if self.key == ("script",):
            return "script"
        return "cartoagent " + " ".join(self.key)


def _out_value(argv):
    for i, t in enumerate(argv):
        if t in _OUT_OPTS and i + 1 < len(argv):
            return argv[i + 1]
        for o in _OUT_OPTS:
            if t.startswith(o + "="):
                return t.split("=", 1)[1]
    return None


def file_refs(step, split_equals=True):
    """(existing files, missing path-like tokens) that a step names as inputs: argv values (also inside
    'A:path:B' tokens), inputs.*.file, inputs.images, Names tables, the script. Files in the cartoagent cache are
    left out. `inputs` is a dict in every Record (input files under inputs.files); a list, as an earlier `coexp
    calls` and `figures compose` wrote it, is read as that list of files.

    With `split_equals` a value written as `name=path` (for example `-r glom=rois/glom.geojson`) also gives its
    path; without it only the whole value is tried, as cartoagent.items always did.

    The rule with `split_equals`, in this order: a value that is a file is that file. Otherwise a value with
    commas is a list and each part is tried on its own (`a.tsv,b.tsv`, `a=x.geojson,b=y.geojson`). A value or
    part that is neither a file nor a missing path is cut once at its first `=` and the rest is tried as one
    path; it is not cut again."""
    refs, missing = [], []
    outs = set(step.outputs)
    out_val = _out_value(step.argv)
    skip_next = False
    args = step.argv[2:] if step.key == ("script",) else step.argv[1:]

    def one(tok):
        """True when `tok` was a file or was reported missing."""
        if not tok or _is_url(tok) or tok.startswith("#"):
            return True
        p = _abs(tok, step.cwd)
        if _is_file(p):
            if str(p) not in outs:
                refs.append(str(p))
            return True
        if (os.sep in tok or "/" in tok) and _is_dir(p.parent) and p.suffix and str(p) not in outs \
                and not _is_dir(p) and tok != out_val:
            missing.append(str(p))
            return True
        return False

    def consider(tok):
        if not split_equals:
            one(tok)
            return
        if not tok or _is_url(tok):
            return
        parts = tok.split(",") if "," in tok and not _is_file(_abs(tok, step.cwd)) else [tok]
        for part in parts:
            if not one(part) and "=" in part and not part.startswith("-"):
                one(part.split("=", 1)[1])

    for i, t in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if t in _DATASET_OPTS or t == "--runbook" or t in _OUT_OPTS or t in _TEXT_OPTS:
            skip_next = True
            continue
        if t.startswith(tuple(o + "=" for o in _TEXT_OPTS)):
            continue
        if t.startswith("-") and "=" not in t:
            continue
        val = t.split("=", 1)[1] if t.startswith("-") else t
        if t.startswith(tuple(o + "=" for o in _DATASET_OPTS + _OUT_OPTS + ("--runbook",))):
            continue
        if ":" in val and not _is_url(val) and not _is_file(val, exists=True):
            for part in val.split(":"):
                consider(part)
        else:
            consider(val)
    ins = record_inputs(step.rec)

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("file"), str):
                consider(o["file"])
            for k, v in o.items():
                if k != "dataset":
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                if isinstance(v, str) and (os.sep in v or "/" in v) and not _is_url(v):
                    consider(v)
                else:
                    walk(v)
    walk({k: v for k, v in ins.items() if k != "dataset"})
    for layers in (step.rec.get("names") or {}).values():
        for info in (layers or {}).values() if isinstance(layers, dict) else []:
            for t in (info or {}).get("tables") or [] if isinstance(info, dict) else []:
                consider(t)
    cache = str(paths.cache_dir())
    refs = [r for r in dict.fromkeys(refs) if not r.startswith(cache + os.sep)]
    return refs, list(dict.fromkeys(missing))


def _file_refs(step):
    """`file_refs` as cartoagent.items has always used it: a `name=path` value is not split."""
    return file_refs(step, split_equals=False)
