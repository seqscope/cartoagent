"""From what the Report notebook collected to what today's renderer draws.

A Clean run of the Report notebook writes down what its cells found (`summary/cache/summary.collected.json`:
the numbers as shown, the figures, flows and tables, the Judgement files). The words are in
`summary/claims.yaml`. `to_spec` puts the two together as today's `spec.Spec` and resolved numbers, so that
`cartoagent.report.render.render` draws the page of this route with the code that draws every other page.
Nothing here runs a notebook or writes a file. The shapes are in `cartoagent.report.shapes`.

    read_collected(root)        the collected file as a dict (UserFixableError when it is missing or malformed)
    to_spec(root)               (spec, numbers, problems)

What `to_spec` builds:

  - `spec.path` is claims.yaml (the renderer prints it and `history.save` copies it as the round's spec);
    `spec.base` is the Runbook folder, which every path of the collected file is relative to.
  - `spec.numbers` are the cells' sources (table, row, column); the resolved numbers are the collected ones,
    as the cells showed them. The tables are not read again to get a value: when a table gives another value
    now than the cell collected, that is an error ("export again").
  - `spec.items` are the collected figures, flows and tables in the order of their cells, with the title,
    caption and group that claims.yaml gives them. A figure with no caption there gets its `.caption.md`.
  - `spec.claims`, sections, questions, context and lead text come from claims.yaml, in its order.
  - `spec.provenance` lists the Records behind every figure, flow, table and number table: the Record each
    cell found, and the Records of the steps behind the file (`status.made_from`, deep).
  - `spec.commands` stays empty. The notebooks are the commands of this route, and the renderer takes them
    through its Report switch, not as command files (a command file is printed in full, and a notebook file
    is JSON). They are in `spec.notebooks`, in run order.

More names on the returned spec, for `cartoagent.report.export` and the page:

    spec.notebooks      [{"path", "command", "title", "free_code": [{"cell", "code"}], "free_files": [path]}]
    spec.made_by        {id of a figure, flow or listed table: MAKER}
    spec.made_by_file   {table file a number reads (relative to the Runbook): MAKER}, for the tables the page
                        adds by itself
    spec.sources        the entries of summary/sources.json (`cartoagent.pages.source_entry`), not yet ordered
    spec.collected      the collected file as read

    MAKER   {"notebook": path or None,       the notebook that made the file
             "free_code": bool,              made by Free cell code
             "file": path,                   the file, relative to the Runbook
             "made": "step" | "item" | "free cell code" | "no notebook",
             "item": name or None,           the Display item, when the file is its kept image
             "title": text or None,          the title of the notebook, as its first note gives it now
             "cell": n or None,              the number of the cell of that step, as the notebook is now (the
                                             count `cartoagent notebook show` prints, from 0)
             "heading": text or None,        the heading above the step, as the notebook is now
             "step": key or None, "command": text or None,
             "edited_since": bool,           the cell was edited after the step ran
             "steps": n,                     how many steps stand behind the file in its notebook (a panel: 5)
             "rests_on": [path]}             the Judgement files and Names tables the step that wrote a table
                                             read itself (`_Makers._rests_on`)

What goes into summary/sources.json is only what holds until the next export: the file, the notebook, the key
of the step, the command, the item, how it was made, what it rests on, the claims. The heading, the title and
whether a cell was edited are of the notebooks as they are now; they are for the page written now and are
never stored (`source_facts`).
    spec.words          claims.yaml as `claims.load` gave it
    spec.tables         the spec.TableCache the checks filled

Today's checks run on the spec (`spec.check_spec`). What they say is added to what the cells said, each line
once: the cells run the same checks with the same wording.
"""

import glob
import json
from pathlib import Path

from cartoagent import tools
from cartoagent.errors import UserFixableError
from cartoagent.report import claims as C
from cartoagent.report import shapes
from cartoagent.report.spec import Problems, Spec, TableCache, check_spec

EXPORT_AGAIN = "run `cartoagent report export` again"


def export_again(root, first=False):
    """The words "run `cartoagent report export --runbook X` again", with the X that reaches the Runbook `root` from the
    folder the user is in, so that the line can be typed as printed. first=True: as the start of a sentence."""
    from cartoagent import runbook as rbmod
    return f"{'Run' if first else 'run'} `cartoagent report export{rbmod.option(root)}` again"


def read_collected(root):
    """The collected file of the Runbook `root` as a dict. UserFixableError when it is not there, is not JSON
    or does not have its shape."""
    path = shapes.files(root)["collected"]
    if not path.is_file():
        raise UserFixableError(f"{shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE} is not there: the Report notebook "
                               f"has not written down what it found. {export_again(root, first=True)}.")
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"{shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE} cannot be read ({e}); "
                               f"{export_again(root)}") from e
    found = shapes.collected_problems(obj)
    if found:
        raise UserFixableError(f"{shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE} does not have its shape:\n  "
                               + "\n  ".join(found[:20]) + f"\n{export_again(root, first=True)}.")
    return obj


def _title(rows):
    """The heading of a notebook: the first line of its first cell, when that cell is a note."""
    for r in rows:
        if r.get("type") == "code":
            return None
        line = next((ln.strip() for ln in str(r.get("source") or "").splitlines() if ln.strip()), "")
        return line.lstrip("#").strip() or None
    return None


def notebook_rows(root, state):
    """The notebooks of the Runbook in run order, as the Commands part of the page lists them: path (relative
    to the Runbook), the command that runs it (with the short name the other pages and the status use:
    `notebook run 01-regions`), its heading, its Free cell code and the files that code made (the files of its
    makes list that no step wrote)."""
    from cartoagent.notebook import layout, status
    out = []
    for rel in status.graph(root, state)["run_order"]:
        n = state.by_rel[rel]
        free = [{"cell": r["index"], "code": r.get("source") or ""} for r in n.rows if r.get("kind") == "free"]
        made = []
        if free:
            for _, pattern in n.makes_rb:
                files = state.glob(pattern) if layout.has_wildcard(pattern) else \
                    ([pattern] if state.abs(pattern).is_file() else [])
                made += [f for f in files if status.made_from(root, f, state)["kind"] == "free-cell-code"]
        out.append({"path": rel, "command": f"cartoagent notebook run {layout.short_name(root, rel)}",
                    "title": _title(n.rows),
                    "free_code": free, "free_files": sorted(dict.fromkeys(made))})
    return out


def _item(fig, said, root):
    """One collected figure, flow or table as an item of today's spec."""
    fid, kind, path = fig["id"], fig["kind"], fig["path"]
    it = {"id": fid, "kind": kind}
    title = said.get("title")
    if kind == "sankey":
        it["spec"] = path
        if fig.get("image"):
            it["png"] = fig["image"]
        if not title:
            try:
                flow = json.loads((root / path).read_text(encoding="utf-8"))
                title = flow.get("title") if isinstance(flow, dict) else None
            except (OSError, ValueError):
                title = None
    else:
        it["path"] = path
    it["title"] = str(title or Path(path).name)
    caption = said.get("caption") or fig.get("caption")
    if caption:
        it["caption"] = str(caption)
    if said.get("short"):
        it["short"] = str(said["short"])
    if said.get("group"):
        it["group"] = str(said["group"])
    if said.get("wide"):
        it["wide"] = True
    if kind == "table":
        if fig.get("columns"):
            it["columns"] = list(fig["columns"])
        if fig.get("max_rows") is not None:
            it["max_rows"] = int(fig["max_rows"])
    if fig.get("record") and (root / fig["record"]).is_file():
        it["provenance"] = fig["record"]
    return it


def to_spec(root, state=None, collected=None):
    """Today's `spec.Spec`, the resolved numbers (the dict `render.render` takes) and a `spec.Problems`, from
    the collected file and claims.yaml of the Runbook `root`. The module text says what goes where.

    `state`: what `cartoagent.notebook.status.load(root)` gave (read here when None). `collected`: the
    collected file when the caller has read it already. A missing claims.yaml or collected file raises
    UserFixableError; everything else that is wrong is an error or a warning of the returned problems. A
    number collected as MISSING is an error "number <id>: <why>", as `report build` gives it."""
    from cartoagent.notebook import hashing, status
    root = Path(root).resolve()
    f = shapes.files(root)
    pr = Problems()
    words = C.load(f["claims"], pr)
    if collected is None:
        collected = read_collected(root)
    st = state or status.load(root)

    if f["notebook"].is_file() and hashing.code_sha256(f["notebook"]) != collected["code_sha256"]:
        pr.error(f"the code of the Report notebook is not the code that wrote "
                 f"{shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE}; {export_again(root)}")
    if collected["claims_sha256"] is not None and collected["claims_sha256"] != tools.sha256_file(f["claims"]):
        pr.error(f"{shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE} was changed after the Report notebook read it; "
                 f"{export_again(root)}")

    figures = collected["figures"]
    sources = []                                    # the files whose Records the page lists
    for fig in figures:
        sources += [fig["path"]] + ([fig["image"]] if fig.get("image") else [])
    sources += [n["tsv"] for n in collected["numbers"].values() if n.get("tsv")]
    records = [fig["record"] for fig in figures if fig.get("record")]
    for path in dict.fromkeys(sources):
        src = status.made_from(root, path, st, deep=True)
        for s in [src] + list(src.get("behind") or []):
            records += s["records"]
    records = [r for r in dict.fromkeys(records) if (root / r).is_file()]

    raw = {"title": words.get("title") or f"{st.name}: findings", "subtitle": words.get("subtitle"),
           "runbook": st.name, "round": words.get("round"), "date": words.get("date"),
           "summary": words.get("lead"), "context": words.get("context") or {},
           "sections": [dict(s) for s in words.get("sections") or []],
           **{k: words.get(k) for k in shapes.PAGE_KEYS},
           "provenance": [glob.escape(r) for r in records]}
    spec = Spec(f["claims"], raw, root)
    if spec.round is not None and (not isinstance(spec.round, int) or isinstance(spec.round, bool)):
        spec.round = None                           # named by claims.load already

    numbers = {}
    for nid, n in collected["numbers"].items():
        src = {"id": nid, "label": str(n.get("label") or nid), "tsv": n["tsv"], "row": n.get("row"),
               "col": n["col"]}
        src.update({k: n[k] for k in ("format", "unit", "note") if n.get(k) is not None})
        spec.numbers[nid] = src
        numbers[nid] = {"id": nid, "label": src["label"], "note": n.get("note"), "source": n.get("source"),
                        "value": n.get("value"), "display": n["display"], "error": n.get("error")}
    said = words.get("figures") or {}
    spec.items = [_item(fig, said.get(fig["id"]) or {}, root) for fig in figures]
    spec.claims = [dict(c, evidence=[dict(e) for e in c.get("evidence") or []],
                        caveats=list(c.get("caveats") or []), next=list(c.get("next") or []))
                   for c in words.get("claims") or []]
    spec.questions = [dict(q) for q in words.get("questions") or []]
    spec.commands = []

    shown = set(collected["claims"])
    for c in spec.claims:
        if c["id"] not in shown:
            pr.warn(f"claim {c['id']}: no cell of the Report notebook shows it (nb.claim(\"{c['id']}\")), so "
                    "nothing has checked the numbers and figures it cites")
    if not collected["lead"]:
        pr.warn("no cell of the Report notebook shows the lead text (nb.lead()), so nothing has checked what it "
                "cites")

    # today's checks, on the spec; the cells ran the same checks with the same wording, so each line once
    tables = TableCache()
    again = Problems()
    now = check_spec(spec, again, tables)
    for nid, n in numbers.items():
        m = now.get(nid) or {}
        if n["error"] is None and (m.get("error") is not None or m.get("display") != n["display"]):
            again.error(f"number {nid}: its table gives {m.get('display')} now and the Report notebook collected "
                        f"{n['display']}; {export_again(root)}")
    missing = {f"number {nid}: {n['error']}" for nid, n in numbers.items() if n["error"] is not None}
    for line in dict.fromkeys(list(collected["warnings"]) + again.warnings):
        if line not in pr.warnings:
            pr.warn(line)
    for line in dict.fromkeys(list(collected["errors"]) + again.errors):
        # a number that is MISSING now is named once, with the reason the cell collected
        if line.startswith("number ") and line not in missing and \
                any(line.startswith(m.split(": ", 1)[0] + ": ") for m in missing):
            continue
        if line not in pr.errors:
            pr.error(line)

    spec.notebooks = notebook_rows(root, st)
    facts = source_facts(root, collected, words, st)
    spec.made_by, spec.made_by_file, spec.sources = facts["made_by"], facts["made_by_file"], facts["entries"]
    spec.collected, spec.words, spec.tables = collected, words, tables
    return spec, numbers, pr


def missing_numbers(numbers):
    """{id: why} of the resolved numbers that were collected as MISSING."""
    return {nid: n["error"] for nid, n in numbers.items() if n.get("error") is not None}


# ------------------------------------------------------------------------------------------------ what made what

SOURCE_KIND = {"image": "figure", "sankey": "flow", "table": "table"}      # a collected kind, as sources.json names it
_MADE = {"item": "item", "step": "step", "no-step": "step", "free-cell-code": "free cell code",
         "no-notebook": "no notebook"}
ROW_NOT_FOUND = -1                             # the row of a number that could not be read (it is shown as MISSING)


def _rel(path):
    """A path of the collected file in its one written form, or None when it is not inside the Runbook."""
    from cartoagent.pages import links
    return links.normal(str(path)) if path else None


def _names_tables(meta):
    """The Names tables runbook.yaml lists under `names:`, relative to the Runbook."""
    out, todo = set(), [(meta or {}).get("names")]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            todo += list(v.values())
        elif isinstance(v, str) and _rel(v.strip()):
            out.add(_rel(v.strip()))
    return out


class _Makers:
    """What made each file the Report shows or reads, each file worked out once."""

    def __init__(self, root, st):
        self.root, self.st = Path(root), st
        self.names = _names_tables(st.meta)
        self._books, self._found = {}, {}

    def _book(self, notebook):
        from cartoagent.notebook import where
        if notebook not in self._books:
            self._books[notebook] = where.book(self.root, notebook)
        return self._books[notebook]

    def _rests_on(self, path, src, read=None):
        """The Judgement files and Names tables behind one file. `read`: what the step that wrote the file read
        itself, as its run-file entry stores it; only those count then. (The files of `src` also hold the rest
        of the notebook's needs list and everything the steps behind read, so a notebook whose needs list names
        `names/*.tsv` would put every Names table behind each of its tables, also behind one whose step never
        opened a Names table.) Without `read` (a kept file of a Display item, a file no run file names) the
        files of `src` itself are looked at, not those of the files behind it."""
        seen = [path]
        if read is not None:
            seen += list(read)
        else:
            seen += [f.get("path") for f in src.get("files") or []]
        out = []
        for p in seen:
            p = _rel(p)
            if p and p not in out and (p in self.names or self.st.is_judgement(p)):
                out.append(p)
        return sorted(out)

    def of(self, path, fig=None):
        """The MAKER (module text) of one file. `fig`: the collected figure, when a cell showed the file."""
        from cartoagent.notebook import status
        fig = fig or {}
        key = (path, fig.get("notebook"), fig.get("item"))
        if key in self._found:
            return dict(self._found[key])
        src = status.made_from(self.root, path, self.st, deep=True)
        notebook = _rel(fig.get("notebook") or src["notebook"])
        made = _MADE.get(src["kind"], "no notebook")
        if made == "no notebook" and notebook:
            made = "step"                       # its Record names a notebook that no run file lists it under
        shown = fig.get("display_item") if isinstance(fig.get("display_item"), dict) else {}
        item = fig.get("item") or shown.get("name")
        if not item and src["kind"] == "item" and path.startswith("items/"):
            item = path.split("/")[1]
        if item:
            made = "item"
        place, title = None, None
        if notebook:
            book = self._book(notebook)
            place, title = book.of_file(path), book.title
        if notebook and place is None and src["kind"] == "item" and src.get("steps"):
            # the kept image of a Display item is a copy: the item notebook's last step made the image it was
            # copied from, and that step is the place to show
            last = src["steps"][-1]
            if last.get("notebook") == notebook and last.get("key"):
                found = book.of_step({"key": last["key"]})
                if found.get("made"):
                    place = found
        read = None
        if notebook and place is not None and place.get("key"):
            step = next((s for s in book.steps if s.get("key") == place["key"]), None)
            if step is not None:
                read = [f.get("path") for f in step.get("reads") or [] if isinstance(f, dict)]
        command = (place or {}).get("command")
        if isinstance(command, str):
            command = str(tools.mask_machine_paths(command, folder=self.root))
            command = command[len("cartoagent "):] if command.startswith("cartoagent ") else command
        out = {"notebook": notebook, "free_code": src["kind"] == "free-cell-code", "file": path, "made": made,
               "item": str(item) if item else None, "title": title, "cell": (place or {}).get("cell"),
               "heading": (place or {}).get("heading"), "step": (place or {}).get("key"),
               "command": command or None, "edited_since": bool((place or {}).get("edited_since")),
               "steps": len(src.get("steps") or []), "rests_on": self._rests_on(path, src, read)}
        self._found[key] = out
        return dict(out)


def source_facts(root, collected, words, state=None):
    """What made each figure, flow, table and number of the Report, from the collected file, claims.yaml, the
    run files and the notebooks as they are now. Nothing is run and nothing is written.

        {"made_by": {id of a figure, flow or listed table: MAKER},
         "made_by_file": {table file a number reads: MAKER},
         "entries": [one `cartoagent.pages.source_entry` for each figure, flow, table and number id, and one of
                     kind "table file" for each table file a number reads]}

    MAKER is in the module text. A figure or a flow has an empty `rests_on` in its entry: the list is kept for
    tables and numbers, where a reader asks "what would change this value". A table also stands behind the
    claims that quote a number read from its file. The row of a number is the row of data counted from 1 (the
    line under the header is row 1), the same number the cell of the Report notebook prints, the Report page
    prints and `notebook made-by` prints; a number that could not be read has ROW_NOT_FOUND."""
    from cartoagent import pages
    from cartoagent.notebook import status
    root = Path(root).resolve()
    st = state or status.load(root)
    makers = _Makers(root, st)

    by_figure, by_number = {}, {}
    for c in (words or {}).get("claims") or []:
        try:
            quoted = C.quoted(words, c["id"])
        except KeyError:
            continue
        for fid in quoted["figures"]:
            by_figure.setdefault(fid, []).append(c["id"])
        for nid in quoted["numbers"]:
            by_number.setdefault(nid, []).append(c["id"])

    numbers, by_file = [], {}
    for nid, n in (collected.get("numbers") or {}).items():
        src = n.get("source") if isinstance(n.get("source"), dict) else {}
        file = _rel(src.get("tsv") or n.get("tsv"))
        if not file:
            continue
        row = src.get("row_index")
        shown = n.get("display") if n.get("error") is None and n.get("display") is not None else None
        numbers.append((str(nid), file, row + 1 if isinstance(row, int) and row >= 0 else ROW_NOT_FOUND,
                        str(src.get("col") or n.get("col") or ""), shown))
        by_file.setdefault(file, [])
        by_file[file] += [c for c in by_number.get(str(nid), []) if c not in by_file[file]]

    def entry(kind, m, claims, rests=True, **more):
        return pages.source_entry(kind, m["file"], notebook=m["notebook"], step=m["step"], command=m["command"],
                                  item=m["item"], made=m["made"], rests_on=m["rests_on"] if rests else (),
                                  claims=claims, **more)

    made_by, made_by_file, entries = {}, {}, []
    for fig in collected.get("figures") or []:
        path = _rel(fig.get("path"))
        if not path:
            continue
        fid, kind = str(fig["id"]), SOURCE_KIND.get(fig.get("kind"), "figure")
        m = makers.of(path, fig)
        made_by[fid] = m
        claims = list(by_figure.get(fid, []))
        if kind == "table":
            claims += [c for c in by_file.get(path, []) if c not in claims]
        entries.append(entry(kind, m, claims, rests=kind == "table", id=fid))
    for nid, file, row, col, shown in numbers:
        entries.append(entry("number", makers.of(file), by_number.get(nid, []), id=nid, row=row, column=col,
                             display=shown))
    for file in by_file:
        made_by_file[file] = makers.of(file)
        entries.append(entry("table file", made_by_file[file], by_file[file]))
    return {"made_by": made_by, "made_by_file": made_by_file, "entries": entries}


def sources_text(entries):
    """(the text of summary/sources.json for these entries, what is wrong with its shape as plain lines)."""
    from cartoagent import pages
    obj = pages.sources_object(entries)
    return pages.sources_text(obj), pages.check_sources(obj)


__all__ = ["read_collected", "to_spec", "notebook_rows", "missing_numbers", "source_facts", "sources_text",
           "SOURCE_KIND", "ROW_NOT_FOUND", "EXPORT_AGAIN", "export_again"]
