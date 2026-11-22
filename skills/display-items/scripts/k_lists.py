"""Label lists from `cartoagent composition` tables, for legends (`plot panel --legend LAYER:TSV:K,K`), `-k LAYER:K,K`,
crosstab `--rows/--cols` and `draw --channels` (pandas aggregation only; no statistics).

Usage:
  .venv/bin/python skills/display-items/scripts/k_lists.py C.composition.tsv [C2.composition.tsv ...] \\
      [--min 0.01] [--layers L1,L2] [--rois R1,R2] [--per-roi] [--always LAYER:K,K ...] [-o OUT.tsv]

Prints one line per layer, `LAYER<TAB>K,K,...`: every label whose fraction reaches --min in at least one selected
ROI (the union over ROIs, so one list fits every panel of an item), ordered by its largest fraction. --per-roi
prints `ROI<TAB>LAYER<TAB>K,K` instead (ROIs of several Samples as sample/roi). --always adds labels the text
discusses even when they are small. Missing (a negative numeric K) is never listed. A K that is not a number (a
group or label name) is kept as text, and the layers holding such K are named on stderr. Fractions are of the
labelled mass, as in the table; report coverage separately.

In a notebook, run it as a step that writes the lists to a file (nb.script with -o) and read them from there, so
the commands stay checkable; in the run.sh of a Runbook of the earlier layout, the same with -o.
"""
import argparse
import sys

import pandas as pd


def roi_key(df):
    if "sample" in df.columns and df["sample"].nunique() > 1:
        return df["sample"].astype(str) + "/" + df["roi"].astype(str)
    return df["roi"].astype(str)


def _label(k):
    """A K as int when it is a whole number, else as text."""
    try:
        f = float(k)
    except (TypeError, ValueError):
        return str(k).strip()
    return int(f) if f == int(f) else str(k).strip()


def k_lists(comp, min_frac=0.01, layers=None, rois=None, per_roi=False, always=None):
    """{(roi or None, layer): [K, ...]} ordered by the largest fraction, descending. Numeric K are ints and
    negative ones (missing) are dropped; non-numeric K (group or label names) are kept as text and the layers that
    hold them are named on stderr."""
    comp = comp[comp["K"].notna() & (comp["K"].astype(str).str.strip() != "")]
    num = pd.to_numeric(comp["K"], errors="coerce")
    text = num.isna()
    if text.any():
        names = sorted(set(comp.loc[text, "layer"].astype(str)))
        print(f"k_lists: non-numeric K kept as text in layer(s): {', '.join(names)}", file=sys.stderr)
    df = comp[text | (num >= 0)].copy()
    df["K"] = [_label(k) for k in df["K"]]
    df["roi_key"] = roi_key(df)
    if layers:
        df = df[df["layer"].isin(layers)]
    if rois:
        df = df[df["roi_key"].isin(rois) | df["roi"].astype(str).isin(rois)]
    out = {}
    keys = ["roi_key", "layer"] if per_roi else ["layer"]
    for key, g in df.groupby(keys, sort=False):
        if per_roi:
            roi, layer = key
        else:
            roi, layer = None, key if isinstance(key, str) else key[0]
        best = g.groupby("K", sort=False)["fraction"].max()     # K may mix ints and text
        ks = list(best[best >= min_frac].sort_values(ascending=False, kind="stable").index)
        for k in (always or {}).get(layer, []):
            if k not in ks:
                ks.append(k)
        out[(roi, layer)] = ks
    return out


def parse_always(specs):
    out = {}
    for s in specs or []:
        layer, _, ks = s.partition(":")
        if not ks:
            sys.exit(f"--always needs LAYER:K,K, got '{s}'")
        out.setdefault(layer, []).extend(_label(k) for k in ks.split(",") if k.strip())
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tables", nargs="+", help="`cartoagent composition` TSVs")
    ap.add_argument("--min", type=float, default=0.01, help="minimum fraction in at least one ROI (default 0.01)")
    ap.add_argument("--layers", help="comma list of layers (default: all)")
    ap.add_argument("--rois", help="comma list of ROI names (or sample/roi) (default: all)")
    ap.add_argument("--per-roi", action="store_true", help="one list per ROI and layer")
    ap.add_argument("--always", action="append", default=[], metavar="LAYER:K,K",
                    help="labels to include regardless of --min (repeatable)")
    ap.add_argument("-o", "--out", help="also write the lines to this TSV")
    a = ap.parse_args(argv)
    comp = pd.concat([pd.read_csv(p, sep="\t") for p in a.tables], ignore_index=True)
    res = k_lists(comp, a.min, a.layers.split(",") if a.layers else None,
                  a.rois.split(",") if a.rois else None, a.per_roi, parse_always(a.always))
    lines = [("\t".join(([roi] if a.per_roi else []) + [layer, ",".join(map(str, ks))]))
             for (roi, layer), ks in res.items()]
    print("\n".join(lines))
    if a.out:
        with open(a.out, "w") as fh:
            fh.write("\t".join((["roi"] if a.per_roi else []) + ["layer", "K"]) + "\n")
            fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
