"""`cartoagent bookmark write|check|read|script`: CartoScope Bookmark files, with no browser and no account.

    cartoagent bookmark write SETTINGS [-o OUT.json] [-d DATASET] [--names LAYER:TSV] [--colors LAYER:TSV]
    cartoagent bookmark check BOOKMARK.json [--settings SETTINGS | -d DATASET [--rois FILE ...]] [--report PREFIX]
    cartoagent bookmark read BOOKMARK.json -o PREFIX
    cartoagent bookmark script upload BOOKMARK.json [--name NAME]
    cartoagent bookmark script download --title T [--save-as NAME.json] [--name NAME]

The code is cartoagent-lite's (`cartoagent.bookmark_file`, ADR 0022 step 7); this command adds what cartoagent has
and lite does not: the Dataset may be an Alias of the Runbook or a CartoStore id (it is opened here and lite gets
the s3:// address of its catalog.yaml), factor names come from the Runbook's Names table (approved rows; draft rows
only with --draft-names) or --names, and each writing subcommand writes a Record:

    write   <OUT without .bookmark.json>.bookmark.provenance.json
    check   <PREFIX>.check.tsv and <PREFIX>.check.provenance.json, only with --report
    read    <PREFIX>.read.provenance.json beside lite's outputs
    script  no Record (a helper script under .playwright-mcp/, as `cartoscope script` writes)

`check` exits 4 when the Bookmark differs from the analysis (or holds something CartoScope would refuse), with
every row in `result`; notes alone exit 0. A file that could not be read over the network exits 5.

The site is https://test.cartoscope.app for now; --site or $CARTOAGENT_LITE_CARTOSCOPE_SITE changes it. The older
--host of `cartoscope url` and `cartoscope script` is a separate setting and is not changed by this one.
"""

import json
import re
import tempfile
from pathlib import Path

from cartoagent import tools
from cartoagent.cli import add_group, echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError

PLAYWRIGHT_ROOT = ".playwright-mcp"
MULTI_SAMPLE = ("This Catalog holds several Samples; a Bookmark file is written for one Dataset only: give the "
                "address of one Sample's catalog.yaml.")
SITE_HELP = ("CartoScope site the file is meant for (default: $CARTOAGENT_LITE_CARTOSCOPE_SITE, else "
             "https://test.cartoscope.app)")


def _bf():
    """cartoagent.bookmark_file, imported when a subcommand runs (so `--help` works without cartoagent-lite)."""
    from cartoagent import bookmark_file
    return bookmark_file


# ---------------------------------------------------------------- arguments

def _names_args(p):
    p.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name the Dataset and whose Names tables name the factors (default: "
                        "$CARTOAGENT_RUNBOOK, else the Runbook the settings file lies in, else the one the current "
                        "folder lies in)")
    p.add_argument("--names", action="append", default=[], metavar="LAYER:TSV", type=stripped,
                   help="Names table (K name status ...) for a factor layer; it wins over the settings' names: line "
                        "and the Runbook's table. Approved rows apply; draft rows only with --draft-names. "
                        "Repeatable")
    p.add_argument("--draft-names", action="store_true",
                   help="also apply DRAFT rows of the Names tables; the Bookmark then shows draft names")
    p.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV", type=stripped,
                   help="colour table for a factor layer (K [name] hex, e.g. the <layer>.colors.tsv `bookmark read` "
                        "writes, or a cartloader -rgb.tsv); it wins over the settings' colors: line. Repeatable")


def register(subparsers):
    sub = add_group(subparsers, "bookmark",
                    help="CartoScope Bookmark files: write from settings, check, read back, upload/download steps",
                    description="Write a CartoScope Bookmark file from a small settings file (YAML) with no browser, "
                                "check a Bookmark file against the analysis, read a downloaded one back into ROI "
                                "files and settings, and write the Playwright steps that open or download one in "
                                "CartoScope with no account. Bookmark files are meant for the test site for now "
                                "(--site or $CARTOAGENT_LITE_CARTOSCOPE_SITE changes it).")

    w = sub.add_parser(
        "write", help="write a Bookmark file from a settings file (no browser)",
        description="Turn a settings file (title, Dataset, layers, ROI files, view) into a CartoScope Bookmark "
                    "file. The Dataset block and every link are built from the one catalog.yaml of the Dataset. "
                    "Factor names: the settings' names: line, else --names, else the Runbook's Names table "
                    "(approved rows), else the Catalog's. Writes OUT and <OUT without .bookmark.json>"
                    ".bookmark.provenance.json.")
    w.add_argument("settings", metavar="SETTINGS", type=stripped,
                   help="settings file (.yaml, .yml or .json); paths in it are relative to it")
    w.add_argument("--out", "-o", default=None, metavar="OUT.json", type=stripped,
                   help="the Bookmark file to write (default: the settings file's name with .bookmark.json, beside "
                        "it)")
    w.add_argument("--dataset", "-d", type=stripped, default=None,
                   help="the Dataset, instead of the settings' dataset: (an Alias of the Runbook, a CartoStore id, "
                        "or an s3:// / https:// Catalog address)")
    _names_args(w)
    w.add_argument("--site", type=stripped, default=None, metavar="URL", help=SITE_HELP)
    w.set_defaults(func=run_write)

    c = sub.add_parser(
        "check", help="check a Bookmark file against the analysis (exit 4 when it differs)",
        description="Compare a Bookmark file (written here or downloaded from CartoScope) with what the analysis "
                    "gives: the same Dataset; each background, factor and gene layer in the Catalog with its links; "
                    "each ROI equal to an ROI of the ROI files; factor names and colours. Each difference is one "
                    "sentence. Exit 4 when something differs or CartoScope would refuse the file; notes alone "
                    "exit 0. With --report also writes PREFIX.check.tsv and a Record.")
    c.add_argument("bookmark", metavar="BOOKMARK.json", type=stripped, help="the Bookmark file")
    src = c.add_mutually_exclusive_group()
    src.add_argument("--settings", type=stripped, default=None, metavar="SETTINGS",
                     help="the settings file the Bookmark should match (Dataset, layers, ROIs, names, view)")
    src.add_argument("--dataset", "-d", type=stripped, default=None,
                     help="the Dataset, for a Bookmark with no settings file (one saved in CartoScope); the view, "
                          "list of layers, modes and gene colours are then not compared")
    c.add_argument("--rois", nargs="+", default=[], metavar="FILE", type=stripped,
                   help="with --dataset: the ROI files the Bookmark's ROIs should equal (without it ROIs are not "
                        "compared)")
    _names_args(c)
    c.add_argument("--tol-um", dest="tol_um", type=float, default=None, metavar="UM",
                   help="largest difference of an ROI coordinate still counted as equal, in µm (default 0.001)")
    c.add_argument("--report", type=stripped, default=None, metavar="PREFIX",
                   help="also write PREFIX.check.tsv (one row per difference or note) and its Record")
    c.set_defaults(func=run_check)

    r = sub.add_parser(
        "read", help="turn a Bookmark file into ROI files and a settings file (no network)",
        description="Read a Bookmark file (downloaded from CartoScope, or written here) into PREFIX.settings.yaml, "
                    "PREFIX.rois.geojson (micrometres, coordinates as stored), one CartoScope ROI file per ROI "
                    "(PREFIX.roi.<title>.geojson), PREFIX.<layer>.colors.tsv (pass it as --colors LAYER:TSV), "
                    "PREFIX.<layer>.names.tsv when the Bookmark carries given names, PREFIX.extra.json (what "
                    "settings cannot express) and PREFIX.read.txt, plus PREFIX.read.provenance.json.")
    r.add_argument("bookmark", metavar="BOOKMARK.json", type=stripped, help="the Bookmark file")
    r.add_argument("--out", "-o", required=True, type=stripped, metavar="PREFIX",
                   help="output prefix (e.g. <runbook>/common/<NN>-<what>/cache/review/returned); parent folders "
                        "are created")
    r.set_defaults(func=run_read)

    s = add_group(sub, "script", help="Playwright steps that upload or download a Bookmark file (no sign-in)",
                  description="Write the Playwright script that opens a Bookmark file in CartoScope (upload) or "
                              "saves the open session as a Bookmark file (download), with no account, into "
                              ".playwright-mcp/<NAME>/ under the current folder (the Playwright MCP runner reads "
                              "only there). Run it with browser_run_code_unsafe({filename}).")
    su = s.add_parser(
        "upload", help="script that opens a Bookmark file in CartoScope (catalog page > Bookmark > Preview > Open)",
        description="Copy the Bookmark file into .playwright-mcp/<NAME>/ and write the script that opens it from "
                    "the catalog page (Bookmark > Preview > Open bookmark) in a new tab, waits until the Dataset is "
                    "loaded and returns what came up against what the file asks for. Never signs in.")
    su.add_argument("bookmark", metavar="BOOKMARK.json", type=stripped, help="the Bookmark file to open")
    su.add_argument("--name", type=stripped, default="bookmark", metavar="NAME",
                    help="folder under .playwright-mcp/ (default: bookmark)")
    su.add_argument("--site", type=stripped, default=None, metavar="URL", help=SITE_HELP)
    su.set_defaults(func=run_script_upload)
    sd = s.add_parser(
        "download", help="script that saves the open CartoScope session as a Bookmark file (Offline > Download)",
        description="Write the script that clicks 'Save and share current work', types the title (and "
                    "description), and downloads the Offline Bookmark file to --save-as. Never clicks Create and "
                    "never saves an online Bookmark. Run `cartoagent bookmark check` on the file afterwards.")
    sd.add_argument("--title", required=True, type=stripped, help="the Bookmark's title")
    sd.add_argument("--description", type=stripped, default=None, help="the Bookmark's description (default: the title; CartoScope downloads nothing without one)")
    sd.add_argument("--save-as", dest="save_as", type=stripped, default=None, metavar="NAME.json",
                    help="file name of the download inside .playwright-mcp/<NAME>/ (default: the title made "
                         "file-safe, with .bookmark.json)")
    sd.add_argument("--name", type=stripped, default="bookmark", metavar="NAME",
                    help="folder under .playwright-mcp/ (default: bookmark)")
    sd.set_defaults(func=run_script_download)


# ---------------------------------------------------------------- shared steps

def _file(path, what):
    p = Path(path).expanduser()
    if not p.is_file():
        raise _bf().BookmarkError(f"{what} {path} was not found.")
    return p


def _read_settings(path):
    """The settings file as written (a dict). Read and checked by lite, so a settings problem is reported here with
    lite's sentence, before the Dataset is opened."""
    return _bf().load_settings(str(path))["_raw"]


def _factor_layers(raw):
    """[(layer id as written, layer map)] of the settings' factor layers."""
    out = []
    for lay in raw.get("layers") or []:
        if isinstance(lay, dict) and str(lay.get("kind", "")).strip().lower() == "factor" and lay.get("id") is not None:
            out.append((str(lay["id"]), lay))
    return out


def _open(spec, runbook, names, draft_names, near):
    """(Dataset, s3:// address of its catalog.yaml) for an Alias, CartoStore id or address; `near` (the settings or
    output file) finds the Runbook when --runbook is not given."""
    from cartoagent import dataset as D
    try:
        ds = D.open_dataset(spec, runbook=runbook, out=str(near) if near else None, names=names,
                            draft_names=draft_names)
    except AmbiguousError as e:
        if getattr(e, "needs_sample", False):
            raise _bf().BookmarkError(MULTI_SAMPLE) from None
        raise
    url = ds.sample_catalog_url()
    if not D.is_remote(url):
        raise _bf().BookmarkError(f"A Bookmark file needs a Dataset that CartoScope can open from CartoStore; "
                                  f"{spec} is a local folder.")
    address = D.to_s3(url)
    return ds, address


def _given_names(ds, raw, overrides):
    """({layer: {K: name}} to pass to lite, {layer: where the names came from}). Only names from --names or the
    Runbook's Names table are passed; names from the Catalog are left to lite (it reads the Catalog's table, as
    CartoScope does). A layer whose settings name a table keeps it, unless --names names the layer."""
    from cartoagent import dataset as D, names as nmod
    ov = nmod.parse_overrides(overrides)
    given, sources = {}, {}
    entries = ds._entries()
    for lid, lay in _factor_layers(raw):
        mid = D.canonical_model_id(lid)
        if mid not in entries:
            continue                       # lite refuses it with the list of layers the Catalog has
        line = lay.get("names")
        if line and mid not in ov:
            sources[lid] = {"from": "settings", "file": str(line)}
            continue
        keep = ("override",) if line else ("override", "runbook")
        if mid not in ov and (line or nmod.runbook_table(ds, mid) is None):
            sources[lid] = {"from": "catalog"}    # nothing of cartoagent's to give: no read of the alias tables
            continue
        rows = {str(k): name for k, (name, src, _) in ds.name_sources(mid).items() if src in keep}
        if rows:
            given[lid] = rows
            table = ov.get(mid) if mid in ov else nmod.runbook_table(ds, mid)
            sources[lid] = {"from": "--names" if mid in ov else "runbook", "file": str(table), "count": len(rows)}
        else:
            sources[lid] = {"from": "catalog"}
    return given, sources


def _given_colors(items):
    """({layer: {K: '#RRGGBB'}}, {layer: [table, ...]}) of --colors LAYER:TSV items (later rows win per K)."""
    from cartoagent import colors as colmod
    out, files = {}, {}
    for it in items or []:
        layer, sep, path = str(it).partition(":")
        if not sep or not layer.strip() or not path.strip():
            raise _bf().BookmarkError(f"--colors expects LAYER:TSV (e.g. t12-f48:returned.t12-f48.colors.tsv), "
                                      f"got '{it}'.")
        layer, path = layer.strip(), path.strip()
        df = colmod.read_layer_colors(path, layer)
        out.setdefault(layer, {}).update({str(int(k)): str(h).upper() for k, h in zip(df["K"], df["hex"])})
        files.setdefault(layer, []).append(path)
    return out, files


def _settings_files(raw, settings_path):
    """The ROI files and names / colours tables a settings file names, as {"rois": [path], "tables": [...]}
    (paths resolved against the settings file's folder; patterns expanded in name order)."""
    base = Path(settings_path).resolve().parent
    rois = []
    for item in raw.get("rois") or []:
        f = item if isinstance(item, str) else (item or {}).get("file") if isinstance(item, dict) else None
        if not f:
            continue
        p = Path(str(f)).expanduser()
        p = p if p.is_absolute() else base / p
        if any(ch in str(f) for ch in "*?["):
            rois.extend(sorted(str(x) for x in p.parent.glob(p.name)))
        else:
            rois.append(str(p))
    tables = []
    for lid, lay in _factor_layers(raw):
        for what in ("names", "colors"):
            if lay.get(what):
                p = Path(str(lay[what])).expanduser()
                tables.append({"layer": lid, "what": what, "file": str(p if p.is_absolute() else base / p)})
    return {"rois": list(dict.fromkeys(rois)), "tables": tables}


def _made_with(path):
    """The `made_with` block of a written Bookmark file, else {}."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("made_with") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def _prefix(out):
    s = str(out)
    for end in (".bookmark.json", ".json"):
        if s.lower().endswith(end):
            return s[:-len(end)]
    return s


def _area(a):
    if a is None:
        return "?"
    a = float(a)
    return f"{a / 1e6:,.3f} mm²" if a >= 1e6 else f"{a:,.0f} µm²"


def _echo_written(res):
    for lay in res.get("layers") or []:
        mode = f" ({lay.get('mode')})" if lay.get("mode") else ""
        echo(f"layer {lay.get('kind')} {lay.get('id')}{mode}: {lay.get('title') or ''}".rstrip(": "))
    for r in res.get("rois") or []:
        echo(f"ROI {r.get('title')!r} {r.get('color')}  parts {r.get('parts')}  {_area(r.get('area_um2'))}")
    v = res.get("view") or {}
    if v:
        echo(f"view: centre {v.get('x_um')}, {v.get('y_um')} µm, zoom {v.get('zoom')}")
    for n in res.get("notes") or []:
        echo(f"note: {n}")


# ---------------------------------------------------------------- write

def run_write(args):
    bf = _bf()
    sp = _file(args.settings, "Settings file")
    raw = _read_settings(sp)
    spec = args.dataset or raw.get("dataset")
    if not spec:
        raise bf.BookmarkError("The settings file needs a dataset.")
    out = args.out or str(bf.default_out(sp))
    ds, address = _open(str(spec), args.runbook, args.names, args.draft_names, out if args.out else sp)
    names, name_src = _given_names(ds, raw, args.names)
    colors, color_files = _given_colors(args.colors)
    site = bf.site(args.site)
    kw = dict(dataset=address, fetcher=bf.fetcher(), names=names or None, colors=colors or None, site=site)
    if tools.is_dry_run():
        with tempfile.TemporaryDirectory() as td:
            res = bf.write(str(sp), out=str(Path(td) / Path(out).name), **kw)
        _echo_written(res)
        echo(f"dry-run: would write {out} ({res.get('bytes')} bytes) and its Record")
        return dict(res, out=out, dry_run=True, outputs=[])
    tools.ensure_parent(out)
    res = bf.write(str(sp), out=out, **kw)
    files = _settings_files(raw, sp)
    mw = _made_with(out)
    inputs = {"settings": {"file": str(sp)},
              "roi_files": [{"file": f} for f in files["rois"]],
              "tables": files["tables"],
              "dataset": str(spec), "catalog_address": address,
              "catalog": {"url": (mw.get("catalog") or {}).get("url"), "sha256": (mw.get("catalog") or {}).get("sha256")},
              "site": site,
              "names": name_src,
              "colors": {lid: [{"file": f} for f in fs] for lid, fs in color_files.items()}}
    params = {"draft_names": bool(args.draft_names), "writer": mw.get("writer"), "tool": mw.get("tool")}
    notes = {"notes": res.get("notes") or [], "sha256": res.get("sha256"), "bytes": res.get("bytes")}
    prov = tools.write_provenance(_prefix(out), kind="bookmark", inputs=inputs, outputs=[out], params=params,
                                  notes=notes)
    _echo_written(res)
    echo(f"wrote {out} ({res.get('bytes')} bytes, sha256 {res.get('sha256')})")
    if prov:
        echo(str(prov))
    return dict(res, out=out, outputs=[out], provenance=str(prov) if prov else None)


# ---------------------------------------------------------------- check

def _closing(res):
    n = sum(1 for r in res.get("rows") or [] if r.get("severity") in ("differs", "refused"))
    if not n:
        return "The Bookmark matches the analysis."
    return f"The Bookmark differs from the analysis in {n} place{'s' if n != 1 else ''}."


def run_check(args):
    bf = _bf()
    bp = _file(args.bookmark, "Bookmark file")
    if args.rois and not args.dataset:
        raise bf.BookmarkError("--rois goes with --dataset; with --settings the ROI files come from the settings.")
    if not args.settings and not args.dataset:
        raise bf.BookmarkError("Give the settings file the Bookmark should match (--settings), or the Dataset "
                               "(--dataset) for a Bookmark saved in CartoScope.")
    colors, color_files = _given_colors(args.colors)
    kw = dict(fetcher=bf.fetcher(), colors=colors or None)
    if args.tol_um is not None:
        kw["tol_um"] = args.tol_um
    inputs = {"bookmark": {"file": str(bp)}}
    if args.settings:
        sp = _file(args.settings, "Settings file")
        raw = _read_settings(sp)
        spec = raw.get("dataset")
        if not spec:
            raise bf.BookmarkError("The settings file needs a dataset.")
        ds, address = _open(str(spec), args.runbook, args.names, args.draft_names, sp)
        names, name_src = _given_names(ds, raw, args.names)
        kw.update(settings_path=str(sp), dataset=address)
        files = _settings_files(raw, sp)
        inputs.update(settings={"file": str(sp)}, dataset=str(spec), catalog_address=address,
                      roi_files=[{"file": f} for f in files["rois"]], tables=files["tables"])
    else:
        ds, address = _open(args.dataset, args.runbook, args.names, args.draft_names, args.report)
        names, name_src = {}, {}
        if args.names:
            from cartoagent import names as nmod
            for mid, table in nmod.parse_overrides(args.names).items():
                rows = {str(k): n for k, (n, src, _) in ds.name_sources(mid).items() if src == "override"}
                if rows:
                    names[mid] = rows
                    name_src[mid] = {"from": "--names", "file": str(table), "count": len(rows)}
        kw.update(dataset=address, rois=[str(_file(f, "ROI file")) for f in args.rois])
        inputs.update(dataset=args.dataset, catalog_address=address, roi_files=[{"file": f} for f in args.rois])
    kw["names"] = names or None
    report = None
    if args.report and not tools.is_dry_run():
        report = args.report
        tools.ensure_parent(report)
        kw["report"] = report
    res = bf.check(str(bp), **kw)
    rows = res.get("rows") or []
    for r in rows:
        echo(f"{r.get('severity')}: {r.get('sentence')}")
    for s in res.get("skipped") or []:
        echo(f"skipped: {s}")
    closing = _closing(res)
    echo(closing)
    outputs = [res["report"]] if res.get("report") else []
    result = dict(res, closing=closing, outputs=outputs)
    if report:
        inputs.update(names=name_src, colors={lid: [{"file": f} for f in fs] for lid, fs in color_files.items()})
        notes = {"ok": res.get("ok"), "differs": res.get("differs"), "notes": res.get("notes"),
                 "rows": len(rows), "skipped": res.get("skipped") or []}
        prov = tools.write_provenance(report, kind="check", inputs=inputs, outputs=outputs,
                                      params={"tol_um": args.tol_um, "draft_names": bool(args.draft_names)},
                                      notes=notes)
        if prov:
            echo(str(prov))
            result["provenance"] = str(prov)
    if res.get("ok"):
        return result
    bad = [r.get("sentence") for r in rows if r.get("severity") in ("differs", "refused")]
    err = UserFixableError(" ".join([closing] + [s for s in bad[:3] if s]))
    err.result = result
    raise err


# ---------------------------------------------------------------- read

def run_read(args):
    bf = _bf()
    bp = _file(args.bookmark, "Bookmark file")
    if tools.is_dry_run():
        with tempfile.TemporaryDirectory() as td:
            res = bf.read(str(bp), str(Path(td) / Path(args.out).name))
        echo(f"dry-run: would write {len(res.get('outputs') or [])} file(s) at {args.out}.* and its Record")
        return dict(res, dry_run=True, outputs=[])
    out = tools.ensure_parent(args.out)
    res = bf.read(str(bp), str(out))
    outputs = [str(o) for o in res.get("outputs") or []]
    sm = res.get("summary") or {}
    echo(f"Bookmark {sm.get('title') or '(untitled)'}; Dataset {sm.get('dataset') or '?'}")
    for key in ("layers", "rois"):
        val = sm.get(key)
        if isinstance(val, list):
            echo(f"{key}: " + ", ".join(str(v.get("title") or v.get("id") if isinstance(v, dict) else v) for v in val))
    for o in outputs:
        echo(o)
    for n in res.get("notes") or []:
        echo(f"note: {n}")
    for layer, path in (res.get("colors") or {}).items():
        echo(f"use: --colors {layer}:{path}")
    try:
        import hashlib
        sha = hashlib.sha256(bp.read_bytes()).hexdigest()
    except OSError:
        sha = None
    prov = tools.write_provenance(str(out), kind="read", inputs={"bookmark": {"file": str(bp), "sha256": sha}},
                                  outputs=outputs, notes={"notes": res.get("notes") or []})
    if prov:
        echo(str(prov))
    return dict(res, outputs=outputs, provenance=str(prov) if prov else None)


# ---------------------------------------------------------------- script

def _out_dir(name):
    if not re.match(r"^[A-Za-z0-9._-]+$", str(name)) or str(name) in (".", ".."):
        raise _bf().BookmarkError(f"--name '{name}': use letters, digits, '.', '_' and '-'.")
    return Path.cwd() / PLAYWRIGHT_ROOT / name


def _safe(title):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(title)).strip("._") or "bookmark"
    return s[:80]


def _echo_script(res):
    script = res.get("script")
    echo(f"script: {script}")
    if script:
        try:
            shown = str(Path(script).resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            shown = str(script)
        echo(f"run it with: browser_run_code_unsafe({{ filename: \"{shown}\" }})")


def run_script_upload(args):
    bf = _bf()
    bp = _file(args.bookmark, "Bookmark file")
    out_dir = _out_dir(args.name)
    site = bf.site(args.site)
    if tools.is_dry_run():
        echo(f"dry-run: would copy {bp} and write the upload script into {out_dir}")
        return {"out_dir": str(out_dir), "site": site, "dry_run": True, "outputs": []}
    out_dir.mkdir(parents=True, exist_ok=True)
    res = bf.script("upload", str(out_dir), bookmark=str(bp), site=site)
    _echo_script(res)
    echo("Then run `cartoagent bookmark script download` in that tab and `cartoagent bookmark check` on the "
         "downloaded file.")
    return dict(res, out_dir=str(out_dir), outputs=[str(res.get("script"))])


def run_script_download(args):
    bf = _bf()
    out_dir = _out_dir(args.name)
    save_as = args.save_as or f"{_safe(args.title)}.bookmark.json"
    if Path(save_as).name != save_as:
        raise bf.BookmarkError(f"--save-as '{save_as}': give a file name only; the file is saved in {out_dir}.")
    if tools.is_dry_run():
        echo(f"dry-run: would write the download script into {out_dir}")
        return {"out_dir": str(out_dir), "save_as": str(out_dir / save_as), "dry_run": True, "outputs": []}
    out_dir.mkdir(parents=True, exist_ok=True)
    res = bf.script("download", str(out_dir), save_as=str(out_dir / save_as), title=args.title,
                    description=args.description)
    _echo_script(res)
    echo(f"The file is saved as {res.get('save_as') or out_dir / save_as}; run `cartoagent bookmark check` on it.")
    return dict(res, out_dir=str(out_dir), outputs=[str(res.get("script"))])
