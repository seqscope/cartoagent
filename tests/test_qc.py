"""cartoagent.qc and `cartoagent qc nuclear|artefact`, offline on synthetic data (fixed seeds).

Ported from carto-ops tests/test_qc_checks.py (otsu, nuclear pile-up, artefact correlations, the controls floor,
lawn ratios) with every gene list and threshold passed explicitly, the punkst hexagon lattice replaced by molecule
tables binned on a square grid. Added: a synthetic stain crop plus molecules gives a known enrichment through the
command (raster tiles faked), and a Catalog without off-tissue molecules reads 'unassessable', never a pass.
"""

import json

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import qc as Q, raster as R, roi as roimod
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single
from helpers.frames import patch_loaders

P = 18.0                                     # grid pitch, µm
R_ART_MIN, R_MARGIN, SMOOTH_UM = 0.2, 0.1, 180.0   # the carto-ops starting values, passed explicitly
NAMES = ["Gm42418", "Mki67", "Top2a", "Cenpf", "geneA", "geneB", "geneC", "geneD", "bulk", "geneE", "geneF",
         "geneZero"]
REF, PROLIF = ["Gm42418"], ["Mki67", "Top2a", "Cenpf"]


# ---------------------------------------------------------------- synthetic slide (artefact)

def _frame(xy, cnt, names):
    """One molecule row per (bin, gene) with a non-zero count, at the bin centre."""
    b, g = np.nonzero(cnt)
    return pd.DataFrame({"x": xy[b, 0], "y": xy[b, 1], "gene": np.asarray(names, object)[g],
                         "count": cnt[b, g].astype(np.int64)})


@pytest.fixture(scope="module")
def slide():
    """A 40 x 46 block of tissue bins inside a lawn ring of 4 bins (carto-ops artefact_slide on a square grid).
    Per tissue bin: a patchy field f, an independent proliferation field q, a class step (upper half x3) and an x
    gradient. reference = class x f x gradient; A = the same (tracks the reference everywhere); prolif genes and B =
    q; C = class step with noise; D = gradient with noise; E = independent of both, lawn-heavy; F = reference and
    proliferation together. Off tissue: reference and A heavy, B light."""
    rng = np.random.default_rng(1)
    nx, ny, ring = 48, 54, 4
    j, i = np.divmod(np.arange(nx * ny), nx)
    xy = np.column_stack([(i + 0.5) * P, (j + 0.5) * P])
    on = (i >= ring) & (i < nx - ring) & (j >= ring) & (j < ny - ring)
    cls = np.where(on, (j >= ny // 2).astype(int), -1)
    f = rng.lognormal(0, 0.5, len(xy))
    q = rng.lognormal(0, 0.5, len(xy))
    grad = 1 + 6 * (xy[:, 0] - xy[:, 0].min()) / np.ptp(xy[:, 0])
    step = np.where(cls == 1, 3.0, 1.0)
    mu = np.zeros((len(xy), len(NAMES)))
    mu[:, 0] = 40 * step * grad * f
    mu[:, 1:4] = 30 * q[:, None]
    mu[:, 4] = 40 * step * grad * f
    mu[:, 5] = 30 * q
    mu[:, 6] = 40 * step * rng.lognormal(0, 0.3, len(xy))
    mu[:, 7] = 40 * grad * rng.lognormal(0, 0.1, len(xy))
    mu[:, 8] = 20000.0
    off = ~on
    mu[off] = 0
    mu[off, 0] = 8
    mu[off, 4] = 8
    mu[off, 5] = 0.05
    mu[off, 8] = 200
    cnt = rng.poisson(mu[:, :9])
    rng2 = np.random.default_rng(2)
    mu[:, 9] = 40 * rng2.lognormal(0, 0.5, len(xy))
    mu[:, 10] = 6 * step * grad * f + 80 * q
    mu[off, 9] = 0.7
    mu[off, 10] = 2
    cnt = np.hstack([cnt, rng2.poisson(mu[:, 9:])])
    cnt[on, 8] += 1
    mid_y = (ny // 2) * P
    return dict(on=_frame(xy[on], cnt[on], NAMES), off=_frame(xy[off], cnt[off], NAMES), cnt=cnt, onmask=on,
                classes=lambda x, y: (np.asarray(y) >= mid_y).astype(int), nx=nx, ny=ny, ring=ring)


def ART(s, query, off=True, reference=REF, r_art_min=R_ART_MIN, **kw):
    """artefact_check on the slide with every argument explicit (the carto-ops starting values unless given)."""
    args = dict(proliferation=PROLIF, r_margin=R_MARGIN, features=NAMES)
    args.update(kw)
    return Q.artefact_check(s["on"], s["off"] if off else None, query, reference, P, SMOOTH_UM, r_art_min, **args)


def test_artefact_correlations(slide):
    T, info = ART(slide, ["geneA", "geneB", "geneC", "geneD", "geneE", "geneF", "absentGene"],
                  classes=slide["classes"], min_class_bins=50)
    assert list(T.columns) == Q.ARTEFACT_COLS
    T = T.set_index("gene")
    A, B, C, D = (T.loc[g] for g in ("geneA", "geneB", "geneC", "geneD"))
    assert A.r_artefact > 0.8 and A.rho_artefact > 0.8 and A.loc_artefact > 0.6 and A.wc_artefact > 0.6, A
    assert A.lawn_ratio > 1 and A.candidate and A.status == "candidate", A
    cnt, on = slide["cnt"], slide["onmask"]
    assert A.counts_on == cnt[on, 4].sum() and A.counts_off == cnt[~on, 4].sum()
    assert B.r_prolif > 0.8 and B.r_prolif > B.r_artefact and abs(B.r_artefact) < 0.2, B
    assert B.lawn_ratio < 1 and not B.candidate and B.status == "not flagged", B
    assert C.r_artefact > 0.4 and abs(C.wc_artefact) < 0.1, C          # class means only: within-class r ~ 0
    assert D.r_artefact > 0.2 and abs(D.loc_artefact) < 0.1, D         # regional gradient only: local r ~ 0
    ab = T.loc["absentGene"]
    assert not ab.present and ab.candidate is None and ab.lawn_only is None and ab.status == "absent"
    E = T.loc["geneE"]                     # lawn-heavy but tracks nothing: lawn only, never a candidate
    assert E.lawn_ratio > 1 and abs(E.r_artefact) < 0.2 and abs(E.r_prolif) < 0.2 and not E.candidate, E
    assert E.assessable and E.lawn_only and E.status == "lawn only" and not A.lawn_only
    loose = ART(slide, ["geneE"], r_art_min=-1, r_margin=-1)[0].set_index("gene").loc["geneE"]
    assert loose.candidate, "with the floors off only the lawn condition remains"
    Fg = T.loc["geneF"]                    # the margin alone rejects F
    assert Fg.r_artefact >= R_ART_MIN and Fg.r_artefact - Fg.r_prolif < R_MARGIN and Fg.lawn_ratio > 1, Fg
    assert not Fg.candidate
    assert ART(slide, ["geneF"], r_margin=-1)[0].candidate.iloc[0], "with no margin F is flagged"
    assert info["lawn"] == "assessable" and info["n_bins"] == int(on.sum()) and info["r_floor"] == R_ART_MIN
    # no classes -> wc_ NaN, r unchanged
    T2 = ART(slide, ["geneA"])[0]
    assert np.isnan(T2.wc_artefact[0]) and np.isclose(T2.r_artefact[0], A.r_artefact)


def test_controls_floor(slide):
    T = ART(slide, ["geneA", "geneB", "geneD"])[0].set_index("gene")
    Tc, info = ART(slide, ["geneA", "geneC"], controls=["geneD", "notAGene"])
    want = max(R_ART_MIN, T.loc["geneD"].r_artefact + R_MARGIN)
    assert want > R_ART_MIN and np.isclose(Tc.r_floor.iloc[0], want) and np.isclose(info["r_floor"], want)
    assert Tc.set_index("gene").loc["geneA"].candidate
    assert info["controls_absent"] == ["notAGene"] and any("control genes absent" in w for w in info["warnings"])
    # an anti-correlated control does not raise the floor (positive controls only)
    neg = ART(slide, ["geneA"], controls=["geneB"])[0]
    assert T.loc["geneB"].r_artefact < 0 and np.isclose(neg.r_floor.iloc[0], R_ART_MIN)
    with pytest.raises(UserFixableError, match="r_margin"):
        ART(slide, ["geneA"], controls=["geneD"], proliferation=(), r_margin=None)


def test_artefact_refusals(slide):
    for kw, msg in ((dict(proliferation=("geneZero",)), "constant"), (dict(r_art_min=float("nan")), "finite"),
                    (dict(reference=("notAGene",)), "reference"), (dict(proliferation=("nope",)), "proliferation")):
        with pytest.raises(UserFixableError, match=msg):
            ART(slide, ["geneA"], **kw)
    with pytest.raises(UserFixableError, match="no query gene"):
        ART(slide, [])


def test_unassessable_without_off_tissue(slide):
    T, info = ART(slide, ["geneA", "geneB"], off=False)
    assert info["lawn"] == "unassessable" and info["n_off"] == 0
    assert any("unassessable is not a pass" in w for w in info["warnings"])
    for r in T.itertuples():
        assert np.isnan(r.lawn_ratio) and not r.assessable and r.candidate is None and r.lawn_only is None
        assert r.status == "unassessable" and "cut to the tissue" in r.note
        assert np.isfinite(r.r_artefact)     # the correlations are still measured
    assert "cleared" not in " ".join(T.status) + " ".join(T.note)


def test_no_proliferation_is_unmeasured(slide):
    T = ART(slide, ["geneA", "geneB", "geneE"], proliferation=(), r_margin=None)[0].set_index("gene")
    assert (T.candidate == Q.UNMEASURED).all() and (T.r_prolif == Q.UNMEASURED).all()
    assert T.loc["geneA"].status == "unmeasured" and T.loc["geneE"].status == "lawn only"
    assert T.loc["geneB"].status == "not flagged"


def test_lawn_ratios(slide):
    tot_on, tot_off = ART(slide, ["geneA"])[1]["totals"]
    L = Q.lawn_ratios(tot_on, tot_off, min_counts=100)
    assert set(L.gene[:2]) == {"Gm42418", "geneA"} and L.lawn_ratio.is_monotonic_decreasing, L
    assert L.set_index("gene").lawn_ratio["geneB"] < 1 and "geneZero" not in set(L.gene)
    none = Q.lawn_ratios(tot_on, pd.Series(dtype=float), min_counts=1)
    assert none.lawn_ratio.isna().all()


# ---------------------------------------------------------------- nuclear

def test_otsu():
    rng = np.random.default_rng(0)
    v = np.concatenate([rng.normal(20, 3, 5000), rng.normal(200, 10, 1000)])
    t = Q.otsu(v)                    # any threshold in the empty gap separates the two classes equally well
    assert (v[:5000] <= t).mean() > 0.99 and (v[5000:] > t).all(), t
    w = np.concatenate([rng.normal(80, 20, 5000), rng.normal(160, 20, 5000)])
    assert 105 < Q.otsu(w) < 135         # two overlapping equal classes: the midpoint
    with pytest.raises(UserFixableError):
        Q.otsu([])


def _stain(seed=2, um_px=0.5, H=400, W=400):
    rng = np.random.default_rng(seed)
    D = np.full((H, W), 20.0)
    rr, cc = np.mgrid[0:H, 0:W]
    cent = []
    while len(cent) < 60:
        c = rng.uniform(10, 390, 2)
        if all(np.hypot(*(c - d)) > 22 for d in cent):
            cent.append(c)
    for r0, c0 in cent:
        D[(rr - r0) ** 2 + (cc - c0) ** 2 <= 8 ** 2] = 200.0
    return D, D > 100, rng


def test_nuclear_pileup():
    um_px, H = 0.5, 400
    D, nucmask, rng = _stain()
    off_true = np.array([6.0, -9.0])                 # molecules displaced by +(6, -9) µm from where they belong

    def reads_on(mask, n, gene):
        pix = np.argwhere(mask)
        pick = pix[rng.integers(0, len(pix), n)] + rng.uniform(0, 1, (n, 2))
        return pick[:, 1] * um_px + off_true[0], pick[:, 0] * um_px + off_true[1], np.full(n, gene, object)

    parts = [reads_on(nucmask, 1500, "Malat1"), reads_on(nucmask, 600, "nucGene"), reads_on(~nucmask, 1500, "Actb"),
             reads_on(np.ones_like(nucmask), 3000, "bulk")]
    rx = np.concatenate([p[0] for p in parts])
    ry = np.concatenate([p[1] for p in parts])
    rg = np.concatenate([p[2] for p in parts])
    rn = np.ones(len(rx))
    step = 1.5
    T, sh = Q.nuclear_pileup(rx, ry, rg, rn, D, um_px, (0.0, 0.0), ["Malat1", "nucGene", "Actb", "absent"],
                             anchor="Malat1", shift_um=12, step_um=step, contrast="Actb")
    assert abs(sh["dx"] + 6) <= step and abs(sh["dy"] - 9) <= step, sh
    assert not sh["on_edge"]
    T = T.set_index("gene")
    assert T.enrichment["nucGene"] > 1.5 and T.enrichment["Actb"] < 0.5 and sh["contrast_enrichment"] < 0.5, T
    assert sh["anchor_enrichment"] > sh["anchor_unshifted"]
    assert T.mids["absent"] == 0 and np.isnan(T.enrichment["absent"])
    # the y-up frame: flip the image, origin at the top edge -> the same shift
    _, sh2 = Q.nuclear_pileup(rx, ry, rg, rn, D[::-1], um_px, (0.0, H * um_px), ["nucGene"], anchor="Malat1",
                              shift_um=12, step_um=step, y_down=False)
    assert (sh2["dx"], sh2["dy"]) == (sh["dx"], sh["dy"])
    assert sh2["contrast_enrichment"] == Q.UNMEASURED
    # a search range too small for the offset ends on the edge
    _, sh3 = Q.nuclear_pileup(rx, ry, rg, rn, D, um_px, (0.0, 0.0), ["nucGene"], anchor="Malat1", shift_um=3,
                              step_um=1.5)
    assert sh3["on_edge"]
    for img, kw, msg in ((np.zeros((50, 50)), {}, "no tissue"), (D, dict(anchor="Neat1"), "anchor")):
        with pytest.raises(UserFixableError, match=msg):
            Q.nuclear_pileup(rx, ry, rg, rn, img, um_px, (0.0, 0.0), ["Actb"], **dict(dict(
                anchor="Malat1", shift_um=12, step_um=step), **kw))


# ---------------------------------------------------------------- commands (offline: fake loaders and tiles)

GENES = ["Malat1", "Actb", "bulk", "Gm42418", "Mki67", "geneA", "geneB"]


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    folder = make_single(tmp_path / "cat")
    (folder / "genes_bin_counts.json").write_text(json.dumps([{"gene": g, "count": 10, "bin": 1} for g in GENES]))
    return folder


def _roi(path, box, name):
    roimod.write_roi(path, roimod.rect(*box), name)
    return str(path)


def _roi_loader(frame):
    """A load_molecules stand-in: the rows of `frame` inside the requested ROI."""
    def loader(ds, *args, **kw):
        rois = kw.get("rois") or []
        df = frame
        for r in rois:
            df = df[roimod.contains_xy(r, df["x"].to_numpy(), df["y"].to_numpy())]
        return df.reset_index(drop=True).copy()
    return loader


def _nuclear_world(seed=5):
    """Nuclei disks (radius 3 µm) in the Catalog's 0..100 x 0..50 µm frame; anchor molecules on nuclei displaced
    by +(1, -1.5) µm, Actb off nuclei, bulk everywhere."""
    rng = np.random.default_rng(seed)
    cent = []
    while len(cent) < 40:
        c = rng.uniform([4, 4], [96, 46])
        if all(np.hypot(*(c - d)) > 9 for d in cent):
            cent.append(c)
    cent = np.array(cent)

    def is_nuc(x, y):
        d = np.min(np.hypot(x[:, None] - cent[None, :, 0], y[:, None] - cent[None, :, 1]), axis=1)
        return d <= 3.0

    def sample(n, where):
        xs, ys = [], []
        while sum(len(v) for v in xs) < n:
            x, y = rng.uniform(0, 100, 4 * n), rng.uniform(0, 50, 4 * n)
            k = where(is_nuc(x, y))
            xs.append(x[k])
            ys.append(y[k])
        return np.concatenate(xs)[:n], np.concatenate(ys)[:n]
    rows = []
    for gene, n, where, d in (("Malat1", 2000, lambda m: m, (1.0, -1.5)), ("Actb", 2000, lambda m: ~m, (1.0, -1.5)),
                              ("bulk", 4000, lambda m: np.ones_like(m), (0.0, 0.0))):
        x, y = sample(n, where)
        rows.append(pd.DataFrame({"x": x + d[0], "y": y + d[1], "gene": gene, "count": 1}))
    return pd.concat(rows, ignore_index=True), is_nuc


def _fake_tiles(monkeypatch, is_nuc, bounds_um=(0.0, 0.0, 100.0, 50.0), upp=0.25):
    monkeypatch.setattr(R, "header", lambda ref: {"tile_type": "png", "minzoom": 10, "maxzoom": 18,
                                                  "bounds_um": list(bounds_um)})
    monkeypatch.setattr(R, "describe", lambda ref: {"zooms": [{"zoom": 18, "um_per_px": upp}]})

    def canvas(ref, bounds, zoom=None):
        xmin, ymin, xmax, ymax = bounds
        ox, oy = np.floor(xmin) - 1.0, np.ceil(ymax) + 1.0
        W, H = int(np.ceil((xmax - ox) / upp)) + 4, int(np.ceil((oy - ymin) / upp)) + 4
        cx = ox + (np.arange(W) + 0.5) * upp
        cy = oy - (np.arange(H) + 0.5) * upp
        X, Y = np.meshgrid(cx, cy)
        v = np.where(is_nuc(X.ravel(), Y.ravel()), 200, 25).reshape(H, W).astype(np.uint8)
        a = np.zeros((H, W, 4), np.uint8)
        a[..., 2] = v                                  # a blue-only stain: the brightest channel is read
        a[..., 3] = 255
        return Image.fromarray(a, "RGBA"), {"zoom": 18, "um_per_px": upp, "ox": ox, "oy": oy, "tiles": 1,
                                            "missing_tiles": 0, "failed_tiles": 0}
    monkeypatch.setattr(R, "raster_canvas", canvas)


def test_cmd_nuclear(catalog, tmp_path, monkeypatch, run_json):
    frame, is_nuc = _nuclear_world()
    patch_loaders(monkeypatch, molecules=_roi_loader(frame))
    _fake_tiles(monkeypatch, is_nuc)
    roi = _roi(tmp_path / "roi.geojson", (10, 5, 90, 45), "box")
    out = tmp_path / "out" / "nuc"
    code, res = run_json("qc", "nuclear", str(catalog), "-r", roi, "--genes", "Actb,bulk", "--anchor", "Malat1",
                         "--contrast", "Actb", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert abs(r["shift"]["dx"] + 1.0) <= 0.5 and abs(r["shift"]["dy"] - 1.5) <= 0.5, r["shift"]
    rows = {t["gene"]: t for t in r["table"]}
    assert rows["Malat1"]["role"] == "anchor" and rows["Malat1"]["enrichment"] > 1.5
    assert rows["Actb"]["enrichment"] < 0.5
    # uniform molecules fall on nuclei at the nuclear pixel share (the enrichment base also holds the anchor)
    assert abs(rows["bulk"]["nuclear_share"] - r["shift"]["nuclear_pixel_share"]) < 0.03, (rows["bulk"], r["shift"])
    assert r["frame"]["clipped"] is False and r["frame"]["raster_bounds_um"] == [0.0, 0.0, 100.0, 50.0]
    assert {g["key"] for g in r["gates"]} == {"nuclear_shift_um", "nuclear_step_um"}
    assert all(g["origin"] == "default" and g["class"] == "CONVENTION" for g in r["gates"])
    T = pd.read_csv(f"{out}.nuclear.tsv", sep="\t")
    assert list(T.columns) == Q.NUCLEAR_COLS and list(T.gene) == ["Malat1", "Actb", "bulk"]
    im = Image.open(f"{out}.nuclei.png")
    assert im.mode == "RGB" and im.size == tuple(r["stain"]["size"])
    assert (tmp_path / "out" / "nuc.qc-nuclear.provenance.json").exists()
    # an ROI beyond the raster's bounds is clipped (warning); one off the raster exits 4
    wide = _roi(tmp_path / "wide.geojson", (80, 5, 130, 45), "wide")
    code, res = run_json("qc", "nuclear", str(catalog), "-r", wide, "--genes", "Actb", "--anchor", "Malat1",
                         "-o", str(out))
    assert code == 0 and res["result"]["frame"]["clipped"] and any("clipped" in w for w in res["warnings"])
    far = _roi(tmp_path / "far.geojson", (300, 300, 340, 340), "far")
    code, res = run_json("qc", "nuclear", str(catalog), "-r", far, "--genes", "Actb", "--anchor", "Malat1",
                         "-o", str(out))
    assert code == 4 and "does not overlap" in res["message"]
    code, res = run_json("qc", "nuclear", str(catalog), "-r", roi, "--genes", "Actb", "--anchor", "Neat1",
                         "-o", str(out))
    assert code == 4 and "anchor" in res["message"]


def _artefact_frame(lawn=True, seed=3):
    """Tissue x 0..60, y 0..50; lawn x 70..100. Gm42418 and geneA share a patchy field and are lawn-heavy;
    geneB follows Mki67 and stays on tissue; bulk everywhere on tissue."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(12):
        for j in range(10):
            x, y = (i + 0.5) * 5, (j + 0.5) * 5
            f, q = rng.lognormal(0, 0.6), rng.lognormal(0, 0.6)
            for gene, mu in (("Gm42418", 30 * f), ("geneA", 30 * f), ("Mki67", 30 * q), ("geneB", 30 * q),
                             ("bulk", 3000)):
                rows.append((x, y, gene, rng.poisson(mu) + (gene == "bulk")))
    if lawn:
        for i in range(6):
            for j in range(10):
                x, y = 70 + (i + 0.5) * 5, (j + 0.5) * 5
                for gene, mu in (("Gm42418", 20), ("geneA", 20), ("bulk", 100), ("geneB", 0.1)):
                    rows.append((x, y, gene, rng.poisson(mu)))
    df = pd.DataFrame(rows, columns=["x", "y", "gene", "count"])
    return df[df["count"] > 0].reset_index(drop=True)


def _artefact_args(catalog, tmp_path, *extra):
    tissue = _roi(tmp_path / "tissue.geojson", (0, 0, 60, 50), "tissue")
    lawn = _roi(tmp_path / "lawn.geojson", (0, 0, 100, 50), "lawn")      # encloses the tissue: tissue rows left out
    return ["qc", "artefact", str(catalog), "-r", tissue, "--off-roi", lawn, "--query", "geneA", "geneB,absentGene",
            "--reference", "Gm42418", "--proliferation", "Mki67", "-o", str(tmp_path / "out" / "art"), *extra]


GATES = ["--grid-um", "5", "--smooth-um", "25", "--r-art-min", "0.2", "--r-margin", "0.1"]


def test_cmd_artefact(catalog, tmp_path, monkeypatch, run_json):
    patch_loaders(monkeypatch, molecules=_roi_loader(_artefact_frame()))
    code, res = run_json(*_artefact_args(catalog, tmp_path, *GATES))
    assert code == 0, res
    r = res["result"]
    rows = {t["gene"]: t for t in r["table"]}
    assert rows["geneA"]["status"] == "candidate" and rows["geneA"]["lawn_ratio"] > 1
    assert rows["geneB"]["status"] == "not flagged" and rows["absentGene"]["status"] == "absent"
    assert r["summary"]["lawn"] == "assessable" and r["summary"]["n_bins"] == 120
    tissue_counts = _artefact_frame().query("x < 60")
    assert rows["geneA"]["counts_on"] == tissue_counts.query("gene == 'geneA'")["count"].sum()
    gates = {g["key"]: g for g in r["gates"]}
    assert gates["artefact_grid_um"]["origin"] == "flag" and gates["artefact_lawn_min_counts"]["origin"] == "default"
    T = pd.read_csv(tmp_path / "out" / "art.artefact.tsv", sep="\t")
    assert list(T.columns) == Q.ARTEFACT_COLS
    L = pd.read_csv(tmp_path / "out" / "art.lawn.tsv", sep="\t")
    assert set(L.gene[:2]) == {"Gm42418", "geneA"}
    assert (tmp_path / "out" / "art.qc-artefact.provenance.json").exists()


def test_cmd_artefact_unassessable(catalog, tmp_path, monkeypatch, run_json):
    """A Catalog cut to the tissue: the off-tissue ROI holds no molecule -> every gene 'unassessable'."""
    patch_loaders(monkeypatch, molecules=_roi_loader(_artefact_frame(lawn=False)))
    code, res = run_json(*_artefact_args(catalog, tmp_path, *GATES))
    assert code == 0, res
    r = res["result"]
    assert r["summary"]["lawn"] == "unassessable" and r["summary"]["n_off"] == 0
    present = [t for t in r["table"] if t["present"]]
    assert present and all(t["status"] == "unassessable" and t["lawn_ratio"] is None for t in present)
    assert all(t["candidate"] is None and t["lawn_only"] is None for t in present)     # NA, not False
    assert r["status_counts"].get("unassessable") == 2 and "not flagged" not in r["status_counts"]
    assert any("unassessable is not a pass" in w for w in res["warnings"])


def test_cmd_artefact_gates_required(catalog, tmp_path, monkeypatch, run_json):
    calls = patch_loaders(monkeypatch, molecules=_roi_loader(_artefact_frame()))
    code, res = run_json(*_artefact_args(catalog, tmp_path, "--grid-um", "5", "--smooth-um", "25"))
    assert code == 4 and "qc.artefact_r_art_min" in res["message"] and "--r-art-min" in res["message"]
    code, res = run_json(*_artefact_args(catalog, tmp_path, "--grid-um", "5", "--smooth-um", "25",
                                         "--r-art-min", "0.2"))
    assert code == 4 and "qc.artefact_r_margin" in res["message"]   # needed with --proliferation
    assert not calls["molecules"], "gates are read before any molecule is loaded"
    pf = tmp_path / "params.yaml"
    pf.write_text("qc:\n  artefact_grid_um: 5\n  artefact_smooth_um: 25\n  artefact_r_art_min:\n    value: 0.2\n"
                  "    class: INHERITED\n    source: carto-ops starting value\n  artefact_r_margin: 0.1\n")
    code, res = run_json(*_artefact_args(catalog, tmp_path, "--params", str(pf)))
    assert code == 0, res
    g = {x["key"]: x for x in res["result"]["gates"]}
    assert g["artefact_r_art_min"]["origin"] == "params-file" and g["artefact_r_art_min"]["class"] == "INHERITED"
    # --classes needs its class-size floor; with it the wc_ columns are measured
    halves = tmp_path / "halves.geojson"
    roimod.write_roi_collection(halves, [roimod.Roi("low", roimod.rect(0, 0, 60, 25)),
                                         roimod.Roi("high", roimod.rect(0, 25, 60, 50))])
    code, res = run_json(*_artefact_args(catalog, tmp_path, "--params", str(pf), "--classes", str(halves)))
    assert code == 4 and "qc.artefact_min_class_bins" in res["message"]
    code, res = run_json(*_artefact_args(catalog, tmp_path, "--params", str(pf), "--classes", str(halves),
                                         "--min-class-bins", "20"))
    assert code == 0, res
    rows = {t["gene"]: t for t in res["result"]["table"]}
    assert rows["geneA"]["wc_artefact"] > 0.8 and rows["geneB"]["wc_prolif"] > 0.8


def test_cmd_artefact_text(catalog, tmp_path, monkeypatch, capsys):
    from cartoagent import cli
    patch_loaders(monkeypatch, molecules=_roi_loader(_artefact_frame(lawn=False)))
    with pytest.raises(SystemExit) as e:
        cli.main(_artefact_args(catalog, tmp_path, *GATES))
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "lawn unassessable" in out and "unassessable" in out.split("geneA", 1)[1].splitlines()[0]


def test_nuclear_needs_an_roi():
    """No ROI means the whole Sample: qc nuclear refuses it (exit 4) instead of failing on a missing crop box."""
    from cartoagent.commands import qc as QC
    with pytest.raises(UserFixableError, match="needs one ROI file"):
        QC._one_region([])
