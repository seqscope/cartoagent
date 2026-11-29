"""What a copy of a Runbook to another computer leaves out (ADR 0021): `cartoagent runbook copy-rules`.

A Runbook is copied to a laptop to be read there: the pages, the notebooks with their pictures, the display
items. Three kinds of files are not needed for that and are left out:

- the cache: <runbook>/cache/ and the link `cache` of each unit (in a Runbook of the old layout, the cache
  folder inside each unit). A run of the notebooks fills it again.
- backups/: the copies `notebook backup` made.
- the results/ of a common group that is large, by the rule `runbook commit` uses for git (a file over 10 MB, or
  more than 50 MB in total; `layout.left_out_groups`, with `tracked:` of runbook.yaml honoured). These are
  tables other notebooks read, not something a reader looks at.

The results/ of an Item folder and of summary/ are display items and the Report: they are always copied,
whatever their size. So are review/ and the previews/ of each unit, which are not kept in git but are what the
review page and the saved notebooks show.

`rules` decides this from the folder as it is now; it does not read a .gitignore and does not need `runbook
commit` to have run. The list is written as an rsync exclude file: every pattern starts with `/`, which rsync
reads as "from the top of the folder that is copied", so a folder named cache or backups deeper inside a
results/ folder is still copied.
"""

import os
import shlex
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent.notebook import layout

BACKUPS = "backups"
DEST = "USER@COMPUTER:FOLDER"                              # stands for the place to copy to, in the printed command


def _walk_size(folder):
    """(bytes, number of files) below a folder; links are counted as links and not followed."""
    total, count = 0, 0
    for base, dirs, files in os.walk(folder):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(base, d))]:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
                count += 1
            except OSError:
                pass
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
    return total, count


def rules(root, large_file=None, large_group=None):
    """What a copy of this Runbook leaves out:

        {"runbook": <folder>,
         "patterns": [{"pattern": "/cache", "why": <one line>}, ...],     rsync exclude patterns, in order
         "left_out": [{"path", "why", "bytes", "files"}],                 what is there now and is left out
         "left_out_bytes", "left_out_files", "kept_bytes", "kept_files",
         "large_groups": [<layout.left_out_groups entry>, ...]}

    large_file, large_group: other size limits in bytes (for tests; the defaults are the ones of git tracking)."""
    root = Path(root).resolve()
    patterns = [{"pattern": f"/{NBK.CACHE}", "why": "the cache of the Runbook: a run of the notebooks fills it again"}]
    for kind in ("common/*", "items/*", "summary"):
        patterns.append({"pattern": f"/{kind}/{NBK.CACHE}",
                         "why": "the link `cache` of a unit (in the old layout: its cache folder)"})
    patterns.append({"pattern": f"/{BACKUPS}", "why": "copies made by `cartoagent notebook backup`"})
    groups = layout.left_out_groups(root, large_file=large_file, large_group=large_group) \
        if layout.is_notebook_layout(root) else []
    for g in groups:
        why = (f"large results of a common group ({g['bytes'] / 1024 ** 2:.0f} MB; "
               + ("a file over 10 MB" if g["reason"] == "large-file" else "over 50 MB in total")
               + "): tables other notebooks read, not needed to look at the display items")
        patterns.append({"pattern": "/" + g["results"], "why": why})

    left, outside = [], [0, 0]          # outside: what a <runbook>/cache that links to another disk holds there

    def add(path, why):
        p = root / path
        if p.is_symlink() and path == NBK.CACHE and p.is_dir():        # the whole cache is on another disk
            size, count = _walk_size(p.resolve())
            outside[0], outside[1] = size - p.lstat().st_size, count - 1
        elif p.is_symlink():                                           # a unit's link: no data of its own
            size, count = p.lstat().st_size, 1
        elif p.is_dir():
            size, count = _walk_size(p)
            path += "/"
        else:
            return
        left.append({"path": path, "why": why, "bytes": size, "files": count})

    add(NBK.CACHE, "cache")
    for u in layout.units(root):
        add(f"{u.rel}/{NBK.CACHE}", "cache")
    add(BACKUPS, "backups")
    for g in groups:
        add(g["results"].rstrip("/"), "large results of a common group")
    left_bytes = sum(r["bytes"] for r in left)
    left_files = sum(r["files"] for r in left)
    here_bytes, here_files = _walk_size(root)                          # what is in the folder itself
    return {"runbook": str(root), "patterns": patterns, "left_out": left,
            "left_out_bytes": left_bytes, "left_out_files": left_files,
            "kept_bytes": max(0, here_bytes - (left_bytes - outside[0])),
            "kept_files": max(0, here_files - (left_files - outside[1])),
            "large_groups": groups}


def exclude_file(found):
    """The text of the rsync exclude file for the answer of `rules`."""
    name = Path(found["runbook"]).name
    out = [f"# What a copy of the Runbook {name} to another computer leaves out.",
           "# Written by `cartoagent runbook copy-rules`; write it again when the Runbook has grown.",
           "# An rsync exclude file: use it with --exclude-from, copying the Runbook folder itself (a / after "
           "its name).",
           "# Always copied: the pages, the notebooks, results/ of every Item folder and of summary/, review/ "
           "and previews/.", ""]
    for p in found["patterns"]:
        out += [f"# {p['why']}", p["pattern"]]
    return "\n".join(out) + "\n"


def command(found, out=None, dest=None):
    """The rsync command line that makes the copy: with `out` (the exclude file) it names that file, without
    it every pattern is given as an option. `dest` is where to copy to (default: a placeholder to replace)."""
    root = Path(found["runbook"])
    target = (dest or f"{DEST}/{root.name}").rstrip("/") + "/"
    parts = ["rsync", "-a"]
    if out:
        parts.append(f"--exclude-from={out}")
    else:
        parts += [f"--exclude={p['pattern']}" for p in found["patterns"]]
    return " ".join(shlex.quote(p) for p in parts + [str(root) + "/", target])


def size_text(n):
    mb = n / 1024 ** 2
    return f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"
