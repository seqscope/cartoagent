"""`cartoagent plot dotplot`: multi-method marker dot plot with gene themes (the manuscript dot plot).

    cartoagent plot dotplot --block 'TITLE=LAYER:PB.tsv[:MARKERS.tsv]' (repeatable) --rows LAYER:K,K[,others]
        --genes 'THEME:G1,G2;THEME2:G3' | --genes-tsv GENES.tsv  -o OUT

One block of rows per --block (a method: an annotation layer, its pseudobulk in one scope from `cartoagent
pseudobulk`, optionally the punkst de-chisq 1-vs-rest markers table of the same scope from `cartoagent markers`).
Dot size = share of the gene's molecules held by the label within its method (area ~ sqrt(share) by default);
dot colour = log2 enrichment against the other labels of the same method: punkst's fold change where the markers
table reports the gene, else the pseudobulk rate ratio with pseudocount 0.5 (a descriptive ratio). Nothing is
scaled across methods. Metrics and drawing: cartoagent/dotplot.py.

Rows (--rows KEY:TOKEN,TOKEN; KEY = a block title or a layer id): a label K; `others` = one 'All other ...' row
holding every label of the method not shown; with --groups, a group name = one row summing the layer's labels in
that group (label '10, 37 Macrophage' with --label-mode members:name). Without --rows a block shows every label.
--groups also colours each label's chip with its group colour (colours shared across methods).

Writes OUT.dotplot.{pdf,png,svg}, the tidy table OUT.dotplot.tsv (block label colour gene theme
share_within_method log2_enrichment + detail columns) and OUT.dotplot.plot.provenance.json. --tidy TSV redraws
a tidy table (written here or by hand) without recomputing. --published [TITLE=]LAYER draws a block of the whole
Sample from the tables the -d Catalog publishes for that model (its gene-by-label count table and its marker table),
with no pseudobulk; with one --published and no --genes the top --top marker genes of each label are shown.
"""

import logging
import re
from pathlib import Path

from cartoagent import dotplot as D, figure_commands as FC, groups as G, plotting as P, tools
from cartoagent.cli import echo
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

KIND = "dotplot"


def register(sub):
    p = sub.add_parser(
        "dotplot", help="chosen marker genes by label, for one or several layers or models (the standard marker "
                        "dot plot)",
        description="Marker dot plot of several methods (layers) in one figure: one block of rows per --block, "
                    "genes in columns grouped into themes (bracketed headers on top, italic rotated gene names "
                    "below). Dot size = share of the gene's molecules held by the label within its method "
                    "(c_gk / c_g over all labels of that method; area ~ sqrt(share), legend 5/10/20/50/100%); "
                    "colour = log2 enrichment vs the other labels of the same method: punkst de-chisq fold "
                    "change from the block's markers table where reported, else the pseudobulk rate ratio "
                    "(pseudocount 0.5, descriptive), RdBu_r clipped at +-vlim. Never scaled across methods. "
                    "Writes OUT.dotplot.{pdf,png,svg}, the tidy table OUT.dotplot.tsv and provenance.",
        **FC.help_example("plot dotplot"))
    src = p.add_argument_group("inputs")
    src.add_argument("--block", action="append", default=[], metavar="TITLE=LAYER:PB.tsv[:MARKERS.tsv]",
                     help="one method block, in display order (repeatable): bold TITLE, the layer id, its "
                          "pseudobulk table (`cartoagent pseudobulk`; several tables joined by ',' are summed, "
                          "e.g. the Samples of a Multi-sample dataset) and optionally the 1-vs-rest markers table "
                          "of the SAME scope (`cartoagent markers`, punkst de-chisq) for the colour. Without "
                          "'TITLE=' the layer id is the title")
    src.add_argument("--published", action="append", default=[], metavar="[TITLE=]LAYER",
                     help="one block of the whole Sample from the tables the -d Catalog publishes for model LAYER "
                          "(repeatable, instead of --block): its gene-by-label count table (the model's, or the "
                          "per-cluster cell counts of a cell model) and its marker table for the colour; no "
                          "pseudobulk is computed and no map is read. The counts are the model's, not molecules, "
                          "so the legend says counts. With one --published and no --genes, the --top marker genes "
                          "of each label are shown; several --published need --genes or --genes-tsv")
    src.add_argument("--top", type=int, default=D.TOP_DEFAULT, metavar="N",
                     help=f"with one --published and no --genes: the N genes with the smallest p-value in the "
                          f"published marker table for each label, a gene shown once (default {D.TOP_DEFAULT})")
    src.add_argument("--tidy", metavar="TIDY.tsv",
                     help="redraw the table an earlier run of this command wrote (OUT.dotplot.tsv: block label "
                          "colour gene theme share_within_method log2_enrichment), to change only the look; "
                          "nothing is computed, and --rows, names and colours are not read again. Not with "
                          "--block. A table that holds other measures cannot be redrawn: compute it with --block")
    src.add_argument("--rows", action="append", default=[], metavar="KEY:K,K[,others]",
                     help="rows of a block, in order (repeatable): KEY = a block title or layer id; tokens = label "
                          "K, 'others' (one 'All other ...' row of every label of the method not shown) or, with "
                          "--groups, a group name (one row summing that group's labels). Default: every label")
    gx = src.add_mutually_exclusive_group()
    gx.add_argument("--genes", metavar="'THEME:G1,G2;THEME2:G3'",
                    help="genes in display order, grouped into themes ('THEME:' optional: no bracket). Write \\n "
                         "inside a theme name for a line break in its heading ('Proximal\\ntubule:LRP2,CUBN'); "
                         "a heading with its own line break keeps those lines and stays level with the others")
    gx.add_argument("--genes-tsv", metavar="GENES.tsv",
                    help="a TSV with a `gene` column and an optional `theme` column, in display order")
    src.add_argument("--groups", metavar="GROUPS.tsv",
                     help="a label groups file (`cartoagent groups draft`): label chips take their group colour "
                          "and --rows may name groups")
    src.add_argument("--others-name",
                     help="label of the 'others' row (default 'All other programs' for LDA program layers, "
                          "'All other labels' otherwise)")
    look = p.add_argument_group("look")
    look.add_argument("--vlim", type=float, default=D.VLIM,
                      help=f"colour limit of log2 enrichment: values beyond +-vlim take the end colours (default "
                           f"{D.VLIM:g}, the manuscript dot-plot convention)")
    look.add_argument("--cell-mm", type=float, default=D.CELL_MM,
                      help=f"mm per gene column / label row (default {D.CELL_MM:g}); a 100%% dot is "
                           f"{D.DOT_FILL:.2f} of the cell wide (the manuscript dot size)")
    look.add_argument("--size-scale", choices=P.SIZE_SCALES, default="sqrt",
                      help="dot area ~ sqrt(share) (default, the manuscript convention) or ~ share (linear)")
    look.add_argument("--size-ref", default=",".join(f"{v * 100:g}" for v in D.SHARE_REF), metavar="P,P,..",
                      help="dot sizes in the size legend, in %% (default "
                           + ",".join(f"{v * 100:g}" for v in D.SHARE_REF) + ")")
    look.add_argument("--label-mode", choices=P.LABEL_MODES, default="members:name",
                      help="row label text: members:name (default, 'K name': '12 Podocyte'; a group row lists its "
                           "member K, '10, 37 Macrophage'), K:name, name, K, or 'name (members)'")
    look.add_argument("--max-members", type=int, metavar="N",
                      help="members label modes: show at most N member K, then '+n' (default: all)")
    look.add_argument("--name-genes", type=int, metavar="N",
                      help="shorten gene lists in parentheses of label names to their first N genes")
    look.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV",
                      help="colour table for a layer (K and hex columns, a cartloader -rgb.tsv or an `R G B "
                           "Color_hex Name` cmap). Repeatable. Default: the -d Dataset's colours, else generated")
    look.add_argument("--block-title-align", choices=D.TITLE_ALIGNS, default="left",
                      help="where the bold block titles sit: left (default) = from the figure's left edge; right = "
                           "ending at the right edge of the row names, in line with them")
    look.add_argument("--theme-headings", choices=D.HEADING_MODES, default="raise",
                      help="the theme headings above the plot: raise (default) = a heading that runs into its "
                           "neighbour is first wrapped once and made smaller, then moved up above the others "
                           "with a thin line down to its bracket; level = every heading stays on one base line "
                           "in the same font size, and a heading wider than its columns wraps onto more lines "
                           "(at spaces or after '/'), growing upward; a one-word heading wider than its columns "
                           "reaches over its neighbours' columns, and they wrap to leave it room. With level, a "
                           "heading for which no wrapping makes room first moves a little sideways over a "
                           "neighbour that has room on one side; one that still does not fit is named in a warning "
                           "(only that one is then moved up, never made smaller by itself: see --theme-font-pt)")
    look.add_argument("--theme-font-pt", type=float, default=None, metavar="PT",
                      help="font size in points of the theme headings alone (default: --font-size minus 0.5, i.e. "
                           "6 pt). A smaller size keeps one-word headings over narrow themes level (e.g. 5 with "
                           "--theme-headings level and --cell-mm 2.7); the rest of the plot keeps --font-size. "
                           "With raise, a heading that does not fit is still made smaller, down to 4.6 pt or PT, "
                           "whichever is smaller")
    look.add_argument("--theme-valign", choices=D.HEADING_VALIGNS, default="edge",
                      help="how theme headings of one line and of several lines line up: edge (default) = the "
                           "lowest edge of each heading's letters on one line, so a heading with letters that reach "
                           "below the line (g, y, p, /) stands a little higher than one without; bottom = the last "
                           "lines of all headings on one base line; top = the first lines of all headings on one base "
                           "line, a heading of more lines reaching down toward its bracket")
    look.add_argument("--theme-wrap", choices=D.HEADING_WRAPS, default="auto",
                      help="auto (default) = a theme heading wider than its columns is wrapped onto more lines (see "
                           "--theme-headings); none = never wrapped by the command, only at a line break written in "
                           "the theme name (\\n): one that does not fit is then made smaller and raised (raise), or "
                           "moved sideways and, if that is not enough, raised (level)")
    look.add_argument("--title", help="small italic title at the top left (default: none; a blank title is none)")
    look.add_argument("--font-size", type=float, default=6.5, help="base font size in pt (default 6.5)")
    look.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    PL.T.add_options(look)
    p.add_argument("--out", "-o",
                   help="output prefix (local): writes <out>.dotplot.{pdf,png,svg,tsv} and "
                        "<out>.dotplot.plot.provenance.json. Required with --block; with --tidy the default is the "
                        "tidy path without .tsv")
    PL._dataset_args(p)
    p.set_defaults(func=run)


# options that --tidy does not read: the table already holds its rows, their label text and their colours
TIDY_IGNORES = (("rows", "--rows"), ("groups", "--groups"), ("others_name", "--others-name"),
                ("max_members", "--max-members"), ("name_genes", "--name-genes"), ("colors", "--colors"),
                ("names", "--names"), ("draft_names", "--draft-names"), ("dataset", "-d"), ("sample", "-s"))


def ignored_with_tidy(args):
    """The options given that --tidy does not read (--label-mode counts when it is not the default)."""
    given = [flag for dest, flag in TIDY_IGNORES if getattr(args, dest, None)]
    if getattr(args, "label_mode", "members:name") != "members:name":
        given.append("--label-mode")
    return given


# ---------------------------------------------------------------- building the tidy table

def published_blocks(args, pal):
    """[(title, layer, count table path, marker table path or None, counts key)] of --published, from the -d
    Dataset's Catalog: the count table is the model's (`model`; `post`, the per-cluster cell counts, of a cell
    model), the marker table its published DE table."""
    from cartoagent.dataset import CELL_LIKE
    ds = pal.dataset()
    out = []
    for spec in args.published:
        title, sep, layer = str(spec).rpartition("=")
        layer = layer.strip()
        if not layer:
            raise UserFixableError(f"--published needs [TITLE=]LAYER, got '{spec}'")
        kind = ds._entry(layer).get("kind")
        counts = ds.table_path(layer, "model")
        if counts is None:
            raise UserFixableError(f"Model {layer} publishes no gene-by-label count table (no `model` or `post` "
                                   "entry in the Catalog), so the dot plot cannot be made from the published "
                                   "tables.")
        de = ds.table_path(layer, "de")
        out.append(((title.strip() if sep else "") or layer, layer, str(counts), str(de) if de is not None else None,
                    "post" if kind in CELL_LIKE else "model"))
    return out


def pick_genes(published, top):
    """(gene_blocks, picks) of one --published block: the `top` marker genes of each label (D.pick_top), the
    heading of each group of genes the label's number."""
    title, layer, counts, de, _ = published[0]
    if de is None:
        raise UserFixableError(f"Model {layer} publishes no marker table, so give the genes with --genes or "
                               "--genes-tsv.")
    pb = D.read_pseudobulk([counts])
    labels = sorted(c for c in pb.columns if isinstance(c, int) and c >= 0)
    gene_blocks, picks = D.pick_top(D.published_de(read_tsv(de)), labels, top=top, genes=pb.index)
    short = [k for k in labels if sum(p["label"] == k for p in picks) < top]
    if short:
        log.warning("%s: label(s) %s had fewer than %d marker genes left", layer, short, top)
    if not gene_blocks:
        raise UserFixableError(f"the marker table of {layer} gives no gene of its count table")
    return gene_blocks, picks


def build_table(args, gene_blocks, pal=None, published=()):
    """(tidy table, per-block info) from --block (or --published) / --rows / --groups and the gene themes."""
    genes = [g for _, gs in gene_blocks for g in gs]
    theme = D.theme_of(gene_blocks)
    blocks = [D.parse_block(b) for b in args.block] + [(t, lay, [c], de) for t, lay, c, de, _ in published]
    titles = [b[0] for b in blocks]
    dup = sorted({t for t in titles if titles.count(t) > 1})
    if dup:
        raise UserFixableError(f"--block titles must differ: {dup} repeated (use 'TITLE=LAYER:...')")
    rows_spec = D.parse_rows(args.rows)
    used_keys = set()
    pal = pal or PL.Palette(args)
    groups = G.load_groups(args.groups) if args.groups else None
    frames, info = [], []
    for title, layer, pbs, mk in blocks:
        pb = D.read_pseudobulk(pbs)
        labels = sorted(c for c in pb.columns if isinstance(c, int) and c >= 0)
        if not labels:
            raise UserFixableError(f"block '{title}': the pseudobulk has no integer label columns (0 .. n-1)")
        if published:
            fold = D.fold_changes(D.published_de(read_tsv(mk))) if mk else {}
        else:
            fold = D.read_markers(mk, layer) if mk else {}
        key = title if title in rows_spec else next(
            (k for k in rows_spec if D.layer_key(k) == D.layer_key(layer)), None)
        if key is not None:
            used_keys.add(key)
            tokens = rows_spec[key]
        else:
            tokens = [str(k) for k in labels]
            log.info("block '%s': no --rows, showing all %d labels of %s", title, len(labels), layer)
        t = pal.table(layer, labels)
        if mk and not published:   # the markers table's names fill in labels that have no name from -d / --colors
            mn = D.marker_names(mk, layer)
            t["name"] = [mn.get(int(k), n) if str(n) == str(int(k)) else n for k, n in zip(t["K"], t["name"])]
        mapping = {}
        if groups is not None:
            nm = P.name_map(t)
            mapping = groups.resolve(layer, {k: nm.get(k, str(k)) for k in labels})
        rows = D.block_rows(title, layer, labels, tokens, P.name_map(t), P.color_map(t), args.label_mode,
                            args.max_members, args.name_genes, args.others_name, groups, mapping,
                            missing=P.colmod.MISSING_HEX)
        m, b = D.block_table(title, layer, pb, rows, genes, theme, fold, pseudobulk=pbs, markers=mk)
        frames.append(m)
        info.append(b)
    unused = sorted(set(rows_spec) - used_keys)
    if unused:
        raise UserFixableError(f"--rows key(s) {unused} match no block title or layer (blocks: "
                               + ", ".join(f"{t} ({lay})" for t, lay, _, _ in blocks) + ")")
    tab = D.join_blocks(frames, info, genes)
    return tab, info, pal


# ---------------------------------------------------------------- command

def _prefix(args):
    if args.out:
        return PL._out_prefix(args, KIND, None)
    s = re.sub(r"\.tsv(\.gz)?$", "", str(args.tidy))
    return s if s.endswith(f".{KIND}") else f"{s}.{KIND}"


def run(args):
    published = getattr(args, "published", None) or []
    if not args.block and not args.tidy and not published:
        raise UserFixableError("give at least one --block TITLE=LAYER:PB.tsv[:MARKERS.tsv] (or --tidy TSV)")
    if published and (args.block or args.tidy):
        raise UserFixableError("--published draws the Catalog's published tables: drop "
                               + ("--block" if args.block else "--tidy"))
    if args.block and args.tidy:
        raise UserFixableError("--tidy redraws a finished table: drop --block (or --tidy)")
    if args.block and not args.out:
        raise UserFixableError("--out/-o is required with --block")
    if published:
        if not args.out:
            raise UserFixableError("--out/-o is required with --published")
        if not getattr(args, "dataset", None):
            raise UserFixableError("--published reads the tables the Dataset publishes: give it with -d")
        if len(published) > 1 and not args.genes and not args.genes_tsv:
            raise UserFixableError("several --published need the genes given: --genes 'THEME:G1,G2;THEME2:G3' or "
                                   "--genes-tsv GENES.tsv")
        if args.top < 1:
            raise UserFixableError(f"--top must be 1 or more, not {args.top}")
    if args.vlim <= 0 or args.cell_mm <= 0:
        raise UserFixableError("--vlim and --cell-mm must be positive")
    share_ref = D.size_ref(args.size_ref)
    PL._start(args)
    pal, info, pub, picks = None, [], [], None
    if args.tidy:
        if not Path(args.tidy).exists():
            raise UserFixableError(f"--tidy table not found: {args.tidy}")
        tab = D.check_tidy(D.text_as_breaks(read_tsv(args.tidy, dtype={"label": str})), args.tidy)
        ignored = ignored_with_tidy(args)
        if ignored:
            log.warning("--tidy redraws the table as it is, so %s %s not used: the rows, their names and their "
                        "colours come from the table. To change them, run the command with --block instead",
                        ", ".join(ignored), "was" if len(ignored) == 1 else "were")
        if args.genes or args.genes_tsv:   # reorder / subset the genes of the table
            gb = D.parse_genes(args.genes) if args.genes else D.read_genes_tsv(args.genes_tsv)
            tab = D.reorder_tidy(tab, gb, args.tidy)
        gene_blocks = None
    elif published:
        pal = PL.Palette(args)
        pub = published_blocks(args, pal)
        if args.genes or args.genes_tsv:
            gene_blocks = D.parse_genes(args.genes) if args.genes else D.read_genes_tsv(args.genes_tsv)
        else:
            gene_blocks, picks = pick_genes(pub, args.top)
        tab, info, pal = build_table(args, gene_blocks, pal, pub)
    else:
        if not args.genes and not args.genes_tsv:
            raise UserFixableError("give the genes: --genes 'THEME:G1,G2;THEME2:G3' or --genes-tsv GENES.tsv")
        gene_blocks = D.parse_genes(args.genes) if args.genes else D.read_genes_tsv(args.genes_tsv)
        tab, info, pal = build_table(args, gene_blocks)
    # the published counts are the model's, not molecules: the legends say so
    legends = {"size_title": D.LITE_SIZE_TITLE, "cbar_title": D.LITE_CBAR_TITLE} if pub else {}
    fig, finfo = D.plot_dotplot(tab, title=args.title or "", vlim=args.vlim, cell_mm=args.cell_mm,
                                size_scale=args.size_scale, share_ref=share_ref, font_size=args.font_size,
                                block_title_align=args.block_title_align, theme_headings=args.theme_headings,
                                theme_font_pt=getattr(args, "theme_font_pt", None),
                                theme_valign=getattr(args, "theme_valign", "edge"),
                                theme_wrap=getattr(args, "theme_wrap", "auto"), **legends)
    prefix = _prefix(args)
    params = {"blocks": [{k: b[k] for k in ("title", "layer", "pseudobulk", "markers", "rows")} for b in info],
              "tidy": args.tidy, "genes": finfo["genes"], "themes": finfo["themes"], "vlim": args.vlim,
              "cell_mm": args.cell_mm, "size_scale": args.size_scale, "size_ref": share_ref,
              "label_mode": args.label_mode, "groups": args.groups, "pseudocount": D.PSEUDO,
              "block_title_align": args.block_title_align, "theme_headings": args.theme_headings,
              "theme_font_pt": finfo.get("theme_font_pt"), "raised_themes": finfo.get("raised_themes", []),
              "size": "share_within_method = c_gk / c_g over all labels of the method",
              "colour": "log2 punkst de-chisq fold change where reported, else the pseudobulk rate ratio"}
    for key, default in (("theme_valign", "edge"), ("theme_wrap", "auto")):    # recorded only when changed
        if getattr(args, key, default) != default:
            params[key] = getattr(args, key)
    notes = {"enrichment_cells": {b["title"]: {"punkst": b["punkst_cells"], "ratio": b["ratio_cells"]}
                                  for b in info},
             "absent_genes": {b["title"]: b["absent_genes"] for b in info if b["absent_genes"]},
             "color_sources": dict(pal.sources) if pal else {}, "size_mm": [finfo["width_mm"], finfo["height_mm"]]}
    inputs = {"pseudobulk": [p for b in info for p in b["pseudobulk"]],
              "markers": [b["markers"] for b in info if b["markers"]], "genes_tsv": args.genes_tsv,
              "groups": args.groups, "tidy": args.tidy}
    if pub:      # recorded only with --published, so every other Record stays as it was
        params["published"] = [{"title": t, "layer": lay} for t, lay, _, _, _ in pub]
        params["top"] = None if picks is None else args.top
        params["counts_table"] = {t: key for t, _, _, _, key in pub}
        inputs["counts_tables"] = [c for _, _, c, _, _ in pub]
        inputs["marker_tables"] = [de for _, _, _, de, _ in pub if de]
        if picks is not None:
            notes["picked_genes"] = picks
    written, table_path = [], None
    if tools.is_dry_run():
        import matplotlib.pyplot as plt
        plt.close(fig)
        log.info("dry-run: would write %s.{pdf,png,svg,tsv,plot.provenance.json}", prefix)
    else:
        trim = PL.T.from_args(args)          # --trim: no blank border (cartoagent.trim)
        written = P.save_figure(fig, prefix, dpi=args.dpi, formats=("pdf", "png", "svg"), trim=trim)
        if trim:                             # the size written replaces the laid-out size
            params["trim"] = dict(trim.report)
            finfo["width_mm"], finfo["height_mm"] = notes["size_mm"] = trim.report["size_mm"]
            log.info("%s: trimmed to %g x %g mm", Path(str(prefix)).name, *trim.report["size_mm"])
        if not args.tidy:
            table_path = f"{prefix}.tsv"
            write_tsv(D.breaks_as_text(tab), table_path)
        params, notes = PL._names_provenance(args, params, notes)
        prov = tools.write_provenance(prefix, kind="plot", inputs=inputs,
                                      outputs=written + ([table_path] if table_path else []),
                                      params=params, notes=notes)
        for p in written + ([table_path] if table_path else []) + ([str(prov)] if prov else []):
            echo(p)
        args._written.append({"prefix": str(prefix), "pdf": written[0], "png": written[1],
                              "provenance": str(prov) if prov else None,
                              **({"trim": dict(trim.report), "size_mm": trim.report["size_mm"]} if trim else {})})
    out = PL._result(args, KIND, svg=written[2] if written else None, table=table_path,
                     blocks=[{"title": b["title"], "layer": b["layer"], "rows": [r["label"] for r in b["rows"]],
                              "punkst_cells": b["punkst_cells"], "ratio_cells": b["ratio_cells"],
                              "absent_genes": b["absent_genes"]} for b in info]
                     or [{"title": t, "rows": labs} for t, labs in finfo["blocks"]],
                     genes=finfo["genes"], themes=finfo["themes"], vlim=args.vlim, size_scale=args.size_scale,
                     width_mm=finfo["width_mm"], height_mm=finfo["height_mm"])
    out["outputs"] += [p for p in (out["svg"], table_path) if p]
    return out
