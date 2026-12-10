"""Per-cell ROI review: turn per-cell calls into CartoScope ROIs for a human to look at, and merge the verdicts
back onto the analysis table (`cartoagent roi review build | merge`).

The loop (skills/define-regions/reference/cartoagent/per-cell-review.md):
 1. an analysis on segmented cells gives one polygon per cell (an `extract --cells` boundaries table, or a GeoJSON
    FeatureCollection with one feature per cell whose properties hold its calls and metrics) and a SHORT selection
    of cells that need a human eye (selection.tsv: cell, title, reason [, color]); a dozen, not the cohort;
 2. `build` writes one CartoScope ROI file per selected cell (per_roi/NN_<title>.geojson, the cell's largest
    fragment), all of them in rois_native.json, optionally a browser staging file (stage_rois.js), and a
    verification sheet (verification_sheet.tsv) with an empty `verdict` and `note` per cell;
 3. the user uploads per_roi/ in CartoScope (the cartoscope-roi-geojson skill), looks at each ROI and fills the sheet;
 4. `merge` joins the verdicts onto the analysis table by cell id; a verdict outside VERDICTS is refused.

Titles encode the call (the reviewer sees the claim before the cell); the title's prefix before the first '_'
is the class, which picks the colour (--colors PREFIX=HEX) and the neighbour-chaining group (order 'abut').
"""

import csv
import gzip
import json
import logging
import re
from pathlib import Path

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

# The sheet's structural columns (the review loop's own fields); the analysis's metric columns go between them
# (--sheet-cols, an analysis choice: no default) and the reviewer's columns close the row.
SHEET_HEAD = ["title", "cell", "reason", "list_order", "n_fragments"]
SHEET_TAIL = ["verdict", "note"]
VERDICTS = ("spillover", "merged-cell", "real-expression", "mis-assigned", "clean", "unclear")
VERDICT_HELP = {
    "spillover": "foreign molecules inside the outline come from a neighbour; the outline itself is plausible",
    "merged-cell": "the outline covers two cells",
    "real-expression": "the molecules belong to this cell",
    "mis-assigned": "the outline is another cell type that passed the call (the cell is the neighbour, not the "
                    "called type)",
    "clean": "a reference cell with nothing foreign in it",
    "unclear": "cannot tell from the viewer",
}
FALLBACK_COLOR = "#BBBBBB"   # cosmetic: an ROI whose class has no colour
ORDERS = ("abut", "given")


# ---------------------------------------------------------------- columns and colours

def sheet_columns(sheet_cols):
    """The verification sheet's columns: SHEET_HEAD + the metric columns + SHEET_TAIL. sheet_cols: a list of
    metric column names ([] for none). None is refused (exit 4): which metrics the reviewer sees is a choice."""
    if sheet_cols is None:
        raise UserFixableError("give the verification sheet's metric columns with --sheet-cols a,b,c (the cell "
                               "properties the reviewer should see next to each ROI; '' for none)")
    if isinstance(sheet_cols, str) or not all(isinstance(c, str) and c for c in sheet_cols):
        raise UserFixableError(f"sheet metric columns: a list of column names, got {sheet_cols!r}")
    clash = sorted(set(sheet_cols) & set(SHEET_HEAD + SHEET_TAIL))
    if clash or len(set(sheet_cols)) != len(sheet_cols):
        raise UserFixableError(f"sheet metric columns {sheet_cols!r}: repeated, or a structural column {clash}")
    return SHEET_HEAD + list(sheet_cols) + SHEET_TAIL


def parse_sheet_cols(text):
    """'a,b,c' -> ['a', 'b', 'c']; '' -> []; None -> None (not given)."""
    if text is None:
        return None
    return [c.strip() for c in str(text).split(",") if c.strip()]


_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")


def parse_colors(text):
    """'OCB=#3399FF,SCL=#FF9900' -> {class prefix: colour}."""
    out = {}
    for item in [t.strip() for t in str(text or "").split(",") if t.strip()]:
        key, sep, val = item.partition("=")
        if not sep or not key.strip() or not _HEX.match(val.strip()):
            raise UserFixableError(f"--colors items are PREFIX=#RRGGBB, got {item!r}")
        out[key.strip()] = val.strip()
    return out


def class_of(title):
    """The class key of a title: the part before the first '_' of its last '/'-component (a group prefix is
    ignored)."""
    return str(title).rsplit("/", 1)[-1].split("_")[0]


# ---------------------------------------------------------------- cells

def _open(path, mode="rt"):
    path = str(path)
    return gzip.open(path, mode) if path.endswith(".gz") else open(path, mode, newline="")


def _ring_area(ring):
    x = [p[0] for p in ring]
    y = [p[1] for p in ring]
    n = len(ring)
    return 0.5 * abs(sum(x[i] * y[(i + 1) % n] - x[(i + 1) % n] * y[i] for i in range(n)))


def exterior_rings(geometry):
    """Exterior rings of a Polygon / MultiPolygon GeoJSON geometry."""
    t = geometry.get("type")
    if t == "MultiPolygon":
        return [poly[0] for poly in geometry["coordinates"] if poly]
    if t == "Polygon":
        return [geometry["coordinates"][0]]
    raise UserFixableError(f"cell geometry must be Polygon or MultiPolygon, not {t}")


def largest_ring(geometry):
    """The largest exterior ring of a (Multi)Polygon geometry, closed (first vertex repeated)."""
    ring = [list(p[:2]) for p in max(exterior_rings(geometry), key=_ring_area)]
    return ring if ring[0] == ring[-1] else ring + [ring[0]]


def cells_from_geojson(path, id_prop=None):
    """{cell id (str): {"geometry": dict, "props": dict}} from a FeatureCollection with one feature per cell.
    The id is properties[id_prop], else properties.cell, else properties.cell_id."""
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"cell GeoJSON not found: {path}")
    try:
        with _open(path) as fh:
            doc = json.load(fh)
    except (json.JSONDecodeError, OSError, EOFError) as e:
        raise UserFixableError(f"{path}: not a readable GeoJSON ({e})") from e
    feats = doc.get("features") if isinstance(doc, dict) else None
    if not feats:
        raise UserFixableError(f"{path}: expected a FeatureCollection with one feature per cell")
    keys = [id_prop] if id_prop else ["cell", "cell_id"]
    cells = {}
    for i, f in enumerate(feats):
        props = dict(f.get("properties") or {})
        key = next((k for k in keys if k in props and props[k] not in (None, "")), None)
        if key is None:
            raise UserFixableError(f"{path}: feature {i} has no cell id property ({' or '.join(keys)})")
        cid = str(props[key]).strip()   # a numeric id in the GeoJSON matches the selection's text id
        if cid in cells:
            raise UserFixableError(f"{path}: cell {cid} appears in two features (one feature per cell, its "
                                   "fragments as a MultiPolygon)")
        if not f.get("geometry"):
            raise UserFixableError(f"{path}: cell {cid} has no geometry")
        cells[cid] = {"geometry": f["geometry"], "props": props}
    return cells


def cells_from_boundaries(table, id_col="cell_id"):
    """{cell id (str): {"geometry", "props"}} from a boundaries table (a DataFrame or the TSV path of
    `cartoagent extract --cells`: roi cell_id K name x y area vertices, vertices a JSON exterior ring). A cell
    listed under several ROIs is kept once; its rows' rings become the fragments of one MultiPolygon only when
    they differ. Every column except `vertices` is a property the sheet can show."""
    import pandas as pd
    if not isinstance(table, pd.DataFrame):
        path = Path(table)
        if not path.exists():
            raise UserFixableError(f"boundaries table not found: {path}")
        from cartoagent.tsv import read_tsv
        table = read_tsv(path, dtype={id_col: str}, keep_default_na=False, na_values=[])
    missing = [c for c in (id_col, "vertices") if c not in table.columns]
    if missing:
        raise UserFixableError(f"boundaries table has no {', '.join(missing)} column (expected the "
                               f"`extract --cells` layout: roi cell_id K name x y area vertices)")
    cells = {}
    for rec in table.to_dict("records"):
        cid = str(rec[id_col]).strip()
        try:
            ring = json.loads(rec["vertices"]) if isinstance(rec["vertices"], str) else rec["vertices"]
        except json.JSONDecodeError as e:
            raise UserFixableError(f"boundaries table: cell {cid} vertices are not JSON ({e})") from e
        ring = [list(map(float, p[:2])) for p in ring]
        if len(ring) < 3:
            log.warning("cell %s: fewer than 3 vertices, skipped", cid)
            continue
        props = {k: (v.item() if hasattr(v, "item") else v) for k, v in rec.items() if k != "vertices"}
        if cid in cells:
            frags = cells[cid]["geometry"]["coordinates"]
            if [ring] not in frags:
                frags.append([ring])
            continue
        cells[cid] = {"geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}, "props": props}
    if not cells:
        raise UserFixableError("boundaries table: no cell polygons")
    return cells


def read_selection(path):
    """selection.tsv rows (cell, title, reason [, color]) as dicts with the cell id as str. `cell_id` is accepted
    for `cell`."""
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"selection table not found: {path}")
    with _open(path) as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        cols = rd.fieldnames or []
        rows = list(rd)
    idc = "cell" if "cell" in cols else ("cell_id" if "cell_id" in cols else None)
    if idc is None or "title" not in cols:
        raise UserFixableError(f"{path}: needs the columns cell, title, reason [, color]; has {cols}")
    if not rows:
        raise UserFixableError(f"{path}: no cells selected")
    sel = []
    for r in rows:
        s = {"cell": str(r.get(idc) or "").strip(), "title": str(r.get("title") or "").strip(),
             "reason": str(r.get("reason") or "").strip(), "color": str(r.get("color") or "").strip()}
        if not s["cell"] or not s["title"]:
            raise UserFixableError(f"{path}: every row needs a cell and a title ({r})")
        sel.append(s)
    return sel


# ---------------------------------------------------------------- order

def _centroid(geometry):
    ring = largest_ring(geometry)
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def chain_by_neighbour(sel, cells):
    """Within each class group (the title's prefix, as the colour key), order the selection by greedy
    nearest-neighbour chaining on the outline centroids, from the group's first cell; groups keep their
    first-appearance order; ties keep the selection order. CartoScope's ROI list has no on-map identity, so
    abutting cells should sit next to each other in it. Returns a new list."""
    groups = {}
    for i, s in enumerate(sel):
        groups.setdefault(class_of(s["title"]), []).append(i)
    out = []
    for members in groups.values():
        cen = {i: _centroid(cells[sel[i]["cell"]]["geometry"]) for i in members}
        left = list(members)
        cur = left.pop(0)
        out.append(cur)
        while left:
            cx, cy = cen[cur]
            cur = min(left, key=lambda j: ((cen[j][0] - cx) ** 2 + (cen[j][1] - cy) ** 2, j))
            left.remove(cur)
            out.append(cur)
    return [sel[i] for i in out]


# ---------------------------------------------------------------- build

def _safe(title):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(title).replace("/", "_"))


def _sheet_value(v):
    if v is None:
        return ""
    if isinstance(v, float) and v != v:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return v


def build(cells, selection, outdir, catalog_id="", zoom=18, colors=None, group=None, order="abut",
          sheet_cols=None, stage_js=False):
    """Write the review set for `selection` (read_selection rows) of `cells` (cells_from_geojson /
    cells_from_boundaries) into outdir: per_roi/NN_<title>.geojson, rois_native.json, verification_sheet.tsv
    and, with stage_js, stage_rois.js. Returns (rois, sheet rows, output paths).

    group: a short token; every title becomes '<group>/<title>' (CartoScope's layer search box filters on it).
    order: 'abut' (chain_by_neighbour) or 'given' (the selection order); the upload order is the per_roi/ file
    order and the sheet's list_order. colors: {class prefix: colour}; a selection `color` wins; else
    FALLBACK_COLOR. Stale per_roi/*.geojson files of an earlier build are removed."""
    from shapely.geometry import Polygon

    from cartoagent import roi as roimod
    cols = sheet_columns(sheet_cols)            # refuses before anything is read or written
    if order not in ORDERS:
        raise UserFixableError(f"order must be one of {ORDERS}, not {order!r}")
    colors = dict(colors or {})
    sel = [dict(s, cell=str(s["cell"]).strip()) for s in selection]
    missing = [s["cell"] for s in sel if s["cell"] not in cells]
    if missing:
        raise UserFixableError(f"selection cells not in the cell polygons: {missing}")
    ids = [s["cell"] for s in sel]
    dup = sorted({c for c in ids if ids.count(c) > 1})
    if dup:   # merge keys verdicts by cell: a cell under two titles would have no single verdict
        raise UserFixableError(f"selection cells must be unique (a cell reviewed under two titles has no single "
                               f"verdict): {dup}")
    if group:
        group = str(group).strip().strip("/")
        for s in sel:
            s["title"] = f"{group}/{s['title']}"
    titles = [s["title"] for s in sel]
    dupt = sorted({t for t in titles if titles.count(t) > 1})
    if dupt:   # CartoScope bookmarks key ROIs by title: duplicates multiply rows in the layer list
        raise UserFixableError(f"ROI titles must be unique: {dupt}")
    if order == "abut":
        sel = chain_by_neighbour(sel, cells)
    unseen = sorted({c for c in cols[len(SHEET_HEAD):-len(SHEET_TAIL)]}
                    - {k for s in sel for k in cells[s["cell"]]["props"]})
    if unseen:
        log.warning("sheet columns not in any selected cell's properties (left empty): %s", ", ".join(unseen))

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    rois, sheet = [], []
    for s in sel:
        c = cells[s["cell"]]
        p = c["props"]
        color = s.get("color") or colors.get(class_of(s["title"]), FALLBACK_COLOR)
        ring = largest_ring(c["geometry"])
        doc = roimod.roi_doc(Polygon(ring), s["title"], color, catalog_id, zoom, cell=s["cell"],
                             reason=s.get("reason", ""))
        rois.append(doc)
        row = {k: "" for k in cols}
        row.update({k: _sheet_value(p.get(k)) for k in cols if k in p})
        row.update(title=s["title"], cell=s["cell"], reason=s.get("reason", ""), list_order=len(sheet),
                   n_fragments=len(exterior_rings(c["geometry"])), verdict="", note="")
        sheet.append(row)

    outputs = []
    native = outdir / "rois_native.json"
    native.write_text(json.dumps(rois) + "\n")
    outputs.append(native)
    per = outdir / "per_roi"
    per.mkdir(exist_ok=True)
    for stale in per.glob("*.geojson"):   # a rebuild must not leave last time's cells for the upload
        stale.unlink()
    width = max(2, len(str(len(rois) - 1)))
    for i, r in enumerate(rois):
        f = per / f"{i:0{width}d}_{_safe(r['title'])}.geojson"
        f.write_text(json.dumps(r) + "\n")
        outputs.append(f)
    stage = outdir / "stage_rois.js"
    if stage_js:
        stage.write_text("window._roiUploadData = " + json.dumps(rois) + ";\n")
        outputs.append(stage)
    elif stage.exists():
        stage.unlink()                    # stale staging file of an earlier build
    sheet_path = outdir / "verification_sheet.tsv"
    with open(sheet_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(sheet)
    outputs.append(sheet_path)
    return rois, sheet, outputs


# ---------------------------------------------------------------- merge

def read_sheet(path):
    """A filled verification sheet -> {cell: row}. Refuses verdicts outside VERDICTS and a cell listed twice."""
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"verification sheet not found: {path}")
    with _open(path) as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        cols = rd.fieldnames or []
        rows = list(rd)
    need = [c for c in ("title", "cell", "verdict", "note") if c not in cols]
    if need:
        raise UserFixableError(f"{path}: not a verification sheet (missing {', '.join(need)})")
    verdicts, dup = {}, []
    for r in rows:
        cell = str(r.get("cell") or "").strip()
        r["verdict"] = str(r.get("verdict") or "").strip()
        r["note"] = str(r.get("note") or "").strip()
        if cell in verdicts:
            dup.append(cell)
        verdicts[cell] = r
    if dup:
        raise UserFixableError(f"{path}: cells listed twice: {sorted(set(dup))}")
    bad = {c: r["verdict"] for c, r in verdicts.items() if r["verdict"] and r["verdict"] not in VERDICTS}
    if bad:
        raise UserFixableError(f"verdicts outside the vocabulary {', '.join(VERDICTS)}: {bad} (free text goes in "
                               f"`note`)")
    return verdicts


def merge(sheet_path, cells_path, out_path, id_col="cell_id"):
    """Join the sheet's roi_title, verdict and note onto the analysis table `cells_path` (TSV, .gz allowed) by
    its id column; rows not reviewed get empty values. Returns a summary dict (n_rows, n_merged, counts per
    verdict, sheet cells absent from the table)."""
    verdicts = read_sheet(sheet_path)
    cells_path = Path(cells_path)
    if not cells_path.exists():
        raise UserFixableError(f"cell table not found: {cells_path}")
    with _open(cells_path) as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        rows = list(rd)
        cols = list(rd.fieldnames or [])
    if id_col not in cols:
        raise UserFixableError(f"{cells_path}: no id column {id_col!r} (columns: {', '.join(cols)}); pass --id-col")
    for c in ("roi_title", "verdict", "note"):
        if c not in cols:
            cols.append(c)
    n, counts, seen = 0, {}, set()
    for r in rows:
        cid = str(r.get(id_col) or "").strip()
        v = verdicts.get(cid)
        r.setdefault("roi_title", "")
        r.setdefault("verdict", "")
        r.setdefault("note", "")
        if v:
            r["roi_title"], r["verdict"], r["note"] = v["title"], v["verdict"], v["note"]
            n += 1
            seen.add(cid)
            key = v["verdict"] or "(empty)"
            counts[key] = counts.get(key, 0) + 1
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    absent = sorted(set(verdicts) - seen)
    if absent:
        log.warning("sheet cells not in %s (no row to merge onto): %s", cells_path, ", ".join(absent))
    return {"n_rows": len(rows), "n_merged": n, "verdicts": counts, "absent_from_table": absent,
            "n_unfilled": sum(1 for v in verdicts.values() if not v["verdict"])}
