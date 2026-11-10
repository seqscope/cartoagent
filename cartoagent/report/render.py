"""Render a checked report spec into one self-contained HTML file.

Images are embedded as data URIs (large PNGs as lossless WebP, downscaled past --max-px); Sankey specs are embedded as JSON and
drawn with plotly.js from a pinned CDN when it loads, else by a built-in SVG renderer (and the
static PNG stays available). Tables are embedded as HTML with sortable headers and a filter box.
"""

import base64
import datetime as _dt
import glob
import html
import json
import logging
import os
import re
import shlex
from pathlib import Path

from cartoagent.report.sankey import load_sankey
from cartoagent.report.spec import REF_RE, STATUSES, dumps_json_for_html

log = logging.getLogger("cartoagent")

PLOTLY_URL = "https://cdn.plot.ly/plotly-2.35.2.min.js"
ASSETS = Path(__file__).resolve().parent / "assets"
STATUS_LABEL = {"supported": "Supported", "partial": "Partial", "not-supported": "Not supported", "open": "Open"}

esc = html.escape


# ------------------------------------------------------------------ images

_EMBED_CACHE = {}


def embed_image(path, max_px=2000, max_bytes=2_500_000):
    """Cached `_embed_image` (keyed by path, mtime, size and limits)."""
    st = Path(path).stat()
    key = (str(Path(path).resolve()), st.st_mtime_ns, st.st_size, max_px, max_bytes)
    if key not in _EMBED_CACHE:
        _EMBED_CACHE[key] = _embed_image(path, max_px, max_bytes)
    return _EMBED_CACHE[key]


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

    def num(self, nid):
        n = self.numbers.get(nid)
        if n is None:
            return f'<span class="num lit">{{{{num:{esc(nid)}}}}}</span>'
        anchor = self.row_anchor(n)
        tip = esc(n["label"] + (f" ({n['source']['tsv']}, row {n['source']['row_index'] + 1}, "
                                f"column {n['source']['col']})" if n["source"] else " (literal; no source table)"))
        if anchor:
            return f'<a class="num" href="#{anchor}" title="{tip}">{esc(n["display"])}</a>'
        return f'<span class="num lit" title="{tip}">{esc(n["display"])}</span>'

    def item(self, iid):
        it = self.items.get(iid)
        title = esc(str(it.get("title") if it else iid))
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


def render_table(tid, header, rows, columns=None, max_rows=1000, keep_rows=()):
    """HTML table; row i (0-based data row of the file) gets id row-<tid>-<i>. Returns (html, shown, total)."""
    cols = [header.index(c) for c in columns] if columns else list(range(len(header)))
    total = len(rows)
    keep = set(range(min(total, max_rows))) | {i for i in keep_rows if 0 <= i < total}
    idx = sorted(keep)
    th = "<th>#</th>" + "".join(f"<th>{esc(header[c])}</th>" for c in cols)
    body = []
    for i in idx:
        r = rows[i]
        tds = "".join(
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


def _local_link(target, html_dir, text, label):
    """`<a href>` to `target` when it lies inside the HTML's folder (and so is published with it, e.g. summary/);
    otherwise plain `<code>label</code>`, because a link to ../run.sh breaks once summary/ is copied elsewhere."""
    try:
        Path(target).resolve().relative_to(Path(html_dir).resolve())
    except ValueError:
        return f'<code class="note-local">{esc(label)}</code>'
    return f'<a href="{esc(_rel(target, html_dir))}" class="note-local">{esc(text)}</a>'


def render(spec, numbers, ctx_info):
    """ctx_info: dict with out (Path), history (list), diff, round, date, tables (TableCache),
    max_px, max_image_bytes, cdn (bool), build_cmd, warnings (list), git_commit, version."""
    out = Path(ctx_info["out"])
    html_dir = out.parent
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
                tid = "src-" + re.sub(r"[^A-Za-z0-9]+", "-", n["source"]["tsv"]).strip("-").lower()
                it = {"id": tid, "kind": "table", "path": n["source"]["tsv"], "title": Path(n["source"]["tsv"]).name,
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
            html_card, nbytes = _card(it, spec, ctx, html_dir, ctx_info, js_items, warnings)
            total_img += nbytes
            gallery.append(html_card)

    # ---- tables
    table_html = []
    for it in [x for x in spec.items if x["kind"] == "table"] + auto_tables:
        p = spec.resolve(it["path"])
        if not p.exists():
            table_html.append(f'<p class="badge warn">MISSING table {esc(str(it["path"]))}</p>')
            continue
        header, rows = tables.get(p)
        mr = int(it.get("max_rows", 1000))
        tbl, shown, total = render_table(it["id"], header, rows, columns=it.get("columns"), max_rows=mr,
                                         keep_rows=keep_rows.get(it["id"], ()))
        trunc = (f' <span class="badge warn">showing {shown} of {total} rows (first {mr} plus cited rows)</span>'
                 if shown < total else "")
        if shown < total and ctx_info.get("log", True):
            log.info("table %s: showing %d of %d rows", it["id"], shown, total)
        cnt_id = f"cnt-{it['id']}"
        local = _local_link(p, html_dir, "local file", str(it["path"]))
        open_attr = "" if it.get("auto") else " open"
        table_html.append(
            f'<details class="tbl" id="item-{esc(it["id"])}"{open_attr}><summary>{esc(str(it.get("title")))}'
            f'<span class="src">{esc(str(it["path"]))}</span>{trunc}</summary><div class="tbl-body">'
            + (f'<div class="cap prose">{md(it.get("caption"), ctx)}</div>' if it.get("caption") else "")
            + f'<div class="tbl-tools"><input class="search tbl-q" type="search" placeholder="Filter rows" '
              f'data-table="tbl-{esc(it["id"])}" data-count="{cnt_id}" aria-label="Filter rows">'
              f'<span id="{cnt_id}">{shown} of {total} rows</span><span>Click a header to sort.</span>'
              f'{local}</div>'
              f'<div class="tbl-wrap">{tbl}</div></div></details>')

    # ---- claims
    claim_html = []
    diff = ctx_info.get("diff")
    for i, c in enumerate(spec.claims, 1):
        claim_html.append(_claim(i, c, ctx, items, numbers, diff))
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
    if gallery:
        nav.append(("gallery", "Gallery"))
    if table_html:
        nav.append(("tables", "Tables"))
    if spec.questions:
        nav.append(("questions", f"Questions ({len(spec.questions)})"))
    nav += [("changes", "Changes"), ("commands", "Commands"), ("provenance", "Provenance")]

    meta = []
    if spec.runbook:
        meta.append(f"Runbook <code>{esc(str(spec.runbook))}</code>")
    meta.append(f"Round {ctx_info['round']}")
    meta.append(f"Date {esc(ctx_info['date'])}")
    meta.append(f"Built {esc(ctx_info['built'])}")
    meta.append("Local file; not published")

    strip = "".join(
        f'<div class="stat"><div class="n">{counts[s]}</div><div class="l"><span class="pill st-{s}">'
        f'{STATUS_LABEL[s]}</span></div></div>' for s in STATUSES)
    ctx_rows = "".join(f"<tr><th>{esc(str(k))}</th><td>{inline(v, ctx)}</td></tr>" for k, v in spec.context.items())
    warn_html = ""
    if ctx_info.get("check_warnings"):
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
        group_chips = ('<div class="chips" id="gallery-filter" data-active="all" role="group" aria-label="Filter display items">'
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

    body = [
        f'<div class="hero"><h1>{esc(spec.title)}</h1>'
        + (f'<div class="sub">{inline(spec.subtitle, ctx)}</div>' if spec.subtitle else "")
        + f'<div class="meta-line">{"".join(f"<span>{m}</span>" for m in meta)}</div></div>',
        f'<section id="summary"><h2>Summary</h2><div class="prose">{md(spec.summary, ctx)}</div>'
        f'<div class="strip">{strip}</div>'
        + (f'<table class="ctx">{ctx_rows}</table>' if ctx_rows else "") + warn_html + "</section>",
        f'<section id="claims"><h2>Key messages and evidence</h2>{claim_chips}{"".join(claim_html) or "<p>No claims yet.</p>"}</section>',
        *sec_html,
    ]
    if gallery:
        body.append(f'<section id="gallery"><h2>Display items</h2>{group_chips}<div class="gallery">{"".join(gallery)}</div></section>')
    if table_html:
        body.append(f'<section id="tables"><h2>Tables</h2><p class="note-local">Numbers in the claims link to '
                    f'their source row, which is highlighted.</p>{"".join(table_html)}</section>')
    if questions:
        body.append(questions)
    body.append(_changes(ctx_info))
    body.append(_commands(spec, html_dir))
    body.append(_provenance(spec, ctx_info, html_dir))
    if spec.notes:
        body.append(f'<section id="notes"><h2>Notes</h2><div class="prose">{md(spec.notes, ctx)}</div></section>')

    css = (ASSETS / "report.css").read_text()
    js = (ASSETS / "report.js").read_text()
    has_sankey = any(it["kind"] == "sankey" and it.get("spec") for it in spec.items)
    plotly = (f'<script src="{PLOTLY_URL}" async onload="CAReport.plotlyReady()" '
              f'onerror="CAReport.plotlyFailed()"></script>') if (has_sankey and ctx_info.get("cdn", True)) else ""
    navhtml = "".join(f'<a href="#{a}">{esc(t)}</a>' for a, t in nav)
    data_json = dumps_json_for_html({"items": js_items, "round": ctx_info["round"]})
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="cartoagent report">
<title>{esc(spec.title)}</title>
<style>
{css}
</style>
</head>
<body>
<div class="topbar"><div class="topbar-in"><span class="brand">{esc(spec.title)}</span>
<nav class="toc" aria-label="Sections">{navhtml}</nav>
<button class="iconbtn" id="theme-btn" type="button" title="Switch theme">Theme: auto</button></div></div>
<main>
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


def _card(it, spec, ctx, html_dir, ctx_info, js_items, warnings):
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
                img_uri, info = embed_image(p, ctx_info["max_px"], ctx_info["max_image_bytes"])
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
    if when:
        row.append(f"<span>made {esc(str(when))}</span>")
    if kind in ("image", "sankey") and png:
        row.append(_display_mark(spec, ctx_info, spec.resolve(png)))
    how_html = (f'<details class="how"><summary>How it was made</summary><pre>{esc(how)}</pre></details>' if how else "")
    wide = " wide" if kind == "sankey" or it.get("wide") else ""
    has_png = "1" if (kind == "sankey" and img_uri) else "0"
    return (f'<figure class="card{wide}" id="item-{esc(iid)}" data-item="{esc(iid)}" data-kind="{kind}" '
            f'data-has-png="{has_png}" data-group="{group}" data-search="{search}">{media}'
            f'<figcaption><div class="t">{esc(title)}</div>'
            + (f'<div class="cap">{cap}</div>' if cap else "")
            + f'<div class="row">{"".join(row)}</div>{how_html}</figcaption></figure>'), nbytes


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
                f'{esc("display item " + d["name"] + ": image changed since")}</span>')
    st = d.get("status", "unchecked")
    tip = {"verified": "rebuilt without an agent and identical to the original",
           "unchecked": "not rebuilt yet (cartoagent figures verify)",
           "differs": "the rebuild differs from the original",
           "failed": "the rebuild failed"}.get(st, st)
    return f'<span class="ditem {esc(st)}" title="{esc(tip)}">{esc(I.mark_text(d))}</span>'


def _claim(i, c, ctx, items, numbers, diff):
    st = c["status"]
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
    return (f'<article class="claim" id="claim-{esc(c["id"])}" data-status="{st}"><header>'
            f'<span class="pill st-{st}">{STATUS_LABEL[st]}</span><h3>{_numbered(i, c["title"])}</h3>{chg}</header>'
            f'<div class="stmt prose">{md(c.get("statement"), ctx)}</div>'
            f'<div class="cols"><div>{left}</div><div>{right}</div></div></article>')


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
        parts.append(f'<p>Compared with round {esc(str(d["from_round"]))} ({esc(str(d["from_date"]))}): '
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
            rows.append(f'<tr><td class="n">{s.get("round")}</td><td>{esc(str(s.get("date")))}</td>'
                        + "".join(f'<td class="n">{cnt[k]}</td>' for k in STATUSES)
                        + f'<td class="n">{len(s.get("numbers", {}))}</td><td class="n">{len(s.get("items", {}))}</td></tr>')
        parts.append('<h4>Round history</h4><div class="tbl-wrap"><table class="data"><thead><tr><th>Round</th><th>Date</th>'
                     + "".join(f"<th>{STATUS_LABEL[k]}</th>" for k in STATUSES)
                     + f'<th>Numbers</th><th>Items</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        if ci.get("history_dir"):
            parts.append(f'<p class="note-local">Snapshots: <code>{esc(_rel(ci["history_dir"], Path(ci["out"]).parent))}</code></p>')
    parts.append("</section>")
    return "".join(parts)


def _commands(spec, html_dir, max_chars=300_000):
    parts = ['<section id="commands"><h2>Commands</h2>']
    if not spec.commands:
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
            rows.append((rel, cmd or "", str(when or "")))
    trunc = ""
    if len(rows) > max_rows:
        trunc = f' <span class="badge warn">showing {max_rows} of {len(rows)}</span>'
        rows = rows[:max_rows]
    from cartoagent.tools import relativize
    # paths relative to the HTML's folder (a Summary is tracked: no machine-specific paths)
    info = [("Spec", _rel(spec.path, html_dir)), ("Paths relative to", _rel(spec.base, html_dir)),
            ("Built", ci["built"]), ("Build command", relativize(ci.get("build_cmd") or "", spec.base)), ("cartoagent", f'{ci.get("version")} (git {ci.get("git_commit") or "n/a"})'),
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


__all__ = ["render", "word_diff", "embed_image", "find_provenance", "md", "inline", "render_table", "PLOTLY_URL", "now_iso"]
