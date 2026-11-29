"""Copies of units made before a repair, and putting one back (ADR 0013). The repair itself is the agent's
work; this is its only code.

    make(root, units, label=None, reason=None)   copy the named units; {backup, units, files, bytes}
    list_backups(root)                           the backups of a Runbook, oldest first
    restore(root, stamp, units=None)             first copies the present state, then puts the backup back

A backup is the folder `<runbook>/backups/<YYYY-MM-DDTHHMMSS>[-<label>]/`. It holds, for each unit, the folders
notebooks/, scripts/ and results/ and the files directly in the unit folder (an item's item.json and rebuild.sh),
at the unit's own path (`common/01-tiles/...`), and one `backup.json`:

    {"format": "cartoagent notebook backup", "format_version": 1, "stamp": "2026-11-15T100211-before-repair",
     "date": "2026-11-15T10:02:11", "label": "before-repair" | null, "reason": "..." | null,
     "units": ["common/01-tiles"], "files": [{"path": "common/01-tiles/results/a.png", "sha256": "...", "size": 1}],
     "bytes": 1}

The cache is never copied (neither the unit's link `cache` nor <runbook>/cache/), and neither are the previews
(<unit>/previews/). A link below notebooks/, scripts/ or results/ is copied as a link (what it points to is
not copied and not hashed). When one of these three folders is itself a link to a folder (large results kept on
another disk), the files it points to are copied, and a restore puts them back into the folder the link points
to: the link stays. backups/ is never tracked.
"""

import datetime
import json
import re
import shutil
from pathlib import Path

from .. import errors, tools
from .. import notebook as NBK
from . import layout

FOLDER = "backups"
INFO = "backup.json"
FORMAT = "cartoagent notebook backup"
FORMAT_VERSION = 1
PARTS = NBK.UNIT_KEPT_FOLDERS                                  # notebooks, scripts, results
_LABEL = re.compile(r"[^A-Za-z0-9._]+")


def _label(text):
    """A label as it is used in the folder name: letters, digits, '.', '_' and '-' between words."""
    return _LABEL.sub("-", str(text or "").strip()).strip("-.")[:40]


def find_units(root, names):
    """The units a user named, as Unit objects in the order of the Runbook: 'common/01-tiles', 'items/01-panel',
    'summary', or the folder name alone ('01-tiles') when only one unit has it."""
    every = layout.units(root)
    out = []
    for name in names:
        key = str(name).strip().strip("/")
        hits = [u for u in every if key == u.rel] or [u for u in every if key == u.name]
        if len(hits) > 1:
            choices = [u.rel for u in hits]
            raise errors.AmbiguousError(f"'{name}' fits {len(hits)} units; say which one: " + ", ".join(choices),
                                        choices=choices)
        if not hits:
            have = ", ".join(u.rel for u in every) or "none"
            raise errors.UserFixableError(f"no unit '{name}' in the Runbook {Path(root).name}. Its units: {have}.")
        if hits[0] not in out:
            out.append(hits[0])
    return sorted(out, key=every.index)


def _files(folder):
    """Every regular file under a folder (links left out), sorted, as paths."""
    return sorted(p for p in Path(folder).rglob("*") if p.is_file() and not p.is_symlink())


def _copy_unit(unit_path, dest):
    """Copy the kept parts of one unit folder to dest (which does not exist yet)."""
    dest.mkdir(parents=True)
    for part in PARTS:
        src = unit_path / part
        if src.is_dir():
            shutil.copytree(src, dest / part, symlinks=True)
    for p in sorted(unit_path.iterdir()):
        if p.is_file() and not p.is_symlink() and not p.name.startswith("."):
            shutil.copy2(p, dest / p.name)


def make(root, units, label=None, reason=None):
    """Copy the named units (names as `find_units` takes them) to a new backup folder and write its backup.json.
    Returns {"backup": <path relative to the Runbook>, "stamp", "units", "files": n, "bytes": n}."""
    root = Path(root).resolve()
    chosen = find_units(root, units)
    if not chosen:
        raise errors.UserFixableError("say which units to copy, e.g. common/01-tiles")
    return _make(root, [u.rel for u in chosen], label, reason)


def _make(root, rels, label=None, reason=None):
    """Copy the unit folders at these paths (relative to the Runbook) as they are now, whatever is left of them:
    a folder that lost its notebooks/ is still copied."""
    now = datetime.datetime.now()
    label = _label(label) or None
    base = now.strftime("%Y-%m-%dT%H%M%S")
    stamp, n = base + (f"-{label}" if label else ""), 1
    while (root / FOLDER / stamp).exists():                 # two backups in the same second
        n += 1
        stamp = f"{base}.{n}" + (f"-{label}" if label else "")
    folder = root / FOLDER / stamp
    folder.mkdir(parents=True)
    for rel in rels:
        _copy_unit(root / rel, folder / rel)
    files = [{"path": p.relative_to(folder).as_posix(), "sha256": tools.sha256_file(p), "size": p.stat().st_size}
             for p in _files(folder)]
    total = sum(f["size"] for f in files)
    info = {"format": FORMAT, "format_version": FORMAT_VERSION, "stamp": stamp,
            "date": now.isoformat(timespec="seconds"), "label": label, "reason": reason or None,
            "units": list(rels), "files": files, "bytes": total}
    (folder / INFO).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return {"backup": f"{FOLDER}/{stamp}", "stamp": stamp, "units": info["units"], "files": len(files),
            "bytes": total}


def _info(folder):
    try:
        obj = json.loads((folder / INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) and obj.get("format") == FORMAT and isinstance(obj.get("units"), list) \
        else None


def list_backups(root):
    """The backups of a Runbook, oldest first: [{backup, stamp, date, label, reason, units, files, bytes}].
    A folder under backups/ without a readable backup.json is left out."""
    root = Path(root).resolve()
    out = []
    base = root / FOLDER
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        info = _info(folder)
        if info is None:
            continue
        out.append({"backup": f"{FOLDER}/{folder.name}", "stamp": folder.name, "date": info.get("date"),
                    "label": info.get("label"), "reason": info.get("reason"), "units": list(info["units"]),
                    "files": len(info.get("files") or []), "bytes": info.get("bytes")})
    return out


def _find(root, stamp):
    """The backup a user named: the folder name, or the start of exactly one folder name."""
    have = list_backups(root)
    key = str(stamp).strip().strip("/")
    key = key[len(FOLDER) + 1:] if key.startswith(FOLDER + "/") else key
    hits = [b for b in have if b["stamp"] == key] or [b for b in have if b["stamp"].startswith(key)]
    if len(hits) == 1:
        return hits[0]
    if hits:
        choices = [b["stamp"] for b in hits]
        raise errors.AmbiguousError(f"'{stamp}' fits {len(hits)} backups; say which one: " + ", ".join(choices),
                                    choices=choices)
    names = ", ".join(b["stamp"] for b in have) or "none"
    raise errors.UserFixableError(f"no backup '{stamp}' in the Runbook {Path(root).name}. Its backups: {names}.")


def restore(root, stamp, units=None):
    """Put the units of a backup back as they were when it was made. First the present state of those units is
    copied to a new backup (label `before-restore`), so a restore can itself be undone; whatever is left of a
    unit folder is copied, also when its notebooks/ is gone. Then, for each unit, notebooks/, scripts/, results/
    and the files directly in the unit folder are replaced by the copies; the cache is not touched (a unit that
    lost its link `cache` gets it again). One of the three folders that is a link to a folder stays a link: the
    folder it points to is emptied and filled again. units: only these units of the backup (default: all of
    them). Every file is compared with the sha256 in backup.json before anything is changed. Returns
    {"restored": <backup path>, "units", "files": n, "bytes": n, "backup": <path of the copy made first> | null}."""
    root = Path(root).resolve()
    found = _find(root, stamp)
    folder = root / FOLDER / found["stamp"]
    info = _info(folder)
    chosen = list(info["units"])
    if units:
        asked = [str(u).strip().strip("/") for u in units]
        picked = []
        for a in asked:
            hits = [u for u in chosen if a == u] or [u for u in chosen if a == u.rsplit("/", 1)[-1]]
            if len(hits) != 1:
                raise errors.UserFixableError(
                    f"the backup {found['stamp']} has no unit '{a}'. Its units: {', '.join(chosen)}.")
            picked.append(hits[0])
        chosen = [u for u in chosen if u in picked]
    files = [f for f in info.get("files") or [] if any(f["path"].startswith(u + "/") for u in chosen)]
    damaged = [f["path"] for f in files if tools.sha256_file(folder / f["path"]) != f.get("sha256")]
    if damaged:
        err = errors.UserFixableError(
            f"the backup {found['stamp']} is not as it was written ({len(damaged)} file(s) changed or gone, "
            f"first: {damaged[0]}); nothing was restored.")
        err.result = {"damaged": damaged}
        raise err
    present = [u for u in chosen if (root / u).is_dir()]
    before = _make(root, present, label="before-restore",
                   reason=f"the state before restoring {found['stamp']}") if present else None
    for u in chosen:
        dest = root / u
        dest.mkdir(parents=True, exist_ok=True)
        for part in PARTS:
            linked = (dest / part).is_symlink() and (dest / part).is_dir()
            if linked:                                      # keep the link; empty the folder it points to
                for p in sorted((dest / part).iterdir()):
                    if p.is_dir() and not p.is_symlink():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
            elif (dest / part).is_symlink() or (dest / part).is_file():
                (dest / part).unlink()
            elif (dest / part).is_dir():
                shutil.rmtree(dest / part)
            if (folder / u / part).is_dir():
                shutil.copytree(folder / u / part, dest / part, symlinks=True, dirs_exist_ok=linked)
            elif not linked:
                (dest / part).mkdir()
        for p in sorted(dest.iterdir()):                    # files directly in the unit folder
            if p.is_file() and not p.is_symlink() and not p.name.startswith("."):
                p.unlink()
        for p in sorted((folder / u).iterdir()):
            if p.is_file() and not p.is_symlink():
                shutil.copy2(p, dest / p.name)
        layout.cache_dir(dest)
    return {"restored": found["backup"], "stamp": found["stamp"], "units": chosen, "files": len(files),
            "bytes": sum(f["size"] for f in files), "backup": before["backup"] if before else None}
