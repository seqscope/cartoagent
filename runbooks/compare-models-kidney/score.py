"""Score how well each model's labels characterize marker-defined cell types and programs in a region, and how
much two models agree molecule by molecule. Aggregates `cartoagent pseudobulk --hard`, `composition --hard` and
`crosstab --hard` tables; computes nothing from molecules itself.

  python score.py markers   --markers markers.tsv --region glomeruli --pb LAYER=FILE[,FILE..] [--pb ...] \
                            --names composition.tsv --out PREFIX
  python score.py agreement --crosstab FILE [--crosstab ...] --group ROI=REGION,.. --out PREFIX
  python score.py enrich    --region-pb FILE [FILE ..] --whole-pb FILE --out PREFIX

markers.tsv rows: region, cell_type, kind (cell = a cell type, program = a gene program, background = lineage
genes that are present in the region but not scored), parent (a broader set of the same lineage, e.g. Treg ->
T cell), genes.

markers: for each scored set S, layer and label k:
  capture(k)     = molecules of S labelled k / all molecules of S in the region (the region's gene totals are,
                   per gene, the largest count any layer labels there, so a layer's unlabelled molecules count
                   as missed)
  specificity(k) = molecules of S labelled k / molecules of every set, background included, labelled k. Sets of
                   the same lineage (S's parent and S's children) are left out of the denominator, so a CD8 T
                   label is not penalised for holding the general T-cell genes.
  f1(k)          = harmonic mean of capture(k) and specificity(k)
  The reported label is the one with the highest F1 (best_K); most_K is the label holding the most of S.
  owned_capture  = share of S in every label that S owns: S holds at least half of the label's set molecules
                   (same denominator as specificity), is at least 2x enriched in it, and the label holds at least
                   1% of S and 20 of its molecules. It does not penalise a model that splits a type into
                   subtypes, and it is 0 when S is merged into another type's label.
  summary: mean F1 and number resolved (owned_capture >= 0.5), separately for cell types and programs, over
           sets with at least --min-molecules molecules.
agreement: per region and pair of layers, over molecules labelled in both: normalized mutual information (NMI,
  arithmetic normalisation), adjusted Rand index (ARI), and the two one-way measures a_within_b = 1 - H(B|A)/H(B)
  (1 when every label of A sits inside one label of B: A refines B) and b_within_a = 1 - H(A|B)/H(A); plus each
  label's best match in the other layer.
"""

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd

OWN_SHARE = 0.5     # S holds at least half of the label's set molecules
OWN_ENRICH = 2.0    # ... is at least 2x enriched in the label
OWN_MIN_FRAC = 0.01  # ... and the label holds at least 1% of S
OWN_MIN_N = 20      # ... and at least 20 of S's molecules


def read_markers(path, region):
    t = pd.read_csv(path, sep="\t", comment="#", keep_default_na=False)
    t = t[t["region"] == region]
    sets = {r.cell_type: dict(genes=[g.strip() for g in r.genes.split(",") if g.strip()], kind=r.kind,
                              parent=r.parent or None) for r in t.itertuples()}
    for name, s in sets.items():
        s["relatives"] = {p for p in [s["parent"]] if p} | {c for c, o in sets.items() if o["parent"] == name}
    return sets


def read_pb(path):
    t = pd.read_csv(path, sep="\t").set_index("gene")
    t.columns = [int(c) for c in t.columns]
    return t


def _score(pb, totals, sets, lab_names):
    """Rows of metrics for every scored set of one layer's pseudobulk `pb` against gene `totals`."""
    n_all = float(totals.sum())
    per_label = pb.sum(axis=0)
    counts = {}
    for name, s in sets.items():
        g = [x for x in s["genes"] if x in pb.index]
        counts[name] = pb.loc[g].sum(axis=0) if g else pd.Series(0.0, index=pb.columns)
    counts = pd.DataFrame(counts).fillna(0.0)                     # label x set
    rows = []
    for name, s in sets.items():
        if s["kind"] == "background":
            continue
        present = [x for x in s["genes"] if x in totals.index]
        total_s = float(totals.reindex(present).fillna(0).sum())
        sc = counts[name]
        others = [c for c in counts.columns if c not in s["relatives"]]   # S itself, unrelated sets, background
        denom = counts[others].sum(axis=1)
        if not total_s or sc.sum() == 0:
            rows.append(dict(cell_type=name, kind=s["kind"], n_genes=len(present), marker_molecules=int(total_s),
                             labelled=math.nan, best_K=-1, best_name="", capture=math.nan, specificity=math.nan,
                             f1=math.nan, most_K=-1, most_name="", most_capture=math.nan, enrichment=math.nan,
                             owned_labels="", owned_capture=math.nan))
            continue
        cap = sc / total_s
        spec = sc / denom.replace(0, np.nan)
        f1 = (2 * cap * spec / (cap + spec)).fillna(0.0)
        k = int(f1.idxmax())
        km = int(sc.idxmax())
        enr = (sc / per_label.replace(0, np.nan)) / (total_s / n_all)
        own = (spec >= OWN_SHARE) & (enr >= OWN_ENRICH) & (cap >= OWN_MIN_FRAC) & (sc >= OWN_MIN_N)
        owned = [int(x) for x in own.index[own.fillna(False)]]
        rows.append(dict(cell_type=name, kind=s["kind"], n_genes=len(present), marker_molecules=int(round(total_s)),
                         labelled=round(float(sc.sum()) / total_s, 4), best_K=k, best_name=lab_names.get(k, str(k)),
                         capture=round(float(cap[k]), 4), specificity=round(float(spec[k]), 4),
                         f1=round(float(f1[k]), 4), most_K=km, most_name=lab_names.get(km, str(km)),
                         most_capture=round(float(cap[km]), 4), enrichment=round(float(enr[k]), 2),
                         owned_labels=",".join(f"{x}:{lab_names.get(x, x)}" for x in owned),
                         owned_capture=round(float(cap.reindex(owned).sum()), 4)))
    return rows


def _summary(t, min_molecules):
    kept = t[t["marker_molecules"] >= min_molecules]
    out = []
    for layer, g in kept.groupby("layer", sort=False):
        r = {"layer": layer}
        for kind, label in (("cell", "cell_types"), ("program", "programs")):
            h = g[g["kind"] == kind]
            r[f"mean_f1_{label}"] = round(h["f1"].mean(), 4) if len(h) else math.nan
            r[f"resolved_{label}"] = int((h["owned_capture"] >= 0.5).sum())
            r[f"n_{label}"] = len(h)
        r["distinct_best_cell_types"] = g.loc[g["kind"] == "cell", "best_K"].nunique()
        out.append(r)
    return pd.DataFrame(out).sort_values("mean_f1_cell_types", ascending=False)


def score_markers(args):
    """--pb LAYER=FILE[,FILE..]: one file per ROI, the same ROIs for every layer (checked by file name)."""
    sets = read_markers(args.markers, args.region)
    names = pd.read_csv(args.names, sep="\t")
    layers, roi_names = {}, None
    for spec in args.pb:
        layer, files = spec.split("=", 1)
        files = files.split(",")
        rn = [Path(f).name.split(".")[-3] for f in files]
        if roi_names is None:
            roi_names = rn
        elif rn != roi_names:
            raise SystemExit(f"--pb {layer}: ROIs {rn} differ from {roi_names}")
        layers[layer] = [read_pb(f) for f in files]
    roi_totals = []
    for i in range(len(roi_names)):
        sums = pd.concat([layers[L][i].sum(axis=1).rename(L) for L in layers], axis=1).fillna(0)
        roi_totals.append(sums.max(axis=1))
    totals = pd.concat(roi_totals, axis=1).fillna(0).sum(axis=1)
    rows, per_roi = [], []
    for layer, pbs in layers.items():
        lab_names = {int(r.K): r.name for r in names[names["layer"] == layer].itertuples()}
        pooled = pd.concat(pbs).groupby(level=0).sum()
        rows += [dict(region=args.region, layer=layer, **r) for r in _score(pooled, totals, sets, lab_names)]
        if len(pbs) > 1:
            for name, pb, tot in zip(roi_names, pbs, roi_totals):
                per_roi += [dict(region=args.region, roi=name, layer=layer, **r)
                            for r in _score(pb, tot, sets, lab_names)]
    out = pd.DataFrame(rows)
    out.to_csv(f"{args.out}.scores.tsv", sep="\t", index=False)
    dropped = sorted(set(out.loc[out["marker_molecules"] < args.min_molecules, "cell_type"]))
    if dropped:
        print(f"left out of the means (< {args.min_molecules} marker molecules): {', '.join(dropped)}")
    summ = _summary(out, args.min_molecules)
    summ.insert(0, "region", args.region)
    summ.to_csv(f"{args.out}.summary.tsv", sep="\t", index=False)
    print(out.to_string(index=False))
    print(summ.to_string(index=False))
    if per_roi:
        pr = pd.DataFrame(per_roi)
        pr = pr[(pr["kind"] == "cell") & ~pr["cell_type"].isin(dropped)]
        pr.to_csv(f"{args.out}.per-roi.tsv", sep="\t", index=False)
        f1 = pr.groupby(["roi", "layer"])["f1"].mean().unstack("layer").round(4)
        f1["best"] = f1.idxmax(axis=1)
        f1.to_csv(f"{args.out}.per-roi-f1.tsv", sep="\t")
        print(f1.to_string())
    if not args.no_plot:
        plot_scores(out, f"{args.out}.scores.png", args.region)


def plot_scores(t, path, region):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    layers = list(dict.fromkeys(t["layer"]))
    cts = list(dict.fromkeys(t["cell_type"]))
    piv = {c: t.pivot(index="cell_type", columns="layer", values=c).reindex(index=cts, columns=layers)
           for c in ("f1", "best_K", "capture", "specificity")}
    n = t.drop_duplicates("cell_type").set_index("cell_type")
    fig, ax = plt.subplots(figsize=(2.3 + 1.6 * len(layers), 0.9 + 0.55 * len(cts)))
    im = ax.imshow(piv["f1"].values.astype(float), cmap="viridis", vmin=0, vmax=1, aspect="auto")
    for i in range(len(cts)):
        for j in range(len(layers)):
            v = piv["f1"].values[i, j]
            k = piv["best_K"].values[i, j]           # the label's number only: names are in the scores table
            txt = (f"K{int(k)}  F1 {v:.2f}\ncap {piv['capture'].values[i, j]:.2f} "
                   f"spec {piv['specificity'].values[i, j]:.2f}") if v == v and k == k and int(k) >= 0 else "none"
            ax.text(j, i, txt, ha="center", va="center", fontsize=6.5,
                    color="white" if (v if v == v else 0) < 0.55 else "black")
    ax.set_xticks(range(len(layers)), layers, fontsize=8)
    ax.set_yticks(range(len(cts)), [f"{c}{' (program)' if n.loc[c, 'kind'] == 'program' else ''}\n"
                                    f"({n.loc[c, 'marker_molecules']:,} marker molecules)" for c in cts],
                  fontsize=7.5)
    ax.set_title(f"{region}: F1 of the best label K per marker set and layer (names: the scores table)", fontsize=9)
    fig.colorbar(im, ax=ax, shrink=0.6, label="F1")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    print(path)


def _entropy(p):
    p = p[p > 0]
    return float(-(p * np.log(p)).sum())


def agreement_stats(joint):
    """NMI, ARI, a_within_b, b_within_a of a contingency matrix of counts (rows = A, columns = B)."""
    n = joint.sum()
    a, b = joint.sum(axis=1), joint.sum(axis=0)
    ha, hb = _entropy(a / n), _entropy(b / n)
    hab = _entropy(joint.ravel() / n)
    mi = ha + hb - hab
    nmi = 2 * mi / (ha + hb) if ha + hb > 0 else math.nan
    comb = lambda x: x * (x - 1) / 2.0
    sij, sa, sb, sn = comb(joint).sum(), comb(a).sum(), comb(b).sum(), comb(n)
    exp = sa * sb / sn
    mx = (sa + sb) / 2
    ari = (sij - exp) / (mx - exp) if mx != exp else math.nan
    a_within_b = 1 - (hab - ha) / hb if hb > 0 else math.nan    # 1 - H(B|A)/H(B)
    b_within_a = 1 - (hab - hb) / ha if ha > 0 else math.nan    # 1 - H(A|B)/H(A)
    return nmi, ari, a_within_b, b_within_a


def agreement(args):
    rows, best = [], []
    for f in args.crosstab:
        t = pd.read_csv(f, sep="\t")
        t["group"] = t["roi"].map(lambda r: args.group.get(r, r))
        for (grp, la, lb), g in t.groupby(["group", "layer_a", "layer_b"]):
            j = g.pivot_table(index="K_a", columns="K_b", values="joint", aggfunc="sum", fill_value=0)
            nmi, ari, awb, bwa = agreement_stats(j.values.astype(float))
            rows.append(dict(region=grp, layer_a=la, layer_b=lb, molecules=int(round(j.values.sum())),
                             nmi=round(nmi, 4), ari=round(ari, 4), a_within_b=round(awb, 4),
                             b_within_a=round(bwa, 4)))
            na = g.drop_duplicates("K_a").set_index("K_a")["name_a"]
            nb = g.drop_duplicates("K_b").set_index("K_b")["name_b"]
            tot_a, tot_b = j.sum(axis=1), j.sum(axis=0)
            for ka in j.index:   # each label of A -> its best label of B
                if tot_a[ka] >= args.min_label:
                    kb = j.loc[ka].idxmax()
                    best.append(dict(region=grp, from_layer=la, K=ka, name=na.get(ka, ka), molecules=int(tot_a[ka]),
                                     share_of_region=round(tot_a[ka] / j.values.sum(), 4), to_layer=lb,
                                     best_K=kb, best_name=nb.get(kb, kb), frac_to_best=round(j.loc[ka, kb] / tot_a[ka], 4)))
            for kb in j.columns:  # each label of B -> its best label of A
                if tot_b[kb] >= args.min_label:
                    ka = j[kb].idxmax()
                    best.append(dict(region=grp, from_layer=lb, K=kb, name=nb.get(kb, kb), molecules=int(tot_b[kb]),
                                     share_of_region=round(tot_b[kb] / j.values.sum(), 4), to_layer=la,
                                     best_K=ka, best_name=na.get(ka, ka), frac_to_best=round(j.loc[ka, kb] / tot_b[kb], 4)))
    out = pd.DataFrame(rows)
    out.to_csv(f"{args.out}.agreement.tsv", sep="\t", index=False)
    b = pd.DataFrame(best).sort_values(["region", "from_layer", "to_layer", "molecules"], ascending=[1, 1, 1, 0])
    b.to_csv(f"{args.out}.best-match.tsv", sep="\t", index=False)
    print(out.to_string(index=False))


def enrich(args):
    """Per-gene enrichment of a region (pseudobulk summed over labels) against the whole Sample: no model is
    involved, the label columns are only summed."""
    reg = pd.concat([read_pb(f) for f in args.region_pb]).groupby(level=0).sum().sum(axis=1)
    whole = read_pb(args.whole_pb).sum(axis=1)
    t = pd.DataFrame({"region": reg, "whole": whole}).fillna(0)
    t["enrichment"] = (t["region"] / t["region"].sum()) / (t["whole"] / t["whole"].sum())
    t = t[t["region"] >= args.min_count].sort_values("enrichment", ascending=False)
    t.index.name = "gene"
    t = t.astype({"region": int, "whole": int}).round({"enrichment": 2})
    t.to_csv(f"{args.out}.enrichment.tsv", sep="\t")
    print(t.head(25).to_string())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("markers")
    m.add_argument("--markers", required=True)
    m.add_argument("--region", required=True)
    m.add_argument("--pb", action="append", required=True,
                   help="LAYER=FILE[,FILE..] (pseudobulk --hard, one file per ROI, same ROIs per layer)")
    m.add_argument("--names", required=True, help="composition.tsv with layer, K, name")
    m.add_argument("--out", required=True)
    m.add_argument("--min-molecules", type=int, default=300,
                   help="leave marker sets with fewer molecules in the region out of the means (default 300)")
    m.add_argument("--no-plot", action="store_true")
    m.set_defaults(func=score_markers)
    a = sub.add_parser("agreement")
    a.add_argument("--crosstab", nargs="+", required=True)
    a.add_argument("--group", type=lambda s: dict(kv.split("=") for kv in s.split(",")) if s else {}, default={},
                   help="ROI=REGION,.. (pool ROIs of one region, e.g. glom_01=glomeruli)")
    a.add_argument("--min-label", type=int, default=200, help="best matches only for labels with this many molecules")
    a.add_argument("--out", required=True)
    a.set_defaults(func=agreement)
    e = sub.add_parser("enrich")
    e.add_argument("--region-pb", nargs="+", required=True, help="pseudobulk files of the region's ROIs")
    e.add_argument("--whole-pb", required=True, help="pseudobulk of the whole Sample (same layer)")
    e.add_argument("--min-count", type=int, default=30)
    e.add_argument("--out", required=True)
    e.set_defaults(func=enrich)
    args = p.parse_args()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    args.func(args)


if __name__ == "__main__":
    main()
