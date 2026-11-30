"""Domain partition: a model's hexagon factor map -> smoothed contiguous domains -> two-level (class / domain)
CartoScope ROI GeoJSON; the UPGMA tree over the domains (`tree`), mixed-granularity ROI sets cut from it
(`compose`), and the domains the size floor dropped (`subfloor`). Library behind
`cartoagent domains partition|tree|compose|subfloor`.

Input: the hexagons of one model, from the Catalog's hexagon PMTiles through `molecules.load_hexes` (read with
cartoagent-lite's reader: every row is one hexagon at its stored centre): x y in µm, topK, topP and one posterior column
per factor. No local fit is needed.

Partition pipeline (`partition`):
  1. label = topK per hexagon (authoritative at rounding ties; `hex_arrays` checks that topK's posterior is the row
     maximum, which catches a column misparse);
  2. iterated 6-nearest-neighbour majority vote, `smooth` rounds (`smooth_majority`; the hexagon itself votes too,
     which breaks ties toward the current label): morphological opening / closing on the hexagon lattice;
  3. connected components of same-label hexagons linked within `link_factor` x the median nearest-neighbour pitch
     (`components`); components are numbered by size, the largest first;
  4. a size floor: components with fewer than `min_hex` hexagons are dropped from the domains (domain 0 in the
     assignments) but keep their component id, which `subfloor` ranks;
  5. alpha-shape polygons per domain (`alpha_shape_polys`: Delaunay triangles with circumradius < `alpha` µm);
  6. tissue classes: UPGMA (average linkage, `upgma_merges`) on the domains' mean posteriors (sqrt, then L2, cosine),
     merged while the similarity is >= `cos_cut` (`classes_at`); classes are named C01, C02, ... by size.

Outputs are two-level: a class feature `DOM.<LABEL>` (the union of its domains) and one feature per domain
`DOM.<LABEL>/D###` (D### ranked by size, unique in a run). A labels TSV (`class_token<TAB>label`) renames classes;
two tokens given one label merge into one class. Class labels are DRAFT until the user approves them. The GeoJSON is
written through cartoagent.roi (exterior rings only; holes are counted in the `holes` property), so it loads in
CartoScope, punkst and pmpoint.

Tree (`build_tree`): the full UPGMA merge log of the same domains (the ONE implementation, `upgma_merges`, shared with
the partition), with an anchor check that replaying it at the partition's cut reproduces every domain's class
exactly; a cut sweep, a supergroup tier, and per-node cohesion (`cohesion_at`, `union_cohesion`).

Compose (`compose_frontier`): one base cut of the tree plus named groups expanded into their member domains, reusing
the partition GeoJSON's rings. Titles: DOM.<LABEL> (a group that is one class), SUP.<A+B[+n]> (a group above the
class level, named from its two largest classes), DOM.<LABEL>.G<k> (a group below the class level),
DOM.<LABEL>/D### (an expanded member domain).

Sub-floor sweep (`subfloor_table`): every component under the floor, with its hexagons, molecules (when measured),
dominant factor and share, and the mass of chosen factors. It names candidates; it certifies nothing.

Values with no default here (tuned on one dataset; flags or a Parameter file, module `domains`): smooth, min_hex (or
min_area_um2), alpha, link_factor, cos_cut, tree_supergroups. Stay in code: 6 neighbours (PHYSICAL: the hexagonal
lattice), 5 top factors in a domain's properties and the cut-sweep grid 0.98 .. 0.46 (CONVENTION: display).
"""

import base64
import gzip
import html
import io
import json
import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import roi as roimod
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KNN_K = 6                 # PHYSICAL: the six neighbours of a hexagonal lattice
TOP_FACTORS = 5           # CONVENTION: factors listed in a domain's top_factors property
SWEEP = [round(c, 2) for c in np.arange(0.98, 0.44, -0.02)]   # CONVENTION: the tree's cut-sweep display grid
THUMB_H = 120             # CONVENTION: tree thumbnail height in pixels
SUFFIXES = {"geojson": ".geojson", "assignments": ".assignments.tsv.gz", "classes": ".classes.tsv",
            "metrics": ".metrics.json", "map": ".map.png"}
COUNT_COLUMNS = ("n_mol", "nmol", "count", "Count", "N")   # a hexagon molecule-count column, when an export has one


class DomainsError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


def paths(prefix):
    """{kind: Path} of a partition's files (PREFIX.geojson, .assignments.tsv.gz, .classes.tsv, .metrics.json,
    .map.png)."""
    return {k: Path(f"{prefix}{s}") for k, s in SUFFIXES.items()}


# ======================================================================== hexagon table

def factor_columns(df):
    """The factor posterior columns of a load_hexes frame (int column names, or digit strings), in order."""
    cols = [c for c in df.columns if isinstance(c, (int, np.integer)) or (isinstance(c, str) and c.isdigit())]
    return sorted(cols, key=int)


def hex_arrays(df):
    """A load_hexes frame -> (xy (N,2) float64, P (N,F) float32, factor_ids (F,) int, lab (N,) int32 = column index
    of the dominant factor).

    The label is the topK column, not argmax(P): posteriors are rounded in the tiles, and at ties topK carries the
    true winner. The column-order guard catches a misparse: topK must be a factor column, topP must equal the row
    maximum and topK's own posterior must equal it too (to 1e-4)."""
    cols = factor_columns(df)
    if not cols:
        raise DomainsError("the hexagon table has no factor posterior columns")
    if len(df) == 0:
        raise DomainsError("no hexagons in the region")
    if df["topK"].isna().any():
        n = int(df["topK"].isna().sum())
        raise DomainsError(f"{n} hexagon(s) have no topK: the hexagon export is incomplete")
    factor_ids = np.array([int(c) for c in cols])
    xy = df[["x", "y"]].to_numpy(np.float64)
    P = df[cols].to_numpy(np.float32)
    topk = df["topK"].to_numpy().astype(np.int64)
    topp = df["topP"].to_numpy(np.float32)
    col_of = np.full(int(max(factor_ids.max(), topk.max())) + 1, -1, np.int32)
    col_of[factor_ids] = np.arange(len(factor_ids), dtype=np.int32)
    if (topk < 0).any() or (col_of[topk] < 0).any():
        raise DomainsError("topK ids are not among the factor columns: column misparse?")
    lab = col_of[topk]
    if not np.allclose(P.max(1), topp, atol=1e-4):
        raise DomainsError("topP != max(posteriors): column misparse?")
    if not np.allclose(P[np.arange(len(P)), lab], P.max(1), atol=1e-4):
        raise DomainsError("topK's posterior != row max: column misparse?")
    return xy, P, factor_ids, lab


def count_column(df):
    """The name of a per-hexagon molecule-count column of a hexagon frame, or None (load_hexes keeps none today)."""
    for c in COUNT_COLUMNS:
        if c in df.columns:
            return c
    return None


# ======================================================================== partition core

def knn(xy, k=KNN_K):
    """(tree, nbr (N,k)): k nearest neighbours excluding self (6 = the hexagonal lattice)."""
    from scipy.spatial import cKDTree
    tree = cKDTree(xy)
    _, nbr = tree.query(xy, k=k + 1, workers=-1)
    return tree, nbr[:, 1:]


def median_pitch(xy, tree=None):
    """Median 1-NN distance over the rows: the lattice pitch, inferred, not assumed (a load_hexes row is one hexagon, also
    when the file stores it as several pieces)."""
    from scipy.spatial import cKDTree
    tree = tree or cKDTree(xy)
    d, _ = tree.query(xy, k=2, workers=-1)
    return float(np.median(d[:, 1]))


def smooth_majority(lab, nbr, iters, nlab=None, block=200_000):
    """Iterated k-NN majority vote = morphological opening / closing on the hexagon lattice. The hexagon's own vote
    breaks ties toward stability. Computed in row blocks (the flat bincount is N x nlab int64)."""
    cur = np.asarray(lab).copy()
    N = len(cur)
    nlab = nlab or int(cur.max()) + 1
    for _ in range(int(iters)):
        nxt = np.empty_like(cur)
        for s in range(0, N, block):
            e = min(s + block, N)
            n = e - s
            base = np.arange(n, dtype=np.int64) * nlab
            flat = (cur[nbr[s:e]].astype(np.int64) + base[:, None]).ravel()
            cnt = np.bincount(flat, minlength=n * nlab).reshape(n, nlab)
            cnt[np.arange(n), cur[s:e]] += 1
            nxt[s:e] = cnt.argmax(1).astype(cur.dtype)
        cur = nxt
    return cur


def components(lab, xy, tree, link_factor, pitch=None):
    """Connected components of same-label hexagons linked within link_factor x pitch -> (comp (N,) 0..C-1 numbered by
    descending size, sizes (C,))."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    pitch = pitch or median_pitch(xy, tree)
    pairs = tree.query_pairs(r=pitch * float(link_factor), output_type="ndarray")
    if len(pairs):
        same = pairs[lab[pairs[:, 0]] == lab[pairs[:, 1]]]
    else:
        same = np.zeros((0, 2), np.int64)
    G = csr_matrix((np.ones(len(same)), (same[:, 0], same[:, 1])), shape=(len(lab),) * 2)
    _, comp = connected_components(G, directed=False)
    sizes = np.bincount(comp)
    order = np.argsort(-sizes, kind="stable")
    rank = np.empty(len(sizes), np.int32)
    rank[order] = np.arange(len(sizes), dtype=np.int32)
    return rank[comp], sizes[order]


def connected_domains(lab, xy, tree, min_size, link_factor, pitch=None):
    """Connected components -> (dom (N,), n_kept): dom is 0..n_kept-1 by descending size; hexagons of components
    smaller than min_size get -1 (dropped as fragments)."""
    comp, sizes = components(lab, xy, tree, link_factor, pitch)
    n_kept = int((sizes >= int(min_size)).sum())   # sizes descend, so the kept ones are the first n_kept
    dom = np.where(comp < n_kept, comp, -1).astype(np.int32)
    return dom, n_kept


def min_hex_from_area(area_um2, pitch):
    """Smallest hexagon count whose area reaches area_um2 µm² on a lattice of this pitch (a hexagon of centre spacing
    p covers sqrt(3)/2 p²); rounded up, so a kept domain is never smaller than the area asked."""
    return max(1, int(math.ceil(float(area_um2) / (math.sqrt(3) / 2.0 * float(pitch) ** 2) - 1e-9)))


def partition_metrics(lab, dom, nbr):
    """Advisor numbers for one run (not an automatic picker)."""
    n = len(lab)
    kept = dom >= 0
    cov = float(kept.mean()) if n else 0.0
    sizes = np.bincount(dom[kept]) if kept.any() else np.array([0])
    diff = (lab[:, None] != lab[nbr]).mean() if n else 0.0
    return {
        "n_hex": int(n),
        "n_labels_used": int(len(np.unique(lab))),
        "n_domains": int(dom.max()) + 1 if kept.any() else 0,
        "coverage": round(cov, 4),
        "fragment_frac": round(1 - cov, 4),
        "boundary_density": round(float(diff), 4),
        "median_domain_hex": int(np.median(sizes)),
        "max_domain_hex": int(sizes.max()),
    }


# ======================================================================== alpha shapes

def alpha_shape_polys(pts, alpha):
    """Concave hull rings of a point set (Delaunay triangles with circumradius < alpha). Returns closed rings (first ==
    last vertex). A domain with a hole yields the hole as a separate ring, not an interior ring. The circumradius test
    and the boundary-edge count are vectorised; edges keep the order of a per-triangle loop, so rings are the same."""
    from scipy.spatial import Delaunay
    pts = np.asarray(pts, np.float64)
    if len(pts) < 4:
        return []
    try:
        tri = Delaunay(pts)
    except Exception as e:                  # QhullError: a flat set (a 1-wide ribbon) has no area and no ring
        if type(e).__name__ != "QhullError":
            raise
        return []
    s = tri.simplices
    a, b, c = pts[s[:, 0]], pts[s[:, 1]], pts[s[:, 2]]
    la, lb, lc = np.linalg.norm(b - c, axis=1), np.linalg.norm(a - c, axis=1), np.linalg.norm(a - b, axis=1)
    sp = (la + lb + lc) / 2
    ar = np.maximum(sp * (sp - la) * (sp - lb) * (sp - lc), 1e-12) ** 0.5
    keep = s[la * lb * lc / (4 * ar) < alpha]
    if not len(keep):
        return []
    e = np.stack([keep[:, [0, 1]], keep[:, [1, 2]], keep[:, [2, 0]]], axis=1).reshape(-1, 2)
    e = np.sort(e, axis=1)
    uniq, first, counts = np.unique(e, axis=0, return_index=True, return_counts=True)
    bnd = uniq[counts == 1]
    if not len(bnd):
        return []
    bnd = bnd[np.argsort(first[counts == 1], kind="stable")]   # first-seen order, as a dict over the loop had
    adj = {}
    for i, j in bnd.tolist():
        adj.setdefault(i, []).append(j)
        adj.setdefault(j, []).append(i)
    rings, seen = [], set()
    for start in list(adj):
        if start in seen:
            continue
        ring, cur, prev = [start], start, None
        seen.add(start)
        while True:
            nxts = [n for n in adj.get(cur, []) if n != prev]
            nxts = [n for n in nxts if n not in seen or n == start]
            if not nxts:
                break
            nxt = nxts[0]
            if nxt == start:
                break
            ring.append(nxt)
            seen.add(nxt)
            prev, cur = cur, nxt
        if len(ring) >= 4:
            rings.append(ring)
    return [[[float(pts[i][0]), float(pts[i][1])] for i in r] + [[float(pts[r[0]][0]), float(pts[r[0]][1])]]
            for r in rings]


def rings_geometry(rings):
    """Rings -> (shapely geometry with exterior rings only, n_holes). Rings are read even-odd: a ring inside a larger
    kept ring is a hole of it (counted, then dropped, as the tools cannot take holes). Invalid (pinched) rings are
    repaired; zero-area rings are skipped. Returns (None, 0) when nothing with an area is left."""
    import shapely
    from shapely.geometry import MultiPolygon, Polygon
    polys = []
    for r in rings:
        if len(r) < 4:
            continue
        p = Polygon(r)
        if not p.is_valid:
            p = shapely.make_valid(p)
        polys.extend(q for q in roimod.polygons(p) if q.area > 0)
    if not polys:
        return None, 0
    polys.sort(key=lambda q: -q.area)
    outers, holes = [], 0
    for q in polys:
        if any(o.contains(q.representative_point()) and o.area > q.area for o in outers):
            holes += 1
            continue
        outers.append(Polygon(q.exterior))
    geom = shapely.union_all(outers)
    geom = roimod.exterior_only(geom) if roimod.has_holes(geom) else geom
    if geom.is_empty or geom.area <= 0:
        return None, holes
    if geom.geom_type == "Polygon":
        return geom, holes
    return MultiPolygon(roimod.polygons(geom)), holes


# ======================================================================== UPGMA classes

def domain_mean_share(P, dom, n_domains):
    """Mean posterior of every factor over each domain's rows -> (n_domains, F) float64 (all 0 for an empty domain).
    dom = -1 rows belong to no domain."""
    dom = np.asarray(dom)
    ins = np.where(dom >= 0)[0]
    order = ins[np.argsort(dom[ins], kind="stable")]
    cnt = np.bincount(dom[ins], minlength=n_domains)
    S = np.zeros((n_domains, P.shape[1]))
    ends = np.cumsum(cnt)
    starts = ends - cnt
    for d in np.where(cnt > 0)[0]:          # summed in float64 per domain, without a float64 copy of all of P
        S[d] = np.asarray(P[order[starts[d]:ends[d]]]).sum(0, dtype=np.float64)
    return S / np.maximum(cnt, 1)[:, None]


def domain_profiles(P, dom, n_domains):
    """Mean posterior per domain -> sqrt -> L2 normalised (the cosine-of-sqrt-posterior basis)."""
    R = np.sqrt(domain_mean_share(P, dom, n_domains))
    R /= np.maximum(np.linalg.norm(R, axis=1, keepdims=True), 1e-12)
    return R


def coarse_families(P, coarse_dom, bed, min_share):
    """Coarse families: a domain d joins factor L's family when L's mean share over d reaches `min_share` but its
    bed's does not (over every row of the bed): a small tissue the bed-averaged profile hides. Several such factors:
    the one with the largest share in d. Each domain must lie in ONE bed (a domain whose rows carry two bed ids >= 0
    raises ValueError); a domain with no row in any bed has no family.
    Returns ((N,) factor column or -1, number of domains with no bed)."""
    coarse_dom = np.asarray(coarse_dom)
    bed = np.asarray(bed)
    n_dom = int(coarse_dom.max()) + 1 if len(coarse_dom) else 0
    D = domain_mean_share(P, coarse_dom, n_dom)
    inb = bed >= 0
    ub, bi = np.unique(bed[inb], return_inverse=True)
    bidx = np.full(len(bed), -1)
    bidx[inb] = bi
    B = domain_mean_share(P, bidx, len(ub))
    fam = np.full(len(coarse_dom), -1)
    no_bed = 0
    for d in range(n_dom):
        rows = coarse_dom == d
        if not rows.any():
            continue                         # an unused id is not a domain
        beds = np.unique(bidx[rows & inb])
        if len(beds) > 1:
            raise ValueError(f"coarse domain {d} spans beds {ub[beds].tolist()}: coarse domains must nest in beds")
        if len(beds) == 0:
            no_bed += 1
            continue
        hid = (D[d] >= min_share) & (B[beds[0]] < min_share)
        if hid.any():
            fam[rows] = int(np.where(hid)[0][np.argmax(D[d, hid])])
    return fam, no_bed


def upgma_merges(R):
    """Full UPGMA merge log to a single root: [(a, b, sim), ...]. THE merge loop (average linkage: cluster-mean
    similarity update); a absorbs b at cosine `sim`. Replaying a prefix with classes_at(cut) reproduces
    upgma_classes(R, cut) exactly."""
    n = len(R)
    S = R @ R.T
    M = S.copy()
    np.fill_diagonal(M, -1)
    alive = list(range(n))
    nmemb = np.ones(n)
    merges = []
    while len(alive) > 1:
        sub = M[np.ix_(alive, alive)]
        f = int(np.argmax(sub))
        a, b = alive[f // len(alive)], alive[f % len(alive)]
        merges.append((a, b, float(sub.max())))
        na, nb = nmemb[a], nmemb[b]
        M[a, :] = (na * M[a, :] + nb * M[b, :]) / (na + nb)
        M[:, a] = M[a, :]
        M[a, a] = -1
        M[b, :] = -1
        M[:, b] = -1
        nmemb[a] = na + nb
        alive.remove(b)
    return merges


def classes_at(n, merges, cut):
    """Replay the merge log while sim >= cut -> class index per domain (survivors enumerated in leaf order). Always a
    plain list of ints, so a tree read from JSON replays without numpy."""
    cl = [[i] for i in range(n)]
    for a, b, sim in merges:
        if sim < cut:
            break
        cl[a] = cl[a] + cl[b]
        cl[b] = []
    out = [0] * n
    for ci, g in enumerate([g for g in cl if g]):
        for i in g:
            out[i] = ci
    return out


def upgma_classes(R, cos_cut):
    """Average-linkage classes on cosine similarity, merged while the best similarity is >= cos_cut: the cut of
    upgma_merges' log. Returns an int32 array."""
    return np.asarray(classes_at(len(R), upgma_merges(R), cos_cut), np.int32)


def union_cohesion(n, merges, doms):
    """Similarity of the merge that FIRST puts every domain of `doms` in one cluster (None when the log never unites
    them, 1.0 for one domain): the honest height of a label hand-merged from several clusters."""
    want = set(doms)
    if len(want) < 2:
        return 1.0
    cl = [{i} for i in range(n)]
    for a, b, sim in merges:
        cl[a] |= cl[b]
        cl[b] = set()
        if want <= cl[a]:
            return sim
    return None


def cohesion_at(n, merges, cut):
    """Per domain, the weakest internal merge similarity of its group at this cut (1.0 for a singleton)."""
    cl = [[i] for i in range(n)]
    ms = [1.0] * n
    for a, b, sim in merges:
        if sim < cut:
            break
        cl[a] = cl[a] + cl[b]
        cl[b] = []
        ms[a] = min(ms[a], ms[b], sim)
    coh = [1.0] * n
    for g in cl:                     # ms lives on the absorber == g[0]
        for i in g:
            coh[i] = ms[g[0]]
    return coh


def class_tokens(dom, cls_of, n_domains):
    """Size-ranked C01.. token per raw UPGMA class index -> (token, class sizes, class order, domain sizes).

    The raw tokens are the stable keys: the assignments always carry the final label, and a labels TSV maps
    token -> label."""
    dom = np.asarray(dom)
    dom_sizes = np.bincount(dom[dom >= 0], minlength=n_domains)
    cls_sizes = {}
    for d in range(n_domains):
        cls_sizes[cls_of[d]] = cls_sizes.get(cls_of[d], 0) + int(dom_sizes[d])
    cls_order = sorted(cls_sizes, key=lambda c: -cls_sizes[c])
    return {c: f"C{r + 1:02d}" for r, c in enumerate(cls_order)}, cls_sizes, cls_order, dom_sizes


def read_labels(path):
    """A labels TSV (class_token<TAB>label; '#' comments) -> (dict, n_skipped). Lines without a tab-separated label
    are skipped and counted."""
    p = Path(path)
    if not p.exists():
        raise DomainsError(f"labels TSV not found: {p} (class_token<TAB>label)")
    labels, n_bad = {}, 0
    for line in p.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2 or not parts[1].strip():
            n_bad += 1
            continue
        labels[parts[0].strip()] = parts[1].strip()
    if n_bad:
        log.warning("%s: skipped %d line(s) with no tab-separated label (check for stray tokens)", p, n_bad)
    return labels, n_bad


# ======================================================================== two-level ROIs

def top_factors(P, rows, factor_ids, names=None, k=TOP_FACTORS):
    """'K:name:share|...' of the k factors with the largest mean posterior over `rows` (name left out when unknown)."""
    prof = np.asarray(P[rows]).mean(0)
    out = []
    for i in np.argsort(-prof)[:k]:
        fid = int(factor_ids[i])
        name = (names or {}).get(fid) or (names or {}).get(str(fid)) or ""
        name = "" if str(name) == str(fid) else name      # a bare K is no name
        out.append(f"{fid}{':' + str(name) if name else ''}:{prof[i]:.3f}")
    return "|".join(out)


def partition_rois(xy, P, factor_ids, dom, cls_of, n_domains, alpha, labels=None, names=None, source_note="",
                   label_status=None, colors=None, extra_props=None):
    """Roi objects: one per domain (DOM.<CLS>/D###, level 'domain') then one per class (DOM.<CLS>, level 'class',
    the union of its domains). Class tokens are C01.. by size; `labels` (token -> label) renames them, and two
    tokens given one label merge into one class feature. Raises DomainsError when an alpha shape yields no ring for a
    domain: the assignments would then assign hexagons to a domain the GeoJSON lacks."""
    import shapely
    from cartoagent import colors as colmod
    cls_token, cls_sizes, cls_order, dom_sizes = class_tokens(dom, cls_of, n_domains)
    raw_token = dict(cls_token)
    if labels:
        cls_token = {c: labels.get(t, t) for c, t in cls_token.items()}
    merged_sizes, merged_order, raw_of = {}, [], {}
    for c in cls_order:
        t = cls_token[c]
        if t not in merged_sizes:
            merged_order.append(t)
        merged_sizes[t] = merged_sizes.get(t, 0) + cls_sizes[c]
        raw_of.setdefault(t, []).append(raw_token[c])
    pal = colors or (dict(zip(merged_order, colmod.palette(len(merged_order)))) if merged_order else {})
    status = label_status or ("draft" if labels else "unlabelled")
    extra = dict(extra_props or {})
    doms, dropped_doms, members, geoms = [], [], {}, {}
    for d in range(n_domains):
        rows = dom == d
        rings = alpha_shape_polys(xy[rows], alpha)
        geom, holes = rings_geometry(rings) if rings else (None, 0)
        if geom is None:
            dropped_doms.append(f"D{d + 1:03d}")
            continue
        tok = cls_token[cls_of[d]]
        members.setdefault(tok, []).append(d + 1)
        geoms.setdefault(tok, []).append(geom)
        props = {"color": pal.get(tok, roimod.DEFAULT_COLOR), "level": "domain", "domain_id": int(d + 1),
                 "class_token": tok, "label_status": status, "n_hex": int(dom_sizes[d]), "holes": int(holes),
                 "top_factors": top_factors(P, rows, factor_ids, names), "source": source_note, **extra}
        doms.append(roimod.Roi(f"DOM.{tok}/D{d + 1:03d}", geom, props))
    if dropped_doms:
        raise DomainsError(
            f"alpha={alpha} yielded no rings for {len(dropped_doms)} domain(s) {','.join(dropped_doms)}; the "
            "assignments still assign hexagons to them, so the GeoJSON and the assignments would stop being one "
            "mapping. Re-run with a larger --alpha (or a larger --min-hex to drop the sliver domains).")
    classes = []
    for tok in merged_order:
        g = shapely.union_all(geoms[tok])
        g = roimod.exterior_only(g) if roimod.has_holes(g) else g
        props = {"color": pal.get(tok, roimod.DEFAULT_COLOR), "level": "class", "class_token": tok,
                 "label_status": status, "raw_tokens": ",".join(raw_of[tok]), "n_domains": len(members[tok]),
                 "n_hex": int(merged_sizes[tok]), "member_domains": ",".join(f"D{m:03d}" for m in members[tok]),
                 "source": source_note, **extra}
        classes.append(roimod.Roi(f"DOM.{tok}", g, props))
    return doms + classes


def write_geojson(path, rois):
    """Write the partition ROIs through cartoagent.roi (a CartoScope-readable FeatureCollection); returns the parsed
    document as written."""
    p = roimod.write_roi_collection(path, rois)
    return json.loads(Path(p).read_text())


def build_partition_geojson(xy, P, factor_ids, dom, cls_of, n_domains, alpha, labels=None, alias_map=None,
                            source_note="", path=None):
    """partition_rois written through cartoagent.roi to `path` (a temporary file when None); returns the
    FeatureCollection dict as written."""
    rois = partition_rois(xy, P, factor_ids, dom, cls_of, n_domains, alpha, labels, alias_map, source_note)
    if path is not None:
        return write_geojson(path, rois)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        return write_geojson(Path(tmp) / "partition.geojson", rois)


# ======================================================================== maps

def _placement(xy, orient_spec, pitch, max_px=4000):
    from cartoagent.orient import Orient
    o = orient_spec if isinstance(orient_spec, Orient) else Orient.parse(orient_spec or "raw")
    x0, y0 = xy.min(0)
    x1, y1 = xy.max(0)
    span = max(x1 - x0, y1 - y0, pitch)
    scale = max(pitch / 2.0, span / max_px)
    W = int(math.ceil((x1 - x0) / scale)) + 1
    H = int(math.ceil((y1 - y0) / scale)) + 1
    return o.place(x0, y0, scale, W, H)


def render_partition(xy, dom, cls_of, path, labels=None, orient="raw", pitch=None, title=None, colors=None, dpi=200):
    """Class-coloured hexagon map (unassigned hexagons light grey) with class labels at their centres. Orientation as
    `cartoagent draw --orient` (raw: y down). Returns the path, or None when no domain is kept."""
    from cartoagent import plotting
    import matplotlib.pyplot as plt
    kept = dom >= 0
    if not kept.any() or len(cls_of) == 0:
        log.warning("no kept domains: map skipped")
        return None
    pitch = pitch or median_pitch(xy)
    tok, _, cls_order, _ = class_tokens(dom, cls_of, int(dom.max()) + 1)
    if labels:
        tok = {c: labels.get(t, t) for c, t in tok.items()}
    final = []
    for c in cls_order:
        if tok[c] not in final:
            final.append(tok[c])
    from cartoagent import colors as colmod
    pal = colors or dict(zip(final, colmod.palette(len(final))))
    pl = _placement(xy, orient, pitch)
    u, v = pl.to_px(xy[:, 0], xy[:, 1])
    cls_hex = np.where(kept, np.asarray(cls_of)[np.maximum(dom, 0)], -1)
    W, H = pl.size
    plotting.style()
    fig_w = 180.0
    fig_h = max(40.0, min(260.0, fig_w * H / max(W, 1)))
    fig, ax = plt.subplots(figsize=plotting.mm(fig_w, fig_h))
    s = max(0.2, (72.0 * plotting.mm(fig_w) / max(W, 1) * pitch / pl.scale) ** 2 * 0.6)
    ax.scatter(u[~kept], v[~kept], s=s, c=plotting.MISSING_COLOR, linewidths=0, rasterized=True)
    cols = np.array([pal.get(tok.get(int(c), ""), "#888888") for c in cls_hex[kept]])
    ax.scatter(u[kept], v[kept], s=s, c=cols, linewidths=0, rasterized=True)
    for t in final:
        m = kept & np.isin(cls_hex, [c for c in tok if tok[c] == t])
        if m.any():
            ax.text(float(np.median(u[m])), float(np.median(v[m])), t, fontsize=5, ha="center", va="center",
                    bbox=dict(fc="white", alpha=0.6, lw=0, pad=0.5))
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    plotting.scale_bar(ax, units_per_um=1.0 / pl.scale, color=plotting.INK)
    if title:
        ax.set_title(title, fontsize=6.5)
    fig.tight_layout()
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return str(path)


def thumbnails(xy, dom0, masks, orient="raw", height=THUMB_H):
    """{name: PNG data URI}: one small map per node, member hexagons in red over the assigned-hexagon silhouette in
    grey. Orientation as `--orient` (raw: y down)."""
    from PIL import Image
    from cartoagent.orient import Orient
    o = Orient.parse(orient or "raw")
    x0, y0 = xy.min(0)
    xr, yr = np.maximum(xy.max(0) - xy.min(0), 1e-9)
    H = int(height)
    W = max(40, int(round(H * xr / yr)))
    c = np.clip(((xy[:, 0] - x0) / xr * (W - 1)).astype(int), 0, W - 1)
    r = np.clip(((xy[:, 1] - y0) / yr * (H - 1)).astype(int), 0, H - 1)
    bg = np.full((H, W, 3), 255, np.uint8)
    kept = dom0 >= 0
    for dr in (0, 1):
        for dc in (0, 1):
            bg[np.clip(r[kept] + dr, 0, H - 1), np.clip(c[kept] + dc, 0, W - 1)] = 225
    out = {}
    for name, mask in masks:
        img = bg.copy()
        for dr in (0, 1):
            for dc in (0, 1):
                img[np.clip(r[mask] + dr, 0, H - 1), np.clip(c[mask] + dc, 0, W - 1)] = (214, 39, 40)
        buf = io.BytesIO()
        Image.fromarray(o.apply(img, fill=255)).save(buf, format="PNG", optimize=True)
        out[name] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return out


# ======================================================================== partition files

def write_assignments(path, xy, topk, factor, dom, comp, cls_label, P, factor_ids, n_mol=None):
    """PREFIX.assignments.tsv.gz: x y topK factor domain component class [n_mol] p<K>...: one row per hexagon.
    topK is the hexagon's own top factor, factor the smoothed label, domain 1.. (0 = under the floor), component
    1.. (every connected component, by size), class the final class label ('-' when dropped), then the posteriors."""
    # x / y as preformatted text (rounded to 0.001 µm): float_format below is for the posteriors only, and %.5g on
    # coordinates of 10,000 µm or more would round them to whole µm or coarser
    xs, ys = (np.char.mod("%.10g", np.round(np.asarray(xy[:, i], np.float64), 3)) for i in (0, 1))
    df = pd.DataFrame({"x": xs, "y": ys, "topK": topk, "factor": factor,
                       "domain": np.where(dom >= 0, dom + 1, 0), "component": comp + 1, "class": cls_label})
    if n_mol is not None:
        df["n_mol"] = n_mol
    post = pd.DataFrame(np.asarray(P, np.float64), columns=[f"p{int(k)}" for k in factor_ids])
    df = pd.concat([df, post], axis=1)
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh, sep="\t", index=False, float_format="%.5g")
    return Path(path)


def read_assignments(path):
    """The assignments table -> (df, P (N,F) float32, factor_ids). Refuses missing columns and non-finite values."""
    p = Path(path)
    if not p.exists():
        raise DomainsError(f"assignments not found: {p} (written by `cartoagent domains partition`)")
    df = pd.read_csv(p, sep="\t", dtype={"class": str}, keep_default_na=False, na_values=[""])
    need = ["x", "y", "topK", "factor", "domain", "component", "class"]
    miss = [c for c in need if c not in df.columns]
    pcols = [c for c in df.columns if isinstance(c, str) and c.startswith("p") and c[1:].isdigit()]
    if miss or not pcols:
        raise DomainsError(f"{p}: not a partition assignments table (missing {', '.join(miss) or 'posteriors'})")
    num = df[["x", "y"] + pcols].to_numpy(np.float64)
    if not np.isfinite(num).all():
        raise DomainsError(f"{p}: non-finite coordinates or posteriors: the table is damaged")
    return df, df[pcols].to_numpy(np.float32), np.array([int(c[1:]) for c in pcols])


def read_metrics(prefix):
    p = paths(prefix)["metrics"]
    if not p.exists():
        raise DomainsError(f"{p} not found: run `cartoagent domains partition ... -o {prefix}` first")
    return json.loads(p.read_text())


def read_partition_features(path):
    """(domain features {domain_id: (title, props, rings)}, class features {class_token: (title, props, rings)}) of a
    partition GeoJSON; rings are the exterior rings of each part. Duplicate domain ids are refused."""
    dom_feats, cls_feats, n_dom = {}, {}, 0
    p = Path(path)
    if not p.exists():
        raise DomainsError(f"partition GeoJSON not found: {p}")
    for name, g, props in roimod.iter_features(p):
        level = props.get("level")
        coords = (g or {}).get("coordinates") or []
        if g.get("type") == "Polygon":
            coords = [coords]
        rings = [poly[0] for poly in coords if poly]
        if level == "domain":
            n_dom += 1
            dom_feats[int(props["domain_id"])] = (name, props, rings)
        elif level == "class":
            cls_feats[str(props["class_token"])] = (name, props, rings)
    if n_dom != len(dom_feats):
        raise DomainsError(f"{p} carries {n_dom} domain features but only {len(dom_feats)} distinct domain_ids: the "
                           "duplicates would collapse silently in the anchor check")
    return dom_feats, cls_feats


# ======================================================================== tree

def group_name(member_labels, hex_of_label):
    """Name of a merged group from its member class labels: the two largest by hexagons, '+n' for the rest."""
    ms = sorted(set(member_labels), key=lambda lab: -hex_of_label[lab])
    name = "+".join(ms[:2])
    if len(ms) > 2:
        name += f"+{len(ms) - 2}"
    return name


def fmt_factors(tf, names, model, k=3):
    """'1:name:0.503|12:0.086' -> '<model>-001·name .50 · ...': the factor number always next to its name."""
    out = []
    for part in str(tf or "").split("|")[:k]:
        bits = part.split(":")
        if len(bits) < 2 or not bits[0].lstrip("-").isdigit():
            continue
        name = str(names.get(bits[0], names.get(int(bits[0]), "?")))[:20]
        out.append(f"{model}-{int(bits[0]):03d}·{name} .{bits[-1].split('.')[-1][:2]}")
    return " · ".join(out)


def anchor_check(dom_feats, label_of, ndom, cut):
    """Refuse unless the GeoJSON covers domains 1..ndom exactly and each domain's class_token equals the replayed
    label at `cut`."""
    want = set(range(1, ndom + 1))
    missing, extra = sorted(want - set(dom_feats)), sorted(set(dom_feats) - want)
    if missing or extra:
        raise DomainsError(f"ANCHOR INCOMPLETE: the GeoJSON covers {len(dom_feats)}/{ndom} domains (missing "
                           f"{missing[:8]}, unexpected {extra[:8]}): the GeoJSON and the assignments are not the same "
                           "run, so the anchor proves nothing.")
    bad = [(d, label_of[d - 1], f[1].get("class_token")) for d, f in dom_feats.items()
           if label_of[d - 1] != f[1].get("class_token")]
    if bad:
        raise DomainsError(f"ANCHOR FAIL: {len(bad)} domain(s) diverge from the partition's classes at cut {cut}, "
                           f"e.g. {bad[:5]} (is --cut the partition's cos_cut and --labels its labels?)")


def build_tree(xy, P, factor_ids, topk_col, dom0, dom_feats, cut, labels=None, supergroups=None, group_cut=None):
    """The tree of a partition: merge log, anchor check at `cut`, cut sweep, supergroup tier (at `group_cut`, else
    the sweep cut below `cut` whose group count is closest to `supergroups`). Returns a dict (tree.json content plus
    working arrays under '_')."""
    ndom = int(dom0.max()) + 1 if (dom0 >= 0).any() else 0
    if ndom == 0:
        raise DomainsError("the partition has no domains: nothing to build a tree from")
    R = domain_profiles(P, dom0, ndom)
    merges = upgma_merges(R)
    cls1 = classes_at(ndom, merges, cut)
    tok, _, _, dom_sizes = class_tokens(dom0, cls1, ndom)
    labels = labels or {}
    label_of = [labels.get(tok[cls1[d]], tok[cls1[d]]) for d in range(ndom)]
    anchor_check(dom_feats, label_of, ndom, cut)
    sweep = [(c, int(max(classes_at(ndom, merges, c))) + 1) for c in SWEEP]
    if group_cut is not None:
        t0_cut = float(group_cut)
    else:
        below = [c for c in sweep if c[0] < cut] or sweep
        t0_cut = min(below, key=lambda c: (abs(c[1] - int(supergroups)), c[0]))[0]
    hex_of_label, doms_of_label = {}, {}
    for d in range(ndom):
        lab = label_of[d]
        hex_of_label[lab] = hex_of_label.get(lab, 0) + int(dom_sizes[d])
        doms_of_label.setdefault(lab, []).append(d)
    cls0 = classes_at(ndom, merges, t0_cut)
    sup_of_label, straddle_of = {}, {}
    for lab, ds in doms_of_label.items():
        votes = {}
        for d in ds:
            votes[int(cls0[d])] = votes.get(int(cls0[d]), 0) + int(dom_sizes[d])
        sup_of_label[lab] = max(votes, key=votes.get)
        straddle_of[lab] = len(votes)
        if len(votes) > 1:
            log.warning("class %s straddles %d supergroups at cut %s; assigned by hexagon majority",
                        lab, len(votes), t0_cut)
    sups = {}
    for lab, g in sup_of_label.items():
        sups.setdefault(g, []).append(lab)
    sup_list = sorted(sups.values(), key=lambda ls: -sum(hex_of_label[x] for x in ls))
    sup_names = [group_name(ls, hex_of_label) for ls in sup_list]
    sup_entries = []
    for i, ls in enumerate(sup_list):
        ordered = sorted(ls, key=lambda x: -hex_of_label[x])
        e = {"token": f"SUP{i + 1:02d}", "name": sup_names[i],
             "classes": [{"label": x, "straddles": straddle_of[x]} for x in ordered]}
        n_str = sum(1 for x in ordered if straddle_of[x] > 1)
        if n_str:
            e["straddling_classes"] = n_str
        sup_entries.append(e)
    tree = {
        "n_domains": ndom, "total_assigned_hex": int(dom_sizes.sum()),
        "t1_cut": float(cut), "t0_cut": float(t0_cut), "sweep": sweep,
        "merges": [[int(a), int(b), float(s)] for a, b, s in merges],     # full precision: a cut replays exactly
        "domains": [{"id": d + 1, "label": label_of[d], "n_hex": int(dom_sizes[d]),
                     "top_factors": dom_feats.get(d + 1, (None, {}, None))[1].get("top_factors", "")}
                    for d in range(ndom)],
        "supergroups": sup_entries,
        "_": {"merges": merges, "label_of": label_of, "cls0": cls0, "cls1": cls1, "sup_list": sup_list,
              "sup_names": sup_names, "hex_of_label": hex_of_label, "doms_of_label": doms_of_label,
              "straddle_of": straddle_of, "dom_sizes": dom_sizes, "topk_col": topk_col},
    }
    return tree


def tree_html(tree, xy, P, factor_ids, dom0, names, model, title_stem, derivation, orient="raw",
              names_note=""):
    """Self-contained 3-tier collapsible HTML (supergroup / class / domain) with embedded thumbnails."""
    w = tree["_"]
    merges, label_of, cls0, cls1 = w["merges"], w["label_of"], w["cls0"], w["cls1"]
    sup_list, sup_names, hex_of_label = w["sup_list"], w["sup_names"], w["hex_of_label"]
    doms_of_label, straddle_of, dom_sizes, topk_col = (w["doms_of_label"], w["straddle_of"], w["dom_sizes"],
                                                        w["topk_col"])
    ndom, t0_cut, t1_cut, total_hex = tree["n_domains"], tree["t0_cut"], tree["t1_cut"], tree["total_assigned_hex"]
    coh0, coh1 = cohesion_at(ndom, merges, t0_cut), cohesion_at(ndom, merges, t1_cut)
    lut = {lab: i for i, lab in enumerate(hex_of_label)}
    lab_arr = np.array([lut[label_of[d]] for d in range(ndom)], np.int32)
    sup_arr = np.zeros(ndom, np.int32)
    for i, ls in enumerate(sup_list):
        for lab in ls:
            sup_arr[lab_arr == lut[lab]] = i
    hex_lab = np.where(dom0 >= 0, lab_arr[np.maximum(dom0, 0)], -1)
    hex_sup = np.where(dom0 >= 0, sup_arr[np.maximum(dom0, 0)], -1)
    masks = [(f"sup{i}", hex_sup == i) for i in range(len(sup_list))]
    masks += [(f"cls{lut[lab]}", hex_lab == lut[lab]) for lab in hex_of_label]
    masks += [(f"dom{d}", dom0 == d) for d in range(ndom)]
    th = thumbnails(xy, dom0, masks, orient)
    names = {str(k): v for k, v in (names or {}).items()}
    esc = html.escape

    def pct(n):
        return f"{100 * n / max(total_hex, 1):.1f}%"

    def factor_table(mask, k=8):
        mp = np.asarray(P[mask]).mean(0)
        am = np.bincount(topk_col[mask], minlength=P.shape[1]) / max(int(mask.sum()), 1)
        tr = "".join(f"<tr><td class='fid'>{esc(model)}-{int(factor_ids[c]):03d}</td>"
                     f"<td>{esc(str(names.get(str(int(factor_ids[c])), '?')))}</td>"
                     f"<td>{mp[c]:.3f}</td><td>{100 * am[c]:.1f}%</td></tr>" for c in np.argsort(-mp)[:k])
        return ('<table class="ft"><tr><th>factor</th><th>name</th><th>mean P</th><th>argmax</th></tr>'
                f"{tr}</table>")

    def coh_text(ds, cls, coh):
        if len({int(cls[d]) for d in ds}) < 2:
            return f"coh {min(coh[d] for d in ds):.2f}"
        u = union_cohesion(ndom, merges, ds)
        return f"coh {u:.2f} (components join below cut)" if u is not None else "coh n/a (components never join)"

    rows = []
    for i, ls in enumerate(sup_list):
        sh = sum(hex_of_label[x] for x in ls)
        sd = sum(len(doms_of_label[x]) for x in ls)
        sup_doms = [d for x in ls for d in doms_of_label[x]]
        nst = sum(1 for x in ls if straddle_of[x] > 1)
        rows.append(f'<details class="sup"><summary><img class="th" src="{th[f"sup{i}"]}">{esc(sup_names[i])} '
                    f'<span class="tok">SUP{i + 1:02d}</span><span class="st">{len(ls)} classes · {sd} domains · '
                    f'{sh:,} hex ({pct(sh)}) · {coh_text(sup_doms, cls0, coh0)}'
                    + (f' (incl. {nst} straddling class{"es" if nst > 1 else ""} pulled in by hex majority)'
                       if nst else "") + "</span></summary>")
        rows.append(factor_table(hex_sup == i))
        for lab in sorted(ls, key=lambda x: -hex_of_label[x]):
            ds = sorted(doms_of_label[lab], key=lambda d: -dom_sizes[d])
            rows.append(f'<details class="cls"><summary><img class="th" src="{th[f"cls{lut[lab]}"]}">'
                        f'DOM.{esc(lab)}<span class="st">{len(ds)} domains · {hex_of_label[lab]:,} hex '
                        f'({pct(hex_of_label[lab])}) · {coh_text(ds, cls1, coh1)}'
                        + (f" · straddles {straddle_of[lab]} groups at cut {t0_cut} (shown under the hex majority)"
                           if straddle_of[lab] > 1 else "") + "</span></summary>")
            rows.append(factor_table(hex_lab == lut[lab]))
            for d in ds:
                tf = fmt_factors(tree["domains"][d]["top_factors"], names, model)
                rows.append(f'<div class="dom"><img class="th td" src="{th[f"dom{d}"]}">D{d + 1:03d}'
                            f'<span class="st">{int(dom_sizes[d]):,} hex · {esc(tf)}</span></div>')
            rows.append("</details>")
        rows.append("</details>")
    sweep_tab = "".join(f"<tr><td>{c:.2f}</td><td>{n}</td></tr>" for c, n in tree["sweep"])
    nstraddle = sum(1 for v in straddle_of.values() if v > 1)
    nest_note = ("" if not nstraddle else
                 f" Except {nstraddle} label(s) whose domains straddle more than one supergroup (their class merges "
                 f"cross the {t0_cut} cut): they sit under their hexagon-majority group and say so in the row.")
    return f"""<!doctype html><meta charset="utf-8">
<title>Domain tree: {esc(model)} {esc(title_stem)}</title>
<style>
 body{{font:14px/1.45 -apple-system,Arial,sans-serif;margin:24px;max-width:960px;color:#222;background:#fff}}
 summary{{cursor:pointer;font-weight:600;padding:2px 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap}}
 details[open]>summary::before{{content:"▾ "}}
 details:not([open])>summary::before{{content:"▸ "}}
 details{{margin:2px 0 2px 18px;border-left:2px solid #ddd;padding-left:8px}}
 details.sup>summary{{font-size:15px}}
 .cls summary{{font-weight:500}}
 .dom{{margin-left:26px;color:#333;display:flex;align-items:center;gap:8px;padding:1px 0}}
 .st{{color:#777;font-weight:400;font-size:12px}}
 .tok{{color:#b60;font-weight:400;font-size:12px}}
 .th{{height:96px;border:1px solid #eee}}
 .td{{height:72px}}
 table{{border-collapse:collapse;font-size:12px;margin:8px 0}}
 td,th{{border:1px solid #ccc;padding:1px 8px;text-align:right}}
 .ft{{margin:4px 0 6px 26px}}
 .ft td,.ft th{{border-color:#e5e5e5}}
 .ft td:nth-child(2){{text-align:left;color:#666}}
 .fid{{font-family:ui-monospace,monospace;font-size:11px}}
 .hdr{{color:#555}}
</style>
<h2>Domain tree: {esc(title_stem)} ({esc(model)})</h2>
<p class="hdr">{ndom} domains · {total_hex:,} assigned hexagons · replay of the UPGMA merge log, anchored to the
partition GeoJSON at cut {t1_cut} (every domain's class reproduced). Supergroup cut {t0_cut} gives
{len(sup_list)} supergroups. Any other height in the sweep below can be composed with
<code>cartoagent domains compose --base-cut</code>.</p>
<p class="hdr"><b>Derivation</b>: {esc(derivation)}. Grouping = UPGMA (average linkage) on per-domain mean factor
posteriors (sqrt, L2, cosine); every tier is a cut of ONE merge tree, so nesting is exact.{nest_note}
<b>Thumbnails</b>: red = the node's hexagons on the assigned-hexagon silhouette (grey), orientation
{esc(orient or "raw")}.
<b>coh</b> = the node's weakest internal merge similarity (1.00 = a single domain never merged); a node that unions
several components of its own cut reports the height at which they actually join.
<b>Factors</b>: top 8 by mean posterior over the node's hexagons; argmax = share of hexagons where that factor is the
top factor. Factor ids are canonical <code>{esc(model)}-###</code>; names are shown as read at partition time
{esc(names_note)}: trust the number, not the name, until the names are approved.
Class labels are DRAFT until the user approves them.</p>
<details><summary>Cut sweep (cosine height → number of groups)</summary>
<table><tr><th>cut</th><th>groups</th></tr>{sweep_tab}</table></details>
{"".join(rows)}
"""


# ======================================================================== compose

def title_groups(groups, tree, cut):
    """(title, doms) per group of the cut, in final-label vocabulary, largest first. Label-pure groups on the coarse
    side of the class level coalesce per label; on the finer side a split label becomes DOM.<L>.G<k>; mixed groups
    are SUP.<top2+n> (deduplicated with #k)."""
    def hexsum(ds):
        return sum(tree["domains"][d]["n_hex"] for d in ds)

    full_of = {}
    for dd in tree["domains"]:
        full_of.setdefault(dd["label"], set()).add(dd["id"] - 1)
    pure, subs, mixed = {}, {}, []
    for doms in groups.values():
        labels = {tree["domains"][d]["label"] for d in doms}
        if len(labels) == 1:
            lab = labels.pop()
            if set(doms) == full_of[lab] or cut <= tree["t1_cut"]:
                pure.setdefault(lab, []).extend(doms)
            else:
                subs.setdefault(lab, []).append(doms)
        else:
            mixed.append(doms)
    titled = [(f"DOM.{lab}", ds) for lab, ds in pure.items()]
    for lab, gs in subs.items():
        for k, ds in enumerate(sorted(gs, key=hexsum, reverse=True), 1):
            titled.append((f"DOM.{lab}.G{k}", ds))
    seen = {}
    for ds in sorted(mixed, key=hexsum, reverse=True):
        hx = {}
        for d in ds:
            dd = tree["domains"][d]
            hx[dd["label"]] = hx.get(dd["label"], 0) + dd["n_hex"]
        ms = sorted(hx, key=lambda x: -hx[x])
        nm = "+".join(ms[:2]) + (f"+{len(ms) - 2}" if len(ms) > 2 else "")
        seen[nm] = seen.get(nm, 0) + 1
        titled.append((f"SUP.{nm}" + (f"#{seen[nm]}" if seen[nm] > 1 else ""), ds))
    titled.sort(key=lambda t: hexsum(t[1]), reverse=True)
    return titled, full_of


def compose_frontier(tree, dom_feats, cls_feats, base_cut=None, expand=(), expand_all=False, region=None,
                     palette=None):
    """The mixed frontier: base groups at `base_cut` (default the tree's supergroup cut), the named groups (or
    classes nested in a SUP group) expanded into their classes and member domains. Returns
    (features [{title, color, rings, level}], titled groups, n_expanded, notes). `region`: a shapely geometry; an
    expanded member domain is kept when it intersects it."""
    from shapely.geometry import Polygon
    cut = float(base_cut) if base_cut is not None else float(tree["t0_cut"])
    n = int(tree["n_domains"])
    cls = classes_at(n, tree["merges"], cut)
    groups = {}
    for d in range(n):
        groups.setdefault(cls[d], []).append(d)
    titled, full_of = title_groups(groups, tree, cut)
    want = set()
    for w in expand or ():
        for part in str(w).split(","):
            part = part.strip().upper()
            if part:
                want.add(part[4:] if part.startswith("DOM.") else part)
    base_names = {t.upper() for t, _ in titled} | {t.upper().split(".", 1)[-1] for t, _ in titled}
    class_names = {lab.upper() for lab in full_of}
    unknown = want - base_names - class_names
    if unknown:
        raise DomainsError(f"--expand names not found at cut {cut}: {sorted(unknown)}; base groups: "
                           f"{', '.join(t for t, _ in titled)}")
    pal = palette or []
    feats, notes = [], []
    n_exp = 0

    def in_region(d):
        if region is None:
            return True
        rings = dom_feats[d + 1][2]
        return any(Polygon(r).intersects(region) for r in rings if len(r) >= 4)

    def dom_rings(doms):
        return [r for d in doms if d + 1 in dom_feats for r in dom_feats[d + 1][2]]

    def emit(title, rings, level):
        k, t = 2, title
        while any(f["title"] == t for f in feats):   # straddle-split label parts
            t = f"{title}#{k}"
            k += 1
        color = pal[len([f for f in feats if f["level"] != "domain"]) % len(pal)] if pal else roimod.DEFAULT_COLOR
        feats.append({"title": t, "color": color, "rings": rings, "level": level})
        return color

    def emit_domains(doms, color):
        kept = [d for d in doms if d + 1 in dom_feats and in_region(d)]
        for d in kept:
            title, _, rings = dom_feats[d + 1]
            feats.append({"title": title, "color": color, "rings": rings, "level": "domain"})
        return len(kept)

    for t, doms in titled:
        tu, bare = t.upper(), t.upper().split(".", 1)[-1]
        grp_want = expand_all or tu in want or bare in want
        by_label = {}
        for d in doms:
            by_label.setdefault(tree["domains"][d]["label"], []).append(d)
        cls_want = [lab for lab in by_label if lab.upper() in want]
        if t.startswith("SUP.") and (grp_want or cls_want):
            n_exp += 1
            for lab in sorted(by_label, key=lambda x: -sum(tree["domains"][d]["n_hex"] for d in by_label[x])):
                ds = by_label[lab]
                rings = (cls_feats[lab][2] if lab in cls_feats and set(ds) == full_of[lab] else dom_rings(ds))
                color = emit(f"DOM.{lab}", rings, "class")
                if expand_all or lab in cls_want:
                    if not emit_domains(ds, color) and region is not None:
                        notes.append(f"DOM.{lab} has no member domain in the region")
        else:
            rings = (cls_feats[t[4:]][2] if t.startswith("DOM.") and t[4:] in cls_feats
                     and set(doms) == full_of.get(t[4:], set()) else dom_rings(doms))
            color = emit(t, rings, "group" if t.startswith("SUP.") or ".G" in t else "class")
            if grp_want or cls_want:
                n_exp += 1
                if not emit_domains(doms, color) and region is not None:
                    notes.append(f"{t} has no member domain in the region")
    return feats, titled, n_exp, notes, cut


def frontier_geometry(feats):
    """Shapely geometry per composed feature, refusing any ring that has no area: the frontier must carry every ring
    it composed. Returns [(feature, geom, parts_in)]."""
    import shapely
    from shapely.geometry import Polygon
    out, lost = [], []
    for f in feats:
        polys = []
        for r in f["rings"]:
            p = Polygon(r) if len(r) >= 4 else Polygon()
            if not p.is_empty and not p.is_valid:
                p = shapely.make_valid(p)
            parts = [q for q in roimod.polygons(p) if q.area > 0]
            if parts:
                polys.append(shapely.union_all(parts))
        if len(polys) < len(f["rings"]):
            lost.append((f["title"], len(f["rings"]) - len(polys), len(f["rings"])))
        if polys:
            g = shapely.union_all(polys)
            g = roimod.exterior_only(g) if roimod.has_holes(g) else g
            out.append((f, g, len(f["rings"])))
    if lost:
        detail = ", ".join(f"{t} ({k}/{n} parts)" for t, k, n in lost)
        raise DomainsError(f"{len(lost)} ROI(s) lost polygon parts: {detail}. Nothing written: the frontier must "
                           "carry every ring it composed; these rings are degenerate in the partition GeoJSON.")
    return out


# ======================================================================== sub-floor sweep

def subfloor_table(df, P, factor_ids, want=(), weights=None):
    """Rank the components under the floor (assignment rows with domain 0).

    Per hexagon: posteriors renormalised to sum 1; top factor j; top mass = theta_j x weight; factor k mass =
    theta_k x weight, where weight is the hexagon's molecule count when measured, else 1 (hexagon units). Per
    component: n_hex, n_mol (sum of counts, or NaN), the dominant factor by summed top mass and its share, and the
    mass of each wanted factor. Rows by n_hex descending. Returns (table, census, n_zero) where census is the
    weighted dominant-factor mass over the whole unassigned territory, largest first."""
    una = df["domain"].to_numpy() == 0
    rows = np.flatnonzero(una)
    K = P.shape[1]
    col = {int(f): i for i, f in enumerate(factor_ids)}
    miss = [k for k in want if int(k) not in col]
    if miss:
        raise DomainsError(f"--factors {','.join(map(str, miss))}: not factors of this model "
                           f"({int(factor_ids.min())}..{int(factor_ids.max())})")
    th = np.asarray(P[rows], np.float64)
    s = th.sum(1)
    zero = s <= 0
    th = np.where(zero[:, None], 0.0, th / np.where(zero, 1.0, s)[:, None])
    w = np.ones(len(rows)) if weights is None else np.asarray(weights, np.float64)[rows]
    top = np.where(zero, 0, th.argmax(1))
    top_m = th[np.arange(len(rows)), top] * w
    comp = df["component"].to_numpy()[rows]
    uniq, inv = np.unique(comp, return_inverse=True)
    D = len(uniq)
    dm = np.zeros((D, K))
    np.add.at(dm, (inv, top), top_m)
    d_hex = np.bincount(inv, minlength=D)
    d_mol = np.bincount(inv, weights=w, minlength=D) if weights is not None else np.full(D, np.nan)
    d_top = dm.argmax(1) if D else np.zeros(0, int)
    d_share = dm.max(1) / np.maximum(dm.sum(1), 1e-9) if D else np.zeros(0)
    out = pd.DataFrame({"component": uniq.astype(int), "n_hex": d_hex.astype(int), "n_mol": d_mol,
                        "top_factor": factor_ids[d_top].astype(int) if D else np.zeros(0, int),
                        "top_share": np.round(d_share, 3)})
    for k in want:
        out[f"f{int(k)}_mass"] = np.bincount(inv, weights=th[:, col[int(k)]] * w, minlength=D)
    out = out.sort_values(["n_hex", "component"], ascending=[False, True], kind="stable").reset_index(drop=True)
    fc = np.zeros(K)
    np.add.at(fc, top, w)
    order = np.argsort(-fc, kind="stable")
    census = [{"factor": int(factor_ids[j]), "mass": float(fc[j]), "share": float(fc[j] / max(fc.sum(), 1e-12))}
              for j in order if fc[j] > 0]
    return out, census, int(zero.sum())


def prep_counts(prep_dir, x, y, pitch):
    """Molecules per partition hexagon from a `fit prep` directory: each hex.txt centre is joined to the nearest
    partition hexagon centre within pitch / sqrt(3); returns (n_mol (N,), share of prep molecules joined)."""
    from cartoagent import hexgrid
    hp = hexgrid.prep_paths(prep_dir)["hex"]
    if not Path(hp).exists():
        raise DomainsError(f"{hp} not found: --prep takes a `cartoagent fit prep` directory")
    px, py, pm = [], [], []
    for _, hx, hy, nm, _ in hexgrid.iter_hex(hp):
        px.append(hx)
        py.append(hy)
        pm.append(nm)
    pm = np.asarray(pm, np.float64)
    idx = hexgrid.assign_to_centres(np.asarray(px), np.asarray(py), x, y, pitch)
    ok = idx >= 0
    n_mol = np.bincount(idx[ok], weights=pm[ok], minlength=len(x))
    return n_mol, float(pm[ok].sum() / max(pm.sum(), 1e-12))
