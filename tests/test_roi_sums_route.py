"""When cartoagent lets punkst sum an ROI itself (summaries.roi_sums_unavailable, crosstab_punkst_unavailable):
decode Layers, ROIs with an outline, the pmtiles Route and a punkst v0.1.6; everything else is summed from the
molecule table. And the composition punkst's sums give (cartoagent-lite's composition_from_sums through
summaries), from made-up tiles2rois files of lite's tests. No network, no punkst."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from cartoagent import summaries as S

FIX = Path(__file__).resolve().parent.parent / "lite" / "tests" / "fixtures" / "punkst016"


def _layer(kind="decode", lid="m"):
    return SimpleNamespace(kind=kind, id=lid, decode_id=f"{lid}-pixel", n_labels=4, hard=False, names={1: "one"},
                           colors=None)


def _reg(roi=True):
    return SimpleNamespace(roi=object() if roi else None, name="r")


def test_route(monkeypatch):
    monkeypatch.setattr(S.tools, "find_binary", lambda tool: "/x/punkst")
    monkeypatch.setattr(S._pr, "has_v016", lambda binary, sub: True)
    assert S.roi_sums_unavailable(None, [_layer()], [_reg()], "pmtiles") is None
    assert "fic" in S.roi_sums_unavailable(None, [_layer()], [_reg()], "fic")
    assert "whole Sample" in S.roi_sums_unavailable(None, [_layer()], [_reg(roi=False)], "pmtiles")
    assert "molecule table" in S.roi_sums_unavailable(None, [_layer("cell", "c-cell")], [_reg()], "pmtiles")
    assert S.crosstab_punkst_unavailable(None, _layer(lid="a"), _layer(lid="b"), [_reg()], "pmtiles") is None
    # a punkst v0.1.5 has tiles2rois but cannot sum by factor: the molecule table is read
    monkeypatch.setattr(S._pr, "has_v016", lambda binary, sub: False)
    assert "v0.1.6" in S.roi_sums_unavailable(None, [_layer()], [_reg()], "pmtiles")
    monkeypatch.setattr(S._pr, "has_v016", lambda binary, sub: sub == "tiles2rois")
    assert "prob-dot-paired" in S.crosstab_punkst_unavailable(None, _layer(lid="a"), _layer(lid="b"), [_reg()],
                                                              "pmtiles")
    monkeypatch.setattr(S.tools, "find_binary", lambda tool: None)
    assert "v0.1.6" in S.roi_sums_unavailable(None, [_layer()], [_reg()], "pmtiles")


def test_composition_of_punkst_sums():
    sums = S._rs.read(FIX / "t2r", {"toyR-pixel": "m"})
    comp = S._comp.composition_from_sums(sums, [S._LiteLayer(_layer())], identity={"sample": "s", "dataset": "d"})
    assert list(comp.columns) == S.COMPOSITION_COLS + ["total_count", "labeled_mass", "sample", "dataset"]
    p = comp[comp.roi == "patch"].set_index("K")
    assert np.isclose(p.loc[1, "mass"], 8.5) and p.loc[1, "n_molecules"] == 9 and p.loc[1, "name"] == "one"
    assert np.isclose(p["fraction"].sum(), 1.0) and (p["total_count"] == 17).all()
    assert set(comp["roi"]) == {"patch", "left"}, "an ROI without molecules has no rows"
    t = sums.gene_table("patch", "m", "hard_count", 4).set_index("gene")
    assert list(t.loc["GA"]) == [0, 7, 0, 3]


def test_crosstab_of_punkst_joint():
    cross, cov = S._xt.read_prob_dot(FIX / "pd")
    la, lb = _layer(lid="a"), _layer(lid="b")
    ct, _ = S._xt.crosstab_from_prob_dot({"r": (cross, cov)}, S._LiteLayer(la), S._LiteLayer(lb),
                                         identity={"sample": "s", "dataset": "d"})
    assert list(ct.columns)[:14] == S.CROSSTAB_COLS and "log2fc" in ct.columns and "log2or" not in ct.columns
    m = ct.set_index(["K_a", "K_b"])
    assert m.loc[(1, 1), "log10p"] == 4.0 and m.loc[(1, 1), "log2fc"] == 3.0 and (ct["total"] == 16).all()
    # a crosstab table written before 2026-12-03 names the same column log2or
    old = S.old_crosstab_columns(ct.rename(columns={"log2fc": "log2or"}))
    assert list(old.columns) == list(ct.columns) and old["log2fc"].equals(ct["log2fc"])


def test_plot_crosstab_reads_an_older_table(tmp_path):
    """`plot crosstab` reads a table written before 2026-12-03 (column log2or) with that column as log2fc, so an old
    and a new table read together have one column."""
    from cartoagent.commands import plot as PL
    cross, cov = S._xt.read_prob_dot(FIX / "pd")
    ct, _ = S._xt.crosstab_from_prob_dot({"r": (cross, cov)}, S._LiteLayer(_layer(lid="a")),
                                         S._LiteLayer(_layer(lid="b")), identity={"sample": "s", "dataset": "d"})
    new, old = tmp_path / "new.crosstab.tsv", tmp_path / "old.crosstab.tsv"
    ct.to_csv(new, sep="\t", index=False)
    ct.rename(columns={"log2fc": "log2or"}).to_csv(old, sep="\t", index=False)
    both = PL._read([str(old), str(new)], "crosstab")
    assert "log2or" not in both.columns and both["log2fc"].notna().sum() == 2 * ct["log2fc"].notna().sum()
    pooled = S.pool_crosstab([ct.rename(columns={"log2fc": "log2or"})])
    assert "log2or" not in pooled.columns
