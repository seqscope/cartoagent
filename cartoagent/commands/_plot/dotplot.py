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
a tidy table (written here or by hand) without recomputing.
"""

import logging
import re
from pathlib import Path

import pandas as pd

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


# ---------------------------------------------------------------- argument parsing

def parse_block(spec):
    """'TITLE=LAYER:PB.tsv[,PB2.tsv][:MARKERS.tsv]' -> (title, layer, [pb paths], markers path or None). The
    paths must not contain '=' or ':'."""
    title, sep, rest = str(spec).rpartition("=")   # the last '=': a title may hold one ('K = 48')
    if not sep:
        title, rest = "", str(spec)
    parts = rest.split(":")
    if len(parts) not in (2, 3) or not parts[0].strip() or not parts[1].strip():
        raise UserFixableError(f"--block needs TITLE=LAYER:PB.tsv[:MARKERS.tsv], got '{spec}'")
    layer = parts[0].strip()
    pbs = [x.strip() for x in parts[1].split(",") if x.strip()]
    mk = parts[2].strip() if len(parts) == 3 and parts[2].strip() else None
    return (title.strip() or layer), layer, pbs, mk


def parse_rows(specs):
    """--rows values -> {key: [tokens]} (a repeated key appends)."""
    out = {}
    for spec in specs or []:
        key, sep, toks = str(spec).partition(":")
        if not sep or not key.strip():
            raise UserFixableError(f"--rows needs KEY:K,K[,others], got '{spec}'")
        out.setdefault(key.strip(), [])
        out[key.strip()] += [t.strip() for t in toks.split(",") if t.strip()]
    return out


def others_name(layer, given=None):
    if given:
        return given
    lid = D.layer_key(layer)
    return "All other programs" if re.match(r"^t\d+-f\d+", lid) or "lda" in lid else "All other labels"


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


def _size_ref(spec):
    refs = PL._csv(spec, float)
    if not refs or any(v <= 0 or v > 100 for v in refs):
        raise UserFixableError(f"--size-ref takes percentages in (0, 100], got {spec!r}")
    return [v / 100 for v in refs]


# ---------------------------------------------------------------- building the tidy table

def _marker_names(path, layer):
    """{K: name} from a markers table's name column (rows of `layer`), for labels without other names."""
    t = read_tsv(path)
    if "name" not in t.columns:
        return {}
    if "layer" in t.columns:
        sel = t["layer"].astype(str).map(D.layer_key) == D.layer_key(layer)
        if sel.any():
            t = t[sel]
    out = {}
    for k, n in zip(t["K"], t["name"]):
        try:
            out.setdefault(int(k), str(n))
        except (TypeError, ValueError):
            continue
    return out


def block_rows(args, title, layer, labels, tokens, pal_table, groups, mapping):
    """[{'K', 'members', 'label', 'colour'}] of one block from its --rows tokens."""
    names = P.name_map(pal_table)
    hexes = P.color_map(pal_table)
    rows, others_at, seen = [], None, {}

    def _once(key, tok):   # a repeated --rows token would draw the same row twice
        if key in seen:
            raise UserFixableError(f"--rows {title}: '{tok}' repeats '{seen[key]}'; list each label, group or "
                                   "'others' once")
        seen[key] = tok

    for tok in tokens:
        if tok.lower() == D.OTHER_TOKEN:
            if others_at is not None:
                raise UserFixableError(f"--rows {title}: 'others' given twice")
            others_at = len(rows)
            rows.append(None)
            continue
        if re.fullmatch(r"-?\d+", tok):
            k = int(tok)
            _once(("label", k), tok)
            if k not in labels:
                raise UserFixableError(f"block '{title}': label {k} is not a column of the pseudobulk of {layer} "
                                       f"(labels {labels[0]}..{labels[-1]})")
            colour = (groups.color(mapping[k]) if groups is not None and k in mapping
                      else hexes.get(k, P.colmod.MISSING_HEX))
            nm = names.get(k)
            nm = None if nm is None or str(nm) == str(k) else nm   # an unnamed label shows 'K', not 'K K'
            rows.append({"K": k, "members": [k], "colour": colour, "label": PL._lab(args, k, nm)})
            continue
        if groups is None:
            raise UserFixableError(f"--rows {title}: '{tok}' is not a label K or 'others' (group names need "
                                   "--groups)")
        hit = [g for g in groups.names if g == tok] or [g for g in groups.names if g.lower() == tok.lower()]
        if not hit:
            raise UserFixableError(f"--rows {title}: '{tok}' is not a label K, 'others' or a group of "
                                   f"{groups.source} (groups: {', '.join(groups.names)})")
        g = hit[0]
        _once(("group", g), tok)
        mem = sorted(k for k, gg in mapping.items() if gg == g)
        if not mem:
            raise UserFixableError(f"block '{title}': group '{g}' holds no label of {layer}")
        gk = groups.index(g)
        rows.append({"K": gk, "members": mem, "colour": groups.color(g), "group": g,
                     "label": P.label_text(gk, g, args.label_mode, members=mem, max_members=args.max_members,
                                           name_genes=args.name_genes)})
    shown = [m for r in rows if r for m in r["members"]]
    dup = sorted({m for m in shown if shown.count(m) > 1})
    if dup:
        log.warning("block '%s': label(s) %s are in more than one row; their molecules count in each", title, dup)
    if others_at is not None:
        rest = [k for k in labels if k not in set(shown)]
        nm = others_name(layer, args.others_name)
        rows[others_at] = {"K": D.OTHER_K, "members": rest, "colour": P.OTHER_COLOR, "label": nm}
        if not rest:
            log.warning("block '%s': the 'others' row is empty (every label is shown)", title)
    texts = [r["label"] for r in rows]
    same = sorted({t for t in texts if texts.count(t) > 1})
    if same:
        raise UserFixableError(f"block '{title}': several rows would read {same} with --label-mode "
                               f"{args.label_mode}; use --label-mode K:name or members:name so each row reads "
                               "differently")
    return rows


def build_table(args, gene_blocks):
    """(tidy table, per-block info) from --block / --rows / --groups and the gene themes."""
    genes = [g for _, gs in gene_blocks for g in gs]
    theme = D.theme_of(gene_blocks)
    blocks = [parse_block(b) for b in args.block]
    titles = [b[0] for b in blocks]
    dup = sorted({t for t in titles if titles.count(t) > 1})
    if dup:
        raise UserFixableError(f"--block titles must differ: {dup} repeated (use 'TITLE=LAYER:...')")
    rows_spec = parse_rows(args.rows)
    used_keys = set()
    pal = PL.Palette(args)
    groups = G.load_groups(args.groups) if args.groups else None
    frames, info, present = [], [], {}
    for title, layer, pbs, mk in blocks:
        pb = D.read_pseudobulk(pbs)
        labels = sorted(c for c in pb.columns if isinstance(c, int) and c >= 0)
        if not labels:
            raise UserFixableError(f"block '{title}': the pseudobulk has no integer label columns (0 .. n-1)")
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
        if mk:   # the markers table's names fill in labels that have no name from -d / --colors / --names
            mn = _marker_names(mk, layer)
            t["name"] = [mn.get(int(k), n) if str(n) == str(int(k)) else n for k, n in zip(t["K"], t["name"])]
        mapping = {}
        if groups is not None:
            nm = P.name_map(t)
            mapping = groups.resolve(layer, {k: nm.get(k, str(k)) for k in labels})
        rows = block_rows(args, title, layer, labels, tokens, t, groups, mapping)
        m = D.method_metrics(pb, rows, genes, fold)
        # rows are matched by position ('row'), never by K: a group row's K (its group index) can equal a label K
        m.insert(0, "block", title)
        m.insert(1, "label", [rows[i]["label"] for i in m["row"]])
        m.insert(2, "colour", [rows[i]["colour"] for i in m["row"]])
        m.insert(4, "theme", m["gene"].map(theme))
        m["layer"] = layer
        m["members"] = [",".join(str(x) for x in rows[i]["members"]) for i in m["row"]]
        frames.append(m)
        present[title] = [g for g in genes if g in pb.index]
        src = m["enrichment_source"].value_counts().to_dict()
        info.append({"title": title, "layer": layer, "pseudobulk": pbs, "markers": mk,
                     "rows": [{"K": int(r["K"]), "label": r["label"], "members": [int(x) for x in r["members"]],
                               **({"group": r["group"]} if "group" in r else {})} for r in rows],
                     "punkst_cells": int(src.get(D.SRC_PUNKST, 0)), "ratio_cells": int(src.get(D.SRC_RATIO, 0)),
                     "absent_genes": [g for g in genes if g not in pb.index]})
    unused = sorted(set(rows_spec) - used_keys)
    if unused:
        raise UserFixableError(f"--rows key(s) {unused} match no block title or layer (blocks: "
                               + ", ".join(f"{t} ({lay})" for t, lay, _, _ in blocks) + ")")
    nowhere = [g for g in genes if not any(g in v for v in present.values())]
    if nowhere:
        raise UserFixableError(f"gene(s) in no block's pseudobulk: {', '.join(nowhere)} (check the spelling, or "
                               "whether the gene is on the panel)")
    for b in info:
        if b["absent_genes"]:
            log.warning("block '%s': %d gene(s) not in its pseudobulk, no dots: %s", b["title"],
                        len(b["absent_genes"]), ", ".join(b["absent_genes"]))
    tab = pd.concat(frames, ignore_index=True)
    return tab[D.TIDY_COLS + D.DETAIL_COLS], info, pal


# ---------------------------------------------------------------- command

def _prefix(args):
    if args.out:
        return PL._out_prefix(args, KIND, None)
    s = re.sub(r"\.tsv(\.gz)?$", "", str(args.tidy))
    return s if s.endswith(f".{KIND}") else f"{s}.{KIND}"


def run(args):
    if not args.block and not args.tidy:
        raise UserFixableError("give at least one --block TITLE=LAYER:PB.tsv[:MARKERS.tsv] (or --tidy TSV)")
    if args.block and args.tidy:
        raise UserFixableError("--tidy redraws a finished table: drop --block (or --tidy)")
    if args.block and not args.out:
        raise UserFixableError("--out/-o is required with --block")
    if args.vlim <= 0 or args.cell_mm <= 0:
        raise UserFixableError("--vlim and --cell-mm must be positive")
    share_ref = _size_ref(args.size_ref)
    PL._start(args)
    pal, info = None, []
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
            want = [g for _, gs in gb for g in gs]
            miss = [g for g in want if g not in set(tab["gene"])]
            if miss:
                raise UserFixableError(f"gene(s) not in {args.tidy}: {', '.join(miss)}")
            th = D.theme_of(gb)
            tab = tab[tab["gene"].isin(want)].copy()
            tab["theme"] = tab["gene"].map(th)
            tab["_g"] = tab["gene"].map({g: i for i, g in enumerate(want)})
            tab["_b"] = tab["block"].map({b: i for i, b in enumerate(dict.fromkeys(tab["block"]))})
            tab["_r"] = tab.groupby("block", sort=False)["label"].transform(
                lambda s: s.map({v: i for i, v in enumerate(dict.fromkeys(s))}))
            tab = tab.sort_values(["_b", "_r", "_g"]).drop(columns=["_g", "_b", "_r"])
        gene_blocks = None
    else:
        if not args.genes and not args.genes_tsv:
            raise UserFixableError("give the genes: --genes 'THEME:G1,G2;THEME2:G3' or --genes-tsv GENES.tsv")
        gene_blocks = D.parse_genes(args.genes) if args.genes else D.read_genes_tsv(args.genes_tsv)
        tab, info, pal = build_table(args, gene_blocks)
    fig, finfo = D.plot_dotplot(tab, title=args.title or "", vlim=args.vlim, cell_mm=args.cell_mm,
                                size_scale=args.size_scale, share_ref=share_ref, font_size=args.font_size,
                                block_title_align=args.block_title_align, theme_headings=args.theme_headings,
                                theme_font_pt=getattr(args, "theme_font_pt", None),
                                theme_valign=getattr(args, "theme_valign", "edge"),
                                theme_wrap=getattr(args, "theme_wrap", "auto"))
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
