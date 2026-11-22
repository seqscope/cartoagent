"""`cartoagent colors`: colour tables (K name hex) for the labels of a layer.

    cartoagent colors export DATASET -l t12-f48 -o colors/f48                    # the Catalog's colours, to edit
    cartoagent colors match glom.crosstab.tsv -d DATASET -o colors/f48_by_xr     # B coloured like A
    cartoagent colors match cmp.compare-models.tsv -o colors/b_by_a             # model B coloured like model A

Every table written here is a K/hex table: pass it as `--colors LAYER:TSV` to the commands that draw labels
(`cartoagent sankey`, `draw`, `plot`).

match: colour the labels of one layer by their best-matching label of another layer.

Input: a crosstab table (`cartoagent crosstab`; score = frac_of_b, the share of the B label's mass that
falls in the A label, pooled over ROIs from `joint`) or a compare-models table (`cartoagent
compare-models`; score = similarity, or --score spatial_frac with `--spatial`). The reference layer (A, or B
with --reverse) keeps its colours (from the Dataset's Catalog with -d, from --ref-colors, or from the table's
color_a column).

Assignment: Hungarian one-to-one on the score matrix, so a reference colour is reused by at most
one label; matched labels with score >= --min-score take that colour ("matched"). Every other
label whose best score is >= --min-score takes a lighter/darker shade of its best reference
label's colour ("shade"); the rest get a palette colour far from those in use and from every
colour of the reference palette ("new").

Output: <out>.colors.tsv with columns `layer K name hex ref_layer ref_K ref_name score how`
(+ the reference layer's own rows with --include-ref, how = reference), and <out>.colors.provenance.json.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import colors as colmod, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

TABLE_COLS = ["layer", "K", "name", "hex", "ref_layer", "ref_K", "ref_name", "score", "how"]


def _doc_block(title):
    """The paragraphs of the module doc from the one starting with `title` up to the Output paragraph."""
    paras = __doc__.split("\n\n")
    i = next(i for i, p in enumerate(paras) if p.startswith(title))
    return " ".join(p.replace("\n", " ") for p in paras[i:i + 4])


def register(subparsers):
    sub = add_group(subparsers, "colors", help="colour tables (K name hex): export a layer's colours, or match "
                                               "one layer's colours to another's",
                    description="Colour-table utilities. Every table written here can be passed as "
                                "--colors LAYER:TSV to the commands that draw labels (sankey, draw, plot).")
    p = sub.add_parser("match", help="colour layer B's labels by their best-matching layer A label",
                       description=_doc_block("match:"))
    p.add_argument("table", help="<out>.crosstab.tsv (`cartoagent crosstab`) or <out>.compare-models.tsv "
                                 "(`cartoagent compare-models`)")
    add_output_args(p)
    g = p.add_argument_group("reference colours (default: the table's color_a column, if any)")
    g.add_argument("--dataset", "-d", type=stripped,
                   help="Dataset whose Catalog gives the reference layer's colours: an Alias of the active "
                        "Runbook, a CartoStore Dataset or Multi-sample dataset id, a local catalog.yaml (or its "
                        "directory), or an s3:// / https:// Catalog URL")
    g.add_argument("--sample", "-s", type=stripped,
                   help="Sample of a Multi-sample dataset given with -d (required when there are several)")
    g.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name Datasets (default: $CARTOAGENT_RUNBOOK, or the Runbook an "
                        "--out path lies in, else the Runbook the current folder lies in)")
    g.add_argument("--ref-colors", metavar="TSV", help="reference layer colours (K/hex table) instead of -d")
    p.add_argument("--reverse", action="store_true", help="colour layer A by layer B instead")
    p.add_argument("--roi", action="append", default=[],
                   help="crosstab: use these ROIs only (repeatable; default: all, pooled)")
    p.add_argument("--layer-a", help="crosstab with several layer pairs: the row layer")
    p.add_argument("--layer-b", help="crosstab with several layer pairs: the column layer")
    p.add_argument("--score", choices=("auto", "frac", "similarity", "spatial_frac"), default="auto",
                   help="auto: crosstab frac (share of the target label's mass in the reference label); "
                        "compare-models similarity (spatial_frac needs `compare-models --spatial`)")
    p.add_argument("--min-score", type=float, default=0.3,
                   help="below this a label gets a new colour instead of its best match's (default 0.3)")
    p.add_argument("--include-ref", action="store_true",
                   help="also write the reference layer's rows (one file for both layers)")
    p.set_defaults(func=run_match)

    e = sub.add_parser("export", help="write a layer's colour table from the Catalog (to edit by hand)",
                       description="Write the colour table (K name hex) of one or more layers of a Dataset, as "
                                   "the Catalog publishes it, to <out>.colors.tsv. Edit the hex column and pass "
                                   "the file back as --colors LAYER:TSV.")
    add_dataset_args(e, roi=False, positional=True)
    add_output_args(e)
    e.add_argument("--layers", "-l", required=True,
                   help="comma list of layers (model ids or '<cell model>-cell'), e.g. t12-f48,xeniumranger-cell")
    e.set_defaults(func=run_export)


# ---------------------------------------------------------------- scores

def score_matrix(df, kind, score="auto", rois=(), layer_a=None, layer_b=None):
    """(score DataFrame ref-K x target-K for orientation A->B, names_a, names_b, layer_a, layer_b, color_a)."""
    if kind == "crosstab":
        if rois:
            df = df[df["roi"].astype(str).isin(rois)]
            if df.empty:
                raise UserFixableError(f"no rows for ROI(s) {list(rois)}")
        if layer_a:
            df = df[df.layer_a == layer_a]
        if layer_b:
            df = df[df.layer_b == layer_b]
        combos = sorted(set(zip(df.layer_a, df.layer_b)))
        if not combos:
            raise UserFixableError("no crosstab rows match --layer-a/--layer-b")
        if len(combos) != 1:
            raise AmbiguousError(f"crosstab holds {len(combos)} layer pairs {combos}: pick --layer-a/--layer-b",
                                 choices=[f"{a}:{b}" for a, b in combos])
        la, lb = combos[0]
        if score not in ("auto", "frac"):
            raise UserFixableError(f"--score {score} needs a compare-models table")
        df = df[(df.K_a >= 0) & (df.K_b >= 0)].assign(joint=lambda d: d["joint"].astype(float))
        J = df.pivot_table(index="K_a", columns="K_b", values="joint", aggfunc="sum", fill_value=0.0)
        S = J / J.sum(axis=0).replace(0, np.nan)        # frac_of_b; the --reverse caller re-normalizes
        S.attrs["joint"] = J
        cola = {}
    else:
        la, lb = str(df.layer_a.iloc[0]), str(df.layer_b.iloc[0])
        col = {"auto": "similarity", "similarity": "similarity", "spatial_frac": "spatial_frac_of_b"}.get(score)
        if col is None:
            raise UserFixableError("--score frac needs a crosstab table; use similarity or spatial_frac")
        if col not in df.columns:
            raise UserFixableError(f"no column {col} (run `cartoagent compare-models --spatial`)")
        S = df.pivot_table(index="K_a", columns="K_b", values=col, aggfunc="first")
        if col == "spatial_frac_of_b":
            S.attrs["joint"] = df.pivot_table(index="K_a", columns="K_b", values="spatial_joint", aggfunc="first")
        cola = dict(zip(df.K_a.astype(int), df.color_a)) if "color_a" in df.columns else {}
    S.index, S.columns = S.index.astype(int), S.columns.astype(int)
    na = dict(zip(df.K_a.astype(int), df.name_a.astype(str)))
    nb = dict(zip(df.K_b.astype(int), df.name_b.astype(str)))
    return S, na, nb, la, lb, cola


def assign(S, ref_hex, min_score=0.3):
    """S: ref-K x target-K scores. Returns rows {K, hex, ref_K, score, how} per target K (module doc)."""
    from scipy.optimize import linear_sum_assignment
    m = np.nan_to_num(S.to_numpy(dtype=float), nan=0.0)
    r, c = linear_sum_assignment(-m)
    pick = {int(S.columns[j]): int(S.index[i]) for i, j in zip(r, c) if m[i, j] >= min_score}
    used = {ref_hex.get(k, colmod.MISSING_HEX) for k in pick.values()}
    # shades and new colours keep away from the whole reference palette, not only from the matched
    # colours: a reference label that matched nothing is still drawn in its colour next to this layer
    ref_all = set(ref_hex.values())
    nshade = {}
    rows = []
    for j, kb in enumerate(S.columns.astype(int)):
        i = int(np.argmax(m[:, j]))
        best, sc = int(S.index[i]), float(m[i, j])
        if kb in pick:
            ka = pick[kb]
            rows.append({"K": kb, "hex": ref_hex.get(ka, colmod.MISSING_HEX), "ref_K": ka,
                         "score": float(m[list(S.index).index(ka), j]), "how": "matched"})
        elif sc >= min_score:
            nshade[best] = nshade.get(best, 0) + 1
            base = ref_hex.get(best, colmod.MISSING_HEX)
            h = colmod.shade(base, nshade[best], avoid=used | (ref_all - {base}))
            used.add(h)
            rows.append({"K": kb, "hex": h, "ref_K": best, "score": sc, "how": "shade"})
        else:
            rows.append({"K": kb, "hex": None, "ref_K": best, "score": sc, "how": "new"})
    pal = colmod.palette(120)
    for row in rows:
        if row["hex"] is None:
            avoid = used | ref_all
            cand = max(pal, key=lambda h: min([colmod.distance(h, u) for u in avoid] or [999]))
            row["hex"] = cand
            used.add(cand)
            pal.remove(cand)
    return rows


def _ref_colors(args, layer, cola):
    if args.ref_colors:
        t = colmod.read_layer_colors(args.ref_colors, layer=None)
        return dict(zip(t["K"].astype(int), t["hex"])), args.ref_colors
    if args.dataset:
        from cartoagent import layers as L
        from cartoagent.dataset import open_from_args
        lay = L.resolve(open_from_args(args), layer)
        return dict(zip(lay.colors["K"].astype(int), lay.colors["hex"])), f"Dataset {args.dataset}"
    if cola:
        return cola, "table color column"
    raise UserFixableError(f"no colours for reference layer '{layer}': give -d DATASET or --ref-colors TSV")


def read_score_table(path):
    """(table, kind) where kind is 'crosstab' or 'compare-models'."""
    if not Path(path).exists():
        raise UserFixableError(f"table not found: {path}")
    df = read_tsv(path)
    cols = set(df.columns)
    if {"K_a", "K_b", "joint", "layer_a", "layer_b"} <= cols:
        kind = "crosstab"
    elif {"K_a", "K_b", "similarity"} <= cols:
        kind = "compare-models"
        if "layer_a" not in cols:
            df["layer_a"], df["layer_b"] = "A", "B"
    else:
        raise UserFixableError(f"{path}: neither a crosstab nor a compare-models table")
    for c in ("K_a", "K_b"):
        df[c] = df[c].astype(int)
    return df, kind


def run_match(args):
    df, kind = read_score_table(args.table)
    S, na, nb, la, lb, cola = score_matrix(df, kind, args.score, args.roi, args.layer_a, args.layer_b)
    if args.reverse:
        joint = S.attrs.get("joint")
        if joint is not None:     # share of the A label's mass in each B label
            S = (joint.div(joint.sum(axis=1).replace(0, np.nan), axis=0)).T
        else:
            S = S.T
        na, nb, la, lb = nb, na, lb, la
        cola = dict(zip(df.K_b.astype(int), df.color_b)) if "color_b" in df.columns else {}
    S.index, S.columns = S.index.astype(int), S.columns.astype(int)
    ref_hex, src = _ref_colors(args, la, cola)
    rows = assign(S, ref_hex, args.min_score)
    out = pd.DataFrame([{"layer": lb, "K": r["K"], "name": nb.get(r["K"], str(r["K"])), "hex": r["hex"],
                         "ref_layer": la, "ref_K": r["ref_K"], "ref_name": na.get(r["ref_K"], str(r["ref_K"])),
                         "score": r["score"], "how": r["how"]} for r in rows], columns=TABLE_COLS).sort_values("K")
    if args.include_ref:
        if la == lb:
            log.warning("both layers are called '%s': --include-ref skipped (rows would collide)", la)
        else:
            ref = pd.DataFrame([{"layer": la, "K": k, "name": na.get(k, str(k)), "hex": h, "ref_layer": la,
                                 "ref_K": k, "ref_name": na.get(k, str(k)), "score": 1.0, "how": "reference"}
                                for k, h in sorted(ref_hex.items()) if k in set(S.index)], columns=TABLE_COLS)
            out = pd.concat([ref, out], ignore_index=True)
    counts = {str(k): int(v) for k, v in out[out.layer == lb].how.value_counts().items()}
    echo(f"{lb} coloured by {la} ({src}): " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    result = {"kind": kind, "layer": lb, "ref_layer": la, "ref_colors": src, "how": counts,
              "rows": out.to_dict(orient="records")}
    if tools.is_dry_run():
        return dict(result, dry_run=True)
    o = tools.ensure_parent(args.out)
    path = str(write_tsv(out, f"{o}.colors.tsv"))
    prov = tools.write_provenance(f"{o}.colors", inputs={"table": str(args.table), "kind": kind, "ref_colors": src},
                                  outputs=[path], params={"reverse": args.reverse, "score": args.score,
                                                          "min_score": args.min_score, "rois": args.roi,
                                                          "layer_a": args.layer_a, "layer_b": args.layer_b,
                                                          "include_ref": args.include_ref},
                                  notes={"how": counts})
    echo(path)
    if prov:
        echo(str(prov))
    echo(f"use: --colors {lb}:{path}")
    return dict(result, outputs=[path], provenance=str(prov) if prov else None)


# ---------------------------------------------------------------- export

def run_export(args):
    from cartoagent import layers as L
    from cartoagent.dataset import open_from_args
    ds = open_from_args(args)
    lays = L.resolve_many(ds, args.layers)
    parts = []
    for ly in lays:
        t = ly.colors
        names = {int(k): v for k, v in (ly.names or {}).items()}
        parts.append(pd.DataFrame({"layer": ly.id, "K": t["K"].astype(int),
                                   "name": [names.get(int(k), n) for k, n in zip(t["K"], t["name"])],
                                   "hex": t["hex"]}))
        echo(f"{ly.id}: {len(t)} labels")
    out = pd.concat(parts, ignore_index=True)
    result = {"dataset": ds.name, "sample": ds.sample, "layers": [ly.id for ly in lays], "n_rows": len(out)}
    if tools.is_dry_run():
        return dict(result, dry_run=True)
    o = tools.ensure_parent(args.out)
    path = str(write_tsv(out, f"{o}.colors.tsv"))
    prov = tools.write_provenance(f"{o}.colors", inputs={"dataset": ds.name, "sample": ds.sample,
                                                         "catalog": getattr(ds, "catalog_url", None)},
                                  outputs=[path], params={"layers": [ly.id for ly in lays]})
    echo(path)
    for ly in lays:
        echo(f"use: --colors {ly.id}:{path}")
    return dict(result, outputs=[path], provenance=str(prov) if prov else None)
