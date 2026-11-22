"""Count the labels of each model that have a name, and the verdicts of the check, as one small table.

Reads, for each layer, its Names table (one row for each label: K, name, status, ...) and, when given, the
Verifier's table <layer>.verdicts.tsv (one row for each label that was checked: K, verdict, ...).
Writes <prefix>.names-counts.tsv with the columns layer, metric, value. The rows of a layer are: `labels`,
`labels with a name`, one `verdict <VERDICT>` row for each verdict the Verifier gave, and `not checked`. The
same rows follow once more for all layers together (layer `all`).

usage: python names_count.py --layer t12-f48=NAMES.tsv[,VERDICTS.tsv] ... --out PREFIX

It ends by writing a Record (<prefix>.names-counts.provenance.json) that names every file it read and wrote, so
it can run as a step of a cartoagent notebook: nb.script("scripts/names_count.py", layer=[...], out=...).
"""
import argparse

import pandas as pd

from cartoagent import record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layer", action="append", required=True, help="LAYER=<Names table>[,<verdicts table>]")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows, read = [], []
    for spec in a.layer:
        lay, files = spec.split("=", 1)
        names_file, _, verdicts_file = files.partition(",")
        read.append(names_file)
        names = pd.read_csv(names_file, sep="\t", dtype=str, keep_default_na=False)
        verdict = {}
        if verdicts_file:
            read.append(verdicts_file)
            ver = pd.read_csv(verdicts_file, sep="\t", dtype=str, keep_default_na=False)
            verdict = dict(zip(ver["K"], ver["verdict"]))
        for r in names.itertuples():
            rows.append({"layer": lay, "K": r.K, "named": bool(r.name.strip()),
                         "verdict": verdict.get(r.K, "")})
    labels = pd.DataFrame(rows)
    cnt = []
    for lay, g in list(labels.groupby("layer", sort=False)) + [("all", labels)]:
        cnt.append((lay, "labels", len(g)))
        cnt.append((lay, "labels with a name", int(g["named"].sum())))
        for v, n in g.loc[g["verdict"] != "", "verdict"].value_counts().items():
            cnt.append((lay, f"verdict {v}", int(n)))
        cnt.append((lay, "not checked", int((g["verdict"] == "").sum())))
    out = a.out + ".names-counts.tsv"
    pd.DataFrame(cnt, columns=["layer", "metric", "value"]).to_csv(out, sep="\t", index=False)
    print(pd.DataFrame(cnt, columns=["layer", "metric", "value"]).to_string(index=False))
    record.write(a.out, kind="names-counts", inputs=read, outputs=[out],
                 params={"layers": [s.split("=", 1)[0] for s in a.layer]}, script=__file__)


if __name__ == "__main__":
    main()
