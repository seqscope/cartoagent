"""The review page: one local HTML page for the images of display items that wait to be accepted.

In the notebook layout a new item has no kept image until `cartoagent figures accept`: its results/ is empty and
the new image sits in the item's cache (cache/rebuilt/ as the item types it, <Runbook>/cache/items/<name>/rebuilt/
on the disk). With several items the images to look at are in as many folders. `cartoagent figures review` puts
them on one page, `<Runbook>/review/index.html`.

The page is for looking only. It is not one of the three pages of a Runbook (ADR 0018): it lies in review/
(ADR 0021), which is copied with the Runbook folder but never tracked, committed, copied by `runbook promote` or
read by the docs site, and nothing uploads it. It is written only by `figures review`; no other command brings
it up to date. The cache is not copied with a Runbook, so the page shows a new image from a copy of its own,
review/images/<item>/<file>, written with the page (`_copy_shown`): a copy of the Runbook without its cache
still shows what waits to be accepted. Accepting is done where the cache is.

    REVIEW_PAGE                 'review/index.html', relative to the Runbook
    item_state(root, item)      one item as it is on the disk now: its state, the images and what to type
    states(root, names=None)    the same for every item of the notebook layout (or the named ones)
    recorded_waiting(root)      the names of the items whose item.json says they wait (for the Front page)
    front_note(root, meta)      the note of the Front page while an item waits, else ''
    print_size(path)            {px, dpi, mm} of an image file
    captions(root)              {item name: {id, title, caption, source}} from summary/claims.yaml
    summary_line(rows)          "3 display items: 2 wait ..."
    render(root, rows, references, runbook, written)   the text of the page
    write(root, names=None, references=())              write the page; returns what the command returns

The states are decided the way `figures verify` decides them, with its own functions and without a run: the
newest rebuild is the one the notebook's run file names (`item_notebook._Rebuild`), the kept image is compared
with it pixel by pixel (`item_notebook._compare`, which also writes or takes away the difference image in the
item's cache/, as `figures verify` does), and a kept image that was replaced without `figures accept` is told
by `item_notebook.kept_changed`. Nothing in results/ and no item.json is changed.

`figures verify` compares the item's image alone, and so does the state. `figures accept` copies every file of
the rebuild, so the page also shows the other PNG images the rebuild holds whose pixels are not those of the kept
file (`others` of a row), and names the other files that would be copied.

    state            in plain words                                      waits for the user
    new              new, never accepted                                 yes
    kept-missing     the kept image is missing from results/             yes (an image was accepted, its file is gone)
    differs          differs from the kept image                         yes
    kept-changed     the image in results/ is not the accepted one       yes
    same             same as the kept image                              no
    no-rebuild       no rebuilt image yet                                no (there is nothing to look at)
    unreadable       the item could not be read                          no

Images are referenced by relative path, not embedded: print-size images of many items would make a page of
hundreds of megabytes. The paths stay right while the page stays where it was written, because every image it
shows lies in the same Runbook folder and outside the cache: the kept images in the items' results/, the new
images as copies in review/images/<item>/, the difference images in review/, and each `--reference` image as a
copy in review/reference/.
"""

import datetime as _dt
import json
import os
import posixpath
import shutil
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout
from cartoagent.record_index import ITEMS_DIR

REVIEW_PAGE = f"{NBK.REVIEW}/index.html"            # layout.review_page, relative to the Runbook
REFERENCE_DIR = f"{NBK.REVIEW}/reference"
COMMAND = "cartoagent figures review"
WAITING = ("new", "kept-missing", "differs", "kept-changed")
ORDER = ("new", "kept-missing", "differs", "kept-changed", "same", "no-rebuild", "unreadable")
WORDS = {"new": "new, never accepted",
         "kept-missing": "the kept image is missing from results/",
         "differs": "differs from the kept image",
         "kept-changed": "the image in results/ is not the accepted one",
         "same": "same as the kept image",
         "no-rebuild": "no rebuilt image yet",
         "unreadable": "could not be read"}
# item.json states (written by `figures add | verify | accept`, tracked) that mean the item waits
RECORDED_WAITING = ("unchecked", "differs", "kept-changed")
ACCEPT_RULE = ("Accepting is done only on the user's word: the agent runs the accept line of an item only after "
               "the user looked at its image and said it is the one they mean.")
SHOWN_IN_BROWSER = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def _N():
    from cartoagent import item_notebook
    return item_notebook


def _reach(root):
    """How a command line names this Runbook (cartoagent.runbook.reach), else its full path."""
    try:
        from cartoagent import runbook as rbmod
        return rbmod.reach(root)
    except Exception:                                   # noqa: BLE001
        import shlex
        return shlex.quote(str(root))


# ------------------------------------------------------------------------------------------------ one image

def print_size(path):
    """{"px": [w, h], "dpi": n or None, "mm": [w, h] or None} of an image file; None when it cannot be read.
    The dpi is the one stored in the file (what a print shop and a page layout program use for its size)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            dpi = im.info.get("dpi")
    except Exception:                                   # noqa: BLE001  (not an image Pillow reads)
        return None
    out = {"px": [int(w), int(h)], "dpi": None, "mm": None}
    try:
        dx, dy = float(dpi[0]), float(dpi[1])
        if dx > 0 and dy > 0:
            out["dpi"] = round(dx) if abs(dx - round(dx)) < 0.01 else round(dx, 1)
            out["mm"] = [round(w / dx * 25.4, 1), round(h / dy * 25.4, 1)]
    except (TypeError, ValueError, IndexError):
        pass
    return out


def size_words(size):
    """"89.0 x 60.2 mm at 600 dpi (2102 x 1422 px)", or the pixels alone when the file stores no dpi."""
    if not size:
        return "size not read"
    px = f"{size['px'][0]} × {size['px'][1]} px"
    if not size.get("mm"):
        return f"{px}; the file stores no dpi, so it has no print size"
    return f"{size['mm'][0]:g} × {size['mm'][1]:g} mm at {size['dpi']:g} dpi ({px})"


# ------------------------------------------------------------------------------------------------ captions

def _figure_files(root):
    """{figure id: file relative to the Runbook} as the Report notebook named them: the working file of its
    last run first (summary/cache/summary.collected.json), then summary/sources.json of the last export."""
    out = {}
    try:
        from cartoagent.report import shapes
        f = shapes.files(root)
    except Exception:                                   # noqa: BLE001
        return out
    for key, lst, name in (("collected", "figures", "path"), ("sources", "entries", "file")):
        try:
            rows = json.loads(f[key].read_text(encoding="utf-8")).get(lst) or []
        except (OSError, ValueError, AttributeError):
            continue
        for r in rows:
            if isinstance(r, dict) and r.get("id") is not None and isinstance(r.get(name), str) \
                    and r.get("kind") in (None, "figure", "image", "flow", "sankey"):
                out.setdefault(str(r["id"]), r[name])
    return out


def captions(root):
    """{item name: {"id", "title", "caption", "source"}} for the display items a figure of summary/claims.yaml
    belongs to. A figure belongs to an item when the Report notebook shows a file of the item's folder under
    that id, or, when the Report notebook was not run yet, when the id is the item's name (with or without its
    two-digit number). Read leniently: a claims.yaml that cannot be read gives {}."""
    root = Path(root)
    try:
        import yaml
        from cartoagent.report import shapes
        raw = yaml.safe_load(shapes.files(root)["claims"].read_text(encoding="utf-8"))
    except Exception:                                   # noqa: BLE001  (no claims.yaml, or not YAML)
        return {}
    figs = raw.get("figures") if isinstance(raw, dict) else None
    if not isinstance(figs, dict):
        return {}
    files = _figure_files(root)
    names = [d.name for d in sorted((root / ITEMS_DIR).iterdir()) if d.is_dir()] if (root / ITEMS_DIR).is_dir() \
        else []
    out = {}
    for fid, words in figs.items():
        if not isinstance(words, dict) or not (words.get("caption") or words.get("title")):
            continue
        fid = str(fid)
        parts = str(files.get(fid) or "").split("/")
        name = parts[1] if len(parts) > 2 and parts[0] == ITEMS_DIR else None
        if name is None:
            name = next((n for n in names if n == fid or n[3:] == fid and n[:2].isdigit() and n[2] == "-"), None)
        if name and name not in out:
            out[name] = {"id": fid, "title": words.get("title"), "caption": words.get("caption"),
                         "source": "summary/claims.yaml"}
    return out


def _caption_file(folder, image):
    """The caption file a plot command wrote beside the image (`x.panel.png` -> `x.panel.caption.md`, else
    `x.caption.md`), in cache/rebuilt/ first, then in results/: (text, path relative to the item) or None."""
    N = _N()
    tail = image[len(N.RESULTS) + 1:]
    stem = tail[:-len(".png")] if tail.lower().endswith(".png") else tail
    tries = [stem + ".caption.md"] + ([stem.rsplit(".", 1)[0] + ".caption.md"] if "." in posixpath.basename(stem)
                                      else [])
    for base in (N.REBUILT, N.RESULTS):
        for t in tries:
            p = Path(folder) / base / t
            try:
                text = p.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if text:
                return text, f"{base}/{t}"
    return None


# ------------------------------------------------------------------------------------------------ the states

def recorded_waiting(root):
    """The names of the items of the notebook layout whose item.json says they wait for the user: a new item
    with no kept image (`unchecked`), one whose last check found other pixels (`differs`), one whose kept image
    was replaced without `figures accept`. Read from tracked files only, and nothing is compared."""
    try:
        items = _N().list_items(root)
    except Exception:                                   # noqa: BLE001
        return []
    return [i["name"] for i in items if i.get("status", "unchecked") in RECORDED_WAITING]


def item_state(root, item, runbook=None):
    """One item of the notebook layout as it is on the disk now. `item`: its item.json as a dict (with `name`).
    `runbook`: how the command lines name the Runbook (default: `cartoagent.runbook.reach`).

    Returns {"name", "title", "figure", "state" (a key of WORDS), "words", "waits", "detail" (one more
    sentence or None), "image" (`results/x.png`, relative to the item, or None), "kept", "rebuilt",
    "difference" (paths relative to the Runbook; None when the file is not there), "pixels_differ",
    "pixels_total", "size" (print_size of the rebuilt image, else of the kept one), "rebuild_problem" (why
    `figures accept` would refuse the rebuild as it is, or None), "commands": [{"line", "what"}], "others"
    (the other PNG images of the rebuild whose pixels are not those of the kept file: [{"file", "rebuilt",
    "kept", "state": 'new' | 'differs', "size"}]), "also_copied" (the names of the other files `figures accept`
    would copy)}. "shown" (of the row and of each of `others`) is None here; `write` sets it to the copy of the
    new image the page shows (review/images/<item>/<file>, relative to the Runbook)."""
    N = _N()
    from cartoagent.notebook import parse
    root = Path(root).resolve()
    name = item["name"]
    folder = root / ITEMS_DIR / name
    rb_name = runbook or _reach(root)
    verify = {"line": f"cartoagent figures verify {name} --runbook {rb_name}",
              "what": "runs the item's notebook again and compares; changes nothing in results/"}
    accept = {"line": f"cartoagent figures accept {name} --runbook {rb_name}",
              "what": "makes the new image the kept image; only on the user's word"}
    row = {"name": name, "title": item.get("title"), "figure": item.get("figure"), "state": None, "words": None,
           "waits": False, "detail": None, "image": None, "kept": None, "rebuilt": None, "shown": None,
           "difference": None,
           "pixels_differ": None, "pixels_total": None, "size": None, "rebuild_problem": None, "commands": [],
           "others": [], "also_copied": []}

    def done(state, detail=None, commands=()):
        row.update(state=state, words=WORDS[state], waits=state in WAITING, detail=detail,
                   commands=list(commands))
        shown = row["rebuilt"] or row["kept"]
        row["size"] = print_size(root / shown) if shown else None
        return row

    try:
        notebook = N._item_notebook(folder, item)
        decl = parse.declaration(parse.read(notebook))
        if decl.problem:
            raise UserFixableError(f"{item['notebook']}: {decl.problem}")
        image = N._image_of(decl, item)
        if not image:
            raise UserFixableError(f"{item['notebook']}: its makes list names no PNG under results/ (the item's "
                                   "image)")
        rb = N._Rebuild(root, notebook)
    except Exception as e:                              # noqa: BLE001  (one item never stops the page)
        return done("unreadable", f"{type(e).__name__}: {e}")
    row["image"] = image
    rel = lambda p: Path(p).resolve().relative_to(root).as_posix()      # noqa: E731
    kept = folder / image
    if kept.is_file():
        row["kept"] = rel(kept)
    rebuilt = rb.path(image)
    from_run = rebuilt is not None and rebuilt.is_file()
    if not from_run:                                    # written by hand, or by a run its run file does not name
        rebuilt = folder / N.REBUILT / image[len(N.RESULTS) + 1:]
    if not rebuilt.is_file():
        return done("no-rebuild", "The item's notebook has not written its image to cache/rebuilt/ on this "
                                  "computer." + (" The kept image is shown." if row["kept"] else ""), [verify])
    row["rebuilt"] = rel(rebuilt)
    problem = rb.problem or (None if from_run else "no clean run of the notebook wrote this file")
    if not problem:
        try:
            problem = rb.changed_since()
        except Exception as e:                          # noqa: BLE001
            problem = f"what the run read could not be checked ({type(e).__name__}: {e})"
    row["rebuild_problem"] = problem
    if from_run:
        row["others"], row["also_copied"] = _other_files(root, folder, rb, image)
    # `figures accept` refuses a rebuild that is not of the notebook and the inputs as they are now
    take = [accept] if not problem else [verify, dict(accept, what=accept["what"] + "; refused until the line "
                                                                                  "above has run")]
    if not kept.is_file():
        was = (item.get("image") or {}).get("pixel_sha256")
        if was or item.get("accepted"):
            # an image was accepted before and its file is gone: never called new
            same = None
            try:
                same = bool(was) and N._items().pixel_digest(rebuilt)[0] == was
            except Exception:                           # noqa: BLE001
                pass
            return done("kept-missing",
                        f"An image of this item was accepted, but {ITEMS_DIR}/{name}/{image} is not there. "
                        + ("The rebuilt image has the same pixels as the accepted one. " if same else
                           "The rebuilt image does not have the pixels of the accepted one. ")
                        + "Put the kept file back (from version control, or `cartoagent notebook backup --restore "
                          "STAMP`), or accept the rebuilt image on the user's word.", take)
        return done("new", "There is no kept image yet: results/ of the item is empty until the image is "
                           "accepted.", take)
    changed = N.kept_changed(folder, item)
    if changed:               # as `figures verify`: never compared with an image nobody accepted
        return done("kept-changed", changed, [verify, dict(accept, what=accept["what"] + "; after the line above")])
    try:
        cmp = N._compare(folder, name, kept, rebuilt)
    except Exception as e:                              # noqa: BLE001
        return done("unreadable", f"the two images could not be compared ({type(e).__name__}: {e})", [verify])
    row.update(pixels_differ=cmp.get("pixels_differ"), pixels_total=cmp.get("pixels_total"))
    if cmp["identical"]:
        said = f"0 of {cmp['pixels_total']} pixels differ."
        if row["others"]:
            n = len(row["others"])
            other = "1 other image of the item is" if n == 1 else f"{n} other images of the item are"
            return done("same", f"{said} But {other} not as kept (shown below): `figures verify` compares the "
                                "item's image alone, and `figures accept` copies every file of the rebuild.", take)
        if problem:
            return done("same", f"{said} The comparison is with a rebuild that is not of the notebook and its "
                                "inputs as they are now, so a new run may give another image.", [verify])
        return done("same", f"{said} Nothing to accept.")
    row["difference"] = N.difference_path(name, cmp["side_by_side"]) if cmp.get("side_by_side") else None
    how = (f"{cmp['pixels_differ']} of {cmp['pixels_total']} pixels differ" if cmp.get("pixels_differ") is not None
           else f"the sizes differ ({cmp.get('message')})")
    return done("differs", how[:1].upper() + how[1:] + ". The kept image is not changed until the new one is "
                                                       "accepted.", take)


def _other_files(root, folder, rb, image):
    """What else the rebuild `rb` holds besides the item's image, which `figures accept` would copy with it:
    (others, also_copied). others: the PNG images whose pixels are not those of the kept file, as
    [{"file" (`results/x.png`), "rebuilt", "kept" (relative to the Runbook; kept None when there is none),
    "state": 'new' | 'differs', "size"}]; also_copied: the names (`results/x`) of every other file. Files that
    are no PNG are named only: a PDF made again seldom has the same bytes."""
    N = _N()
    others, names = [], []
    for name, (path, _sha, _step) in sorted(rb.writes.items()):
        new = Path(root) / path
        if name == image or not new.is_file():
            continue
        names.append(name)
        if not name.lower().endswith(".png"):
            continue
        old = Path(folder) / name
        try:
            if old.is_file() and N._items().pixel_digest(old)[0] == N._items().pixel_digest(new)[0]:
                continue
        except Exception:                               # noqa: BLE001
            pass
        others.append({"file": name, "rebuilt": path, "shown": None, "state": "differs" if old.is_file() else "new",
                       "kept": f"{ITEMS_DIR}/{Path(folder).name}/{name}" if old.is_file() else None,
                       "size": print_size(new)})
    return others, names


def states(root, names=None, runbook=None):
    """`item_state` for every item of the notebook layout, in folder order; `names`: only these (a name may be
    given without its two-digit number). Raises UserFixableError when the Runbook has no such item or a name
    is not one."""
    N = _N()
    root = Path(root).resolve()
    items = N.list_items(root)
    if not items:
        raise UserFixableError(f"no display items of the notebook layout in {root / ITEMS_DIR} (make one with "
                               "`cartoagent notebook new --item NAME`, then `cartoagent figures add --item NAME`)")
    if names:
        have = {i["name"]: i for i in items}
        want = []
        for n in names:
            hit = n if n in have else next((h for h in have if h[3:] == n and h[:2].isdigit() and h[2] == "-"),
                                           None)
            if hit is None:
                raise UserFixableError(f"--items {n}: no display item of the notebook layout of that name in "
                                       f"{root / ITEMS_DIR} (there: {', '.join(have)})")
            if hit not in want:
                want.append(hit)
        items = [have[n] for n in want]
    runbook = runbook or _reach(root)
    return [item_state(root, i, runbook=runbook) for i in items]


def summary_line(rows):
    """"3 display items: 2 wait to be accepted (1 new, never accepted; 1 differs from the kept image); 1 same
    as the kept image"."""
    n = len(rows)
    count = lambda keys: [f"{k} {WORDS[s]}" for s in keys                 # noqa: E731
                          if (k := sum(1 for r in rows if r["state"] == s))]
    wait = sum(1 for r in rows if r["waits"])
    head = f"{n} display item{'' if n == 1 else 's'}: "
    waiting = (f"{wait} wait{'s' if wait == 1 else ''} to be accepted (" + "; ".join(count(WAITING)) + ")") \
        if wait else "none waits to be accepted"
    rest = count([s for s in ORDER if s not in WAITING])
    return head + waiting + ("; " + "; ".join(rest) if rest else "")


# ------------------------------------------------------------------------------------------------ the Front page

def front_note(root, meta=None):
    """The note of the Front page while a display item waits to be accepted, as HTML; '' when none waits. It
    links the review page and gives the line that writes it. Decided from item.json alone (tracked), so the
    same files give the same Front page. Left out of a promoted Runbook and of one in the public folder: the
    review page lies in review/, which is never copied there."""
    from cartoagent.pages import FRONT_PAGE, style
    from cartoagent.pages.links import rel_href
    from cartoagent.pages.markdown import escape
    if isinstance(meta, dict) and meta.get("promoted"):
        return ""
    names = recorded_waiting(root)
    if not names:
        return ""
    try:
        from cartoagent import runbook as rbmod
        if rbmod.location_of(root) == "public":
            return ""
    except Exception:                                   # noqa: BLE001
        pass
    n = len(names)
    shown = ", ".join(names[:6]) + (f" and {n - 6} more" if n > 6 else "")
    one = n == 1
    return (f'<p class="draftnote"><b>{n} display item{"" if one else "s"} wait{"s" if one else ""} to be '
            f"accepted</b> ({escape(shown)}). Until a new image is accepted, the item's <code>results/</code> "
            "folder does not hold it. The images to look at are on one page, the review page: "
            f'<a href="{escape(rel_href(FRONT_PAGE, REVIEW_PAGE))}">{escape(REVIEW_PAGE)}</a>. That page is '
            "not kept in git; when the link opens nothing, or after an image changed, write it again by typing "
            "this in a terminal on the computer that ran the notebooks, in the folder that holds this page: "
            f"{style.copy_control(COMMAND)}</p>")


# ------------------------------------------------------------------------------------------------ the page

CSS = """
.sub { color: var(--muted); margin-top: 0; }
.summary { font-size: 1.05rem; }
.rule { border: 1px solid var(--border); border-left: 4px solid var(--warn); border-radius: 6px;
  background: var(--surface); padding: .5rem .8rem; }
.badge { display: inline-block; font-size: .78rem; font-weight: 600; padding: .05rem .55rem; border-radius: 999px;
  background: var(--open-bg); color: var(--open); margin-left: .5rem; vertical-align: .15em; white-space: nowrap; }
.badge.new, .badge.kept-missing, .badge.differs, .badge.kept-changed { background: var(--warn-bg); color: var(--warn); }
.badge.same { background: var(--ok-bg); color: var(--ok); }
.badge.unreadable { background: var(--bad-bg); color: var(--bad); }
.toc { list-style: none; padding-left: 0; }
.toc li { margin: .15rem 0; }
.item { border-top: 2px solid var(--border); padding: .4rem 0 1rem; }
.item h2 { margin-top: .8rem; }
.facts { color: var(--muted); font-size: .92rem; }
.pics { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; margin: .6rem 0; }
.pics.one { grid-template-columns: 1fr; }
figure { margin: 0; }
figure img { display: block; background: #fff; border: 1px solid var(--border); border-radius: 4px; }
figcaption { color: var(--muted); font-size: .88rem; margin-top: .25rem; overflow-wrap: anywhere; }
figcaption b { color: var(--text); }
.caption { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: .4rem .8rem;
  margin: .6rem 0; }
.caption .from { color: var(--muted); font-size: .85rem; }
.cmd { margin: .35rem 0; }
.cmd .what { color: var(--muted); font-size: .9rem; margin-left: .3rem; }
""".strip()


def _href(target):
    from cartoagent.pages.links import rel_href
    return rel_href(REVIEW_PAGE, target)


def _picture(root, rel, label, note=None, shown=None):
    """One image of the page: shown at the width of its column, a click opens the file itself. `rel` is the
    file the text names; `shown` is the file the page shows in its place (the copy in review/images/ of an image
    that lies in the cache), when there is one."""
    from cartoagent.pages import style
    from cartoagent.pages.markdown import escape
    size = style.image_size(Path(root) / (shown or rel))
    wh = f' width="{size[0]}" height="{size[1]}"' if size else ""
    href = escape(_href(shown or rel))
    return (f'<figure><a href="{href}"><img src="{href}" alt="{escape(label)}"{wh} loading="lazy"></a>'
            f"<figcaption><b>{escape(label)}</b>: <code>{escape(rel)}</code>"
            + (f"<br>{escape(note)}" if note else "") + "</figcaption></figure>")


def _item_html(root, row, caption):
    from cartoagent.pages import style
    from cartoagent.pages.markdown import escape, inline, to_html
    name, state = row["name"], row["state"]
    out = [f'<section class="item" id="item-{escape(name)}">',
           f'<h2>{escape(name)}<span class="badge {escape(state)}">{escape(row["words"])}</span></h2>']
    facts = []
    if row.get("title"):
        facts.append(inline(str(row["title"])))
    if row.get("figure"):
        facts.append(f"figure <code>{escape(row['figure'])}</code>")
    if row["rebuilt"] or row["kept"]:
        facts.append("print size: " + escape(size_words(row["size"])))
    if facts:
        out.append(f'<p class="facts">{" · ".join(facts)}</p>')
    if row.get("detail"):
        out.append(f"<p>{escape(row['detail'])}</p>")
    if row.get("rebuild_problem") and row["rebuilt"]:
        out.append("<p>The rebuilt image is not of the notebook and its inputs as they are now "
                   f"({escape(row['rebuild_problem'])})"
                   + (", so it cannot be accepted as it is.</p>" if state != "same" else ".</p>"))
    pics = []
    if state == "same":
        pics.append(_picture(root, row["kept"], "Kept image (the rebuilt one has the same pixels)"))
    else:
        if row["rebuilt"]:
            pics.append(_picture(root, row["rebuilt"], "New image (the newest rebuild)", shown=row.get("shown")))
        if row["kept"]:
            pics.append(_picture(root, row["kept"], "Kept image"))
    if pics:
        out.append(f'<div class="pics{" one" if len(pics) == 1 else ""}">{"".join(pics)}</div>')
    if row.get("difference") and (Path(root) / row["difference"]).is_file():
        out.append('<div class="pics one">'
                   + _picture(root, row["difference"], "Difference image",
                              "left to right: kept, new, and the pixels that differ in magenta over the kept image "
                              "in grey") + "</div>")
    for o in row.get("others") or []:
        words = "new, never accepted" if o["state"] == "new" else "differs from the kept file"
        out.append(f'<p class="facts">Another image of this item, <code>{escape(o["file"])}</code>: {words} · '
                   f'print size: {escape(size_words(o["size"]))}</p>')
        both = [_picture(root, o["rebuilt"], "New image (the newest rebuild)", shown=o.get("shown"))]
        if o.get("kept"):
            both.append(_picture(root, o["kept"], "Kept image"))
        out.append(f'<div class="pics{" one" if len(both) == 1 else ""}">{"".join(both)}</div>')
    if row.get("also_copied") and any(c["line"].split()[2:3] == ["accept"] for c in row["commands"]):
        out.append('<p class="facts">Accepting also copies the other files of the rebuild into '
                   "<code>results/</code>: "
                   + ", ".join(f"<code>{escape(f)}</code>" for f in row["also_copied"]) + ".</p>")
    if caption and (caption.get("caption") or caption.get("title")):
        head = f"<b>{inline(str(caption['title']))}</b> " if caption.get("title") else ""
        body = to_html(str(caption["caption"]), heading_shift=3) if caption.get("caption") else ""
        fid = f", figure <code>{escape(caption['id'])}</code>" if caption.get("id") else ""
        out.append(f'<div class="caption"><p class="from">Caption (<code>{escape(caption["source"])}</code>{fid})'
                   f"</p>{head}{body}</div>")
    for c in row["commands"]:
        out.append(f'<p class="cmd">{style.copy_control(c["line"])}<span class="what">{escape(c["what"])}</span></p>')
    if state in WAITING:
        out.append(f'<p class="facts">{escape(ACCEPT_RULE)}</p>')
    out.append("</section>")
    return "\n".join(out)


def render(root, rows, references=(), runbook=None, written=None, item_captions=None):
    """The text of the review page. rows: what `states` gave; references: [{"file": path relative to the
    Runbook, "name": the name the user gave}]; runbook: its name for the title; written: the date and time as
    text; item_captions: {item name: {id, title, caption, source}} (default: `captions(root)` and, for an item
    without one, the caption file beside its image)."""
    from cartoagent.pages import style
    from cartoagent.pages.markdown import escape
    root = Path(root).resolve()
    runbook = runbook or root.name
    caps = dict(captions(root) if item_captions is None else item_captions)
    for r in rows:
        if r["name"] not in caps and r.get("image"):
            found = _caption_file(root / ITEMS_DIR / r["name"], r["image"])
            if found:
                caps[r["name"]] = {"id": None, "title": None, "caption": found[0],
                                   "source": f"{ITEMS_DIR}/{r['name']}/{found[1]}"}
    wait = [r for r in rows if r["waits"]]
    body = [f"<style>\n{CSS}\n</style>",
            "<h1>Images waiting to be accepted</h1>",
            f'<p class="sub">Runbook <code>{escape(runbook)}</code>'
            + (f" · written {escape(written)}" if written else "")
            + f" · a page for looking only (<code>{escape(REVIEW_PAGE)}</code>): it is copied with the Runbook "
              "folder but never committed, promoted or uploaded, and shows the images as they were when it was "
              "written. A new image is shown from a copy in <code>review/images/</code>; the file that "
              "<code>figures accept</code> takes is the one named under it.</p>",
            f'<p class="summary"><b>{escape(summary_line(rows))}.</b></p>',
            f'<p class="rule">{escape(ACCEPT_RULE)} To write this page again after an image changed: '
            f"{style.copy_control(COMMAND + ' --runbook ' + _reach(root))}</p>"]
    if len(rows) > 1:
        lis = "".join(f'<li><a href="#item-{escape(r["name"])}">{escape(r["name"])}</a>'
                      f'<span class="badge {escape(r["state"])}">{escape(r["words"])}</span></li>' for r in rows)
        body.append(f'<ul class="toc">{lis}</ul>')
    if references:
        body.append('<section class="item" id="reference"><h2>Reference images</h2>'
                    '<p class="facts">Given with <code>--reference</code>, to compare the items with; copies in '
                    f"<code>{escape(REFERENCE_DIR)}/</code>.</p>")
        for ref in references:
            if ref["file"].lower().endswith(SHOWN_IN_BROWSER):
                body.append('<div class="pics one">' + _picture(root, ref["file"], ref["name"]) + "</div>")
            else:                                       # a PDF or TIFF: a browser shows no such file as a picture
                body.append(f'<p><a href="{escape(_href(ref["file"]))}">{escape(ref["name"])}</a> '
                            '<span class="facts">(not a format a web browser shows inside a page; the link opens '
                            "the file)</span></p>")
        body.append("</section>")
    body += [_item_html(root, r, caps.get(r["name"])) for r in rows]
    title = f"Review: {len(wait)} of {len(rows)} wait · {runbook}"
    return "\n".join([
        f"<!-- A working page written by cartoagent ({COMMAND}). Local only: never commit, promote or upload it. -->",
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(title)}</title>",
        f"<script>\n{style.THEME_SCRIPT}\n</script>",       # the theme, before the page is drawn; it shows the button
        f"<style>\n{style.CSS}\n</style>", "</head>", "<body>",
        str(style.top_bar(REVIEW_PAGE, None, report=(root / _report_page()).is_file())),
        "<main>", "\n".join(body), "</main>",
        f'<footer class="foot">cartoagent wrote this page ({escape(COMMAND)}). It is written again only by that '
        "command, so an edit here would be lost.</footer>",
        f"<script>\n{style.SCRIPT}\n</script>", "</body>", "</html>", ""])


def _report_page():
    from cartoagent.pages import REPORT_PAGE
    return REPORT_PAGE


# ------------------------------------------------------------------------------------------------ writing

def _copy_references(root, references):
    """Copy each reference image into review/reference/ (emptied first: the folder is this command's own),
    as `<n>-<file name>`. Returns [{"file": relative to the Runbook, "name": as given, "source": full path}]."""
    dest = Path(root) / REFERENCE_DIR
    paths = []
    for r in references or ():
        p = Path(os.path.expanduser(str(r)))
        if not p.is_file():
            raise UserFixableError(f"--reference {r}: no such file")
        paths.append(p.resolve())
    # copied to a folder beside it first, so that a reference given from the folder itself (the copy an earlier
    # page shows) is read before the folder is emptied
    new = dest.with_name(dest.name + ".new")
    if new.exists():
        shutil.rmtree(new)
    out = []
    for i, p in enumerate(paths, 1):
        new.mkdir(parents=True, exist_ok=True)
        name = p.name
        if p.parent == dest.resolve() and len(name) > 3 and name[:2].isdigit() and name[2] == "-":
            name = name[3:]                             # the number an earlier page gave it
        to = f"{i:02d}-{name}"
        shutil.copyfile(p, new / to)
        out.append({"file": f"{REFERENCE_DIR}/{to}", "name": name,
                    "source": str(dest / to) if p.parent == dest.resolve() else str(p)})
    if dest.is_dir():
        shutil.rmtree(dest)
    if new.is_dir():
        new.rename(dest)
    return out


def _copy_shown(root, rows, every_item):
    """Copy the new images the page shows out of the cache, into review/images/<item>/ (`layout.review_image`),
    and set "shown" of each row and of each of its `others` to the copy (relative to the Runbook). The folder of
    each item of `rows` is emptied first, so it holds only what the page shows now: the new image of an item
    whose state is not 'same', and its other images that are not as kept. every_item: `rows` are all items of
    the Runbook, so the folder of any other name (an item that was removed) is taken away too."""
    root = Path(root).resolve()
    images = layout.review_image(root, "x", "x").parent.parent
    if every_item and images.is_dir():
        have = {r["name"] for r in rows}
        for d in images.iterdir():
            if d.name not in have:
                shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)
    for r in rows:
        shutil.rmtree(images / r["name"], ignore_errors=True)
        r["shown"] = None
        want = [r] if r.get("rebuilt") and r["state"] != "same" else []
        for holder in want + list(r.get("others") or []):
            holder["shown"] = None
            src = root / holder["rebuilt"]
            below = layout.rebuilt_name(f"{ITEMS_DIR}/{r['name']}", holder["rebuilt"]) or src.name
            dest = layout.review_image(root, r["name"], below.replace("/", NBK.PREVIEW_SEP))
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
            except OSError:
                continue                                # not copied: the page shows the file where it is
            holder["shown"] = dest.relative_to(root).as_posix()


def write(root, names=None, references=(), runbook=None):
    """Write the review page of the Runbook folder `root`. names: only these items; references: image files to
    show at the top. Returns {"page", "runbook", "items": [item_state rows], "waiting": [names], "summary",
    "references", "written": whether the bytes changed}. The new images the page shows are copied into
    review/images/ (`_copy_shown`). Changes nothing in results/ and no item.json."""
    from cartoagent.pages import write_text
    root = Path(root).resolve()
    rows = states(root, names, runbook=runbook)
    refs = _copy_references(root, references)
    _copy_shown(root, rows, every_item=not names)
    page = root / REVIEW_PAGE
    text = render(root, rows, refs, runbook=root.name,
                  written=_dt.datetime.now().isoformat(sep=" ", timespec="minutes"))
    changed = write_text(page, text)
    return {"page": str(page), "runbook": root.name, "items": rows, "waiting": [r["name"] for r in rows if r["waits"]],
            "summary": summary_line(rows), "references": refs, "written": changed}
