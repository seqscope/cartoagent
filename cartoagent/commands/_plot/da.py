"""`cartoagent plot da`: strip plots of per-Sample Factor shares by group, from `cartoagent da samples`.

    cartoagent plot da OUT.da.tsv [--factors K,K | --top 12] [--contrast A_vs_B] [--pairs] [--ncol 4] [-o PREFIX]

Input: <out>.da.tsv (or <out>.da.shares.tsv) of `da samples`; the per-Sample shares are read from the
<out>.da.shares.tsv beside it. One small panel per Factor: one dot per Sample (its share of the Sample's mass, in %),
groups along x in the order of the analysis with n under each, a bar at each group median, and the contrast's
log2 fold of medians and q printed above (read from the table: plotting computes no statistics). Factors: --factors,
else the --top Factors of the contrast by q (descriptive runs: flagged first), then by |log2 fold|. --pairs joins
the two Samples of each pair (the --pair-by field) with a grey line. Writes <prefix>.da.pdf/.png, a
<prefix>.da.caption.md that describes what is drawn, and <prefix>.da.plot.provenance.json.
"""

import json
import logging
import re
from pathlib import Path

from cartoagent import figure_commands as FC
from cartoagent import samplestats as SS
from cartoagent.cli import echo
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

KIND = "da"
# What the figure shows and its drawing are cartoagent-lite's (cartoagent_lite/samples.py: group_order,
# pick_contrast, pick_factors, stat_text, draw_strips, strip_caption; docs/adr/0022-cartoagent-lite-is-the-base.md).
_S = SS._S
GROUP_COLORS = _S.GROUP_COLORS
PANEL_W_PER_GROUP = _S.PANEL_W_PER_GROUP   # mm
PANEL_H = _S.PANEL_H                       # mm
group_order = _S.group_order
stat_text = _S.stat_text
_jitter = _S._jitter


def register(sub):
    p = sub.add_parser(
        KIND, help="strip plots of per-Sample Factor shares by group (from `da samples`)",
        description="Draw a `cartoagent da samples` result: one panel per Factor with one dot per Sample (its "
                    "share of the Sample's mass), groups in the analysis order with n, a bar at each group "
                    "median, and the contrast's log2 fold of medians and q from the table. Writes "
                    "<prefix>.da.pdf/.png, <prefix>.da.caption.md and <prefix>.da.plot.provenance.json.",
        **FC.help_example("plot da"))
    PL._common(p, KIND, in_help="<out>.da.tsv (or <out>.da.shares.tsv) from `cartoagent da samples`; the "
                                "<out>.da.shares.tsv beside it supplies the per-Sample shares")
    p.add_argument("--factors", help="comma list of Factor ids to draw, in this order (default: --top)")
    p.add_argument("--top", type=int, default=12,
                   help="without --factors: the Factors with the smallest q in --contrast (descriptive: flagged "
                        "first), then the largest |log2 fold| (default 12)")
    p.add_argument("--contrast", help="contrast A_vs_B whose log2 fold and q are printed and rank the Factors "
                                      "(default: first group vs last group)")
    p.add_argument("--pairs", action="store_true", help="join the two Samples of each pair (the --pair-by field)")
    p.add_argument("--ncol", type=int, default=4, help="panels per row (default 4)")
    p.add_argument("--log-y", action="store_true", help="log10 y axis (shares spanning several orders)")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- data

def _stem(path):
    s = re.sub(r"\.tsv(\.gz)?$", "", str(path))
    return re.sub(r"\.da(\.shares)?$", "", s)


def read_inputs(path):
    """(contrast table or None, shares table, stem) from a .da.tsv or .da.shares.tsv path."""
    stem = _stem(path)
    shares_p = Path(f"{stem}.da.shares.tsv")
    da_p = Path(f"{stem}.da.tsv")
    if not Path(path).exists():
        raise UserFixableError(f"input not found: {path}")
    if not shares_p.exists():
        raise UserFixableError(f"{shares_p} not found: `plot da` needs the per-Sample shares written by "
                               "`cartoagent da samples` beside the .da.tsv")
    shares = read_tsv(shares_p, dtype={"sample": str, "group": str, "pair": str, "unit": str})
    need = {"sample", "group", "group_rank", "K", "name", "share_pct"}
    miss = need - set(shares.columns)
    if miss:
        raise UserFixableError(f"{shares_p}: not a da shares table, missing {sorted(miss)}")
    tab = read_tsv(da_p, dtype={"group_a": str, "group_b": str}) if da_p.exists() else None
    return tab, shares, stem


def pick_contrast(tab, order, want=None):
    try:
        return _S.pick_contrast(tab, order, want)
    except ValueError as e:
        raise UserFixableError(f"--{e}") from None


def pick_factors(tab, shares, contrast, factors=None, top=12):
    want = None
    if factors:
        try:
            want = [int(x) for x in factors.split(",") if x.strip()]
        except ValueError:
            raise UserFixableError(f"--factors takes Factor ids K,K, got '{factors}'") from None
        bad = [k for k in want if k not in {int(k) for k in shares["K"]}]
        if bad:
            raise UserFixableError(f"--factors {bad} not in the table")
    return _S.pick_factors(tab, shares, contrast, want, top)


def _read_prov(stem):
    p = Path(f"{stem}.da.provenance.json")
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- figure

def draw(shares, factors, order, stats_by_k, args, labels):
    return _S.draw_strips(shares, factors, order, labels, stats_by_k, pairs=args.pairs, ncol=args.ncol,
                          log_y=args.log_y, width=args.width, font_size=args.font_size, title=args.title)


def caption(order, contrast, tab, shares, prov, factors, test, names_note):
    group_by = ((prov.get("params") or {}).get("group_by")) or "group"
    return _S.strip_caption(order, contrast, tab, shares, factors, test, group_by, names_note)


def run(args):
    PL._start(args)
    if len(args.inputs) != 1:
        raise UserFixableError("plot da draws one `da samples` result: give one .da.tsv")
    if args.top < 1 or args.ncol < 1:
        raise UserFixableError("--top and --ncol must be at least 1")
    tab, shares, stem = read_inputs(args.inputs[0])
    shares["K"] = shares["K"].astype(int)
    if tab is not None:
        tab["K"] = tab["K"].astype(int)
    order = group_order(shares)
    shares = shares[shares["group"].isin(order)]
    contrast = pick_contrast(tab, order, args.contrast)
    factors = pick_factors(tab, shares, contrast, args.factors, args.top)
    names = dict(zip(shares["K"].astype(int), shares["name"].astype(str)))
    labels = {k: PL._lab(args, k, names.get(k, str(k))) for k in factors}
    stats_by_k = {k: stat_text(tab, contrast, k) for k in factors}
    prov = _read_prov(stem)
    test = None if tab is None else str(tab["test"].iloc[0]) if "test" in tab.columns and len(tab) else None
    names_note = (prov.get("notes") or {}).get("names_note")
    fig = draw(shares, factors, order, stats_by_k, args, labels)
    prefix = PL._out_prefix(args, KIND, f"{stem}.da.tsv")
    params = {"factors": factors, "contrast": contrast, "order": order, "pairs": args.pairs, "log_y": args.log_y}
    notes = {"test": test, "names_note": names_note}
    paths = PL._finish(fig, prefix, args, {"table": str(args.inputs[0]), "shares": f"{stem}.da.shares.tsv"},
                       params, notes)
    cap = None
    if paths:
        cap = Path(f"{prefix}.caption.md")
        cap.write_text(caption(order, contrast, tab, shares, prov, factors, test, names_note))
        echo(str(cap))
    return PL._result(args, KIND, factors=factors, contrast=contrast, order=order,
                      caption=str(cap) if cap else None)
