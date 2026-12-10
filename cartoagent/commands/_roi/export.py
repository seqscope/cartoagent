"""`cartoagent roi export`: package ROI files for a collaborator, locally (skills/define-regions/reference/
cartoagent/collaborator-export.md).

Writes into DIR: rois/<file> (copies of the ROI files), MANIFEST.json (Dataset id, Catalog URL, Sample, Model,
the coordinate frame, per file its features, bbox, area and how it was derived, known limitations, ranked asks)
and README.md (a status checklist and a message draft marked UNSENT). Bboxes and areas are computed with shapely
from the files being shipped. Provenance: DIR/export.provenance.json. Nothing is sent or uploaded: sending is the
user's act.
"""

import datetime as _dt
import json
import re
import shutil
from pathlib import Path

from cartoagent import __version__, roi as roimod, tools
from cartoagent.cli import add_dataset_args, echo
from cartoagent.errors import UserFixableError

COORDINATE_FRAME = "Catalog µm; CartoScope shows these as EPSG:3857 metres"
UNSENT = "UNSENT DRAFT"
STATUS = ("exported", "verified", "reviewed", "sent")
_GROUPS = {"roi", "plot", "de", "draw", "annotate", "raster", "runbook", "names", "report", "groups", "colors",
           "params", "sc", "labels"}
_KIND_NOTE = {
    "roi detect": "data-driven: auto-detected where target factors or marker genes dominate",
    "roi make": "from coordinates (or a renamed / buffered copy of another ROI)",
    "roi review": "one segmented cell (its largest fragment) picked for per-cell review",
}


def register(sub):
    p = sub.add_parser(
        "export", help="package ROI files for a collaborator: copies, MANIFEST.json (frame, bboxes), README "
                       "(status checklist, UNSENT message draft)",
        description="Package ROI files so a collaborator can compute on them without a clarifying round trip: the "
                    "files, a MANIFEST.json that states the coordinate frame (" + COORDINATE_FRAME + ") with "
                    "per-file bboxes and areas computed from the geometry, how each file was derived, the known "
                    "limitations and the ranked asks, and a README.md with a status checklist (exported, verified, "
                    "reviewed, sent) and a message draft marked UNSENT. Refuses empty files and duplicate ROI "
                    "titles. Nothing is sent: the user reviews the package and sends it under their own name.")
    add_dataset_args(p, roi=False, positional=True)
    p.add_argument("--roi", "-r", action="append", default=[], required=True, metavar="FILE",
                   help="ROI file to ship (any GeoJSON form cartoagent reads). Repeatable")
    p.add_argument("--limitations", metavar="FILE.md",
                   help="known limitations, one '- ' bullet each (what could mislead the recipient: merged "
                        "classes, lower bounds, what the section lacks, resolution floors); they go first in the "
                        "README and the message")
    p.add_argument("--asks", metavar="FILE.md",
                   help="what you want back, in priority order, one '1.' or '- ' item each; numbered as given")
    p.add_argument("--force", action="store_true", help="overwrite a package already in DIR (its README checklist "
                                                       "ticks are lost)")
    p.add_argument("--out", "-o", required=True, metavar="DIR", help="package folder (created)")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- helpers

def _items(path, what):
    """Markdown list items of a file ('- x', '* x', '1. x', '1) x'), continuation lines joined. A file without
    list items is one item."""
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"--{what} file not found: {p}")
    text = p.read_text().strip()
    if not text:
        raise UserFixableError(f"--{what} file {p} is empty")
    items, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if m:
            cur = m.group(1).strip()
            items.append(cur)
        elif line.strip() and items and not line.lstrip().startswith("#"):
            items[-1] = f"{items[-1]} {line.strip()}"
    return items or [" ".join(text.split())]


def _raw_titles(path):
    """Feature titles of a ROI file as written (load_rois unions features sharing a name; duplicates must be seen
    here)."""
    return [name for name, _g, _p in roimod.iter_features(path)]


def _command(argv):
    toks = [t for t in (argv or [])[1:] if not str(t).startswith("-")]
    if not toks:
        return None
    return " ".join(toks[:2]) if toks[0] in _GROUPS and len(toks) > 1 else toks[0]


def _lists_output(prov, path):
    """True when the provenance JSON `prov` names `path` among its outputs (same resolved path, or the same
    folder and file name: outputs may be recorded relative to a Runbook)."""
    try:
        outs = json.loads(prov.read_text()).get("outputs") or []
    except (json.JSONDecodeError, OSError, AttributeError):
        return False
    target, tail = path.resolve(), path.parts[-2:]
    for o in outs:
        op = Path(str(o))
        if (op.is_absolute() and op.resolve() == target) or (len(op.parts) >= 2 and op.parts[-2:] == tail):
            return True
    return False


def provenance_for(path):
    """The provenance JSON a cartoagent command wrote for a ROI file: next to it (<prefix>.rois.provenance.json
    or <prefix>.provenance.json for a file <prefix>[.<name>].geojson), else any *.provenance.json in its folder
    or the folder above whose outputs list the file (e.g. DIR/review.provenance.json for the
    DIR/per_roi/NN_<title>.geojson files of `roi review build`); None without one."""
    path = Path(path)
    parts = path.name.split(".")
    if len(parts) > 1:
        parts = parts[:-1]
    for i in range(len(parts), 0, -1):
        prefix = ".".join(parts[:i])
        if prefix.endswith(".rois"):
            prefix = prefix[:-5]
        for cand in (f"{prefix}.rois.provenance.json", f"{prefix}.provenance.json"):
            c = path.with_name(cand)
            if c.exists():
                return c
    for folder in (path.parent, path.parent.parent):
        if not folder.is_dir():
            continue
        for c in sorted(folder.glob("*.provenance.json")):
            if _lists_output(c, path):
                return c
    return None


def derived_from(path):
    """{kind, note, params} from the provenance JSON next to the file; kind 'unknown' without one."""
    prov = provenance_for(path)
    if prov is None:
        return {"kind": "unknown", "note": "no provenance JSON next to the file (drawn in CartoScope, or made "
                                           "outside cartoagent): say how it was made in the README"}
    try:
        rec = json.loads(prov.read_text())
    except (json.JSONDecodeError, OSError) as e:
        return {"kind": "unknown", "note": f"unreadable provenance {prov.name}: {e}"}
    params = rec.get("params") or {}
    kind = _command(rec.get("argv"))
    if kind is None or kind.split()[0] not in _GROUPS:   # argv of another program (an in-process run): infer
        kind = ("roi detect" if "min_frac" in params else
                "roi make" if {"circles", "rects", "polygons", "buffer"} & set(params) else "unknown")
    inputs = rec.get("inputs") or {}
    where = prov.name if prov.parent == Path(path).parent else f"../{prov.name}"
    out = {"kind": kind, "note": _KIND_NOTE.get(kind, ""), "params": params, "provenance": where}
    for k in ("layer", "marker_genes", "bbox"):
        if inputs.get(k) not in (None, "", []):
            out.setdefault("inputs", {})[k] = inputs[k]
    return out


def _r(v, d=roimod.WRITE_DIGITS):
    return round(float(v), d)


def describe_file(path):
    """MANIFEST entry of one ROI file: features (title, bbox, area, color, scalar properties), the file's shapely
    bbox and area (of the union), and its derivation."""
    from shapely.ops import unary_union
    rois = roimod.load_rois(path)
    feats = []
    for r in rois:
        keep = {k: v for k, v in r.props.items()
                if k not in ("title", "name", "color", "catalogId", "expectedLoadingOption", "zoomLevel")
                and isinstance(v, (str, int, float, bool)) and v is not None}
        feats.append({"title": r.name, "bbox": [_r(v) for v in r.geom.bounds], "area_um2": _r(r.geom.area, 2),
                      "color": r.props.get("color"), "properties": keep})
    u = unary_union([r.geom for r in rois])
    cids = sorted({str(r.props.get("catalogId")) for r in rois} - {"None", ""})
    return {"n_features": len(rois), "bbox": [_r(v) for v in u.bounds], "area_um2": _r(u.area, 2),
            "catalog_ids": cids, "features": feats, "derived_from": derived_from(path)}


def _readme(man, limitations, asks, today):
    ds = man["dataset"]
    lines = [f"# ROI package: {ds['id']} / {ds['sample']}", "",
             "Status (tick each box by hand; cartoagent never sends anything):", "",
             f"- [x] exported ({today}, cartoagent roi export)",
             "- [ ] verified (the bboxes below land where expected on the recipient's frame)",
             "- [ ] reviewed (the user has read this package and the message draft)",
             "- [ ] sent (the user sent the message, under their own name)", "",
             "## Coordinate frame", "",
             f"{man['coordinate_frame']}. x and y are micrometres of the Catalog frame, the frame of the factor "
             "model and of punkst/pmpoint outputs. They are NOT EPSG:3857: the viewer only displays them as metres "
             "of that projection.", "",
             f"Dataset `{ds['id']}`, Sample `{ds['sample']}`, Model `{ds['model'] or '(none given)'}`.",
             f"Catalog: {ds['catalog_url']}", "",
             "## Known limitations", ""]
    lines += [f"- {x}" for x in limitations] or ["- (none given: write them before sending; pass --limitations)"]
    lines += ["", "## What we ask for, in priority order", ""]
    lines += [f"{i}. {x}" for i, x in enumerate(asks, 1)] or ["1. (none given: pass --asks)"]
    lines += ["", "## Files", "", "| file | features | bbox (xmin, ymin, xmax, ymax µm) | area µm² | derived from |",
              "|---|---|---|---|---|"]
    for f in man["files"]:
        lines.append(f"| `{f['file']}` | {f['n_features']} | {', '.join(f'{v:g}' for v in f['bbox'])} | "
                     f"{f['area_um2']:,.0f} | {f['derived_from']['kind']} |")
    titles = [t["title"] for f in man["files"] for t in f["features"]]
    lines += ["", f"## Message draft ({UNSENT})", "",
              f"> **{UNSENT}.** The user reviews, edits and sends this under their own name. Move the `sent` box "
              "only when it has gone out.", "",
              "Hi [name],", "",
              f"Attached are {len(titles)} ROI(s) in {len(man['files'])} GeoJSON file(s) for `{ds['id']}` "
              f"(Sample `{ds['sample']}`). Coordinates are micrometres in the Catalog frame (not EPSG:3857; "
              "CartoScope only displays them that way); MANIFEST.json lists each file's bbox so you can check "
              "the frame at a glance.", ""]
    if limitations:
        lines += ["Before you start, what could mislead:", ""] + [f"- {x}" for x in limitations] + [""]
    if asks:
        lines += ["What would help most, in order (item 1 alone already moves us forward):", ""]
        lines += [f"{i}. {x}" for i, x in enumerate(asks, 1)] + [""]
    lines += ["Thanks,", "[your name]", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- run

def run(args):
    from cartoagent.dataset import open_from_args
    files = [Path(f) for f in args.roi]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise UserFixableError(f"ROI file(s) not found: {', '.join(missing)}")
    empty = [str(f) for f in files if f.stat().st_size == 0]
    if empty:
        raise UserFixableError(f"empty ROI file(s): {', '.join(empty)}")
    names = [f.name for f in files]
    clash = sorted({n for n in names if names.count(n) > 1})
    if clash:
        raise UserFixableError(f"two ROI files share a file name (they would overwrite each other): {clash}")
    titles = {}
    for f in files:
        for t in _raw_titles(f):
            titles.setdefault(t, []).append(f.name)
    dup = {t: fs for t, fs in titles.items() if t is not None and len(fs) > 1}
    if dup:
        raise UserFixableError("duplicate ROI titles (a recipient, and CartoScope, key ROIs by title): "
                               + "; ".join(f"{t} in {', '.join(fs)}" for t, fs in sorted(dup.items())))
    limitations = _items(args.limitations, "limitations") if args.limitations else []
    asks = _items(args.asks, "asks") if args.asks else []
    out = Path(args.out)
    if (out / "MANIFEST.json").exists() and not args.force:
        raise UserFixableError(f"{out} already holds a package (MANIFEST.json); pass --force to overwrite it "
                               "(the README checklist ticks are lost) or choose another -o")
    ds = open_from_args(args)
    from cartoagent.commands.roi import catalog_id
    cat_id = catalog_id(ds)
    entries = []
    for f in files:
        e = describe_file(f)          # refuses a file with no features (exit 4)
        entries.append({"file": f"rois/{f.name}", **e})
    today = _dt.date.today().isoformat()
    man = {"dataset": {"id": ds.id, "name": ds.name, "catalog_url": ds.sample_catalog_url(),
                       "dataset_catalog_url": ds.catalog_url, "sample": ds.sample, "model": ds.model,
                       "catalog_id": cat_id},
           "coordinate_frame": COORDINATE_FRAME, "units": "µm",
           "files": entries, "known_limitations": limitations, "asks": asks,
           "created": today, "cartoagent_version": __version__,
           "status": {s: s == "exported" for s in STATUS}}
    mism = [e["file"] for e in entries if cat_id and e["catalog_ids"] and cat_id not in e["catalog_ids"]]
    if mism:
        man["warnings"] = [f"catalogId differs from the Sample's ({cat_id}): {', '.join(mism)}"]
    if tools.is_dry_run():
        echo(f"dry-run: would write a package of {len(files)} file(s) into {out}")
        return {"dry_run": True, "manifest": man}
    rois_dir = out / "rois"
    if args.force and rois_dir.exists():
        shutil.rmtree(rois_dir)
    rois_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for f in files:
        outputs.append(Path(shutil.copy2(f, rois_dir / f.name)))
    mpath = out / "MANIFEST.json"
    mpath.write_text(json.dumps(tools.json_safe(man), indent=2, ensure_ascii=False) + "\n")
    rpath = out / "README.md"
    rpath.write_text(_readme(man, limitations, asks, today))
    outputs += [mpath, rpath]
    prov = tools.write_provenance(out / "export", inputs={"dataset": ds.name, "dataset_id": ds.id,
                                                          "sample": ds.sample, "rois": [str(f) for f in files],
                                                          "limitations": args.limitations, "asks": args.asks},
                                  outputs=outputs, params={"model": ds.model, "catalog_id": cat_id})
    echo(f"{ds.id} / {ds.sample}: {len(files)} file(s), {sum(e['n_features'] for e in entries)} ROI(s); "
         f"frame: {COORDINATE_FRAME}")
    for e in entries:
        echo(f"  {e['file']:<40} {e['n_features']:>3} feature(s)  bbox {e['bbox']}  area {e['area_um2']:,.0f} µm²  "
             f"[{e['derived_from']['kind']}]")
    for w in man.get("warnings", []):
        echo(f"warning: {w}")
    if not limitations:
        echo("warning: no --limitations: state what could mislead the recipient before sending")
    echo(f"-> {mpath}\n-> {rpath} (message draft is {UNSENT}; the user sends it)")
    return {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "model": ds.model, "out": str(out),
            "manifest": str(mpath), "readme": str(rpath), "n_files": len(files),
            "n_rois": sum(e["n_features"] for e in entries), "files": entries, "warnings": man.get("warnings", []),
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None, "sent": False}
