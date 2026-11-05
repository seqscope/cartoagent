"""Carry a Verifier's corrections into an annotation before `annotate apply --names-out`.

The Verifier's corrections are final (skills/annotate-factors/reference/verification.md), but cartoagent has no
command that writes them into the Names table yet. This script writes <out>.verified.annotations.json: the
Annotator's JSON with, for every factor the Verifier did not uphold (verdicts.tsv `upheld` = 0), the Verifier's
label and alias, the Annotator's label kept as the first alternative and the correction recorded in the rationale.
Nothing else changes, so `annotate apply` checks the same key genes as before.

usage: python apply_verdicts.py <out>      # e.g. runbooks/compare-models-kidney/results/annotate/t12-f48
"""
import csv
import json
import sys
from pathlib import Path


def main(prefix):
    src = Path(prefix + ".annotations.json")
    ver = Path(prefix + ".verdicts.tsv")
    doc = json.loads(src.read_text(encoding="utf-8"))
    with ver.open(encoding="utf-8") as fh:
        rows = {str(r["K"]): r for r in csv.DictReader(fh, delimiter="\t")}
    changed = []
    for a in doc["annotations"]:
        r = rows.get(str(a["factor"]))
        if r is None or str(r.get("upheld")) == "1" or not r.get("label"):
            continue
        old = a["label"]
        if r["label"] == old:
            continue
        a["alternatives"] = [{"label": old, "kind": a.get("kind"), "confidence": a.get("confidence", "low"),
                              "genes": list(a.get("key_genes") or [])}] + list(a.get("alternatives") or [])
        a["label"] = r["label"]
        if r.get("verifier_class") in ("cell_type", "program") and a.get("kind") != "unresolved":
            a["kind"] = r["verifier_class"]
        # a Verifier class of 'unresolved' (TECHNICAL) is not copied: `annotate apply` would replace the Verifier's
        # label with 'Unresolved'. The class disagreement goes to the user (verdicts.tsv class_disagreement).
        if r.get("alias"):
            a["alias"] = r["alias"]
        a["rationale"] = (a.get("rationale") or "") + f" [Verifier correction ({r.get('verdict')}): was '{old}'.]"
        changed.append((a["factor"], old, r["label"]))
    out = Path(prefix + ".verified.annotations.json")
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for k, o, n in changed:
        print(f"K{k}\t{o}\t->\t{n}")
    print(f"{len(changed)} correction(s) -> {out}")


if __name__ == "__main__":
    main(sys.argv[1])
