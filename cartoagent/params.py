"""Parameter files: tuned gate values with their provenance, kept in a Runbook (never in this package).

A gate value tuned on one dataset (a floor, a band, K, a gene list, a coordinate unit) is not a default for another.
A command takes it from a flag, or from a Parameter file passed with ``--params``; when neither gives it, the command
exits 4 and names the value. Generic values (a convention, a physical constant) may still be code defaults, stated
with their provenance.

Two formats are read:

1. One YAML or JSON file::

       sections:                     # module
         detect_min_count: 20        # bare value: class DECLARED, source = this file
         detect_merge_gap_um:
           value: 150
           class: TUNED              # one of CLASSES
           source: "tuned on sample A, results/sections/README.md"
           note: "optional free text"

   A long-form entry is a mapping with ``value``, ``class`` and ``source`` (``note`` optional; ``provenance``, a
   carto-ops style "CLASS: free text" string, may replace ``class``; when both are given, the provenance must start
   with the same class word). A bare value must be a scalar or a list: an
   object value is written in the long form, so a typo such as ``vlaue`` is refused, not read as a value. Keys that
   start with ``_`` inside a module are comments; a top-level ``_`` key whose value is not a mapping is a comment.

2. A carto-ops profile directory, read unchanged: one ``<module>.json`` fragment per module (other files ignored),
   each mapping a key to ``{"value", "provenance", "source"[, "note"]}``, where ``provenance`` starts with a class
   word. Bare values and a ``class`` field are refused there, as carto-ops refused them.

Provenance and note stay separate fields everywhere (entries, ``rows()``, ``report()``): a carto-ops entry often
has both, and neither is dropped.

Classes: TUNED (tuned on named data), NULL (a data-internal null), DECLARED (a dataset or run input), INHERITED (a
default copied from elsewhere, not calibrated here), DRAFT (set by an author, never tuned), RULING (a user decision),
CONVENTION, PHYSICAL (a physical or engineering constraint). Any other class is refused. NaN and Infinity are refused
everywhere (a NaN bar compares False and opens its gate); null is a value.

Use in a command::

    from cartoagent import params

    params.add_params_arg(p)                       # --params FILE|DIR, repeatable; later files win per key
    p.add_argument("--min-count", type=int, default=None,
                   help="... (tuned on one dataset: no default; or sections.detect_min_count in --params)")
    ...
    P = params.from_args(args)
    n = P.get("sections", "detect_min_count", flag="--min-count")      # flag > file > exit 4
    gap = P.get("sections", "gap_um", flag="--gap-um", default=50,
                provenance="CONVENTION: half a hexagon ring at 100 um")  # generic default, stated
    genes = P.get("qc", "tech_genes", default=params.UNMEASURED)      # optional detector
    if params.is_unmeasured(genes):
        ...                                        # report UNMEASURED, never "found none"
    return {..., "gates": P.report()}

Argparse defaults of such flags must be None, so "not given" is visible. ``flag`` is the option string; its value is
read from the parsed args (``dest`` overrides the attribute name), or ``flag=("--name", value)`` gives both directly.
A code default whose provenance class is TUNED is refused: a value tuned on one dataset never ships in the package.
"""

import copy
import json
import math
import os
import re
from pathlib import Path

import yaml

from cartoagent.errors import UserFixableError

CLASSES = ("TUNED", "NULL", "DECLARED", "INHERITED", "DRAFT", "RULING", "CONVENTION", "PHYSICAL")

ENTRY_FIELDS = ("value", "class", "provenance", "source", "note")

#: The fields of a carto-ops profile fragment entry: no 'class', as carto-ops refused it.
FRAGMENT_FIELDS = ("value", "provenance", "source", "note")

ORIGINS = ("flag", "params-file", "default", "unmeasured")

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _Required:
    def __repr__(self):
        return "REQUIRED"


#: The default of Params.get: the value must come from a flag or a Parameter file, else exit 4.
REQUIRED = _Required()


class ParamsError(UserFixableError):
    """A Parameter file is missing or malformed (exit 4)."""


class ParamsRequired(UserFixableError):
    """A run needs a value no flag and no Parameter file gives (exit 4). Never caught to fall back to a default."""

    def __init__(self, module, key, flag=None, files=()):
        self.module, self.key, self.flag, self.files = module, key, flag, tuple(files)
        how = f"pass {flag} VALUE, or set {module}.{key}" if flag else f"set {module}.{key}"
        where = (f"in a Parameter file (--params; read: {', '.join(self.files)})" if self.files
                 else "in a Parameter file passed with --params FILE (none was given)")
        super().__init__(f"missing value {module}.{key}: {how} {where}. It has no default because a value tuned "
                         f"on one dataset is not a default for another (see `cartoagent params show`).")

    def __reduce__(self):                      # survives pickling out of a multiprocessing worker
        return (ParamsRequired, (self.module, self.key, self.flag, self.files))


class _Unmeasured:
    """Sentinel for a detector whose inputs the run does not declare. Not falsy, not equal to None/0/False/[]:
    truth-testing it raises, so it cannot be read as 'found none'. Identity survives copy, deepcopy and pickle."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self):
        return "UNMEASURED"

    __str__ = __repr__

    def __bool__(self):
        raise TypeError("UNMEASURED has no truth value: test it with params.is_unmeasured() and report UNMEASURED, "
                        "never 'found none'")

    def __eq__(self, other):
        return other is self

    def __hash__(self):
        return hash("cartoagent.params.UNMEASURED")

    def __reduce__(self):
        return "UNMEASURED"

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


UNMEASURED = _Unmeasured()


def is_unmeasured(x):
    """True only for the UNMEASURED sentinel."""
    return x is UNMEASURED


def class_of(text):
    """The leading class word of a provenance string (upper-case), or None when it is not one of CLASSES."""
    m = re.match(r"\s*([A-Za-z]+)", text if isinstance(text, str) else "")
    word = m.group(1).upper() if m else None
    return word if word in CLASSES else None


def provenance_text(text):
    """The free text of a provenance string after its leading class word and separator ("" when it is only the
    class word): "TUNED: on sample A" -> "on sample A"."""
    if class_of(text) is None:
        return (text or "").strip() if isinstance(text, str) else ""
    return re.sub(r"^\s*[A-Za-z]+\s*[:\-–—]?\s*", "", text, count=1).strip()


# ---------------------------------------------------------------- reading

class _NoDupLoader(yaml.SafeLoader):
    """yaml.SafeLoader that refuses a duplicate mapping key (PyYAML keeps the last one silently)."""


def _construct_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    out = {}
    for knode, vnode in node.value:
        key = loader.construct_object(knode, deep=deep)
        if key in out:
            raise ParamsError(f"duplicate key '{key}' (line {knode.start_mark.line + 1})")
        out[key] = loader.construct_object(vnode, deep=deep)
    return out


_NoDupLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _no_dup_pairs(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ParamsError(f"duplicate key '{k}'")
        obj[k] = v
    return obj


def _finite(v):
    if isinstance(v, dict):
        return all(_finite(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return all(_finite(x) for x in v)
    return not (isinstance(v, float) and not math.isfinite(v))


def _entry(where, module, key, raw, bare_ok):
    """Validate one raw entry; -> {value, class, source[, provenance][, note]}."""
    label = f"{where}: {module}.{key}"
    if not isinstance(raw, dict):
        if not bare_ok:
            raise ParamsError(f"{label} must be an object with value, provenance and source; "
                              f"got {type(raw).__name__}")
        if not _finite(raw):
            raise ParamsError(f"{label} value {raw!r} is not finite (null is a value; NaN / Infinity never)")
        return {"value": raw, "class": "DECLARED", "source": where}
    if "value" not in raw:
        raise ParamsError(f"{label} is a mapping without 'value': write an entry {{value, class, source}} "
                          f"(an object value goes under 'value')")
    allowed = ENTRY_FIELDS if bare_ok else FRAGMENT_FIELDS
    unknown = sorted(str(f) for f in set(raw) - set(allowed))
    if unknown:
        raise ParamsError(f"{label} has unknown field(s) {', '.join(unknown)} (allowed: {', '.join(allowed)})")
    if not _finite(raw["value"]):
        raise ParamsError(f"{label} value {raw['value']!r} is not finite (null is a value; NaN / Infinity never)")
    for f in ("source", "class", "provenance", "note"):
        if f in raw and (not isinstance(raw[f], str) or (f != "note" and not raw[f].strip())):
            raise ParamsError(f"{label} needs a non-empty {f} string")
    if "source" not in raw:
        raise ParamsError(f"{label} is missing source (the file:line, document or person the value came from)")
    if "class" in raw:
        cls = raw["class"].strip().upper()
        if cls not in CLASSES:
            raise ParamsError(f"{label} class {raw['class']!r} is not one of {', '.join(CLASSES)}")
        if "provenance" in raw and class_of(raw["provenance"]) != cls:
            raise ParamsError(f"{label} provenance {raw['provenance']!r} must start with its class word {cls} "
                              f"(or drop one of class and provenance)")
    elif "provenance" in raw:
        cls = class_of(raw["provenance"])
        if cls is None:
            raise ParamsError(f"{label} provenance {raw['provenance']!r} must start with one of {', '.join(CLASSES)}")
    else:
        raise ParamsError(f"{label} is missing class (or a provenance starting with a class word)")
    out = {"value": raw["value"], "class": cls, "source": raw["source"].strip()}
    for f in ("provenance", "note"):
        if f in raw:
            out[f] = raw[f]
    return out


def _check_module_name(where, module):
    if not isinstance(module, str) or not _IDENT.match(module):
        raise ParamsError(f"{where}: module name {module!r} is not an identifier")


def _read_text(path):
    try:
        return Path(path).read_text()
    except OSError as e:
        raise ParamsError(f"cannot read Parameter file {path}: {e.strerror or e}") from None


def _parse(path):
    text = _read_text(path)
    try:
        if Path(path).suffix.lower() == ".json":
            return json.loads(text, object_pairs_hook=_no_dup_pairs)
        return yaml.load(text, Loader=_NoDupLoader)    # noqa: S506 - a SafeLoader subclass
    except ParamsError as e:
        raise ParamsError(f"{path}: {e}") from None
    except (json.JSONDecodeError, yaml.YAMLError) as e:
        raise ParamsError(f"{path}: not valid {'JSON' if Path(path).suffix.lower() == '.json' else 'YAML'} "
                          f"({str(e).splitlines()[0]})") from None


def read_file(path):
    """One YAML / JSON Parameter file -> {module: {key: entry}}."""
    where = str(path)
    doc = _parse(path)
    if doc is None:
        return {}
    if not isinstance(doc, dict):
        raise ParamsError(f"{where}: a Parameter file must be a mapping of module -> {{key: value}}")
    data = {}
    for module, keys in doc.items():
        if isinstance(module, str) and module.startswith("_") and not isinstance(keys, dict):
            continue                                    # top-level comment
        _check_module_name(where, module)
        if not isinstance(keys, dict):
            raise ParamsError(f"{where}: module '{module}' must be a mapping of key -> value")
        data[module] = {}
        for key, raw in keys.items():
            if not isinstance(key, str):
                raise ParamsError(f"{where}: {module}: key {key!r} must be a string")
            if key.startswith("_"):
                continue                                # comment key
            data[module][key] = _entry(where, module, key, raw, bare_ok=True)
    return data


def read_fragment(path, module):
    """One carto-ops profile fragment (<module>.json) -> {key: entry}."""
    where = str(path)
    frag = _parse(path)
    if not isinstance(frag, dict):
        raise ParamsError(f"{where}: a fragment must be a JSON object of key -> entry")
    out = {}
    for key, raw in frag.items():
        if key.startswith("_"):
            continue                                    # comment key
        out[key] = _entry(where, module, key, raw, bare_ok=False)
    return out


def read_dir(path):
    """A carto-ops profile directory: every <module>.json in it (README.md and other files ignored)."""
    path = Path(path)
    data = {}
    for fn in sorted(os.listdir(path)):
        full = path / fn
        if not fn.endswith(".json") or not full.is_file():
            continue
        module = fn[:-len(".json")]
        if not _IDENT.match(module):
            raise ParamsError(f"{full}: fragment name '{module}' is not a module identifier")
        data[module] = read_fragment(full, module)
    return data


def read(path, base_dir=None):
    """A Parameter file or a carto-ops profile directory -> {module: {key: entry}}. A relative path resolves
    against ``base_dir`` when given (a config file's directory), else the current directory."""
    p = Path(os.path.expanduser(str(path)))
    if not p.is_absolute() and base_dir is not None:
        p = Path(base_dir) / p
    if p.is_dir():
        return read_dir(p)
    if not p.exists():
        raise ParamsError(f"Parameter file not found: {path}")
    return read_file(p)


# ---------------------------------------------------------------- the merged parameters

class Params:
    """Merged Parameter files plus the parsed args whose flags take precedence. Records every value it resolves."""

    def __init__(self, files=(), data=None, args=None):
        self.files = [str(f) for f in files]
        self._data = data or {}
        self._args = args
        self._used = {}

    @classmethod
    def none(cls):
        """No Parameter file: every REQUIRED value exits 4 unless its flag is given."""
        return cls()

    def __repr__(self):
        return f"Params(files={self.files!r}, modules={self.modules()})"

    def modules(self):
        return sorted(self._data)

    def keys(self, module):
        return sorted(self._data.get(module, {}))

    def has(self, module, key):
        return key in self._data.get(module, {})

    def entry(self, module, key):
        """A copy of the full entry {value, class, source, file[, provenance][, note]}; None when absent."""
        e = self._data.get(module, {}).get(key)
        return copy.deepcopy(e) if e is not None else None

    def to_dict(self):
        """A deep copy of the merged {module: {key: entry}}."""
        return copy.deepcopy(self._data)

    def values(self, modules=None):
        """{module: {key: value}} for the given modules (all when None): a stage key for staleness checks."""
        mods = self.modules() if modules is None else [m for m in modules if m in self._data]
        return {m: {k: copy.deepcopy(e["value"]) for k, e in sorted(self._data[m].items())} for m in mods}

    def rows(self, module=None):
        """One row per value: module key value class source file provenance note (for `params show`).
        provenance and note are kept apart ("" when absent): a carto-ops entry often has both."""
        out = []
        for m in self.modules():
            if module is not None and m != module:
                continue
            for k in self.keys(m):
                e = self._data[m][k]
                out.append({"module": m, "key": k, "value": copy.deepcopy(e["value"]), "class": e["class"],
                            "source": e["source"], "file": e.get("file"),
                            "provenance": e.get("provenance") or "", "note": e.get("note") or ""})
        return out

    def _flag(self, flag, dest):
        """(option string, value) of a flag: a string reads the parsed args; a (name, value) pair is used as is."""
        if flag is None:
            return None, None
        if isinstance(flag, (tuple, list)):
            name, value = flag
            return name, value
        if self._args is None and dest is None:
            return flag, None
        attr = dest or flag.lstrip("-").replace("-", "_")
        return flag, getattr(self._args, attr, None) if self._args is not None else None

    def get(self, module, key, flag=None, default=REQUIRED, provenance="", dest=None):
        """The value of module.key: the flag's value when given, else the Parameter files', else ``default``.

        default=REQUIRED (the default): missing -> ParamsRequired (exit 4) naming module.key and the flag.
        default=UNMEASURED: missing -> UNMEASURED (for optional detectors; report it, never 'found none').
        Any other default needs ``provenance`` starting with a class word other than TUNED, e.g.
        "CONVENTION: punkst's own default"."""
        name, value = self._flag(flag, dest)
        if value is not None:
            rec = {"value": value, "origin": "flag", "class": "DECLARED", "source": f"command line {name}"}
        elif self.has(module, key):
            e = self._data[module][key]
            rec = {"value": copy.deepcopy(e["value"]), "origin": "params-file", "class": e["class"],
                   "source": e["source"], "file": e.get("file")}
            for f in ("provenance", "note"):
                if e.get(f):
                    rec[f] = e[f]
        elif default is REQUIRED:
            raise ParamsRequired(module, key, flag=name, files=self.files)
        elif default is UNMEASURED:
            rec = {"value": UNMEASURED, "origin": "unmeasured", "class": None,
                   "source": "no flag and no Parameter file gives it"}
        else:
            cls = class_of(provenance)
            if cls is None:
                raise ValueError(f"Params.get('{module}', '{key}'): a code default needs a provenance starting "
                                 f"with one of {', '.join(CLASSES)}, got {provenance!r}")
            if cls == "TUNED":
                raise ValueError(f"Params.get('{module}', '{key}'): a TUNED value is not a code default; make it "
                                 f"REQUIRED and put it in the Runbook's Parameter file")
            rec = {"value": copy.deepcopy(default), "origin": "default", "class": cls, "source": "cartoagent default",
                   "provenance": provenance}
        self._used[(module, key)] = {"module": module, "key": key, **rec, "flag": name}
        return copy.deepcopy(rec["value"]) if rec["value"] is not UNMEASURED else UNMEASURED

    def report(self):
        """The values resolved so far, in call order: for a command's --json 'gates' field and its provenance."""
        out = []
        for r in self._used.values():
            r = dict(r)
            if r["value"] is UNMEASURED:
                r["value"] = "UNMEASURED"
            out.append(r)
        return out


def load(paths, args=None, base_dir=None):
    """Merge Parameter files and profile directories in order (a later one wins per module.key) -> Params."""
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    data = {}
    files = []
    for p in paths or []:
        for module, keys in read(p, base_dir=base_dir).items():
            for key, e in keys.items():
                data.setdefault(module, {})[key] = {**e, "file": str(p)}
        files.append(str(p))
    return Params(files, data, args=args)


def from_args(args):
    """The Params of a parsed command line (its --params files, if any), bound to args for flag lookups."""
    return load(getattr(args, "params", None) or [], args=args)


def add_params_arg(p):
    """Add the standard repeatable `--params FILE|DIR` option to an argparse parser."""
    p.add_argument("--params", action="append", default=[], metavar="FILE|DIR",
                   help="Parameter file (YAML or JSON {module: {key: value | {value, class, source}}}) or a "
                        "carto-ops profile directory, kept in the Runbook. Repeatable: a later file overrides an "
                        "earlier one per value. A flag given on the command line overrides both.")
    return p
