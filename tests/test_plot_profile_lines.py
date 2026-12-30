"""`cartoagent plot profile` on tables of `cartoagent profile edge`: a panel per label with a line per region or Sample,
the median, the gaps, absolute and relative values and what the axis says, label groups; and that the tables of
`profile axis` are drawn and recorded as before."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent.cli import build_parser
from cartoagent.commands._plot import profile as PP
from cartoagent.errors import UserFixableError
from cartoagent.lite import load
from cartoagent.tsv import read_tsv

EP = load("edge_profile")
C = load("composition")
LAY = C.Layer("m", 4, {0: "Tumour", 1: "Fibro", 2: "Immune", 3: "Rare"}, {0: "#dd2222", 1: "#22aa44", 2: "#2244dd",
                                                                           3: "#ffee99"})


def _table(path, regions=("A", "B", "C"), sample="s1", dataset="d", rel=True, open_ends=False, seed=0):
    """An <out>.edge.tsv: label 0 falls from inside to outside; region B has few transcripts far outside."""
    parts = []
    relative = {"m": EP.Relative("exclude", [0])} if rel else None
    edges = EP.parse_bins("-inf,-20,-10,0,10,20,30,inf" if open_ends else "-20:30:10")
    for i, r in enumerate(regions):
        rng = np.random.default_rng([seed, i])
        n = 6000
        d = rng.uniform(-30, 40, n)
        if r == "B":
            keep = (d < 20) | (rng.random(n) < 0.02)
            d = d[keep]
        p0 = np.clip(np.where(d < 0, 0.7, 0.2) + 0.05 * i, 0, 1)
        K = np.tile([0, 1, 2], (len(d), 1))
        df = pd.DataFrame({"x": d, "y": 0.0, "count": 1, **{f"m_K{j + 1}": K[:, j] for j in range(3)}, "m_P1": p0,
                           "m_P2": (1 - p0) * 0.7, "m_P3": (1 - p0) * 0.3})
        t = EP.edge_tables(EP.points_from_molecules(df, ["m"]), d, [LAY], edges, relative=relative,
                           identity={"sample": sample, "dataset": dataset, "region": r})
        parts.append(t["bins"])
    pd.concat(parts).to_csv(path, sep="\t", index=False)
    return str(path)


def _run(*argv):
    args = build_parser().parse_args(["plot", "profile", *argv])
    return args.func(args)


def _record(stem):
    return json.loads(Path(f"{stem}.plot.provenance.json").read_text())


@pytest.fixture
def said(monkeypatch):
    out = []
    for level in ("warning", "info"):
        monkeypatch.setattr(PP.log, level, lambda text, *a: out.append(text % a if a else text))
    return out


def test_label_panels_and_the_median(tmp_path, said):
    t = _table(tmp_path / "e.edge.tsv")
    res = _run(t, "-k", "m:0,1", "--median")
    stem = tmp_path / "e.edge.profile"
    assert res["panels"] == "label" and res["lines"] == ["A", "B", "C"] and res["median"] is True
    assert all(Path(f"{stem}.{e}").exists() for e in ("png", "pdf", "lines.tsv"))
    g = read_tsv(f"{stem}.lines.tsv")
    assert list(g.columns) == ["layer", "K", "name", "line", "s_mid", "value"] and set(g["K"]) == {0, 1}
    w = g[g["K"] == 0].pivot(index="s_mid", columns="line", values="value")
    full = w[["A", "B", "C"]].notna().all(axis=1)
    assert np.allclose(w.loc[full, "median"], np.median(w.loc[full, ["A", "B", "C"]], axis=1), rtol=1e-4)
    assert np.isnan(w.loc[25, "B"]) and np.isnan(w.loc[25, "median"]) and w.loc[25, ["A", "C"]].notna().all()
    rec = _record(stem)
    p = rec["params"]
    assert p["panels"] == "label" and p["lines"] == ["A", "B", "C"] and p["share_of"] == {"m": ["labelled transcripts"]}
    assert p["blank_bins"] == {"A": 0, "B": 1, "C": 0} and any("B 1" in s and "100 transcripts" in s for s in said)
    assert rec["inputs"]["tables"] == [t] and f"{stem}.lines.tsv" in rec["outputs"]


def test_what_the_axis_says(tmp_path, monkeypatch):
    t = _table(tmp_path / "e.edge.tsv")
    seen = []
    real = PP._ep.panels_figure

    def spy(panels, colors, xlabel, ylabel, titles, **kw):
        seen.append((xlabel, ylabel, titles, kw))
        return real(panels, colors, xlabel, ylabel, titles, **kw)
    monkeypatch.setattr(PP._ep, "panels_figure", spy)
    _run(t)
    _run(t, "--value", "frac-rel", "--share-y")
    _run(t, "--value", "frac-rel", "--label-mode", "name")
    _run(t, "--value", "log2-rel", "--xlabel", "from the tumour (µm)", "--title", "T")
    _run(t, "--value", "of-label")
    _run(t, "--value", "per1k")
    x, y = [s[0] for s in seen], [s[1] for s in seen]
    assert x[0] == "distance from the edge (µm; below 0 inside)" and x[3] == "from the tumour (µm)"
    assert y == ["share of labelled transcripts", "share of transcripts without label 0:Tumour",
                 "share of transcripts without label Tumour",
                 "log2 share of transcripts without label 0:Tumour, vs all distances",
                 "share of the label's own transcripts", "per 1000 transcripts"]
    assert seen[0][2][0].startswith("0:Tumour") or "0:Tumour" in seen[0][2]
    assert "0:Tumour" not in seen[1][2], "a label left out has no relative share and no panel"
    assert seen[3][3]["zero_line"] and seen[3][3]["title"] == "T" and seen[1][3]["share_y"]


def test_one_region_uses_the_layer_panels(tmp_path):
    t = _table(tmp_path / "one.edge.tsv", regions=("A",), open_ends=True)
    res = _run(t, "--min-count", "0")
    assert res["panels"] == "layer" and sorted(res["shown"]["m"]) == [0, 1, 2]
    p = _record(tmp_path / "one.edge.profile")["params"]
    assert p["others"] == "sum" and p["panels"] == "layer" and p["blank_bins"] == {"A": 0}
    assert not Path(tmp_path / "one.edge.profile.lines.tsv").exists()
    # relative shares: the label left out is not drawn, the kept ones fill the stack
    res = _run(t, "--value", "frac-rel", "--stacked", "-o", str(tmp_path / "rel"))
    assert res["shown"] == {"m": [1, 2]}
    _run(t, "--value", "log2", "-k", "0,3", "-o", str(tmp_path / "log"))
    res = _run(t, "--panels", "label", "-o", str(tmp_path / "lab"))
    assert res["panels"] == "label" and _record(tmp_path / "lab.profile")["params"]["open_bins"] == 2


def test_several_tables_and_lines(tmp_path, said):
    a = _table(tmp_path / "a.edge.tsv", regions=("A", "B"))
    b = _table(tmp_path / "b.edge.tsv", regions=("A",), sample="s2", rel=False)
    res = _run(a, b, "-o", str(tmp_path / "ab"))
    assert res["lines"] == ["s1/A", "s1/B", "s2/A"]
    res = _run(a, b, "--lines", "s2/A,s1/A", "--line-color", "s2/A=#112233", "-o", str(tmp_path / "two"))
    colors = _record(tmp_path / "two.profile")["params"]["line_colors"]
    assert list(colors) == ["s2/A", "s1/A"] and colors["s2/A"].lower() == "#112233"
    c = _table(tmp_path / "c.edge.tsv", regions=("A",), sample="s2", rel=True)
    ones = [_table(tmp_path / f"{s}.edge.tsv", regions=("all",), sample=s) for s in ("s3", "s4")]
    assert _run(*ones, "-o", str(tmp_path / "samples"))["lines"] == ["s3", "s4"]
    with pytest.raises(UserFixableError, match="b.edge.tsv and .*c.edge.tsv both hold region A of Sample s2"):
        _run(b, c)


def test_different_shares_are_said(tmp_path, said):
    a = _table(tmp_path / "a.edge.tsv", regions=("A",))
    t = read_tsv(_table(tmp_path / "b.edge.tsv", regions=("B",)))
    t["share_of_rel"] = "transcripts without labels 0, 1"
    t.to_csv(tmp_path / "b.edge.tsv", sep="\t", index=False)
    _run(a, str(tmp_path / "b.edge.tsv"), "--value", "frac-rel", "-o", str(tmp_path / "x"))
    assert any("shares of different things" in s for s in said)
    assert _record(tmp_path / "x.profile")["params"]["share_of"] == {
        "m": ["transcripts without label 0", "transcripts without labels 0, 1"]}


def test_groups(tmp_path):
    t = _table(tmp_path / "e.edge.tsv")
    f = tmp_path / "groups.tsv"
    f.write_text("group\tcolor\nTumour\t#dd2222\nStroma\t#22aa44\n\nlayer\tlabel\tgroup\nm\t0\tTumour\nm\t1\tStroma\n"
                 "m\t2\tStroma\nm\t3\tStroma\n")
    res = _run(t, "--groups", str(f), "-o", str(tmp_path / "g"))
    assert res["grouped"] and res["lines"] == ["A", "B", "C"]
    g = read_tsv(tmp_path / "g.profile.lines.tsv")
    s = g.pivot_table(index=["line", "s_mid"], columns="name", values="value")
    assert np.allclose(s["Tumour"] + s["Stroma"], 1, atol=1e-4)
    with pytest.raises(UserFixableError, match="--groups sums labels"):
        _run(t, "--groups", str(f), "--value", "frac-rel")


def test_stops(tmp_path):
    t = _table(tmp_path / "e.edge.tsv")
    plain = _table(tmp_path / "p.edge.tsv", rel=False)
    for argv, words in (((t, "--panels", "layer"), "pick one with --lines"),
                        ((t, "--lines", "A,Z"), "--lines Z: not in the tables"),
                        ((t, "--line-color", "Z=#000000"), "--line-color needs NAME=HEX"),
                        ((t, "--median", "--line-color", "A=#000000"), "does not go with --median"),
                        ((plain, "--value", "frac-rel"), "no relative shares"),
                        ((t, "--stacked"), "one panel per layer"),
                        ((t, "--heatmap", "m:1"), "--heatmap needs"),
                        ((t, "--ncol", "0"), "--ncol must be"),
                        ((t, "-l", "zz"), "not in the table"),
                        ((t, str(tmp_path / "none.tsv")), "input not found")):
        with pytest.raises(UserFixableError, match=words):
            _run(*argv)


@pytest.fixture
def axis_table(tmp_path):
    AP = load("axis_profile")
    rng = np.random.default_rng(1)
    x = rng.uniform(0, 100, 5000)
    df = pd.DataFrame({"s": x, "d": 0.0, "count": 1, "gene": "G", "m_K1": (x > 50).astype(int), "m_P1": 1.0})
    path = tmp_path / "ax.profile.tsv"
    AP.profile_table(df, [LAY], AP.bin_edges(100, 10), identity={"sample": "s", "dataset": "d"}).to_csv(
        path, sep="\t", index=False)
    return str(path)


def test_axis_tables_are_as_before(axis_table, tmp_path):
    """The Record params, the file names and the options of the other tables."""
    _run(axis_table)
    assert sorted(p.name for p in tmp_path.glob("ax.*")) == ["ax.profile.pdf", "ax.profile.plot.provenance.json",
                                                              "ax.profile.png", "ax.profile.tsv"]
    p = _record(tmp_path / "ax.profile")["params"]
    assert list(p) == ["kind", "value", "shown", "others", "smooth_bins", "min_count", "stacked", "breaks", "label_mode",
                       "groups"] and p["value"] == "fraction"
    for argv, words in ((("--panels", "label"), "--panels label needs a table of `cartoagent profile edge`"),
                        (("--value", "log2"), "--value log2 needs a table of `cartoagent profile edge`"),
                        (("--median",), "--median needs a table"), (("--lines", "a"), "--lines needs a table")):
        with pytest.raises(UserFixableError, match=words):
            _run(axis_table, *argv)
    _run(axis_table, "--panels", "layer", "-o", str(tmp_path / "again"))
    with pytest.raises(UserFixableError, match="cartoagent plot profile takes one table"):
        _run(axis_table, axis_table)
