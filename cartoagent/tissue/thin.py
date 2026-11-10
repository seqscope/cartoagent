"""Thin tier: small program domains on top of the large program domains of a coarse partition.

A coarse partition (`cartoagent domains partition`, or a tissue-domain kit or peel) keeps the large program domains:
contiguous areas of one dominant program above an area floor. Thin, coherent structures (sheaths, epithelia, vessel
walls, nerves, bone collars) fall under that floor or never dominate a hexagon. This module finds them as small
program domains ("thin units") and reports what it could not admit as fragment pools. Library only; the pipeline
command wires it. Ported from carto-ops `cartoops/thin_tier.py` (the registered rule of its preregistration,
Amendments 1-23); `p` below is the lattice pitch, measured from the hexagon centres.

Candidates are per-program membership components: hexagons whose posterior for program L is at least the C1 floor
(`c1_abs`) and at least `c1_enr` times L's mean posterior over the hexagon's Tissue section, outside the large
program domains labelled L, linked within 1.6 p, of at least `min_size` hexagons (no upper cap). Each candidate is
then tested:

  C1 coherence   mean posterior of L over the candidate >= c1_abs AND >= c1_enr x L's mean over its section
                 (with `enrichment_remainder`, over the rest of the section: Amendment 23 item 2, off by default).
  C2 third       L is not the label of either of the two most-contacted flanking large domains (an unlabelled
                 domain tests nothing; a candidate with no labelled flank passes C2 and C4 vacuously and is counted
                 in `admitted_flankless`).
  C3 shape       thin at any size: geodesic width <= c3_width hexagons (sites / (shortest-path length + 1) on the
                 candidate's own 1.6 p graph, link lengths in pitches rounded to 0.001); below the floor only: a
                 compact body (extent >= c3_len pitches) or an interface (>= c3_band of its hexagons within one
                 pitch of a large-domain boundary). Physical bars (c3_width_um, c3_extent_um, min_area_um2) are
                 divided by the measured pitch and snapped to a whole count within 0.1 %.
  C4 distinct    beta cosine of L to every flanking program < c4_cos.
  ownership      hexagons shared by admitted units go, as blocks, to the unit with the higher enrichment; a unit left
                 under min_size or under own_half_body of its body is dropped as `overlap`.
  zone pass      a second membership pass at zone_abs: a body at or above the floor, not thin, on a boundary,
                 passing C2/C4 with enrichment >= zone_enr is admitted as kind `zone`. With `zone_subfloor` (default
                 on) the same field also gives bodies below the floor and thin bodies at any size. One structure,
                 one unit: a zone-pass body sharing a hexagon with an admitted main-pass unit of its program is that
                 unit's `twin`, never a second unit; a twin whose every partner lost the ownership step is retried
                 once on the free hexagons (`twins_retried`).
  C5 nulls       labels permuted within strata of large-domain membership and Tissue section, AND a structure-
                 preserving shift null (each section's field translated inside itself by shift_um, at most
                 shift_frac x sqrt(section area), never under shift_min_um); n_null draws of each. A (program,
                 pass) field whose larger null maximum reaches c5_null of its observed admitted hexagons has its
                 units flagged `satellite` (the program labels a large domain in the same section) or `background`.

Fragment pools (proposals only, never units): main-pass membership components of frag_share x min_size up to the
minimum, kept on hexagons no unit owns and passing C1 (true field), C2 and C4, pooled per program over the slide. A
pool is proposed (`admitted` 1 in fragment_pools.tsv) when it reaches min_size and both nulls, pooled the same way,
stay under c5_null of it in every draw. With peel beds as the coarse map, coarse families
(`domains.coarse_families`) are written too.

Two entries:
  run(hexes, partition, beta, out_dir)            the Catalog route: a `domains partition` (PREFIX.assignments.tsv.gz,
                                                  one row per hexagon), theta from `molecules.load_hexes` (the same
                                                  rows) and beta from `Dataset.model_matrix`.
  run_results(results_inputs(prep_dir, model, kit_dir[, peel_rows, peel_beds]), out_dir, lattice_um)
                                                  a local punkst fit in a `fit prep` directory (hex.txt,
                                                  <model>.results.tsv, <model>.model.tsv) with a tissue-domain kit
                                                  (kit_report.txt, domain_map.npz) or peel beds as the coarse map.
`run_arrays` is the array entry both call. Report-only molecule columns (thin_units_extra.tsv,
fragment_pools_extra.tsv) use molecules per hexagon from the fit-prep hex.txt when one is given, else they read
"not measured"; they never change a decision or another output.

Values (docs/adr/0006-parameter-files.md): every gate above was set on one dataset (carto-ops registered them on a
Xenium 5K mouse pup at 18 um) and has no default here. Each comes from an explicit argument (a command flag) or a
Parameter file, module `thin_tier` (keys in PARAM_DOCS, the same keys as carto-ops' thin_tier.json profile fragment,
so a carto-ops profile directory reads unchanged); `sections.hexagon_gap_um` / `hexagon_min_mm2` split the slide into
Tissue sections. A missing value raises params.ParamsRequired (exit 4) before any output is written. Report-only
rungs and counts (c1_ladder, c5_ladder, sparse_mol, ring_hops, nn_draws) are optional: without them those columns
and summary keys read "not measured". Lattice geometry relative to the measured pitch stays in code (PHYSICAL: the
1.6 p link graph, the p / 3 dedup, the 0.9 p site merge, the 1.01 p on-tissue test, the 25 % pitch check, the hexagon
area sqrt(3)/2 p^2), as do the division guards and the 5 p alpha-shape radius of the GeoJSON (display).

Outputs in out_dir: candidates.tsv, thin_units.tsv, thin_assignments.tsv.gz, thin_units.geojson (CartoScope ROIs,
THIN.<name>/T###), thin_units_extra.tsv, fragment_pools.tsv, fragment_assignments.tsv.gz, fragment_pools_extra.tsv,
null_*.tsv (with nulls), coarse_family.tsv.gz (peel beds), summary.json (with `gates`) and thin.provenance.json.

Not ported (identity-only modes of carto-ops): argmax candidates (runs 1-4) with their elongation clause and the
enrichment-sensitivity rungs, --keep-index for deduplicating kits, legacy_constants, the flankless `surround` stand-in,
the file-name lattice parse and the hex-table + kit-assignments entry (replaced by the partition route).
"""
import csv
import gzip
import json
import logging
import math
import os
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from cartoagent import params as params_mod
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MOD = "thin_tier"
SECTIONS_MOD = "sections"
NM = "not measured"
PHYS = "phys"      # run_results' bar defaults: the Parameter file's physical bars (phys_*); None = per-lattice hexagon counts

_F, _I = float, int
_FL = "floatlist"

#: Every value this module reads (Parameter-file module `thin_tier`), with what it does and where carto-ops' value came
#: from. The class word leads, as docs/adr/0006-parameter-files.md asks; command help strings read these.
PARAM_DOCS = {
    "c1_abs": "DRAFT: C1 absolute coherence and membership floor (posterior share); carto-ops registered 0.15 on one "
              "Xenium 5K mouse pup at 18 um, never tuned against labelled controls",
    "c1_enr": "DRAFT: C1 enrichment over the program's section mean; carto-ops registered 4 (one pup). A program over "
              "1 / c1_enr of its section can never pass",
    "c3_width": "DRAFT: C3 thin width in hexagons (closed rings count double); carto-ops registered 4 at 18 um",
    "c3_len": "DRAFT: C3 compact-body extent in pitches; carto-ops registered 14 at 18 um",
    "c3_band": "DRAFT: C3 interface share of hexagons within one pitch of a boundary; carto-ops registered 0.5",
    "c4_cos": "DRAFT: C4 beta-cosine bar to every flanking program; carto-ops registered 0.6 (beta cosines depend on "
              "the panel: not comparable across panels)",
    "min_size": "DRAFT: candidate minimum in hexagons; carto-ops registered 20 at 18 um (~5,600 um2). Or give an area",
    "zone_abs": "DRAFT: zone-pass membership floor; carto-ops registered 0.10",
    "zone_enr": "DRAFT: zone-pass enrichment bar; carto-ops registered 50 (reachable only when K is well above 50)",
    "own_half_body": "DRAFT: ownership step: a unit left under this share of its body is dropped; carto-ops used 0.5",
    "frag_share": "DRAFT: a fragment holds at least this share of the unit minimum; carto-ops registered 0.15",
    "c5_null": "DRAFT: C5 background ratio (null maximum over observed; also the fragment-pool bar); carto-ops "
               "registered 0.2 (a fixed ratio over the maximum of n_null draws, not a p-value)",
    "shift_um": "DRAFT: shift-null translation length range [lo, hi] in micrometres; carto-ops used [1000, 3000]",
    "shift_frac": "DRAFT: a section's shift is at most this x sqrt(its area); carto-ops used 0.5",
    "shift_min_um": "DRAFT: the per-section shift cap is never under this (um); carto-ops used 300",
    "units_per_um": "DECLARED: coordinate units per tissue micrometre (1 for Catalog micrometres; the Expansion factor "
                    "of an expansion assay)",
    "phys_min_area_um2": "RULING: candidate minimum as an area on every lattice (carto-ops: 20 hexagons at 18 um = "
                         "5611.8 um2)",
    "phys_width_um": "RULING: C3 thin width in micrometres on every lattice (carto-ops: 72 = 4 hexagons at 18 um)",
    "phys_extent_um": "RULING: C3 compact extent in micrometres on every lattice (carto-ops: 252 = 14 pitches at 18 um)",
    "peel_map_min": "DRAFT: share of hexagons that must sit on a peel row within pitch / 2, else the run stops; "
                    "carto-ops used 0.9",
    "peel_link": "INHERITED: a peel bed's components are linked within this many pitches; carto-ops used 1.5",
    "pup_tissue_um2": "DECLARED: the reference tissue area of section_relative_min (experiment, off by default); "
                      "carto-ops used its pup's 1.74e8 um2",
    "ref_hex_area_um2": "PHYSICAL: the reference lattice's hexagon area for section_relative_min (carto-ops: 280.6 um2 "
                        "at 18 um)",
    "embed_frac": "DRAFT: experiment `embedded` (off by default): share of a body inside other programs' large "
                  "domains; carto-ops used 0.5",
    "c4_specific_min_fc": "DRAFT: experiment c4_specific_rank (off by default): a specific gene's fold change; "
                          "carto-ops used 2",
    "c1_ladder": "DRAFT, report-only and optional: C1 floors of the sensitivity ladder; carto-ops used [0.15, 0.10, 0.05]",
    "c5_ladder": "DRAFT, report-only and optional: C5 ratios of the sensitivity ladder; carto-ops used [0.1, 0.2, 0.33]",
    "sparse_mol": "DRAFT, report-only and optional: a hexagon under this many molecules is sparse; carto-ops used 10",
    "ring_hops": "DRAFT, report-only and optional: ring width (hexagon steps) of the fragment-pool contrast; carto-ops "
                 "used 2",
    "nn_draws": "DRAFT, report-only and optional: random placements per nearest-neighbour test; carto-ops used 200",
}

#: The Python type of each value: float, int, or a list of numbers (with its length; None = any length).
KINDS = {"c1_abs": _F, "c1_enr": _F, "c3_width": _F, "c3_len": _F, "c3_band": _F, "c4_cos": _F, "min_size": _I,
         "zone_abs": _F, "zone_enr": _F, "own_half_body": _F, "frag_share": _F, "c5_null": _F, "shift_um": (_FL, 2),
         "shift_frac": _F, "shift_min_um": _F, "units_per_um": _F, "phys_min_area_um2": _F, "phys_width_um": _F,
         "phys_extent_um": _F, "peel_map_min": _F, "peel_link": _F, "pup_tissue_um2": _F, "ref_hex_area_um2": _F,
         "embed_frac": _F, "c4_specific_min_fc": _F, "c1_ladder": (_FL, None), "c5_ladder": (_FL, None),
         "sparse_mol": _I, "ring_hops": _I, "nn_draws": _I}

CORE = ("c1_abs", "c1_enr", "c3_band", "c4_cos", "zone_abs", "zone_enr", "own_half_body", "frag_share")
NULL = ("c5_null", "shift_um", "shift_frac", "shift_min_um")
PHYS_KEYS = ("phys_min_area_um2", "phys_width_um", "phys_extent_um")
PEEL = ("peel_map_min", "peel_link")
SECTION_MIN = ("min_size", "frag_share", "pup_tissue_um2", "ref_hex_area_um2")
AUTO_SECTIONS = ("sections.hexagon_gap_um", "sections.hexagon_min_mm2")
OPTIONAL = ("c1_ladder", "c5_ladder", "sparse_mol", "ring_hops", "nn_draws")


class ThinError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


# ======================================================================== values (Parameter files)

def _coerce(module, key, v):
    """The value in the type the gate needs (a list of numbers, an int, a float); ParamsError (exit 4) otherwise."""
    kind = KINDS.get(key, _F) if module == MOD else _F
    label = f"{module}.{key}"
    if isinstance(kind, tuple):
        n = kind[1]
        if (not isinstance(v, (list, tuple)) or (n is not None and len(v) != n)
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)):
            raise params_mod.ParamsError(f"{label}: expected a list of {n or 'some'} numbers, got {v!r}")
        return [float(x) for x in v]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise params_mod.ParamsError(f"{label}: expected a number, got {v!r}")
    if kind is int:
        if float(v) != int(v):
            raise params_mod.ParamsError(f"{label}: expected a whole number, got {v!r}")
        return int(v)
    return float(v)


def _as_params(params):
    """A params.Params from: None (no Parameter file), a Params, a path or list of paths (Parameter files or carto-ops
    profile directories), or a dict {key: value} of thin_tier values (a nested {"sections": {...}} or {"thin_tier":
    {...}} entry goes to that module; values are DECLARED by the caller)."""
    if params is None:
        return params_mod.Params.none()
    if isinstance(params, params_mod.Params):
        return params
    if isinstance(params, (str, os.PathLike)):
        return params_mod.load([params])
    if isinstance(params, (list, tuple)):
        return params_mod.load(list(params))
    if isinstance(params, dict):
        data = {}
        for k, v in params.items():
            if k in (MOD, SECTIONS_MOD) and isinstance(v, dict):
                for kk, vv in v.items():
                    data.setdefault(k, {})[kk] = {"value": vv, "class": "DECLARED", "source": "caller"}
            else:
                data.setdefault(MOD, {})[k] = {"value": v, "class": "DECLARED", "source": "caller"}
        return params_mod.Params(["<caller>"], data)
    raise TypeError(f"params: a Params, a path, a list of paths or a dict, not {type(params).__name__}")


class ThinParams:
    """The thin tier's values, read through cartoagent.params on first use and cached. `overrides` are explicit
    arguments (command flags): a value that is not None wins over the Parameter files and is recorded as a flag.
    A key 'sections.<name>' reads module `sections`; every other key module `thin_tier`."""

    def __init__(self, params=None, overrides=None):
        self.P = _as_params(params)
        self.overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        self._cache = {}

    @classmethod
    def of(cls, params=None, overrides=None):
        """`params` itself when it is a ThinParams (extended by `overrides`), else a new ThinParams."""
        if isinstance(params, cls):
            ov = {k: v for k, v in (overrides or {}).items() if v is not None}
            if not ov:
                return params
            tp = cls(params.P, {**params.overrides, **ov})
            tp._cache = {k: v for k, v in params._cache.items() if k not in ov}
            return tp
        return cls(params, overrides)

    @staticmethod
    def _split(key):
        return tuple(key.split(".", 1)) if "." in key else (MOD, key)

    def _flag(self, key):
        v = self.overrides.get(key)
        return None if v is None else (f"--{self._split(key)[1].replace('_', '-')}", v)

    def __getitem__(self, key):
        if key not in self._cache:
            module, k = self._split(key)
            self._cache[key] = _coerce(module, k, self.P.get(module, k, flag=self._flag(key)))
        return self._cache[key]

    def optional(self, key):
        """The value, or None when neither an argument nor a Parameter file gives it (report-only values)."""
        if key not in self._cache:
            module, k = self._split(key)
            v = self.P.get(module, k, flag=self._flag(key), default=params_mod.UNMEASURED)
            self._cache[key] = None if params_mod.is_unmeasured(v) else _coerce(module, k, v)
        return self._cache[key]

    def need(self, *keys):
        """Read every key now (ParamsRequired, exit 4, names the first missing one): call before any work."""
        for k in keys:
            self[k]
        return self

    def cls(self, key):
        """The class word of a value already read (for the GATE log lines)."""
        module, k = self._split(key)
        for r in self.P.report():
            if r["module"] == module and r["key"] == k:
                return r.get("class") or "?"
        return "?"

    def report(self):
        return self.P.report()


def _gate(msg):
    """A gate report line in the log (never into an output file)."""
    log.info("GATE thin_tier.%s", msg)


# ======================================================================== lattice geometry

def dedupe(xy, tol):
    """Indices of the first hexagon per cluster of centres within tol (hexagon exports may carry near-duplicates)."""
    tree = cKDTree(xy)
    keep = np.ones(len(xy), bool)
    for i, j in tree.query_pairs(r=tol, output_type="ndarray"):
        if keep[i] and keep[j]:
            keep[max(i, j)] = False
    return np.where(keep)[0]


def lattice(xy):
    """(tree, nbr (N, 6), pitch) on deduplicated centres; pitch = median distance to the 6 nearest."""
    if len(xy) < 7:
        raise ThinError(f"{len(xy)} hexagons: the thin tier needs more than 6")
    tree = cKDTree(xy)
    d, nbr = tree.query(xy, k=7, workers=-1)
    return tree, nbr[:, 1:], float(np.median(d[:, 1:]))


def _components(m, pairs):
    """Connected components of the rows where m is True, linked by `pairs` (-1 elsewhere is left to the caller)."""
    ok = m[pairs[:, 0]] & m[pairs[:, 1]]
    same = pairs[ok]
    G = csr_matrix((np.ones(len(same)), (same[:, 0], same[:, 1])), shape=(len(m),) * 2)
    return connected_components(G, directed=False)[1]


def pair_graph(tree, pitch):
    """(indptr, indices): the symmetric graph of all centre pairs within 1.6 p, the graph every candidate is built on."""
    pairs = tree.query_pairs(r=pitch * 1.6, output_type="ndarray")
    n = tree.n
    a = np.r_[pairs[:, 0], pairs[:, 1]]
    b = np.r_[pairs[:, 1], pairs[:, 0]]
    o = np.argsort(a, kind="stable")
    return np.r_[0, np.cumsum(np.bincount(a, minlength=n))], b[o]


def geodesic_width(idx, adj, loc, xy, pitch):
    """sites / (geodesic length + 1) inside the component, on the component's own 1.6 p pair graph. The length is a
    double-sweep shortest path with links weighted by their length in pitches (rounded to 0.001, so a clean lattice
    gives exact hop counts); sites = centres after merging those within 0.9 p (one per lattice site). A w-wide ribbon
    scores ~w (a closed ring ~2w); a compact body of n sites ~0.6-0.9 sqrt(n). adj = pair_graph(...); loc is a
    reusable N-long int array of -1 (global -> local index)."""
    ip, ix = adj
    n = len(idx)
    loc[idx] = np.arange(n)
    st, ln = ip[idx], ip[idx + 1] - ip[idx]
    flat = np.repeat(st - np.r_[0, np.cumsum(ln)[:-1]], ln) + np.arange(int(ln.sum()))
    col = loc[ix[flat]]
    row = np.repeat(np.arange(n), ln)
    keep = col >= 0
    row, col = row[keep], col[keep]
    loc[idx] = -1
    w = np.round(np.hypot(*(xy[idx[row]] - xy[idx[col]]).T) / pitch, 3)
    G = csr_matrix((w, (row, col)), shape=(n, n))
    d0 = dijkstra(G, directed=False, indices=0)
    a = int(np.argmax(np.where(np.isfinite(d0), d0, -1)))
    d1 = dijkstra(G, directed=False, indices=a)
    L = float(np.max(d1[np.isfinite(d1)]))
    L = float(round(L)) if abs(L - round(L)) <= 1e-6 * max(1.0, L) else L   # float noise must not move a tie
    sites = len(dedupe(xy[idx], 0.9 * pitch)) if n > 1 else n
    return sites / (L + 1)


# ======================================================================== candidates and scoring

def soft_candidates(P, coarse_dom, coarse_lab, tree, pitch, bg, abs_floor, min_size, c1_enr, sec=None, frags=None,
                    frag_min=None, remainder=False):
    """Per-program membership components. A hexagon belongs to program L's field when P[:, L] >= abs_floor and
    P[:, L] >= c1_enr x L's mean over its section (bg (S, F); sec (N,) section per hexagon, None = one section),
    outside large domains labelled L. Yields (idx, L) for components of >= min_size hexagons. frags: a list that
    collects components of frag_min .. min_size - 1 hexagons as (idx, L). remainder (Amendment 23 item 2 with its
    membership rule): each component of the absolute-floor field keeps the hexagons at >= c1_enr x the program's mean
    over its section MINUS that component; separate pieces of one program still count each other."""
    pairs = tree.query_pairs(r=pitch * 1.6, output_type="ndarray")
    labs = np.asarray(coarse_lab, dtype=int)            # int whatever the caller built (an empty layer arrives as float)
    own = (np.where(coarse_dom >= 0, labs[np.maximum(coarse_dom, 0)], -1) if len(labs)
           else np.full(len(coarse_dom), -1))           # a section with no large domain: nothing is 'own'
    lo = min_size if frags is None else frag_min
    if remainder:
        sec0 = np.zeros(len(P), np.int64) if sec is None else np.asarray(sec, np.int64)
        S = int(sec0.max()) + 1 if len(sec0) else 1
        sn = np.bincount(sec0, minlength=S).astype(np.float64)
    for L in range(P.shape[1]):
        if remainder:
            m = (P[:, L] >= abs_floor) & (own != L)
            if m.sum() < lo:
                continue
            m = _remainder_field(P[:, L], m, sec0, sn, S, pairs, c1_enr)
        else:
            m = (P[:, L] >= abs_floor) & (P[:, L] >= c1_enr * (bg[0, L] if sec is None else bg[sec, L])) & (own != L)
        if m.sum() < lo:
            continue
        comp = _components(m, pairs)
        comp[~m] = -1
        size = np.bincount(comp[m])
        for c in np.where(size >= min_size)[0]:
            yield np.where(comp == c)[0], L
        if frags is not None:              # grouped by sorting: a speckled program has thousands of small components
            im = np.where(m)[0]
            im = im[np.argsort(comp[im], kind="stable")]
            st = np.r_[0, np.cumsum(size)]
            for c in np.where((size >= frag_min) & (size < min_size))[0]:
                frags.append((im[st[c]:st[c + 1]], L))


def _remainder_field(p, m, sec0, sn, S, pairs, c1_enr):
    """Within each 1.6 p component of the field m, keep the hexagons with p >= c1_enr x the mean of p over the
    hexagon's section minus that component (floor 1e-6, as the whole-section reference)."""
    comp = _components(m, pairs)
    ssum = np.bincount(sec0, weights=p.astype(np.float64), minlength=S)
    im = np.where(m)[0]
    key = comp[im] * S + sec0[im]                                     # (component, section) cells of the field
    u, inv = np.unique(key, return_inverse=True)
    inv = inv.reshape(-1)
    csum = np.bincount(inv, weights=p[im].astype(np.float64))
    cn = np.bincount(inv).astype(np.float64)
    us = u % S
    rest = sn[us] - cn
    ref = np.where(rest > 0, (ssum[us] - csum) / np.maximum(rest, 1), 0.0)
    keep = np.zeros(len(m), bool)
    keep[im] = p[im] >= c1_enr * np.maximum(ref, 1e-6)[inv]
    return keep


def score(xy, P, coarse_dom, coarse_lab, nbr, tree, pitch, floor, cos, band=None, Pcand=None, min_size=None,
          c1_abs=None, zone_pass=True, c3_width=None, c3_len=None, units_per_um=None, zone_subfloor=False, adj=None,
          sec=None, frag_out=None, frag_min=None, enrichment_remainder=False, *, embedded=False, c4_bar=None,
          params=None):
    """Score every candidate -> (units, comp, band): units is a list of dicts (C1-C4, kind, admitted, ...), comp (N,)
    the admitted unit id of each hexagon (-1 none), band (N,) within one pitch of a large-domain boundary.

    coarse_dom (N,) large domain per hexagon (-1 none); coarse_lab (n_dom,) its program column (-1 = unlabelled: a
    flank that tests nothing). Pcand: the field the CANDIDATES are drawn from (the nulls' scrambled field); C1 is
    always measured on the true P. zone_subfloor defaults to off here (the Amendment 1-16 zone pass); run_arrays
    turns it on. sec (N,) section per hexagon (None = one section): every enrichment is against the program's mean
    in the candidate's own section. frag_out: a list that receives the fragments (program_col, idx, sec).
    enrichment_remainder: enrichments against the rest of the section. c4_bar: the C4 bar (default c4_cos).
    Values left None come from `params` (a ThinParams, Params, path or dict; module thin_tier)."""
    tp = ThinParams.of(params)
    C1_ENR, C3_BAND, ZONE_ABS, ZONE_ENR, HALF = (tp["c1_enr"], tp["c3_band"], tp["zone_abs"], tp["zone_enr"],
                                                 tp["own_half_body"])
    units_per_um = tp["units_per_um"] if units_per_um is None else float(units_per_um)
    c4_bar = tp["c4_cos"] if c4_bar is None else float(c4_bar)
    min_size = tp["min_size"] if min_size is None else int(min_size)
    c1_abs = tp["c1_abs"] if c1_abs is None else float(c1_abs)
    c3_width = tp["c3_width"] if c3_width is None else float(c3_width)
    c3_len = tp["c3_len"] if c3_len is None else float(c3_len)
    embed_frac = tp["embed_frac"] if embedded else None
    if frag_out is not None and frag_min is None:
        frag_min = max(2, int(np.ceil(round(tp["frag_share"] * min_size, 6))))
    N = len(xy)
    labs = np.asarray(coarse_lab, dtype=int)
    if band is None:
        diff = coarse_dom[nbr] != coarse_dom[:, None]
        bnd = diff.any(1)
        band = bnd | bnd[nbr].any(1)       # within one pitch of a boundary
    loc = -np.ones(N, int)
    adj = pair_graph(tree, pitch) if adj is None else adj
    S = 1 if sec is None else int(sec.max()) + 1
    bg = (np.maximum(P.mean(0), 1e-6)[None] if S == 1
          else np.stack([np.maximum(P[sec == s].mean(0), 1e-6) for s in range(S)]))
    sec_ = None if S == 1 else sec
    sec_of = (lambda idx: 0) if S == 1 else (lambda idx: int(np.bincount(sec[idx]).argmax()))
    if enrichment_remainder:               # the reference is the section minus the candidate's hexagons in it
        sec0 = np.zeros(N, int) if S == 1 else sec
        ssum = (P.sum(0, dtype=np.float64)[None] if S == 1
                else np.stack([P[sec0 == s].sum(0, dtype=np.float64) for s in range(S)]))
        sn = np.bincount(sec0, minlength=S)

        def ref(idx, su, L):
            ins = idx[sec0[idx] == su]
            rest = sn[su] - len(ins)
            return max((ssum[su, L] - float(P[ins, L].sum(dtype=np.float64))) / rest, 1e-6) if rest > 0 else 1e-6
    else:
        def ref(idx, su, L):
            return bg[su, L]
    frags = [] if frag_out is not None else None
    Pc = P if Pcand is None else Pcand
    comp = -np.ones(N, int)                # filled after overlap resolution
    cands = [(idx, L, False) for idx, L in soft_candidates(Pc, coarse_dom, coarse_lab, tree, pitch, bg, c1_abs,
                                                            min_size, C1_ENR, sec=sec_, frags=frags,
                                                            frag_min=frag_min, remainder=enrichment_remainder)]
    if zone_pass:                          # the zone pass: bodies from the relaxed membership field (at every c1_abs)
        zmin = min_size if zone_subfloor else floor
        cands += [(idx, L, True) for idx, L in soft_candidates(Pc, coarse_dom, coarse_lab, tree, pitch, bg, ZONE_ABS,
                                                                min_size, C1_ENR, sec=sec_,
                                                                remainder=enrichment_remainder)
                  if len(idx) >= zmin]
    out = []
    inn = np.zeros(N, bool)
    for idx, L, zpass in cands:
        coh = float(P[idx, L].mean())
        ext = float(np.hypot(np.ptp(xy[idx, 0]), np.ptp(xy[idx, 1])))
        inn[idx] = True
        nb = nbr[idx].ravel()
        out_all = nb[~inn[nb]]
        inn[idx] = False
        outside = out_all[coarse_dom[out_all] >= 0]
        fl = np.bincount(coarse_dom[outside]) if len(outside) else np.array([])
        flanks = [int(f) for f in np.argsort(-fl)[:2] if fl[f] > 0]
        fl_lab = [int(labs[f]) for f in flanks if labs[f] >= 0]
        flank_src = "domain" if fl_lab else ("domain-unlabelled" if flanks else "")
        bandfrac = float(band[idx].mean())
        width = geodesic_width(idx, adj, loc, xy, pitch)
        thin = width <= c3_width                       # thin at any size; below the floor also compact or interface
        sub = len(idx) < floor
        compact = sub and ext >= c3_len * pitch
        interface = sub and bandfrac >= C3_BAND
        zone = zpass and (not sub) and (not thin) and bandfrac >= C3_BAND
        if zpass and not zone_subfloor:
            thin = compact = interface = False
        emb = False
        if embedded and not sub and not (thin or zone):   # experiment: a body inside OTHER programs' large domains
            cd = coarse_dom[idx]
            inside = cd >= 0
            emb = bool(inside.any() and ((labs[cd[inside]] != L) & (labs[cd[inside]] >= 0)).sum()
                       >= embed_frac * len(idx))
        c3 = thin or compact or interface or zone or emb
        kind = ("thin" if thin else ("interface" if interface else ("zone" if zone else
                ("embedded" if emb else "compact"))))
        maxcos = max((float(cos[L, f]) for f in fl_lab), default=0.0)
        su = sec_of(idx)
        enr = float(coh / ref(idx, su, L))
        c1 = (coh >= ZONE_ABS and enr >= ZONE_ENR) if zpass else (coh >= c1_abs and enr >= C1_ENR)
        c2, c4 = L not in fl_lab, maxcos < c4_bar
        attach = -1
        if not c2 and flank_src == "domain":
            attach = next(f for f in flanks if labs[f] == L)
        out.append(dict(comp=len(out), program_col=L, size=int(len(idx)), extent_um=round(ext / units_per_um, 1),
                        coherence=round(coh, 3), enrichment=round(enr, 2), attach=attach,
                        cx=round(float(xy[idx, 0].mean()), 1), cy=round(float(xy[idx, 1].mean()), 1),
                        width=round(width, 2), kind=kind, band_frac=round(bandfrac, 2), flank_cols=fl_lab,
                        flank_src=flank_src, max_cos=round(maxcos, 3), C1=bool(c1), C2=bool(c2), C3=bool(c3),
                        C4=bool(c4), admitted=bool(c1 and c2 and c3 and c4), idx=idx, zpass=bool(zpass), twin=False,
                        sec=su))
    for u in out:
        u["size_pre"] = u["size"]
    if zone_subfloor:                      # one structure, one unit: a would-be-admitted zone-pass body sharing a hexagon
        cover = {}                         # with an admitted main-pass unit of its program is that unit's twin
        for u in out:
            if u["admitted"] and not u["zpass"]:
                cover.setdefault(u["program_col"], []).append(u["idx"])
        cover = {L: np.concatenate(v) for L, v in cover.items()}
        for u in out:
            if u["admitted"] and u["zpass"] and u["program_col"] in cover and np.isin(u["idx"], cover[u["program_col"]]).any():
                u["twin"] = True
                u["admitted"] = False
    # overlaps between admitted units: greedy block claim in descending enrichment (the rarer, more specific program
    # keeps every hexagon it claims; the other keeps the remainder)
    for u in sorted((u for u in out if u["admitted"]), key=lambda u: -u["enrichment"]):
        i = u["idx"]
        free = i[comp[i] < 0]
        comp[free] = u["comp"]
        u["size"] = int(len(free))
        if u["size"] < min_size or u["size"] < HALF * u["size_pre"]:      # a unit that lost half its body is not that unit
            u["admitted"] = False
            u["overlap"] = True
            comp[free] = -1
    if zone_subfloor:                      # a twin whose every main-pass partner lost the step above: one retry on the free hexagons
        for u in sorted((u for u in out if u["twin"]), key=lambda u: -u["enrichment"]):
            L = u["program_col"]
            if any(v["admitted"] and not v["zpass"] and v["program_col"] == L and np.isin(v["idx"], u["idx"]).any()
                   for v in out):
                continue
            i = u["idx"]
            free = i[comp[i] < 0]
            u["twin"] = False
            u["twin_retried"] = True
            u["size"] = int(len(free))
            if u["size"] >= min_size and u["size"] >= HALF * u["size_pre"]:
                comp[free] = u["comp"]
                u["admitted"] = True
            else:
                u["overlap"] = True
    for idx, L in (frags or []):           # fragments on the hexagons no admitted unit owns
        free = idx[comp[idx] < 0]
        if len(free) < frag_min:
            continue
        coh = float(P[free, L].mean())
        su = sec_of(free)
        if not (coh >= c1_abs and coh / ref(free, su, L) >= C1_ENR):
            continue
        inn[free] = True
        nb = nbr[free].ravel()
        out_all = nb[~inn[nb]]
        inn[free] = False
        outside = out_all[coarse_dom[out_all] >= 0]
        fl = np.bincount(coarse_dom[outside]) if len(outside) else np.array([])
        fl_lab = [int(labs[f]) for f in np.argsort(-fl)[:2] if fl[f] > 0 and labs[f] >= 0]
        if L in fl_lab or max((float(cos[L, f]) for f in fl_lab), default=0.0) >= c4_bar:
            continue
        frag_out.append(dict(program_col=L, idx=free, sec=su))
    # pieces: connected components of each unit's final hexagons on the 1.6 p lattice
    pairs = tree.query_pairs(r=pitch * 1.6, output_type="ndarray")
    ok = (comp[pairs[:, 0]] >= 0) & (comp[pairs[:, 0]] == comp[pairs[:, 1]])
    e = pairs[ok]
    lab = connected_components(csr_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(N, N)), directed=False)[1]
    owned = np.where(comp >= 0)[0]
    keyc = comp[owned].astype(np.int64) * (N + 1) + lab[owned]
    npieces = {int(c): int(len(np.unique(keyc[comp[owned] == c]))) for c in np.unique(comp[owned])}
    for u in out:
        u["pieces"] = npieces.get(u["comp"], 0) if u["admitted"] else 0
    for u in out:
        if not u["admitted"]:
            del u["idx"]
    return out, comp, band


# ======================================================================== beta cosines

def beta_cosines(B, specific_rank=None, min_fc=None):
    """Factor x factor cosine of the columns of B (genes x factors pseudo-counts). specific_rank (experiment): each
    pair's cosine over the union of the two programs' top-`specific_rank` genes by fold change P(g|k) / mean P(g|other)
    that also reach min_fc, so abundant genes two adjacent tissues share do not make their programs look alike; no
    specific gene in either -> the whole-profile cosine (no distinguishing gene is not evidence of distinctness)."""
    B = np.asarray(B, dtype=np.float64)
    Bw = B / np.maximum(np.linalg.norm(B, axis=0, keepdims=True), 1e-12)
    full = Bw.T @ Bw
    if not specific_rank:
        return full
    Bn = B / np.maximum(B.sum(0, keepdims=True), 1e-300)
    F = Bn.shape[1]
    fc = Bn / np.maximum((Bn.sum(1, keepdims=True) - Bn) / max(F - 1, 1), 1e-300)
    top = [{g for g in np.argsort(-fc[:, k])[:int(specific_rank)].tolist() if fc[g, k] >= min_fc} for k in range(F)]
    cos = full.copy()
    for k in range(F):
        for f in range(k + 1, F):
            g = sorted(top[k] | top[f])
            if not g:
                continue                   # nothing distinguishes them: keep the whole-profile cosine
            a, b = B[g, k], B[g, f]
            cos[k, f] = cos[f, k] = float(a @ b / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-300))
    return cos


def read_model_cos(path, K, specific_rank=None, *, params=None):
    """Beta cosines from a punkst model.tsv (hexgrid.read_model: the K factor columns in file order). The value
    c4_specific_min_fc is read only with specific_rank."""
    from cartoagent import hexgrid
    min_fc = ThinParams.of(params)["c4_specific_min_fc"] if specific_rank else None
    return beta_cosines(hexgrid.read_model(path, K)[1], specific_rank, min_fc)


def model_cos(beta, factor_ids, specific_rank=None, *, params=None):
    """Beta cosines in factor_ids order from Dataset.model_matrix (genes x factors DataFrame with factor-id columns)
    or a (genes, F) array already in that order."""
    min_fc = ThinParams.of(params)["c4_specific_min_fc"] if specific_rank else None
    if hasattr(beta, "columns"):
        cols = {int(c): c for c in beta.columns if str(c).lstrip("-").isdigit()}
        miss = [int(f) for f in factor_ids if int(f) not in cols]
        if miss:
            raise ThinError(f"the model matrix lacks factor(s) {miss[:10]} of the hexagon table: a different model?")
        B = beta[[cols[int(f)] for f in factor_ids]].to_numpy(np.float64)
    else:
        B = np.asarray(beta, np.float64)
        if B.ndim != 2 or B.shape[1] != len(factor_ids):
            raise ThinError(f"beta has shape {B.shape}, expected (genes, {len(factor_ids)})")
    return beta_cosines(B, specific_rank, min_fc)


# ======================================================================== small helpers

def read_sections(arg):
    """A sections argument: 'auto' (sections.hexagon_sections), 'none' (one section) or a file of one integer
    section id per row of the input table, in its row order."""
    if arg in ("auto", "none"):
        return None if arg == "none" else "auto"
    return np.loadtxt(arg, dtype=int, ndmin=1)


def positive_float(v):
    """argparse type: a finite number > 0 (a zero or negative units_per_um would divide by zero or flip distances)."""
    import argparse
    x = float(v)
    if not math.isfinite(x) or x <= 0:
        raise argparse.ArgumentTypeError(f"must be a finite number > 0, got {v}")
    return x


def _names(names):
    return {int(k): str(v) for k, v in (names or {}).items() if v}


# ======================================================================== the Catalog route: a domains partition

def _partition_prefix(partition):
    p = str(partition)
    for suf in (".assignments.tsv.gz", ".metrics.json"):
        if p.endswith(suf):
            return p[:-len(suf)]
    return p


def run(hexes, partition, beta, out_dir, floor=None, names=None, n_null=0, seed=0, source="", lattice_um=None,
        units_per_um=None, sections="auto", prep_dir=None, min_size=None, min_area_um2=None, c1_abs=None,
        zone_pass=True, c3_width_um=None, c3_extent_um=None, zone_subfloor=True, enrichment_remainder=False,
        c4_specific_rank=None, *, params=None, **experiments):
    """The thin tier on a `domains partition` of a Catalog model.

    hexes: the model's hexagons from `molecules.load_hexes` (the frame the partition was built from: same rows, same
    order), or None to take theta from the partition's own posterior columns. partition: the partition PREFIX (or its
    .assignments.tsv.gz). beta: `Dataset.model_matrix(model)` (genes x factors). floor: the partition's floor
    (default: its metrics.json min_hex). Large domains = the partition's domains (domain 0 = under the floor), each
    labelled by the majority of its `factor` column (assignments-majority). The partition must be this model's: the
    same factor columns and every hexagon's own top factor equal to the hexagon table's. Molecules (report-only): a
    fit-prep directory's hex.txt joined to the partition hexagons (prep_dir), else the partition's n_mol column, else
    "not measured". names: {factor id: name} for the name columns (pass approved Runbook names; drafts only when the
    caller says so). Other arguments: run_arrays."""
    from cartoagent import domains as D
    from cartoagent import hexgrid
    tp = ThinParams.of(params, {"c1_abs": c1_abs, "units_per_um": units_per_um})
    tp.need(*_run_groups(tp, n_null, sections, min_size, min_area_um2, c3_width_um, c3_extent_um,
                         experiments.get("section_relative_min", False), experiments.get("embedded", False)))
    if c4_specific_rank:
        tp.need("c4_specific_min_fc")
    prefix = _partition_prefix(partition)
    fp = D.paths(prefix)
    df, Pt, fids_t = D.read_assignments(fp["assignments"])
    if floor is None:
        if not fp["metrics"].exists():
            raise ThinError(f"{fp['metrics']} not found: pass the partition's floor (min_hex) explicitly")
        floor = json.loads(fp["metrics"].read_text()).get("min_hex")
        if floor is None:
            raise ThinError(f"{fp['metrics']} records no min_hex: pass the partition's floor explicitly")
    floor = int(floor)
    xy_t = df[["x", "y"]].to_numpy(np.float64)
    if hexes is not None:
        h = hexes.reset_index(drop=True)
        xy0, P0, fids, lab0 = D.hex_arrays(h)
        if len(xy0) != len(xy_t):
            raise ThinError(f"the partition has {len(xy_t)} rows, the hexagon table {len(xy0)}: not the table it was "
                            "built from (same model, same region)")
        tol = hexgrid.sample_pitch(xy0) / 4          # row-aligned; the partition writes 5 significant digits
        bad = int((np.abs(xy_t - xy0) > tol).any(1).sum())
        if bad:
            raise ThinError(f"partition coordinates differ from the hexagon table on {bad} rows: a different lattice or "
                            "region")
        if len(fids) != len(fids_t) or (np.asarray(fids) != np.asarray(fids_t)).any():
            raise ThinError("the partition's factor columns differ from the hexagon table's: a different model")
        top_t = df["topK"].to_numpy().astype(np.int64)
        agree = float(np.mean(top_t == np.asarray(fids)[lab0]))
        if agree < 1.0:
            raise ThinError(f"the partition's topK agrees with the hexagon table on {agree:.1%} of rows: a different "
                            "model's partition")
        theta_source = "molecules.load_hexes"
    else:
        xy0, P0, fids = xy_t, Pt, fids_t
        theta_source = f"{fp['assignments'].name} posterior columns"
    fids = np.asarray(fids)
    col_of = {int(f): i for i, f in enumerate(fids)}
    cos = model_cos(beta, fids, c4_specific_rank, params=tp)
    mol0, mol_source = None, NM
    _, _, pitch0 = lattice(xy0)
    if prep_dir is not None:
        mol0, share = D.prep_counts(prep_dir, xy0[:, 0], xy0[:, 1], pitch0)
        mol_source = f"fit prep {prep_dir} hex.txt (share of molecules joined {share:.4f})"
    elif "n_mol" in df.columns:
        import pandas as pd
        nm = pd.to_numeric(df["n_mol"], errors="coerce")
        if nm.notna().all():
            mol0, mol_source = nm.to_numpy(np.float64), "the partition's n_mol column"
    keep = dedupe(xy0, pitch0 / 3.0)
    if not (isinstance(sections, str) or sections is None):
        if len(sections) != len(xy0):
            raise ThinError(f"sections: {len(sections)} ids for {len(xy0)} partition rows")
        sections = np.asarray(sections)[keep]
    dom = df["domain"].to_numpy().astype(int)[keep] - 1                  # -1 = under the floor
    fac = df["factor"].to_numpy().astype(int)[keep]
    if any(int(f) not in col_of for f in np.unique(fac)):
        raise ThinError("the partition's factor column holds ids that are not factor columns")
    lab_hex = np.array([col_of[int(f)] for f in fac], dtype=int)
    n_dom = int(dom.max()) + 1 if len(dom) else 0
    coarse_lab = np.array([np.bincount(lab_hex[dom == d]).argmax() if (dom == d).any() else -1 for d in range(n_dom)],
                          dtype=int)
    if (coarse_lab < 0).any():
        raise ThinError(f"{int((coarse_lab < 0).sum())} partition domain(s) have no hexagon after deduplication")
    inputs = dict(partition=str(fp["assignments"]), theta=theta_source, beta="Dataset.model_matrix",
                  molecules=mol_source)
    summ = run_arrays(xy0[keep], P0[keep], fids, dom, coarse_lab, cos, floor, out_dir, names, n_null, seed, source,
                      min_size=min_size, min_area_um2=min_area_um2, units_per_um=units_per_um, c1_abs=c1_abs,
                      zone_pass=zone_pass, c3_width_um=c3_width_um, c3_extent_um=c3_extent_um,
                      coarse_label_rule="assignments-majority", zone_subfloor=zone_subfloor, lattice_um=lattice_um,
                      inputs=inputs, sections=sections, molecules=None if mol0 is None else mol0[keep],
                      mol_source=mol_source, enrichment_remainder=enrichment_remainder, params=tp,
                      _write_summary=False, **experiments)
    summ["c4_specific_rank"] = c4_specific_rank      # the experiment's setting (None = off), as run_results records it
    summ["gates"] = tp.report()
    _write_summary_files(out_dir, summ, inputs)
    return summ


# ======================================================================== the fit-prep route: results + kit / peel

def read_kit_report(kit_dir):
    """kit_report.txt of a tissue-domain kit as a dict of strings (key<TAB>value lines)."""
    p = Path(kit_dir) / "kit_report.txt"
    if not p.exists():
        raise ThinError(f"{p} not found: a kit directory holds kit_report.txt and domain_map.npz")
    with open(p) as fh:
        return dict(line.rstrip("\n").split("\t", 1) for line in fh if "\t" in line)


def hex_molecules(path, xy, tol=0.01):
    """Molecules per results row from a fit-prep hex.txt (col 1 x, col 2 y, col 4 molecules; no header), co-ordered
    with the results: a fit may drop hexagons, never reorder them, so rows are matched by walking both in order with
    coordinates within tol (hexgrid.join_tol). Every results row must find its hex row."""
    mol = np.empty(len(xy))
    i = 0
    with open(path) as fh:
        for line in fh:
            if i == len(xy):
                break
            p = line.split("\t", 5)
            if abs(float(p[1]) - xy[i, 0]) <= tol and abs(float(p[2]) - xy[i, 1]) <= tol:
                mol[i] = float(p[4])
                i += 1
    if i < len(xy):
        raise ThinError(f"{path}: results row {i} ({xy[i, 0]}, {xy[i, 1]}) has no hex row in order: the files are not "
                        "co-ordered")
    return mol


def peel_coarse(xy, lab0, pitch0, floor, peel_rows, peel_beds, *, params=None):
    """Peel beds as the coarse map. Each hexagon takes the bed of the nearest peel row within pitch / 2 (the share
    mapped must reach peel_map_min); stable beds only; a bed's components (linked within peel_link x pitch0) of >=
    floor hexagons are the large domains, each labelled by its modal top program (peel-majority).
    -> coarse_dom, coarse_lab, hb (bed per hexagon)."""
    tp = ThinParams.of(params).need(*PEEL)
    PEEL_MAP_MIN, PEEL_LINK = tp["peel_map_min"], tp["peel_link"]
    pz = np.load(peel_rows)
    pxy = np.column_stack([pz["x"], pz["y"]]).astype(float)
    pb = pz["bed"].astype(np.int64)
    with open(peel_beds) as fh:
        stable = {int(float(r["bed"])) for r in csv.DictReader(fh, delimiter="\t")
                  if float(r["bed"]) >= 0 and float(r["stable"]) == 1 and float(r["n_hex"]) > 0}
    _, _, pp = lattice(pxy)
    dd, ii = cKDTree(pxy).query(xy)
    hb = np.where(dd <= pp / 2, pb[ii], -1)
    share = float((dd <= pp / 2).mean())
    log.info("peel: pitch %.2f units; hexagons on a peel row within pitch/2 %.4f", pp, share)
    _gate(f"peel_map_min={PEEL_MAP_MIN} ({tp.cls('peel_map_min')}): mapped share {share:.4f} -> "
          f"{'refused' if share < PEEL_MAP_MIN else 'kept'}; {len(stable)} stable beds")
    if share < PEEL_MAP_MIN:
        raise ThinError(f"peel mapping share {share:.4f} is under thin_tier.peel_map_min {PEEL_MAP_MIN}: the peel rows "
                        "do not cover this fit")
    hb = np.where(np.isin(hb, list(stable)), hb, -1)
    pr = cKDTree(xy).query_pairs(r=PEEL_LINK * pitch0, output_type="ndarray")
    pr = pr[(hb[pr[:, 0]] == hb[pr[:, 1]]) & (hb[pr[:, 0]] >= 0)]
    _, comp = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(xy), len(xy))),
                                   directed=False)
    comp = np.where(hb >= 0, comp, -1)
    ids, cnt = np.unique(comp[comp >= 0], return_counts=True)
    coarse_dom = np.full(len(xy), -1, np.int64)
    for k, c in enumerate(ids[cnt >= floor]):
        coarse_dom[comp == c] = k
    n_dom = int(coarse_dom.max()) + 1
    coarse_lab = np.array([int(np.bincount(lab0[coarse_dom == d]).argmax()) for d in range(n_dom)], dtype=int)
    log.info("peel large domains %d from %d stable beds; hexagons in a domain %.4f", n_dom, len(stable),
             float((coarse_dom >= 0).mean()))
    return coarse_dom, coarse_lab, hb


def results_inputs(prep_dir, model, kit_dir, peel_rows=None, peel_beds=None, sections="auto", kit_filter=True, *,
                   params=None):
    """Read a local punkst fit in a `fit prep` directory (<model>.results.tsv, <model>.model.tsv, hex.txt) and its
    coarse map into the dict run_results takes (every per-hexagon array is row-aligned, so a caller may subset them
    together; PER_HEX names them). The kit (kit_report.txt: floor; domain_map.npz: x, y, dom per kit row, -1 = under
    the floor) is joined on coordinates rounded to hexgrid.coord_decimals(pitch) decimals; kit_filter (default)
    drops results rows the kit map lacks, otherwise they stay unassigned. Rows are deduplicated at pitch / 3. Coarse
    map: the kit's domains labelled by their mean posterior (mean-posterior), or with peel_rows (npz x, y, bed) +
    peel_beds (tsv bed, stable, n_hex) the peel beds (peel_coarse; peel-majority). Molecules per hexagon
    (report-only) come from hex.txt when it exists, else 'not measured'. sections: 'auto', None or one id per
    results row."""
    from cartoagent import hexgrid
    tp = ThinParams.of(params)
    if peel_rows:
        tp.need(*PEEL)
    if bool(peel_rows) != bool(peel_beds):
        raise ThinError("peel_rows and peel_beds go together")
    pp = hexgrid.prep_paths(prep_dir, model)
    for k in ("results", "model"):
        if not pp[k].exists():
            raise ThinError(f"{pp[k]} not found: a fit-prep directory holds <model>.results.tsv and <model>.model.tsv "
                            "(`cartoagent fit`)")
    kit = read_kit_report(kit_dir)
    floor = int(kit["floor"])
    log.info("kit floor %d, kit lattice %s um, kit n_hex %s", floor, kit.get("lattice_um"), kit.get("n_hex"))
    res = hexgrid.read_results(pp["results"])
    xy0, P0, factor_ids = res.xy, res.theta, res.factors
    lab0 = P0.argmax(1)
    log.info("fine results: %d hexagons x %d programs", len(xy0), P0.shape[1])
    praw = hexgrid.sample_pitch(xy0)       # the joins' tolerance and key decimals only
    if pp["hex"].exists():
        mol0, mol_source = hex_molecules(pp["hex"], xy0, tol=hexgrid.join_tol(praw)), str(pp["hex"])
    else:
        mol0, mol_source = None, NM
    if not (isinstance(sections, str) or sections is None):
        if len(sections) != len(xy0):
            raise ThinError(f"sections: {len(sections)} ids for {len(xy0)} results rows")
        sections = np.asarray(sections, dtype=int)
    mp = Path(kit_dir) / "domain_map.npz"
    if not mp.exists():
        raise ThinError(f"{mp} not found: a kit directory holds kit_report.txt and domain_map.npz")
    z = np.load(mp)
    kx, ky, kdom = z["x"].astype(float), z["y"].astype(float), z["dom"].astype(int)
    coarse0 = hexgrid.kit_key_join(xy0, kx, ky, kdom, missing=-2, decimals=hexgrid.coord_decimals(praw))
    miss = int((coarse0 == -2).sum())
    if kit_filter:
        log.info("kit join: %d matched, %d results rows not in the kit map (dropped)", len(xy0) - miss, miss)
        ok = coarse0 != -2
    else:
        log.info("kit join: %d matched, %d results rows not in the kit map (kept, unassigned)", len(xy0) - miss, miss)
        ok = np.ones(len(xy0), bool)
        coarse0 = np.where(coarse0 == -2, -1, coarse0)
    xy0, P0, lab0, coarse0 = xy0[ok], P0[ok], lab0[ok], coarse0[ok]
    _, _, pitch0 = lattice(xy0)
    keep = dedupe(xy0, pitch0 / 3.0)
    d = dict(xy=xy0[keep], P=P0[keep], lab0=lab0[keep], coarse_dom=coarse0[keep], factor_ids=factor_ids, floor=floor,
             pitch0=pitch0, dropped=miss if kit_filter else 0, kit_unmatched=miss, results=str(pp["results"]),
             model=str(pp["model"]), prep_dir=str(prep_dir), kit=str(kit_dir),
             mol=None if mol0 is None else mol0[ok][keep], mol_source=mol_source,
             sec=sections if isinstance(sections, str) or sections is None else sections[ok][keep], hb=None)
    log.info("deduped %d -> %d; raw pitch estimate %.2f units", int(ok.sum()), len(keep), pitch0)
    if peel_rows:
        d["coarse_dom"], d["coarse_lab"], d["hb"] = peel_coarse(d["xy"], d["lab0"], pitch0, floor, peel_rows,
                                                                peel_beds, params=tp)
        d["label_rule"] = "peel-majority"
        d["peel"] = [str(peel_rows), str(peel_beds)]
    else:
        P, cd = d["P"], d["coarse_dom"]
        n_dom = int(cd.max()) + 1
        d["coarse_lab"] = np.array([int(P[cd == k].mean(0).argmax()) if (cd == k).any() else -1 for k in range(n_dom)],
                                   dtype=int)
        d["label_rule"] = "mean-posterior"
    return d


PER_HEX = ("xy", "P", "lab0", "coarse_dom", "hb", "mol", "sec")   # the per-hexagon arrays of a results_inputs dict


def run_results(d, out_dir, lattice_um, units_per_um=None, c1_abs=None, zone_subfloor=True, n_null=20, seed=0,
                min_area_um2=PHYS, c3_width_um=PHYS, c3_extent_um=PHYS, source="", dataset="",
                enrichment_remainder=False, names=None, *, section_relative_min=False, embedded=False,
                c4_specific_rank=None, c4_coloc_bar=None, model_tsv=None, params=None):
    """The thin tier on a results_inputs dict: beta cosines from the fit's model.tsv (model_tsv overrides), run_arrays
    with the settings of record (sub-floor zone pass, the Parameter file's physical bars phys_* (PHYS; None = per-
    lattice hexagon counts), 20 draws of each null), then with peel beds the coarse families (domains.coarse_families:
    coarse_family.tsv.gz + summary keys). lattice_um: the fit's lattice, given explicitly (run_arrays refuses a pitch /
    units_per_um off by > 25 %)."""
    from cartoagent import domains as D
    from cartoagent import hexgrid
    tp = ThinParams.of(params, {"c1_abs": c1_abs, "units_per_um": units_per_um})
    phys = PHYS in (min_area_um2, c3_width_um, c3_extent_um)
    if phys:
        tp.need(*PHYS_KEYS)
    if c4_specific_rank:
        tp.need("c4_specific_min_fc")
    min_area_um2 = tp["phys_min_area_um2"] if min_area_um2 == PHYS else min_area_um2
    c3_width_um = tp["phys_width_um"] if c3_width_um == PHYS else c3_width_um
    c3_extent_um = tp["phys_extent_um"] if c3_extent_um == PHYS else c3_extent_um
    xy, P, factor_ids, coarse_dom, floor = d["xy"], d["P"], d["factor_ids"], d["coarse_dom"], d["floor"]
    inputs = dict(prep_dir=d.get("prep_dir"), results=d["results"], model=model_tsv or d["model"], kit=d.get("kit"),
                  peel=d.get("peel"), molecules=d.get("mol_source", NM if d["mol"] is None else "given"))
    groups = _run_groups(tp, n_null=n_null, sections=d["sec"], min_size=None, min_area_um2=min_area_um2,
                         c3_width_um=c3_width_um, c3_extent_um=c3_extent_um, section_relative_min=section_relative_min,
                         embedded=embedded)
    tp.need(*groups)                       # every value the run reads, before the model is read
    cos = read_model_cos(model_tsv or d["model"], P.shape[1], c4_specific_rank, params=tp)
    summ = run_arrays(xy, P, factor_ids, coarse_dom, d["coarse_lab"], cos, floor, out_dir, names, n_null, seed, source,
                      coarse_label_rule=d["label_rule"], zone_subfloor=zone_subfloor, lattice_um=float(lattice_um),
                      min_area_um2=min_area_um2, c3_width_um=c3_width_um, c3_extent_um=c3_extent_um,
                      sections=d["sec"], molecules=d["mol"], mol_source=inputs["molecules"],
                      enrichment_remainder=enrichment_remainder, section_relative_min=section_relative_min,
                      embedded=embedded, c4_coloc_bar=c4_coloc_bar, inputs=inputs, params=tp, _write_summary=False)
    summ.update(c4_specific_rank=c4_specific_rank, dataset=dataset, kit_floor=floor, fine_results=d["results"],
                dropped_results_rows=d["dropped"])
    if d["hb"] is not None:                # coarse families: domains representing a program their peel bed does not
        fam, no_bed = D.coarse_families(np.ascontiguousarray(P, dtype=np.float32), coarse_dom, d["hb"], tp["c1_abs"])
        summ["coarse_family_domains_without_bed"] = int(no_bed)
        dec = hexgrid.coord_decimals(float(d["pitch0"]), 3)
        with gzip.open(os.path.join(out_dir, "coarse_family.tsv.gz"), "wt") as fh:
            fh.write("x\ty\tprogram\n")
            for (x, y), f in zip(xy[fam >= 0], fam[fam >= 0]):
                fh.write(f"{x:.{dec}f}\t{y:.{dec}f}\t{int(factor_ids[f])}\n")
        summ["coarse_family_hex_by_program"] = {int(factor_ids[f]): int((fam == f).sum()) for f in np.unique(fam[fam >= 0])}
        log.info("coarse families: %s", summ["coarse_family_hex_by_program"])
    summ["gates"] = tp.report()
    _write_summary_files(out_dir, summ, inputs)
    return summ


# ======================================================================== the array entry

def _run_groups(tp, n_null, sections, min_size, min_area_um2, c3_width_um, c3_extent_um, section_relative_min,
                embedded):
    """The keys a run reads, so it can refuse before any work."""
    keys = list(CORE) + ["c1_abs", "units_per_um"]
    if min_size is None and min_area_um2 is None:
        keys.append("min_size")
    if c3_width_um is None:
        keys.append("c3_width")
    if c3_extent_um is None:
        keys.append("c3_len")
    if n_null:
        keys += NULL
    if section_relative_min:
        keys += SECTION_MIN
    if embedded:
        keys.append("embed_frac")
    if isinstance(sections, str) and sections == "auto":
        keys += AUTO_SECTIONS
    return keys


def _write_summary_files(out_dir, summary, inputs):
    from cartoagent import tools
    out = Path(out_dir)
    (out / "summary.json").write_text(json.dumps(tools.json_safe(summary), indent=1) + "\n")
    outputs = sorted(str(out / f) for f in os.listdir(out) if not f.endswith(".provenance.json"))
    tools.write_provenance(out / "thin", inputs=inputs or {}, outputs=outputs,
                           params={"gates": summary.get("gates", []),
                                   **{k: summary.get(k) for k in ("floor", "min_size", "c1_abs", "c3_width", "c3_len",
                                                                  "units_per_um", "pitch_um", "n_null", "seed",
                                                                  "zone_subfloor", "enrichment_reference")}})


def run_arrays(xy, P, factor_ids, coarse_dom, coarse_lab, cos, floor, out_dir, names=None, n_null=0, seed=0,
               source="", min_size=None, min_area_um2=None, units_per_um=None, c1_abs=None, zone_pass=True,
               c3_width_um=None, c3_extent_um=None, coarse_label_rule="caller", zone_subfloor=True, lattice_um=None,
               inputs=None, sections="auto", molecules=None, enrichment_remainder=False, section_relative_min=False,
               embedded=False, c4_coloc_bar=None, *, params=None, mol_source=None, _write_summary=True):
    """Array entry. xy (N, 2) deduplicated centres (dataset units); P (N, F) posteriors; factor_ids (F,); coarse_dom
    (N,) large domain per hexagon (-1 = none); coarse_lab (n_dom,) program column per large domain (-1 = unlabelled);
    cos (F, F) beta cosines; floor: the coarse map's floor in hexagons. names: {factor id: name}.

    units_per_um: coordinate units per micrometre (the shift null, the area / C3 conversions and the *_um fields are in
    micrometres). lattice_um: the lattice the data is known to have; the measured pitch / units_per_um must agree within
    25 %. sections: "auto" (sections.hexagon_sections: tissue apart by more than hexagon_gap_um of glass), an (N,)
    array of section ids >= 0 (non-contiguous ids are compacted inside; outputs keep the original ids), or None (one
    section). Per section: the programs' means, the permutation strata, the shift null and "a large domain elsewhere"
    (satellites). molecules (N,), optional and report-only: thin_units_extra.tsv / fragment_pools_extra.tsv molecule
    columns ("not measured" without it). Experiments (off by default): section_relative_min, embedded, c4_coloc_bar.
    Values left None come from `params` (module thin_tier); a missing one raises ParamsRequired (exit 4) before any
    output is written. Returns the summary dict (also in summary.json)."""
    from cartoagent import domains as D
    from cartoagent import hexgrid
    from cartoagent import roi as roimod
    from cartoagent.sections import hexagon_sections
    tp = ThinParams.of(params, {"c1_abs": c1_abs, "units_per_um": units_per_um})
    tp.need(*_run_groups(tp, n_null, sections, min_size, min_area_um2, c3_width_um, c3_extent_um,
                         section_relative_min, embedded))
    units_per_um, c1_abs = tp["units_per_um"], tp["c1_abs"]
    if not (math.isfinite(units_per_um) and units_per_um > 0):
        raise ThinError(f"units_per_um must be a finite number > 0, got {units_per_um}")
    log.info("PARAMS thin_tier: c1_abs %s (%s), c1_enr %s, c4_cos %s, zone %s/%s", c1_abs, tp.cls("c1_abs"),
             tp["c1_enr"], tp["c4_cos"], tp["zone_abs"], tp["zone_enr"])
    names = _names(names)
    xy = np.asarray(xy, np.float64)
    coarse_dom = np.asarray(coarse_dom).astype(int)
    n_dom = int(coarse_dom.max()) + 1 if len(coarse_dom) else 0
    P = np.ascontiguousarray(P, dtype=np.float32)
    factor_ids = np.asarray(factor_ids)
    tree, nbr, pitch = lattice(xy)
    pitch_um = pitch / units_per_um
    if lattice_um is not None and abs(pitch_um / float(lattice_um) - 1) > 0.25:
        raise ThinError(f"measured pitch {pitch:.2f} units = {pitch_um:.2f} um at units_per_um {units_per_um}, but the "
                        f"lattice is {lattice_um} um: set units_per_um (or the declared lattice) for this dataset")

    def snap(x):                           # a physical bar within 0.1 % of a whole count is that count
        return float(round(x)) if abs(x - round(x)) <= 1e-3 * max(1.0, abs(x)) else float(x)
    if min_area_um2 is not None:           # rounded UP: never under the area asked
        min_size = max(1, int(np.ceil(snap(min_area_um2 / ((3 ** 0.5 / 2) * pitch_um ** 2)))))
    min_size = tp["min_size"] if min_size is None else int(min_size)
    c3_width = tp["c3_width"] if c3_width_um is None else snap(float(c3_width_um) / pitch_um)
    c3_len = tp["c3_len"] if c3_extent_um is None else snap(float(c3_extent_um) / pitch_um)
    cl = np.asarray(coarse_lab, dtype=float) if len(coarse_lab) else np.zeros(0)
    if cl.ndim != 1 or len(cl) != n_dom:
        raise ThinError(f"coarse_lab must be one label per large domain ({n_dom}), got shape {cl.shape}")
    if not (np.isfinite(cl).all() and (cl == np.round(cl)).all() and ((cl >= -1) & (cl < P.shape[1])).all()):
        raise ThinError("coarse_lab must hold whole program columns in [0, F) or -1 for an unlabelled domain")
    coarse_lab = cl.astype(int)
    zone_subfloor = bool(zone_subfloor and zone_pass)                     # inert without the zone pass: record what ran
    if isinstance(sections, str):
        if sections != "auto":
            raise ThinError(f"sections must be 'auto', an array of section ids or None, not {sections!r}")
        small = tp.optional("sections.hexagon_small_slide_share")
        sec = hexagon_sections(xy / units_per_um, pitch_um, gap_um=tp["sections.hexagon_gap_um"],
                               min_mm2=tp["sections.hexagon_min_mm2"], small_slide_share=small)
    else:
        sec = np.zeros(len(xy), int) if sections is None else np.asarray(sections, dtype=int)
    if len(sec) != len(xy) or sec.min() < 0:
        raise ThinError("sections: one id >= 0 per hexagon")
    sec_ids, sec = np.unique(sec, return_inverse=True)   # ids a filter left non-contiguous: compacted inside, outputs
    sec = sec.reshape(-1).astype(int)                     # carry the original id sec_ids[s]
    S = len(sec_ids)
    sec_ix = [np.where(sec == s)[0] for s in range(S)]

    def sid(s):
        return int(sec_ids[s])
    hexarea_um2 = (3 ** 0.5 / 2) * pitch_um ** 2
    if n_null:
        SHIFT_UM, SHIFT_MIN_UM, SHIFT_FRAC, C5_NULL = tp["shift_um"], tp["shift_min_um"], tp["shift_frac"], tp["c5_null"]
        shift_hi = [max(SHIFT_MIN_UM, min(SHIFT_UM[1], SHIFT_FRAC * float(np.sqrt(len(ix) * hexarea_um2))))
                    for ix in sec_ix]
        shift_lo = [SHIFT_UM[0] * h / SHIFT_UM[1] for h in shift_hi]
    min_size_abs = min_size
    if section_relative_min:              # experiment: the unit minimum scales with the section's tissue area, never under
        floor_um2 = tp["frag_share"] * tp["min_size"] * tp["ref_hex_area_um2"]   # the reference's fragment minimum
        msz = sorted({max(int(np.ceil(snap(floor_um2 / hexarea_um2))),
                          min(min_size, int(np.ceil(snap(min_size * len(ix) * hexarea_um2 / tp["pup_tissue_um2"])))))
                      for ix in sec_ix})
        if len(msz) > 1:                  # one minimum per slide; per-section minima would need score() to take an array
            raise ThinError(f"section_relative_min: the sections give different minima {msz}")
        min_size = msz[0]
    # the fragment floor of the unit minimum asked (not the experiment's lowered one); a fragment is >= 2 hexagons
    frag_min = max(2, int(np.ceil(round(tp["frag_share"] * min_size_abs, 6))))
    if c4_coloc_bar is not None:          # experiment: C4 on spatial co-location (posterior correlation over hexagons)
        Z = P - P.mean(0)
        Z /= np.maximum(np.sqrt((Z * Z).mean(0)), 1e-12)
        cos = (Z.T @ Z) / len(Z)
        del Z
    if molecules is not None:
        molecules = np.asarray(molecules, dtype=np.float64)
        if molecules.shape != (len(xy),) or not np.isfinite(molecules).all() or (molecules < 0).any():
            raise ThinError("molecules: one finite count >= 0 per hexagon")
    kw = dict(adj=pair_graph(tree, pitch), min_size=min_size, embedded=bool(embedded), params=tp,
              c4_bar=tp["c4_cos"] if c4_coloc_bar is None else float(c4_coloc_bar), zone_pass=zone_pass,
              c3_width=c3_width, c3_len=c3_len, units_per_um=units_per_um, zone_subfloor=bool(zone_subfloor),
              sec=None if S == 1 else sec, frag_min=frag_min, enrichment_remainder=bool(enrichment_remainder))
    frag_obs = []
    units, comp, band = score(xy, P, coarse_dom, coarse_lab, nbr, tree, pitch, floor, cos, c1_abs=c1_abs,
                              frag_out=frag_obs, **kw)
    adm = [u for u in units if u["admitted"]]
    if n_null and not adm and not frag_obs:   # a slide whose only structures are fragments still runs its nulls
        raise ThinError("no unit admitted and no fragment on the observed field: the nulls would read 0/0 as a pass; "
                        "check the inputs")
    os.makedirs(out_dir, exist_ok=True)

    def write_cands(path, cands):
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["program", "size", "size_pre", "pieces", "extent_um", "coherence", "enrichment", "width",
                        "kind", "pass", "band_frac", "flank_programs", "max_cos", "C1", "C2", "C3", "C4", "admitted",
                        "overlap", "attach_domain", "cx", "cy", "flank_source", "twin"])
            for u in cands:
                w.writerow([int(factor_ids[u["program_col"]]), u["size"], u["size_pre"], u["pieces"], u["extent_um"],
                            u["coherence"], u["enrichment"], u["width"], u["kind"], "zone" if u.get("zpass") else "main",
                            u["band_frac"], ",".join(str(int(factor_ids[c])) for c in u["flank_cols"]), u["max_cos"],
                            int(u["C1"]), int(u["C2"]), int(u["C3"]), int(u["C4"]), int(u["admitted"]),
                            int(u.get("overlap", False)), u["attach"] + 1 if u["attach"] >= 0 else 0, u["cx"], u["cy"],
                            u.get("flank_src", ""), int(u.get("twin", False))])
    write_cands(os.path.join(out_dir, "candidates.tsv"), units)
    att = [u for u in units if u["attach"] >= 0 and u["C3"]]
    flankless_adm = [u for u in adm if not u["flank_cols"]]               # C2 / C4 untested: no labelled flank
    summary = dict(inputs=inputs or {}, n_hex=int(len(xy)), pitch_um=round(pitch_um, 4), pitch_units=round(pitch, 4),
                   units_per_um=units_per_um, floor=floor, min_size=min_size, min_area_um2=min_area_um2,
                   c1_abs=c1_abs, c1_enr=tp["c1_enr"], c3_width=c3_width, c3_width_um=c3_width_um, c3_len=c3_len,
                   c3_extent_um=c3_extent_um, c3_subfloor_routes=True,
                   section_relative_min=bool(section_relative_min), min_size_absolute=min_size_abs,
                   embedded=bool(embedded),
                   c4="beta cosine" if c4_coloc_bar is None else f"co-location >= {float(c4_coloc_bar)}",
                   effective_um=dict(min_size_um2=round(min_size * hexarea_um2, 1),
                                     thin_width_um=round(c3_width * pitch_um, 2),
                                     compact_extent_um=round(c3_len * pitch_um, 2)),
                   width_graph="pair-1.6p", twin_rule="admitted-main-any-kind", zone_abs=tp["zone_abs"],
                   zone_enr=tp["zone_enr"], zone_pass=bool(zone_pass), zone_subfloor=zone_subfloor,
                   coarse_label_rule=coarse_label_rule, n_null=int(n_null), seed=int(seed),
                   molecules=mol_source or (NM if molecules is None else "given"),
                   c5_per_pass=True, overlap="greedy-by-enrichment", candidates=len(units), admitted=len(adm),
                   admitted_flankless=[len(flankless_adm), int(sum(u["size"] for u in flankless_adm))],
                   admitted_by_flank_source={k or "none": [int(sum(1 for u in adm if u["flank_src"] == k)),
                                                           int(sum(u["size"] for u in adm if u["flank_src"] == k))]
                                             for k in ("domain", "domain-unlabelled", "")},
                   admitted_by_pass={p_: [int(sum(1 for u in adm if u["zpass"] == z)),
                                          int(sum(u["size"] for u in adm if u["zpass"] == z))]
                                     for p_, z in (("main", False), ("zone", True))},
                   twins=[int(sum(1 for u in units if u.get("twin"))),
                          int(sum(u["size_pre"] for u in units if u.get("twin")))],
                   twins_retried=[int(sum(1 for u in units if u.get("twin_retried"))),
                                  int(sum(u["size"] for u in units if u.get("twin_retried") and u["admitted"]))],
                   overlap_dropped=int(sum(1 for u in units if u.get("overlap"))),
                   overlap_hex_reassigned=int(sum(u["size_pre"] - u["size"] for u in adm)),
                   units_in_pieces=int(sum(1 for u in adm if u["pieces"] > 1)),
                   admitted_by_kind={k: [int(sum(1 for u in adm if u["kind"] == k)),
                                         int(sum(u["size"] for u in adm if u["kind"] == k))]
                                     for k in ("thin", "compact", "interface", "zone", "embedded")},
                   admitted_hex=int(sum(u["size"] for u in adm)),
                   rejected_by={k: int(sum(1 for u in units if not u[k])) for k in ("C1", "C2", "C3", "C4")},
                   attach_fragments=len(att), attach_hex=int(sum(u["size"] for u in att)))
    if n_null:
        summary.update(shift_um=list(SHIFT_UM), shift_units=[SHIFT_UM[0] * units_per_um, SHIFT_UM[1] * units_per_um])
    if enrichment_remainder:
        summary["enrichment_reference"] = "section-remainder"   # absent = the whole section
    for k, key in (("C1", "c1_abs"), ("C2", None), ("C3", "c3_width"), ("C4", "c4_cos")):
        _gate(f"{key or 'flank label'} [{k}] ({tp.cls(key) if key else '-'}): fails {summary['rejected_by'][k]} of "
              f"{len(units)} candidates")
    _gate(f"own_half_body={tp['own_half_body']} ({tp.cls('own_half_body')}): {summary['overlap_dropped']} candidates "
          f"dropped as overlap; {summary['twins'][0]} duplicates of an admitted unit; {len(adm)} admitted ({summary['admitted_hex']} hexagons)")
    ladder_vals = tp.optional("c1_ladder")  # report-only: the admitted set along a ladder of C1 floors (no nulls)
    if ladder_vals is None:
        summary["sensitivity_c1_abs_admitted_hex"] = NM
        summary["sensitivity_c1_abs_admitted_hex_by_kind"] = NM
    else:
        ladder, ladder_kind = {}, {}
        for alt in ladder_vals:
            ua = adm if alt == c1_abs else [u for u in score(xy, P, coarse_dom, coarse_lab, nbr, tree, pitch, floor, cos,
                                                             band, c1_abs=alt, **kw)[0] if u["admitted"]]
            ladder[f"abs{alt:.2f}"] = int(sum(u["size"] for u in ua))
            ladder_kind[f"abs{alt:.2f}"] = {k: int(sum(u["size"] for u in ua if u["kind"] == k))
                                            for k in ("thin", "compact", "interface", "zone", "embedded")}
        summary["sensitivity_c1_abs_admitted_hex"] = ladder
        summary["sensitivity_c1_abs_admitted_hex_by_kind"] = ladder_kind

    def pool_sizes(fr):
        return {L: sum(len(f["idx"]) for f in fr if f["program_col"] == L) for L in {f["program_col"] for f in fr}}
    background = set()
    labelled = {int(c) for c in coarse_lab if int(c) >= 0}               # programs that label a large domain
    dom_sec = ([int(np.bincount(sec[coarse_dom == d]).argmax()) if (coarse_dom == d).any() else -1
                for d in range(n_dom)] if S > 1 else [0] * n_dom)
    labelled_sec = {(dom_sec[d], int(c)) for d, c in enumerate(coarse_lab) if int(c) >= 0}   # "elsewhere" = same section

    def is_sat(u):
        return (u["sec"], u["program_col"]) in labelled_sec
    summary["coarse_labelled_programs"] = len(labelled)
    summary["n_coarse_domains"] = int(n_dom)
    fpool_strat, fpool_shift = [], []
    if n_null:
        rng = np.random.default_rng(seed)
        tot, per, draws_strat, draws_shift = [], {}, [], []
        strata = [np.where(coarse_dom == d)[0] for d in range(-1, n_dom)]
        if S > 1:                          # permute within (large-domain membership, section)
            strata = [ix[sec[ix] == s] for ix in strata for s in range(S)]
        for i in range(n_null):
            perm = np.arange(len(xy))
            for ix in strata:
                if len(ix) > 1:
                    perm[ix] = perm[rng.permutation(ix)]
            fr = []
            ua, _, _ = score(xy, P, coarse_dom, coarse_lab, nbr, tree, pitch, floor, cos, band, Pcand=P[perm],
                             c1_abs=c1_abs, frag_out=fr, **kw)
            fpool_strat.append(pool_sizes(fr))
            if i == 0:
                write_cands(os.path.join(out_dir, "null_stratified_permutation_1_candidates.tsv"), ua)
            tot.append(sum(u["size"] for u in ua if u["admitted"]))
            byp = {}
            for u in ua:
                if u["admitted"]:
                    k = (u["program_col"], bool(u.get("zpass")))
                    byp[k] = byp.get(k, 0) + u["size"]
            for L, v in byp.items():
                per.setdefault(L, []).append(v)
            draws_strat.append(byp)
        # structure-preserving null: translate the field; hexagons landing > 1 pitch from tissue carry no membership
        tot_shift, per_shift, radii = [], {}, []
        trees = [tree] if S == 1 else [cKDTree(xy[ix]) for ix in sec_ix]
        for i in range(n_null):            # each section is translated on its own, inside itself
            j = np.empty(len(xy), np.int64)
            on = np.empty(len(xy), bool)
            for s, ix in enumerate(sec_ix):
                r = rng.uniform(shift_lo[s], shift_hi[s]) * units_per_um
                radii.append(r)
                th = rng.uniform(0, 2 * np.pi)
                dd, js = trees[s].query((xy if S == 1 else xy[ix]) + np.array([r * np.cos(th), r * np.sin(th)]), k=1,
                                        workers=-1)
                j[ix] = js if S == 1 else ix[js]
                on[ix] = dd <= pitch * 1.01
            Pp = P[j]
            Pp[~on] = 0.0
            fr = []
            ua, _, _ = score(xy, P, coarse_dom, coarse_lab, nbr, tree, pitch, floor, cos, band, Pcand=Pp, c1_abs=c1_abs,
                             frag_out=fr, **kw)
            fpool_shift.append(pool_sizes(fr))
            if i == 0:
                write_cands(os.path.join(out_dir, "null_shift_1_candidates.tsv"), ua)
            tot_shift.append(sum(u["size"] for u in ua if u["admitted"]))
            byp = {}
            for u in ua:
                if u["admitted"]:
                    k = (u["program_col"], bool(u.get("zpass")))
                    byp[k] = byp.get(k, 0) + u["size"]
            for L, v in byp.items():
                per_shift.setdefault(L, []).append(v)
            draws_shift.append(byp)
        obs_by = {}                        # C5 per (program, pass): a program's zone bodies and its thin units differ
        for u in adm:
            k = (u["program_col"], bool(u.get("zpass")))
            obs_by[k] = obs_by.get(k, 0) + u["size"]
        with open(os.path.join(out_dir, "null_by_program.tsv"), "w") as fh:
            fh.write("program\tname\tpass\tobserved_hex\tstrat_null_mean\tstrat_null_max\tshift_null_mean\t"
                     "shift_null_max\tnull_max_over_observed\tbackground\tlabels_domain\n")
            for L in sorted(obs_by, key=lambda L: -obs_by[L]):
                nm, ns = per.get(L, []), per_shift.get(L, [])
                nmax = max(nm) if nm else 0
                nmean = (sum(nm) / n_null) if nm else 0.0
                smax = max(ns) if ns else 0
                smean = (sum(ns) / n_null) if ns else 0.0
                ratio = max(nmax, smax) / obs_by[L]
                bg = ratio >= C5_NULL
                if bg:
                    background.add(L)
                f = int(factor_ids[L[0]])
                fh.write(f"{f}\t{names.get(f, '')}\t{'zone' if L[1] else 'main'}\t{obs_by[L]}\t{nmean:.0f}\t{nmax}\t"
                         f"{smean:.0f}\t{smax}\t{ratio:.3f}\t{int(bg)}\t{int(L[0] in labelled)}\n")
        obs_ret = sum(v for L, v in obs_by.items() if L not in background)   # G2 / G2b on the C5-retained set
        ret_strat = max((sum(v for L, v in d.items() if L not in background) for d in draws_strat), default=0)
        ret_shift = max((sum(v for L, v in d.items() if L not in background) for d in draws_shift), default=0)
        summary["G2_retained"] = round(ret_strat / max(1, obs_ret), 3)
        summary["G2b_retained"] = round(ret_shift / max(1, obs_ret), 3)
        summary["c5_retained_share"] = round(obs_ret / max(1, summary["admitted_hex"]), 3)
        summary["null_stratified_permutation_hex"] = [int(np.mean(tot)), int(max(tot))]
        summary["G2_null_over_observed_max"] = round(max(tot) / max(1, summary["admitted_hex"]), 3)
        summary["null_shift_hex"] = [int(np.mean(tot_shift)), int(max(tot_shift))]
        summary["G2b_shift_over_observed_max"] = round(max(tot_shift) / max(1, summary["admitted_hex"]), 3)
        summary["shift_draw_um"] = [round(min(radii) / units_per_um, 1), round(max(radii) / units_per_um, 1)]
        summary["shift_hi_um"] = [round(h, 1) for h in shift_hi]
        _gate(f"c5_null={C5_NULL} ({tp.cls('c5_null')}): {len(background)} of {len(obs_by)} (program, pass) fields "
              f"flagged background/satellite ({n_null} draws of each null)")
        c5_ladder = tp.optional("c5_ladder")
        if c5_ladder is None:
            summary["c5_ladder"] = NM
        else:
            for thr in c5_ladder:
                key = f"c5_at_{int(round(thr * 100))}pct"
                bgset = {L for L in obs_by if (max(per.get(L, [0]) + per_shift.get(L, [0])) / obs_by[L]) >= thr}
                flagged = [u for u in adm if (u["program_col"], bool(u.get("zpass"))) in bgset]
                sat = [u for u in flagged if is_sat(u)]
                summary[key] = dict(background_programs=len(bgset), thin_units=len(adm) - len(flagged),
                                    thin_hex=int(sum(u["size"] for u in adm) - sum(u["size"] for u in flagged)),
                                    satellite_units=len(sat), satellite_hex=int(sum(u["size"] for u in sat)),
                                    background_units=len(flagged) - len(sat),
                                    background_hex=int(sum(u["size"] for u in flagged) - sum(u["size"] for u in sat)))
        with open(os.path.join(out_dir, "null_summary.tsv"), "w") as fh:
            fh.write("null\tmean_admitted_hex\tmax_admitted_hex\tobserved_admitted_hex\n")
            fh.write(f"stratified_label_permutation\t{np.mean(tot):.0f}\t{max(tot)}\t{summary['admitted_hex']}\n")
            fh.write(f"shifted_label_field\t{np.mean(tot_shift):.0f}\t{max(tot_shift)}\t{summary['admitted_hex']}\n")
    # fragment pools: a program's fragments pooled over the slide; proposed when the pool reaches the unit minimum and
    # both nulls, pooled the same way, stay under c5_null of it in every draw
    summary.update(n_sections=S, section_hex=[len(ix) for ix in sec_ix],
                   section_mm2=[round(len(ix) * hexarea_um2 / 1e6, 3) for ix in sec_ix],
                   sections_under_50_floors=[sid(s) for s, ix in enumerate(sec_ix) if len(ix) < 50 * floor],
                   frag_min=frag_min)
    if not np.array_equal(sec_ids, np.arange(S)):          # only when compacted
        summary["section_ids"] = [sid(s) for s in range(S)]
    obs_pool = pool_sizes(frag_obs)
    pools = []
    for L in sorted(obs_pool, key=lambda L: -obs_pool[L]):
        fl = [f for f in frag_obs if f["program_col"] == L]
        nmax = max((d.get(L, 0) for d in fpool_strat), default=0) if n_null else None
        smax = max((d.get(L, 0) for d in fpool_shift), default=0) if n_null else None
        ratio = max(nmax, smax) / obs_pool[L] if n_null else None
        pools.append(dict(L=L, frags=fl, hex=obs_pool[L], secs=len({f["sec"] for f in fl}), nmax=nmax, smax=smax,
                          ratio=ratio, admitted=bool(n_null and obs_pool[L] >= min_size and ratio < C5_NULL),
                          has_units=any(u["program_col"] == L for u in adm)))
    with open(os.path.join(out_dir, "fragment_pools.tsv"), "w") as fh:
        fh.write("program\tname\tfragments\thex\tsections_with\tn_sections\tstrat_null_max\tshift_null_max\t"
                 "null_max_over_observed\tadmitted\thas_units\n")
        for q in pools:
            f = int(factor_ids[q["L"]])
            r = "" if q["ratio"] is None else f"{q['ratio']:.3f}"
            fh.write(f"{f}\t{names.get(f, '')}\t{len(q['frags'])}\t{q['hex']}\t{q['secs']}\t{S}\t"
                     f"{'' if q['nmax'] is None else q['nmax']}\t{'' if q['smax'] is None else q['smax']}\t{r}\t"
                     f"{int(q['admitted'])}\t{int(q['has_units'])}\n")
    dec = hexgrid.coord_decimals(pitch)
    with gzip.open(os.path.join(out_dir, "fragment_assignments.tsv.gz"), "wt") as fh:
        fh.write("x\ty\tpool\tsection\n")
        for q in pools:
            if not q["admitted"]:
                continue
            for fr in q["frags"]:
                for i in fr["idx"]:
                    fh.write(f"{xy[i, 0]:.{dec}f}\t{xy[i, 1]:.{dec}f}\tP{int(factor_ids[q['L']])}\t{sid(fr['sec'])}\n")
    ap_ = [q for q in pools if q["admitted"]]
    summary["fragment_pools"] = dict(reported=len(pools), admitted=len(ap_), admitted_hex=int(sum(q["hex"] for q in ap_)),
                                     admitted_without_units=int(sum(1 for q in ap_ if not q["has_units"])))

    def kind_of(u):                        # a C5-flagged unit whose program labels a large domain in its section: satellite
        if (u["program_col"], bool(u.get("zpass"))) not in background:
            return u["kind"]
        return "satellite" if is_sat(u) else "background"
    unit_id = -np.ones(len(xy), int)
    with open(os.path.join(out_dir, "thin_units.tsv"), "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["unit", "program", "name", "size", "size_pre", "pieces", "extent_um", "coherence", "enrichment",
                    "width", "band_frac", "flank_programs", "max_cos", "kind", "pass"])
        for t, u in enumerate(adm, 1):
            f = int(factor_ids[u["program_col"]])
            unit_id[comp == u["comp"]] = t
            w.writerow([f"T{t:03d}", f, names.get(f, ""), u["size"], u["size_pre"], u["pieces"], u["extent_um"],
                        u["coherence"], u["enrichment"], u["width"], u["band_frac"],
                        ",".join(str(int(factor_ids[c])) for c in u["flank_cols"]), u["max_cos"], kind_of(u),
                        "zone" if u["zpass"] else "main"])
    with gzip.open(os.path.join(out_dir, "thin_assignments.tsv.gz"), "wt") as fh:
        fh.write("x\ty\tunit\n")
        for i in np.where(unit_id > 0)[0]:
            fh.write(f"{xy[i, 0]:.{dec}f}\t{xy[i, 1]:.{dec}f}\tT{unit_id[i]:03d}\n")
    rois, dropped_geo = [], []
    for t, u in enumerate(adm, 1):
        pts = xy[comp == u["comp"]]
        rings = D.alpha_shape_polys(pts, 5 * pitch)
        geom = D.rings_geometry(rings)[0] if rings else None
        f = int(factor_ids[u["program_col"]])
        nm = (names.get(f) or f"F{f}").replace("/", "-")          # '/' is CartoScope's group separator
        if geom is not None:
            try:
                geom = roimod.tool_safe(geom, f"THIN.{nm}/T{t:03d}")
            except (UserFixableError, ValueError):
                geom = None
        if geom is None or geom.is_empty:
            dropped_geo.append(t)
            continue
        rois.append(roimod.Roi(f"THIN.{nm}/T{t:03d}", geom,
                               {"level": "thin", "unit": f"T{t:03d}", "program": f, "n_hex": u["size"],
                                "extent_um": u["extent_um"], "coherence": u["coherence"], "width": u["width"],
                                "kind": kind_of(u), "pass": "zone" if u["zpass"] else "main", "source": source}))
    roimod.write_roi_collection(os.path.join(out_dir, "thin_units.geojson"), rois)
    summary["geojson_dropped_units"] = dropped_geo        # units with no alpha-shape ring: in the TSVs, not the GeoJSON
    # report-only (Amendment 23 item 3): new files only, so every file above is the same with or without molecules
    ex = dict(P=P, sec=sec, S=S, mol=molecules, adj=kw["adj"], pitch=pitch, remainder=bool(enrichment_remainder), xy=xy,
              sec_ids=sec_ids, params=tp)
    write_unit_extras(os.path.join(out_dir, "thin_units_extra.tsv"), adm, comp, factor_ids, min_size, **ex)
    write_pool_extras(os.path.join(out_dir, "fragment_pools_extra.tsv"), pools, factor_ids, frag_min, c1_abs,
                      np.random.default_rng([seed, 23]), sec_ix, **ex)
    summary["gates"] = tp.report()
    if _write_summary:
        _write_summary_files(out_dir, summary, inputs)
    log.info("thin tier: %d candidates, %d units admitted (%d hexagons), %d fragment pools -> %s", len(units), len(adm),
             summary["admitted_hex"], len(pools), out_dir)
    return summary


# ======================================================================== report-only extras (Amendment 23 item 3)

def _enrichment_fn(P, sec_ix, sec, mol, remainder):
    """enr(H, s, L, weighted) = (sum w_h P_hL / sum w_h over H) / the same over section s, or over s minus H under
    `remainder`; w = 1 (area) or molecules (weighted: both sides). None when a side carries no weight."""
    cache = {}

    def side(s, L, weighted):
        k = (s, L, weighted)
        if k not in cache:
            ix = sec_ix[s]
            w = mol[ix] if weighted else None
            cache[k] = ((float(P[ix, L].sum(dtype=np.float64)), float(len(ix))) if w is None
                        else (float((w * P[ix, L]).sum()), float(w.sum())))
        return cache[k]

    def enr(H, s, L, weighted=False):
        wh = mol[H] if weighted else np.ones(len(H))
        if wh.sum() <= 0:
            return None
        a, b = side(s, L, weighted)
        if remainder:
            ins = sec[H] == s
            a -= float((wh[ins] * P[H[ins], L]).sum())
            b -= float(wh[ins].sum())
        if b <= 0:
            return None
        return float((wh * P[H, L]).sum()) / float(wh.sum()) / max(a / b, 1e-6)
    return enr


def _largest_piece(H, xy, pitch):
    """Size of the largest connected piece of the hexagons H on the 1.6 p graph."""
    if len(H) < 2:
        return int(len(H))
    e = cKDTree(xy[H]).query_pairs(r=pitch * 1.6, output_type="ndarray")
    lab = connected_components(csr_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(H),) * 2),
                               directed=False)[1]
    return int(np.bincount(lab).max())


def _hop(ids, adj):
    """Every neighbour (1.6 p pair graph) of the hexagons ids."""
    ip, ix = adj
    st, ln = ip[ids], ip[ids + 1] - ip[ids]
    flat = np.repeat(st - np.r_[0, np.cumsum(ln)[:-1]], ln) + np.arange(int(ln.sum()))
    return np.unique(ix[flat])


def _fmt(v, nd=4):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return f"{v:.{nd}f}" if isinstance(v, float) else str(v)


def write_unit_extras(path, adm, comp, factor_ids, min_size, P, sec, S, mol, adj, pitch, remainder, xy, sec_ids=None,
                      *, params=None):
    """Per admitted unit (row order = thin_units.tsv), report-only. On the candidate body (where thin_units' coherence
    and enrichment are measured): its molecules, molecules per hexagon over its section's, and the molecule-weighted
    enrichment (both sides weighted) beside the area enrichment. On the unit's final hexagons: the sparse core, i.e.
    whether, without its hexagons under sparse_mol molecules, its largest connected piece still reaches the unit
    minimum. Molecule columns read 'not measured' without molecules (sparse_core also without sparse_mol)."""
    tp = ThinParams.of(params)
    sparse_mol = tp.optional("sparse_mol") if mol is not None else None
    with open(path, "w") as fh:
        fh.write("unit\tprogram\tsection\tbody_hex\tbody_molecules\tmol_per_hex_rel\tenrichment\tenrichment_mol\tsize\t"
                 "sparse_core_hex\tsparse_core\n")
        if mol is not None:
            enr = _enrichment_fn(P, [np.where(sec == s)[0] for s in range(S)], sec, mol, remainder)
            msec = np.bincount(sec, weights=mol, minlength=S) / np.maximum(np.bincount(sec, minlength=S), 1)
        for t, u in enumerate(adm, 1):
            H, s, L = u["idx"], u["sec"], u["program_col"]
            secid = s if sec_ids is None else int(sec_ids[s])
            if mol is None:
                body_mol = rel = emol = core = core_ok = NM
            else:
                rel = _fmt(float(mol[H].mean() / msec[s]) if msec[s] > 0 else None)
                body_mol = int(round(float(mol[H].sum())))
                emol = _fmt(enr(H, s, L, True), 2)
                if sparse_mol is None:
                    core = core_ok = NM
                else:
                    fin = np.where(comp == u["comp"])[0]
                    core = _largest_piece(fin[mol[fin] >= sparse_mol], xy, pitch)
                    core_ok = int(core >= min_size)
            fh.write(f"T{t:03d}\t{int(factor_ids[L])}\t{secid}\t{len(H)}\t{body_mol}\t{rel}\t{u['enrichment']}\t"
                     f"{emol}\t{u['size']}\t{core}\t{core_ok}\n")


def write_pool_extras(path, pools, factor_ids, frag_min, c1_abs, rng, sec_ix, P, sec, S, mol, adj, pitch, remainder,
                      xy, sec_ids=None, *, params=None):
    """Per fragment pool and section holding its fragments, report-only (never deciding). Pool-wide: sections holding
    fragments of the sections where the program is present at all (a hexagon at >= c1_abs), and the largest section's
    share of the pool's hexagons. Per section: fragments and hexagons; the area and molecule-weighted enrichment of the
    section's fragment hexagons together; molecules per hexagon relative to the section; fragments whose hexagons with
    >= sparse_mol molecules still hold frag_min together; the inside-to-ring share contrast (ring = hexagons within
    ring_hops steps outside the fragments); nearest-neighbour dispersion of the fragment centroids against nn_draws
    random placements of as many hexagon centres in the section (ratio < 1 = clustered; p = share of placements at
    least as clustered, one-sided); and the rank among the programs with fragments in the section on each measure (1 =
    most structure-like; ties share the best rank). An optional value not given reads 'not measured'."""
    tp = ThinParams.of(params)
    ring_hops, nn_draws = tp.optional("ring_hops"), tp.optional("nn_draws")
    sparse_mol = tp.optional("sparse_mol") if mol is not None else None
    enr = _enrichment_fn(P, sec_ix, sec, mol, remainder)
    rows = []
    for q in pools:
        L = q["L"]
        fr = q["frags"]
        present = [s for s in range(S) if (P[sec_ix[s], L] >= c1_abs).any()]
        with_ = sorted({f["sec"] for f in fr})
        hx = {s: sum(len(f["idx"]) for f in fr if f["sec"] == s) for s in with_}
        for s in with_:
            fs = [f for f in fr if f["sec"] == s]
            H = np.concatenate([f["idx"] for f in fs])
            if ring_hops is None:
                contrast = NM
            else:
                ring = np.setdiff1d(_hop(H, adj), H)
                for _ in range(ring_hops - 1):
                    ring = np.setdiff1d(np.union1d(ring, _hop(ring, adj)), H)
                contrast = float(P[H, L].mean()) / max(float(P[ring, L].mean()), 1e-6) if len(ring) else None
            nn = p_nn = None if nn_draws is not None else NM
            if nn_draws is not None and len(fs) >= 2:
                cen = np.array([xy[f["idx"]].mean(0) for f in fs])
                obs = float(cKDTree(cen).query(cen, k=2)[0][:, 1].mean())
                pool_s = sec_ix[s]
                k = len(fs)
                rnd = (np.array([cKDTree(xy[d]).query(xy[d], k=2)[0][:, 1].mean()
                                 for d in (rng.choice(pool_s, k, replace=False) for _ in range(nn_draws))])
                       if len(pool_s) >= k else None)
                if rnd is not None and rnd.mean() > 0:
                    nn = obs / float(rnd.mean())
                    p_nn = float((1 + (rnd <= obs).sum()) / (nn_draws + 1))
            r = dict(_s=s, program=int(factor_ids[L]), section=s if sec_ids is None else int(sec_ids[s]),
                     fragments=len(fs), hex=int(len(H)), sections_with=len(with_), sections_present=len(present),
                     largest_section_share=max(hx.values()) / q["hex"], admitted=int(q["admitted"]),
                     enrichment=enr(H, s, L), ring_contrast=contrast, nn_ratio=nn, nn_p=p_nn,
                     molecules=NM, mol_per_hex_rel=NM, enrichment_mol=NM, sparse_core_fragments=NM)
            if mol is not None:
                m_s = mol[sec_ix[s]].mean()
                r.update(molecules=int(round(float(mol[H].sum()))),
                         mol_per_hex_rel=float(mol[H].mean() / m_s) if m_s > 0 else None,
                         enrichment_mol=enr(H, s, L, True),
                         sparse_core_fragments=(NM if sparse_mol is None else
                                                int(sum(_largest_piece(f["idx"][mol[f["idx"]] >= sparse_mol], xy, pitch)
                                                        >= frag_min for f in fs))))
            rows.append(r)
    ranked = (("hex", -1), ("fragments", -1), ("enrichment", -1), ("enrichment_mol", -1), ("ring_contrast", -1),
              ("nn_ratio", 1))

    def num(v):
        return v is not None and not isinstance(v, str)
    for s in range(S):
        rs = [r for r in rows if r["_s"] == s]                  # the compacted index: r["section"] holds the original id
        for key, sgn in ranked:
            for r in rs:
                v = r[key]
                r["rank_" + key] = (v if isinstance(v, str) else None if v is None
                                    else 1 + sum(1 for o in rs if num(o[key]) and sgn * o[key] < sgn * v))
    cols = ["program", "section", "fragments", "hex", "sections_with", "sections_present", "largest_section_share",
            "admitted", "enrichment", "enrichment_mol", "molecules", "mol_per_hex_rel", "sparse_core_fragments",
            "ring_contrast", "nn_ratio", "nn_p"] + ["rank_" + k for k, _ in ranked]
    with open(path, "w") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(_fmt(r[c], 2 if c.startswith("enrichment") else 4) for c in cols) + "\n")
