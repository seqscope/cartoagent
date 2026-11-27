"""Move a Runbook from the old cache layout to the one cache directory (ADR 0021): `cartoagent runbook move-cache`.

The old layout kept the working files of each unit in a real folder inside the unit (common/<group>/cache,
items/<name>/cache, summary/cache). The layout now keeps them at <runbook>/cache/<unit path>/ and leaves a link
named `cache` in the unit. `plan` lists what has to change in one Runbook and `move` does it. Nothing is run, no
cell is edited and no hash changes, so every notebook has the same state after the move as before it.

What is changed, in this order:

1. A copy of every file that will be rewritten (run files, notebooks, item.json) is put into
   backups/<date>-before-move-cache/, at the same path as in the Runbook, with move-cache.json (what was done).
   Cache folders are moved, not copied, so they are not in that backup.
2. Each <unit>/cache folder is moved to <runbook>/cache/<unit path>/ and the link is made (`layout.cache_dir`).
   Every unit gets its link, also one that had no cache folder.
3. The difference image of an item goes from the item's cache to review/<item>.differences.png, and
   `side_by_side` in item.json names it there.
4. In run files, the path of a cache file is written at its real place ('items/x/cache/maps/a.png' becomes
   'cache/items/x/maps/a.png'): reads, needs, writes and the Record of a step. Hashes are not touched. Records
   (the provenance files) are not rewritten: a Record is a file a step wrote, and its hash is in the run file.
5. In the stored outputs of notebooks, an image shown from the cache is shown from a file that is copied with
   the Runbook: an item's image in cache/rebuilt/ from results/ (where it is once accepted), any other cache
   image from its preview in previews/ (written here, `notebook.previews`). Code cells and Markdown cells are
   not touched; the outputs of a notebook are not part of any hash.
6. cache/review/index.html and cache/review/reference/ go to review/. Anything else in cache/review/ stays.

Running it a second time finds nothing to do and changes nothing. A run that was stopped half way is finished
by running it again.
"""

import datetime
import json
import os
import re
import shutil
from pathlib import Path

from cartoagent import errors
from cartoagent import notebook as NBK
from cartoagent.notebook import layout, previews

BACKUP_LABEL = "before-move-cache"
BACKUP_INFO = "move-cache.json"
BACKUPS = "backups"
_OLD_REVIEW = f"{NBK.CACHE}/{NBK.REVIEW}"                 # where the review page was: cache/review/
_REVIEW_MOVED = ("index.html", "reference")              # what of cache/review/ goes to review/
_PATH_KEYS = ("path", "record")                          # the keys of a run file that hold a path
# an image shown in a stored output: ![name](../cache/...) or <img src="../cache/...">
_IMAGE_LINK = re.compile(r'(!\[[^\]\n]*\]\(|<img\b[^>\n]*?\bsrc=\\?")(\.\./' + NBK.CACHE + r'/)([^)"\s\\]+)')
_TEXT_KINDS = ("text/markdown", "text/plain", "text/html")


# ------------------------------------------------------------------------------------------------ looking

def needs_move(root):
    """Whether a Runbook is still in the old layout, from a quick look: a unit keeps working files in a real
    folder <unit>/cache, or the review page is still in cache/review/. (`plan` looks at everything.)"""
    root = Path(root).resolve()
    if not layout.is_notebook_layout(root):
        return False
    if layout.old_cache_units(root):
        return True
    return (root / _OLD_REVIEW / "index.html").is_file() and not layout.review_page(root).is_file()


def notice(root, name=None):
    """The one line `runbook check` prints for a Runbook in the old layout, or None."""
    root = Path(root).resolve()
    if not needs_move(root):
        return None
    old = layout.old_cache_units(root)
    what = (f"{len(old)} unit{'' if len(old) == 1 else 's'} keep{'s' if len(old) == 1 else ''} working files in "
            f"a cache folder of the old layout (first: {old[0]}/cache)") if old else \
        "its review page is still in cache/review/"
    return (f"This Runbook is in the old cache layout: {what}. To move it to the one cache folder "
            f"(<runbook>/cache/), which runs nothing and changes no result: cartoagent runbook move-cache "
            f"{name or root.name}")


def _files_below(folder):
    """Every file and link below a folder, as paths relative to it, sorted (links to folders are not entered)."""
    out = []
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        for d in list(dirs):
            if (Path(base) / d).is_symlink():
                dirs.remove(d)
                files.append(d)
        out += [(Path(base) / f).relative_to(folder) for f in sorted(files)]
    return out


def _size(folder):
    total, count = 0, 0
    for rel in _files_below(folder):
        try:
            total += (folder / rel).lstat().st_size
            count += 1
        except OSError:
            pass
    return total, count


def _old_spelling(text):
    """The new spelling of a path of a run file when it names a cache file the old way, else None."""
    if not isinstance(text, str) or not text or text.startswith("/") or layout.is_dataset(text):
        return None
    parts = text.split("/")
    n = 1 if parts[0] == "summary" else 2 if parts[0] in ("common", "items") else 0
    if not n or len(parts) <= n or parts[n] != NBK.CACHE:
        return None
    return layout.cache_spelling(text)


def _respell(obj):
    """Rewrite, in place, every cache path of a run file to its real place. Returns how many were changed."""
    n = 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in _PATH_KEYS and isinstance(value, str):
                new = _old_spelling(value)
                if new is not None and new != value:
                    obj[key] = new
                    n += 1
            else:
                n += _respell(value)
    elif isinstance(obj, list):
        for value in obj:
            n += _respell(value)
    return n


def _run_files(root):
    out = []
    for nb in layout.notebooks(root):
        for partial in (False, True):
            p = layout.run_file(nb, partial)
            if p.is_file():
                out.append(p)
    return out


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_text(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _notebook_text(obj, original):
    """A notebook as the text of its file, written the way the file was written (so that a notebook with no
    change gives back the same bytes when that is possible)."""
    for kwargs in ({"sort_keys": True}, {}):
        text = json.dumps(obj, indent=1, ensure_ascii=False, **kwargs) + "\n"
        if original is not None and text == original:
            return text
    return json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def _new_link(notebook, unit, below, write):
    """The link that takes the place of '../cache/<below>' in a stored output of `notebook`, or None to leave
    it. With write, the preview is written; without, the answer is what would be done."""
    if Path(below).suffix.lower() not in previews.IMAGE_SUFFIXES:
        return None
    if unit.kind == "items" and below.startswith(NBK.REBUILT + "/"):
        return "../results/" + below[len(NBK.REBUILT) + 1:]
    image = unit.path / NBK.CACHE / below                   # through the link, or in the old folder
    if not image.is_file():
        return None                                         # nothing to make a preview of: the link stays
    if write and previews.write(notebook, image) is None:
        return None
    return previews.link(notebook, image)


def _relink_notebook(notebook, write):
    """Change the image links of the stored outputs of one notebook. Returns (new text of the file or None when
    nothing changes, number of links changed, number of previews)."""
    notebook = Path(notebook)
    try:
        original = notebook.read_text(encoding="utf-8")
        obj = json.loads(original)
    except (OSError, ValueError):
        return None, 0, 0
    if f"../{NBK.CACHE}/" not in original or not isinstance(obj, dict):
        return None, 0, 0
    unit = layout.unit_of(notebook)
    same = _notebook_text(obj, original) == original
    done, made = {}, set()

    def swap(m):
        below = m.group(3)
        if below not in done:
            done[below] = _new_link(notebook, unit, below, write)
            if done[below] and done[below].startswith(f"../{NBK.PREVIEWS}/"):
                made.add(below)
        new = done[below]
        if new is None:
            return m.group(0)
        swap.n += 1
        return m.group(1) + new

    swap.n = 0
    for cell in obj.get("cells") or []:
        for out in (cell.get("outputs") or []) if isinstance(cell, dict) else []:
            data = out.get("data") if isinstance(out, dict) else None
            for kind in _TEXT_KINDS if isinstance(data, dict) else ():
                value = data.get(kind)
                if isinstance(value, str):
                    data[kind] = _IMAGE_LINK.sub(swap, value)
                elif isinstance(value, list):
                    data[kind] = [_IMAGE_LINK.sub(swap, v) if isinstance(v, str) else v for v in value]
    if not swap.n:
        return None, 0, 0
    return _notebook_text(obj, original if same else None), swap.n, len(made)


def _differences(root, unit):
    """(where the difference image of an item is now, or None; where it goes)."""
    name = f"{unit.name}.differences.png"
    for cand in (unit.path / NBK.CACHE / name, layout.cache_root(root) / unit.rel / name):
        if cand.is_file():
            return cand, layout.review_differences(root, unit.name)
    return None, layout.review_differences(root, unit.name)


def _item_json(unit):
    """(item.json as a dict with `side_by_side` renamed, number of checks changed), or (None, 0)."""
    obj = _read_json(unit.path / "item.json")
    n = 0
    for check in (obj.get("checks") or []) if isinstance(obj, dict) else []:
        side = check.get("side_by_side") if isinstance(check, dict) else None
        if isinstance(side, str) and side.startswith(NBK.CACHE + "/") and side.endswith(".differences.png"):
            check["side_by_side"] = f"{NBK.REVIEW}/{side.rsplit('/', 1)[-1]}"
            n += 1
    return (obj, n) if n else (None, 0)


# ------------------------------------------------------------------------------------------------ the plan

def plan(root):
    """What `move` would do in this Runbook, with nothing changed:

        {"runbook": <folder>, "nothing_to_do": bool,
         "folders":  [{"unit", "from", "to", "files", "bytes"}],     cache folders to move
         "links":    [<unit>/cache, ...],                            links to make (the folders above included)
         "run_files": [{"path", "paths": n}],                        run files with paths to rewrite
         "notebooks": [{"path", "links": n, "previews": n}],         notebooks with image links to change
         "items":    [{"path", "checks": n}],                        item.json files to change
         "differences": [{"from", "to"}],                            difference images to move
         "review":   [{"from", "to"}],                               the review page and reference/
         "left":     [<text>, ...],                                  what stays, and why
         "backup":   [<path>, ...]}                                  files copied to the backup first

    Paths are relative to the Runbook. Raises UserFixableError when a file is in both the old and the new place
    of a cache folder, or when a file is where a link has to be: nothing can be moved safely then."""
    root = Path(root).resolve()
    out = {"runbook": str(root), "nothing_to_do": True, "folders": [], "links": [], "run_files": [],
           "notebooks": [], "items": [], "differences": [], "review": [], "left": [], "backup": []}
    if not layout.is_notebook_layout(root):
        out["left"].append("this Runbook is not in the notebook layout (it has no common/ and no item notebook): "
                           "it has no cache folders to move")
        return out
    rel = lambda p: os.path.relpath(p, root).replace(os.sep, "/")      # noqa: E731
    both = []
    for u in layout.units(root):
        link = u.path / NBK.CACHE
        target = layout.cache_root(root) / u.rel
        text = layout._link_text(u)
        if link.is_symlink():
            if os.readlink(link) != text:
                if link.is_dir() and layout._holds_something(link) and link.resolve() != target.resolve():
                    out["left"].append(
                        f"{u.rel}/cache is a link to {os.readlink(link)}, which holds files. It is left as it "
                        f"is; the next run of a notebook of this unit replaces the link by one to cache/{u.rel} "
                        "and does not move those files. Move them there yourself if they are needed.")
                else:
                    out["links"].append(f"{u.rel}/cache")
            elif not target.is_dir():
                out["links"].append(f"{u.rel}/cache")
        elif link.is_dir():
            if layout._holds_something(link):
                total, count = _size(link)
                both += [f"{u.rel}/cache/{f.as_posix()}" for f in _files_below(link)
                         if (target / f).exists() or (target / f).is_symlink()]
                out["folders"].append({"unit": u.rel, "from": f"{u.rel}/cache", "to": f"{NBK.CACHE}/{u.rel}",
                                       "files": count, "bytes": total})
            out["links"].append(f"{u.rel}/cache")
        elif link.exists():
            raise errors.UserFixableError(
                f"{link} is a file, and it has to be the link to the cache folder of this unit. Move or delete "
                "the file and run this again.")
        else:
            out["links"].append(f"{u.rel}/cache")
        if u.kind == "items":
            src, dest = _differences(root, u)
            if src is not None:
                if dest.exists():
                    out["left"].append(f"{rel(src)}: review/ already has a difference image of this item; "
                                       "this older one stays in the cache")
                else:
                    out["differences"].append({"from": rel(src), "to": rel(dest)})
            _obj, n = _item_json(u)
            if n:
                out["items"].append({"path": f"{u.rel}/item.json", "checks": n})
    if both:
        err = errors.UserFixableError(
            f"{len(both)} file(s) are in both the old and the new place of a cache folder (first: {both[0]} and "
            f"{layout.cache_spelling(both[0])}), so nothing was moved. Delete the copy you do not need (the "
            "newer one is usually the one to keep), then run this again.")
        err.result = {"in_both_places": both}
        raise err
    for p in _run_files(root):
        obj = _read_json(p)
        n = _respell(obj) if obj is not None else 0
        if n:
            out["run_files"].append({"path": rel(p), "paths": n})
    for nb in layout.notebooks(root):
        _text, n, made = _relink_notebook(nb, write=False)
        if n:
            out["notebooks"].append({"path": rel(nb), "links": n, "previews": made})
    old_review = root / _OLD_REVIEW
    for name in _REVIEW_MOVED:
        src, dest = old_review / name, layout.review_dir(root) / name
        if not (src.exists() or src.is_symlink()):
            continue
        if dest.exists():
            out["left"].append(f"{_OLD_REVIEW}/{name}: review/{name} is already there; the old one stays in "
                               "the cache")
        else:
            out["review"].append({"from": f"{_OLD_REVIEW}/{name}", "to": f"{NBK.REVIEW}/{name}"})
    if old_review.is_dir():
        rest = sorted(p.name for p in old_review.iterdir() if p.name not in _REVIEW_MOVED
                      and not p.name.startswith("."))
        if rest:
            out["left"].append(f"{_OLD_REVIEW}/ keeps {len(rest)} other file(s) or folder(s) (first: {rest[0]}): "
                               "only the review page and reference/ are moved. They are not copied with the "
                               "Runbook; move what should be kept into a results/ folder.")
    out["backup"] = sorted([r["path"] for r in out["run_files"]] + [r["path"] for r in out["notebooks"]]
                           + [r["path"] for r in out["items"]])
    out["nothing_to_do"] = not any(out[k] for k in ("folders", "links", "run_files", "notebooks", "items",
                                                    "differences", "review"))
    return out


# ------------------------------------------------------------------------------------------------ the move

def _merge(src, dest):
    """Move a folder into a place that may hold a folder already: what is only in `src` is moved, folders in
    both are merged. `plan` has made sure that no file is in both."""
    if not dest.exists() and not dest.is_symlink():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        return
    for p in sorted(src.iterdir()):
        to = dest / p.name
        if p.is_dir() and not p.is_symlink() and to.is_dir():
            _merge(p, to)
        elif not to.exists() and not to.is_symlink():
            shutil.move(str(p), str(to))
    try:
        src.rmdir()
    except OSError:
        pass


def _backup(root, paths, todo):
    """Copy the files that will be rewritten to a new folder under backups/. Returns its path relative to the
    Runbook."""
    now = datetime.datetime.now()
    base = now.strftime("%Y-%m-%dT%H%M%S")
    stamp, n = f"{base}-{BACKUP_LABEL}", 1
    while (root / BACKUPS / stamp).exists():
        n += 1
        stamp = f"{base}.{n}-{BACKUP_LABEL}"
    folder = root / BACKUPS / stamp
    folder.mkdir(parents=True)
    for rel in paths:
        dest = folder / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dest)
    info = {"format": "cartoagent move-cache backup", "format_version": 1, "date": now.isoformat(timespec="seconds"),
            "what": "The files `cartoagent runbook move-cache` rewrote, as they were before. To put one back, "
                    "copy it over the file of the same path in the Runbook. Cache folders were moved, not "
                    "copied, and are not here.",
            "files": list(paths), "plan": {k: todo[k] for k in todo if k not in ("runbook", "backup")}}
    (folder / BACKUP_INFO).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return f"{BACKUPS}/{stamp}"


def move(root, dry_run=False):
    """Move a Runbook to the one cache directory (see the module text). Returns the `plan` it carried out, with
    "dry_run", "moved" (False when nothing was changed) and "backup_folder" (the backup made first, or None).
    With dry_run nothing is changed."""
    root = Path(root).resolve()
    todo = plan(root)
    todo.update(dry_run=bool(dry_run), moved=False, backup_folder=None)
    if dry_run or todo["nothing_to_do"]:
        return todo
    if todo["backup"]:
        todo["backup_folder"] = _backup(root, todo["backup"], todo)
    units = {u.rel: u for u in layout.units(root)}
    for row in todo["folders"]:
        _merge(root / row["from"], root / row["to"])
    for u in units.values():                                # every unit gets its link, and a folder to lead to
        layout.cache_dir(u)
    for row in todo["differences"]:
        dest = root / row["to"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root / row["from"]), str(dest))
    for row in todo["items"]:
        obj, n = _item_json(units[row["path"].rsplit("/", 1)[0]])
        if n:
            _write_text(root / row["path"], json.dumps(obj, indent=1) + "\n")
    for row in todo["run_files"]:
        obj = _read_json(root / row["path"])
        if obj is not None and _respell(obj):
            _write_text(root / row["path"], json.dumps(obj, indent=1) + "\n")
    for row in todo["notebooks"]:
        text, n, made = _relink_notebook(root / row["path"], write=True)
        row["links"], row["previews"] = n, made
        if text is not None:
            _write_text(root / row["path"], text)
    for row in todo["review"]:
        dest = root / row["to"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root / row["from"]), str(dest))
    todo["moved"] = True
    return todo


def lines(todo, name=None):
    """The lines a person reads about a plan or a finished move."""
    would = todo.get("dry_run")
    verb = (lambda a, b: a) if would else (lambda a, b: b)      # noqa: E731
    out = []
    if todo["nothing_to_do"]:
        out.append("Nothing to do: this Runbook is in the layout with one cache folder, or has no cache to move.")
    for r in todo["folders"]:
        out.append(f"{verb('would move', 'moved')} {r['from']}/ -> {r['to']}/ ({r['files']} file(s), "
                   f"{r['bytes'] / 1024 ** 2:.1f} MB)")
    if todo["links"]:
        out.append(f"{verb('would make', 'made')} the link `cache` in {len(todo['links'])} unit(s): "
                   + ", ".join(p.rsplit("/", 1)[0] for p in todo["links"]))
    for r in todo["differences"] + todo["review"]:
        out.append(f"{verb('would move', 'moved')} {r['from']} -> {r['to']}")
    for r in todo["items"]:
        out.append(f"{verb('would rewrite', 'rewrote')} {r['path']}: the difference image of {r['checks']} "
                   "check(s) is named in review/")
    for r in todo["run_files"]:
        out.append(f"{verb('would rewrite', 'rewrote')} {r['path']}: {r['paths']} cache path(s) written at "
                   "their real place (no hash changed)")
    for r in todo["notebooks"]:
        out.append(f"{verb('would rewrite', 'rewrote')} {r['path']}: {r['links']} image link(s) in stored "
                   f"outputs, {r['previews']} preview(s) {verb('to write', 'written')} (no cell edited)")
    for text in todo["left"]:
        out.append(f"left as it is: {text}")
    if todo.get("backup_folder"):
        out.append(f"The files that were rewritten are kept as they were in {todo['backup_folder']}/ "
                   f"({len(todo['backup'])} file(s)).")
    elif would and todo["backup"]:
        out.append(f"{len(todo['backup'])} file(s) would be copied to backups/<date>-{BACKUP_LABEL}/ first.")
    if would and not todo["nothing_to_do"]:
        out.append("Nothing was changed (--dry-run).")
    if todo.get("moved") and (todo["review"] or todo["differences"]):
        out.append("The review page was written before the move and shows its images from the old places. To "
                   f"write it again: cartoagent figures review --runbook {name or Path(todo['runbook']).name}")
    return out
