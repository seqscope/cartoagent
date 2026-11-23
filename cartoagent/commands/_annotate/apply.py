"""`cartoagent annotate apply`: check an annotations JSON against its evidence and write cartloader's tables, the
review tables, a local HTML report and (with --names-out) DRAFT rows in a Names table plus a labels-store pass.

Inputs: <out>.annotations.json, or every <out>.batchNN.annotations.json of a batched prompt, written by the
annotator (agent mode: the agent, from <out>[.batchNN].prompt.md of `annotate evidence`), and
<out>.evidence.json with <out>.names.json beside it.

Outputs (prefix -o, default <out>):
  <out>.annotations.tsv  <out>.alias.tsv    cartloader's tables, as annotate_factors_with_llm.py writes them
  <out>.review.tsv       cartloader's annotation plus the name in use, the Catalog's aliases, flags, new_name
  <out>.diff.tsv         new_name against the current name and the AI alias (same / similar / different)
  <out>.validation.tsv   every error, warning and flag
  <out>.annotations.html the local report (self-contained)
  <out>.annotations.provenance.json  with the sha256 of the evidence and of every annotations file (file and
                                     content hashes)
  <alias>.<model>.provenance.json    with --names-out, beside the Names table: the same inputs and hashes, and the
                                     table and its labels store as outputs
When the files lie in a Runbook (or --runbook names one) both Records store their paths relative to it.

Errors (exit 4 unless --allow-errors): a schema violation; a factor missing, duplicated, unknown or answered in
several files; a gene not on the panel (invented); a key gene the prompt did not show for that factor; evidence
whose content (profiles, panel, candidates, factors asked for; not its timestamp or paths) changed since these
same annotations were applied (re-annotate). validation.tsv is written either way.
Nothing is uploaded.
"""

import datetime as dt
import hashlib
import json
import logging
import shlex
import time
from pathlib import Path

from cartoagent import agents, labels as L, names as N, tools
from cartoagent.annotate import evidence as E, records as AR, report as R, review as V, scheme as S
from cartoagent.cli import echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

# Who is recorded when --annotator is not given: agents.agent_name(), read when the command runs.
ANNOTATOR_HELP = (f"the name in ${agents.ENV_AGENT}; else '{agents.CLAUDE_CODE_AGENT}' in a shell started by "
                  "Claude Code, else 'agent'")


def register(sub):
    p = sub.add_parser(
        "apply", help="check an annotations JSON against its evidence; write cartloader's tables, review tables, "
                      "an HTML report and (--names-out) DRAFT names",
        description="Check the annotations JSON the annotator wrote (agent mode: the agent, from the "
                    "prompt of `cartoagent annotate evidence`) against the evidence: cartloader's response schema, "
                    "every requested factor answered once, and key genes that are on the gene panel and were shown "
                    "for that factor. Errors exit 4 (validation.tsv says why) unless --allow-errors. Writes "
                    "cartloader's <out>.annotations.tsv and <out>.alias.tsv, <out>.review.tsv, <out>.diff.tsv "
                    "(new names against the current name and the Catalog's AI alias), <out>.validation.tsv and a "
                    "self-contained local report <out>.annotations.html. --names-out merges the new names into a "
                    "Names table as DRAFT rows (approved and rejected rows are never overwritten) and records the "
                    "pass in the labels store beside it. Names stay DRAFT until the user approves them with "
                    "`cartoagent names approve`.")
    p.add_argument("annotations", nargs="+", metavar="ANNOTATIONS.json",
                   help="<out>.annotations.json, or every <out>.batchNN.annotations.json of a batched prompt")
    p.add_argument("--evidence", help="evidence JSON (default: <out>.evidence.json beside the annotations)")
    p.add_argument("--out", "-o", help="output prefix (default: <out> of the annotations files). Parent dirs are "
                                       "created.")
    p.add_argument("--annotator", default=None, type=stripped,
                   help="who wrote the annotations, recorded in the report, the Names table and the labels store: "
                        f"pass your own name, e.g. 'Codex agent' [{ANNOTATOR_HELP}]")
    p.add_argument("--title", help="report title (default: '<dataset> · <layer> factor annotation')")
    p.add_argument("--allow-errors", action="store_true",
                   help="write the outputs even with validation errors (factors with errors are left out, as "
                        "cartloader leaves out factors the model did not return); never with --names-out")
    p.add_argument("--names-out", metavar="TSV",
                   help="Names table to merge the new names into as DRAFT rows, e.g. personal/<name>/names/"
                        "<alias>.<model>.tsv (created when missing; the 5-column layout without evidence_source is "
                        "kept as it is). Approved and rejected rows are never overwritten: a differing proposal is "
                        "added to their note. Also writes a pass into the labels store beside it "
                        "(<alias>.<model>.labels.json; its build is checked against the Catalog), and a Record "
                        "of what the names were made from beside the table (<alias>.<model>.provenance.json)")
    p.add_argument("--runbook", type=stripped, default=None,
                   help="the Runbook these files belong to, by name or folder: the Records store their paths "
                        "relative to it, so they hold no folder of this machine [the Runbook the output files "
                        "lie in]")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- evidence

def _check_stems(files):
    stems = sorted({V.stem(f) for f in files})
    if len(stems) > 1:
        raise UserFixableError(f"the annotations files belong to different evidence prefixes ({', '.join(stems)}); "
                               "apply one prefix at a time")
    for f in files:
        if not str(f).endswith(".annotations.json"):
            raise UserFixableError(f"{f}: expected <out>.annotations.json or <out>.batchNN.annotations.json (the "
                                   "file names `annotate evidence` gave in its prompt)")
    return stems[0]


def _load_evidence(path):
    evi = V.load_json(path, "evidence JSON")
    if not isinstance(evi, dict) or "profiles" not in evi:
        raise UserFixableError(f"{path}: not an evidence JSON of `cartoagent annotate evidence`")
    if int(evi.get("schema_version") or 1) < E.SCHEMA_VERSION:
        raise UserFixableError(f"{path} was written by an older `annotate evidence` (schema_version "
                               f"{evi.get('schema_version', 1)}); run `cartoagent annotate evidence` again and "
                               "re-annotate from its prompt")
    return evi


# The parts of the evidence an annotation answers: what the prompt showed (profiles, panel, candidates, schema,
# cartoagent's additions) and which factors it asked for. Volatile fields (created, out, file paths, prompt text
# that names output paths) are left out, so re-running `annotate evidence` on the same inputs keeps the hash.
EVIDENCE_CONTENT_KEYS = ("schema_version", "layer", "model_id", "family", "organism", "tissue_summary", "mode",
                         "closed", "profiles", "usable", "panel_genes", "schema", "candidates", "ext", "ext_keys")


def _canonical_sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def evidence_content_sha(evi):
    """sha256 of the evidence content the annotations answer (canonical JSON of EVIDENCE_CONTENT_KEYS and each
    batch's factors), independent of when or where the evidence was written."""
    body = {k: evi.get(k) for k in EVIDENCE_CONTENT_KEYS}
    body["batches"] = [{"name": b.get("name"), "factors": b.get("factors")} for b in evi.get("batches") or []]
    return _canonical_sha(body)


def answer_content_sha(answer):
    """sha256 of an annotations JSON's content (canonical JSON), so whitespace edits do not make a new answer."""
    return _canonical_sha(answer)


def freshness_issues(evi_path, evi_content_sha, files, content_shas, out):
    """Issues when the evidence changed after these annotations were written: an error when an earlier apply of
    the same annotations (same content) recorded other evidence content, a warning when the evidence file is
    newer than an annotations file."""
    issues = []
    confirmed = False               # these answers were applied before to evidence of this same content
    prev = Path(f"{out}.annotations.provenance.json")
    if prev.is_file():
        try:
            rec = V.load_json(prev, "provenance").get("inputs") or {}
        except UserFixableError:
            rec = {}
        old = rec.get("evidence_content_sha256")
        before = rec.get("annotations_content_sha256") or {}
        same = [f for f in files if before.get(Path(f).name) == content_shas[str(f)]]
        if old and old != evi_content_sha and same:
            issues.append((None, "error", f"{Path(evi_path).name} changed in content (profiles, panel, candidates "
                                          f"or the factors asked for) since {', '.join(Path(f).name for f in same)} "
                                          f"was applied (evidence content sha256 {old[:12]} -> "
                                          f"{evi_content_sha[:12]}): the annotations answer the old evidence; "
                                          "re-annotate from the new prompt(s) and apply again. If you are sure the "
                                          f"annotations still fit, delete {prev} and apply again"))
        confirmed = bool(old) and old == evi_content_sha and len(same) == len(files)
    if confirmed:
        return issues
    try:
        t_evi = Path(evi_path).stat().st_mtime
        older = [f for f in files if Path(f).stat().st_mtime + 1 < t_evi]
    except OSError:
        older = []
    if older:
        issues.append((None, "warning", f"{', '.join(Path(f).name for f in older)} older than "
                                        f"{Path(evi_path).name}: if the evidence was rebuilt after the annotations "
                                        "were written, re-annotate from the new prompt(s)"))
    return issues


# ---------------------------------------------------------------- Names table and labels store

def _open_for_store(loc, evi):
    """The Dataset whose build key the labels store uses: the Runbook Alias the table belongs to (as `names
    approve` opens it), else the evidence's Catalog and Sample."""
    from cartoagent.dataset import open_dataset
    if (loc.get("meta") or {}).get("datasets"):
        try:
            ds = N.open_located(loc)
        except (UserFixableError, AmbiguousError) as e:
            log.info("labels store: %s; using the evidence's Catalog", e)
        else:
            if str(ds.id) not in {str(evi.get("dataset_id")), str(evi.get("dataset"))} and \
                    str(ds.catalog_url) != str(evi.get("catalog")):
                raise UserFixableError(f"--names-out: Alias '{loc['alias']}' is {ds.id}, but the evidence is of "
                                       f"{evi.get('dataset_id') or evi.get('dataset')}")
            return ds
    if not evi.get("catalog"):
        raise UserFixableError("--names-out: the evidence names no Catalog, so the labels store build cannot be "
                               "checked; re-run `cartoagent annotate evidence`")
    return open_dataset(evi["catalog"], sample=loc.get("sample") or evi.get("sample"))


def plan_names(table, evi):
    """(located table, store path, Dataset): every check before anything is written, writing nothing itself. The
    table's model (<alias>[.<sample>].<model>.tsv, or its runbook.yaml names: entry) must be the evidence's, the
    factors asked for must be labels of that model in the Catalog, and an existing store must be of the current
    build."""
    bad = [p["factor"] for p in evi["profiles"] if not str(p["factor"]).isdigit()]
    if bad:
        raise UserFixableError(f"--names-out: factor ids {bad[:6]} of {evi['layer']} are not label numbers; a Names "
                               "table needs K = 0, 1, ...")
    loc = N.locate(table)
    want = N._model_of(evi["layer"])
    if loc["model"] != want:
        raise UserFixableError(f"--names-out {table}: a Names table of {loc['model']}, but the evidence is of "
                               f"{want}; name it <alias>.{want}.tsv")
    if loc.get("sample") and evi.get("sample") and loc["sample"] != evi["sample"]:
        raise UserFixableError(f"--names-out {table}: Sample {loc['sample']}, but the evidence is of Sample "
                               f"{evi['sample']}")
    if Path(table).is_file():
        _, problems = N.parse(table)
        if problems:
            raise UserFixableError(f"Names table {table}: fix it first: " + "; ".join(
                (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    ds = _open_for_store(loc, evi)
    # read-only checks; the store is created or re-initialised only in write_names()
    n_k = int(ds.n_factors(loc["model"]))
    valid = {str(k) for k in range(n_k)}
    extra = sorted({int(f) for f in evi["usable"] if str(f) not in valid})
    if extra:
        raise UserFixableError(f"--names-out: factor(s) {N._ranges(extra)} are not labels of {loc['model']} in the "
                               f"Catalog (K = {n_k}); is the evidence of another model?")
    sp = N.store_path(table)
    if sp.is_file():
        L.load(sp, build=L.build_key(ds, loc["model"]))   # refuses a store of another build that holds labels
    return loc, sp, ds


def write_names(table, t, raw, evi, evi_sha, annotator, out, plan):
    """Merge DRAFT rows into the Names table and record the pass in the labels store. Returns the result dict."""
    loc, _, ds = plan
    sp, st = N.ensure_store(table, ds=ds)
    source = f"annotate apply {Path(f'{out}.annotations.tsv').name} (evidence sha256 {evi_sha[:12]})"
    props = V.names_proposals(t, source)
    valid = L.valid_ids(st).get("factor", set())
    extra = sorted(k for k in props if str(k) not in valid)
    if extra:                       # checked in plan_names(); kept as a guard
        raise UserFixableError(f"--names-out: factor(s) {N._ranges(extra)} are not labels of {loc['model']} in the "
                               f"Catalog (K = {len(valid)}); is the evidence of another model?")
    res = N.propose(table, props, source=annotator)
    drafts = {r["K"] for r in N.parse(table)[0] if r["status"] == "draft"}
    labels = V.store_labels(t, raw, ks=drafts)
    n = None
    if labels:
        n = L.next_pass(st)
        L.merge(sp, {"factor": labels}, n, by=annotator, source=f"{source}; {annotator}", build=st["build"])
    nm, _ = N.parse_names_map(loc.get("meta"), loc.get("folder"))
    wired = any(Path(p).resolve() == Path(table).resolve() for models in nm.values() for p in models.values())
    return {"table": str(table), "store": str(sp), "pass": n, "added": res["added"], "updated": res["updated"],
            "kept": res["kept"], "recorded": sorted(int(k) for k in labels), "wired": wired}


# ---------------------------------------------------------------- run

def run(args):
    t0 = time.time()
    args.annotator = args.annotator or agents.agent_name()
    files = [Path(p) for p in args.annotations]
    stem = _check_stems(files)
    evi_path = Path(args.evidence or f"{stem}.evidence.json")
    out = tools.ensure_parent(args.out or stem)
    # The Records hold paths relative to the Runbook the files lie in (annotate.records), not this machine's.
    # Found before anything is written: an unknown --runbook stops here.
    root = AR.runbook_folder(out, runbook=getattr(args, "runbook", None))
    evi = _load_evidence(evi_path)
    evi_sha = L.file_sha(evi_path)
    evi_csha = evidence_content_sha(evi)
    names_path = Path(str(evi_path).removesuffix(".evidence.json") + ".names.json")
    names = V.load_json(names_path, "names JSON") if names_path.is_file() else {}
    if not names:
        log.warning("%s not found: the review has no current names to compare with", names_path)
    answers = [(str(f), V.load_json(f, "annotations JSON")) for f in files]
    shas = {str(f): L.file_sha(f) for f in files}
    cshas = {f: answer_content_sha(a) for f, a in answers}
    raw, summaries, issues = V.merge_answers(evi, answers)
    issues = freshness_issues(evi_path, evi_csha, files, cshas, out) + issues
    vt = write_tsv(V.validation_table(issues), f"{out}.validation.tsv")
    cnt = V.counts(issues)
    for f, s, m in issues:
        if s in ("error", "warning"):
            (log.error if s == "error" else log.warning)("%s%s", "" if f is None else f"factor {f}: ", m)
    if cnt["error"] and (not args.allow_errors or args.names_out):
        e = UserFixableError(
            f"{cnt['error']} validation error(s) in {', '.join(map(str, files))} (see {vt}); fix the JSON"
            + (" (--names-out never writes names from an answer with errors)" if args.allow_errors
               else " or pass --allow-errors"))
        e.result = {"validation": str(vt), "counts": cnt,
                    "errors": [{"factor": f, "message": m} for f, s, m in issues if s == "error"][:100]}
        raise e
    plan = plan_names(args.names_out, evi) if args.names_out else None
    usable = [p for p in evi["profiles"] if p["factor"] in set(evi["usable"])]
    cand_labels = {c["label"] for c in evi.get("candidates") or []}
    table = S.to_annotations(evi["profiles"], usable, raw, cand_labels)
    # cartloader's two tables, written as its script writes them (DataFrame.to_csv, tab, no index)
    table.to_csv(f"{out}.annotations.tsv", sep="\t", index=False)
    S.alias_table(table).to_csv(f"{out}.alias.tsv", sep="\t", index=False)
    outputs = [str(vt), f"{out}.annotations.tsv", f"{out}.alias.tsv"]
    rt = V.review_table(evi, raw, issues, names)
    outputs.append(str(write_tsv(rt, f"{out}.review.tsv")))
    outputs.append(str(write_tsv(V.diff_table(rt), f"{out}.diff.tsv")))
    names_res = None
    if plan is not None:
        names_res = write_names(args.names_out, rt, raw, evi, evi_sha, args.annotator, out, plan)
        outputs += [names_res["table"], names_res["store"]]
    html = Path(f"{out}.annotations.html")
    base = html.parent
    status = table["status"].value_counts().to_dict()
    changed = int((rt["vs_current"] == "different").sum())
    run_info = {"annotations": [R._local(f, base) for f in files], "evidence": R._local(evi_path, base),
                "evidence_sha256": evi_sha, "prompt_source": evi.get("prompt_source"),
                "sources": R.source_refs(evi, base), "evidence_params": evi.get("params"),
                "mode_source": evi.get("mode_source"), "candidates": [R._local(c, base) for c in
                                                                       evi.get("candidate_files") or []],
                "closed": evi.get("closed"), "command": shlex.join(tools.command_line())}
    meta = {"title": args.title or f"{evi['dataset']} · {evi['layer']} factor annotation",
            "dataset": evi["dataset"], "sample": evi.get("sample"), "layer": evi["layer"],
            "n_labels": evi.get("n_labels"), "family": evi.get("family"), "mode": evi.get("mode"),
            "organism": evi.get("organism"), "tissue_summary": evi.get("tissue_summary"),
            "annotator": args.annotator, "date": dt.date.today().isoformat(),
            "names_out": None if names_res is None else {
                **names_res, "table": R._local(names_res["table"], base), "store": R._local(names_res["store"], base)},
            "run": tools.relativize(run_info, base)}
    html.write_text(R.render_report(evi, rt, issues, summaries, meta, raw, base=base), encoding="utf-8")
    outputs.append(str(html))
    nxt = (f"show the user {html} (and {out}.diff.tsv); names stay DRAFT until the user approves them: "
           + (f"`cartoagent names approve {names_res['table']} --k ... --by WHO` only on the user's word"
              if names_res else "re-run with --names-out names/<alias>.<model>.tsv to record them as DRAFT rows"))
    inputs = {"annotations": [AR.full(root, f) for f in files],
              "annotations_sha256": {f.name: shas[str(f)] for f in files},
              "annotations_content_sha256": {f.name: cshas[str(f)] for f in files},
              "evidence": AR.full(root, evi_path), "evidence_sha256": evi_sha, "evidence_content_sha256": evi_csha,
              "names": AR.full(root, names_path),
              "dataset": evi.get("dataset"), "catalog": evi.get("catalog"), "sample": evi.get("sample"),
              "layer": evi["layer"]}
    params = {"allow_errors": args.allow_errors, "annotator": args.annotator,
              "names_out": AR.full(root, args.names_out), "elapsed_s": round(time.time() - t0, 2)}
    rec_names = None if names_res is None else {**names_res, "table": AR.full(root, names_res["table"]),
                                                "store": AR.full(root, names_res["store"])}
    prov = AR.write(out, root, kind="annotations", inputs=inputs, outputs=outputs, params=params,
                    notes={"status": status, "differ_from_current": changed, "issues": cnt,
                           "dataset_summaries": summaries, "names": rec_names, "next": nxt})
    names_prov = None
    if names_res is not None:
        # A Record beside the Names table itself: the Report and `runbook check` look for the Record of a saved
        # file in its own folder, and the Record above lies beside the annotations.
        names_table = Path(names_res["table"])
        troot = AR.runbook_folder(names_table) or root
        names_prov = AR.write(
            str(names_table.with_suffix("")), troot, inputs=inputs,
            outputs=[names_res["table"], names_res["store"]], params=params,
            notes={"names": None if rec_names is None else {**rec_names, "table": AR.full(troot, names_table),
                                                            "store": AR.full(troot, names_res["store"])},
                   "made_by": "annotate apply --names-out; the Record of the whole run is "
                              + Path(f"{out}.annotations.provenance.json").name + " beside the annotations",
                   "next": nxt})
        if names_prov:
            names_res["record"] = str(names_prov)
    echo(f"{evi['dataset']} {evi['layer']}: {len(table)} labels ({', '.join(f'{v} {k}' for k, v in status.items())}); "
         f"{changed} differ from the current name; {cnt['error']} error(s), {cnt['warning']} warning(s), "
         f"{cnt['flag']} flag(s)")
    if names_res:
        echo(f"Names table {names_res['table']}: DRAFT rows added {N._ranges(names_res['added']) or '-'}, updated "
             f"{N._ranges(names_res['updated']) or '-'}, kept (approved or rejected) "
             f"{N._ranges(names_res['kept']) or '-'}; labels store {names_res['store']} pass {names_res['pass']}")
        if not names_res["wired"]:
            echo("  the table is not wired in runbook.yaml names: yet, so no command uses it")
    for o in outputs + [str(r) for r in (prov, names_prov) if r]:
        echo(f"  {o}")
    echo(f"next: {nxt}")
    return {"dataset": evi["dataset"], "sample": evi.get("sample"), "layer": evi["layer"],
            "annotations": [str(f) for f in files], "evidence": str(evi_path), "evidence_sha256": evi_sha,
            "evidence_content_sha256": evi_csha, "n_labels": int(len(table)), "status": status, "differ_from_current": changed, "issues": cnt,
            "names_out": names_res, "outputs": outputs, "report": str(html),
            "provenance": str(prov) if prov else None, "next": nxt}
