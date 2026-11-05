"""`cartoagent cartoscope url|stage|script|serve`: prepare CartoScope sessions without touching CartoScope.

    cartoagent cartoscope url -d DATASET [-s SAMPLE] [--host test.cartoscope.app] [--bookmark ID]
    cartoagent cartoscope stage -d DATASET -r rois.geojson [--group TOKEN] --playwright review1 --runbook NAME
    cartoagent cartoscope script review-session -d DATASET --rois .playwright-mcp/review1 \\
        --layers-under bg:dapi --layers-under 'factor:t18-f192,mode=RAW_PIXEL,subset=42+48,hide' \\
        --genes-over 'Osteoclast=Ctsk+Acp5:#FFE598' --first-roi ROI1 -o .playwright-mcp/review1/session.js
    cartoagent cartoscope script save-bookmark --title T --description D --rois .playwright-mcp/review1 \\
        -o .playwright-mcp/review1/save.js
    cartoagent cartoscope script alias-upload -d DATASET -m MODEL --aliases names/<alias>.<model>.tsv \\
        --bookmark URL --layers L1,L2 [--allow-draft] [--check-only] -o .playwright-mcp/alias1/alias.js
    cartoagent cartoscope serve DIR [--port 8766]

Every command writes local files only. The Playwright scripts run in the user's own browser session through the
Playwright MCP tool browser_run_code_unsafe; the review-session and alias-upload scripts never save anything, and
the save-bookmark script is run once per bookmark the user approved, always Unlisted.
"""

import argparse
import logging
from pathlib import Path

from cartoagent import cartoscope as C, tools
from cartoagent.cli import add_dataset_args, add_group, echo, stripped
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

HOST_HELP = ("CartoScope host (default https://main.cartoscope.app, the production build; test.cartoscope.app is "
             "the test build)")


def _dataset_args(p):
    """add_dataset_args without model or ROI options; --names / --draft-names have no effect on these commands
    (they print no factor names), so they are hidden from the help."""
    add_dataset_args(p, model=False, roi=False)
    for a in p._actions:
        if set(a.option_strings) & {"--names", "--draft-names"}:
            a.help = argparse.SUPPRESS


def register(subparsers):
    sub = add_group(subparsers, "cartoscope",
                    help="CartoScope sessions: launch URLs, ROI upload sets, Playwright scripts, a loopback server",
                    description="Prepare CartoScope sessions as local files: the launch URL of a Dataset, a staged "
                                "ROI upload set (one CartoScope-native object per file), the Playwright scripts that "
                                "set up a review session and save an approved bookmark, and a loopback file server. "
                                "Nothing here contacts CartoScope or uploads anything.")

    p = sub.add_parser("url", help="the CartoScope launch URL of a Dataset's Sample (a local Catalog exits 4)",
                       description="Print https://<host>/dataset?uri=<Catalog folder>, the zero-ROI session "
                                   "CartoScope's 'Copy link to launch dataset' gives. A local Catalog has none (exit "
                                   "4): CartoScope reads only public buckets. --bookmark also prints the bookmark "
                                   "link https://<host>/dataset?bookmark=<id>.")
    _dataset_args(p)
    p.add_argument("--host", type=stripped, default=C.DEFAULT_HOST, help=HOST_HELP)
    p.add_argument("--bookmark", type=stripped, metavar="ID|URL",
                   help="a Bookmark id (or link) of this Dataset: also return its link on --host")
    p.set_defaults(func=run_url)

    s = sub.add_parser("stage", help="write a ROI upload set: per_roi/NN_<title>.geojson, stage_rois.js, manifest, js/",
                       description="Write the files a CartoScope ROI upload takes: DIR/per_roi/NN_<title>.geojson, one "
                                   "CartoScope-native object per file, with the Dataset's catalogId and zoomLevel "
                                   "(CartoScope refuses a mismatched catalogId); DIR/stage_rois.js "
                                   "(window._roiUploadData, for the one-ROI-per-call DataTransfer fallback); "
                                   "DIR/manifest.json (titles, sha256, bytes); DIR/js/*.js (the browser modules). "
                                   "Duplicate titles exit 4 (a bookmark keys ROIs by title); a file over 400 KB (one "
                                   "bookmark item) is flagged. The Playwright MCP runner reads only under "
                                   ".playwright-mcp/: --playwright NAME copies the set to .playwright-mcp/NAME.")
    _dataset_args(s)
    s.add_argument("--roi", "-r", action="append", default=[], required=True, metavar="ROI.geojson",
                   help="ROI file (any form cartoagent reads; a file may hold several ROIs). Repeatable; order kept")
    s.add_argument("--group", type=stripped,
                   help="short token prefixed to every title as '<token>/' (CartoScope has no ROI groups; the layer "
                        "list's search box filters on the prefix). Keep it short: the layer rows are narrow")
    s.add_argument("--color", type=stripped, metavar="HEX",
                   help="one outline colour for every ROI (default: each ROI's own colour, else #00FFAA)")
    s.add_argument("--zoom", type=int,
                   help="zoomLevel written into each object (default: the Catalog's, else 18)")
    s.add_argument("--playwright", type=stripped, metavar="NAME",
                   help="also copy the set to .playwright-mcp/NAME under the current directory (the repository "
                        "root, where the Playwright MCP runner reads)")
    s.add_argument("--name", type=stripped,
                   help="name of the set for the default DIR (default: --playwright NAME, else the --group token, "
                        "else 'rois')")
    s.add_argument("--out", "-o", metavar="DIR",
                   help="output directory (default: <Runbook>/cache/cartoscope/<name> with --runbook or "
                        "$CARTOAGENT_RUNBOOK, else .playwright-mcp/NAME with --playwright)")
    s.set_defaults(func=run_stage)

    sc = add_group(sub, "script", help="render a Playwright script (review-session, save-bookmark, alias-upload)",
                   description="Render one of the Playwright scripts into a file, with its CFG checked here. Run the "
                               "file with the Playwright MCP tool browser_run_code_unsafe({filename}).")
    r = sc.add_parser("review-session",
                      help="script that opens the launch URL, adds layers, uploads the staged ROIs and frames one "
                           "(never saves)",
                      description="Render js/playwright/review_session.js: open the zero-ROI launch URL, add the "
                                  "--layers-under layers bottom-up (draw order = add order, latest on top), upload the "
                                  "staged ROIs in one multi-file input and check their count and titles, set the ROI "
                                  "fill opacity, add the --genes-over gene groups over the ROIs with pinned colours, "
                                  "frame --first-roi and return {ready: true}. It never saves a bookmark (that is "
                                  "`script save-bookmark`, after the user approved the bookmark). Layer and gene names "
                                  "are checked against the Dataset.")
    _dataset_args(r)
    r.add_argument("--rois", required=True, metavar="STAGE_DIR",
                   help="a staged set (cartoagent cartoscope stage), best under .playwright-mcp/")
    r.add_argument("--layers-under", action="append", default=[], metavar="SPEC",
                   help="a layer added under the ROIs, bottom first (repeatable): bg:NAME (a background of the "
                        "Catalog: dapi, hne, sge ...) or factor:MODEL (a Model of the Sample), with options after "
                        "commas: mode=CELLS|BOUNDARIES|RAW_PIXEL|RASTER|CELL&BOUND, radius=R, opacity=O, "
                        "subset=K1+K2 (the Factor-drawer solo set; needs mode=RAW_PIXEL), hide, label=TEXT (the "
                        "exact Load-dialog text when the name alone does not find it; must come last)")
    r.add_argument("--genes-over", action="append", default=[], metavar="GROUP=G1+G2:#HEX",
                   help="a gene group added over the ROIs (repeatable, in this order): its name, its genes joined "
                        "by '+', and a pinned colour (without one CartoScope colours groups by insertion order, so "
                        "adding a group recolours the others). GROUP= and :#HEX are optional")
    r.add_argument("--first-roi", required=True, type=stripped, metavar="TITLE",
                   help="staged title to frame at the end (the --group prefix may be left out)")
    r.add_argument("--zoom", type=float, default=20.0,
                   help="map zoom when framing the first ROI (default 20: a single cell fills the view; convention)")
    r.add_argument("--roi-opacity", type=float, default=0.3,
                   help="ROI fill opacity set in bulk after the upload (default 0.3, convention: the upload's 0.8 "
                        "hides the nuclei and molecules inside the outline)")
    r.add_argument("--gene-radius", type=float, default=0.6,
                   help="dot radius of the gene groups (default 0.6, convention: CartoScope's 2.2 swamps a cell at "
                        "zoom 20)")
    r.add_argument("--host", type=stripped, default=C.DEFAULT_HOST, help=HOST_HELP)
    r.add_argument("--out", "-o", required=True, metavar="FILE",
                   help="the script to write (e.g. .playwright-mcp/<name>/session.js); paths inside it are "
                        "relative to the current directory")
    r.set_defaults(func=run_review_session)

    b = sc.add_parser("save-bookmark",
                      help="script that saves the current session as ONE Unlisted bookmark; run it only after the "
                           "user approved this bookmark",
                      description="Render js/playwright/save_bookmark.js. Run it only after the user approved this "
                                  "bookmark (title and description) in their own words, once per approval. It "
                                  "refuses when Save is disabled (a guest session: sign in first), selects Unlisted "
                                  "and checks it before Create, reads the URL from the clipboard and checks the "
                                  "restore in a fresh page. Bookmarks are always Unlisted.")
    b.add_argument("--title", required=True, help="bookmark title the user approved")
    b.add_argument("--description", required=True,
                   help="bookmark description the user approved (what it shows: layers, ROIs, first ROI)")
    b.add_argument("--public", action="store_true",
                   help="refused: bookmarks cartoagent saves are always Unlisted (exit 4). A person can change the "
                        "visibility in CartoScope")
    b.add_argument("--rois", metavar="STAGE_DIR",
                   help="a staged set whose js/fiber.js the script loads when the page lacks it (needed for the "
                        "restore comparison on a fresh page)")
    b.add_argument("--out", "-o", required=True, metavar="FILE", help="the script to write")
    b.set_defaults(func=run_save_bookmark)

    a = sc.add_parser("alias-upload",
                      help="script that uploads a Names table's names into the factor layers of a restored Bookmark "
                           "(never saves)",
                      description="Render js/playwright/alias_upload.js: open --bookmark, and for each --layers row "
                                  "show it, bind the Factor drawer, export the current names as a backup, open "
                                  "Upload Alias (the caller feeds the file chooser with browser_file_upload and calls "
                                  "the script again), check that the drawer's Overview grid shows every name, and hide "
                                  "the row again. It stops with {ready: true} and saves nothing: save the new Bookmark "
                                  "with `script save-bookmark` after the user approved it, then render this script "
                                  "again with --check-only on the new Bookmark. The names come from a Names table "
                                  "(K name status ...): it must have one row for every Factor 0..K-1 of the Model "
                                  "(K from the Catalog), no empty and no rejected name, and draft names only with "
                                  "--allow-draft. Writes FILE, FILE's alias TSV (index alias, CartoScope's Upload "
                                  "Alias format) and js/fiber.js beside it. The upload is a change to the CartoScope "
                                  "session: confirm the layers and the names with the user once before running it.")
    add_dataset_args(a, model=True, roi=False)
    for act in a._actions:   # the names come from --aliases; no cell model is read
        if set(act.option_strings) & {"--names", "--draft-names", "--cell-model"}:
            act.help = argparse.SUPPRESS
    a.add_argument("--aliases", required=True, metavar="NAMES.tsv",
                   help="the Names table to upload (cartoagent names: K name status ...), one row per Factor")
    a.add_argument("--bookmark", required=True, type=stripped, metavar="ID|URL",
                   help="the Bookmark whose session gets the names (its link keeps its own host; an id uses --host). "
                        "The Bookmark itself is never changed")
    a.add_argument("--layers", required=True, type=stripped, metavar="L1,L2",
                   help="the factor-set layer rows to upload into, by the name the CartoScope layer list shows (one "
                        "alias file serves every decode of one Model: the Factor numbers are the same)")
    a.add_argument("--allow-draft", action="store_true",
                   help="also upload draft names (the user asked for it). The script and its result say 'draft "
                        "names'; the Bookmark description should say so too")
    a.add_argument("--roi-count", type=int, metavar="N",
                   help="refuse a restored session that does not hold exactly N ROIs (a restore that lost ROIs); "
                        "with --check-only, the check reports roiOk and is not ok when the count differs")
    a.add_argument("--check-only", action="store_true",
                   help="render the check mode instead: open --bookmark in a second page and compare every "
                        "layer's names with the table, with no upload (run it on the new Bookmark after the save)")
    a.add_argument("--host", type=stripped, default=None,
                   help=HOST_HELP + "; used only when --bookmark is an id")
    a.add_argument("--out", "-o", required=True, metavar="FILE",
                   help="the script to write, best under .playwright-mcp/<name>/ (the Playwright MCP runner reads only "
                        "there); the alias TSV and js/fiber.js go beside it")
    a.set_defaults(func=run_alias_upload)

    v = sub.add_parser("serve", help="serve one directory on 127.0.0.1 with CORS (loopback only)",
                       description="Serve DIR over http://127.0.0.1:PORT until Ctrl-C, for a CartoScope page that "
                                   "fetches staged files from this machine (CORS and "
                                   "Access-Control-Allow-Private-Network headers). Loopback only; paths outside DIR "
                                   "and directory listings are refused (403).")
    v.add_argument("dir", metavar="DIR", help="directory to serve (e.g. a staged set)")
    v.add_argument("--port", type=int, default=C.DEFAULT_SERVE_PORT,
                   help=f"port (default {C.DEFAULT_SERVE_PORT}; 0 picks a free one)")
    v.set_defaults(func=run_serve)


# ---------------------------------------------------------------- url

def run_url(args):
    ds = open_from_args(args)
    url = C.launch_url(ds, args.host)
    out = {"dataset": ds.name, "sample": ds.sample, "host": C.normalize_host(args.host), "url": url,
           "launch_url": url}
    echo(url)
    if args.bookmark:
        out["bookmark_id"] = C.bookmark_id(args.bookmark)
        out["bookmark_url"] = C.bookmark_url(args.bookmark, args.host)
        echo(out["bookmark_url"])
    return out


# ---------------------------------------------------------------- stage

def _stage_dir(args):
    name = args.name or args.playwright or args.group or "rois"
    if args.out:
        return Path(args.out)
    rb = C.env_runbook(args.runbook)
    if rb:
        return C.runbook_stage_dir(rb, name)
    if args.playwright:
        return Path.cwd() / C.PLAYWRIGHT_ROOT / args.playwright
    raise UserFixableError("give the output directory (-o DIR), a Runbook (--runbook NAME) or --playwright NAME")


def run_stage(args):
    ds = open_from_args(args)
    out_dir = _stage_dir(args)
    res = C.stage_rois(ds, args.roi, out_dir, group=args.group, color=args.color, zoom=args.zoom)
    tools.write_provenance(Path(out_dir) / "stage", inputs={"dataset": ds.name, "sample": ds.sample,
                                                             "rois": [str(p) for p in args.roi]},
                           outputs=res["files"] + [res["stage_js"], res["manifest"]] + res["js"],
                           params={"group": args.group, "color": args.color, "zoom": res["zoom"],
                                   "catalog_id": res["catalog_id"], "playwright": args.playwright})
    if args.playwright:   # after the provenance, so the copy carries it too
        dst = C.copy_to_playwright(out_dir, args.playwright)
        res["playwright_dir"] = str(dst)
    echo(f"staged {res['n']} ROI(s) for {ds.name}/{ds.sample} (catalogId {res['catalog_id'] or '(empty)'}, "
         f"zoomLevel {res['zoom']}) in {out_dir}")
    if res.get("playwright_dir"):
        echo(f"copied to {res['playwright_dir']}")
    if res["over_limit"]:
        echo(f"over {C.BOOKMARK_ITEM_KB:g} KB: {', '.join(res['over_limit'])}")
    if not res["js"]:
        echo("no browser modules were copied (package data cartoagent/js/cartoscope/ is empty)")
    return res


# ---------------------------------------------------------------- scripts

def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def run_review_session(args):
    ds = open_from_args(args)
    cfg = C.review_session_config(ds, args.rois, args.layers_under, args.genes_over, args.first_roi,
                                  zoom=args.zoom, host=args.host, roi_opacity=args.roi_opacity,
                                  gene_radius=args.gene_radius)
    out = _write(args.out, C.render_template("review_session.js", cfg))
    tools.write_provenance(out, inputs={"dataset": ds.name, "sample": ds.sample, "rois": str(args.rois)},
                           outputs=[out], params={"cfg": cfg})
    echo(f"wrote {out}: {len(cfg['roiFiles'])} ROI(s), {len(cfg['layersUnderRois'])} layer(s) under, "
         f"{len(cfg['layersOverRois'])} gene group(s) over, first ROI {cfg['firstRoi']}")
    echo(f"run it with browser_run_code_unsafe({{ filename: '{out}' }}); it saves nothing")
    return {"script": str(out), "launch_url": cfg["launchUrl"], "catalog_id": cfg["catalogId"],
            "n_rois": len(cfg["roiFiles"]), "first_roi": cfg["firstRoi"], "cfg": cfg}


def run_save_bookmark(args):
    if args.public:
        raise UserFixableError("bookmarks cartoagent saves are always Unlisted; a public bookmark is a choice the "
                               "user makes in CartoScope by hand")
    fiber = Path(args.rois) / "js" / C.FIBER_JS if args.rois else None
    cfg = C.save_bookmark_config(args.title, args.description, fiber_js=fiber)
    out = _write(args.out, C.render_template("save_bookmark.js", cfg))
    tools.write_provenance(out, inputs={"rois": args.rois}, outputs=[out], params={"cfg": cfg})
    echo(f"wrote {out}: saves ONE Unlisted bookmark titled {cfg['title']!r}")
    echo("run it only after the user approved this bookmark; one run = one bookmark")
    return {"script": str(out), "visibility": cfg["visibility"], "title": cfg["title"], "cfg": cfg}


# ---------------------------------------------------------------- alias upload

ALIAS_TEMPLATE = "alias_upload.js"
ALIAS_TOKENS = ("__CFG__", "__WANT__")


def alias_want(table, n_factors, allow_draft=False):
    """{"0": name, ...} for every Factor 0..n_factors-1 of a Names table, checked: every K present, none extra,
    no empty or rejected name, draft names only with `allow_draft`. Returns (want, draft_ks)."""
    from cartoagent import names as N
    df = N.read_table(table)   # exit 4 on a malformed table (columns, K, duplicates, status)
    rows = {int(r.K): (str(r.name).strip(), str(r.status)) for r in df.itertuples(index=False)}
    ks = set(rows)
    missing = sorted(set(range(n_factors)) - ks)
    extra = sorted(ks - set(range(n_factors)))
    problems = []
    if missing:
        problems.append(f"no row for K {_ranges(missing)}")
    if extra:
        problems.append(f"K {_ranges(extra)} not in the Model")
    empty = sorted(k for k, (nm, _) in rows.items() if k not in extra and not nm)
    if empty:
        problems.append(f"empty name for K {_ranges(empty)}")
    rejected = sorted(k for k, (nm, st) in rows.items() if k not in extra and nm and st == "rejected")
    if rejected:
        problems.append(f"rejected name for K {_ranges(rejected)} (give these rows a new name first)")
    if problems:
        err = UserFixableError(f"{table}: the Model has K = {n_factors} Factors and CartoScope needs one name for "
                               "each: " + "; ".join(problems))
        err.result = {"missing": missing, "extra": extra, "empty": empty, "rejected": rejected,
                      "n_factors": n_factors}
        raise err
    drafts = sorted(k for k, (_, st) in rows.items() if st == "draft")
    if drafts and not allow_draft:
        err = UserFixableError(f"{table}: K {_ranges(drafts)} are draft names. Names stay draft until the user "
                               "approves them (cartoagent names approve); upload draft names only when the user "
                               "asks for it (--allow-draft), and say 'draft names' in the Bookmark")
        err.result = {"draft": drafts}
        raise err
    want = {str(k): rows[k][0].replace("\t", " ").replace("\n", " ") for k in range(n_factors)}
    return want, drafts


def _ranges(ks):
    """[0, 1, 2, 5] -> '0-2, 5'."""
    out, ks = [], sorted(ks)
    i = 0
    while i < len(ks):
        j = i
        while j + 1 < len(ks) and ks[j + 1] == ks[j] + 1:
            j += 1
        out.append(str(ks[i]) if i == j else f"{ks[i]}-{ks[j]}")
        i = j + 1
    return ", ".join(out)


def render_alias_upload(cfg, want, template_dir=None):
    """alias_upload.js with __CFG__ and __WANT__ replaced in one pass (a value holding a token stays as it is)."""
    import json
    import re
    p = Path(template_dir or C.TEMPLATE_DIR) / ALIAS_TEMPLATE
    if not p.is_file():
        raise UserFixableError(f"template {p} is missing from the cartoagent package")
    text = p.read_text()
    for tok in ALIAS_TOKENS:
        if text.count(tok) != 1:
            raise UserFixableError(f"template {p}: expected exactly one {tok}")
    sub = {"__CFG__": json.dumps(cfg, indent=1, ensure_ascii=False),
           "__WANT__": json.dumps(want, ensure_ascii=False)}
    return re.sub("|".join(ALIAS_TOKENS), lambda m: sub[m.group(0)], text)


def _bookmark_link(ref, host):
    """The Bookmark link: a link keeps its own host (Bookmarks do not cross domains); an id takes --host."""
    import re
    import urllib.parse
    s = str(ref).strip()
    if re.match(r"^https?://", s, re.I):
        own = C.normalize_host(urllib.parse.urlparse(s).netloc)
        if host and C.normalize_host(host) != own:
            raise UserFixableError(f"--bookmark {s} is a Bookmark of {own}, --host says {C.normalize_host(host)}: "
                                   "Bookmarks do not cross domains; drop --host or give a Bookmark of that host")
        return C.bookmark_url(s, own)
    return C.bookmark_url(s, host)


def _rel_to_cwd(path):
    p = Path(path).resolve()
    try:
        return p.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        log.warning("%s is outside the current directory: the script names it by its absolute path, and the "
                    "Playwright MCP runner reads only under its allowed roots (write under .playwright-mcp/)", p)
        return p.as_posix()


def run_alias_upload(args):
    import hashlib
    import json
    import shutil
    ds = open_from_args(args)
    mid = ds.entry(args.model)["id"]
    n = int(ds.n_factors(mid))
    want, drafts = alias_want(args.aliases, n, allow_draft=args.allow_draft)
    layers = [x.strip() for x in str(args.layers).split(",") if x.strip()]
    if not layers:
        raise UserFixableError("--layers is empty: name the factor-set layer rows (e.g. the Model's decode layers)")
    if len(set(layers)) != len(layers):
        raise UserFixableError(f"--layers names a layer twice ({args.layers})")
    raw = str((ds.entry(mid).get("cat") or {}).get("id") or mid)
    spellings = {mid, raw, mid.replace("-", "_"), raw.replace("_", "-")}
    odd = [x for x in layers if not any(s and s in x for s in spellings)]
    if odd:
        log.warning("layer(s) %s do not mention the Model id %s: check that they are layers of this Model (the "
                    "script also refuses a layer whose grid does not have %d rows)", ", ".join(odd), mid, n)
    if args.roi_count is not None and args.roi_count < 0:
        raise UserFixableError(f"--roi-count {args.roi_count}: give a count >= 0")
    bookmark = _bookmark_link(args.bookmark, args.host)
    fiber_src = C.JS_DIR / C.FIBER_JS
    if not fiber_src.is_file():
        raise UserFixableError(f"{fiber_src}: the browser module {C.FIBER_JS} is missing from the cartoagent package")
    out = Path(args.out)
    if C.PLAYWRIGHT_ROOT not in out.resolve().parts:
        log.warning("%s is not under %s/: the Playwright MCP runner may not read it", out, C.PLAYWRIGHT_ROOT)
    out.parent.mkdir(parents=True, exist_ok=True)
    stem = out.name[:-3] if out.name.endswith(".js") else out.name
    alias_tsv = out.parent / f"{stem}.alias.tsv"
    alias_tsv.write_text("index\talias\n" + "".join(f"{k}\t{want[str(k)]}\n" for k in range(n)))
    (out.parent / "js").mkdir(exist_ok=True)
    fiber = out.parent / "js" / C.FIBER_JS
    shutil.copy2(fiber_src, fiber)
    key_src = json.dumps({"bookmark": bookmark, "layers": layers, "want": want}, sort_keys=True)
    cfg = {
        "mode": "check" if args.check_only else "upload",
        "runKey": hashlib.sha256(key_src.encode()).hexdigest()[:12],
        "bookmark": bookmark,
        "model": mid,
        "nFactors": n,
        "layers": layers,
        "aliasFile": _rel_to_cwd(alias_tsv),
        "fiberJs": _rel_to_cwd(fiber),
        "backupDir": _rel_to_cwd(out.parent),
        "roiCount": args.roi_count,
        "draftNames": bool(drafts),
    }
    _write(out, render_alias_upload(cfg, want))
    tools.write_provenance(out, inputs={"dataset": ds.name, "sample": ds.sample, "model": mid,
                                        "aliases": str(args.aliases), "bookmark": bookmark},
                           outputs=[out, alias_tsv, fiber],
                           params={"cfg": cfg, "allow_draft": bool(args.allow_draft), "draft_k": drafts})
    what = "checks" if args.check_only else "uploads"
    echo(f"wrote {out}: {what} {n} names of {mid} in {len(layers)} layer(s) of {bookmark}"
         + (f" (DRAFT names for K {_ranges(drafts)})" if drafts else ""))
    if args.check_only:
        echo(f"run it with browser_run_code_unsafe({{ filename: '{out}' }}); it only reads")
    else:
        echo(f"run it with browser_run_code_unsafe({{ filename: '{out}' }}); after each file chooser, "
             f"browser_file_upload({{ paths: ['{cfg['aliasFile']}'] }}) and run it again. It saves nothing")
    return {"script": str(out), "alias_tsv": str(alias_tsv), "fiber_js": str(fiber), "bookmark": bookmark,
            "model": mid, "n_factors": n, "layers": layers, "mode": cfg["mode"], "draft_k": drafts,
            "draft_names": bool(drafts), "cfg": cfg}


# ---------------------------------------------------------------- serve

def run_serve(args):
    srv = C.make_server(args.dir, args.port)
    host, port = srv.server_address[:2]
    url = f"http://{host}:{port}/"
    echo(f"serving {Path(args.dir).resolve()} at {url} (loopback only; Ctrl-C stops)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        echo("stopped")
    finally:
        srv.server_close()
    return {"dir": str(Path(args.dir).resolve()), "url": url, "port": port}
