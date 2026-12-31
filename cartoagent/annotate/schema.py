"""The evidence column schema: one description per column of the evidence tables, and the column documentation the
annotator reads, generated from the header of the file on disk so the prose never describes a layout the file does
not have.

Ported from the earlier analysis code (the single source of truth for the multi-sample evidence bundle, and its
multi-sample rules: scope_of, final_record, validate). In the earlier analysis the bundle's
header was refused when it differed from the schema and the prose was rendered from the schema; here the tables are
written by `cartoagent annotate evidence` (cartoagent.annotate.evidence and its extensions), so the documentation is
rendered from each table's actual header (columns_doc) and every column is looked up in the schema. A column with no
entry is listed as undocumented, never silently described.

Tables documented in <out>.columns.md (write_columns_md):
  <out>.evidence.tsv   one row per label: cartloader's evidence (EVIDENCE_COLUMNS) and one column per cartoagent
                       addition (EXTENSION_COLUMNS: <key>_<item> for a dict value, <key> otherwise)
  <out>.samples.tsv    Multi-sample dataset: one row per label and Sample (SAMPLE_COLUMNS)
  <out>.reference.tsv  with --reference: the single-cell reference projection (REFERENCE_COLUMNS)
  <out>.vetting.tsv    with --vet (VETTING_COLUMNS)

Scope across units (Samples, or the values of a Sample sheet field such as donor or condition), with neutral names:
  none    the label is found in no unit
  unique  found in exactly one unit
  subset  found in two or more units, not all
  shared  found in every unit (two or more)
The earlier analysis used ONE-ORGAN / MULTI-ORGAN / PAN-TUMOR (and shared / subset / unique only for its program catalogs under
the general framing); its tumour subset is dropped: a label is shared only when every unit holds it.

The multi-sample Annotation record (final_record, validate): the verifier-override rule and the record checks of
the earlier analysis code for the multi-sample axes (scope units, scope, conserved program), with the verdict, the kind of
label (unit) and the alias. The earlier analysis's cancer compartments (TUMOR, NORMAL-EPITHELIUM, ...) are not ported.
"""

import logging
import re
from pathlib import Path

log = logging.getLogger("cartoagent")

SCHEMA_REV = 1

# ---------------------------------------------------------------- scope across units

SCOPES = ("none", "unique", "subset", "shared")

SCOPE_TEXT = ("none = found in no unit; unique = found in exactly one unit; subset = found in two or more units but "
              "not all; shared = found in every unit")


def scope_of(present_units, all_units):
    """The scope rule, in one place: 'none' | 'unique' | 'subset' | 'shared'. One unit is never 'shared', even when
    the Dataset has only one unit (as the earlier analysis: one organ is never 'pan')."""
    present = set(present_units)
    if not present:
        return "none"
    if len(present) == 1:
        return "unique"
    if set(all_units) <= present:
        return "shared"
    return "subset"


# ---------------------------------------------------------------- column descriptions

# (name, description). The descriptions are what the annotator reads, verbatim. A name may hold one {placeholder}
# (any text), e.g. share_{sample}; the placeholder's value is named in the rendered line.

EVIDENCE_COLUMNS = [
    ("factor", "label id K within its Layer (a factor of an LDA model, a cluster of a cell or square model)"),
    ("usable", "True when the label has at least --min-markers marker genes and is in the prompt; False labels are "
               "left Unresolved"),
    ("abundance", "cartloader's abundance class from share: trace (< 0.1%), minor (< 0.5%), major"),
    ("share", "the label's share of the total mass of the profile matrix (model matrix or cluster pseudobulk)"),
    ("de_support", "cartloader's DE support class from n_de: weak (<= 30 genes), moderate (<= 150), strong"),
    ("n_de", "number of genes in the DE table for this label"),
    ("distribution", "Multi-sample dataset: cartloader's category of where the label lives across Samples "
                     "(specific = one Sample holds >= 80% of its normalised share; restricted = found in at most two "
                     "tissues; shared = more; absent)"),
    ("found_in", "Multi-sample dataset: Samples holding >= 10% of the label's share normalised across Samples "
                 "(cartloader's found_in)"),
    ("marker_genes", "cartloader's marker genes: top genes by the primary and secondary ranking of the DE table"),
    ("specificity", "per marker gene: exclusive (>= 50% of its frequency is in this label), highest, top3 or shared"),
    ("markers_by_sample", "Multi-sample dataset: top marker genes of the label within each Sample that holds it"),
    ("not_measured", "external models: the label's marker genes that this Dataset does not measure (not on its gene "
                     "panel; they come from the data the profiles were made from). Never put one in a name"),
]

SAMPLES_KEY = "samples"
REFERENCE_KEY = "reference"

# columns of the multi-sample addition (key "samples"), as they appear in the evidence table
SAMPLES_EXT_COLUMNS = [
    ("samples_share_{sample}", "within-Sample share: the label's counts in this Sample over all labelled counts of "
                               "the Sample (from the Sample's per-Sample profile, post or PMTiles pseudobulk)"),
    ("samples_scope", f"scope across units, from found_in: {SCOPE_TEXT}"),
    ("samples_scope_units", "the units (Samples, or Sample sheet values) that hold the label: those of its found_in "
                            "Samples"),
]

REFERENCE_COLUMNS = [
    ("factor", "label id K within its Layer"),
    ("best_type", "the reference cell type whose profile correlates best with the label's (r)"),
    ("r", "Pearson r between log1p(CP10k) profiles over the shared genes, after centring every gene on its mean "
          "over the reference types (genes high everywhere do not dominate)"),
    ("second_type", "the runner-up reference type"),
    ("r2", "Pearson r of the runner-up type"),
    ("margin", "r - r2: how clearly the best type wins"),
    ("mixture", "non-negative least squares of the label's CP10k profile on the type profiles, weights summing to 1: "
                "the top three types with weight >= 0.05, type:weight"),
    ("mixture_top_weight", "the largest mixture weight (one type near 1 = a pure match; spread = a mixture or a "
                           "program shared across types)"),
    ("call", "a type only on clear evidence: best_type when r >= --min-r and margin >= --min-margin (basis "
             "correlation), else the top mixture type when its weight >= --min-weight (basis mixture), else 'no "
             "single-type match'. Absent with --no-call"),
    ("basis", "correlation | mixture | empty: what the call rests on"),
    ("disease_minus_normal", "reference split into '<type> | normal' and '<type> | disease': r(best type | disease) "
                             "- r(best type | normal), a hint (not a test) that the label resembles the "
                             "disease-state cells"),
]

SAMPLE_COLUMNS = [
    ("factor", "label id K within its Layer"),
    ("sample", "Sample key in multi-catalog.yaml"),
    ("unit", "the Sample's unit for the scope (the Sample itself, or its value of the --scope-unit field)"),
    ("counts", "counts of the label in this Sample (sum over genes of the Sample's per-Sample profile)"),
    ("share", "within-Sample share: counts over all labelled counts of the Sample"),
    ("dist_frac", "share normalised across Samples (each Sample's share over the sum of shares): sample-size free"),
    ("found_in", "True when dist_frac >= 0.1 (cartloader's found_in rule)"),
    ("source", "the per-Sample profile read: post (the Catalog's per-Sample pseudobulk) or pmtiles (the Layer's "
               "PMTiles pseudobulk)"),
]

VETTING_COLUMNS = [
    ("factor", "label id K within its Layer"),
    ("mass_frac", "the factor's share of the model's total mass"),
    ("eff_genes", "effective number of genes, exp(entropy of P(gene|factor))"),
    ("empty_slot", "True when eff_genes is at least --empty-slot-frac of the genes in the matrix (near-uniform)"),
    ("model_territory_top20", "the 20 genes with the highest P(gene|factor), gene:per-10k (the model's view)"),
    ("xk_{model}_match", "the factor of that other model with the best cosine"),
    ("xk_{model}_second", "the runner-up cosine against that other model"),
    ("xk_{model}", "best cosine of sqrt P(gene|factor) against the factors of that other model"),
    ("xk_min", "the lowest best cosine over the other models: a cross-model stability proxy, not refit recovery"),
    ("xk_band", "stable | marginal | low against the descriptive --xk-bands; never a gate"),
    ("conc_top1", "share of the factor's hexagon posterior mass in its top 1% of hexagons (high = compact)"),
    ("neighbours", "hotspot neighbours on the hexagon posteriors: factor xenrichment (cited by n)"),
    ("cited_by", "how many factors list this one among their hotspot neighbours (the attractor baseline)"),
    ("focus_enrich", "mean posterior in the focus hexagons over the mean elsewhere"),
    ("focus_neighbours", "hotspot neighbours within the focus"),
    ("focus_cited_by", "attractor baseline within the focus"),
    ("class_shares", "share of the factor's hexagon mass in each class of the partition"),
    ("unassigned", "share of the factor's hexagon mass in no class"),
]

# columns that cartoagent's additions give the evidence table: <key>_<item> of a dict value, <key> otherwise
EXTENSION_COLUMNS = [
    ("roi_{group}", "share of the label's mass inside the named ROI group and its enrichment over the group's share "
                    "of molecules"),
    ("cell_context_{layer}", "where the label's molecules sit: the top labels of that context Layer, shown by "
                             "their top marker genes"),
    ("neighbours_self", "share of the label's neighbourhood mass that is the label itself"),
    ("neighbours_squares", "labels most present in the squares around the label, with their enrichment"),
    ("neighbours_hotspots", "labels enriched in the label's hotspots, with how many labels cite each"),
    ("neighbours_cited_by", "how many labels list this one among their hotspot neighbours (attractor baseline)"),
    ("decoded_markers", "genes punkst de-chisq finds enriched in the label's per-molecule decode that are not "
                        "already among its marker genes"),
    ("vetting_mass", "the factor's share of the model's total mass"),
    ("vetting_eff_genes", "effective number of genes, with an empty-slot flag"),
    ("vetting_territory", "the 20 genes with the highest P(gene|factor), per 10,000"),
    ("vetting_xk", "best cosine against each other factor model, with the matching factor and the runner-up"),
    ("vetting_xk_min", "the lowest best cosine and its descriptive band"),
    ("vetting_hexagons", "why the hexagon columns were not measured"),
    ("vetting_conc_top1", "share of the factor's hexagon posterior mass in its top 1% of hexagons"),
    ("vetting_neighbours", "hotspot neighbours on the hexagon posteriors"),
    ("vetting_cited_by", "attractor baseline: how many factors cite this one"),
    ("vetting_focus", "enrichment in the focus region"),
    ("vetting_focus_neighbours", "hotspot neighbours within the focus"),
    ("vetting_class_shares", "share of the factor's hexagon mass in each class of the partition"),
] + SAMPLES_EXT_COLUMNS + [(f"{REFERENCE_KEY}_{c}", d) for c, d in REFERENCE_COLUMNS if c != "factor"]

TABLES = {
    "evidence": EVIDENCE_COLUMNS + EXTENSION_COLUMNS,
    "samples": SAMPLE_COLUMNS,
    "reference": REFERENCE_COLUMNS,
    "vetting": VETTING_COLUMNS,
}

UNDOCUMENTED = "undocumented: no entry in cartoagent.annotate.schema (read it with care and report it)"


def _pattern(name):
    """(regex, placeholder) of a column name with at most one {placeholder}."""
    m = re.search(r"\{(\w+)\}", name)
    if not m:
        return re.compile(re.escape(name) + r"\Z"), None
    rx = re.escape(name[:m.start()]) + r"(?P<v>.+)" + re.escape(name[m.end():]) + r"\Z"
    return re.compile(rx), m.group(1)


def describe(column, cols):
    """(description, placeholder note) of one column: an exact name first, then the first matching pattern, in the
    schema's order; (None, None) when no entry fits."""
    for name, desc in cols:
        if name == column:
            return desc, None
    for name, desc in cols:
        rx, ph = _pattern(name)
        if ph is None:
            continue
        m = rx.match(column)
        if m:
            return desc, f"{ph} {m.group('v')}"
    return None, None


def header(cols):
    """The fixed column names of a schema (patterns kept as written)."""
    return [c for c, _ in cols]


def column_doc(columns, cols, path=None):
    """[(column, description)] for the given header, in its order: what the file holds, never what the schema
    expects. Undocumented columns get UNDOCUMENTED."""
    out = []
    for c in columns:
        desc, ph = describe(c, cols)
        if desc is None:
            out.append((c, UNDOCUMENTED))
            continue
        out.append((c, f"{desc} ({ph})" if ph else desc))
    return out


def undocumented(columns, cols):
    return [c for c in columns if describe(c, cols)[0] is None]


def render(path, columns, cols):
    """Numbered column list of one table (1-based, as `cut -f` counts)."""
    lines = [f"`{path}` (TSV with a header line; {len(columns)} columns)", ""]
    for i, (c, d) in enumerate(column_doc(columns, cols), 1):
        lines.append(f"{i}. `{c}`: {d}")
    return "\n".join(lines)


def _header_of(path):
    from cartoagent.tsv import read_header
    return read_header(path)


def write_columns_md(out, tables=None):
    """<out>.columns.md: the columns of every evidence table written under the prefix `out` (evidence, samples,
    reference, vetting; those that exist), rendered from each file's own header line. Returns (path, {table:
    [undocumented columns]})."""
    tables = tables or list(TABLES)
    parts = [f"# Evidence columns: {Path(str(out)).name}", "",
             "Generated by cartoagent from the header line of each file, so it lists exactly the columns on disk. "
             f"Scope across units: {SCOPE_TEXT}.", ""]
    missing = {}
    for t in tables:
        p = Path(f"{out}.{t}.tsv")
        if not p.is_file():
            continue
        cols = _header_of(p)
        und = undocumented(cols, TABLES[t])
        if und:
            missing[t] = und
            log.warning("%s: column(s) with no description in cartoagent.annotate.schema: %s", p.name,
                        ", ".join(und))
        parts += [f"## {t}", "", render(p.name, cols, TABLES[t]), ""]
    path = Path(f"{out}.columns.md")
    path.write_text("\n".join(parts).rstrip("\n") + "\n", encoding="utf-8")
    return path, missing


# ---------------------------------------------------------------- the multi-sample Annotation record

# The verify rubric's Verdicts (in display order) and units: the one source; annotate/verify.py imports them.
VERDICTS = ("RELIABLE-PROGRAM", "REAL-BUT-UNSTABLE", "UNCERTAIN", "NOISE")
UNITS = ("CELL-IDENTITY", "CELL-STATE-PROGRAM", "TISSUE-NICHE", "TECHNICAL")
ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+\-]{1,47}$")

FIELDS = [  # (annotator key, verifier key)
    ("verdict", "corrected_verdict"), ("unit", "corrected_unit"),
    ("scope_units", "corrected_scope_units"), ("scope", "corrected_scope"),
    ("conserved_program", "corrected_conserved_program"),
    ("proposed_alias", "corrected_alias"), ("second_best_alias", "corrected_second_best"),
]


def final_record(a, v):
    """The verifier-override rule in one place: upheld -> the annotator's values; overturned -> the verifier's
    value per field, falling back to the annotator's only when the verifier omitted the key (an explicit ""
    second-best or [] unit list is a correction, not an omission). An empty alias is never valid, so a blank
    corrected_alias also falls back."""
    out = {}
    for ak, vk in FIELDS:
        if v.get("upheld") or vk not in v:
            out[ak] = a.get(ak, "" if ak == "second_best_alias" else None)
        else:
            out[ak] = v[vk]
    if not out["proposed_alias"]:
        out["proposed_alias"] = a.get("proposed_alias")
    return out


def validate(f, rec, units):
    """Problems of one final record (empty list = valid): allowed verdict / unit / scope, scope_units drawn from
    `units`, scope consistent with scope_units (scope_of), conserved_program a boolean that needs two or more
    units, and the alias format (no 'Unknown...')."""
    probs = []
    for key, allowed in (("verdict", VERDICTS), ("unit", UNITS), ("scope", SCOPES)):
        if rec.get(key) not in allowed:
            probs.append(f"{key} {rec.get(key)!r} not in {list(allowed)}")
    su = rec.get("scope_units")
    if not isinstance(su, list) or any(u not in units for u in su):
        probs.append(f"scope_units {su!r} must be a list drawn from {list(units)}")
    elif rec.get("scope") in SCOPES and scope_of(su, units) != rec["scope"]:
        probs.append(f"scope {rec['scope']} inconsistent with scope_units {su} (rule gives {scope_of(su, units)})")
    cp = rec.get("conserved_program")
    if type(cp) is not bool:
        probs.append("conserved_program must be a JSON boolean")
    elif cp and isinstance(su, list) and len(set(su)) < 2:
        probs.append("conserved_program=true needs >= 2 units")
    al = rec.get("proposed_alias") or ""
    if not ALIAS_RE.match(al) or al.lower().startswith("unknown"):
        probs.append(f"alias {al!r} violates the alias format (letters, digits, + and -, 2-48 characters, not "
                     "Unknown...)")
    return [f"F{f}: {x}" for x in probs]


# ---------------------------------------------------------------- the multi-sample addition (evidence key "samples")

NOTE_SAMPLES = (
    "- cartoagent.samples: where the label lives across the {n} Samples ({source}). share_<sample> = the label's "
    "counts in that Sample over all labelled counts of the Sample (within-Sample share; compare Samples with it, not "
    "with raw counts). scope = across {n_units} unit(s) ({unit_desc}), from the found_in Samples: {scope_text}. "
    "scope_units = the units that hold it. A unit can hold a label that is not distinctive there: read the shares "
    "and markers_by_sample before calling it unit-specific.")


def scope_plan(ds, options):
    """{unit_field, units {sample: unit}, sheet} of the multi-sample addition, resolved before any input is read
    (a missing Sample sheet field exits 3 or 4 here). None when the addition is off or the Dataset has one
    Sample."""
    options = options or {}
    field = options.get("scope_unit")
    off = next((f"--{k.replace('_', '-')}" for k in ("no_sample_shares", "no_extensions", "single_sample")
                if options.get(k)), None)
    if off is None and (not getattr(ds, "is_multi_sample", False) or len(getattr(ds, "samples", []) or []) < 2):
        off = "a Dataset with one Sample"
    if off:
        if field:
            log.warning("--scope-unit %s is ignored: the per-Sample shares and the scope are off (%s)", field, off)
        return None
    if not field:
        return {"unit_field": None, "units": {s: s for s in ds.samples}, "sheet": None}
    from cartoagent.dataset import sample_groups
    groups = sample_groups(ds, field, sheet=options.get("sample_sheet"))
    return {"unit_field": field, "units": {s: str(groups[s]) for s in ds.samples if s in groups},
            "sheet": options.get("sample_sheet")}


def sample_shares(totals, found_in, units, sources=None):
    """(long rows, per-label values) from `totals` (label x Sample counts, the bundle's sample_totals), `found_in`
    {label: [Samples]} (cartloader's found_in) and `units` {Sample: unit}.

    share = counts / the Sample's labelled counts; dist_frac = share / the sum of the label's shares over Samples;
    scope = scope_of(units of the found_in Samples, every unit)."""
    import numpy as np
    import pandas as pd
    t = totals.astype(float)
    t.index = [str(i) for i in t.index]
    col = t.sum(axis=0).replace(0, np.nan)
    share = t.div(col, axis=1).fillna(0.0)
    dist = share.div(share.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    samples = [str(s) for s in t.columns]
    unit_list = list(dict.fromkeys(units.get(s, s) for s in samples))
    rows, vals = [], {}
    for f in t.index:
        fin = set(found_in.get(f, []))
        present = [u for u in unit_list if any(units.get(s, s) == u for s in fin)]
        v = {f"share_{s}": float(f"{float(share.at[f, s]):.4g}") for s in samples}
        v["scope"] = scope_of(present, unit_list)
        v["scope_units"] = present
        vals[f] = v
        for s in samples:
            rows.append({"factor": f, "sample": s, "unit": units.get(s, s), "counts": round(float(t.at[f, s]), 3),
                         "share": round(float(share.at[f, s]), 6), "dist_frac": round(float(dist.at[f, s]), 6),
                         "found_in": s in fin, "source": (sources or {}).get(s, "")})
    return pd.DataFrame(rows, columns=header(SAMPLE_COLUMNS)), vals


def ext_samples(ctx):
    """evidence extension (key "samples"): per-Sample shares and the scope of every label of a Multi-sample
    dataset, plus <out>.samples.tsv. None for a single Sample or with --no-sample-shares."""
    o = ctx.options or {}
    totals = getattr(ctx.bundle, "sample_totals", None)
    if not ctx.samples or totals is None or o.get("no_sample_shares"):
        return None
    plan = o.get("_scope_plan") or scope_plan(ctx.ds, o)
    if plan is None:
        return None
    names = [s["name"] for s in ctx.samples]
    units = {s: plan["units"].get(s, s) for s in names}
    found = {p["factor"]: p["evidence"].get("found_in_samples", []) for p in ctx.bundle.profiles}
    srcs = {s: v.get("source", "") for s, v in (ctx.evi.get("sources", {}).get("samples") or {}).items()}
    table, vals = sample_shares(totals.reindex(columns=names, fill_value=0.0), found, units, srcs)
    from cartoagent.tsv import write_tsv
    path = Path(f"{ctx.out}.samples.tsv")
    write_tsv(table, path)
    unit_list = list(dict.fromkeys(units[s] for s in names))
    counts = {k: sum(1 for v in vals.values() if v["scope"] == k) for k in SCOPES}
    ctx.evi["sample_shares"] = {"unit_field": plan["unit_field"], "units": units, "sheet": plan["sheet"],
                                "scopes": counts, "outputs": [str(path)]}
    unit_desc = ("each Sample is one unit" if not plan["unit_field"] else
                 f"Sample sheet field {plan['unit_field']}: " + "; ".join(f"{s} = {units[s]}" for s in names))
    kinds = sorted(set(srcs.values())) or ["per-Sample profiles"]
    note = NOTE_SAMPLES.format(n=len(names), source="from " + " and ".join(
        {"post": "each Sample's published pseudobulk (post)", "pmtiles": "each Sample's PMTiles pseudobulk"}.get(k, k)
        for k in kinds), n_units=len(unit_list), unit_desc=unit_desc, scope_text=SCOPE_TEXT)
    return SAMPLES_KEY, note, vals
