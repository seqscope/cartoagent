"""`cartoagent sc mex` and cartoagent.singlecell, offline: a toy local Catalog whose PMTiles are empty stand-ins and a
fake tools.run that serves punkst / pmpoint exports from an in-memory molecule table (filtered by the region or the
bounds the command asks for), so the real export, join, strip and accumulation code runs end to end."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from cartoagent import molecules as M, roi as R, singlecell as SC, tools
from cartoagent.commands import sc as SCM
from cartoagent.errors import UserFixableError

from helpers.singlecell import CENTRES, GENES, make_catalog  # noqa: F401  (make_catalog: used below)
from helpers.singlecell import filter_rows as _filter, opt as _opt


# ---------------------------------------------------------------- ported units

def test_mex_roundtrip(tmp_path):
    X = sparse.random(7, 4, density=0.4, random_state=1, format="csr")
    X.data = np.ceil(X.data * 5)
    SC.write_mex(tmp_path, X, [f"c{i}" for i in range(7)], list("abcd"))
    Y, bc, g = SC.read_mex(tmp_path)
    assert bc[0] == "c0" and g == list("abcd")
    assert np.allclose(Y.toarray(), X.toarray())


def test_parse_groups(tmp_path):
    order, g = SC.parse_groups("ctrl:s1,s2;more:s3")
    assert order == ["ctrl", "more"] and g == {"s1": "ctrl", "s2": "ctrl", "s3": "more"}
    f = tmp_path / "g.tsv"
    f.write_text("sample\tdonor\tgroup\ns1\tx\tctrl\ns2\ty\tless\ns3\tz\tmore\n")
    order, g = SC.parse_groups(tsv=f, compare="more,ctrl")
    assert order == ["more", "ctrl"] and set(g) == {"s1", "s3"}
    with pytest.raises(UserFixableError):
        SC.parse_groups(tsv=f)                                     # three groups, no --compare
    with pytest.raises(UserFixableError):
        SC.parse_groups("ctrl:s1;ctrl:s2")


def test_accumulator_chunks_and_majority():
    rng = np.random.default_rng(0)
    n = 500
    keys = rng.choice([f"k{i}" for i in range(40)], n)
    genes = rng.choice(GENES, n)
    cnt = rng.integers(1, 4, n)
    x, y = rng.uniform(0, 100, n), rng.uniform(0, 100, n)
    lab = rng.integers(-1, 3, n)
    one = SC.CellAccumulator(["L"])
    one.add(keys, genes, cnt, x, y, {"L": lab})
    many = SC.CellAccumulator(["L"])
    for part in np.array_split(rng.permutation(n), 7):
        many.add(pd.Categorical(keys[part]), genes[part], cnt[part], x[part], y[part], {"L": lab[part]})
    a, b = one.result({"L": 3}), many.result({"L": 3})
    assert a["barcodes"] == b["barcodes"] == sorted(set(keys)) and a["genes"] == GENES
    assert (a["X"] != b["X"]).nnz == 0 and np.allclose(a["x"], b["x"]) and np.allclose(a["y"], b["y"])
    want = pd.DataFrame({"k": keys, "g": genes, "c": cnt}).pivot_table(index="k", columns="g", values="c",
                                                                      aggfunc="sum", fill_value=0)
    assert np.array_equal(a["X"].toarray(), want.loc[a["barcodes"], GENES].to_numpy())
    assert a["X"].sum() == cnt.sum() == a["total"]
    m, miss = a["layers"]["L"]
    assert m.sum() + miss.sum() == cnt.sum()
    top, frac = SC.majority_label(sparse.csr_matrix(np.array([[0, 3, 1], [2, 2, 0], [0, 0, 0]])))
    assert top.tolist() == [1, 0, -1] and frac[0] == pytest.approx(0.75) and np.isnan(frac[2])


def test_square_keys_and_strips():
    k = SCM.square_key([0.5, 7.99, 8.0, -0.1], [0.0, 15.9, 16.0, -8.0], 8.0)
    assert SCM.square_barcodes(k) == ["0_0", "0_1", "1_2", "-1_-1"]
    strips = SCM.strip_regions((0, 0, 100, 50), 20)
    assert [(lo, hi) for _, lo, hi in strips] == [(-np.inf, 20.0), (20.0, 40.0), (40.0, np.inf)]
    assert strips[1][0].bounds() == pytest.approx((-1, 19, 101, 41))
    assert SCM.zoom_status(None, 18) == (18, False) and SCM.zoom_status(15, 18) == (15, True)
    assert SCM.zoom_status(15, None) == (15, True)
    with pytest.raises(UserFixableError):
        SCM.zoom_status(19, 18)


def test_cell_factors_batches(tmp_path):
    mat = sparse.csr_matrix(np.arange(15).reshape(5, 3))
    idx = np.array([0, 2, 3, 4])
    bc = ["a", "c", "d", "e"]
    one = SCM.write_cell_factors(tmp_path / "one.tsv.gz", bc, [("L", mat, np.arange(5))], idx)
    many = SCM.write_cell_factors(tmp_path / "many.tsv.gz", bc, [("L", mat, np.arange(5))], idx, batch=3)
    a, b = pd.read_csv(one, sep="\t"), pd.read_csv(many, sep="\t")
    assert a.equals(b) and list(a.columns) == ["barcode", "L_0", "L_1", "L_2", "L_missing"]
    assert a["L_1"].tolist() == [1, 7, 10, 13] and a["L_missing"].tolist() == [0, 2, 3, 4]


# ---------------------------------------------------------------- toy Catalog + fake tools

# The toy Catalog (make_catalog, its tables, _opt and _filter) lives in tests/helpers/singlecell.py.


@pytest.fixture
def toy(tmp_path, monkeypatch):
    """Factory: build a toy Catalog and route tools.run to its tables. Returns the catalog dict; `calls` lists the
    commands run."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(SCM, "genes_max_zoom", lambda ds: 18)
    state = {"cat": None, "calls": []}

    def run(cmd, stdout=None, check=True, capture=False, cwd=None):
        cmd = [str(c) for c in cmd]
        state["calls"].append(cmd)
        if tools.is_dry_run():
            return None
        cat = state["cat"]
        name = Path(_opt(cmd, "--in") or "x").name
        if cmd[:2] == ["punkst", "export-pmtiles"]:
            out = _opt(cmd, "--out")
            if name == "genes_all.pmtiles":
                t = _filter(cat["mol"], cmd)
                z = _opt(cmd, "--zoom")
                if z is not None and int(z) < 18:
                    t = t.iloc[::2]                                      # a lower zoom holds a subsample
            else:
                t = _filter(cat["cells"], cmd)
            body = t.to_csv(sep="\t", index=False, na_rep="NA")
            Path(f"{out}.tsv").write_text("#" + body)
            Path(f"{out}.index").write_bytes(b"")
        return None

    def outlines(ref, box=None, roi=None):
        """molecules.read_cell_outlines served from the toy tables: polygons meeting the region (centre within the
        region + half side)."""
        state["calls"].append(["read cell outlines", str(ref)])
        t = state["cat"]["sq"] if Path(str(ref)).name.startswith("sq") else state["cat"]["bnd"]
        if roi is not None:
            big = R.Roi("b", roi.buffer(10))
            t = t[R.contains_xy(big, t["X"].to_numpy(float), t["Y"].to_numpy(float))]
        return t

    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(M, "read_cell_outlines", outlines)

    def make(name="toy", **kw):
        state["cat"] = make_catalog(tmp_path / name, **kw)
        state["cat"]["calls"] = state["calls"]
        return state["cat"]
    return make


def _roi(path, xmin, ymin, xmax, ymax, name="box"):
    R.write_roi(path, R.rect(xmin, ymin, xmax, ymax), name)
    return path


def _expected(mol, keys):
    t = mol.assign(k=keys).groupby(["k", "gene"])["count"].sum().unstack(fill_value=0)
    return t.reindex(columns=sorted(t.columns), fill_value=0)


# ---------------------------------------------------------------- command

def test_sc_mex_roi_cells_and_labels(toy, tmp_path, run_json):
    cat = toy()
    roi = _roi(tmp_path / "box.geojson", 0, 0, 80, 50)
    out = tmp_path / "mex"
    code, res = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "-l", "t12-f4", "--min-tx", "1", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    mol = cat["mol"][cat["mol"]["x"] <= 80]
    inc = mol["cell_id"] != "UNASSIGNED"
    want = _expected(mol[inc], mol.loc[inc, "cell_id"])
    d = out / "toy-sc"
    X, bc, genes = SC.read_mex(d)
    assert bc == sorted(want.index) == ["c1", "c2", "c3", "c4"] and genes == list(want.columns)
    assert np.array_equal(X.toarray(), want.loc[bc].to_numpy())
    assert r["counts"] == int(mol.loc[inc, "count"].sum()) and r["n_cells"] == 4
    assert r["molecules_not_in_cell"] == int(mol.loc[~inc, "count"].sum())
    assert r["n_labelled"] == 4 and r["frac_labelled"] == 1.0 and r["subsampled"] is False
    cells = SC.read_cells(d)
    assert list(cells.columns) == SC.CELLS_COLUMNS
    assert cells["label"].tolist() == [0, 1, 2, 0]
    assert cells["label_name"].tolist() == ["Podocyte", "Tubule", "Immune", "Podocyte"]
    g = mol[inc].groupby("cell_id")
    assert np.allclose(cells["x"], g["x"].mean().loc[bc], atol=1e-3)
    assert cells["n_counts"].tolist() == g["count"].sum().loc[bc].tolist()
    cf = pd.read_csv(d / SC.CELL_FACTORS_FILE, sep="\t")
    assert [c for c in cf.columns if c.startswith("t12-f4_")] == [f"t12-f4_{k}" for k in range(4)] + ["t12-f4_missing"]
    k1 = mol[inc].groupby(["cell_id", "t12-f4-pixel_K1"])["count"].sum().unstack(fill_value=0)
    k1 = k1.reindex(columns=range(4), fill_value=0).loc[bc]
    assert np.array_equal(cf[[f"t12-f4_{k}" for k in range(4)]].to_numpy(), k1.to_numpy())
    lc = pd.read_csv(d / "label_counts.tsv", sep="\t")
    assert lc[["label", "name", "n_cells"]].values.tolist() == [[0, "Podocyte", 2], [1, "Tubule", 1], [2, "Immune", 1]]
    meta = SC.mex_meta(d)
    assert meta["mode"] == "cells" and meta["for_per_cell_de"] is True and meta["export_zoom"] == 18
    assert SC.require_full_resolution(d)["subsampled"] is False
    assert (out / "summary.tsv").exists() and (d / "summary.tsv").exists()
    # same settings again: skipped; other settings: exit 4 until --force
    code, res2 = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "-l", "t12-f4", "--min-tx", "1", "-o", str(out))
    assert code == 0 and res2["result"]["samples"][0]["status"] == "skipped (exists)"
    assert res2["result"]["counts"] == r["counts"]
    code, res3 = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "-o", str(out))
    assert code == 4 and "--force" in res3["message"]
    code, res4 = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "--min-tx", "6", "--force", "-o", str(out))
    assert code == 0
    s = res4["result"]["samples"][0]
    small = g["count"].sum()
    assert s["cells_below_min_tx"] == int((small < 6).sum()) and s["counts_below_min_tx"] == int(small[small < 6].sum())
    assert s["counts"] == int(small[small >= 6].sum())
    assert not (d / SC.CELL_FACTORS_FILE).exists()                       # no -l this time


def test_labels_from_boundaries_when_cells_topk_empty(toy, tmp_path, run_json):
    cat = toy(labelled_cells=False)
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    code, res = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "--min-tx", "1", "-o", str(tmp_path / "o"))
    assert code == 0, res
    cells = SC.read_cells(tmp_path / "o" / "toy-sc")
    assert cells["barcode"].tolist() == ["c1", "c2", "c3", "c4", "c5"]
    assert cells["label"].astype("float").fillna(-1).tolist() == [0, 1, 2, 0, -1]   # c5 has no cluster
    assert res["result"]["n_labelled"] == 4 and res["result"]["frac_labelled"] == 0.8
    assert any("read cell outlines" in c for c in cat["calls"])
    assert any("boundaries" in w for w in res["warnings"])


def test_pseudo_cells_bin_um_and_no_cell_ids(toy, tmp_path, run_json):
    cat = toy()
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    code, res = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "--bin-um", "10", "--min-tx", "1",
                         "-o", str(tmp_path / "sq"))
    assert code == 0, res
    mol = cat["mol"]
    keys = (np.floor(mol["x"] / 10).astype(int).astype(str) + "_" + np.floor(mol["y"] / 10).astype(int).astype(str))
    want = _expected(mol, keys)
    X, bc, genes = SC.read_mex(tmp_path / "sq" / "toy-sc")
    assert sorted(bc) == sorted(want.index) and np.array_equal(X.toarray(), want.loc[bc].to_numpy())
    r = res["result"]
    assert r["molecules_not_in_cell"] == 0 and r["counts"] == int(mol["count"].sum())
    s = r["samples"][0]
    assert s["mode"] == "squares" and s["cell_model"] == "xr"          # the Sample's only cell model labels them
    cells = SC.read_cells(tmp_path / "sq" / "toy-sc").set_index("barcode")
    for c, (cx, cy, k) in CENTRES.items():                               # a square holding cell molecules
        sqs = {f"{int(np.floor(x / 10))}_{int(np.floor(y / 10))}"
               for x, y in mol.loc[mol["cell_id"] == c, ["x", "y"]].to_numpy()}
        labs = {cells.loc[b, "label"] for b in sqs}
        assert (k in labs) if k is not None else True
    only_free = set(cells.index) - {b for b, cid in zip(keys, mol["cell_id"]) if cid != "UNASSIGNED"}
    assert all(pd.isna(cells.loc[b, "label"]) for b in only_free)       # no cell molecule: no label
    # segmentation-free Dataset (no cell_id column): 8 µm squares on their own, count-weighted; labelled by the
    # square-bin model's majority
    cat2 = toy("vhd", cell_ids=False)
    code, res = run_json("sc", "mex", str(cat2["dir"]), "-r", str(roi), "--cell-model", "sq", "--min-tx", "1",
                         "-o", str(tmp_path / "vhd"))
    assert code == 0, res
    assert any("no cell_id" in w for w in res["warnings"])
    mol2 = cat2["mol"]
    keys2 = (np.floor(mol2["x"] / 8).astype(int).astype(str) + "_" + np.floor(mol2["y"] / 8).astype(int).astype(str))
    want2 = _expected(mol2, keys2)
    X2, bc2, _ = SC.read_mex(tmp_path / "vhd" / "toy-sc")
    assert np.array_equal(X2.toarray(), want2.loc[bc2].to_numpy())
    assert res["result"]["counts"] == int(mol2["count"].sum())
    cells = SC.read_cells(tmp_path / "vhd" / "toy-sc")
    # each 8 µm pseudo-cell lies in one 20 µm square here unless it straddles a square edge
    sq = cat2["sq"]
    first = cells.iloc[0]
    hit = sq[(abs(sq["X"] - first["x"]) <= 10) & (abs(sq["Y"] - first["y"]) <= 10)]
    assert first["label"] in set(hit["topK"])
    assert res["result"]["n_labelled"] == len(cells)
    assert np.allclose(cells["x"], (mol2.assign(k=keys2, w=mol2["x"] * mol2["count"]).groupby("k")["w"].sum()
                                    / mol2.assign(k=keys2).groupby("k")["count"].sum()).loc[bc2], atol=1e-3)


def test_whole_strips_equal_one_export(toy, tmp_path, run_json):
    cat = toy()
    code, one = run_json("sc", "mex", str(cat["dir"]), "--whole", "--strip-um", "1000", "-l", "t12-f4", "--min-tx", "1",
                         "-o", str(tmp_path / "one"))
    assert code == 0, one
    code, many = run_json("sc", "mex", str(cat["dir"]), "--whole", "--strip-um", "3", "-l", "t12-f4", "--min-tx", "1",
                          "-o", str(tmp_path / "many"))
    assert code == 0, many
    n_strips = sum(1 for c in cat["calls"]
                   if "export-pmtiles" in c and c[c.index("--in") + 1].endswith("genes_all.pmtiles"))
    assert n_strips == 1 + 17                                            # 50 µm / 3 µm -> 17 strips
    a, b = tmp_path / "one" / "toy-sc", tmp_path / "many" / "toy-sc"
    Xa, bca, ga = SC.read_mex(a)
    Xb, bcb, gb = SC.read_mex(b)
    assert bca == bcb == ["c1", "c2", "c3", "c4", "c5"] and ga == gb and (Xa != Xb).nnz == 0
    ca, cb = SC.read_cells(a), SC.read_cells(b)
    assert np.allclose(ca[["x", "y"]], cb[["x", "y"]], atol=2e-3) and ca["label"].equals(cb["label"])
    assert pd.read_csv(a / SC.CELL_FACTORS_FILE, sep="\t").equals(pd.read_csv(b / SC.CELL_FACTORS_FILE, sep="\t"))
    mol = cat["mol"]
    assert many["result"]["counts"] == int(mol.loc[mol["cell_id"] != "UNASSIGNED", "count"].sum())
    assert many["result"]["molecules_not_in_cell"] == 15
    assert not any((tmp_path / "cache").rglob("genes_all.tsv"))       # strip exports deleted after use


def test_multi_sample_all_and_roi_needs_one_sample(toy, tmp_path, run_json):
    cat = toy("multi/toy-multi-a")
    import shutil
    shutil.copytree(cat["dir"], tmp_path / "multi" / "toy-multi-b")
    (tmp_path / "multi" / "multi-catalog.yaml").write_text(
        "id: toy-multi\nsamples:\n  a: toy-multi-a/catalog.yaml\n  b: toy-multi-b/catalog.yaml\n")
    code, res = run_json("sc", "mex", str(tmp_path / "multi"), "--whole", "--min-tx", "1", "-o", str(tmp_path / "m"))
    assert code == 0, res
    r = res["result"]
    assert [s["sample"] for s in r["samples"]] == ["a", "b"] and r["n_cells"] == 10
    assert (tmp_path / "m" / "a" / "matrix.mtx.gz").exists() and (tmp_path / "m" / "b" / "cells.tsv.gz").exists()
    assert len(pd.read_csv(tmp_path / "m" / "summary.tsv", sep="\t")) == 2
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    code, res = run_json("sc", "mex", str(tmp_path / "multi"), "-r", str(roi), "-o", str(tmp_path / "r"))
    assert code == 4 and "one Sample" in res["message"]
    code, res = run_json("sc", "mex", str(tmp_path / "multi"), "--samples", "b", "-r", str(roi), "--min-tx", "1",
                         "-o", str(tmp_path / "r"))
    assert code == 0 and [s["sample"] for s in res["result"]["samples"]] == ["b"]


def test_whole_remote_needs_flag_and_region_required(toy, tmp_path, run_json, monkeypatch):
    cat = toy()
    monkeypatch.setattr(SCM, "is_remote", lambda ref: True)
    code, res = run_json("sc", "mex", str(cat["dir"]), "--whole", "-o", str(tmp_path / "o"))
    assert code == 4 and "--allow-remote-whole" in res["message"]
    assert not any("export-pmtiles" in c for c in cat["calls"])
    code, res = run_json("sc", "mex", str(cat["dir"]), "-o", str(tmp_path / "o"))
    assert code == 4 and "--whole" in res["message"]


def test_subsampled_zoom_warns_and_is_not_for_de(toy, tmp_path, run_json):
    cat = toy()
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    code, res = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "--zoom", "15", "--min-tx", "1",
                         "-o", str(tmp_path / "z"))
    assert code == 0, res
    r = res["result"]
    assert r["subsampled"] is True and r["for_per_cell_de"] is False and "not for per-cell DE" in r["warning"]
    assert any("subsample" in w for w in res["warnings"])
    assert any("--zoom" in c and c[c.index("--zoom") + 1] == "15" for c in cat["calls"])
    d = tmp_path / "z" / "toy-sc"
    meta = SC.mex_meta(d)
    assert meta["export_zoom"] == 15 and meta["max_zoom"] == 18 and meta["subsampled"] is True
    prov = json.loads((d / SC.PROVENANCE).read_text())
    assert "not for per-cell DE" in prov["notes"]["warning"]
    with pytest.raises(UserFixableError, match="per-cell DE"):
        SC.require_full_resolution(d)


def test_matrix_check_mismatch_exits_5(toy, tmp_path, run_json, monkeypatch):
    cat = toy()
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    real = SC.read_mtx
    monkeypatch.setattr(SC, "read_mtx", lambda p: real(p) * 2)          # a corrupted write
    code, res = run_json("sc", "mex", str(cat["dir"]), "-r", str(roi), "--min-tx", "1", "-o", str(tmp_path / "x"))
    assert code == 5 and "matrix.mtx.gz" in res["message"]


def test_dry_run_lists_exports(toy, tmp_path, run_json):
    cat = toy()
    roi = _roi(tmp_path / "box.geojson", 0, 0, 100, 50)
    code, res = run_json("--dry-run", "sc", "mex", str(cat["dir"]), "-r", str(roi), "-o", str(tmp_path / "d"))
    assert code == 0 and res["result"]["dry_run"] is True
    assert any("export-pmtiles" in c for c in cat["calls"])
    assert not (tmp_path / "d" / "toy-sc").exists()
