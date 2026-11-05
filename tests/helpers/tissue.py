"""The synthetic Sample of the tissue-domain tests and a finished `tissue-domains run` on it (offline: mocked residue
fits, no punkst).

Shared by tests/test_tissue_pipeline.py, the stage tests (test_tissue_kit, test_tissue_thin, test_tissue_home and
test_tissue_tree take their carto-ops pup_xenium5k gate values from here) and the region-loop tests, so no test
module imports another to build the run.

The synthetic Sample is a `fit prep` directory: a hexagon lattice of 6 x 6 blocks (18 x 18 hexagons at 18 um), 24
tissues (12 covering two blocks, 12 alone), two thin strips of their own programs (24 and 25) inside two blocks,
three K = 24 seed fits (2 % label noise each, with model matrices), a K = 26 program model (`fine`) and its results.
`copies=2` adds a copy 600 um to the right with a per-gene batch effect (two Tissue sections).

The gate values are carto-ops' pup_xenium5k profile values (test data only, never a package default; ADR 0006).
"""

import json
import os

import numpy as np

NB, BS, K, KF, PITCH = 6, 18, 24, 26, 18.0
FT, FS = 60, 16                          # tissue genes, strip genes
F = FT + FS
OFF = NB * BS * PITCH + 600.0            # the copy's x offset (coordinate units = um): 600 um of glass
FINE = "t18-f26"
QUIET = lambda m: None  # noqa: E731
PUP_SOURCE = "carto-ops data/profiles/pup_xenium5k (test data)"

# carto-ops data/profiles/pup_xenium5k values per module (test data; see the module docstring)
KIT_PUP = {
    "kit": dict(k_dom=24, smooth_iters=10, smooth_ladder=[0, 2, 5, 10, 20], floor_sweep=[50, 100, 200, 400],
                knee_frac=0.90, area_floor_hex18=200, area_floor_min_hex=20, floor_rungs=[1, 2, 4], floor_descent=True,
                band=[0.50, 0.999], band_min=20, gap_sides_frac=0.05, gap_ratio=5.0, seed_unstable_ari=0.5),
    "peel": dict(bar=0.70, k=24, empty=3, maxr=12, min_share=0.02, dense_frac=0.0678, rim_share=0.05, floor_hex18=200,
                 result_missing_max=0.01, fit_min_count_train=20, fit_minibatch=500, fit_unit_epochs=1200000,
                 fit_min_epochs=2),
    "sections": dict(hexagon_gap_um=100.0, hexagon_min_mm2=1.0, hexagon_small_slide_share=0.1),
}
THIN_PUP = {"c1_abs": 0.15, "c1_enr": 4.0, "c3_len": 14.0, "c3_band": 0.5, "c4_cos": 0.6, "min_size": 20,
            "c5_null": 0.2, "c3_width": 4.0, "zone_abs": 0.1, "zone_enr": 50.0, "shift_um": [1000.0, 3000.0],
            "shift_frac": 0.5, "shift_min_um": 300.0, "frag_share": 0.15, "own_half_body": 0.5,
            "c1_ladder": [0.15, 0.1, 0.05], "c5_ladder": [0.1, 0.2, 0.33], "sparse_mol": 10, "ring_hops": 2,
            "nn_draws": 200, "units_per_um": 1.0, "phys_min_area_um2": 5611.844616523162, "phys_width_um": 72.0,
            "phys_extent_um": 252.0, "peel_map_min": 0.9, "peel_link": 1.5, "pup_tissue_um2": 174000000.0,
            "ref_hex_area_um2": 280.59223082615813, "embed_frac": 0.5, "c4_specific_min_fc": 2.0}
HOME_PUP = dict(lam=0.6, near_tie=1.5, core_top_n=20, shadow_top_n=10, res_bar=0.01, enr_bar=2.0,
                floor_mol_per_hex=0.05, floor_ref_pitch_um=18.0, not_measured_min_section_count=20,
                not_measured_min_expected=5, record_pass_line=3.0, fail_fold=1.4, rung2_fail_pass_max=0.25,
                single_gene_core_w=0.9, rung1_c1=0.01, rung1_c5=0.05, rung1_fail_max=0.25, rung1_carriers_max=15,
                spec_rank=50, spec_min=1, exact_nmin=10, exact_fold=4.0, exact_alpha=1e-6, bg_rare_q=0.1, bg_own=0.5,
                bg_fold=4.0, bg_min=3, pool_band=[0.5, 1.5], pool_min_size_mult=1.5, rho_min=0.9, v1_nbin=20,
                v1_q=0.95, v1_lo=1.5, v1_cap=3.0, v1_alpha=0.05, v1_credit=0.5, v1_chance=0.05, v1_rare_rate=0.005,
                untheta_mass_max=0.001, theta_cover_min=0.999, calibration_pos_min=3,
                region_composition_enr_min=2.0)
TREE_PUP = {"lams_logspace": [1, 7, 19], "min_region_um2": 2500.0, "maxreg": 15000, "min_classes": 40,
            "min_section_rows": 50, "missing_max": 0.01, "align_min": 0.8, "align_refuse": 0.6, "k": 24,
            "tech_genes": "^(Rp[ls]|RP[LS]|mt-|MT-)", "tech_extra": ["Gm42418"], "tech_top": 10, "tech_min_hits": 6,
            "tech_section_share": 0.5, "tech_section_enrich": 1.5}


def param_values():
    """{module: {key: value}} of every stage module of the pipeline (the pup values above)."""
    vals = {m: dict(kv) for m, kv in KIT_PUP.items()}                         # kit, peel, sections
    vals["thin_tier"] = dict(THIN_PUP)
    vals["home_check"] = dict(HOME_PUP)
    vals["tree_regions"] = dict(TREE_PUP)
    return vals


def write_params(path, vals=None, source=PUP_SOURCE):
    """A Parameter file of `vals` (default: param_values()), every value INHERITED from `source`."""
    vals = vals or param_values()
    doc = {m: {k: {"value": v, "class": "INHERITED", "source": source} for k, v in kv.items()} for m, kv in vals.items()}
    with open(path, "w") as fh:
        fh.write(json.dumps(doc, indent=1))
    return str(path)


def section_design(rng):
    """The design of one Tissue section: hexagon centres, blocks, block labels, tissues, profiles, strips."""
    n = NB * BS
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    x = (ii + 0.5 * (jj % 2)) * PITCH
    y = jj * 15.588
    blk = (jj // BS) * NB + ii // BS
    lab = (blk % K).astype(np.int16)                            # neighbouring blocks never share a label
    tis = rng.permutation(np.r_[np.repeat(np.arange(12), 2), np.arange(12, 24)])[blk]
    base = np.ones((24, F))
    for t in range(24):
        base[t, rng.choice(FT, 8, replace=False)] += 6.0
    strip_p = np.ones((2, F))
    for s in range(2):
        strip_p[s, FT + 8 * s: FT + 8 * (s + 1)] += 6.0
    base /= base.sum(1, keepdims=True)
    strip_p /= strip_p.sum(1, keepdims=True)
    jit = np.exp(rng.normal(0, 0.12, (NB * NB, F)))
    strip = np.full(len(x), -1)
    for s, b in enumerate((7, 26)):                             # a 14-hexagon x 2-row strip inside blocks 7 and 26
        bj, bi = divmod(b, NB)
        strip[(jj >= bj * BS + 8) & (jj < bj * BS + 10) & (ii >= bi * BS + 2) & (ii < bi * BS + 16)] = s
    return dict(ii=ii, jj=jj, x=x, y=y, blk=blk, lab=lab, tis=tis, base=base, strip_p=strip_p, jit=jit, strip=strip)


def _write_results(path, keys, x, y, Q):
    with open(path, "w") as fh:
        fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(Q.shape[1]))) + "\n")
        for i in range(len(keys)):
            fh.write(f"{keys[i]}\t{x[i]:.4f}\t{y[i]:.4f}\t" + "\t".join(f"{v:.5f}" for v in Q[i]) + "\n")


def _write_model(path, B):
    with open(path, "w") as fh:
        fh.write("Feature\t" + "\t".join(map(str, range(B.shape[1]))) + "\n")
        for g in range(B.shape[0]):
            fh.write(f"g{g}\t" + "\t".join(f"{v:.4f}" for v in B[g]) + "\n")


def write_slide(d, copies, seed=11, params=None):
    """Write the prep (hex.txt, hex.json, hex.feature.stats.tsv, seeds with models, the fine fit) for `copies` offset
    copies into d/prep, the Parameter file into d/params.json and the config into d/config.json. Returns (config dict,
    copy index per row, mocked residue fit)."""
    d = str(d)
    rng = np.random.default_rng(seed)
    S = section_design(rng)
    n1 = len(S["x"])
    lam1 = S["base"][S["tis"]] * S["jit"][S["blk"]] * 50
    st1 = S["strip"] >= 0
    lam1[st1] = 0.4 * lam1[st1] + 0.6 * S["strip_p"][S["strip"][st1]] * 50
    lams = [lam1] + ([lam1 * np.exp(rng.normal(0, 0.35, F))] if copies == 2 else [])
    cnt = np.concatenate([rng.poisson(l_) for l_ in lams])
    cp = np.repeat(np.arange(copies), n1)
    x = np.concatenate([S["x"] + c * OFF for c in range(copies)])
    y = np.tile(S["y"], copies)
    keys = [f"{i:08x}" for i in range(len(x))]
    prep = f"{d}/prep"
    os.makedirs(prep, exist_ok=True)
    with open(f"{prep}/hex.txt", "w") as fh:
        for i in range(len(x)):
            nz = np.flatnonzero(cnt[i])
            fh.write(f"{keys[i]}\t{x[i]:.4f}\t{y[i]:.4f}\t{len(nz)}\t{cnt[i].sum()}\t"
                     + "\t".join(f"{g} {cnt[i, g]}" for g in nz) + "\n")
    with open(f"{prep}/hex.json", "w") as fh:
        json.dump(dict(n_units=len(x), n_features=F, dictionary={f"g{g}": g for g in range(F)}, offset_data=3,
                       hex_grid_dist=PITCH, hex_size=PITCH / 3 ** 0.5), fh)
    with open(f"{prep}/hex.feature.stats.tsv", "w") as fh:
        fh.write("#feature\ttotal_count\n" + "".join(f"g{g}\t{cnt[:, g].sum()}\n" for g in range(F)))
    lab = np.tile(S["lab"], copies)
    seed_model = S["base"].T * 1000.0                           # genes x 24 domain factors (the tree's seed models)
    for s in (1, 2, 3):
        flip = rng.random(n1) < 0.02
        noise = rng.integers(0, K, n1)
        ls = np.tile(np.where(flip, noise, S["lab"]), copies)
        Q = np.full((len(x), K), 0.01)
        Q[np.arange(len(x)), ls] = 0.77
        _write_results(f"{prep}/k24_s{s}.results.tsv", keys, x, y, Q)
        _write_model(f"{prep}/k24_s{s}.model.tsv", seed_model)
    tis, strip = np.tile(S["tis"], copies), np.tile(S["strip"], copies)
    Pm = np.full((len(x), KF), 0.25 / (KF - 1))
    Pm[np.arange(len(x)), tis] = 0.75
    st = strip >= 0
    Pm[st] = 0.1 / (KF - 2)
    Pm[st, tis[st]] = 0.3
    Pm[np.flatnonzero(st), 24 + strip[st]] = 0.6
    _write_results(f"{prep}/{FINE}.results.tsv", keys, x, y, Pm)
    mass = ((Pm / Pm.sum(1, keepdims=True)) * cnt.sum(1)[:, None]).sum(0)
    B = np.vstack([S["base"], S["strip_p"]]).T * mass[None, :]  # genes x programs; column mass = theta x molecules
    _write_model(f"{prep}/{FINE}.model.tsv", B)
    kidx = {k: i for i, k in enumerate(keys)}

    def fit(hexr, metar, feat, k, sd, prefix):                  # mocked residue fit: the block label of every row
        with open(hexr) as fh:
            rows = [line.split("\t", 3) for line in fh]
        os.makedirs(os.path.dirname(prefix), exist_ok=True)
        with open(f"{prefix}.results.tsv", "w") as fh:
            fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(k))) + "\n")
            for r in rows:
                q = np.full(k, 0.01)
                q[lab[kidx[r[0]]] % k] = 0.77
                fh.write(f"{r[0]}\t{r[1]}\t{r[2]}\t" + "\t".join(f"{v:.3f}" for v in q) + "\n")
        return f"{prefix}.results.tsv"

    write_params(f"{d}/params.json", params)
    cfg = dict(name="syn", out="out", prep="prep", fine=FINE, seeds=[f"prep/k24_s{s}.results.tsv" for s in (1, 2, 3)],
               lattice_um=PITCH, units_per_um=1.0, params=["params.json"], sections="auto", thin={"n_null": 2})
    write_cfg(d, cfg)
    return cfg, cp, fit


def write_cfg(d, cfg, name="config.json"):
    p = os.path.join(str(d), name)
    with open(p, "w") as fh:
        json.dump(cfg, fh, indent=1)
    return p


def run(cfg_path, fit, overrides=None, **kw):
    """tissue.pipeline.run on a config file (quiet log by default)."""
    from cartoagent.tissue import pipeline as TD
    kw.setdefault("log", QUIET)
    return TD.run(TD.load_config(cfg_path, overrides), fit=fit, **kw)


def finished_run(d, copies=1, sections=None, **cfg_over):
    """Write the synthetic Sample into d and run the pipeline through home. sections: the config's `sections`
    ("none" by default for one copy, "auto" for two; a two-copy run accepts its detected sections). Returns
    {d, cfg (path), run (output folder), cp (copy index per hex row), fit}."""
    cfg, cp, fit = write_slide(d, copies)
    sec = sections or ("none" if copies == 1 else "auto")
    path = write_cfg(d, dict(cfg, sections=sec, **cfg_over))
    res = run(path, fit, accept_sections=copies > 1)
    assert res["outcome"] == "complete", res
    return dict(d=str(d), cfg=path, run=os.path.join(str(d), cfg_over.get("out", "out")), cp=cp, fit=fit)
