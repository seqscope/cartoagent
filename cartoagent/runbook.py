"""Runbooks: one worked analysis of named Datasets (see CONTEXT.md and docs/adr/0009).

A Runbook folder lives in one of three tiers, told apart by the folder alone (`paths`):

    personal  <workspace>/personal/<name>/                 (default; this machine only)
    group     <workspace>/groups/<repo>/runbooks/<name>/   (a clone of the group's private GitHub repository)
    public    <checkout>/runbooks/<name>/                  (only by Promotion, or `runbook new --public`)

`create` (`runbook new`) makes the notebook layout described further down: runbook.yaml, prompts/, names/,
transcripts/, summary/ and the empty common/ and items/. The earlier layout, which a Runbook without common/ and
without items/*/notebooks/ still has and which every command keeps treating as before:

    runbook.yaml   name, title, summary, prompt, Datasets by Alias, Names tables, skills used, status   (tracked)
    run.sh         reproduces results/ from the Catalogs                                               (tracked)
    prompts/       the prompts given to the agent, verbatim (Markdown)                                 (tracked)
    names/         Names tables <alias>.<model>.tsv, their labels stores <alias>.<model>.labels.json   (tracked)
                   and annotation JSON (API responses stay in results/)
    transcripts/   exported sessions (public only with the user's consent at Promotion)               (tracked)
    summary/       the Summary: report.html and the files it shows                                     (tracked)
    results/       everything run.sh produces                                                          (never tracked)
    cache/         per-machine staging (e.g. `cartoscope stage --runbook` upload sets)                 (never tracked)

The pages for a web browser are written by cartoagent (cartoagent.pages), never by hand: index.html (the Front
page) and prompt.html (the Prompt page) at the top, and the Report, summary/results/report.html. They link only
to each other and to result files. The notebooks link only to notebooks. A Runbook has no README.md: the docs
site builds a Runbook's page from these pages.

The prompt is named in runbook.yaml (`prompt_files`):

    prompt:
      file: prompts/2026-11-21-compare-models.md     # or a list of files
      label: not a verbatim prompt; reconstructed     # optional
      agent: Codex                                     # optional
      date: '2026-11-21'                               # optional
      summary: [...]                                   # 4-6 bullets for the Front page
    asks: [...]                                        # optional: "Things to ask the agent"

Without `prompt:` the Markdown files of prompts/ are the prompt, in name order.

Size rule for tracked files: > 10 MB warns, > 100 MB (GitHub's limit) is an error.

A Runbook in the notebook layout (it has common/ or any items/*/notebooks/; ADR 0011, 0012;
`cartoagent.notebook.layout.is_notebook_layout`) has no run.sh and no top-level results/. Its work is in units:

    common/<NN>-<what>/  notebooks/ (with the run files)  scripts/  results/  previews/  cache (a link)
    items/<NN>-<name>/   item.json  rebuild.sh  notebooks/  scripts/  results/  previews/  cache (a link)
    summary/             notebooks/  scripts/  results/  previews/  cache (a link)
    cache/               the working files of every unit (cache/common/..., cache/items/..., cache/summary/)
    review/              the review page of `figures review` and the images it shows
    backups/             copies made before a repair

    never tracked     a cache folder, or the link named cache that leads to it, at any depth; backups/ and
                      .ipynb_checkpoints/ at any depth; review/ at the top and the previews/ of every unit
                      (these two are copied with the Runbook, `viewing_only`, but not tracked in git; ADR 0021)
    tracked           everything else, except:
    left out (large)  the results/ of a common group that holds a file over 10 MB or more than 50 MB in total
                      (`layout.left_out_groups`). No action by the user; check, commit and promote each say one
                      line: `left out (large): common/04-fits/results/ 310 MB`. The group's notebooks, scripts
                      and run files stay tracked. `tracked:` in runbook.yaml keeps such a group tracked.
    untracked:        a list of patterns in runbook.yaml, relative to the Runbook, for files the user keeps out
                      (`items/*/results/`, `summary/results/report*.html`). `*` and `?` stay inside one path
                      part; a pattern that names a folder covers everything below it.

`tracking(folder)` gives these rules; `_tracked_files`, `check`, `commit` and `promote` all use it. The left-out
folders and the `untracked:` patterns are also written into a marked block of <runbook>/.gitignore
(`write_gitignore`; done by `commit`, and by `promote` in the public copy).

runbook.yaml keys (write_meta keeps this order): name, title, summary, status, created, datasets, organism, tissue,
expansion, samples, names, skills, promoted. `datasets:` maps an Alias to a Dataset reference, or to a mapping

    datasets:
      kidney: xenium-human-kidney-igan-bull2024-20260516          # Alias -> reference
      brain:
        ref: seqscope-mouse-brain-3whole3semi-multi-20260911     # the reference
        expansion: 1                                             # Expansion factor (overrides data/expansion.tsv)
        samples:                                                 # Sample sheet: inferred metadata, never
          s1: {region: hippocampus, patient: m1, basis: "Sample name; user, 2026-11-04"}   # Catalog facts
    organism: {kidney: human}                                    # '<alias>' or '<alias>/<sample>' -> text
    tissue: {kidney: kidney, brain/s1: hippocampus}

`expansion:` and `samples:` may also be top-level maps keyed by Alias (not both places for one Alias).
An Alias of a local Run directory or Catalog pairs it with its public Catalog (ADR 0010):

    datasets:
      kidney:
        local: ../../data/kidney-run          # this machine: relative to the Runbook folder, or ~/...
        public: xenium-human-kidney-...       # the public copy (CartoStore id or public Catalog URL)

Commands use `local:` when that folder exists and `public:` otherwise, with a warning (dataset._alias_target,
as miniagent's open_dataset did); `ref:` is a synonym of `public:`. A local-only Alias warns in Private Runbooks
and is an error under the public rules; Promotion needs `public:` for every Alias with `local:`.
dataset_entries() parses and validates them; check() reports the problems.
"""

import datetime as _dt
import json
import os
import posixpath
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from cartoagent import paths
from cartoagent import notebook as NBK
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout as nblayout

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
UNTRACKED_PARTS = ("results", NBK.CACHE)                       # at the top of a Runbook: never tracked
UNTRACKED_TOP = UNTRACKED_PARTS + ("backups", NBK.REVIEW)
UNTRACKED_DIRS = (NBK.CACHE, "backups", ".ipynb_checkpoints")  # a folder of this name at any depth: never tracked
WARN_BYTES = 10 * 1024 ** 2
MAX_BYTES = 100 * 1024 ** 2
# What a notebook file may store as outputs (conventions that keep notebooks small and easy to compare, not
# tuned values): one output, and all outputs of one notebook together.
NB_OUTPUT_BYTES = 100 * 1000
NB_OUTPUTS_BYTES = 1000 * 1000
PATTERN_KEYS = ("untracked", "tracked")                        # runbook.yaml keys holding a list of path patterns
GITIGNORE_BEGIN = "# >>> cartoagent: not tracked (written by cartoagent; do not edit down to the closing line)"
GITIGNORE_END = "# <<< cartoagent"
STATUSES = ("draft", "in-progress", "done", "blocked")
PROMPTS_DIR = "prompts"                                         # the prompts, verbatim, when runbook.yaml names none

# A CartoStore Dataset id, or a public Catalog URL; local paths are fine only in Private Runbooks.
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ABS_PATH_RE = re.compile(r"(/Users/[^/\s'\"`]+|/home/[^/\s'\"`]+|/private/(?:tmp|var)/|/var/folders/|"
                          r"/scratch/|/nfs/|/gpfs/|/turbo/|[A-Z]:\\\\Users\\\\)")
# A personal or group Runbook folder (or the private/ of earlier versions) named in a public Runbook.
_PRIVATE_REF_RE = re.compile(r"(?<![\w.-])(?:private/(?:runbooks|cache|site)\b|personal/[\w.-]+|"
                             r"groups/[\w.-]+/runbooks\b)")
_TEXT_SUFFIXES = {".md", ".sh", ".yaml", ".yml", ".py", ".tsv", ".csv", ".json", ".txt", ".html", ".geojson",
                  ".R", ".r", ".svg"}
_SKIP_NAMES = {".DS_Store"}


@dataclass
class Issue:
    level: str          # "error" | "warning" | "note" (a note is one plain line; it never fails a check)
    path: str           # relative to the runbook folder
    message: str
    line: int | None = None

    def __str__(self):
        if self.level == "note":
            return self.message
        loc = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.level}: {loc}: {self.message}"


@dataclass
class Report:
    runbook: str
    location: str
    issues: list = field(default_factory=list)

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self):
        return [i for i in self.issues if i.level == "warning"]

    @property
    def notes(self):
        return [i for i in self.issues if i.level == "note"]

    def as_dict(self):
        return {"runbook": self.runbook, "location": self.location, "ok": not self.errors,
                "errors": [vars(i) for i in self.errors], "warnings": [vars(i) for i in self.warnings],
                "notes": [i.message for i in self.notes]}


# ---------------------------------------------------------------- locating

def validate_name(name):
    if not NAME_RE.match(name or ""):
        raise UserFixableError(f"invalid runbook name '{name}': use 3-64 lowercase letters, digits and hyphens "
                               "(e.g. kidney-first-look)")
    return name


PRIVATE = "private"            # `--location private`: the non-public copy, personal or group


def roots():
    """{location: Path|None}: 'personal', 'group:<repo>' for each group clone of the Workspace, 'public'."""
    out = {"personal": paths.personal_dir()}
    for g in paths.group_names():
        out[f"group:{g}"] = paths.group_repo(g) / "runbooks"
    out["public"] = paths.public_runbooks_dir()
    return out


def is_private(location):
    return location != "public"


def _matches(loc, location):
    if location is None:
        return True
    if location == PRIVATE:
        return is_private(loc)
    if location == "group":
        return loc.startswith("group:")
    return loc == location


def validate_location(value):
    """argparse type of --location: private, personal, group, public or group:<repo>."""
    import argparse
    if value in ("private", "personal", "group", "public") or (value.startswith("group:") and len(value) > 6):
        return value
    raise argparse.ArgumentTypeError("use private, personal, group, group:<repo> or public")


def location_of(folder):
    """The tier of a Runbook folder from its path: 'personal', 'group:<repo>', 'public' or None."""
    folder = Path(folder).resolve()
    for loc, base in roots().items():
        if base is not None and folder.parent == base.resolve():
            return loc
    return None


def group_of(location):
    return location.split(":", 1)[1] if location and location.startswith("group:") else None


def _tier_of(folder):
    """The location of a Runbook folder given as such: the place it lies in, or 'personal' for a folder outside
    every place cartoagent looks in."""
    parent = Path(folder).resolve().parent
    for loc, base in roots().items():
        if base is not None and Path(base).resolve() == parent:
            return loc
    return "personal"


def runbook_above(path):
    """The Runbook folder a path lies in (the nearest folder at or above it that holds runbook.yaml), or None."""
    try:
        p = Path(os.path.expanduser(str(path))).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    for d in [p] + list(p.parents):
        if (d / "runbook.yaml").is_file():
            return d
    return None


def _own_name(folder):
    """The `name:` of a Runbook folder's runbook.yaml as text, or None (no such key, or a file that cannot be
    read)."""
    try:
        meta = yaml.safe_load((Path(folder) / "runbook.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    name = meta.get("name") if isinstance(meta, dict) else None
    return str(name) if name not in (None, "") else None


def standing_in(name=None):
    """The Runbook folder the current folder lies in, or None. With `name`: only when that is this Runbook's
    name: the name of its folder, or the `name:` of its runbook.yaml (a copy whose folder was renamed, "toy 2",
    an unpacked archive, still prints `--runbook toy` on its pages)."""
    try:
        here = runbook_above(Path.cwd())
    except OSError:                              # the current folder was removed
        return None
    if here is None or name is None or here.name == str(name) or _own_name(here) == str(name):
        return here
    return None


_SAID = set()     # the lines `_say_once` has printed in this command (cli.invoke empties it for each command)


def _say_once(text):
    """One note on stderr (and in the `warnings` of --json, where such lines are kept), once for each command.
    It is good to know and asks nothing, so it is printed as it is, without `[cartoagent WARNING]` in front
    (cli.NOTE: a record marked as a note)."""
    if text not in _SAID:
        _SAID.add(text)
        import logging
        logging.getLogger("cartoagent").warning("%s", text, extra={"note": True})


def new_command():
    """Called by cli.invoke when a command starts: what was said once may be said again."""
    _SAID.clear()


def reach(folder):
    """How to name the Runbook `folder` on a command line typed in the current folder, so that the command acts
    on that folder and no other: its name when the name leads there (`find`), else the path the user gave on
    the command line that is running, else the folder's full path. Quoted for the shell."""
    import shlex
    folder = Path(folder).resolve()
    # the name its pages print (the `name:` of its runbook.yaml) first, then the name of its folder
    for name in dict.fromkeys(n for n in (_own_name(folder), folder.name) if n):
        try:
            # asked without a word: this lookup only words a hint, it does not choose the folder the command
            # works on
            if Path(find(name, say=False)[1]).resolve() == folder:
                return shlex.quote(name)
        except Exception:   # noqa: BLE001 - no Runbook of that name, or several: it does not reach this folder
            pass
    from cartoagent import tools
    for word in tools.command_line()[1:]:
        if word.startswith("--") and "=" in word:        # --runbook=PATH
            word = word.split("=", 1)[1]
        if word.startswith("-") or not word.strip():
            continue
        try:
            if Path(os.path.expanduser(word)).resolve() == folder:
                return shlex.quote(word)
        except (OSError, RuntimeError, ValueError):
            continue
    return shlex.quote(str(folder))


def option(folder):
    """` --runbook X` for a command a hint prints, with the X that reaches `folder` (see `reach`); '' when no
    folder is known."""
    return f" --runbook {reach(folder)}" if folder is not None else ""


def find(name, location=None, say=True, here=True):
    """(location, Path) of runbook `name`. `location`: None (any; a private copy wins over the public one),
    'private' (personal or group), 'group', 'personal', 'public' or 'group:<repo>'.

    `name` may also be the Runbook folder itself, as an absolute path (`--runbook FOLDER`): the answer is then
    that folder, with the location it lies in, or 'personal' for a folder outside every place cartoagent looks
    in (a copy elsewhere on this computer is private).

    The folder the user stands in wins: when no `location` is asked for and the current folder lies in a
    Runbook named `name` (by its folder, or by the `name:` of its runbook.yaml when the folder was renamed), the
    answer is that folder, also when the name would lead to another folder (a copy that was handed over, a copy
    in a scratch folder). Next comes a folder `name` in the current folder (or a relative path) that holds a
    Runbook. Two short lines on stderr then say which folder is used and where the other Runbook of that name
    is (a note, not a warning: `Using the Runbook folder you are in: PATH`).

    `say=False`: answer without that line (a caller that only words a hint and does not choose the folder a
    command works on). `here=False`: only the places cartoagent keeps Runbooks in count, wherever the user
    stands (the cell helper asks this to learn whether a name leads to its Runbook from anywhere)."""
    folder = Path(os.path.expanduser(str(name)))
    if location is None and folder.is_absolute() and (folder / "runbook.yaml").is_file():
        return _tier_of(folder), folder
    name = str(name)
    found = [(loc, base / name) for loc, base in roots().items()
             if base is not None and _matches(loc, location) and (base / name / "runbook.yaml").is_file()]
    # the folder in front of the user wins over a folder of the same name elsewhere: the Runbook the current
    # folder lies in, else a Runbook folder of that name (or at that relative path) in the current folder
    typed = location is None and here
    front, how = (standing_in(name), "you are in") if typed else (None, None)
    if front is None and typed and name.strip() and (folder / "runbook.yaml").is_file():
        # a bare name must be a Runbook's folder, not any folder that happens to hold a file runbook.yaml: its
        # runbook.yaml has a `name:`. A path the user wrote out (./toy, ../copies/toy) is taken at its word.
        if os.sep in name or (os.altsep and os.altsep in name) or _own_name(folder) is not None:
            front, how = folder.resolve(), "in the current folder"
    if front is not None:
        elsewhere = [p for _, p in found if Path(p).resolve() != front]
        if elsewhere and say:
            _say_once(f"Using the Runbook folder {how}: {front}\n(another Runbook named {name} is at "
                      + " and at ".join(str(p) for p in elsewhere) + "; it is not touched)")
        return _tier_of(front), front
    private = [f for f in found if is_private(f[0])]
    if len(private) > 1:                 # e.g. personal/X and a colleague's groups/lab/runbooks/X: never guess
        from cartoagent.errors import AmbiguousError
        choices = [f"--location {loc}" for loc, _ in private]
        raise AmbiguousError(f"there are {len(private)} private Runbooks named '{name}' ("
                             + ", ".join(str(p) for _, p in private) + "): ask which one, then run again with one "
                             "of: " + ", ".join(choices), choices=choices)
    if found:
        return private[0] if private else found[0]
    where = {None: "", PRIVATE: "private (personal or group) ", "public": "public "}.get(location, f"{location} ")
    hint = "" if paths.workspace_dir() else "; personal and group Runbooks are found only from their Workspace"
    legacy = paths.home() / "private" / "runbooks" / name if paths.home() else None
    if legacy is not None and (legacy / "runbook.yaml").is_file():
        hint += (f"; {legacy} is from an earlier version, where private work lived in the checkout: move it into "
                 "a Workspace's personal/ (or into a group repository's runbooks/)")
    raise UserFixableError(f"no {where}runbook named '{name}' (cartoagent runbook list){hint}")


def list_all():
    out = []
    for loc, base in roots().items():
        if base is None or not base.is_dir():
            continue
        for d in sorted(p for p in base.iterdir() if (p / "runbook.yaml").is_file()):
            meta = load_meta(d)
            out.append({"name": d.name, "location": loc, "title": meta.get("title"),
                        "status": meta.get("status"), "path": str(d)})
    return out


def with_alias(alias):
    """The Runbooks whose runbook.yaml gives the Alias `alias` to a Dataset: [{name, location, path}], in the
    order of `list_all` (personal, group, public). Only runbook.yaml files are read; one that cannot be read is
    passed over (this only words a hint)."""
    out = []
    for loc, base in roots().items():
        try:
            folders = sorted(p for p in base.iterdir() if (p / "runbook.yaml").is_file()) if base else []
        except OSError:
            continue
        for d in folders:
            try:
                meta = yaml.safe_load((d / "runbook.yaml").read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, yaml.YAMLError):
                continue
            datasets = meta.get("datasets") if isinstance(meta, dict) else None
            if isinstance(datasets, dict) and alias in datasets and alias_ref(datasets[alias]):
                out.append({"name": d.name, "location": loc, "path": str(d)})
    return out


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses a key repeated in one mapping (PyYAML keeps the last one silently), so a Sample
    listed twice in a Sample sheet is an error, not a lost row."""


def _unique_mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            dup = key in seen
        except TypeError:   # unhashable key: let the default constructor report it
            dup = False
        if dup:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key '{key}'", key_node.start_mark)
        try:
            seen.add(key)
        except TypeError:
            pass
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def load_meta(folder):
    p = Path(folder) / "runbook.yaml"
    try:
        meta = yaml.load(p.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader) or {}
    except (OSError, yaml.YAMLError) as e:
        raise UserFixableError(f"cannot read {p}: {e}")
    if not isinstance(meta, dict):
        raise UserFixableError(f"{p}: expected a mapping")
    return meta


# ---------------------------------------------------------------- Dataset settings (datasets, expansion, samples)

ALIAS_KEYS = ("ref", "local", "public", "expansion", "samples")   # keys of a mapping Alias entry, in write order
CONTEXT_KEYS = ("organism", "tissue")                 # top-level maps '<alias>' or '<alias>/<sample>' -> text
SAMPLE_SCALARS = (str, int, float, bool)
_REMOTE_PREFIXES = ("s3://", "https://", "http://")
_WIN_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")


def _text(v):
    """A stripped non-empty string of a scalar value, else None."""
    if v is None or isinstance(v, (dict, list, tuple)):
        return None
    v = str(v).strip()
    return v or None


def alias_ref(value):
    """The Dataset reference of a `datasets:` entry: the value itself, or its `ref`, else `public`, else `local`
    (None when it has none). To pick between `local:` and `public:` on this machine use dataset._alias_target."""
    if isinstance(value, dict):
        for k in ("ref", "public", "local"):
            v = _text(value.get(k))
            if v:
                return v
        return None
    return str(value).strip() if value is not None else None


def is_remote_ref(ref):
    """True for an s3://, https:// or http:// reference (a Catalog URL or a CartoScope link)."""
    return str(ref).strip().startswith(_REMOTE_PREFIXES)


def _path_shaped(ref):
    """True when a reference can only be a local path: not a URL and not shaped like a CartoStore id."""
    ref = str(ref).strip()
    return not is_remote_ref(ref) and not _ID_RE.match(ref)


def is_local_ref(ref, folder=None):
    """True when `ref` names a local path: path-shaped, or a bare name that exists on disk (relative to `folder`,
    the Runbook folder, as dataset.resolve_ref resolves it) and so would be opened as a folder, not by CartoStore id."""
    ref = str(ref).strip()
    if is_remote_ref(ref):
        return False
    if _path_shaped(ref):
        return True
    p = Path(os.path.expanduser(ref))
    if folder is not None and not p.is_absolute():
        p = Path(folder) / p
    return p.exists()


def _is_absolute(path):
    s = str(path).strip()
    return not s.startswith("~") and (Path(s).is_absolute() or bool(_WIN_ABS_RE.match(s)))


def _check_expansion(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
        return f"must be a number > 0, not {v!r}"
    return None


def _check_samples(v):
    """Problems of one Alias's Sample sheet mapping {Sample: {field: scalar, basis: text}}."""
    if not isinstance(v, dict) or not v:
        return ["must map Sample key -> {field: value, basis: ...}"]
    out = []
    for key, rec in v.items():
        if not isinstance(rec, dict):
            out.append(f"Sample '{key}' must map field -> value")
            continue
        for f, x in rec.items():
            if x is not None and not isinstance(x, SAMPLE_SCALARS):
                out.append(f"Sample '{key}' field '{f}' must be one value (text, number or true/false), not "
                           f"{type(x).__name__}")
        if not rec.get("basis"):
            out.append(f"Sample '{key}' has no basis (say where each value came from: these are inferred "
                       "metadata, not Catalog facts)")
    return out


def dataset_entries(meta):
    """({alias: {ref, local, public, expansion, samples}}, problems) of runbook.yaml. Each problem is (level,
    message); the entries hold what could be read. `ref` is the public reference (`ref:`, else `public:`; the
    plain value of a scalar Alias), None for an Alias with only `local:`; `local` and `public` are the keys as
    written (None when not set); expansion and samples are None when not set."""
    meta = meta or {}
    probs = []
    ds = meta.get("datasets") or {}
    if not isinstance(ds, dict):
        return {}, [("error", "datasets must map Alias -> CartoStore id or Catalog URL (or {ref: .., expansion: .., "
                              "samples: ..}, or {local: .., public: ..})")]
    out = {}
    for alias, v in ds.items():
        alias = str(alias)
        e = {"ref": None, "local": None, "public": None, "expansion": None, "samples": None}
        if isinstance(v, dict):
            extra = [k for k in v if k not in ALIAS_KEYS]
            if extra:
                probs.append(("error", f"datasets.{alias}: unknown key(s) {', '.join(map(str, extra))} (allowed: "
                                       f"{', '.join(ALIAS_KEYS)})"))
            for k in ("ref", "local", "public"):
                if k in v and v[k] is not None and _text(v[k]) is None:
                    probs.append(("error", f"datasets.{alias}.{k}: expected one reference (text), not "
                                           f"{type(v[k]).__name__ if isinstance(v[k], (dict, list)) else 'empty'}"))
            ref, local, pub = _text(v.get("ref")), _text(v.get("local")), _text(v.get("public"))
            if ref and pub and ref != pub:
                probs.append(("error", f"datasets.{alias}: ref: ({ref}) and public: ({pub}) differ; ref: is a "
                                       "synonym of public:, keep one"))
            if pub and _path_shaped(pub):
                probs.append(("error", f"datasets.{alias}.public: '{pub}' is a local path; public: names the "
                                       "public copy (a CartoStore id or a public Catalog URL): put the path under "
                                       "local:"))
            if local and ref and _path_shaped(ref):
                probs.append(("error", f"datasets.{alias}.ref: '{ref}' is a local path; with local: set, ref: is "
                                       "the public reference (a CartoStore id or a public Catalog URL)"))
            if local and is_remote_ref(local):
                probs.append(("error", f"datasets.{alias}.local: '{local}' is a URL; local: is a folder or Catalog "
                                       "on this machine (relative to the Runbook folder, or ~/...): put a public "
                                       "Catalog under public:"))
            e.update(ref=pub or ref, local=local, public=pub)
            for k in ("expansion", "samples"):
                if k in v:
                    e[k] = v[k]
        elif isinstance(v, (list, tuple)):
            probs.append(("error", f"datasets.{alias}: expected a reference or a mapping with ref: (or local: and "
                                   "public:)"))
        else:
            e["ref"] = alias_ref(v) or None
        if not e["ref"] and not e["local"]:
            probs.append(("error", f"datasets.{alias}: no Dataset reference (ref:, public: or local:)"))
        out[alias] = e
    for k in ("expansion", "samples"):
        top = meta.get(k)
        if top is None:
            continue
        if not isinstance(top, dict):
            probs.append(("error", f"{k} must map Alias -> value"))
            continue
        for alias, v in top.items():
            alias = str(alias)
            if alias not in out:
                probs.append(("error", f"{k}: '{alias}' is not an Alias in datasets:"))
            elif out[alias][k] is not None:
                probs.append(("error", f"{k}: '{alias}' is also set under datasets.{alias}.{k}; keep one"))
            else:
                out[alias][k] = v
    for alias, e in out.items():
        if e["expansion"] is not None:
            p = _check_expansion(e["expansion"])
            if p:
                probs.append(("error", f"expansion of '{alias}' {p}"))
                e["expansion"] = None
            else:
                e["expansion"] = float(e["expansion"])
        if e["samples"] is not None:
            for p in _check_samples(e["samples"]):
                probs.append(("warning" if "no basis" in p else "error", f"samples of '{alias}': {p}"))
    return out, probs


def context_entries(meta):
    """({'organism'|'tissue': {'<alias>' or '<alias>/<sample>': text}}, problems) of runbook.yaml."""
    meta = meta or {}
    aliases = set(str(a) for a in (meta.get("datasets") or {})) if isinstance(meta.get("datasets"), dict) else set()
    out, probs = {}, []
    for k in CONTEXT_KEYS:
        v = meta.get(k)
        if v is None:
            continue
        if not isinstance(v, dict):
            probs.append(("error", f"{k} must map '<alias>' or '<alias>/<sample>' -> text"))
            continue
        out[k] = {}
        for key, text in v.items():
            key = str(key)
            if key.partition("/")[0] not in aliases:
                probs.append(("error", f"{k}: '{key.partition('/')[0]}' is not an Alias in datasets:"))
                continue
            if not isinstance(text, str) or not text.strip():
                probs.append(("error", f"{k}.{key} must be non-empty text"))
                continue
            out[k][key] = text.strip()
    return out, probs


# ---------------------------------------------------------------- creating

def _templates():
    return paths.PACKAGE_DIR / "templates" / "runbook"


def choose_location(public=False, group=None, personal=False, ask=True):
    """The tier of a new Runbook, which the user states: --public, --group [<repo>] or --personal. With none of
    them: personal when the Workspace has no group repository; otherwise (ask=True) AmbiguousError (exit 3) so that
    the user is asked: personal, or which group."""
    from cartoagent.errors import AmbiguousError
    if public:
        return "public"
    _need_workspace()
    have = paths.group_names()
    if personal:
        return "personal"
    if group is None:
        if not ask or not have:           # no group repository attached: personal, and `runbook new` says how to share
            return "personal"
        choices = ["--personal", *[f"--group {g}" for g in have]]
        raise AmbiguousError("personal or group Runbook? Ask the user, then run again with one of: "
                             + ", ".join(choices), choices=choices)
    if group == "":                       # --group with no name
        if len(have) == 1:
            return f"group:{have[0]}"
        if not have:
            raise UserFixableError("this Workspace has no group repository: clone it yourself into this Workspace's groups/ (cartoagent does not contact GitHub): `git clone https://github.com/<org>/<repository>.git groups/<repository>`")
        choices = [f"--group {g}" for g in have]
        raise AmbiguousError("which group repository? Ask the user, then run again with one of: "
                             + ", ".join(choices), choices=choices)
    if group not in have:
        raise UserFixableError(f"no group repository '{group}' in this Workspace (have: {', '.join(have) or 'none'})"
                               "; clone it yourself into this Workspace's groups/ (cartoagent does not contact GitHub): `git clone https://github.com/<org>/<repository>.git groups/<repository>`")
    return f"group:{group}"


def _need_workspace():
    if paths.workspace_dir() is None:
        raise UserFixableError("personal and group Runbooks live in a Workspace, not in the checkout: run "
                               "`cartoagent workspace init <folder>` and start your coding agent (or your terminal) "
                               "there; or pass --public for a Public Runbook")


def _with_prompt(text, rel, today, agent=None):
    """The text of a new runbook.yaml with a live `prompt:` block that names the saved prompt file `rel`, in
    place of the block the template shows as comments. The summary bullets stay a comment to fill in."""
    def quoted(v):
        return yaml.safe_dump(str(v), allow_unicode=True, width=10 ** 6).removesuffix("\n...\n").strip()
    block = ["prompt:", f"  file: {rel}"] + ([f"  agent: {quoted(agent)}"] if agent else []) + [
        f"  date: '{today}'",
        "  # summary:  # 4 to 6 short bullets: what was asked (the Front page shows them)",
        "  #   - ..."]
    lines = text.split("\n")
    at = next((i for i, ln in enumerate(lines) if ln.rstrip() == "# prompt:"), None)
    if at is None:
        return text.rstrip("\n") + "\n" + "\n".join(block) + "\n"
    end = at + 1
    while end < len(lines) and lines[end].startswith("#   "):
        end += 1
    return "\n".join(lines[:at] + block + lines[end:])


def create(name, title=None, datasets=None, public=False, today=None, group=None, personal=False, prompt=None,
           agent=None):
    """Create a new runbook folder from the templates in the chosen tier (`choose_location`); returns its Path.
    The folder is in the notebook layout: runbook.yaml, prompts/, names/, transcripts/, summary/ and the empty
    common/ and items/ (no run.sh, no top-level results/, no README.md).

    prompt    the prompt the user gave, as text. It is saved unchanged as prompts/<date>-question.md and named
              under `prompt:` in runbook.yaml, with the date and `agent` (the coding agent it was given to).
              Without it runbook.yaml shows the `prompt:` block as comments."""
    validate_name(name)
    if prompt is not None and not str(prompt).strip():
        raise UserFixableError("the prompt is empty: give the text the user typed, word for word")
    loc = choose_location(public=public, group=group, personal=personal)
    base = roots().get(loc)
    if base is None:
        raise UserFixableError("no cartoagent checkout found; set CARTOAGENT_HOME")
    for other in roots().values():
        if other is not None and (other / name).exists():
            raise UserFixableError(f"a runbook named '{name}' already exists: {other / name}")
    folder = base / name
    today = today or _dt.date.today().isoformat()
    subs = {"{{name}}": name, "{{title}}": title or name.replace("-", " ").capitalize(), "{{date}}": today}
    datasets = dict(datasets or {})
    shutil.copytree(_templates(), folder)
    for p in folder.rglob("*"):
        if p.is_file() and p.suffix in {".md", ".yaml", ".sh"}:
            text = p.read_text(encoding="utf-8")
            for k, v in subs.items():
                if p.suffix == ".yaml" and k == "{{title}}":   # a title may hold ': ' or '#': quote it
                    v = yaml.safe_dump(v, allow_unicode=True, width=10 ** 6).removesuffix("\n...\n").strip()
                text = text.replace(k, v)
            p.write_text(text, encoding="utf-8")
    if datasets:      # written in place of `datasets: {}`, so that the comments of the template stay
        yml = folder / "runbook.yaml"
        text = yml.read_text(encoding="utf-8")
        block = yaml.safe_dump({"datasets": datasets}, sort_keys=False, allow_unicode=True, width=10 ** 6)
        if "\ndatasets: {}\n" in text:
            yml.write_text(text.replace("\ndatasets: {}\n", "\n" + block, 1), encoding="utf-8")
        else:
            meta = load_meta(folder)
            meta["datasets"] = datasets
            write_meta(folder, meta)
    # common/ makes it a Runbook in the notebook layout from the start (`notebook new` adds the units). The
    # .gitkeep files keep the empty folders, so a clone of a group repository is still in that layout.
    for d in ("prompts", "transcripts", "summary", "names", "common", "items"):
        (folder / d).mkdir(exist_ok=True)
        keep = folder / d / ".gitkeep"
        if not any((folder / d).iterdir()):
            keep.touch()
    if prompt is not None:
        rel = f"{PROMPTS_DIR}/{today}-question.md"
        (folder / rel).write_text(str(prompt), encoding="utf-8")
        (folder / PROMPTS_DIR / ".gitkeep").unlink(missing_ok=True)
        yml = folder / "runbook.yaml"
        yml.write_text(_with_prompt(yml.read_text(encoding="utf-8"), rel, today, agent), encoding="utf-8")
    write_pages(folder, create=True)         # the Front page and the Prompt page of the new Runbook
    return folder


def write_pages(folder, create=False):
    """Write the pages of a Runbook folder for a web browser (index.html, prompt.html; cartoagent.pages.write),
    as part of another command. Never raises.

    create    write them also when the Runbook has no Front page yet (`runbook new`); otherwise a Runbook
              without index.html gets no pages by itself

    A page of an earlier version that is taken away gets one log line. Nothing is written with
    CARTOAGENT_PAGES=off. Returns None, or the one warning line that was logged."""
    import logging
    try:
        from cartoagent.pages import FRONT_PAGE, write as pages_write
        folder = Path(folder)
        if not pages_write.pages_wanted() or not (create or (folder / FRONT_PAGE).is_file()):
            return None
        res = pages_write.write_all(folder)
        pages_write.say_removed(res.get("removed"))
        problems = res.get("problems") or []
        warning = ("the pages were not updated: " + "; ".join(problems[:3])) if problems else None
    except Exception as e:   # noqa: BLE001 - a page never fails a command
        warning = f"the pages were not updated: {type(e).__name__}: {e}"
    if warning:
        logging.getLogger("cartoagent").warning("%s", warning)
    return warning


def write_meta(folder, meta):
    order = ["name", "title", "summary", "status", "created", "datasets", "organism", "tissue", "expansion",
             "samples", "names", "skills", "promoted"]
    ordered = {k: meta[k] for k in order if k in meta}
    ordered.update({k: v for k, v in meta.items() if k not in ordered})
    if isinstance(ordered.get("datasets"), dict):   # a mapping Alias entry: ref, expansion, samples, then the rest
        ordered["datasets"] = {a: ({k: v[k] for k in ALIAS_KEYS if k in v} | {k: x for k, x in v.items()
                                                                              if k not in ALIAS_KEYS})
                               if isinstance(v, dict) else v for a, v in ordered["datasets"].items()}
    (Path(folder) / "runbook.yaml").write_text(yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True),
                                               encoding="utf-8")


# ---------------------------------------------------------------- checking

def prompt_files(folder, meta=None):
    """(files, problems) of the prompt of a Runbook.

    files     the prompt files as paths relative to the Runbook, in order: those `prompt: file:` names in
              runbook.yaml (one path or a list; `prompt:` may also be just the path, or the list), else the
              Markdown files of prompts/ in name order. The pages read the same (`pages.context.prompt_of`).
    problems  (level, message) pairs: `prompt:` that is neither a mapping nor a path, a `file:` that is
              missing, outside the Runbook, or not a file

    A file listed under `file:` that is not there is left out of `files` and named in `problems`."""
    folder = Path(folder)
    if meta is None:
        try:
            meta = load_meta(folder)
        except UserFixableError:
            meta = {}
    spec = (meta or {}).get("prompt")
    if spec is None:
        d = folder / PROMPTS_DIR
        found = sorted(p for p in d.glob("*.md") if p.is_file()) if d.is_dir() else []
        return [p.relative_to(folder).as_posix() for p in found], []
    if isinstance(spec, (str, list)):
        spec = {"file": spec}
    if not isinstance(spec, dict):
        return [], [("error", "prompt: must be a mapping with file: (the prompt, a Markdown file relative to this "
                              "folder), summary: and the optional label:, agent: and date:")]
    raw = spec.get("file")
    listed = raw if isinstance(raw, list) else [] if raw is None else [raw]
    if not listed:
        return [], [("error", "prompt: has no file:; name the prompt file, for example "
                              "file: prompts/2026-11-21-question.md")]
    out, probs = [], []
    for v in listed:
        text = _text(v)
        parts = [x for x in (text or "").split("/") if x not in ("", ".")]
        if not text or text.startswith(("/", "~")) or _WIN_ABS_RE.match(text) or ".." in parts:
            probs.append(("error", f"prompt: file: {v!r} must be a path inside the Runbook, relative to this "
                                   "folder"))
            continue
        rel = "/".join(parts)
        if not (folder / rel).is_file():
            probs.append(("error", f"prompt: file: {rel} is not there"))
            continue
        out.append(rel)
    return list(dict.fromkeys(out)), probs


def _check_prompt(folder, meta, public, add):
    """The prompt, and what the Front page says about it under "What was asked": the prompt is named in
    runbook.yaml (or is a file of prompts/), there, and not empty; `prompt: summary:` has at least two bullets;
    every Markdown file of prompts/ is listed once `prompt: file:` lists any. What is missing warns; under the
    public rules it is an error, since the prompt is what lets someone else ask for the same analysis."""
    level = "error" if public else "warning"
    files, probs = prompt_files(folder, meta)
    for lvl, msg in probs:
        add(Issue(lvl, "runbook.yaml", msg))
    asks = (meta or {}).get("asks")
    if asks is not None and not (isinstance(asks, list) and all(_text(x) for x in asks)):
        add(Issue("warning", "runbook.yaml", "asks: must be a list of sentences, one per line starting with '- '"))
    if probs and not files:
        return
    if not files:
        add(Issue(level, PROMPTS_DIR + "/",
                  "no prompt: put the prompt given to the agent, word for word, in a Markdown file in prompts/ "
                  "and name it under prompt: file: in runbook.yaml"))
        return
    for rel in files:
        try:
            empty = not (folder / rel).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            empty = True
        if empty:
            add(Issue(level, rel, "the prompt file is empty: put the prompt given to the agent in it, word for "
                                  "word"))
    spec = (meta or {}).get("prompt")
    bullets = spec.get("summary") if isinstance(spec, dict) else None
    if bullets is not None and not (isinstance(bullets, list) and all(_text(x) for x in bullets)):
        add(Issue(level, "runbook.yaml", "prompt: summary: must be a list of short sentences, one per line "
                                         "starting with '- '"))
    elif len(bullets or []) < 2:
        add(Issue(level, "runbook.yaml",
                  "prompt: summary: is missing" + (" or has one bullet only" if bullets else "") + ": say what "
                  "was asked in 4 to 6 short bullets under prompt: summary:; the Front page shows them under "
                  "\"What was asked\""))
    if spec is not None:
        d = folder / PROMPTS_DIR
        for q in sorted(d.glob("*.md")) if d.is_dir() else []:
            rel = q.relative_to(folder).as_posix()
            if q.is_file() and not q.name.startswith(".") and rel not in files:
                add(Issue("warning", rel, "this prompt is not shown on the Prompt page: add it to prompt: file: "
                                          "in runbook.yaml (a list, in the order the prompts were given) and "
                                          "bring the bullets of prompt: summary: up to date"))


_CLAIM_CELL = re.compile(r"""\bnb\.claim\(\s*["']([^"']+)["']""")
_GIVEN_CELL = re.compile(r"""\bnb\.(?:number|figure|sankey|data_table)\(\s*["']([^"']+)["']""")
_WORD_REF = re.compile(r"\{\{\s*(num|item|claim)\s*:\s*([A-Za-z0-9_.\-]+)\s*\}\}")
REPORT_NOTEBOOK = "summary/notebooks/summary.ipynb"
CLAIMS_FILE = "summary/claims.yaml"


def _report_cells(folder):
    """(the claim ids the cells of the Report notebook show, the ids of the numbers, figures, flows and tables
    they give), read from the code of the notebook without running it; (None, None) when the notebook is not
    there or cannot be read. An id that the code builds (`nb.number(f"n_glom_{i}")` in a loop) cannot be read
    from the text, so the ids the last run of the notebook wrote down are added (`_collected_ids`), or, on a
    copy that came without its cache, the ids the last export wrote down (`_exported_ids`)."""
    try:
        nb = json.loads((Path(folder) / REPORT_NOTEBOOK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    code = "\n".join(_joined(c.get("source")) for c in (nb.get("cells") or []) if isinstance(nb, dict)
                     and isinstance(c, dict) and c.get("cell_type") == "code")
    shown, given = _collected_ids(folder)
    return set(_CLAIM_CELL.findall(code)) | shown, set(_GIVEN_CELL.findall(code)) | given


def _collected_ids(folder):
    """(claim ids, ids of numbers, figures, flows and tables) that the last run of the Report notebook wrote
    down in its working file summary.collected.json, in the cache of summary/; two empty sets when that file
    cannot be read, or was written by a run of other code than the notebook holds now (it is then not current:
    an id it names may be gone). When the file is not there at all (a copy of the Runbook without its cache, a
    fresh clone), the ids come from the tracked summary/sources.json instead (`_exported_ids`). Nothing is
    run."""
    from cartoagent.notebook import hashing
    from cartoagent.report import shapes
    folder = Path(folder)
    try:
        collected = shapes.files(folder)["collected"]
        if not collected.is_file():
            return set(), _exported_ids(folder)
        obj = json.loads(collected.read_text(encoding="utf-8"))
        if not isinstance(obj, dict) or obj.get("code_sha256") != hashing.code_sha256(folder / REPORT_NOTEBOOK):
            return set(), set()
    except Exception:   # noqa: BLE001 - a file that cannot be read adds no id; the check goes on from the code
        return set(), set()
    numbers, figures, claims = obj.get("numbers"), obj.get("figures"), obj.get("claims")
    given = {str(k) for k in numbers} if isinstance(numbers, dict) else set()
    given |= {str(f["id"]) for f in figures or [] if isinstance(f, dict) and f.get("id")} \
        if isinstance(figures, list) else set()
    return ({str(c) for c in claims} if isinstance(claims, list) else set()), given


def _exported_ids(folder):
    """The ids of the numbers, figures, flows and tables that the last `report export` wrote down in the tracked
    file summary/sources.json. Used only where the working file of the Report notebook is not there (the cache
    was not copied). An empty set when sources.json cannot be read, or when the notebook's code is no longer
    the code of its last run from the top (the `clean` block of its run file, also tracked): the ids may then
    be gone. sources.json names no claim, so no claim id comes from here. Nothing is run."""
    from cartoagent.notebook import hashing, runfile
    from cartoagent.report import shapes
    folder = Path(folder)
    try:
        notebook = folder / REPORT_NOTEBOOK
        clean = (runfile.load(notebook) or {}).get("clean") or {}
        if not clean.get("ok") or clean.get("code_sha256") != hashing.code_sha256(notebook):
            return set()
        entries = json.loads(shapes.files(folder)["sources"].read_text(encoding="utf-8")).get("entries")
        return {str(e["id"]) for e in entries or [] if isinstance(e, dict) and e.get("id") is not None}
    except Exception:   # noqa: BLE001 - adds no id; the check goes on from the code
        return set()


def _check_claims(folder, public, add):
    """The words of the Report (summary/claims.yaml), as far as they can be checked without running anything:

    - a claim whose status is supported, partial or not-supported names a figure or a number as evidence;
    - every claim is shown by a cell of the Report notebook (`nb.claim("ID")`);
    - every step under `steps:` names a notebook that is there, and its result cites only numbers, figures and
      claims that the Report has;
    - every notebook of a common group has a step with a result line (the Front page shows it as the key
      result of that notebook).

    Each is a warning, and an error under the public rules. Nothing is said for a Runbook without claims.yaml."""
    path = folder / CLAIMS_FILE
    if not path.is_file():
        return
    level = "error" if public else "warning"
    from cartoagent.report import claims as C
    from cartoagent.report.spec import Problems
    found = Problems()
    try:
        words = C.load(path, problems=found)
    except UserFixableError as e:
        add(Issue(level, CLAIMS_FILE, str(e)))
        return
    for line in found.errors:
        add(Issue(level, CLAIMS_FILE, line))
    shown, given = _report_cells(folder)
    ids = {c["id"] for c in words["claims"]}
    for c in words["claims"]:
        if c["status"] != "open" and not any(("item" in e or "number" in e) for e in c["evidence"]):
            add(Issue(level, CLAIMS_FILE,
                      f"claim {c['id']} has the status {c['status']} and names no evidence: under evidence: name "
                      "the figure ({item: ID}) or the number ({number: ID}) it rests on, or set its status to open"))
        if shown is not None and c["id"] not in shown:
            add(Issue(level, CLAIMS_FILE,
                      f"claim {c['id']} is not shown by any cell of the Report notebook, so the Report cannot "
                      f"check it: add a cell nb.claim(\"{c['id']}\") to {REPORT_NOTEBOOK}"))
    with_result = set()
    for st in words["steps"]:
        nb = posixpath.normpath(str(st["notebook"]))
        if not (folder / nb).is_file():
            add(Issue(level, CLAIMS_FILE, f"steps: names the notebook {nb}, which is not there; the Front page "
                                          "shows no result for a notebook that is misspelt here"))
            continue
        result = _text(st.get("result"))
        if not result:
            continue
        with_result.add(nb)
        for kind, rid in _WORD_REF.findall(result):
            known = ids if kind == "claim" else given
            if known is not None and rid not in known:
                what = {"num": "number", "item": "figure, flow or table", "claim": "claim"}[kind]
                add(Issue(level, CLAIMS_FILE,
                          f"steps: the result of {nb} cites {{{{{kind}:{rid}}}}}, and the Report has no {what} "
                          f"with this id" + ("" if kind == "claim" else
                                             f" (no cell of {REPORT_NOTEBOOK} gives it)")))
    for nb in nblayout.notebooks(folder):
        rel = nb.relative_to(folder).as_posix()
        if rel.startswith("common/") and rel not in with_result:
            add(Issue(level, CLAIMS_FILE,
                      f"steps: has no result for {rel}: add `- notebook: {rel}` with `result:` saying in one "
                      "line what this step found; the Front page shows it under \"How the analysis was done\""))


# A number written in digits that stands by itself: 103, 0.47, 1,234, 42%. A number that is part of a name
# (t12-f48, F1, 05-flows, 2026-11-21) is not one.
_NUMBER = re.compile(r"(?<![\w.\-])\d[\d,]*(?:\.\d+)?(?![\w\-])")


def _numbers_in(text):
    """The numbers a text quotes in digits, as written, in order and once each. References ({{num:ID}} and the
    like), code in backticks and the addresses of links are left out: a number cited by its id is one the
    Report gives, and a file name is not a number."""
    text = _WORD_REF.sub(" ", str(text or ""))
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"\]\([^)]*\)", "] ", text)
    out = []
    for m in _NUMBER.finditer(text):
        n = m.group(0).rstrip(",")
        if n not in out:
            out.append(n)
    return out


def _page_numbers(path):
    """Every number the page shows to a reader, without thousands separators; None when it cannot be read."""
    import html as _html
    try:
        page = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    page = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<!--.*?-->", " ", page, flags=re.S)
    words = _html.unescape(re.sub(r"<[^>]*>", " ", page))
    return {m.group(0).replace(",", "") for m in _NUMBER.finditer(words)}


def _check_numbers_shown(folder, meta, add):
    """A number that the Front page quotes in digits and that the Report shows nowhere: a reader cannot check
    it. Looked for in the answer (`summary:` of runbook.yaml) and in each result line of `steps:` in
    summary/claims.yaml, against the words of the newest page of the Report (the Draft report when one waits,
    else the Report). A warning, also under the public rules: the test reads words, so it can be wrong about a
    number that is written another way in the Report, and it misses a small whole number that the Report
    happens to show somewhere else (a row of a table, a label id). Nothing is said while there is no such page,
    and a number cited as {{num:ID}} is not looked at (the Report notebook gives it)."""
    from cartoagent import pages
    report = getattr(pages, "REPORT_PAGE", "summary/results/report.html")
    draft = getattr(pages, "DRAFT_PAGE", "summary/results/report.draft.html")
    page = next((r for r in (draft, report) if (folder / r).is_file()), None)
    if page is None:
        return
    shown = _page_numbers(folder / page)
    if shown is None:
        return
    name = "Draft report" if page == draft else "Report"

    def missing(text):
        return [n for n in _numbers_in(text) if n.replace(",", "") not in shown]

    def say(path, where, numbers):
        one = len(numbers) == 1
        add(Issue("warning", path,
                  f"{where} quotes the number{'' if one else 's'} {', '.join(numbers)}, which the {name} does not "
                  f"show anywhere, so a reader cannot check {'it' if one else 'them'}: show {'it' if one else 'them'} "
                  f"in the Report (give {'it' if one else 'each'} with nb.number in {REPORT_NOTEBOOK} and cite it "
                  "as {{num:ID}}), or take " + ("it" if one else "them") + " out of this sentence"))

    gone = missing(_text((meta or {}).get("summary")))
    if gone:
        say("runbook.yaml", "summary: (the answer on the Front page)", gone)
    try:
        words = yaml.safe_load((folder / CLAIMS_FILE).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return
    steps = words.get("steps") if isinstance(words, dict) else None
    for st in steps if isinstance(steps, list) else ():
        if not isinstance(st, dict) or not _text(st.get("notebook")):
            continue
        gone = missing(_text(st.get("result")))
        if gone:
            say(CLAIMS_FILE, f"steps: the result of {posixpath.normpath(str(st['notebook']))}", gone)


# The pages that are no longer made: the Runbook guide at the top, and a page beside each notebook.
OLD_GUIDE_PAGE = "guide.html"


def _beside_notebooks(folder):
    """Every <unit>/notebooks/<stem>.html that lies beside <stem>.ipynb, as paths relative to the Runbook."""
    folder = Path(folder)
    out = []
    for nb in nblayout.notebooks(folder):
        page = nb.with_suffix(".html")
        rel = nb.relative_to(folder)
        if nb.parent.name == "notebooks" and page.is_file() and not _never_tracked(rel):
            out.append(page.relative_to(folder).as_posix())
    return out


def old_notebook_pages(folder):
    """The pages for the web browser that earlier versions of cartoagent wrote beside each notebook and that
    are no longer made: <unit>/notebooks/<stem>.html beside <stem>.ipynb, as paths relative to the Runbook.
    Only a file that begins as a cartoagent page does is one (`pages.written_by_cartoagent`); `cartoagent
    runbook index` deletes these."""
    from cartoagent.pages import written_by_cartoagent
    return [rel for rel in _beside_notebooks(folder) if written_by_cartoagent(Path(folder) / rel)]


def foreign_notebook_pages(folder):
    """HTML files beside a notebook that cartoagent did not write (for example what `jupyter nbconvert --to
    html` leaves there). No command touches them."""
    from cartoagent.pages import written_by_cartoagent
    return [rel for rel in _beside_notebooks(folder) if not written_by_cartoagent(Path(folder) / rel)]


def _is_page(folder, path):
    """Whether a path is a page for the web browser that cartoagent writes or wrote: the Front page, the Prompt
    page, the guide, the Report (or its Draft), or a page in a notebooks/ folder. A result file that happens to
    be HTML (a flow diagram in results/) is not one."""
    from cartoagent import pages
    full = Path(os.path.normpath(path))
    try:
        rel = full.relative_to(folder).as_posix()
    except ValueError:
        return False
    if not rel.lower().endswith((".html", ".htm")):
        return False
    report = getattr(pages, "REPORT_PAGE", "summary/results/report.html")
    named = {getattr(pages, "FRONT_PAGE", "index.html"), getattr(pages, "PROMPT_PAGE", "prompt.html"),
             OLD_GUIDE_PAGE, report, report.replace("report.html", "report.draft.html")}
    return rel in named or full.parent.name == "notebooks"


def _named(paths):
    more = f" (and {len(paths) - _PAGE_LINKS_NAMED} more)" if len(paths) > _PAGE_LINKS_NAMED else ""
    return ", ".join(paths[:_PAGE_LINKS_NAMED]) + more


def _check_old_pages(folder, rules, public, add):
    """What breaks the rule that pages for the web browser link only to such pages and notebooks only to
    notebooks: a guide.html, an HTML page beside a notebook, and a link in a notebook to an .html page. Each is
    a warning, and an error under the public rules, so that a Runbook cannot become public with one.

    A page that an earlier version of cartoagent wrote is deleted by `cartoagent runbook index`. A file of the
    same name that cartoagent did not write is never touched; the message says to move it."""
    from cartoagent.pages import written_by_cartoagent
    level = "error" if public else "warning"
    index_cmd = f"cartoagent runbook index {reach(folder)}"
    guide = "How to work with an agent on a Runbook is in docs/guides/working-with-an-agent.md of the checkout"
    if (folder / OLD_GUIDE_PAGE).is_file():
        if written_by_cartoagent(folder / OLD_GUIDE_PAGE):
            add(Issue(level, OLD_GUIDE_PAGE, f"this page is no longer made; {index_cmd} deletes it. {guide}"))
        else:
            add(Issue(level, OLD_GUIDE_PAGE, "a Runbook has no guide.html, and cartoagent did not write this one, "
                                             f"so no command deletes it: move it out of the Runbook. {guide}"))
    old = old_notebook_pages(folder)
    if old:
        n = "1 page" if len(old) == 1 else f"{len(old)} pages"
        add(Issue(level, old[0], f"{n} beside a notebook: {_named(old)}. These pages are no longer made; "
                                 f"{index_cmd} deletes them"))
    foreign = foreign_notebook_pages(folder)
    if foreign:
        n = "1 HTML file" if len(foreign) == 1 else f"{len(foreign)} HTML files"
        add(Issue(level, foreign[0], f"{n} beside a notebook, not written by cartoagent: {_named(foreign)}. A "
                                     "notebook has no page for the web browser beside it; no command deletes "
                                     "these, so move them out of notebooks/ (into the cache/ folder of the unit "
                                     "to keep one untracked)"))
    if not rules.notebook_layout:
        return
    for p, rel in _tracked_files(folder, rules=rules):
        if p.suffix != ".ipynb":
            continue
        pages = []
        for address in _notebook_links(p):
            target = _local_target(address)
            if target and _is_page(folder, (p.parent / target)) and target not in pages:
                pages.append(target)
        if pages:
            add(Issue(level, rel.as_posix(), f"a note links to a page for the web browser: {_named(pages)}. A "
                                             "notebook links only to other notebooks; link to the notebook, or "
                                             "write the path as plain text"))


# ---------------------------------------------------------------- what is tracked

def viewing_only(rel):
    """True for a path (relative to the Runbook) that is copied with the Runbook but never tracked in git: the
    review/ folder at the top (the review page of `figures review` and the images it shows) and the previews/
    folder of each unit (small copies of the images of steps, which the saved notebooks show). The folder itself
    counts too."""
    parts = Path(rel).parts
    if not parts:
        return False
    if parts[0] == NBK.REVIEW:
        return True
    if parts[0] == "summary":
        return len(parts) > 1 and parts[1] == NBK.PREVIEWS
    return parts[0] in ("common", "items") and len(parts) > 2 and parts[2] == NBK.PREVIEWS


def _never_tracked(rel):
    """True for a path (relative to the Runbook) that is never tracked, whatever runbook.yaml says: the top-level
    results/, cache/, backups/ and review/; a cache/, backups/ or .ipynb_checkpoints/ folder at any depth; a path
    whose last part is named cache (the link a unit has to its folder under <runbook>/cache, or the folder
    itself); the previews/ of each unit (`viewing_only`); the rebuilt/ folder of an old-layout display item."""
    parts = Path(rel).parts
    if not parts:
        return False
    if parts[0] in UNTRACKED_TOP or any(x in UNTRACKED_DIRS for x in parts[:-1]) or parts[-1] == NBK.CACHE:
        return True
    if viewing_only(rel):
        return True
    return parts[0] == "items" and len(parts) > 3 and parts[2] == "rebuilt"   # a display item's rebuild output


def _pattern_list(meta, key):
    """(patterns, problems) of a runbook.yaml key that holds a list of path patterns (`untracked:`, `tracked:`).
    A pattern is text relative to the Runbook, with `/` between its parts; `*` and `?` stay inside one part.
    Each problem is (level, message); entries with a problem are dropped."""
    value = (meta or {}).get(key)
    if value is None:
        return [], []
    if not isinstance(value, list):
        return [], [("error", f"{key}: must be a list of path patterns relative to the Runbook, one per line "
                              f"starting with '- ' (found {type(value).__name__})")]
    out, probs = [], []
    for v in value:
        if not isinstance(v, str) or not v.strip():
            probs.append(("error", f"{key}: every entry must be a path pattern (text), not {v!r}"))
            continue
        text = v.strip()
        # './' at the start and '.' parts mean nothing; without them git reads the line as cartoagent does
        parts = [x for x in text.rstrip("/").split("/") if x != "."]
        p = "/".join(parts)
        if not p or text.startswith(("/", "~")) or _WIN_ABS_RE.match(text) or ".." in parts or "" in parts:
            probs.append(("error", f"{key}: '{text}' must be a path inside the Runbook, written relative to the "
                                   "Runbook folder (no leading /, no ~, no .., no empty part)"))
        elif "**" in parts[:-1] or any("**" in x and x != "**" for x in parts):
            probs.append(("error", f"{key}: '{text}': '**' is read only as the last part (folder/**); a pattern "
                                   "that names a folder already covers everything below it"))
        elif any(c in p for c in "[]\\"):
            # cartoagent reads these as plain characters and git (.gitignore) as special ones: never both ways
            probs.append(("error", f"{key}: '{text}': the characters [ ] and \\ are not read in a pattern; write "
                                   "? in place of each of them (? stands for any one character)"))
        elif key == "untracked" and _names_required(p):
            probs.append(("error", f"untracked: '{text}' would take out {_names_required(p)}, which a Runbook "
                                   "cannot be shared or rebuilt without; name the results/ folder or the files "
                                   "to keep out (for example common/04-fits/results/)"))
        else:
            out.append(p)
    return out, probs


def _names_required(pattern):
    """What a pattern of `untracked:` would take out that every Runbook must keep, as text for the message, or
    None: runbook.yaml, the prompts/ folder, or a whole notebooks/ or scripts/ folder of a unit. Decided from the
    pattern alone. One file inside such a folder may be named."""
    if _pattern_hits(pattern, "runbook.yaml"):
        return "runbook.yaml"
    pp = pattern.split("/")
    if pp[-1] == "**":
        pp = pp[:-1]
    if len(pp) == 1 and nblayout.matches(pp[0], PROMPTS_DIR):
        return "the prompts/ folder"
    for sub in ("notebooks", "scripts"):
        for folder in (("common", "*", sub), ("items", "*", sub), ("summary", sub)):
            if len(pp) <= len(folder) and nblayout.patterns_overlap("/".join(pp), "/".join(folder[:len(pp)])):
                return f"the {sub}/ folder of " + ("the summary" if folder[0] == "summary" else
                                                   "a common group" if folder[0] == "common" else "an item")
    return None


def _pattern_hits(pattern, rel):
    """Whether a pattern of `untracked:` names the file `rel` (text with `/`, relative to the Runbook): the pattern
    fits the whole path, or fits a folder above the file."""
    pp = [x for x in pattern.split("/") if x not in ("", ".")]
    if pp and pp[-1] == "**":
        pp = pp[:-1]
    rp = rel.split("/")
    return bool(pp) and len(rp) >= len(pp) and nblayout.matches("/".join(pp), "/".join(rp[:len(pp)]))


@dataclass
class Tracking:
    """The parts of one Runbook that are kept out of tracking besides the never-tracked folders."""
    notebook_layout: bool = False
    left_out: list = field(default_factory=list)    # entries of layout.left_out_groups: large common groups
    untracked: list = field(default_factory=list)   # the patterns of `untracked:` in runbook.yaml
    tracked: list = field(default_factory=list)     # the patterns of `tracked:` (read by layout.left_out_groups)
    problems: list = field(default_factory=list)    # (level, message) about the two keys of runbook.yaml

    def skips(self, rel):
        """Whether a file (relative to the Runbook) is in a left-out group or named by `untracked:`."""
        s = Path(rel).as_posix()
        return any(s.startswith(g["results"]) for g in self.left_out) or \
            any(_pattern_hits(p, s) for p in self.untracked)

    def left_out_lines(self):
        """One line per group left out because it is large: 'left out (large): common/04-fits/results/ 310 MB'."""
        return [nblayout.left_out_line(g) for g in self.left_out]

    def gitignore_lines(self):
        """The lines of the marked .gitignore block: the left-out folders, then the `untracked:` patterns, each
        anchored at the Runbook folder."""
        lines = ["/" + g["results"] for g in self.left_out] + ["/" + p for p in self.untracked]
        return list(dict.fromkeys(lines))


def tracking(folder, meta=None):
    """The tracking rules of one Runbook folder (Tracking). `meta`: runbook.yaml when already read. A runbook.yaml
    that cannot be read gives no `untracked:` patterns (check() reports the file itself)."""
    folder = Path(folder)
    if meta is None:
        try:
            meta = load_meta(folder)
        except UserFixableError:
            meta = {}
    rules = Tracking(notebook_layout=nblayout.is_notebook_layout(folder))
    for key in PATTERN_KEYS:
        pats, probs = _pattern_list(meta, key)
        setattr(rules, key, pats)
        rules.problems += probs
    if rules.notebook_layout:
        # layout.left_out_groups reads `tracked:` itself (one test for "names a group": tracked_names_group)
        rules.left_out = nblayout.left_out_groups(folder)
        groups = [u.rel for u in nblayout.units(folder) if u.kind == "common"]
        for p in rules.tracked:
            if not any(nblayout.tracked_names_group([p], g) for g in groups):
                rules.problems.append(("warning", f"tracked: '{p}' names no common group, so it changes nothing; "
                                                  "write the group folder (common/04-fits) or its results/ folder"))
    elif rules.tracked:
        rules.problems.append(("warning", "tracked: is used only in a Runbook with common/ groups; it changes "
                                          "nothing here"))
    return rules


def _gitignore_split(text):
    """(lines before the marked block, lines of the block or None, lines after it) of a .gitignore text."""
    lines = text.splitlines()
    try:
        a = lines.index(GITIGNORE_BEGIN)
        b = lines.index(GITIGNORE_END, a + 1)
    except ValueError:
        return lines, None, []
    return lines[:a], lines[a + 1:b], lines[b + 1:]


_GROUP_RESULTS_LINE = re.compile(r"^/common/[^/*?]+/results/$")


def gitignore_state(folder, rules=None):
    """{path, want, have, current}: the lines the marked block of <runbook>/.gitignore should hold (`want`), the
    lines it holds now (`have`, None when there is no block) and whether the block keeps out all it should
    (`current`; write_gitignore still rewrites a block that lists more)."""
    folder = Path(folder)
    rules = tracking(folder) if rules is None else rules
    gi = folder / ".gitignore"
    want = rules.gitignore_lines()
    try:
        have = _gitignore_split(gi.read_text(encoding="utf-8"))[1] if gi.is_file() else None
    except OSError:
        have = None
    # A line more for the results/ of a common group is fine: Promotion writes it for a large group whose results
    # are not copied, and it keeps them out of git once the notebooks are run again in the copy.
    extra = [ln for ln in have or [] if ln not in want]
    current = have is None if not want and not extra else \
        have is not None and all(ln in have for ln in want) and all(_GROUP_RESULTS_LINE.match(ln) for ln in extra)
    return {"path": gi, "want": want, "have": have, "current": current}


def write_gitignore(folder, rules=None, lines=None):
    """Write the marked block of <runbook>/.gitignore: the folders left out because they are large and the
    `untracked:` patterns (or `lines`, for a copy whose rules come from another folder). Lines outside the block
    are kept; with nothing to list the block is removed, and the file too when nothing else is in it. Returns
    {path, lines, changed}. Uncommitted, like every file cartoagent writes."""
    folder = Path(folder)
    state = gitignore_state(folder, rules)
    want = state["want"] if lines is None else list(lines)
    gi = state["path"]
    if gi.is_symlink():
        raise UserFixableError(f"{gi} is a symbolic link; cartoagent will not write through it. Make it a plain "
                               "file")
    before, have, after = _gitignore_split(gi.read_text(encoding="utf-8")) if gi.is_file() else ([], None, [])
    res = {"path": str(gi), "lines": want, "changed": False}
    if (have is None and not want) or (have is not None and want and have == want):
        return res
    while before and not before[-1].strip():
        before.pop()
    block = [GITIGNORE_BEGIN, *want, GITIGNORE_END] if want else []
    out = before + ([""] if before and block else []) + block + after
    if any(ln.strip() for ln in out):
        gi.write_text("".join(f"{ln}\n" for ln in out), encoding="utf-8")
    elif gi.exists():
        gi.unlink()
    res["changed"] = True
    return res


def _tracked_files(folder, include_transcripts=True, rules=None):
    """(path, path relative to the Runbook) of every tracked file. `rules`: the result of tracking(folder), when
    the caller already has it."""
    folder = Path(folder)
    rules = tracking(folder) if rules is None else rules
    for p in sorted(folder.rglob("*")):
        if p.is_symlink() or not p.is_file() or p.name in _SKIP_NAMES:   # links: never copied, see check()
            continue
        rel = p.relative_to(folder)
        if _never_tracked(rel) or rules.skips(rel):
            continue
        if rel.parts[0] == "transcripts" and not include_transcripts:
            continue
        yield p, rel


def _is_text(p):
    return p.suffix in _TEXT_SUFFIXES or p.name in ("README", "Makefile")


def _draft_findings(files):
    """How many findings the newest export left not re-checked: from the Record of the Draft report (tracked,
    so it is there after a clone; a Draft written by an earlier version has it in the Report's Record), else
    from the pending file in summary/cache/. None when none of them says."""
    def count(pending):
        claims = pending.get("claims") if isinstance(pending.get("claims"), dict) else {}
        n = len(pending.get("report") or [])
        for fs in claims.values():
            fs = fs.get("findings") if isinstance(fs, dict) else fs
            n += len(fs or [])
        return n

    for key in ("draft_record", "record", "pending"):
        try:
            obj = json.loads(files[key].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        if key != "pending":
            params = obj.get("params") if isinstance(obj.get("params"), dict) else {}
            if params.get("draft") is not True or not isinstance(params.get("pending"), dict):
                continue
            obj = params["pending"]
        n = count(obj)
        if n:
            return n
    return None


def _check_summary_page(folder, add):
    """The warnings about the Runbook's page. With summary/claims.yaml the page is the Report,
    summary/results/report.html, written by `cartoagent report export`: one warning when there is none, and one
    when a Draft report (summary/results/report.draft.html) is the newest export. A Runbook in the notebook
    layout without that file has no Report yet: when its summary/ holds a file, one warning says how the Report
    is started (a Runbook just made by `runbook new` gets none; the .gitkeep there does not count). Only a Runbook of the earlier layout (run.sh, or
    a summary notebook that still builds from report.yaml) is told about summary/report.html."""
    from cartoagent.report import shapes
    summ = folder / shapes.SUMMARY_DIR
    if shapes.route(folder) != "report":
        old_spec = shapes.files(folder)["old_spec"].is_file()
        # .gitkeep only keeps the empty folder of a new Runbook: it is no finding
        has_files = summ.is_dir() and any(p.is_file() and p.name != ".gitkeep" for p in summ.iterdir())
        if nblayout.is_notebook_layout(folder) and not old_spec and not (folder / "run.sh").is_file():
            # a Runbook in the notebook layout whose summary/ holds something and no Report: say how the
            # Report is started (never the report.yaml of the earlier layout)
            if has_files:
                name = reach(folder)
                add(Issue("warning", "summary/",
                          f"no Report yet: start it with `cartoagent notebook new --report --runbook {name}`, write "
                          f"the claims in {CLAIMS_FILE}, then run `cartoagent report export --runbook {name}` "
                          "(skill session-report)"))
            return
        if has_files and not (summ / "report.html").is_file():
            # a Runbook of the earlier layout: findings without their Summary page
            add(Issue("warning", "summary/", "no Summary page summary/report.html: write summary/report.yaml and "
                                             "run `cartoagent report build` (skill session-report)"))
        return
    files = shapes.files(folder)
    page, draft = f"{shapes.SUMMARY_DIR}/{shapes.REPORT_HTML}", f"{shapes.SUMMARY_DIR}/{shapes.DRAFT_HTML}"
    if files["draft"].is_file():
        n = _draft_findings(files)
        count = "findings" if n is None else "1 finding" if n == 1 else f"{n} findings"
        kept = "" if files["html"].is_file() else f" There is no Report yet ({page})."
        add(Issue("warning", draft, f"the Report is a draft: {count} not re-checked.{kept} Run `cartoagent report "
                                    f"export --runbook {reach(folder)}` to list them, look at each change, record "
                                    "it with `cartoagent report recheck`, then export again (skill "
                                    "session-report)"))
    elif not files["html"].is_file():
        add(Issue("warning", "summary/", f"no Report {page}: run `cartoagent report export --runbook "
                                         f"{reach(folder)}` (skill session-report)"))
    if files["html"].is_file():
        wrote = _report_written_by(folder)
        export = f"cartoagent report export --runbook {reach(folder)}"
        if wrote is None:
            add(Issue("error", page, "this page has no Record, so nothing shows that cartoagent report export "
                                     f"wrote it. Run: {export}"))
        elif wrote != "export":
            add(Issue("error", page, f"this page was not written by `cartoagent report export` (its Record says: "
                                     f"{wrote}), so no notebook was run or checked for it. Run: {export}"))


def _report_written_by(folder):
    """What wrote the page summary/results/report.html of the Runbook `folder`, read from its Record
    (summary/results/report.report.provenance.json): "export" for `cartoagent report export`, else the command
    the Record names, as text ("a command it does not name" when it names none); None when there is no Record
    that can be read. Whether a Record is one of `report export` is decided in one place,
    `cartoagent.pages.context.report_by_export`, which the Front page asks too."""
    from cartoagent.pages import context
    by_export = context.report_by_export(folder)
    if by_export is None:
        return None
    if by_export:
        return "export"
    try:
        rec = json.loads((Path(folder) / context.REPORT_RECORD_FILE).read_text(encoding="utf-8"))
        argv = [str(a) for a in rec.get("argv") or []]
    except (OSError, ValueError, AttributeError, TypeError):
        argv = []
    words = [a for a in argv if not a.startswith("-")][:3]
    return " ".join(words) if words else "a command it does not name"


def script_figure_lines(found):
    """What is said about the figures of the Report that a script drew, one (where, text) for each script.
    `found`: [(figure file, script)] as `cartoagent.report.export.script_figures` gives them. One figure of a
    script: `where` is the figure and the text that of `export.script_figure_text`; several: `where` is the
    folder of the Report (summary/) and one sentence names the script and the figures."""
    from cartoagent.report import export as E
    by_script = {}
    for file, script in found:
        by_script.setdefault(script, []).append(file)
    out = []
    for script, figs in by_script.items():
        if len(figs) == 1:
            out.append((figs[0], E.script_figure_text(script)))
            continue
        # the file names alone when they tell the figures apart, else their paths
        names = [posixpath.basename(f) for f in figs]
        shown = names if len(set(names)) == len(names) else figs
        out.append(("summary/", f"{len(figs)} figures were drawn by the script {script}, not by a cartoagent "
                            f"command: {', '.join(shown)}. If one of them is a dot plot, crosstab, Sankey, "
                            "composition bar chart or map, draw it with the command instead: cartoagent agents "
                            "figures lists them."))
    return out


def own_scripts(meta):
    """{script path: reason} from `own_scripts:` of runbook.yaml: the scripts of the Runbook that draw a figure
    no cartoagent command draws (a page layout, a test punkst lacks), each with the reason in the user's or the
    agent's words. A script named there is a note in `runbook check`, not a warning on every check."""
    raw = (meta or {}).get("own_scripts") or {}
    if isinstance(raw, list):       # [{script: PATH, why: TEXT}] is read too
        raw = {str(e.get("script")): e.get("why") for e in raw if isinstance(e, dict) and e.get("script")}
    if not isinstance(raw, dict):
        return {}
    return {str(k).strip().lstrip("./"): str(v).strip() for k, v in raw.items() if v and str(v).strip()}


def _check_script_figures(folder, add, meta=None):
    """One warning for each script of the Runbook that drew figures the Report shows (their Records name the
    script), not a cartoagent command; a note when runbook.yaml gives the reason under `own_scripts:`. Nothing
    is said about a figure whose Record cannot be found."""
    from cartoagent.report import export as E
    try:
        pairs = E.script_figures(folder)
    except Exception:   # noqa: BLE001 - a hint never fails a check
        return
    known = own_scripts(meta)
    explained = {}
    for file, script in pairs:
        s = str(script).replace("\\", "/")
        key = next((k for k in known if s == k or s.endswith("/" + k)), None)
        if key is not None:
            explained.setdefault(key, []).append(file)
    rest = [(f, s) for f, s in pairs if not any(f in fs for fs in explained.values())]
    for key, figs in explained.items():
        add(Issue("note", key, f"draws {len(figs)} figure{'' if len(figs) == 1 else 's'} of the Report by its own "
                               f"code; the reason given in runbook.yaml (own_scripts): {known[key]}"))
    for where, text in script_figure_lines(rest):
        add(Issue("warning", where, text + " If no command draws it, give the reason once in runbook.yaml "
                                           "(own_scripts: {<script path>: <reason>}) and this warning becomes a "
                                           "note."))


def check(folder, public=None, include_transcripts=True):
    """Check one runbook folder. `public`: apply the public rules (default: whether it lives in runbooks/)."""
    folder = Path(folder).resolve()
    pub_root = paths.public_runbooks_dir()
    if public is None:
        public = pub_root is not None and folder.parent == pub_root.resolve()
    rep = Report(runbook=folder.name, location="public" if public else (location_of(folder) or "private"))
    add = rep.issues.append

    # -- structure
    _check_summary_page(folder, add)
    try:
        meta = load_meta(folder)
    except UserFixableError as e:
        add(Issue("error", "runbook.yaml", str(e)))
        meta = {}
    _check_prompt(folder, meta, public, add)
    if meta:
        if meta.get("name") != folder.name:
            add(Issue("error", "runbook.yaml", f"name '{meta.get('name')}' differs from the folder name"))
        if not meta.get("title"):
            add(Issue("error", "runbook.yaml", "title is empty"))
        if not _text(meta.get("summary")):
            add(Issue("error" if public else "warning", "runbook.yaml",
                      "summary: is empty: write the answer to the prompt there in two or three sentences; the "
                      "Front page opens with it"))
        if meta.get("status") not in STATUSES:
            add(Issue("warning", "runbook.yaml", f"status should be one of {', '.join(STATUSES)}"))
        entries, probs = dataset_entries(meta)
        _, ctx_probs = context_entries(meta)
        for level, msg in probs + ctx_probs:
            add(Issue(level, "runbook.yaml", msg))
        for alias, e in entries.items():
            _check_alias_paths(alias, e, folder, public, add)
    rules = tracking(folder, meta)
    new_layout = rules.notebook_layout
    for level, msg in rules.problems:
        add(Issue(level, "runbook.yaml", msg))
    if not new_layout and not (folder / "run.sh").is_file():     # the notebooks reproduce a notebook Runbook
        add(Issue("warning", "run.sh", "missing: the runbook cannot be reproduced"))
    from cartoagent import items as itemsmod     # display items not verified: warned, never blocking
    for w in itemsmod.warnings(folder):
        add(Issue("warning", "items/", w))
    if meta or (folder / "names").is_dir():
        _check_names(folder, meta, add)
    _check_tracking(folder, rules, add)
    if new_layout:
        from cartoagent.notebook import move_cache          # a Runbook made before the cache was moved (ADR 0021)
        if move_cache.needs_move(folder):
            add(Issue("note", NBK.CACHE, move_cache.notice(folder, reach(folder))))
        _check_notebooks(folder, public, rules, add)
        _check_notebook_state(folder, add, rules)
        _check_script_figures(folder, add, meta)
        _check_claims_checked(folder, add)
        _check_left_behind(folder, meta, public, add)
    _check_pages(folder, rules, add)
    _check_old_pages(folder, rules, public, add)
    if new_layout:
        _check_claims(folder, public, add)
        _check_numbers_shown(folder, meta, add)

    # -- sizes and content of tracked files
    for p, rel in _tracked_files(folder, include_transcripts=include_transcripts, rules=rules):
        size = p.stat().st_size
        if size > MAX_BYTES:
            add(Issue("error", str(rel), f"{size / 1024 ** 2:.0f} MB is over the 100 MB limit; "
                      + ("write it to the cache/ folder of its unit (never tracked), or list it under untracked: "
                         "in runbook.yaml" if new_layout else "move it to results/ and let run.sh rebuild it")))
        elif size > WARN_BYTES:
            add(Issue("warning", str(rel), f"{size / 1024 ** 2:.0f} MB; "
                      + ("consider a smaller file, or list it under untracked: in runbook.yaml" if new_layout
                         else "consider a smaller Summary file")))
        if new_layout and not public and p.name.endswith(".provenance.json"):
            found = _record_machine_path(p)
            if found:                      # under the public rules the checks below report every one, as errors
                add(Issue("warning", str(rel), f"this Record holds a path of this machine ({found}); a Record "
                                               "kept beside tracked results should hold none. "
                                               + _record_path_advice(p)))
        if public and _is_text(p) and size <= 20 * 1024 ** 2:
            in_transcript = rel.parts[0] == "transcripts"
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                m = _ABS_PATH_RE.search(line)
                if m:
                    add(Issue("warning" if in_transcript else "error", str(rel),
                              f"machine-specific absolute path '{m.group(0)}'", i))
                m = _PRIVATE_REF_RE.search(line)
                if m:
                    add(Issue("warning" if in_transcript else "error", str(rel),
                              f"reference to private work (a personal or group Runbook) '{m.group(0)}'", i))
            if p.name.endswith(".provenance.json"):
                for key, val in _record_local_paths(p):
                    add(Issue("error", str(rel), f"machine-specific absolute path in the Dataset record ({key}: "
                                                 f"{val}); rerun with a Runbook Alias, or remove the output"))
    if public:
        for p in sorted(folder.rglob("*")):
            rel = p.relative_to(folder)
            # a link is judged as a folder of its name: cache -> /somewhere is as untracked as cache/
            if p.is_symlink() and not _never_tracked(rel / "x") and not rules.skips(rel):
                add(Issue("error", str(rel), "a symbolic link: Promotion copies no links (its target may be private); "
                                             "replace it with the file itself"))
    if public and include_transcripts and transcript_files(folder):
        add(Issue("warning", "transcripts", "transcripts will be public: review them for unpublished results"))
    return rep


# ---------------------------------------------------------------- the pages for a web browser, and local links

_ATTR_LINK_RE = re.compile(r"""\b(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_MD_LINK_RE = re.compile(r"""\]\(\s*<?([^)\s>]+)>?(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")
_MD_FENCED_RE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[`~]*\s*$", re.S | re.M)
_MD_CODE_RE = re.compile(r"`[^`\n]*`")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_PAGE_LINKS_NAMED = 3          # missing targets named in one warning; the rest is counted


def _local_target(address):
    """The file part of a link when the link is a local, relative one; else None (an address on the internet, a
    place on the same page, embedded data, a path from the top of the disk)."""
    import html as _html
    from urllib.parse import unquote
    a = _html.unescape(str(address or "")).strip()
    if not a or a.startswith(("#", "/", "\\", "?")) or _SCHEME_RE.match(a) or "{" in a or "$" in a:
        return None
    a = a.split("#", 1)[0].split("?", 1)[0]
    return unquote(a) or None


def _html_links(text):
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in _ATTR_LINK_RE.finditer(text)]


def _markdown_links(text):
    """The addresses of the links and pictures of Markdown text; text shown as code is not looked at."""
    text = _MD_CODE_RE.sub("", _MD_FENCED_RE.sub("", text))
    return [m.group(1) for m in _MD_LINK_RE.finditer(text)] + _html_links(text)


def _notebook_links(path):
    """The addresses of the links in the notes of a notebook and in what its cells show (stored Markdown and
    HTML outputs)."""
    try:
        nb = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []
    for cell in (nb.get("cells") or []) if isinstance(nb, dict) else []:
        if not isinstance(cell, dict):
            continue
        if cell.get("cell_type") == "markdown":
            found += _markdown_links(_joined(cell.get("source")))
        for out in cell.get("outputs") or []:
            data = out.get("data") if isinstance(out, dict) else None
            if not isinstance(data, dict):
                continue
            if "text/markdown" in data:
                found += _markdown_links(_joined(data["text/markdown"]))
            if "text/html" in data:
                found += _html_links(_joined(data["text/html"]))
    return found


def _missing_targets(folder, rel, addresses, known=()):
    """Of the addresses found in the file `rel` of the Runbook, the local ones whose file is not there, as paths
    from the Runbook folder, each once, in the order found. A link that leaves the Runbook is not looked at, and
    neither is one to a file named in `known` (its absence has a warning of its own)."""
    base = (folder / rel).parent
    missing = list(known)
    for address in addresses:
        target = _local_target(address)
        if target is None:
            continue
        full = Path(os.path.normpath(base / target))
        try:
            shown = full.relative_to(folder).as_posix()
        except ValueError:
            continue
        if not full.exists() and shown not in missing:
            missing.append(shown)
    return missing[len(known):]


def _check_pages(folder, rules, add):
    """Two warnings, also under the public rules:

    - a page for a web browser (index.html, prompt.html) that is behind: not, byte for byte, what cartoagent
      would write now. Only for a Runbook that has its Front page; one without gets no pages by itself.
    - a local link whose file is not there, in one of those pages, in the Report page, in a note of a notebook or
      in what a cell of a notebook shows. (In JupyterLab a click on such a link does nothing and says nothing.)

    A link in a notebook that leads to a file of a cache folder is no warning: cache folders hold working files
    and are never tracked or copied, so on a copy that was sent to someone, or on a fresh clone, those files are
    not there until the notebook runs. All such links together are one note (`_cache_links_note`). A link to a
    picture in a unit's previews/ is the same on a fresh clone (previews are copied but not tracked in git): one
    note for all of them (`_previews_links_note`).

    Neither is ever an error, and a failure of the check itself is a warning too."""
    from cartoagent import pages as _pages
    FRONT_PAGE = getattr(_pages, "FRONT_PAGE", "index.html")
    PROMPT_PAGE = getattr(_pages, "PROMPT_PAGE", "prompt.html")
    REPORT_PAGE = getattr(_pages, "REPORT_PAGE", "summary/results/report.html")
    name = reach(folder)        # how a command names this Runbook from the current folder
    index_cmd = f"cartoagent runbook index {name}"
    pages = []
    if (folder / FRONT_PAGE).is_file():
        try:
            from cartoagent.pages import write as pages_write
            pages = list(pages_write.tracked_pages(folder))
            old = getattr(pages_write, "OLD_FILE", None)
            # a file of an earlier version has a warning of its own (_check_old_pages)
            behind = [x for x in pages_write.check(folder) if old is None or x.get("why") != old]
        except Exception as e:   # noqa: BLE001 - the check of the pages never fails the check of the Runbook
            behind = []
            add(Issue("warning", FRONT_PAGE, f"the pages could not be checked ({type(e).__name__}: {e}); to write "
                                             f"them again: {index_cmd}"))
        if behind:
            names = [b["page"] for b in behind]
            more = f" (and {len(names) - _PAGE_LINKS_NAMED} more)" if len(names) > _PAGE_LINKS_NAMED else ""
            count = "this page is behind" if len(names) == 1 else \
                f"{len(names)} pages are behind: {', '.join(names[:_PAGE_LINKS_NAMED])}{more}"
            add(Issue("warning", names[0], f"{count}. A page is behind when a notebook, a claim, a prompt or "
                                           "runbook.yaml changed after the page was written, or when a newer "
                                           "cartoagent writes the page differently, so the page no longer shows "
                                           f"what would be written now. To write the pages again: "
                                           f"{index_cmd}"))
    # a Report that was not exported yet (or a Draft that is gone) has a warning of its own: _check_summary_page
    draft = REPORT_PAGE.replace("report.html", "report.draft.html")
    # a status file of an earlier version is never tracked, so a clone or a promoted copy has none
    known = (REPORT_PAGE, draft) + tuple(x for x in [getattr(_pages, "STATUS_FILE", None)] if x)
    # the review page of `figures review` (review/index.html) is never tracked and is written on demand; the
    # Front page gives the line that writes it beside the link
    known += (nblayout.review_page(folder).relative_to(Path(folder).resolve()).as_posix(),)
    for rel in dict.fromkeys([FRONT_PAGE, PROMPT_PAGE, *pages, REPORT_PAGE, draft]):
        path = folder / rel
        if not path.is_file() or path.stat().st_size > 50 * 1024 ** 2:
            continue
        try:
            found = _html_links(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        _add_missing_links(add, rel, _missing_targets(folder, rel, found, known), "on this page", name, index_cmd)
    if rules.notebook_layout:
        in_cache = {}                           # notebook -> the cache files its links lead to that are not there
        in_previews = {}                        # notebook -> the previews its links lead to that are not there
        for p, rel in _tracked_files(folder, rules=rules):
            if p.suffix == ".ipynb":
                missing = _missing_targets(folder, rel, _notebook_links(p), known)
                shown = [m for m in missing if viewing_only(m)]
                cache = [m for m in missing if _never_tracked(m) and m not in shown]
                if cache:
                    in_cache[rel.as_posix()] = cache
                if shown:
                    in_previews[rel.as_posix()] = shown
                _add_missing_links(add, rel.as_posix(), [m for m in missing if m not in cache and m not in shown],
                                   "in this notebook (in a note, or in what a cell shows)", name, index_cmd)
        if in_cache:
            add(Issue("note", next(iter(in_cache)), _cache_links_note(folder, in_cache, name)))
        if in_previews:
            add(Issue("note", next(iter(in_previews)), _previews_links_note(folder, in_previews, name)))


def _cache_links_note(folder, in_cache, name):
    """The one note about links in notebooks that lead to cache files that are not there. in_cache: {notebook:
    [missing file, ...]}, paths from the Runbook folder. A copy that came without its cache folders (none of
    the folders is there) is told that this is normal; where a cache folder is there and a file of it is not,
    the note names the notebooks that make the files again."""
    n = sum(len(v) for v in in_cache.values())
    k = len(in_cache)
    links = "1 link" if n == 1 else f"{n} links"
    where = "a notebook" if k == 1 else f"{k} notebooks"
    lead = "leads to a cache file" if n == 1 else "lead to cache files"

    def cache_folder(path):
        parts = Path(path).parts
        at = next((i for i, x in enumerate(parts[:-1]) if x in UNTRACKED_DIRS), 0)
        return folder.joinpath(*parts[:at + 1])

    # a unit's cache is a link into <runbook>/cache (ADR 0021): a copy without that folder has the link leading
    # nowhere, or no link at all
    if nblayout.copy_has_no_cache(folder) or \
            not any(cache_folder(m).is_dir() for found in in_cache.values() for m in found):
        return (f"note: this copy came without its cache folders ({links} inside {where} {lead}). That is normal "
                "for a copy that was sent to you: the results and the pages are complete, and cache files are "
                "made again when the notebooks run. Nothing has to be done.")
    short = " ".join(nblayout.short_name(folder, nb) for nb in in_cache)
    return (f"note: {links} inside {where} {lead} that {'is' if n == 1 else 'are'} not there. Cache folders hold "
            "working files that are never tracked or copied; the results and the pages are complete. The files "
            f"are made again when {'the notebook runs' if k == 1 else 'the notebooks run'}: cartoagent notebook "
            f"run {short} --runbook {name}")


def _previews_links_note(folder, in_previews, name):
    """The one note about links in notebooks that lead to pictures in a unit's previews/ that are not there.
    in_previews: {notebook: [missing file, ...]}, paths from the Runbook folder. Previews are copied with the
    Runbook but never tracked in git, so a fresh clone has none until the notebooks run."""
    n = sum(len(v) for v in in_previews.values())
    k = len(in_previews)
    links = "1 link" if n == 1 else f"{n} links"
    where = "a notebook" if k == 1 else f"{k} notebooks"
    lead = "leads to a picture" if n == 1 else "lead to pictures"
    short = " ".join(nblayout.short_name(folder, nb) for nb in in_previews)
    return (f"note: {links} inside {where} {lead} in previews/ that {'is' if n == 1 else 'are'} not there. "
            "previews/ holds small copies of the images the steps made; they are copied with the Runbook but "
            "never tracked in git, so a fresh clone has none. The results and the pages are complete. The "
            f"pictures are made again when {'the notebook runs' if k == 1 else 'the notebooks run'}: cartoagent "
            f"notebook run {short} --runbook {name}")


def _add_missing_links(add, rel, missing, where, name, index_cmd):
    if not missing:
        return
    more = f" (and {len(missing) - _PAGE_LINKS_NAMED} more)" if len(missing) > _PAGE_LINKS_NAMED else ""
    n = "1 link" if len(missing) == 1 else f"{len(missing)} links"
    leads = "leads to a file that is" if len(missing) == 1 else "lead to files that are"
    add(Issue("warning", str(rel), f"{n} {where} {leads} not there: {', '.join(missing[:_PAGE_LINKS_NAMED])}{more}. "
                                   f"A click on such a link opens nothing. If a notebook makes the file, run it "
                                   f"again (`cartoagent notebook status --runbook {name}` shows what is out of "
                                   f"date); if a page is behind, write the pages again: {index_cmd}"))


def _check_alias_paths(alias, e, folder, public, add):
    """Local paths of one Alias entry (dataset_entries): a local-only Alias (`local:` without `public:`, or a `ref:`
    that is a local path) warns in Private Runbooks and is an error under the public rules; with `public:` set,
    `local:` must be relative to the Runbook folder or start with ~ under the public rules."""
    level = "error" if public else "warning"
    ref, local = e.get("ref"), e.get("local")
    if local:
        if not ref:
            add(Issue(level, "runbook.yaml", f"dataset '{alias}' is a local path only (local: {local}); add public: "
                                             "with its CartoStore id or public Catalog URL (the public copy) so the "
                                             "Runbook runs on other machines; a Public Runbook needs it"))
        elif public and _is_absolute(local):
            add(Issue("error", "runbook.yaml", f"dataset '{alias}': local: {local} is an absolute path; a Public "
                                              "Runbook may keep local: only relative to the Runbook folder or as ~/..."))
        if ref and _path_shaped(ref):
            return                                     # reported by dataset_entries
    if ref is None or (e.get("public") and _path_shaped(ref)) or not is_local_ref(ref, folder):
        return
    add(Issue(level, "runbook.yaml", f"dataset '{alias}' is a local path ({ref}); a Public Runbook must name a "
                                     "CartoStore id or a public Catalog URL (keep the path as local: next to "
                                     "public:)"))


def _check_names(folder, meta, add, coverage=True):
    """Names tables: every runbook.yaml `names:` path exists; columns, K and status values; no duplicate K; every K
    of the model covered (when the Catalog can be read)."""
    from cartoagent import names as nmod
    issues, _ = nmod.check_runbook(folder, meta or {}, coverage=coverage)
    for level, path, msg, line in issues:
        add(Issue(level, path, msg, line))


def _check_tracking(folder, rules, add):
    """Notes and warnings about what is left out of tracking: one note per large common group; a warning when
    such a group is already committed (with the command for the user; cartoagent does not run it); a warning
    when the marked .gitignore block of a Runbook kept in a git repository is not up to date."""
    for g, line in zip(rules.left_out, rules.left_out_lines()):
        add(Issue("note", g["results"], line))
        if _git_has_files(folder, g["results"]):
            add(Issue("warning", g["results"],
                      "this folder is committed, and it has grown past the size rule (a file over 10 MB, or more "
                      "than 50 MB in total), so cartoagent now leaves it out. To stop tracking it (the files stay "
                      f"on disk), run yourself: git -C {folder} rm -r --cached -- {g['results'].rstrip('/')}  "
                      f"Or keep it tracked: add '{g['unit']}' under tracked: in runbook.yaml"))
    if rules.untracked:                      # a file named by `untracked:` that git already tracks
        try:
            r = _git(folder, "ls-files", "-z")           # paths relative to the Runbook folder
            listed = [f for f in r.stdout.split("\0") if f] if r.returncode == 0 else []
        except OSError:
            listed = []
        for p in rules.untracked:
            hit = [f for f in listed if _pattern_hits(p, f)]
            if hit:
                shown = ", ".join(hit[:3]) + (f" and {len(hit) - 3} more" if len(hit) > 3 else "")
                add(Issue("warning", "runbook.yaml",
                          f"untracked: '{p}' names {len(hit)} file(s) that are already committed ({shown}). git "
                          "keeps the committed version, and cartoagent no longer commits changes to them. To stop "
                          f"tracking them (the files stay on disk), run yourself: git -C {folder} rm -r --cached "
                          f"--ignore-unmatch -- ':(glob){p}' ':(glob){p}/**'  Then commit the Runbook again"))
    state = gitignore_state(folder, rules)
    if not state["current"] and location_of(folder) != "personal":
        want = ", ".join(state["want"]) or "nothing"
        add(Issue("warning", ".gitignore",
                  f"the block that cartoagent keeps in this file is not up to date (it should list: {want}). "
                  "`cartoagent runbook commit` writes it for a group Runbook and Promotion writes it in the public "
                  f"copy; otherwise put these lines between '{GITIGNORE_BEGIN}' and '{GITIGNORE_END}' yourself, so "
                  "that git leaves the same files out"))


def _git_has_files(folder, rel):
    """Whether git tracks any file under <folder>/<rel> (False when the folder is in no git repository)."""
    try:
        r = _git(folder, "ls-files", "--", rel)
    except OSError:
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def _record_path_advice(path):
    """What to do about a Record that holds a path of this machine, said so that it can be done. A Record of a
    Judgement command (`annotate apply`, `annotate verify`, `names ...`: `notebook.status.JUDGEMENT_COMMANDS`)
    was written by a command typed in a terminal, which no notebook may run, so "run its notebook" would be
    wrong advice for it; the other Records come from steps of notebooks."""
    from cartoagent import record_index
    from cartoagent.notebook import status
    try:
        rec = json.loads(Path(path).read_text(encoding="utf-8"))
        argv = [str(a) for a in rec.get("argv") or []] if isinstance(rec, dict) else []
        key = tuple(record_index._cmd_key(argv))
    except Exception:   # noqa: BLE001 - a Record that cannot be read gets the general advice
        argv, key = [], ()
    if key and any(key[:len(c)] == c for c in status.JUDGEMENT_COMMANDS):
        words = " ".join(key[:2])
        return (f"This one was written by `cartoagent {words}`, a command that is typed in a terminal and not run "
                "by a notebook. Type the same command again in the Workspace folder (the folder that holds "
                "personal/ and groups/); it then stores paths relative to the Runbook. No notebook has to be run "
                "again for this")
    return ("Make the file again by running its notebook (cartoagent notebook run), with the Dataset given by "
            "its Alias")


def _record_machine_path(path):
    """The first path of this machine in a Record (a *.provenance.json file), or None: an absolute path under
    the usual home and scratch folders anywhere in the file, or any absolute path in a Dataset record."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = _ABS_PATH_RE.search(text)
    if m:
        return m.group(0)
    local = _record_local_paths(path)
    return f"{local[0][0]}: {local[0][1]}" if local else None


_WIDGET_PREFIX = "application/vnd.jupyter.widget-"


def _joined(value):
    return "".join(value) if isinstance(value, list) else value if isinstance(value, str) else ""


def _output_texts(out):
    """The texts stored in one notebook output (stream text, text/* and JSON data, an error's message)."""
    if out.get("output_type") == "stream":
        yield _joined(out.get("text"))
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    for kind, value in data.items():
        if kind.startswith("text/"):
            yield _joined(value)
        elif kind.endswith("json") and not kind.startswith(_WIDGET_PREFIX):
            yield json.dumps(value, ensure_ascii=False)
    if out.get("output_type") == "error":
        yield str(out.get("evalue") or "")
        yield _joined(out.get("traceback"))


def _stores_image(out):
    """'image' when an output stores an image of its own (running the notebook again removes it while
    embed_images is off, as runner.clean_outputs does), 'inline' when an image is written into its HTML or
    Markdown text (a rerun keeps that: the cell has to change), else None."""
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    if any(kind.startswith("image/") for kind in data):
        return "image"
    if any("data:image/" in _joined(v) for k, v in data.items() if k in ("text/html", "text/markdown")):
        return "inline"
    return None


# the first sentence of the note `cartoagent notebook new` writes (commands/_notebook/new.py, NOTE; a test
# holds the two together): a notebook that still has it was handed over with its note unwritten
STARTER_SENTENCE = "Say here what this notebook is for."


def _cells_text(indexes):
    shown = ", ".join(str(i) for i in indexes[:5]) + (", ..." if len(indexes) > 5 else "")
    return ("cell " if len(indexes) == 1 else "cells ") + shown


def _check_notebooks(folder, public, rules, add):
    """What the tracked notebooks of a Runbook in the notebook layout store (plan: `runbook check` gains). Errors:
    one output over 100 kB or all outputs over 1 MB; an image stored although embed_images is off; a widget
    output, an output marked transient, a stored stderr stream or metadata.widgets (all that
    runner.clean_outputs removes when the notebook is run). Absolute paths in outputs or code: error under the public
    rules, warning otherwise (outputs only). Two step cells with the same text: warning. Cells are named by their
    position in the notebook, counted from 0, as `cartoagent notebook run --cells` counts them."""
    from cartoagent.notebook import hashing, parse, runner     # runner: the one output rule (clean_outputs)
    for path in nblayout.notebooks(folder):
        rel = path.relative_to(folder)
        if _never_tracked(rel) or rules.skips(rel):
            continue
        where = rel.as_posix()
        short = nblayout.short_name(folder, where)          # the name a command takes: 01-regions
        # never "clear the outputs": a notebook of a Runbook keeps the outputs of its run (_check_notebook_state)
        fix = f"run it again (cartoagent notebook run {short}{option(folder)})"
        try:
            nb = parse.read(path)
        except ValueError as e:
            add(Issue("error", where, str(e).split(": ", 1)[-1]))
            continue
        decl = parse.declaration(nb)
        embed = bool(decl.embed_images) if decl.ok else False
        starters = [i for i, cell in enumerate(nb["cells"]) if cell.get("cell_type") != "code"
                    and STARTER_SENTENCE in " ".join(_joined(cell.get("source")).split())]
        if starters:
            add(Issue("warning", where,
                      f"{_cells_text(starters)}: the note still holds the text that `cartoagent notebook new` "
                      f"puts there (\"{STARTER_SENTENCE} ...\"). Replace it with one or two sentences that say "
                      "what this notebook does"))
        total, big, images, widgets, stderr, paths, code_paths, inline, transient = 0, [], [], [], [], [], [], [], []
        first_path = first_code_path = None
        for i, cell in enumerate(nb["cells"]):
            if cell.get("cell_type") != "code":
                continue
            if public:
                m = _ABS_PATH_RE.search(hashing.source_text(cell))
                if m:
                    code_paths.append(i)
                    first_code_path = first_code_path or m.group(0)
            outputs = [o for o in cell.get("outputs") or [] if isinstance(o, dict)]
            for out in outputs:
                size = len(json.dumps(out, ensure_ascii=False).encode("utf-8"))
                total += size
                stored = _stores_image(out)
                if size > NB_OUTPUT_BYTES:
                    big.append((i, size, embed and stored == "image"))
                data = out.get("data") if isinstance(out.get("data"), dict) else {}
                if stored == "image":
                    images.append(i)
                elif stored == "inline":
                    inline.append(i)
                if (out.get("metadata") or {}).get(runner.TRANSIENT_KEY) == runner.TRANSIENT_VALUE:
                    transient.append(i)
                if any(kind.startswith(_WIDGET_PREFIX) for kind in data):
                    widgets.append(i)
                if out.get("output_type") == "stream" and out.get("name") == "stderr":
                    stderr.append(i)
                for text in _output_texts(out):
                    m = _ABS_PATH_RE.search(text)
                    if m:
                        paths.append(i)
                        first_path = first_path or m.group(0)
                        break
        uniq = lambda xs: list(dict.fromkeys(xs))     # noqa: E731
        for i, size, kept_image in big:
            how = ("It holds an image that embed_images=True keeps in the file: store a smaller image, or turn "
                   "embed_images off and show the image by link (nb.show)" if kept_image else
                   "Show a file by link (nb.show) and a table by its first rows (nb.table) instead of printing it "
                   "whole")
            add(Issue("error", where, f"cell {i}: one stored output is {size / 1000:.0f} kB, over the 100 kB limit "
                                      f"for a notebook file. {how}; then {fix}"))
        if total > NB_OUTPUTS_BYTES:
            add(Issue("error", where, f"the stored outputs are {total / 1000 ** 2:.1f} MB together, over the 1 MB "
                                      f"limit for a notebook file. Show files by link (nb.show); then {fix}"))
        if images and not embed:
            add(Issue("error", where, f"{_cells_text(uniq(images))}: an image is stored inside the notebook, but "
                                      "embed_images is off (images are shown by link, so the file stays small "
                                      f"and does not change on every run). Show it with nb.show; then {fix}. To "
                                      "store images on purpose, set embed_images=True in notebook(...)"))
        if inline and not embed:             # running again keeps this one: the cell itself has to change
            add(Issue("error", where, f"{_cells_text(uniq(inline))}: an image is written into the text (HTML or "
                                      "Markdown) that the cell shows, so it is stored inside the notebook, but "
                                      "embed_images is off. Running the notebook again does not remove it: change "
                                      "the cell to show the image file by link (nb.show), then run it again "
                                      f"(cartoagent notebook run {short})"))
        if transient:
            add(Issue("error", where, f"{_cells_text(uniq(transient))}: an output that is shown only while the "
                                      f"cell runs (marked transient) is stored in the notebook; it is never kept "
                                      f"in the file: {fix}"))
        if widgets:
            add(Issue("error", where, f"{_cells_text(uniq(widgets))}: a map (widget) output is stored in the "
                                      f"notebook; it is never kept in the file: {fix}"))
        if stderr:
            add(Issue("error", where, f"{_cells_text(uniq(stderr))}: text that a step printed while running "
                                      "(stderr) is stored in the notebook; it belongs in cache/logs/ and changes "
                                      f"on every run: {fix}"))
        meta = nb.get("metadata") if isinstance(nb.get("metadata"), dict) else {}
        if "widgets" in meta:
            add(Issue("error", where, "the notebook file stores the state of its maps (metadata.widgets); it is "
                                      f"never kept in the file: {fix}"))
        if paths:
            add(Issue("error" if public else "warning", where,
                      f"{_cells_text(uniq(paths))}: a stored output holds a path of this machine "
                      f"('{first_path}'). Running the notebook again prints it again: change the cell so that it "
                      "does not print the path (a path relative to the unit folder is fine), then run it again "
                      f"(cartoagent notebook run {short}{option(folder)})"))
        if code_paths:
            add(Issue("error", where, f"{_cells_text(uniq(code_paths))}: the code holds a path of this machine "
                                      f"('{first_code_path}'); write paths relative to the unit folder"))
        try:
            rows = hashing.cells(nb)
        except (ValueError, SyntaxError, TypeError):
            rows = []
        same = {}
        for r in rows:
            if r.get("kind") == "step" and r.get("records"):
                same.setdefault(r["cell_sha256"], []).append(r["index"])
        for indexes in same.values():
            if len(indexes) > 1:
                add(Issue("warning", where, f"{_cells_text(indexes)} are step cells with the same text: they "
                                            "share their entries in the run file, so their state cannot be told "
                                            "apart. Make them differ, for example by their out= value"))


def without_outputs(folder, rows=None, skip=()):
    """[(notebook, state)] for each notebook of the Runbook at `folder` whose file is without the outputs of a
    run of the whole notebook, in the order given. This is the one rule (`cartoagent.notebook.stored.lacking`)
    that notebook status, runbook check, report export and the Front page share: the notebook was never run, a
    code cell has no number, a cell that shows something holds no output, or the last run did not store its
    outputs (--no-save). It holds for every notebook, also one that nothing reads (exploration).

    rows: the notebooks to look at, as rows of status.judge or as paths relative to the Runbook (default: every
    notebook of the Runbook). Not listed: a notebook named in `skip`, and one whose file cannot be read (another
    check says that). A notebook that was run as a whole, holds every output and was edited afterwards is not
    listed either: it is out of date, which is another finding."""
    from cartoagent.notebook import stored
    folder = Path(folder)
    if rows is None:
        rows = [nblayout.rel_to_root(folder, p) for p in nblayout.notebooks(folder)]
    out = []
    for row in rows:
        rel = row["notebook"] if isinstance(row, dict) else str(row)
        if rel in skip:
            continue
        try:
            st = stored.state(folder / rel)
        except (OSError, ValueError, SyntaxError, TypeError, KeyError):
            continue
        if stored.lacking(st):
            out.append((rel, st))
    return out


def run_elsewhere(folder, rows=None):
    """[(notebook, name of the other Runbook)] for each notebook of the Runbook at `folder` whose run record
    says that its last run of the whole notebook was made in another Runbook: the notebook, its record and its
    results were copied here, so nothing shows that they were made here. The name is the `name:` of
    runbook.yaml, which a run of the whole notebook writes into the record (`notebook.runfile.runbook_name`,
    `made_in`). A record written before the name was kept names no Runbook and is never listed. `notebook
    status`, `runbook check` and `notebook run --out-of-date` share this rule.

    rows: the notebooks to look at, as rows of status.judge or as paths relative to the Runbook (default:
    every notebook of the Runbook)."""
    from cartoagent.notebook import runfile
    folder = Path(folder)
    own = runfile.runbook_name(folder)
    if rows is None:
        rows = [nblayout.rel_to_root(folder, p) for p in nblayout.notebooks(folder)]
    out = []
    for row in rows:
        rel = row["notebook"] if isinstance(row, dict) else str(row)
        other = runfile.made_in(runfile.load(folder / rel))
        if other is not None and other != own:
            out.append((rel, other))
    return out


def run_elsewhere_sentence(folder, other):
    """What is said about a notebook whose run record names the Runbook `other`, with the one command."""
    return (f"this notebook was run in another Runbook ({other}), so its outputs were not made here. "
            f"Run: {run_without_outputs(folder)}")


def claims_checked_elsewhere(folder):
    """{name of the other Runbook: [claim ids]} for the claims whose newest re-check in
    summary/claims.checked.json was recorded in another Runbook (`report recheck` writes the name of the
    Runbook into each entry). Empty when the file is not there or cannot be read (another check says that),
    and for entries written before the name was kept."""
    from cartoagent.notebook import runfile
    from cartoagent.report import shapes
    folder = Path(folder)
    try:
        obj = json.loads(shapes.files(folder)["checked"].read_text(encoding="utf-8"))
        claims = obj.get("claims") if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return {}
    own, out = runfile.runbook_name(folder), {}
    for cid, c in (claims.items() if isinstance(claims, dict) else []):
        checks = c.get("checks") if isinstance(c, dict) else None
        last = checks[-1] if isinstance(checks, list) and checks else None
        other = last.get("runbook") if isinstance(last, dict) else None
        if isinstance(other, str) and other and other != own:
            out.setdefault(other, []).append(str(cid))
    return out


def _check_claims_checked(folder, add):
    """One error for each other Runbook that the re-checks of the claims were recorded in: the file was copied
    here with the claims, so nobody read the claims against the results of this Runbook."""
    from cartoagent.report import shapes
    where = f"{shapes.SUMMARY_DIR}/{shapes.CHECKED_FILE}"
    for other, ids in claims_checked_elsewhere(folder).items():
        add(Issue("error", where,
                  f"the claims were checked in another Runbook ({other}), so nobody has read them against the "
                  f"results of this one: {', '.join(ids)}. Delete {where}, then run: cartoagent report export"
                  f"{option(folder)} (it writes a Draft that lists every claim to read again here)"))


def _check_left_behind(folder, meta, public, add):
    """Two things a hand-over tends to forget. A warning for each `.ipynb_checkpoints` folder (JupyterLab
    leaves old copies of notebooks there; cache/, backups/, review/ and previews/ are not looked into). A note
    when the Runbook has
    notebooks and transcripts/ holds no Transcript; not for a public Runbook or a promoted one, whose
    Transcripts may have been left out on purpose."""
    for base, dirs, _ in os.walk(folder):
        if ".ipynb_checkpoints" in dirs:
            rel = (Path(base) / ".ipynb_checkpoints").relative_to(folder).as_posix()
            add(Issue("warning", rel + "/", "left by JupyterLab; delete the folder (it holds old copies of "
                                            "notebooks that nothing reads)"))
        dirs[:] = sorted(d for d in dirs if d not in UNTRACKED_DIRS and d != ".git"
                         and not viewing_only(Path(base, d).relative_to(folder)))
    if public or (meta or {}).get("promoted") or transcript_files(folder) or not nblayout.notebooks(folder):
        return
    name = reach(folder)
    add(Issue("note", "transcripts/",
              "no Transcript was saved; to keep the record of this session, in Claude Code run: cartoagent "
              f"runbook transcript {name}  In another coding agent, export the conversation to a local file "
              f"with that agent's own command, then run: cartoagent runbook transcript {name} --session FILE"))


RUN_WITHOUT_OUTPUTS = "cartoagent notebook run --out-of-date --all"


def run_without_outputs(folder):
    """The one command that runs every notebook `without_outputs` lists (and every out-of-date required
    notebook), with the `--runbook` that reaches this Runbook: what every message about them gives."""
    return RUN_WITHOUT_OUTPUTS + option(folder)


NEVER_RUN_WORDS = "never run as a whole"


def _check_notebook_state(folder, add, rules=None):
    """The state of the notebooks (ADR 0015). Judged from the files on disk (cartoagent.notebook.status and
    cartoagent.notebook.stored); nothing is run.

    One error for every tracked notebook whose file does not hold the outputs of its run (`without_outputs`):
    never run, cells with no stored output, or a last run that did not store them. Also for a notebook that
    nothing reads. Private and public rules alike, so `runbook commit` and `runbook promote` refuse.
    One error for every tracked notebook whose run record names another Runbook (`run_elsewhere`): it was
    copied here with its outputs.
    One warning for a required notebook (something reads what it makes, or it is an Item notebook or the Report
    notebook) that is not clean: out of date, fails to run, reads or writes something it does not declare, or
    breaks a layout rule. A notebook that got the error for never having been run gets no warning, and no
    notebook that was never run is called "edited"."""
    from cartoagent import notebook as nbk
    from cartoagent.notebook import status, stored
    state = status.judge(folder)
    broken = {r["notebook"]: r["rule"] for r in reversed(state["rules"])}
    tracked = {r["notebook"] for r in state["notebooks"]
               if not (rules is not None and (_never_tracked(Path(r["notebook"])) or rules.skips(r["notebook"])))}
    said, never_run = set(), set()
    for rel, st in without_outputs(folder, state["notebooks"]):
        if st["never_run"]:
            never_run.add(rel)
        if rel in tracked:
            add(Issue("error", rel, stored.sentence(st, nblayout.short_name(folder, rel), reach(folder))))
            said.add(rel)
    for rel, other in run_elsewhere(folder, state["notebooks"]):
        if rel in tracked and rel not in said:           # one error for a notebook: the outputs come first
            add(Issue("error", rel, run_elsewhere_sentence(folder, other)))
    for row in state["notebooks"]:
        details = {y.get("detail") for y in row["why"]}
        if "never_run" in details:              # no run file at all: nothing was "edited since"
            never_run.add(row["notebook"])
        if row["notebook"] in never_run and row["notebook"] in said:        # said above, as an error
            continue
        cats = row["categories"]
        counts = not row["exploration"] and (row["out_of_date"] or "fails" in cats or "undeclared" in cats)
        if not counts and not (row["notebook"] in broken and "undeclared" in cats):
            continue
        if row["notebook"] in never_run:
            what = [NEVER_RUN_WORDS] + [nbk.CATEGORIES[c] for c in cats if c not in ("up-to-date", "edited")]
        else:
            what = [nbk.CATEGORIES[c] for c in cats if c != "up-to-date"]
        if row.get("run_clean") is False and "edited" not in cats:
            what.append("its results come from cells run one at a time, not from a run of the whole notebook")
        if "needs-not-ready" in details:
            what.append("a file it needs is not ready")
        if row["notebook"] in broken:
            what.append(f"breaks the layout rule {broken[row['notebook']]}")
        if row["out_of_date"]:
            fix = (f"see `cartoagent notebook status --runbook {reach(folder)}`, then run it "
                   f"(cartoagent notebook run {nblayout.short_name(folder, row['notebook'])} "
                   f"--runbook {reach(folder)})")
        else:                                   # running it again does not help: the notebook itself needs a change
            fix = f"see `cartoagent notebook status --runbook {reach(folder)}` for what to change"
        add(Issue("warning", row["notebook"], "not clean: " + "; ".join(dict.fromkeys(what)) + ". The results "
                                              "and the notebook may not agree: " + fix))


# ---------------------------------------------------------------- promotion

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _repo_of(loc):
    """The git repository that tracks a tier's Runbooks: the group clone, or None for personal."""
    g = group_of(loc)
    return paths.group_repo(g) if g else None


def local_aliases(meta):
    """{alias: {local, public}} of the Aliases with a `local:` path (dataset_entries)."""
    entries, _ = dataset_entries(meta)
    return {a: {"local": e["local"], "public": e["ref"]} for a, e in entries.items() if e.get("local")}


_RECORD_PATH_KEYS = ("run_root", "catalog", "sample_catalog", "fic_files")


def _dataset_records(obj):
    """Every Dataset record (Dataset.provenance_record: a dict with `input_kind`) inside a provenance JSON."""
    if isinstance(obj, dict):
        if "input_kind" in obj:
            yield obj
        for v in obj.values():
            yield from _dataset_records(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _dataset_records(v)


def _record_local_paths(path):
    """[(key, value)] of absolute local paths (any mount: /Volumes, /mnt, /data, C:\\ ...) in the Dataset records
    of a provenance file: run_root, catalog, sample_catalog, fic_files. _ABS_PATH_RE knows only the usual home
    and scratch roots."""
    try:
        rec = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for d in _dataset_records(rec):
        for k in _RECORD_PATH_KEYS:
            vals = d.get(k)
            for v in (vals if isinstance(vals, list) else [vals]):
                if isinstance(v, str) and not is_remote_ref(v) and (v.startswith(("/", "~"))
                                                                    or re.match(r"^[A-Za-z]:[\\/]", v)):
                    out.append((k, v))
    return out


def _routes(obj):
    """Every `route` value and every entry of a `routes` list inside a provenance record (nested dicts and lists;
    a draw that mixes Routes records route None and routes [...])."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "route" and isinstance(v, str):
                yield v
            elif k == "routes" and isinstance(v, list):
                yield from (x for x in v if isinstance(x, str))
            else:
                yield from _routes(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _routes(v)


def fic_route_outputs(folder):
    """Outputs of a Runbook made through the fic Route (local FICTURE2 output, ADR 0010): the relative paths of the
    *.provenance.json files under results/ and summary/ (and, in the notebook layout, under common/*/results/ and
    items/*/results/; summary/results/ is under summary/) whose inputs record route 'fic' or a local Access mode
    with fic files read. A rerun on the public Catalog (`--source pmtiles`) may give slightly different numbers."""
    folder = Path(folder)
    out = []
    dirs = [folder / "summary", folder / "results"]
    for kind in ("common", "items"):
        if (folder / kind).is_dir():
            dirs += sorted(p / "results" for p in (folder / kind).iterdir() if p.is_dir())
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.provenance.json")):
            if {NBK.CACHE, NBK.PREVIEWS} & set(p.relative_to(d).parts):   # summary/cache, previews: not results
                continue
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            inputs = rec.get("inputs") if isinstance(rec, dict) else rec
            if "fic" in set(_routes(inputs)) or any(d.get("fic_files") for d in _dataset_records(inputs)):
                out.append(str(p.relative_to(folder)))
    return out


def promote(name, transcripts, remove_private=False, dry_run=False, today=None, location=PRIVATE):
    """Copy a personal or group Runbook into runbooks/<name> of the checkout (uncommitted). Returns a dict.

    transcripts: True/False (the caller must have asked the user). remove_private: after copying, remove the private
    copy (`git rm` in a group repository, uncommitted) and move its results/ into the public folder (results/ stays
    untracked there too).
    """
    loc, src = find(name, location if location != "public" else PRIVATE)
    dest_root = paths.public_runbooks_dir()
    if dest_root is None:
        raise UserFixableError("no cartoagent checkout found; set CARTOAGENT_HOME")
    dest = dest_root / name
    if dest.exists():
        raise UserFixableError(f"{dest} already exists; remove it or pick another name")
    rep = check(src, public=True, include_transcripts=transcripts)
    if rep.errors:
        raise UserFixableError("the runbook fails the public checks:\n  " +
                               "\n  ".join(str(i) for i in rep.errors))
    rules = tracking(src)
    files = [rel for _, rel in _tracked_files(src, include_transcripts=transcripts, rules=rules)]
    repo = _repo_of(loc)
    if remove_private and not transcripts and transcript_files(src):
        raise UserFixableError("--remove-private with --no-transcripts would delete this Runbook's transcripts, "
                               "which are not copied to the public folder: keep the private copy (leave out "
                               "--remove-private), or promote with --transcripts")
    result = {"runbook": name, "from": str(src), "from_location": loc, "to": str(dest), "transcripts": transcripts,
              "files": [str(f) for f in files], "warnings": [str(i) for i in rep.warnings],
              "removed_private": False, "removed_how": None, "dry_run": dry_run}
    # Large common groups are not copied: one line each (also among the warnings, which the command prints).
    result["left_out"] = rules.left_out_lines()
    result["warnings"] += result["left_out"]
    # Aliases with local: (check() made sure each has public:): elsewhere run.sh falls back to the public copy,
    # whose PMTiles route can give slightly different numbers than the fic Route on the local Run directory.
    from cartoagent import items as itemsmod
    result["items"] = itemsmod.status_rows(src)
    result["local_aliases"] = local_aliases(load_meta(src))
    result["fic_route_outputs"] = fic_route_outputs(src)
    if result["local_aliases"]:
        result["warnings"].append(
            "warning: runbook.yaml: Alias(es) " + ", ".join(result["local_aliases"]) + " use a local Run directory "
            "here and their public: Catalog on other machines; say in the Report which results are local-only "
            "(made from the FICTURE2 output; `--source pmtiles` reproduces the public numbers)"
            + (f"; made from the FICTURE2 output: {', '.join(result['fic_route_outputs'])}"
               if result["fic_route_outputs"] else ""))
    if dry_run:
        return result
    for rel in files:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, dest / rel)
    if not transcripts:
        (dest / "transcripts").mkdir(exist_ok=True)
    meta = load_meta(dest)
    meta["promoted"] = {"date": today or _dt.date.today().isoformat(), "transcripts": bool(transcripts),
                        "from": loc.split(":")[0],
                        "private_commit": (_git(repo, "rev-parse", "--short", "HEAD").stdout.strip() or None)
                        if repo and (repo / ".git").exists() else None}
    write_meta(dest, meta)
    # the same files stay out of git in the public copy (the large groups are judged from the private folder:
    # their results are not copied, so the copy alone would not show them)
    write_gitignore(dest, lines=rules.gitignore_lines())
    # the pages are written again in the copy: what was left out is then named there as a plain path, not as a
    # link to a file the copy does not hold
    write_pages(dest)
    if remove_private:
        if (src / "results").is_dir():   # keep the outputs (untracked in the public repo too) before removing
            shutil.copytree(src / "results", dest / "results")
        for p in sorted(src.rglob("*")):  # ... and what tracking left out: large groups, `untracked:` files
            rel = p.relative_to(src)
            if p.is_symlink() or not p.is_file() or _never_tracked(rel) or not rules.skips(rel):
                continue
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest / rel)
        how = "deleted (a personal Runbook: no copy is left)"
        if repo and (repo / ".git").exists():
            r = _git(repo, "rm", "-r", "-q", "--ignore-unmatch", f"runbooks/{name}")
            if r.returncode != 0:
                raise UserFixableError(f"git rm in the group repository failed: {r.stderr.strip()}")
            how = f"removed with `git rm` in {repo} (uncommitted; `git -C {repo} restore --staged --worktree " \
                  f"runbooks/{name}` undoes it while uncommitted)"
        if src.exists():
            shutil.rmtree(src)
        result["removed_private"] = True
        result["removed_how"] = how
    return result


def share(name, group, dry_run=False):
    """Move a personal Runbook into a group repository (uncommitted there). Returns a dict."""
    loc, src = find(name, "personal")
    target = choose_location(group=group if group is not None else "")
    dest = roots()[target] / name
    if dest.exists():
        raise UserFixableError(f"{dest} already exists")
    rep = check(src)
    res = {"runbook": name, "from": str(src), "to": str(dest), "group": group_of(target),
           "errors": [str(i) for i in rep.errors], "dry_run": dry_run}
    if rep.errors:
        raise UserFixableError("fix these before sharing:\n  " + "\n  ".join(res["errors"]))
    if not dry_run:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        write_pages(dest)
    return res


def commit(name, message=None, dry_run=False, location="group"):
    """Commit a group Runbook's tracked files (and the group's .gitignore when it changed) in its group repository,
    locally: cartoagent never pushes (the result carries the `git push` command for the user). Only ever called
    when the user asked for it. results/ and cache/ are never
    committed: the clone's .gitignore gets cartoagent's ignore lines first, and the pathspec excludes them too.
    The same holds for what `tracking` leaves out (backups/, large common groups, `untracked:`): the Runbook's own
    .gitignore block is written first, and one line is printed per large group (also in the result, `left_out`)."""
    from cartoagent.commands.repo import ensure_gitignore, push_command
    loc, folder = find(name, location)
    if not loc.startswith("group:"):
        raise UserFixableError(f"'{name}' is a {loc} Runbook: only group Runbooks are committed by cartoagent")
    repo = _repo_of(loc)
    top = _git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    if not top or Path(top).resolve() != repo.resolve():
        raise UserFixableError(f"{repo} is not a git repository of its own: clone it yourself into this Workspace's groups/ (cartoagent does not contact GitHub): `git clone https://github.com/<org>/<repository>.git groups/<repository>`")
    if not dry_run:
        write_pages(folder)                  # before the files are added, so the commit holds the pages of now
    rep = check(folder)
    if rep.errors:
        raise UserFixableError("the runbook fails its checks, so it is not committed:\n  " +
                               "\n  ".join(str(i) for i in rep.errors))
    rules = tracking(folder)
    if not dry_run:
        ensure_gitignore(repo)
        write_gitignore(folder, rules)       # the large groups and the `untracked:` patterns of this Runbook
    pathspec = [f"runbooks/{name}"]
    if _git(repo, "status", "--porcelain", "--", ".gitignore").stdout.strip():
        pathspec.append(".gitignore")
    base = f"runbooks/{name}"
    exclude = [f":(exclude){base}/{d}" for d in sorted(UNTRACKED_TOP)]
    exclude += [f":(exclude,glob){base}/**/{d}/**" for d in UNTRACKED_DIRS]
    exclude.append(f":(exclude,glob){base}/**/{NBK.CACHE}")      # the link a unit has to its cache folder
    for unit in ("common/*", "items/*", "summary"):              # the previews of each unit
        exclude += [f":(exclude,glob){base}/{unit}/{NBK.PREVIEWS}", f":(exclude,glob){base}/{unit}/{NBK.PREVIEWS}/**"]
    exclude += [f":(exclude){base}/{g['results'].rstrip('/')}" for g in rules.left_out]
    for p in rules.untracked:                # a pattern names a file, or a folder and everything below it
        p = p.removesuffix("/**").replace("[", "\\[")
        exclude += [f":(exclude,glob){base}/{p}", f":(exclude,glob){base}/{p}/**"]
    changes = [x for x in _git(repo, "status", "--porcelain", "--untracked-files=all", "--", *pathspec, *exclude)
               .stdout.splitlines() if x.strip()]
    # a left-out folder the user took out of git (`git rm -r --cached`): the removal is a change to commit
    gone = _git(repo, "diff", "--cached", "--name-only", "--diff-filter=D", "--", base).stdout.splitlines()
    changes += [f"D  {f}" for f in gone if f.strip() and not any(c[3:] == f for c in changes)]
    msg = message or f"{name}: update"
    res = {"runbook": name, "group": group_of(loc), "repo": str(repo), "changes": changes, "message": msg,
           "commit": None, "push_command": None, "dry_run": dry_run, "left_out": rules.left_out_lines()}
    from cartoagent import cli
    for line in res["left_out"]:             # one line per large group that is not committed
        cli.echo(line)
    if dry_run:
        res["push_command"] = push_command(repo)
        return res
    # Files of this Runbook taken out of git but kept on disk (`git rm --cached`) leave git only when the index
    # is committed as it is. With other changes staged, a commit limited to this Runbook would put them back.
    kept = [f for f in gone if f.strip() and (repo / f).is_file()]
    staged_elsewhere = [f for f in _git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0")
                        if f and not f.startswith(f"{base}/") and f not in pathspec]
    if kept and staged_elsewhere:
        raise UserFixableError(
            "other changes are staged in this repository (" + ", ".join(staged_elsewhere[:5])
            + (", ..." if len(staged_elsewhere) > 5 else "") + f"), and {len(kept)} file(s) of this Runbook were "
            "taken out of git but kept on disk. git cannot commit that apart from the other staged changes. "
            f"Commit the other changes first, or unstage them (git -C {repo} restore --staged -- <file>), then "
            "run this command again. Nothing was committed")
    if changes:
        # the two .gitignore files (ensured above) keep results/, cache, review/, previews/ and what this Runbook
        # leaves out from being added. `git add` refuses an exclude that names an ignored path, so it gets none; a
        # never-tracked file the .gitignore files do not name (an older group .gitignore, backups/,
        # .ipynb_checkpoints/) is taken out of the index again.
        r = _git(repo, "add", "-A", "--", *pathspec)
        if r.returncode != 0:
            raise UserFixableError(f"git add failed: {r.stderr.strip()}")
        staged = _git(repo, "diff", "--cached", "--name-only", "--diff-filter=A", "-z", "--", base).stdout
        unwanted = [f for f in staged.split("\0") if f.startswith(f"{base}/")
                    and (_never_tracked(f[len(base) + 1:]) or rules.skips(f[len(base) + 1:]))]
        for i in range(0, len(unwanted), 200):
            r = _git(repo, "rm", "-q", "--cached", "--", *unwanted[i:i + 200])
            if r.returncode != 0:
                raise UserFixableError(f"git rm --cached failed: {r.stderr.strip()}")
        # When nothing else is staged in the repository, the index is committed as it is, so that a folder the
        # user took out of git (`git rm -r --cached`, the files kept on disk) leaves git with this commit. A
        # commit limited to paths would put such files back. With other staged changes, only the paths.
        others = [f for f in _git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0")
                  if f and not f.startswith(f"{base}/") and f not in pathspec]
        r = _git(repo, "commit", "-q", "-m", msg, *(["--", *pathspec] if others else []))
        if r.returncode == 0:
            bad = []
            for line in _git(repo, "show", "--name-status", "--format=", "HEAD").stdout.splitlines():
                status, _, f = line.partition("\t")
                f = f.split("\t")[-1]        # a rename: the new path
                if status.startswith("D") or not f.startswith(f"{base}/"):   # a removal from git is always fine
                    continue
                rel = Path(f[len(base) + 1:])
                if _never_tracked(rel) or rules.skips(rel):
                    bad.append(f)
            if bad:                          # belt and braces: never leave untracked outputs in a commit
                _git(repo, "reset", "-q", "--soft", "HEAD~1")
                grown = [g for g in rules.left_out if any(f.startswith(f"{base}/{g['results']}") for f in bad)]
                hint = "".join(
                    f"\n  {g['results']} was committed before it grew past the size rule. To stop tracking it (the "
                    f"files stay on disk), run yourself: git -C {repo} rm -r --cached -- "
                    f"{base}/{g['results'].rstrip('/')}  Then run this command again. Or keep it tracked: add "
                    f"'{g['unit']}' under tracked: in runbook.yaml" for g in grown)
                raise UserFixableError("refused: the commit would include untracked outputs: " + ", ".join(bad[:5])
                                       + hint)
        if r.returncode != 0:
            raise UserFixableError(f"git commit failed: {(r.stderr or r.stdout).strip()}")
        res["commit"] = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    res["push_command"] = push_command(repo)
    return res


# ---------------------------------------------------------------- transcripts

def claude_project_dir(cwd=None):
    """~/.claude/projects/<cwd with / and . replaced by ->: where Claude Code keeps this directory's sessions."""
    cwd = str(Path(cwd or os.getcwd()).resolve())
    return Path.home() / ".claude" / "projects" / re.sub(r"[/.]", "-", cwd)


def latest_session(cwd=None):
    d = claude_project_dir(cwd)
    sessions = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if not sessions:
        raise UserFixableError(f"no Claude Code sessions found in {d}; pass --session FILE (a Claude Code session "
                               "file, or the conversation exported with another coding agent's own command)")
    return sessions[-1]


def transcript_files(folder):
    """The Transcripts of a Runbook folder: the Markdown written from Claude Code sessions and the exports of
    other coding agents kept as they are (`*.export.<ext>`)."""
    d = Path(folder) / "transcripts"
    return sorted(p for p in d.glob("*") if p.is_file() and (p.suffix == ".md" or ".export." in p.name)) \
        if d.is_dir() else []
