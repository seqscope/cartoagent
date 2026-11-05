"""Marker reference: the user's marker list, marker overlap for the labels of one Model, evidence packets for an
agent naming pass, and the merge of the agent's proposals into the Labels store.

This module decides nothing: every name it merges is a draft label in the Labels store. It calls no network and no
LLM. Literature, databases and model knowledge reach it only as the Marker reference file the user supplies and as
the proposals file the agent writes. No term, marker gene or structure list ships with cartoagent.

  1 reference   a TSV (one row per term, list cells separated by `;`) or a JSON file ({"terms": [...]} or a bare
                list of objects). Fields: term (required), parent, synonyms, positive (required, >= 1 gene),
                negative, stage_min / stage_max (a numeric window in the reference's own stage scale; JSON may give
                "stage": [min, max]), location, adjacent, sources. Every error is collected and refused together
                (exit 4): an unknown column or key, an empty term, a duplicate term or a synonym naming another
                term (case-insensitive), an unknown parent, a parent cycle, an adjacent name that is no term or
                synonym (or the term itself), no positive marker, a gene listed both positive and negative, a
                marker holding a comma or a space (a cell separated with `,` instead of `;`), a stage that is not a
                number or min > max, a JSON term giving both "stage" and stage_min / stage_max.
  2 universe    the genes the Model's labels were drawn from: the genes of the Catalog's model matrix
                (Dataset.model_matrix), a punkst model.tsv (first column, header `Feature ...`) or a gene list (one
                gene per line, optional header `gene`). Duplicates refuse; genes match the reference
                case-insensitively, so two universe genes equal up to case refuse too.
  3 overlap     per term, markers outside the universe are dropped first (counted as off_panel) and the query is
                cut to the universe. With N universe genes, n query genes, K positive markers on panel and h of
                them in the query: p_pos = P(X >= h), X ~ hypergeometric(N, K, n), exact (stats.hypergeom_tail);
                p_neg the same tail for the negative markers (1 without a negative hit). score = -log10 p_pos +
                log10 p_neg (positive minus negative evidence). Terms with h >= 1 are ranked by score, then p_pos,
                then term; the top `top` are reported with the genes that hit. A term with no positive marker on
                panel is untestable and never a hit (not measured, not "tested and absent").
  4 packets     per round, from the Labels store of one Model and the Catalog (never recomputed by hand):
                - factor packets: a label's query is its top genes (largest share of its model-matrix column) and
                  its specific genes (the Catalog's published DE, FoldChange > 1 ranked by Chi2; cartloader's
                  compute_de on the model matrix when no DE is published);
                - round 0 = genes only: factor packets, no region, no domain, no current label, no home verdict;
                - round >= 1 adds the current labels from the store, region packets per partition layer
                  (region_<layer>: its own genes when the partition carries them, its factor mix with the current
                  labels, its domains, `rejected` = the terms the anatomy gate contradicted for it, with their
                  passes), domain packets (the domain's top factor, its genes and label, its region, `rejected`),
                  per factor `regions` (every [layer, region, share, current label] whose mix lists it) and, with
                  a home-check verdict table, `home` (its own beds T<k> / CF<k> / L<k>) and `abroad` (every other
                  scored bed: locations, not verdicts; a second site counts only when 'program supported'), each
                  row with its traffic light (LIGHTS). Without a verdict table home / abroad read "not measured".
                --kinds limits the packets to some kinds, so a merge refuses the others. Every item lists
                evidence_genes: the genes a proposed name may cite.
  5 merge       a proposals file {"name", "build", "round", "proposals": {kind: {id: {label, genes, term,
                confidence, note, sources}}}} against the packets it answers: same name, build and round as the
                packets, and the packets of the store's current build; every kind and id must have a packet; every
                cited gene must be in that item's evidence_genes (a gene outside them refuses: the agent was not
                shown it); a confidence the tools reserve (`approved`, `stale`, `combined`, `anatomy_gate...`) and
                a '|' in term, note or a source refuse (the evidence text is split on " | "). A name with no cited
                gene stays `provisional` whatever confidence it claims. A factor whose Names table row the user
                approved refuses (record a check with --independent instead). The pass goes through
                cartoagent.labels.merge (history, prev, independent checks, same refusals); the cited genes, term,
                sources and note become its evidence text. "unknown" is a valid label.

Partitions (region and domain packets): an ROI GeoJSON in the Catalog's micrometres, typically a Domain partition
(`cartoagent domains partition`). A two-level partition gives its class features (level 'class', id = class_token)
as the regions of its layer and its domain features (level 'domain', id = domain_id) as the domain kind; any other
partition gives every feature (id = its title) as a region. Optional feature properties read: top_factors
('K:name:share|...', written by `domains partition`), member_domains, n_hex, genes (list or `;`/`,` string),
sections / section (Tissue section ids), kind, factor. The store records each layer's partition key, so a pass
against another partition refuses.

A finished `tissue-domains run` (its output folder, or its config.json) is read in the same partition form
(read_tissue_run), from the files `annotate view build --regions` reads (cartoagent.annotate.view.tissue_source):
  layer     the run's name (letters, digits, '_' and '-'), unless LAYER=RUN is given
  key       the build key of the run's region rows (the draw of record's peel_<name>_rows.npz, or the tree's chosen
            rows), the key `annotate view build` records, so the page, the packets, the gate and the release agree
  regions   the stable Tissue regions (beds) of the draw of record or of the tree's chosen lambda; id = the bed
            number; RESIDUE and unstable beds are not regions. class_token = '<layer>/<bed>'
  domains   the small program domains (thin units of programs the home check kept in the fine tier, not satellite
            or background; id = the unit, e.g. T003) and the rescued large domains of programs kept in the large tier
            (id = L<program>.<domain>); kind small or rescued, factor = the program; class_token = the class token
            of the region holding most of its hexagons
  per item  hex = in-tissue hexagons; comp = the mean posterior of the run's program model over them (top
            COMP_TOP); sections = the run's Tissue section ids (sections/sections.npz, written as '0', '1', ...) when
            the run has two or more sections, else None (one section: the Anatomy reference then has one row);
            geom = the outline of its hexagons in the run's coordinates (the Catalog's, as `fit prep` wrote them);
            genes (regions, unless genes=False) = the region's specific genes from the run's `fit prep` hex.txt (sqrt
            share in the region minus sqrt share in all in-tissue hexagons, only genes detected there and enriched,
            as on the review page), else none
The home check's lights come from the run's home/pair_verdicts.tsv, passed as --verdicts.

Values (docs/adr/0006-parameter-files.md): `top` (terms reported per item, Parameter-file key markerref.top_terms)
and `genes` (top and specific genes per label, markerref.gene_count) are display counts with stated code defaults
(CONVENTION 5; INHERITED 12 from carto-ops annotview k_top). No tuned value lives here.

Ported from carto-ops cartoops/catalog.py (load_catalog, read_universe, overlap, untestable, home_abroad, light,
proposals_to_labels, merge); see PROVENANCE.tsv. The hypergeometric tail is stats.hypergeom_tail.
"""

import hashlib
import json
import logging
import math
import os
import re
from pathlib import Path

from cartoagent import labels as L
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

FIELDS = ("term", "parent", "synonyms", "positive", "negative", "stage_min", "stage_max", "location", "adjacent",
          "sources")
LISTS = ("synonyms", "positive", "negative", "adjacent", "sources")
PROPOSAL_FIELDS = ("label", "genes", "term", "confidence", "note", "sources")
PROVISIONAL = "provisional"
KINDS = ("factor", "region", "domain")                 # packets --kinds ("region" = every region_<layer>)
GATE = "anatomy_gate"                                  # confidence prefix the anatomy gate writes (annotate/gate.py)
RESERVED = ("approved", "stale", "combined")           # confidences only the tools write (names approve, refits)
TOP_TERMS = 5                                          # CONVENTION: terms reported per item
GENE_COUNT = 12                                        # INHERITED: carto-ops annotview k_top (display count)
TOP_PROVENANCE = ("CONVENTION: marker-reference terms listed per item (a display count; the carto-ops pup and "
                  "MOSTA profiles declared 5)")
GENES_PROVENANCE = "INHERITED: carto-ops annotview k_top = 12 (top and specific genes listed per label)"
COMP_TOP = 5                                           # CONVENTION: factors listed in a region's mix

PRESENCE_LIGHTS = {"program supported": "green", "genes only": "amber", "no qualifying core evidence": "red",
                   "unassessable": "grey"}             # presence rule v1 (tissue/home.py presence_v1)
LIGHTS = {**PRESENCE_LIGHTS,
          "GENUINE": "green", "MIDDLE": "amber", "INCONCLUSIVE": "amber", "AMBIENT-DECLARED": "red", "EYES": "red"}
# The record codes (GENUINE ... EYES, NOTPROG-*) are pre-v1: GENUINE is never "program supported". They keep their
# lights only for a table without a presence_v1 column; a v1 table is lit from presence_v1 (row_light).
NOT_PROGRAM = {"ECHO-1": "NOTPROG-BORROWED", "ECHO-2": "NOTPROG-TAIL", "ECHO-3": "NOTPROG-UNLOCALIZED"}
OWN_BED = re.compile(r"^(T|CF|L)(\d+)$")               # a factor's own beds in the home check (fine, coarse, large)
LAYER_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class MarkerRefError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


# ---------------------------------------------------------------- traffic lights

def canonical(verdict):
    """A home-check verdict code in its current spelling (legacy ECHO-1/2/3 -> NOTPROG-*)."""
    return NOT_PROGRAM.get(verdict, verdict)


def light(verdict):
    """The traffic light of a presence label (program supported green, genes only amber, no qualifying core
    evidence / AMBIENT-DECLARED red, unassessable grey); pre-v1 codes read as legacy (GENUINE green, MIDDLE /
    INCONCLUSIVE amber, NOTPROG-* / ECHO-n / EYES red). Any other string refuses."""
    v = canonical(str(verdict))
    if v in LIGHTS:
        return LIGHTS[v]
    if v in NOT_PROGRAM.values():
        return "red"
    raise MarkerRefError(f"verdict {v!r} has no traffic light (known: {sorted(LIGHTS)}, "
                         f"{sorted(NOT_PROGRAM.values())} and legacy {sorted(NOT_PROGRAM)})")


def _present(x):
    return isinstance(x, str) and x.strip() != ""


def row_light(row):
    """The light of a home-check row: from its presence label (rule v1) when it has one, else its record code."""
    p = row.get("presence")
    return light(p) if _present(p) else light(row["verdict"])


# ---------------------------------------------------------------- 1 reference

def cell_list(v):
    """A list cell: a JSON list, or a `;`-separated string; blanks dropped."""
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split(";") if x.strip()]


def stage_value(v, where, errs):
    """A stage cell as a float (None when blank); a bad value is appended to errs."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        f = float(v) if not isinstance(v, bool) else math.nan
    except (TypeError, ValueError):
        errs.append(f"{where}: stage {v!r} is not a number")
        return None
    if not math.isfinite(f):
        errs.append(f"{where}: stage {v!r} is not a finite number")
        return None
    return f


def read_rows(path, what, list_key):
    """[(where, {field: value})] of a TSV or JSON file of rows (the Marker reference, the Anatomy reference)."""
    path = str(path)
    if path.lower().endswith(".json"):
        try:
            src = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise MarkerRefError(f"cannot read {path}: {e}") from e
        rows = src.get(list_key) if isinstance(src, dict) else src
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise MarkerRefError(f'{path}: a JSON {what} is {{"{list_key}": [{{...}}, ...]}} or a list of such '
                                 "objects")
        return [(f"{path}: {list_key[:-1]} #{i + 1}", dict(r)) for i, r in enumerate(rows)]
    lines = [ln.rstrip("\n").rstrip("\r") for ln in Path(path).read_text(encoding="utf-8").splitlines(True)
             if ln.strip() and not ln.startswith("#")]
    if not lines:
        raise MarkerRefError(f"{path}: empty {what}")
    head = [h.strip() for h in lines[0].split("\t")]
    out = []
    for i, ln in enumerate(lines[1:], start=2):
        cells = ln.split("\t")
        if len(cells) > len(head):
            raise MarkerRefError(f"{path}: line {i}: {len(cells)} cells, header has {len(head)}")
        out.append((f"{path}: line {i}", dict(zip(head, cells + [""] * (len(head) - len(cells))))))
    if not out:
        raise MarkerRefError(f"{path}: a header and no {list_key[:-1]}")
    return out


def _raw_terms(path):
    rows = read_rows(path, "Marker reference", "terms")
    if not str(path).lower().endswith(".json"):
        return rows
    out = []
    for where, r in rows:
        if "stage" in r:
            s = r.pop("stage")
            if not isinstance(s, list) or len(s) != 2:
                raise MarkerRefError(f"{where}: stage must be [min, max], got {s!r}")
            if "stage_min" in r or "stage_max" in r:
                raise MarkerRefError(f"{where}: stage and stage_min / stage_max both given (give one form)")
            r.update(stage_min=s[0], stage_max=s[1])
        out.append((where, r))
    return out


def load_reference(path):
    """The Marker reference (module docstring, step 1) -> {"path", "sha256", "terms": [term dicts in file order]};
    a term dict holds term, parent (None), synonyms, positive, negative, stage ([min, max], either may be None; None
    without one), location, adjacent, sources. Every error refuses together (MarkerRefError, exit 4)."""
    if not os.path.isfile(path):
        raise MarkerRefError(f"Marker reference not found: {path}")
    errs, terms = [], []
    for where, r in _raw_terms(path):
        bad = sorted(set(r) - set(FIELDS))
        if bad:
            errs.append(f"{where}: unknown field(s) {bad} (allowed {list(FIELDS)})")
        t = str(r.get("term") or "").strip()
        if not t:
            errs.append(f"{where}: empty term")
            continue
        d = {k: cell_list(r.get(k)) for k in LISTS}
        d.update(term=t, parent=str(r.get("parent") or "").strip() or None,
                 location=str(r.get("location") or "").strip())
        lo = stage_value(r.get("stage_min"), f"{where} ({t})", errs)
        hi = stage_value(r.get("stage_max"), f"{where} ({t})", errs)
        if lo is not None and hi is not None and lo > hi:
            errs.append(f"{where} ({t}): stage_min {lo:g} > stage_max {hi:g}")
        d["stage"] = None if lo is None and hi is None else [lo, hi]
        if not d["positive"]:
            errs.append(f"{where} ({t}): no positive marker")
        odd = [g for g in d["positive"] + d["negative"] if re.search(r"[\s,]", g)]
        if odd:                                         # "g1, g2" would be one marker that never matches
            errs.append(f"{where} ({t}): marker(s) with a comma or a space {odd[:4]} (separate markers with ';')")
        both = sorted({g.upper() for g in d["positive"]} & {g.upper() for g in d["negative"]})
        if both:
            errs.append(f"{where} ({t}): gene(s) both positive and negative {both}")
        d["_where"] = where
        terms.append(d)
    owner = {}
    for i, d in enumerate(terms):                       # a term, or a synonym, names one term only
        for k in sorted({d["term"].upper()} | {s.upper() for s in d["synonyms"]}):
            if k in owner and owner[k] != i:
                errs.append(f"{d['_where']} ({d['term']}): {k!r} already names term {terms[owner[k]]['term']!r} "
                            "(a duplicate term or synonym)")
            owner.setdefault(k, i)
    by = {d["term"]: d for d in terms}
    for i, d in enumerate(terms):
        if d["parent"] is not None and d["parent"] not in by:
            errs.append(f"{d['_where']} ({d['term']}): unknown parent {d['parent']!r}")
        odd = [a for a in d["adjacent"] if a.upper() not in owner]
        if odd:
            errs.append(f"{d['_where']} ({d['term']}): adjacent {odd[:4]} name no term or synonym")
        if any(owner.get(a.upper()) == i for a in d["adjacent"]):
            errs.append(f"{d['_where']} ({d['term']}): adjacent names the term itself")
    for d in terms:                                     # parent cycles
        seen, p = {d["term"]}, d["parent"]
        while p is not None and p in by:
            if p in seen:
                errs.append(f"{d['_where']} ({d['term']}): parent cycle through {p!r}")
                break
            seen.add(p)
            p = by[p]["parent"]
    if errs:
        raise MarkerRefError(f"{path}: " + "; ".join(errs))
    for d in terms:
        d.pop("_where")
    return dict(path=os.path.abspath(path), sha256=L.file_sha(path), terms=terms)


def as_reference(ref):
    """load_reference's dict, or a path loaded."""
    return load_reference(str(ref)) if isinstance(ref, (str, os.PathLike)) else ref


# ---------------------------------------------------------------- 2 universe

def _check_unique(genes, where):
    seen, errs = {}, []
    for g in genes:
        k = g.upper()
        if k in seen:
            errs.append(repr(g) if seen[k] == g else f"{seen[k]!r} / {g!r}")
        seen.setdefault(k, g)
    if errs:
        raise MarkerRefError(f"{where}: duplicate genes (case-insensitive) {errs[:6]}")
    if not genes:
        raise MarkerRefError(f"{where}: no gene")
    return genes


def read_universe(src):
    """Gene names of a universe, in order: a model matrix (a DataFrame indexed by gene, as Dataset.model_matrix
    returns), a list of genes, or a file (a punkst model.tsv's first column, header `Feature ...`, or one gene per
    line, optional header `gene`). An empty universe, a duplicate gene or two genes equal up to case refuse."""
    if hasattr(src, "index") and hasattr(src, "columns"):
        return _check_unique([str(g) for g in src.index], "model matrix")
    if isinstance(src, (list, tuple)):
        return _check_unique([str(g) for g in src], "gene list")
    p = Path(src)
    if not p.is_file():
        raise MarkerRefError(f"universe file not found: {p}")
    first = [ln.rstrip("\n").split("\t")[0].strip() for ln in p.read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.startswith("#")]
    if first and first[0].lower() in ("feature", "gene"):
        first = first[1:]
    return _check_unique(first, str(p))


def universe_sha(genes):
    return hashlib.sha256("\n".join(genes).encode()).hexdigest()


# ---------------------------------------------------------------- 3 overlap

def _sig(v, digits=4):
    v = float(v)
    if not math.isfinite(v):
        raise MarkerRefError(f"{v} is not finite (a hypergeometric tail of 0: h above min(K, n))")
    return float(f"{v:.{digits}g}")


def overlap(query, ref, universe, top, stage=None, cut=None):
    """The reference terms hit by a query gene set (module docstring, step 3) -> [hit dicts], best first: term,
    parent, score, p_pos, h (positive hits), K (positive markers on panel), n (query genes on panel), N, genes
    (positive hits, the query's spelling), p_neg, neg_genes, off_panel (positive markers outside the universe),
    in_window (None without `stage`; False when the term's stage window excludes `stage`: reported, never dropped),
    location. Deterministic. top: terms kept (required). cut: when a list, the number of hits beyond `top` is
    appended to it (the result is unchanged)."""
    from cartoagent.stats import hypergeom_tail
    if isinstance(top, bool) or not isinstance(top, int) or top < 1:
        raise MarkerRefError(f"top must be an integer >= 1, got {top!r}")
    uni = {g.upper(): g for g in universe}
    N = len(uni)
    q = {}
    for g in query:
        if g.upper() in uni:
            q.setdefault(g.upper(), g)
    n = len(q)
    out = []
    for t in ref["terms"]:
        pos = sorted({g.upper() for g in t["positive"]} & set(uni))
        neg = sorted({g.upper() for g in t["negative"]} & set(uni))
        hit = [q[g] for g in pos if g in q]
        if not pos or not hit:
            continue
        nhit = [q[g] for g in neg if g in q]
        p, lp = hypergeom_tail(len(hit), N, len(pos), n)
        pn, lpn = hypergeom_tail(len(nhit), N, len(neg), n)
        win = None
        if stage is not None and t["stage"] is not None:
            lo, hi = t["stage"]
            win = (lo is None or stage >= lo) and (hi is None or stage <= hi)
        out.append(dict(term=t["term"], parent=t["parent"], score=_sig(lp - lpn), p_pos=_sig(p), h=len(hit),
                        K=len(pos), n=n, N=N, genes=hit, p_neg=_sig(pn), neg_genes=nhit,
                        off_panel=len({g.upper() for g in t["positive"]}) - len(pos), in_window=win,
                        location=t["location"]))
    out.sort(key=lambda d: (-d["score"], d["p_pos"], d["term"]))
    if cut is not None:
        cut.append(max(len(out) - top, 0))
    return out[:top]


def untestable(ref, universe):
    """Reference terms with no positive marker in the universe: never a hit (not measured on this panel)."""
    uni = {g.upper() for g in universe}
    return [t["term"] for t in ref["terms"] if not {g.upper() for g in t["positive"]} & uni]


def check_reference(ref, universe=None):
    """Summary of a Marker reference, and of its markers against a universe when given: {terms, with_parent,
    universe, positive_off_panel, untestable, per_term [{term, positive_on, positive_off, negative_on}]}."""
    ref = as_reference(ref)
    res = {"path": ref["path"], "sha256": ref["sha256"], "terms": len(ref["terms"]),
           "with_parent": sum(1 for t in ref["terms"] if t["parent"])}
    if universe is None:
        return res
    uni = {g.upper() for g in universe}
    rows = []
    for t in ref["terms"]:
        pos = {g.upper() for g in t["positive"]}
        rows.append({"term": t["term"], "positive_on": len(pos & uni), "positive_off": len(pos - uni),
                     "negative_on": len({g.upper() for g in t["negative"]} & uni)})
    res.update(universe=len(uni), positive_off_panel=sum(r["positive_off"] for r in rows),
               untestable=untestable(ref, universe), per_term=rows)
    return res


# ---------------------------------------------------------------- 4 packets: gene evidence of each label

def gene_tables(matrix, de=None, n=GENE_COUNT):
    """({label id: {top [[gene, share]], specific [[gene, FoldChange]]}}, specific source) of a Model.

    top: the n genes with the largest share of the label's model-matrix column; specific: the n genes of the DE
    table with FoldChange > 1, by Chi2 (the Catalog's published DE; cartloader's compute_de on the matrix when `de`
    is None). matrix: genes x labels DataFrame (Dataset.model_matrix)."""
    import numpy as np
    import pandas as pd
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise MarkerRefError(f"genes per label must be an integer >= 1, got {n!r}")
    source = "published DE (FoldChange > 1, by Chi2)"
    if de is None:
        from cartoagent.annotate.scheme import compute_de
        m = matrix.copy()
        m.columns = [str(c) for c in m.columns]
        de = compute_de(m)
        source = "computed from the model matrix (cartloader compute_de; FoldChange > 1, by Chi2)"
    B = matrix.to_numpy(dtype=np.float64)
    ck = B.sum(0)
    if (ck <= 0).any():
        bad = [str(matrix.columns[j]) for j in np.flatnonzero(ck <= 0)]
        raise MarkerRefError(f"label(s) {bad[:6]} have no gene weight in the model matrix")
    share = B / ck[None, :]
    genes = [str(g) for g in matrix.index]
    de = pd.DataFrame(de)
    for c in ("gene", "factor", "Chi2", "FoldChange"):
        if c not in de.columns:
            raise MarkerRefError(f"DE table: no {c!r} column (gene factor Chi2 FoldChange ...)")
    de = de[pd.to_numeric(de["FoldChange"], errors="coerce") > 1]
    by = {str(f): g.sort_values("Chi2", ascending=False, kind="stable") for f, g in de.groupby(
        de["factor"].astype(str))}
    out = {}
    for j, f in enumerate(matrix.columns):
        top = np.argsort(-share[:, j], kind="stable")[:n]
        sp = by.get(str(f))
        spec = [] if sp is None else [[str(g), _sig(v)] for g, v in zip(sp["gene"][:n], sp["FoldChange"][:n])]
        out[str(f)] = dict(top=[[genes[g], _sig(share[g, j])] for g in top], specific=spec)
    return out, source


def genes_of(entry):
    """Top and specific genes of a label's entry, in that order, no repeats."""
    out = []
    for g, _ in list(entry.get("top", [])) + list(entry.get("specific", [])):
        if g not in out:
            out.append(g)
    return out


# ---------------------------------------------------------------- partitions (regions and domains)

def default_layer(path):
    """A layer name from a partition file name: the part before the first '.', other characters as '_'."""
    stem = Path(path).name.split(".")[0] or "regions"
    return re.sub(r"[^A-Za-z0-9_-]", "_", stem)


def parse_regions_arg(spec):
    """'LAYER=PATH' or 'PATH' -> (layer, path). A tissue-domains run without LAYER= gives (None, path): its layer is
    the run's name, which read_partition reads from the run."""
    s = str(spec).strip()
    if "=" in s and not os.path.exists(s):
        layer, _, path = s.partition("=")
        layer = layer.strip()
        if not LAYER_RE.match(layer):
            raise MarkerRefError(f"--regions {s}: layer {layer!r} must be letters, digits, '_' or '-'")
        return layer, path.strip()
    if is_tissue_run(s):
        return None, s
    return default_layer(s), s


def is_tissue_run(path):
    """True for a `tissue-domains run` output folder, or its config.json (a JSON object with a `prep` entry and no
    GeoJSON `type`)."""
    p = Path(path)
    if p.is_dir():                                    # a run folder holds its config or its sections stage
        return (p / "config.json").is_file() or (p / "sections").is_dir()
    if p.is_file() and p.suffix.lower() == ".json":
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(doc, dict) and "prep" in doc and "type" not in doc
    return False


def _top_factors(v):
    """[[K, share]] of a 'K:name:share|...' or 'K:share|...' property."""
    out = []
    for part in str(v or "").split("|"):
        bits = part.strip().split(":")
        if len(bits) < 2:
            continue
        try:
            out.append([int(bits[0]), float(bits[-1])])
        except ValueError:
            continue
    return out


def _str_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[;,]", str(v)) if x.strip()]


def _sections_prop(props):
    if props.get("sections") not in (None, "", []):
        return _str_list(props["sections"])
    if props.get("section") not in (None, ""):
        return [str(props["section"]).strip()]
    return None


def _int_or_none(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if math.isfinite(f) and f.is_integer() else None


def read_partition(path, layer=None, genes=True):
    """The regions and domains of a partition GeoJSON (module docstring, Partitions) -> {path, key, layer,
    regions {id: item}, domains {id: item}}; item = {name, geom (shapely), hex, comp [[K, share]], genes,
    sections (None when the file gives none), class_token, kind, factor, members}. Duplicate ids and non-area
    geometries refuse. A tissue-domains run (its folder or config.json) is read by read_tissue_run (genes: compute
    its regions' genes)."""
    from shapely.geometry import shape
    from cartoagent import roi as roimod
    if is_tissue_run(path):
        return read_tissue_run(path, layer, genes=genes)
    p = Path(path)
    if not p.is_file():
        raise MarkerRefError(f"partition not found: {p}")
    layer = layer or default_layer(p)
    if not LAYER_RE.match(layer):
        raise MarkerRefError(f"partition layer {layer!r} must be letters, digits, '_' or '-'")
    regions, domains, errs = {}, {}, []
    for i, (name, g, props) in enumerate(roimod.iter_features(p)):
        where = f"{p.name} feature #{i + 1}" + (f" ({name})" if name else "")
        try:
            geom = shape(g)
        except Exception as e:   # noqa: BLE001 - any GeoJSON a reader rejects
            errs.append(f"{where}: geometry not readable ({e})")
            continue
        if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty:
            errs.append(f"{where}: geometry {geom.geom_type} is not a Polygon / MultiPolygon")
            continue
        level = props.get("level")
        item = dict(name=name, geom=geom, hex=_int_or_none(props.get("n_hex")), comp=_top_factors(
            props.get("top_factors")), genes=_str_list(props.get("genes")), sections=_sections_prop(props),
            class_token=None if props.get("class_token") in (None, "") else str(props["class_token"]),
            kind=str(props.get("kind") or level or "region"), factor=_int_or_none(props.get("factor")),
            members=[_int_or_none(str(m).lstrip("Dd")) for m in _str_list(props.get("member_domains"))])
        if level == "domain":
            did = _int_or_none(props.get("domain_id"))
            if did is None:
                errs.append(f"{where}: a domain feature without an integer domain_id")
                continue
            if str(did) in domains:
                errs.append(f"{where}: domain_id {did} twice")
                continue
            domains[str(did)] = item
        else:
            rid = item["class_token"] if level == "class" and item["class_token"] else name
            if not rid:
                errs.append(f"{where}: a region without a title or class_token")
                continue
            if str(rid) in regions:
                errs.append(f"{where}: region id {rid!r} twice")
                continue
            regions[str(rid)] = item
    if errs:
        raise MarkerRefError(f"{p}: " + "; ".join(errs[:12]))
    if not regions and not domains:
        raise MarkerRefError(f"{p}: no region and no domain feature")
    for r in regions.values():                          # a class without its own mix: its domains' mix by hexagons
        if not r["comp"] and r["members"]:
            acc, w = {}, 0
            for m in r["members"]:
                d = domains.get(str(m))
                if d is None or not d["comp"]:
                    continue
                wd = d["hex"] or 1
                w += wd
                for k, s in d["comp"]:
                    acc[k] = acc.get(k, 0.0) + wd * s
            if w:
                r["comp"] = sorted(([k, round(v / w, 4)] for k, v in acc.items()), key=lambda t: (-t[1], t[0]))
                r["comp_note"] = "its domains' top factors, weighted by hexagons"
        r["comp"] = r["comp"][:COMP_TOP]
    for d in domains.values():
        if d["factor"] is None and d["comp"]:
            d["factor"] = int(d["comp"][0][0])
    return dict(path=str(p.resolve()), key=L.partition_key(p), layer=layer, regions=regions, domains=domains)


def _outlines(x, y, labels, n, pitch, mask, sec):
    """{label index: shapely geometry} of the hexagons of each label 0..n-1 within mask (empty when none)."""
    from shapely.geometry import Polygon, shape
    from cartoagent import hexgrid
    try:
        feats = hexgrid.layer_outlines(x, y, labels, pitch, mask=mask, sections=sec)
    except hexgrid.HexgridError as e:
        raise MarkerRefError(f"cannot outline the run's hexagons: {e}") from e
    out = {i: Polygon() for i in range(n)}
    for f in feats:
        g = shape(f["geometry"])
        out[int(f["properties"]["region"])] = g if g.is_valid else g.buffer(0)
    return out


def read_tissue_run(path, layer=None, genes=True):
    """A finished tissue-domains run (its output folder or config.json) in partition form (module docstring, the
    tissue-domains run paragraph): {path, key, layer, regions, domains, kind 'tissue run', files}. Reads the run as
    `annotate view build --regions` does; a run whose home stage has not run, or without stable Tissue regions,
    refuses (exit 4). genes=False skips the regions' genes (the gate and the release do not read them)."""
    import numpy as np
    from cartoagent.annotate import view as VW
    try:
        S = VW.tissue_source(path, layer)
    except MarkerRefError:
        raise
    except UserFixableError as e:
        raise MarkerRefError(str(e)) from e
    lay, ids, doms = S["layer"], [str(i) for i in S["ids"]], S["doms"]
    x, y, sec, inn, pitch = S["x"], S["y"], S["sec"], S["inn"], S["pitch"]
    lab = np.where(inn, S["lab"], -1)
    fd = np.full(len(x), -1, np.int64) if S["fd"] is None else np.where(inn, S["fd"], -1)
    multi = len(np.unique(sec[inn])) > 1               # one Tissue section: no ids (the gate's one-section mode)
    fids = S["fids"] or []
    ev_r = VW.layer_evidence(lab, inn, sec, S["P"], fids, S["top"], None, len(ids))
    ev_d = VW.layer_evidence(fd, inn, sec, S["P"], fids, S["top"], None, len(doms)) if doms else {}
    geo_r = _outlines(x, y, lab, len(ids), pitch, inn & (lab >= 0), sec)
    geo_d = _outlines(x, y, fd, len(doms), pitch, inn & (fd >= 0), sec) if doms else {}
    rg = {}
    if genes and S.get("hexfile"):
        rows = np.where(inn, np.where(lab >= 0, lab, len(ids)), -1)
        rg = VW.region_genes(S["hexfile"], {lay: rows}, {lay: len(ids)}, len(x), x, y, pitch / 4).get(lay, {})

    def secs(e):
        return [str(s) for s in e["sections"]] if multi else None

    def tok(i):
        return f"{lay}/{ids[i]}"
    regions, domains = {}, {}
    for i, rid in enumerate(ids):
        e = ev_r.get(i, {"hex": 0, "sections": [], "comp": []})
        regions[rid] = dict(name=f"Tissue region {rid}", geom=geo_r[i], hex=int(e["hex"]),
                            comp=[[int(k), float(s)] for k, s in e["comp"]][:COMP_TOP],
                            genes=[g for g, _ in rg.get(i, [])], sections=secs(e), class_token=tok(i),
                            kind="tissue region", factor=None, members=[])
    for j, d in enumerate(doms):
        e = ev_d.get(j, {"hex": 0, "sections": [], "comp": []})
        held = lab[(fd == j) & (lab >= 0)]
        domains[str(d["id"])] = dict(
            name=str(d.get("unit") or d["id"]), geom=geo_d[j], hex=int(e["hex"]),
            comp=[[int(k), float(s)] for k, s in e["comp"]][:COMP_TOP], genes=[], sections=secs(e),
            class_token=tok(int(np.bincount(held).argmax())) if len(held) else None, kind=str(d["kind"]),
            factor=None if d.get("program") is None else int(d["program"]), members=[], shape=d.get("shape"))
    if not regions:
        raise MarkerRefError(f"{path}: the run has no stable Tissue region")
    return dict(path=str(Path(path).resolve()), key=S["key"], layer=lay, regions=regions, domains=domains,
                kind="tissue run", files=S["files"])


def partition_ids(parts):
    """({region_<layer>: [ids]}, {layer: key}, domain ids or None, layer of the domains) of read partitions; two
    layers of one name, or domains in two partitions, refuse."""
    ids, keys, dom, dom_layer = {}, {}, None, None
    for P in parts:
        if P["layer"] in keys:
            raise MarkerRefError(f"two partitions for layer {P['layer']!r}: name them LAYER=PATH")
        keys[P["layer"]] = P["key"]
        if P["regions"]:
            ids[L.REGION_PREFIX + P["layer"]] = sorted(P["regions"])
        if P["domains"]:
            if dom is not None:
                raise MarkerRefError(f"domains in two partitions ({dom_layer}, {P['layer']}): give one Domain "
                                     "partition with domains")
            dom, dom_layer = sorted(P["domains"]), P["layer"]
    return ids, keys, dom, dom_layer


def register_partitions(store_path, store, parts):
    """Record the partitions' region and domain ids in the store (labels.init), refusing a partition whose ids
    differ from labelled ids already in the store. Returns the store."""
    ids, keys, dom, _ = partition_ids(parts)
    if dom is not None:
        ids["domain"] = dom
    errs = []
    for kind, new in ids.items():
        have = {i for i, e in ((store.get("labels") or {}).get(kind) or {}).items()
                if isinstance(e, dict) and (e.get("label") or e.get("history") or e.get("checks"))}
        gone = sorted(have - set(new))
        if gone:
            errs.append(f"{kind}: labelled ids {gone[:6]} are not in the partition")
    if errs:
        raise MarkerRefError(f"{store_path}: " + "; ".join(errs) + " (another partition? move the store away and "
                             "label again)")
    if not ids:
        return store
    return L.init(store_path, store["build"], ids, name=store.get("name"), partitions=keys)


def check_store_partitions(store, parts, store_path="store"):
    """Refuse a partition whose key differs from the one the store recorded for its layer."""
    errs = []
    for P in parts:
        rec = (store.get("partitions") or {}).get(P["layer"])
        if rec is not None and rec != P["key"]:
            errs.append(f"layer {P['layer']!r}: the store holds partition {rec}, {Path(P['path']).name} is "
                        f"{P['key']} (the regions changed)")
    if errs:
        raise MarkerRefError(f"{store_path}: " + "; ".join(errs))


# ---------------------------------------------------------------- 4 packets: home / abroad

def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return _sig(f) if math.isfinite(f) else None


def home_abroad(verdicts_tsv, factors):
    """{factor: {"home": [...], "abroad": [...]}} from the home check's pair_verdicts table: home = the factor's
    own beds (T<k>, CF<k>, L<k>), abroad = every other scored bed (locations, not verdicts: an abroad bed counts as
    a second site only when its presence_v1 is 'program supported'). Rows {bed, verdict, enrichment, residency
    (+ presence, the v1 label, when the table has presence_v1), light}; abroad sorted by enrichment (descending),
    then bed. A factor id outside `factors` refuses (another model)."""
    import pandas as pd
    try:
        v = pd.read_csv(verdicts_tsv, sep="\t")
    except (OSError, ValueError) as e:
        raise MarkerRefError(f"cannot read {verdicts_tsv}: {e}") from e
    for c in ("factor", "bed", "verdict", "enrichment", "residency"):
        if c not in v.columns:
            raise MarkerRefError(f"{verdicts_tsv}: no {c!r} column (the home check's pair_verdicts table)")
    bad = sorted(set(int(f) for f in v.factor) - {int(p) for p in factors})
    if bad:
        raise MarkerRefError(f"{verdicts_tsv}: factors {bad[:6]} are not labels of this Model: another model")
    out = {int(p): {"home": [], "abroad": []} for p in factors}
    v1 = "presence_v1" in v.columns
    for r in v.itertuples():
        f = int(r.factor)
        m = OWN_BED.match(str(r.bed))
        side = "home" if m and int(m.group(2)) == f else "abroad"
        e = dict(bed=str(r.bed), verdict=str(r.verdict), enrichment=_num(r.enrichment), residency=_num(r.residency))
        if v1:
            e["presence"] = str(r.presence_v1) if _present(r.presence_v1) else None
        e["light"] = row_light(e)
        out[f][side].append(e)
    for d in out.values():
        d["abroad"].sort(key=lambda e: (-(e["enrichment"] if e["enrichment"] is not None else -math.inf), e["bed"]))
    return out


# ---------------------------------------------------------------- 4 packets

def _label(store, kind, i):
    e = ((store.get("labels") or {}).get(kind) or {}).get(str(i))
    if isinstance(e, dict) and e.get("label"):
        return dict(label=e["label"], confidence=e.get("confidence", ""))
    return None


def _kinds(kinds, round_no):
    if kinds is None:
        return None
    kinds = sorted(set(kinds))
    bad = [k for k in kinds if k not in KINDS] or ([k for k in kinds if k != "factor"] if round_no == 0 else [])
    if bad or not kinds:
        raise MarkerRefError(f"kinds {kinds}: choose from {list(KINDS)} (round 0: factor only)")
    return kinds


def build_packets(store, tables, ref, universe, round_no, top, parts=(), verdicts=None, stage=None, kinds=None,
                  sources=None):
    """The evidence packets of one round (module docstring, step 4) -> (packets dict, GATE summary dict).

    store: the Labels store dict (its name, build, labels and recorded partitions); tables: gene_tables()[0];
    ref: load_reference's dict or a path; universe: the Model's genes; parts: read_partition() dicts (round >= 1);
    verdicts: a pair_verdicts TSV or None (home / abroad "not measured"); sources: {what: text} recorded as is.
    Every gene a label lists must be in the universe. Writes nothing."""
    from cartoagent.annotate import gate as G
    if isinstance(round_no, bool) or not isinstance(round_no, int) or round_no < 0:
        raise MarkerRefError(f"round must be an integer >= 0, got {round_no!r}")
    if isinstance(top, bool) or not isinstance(top, int) or top < 1:
        raise MarkerRefError(f"top must be an integer >= 1, got {top!r}")
    kinds = _kinds(kinds, round_no)
    if round_no == 0 and (parts or verdicts):
        raise MarkerRefError("round 0 names labels from genes only: no --regions, no --verdicts")
    if kinds and set(kinds) & {"region", "domain"} and not parts:
        raise MarkerRefError(f"kinds {kinds}: region and domain packets need a partition (--regions)")
    ref = as_reference(ref)
    uni = list(universe)
    upper = {g.upper() for g in uni}
    listed = {g for e in tables.values() for g in genes_of(e)}
    off = sorted(g for g in listed if g.upper() not in upper)
    if off:
        raise MarkerRefError(f"{len(off)} gene(s) the Model's labels list are not in the universe {off[:6]}: the "
                             "universe is not the panel the Model was fitted on")
    parts = list(parts)
    check_store_partitions(store, parts, store.get("name") or "store")
    ids, _, _, dom_layer = partition_ids(parts)
    ha = home_abroad(verdicts, [int(i) for i in tables]) if verdicts else {}
    where = {}                                          # factor id -> [[layer, region, share, label]]
    rejected = {}                                       # (kind, id) -> [{term, pass}] the anatomy gate contradicted
    if round_no >= 1:
        for P in parts:
            kind = L.REGION_PREFIX + P["layer"]
            for r in sorted(P["regions"], key=_order):
                lab = _label(store, kind, r)
                for k, s in P["regions"][r]["comp"]:
                    where.setdefault(str(k), []).append([P["layer"], r, s, lab])
        for kind, i, p, status, term in G.gate_checks(store):
            if status == "contradicted":
                rejected.setdefault((kind, i), []).append({"term": term, "pass": p})
    items, cut = {}, {}
    items["factor"] = {}
    for i in sorted(tables, key=_order):
        e = tables[i]
        g = genes_of(e)
        it = dict(top=e["top"], specific=e["specific"],
                  hits=overlap(g, ref, uni, top, stage, cut=cut.setdefault("factor", [])), evidence_genes=g)
        if round_no >= 1:
            it["label"] = _label(store, "factor", i)
            it["regions"] = where.get(str(i), [])
            if verdicts:
                it.update(ha.get(int(i), {"home": [], "abroad": []}))
            else:
                it["home"] = it["abroad"] = "not measured (no home-check verdict table)"
        items["factor"][str(i)] = it
    if round_no >= 1:
        for P in parts:
            kind = L.REGION_PREFIX + P["layer"]
            if not P["regions"]:
                continue
            items[kind] = {}
            for r in sorted(P["regions"], key=_order):
                e = P["regions"][r]
                comp = [[int(k), s, _label(store, "factor", k)] for k, s in e["comp"]]
                ev = list(e["genes"])           # a region name may cite its own genes or those of its factors
                for k, _, _ in comp:
                    ev += [g for g in genes_of(tables.get(str(k), {})) if g not in ev]
                doms = sorted((d for d, x in P["domains"].items() if e["class_token"] is not None
                               and x["class_token"] == e["class_token"]), key=_order)
                query = e["genes"] or ev
                items[kind][r] = dict(
                    name=e["name"], hex=e["hex"], sections=e["sections"], genes=e["genes"], comp=comp,
                    comp_source=e.get("comp_note") or ("top_factors" if e["comp"] else "none in the partition"),
                    domains=doms, hits=overlap(query, ref, uni, top, stage, cut=cut.setdefault("region", [])),
                    query="its own genes" if e["genes"] else "the genes of its listed factors (no region genes "
                                                             "in the partition)",
                    label=_label(store, kind, r), rejected=rejected.get((kind, r), []), evidence_genes=ev)
        dom_part = next((P for P in parts if P["layer"] == dom_layer), None)
        if dom_part is not None:
            items["domain"] = {}
            for d in sorted(dom_part["domains"], key=_order):
                e = dom_part["domains"][d]
                f = e["factor"]
                ev = list(e["genes"]) + [g for g in genes_of(tables.get(str(f), {})) if g not in e["genes"]]
                reg = {}
                if e["class_token"] is not None:
                    for P in parts:
                        for r, x in P["regions"].items():
                            if x["class_token"] == e["class_token"]:
                                reg[P["layer"]] = r
                items["domain"][d] = dict(
                    name=e["name"], kind=e["kind"], factor=f, hex=e["hex"], sections=e["sections"], region=reg,
                    comp=[[int(k), s] for k, s in e["comp"]],
                    factor_label=_label(store, "factor", f) if f is not None else None,
                    label=_label(store, "domain", d), rejected=rejected.get(("domain", d), []), evidence_genes=ev)
    if kinds is not None:
        items = {k: v for k, v in items.items() if k in kinds or (k.startswith(L.REGION_PREFIX) and "region" in kinds)}
    pk = dict(name=store.get("name"), build=store.get("build"), round=round_no,
              marker_reference=dict(path=ref["path"], sha256=ref["sha256"], terms=len(ref["terms"])),
              universe=dict(n=len(uni), sha256=universe_sha(uni)),
              partitions={P["layer"]: dict(path=P["path"], key=P["key"], regions=len(P["regions"]),
                                           domains=len(P["domains"])) for P in parts},
              verdicts=str(Path(verdicts).resolve()) if verdicts else None,
              sources=dict(sources or {}),
              settings=dict(top=top, stage=stage, kinds=kinds, match="case-insensitive",
                            query="factor: top + specific genes; region: its own genes, else its factors' genes"),
              rules=["a name cites at least one gene from the item's evidence_genes, or it stays provisional",
                     "a gene outside the item's evidence_genes refuses the merge",
                     "round 0 names factors from genes only; region and domain labels start at round 1",
                     "'unknown' is a valid label",
                     "names stay draft until the user approves them"],
              items=items)
    unt = untestable(ref, uni)
    summary = dict(top=top, truncated={k: {"items": sum(1 for c in v if c), "of": len(v), "hits": sum(v)}
                                       for k, v in sorted(cut.items())},
                   untestable=unt, n_terms=len(ref["terms"]), ids=ids,
                   items={k: len(v) for k, v in items.items()})
    return pk, summary


def _order(s):
    s = str(s)
    return (0, int(s), "") if re.fullmatch(r"-?\d+", s) else (1, 0, s)


# ---------------------------------------------------------------- 5 merge

def proposals_to_labels(packets, proposals, approved=()):
    """Check a proposals document against its packets (module docstring, step 5) -> ({kind: {id: {label,
    confidence, evidence}}}, {kind: [ids left provisional]}). approved: factor ids the user approved (refused).
    Every error refuses together (MarkerRefError, exit 4)."""
    errs = []
    if not isinstance(proposals, dict) or not isinstance(proposals.get("proposals"), dict):
        raise MarkerRefError('proposals: {"name", "build", "round", "proposals": {kind: {id: {label, genes, ...}}}}')
    for k in ("name", "build", "round"):
        if proposals.get(k) != packets.get(k):
            errs.append(f"{k} {proposals.get(k)!r}, the packets are {packets.get(k)!r}")
    approved = {str(a) for a in approved}
    labels, prov = {}, {}
    for kind, ent in proposals["proposals"].items():
        if kind not in packets["items"]:
            errs.append(f"kind {kind!r} has no packet in round {packets.get('round')} (packets: "
                        f"{sorted(packets['items'])})")
            continue
        if not isinstance(ent, dict):
            errs.append(f"{kind}: an object of id -> proposal")
            continue
        for i, e in ent.items():
            it = packets["items"][kind].get(str(i))
            if it is None:
                errs.append(f"{kind} {i}: no packet")
                continue
            if not isinstance(e, dict) or set(e) - set(PROPOSAL_FIELDS):
                errs.append(f"{kind} {i}: a proposal is an object with fields {list(PROPOSAL_FIELDS)}")
                continue
            lab = e.get("label")
            if not isinstance(lab, str) or not lab.strip():
                errs.append(f"{kind} {i}: empty or missing label")
                continue
            if kind == "factor" and str(i) in approved:
                errs.append(f"{kind} {i}: approved by the user in the Names table (record a check with "
                            "--independent, or ask the user)")
                continue
            genes = e.get("genes", [])
            if not isinstance(genes, list) or not all(isinstance(g, str) and g.strip() for g in genes):
                errs.append(f"{kind} {i}: genes must be a list of gene names")
                continue
            ev = {g.upper(): g for g in it["evidence_genes"]}
            outside = [g for g in genes if g.strip().upper() not in ev]
            if outside:
                errs.append(f"{kind} {i}: cited gene(s) {outside[:6]} are not in its evidence_genes")
                continue
            cited = [ev[g.strip().upper()] for g in genes]
            conf = str(e.get("confidence") or "proposed").strip()
            if conf in RESERVED or conf.startswith(GATE):
                errs.append(f"{kind} {i}: confidence {conf!r} is reserved for the tools (names approve, the "
                            "anatomy gate, refits)")
                continue
            src = cell_list(e.get("sources"))
            piped = [f for f, v in (("term", e.get("term")), ("note", e.get("note"))) if "|" in str(v or "")]
            piped += ["sources"] if any("|" in s for s in src) else []
            if piped:                                   # evidence parts are split on " | "
                errs.append(f"{kind} {i}: '|' in {piped} (it separates the evidence parts)")
                continue
            if not cited:
                conf = PROVISIONAL
                prov.setdefault(kind, []).append(str(i))
            text = [f"genes: {', '.join(cited) if cited else 'none cited (provisional)'}"]
            if e.get("term"):
                text.append(f"term: {e['term']}")
            if src:
                text.append(f"sources: {'; '.join(src)}")
            if e.get("note"):
                text.append(f"note: {e['note']}")
            text.append(f"round {packets.get('round')}")
            labels.setdefault(kind, {})[str(i)] = dict(label=lab.strip(), confidence=conf, evidence=" | ".join(text))
    if errs:
        raise MarkerRefError("proposals: " + "; ".join(errs[:12]) + (f" (+{len(errs) - 12} more)"
                                                                     if len(errs) > 12 else ""))
    return labels, prov


def _read(v, what):
    if isinstance(v, dict):
        return v
    try:
        return json.loads(Path(v).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MarkerRefError(f"cannot read the {what} {v}: {e}") from e


def merge(store_path, packets, proposals, pass_no, independent=False, by=None, approved=(), build=None):
    """Merge an agent's proposals into the Labels store through labels.merge. packets / proposals: paths or dicts.
    The packets must be of the store's name and build (and of `build`, the current Catalog build, when given).
    Nothing is written when anything refuses. -> (coverage, provisional ids)."""
    pk, pr = _read(packets, "packets"), _read(proposals, "proposals")
    if not isinstance(pk, dict) or not isinstance(pk.get("items"), dict):
        raise MarkerRefError(f"{packets}: not a packets file (annotate packets)")
    st = L.load(store_path) if build is None else L._load_same_build(store_path, build)
    if pk.get("name") != st.get("name") or pk.get("build") != st.get("build"):
        raise MarkerRefError(f"packets of {pk.get('name')!r} build {pk.get('build')!r}, the store is "
                             f"{st.get('name')!r} build {st.get('build')!r}: write the packets again")
    held = st.get("partitions") or {}
    moved = [f"layer {lay!r}: the packets hold partition {(P or {}).get('key')}, the store {held.get(lay)}"
             for lay, P in sorted((pk.get("partitions") or {}).items())
             if not isinstance(P, dict) or P.get("key") != held.get(lay)]
    if moved:
        raise MarkerRefError("; ".join(moved) + " (the regions changed): write the packets again")
    # an independent check never replaces a label, so an approved factor may receive one
    labels, prov = proposals_to_labels(pk, pr, approved=() if independent else approved)
    if not labels:
        raise MarkerRefError("proposals: no proposal to merge")
    src = f"annotate packets merge, round {pk.get('round')}"
    if not isinstance(proposals, dict):
        src += f" ({Path(proposals).name})"
    cov = L.merge(store_path, {"name": st["name"], "build": st["build"], "labels": labels}, pass_no,
                  independent=independent, by=by, source=src, build=st["build"])
    return cov, prov
