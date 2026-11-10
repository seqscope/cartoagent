"""Display items: designated images a person can rebuild without an AI agent (docs/reference/display-items-format.md).

`cartoagent figures add IMAGE` traces the image back through the records (`*.provenance.json`) that every cartoagent
command and every custom script (cartoagent.record) writes: image <- panel <- maps <- ROIs <- data. It copies the
image, the hand-made inputs (ROI outlines, Names tables, colour and group tables), the scripts and, when small, the
data piece each map read into `<Runbook>/items/<name>/`, and writes there

    item.json              the complete record (format FORMAT_VERSION)
    <name>.reproduce.md    the note for people, generated from item.json
    rebuild.sh             the same commands as a script, generated from item.json

A step that has no record refuses the add, with the list of what is missing. `figures verify` rebuilds the item in
a scratch folder with the current code and compares the pixels with the image as made: identical -> verified,
otherwise differs (with an original | rebuilt | difference image). Rebuilds replay saved choices (ROI outlines, box
and scale, colours, names); `--recompute` also reruns the steps that made those choices and says whether they come
out the same; `--from-source` reads the original data instead of the saved pieces.
"""

import datetime as _dt
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cartoagent import paths, tools
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

FORMAT_VERSION = 1
ITEMS_DIR = "items"
ITEM_JSON = "item.json"
REBUILD_SH = "rebuild.sh"
REBUILT_DIR = "rebuilt"
DATA_LIMIT_MB = 20.0          # data pieces of one item up to this size are saved in inputs/data/
_WARN_BYTES = 10 * 1024 ** 2  # git sizes (as `runbook check`): a file over this is warned about,
_MAX_BYTES = 100 * 1024 ** 2  # over this git refuses it
STATUSES = ("unchecked", "verified", "differs", "failed")
IMAGE_SUFFIXES = (".png", ".pdf", ".svg", ".webp", ".jpg", ".jpeg", ".tif", ".tiff")
SIBLING_SUFFIXES = (".png", ".pdf", ".svg")
NOTE_SUFFIXES = (".caption.md", ".message.md")
# commands whose outputs are choices (ROI outlines, colour tables, label groups): kept in inputs/ and replayed;
# `figures verify --recompute` reruns them and compares
CHOICE_COMMANDS = (("roi",), ("sections",), ("domains",), ("tissue-domains",), ("colors", "match"),
                   ("groups", "draft"))
# commands whose outputs are judgements or hand-kept tables (annotation, Names tables): kept and replayed, never rerun
SAVED_COMMANDS = (("annotate",), ("names",))
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_DROP_OPTS = {"--refresh": 0, "--runbook": 1, "--json": 0, "-v": 0, "-vv": 0, "--verbose": 0}
_DATASET_OPTS = ("-d", "--dataset")
_OUT_OPTS = ("-o", "--out")


# ================================================================ small helpers

def now():
    return _dt.datetime.now().isoformat(timespec="seconds")


def check_name(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise UserFixableError(f"item name {name!r}: use letters, digits, '.', '-' or '_' (starting with a letter "
                               "or digit), e.g. fig-1a")
    return name


def default_name(image):
    """'results/figures/glom_05.panel.png' -> 'glom_05-panel'."""
    stem = Path(image).name
    for s in IMAGE_SUFFIXES:
        if stem.lower().endswith(s):
            stem = stem[: -len(s)]
            break
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-_")
    return name or "item"


def item_dir(root, name):
    return Path(root) / ITEMS_DIR / name


def _rel(path, base):
    """`path` relative to `base` when inside it (posix), else the absolute path."""
    p = Path(path).absolute()
    try:
        return p.resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return str(p)


def _rel_any(path, base):
    """`path` relative to `base`, with ../ when needed (only inside the same top folder), else absolute."""
    p, b = Path(path).resolve(), Path(base).resolve()
    try:
        r = os.path.relpath(p, b)
    except ValueError:
        return str(p)
    return Path(r).as_posix() if r.count("..") <= 4 else str(p)


def _rel_place(path, root):
    """Where a file was, without machine paths where possible: relative to the Runbook, 'cache:<path in the
    cartoagent cache>', '~/...', else absolute."""
    p = Path(path)
    for base, tag in ((Path(root), ""), (paths.cache_dir(), "cache:"), (Path.home(), "~/")):
        try:
            return tag + p.resolve().relative_to(Path(base).resolve()).as_posix()
        except (ValueError, OSError):
            continue
    return str(p)


def pixel_digest(path):
    """(sha256 of the decoded RGBA pixels + size, [width, height]) of an image, or (None, None)."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            h = hashlib.sha256(f"{im.size[0]}x{im.size[1]}".encode())
            h.update(im.tobytes())
            return h.hexdigest(), list(im.size)
    except (OSError, ValueError):
        return None, None


def _load_json(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def _abs(token, cwd):
    """The canonical absolute path of a recorded path (relative ones against the step's cwd; symbolic links of
    existing folders resolved, e.g. /var -> /private/var on macOS), so that every lookup agrees."""
    p = Path(token).expanduser()
    if not p.is_absolute():
        p = Path(cwd or ".") / p
    return Path(os.path.normpath(str(p.absolute()))).resolve()


def _is_url(t):
    return "://" in str(t)


def _is_image(p):
    return Path(p).suffix.lower() in IMAGE_SUFFIXES


def _cmd_key(argv):
    """('draw', 'factors') for a cartoagent command, ('script',) for a custom script, ('other',) otherwise."""
    if not argv:
        return ("other",)
    if Path(str(argv[0])).name.startswith("cartoagent"):
        words = [a for a in argv[1:] if not str(a).startswith("-")][:2]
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
    """Every `*.provenance.json` under the Runbook (outside items/), indexed by the files they list as outputs; the
    newest record wins when several list the same file."""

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
            if (folder == self.root and rel and rel[0] == ITEMS_DIR) or REBUILT_DIR in rel[:-1]:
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


def _when(rec):
    """The time a record was written (naive datetime), or None."""
    try:
        t = _dt.datetime.fromisoformat(str(rec.get("time") or ""))
    except ValueError:
        return None
    return t.replace(tzinfo=None)


# ================================================================ tracing

class Step:
    def __init__(self, record_path, rec):
        self.record = Path(record_path)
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


def _file_refs(step):
    """(existing files, missing path-like tokens) that a step names as inputs: argv values (also inside
    'A:path:B' tokens), inputs.*.file, inputs.images, Names tables, the script."""
    refs, missing = [], []
    outs = set(step.outputs)
    out_val = _out_value(step.argv)
    skip_next = False
    args = step.argv[2:] if step.key == ("script",) else step.argv[1:]

    def consider(tok):
        if not tok or _is_url(tok) or tok.startswith("#"):
            return
        p = _abs(tok, step.cwd)
        if p.is_file():
            if str(p) not in outs:
                refs.append(str(p))
            return
        if (os.sep in tok or "/" in tok) and p.parent.is_dir() and p.suffix and str(p) not in outs \
                and not p.is_dir() and tok != out_val:
            missing.append(str(p))

    for i, t in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if t in _DATASET_OPTS or t == "--runbook" or t in _OUT_OPTS:
            skip_next = True
            continue
        if t.startswith("-") and "=" not in t:
            continue
        val = t.split("=", 1)[1] if t.startswith("-") else t
        if t.startswith(tuple(o + "=" for o in _DATASET_OPTS + _OUT_OPTS + ("--runbook",))):
            continue
        if ":" in val and not _is_url(val) and not Path(val).exists():
            for part in val.split(":"):
                consider(part)
        else:
            consider(val)
    ins = step.rec.get("inputs") or {}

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


class Trace:
    """The chain of records behind one image: steps (in build order), hand-made inputs, problems."""

    def __init__(self, root, image):
        self.root = Path(root).resolve()
        self.image = Path(image).resolve()
        self.records = Records(self.root)
        self.steps = {}           # record path -> Step
        self.order = []
        self.inputs = []          # hand-made input files (absolute)
        self.problems = []
        self.notes = []           # 'good to know' lines found while tracing
        self._seen = set()
        self.final = None
        self._run()

    def _rel(self, p):
        return _rel(p, self.root)

    def _untraceable(self, f):
        """Files that commands make (anything under results/, any image) need a record; an image the owner
        supplied belongs in the Runbook's external/ folder."""
        p = Path(f)
        try:
            rel = p.resolve().relative_to(self.root)
        except ValueError:
            rel = None
        if rel is not None and rel.parts[:1] == ("external",):
            return False
        return _is_image(p) or (rel is not None and rel.parts[:1] == ("results",))

    def _visit_file(self, f, consumer=None):
        if f in self._seen:
            return self.records.producer(f)
        self._seen.add(f)
        prod = self.records.producer(f)
        if prod is not None:
            self._visit_step(prod)
            return prod
        if self._untraceable(f):
            who = f" (read by {self._rel(consumer.record)})" if consumer is not None else ""
            self.problems.append(f"{self._rel(f)}{who}: no record of how it was made. Make it with a cartoagent "
                                 "command, or with a saved script that calls cartoagent.record.write")
        elif f not in self.inputs:
            self.inputs.append(f)
        return None

    def _visit_step(self, rp):
        if rp in self.steps:
            return
        rec = _load_json(rp)
        if not isinstance(rec, dict):
            self.problems.append(f"{self._rel(rp)}: not a readable record")
            return
        st = Step(rp, rec)
        if str(rp) == str(self.final) and st.role != "build":
            # the designated image itself comes from a command that makes a choice (e.g. the map `domains` writes):
            # the rebuild runs that command again, so that `figures verify` compares the image it makes
            st.role, st.was_choice = "build", st.role == "choice"
        self.steps[rp] = st
        self._check_step(st)
        st.refs, st.missing = _file_refs(st)
        if st.role != "build":
            # a kept choice is replayed from its saved outputs: what it was made from is not traced (its own
            # hand-made inputs are kept, so that `--recompute` can rerun it)
            st.refs = [] if st.role == "saved" else \
                [f for f in st.refs if self.records.producer(f) is None and not self._untraceable(f)]
            st.missing = []
            for f in st.refs:
                if f not in self.inputs:
                    self.inputs.append(f)
            self.order.append(rp)
            return
        for m in st.missing:
            self.problems.append(f"{self._rel(m)}: named by {self._rel(rp)} but no longer there")
        for f in st.refs:
            dep = self._visit_file(f, consumer=st)
            if dep is not None and dep != rp and dep not in st.deps:
                st.deps.append(dep)
                self._check_order(st, f, dep)
        self.order.append(rp)          # post-order: dependencies first

    def _check_order(self, st, f, dep):
        """A file made again after this step read it: the newest record is not the one this step's image used."""
        made, read = _when(self.steps[dep].rec) if dep in self.steps else None, _when(st.rec)
        if made is not None and read is not None and made > read:
            self.problems.append(f"{self._rel(f)}: made again by {self._rel(dep)} ({made:%Y-%m-%d %H:%M:%S}) after "
                                 f"{self._rel(st.record)} read it ({read:%Y-%m-%d %H:%M:%S}); rerun "
                                 f"{self._rel(st.record)} so that its image uses the file as it is now")

    def _check_step(self, st):
        rel = self._rel(st.record)
        if st.key == ("script",):
            if st.script is None or (len(st.argv) > 1 and st.argv[1] in ("-c", "-")):
                self.problems.append(f"{rel}: made by `python -c` or standard input; save the code as a script that "
                                     "calls cartoagent.record.write")
            elif not Path(st.script).is_file():
                self.problems.append(f"{rel}: its script {st.script} is gone")
            else:
                want = (st.rec.get("script") or {}).get("sha256")
                if want and tools.sha256_file(st.script) != want:
                    self.problems.append(f"{rel}: the script {self._rel(st.script)} changed after it ran; run it "
                                         "again so its record matches")
        elif st.key == ("other",):
            self.problems.append(f"{rel}: made by `{' '.join(st.argv[:2])}`, not a cartoagent command or a "
                                 "recorded script")
        if st.role in ("choice", "saved"):
            return              # kept choices may be edited by hand later; their readers' input checksums decide
        for info in st.rec.get("output_checksums") or []:
            if not isinstance(info, dict) or not info.get("path"):
                continue
            p = _abs(info["path"], st.cwd)
            want = info.get("sha256")
            if want and p.is_file() and tools.sha256_file(p) != want:
                self.problems.append(f"{self._rel(p)}: changed after {rel} wrote it; rerun that step")

        def walk(o):
            if isinstance(o, dict):
                f, want = o.get("file"), o.get("sha256")
                if isinstance(f, str) and want and Path(f).is_file() and tools.sha256_file(f) != want:
                    self.problems.append(f"{self._rel(f)}: changed after {rel} read it; rerun that step")
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk({k: v for k, v in (st.rec.get("inputs") or {}).items() if k != "dataset"})

    def _run(self):
        if not self.image.is_file():
            raise UserFixableError(f"no such image: {self.image}")
        prod = self.records.producer(self.image)
        if prod is None:
            self.problems.append(f"{self._rel(self.image)}: no record of how it was made (no *.provenance.json "
                                 "lists it as an output)")
            return
        self.final = prod
        self._visit_step(prod)
        if prod in self.steps and getattr(self.steps[prod], "was_choice", False):
            self.notes.append(f"The image is made by `{self.steps[prod].command}`, which also makes a choice (its "
                              "regions or groups): the rebuild runs it again rather than replaying a saved result.")


# ================================================================ building an item

def _dataset_value(argv):
    for i, t in enumerate(argv):
        if t in _DATASET_OPTS and i + 1 < len(argv):
            return argv[i + 1]
        for o in _DATASET_OPTS:
            if t.startswith(o + "="):
                return t.split("=", 1)[1]
    return None


def _alias_entry(root, alias):
    """The runbook.yaml entry of an Alias of the Runbook at `root` ({ref, local, public, ...}), or None."""
    from cartoagent import runbook as rbmod
    try:
        entries, _ = rbmod.dataset_entries(rbmod.load_meta(root))
    except (UserFixableError, OSError):
        return None
    return entries.get(alias)


def _alias_dataset(root, alias, item_folder):
    """(entry, ref) for a Dataset named by an Alias of the Runbook: its public Catalog when it has one, else its
    ref or local folder."""
    e = _alias_entry(root, alias)
    if e is None:
        return None, None
    for k in ("public", "ref"):
        v = e.get(k)
        if v and (_is_url(v) or not Path(str(v)).expanduser().exists()):
            return ({"name": alias, "where": "online Catalog" if _is_url(v) else "Dataset", "address": v, "id": None,
                     "sample": None, "dated_id": bool(re.search(r"-20\d{6}(-|$)", str(v))), "public_copy": None,
                     "route": None, "checksums": None}, v)
    v = e.get("local") or e.get("ref")
    if v:
        p = Path(str(v)).expanduser()
        p = p if p.is_absolute() else Path(root) / p
        ref = _rel_any(p, item_folder)
        return ({"name": alias, "where": "local Catalog or Run directory", "address": ref, "id": None,
                 "sample": None, "dated_id": False, "public_copy": e.get("public"), "route": None,
                 "checksums": None}, ref)
    return None, None


def _dataset_entry(rec, item_folder, root, argv=None):
    """The data source of one step (from inputs.dataset, else its -d Alias) and the Dataset reference its commands
    should use."""
    ins = rec.get("inputs") or {}
    d = ins.get("dataset")
    given = _dataset_value(argv or rec.get("argv") or [])
    if not isinstance(d, dict) and not (isinstance(d, str) and ins.get("catalog")) and given:
        e, ref = _alias_dataset(root, given, item_folder)
        if e is not None:
            return e, ref
    if isinstance(d, dict):
        kind = d.get("input_kind") or ""
        cat = d.get("catalog")
        run_root = d.get("run_root")
        if kind.startswith("remote") or (cat and _is_url(cat)):
            ref, where = cat, "online Catalog"
        elif run_root:
            ref, where = _rel_any(run_root, item_folder), "local Run directory"
        elif cat:
            ref, where = _rel_any(cat, item_folder), "local Catalog"
        else:
            ref, where = d.get("alias") or d.get("id"), "Dataset"
            if d.get("alias"):
                ae, aref = _alias_dataset(root, d["alias"], item_folder)
                if ae is not None:
                    ref, where = aref, ae["where"]
        ident = d.get("sample_id") or d.get("id")
        e = {"name": d.get("alias") or d.get("id"), "where": where, "address": ref, "id": d.get("id"),
             "sample": d.get("sample"), "dated_id": bool(re.search(r"-20\d{6}(-|$)", str(ident or ""))),
             "public_copy": d.get("public_copy"), "route": d.get("route"),
             "checksums": {k: v for k, v in (d.get("fingerprint") or {}).items()} if where != "online Catalog"
             else None}
        return e, ref
    if isinstance(d, str):            # records from before the full Dataset record
        cat = ins.get("catalog")
        if not cat:
            ae, aref = _alias_dataset(root, d, item_folder)
            if ae is not None:
                ae.update(id=ins.get("dataset_id"), sample=ins.get("sample"),
                          dated_id=ae["dated_id"] or bool(re.search(r"-20\d{6}(-|$)", str(ins.get("dataset_id") or ""))))
                return ae, aref
        e = {"name": d, "where": "online Catalog" if cat and _is_url(cat) else "Dataset", "address": cat or d,
             "id": ins.get("dataset_id"), "sample": ins.get("sample"),
             "dated_id": bool(re.search(r"-20\d{6}(-|$)", str(ins.get("dataset_id") or ""))),
             "public_copy": None, "route": None, "checksums": None}
        return e, cat or d
    if given:
        if _is_url(given):
            return ({"name": given, "where": "online Catalog", "address": given, "id": None, "sample": None,
                     "dated_id": bool(re.search(r"-20\d{6}(-|$)", given)), "public_copy": None, "route": None,
                     "checksums": None}, given)
        if Path(given).expanduser().exists():
            ref = _rel_any(Path(given).expanduser(), item_folder)
            return ({"name": given, "where": "local Catalog or Run directory", "address": ref, "id": None,
                     "sample": None, "dated_id": False, "public_copy": None, "route": None, "checksums": None}, ref)
        return ({"name": given, "where": "Dataset", "address": given, "id": None, "sample": None,
                 "dated_id": bool(re.search(r"-20\d{6}(-|$)", given)), "public_copy": None, "route": None,
                 "checksums": None}, given)
    return None, None


def _frames(rec):
    return [i for i in ((rec.get("notes") or {}).get("images") or []) if isinstance(i, dict) and i.get("frame")]


def _uses_names(st):
    return "--draft-names" in st.argv or any(
        isinstance(info, dict) and info.get("draft_used")
        for layers in (st.rec.get("names") or {}).values() if isinstance(layers, dict) for info in layers.values())


def _names_tables(st):
    """{layer: table path} of the Names tables a step read (its names record, else params.names of a plot)."""
    out = {}
    pn = (st.rec.get("params") or {}).get("names")
    if isinstance(pn, dict):
        for layer, path in pn.items():
            if isinstance(path, str) and Path(path).is_file():
                out[layer] = str(_abs(path, st.cwd))
    for layers in (st.rec.get("names") or {}).values():
        if not isinstance(layers, dict):
            continue
        for layer, info in layers.items():
            tabs = (info or {}).get("tables") if isinstance(info, dict) else None
            if tabs:
                out[layer] = str(_abs(tabs[-1], st.cwd))
    return out


def _parser_has(argv, option):
    """Whether the cartoagent command of argv takes `option` (e.g. --names)."""
    from cartoagent.cli import build_parser
    try:
        args = build_parser().parse_args([a for a in argv[1:]])
    except SystemExit:
        return False
    return hasattr(args, option.lstrip("-").replace("-", "_"))


def _script_dataset(st, rest, i):
    """Whether a script's -d/--dataset at rest[i] names the Dataset its record says it opened (a script may use -d
    for something else, e.g. a resolution)."""
    v = rest[i].split("=", 1)[1] if "=" in rest[i] else (rest[i + 1] if i + 1 < len(rest) else "")
    d = (st.rec.get("inputs") or {}).get("dataset")
    return bool(d) and bool(v) and not re.fullmatch(r"[\d.]+", v)


class _Builder:
    def __init__(self, root, trace, name, folder, data_limit_mb):
        self.root, self.tr, self.name, self.folder = Path(root).resolve(), trace, name, Path(folder)
        self.limit = float(data_limit_mb)
        self.map = {}             # absolute path -> item-relative path (replay)
        self.prefix_map = {}      # absolute output prefix / folder -> item-relative
        self.recompute_map = {}
        self.copies = []          # (source abs, item rel, kind)
        self.steps = []
        self.notes = list(trace.notes)   # 'good to know' lines
        self.used_names = set()

    # -------------------------------------------------------------- paths
    def _unique(self, rel):
        base, n = rel, 2
        while rel in self.used_names:
            p = Path(base)
            rel = (p.parent / f"{p.stem}-{n}{p.suffix}").as_posix()
            n += 1
        self.used_names.add(rel)
        return rel

    def _copy_input(self, src, kind):
        if src in self.map:
            return self.map[src]
        sub = {"roi": "rois", "names": "names", "script": "scripts", "choice": "choices",
               "image": "images"}.get(kind, "tables")
        folder = "scripts" if kind == "script" else f"inputs/{sub}"
        rel = self._unique(f"{folder}/{Path(src).name}")
        self.map[src] = rel
        self.copies.append((src, rel, kind))
        return rel

    def _input_kind(self, f):
        s = Path(f).name.lower()
        if s.endswith((".geojson", ".roi.json")):
            return "roi"
        if "/names/" in Path(f).as_posix() or s.endswith(".names.tsv"):
            return "names"
        if _is_image(f):
            return "image"
        return "table"

    # -------------------------------------------------------------- tokens
    def _map_token(self, tok, cwd, mapping, outputs=()):
        if _is_url(tok) or tok.startswith("#") or not tok:
            return tok
        p = str(_abs(tok, cwd))
        if p in mapping:
            return mapping[p]
        if p in self.prefix_map:
            return self.prefix_map[p]
        for o in outputs:            # an output prefix the step completes (--out PREFIX -> PREFIX.png)
            if o.startswith(p) and o != p and "/" not in o[len(p):] and o in mapping:
                return str(Path(mapping[o]).parent / Path(p).name)
        if ":" in tok and not Path(tok).exists():
            parts = tok.split(":")
            new = [self._map_token(x, cwd, mapping, outputs) if x else x for x in parts]
            if new != parts:
                return ":".join(new)
        return tok

    def _rewrite(self, st, dataset_ref, mapping, out_prefix_rel):
        argv = list(st.argv)
        out = []
        if st.key == ("script",):
            out = ["python", self.map.get(str(_abs(st.script, st.cwd))) or
                   self.map.get(str(_abs(argv[1], st.cwd)), argv[1])]
            rest = argv[2:]
        else:
            out = ["cartoagent"]
            rest = argv[1:]
        script = st.key == ("script",)     # a script's own options are kept as they are (only paths are mapped)
        i = 0
        while i < len(rest):
            t = rest[i]
            opt = t.split("=", 1)[0] if t.startswith("--") and "=" in t else t
            if opt in _DROP_OPTS and not script:
                i += 1 + (_DROP_OPTS[opt] if "=" not in t else 0)
                continue
            if opt in _DATASET_OPTS and dataset_ref and (not script or _script_dataset(st, rest, i)):
                out += [opt, dataset_ref]
                i += 1 if "=" in t else 2
                continue
            if opt in _OUT_OPTS and not script:
                out += [opt, out_prefix_rel]
                i += 1 if "=" in t else 2
                continue
            if t.startswith("-") and "=" in t and t.startswith("--"):
                k, v = t.split("=", 1)
                out.append(f"{k}={self._map_token(v, st.cwd, mapping, st.outputs)}")
            elif t.startswith("-") and not re.fullmatch(r"-[\d.]+", t):
                out.append(t)
            else:
                out.append(self._map_token(t, st.cwd, mapping, st.outputs))
            i += 1
        return out

    # -------------------------------------------------------------- data pieces
    def _piece_for(self, st):
        """(kind 'export' | 'table', source info) of the data piece one draw step can be replayed from, else
        (None, reason)."""
        if st.key[:1] != ("draw",) or len(st.key) < 2 or st.key[1] not in ("factors", "genes", "molecules"):
            return None, None
        if "--molecules" in st.argv or any(a.startswith("--molecules=") for a in st.argv):
            return None, None          # drawn from a saved table, which is kept as it is (_saved_molecules)
        imgs = _frames(st.rec)
        if not imgs:
            return None, "no frame in its record"
        bounds = {tuple(i["frame"].get("bounds") or ()) for i in imgs}
        if len(bounds) != 1:
            return None, "several frames in one command"
        kind = st.key[1]
        if kind in ("factors", "genes"):
            inputs = {i.get("input") for i in imgs}
            routes = {i.get("route") for i in imgs}
            if routes <= {"pmtiles", "fic"} and len(inputs) == 1:
                tsv = next(iter(inputs))
                if tsv and str(tsv).endswith(".tsv") and Path(tsv).is_file() and Path(tsv[:-4] + ".index").is_file():
                    if kind == "genes" or routes == {"pmtiles"}:
                        return "export", {"tsv": tsv}
            if kind == "genes":
                return None, "its molecule export is no longer in the cache"
        return "table", {"frame": imgs[0]["frame"], "images": imgs}

    def _make_table_piece(self, st, info, dest):
        """Write the load_molecules table a draw step read (same bbox, layers, genes, Route) to dest."""
        from cartoagent import layers as laymod, molecules as M
        from cartoagent.cli import build_parser
        from cartoagent.dataset import open_from_args
        args = build_parser().parse_args(st.argv[1:])
        _, ref = _dataset_entry(st.rec, self.folder, self.root, st.argv)
        if ref:
            args.dataset = ref if _is_url(ref) or Path(ref).is_absolute() else str((self.folder / ref).resolve()) \
                if (self.folder / ref).exists() else ref
        args.runbook = None
        old = os.getcwd()
        try:
            if Path(st.cwd).is_dir():
                os.chdir(st.cwd)
            ds = open_from_args(args)
            fr = info["frame"]
            b = [float(v) for v in fr["bounds"]]
            imgs = info["images"]
            route = next((i.get("molecule_route") for i in imgs if i.get("molecule_route") in M.ROUTES), "auto")
            if st.key[1] == "factors":
                lays = [laymod.resolve(ds, i["layer"]) for i in imgs if i.get("layer")]
                df = M.load_molecules(ds, bbox=b, layers=lays, source=route)
            else:
                scale = float(fr["scale"])
                jit = float(getattr(args, "jitter", 0.8) or 0.0)
                pu = getattr(args, "point_um", None)
                m = jit + (float(pu) / 2 + scale if pu is not None else 0.0) + 1e-6
                lays = laymod.resolve_many(ds, args.layers) if (args.layers or not (args.genes or args.density)) else []
                genes = [g.strip() for g in (args.genes or "").split(",") if g.strip()]
                full = lays or args.density or args.density_background or args.alpha_by_density
                df = M.load_molecules(ds, bbox=(b[0] - m, b[1] - m, b[2] + m, b[3] + m), layers=lays,
                                      genes=None if full else (genes or None), source=route)
            M.write_saved(df, dest)
        finally:
            os.chdir(old)
        return dest

    # -------------------------------------------------------------- build
    def build(self):
        tr = self.tr
        order = [tr.steps[r] for r in tr.order]
        consumed = {}
        for st in order:
            for d in st.deps:
                consumed.setdefault(d, set()).update(set(st.refs))
        # scripts and hand-made inputs
        for st in order:
            if st.script:
                self._copy_input(str(_abs(st.script, st.cwd)), "script")
                a1 = str(_abs(st.argv[1], st.cwd)) if len(st.argv) > 1 else None
                if a1 and a1 != str(_abs(st.script, st.cwd)) and Path(a1).is_file():
                    self._copy_input(a1, "script")
        self._saved_molecules(order)
        for f in tr.inputs:
            self._copy_input(f, self._input_kind(f))
        # outputs: build steps -> rebuilt/, choice steps -> inputs/ (saved) and rebuilt/recompute/ (rerun)
        used_rebuilt = set()
        for n, st in enumerate(order, 1):
            st.id = f"s{n}"
            if st.role in ("choice", "saved"):
                for o in st.outputs:
                    if o in consumed.get(str(st.record), set()):
                        kind = ("roi" if o.lower().endswith(".geojson") else
                                "names" if self._input_kind(o) == "names" else "choice")
                        self._copy_input(o, kind)
                if st.role == "saved":
                    continue
                folder = f"{REBUILT_DIR}/recompute/{st.id}"
                for o in st.outputs:
                    self.recompute_map[o] = f"{folder}/{Path(o).name}"
                continue
            names = {Path(o).name for o in st.outputs}
            folder = REBUILT_DIR if not (names & used_rebuilt) else f"{REBUILT_DIR}/{st.id}"
            if folder == REBUILT_DIR:
                used_rebuilt |= names
            for o in st.outputs:
                self.map[o] = f"{folder}/{Path(o).name}"
                self.prefix_map.setdefault(str(Path(o).parent), folder)
            st.folder = folder
        # data pieces
        pieces, total = {}, 0
        tmp = Path(tempfile.mkdtemp(prefix="cartoagent-item-"))
        try:
            for st in order:
                if st.role != "build":
                    continue
                kind, info = self._piece_for(st)
                if kind is None:
                    if info:
                        st.piece_note = info
                    continue
                if kind == "export":
                    tsv = Path(info["tsv"])
                    digest = tools.sha256_file(tsv)
                    if digest in pieces:
                        st.piece = pieces[digest]["rel"]
                        continue
                    rel = self._unique(f"inputs/data/{Path(self._out_of(st)).name}.{tsv.name}")
                    size = tsv.stat().st_size + Path(str(tsv)[:-4] + ".index").stat().st_size
                    pieces[digest] = {"rel": rel, "src": [tsv, Path(str(tsv)[:-4] + ".index")], "size": size,
                                      "kind": "export", "from": str(tsv)}
                    st.piece = rel
                else:
                    dest = tmp / f"{st.id}.molecules.tsv"
                    try:
                        self._make_table_piece(st, info, dest)
                    except Exception as e:    # noqa: BLE001 - no piece: the step reads the source
                        st.piece_note = f"its data piece could not be made ({type(e).__name__}: {e})"
                        continue
                    digest = tools.sha256_file(dest)
                    if digest in pieces:
                        st.piece = pieces[digest]["rel"]
                        continue
                    rel = self._unique(f"inputs/data/{Path(self._out_of(st)).name}.molecules.tsv")
                    pieces[digest] = {"rel": rel, "src": [dest], "size": dest.stat().st_size, "kind": "table",
                                      "from": "molecule table (load_molecules) of the step's box"}
                    st.piece = rel
            total = sum(p["size"] for p in pieces.values())
            self.data = {"limit_mb": self.limit, "total_mb": round(total / 1024 ** 2, 3),
                         "saved": bool(pieces) and total <= self.limit * 1024 ** 2, "pieces": []}
            if pieces and not self.data["saved"]:
                self.notes.append(f"The data pieces would take {total / 1024 ** 2:.1f} MB (over {self.limit:g} MB), "
                                  "so they are not kept: every rebuild reads the original data.")
                for st in order:
                    st.piece = None
            if self.data["saved"]:
                for digest, p in pieces.items():
                    dests = [p["rel"]] + ([p["rel"][:-4] + ".index"] if p["kind"] == "export" else [])
                    for src, d in zip(p["src"], dests):
                        out = self.folder / d
                        out.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(src, out)
                    self.data["pieces"].append({"path": p["rel"], "kind": p["kind"],
                                                "from": _rel_place(p["from"], self.root)
                                                if Path(p["from"]).exists() else p["from"],
                                                "sha256": digest, "size": p["size"],
                                                "index": dests[1] if len(dests) > 1 else None})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # copies
        for src, rel, kind in self.copies:
            out = self.folder / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
        # commands
        for st in order:
            self.steps.append(self._step_entry(st))
        return self.steps

    def _saved_molecules(self, order):
        """A draw step that itself read a saved molecule table (--molecules FILE): FILE (and its .index, for a punkst
        export) is the step's data, kept in inputs/data/ whatever its size or place (also the cartoagent cache)."""
        self.molecule_inputs = []
        for st in order:
            if st.key[:1] != ("draw",):
                continue
            for i, t in enumerate(st.argv):
                v = st.argv[i + 1] if t == "--molecules" and i + 1 < len(st.argv) else \
                    t.split("=", 1)[1] if t.startswith("--molecules=") else None
                if not v:
                    continue
                src = str(_abs(v, st.cwd))
                if src in self.map or not Path(src).is_file() or self.tr.records.producer(src) is not None:
                    continue
                rel = self._unique(f"inputs/data/{Path(src).name}")
                self.map[src] = rel
                idx = Path(src[:-4] + ".index") if src.endswith(".tsv") else None
                pairs = [(Path(src), rel)] + ([(idx, rel[:-4] + ".index")] if idx and idx.is_file() else [])
                for a, b in pairs:
                    (self.folder / b).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(a, self.folder / b)
                self.molecule_inputs.append({"path": rel, "kind": "data", "source": _rel_place(src, self.root),
                                             "sha256": tools.sha256_file(src), "size": Path(src).stat().st_size,
                                             "index": pairs[1][1] if len(pairs) > 1 else None})

    def _out_of(self, st):
        o = _out_value(st.argv)
        return str(_abs(o, st.cwd)) if o else (st.outputs[0] if st.outputs else st.id)

    def _step_entry(self, st):
        ds_entry, ref = _dataset_entry(st.rec, self.folder, self.root, st.argv)
        portable = ref
        if ds_entry and ds_entry["where"] == "Dataset" and st.role != "saved" and \
                _alias_entry(self.root, str(ref)) is not None:
            self.notes.append(f"Step {st.id} names its Dataset by the Alias '{ref}' of the Runbook, which has no "
                              "online Catalog: run it from the Runbook folder.")
        out_val = _out_value(st.argv)
        e = {"id": st.id, "what": describe(st, self), "role": st.role, "command": st.command,
             "record": _rel(st.record, self.root), "ran": st.rec.get("time"),
             "as_run": tools.relativize(shlex.join(st.argv), self.root), "cwd": _rel_any(st.cwd, self.root),
             "code": _code_of(st.rec), "after": [self.tr.steps[d].id for d in st.deps if d in self.tr.steps],
             "comment": ""}
        if st.script:
            e["script"] = {"path": self.map.get(str(_abs(st.script, st.cwd))),
                           "sha256": (st.rec.get("script") or {}).get("sha256")}
        if st.role == "saved":
            e["outputs"] = [self.map[o] for o in st.outputs if o in self.map]
            return e
        if st.role == "choice":
            pre = f"{REBUILT_DIR}/recompute/{st.id}/{Path(out_val).name}" if out_val else None
            cmd = self._rewrite(st, portable, {**self.map, **self.recompute_map}, pre)
            e["recompute"] = shlex.join(cmd)
            e["saved_outputs"] = [{"saved": self.map[o], "recomputed": self.recompute_map[o]}
                                  for o in st.outputs if o in self.map]
            e["outputs"] = [self.map[o] for o in st.outputs if o in self.map]
            return e
        pre = f"{st.folder}/{Path(out_val).name}" if out_val else None
        cmd = self._rewrite(st, portable, self.map, pre)
        if st.key[:1] == ("draw",):
            frames = _frames(st.rec)
            scales = {i["frame"].get("scale") for i in frames}
            if (st.rec.get("params") or {}).get("scale") is None and len(scales) == 1 and "--scale" not in cmd:
                cmd += ["--scale", f"{next(iter(scales)):g}"]     # replay the scale chosen automatically
        tables = _names_tables(st)
        if tables and st.key[:1] != ("script",) and _parser_has(st.argv, "--names"):
            have = " ".join(cmd)
            for layer, path in tables.items():
                rel = self.map.get(path) or self._late_copy(path, "names")
                if rel not in have:
                    cmd += ["--names", f"{layer}:{rel}"]
        e["from_source"] = shlex.join(cmd)
        piece = getattr(st, "piece", None)
        if piece:
            e["data_piece"] = piece
            e["replay"] = shlex.join(cmd + ["--molecules", piece])
        else:
            e["replay"] = e["from_source"]
            if getattr(st, "piece_note", None) and st.key[:1] == ("draw",):
                e["data_note"] = f"reads the original data ({st.piece_note})"
        e["outputs"] = [self.map[o] for o in st.outputs if o in self.map]
        return e

    def _late_copy(self, src, kind):
        rel = self._copy_input(src, kind)
        out = self.folder / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        return rel


def _code_of(rec):
    c = rec.get("code") or {}
    return {"commit": c.get("commit") or rec.get("git_commit"),
            "uncommitted_edits": c.get("uncommitted_edits"), "changed_files": c.get("changed_files") or []}


def _fmt_box(b):
    return f"x {b[0]:g}–{b[2]:g} µm, y {b[1]:g}–{b[3]:g} µm"


def describe(st, builder=None):
    """One plain sentence for a step."""
    key, rec = st.key, st.rec
    imgs = _frames(rec)
    where = ""
    if imgs:
        fr = imgs[0]["frame"]
        where = f" over {_fmt_box(fr['bounds'])} at {fr['scale']:g} µm per pixel"
    if key[:2] == ("draw", "factors"):
        lays = ", ".join(dict.fromkeys(str(i.get("layer")) for i in imgs)) or "the model"
        return f"Draw the map of {lays} (each pixel coloured by its factor or cluster){where}."
    if key[:2] == ("draw", "genes"):
        genes = [g.strip() for g in str((rec.get("params") or {}).get("genes") or "").split(",") if g.strip()]
        what = (f" of {', '.join(genes)} (each pixel coloured by the gene of its transcripts)" if genes else "")
        return f"Draw the gene map{what}{where}."
    if key[:2] == ("draw", "molecules"):
        return f"Draw every molecule as a point{where}."
    if key[:1] == ("draw",):
        return f"Draw the {key[1] if len(key) > 1 else ''} map{where}."
    if key[:2] == ("plot", "panel"):
        return "Lay out the maps as one figure with titles, legends and scale bars."
    if key[:1] == ("plot",):
        return f"Draw the {key[1] if len(key) > 1 else ''} plot."
    if key[:1] == ("roi",):
        return (f"Find the regions (`roi {key[1] if len(key) > 1 else ''}`). Their outlines are kept in inputs/, "
                "so a rebuild uses the same outlines.")
    if st.key == ("script",):
        rel = builder.map.get(str(_abs(st.script, st.cwd))) if builder and st.script else st.script
        return f"Run the script {rel}."
    if st.role == "saved":
        outs = ", ".join(builder.map[o] for o in st.outputs if builder and o in builder.map) if builder else ""
        return (f"Kept as made by `cartoagent {' '.join(key)}`" + (f": {outs}" if outs else "") + ".")
    if st.role == "choice":
        return f"Make a choice with `cartoagent {' '.join(key)}`; its result is kept in inputs/ and replayed."
    return f"Run `cartoagent {' '.join(key)}`."


def _versions(trace):
    steps = [trace.steps[r] for r in trace.order]
    commits = []
    for st in steps:
        c = _code_of(st.rec)
        if c["commit"] and c not in commits:
            commits.append(c)
    latest = next((st.rec for st in reversed(steps) if st.rec.get("record_version")), None)
    # saved steps (annotation, Names tables) are never rerun: their versions do not matter for a rebuild
    return {"cartoagent": commits, "tools": (latest or {}).get("tool_versions"),
            "python": (latest or {}).get("python"),
            "recorded_by_all_steps": all(st.rec.get("record_version") for st in steps if st.role != "saved")}


def _boxes(trace, builder):
    out = []
    for r in trace.order:
        st = trace.steps[r]
        for i in _frames(st.rec):
            fr = i["frame"]
            out.append({"step": st.id, "image": builder.map.get(str(_abs(i.get("path"), st.cwd)), i.get("path")),
                        "layer": i.get("layer") or i.get("kind"), "roi": i.get("roi"),
                        "bounds_um": fr.get("bounds"), "um_per_px": fr.get("scale"), "size_px": fr.get("size"),
                        "orient": (fr.get("orient") or {}).get("name")})
        ov = (st.rec.get("notes") or {}).get("overview")
        if isinstance(ov, dict) and ov.get("box_um"):
            out.append({"step": st.id, "image": builder.map.get(str(_abs(ov.get("path"), st.cwd)), ov.get("path")),
                        "layer": "overview box", "roi": None, "bounds_um": ov.get("box_um"),
                        "um_per_px": ov.get("um_per_px"), "size_px": ov.get("size"), "orient": None})
    return out


def _rois(trace, builder):
    out, seen = [], set()
    for r in trace.order:
        st = trace.steps[r]
        for roi in (st.rec.get("inputs") or {}).get("rois") or []:
            if not isinstance(roi, dict):
                continue
            f = str(_abs(roi.get("file"), st.cwd)) if roi.get("file") else None
            key = (roi.get("name"), f)
            if key in seen:
                continue
            seen.add(key)
            out.append({"name": roi.get("name"), "file": builder.map.get(f), "hash": roi.get("hash"),
                        "sha256": roi.get("sha256") or (tools.sha256_file(f) if f and Path(f).is_file() else None),
                        "made_by": next((trace.steps[d].id for d in st.deps
                                         if f in trace.steps[d].outputs), None)})
    return out


def _caption_files(image):
    """The image's .caption.md / .message.md (X.png -> X.caption.md, else the item prefix without the plot kind)."""
    from cartoagent import figures as F
    p = Path(image)
    stem = p.name[: -len(p.suffix)]
    out = {}
    for suf in NOTE_SUFFIXES:
        cands = [p.parent / f"{stem}{suf}"]
        parts = stem.split(".")
        if len(parts) > 1 and parts[-1] in F.PLOT_KINDS:
            cands.append(p.parent / (".".join(parts[:-1]) + suf))
        f = next((c for c in cands if c.is_file()), None)
        if f is not None:
            out[suf] = f
    return out


def add(root, image, name=None, figure=None, data_limit_mb=DATA_LIMIT_MB, dry_run=False):
    """Make `image` a display item of the Runbook at `root`. Returns the item dict (item.json content) plus
    'folder'. Refuses (exit 4, with `result.problems`) when a step cannot be traced or an input changed."""
    root = Path(root).resolve()
    image = Path(image).resolve()
    if image.suffix.lower() != ".png":
        png = image.with_suffix(".png")
        if not png.is_file():
            raise UserFixableError(f"{image}: a display item needs its PNG ({png.name}) as the reference image")
        image = png
    name = check_name(name or default_name(image))
    folder = item_dir(root, name)
    if folder.exists():
        raise UserFixableError(f"display item '{name}' exists ({_rel(folder, root)}); remove it first "
                               f"(`cartoagent figures remove {name}`) or give --name")
    for other in list_items(root):
        if other.get("source", {}).get("image") == _rel(image, root):
            raise UserFixableError(f"{_rel(image, root)} is already the display item '{other['name']}'")
    tr = Trace(root, image)
    if tr.problems:
        err = UserFixableError(f"cannot make {_rel(image, root)} a display item: {len(tr.problems)} step(s) or "
                               "input(s) cannot be traced:\n  - " + "\n  - ".join(tr.problems))
        err.result = {"image": str(image), "problems": tr.problems}
        raise err
    if dry_run:
        return {"name": name, "folder": str(folder), "steps": [_rel(r, root) for r in tr.order],
                "inputs": [_rel(f, root) for f in tr.inputs], "dry_run": True}
    folder.mkdir(parents=True)
    try:
        item = _assemble(root, tr, image, name, folder, figure, data_limit_mb)
        big, warn = _big_files(folder)
        if big:
            raise UserFixableError(f"cannot keep display item {name}: git refuses files over "
                                   f"{_MAX_BYTES // 1024 ** 2} MB, and the item would hold "
                                   + ", ".join(f"{f} ({mb:.0f} MB)" for f, mb in big)
                                   + ". Make the input smaller, or give a smaller --max-data-mb for data pieces")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    item["size_warnings"] = [f"display item {name}: {f} is {mb:.1f} MB (over {_WARN_BYTES // 1024 ** 2} MB, large "
                             "for git)" for f, mb in warn]
    return item


def _big_files(folder):
    """([(file, MB)] over the git limit, [(file, MB)] over the warning size) in an item folder."""
    big, warn = [], []
    for f in sorted(Path(folder).rglob("*")):
        if not f.is_file() or REBUILT_DIR in f.relative_to(folder).parts[:1]:
            continue
        n = f.stat().st_size
        rel = f.relative_to(folder).as_posix()
        if n > _MAX_BYTES:
            big.append((rel, n / 1024 ** 2))
        elif n > _WARN_BYTES:
            warn.append((rel, n / 1024 ** 2))
    return big, warn


def _assemble(root, tr, image, name, folder, figure, data_limit_mb):
    b = _Builder(root, tr, name, folder, data_limit_mb)
    final = tr.steps[tr.final]
    # the image (+ PDF/SVG of the same stem) and its caption/message notes
    stem = image.name[: -len(image.suffix)]
    outputs = []
    for suf in SIBLING_SUFFIXES:
        src = image.parent / f"{stem}{suf}"
        if src.is_file():
            dest = folder / f"{name}{suf}"
            shutil.copyfile(src, dest)
            o = {"path": dest.name, "sha256": tools.sha256_file(dest), "size": dest.stat().st_size,
                 "source": _rel(src, root)}
            if suf == ".png":
                o["pixel_sha256"], o["size_px"] = pixel_digest(dest)
            outputs.append(o)
    notes_files = {}
    for suf, f in _caption_files(image).items():
        shutil.copyfile(f, folder / f"{name}{suf}")
        notes_files[suf.strip(".").split(".")[0]] = f"{name}{suf}"
    b.build()
    rebuilt_image = b.map.get(str(image))
    ins = []
    for src, rel, kind in b.copies:
        p = folder / rel
        ins.append({"path": rel, "kind": kind, "source": _rel(src, root), "sha256": tools.sha256_file(p),
                    "size": p.stat().st_size})
    for p in b.data.get("pieces") or []:
        ins.append({"path": p["path"], "kind": "data", "source": p["from"], "sha256": p["sha256"],
                    "size": p["size"], "index": p.get("index")})
    ins += getattr(b, "molecule_inputs", [])
    datasets, seen = [], {}
    for r in tr.order:
        st = tr.steps[r]
        if st.role == "saved":
            continue
        e, _ = _dataset_entry(st.rec, folder, root, st.argv)
        if e is None:
            continue
        key = e["address"]
        if key not in seen:
            e["used_by"] = []
            seen[key] = e
            datasets.append(e)
        else:
            for k, v in e.items():
                if seen[key].get(k) in (None, False) and v not in (None, False):
                    seen[key][k] = v
        seen[key]["used_by"].append(st.id)
    good = list(dict.fromkeys(b.notes))
    if any(_uses_names(tr.steps[r]) for r in tr.order):
        good.append("Draft names: some labels are draft names (`--draft-names`), not yet approved.")
    v = _versions(tr)
    if any(c.get("uncommitted_edits") for c in v["cartoagent"]):
        files = sorted({f for c in v["cartoagent"] for f in c.get("changed_files") or []})
        good.append("The cartoagent code had uncommitted edits when this was made (" + ", ".join(files) + ").")
    if not v["recorded_by_all_steps"]:
        good.append("Some steps were recorded before records kept tool and library versions; only their "
                    "cartoagent commit is known.")
    item = {
        "format": "cartoagent display item", "format_version": FORMAT_VERSION, "name": name,
        "title": _title(folder / notes_files["caption"]) if "caption" in notes_files else None,
        "figure": figure, "added": now(),
        "image": {"file": f"{name}.png", "rebuilt": rebuilt_image},
        "source": {"image": _rel(image, root), "record": _rel(tr.final, root), "runbook": root.name},
        "notes_files": notes_files,
        "data_sources": datasets, "data": b.data, "boxes": _boxes(tr, b), "rois": _rois(tr, b),
        "steps": b.steps, "inputs": ins, "outputs": outputs, "versions": v,
        "good_to_know": good, "status": "unchecked", "checks": [],
    }
    item["quick_check"] = quick_check(folder, item)
    write_item(folder, item)
    return dict(item, folder=str(folder))


_SENTENCE_END = re.compile(r"(?<!\bFig)(?<!\bSupp)(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bcf)\.\s+(?=[A-Z])")


def _title(caption):
    """What the image shows, for the note: the first sentence of the caption's first paragraph that is not a
    heading (a heading such as 'Fig. 1e: caption (DRAFT)' says nothing about the image), without a short bold panel
    label ('**e.**') or markdown emphasis; the heading only when the caption has nothing else."""
    try:
        text = Path(caption).read_text(encoding="utf-8")
    except OSError:
        return None
    paras, heads = [], []
    for block in re.split(r"\n\s*\n", text):
        lines = []
        for ln in block.strip().splitlines():
            if lines and re.match(r"\s*([-*+]|\d+\.)\s", ln):
                break             # a list below the paragraph's opening text
            lines.append(ln.strip())
        if not lines:
            continue
        (heads if lines[0].startswith("#") else paras).append(" ".join(lines).lstrip("#").strip())
    for t in paras + heads:
        t = re.sub(r"^\*\*[^*]{1,14}\*\*\s*", "", t)          # '**e.** One field ...' -> 'One field ...'
        t = re.sub(r"\s+", " ", t.replace("*", "")).strip()
        if not t:
            continue
        t = _SENTENCE_END.split(t, maxsplit=1)[0].rstrip(".") + "."
        if len(t) > 200:
            t = t[:200].rsplit(" ", 1)[0].rstrip(",;:") + " …"
        return t
    return None


def quick_check(folder, item):
    """Every step traced (by construction), every input present with its checksum, every output present."""
    folder = Path(folder)
    probs = []
    for e in item.get("inputs") or []:
        p = folder / e["path"]
        if not p.is_file():
            probs.append(f"missing input {e['path']}")
        elif e.get("sha256") and tools.sha256_file(p) != e["sha256"]:
            probs.append(f"input {e['path']} changed")
        if e.get("index") and not (folder / e["index"]).is_file():
            probs.append(f"missing index {e['index']}")
    for o in item.get("outputs") or []:
        if not (folder / o["path"]).is_file():
            probs.append(f"missing image {o['path']}")
    for st in item.get("steps") or []:
        sc = st.get("script") or {}
        if sc.get("path") and not (folder / sc["path"]).is_file():
            probs.append(f"missing script {sc['path']}")
    return {"date": now(), "ok": not probs, "problems": probs}


# ================================================================ item.json, note, rebuild.sh

def read_item(folder):
    p = Path(folder) / ITEM_JSON
    d = _load_json(p)
    if not isinstance(d, dict):
        raise UserFixableError(f"{p}: missing or not valid JSON")
    fv = d.get("format_version", FORMAT_VERSION)
    if not isinstance(fv, int) or isinstance(fv, bool):
        raise UserFixableError(f"{p}: format_version must be a whole number (e.g. {FORMAT_VERSION}), not {fv!r}")
    if fv > FORMAT_VERSION:
        raise UserFixableError(f"{p}: format version {fv} is newer than this cartoagent reads "
                               f"({FORMAT_VERSION}); update cartoagent")
    bad = [k for k, t in (("name", str), ("image", dict), ("steps", list), ("checks", list), ("outputs", list),
                          ("inputs", list)) if k in d and not isinstance(d[k], t)] + \
          (["name"] if not d.get("name") else [])
    if bad:
        raise UserFixableError(f"{p}: " + ", ".join(sorted(set(bad))) + " missing or of the wrong kind")
    return d


def write_item(folder, item):
    """Write item.json and regenerate the note and rebuild.sh from it."""
    folder = Path(folder)
    item = {k: v for k, v in item.items() if k != "folder"}
    (folder / ITEM_JSON).write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / f"{item['name']}.reproduce.md").write_text(render_note(item), encoding="utf-8")
    sh = folder / REBUILD_SH
    sh.write_text(render_script(item), encoding="utf-8")
    sh.chmod(0o755)
    (folder / ".gitignore").write_text(f"{REBUILT_DIR}/\n")
    return folder


def _differs_from_source(st):
    return st.get("replay") and st.get("from_source") and st["replay"] != st["from_source"]


def _uses_python(item):
    """Whether a step of the rebuild runs a script with `python`."""
    return any(str(s.get(k) or "").startswith("python ") for s in item.get("steps") or []
               for k in ("replay", "from_source"))


def render_script(item):
    steps = [s for s in item.get("steps") or [] if s.get("role", "build") == "build"]
    folders = sorted({str(Path(o).parent) for s in steps for o in s.get("outputs") or []} | {REBUILT_DIR})
    title = " ".join(str(item.get("title") or "").split()).rstrip(".")
    lines = ["#!/usr/bin/env bash",
             f"# Rebuild the display item {item['name']}" + (f" ({title})" if title else "") + ".",
             "# Generated from item.json by cartoagent (figures add / refresh / verify): edit item.json, not this file.",
             "# Usage: bash rebuild.sh                 rebuild from the saved data in inputs/",
             "#        bash rebuild.sh --from-source   rebuild from the original data (also checks it has not changed)",
             f"# The result is {item['image'].get('rebuilt')}; compare it with {item['image']['file']}.",
             "# Needs cartoagent installed, with its .venv/bin first on PATH (`cartoagent` and the `python` the "
             "scripts need).",
             "set -euo pipefail",
             'cd "$(dirname "$0")"',
             "FROM_SOURCE=0",
             'case "${1:-}" in',
             "  --from-source) FROM_SOURCE=1 ;;",
             '  "") ;;',
             '  *) echo "usage: bash rebuild.sh [--from-source]" >&2; exit 2 ;;',
             "esac"]
    if _uses_python(item):
        lines += ["if ! python -c 'import cartoagent' 2>/dev/null; then",
                  '  echo "rebuild.sh: the python on PATH has no cartoagent; put cartoagent\'s .venv/bin first on PATH '
                  '(export PATH=/path/to/cartoagent/.venv/bin:\\$PATH)" >&2',
                  "  exit 2",
                  "fi"]
    lines += ["mkdir -p " + " ".join(shlex.quote(f) for f in folders), ""]
    for s in steps:
        what = str(s.get("what") or "").splitlines() or [""]
        lines.append(f"# Step {s['id']}: {what[0]}")
        lines += [f"# {ln}" for ln in what[1:]]
        if s.get("comment"):
            lines += [f"# {ln}" for ln in str(s["comment"]).splitlines()]
        if _differs_from_source(s):
            lines += ['if [ "$FROM_SOURCE" = 1 ]; then', f"  {s['from_source']}", "else", f"  {s['replay']}", "fi"]
        else:
            lines.append(s.get("replay") or s.get("from_source"))
        lines.append("")
    lines.append(f'echo "rebuilt {item["image"].get("rebuilt")}"')
    return "\n".join(lines) + "\n"


def _cmd(what, item=None, name=None, runbook=None):
    """'cartoagent figures verify NAME --runbook RUNBOOK' (works from any folder; inside the Runbook --runbook may be
    left out)."""
    name = name or (item or {}).get("name")
    runbook = runbook or ((item or {}).get("source") or {}).get("runbook")
    return f"cartoagent figures {what} {name}" + (f" --runbook {runbook}" if runbook else "")


def _status_line(item):
    st = item.get("status", "unchecked")
    last = (item.get("checks") or [None])[-1]
    if st == "unchecked" or not last:
        return ("Not checked yet: nobody has rebuilt it since it was made. Run "
                f"`{_cmd('verify', item)}` to rebuild it with the current code and compare.")
    when = str(last.get("date", ""))[:10]
    code = (last.get("code") or {}).get("short") or "unknown commit"
    mode = "the original data" if last.get("from_source") else "the saved data"
    if st == "verified":
        return (f"Checked on {when}: rebuilt from {mode} with cartoagent {code}, it is identical to the original "
                f"`{item['image']['file']}` kept in this folder (0 of {last.get('pixels_total')} pixels differ)"
                + ("; see Good to know for how it differs from earlier versions of the image."
                   if any(str(g).startswith("Known difference") for g in item.get("good_to_know") or []) else "."))
    if st == "differs":
        how = (f"{last.get('pixels_differ')} of {last.get('pixels_total')} pixels differ "
               f"({100 * (last.get('fraction_differ') or 0):.3g}%)" if last.get("pixels_differ") is not None
               else last.get("message") or "the images differ")
        side = f" Side by side: {last['side_by_side']}." if last.get("side_by_side") else ""
        changed = (" Changed since the item was added: " + "; ".join(last["inputs_changed"]) + "."
                   if last.get("inputs_changed") else "")
        return f"Checked on {when}: rebuilt from {mode} with cartoagent {code}, it DIFFERS: {how}.{side}{changed}"
    return f"Checked on {when}: the rebuild from {mode} FAILED ({last.get('message')})."


def _commit_steps(item, c):
    """': made steps s1, s3' for one code version of the item's steps (', kept results only' when only steps
    that are never rerun used it)."""
    ids, kept = [], []
    for s in item.get("steps") or []:
        sc = s.get("code") or {}
        if all((sc.get(k) or None) == (c.get(k) or None) for k in ("commit", "uncommitted_edits", "changed_files")):
            ids.append(s["id"])
            if s.get("role") == "saved":
                kept.append(s["id"])
    if not ids:
        return ""
    txt = f": made step{'s' if len(ids) > 1 else ''} {', '.join(ids)}"
    if kept and len(kept) == len(ids):
        txt += " (results kept as made, never rerun)"
    return txt


def render_note(item):
    name = item["name"]
    L = [f"# How to rebuild {name}", ""]
    fig = f" It belongs to figure `{item['figure']}`." if item.get("figure") else ""
    cap = (item.get("notes_files") or {}).get("caption")
    src = (item.get("source") or {}).get("image")
    if item.get("title"):
        what = f"{item['title'].rstrip('.')}. The image as made is `{item['image']['file']}`"
    else:
        what = f"The image `{item['image']['file']}`" + (f" (made as `{src}` in the Runbook)" if src else "")
    L += [f"**What it shows.** {what}" + (f"; its legend is `{cap}`" if cap else "") + f".{fig}", ""]
    L += [f"**Checked.** {_status_line(item)}", ""]
    L += ["## Where the data came from", ""]
    for d in item.get("data_sources") or []:
        if d["where"] == "online Catalog":
            pin = ("its dated id pins the data" if d.get("dated_id") else "its id has no date, so the data may change")
            L.append(f"- {d.get('name') or d.get('id')}: the online Catalog `{d['address']}`"
                     + (f", Sample `{d['sample']}`" if d.get("sample") else "")
                     + f" ({pin}; online Catalogs carry no checksum).")
        else:
            L.append(f"- {d.get('name') or d.get('id')}: the {d['where']} `{d['address']}`"
                     + (f", Sample `{d['sample']}`" if d.get("sample") else "")
                     + (" (checksums of its files are in item.json)" if d.get("checksums") else "") + "."
                     + (f" Public copy: `{d['public_copy']}`." if d.get("public_copy") else ""))
    data = item.get("data") or {}
    if data.get("saved"):
        L.append(f"- The part of the data the item uses is saved in `inputs/data/` ({data.get('total_mb')} MB), "
                 "so the rebuild does not need the full data.")
    groups = {}
    for bx in item.get("boxes") or []:
        if bx.get("bounds_um"):
            key = (tuple(bx["bounds_um"]), bx.get("um_per_px"), bx.get("roi"), bx.get("layer") == "overview box")
            groups.setdefault(key, []).append(bx)
    for (b, upp, roi, ov), bxs in groups.items():
        if ov:      # the field boxed on a locator: its scale is the locator's, not the field's
            L.append(f"- The field boxed on the overview `{bxs[0].get('image')}`: {_fmt_box(list(b))}.")
            continue
        what = (f"The box of {'the map' if len(bxs) == 1 else f'the {len(bxs)} maps'} "
                + ", ".join(f"`{x.get('image')}`" for x in bxs))
        L.append(f"- {what}" + (f" (region {roi})" if roi else "") + f": {_fmt_box(list(b))}"
                 + (f", {upp:g} µm per pixel" if upp else "") + ".")
    for r in item.get("rois") or []:
        if r.get("file"):
            L.append(f"- Region {r.get('name')}: outline `{r['file']}`.")
    L += ["", "## To rebuild it, step by step", "",
          "Run these commands from this folder, in this order (or run `bash rebuild.sh`, which does the same). They "
          f"write into `{REBUILT_DIR}/`; the last one makes `{item['image'].get('rebuilt')}`, which should match "
          f"`{item['image']['file']}`. No AI agent is involved. You need cartoagent installed"
          + (", with its `.venv/bin` first on PATH (`export PATH=/path/to/cartoagent/.venv/bin:$PATH`): the scripts "
             "below run with `python`, which must be the one that has cartoagent." if _uses_python(item) else
             " (`cartoagent` on PATH)."), ""]
    n = 0
    for s in item.get("steps") or []:
        if s.get("role", "build") != "build":
            continue
        n += 1
        L.append(f"{n}. {s['what']}" + (" From the saved data piece." if s.get("data_piece") else "")
                 + (f" {s['comment']}" if s.get("comment") else "") + f" *(step {s['id']})*")
        L += ["", "   ```bash", f"   {s.get('replay') or s.get('from_source')}", "   ```", ""]
    choices = [s for s in item.get("steps") or [] if s.get("role") == "choice" and s.get("recompute")]
    kept = [s for s in item.get("steps") or [] if s.get("role") == "saved"]
    alt = [s for s in item.get("steps") or [] if _differs_from_source(s)]
    L += ["## To use the original data instead", ""]
    if alt:
        short = [s for s in alt if s["replay"] == f"{s['from_source']} --molecules {s.get('data_piece')}"]
        other = [s for s in alt if s not in short]
        L.append("`bash rebuild.sh --from-source` reads the original data instead of the saved pieces (this also "
                 "checks that the source has not changed).")
        if short:
            L.append("It runs the same commands without their `--molecules` option in step(s) "
                     + ", ".join(s["id"] for s in short) + ".")
        L.append("")
        for s in other:
            L += [f"- Step {s['id']}:", "", "  ```bash", f"  {s['from_source']}", "  ```", ""]
    else:
        L += ["Every step already reads the original data.", ""]
    if choices:
        L += ["The choices below were made once and are replayed from `inputs/`. To make them again (the rebuild "
              "then uses the new result only if you copy it into `inputs/`), run:", ""]
        for s in choices:
            L += [f"- {s['what']}", "", "  ```bash", f"  {s['recompute']}", "  ```", ""]
        L += [f"`{_cmd('verify', item)} --recompute` does this and says whether the choices come out the same.", ""]
    if kept:
        L += ["These were made once (by judgement or by hand) and are only replayed from `inputs/`:", ""]
        L += [f"- {s['what']} (record: `{s['record']}`)" for s in kept] + [""]
    good = list(item.get("good_to_know") or [])
    for s in item.get("steps") or []:
        if s.get("data_note"):
            good.append(f"Step {s['id']} {s['data_note']}.")
    L += ["## Good to know", ""]
    L += [f"- {g}" for g in good] or ["- Nothing special."]
    L += ["", "## Versions", ""]
    v = item.get("versions") or {}
    for c in v.get("cartoagent") or []:
        L.append(f"- cartoagent commit `{c.get('commit')}`" + (" (with uncommitted edits)" if c.get("uncommitted_edits")
                                                              else "") + _commit_steps(item, c))
    tl = v.get("tools") or {}
    if any(tl.values()):
        L.append("- tools: " + ", ".join(f"{k} {val}" for k, val in tl.items() if val))
    py = v.get("python") or {}
    if py:
        L.append("- Python " + ", ".join(str(val) if k == "python" else f"{k} {val}" for k, val in py.items() if val))
    L += ["", f"Rebuilds use the cartoagent you have installed; `{_cmd('verify', item)}` says whether the result "
          "still matches. Full record: `item.json` (format: cartoagent display item, version "
          f"{item.get('format_version', FORMAT_VERSION)}).", ""]
    return "\n".join(L)


# ================================================================ list, status, remove, rename, refresh

def list_items(root, unreadable=None):
    """The readable items of a Runbook; `unreadable` (a list) collects (folder, problem) of the others."""
    out = []
    base = Path(root) / ITEMS_DIR
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if (d / ITEM_JSON).is_file():
            try:
                it = read_item(d)
            except UserFixableError as e:
                if unreadable is not None:
                    unreadable.append((d, str(e)))
                continue
            out.append(dict(it, folder=str(d)))
    return out


def get(root, name):
    folder = item_dir(root, check_name(name))
    if not (folder / ITEM_JSON).is_file():
        names = [i["name"] for i in list_items(root)]
        raise UserFixableError(f"no display item '{name}' in {Path(root) / ITEMS_DIR}"
                               + (f"; items: {', '.join(names)}" if names else ""))
    return folder, read_item(folder)


def status_rows(root, numbers=None):
    rows = []
    for it in list_items(root):
        last = (it.get("checks") or [None])[-1] or {}
        fig = it.get("figure")
        rows.append({"name": it["name"], "figure": fig, "number": (numbers or {}).get(fig) if fig else None,
                     "status": it.get("status", "unchecked"), "checked": str(last.get("date") or "")[:10] or None,
                     "pixels_differ": last.get("pixels_differ"), "image": it.get("source", {}).get("image"),
                     "folder": _rel(it["folder"], root)})
    return rows


def warnings(root):
    """Plain warnings for every display item that is not verified or whose item.json cannot be read (never
    blocking)."""
    bad = []
    list_items(root, bad)
    out = [f"display item folder {_rel(d, root)}: its item.json cannot be read ({msg.split(': ', 1)[-1]}); fix it "
           "(it is the item's record) or remove the folder" for d, msg in bad]
    for r in status_rows(root):
        if r["status"] == "verified":
            continue
        why = {"unchecked": f"not checked yet ({_cmd('verify', name=r['name'], runbook=Path(root).resolve().name)})",
               "differs": f"its rebuild differs ({r['pixels_differ']} pixels; see {r['folder']})",
               "failed": f"its rebuild failed (see {r['folder']}/item.json)"}.get(r["status"], r["status"])
        out.append(f"display item {r['name']}: {why}")
    return out


def remove(root, name):
    folder = item_dir(root, check_name(name))
    try:
        folder, item = get(root, name)
    except UserFixableError:
        if not (folder / ITEM_JSON).is_file():
            raise
        item = {}                         # an unreadable item.json: the folder can still be removed
    shutil.rmtree(folder)
    return {"name": name, "removed": str(folder), "image_kept": (item.get("source") or {}).get("image")}


def _swap_prefix(v, old, new):
    if isinstance(v, str):
        return re.sub(rf"(?<![A-Za-z0-9._-]){re.escape(old)}(?=\.(png|pdf|svg|caption\.md|message\.md|"
                      rf"reproduce\.md|differences\.png)\b)", new, v)
    if isinstance(v, list):
        return [_swap_prefix(x, old, new) for x in v]
    if isinstance(v, dict):
        return {k: _swap_prefix(x, old, new) for k, x in v.items()}
    return v


def rename(root, old, new):
    check_name(new)
    folder, item = get(root, old)
    dest = item_dir(root, new)
    if dest.exists():
        raise UserFixableError(f"display item '{new}' exists")
    folder.rename(dest)
    for f in list(dest.iterdir()):
        if f.is_file() and f.name.startswith(old + "."):
            f.rename(dest / (new + f.name[len(old):]))
    item = {k: v for k, v in item.items() if k != "folder"}
    # only the files named after the item are renamed; what the steps write (image.rebuilt, rebuilt/...) keeps its
    # name, since rebuild.sh still writes it
    if isinstance(item.get("image"), dict) and item["image"].get("file"):
        item["image"]["file"] = _swap_prefix(item["image"]["file"], old, new)
    if "notes_files" in item:
        item["notes_files"] = _swap_prefix(item["notes_files"], old, new)
    for c in item.get("checks") or []:
        if isinstance(c, dict) and c.get("side_by_side"):
            c["side_by_side"] = _swap_prefix(c["side_by_side"], old, new)
    for o in item.get("outputs") or []:
        o["path"] = _swap_prefix(o["path"], old, new)
    item["name"] = new
    item.setdefault("renamed", []).append({"from": old, "date": now()})
    write_item(dest, item)
    return dict(item, folder=str(dest))


def refresh(root, name):
    """Regenerate the note and rebuild.sh from item.json (after hand edits of item.json)."""
    folder, item = get(root, name)
    for s in item.get("steps") or []:
        for k in ("id", "what", "role"):
            if k not in s:
                raise UserFixableError(f"{folder / ITEM_JSON}: step {s.get('id', '?')} has no '{k}'")
        if s.get("role", "build") == "build" and not (s.get("replay") or s.get("from_source")):
            raise UserFixableError(f"{folder / ITEM_JSON}: step {s['id']} has no replay command")
    write_item(folder, item)
    return dict(item, folder=str(folder))


# ================================================================ verify

def compare_images(a, b):
    """{identical, same_size, pixels_differ, pixels_total, size_original, size_rebuilt, mask}."""
    import numpy as np
    from PIL import Image
    A = np.asarray(Image.open(a).convert("RGBA"))
    B = np.asarray(Image.open(b).convert("RGBA"))
    res = {"size_original": [A.shape[1], A.shape[0]], "size_rebuilt": [B.shape[1], B.shape[0]],
           "pixels_total": int(A.shape[0] * A.shape[1])}
    if A.shape != B.shape:
        return dict(res, identical=False, same_size=False, pixels_differ=None, mask=None)
    mask = (A != B).any(axis=2)
    n = int(mask.sum())
    return dict(res, identical=n == 0, same_size=True, pixels_differ=n, mask=mask)


def side_by_side(a, b, mask, out):
    """original | rebuilt | difference (differing pixels magenta over a dimmed grey original) as one PNG."""
    import numpy as np
    from PIL import Image, ImageDraw
    A = Image.open(a).convert("RGB")
    B = Image.open(b).convert("RGB")
    if mask is not None:
        g = np.asarray(A.convert("L")).astype(np.float32) * 0.35
        d = np.stack([g, g, g], axis=2).astype(np.uint8)
        d[mask] = (255, 0, 255)
        D = Image.fromarray(d)
    else:
        D = Image.new("RGB", B.size, (60, 60, 60))
    from cartoagent import figures as F
    tall = max(A.height, B.height, D.height)
    head = max(22, tall // 18)
    gap = max(12, head // 2)
    W = A.width + B.width + D.width + 2 * gap
    canvas = Image.new("RGB", (W, tall + head), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    fnt = F.pil_font(int(head * 0.6))
    x = 0
    n = int(mask.sum()) if mask is not None else None
    labels = ("original", "rebuilt", f"difference: {n} pixels (magenta)" if mask is not None else "sizes differ")
    for im, lab in zip((A, B, D), labels):
        canvas.paste(im, (x, head))
        draw.text((x + 2, int(head * 0.15)), lab, fill=(0, 0, 0), font=fnt)
        x += im.width + gap
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def _env():
    env = dict(os.environ)
    bindir = str(Path(sys.executable).parent)
    env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_CMDLOG"):
        env.pop(v, None)
    return env


def _same_output(saved, recomputed):
    if not Path(recomputed).is_file():
        return False, "not made"
    if str(saved).lower().endswith(".geojson"):
        from cartoagent import roi as roimod
        try:
            a = sorted((r.name, roimod.roi_hash(r)) for r in roimod.load_rois(saved))
            b = sorted((r.name, roimod.roi_hash(r)) for r in roimod.load_rois(recomputed))
        except Exception as e:     # noqa: BLE001
            return False, f"unreadable: {e}"
        return a == b, "same outlines" if a == b else "different outlines"
    same = tools.sha256_file(saved) == tools.sha256_file(recomputed)
    return same, "same file" if same else "different file"


_UP_RE = re.compile(r"(?<![\w./-])((?:\.\./)+[^\s'\":=]*)")


def _outside_refs(item):
    """The ../ paths the item's commands name (e.g. `-d ../../../data/run`, a local Dataset beside the Runbook)."""
    out = []
    for s in item.get("steps") or []:
        for k in ("replay", "from_source", "recompute"):
            out += _UP_RE.findall(str(s.get(k) or ""))
    return list(dict.fromkeys(out))


def _link_outside(refs, folder, work, top):
    """Make the ../ paths of the item's commands resolve from the scratch copy `work` (inside `top`) as they do
    from the item folder: a link to the real file or folder at the place they point to."""
    for r in sorted(refs, key=len):          # folders before the files inside them
        real = (Path(folder) / r).resolve()
        fake = Path(os.path.normpath(str(Path(work) / r)))
        if not real.exists() or fake.exists() or fake.is_symlink():
            continue
        try:
            fake.relative_to(top)
        except ValueError:
            continue
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.symlink_to(real, target_is_directory=real.is_dir())


def verify(root, name, from_source=False, recompute=False, keep=None, timeout=None):
    """Rebuild one item in a scratch folder with the current code and compare it with the image as made; record
    the result in item.json (status, checks) and regenerate the note. Returns the check dict."""
    folder, item = get(root, name)
    rebuilt_rel = (item.get("image") or {}).get("rebuilt")
    if not rebuilt_rel:
        raise UserFixableError(f"{folder / ITEM_JSON}: image.rebuilt is not set")
    check = {"date": now(), "from_source": bool(from_source), "recompute": bool(recompute),
             "code": tools.code_version(), "tools": tools.tool_versions(), "python": tools.python_versions()}
    qc = quick_check(folder, item)["problems"]
    if qc:      # e.g. an input edited after `figures add`: the likely reason for a difference
        check["inputs_changed"] = qc
    td = Path(keep) if keep else Path(tempfile.mkdtemp(prefix="cartoagent-verify-"))
    ups = _outside_refs(item)
    # the scratch copy sits as deep as the item folder sits below the folders its ../ paths climb to, so that those
    # paths (a local Run directory or Catalog beside the Runbook) resolve inside the scratch folder, where they are
    # linked to the real ones
    depth = max((r.count("../") for r in ups), default=0)
    work = td.joinpath(*Path(folder).resolve().parts[-(depth + 1):])
    try:
        if work.exists():
            shutil.rmtree(work)
        work.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder, work, ignore=shutil.ignore_patterns(REBUILT_DIR, "*.differences.png"))
        _link_outside(ups, folder, work, td)
        if recompute:
            rc = []
            for s in item.get("steps") or []:
                if s.get("role") != "choice" or not s.get("recompute"):
                    continue
                r = subprocess.run(["bash", "-c", "set -euo pipefail\nmkdir -p " + shlex.quote(
                    str(Path((s.get("saved_outputs") or [{}])[0].get("recomputed", f"{REBUILT_DIR}/recompute/x"))
                        .parent)) + "\n" + s["recompute"]], cwd=work, env=_env(), capture_output=True, text=True,
                    timeout=timeout)
                entry = {"step": s["id"], "ok": r.returncode == 0, "outputs": []}
                if r.returncode != 0:
                    entry["message"] = (r.stderr or r.stdout).strip().splitlines()[-3:]
                for so in s.get("saved_outputs") or []:
                    same, how = _same_output(work / so["saved"], work / so["recomputed"])
                    entry["outputs"].append({"saved": so["saved"], "same": same, "how": how})
                rc.append(entry)
            check["recompute_results"] = rc
            # None = unknown: a choice step could not be rerun (e.g. a network error), which is not a difference
            check["choices_same"] = (None if not all(e["ok"] for e in rc)
                                     else all(o["same"] for e in rc for o in e["outputs"]))
        cmd = ["bash", REBUILD_SH] + (["--from-source"] if from_source else [])
        r = subprocess.run(cmd, cwd=work, env=_env(), capture_output=True, text=True, timeout=timeout)
        check["log_tail"] = (r.stderr or "").strip().splitlines()[-8:]
        new = work / rebuilt_rel
        orig = folder / item["image"]["file"]
        diff_png = folder / f"{name}.differences.png"
        if r.returncode != 0 or not new.is_file():
            check.update(result="failed", message=f"rebuild.sh exited {r.returncode}" if r.returncode else
                         f"rebuild.sh did not make {rebuilt_rel}")
        else:
            cmp = compare_images(orig, new)
            mask = cmp.pop("mask")
            check.update(cmp)
            if cmp["identical"]:
                check["result"] = "verified"
                if diff_png.exists():
                    diff_png.unlink()
            else:
                check["result"] = "differs"
                if cmp["pixels_differ"] is not None:
                    check["fraction_differ"] = cmp["pixels_differ"] / max(1, cmp["pixels_total"])
                else:
                    check["message"] = (f"size {cmp['size_rebuilt'][0]}x{cmp['size_rebuilt'][1]} instead of "
                                        f"{cmp['size_original'][0]}x{cmp['size_original'][1]}")
                side_by_side(orig, new, mask, diff_png)
                check["side_by_side"] = diff_png.name
    finally:
        if not keep:
            shutil.rmtree(td, ignore_errors=True)
    item["status"] = check["result"]
    item.setdefault("checks", []).append(check)
    write_item(folder, item)
    return dict(check, name=name, folder=str(folder))


# ================================================================ reports (Summary pages)

_PIX_CACHE = {}


def item_for_image(root, image, items=None):
    """The display item an image shown in a Summary is (its file inside items/<name>/, the item's original image,
    or an image with the same pixels as an item's image, e.g. its WebP copy), else None."""
    root = Path(root)
    p = Path(image).resolve()
    items = list_items(root) if items is None else items
    for it in items:
        f = Path(it["folder"]).resolve()
        if f in p.parents:
            return it
        if (root / (it.get("source") or {}).get("image", "\0")).resolve() == p:
            return it
    dig = _pixels(p)
    if dig is None:
        return None
    for it in items:
        if any(o.get("pixel_sha256") == dig for o in it.get("outputs") or []):
            return it
    return None


def _pixels(p):
    p = Path(p)
    key = (str(p), p.stat().st_mtime_ns if p.exists() else 0)
    if key not in _PIX_CACHE:
        _PIX_CACHE[key] = pixel_digest(p)[0] if p.exists() else None
    return _PIX_CACHE[key]


def image_matches(item, image):
    """Whether `image` has the pixels of the item's image as made (False when it was drawn again since)."""
    want = [o.get("pixel_sha256") for o in item.get("outputs") or [] if o.get("pixel_sha256")]
    if not want or (item.get("folder") and Path(item["folder"]).resolve() in Path(image).resolve().parents):
        return True
    return _pixels(Path(image).resolve()) in want


def mark_text(item):
    """'display item NAME: verified 2026-11-10' for a Summary page."""
    st = item.get("status", "unchecked")
    last = (item.get("checks") or [None])[-1] or {}
    when = str(last.get("date") or "")[:10]
    return f"display item {item['name']}: {st}" + (f" {when}" if when and st != "unchecked" else "")
