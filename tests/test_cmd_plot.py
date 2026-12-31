"""`cartoagent plot composition|crosstab|markers|de|similarity|panel` on synthetic tables and images.

Offline tests build small tables in tmp_path that follow the table contract (composition, crosstab,
markers, pseudobulk, tidy DE, compare-models) and PNG images with sidecar JSONs; the network test runs the
core summaries on a 100 x 100 µm box of a public CartoStore Dataset and plots the result."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import dataset as D, plotting as P, tools
from cartoagent.commands import plot as C
from cartoagent.errors import AmbiguousError, UserFixableError
from helpers import live


def outputs(prefix):
    return [Path(f"{prefix}.{e}") for e in ("pdf", "png", "plot.provenance.json")]


def _tsv(df, path):
    df.to_csv(path, sep="\t", index=False)
    return path


# ---------------------------------------------------------------- synthetic tables

HEX = {0: "#e41a1c", 1: "#377eb8", 2: "#4daf4a", 3: "#984ea3", 4: "#ff7f00", 5: "#a65628"}
NAMES = {0: "Podocyte", 1: "Endothelium", 2: "Mesangium", 3: "Proximal tubule", 4: "Immune", 5: "Stroma"}


def composition_df(samples=(None,)):
    rows = []
    for smp in samples:
        for roi, base in (("glom", [0.5, 0.2, 0.15, 0.1, 0.04, 0.01]), ("tubule", [0.02, 0.1, 0.03, 0.8, 0.03, 0.02])):
            for layer, cov in (("f6", 0.9), ("cellA-cell", 0.6)):
                w = np.array(base) if layer == "f6" else np.roll(base, 1)
                w = w / w.sum()
                for k, f in enumerate(w):
                    r = {"roi": roi, "layer": layer, "K": k, "name": NAMES[k], "color": HEX[k],
                         "mass": 1000 * f, "n_molecules": int(1000 * f), "fraction": f, "coverage": cov}
                    if smp is not None:
                        r.update(sample=smp, dataset="multi")
                    rows.append(r)
    return pd.DataFrame(rows)


def crosstab_df():
    rng = np.random.default_rng(0)
    rows = []
    for roi in ("glom", "tubule"):
        joint = rng.gamma(0.5, 20, size=(6, 5)) + np.eye(6, 5) * 200
        rs, cs, tot = joint.sum(1), joint.sum(0), joint.sum()
        for a in range(6):
            for b in range(5):
                ex = rs[a] * cs[b] / tot
                rows.append({"roi": roi, "layer_a": "cellA-cell", "K_a": a, "name_a": NAMES[a], "layer_b": "f6",
                             "K_b": b, "name_b": NAMES[b], "joint": joint[a, b], "expected": ex,
                             "log2oe": np.log2((joint[a, b] + 0.5) / (ex + 0.5)), "frac_of_a": joint[a, b] / rs[a],
                             "frac_of_b": joint[a, b] / cs[b], "log10p": 3.0})
    return pd.DataFrame(rows)


GENES = [f"G{i}" for i in range(24)]


def markers_df(layer="f6"):
    rows = []
    for k in range(4):
        for r in range(6):
            g = GENES[k * 6 + r]
            rows.append({"layer": layer, "K": k, "name": NAMES[k], "rank": r + 1, "gene": g,
                         "fold_change": 8.0 / (r + 1) + 1, "log10p": 50 - r, "chi2": 300 - r, "count": 80 - 5 * r,
                         "gene_total": 100})
    return pd.DataFrame(rows)


def pseudobulk_df():
    rng = np.random.default_rng(1)
    pb = pd.DataFrame(rng.poisson(5, size=(len(GENES), 4)).astype(float), columns=[str(k) for k in range(4)])
    for k in range(4):
        pb.loc[k * 6:(k * 6 + 5), str(k)] += 80
    pb.insert(0, "gene", GENES)
    return pb


def de_df(contrasts=("igan_vs_healthy",)):
    rng = np.random.default_rng(2)
    rows = []
    for c in contrasts:
        a, _, b = c.partition("_vs_")
        for k in range(3):
            for g in GENES[:12]:
                beta = float(rng.normal(0, 1.5))
                lp = abs(beta) * 4 + rng.uniform(0, 1)
                rows.append({"contrast": c, "K": k, "name": NAMES[k], "gene": g, "beta": beta, "se": 0.2,
                             "log10p": lp, "fdr": 10 ** (-lp + 0.5), "count_a": 50, "count_b": 60,
                             "direction": b if beta > 0 else a, "low_n": False})
    return pd.DataFrame(rows)


def similarity_df():
    rows = []
    sim = np.full((4, 5), 0.1) + np.eye(4, 5) * 0.8
    for a in range(4):
        for b in range(5):
            rows.append({"K_a": a, "name_a": NAMES[a], "K_b": b, "name_b": NAMES[b], "similarity": sim[a, b],
                         "rank_in_a": 1 if a == b else 2, "rank_in_b": 1 if a == b else 2, "mutual_best": a == b,
                         "color_a": HEX[a], "color_b": HEX[b], "model_a": "f6", "model_b": "cellA",
                         "metric": "cosine"})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- table logic

def test_composition_bars_lumping():
    df = composition_df()
    bars, kept, lumped = C.composition_bars(df, ["f6", "cellA-cell"], ["glom", "tubule"], 3, 0.01, True)
    assert len(bars) == 4 and len(kept["f6"]) == 3 and lumped["f6"]
    for roi, lay, cov, segs in bars:
        assert sum(w for _, w in segs) == pytest.approx(1.0, abs=1e-6)      # incl. other + missing
        assert ("missing" in dict(segs)) == (cov < 1)
    bars, _, _ = C.composition_bars(df, ["f6"], ["glom"], 10, 0.0, False)
    assert sum(w for _, w in bars[0][3]) == pytest.approx(1.0) and all(k != "missing" for k, _ in bars[0][3])
    _, kept, _ = C.composition_bars(df, ["f6"], ["glom"], 1, 0.01, False, keep=C.parse_keep(["f6:5"]))
    assert 5 in kept["f6"]


def test_parse_keep_and_csv():
    assert C.parse_keep(["1,2", "f6:3", "f6:3,4"]) == {"*": [1, 2], "f6": [3, 4]}
    with pytest.raises(UserFixableError):
        C.parse_keep(["f6:x"])
    assert C._csv(" a, b ,") == ["a", "b"] and C._csv("1,2", int) == [1, 2]


def test_unit_rois_samples():
    df = composition_df(samples=("igan", "nondiseased"))
    assert C.unit_rois(df, ["roi", "layer", "K"]) == "sample"
    assert "igan/glom" in set(df.roi)
    assert C.select_rois(df, ["glom"]) == ["igan/glom", "nondiseased/glom"]
    with pytest.raises(UserFixableError):
        C.select_rois(df, ["nope"])


def test_crosstab_matrix_drop_mask_fixed():
    d = crosstab_df()
    d = d[d.roi == "glom"]
    val, joint, dropped = C.crosstab_matrix(d, "frac_of_a", min_share=0.005)
    assert val.shape[0] <= 6 and np.allclose(val.sum(axis=1).to_numpy() <= 1 + 1e-9, True)
    lo, _, _ = C.crosstab_matrix(d, "log2oe", min_cell=1e6)
    assert lo.isna().to_numpy().all()                                         # everything masked
    val, _, dropped = C.crosstab_matrix(d, "frac_of_a", min_share=0.9, rows_k=[3, 1, 99], cols_k=[4, 0])
    assert list(val.index) == [3, 1] and list(val.columns) == [4, 0] and 99 not in dropped["rows"]
    ro, co = C.matrix_order(val, joint.reindex(index=val.index, columns=val.columns), "diagonal")
    assert sorted(ro) == [1, 3] and sorted(co) == [0, 4]


def test_marker_matrix_pseudobulk_fill():
    df = markers_df()
    genes, owner, fc, share, cnt = C.marker_matrix(df, [0, 1], 3)
    assert genes == ["G0", "G1", "G2", "G6", "G7", "G8"] and owner["G6"] == 1
    assert fc.isna().to_numpy().sum() == 6                                    # off-block cells blank
    _, _, fc2, share2, _ = C.marker_matrix(df, [0, 1], 3, pseudobulk_df())
    assert not fc2.isna().to_numpy().any()
    assert fc2.loc["G6", 1] > 0 > fc2.loc["G6", 0]                           # filled: enriched in its own K
    assert ((share2 >= 0) & (share2 <= 1)).to_numpy().all()


def test_markers_orientation():
    assert C.markers_orientation("auto", ["0:Podocyte"], ["G1"]) == "factors-rows"
    assert C.markers_orientation("auto", ["0", "1"], ["G1"]) == "genes-rows"
    assert C.markers_orientation("genes-rows", ["0:Podocyte"], ["G1"]) == "genes-rows"


def test_de_helpers():
    d = de_df()
    sig = C.de_significant(d, 0.05)
    assert sig.any() and not sig.all()
    a, b = C.de_sides(d)
    assert (a, b) == ("igan", "healthy")
    ks, dropped = C.de_factor_order(d, sig, [], 2)
    assert len(ks) == 2 and len(dropped) == 1
    top = C.de_top_genes(d, sig, 2, force=("G11",))
    assert all("G11" in v for v in top.values())


def test_similarity_boxes():
    v = np.array([[0.9, 0.1], [0.2, 0.8]])
    assert C.similarity_boxes(v, [(0, 0), (1, 1)], "similarity") == [(0, 0), (1, 1)]
    assert C.similarity_boxes(v, [], "spatial_frac_of_a") == [(0, 0), (1, 1)]


def test_image_scale_sources(tmp_path):
    png = tmp_path / "glom.f6.png"
    Image.new("RGB", (40, 20), "red").save(png)
    assert C.image_scale(png) is None
    (tmp_path / "glom.factors.provenance.json").write_text(json.dumps({
        "outputs": [str(png)], "params": {"scale": 0.7},
        "notes": {"images": [{"path": str(png), "frame": {"bounds": [0, 0, 10, 20], "scale": 0.5}}]}}))
    s = C.image_scale(png)
    assert s["um_per_px"] == 0.5 and s["bounds"] == [0, 0, 10, 20]
    Path(f"{png}.json").write_text(json.dumps({"um_per_px": 0.25}))         # explicit sidecar wins
    assert C.image_scale(png)["um_per_px"] == 0.25


# ---------------------------------------------------------------- commands (JSON contract)

def test_cmd_composition(tmp_path, run_json):
    tsv = _tsv(composition_df(), tmp_path / "x.composition.tsv")
    code, res = run_json("plot", "composition", str(tsv), "--missing", "--top", "3")
    assert code == 0 and res["command"] == "plot composition"
    r = res["result"]
    assert r["kind"] == "composition" and r["layers"] == ["f6", "cellA-cell"] and r["rois"] == ["glom", "tubule"]
    for p in outputs(tmp_path / "x.composition"):                             # default out = input minus .tsv
        assert p.exists() and str(p) in r["outputs"]
    prov = json.loads((tmp_path / "x.composition.plot.provenance.json").read_text())
    assert prov["notes"]["color_sources"]["f6"] == "input table" and prov["notes"]["lumped"]["f6"]
    assert r["coverage"]["glom|cellA-cell"] == pytest.approx(0.6)
    w, h = Image.open(tmp_path / "x.composition.png").size
    assert 500 < w < 3000 and 150 < h < 1500


def test_cmd_composition_samples_and_groups(tmp_path, run_json):
    tsv = _tsv(composition_df(samples=("igan", "nondiseased")), tmp_path / "m.composition.tsv")
    groups = tmp_path / "g.groups.tsv"
    groups.write_text("group\tcolor\torder\tbackground\nGlomerular\t#d62ad6\t1\tfalse\n"
                      "Tubular\t#00b4d8\t2\tfalse\nOther\t#bdbdbd\t3\ttrue\n\n"
                      "layer\tlabel\tgroup\n*\t0\tGlomerular\n*\t1\tGlomerular\n*\t2\tGlomerular\n"
                      "*\t3\tTubular\n*\t*\tOther\n")
    out = tmp_path / "plots" / "grp"
    code, res = run_json("plot", "composition", str(tsv), "--groups", str(groups), "--rois", "glom",
                         "-l", "f6", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["roi_identity"] == "sample" and r["rois"] == ["igan/glom", "nondiseased/glom"] and r["grouped"]
    assert r["shown"]["f6"] == [0, 1, 2] and not r["lumped"]
    assert Path(f"{out}.composition.png").exists()


def test_cmd_composition_errors(tmp_path, run_json):
    m = _tsv(markers_df(), tmp_path / "a.markers.tsv")
    code, res = run_json("plot", "composition", str(m), "-o", str(tmp_path / "x"))
    assert code == 4 and "not a composition table" in res["message"]
    c = _tsv(composition_df(), tmp_path / "b.composition.tsv")
    code, res = run_json("plot", "composition", str(c), "--rois", "nope", "-o", str(tmp_path / "x"))
    assert code == 4
    code, res = run_json("plot", "composition", str(tmp_path / "missing.tsv"))
    assert code == 4 and "not found" in res["message"]
    code, res = run_json("plot")
    assert code == 2


def test_cmd_crosstab(tmp_path, run_json):
    tsv = _tsv(crosstab_df(), tmp_path / "x.crosstab.tsv")
    colors = tmp_path / "f6.colors.tsv"
    _tsv(pd.DataFrame({"K": list(HEX), "name": list(NAMES.values()), "hex": list(HEX.values())}), colors)
    code, res = run_json("plot", "crosstab", str(tsv), "-o", str(tmp_path / "ct"), "--colors", f"f6:{colors}")
    assert code == 0, res
    blocks = res["result"]["blocks"]
    assert [b["roi"] for b in blocks] == ["glom", "tubule"]                   # one figure per ROI
    for b in blocks:
        assert Path(f"{b['prefix']}.png").exists() and b["prefix"].endswith("cellA-cell-x-f6")
    assert res["result"]["color_sources"]["f6"] == str(colors)
    code, res = run_json("plot", "crosstab", str(tsv), "-o", str(tmp_path / "ct1"), "--roi", "glom",
                         "--value", "log2oe", "--rows", "3,1", "--cols", "0,4", "--row-share")
    assert code == 0, res
    b = res["result"]["blocks"][0]
    assert b["rows"] == [3, 1] and b["cols"] == [0, 4] and b["prefix"] == f"{tmp_path / 'ct1'}.crosstab"
    prov = json.loads(Path(f"{tmp_path / 'ct1'}.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["value"] == "log2oe" and prov["notes"]["masked_cells"] >= 0


def test_cmd_markers(tmp_path, run_json):
    tsv = _tsv(markers_df(), tmp_path / "x.markers.tsv")
    pb = _tsv(pseudobulk_df(), tmp_path / "x.pseudobulk.tsv")
    code, res = run_json("plot", "markers", str(tsv), "-k", "0,99")
    assert code == 4
    code, res = run_json("plot", "markers", str(tsv), "-k", "2,0", "-n", "3", "--pseudobulk", str(pb),
                         "-o", str(tmp_path / "mk"))
    assert code == 0, res
    r = res["result"]
    assert r["genes"] == ["G12", "G13", "G14", "G0", "G1", "G2"] and r["blank_cells"] == 0
    assert r["factors"] == [2, 0] and r["style"] == "dot"
    code, res = run_json("plot", "markers", str(tsv), "-o", str(tmp_path / "mk"), "--style", "heatmap",
                         "--transpose")
    assert code == 0 and res["result"]["orient"] == "factors-rows"
    assert all(p.exists() for p in outputs(tmp_path / "mk.markers"))
    two = _tsv(pd.concat([markers_df(), markers_df("other")]), tmp_path / "two.markers.tsv")
    code, res = run_json("plot", "markers", str(two))
    assert code == 3 and res["choices"] == ["f6", "other"]


def test_cmd_markers_compare_table(tmp_path, run_json):
    df = markers_df().assign(label_a="igan", label_b="healthy", low_n=False, direction="igan")
    df.loc[0, "low_n"] = True
    tsv = _tsv(df, tmp_path / "cmp.markers.tsv")
    code, res = run_json("plot", "markers", str(tsv))
    assert code == 0 and res["result"]["compare"] and res["result"]["dropped_low_n"] == 1


def test_cmd_de(tmp_path, run_json):
    tsv = _tsv(de_df(), tmp_path / "x.igan_vs_healthy.tidy.tsv")
    code, res = run_json("plot", "de", str(tsv), "--style", "both", "-g", "G11")
    assert code == 0, res
    r = res["result"]
    assert r["label_a"] == "igan" and r["label_b"] == "healthy" and r["n_significant"] > 0
    assert {Path(f["prefix"]).name for f in r["figures"]} == {"x.igan_vs_healthy.volcano",
                                                               "x.igan_vs_healthy.de-dot"}
    two = _tsv(de_df(("a_vs_b", "c_vs_d")), tmp_path / "two.tidy.tsv")
    code, res = run_json("plot", "de", str(two))
    assert code == 3 and res["choices"] == ["a_vs_b", "c_vs_d"]
    code, res = run_json("plot", "de", str(two), "--contrast", "c_vs_d", "--fdr", "1e-300")
    assert code == 4 and "no significant rows" in res["message"]


def test_cmd_similarity(tmp_path, run_json):
    tsv = _tsv(similarity_df(), tmp_path / "x.compare-models.tsv")
    code, res = run_json("plot", "similarity", str(tsv))
    assert code == 0, res
    r = res["result"]
    assert r["matched"] == [[0, 0], [1, 1], [2, 2], [3, 3]] and (tmp_path / "x.similarity.png").exists()
    bad = _tsv(markers_df(), tmp_path / "bad.tsv")
    code, res = run_json("plot", "similarity", str(bad))
    assert code == 4


def test_cmd_panel(tmp_path, run_json):
    imgs = []
    for i, (name, upp) in enumerate((("f6", 0.5), ("cellA", 0.5), ("dapi", 1.0))):
        png = tmp_path / f"glom.{name}.png"
        size = (80, 60) if upp == 0.5 else (40, 30)
        Image.fromarray((np.random.default_rng(i).random((size[1], size[0], 3)) * 255).astype("uint8")).save(png)
        Path(f"{png}.json").write_text(json.dumps({"um_per_px": upp, "bounds": [100, 200, 140, 230]}))
        imgs.append(str(png))
    roi = tmp_path / "roi.geojson"
    roi.write_text(json.dumps({"type": "Feature", "properties": {"name": "glom"}, "geometry": {
        "type": "Polygon", "coordinates": [[[105, 205], [135, 205], [135, 225], [105, 225], [105, 205]]]}}))
    colors = _tsv(pd.DataFrame({"K": list(HEX), "name": list(NAMES.values()), "hex": list(HEX.values())}),
                  tmp_path / "f6.colors.tsv")
    code, res = run_json("plot", "panel", *imgs, "-o", str(tmp_path / "p"), "--letters", "--ncol", "2",
                         "-r", str(roi), "--legend", f"f6:{colors}:0,1,2")
    assert code == 0, res
    r = res["result"]
    assert r["titles"] == ["f6", "cellA", "dapi"] and r["scale_bar_um"] == 10
    assert len({tuple(m["panel_mm"]) for m in r["images"]}) == 1          # same µm extent -> same size
    bare = tmp_path / "a.png"
    Image.open(imgs[0]).save(bare)
    code, res = run_json("plot", "panel", str(bare), str(bare), "--um-per-px", "0.5,1.0", "-o", str(tmp_path / "q"))
    m = res["result"]["images"]
    assert code == 0 and m[1]["panel_mm"][0] == pytest.approx(40) and m[0]["panel_mm"][0] == pytest.approx(20)
    code, res = run_json("plot", "panel", str(bare), "--um-per-px", "0.5,1", "-o", str(tmp_path / "r"))
    assert code == 4


def test_panel_genes_legend_names_only(tmp_path):
    tsv = tmp_path / "g.genes.legend.tsv"
    tsv.write_text("image\tlayer\tK\tname\tcolor\ng.png\tgenes\t0\tPTGDS\t#00e5ff\ng.png\tgenes\t1\tCD34\t#ffd400\n")
    args = SimpleNamespace(colors=[], label_mode="K:name", dataset=None, sample=None)
    spec = C._legend_spec(f"genes:{tsv}", C.Palette(args), args, "Genes")
    assert spec["entries"] == [("PTGDS", "#00e5ff"), ("CD34", "#ffd400")] and spec["title"] == "Genes"


def test_dry_run_writes_nothing(tmp_path, run_json):
    tsv = _tsv(composition_df(), tmp_path / "x.composition.tsv")
    try:
        code, res = run_json("--dry-run", "plot", "composition", str(tsv), "-o", str(tmp_path / "dry"))
    finally:
        tools.configure()      # do not leave the tools in dry-run mode for later tests
    assert code == 0 and res["result"]["dry_run"] and res["result"]["figures"] == []
    assert not list(tmp_path.glob("dry*"))


# ---------------------------------------------------------------- Palette with a Dataset (-d), no network

def test_palette_dataset_multi_sample(monkeypatch):
    """-d on a Multi-sample dataset without -s: names/colours come from the table's single Sample."""
    import cartoagent.dataset as D
    import cartoagent.layers as L
    calls = []

    def fake_open(spec, sample=None, **kw):
        calls.append(sample)
        if sample is None:
            e = AmbiguousError("several Samples", choices=["igan", "nondiseased"])
            e.needs_sample = True
            raise e
        return SimpleNamespace(name=spec, sample=sample, model="f6")

    colors = P.colmod.make_table([0, 1], ["#111111", "#222222"])
    monkeypatch.setattr(D, "open_dataset", fake_open)
    monkeypatch.setattr(L, "resolve", lambda ds, layer: SimpleNamespace(colors=colors, names={0: "A", 1: "B"}))
    args = SimpleNamespace(colors=[], dataset="multi", sample=None, runbook=None, out=None, inputs=[])
    pal = C.Palette(args)
    t = pal.table("f6", [0, 1, 2])
    assert calls == [None, "igan"] and list(t["name"][:2]) == ["A", "B"]
    assert P.color_map(t)[2] == P.colmod.MISSING_HEX                          # label without a colour -> grey
    assert pal.sources["f6"] == "dataset multi"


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


# ---------------------------------------------------------------- real data (CartoStore)

BULL = live.BULL2024


@pytest.mark.network
def test_real_composition_crosstab_roundtrip(tmp_path, run_json):
    """Core summaries on a 100 x 100 µm box of a CartoStore Dataset -> `plot composition` and `plot crosstab`
    (the table contract between the summaries and the plots; -d supplies the crosstab colours)."""
    from cartoagent import molecules as M, summaries as S
    from cartoagent.dataset import open_dataset
    from cartoagent.roi import load_roi, rect, write_roi
    from cartoagent.tsv import write_tsv
    tools.configure()          # an earlier --dry-run test leaves the tools in dry-run mode
    ds = open_dataset(BULL)
    write_roi(tmp_path / "box.geojson", rect(900, 4000, 1000, 4100), "box")
    layers = ["t12-f48", "xeniumranger-cell"]
    df = M.load_molecules(ds, rois=[load_roi(tmp_path / "box.geojson")], layers=layers)
    assert len(df) > 100
    comp = write_tsv(S.composition(ds, df, layers), tmp_path / "box.composition.tsv")
    code, res = run_json("plot", "composition", str(comp), "--missing")
    assert code == 0, res
    r = res["result"]
    assert r["layers"] == layers and r["rois"] == ["box"] and Path(r["figures"][0]["png"]).exists()
    assert r["color_sources"] == {"t12-f48": "input table", "xeniumranger-cell": "input table"}
    ct = write_tsv(S.crosstab(ds, df, "xeniumranger-cell", "t12-f48"), tmp_path / "box.crosstab.tsv")
    code, res = run_json("plot", "crosstab", str(ct), "-d", BULL)
    assert code == 0, res
    assert res["result"]["color_sources"]["t12-f48"] == f"dataset {BULL}"
    assert Path(res["result"]["figures"][0]["png"]).exists()
