"""The evidence of every label of one Layer, read from its Catalog, and the agent-mode prompts built from it.

This module sits on top of cartoagent.annotate.scheme (cartloader's joint.v2 scheme, verbatim). It finds the inputs
cartloader would read for a Layer, hands them to scheme.build_profiles, and writes the prompts with
scheme.build_request. Ported from miniagent/annotate.py (sections "model family, sources of evidence" and
"evidence"); the source of every input is a Catalog key instead of a local registry.

Profiles by model family (dataset.model_family):
  lda       t{w}-f{n}: the model matrix (`model`) and the published bulk DE (`de`, `shared_de` in a Multi-sample
            dataset), read unfiltered: cartloader's own inputs. compute_de(model) when no DE is published.
  cell      clusters of segmented cells ('<cell>' and '<cell>-cell' give identical evidence): the cluster pseudobulk
  square    (`post`; `shared_post` in a Multi-sample dataset) and its DE. A clustering made per Sample (every
            square model, and a cell model without `shared_post`) is never pooled across Samples: the same id
            means different clusters in different Samples (pool_samples).
  external  the Catalog's model and DE when published; otherwise the PMTiles pseudobulk of the Layer (summed over
            the Samples of a Multi-sample dataset) with scheme.compute_de; the molecule count is logged.

Multi-sample distribution, found_in and markers_by_sample come from per-Sample profiles: the Sample's published
pixel pseudobulk `post` (cartloader's own input; for a cell model the Sample's cluster pseudobulk), or the
molecule pseudobulk of the Layer in each Sample (commands.markers.pseudobulk): 'pmtiles' from the Catalog's genes
PMTiles, 'fic' from a local Run directory's FICTURE2 output (the single-molecule `.bin`; docs/adr/0010). 'auto' is
pixel when every Sample publishes `post`, else fic when every Sample has the fic Route, else pmtiles. The source
is recorded per Sample, and the kinds are never mixed within one statistic. A Layer without published profiles
uses the same molecule pseudobulk, on the Route --source picks (auto: fic when available). Ported in part from
miniagent annotate.py sample_matrix (the 'bin' source, here 'fic').

cartoagent's additions to a prompt (agent mode) are fenced as scheme.build_request's `ext`: one block under
scheme.EXT_HEADING after cartloader's evidence notes, one trailing scheme.EXT_KEY key per factor line, and a
trailer under scheme.EXT_RULES_HEADING after cartloader's last line. Here the block holds the family note, the
Layer and its sources, and the gene panel; other modules add their own blocks through EXTENSIONS (callables
returning (key, text_block, per_factor_values)) and their own instructions through AGENT_RULES.
extensions=False writes exactly cartloader's prompt text (scheme.prompt_text of build_request(..., ext=None)).
"""

import datetime as dt
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cartoagent import paths, tools
from cartoagent.annotate import scheme as S
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

SCHEMA_VERSION = 2             # evidence JSON layout (annotate apply refuses older files)
MAX_PANEL_LIST = 1000          # list the gene panel in the additions when it has at most this many genes
SAMPLE_SOURCES = ("auto", "pixel", "pmtiles", "fic")
MOLECULE_KINDS = ("pmtiles", "fic")   # per-Sample profiles summed from molecules (markers.pseudobulk Routes)
ORGANISMS = ("human", "mouse")
APPLY_COMMAND = "cartoagent annotate apply"

# Extension hook: callables fn(ctx) -> None | (key, text_block, per_factor_values), run in order in agent mode.
#   ctx: SimpleNamespace(ds, layer, family, out, options (dict of the command's options), bundle (scheme
#        namespace: profiles, tissues, genes, matrix, sample_totals, de), factors (ids), samples, sample_matrices,
#        evi (the evidence dict so far), open_sample (callable sample -> Dataset)).
#   key: the name under the trailing "cartoagent" key of each factor line, e.g. "roi".
#   text_block: "- cartoagent.<key>: ..." lines explaining the values (appended under EXT_HEADING), or "".
#   per_factor_values: {factor id: JSON-able value}; factors without a value get nothing.
# An extension returns None when its options are off.
EXTENSIONS = []
# Extra numbered instructions for the agent (text, e.g. "14. ..."), written under EXT_RULES_HEADING before the
# output instruction, in agent mode only.
AGENT_RULES = []


def register_extension(fn):
    """Add fn to EXTENSIONS (once); usable as a decorator."""
    if fn not in EXTENSIONS:
        EXTENSIONS.append(fn)
    return fn


# =====================================================================================================
# model family, sources of evidence
# =====================================================================================================

FAMILY_NOTES = {
    "lda": ("- family: {model} is a pixel-level LDA model{shape} learned without cell segmentation and decoded "
            "per molecule. Its factors are transcriptional programs: a factor may coincide "
            "with a cell type, but it can also be a subcellular, cell-state or disease program. Name a cell type only "
            "when the markers clearly mark one cell type; otherwise name the program or state."),
    "cell": ("- family: {model} labels are Leiden clusters of segmented cells, i.e. cell types; their profiles are "
             "the clusters' pseudobulk. Read \"factor\" as \"cluster\". Mixed clusters are common (spill-over from "
             "neighbouring cells, doublets, a whole compartment in one cluster): say so in the label rather than "
             "picking one type."),
    "square": ("- family: {model} labels are clusters of fixed-size square bins (e.g. SpaceRanger 16 or 8 µm squares), "
               "i.e. cell types; their profiles are the clusters' pseudobulk. Read \"factor\" as \"cluster\". A square "
               "often spans parts of several cells, so clusters that mix neighbouring cell types are expected: say so "
               "in the label rather than picking one type."),
    "external": ("- family: {model} is an external model (for example single-cell clusters or another dataset's "
                 "profiles projected onto these data). Its labels can be cell types or programs depending on how it "
                 "was made: check the source, and ask the user when it is unclear. Read each label with that in mind."),
}


def layer_family(ds, ly):
    """'lda' | 'cell' | 'square' | 'external' of a resolved Layer (a '-cell' Layer has its model's family)."""
    from cartoagent.dataset import model_family
    try:
        return ds.family(ly.id)
    except UserFixableError:
        return model_family(ly.model or ly.id)


def not_measured(ds, family, bundle):
    """Marker genes of an external model that the Dataset does not measure, or {}.

    The profiles of an external model (single-cell clusters, another dataset's profiles projected onto these
    data) can hold genes that are not on this Dataset's gene panel: the gene describes the data the profiles
    came from, not this tissue. Returns {"n_model_genes", "n_not_measured", "factors": {factor: [genes]}} with
    the marker genes (marker_genes and markers_by_sample) of each label that are not in the Dataset's gene list
    (`Dataset.genes()`, the Catalog's gene counts). {} for the other families, whose profiles are made from this
    Dataset's own molecules, when the Dataset gives no gene list, and when every gene is measured."""
    if family != "external":
        return {}
    try:
        measured = {str(g) for g in ds.genes()["gene"]}
    except Exception as e:   # noqa: BLE001  no gene list at hand: nothing is marked
        log.debug("genes of the Dataset: %s", e)
        return {}
    absent = {str(g) for g in bundle.genes} - measured
    if not measured or not absent:
        return {}
    factors = {}
    for p in bundle.profiles:
        shown = list(p["marker_genes"]) + [g for gs in (p.get("evidence") or {}).get("markers_by_sample", {}).values()
                                           for g in gs]
        miss = [g for g in dict.fromkeys(map(str, shown)) if g in absent]
        if miss:
            factors[str(p["factor"])] = miss
    return {"n_model_genes": len(bundle.genes), "n_not_measured": len(absent), "factors": factors}


def default_mode(family):
    """Annotation mode by family (dataset.MODEL_FAMILIES): cell and square clusters -> cell_type; t{w}-f{n} and
    external models -> either."""
    from cartoagent.dataset import MODEL_FAMILIES
    return MODEL_FAMILIES.get(family, MODEL_FAMILIES["external"])["default_mode"]


def layer_description(ly, family):
    if family == "cell":
        if ly.kind == "cell":
            return ("Leiden clusters of segmented cells (cell types); every molecule of a cell carries its cell's "
                    "cluster, molecules outside cells are unlabelled")
        return "Leiden clusters of segmented cells (cell types), their cluster profiles decoded per pixel"
    if family == "square":
        return ("clusters of fixed-size square bins (cell types, mixtures at bin boundaries); every molecule "
                "carries its square's cluster")
    if family == "lda":
        return "transcriptional programs of a pixel-level LDA model, learned without segmentation, decoded per molecule"
    return "labels of an external model (cell types or programs, depending on the source) decoded per molecule"


def _safe_path(fn, *a, **kw):
    try:
        p = fn(*a, **kw)
    except UserFixableError as e:
        log.debug("%s", e)
        return None
    return p if p is not None and Path(p).exists() else None


def profile_sources(ds, ly):
    """(model matrix path, DE path) cartloader reads for a Layer, each a local (cached) path or None: the model's
    profiles and its published bulk DE (cell and square models: the cluster pseudobulk and its DE; shared_* in a
    Multi-sample dataset)."""
    if not ly.model:
        return None, None
    return _safe_path(ds.table_path, ly.model, "model"), _safe_path(ds.table_path, ly.model, "de")


def has_shared_profile(ds, ly, family):
    """True when the Layer's labels mean the same thing in every Sample of a Multi-sample dataset: always for lda
    and external models; for a cell model only when the Catalog publishes a joint cluster pseudobulk
    (`shared_post`); never for square models (clustered per Sample)."""
    if family == "square":
        return False
    if family != "cell":
        return True
    try:
        cat = ds.entry(ly.model)["cat"] or {}
    except UserFixableError:
        return False
    return bool(cat.get("shared_post"))


def pool_samples(ds, layer_id, family, mpath, single_sample=False):
    """(multi, note): whether the evidence pools the Samples of a Multi-sample dataset. Square clusterings (and
    cell models without a shared multi-sample profile, mpath None) are made per Sample: the same id means
    different clusters in different Samples, so they are never pooled (note says why)."""
    multi = (not single_sample) and ds.is_multi_sample and len(ds.samples) > 1
    if multi and (family == "square" or (family == "cell" and mpath is None)):
        note = (f"{layer_id}: cluster ids are per sample (no shared multi-sample profile); evidence uses "
                f"sample {ds.sample} only (no multi-sample distribution or per-sample markers)")
        log.warning("%s", note)
        return False, note
    return multi, None


def write_matrix(pb, path):
    """gene x factor TSV at full precision (read back with scheme.read_gene_by_factor, as cartloader would)."""
    out = pb.copy()
    out.columns = [str(c) for c in out.columns]
    out.index.name = "gene"
    out.reset_index().to_csv(path, sep="\t", index=False)
    return Path(path)


def pmtiles_pseudobulk(ds, ly_id, refresh=False, source="pmtiles"):
    """gene x K pseudobulk of a Layer over the whole Sample from its molecules (commands.markers.pseudobulk; logs the
    molecule count; empty in a dry run). source: 'pmtiles' the Catalog's genes PMTiles, 'fic' a Run directory's
    FICTURE2 output, 'auto' fic when available (molecules.choose_source); attrs['route'] is the Route taken."""
    from cartoagent import layers as laymod
    from cartoagent.commands import markers as mk
    ly = laymod.resolve(ds, ly_id)
    if getattr(ds, "remote", False) and source == "pmtiles" and not tools.is_dry_run():
        log.warning("%s/%s %s: extracting the whole Sample's molecules from the genes PMTiles (a remote archive, "
                    "often 1-2 GB; cached afterwards). --dry-run shows the commands first", ds.name, ds.sample, ly.id)
    pb = mk.pseudobulk(ds, ly, None, refresh=refresh, source=source)
    n = int(ly.n_labels)
    out = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0)
    out.attrs.update(pb.attrs)
    return out


def published_sample_profile(ds_s, model, family):
    """Path of a Sample's published per-Sample profile (`post`: the pixel pseudobulk of a factor model, the
    Sample's cluster pseudobulk of a cell model), or None. A `post` that is the shared one is not per-Sample."""
    p = _safe_path(ds_s.pixel_pseudobulk, model)
    if p is None:
        return None
    if family in ("cell", "square"):
        shared = _safe_path(ds_s.table_path, model, "model")
        if shared is not None and Path(shared).resolve() == Path(p).resolve() and has_shared_profile(
                ds_s, SimpleNamespace(model=model), family):
            return None
    return p


def sample_matrix(ds_s, ly_id, model, family, kind, out, pmtiles_cache=None, refresh=False):
    """(gene x factor matrix with str columns, source record) of one Sample: kind 'pixel' reads the published
    `post`, kind 'pmtiles' the PMTiles pseudobulk of the Layer (written to <out>.sample.<sample>.pseudobulk.tsv)."""
    if kind == "pixel":
        p = published_sample_profile(ds_s, model, family)
        if p is None:
            raise UserFixableError(f"{ds_s.name}/{ds_s.sample}: no published per-Sample pseudobulk (post) for "
                                   f"{ly_id}; use --sample-source pmtiles")
        what = "cluster pseudobulk (post)" if family in ("cell", "square") else "pixel pseudobulk (post)"
        return S.read_gene_by_factor(p), {"source": "post", "what": what, "path": str(p)}
    pb = (pmtiles_cache or {}).get(ds_s.sample)
    if pb is None:
        pb = pmtiles_pseudobulk(ds_s, ly_id, refresh=refresh, source=kind)
    route = pb.attrs.get("route", kind)
    path = write_matrix(pb, f"{out}.sample.{ds_s.sample}.pseudobulk.tsv")
    what = "PMTiles pseudobulk" if route == "pmtiles" else "FICTURE2 output pseudobulk (Run directory)"
    return S.read_gene_by_factor(path), {"source": route, "what": what, "path": str(path),
                                         "n_molecules": pb.attrs.get("n_molecules")}


# =====================================================================================================
# organism and tissue context
# =====================================================================================================

def runbook_value(ds, key, sample=None, sample_only=False):
    """(value, source) of `key` (organism | tissue) in the active Runbook's runbook.yaml for this Dataset's Alias:
    '<alias>/<sample>' first, then '<alias>' (not with sample_only); (None, None) outside a Runbook or when unset."""
    from cartoagent import runbook as rbmod
    try:
        alias = ds.runbook_alias()
    except UserFixableError:
        alias = None
    rb_dir = getattr(ds, "runbook_dir", None)
    if alias is None or rb_dir is None or not (Path(rb_dir) / "runbook.yaml").is_file():
        return None, None
    ctx, _ = rbmod.context_entries(rbmod.load_meta(rb_dir))
    m = ctx.get(key) or {}
    sample = sample or ds.sample
    keys = [f"{alias}/{sample}"]
    try:
        keys.append(f"{alias}/{ds.sample_id(sample)}")
    except (KeyError, UserFixableError):
        pass
    for k in keys + ([] if sample_only else [alias]):
        if k in m:
            return m[k], f"runbook.yaml {key}.{k}"
    return None, None


def _index_value(ds, key):
    """The CartoStore index value of organism / tissue (a hint, not used as a tissue context), or None."""
    try:
        v, src = ds._context_value(key)
    except Exception:   # noqa: BLE001 - an index lookup is only a hint
        return None
    return v if src == "CartoStore index" else None


def catalog_hint(ds):
    """What the Catalog says about the Dataset (title, description, index tissue / organism), for exit-3 messages."""
    root = getattr(ds, "_root", None) or {}
    row = getattr(ds, "_row", None) or {}
    parts = []
    title = root.get("title") or row.get("name")
    if title:
        parts.append(f"title: {title}")
    desc = getattr(ds, "description", None) or root.get("description")
    if desc and desc != title:
        parts.append(f"description: {desc}")
    for key in ("tissue", "organism"):
        v = _index_value(ds, key)
        if v:
            parts.append(f"CartoStore index {key}: {v}")
    return "; ".join(parts) or "the Catalog has no title or description"


def resolve_organism(ds, organism=None):
    """(organism, source): --organism, else runbook.yaml `organism`, else the CartoStore index value when it names
    human or mouse plainly; otherwise exit 3 with the choices."""
    if organism:
        return organism.strip(), "--organism"
    v, src = runbook_value(ds, "organism")
    if v:
        return v, src
    idx = _index_value(ds, "organism")
    if idx:
        low = idx.lower()
        hits = [o for o, words in (("human", ("human", "homo sapiens")), ("mouse", ("mouse", "mus musculus")))
                if any(w in low for w in words)]
        if len(hits) == 1:
            log.info("organism %s from the CartoStore index (%r)", hits[0], idx)
            return hits[0], f"CartoStore index ({idx})"
    raise AmbiguousError(f"{ds.name}: no organism for the annotation; pass --organism (or set `organism:` for the "
                         f"Alias in runbook.yaml). Catalog: {catalog_hint(ds)}", choices=list(ORGANISMS))


def _missing_tissue(ds, what):
    idx = _index_value(ds, "tissue")
    return AmbiguousError(
        f"{ds.name}: no tissue context for {what}; ask the user and pass --tissue (or --sample-tissue SAMPLE=T, or "
        f"set `tissue:` for the Alias in runbook.yaml). A tissue context names the tissue and its condition, e.g. "
        f"'kidney (IgA nephropathy)'. Catalog: {catalog_hint(ds)}", choices=[idx] if idx else None)


def resolve_tissues(ds, samples, tissue=None, sample_tissue=None):
    """{sample: tissue}: --sample-tissue, runbook.yaml '<alias>/<sample>', --tissue, runbook.yaml '<alias>'.
    A Sample without a tissue exits 3 (never guessed from the Catalog)."""
    sample_tissue = dict(sample_tissue or {})
    unknown = [s for s in sample_tissue if s not in samples]
    if unknown:
        raise UserFixableError(f"--sample-tissue: {', '.join(unknown)} not a Sample of {ds.name} "
                               f"({', '.join(samples)})")
    out = {}
    for s in samples:
        t = (sample_tissue.get(s) or runbook_value(ds, "tissue", s, sample_only=True)[0] or tissue
             or runbook_value(ds, "tissue", s)[0])
        if not t:
            raise _missing_tissue(ds, f"Sample {s!r}")
        out[s] = t
    return out


def resolve_single_tissue(ds, tissue=None, sample_tissue=None):
    """The tissue of a single-Sample annotation: --tissue, --sample-tissue <sample>=T, runbook.yaml; else exit 3."""
    t = tissue or (sample_tissue or {}).get(ds.sample) or runbook_value(ds, "tissue")[0]
    if not t:
        raise _missing_tissue(ds, f"Sample {ds.sample!r}")
    return t


# =====================================================================================================
# candidate labels (--candidates auto)
# =====================================================================================================

def candidate_cache_root():
    """$CARTOAGENT_CACHE/annotate/candidates (cartloader's cache layout below it: scheme.cache_path)."""
    return paths.cache_dir() / "annotate" / "candidates"


def find_cached_candidates(organism, tissue, mode, root=None):
    """The cached candidate list of one tissue (any model and effort; the newest), or None."""
    root = Path(root) if root else candidate_cache_root()
    key = S.cache_key(organism, tissue, mode)
    wanted = Path(S.cache_path(str(root), key, "M", "E"))
    rel = wanted.relative_to(root / "M" / "E")
    hits = [p for p in root.glob(f"*/*/{rel.as_posix()}") if p.is_file()] if root.is_dir() else []
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def auto_candidates(organism, tissues, mode, out_path, root=None):
    """--candidates auto: the cached list of every tissue, concatenated into out_path (as cartloader's
    generate_candidates writes <stem>.candidates.json). Exit 4 with the command to run when one is missing."""
    sets, missing, used = [], [], []
    for t in tissues:
        p = find_cached_candidates(organism, t, mode, root)
        if p is None:
            missing.append(t)
            continue
        try:
            sets.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            raise UserFixableError(f"cannot read the cached candidate list {p}: {e}") from e
        used.append(str(p))
    if missing:
        tis = " ".join(f"--tissue {json.dumps(t)}" for t in missing)
        raise UserFixableError(
            f"no cached candidate list for {', '.join(map(repr, missing))} (organism {organism}, mode {mode}) under "
            f"{root or candidate_cache_root()}; make one with `cartoagent annotate candidates --organism {organism} "
            f"{tis} --mode {mode}`, pass --candidates FILE, or leave --candidates out")
    Path(out_path).write_text(json.dumps({"schema_version": 1, "sources": used,
                                          "candidates": [c for s in sets for c in s["candidates"]]}, indent=1))
    return str(out_path)


# =====================================================================================================
# evidence
# =====================================================================================================

def _read_inputs(mpath, dpath):
    try:
        matrix = S.read_gene_by_factor(mpath) if mpath is not None else None
        de = S.read_de(dpath) if dpath is not None else None
    except ValueError as e:
        raise UserFixableError(str(e)) from e
    return matrix, de


def _molecule_kind(datasets, ly_id, sample_source):
    """'fic' or 'pmtiles': the one Route of every Sample's molecule pseudobulk (molecules.choose_source). An explicit
    'fic' that a Sample cannot meet exits 4; 'auto' is fic only when every Sample has it (never mixed)."""
    from cartoagent import layers as laymod, molecules as M
    if sample_source in MOLECULE_KINDS:
        for d in datasets.values():
            M.choose_source(d, [laymod.resolve(d, ly_id)], sample_source)   # exit 4 when it cannot be met
        return sample_source
    routes = {s: M.choose_source(d, [laymod.resolve(d, ly_id)], "auto") for s, d in datasets.items()}
    if set(routes.values()) == {"fic"}:
        return "fic"
    if "fic" in routes.values():
        log.warning("Sample(s) %s have no FICTURE2 output for %s, so every Sample uses its Catalog's PMTiles "
                    "pseudobulk (Samples are never mixed between the two)",
                    ", ".join(s for s, r in routes.items() if r != "fic"), ly_id)
    return "pmtiles"


def _sample_kind(datasets, model, family, sample_source, ly_id=None, source="auto"):
    """'pixel' when every Sample publishes its `post` (and --sample-source is auto or pixel), else the molecule
    pseudobulk ('fic' or 'pmtiles', _molecule_kind on the command's --source Route, so `--source pmtiles` keeps
    every per-Sample profile on the Catalog route). Never mixed: one Sample without `post` sends every Sample to
    the molecule pseudobulk (auto) or exits 4 (pixel). An explicit --sample-source fic|pmtiles that contradicts an
    explicit --source exits 4."""
    source = source or "auto"
    if sample_source in MOLECULE_KINDS:
        if source not in ("auto", sample_source):
            raise UserFixableError(f"--sample-source {sample_source} contradicts --source {source}: the Route is one "
                                   "choice (ADR 0010); drop --sample-source or use the same value")
        return _molecule_kind(datasets, ly_id or model, sample_source)
    missing = [s for s, d in datasets.items() if published_sample_profile(d, model, family) is None]
    if not missing:
        return "pixel"
    if sample_source == "pixel":
        raise UserFixableError(f"no published per-Sample pseudobulk (post) of {model} for Sample(s) "
                               f"{', '.join(missing)}; use --sample-source pmtiles, fic or auto")
    kind = _molecule_kind(datasets, ly_id or model, source)
    log.warning("Sample(s) %s publish no per-Sample pseudobulk of %s: every Sample uses its %s pseudobulk "
                "(the kinds are never mixed)", ", ".join(missing), model, kind)
    return kind


def build_evidence(ds, layer, out, organism=None, tissue=None, sample_tissue=None, open_sample=None,
                   single_sample=False, sample_source="auto", mode=None, candidates=None, closed=False,
                   top_n=10, primary_rank="Chi2", secondary_rank="FoldChange", min_markers=5,
                   no_specificity=False, no_sample_markers=False, batch_size=0, extensions=True, options=None):
    """Evidence, prompts and names of every label of `layer`. Returns a JSON-able dict (write_evidence writes it
    and the prompts); in a dry run, a plan {dry_run: True, ...} after the external commands were printed."""
    from cartoagent import layers as laymod
    if sample_source not in SAMPLE_SOURCES:
        raise UserFixableError(f"--sample-source must be one of {', '.join(SAMPLE_SOURCES)}")
    if mode is not None and mode not in S.MODE_DESCRIPTIONS:
        raise UserFixableError(f"--mode must be one of {', '.join(S.MODE_DESCRIPTIONS)}")
    ly = layer if isinstance(layer, laymod.Layer) else laymod.resolve(ds, layer)
    family = layer_family(ds, ly)
    organism, organism_source = resolve_organism(ds, organism)
    mode_source = "--mode" if mode else f"family default ({family})"
    mode = mode or default_mode(family)
    # ---- cartloader's inputs: model matrix + DE (unfiltered); the Layer's pseudobulk when neither is published
    mpath, dpath = profile_sources(ds, ly)
    shared = has_shared_profile(ds, ly, family)
    multi, per_sample_note = pool_samples(ds, ly.id, family, mpath if shared else None, single_sample)
    sample_tissue = dict(sample_tissue or {})
    if multi:
        tmap = resolve_tissues(ds, ds.samples, tissue, sample_tissue)
        single_tissue = None
        tissues = list(dict.fromkeys(tmap[s] for s in ds.samples))
    else:
        tmap = {}
        single_tissue = resolve_single_tissue(ds, tissue, sample_tissue)
        tissues = [single_tissue]
    if candidates == ["auto"] and any(find_cached_candidates(organism, t, mode) is None for t in tissues):
        auto_candidates(organism, tissues, mode, f"{out}.candidates.json")   # fails early, naming the command to run
    if open_sample is None:
        from cartoagent.dataset import open_dataset

        def open_sample(s):
            return open_dataset(ds.catalog_url, sample=s, model=ds.model)
    datasets = {s: (ds if s == ds.sample else open_sample(s)) for s in ds.samples} if multi else {ds.sample: ds}
    no_profiles = mpath is None and dpath is None
    kind = (_sample_kind(datasets, ly.model, family, sample_source, ly.id, source=(options or {}).get("source"))
            if multi else None)
    pmtiles_pbs = {}
    if no_profiles or kind in MOLECULE_KINDS:
        mkind = kind if kind in MOLECULE_KINDS else _molecule_kind(
            datasets, ly.id, (options or {}).get("source") or "auto")
        for s, d in datasets.items():
            pmtiles_pbs[s] = pmtiles_pseudobulk(d, ly.id, refresh=bool((options or {}).get("refresh")), source=mkind)
    if tools.is_dry_run():
        plan = {"dry_run": True, "dataset": ds.name, "sample": ds.sample, "layer": ly.id, "family": family,
                "mode": mode, "mode_source": mode_source, "organism": organism, "tissues": tissues,
                "multi_sample": bool(multi), "sample_source": kind,
                "sources": {"model": str(mpath) if mpath else None, "de": str(dpath) if dpath else None,
                            "per_sample_ids": per_sample_note},
                "commands": tools.commands_run()}
        log.info("dry run: model %s, DE %s, %s", mpath, dpath, "multi-sample" if multi else "single sample")
        return plan
    matrix, de = _read_inputs(mpath, dpath)
    evidence_source = None
    if matrix is None and de is None:
        pb = pmtiles_pbs[ds.sample]
        for s in datasets:
            if s != ds.sample:
                pb = pb.add(pmtiles_pbs[s], fill_value=0.0)
        n_mol = sum(int(pmtiles_pbs[s].attrs.get("n_molecules") or 0) for s in datasets)
        mpath = write_matrix(pb.reindex(columns=range(int(ly.n_labels)), fill_value=0.0), f"{out}.profiles.tsv")
        matrix = S.read_gene_by_factor(mpath)
        where = (f"summed over Samples {', '.join(datasets)}" if len(datasets) > 1 else f"Sample {ds.sample}")
        route = pmtiles_pbs[ds.sample].attrs.get("route", "pmtiles")
        what = "PMTiles" if route == "pmtiles" else "FICTURE2 output (Run directory)"
        evidence_source = (f"no published profiles: the {what} pseudobulk of layer {ly.id} ({where}, {n_mol} "
                           f"molecules), DE computed from it (cartloader compute_de, min_count 1)")
        log.info("%s", evidence_source)
    samples, raw_samples, sample_src = [], {}, {}
    if multi:
        for s, d in datasets.items():
            raw_samples[s], sample_src[s] = sample_matrix(d, ly.id, ly.model, family, kind, out, pmtiles_pbs,
                                                             refresh=bool((options or {}).get("refresh")))
            samples.append({"name": s, "tissue": tmap[s]})
    try:
        bundle = S.build_profiles(matrix, de, samples, raw_samples, tissue=single_tissue, top_n=top_n,
                                  primary=primary_rank, secondary=secondary_rank, no_specificity=no_specificity,
                                  no_sample_markers=no_sample_markers)
    except ValueError as e:
        raise UserFixableError(str(e)) from e
    factors = [p["factor"] for p in bundle.profiles]
    try:
        n_layer = int(ly.n_labels)
    except UserFixableError:
        n_layer = None
    if n_layer and len(factors) != n_layer:
        log.warning("%s: %d labels in the layer, %d factors in its profiles", ly.id, n_layer, len(factors))
    # ---- candidates
    cand_files = []
    if candidates == ["auto"]:
        cand_files = [auto_candidates(organism, bundle.tissues, mode, f"{out}.candidates.json")]
    elif candidates:
        missing = [c for c in candidates if not Path(c).is_file()]
        if missing:
            raise UserFixableError(f"candidate file(s) not found: {', '.join(missing)}")
        cand_files = [str(c) for c in candidates]
    try:
        cands = S.load_candidates(cand_files, bundle.genes) if cand_files else []
    except (ValueError, KeyError) as e:
        raise UserFixableError(f"cannot read the candidate labels ({e}); expected cartloader's candidate JSON "
                               "{\"candidates\": [{label, kind, canonical_markers, ..}]}") from e
    usable = [p for p in bundle.profiles if len(p["marker_genes"]) >= min_markers]
    ctx = S.prompt_context(usable, samples, bundle.tissues, cands, organism, mode, closed)
    evi = {
        "schema_version": SCHEMA_VERSION,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "dataset": ds.name, "dataset_id": getattr(ds, "id", ds.name), "catalog": getattr(ds, "catalog_url", None),
        "sample": ds.sample, "samples": samples, "layer": ly.id, "layer_kind": ly.kind,
        "model": ly.model, "model_id": ly.model or ly.id, "family": family,
        "layer_description": layer_description(ly, family), "n_labels": len(factors),
        "organism": organism, "organism_source": organism_source,
        "tissues": bundle.tissues, "tissue_summary": ctx["tissue_summary"],
        "mode": mode, "mode_source": mode_source, "closed": bool(closed),
        "candidate_files": cand_files, "candidates": cands, "schema": ctx["schema"],
        "sources": {"model": str(mpath) if mpath is not None else None,
                    "de": str(dpath) if dpath is not None else "computed from the factor model (compute_de)",
                    "evidence_source": evidence_source, "samples": sample_src, "per_sample_ids": per_sample_note},
        "params": {"top_n": top_n, "primary_rank": primary_rank, "secondary_rank": secondary_rank,
                   "min_markers": min_markers, "no_specificity": no_specificity,
                   "no_sample_markers": no_sample_markers, "batch_size": batch_size, "extensions": bool(extensions),
                   "multi_sample": bool(samples), "sample_source": sample_source if samples else None,
                   "sample_kind": kind if samples else None},
        "panel_genes": sorted(map(str, bundle.genes)),
        "not_measured": not_measured(ds, family, bundle) if extensions else {},
        "profiles": bundle.profiles,
        "usable": [p["factor"] for p in usable],
        "ext": {},
        "colors": _colors(ds, ly),
        "prompt_source": S.prompt_source(),
    }
    if evi["not_measured"]:
        nm = evi["not_measured"]
        log.warning("%d of the %d genes in the profiles of %s are not measured in this Dataset (not on its gene "
                    "panel): the profiles come from other data. %d label(s) have such genes among their marker "
                    "genes; they are listed in the prompt and in the column not_measured of %s.evidence.tsv. Do "
                    "not use them in a name", nm["n_not_measured"], nm["n_model_genes"], ly.id,
                    len(nm["factors"]), out)
    # ---- cartoagent's additions (agent mode)
    add = {"factors": {f: {} for f in factors}, "notes": [], "keys": []}
    if extensions:
        ectx = SimpleNamespace(ds=ds, layer=ly, family=family, out=out, options=dict(options or {}), bundle=bundle,
                               factors=factors, samples=samples, sample_matrices=raw_samples, evi=evi,
                               open_sample=open_sample)
        run_extensions(ectx, add)
    evi["ext"] = {f: v for f, v in add["factors"].items() if v}
    evi["ext_keys"] = add["keys"]
    reqs = []
    batches = S.make_batches(usable, batch_size)
    for i, b in enumerate(batches, 1):
        name = f"batch{i:02d}"
        stem = str(out) if len(batches) == 1 else f"{out}.{name}"
        ext = ext_for_request(evi, add, stem, out, name, len(batches)) if extensions else None
        req = S.build_request(ctx, b, name, ext)
        reqs.append({"name": name, "factors": req[4], "prompt": f"{stem}.prompt.md",
                     "annotations": f"{stem}.annotations.json", "text": S.prompt_text(req[1], req[2])})
    evi["batches"] = reqs
    evi["names"] = name_sources(ds, ly.id, factors)
    return evi


def run_extensions(ectx, add):
    """Run EXTENSIONS in order and collect their blocks and per-factor values into `add`."""
    for fn in list(EXTENSIONS):
        got = fn(ectx)
        if not got:
            continue
        key, block, values = got
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", str(key)):
            raise ValueError(f"extension {getattr(fn, '__name__', fn)}: bad key {key!r}")
        if key in add["keys"]:
            raise ValueError(f"extension key {key!r} given twice")
        add["keys"].append(key)
        if block:
            add["notes"].append(block.rstrip("\n"))
        for f, v in (values or {}).items():
            if str(f) in add["factors"] and v not in (None, {}, [], ""):
                add["factors"][str(f)][key] = v


def _colors(ds, ly):
    """{factor: '#rrggbb'}: the model's rgb table (as cartloader reads it), else the Layer's colours, else {}."""
    try:
        p = _safe_path(ds.table_path, ly.model, "rgb") if ly.model else None
        if p is not None:
            return S.read_rgb(p)
    except (ValueError, KeyError) as e:
        log.debug("rgb: %s", e)
    try:
        return {str(int(k)): h for k, h in zip(ly.colors["K"], ly.colors["hex"])}
    except Exception:   # noqa: BLE001  colours are cosmetic
        return {}


def ext_notes(evi, add):
    """The block under scheme.EXT_HEADING: family note, Layer and sources, gene panel, then the extensions."""
    model = evi["model_id"]
    m = re.fullmatch(r"t(\d+)-f(\d+)", str(model))
    shape = f" ({m.group(1)} um hexagons, {m.group(2)} factors)" if m else ""
    lines = [FAMILY_NOTES.get(evi["family"], FAMILY_NOTES["external"]).format(model=model, shape=shape)]
    prof = Path(evi["sources"]["model"]).name if evi["sources"]["model"] else "none"
    de = evi["sources"]["de"]
    de = Path(de).name if de and Path(de).exists() else de
    lines.append(f"- layer: dataset {evi['dataset']}, layer {evi['layer']} ({evi['layer_description']}; "
                 f"{evi['n_labels']} labels). Profiles: {prof}; DE: {de}.")
    if evi["sources"].get("evidence_source"):
        lines.append(f"- evidence_source: {evi['sources']['evidence_source']}.")
    if evi["samples"]:
        lines.append("- per-sample profiles (distribution, markers_by_sample): " + "; ".join(
            f"{s}: {v['what']}" for s, v in evi["sources"]["samples"].items()) + ".")
    genes = evi["panel_genes"]
    if len(genes) <= MAX_PANEL_LIST:
        lines.append(f"- gene panel ({len(genes)} genes in the profiles; genes absent from this list cannot appear in "
                     f"any evidence): {', '.join(genes)}")
    else:
        lines.append(f"- gene panel: {len(genes)} genes (whole transcriptome or a large panel; not listed).")
    nm = evi.get("not_measured") or {}
    if nm.get("factors"):
        lines.append(f"- NOT MEASURED HERE: {nm['n_not_measured']} of the {nm['n_model_genes']} genes in these "
                     "profiles are not measured in this Dataset (not on its gene panel). They describe the data "
                     "the profiles were made from, not this tissue. The marker genes concerned, per factor, are "
                     "listed below: you may read them as a hint to the identity, but never put one in a label or "
                     "an alias, and do not cite it as seen in these data. "
                     + "; ".join(f"{f}: {', '.join(g)}" for f, g in nm["factors"].items()))
    if add["notes"]:
        lines.append(f"- cartoagent: a trailing \"{S.EXT_KEY}\" key on a factor line holds evidence computed by "
                     "cartoagent:")
        lines += add["notes"]
    return f"\n\n{S.EXT_HEADING}\n" + "\n".join(lines) + "\n"


def output_trailer(evi, stem, out, name, n_batches):
    """The block under scheme.EXT_RULES_HEADING: AGENT_RULES, where to write the answer, and the schema."""
    ann = f"{stem}.annotations.json"
    if n_batches == 1:
        nxt = f"    {APPLY_COMMAND} {ann}"
    else:
        allf = " ".join(f"{out}.batch{i:02d}.annotations.json" for i in range(1, n_batches + 1))
        nxt = (f"This is {name} of {n_batches}; the other batches have their own prompt files. When every batch "
               f"has its file, run:\n    {APPLY_COMMAND} {allf}")
    rules = "".join(r.rstrip("\n") + "\n" for r in AGENT_RULES)
    return (f"\n\n{S.EXT_RULES_HEADING}\n{rules}Output: write only the JSON object required by the schema below to "
            f"`{ann}` (UTF-8). Then run:\n{nxt}\n\nResponse schema (JSON Schema):\n```json\n"
            f"{json.dumps(evi['schema'], indent=1)}\n```")


def ext_for_request(evi, add, stem, out, name, n_batches):
    return {"notes": ext_notes(evi, add), "factors": add["factors"],
            "trailer": output_trailer(evi, stem, out, name, n_batches)}


def name_sources(ds, layer_id, factors):
    """{factor: {current, source, status, alias, alias_ai}}: the name in use (Dataset.name_sources: --names >
    approved Runbook names > Catalog manual alias > alias_ai > K) and the Catalog's manual and AI aliases ('' when
    absent)."""
    try:
        cur = ds.name_sources(layer_id)
    except UserFixableError as e:
        log.debug("names of %s: %s", layer_id, e)
        cur = {}
    try:
        cat = ds.catalog_aliases(layer_id)
    except UserFixableError as e:
        log.debug("catalog aliases of %s: %s", layer_id, e)
        cat = {"alias": {}, "alias_ai": {}}
    out = {}
    for f in factors:
        k = int(f) if str(f).lstrip("-").isdigit() else None
        name, src, status = cur.get(k, (f, "K", None)) if k is not None else (f, "K", None)
        out[f] = {"current": str(name), "source": src, "status": status,
                  "alias": cat.get("alias", {}).get(k, "") if k is not None else "",
                  "alias_ai": cat.get("alias_ai", {}).get(k, "") if k is not None else ""}
    return out


# ---------------------------------------------------------------- evidence files

def _flat(v):
    if isinstance(v, (list, tuple)):
        return ",".join(map(str, v))
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v


def evidence_table(evi):
    """One row per factor: cartloader's evidence plus the cartoagent additions (no names). An addition's dict value
    becomes one column per item (<key>_<item>), a list a comma list."""
    rows = []
    usable = set(evi["usable"])
    for p in evi["profiles"]:
        f, ev = p["factor"], p["evidence"]
        r = {"factor": f, "usable": f in usable, "abundance": ev.get("abundance", ""),
             "share": round(ev["share"], 6) if "share" in ev else "", "de_support": ev.get("de_support", ""),
             "n_de": ev.get("n_de", ""), "distribution": ev.get("distribution", ""),
             "found_in": ",".join(ev.get("found_in_samples", [])), "marker_genes": ",".join(p["marker_genes"]),
             "specificity": ",".join(f"{g}:{c}" for g, c in ev.get("marker_specificity", {}).items()),
             "markers_by_sample": "; ".join(f"{s}: {','.join(g)}" for s, g in ev.get("markers_by_sample", {}).items())}
        miss = ((evi.get("not_measured") or {}).get("factors") or {}).get(str(f))
        if miss:
            r["not_measured"] = ",".join(miss)
        for key, v in (evi.get("ext") or {}).get(f, {}).items():
            if isinstance(v, dict):
                for sub, x in v.items():
                    r[f"{key}_{sub}"] = _flat(x)
            else:
                r[key] = _flat(v)
        rows.append(r)
    return pd.DataFrame(rows)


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


def write_evidence(evi, out):
    """<out>.evidence.json (no names), <out>.names.json, <out>.evidence.tsv, <out>.schema.json and one prompt per
    batch (<out>.prompt.md, or <out>.batchNN.prompt.md). Returns the paths."""
    from cartoagent.tsv import write_tsv
    paths_ = []
    names = evi.pop("names", {})
    p = Path(f"{out}.names.json")
    p.write_text(json.dumps(names, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    paths_.append(p)
    for b in evi["batches"]:
        Path(b["prompt"]).write_text(b.pop("text"), encoding="utf-8")
        paths_.append(Path(b["prompt"]))
    p = Path(f"{out}.evidence.json")
    p.write_text(json.dumps(tools.json_safe(evi), indent=1, default=_json_default, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    paths_.insert(0, p)
    paths_.append(Path(write_tsv(evidence_table(evi), f"{out}.evidence.tsv")))
    p = Path(f"{out}.schema.json")
    p.write_text(json.dumps(evi["schema"], indent=1) + "\n", encoding="utf-8")
    paths_.append(p)
    return paths_


# The spatial additions (ROI shares, cell context, neighbours, decoded markers) register themselves in EXTENSIONS when
# context is imported; importing it here makes that independent of import order.
from cartoagent.annotate import context as _context  # noqa: E402,F401
# The vetting columns (--vet) register themselves in EXTENSIONS after the spatial additions.
from cartoagent.annotate import vetting as _vetting  # noqa: E402,F401
# The multi-sample shares ("samples") and the reference projection ("reference") register after vetting.
from cartoagent.annotate import refproj as _refproj  # noqa: E402,F401
