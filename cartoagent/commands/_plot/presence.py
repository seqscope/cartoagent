"""`cartoagent plot presence`: enriched factor x bed pairs by presence label, and the core genes of chosen pairs.

    cartoagent plot presence PAIR_VERDICTS.tsv [--enrich X] [--pair BED:K ...] [--ref-line X] -o PREFIX

Input: the home check's pair_verdicts.tsv (`tissue-domains` home step: factor, bed, enrichment, verdict,
presence_v1, evidence_genes, v1_genes, rung2_genes, rung1_all, payload).

- screen: the pairs at enrichment >= X (what a plain enrichment screen would accept; a baseline, not a gate),
  counted by their presence rule v1 label: program supported, genes only, no qualifying core evidence,
  unassessable, other. X has no default (it was inherited on one dataset): --enrich, or presence.enrich_min in a
  Parameter file; without either the screen exits 4 (with --pair alone only the pairs are drawn).
- pair (--pair BED:K, repeatable): one panel per pair with each core gene's fold in the bed, coloured by its band,
  and its own rule-v1 pass line as a tick; the title gives the pair's presence label ('genes only: <its evidence
  genes, read from the table>'). An optional dotted reference line (--ref-line, or presence.record_pass_line) is
  drawn only when given.

Figure words are the rule-v1 labels of the presence_v1 column; a table without it (a pre-v1 table) exits 4: its
codes are never mapped to v1 words. Writes PREFIX.presence.screen.{pdf,png,tsv,caption.md,message.md} and
PREFIX.presence.pair.{pdf,png,caption.md,message.md}, each with .plot.provenance.json.

Ported from the earlier analysis code (screen, pair, the band and carrier parsers) without its pre-v1 words;
see PROVENANCE.tsv.
"""

import csv
import logging
import math
import re
from pathlib import Path

from cartoagent import params, plotting as P
from cartoagent.annotate import markerref as M
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KIND = "presence"
LABELS = tuple(M.PRESENCE_LIGHTS)        # program supported, genes only, no qualifying core evidence, unassessable
OTHER = "other"
NEED = ("factor", "bed", "enrichment", "verdict")
LIGHT_HEX = {"green": "#009E73", "amber": "#E69F00", "red": "#D55E00", "grey": "#8C8C8C"}
OTHER_HEX = "#C8C8C8"
BAND_HEX = {"pass": "#009E73", "fail": "#D55E00", "scatter-fail": "#D55E00", "middle": "#F0E442"}
GENES_SHOWN = 8                          # CONVENTION: core genes drawn per pair (a display cut, as the earlier analysis)
ENRICH_HELP = ("the enrichment at which a plain screen calls a pair enriched (a baseline, not a gate). No default: "
               "the earlier analysis used 2 on one mouse pup Xenium dataset (INHERITED there from the home check's enr_bar, "
               "never calibrated); give it, or presence.enrich_min in --params")
_LINE = re.compile(r"^(?P<gene>[^:]+):(?P<band>[A-Za-z_-]+)@(?P<line>[-\d.einfa]+)$")
_GENE = re.compile(r"^(?P<gene>[^:]+):(?P<band>[A-Za-z_-]+)(?:\((?P<comp>[-\d.na]+)x,(?P<raw>[-\d.na]+)xraw,"
                   r"(?P<hex>[-\d.na]+)/hex,n=(?P<n>[-\d.na]+)\))?$")
_CARRIER = re.compile(r"([^\s,()]+)\(owner F(\d+) ([\d.]+)\)")


class PresenceError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


# ---------------------------------------------------------------- reading the table

def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return float("nan")


def read(path):
    """The rows of a pair_verdicts table (dicts of strings). Missing columns refuse."""
    p = Path(path)
    if not p.is_file():
        raise PresenceError(f"verdict table not found: {p}")
    with open(p, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    if not rows:
        raise PresenceError(f"{p}: no row")
    miss = [c for c in NEED if c not in rows[0]]
    if miss:
        raise PresenceError(f"{p}: needs columns {list(NEED)} (the home check's pair_verdicts table); missing {miss}")
    return rows


def label(row, genes=True):
    """The rule-v1 figure word of a pair_verdicts row: its presence_v1 label; 'genes only' carries its evidence
    genes from the table ('genes only: A, B') when genes; any other value -> 'other'. A row without presence_v1 (a
    pre-v1 table) refuses: pre-v1 codes are not mapped to v1 words."""
    p = (row.get("presence_v1") or "").strip()
    if not p:
        raise PresenceError(f"pair F{row.get('factor')} x {row.get('bed')}: no presence_v1 (a pre-v1 table): "
                            "run the home check again (rule v1); pre-v1 codes are never mapped to presence labels")
    if p not in LABELS:
        return OTHER
    ev = ", ".join(g.strip() for g in (row.get("evidence_genes") or "").split(",") if g.strip())
    return f"genes only: {ev}" if p == "genes only" and genes and ev else p


def lines(field):
    """v1_genes ('gene:band@line;...') -> {gene: pass line} (the capped line each core gene was banded at)."""
    out = {}
    for tok in filter(None, (field or "").split(";")):
        m = _LINE.match(tok.strip())
        if not m:
            raise PresenceError(f"v1_genes token {tok!r} is not 'gene:band@line'")
        out[m["gene"]] = _num(m["line"])
    return out


def genes(field):
    """rung2_genes -> [(gene, band, composition fold, raw fold, molecules per hexagon, count)]."""
    out = []
    for tok in filter(None, (field or "").split(";")):
        m = _GENE.match(tok.strip())
        if not m:
            raise PresenceError(f"rung2_genes token {tok!r} is not 'gene:band(comp x,raw xraw,d/hex,n=c)'")
        out.append((m["gene"], m["band"], _num(m["comp"]), _num(m["raw"]), _num(m["hex"]), _num(m["n"])))
    return out


def carriers(payload):
    """A 'borrowed carriers' payload -> [(gene, owner factor, owner share)]; [] for anything else."""
    p = payload or ""
    return [(g, int(o), float(s)) for g, o, s in _CARRIER.findall(p)] if "borrowed carriers" in p else []


def screen(rows, enrich_min):
    """{label: count} of the pairs at enrichment >= enrich_min (the plain-screen baseline, not a gate), by presence
    label (rule v1), plus 'other' and 'total'."""
    if isinstance(enrich_min, bool) or not isinstance(enrich_min, (int, float)) or not math.isfinite(enrich_min):
        raise PresenceError(f"enrichment baseline must be a finite number, got {enrich_min!r}")
    out = {w: 0 for w in list(LABELS) + [OTHER]}
    for r in rows:
        if _num(r["enrichment"]) >= enrich_min:
            out[label(r, genes=False)] += 1
    out["total"] = sum(out.values())
    return out


def pair(rows, factor, bed):
    """One pair's record: factor, bed, enrichment, verdict (the record code), word (its presence label), owned
    (rung1_all), genes, lines (v1 pass lines) and carriers."""
    f = str(factor).lstrip("Ff")
    hit = [r for r in rows if str(r["factor"]).lstrip("Ff") == f and r["bed"] == bed]
    if not hit:
        raise PresenceError(f"no pair F{f} x {bed} in the table")
    r = hit[0]
    return dict(factor=f, bed=bed, enrichment=_num(r["enrichment"]), verdict=r["verdict"], word=label(r),
                presence=(r.get("presence_v1") or "").strip(), owned=_num(r.get("rung1_all")),
                genes=genes(r.get("rung2_genes")), lines=lines(r.get("v1_genes")), carriers=carriers(r.get("payload")))


def parse_pair(spec):
    """'BED:K' -> (bed, K)."""
    bed, _, k = str(spec).strip().rpartition(":")
    if not bed or not k.lstrip("Ff").isdigit():
        raise PresenceError(f"--pair {spec!r}: give BED:K, e.g. T3:12")
    return bed, k.lstrip("Ff")


# ---------------------------------------------------------------- figures

def _color(word):
    return LIGHT_HEX[M.PRESENCE_LIGHTS[word]] if word in M.PRESENCE_LIGHTS else OTHER_HEX


def draw_screen(counts, enrich_min, args):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    fs = args.font_size
    words = list(LABELS) + [OTHER]
    n = counts["total"]
    left, bottom, w, row = 40.0, 10.0, 50.0, 5.0
    h = row * len(words)
    fig = plt.figure(figsize=P.mm(left + w + 14, bottom + h + 14))
    ax = P.add_axes_mm(fig, left, bottom, w, h)
    vals = [counts[k] for k in words]
    ax.barh(range(len(words)), vals, color=[_color(k) for k in words], height=0.7)
    top = max(vals + [1])
    for i, v in enumerate(vals):
        ax.text(v + top * 0.02, i, str(v), va="center", ha="left", fontsize=fs)
    ax.set_yticks(range(len(words)), words)
    ax.invert_yaxis()
    ax.set_xlim(0, top * 1.18)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel("factor x bed pairs")
    sup = counts["program supported"]
    sub = (f"{sup} of {n} ({100 * sup / n:.0f}%) program supported" if n else "no pair reaches the baseline")
    ax.set_title(PL.title_of(args, f"{n} pairs at enrichment >= {enrich_min:g}\n{sub}"), fontsize=fs + 0.5, loc="left")
    return fig, sub


def draw_pairs(ps, ref_line, args):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, NullFormatter
    fs = args.font_size
    pw, ph, gap, left = 42.0, 4.5 * GENES_SHOWN, 22.0, 22.0
    fig = plt.figure(figsize=P.mm(left + len(ps) * (pw + gap), ph + 22))
    drawn_ref = not params.is_unmeasured(ref_line)
    for j, p in enumerate(ps):
        ax = P.add_axes_mm(fig, left + j * (pw + gap), 10.0, pw, ph)
        g = p["genes"][:GENES_SHOWN]
        if not g:
            ax.text(0.5, 0.5, "no core gene in the table", ha="center", va="center", transform=ax.transAxes,
                    fontsize=fs)
            ax.set_xticks([])
            ax.set_yticks([])
        else:
            seen = [x[2] for x in g if x[2] == x[2] and x[2] > 0] + [v for v in p["lines"].values()
                                                                    if v == v and v > 0]
            if drawn_ref and float(ref_line) > 0:
                seen.append(float(ref_line))
            lo, hi = (min(seen) / 2, max(seen) * 2) if seen else (0.01, 10.0)
            vals = [x[2] if x[2] == x[2] and x[2] > 0 else lo for x in g]   # not measured: an empty bar
            ax.barh(range(len(g)), [v - lo for v in vals], left=lo,
                    color=[BAND_HEX.get(x[1], P.MUTED) for x in g], height=0.7)
            if drawn_ref:
                ax.axvline(float(ref_line), ls=":", color=P.INK, lw=0.6)
            for i, x in enumerate(g):            # rule v1: each gene's own pass line, a tick per bar
                ln = p["lines"].get(x[0])
                if ln is not None and ln == ln and ln > 0:
                    ax.plot([ln, ln], [i - 0.4, i + 0.4], color=P.INK, lw=1.2)
            ax.set_xscale("log")
            ax.set_xlim(lo, hi)
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.set_yticks(range(len(g)), [x[0] for x in g])
            ax.invert_yaxis()
            ax.set_xlabel("fold in the bed (tick: the gene's pass line" + (f"; dotted: {float(ref_line):g}x"
                                                                           if drawn_ref else "") + ")")
        word = p["word"] if len(p["word"]) <= 48 else p["word"][:45] + "..."
        ax.set_title(f"F{p['factor']} in {p['bed']}: {p['enrichment']:.1f}x\n{word}", fontsize=fs, loc="left")
    return fig


def _write_text(prefix, cap, msg):
    out = []
    for suf, text in (("caption.md", cap), ("message.md", msg)):
        q = Path(f"{prefix}.{suf}")
        q.write_text(text + "\n", encoding="utf-8")
        out.append(str(q))
    return out


def run(args):
    PL._start(args)
    path = args.inputs[0]
    pr = params.from_args(args)
    pairs = [parse_pair(s) for s in args.pair]
    enrich = pr.get(KIND, "enrich_min", flag="--enrich", default=params.UNMEASURED if pairs else params.REQUIRED)
    ref_line = pr.get(KIND, "record_pass_line", flag="--ref-line", default=params.UNMEASURED)
    rows = read(path)
    base = PL._out_prefix(args, KIND, path)
    texts, res = [], {}
    if not params.is_unmeasured(enrich):
        counts = screen(rows, float(enrich))
        fig, sub = draw_screen(counts, float(enrich), args)
        prefix = f"{base}.screen"
        paths = PL._finish(fig, prefix, args, {"table": str(path)}, {"enrich_min": float(enrich),
                                                                     "gates": pr.report()}, {"counts": counts})
        if paths:
            tsv = Path(f"{prefix}.tsv")
            with open(tsv, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh, delimiter="\t", lineterminator="\n")
                w.writerow(["presence", "light", "pairs"])
                for k in list(LABELS) + [OTHER]:
                    w.writerow([k, M.PRESENCE_LIGHTS.get(k, ""), counts[k]])
            n = counts["total"]
            cap = (f"Factor x bed pairs of the home check at enrichment >= {float(enrich):g} ({n} pairs): what a "
                   "plain enrichment screen would accept, split by the presence rule v1 label (program supported, "
                   "genes only, no qualifying core evidence, unassessable; other = declared ambient or unlabelled). "
                   f"The enrichment baseline is not a gate. Counts are read from {Path(path).name}.")
            texts += [str(tsv)] + _write_text(prefix, cap, f"Of {n} enriched pairs, {sub}.")
        res["screen"] = counts
    else:
        log.info("no enrichment baseline (--enrich or presence.enrich_min): the screen is not drawn")
    if pairs:
        ps = [pair(rows, k, bed) for bed, k in pairs]
        fig = draw_pairs(ps, ref_line, args)
        prefix = f"{base}.pair"
        paths = PL._finish(fig, prefix, args, {"table": str(path)},
                           {"pairs": [f"{b}:{k}" for b, k in pairs], "gates": pr.report()},
                           {"pairs": [{k: p[k] for k in ("factor", "bed", "enrichment", "presence", "word")}
                                      for p in ps]})
        if paths:
            cap = ("Core genes of " + ", ".join(f"factor {p['factor']} in bed {p['bed']}" for p in ps) + ": each "
                   "bar is the gene's fold in the bed (composition), coloured by its band (green pass, vermilion "
                   "fail, yellow middle, grey not measured); a black tick marks the gene's own rule-v1 pass line. "
                   "Titles give the enrichment and the presence label; 'genes only' lists its evidence genes from "
                   "the table." + (f" Dotted line: the reference at {float(ref_line):g}x."
                                   if not params.is_unmeasured(ref_line) else ""))
            msg = "; ".join(f"F{p['factor']} in {p['bed']}: {p['word']}" for p in ps) + "."
            texts += _write_text(prefix, cap, msg)
        res["pairs"] = [{k: p[k] for k in ("factor", "bed", "enrichment", "verdict", "presence", "word", "owned",
                                           "carriers")} | {"genes": [list(g[:3]) for g in p["genes"]],
                                                          "lines": p["lines"]} for p in ps]
    return PL._result(args, KIND, texts=texts, gates=pr.report(), **res)


def register(sub):
    p = sub.add_parser(
        KIND, help="enriched factor x bed pairs by presence label (screen), and the core genes of chosen pairs",
        description="Read the home check's pair_verdicts table. The screen counts the pairs at enrichment >= "
                    "--enrich (a plain-screen baseline, not a gate) by their presence rule v1 label (program "
                    "supported, genes only, no qualifying core evidence, unassessable). --pair BED:K draws each "
                    "pair's core genes: fold in the bed, band colour, the gene's own pass line. A table without "
                    "presence_v1 (pre-v1) exits 4. Writes PREFIX.presence.screen.* and PREFIX.presence.pair.* "
                    "(pdf, png, caption.md, message.md, plot.provenance.json; the screen also a .tsv).")
    p.add_argument("inputs", nargs=1, metavar="PAIR_VERDICTS.tsv", help="the home check's pair_verdicts.tsv")
    p.add_argument("--enrich", type=float, default=None, help=ENRICH_HELP)
    p.add_argument("--pair", action="append", default=[], metavar="BED:K",
                   help="draw this pair's core genes (bed id, factor K), e.g. T3:12. Repeatable: one panel each")
    p.add_argument("--ref-line", type=float, default=None,
                   help="draw a dotted reference fold on the pair panels (optional; none by default; or "
                        "presence.record_pass_line in --params). The rule-v1 pass lines come from the table")
    p.add_argument("--out", "-o", help="output prefix (default: the input without .tsv)")
    p.add_argument("--title", help="screen title (default: the count and the baseline)")
    p.add_argument("--font-size", type=float, default=P.FONT_SIZE, help=f"base font size in pt [{P.FONT_SIZE}]")
    p.add_argument("--dpi", type=int, default=300, help="PNG resolution [300]")
    PL.T.add_options(p)
    params.add_params_arg(p)
    p.set_defaults(func=run)
