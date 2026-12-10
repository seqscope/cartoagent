"""Resolution summary of annotation layers from `cartoagent composition` and `cartoagent crosstab` tables (pandas
aggregation only; no statistics, no new test).

Usage:
  .venv/bin/python skills/compare-annotations/reference/cartoagent/resolution_summary.py \\
      --composition C.composition.tsv [--composition C2.composition.tsv ...] \\
      [--crosstab X.crosstab.tsv ...] [--layers L1,L2,..] -o OUT

Reads the columns cartoagent writes:
  composition  roi layer K name fraction coverage (+ total_count labeled_mass sample)
  crosstab     roi layer_a K_a name_a layer_b K_b name_b joint frac_of_a frac_of_b log2oe (+ both_coverage sample)
Tables made with --groups work the same way (K = group number, name = group).

Writes:
  OUT.summary.tsv  per ROI x layer: coverage, total_count, labeled_mass, labels >= 5 % / >= 1 % of the labelled
                   mass, effective number of labels (exp of the Shannon entropy of the fractions), top 3 labels
  OUT.splits.tsv   per crosstab x ROI x A label (>= --min-a of the ROI): how its mass splits over B labels (those
                   >= --min-split of the A label)
  OUT.shared.tsv   per crosstab x ROI x B label (>= --min-b of the ROI): which A labels give >= --min-share of it
  OUT.resolution.provenance.json
The share of the ROI (`share_of_roi`) comes from the composition table of that ROI and layer
(share_basis 'composition'); when no composition table holds them it is the label's share of the crosstab's joint
mass, i.e. of the molecules labelled in both layers (share_basis 'crosstab'). Fractions are of the labelled mass:
quote coverage next to them. Missing (K < 0) is never a label.

ROIs are keyed sample/roi when the tables, taken together, hold more than one Sample; otherwise by roi alone.
Exit 4 when a table lacks a needed column or lists one (ROI, layer, K) twice (the same table passed twice).
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

COMP_NEEDED = ["roi", "layer", "K", "name", "fraction", "coverage"]
CT_NEEDED = ["roi", "layer_a", "K_a", "name_a", "layer_b", "K_b", "name_b", "joint", "frac_of_a", "frac_of_b",
             "log2oe"]
SUMMARY_COLS = ["roi", "layer", "coverage", "total_count", "labeled_mass", "n_labels_ge5pct", "n_labels_ge1pct",
                "effective_n_labels", "top3"]
SPLITS_COLS = ["roi", "layer_a", "K_a", "name_a", "layer_b", "share_of_roi", "share_basis", "mass", "both_coverage",
               "n_b_labels_ge_min", "top_b_share", "b_labels"]
SHARED_COLS = ["roi", "layer_b", "K_b", "name_b", "layer_a", "share_of_roi", "share_basis", "mass", "both_coverage",
               "n_a_labels_ge_min", "a_labels"]


class InputError(Exception):
    """A table the script cannot use (exit 4)."""


def read_tables(paths, needed, what):
    parts = []
    for p in paths:
        df = pd.read_csv(p, sep="\t")
        miss = [c for c in needed if c not in df.columns]
        if miss:
            raise InputError(f"{p}: not a cartoagent {what} table (missing column(s) {', '.join(miss)})")
        df["_file"] = str(p)
        parts.append(df)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=needed + ["_file"])


def _label(k):
    """A K as int when it is a whole number, else as text (group or label names)."""
    try:
        f = float(k)
    except (TypeError, ValueError):
        return str(k).strip()
    return int(f) if np.isfinite(f) and f == int(f) else str(k).strip()


def _is_missing(k):
    return isinstance(k, int) and k < 0


def multi_sample(*tables):
    """True when the tables, taken together, hold more than one Sample."""
    samples = set()
    for t in tables:
        if t is not None and "sample" in t.columns:
            samples |= set(t["sample"].dropna().astype(str))
    return len(samples) > 1


def roi_key(df, multi):
    if multi and "sample" in df.columns:
        return df["sample"].astype(str) + "/" + df["roi"].astype(str)
    return df["roi"].astype(str)


def prepare_composition(comp, multi):
    comp = comp.copy()
    comp["K"] = [_label(k) for k in comp["K"]]
    comp = comp[[not _is_missing(k) for k in comp["K"]]]
    comp["roi_key"] = roi_key(comp, multi)
    dup = comp.duplicated(["roi_key", "layer", "K"], keep=False)
    if dup.any():
        r = comp[dup].iloc[0]
        raise InputError(f"composition: ROI '{r.roi_key}', layer '{r.layer}', K {r.K} appears more than once "
                         f"({', '.join(sorted(set(comp.loc[dup, '_file'])))}): pass each table once")
    return comp


def prepare_crosstab(ct, multi):
    ct = ct.copy()
    ct["K_a"] = [_label(k) for k in ct["K_a"]]
    ct["K_b"] = [_label(k) for k in ct["K_b"]]
    ct = ct[[not (_is_missing(a) or _is_missing(b)) for a, b in zip(ct["K_a"], ct["K_b"])]]
    ct["roi_key"] = roi_key(ct, multi)
    dup = ct.duplicated(["roi_key", "layer_a", "layer_b", "K_a", "K_b"], keep=False)
    if dup.any():
        r = ct[dup].iloc[0]
        raise InputError(f"crosstab: ROI '{r.roi_key}', {r.layer_a} {r.K_a} x {r.layer_b} {r.K_b} appears more than "
                         f"once ({', '.join(sorted(set(ct.loc[dup, '_file'])))}): pass each table once")
    return ct


def _first(g, col):
    if col not in g.columns or not len(g):
        return np.nan
    v = pd.to_numeric(g[col], errors="coerce").dropna()
    return float(v.iloc[0]) if len(v) else np.nan


def _r(x, nd):
    return round(float(x), nd) if pd.notna(x) else np.nan


def comp_summary(comp, layer_order=None):
    """One row per (ROI, layer): coverage, totals, label counts above 5 % and 1 %, effective number, top 3."""
    rows = []
    for (roi, layer), g in comp.groupby(["roi_key", "layer"], sort=False):
        frac = pd.to_numeric(g["fraction"], errors="coerce")
        h = g.assign(fval=frac)[frac > 0].sort_values("fval", ascending=False, kind="stable")
        p = h["fval"].to_numpy(dtype=float)
        rows.append({
            "roi": roi, "layer": layer, "coverage": _r(_first(g, "coverage"), 3),
            "total_count": _r(_first(g, "total_count"), 1), "labeled_mass": _r(_first(g, "labeled_mass"), 1),
            "n_labels_ge5pct": int((p >= 0.05).sum()), "n_labels_ge1pct": int((p >= 0.01).sum()),
            "effective_n_labels": round(float(np.exp(-(p * np.log(p)).sum())), 2) if len(p) else 0.0,
            "top3": "; ".join(f"{r.K}:{r.name} {r.fval * 100:.1f}%" for r in h.head(3).itertuples()),
        })
    out = pd.DataFrame(rows, columns=SUMMARY_COLS)
    if not len(out):
        return out
    seen = list(dict.fromkeys(out["layer"]))
    order = [x for x in (layer_order or []) if x in seen] + [x for x in seen if x not in (layer_order or [])]
    out["_lo"] = out["layer"].map({x: i for i, x in enumerate(order)})
    out["_ro"] = out["roi"].map({x: i for i, x in enumerate(dict.fromkeys(out["roi"]))})
    return out.sort_values(["_ro", "_lo"], kind="stable").drop(columns=["_lo", "_ro"]).reset_index(drop=True)


def _shares(comp, g, roi, layer, kcol):
    """({K: share of the ROI}, basis): from the composition table when it holds (roi, layer), else from the
    crosstab's own joint mass (molecules labelled in both layers)."""
    c = comp[(comp["roi_key"] == roi) & (comp["layer"] == layer)] if comp is not None else None
    if c is not None and len(c):
        return dict(zip(c["K"], pd.to_numeric(c["fraction"], errors="coerce").fillna(0.0))), "composition"
    joint = pd.to_numeric(g["joint"], errors="coerce").fillna(0.0)
    tot = float(joint.sum())
    s = joint.groupby(g[kcol]).sum() / tot if tot > 0 else joint.groupby(g[kcol]).sum() * 0.0
    return s.to_dict(), "crosstab"


def splits(ct, comp, min_a=0.05, min_split=0.05):
    """For each A label with >= min_a of the ROI: the B labels taking >= min_split of its crosstab mass."""
    rows = []
    for (roi, la, lb), g in ct.groupby(["roi_key", "layer_a", "layer_b"], sort=False):
        share, basis = _shares(comp, g, roi, la, "K_a")
        for ka, h in g.groupby("K_a", sort=False):
            if share.get(ka, 0.0) < min_a:
                continue
            h = h.assign(fval=pd.to_numeric(h["frac_of_a"], errors="coerce").fillna(0.0))
            h = h.sort_values("fval", ascending=False, kind="stable")
            big = h[h["fval"] >= min_split]
            rows.append({"roi": roi, "layer_a": la, "K_a": ka, "name_a": h["name_a"].iloc[0], "layer_b": lb,
                         "share_of_roi": round(float(share[ka]), 3), "share_basis": basis,
                         "mass": round(float(pd.to_numeric(h["joint"], errors="coerce").sum()), 1),
                         "both_coverage": _r(_first(h, "both_coverage"), 3),
                         "n_b_labels_ge_min": len(big), "top_b_share": round(float(h["fval"].iloc[0]), 3),
                         "b_labels": "; ".join(f"{r.K_b}:{r.name_b} {r.fval * 100:.0f}% (log2oe {r.log2oe:.1f})"
                                               for r in big.itertuples())})
    out = pd.DataFrame(rows, columns=SPLITS_COLS)
    return out.sort_values(["roi", "layer_a", "share_of_roi"], ascending=[True, True, False], kind="stable") \
        .reset_index(drop=True) if len(out) else out


def shared(ct, comp, min_b=0.05, min_share=0.10):
    """For each B label with >= min_b of the ROI: the A labels giving >= min_share of its crosstab mass."""
    rows = []
    for (roi, la, lb), g in ct.groupby(["roi_key", "layer_a", "layer_b"], sort=False):
        share, basis = _shares(comp, g, roi, lb, "K_b")
        for kb, h in g.groupby("K_b", sort=False):
            if share.get(kb, 0.0) < min_b:
                continue
            h = h.assign(fval=pd.to_numeric(h["frac_of_b"], errors="coerce").fillna(0.0))
            h = h.sort_values("fval", ascending=False, kind="stable")
            big = h[h["fval"] >= min_share]
            rows.append({"roi": roi, "layer_b": lb, "K_b": kb, "name_b": h["name_b"].iloc[0], "layer_a": la,
                         "share_of_roi": round(float(share[kb]), 3), "share_basis": basis,
                         "mass": round(float(pd.to_numeric(h["joint"], errors="coerce").sum()), 1),
                         "both_coverage": _r(_first(h, "both_coverage"), 3), "n_a_labels_ge_min": len(big),
                         "a_labels": "; ".join(f"{r.K_a}:{r.name_a} {r.fval * 100:.0f}%" for r in big.itertuples())})
    out = pd.DataFrame(rows, columns=SHARED_COLS)
    return out.sort_values(["roi", "layer_b", "share_of_roi"], ascending=[True, True, False], kind="stable") \
        .reset_index(drop=True) if len(out) else out


def resolution_summary(comp_paths, crosstab_paths=(), layers=None, min_a=0.05, min_split=0.05, min_b=0.05,
                       min_share=0.10):
    """{'summary': DataFrame, 'splits': DataFrame or None, 'shared': DataFrame or None}."""
    comp = read_tables(comp_paths, COMP_NEEDED, "composition")
    ct = read_tables(crosstab_paths, CT_NEEDED, "crosstab") if crosstab_paths else None
    multi = multi_sample(comp, ct)
    comp = prepare_composition(comp, multi)
    res = {"summary": comp_summary(comp, layers), "splits": None, "shared": None}
    if ct is not None:
        ct = prepare_crosstab(ct, multi)
        res["splits"] = splits(ct, comp, min_a, min_split)
        res["shared"] = shared(ct, comp, min_b, min_share)
        held = set(zip(comp["roi_key"], comp["layer"]))
        res["crosstab_only"] = sorted({f"{r}:{lay}" for r, la, lb in
                                       ct[["roi_key", "layer_a", "layer_b"]].drop_duplicates().itertuples(index=False)
                                       for lay in (la, lb) if (r, lay) not in held})
    return res


def _write_provenance(out, inputs, outputs, params):
    try:
        from cartoagent import tools
    except ImportError:          # run outside the cartoagent environment: tables only
        return None
    return tools.write_provenance(out, kind="resolution", inputs=inputs, outputs=outputs, params=params,
                                  notes="skills/compare-annotations/reference/cartoagent/resolution_summary.py (argv[0] is this "
                                        "script, not the cartoagent CLI); pandas aggregation of composition and "
                                        "crosstab tables, no statistics")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--composition", action="append", required=True, metavar="TSV",
                    help="`cartoagent composition` table (repeatable; tables of several Samples may be mixed)")
    ap.add_argument("--crosstab", action="append", default=[], metavar="TSV",
                    help="`cartoagent crosstab` table (repeatable)")
    ap.add_argument("--layers", help="layer order of the summary table (comma list; other layers follow)")
    ap.add_argument("--min-a", type=float, default=0.05,
                    help="splits: A labels with at least this share of the ROI (default 0.05; a reading choice)")
    ap.add_argument("--min-split", type=float, default=0.05,
                    help="splits: list B labels taking at least this share of the A label (default 0.05)")
    ap.add_argument("--min-b", type=float, default=0.05,
                    help="shared: B labels with at least this share of the ROI (default 0.05)")
    ap.add_argument("--min-share", type=float, default=0.10,
                    help="shared: list A labels giving at least this share of the B label (default 0.10)")
    ap.add_argument("-o", "--out", required=True, help="output prefix")
    a = ap.parse_args(argv)
    try:
        res = resolution_summary(a.composition, a.crosstab, a.layers.split(",") if a.layers else None,
                                 a.min_a, a.min_split, a.min_b, a.min_share)
    except (InputError, FileNotFoundError) as e:
        print(f"resolution_summary: {e}", file=sys.stderr)
        return 4
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for kind in ("summary", "splits", "shared"):
        if res[kind] is not None:
            p = Path(f"{out}.{kind}.tsv")
            res[kind].to_csv(p, sep="\t", index=False)
            written.append(p)
    if res.get("crosstab_only"):
        print("resolution_summary: share_of_roi from the crosstab (no composition table) for "
              + ", ".join(res["crosstab_only"]), file=sys.stderr)
    _write_provenance(out, {"composition": a.composition, "crosstab": a.crosstab}, written,
                      {"layers": a.layers, "min_a": a.min_a, "min_split": a.min_split, "min_b": a.min_b,
                       "min_share": a.min_share, "crosstab_only": res.get("crosstab_only", [])})
    for p in written:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
