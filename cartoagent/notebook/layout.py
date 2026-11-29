"""Where things are in a Runbook in the notebook layout (ADR 0011, 0012), and the rules that are decided from
paths alone: which needs entry a makes entry covers, and which common groups are too large to track. Nothing
here reads a notebook; nothing is run.

One rule for paths: every path these functions return has its links followed (`Path.resolve()`), whether the
Runbook was named through a link or not, so two answers about the same notebook are equal as paths.
`run_file` only renames the path it is given.

    common/<NN>-<what>/   notebooks/*.ipynb (+ <stem>.run.json)  scripts/  results/  previews/  cache -> link
    items/<NN>-<name>/    notebooks/<NN>-<name>.ipynb             scripts/  results/  previews/  cache -> link
    summary/              notebooks/summary.ipynb                 scripts/  results/  previews/  cache -> link
    review/               the review page and the images it shows (not in git, copied with the Runbook)
    cache/<unit path>/    the working files of every unit (not in git, not copied): the one cache directory

The cache (ADR 0021). The working files of a unit are kept at <runbook>/cache/<unit path>/, and the unit has a
link named `cache` that leads there, so `cache/...` typed in a cell still works. This module is the one place
that knows this: `cache_dir` (the folder, made with its link), `runbook_rel` (how a path is written relative to
the Runbook: a cache file always at its real place), `old_cache_units` (a Runbook still in the layout before
the move), `copy_has_no_cache` with `cache_not_copied` (the answer of a command on such a copy), `previews_dir` / `preview_path` and `review_dir`. No other code builds these
paths by hand.

A unit is one folder common/<group>, items/<name> or summary. A folder under items/ is a unit only when it has
notebooks/ (an Item folder of the old layout has none), and summary/ likewise (an old Runbook keeps its HTML
Summary there).

Path patterns. A needs or makes entry is a path with `/` between its parts; `*` (any run of characters, also
none) and `?` (one character) are wildcards inside one part and never cross a `/`. No other character is special
(`[` is an ordinary character). Whether two entries can name the same file is decided from the two texts alone,
never from the files on disk, so the answer is the same after a deletion and on a fresh clone.
"""

import json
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


# ------------------------------------------------------------------------------------------------ cache

def _as_unit(unit):
    """A Unit from a Unit or from the folder of one (common/<group>, items/<name> or summary of a Runbook)."""
    if isinstance(unit, Unit):
        return unit
    path = Path(unit).resolve()
    kind = path.parent.name
    if kind in ("common", "items"):
        return Unit(kind, path.name, path, f"{kind}/{path.name}")
    if path.name == "summary":
        return Unit("summary", "summary", path, "summary")
    raise ValueError(f"{unit}: not the folder of a unit (common/<group>, items/<name> or summary)")


def cache_root(root):
    """The one cache directory of a Runbook, <runbook>/cache. Nothing is made. (The cache of the Workspace,
    `paths.cache_dir()`, is another thing and is outside every Runbook.)"""
    return Path(root).resolve() / NBK.CACHE


def unit_cache_link(unit):
    """Where the link of a unit is: <unit>/cache. Nothing is made; use `cache_dir` to get the folder."""
    return _as_unit(unit).path / NBK.CACHE


def _link_text(unit):
    """What the link <unit>/cache holds: the way from the unit to its cache folder, relative, so the Runbook
    can be moved or renamed. 'items/01-panel' -> '../../cache/items/01-panel'."""
    return "../" * (unit.rel.count("/") + 1) + f"{NBK.CACHE}/{unit.rel}"


def _is_old_cache(link):
    """Whether <unit>/cache is a real folder (the layout before the move), not a link."""
    return link.is_dir() and not link.is_symlink()


def _holds_something(folder):
    try:
        return any(True for _ in os.scandir(folder))
    except OSError:
        return False


def cache_dir(unit, make=True):
    """The cache folder of a unit (a Unit or its folder): <runbook>/cache/<unit path>/, for example
    <runbook>/cache/items/01-panel. This is the real place; <unit>/cache is a link to it.

    With make (the default) the folder is made, and the link is made or repaired: it is a relative link
    ('../../cache/items/01-panel'); a link that leads nowhere or to another place is replaced (what it led to
    is not touched); an empty real folder <unit>/cache is replaced by the link. With make=False nothing on disk
    is changed and the answer is where the folder is or would be.

    A Runbook in the old layout: when <unit>/cache is a real folder that holds something, it is left as it
    is and it is the answer, with or without make, because that is where the cells of this unit read and
    write until the Runbook is moved to the new layout (`old_cache_units` reports it)."""
    u = _as_unit(unit)
    link = u.path / NBK.CACHE
    target = unit_root(u) / NBK.CACHE / u.rel
    if _is_old_cache(link) and (not make or _holds_something(link)):
        return link if _holds_something(link) else target
    if not make:
        return target
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise errors.UserFixableError(
            f"The cache folder {target} could not be made ({e.strerror or e}). If {unit_root(u) / NBK.CACHE} is "
            "a link to another disk, make the folder it leads to, or delete the link and run this again.") from e
    text = _link_text(u)
    for _ in range(3):                                   # another process may make the same link at the same time
        if link.is_symlink():
            if os.readlink(link) == text:
                return target
            link.unlink(missing_ok=True)
        elif link.is_dir():
            try:
                link.rmdir()                             # empty (see above); not empty by now: someone wrote
            except OSError:
                return link
        elif link.exists():
            raise errors.UserFixableError(
                f"{link} is a file, and it has to be the link to the cache folder of this unit. Move or delete "
                "the file and run this again.")
        try:
            u.path.mkdir(parents=True, exist_ok=True)
            os.symlink(text, link, target_is_directory=True)
            return target
        except FileExistsError:
            continue
        except OSError as e:
            raise errors.UserFixableError(
                f"The link {link} to the cache folder {target} could not be made ({e.strerror or e}). cartoagent "
                "needs a file system that allows links (on Windows: work inside WSL).") from e
    return target


def old_cache_units(root):
    """The units of a Runbook that are still in the old layout: <unit>/cache is a real folder that holds
    something, not a link into <runbook>/cache. Their names relative to the Runbook ('items/01-panel'), in the
    order of `units`; an empty list means the Runbook is in the new layout. Nothing is changed."""
    return [u.rel for u in units(root) if _is_old_cache(u.path / NBK.CACHE) and _holds_something(u.path / NBK.CACHE)]


def is_old_cache_layout(root):
    """Whether this Runbook is in the old layout: some unit keeps its working files in a real folder
    <unit>/cache (`old_cache_units`)."""
    return bool(old_cache_units(root))


def cache_spelling(rel):
    """A path relative to the Runbook, as text, with a file of a unit's cache written at its real place:
    'items/01-panel/cache/maps/a.png' -> 'cache/items/01-panel/maps/a.png'. Every other path is returned as it
    is (normalised, with `/`). Decided from the text alone; no file is looked at."""
    text = str(rel).replace(os.sep, "/")
    if text.startswith("/") or is_dataset(text):
        return text
    parts = posixpath.normpath(text).split("/")
    n = 1 if parts[0] == "summary" else 2 if parts[0] in ("common", "items") else 0
    if n and len(parts) > n and parts[n] == NBK.CACHE:
        return "/".join([NBK.CACHE, *parts[:n], *parts[n + 1:]])
    return "/".join(parts)


def is_cache_path(rel):
    """Whether a path relative to the Runbook is in the cache, in either spelling ('cache/items/x/a.png' or
    'items/x/cache/a.png'). From the text alone."""
    return cache_spelling(rel).split("/")[0] == NBK.CACHE


def unit_spelling(rel):
    """The other way round from `cache_spelling`: a path relative to the Runbook, as text, with a cache file
    written the way it is reached through its unit's link: 'cache/items/01-panel/maps/a.png' ->
    'items/01-panel/cache/maps/a.png'. It tells which unit a cache file belongs to. Every other path is
    returned as `cache_spelling` returns it. From the text alone."""
    parts = cache_spelling(rel).split("/")
    if parts[0] != NBK.CACHE or len(parts) < 2:
        return "/".join(parts)
    n = 2 if parts[1] == "summary" else 3 if parts[1] in ("common", "items") else 0
    if not n or len(parts) < n:
        return "/".join(parts)
    return "/".join([*parts[1:n], NBK.CACHE, *parts[n:]])


def in_unit(unit_rel, rel):
    """Whether a path relative to the Runbook is a file of this unit ('items/01-panel'): in the unit's folder,
    or in the unit's cache in either spelling. From the text alone."""
    text = cache_spelling(rel)
    return text.startswith((f"{unit_rel}/", f"{NBK.CACHE}/{unit_rel}/"))


def rebuilt_dir(unit, make=False):
    """Where a clean run of an Item notebook leaves the new version of the item's results:
    <runbook>/cache/items/<name>/rebuilt (in a unit of the old layout: <unit>/cache/rebuilt). `make` as in
    `cache_dir`; the folder rebuilt/ itself is not made."""
    return cache_dir(unit, make=make) / NBK.REBUILT


def rebuilt_name(unit_rel, rel):
    """For a path relative to the Runbook that is in the rebuilt/ folder of this unit's cache, in either
    spelling ('cache/items/01-panel/rebuilt/x.png' or 'items/01-panel/cache/rebuilt/x.png'): the part below
    rebuilt/ ('x.png'). None for any other path. From the text alone."""
    pre = f"{NBK.CACHE}/{unit_rel}/{NBK.REBUILT}/"
    text = cache_spelling(rel)
    return text[len(pre):] if text.startswith(pre) else None


def runbook_rel(root, path):
    """A path as text relative to the Runbook, with `/`, the way it is written into run files, Records and
    pages. One file has one spelling: a file of a unit's cache is written at its real place,
    'cache/items/01-panel/maps/a.png', whether the path came through the unit's link or not, and whether the
    file is there or not. A file outside the Runbook keeps its absolute path. `path` may be absolute, or text
    relative to the Runbook.

    A unit still in the old layout (`old_cache_units`) keeps the spelling of the place its files are in,
    'items/01-panel/cache/maps/a.png'."""
    root = Path(root).resolve()
    raw = Path(path)
    p = Path(os.path.abspath(raw if raw.is_absolute() else root / raw))
    real_cache = (root / NBK.CACHE).resolve()             # <runbook>/cache may itself be a link to another disk
    rel = None
    for cand in (p, p.resolve()):
        try:
            rel = cand.relative_to(root).as_posix()
            break
        except ValueError:
            pass
        try:
            rel = (NBK.CACHE / cand.relative_to(real_cache)).as_posix()
            break
        except ValueError:
            pass
    if rel is None:
        return p.resolve().as_posix()
    new = cache_spelling(rel)
    if new != rel:
        unit = root.joinpath(*new.split("/")[1:(2 if new.split("/")[1] == "summary" else 3)])
        if _is_old_cache(unit / NBK.CACHE) and _holds_something(unit / NBK.CACHE):
            return rel
    return new


def _names_cache_writes(root):
    """Whether a run file of the Runbook says that a step wrote a file into a cache."""
    for nb in notebooks(root):
        for partial in (False, True):
            try:
                obj = json.loads(run_file(nb, partial).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            steps = obj.get("steps") if isinstance(obj, dict) else None
            for step in steps if isinstance(steps, list) else []:
                writes = step.get("writes") if isinstance(step, dict) else None
                for w in writes if isinstance(writes, list) else []:
                    if isinstance(w, dict) and isinstance(w.get("path"), str) and is_cache_path(w["path"]):
                        return True
    return False


def _holds_a_file(folder):
    """Whether there is any file below a folder (folders alone do not count; a link to a folder is followed
    at the top only)."""
    for _base, _dirs, files in os.walk(folder):
        if files:
            return True
    return False


def copy_has_no_cache(root):
    """Whether this is a copy of a Runbook that came without its cache: the run files say that steps wrote
    cache files, and there is no cache file at all (<runbook>/cache is not there or holds no file, and no unit
    has a cache folder of the old layout with something in it). A command that needs a cache file then says
    "the cache was not copied; do this on the computer that ran the notebooks".

    False for a Runbook whose notebooks never wrote into a cache, and for one that has any cache file. Call
    it before the command writes anything into the cache (a log, for example), or the answer turns False."""
    root = Path(root).resolve()
    if _holds_a_file(root / NBK.CACHE) or old_cache_units(root):
        return False
    return _names_cache_writes(root)


def cache_not_copied(root, doing, why=None, more=None):
    """The one answer of a command that needs files from the cache on a copy that came without it
    (`copy_has_no_cache`): an errors.UserFixableError (exit 4) for the caller to raise. `doing`: what was asked,
    as the start of the sentence ("figures accept 01-panel"); `why`: what of the cache it needs (default: "it
    needs files from it"); `more`: one more sentence (what the copy can still show). The message never offers
    a re-run here: the cache is made by the notebooks on the computer that ran them, with the Dataset.
    `result`: {"cache_not_copied": True, "cache": "<runbook>/cache"}."""
    root = Path(root).resolve()
    msg = (f"{doing}: not done on this copy. The cache of this Runbook ({root.name}/{NBK.CACHE}/) was not "
           f"copied with it, and {why or 'this needs files from it'}. Do this on the computer that ran the "
           "notebooks.")
    if more:
        msg += " " + more
    err = errors.UserFixableError(msg)
    err.result = {"cache_not_copied": True, "cache": str(root / NBK.CACHE)}
    return err


# ------------------------------------------------------------------------------------------------ previews, review

def previews_dir(unit, notebook=None, make=False):
    """The previews folder of a unit (a Unit or its folder), <unit>/previews, or with `notebook` (a path or a
    stem) the folder of that notebook's previews, <unit>/previews/<notebook stem>. Previews are small copies
    (PNG, at most NBK.PREVIEW_MAX_PX on the long side) of the images steps make in the cache, so that a copy of
    the Runbook without its cache still shows them. They are copied with the Runbook, never tracked in git,
    never read by a step and never hashed. make=True makes the folder."""
    folder = _as_unit(unit).path / NBK.PREVIEWS
    if notebook is not None:
        folder = folder / Path(str(notebook)).name.removesuffix(".ipynb")
    if make:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def preview_name(below_cache):
    """The file name of the preview of a cache image, from its path below the unit's cache folder:
    'maps/a.png' -> 'maps--a.png'. An image that is not a PNG gets '.png' added ('plot/b.jpg' ->
    'plot--b.jpg.png'), since every preview is a PNG."""
    name = NBK.PREVIEW_SEP.join(p for p in str(below_cache).replace(os.sep, "/").split("/") if p not in ("", "."))
    return name if name.lower().endswith(".png") else name + ".png"


def preview_path(notebook, image):
    """Where the preview of an image goes: <unit>/previews/<notebook stem>/<preview_name>. `notebook` is the
    notebook file whose step made the image; `image` is the image in the cache of that notebook's unit, as an
    absolute path (through the unit's link or at the real place) or as typed in a cell, relative to the unit
    ('cache/maps/a.png'). None when the image is not in that unit's cache: only cache images get a preview.
    Nothing is made."""
    unit = unit_of(notebook)
    root = unit_root(unit)
    raw = Path(image)
    rel = runbook_rel(root, raw if raw.is_absolute() else unit.path / raw)
    for prefix in (f"{NBK.CACHE}/{unit.rel}/", f"{unit.rel}/{NBK.CACHE}/"):       # new layout, old layout
        if rel.startswith(prefix):
            return previews_dir(unit, notebook) / preview_name(rel[len(prefix):])
    return None


def review_dir(root, make=False):
    """The review folder of a Runbook, <runbook>/review: the review page (`review_page`), the copies of
    reference images (reference/), the new image of an item that waits to be accepted (`review_image`) and the
    difference images (`review_differences`). Not tracked in git, but copied with the Runbook. make=True makes
    the folder."""
    folder = Path(root).resolve() / NBK.REVIEW
    if make:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def review_page(root):
    """The review page: <runbook>/review/index.html."""
    return review_dir(root) / "index.html"


def review_image(root, item, name):
    """The new image of an item that waits to be accepted: <runbook>/review/images/<item>/<file name>."""
    return review_dir(root) / "images" / str(item) / Path(str(name)).name


def review_differences(root, item):
    """The difference image of an item: <runbook>/review/<item>.differences.png."""
    return review_dir(root) / f"{item}.differences.png"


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
    # a file of a unit's cache in one spelling, so that a declared `cache/...` entry (made relative to the
    # Runbook: 'items/x/cache/a.tsv') fits the recorded path ('cache/items/x/a.tsv'), and a run file written
    # before the cache was moved still fits too
    return posixpath.normpath(cache_spelling(entry)).split("/")


def matches(pattern, path):
    """Whether a concrete path fits a pattern: the same number of path parts, each part fitting (`*` and `?`
    never cross a `/`). `path` is taken as written: a `*` in it is an ordinary character. A cache file fits in
    either spelling (`cache_spelling`)."""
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
