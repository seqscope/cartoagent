"""`cartoagent annotate ingest`: carry inherited names and verdicts into the Labels store as one pass.

Analysis often starts from earlier vetting: names someone checked by hand, a verdict table of an earlier effort, the
Catalog's own aliases. Ingest records them in the same Labels store the annotation passes use, instead of holding
them aside as a frozen reference, so a later pass (annotate apply, names approve) starts from them and the store
history shows where each label came from.

Sources (--from):
  catalog        the Catalog's manual alias table, else its AI alias table (draft by nature)
  NAMES.tsv      a Names table (K name status ...); rejected rows are not carried
  VERDICTS.tsv   a verdicts table: OUT.verdicts.tsv of `annotate verify`, carto-ops' verdicts_<arm>.tsv, or a
                 prior verdict table (factor verdict verified_alias current_alias overturned source)

Each factor's label is recorded with confidence 'inherited' and an evidence line that is an ingestion record (not a
quoted judgement), ending with its provenance:
  inherited                 not audited
  inherited+audit-agree     an audit (--audit AGREEMENT.tsv: K or factor, agree, prior, ported; e.g. the
                            OUT.agreement.tsv of `annotate verify --merge --inherited`) agreed
  inherited+audit-disagree  the audit disagreed: review these first
Nothing is re-adjudicated: verdicts and names are carried unchanged. A factor without a name is reported, not
stored. -o PREFIX also writes PREFIX.ingest.tsv in the verdicts-table shape with the provenance column. The
labels do not become approved names: approval stays with `cartoagent names approve` on the user's word.

Ported from carto-ops scripts/factor_ingest_prior.py (build, self_check); see PROVENANCE.tsv.
"""

import logging
import time
from pathlib import Path

from cartoagent import labels as L, layers as laymod, names as N, tools
from cartoagent.annotate import verify as V
from cartoagent.cli import add_dataset_args, echo, stripped
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header

log = logging.getLogger("cartoagent")

BY = "cartoagent annotate ingest"


def register(sub):
    p = sub.add_parser(
        "ingest", help="record inherited names and verdicts (Catalog, Names table, verdicts table) as one labels "
                       "store pass (confidence 'inherited')",
        description="Carry inherited names and verdicts into the Labels store of a Model as one pass: from the "
                    "Catalog's aliases, a Names table or a verdicts table. Each label gets confidence 'inherited' and "
                    "an ingestion record ending with its provenance: inherited, inherited+audit-agree or "
                    "inherited+audit-disagree (with --audit). Nothing is re-adjudicated and nothing is approved.")
    add_dataset_args(p, model=False, roi=False)
    p.add_argument("--layer", "-l", required=True, type=stripped, help="Layer (model) whose labels are inherited")
    p.add_argument("--from", dest="source", required=True, metavar="catalog|NAMES.tsv|VERDICTS.tsv",
                   help="where the inherited labels come from: 'catalog' (manual alias, else AI alias), a Names "
                        "table, or a verdicts table (annotate verify's OUT.verdicts.tsv, carto-ops verdicts or prior "
                        "verdict tables)")
    p.add_argument("--audit", metavar="AGREEMENT.tsv",
                   help="an audit of some of the inherited verdicts (columns K or factor, agree 1/0, optional prior "
                        "and ported), e.g. OUT.agreement.tsv of `annotate verify --merge --inherited`")
    p.add_argument("--store", required=True, metavar="STORE",
                   help="the labels store, names/<alias>.<model>.labels.json (or its Names table <alias>.<model>.tsv); "
                        "created when missing, refused when it belongs to another build of the model")
    p.add_argument("--out", "-o", help="also write PREFIX.ingest.tsv (the inherited rows with their provenance) and "
                                       "PREFIX.ingest.provenance.json")
    p.add_argument("--by", default=BY, type=stripped, help=f"who ingests, recorded in the pass ['{BY}']")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- sources

def _catalog_rows(ds, ly, model):
    cat = ds.catalog_aliases(ly.id)
    n = int(ds.n_factors(model))
    rows = []
    for k in range(n):
        manual, ai = cat.get("alias", {}).get(k, ""), cat.get("alias_ai", {}).get(k, "")
        name = manual or ai
        status = ("the Catalog's manual alias" if manual else "the Catalog's AI alias, draft by nature" if ai
                  else "")
        rows.append({"K": str(k), "verdict": "", "label": name, "alias": name, "current_name": name,
                     "status": status})
    return rows, "the Catalog's alias tables"


def _names_rows(path):
    rows, problems = N.parse(path)
    if problems:
        raise UserFixableError(f"Names table {path}: " + "; ".join(
            (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    out = [{"K": str(r["K"]), "verdict": "", "label": r["name"], "alias": r["name"], "current_name": r["name"],
            "status": r["status"]} for r in rows if r["status"] != "rejected"]
    return out, f"the Names table {Path(path).name}"


def read_source(source, ds, ly, model):
    """(rows for verify.build_ingest, description) of --from."""
    if source == "catalog":
        return _catalog_rows(ds, ly, model)
    p = Path(source)
    if not p.is_file():
        raise UserFixableError(f"--from {source}: not found (give 'catalog', a Names table or a verdicts table)")
    header = read_header(p)
    if "verdict" in header:
        rows = V.read_verdicts(p)
        return rows, f"the verdicts table {p.name}"
    if {"K", "name", "status"} <= set(header):
        return _names_rows(p)
    raise UserFixableError(f"--from {source}: neither a verdicts table (a verdict column) nor a Names table (K name "
                           "status)")


def _store_path(arg):
    p = Path(arg)
    return N.store_path(p) if p.suffix == ".tsv" else p


# ---------------------------------------------------------------- run

def run(args):
    t0 = time.time()
    ds = open_from_args(args)
    ly = laymod.resolve(ds, args.layer)
    model = N._model_of(ly.id)
    sp = _store_path(args.store)
    loc = N.locate(sp)
    if loc["model"] != model:
        raise UserFixableError(f"--store {args.store}: a labels store of {loc['model']}, but --layer is {model}; name "
                               f"it <alias>.{model}.labels.json")
    prior, what = read_source(args.source, ds, ly, model)
    audit = V.read_table(args.audit).to_dict("records") if args.audit else []
    rows = V.build_ingest(prior, audit, source=what)
    V.self_check(rows, prior, audit)
    n = int(ds.n_factors(model))
    extra = sorted({r["K"] for r in rows} - {str(k) for k in range(n)}, key=lambda s: (len(s), s))
    if extra:
        raise UserFixableError(f"--from {args.source}: factor(s) {extra[:8]} are not labels of {model} (K = {n}); "
                               "is it a table of another model?")
    labels = {}
    for r in rows:
        if not str(r["label"]).strip():
            continue
        ev = f"{r['evidence']} Provenance: {r['provenance']}."
        if r["verdict"]:
            ev += f" Verdict: {r['verdict']}."
        if r["issue"]:
            ev += f" {r['issue']}"
        labels[r["K"]] = {"label": r["label"], "confidence": V.INHERITED_CONFIDENCE, "evidence": ev}
    provs = {p: sum(1 for r in rows if r["provenance"] == p) for p in (V.INHERITED, V.AUDIT_AGREE, V.AUDIT_DISAGREE)}
    unnamed = [r["K"] for r in rows if not str(r["label"]).strip()]
    source = (f"annotate ingest --from {args.source if args.source == 'catalog' else Path(args.source).name}"
              + (f" --audit {Path(args.audit).name}" if args.audit else "") + f": {len(labels)} inherited "
              f"label(s); " + ", ".join(f"{k} {v}" for k, v in provs.items() if v))
    res = {"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "store": str(sp), "source": args.source,
           "n_rows": len(rows), "n_labels": len(labels), "provenance_counts": provs, "unnamed": unnamed,
           "audit_disagree": [r["K"] for r in rows if r["provenance"] == V.AUDIT_DISAGREE]}
    if tools.is_dry_run():
        echo(f"dry run: would record {len(labels)} inherited label(s) of {model} in {sp}; nothing written")
        return dict(res, dry_run=True)
    if not labels:
        raise UserFixableError(f"--from {args.source}: no factor has a name to inherit")
    sp, st = N.ensure_store(sp, ds=ds)
    pass_n = L.next_pass(st)
    cov = L.merge(sp, {"factor": labels}, pass_n, by=args.by, source=source, build=st["build"])
    outputs = [str(sp)]
    if args.out:
        out = tools.ensure_parent(args.out)
        tsv = Path(f"{out}.ingest.tsv")
        import pandas as pd
        tsv.write_text(V.tsv_text(pd.DataFrame(rows, columns=V.COLUMNS)), encoding="utf-8")
        outputs.append(str(tsv))
        prov_prefix = f"{out}.ingest"
    else:
        prov_prefix = str(sp)[:-len(".labels.json")] + ".ingest" if str(sp).endswith(".labels.json") else f"{sp}.ingest"
    prov = tools.write_provenance(
        prov_prefix, kind=None,
        inputs={"dataset": ds.name, "catalog": getattr(ds, "catalog_url", None), "sample": ds.sample,
                "layer": ly.id, "from": args.source, "audit": args.audit,
                "from_sha256": L.file_sha(args.source) if args.source != "catalog" else None,
                "audit_sha256": L.file_sha(args.audit) if args.audit else None},
        outputs=outputs, params={"by": args.by, "elapsed_s": round(time.time() - t0, 2)},
        notes={"pass": pass_n, "coverage": cov, "provenance": provs, "unnamed": unnamed,
               "audit_disagree": res["audit_disagree"]})
    echo(f"{model}: pass {pass_n} records {len(labels)} inherited label(s) in {sp} ("
         + ", ".join(f"{v} {k}" for k, v in provs.items() if v) + ")")
    if unnamed:
        echo(f"  no name to inherit for factor(s) {', '.join(unnamed)} (not stored; review must supply one)")
    if res["audit_disagree"]:
        echo(f"  audit disagreed on factor(s) {', '.join(res['audit_disagree'])}: review these first")
    for o in outputs + ([str(prov)] if prov else []):
        echo(f"  {o}")
    return dict(res, store=str(sp), pass_n=pass_n, coverage=cov, outputs=outputs,
                provenance=str(prov) if prov else None)
