"""Home check: does a program's own territory carry that program's genes? Presence rule v1 on a census of a fit prep.

Library only; the tissue-domain pipeline wires it into commands. A "bed" is a set of hexagons of one fit prep
directory (`cartoagent fit prep`: hex.txt, hex.json, <model>.results.tsv, <model>.model.tsv). The check asks, for
every (factor, bed) pair with factor mass in the bed, whether the factor's own core genes are enriched there beyond
what random genes of the same abundance reach, beyond the bed's background, and with most of their molecules
attributed to the factor.

Steps, one function per step (`run_beds`, `run_census`, `run_verdicts` run them on files):

  beds        A program's kept units (thin-tier kind not satellite / background), pooled by program, claim the nearest
              target row within pitch / 2; a row claimed by two programs goes to the one with more claiming hexagons
              (ties: the lower id). Targets are the peel rows (then joined to the hex rows within pitch / 4) or the hex
              rows directly. Coarse families (x, y, program) and large program domains (x, y, program, rescued) claim
              the same way. Beds: P<b> (stable peel beds), T<f> (units), CF<f> (coarse families), L<f> (large domains).
  census      Streams the prep's hex.txt with its co-ordered results file (theta; hexgrid.co_ordered, tolerance
              hexgrid.join_tol(pitch)) and the model matrix (beta). Per bed: molecules per gene, theta x molecules
              mass (residency and enrichment -> theta_mass_beds.tsv) and, for every scored (bed, factor) pair, the
              attributed molecules ACC[bed, gene, factor]: each molecule split over the K factors by
              theta_k x beta_norm[g, k], normalised. The attribution is accumulated in groups of beds whose
              accumulators fit `max_acc_mb` (one pass over hex.txt per group), with a memory line per group.
  verdicts    Artifact A from beta (ownership, near tie, relevance-N owned cores, sibling shadows) -> triage (the
              nomination bars; every program's own T<f> / CF<f> / L<f> as "home"; controls) -> rung 2 (core-gene
              composition / raw fold bands at the areal floor) -> rung 1 (owned-mass fractions) -> compose. These give
              the descriptive `verdict` code (GENUINE / MIDDLE / INCONCLUSIVE / NOTPROG-BORROWED / -TAIL /
              -UNLOCALIZED / AMBIENT-DECLARED), with Amendment 23 item 1 (GENUINE needs >= spec_min passing core gene
              specific to the program by the model's fold change) and Amendment 24a (a specific core gene too rare for
              rung 2 counts when the exact Poisson test, stats.poisson_tail, admits it) always on.
  presence    Presence rule v1, the label of record (`presence_v1`): core genes banded at the capped region line
              min(v1_cap, max(v1_lo, v1_q fold of same-abundance-bin genes in the bed)); the recipe-weighted vote;
              an abundance-matched random-core null with Benjamini-Hochberg q (stats.bh) over the pairs with factor
              mass; small cores of 1-2 measurable genes skip the null (both must pass, kept only while the admitted
              pairs' expected chance share is <= v1_chance); the rare-probe background re-band; the credit check
              (>= v1_credit of the evidence genes' molecules attributed to the factor). Labels: 'program supported',
              'genes only', 'no qualifying core evidence', 'unassessable' (and AMBIENT-DECLARED for declared factors).
  reports     home_table (each program's own pair; kept = 'program supported' and not known noise),
              background_flags, region_composition, pool_labels (report only; nothing is dropped).

GENUINE is the descriptive code at the record line (record_pass_line) and never means "program supported". The
nomination bars (res_bar, enr_bar) are triage, not a gate: every pair with factor mass in the bed is scored.

Gate values come from a Parameter file (module `home_check`, docs/adr/0006-parameter-files.md): every threshold,
floor, band and rank is a key with no code default, so a missing one exits 4 naming home_check.<key>. A carto-ops
profile directory (home_check.json) is read unchanged. Only the following stay in code: the labels, the null's
Monte-Carlo draws and seeds (they set the p floor 1 / (n + 1), not a bar), the majority boundaries (pass weight > 0.5,
owned fraction >= 0.5) and the geometry (claims within pitch / 2, peel joins within pitch / 4).

theta from tiles: the results file that `fit prep` writes for the Catalog's own model holds the Catalog's projected
theta (hexagon PMTiles or lda-transform with the Catalog model), not the fit that made the model matrix, so the
integrity check Spearman(theta mass, beta column mass) >= rho_min is reported only there (rho_check off); it is on for
a local fit's results (`cartoagent fit lda`). Sums of theta mass are plain numpy sums (no BLAS product), so the census
does not change with the number of BLAS threads.

Sections: a Sample may carry several Tissue sections. The census keeps the gene, molecule and program references per
section; a bed's reference is its sections' references weighted by the bed's molecules (gene share, enrichment) or
hexagons (density). One section reproduces the no-section path exactly.

Errors are HomeCheckError (exit 4, also a ValueError); a missing gate value is params.ParamsRequired (exit 4).
"""

import json
import logging
import math
import os
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree

from cartoagent import hexgrid, params, stats, tools
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MODULE = "home_check"

# ---- gate keys (module home_check of a Parameter file), by step ------------------------------------------------------
GATES_CENSUS = ("res_bar", "enr_bar", "untheta_mass_max")
GATES_ARTIFACT = ("lam", "near_tie", "core_top_n", "shadow_top_n")
GATES_V1 = ("v1_nbin", "v1_q", "v1_lo", "v1_cap", "v1_alpha", "v1_credit", "v1_chance", "v1_rare_rate",
            "floor_mol_per_hex", "fail_fold")
GATES_VERDICTS = GATES_CENSUS[:2] + GATES_ARTIFACT + GATES_V1 + (
    "record_pass_line", "floor_ref_pitch_um", "not_measured_min_section_count", "not_measured_min_expected",
    "rung2_fail_pass_max", "single_gene_core_w", "rung1_c1", "rung1_c5", "rung1_fail_max", "rung1_carriers_max",
    "spec_rank", "spec_min", "exact_nmin", "exact_fold", "exact_alpha", "rho_min", "theta_cover_min",
    "calibration_pos_min", "bg_rare_q", "bg_own", "bg_fold", "bg_min")
GATES_REPORTS = ("pool_band", "pool_min_size_mult", "region_composition_enr_min")
GATES_ALL = tuple(dict.fromkeys(GATES_CENSUS + GATES_VERDICTS + GATES_REPORTS))

#: Default of units_per_um (coordinate units per tissue micrometre).
UNITS_PER_UM_PROVENANCE = ("CONVENTION: fit prep directories hold Catalog coordinates, which are micrometres; pass the "
                           "Dataset's Expansion factor for an expansion assay")

# ---- fixed by definition (not gates) ---------------------------------------------------------------------------------
NOT_PROGRAM = ("NOTPROG-BORROWED", "NOTPROG-TAIL", "NOTPROG-UNLOCALIZED")
FAILBAND = set(NOT_PROGRAM)
TESTABLE = ("pass", "fail", "scatter-fail", "middle")
SPEC_BANDS = ("pass",)           # Amendment 23 item 1: GENUINE must rest on specific core genes in the pass band
EXACT_BANDS = ("NOT_MEASURED",)  # Amendment 24a: the band whose specific genes the exact test may admit
PRESENCE = ("unassessable", "program supported", "genes only", "no qualifying core evidence")
SUPPORTED = "program supported"
REFERENCES = ("section", "remainder", "remainder_floor")
# The null's Monte-Carlo resolution and seeds (presence rule v1's run of record): not gates, they set the p floor.
V1_N, V1_N2, V1_CH, V1_SEED = 1000, 100_000, 10_000, 20261023   # null draws; at the p floor redrawn at N2 in CH chunks
V1_NCHANCE, V1_CHANCE_K = 10_000, 7919                      # small-core chance draws and seed stride
V1_BAND = {0: "NOT_MEASURED", 1: "pass", 2: "fail", 3: "scatter-fail", 4: "middle"}
#: Attribution accumulator budget per pass over hex.txt, in MB (memory, not a result: a smaller one only adds passes).
MAX_ACC_MB = 1024.0
#: Hex rows per accumulation chunk (memory, not a result).
CHUNK = 250

HOME_COLS = ["ds", "factor", "bed", "mass", "enrichment", "verdict", "tier", "kept", "hex", "presence"]


class HomeCheckError(UserFixableError, ValueError):
    """Inputs the home check cannot use (exit 4)."""


# ======================================================================== gates

class Gates(dict):
    """The home check's gate values, read once from Parameter files (attribute access; `.params` the Params)."""

    params = None

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key) from None


def _as_params(P):
    """A params.Params from: None (no file), a Params, a path / list of paths, or a {key: value} mapping of
    home_check values (each recorded as DECLARED by the caller)."""
    if P is None:
        return params.Params.none()
    if isinstance(P, params.Params):
        return P
    if isinstance(P, dict):
        data = {MODULE: {k: {"value": v, "class": "DECLARED", "source": "caller"} for k, v in P.items()}}
        return params.Params(files=(), data=data)
    return params.load(P)


def gates(P, keys=GATES_ALL):
    """Read `keys` of module home_check at once, before any work: a missing key raises params.ParamsRequired
    (exit 4). P: a Params, Parameter file path(s), a {key: value} mapping, None, or a Gates (extended when keys
    are missing from it)."""
    if isinstance(P, Gates):
        if all(k in P for k in keys):
            return P
        g = Gates({k: P.params.get(MODULE, k) for k in dict.fromkeys(tuple(P) + tuple(keys))})
        g.params = P.params
        return g
    prm = _as_params(P)
    g = Gates({k: prm.get(MODULE, k) for k in keys})
    g.params = prm
    return g


def gates_used(g, removed):
    """{module, files, values: {key: {value, class, origin, source}}, removed} for gates_used.json."""
    rep = {r["key"]: r for r in g.params.report() if r["module"] == MODULE}
    vals = {}
    for k in sorted(g):
        r = rep.get(k, {})
        vals[k] = {"value": g[k], "class": r.get("class"), "origin": r.get("origin"), "source": r.get("source")}
    return {"module": MODULE, "files": list(g.params.files), "values": vals, "removed": removed}


def _gate_log(g, key, what):
    log.info("gate %s.%s=%r: %s", MODULE, key, g[key], what)


def _frame(x):
    """A DataFrame, or a TSV path read as one; None stays None."""
    if x is None or isinstance(x, pd.DataFrame):
        return x
    return pd.read_csv(x, sep="\t")


def _rss_mb():
    """Peak resident memory of this process so far, in MB (ru_maxrss is bytes on macOS, KB on Linux)."""
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / (1 << 20) if sys.platform == "darwin" else r / (1 << 10)
    except Exception:                                           # pragma: no cover (no resource module)
        return float("nan")


# ======================================================================== 1 beds

def claim(uxy, uprog, pxy, pitch):
    """Each (x, y, program) claims its nearest target row within pitch / 2; per row the program with the most claims
    wins (ties: lower id). Returns (program per target row, -1 = none; share of inputs on a row; rows claimed)."""
    uxy = np.asarray(uxy, float).reshape(-1, 2)
    if not len(uxy) or not len(pxy):
        return np.full(len(pxy), -1, np.int64), 0.0, 0
    d, i = cKDTree(np.asarray(pxy, float)).query(uxy)
    ok = d <= pitch / 2
    c = pd.DataFrame({"row": i[ok], "prog": np.asarray(uprog)[ok]}).value_counts().reset_index(name="n")
    c = c.sort_values(["row", "n", "prog"], ascending=[True, False, True]).drop_duplicates("row")
    prog = np.full(len(pxy), -1, np.int64)
    prog[c.row.to_numpy()] = c.prog.to_numpy()
    return prog, float(ok.mean()), int(len(c))


def thin_beds(units, assignments, pxy, pitch, families=None, large=None):
    """units: thin units (unit, program, size, kind); assignments: (x, y, unit); families: coarse family rows
    (x, y, program); large: large program domains (x, y, program, rescued). Returns {"prog", ["cfam"], ["lfam",
    "lres"]}: the claiming program per target row of pxy (-1 none)."""
    kept = units[~units.kind.isin(["satellite", "background"])]
    a = assignments[assignments.unit.isin(kept.unit)]
    uprog = a.unit.map(kept.set_index("unit").program).to_numpy(np.int64)
    prog, share, n = claim(a[["x", "y"]].to_numpy(float), uprog, pxy, pitch)
    log.info("kept units %s of %s (%s hex); pitch %.2f; unit hexagons on a row within pitch/2 %.4f; rows claimed %s; "
             "programs %d", f"{len(kept):,}", f"{len(units):,}", f"{int(kept['size'].sum()):,}", pitch, share,
             f"{n:,}", len(np.unique(prog[prog >= 0])))
    out = dict(prog=prog)
    if families is not None:
        cfam, fshare, fn = claim(families[["x", "y"]].to_numpy(float), families.program.to_numpy(np.int64), pxy, pitch)
        log.info("coarse families: %s hex on a row within pitch/2 %.4f; rows claimed %s; programs %d",
                 f"{len(families):,}", fshare, f"{fn:,}", len(np.unique(cfam[cfam >= 0])))
        out["cfam"] = cfam
    if large is not None:
        lxy = large[["x", "y"]].to_numpy(float)
        lfam, lshare, ln = claim(lxy, large.program.to_numpy(np.int64), pxy, pitch)
        out["lfam"] = lfam
        out["lres"] = claim(lxy, large.rescued.astype(np.int64).to_numpy(), pxy, pitch)[0]
        log.info("large program domains: %s hex on a row within pitch/2 %.4f; rows claimed %s; programs %d",
                 f"{len(large):,}", lshare, f"{ln:,}", len(np.unique(lfam[lfam >= 0])))
    return out


def hex_xy(path):
    """x, y of every hex-file row (columns 2-3 of a punkst hex file), in file order."""
    xs, ys = [], []
    with open(path) as fh:
        for line in fh:
            a = line.find("\t")
            b_ = line.find("\t", a + 1)
            c_ = line.find("\t", b_ + 1)
            xs.append(float(line[a + 1:b_]))
            ys.append(float(line[b_ + 1:c_]))
    return np.column_stack([np.array(xs), np.array(ys)]) if xs else np.zeros((0, 2))


def join_rows(hxy, rxy, tol):
    """Nearest hex row within tol for every row (hexgrid.kdtree_join: peel rows may store float32 coordinates, which
    rounded-key joins would partly drop). Two rows may not claim one hex row."""
    rxy = np.asarray(rxy, np.float64)
    ii, ok, dd = hexgrid.kdtree_join(hxy[:, 0], hxy[:, 1], rxy[:, 0], rxy[:, 1], tol)
    log.info("rows joined %s/%s; max offset %.4f", f"{int(ok.sum()):,}", f"{len(rxy):,}",
             dd[ok].max() if ok.any() else 0)
    return ii, ok


def _on_hex(n_hex, ii, ok, lab):
    out = np.full(n_hex, -9, np.int64)
    out[ii[ok]] = np.asarray(lab)[ok]
    return out


def bed_masks(n_hex, ii, ok, peel_bed=None, peel_ids=(), names=None, prog=None, cfam=None, lfam=None):
    """Beds as (name, bool mask over hex rows), in census order: peel beds P<b> (peel_ids order; `names` renames
    ids), then T<f> (thin units), CF<f> (coarse families) and L<f> (large program domains) in program order. Every
    row of a peel bed must land on a hex row."""
    names = names or {}
    beds = []
    if peel_bed is not None:
        rowbed = _on_hex(n_hex, ii, ok, peel_bed)
        for b in peel_ids:
            want, got = int((peel_bed == b).sum()), int((rowbed == b).sum())
            if got != want:
                raise HomeCheckError(f"peel bed {b}: {got} of {want} rows joined to a hex row")
        beds += [(names.get(b, f"P{b}"), rowbed == b) for b in peel_ids]
    for lab, pre in ((prog, "T"), (cfam, "CF"), (lfam, "L")):
        if lab is None:
            continue
        lab = np.asarray(lab, np.int64)
        row = _on_hex(n_hex, ii, ok, lab)
        for f in sorted(int(v) for v in np.unique(lab[lab >= 0])):
            if int((row == f).sum()) != int((lab[ok] == f).sum()):
                raise HomeCheckError(f"bed {pre}{f}: rows lost in the join to the hex rows")
            beds.append((f"{pre}{f}", row == f))
    return beds


def stable_peel_beds(beds_tsv):
    """Stable peel bed ids in beds.tsv order (bed >= 0, stable == 1, n_hex > 0)."""
    bt = _frame(beds_tsv)
    return [int(b) for b in bt.bed[(bt.bed >= 0) & (bt.stable == 1) & (bt.n_hex > 0)]]


def large_domains(xy, coarse_dom, coarse_lab, factor_ids, families, pitch):
    """Large program domains: every coarse domain as its program's territory. program = the coarse family's program
    when the domain was rescued as one (a program its region's average hides), else the domain's label; unlabelled,
    unrescued domains are left out. families: coarse family rows (x, y, program) or None. Returns a frame x, y,
    program, domain, rescued (one row per hexagon), the input of the L<f> beds."""
    xy = np.asarray(xy, float)
    coarse_dom = np.asarray(coarse_dom)
    fam_prog = np.full(len(xy), -1)
    if families is not None and len(families):
        d, i = cKDTree(xy).query(families[["x", "y"]].to_numpy(float))
        hit = d <= pitch / 4
        fam_prog[i[hit]] = families.program.to_numpy()[hit]
    rows = []
    for dom in np.unique(coarse_dom[coarse_dom >= 0]):
        m = coarse_dom == dom
        fp = fam_prog[m][fam_prog[m] >= 0]
        if len(fp):
            prog, res = int(np.bincount(fp).argmax()), 1
        elif coarse_lab[dom] >= 0:
            prog, res = int(factor_ids[coarse_lab[dom]]), 0
        else:
            continue
        rows.append(pd.DataFrame(dict(x=xy[m, 0], y=xy[m, 1], program=prog, domain=int(dom), rescued=res)))
    cols = ["x", "y", "program", "domain", "rescued"]
    return pd.concat(rows, ignore_index=True)[cols] if rows else pd.DataFrame(columns=cols)


# ======================================================================== 2 census

def _stream(hex_path, theta_path, K, chunk, st, tol):
    """Chunks (h0, TH [H, K] float64, hl, gg, cc) of the hex file with its co-ordered theta rows (hexgrid.co_ordered:
    a hex row takes the next results row when both coordinates agree within tol; a fit may drop rows, which get theta
    0; a results row left over, or matching two hex rows, is refused). Fills st (n_rows, n_nomatch, nomatch_mol)."""
    n_rows = n_nomatch = 0
    nomatch_mol = 0.0
    th_rows, hl_l, tok_l = [], [], []
    chunk0 = 0

    def emit():
        toks = np.concatenate(tok_l) if tok_l else np.zeros((0, 2), np.int64)
        return (chunk0, np.asarray(th_rows, np.float64).reshape(len(th_rows), K), np.concatenate(hl_l),
                toks[:, 0], toks[:, 1].astype(np.float64))

    for i, tk, th in hexgrid.co_ordered(hex_path, theta_path, tol=tol):
        if th is None:                           # unit dropped by the results file
            th = ["0"] * K
            n_nomatch += 1
            nomatch_mol += float(tk[:, 1].sum())
        else:
            th = th[:K]
        loc = len(th_rows)
        th_rows.append(th)
        hl_l.append(np.full(len(tk), loc, np.int64))
        tok_l.append(tk)
        n_rows += 1
        if len(th_rows) >= chunk:
            yield emit()
            chunk0 = i + 1
            th_rows, hl_l, tok_l = [], [], []
    if th_rows:
        yield emit()
    st.update(n_rows=n_rows, n_nomatch=n_nomatch, nomatch_mol=nomatch_mol)


def check_factor_columns(model_cols, theta_path=None, n_census=None):
    """Refuse unless the model's factor columns are the ids 0..K-1 in order and, when given, the results file's
    topic columns (`#random_key x y` then one column per factor) are the same ids in the same order and the census
    holds K factors. Every step indexes factors by position and reports the position as the factor id, so a
    reordered, truncated or extra column would move mass between factors silently."""
    mc = [str(c).strip() for c in model_cols]
    want = [str(k) for k in range(len(mc))]
    if not mc or mc != want:
        raise HomeCheckError(f"model: factor columns must be the factor ids 0..K-1 in order, got {mc[:4]}... "
                             f"({len(mc)} columns)")
    if theta_path is not None:
        with open(theta_path) as fh:
            tc = [t.strip() for t in fh.readline().rstrip("\n").split("\t")[3:]]
        if tc != mc:
            bad = next((i for i, (a, b) in enumerate(zip(tc, mc)) if a != b), min(len(tc), len(mc)))
            raise HomeCheckError(f"{theta_path}: topic columns {len(tc)} ({tc[:4]}...) are not the model's {len(mc)} "
                                 f"factor ids in order (first difference at column {bad}): theta and model are from "
                                 f"different fits")
    if n_census is not None and int(n_census) != len(mc):
        raise HomeCheckError(f"census holds {int(n_census)} factors, the model {len(mc)}: census and model are from "
                             f"different fits")


def _features(hex_path, features=None):
    """Feature names of the hex file in index order: a list as given, a path's first column (a feature.stats.tsv;
    '#' lines skipped), or by default the hex.json dictionary next to hex.txt."""
    if features is None:
        return hexgrid.feature_names(hex_path)
    if isinstance(features, (str, os.PathLike)):
        return hexgrid.read_features(features)
    return [str(f) for f in features]


def read_model(beta_path, hex_path, features=None, theta_path=None):
    """(genes, beta (G, K) float64, feature names, beta row per feature (-1 none)), with the factor columns
    checked against the results file."""
    beta = pd.read_csv(beta_path, sep="\t", index_col=0)
    check_factor_columns(beta.columns, theta_path)
    genes = beta.index.astype(str).to_numpy()
    B = beta.to_numpy(np.float64)
    featnames = _features(hex_path, features)
    gidx = {g: i for i, g in enumerate(genes)}
    brow = np.array([gidx.get(n, -1) for n in featnames], np.int64)
    log.info("beta genes %s x %d factors; hex features %s; features with a beta row %s", f"{len(genes):,}",
             B.shape[1], f"{len(featnames):,}", f"{int((brow >= 0).sum()):,}")
    if not (brow >= 0).any():
        raise HomeCheckError(f"{beta_path}: no hex feature has a row in the model matrix")
    return genes, B, featnames, brow


def census_mass(hex_path, theta_path, beta_path, beds, sections=None, chunk=CHUNK, tol=hexgrid.JOIN_TOL,
                features=None, P=None):
    """Pass 1: per-bed gene counts, molecules and theta mass; per-section references. beds = [(name, bool mask over
    hex rows)]; sections = section id 0..S-1 per hex row (None = one section); tol = the hex / theta join tolerance.
    P: gate values (home_check.untheta_mass_max, the refusal bar for molecules without a theta row)."""
    g = gates(P, ("untheta_mass_max",))
    t0 = time.time()
    genes, B, featnames, brow = read_model(beta_path, hex_path, features, theta_path)
    G, K = B.shape
    F = len(featnames)
    NB = len(beds)
    if not NB:
        raise HomeCheckError("no beds: nothing to census")
    MEMB = np.column_stack([np.asarray(m, bool) for _, m in beds])
    n_hex = len(MEMB)
    sec = np.zeros(n_hex, np.int64) if sections is None else np.asarray(sections, np.int64)
    if len(sec) != n_hex or (len(sec) and sec.min() < 0):
        raise HomeCheckError(f"sections: one id >= 0 per hex row needed ({len(sec)} ids for {n_hex} rows)")
    S = int(sec.max()) + 1 if len(sec) else 1
    BEDGENE = np.zeros((NB, F))
    SECT_GENE = np.zeros((S, F))
    BED_MASS = np.zeros((NB, K))
    SECT_MASS = np.zeros((S, K))
    BEDTOT = np.zeros(NB)
    BEDTOT_S = np.zeros((NB, S))
    SECT_TOT = np.zeros(S)
    st = {}
    for h0, TH, hl, gg, cc in _stream(hex_path, theta_path, K, chunk, st, tol):
        H = len(TH)
        if h0 + H > n_hex:
            raise HomeCheckError(f"{hex_path} has more rows than the bed masks ({n_hex:,})")
        if len(gg) and gg.max() >= F:
            raise HomeCheckError(f"{hex_path}: gene index {int(gg.max())} beyond the {F} features")
        s = TH.sum(1, keepdims=True)
        TH = np.divide(TH, s, out=np.zeros_like(TH), where=s > 0)
        tot = np.bincount(hl, weights=cc, minlength=H)
        sh = sec[h0:h0 + H]
        stk = sh[hl]
        THm = TH * tot[:, None]
        for q in range(S):
            tq = stk == q
            SECT_GENE[q] += np.bincount(gg[tq], weights=cc[tq], minlength=F)
            SECT_TOT[q] += cc[tq].sum()
            SECT_MASS[q] += THm[sh == q].sum(0)
        mb = MEMB[h0:h0 + H]
        for b in np.flatnonzero(mb.any(0)):        # plain sums, no BLAS product: independent of BLAS threads
            rows = mb[:, b]
            BED_MASS[b] += THm[rows].sum(0)
            BEDTOT[b] += tot[rows].sum()
            BEDTOT_S[b] += np.bincount(sh[rows], weights=tot[rows], minlength=S)
            t = rows[hl]
            BEDGENE[b] += np.bincount(gg[t], weights=cc[t], minlength=F)
    n_rows = st.get("n_rows", 0)
    tot_all = float(SECT_TOT.sum())
    log.info("streamed %s hexagons in %.0fs; total molecules %s; hex rows without a theta row %s (%s molecules = "
             "%.4f%%); sections %d; peak memory %.0f MB", f"{n_rows:,}", time.time() - t0, f"{tot_all:,.0f}",
             f"{st.get('n_nomatch', 0):,}", f"{st.get('nomatch_mol', 0):,.0f}",
             100 * st.get("nomatch_mol", 0) / max(tot_all, 1), S, _rss_mb())
    if n_rows != n_hex:
        raise HomeCheckError(f"{hex_path} has {n_rows:,} rows, the bed masks {n_hex:,}")
    _gate_log(g, "untheta_mass_max", f"refuses above it: {st['nomatch_mol']:,.0f} of {tot_all:,.0f} molecules have "
                                     f"no theta row")
    if st["nomatch_mol"] > g.untheta_mass_max * tot_all:
        raise HomeCheckError(f"{st['nomatch_mol']:,.0f} of {tot_all:,.0f} molecules have no theta row, more than "
                             f"home_check.untheta_mass_max = {g.untheta_mass_max:g}: the results file does not "
                             f"cover the hex file")
    nhex = np.array([int(np.asarray(m, bool)[:n_rows].sum()) for _, m in beds], np.float64)
    nhex_s = np.array([np.bincount(sec[np.asarray(m, bool)], minlength=S) for _, m in beds], np.float64).reshape(NB, S)
    return dict(genes=list(genes), features=list(featnames), beds=[n for n, _ in beds], bedgene=BEDGENE,
                sect_gene=SECT_GENE, bed_mass=BED_MASS, sect_mass=SECT_MASS, bedtot=BEDTOT, bedtot_s=BEDTOT_S,
                sect_tot=SECT_TOT, nhex=nhex, nhex_s=nhex_s, n_rows=np.bincount(sec, minlength=S).astype(np.float64),
                n_nomatch=st["n_nomatch"], nomatch_mol=st["nomatch_mol"])


def theta_mass_table(c, reference="section"):
    """factor x bed mass, residency (bed mass / the factor's total mass), enrichment (the bed's factor share over its
    sections' reference share, molecule-weighted). reference "remainder": over its sections MINUS the bed itself
    (pooled over the bed's sections), so a bed that fills most of a small section is not compared mostly with
    itself; no factor mass left outside the bed -> enrichment nan."""
    bm, sm, bt, stt = c["bed_mass"], c["sect_mass"], c["bedtot"], c["sect_tot"]
    S = len(stt)
    smass = sm.sum(0)
    if reference == "remainder":
        inS = c["nhex_s"] > 0
        with np.errstate(divide="ignore", invalid="ignore"):
            kref = (inS @ sm - bm) / (inS @ stt - bt)[:, None]
    elif S == 1:
        kref = np.broadcast_to(sm[0] / stt[0], bm.shape)
    else:
        with np.errstate(divide="ignore", invalid="ignore"):
            kref = (c["bedtot_s"] @ (sm / stt[:, None])) / bt[:, None]
    rows = []
    for b, name in enumerate(c["beds"]):
        for k in range(bm.shape[1]):
            m = bm[b, k]
            res = m / smass[k] if smass[k] > 0 else np.nan
            enr = (m / bt[b]) / kref[b, k] if bt[b] > 0 and kref[b, k] > 0 else np.nan
            rows.append((k, name, m, res, enr))
    return pd.DataFrame(rows, columns=["factor", "bed", "mass", "residency", "enrichment"])


def _scatter(acc_b, rows, vals):
    """acc_b[rows] += vals, duplicates in rows summed (O(tokens x K))."""
    u, inv = np.unique(rows, return_inverse=True)
    n = len(rows)
    M = csr_matrix((np.ones(n), (inv, np.arange(n))), shape=(len(u), n))
    acc_b[u] += M @ vals


def _bed_groups(cols, G, max_acc_mb):
    """Consecutive groups of bed indices whose float64 accumulators (G x factors per bed) fit max_acc_mb each (a bed
    larger than the budget gets a group of its own)."""
    groups, cur, size = [], [], 0.0
    for b in sorted(cols):
        mb = G * len(cols[b]) * 8 / 2 ** 20
        if cur and size + mb > max_acc_mb:
            groups.append(cur)
            cur, size = [], 0.0
        cur.append(b)
        size += mb
    if cur:
        groups.append(cur)
    return groups


def census_attribution(hex_path, theta_path, beta_path, beds, pairs, chunk=CHUNK, tol=hexgrid.JOIN_TOL,
                       features=None, max_acc_mb=MAX_ACC_MB):
    """Pass 2: ACC[bed, :, k] for the given (k, bed name) pairs only -> {(bed index, k): float32 (G,)}. Per molecule:
    responsibility theta_k x beta_norm[g, k] over all K, normalised, times its count. Beds are processed in groups
    whose accumulators fit max_acc_mb (one pass over hex.txt per group); the result does not depend on the grouping."""
    genes, B, featnames, brow = read_model(beta_path, hex_path, features, theta_path)
    G, K = B.shape
    Bn32 = (B / np.maximum(B.sum(0, keepdims=True), 1e-300)).astype(np.float32)
    bi = {n: i for i, (n, _) in enumerate(beds)}
    cols = {}
    for k, bed in pairs:
        if bed not in bi:
            raise HomeCheckError(f"attribution pair ({k}, {bed}): {bed} is not a census bed")
        cols.setdefault(bi[bed], []).append(int(k))
    cols = {b: sorted(set(ks)) for b, ks in cols.items()}
    groups = _bed_groups(cols, G, max_acc_mb)
    n_pairs = sum(len(v) for v in cols.values())
    log.info("attribution: %s pairs over %d beds; accumulators %.1f MB in %d pass(es) over the hex file (budget "
             "%g MB); result %.1f MB float32", f"{n_pairs:,}", len(cols), G * n_pairs * 8 / 2 ** 20, len(groups),
             max_acc_mb, G * n_pairs * 4 / 2 ** 20)
    out = {}
    for gno, bl in enumerate(groups):
        t0 = time.time()
        acc = {b: np.zeros((G, len(cols[b]))) for b in bl}
        MEMB = np.column_stack([np.asarray(beds[b][1], bool) for b in bl])
        any_bed = MEMB.any(1)
        st = {}
        for h0, TH, hl, gg, cc in _stream(hex_path, theta_path, K, chunk, st, tol):
            H = len(TH)
            s = TH.sum(1, keepdims=True)
            TH = np.divide(TH, s, out=np.zeros_like(TH), where=s > 0)
            mb = MEMB[h0:h0 + H]
            br = brow[gg]                            # attribution: beta-mapped tokens in a bed of this group
            sel = any_bed[h0:h0 + H][hl] & (br >= 0)
            if not sel.any():
                continue
            hl_s, br_s, cc_s = hl[sel], br[sel], cc[sel]
            num = TH[hl_s].astype(np.float32) * Bn32[br_s]
            den = num.sum(1)
            ok = den > 0
            resp = np.zeros_like(num)
            resp[ok] = num[ok] * (cc_s[ok] / den[ok])[:, None].astype(np.float32)
            resp = resp.astype(np.float64)
            for j, b in enumerate(bl):
                t = mb[hl_s, j]
                if not t.any():
                    continue
                _scatter(acc[b], br_s[t], resp[t][:, cols[b]])
        for b in bl:
            for j, k in enumerate(cols[b]):
                out[(b, k)] = acc[b][:, j].astype(np.float32)
        del acc
        log.info("attribution pass %d/%d: %d beds in %.0fs; peak memory %.0f MB", gno + 1, len(groups), len(bl),
                 time.time() - t0, _rss_mb())
    return out


def nominate(tm, beds, controls=(), P=None):
    """Triage: (k, bed) -> why, for residency >= res_bar or enrichment >= enr_bar; a program's own T<f> / CF<f> /
    L<f> as "home"; controls (factor, bed, role pos|neg) as "control". Returns (pairs, positive controls, negative
    controls). The bars are triage (the nominated_by column), not a gate: rule v1 scores every pair with factor
    mass."""
    g = gates(P, ("res_bar", "enr_bar"))
    known_good = [(int(k), b) for k, b, r in controls if r == "pos"]
    known_bad = [(int(k), b) for k, b, r in controls if r == "neg"]
    known_bad = [pr for pr in known_bad if pr not in known_good]
    for _, b in known_good + known_bad:
        if b not in beds:
            raise HomeCheckError(f"control bed {b} is not a census bed")
    pairs = {}
    sub = tm[tm.bed.isin(list(beds))]
    for (k, bed), r in sub.set_index(["factor", "bed"]).iterrows():
        why = []
        if r.residency >= g.res_bar:
            why.append("residency")
        if r.enrichment >= g.enr_bar:
            why.append("enrichment")
        if why:
            pairs[(int(k), bed)] = "+".join(why)
    _gate_log(g, "res_bar", f"with enr_bar={g.enr_bar!r}: {len(pairs):,} of {len(sub):,} factor x bed pairs reach a "
                            f"triage bar (triage only: every pair with factor mass is scored)")
    for bed in beds:                               # a program's own pooled units / family / domain are always tested
        for pre in ("T", "CF", "L"):
            if bed.startswith(pre) and bed[len(pre):].isdigit():
                pairs.setdefault((int(bed[len(pre):]), bed), "home")
                break
    for k, bed in known_good + known_bad:
        pairs.setdefault((k, bed), "control")
    return pairs, known_good, known_bad


def scored_pairs(bed_mass, beds, nominated):
    """Presence rule v1's pair set: every (k, bed) with factor mass in the bed, plus the nominated ones (home,
    controls) -> {(k, bed): nominated_by ("" when only scored)}."""
    out = {(int(k), bed): "" for b, bed in enumerate(beds) for k in np.flatnonzero(np.asarray(bed_mass)[b] > 0)}
    out.update(nominated)
    return out


def census(hex_path, theta_path, beta_path, beds, out_dir, controls=(), sections=None, chunk=CHUNK,
           tol=hexgrid.JOIN_TOL, features=None, max_acc_mb=MAX_ACC_MB, P=None):
    """Both passes; writes theta_mass_beds.tsv and census.npz to out_dir. The triage is read back from the written
    table (%.6g), as the verdict step reads it. The attribution covers every pair with factor mass in the bed plus
    the nominated ones. Returns (census dict, attribution dict)."""
    g = gates(P, GATES_CENSUS)
    os.makedirs(out_dir, exist_ok=True)
    c = census_mass(hex_path, theta_path, beta_path, beds, sections, chunk, tol, features, P=g)
    tm_path = os.path.join(out_dir, "theta_mass_beds.tsv")
    theta_mass_table(c).to_csv(tm_path, sep="\t", index=False, float_format="%.6g")
    tm = pd.read_csv(tm_path, sep="\t")
    nom, _, _ = nominate(tm, c["beds"], controls, P=g)
    pairs = scored_pairs(c["bed_mass"], c["beds"], nom)
    log.info("scored pairs %s (factor mass in the bed; %s nominated; of %s factor x bed); attribution pass",
             f"{len(pairs):,}", f"{len(nom):,}", f"{len(tm):,}")
    acc = census_attribution(hex_path, theta_path, beta_path, beds, pairs, chunk, tol, features, max_acc_mb)
    write_census(os.path.join(out_dir, "census.npz"), c, acc)
    return c, acc


def write_census(path, c, acc):
    keys = sorted(acc)
    np.savez_compressed(
        path, acc=np.array([acc[p] for p in keys], np.float32).reshape(len(keys), len(c["genes"])),
        acc_pairs=np.array(keys, np.int64).reshape(len(keys), 2),
        bed_mass=c["bed_mass"], sect_mass=c["sect_mass"], bedtot=c["bedtot"], bedtot_s=c["bedtot_s"],
        sect_tot=c["sect_tot"], nhex=c["nhex"], nhex_s=c["nhex_s"], n_rows=c["n_rows"],
        bedgene=c["bedgene"], sect_gene=c["sect_gene"],
        genes=np.array(c["genes"], "U"), beds=np.array(c["beds"], "U"), features=np.array(c["features"], "U"))


def load_census(path):
    """A census.npz (or the census directory holding it) -> dict; acc as {(bed index, k): float32 (G,)}; the
    directory's census.json (when present) as `meta`."""
    p = Path(path)
    if p.is_dir():
        p = p / "census.npz"
    if not p.exists():
        raise HomeCheckError(f"{p}: no census (run the census step first)")
    z = np.load(p)
    c = {k: z[k] for k in z.files}
    for k in ("beds", "genes", "features"):
        c[k] = [str(x) for x in c[k]]
    c["acc"] = {(int(b), int(k)): c["acc"][i] for i, (b, k) in enumerate(c["acc_pairs"])}
    meta = p.parent / "census.json"
    c["meta"] = json.loads(meta.read_text()) if meta.exists() else {}
    return c


# ======================================================================== 3 verdicts

def artifact_a(Bm, genes, drop=(), P=None):
    """Ownership, near tie, relevance-N owned cores and sibling shadows from beta alone (gates lam, near_tie,
    core_top_n, shadow_top_n)."""
    gt = gates(P, GATES_ARTIFACT)
    G, K = Bm.shape
    Bnm = Bm / np.maximum(Bm.sum(0, keepdims=True), 1e-300)     # recipe share P(g|k)
    Own = Bm / np.maximum(Bm.sum(1, keepdims=True), 1e-300)     # ownership
    Pg = np.maximum(Bm.sum(1) / Bm.sum(), 1e-300)
    relm = gt.lam * np.log(np.maximum(Bnm, 1e-300)) + (1 - gt.lam) * np.log(np.maximum(Bnm, 1e-300) / Pg[:, None])
    order = np.argsort(Own, axis=1)
    owner = order[:, -1]
    rank2 = order[:, -2] if K > 1 else order[:, -1]
    ar = np.arange(G)
    own_share = Own[ar, owner]
    near_tie = own_share < gt.near_tie * Own[ar, rank2] if K > 1 else np.zeros(G, bool)
    own_share = np.array([float(f"{x:.6g}") for x in own_share])  # reported at the precision of a written table
    relN = {k: list(np.argsort(relm[:, k])[::-1][:gt.core_top_n]) for k in range(K)}
    drop = set(drop)
    core_of = {k: [genes[g] for g in relN[k] if owner[g] == k and genes[g] not in drop] for k in range(K)}
    owner_cc = Own.argmax(1)
    shadow = {}
    ns = gt.shadow_top_n
    for k in range(K):
        top = np.argsort(Bnm[:, k])[::-1][:ns]
        b10 = owner_cc[top] != k
        if b10.sum() == ns:
            cred, cnt = np.unique(owner_cc[top][b10], return_counts=True)
            shadow[k] = int(cred[cnt.argmax()])
    return dict(Bnm=Bnm, Own=Own, owner=owner, rank2=rank2, near_tie=near_tie, own_share=own_share,
                fmass=Bm.sum(0) / Bm.sum(), rel20=relN, core_of=core_of, shadow=shadow)


def specificity(Bm, rank=None, P=None):
    """Amendment 23: (G, K) bool, gene within factor k's top `rank` by fold change P(g|k) / P(g|not k) from beta.
    rank None = the gate spec_rank."""
    if rank is None:
        rank = gates(P, ("spec_rank",)).spec_rank
    ck, cg, tot = Bm.sum(0), Bm.sum(1), Bm.sum()
    rest = (cg[:, None] - Bm) / np.maximum(tot - ck, 1e-300)[None, :]
    fc = (Bm / np.maximum(ck, 1e-300)[None, :]) / np.maximum(rest, 1e-300)
    o = np.argsort(-fc, axis=0, kind="stable")
    spec = np.zeros(Bm.shape, bool)
    spec[o[:rank], np.arange(Bm.shape[1])[None, :]] = True
    return spec


def exact_rare(st, P=None):
    """Amendment 24a on one gene's rung-2 stats st = (count, mol / hex, comp, raw, expected, section count):
    (admitted, p). Admitted when count >= exact_nmin, raw >= exact_fold and P(X >= count | Poisson(mu)) < exact_alpha
    (stats.poisson_tail), mu the section-rate expectation count / raw (the gene's per-hexagon rate in its sections x
    the bed's hexagons), not the share-based `expected` in st."""
    g = gates(P, ("exact_nmin", "exact_fold", "exact_alpha"))
    if st is None:
        return False, np.nan
    cnt, _, _, raw, _, _ = st
    n = int(round(float(cnt)))
    if n < g.exact_nmin or not raw >= g.exact_fold:
        return False, np.nan
    p = stats.poisson_tail(n, float(cnt) / raw)
    return bool(p < g.exact_alpha), p


# ---------------------------------------------------------------- presence rule v1

def abundance_bins(total, nbin=None, P=None):
    """v1_nbin equal-count bins of the panel by total molecules (rank 'first'): (bin per feature, members per bin)."""
    if nbin is None:
        nbin = gates(P, ("v1_nbin",)).v1_nbin
    nbin = int(nbin)
    rank = pd.Series(np.asarray(total, np.float64)).rank(method="first").to_numpy()
    gbin = np.minimum((rank - 1) * nbin // len(rank), nbin - 1).astype(int)
    return gbin, [np.flatnonzero(gbin == j) for j in range(nbin)]


def region_line(comp, nm, gbin, nbin=None, P=None):
    """The capped region line (NB, F): per bed and abundance bin, the v1_q quantile fold of the bin's measurable
    genes, never below v1_lo (no measurable gene -> no region line, so the cap), then capped at v1_cap:
    min(cap, max(lo, q))."""
    g = gates(P, ("v1_nbin", "v1_q", "v1_lo", "v1_cap"))
    nbin = int(g.v1_nbin if nbin is None else nbin)
    thr = np.zeros(comp.shape)
    for j in range(nbin):
        cols = gbin == j
        if not cols.any():
            continue
        v = np.where(nm[:, cols], np.nan, comp[:, cols])
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)       # an all-unmeasured bin in a bed: no region line
            q = np.nanquantile(v, g.v1_q, axis=1)
        thr[:, cols] = np.maximum(np.nan_to_num(q, nan=np.inf), g.v1_lo)[:, None]
    return np.minimum(thr, g.v1_cap)


def v1_bands(comp, mph, raw, nm, line, floor, fail_fold):
    """Rung-2 bands as int codes (V1_BAND) at a per-gene line (array or scalar), in rung 2's precedence."""
    b = np.full(comp.shape, 4, np.int8)
    with np.errstate(invalid="ignore"):
        b[(raw <= fail_fold) & (mph < floor)] = 3
        b[comp <= fail_fold] = 2
        b[(comp >= line) & (mph >= floor)] = 1
    b[nm] = 0
    return b


def v1_score(band, idx, w):
    """The vote of the core idx (feature indices; any leading draw axes) with recipe weights w, in every bed:
    (pass weight, vote) over the measurable genes. vote = pass weight > 0.5 and > fail weight."""
    bd = np.moveaxis(band[:, idx], 0, -2)
    t = bd > 0
    ww = np.where(t, w, 0.0)
    tot = ww.sum(-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        pw = np.nan_to_num(np.where(bd == 1, ww, 0).sum(-1) / tot)
        fw = np.nan_to_num(np.where((bd == 2) | (bd == 3), ww, 0).sum(-1) / tot)
    return pw, (tot > 0) & (pw > 0.5) & (pw > fw)


def v1_null(band, idx, w, pools, k, n=V1_N, n2=V1_N2, ch=V1_CH, seed=V1_SEED):
    """Null A: each core gene replaced by a random gene of its abundance bin (pools exclude the factor's own core),
    keeping its weight, banded with the same line. p = (1 + #null pass weight >= observed) / (n + 1); redrawn at n2
    when a passing bed sits at the p floor. Returns (pass weight, vote, p, draws) per bed; an empty pool -> p nan."""
    pw_o, pass_o = v1_score(band, idx, w)
    B = band.shape[0]
    if any(len(pl) == 0 for pl in pools):
        return pw_o, pass_o, np.full(B, np.nan), np.zeros(B, int)
    rng = np.random.default_rng(seed + k)
    draws = np.stack([rng.choice(pl, n) for pl in pools], axis=1)
    pw_n, _ = v1_score(band, draws, w)
    p = (1 + (pw_n >= pw_o[None, :]).sum(0)) / (n + 1)
    nd = np.full(B, n)
    if (p[pass_o] <= 1 / (n + 1) + 1e-12).any():
        ge = np.zeros(B)
        for c_ in range(n2 // ch):
            r2 = np.random.default_rng(seed + 1000 * (k + 1) + c_)
            pw_n, _ = v1_score(band, np.stack([r2.choice(pl, ch) for pl in pools], axis=1), w)
            ge += (pw_n >= pw_o[None, :]).sum(0)
        p = (1 + ge) / (n2 + 1)
        nd[:] = n2
    return pw_o, pass_o, p, nd


def background_floor(comp, dens, floor, P=None):
    """The rare-probe background per bed: median fold of the probes whose reference rate is under v1_rare_rate
    mol / hex at the declared floor floor_mol_per_hex (scaled with the floor), never below 1. No rare probe -> nan
    (the background check then fails closed)."""
    g = gates(P, ("v1_rare_rate", "floor_mol_per_hex"))
    rare = dens < g.v1_rare_rate * floor / g.floor_mol_per_hex
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        m = np.nanmedian(np.where(rare, comp, np.nan), axis=1)
    return np.maximum(m, 1.0)


def small_core_chance(comp, mph, nm, line, b, k, meas_idx, own, gbin, members, floor):
    """The chance that random same-bin genes in place of the 1-2 measurable core genes ALL pass in bed b."""
    rng = np.random.default_rng(V1_SEED + V1_CHANCE_K * k + b)
    pools = [np.array([x for x in members[gbin[x0]] if x not in own]) for x0 in meas_idx]
    if any(len(pl) == 0 for pl in pools):
        return np.nan
    dr = np.stack([rng.choice(pl, V1_NCHANCE) for pl in pools], axis=1)
    with np.errstate(invalid="ignore"):
        ok = (comp[b][dr] >= line[b][dr]) & (mph[b][dr] >= floor) & ~nm[b][dr]
    return float(ok.all(1).mean())


def presence_v1(comp, mph, raw, nm, dens, bedgene, bed_mass, cores, total, floor, acc_of, P=None):
    """Presence rule v1 on one census. comp / mph / raw / nm / dens: (NB, F) composition fold, molecules per hexagon,
    raw fold, not-measured mask and reference rate; bedgene (NB, F); bed_mass (NB, K); cores {k: (feature idx, beta
    gene idx, recipe weights, gene names)} (on-panel owned cores, declared factors left out); total (F,) molecules
    per feature (the abundance bins); acc_of(b, k) -> (G,) attributed molecules. Returns ({(k, b): fields}, summary).
    Pairs without factor mass in the bed are not scored (outside the BH universe)."""
    g = gates(P, GATES_V1)
    NB = comp.shape[0]
    gbin, members = abundance_bins(total, P=g)
    L = region_line(comp, nm, gbin, P=g)
    band = v1_bands(comp, mph, raw, nm, L, floor, g.fail_fold)
    bfl = background_floor(comp, dens, floor, P=g)
    with np.errstate(invalid="ignore", divide="ignore"):
        band_bg = v1_bands(comp / bfl[:, None], mph, raw, nm, L, floor, g.fail_fold)
    ks = sorted(cores)
    Pm = np.ones((len(ks), NB))
    per = {}
    n_undrawable = 0
    for i, k in enumerate(ks):
        idx, gidx, w, names = cores[k]
        own = set(idx.tolist())
        pools = [np.array([x for x in members[gbin[x0]] if x not in own]) for x0 in idx]
        pw, vote, p, nd = v1_null(band, idx, w, pools, k)
        vote = vote & (bed_mass[:, k] > 0)
        _, vote_bg = v1_score(band_bg, idx, w)
        n_undrawable += int((vote & np.isnan(p)).sum())
        # BH over the pairs with factor mass in the bed; a non-passing pair or an undrawable null enters at p = 1
        Pm[i] = np.where(vote & ~np.isnan(p), p, 1.0)
        per[k] = (pw, vote, p, nd, vote_bg)
    pos = (np.asarray(bed_mass)[:, ks] > 0).T if ks else np.zeros(Pm.shape, bool)
    Q = np.ones_like(Pm)
    if pos.any():
        Q[pos] = stats.bh(Pm[pos])
    out = {}
    for i, k in enumerate(ks):
        idx, gidx, w, names = cores[k]
        pw, vote, p, nd, vote_bg = per[k]
        own = set(idx.tolist())
        for b in range(NB):
            if not bed_mass[b, k] > 0:
                continue
            bd, bb = band[b, idx], band_bg[b, idx]
            meas, pas, ev = bd > 0, bd == 1, (bd == 1) & (bb == 1)
            n_meas, n_pass = int(meas.sum()), int(pas.sum())
            credit, pch = np.nan, np.nan
            if vote[b]:
                ne = bedgene[b, idx[ev]].sum()
                a = acc_of(b, k)
                credit = float(a[gidx[ev]].sum() / ne) if ne > 0 else np.nan
                if n_meas in (1, 2):
                    pch = small_core_chance(comp, mph, nm, L, b, k, idx[meas], own, gbin, members, floor)
            out[(k, b)] = dict(
                v1_vote=bool(vote[b]), v1_pass_w=round(float(pw[b]), 4), v1_null_p=float(p[b]),
                v1_null_q=float(Q[i, b]), v1_ndraw=int(nd[b]), v1_bg_floor=float(bfl[b]), v1_bg_pass=bool(vote_bg[b]),
                v1_credit=credit, v1_n_meas=n_meas, v1_n_pass=n_pass, v1_p_chance=pch,
                evidence_genes=",".join(names[j] for j in np.flatnonzero(bb == 1)),
                v1_genes=";".join(f"{names[j]}:{V1_BAND[int(bd[j])]}@{L[b, idx[j]]:.3g}" for j in range(len(idx))))
    # small cores: kept only while the admitted pairs' expected chance share is <= v1_chance
    small = {key: 1 <= r["v1_n_meas"] <= 2 for key, r in out.items()}
    base = {key: r["v1_vote"] and r["v1_bg_pass"] and r["v1_credit"] >= g.v1_credit for key, r in out.items()}
    chance_nan = {key for key, r in out.items() if base[key] and small[key] and r["v1_n_pass"] == r["v1_n_meas"] == 2
                  and np.isnan(r["v1_p_chance"])}       # no same-bin genes to draw: unknown chance -> not admitted
    sm_ok = {key: r["v1_n_pass"] == r["v1_n_meas"] == 2 and key not in chance_nan for key, r in out.items()}
    adm = [key for key in out if base[key] and small[key] and sm_ok[key]]
    exp_chance = float(sum(out[key]["v1_p_chance"] for key in adm))
    keep = len(adm) == 0 or exp_chance <= g.v1_chance * len(adm)
    for key, r in out.items():
        nullok = (keep and sm_ok[key]) if small[key] else r["v1_null_q"] < g.v1_alpha
        sup = bool(base[key] and nullok)
        r["small_core"] = int(sup and small[key])
        r["presence_v1"] = ("unassessable" if r["v1_n_meas"] == 0 else SUPPORTED if sup else
                            "genes only" if r["evidence_genes"] else "no qualifying core evidence")
    summary = dict(line="capped", small_core_admitted=len(adm), small_core_expected_chance=round(exp_chance, 4),
                   small_core_exception="kept" if keep else "withdrawn",
                   beds_without_rare_probe=int(np.isnan(bfl).sum()),
                   null_undrawable=n_undrawable, small_core_chance_undrawable=len(chance_nan))
    return out, summary


# ---------------------------------------------------------------- the verdict pass

def verdicts(c, tm, Bm, pitch_um, declared=None, known_noise=(), noise_cand=(), controls=(), drop=(), rho_check=True,
             reference="section", P=None):
    """The verdict pass on one census -> (pair_verdicts DataFrame, STATUS dict). Every pair with factor mass in the bed
    is scored. rho_check: refuse when Spearman(theta mass, beta column mass) < rho_min (theta from the same fit as
    beta); False reports it only (theta from tiles: a projection). reference: "section" (the bed's sections),
    "remainder" (its sections minus the bed) or "remainder_floor" (the remainder only when it holds at least the
    bed's own molecules). The STATUS dict carries `_gates` (values used and what each gate removed), which
    run_verdicts writes to gates_used.json, never into STATUS.json."""
    if reference not in REFERENCES:
        raise HomeCheckError(f"reference must be one of {REFERENCES}, got {reference!r}")
    gt = gates(P, GATES_VERDICTS)           # `gt`, not `g`: the nested helpers loop over genes as `g`
    declared = declared or {}
    known_noise, noise_cand = set(known_noise), set(noise_cand)
    FLOOR_DECL = gt.floor_mol_per_hex
    FLOOR = FLOOR_DECL * (pitch_um / gt.floor_ref_pitch_um) ** 2   # areal density
    log.info("floor %.4f mol/hex (declared %g at %g um)", FLOOR, FLOOR_DECL, gt.floor_ref_pitch_um)
    used = {}
    NM_SC, NM_EXP = gt.not_measured_min_section_count, gt.not_measured_min_expected
    LINE3, FAILF = gt.record_pass_line, gt.fail_fold
    genes, beds, features = c["genes"], c["beds"], c["features"]
    G, K = Bm.shape
    if len(genes) != G:
        raise HomeCheckError(f"the model has {G} genes, the census {len(genes)}: different model matrices")
    gi = {g: i for i, g in enumerate(genes)}
    bi = {b: i for i, b in enumerate(beds)}
    fi = {g: i for i, g in enumerate(features)}
    bedtot, bedgene, nhex = c["bedtot"], c["bedgene"], c["nhex"]
    A = artifact_a(Bm, genes, drop, P=gt)
    Bnm, owner, rank2, near_tie, own_share = A["Bnm"], A["owner"], A["rank2"], A["near_tie"], A["own_share"]
    core_of, shadow = A["core_of"], A["shadow"]
    spec = specificity(Bm, P=gt)
    sz = np.array([len(core_of[k]) for k in range(K)])
    log.info("cores: factors with a core %d/%d; size median %s; strict sibling-shadows %d", int((sz > 0).sum()), K,
             f"{np.median(sz[sz > 0]):.0f}" if (sz > 0).any() else "-", len(shadow))
    sect_tot = c["sect_tot"]
    cover = float(c["sect_mass"].sum()) / max(float(sect_tot.sum()), 1e-300)
    rho = pd.Series(c["sect_mass"].sum(0)).corr(pd.Series(Bm.sum(0)), method="spearman")
    used["rho_min"] = dict(observed=float(rho), checked=bool(rho_check))
    verdict_rho = ("reported only: theta from tiles" if not rho_check
                   else "passes" if rho >= gt.rho_min else "refuses")
    _gate_log(gt, "rho_min", f"Spearman(theta mass, beta column mass) {rho:.4f} ({verdict_rho})")
    if rho_check and not rho >= gt.rho_min:
        raise HomeCheckError(f"Spearman(theta mass, beta column mass) {rho:.4f} < home_check.rho_min {gt.rho_min}: the "
                             f"results and the model look like different fits (seed / K / run); theta projected "
                             f"from tiles is checked with rho_check off")
    used["theta_cover_min"] = dict(observed=cover)
    _gate_log(gt, "theta_cover_min", f"theta mass / molecules {cover:.5f}")
    if cover < gt.theta_cover_min:
        raise HomeCheckError(f"theta mass covers {cover:.5f} of the molecules, under home_check.theta_cover_min "
                             f"{gt.theta_cover_min}: too many hexagons carry no theta")
    mol_hex = float(sect_tot.sum()) / max(float(c["n_rows"].sum()), 1.0)
    log.info("molecules per hexagon %.1f (the floor %.4f mol/hex is scaled for lattice area only; reported, not "
             "adjusted for depth)", mol_hex, FLOOR)

    S = len(sect_tot)
    sg, nr = c["sect_gene"], c["n_rows"]
    one = (sg[0] / float(sect_tot[0]), sg[0] / float(nr[0]), sg[0]) if S == 1 else None
    refcache = {}

    def section_ref(b):
        if S == 1:
            return one
        w, h = c["bedtot_s"][b], c["nhex_s"][b]
        with np.errstate(divide="ignore", invalid="ignore"):
            gsh = (w @ (sg / sect_tot[:, None])) / w.sum()
            gde = (h @ (sg / nr[:, None])) / h.sum()
        return gsh, gde, sg[h > 0].sum(0)

    def ref(b):
        """gene share, gene density and section count references of bed b."""
        if b in refcache:
            return refcache[b]
        if reference in ("remainder", "remainder_floor"):
            inS = c["nhex_s"][b] > 0
            if reference == "remainder_floor" and \
                    float(sect_tot[inS].sum()) - float(c["bedtot"][b]) < float(c["bedtot"][b]):
                refcache[b] = section_ref(b)
                return refcache[b]
            gS, tS, rS = sg[inS].sum(0), float(sect_tot[inS].sum()), float(nr[inS].sum())
            rem_g, rem_t, rem_r = gS - c["bedgene"][b], tS - float(c["bedtot"][b]), rS - float(c["nhex"][b])
            ok = rem_t > 0 and rem_r > 0
            z = np.zeros_like(gS, float)
            # the reference count is the remainder's: a gene absent from it is NOT_MEASURED, never p = 0
            refcache[b] = (rem_g / rem_t if ok else z, rem_g / rem_r if ok else z, rem_g if ok else np.zeros_like(gS))
        else:
            refcache[b] = section_ref(b)
        return refcache[b]

    def gene_stats(g, bed):
        f = fi.get(g)
        b = bi[bed]
        if f is None:
            return None
        gsh, gde, scv = ref(b)
        cnt = bedgene[b, f]
        sc = scv[f]
        gshare = gsh[f]
        exp = gshare * bedtot[b]
        with np.errstate(divide="ignore", invalid="ignore"):
            comp = (cnt / bedtot[b]) / gshare if gshare > 0 else np.nan
            raw = (cnt / nhex[b]) / gde[f] if sc > 0 and nhex[b] > 0 else np.nan
        return cnt, cnt / nhex[b] if nhex[b] > 0 else np.nan, comp, raw, exp, sc

    def gene_band(g, bed, floor):
        st = gene_stats(g, bed)
        if st is None:
            return "NOT_ON_PANEL", st
        cnt, mph, comp, raw, exp, sc = st
        if sc < NM_SC or exp < NM_EXP:
            return "NOT_MEASURED", st
        if comp >= LINE3 and mph >= floor:
            return "pass", st
        if comp <= FAILF:
            return "fail", st
        if raw <= FAILF and mph < floor:
            return "scatter-fail", st
        return "middle", st

    nm_record = {"NOT_MEASURED": 0, "NOT_ON_PANEL": 0, "testable": 0}

    def rung2(k, bed, floor):
        testable, bands = [], {}
        for g in core_of.get(k, []):
            band, st = gene_band(g, bed, floor)
            bands[g] = (band, st)
            if floor == FLOOR:                     # the scaled floor, not the declared-floor sensitivity re-run
                nm_record[band if band in nm_record else "testable"] += 1
            if band in TESTABLE:
                testable.append((g, band))
        n_scat = sum(1 for _, b in testable if b == "scatter-fail")
        flag = ""
        if not testable:
            return "INCONCLUSIVE", bands, n_scat, flag, ""
        w = np.array([Bnm[gi[g], k] for g, _ in testable])
        w = w / max(w.sum(), 1e-300)
        pass_w = float(sum(wi for wi, (_, b) in zip(w, testable) if b == "pass"))
        fail_w = float(sum(wi for wi, (_, b) in zip(w, testable) if b in ("fail", "scatter-fail")))
        if w.max() > gt.single_gene_core_w:
            flag = "single-gene-core"
        if pass_w > 0.5 and pass_w > fail_w:      # majority of the recipe weight (stays in code)
            v = "PASS"
        elif fail_w > 0.5 and pass_w < gt.rung2_fail_pass_max:
            v = "FAIL"
        else:
            v = "MIDDLE"
        return v, bands, n_scat, flag, f"pw={pass_w:.2f},fw={fail_w:.2f}"

    def acc_of(bed, k):
        return c["acc"][(bi[bed], int(k))]

    def rung1(k, bed):
        v = acc_of(bed, k).astype(np.float64)
        T = v.sum()
        if T <= 0:
            return None
        ok = owner == k
        c1 = v >= gt.rung1_c1 * T
        c5 = v >= gt.rung1_c5 * T

        def fr(sel):
            d = v[sel].sum()
            return float(v[sel & ok].sum() / d) if d > 0 else np.nan

        f_all, f_1, f_5 = fr(np.ones(G, bool)), fr(c1), fr(c5)
        fs = [f for f in (f_all, f_1, f_5) if not np.isnan(f)]
        if min(fs) >= 0.5:                         # at least half owned (majority; stays in code)
            verdict = "PASS"
        elif max(fs) < gt.rung1_fail_max:
            verdict = "FAIL"
        else:
            verdict = "EYES"
        nt = c5 & near_tie & ((owner == k) | (rank2 == k))
        if verdict == "FAIL" and nt.any():
            verdict = "EYES"
        carriers = []
        for g in np.argsort(v)[::-1]:
            if v[g] < gt.rung1_c1 * T or len(carriers) >= gt.rung1_carriers_max:
                break
            carriers.append(dict(gene=genes[g], local_share=v[g] / T, owned=int(owner[g] == k), owner=int(owner[g]),
                                 owner_share=own_share[g], near_tie=int(near_tie[g])))
        return dict(T=T, f_all=f_all, f_1=f_1, f_5=f_5, verdict=verdict, carriers=carriers,
                    neartie_hit=int(nt.any()), empty_cutoff=int(len(fs) < 3))

    def fail_type(k, bed):
        """The rung-2 FAIL type: the factor's owned tail outweighs its core (TAIL), or the core carries the mass but
        does not localize (UNLOCALIZED)."""
        v = acc_of(bed, k).astype(np.float64)
        T = v.sum()
        c1 = v >= gt.rung1_c1 * T
        coreset = {gi[g] for g in core_of.get(k, []) if g in gi}
        idx = np.flatnonzero(c1 & (owner == k))
        core_mass = float(sum(v[g] for g in idx if g in coreset))
        tail_mass = float(sum(v[g] for g in idx if g not in coreset))
        if tail_mass > core_mass:
            return "NOTPROG-TAIL", core_mass, tail_mass
        if core_mass > tail_mass:
            return "NOTPROG-UNLOCALIZED", core_mass, tail_mass
        return "EYES", core_mass, tail_mass

    def payload(k, bed, r1, verdict, bands):
        if verdict == "NOTPROG-BORROWED":
            tops = [c_ for c_ in r1["carriers"] if not c_["owned"]][:3]
            return "borrowed carriers " + ", ".join(
                f"{c_['gene']}(owner F{c_['owner']} {c_['owner_share']:.2f})" for c_ in tops)
        if verdict == "NOTPROG-TAIL":
            v = acc_of(bed, k)
            coreset = {gi[g] for g in core_of.get(k, []) if g in gi}
            tails = sorted((g for g in np.flatnonzero(owner == k) if g not in coreset), key=lambda g: -v[g])[:3]
            parts = []
            for g in tails:
                st = gene_stats(genes[g], bed)
                parts.append(f"{genes[g]} {st[2]:.1f}x" if st else genes[g])
            return "owned tail " + ", ".join(parts)
        if verdict == "NOTPROG-UNLOCALIZED":
            comps = [b[1][2] for b in bands.values() if b[1] is not None and not np.isnan(b[1][2])]
            lo, hi = (min(comps), max(comps)) if comps else (np.nan, np.nan)
            return f"nothing localized (core scatter {lo:.1f}-{hi:.1f}x comp, floor-fail)"
        return ""

    def compose(k, bed, r1, r2v):
        """Rung 2 decides; rung 1 types the NOTPROG-* fails and annotates passes."""
        extra = {}
        if r2v == "PASS":
            return "GENUINE", extra
        if r2v == "FAIL":
            if r1["verdict"] == "FAIL":
                return "NOTPROG-BORROWED", extra
            v, cm, tl = fail_type(k, bed)
            extra.update(core_mass=round(cm, 1), tail_mass=round(tl, 1))
            if r1["verdict"] == "EYES":
                extra["eyes_flag"] = 1
            return v, extra
        return ("MIDDLE" if r2v == "MIDDLE" else "INCONCLUSIVE"), extra

    def specific_genes(k, bands, which=TESTABLE):
        """Amendment 23: core genes specific to factor k in the rung-2 bands `which`."""
        return [g for g, (b, _) in bands.items() if b in which and spec[gi[g], k]]

    def exact_genes(k, bands):
        """Amendment 24a: [(gene, p)] for the specific NOT_MEASURED core genes the exact Poisson test admits."""
        out = []
        for g, (b, st) in bands.items():
            if b in EXACT_BANDS and spec[gi[g], k]:
                ok, p = exact_rare(st, P=gt)
                if ok:
                    out.append((g, p))
        return out

    def a23(verdict, bands, k):
        sp_ = specific_genes(k, bands, SPEC_BANDS)
        se_ = exact_genes(k, bands)
        return ("INCONCLUSIVE" if verdict == "GENUINE" and len(sp_) + len(se_) < gt.spec_min else verdict), sp_, se_

    tmix = tm.set_index(["factor", "bed"])
    nom, known_good, known_bad = nominate(tm, beds, controls, P=gt)
    n_nom = len(nom)
    used["res_bar+enr_bar"] = dict(factor_bed_pairs=int(tm.bed.isin(list(beds)).sum()), nominated=int(n_nom),
                                   note="triage: nominated_by column only; every pair with factor mass is scored")
    pairs = scored_pairs(c["bed_mass"], beds, nom)
    miss = [p for p in pairs if (bi[p[1]], int(p[0])) not in c["acc"]]
    if miss:
        raise HomeCheckError(f"{len(miss)} of {len(pairs)} scored pairs have no attribution in this census (e.g. "
                             f"{miss[:3]}): rebuild the census with the same controls")
    CTL = {**{pr: "pos" for pr in known_good}, **{pr: "neg" for pr in known_bad}}
    log.info("triage: %d nominated pairs (controls: %d positive, %d negative); scored pairs %d", n_nom,
             len(known_good), len(known_bad), len(pairs))

    # presence rule v1 on the same rung-2 references as gene_stats
    F, NB = len(features), len(beds)
    comp, mph, raw, dens = (np.full((NB, F), np.nan) for _ in range(4))
    nm = np.ones((NB, F), bool)
    for b in range(NB):
        gsh, gde, scv = (np.asarray(x, float) for x in ref(b))
        cnt = bedgene[b].astype(np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            comp[b] = np.where(gsh > 0, (cnt / bedtot[b]) / gsh, np.nan)
            mph[b] = cnt / nhex[b]
            raw[b] = np.where((scv > 0) & (nhex[b] > 0), (cnt / nhex[b]) / gde, np.nan)
            nm[b] = (scv < NM_SC) | (gsh * bedtot[b] < NM_EXP)
        dens[b] = gde
    cores = {}
    for k in range(K):
        on = [g for g in core_of.get(k, []) if g in fi]
        if on and k not in declared:
            gidx = np.array([gi[g] for g in on])
            cores[k] = (np.array([fi[g] for g in on]), gidx, Bnm[gidx, k], on)
    t0 = time.time()
    with np.errstate(invalid="ignore"):         # removal on the common support: every (bed, feature) cell
        nm_sc = int(sum(int((np.asarray(ref(b)[2], float) < NM_SC).sum()) for b in range(NB)))
        nm_ex = int(sum(int((np.asarray(ref(b)[0], float) * bedtot[b] < NM_EXP).sum()) for b in range(NB)))
    used["not_measured (v1)"] = dict(cells=int(NB * F), not_measured=int(nm.sum()), by_section_count=nm_sc,
                                     by_expected=nm_ex)
    _gate_log(gt, "not_measured_min_section_count", f"and not_measured_min_expected={NM_EXP!r}: {int(nm.sum()):,} of "
              f"{NB * F:,} (bed, gene) cells NOT_MEASURED (section count alone {nm_sc:,}, expected count alone "
              f"{nm_ex:,})")
    V1, v1sum = presence_v1(comp, mph, raw, nm, dens, bedgene, c["bed_mass"], cores, sg.sum(0), FLOOR,
                            lambda b, k: acc_of(beds[b], k), P=gt)
    log.info("presence rule v1: %d factors with an on-panel core, %s pairs in %.0fs; small-core exception %s "
             "(admitted %d, expected by chance %s); beds without a rare probe %d; voting pairs with no drawable null "
             "%d; small-core pairs with no drawable chance %d", len(cores), f"{len(V1):,}", time.time() - t0,
             v1sum["small_core_exception"], v1sum["small_core_admitted"], v1sum["small_core_expected_chance"],
             v1sum["beds_without_rare_probe"], v1sum["null_undrawable"], v1sum["small_core_chance_undrawable"])

    vrows = []
    n_a23_demoted = 0
    for (k, bed), why in sorted(pairs.items()):
        r = tmix.loc[(k, bed)]
        row = dict(factor=k, bed=bed, nominated_by=why, mass=r.mass, residency=r.residency, enrichment=r.enrichment,
                   shadow_creditor=shadow.get(k, ""), bed_overlap="")
        row["is_control"] = CTL.get((k, bed), "")
        row["noise_candidate"] = int(k in noise_cand)
        if k in declared:
            row.update(verdict="AMBIENT-DECLARED", payload="", declared_reason=declared[k])
            vrows.append(row)
            continue
        r1 = rung1(k, bed)
        if r1 is None:
            row.update(verdict="INCONCLUSIVE", payload="no attributed mass")
            vrows.append(row)
            continue
        r2v, bands, n_scat, r2flag, wsum = rung2(k, bed, FLOOR)
        gsum = ";".join(f"{g}:{b}" + (f"({st[2]:.1f}x,{st[3]:.1f}xraw,{st[1]:.3f}/hex,n={st[0]:.0f})" if st else "")
                        for g, (b, st) in bands.items())
        row.update(rung1_all=round(r1["f_all"], 3),
                   rung1_c1=(round(r1["f_1"], 3) if not np.isnan(r1["f_1"]) else "NA"),
                   rung1_c5=(round(r1["f_5"], 3) if not np.isnan(r1["f_5"]) else "NA"),
                   rung1_verdict=r1["verdict"], neartie=r1["neartie_hit"], empty_cutoff=r1["empty_cutoff"],
                   rung2_verdict=r2v, rung2_flag=r2flag, rung2_weights=wsum, n_scatter_fail=n_scat, rung2_genes=gsum)
        arch = "owned-carrier" if r1["verdict"] == "PASS" else "re-mixed-carriers"
        verdict, extra = compose(k, bed, r1, r2v)
        row.update(extra)
        row["specific_testable"] = ",".join(specific_genes(k, bands))
        demoted, sp_, se_ = a23(verdict, bands, k)
        row["specific_pass"] = ",".join(sp_)
        row["specific_poisson"] = ",".join(g for g, _ in se_)
        row["specific_poisson_p"] = ",".join(f"{p:.3g}" for _, p in se_)
        if demoted != verdict:
            verdict = demoted
            n_a23_demoted += 1
            row["payload"] = (f"insufficient specific support ({len(sp_)} specific passing core gene(s), "
                              f"{len(se_)} by the exact test)")
        if verdict == "INCONCLUSIVE":
            row.setdefault("payload", "no testable core gene")
        else:
            row["architecture"] = arch
        if verdict == "GENUINE" and arch == "re-mixed-carriers":
            tops = [c_ for c_ in r1["carriers"] if not c_["owned"]][:3]
            row["payload"] = "carriers: " + ", ".join(f"{c_['gene']}(F{c_['owner']})" for c_ in tops)
        if verdict in FAILBAND:
            row["payload"] = payload(k, bed, r1, verdict, bands)
        row["verdict"] = verdict
        if FLOOR != FLOOR_DECL:                        # sensitivity at the declared (unscaled) floor, never of record
            r2s, bands_s = rung2(k, bed, FLOOR_DECL)[:2]
            row["rung2_verdict_declared_floor"] = r2s
            row["verdict_declared_floor"] = a23(compose(k, bed, r1, r2s)[0], bands_s, k)[0]
        vrows.append(row)

    for r in vrows:                                     # the v1 label beside the descriptive code
        k, b = int(r["factor"]), bi[r["bed"]]
        if k in declared:
            r["presence_v1"] = "AMBIENT-DECLARED"      # declared before any test: no presence label
        elif (k, b) in V1:
            r.update(V1[(k, b)])
        else:
            r["presence_v1"] = "unassessable"          # no factor mass in the bed, or no on-panel core
    vd = pd.DataFrame(vrows)
    for col in ("payload", "architecture", "evidence_genes", "small_core", "verdict", "presence_v1"):
        if col not in vd.columns:
            vd[col] = np.nan
    if not len(vd):
        vd = pd.DataFrame(columns=["factor", "bed", "nominated_by", "verdict", "presence_v1", "evidence_genes",
                                   "small_core", "payload", "architecture"])
    lead_cols = ["factor", "bed", "nominated_by", "verdict", "presence_v1", "evidence_genes", "small_core"]
    vd = vd[lead_cols + [x for x in vd.columns if x not in lead_cols]]
    log.info("verdict counts: %s", vd.verdict.value_counts().to_dict())
    log.info("presence (rule v1) counts: %s", vd.presence_v1.value_counts().to_dict())

    # ---- calibration on presence_v1 ----
    miscal = False
    lab = vd.presence_v1
    calib = []

    def label_of(k, bed):
        sel = (vd.factor == k) & (vd.bed == bed)
        return lab[sel].iloc[0] if sel.any() else "MISSING"

    for k, bed in known_good:
        vv = label_of(k, bed)
        bad = vv == "no qualifying core evidence"
        miscal |= bad
        calib.append(dict(control="known-good", factor=k, bed=bed, presence_v1=vv, violation=bool(bad)))
    for _, r in vd[(vd.factor.isin(known_noise)) & (lab == SUPPORTED)].iterrows():
        calib.append(dict(control="known-noise", factor=int(r.factor), bed=r.bed, presence_v1=SUPPORTED,
                          violation=True))
        miscal = True
    for k, bed in known_bad:
        vv = label_of(k, bed)
        miscal |= vv == SUPPORTED
        calib.append(dict(control="known-bad", factor=k, bed=bed, presence_v1=vv, violation=vv == SUPPORTED))
    for r in calib:
        log.info("  %s F%s@%s: %s%s", r["control"], r["factor"], r["bed"], r["presence_v1"],
                 "  ** VIOLATION **" if r["violation"] else "")
    n_pos = sum(1 for k, b_ in known_good if label_of(k, b_) == SUPPORTED)
    if miscal:
        status = "MISCALIBRATED"
    elif n_pos < gt.calibration_pos_min:
        status = (f"UNDERPOWERED ({n_pos} positive controls {SUPPORTED}, {gt.calibration_pos_min} needed) -> "
                  f"DESCRIPTIVE")
    else:
        status = f"controls behave ({n_pos}/{len(known_good)} positive {SUPPORTED}, 0/{len(known_bad)} negative)"
    log.info("CALIBRATION: %s", status)
    doc = dict(calibration=status, calibration_rows=calib, presence_rule="v1", floor_mol_per_hex=FLOOR,
               n_pairs=int(len(vd)), n_nominated=int(n_nom), spec_rank=gt.spec_rank, spec_min=gt.spec_min,
               exact_nmin=gt.exact_nmin, exact_fold=gt.exact_fold, exact_alpha=gt.exact_alpha, n_sections=int(S),
               cover=cover, spearman_theta_beta=float(rho), rho_check=bool(rho_check), rho_min=gt.rho_min,
               molecules_per_hex=mol_hex, reference=reference, verdicts=vd.verdict.value_counts().to_dict(),
               presence=vd.presence_v1.value_counts().to_dict(),
               v1=dict(v1sum, n_draw=V1_N, n_redraw=V1_N2, alpha=gt.v1_alpha, credit=gt.v1_credit,
                       chance=gt.v1_chance, line_q=gt.v1_q, line_floor=gt.v1_lo, line_cap=gt.v1_cap,
                       n_bins=gt.v1_nbin))
    used["presence_v1"] = dict(v1sum, labels=vd.presence_v1.value_counts().to_dict())
    used["not_measured (rung 2)"] = dict(nm_record, note="(pair, core gene) cells banded by rung 2")
    used["spec_rank+spec_min"] = dict(genuine_demoted_to_inconclusive=n_a23_demoted)
    _gate_log(gt, "spec_min", f"with spec_rank={gt.spec_rank!r}: {n_a23_demoted} GENUINE rows demoted to INCONCLUSIVE")
    used["calibration_pos_min"] = dict(positive_controls_supported=int(n_pos), status=status)
    doc["_gates"] = gates_used(gt, used)
    return vd, doc


# ======================================================================== 4 reports

def home_table(v, units, families=None, known_noise=(), ds="", large=None):
    """Each program's own pair (f, T<f>), (f, CF<f>) and (f, L<f>): verdict, enrichment, mass, presence; kept =
    presence_v1 'program supported' and f not in known_noise; hex = the kept units' size (fine) / the family's
    hexagons (coarse) / the program's large domains (large). Columns HOME_COLS, also when empty."""
    if "presence_v1" not in v.columns:
        raise HomeCheckError("home table: the verdict table has no presence_v1 column (not a rule-v1 table)")
    known_noise = set(int(f) for f in known_noise)
    v = v[["factor", "bed", "mass", "enrichment", "verdict", "presence_v1"]]
    k = units[~units.kind.isin(["satellite", "background"])] if len(units) else units
    hex_ = {("fine", int(f)): int(n) for f, n in k.groupby("program")["size"].sum().items()} if len(k) else {}
    if families is not None and len(families):
        hex_.update({("coarse", int(f)): int(n) for f, n in families.program.value_counts().items()})
    if large is not None and len(large):
        hex_.update({("large", int(f)): int(n) for f, n in large.program.value_counts().items()})
    rows = []
    for tier, pre in (("fine", "T"), ("coarse", "CF"), ("large", "L")):
        own = v[v.bed.astype(str) == pre + v.factor.astype(int).astype(str)]
        for r in own.itertuples():
            f = int(r.factor)
            ok = r.presence_v1 == SUPPORTED
            rows.append(dict(ds=ds, factor=f, bed=r.bed, mass=r.mass, enrichment=r.enrichment, verdict=r.verdict,
                             tier=tier, kept=bool(ok and f not in known_noise), hex=hex_.get((tier, f), 0),
                             presence=r.presence_v1))
    return pd.DataFrame(rows, columns=HOME_COLS)


def background_flags(Bm, factors, P=None):
    """Report-only background flag: a factor that owns many of the panel's rarest genes collects counts no program
    explains (absent-tissue probes at background level). Rarity and ownership come from the model alone; the bars
    are the gates bg_rare_q, bg_own, bg_fold, bg_min. Returns (table, bar)."""
    g = gates(P, ("bg_rare_q", "bg_own", "bg_fold", "bg_min"))
    tot = Bm.sum(1)
    rare = pd.Series(tot).rank(pct=True).to_numpy() <= g.bg_rare_q
    n = ((Bm / np.maximum(tot, 1e-300)[:, None] > g.bg_own) & rare[:, None]).sum(0)
    bar = max(g.bg_min, g.bg_fold * rare.sum() / Bm.shape[1])
    return pd.DataFrame(dict(factor=factors, rare_genes_owned=n, background_flag=n >= bar)), float(bar)


def region_composition(tm, top=3, enr_min=None, P=None):
    """Report-only naming aid for tissue regions (peel beds P<b>): each region's factors by share of its theta mass,
    keeping those enriched >= enr_min (None = the gate region_composition_enr_min) over their sections. `suggested` =
    the top factors with their shares, e.g. "2:0.41 9:0.18"; a person gives the tissue name. top: display only."""
    if enr_min is None:
        enr_min = gates(P, ("region_composition_enr_min",)).region_composition_enr_min
    t = tm[tm.bed.astype(str).str.startswith("P")].copy()
    t["share"] = t.mass / t.groupby("bed").mass.transform("sum")
    rows = []
    for bed, grp in t.groupby("bed", sort=False):
        grp = grp[grp.enrichment >= enr_min].sort_values("share", ascending=False).head(top)
        rows.append(dict(region=bed, suggested=" ".join(f"{int(f)}:{v:.2f}" for f, v in zip(grp.factor, grp.share)),
                         top_share=float(grp.share.sum()) if len(grp) else 0.0))
    return pd.DataFrame(rows, columns=["region", "suggested", "top_share"])


def pool_labels(pools, home, flags, c5_null, min_size, P=None):
    """Report-only labels for thin-tier fragment pools: kind = structure_fragments when the program has a kept home
    (home table) on the Sample, else dispersed; borderline = the pool's null ratio within pool_band x c5_null or its
    size under pool_min_size_mult x min_size; background_flag from background_flags()."""
    g = gates(P, ("pool_band", "pool_min_size_mult"))
    kept = set(home.factor[home.kept.astype(bool)].astype(int)) if len(home) else set()
    bg = dict(zip(flags.factor.astype(int), flags.background_flag))
    p = pools.copy()
    r = pd.to_numeric(p.null_max_over_observed, errors="coerce")
    p["kind"] = np.where(p.program.astype(int).isin(kept), "structure_fragments", "dispersed")
    p["borderline"] = (((r >= g.pool_band[0] * c5_null) & (r < g.pool_band[1] * c5_null))
                       | (p.hex < g.pool_min_size_mult * min_size))
    p["background_flag"] = p.program.astype(int).map(bg).fillna(False).astype(bool)
    return p


# ======================================================================== 5 file-level steps

def _factors(x):
    """Factor ids from a TSV with a `factor` column, a frame, or an iterable."""
    if x is None:
        return set()
    if isinstance(x, (str, os.PathLike, pd.DataFrame)):
        return {int(f) for f in _frame(x).factor}
    return {int(f) for f in x}


def _declared(x):
    """{factor: reason} from a TSV (factor, reason), a frame, or a mapping."""
    if not x:
        return {}
    if isinstance(x, dict):
        return {int(k): str(v) for k, v in x.items()}
    d = pd.read_csv(x, sep="\t", dtype={"reason": str}) if not isinstance(x, pd.DataFrame) else x
    return {int(f): str(r) for f, r in zip(d.factor, d.reason)}


def _controls(x):
    """[(factor, bed, role)] from a TSV (factor, bed, role pos|neg), a frame, or a list of triples."""
    if x is None or (not isinstance(x, (str, os.PathLike, pd.DataFrame)) and not len(x)):
        return []
    if isinstance(x, (str, os.PathLike, pd.DataFrame)):
        d = _frame(x)
        rows = list(zip(d.factor, d.bed, d.role))
    else:
        rows = list(x)
    bad = {r for _, _, r in rows} - {"pos", "neg"}
    if bad:
        raise HomeCheckError(f"controls: role must be pos or neg, got {sorted(bad)}")
    return [(int(k), str(b), str(r)) for k, b, r in rows]


def _genes(x):
    if x is None:
        return set()
    if isinstance(x, (str, os.PathLike, pd.DataFrame)):
        return set(_frame(x).gene.astype(str))
    return {str(g) for g in x}


def prep_pitch(hex_path):
    """Lattice pitch of a prep's hex file in coordinate units (hex.json hex_grid_dist, else hex_size x sqrt(3))."""
    meta = hexgrid.read_hex_meta(hex_path)
    if meta.get("hex_grid_dist"):
        return float(meta["hex_grid_dist"])
    if meta.get("hex_size"):
        return float(meta["hex_size"]) * math.sqrt(3)
    raise HomeCheckError(f"{hexgrid.meta_path(hex_path)}: neither hex_grid_dist nor hex_size")


def units_per_um(value=None, P=None):
    """Coordinate units per tissue micrometre: the caller's value wins, else home_check.units_per_um, else 1 (the
    Catalog's micrometres)."""
    if value is not None:
        return float(value)
    return float(_as_params(P).get(MODULE, "units_per_um", default=1.0, provenance=UNITS_PER_UM_PROVENANCE))


def theta_source(prep_dir, model, results=None):
    """'catalog' when the theta is the results file `fit prep` wrote for the Catalog model it was built from (theta
    from tiles, or lda-transform with the Catalog model: a projection), 'fit' for any other results (a local fit),
    'unknown' when the prep has no provenance."""
    prep_dir = Path(prep_dir)
    default = hexgrid.prep_paths(prep_dir, model)["results"]
    if results is not None and Path(results).resolve() != default.resolve():
        return "fit"
    prov = prep_dir / "fit.prep.provenance.json"
    if not prov.exists():
        return "unknown"
    try:
        built_from = (json.loads(prov.read_text()).get("inputs") or {}).get("model")
    except (OSError, ValueError):
        return "unknown"
    return "catalog" if built_from == model else "fit"


def section_ids(sections, hxy, pitch_um, upu, P=None):
    """Section id per hex row: None / 'none' (one section), 'auto' (sections.hexagon_sections with the Parameter
    file's sections.hexagon_gap_um / hexagon_min_mm2 / hexagon_small_slide_share), an .npz path with `section`, or an
    array."""
    if sections is None or (isinstance(sections, str) and sections == "none"):
        return None
    if isinstance(sections, str) and sections == "auto":
        from cartoagent import sections as SEC
        prm = _as_params(P)
        sss = prm.get("sections", "hexagon_small_slide_share", default=params.UNMEASURED)
        return SEC.hexagon_sections(hxy / upu, pitch_um, gap_um=prm.get("sections", "hexagon_gap_um"),
                                    min_mm2=prm.get("sections", "hexagon_min_mm2"),
                                    small_slide_share=None if params.is_unmeasured(sss) else sss)
    if isinstance(sections, (str, os.PathLike)):
        return np.load(sections)["section"]
    return np.asarray(sections, np.int64)


def run_beds(units, assignments, out, pitch=None, rows=None, hex_path=None, families=None, large=None):
    """The beds step: claim kept units (and coarse families, large domains) onto target rows (an .npz with x, y, or
    the hex rows of hex_path) -> out (.npz with prog[, cfam][, lfam, lres]). pitch: lattice pitch in coordinate
    units (default: the prep's hex.json). Returns a summary dict."""
    if rows is None and hex_path is None:
        raise HomeCheckError("beds: give the target rows (rows .npz) or the prep's hex file")
    if pitch is None:
        if hex_path is None:
            raise HomeCheckError("beds: give the pitch, or the hex file whose hex.json holds it")
        pitch = prep_pitch(hex_path)
    if rows is not None:
        z = np.load(rows)
        pxy = np.column_stack([z["x"], z["y"]]).astype(float)
    else:
        pxy = hex_xy(hex_path)
    arrays = thin_beds(_frame(units), _frame(assignments), pxy, float(pitch), _frame(families), _frame(large))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, **arrays)
    return {"out": str(out), "pitch": float(pitch), "rows": int(len(pxy)),
            "programs": {k: int(len(np.unique(v[v >= 0]))) for k, v in arrays.items() if k != "lres"}}


def run_census(prep_dir, model, beds_npz, out, results=None, model_file=None, peel_rows=None, peel_beds=None,
               extra_beds=None, controls=None, sections="auto", chunk=CHUNK, units_per_um_=None,
               max_acc_mb=MAX_ACC_MB, theta=None, P=None):
    """The census step on a fit prep directory: beds (peel P<b>, thin T<f>, families CF<f>, large L<f>) over its
    hex rows, then census() -> out/ (census.npz, theta_mass_beds.tsv, census.json). results / model_file default to
    the prep's <model>.results.tsv / <model>.model.tsv. theta: 'catalog' | 'fit' | None (auto, theta_source()); the
    verdict step turns the rho check off for 'catalog'. Gates are read before hex.txt is touched."""
    g = gates(P, GATES_CENSUS)
    prep = hexgrid.prep_paths(prep_dir, model)
    hex_path = prep["hex"]
    theta_path = Path(results) if results else prep["results"]
    beta_path = Path(model_file) if model_file else prep["model"]
    for p in (hex_path, theta_path, beta_path):
        if not Path(p).exists():
            raise HomeCheckError(f"{p} not found (a fit prep directory holds hex.txt, <model>.results.tsv and "
                                 f"<model>.model.tsv)")
    upu = units_per_um(units_per_um_, g.params)
    pitch = prep_pitch(hex_path)
    pitch_um = pitch / upu
    src = theta or theta_source(prep_dir, model, results)
    hxy = hex_xy(hex_path)
    tz = np.load(beds_npz)
    if peel_rows:
        pz = np.load(peel_rows)
        ii, ok = join_rows(hxy, np.column_stack([pz["x"], pz["y"]]), pitch / 4)
        ids = stable_peel_beds(peel_beds) if peel_beds is not None else []
        names = {}
        if extra_beds is not None:
            e = _frame(extra_beds)
            names = {int(i): str(n) for i, n in zip(e.bed, e.name)}
            ids += sorted(names)
        peel = pz["bed"].astype(np.int64)
    else:
        ii, ok, ids, names, peel = np.arange(len(hxy)), np.ones(len(hxy), bool), [], {}, None
    if len(tz["prog"]) != len(ok):
        raise HomeCheckError(f"{beds_npz} is over {len(tz['prog'])} rows, the "
                             f"{'peel rows' if peel_rows else 'hex rows'} are {len(ok)}")
    beds = bed_masks(len(hxy), ii, ok, peel, ids, names, tz["prog"].astype(np.int64),
                     tz["cfam"].astype(np.int64) if "cfam" in tz.files else None,
                     tz["lfam"].astype(np.int64) if "lfam" in tz.files else None)
    log.info("beds %d", len(beds))
    sec = section_ids(sections, hxy, pitch_um, upu, g.params)
    c, acc = census(str(hex_path), str(theta_path), str(beta_path), beds, out, _controls(controls), sec, chunk,
                    hexgrid.join_tol(pitch), max_acc_mb=max_acc_mb, P=g)
    meta = dict(prep_dir=str(prep_dir), model=str(model), hex=str(hex_path), results=str(theta_path),
                model_file=str(beta_path), pitch=pitch, units_per_um=upu, pitch_um=pitch_um, theta_source=src,
                n_beds=len(beds), n_sections=int(len(c["sect_tot"])), n_pairs=len(acc), n_hexagons=int(len(hxy)),
                hex_rows_without_theta=int(c["n_nomatch"]), molecules_without_theta=float(c["nomatch_mol"]),
                peak_memory_mb=round(_rss_mb(), 1))
    Path(out, "census.json").write_text(json.dumps(tools.json_safe(meta), indent=1) + "\n")
    outputs = [str(Path(out, f)) for f in ("census.npz", "theta_mass_beds.tsv", "census.json")]
    prov = tools.write_provenance(Path(out) / "census", kind="home",
                                  inputs={"prep": str(prep_dir), "model": str(model), "beds": str(beds_npz),
                                          "peel_rows": str(peel_rows) if peel_rows else None},
                                  outputs=outputs, params={"gates": g.params.report(), "chunk": chunk,
                                                           "max_acc_mb": max_acc_mb, "sections": str(sections)
                                                           if isinstance(sections, str) else "array"})
    return dict(meta, outputs=outputs, provenance=str(prov) if prov else None)


def run_verdicts(census_dir, out, beta=None, pitch_um=None, declared=None, known_noise=None, noise_candidates=None,
                 controls=None, drop_genes=None, units=None, families=None, large=None, ds="", rho_check=None,
                 reference="section", P=None):
    """The verdict step: pair_verdicts.tsv, STATUS.json, gates_used.json, background_flags.tsv and (with units)
    home_verdicts.tsv in out/. beta / pitch_um default to the census's (census.json). rho_check None = on unless the
    census's theta came from the Catalog (tiles). File arguments are paths, frames or None. Returns the STATUS
    dict. Every gate is read before the census is loaded (a missing one exits 4)."""
    g = gates(P, GATES_VERDICTS + ("bg_rare_q", "bg_own", "bg_fold", "bg_min"))
    c = load_census(census_dir)
    meta = c.get("meta", {})
    beta = beta or meta.get("model_file")
    if not beta:
        raise HomeCheckError("verdicts: give the model matrix (beta); the census has no census.json naming it")
    if pitch_um is None:
        if "pitch_um" not in meta:
            raise HomeCheckError("verdicts: give pitch_um; the census has no census.json holding it")
        pitch_um = float(meta["pitch_um"])
    if rho_check is None:
        rho_check = meta.get("theta_source") != "catalog"
    tm = pd.read_csv(Path(census_dir if Path(census_dir).is_dir() else Path(census_dir).parent,
                          "theta_mass_beds.tsv"), sep="\t")
    b = pd.read_csv(beta, sep="\t", index_col=0)
    b.index = b.index.astype(str)
    if list(b.index) != c["genes"]:
        raise HomeCheckError(f"{beta}: gene order differs from the census's model matrix")
    check_factor_columns(b.columns, n_census=c["bed_mass"].shape[1])
    os.makedirs(out, exist_ok=True)
    known = _factors(known_noise)
    vd, doc = verdicts(c, tm, b.to_numpy(np.float64), pitch_um, _declared(declared), known,
                       _factors(noise_candidates), _controls(controls), _genes(drop_genes), bool(rho_check),
                       reference, P=g)
    used = doc.pop("_gates")
    vd.to_csv(os.path.join(out, "pair_verdicts.tsv"), sep="\t", index=False, float_format="%.5g")
    bf, bar = background_flags(b.to_numpy(np.float64), [int(f) for f in b.columns], P=g)
    used["removed"]["background_flags"] = dict(factors=int(len(bf)), flagged=int(bf.background_flag.sum()), bar=bar,
                                               note="report only: nothing is dropped")
    bf.to_csv(os.path.join(out, "background_flags.tsv"), sep="\t", index=False)
    doc["background_flagged"] = [int(f) for f in bf.factor[bf.background_flag]]
    doc["background_bar"] = bar
    outputs = [os.path.join(out, f) for f in ("pair_verdicts.tsv", "background_flags.tsv", "gates_used.json",
                                              "STATUS.json")]
    if units is not None:
        lg = _frame(large)
        h = home_table(pd.read_csv(os.path.join(out, "pair_verdicts.tsv"), sep="\t"), _frame(units),
                       _frame(families), known, ds, lg)
        h.to_csv(os.path.join(out, "home_verdicts.tsv"), sep="\t", index=False)
        doc["home_kept"] = {t: int(h[h.tier == t].kept.sum())
                            for t in ("fine", "coarse") + (("large",) if lg is not None else ())}
        outputs.append(os.path.join(out, "home_verdicts.tsv"))
    with open(os.path.join(out, "gates_used.json"), "w") as fh:
        json.dump(tools.json_safe(used), fh, indent=1, default=str)
    with open(os.path.join(out, "STATUS.json"), "w") as fh:
        json.dump(tools.json_safe(doc), fh, indent=1, default=str)
    prov = tools.write_provenance(Path(out) / "verdicts", kind="home",
                                  inputs={"census": str(census_dir), "beta": str(beta)}, outputs=outputs,
                                  params={"gates": g.params.report(), "rho_check": bool(rho_check),
                                          "reference": reference, "pitch_um": pitch_um})
    doc["outputs"] = outputs
    doc["provenance"] = str(prov) if prov else None
    return doc
