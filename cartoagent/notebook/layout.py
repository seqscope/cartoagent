"""Where things are in a Runbook in the notebook layout (ADR 0011, 0012), and the rules that are decided from
paths alone: which needs entry a makes entry covers, and which common groups are too large to track. Nothing
here reads a notebook; nothing is run.

One rule for paths: every path these functions return has its links followed (`Path.resolve()`), whether the
Runbook was named through a link or not, so two answers about the same notebook are equal as paths.
`run_file` only renames the path it is given.

    common/<NN>-<what>/   notebooks/*.ipynb (+ <stem>.run.json)  scripts/  results/  cache/
    items/<NN>-<name>/    notebooks/<NN>-<name>.ipynb             scripts/  results/  cache/
    summary/              notebooks/summary.ipynb                 scripts/  results/  cache/

A unit is one folder common/<group>, items/<name> or summary. A folder under items/ is a unit only when it has
notebooks/ (an Item folder of the old layout has none), and summary/ likewise (an old Runbook keeps its HTML
Summary there).

Path patterns. A needs or makes entry is a path with `/` between its parts; `*` (any run of characters, also
none) and `?` (one character) are wildcards inside one part and never cross a `/`. No other character is special
(`[` is an ordinary character). Whether two entries can name the same file is decided from the two texts alone,
never from the files on disk, so the answer is the same after a deletion and on a fresh clone.
"""

import os
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .. import errors
from .. import notebook as NBK

DATASET_PREFIX = "dataset:"            # a needs entry "dataset:<Alias>" names a Dataset, not a file
NUMBERED = re.compile(r"^(\d{2})-")     # <NN>-<what>
_KIND_ORDER = {k: i for i, k in enumerate(NBK.UNIT_KINDS)}


@dataclass(frozen=True)
class Unit:
    kind: str          # 'common' | 'items' | 'summary'
    name: str          # the folder name: '01-tiles', '01-panel', 'summary'
    path: Path         # the unit folder
    rel: str           # relative to the Runbook: 'common/01-tiles', 'items/01-panel', 'summary'


# ------------------------------------------------------------------------------------------------ finding things

def _subfolders(folder):
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")), key=lambda p: p.name)


def is_notebook_layout(folder):
    """Whether a Runbook folder is in the notebook layout: it has common/ or any items/*/notebooks/."""
    folder = Path(folder)
    if (folder / "common").is_dir():
        return True
    return any((p / "notebooks").is_dir() for p in _subfolders(folder / "items"))


def units(root):
    """Every unit of a Runbook: the common groups, then the items, then the summary, each by name."""
    root = Path(root).resolve()
    out = [Unit("common", p.name, p, f"common/{p.name}") for p in _subfolders(root / "common")]
    out += [Unit("items", p.name, p, f"items/{p.name}") for p in _subfolders(root / "items")
            if (p / "notebooks").is_dir()]
    if (root / "summary" / "notebooks").is_dir():
        out.append(Unit("summary", "summary", root / "summary", "summary"))
    return out


def unit_notebooks(unit):
    """The notebooks of one unit (a Unit or its folder): <unit>/notebooks/*.ipynb, by name."""
    folder = Path(unit.path if isinstance(unit, Unit) else unit).resolve() / "notebooks"
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir()
                   if p.is_file() and p.suffix == ".ipynb" and not p.name.startswith(".")), key=lambda p: p.name)


def notebooks(root):
    """Every notebook of a Runbook, in the order of `units` and then by file name."""
    return [p for u in units(root) for p in unit_notebooks(u)]


def runbook_of(path):
    """The Runbook folder (the one with runbook.yaml) that is `path` or is above it, or None."""
    p = Path(path).resolve()
    for folder in (p, *p.parents):
        if (folder / "runbook.yaml").is_file():
            return folder
    return None


def unit_of(notebook):
    """The unit a notebook file belongs to. The file must be at <unit>/notebooks/<name>.ipynb, with <unit> one
    of common/<group>, items/<name> or summary."""
    nb = Path(notebook).resolve()
    unit = nb.parent.parent
    wrong = errors.UserFixableError(
        f"{notebook}: not a notebook of a Runbook. A notebook is kept at common/<group>/notebooks/, "
        "items/<name>/notebooks/ or summary/notebooks/ of a Runbook.")
    if nb.suffix != ".ipynb" or nb.parent.name != "notebooks":
        raise wrong
    if unit.name == "summary" and unit.parent.name not in ("common", "items"):
        return Unit("summary", "summary", unit, "summary")
    kind = unit.parent.name
    if kind not in ("common", "items"):
        raise wrong
    return Unit(kind, unit.name, unit, f"{kind}/{unit.name}")


def unit_root(unit):
    """The Runbook folder of a Unit, from its place alone."""
    return unit.path.parent if unit.kind == "summary" else unit.path.parent.parent


def run_file(notebook, partial=False):
    """The run file of a notebook: notebooks/<stem>.run.json (with partial: the file a clean run writes while it
    is going, <stem>.run.json.partial)."""
    nb = Path(notebook)
    name = nb.stem + NBK.RUN_SUFFIX + (NBK.PARTIAL_SUFFIX if partial else "")
    return nb.with_name(name)


def rel_to_root(root, path):
    """A path as text relative to the Runbook, with `/`; a path outside the Runbook stays absolute."""
    p = Path(path).resolve()
    try:
        return p.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def resolve(root, text):
    """The notebook a user named: the path of an .ipynb file (as typed, or relative to the Runbook), or a unit
    that has exactly one notebook ('items/01-panel' or just '01-panel'), or the name of a notebook file with or
    without '.ipynb'. Raises AmbiguousError with the candidates when the text fits more than one notebook, and
    UserFixableError when it fits none."""
    root = Path(root).resolve()
    text = str(text).strip()
    every = notebooks(root)
    known = set(every)
    for cand in (Path(text), root / text):
        if cand.suffix == ".ipynb" and cand.is_file():
            if cand.resolve() in known:
                return cand.resolve()
            unit_of(cand)                                   # raises with the reason
            raise errors.UserFixableError(f"{text}: this notebook is not in the Runbook {root.name}.")
    key = text.strip("/")
    hits = []
    for u in units(root):
        if key in (u.rel, u.name):
            hits += unit_notebooks(u)
    if not hits:
        stem = key[:-len(".ipynb")] if key.endswith(".ipynb") else key
        hits = [p for p in every if p.stem == stem.rsplit("/", 1)[-1]]
    hits = sorted(set(hits), key=every.index)
    if len(hits) == 1:
        return hits[0]
    if hits:
        choices = [rel_to_root(root, p) for p in hits]
        raise errors.AmbiguousError(f"'{text}' fits {len(hits)} notebooks; say which one: " + ", ".join(choices),
                                    choices=choices)
    if key == root.name or any((c / "runbook.yaml").is_file() for c in (Path(text), root / text)):
        raise errors.UserFixableError(f"'{text}' is a Runbook, not a notebook: name the Runbook with --runbook "
                                      f"(for example --runbook {key.rsplit('/', 1)[-1]}) and leave it out here.")
    have = ", ".join(rel_to_root(root, p) for p in every) or "none"
    raise errors.UserFixableError(f"no notebook '{text}' in the Runbook {root.name}. Its notebooks: {have}.")


def short_name(root, notebook):
    """The shortest name `resolve` takes for a notebook (a path relative to the Runbook): the name of its unit
    ('01-regions') when that names this notebook and no other, else the path as given."""
    root = Path(root).resolve()
    path = root / str(notebook)
    unit = path.parent.parent.name
    try:
        if unit and resolve(root, unit) == path.resolve():
            return unit
    except Exception:   # noqa: BLE001 - the name fits several notebooks, or none: the path always works
        pass
    return str(notebook)


def next_number(root, kind):
    """The next free two-digit number for a new unit under common/ or items/ (numbers are counted for the two
    apart and never reused below the highest one)."""
    if kind not in ("common", "items"):
        raise ValueError("kind is 'common' or 'items'")
    used = [int(m.group(1)) for p in _subfolders(Path(root) / kind) if (m := NUMBERED.match(p.name))]
    return max(used, default=0) + 1


# ------------------------------------------------------------------------------------------------ entries

def is_dataset(entry):
    """Whether a needs entry names a Dataset ('dataset:<Alias>') and not a file."""
    return isinstance(entry, str) and entry.startswith(DATASET_PREFIX)


def has_wildcard(entry):
    return "*" in entry or "?" in entry


def to_runbook(unit_rel, entry):
    """A needs or makes entry (typed relative to the unit folder) made relative to the Runbook:
    ('items/01-panel', '../../common/01-tiles/results/a.png') -> 'common/01-tiles/results/a.png'.
    A 'dataset:<Alias>' entry and an absolute path are returned as they are; an entry that leaves the Runbook
    keeps its leading '../'."""
    if is_dataset(entry) or entry.startswith("/"):
        return entry
    return posixpath.normpath(posixpath.join(str(unit_rel).strip("/"), entry))


def _part_matches(pattern, name):
    """Whether one path part matches a pattern with `*` and `?` (nothing else is special)."""
    return _parts_overlap(pattern, name.replace("*", "\0").replace("?", "\1"))


def _parts_overlap(a, b):
    """Whether some text matches both patterns (each one path part; `*` any run of characters, `?` one
    character). A part without wildcards is a pattern that matches only itself."""
    seen = set()
    todo = [(0, 0)]
    while todo:
        i, j = todo.pop()
        if (i, j) in seen:
            continue
        seen.add((i, j))
        if i == len(a) and j == len(b):
            return True
        ca = a[i] if i < len(a) else None
        cb = b[j] if j < len(b) else None
        if ca == "*":
            todo.append((i + 1, j))                 # the star stands for nothing more
            if cb is not None:
                todo.append((i, j + 1))             # the star takes what b gives next
                if cb == "*":
                    todo.append((i + 1, j + 1))
            continue
        if cb == "*":
            todo.append((i, j + 1))
            if ca is not None:
                todo.append((i + 1, j))
            continue
        if ca is None or cb is None:
            continue
        if ca == "?" or cb == "?" or ca == cb:
            todo.append((i + 1, j + 1))
    return False


def _parts(entry):
    return posixpath.normpath(entry).split("/")


def matches(pattern, path):
    """Whether a concrete path fits a pattern: the same number of path parts, each part fitting (`*` and `?`
    never cross a `/`). `path` is taken as written: a `*` in it is an ordinary character."""
    pa, pb = _parts(pattern), _parts(path)
    return len(pa) == len(pb) and all(_part_matches(x, y) for x, y in zip(pa, pb))


def patterns_overlap(a, b):
    """Whether two path patterns can name the same file: the same number of path parts, and each pair of parts
    can match a common name. Decided from the two texts alone; no file is looked at. Two paths without
    wildcards overlap only when they are equal."""
    if is_dataset(a) or is_dataset(b):
        return a == b
    pa, pb = _parts(a), _parts(b)
    return len(pa) == len(pb) and all(_parts_overlap(x, y) for x, y in zip(pa, pb))


def covers(makes_entry, needs_entry):
    """The rule behind an edge of the graph: a makes entry of one notebook covers a needs entry of another.
    Both entries are relative to the Runbook (`to_runbook`). True when they are equal, when one is a pattern
    that fits the other's path, or when both are patterns that can match a common file. A Dataset entry is
    covered by nothing."""
    if is_dataset(makes_entry) or is_dataset(needs_entry):
        return False
    return patterns_overlap(makes_entry, needs_entry)


# ------------------------------------------------------------------------------------------------ large groups

def _kept_tracked(root):
    """The patterns of `tracked:` in runbook.yaml (common groups the user wants tracked although large)."""
    try:
        meta = yaml.safe_load((Path(root) / "runbook.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    value = meta.get("tracked") if isinstance(meta, dict) else None
    if isinstance(value, str):
        value = [value]
    return [v.strip().strip("/") for v in value or [] if isinstance(v, str) and v.strip()]


def tracked_names_group(patterns, unit_rel):
    """Whether a `tracked:` pattern names this whole group, so that its large results/ stays tracked. This is
    the one test for that question; `runbook.py` uses it too and does not apply `tracked:` to large groups a
    second time. The accepted forms, with `*` and `?` inside one path part:

        common/04-fits              the group folder
        common/04-fits/*            everything in it
        common/04-fits/results      its results/ folder (with or without a closing /)
        common/04-fits/results/*    everything in results/ (also written results/**)
        common/*/results            the same for every group

    A pattern for single files of a group ('common/04-fits/results/*.tsv', 'common/04-fits/results/big.bin')
    does not name the group."""
    names = (unit_rel, unit_rel + "/results", unit_rel + "/results/*", unit_rel + "/*")
    return any(matches(p, n) or p == n for p in patterns for n in names)


_listed = tracked_names_group


def results_size(folder):
    """(total bytes, number of files, largest file path or None, its bytes) of a folder, links not followed."""
    total, count, largest, largest_bytes = 0, 0, None, 0
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            p = Path(base) / name
            try:
                size = p.lstat().st_size
            except OSError:
                continue
            total += size
            count += 1
            if largest is None or size > largest_bytes:
                largest, largest_bytes = p, size
    return total, count, largest, largest_bytes


def left_out_groups(root, large_file=None, large_group=None):
    """The common groups whose results/ folder is left out of tracking because it is large: it holds a file over
    LARGE_FILE_BYTES, or more than LARGE_GROUP_BYTES in total. Their notebooks, scripts and run files stay
    tracked. A group listed under `tracked:` in runbook.yaml is never left out (the forms that name a group:
    `tracked_names_group`). A runbook.yaml that cannot be read, or a `tracked:` that is not a list of texts,
    counts as no `tracked:` list here; saying so to the user is the job of the runbook.yaml check. One dict
    per group:

        {"unit": "common/04-fits", "results": "common/04-fits/results/", "bytes": <total>,
         "files": <number of files>, "largest": {"path": "<relative to the Runbook>", "bytes": <n>},
         "reason": "large-file" | "large-total"}

    large_file, large_group: other limits in bytes (for tests; the defaults are the two constants)."""
    root = Path(root).resolve()
    large_file = NBK.LARGE_FILE_BYTES if large_file is None else large_file
    large_group = NBK.LARGE_GROUP_BYTES if large_group is None else large_group
    kept = _kept_tracked(root)
    out = []
    for u in units(root):
        results = u.path / "results"
        if u.kind != "common" or not results.is_dir() or _listed(kept, u.rel):
            continue
        total, count, largest, largest_bytes = results_size(results)
        reason = "large-file" if largest_bytes > large_file else "large-total" if total > large_group else None
        if reason:
            out.append({"unit": u.rel, "results": u.rel + "/results/", "bytes": total, "files": count,
                        "largest": {"path": largest.relative_to(root).as_posix(), "bytes": largest_bytes},
                        "reason": reason})
    return out


def left_out_line(entry):
    """The one line printed for a group that is left out: 'left out (large): common/04-fits/results/ 310 MB'."""
    mb = entry["bytes"] / 1024 ** 2
    size = f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"
    return f"left out (large): {entry['results']} {size}"
