"""`cartoagent plot neighbours`, the options added after the first figures were built: --style heatmap (also from a
pairs table), the diagonal of `coloc --self`, --mark ci | agree, --lower, --summary median, --size-scale log1p,
--cluster-on / --cluster-metric, the window count of a --by-roi panel, and "draft names" for the Catalog's
AI-generated names.

Offline, on small tables written here: five labels in three regions, with folds chosen by hand. What was drawn is
read from the figure (every cell, frame and mark carries a `gid`) and from the table written beside it.
"""

import json
import math

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX, plotting as P
from cartoagent.commands._plot import coloc as PC, neighbours as NB

LABELS = ["0", "1", "2", "3", "4"]
SHARE = dict(zip(LABELS, (0.40, 0.30, 0.15, 0.10, 0.05)))
ROIS = ["R1", "R2", "R3"]
WINDOWS = {"R1": 14, "R2": 9, "R3": 1}
# fold of each pair per region (R1, R2, R3); pairs not listed are x1 everywhere
FOLDS = {("0", "1"): (3.0, 2.0, 2.5), ("2", "3"): (0.4, 0.5, 0.3), ("0", "2"): (2.0, 0.5, 1.5),
         ("1", "4"): (1.6, 1.2, 0.9), ("3", "4"): (1.0, 4.0, 4.0)}
SELF = {"0": 5.0, "1": 2.0, "2": 1.0, "3": 0.5, "4": 3.0}
UNSUPPORTED = {("R2", "1", "4"), ("R3", "1", "4")}          # too few pairs for a fold in two regions
NO_INTERVAL_CALL = {("0", "2")}                             # its interval spans x1


def fold_of(a, b, i):
    return FOLDS.get((a, b), FOLDS.get((b, a), (1.0, 1.0, 1.0)))[i]


def contacts(own=False, mode="soft", scale=1.0, rois=ROIS):
    """A contacts table as `cartoagent coloc --contacts-table` writes it. own: with the rows of `coloc --self`.
    scale: every cross-label fold is taken to this power (another table of the same regions, for --lower)."""
    rows = []
    for i, roi in enumerate(ROIS):
        if roi not in rois:
            continue
        obs = {(a, b): 1e5 * (i + 1) * SHARE[a] * SHARE[b] * (fold_of(a, b, i) ** scale if a != b else 4 * SELF[a])
               for a in LABELS for b in LABELS}
        total = {a: sum(obs[(a, b)] for b in LABELS) for a in LABELS}
        for a in LABELS:
            for b in LABELS:
                f = fold_of(a, b, i) ** scale if a != b else (SELF[a] if own else np.nan)
                sup = 0 if (roi, min(a, b), max(a, b)) in UNSUPPORTED else 1
                wide = (min(a, b), max(a, b)) in NO_INTERVAL_CALL or f == 1.0
                r = {"roi": roi, "a": a, "b": b, "name_a": f"L{a}", "name_b": f"L{b}", "radius": "15",
                     "obs": obs[(a, b)], "row_total": total[a], "row_share": obs[(a, b)] / total[a],
                     "exp": obs[(a, b)] / f if f == f else np.nan, "fold": f,
                     "log2fold": math.log2(f) if f == f else np.nan,
                     "ci_lo": (f * (0.4 if wide else 0.9)) if f == f else np.nan,
                     "ci_hi": (f * (2.6 if wide else 1.1)) if f == f else np.nan,
                     "n_windows": WINDOWS[roi], "windows_used": WINDOWS[roi],
                     "supported": sup if f == f else np.nan, "ci_reliable": 1, "share_a": SHARE[a],
                     "share_b": SHARE[b], "mode": mode, "expect": "qi", "layer": "L"}
                if own:
                    r["null"] = "labelling" if a == b else "qi"
                rows.append(r)
    return pd.DataFrame(rows)


def pairs(ct):
    """The pairs table of a contacts table: one row per pair (a before b), and the self rows; no shares."""
    p = ct[ct["a"] <= ct["b"]]
    p = p[(p["a"] != p["b"]) | p["fold"].notna()]
    return p.drop(columns=["row_total", "row_share"])


def write(tmp_path, name, table):
    path = tmp_path / name
    table.to_csv(path, sep="\t", index=False, float_format="%.8g")
    return str(path)


@pytest.fixture
def seen(monkeypatch):
    """What the last figure drew: {cells: {(panel, a, b): (kind, facecolor, radius or None)}, frames, marks: sets
    of (panel, a, b), texts: every text on it, mark_r: radius of a mark in mm}."""
    out = {}
    real = NB.draw

    def spy(*a, **kw):
        fig, W, H, info = real(*a, **kw)
        cells, frames, marks, mark_r, shapes = {}, set(), set(), None, set()
        for patch in fig.axes[0].patches:
            gid = patch.get_gid() or ""
            part = gid.split(":")
            if part[0] == "cell":
                cells[(int(part[1]), part[2], part[3])] = (part[4], patch.get_facecolor(),
                                                           getattr(patch, "radius", None))
            elif part[0] == "frame":
                frames.add((int(part[1]), part[2], part[3]))
            elif part[0] == "mark":
                marks.add((int(part[1]), part[2], part[3]))
                shapes.add(type(patch).__name__)
                xy = patch.get_path().vertices if not hasattr(patch, "radius") else None
                mark_r = patch.radius if xy is None else float(np.ptp(patch.get_xy()[:, 0])) / 2
        out.clear()
        out.update(cells=cells, frames=frames, marks=marks, mark_r=mark_r, info=info, size=(W, H),
                   mark_shapes=shapes, fig=fig,
                   titles={t.get_text(): t for t in fig.axes[0].texts
                           if (t.get_gid() or "").startswith("panel-title:")},
                   texts=[t.get_text() for ax in fig.axes for t in ax.texts])
        return fig, W, H, info
    monkeypatch.setattr(NB, "draw", spy)
    return out


def drawn(prefix):
    return pd.read_csv(f"{prefix}.neighbours.tsv", sep="\t", dtype={"a": str, "b": str, "band": str})


def cell(d, a, b, panel=None):
    r = d[(d["a"] == a) & (d["b"] == b)]
    if panel is not None:
        r = r[r["panel"] == panel]
    assert len(r) == 1
    return r.iloc[0]


def same_color(c, log2fold):
    return np.allclose(c, PC.fold_color(log2fold), atol=1e-6)


# these tests pin the figure with everything written on it (--layout full); the plain default figure and the
# same options on it are in tests/test_plot_neighbours_plain.py
BASE = ("--band", "15", "--order", "given", "--min-share", "0", "--layout", "full")


# ---------------------------------------------------------------------------------------------- heatmap

def test_heatmap_fills_cells_with_the_fold_and_draws_no_sizes(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    out = tmp_path / "h"
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "--style", "heatmap", "-o", str(out))
    assert code == 0, p
    assert p["result"]["style"] == "heatmap" and p["result"]["size_max"] is None
    assert len(seen["cells"]) == 25 and all(r is None for _, _, r in seen["cells"].values())   # rectangles, no dots
    kind, color, _ = seen["cells"][(0, "0", "1")]
    assert kind == "dot" and same_color(color, math.log2(3.0))
    assert same_color(seen["cells"][(0, "1", "0")][1], math.log2(3.0))                       # the same both ways
    assert same_color(seen["cells"][(0, "2", "3")][1], math.log2(0.4))
    assert seen["cells"][(0, "0", "0")][0] == "self"                                         # no fold: darker grey
    from matplotlib.colors import to_rgb
    assert np.allclose(seen["cells"][(0, "0", "0")][1][:3], to_rgb(NB.SELF_FC))
    assert "share of the row label's neighbours" not in seen["texts"]                        # no size key
    assert "the fold of the pair" in " ".join(seen["texts"])
    d = drawn(out)
    assert set(d["kind"]) == {"fold", "self"} and cell(d, "0", "1")["fold"] == pytest.approx(3.0)
    cap = (tmp_path / "h.neighbours.caption.md").read_text()
    assert "Cell colour: fold over chance" in cap and "Dot size" not in cap and "without its interval" in cap
    # a cell with too few pairs is grey with a slash, not a colour
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R2", "--style", "heatmap", "-o", str(out))
    assert code == 0 and seen["cells"][(0, "1", "4")][0] == "unsupported"
    assert not same_color(seen["cells"][(0, "1", "4")][1], math.log2(1.2))
    assert "too few pairs for a fold" in " ".join(seen["texts"])


def test_a_pairs_table_draws_as_a_heatmap_and_not_as_dots(run_json, tmp_path, seen):
    ct = contacts(own=True)
    pr = write(tmp_path, "t.pairs.tsv", pairs(ct))
    assert NB.table_kind(pairs(ct).columns) == "pairs" and NB.table_kind(ct.columns) == "contacts"
    assert NB.table_kind(["roi", "a"]) is None
    code, p = run_json("plot", "neighbours", pr, *BASE, "--roi", "R1", "-o", str(tmp_path / "x"))
    assert code == 4 and "pairs table" in p["message"] and "--style heatmap" in p["message"]
    assert "--contacts-table" in p["message"]
    code, p = run_json("plot", "neighbours", pr, *BASE, "--roi", "R1", "--style", "heatmap", "-o",
                       str(tmp_path / "x"))
    assert code == 0, p
    assert same_color(seen["cells"][(0, "0", "1")][1], math.log2(3.0))
    assert same_color(seen["cells"][(0, "1", "0")][1], math.log2(3.0))          # mirrored from the one row
    assert same_color(seen["cells"][(0, "4", "4")][1], math.log2(3.0)) and (0, "4", "4") in seen["frames"]
    d = drawn(tmp_path / "x")
    assert d["row_share"].isna().all() and len(d) == 25
    rec = json.loads((tmp_path / "x.neighbours.plot.provenance.json").read_text())
    assert rec["params"]["table_kind"] == "pairs" and rec["params"]["style"] == "heatmap"
    # the regions put together: the fold of the summed pairs, the same from either kind of table
    code, p = run_json("plot", "neighbours", pr, *BASE, "--style", "heatmap", "-o", str(tmp_path / "y"))
    code2, _ = run_json("plot", "neighbours", write(tmp_path, "t.contacts.tsv", ct), *BASE, "--style", "heatmap",
                        "-o", str(tmp_path / "z"))
    assert code == 0 and code2 == 0
    a, b = drawn(tmp_path / "y"), drawn(tmp_path / "z")
    assert np.allclose(a["fold"], b["fold"], rtol=1e-6, equal_nan=True) and list(a["kind"]) == list(b["kind"])
    # sharing a pairs table with a contacts table in one figure is refused; so is clustering on shares it lacks
    code, p = run_json("plot", "neighbours", pr, str(tmp_path / "t.contacts.tsv"), "--style", "heatmap", "-o",
                       str(tmp_path / "w"))
    assert code == 4 and "two kinds" in p["message"]
    code, p = run_json("plot", "neighbours", pr, "--band", "15", "--style", "heatmap", "--order", "cluster",
                       "--cluster-on", "share", "-o", str(tmp_path / "w"))
    assert code == 4 and "no shares" in p["message"]


# ---------------------------------------------------------------------------------------------- the diagonal

@pytest.mark.parametrize("style", ["dot", "heatmap"])
def test_the_diagonal_of_a_self_table_is_drawn_with_its_fold_in_a_frame(run_json, tmp_path, seen, style):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    plain = write(tmp_path, "p.contacts.tsv", contacts())
    args = ("plot", "neighbours", ct, *BASE, "--roi", "R1", "--style", style)
    code, p = run_json(*args, "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert p["result"]["diagonal_null"] == "labelling"
    assert seen["frames"] == {(0, k, k) for k in LABELS}
    for k in LABELS:
        kind, color, _ = seen["cells"][(0, k, k)]
        assert kind == "self fold" and same_color(color, math.log2(SELF[k]))
    key = " ".join(seen["texts"])
    assert "a label next to itself, against another null" in key and "shuffled over the occupied pixels" in key
    d = drawn(tmp_path / "a")
    diag = d[d["a"] == d["b"]]
    assert set(diag["kind"]) == {"self fold"} and set(diag["null"]) == {"labelling"}
    assert set(d[d["a"] != d["b"]]["null"]) == {"qi"}
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "another null than the other cells" in cap and "null 'labelling'" in cap
    assert "not on the scale of the other cells" in cap
    # --diagonal blank: as a table without the rows
    code, p = run_json(*args, "--diagonal", "blank", "-o", str(tmp_path / "b"))
    assert code == 0 and not seen["frames"] and seen["cells"][(0, "0", "0")][0] == "self"
    code, p = run_json("plot", "neighbours", plain, *BASE, "--roi", "R1", "--style", style, "-o", str(tmp_path / "c"))
    assert code == 0 and not seen["frames"]
    assert (tmp_path / "b.neighbours.png").read_bytes() == (tmp_path / "c.neighbours.png").read_bytes()
    assert "null" not in drawn(tmp_path / "c").columns
    # asking for the fold of a table that has none says how to get it
    code, p = run_json("plot", "neighbours", plain, *BASE, "--roi", "R1", "--diagonal", "self", "-o",
                       str(tmp_path / "d"))
    assert code == 4 and "--self" in p["message"]


# ---------------------------------------------------------------------------------------------- marks

@pytest.mark.parametrize("style", ["dot", "heatmap"])
def test_mark_ci_marks_the_cells_whose_interval_excludes_one(run_json, tmp_path, seen, style):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "--style", style, "--mark", "ci",
                       "--cell-mm", "2.4", "-o", str(tmp_path / "a"))
    assert code == 0, p
    t = contacts(own=True)
    t = t[t["roi"] == "R1"]
    want = {(0, r.a, r.b) for r in t.itertuples() if r.ci_lo > 1 or r.ci_hi < 1}
    assert seen["marks"] == want and (0, "0", "1") in want and (0, "0", "2") not in want and (0, "0", "4") not in want
    assert (0, "0", "0") in want and (0, "2", "2") not in want                  # the diagonal has its interval too
    assert p["result"]["marks"] == len(want)
    assert 2 * seen["mark_r"] >= 0.4                                             # mm across, in 2.4 mm cells
    assert "95% window interval excludes ×1" in " ".join(seen["texts"])
    d = drawn(tmp_path / "a")
    assert {(0, a, b) for a, b in zip(d[d["mark"]]["a"], d[d["mark"]]["b"])} == want
    # a dot in a heatmap cell; in the dot plot the cell's corner, which cannot be taken for one of the dots
    assert seen["mark_shapes"] == ({"Circle"} if style == "heatmap" else {"Polygon"})
    sign = "Black dot" if style == "heatmap" else "Black top right corner of a cell"
    assert f"{sign}: the 95% window interval of the cell excludes ×1" in (
        tmp_path / "a.neighbours.caption.md").read_text()
    assert ("black dot: " if style == "heatmap" else "black corner: ") in " ".join(seen["texts"])
    # regions put together have no interval
    code, p = run_json("plot", "neighbours", ct, *BASE, "--style", style, "--mark", "ci", "-o", str(tmp_path / "b"))
    assert code == 4 and "no interval" in p["message"] and "--by-roi" in p["message"]
    assert "--summary median --mark agree" in p["message"]
    # one panel per region keeps them
    code, p = run_json("plot", "neighbours", ct, *BASE, "--by-roi", "--style", style, "--mark", "ci", "-o",
                       str(tmp_path / "c"))
    assert code == 0 and {m[0] for m in seen["marks"]} == {0, 1, 2}
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "--mark", "agree", "-o", str(tmp_path / "d"))
    assert code == 4 and "--summary median" in p["message"]


# ---------------------------------------------------------------------------------------------- two triangles

def test_lower_puts_a_second_table_below_the_diagonal(run_json, tmp_path, seen):
    soft = write(tmp_path, "t.soft.contacts.tsv", contacts(own=True))
    hard = write(tmp_path, "t.hard.pairs.tsv", pairs(contacts(mode="hard", scale=0.5)))
    out = tmp_path / "a"
    code, p = run_json("plot", "neighbours", soft, *BASE, "--roi", "R1", "--style", "heatmap", "--lower", hard,
                       "-o", str(out))
    assert code == 0, p
    assert same_color(seen["cells"][(0, "0", "1")][1], math.log2(3.0))            # above: the first table
    assert same_color(seen["cells"][(0, "1", "0")][1], 0.5 * math.log2(3.0))      # below: the second
    assert same_color(seen["cells"][(0, "3", "2")][1], 0.5 * math.log2(0.4))
    assert seen["cells"][(0, "0", "0")][0] == "self fold"                         # the diagonal: the first table
    notes = " ".join(seen["texts"])
    assert "Above the diagonal: soft labels; below it: hard labels." in notes
    assert "soft labels above the diagonal, hard labels below" in notes           # the title
    d = drawn(out)
    assert cell(d, "0", "1")["triangle"] == "upper" and cell(d, "0", "1")["table"] == "t.soft.contacts.tsv"
    assert cell(d, "1", "0")["triangle"] == "lower" and cell(d, "1", "0")["table"] == "t.hard.pairs.tsv"
    assert cell(d, "1", "0")["fold"] == pytest.approx(3.0 ** 0.5) and cell(d, "2", "2")["triangle"] == "diagonal"
    assert len(d) == 25
    rec = json.loads((tmp_path / "a.neighbours.plot.provenance.json").read_text())
    assert rec["inputs"]["lower"]["file"] == hard and rec["params"]["triangles"] == ["soft labels", "hard labels"]
    # both tables are hashed in the Record, and the table says which mode each half is
    import hashlib
    assert rec["inputs"]["lower"]["sha256"] == hashlib.sha256(open(hard, "rb").read()).hexdigest()
    assert rec["inputs"]["files"][0]["sha256"] == hashlib.sha256(open(soft, "rb").read()).hexdigest()
    assert cell(d, "1", "0")["mode"] == "hard" and cell(d, "0", "1")["mode"] == "soft"
    assert "below the diagonal that of hard labels" in (tmp_path / "a.neighbours.caption.md").read_text()
    # dots are refused, with the reason; so are rows and columns that differ, and a table of other regions
    code, p = run_json("plot", "neighbours", soft, *BASE, "--roi", "R1", "--lower", hard, "-o", str(out))
    assert code == 4 and "--style heatmap" in p["message"] and "share of its row" in p["message"]
    code, p = run_json("plot", "neighbours", soft, "--band", "15", "--roi", "R1", "--style", "heatmap", "--rows",
                       "0,1", "--cols", "2,3", "--lower", hard, "-o", str(out))
    assert code == 4 and "same labels" in p["message"]
    other = write(tmp_path, "o.pairs.tsv", pairs(contacts(rois=["R2"])))
    code, p = run_json("plot", "neighbours", soft, *BASE, "--roi", "R1", "--style", "heatmap", "--lower", other,
                       "-o", str(out))
    assert code == 4 and "no region R1" in p["message"]


# ---------------------------------------------------------------------------------------------- median

def test_summary_median_counts_every_region_once(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    out = tmp_path / "m"
    code, p = run_json("plot", "neighbours", ct, *BASE, "--summary", "median", "--mark", "agree", "-o", str(out))
    assert code == 0, p
    d = drawn(out)
    for (a, b), folds in FOLDS.items():
        r = cell(d, a, b)
        sup = [f for roi, f in zip(ROIS, folds) if (roi, a, b) not in UNSUPPORTED]
        med = float(np.median(sup))
        assert r["fold"] == pytest.approx(med, rel=1e-6) and r["n_supported"] == len(sup), (a, b)
        agree = sum(1 for f in sup if np.sign(math.log2(f)) == np.sign(math.log2(med)))
        assert r["n_agree"] == agree
        assert bool(r["agree"]) == (agree >= max(3, CX.needed(len(sup), CX.CALL_SHARE))), (a, b)
        assert cell(d, b, a)["fold"] == pytest.approx(med, rel=1e-6)
    assert cell(d, "0", "1")[["n_supported", "n_agree"]].tolist() == [3, 3] and bool(cell(d, "0", "1")["mark"])
    # two of three regions on the median's side say nothing: the median is always on the side of the majority
    assert cell(d, "0", "2")[["n_supported", "n_agree"]].tolist() == [3, 2] and not bool(cell(d, "0", "2")["mark"])
    assert cell(d, "1", "4")["n_supported"] == 1 and not bool(cell(d, "1", "4")["mark"])     # one region is not two
    assert cell(d, "3", "4")[["n_supported", "n_agree"]].tolist() == [3, 2]                  # x1, x4, x4
    assert (0, "0", "1") in seen["marks"] and (0, "1", "4") not in seen["marks"]
    assert seen["marks"] == {(0, a, b) for a, b in zip(d[d["mark"]]["a"], d[d["mark"]]["b"])}
    # the share is the median of the regions' shares
    t = contacts()
    one = t[(t["a"] == "0") & (t["b"] == "1")]["row_share"]
    assert cell(d, "0", "1")["row_share"] == pytest.approx(float(one.median()), rel=1e-6)
    cap = (tmp_path / "m.neighbours.caption.md").read_text()
    assert "3 regions (R1, R2, R3), every region counting once" in cap and "median over the regions" in cap
    assert "at least 2/3 of the regions" in cap and "n_supported" in cap
    assert json.loads((tmp_path / "m.neighbours.plot.provenance.json").read_text())["params"]["summary"] == "median"
    # the default sums the pairs, so the largest region weighs most: another number for a pair that differs
    code, p = run_json("plot", "neighbours", ct, *BASE, "-o", str(tmp_path / "s"))
    s = drawn(tmp_path / "s")
    w = np.array([1.0, 2.0, 3.0])                         # the regions' numbers of pairs
    obs = w * np.array(FOLDS[("0", "2")])
    assert cell(s, "0", "2")["fold"] == pytest.approx(obs.sum() / w.sum(), rel=1e-6)
    assert cell(d, "0", "2")["fold"] == pytest.approx(1.5) and "n_supported" not in s.columns


# ---------------------------------------------------------------------------------------------- log sizes

def test_size_scale_log1p_draws_dots_and_key_in_one_scale(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    out = tmp_path / "l"
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "--size-scale", "log1p", "--size-max", "1",
                       "--size-s0", "2", "-o", str(out))
    assert code == 0, p
    d = drawn(out)
    dmax = seen["info"]["dot_max_mm"]
    for a, b in (("0", "0"), ("0", "1"), ("4", "3"), ("2", "0")):
        share = cell(d, a, b)["row_share"]
        area = math.log1p(share / 0.02) / math.log1p(1 / 0.02)
        assert seen["cells"][(0, a, b)][2] == pytest.approx(dmax / 2 * math.sqrt(area), rel=1e-6)
        # the same rule as `plot crosstab --size-scale log1p`
        assert area == pytest.approx(float(P.dot_area_fraction(share, "log1p", 0.02)))
    assert seen["info"]["size_key"][-1] == "100%" and all(s.endswith("%") for s in seen["info"]["size_key"])
    assert seen["info"]["size_steps"] == sorted(seen["info"]["size_steps"]) and len(seen["info"]["size_steps"]) >= 3
    assert "share of the row label's neighbours (logarithmic)" in seen["texts"]
    cap = (tmp_path / "l.neighbours.caption.md").read_text()
    assert "log(1 + share / 2%)" in cap and "logarithmic scale" in cap
    rec = json.loads((tmp_path / "l.neighbours.plot.provenance.json").read_text())
    assert rec["params"]["size_scale"] == "log1p" and rec["params"]["size_s0_pct"] == 2.0
    # a share ten times larger is far less than ten times the area, unlike the linear scale
    assert NB.dot_mm(0.5, 1, 1, "log1p", 0.01) ** 2 / NB.dot_mm(0.05, 1, 1, "log1p", 0.01) ** 2 < 2.5
    assert NB.dot_mm(0.5, 1, 1, "linear") ** 2 / NB.dot_mm(0.05, 1, 1, "linear") ** 2 == pytest.approx(10)
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "--size-scale", "log1p", "--size-s0", "0",
                       "-o", str(out))
    assert code == 4 and "--size-s0" in p["message"]


def test_size_options_have_the_names_and_defaults_of_plot_crosstab():
    import argparse
    from cartoagent import cli
    parser = cli.build_parser() if hasattr(cli, "build_parser") else None
    if parser is None:
        pytest.skip("no parser builder to compare the two commands with")
    plot = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices["plot"]
    sub = next(a for a in plot._actions if isinstance(a, argparse._SubParsersAction)).choices
    opts = {name: {o: a for a in sub[name]._actions for o in a.option_strings} for name in ("neighbours", "crosstab")}
    for name in ("neighbours", "crosstab"):
        assert "log1p" in opts[name]["--size-scale"].choices
        assert opts[name]["--size-s0"].default == 1.0 and opts[name]["--size-s0"].metavar == "PCT"


# ---------------------------------------------------------------------------------------------- cluster

def test_cluster_on_fold_or_share_and_the_metric():
    """Folds put 0 with 1 and 2 with 3; shares put 0 with 2 and 1 with 3."""
    labs = ["0", "1", "2", "3"]
    fold = {("0", "1"): 3.0, ("2", "3"): 3.0, ("0", "2"): 0.4, ("1", "3"): 0.4, ("0", "3"): 0.6, ("1", "2"): 0.6}
    share = {"0": [0.4, 0.1, 0.4, 0.1], "2": [0.4, 0.1, 0.4, 0.1], "1": [0.1, 0.4, 0.1, 0.4],
             "3": [0.1, 0.4, 0.1, 0.4]}
    rows = []
    for a in labs:
        for j, b in enumerate(labs):
            f = fold.get((a, b), fold.get((b, a), np.nan))
            rows.append({"a": a, "b": b, "share": share[a][j], "log2fold": math.log2(f) if f == f else np.nan,
                         "self": a == b, "kind": "self" if a == b else "dot"})
    g = pd.DataFrame(rows)

    def beside(order, a, b):
        return abs(order.index(a) - order.index(b)) == 1

    r, c = NB.order_labels([g], labs, labs, "cluster", {})
    assert r == c and beside(r, "0", "1") and beside(r, "2", "3")
    r, c = NB.order_labels([g], labs, labs, "cluster", {}, cluster_on="share")
    assert r == c and beside(r, "0", "2") and beside(r, "1", "3")
    r2, _ = NB.order_labels([g], labs, labs, "cluster", {}, cluster_on="fold", metric="correlation")
    assert sorted(r2) == labs and beside(r2, "0", "1") and beside(r2, "2", "3")


def test_cluster_options_on_the_command_line(run_json, tmp_path):
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    code, p = run_json("plot", "neighbours", ct, "--band", "15", "--min-share", "0", "--cluster-on", "share",
                       "--cluster-metric", "correlation", "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["order"] == "cluster" and sorted(p["result"]["rows"]) == LABELS
    rec = json.loads((tmp_path / "a.neighbours.plot.provenance.json").read_text())
    assert rec["params"]["cluster_on"] == "share" and rec["params"]["cluster_metric"] == "correlation"
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "labels with alike neighbour shares are side by side" in cap and "correlation" in cap
    code, p = run_json("plot", "neighbours", ct, "--band", "15", "--min-share", "0", "-o", str(tmp_path / "b"))
    rec = json.loads((tmp_path / "b.neighbours.plot.provenance.json").read_text())
    assert code == 0 and "cluster_on" not in rec["params"]
    assert "labels with alike folds are side by side" in (tmp_path / "b.neighbours.caption.md").read_text()


# ---------------------------------------------------------------------------------------------- panel titles

def test_by_roi_panel_titles_say_how_many_windows(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    code, p = run_json("plot", "neighbours", ct, *BASE, "--by-roi", "-o", str(tmp_path / "a"))
    assert code == 0, p
    for want in ("R1 (14 windows)", "R2 (9 windows)", "R3 (1 window)"):
        assert want in seen["texts"], want
    assert list(drawn(tmp_path / "a")["panel"].unique()) == ROIS                 # the table keeps the plain names
    code, p = run_json("plot", "neighbours", ct, *BASE, "-o", str(tmp_path / "b"))
    assert code == 0 and "15 µm disk" in seen["texts"] and not any("windows)" in t for t in seen["texts"])


# ---------------------------------------------------------------------------------------------- AI names

def _record(path, counts):
    path.write_text(json.dumps({"kind": "coloc", "outputs": [str(path.parent / "t.contacts.tsv")],
                                "params": {}, "names": {"toy": {"L": {"source_counts": counts, "draft_used": False,
                                                                      "n": 5}}}}))


def test_caption_says_draft_names_for_ai_generated_catalog_names(run_json, tmp_path):
    """The Record of the run counts the origin of the names it read (cartoagent.names: 'alias_ai' is the Catalog's
    AI-generated name, a draft)."""
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    _record(tmp_path / "t.coloc.provenance.json", {"alias_ai": 5})
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["names_note"] == "draft names"
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "draft names" in cap and "AI-generated" in cap
    rec = json.loads((tmp_path / "a.neighbours.plot.provenance.json").read_text())
    assert rec["params"]["names_note"] == "draft names"
    _record(tmp_path / "t.coloc.provenance.json", {"catalog_alias": 3, "runbook": 2})
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "-o", str(tmp_path / "b"))
    assert code == 0 and p["result"]["names_note"] is None
    assert "draft names" not in (tmp_path / "b.neighbours.caption.md").read_text()


def test_origin_of_each_name_is_read_from_the_dataset_when_one_is_given(monkeypatch):
    class Layer:
        name_sources = {0: ("Podocyte", "alias_ai", "draft"), 1: ("Mesangial", "catalog_alias", "published"),
                        2: ("T cell", "alias_ai", "draft")}

    class Pal:
        def __init__(self, ds):
            self.ds = ds

        def dataset(self):
            return self.ds

    from cartoagent import layers as L
    monkeypatch.setattr(L, "resolve", lambda ds, layer: Layer())
    shown = {"0": "Podocyte", "1": "Mesangial", "2": "Renamed here"}
    assert PC.dataset_ai_names(Pal(object()), "L", shown) == {"0"}       # 2 shows another name than the AI one
    assert PC.dataset_ai_names(Pal(None), "L", shown) is None            # no Dataset: it cannot be told here

    class Args:
        _ai_k = {"0"}
    a = Args()
    assert PC.ai_names_note(a, {"0", "1"}, set(), []) == "draft names" and a._ai_names is True
    assert PC.ai_names_note(a, {"0", "1"}, {"0"}, []) is None            # renamed from a Names table here
    assert PC.ai_names_note(a, {"1"}, set(), []) is None


# ---------------------------------------------------------------------------------------------- review fixes

def test_lower_table_without_a_label_leaves_its_cells_white_and_says_so(run_json, tmp_path, seen):
    """The second table of --lower may lack a label of the first (left out by --report-min-share of that run). Its
    cells below the diagonal are then not 'no pair counted': they are white, and key, caption and table say why."""
    soft = write(tmp_path, "t.soft.pairs.tsv", pairs(contacts(own=True)))
    h = pairs(contacts(mode="hard", scale=0.5))
    hard = write(tmp_path, "t.hard.pairs.tsv", h[(h["a"] != "3") & (h["b"] != "3")])
    code, p = run_json("plot", "neighbours", soft, *BASE, "--roi", "R1", "--style", "heatmap", "--lower", hard,
                       "-o", str(tmp_path / "a"))
    assert code == 0, p
    below = {("3", "0"), ("3", "1"), ("3", "2"), ("4", "3")}
    for a, b in below:
        kind, color, _ = seen["cells"][(0, a, b)]
        assert kind == "absent" and np.allclose(color[:3], 1.0), (a, b)
    assert seen["cells"][(0, "0", "3")][0] == "dot" and seen["cells"][(0, "1", "0")][0] == "dot"
    words = " ".join(seen["texts"])
    assert "white: the label is not in the table below the diagonal" in words and "no pair counted" not in words
    d = drawn(tmp_path / "a")
    assert set(zip(d[d["kind"] == "absent"]["a"], d[d["kind"] == "absent"]["b"])) == below and len(d) == 25
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "White cells below the diagonal: the table drawn there (t.hard.pairs.tsv) does not have the label 3." in cap


def test_by_roi_titles_never_run_into_each_other(run_json, tmp_path, seen):
    """A panel of few labels is narrower than 'NAME (14 windows)': the titles then are the region names alone, and
    smaller when even those are too wide; the caption has the counts."""
    t = contacts()
    names = {"R1": "infiltrate_01", "R2": "cortex_region_02", "R3": "medulla_03"}
    t["roi"] = t["roi"].map(names)
    ct = write(tmp_path, "t.contacts.tsv", t)

    def no_overlap():
        fig = seen["fig"]
        fig.canvas.draw()
        boxes = sorted((tx.get_window_extent().x0, tx.get_window_extent().x1) for tx in seen["titles"].values())
        assert all(b[0] > a[1] for a, b in zip(boxes, boxes[1:])), boxes

    code, p = run_json("plot", "neighbours", ct, *BASE, "--by-roi", "--style", "heatmap", "--cell-mm", "2.4", "-o",
                       str(tmp_path / "a"))
    assert code == 0, p
    assert set(seen["titles"]) == set(names.values())                    # 12 mm panels: no room for the counts
    no_overlap()
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "infiltrate_01 14, cortex_region_02 9, medulla_03 1" in cap
    code, p = run_json("plot", "neighbours", ct, *BASE, "--by-roi", "--style", "heatmap", "--cell-mm", "1.6", "-o",
                       str(tmp_path / "b"))
    assert code == 0, p
    no_overlap()
    assert min(tx.get_fontsize() for tx in seen["titles"].values()) < 6.5
    code, p = run_json("plot", "neighbours", ct, *BASE, "--by-roi", "--cell-mm", "8", "-o", str(tmp_path / "c"))
    assert code == 0 and "infiltrate_01 (14 windows)" in seen["titles"]  # wide panels keep the counts
    no_overlap()


def test_heatmap_of_a_table_without_self_rows_explains_its_grey_diagonal(run_json, tmp_path, seen):
    """A pairs table made without --self (every table of the earlier `coexp`) has no row for a label with itself:
    the heatmap draws that cell darker grey, and key and caption must say what it is."""
    pt = write(tmp_path, "t.pairs.tsv", pairs(contacts()))
    code, p = run_json("plot", "neighbours", pt, *BASE, "--roi", "R1", "--style", "heatmap", "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert "the label itself: no fold" in seen["texts"]
    assert "Darker grey cell: a label next to itself" in (tmp_path / "a.neighbours.caption.md").read_text()


def test_caption_names_capped_self_dots_as_they_are_drawn(run_json, tmp_path):
    """A label's share of itself is above the largest dot of the key; with `coloc --self` rows those dots are
    framed and coloured, not grey."""
    for own, word in ((True, "the framed dots"), (False, "the grey dots")):
        ct = write(tmp_path, f"t{int(own)}.contacts.tsv", contacts(own=own))
        code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "-o", str(tmp_path / f"a{int(own)}"))
        assert code == 0, p
        cap = (tmp_path / f"a{int(own)}.neighbours.caption.md").read_text()
        assert "are drawn with that same dot" in cap and word in cap, cap


def test_median_figure_does_not_call_the_regions_put_together(run_json, tmp_path, seen):
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    code, p = run_json("plot", "neighbours", ct, *BASE, "--summary", "median", "-o", str(tmp_path / "m"))
    assert code == 0 and any("the median of 3 regions" in s for s in seen["texts"])
    assert not any("regions together" in s for s in seen["texts"])


def test_support_rules_come_from_the_record_written_last(tmp_path):
    """A run repeated under the other name of the command leaves two Records beside one table."""
    import os
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    for i, (kind, min_o) in enumerate((("coloc", 5), ("coexp", 50))):
        rec = tmp_path / f"t.{kind}.provenance.json"
        rec.write_text(json.dumps({"params": {"gates": {"min_o": min_o, "min_e": 1, "min_windows": 2}}}))
        os.utime(rec, (1_700_000_000 + i, 1_700_000_000 + i))
    assert NB.record_gates([ct]) == (50.0, 1.0, 2)
    os.utime(tmp_path / "t.coloc.provenance.json", (1_700_000_100, 1_700_000_100))
    assert NB.record_gates([ct]) == (5.0, 1.0, 2)


# ---------------------------------------------------------------------------------------------- second real-data round

def test_mark_agree_needs_three_regions_on_the_medians_side(run_json, tmp_path, seen):
    """With two or three regions 'two thirds on the median's side' could not fail (the median is on the side of
    the majority), and the mark was on nearly every cell of a real figure. Three regions must agree."""
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    code, p = run_json("plot", "neighbours", ct, *BASE, "--summary", "median", "--mark", "agree", "--style",
                       "heatmap", "-o", str(tmp_path / "m"))
    assert code == 0, p
    d = drawn(tmp_path / "m")
    assert (0, "0", "1") in seen["marks"] and (0, "2", "3") in seen["marks"]           # 3 of 3
    assert (0, "0", "2") not in seen["marks"] and (0, "3", "4") not in seen["marks"]   # 2 of 3
    assert not d[d["n_agree"] < 3]["mark"].any() and d[(d["n_agree"] == 3) & (d["a"] != d["b"])]["mark"].all()
    key = " ".join(seen["texts"])
    assert "at least 3 regions, and at least 2/3 of those with a fold" in key
    cap = (tmp_path / "m.neighbours.caption.md").read_text()
    assert "and at least 3 regions" in cap and "It is the side alone" in cap
    # two regions cannot show agreement: refused, with what to do instead
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1,R2", "--summary", "median", "--mark", "agree",
                       "-o", str(tmp_path / "n"))
    assert code == 4 and "at least 3 regions" in p["message"] and "--by-roi" in p["message"]


@pytest.mark.parametrize("style", ["dot", "heatmap"])
def test_median_of_one_region_is_drawn_without_a_fold(run_json, tmp_path, seen, style):
    """A cell with a fold in one region only was drawn in full colour as 'the median of 3 regions'."""
    ct = write(tmp_path, "t.contacts.tsv", contacts())
    args = ("plot", "neighbours", ct, *BASE, "--summary", "median", "--style", style)
    code, p = run_json(*args, "-o", str(tmp_path / "a"))
    assert code == 0, p
    d = drawn(tmp_path / "a")
    for a, b in (("1", "4"), ("4", "1")):
        r = cell(d, a, b)
        assert r["n_supported"] == 1 and r["kind"] == "unsupported" and r["fold"] == pytest.approx(1.6)
        assert seen["cells"].get((0, a, b), ("unsupported",))[0] == "unsupported"       # no coloured dot or cell
    assert cell(d, "0", "1")["kind"] == ("dot" if style == "dot" else "fold")
    assert any("a fold in fewer than 2 regions" in s for s in seen["texts"])
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "a fold in fewer than 2 regions" in cap and "(2 cells)" in cap
    rec = json.loads((tmp_path / "a.neighbours.plot.provenance.json").read_text())
    assert rec["params"]["min_regions"] == 2 and "fewer than 2 regions" in rec["notes"]["pooling"]
    # --min-regions 1 shows it, and the caption counts such cells; 3 asks for every region
    code, p = run_json(*args, "--min-regions", "1", "-o", str(tmp_path / "b"))
    assert code == 0 and seen["cells"][(0, "1", "4")][0] == "dot"
    assert same_color(seen["cells"][(0, "1", "4")][1], math.log2(1.6))
    assert "2 cells have a fold in one region only" in (tmp_path / "b.neighbours.caption.md").read_text()
    code, p = run_json(*args, "--min-regions", "3", "-o", str(tmp_path / "c"))
    assert code == 0 and set(drawn(tmp_path / "c").query("n_supported < 3 and a != b")["kind"]) == {"unsupported"}
    for bad in ("0", "4"):
        code, p = run_json(*args, "--min-regions", bad, "-o", str(tmp_path / "e"))
        assert code == 4 and "--min-regions" in p["message"]


def test_share_of_others_keeps_the_self_fold_as_a_framed_square(run_json, tmp_path, seen):
    """`--share-of others` leaves the label itself out of the share; the fold of `coloc --self` was then dropped
    from the figure without a word."""
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    args = ("plot", "neighbours", ct, *BASE, "--roi", "R1", "--share-of", "others")
    code, p = run_json(*args, "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert seen["frames"] == {(0, k, k) for k in LABELS}
    for k in LABELS:
        kind, color, radius = seen["cells"][(0, k, k)]
        assert kind == "self fold" and radius is None and same_color(color, math.log2(SELF[k]))   # a square, no dot
    key = " ".join(seen["texts"])
    assert "framed square: a label next to itself (not part of the share)" in key
    assert "the label itself: not part of the share" not in seen["texts"]              # no shaded cell is left
    d = drawn(tmp_path / "a")
    diag = d[d["a"] == d["b"]]
    assert set(diag["kind"]) == {"self fold"} and diag["row_share"].isna().all() and set(diag["null"]) == {"labelling"}
    assert cell(d, "0", "1")["row_share"] == pytest.approx(
        float(cell(d, "0", "1")["obs"]) / float(d[(d["a"] == "0") & (d["b"] != "0")]["obs"].sum()), rel=1e-6)
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert "Framed square on the diagonal" in cap and "or holds a framed square" in cap
    # --diagonal blank and a table without the rows: the shaded cell, as before
    code, p = run_json(*args, "--diagonal", "blank", "-o", str(tmp_path / "b"))
    assert code == 0 and not seen["frames"] and (0, "0", "0") not in seen["cells"]
    assert "the label itself: not part of the share" in seen["texts"]


def test_caption_says_what_bounds_a_self_fold(run_json, tmp_path):
    """On real data the commonest labels (a dense aggregate) had the smallest self folds and the rarest the
    largest: the fold cannot exceed about 1 / the label's share. The caption says so."""
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    code, p = run_json("plot", "neighbours", ct, *BASE, "--roi", "R1", "-o", str(tmp_path / "a"))
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert code == 0 and "cannot be larger than about 1 / the label's share" in cap
    assert "compare labels of alike share" in cap
