"""`cartoagent plot table KIND TABLE`: a chart of any result table.

    cartoagent plot table points OUT.tsv --label K --value share --layer LAYER --names LAYER:NAMES.tsv --show-n -o OUT

KIND: bars, lines, forest, heatmap, volcano, box, violin, ridge, upset, scatter, points. The drawing is
cartoagent-lite's `plots.py` (docs/adr/0022-cartoagent-lite-is-the-base.md), whose options name the columns of the
table; nothing is computed here but the order of the labels and, for points, box and violin, the median that is drawn.

What this command adds to it:
- `--where COL=V,V` keeps rows before anything else, on the values as the table holds them;
- the labels of the chart may be label numbers (K) of a layer (`--layer`, else the one layer named in --names or
  --colors): they are shown with the layer's names (the table's `name` column, -d, --names LAYER:TSV) and colours
  (--colors LAYER:TSV, a `hex` / `color` / `colour` column of the table, -d). Without a source of colours the chart
  keeps its one colour. Two labels with one name are shown as K:name, so that they are not drawn as one;
- `--colors NAME=#HEX` for single labels or groups, over those;
- a figure of exactly the size asked for, with a caption file and a Record, and the options of every plot command
  (--spec, --text, --trim, --page).
"""

import argparse
import logging
import re
import warnings
from pathlib import Path

from cartoagent import figure_commands as FC, lite as _lite, plotting as P
from cartoagent.cli import add_group, echo
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")
T = PL.T
_plots = _lite.load("plots", needs=("draw_table", "where_rows", "where_text", "add_kind_args", "add_axis_args",
                                    "color_pairs", "split_list", "number_in", "medians", "label_order"))
KIND = "table"
# the option whose column holds the label numbers of --layer, unless --layer-col names it
LAYER_COLUMN = {"heatmap": "row", "lines": "group", "box": "group", "violin": "group", "ridge": "group"}
VALUE_COLUMN = {"bars": "value", "forest": "estimate", "points": "value", "box": "value", "violin": "value",
                "ridge": "value"}
SINGLE = {"bars": "bars", "lines": "line"}          # the --colors name of 'every other one' (else 'points')
GROUP_HELP = ("a chart of any result table: bars, lines, forest, heatmap, volcano, box, violin, ridge, upset, scatter, "
              "points")
# example lines for the --help of each kind; figure_commands.EXAMPLES['plot table KIND'] takes their place when it
# has them
EXAMPLES = {
    "bars": "cartoagent plot table bars OUT.tsv --label K --value share --low low --high high --layer LAYER "
            "--names LAYER:NAMES.tsv --sort down -o OUT",
    "lines": "cartoagent plot table lines OUT.tsv --x zone --y mean --spread sd --group layer "
             "--colors 'LAYER_A=#d55e00,LAYER_B=#0072b2' -o OUT",
    "forest": "cartoagent plot table forest OUT.tsv --label K --estimate log2_ratio --low low --high high "
              "--layer LAYER --sort down --print-width-mm 90 -o OUT",
    "heatmap": "cartoagent plot table heatmap OUT.tsv --row K --col region --value log2_ratio --center 0 "
               "--layer LAYER --names LAYER:NAMES.tsv -o OUT",
    "volcano": "cartoagent plot table volcano OUT.tsv --effect log2fc --p p --label gene --group class "
               "--genes GENE1,GENE2 -o OUT",
    "box": "cartoagent plot table box OUT.tsv --value share --group condition --order A,B -o OUT",
    "violin": "cartoagent plot table violin OUT.tsv --value share --group condition -o OUT",
    "ridge": "cartoagent plot table ridge OUT.tsv --value distance_um --weight count --bandwidth 5 --group K "
             "--layer LAYER --median -o OUT",
    "upset": "cartoagent plot table upset OUT.tsv --member gene --set-col label -o OUT",
    "scatter": "cartoagent plot table scatter OUT.tsv --x log2fc --y log2fc_predicted --size molecules --label gene "
               "--genes GENE1,GENE2 --where layer=LAYER --diagonal --print-width-mm 60 -o OUT",
    "points": "cartoagent plot table points OUT.tsv --label K --value share --layer LAYER --names LAYER:NAMES.tsv "
              "--show-n --vline 0 --print-width-mm 85 -o OUT",
}


def _help(kind):
    """The epilog and formatter of one kind's parser: its example."""
    name = f"plot table {kind}"
    if name in FC.EXAMPLES:
        return FC.help_example(name)
    return {"epilog": f"example:\n  {EXAMPLES[kind]}", "formatter_class": FC.ExampleHelp}


def register(sub):
    kinds = add_group(sub, KIND, help=GROUP_HELP,
                      description="Draw a chart of any table with a header line (tab-separated, or .csv): the options "
                                  "name its columns. The table must already hold the statistics: nothing is tested "
                                  "here. Label numbers (K) of a layer get its names and colours with --layer. Writes "
                                  "OUT.KIND.pdf and .png at the size given, OUT.KIND.caption.md and "
                                  "OUT.KIND.plot.provenance.json. Several charts are joined to one figure with "
                                  "`cartoagent figures compose`; --xlim and --ylim give them the same axes.")
    for key, value in FC.help_example("plot table").items():       # add_group takes no epilog
        setattr(sub.choices[KIND], key, value)
    for kind in _plots.KINDS:
        what = _plots.KIND_HELP[kind]
        p = kinds.add_parser(kind, help=what, description=f"{what[:1].upper()}{what[1:]}, from the columns of a "
                                                          "result table.", **_help(kind))
        p.add_argument("inputs", nargs=1, metavar="TABLE",
                       help="a table with a header line, tab-separated (.csv: comma-separated; .gz is read too)")
        p.add_argument("--out", "-o", help=f"output prefix; writes <out>.{kind}.pdf/.png, .caption.md and "
                                           ".plot.provenance.json (default: the path of the table without its ending)")
        _plots.add_kind_args(p, kind, set_flags=("--set-col",))
        for a in p._actions:
            if a.dest == "p_max":             # no cut-off by itself: the user says one, or gives the classes
                a.default = None
                a.help = "points with a p of at most this are coloured by side; give this or --group [no default]"
        _plots.add_axis_args(p.add_argument_group("words, rows and axes"), kind)
        g = p.add_argument_group("names and colours of the labels")
        g.add_argument("--layer", metavar="LAYER",
                       help="the labels of the chart are label numbers (K) of this layer: they get its names and "
                            "colours, and --order, --genes and --colors may give them by number, the safe form for "
                            "names that hold commas; --where takes the values as the table has them [the layer named "
                            "in --names or --colors, when it is one]")
        g.add_argument("--layer-col", metavar="COL",
                       help=f"the column that holds those numbers [the one of --{LAYER_COLUMN.get(kind, 'label')}]")
        g.add_argument("--colors", action="append", default=[], metavar="LAYER:TSV | NAME=#HEX,..",
                       help="LAYER:TSV, a colour table of the layer (columns K and hex or color; a cartloader -rgb.tsv); "
                            "or NAME=#HEX,NAME=#HEX, the colour of single labels or groups, by label number or by the "
                            f"text shown ('{SINGLE.get(kind, 'points')}': every other one). Repeatable")
        g.add_argument("--label-mode", choices=P.LABEL_MODES, default="K:name",
                       help="how the labels of --layer are shown [K:name]")
        g.add_argument("--name-genes", type=int, metavar="N",
                       help="shorten gene lists in parentheses of label names to their first N genes [names as they are]")
        PL._dataset_args(p)
        g = p.add_argument_group("size and files")
        g.add_argument("--title", help="a title above the chart [none]")
        g.add_argument("--print-width-mm", type=float, metavar="MM", help="exact width of the figure [a size for the "
                                                                          "kind]")
        g.add_argument("--height-mm", type=float, metavar="MM", help="height of the figure [a size for the kind]")
        g.add_argument("--font-size", type=float, default=P.FONT_SIZE, help=f"base font size in pt [{P.FONT_SIZE}]")
        g.add_argument("--dpi", type=int, default=300, help="PNG resolution [300]")
        g.add_argument("--svg", action="store_true", help="also write <out>." + kind + ".svg")
        T.add_options(p)
        p.set_defaults(func=run, kind=kind)


# ---------------------------------------------------------------- the columns, the layer, its names and colours

def columns_of(args):
    """{option: column} of the columns the chart was told to use."""
    p = argparse.ArgumentParser(add_help=False)
    _plots.add_kind_args(p, args.kind, set_flags=("--set-col",))
    return {a.dest: getattr(args, a.dest) for a in p._actions if a.metavar == "COL" and getattr(args, a.dest)}


def split_colors(specs):
    """(LAYER:TSV items, {name: colour}) of the --colors values."""
    from matplotlib.colors import is_color_like
    tables, singles = [], {}
    for spec in specs or []:
        path = spec.partition(":")[2].strip()
        if path and (Path(path).is_file() or path.lower().endswith((".tsv", ".tsv.gz", ".txt"))):
            tables.append(spec)
        elif "=" in spec:
            singles.update(_plots.color_pairs(spec))
        else:
            raise UserFixableError(f"--colors takes LAYER:TSV (a colour table) or NAME=#HEX,NAME=#HEX (single labels or "
                                   f"groups), got {spec!r}")
    for name, c in singles.items():
        if not is_color_like(c):
            raise UserFixableError(f"--colors {name}={c}: not a colour (a name or #rrggbb)")
    return tables, singles


def _canonical(layer):
    """One spelling for a layer id (t12_f48 and t12-f48); an odd id is only itself."""
    from cartoagent.dataset import canonical_layer_id
    try:
        return canonical_layer_id(layer)
    except Exception:   # noqa: BLE001
        return str(layer)


def layer_of(args, color_tables):
    """The layer whose label numbers the table holds, or None (the labels stay texts)."""
    given = [s.partition(":")[0].strip() for s in [*(args.names or []), *color_tables]]
    named = list({_canonical(s): s for s in reversed(given)}.values())[::-1]        # the spelling given first
    layer = args.layer
    if not layer and len(named) > 1:
        raise UserFixableError(f"--names and --colors name several layers ({', '.join(named)}): say with --layer which "
                               "one's label numbers the table holds")
    if not layer and named:
        layer = named[0]
    if not layer and args.dataset:
        raise UserFixableError("--layer says which layer's labels the table holds: -d gives their names and colours")
    if layer and args.kind == "upset":
        raise UserFixableError("--layer is not used by upset: its sets are shown with the texts of the table")
    if not layer and args.layer_col:
        raise UserFixableError("--layer-col says where the label numbers of a layer are: give --layer too")
    return layer


def _per_label(head, data, ks, col, names):
    """{K: value} of the first column of `names` the table has beside the K column `col` (for K_a: name_a), when each
    label has one value in it."""
    end = col[1:] if col[:1] == "K" else ""
    for name in names:
        c = name + end
        if c not in head or c == col:
            continue
        out = {}
        for k, v in zip(ks, data[c]):
            if k is not None and v.lower() not in _plots.NA:
                out.setdefault(k, set()).add(v)
        if out and all(len(v) == 1 for v in out.values()):
            return {k: next(iter(v)) for k, v in out.items()}
        if out:
            log.info("column %r holds several values for one label: not used", c)
    return {}


class Labels:
    """The label numbers of one column of the table and how they are shown. col: the column; text: {cell: shown};
    k_of: {shown: K}; hexes: {shown: colour} (empty without a source of colours)."""

    def __init__(self, args, head, data, layer, pal, columns):
        self.col = args.layer_col or columns.get(LAYER_COLUMN.get(args.kind, "label")) or columns.get("group")
        if not self.col:
            raise UserFixableError(f"--layer {layer}: say with --layer-col which column holds its label numbers")
        if self.col not in columns.values():
            raise UserFixableError(f"--layer-col {self.col!r} is not a column this chart uses ("
                                   f"{', '.join(dict.fromkeys(columns.values()))})")
        cells = _plots._col(data, head, self.col, "--layer-col")
        ks = [_whole(c) for c in cells]
        have = sorted({k for k in ks if k is not None})
        if not have:
            shown = ", ".join(list(dict.fromkeys(cells))[:4])
            raise UserFixableError(f"column {self.col!r} holds no label numbers (K) of the layer {layer}, but {shown}: "
                                   "name the column with --layer-col, or leave --layer out to show the texts")
        names = _per_label(head, data, ks, self.col, ("name",))
        hexes = _hexes(_per_label(head, data, ks, self.col, ("hex", "color", "colour")))
        self._same_layer(pal, layer)
        self.hexes = {}
        by_k = {}
        if layer in pal.tables or hexes or args.dataset:
            t = pal.table(layer, have, names=names, hexes=hexes)
            names, by_k = P.name_map(t), P.color_map(t)
        else:
            names = {**names, **pal.name_override(layer)}
        if args.names and not pal.names_used:
            log.warning("--names %s: not the layer of this table (%s): not used", ", ".join(args.names), layer)
        self.shown = {k: PL._lab(args, k, names.get(k)) for k in have}
        others = {c for c, k in zip(cells, ks) if k is None}
        many = {}
        for k, s in self.shown.items():
            many.setdefault(s, []).append(k)
        same = {s: v for s, v in many.items() if len(v) > 1 or s in others}
        for s, v in same.items():
            log.warning("%s: %s have the same name %r: shown with their numbers", layer,
                        " and ".join(map(str, v)) if len(v) > 1 else f"{v[0]} and a text of the table", s)
            for k in v:
                self.shown[k] = P.label_text(k, names.get(k), "K:name", name_genes=args.name_genes)
        self.text = {c: self.shown[k] for c, k in zip(cells, ks) if k is not None}
        self.k_of = {s: k for k, s in self.shown.items()}
        self.hexes = {self.shown[k]: by_k[k] for k in have if k in by_k}

    @staticmethod
    def _same_layer(pal, layer):
        """A colour table given under another spelling of the layer (t12_f48 for t12-f48) counts for it."""
        for other in list(pal.tables):
            if other == layer:
                continue
            if _canonical(other) == _canonical(layer):
                if layer not in pal.tables:
                    pal.tables[layer], pal.sources[layer] = pal.tables.pop(other), pal.sources.pop(other)
            else:
                log.warning("--colors %s: not the layer of this table (%s): not used", other, layer)

    def find(self, name):
        """The text shown for a label given by its number or by that text; any other text as it is."""
        return name if name in self.k_of else self.shown.get(_whole(name), name)


def _whole(text):
    """The label number a cell holds (39, 39.0), or None."""
    v = _plots.number_in(text)
    return int(v) if v is not None and abs(v) < 1e15 and v == int(v) else None


def _hexes(colors):
    from matplotlib.colors import is_color_like, to_hex
    return {k: to_hex(c) for k, c in colors.items() if is_color_like(c)}


def route_colors(args, data, labels, singles, columns):
    """(colors, label_colors) for lite's plots: the colours of the layer and of --colors NAME=#HEX by the text shown, in
    the argument that colours what this chart colours: its groups, else its labels."""
    dest = "row" if args.kind == "heatmap" else "label" if args.kind == "points" else \
        "group" if columns.get("group") else "label" if args.kind in ("bars", "forest", "scatter") else None
    col = columns.get(dest)
    values = list(dict.fromkeys(data[col])) if col else []
    out = dict(labels.hexes) if labels and labels.col == col else {}
    if out:
        out.update({v: _plots.OTHER for v in values if v not in out and v.strip().lower() in _plots.OTHER_NAMES})
    singles, colors = dict(singles), {}
    every = SINGLE.get(args.kind, "points")
    if every in singles and every not in values:
        colors[every] = singles.pop(every)
        out = {v: colors[every] for v in values}
    for name, c in singles.items():
        text = labels.find(name) if labels and labels.col == col else name
        if text in values:
            out[text] = c
        else:
            log.warning("--colors %s: nothing in this chart has that name", name)
    if dest == "group" or args.kind == "points":
        return {**colors, **out}, None
    return colors, out or None


# ---------------------------------------------------------------- the drawing

def _cut_texts(fig):
    """The texts of a figure that reach more than a pixel beyond its edge."""
    from cartoagent import figspec
    fig.canvas.draw()
    rend, page, out = fig.canvas.get_renderer(), fig.bbox, []
    for t, _, _ in figspec._figure_texts(fig):
        b = t.get_window_extent(rend)
        if b.x0 < page.x0 - 1 or b.x1 > page.x1 + 1 or b.y0 < page.y0 - 1 or b.y1 > page.y1 + 1:
            out.append(str(t.get_text()))
    return list(dict.fromkeys(out))


def drawer(args, head, data, **more):
    """draw(a) -> (figure, caption sentence) for trim.relayout; a: args, with the width to lay the figure out for."""
    def draw(a):
        import matplotlib.pyplot as plt
        ns = argparse.Namespace(**{**vars(args), "width_mm": a.print_width_mm, "exact": True, "readable": True,
                                   "plot_title": PL.math_text(args.title) if args.title else None,
                                   "math": PL.math_text, **more})
        with warnings.catch_warnings(record=True) as said:
            warnings.simplefilter("always")
            try:
                fig, cap = _plots.draw_table(ns, head, data)
            except _plots.PlotsError as e:
                raise UserFixableError(str(e)) from None
            fig.canvas.draw()
        said = [str(w.message) for w in said]
        if any("collapsed to zero" in s for s in said):
            plt.close(fig)
            raise UserFixableError("no room for the plot at this size: make it larger (--print-width-mm, --height-mm), "
                                   "or its texts smaller (--font-size, --label-mode, --name-genes)")
        for s in dict.fromkeys(said):
            log.debug("matplotlib: %s", s)
        return fig, cap
    return draw


def _drawn_order(args, data, columns, order, labels):
    """The labels in the order they are drawn, a label of the layer by its number; None for a chart without one."""
    col = columns.get(_plots.ORDER_COLUMN[args.kind])
    if not col:
        return None
    value = columns.get(VALUE_COLUMN.get(args.kind))
    sort = getattr(args, "sort", None) or ("down" if args.kind == "points" and not order else None)
    v = _plots._num(data, list(data), value, "--value") if value else None
    w = _plots._num(data, list(data), args.weight, "--weight") if getattr(args, "weight", None) else None
    names = _plots.label_order(data[col], v, order, sort if value else None, w)
    if args.kind == "points":
        have = _plots.medians(v, data[col])
        names = [n for n in names if n in have]
    return [labels.k_of.get(n, n) if labels and labels.col == col else n for n in names]


def run(args):
    from cartoagent import figures as F
    PL._start(args)
    path, kind = args.inputs[0], args.kind
    for option, v in (("--print-width-mm", args.print_width_mm), ("--height-mm", args.height_mm),
                      ("--font-size", args.font_size)):
        if v is not None and not v > 0:
            raise UserFixableError(f"{option} must be above 0, got {v:g}")
    columns = columns_of(args)
    labels = layer = None
    try:
        head, data = _plots.read_table(path)
        n_rows = len(data[head[0]])
        data = _plots.where_rows(head, data, args.where)
        for option, col in columns.items():
            if not (option == "member" and col not in data):      # upset: the members may be the rows themselves
                _plots._col(data, head, col, "--" + option.replace("_", "-"))
        args.colors, singles = split_colors(args.colors)
        layer = layer_of(args, args.colors)
        pal = PL.Palette(args)
        if layer:
            labels = Labels(args, head, data, layer, pal, columns)
            data = {**data, labels.col: [labels.text.get(c, c) for c in data[labels.col]]}
        colors, label_colors = route_colors(args, data, labels, singles, columns)

        def items(text, col):
            """A comma list of values of a column, each label number as the text shown."""
            if not text or not col:
                return text
            if not (labels and labels.col == col):
                return _plots.split_list(text, data[col])
            return [labels.find(s) for s in _plots.split_list(text, [*data[col], *labels.text])]
        order = items(args.order, columns.get(_plots.ORDER_COLUMN[kind]))
        more = {"colors": colors, "label_colors": label_colors, "order": order}
        if hasattr(args, "genes"):
            more["genes"] = items(args.genes, columns.get("label"))
        if hasattr(args, "col_order"):
            more["col_order"] = items(args.col_order, columns.get("col"))
        fig, cap = T.relayout(args, drawer(args, head, data, **more))
        drawn = _drawn_order(args, data, columns, order if isinstance(order, list) else None, labels)
        med = {}
        if kind in ("points", "box", "violin"):
            col = columns.get("label" if kind == "points" else "group")
            found = _plots.medians(_plots._num(data, head, args.value, "--value"), data[col])
            med = {str(labels.k_of.get(s, s) if labels and labels.col == col else s): {"n": n, "median": m}
                   for s, (n, m) in found.items()}
    except _plots.PlotsError as e:
        raise UserFixableError(str(e)) from None
    size = [round(float(v) * 25.4, 2) for v in fig.get_size_inches()]
    if not args.trim:
        for text in _cut_texts(fig):
            log.warning("the text %r reaches beyond the figure and is cut: make it wider (--print-width-mm), or add "
                        "--trim", text)
    prefix = PL._out_prefix(args, kind, re.sub(r"\.(csv|txt)(\.gz)?$", ".tsv", str(path)))
    files = [{"file": str(path)}] + [{"file": s.partition(":")[2].strip(), "option": o}
                                     for o, specs in (("names", args.names), ("colors", args.colors)) for s in specs]
    params = {"chart": kind, "columns": columns, "where": list(args.where or []), "layer": layer,
              "layer_col": labels.col if labels else None, "label_mode": args.label_mode if labels else None,
              "order": drawn, "sort": getattr(args, "sort", None), "size_mm": size,
              "print_width_mm": args.print_width_mm, "font_size": args.font_size}
    n_drawn = len(data[head[0]])
    notes = {"rows": n_rows, "rows_drawn": n_drawn, "color_sources": dict(pal.sources), "medians": med}
    formats = ("pdf", "png") + (("svg",) if args.svg else ())
    paths = PL._finish(fig, prefix, args, {"files": files}, params, notes,
                       saver=lambda f, pre: F.save_exact(f, pre, dpi=args.dpi, formats=formats))
    caption = None
    if paths:
        caption = f"{prefix}.caption.md"
        text = f"{cap} From the table {Path(path).name}.{_plots.where_text(args.where)}"
        text += " Label names are draft names." if PL._names_note(args) else ""
        Path(caption).write_text(text + "\n", encoding="utf-8")
        echo(caption)
        size = args._written[-1].get("size_mm") or size
    return PL._result(args, KIND, chart=kind, layer=layer, order=drawn, rows_drawn=n_drawn, medians=med, size_mm=size,
                      caption=caption)
