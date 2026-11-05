"""`cartoagent plot de`: the layer of a DE table on a Dataset with several models (from the table's
provenance or columns, else exit 3 with the layer ids), and volcano facet counts kept out of the data area."""

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
from test_cmd_plot import NAMES, de_df  # noqa: E402
from test_dataset import make_single  # noqa: E402

from cartoagent import plotting as P  # noqa: E402
from cartoagent.commands import plot as C  # noqa: E402


def _two_model_catalog(folder):
    """make_single's Catalog plus a second LDA model t12-f3b: Dataset.model is None."""
    f = make_single(folder)
    cat = yaml.safe_load((f / "catalog.yaml").read_text())
    e = copy.deepcopy(cat["assets"]["factors"][0])
    e["id"] = e["model_id"] = "t12-f3b"
    e["decode_id"] = "t12-f3b-pixel"
    cat["assets"]["factors"].append(e)
    (f / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    return f / "catalog.yaml"


def _tidy(tmp_path, name="x.igan_vs_healthy.tidy.tsv", **cols):
    df = de_df()
    for c, v in cols.items():
        df[c] = v
    path = tmp_path / name
    df.to_csv(path, sep="\t", index=False)
    return path


def _de_prov(tmp_path, prefix, layer, outputs):
    path = tmp_path / f"{prefix}.de.provenance.json"
    path.write_text(json.dumps({"inputs": {"dataset": "toy-single", "layer": layer},
                                "outputs": [str(tmp_path / o) for o in outputs], "params": {}}))
    return path


def test_de_several_models_no_layer_asks(tmp_path, run_json, checkout):
    cat = _two_model_catalog(tmp_path / "cat")
    tsv = _tidy(tmp_path)
    code, res = run_json("plot", "de", str(tsv), "-d", str(cat), "-o", str(tmp_path / "p"))
    assert code == 3, res
    assert res["choices"] == ["t12-f3", "seg", "seg-cell", "t12-f3b"]
    code, res = run_json("plot", "de", str(tsv), "-d", str(cat), "-l", "t12-f3b", "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert res["result"]["layer"] == "t12-f3b" and res["result"]["layer_source"] == "--layer"


def test_de_layer_from_provenance(tmp_path, run_json, checkout):
    cat = _two_model_catalog(tmp_path / "cat")
    tsv = _tidy(tmp_path)
    prov = _de_prov(tmp_path, "x", "t12-f3b", ["x.igan_vs_healthy.tsv", "x.igan_vs_healthy.tidy.tsv"])
    code, res = run_json("plot", "de", str(tsv), "-d", str(cat), "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert res["result"]["layer"] == "t12-f3b" and res["result"]["layer_source"] == str(prov)
    assert res["result"]["color_sources"]["t12-f3b"].startswith("dataset ")


def test_de_provenance_of_other_outputs_ignored(tmp_path):
    tsv = _tidy(tmp_path)
    _de_prov(tmp_path, "x", "t12-f3b", ["x.other_vs_thing.tidy.tsv"])
    assert C._de_provenance_layer(tsv) == (None, None)
    (tmp_path / "x.de.provenance.json").unlink()
    _de_prov(tmp_path, "x", "t12-f3", [])     # no outputs listed: trusted
    assert C._de_provenance_layer(tsv)[0] == "t12-f3"


def test_de_layer_from_column_and_conflicts(tmp_path, run_json, checkout):
    cat = _two_model_catalog(tmp_path / "cat")
    tsv = _tidy(tmp_path, layer="t12-f3")
    code, res = run_json("plot", "de", str(tsv), "-d", str(cat), "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert res["result"]["layer"] == "t12-f3" and res["result"]["layer_source"] == "table column 'layer'"
    # two inputs from different layers (provenance): ask which one names the factors
    a = _tidy(tmp_path, name="a.igan_vs_healthy.tidy.tsv")
    b = _tidy(tmp_path, name="b.igan_vs_healthy.tidy.tsv")
    _de_prov(tmp_path, "a", "t12-f3", [a.name])
    _de_prov(tmp_path, "b", "t12-f3b", [b.name])
    code, res = run_json("plot", "de", str(a), str(b), "-d", str(cat), "-o", str(tmp_path / "q"))
    assert code == 3 and res["choices"] == ["t12-f3", "t12-f3b"]


def test_de_without_dataset_keeps_generated_palette(tmp_path, run_json):
    tsv = _tidy(tmp_path)
    code, res = run_json("plot", "de", str(tsv), "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert res["result"]["layer"] is None and res["result"]["color_sources"] == {"de": "generated"}


# ---------------------------------------------------------------- volcano counts


def _volcano_fig(monkeypatch, label_mode="K", names=None, panel_mm=38.0):
    figs = []
    monkeypatch.setattr(C, "_finish", lambda fig, *a, **k: figs.append(fig))
    P.style(P.FONT_SIZE)
    d = de_df()
    if names:
        d["name"] = d["K"].map(names)
    sig = C.de_significant(d)
    t = P.colmod.make_table([0, 1, 2], ["#e41a1c", "#377eb8", "#4daf4a"])
    t["name"] = [d.loc[d.K == k, "name"].iloc[0] for k in (0, 1, 2)]
    args = SimpleNamespace(ncol=None, panel_mm=panel_mm, ymax=None, label_top=8, label_mode=label_mode,
                           title=None, fdr=0.05, keep_low_n=False, inputs=["x.tidy.tsv"], dpi=100)
    C._volcano(d, sig, [0, 1, 2], t, "healthy", "igan", [], args, "unused", {"contrast": "igan_vs_healthy"}, {})
    return figs[0]


def _overlap(a, b):
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1


@pytest.mark.parametrize("label_mode,names", [("K", None),
                                              ("K:name", {k: f"{v} with a rather long name" for k, v in
                                                          NAMES.items()})])
def test_volcano_counts_outside_data_area(monkeypatch, label_mode, names):
    fig = _volcano_fig(monkeypatch, label_mode, names)
    r = P.renderer(fig)
    facets = [ax for ax in fig.axes if ax.get_title(loc="left")]
    assert len(facets) == 3
    for ax in facets:
        frame = ax.get_window_extent(r)
        cnt = [t for t in ax.texts if t.get_gid() == "de-count"]
        genes = [t for t in ax.texts if t.get_gid() != "de-count"]
        assert len(cnt) == 2 and genes
        assert {t.get_text().split("=")[0] for t in cnt} == {"n"}
        title = ax._left_title.get_window_extent(r)
        cbb = [t.get_window_extent(r) for t in cnt]
        for bb in cbb:
            assert bb.y0 >= frame.y1 - 0.5, "count text inside the data area"
            assert not _overlap(bb, title), "count text overlaps the facet title"
            assert bb.x1 <= frame.x1 + 0.5
        assert not _overlap(cbb[0], cbb[1])
        for g in genes:   # gene labels stay in the frame, clear of the counts
            gb = g.get_window_extent(r)
            assert gb.y1 <= frame.y1 + 0.5
            assert not any(_overlap(gb, bb) for bb in cbb)
    P.plt.close(fig)


def test_volcano_count_layout_two_lines_for_long_titles():
    P.style(P.FONT_SIZE)
    assert not C.volcano_count_layout(["3"], [(12, 30)], 38.0, 6)
    assert C.volcano_count_layout(["3:" + "x" * 60], [(12, 30)], 38.0, 6)
