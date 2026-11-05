"""`cartoagent de genes` (commands/_de/genes.py): label-free gene DE between two regions, offline.

- a null simulation: spatially clustered counts with no difference between the regions; the block test
  (stats.quasi_poisson_block) is calibrated, the pooled count test (stats.pooled_binomial) is inflated.
- binning and background sampling, ported from carto-ops-custom tests/test_roi_bins.py: blocks come out in a
  canonical order whatever the order molecules arrive in, background blocks lie wholly inside the sampled boxes, and
  the result is the same under different PYTHONHASHSEED values (each run in its own interpreter).
- the command on a toy Catalog with molecules.load_molecules replaced by an in-memory table.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import molecules as M, roi as roimod, tools
from cartoagent.commands._de import genes as G
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single


# ================================================================ null simulation

def _simulate(rng, n_genes=300, n_blocks=150, lib=2000, shape=0.5, effect=None):
    """Blocks x genes counts of two regions drawn from one law: Poisson(lib_b x share_g x m_bg) with a gamma(shape)
    block-gene multiplier of mean 1 (molecules of a gene cluster in space). effect: {gene index: B / A ratio}."""
    share = rng.gamma(1.0, 1.0, n_genes)
    share /= share.sum()
    out = []
    for region in (0, 1):
        L = rng.poisson(lib, n_blocks)[:, None]
        mult = rng.gamma(shape, 1.0 / shape, (n_blocks, n_genes))
        rate = L * share[None, :] * mult
        if region == 1 and effect:
            for g, r in effect.items():
                rate[:, g] *= r
        out.append(rng.poisson(rate))
    return out


def test_null_block_calibrated_pooled_inflated():
    rng = np.random.default_rng(7)
    XA, XB = _simulate(rng)
    genes = [f"G{i:03d}" for i in range(XA.shape[1])]
    t = G.gene_tests(XA, XB, genes, "a", "b", min_total=10)
    assert t.attrs["genes_tested"] == len(t) > 250
    p_block = 10.0 ** -t["log10p_block"].to_numpy()
    p_pooled = 10.0 ** -t["log10p_pooled"].to_numpy()
    frac_block, frac_pooled = (p_block < 0.05).mean(), (p_pooled < 0.05).mean()
    assert 0.01 <= frac_block <= 0.10, frac_block                  # calibrated: about 5 %
    assert frac_pooled > 0.4, frac_pooled                          # molecules as independent: inflated
    assert (t["fdr_block"] < 0.05).sum() <= 2
    assert (t["dispersion"] > 2).mean() > 0.9                      # the blocks carry the extra variance
    assert np.allclose(t["log10p"], t["log10p_block"]) and (t["test"] == "block").all()


def test_block_test_finds_a_real_difference():
    rng = np.random.default_rng(3)
    XA, XB = _simulate(rng, effect={5: 3.0, 6: 1 / 3.0})
    genes = [f"G{i:03d}" for i in range(XA.shape[1])]
    t = G.gene_tests(XA, XB, genes, "a", "b", min_total=10).set_index("gene")
    assert t.loc["G005", "fdr_block"] < 0.01 and t.loc["G005", "direction"] == "b" and t.loc["G005", "log2fc"] > 1
    assert t.loc["G006", "fdr_block"] < 0.01 and t.loc["G006", "direction"] == "a" and t.loc["G006", "log2fc"] < -1
    pooled = G.gene_tests(XA, XB, genes, "a", "b", min_total=10, test="pooled")
    assert np.allclose(pooled["log10p"], pooled["log10p_pooled"]) and (pooled["test"] == "pooled").all()


def test_gene_tests_columns_cpm_and_min_total():
    XA = np.array([[5, 0, 1], [5, 0, 1]])
    XB = np.array([[1, 0, 9], [1, 0, 9]])
    t = G.gene_tests(XA, XB, ["X", "Y", "Z"], "a", "b", min_total=3)
    assert list(t.columns) == G.TIDY_COLS + G.EXTRA_COLS
    assert set(t["gene"]) == {"X", "Z"}                            # Y: count_a + count_b < 3
    r = t.set_index("gene")
    assert r.loc["X", "cpm_a"] == pytest.approx(10 / 12 * 1e6) and r.loc["Z", "cpm_b"] == pytest.approx(18 / 20 * 1e6)
    assert r.loc["X", "direction"] == "a" and r.loc["Z", "direction"] == "b"
    assert t.attrs["n_blocks_a"] == 2 and t.attrs["total_b"] == 20
    with pytest.raises(UserFixableError, match="no molecules"):
        G.gene_tests(np.zeros((0, 3)), XB, ["X", "Y", "Z"], "a", "b")


def test_gene_codes_drop_control_probes():
    genes, ia, ib = G.gene_codes(["UMOD", "NegControlProbe_1", "BLANK_0003"], ["PODXL", "UMOD"])
    assert genes == ["PODXL", "UMOD"] and ia.tolist() == [1, -1, -1] and ib.tolist() == [0, 1]
    genes, ia, _ = G.gene_codes(["UMOD", "NegControlProbe_1"], [], keep_controls=True)
    assert genes == ["NegControlProbe_1", "UMOD"] and ia.tolist() == [1, 0]


def test_drop_overlap_rule():
    assert G.drop_overlap(np.zeros(100, bool), np.zeros(80, bool), 100, 80, "a", "b") == 0
    edge = np.zeros(100_000, bool)
    edge[:5] = True
    assert G.drop_overlap(edge, edge, 100_000, 100_000, "a", "b") == 5     # a shared edge: dropped from both
    edge[:500] = True
    with pytest.raises(UserFixableError, match="overlap"):
        G.drop_overlap(edge, edge, 100_000, 100_000, "a", "b")


# ================================================================ binning and sampling (port of test_roi_bins.py)

def _molecules(rng, n=6000, box=(0.0, 0.0, 600.0, 300.0), tissue_xmax=400.0):
    """Molecules on tissue (x < tissue_xmax); the rest of the box is glass."""
    x = rng.uniform(box[0], tissue_xmax, n)
    y = rng.uniform(box[1], box[3], n)
    g = rng.choice([f"G{i}" for i in range(20)], n)
    c = rng.integers(1, 3, n).astype(float)
    x[:3], y[:3] = 50.0, 100.0          # molecules exactly on block and box corners
    return pd.DataFrame({"x": x, "y": y, "gene": g, "count": c})


def test_bin_blocks_canonical_order_and_arrival():
    """Blocks by bx then by; the same keys and counts when molecules arrive in another order."""
    rng = np.random.default_rng(0)
    df = _molecules(rng)
    genes, codes, _ = G.gene_codes(df["gene"], [])
    k1, X1 = G.bin_blocks(df["x"], df["y"], codes, df["count"], len(genes), 25.0)
    perm = rng.permutation(len(df))
    k2, X2 = G.bin_blocks(df["x"].to_numpy()[perm], df["y"].to_numpy()[perm], codes[perm],
                          df["count"].to_numpy()[perm], len(genes), 25.0)
    assert np.array_equal(k1, k2) and (X1 != X2).nnz == 0
    assert (np.lexsort((k1[:, 1], k1[:, 0])) == np.arange(len(k1))).all()
    assert X1.sum() == df["count"].sum()
    assert G.block_keys([50.0, 49.999], [0.0, -0.001], 25.0)[0].tolist() == [2, 1]
    assert G.block_keys([50.0, 49.999], [0.0, -0.001], 25.0)[1].tolist() == [0, -1]


class _Loader:
    """load_box stand-in: the molecules of a box, edges included (as a punkst region export), in a shuffled order
    when `shuffle` (the export's rows arriving out of turn)."""

    def __init__(self, df, shuffle=False):
        self.df, self.calls = df, []
        self.rng = np.random.default_rng(11) if shuffle else None

    def __call__(self, box):
        self.calls.append(box)
        d = self.df
        sel = d[(d["x"] >= box[0]) & (d["x"] <= box[2]) & (d["y"] >= box[1]) & (d["y"] <= box[3])]
        return sel.iloc[self.rng.permutation(len(sel))] if self.rng is not None else sel


def _background(df, seed=0, shuffle=False, n=12, exclude=None, block=25.0):
    side = G.box_side(150.0, block)
    boxes = G.candidate_boxes((0.0, 0.0, 600.0, 300.0), side, seed)
    mol, kept, tried = G.sample_background(_Loader(df, shuffle), boxes, n, exclude=exclude)
    genes, codes, _ = G.gene_codes(mol["gene"], [])
    keys, X = G.bin_blocks(mol["x"], mol["y"], codes, mol["count"], len(genes), block)
    return mol, kept, tried, keys, X, side


def test_background_sampling_area_weighted_and_whole_blocks():
    rng = np.random.default_rng(1)
    df = _molecules(rng)
    roi = roimod.Roi("glom", roimod.circle(100.0, 150.0, 40.0))
    mol, kept, tried, keys, X, side = _background(df, exclude=roi)
    assert side == 150.0 and len(kept) == 6                       # 3 x 2 boxes hold tissue; glass boxes rejected
    assert tried == 8                                             # every candidate box (4 x 2) visited
    assert all(b[2] <= 450.0 for b in kept) and all(b[4] > 0 for b in kept)
    assert not roimod.contains_xy(roi, mol["x"], mol["y"]).any()  # ROI molecules left out of the background
    inside = np.zeros(len(df), bool)                              # every tissue molecule outside the ROI, once
    for b in kept:
        inside |= G.in_box(df["x"], df["y"], b)
    inside &= ~roimod.contains_xy(roi, df["x"], df["y"])
    assert len(mol) == inside.sum() and mol["count"].sum() == df.loc[inside, "count"].sum()
    for bx, by in keys:                                           # blocks lie wholly inside a kept box
        x0, y0 = bx * 25.0, by * 25.0
        assert any(b[0] <= x0 and x0 + 25.0 <= b[2] and b[1] <= y0 and y0 + 25.0 <= b[3] for b in kept)
    mol2, kept2, *_ = _background(df, exclude=roi, n=3)
    assert len(kept2) == 3 and [b[:4] for b in kept2] == [b[:4] for b in kept[:3]]   # stops at n, same order


def test_background_same_when_rows_arrive_shuffled_and_seeded():
    rng = np.random.default_rng(2)
    df = _molecules(rng)
    _, ka, _, keys_a, Xa, _ = _background(df, n=5)
    _, kb, _, keys_b, Xb, _ = _background(df, n=5, shuffle=True)
    assert ka == kb and np.array_equal(keys_a, keys_b) and (Xa != Xb).nnz == 0
    _, kc, *_ = _background(df, n=5, seed=1)
    assert [b[:4] for b in kc] != [b[:4] for b in ka]             # another seed draws other boxes
    b1 = G.candidate_boxes((0, 0, 600, 300), 150.0, 4)
    assert np.array_equal(b1, G.candidate_boxes((0, 0, 600, 300), 150.0, 4)) and len(b1) == 8


def test_sample_background_dry_run_visits_n_boxes():
    boxes = G.candidate_boxes((0, 0, 600, 300), 150.0, 0)
    seen = []
    mol, kept, tried = G.sample_background(lambda b: seen.append(b) or pd.DataFrame(), boxes, 3, dry_run=True)
    assert len(seen) == 3 and tried == 3 and not kept and len(mol) == 0


DIGEST = """
import hashlib, numpy as np, pandas as pd
from cartoagent.commands._de import genes as G
rng = np.random.default_rng(5)
n = 4000
df = pd.DataFrame({"x": rng.uniform(0, 400, n), "y": rng.uniform(0, 300, n),
                   "gene": rng.choice(["Zeta", "alpha", "Mid", "b2", "NegControlProbe_3", "c1"], n),
                   "count": rng.integers(1, 3, n).astype(float)})
def load(box):
    d = df[(df.x >= box[0]) & (df.x <= box[2]) & (df.y >= box[1]) & (df.y <= box[3])]
    return d.iloc[np.random.default_rng(int(box[0] + 7 * box[1])).permutation(len(d))]
boxes = G.candidate_boxes((0, 0, 600, 300), G.box_side(150, 25), 0)
mol, kept, tried = G.sample_background(load, boxes, 5)
roi = df[(df.x < 100) & (df.y < 100)]
genes, ia, ib = G.gene_codes(roi["gene"], mol["gene"])
ka, XA = G.bin_blocks(roi.x[ia >= 0], roi.y[ia >= 0], ia[ia >= 0], roi["count"][ia >= 0], len(genes), 25)
kb, XB = G.bin_blocks(mol.x[ib >= 0], mol.y[ib >= 0], ib[ib >= 0], mol["count"][ib >= 0], len(genes), 25)
t = G.gene_tests(XA, XB, genes, "roi", "background", min_total=5)
h = hashlib.md5(repr(kept).encode())
for a in (ka, kb, XA.toarray(), XB.toarray()):
    h.update(np.ascontiguousarray(a).tobytes())
h.update(t.to_csv(sep="\\t", float_format="%.10g").encode())
print(h.hexdigest())
"""


def test_hash_seed():
    """The same boxes, blocks and DE table under PYTHONHASHSEED 0, 1, 2 (each run in its own interpreter)."""
    got = set()
    for s in ("0", "1", "2"):
        r = subprocess.run([sys.executable, "-c", DIGEST], check=True, capture_output=True, text=True,
                           env={**os.environ, "PYTHONHASHSEED": s},
                           cwd=Path(__file__).resolve().parents[1])  # `-c` imports from the cwd: the repository
        got.add(r.stdout.split()[-1])
    assert len(got) == 1, got


# ================================================================ the command (load_molecules replaced)

def _roi(path, x0, y0, x1, y1, name):
    path.write_text(json.dumps({"type": "Feature", "properties": {"title": name}, "geometry": {
        "type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}))
    return path


@pytest.fixture
def toy(tmp_path, monkeypatch):
    """make_single (bbox 0..100 x 0..50 µm) and an in-memory molecule table: UMOD three times denser for x > 60,
    plus a control probe; load_molecules returns the rows inside the ROI or bbox asked for."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_PUNKST", "punkst")
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    cat = make_single(tmp_path / "cat")
    rng = np.random.default_rng(0)
    n = 30000
    x, y = rng.uniform(0, 100, n), rng.uniform(0, 50, n)
    names = np.array([f"G{i:02d}" for i in range(20)] + ["UMOD", "NegControlProbe_1"])
    w = np.ones(len(names))
    w[-2] = 3.0
    g = rng.choice(names, n, p=w / w.sum())
    keep = ~((g == "UMOD") & (x <= 60) & (rng.random(n) < 2 / 3))   # UMOD 3x denser for x > 60
    df = pd.DataFrame({"x": x[keep], "y": y[keep], "gene": g[keep], "count": 1.0})
    calls = []

    def fake_load(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False):
        calls.append({"rois": rois, "bbox": bbox, "layers": layers})
        if rois:
            r = rois[0] if isinstance(rois, list) else rois
            r = r if isinstance(r, roimod.Roi) else roimod.load_roi(r)
            return df[roimod.contains_xy(r, df["x"], df["y"])].reset_index(drop=True)
        b = bbox
        return df[(df["x"] >= b[0]) & (df["x"] <= b[2]) & (df["y"] >= b[1]) & (df["y"] <= b[3])].reset_index(
            drop=True)

    monkeypatch.setattr(M, "load_molecules", fake_load)
    yield {"cat": cat, "df": df, "calls": calls, "dir": tmp_path}
    tools.configure()


def test_de_genes_two_rois(toy, run_json):
    d = toy["dir"]
    a = _roi(d / "left.geojson", 5, 5, 35, 45, "left")
    b = _roi(d / "right.geojson", 65, 5, 95, 45, "right")
    out = d / "out" / "g"
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-r", str(b), "--block-um", "10",
                         "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["contrast"] == "left_vs_right" and r["summary"]["test"] == "block"
    assert all(c["layers"] == [] for c in toy["calls"])                  # label-free: no layer read
    t = pd.read_csv(f"{out}.left_vs_right.tidy.tsv", sep="\t")
    assert list(t.columns) == G.TIDY_COLS + G.EXTRA_COLS
    assert "NegControlProbe_1" not in set(t["gene"])
    u = t.set_index("gene").loc["UMOD"]
    assert u["direction"] == "right" and u["log2fc"] > 1 and u["fdr_block"] < 0.01
    assert "UMOD" in r["summary"]["top_b"]
    others = t[t["gene"] != "UMOD"]
    assert (others["fdr_block"] > 0.05).mean() > 0.8
    blocks = pd.read_csv(f"{out}.left_vs_right.blocks.tsv", sep="\t")
    assert set(blocks["group"]) == {"left", "right"} and (blocks["total"] > 0).all()
    assert r["summary"]["n_blocks_a"] == (blocks["group"] == "left").sum()
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["params"]["test"] == "block" and prov["params"]["direction"] == "log2fc > 0 means higher in right"
    assert prov["notes"]["control_probe_rows_dropped"] > 0
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-r", str(b), "--block-um", "10",
                         "--test", "pooled", "--keep-control-probes", "-o", str(out) + "p")
    assert code == 0, res
    t = pd.read_csv(f"{out}p.left_vs_right.tidy.tsv", sep="\t")
    assert np.allclose(t["log10p"], t["log10p_pooled"]) and "NegControlProbe_1" in set(t["gene"])


def test_de_genes_background_sampled(toy, run_json):
    d = toy["dir"]
    b = _roi(d / "right.geojson", 65, 5, 95, 45, "right")
    out = d / "out" / "bg"
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(b), "--background", "sampled",
                         "--block-um", "10", "--bg-box-um", "20", "--bg-boxes", "6", "--seed", "3", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["contrast"] == "background_vs_right"
    boxes = pd.read_csv(f"{out}.background.boxes.tsv", sep="\t")
    assert len(boxes) == 6 and ((boxes["xmax"] - boxes["xmin"]) == 20).all()
    df = toy["df"]
    df = df[df["gene"] != "NegControlProbe_1"]
    roi = roimod.load_roi(b)
    inside = np.zeros(len(df), bool)
    for bx in boxes[["xmin", "ymin", "xmax", "ymax"]].to_numpy():
        inside |= G.in_box(df["x"], df["y"], bx)
    inside &= ~roimod.contains_xy(roi, df["x"], df["y"])
    assert r["summary"]["total_a"] == pytest.approx(df.loc[inside, "count"].sum())
    t = pd.read_csv(f"{out}.background_vs_right.tidy.tsv", sep="\t").set_index("gene")
    assert t.loc["UMOD", "direction"] == "right" and t.loc["UMOD", "log2fc"] > 0
    prov = json.loads(Path(f"{out}.de.provenance.json").read_text())
    assert prov["inputs"]["background"]["boxes_kept"] == 6 and prov["params"]["bg_box_um"] == 20.0
    code, res2 = run_json("de", "genes", str(toy["cat"]), "-r", str(b), "--background", "sampled",
                          "--block-um", "10", "--bg-box-um", "20", "--bg-boxes", "6", "--seed", "3",
                          "-o", str(out) + "2")
    assert code == 0 and res2["result"]["summary"] == r["summary"]             # seeded: the same draw


def test_de_genes_errors(toy, run_json):
    d = toy["dir"]
    a = _roi(d / "a.geojson", 5, 5, 35, 45, "a")
    a2 = _roi(d / "a2.geojson", 10, 5, 40, 45, "a2")
    out = str(d / "out" / "e")
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-o", out)
    assert code == 4 and "--background sampled" in res["message"]
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-r", str(a2), "--background", "sampled",
                         "-o", out)
    assert code == 4 and "one --roi" in res["message"]
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-r", str(a2), "-o", out)
    assert code == 4 and "overlap" in res["message"]
    code, res = run_json("de", "genes", str(toy["cat"]), "-r", str(a), "-r", str(a2), "--block-um", "0", "-o", out)
    assert code == 4 and "--block-um" in res["message"]


def test_de_genes_dry_run_exports(tmp_path, monkeypatch, run_json):
    """Without the fake loader: --dry-run shows the punkst exports (two ROIs) and writes nothing."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_PUNKST", "punkst")
    monkeypatch.setattr(M, "check_genes_all", lambda ds, **kw: {})
    tools.configure()
    cat = make_single(tmp_path / "cat")
    a = _roi(tmp_path / "a.geojson", 5, 5, 35, 45, "a")
    b = _roi(tmp_path / "b.geojson", 65, 5, 95, 45, "b")
    out = tmp_path / "out" / "dry"
    try:
        code, res = run_json("--dry-run", "de", "genes", str(cat), "-r", str(a), "-r", str(b), "-o", str(out))
        assert code == 0, res
        cmds = res["result"]["commands"]
        assert res["result"]["dry_run"] and len(cmds) == 2 and all("export-pmtiles" in c for c in cmds)
        assert all("--extract-region-geojson" in c for c in cmds)
        code, res = run_json("--dry-run", "de", "genes", str(cat), "-r", str(b), "--background", "sampled",
                             "--bg-boxes", "2", "--block-um", "10", "--bg-box-um", "20", "-o", str(out))
        assert code == 0 and len(res["result"]["commands"]) == 3            # the ROI and two background boxes
        assert not list((tmp_path / "out").glob("*")) if (tmp_path / "out").exists() else True
    finally:
        tools.configure()
