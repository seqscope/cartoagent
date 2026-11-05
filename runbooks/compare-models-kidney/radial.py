"""Radial profile of labels and genes around each detected glomerulus (aggregates `cartoagent extract` tables).

For every molecule of a glomerulus neighbourhood: r = distance to the ROI centre / the ROI radius (rois.tsv from
`roi detect`, a circle fitted to the podocyte + capillary gene signature, so r = 1 is the approximate glomerulus
edge). Per radial bin and series (a t12-f48 label as the molecule's top label K1, or a gene set), the share of the
series' molecules in the bin, divided by the bin's share of the area (ring area), pooled over glomeruli:
a value > 1 means the series is concentrated at that radius. Descriptive only; no test.

usage: python radial.py --rois rois.tsv --extract DIR --series 'NAME=K:31' --series 'NAME=G:PDPN,GPRC5A' ... --out PREFIX
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rois", required=True)
    ap.add_argument("--extract", required=True, help="folder with <roi_id>.molecules.tsv")
    ap.add_argument("--layer", default="t12-f48")
    ap.add_argument("--series", action="append", required=True)
    ap.add_argument("--rmax", type=float, default=1.8)
    ap.add_argument("--step", type=float, default=0.1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rois = pd.read_csv(a.rois, sep="\t")
    edges = np.arange(0, a.rmax + 1e-9, a.step)
    ring = np.diff(edges ** 2)                        # ring area in units of pi * radius^2
    ring_share = ring / ring.sum()
    series = []
    for s in a.series:
        name, spec = s.split("=", 1)
        kind, vals = spec.split(":", 1)
        series.append((name, kind, vals.split(",")))
    counts = {n: np.zeros(len(edges) - 1) for n, _, _ in series}
    per_roi = []
    for _, r in rois.iterrows():
        f = Path(a.extract) / f"{r.roi_id}.molecules.tsv"
        if not f.is_file():
            continue
        m = pd.read_csv(f, sep="\t", usecols=["x", "y", "gene", "count", f"{a.layer}_K1"])
        d = np.hypot(m.x - r.cx, m.y - r.cy) / r.radius
        keep = d < a.rmax
        m, d = m[keep], d[keep]
        b = np.digitize(d, edges) - 1
        for name, kind, vals in series:
            sel = (m[f"{a.layer}_K1"].isin([int(v) for v in vals]) if kind == "K" else m.gene.isin(vals)).to_numpy()
            w = m["count"].to_numpy()[sel]
            c = np.bincount(b[sel], weights=w, minlength=len(edges) - 1)[: len(edges) - 1]
            counts[name] += c
            tot = c.sum()
            per_roi.append({"roi": r.roi_id, "series": name, "n": tot,
                            "inside_0.8": c[edges[1:] <= 0.8 + 1e-9].sum() / tot if tot else np.nan,
                            "rim_0.8_1.2": c[(edges[:-1] >= 0.8 - 1e-9) & (edges[1:] <= 1.2 + 1e-9)].sum() / tot if tot else np.nan,
                            "outside_1.2": c[edges[:-1] >= 1.2 - 1e-9].sum() / tot if tot else np.nan})
    rows = []
    for name, _, _ in series:
        c = counts[name]
        share = c / c.sum()
        for i in range(len(c)):
            rows.append({"series": name, "r_lo": round(edges[i], 3), "r_hi": round(edges[i + 1], 3), "n": c[i],
                         "share": share[i], "enrichment": share[i] / ring_share[i]})
    prof = pd.DataFrame(rows)
    prof.to_csv(a.out + ".radial.tsv", sep="\t", index=False)
    pr = pd.DataFrame(per_roi)
    pooled = pr.groupby("series").apply(lambda g: pd.Series({
        "n": g.n.sum(), **{c: np.average(g[c], weights=g.n) for c in ("inside_0.8", "rim_0.8_1.2", "outside_1.2")}}),
        include_groups=False).reset_index()
    pooled["roi"] = "pooled"
    pd.concat([pr, pooled]).to_csv(a.out + ".radial-zones.tsv", sep="\t", index=False)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(4.6, 2.8), dpi=200)
    mid = (edges[:-1] + edges[1:]) / 2
    for name, _, _ in series:
        p = prof[prof.series == name]
        ax.plot(mid, p.enrichment, marker="o", ms=2.5, lw=1.2, label=name)
    ax.axvline(1.0, color="#888888", lw=0.8, ls="--")
    ax.text(1.01, ax.get_ylim()[1] * 0.95, "ROI edge", fontsize=6, color="#555555", va="top")
    ax.set_xlabel("distance from glomerulus centre / ROI radius", fontsize=7)
    ax.set_ylabel("share of molecules / share of area", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=5.5, frameon=False)
    ax.set_title("Radial profile around 5 glomeruli (pooled)", fontsize=7.5)
    fig.tight_layout()
    fig.savefig(a.out + ".radial.png")
    print(pooled.to_string(index=False))


if __name__ == "__main__":
    main()
