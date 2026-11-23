"""Render a checked report spec into one self-contained HTML file.

Images are embedded as data URIs (large PNGs as lossless WebP, downscaled past --max-px); Sankey specs are embedded as JSON and
drawn with plotly.js from a pinned CDN when it loads, else by a built-in SVG renderer (and the
static PNG stays available). Tables are embedded as HTML with sortable headers and a filter box.
"""

import base64
import datetime as _dt
import glob
import hashlib
import html
import json
import logging
import math
import os
import re
import shlex
from pathlib import Path

from cartoagent.pages import STATUS_LABEL       # the same words as on the Front page
from cartoagent.report.sankey import load_sankey
from cartoagent.report.spec import REF_RE, STATUSES, dumps_json_for_html

log = logging.getLogger("cartoagent")

PLOTLY_URL = "https://cdn.plot.ly/plotly-2.35.2.min.js"
ASSETS = Path(__file__).resolve().parent / "assets"

esc = html.escape


# ------------------------------------------------------------------ images

_EMBED_CACHE = {}


def embed_image(path, max_px=2000, max_bytes=2_500_000, kept=None):
    """Cached `_embed_image` (keyed by path, mtime, size and limits).

    kept: {"dir": a folder, "used": a set} to also keep the encoded image on disk between runs
    (`report export`: summary/cache/embedded/). An entry is named by the sha256 of the image file, the two
    limits, and the versions of cartoagent and Pillow, and holds exactly what `_embed_image` gave, so the page
    is the same with or without it. An entry that cannot be read, or whose content is not the one it says, is
    made again. The names used are added to `kept["used"]` (`drop_unused_embedded`)."""
    st = Path(path).stat()
    key = (str(Path(path).resolve()), st.st_mtime_ns, st.st_size, max_px, max_bytes)
    name = _kept_name(path, max_px, max_bytes) if kept else None
    if name:
        kept["used"].add(name)
    if key not in _EMBED_CACHE:
        found = _read_kept(Path(kept["dir"]) / name) if name else None
        if found is None:
            found = _embed_image(path, max_px, max_bytes)
            if name:
                _write_kept(Path(kept["dir"]) / name, found)
        _EMBED_CACHE[key] = found
    return _EMBED_CACHE[key]


def _kept_name(path, max_px, max_bytes):
    import PIL
    import cartoagent
    from cartoagent import tools
    sha = tools.sha256_file(path)
    if not sha:
        return None
    how = hashlib.sha256(f"{max_px}|{max_bytes}|{cartoagent.__version__}|{PIL.__version__}".encode()).hexdigest()
    return f"{sha}.{how[:12]}.json"


def _read_kept(file):
    try:
        d = json.loads(Path(file).read_text(encoding="utf-8"))
        uri, info = d["uri"], d["info"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(uri, str) or not isinstance(info, dict) or \
            hashlib.sha256(uri.encode("utf-8")).hexdigest() != d.get("uri_sha256"):
        return None
    return uri, info


def _write_kept(file, found):
    uri, info = found
    file = Path(file)
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_name(file.name + ".tmp")
        tmp.write_text(json.dumps({"uri_sha256": hashlib.sha256(uri.encode("utf-8")).hexdigest(), "info": info,
                                   "uri": uri}) + "\n", encoding="utf-8")
        os.replace(tmp, file)
    except (OSError, TypeError, ValueError):
        pass                                             # the page does not depend on it


def drop_unused_embedded(kept):
    """Remove the entries of the folder `kept["dir"]` that the pages rendered with `kept` did not use."""
    folder = Path(kept["dir"])
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        if p.is_file() and p.name not in kept["used"]:
            p.unlink(missing_ok=True)


def _embed_image(path, max_px=2000, max_bytes=2_500_000):
    """Return (data_uri, info). Large PNGs are embedded as lossless WebP (`cartoagent.images.compact`);
    the long side is scaled down to <= max_px, and an image still over max_bytes falls back to lossy WebP,
    then to smaller sizes."""
    from cartoagent.images import compact
    path = Path(path)
    if path.suffix.lower() == ".svg":
        raw = path.read_bytes()
        return f"data:image/svg+xml;base64,{base64.b64encode(raw).decode()}", {"bytes": len(raw), "resized": False}
    data, mime, info = compact(path, fmt="auto", max_px=max_px, max_bytes=max_bytes)
    return f"data:{mime};base64,{base64.b64encode(data).decode()}", info


def find_provenance(path):
    """The `.provenance.json` that made `path`: X.a.b.png -> X.a.b.plot.provenance.json,
    X.a.b.provenance.json, X.a.plot..., X.a..., X.a.<kind>... with <kind> = b (multi-ROI
    outputs such as <out>.<roi>.sankey.png -> <out>.sankey.provenance.json), X... (first existing)."""
    p = Path(path)
    name = p.name
    if name.endswith(".provenance.json"):
        return p
    parts = name.split(".")[:-1]
    if name.endswith(".tsv.gz"):
        parts = name.split(".")[:-2]
    kind = parts[-1] if len(parts) > 1 else None      # e.g. 'sankey' in <out>.<roi>.sankey.png
    while parts:
        stem = ".".join(parts)
        cands = [f"{stem}.plot.provenance.json", f"{stem}.provenance.json"]
        if kind and parts[-1] != kind:
            cands.append(f"{stem}.{kind}.provenance.json")
        for cand in cands:
            if (p.parent / cand).exists():
                return p.parent / cand
        parts = parts[:-1]
    return None


def _argv_text(prov_path, base=None):
    """(command line, time) of a provenance record; paths inside `base` (the Runbook) shown relative to it."""
    try:
        rec = json.loads(Path(prov_path).read_text())
    except (OSError, json.JSONDecodeError):
        return None, None
    argv = rec.get("argv") or []
    cmd = shlex.join([str(a) for a in argv]) if argv else None
    if cmd and base is not None:
        from cartoagent.tools import relativize
        cmd = relativize(cmd, base)
    return cmd, rec.get("time")


# ------------------------------------------------------------------ markdown-lite

_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITAL = re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])")
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")


class Ctx:
    """What text rendering needs to resolve {{num:..}}, {{item:..}} and {{claim:..}}."""

    def __init__(self, numbers, row_anchor, items, claims):
        self.numbers, self.row_anchor, self.items, self.claims = numbers, row_anchor, items, claims
        # the Report route only (set by `render`): the id of the table cell a number is read from, and the
        # short name of what made its table
        self.cell_anchor = self.made_by = None

    def num(self, nid):
        n = self.numbers.get(nid)
        if n is None:
            return f'<span class="num lit">{{{{num:{esc(nid)}}}}}</span>'
        anchor = self.row_anchor(n)
        maker = self.made_by(n) if self.made_by and n["source"] else None
        tip = esc(n["label"] + (f" ({n['source']['tsv']}, row {n['source']['row_index'] + 1}, "
                                f"column {n['source']['col']})" if n["source"] else " (literal; no source table)")
                  + (f"; made by {maker}" if maker else ""))
        if anchor:
            cell = self.cell_anchor(n) if self.cell_anchor else None
            mark = f' data-cell="{esc(cell)}"' if cell else ""
            return f'<a class="num" href="#{anchor}"{mark} title="{tip}">{esc(n["display"])}</a>'
        return f'<span class="num lit" title="{tip}">{esc(n["display"])}</span>'

    def item(self, iid):
        """A figure, flow or table named inside a sentence: by its short name when claims.yaml gives one
        (`figures: ID: short:`), else by its title."""
        it = self.items.get(iid)
        title = esc(str((it.get("short") or it.get("title")) if it else iid))
        if it and (it["kind"] == "image" or (it["kind"] == "sankey" and it.get("png"))):
            return f'<a href="#item-{esc(iid)}" data-open="{esc(iid)}">{title}</a>'
        return f'<a href="#item-{esc(iid)}">{title}</a>'

    def claim(self, cid):
        c = self.claims.get(cid)
        return f'<a href="#claim-{esc(cid)}">{esc(c["title"] if c else cid)}</a>'


def inline(text, ctx):
    s = esc(str(text))
    codes = []

    def keep(m):
        codes.append(f"<code>{m.group(1)}</code>")
        return f"\x00{len(codes) - 1}\x00"
    s = _CODE.sub(keep, s)
    s = _BOLD.sub(r"<strong>\1</strong>", s)
    s = _ITAL.sub(r"<em>\1</em>", s)

    def link(m):
        url = html.unescape(m.group(2))
        if not re.match(r"^(https?://|#|\.{0,2}/|[\w.\-]+(/|$))", url) or url.lower().startswith("javascript:"):
            return m.group(0)
        return f'<a href="{esc(url)}">{m.group(1)}</a>'
    s = _LINK.sub(link, s)
    if ctx is not None:
        s = REF_RE.sub(lambda m: getattr(ctx, m.group(1))(m.group(2)), s)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)


def code_marks(text):
    """A plain line as HTML: escaped first, then `code` marked up. Nothing else is marked, so a title or a
    warning keeps its stars and brackets, and whatever the text holds stays escaped."""
    return _CODE.sub(r"<code>\1</code>", esc(str(text)))


def md(text, ctx=None):
    """Paragraphs, '- ' bullet lists, '1. ' numbered lists, **bold**, *italic*, `code`, [a](url)."""
    if text is None:
        return ""
    out = []
    bullet, number = re.compile(r"^\s*[-*]\s+"), re.compile(r"^\s*\d+[.)]\s+")
    for block in re.split(r"\n\s*\n", str(text).strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        para, items, kind = [], [], None

        def flush_para():
            if para:
                out.append("<p>" + inline(" ".join(para), ctx) + "</p>")
                para.clear()

        def flush_list():
            if items:
                tag = "ul" if kind == "ul" else "ol"
                out.append(f"<{tag}>" + "".join(f"<li>{inline(' '.join(it), ctx)}</li>" for it in items) + f"</{tag}>")
                items.clear()
        for ln in lines:
            k = "ul" if bullet.match(ln) else ("ol" if number.match(ln) else None)
            if k:
                flush_para()
                if kind != k:
                    flush_list()
                kind = k
                items.append([(bullet if k == "ul" else number).sub("", ln, count=1)])
            elif items:            # continuation of the current list item (soft wrap)
                items[-1].append(ln)
            else:
                para.append(ln)    # soft-wrapped paragraph lines join with a space
        flush_list()
        flush_para()
    return "\n".join(out)


# ------------------------------------------------------------------ tables

def _is_num(s):
    try:
        float(s)
        return s.strip() != ""
    except ValueError:
        return False


def cell_id(tid, row_index, col_index):
    """The id of the cell of table `tid` in data row `row_index` (from 0) and column `col_index` of the file
    (from 0). Only a cell that the text cites has one."""
    return f"cell-{tid}-{row_index}-{col_index}"


_FIRST_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _digits(display):
    """How many digits that count the text shows for a number: "54%" 2, "0.412" 3, "1,234 cells" 4."""
    m = _FIRST_NUMBER.search(str(display))
    return len(re.sub(r"[.,]", "", m.group(0)).lstrip("0")) if m else 0


def round_as_text(cell, displays):
    """The value of a cited table cell at the digits the text uses. When the text shows the same number, only
    shorter, that form itself: 0.507153 cited as "0.507" gives "0.507". When the text shows it another way (a
    percentage, a unit), one digit more, so that the rounding of the text can be followed: 0.5412345 cited as
    "54%" gives "0.541". The cell as it is when it is not a number, is a whole number, or would not get
    shorter."""
    s = str(cell).strip()
    if not _is_num(s) or re.fullmatch(r"[-+]?\d+", s):
        return cell
    v = float(s)
    n = max((_digits(d) for d in displays), default=0) + 1
    if n < 2 or v == 0 or not math.isfinite(v):
        return cell
    same = [str(d).replace(",", "").strip() for d in displays]
    if all(re.fullmatch(r"[-+]?\d+(\.\d+)?", d) for d in same):
        d = max(same, key=len)
        places = len(d.partition(".")[2])
        if abs(float(d) - v) <= 0.5 * 10 ** -places * (1 + 1e-9):
            return d if len(d) < len(s) else cell
    if "e" in s.lower():
        out = f"{v:.{n - 1}e}"
    else:
        out = f"{v:.{max(0, n - 1 - math.floor(math.log10(abs(v))))}f}"
    return out if len(out) < len(s) else cell


def _cited_cell(tid, i, c, cell, displays):
    """A cell that the text cites: marked, with its own id, shown at the digits the text uses, the form the
    text uses beside it when that differs, and the full value on hover. Sorting uses the full value."""
    displays = list(dict.fromkeys(str(d) for d in displays))
    shown = round_as_text(cell, displays)
    beside = [d for d in displays if d.replace(",", "").strip() not in (str(shown).strip(), str(cell).strip())]
    said = "the text shows it as " + ", ".join(displays)
    tip = f"full value {cell}; {said}" if shown != cell else f"{cell}; {said}"
    cls = "n cited" if _is_num(cell) else "cited"
    forms = "".join(f' <span class="astext">{esc(d)}</span>' for d in beside)
    return (f'<td class="{cls}" id="{esc(cell_id(tid, i, c))}" data-v="{esc(cell)}" title="{esc(tip)}">'
            f'{esc(shown)}{forms}</td>')


def render_table(tid, header, rows, columns=None, max_rows=1000, keep_rows=(), cited=None):
    """HTML table; row i (0-based data row of the file) gets id row-<tid>-<i>. Returns (html, shown, total).

    cited (the Report route): {(row index, column name): [the forms the text shows the value in]} for the
    cells the text cites (`_cited_cell`). Without it the table is as it has always been."""
    cols = [header.index(c) for c in columns] if columns else list(range(len(header)))
    total = len(rows)
    keep = set(range(min(total, max_rows))) | {i for i in keep_rows if 0 <= i < total}
    idx = sorted(keep)
    th = "<th>#</th>" + "".join(f"<th>{esc(header[c])}</th>" for c in cols)
    cited = cited or {}
    body = []
    for i in idx:
        r = rows[i]
        tds = "".join(
            _cited_cell(tid, i, c, r[c], cited[(i, header[c])]) if (i, header[c]) in cited else
            f'<td class="n">{esc(r[c])}</td>' if _is_num(r[c]) else f'<td title="{esc(r[c])}">{esc(r[c])}</td>'
            for c in cols)
        body.append(f'<tr id="row-{esc(tid)}-{i}"><td class="rn" data-v="{i + 1}">{i + 1}</td>{tds}</tr>')
    tbl = (f'<table class="data" id="tbl-{esc(tid)}"><thead><tr>{th}</tr></thead>'
           f'<tbody>{"".join(body)}</tbody></table>')
    return tbl, len(idx), total


# ------------------------------------------------------------------ page

def _rel(target, html_dir):
    try:
        return os.path.relpath(Path(target).resolve(), Path(html_dir).resolve())
    except ValueError:
        return str(Path(target).resolve())


def _in_unit_results(target, runbook, html_dir):
    """Whether `target` is a result of a notebook of the Runbook `runbook` (common/<group>/results/... or
    items/<name>/results/...) and the HTML lies in the same Runbook. Such a table stays where its notebook
    made it; the Runbook folder is shared and published as a whole, so a link from summary/ to it holds."""
    if runbook is None or not (Path(runbook) / "runbook.yaml").is_file():
        return False
    try:
        parts = Path(target).resolve().relative_to(Path(runbook).resolve()).parts
        Path(html_dir).resolve().relative_to(Path(runbook).resolve())
    except ValueError:
        return False
    return len(parts) > 3 and parts[0] in ("common", "items") and parts[2] == "results"


def _local_link(target, html_dir, text, label, runbook=None):
    """`<a href>` to `target` when it lies inside the HTML's folder (and so is published with it, e.g. summary/),
    or, with `runbook`, when it is a result of a notebook of that Runbook (`_in_unit_results`); otherwise plain
    `<code>label</code>`, because a link to ../run.sh breaks once summary/ is copied elsewhere."""
    try:
        Path(target).resolve().relative_to(Path(html_dir).resolve())
    except ValueError:
        if not _in_unit_results(target, runbook, html_dir):
            return f'<code class="note-local">{esc(label)}</code>'
    return f'<a href="{esc(_rel(target, html_dir))}" class="note-local">{esc(text)}</a>'


def render(spec, numbers, ctx_info):
    """ctx_info: dict with out (Path), history (list), diff, round, date, tables (TableCache),
    max_px, max_image_bytes, cdn (bool), build_cmd, warnings (list), git_commit, version.

    `ctx_info["report"]` is the one switch for the page of the Report route (`report export`). Without the key
    the page is what `report build` has always written, byte for byte. With it (a dict; every key optional):

        draft       True: the Draft page. Default: whether `pending` holds a finding.
        pending     what `changes.pending` returned: {"claims": {id: [finding]}, "report": [finding]}
                    (the id `lead` marks the Summary text).
        checks      claims.checked.json as a dict: the "checked" line of each claim.
        figures     {item id: {"notebook": path of the notebook that made it or None, "free_code": bool}};
                    paths as text relative to the Runbook folder. They are shown as plain text, never a link.
        notebooks   the part "Notebooks, in the order of a run": [{"path", "title", "free_code": [text or
                    {"cell", "code"}], "free_files": [path]}], in run order. Each is shown with the line that
                    opens it in JupyterLab. `spec.commands`, when there are any, follow.
        notes       plain lines shown under the Summary (not findings).
        display_items   False: the Runbook has no Display item, so no figure is said to be "not
                    pixel-checked" (the sentence tells figures apart only where some are checked). Default True.
        table_files {table file a number reads, relative to the Runbook: the same facts as `figures`}, for
                    the tables the page adds by itself.
        pages       pages of the Runbook (paths relative to it) that the caller will write in the same run;
                    they are linked as if they were on the disk already.

    The facts of `figures` and `table_files` are the MAKER of `cartoagent.report.collect` (only "notebook" is
    needed). A notebook is never a link: "made by" names its path, cell and heading as plain text. The top bar
    links the Front page and the Prompt page when they exist (`_Places`).

    Such a page also has a marked place at its top for one line (`put_newer_results`)."""
    rep = ctx_info.get("report")
    if rep is not None:
        rep = dict(rep, _names=_finding_names(spec))        # how the marks name a figure, a number, a Claim
    draft = _is_draft(rep)
    out = Path(ctx_info["out"])
    html_dir = out.parent
    places = _Places(spec, out, rep)
    tables = ctx_info["tables"]
    warnings = ctx_info["warnings"]
    items = {it["id"]: it for it in spec.items}
    claims = {c["id"]: c for c in spec.claims}

    # every number's source TSV becomes a table item (auto-added when not listed), so links resolve
    table_by_path = {}
    for it in spec.items:
        if it["kind"] == "table":
            table_by_path.setdefault(str(spec.resolve(it["path"]).resolve()), it["id"])
    auto_tables = []
    for n in numbers.values():
        if n["source"]:
            key = str(spec.resolve(n["source"]["tsv"]).resolve())
            if key not in table_by_path:
                from cartoagent.pages import table_file_id      # the Front page links to this place by the same id
                tid = table_file_id(n["source"]["tsv"])
                it = {"id": tid, "kind": "table", "path": n["source"]["tsv"],
                      "title": _auto_title(rep, n["source"]["tsv"]),
                      "caption": "Source table of numbers cited above (added automatically).", "auto": True}
                auto_tables.append(it)
                items[tid] = it
                table_by_path[key] = tid
    keep_rows = {}
    for n in numbers.values():
        if n["source"]:
            tid = table_by_path[str(spec.resolve(n["source"]["tsv"]).resolve())]
            keep_rows.setdefault(tid, set()).add(n["source"]["row_index"])

    def row_anchor(n):
        if not n.get("source"):
            return None
        tid = table_by_path.get(str(spec.resolve(n["source"]["tsv"]).resolve()))
        return f"row-{tid}-{n['source']['row_index']}" if tid else None

    ctx = Ctx(numbers, row_anchor, items, claims)
    cited = {}
    if rep is not None:
        # the Report route: a number link also names its cell and ends its hover text with what made the table
        shown_cols = {}

        def table_of(n):
            return table_by_path.get(str(spec.resolve(n["source"]["tsv"]).resolve())) if n.get("source") else None

        def cell_anchor(n):
            tid = table_of(n)
            if tid is None:
                return None
            if tid not in shown_cols:
                p = spec.resolve(items[tid]["path"])
                header = tables.get(p)[0] if p.exists() else []
                want = items[tid].get("columns")
                shown_cols[tid] = {c: header.index(c) for c in (want or header) if c in header}
            c = shown_cols[tid].get(n["source"]["col"])
            return None if c is None else cell_id(tid, n["source"]["row_index"], c)

        def made_by(n):
            tid = table_of(n)
            return _maker_place(_maker(rep, tid, n["source"]["tsv"])) if tid else None

        ctx.cell_anchor, ctx.made_by = cell_anchor, made_by
        for n in numbers.values():
            tid = table_of(n)
            if tid and n.get("display") is not None:
                cited.setdefault(tid, {}).setdefault((n["source"]["row_index"], n["source"]["col"]),
                                                     []).append(n["display"])
    js_items = {}
    total_img = 0

    # ---- gallery (images, sankeys, text)
    gallery = []
    groups = []
    for it in spec.items:
        if it["kind"] == "table":
            continue
        g = str(it.get("group") or "")
        if g not in groups:
            groups.append(g)
    for g in groups:
        if g:
            gallery.append(f'<div class="group-title" data-group="{esc(g)}">{esc(g)}</div>')
        for it in spec.items:
            if it["kind"] == "table" or str(it.get("group") or "") != g:
                continue
            html_card, nbytes = _card(it, spec, ctx, html_dir, ctx_info, js_items, warnings, places)
            total_img += nbytes
            gallery.append(html_card)

    # ---- tables
    table_html = []
    judged_names = _names_tables(spec) if rep is not None else ()
    for it in [x for x in spec.items if x["kind"] == "table"] + auto_tables:
        p = spec.resolve(it["path"])
        if not p.exists():
            table_html.append(f'<p class="badge warn">MISSING table {esc(str(it["path"]))}</p>')
            continue
        header, rows = tables.get(p)
        mr = int(it.get("max_rows", 1000))
        tbl, shown, total = render_table(it["id"], header, rows, columns=it.get("columns"), max_rows=mr,
                                         keep_rows=keep_rows.get(it["id"], ()), cited=cited.get(it["id"]))
        trunc = (f' <span class="badge warn">showing {shown} of {total} rows (first {mr} plus cited rows)</span>'
                 if shown < total else "")
        if shown < total and ctx_info.get("log", True):
            log.info("table \"%s\": showing %d of %d rows", it.get("title") or it["id"], shown, total)
        cnt_id = f"cnt-{it['id']}"
        local = _local_link(p, html_dir, "local file", str(it["path"]), runbook=spec.base)
        open_attr = "" if it.get("auto") else " open"
        maker = _maker(rep, it["id"], it["path"])
        title = esc(str(it.get("title")))
        if rep is not None:
            # a table whose only title is the name of its file is titled by the heading above its step, as the
            # Front page titles it; the file is named right beside it
            said = str(it.get("title") or "")
            if said == Path(str(it["path"])).name:
                said = _auto_title(rep, it["path"], maker)
            title = code_marks(said)
        table_html.append(
            f'<details class="tbl" id="item-{esc(it["id"])}"{open_attr}><summary>{title}'
            f'<span class="src">{esc(str(it["path"]))}</span>{trunc}</summary><div class="tbl-body">'
            + (f'<div class="cap prose">{md(it.get("caption"), ctx)}</div>' if it.get("caption") else "")
            + f'<div class="tbl-tools"><input class="search tbl-q" type="search" placeholder="Filter rows" '
              f'data-table="tbl-{esc(it["id"])}" data-count="{cnt_id}" aria-label="Filter rows">'
              f'<span id="{cnt_id}">{shown} of {total} rows</span><span>Click a header to sort.</span>'
              f'{local}</div>{_origin(maker, places, "table", names=judged_names, stays=title, note_id="reads-" + str(it["id"]))}'
              f'<div class="tbl-wrap">{tbl}</div></div></details>')

    # ---- claims
    claim_html = []
    diff = ctx_info.get("diff")
    for i, c in enumerate(spec.claims, 1):
        claim_html.append(_claim(i, c, ctx, items, numbers, diff, rep))
    counts = {s: sum(1 for c in spec.claims if c["status"] == s) for s in STATUSES}

    # ---- page parts
    nav = [("summary", "Summary"), ("claims", f"Claims ({len(spec.claims)})")]
    sec_html = []
    for j, s in enumerate(spec.sections):
        if isinstance(s, dict):
            sid = f"sec-{j + 1}"
            sec_html.append(f'<section id="{sid}"><h2>{esc(str(s.get("title")))}</h2>'
                            f'<div class="prose">{md(s.get("text"), ctx)}</div></section>')
            nav.append((sid, str(s.get("title"))))
    # On the Report route "Display item" means only a kept, pixel-checked image, so the part that shows every
    # figure is "Figures", and the part that lists the notebooks says so. The places (#gallery, #commands) stay.
    figures_name = "Display items" if rep is None else "Figures"
    if gallery:
        nav.append(("gallery", "Gallery" if rep is None else figures_name))
    if table_html:
        nav.append(("tables", "Tables"))
    if spec.questions:
        nav.append(("questions", f"Questions ({len(spec.questions)})"))
    listed = rep.get("notebooks") if rep is not None else None
    # the Report route: the top bar names the three pages of the Runbook (Front page, Prompt, Report) and the
    # parts of this page
    nav += [("changes", "Changes"), ("commands", "Commands" if listed is None else "Notebooks"),
            ("provenance", "Provenance")]

    meta = []
    if spec.runbook:
        meta.append(f"Runbook <code>{esc(str(spec.runbook))}</code>")
    meta.append(f"Round {ctx_info['round']}")
    meta.append(f"Date {esc(_when(ctx_info['date'], rep))}")
    if rep is None:         # on the Report route both are said once, under Provenance
        meta.append(f"Built {esc(_when(ctx_info['built'], rep))}")
        meta.append("Local file; not published")

    strip = "".join(
        f'<div class="stat"><div class="n">{counts[s]}</div><div class="l"><span class="pill st-{s}">'
        f'{STATUS_LABEL[s]}</span></div></div>' for s in STATUSES)
    ctx_rows = "".join(f"<tr><th>{esc(str(k))}</th><td>{inline(v, ctx)}</td></tr>" for k, v in spec.context.items())
    if rep is not None:     # where the data came from, said by runbook.yaml and not by the words of claims.yaml
        ctx_rows = _dataset_rows(spec) + ctx_rows
    warn_html = ""
    if ctx_info.get("check_warnings") and rep is not None:
        warn_html = _warnings(ctx_info["check_warnings"])
    elif ctx_info.get("check_warnings"):
        warn_html = ('<details class="block"><summary><span class="badge warn">'
                     f'{len(ctx_info["check_warnings"])} check warnings</span></summary><ul>'
                     + "".join(f"<li>{esc(w)}</li>" for w in ctx_info["check_warnings"]) + "</ul></details>")

    claim_chips = ('<div class="chips" id="claim-filter" data-active="all" role="group" aria-label="Filter claims">'
                   '<button class="chip" data-v="all" aria-pressed="true">All</button>'
                   + "".join(f'<button class="chip" data-v="{s}" aria-pressed="false">{STATUS_LABEL[s]} ({counts[s]})'
                             '</button>' for s in STATUSES if counts[s]) + "</div>")
    group_chips = ""
    if gallery:
        named = [g for g in groups if g]
        group_chips = ('<div class="chips" id="gallery-filter" data-active="all" role="group" '
                       f'aria-label="Filter {figures_name.lower()}">'
                       '<button class="chip" data-v="all" aria-pressed="true">All</button>'
                       + "".join(f'<button class="chip" data-v="{esc(g)}" aria-pressed="false">{esc(g)}</button>'
                                 for g in named)
                       + '<input class="search" id="gallery-q" type="search" placeholder="Search titles and captions" '
                         'aria-label="Search gallery"></div>'
                       '<p class="note-local">Click an image to enlarge (arrow keys step, z or click zooms). '
                       'Tick "compare" on two to six items to view them side by side.</p>')

    questions = ""
    if spec.questions:
        lis = []
        for q in spec.questions:
            ref = f' <span class="src">(claim: {ctx.claim(str(q["claim"]))})</span>' if q.get("claim") else ""
            lis.append(f'<li id="q-{esc(str(q["id"]))}">{inline(q["text"], ctx)}{ref}'
                       + (f'<div class="src">{inline(q["context"], ctx)}</div>' if q.get("context") else "") + "</li>")
        questions = f'<section id="questions"><h2>Open questions</h2><ol class="qlist">{"".join(lis)}</ol></section>'

    banner = _banner(rep, spec) if draft else ""
    tag = '<span class="draft-tag">DRAFT</span> ' if draft else ""
    lead_mark = _mark(rep, LEAD_ID, "this text") if rep is not None else ""
    # the check of the Summary text: shown when one is stored or the text is marked, so that a Report whose
    # Summary quotes nothing does not say "Not checked yet."
    lead_checked = _checked_line(rep, LEAD_ID) if rep is not None and (
        lead_mark or (((rep.get("checks") or {}).get("claims") or {}).get(LEAD_ID) or {}).get("checks")) else ""
    body = [
        banner + f'<div class="hero"><h1>{tag}{esc(spec.title)}</h1>'
        + (f'<div class="sub">{inline(spec.subtitle, ctx)}</div>' if spec.subtitle else "")
        + f'<div class="meta-line">{"".join(f"<span>{m}</span>" for m in meta)}</div></div>',
        f'<section id="summary"><h2>Summary</h2>{lead_mark}<div class="prose">{md(spec.summary, ctx)}</div>'
        f'{lead_checked}<div class="strip">{strip}</div>'
        + (f'<table class="ctx">{ctx_rows}</table>' if ctx_rows else "") + warn_html + _notes(rep) + "</section>",
        f'<section id="claims"><h2>Key messages and evidence</h2>{_claims_kept(spec, places)}{claim_chips}{"".join(claim_html) or "<p>No claims yet.</p>"}</section>',
        *sec_html,
    ]
    if gallery:
        body.append(f'<section id="gallery"><h2>{figures_name}</h2>{group_chips}<div class="gallery">{"".join(gallery)}</div></section>')
    if table_html:
        how = ("Numbers in the claims link to their source row, which is highlighted." if rep is None else
               "Click a number in the text to see the table row it comes from. A cell the text cites is "
               "underlined and rounded as in the text; hover over it for the full value.")
        body.append(f'<section id="tables"><h2>Tables</h2><p class="note-local">{how}</p>'
                    f'{"".join(table_html)}</section>')
    if questions:
        body.append(questions)
    body.append(_changes(ctx_info))
    body.append(_commands(spec, html_dir, listed, places=places))
    body.append(_provenance(spec, ctx_info, html_dir))
    if spec.notes:
        body.append(f'<section id="notes"><h2>Notes</h2><div class="prose">{md(spec.notes, ctx)}</div></section>')
    if banner:
        body.append(_banner(rep, spec, where="above"))
    page_title = esc(spec.title)
    brand = page_title
    main_open = "<main>"
    if rep is not None:
        main_open = f"<main>\n{NOTICE_OPEN}{NOTICE_CLOSE}"
    if draft:
        page_title = "DRAFT: " + page_title
        brand = '<span class="draft-tag">DRAFT</span> ' + brand

    css = (ASSETS / "report.css").read_text()
    if rep is not None:
        css += "\n" + (ASSETS / "draft.css").read_text()
    js = (ASSETS / "report.js").read_text()
    if rep is not None:
        js += "\n" + (ASSETS / "links.js").read_text() + "\n" + (ASSETS / "reading.js").read_text()
    has_sankey = any(it["kind"] == "sankey" and it.get("spec") for it in spec.items)
    plotly = (f'<script src="{PLOTLY_URL}" async onload="CAReport.plotlyReady()" '
              f'onerror="CAReport.plotlyFailed()"></script>') if (has_sankey and ctx_info.get("cdn", True)) else ""
    if rep is None:
        navhtml = "".join(f'<a href="#{a}">{esc(t)}</a>' for a, t in nav)
    else:       # a long title is cut with dots in the bar (assets/draft.css); its full words show on hover
        navhtml = "".join(f'<a href="#{a}"' + (f' title="{esc(t)}"' if len(t) > 20 else "") + f'>{esc(t)}</a>'
                          for a, t in nav)
    pages_bar = places.bar_link(FRONT, "Front page") + places.bar_link(PROMPT, "Prompt")
    if pages_bar:           # the three pages of the Runbook, this one marked, then the parts of this page
        pages_bar += '<a class="rb-page" href="#summary" aria-current="page">Report</a>'
    navhtml = pages_bar + navhtml
    data_json = dumps_json_for_html({"items": js_items, "round": ctx_info["round"]})
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="cartoagent report">
<title>{page_title}</title>
<style>
{css}
</style>
</head>
<body>
<div class="topbar"><div class="topbar-in"><span class="brand">{brand}</span>
<nav class="toc" aria-label="Sections">{navhtml}</nav>
<button class="iconbtn" id="theme-btn" type="button" title="Switch theme">Theme: auto</button></div></div>
{main_open}
{"".join(body)}
</main>
<div class="overlay" id="lightbox" hidden role="dialog" aria-modal="true" aria-label="Image viewer">
 <div class="ov-bar"><span class="t" id="lb-title"></span><button id="lb-prev" type="button">Prev</button>
 <button id="lb-next" type="button">Next</button><a id="lb-orig" href="#" target="_blank" rel="noopener">Original file</a>
 <button id="lb-close" type="button">Close (Esc)</button></div>
 <div class="ov-main" id="lb-main"><img id="lb-img" alt=""></div>
 <div class="ov-cap" id="lb-cap"></div>
</div>
<div class="overlay" id="compare" hidden role="dialog" aria-modal="true" aria-label="Compare items">
 <div class="ov-bar"><span class="t">Side by side</span>
 <label>Zoom <input type="range" id="cmp-zoom" min="50" max="400" step="10" value="100"></label><span id="cmp-zv">100%</span>
 <label><input type="checkbox" id="cmp-sync" checked> sync scroll</label>
 <button id="cmp-close" type="button">Close (Esc)</button></div>
 <div class="cmp-grid" id="cmp-grid"></div>
</div>
<div class="cmpbar" id="cmpbar" hidden><span id="cmp-n">0 selected</span>
<button id="cmp-open" type="button">Compare</button><button id="cmp-clear" type="button">Clear</button></div>
<script type="application/json" id="report-data">{data_json}</script>
<script>
{js}
</script>
{plotly}
</body>
</html>
"""
    return page, total_img


def _card(it, spec, ctx, html_dir, ctx_info, js_items, warnings, places=None):
    iid = it["id"]
    kind = it["kind"]
    title = str(it.get("title") or iid)
    cap = md(it.get("caption"), ctx)
    search = esc(f"{title} {it.get('caption') or ''} {it.get('path') or ''} {it.get('group') or ''}")
    main_path = it.get("path") or it.get("png")
    prov = spec.resolve(it["provenance"]) if it.get("provenance") else (
        find_provenance(spec.resolve(main_path)) if main_path else None)
    how, when = _argv_text(prov, spec.base) if prov else (None, None)
    links = []
    rel_orig = None
    if main_path and spec.resolve(main_path).exists():
        rel_orig = _rel(spec.resolve(main_path), html_dir)
        links.append(f'<a href="{esc(rel_orig)}" target="_blank" rel="noopener">original</a>')
    if it.get("pdf") and spec.resolve(it["pdf"]).exists():
        links.append(f'<a href="{esc(_rel(spec.resolve(it["pdf"]), html_dir))}" target="_blank" rel="noopener">PDF</a>')
    js_items[iid] = {"title": title, "kind": kind, "caption_html": cap, "orig": rel_orig, "how": how}
    nbytes = 0
    group = esc(str(it.get("group") or ""))
    media = ""
    img_uri, note = None, None
    png = it.get("path") if kind == "image" else it.get("png")
    if png:
        p = spec.resolve(png)
        if p.exists():
            try:
                img_uri, info = embed_image(p, ctx_info["max_px"], ctx_info["max_image_bytes"],
                                            kept=ctx_info.get("embed_cache"))
                nbytes = len(img_uri)
                if info.get("resized"):
                    ow, oh = info["orig_size"]
                    nw, nh = info["size"]
                    note = f"embedded at {nw}x{nh} ({info['format'].split('/')[1]}) from {ow}x{oh}; open the original for full resolution"
                    js_items[iid]["note"] = note
            except Exception as e:  # noqa: BLE001  (unreadable image -> placeholder, warn)
                warnings.append(f"item {iid}: cannot embed {png}: {e}")
        else:
            warnings.append(f"item {iid}: missing {png}")
    can_cmp = img_uri is not None
    if kind == "image":
        media = (f'<div class="media" data-open="{esc(iid)}" tabindex="0" role="button" aria-label="Enlarge: {esc(title)}">'
                 f'<img id="img-{esc(iid)}" src="{img_uri}" alt="{esc(title)}"></div>'
                 if img_uri else f'<div class="media"><span class="badge warn">MISSING {esc(str(png))}</span></div>')
    elif kind == "sankey":
        spec_json, err = None, None
        if it.get("spec"):
            try:
                from cartoagent.tools import relativize
                # embedded in a tracked Summary: file paths of the sankey JSON relative to the Runbook
                spec_json = relativize(load_sankey(spec.resolve(it["spec"])), spec.base)
            except (OSError, ValueError) as e:
                err = str(e)
                warnings.append(f"item {iid}: Sankey spec unusable: {e}")
        img = (f'<img class="sk-png" id="img-{esc(iid)}" src="{img_uri}" alt="{esc(title)} (static image)">'
               if img_uri else "")
        if spec_json:
            sid = f"sk-{iid}"
            toggle = '<button class="iconbtn sk-toggle" type="button">Show static image</button>' if img_uri else ""
            media = (f'<div class="sankey" data-spec="{esc(sid)}" data-view="chart">'
                     f'<div class="sk-tools"><span class="sk-engine">static image (JavaScript off)</span>{toggle}</div>'
                     f'{img}<div class="sk-plot" style="display:none"></div>'
                     f'<script type="application/json" id="{esc(sid)}">{dumps_json_for_html(spec_json)}</script></div>')
            nbytes += len(dumps_json_for_html(spec_json))
        else:
            media = (f'<div class="sankey">{img}' + (f'<span class="badge warn">{esc(err)}</span>' if err else "")
                     + "</div>")
    elif kind == "text":
        media = f'<div class="textcard prose">{md(it.get("text"), ctx)}</div>'
    row = []
    if can_cmp:
        row.append(f'<label><input type="checkbox" class="cmp" data-item="{esc(iid)}"> compare</label>')
    row += links
    if note:
        row.append(f'<span title="{esc(note)}">downscaled</span>')
    rep = ctx_info.get("report")
    if when:
        row.append(f"<span>made {esc(_when(when, rep))}</span>")
    if kind in ("image", "sankey") and png:
        row.append(_display_mark(spec, ctx_info, spec.resolve(png)))
    origin = ""
    if rep is None:
        how_html = (f'<details class="how"><summary>How it was made</summary><pre>{esc(how)}</pre></details>' if how else "")
    else:
        # the Report route: where the figure comes from, and the command as what the step ran (not as the
        # thing to edit). The enlarged view shows both under the caption, so it never drops the origin.
        origin = _origin(_maker(rep, iid), places, "figure" if kind in ("image", "sankey") else "text")
        how_html = (f'<details class="how"><summary>{STEP_RAN}</summary><p class="hownote">{STEP_RAN_NOTE}</p>'
                    f'<pre>{esc(how)}</pre></details>' if how else "")
        js_items[iid]["caption_html"] = cap + origin + (
            f'<p class="hownote">{STEP_RAN}. {STEP_RAN_NOTE}</p><pre>{esc(how)}</pre>' if how else "")
        js_items[iid]["how"] = None
    wide = " wide" if kind == "sankey" or it.get("wide") else ""
    has_png = "1" if (kind == "sankey" and img_uri) else "0"
    return (f'<figure class="card{wide}" id="item-{esc(iid)}" data-item="{esc(iid)}" data-kind="{kind}" '
            f'data-has-png="{has_png}" data-group="{group}" data-search="{search}">{media}'
            f'<figcaption><div class="t">{esc(title)}</div>'
            + (f'<div class="cap">{cap}</div>' if cap else "")
            + f'<div class="row">{"".join(row)}</div>{origin}{how_html}</figcaption></figure>'), nbytes


def _display_mark(spec, ctx_info, path):
    """A small mark for an image that is a display item: verified / unchecked / differs / failed (+ date)."""
    base = Path(spec.base)
    if not (base / "runbook.yaml").is_file() or not Path(path).is_file():
        return ""
    from cartoagent import items as I
    if "_display_items" not in ctx_info:
        ctx_info["_display_items"] = I.list_items(base)
    d = I.item_for_image(base, path, ctx_info["_display_items"])
    if d is None:
        return ""
    if not I.image_matches(d, path):
        return (f'<span class="ditem differs" title="{esc("the image shown was drawn again after the display item was "
                                                          "made: the item keeps an older image")}">'
                f'{esc(("Display item " if ctx_info.get("report") is not None else "display item ") + d["name"] + ": image changed since")}</span>')
    st = d.get("status", "unchecked")
    tip = {"verified": "rebuilt without an agent and identical to the original",
           "unchecked": "not rebuilt yet (cartoagent figures verify)",
           "differs": "the rebuild differs from the original",
           "failed": "the rebuild failed"}.get(st, st)
    on_report_route = ctx_info.get("report") is not None      # that page writes its dates as people do
    return (f'<span class="ditem {esc(st)}" title="{esc(tip)}">{esc(I.mark_text(d, nice=on_report_route))}'
            "</span>")


def _claim(i, c, ctx, items, numbers, diff, rep=None):
    st = c["status"]
    mark = _mark(rep, c["id"], "this Claim") if rep is not None else ""
    checked = _checked_line(rep, c["id"]) if rep is not None else ""
    flag = ' data-draft="1"' if mark else ""
    chg = ""
    if diff:
        if any(x["id"] == c["id"] for x in diff["claims_added"]):
            chg = '<span class="chg">new this round</span>'
        else:
            sc = next((x for x in diff["status_changed"] if x["id"] == c["id"]), None)
            if sc:
                chg = f'<span class="chg">status was {esc(STATUS_LABEL.get(sc["from"], sc["from"]))}</span>'
            elif any(x["id"] == c["id"] for x in diff["statement_changed"]):
                chg = '<span class="chg">statement edited</span>'
            else:
                changed = {x["id"] for x in diff["numbers_changed"]}
                cited = {m.group(2) for m in REF_RE.finditer(str(c.get("statement") or "")) if m.group(1) == "num"}
                cited |= {str(e["number"]) for e in c["evidence"] if "number" in e}
                if cited & changed:
                    chg = '<span class="chg">numbers changed</span>'
    thumbs, evl = [], []
    for e in c["evidence"]:
        note = f' <span class="src">{inline(e["note"], ctx)}</span>' if e.get("note") else ""
        if "item" in e:
            it = items.get(str(e["item"]))
            if it is None:
                continue
            t = esc(str(it.get("title") or it["id"]))
            if it["kind"] == "image" or (it["kind"] == "sankey" and it.get("png")):
                thumbs.append(f'<button class="thumb" type="button" data-open="{esc(it["id"])}" title="{t}">'
                              f'<img data-ref="{esc(it["id"])}" alt="{t}"><span>{t}</span></button>')
                if e.get("note"):
                    evl.append(f'<li>{ctx.item(it["id"])}{note}</li>')
            else:
                evl.append(f'<li>{it["kind"].capitalize()}: <a href="#item-{esc(it["id"])}">{t}</a>{note}</li>')
        elif "number" in e:
            n = numbers.get(str(e["number"]))
            if n is None:
                continue
            src = (f' <span class="src">{esc(Path(n["source"]["tsv"]).name)} row {n["source"]["row_index"] + 1}, '
                   f'{esc(n["source"]["col"])}</span>' if n["source"] else ' <span class="src">literal value</span>')
            evl.append(f'<li>{esc(n["label"])}: {ctx.num(n["id"])}{src}{note}</li>')
        elif "path" in e:
            evl.append(f'<li>File: <code>{esc(str(e["path"]))}</code>{note}</li>')
        elif "text" in e:
            evl.append(f'<li>{inline(e["text"], ctx)}</li>')
    left = ""
    if thumbs or evl:
        left = ("<h4>Evidence</h4>" + (f'<div class="ev-thumbs">{"".join(thumbs)}</div>' if thumbs else "")
                + (f'<ul class="ev-list">{"".join(evl)}</ul>' if evl else ""))
    right = ""
    if c.get("interpretation"):
        right += f'<h4>Interpretation</h4><div class="prose">{md(c["interpretation"], ctx)}</div>'
    if c["caveats"]:
        right += '<h4>Caveats</h4><ul class="caveats">' + "".join(f"<li>{inline(x, ctx)}</li>" for x in c["caveats"]) + "</ul>"
    if c["next"]:
        right += '<h4>Next</h4><ul>' + "".join(f"<li>{inline(x, ctx)}</li>" for x in c["next"]) + "</ul>"
    return (f'<article class="claim" id="claim-{esc(c["id"])}" data-status="{st}"{flag}><header>'
            f'<span class="pill st-{st}">{STATUS_LABEL[st]}</span><h3>{_numbered(i, c["title"])}</h3>{chg}</header>'
            f'{mark}<div class="stmt prose">{md(c.get("statement"), ctx)}</div>'
            f'<div class="cols"><div>{left}</div><div>{right}</div></div>{checked}</article>')


# ------------------------------------------------------------------ the Report route (ctx_info["report"])

LEAD_ID = "lead"            # as cartoagent.report.shapes.LEAD_ID: the findings of the Summary text
CLEARS_DRAFT = ("agent",)   # as cartoagent.report.shapes.CLEARS_DRAFT: whose re-check takes a Draft mark off
BY_LABEL = {"agent": "the agent", "user": "the user"}
NOTICE_OPEN, NOTICE_CLOSE = "<!--cartoagent report notice-->", "<!--/cartoagent report notice-->"
_NOTICE = re.compile(re.escape(NOTICE_OPEN) + ".*?" + re.escape(NOTICE_CLOSE), re.S)
DRAFT_PAGE = "report.draft.html"


def _findings(rep, cid):
    """The findings of one claim (or of LEAD_ID) in the switch's `pending`."""
    return list((((rep or {}).get("pending") or {}).get("claims") or {}).get(cid) or [])


def _report_findings(rep):
    return list(((rep or {}).get("pending") or {}).get("report") or [])


def _is_draft(rep):
    if rep is None:
        return False
    if rep.get("draft") is not None:
        return bool(rep["draft"])
    pend = rep.get("pending") or {}
    return bool(pend.get("report")) or any((pend.get("claims") or {}).values())


def _finding_line(f):
    """One plain line for a finding: its own message, or one made from its parts."""
    if f.get("message"):
        return str(f["message"])
    line = f'{f.get("kind", "changed")}: {f.get("what", "")}'.strip()
    if f.get("was") is not None or f.get("now") is not None:
        line += f' (was {f.get("was")}, now {f.get("now")})'
    return line


def _finding_names(spec):
    """{word before an id in a finding's sentence: {id: the words the page uses}}: `claim c_k31` is said as
    `Claim 5 "its title"`, `the figure glom_maps` as `the figure "its title"`, `the number n` as `the number
    "its label"`. The same names as the terminal prints (`cartoagent.report.export.plain_names`)."""
    try:
        from cartoagent.report.export import plain_names
        names = plain_names(spec)
    except Exception:                                   # noqa: BLE001  (the mark then shows the ids)
        return {}
    return {"claim": dict(names.get("claims") or {}),
            "the figure": {k: f'the figure "{v}"' for k, v in (names.get("figures") or {}).items()},
            "the number": {k: f'the number "{v}"' for k, v in (names.get("numbers") or {}).items()}}


def _finding_html(f, names):
    """A finding's line for the page: each id it names is replaced by the title the page shows, with the id
    after it in small type. Without the small ids it is the sentence the terminal prints
    (`cartoagent.report.export.in_plain_words`)."""
    text, put = _finding_line(f), []
    for word, table in (names or {}).items():
        for key in sorted(table, key=len, reverse=True):
            def said(m, s=table[key], k=key):
                put.append(f'{esc(s)} <span class="src">({esc(k)})</span>')
                return f"\x00{len(put) - 1}\x00"
            text = re.sub(rf"\b{re.escape(word)} {re.escape(key)}(?![\w-])", said, text)
    return re.sub("\x00(\\d+)\x00", lambda m: put[int(m.group(1))], esc(text))


def _mark(rep, cid, what):
    """The Draft mark of one claim: one line per finding. Empty when the claim has none."""
    fs = _findings(rep, cid)
    if not fs:
        return ""
    lis = "".join(f"<li>{_finding_html(f, (rep or {}).get('_names'))}</li>" for f in fs)
    why = (f'{what[:1].upper()}{what[1:]} has not been checked against the results yet.' if _never_checked(fs)
           else f'Results changed after {what} was last checked.')
    return (f'<div class="draft-mark" role="note"><span class="draft-tag">DRAFT</span> '
            f'{why} Do not quote it.<ul>{lis}</ul></div>')


def _never_checked(findings):
    """True when there are findings and every one says only that no check was recorded yet (a first export)."""
    return bool(findings) and all(f.get("kind") == "never-checked" for f in findings)


def _banner(rep, spec, where="below"):
    """The Draft banner (shown at the top and at the bottom of the page; `where` the marks are from there)."""
    marked = sum(1 for c in spec.claims if _findings(rep, c["id"]))
    every = [f for cid in [c["id"] for c in spec.claims] + [LEAD_ID] for f in _findings(rep, cid)]
    # "Claim", as the other pages say it ("4 of 6 Claims must be read again")
    why = ("These Claims have not been checked against the results yet."
           if _never_checked(every + _report_findings(rep))
           else "Results changed after these Claims were last checked.")
    text = (f'<strong>DRAFT.</strong> {why} '
            f'{marked} of {len(spec.claims)} Claims are marked {where}. Do not quote from this page.')
    if _findings(rep, LEAD_ID):
        text += " The Summary text is marked too."
    rest = _report_findings(rep)
    extra = ""
    if rest:
        extra = ("<p>For the page as a whole:</p><ul>"
                 + "".join(f"<li>{_finding_html(f, (rep or {}).get('_names'))}</li>" for f in rest) + "</ul>")
    return f'<div class="draft-banner" role="alert"><p>{text}</p>{extra}</div>'


def _check_text(e):
    who = BY_LABEL.get(e.get("by"), str(e.get("by") or "someone"))
    note = f': {code_marks(e["note"])}' if e.get("note") else ""
    tail = ("" if e.get("by") in CLEARS_DRAFT else
            ' <span class="src">(a check by the user is shown here; only a re-check by the agent takes a '
            'Draft mark off)</span>')
    return f'<div>{esc(plain_time(e.get("date") or "no date"))}, checked by {esc(who)}{note}{tail}</div>'


def _checked_line(rep, cid):
    """The date, note and recorder of the claim's newest check; when that one is the user's, the agent's newest
    one is shown below it."""
    entries = (((rep.get("checks") or {}).get("claims") or {}).get(cid) or {}).get("checks") or []
    if not entries:
        return '<div class="checked"><div>Not checked yet.</div></div>'
    shown = [entries[-1]]
    if entries[-1].get("by") not in CLEARS_DRAFT:
        older = next((e for e in reversed(entries) if e.get("by") in CLEARS_DRAFT), None)
        if older is not None:
            shown.append(older)
    return f'<div class="checked">{"".join(_check_text(e) for e in shown)}</div>'


FRONT, PROMPT = "index.html", "prompt.html"     # as cartoagent.pages.FRONT_PAGE and PROMPT_PAGE
REPORT_NOTEBOOK = "the Report notebook"
STEP_RAN = "The command this step ran"
STEP_RAN_NOTE = "To change the figure, edit the step in its notebook; do not retype this line."
NOT_PIXEL_CHECKED = "Rebuilt by its notebook; not pixel-checked."
OPEN_NOTEBOOK = "cartoagent notebook open "       # followed by the path of the notebook from the Runbook folder
COPY_OPEN = "copy the command that opens it"
WHERE_TO_TYPE = ("To read or change a notebook, open it in JupyterLab: type its line in a terminal, in the "
                 "Runbook folder (the folder that holds index.html), or ask the agent to open it.")
# The pages of the Runbook that the Report page may link to outside its own folder: the Front page and the
# Prompt page. Never a notebook file. (A result under common|items/<x>/results/ is linked by `_local_link`.)
_PAGE_OK = re.compile(r"^(index\.html|prompt\.html)$")


class _Places:
    """Where the page of the Report route lies in its Runbook, and which pages of the Runbook it may link to.

    A link is made only to a page that is there: on the disk, or named in the switch's `pages` (the caller
    writes it in the same run). A link to a page that is not there would open nothing, so the path is printed
    instead. Off the Report route (`rep` is None), or with the page outside a Runbook, nothing is linked."""

    def __init__(self, spec, out, rep):
        self.root = self.page = None
        self.name = str(spec.runbook) if getattr(spec, "runbook", None) else None
        self.pixel_note = bool((rep or {}).get("display_items", True))
        self.written = set()
        self._rules = None
        if rep is None:
            return
        from cartoagent.pages import links
        base = Path(spec.base)
        try:
            page = links.normal(Path(out).resolve().relative_to(base.resolve()).as_posix())
        except ValueError:
            page = None
        if page and (base / "runbook.yaml").is_file():
            self.root, self.page = base, page
            self.written = {links.normal(str(p)) for p in rep.get("pages") or ()}

    def _kept(self, target):
        """The one link rule of the pages (`cartoagent.pages.links`): no link to a file the Runbook does not
        keep. When the rules cannot be read, being there decides alone."""
        if self._rules is None:
            try:
                from cartoagent.pages.links import Links
                self._rules = Links(self.root)
            except Exception:                           # noqa: BLE001  (an unreadable runbook.yaml)
                self._rules = False
        return True if self._rules is False else self._rules.decide(target).linked

    def href(self, target, anchor=None):
        """The address of `target` (a page, relative to the Runbook) written on this page, or None when no link
        is made: not one of the pages allowed, not there, or not kept."""
        if self.page is None or not target:
            return None
        from cartoagent.pages import links
        target = links.normal(str(target))
        if not target or not _PAGE_OK.match(target):
            return None
        if target not in self.written and not (self.root / target).is_file():
            return None
        return links.rel_href(self.page, target, anchor) if self._kept(target) else None

    def bar_link(self, target, words):
        """One entry of the top bar, or nothing when the page is not there."""
        href = self.href(target)
        return f'<a class="rb-page" href="{esc(href)}">{esc(words)}</a>' if href else ""


_ISO_TIME = re.compile(r"^(\d{4})-(\d\d)-(\d\d)"
                       r"(?:[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?$")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def plain_time(text):
    """A time as people write it: "2026-11-16T03:51:21" becomes "16 Nov 2026, 03:51", and the date
    "2026-11-16" becomes "16 Nov 2026". The clock is the one the time was written with (no time zone is worked
    out). Anything else is returned as it is."""
    m = _ISO_TIME.match(str(text).strip())
    if not m or not 1 <= int(m.group(2)) <= 12 or not 1 <= int(m.group(3)) <= 31:
        return str(text)
    day = f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}"
    return f"{day}, {m.group(4)}" if m.group(4) else day


def _when(text, rep):
    """`text` as the page prints a time: plain on the Report route, unchanged on the earlier route."""
    return str(text) if rep is None else plain_time(text)


def _maker_place(info):
    """What made a table, in the few words that end the hover text of a number: "Display item 01-panel", "the
    Report notebook", or the folder of the notebook in the Runbook ("common/04-scores"). None when not known."""
    if not info or not info.get("notebook"):
        return None
    nb = str(info["notebook"])
    if info.get("item"):
        return f'Display item {info["item"]}'
    if nb.startswith("summary/"):
        return REPORT_NOTEBOOK
    parts = nb.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 and parts[0] in ("common", "items") else nb


def _copy(line, words="copy", shown=True):
    """A line to copy with its control. One click on the line selects all of it; the control shows only when
    scripts run (assets/links.js) and says what to do when the browser will not copy. `shown` False: only the
    control, for a line that is already printed beside it."""
    code = f'<code class="copyline">{esc(line)}</code>' if shown else ""
    return (f'<span class="copy">{code}<button type="button" class="copybtn" data-copy="{esc(line)}">'
            f'{esc(words)}</button><span class="copysaid" aria-live="polite"></span></span>')


def _maker(rep, iid, path=None):
    """What made a figure, a flow or a table of the page: the facts of the switch's `figures` for the id,
    else those of `table_files` for the file (a table the page added by itself). None when not known."""
    info = ((rep or {}).get("figures") or {}).get(iid)
    if not info and path is not None and rep is not None:
        from cartoagent.pages import links
        info = (rep.get("table_files") or {}).get(links.normal(str(path)) or str(path))
    return info or None


def _auto_title(rep, file, info=None):
    """The title of a table that has none of its own (the page added it because numbers read it, or
    claims.yaml has no words for it): the heading above the step that made it, as the Front page titles it,
    else the name of the file."""
    info = info or (_maker(rep, None, file) if rep is not None else None)
    heading = re.sub(r"[`*]", "", str((info or {}).get("heading") or "")).strip()
    # the heading names the step, and one step may write several tables: the name of the file tells them apart
    return f"{heading}: {Path(file).name}" if heading else Path(file).name


def _dataset_rows(spec):
    """The rows of the context block that say where the data came from: one per Alias of runbook.yaml
    `datasets:`, with the full address of its Catalog (s3:// or https://) and the Samples runbook.yaml names
    for it (`pages.context.datasets_of`). An Alias given by an id is shown with the id and the words that no
    address is given; nothing is looked up. An Alias whose address the context of claims.yaml already holds
    gets no row. The rows are made when the page is written and are part of no spec, no round and no hash, so
    a Report written before they existed is not out of date for them. '' when nothing can be read."""
    try:
        from cartoagent.pages import context
        found = context.datasets_of(context._meta(Path(spec.base)))
    except Exception:                                   # noqa: BLE001  (the block then holds the words only)
        return ""
    said = " ".join(str(v) for v in spec.context.values())
    rows = []
    for d in found:
        if d["address"]:
            if d["address"] in said:
                continue
            where = f'<code style="overflow-wrap:anywhere">{esc(d["address"])}</code>'
        elif d["id"]:
            where = f"CartoStore id <code>{esc(d['id'])}</code> ({esc(context.NO_ADDRESS)})"
        else:
            where = esc(context.LOCAL_DATASET)
        n = len(d["samples"])
        samples = f"; Sample{'' if n == 1 else 's'}: {esc(', '.join(d['samples']))}" if n else ""
        rows.append(f"<tr><th>Dataset {esc(d['alias'])}</th><td>{where}{samples}</td></tr>")
    return "".join(rows)


def _names_tables(spec):
    """The Names tables of the Runbook of `spec` (runbook.yaml, `names:`), to tell them from other Judgement
    files. Empty when they cannot be read."""
    try:
        from cartoagent.pages import context
        return tuple(context.names_tables(context._meta(Path(spec.base))))
    except Exception:                                   # noqa: BLE001  (the note then counts plain files)
        return ()


def _rests(paths, names=(), note_id=None):
    """The note of a table whose step read Judgement files: how many and of which kinds on one line, the list
    folded under it. `note_id`: its id on the page (the strip of the table links to it)."""
    from cartoagent.pages.context import judgement_kinds
    n = len(paths)
    one = n == 1
    files = "".join(f"<li><code>{esc(p)}</code></li>" for p in paths)
    here = f' id="{esc(note_id)}"' if note_id else ""
    return (f'<details class="madeby rests"{here}><summary>The step that made this table read '
            f'{n} Judgement file{"" if one else "s"} (decided, not computed): {esc(judgement_kinds(paths, names))}. '
            f'Running a notebook does not change {"it" if one else "those"}; to change {"it" if one else "one"}, '
            f'ask the agent. <span class="fold-hint">Show the file{"" if one else "s"}</span></summary>'
            f'<ul>{files}</ul></details>')


def _notebook_name(path, title):
    """(the short name of a notebook as the other pages of the Runbook say it, the rest of its title as HTML):
    "07 Flows and dot plots" and what follows the colon of its title; "Display item 01-panel" for the notebook
    of a Display item; "the Report notebook"; the name of the file when the notebook has no title."""
    path, title = str(path), str(title or "").strip()
    head, colon, tail = title.partition(": ")
    plain = re.sub(r"[`*]", "", head).strip()
    parts = path.split("/")
    if path.startswith("summary/"):
        return REPORT_NOTEBOOK, ""
    elif len(parts) > 2 and parts[0] == "items":
        short = f"Display item {parts[1]}"
    else:
        short = plain or Path(path).stem
    if colon and (plain == short or plain == "Display item"):
        return short, code_marks(tail)
    return short, (code_marks(title) if title and re.sub(r"[`*]", "", title).strip() != short else "")


def _origin(info, places, what="figure", names=(), stays=None, note_id=None):
    """Where a figure, a flow or a table comes from, as one block under it: "made by" with the path of the
    notebook, the cell and the heading the step is under (plain text, no link), a control that copies the
    command that opens that notebook in JupyterLab (typed in the Runbook folder, as on the Front page), and the
    sentences that go with it. Empty when
    nothing is known. `what`: "figure" | "table" | "text". `names`: the Names tables of the Runbook.

    `stays` (a table): the title of the table as HTML. The "made by" line is then written with it in a strip
    of its own (`.tbl-from`) that stays in view under the top bar while the open table is on the screen, so
    that a reader who lands on row 64 from a number still sees what made the table. When the step that made
    the table read Judgement files, the strip says so in a few words that link to the note about them
    (`note_id`: the id that note gets)."""
    if not info:
        return ""
    out = []
    strip = ""
    nb = str(info["notebook"]) if info.get("notebook") else None
    rests = [str(p) for p in info.get("rests_on") or []] if what == "table" else []
    if nb:
        # plain text: a page never links to a notebook (a browser shows an .ipynb file as raw text), and a
        # reader opens it in JupyterLab by its path
        cell = f", cell {int(info['cell'])}" if isinstance(info.get("cell"), int) else ""
        under = f', under &ldquo;{code_marks(info["heading"])}&rdquo;' if info.get("heading") else ""
        line = f'made by <code>{esc(nb)}</code>{cell}{under}'
        first = f'<span class="madeby">{line}</span>' + _copy(OPEN_NOTEBOOK + nb, COPY_OPEN, shown=False)
        if stays is not None:
            reads = ""
            if rests and note_id:
                reads = (f'<a class="tbl-reads" href="#{esc(note_id)}">reads {len(rests)} Judgement '
                         f'file{"" if len(rests) == 1 else "s"}</a>')
            strip = f'<div class="tbl-from"><span class="tbl-name">Table: {stays}</span>{first}{reads}</div>'
        else:
            out.append(first)
        steps = info.get("steps")
        if isinstance(steps, int) and steps > 1 and what != "text":
            before = "One earlier step of that notebook prepares" if steps == 2 else \
                f"{steps - 1} earlier steps of that notebook prepare"
            out.append(f'<span class="madeby">{before} what this {what} is made from.</span>')
    if info.get("free_code"):
        out.append('<span class="madeby free">made by code that is not a cartoagent command</span>')
    elif nb and what == "figure" and not info.get("item") and (places is None or places.pixel_note):
        out.append(f'<span class="madeby">{NOT_PIXEL_CHECKED}</span>')
    if rests:
        out.append(_rests(rests, names, note_id))
    return (f'<div class="origin">{"".join(out)}</div>' if out else "") + strip


def _claims_kept(spec, places):
    """The line under the heading of the claims: where their words are kept and how to change them."""
    if places is None or places.page is None:
        return ""
    try:
        kept = Path(spec.path).resolve().relative_to(Path(spec.base).resolve()).as_posix()
    except ValueError:
        return ""
    return (f'<p class="note-local claims-kept">The wording and status of each claim are kept in '
            f'<code>{esc(kept)}</code>. To change them, ask the agent.</p>')


def _count(n, word):
    """'1 note', '2 notes'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def _notes(rep):
    notes = [str(n) for n in (rep or {}).get("notes") or []]
    if not notes:
        return ""
    return (f'<details class="block"><summary><span class="badge">{_count(len(notes), "note")}</span></summary><ul>'
            + "".join(f"<li>{code_marks(n)}</li>" for n in notes) + "</ul></details>")


_WARN = re.compile(r"^(?P<lead>note for the author: |ERROR: )?(?P<what>item|claim|number|table|figure|notebook) "
                   r"(?P<id>[^\s:]+): (?P<rest>.+)$", re.S)
_NOT_AN_ITEM = re.compile(r"^(?P<file>\S+) is not a display item\b")
_CAPTION_LEANS = re.compile(r'^its caption begins "(?P<words>[^"]*)"')
_VARIES = re.compile(r'"[^"]*"|\S*[/\\]\S*|\b\d[\d.,]*\b')


NOT_ITEMS = ("figures are not Display items. Each is made again by its notebook, but it is not compared pixel "
             "by pixel with a kept image.")
NOT_ITEMS_HOW = "To make one a Display item:"
CAPTIONS_LEAN = ("captions begin with words that point to another figure. A figure can be opened alone, so each "
                 "caption should say itself what it shows.")


def warning_groups(lines):
    """The check warnings by kind, in the order each kind first comes: [(key, [(id or None, detail, the whole
    line)])]. The Report page and the terminal of `report export` both count and word the warnings from this.

    key[0] is 'not-an-item' (detail: the file), 'caption' (detail: the words the caption begins with), 'same'
    (lines that say the same about different things: the same words once the name they start with, quoted
    text, paths and numbers are left out; key[2] is what they are about, key[3] the shared words) or 'one' (a
    line of no known shape). Repeated lines count once."""
    groups, order = {}, []
    for line in dict.fromkeys(str(x) for x in lines):
        m = _WARN.match(line)
        key, part = ("one", line), (None, line, line)
        if m:
            rest = m.group("rest")
            item, leans = _NOT_AN_ITEM.match(rest), _CAPTION_LEANS.match(rest)
            if m.group("what") == "item" and item:
                key, part = ("not-an-item",), (m.group("id"), item.group("file"), line)
            elif m.group("what") == "item" and leans:
                key, part = ("caption",), (m.group("id"), leans.group("words"), line)
            else:
                key = ("same", m.group("lead") or "", m.group("what"), _VARIES.sub("\u2026", rest))
                part = (m.group("id"), rest, line)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(part)
    return [(key, groups[key]) for key in order]


def count_warnings(lines):
    """(how many check warnings, of how many kinds), as the Report page counts them."""
    kinds = _warning_kinds(lines)
    return sum(len(parts) for _, parts in kinds), len(kinds)


def _warning_kinds(lines):
    """The check warnings by kind for the page: [(headline as HTML or None, [one line as HTML])]. A kind with
    one line, or a line of no known shape, has no headline and is shown as it is. Two kinds have words of
    their own (a figure that is not a Display item; a caption that points to another figure)."""
    out = []
    for key, found in warning_groups(lines):
        n = len(found)
        if n == 1 or key[0] == "one":
            out += [(None, [code_marks(line)]) for _, _, line in found]
        elif key[0] == "not-an-item":
            out.append((f"{n} {NOT_ITEMS} {NOT_ITEMS_HOW} <code>cartoagent figures add</code> followed by the "
                        "path of its file, as the list gives it.",
                        [f"<code>{esc(i)}</code>: <code>{esc(d)}</code>" for i, d, _ in found]))
        elif key[0] == "caption":
            out.append((f"{n} {CAPTIONS_LEAN}",
                        [f"<code>{esc(i)}</code>: begins &ldquo;{esc(d)}&rdquo;" for i, d, _ in found]))
        else:
            out.append((f'{n} {esc(key[2])}s, each with this warning: {code_marks(key[3])}',
                        [code_marks(line) for _, _, line in found]))
    return out


def _warnings(lines):
    """The check warnings at the top of the page of the Report route: the count, then one line per kind with
    its own count and its list folded."""
    kinds = _warning_kinds(lines)
    n = sum(len(parts) for _, parts in kinds)
    rows = []
    for head, parts in kinds:
        if head is None:
            rows += [f'<p class="warn-one">{p}</p>' for p in parts]
        else:
            rows.append(f'<details class="warn-kind"><summary>{head} <span class="fold-hint">Show the list'
                        f'</span></summary><ul>{"".join(f"<li>{p}</li>" for p in parts)}</ul></details>')
    said = f'{n} check warning{"" if n == 1 else "s"}'
    of = f" of {len(kinds)} kinds" if len(kinds) > 1 and n > len(kinds) else ""
    return (f'<div class="warns" id="check-warnings"><p class="warns-head"><span class="badge warn">{said}</span>'
            f'{of}</p>{"".join(rows)}</div>')


def _notebook_list(notebooks, places=None):
    """The notebooks part of the Report route: each notebook by its name, then the line that opens it in
    JupyterLab with a copy control (the same line as on the Front page; never a link: a browser cannot show a
    notebook file), then its Free cell code and the files that code made."""
    if not notebooks:
        return "<p>No notebooks listed.</p>"
    lis = []
    for nb in notebooks:
        path = str(nb.get("path"))
        # the short name the other pages use ("07 Flows and dot plots"), the rest of the title after it, and
        # under it the line that opens the notebook
        short, rest = _notebook_name(path, nb.get("title"))
        name = f'<span class="nbname" title="{esc(path)}">{esc(short)}</span>'
        li = f'<li>{name}{": " + rest if rest else ""}<div class="runline">{_copy(OPEN_NOTEBOOK + path)}</div>'
        free, made = nb.get("free_code") or [], nb.get("free_files") or []
        if free or made:
            cells = []
            for c in free:
                if isinstance(c, dict):
                    head = f'<div class="src">cell {esc(str(c["cell"]))}</div>' if c.get("cell") is not None else ""
                    cells.append(f'{head}<pre class="code"><code>{esc(str(c.get("code") or ""))}</code></pre>')
                else:
                    cells.append(f'<pre class="code"><code>{esc(str(c))}</code></pre>')
            files = ""
            if made:
                files = ('<p>Files this code made:</p><ul>'
                         + "".join(f"<li><code>{esc(str(p))}</code></li>" for p in made) + "</ul>")
            wrote = f"; it made {_count(len(made), 'file')}" if made else ""
            li += ('<details class="block free"><summary>Code in this notebook that is not a cartoagent command '
                   f'(not tested): {_count(len(free), "cell")}{wrote}</summary>{"".join(cells)}{files}</details>')
        lis.append(li + "</li>")
    return (f'<p class="note-local">The notebooks of this Runbook, in the order they run. {WHERE_TO_TYPE}</p>'
            f'<ol class="nblist">{"".join(lis)}</ol>')


def newer_results_line(date, draft=DRAFT_PAGE):
    """The one visible line put at the top of a kept Report while a Draft is the newest export."""
    return ('<div class="newer-results" role="alert" style="margin:1rem 0 0;padding:.7rem 1rem;'
            'border:2px solid var(--warn);border-radius:8px;background:var(--warn-bg);color:var(--warn);'
            'font-weight:600">Newer results exist and have not been re-checked. This page shows the Claims as '
            f'of {esc(str(date))}; see <code>{esc(str(draft))}</code>.</div>')


def put_notice(page, line):
    """`page` (HTML text) with `line` at its marked place; whatever was there before is replaced, so the line is
    never there twice. An empty `line` clears the place. A page without the marked place (one written by
    `report build`) gets it right after `<main>`."""
    block = NOTICE_OPEN + line + NOTICE_CLOSE
    if _NOTICE.search(page):
        return _NOTICE.sub(lambda m: block, page, count=1)
    if not line:
        return page
    if "<main>" not in page:
        raise ValueError("not a cartoagent report page: no <main>")
    return page.replace("<main>", "<main>\n" + block, 1)


def put_newer_results(path, date, draft=DRAFT_PAGE):
    """Put the "newer results exist" line at the top of the page file `path` (once, however often it is
    called). Returns whether the file changed."""
    return _rewrite_notice(path, newer_results_line(date, draft))


def clear_newer_results(path):
    """Take the "newer results exist" line off the page file `path`. Returns whether the file changed."""
    return _rewrite_notice(path, "")


def _rewrite_notice(path, line):
    path = Path(path)
    old = path.read_text(encoding="utf-8")
    new = put_notice(old, line)
    if new == old:
        return False
    path.write_text(new, encoding="utf-8")
    return True


_OWN_NUMBER = re.compile(r"^\s*\(?\d+[a-z]?[).:]")


def _numbered(i, title):
    """'3. Title', unless the title carries its own number such as '(3a) ...' or '2. ...'."""
    t = esc(str(title))
    return t if _OWN_NUMBER.match(str(title)) else f"{i}. {t}"


def _pill(s):
    return f'<span class="pill st-{esc(str(s))}">{esc(STATUS_LABEL.get(s, str(s)))}</span>'


_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")


def _plain(text, snap):
    """Statement text for the diff: {{num:x}} -> its display in that round, {{item:x}} -> title, no ** / `."""
    nums, items = (snap or {}).get("numbers", {}), (snap or {}).get("items", {})

    def sub(m):
        kind, rid = m.group(1), m.group(2)
        if kind == "num" and rid in nums:
            return str(nums[rid].get("display"))
        if kind == "item" and items.get(rid):
            return str(items[rid])
        return f"[{rid}]"
    t = REF_RE.sub(sub, str(text or ""))
    return re.sub(r"\*\*|`", "", re.sub(r"\s+", " ", t)).strip()


def word_diff(a, b):
    """HTML of b with words removed from a in <del> and words added in <ins> (whitespace kept)."""
    import difflib
    ta, tb = _TOKEN.findall(a), _TOKEN.findall(b)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(esc("".join(ta[i1:i2])))
            continue
        if op in ("delete", "replace"):
            out.append(f"<del>{esc(''.join(ta[i1:i2]))}</del>")
        if op in ("insert", "replace"):
            out.append(f"<ins>{esc(''.join(tb[j1:j2]))}</ins>")
    return "".join(out)


def _changes(ci):
    d = ci.get("diff")
    hist = ci.get("history") or []
    parts = ['<section id="changes"><h2>Changes since the previous round</h2>']
    if not ci.get("history_enabled", True):
        parts.append("<p>History is off for this build (<code>--no-history</code>).</p>")
    elif d is None:
        parts.append("<p>First round for this report: nothing to compare yet. The next build will show what changed.</p>")
    else:
        parts.append(f'<p>Compared with round {esc(str(d["from_round"]))} '
                     f'({esc(_when(d["from_date"], ci.get("report")))}): '
                     f'{d["n_changes"]} change(s).</p><div class="diff">')

        def block(title, lis):
            if lis:
                parts.append(f"<h4>{title}</h4><ul>{''.join(lis)}</ul>")
        block("Status changes", [f'<li>{esc(x["title"])}: {_pill(x["from"])} &rarr; {_pill(x["to"])}</li>'
                                 for x in d["status_changed"]])
        block("New claims", [f'<li>{_pill(x["status"])} {esc(x["title"])}</li>' for x in d["claims_added"]])
        block("Removed claims", [f'<li><span class="old">{esc(x["title"])}</span></li>' for x in d["claims_removed"]])
        snaps = {s.get("round"): s for s in hist}
        prev_s, cur_s = snaps.get(d["from_round"], {}), snaps.get(ci.get("round"), {})
        block("Edited statements", [f'<li><b>{esc(x["title"])}</b><div class="wdiff">'
                                    f'{word_diff(_plain(x["from"], prev_s), _plain(x["to"], cur_s))}</div></li>'
                                    for x in d["statement_changed"]])
        block("Renamed claims", [f'<li><span class="old">{esc(str(x["from"]))}</span> &rarr; {esc(str(x["to"]))}</li>'
                                 for x in d["title_changed"]])

        def delta(x):
            return f' (&Delta; {x["delta"]:+.4g})' if x.get("delta") is not None else ""
        block("Numbers changed", [f'<li>{esc(str(x["label"]))}: <span class="old">{esc(str(x["from_display"]))}</span>'
                                  f' &rarr; <b>{esc(str(x["to_display"]))}</b>{delta(x)}</li>' for x in d["numbers_changed"]])
        block("Numbers added", [f'<li>{esc(str(x["label"]))}: {esc(str(x["display"]))}</li>' for x in d["numbers_added"]])
        block("Numbers removed", [f'<li class="old">{esc(str(x["label"]))}: {esc(str(x["display"]))}</li>'
                                  for x in d["numbers_removed"]])
        block("Items added", [f'<li><a href="#item-{esc(x["id"])}">{esc(x["title"])}</a></li>' for x in d["items_added"]])
        block("Items removed", [f'<li class="old">{esc(x["title"])}</li>' for x in d["items_removed"]])
        block("New questions", [f"<li>{inline(q, None)}</li>" for q in d["questions_added"]])
        block("Questions dropped (answered or withdrawn)", [f'<li class="old">{inline(q, None)}</li>'
                                                            for q in d["questions_removed"]])
        if not d["n_changes"]:
            parts.append("<p>No changes in claims, numbers, items or questions.</p>")
        parts.append("</div>")
    if hist:
        rows = []
        for s in hist:
            cnt = {k: sum(1 for c in s.get("claims", []) if c.get("status") == k) for k in STATUSES}
            rows.append(f'<tr><td class="n">{s.get("round")}</td>'
                        f'<td>{esc(_when(s.get("date"), ci.get("report")))}</td>'
                        + "".join(f'<td class="n">{cnt[k]}</td>' for k in STATUSES)
                        + f'<td class="n">{len(s.get("numbers", {}))}</td><td class="n">{len(s.get("items", {}))}</td></tr>')
        parts.append('<h4>Round history</h4><div class="tbl-wrap"><table class="data"><thead><tr><th>Round</th><th>Date</th>'
                     + "".join(f"<th>{STATUS_LABEL[k]}</th>" for k in STATUSES)
                     + f'<th>Numbers</th><th>Items</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        if ci.get("history_dir"):
            parts.append(f'<p class="note-local">Snapshots: <code>{esc(_rel(ci["history_dir"], Path(ci["out"]).parent))}</code></p>')
    parts.append("</section>")
    return "".join(parts)


def _commands(spec, html_dir, notebooks=None, max_chars=300_000, places=None):
    name = "Commands" if notebooks is None else "Notebooks, in the order of a run"
    parts = [f'<section id="commands"><h2>{name}</h2>']
    if notebooks is not None:
        parts.append(_notebook_list(notebooks, places))
    elif not spec.commands:
        parts.append("<p>No command files listed in the spec.</p>")
    for j, c in enumerate(spec.commands):
        cid = f"cmd-{j + 1}"
        if c.get("path"):
            p = spec.resolve(c["path"])
            if not p.exists():
                parts.append(f'<p class="badge warn">MISSING {esc(str(c["path"]))}</p>')
                continue
            txt = p.read_text(errors="replace")
            src = _local_link(p, html_dir, str(c["path"]), str(c["path"]))
        else:
            txt, src = str(c["text"]), ""
        trunc = ""
        if len(txt) > max_chars:
            trunc = f' <span class="badge warn">truncated to {max_chars:,} of {len(txt):,} characters</span>'
            txt = txt[:max_chars]
        nlines = txt.count("\n") + 1
        parts.append(f'<details class="block"{" open" if j == 0 else ""}><summary>{esc(str(c["title"]))} '
                     f'<span class="src">{nlines} lines</span>{trunc}</summary>'
                     + (f'<div class="prose">{md(c.get("caption"))}</div>' if c.get("caption") else "")
                     + f'<div class="codebar"><button class="iconbtn copy" type="button" data-target="{cid}">Copy</button>{src}</div>'
                       f'<pre class="code" id="{cid}"><code>{esc(txt)}</code></pre></details>')
    parts.append("</section>")
    return "".join(parts)


def _provenance(spec, ci, html_dir, max_rows=3000):
    rows, seen = [], set()
    for g in spec.provenance:
        for f in sorted(glob.glob(str(spec.resolve(g)), recursive=True)):
            if f in seen:
                continue
            seen.add(f)
            cmd, when = _argv_text(f, spec.base)
            try:
                rel = os.path.relpath(f, spec.base)
            except ValueError:
                rel = f
            rows.append((rel, cmd or "", _when(when or "", ci.get("report"))))
    trunc = ""
    if len(rows) > max_rows:
        trunc = f' <span class="badge warn">showing {max_rows} of {len(rows)}</span>'
        rows = rows[:max_rows]
    from cartoagent.tools import relativize
    # paths relative to the HTML's folder (a Summary is tracked: no machine-specific paths)
    info = [("Spec", _rel(spec.path, html_dir)), ("Paths relative to", _rel(spec.base, html_dir)),
            ("Built", _when(ci["built"], ci.get("report"))),
            *([("This page", "a local file; nothing was published")] if ci.get("report") is not None else []),
            ("Build command", relativize(ci.get("build_cmd") or "", spec.base)), ("cartoagent", f'{ci.get("version")} (git {ci.get("git_commit") or "n/a"})'),
            ("Images embedded", f'{ci.get("n_images", 0)} ({ci.get("img_mb", 0):.1f} MB; long side <= {ci["max_px"]} px)'),
            ("Interactive Sankey", f"plotly.js {PLOTLY_URL} if online, else built-in SVG" if ci.get("cdn", True)
             else "built-in SVG only (--no-cdn)")]
    parts = ['<section id="provenance"><h2>Provenance</h2><table class="ctx">'
             + "".join(f"<tr><th>{esc(k)}</th><td><code>{esc(v)}</code></td></tr>" for k, v in info) + "</table>"]
    if rows:
        body = "".join(f'<tr id="prov-{i}"><td>{esc(r[0])}</td><td title="{esc(r[1])}">{esc(r[1])}</td><td>{esc(r[2])}</td></tr>'
                       for i, r in enumerate(rows))
        parts.append(f'<details class="tbl" id="prov-files"><summary>{len(rows)} provenance records{trunc}</summary>'
                     f'<div class="tbl-body"><div class="tbl-tools"><input class="search tbl-q" type="search" '
                     f'placeholder="Filter (file or command)" data-table="tbl-prov" data-count="cnt-prov" '
                     f'aria-label="Filter provenance records">'
                     f'<span id="cnt-prov">{len(rows)} rows</span></div><div class="tbl-wrap">'
                     f'<table class="data" id="tbl-prov"><thead><tr><th>Record</th><th>Command</th><th>Time</th></tr></thead>'
                     f'<tbody>{body}</tbody></table></div></div></details>')
    parts.append("</section>")
    return "".join(parts)


def now_iso():
    return _dt.datetime.now().isoformat(timespec="seconds")


__all__ = ["render", "word_diff", "embed_image", "find_provenance", "md", "inline", "render_table", "PLOTLY_URL", "now_iso",
           "plain_time", "round_as_text", "cell_id", "code_marks",
           "put_newer_results", "clear_newer_results", "put_notice", "newer_results_line", "drop_unused_embedded"]
