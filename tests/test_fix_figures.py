"""Figure-command fixes after the review of six agent runs: `crosstab -a/-b`, `crosstab --pool` and its agreement
numbers, `plot crosstab --titles` and wrapped names, `plot panel` with images that carry a scale bar and repeated
`--titles`, the wrapped `plot composition` title, the Sankey's 'draft names' note and the warning about stored
names in a table.

Offline: the toy-single Catalog with a fake molecule table (test_cmd_tables) and synthetic tables and images
(test_cmd_plot)."""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import nb, stats
from cartoagent.commands import composition as CO, plot as C, sankey as SK
from test_cmd_plot import _tsv, composition_df, crosstab_df
from test_cmd_tables import _read, fake  # noqa: F401  (fixture)
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)


# ---------------------------------------------------------------- crosstab: -a / -b, --pool, agreement

def test_crosstab_short_options_from_a_notebook_step(run_json, fake):
    words = nb._option_args({"a": "t12-f3", "b": "seg-cell"})
    assert words == ["-a", "t12-f3", "-b", "seg-cell"]
    code, p = run_json("crosstab", "-d", "toy-single", "-r", fake["roi"], *words, "--no-pvalue",
                       "-o", str(fake["out"] / "s"))
    assert code == 0, p
    assert (p["result"]["a"], p["result"]["b"]) == ("t12-f3", "seg-cell")


def test_crosstab_pool_equals_sum_of_roi_tables(run_json, fake):
    base = ["crosstab", "-d", "toy-single", "-r", fake["roi"], "-a", "t12-f3", "-b", "seg-cell", "--no-pvalue"]
    code, p = run_json(*base, "-o", str(fake["out"] / "each"))
    assert code == 0, p
    code, q = run_json(*base, "--pool", "both", "-o", str(fake["out"] / "pool"))
    assert code == 0, q
    each = _read(f"{fake['out'] / 'each'}.crosstab.tsv")
    pool = _read(f"{fake['out'] / 'pool'}.crosstab.tsv")
    assert set(each["roi"]) == {"r1", "r2"} and set(pool["roi"]) == {"both"}
    want = each.groupby(["K_a", "K_b"])["joint"].sum()
    got = pool.set_index(["K_a", "K_b"])["joint"]
    assert got.reindex(want.index, fill_value=0.0).to_numpy() == pytest.approx(want.to_numpy())
    assert got.sum() == pytest.approx(want.sum())
    # expected and the shares are those of the pooled table, not sums of the per-ROI ones
    rs, cs, tot = got.groupby("K_a").sum(), got.groupby("K_b").sum(), got.sum()
    r = pool.set_index(["K_a", "K_b"])
    assert r.at[(0, 0), "expected"] == pytest.approx(rs[0] * cs[0] / tot)
    assert r.at[(0, 0), "frac_of_a"] == pytest.approx(got[(0, 0)] / rs[0])
    assert q["result"]["pool"] == "both" and q["result"]["pooled_rois"] == ["r1", "r2"]
    prov = json.loads((fake["out"] / "pool.crosstab.provenance.json").read_text())
    assert prov["params"]["pool"] == "both" and prov["params"]["pool_duplicates_dropped"] == 0
    (s,) = q["result"]["summary"]
    assert s["roi"] == "both" and 0 < s["nmi"] <= 1 and s["ari"] is not None
    code, e = run_json(*base, "--pool", "x", "--samples", "a,b", "--pool-samples", "y", "-o", str(fake["out"] / "e"))
    assert code == 4 and "--pool" in e["message"]


def test_table_agreement():
    same = stats.table_agreement([[5, 0, 0], [0, 7, 0], [0, 0, 3]])
    assert same["nmi"] == pytest.approx(1.0) and same["ari"] == pytest.approx(1.0) and same["n"] == 15
    indep = stats.table_agreement(np.outer([10, 20, 30], [5, 15]))
    assert indep["nmi"] == pytest.approx(0.0, abs=1e-12) and abs(indep["ari"]) < 0.01
    # against the usual definitions on a small table of hard labels
    t = np.array([[3, 1], [1, 3], [0, 2]], float)
    a = np.repeat([0, 0, 1, 1, 2], [3, 1, 1, 3, 2])
    b = np.repeat([0, 1, 0, 1, 1], [3, 1, 1, 3, 2])
    from cartoagent.modelqc import adjusted_rand
    got = stats.table_agreement(t)
    assert got["ari"] == pytest.approx(adjusted_rand(a, b))
    p = t / t.sum()
    pa, pb = p.sum(1), p.sum(0)
    mi = sum(p[i, j] * math.log(p[i, j] / (pa[i] * pb[j])) for i in range(3) for j in range(2) if p[i, j] > 0)
    h = lambda q: -sum(x * math.log(x) for x in q)   # noqa: E731
    assert got["nmi"] == pytest.approx(2 * mi / (h(pa) + h(pb)))
    one = stats.table_agreement([[4, 6]])                    # one label on a side: no agreement number
    assert math.isnan(one["nmi"]) and math.isnan(one["ari"])
    assert math.isnan(stats.table_agreement([[0, 0], [0, 0]])["nmi"])


# ---------------------------------------------------------------- plot crosstab: wrapped names, --titles

def test_wrap_mm_and_pitch():
    C.P.style()
    long = "25:Arteriolar endothelium SOX17+ (with glomerular capillary EC on this section)"
    w = C.wrap_mm(long, C.COL_WRAP_MM, 6.0)
    assert "\n" in w and w.replace("\n", " ") == long
    assert C._text_mm([w], 6.0) <= C.COL_WRAP_MM + 1e-6 and C._text_mm([w], 6.0) < C._text_mm([long], 6.0)
    assert C.wrap_mm("17:Podocyte", C.COL_WRAP_MM, 6.0) == "17:Podocyte"
    assert C.wrap_mm("Averyveryverylongsinglewordthatcannotbebrokenanywhere", 5.0, 6.0).count("\n") == 0
    assert C._pitch(["a", "b"], 3.2, 6.0) == 3.2 and C._pitch(["a\nb\nc"], 3.2, 6.0) > 3.2


def _long_crosstab():
    df = crosstab_df()
    df["name_b"] = df["K_b"].map(lambda k: f"A long column name with many words, number {k} of this layer (GENE{k}+)")
    return df


@pytest.mark.parametrize("style", ["dot", "heatmap"])
def test_plot_crosstab_long_names_do_not_set_the_height(tmp_path, run_json, style):
    sizes = {}
    for tag, df in (("short", crosstab_df()), ("long", _long_crosstab())):
        tsv = _tsv(df, tmp_path / f"{tag}.crosstab.tsv")
        code, res = run_json("plot", "crosstab", str(tsv), "--roi", "glom", "--style", style,
                             "-o", str(tmp_path / f"{tag}-{style}"))
        assert code == 0, res
        sizes[tag] = Image.open(res["result"]["figures"][0]["png"]).size
    longest = C._text_mm(list(_long_crosstab()["name_b"]), 6.0) / 25.4 * 300      # px of the unwrapped name
    assert sizes["long"][1] - sizes["short"][1] < 0.6 * longest


def test_plot_crosstab_titles(tmp_path, run_json):
    tsv = _tsv(crosstab_df(), tmp_path / "x.crosstab.tsv")
    code, res = run_json("plot", "crosstab", str(tsv), "--roi", "glom", "--style", "dot", "--others",
                         "--top-rows", "3", "--titles", "Cells,Pixel programs", "-o", str(tmp_path / "t"))
    assert code == 0, res
    prov = json.loads(Path(f"{tmp_path / 't'}.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["titles"] == ["Cells", "Pixel programs"]
    assert prov["params"]["layer_a"] == "cellA-cell"               # the layer ids stay in the Record
    code, res = run_json("plot", "crosstab", str(tsv), "--roi", "glom", "--titles", "Only one", "-o",
                         str(tmp_path / "u"))
    assert code == 4 and "two names" in res["message"]
    two = pd.concat([crosstab_df(), crosstab_df().assign(layer_b="other")])
    code, res = run_json("plot", "crosstab", str(_tsv(two, tmp_path / "two.crosstab.tsv")), "--roi", "glom",
                         "--titles", "A,B", "-o", str(tmp_path / "v"))
    assert code == 4 and "--layer-a" in res["message"]


def test_pair_title_says_draft_names():
    args = SimpleNamespace(_names_used={"f6": {"draft_k": [1]}})
    assert C._pair_title(args, "glom", "Cells", "Programs") == "glom: Cells x Programs (draft names)"
    assert C._pair_title(SimpleNamespace(), "glom", "Cells", "Programs") == "glom: Cells x Programs"


# ---------------------------------------------------------------- plot panel: own scale bars, repeated --titles

def _images(tmp_path, bars):
    out = []
    for i, bar in enumerate(bars):
        png = tmp_path / f"map{i}.png"
        Image.fromarray((np.random.default_rng(i).random((60, 80, 3)) * 255).astype("uint8")).save(png)
        side = {"um_per_px": 0.5, "bounds": [100, 200, 140, 230]}
        if bar:
            side["scalebar"] = {"tissue_um": 10.0, "units": 10.0}
        Path(f"{png}.json").write_text(json.dumps(side))
        out.append(str(png))
    return out


def test_panel_skips_its_bar_on_images_that_carry_one(tmp_path, run_json):
    imgs = _images(tmp_path, (True, True))
    code, res = run_json("plot", "panel", *imgs, "-o", str(tmp_path / "p"))
    assert code == 0, res
    r = res["result"]
    assert r["scale_bar_um"] is None and [Path(q).name for q in r["images_with_own_scale_bar"]] == ["map0.png",
                                                                                                    "map1.png"]
    # one image without a bar: the panel's bar goes there, not on the last image
    imgs = _images(tmp_path, (False, True))
    code, res = run_json("plot", "panel", *imgs, "-o", str(tmp_path / "q"))
    assert code == 0 and res["result"]["scale_bar_um"] == 10
    assert [Path(q).name for q in res["result"]["images_with_own_scale_bar"]] == ["map1.png"]


def test_panel_reads_the_bar_from_an_older_draw_record(tmp_path):
    (png,) = _images(tmp_path, (False,))
    assert C.image_scale(png)["scalebar"] is None
    (tmp_path / "maps.factors.provenance.json").write_text(json.dumps(
        {"notes": {"images": [{"path": "results/map0.png", "scalebar": {"tissue_um": 50.0, "units": 50.0}}]}}))
    assert C.image_scale(png)["scalebar"] == {"tissue_um": 50.0, "units": 50.0}


def test_panel_titles_repeated_keep_commas(tmp_path, run_json):
    imgs = _images(tmp_path, (False, False))
    code, res = run_json("plot", "panel", *imgs, "--titles", "Genes A, B, C", "--titles", "Cells", "-o",
                         str(tmp_path / "r"))
    assert code == 0, res
    assert res["result"]["titles"] == ["Genes A, B, C", "Cells"]
    code, res = run_json("plot", "panel", *imgs, "--titles", "one,two", "-o", str(tmp_path / "s"))
    assert code == 0 and res["result"]["titles"] == ["one", "two"]
    code, res = run_json("plot", "panel", *imgs, "--titles", "Genes A, B, C,Cells", "-o", str(tmp_path / "t"))
    assert code == 4 and "once per image" in res["message"]


def test_draw_sidecar_notes_the_scale_bar():
    src = Path(C.__file__).with_name("draw.py").read_text()
    assert 'extra["scalebar"] = info["scalebar"]' in src


# ---------------------------------------------------------------- plot composition: a long title

def test_composition_long_title_is_wrapped(tmp_path, run_json, monkeypatch):
    seen = {}
    real = C.P.plt.Axes.set_title

    def spy(self, label, *a, **k):
        seen["title"] = label
        return real(self, label, *a, **k)

    monkeypatch.setattr(C.P.plt.Axes, "set_title", spy)
    tsv = _tsv(composition_df(), tmp_path / "c.composition.tsv")
    title = "Glomeruli (5 regions): composition by model, every label with its number (draft names)"
    code, res = run_json("plot", "composition", str(tsv), "--title", title, "-o", str(tmp_path / "c"))
    assert code == 0, res
    assert "\n" in seen["title"] and seen["title"].replace("\n", " ") == title
    assert C._text_mm([seen["title"]], C.P.plt.rcParams["axes.titlesize"], "bold") <= 60.0 + 1e-6


# ---------------------------------------------------------------- names: the Sankey note, the table warning

def _names_table(path, statuses):
    path.write_text("K\tname\tstatus\n" + "".join(f"{k}\tName{k}\t{s}\n" for k, s in enumerate(statuses)))
    return path


def _ds(table, draft=False, overrides=None):
    return SimpleNamespace(draft_names=draft, name_overrides=overrides or {}, alias="toy", id="toy", sample=None,
                           runbook_names={"toy": {"m1": str(table)}})


def test_warn_stored_names(tmp_path, monkeypatch, caplog):
    from cartoagent import names as nmod
    draft = _names_table(tmp_path / "d.tsv", ["draft", "approved"])
    done = _names_table(tmp_path / "a.tsv", ["approved", "approved"])
    monkeypatch.setattr(nmod, "runbook_table", lambda ds, layer: ds.runbook_names["toy"].get(nmod._model_of(layer)))
    with caplog.at_level("WARNING", logger="cartoagent"):
        msg = CO.warn_stored_names(_ds(draft), ["m1", "m2"])
    assert msg and "m1" in msg and "m2" not in msg and "--draft-names" in msg
    assert sum("draft names" in r.getMessage() for r in caplog.records) == 1          # one line
    assert CO.warn_stored_names(_ds(draft, draft=True), ["m1"]) is None                # --draft-names given
    assert CO.warn_stored_names(_ds(draft, overrides={"m1": draft}), ["m1"]) is None   # --names given
    assert CO.warn_stored_names(_ds(done), ["m1"]) is None                             # nothing is draft
    assert CO.warn_stored_names(None, ["m1"]) is None


def test_sankey_draft_names_note(tmp_path, monkeypatch):
    from cartoagent import names as nmod
    draft = _names_table(tmp_path / "d.tsv", ["draft", "approved"])
    monkeypatch.setattr(nmod, "runbook_table", lambda ds, layer: ds.runbook_names["toy"].get(nmod._model_of(layer)))
    lays = [SimpleNamespace(id="m1"), SimpleNamespace(id="m2")]
    assert SK.draft_names_used(_ds(draft, draft=True), lays) is True
    assert SK.draft_names_used(_ds(draft, draft=False), lays) is False
    assert SK.draft_names_used(_ds(draft, draft=True), lays[1:]) is False


def test_sankey_subtitle_says_draft_names(tmp_path):
    nodes = pd.DataFrame([{"column": c, "K": k, "label": f"n{k}", "color": "#888888", "mass": 5.0, "pct": 0.5,
                           "coverage": 1.0} for c in (0, 1) for k in (0, 1)])
    flows = pd.DataFrame([{"step": 0, "K_from": a, "K_to": b, "mass": 2.5} for a in (0, 1) for b in (0, 1)])
    args = SimpleNamespace(font_size=6.5, bold_labels=False, width=60.0, height=30.0, footer_size=None,
                           column_title_size=None, no_title=False, band_color="source", min_label=0.01,
                           node_outline=None, hard=True)
    for flag in (True, False):
        fig, _ = SK.figure(nodes, flows, ["A", "B"], "roi", args, False, 1.0, 10.0, draft_names=flag)
        text = " | ".join(t.get_text() for t in fig.texts)
        assert ("draft names" in text) is flag
        SK.P.plt.close(fig)
