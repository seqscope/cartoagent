"""`plot crosstab`: the dot size scale (--size-scale log1p, --size-s0), the share after each row name (--row-share
none|joint|composition:FILE, --no-row-share) and the order (--cluster-on, --cluster-metric, --same-order, and
plotting.matrix_order that holds them).

Offline: small hand-made crosstab and composition tables written in tmp_path. Sizes, texts and orders are read
from the matplotlib objects (captured before they are saved) and from the command's result and Record. The last
test draws the same figures with the code of the last commit (`git archive HEAD`, in another process) and checks
that the pictures made without the new options are the same, pixel for pixel."""

import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import plotting as P
from cartoagent.commands import plot as C

REPO = Path(__file__).resolve().parents[1]

# A square table of one layer against itself, labels 1-6: 1-3 abundant and mixing, 4 rare and mostly next to the
# abundant ones (its mass) but enriched next to the rarer 5 (its log2 obs/exp), 6 apart. Clustering on the share
# puts 4 among 1-3; clustering on log2oe puts 4 beside 5.
KS = [1, 2, 3, 4, 5, 6]
SQUARE = np.array([[900, 300, 200, 60, 4, 3],
                   [300, 900, 250, 50, 3, 4],
                   [200, 250, 900, 70, 5, 4],
                   [60, 50, 70, 30, 14, 2],
                   [4, 3, 5, 14, 9, 1],
                   [3, 4, 4, 2, 1, 20]], dtype=float)


def table(joint, ka, kb, layer_a="progs", layer_b="progs", roi="region"):
    """A crosstab table (as `cartoagent crosstab` writes it) of a joint-mass matrix."""
    joint = np.asarray(joint, dtype=float)
    rs, cs, tot = joint.sum(1), joint.sum(0), joint.sum()
    rows = []
    for i, a in enumerate(ka):
        for j, b in enumerate(kb):
            ex = rs[i] * cs[j] / tot
            rows.append({"roi": roi, "layer_a": layer_a, "K_a": a, "name_a": f"Label {a}", "color_a": "#1b9e77",
                         "layer_b": layer_b, "K_b": b, "name_b": f"Label {b}", "color_b": "#d95f02",
                         "joint": joint[i, j], "expected": ex, "log2oe": np.log2((joint[i, j] + 0.5) / (ex + 0.5)),
                         "frac_of_a": joint[i, j] / rs[i], "frac_of_b": joint[i, j] / cs[j], "log10p": 2.0,
                         "both_coverage": 0.9})
    return pd.DataFrame(rows)


@pytest.fixture
def square(tmp_path):
    p = tmp_path / "sq.crosstab.tsv"
    table(SQUARE, KS, KS).to_csv(p, sep="\t", index=False)
    return p


@pytest.fixture
def figs(monkeypatch):
    """The figures `plot crosstab` draws, captured before they are saved and closed."""
    seen = []
    orig = C._finish

    def spy(fig, prefix, *a, **k):
        seen.append(fig)
        return orig(fig, prefix, *a, **k)
    monkeypatch.setattr(C, "_finish", spy)
    return seen


def plot(run_json, path, out, *opts):
    return run_json("plot", "crosstab", str(path), "-o", str(out), *opts)


def record(out):
    return json.loads(Path(f"{out}.crosstab.plot.provenance.json").read_text())


def row_names(fig):
    """The row names of a crosstab figure (its second axes holds them, dot style and heatmap alike)."""
    return [t.get_text() for t in fig.axes[1].get_yticklabels()]


def legends(fig):
    out = list(fig.legends)
    for ax in fig.axes:
        if ax.get_legend() is not None:
            out.append(ax.get_legend())
    return out


def pos(order, k):
    return list(order).index(k)


# ---------------------------------------------------------------- D. --size-scale log1p


def test_log1p_dot_area_and_legend(tmp_path, square, figs, run_json):
    out = tmp_path / "log"
    code, res = plot(run_json, square, out, "--style", "dot", "--size-scale", "log1p", "--size-s0", "2")
    assert code == 0, res
    fig = figs[-1]
    sc = fig.axes[0].collections[0]
    sizes = sc.get_sizes()
    (b,) = res["result"]["blocks"]
    d = table(SQUARE, KS, KS).set_index(["K_a", "K_b"])
    share = np.array([d.at[(a, c), "frac_of_a"] for a in b["rows"] for c in b["cols"]])
    # area ~ log(1 + share / 2%), a share of 100% the largest dot: the ratios of the drawn areas say so
    want = np.log1p(share / 0.02) / np.log1p(1 / 0.02)
    assert np.allclose(sizes / sizes.max(), want / want.max(), rtol=1e-6)
    # ... and not sqrt (the default)
    assert not np.allclose(sizes / sizes.max(), np.sqrt(share) / np.sqrt(share).max(), rtol=1e-3)
    # the size legend: round steps in % spanning the shares, drawn in the same scale, titled 'log scale'
    (leg,) = [lg for lg in legends(fig) if "share of row label" in lg.get_title().get_text()]
    assert leg.get_title().get_text() == "share of row label (log scale)"
    labels = [t.get_text() for t in leg.get_texts()]
    lo, hi = 100 * share.min(), 100 * share.max()
    steps = [float(t.rstrip("%")) for t in labels]
    assert labels == [f"{v:g}%" for v in steps] and steps == sorted(steps)
    assert steps[-1] <= hi and steps[0] >= lo and len(steps) >= 2
    ms = np.array([h.get_markersize() ** 2 for h in leg.legend_handles])      # points^2, as the dots
    leg_area = np.log1p(np.array(steps) / 100 / 0.02) / np.log1p(1 / 0.02)
    assert np.allclose(ms / ms[-1], leg_area / leg_area[-1], rtol=1e-6)
    # one dot of the legend has the area of a drawn dot of the same share
    s1 = sizes.max() * (np.log1p(steps[-1] / 100 / 0.02) / np.log1p(1 / 0.02)) / want.max()
    assert ms[-1] == pytest.approx(s1, rel=1e-6)
    prov = record(out)
    assert prov["params"]["size_scale"] == "log1p" and prov["params"]["size_s0"] == 2.0
    assert prov["params"]["size_ref"] == steps
    assert "log(1 + frac_of_a / 2.0%)" in prov["notes"]["dot_area"]
    assert "caption must say" in prov["notes"]["size_scale"]


def test_log1p_given_steps_and_checks(tmp_path, square, figs, run_json):
    code, res = plot(run_json, square, tmp_path / "a", "--style", "dot", "--size-scale", "log1p", "--size-ref",
                     "1,10,50", "--size-title", "share")
    assert code == 0, res
    (leg,) = [lg for lg in legends(figs[-1]) if lg.get_title().get_text() == "share"]
    assert [t.get_text() for t in leg.get_texts()] == ["1%", "10%", "50%"]
    code, res = plot(run_json, square, tmp_path / "b", "--style", "dot", "--size-scale", "log1p", "--size-s0", "0")
    assert code == 4 and "--size-s0" in res["message"]


def test_size_steps():
    assert P.size_steps([0.8, 3, 63]) == [1.0, 5.0, 20.0, 50.0]
    assert P.size_steps([0.05, 2, 99]) == [0.5, 1.0, 5.0, 20.0, 50.0]           # at most five, the largest
    assert P.size_steps([2, 4]) == [1.0, 5.0]                                      # widened to two
    assert P.size_steps([np.nan, 0]) is None


def test_sqrt_and_linear_unchanged_by_log1p_code():
    f = np.array([0.0, 0.01, 0.2, 1.0])
    assert np.allclose(P.dot_area_fraction(f, "sqrt"), np.sqrt(f))
    assert np.allclose(P.dot_area_fraction(f, "linear"), f)
    assert np.allclose(P.dot_area_fraction(f, "log1p", 0.01), np.log1p(f / 0.01) / np.log1p(100))


# ---------------------------------------------------------------- E. --row-share


def composition(path, roi="region", layer="progs"):
    fr = {1: 0.30, 2: 0.25, 3: 0.20, 4: 0.012, 5: 0.004}          # label 6 left out on purpose
    pd.DataFrame([{"roi": roi, "layer": layer, "K": k, "name": f"Label {k}", "color": "#888888", "mass": v * 1e4,
                   "n_molecules": 10000, "fraction": v, "coverage": 0.95} for k, v in fr.items()]
                 ).to_csv(path, sep="\t", index=False)
    return fr


def test_row_share_dot_style(tmp_path, square, figs, run_json):
    tot = SQUARE.sum()
    code, res = plot(run_json, square, tmp_path / "joint", "--style", "dot")            # default: joint, 1 decimal
    assert code == 0, res
    (b,) = res["result"]["blocks"]
    for k, t in zip(b["rows"], row_names(figs[-1])):
        assert t == f"{k}:Label {k} ({100 * SQUARE[KS.index(k)].sum() / tot:.1f}%)"
    for opt in (("--no-row-share",), ("--row-share", "none")):
        code, res = plot(run_json, square, tmp_path / "none", "--style", "dot", *opt)
        assert code == 0, res
        assert row_names(figs[-1]) == [f"{k}:Label {k}" for k in res["result"]["blocks"][0]["rows"]]
        assert res["result"]["blocks"][0]["row_share_source"] == "none"
        assert record(tmp_path / "none")["params"]["row_share"] == "none"
    comp = tmp_path / "c.composition.tsv"
    fr = composition(comp)
    out = tmp_path / "comp"
    code, res = plot(run_json, square, out, "--style", "dot", "--row-share", f"composition:{comp}")
    assert code == 0, res
    (b,) = res["result"]["blocks"]
    for k, t in zip(b["rows"], row_names(figs[-1])):
        assert t == (f"{k}:Label {k}" if k == 6 else f"{k}:Label {k} ({100 * fr[k]:.1f}%)")   # 6: not in the table
    assert b["row_share_shown"]["4"] == pytest.approx(0.012) and b["row_share_shown"]["6"] is None
    prov = record(out)
    assert prov["inputs"]["row_share_file"]["file"].endswith("c.composition.tsv")
    assert "sha256" in prov["inputs"]["row_share_file"]
    assert prov["notes"]["row_share"]["pct"]["1"] == pytest.approx(30.0)


def test_row_share_heatmap_and_bad_values(tmp_path, square, figs, run_json):
    code, res = plot(run_json, square, tmp_path / "h0")                                 # heatmap default: none
    assert code == 0, res
    assert all("%" not in t for t in row_names(figs[-1]))
    code, res = plot(run_json, square, tmp_path / "h1", "--row-share")                   # alone: joint, no decimal
    assert code == 0, res
    tot = SQUARE.sum()
    for k, t in zip(res["result"]["blocks"][0]["rows"], row_names(figs[-1])):
        assert t == f"{k}:Label {k} ({100 * SQUARE[KS.index(k)].sum() / tot:.0f}%)"
    comp = tmp_path / "c.composition.tsv"
    fr = composition(comp)
    code, res = plot(run_json, square, tmp_path / "h2", "--row-share", f"composition:{comp}")
    assert code == 0, res
    assert f"1:Label 1 ({100 * fr[1]:.0f}%)" in row_names(figs[-1])
    code, res = plot(run_json, square, tmp_path / "h3", "--row-share", "composition:" + str(tmp_path / "no.tsv"))
    assert code == 4
    other = tmp_path / "other.composition.tsv"
    composition(other, layer="cells")
    code, res = plot(run_json, square, tmp_path / "h4", "--row-share", f"composition:{other}")
    assert code == 4 and "no rows of layer progs" in res["message"]
    with pytest.raises(SystemExit) as e:
        from cartoagent import cli
        cli.main(["plot", "crosstab", str(square), "--row-share", "share"])
    assert e.value.code == 2


# ---------------------------------------------------------------- F. --cluster-on, --cluster-metric, --same-order


def square_frames():
    j = pd.DataFrame(SQUARE, index=KS, columns=KS)
    rs, cs, tot = SQUARE.sum(1), SQUARE.sum(0), SQUARE.sum()
    ex = np.outer(rs, cs) / tot
    return j, pd.DataFrame(np.log2((SQUARE + 0.5) / (ex + 0.5)), index=KS, columns=KS)


def test_matrix_order_cluster_on():
    j, l2 = square_frames()
    share_r, _ = P.matrix_order(j, "cluster")
    oe_r, _ = P.matrix_order(j, "cluster", log2oe=l2, cluster_on="log2oe")
    assert share_r != oe_r
    assert abs(pos(share_r, 4) - pos(share_r, 5)) > 1        # on the share, 4 sits among the abundant labels
    assert abs(pos(oe_r, 4) - pos(oe_r, 5)) == 1             # on log2oe, beside its enriched partner 5
    with pytest.raises(ValueError):
        P.matrix_order(j, "cluster", cluster_on="log2oe")    # needs the log2oe table


def test_matrix_order_metric():
    # rows with one pattern at two levels: euclidean groups by level, correlation by pattern
    l2 = pd.DataFrame([[0.1, 0.2, 0.3, 0.4], [3.0, 3.1, 3.2, 3.3], [0.4, 0.3, 0.2, 0.1], [3.3, 3.2, 3.1, 3.0]],
                      index=list("abcd"), columns=[1, 2, 3, 4])
    j = pd.DataFrame(np.ones((4, 4)), index=list("abcd"), columns=[1, 2, 3, 4])
    eu, _ = P.matrix_order(j, "cluster", log2oe=l2, cluster_on="log2oe", vlim=10)
    co, _ = P.matrix_order(j, "cluster", log2oe=l2, cluster_on="log2oe", metric="correlation", vlim=10)
    assert {frozenset(eu[:2]), frozenset(eu[2:])} == {frozenset("ac"), frozenset("bd")}
    assert {frozenset(co[:2]), frozenset(co[2:])} == {frozenset("ab"), frozenset("cd")}
    # a constant row has no correlation: still ordered, no error
    j0 = pd.DataFrame([[1.0, 1.0, 1.0], [1.0, 5.0, 9.0], [9.0, 5.0, 1.0]], index=[1, 2, 3], columns=[1, 2, 3])
    r, _ = P.matrix_order(j0, "cluster", metric="correlation")
    assert sorted(r) == [1, 2, 3]


def test_matrix_order_same_order():
    j, l2 = square_frames()
    for how in P.ORDERS:
        r, c = P.matrix_order(j, how, log2oe=l2, cluster_on="log2oe", same_order=True)
        assert r == c and sorted(r) == KS
    jt = j.loc[:, [3, 1, 2, 6, 5, 4]]                          # columns in another order: the same labels
    assert P.matrix_order(jt, "cluster", same_order=True)[0] == P.matrix_order(j, "cluster", same_order=True)[0]
    with pytest.raises(ValueError, match="same labels"):
        P.matrix_order(j.drop(columns=[6]), "cluster", same_order=True)


@pytest.mark.filterwarnings("error")
def test_matrix_order_odd_tables():
    """Ties, constant and empty rows, NaN and infinite values, one row, one column: every way of ordering gives
    each label once, the same order twice, and no warning."""
    k = [1, 2, 3, 4]

    def df(a, i=k, c=k):
        return pd.DataFrame(np.asarray(a, dtype=float), index=i, columns=c)
    nan = np.nan
    cases = {
        "ties": (df(np.ones((4, 4))), df(np.zeros((4, 4)))),
        "identical rows": (df([[1, 2, 3, 4]] * 4), df([[0.5, -0.5, 1, 0]] * 4)),
        "constant rows": (df([[1, 1, 1, 1], [5, 5, 5, 5], [1, 2, 3, 4], [4, 3, 2, 1]]),
                          df([[0, 0, 0, 0], [2, 2, 2, 2], [1, 2, 3, 4], [4, 3, 2, 1]])),
        "empty row and column": (df([[0, 0, 0, 0], [0, 5, 5, 5], [0, 2, 3, 4], [0, 3, 2, 1]]),
                                 df([[nan] * 4, [nan, 2, 2, 2], [nan, 2, 3, 4], [nan, 3, 2, 1]])),
        "log2oe all NaN": (df(np.arange(16).reshape(4, 4) + 1), df(np.full((4, 4), nan))),
        "log2oe infinite": (df(np.arange(16).reshape(4, 4) + 1),
                            df([[np.inf, -np.inf, 1, 2], [0, 1, 2, 3], [1, 1, 1, 1], [3, 2, 1, 0]])),
        "joint NaN": (df([[nan, 1, 2, 3], [1, 2, 3, 4], [2, 3, 4, 5], [3, 4, 5, 6]]), df(np.zeros((4, 4)))),
        "one row": (df([[1, 2, 3, 4]], [7]), df([[0, 1, -1, 2]], [7])),
        "one column": (df([[1], [2], [3]], [1, 2, 3], [9]), df([[1], [0], [-1]], [1, 2, 3], [9])),
        "one cell": (df([[3]], [7], [7]), df([[0]], [7], [7])),
        "log2oe of fewer labels": (df(np.arange(16).reshape(4, 4) + 1), df([[1, 2], [3, 4]], [1, 2], [1, 2])),
    }
    for name, (j, l2) in cases.items():
        square_table = set(j.index) == set(j.columns)
        for how in P.ORDERS:
            for on in P.CLUSTER_ON:
                for metric in P.CLUSTER_METRICS:
                    for same in ((False, True) if square_table else (False,)):
                        kw = dict(log2oe=l2, cluster_on=on, metric=metric, same_order=same)
                        r, c = P.matrix_order(j, how, **kw)
                        what = (name, how, on, metric, same)
                        assert sorted(r) == sorted(j.index) and sorted(c) == sorted(j.columns), what
                        assert (r, c) == P.matrix_order(j, how, **kw), what
                        assert not same or r == c, what
    # ties keep the table's own order
    j = df(np.ones((4, 4)), [3, 1, 4, 2], [2, 4, 1, 3])
    assert P.matrix_order(j, "mass") == ([3, 1, 4, 2], [2, 4, 1, 3])
    assert P.matrix_order(j, "cluster") == ([3, 1, 4, 2], [2, 4, 1, 3])


def test_cmd_cluster_on_log2oe(tmp_path, square, run_json):
    rows = {}
    for on in ("share", "log2oe"):
        for style in ("heatmap", "dot"):
            out = tmp_path / f"{on}-{style}"
            code, res = plot(run_json, square, out, "--style", style, "--order", "cluster", "--cluster-on", on,
                             "--vlim", "4", "--vmax", "4")
            assert code == 0, res
            rows[on, style] = res["result"]["blocks"][0]["rows"]
    for style in ("heatmap", "dot"):
        assert abs(pos(rows["share", style], 4) - pos(rows["share", style], 5)) > 1
        assert abs(pos(rows["log2oe", style], 4) - pos(rows["log2oe", style], 5)) == 1
    prov = record(tmp_path / "log2oe-dot")
    assert prov["params"]["cluster_on"] == "log2oe" and "cluster_metric" not in prov["params"]
    assert "cluster_on" not in record(tmp_path / "share-dot")["params"]          # the default: as before
    code, res = plot(run_json, square, tmp_path / "m", "--style", "heatmap", "--order", "cluster",
                     "--cluster-metric", "correlation")
    assert code == 0 and record(tmp_path / "m")["params"]["cluster_metric"] == "correlation"


def test_cmd_same_order(tmp_path, square, figs, run_json):
    for style, order in (("heatmap", "cluster"), ("heatmap", "diagonal"), ("dot", None), ("dot", "cluster")):
        opts = ["--style", style, "--same-order"] + (["--order", order] if order else [])
        code, res = plot(run_json, square, tmp_path / f"{style}-{order}", *opts)
        assert code == 0, res
        (b,) = res["result"]["blocks"]
        assert b["rows"] == b["cols"] and sorted(b["rows"]) == KS
        fig = figs[-1]
        cnames = [t.get_text() for t in fig.axes[2].get_xticklabels()]
        assert [n.split(":")[0] for n in cnames] == [str(k) for k in b["rows"]]
    # a table that is not symmetric: without it, the dot style puts the columns beside their partner, not in the
    # rows' order; with it, the columns take the rows' order (rows by mass)
    asym = SQUARE.copy()
    asym[5, 0], asym[0, 4] = 400.0, 300.0
    t = tmp_path / "asym.crosstab.tsv"
    table(asym, KS, KS).to_csv(t, sep="\t", index=False)
    code, res = plot(run_json, t, tmp_path / "free", "--style", "dot")
    (b,) = res["result"]["blocks"]
    assert b["rows"] != b["cols"] and sorted(b["rows"]) == sorted(b["cols"])
    code, res = plot(run_json, t, tmp_path / "tied", "--style", "dot", "--same-order")
    assert res["result"]["blocks"][0]["rows"] == res["result"]["blocks"][0]["cols"] == b["rows"]
    # an explicit --cols list gives the order to the rows too
    code, res = plot(run_json, square, tmp_path / "given", "--style", "dot", "--same-order", "--cols", "6,5,4,3,2,1")
    assert code == 0 and res["result"]["blocks"][0]["rows"] == [6, 5, 4, 3, 2, 1]
    # the rows and columns shown are not the same labels: a plain message, exit 4
    code, res = plot(run_json, square, tmp_path / "bad", "--same-order", "--rows", "1,2,3", "--cols", "1,2,4")
    assert code == 4
    assert "only in the rows: [3], only in the columns: [4]" in res["message"]
    t = tmp_path / "ab.crosstab.tsv"
    table(SQUARE[:, :4], KS, [10, 11, 12, 13], layer_b="cells").to_csv(t, sep="\t", index=False)
    code, res = plot(run_json, t, tmp_path / "ab", "--style", "dot", "--same-order")
    assert code == 4 and "same labels" in res["message"]


# ---------------------------------------------------------------- the defaults: pixels as before


def head_package(dest):
    """The cartoagent package of the last commit, unpacked under dest (None when git cannot give it)."""
    if not shutil.which("git"):
        return None
    dest.mkdir(parents=True, exist_ok=True)
    tar = dest / "head.tar"
    r = subprocess.run(["git", "-C", str(REPO), "archive", "-o", str(tar), "HEAD", "cartoagent"],
                       capture_output=True)
    if r.returncode != 0:
        return None
    with tarfile.open(tar) as tf:
        tf.extractall(dest, filter="data")
    # cartoagent-lite is a submodule, so `git archive` leaves it out; the package of the last commit imports it at
    # start. Give it this checkout's lite/ (a link), as a real checkout has.
    lite = REPO / "lite"
    if (lite / "cartoagent_lite").is_dir() and not (dest / "lite").exists():
        (dest / "lite").symlink_to(lite, target_is_directory=True)
    return dest


DEFAULT_RUNS = {
    "heatmap": [],
    "heatmap-share-cluster": ["--row-share", "--order", "cluster"],
    "heatmap-log2oe": ["--value", "log2oe", "--order", "mass"],
    "dot": ["--style", "dot"],
    "dot-bars-others": ["--style", "dot", "--bars", "top,right", "--others", "--coverage", "--min-share", "0.02"],
    "dot-cluster-linear": ["--style", "dot", "--order", "cluster", "--size-scale", "linear"],
    "dot-diagonal-ref": ["--style", "dot", "--order", "diagonal", "--size-ref", "2,30"],
}


def test_defaults_pixel_identical_to_head(tmp_path):
    head = head_package(tmp_path / "head")
    if head is None:
        pytest.skip("git archive HEAD is not available here")
    sys.path.insert(0, str(Path(__file__).parent))
    from test_plot_core_ext import crosstab_block
    sys.path.pop(0)
    t = tmp_path / "x.crosstab.tsv"
    crosstab_block().to_csv(t, sep="\t", index=False)
    s = tmp_path / "sq.crosstab.tsv"
    table(SQUARE, KS, KS).to_csv(s, sep="\t", index=False)
    for which, root in (("head", head), ("now", REPO)):
        env = dict(os.environ, PYTHONPATH=str(root), MPLBACKEND="Agg")
        for name, opts in DEFAULT_RUNS.items():
            for src in (t, s):
                out = tmp_path / which / f"{name}-{src.stem.split('.')[0]}"
                r = subprocess.run([sys.executable, "-P", "-m", "cartoagent", "plot", "crosstab", str(src),
                                    *opts, "-o", str(out)], env=env, capture_output=True, text=True)
                assert r.returncode == 0, (which, name, r.stderr[-2000:])
    for name in DEFAULT_RUNS:
        for stem in ("x", "sq"):
            a = np.asarray(Image.open(tmp_path / "head" / f"{name}-{stem}.crosstab.png").convert("RGBA"))
            b = np.asarray(Image.open(tmp_path / "now" / f"{name}-{stem}.crosstab.png").convert("RGBA"))
            assert a.shape == b.shape and (a == b).all(), f"{name} on {stem}: the picture changed"
