"""Runbooks: one worked analysis of named Datasets (see CONTEXT.md and docs/adr/0009).

A Runbook folder lives in one of three tiers, told apart by the folder alone (`paths`):

    personal  <workspace>/personal/<name>/                 (default; this machine only)
    group     <workspace>/groups/<repo>/runbooks/<name>/   (a clone of the group's private GitHub repository)
    public    <checkout>/runbooks/<name>/                  (only by Promotion, or `runbook new --public`)

Its layout:

    README.md      the tutorial page: answer, Prompt, How the prompt was handled, Results, Reproduce,  (tracked)
                   Open questions (README_SECTIONS)
    runbook.yaml   name, title, summary, Datasets by Alias, Names tables, skills used, status          (tracked)
    run.sh         reproduces results/ from the Catalogs                                               (tracked)
    prompts/       the key briefs, verbatim                                                            (tracked)
    names/         Names tables <alias>.<model>.tsv, their labels stores <alias>.<model>.labels.json   (tracked)
                   and annotation JSON (API responses stay in results/)
    transcripts/   exported sessions (public only with the user's consent at Promotion)               (tracked)
    summary/       the Summary: report.html and the few images/tables the README shows                 (tracked)
    results/       everything run.sh produces                                                          (never tracked)
    cache/         per-machine staging (e.g. `cartoscope stage --runbook` upload sets)                 (never tracked)

Size rule for tracked files: > 10 MB warns, > 100 MB (GitHub's limit) is an error.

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
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from cartoagent import paths
from cartoagent.errors import UserFixableError

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
TRACKED_PARTS = ("README.md", "runbook.yaml", "run.sh", "prompts", "transcripts", "summary", "names")
UNTRACKED_PARTS = ("results", "cache")
WARN_BYTES = 10 * 1024 ** 2
MAX_BYTES = 100 * 1024 ** 2
STATUSES = ("draft", "in-progress", "done", "blocked")
# The README's level-2 sections, in order. The first four are required; a missing "Open questions" only warns.
README_SECTIONS = ("Prompt", "How the prompt was handled", "Results", "Reproduce", "Open questions")
REQUIRED_SECTIONS = README_SECTIONS[:4]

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
    level: str          # "error" | "warning"
    path: str           # relative to the runbook folder
    message: str
    line: int | None = None

    def __str__(self):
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

    def as_dict(self):
        return {"runbook": self.runbook, "location": self.location, "ok": not self.errors,
                "errors": [vars(i) for i in self.errors], "warnings": [vars(i) for i in self.warnings]}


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


def find(name, location=None):
    """(location, Path) of runbook `name`. `location`: None (any; a private copy wins over the public one),
    'private' (personal or group), 'group', 'personal', 'public' or 'group:<repo>'."""
    found = [(loc, base / name) for loc, base in roots().items()
             if base is not None and _matches(loc, location) and (base / name / "runbook.yaml").is_file()]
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
                               "`cartoagent workspace init <folder>` and start Claude Code (or your terminal) "
                               "there; or pass --public for a Public Runbook")


def create(name, title=None, datasets=None, public=False, today=None, group=None, personal=False):
    """Create a new runbook folder from the templates in the chosen tier (`choose_location`); returns its Path."""
    validate_name(name)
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
    if datasets:
        meta = load_meta(folder)
        meta["datasets"] = datasets
        write_meta(folder, meta)
    (folder / "run.sh").chmod(0o755)
    for d in ("prompts", "transcripts", "summary", "names"):
        (folder / d).mkdir(exist_ok=True)
        keep = folder / d / ".gitkeep"
        if not any((folder / d).iterdir()):
            keep.touch()
    return folder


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

_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def readme_sections(text):
    """[(heading, line)] of the level-2 headings of a README, outside code fences."""
    out, fence = [], None
    for i, line in enumerate(text.splitlines(), 1):
        m = _FENCE_RE.match(line)
        if m:
            fence = m.group(1) if fence is None else (None if m.group(1) == fence else fence)
            continue
        if fence is None and line.startswith("## "):
            out.append((line[3:].strip().rstrip("#").strip(), i))
    return out


def _check_readme(text, add):
    """Section checks of a README (see README_SECTIONS)."""
    found = readme_sections(text)
    norm = {h.lower(): ln for h, ln in reversed(found)}   # first occurrence wins
    for name in REQUIRED_SECTIONS:
        if name.lower() not in norm:
            add(Issue("error", "README.md", f"missing section '## {name}'"))
    if "open questions" not in norm:
        add(Issue("warning", "README.md", "missing section '## Open questions'"))
    present = [n for n in README_SECTIONS if n.lower() in norm]
    if [norm[n.lower()] for n in present] != sorted(norm[n.lower()] for n in present):
        add(Issue("warning", "README.md", "sections out of order; expected: " + ", ".join(README_SECTIONS)))
    if "decisions" in norm:
        add(Issue("warning", "README.md", "a '## Decisions' section is not part of a Runbook README: describe each "
                                          "choice where it was made, in 'How the prompt was handled'",
                  norm["decisions"]))
    lines = text.splitlines()
    first = found[0][1] if found else len(lines) + 1
    template = _template_lines()
    answer = [ln.strip() for ln in lines[:first - 1] if ln.strip() and not ln.startswith(("#", ">"))]
    if not answer:
        add(Issue("warning", "README.md", "no answer paragraph between the title and the first section"))
    elif all(ln in template for ln in answer):
        add(Issue("warning", "README.md", "the answer paragraph is still the template text"))
    bounds = [ln for _, ln in found] + [len(lines) + 1]
    for (heading, start), end in zip(found, bounds[1:]):
        if heading.lower() not in {n.lower() for n in REQUIRED_SECTIONS} or norm[heading.lower()] != start:
            continue
        if not any(_is_content(ln, template) for ln in lines[start:end - 1]):
            add(Issue("warning", "README.md", f"section '## {heading}' is empty or still the template text", start))


_EMPTY_TABLE_ROW_RE = re.compile(r"^\|[\s|:-]*\|$")


def _template_lines():
    """The stripped, non-empty lines of the README template (placeholders such as {{title}} kept as is)."""
    try:
        text = (_templates() / "README.md").read_text(encoding="utf-8")
    except OSError:
        return set()
    return {ln.strip() for ln in text.splitlines() if ln.strip()}


def _is_content(line, template):
    """True when a README line says something: not blank, not an empty quote, bullet or table row, not template text."""
    s = line.strip()
    if not s or s in {">", "-", "*"} or _EMPTY_TABLE_ROW_RE.match(s):
        return False
    return s not in template


def _tracked_files(folder, include_transcripts=True):
    folder = Path(folder)
    for p in sorted(folder.rglob("*")):
        if p.is_symlink() or not p.is_file() or p.name in _SKIP_NAMES:   # links: never copied, see check()
            continue
        rel = p.relative_to(folder)
        top = rel.parts[0]
        if top in UNTRACKED_PARTS:
            continue
        if top == "items" and len(rel.parts) > 3 and rel.parts[2] == "rebuilt":   # a display item's rebuild output
            continue
        if top == "transcripts" and not include_transcripts:
            continue
        yield p, rel


def _is_text(p):
    return p.suffix in _TEXT_SUFFIXES or p.name in ("README", "Makefile")


def check(folder, public=None, include_transcripts=True):
    """Check one runbook folder. `public`: apply the public rules (default: whether it lives in runbooks/)."""
    folder = Path(folder).resolve()
    pub_root = paths.public_runbooks_dir()
    if public is None:
        public = pub_root is not None and folder.parent == pub_root.resolve()
    rep = Report(runbook=folder.name, location="public" if public else (location_of(folder) or "private"))
    add = rep.issues.append

    # -- structure
    if not (folder / "README.md").is_file():
        add(Issue("error", "README.md", "missing"))
    else:
        _check_readme((folder / "README.md").read_text(encoding="utf-8", errors="replace"), add)
    summ = folder / "summary"
    if summ.is_dir() and any(p.is_file() for p in summ.iterdir()) and not (summ / "report.html").is_file():
        # findings without their Summary page (CLAUDE.md: a self-contained HTML report in summary/)
        add(Issue("warning", "summary/", "no Summary page summary/report.html: write summary/report.yaml and run "
                                         "`cartoagent report build` (skill session-report)"))
    try:
        meta = load_meta(folder)
    except UserFixableError as e:
        add(Issue("error", "runbook.yaml", str(e)))
        meta = {}
    if meta:
        if meta.get("name") != folder.name:
            add(Issue("error", "runbook.yaml", f"name '{meta.get('name')}' differs from the folder name"))
        if not meta.get("title"):
            add(Issue("error", "runbook.yaml", "title is empty"))
        if meta.get("status") not in STATUSES:
            add(Issue("warning", "runbook.yaml", f"status should be one of {', '.join(STATUSES)}"))
        entries, probs = dataset_entries(meta)
        _, ctx_probs = context_entries(meta)
        for level, msg in probs + ctx_probs:
            add(Issue(level, "runbook.yaml", msg))
        for alias, e in entries.items():
            _check_alias_paths(alias, e, folder, public, add)
    if not (folder / "run.sh").is_file():
        add(Issue("warning", "run.sh", "missing: the runbook cannot be reproduced"))
    from cartoagent import items as itemsmod     # display items not verified: warned, never blocking
    for w in itemsmod.warnings(folder):
        add(Issue("warning", "items/", w))
    if meta or (folder / "names").is_dir():
        _check_names(folder, meta, add)

    # -- sizes and content of tracked files
    for p, rel in _tracked_files(folder, include_transcripts=include_transcripts):
        size = p.stat().st_size
        if size > MAX_BYTES:
            add(Issue("error", str(rel), f"{size / 1024 ** 2:.0f} MB is over the 100 MB limit; move it to results/ "
                                         "and let run.sh rebuild it"))
        elif size > WARN_BYTES:
            add(Issue("warning", str(rel), f"{size / 1024 ** 2:.0f} MB; consider a smaller Summary file"))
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
            if p.is_symlink() and rel.parts[0] not in UNTRACKED_PARTS:
                add(Issue("error", str(rel), "a symbolic link: Promotion copies no links (its target may be private); "
                                             "replace it with the file itself"))
    if public and include_transcripts and any((folder / "transcripts").glob("*.md")):
        add(Issue("warning", "transcripts", "transcripts will be public: review them for unpublished results"))
    return rep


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
    *.provenance.json files under results/ and summary/ whose inputs record route 'fic' or a local Access mode with
    fic files read. A rerun on the public Catalog (`--source pmtiles`) may give slightly different numbers."""
    folder = Path(folder)
    out = []
    for part in ("summary", "results"):
        d = folder / part
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.provenance.json")):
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
    files = [rel for _, rel in _tracked_files(src, include_transcripts=transcripts)]
    repo = _repo_of(loc)
    if remove_private and not transcripts and any(p.is_file() for p in (src / "transcripts").glob("*.md")):
        raise UserFixableError("--remove-private with --no-transcripts would delete this Runbook's transcripts, "
                               "which are not copied to the public folder: keep the private copy (leave out "
                               "--remove-private), or promote with --transcripts")
    result = {"runbook": name, "from": str(src), "from_location": loc, "to": str(dest), "transcripts": transcripts,
              "files": [str(f) for f in files], "warnings": [str(i) for i in rep.warnings],
              "removed_private": False, "removed_how": None, "dry_run": dry_run}
    # Aliases with local: (check() made sure each has public:): elsewhere run.sh falls back to the public copy,
    # whose PMTiles route can give slightly different numbers than the fic Route on the local Run directory.
    from cartoagent import items as itemsmod
    result["items"] = itemsmod.status_rows(src)
    result["local_aliases"] = local_aliases(load_meta(src))
    result["fic_route_outputs"] = fic_route_outputs(src)
    if result["local_aliases"]:
        result["warnings"].append(
            "warning: runbook.yaml: Alias(es) " + ", ".join(result["local_aliases"]) + " use a local Run directory "
            "here and their public: Catalog on other machines; mark results made from the FICTURE2 output as "
            "local-only in the README's Reproduce table (`--source pmtiles` reproduces the public numbers)"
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
    if remove_private:
        if (src / "results").is_dir():   # keep the outputs (untracked in the public repo too) before removing
            shutil.copytree(src / "results", dest / "results")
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
    return res


def commit(name, message=None, dry_run=False, location="group"):
    """Commit a group Runbook's tracked files (and the group's .gitignore when it changed) in its group repository,
    locally: cartoagent never pushes (the result carries the `git push` command for the user). Only ever called
    when the user asked for it. results/ and cache/ are never
    committed: the clone's .gitignore gets cartoagent's ignore lines first, and the pathspec excludes them too."""
    from cartoagent.commands.repo import ensure_gitignore, push_command
    loc, folder = find(name, location)
    if not loc.startswith("group:"):
        raise UserFixableError(f"'{name}' is a {loc} Runbook: only group Runbooks are committed by cartoagent")
    repo = _repo_of(loc)
    top = _git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    if not top or Path(top).resolve() != repo.resolve():
        raise UserFixableError(f"{repo} is not a git repository of its own: clone it yourself into this Workspace's groups/ (cartoagent does not contact GitHub): `git clone https://github.com/<org>/<repository>.git groups/<repository>`")
    rep = check(folder)
    if rep.errors:
        raise UserFixableError("the runbook fails its checks, so it is not committed:\n  " +
                               "\n  ".join(str(i) for i in rep.errors))
    if not dry_run:
        ensure_gitignore(repo)
    pathspec = [f"runbooks/{name}"]
    if _git(repo, "status", "--porcelain", "--", ".gitignore").stdout.strip():
        pathspec.append(".gitignore")
    exclude = [f":(exclude)runbooks/{name}/{d}" for d in sorted(UNTRACKED_PARTS)]
    changes = [x for x in _git(repo, "status", "--porcelain", "--untracked-files=all", "--", *pathspec, *exclude)
               .stdout.splitlines() if x.strip()]
    msg = message or f"{name}: update"
    res = {"runbook": name, "group": group_of(loc), "repo": str(repo), "changes": changes, "message": msg,
           "commit": None, "push_command": None, "dry_run": dry_run}
    if dry_run:
        res["push_command"] = push_command(repo)
        return res
    if changes:
        r = _git(repo, "add", "-A", "--", *pathspec)       # .gitignore (ensured above) keeps results/, cache/ out
        if r.returncode != 0:
            raise UserFixableError(f"git add failed: {r.stderr.strip()}")
        r = _git(repo, "commit", "-q", "-m", msg, "--", *pathspec)
        if r.returncode == 0:
            bad = [f for f in _git(repo, "show", "--name-only", "--format=", "HEAD").stdout.splitlines()
                   if any(f.startswith(f"runbooks/{name}/{d}/") for d in UNTRACKED_PARTS)]
            if bad:                          # belt and braces: never leave results/ or cache/ in a commit
                _git(repo, "reset", "-q", "--soft", "HEAD~1")
                raise UserFixableError("refused: the commit would include untracked outputs: " + ", ".join(bad[:5]))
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
        raise UserFixableError(f"no Claude Code sessions found in {d}; pass --session FILE")
    return sessions[-1]
