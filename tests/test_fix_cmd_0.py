"""Regression tests for review fixes in `plot markers`, plot's Alias lookup and `sankey`/`pseudobulk --pool`.

Offline: synthetic markers / pseudobulk tables (from test_cmd_plot) and the toy-single Catalog with a fake
molecule table (from test_cmd_tables), where ROI r1b repeats molecules of r1 (an overlapping ROI)."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import dataset as D
from cartoagent.commands import plot as C, sankey as SK
from test_cmd_plot import _tsv, markers_df, pseudobulk_df
from test_cmd_tables import ROWS, _read, fake  # noqa: F401  (fixture)
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)


# ---------------------------------------------------------------- plot markers: published tables

def published_df():
    """A `markers` published-mode table: fold changes but no per-factor counts."""
    return markers_df().assign(count=np.nan, frac_in_K=np.nan)


def test_markers_published_table_falls_back_to_heatmap(tmp_path, run_json):
    tsv = _tsv(published_df(), tmp_path / "pub.markers.tsv")
    code, res = run_json("plot", "markers", str(tsv), "-k", "0,1", "-n", "3")
    assert code == 0, res
    r = res["result"]
    assert r["style"] == "heatmap" and "heatmap" in r["style_note"] and r["unsized_cells"] == 6
    prov = json.loads((tmp_path / "pub.markers.plot.provenance.json").read_text())
    assert "heatmap" in json.dumps(prov)
    # --pseudobulk supplies the counts: dots again, all cells sized
    pb = _tsv(pseudobulk_df(), tmp_path / "pub.pseudobulk.tsv")
    code, res = run_json("plot", "markers", str(tsv), "-k", "0,1", "-n", "3", "--pseudobulk", str(pb),
                         "-o", str(tmp_path / "pb"))
    assert code == 0, res
    assert res["result"]["style"] == "dot" and res["result"]["style_note"] is None


def test_markers_partly_unsized_warns(tmp_path, run_json):
    df = markers_df()
    df.loc[0, "count"] = np.nan
    tsv = _tsv(df, tmp_path / "part.markers.tsv")
    code, res = run_json("plot", "markers", str(tsv), "-k", "0,1", "-n", "3")
    assert code == 0, res
    assert res["result"]["style"] == "dot" and res["result"]["unsized_cells"] == 1
    assert "no dot" in res["result"]["style_note"]


# ---------------------------------------------------------------- plot markers: compare tables

def test_markers_compare_refuses_pseudobulk(tmp_path, run_json):
    df = markers_df().assign(label_a="A", label_b="B", low_n=False, direction="A")
    tsv = _tsv(df, tmp_path / "cmp.markers.tsv")
    pb = _tsv(pseudobulk_df(), tmp_path / "cmp.A.pseudobulk.tsv")
    code, res = run_json("plot", "markers", str(tsv), "--pseudobulk", str(pb))
    assert code == 4 and "compare" in res["message"]
    code, res = run_json("plot", "markers", str(tsv))
    assert code == 0 and res["result"]["compare"]


# ---------------------------------------------------------------- plot markers: one statistic

def test_marker_matrix_fill_is_dechisq_odds_ratio():
    pb = pseudobulk_df()
    m = pb.set_index("gene").astype(float)
    m.columns = [int(c) for c in m.columns]
    tot, kt, gt = m.to_numpy().sum(), m.sum(axis=0), m.sum(axis=1)

    def odds_ratio(g, k):     # punkst de-chisq 1-vs-rest FoldChange, pseudocount 0.5
        a = m.loc[g, k]
        b, c = kt[k] - a, gt[g] - a
        d = tot - a - b - c
        return ((a + .5) * (d + .5)) / ((b + .5) * (c + .5))

    df = markers_df()
    # the table's own cell for (G0, 0) carries the odds ratio of the same pseudobulk ...
    df.loc[(df.gene == "G0") & (df.K == 0), "fold_change"] = odds_ratio("G0", 0)
    _, _, fc, _, _ = C.marker_matrix(df, [0, 1], 3, pb)
    # ... and filled cells use the same statistic (not the rate ratio), so colours compare across cells
    assert fc.loc["G0", 0] == pytest.approx(np.log2(odds_ratio("G0", 0)))
    assert fc.loc["G6", 0] == pytest.approx(np.log2(odds_ratio("G6", 0)))
    assert fc.loc["G0", 1] == pytest.approx(np.log2(odds_ratio("G0", 1)))
    a = m.loc["G0", 1]
    rate_ratio = ((a + .5) / (kt[1] + .5)) / ((gt["G0"] - a + .5) / (tot - kt[1] + .5))
    assert fc.loc["G0", 1] != pytest.approx(np.log2(rate_ratio))


# ---------------------------------------------------------------- plot: Alias without -o

def test_palette_locates_runbook_from_input(checkout, tmp_path, monkeypatch):
    rb = checkout.parent / "ws" / "personal" / "rev"
    (rb / "results").mkdir(parents=True)
    (rb / "runbook.yaml").write_text("name: rev\ndatasets:\n  kid: some-dataset-id\n")
    table = rb / "results" / "box.markers.tsv"
    table.write_text("x\n")
    seen = {}

    def fake_open(ref, sample=None, runbook=None, out=None):
        aliases, name, _ = D.runbook_aliases(runbook=runbook, out=out)
        seen.update(out=out, aliases=aliases, name=name)
        return SimpleNamespace(name=aliases.get(ref, ref))

    monkeypatch.setattr(D, "open_dataset", fake_open)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    args = SimpleNamespace(colors=[], dataset="kid", out=None, inputs=[str(table)], runbook=None, sample=None)
    ds = C.Palette(args).dataset()
    assert seen["out"] == str(table) and seen["name"] == "rev" and ds.name == "some-dataset-id"
    # an explicit -o still wins
    seen.clear()
    args = SimpleNamespace(colors=[], dataset="kid", out=str(tmp_path / "x"), inputs=[str(table)], runbook=None,
                           sample=None)
    C.Palette(args).dataset()
    assert seen["out"] == str(tmp_path / "x") and seen["aliases"] == {}


# ---------------------------------------------------------------- --pool: overlapping ROIs

def test_pool_rois_counts_each_molecule_once():
    base = pd.DataFrame({"x": [1.0, 2.0, 2.0, 3.0], "y": [0.0, 0.0, 0.0, 0.0], "gene": ["A", "B", "B", "C"],
                         "count": [1, 1, 1, 1]})
    df = pd.concat([base.assign(roi="glom"), base.iloc[1:].assign(roi="pad"),
                    pd.DataFrame({"x": [9.0], "y": [9.0], "gene": ["A"], "count": [1], "roi": ["pad"]})],
                   ignore_index=True)
    df["roi"] = df["roi"].astype("category")
    df.attrs["layers"] = ["t"]
    out, ndup = SK.pool_rois(df, "both")
    assert ndup == 3 and len(out) == 5                     # glom's 4 (incl. a repeat within glom) + pad's new one
    assert set(out["roi"]) == {"both"} and out.attrs["layers"] == ["t"]
    assert (out[["x", "gene"]].value_counts()[(2.0, "B")]) == 2   # the within-ROI repeat is kept
    single, n0 = SK.pool_rois(base.assign(roi="glom"), "p")
    assert n0 == 0 and len(single) == 4


def _overlap_roi(tmp_path, monkeypatch):
    monkeypatch.setitem(ROWS, "r1b", ROWS["r1"][:2])         # r1b holds two of r1's molecules
    roi = tmp_path / "overlap.geojson"
    feats = [{"type": "Feature", "properties": {"name": n},
              "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [w, 0], [w, 50], [0, 50], [0, 0]]]}}
             for n, w in (("r1", 50), ("r1b", 25))]
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return str(roi)


def test_pseudobulk_pool_overlap(run_json, fake, tmp_path, monkeypatch):
    roi = _overlap_roi(tmp_path, monkeypatch)
    out = fake["out"] / "pool"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", roi, "-l", "t12-f3", "--pool", "-o", str(out))
    assert code == 0, p
    pooled = _read(f"{out}.pseudobulk.tsv").set_index("gene")
    # r1 alone (see test_cmd_tables): NPHS1 2.8 0.2 0, UMOD 0 0.6 0.4; r1b adds nothing new
    assert pooled.loc["NPHS1"].tolist() == pytest.approx([2.8, 0.2, 0.0])
    assert pooled.loc["UMOD"].tolist() == pytest.approx([0.0, 0.6, 0.4])
    prov = json.loads(next(fake["out"].glob("pool*provenance.json")).read_text())
    assert prov["params"]["pool_duplicates_dropped"] == 2


def test_sankey_pool_overlap(run_json, fake, tmp_path, monkeypatch):
    roi = _overlap_roi(tmp_path, monkeypatch)
    code, p = run_json("sankey", "-d", "toy-single", "-r", roi, "-l", "t12-f3,seg-cell", "--pool", "both",
                       "--no-html", "-o", str(fake["out"] / "sk"))
    assert code == 0, p
    (r,) = p["result"]["rois"]
    assert r["roi"] == "both" and r["n_molecules"] == 4 and r["total"] == pytest.approx(5.0)
