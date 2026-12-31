"""`cartoagent coloc`: co-localization of labels: do two labels sit next to each other more often than chance,
region by region. Two labels in DIFFERENT pixels within a distance are counted, against a null; the same pixel is
never counted (cartoagent/coloc.py says what the word means here).

The command was called `coexp` ("co-expression") before. That name said the wrong thing: nothing here looks at
genes expressed together. `cartoagent coexp`, `coexp calls` and `plot coexp` still work, as aliases that write
what they always wrote (OUT.coexp.provenance.json with the version text `coexp.2`, OUT.coexp.png ...), so that a
notebook written with the old names runs and stays up to date. Under the new names the files are OUT.coloc.*.

    cartoagent coloc -d DS [-s S] -m MODEL [-l LAYER] -r ROI.geojson [-r ...] [--bbox x0,y0,x1,y1]
                     [--source auto|pmtiles|fic] -k all|K,K [--soft|--hard] [--engine auto|grid]
                     [--radii 7,15,30] [--window-um 250] [--boot 1000] [--seed 1] [--report-min-share 0.001]
                     [--windows-table] [--contacts-table] [--self [--self-null labelling|csr]] -o OUT
    cartoagent coloc calls SOFT.pairs.tsv [HARD.pairs.tsv] --focus K [--radius 15] [--ring 15-30] -o OUT

The run reads the molecules of each region with their labels (the same Extracts as `composition` and `crosstab`,
both Routes), puts them on 2 um pixels, counts pairs of labels in different pixels closer than each radius, and
compares the counts with a null fitted inside 250 um windows (cartoagent/coloc.py: tokens, counts, null, pooling,
window bootstrap; ported from the earlier `coexp run`, PROVENANCE.tsv). Outputs:
  OUT.pairs.tsv     roi a b name_a name_b radius band r_in r_out obs exp fold log2fold ci_lo ci_hi n_windows
                    windows_used supported ci_reliable share_a share_b mode expect layer sample dataset
                    one row per region x pair of labels x disk radius ('15') or ring ('ring:15-30')
  OUT.windows.tsv   (--windows-table) roi window x0 y0 x1 y1 area_in_region radius band a b n_a n_b obs exp
  OUT.contacts.tsv  (--contacts-table) roi a b name_a name_b radius band r_in r_out obs row_total row_share exp
                    fold log2fold ci_lo ci_hi n_windows windows_used supported ci_reliable share_a share_b mode
                    expect layer sample dataset: one row per region x disk or ring x ORDERED pair of labels, a
                    label with itself and 'other' included. row_share = the share of label a's neighbours that
                    are label b. fold, interval and support are those of the pair in OUT.pairs.tsv;
                    pairs.obs = (obs_ab + obs_ba) / 2 and pairs.exp = (exp_ab + exp_ba) / 2. A label with itself
                    has a share but, under the qi null, no expected count and no fold (cartoagent/coloc.py).
                    `cartoagent plot neighbours` draws it.
  --self            one more row per label with a == b in OUT.pairs.tsv (and exp, fold, interval of the a == b
                    rows of OUT.contacts.tsv), and the column `null` in both: how much a label sits next to itself,
                    against random labelling of the window's occupied pixels (cartoagent/coloc.py, Self pairs)
  OUT.coloc.provenance.json   the Record: options, gates, windows used per region, the Route read
`coloc calls` turns a soft and a hard pairs table into calls for one focus label:
  OUT.calls.tsv        focus x partner x region: fold, interval, hard-label fold, ring, status, call, reason
  OUT.replication.tsv  focus x partner: regions with a clear call / testable regions, disk and ring
`cartoagent plot coloc OUT.calls.tsv` draws the grid.

punkst has no command for this: `punkst cooccurrence` gives raw pair counts with whole-number weights up to 255 and
no expected counts, so the counting is done here on the pixel grid (ADR 0002: Python where punkst cannot do the
step). Since v0.1.6 it has distance rings (`--radii`), and it counts a pair at exactly the radius, which this
command does not: a pair counts here when its distance is below the radius.
"""

import logging
import time

import pandas as pd

from cartoagent import coloc as CX, figure_commands as FC, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo, stripped
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

KIND = "coloc"
OLD_KIND = "coexp"                 # the name before: an alias that writes the files (OUT.coexp.*) it wrote
OLD_VERSION = "coexp.2"            # ... and the version text (the counting and the nulls are the same)
CALLS_KIND, OLD_CALLS_KIND = "coloc-calls", "coexp-calls"
DESCRIPTION = (
    "Co-localization of labels: do two labels (programs, cell types) sit next to each other more often than "
    "chance? Co-localization here means two labels in DIFFERENT pixels within a distance, more often than a null "
    "expects; the same pixel is never counted. (In microscopy the word often means two signals that overlap in "
    "one pixel: this is not that.) Per region (repeat --roi; "
    "one result block per region), the molecules are put on 2 um pixels and every pair of labels in two different "
    "pixels closer than each radius is counted (soft: each molecule's posterior over its top labels; --hard: the "
    "pixel's top label). Besides the disks, the rings between consecutive radii are counted (15-30 um shares no "
    "pixel pair with the 15 um disk). Expected counts come from a null fitted inside 250 um windows over the full "
    "label x label table: each label keeps its own number of neighbours, and its own clumping is left out. So -k "
    "all (every label) and a short list (the others merged into one 'other' label) give different expected counts: "
    "use -k all unless you mean to change the null. A window counts when at least 10% of it lies inside the region "
    "polygon. fold = observed / expected pooled over the windows; ci_lo and ci_hi are a 95% interval from "
    "resampling the windows. Writes OUT.pairs.tsv (with --windows-table also OUT.windows.tsv) and the Record. Run "
    "it twice, --soft and --hard, to the prefixes OUT.soft and OUT.hard, then `cartoagent coloc calls`. With "
    "--contacts-table it also writes OUT.contacts.tsv, the whole label x label table in both directions (which "
    "share of a label's neighbours each other label is), for `cartoagent plot neighbours`. With --self it also "
    "writes one row per label with a == b: how much the label sits next to itself, against random labelling of "
    "the window's occupied pixels (the column `null` names the null of every row). The command was called "
    "`coexp` before; that name still works and writes the files it always wrote (OUT.coexp.provenance.json).")
CALLS_DESCRIPTION = (
    "Calls for one focus label against every partner, region by region, from a soft pairs table and a hard one "
    "(`cartoagent coloc --soft` and `--hard` on the same regions). clear: the 95% interval excludes x1, |log2 fold| "
    "is at least --min-log2-fold, the hard-label row has the same sign, the row is supported and has at least "
    "--min-windows windows, and both labels are at least --min-share of the region. testable: all of that except "
    "the interval and fold conditions and the sign of the hard row. estimate only: a row that is not testable "
    "(two labels that never meet are here too: with fewer than 20 pairs seen the row is not supported). not "
    "estimated: no row, or the partner is below --min-share of the region. replicated: clear in the same direction "
    "in at least --replication-share of at least --min-testable testable regions, and clear in the opposite "
    "direction in none. Ring call: among the testable regions, the ring's interval excludes x1. Writes "
    "OUT.calls.tsv, OUT.replication.tsv and the Record; draw with `cartoagent plot coloc OUT.calls.tsv`. Rows of "
    "a label with itself (`coloc --self`) get no call: they are left out.")


def _share(text):
    """A share given as a fraction (2/3) or a number (0.75), read exactly (cartoagent.coloc.as_share)."""
    import argparse
    try:
        return CX.as_share(text)
    except CX.ColocInputError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _record_files(record, rec):
    """The input files a Record names (inputs.files), as paths that exist where possible. A notebook step's Record
    keeps them as typed, relative to its cwd, which is relative to the Runbook."""
    from pathlib import Path
    from cartoagent import record_index
    cwd = str(rec.get("cwd") or "")
    bases = [Path(cwd)] if Path(cwd).is_absolute() else [d / cwd for d in record.parents]
    bases.append(record.parent)
    out = []
    for f in record_index.record_inputs(rec).get("files") or []:
        f = f.get("file") if isinstance(f, dict) else f
        if not isinstance(f, str):
            continue
        cands = [Path(f)] if Path(f).is_absolute() else [b / f for b in bases]
        out.append(next((c for c in cands if c.is_file()), cands[0]))
    return out


def source_names_note(tables, follow=1):
    """'draft names' when the Record of one of these tables (OUT.pairs.tsv of `cartoagent coloc`, OUT.calls.tsv of
    `coloc calls`) says draft names were used, else None. The Record is OUT.coloc.provenance.json or
    OUT.coloc-calls.provenance.json beside the table (OUT.coexp.provenance.json, OUT.coexp-calls.provenance.json
    when it was made under the earlier name), or another Record in its folder that lists it as an output.
    follow: also look at the Records of the files those Records read, this many steps back (a calls table written
    before calls Records carried the note: the pairs tables it read)."""
    import json
    from pathlib import Path
    from cartoagent.report.spec import _used_draft_names
    read = []
    for t in tables:
        t = Path(t)
        own = [t.with_name(t.name[:-len(suf)] + f".{kind}.provenance.json")
               for suf, kind in ((".pairs.tsv", KIND), (".calls.tsv", CALLS_KIND), (".pairs.tsv", OLD_KIND),
                                 (".calls.tsv", OLD_CALLS_KIND)) if t.name.endswith(suf)]
        others = sorted(t.parent.glob("*.provenance.json")) if t.parent.is_dir() else []
        for c in dict.fromkeys(own + others):
            try:
                rec = json.loads(c.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(rec, dict):
                continue
            if c not in own and not any(Path(str(o)).name == t.name for o in rec.get("outputs") or []):
                continue
            if _used_draft_names(rec):
                return "draft names"
            read += _record_files(c, rec)
            break
    return source_names_note(read, follow - 1) if follow > 0 and read else None


def _old_name(args, what="command"):
    """Whether the command was typed under its earlier name (`coexp`, `plot coexp`). Says once that it is now
    called coloc; the caller then writes the files and the Record kind of the earlier name."""
    if getattr(args, what, None) != OLD_KIND:
        return False
    was = " ".join(w for w in ("plot" if what != "command" else "", OLD_KIND,
                               getattr(args, f"{KIND}_command", None) or "") if w)
    log.info("`cartoagent %s` is now called `cartoagent %s`; the old name works as before and writes the same "
             "files", was, was.replace(OLD_KIND, KIND))
    return True


def register(subparsers):
    p = subparsers.add_parser(
        KIND, aliases=[OLD_KIND],
        help="co-localization: do labels sit next to each other: label pairs in different pixels within a radius, "
             "per region, against a spatial null (then `coloc calls`, `plot coloc`)",
        description=DESCRIPTION, **FC.help_example(KIND))
    add_dataset_args(p, required=False, cell_model=False)
    add_output_args(p, required=False)
    p.add_argument("--layer", "-l", type=stripped, default=None,
                   help="the layer whose labels to use, e.g. t12-f48 (default: --model, else the Dataset's only "
                        "model). Its per-molecule labels and probabilities are read (LAYER_K1..K3, LAYER_P1..P3)")
    p.add_argument("--factors", "-k", default="all", metavar="all|K,K",
                   help="labels in the table: all (default; every label, the null of the earlier analyses) or a "
                        "comma list; the labels not listed are merged into one 'other' label, which changes the "
                        "expected counts")
    m = p.add_mutually_exclusive_group()
    m.add_argument("--soft", dest="hard", action="store_false", default=False,
                   help="each molecule's posterior over its top labels (default)")
    m.add_argument("--hard", dest="hard", action="store_true",
                   help="one label per 2 um pixel: the one with the most posterior mass there. Run this as the "
                        "second row: a soft result that the hard labels do not repeat can be shared posterior")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in um (clips the ROIs, or replaces them)")
    S.add_source_arg(p)
    p.add_argument("--refresh", action="store_true", help="re-extract the molecules even when cached")
    p.add_argument("--engine", choices=("auto", "grid"), default="auto",
                   help="how pairs are counted: grid = fast Fourier transform on the pixel grid; auto = grid (the "
                        "only engine here: punkst counts pairs with whole-number weights and gives no expected "
                        "counts) [auto]")
    p.add_argument("--expect", choices=CX.EXPECT, default="qi",
                   help="the null: qi = quasi-independence of the full label x label table (default); nbr = the "
                        "earlier neighbourhood-ratio null, hard labels only, to compare with older results")
    g = p.add_argument_group("scales and windows")
    g.add_argument("--radii", nargs="+", default=["7,15,30"], metavar="R",
                   help="disk radii in um, as a comma list (7,15,30) or separate numbers (7 15 30); the rings "
                        "between consecutive radii are added [7,15,30]")
    g.add_argument("--window-um", type=float, default=CX.WINDOW_UM,
                   help="side of the square windows that serve as replicates, in um [250]")
    g.add_argument("--pixel-um", type=float, default=CX.PIXEL_UM, help="pixel side in um [2]")
    g.add_argument("--min-window-tokens", type=int, default=CX.MIN_WINDOW_TOKENS,
                   help="a window with fewer tokens (pixel x label entries) is not used [20]")
    g.add_argument("--min-window-area", type=float, default=CX.MIN_WINDOW_AREA,
                   help="a window with less than this share of its area inside the region polygon is not used [0.1]")
    g = p.add_argument_group("interval and support (defaults of the earlier analyses; the earlier coexp)")
    g.add_argument("--boot", type=int, default=CX.N_BOOT, help="resamples of the windows for the interval [1000]")
    g.add_argument("--seed", type=int, default=CX.SEED, help="seed of the resampling [1]")
    g.add_argument("--min-ci-windows", type=int, default=CX.MIN_CI_WINDOWS,
                   help="ci_reliable needs this many windows for the pair [8]")
    g.add_argument("--min-points", type=int, default=CX.MIN_POINTS,
                   help="a window counts for a pair when both labels have this many pixels (hard) or this much "
                        "mass (soft) in it [10]")
    g.add_argument("--min-o", type=float, default=CX.MIN_O, help="supported needs obs of at least this [20]")
    g.add_argument("--min-e", type=float, default=CX.MIN_E, help="supported needs exp of at least this [10]")
    g.add_argument("--min-windows", type=int, default=CX.MIN_WINDOWS,
                   help="supported needs this many windows for the pair [3]")
    g = p.add_argument_group("tables")
    g.add_argument("--report-min-share", type=float, default=0.0, metavar="SHARE",
                   help="leave labels below this share of the region out of the tables, e.g. 0.001 (they stay in "
                        "the null) [0: every label]")
    g.add_argument("--windows-table", action="store_true", help="also write OUT.windows.tsv (one row per window)")
    g.add_argument("--contacts-table", action="store_true",
                   help="also write OUT.contacts.tsv, the table `cartoagent plot neighbours` draws: one row per "
                        "region, disk or ring, and ORDERED pair of labels (a, b), a label with itself and 'other' "
                        "included. obs = pairs counted from a to b over the windows; row_share = obs / the sum "
                        "of obs over every label b (the share of label a's neighbours that are label b: the "
                        "shares of one label a sum to 1 when no label is left out by --report-min-share); fold, "
                        "interval and support are those of the pair in OUT.pairs.tsv, the same for (a, b) and "
                        "(b, a). A label with itself has a share but no expected count and no fold under the "
                        "qi null, which leaves a label's pairs with itself out; so in this table its rows (a == "
                        "b) get exp, fold and interval against the null of --self (random labelling of the "
                        "occupied pixels), and the table has the column `null` that says which null a row has "
                        "(qi for two labels). `plot neighbours` colours its diagonal with them. This is what "
                        "--self writes, without having to ask for it; OUT.pairs.tsv and the rows of two labels "
                        "are the same as without it. --no-self leaves the a == b rows without a fold")
    g.add_argument("--no-self", dest="no_self", action="store_true",
                   help="with --contacts-table: do not measure a label next to itself; the a == b rows of "
                        "OUT.contacts.tsv then have a share and no fold, and the table has no `null` column (the "
                        "table as it was written before)")
    g.add_argument("--self", dest="self_pairs", action="store_true",
                   help="also write one row per label with a == b into OUT.pairs.tsv: how much the label sits next "
                        "to itself. obs = pairs of different pixels within the disk or ring that both carry the "
                        "label; exp under the null of --self-null; fold, interval, n_windows and supported as "
                        "for every other row. Both tables get the column `null` (qi for the rows of two labels). "
                        "The rows of two labels do not change. With --contacts-table the a == b rows of "
                        "OUT.contacts.tsv get exp, fold and interval too. A self fold is a clumping index on "
                        "another scale: compare labels with each other and the disk with the ring, never a self "
                        "fold with the fold of two labels")
    g.add_argument("--self-null", choices=CX.SELF_NULLS, default=None,
                   help="the null of the --self rows: labelling = random labelling of the occupied pixels of the "
                        "window (where the tissue's pixels are is kept; which pixel carries which labels is "
                        "shuffled; exact, no simulation); csr = the label spread evenly over the whole window, "
                        "empty space included, under which every label looks clumped because tissue never fills "
                        "a window: only to compare [labelling]")
    p.set_defaults(func=run)

    sub = p.add_subparsers(dest="coloc_command", metavar="calls")
    c = sub.add_parser("calls", help="calls and replication for one focus label from a soft and a hard pairs table",
                       description=CALLS_DESCRIPTION, **FC.help_example("coloc calls"))
    c.add_argument("soft", metavar="SOFT.pairs.tsv",
                   help="OUT.pairs.tsv of `cartoagent coloc --soft` (several files: a comma list; when one region "
                        "name, such as 'all' of a whole Sample, is in the tables of several Samples, the regions are "
                        "named SAMPLE/REGION). Each region counts once, also several regions of one Sample or several "
                        "sections of one patient; replicated means repeated over these regions. Samples fitted one "
                        "by one can share a layer id and still have other labels: combine only a joint fit or the "
                        "same external model")
    c.add_argument("hard", nargs="?", metavar="HARD.pairs.tsv",
                   help="OUT.pairs.tsv of `cartoagent coloc --hard` on the same regions; without it no pair is "
                        "testable (every row is 'estimate only')")
    c.add_argument("--focus", required=True, metavar="K", type=stripped, help="the focus label (its id)")
    c.add_argument("--radius", metavar="UM", help="the disk radius of the calls, e.g. 15 (default: the table's only "
                                                  "radius; with several, say which)")
    c.add_argument("--ring", metavar="A-B", help="the ring of the ring calls, e.g. 15-30 (default: the ring that "
                                                 "starts at --radius, when the table has one)")
    c.add_argument("--min-windows", type=int, default=CX.CALL_MIN_WINDOWS,
                   help="windows a pair needs to be testable [8]")
    c.add_argument("--min-log2-fold", type=float, default=CX.CALL_MIN_LOG2,
                   help="smallest |log2 fold| of a clear call [0.5: x1.41 or x0.71]")
    c.add_argument("--min-share", type=float, default=CX.CALL_MIN_SHARE,
                   help="smallest share of the region (soft mass) of both labels [0.002]")
    c.add_argument("--replication-share", type=_share, default=CX.CALL_SHARE, metavar="SHARE",
                   help="share of the testable regions that must be clear in one direction, a fraction (2/3) or a "
                        "number; counted exactly (2/3 of 6 regions is 4, of 9 is 6). A decimal of three or more "
                        "digits that is a rounded simple fraction is read as that fraction (0.667 as 2/3); 0.67 is "
                        "67%% [2/3]")
    c.add_argument("--min-testable", type=int, default=CX.CALL_MIN_TESTABLE,
                   help="testable regions needed before a pair can be called replicated [3]")
    c.add_argument("--out", "-o", required=True, help="output prefix: OUT.calls.tsv, OUT.replication.tsv")
    # the earlier name is an alias of this parser: `coexp calls` is named in full in results and messages too
    c.set_defaults(func=run_calls, **{f"{OLD_KIND}_command": "calls"})


# ---------------------------------------------------------------------------------------------- run

def _area_fns(args):
    """{region name: area_fn(x0, y0, x1, y1)} for the regions that are polygons: the area a window shares with the
    region polygon (clipped by --bbox). The whole Sample has no polygon, so every window counts there."""
    import shapely
    from cartoagent import molecules as M
    out = {}
    for reg in M.regions(args.roi, S.parse_bbox(args.bbox)):
        if reg.roi is None:
            continue
        geom = reg.roi.geom

        def area_fn(x0, y0, x1, y1, geom=geom):
            return float(geom.intersection(shapely.box(x0, y0, x1, y1)).area)

        out[str(reg.name)] = area_fn
    return out


def _labels(ds, lid, labels):
    """Check a -k list against the layer; returns {K: name}."""
    from cartoagent import layers as laymod
    lay = laymod.resolve(ds, lid)
    K = lay.n_labels
    bad = [k for k in (labels or []) if K and k >= K]
    if bad:
        raise UserFixableError(f"-k: label(s) {', '.join(map(str, bad))} outside 0..{K - 1} of layer {lid}")
    return {str(int(k)): str(v) for k, v in (lay.names or {}).items()}


def run(args):
    t0 = time.time()
    if not args.dataset or not args.out:
        raise UserFixableError("cartoagent coloc needs -d DATASET and -o OUT (or the subcommand: cartoagent coloc "
                               "calls SOFT.pairs.tsv HARD.pairs.tsv --focus K -o OUT)")
    old = _old_name(args)
    soft = not args.hard
    if args.self_null and not args.self_pairs:
        raise UserFixableError("--self-null says which null the --self rows use: add --self")
    self_null = (args.self_null or CX.SELF_NULLS[0]) if args.self_pairs else None
    if args.no_self and args.self_pairs:
        raise UserFixableError("--self and --no-self say opposite things: give one of them")
    # --contacts-table alone: the self folds go into OUT.contacts.tsv only (OUT.pairs.tsv stays as it was)
    contacts_self = (CX.SELF_NULLS[0] if args.contacts_table and not self_null and not args.no_self
                     and args.expect == "qi" else None)
    if self_null and args.expect != "qi":
        raise UserFixableError("--self goes with --expect qi: the nbr null already gives a label's pairs with "
                               "itself an expected count of its own")
    try:
        labels = CX.parse_labels(args.factors)
        radii = CX.parse_radii(args.radii)
        CX.validate_options(radii, args.window_um, args.pixel_um, args.min_window_tokens, args.min_window_area,
                            args.boot, args.expect, soft)
    except CX.ColocInputError as e:
        raise UserFixableError(str(e)) from e
    if args.report_min_share < 0 or args.report_min_share >= 1:
        raise UserFixableError("--report-min-share is a share of the region (0 to 1), e.g. 0.001")
    layer = args.layer or args.model
    ds, df, inputs = S.load_for(args, [layer] if layer else None)
    if df is None:   # --dry-run: the extraction commands were listed
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample, "commands": tools.commands_run()}
    S.require_molecules(ds, df, inputs)
    lid = df.attrs["layers"][0]
    names = _labels(ds, lid, labels)
    area_fns = _area_fns(args)
    if not area_fns:
        log.warning("no region polygon (-r): the whole Sample is one region, and every window with enough tokens "
                    "counts")
    out = tools.ensure_parent(args.out)
    pairs, wins, cons, infos, skipped = [], [], [], [], {}
    rois = list(dict.fromkeys(df["roi"].astype(str)))
    for roi in rois:
        g = df[df["roi"].astype(str) == roi]
        try:
            tokens, labs, tinfo = CX.tokens_from_molecules(g, lid, labels, soft=soft, pixel_um=args.pixel_um)
            pr, wt, info, ct = CX.region_tables(
                tokens, labs, roi=roi, radii=radii, window_um=args.window_um, pixel_um=args.pixel_um,
                expect=args.expect, area_fn=area_fns.get(roi), soft=soft, n_boot=args.boot, seed=args.seed,
                min_o=args.min_o, min_e=args.min_e, min_windows=args.min_windows, min_points=args.min_points,
                min_window_tokens=args.min_window_tokens, min_window_area=args.min_window_area,
                min_ci_windows=args.min_ci_windows, report_min_share=args.report_min_share,
                windows_table=args.windows_table, contacts=args.contacts_table,
                self_null=self_null or contacts_self)
        except CX.ColocInputError as e:
            if len(rois) == 1:
                raise UserFixableError(f"region {roi}: {e}") from e
            log.warning("region %s left out: %s", roi, e)
            skipped[roi] = str(e)
            continue
        if contacts_self:             # the self rows were made for the contacts table: not in the pairs table
            pr = pr[pr["a"] != pr["b"]].drop(columns=["null"]).reset_index(drop=True)
            info.pop("self_null", None)
        info.update(tinfo)
        infos.append(info)
        pairs.append(pr)
        if wt is not None:
            wins.append(wt)
        if ct is not None:
            cons.append(ct)
        note = "" if info["ci_reliable"] else (f" (fewer than {args.min_ci_windows}: the intervals are not "
                                               "reliable)")
        echo(f"{roi}: {info['molecules']} molecules, {info['pixels']} pixels, {info['labels_with_mass']} labels; "
             f"{info['windows_used']} of {info['windows']} windows used ({info['windows_outside_region']} mostly "
             f"outside the region, {info['windows_too_few_tokens']} with too few tokens){note}")
        if info["windows_too_few_labels"]:
            log.warning("region %s: %d of the windows used hold fewer than %d labels; the null says nothing there, "
                        "so they add to no pair", roi, info["windows_too_few_labels"], CX.QI_MIN_LABELS)
        if info["qi_fits_converged"] is not None and info["qi_fits_converged"] < 1:
            log.warning("region %s: %.1f%% of the null fits did not settle within %d rounds (windows where a label "
                        "has almost no partner); their expected counts are approximate", roi,
                        100 * (1 - info["qi_fits_converged"]), CX.IPF_MAX_ITER)
    if not pairs:
        raise UserFixableError("no region could be analysed: " + "; ".join(f"{k}: {v}" for k, v in skipped.items()))
    pt = pd.concat(pairs, ignore_index=True)
    pt.insert(3, "name_a", [names.get(a, a) for a in pt["a"]])
    pt.insert(4, "name_b", [names.get(b, b) for b in pt["b"]])
    pt["layer"], pt["sample"], pt["dataset"] = lid, ds.sample, ds.name
    outputs = [write_tsv(pt, f"{out}.pairs.tsv")]
    if args.windows_table:
        wt = pd.concat(wins, ignore_index=True) if wins else pd.DataFrame(columns=CX.WINDOW_COLS)
        outputs.append(write_tsv(wt, f"{out}.windows.tsv"))
    if args.contacts_table:
        ct = pd.concat(cons, ignore_index=True) if cons else pd.DataFrame(columns=CX.CONTACT_COLS)
        ct.insert(3, "name_a", [names.get(a, a) for a in ct["a"]])
        ct.insert(4, "name_b", [names.get(b, b) for b in ct["b"]])
        ct["layer"], ct["sample"], ct["dataset"] = lid, ds.sample, ds.name
        outputs.append(write_tsv(ct, f"{out}.contacts.tsv"))
    mode = "soft" if soft else "hard"
    gates = {"min_window_tokens": args.min_window_tokens, "min_window_area": args.min_window_area,
             "min_ci_windows": args.min_ci_windows, "min_points": args.min_points, "min_o": args.min_o,
             "min_e": args.min_e, "min_windows": args.min_windows}
    params = {"layer": lid, "labels": "all" if labels is None else labels, "mode": mode, "expect": args.expect,
              "engine": "grid", "radii": radii, "bands": [b["label"] for b in CX.band_list(radii)],
              "window_um": args.window_um, "pixel_um": args.pixel_um, "boot": args.boot, "seed": args.seed,
              "report_min_share": args.report_min_share, "bbox": args.bbox, "source": args.source,
              "route": inputs.get("route"), "gates": gates, "version": OLD_VERSION if old else CX.VERSION,
              "elapsed_s": round(time.time() - t0, 2)}
    if args.contacts_table:           # only then, so that a run without the option records what it did before
        params["contacts_table"] = f"{out}.contacts.tsv"
    if self_null:
        params["self_null"] = self_null
    if contacts_self:
        params["contacts_self_null"] = contacts_self
    notes = {"regions": infos, "regions_left_out": skipped, "joins": df.attrs.get("joins"),
             "reading": ["pairs are between different pixels: mass two labels share inside one pixel never counts",
                         "the null is fitted inside each window over every listed label and 'other'",
                         "a window counts when min_window_area of it lies inside the region polygon",
                         "windows are neighbouring tiles, not independent replicates: intervals are approximate"]}
    if self_null:
        notes["reading"].append(
            f"rows with a == b (null = {self_null}) say how much a label sits next to itself; they are on another "
            "scale than the rows of two labels and are not compared with them")
    prov = tools.write_provenance(out, kind=OLD_KIND if old else KIND, inputs=inputs, outputs=outputs,
                                  params=params, notes=notes)
    for o in outputs:
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "layer": lid, "mode": mode, "expect": args.expect,
            "route": inputs.get("route"), "radii": radii, "regions": [
                {k: i[k] for k in ("roi", "windows", "windows_used", "windows_outside_region",
                                   "windows_too_few_tokens", "ci_reliable", "labels_reported", "pixels")}
                for i in infos],
            "regions_left_out": skipped, "rows": int(len(pt)), "outputs": [str(o) for o in outputs],
            "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------------------------------------- calls

def run_calls(args):
    old = _old_name(args)
    try:
        soft = CX.read_pairs(args.soft)
        hard = CX.read_pairs(args.hard) if args.hard else None
        (soft, hard), renamed = CX.regions_apart([soft, hard])
        CX.one_layer([soft, hard])
    except FileNotFoundError as e:
        raise UserFixableError(f"no such pairs table: {e.filename}") from e
    except CX.ColocInputError as e:
        raise UserFixableError(str(e)) from e
    for what, t, want in (("SOFT", soft, "soft"), ("HARD", hard, "hard")):
        if t is not None and "mode" in t.columns and set(t["mode"].dropna()) - {want}:
            raise UserFixableError(f"the {what} table holds rows of mode {', '.join(sorted(set(t['mode'])))}: give "
                                   f"the table of `cartoagent coloc --{want}` there")
    if hard is None:
        log.warning("no hard-label table: no pair is testable, every row is 'estimate only'")
    if renamed:
        log.info("a region name stands for several Samples: shown as %s", ", ".join(renamed))
        alone = [r for r in dict.fromkeys(soft["roi"]) if hard is not None and r not in set(hard["roi"])]
        if alone:
            log.warning("the hard table has no region %s: its pairs are 'estimate only'", ", ".join(alone))
    disks = sorted({r for r in soft["radius"] if not r.startswith("ring:")}, key=float)
    rings = sorted({r for r in soft["radius"] if r.startswith("ring:")})
    try:
        if args.radius:
            radius = CX.band_label(args.radius)
        elif len(disks) == 1:
            radius = disks[0]
        else:
            raise UserFixableError(f"the table has the radii {', '.join(disks)}: say which with --radius")
        ring = CX.band_label(args.ring) if args.ring else next(
            (r for r in rings if r.startswith(f"ring:{radius}-")), None)
        if not 0 < args.replication_share <= 1 or args.min_testable < 1:
            raise UserFixableError("--replication-share is a share (above 0, up to 1) and --min-testable at least 1")
        calls, rep = CX.make_calls(soft, hard, args.focus, radius, ring, min_windows=args.min_windows,
                                   min_log2=args.min_log2_fold, min_share=args.min_share,
                                   share=args.replication_share, min_testable=args.min_testable)
    except CX.ColocInputError as e:
        raise UserFixableError(str(e)) from e
    # names and the layer, for the figure
    nm = {}
    if {"name_a", "name_b"} <= set(soft.columns):
        nm = {**dict(zip(soft["a"], soft["name_a"].astype(str))), **dict(zip(soft["b"], soft["name_b"].astype(str)))}
    for t in (calls, rep):
        t.insert(1, "focus_name", [nm.get(v, v) for v in t["focus"]])
        t.insert(3, "partner_name", [nm.get(v, v) for v in t["partner"]])
    if "layer" in soft.columns and soft["layer"].notna().any():
        calls["layer"] = str(soft["layer"].dropna().iloc[0])
    if tools.is_dry_run():
        echo(f"would write {args.out}.calls.tsv and {args.out}.replication.tsv")
        return {"dry_run": True, "focus": str(args.focus), "radius": radius, "ring": ring}
    out = tools.ensure_parent(args.out)
    outputs = [write_tsv(calls, f"{out}.calls.tsv"), write_tsv(rep, f"{out}.replication.tsv")]
    rules = {"min_windows": args.min_windows, "min_log2_fold": args.min_log2_fold, "min_share": args.min_share,
             "replication_share": CX.share_text(args.replication_share), "min_testable": args.min_testable}
    tables = str(args.soft).split(",") + (str(args.hard).split(",") if args.hard else [])
    # names written by a run of `coloc` with --draft-names stay draft here: say so, for `plot coloc` and the Report
    names_note = source_names_note(tables)
    params = {"focus": str(args.focus), "radius": radius, "ring": ring, "rules": rules}
    if names_note:
        params["names_note"] = names_note
    if renamed:
        params["regions_by_sample"] = renamed
    n_samples = len(CX.sample_ids(soft))        # 0: the tables do not say
    # the pairs tables read, as every command names its input files (inputs.files: each one hashed in the Record)
    prov = tools.write_provenance(out, kind=OLD_CALLS_KIND if old else CALLS_KIND,
                                  inputs={"files": [{"file": f} for f in tables]},
                                  outputs=outputs, params=params, notes={"rules": CALLS_DESCRIPTION})
    n_rep = int(rep["replicated"].sum())
    echo(f"focus {args.focus}, {radius} um disk" + (f", {ring[5:]} um ring" if ring else "") + f": {len(rep)} "
         f"partners in {calls['roi'].nunique()} regions"
         + (f" ({n_samples} Sample{'' if n_samples == 1 else 's'})" if n_samples else "") + f"; replicated: {n_rep}")
    for r in rep[rep["replicated"]].itertuples(index=False):
        ring_txt = f"; ring {r.ring_text}" if ring else ""
        echo(f"  {r.partner} {r.partner_name}: {r.disk_text} (median fold x{r.median_fold_testable:.2f}){ring_txt}")
    for o in outputs:
        echo(str(o))
    return {"focus": str(args.focus), "radius": radius, "ring": ring, "rules": rules, "partners": int(len(rep)),
            "regions": int(calls["roi"].nunique()), "samples": n_samples or None, "regions_by_sample": renamed or None,
            "replicated": [str(p) for p in rep[rep["replicated"]]["partner"]],
            "status_counts": {k: int(v) for k, v in calls["status"].value_counts().items()},
            "names_note": names_note, "outputs": [str(o) for o in outputs],
            "provenance": str(prov) if prov else None}
