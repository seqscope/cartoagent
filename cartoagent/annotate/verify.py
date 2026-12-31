"""The verify pass: an adversarial check of an Annotation by a Verifier, whose corrections are final.

After `cartoagent annotate evidence` (best with --vet) and the annotator's answer (<out>[.batchNN].annotations.json,
cartloader's schema), `cartoagent annotate verify OUT` writes, from OUT.evidence.json and the annotations:

  OUT.verify.bundle.tsv               one row per annotated factor: the evidence the annotator saw (cartloader's
                                      columns and cartoagent's additions, e.g. the vetting columns) and the
                                      annotator's proposal (proposed_*). Never the names in use: OUT.names.json and
                                      the Catalog's aliases stay out of the bundle and of every prompt, and so do
                                      the Dataset id and the Catalog's location. One exception: in a Multi-sample
                                      dataset the per-Sample columns (share_<sample>, found_in, markers_by_sample)
                                      carry the Sample keys, because where a factor is found is evidence the
                                      Verifier must judge. A Sample key names a Sample, not a factor.
  OUT.batchNN.verify.evidence.tsv     the bundle rows of one batch (--batch factors per batch)
  OUT.verify.anchor.prompt.md         (agent mode) the anchor map prompt -> OUT.verify.anchor.md
  OUT.batchNN.verify.prompt.md        (agent mode) one verify prompt per batch -> OUT.batchNN.review.json
  OUT.verify.manifest.json            the batches and the sha256 of the bundle they were written from

The Verifier (the agent, or the Claude API in API mode) answers each batch with OUT.batchNN.review.json
(review_schema()). `annotate verify OUT --merge` (API mode: automatically) checks every answer against the manifest
and writes OUT.verdicts.tsv (COLUMNS + EXTRA_COLUMNS), and OUT.verify.synthesize.prompt.md for the report.

Merge rules (ported from the earlier analysis code's merge and the earlier multi-sample vetting driver's merge):
  - the manifest pins the bundle CONTENT by sha256: an evidence or annotations file that changed after the prompts
    were written refuses (results answer a bundle that no longer exists); a missing manifest or a missing batch
    answer refuses (an incomplete run is not a finished one); duplicate or foreign factors refuse;
  - every record is checked before anything is written: upheld must be a JSON boolean, verdict and unit must be in
    the rubric, an upheld record cannot change the name or the class, the final alias cannot be empty;
  - final_fields(): the Verifier's corrections are final; an omitted field falls back to the annotator's value, an
    explicit empty second-best clears it;
  - class_disagreement: the annotator's kind (cell_type, program, unresolved) against the Verifier's class (from
    unit and verdict); 1 flags the factor for the user, never resolved silently.

Ingest (`annotate ingest`): build_ingest() carries inherited verdicts and names into the same table shape with a
provenance column (inherited, inherited+audit-agree, inherited+audit-disagree) and confidence 'inherited'.

Ported from the earlier analysis code (two of its scripts, not distributed)
(confusion counts) and the earlier analysis code (unit rubric, all-problems-then-refuse merge); see
PROVENANCE.tsv. The prompts are generic templates in cartoagent/annotate/prompts/.
"""

import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
from pathlib import Path
from string import Template

import pandas as pd

from cartoagent import agents
from cartoagent.annotate import review as RV, scheme as S
from cartoagent.annotate.schema import UNITS, VERDICTS  # noqa: F401 (the rubric's lists, one source; display order)
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PROMPT_VERSION = "verify.v1"
PROMPTS = Path(__file__).with_name("prompts")
CLASSES = ("cell_type", "program", "unresolved")
SHORT = {"RELIABLE-PROGRAM": "RP", "REAL-BUT-UNSTABLE": "RBU", "UNCERTAIN": "UNC", "NOISE": "NOISE"}
BATCH_SIZE = 24          # CONVENTION: the earlier vetting driver / multi-sample vetting driver batches of 24 factors


def agent():
    """The Verifier recorded when a review file names none: `agents.agent_name()` ($CARTOAGENT_AGENT; else
    'Claude Code agent' in a shell started by Claude Code, else 'agent')."""
    return agents.agent_name()


def annotator_of(out):
    """(name, where it is recorded) of who wrote the annotations of OUT: the annotator `annotate apply` recorded
    in OUT.annotations.provenance.json, else the model `annotate call` recorded in OUT.call.provenance.json, else
    the name `annotate apply` would record in this shell (`agent()`), with the source 'not recorded'."""
    for suffix, key, field, source in ((".annotations.provenance.json", "params", "annotator", "annotate apply"),
                                       (".call.provenance.json", "notes", "annotator", "annotate call")):
        try:
            rec = json.loads(Path(f"{out}{suffix}").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = ((rec.get(key) or {}) if isinstance(rec, dict) else {}).get(field)
        if isinstance(name, str) and name.strip():
            return name.strip(), source
    return agent(), "not recorded"


def same_writer(a, b):
    """Whether two recorded names are the same writer: equal when letter case, hyphens and spacing are ignored."""
    def norm(x):
        return " ".join(str(x or "").lower().replace("-", " ").replace("_", " ").split())
    return bool(norm(a)) and norm(a) == norm(b)


def self_check_message(who, out):
    """The warning of a merge whose reviews were written by the annotator (who: apply_verification()["who"])."""
    n, part = len(who["batches"]), who["self_check_batches"]
    where = "" if len(part) == n else f" in {', '.join(part)}"
    again = f"`cartoagent annotate verify {out} --merge` again"
    field = f"the \"verifier\" field of each review file ({out}.batchNN.review.json)"
    if set(part) <= set(who["unnamed_batches"]):
        return (f"the review files{where} do not say who wrote them, so they count as written by the agent of this "
                f"shell ({who['annotator']}), which also wrote the names; this is not an independent check. If "
                f"another agent or a person wrote the reviews, put their name in {field} and run {again}; if not, "
                "have one answer the verify prompts first")
    return (f"these names were checked by the agent that wrote them ({who['annotator']}){where}; this is not an "
            "independent check. To make it one, have another agent or a person answer the verify prompts and put "
            f"their own name in {field}, then run {again}")


VERIFIED = "verified"
INHERITED, AUDIT_AGREE, AUDIT_DISAGREE = "inherited", "inherited+audit-agree", "inherited+audit-disagree"
INHERITED_CONFIDENCE = "inherited"

# OUT.verdicts.tsv: the first twelve columns are the contract the review view reads; the extra ones follow.
COLUMNS = ["K", "verdict", "label", "alias", "second_best", "confidence", "upheld", "class_disagreement", "issue",
           "evidence", "current_name", "provenance"]
EXTRA_COLUMNS = ["unit", "annotator_class", "verifier_class", "proposed_label", "proposed_alias", "verifier", "batch",
                 "inherited_verdict", "annotator", "self_check"]
AGREEMENT_COLUMNS = ["K", "prior", "ported", "agree", "alias"]
PROPOSED = ["label", "alias", "kind", "compartment", "confidence", "key_genes", "second_best", "alternatives",
            "rationale"]

ISOLATION = ("Isolation: work only from the evidence this prompt gives. Do not open Names tables, labels stores, "
             "<out>.names.json, the Catalog's alias tables or the verdicts of earlier passes: this pass judges the "
             "evidence on its own, and the names in use are deliberately left out.")

# Column documentation of the bundle, generated from its own header so the prose never lists a column the file does
# not have (the earlier analysis refused prompts whose column prose disagreed with the bundle; here the prose is derived).
COLUMN_DOC = {
    "factor": "the factor id (K) within its model",
    "abundance": "the factor's share of all counts: major >= 0.5 %, minor, trace < 0.1 %",
    "share": "the factor's share of all counts, as a number",
    "de_support": "how many genes are significantly enriched in the factor: strong > 150, moderate, weak <= 30",
    "n_de": "the number of significantly enriched genes",
    "distribution": "Multi-sample dataset: specific (one Sample), restricted (one or two tissue contexts) or shared",
    "found_in": "Multi-sample dataset: the Samples that hold the factor",
    "marker_genes": ("the factor's most characteristic genes, most characteristic first (top genes by chi-square "
                     "interleaved with top genes by fold enrichment against all other factors): a hypothesis to "
                     "check against the territory"),
    "specificity": ("per marker gene: exclusive (at least half of its expression is in this factor), highest, top3 or "
                    "shared (other factors express it more)"),
    "markers_by_sample": "Multi-sample dataset: the factor's top genes recomputed within each Sample that holds it",
    "not_measured": ("marker genes of the factor that this Dataset does not measure (not on its gene panel; they "
                     "come from the data the profiles were made from): a name that cites one is not supported here"),
    "proposed_label": "the annotator's label (the claim under review)",
    "proposed_alias": "the annotator's UpperCamelCase alias",
    "proposed_kind": "the annotator's kind: cell_type, program or unresolved",
    "proposed_compartment": "the annotator's compartment",
    "proposed_confidence": "the annotator's confidence: high, medium or low",
    "proposed_key_genes": "the genes the annotator says support the label",
    "proposed_second_best": "the annotator's first alternative (the second-best name under review)",
    "proposed_alternatives": "every alternative the annotator gave: label [kind, confidence]: genes",
    "proposed_rationale": "the annotator's rationale (a claim, not evidence)",
}
PREFIX_DOC = {
    "vetting_mass": "vetting: the factor's share of the model's total mass",
    "vetting_eff_genes": ("vetting: effective number of genes, exp(entropy of P(gene|factor)); 'empty slot' marks a "
                          "near-uniform factor, which also matches across models"),
    "vetting_territory": ("vetting: TERRITORY, the 20 genes with the highest P(gene|factor), per 10,000 (the model's "
                          "view, not measured counts). Read it first"),
    "vetting_xk_min": ("vetting: the lowest cross-model stability (best cosine of sqrt P(gene|factor) against the "
                       "Dataset's other factor models) with its descriptive band; a proxy, not refit recovery"),
    "vetting_xk": "vetting: the best-matching factor and cosine in each other factor model, with the runner-up",
    "vetting_hexagons": "vetting: why the hexagon columns are not measured",
    "vetting_conc_top1": "vetting: the share of the factor's hexagon mass in its top 1% of hexagons (high = compact)",
    "vetting_neighbours": ("vetting: factors enriched in the factor's hotspot hexagons (fold), each with the number of "
                           "factors that list it (cited by)"),
    "vetting_cited_by": "vetting: how many other factors list this factor as a neighbour (high = common company)",
    "vetting_focus_neighbours": "vetting: the neighbours within the focus region",
    "vetting_focus": "vetting: the factor's mean posterior in the focus region over its mean elsewhere",
    "vetting_class_shares": ("vetting: the share of the factor's hexagon mass in each class of a partition, then "
                             "UNASSIGNED; divide by (1 - UNASSIGNED) for the share of the classified mass"),
    "roi": "ROI shares: the factor's share of mass inside each named group of regions and its enrichment",
    "cell_context": "cell context: where the factor's molecules sit, by the marker genes of the cell labels there",
    "neighbours": "spatial neighbours on squares of decoded molecules, with the attractor baseline (cited by)",
    "decoded_markers": "genes enriched in the factor's per-molecule decode that are not already marker genes",
    "reference": "reference projection: the best-matching reference profiles",
}

REVIEW_SHAPE = """{ "reviews": [ {
  "factor": "<string, the factor id>",
  "upheld": <JSON boolean: false whenever you find a real evidentiary problem>,
  "issue": "<the specific evidentiary error; empty if upheld>",
  "verdict": "RELIABLE-PROGRAM" | "REAL-BUT-UNSTABLE" | "UNCERTAIN" | "NOISE",
  "unit": "CELL-IDENTITY" | "CELL-STATE-PROGRAM" | "TISSUE-NICHE" | "TECHNICAL",
  "corrected_label": "<final label (= proposed if upheld)>",
  "corrected_alias": "<final UpperCamelCase alias (= proposed if upheld)>",
  "corrected_second_best": "<final second-best name; may be empty>",
  "evidence": "<the numbers the call rests on>"
} ], "summary": "<3 lines: n upheld / n corrected, class disagreements>" }"""

ANCHOR_SHAPE = """{ "anchors": [ {
  "factor": "<string>", "status": "SUPPORTED" | "CONTRADICTED",
  "corrected_label": "<the corrected name when CONTRADICTED, else empty>", "note": "<the territory evidence>"
} ], "neighbourhoods": "<at most 10 lines: which factor groups correspond to which compartments or structures>" }"""


# =====================================================================================================
# schemas
# =====================================================================================================

def review_schema():
    """JSON schema of the Verifier's answer (API mode sends it as the output format; agent mode shows its shape)."""
    s = {"type": "string"}
    item = {"type": "object",
            "properties": {"factor": s, "upheld": {"type": "boolean"}, "issue": s,
                           "verdict": {"type": "string", "enum": list(VERDICTS)},
                           "unit": {"type": "string", "enum": list(UNITS)},
                           "corrected_label": s, "corrected_alias": s, "corrected_second_best": s, "evidence": s},
            "required": ["factor", "upheld", "issue", "verdict", "unit", "corrected_label", "corrected_alias",
                         "corrected_second_best", "evidence"],
            "additionalProperties": False}
    return {"type": "object", "properties": {"reviews": {"type": "array", "items": item}, "summary": s},
            "required": ["reviews", "summary"], "additionalProperties": False}


def anchor_schema():
    s = {"type": "string"}
    item = {"type": "object",
            "properties": {"factor": s, "status": {"type": "string", "enum": ["SUPPORTED", "CONTRADICTED"]},
                           "corrected_label": s, "note": s},
            "required": ["factor", "status", "corrected_label", "note"], "additionalProperties": False}
    return {"type": "object", "properties": {"anchors": {"type": "array", "items": item}, "neighbourhoods": s},
            "required": ["anchors", "neighbourhoods"], "additionalProperties": False}


# =====================================================================================================
# paths and inputs
# =====================================================================================================

def paths(out):
    out = str(out)
    return {"evidence": f"{out}.evidence.json", "names": f"{out}.names.json",
            "manifest": f"{out}.verify.manifest.json", "bundle": f"{out}.verify.bundle.tsv",
            "anchor_prompt": f"{out}.verify.anchor.prompt.md", "anchor": f"{out}.verify.anchor.md",
            "synth_prompt": f"{out}.verify.synthesize.prompt.md", "report": f"{out}.verify.report.md",
            "verdicts": f"{out}.verdicts.tsv", "agreement": f"{out}.agreement.tsv", "llm": f"{out}.llm"}


def batch_paths(out, name):
    return {"prompt": f"{out}.{name}.verify.prompt.md", "evidence": f"{out}.{name}.verify.evidence.tsv",
            "review": f"{out}.{name}.review.json"}


def out_of(arg):
    """OUT of an argument that may be OUT, OUT.evidence.json or OUT.verdicts.tsv."""
    s = str(arg)
    for suf in (".evidence.json", ".verdicts.tsv", ".verify.manifest.json"):
        if s.endswith(suf):
            return s[:-len(suf)]
    return s


def annotation_files(out, evi):
    """The annotations files of the evidence's batches: <out>.annotations.json for one batch, else
    <out>.batchNN.annotations.json (the names `annotate evidence` gave in its prompts)."""
    bs = evi.get("batches") or []
    if len(bs) <= 1:
        return [Path(f"{out}.annotations.json")]
    return [Path(f"{out}.{b['name']}.annotations.json") for b in bs]


def load_evidence(out):
    p = Path(paths(out)["evidence"])
    evi = RV.load_json(p, "evidence JSON of `cartoagent annotate evidence`")
    if not isinstance(evi, dict) or "profiles" not in evi or "usable" not in evi:
        raise UserFixableError(f"{p}: not an evidence JSON of `cartoagent annotate evidence`")
    return evi


def load_inputs(out):
    """(evidence, annotations by factor, annotations files). The annotator's answer must pass `annotate apply`'s
    checks (schema, every requested factor once, genes shown); errors refuse (exit 4)."""
    evi = load_evidence(out)
    files = annotation_files(out, evi)
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise UserFixableError(f"annotations not found: {', '.join(missing)}. The annotator answers the prompt(s) of "
                               "`cartoagent annotate evidence` first (agent mode, or `annotate call` in API mode)")
    answers = [(str(f), RV.load_json(f, "annotations JSON")) for f in files]
    raw, _, issues = RV.merge_answers(evi, answers)
    errs = [m for _, s, m in issues if s == "error"]
    if errs:
        raise UserFixableError(f"the annotations have {len(errs)} validation error(s) (first: {errs[0]}); run "
                               f"`cartoagent annotate apply {' '.join(map(str, files))}` to see them, fix the JSON, "
                               "then verify")
    if not raw:
        raise UserFixableError("the annotations name no factor: nothing to verify")
    return evi, raw, files


# =====================================================================================================
# the annotator's proposal and the bundle
# =====================================================================================================

def second_best_of(a):
    """The annotator's second-best name: its first alternative's label ('' when it gave none)."""
    alts = a.get("alternatives") or []
    return str(alts[0].get("label", "")) if alts and isinstance(alts[0], dict) else ""


def proposal(a):
    """The annotator's proposal of one factor as flat strings (the proposed_* columns)."""
    alts = [x for x in a.get("alternatives") or [] if isinstance(x, dict)]
    return {"label": str(a.get("label", "")), "alias": str(a.get("alias", "")), "kind": str(a.get("kind", "")),
            "compartment": str(a.get("compartment", "")), "confidence": str(a.get("confidence", "")),
            "key_genes": ",".join(map(str, a.get("key_genes") or [])), "second_best": second_best_of(a),
            "alternatives": "; ".join(f"{x.get('label', '')} [{x.get('kind', '')}, {x.get('confidence', '')}]: "
                                      f"{','.join(map(str, x.get('genes') or []))}" for x in alts),
            "rationale": str(a.get("rationale", ""))}


def bundle_table(evi, raw):
    """One row per annotated factor: the evidence (annotate.evidence.evidence_table: cartloader's columns and the
    cartoagent additions, no names) and the annotator's proposal (proposed_*), in factor order."""
    from cartoagent.annotate import evidence as E
    t = E.evidence_table(evi)
    t["factor"] = t["factor"].astype(str)
    t = t[t["factor"].isin(set(raw))].drop(columns=["usable"], errors="ignore")
    t = t.loc[:, [c for c in t.columns if c == "factor" or not t[c].astype(str).isin(["", "nan", "None"]).all()]]
    prop = pd.DataFrame([{"factor": f, **{f"proposed_{k}": v for k, v in proposal(raw[f]).items()}} for f in raw])
    t = prop.merge(t, on="factor", how="left")
    order = sorted(t["factor"], key=S.factor_sort_key)
    t = t.set_index("factor").loc[order].reset_index()
    named = [c for c in t.columns if re.search(r"(^|_)(current|alias_ai|catalog_alias|ai_alias)($|_)", c)]
    if named:   # guard: names in use never reach the Verifier
        t = t.drop(columns=named)
    return t


def flat(x):
    """One-line TSV field: tabs, newlines and carriage returns become spaces (the earlier flat)."""
    if isinstance(x, (list, tuple)):
        x = ",".join(map(str, x))
    if x is None or (isinstance(x, float) and x != x):
        return ""
    return re.sub(r"[\t\r\n]+", " ", str(x))


def tsv_text(df):
    """The TSV text of a table (header + rows; every field flattened), so its sha256 is the content's."""
    buf = io.StringIO()
    df.map(flat).to_csv(buf, sep="\t", index=False, lineterminator="\n")
    return buf.getvalue()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def make_batches(ids, size):
    """{'batch01': [ids], ...}: consecutive chunks of `size` factors (size <= 0: one batch)."""
    ids = list(ids)
    if size <= 0 or size >= len(ids):
        return {"batch01": ids} if ids else {}
    return {f"batch{i // size + 1:02d}": ids[i:i + size] for i in range(0, len(ids), size)}


# =====================================================================================================
# prompts
# =====================================================================================================

def template(name):
    p = PROMPTS / name
    try:
        return p.read_text(encoding="utf-8")
    except OSError as e:   # pragma: no cover - package data missing from an install
        raise UserFixableError(f"prompt template {p} missing from the installation: {e}") from e


def render(name, **values):
    return Template(template(name)).substitute(**values)


def column_doc(columns):
    """'- column: meaning' lines for the columns of the bundle (only those present)."""
    lines = []
    for c in columns:
        doc = COLUMN_DOC.get(c)
        if doc is None:
            key = next((k for k in sorted(PREFIX_DOC, key=len, reverse=True) if c == k or c.startswith(k + "_")),
                       None)
            doc = PREFIX_DOC[key] if key else "a cartoagent addition to the evidence (`cartoagent annotate evidence`)"
        lines.append(f"- {c}: {doc}")
    return "\n".join(lines)


def xk_band_of(value):
    """The band of one vetting_xk_min value: '0.72 (stable)' -> 'stable'; a number with no band given ('0.72 (not
    measured)', bands not set: the value WAS measured) -> 'measured, no band given'; a bare number -> 'measured, no
    band given'; anything else ('not measured', '') -> 'not measured' (no other model to compare)."""
    v = str(value).strip()
    if not re.match(r"^-?\d", v):
        return "not measured"
    m = re.search(r"\(([^)]+)\)\s*$", v)
    band = m.group(1).strip() if m else ""
    return band if band and not band.startswith("not measured") else "measured, no band given"


def stability_line(bundle):
    """The xk band counts of THIS bundle, computed when the prompts are written so the prompt never asserts a stale
    distribution (the earlier xk_bands); '' without vetting columns."""
    if "vetting_xk_min" not in bundle.columns:
        return ("- No stability column (vetting_xk_min): the evidence was built without --vet, so stability, "
                "territory and mass were not measured. Judge from the marker genes and their specificity, and say "
                "when a call needs the missing columns.")
    counts = {}
    for v in bundle["vetting_xk_min"].astype(str):
        counts[xk_band_of(v)] = counts.get(xk_band_of(v), 0) + 1
    parts = ", ".join(f"{n} {b}" for b, n in sorted(counts.items(), key=lambda kv: -kv[1]))
    return f"- In THIS bundle ({len(bundle)} factors), vetting_xk_min reads: {parts}."


def prompt_values(evi):
    from cartoagent.annotate import evidence as E
    model = evi.get("model_id") or evi.get("layer")
    m = re.fullmatch(r"t(\d+)-f(\d+)", str(model))
    shape = f" ({m.group(1)} um hexagons, {m.group(2)} factors)" if m else ""
    note = E.FAMILY_NOTES.get(evi.get("family"), E.FAMILY_NOTES["external"]).format(model=model, shape=shape)
    layer = f"{evi.get('layer')} ({evi.get('layer_description', '')}; {evi.get('n_labels')} labels)\n{note}"
    tissue = "; ".join(evi.get("tissues") or []) or "not given"
    return {"organism": evi.get("organism") or "not given", "tissue": tissue,
            "layer": layer, "rubric": template("rubric.md").rstrip("\n"), "isolation": ISOLATION}


def _inline(text, what):
    return f"{what} (TSV):\n```tsv\n{text.rstrip(chr(10))}\n```"


def digest_text(bundle):
    """Every factor in one line (API mode, to look neighbours up): factor, proposed label, top marker genes."""
    cols = [c for c in ("factor", "proposed_label", "proposed_kind", "marker_genes", "vetting_mass")
            if c in bundle.columns]
    d = bundle[cols].copy()
    if "marker_genes" in d.columns:
        d["marker_genes"] = d["marker_genes"].astype(str).map(lambda s: ",".join(s.split(",")[:6]))
    return tsv_text(d)


def anchor_prompt(evi, bundle, out, mode="agent", bundle_text=None):
    pv = prompt_values(evi)
    if mode == "agent":
        ev = f"Read the bundle (every annotated factor, one row each): {paths(out)['bundle']}"
        output = (f"Write your output to {paths(out)['anchor']} as: a concise list (factor, proposed name, SUPPORTED "
                  "or CONTRADICTED by the territory evidence, corrected name where contradicted), then the "
                  "neighbourhood summary. Your final message: a 3-line summary.")
    else:
        ev = _inline(bundle_text if bundle_text is not None else tsv_text(bundle), "The bundle, every annotated factor")
        output = "Return only the JSON object required by the schema:\n" + ANCHOR_SHAPE
    return render("anchor.md", columns=column_doc(bundle.columns), stability=stability_line(bundle), evidence=ev,
                  output=output, **pv)


def verify_prompt(evi, bundle, out, name, ids, n_batches, mode="agent", anchor_text=None):
    pv = prompt_values(evi)
    bp = batch_paths(out, name)
    rows = bundle[bundle["factor"].isin(set(ids))]
    if mode == "agent":
        ev = (f"Read your rows (one per factor): {bp['evidence']}\n"
              f"Look a neighbour up in the bundle (every annotated factor): {paths(out)['bundle']}")
        anchor = (f"Then the anchor map, when it exists: {paths(out)['anchor']} (written by the anchor prompt "
                  f"{paths(out)['anchor_prompt']}; it orients, it does not decide)")
        output = (f"Write STRICT JSON (no markdown fences, no commentary) to {bp['review']} with exactly this shape:\n"
                  f"{REVIEW_SHAPE}\nBeside \"reviews\" and \"summary\" add one more top-level field, \"verifier\": "
                  "your own name (for example \"Codex helper agent\"). The merge records it; a review written by the "
                  "agent that wrote the names is marked as not independent, and one filled in by a script without "
                  "reading the evidence is not a review.\n"
                  "One review per factor of this batch, factor ids as strings. When every batch has "
                  f"its file, run:\n    cartoagent annotate verify {out} --merge\nYour final message: a 3-line "
                  "summary (n upheld / n corrected, class disagreements).")
    else:
        ev = (_inline(tsv_text(rows), "Your rows, one per factor") + "\n"
              + _inline(digest_text(bundle), "Every annotated factor, to look neighbours up"))
        anchor = (f"The anchor map (it orients, it does not decide):\n{anchor_text.strip()}" if anchor_text
                  else "No anchor map was made.")
        output = "Return only the JSON object required by the schema:\n" + REVIEW_SHAPE
    batch = f"{name} of {n_batches}" if n_batches > 1 else "one batch"
    return render("verify.md", factors=", ".join(ids), n=len(ids), batch=batch,
                  columns=column_doc(bundle.columns), stability=stability_line(bundle), evidence=ev, anchor=anchor,
                  output=output, **pv)


def synthesize_prompt(evi, out):
    p = paths(out)
    pv = prompt_values(evi)
    return render("synthesize.md", layer=pv["layer"].split("\n")[0], tissue=pv["tissue"], verdicts=p["verdicts"],
                  anchor=p["anchor"], report=p["report"])


def system_prompt():
    return template("system.md").strip()


def anchor_markdown(data):
    """The anchor map (API mode answer) as Markdown."""
    lines = ["# Anchor map", "", "| factor | status | corrected name | territory evidence |", "|---|---|---|---|"]
    for a in data.get("anchors") or []:
        lines.append(f"| {flat(a.get('factor'))} | {flat(a.get('status'))} | {flat(a.get('corrected_label'))} | "
                     f"{flat(a.get('note'))} |")
    lines += ["", "## Neighbourhoods", "", str(data.get("neighbourhoods") or "").strip(), ""]
    return "\n".join(lines)


# =====================================================================================================
# emit (prompts, batch evidence, manifest)
# =====================================================================================================

def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return str(p)


def read_manifest(out):
    p = Path(paths(out)["manifest"])
    if not p.is_file():
        return None
    return RV.load_json(p, "verify manifest")


def _set_aside(out, old, reason):
    """Rename the review answers of an older manifest out of the way (kept, never deleted)."""
    moved = []
    for name in (old or {}).get("batches") or {}:
        rp = Path(batch_paths(out, name)["review"])
        if rp.is_file():
            dest = rp.with_name(rp.name[:-len(".json")] + f".stale-{(old.get('bundle_sha256') or 'old')[:12]}.json")
            os.replace(rp, dest)
            moved.append(str(dest))
    if moved:
        log.warning("%s: the earlier review answers no longer match; kept as %s", reason, ", ".join(moved))
    return moved


def emit(out, size=BATCH_SIZE, mode="agent"):
    """Write the bundle, one evidence TSV per batch, the prompts (agent mode) and the manifest. Answers of an earlier
    manifest whose bundle or batches differ are set aside (renamed *.stale-<sha>.json), never merged. Returns
    {bundle, bundle_sha256, batches, outputs, stale, evi, raw, bundle_df}."""
    out = str(out)
    evi, raw, files = load_inputs(out)
    bundle = bundle_table(evi, raw)
    text = tsv_text(bundle)
    sha = sha256_text(text)
    batches = make_batches(list(bundle["factor"]), size)
    p = paths(out)
    old = read_manifest(out)
    stale = []
    if old and (old.get("bundle_sha256") != sha or old.get("batches") != batches):
        stale = _set_aside(out, old, "the evidence, the annotations or the batches changed since the last "
                                     "`annotate verify`")
    outputs = [_write(p["bundle"], text)]
    batch_sha = {}
    for name, ids in batches.items():
        bt = tsv_text(bundle[bundle["factor"].isin(set(ids))])
        batch_sha[name] = sha256_text(bt)
        outputs.append(_write(batch_paths(out, name)["evidence"], bt))
    if mode == "agent":
        outputs.append(_write(p["anchor_prompt"], anchor_prompt(evi, bundle, out, "agent")))
        for name, ids in batches.items():
            outputs.append(_write(batch_paths(out, name)["prompt"],
                                  verify_prompt(evi, bundle, out, name, ids, len(batches), "agent")))
    man = {"prompt_version": PROMPT_VERSION, "mode": mode, "batch_size": int(size),
           "bundle": Path(p["bundle"]).name, "bundle_sha256": sha, "batches": batches, "batch_sha256": batch_sha,
           "evidence": Path(p["evidence"]).name, "evidence_sha256": file_sha(p["evidence"]),
           "annotations_sha256": {f.name: file_sha(f) for f in files},
           "created": dt.datetime.now().isoformat(timespec="seconds")}
    outputs.append(_write(p["manifest"], json.dumps(man, indent=1) + "\n"))
    return {"bundle": p["bundle"], "bundle_sha256": sha, "batches": batches, "outputs": outputs, "stale": stale,
            "evi": evi, "raw": raw, "bundle_df": bundle, "files": [str(f) for f in files]}


# =====================================================================================================
# API mode: the Verifier is the Claude API
# =====================================================================================================

def _api_call(opts, llm_dir, name, system, user, schema):
    """One request, or its saved response (<out>.llm/verify.<name>.<key>.json, cartloader's payload and key), reused
    unless opts.no_reuse. Returns (data, call record)."""
    from cartoagent.annotate import llm
    key = llm.response_key(opts.model_name, opts.effort, system, user, schema)
    path = Path(llm_dir) / f"verify.{name}.{key}.json"
    call = {"name": name, "file": path.name, "reused": False}
    if path.is_file() and not opts.no_reuse:
        saved = json.loads(path.read_text(encoding="utf-8"))
        call.update(model=saved.get("model"), usage=saved.get("usage"), reused=True)
        log.info("%s: reusing saved response %s", name, path)
        return saved["data"], call
    log.info("%s: sending to %s (effort %s)", name, opts.model_name, opts.effort)
    try:
        data, model, usage = llm.call_claude(system, user, schema, opts.model_name, opts.effort,
                                             opts.max_output_tokens, not opts.no_fallbacks)
    except llm.OutputTruncated as e:
        raise UserFixableError(f"{name}: the Verifier's answer overflowed the output budget ({e}); use a smaller "
                               "--batch or a larger --max-output-tokens") from e
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": model, "api_type": llm.API_TYPE, "effort": opts.effort, "usage": usage,
                                "prompt_version": PROMPT_VERSION, "system": system, "prompt": user, "data": data},
                               indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    call.update(model=model, usage=usage)
    return data, call


def run_api(out, emitted, opts, anchor=True, threads=1):
    """API mode: the anchor request (unless anchor=False; its map goes into every verify request and to
    OUT.verify.anchor.md), then one verify request per batch, written to OUT.batchNN.review.json with the answering
    model as "verifier". opts: model_name, effort, max_output_tokens, no_fallbacks, no_reuse.
    Returns {reviews, anchor, calls, responses_sha256}."""
    from concurrent.futures import ThreadPoolExecutor
    from cartoagent.annotate import llm
    out = str(out)
    p = paths(out)
    evi, bundle, batches = emitted["evi"], emitted["bundle_df"], emitted["batches"]
    system = system_prompt()
    calls, written = [], []
    anchor_text = None
    if anchor:
        data, call = _api_call(opts, p["llm"], "anchor", system, anchor_prompt(evi, bundle, out, "api"),
                               anchor_schema())
        calls.append(call)
        anchor_text = anchor_markdown(data)
        written.append(_write(p["anchor"], anchor_text))

    def one(item):
        name, ids = item
        user = verify_prompt(evi, bundle, out, name, ids, len(batches), "api", anchor_text)
        data, call = _api_call(opts, p["llm"], name, system, user, review_schema())
        data = dict(data, verifier=call.get("model") or opts.model_name)
        return name, data, call

    with ThreadPoolExecutor(max_workers=max(1, min(int(threads or 1), len(batches) or 1))) as ex:
        results = list(ex.map(one, list(batches.items())))
    for name, data, call in results:
        calls.append(call)
        written.append(_write(batch_paths(out, name)["review"], json.dumps(data, indent=1, ensure_ascii=False) + "\n"))
    responses = {}
    for c in calls:
        fp = Path(p["llm"]) / c["file"]
        if fp.is_file():
            responses[c["file"]] = file_sha(fp)
    return {"reviews": written, "anchor": p["anchor"] if anchor else None, "calls": calls,
            "usage": llm.total_usage(calls), "responses_sha256": responses}


# =====================================================================================================
# checking the answers
# =====================================================================================================

def validate_review(data, ids, path):
    """({factor: review}, problems) of one answer file against the factors its batch asked for. Problems: not a
    {"reviews": [...]} object, a duplicate or foreign factor, upheld not a JSON boolean, a verdict or unit outside
    the rubric, a string field of another type. A missing corrected_* field is allowed (final_fields falls back)."""
    probs, got = [], {}
    name = Path(path).name
    if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
        return got, [f"{name}: expected a JSON object {{\"reviews\": [...]}}"]
    want = {str(i) for i in ids}
    for i, r in enumerate(data["reviews"]):
        if not isinstance(r, dict) or "factor" not in r:
            probs.append(f"{name}: reviews[{i}] is not an object with a factor")
            continue
        f = str(r["factor"])
        if f in got:
            probs.append(f"{name}: duplicate record for factor {f}")
            continue
        if f not in want:
            probs.append(f"{name}: factor {f} does not belong to this batch")
            continue
        if type(r.get("upheld")) is not bool:
            # JSON type drift: the string "false" is truthy and would record a correction as upheld
            probs.append(f"factor {f}: 'upheld' must be a JSON boolean, got {r.get('upheld')!r}")
        if r.get("verdict") not in VERDICTS:
            probs.append(f"factor {f}: verdict {r.get('verdict')!r} not in {list(VERDICTS)}")
        if r.get("unit") not in UNITS:
            probs.append(f"factor {f}: unit {r.get('unit')!r} not in {list(UNITS)}")
        for k in ("issue", "corrected_label", "corrected_alias", "corrected_second_best", "evidence"):
            if k in r and not isinstance(r[k], str):
                probs.append(f"factor {f}: {k} must be a string")
        got[f] = r
    return got, probs


def final_fields(a, v):
    """The verifier-override rule, in ONE place (the earlier vetting driver's final_fields): overturned -> the
    Verifier's corrected value, falling back to the annotator's when the Verifier OMITTED the field; upheld -> the
    annotator's. corrected_second_best is the one field where "" is a real correction (a rejected rewording is
    cleared, not replaced), so only a MISSING key falls back. corrected_alias keeps the `or`: an empty alias is never
    valid, so blank and missing mean the same there. a: {proposed_alias, second_best_alias}."""
    if not v["upheld"]:
        alias = v.get("corrected_alias") or a["proposed_alias"]
        if "corrected_second_best" in v:
            second = v["corrected_second_best"]
        else:
            second = a.get("second_best_alias", "")
    else:
        alias = a["proposed_alias"]
        second = a.get("second_best_alias", "")
    return alias, second


def annotator_class(a):
    """The kind of call the annotator made: cell_type, program or unresolved."""
    if a.get("kind") == "unresolved" or a.get("label") == S.UNRESOLVED:
        return "unresolved"
    return "program" if a.get("kind") == "program" else "cell_type"


def verifier_class(verdict, unit):
    """The Verifier's class: unresolved (NOISE or TECHNICAL), cell_type (CELL-IDENTITY) or program (a state program
    or a tissue niche)."""
    if verdict == "NOISE" or unit == "TECHNICAL":
        return "unresolved"
    return "cell_type" if unit == "CELL-IDENTITY" else "program"


def class_disagreement(a, verdict, unit):
    """True when the annotator's class and the Verifier's differ. An UNCERTAIN verdict on a factor the annotator left
    unresolved is not a disagreement (neither found a coherent identity)."""
    ac, vc = annotator_class(a), verifier_class(verdict, unit)
    if verdict == "UNCERTAIN" and ac == "unresolved":
        return False
    return ac != vc


def final_record(a, v):
    """(record, problems) of one factor: the Verifier's verdict and unit, the final label / alias / second-best
    (final_fields), the classes and the disagreement flag."""
    probs = []
    f = str(a.get("factor"))
    ann = {"proposed_alias": str(a.get("alias") or ""), "second_best_alias": second_best_of(a)}
    alias, second = final_fields(ann, v)
    label = str(a.get("label") or "")
    if not v["upheld"] and v.get("corrected_label"):
        label = v["corrected_label"]
        if not v.get("corrected_alias") and label != a.get("label"):
            alias = S.normalize_alias(label)        # a corrected label never keeps the rejected alias
    dis = class_disagreement(a, v["verdict"], v["unit"])
    if v["upheld"]:
        if dis:
            probs.append(f"factor {f}: upheld=true but the verdict {v['verdict']} / unit {v['unit']} changes the "
                         f"annotator's class ({annotator_class(a)} -> {verifier_class(v['verdict'], v['unit'])}): "
                         "an agreement cannot change the class")
        cl = str(v.get("corrected_label") or "").strip()
        if cl and cl != str(a.get("label") or "").strip():
            probs.append(f"factor {f}: upheld=true but corrected_label {cl!r} differs from the annotator's label "
                         f"{str(a.get('label') or '')!r}: an agreement cannot relabel (set upheld=false to correct)")
        ca = v.get("corrected_alias")
        if ca and S.normalize_alias(ca) != S.normalize_alias(ann["proposed_alias"]):
            probs.append(f"factor {f}: upheld=true but corrected_alias {ca!r} differs from the proposed "
                         f"{ann['proposed_alias']!r}: an agreement cannot rename")
    if not str(alias).strip() or not str(label).strip():
        probs.append(f"factor {f}: no label or alias from the Verifier or the annotator")
    rec = {"verdict": v["verdict"], "unit": v["unit"], "label": label, "alias": alias, "second_best": second,
           "annotator_class": annotator_class(a), "verifier_class": verifier_class(v["verdict"], v["unit"]),
           "class_disagreement": dis}
    return rec, probs


# =====================================================================================================
# merge: apply_verification
# =====================================================================================================

def read_table(path):
    """A TSV read as strings (missing values as '')."""
    try:
        return pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False, quoting=3)
    except FileNotFoundError:
        raise UserFixableError(f"not found: {path}") from None
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {path}: {e}") from e


def read_verdicts(path):
    """A verdicts table as rows {K, verdict, label, alias, second_best, confidence, current_name, ...}: this module's
    OUT.verdicts.tsv, or the earlier analysis's verdicts_<arm>.tsv (factor, best_alias, second_best_alias, current_alias) and
    prior verdict tables (factor, verdict, verified_alias, current_alias, overturned, source). Verdicts outside the
    rubric refuse."""
    df = read_table(path)
    cols = set(df.columns)
    kcol = "K" if "K" in cols else "factor" if "factor" in cols else None
    if kcol is None or "verdict" not in cols:
        raise UserFixableError(f"{path}: not a verdicts table (needs K or factor, and verdict)")
    rows = []
    for r in df.to_dict("records"):
        alias = r.get("alias") or r.get("best_alias") or r.get("verified_alias") or ""
        row = dict(r)
        row.update({"K": str(r[kcol]).strip(), "verdict": str(r["verdict"]).strip(), "alias": alias,
                    "label": r.get("label") or alias,
                    "second_best": r.get("second_best", r.get("second_best_alias", "")),
                    "current_name": r.get("current_name", r.get("current_alias", ""))})
        rows.append(row)
    bad = sorted({r["verdict"] for r in rows if r["verdict"] and r["verdict"] not in VERDICTS})
    if bad:
        raise UserFixableError(f"{path}: verdicts {bad} are not in the rubric {list(VERDICTS)}")
    ks = [r["K"] for r in rows]
    dup = sorted({k for k in ks if ks.count(k) > 1})
    if dup:
        raise UserFixableError(f"{path}: duplicate factor(s) {dup[:6]}")
    return rows


def _current_names(out):
    p = Path(paths(out)["names"])
    if not p.is_file():
        return {}
    try:
        names = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(f): str((v or {}).get("current", "")) for f, v in names.items()} if isinstance(names, dict) else {}


def apply_verification(out, inherited=None, write=True):
    """Merge the Verifier's answers into OUT.verdicts.tsv (verifier-final). Refuses (exit 4, nothing written) a
    missing manifest, a bundle that changed since the prompts were written, a missing batch answer, a factor set
    that differs from the manifest, and any record problem (all listed at once). inherited: a verdicts table whose
    verdict per factor is recorded as inherited_verdict, with OUT.agreement.tsv (K prior ported agree alias).
    Each row also says who wrote the names (annotator, from annotator_of) and whether its review was written by
    that same writer (self_check 1: not an independent check). A review of API mode is a request of its own that
    sees only the evidence, so it is never a self check.
    Returns {verdicts, rows (DataFrame), counts, n_corrected, n_disagree, agreement, outputs, who}; who =
    {annotator, annotator_source, verifiers, batches, self_check, self_check_batches, unnamed_batches (the
    review files without a "verifier" field: taken as written by the agent of this shell)}."""
    out = str(out)
    p = paths(out)
    man = read_manifest(out)
    if man is None:
        raise UserFixableError(f"{p['manifest']} missing: run `cartoagent annotate verify {out}` first (it writes the "
                               "batch manifest the merge checks the answers against)")
    if "bundle_sha256" not in man or "batches" not in man:
        raise UserFixableError(f"{p['manifest']} is not a verify manifest; run `cartoagent annotate verify {out}` "
                               "again and redo the batches")
    evi, raw, _ = load_inputs(out)
    bundle = bundle_table(evi, raw)
    now = sha256_text(tsv_text(bundle))
    if now != man["bundle_sha256"]:
        raise UserFixableError(
            f"the evidence or the annotations of {out} changed since the verify prompts were written (bundle sha256 "
            f"{now[:12]} vs manifest {man['bundle_sha256'][:12]}): these answers verify a bundle that no longer "
            f"exists. Run `cartoagent annotate verify {out}` again and redo the batches")
    expected = {name: [str(i) for i in ids] for name, ids in man["batches"].items()}
    reviews, where, probs, verifiers, unnamed = {}, {}, [], {}, []
    for name in sorted(expected):
        rp = Path(batch_paths(out, name)["review"])
        if not rp.is_file():
            raise UserFixableError(f"missing batch answer {rp}: the verify run is incomplete, not finished "
                                   f"(answer {batch_paths(out, name)['prompt']} first)")
        data = RV.load_json(rp, "review JSON")
        got, pr = validate_review(data, expected[name], rp)
        probs += pr
        for f, r in got.items():
            if f in reviews:
                probs.append(f"{rp.name}: factor {f} is also answered in {where[f]}")
                continue
            reviews[f], where[f] = r, rp.name
        verifiers[name] = str(data.get("verifier") or agent()) if isinstance(data, dict) else agent()
        if not (isinstance(data, dict) and str(data.get("verifier") or "").strip()):
            unnamed.append(name)
    want = {f for ids in expected.values() for f in ids}
    if set(raw) != want:
        probs.append(f"the annotated factors {sorted(set(raw) ^ want, key=S.factor_sort_key)} differ from the "
                     "manifest; run `annotate verify` again")
    missing = sorted(want - set(reviews), key=S.factor_sort_key)
    if missing:
        probs.append(f"no review for factor(s) {', '.join(missing)}")
    batch_of = {f: name for name, ids in expected.items() for f in ids}
    finals = {}
    for f in sorted(want & set(reviews) & set(raw), key=S.factor_sort_key):
        v = reviews[f]
        if type(v.get("upheld")) is not bool or v.get("verdict") not in VERDICTS or v.get("unit") not in UNITS:
            continue                                   # already reported by validate_review
        rec, pr = final_record(raw[f], v)
        probs += pr
        finals[f] = rec
    inh = {}
    if inherited:
        inh = {r["K"]: r["verdict"] for r in read_verdicts(inherited)}
    if probs:
        e = UserFixableError("merge refused, nothing written; fix the review JSON:\n  " + "\n  ".join(probs[:40])
                             + (f"\n  ... and {len(probs) - 40} more" if len(probs) > 40 else ""))
        e.result = {"problems": probs}
        raise e
    current = _current_names(out)
    annotator, annotator_source = annotator_of(out)
    own = {name: man.get("mode") != "api" and same_writer(verifiers.get(name) or agent(), annotator)
           for name in expected}
    rows = []
    for f, rec in finals.items():
        a, v = raw[f], reviews[f]
        ev = str(v.get("evidence") or "").strip()
        rat = str(a.get("rationale") or "").strip()
        rows.append({
            "K": f, "verdict": rec["verdict"], "label": rec["label"], "alias": rec["alias"],
            "second_best": rec["second_best"], "confidence": a.get("confidence", ""), "upheld": int(v["upheld"]),
            "class_disagreement": int(rec["class_disagreement"]), "issue": v.get("issue", ""),
            "evidence": " | ".join(x for x in (f"verifier: {ev}" if ev else "", f"annotator: {rat}" if rat else "")
                                   if x),
            "current_name": current.get(f, ""), "provenance": VERIFIED, "unit": rec["unit"],
            "annotator_class": rec["annotator_class"], "verifier_class": rec["verifier_class"],
            "proposed_label": a.get("label", ""), "proposed_alias": a.get("alias", ""),
            "verifier": verifiers.get(batch_of[f]) or agent(), "batch": batch_of[f],
            "inherited_verdict": inh.get(f, ""), "annotator": annotator, "self_check": int(own[batch_of[f]])})
    df = pd.DataFrame(rows, columns=COLUMNS + EXTRA_COLUMNS)
    counts = {k: int((df["verdict"] == k).sum()) for k in VERDICTS}
    res = {"verdicts": p["verdicts"], "rows": df, "counts": counts, "n_factors": len(df),
           "n_corrected": int((df["upheld"] == 0).sum()), "n_disagree": int(df["class_disagreement"].sum()),
           "units": {u: int((df["unit"] == u).sum()) for u in UNITS}, "agreement": None, "outputs": [],
           "who": {"annotator": annotator, "annotator_source": annotator_source,
                   "verifiers": sorted({verifiers.get(n) or agent() for n in expected}), "batches": sorted(expected),
                   "self_check": any(own.values()), "self_check_batches": sorted(n for n, v in own.items() if v),
                   "unnamed_batches": sorted(unnamed)}}
    if inh:
        both = df[df["inherited_verdict"] != ""]
        ag = pd.DataFrame({"K": both["K"], "prior": both["inherited_verdict"], "ported": both["verdict"],
                           "agree": (both["inherited_verdict"] == both["verdict"]).astype(int),
                           "alias": both["alias"]}, columns=AGREEMENT_COLUMNS)
        res["agreement"] = {"n": int(len(ag)), "agree": int(ag["agree"].sum()), "path": p["agreement"],
                            "cells": confusion_cells(ag["prior"], ag["ported"])}
        if write:
            res["outputs"].append(_write(p["agreement"], tsv_text(ag)))
    if write:
        res["outputs"].insert(0, _write(p["verdicts"], tsv_text(df)))
        res["outputs"].append(_write(p["synth_prompt"], synthesize_prompt(evi, out)))
    return res


def confusion_cells(prior, got):
    """[(prior, got, n)] sorted by n descending (the earlier analysis's agreement printout)."""
    cells = {}
    for e, g in zip(prior, got):
        cells[(e, g)] = cells.get((e, g), 0) + 1
    return [{"prior": e, "ported": g, "n": n, "agree": e == g}
            for (e, g), n in sorted(cells.items(), key=lambda kv: -kv[1])]


# =====================================================================================================
# confusion matrices (plot verdicts)
# =====================================================================================================

def confusion(df, vs="annotator"):
    """(row labels, column labels, counts [rows x cols] list of lists, n skipped) of a verdicts table.
    vs='annotator': annotator_class x verifier_class (CLASSES); vs='inherited': inherited_verdict (or an agreement
    table's prior) x verdict (or ported), in VERDICTS order. Rows without the compared value are skipped.
    An UNCERTAIN verdict on a factor the annotator left unresolved is counted on the diagonal (unresolved x
    unresolved), as class_disagreement does: the off-diagonal count equals the table's class_disagreement rows."""
    cols = set(df.columns)
    if vs == "annotator":
        if not {"annotator_class", "verifier_class"} <= cols:
            raise UserFixableError("the table has no annotator_class / verifier_class columns (a verdicts table of "
                                   "`annotate verify --merge` has them); use --vs inherited for an inherited one")
        a, b, labels = df["annotator_class"].astype(str), df["verifier_class"].astype(str), list(CLASSES)
        if "verdict" in cols:
            unc = (df["verdict"].astype(str) == "UNCERTAIN") & (a == "unresolved")
            b = b.where(~unc, "unresolved")
        rl = cl = labels
    elif vs == "inherited":
        if {"prior", "ported"} <= cols:
            a, b = df["prior"].astype(str), df["ported"].astype(str)
        elif "inherited_verdict" in cols:
            a, b = df["inherited_verdict"].astype(str), df["verdict"].astype(str)
        else:
            raise UserFixableError("the table has no inherited verdicts: run `cartoagent annotate verify OUT --merge "
                                   "--inherited PRIOR.tsv`, or pass its OUT.agreement.tsv")
        rl = cl = list(VERDICTS)
    else:
        raise UserFixableError(f"--vs must be annotator or inherited, got {vs!r}")
    M = [[0] * len(cl) for _ in rl]
    skipped = 0
    for x, y in zip(a, b):
        if x not in rl or y not in cl:
            skipped += 1
            continue
        M[rl.index(x)][cl.index(y)] += 1
    return rl, cl, M, skipped


def miss_summary(rl, cl, M, vs):
    """The subtitle derived from the matrix itself (the earlier fig_agreement): never a hard-coded claim."""
    misses = [(i, j) for i in range(len(rl)) for j in range(len(cl)) if rl[i] != cl[j] and M[i][j]]
    if not misses:
        return "no disagreements"
    if vs == "inherited":
        unc = rl.index("UNCERTAIN")
        if all(unc in (i, j) for i, j in misses):
            return "all disagreements on the UNCERTAIN boundary"
        return "disagreements include non-UNCERTAIN verdicts"
    n = sum(M[i][j] for i, j in misses)
    return f"{n} class disagreement{'s' if n != 1 else ''} flagged for the user"


# =====================================================================================================
# ingest (inherited verdicts and names)
# =====================================================================================================

def build_ingest(prior_rows, audit_rows=None, source="the inherited table"):
    """the earlier prior-ingest build: inherited rows in the verdicts shape (COLUMNS), carried unchanged.
    prior_rows: [{K, verdict ('' for a names-only source), label, alias, current_name[, overturned, source, status]}].
    audit_rows: [{K or factor, agree (1/0)[, prior, ported]}] from an audit of a sample of them.
    provenance: inherited (not audited), inherited+audit-agree, inherited+audit-disagree. upheld stays 1 and
    class_disagreement 0 (nothing is re-adjudicated); confidence is the literal 'inherited' (the source carries no
    confidence, and inventing one would fake precision); the evidence is an ingestion record, not a quoted
    sentence. An audit row whose prior verdict differs from the inherited one refuses."""
    audit = {}
    for a in audit_rows or []:
        k = str(a.get("K", a.get("factor", ""))).strip()
        audit[k] = a
    out = []
    for p in prior_rows:
        f = str(p["K"])
        a = audit.get(f)
        if a is None:
            prov, audit_txt, issue = INHERITED, "not sampled by the audit", ""
        elif str(a.get("agree")).strip() == "1":
            prov, audit_txt, issue = AUDIT_AGREE, "the audit agreed", ""
        else:
            prov = AUDIT_DISAGREE
            audit_txt = f"the audit disagreed (audit verdict {a.get('ported', '?')})"
            issue = f"Audit disagreed: inherited {p.get('verdict') or 'no verdict'} vs audit {a.get('ported', '?')}."
        if a is not None and a.get("prior") and p.get("verdict") and a["prior"] != p["verdict"]:
            raise UserFixableError(f"factor {f}: the audit's prior verdict {a['prior']} differs from the inherited "
                                   f"{p['verdict']}")
        if p.get("source") == "default-upheld":
            issue = (issue + " " if issue else "") + (
                "The verdict was NOT read out of the source report: it is the parser's default (annotation upheld, "
                "no material alias change recorded).")
        name = p.get("label") or p.get("alias") or ""
        if not str(name).strip():
            issue = (issue + " " if issue else "") + (
                "No alias was recovered from the inherited source: review must supply a name (or send the factor "
                "to re-adjudication) before it can enter the labels store.")
        corrected = p.get("overturned")
        corr_txt = (f" Corrected during that effort before inheritance: "
                    f"{'yes' if str(corrected).strip() == '1' else 'no'}." if corrected not in (None, "") else "")
        status = f" Status there: {p['status']}." if p.get("status") else ""
        what = "verdict and name" if p.get("verdict") else "name"
        evidence = (f"Ingestion record: {what} inherited from {source}.{status}{corr_txt} Audit status: "
                    f"{audit_txt}.")
        out.append({"K": f, "verdict": p.get("verdict") or "", "label": p.get("label") or p.get("alias") or "",
                    "alias": p.get("alias") or "", "second_best": p.get("second_best") or "",
                    "confidence": INHERITED_CONFIDENCE, "upheld": 1, "class_disagreement": 0, "issue": issue,
                    "evidence": evidence, "current_name": p.get("current_name") or "", "provenance": prov})
    unknown = sorted(set(audit) - {str(p["K"]) for p in prior_rows}, key=S.factor_sort_key)
    if unknown:
        raise UserFixableError(f"the audit names factor(s) {unknown[:8]} that the inherited source does not have")
    return out


def self_check(rows, prior_rows, audit_rows=None):
    """the earlier prior-ingest self-check: errors (exit 4), not asserts (asserts vanish under -O)."""
    def need(cond, msg):
        if not cond:
            raise UserFixableError(f"ingest self-check failed: {msg}")
    audit_rows = audit_rows or []
    need(len(rows) == len(prior_rows), f"expected {len(prior_rows)} rows (the source), got {len(rows)}")
    need({r["K"] for r in rows} == {str(p["K"]) for p in prior_rows}, "factor id set != the source")
    need(all(r["verdict"] in VERDICTS or r["verdict"] == "" for r in rows), "bad verdict class")
    n_dis = sum(1 for r in rows if r["provenance"] == AUDIT_DISAGREE)
    n_agr = sum(1 for r in rows if r["provenance"] == AUDIT_AGREE)
    want_dis = sum(1 for a in audit_rows if str(a.get("agree")).strip() != "1")
    need((n_dis, n_agr) == (want_dis, len(audit_rows) - want_dis),
         f"audit split {n_dis}/{n_agr} != the audit file")
    need(all(r["label"] or "No alias" in r["issue"] for r in rows), "a row without a name lacks the No-alias note")
    need(all(r["confidence"] == INHERITED_CONFIDENCE for r in rows), "confidence must be 'inherited'")
