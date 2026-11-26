"""Multi-method marker dot plot with gene themes (`cartoagent plot dotplot`): metrics and drawing.

One block of rows per method (an annotation layer of one Sample in one scope: the whole Sample, an ROI, pooled
ROIs), genes in columns grouped into themes. For gene g and row label k of a method:

- size = share_within_method = c_gk / c_g, the share of the gene's molecules (within the method and scope) held by
  label k; c_g sums over ALL labels of the method, shown or not. Dot area ~ sqrt(share) by default (the manuscript
  convention; plotting.dot_matrix scale 'sqrt'), ~ share with scale 'linear'. Size legend 5/10/20/50/100%.
- colour = log2_enrichment of g in k against the other labels of the same method: log2(fold change) of punkst
  de-chisq 1-vs-rest (a `cartoagent markers` table) where punkst reports (g, k); otherwise the pseudobulk rate
  ratio log2[((c_gk + 0.5) / (N_k + 0.5)) / ((c_g - c_gk + 0.5) / (N - N_k + 0.5))], a descriptive ratio, not a
  test. RdBu_r, clipped at +-vlim (default 6). Lumped rows ('All other ...', label groups) always take the ratio.
- nothing is scaled across methods: every block's numbers come from its own pseudobulk.

Python here only sums and divides pseudobulk counts; the statistic (fold change) comes from punkst.

Tidy table (TIDY_COLS first, then detail columns): one row per block x row label x gene, in display order (blocks,
rows within a block, genes theme-contiguous). `plot_dotplot` draws a figure from such a table, so a tidy table
written by any route (or edited by hand) can be redrawn.

Ported from miniagent (use-cases/ficture2/fig5-crc-subcellular/script/dotplot_r7_fig2style.py, the parametrised
copy of the Fig. 2b dot plot results/fig2/script/items/dotplots.py, and the 'All other programs' row of
use-cases/ficture2/fig4-crc-platforms/script/r6b_cycle_dotplot.py); geometry, fonts and legends follow it. Dots
are drawn with plotting.dot_matrix (cell-centred coordinates), then resized to the source's dot size (a 100% dot is
S_MAX = 56 pt^2 at a 2.9 mm cell, scaled with the cell). Rows are drawn by their label text, so labels within a
block must differ (check_tidy).
"""

from __future__ import annotations

import logging
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import plotting as P
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

TIDY_COLS = ["block", "label", "colour", "gene", "theme", "share_within_method", "log2_enrichment"]
DETAIL_COLS = ["layer", "K", "members", "count", "gene_total", "label_total", "method_total", "per_10k",
               "enrichment_source", "log2_fold_change_punkst", "log2_rate_ratio_pseudobulk"]
SHARE_REF = (0.05, 0.10, 0.20, 0.50, 1.00)   # size legend steps
VLIM = 6.0                                   # colour limit of log2 enrichment (values beyond take the end colours)
CELL_MM = 2.9                                # mm per gene column / label row
S_MAX = 56.0                                 # source: scatter size (pt^2) of a 100% dot at a 2.9 mm cell
DOT_FILL = math.sqrt(S_MAX) / 72 * 25.4 / CELL_MM   # 100% dot diameter / cell (~0.91; dot_matrix's own is 0.95)
PSEUDO = 0.5                                 # pseudocount of the pseudobulk rate ratio
OTHER_K = -2                                 # K of the lumped 'All other ...' row
OTHER_TOKEN = "others"                       # --rows token for that row
EDGE = "#555555"                             # dot and legend-dot outline
CHIP_EDGE = "#333333"                        # colour chip outline
SEP = "#c8c8c8"                              # theme separators
BRACKET = "#333333"                          # theme brackets
SIZE_TITLE = "Share of gene's\nmolecules\n(within method)"
# the colour-bar title: "log" with a subscript 2 (mathtext, set in the text font by \mathregular)
CBAR_TITLE = "log$_\\mathregular{2}$ enrichment\nvs other labels\n(within method)"
MINUS = "−"                             # a true minus sign in the colour-bar tick labels
ROW_PAD_MM = 9 / 72 * 25.4                   # row names end this far left of the plot (their tick pad, 9 pt)
TITLE_ALIGNS = ("left", "right")             # block titles: from the figure's left edge, or ending at the row names
SRC_PUNKST = "punkst_fold_change"
SRC_RATIO = "pseudobulk_rate_ratio"


# ---------------------------------------------------------------- inputs

def _k(c):
    """Column label -> int K when it is one (pseudobulk columns '0'..'n-1'), else the string."""
    s = str(c).strip()
    return int(s) if re.fullmatch(r"-?\d+", s) else s


def read_pseudobulk(paths):
    """Gene x label counts from one or several pseudobulk tables (`cartoagent pseudobulk`: gene 0 .. n-1; punkst
    `Feature 0 ..` copies and other gene-indexed tables also work: the first column is the gene). Several tables
    are summed (genes and labels outer-joined, missing = 0). Non-numeric columns are dropped; duplicate gene rows
    are summed. Columns are int K where the header is an integer."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    out = None
    for p in paths:
        if not Path(p).exists():
            raise UserFixableError(f"pseudobulk table not found: {p}")
        df = read_tsv(p)
        if df.shape[1] < 2:
            raise UserFixableError(f"{p}: not a pseudobulk table (expected gene followed by label columns)")
        gene_col = df.columns[0]
        df = df.set_index(df[gene_col].astype(str)).drop(columns=[gene_col])
        df = df.apply(pd.to_numeric, errors="coerce")
        df = df.loc[:, df.notna().any(axis=0)].fillna(0.0).astype(float)
        if df.shape[1] == 0:
            raise UserFixableError(f"{p}: no numeric label columns")
        df.columns = [_k(c) for c in df.columns]
        df = df.groupby(level=0).sum()
        out = df if out is None else out.add(df, fill_value=0.0)
    return out.fillna(0.0)


def layer_key(s):
    return str(s).strip().lower().replace("_", "-")


def read_markers(path, layer=None):
    """{(gene, K): fold_change} of a 1-vs-rest markers table (`cartoagent markers`, punkst de-chisq; columns K gene
    fold_change, optional layer). With a layer column, the rows of `layer` (any spelling; a table holding one layer
    is used for any block with a warning when the ids differ). Compare tables (`markers --compare/--rest`) are not
    1-vs-rest and are refused. The first row of a repeated (gene, K) wins."""
    if not Path(path).exists():
        raise UserFixableError(f"markers table not found: {path}")
    mk = read_tsv(path)
    need = [c for c in ("K", "gene", "fold_change") if c not in mk.columns]
    if need:
        raise UserFixableError(f"{path}: not a markers table, missing columns {need} (expected the "
                               "`cartoagent markers` table: layer K name rank gene fold_change ...)")
    if {"label_a", "label_b"} & set(mk.columns):
        raise UserFixableError(f"{path}: a compare table (`markers --compare/--rest`) is not a 1-vs-rest table; "
                               "give the 1-vs-rest markers table of the same scope")
    if layer is not None and "layer" in mk.columns:
        lays = list(dict.fromkeys(mk["layer"].astype(str)))
        sel = mk["layer"].astype(str).map(layer_key) == layer_key(layer)
        if sel.any():
            mk = mk[sel]
        elif len(lays) == 1:
            log.warning("%s: markers of layer '%s' used for block layer '%s'", path, lays[0], layer)
        else:
            raise UserFixableError(f"{path}: no rows of layer '{layer}' (have {', '.join(lays)})")
    out = {}
    for g, k, f in zip(mk["gene"].astype(str), mk["K"], mk["fold_change"]):
        try:
            key = (g, int(k))
        except (TypeError, ValueError):
            key = (g, str(k))
        if key not in out and pd.notna(f):
            out[key] = float(f)
    return out


TEXT_COLS = ("block", "label", "theme")      # columns whose text may hold a line break


def breaks_as_text(tab):
    """A copy of the table with every line break in a name written as the two characters \\n, so that each row
    of the saved table is one line (a line break inside a quoted field breaks simple readers)."""
    tab = tab.copy()
    for c in TEXT_COLS:
        if c in tab.columns:
            tab[c] = tab[c].map(lambda v: v.replace("\n", "\\n") if isinstance(v, str) else v)
    return tab


def text_as_breaks(tab):
    """The reverse of `breaks_as_text`, for a table read back with --tidy."""
    for c in TEXT_COLS:
        if c in tab.columns:
            tab[c] = tab[c].map(lambda v: v.replace("\\n", "\n") if isinstance(v, str) else v)
    return tab


def parse_genes(spec):
    """'THEME:G1,G2;THEME2:G3' -> [(theme, [genes])]. A part without 'THEME:' has the theme '' (no bracket)."""
    out = []
    for part in str(spec).split(";"):
        part = part.strip()
        if not part:
            continue
        theme, sep, genes = part.rpartition(":") if ":" in part else ("", "", part)
        gs = [g.strip() for g in genes.split(",") if g.strip()]
        if not gs:
            raise UserFixableError(f"--genes: theme '{theme}' lists no genes ('{part}')")
        out.append((theme.strip().replace("\\n", "\n"), gs))
    return _check_themes(out, "--genes")


def read_genes_tsv(path):
    """A TSV with `gene` and optional `theme` columns -> [(theme, [genes])] in file order (themes contiguous by
    first appearance)."""
    if not Path(path).exists():
        raise UserFixableError(f"--genes-tsv not found: {path}")
    t = read_tsv(path)
    if "gene" not in t.columns:
        raise UserFixableError(f"{path}: needs a `gene` column (and optionally `theme`)")
    themes = t["theme"].fillna("").astype(str) if "theme" in t.columns else pd.Series("", index=t.index)
    out = {}
    for g, th in zip(t["gene"].astype(str).str.strip(), themes.str.strip().str.replace("\\n", "\n", regex=False)):
        if g:
            out.setdefault(th, []).append(g)
    return _check_themes(list(out.items()), path)


def _check_themes(blocks, what):
    seen, dup = set(), []
    for _, gs in blocks:
        for g in gs:
            if g in seen:
                dup.append(g)
            seen.add(g)
    if dup:
        raise UserFixableError(f"{what}: gene(s) listed twice: {', '.join(dict.fromkeys(dup))}")
    if not seen:
        raise UserFixableError(f"{what}: no genes")
    return blocks


# ---------------------------------------------------------------- metrics

def method_metrics(pb, rows, genes, fold=None, pseudo=PSEUDO):
    """Per row x gene of one method (pb: gene x label counts of ONE method in ONE scope).

    rows: [{'K': row key, 'members': [label K, ...]}]; a row's counts are the sum of its members' columns (one
    label: members [K]; a label group or the lumped 'All other' row: several). fold: {(gene, K): punkst fold
    change}, used for single-label rows only. Returns a DataFrame row K gene count gene_total label_total
    method_total share_within_method per_10k log2_enrichment enrichment_source log2_fold_change_punkst
    log2_rate_ratio_pseudobulk, rows x genes in the given order; `row` is the row's position in `rows` (unique,
    unlike K: a group row's K may equal a label's). Genes absent from pb get NaN share and enrichment (no dot)."""
    fold = fold or {}
    gene_tot = pb.sum(axis=1)
    lab_tot = pb.sum(axis=0)
    N = float(lab_tot.sum())
    present = pd.Index(genes).isin(pb.index)
    cg = gene_tot.reindex(genes).fillna(0.0)
    recs = []
    for ri, r in enumerate(rows):
        mem = [m for m in r["members"] if m in pb.columns]
        c = pb[mem].sum(axis=1).reindex(genes).fillna(0.0) if mem else pd.Series(0.0, index=genes)
        nk = float(lab_tot[mem].sum()) if mem else 0.0
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.log2(((c + pseudo) / (nk + pseudo)) / ((cg - c + pseudo) / (N - nk + pseudo)))
        single = len(r["members"]) == 1 and r["K"] != OTHER_K
        for gi, g in enumerate(genes):
            fc = fold.get((g, r["members"][0])) if single else None
            lfc = math.log2(max(fc, 1e-9)) if fc is not None else np.nan
            ok = bool(present[gi])
            share = (c[g] / cg[g] if cg[g] > 0 else 0.0) if ok else np.nan
            rr = float(ratio[g]) if ok else np.nan
            recs.append({"row": ri, "K": r["K"], "gene": g, "count": float(c[g]) if ok else np.nan,
                         "gene_total": float(cg[g]) if ok else np.nan, "label_total": nk, "method_total": N,
                         "share_within_method": share,
                         "per_10k": (1e4 * c[g] / nk if nk > 0 else 0.0) if ok else np.nan,
                         "log2_enrichment": lfc if fc is not None else rr,
                         "enrichment_source": SRC_PUNKST if fc is not None else (SRC_RATIO if ok else ""),
                         "log2_fold_change_punkst": lfc, "log2_rate_ratio_pseudobulk": rr})
    return pd.DataFrame(recs)


def theme_of(gene_blocks):
    return {g: th for th, gs in gene_blocks for g in gs}


OTHER_MEASURES = ("A table with other measures (for example the share of all molecules in the region) cannot be "
                  "redrawn as a marker dot plot: compute it with --block.")
SHARE_TOL = 1e-4     # a share against count / gene_total (the table is written with 6 significant digits)
SUM_TOL = 1e-3       # the shares of one gene in one block against 1


def _members(v):
    return [x.strip() for x in str(v).split(",") if x.strip()]


def check_shares(tab, what="tidy table"):
    """The dot sizes are what the figure says they are: share_within_method = the share of the gene's molecules
    that the label holds within its method.

    - Every share lies in 0..1.
    - With the columns count and gene_total: share = count / gene_total (0 when the gene has no molecules).
    - Per block and gene the shares do not add up above 1, and add up to 1 when the block shows every molecule of
      the method: it has an 'All other ...' row (K = OTHER_K), or its rows' label_total add up to method_total.
      A gene without molecules in the method adds up to 0. A block whose rows share labels (a label that is also
      in a group row, known from the members column) counts molecules twice on purpose and is not summed.
    Genes absent from a block (empty share) are skipped."""
    share = pd.to_numeric(tab["share_within_method"], errors="coerce")

    def _where(i):
        return f"{tab['gene'].iloc[i]} in '{tab['label'].iloc[i]}' (block '{tab['block'].iloc[i]}')"

    off = np.flatnonzero(((share < -SHARE_TOL) | (share > 1 + SHARE_TOL)).to_numpy())
    if len(off):
        raise UserFixableError(f"{what}: share_within_method must lie between 0 and 1 (the share of a gene's "
                               f"molecules that one label holds), but it is {share.iloc[off[0]]:g} for "
                               f"{_where(off[0])}. {OTHER_MEASURES}")
    if {"count", "gene_total"} <= set(tab.columns):
        c = pd.to_numeric(tab["count"], errors="coerce")
        t = pd.to_numeric(tab["gene_total"], errors="coerce")
        want = (c / t).where(t > 0, 0.0)
        bad = np.flatnonzero((share.notna() & c.notna() & t.notna() & ((share - want).abs() > SHARE_TOL)).to_numpy())
        if len(bad):
            i = bad[0]
            raise UserFixableError(f"{what}: share_within_method is not count / gene_total in {len(bad)} row(s); "
                                   f"the first is {_where(i)}: {share.iloc[i]:g}, but {c.iloc[i]:g} / "
                                   f"{t.iloc[i]:g} = {want.iloc[i]:g}. {OTHER_MEASURES}")
    for b, tb in tab.assign(_share=share).groupby("block", sort=False):
        first = tb.drop_duplicates("label")
        if "members" in tb.columns:
            mem = [m for v in first["members"] for m in _members(v)]
            if len(mem) != len(set(mem)):
                continue
        sums = tb.groupby("gene", sort=False)["_share"].sum(min_count=1).dropna()
        over = sums[sums > 1 + SUM_TOL]
        if len(over):
            raise UserFixableError(f"{what}: in block '{b}' the shares of {over.index[0]} add up to "
                                   f"{over.iloc[0]:.3g}, more than 1. The rows of a block cannot hold more than all "
                                   f"of a gene's molecules. {OTHER_MEASURES}")
        whole = ((pd.to_numeric(first["K"], errors="coerce") == OTHER_K).any() if "K" in tb.columns
                 else first["label"].astype(str).str.startswith("All other").any())
        if not whole and {"label_total", "method_total"} <= set(tb.columns):
            lt = pd.to_numeric(first["label_total"], errors="coerce").sum()
            mt = pd.to_numeric(first["method_total"], errors="coerce").max()
            whole = bool(mt > 0 and abs(lt - mt) <= SUM_TOL * mt)
        if whole:
            short = sums[((sums - 1).abs() > SUM_TOL) & (sums > SUM_TOL)]
            if len(short):
                raise UserFixableError(f"{what}: in block '{b}' the shares of {short.index[0]} add up to "
                                       f"{short.iloc[0]:.3g}, not 1, although the block shows every label (or has "
                                       f"an 'All other ...' row). {OTHER_MEASURES}")
    return tab


def check_tidy(tab, what="tidy table"):
    """The tidy columns are present, the shares are shares within the method (check_shares), and each row of a
    block is one label text: rows are drawn by their label, so two rows reading the same (or one label x gene
    given twice) would be merged into one row."""
    miss = [c for c in TIDY_COLS if c not in tab.columns]
    if miss:
        raise UserFixableError(f"{what}: this is not a marker dot plot table: it has no column "
                               f"{', '.join(miss)} (the columns needed are {' '.join(TIDY_COLS)}). {OTHER_MEASURES}")
    lab = tab["label"].astype(str)
    dup = tab.assign(label=lab).duplicated(["block", "label", "gene"], keep=False)
    keys = [c for c in ("K", "members") if c in tab.columns]
    clash = []
    if keys:   # one label text standing for different rows (K / members) of a block
        kk = tab[keys].astype(str).agg("|".join, axis=1)
        n = pd.DataFrame({"block": tab["block"], "label": lab, "key": kk}).groupby(
            ["block", "label"], sort=False)["key"].nunique()
        clash = [f"{b}: {lbl}" for (b, lbl), v in n.items() if v > 1]
    if dup.any() or clash:
        which = clash or list(dict.fromkeys(f"{b}: {lbl}" for b, lbl in zip(tab.loc[dup, "block"], lab[dup])))
        raise UserFixableError(f"{what}: several rows of a block read the same label ({'; '.join(which[:5])}); "
                               "give each row its own label text (e.g. --label-mode K:name or members:name)")
    return check_shares(tab, what)


# ---------------------------------------------------------------- drawing

def _ordered(seq):
    return list(dict.fromkeys(seq))


class _Measure:
    """Text widths in mm at the output dpi (one probe figure for all measurements)."""

    def __init__(self):
        import matplotlib.pyplot as plt
        self.fig = plt.figure(figsize=(2, 1))
        self.r = self.fig.canvas.get_renderer()

    def __call__(self, s, fs, **kw):
        t = self.fig.text(0, 0, s, fontsize=fs, **kw)
        w = t.get_window_extent(renderer=self.r).width / self.fig.dpi * 25.4
        t.remove()
        return w

    def close(self):
        import matplotlib.pyplot as plt
        plt.close(self.fig)


HDR_MIN_FS = 4.6     # smallest theme header font (pt)
HDR_GAP_MM = 0.6     # least free space between neighbouring theme headers
HEADING_MODES = ("raise", "level")   # --theme-headings: raise a header that runs into another / keep all level
HDR_LEVEL_GAP_MM = 0.3   # least free space between level headers (about half a space at 6 pt)
# --theme-valign: edge = the lowest edge of each heading's letters on one line (as before); bottom = the last lines
# of all headings on one base line; top = the first lines on one base line
HEADING_VALIGNS = ("edge", "bottom", "top")
HEADING_WRAPS = ("auto", "none")    # --theme-wrap: wrap a heading wider than its columns / never wrap it


def _wrap_pieces(text):
    """A theme name cut where a line may break: at a space (the space is dropped) or after '/' (the '/' stays at
    the end of its line). [(piece, joiner to the next piece)]. A '/' standing alone ('A / B') stays with the word
    before it."""
    pieces = []
    for word in text.split():
        parts = [p for p in re.split(r"(?<=/)", word) if p]
        if word == "/" and pieces:
            prev, _ = pieces[-1]
            pieces[-1] = (prev + " /", " ")
            continue
        for i, part in enumerate(parts):
            pieces.append((part, "" if i < len(parts) - 1 else " "))
    return pieces


def wrap_heading(text, width_mm, fs, text_mm):
    """The lines of a theme heading that fill at most `width_mm` each (greedy; never shrunk). A piece that is
    wider than `width_mm` by itself gets a line of its own and stays wider."""
    lines, cur = [], ""
    for piece, joiner in _wrap_pieces(text):
        trial = cur + piece
        if cur and text_mm(trial.rstrip(), fs) > width_mm:
            lines.append(cur.rstrip())
            trial = piece
        cur = trial + joiner
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [text]


HDR_MAX_SHIFT = 0.5      # a level heading moves sideways by at most this share of its bracket (`span`, mm): its
#                          centre stays over its own columns
_WALL = 1e9              # weight of the plot's edges in _spread: they do not move (within 1e-3 mm)


def _spread(heads, gap, lo, hi):
    """Centres (mm) that keep neighbouring level headings `gap` apart, each moved sideways as little as possible
    (least squares over the moves, ordered: pool adjacent violators), so that a heading may lean over a neighbour
    that has room on one side only. The plot's edges (lo, hi mm; or a heading's own centred edge when that is
    already further out) do not move. None when that would move a heading by more than HDR_MAX_SHIFT of its
    bracket (`span`, mm: the centre of a heading stays over its own columns), or past an edge: the headings do
    not fit side by side."""
    if len(heads) < 2:
        return None
    left = min(lo, heads[0]["cx"] - heads[0]["w"] / 2)
    right = max(hi, heads[-1]["cx"] + heads[-1]["w"] / 2)
    # the items in order (position, weight, least distance to the previous one): left edge, headings, right edge
    items = [(left, _WALL, 0.0), (heads[0]["cx"], 1.0, heads[0]["w"] / 2)]
    items += [(b["cx"], 1.0, (a["w"] + b["w"]) / 2 + gap) for a, b in zip(heads, heads[1:])]
    items.append((right, _WALL, heads[-1]["w"] / 2))
    off, d = [], 0.0
    for _, _, dist in items:
        d += dist
        off.append(d)
    pools = []                                      # [weighted sum, weight, count]: y = x - offset, non-decreasing
    for (x, wt, _), o in zip(items, off):
        pools.append([(x - o) * wt, wt, 1])
        while len(pools) > 1 and pools[-2][0] / pools[-2][1] > pools[-1][0] / pools[-1][1]:
            s, wt2, c = pools.pop()
            pools[-1][0] += s
            pools[-1][1] += wt2
            pools[-1][2] += c
    fit = [s / wt for s, wt, c in pools for _ in range(c)]
    xs = [f + o for f, o in zip(fit, off)]
    if abs(xs[0] - left) > 1e-3 or abs(xs[-1] - right) > 1e-3:
        return None                                 # the headings are wider than the room between the edges
    xs = xs[1:-1]
    if any(abs(x - h["cx"]) > HDR_MAX_SHIFT * h["span"] + 1e-9 for h, x in zip(heads, xs)):
        return None
    return xs


def _level_headers(out, gene_blocks, cell, fs, text_mm, hdr_pad, wrap="auto"):
    """--theme-headings level: every header on the base line, in the font size given (never shrunk), centred over
    its columns. A header with its own line breaks keeps them. Any other header wider than its columns wraps (at
    spaces or after '/') onto as many lines as it needs, growing upward. A header that cannot be made as narrow as
    its columns (one long word over one or two columns) reaches over its neighbours' columns, and those
    neighbours wrap narrower to leave it room. When headings still run into each other, they move sideways (each
    so far that its centre stays over its own columns, never past the plot's edges; _spread), so that a heading leans over a
    neighbour that has room on one side only; the move is `shift_mm`. Fills `out` and returns [(header, the
    neighbour it ran into)] of the headers for which neither wrapping nor moving made room: they are to be
    raised, and the others are laid out without them. wrap 'none': no header is wrapped (a header keeps its own
    line breaks only)."""
    gap = HDR_LEVEL_GAP_MM + hdr_pad                # least free space between two neighbours
    n_cols = sum(len(gs) for _, gs in gene_blocks)
    drawn = n_cols / (n_cols + 0.2)                 # drawn mm per layout mm (plot_dotplot: xlim -0.1 .. n + 0.1)
    xs, heads = 0, []
    for th, gs in gene_blocks:
        x0, x1 = xs + 0.1, xs + len(gs) - 0.1
        xs += len(gs)
        if not th:
            continue
        given = "\n" in th
        fixed = given or wrap == "none"             # its lines are the ones in its name
        # the narrowest the header can be: its widest given line, or its widest piece between two break points
        need = max(text_mm(t, fs) for t in (th.split("\n") if fixed else [q for q, _ in _wrap_pieces(th)] or [th]))
        heads.append({"x0": x0, "x1": x1, "cx": ((x0 + x1) / 2 + 0.1) * cell, "text": th, "given": given,
                      "fixed": fixed,
                      "own": len(gs) * cell - gap,      # headers that keep to this width never meet
                      "need": need})

    def lay(h, width):
        h["lines"] = h["text"].split("\n") if h["fixed"] else wrap_heading(h["text"], width, fs, text_mm)
        h["w"] = max(text_mm(t, fs) for t in h["lines"])

    def arrange(low):
        """Lay the level headers out centred; returns the pairs of neighbours that run into each other."""
        for h in low:
            lay(h, max(h["own"], h["need"]))
        for i, h in enumerate(low):   # a neighbour reaches over this header's columns: wrap narrower for it
            if h["fixed"] or h["w"] > h["own"]:
                continue                            # its lines are fixed, or it is already as narrow as it can be
            room = min(2 * (abs(h["cx"] - o["cx"]) - gap) - o["w"] for o in low[max(i - 1, 0):i + 2] if o is not h) \
                if len(low) > 1 else h["w"]
            if room < h["w"]:
                lay(h, max(room, h["need"]))
        # (the layout's mm are a little wider than the drawn ones, by 1 / drawn: the axis spans the columns plus
        # 0.2; a plot of few columns can so draw two headings closer than laid out. Less than half the least
        # gap as drawn counts as running into each other too)
        return [(x, y) for x, y in zip(low, low[1:])
                if y["cx"] - y["w"] / 2 < x["cx"] + x["w"] / 2 + gap - 1e-6
                or y["cx"] * drawn - y["w"] / 2 < x["cx"] * drawn + x["w"] / 2 + gap / 2]

    def moves(low):
        """(headers as drawn, their moved centres or None): a whole space between the moved headings when there
        is room for it, else the least gap; measured as drawn, between the plot's edges."""
        true = [dict(h, cx=h["cx"] * drawn, span=(h["x1"] - h["x0"]) * cell * drawn) for h in low]
        return true, (_spread(true, HDR_GAP_MM + hdr_pad, 0.0, n_cols * cell)
                      or _spread(true, gap, 0.0, n_cols * cell))

    up = []
    while True:
        low = [h for h in heads if all(h is not u for u, _ in up)]
        hits = arrange(low)
        if not hits:
            break
        true, moved = moves(low)
        if moved is not None:                       # a heading leans over a neighbour that has room on one side
            for h, t, cx in zip(low, true, moved):
                h["shift"], h["cx"] = cx - t["cx"], cx / drawn
            break
        # of a pair, the one that reaches furthest past its own columns gives way. The first pair's, unless
        # raising another pair's lets every other heading stay level (so that no heading is raised for a lack
        # of room elsewhere in the row)
        losers = [(x, y) if x["w"] - x["own"] > max(y["w"] - y["own"], 0.0) else (y, x) for x, y in hits]
        pick = losers[0]
        for cand in losers[1:]:
            rest = [h for h in low if h is not cand[0]]
            if not arrange(rest) or moves(rest)[1] is not None:
                pick = cand
                break
        up.append(pick)
    for h, _ in up:
        lay(h, max(h["own"], h["need"]))
    made = {}
    for h in heads:
        made[id(h)] = {"x0": h["x0"], "x1": h["x1"], "label": "\n".join(h["lines"]), "fs": fs,
                       "left_mm": h["cx"] - h["w"] / 2, "right_mm": h["cx"] + h["w"] / 2,
                       "height_mm": len(h["lines"]) * fs * 25.4 / 72 * 1.05, "raise_mm": 0.0,
                       "given_lines": h["given"], "name": " ".join(h["text"].split()),
                       **({"shift_mm": h["shift"]} if h.get("shift") else {})}
        out.append(made[id(h)])
    return [(made[id(h)], made[id(o)]) for h, o in up]


def theme_headers(gene_blocks, cell, fs, text_mm, hdr_pad=0.0, mode="raise", min_fs=HDR_MIN_FS, wrap="auto"):
    """Theme header layout: [{x0, x1 (bracket ends, data units), label, fs, left_mm, right_mm (from the plot's left
    edge), height_mm, raise_mm}] for the
    themes with a name, and the extra top margin (mm) the raised headers need.

    As the source: a header wider than its bracket (+0.6 mm; minus hdr_pad) wraps once (at ' / ', else at the first
    space), then shrinks down to min_fs (HDR_MIN_FS; --theme-font-pt below it: that size). Added here: a header that still runs into the previous one (narrow
    themes of one or two genes) is raised above its neighbours, with a thin leader down to its bracket, so
    neighbouring headers never overlap.

    A header whose name holds a line break of its own ('Neonatal /\\nembryonic') keeps exactly those lines (it is
    never wrapped again, only shrunk) and stays level, without a leader: when it runs into a neighbour, the
    neighbour is raised instead. Only when two such headers side by side run into each other is the second one
    raised, since headers never overlap. Raised headers that would run into each other are stacked.

    mode 'level' (--theme-headings level): every header stays on the base line in the font size given; a header
    wider than its columns (less HDR_LEVEL_GAP_MM and hdr_pad) wraps at spaces or after '/' onto as many lines as it
    needs, growing upward, and the top margin grows with the tallest one. It is never shrunk. A header of one long
    word over one or two columns reaches over its neighbours' columns, and they wrap narrower to leave it room
    (_level_headers). Only when no wrapping makes room for two neighbours is one of them raised, with its leader,
    and a warning names it.

    wrap 'none' (--theme-wrap none): no header is wrapped by the layout (its own line breaks stay); in mode raise a
    header that does not fit is made smaller, then raised, and in mode level it is moved sideways or raised."""
    if mode not in HEADING_MODES:
        raise UserFixableError(f"theme headings are {' or '.join(HEADING_MODES)}, not '{mode}'")
    if wrap not in HEADING_WRAPS:
        raise UserFixableError(f"--theme-wrap is {' or '.join(HEADING_WRAPS)}, not '{wrap}'")
    out = []
    if mode == "level":
        up = []
        for h, other in _level_headers(out, gene_blocks, cell, fs, text_mm, hdr_pad, wrap=wrap):
            up.append(h)
            log.warning("--theme-headings level: the theme heading '%s' does not fit over its %d column(s) even "
                        "on several lines and would run into '%s', so it was raised above the others (it is "
                        "never made smaller by itself). To keep it level, give all theme headings a smaller font "
                        "with --theme-font-pt PT (now %g pt), or give the theme a shorter name, more columns or a "
                        "larger --cell-mm", h["name"], round(h["x1"] - h["x0"] + 0.2), other["name"], fs)
    else:
        up, xs = [], 0
        for th, gs in gene_blocks:
            x0, x1 = xs + 0.1, xs + len(gs) - 0.1
            xs += len(gs)
            if not th:
                continue
            avail = (x1 - x0) * cell + 0.6
            given = "\n" in th                          # the lines were chosen in the theme name
            label = th if given or wrap == "none" or text_mm(th, fs) <= avail - hdr_pad else \
                th.replace(" / ", "/\n", 1) if " / " in th else th.replace(" ", "\n", 1)
            lines = label.split("\n")
            widest = max(text_mm(line, fs) for line in lines)
            hfs = fs if widest <= avail else max(min_fs, fs * avail / widest)
            w = max(text_mm(line, hfs) for line in lines)
            cx = ((x0 + x1) / 2 + 0.1) * cell          # mm from the plot's left edge (xlim starts at -0.1)
            out.append({"x0": x0, "x1": x1, "label": label, "fs": hfs, "left_mm": cx - w / 2,
                        "right_mm": cx + w / 2, "height_mm": len(lines) * hfs * 25.4 / 72 * 1.05, "raise_mm": 0.0,
                        "given_lines": given})
    for i, h in enumerate(out if mode == "raise" else []):   # against every earlier header still at the base line
        hit = [o for o in out[:i] if o not in up and h["left_mm"] < o["right_mm"] + HDR_GAP_MM]
        if not hit:
            continue
        if not h["given_lines"] or any(o["given_lines"] for o in hit):
            up.append(h)                            # two headers with their own lines: the second gives way
        else:                                       # a header with its own lines stays low: raise the others
            up += hit
    low = [h for h in out if h not in up]
    for h in up:   # just above the tallest low header it would run into (left or right neighbour)
        near = [o["height_mm"] for o in low if o["left_mm"] < h["right_mm"] + HDR_GAP_MM
                and o["right_mm"] > h["left_mm"] - HDR_GAP_MM]
        h["raise_mm"] = max(near + [0.0]) + 0.3
    done = []
    for h in sorted(up, key=lambda o: o["left_mm"]):   # a raised header that runs into another raised one goes above it
        for o in done * (len(done) if mode == "level" else 1):   # (level: until it is clear of every one)
            if (o["left_mm"] < h["right_mm"] + HDR_GAP_MM and o["right_mm"] > h["left_mm"] - HDR_GAP_MM
                    and h["raise_mm"] < o["raise_mm"] + o["height_mm"] + 0.3
                    and o["raise_mm"] < h["raise_mm"] + h["height_mm"] + 0.3):
                h["raise_mm"] = o["raise_mm"] + o["height_mm"] + 0.3
        done.append(h)
    base = max((h["height_mm"] for h in out if not h["raise_mm"]), default=0.0)
    extra = max([h["raise_mm"] + h["height_mm"] - base for h in out if h["raise_mm"]] + [0.0])
    if mode == "level":   # the top margin holds two lines of headers; level headers of more lines need more
        extra += max(0.0, base - 2 * fs * 25.4 / 72 * 1.05)
    return out, extra


def _line_up_headings(fig, texts, hdrs, cell, valign):
    """Put the theme headings on base lines (--theme-valign bottom | top). As drawn by default, the lowest edge of
    every heading's letters is on one line, so a heading whose last line has letters that reach below the line
    (g, y, p, /) stands a little higher than one without. bottom: the last line of every heading that is not
    raised stands on one base line, as high as keeps the lowest letter of any of them where it was. top: their
    first lines stand on one base line, at the height of the first line of the tallest one; a heading of fewer
    lines is then higher above its bracket. A raised heading stays raised by the same amount above that base
    line. The lines of one heading keep matplotlib's spacing."""
    renderer = fig.canvas.get_renderer()
    k = 25.4 / fig.dpi                                 # mm per pixel of the layout
    rows = []
    for t in texts:
        try:
            lines = t._get_layout(renderer)[1]             # [(line, (width, ascent, descent), base line xy)]
            ys = [xy[1] for _, _, xy in lines]
            rows.append(((ys[0] - ys[-1]) * k, lines[-1][1][2] * k))   # (first over last base line, descent)
        except Exception:   # noqa: BLE001 - a heading that cannot be measured keeps its place
            return
    low = [r for r, h in zip(rows, hdrs) if not h["raise_mm"]] or rows
    base = 0.45 * cell + max(d for _, d in low)        # mm above the plot's top edge
    tallest = max(up for up, _ in low)
    for t, (up, _), h in zip(texts, rows, hdrs):
        y = base + h["raise_mm"]
        if valign == "top" and not h["raise_mm"]:
            y += tallest - up
        t.set_verticalalignment("baseline")
        t.set_y(-y / cell)


def _cbar_labels(vlim):
    """Tick labels of the colour bar, with true minus signs (U+2212), not hyphens."""
    v = float(vlim)
    return [f"<{MINUS}{v:g}", f"{MINUS}{v / 2:g}", "0", f"{v / 2:g}", f">{v:g}"]


def plot_dotplot(tab, title="", vlim=VLIM, cell_mm=CELL_MM, size_scale="sqrt", share_ref=SHARE_REF,
                 font_size=6.5, hdr_pad=0.0, size_title=SIZE_TITLE, cbar_title=CBAR_TITLE, block_title_align="left",
                 theme_headings="raise", theme_font_pt=None, theme_valign="edge", theme_wrap="auto"):
    """Draw the manuscript dot plot from a tidy table (TIDY_COLS; order of first appearance = order of blocks,
    rows within a block, genes and themes). Returns (fig, info) with info {width_mm, height_mm, genes, themes,
    blocks: [(title, [labels])], side_legend}.

    Layout (ported from the Fig. 2b dot plot): one axes per block, stacked with a 4.2 mm gap; a bold block title
    above each block at the left edge; row labels with a colour chip beside them; theme brackets and headers above
    the first block (a header that does not fit wraps once, then shrinks to >= 4.6 pt; hdr_pad = mm of free space
    required around each header) and light separators between themes; italic gene names rotated under the last
    block; the size legend and the colour bar at the right (side by side when the plot is short).
    block_title_align 'right': each block title ends where the row names end (right-aligned with them) instead of
    starting at the figure's left edge; the left margin grows when a title is wider than the row names.
    theme_headings 'level': every theme header on one base line, long ones wrapped onto more lines, never shrunk
    (theme_headers). theme_font_pt: the font size of the theme headers alone (default None: font_size - 0.5); a
    larger one adds its extra height to the top margin. theme_valign: how headings of one and of more lines line
    up (HEADING_VALIGNS; _line_up_headings); theme_wrap 'none': the layout wraps no heading."""
    import matplotlib as mpl
    import matplotlib.pyplot as plt

    if theme_font_pt is not None and not float(theme_font_pt) > 0:
        raise UserFixableError(f"--theme-font-pt must be a positive size in points, not {theme_font_pt}")
    if theme_headings not in HEADING_MODES:
        raise UserFixableError(f"theme headings are {' or '.join(HEADING_MODES)}, not '{theme_headings}'")
    if block_title_align not in TITLE_ALIGNS:
        raise UserFixableError(f"block titles are aligned {' or '.join(TITLE_ALIGNS)}, not '{block_title_align}'")
    if theme_valign not in HEADING_VALIGNS:
        raise UserFixableError(f"--theme-valign is {', '.join(HEADING_VALIGNS)}, not '{theme_valign}'")
    if theme_wrap not in HEADING_WRAPS:
        raise UserFixableError(f"--theme-wrap is {' or '.join(HEADING_WRAPS)}, not '{theme_wrap}'")
    check_tidy(tab)
    fs = float(font_size)
    small = fs - 0.5
    P.style(fs)
    plt.rcParams.update({"xtick.labelsize": fs, "ytick.labelsize": fs, "legend.fontsize": small,
                         "legend.title_fontsize": small, "xtick.major.size": 2, "ytick.major.size": 2})
    tab = tab.copy()
    tab["label"] = tab["label"].astype(str)
    tab["theme"] = tab["theme"].fillna("").astype(str)
    genes = _ordered(tab["gene"])
    th_of = {g: t for g, t in zip(tab["gene"], tab["theme"])}
    themes = _ordered(th_of[g] for g in genes)
    gene_blocks = [(th, [g for g in genes if th_of[g] == th]) for th in themes]
    genes = [g for _, gs in gene_blocks for g in gs]          # theme-contiguous
    blocks = []
    for b in _ordered(tab["block"]):
        tb = tab[tab["block"] == b]
        labs = _ordered(tb["label"])
        colour = {lab: tb.loc[tb["label"] == lab, "colour"].iloc[0] for lab in labs}
        blocks.append((str(b), labs, colour, tb))
    n_rows = sum(len(labs) for _, labs, _, _ in blocks)
    n_g = len(genes)
    if not n_rows or not n_g:
        raise UserFixableError("nothing to draw: the dot plot has no rows or no genes")

    text_mm = _Measure()
    cell = float(cell_mm)
    right_leg, top, gap = 19.0, 7.5, 4.2
    bottom = max(16.0, max(text_mm(g, fs, fontstyle="italic") for g in genes) + 3.0)
    plot_w = n_g * cell
    names_all = [lab for _, labs, _, _ in blocks for lab in labs]
    lab_w = max(text_mm(n, fs) for n in names_all) + 9 / 72 * 25.4 + 1.0
    hfs = small if theme_font_pt is None else float(theme_font_pt)
    hdrs, raise_mm = theme_headers(gene_blocks, cell, hfs, text_mm, hdr_pad, mode=theme_headings,
                                   min_fs=HDR_MIN_FS if theme_font_pt is None else min(HDR_MIN_FS, hfs),
                                   wrap=theme_wrap)
    top += raise_mm
    if hfs > small:   # the top margin holds two lines of headers at the default size: add what larger ones need
        top += 2 * (hfs - small) * 25.4 / 72 * 1.05
    # the bold block title may reach 0.3 x plot width into the area above the plot, but must end before the first
    # theme header and before the first bracket line (0.2 cell in, ~0.7 mm above the plot, level with the title)
    title_w = max(text_mm(b, fs, fontweight="bold") for b, *_ in blocks)
    h0 = hdrs[0] if hdrs and hdrs[0]["x0"] < 0.2 else None      # a header over the first theme
    hdr_x0 = h0["left_mm"] if h0 else plot_w
    # (the source clipped hdr_x0 - 1 at 0; a header wider than its bracket can start left of the plot, so here the
    # title then moves left of it instead of running into it)
    if block_title_align == "right":   # the title ends at the row names' right edge: it needs its whole width there
        left = 1.0 + max(lab_w, title_w + ROW_PAD_MM)
    else:
        left = 1.0 + max(lab_w, title_w - min(plot_w * 0.3, hdr_x0 - 1.0, 0.2 * cell - 0.6))
    height = top + bottom + n_rows * cell + gap * (len(blocks) - 1)
    # the stacked legends need ~ 53 mm; a short plot gets the colour bar beside the size legend instead
    side = height < 55.0
    if side:
        right_leg = 38.0
        height = max(height, top + 34.0 + 2.0)
        bottom = height - top - n_rows * cell - gap * (len(blocks) - 1)
    width = left + plot_w + right_leg + 1.0
    fig = plt.figure(figsize=P.mm(width, height))

    norm_v = float(vlim)
    y_cursor = height - top
    axes, to_s = [], None
    gi = {g: i for i, g in enumerate(genes)}
    for bi, (b, labs, colour, t) in enumerate(blocks):
        nr = len(labs)
        h = nr * cell
        ax = fig.add_axes([left / width, (y_cursor - h) / height, plot_w / width, h / height])
        axes.append(ax)
        y_cursor -= h + gap
        ri = {k: i for i, k in enumerate(labs)}
        col = np.full((nr, n_g), np.nan)
        size = np.full((nr, n_g), np.nan)
        for lab, g, s, e in zip(t["label"], t["gene"], t["share_within_method"], t["log2_enrichment"]):
            col[ri[lab], gi[g]] = float(e) if pd.notna(e) else np.nan
            size[ri[lab], gi[g]] = max(float(s), 0.0) if pd.notna(s) else np.nan
        sc, to_s0, _ = P.dot_matrix(ax, col, size, vmax=norm_v, smax=1.0, cell_mm=cell, grid=False, edge=EDGE,
                                    edge_lw=0.25, scale=size_scale)
        # the source's dot size: a 100% dot is S_MAX pt^2 at 2.9 mm (DOT_FILL of the cell; dot_matrix fills 0.95)
        k_s = (cell * DOT_FILL / 25.4 * 72) ** 2 / float(to_s0(1.0))
        sc.set_sizes(sc.get_sizes() * k_s)
        to_s = (lambda f, k: (lambda v: f(v) * k))(to_s0, k_s)
        for c in ax.collections:
            c.set_zorder(3)
        # source coordinates (dots at integers, xlim -0.6..n-0.4) shifted by +0.5 to dot_matrix's cell centres
        ax.set_xlim(-0.1, n_g + 0.1)
        ax.set_ylim(nr, 0)
        ax.set_yticks(np.arange(nr) + 0.5)
        ax.set_yticklabels(labs)
        ax.tick_params(axis="y", length=0, pad=9.0)
        sw = 1.9 / cell                      # colour chip side in data units (1.9 mm)
        for i, k in enumerate(labs):
            ax.add_patch(mpl.patches.Rectangle((-0.1 - 0.5 / cell - sw, i + 0.5 - sw / 2), sw, sw,
                                               transform=ax.transData, facecolor=colour[k], edgecolor=CHIP_EDGE,
                                               linewidth=0.3, clip_on=False))
        xs = 0
        for _, gs in gene_blocks[:-1]:
            xs += len(gs)
            ax.axvline(xs, color=SEP, lw=0.4, zorder=1)
        ax.grid(False)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.set_xticks(np.arange(n_g) + 0.5)
        if bi == len(blocks) - 1:
            ax.set_xticklabels(genes, rotation=90, fontstyle="italic")
            ax.tick_params(axis="x", length=1.5, pad=1)
        else:
            ax.set_xticklabels([])
            ax.tick_params(axis="x", length=0)
        right = block_title_align == "right"
        fig.text((left - ROW_PAD_MM if right else 1.0) / width, (y_cursor + gap + h + 0.35) / height, b,
                 ha="right" if right else "left", va="bottom", fontsize=fs, fontweight="bold")
    ax0 = axes[0]
    heading_texts = []
    for h_ in hdrs:
        ax0.annotate("", xy=(h_["x0"], -0.25), xytext=(h_["x1"], -0.25), xycoords="data", annotation_clip=False,
                     arrowprops=dict(arrowstyle="-", lw=0.5, color=BRACKET))
        xc = (h_["x0"] + h_["x1"]) / 2 + h_.get("shift_mm", 0.0) / (plot_w / (n_g + 0.2))   # (mm as drawn)
        heading_texts.append(ax0.text(xc, -0.45 - h_["raise_mm"] / cell, h_["label"], ha="center", va="bottom",
                                      fontsize=h_["fs"], linespacing=0.95))
        if h_["raise_mm"]:   # a raised header: a thin leader down to its bracket
            ax0.plot([xc, xc], [-0.25, -0.4 - h_["raise_mm"] / cell], color=BRACKET, lw=0.3, clip_on=False)
    text_mm.close()
    if theme_valign != "edge":
        _line_up_headings(fig, heading_texts, hdrs, cell, theme_valign)
    if title:
        fig.text(1.0 / width, 1 - 1.0 / height, title, ha="left", va="top", fontsize=fs, fontstyle="italic")

    # legends: dot size (the same to_s as the dots), colour bar
    lx = (width - right_leg + 1.5) / width
    lax = fig.add_axes([lx, (height - top - 30) / height, (right_leg - 3) / width, 28 / height])
    lax.axis("off")
    hs = P.size_handles(list(share_ref), lambda v: float(to_s(v)), fmt="{:.0%}", face="#9a9a9a", edge=EDGE,
                        lw=0.25)
    for h_, v in zip(hs, share_ref):
        h_.set_label(f"{v * 100:g}%")
    lax.legend(handles=hs, title=size_title, loc="upper left", frameon=False, labelspacing=0.55,
               handletextpad=0.4, borderpad=0, title_fontsize=small, fontsize=small, alignment="left")
    cy = max(2.0, min(bottom + 1.0, height - top - 53.0))
    if side:                                   # colour bar beside the size legend, same top
        lx = (width - right_leg + 1.5 + 19.0) / width
        cy = height - top - 30.0
    cax = fig.add_axes([lx, cy / height, 2.2 / width, 14 / height])
    sm = mpl.cm.ScalarMappable(norm=mpl.colors.Normalize(-norm_v, norm_v), cmap=P.cmap(P.DIV_CMAP))
    cb = fig.colorbar(sm, cax=cax, ticks=[-norm_v, -norm_v / 2, 0, norm_v / 2, norm_v])
    cb.ax.set_yticklabels(_cbar_labels(norm_v))
    cb.ax.tick_params(labelsize=small, length=1.5, width=0.4, pad=1)
    cb.outline.set_linewidth(0.4)
    fig.text(lx, (cy + 15.0) / height, cbar_title, fontsize=small, ha="left", va="bottom", linespacing=1.0)
    info = {"width_mm": round(width, 2), "height_mm": round(height, 2), "genes": genes,
            "themes": [th for th, _ in gene_blocks], "blocks": [(b, labs) for b, labs, _, _ in blocks],
            "side_legend": side, "theme_font_pt": hfs,
            "raised_themes": [" ".join(h_["label"].split()) for h_ in hdrs if h_["raise_mm"]]}
    return fig, info
