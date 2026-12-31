"""The local HTML report of `cartoagent annotate apply`: one self-contained page (assets/annotations.html) with the
factor table, a dot plot of marker and key genes by factor, the validation issues and how the run was made.

Self-contained: no external URLs (no fonts, scripts or images fetched); the data sit in a
<script type="application/json"> block with every '<', '>' and '&' written as a JSON \\u escape, so no text of the
annotations can close the block. Paths: the model matrix behind the dot plot is recorded as a Catalog reference
({catalog, dataset_id, sample, model, key}), re-fetched through the Dataset cache when the report is rebuilt, never
as an absolute cache path; local files are recorded relative to the report's folder.

Ported from the earlier analysis code (report_matrix, dotplot_data, render_report, REPORT_HTML); see PROVENANCE.tsv.
"""

import html as _html
import json
import logging
import os
import re
from pathlib import Path

import numpy as np

from cartoagent.annotate import scheme as S
from cartoagent.errors import CartoagentError

log = logging.getLogger("cartoagent")

TEMPLATE = Path(__file__).resolve().parent / "assets" / "annotations.html"
_JSON_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", " ": "\\u2028", " ": "\\u2029"}


# ---------------------------------------------------------------- sources as references

def catalog_ref(evi, key, sample=None):
    """A Catalog reference to one of the model's published tables (key: model | de | post)."""
    return {"catalog": evi.get("catalog"), "dataset_id": evi.get("dataset_id"),
            "sample": sample or evi.get("sample"), "model": evi.get("model"), "key": key}


def _runbook_root(base):
    """The Runbook folder (the nearest folder with runbook.yaml) holding `base`, or None."""
    b = Path(base).resolve()
    for d in (b, *b.parents):
        if (d / "runbook.yaml").is_file():
            return d
    return None


def _local(p, base):
    """A local file path without machine-specific parts: relative to `base` (the report's folder) when the file is
    inside the Runbook holding `base` or at most two folders up; else '~/...' under the home folder; else the
    path relativized against the Runbook folder (tools.relativize), which leaves only paths outside both."""
    from cartoagent import tools
    try:
        rp, rb = Path(p).resolve(), Path(base).resolve()
        rel = os.path.relpath(rp, rb)
    except ValueError:            # another drive (Windows)
        return str(p)
    root = _runbook_root(rb)
    if (root is not None and (rp == root or root in rp.parents)) or \
            not rel.startswith(".." + os.sep + ".." + os.sep + ".."):
        return rel
    home = Path.home().resolve()
    if home in rp.parents:
        return "~/" + rp.relative_to(home).as_posix()
    return tools.relativize(str(p), root) if root is not None else str(p)


def _source_file(p, base=None):
    """The file a path under evi["sources"] names, or None. Evidence written in a notebook step has no folder of
    this machine: a cache file is `<cache>/...` (tools.unmask_machine_path) and a file of the Runbook is relative
    to the Runbook, so `p` is tried as it is, against `base` and against the Runbook holding `base`."""
    from cartoagent import tools
    if not p:
        return None
    real = tools.unmask_machine_path(p)
    cands = [Path(real)]
    if base and not Path(real).is_absolute():
        root = _runbook_root(base)
        cands += [Path(base) / real] + ([root / real] if root is not None else [])
    return next((c for c in cands if c.is_file()), None)


def _masked(p):
    from cartoagent import tools
    return isinstance(p, str) and tools.unmask_machine_path(p) != p


def _local_source(p, base):
    """_local for a path of evi["sources"]: a masked path (`<cache>/...`) stays as written, and a path relative
    to the Runbook is first found (_source_file)."""
    if _masked(p):
        return p
    return _local(_source_file(p, base) or p, base)


def _is_path(v, key=None):
    """True when a sources value names a file. The model and per-Sample paths are always files; 'de' may be a
    note ('computed from the factor model (compute_de)'), so it is a file only when it looks like one. Spaces are
    allowed in paths."""
    if not isinstance(v, str) or not v.strip():
        return False
    if key == "de":
        return "/" in v or os.sep in v or v.endswith((".tsv", ".tsv.gz", ".gz", ".json", ".parquet"))
    return True


def source_refs(evi, base):
    """evi["sources"] with the Catalog's tables as Catalog references and local files relative to `base`.
    The model and DE are the Catalog's own tables unless the evidence was computed from a PMTiles pseudobulk
    (evidence_source set: then <out>.profiles.tsv, a local file)."""
    src = dict(evi.get("sources") or {})
    published = not src.get("evidence_source") and evi.get("catalog")
    for key in ("model", "de"):
        v = src.get(key)
        if _is_path(v, key):
            src[key] = catalog_ref(evi, key) if published else _local_source(v, base)
    samples = {}
    for s, rec in (src.get("samples") or {}).items():
        rec = dict(rec) if isinstance(rec, dict) else {"what": rec}
        if rec.get("source") == "post" and evi.get("catalog"):
            rec["path"] = catalog_ref(evi, "post", sample=s)
        elif _is_path(rec.get("path"), "path"):
            rec["path"] = _local_source(rec["path"], base)
        samples[s] = rec
    if samples:
        src["samples"] = samples
    return src


# ---------------------------------------------------------------- dot plot

def report_matrix(evi, base=None):
    """The gene x factor matrix behind the evidence, or None: the recorded local file when it is still there, else
    the Catalog's model table re-fetched through the Dataset cache (open_dataset(catalog, sample).table_path)."""
    p = (evi.get("sources") or {}).get("model")
    found = _source_file(p, base)
    if found is not None:
        return S.read_gene_by_factor(found)
    src = evi.get("sources") or {}
    if not src.get("evidence_source") and evi.get("catalog") and evi.get("model"):
        try:
            from cartoagent.dataset import open_dataset
            ds = open_dataset(evi["catalog"], sample=evi.get("sample"))
            q = ds.table_path(evi["model"], "model")
            if q is not None and Path(q).exists():
                log.info("report: model matrix re-fetched from the Catalog (%s %s)", evi["catalog"], evi["model"])
                return S.read_gene_by_factor(q)
        except (CartoagentError, OSError, ValueError) as e:
            log.warning("report: cannot re-fetch the model matrix of %s from %s: %s", evi.get("model"),
                        evi.get("catalog"), e)
    log.warning("model matrix %s not found; the report has no dot plot", p)
    return None


def dotplot_data(evi, t, raw, matrix=None, base=None):
    """cartloader's dot-plot genes (marker + key + alternative + candidate genes, on the panel) x factors:
    size = the factor's share of the gene's per-factor frequency (as marker_specificity), colour = log2 odds-ratio
    fold change against all other factors (scheme.de_stats, as the bulk DE)."""
    matrix = report_matrix(evi, base) if matrix is None else matrix
    if matrix is None:
        return {"genes": [], "factors": [], "share": [], "lfc": []}
    wanted = []
    for p in evi["profiles"]:
        a = raw.get(p["factor"]) or {}
        wanted += p["marker_genes"] + list(a.get("key_genes", [])) + \
            [g for x in a.get("alternatives", []) for g in x.get("genes", [])]
    wanted += [g for c in evi.get("candidates") or [] for g in c.get("canonical_markers", [])]
    genes = [g for g in dict.fromkeys(wanted) if g in matrix.index]
    factors = [p["factor"] for p in evi["profiles"] if p["factor"] in matrix.columns]
    m = matrix[factors]
    _, fc, _ = S.de_stats(m.to_numpy(dtype=float))
    idx = m.index.get_indexer(genes)
    freq = m / m.sum(axis=0).replace(0, np.nan)
    share = freq.div(freq.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        lfc = np.nan_to_num(np.log2(fc[idx]), nan=0.0, posinf=10.0, neginf=-10.0)
    return {"genes": genes, "factors": factors, "share": np.round(share.to_numpy()[idx].T, 4).tolist(),
            "lfc": np.round(lfc.T, 2).tolist()}


# ---------------------------------------------------------------- page

def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    return str(o)


def script_json(obj):
    """JSON for a <script type="application/json"> block: '<', '>', '&' (and U+2028/9) as \\u escapes, so the
    text can never close the block or open a comment. json.loads gives obj back."""
    from cartoagent.tools import json_safe
    text = json.dumps(json_safe(obj), ensure_ascii=False, default=_json_default, allow_nan=False)
    return re.sub("[<>&  ]", lambda m: _JSON_ESCAPES[m.group(0)], text)


def render_report(evi, t, issues, summaries, meta, raw, matrix=None, base=None):
    """The report HTML (a string). meta: {title, dataset, sample, layer, n_labels, family, mode, organism,
    tissue_summary, annotator, date, names_out, run}."""
    payload = {
        "meta": meta, "summaries": summaries,
        "rows": json.loads(t.to_json(orient="records")),
        "issues": [{"factor": f, "severity": s, "message": m} for f, s, m in issues],
        "dot": dotplot_data(evi, t, raw, matrix=matrix, base=base),
        "evidence": {p["factor"]: {"ext": (evi.get("ext") or {}).get(p["factor"], {}),
                                   "spec": p["evidence"].get("marker_specificity", {}),
                                   "by_sample": p["evidence"].get("markers_by_sample", {}),
                                   "found_in": p["evidence"].get("found_in_samples", [])}
                     for p in evi["profiles"]},
    }
    values = {"__TITLE__": _html.escape(str(meta.get("title") or "Factor annotation")),
              "__DATA__": script_json(payload)}
    return re.sub("__TITLE__|__DATA__", lambda m: values[m.group(0)], TEMPLATE.read_text(encoding="utf-8"))
