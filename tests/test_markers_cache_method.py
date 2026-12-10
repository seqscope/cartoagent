"""`cartoagent markers --roi`: a cached pseudobulk is reused only when it was made by the method this run would use.

The pseudobulk of an ROI is summed by punkst itself (`punkst tiles2rois`, punkst v0.1.6, a decode Layer on the
pmtiles Route) or from the molecule table. The two count different molecules for an ROI with a hole (the molecule
table reads the outer outline only), so a cache made by the other method, or by a version that did not record its
method (before 2026-12-03), is made again. The method goes into the Record (params.method).

Offline: the synthetic Catalogs of test_dataset and the fake molecule table of test_cmd_tables; punkst's sums and
de-chisq are stood in for."""

import json
from pathlib import Path

import pandas as pd
import pytest

from cartoagent import layers as laymod, molecules as M, roi as roimod, summaries as S
from cartoagent.commands import markers as MK
from test_cmd_tables import ROWS, _fake_load_molecules
from test_dataset import env, store  # noqa: F401  (fixtures)

SQUARE = [[0, 0], [50, 0], [50, 50], [0, 50], [0, 0]]
HOLE = [[20, 20], [30, 20], [30, 30], [20, 30], [20, 20]]


@pytest.fixture
def setup(store, monkeypatch, tmp_path):
    """toy-single, its t12-f3 Layer, ROI r1 (a square) and r1h (the same square with a hole), and counters of the
    molecule-table reads and punkst's sums. state['punkst'] says whether punkst can sum the ROI itself."""
    from cartoagent.dataset import open_dataset
    state = {"punkst": False, "table": 0, "sums": 0}

    def load(ds, rois=None, layers=None, **kw):
        state["table"] += 1
        return _fake_load_molecules(ds, rois=rois, layers=layers, **kw)

    def unavailable(ds, layers, regs, route):
        return None if state["punkst"] else "the fixture's molecule table stands in"

    def sums(ds, layer, regs, hard=False, refresh=False):
        state["sums"] += 1
        tab = pd.DataFrame({"gene": ["NPHS1", "UMOD"], "0": [2.5, 0.0], "1": [0.0, 1.5], "2": [0.0, 0.0]})
        fac = pd.DataFrame({"roi": [regs[0].name], "model": [layer.id], "K": [0], "hard_count": [2.0],
                            "soft_mass": [4.0], "p1_mass": [2.0], "total_count": [5.0], "unassigned_count": [1.0]})
        one = S._rs.Sums([regs[0].name], {regs[0].name: {"NPHS1": 3.0, "UMOD": 2.0}}, fac,
                         pd.DataFrame(columns=S._rs.GENE_FACTOR_COLS), "tiles2rois", {})
        return {regs[0].name: tab}, one

    monkeypatch.setattr(M, "load_molecules", load)
    monkeypatch.setattr(S, "roi_sums_unavailable", unavailable)
    monkeypatch.setattr(S, "pseudobulk_tiles2rois", sums)
    monkeypatch.setitem(ROWS, "r1h", ROWS["r1"])
    ds = open_dataset("toy-single")
    files = {}
    for name, rings in (("r1", [SQUARE]), ("r1h", [SQUARE, HOLE])):
        f = tmp_path / f"{name}.geojson"
        f.write_text(json.dumps({"type": "Feature", "properties": {"name": name},
                                 "geometry": {"type": "Polygon", "coordinates": rings}}))
        files[name] = f
    return {"ds": ds, "ly": laymod.resolve(ds, "t12-f3"), "state": state, "files": files}


def _meta(pb):
    return json.loads(Path(pb.attrs["cache"]).with_suffix(".json").read_text())


def test_a_cache_is_reused_only_by_the_same_method(setup):
    ds, ly, st = setup["ds"], setup["ly"], setup["state"]
    roi = roimod.load_roi(setup["files"]["r1"])
    first = MK.pseudobulk(ds, ly, roi)
    assert first.attrs["method"] == MK.MOLECULES and _meta(first)["method"] == MK.MOLECULES and st["table"] == 1
    again = MK.pseudobulk(ds, ly, roi)
    assert st["table"] == 1 and again.attrs["method"] == MK.MOLECULES, "the same method: the cache is read"
    # punkst can now sum the ROI itself: the molecule-table cache is not reused
    st["punkst"] = True
    pb = MK.pseudobulk(ds, ly, roi)
    assert st["sums"] == 1 and pb.attrs["method"] == S.TILES2ROIS and _meta(pb)["method"] == S.TILES2ROIS
    assert pb.loc["NPHS1", 0] == 2.5 and pb.attrs["n_molecules"] == 5
    MK.pseudobulk(ds, ly, roi)
    assert st["sums"] == 1, "the same method: the cache is read"
    # and back: the punkst cache is not reused for the molecule table
    st["punkst"] = False
    pb = MK.pseudobulk(ds, ly, roi)
    assert st["table"] == 2 and pb.attrs["method"] == MK.MOLECULES


def test_a_cache_without_a_method_is_made_again(setup):
    ds, ly, st = setup["ds"], setup["ly"], setup["state"]
    roi = roimod.load_roi(setup["files"]["r1"])
    pb = MK.pseudobulk(ds, ly, roi)
    meta_path = Path(pb.attrs["cache"]).with_suffix(".json")
    old = _meta(pb)
    old.pop("method")                                   # as written before 2026-12-03
    meta_path.write_text(json.dumps(old) + "\n")
    st["punkst"] = True                                 # the old cache was a molecule table; punkst sums now
    pb = MK.pseudobulk(ds, ly, roi)
    assert st["sums"] == 1 and pb.attrs["method"] == S.TILES2ROIS
    meta_path.write_text(json.dumps({k: v for k, v in _meta(pb).items() if k != "method"}) + "\n")
    st["punkst"] = False
    MK.pseudobulk(ds, ly, roi)
    assert st["table"] == 2, "no method recorded: made again, also when this run reads the molecule table"


def test_the_record_has_the_method_and_a_hole_is_named(setup, run_json, monkeypatch, tmp_path):
    st = setup["state"]

    def dechisq(inputs, out_tsv, **kw):
        Path(out_tsv).write_text("")                    # no row passed the cutoffs
        return {"main": Path(out_tsv)}
    monkeypatch.setattr(MK, "run_dechisq", dechisq)
    for name, punkst, want in (("r1", True, S.TILES2ROIS), ("r1h", False, MK.MOLECULES)):
        st["punkst"] = punkst
        out = tmp_path / f"mk-{name}"
        code, p = run_json("markers", "-d", "toy-single", "-l", "t12-f3", "--roi", str(setup["files"][name]),
                           "-o", str(out))
        assert code == 0, p
        prov = json.loads(Path(f"{out}.markers.provenance.json").read_text())
        assert prov["params"]["method"] == want
        holes = [w for w in map(str, p["warnings"]) if "this pseudobulk comes from the molecule table" in w]
        if name == "r1h":
            assert len(holes) == 1 and "r1h" in holes[0] and "inside the hole are counted too" in holes[0]
            assert "hole" in prov["notes"]
        else:
            assert not holes and "hole" not in prov["notes"]


def test_a_whole_sample_cache_without_a_method_is_kept(setup, monkeypatch):
    """The whole Sample (and a Route other than pmtiles, a Layer other than decode) was always summed from the
    molecule table, so a cache made before 2026-12-03 there is not made again."""
    ds, ly, st = setup["ds"], setup["ly"], setup["state"]
    from test_cmd_tables import ROWS as rows
    monkeypatch.setitem(rows, "all", rows["r1"])
    pb = MK.pseudobulk(ds, ly, None)
    assert st["table"] == 1 and pb.attrs["method"] == MK.MOLECULES
    meta_path = Path(pb.attrs["cache"]).with_suffix(".json")
    meta_path.write_text(json.dumps({k: v for k, v in _meta(pb).items() if k != "method"}) + "\n")
    again = MK.pseudobulk(ds, ly, None)
    assert st["table"] == 1, "a whole-Sample cache with no method recorded is read"
    assert again.attrs["method"] == MK.MOLECULES and again.attrs["cache"] == pb.attrs["cache"]
    reg = M.regions(None)[0]
    roi_reg = M.regions([roimod.load_roi(setup["files"]["r1"])])[0]
    assert MK.cached_method({}, ly, reg, "pmtiles") == MK.MOLECULES
    assert MK.cached_method({}, ly, roi_reg, "fic") == MK.MOLECULES
    assert MK.cached_method({}, ly, roi_reg, "pmtiles") is None, "an ROI punkst may have summed: unknown"
    assert MK.cached_method({"method": S.TILES2ROIS}, ly, reg, "pmtiles") == S.TILES2ROIS


def test_compare_names_the_hole_in_the_record(setup, run_json, monkeypatch, tmp_path):
    """markers --compare: the hole warning of an ROI summed from the molecule table is in the Record's notes, by
    the label of its side; the ROI without a hole has none. The warning of `load_rois` no longer says that punkst
    fills a hole."""
    st = setup["state"]

    def dechisq(inputs, out_tsv, **kw):
        Path(out_tsv).write_text("")
        return {"main": Path(out_tsv)}
    monkeypatch.setattr(MK, "run_dechisq", dechisq)
    st["punkst"] = False
    out = tmp_path / "mk-compare"
    code, p = run_json("markers", "-d", "toy-single", "-l", "t12-f3", "--compare", "--roi",
                       str(setup["files"]["r1h"]), "--roi", str(setup["files"]["r1"]), "-o", str(out))
    assert code == 0, p
    prov = json.loads(Path(f"{out}.markers.provenance.json").read_text())
    assert set(prov["notes"]["hole"]) == {"r1h"} and "inside the hole are counted too" in prov["notes"]["hole"]["r1h"]
    warnings = list(map(str, p["warnings"]))
    assert not [w for w in warnings if "punkst fills" in w]
    assert [w for w in warnings if "r1h has a hole. The copies given to punkst export-pmtiles" in w]
