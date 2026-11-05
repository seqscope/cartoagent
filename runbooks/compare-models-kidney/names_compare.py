"""Old (Catalog AI alias) vs new (Annotator, then Verifier) names of each re-annotated layer, as one table.

Reads <out>.diff.tsv (annotate apply: current name, the Catalog's alias_ai, the Annotator's name, confidence,
key genes) and <out>.verdicts.tsv (annotate verify: verdict, unit, final label, whether the Verifier upheld it).
Writes <prefix>.names-compare.tsv with one row per layer x label. The `change` column is an automatic triage by
shared words (as the diff's vs_ai_alias); the curated `change` the README reports comes from the reading in
names-changes.tsv when it is given (columns layer, K, change, note).

usage: python names_compare.py --layer t12-f48=results/annotate/t12-f48 ... [--curated names-changes.tsv] --out PREFIX
"""
import argparse
import csv
from pathlib import Path

import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layer", action="append", required=True, help="LAYER=<annotate out prefix>")
    ap.add_argument("--curated")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = []
    for spec in a.layer:
        lay, pre = spec.split("=", 1)
        diff = pd.read_csv(pre + ".diff.tsv", sep="\t")
        ver = pd.read_csv(pre + ".verdicts.tsv", sep="\t") if Path(pre + ".verdicts.tsv").is_file() else None
        vmap = {int(r.K): r for r in ver.itertuples()} if ver is not None else {}
        # the final name as `annotate apply` wrote it from the verified answers (same formatting as the Annotator's)
        vd = Path(pre + ".verified.diff.tsv")
        fmap = {int(r.factor): r.new_name for r in pd.read_csv(vd, sep="\t").itertuples()} if vd.is_file() else {}
        for r in diff.itertuples():
            k = int(r.factor)
            v = vmap.get(k)
            final = getattr(v, "label", None) if v is not None else None
            rows.append({
                "layer": lay, "K": k,
                "old_ai_alias": r.ai_alias,
                "annotator": r.new_name,
                "annotator_confidence": r.confidence,
                "final": fmap.get(k) or (final if isinstance(final, str) and final else r.new_name),
                "verdict": getattr(v, "verdict", "") if v is not None else "not verified",
                "unit": getattr(v, "unit", "") if v is not None else "",
                "verifier_upheld": int(getattr(v, "upheld", 1)) if v is not None else "",
                "class_disagreement": int(getattr(v, "class_disagreement", 0)) if v is not None else "",
                "triage_vs_ai_alias": r.vs_ai_alias,
                "key_genes": r.key_genes,
            })
    out = pd.DataFrame(rows)
    if a.curated:
        cur = pd.read_csv(a.curated, sep="\t", comment="#")
        out = out.merge(cur[["layer", "K", "change", "note"]], on=["layer", "K"], how="left")
    out.to_csv(a.out + ".names-compare.tsv", sep="\t", index=False, quoting=csv.QUOTE_MINIMAL)
    # counts only (metric value per layer, plus 'all'), for the report to cite
    cnt = []
    for lay, g in list(out.groupby("layer", sort=False)) + [("all", out)]:
        cnt.append((lay, "labels", len(g)))
        for v, n in g["verdict"].value_counts().items():
            cnt.append((lay, f"verdict {v}", int(n)))
        cnt.append((lay, "verifier corrections (any field)", int((g["verifier_upheld"] == 0).sum())))
        cnt.append((lay, "names changed by the verifier", int((g["final"] != g["annotator"]).sum())))
        cnt.append((lay, "class disagreements", int((g["class_disagreement"] == 1).sum())))
        if "change" in g:
            for v, n in g["change"].value_counts().items():
                cnt.append((lay, f"change {v}", int(n)))
            cnt.append((lay, "old name contradicted", int(g["note"].fillna("").str.contains("old contradicted").sum())))
    pd.DataFrame(cnt, columns=["layer", "metric", "value"]).to_csv(a.out + ".names-counts.tsv", sep="\t", index=False)
    print(out.groupby(["layer", "verdict"]).size().unstack(fill_value=0).to_string())
    if "change" in out:
        print(out.groupby(["layer", "change"]).size().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()
