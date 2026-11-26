"""`cartoagent plot coloc --style fold` (the fold alone, about half a page wide), `--col-labels`, and "draft names"
for the Catalog's AI-generated names.

Offline: a calls table of focus 7 against four partners in nine regions, made here with `coloc calls` from
hand-written pairs tables, holding every status (clear, testable, estimate only, not estimated). What was drawn is
read from the figure (each cell carries a `gid`) and from the table written beside it.
"""

import json
import math

import numpy as np
import pandas as pd
import pytest
from matplotlib.colors import to_rgb

from cartoagent.commands._plot import coloc as PC
from test_coloc import pairs_row

REGIONS = [f"R{i}" for i in range(1, 10)]
BASE_FOLD = {"31": 2.6, "32": 1.8, "33": 0.45, "34": 1.1}
FEW = {("32", "R2"), ("32", "R6"), ("33", "R5")}            # too few windows: estimate only
ABSENT = {("34", "R3"), ("34", "R7")}                       # no row: not estimated


@pytest.fixture
def calls(tmp_path, run_json):
    """Path of the calls table."""
    S, H = [], []
    for b, f in BASE_FOLD.items():
        for roi in REGIONS:
            if (b, roi) in ABSENT:
                continue
            S.append(pairs_row(roi, b, f, f * 0.8, f * 1.25, n_windows=4 if (b, roi) in FEW else 12))
            H.append(pairs_row(roi, b, f * 0.9, f * 0.7, f * 1.1, mode="hard"))
    pd.DataFrame(S).to_csv(tmp_path / "x.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(tmp_path / "x.hard.pairs.tsv", sep="\t", index=False)
    code, p = run_json("coloc", "calls", str(tmp_path / "x.soft.pairs.tsv"), str(tmp_path / "x.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "x"))
    assert code == 0, p
    assert p["result"]["status_counts"]["estimate only"] == 3 and p["result"]["status_counts"]["not estimated"] == 2
    return str(tmp_path / "x.calls.tsv")


@pytest.fixture
def seen(monkeypatch):
    """What the last figure drew: {cells: {(partner, roi): (kind, facecolor)}, key: {kind: facecolor}, texts:
    {text: rotation}, frames: black unfilled rectangles, ellipses, stripes: lines drawn, axes}."""
    out = {}

    def wrap(name):
        real = getattr(PC, name)

        def spy(*a, **kw):
            from matplotlib.patches import Ellipse, Rectangle
            fig, W, H, info = real(*a, **kw)
            ax = fig.axes[0]
            cells, key = {}, {}
            for patch in ax.patches:
                part = (patch.get_gid() or "").split(":")
                if part[0] == "cell":
                    cells[(part[1], part[2])] = (part[3], patch.get_facecolor())
                elif part[0] == "key":
                    key[part[1]] = patch.get_facecolor()
            out.clear()
            out.update(cells=cells, key=key, info=info, size=(W, H), style=name,
                       texts={t.get_text(): t.get_rotation() for a_ in fig.axes for t in a_.texts},
                       frames=sum(1 for q in ax.patches if isinstance(q, Rectangle) and not q.get_fill()
                                  and np.allclose(q.get_edgecolor()[:3], 0)),
                       ellipses=sum(1 for q in ax.patches if isinstance(q, Ellipse)),
                       outlines=sum(1 for q in ax.patches if isinstance(q, Rectangle) and not q.get_fill()
                                    and same(q.get_edgecolor(), to_rgb(PC.HATCH_EC))),
                       titles=[t.get_text() for t in ax.texts if (t.get_gid() or "").startswith("title:")],
                       bar_title=[t.get_text() for t in ax.texts if (t.get_gid() or "").startswith("bar-title:")],
                       ticks=[t.get_text() for t in fig.axes[-1].get_xticklabels()],
                       tick_at=[float(v) for v in fig.axes[-1].get_xticks()],
                       stripes=len(ax.lines), axes=len(fig.axes))
            return fig, W, H, info
        monkeypatch.setattr(PC, name, spy)
    wrap("draw")
    wrap("draw_fold")
    return out


def table(prefix):
    return pd.read_csv(f"{prefix}.coloc.tsv", sep="\t", dtype={"partner": str})


def same(c, want):
    return np.allclose(c[:3], want[:3], atol=1e-6)


def test_the_default_is_the_calls_style_as_before(run_json, calls, tmp_path, seen):
    code, p = run_json("plot", "coloc", calls, "-o", str(tmp_path / "a"))
    assert code == 0 and seen["style"] == "draw"
    assert seen["frames"] == p["result"]["status_counts"]["clear"] + 1          # one more in the key
    assert seen["ellipses"] == 3 + 1 and "clear / testable" in seen["texts"]
    code, p = run_json("plot", "coloc", calls, "--style", "calls", "-o", str(tmp_path / "b"))
    assert code == 0
    assert (tmp_path / "a.coloc.png").read_bytes() == (tmp_path / "b.coloc.png").read_bytes()
    assert (tmp_path / "a.coloc.tsv").read_bytes() == (tmp_path / "b.coloc.tsv").read_bytes()
    assert "drawn_as" not in table(tmp_path / "a").columns


def test_fold_style_draws_the_fold_alone(run_json, calls, tmp_path, seen):
    out = tmp_path / "f"
    code, p = run_json("plot", "coloc", calls, "--style", "fold", "--print-width-mm", "90", "-o", str(out))
    assert code == 0, p
    assert seen["style"] == "draw_fold" and p["result"]["size_mm"][0] == pytest.approx(90.0)
    from PIL import Image
    with Image.open(tmp_path / "f.coloc.png") as im:
        assert im.size[0] == pytest.approx(90 / 25.4 * 300, abs=2)
    # no frames, no dots, no count columns, no key of call types
    assert seen["frames"] == 0 and seen["ellipses"] == 0
    words = " ".join(seen["texts"])
    for gone in ("clear / testable", "clear call", "replicated", "↑", "9/9"):
        assert gone not in words, gone
    assert seen["axes"] == 2                                                     # the grid and the colour bar
    # every cell: the fold as its fill; not estimated in the na colour; estimate only under stripes
    assert len(seen["cells"]) == 4 * 9
    for (partner, roi), (kind, color) in seen["cells"].items():
        if (partner, roi) in ABSENT:
            assert kind == "na" and same(color, to_rgb(PC.NA_COLOR))
        else:
            assert kind == ("hatch" if (partner, roi) in FEW else "fold"), (partner, roi)
            assert same(color, PC.fold_color(math.log2(BASE_FOLD[partner])))
    assert seen["info"]["cells"] == {"fold": 31, "hatch": 3, "na": 2} and seen["stripes"] > 3 * 3
    assert set(seen["key"]) == {"hatch", "na"} and same(seen["key"]["na"], to_rgb(PC.NA_COLOR))
    assert "not estimated" in seen["texts"]
    assert "estimate only: too little support for a call" in words
    assert seen["outlines"] == 3 + 1                                             # the three cells and the key
    assert seen["info"]["estimate_only"] == "hatch"
    # column names upright when they fit; the cells really fill the width
    assert all(seen["texts"][r] == 0 for r in REGIONS)
    assert seen["info"]["cell_mm"][0] * 9 > 70
    # the calls stay in the table and the caption
    t = table(out)
    cells = t[t["part"] == "cell"]
    assert set(cells["status"]) == {"clear", "testable", "estimate only", "not estimated"}
    assert len(t[t["part"] == "counts"]) == 4
    assert cells["drawn_as"].value_counts().to_dict() == {"fold": 31, "hatch": 3, "na": 2}
    cap = (tmp_path / "f.coloc.caption.md").read_text()
    for want in ("carries no interval", "x.calls.tsv", "table written beside this figure", "Grey: not estimated (no row, or the partner is rare in the region); 2 cells.",
                 "White stripes over the colour, with a thin grey outline: estimate only", "3 of 4 partners are replicated",
                 "at least 2/3 of at least 3 testable regions"):
        assert want in cap, want
    assert "Black frame" not in cap
    rec = json.loads((tmp_path / "f.coloc.plot.provenance.json").read_text())
    assert rec["params"]["style"] == "fold" and rec["params"]["na_color"] == PC.NA_COLOR
    assert "without its interval" in rec["notes"]["reading"] and rec["inputs"] == {"table": calls}
    # the same figure is smaller than the calls style at its natural size
    code, p2 = run_json("plot", "coloc", calls, "-o", str(tmp_path / "c"))
    code, p3 = run_json("plot", "coloc", calls, "--style", "fold", "-o", str(tmp_path / "g"))
    assert p3["result"]["size_mm"][0] < p2["result"]["size_mm"][0]
    assert p3["result"]["size_mm"][1] < p2["result"]["size_mm"][1]


def test_estimate_only_and_na_color(run_json, calls, tmp_path, seen):
    base = ("plot", "coloc", calls, "--style", "fold")
    code, p = run_json(*base, "--estimate-only", "grey", "--na-color", "#bbccdd", "-o", str(tmp_path / "a"))
    assert code == 0, p
    for pr in FEW | ABSENT:
        assert seen["cells"][pr][0] == "na" and same(seen["cells"][pr][1], to_rgb("#bbccdd")), pr
    assert seen["stripes"] == 0 and set(seen["key"]) == {"na"}
    # one key entry for the grey cells, worded so that it is true of both kinds
    assert "no call" in seen["texts"] and "not estimated" not in " ".join(seen["texts"])
    assert seen["info"]["key"] == ["no call"] and "na_label" not in seen["info"]
    cap = (tmp_path / "a.coloc.caption.md").read_text()
    # the caption names the colour that was drawn, and counts and names the two kinds of cell apart
    assert 'The colour #bbccdd ("no call" in the key): 5 cells of two kinds, which the figure draws alike.' in cap
    assert ("Of these, 2 are not estimated (no row, or the partner is rare in the region): 34:P34 × R3 (no row), "
            "34:P34 × R7 (no row).") in cap
    assert "3 are an estimate only, a fold with too little support for a call" in cap
    assert "32:P32 × R2 (only 4 windows), 32:P32 × R6 (only 4 windows), 33:P33 × R5 (only 4 windows)." in cap
    assert "Grey" not in cap and cap.count("not estimated (no row") == 1
    assert p["result"]["grey_cells"] == {"not estimated": 2, "estimate only": 3}
    assert seen["info"]["grey_cells"] == p["result"]["grey_cells"]
    assert seen["outlines"] == 0
    reading = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())["notes"]["reading"]
    assert reading.count("not estimated") == 1 and "not estimated or estimate only" in reading
    code, p = run_json(*base, "--estimate-only", "fill", "-o", str(tmp_path / "b"))
    assert code == 0
    for partner, roi in FEW:
        kind, color = seen["cells"][(partner, roi)]
        assert kind == "fold" and same(color, PC.fold_color(math.log2(BASE_FOLD[partner])))
    assert seen["stripes"] == 0 and set(seen["key"]) == {"na"}
    assert "does not tell them apart" in (tmp_path / "b.coloc.caption.md").read_text()
    assert PC.fold_kind("estimate only", 1.0) == "hatch" and PC.fold_kind("clear", None) == "na"
    assert PC.fold_kind("not estimated", 1.0) == "na" and PC.fold_kind("testable", 0.2, "grey") == "fold"
    code, p = run_json(*base, "--na-color", "greyish", "-o", str(tmp_path / "c"))
    assert code == 4 and "--na-color" in p["message"]


def test_col_labels_and_col_rotation(run_json, calls, tmp_path, seen):
    relabel = "R1=infiltrate_01,R2=cortex_02,R9=far"
    code, p = run_json("plot", "coloc", calls, "--style", "fold", "--print-width-mm", "90", "--col-labels", relabel,
                       "--col-rotation", "45", "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert seen["texts"]["infiltrate_01"] == 45 and seen["texts"]["far"] == 45 and seen["texts"]["R4"] == 45
    assert "R1" not in seen["texts"] and p["result"]["cols"][0] == "R1"         # the regions keep their names
    assert p["result"]["size_mm"][0] == pytest.approx(90.0)
    t = table(tmp_path / "a")
    cells = t[t["part"] == "cell"]
    assert set(cells[cells["roi"] == "R1"]["col_label"]) == {"infiltrate_01"}
    assert set(cells[cells["roi"] == "R4"]["col_label"]) == {"R4"}
    rec = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert rec["params"]["col_labels"] == {"R1": "infiltrate_01", "R2": "cortex_02", "R9": "far"}
    assert rec["params"]["col_rotation"] == 45
    # long names: turned by default, upright on request (with a warning that they overlap)
    code, p = run_json("plot", "coloc", calls, "--style", "fold", "--print-width-mm", "90", "--col-labels", relabel,
                       "-o", str(tmp_path / "b"))
    assert code == 0 and seen["texts"]["infiltrate_01"] == 90
    # the calls style takes the labels too
    code, p = run_json("plot", "coloc", calls, "--col-labels", relabel, "-o", str(tmp_path / "c"))
    assert code == 0 and seen["style"] == "draw" and seen["texts"]["cortex_02"] == 90 and "R2" not in seen["texts"]
    for bad, msg in (("R1", "ROI=TEXT"), ("nowhere=X", "no region nowhere")):
        code, p = run_json("plot", "coloc", calls, "--col-labels", bad, "-o", str(tmp_path / "d"))
        assert code == 4 and msg in p["message"], bad
    code, p = run_json("plot", "coloc", calls, "--style", "fold", "--col-rotation", "120", "-o", str(tmp_path / "d"))
    assert code == 4 and "--col-rotation" in p["message"]


def test_caption_says_draft_names_for_ai_generated_catalog_names(run_json, calls, tmp_path):
    """The Record of the `coloc` run that wrote the pairs tables counts the origin of the names it read."""
    code, p = run_json("plot", "coloc", calls, "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["names_note"] is None
    assert "draft names" not in (tmp_path / "a.coloc.caption.md").read_text()
    (tmp_path / "x.soft.coloc.provenance.json").write_text(json.dumps({
        "kind": "coloc", "outputs": [str(tmp_path / "x.soft.pairs.tsv")], "params": {},
        "names": {"toy": {"L": {"source_counts": {"alias_ai": 40, "runbook": 2}, "draft_used": False, "n": 42}}}}))
    for style in ("calls", "fold"):
        code, p = run_json("plot", "coloc", calls, "--style", style, "-o", str(tmp_path / style))
        assert code == 0 and p["result"]["names_note"] == "draft names", style
        cap = (tmp_path / f"{style}.coloc.caption.md").read_text()
        assert "draft names" in cap and "AI-generated" in cap, style
    assert PC.record_ai_names([tmp_path / "x.soft.pairs.tsv"]) and not PC.record_ai_names([tmp_path / "nothing.tsv"])


def test_help_names_the_new_options(capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["plot", "coloc", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    for want in ("--style {calls,fold}", "--na-color HEX", "--estimate-only {hatch,grey,fill}", "--col-rotation DEG",
                 "--na-label TEXT", "--color-title TEXT", "--color-ticks {fold,log2}",
                 "--col-labels", "carries no interval"):
        assert want in text, want


def test_fold_style_estimate_near_one_is_still_told_apart(run_json, tmp_path, seen):
    """White stripes cannot be seen on the almost white cell of a fold near x1, so a striped cell also has a thin
    grey outline, in the grid and in the key."""
    S, H = [], []
    for roi, n in (("R1", 4), ("R2", 12), ("R3", 12)):                 # R1: too few windows, an estimate only
        S.append(pairs_row(roi, "31", 1.02, 0.8, 1.3, n_windows=n))
        H.append(pairs_row(roi, "31", 1.01, 0.8, 1.3, mode="hard"))
    pd.DataFrame(S).to_csv(tmp_path / "y.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(tmp_path / "y.hard.pairs.tsv", sep="\t", index=False)
    code, p = run_json("coloc", "calls", str(tmp_path / "y.soft.pairs.tsv"), str(tmp_path / "y.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "y"))
    assert code == 0, p
    code, p = run_json("plot", "coloc", str(tmp_path / "y.calls.tsv"), "--style", "fold", "-o", str(tmp_path / "y"))
    assert code == 0, p
    assert seen["cells"][("31", "R1")][0] == "hatch" and seen["cells"][("31", "R2")][0] == "fold"
    assert min(seen["cells"][("31", "R1")][1][:3]) > 0.9               # an almost white fill
    assert seen["outlines"] == 1 + 1                                   # that cell and the key


def test_fold_style_title_is_drawn_whole_or_not_at_all(run_json, calls, tmp_path, seen):
    """A title wider than the figure goes on further lines (it was cut after the first); a blank one takes no
    room."""
    long = "Neighbours of the focus program in nine regions of the cortex and of the medulla, fold over chance only"
    base = ("plot", "coloc", calls, "--style", "fold", "--print-width-mm", "90")
    code, p = run_json(*base, "--title", long, "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert len(seen["titles"]) >= 2 and " ".join(seen["titles"]) == long
    assert p["result"]["size_mm"][0] == pytest.approx(90.0)
    h_long = p["result"]["size_mm"][1]
    code, p = run_json(*base, "-o", str(tmp_path / "b"))
    assert code == 0 and seen["titles"] == ["neighbours of 7:Focus"]
    h_one = p["result"]["size_mm"][1]
    code, p = run_json(*base, "--title", "", "-o", str(tmp_path / "c"))
    assert code == 0 and seen["titles"] == []
    assert p["result"]["size_mm"][1] < h_one < h_long


@pytest.mark.parametrize("style", ["calls", "fold"])
def test_min_estimated_leaves_out_partners_without_a_fold(run_json, tmp_path, seen, style):
    """A model with many labels gives a focus figure with many rows that are not estimated in any region."""
    S, H = [], []
    for b, rois in (("31", REGIONS), ("32", REGIONS[:2]), ("33", [])):
        for roi in REGIONS:
            n = 12 if roi in rois else 4
            S.append(pairs_row(roi, b, 2.0, 1.6, 2.5, n_windows=n, share_b=0.05 if rois else 0.0001))
            H.append(pairs_row(roi, b, 1.9, 1.5, 2.3, mode="hard", share_b=0.05 if rois else 0.0001))
    pd.DataFrame(S).to_csv(tmp_path / "y.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(tmp_path / "y.hard.pairs.tsv", sep="\t", index=False)
    code, p = run_json("coloc", "calls", str(tmp_path / "y.soft.pairs.tsv"), str(tmp_path / "y.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "y"))
    assert code == 0, p
    calls = str(tmp_path / "y.calls.tsv")
    base = ("plot", "coloc", calls, "--style", style)
    code, p = run_json(*base, "-o", str(tmp_path / "a"))
    assert code == 0 and p["result"]["rows"] == ["31", "32", "33"]
    code, p = run_json(*base, "--min-estimated", "1", "-o", str(tmp_path / "b"))
    assert code == 0, p
    assert p["result"]["rows"] == ["31", "32"] and {k[0] for k in seen["cells"]} <= {"31", "32"}
    t = table(tmp_path / "b")
    assert set(t["partner"]) == {"31", "32"}
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert "1 more partner has a fold in fewer than 1 of the regions shown and is not drawn" in cap
    rec = json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())
    assert rec["params"]["min_estimated"] == 1 and rec["params"]["partners_not_shown"] == ["33"]
    # with groups the headers stay, and a group left empty goes
    code, p = run_json(*base, "--groups", "seen:31,32;unseen:33", "--min-estimated", "1", "-o", str(tmp_path / "c"))
    assert code == 0 and p["result"]["rows"] == ["31", "32"]
    code, p = run_json(*base, "--min-estimated", "10", "-o", str(tmp_path / "d"))
    assert code == 4 and "--min-estimated" in p["message"]


def test_transpose_draws_regions_as_rows_and_partners_as_columns(run_json, calls, tmp_path, seen):
    colors = tmp_path / "p.colors.tsv"
    pd.DataFrame({"K": [31, 32, 33, 34, 7], "hex": ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"]}).to_csv(
        colors, sep="\t", index=False)
    opts = ("--style", "fold", "--colors", f"L:{colors}", "--col-labels", "R1=first region")
    code, a = run_json("plot", "coloc", calls, *opts, "-o", str(tmp_path / "a"))
    assert code == 0, a
    plain = dict(seen)
    code, b = run_json("plot", "coloc", calls, *opts, "--transpose", "-o", str(tmp_path / "b"))
    assert code == 0 and b["result"]["transposed"] is True and "transposed" not in a["result"]
    # the same cells, drawn the same way (fill, stripes, the na colour), at swapped places
    assert set(seen["cells"]) == set(plain["cells"]) and len(seen["cells"]) == 36
    for key, (kind, color) in seen["cells"].items():
        assert kind == plain["cells"][key][0] and same(color, plain["cells"][key][1]), key
    assert seen["info"]["cells"] == plain["info"]["cells"] and seen["stripes"] == plain["stripes"]
    assert seen["info"]["transposed"] is True and "transposed" not in plain["info"]
    # taller than wide now: nine region rows, four partner columns; names and rotation follow
    assert seen["size"][1] > plain["size"][1] and seen["info"]["cell_mm"] == plain["info"]["cell_mm"]
    assert seen["texts"]["first region"] == 0 and seen["texts"]["R4"] == 0           # row names, level
    assert plain["texts"]["first region"] == 90                                      # (a column name before)
    partner = next(t for t in seen["texts"] if t.startswith("31"))
    assert seen["texts"][partner] == 90 and plain["texts"][partner] == 0             # too long for a 4.2 mm column
    code, c = run_json("plot", "coloc", calls, *opts, "--transpose", "--col-rotation", "45", "--print-width-mm",
                       "60", "--estimate-only", "grey", "-o", str(tmp_path / "c"))
    assert code == 0 and seen["texts"][partner] == 45 and c["result"]["size_mm"][0] == pytest.approx(60.0)
    assert seen["info"]["cells"] == {"fold": 31, "hatch": 0, "na": 5} and seen["stripes"] == 0
    assert seen["info"]["cell_mm"][0] > 8                                            # four columns share the width
    # the table and the caption say which way it is drawn
    t, t0 = table(tmp_path / "b"), table(tmp_path / "a")
    cells, cells0 = t[t["part"] == "cell"], t0[t0["part"] == "cell"]
    assert set(cells["drawn"]) == {"transposed: rows are regions, columns partners"} and "drawn" not in t0.columns
    assert cells["row"].max() == 8 and cells["col"].max() == 3 and cells0["row"].max() == 3
    r = cells[(cells["partner"] == "33") & (cells["roi"] == "R5")].iloc[0]
    assert (r["row"], r["col"], r["drawn_as"]) == (4, 2, "hatch")
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert "Rows are regions, columns partner labels (the figure is drawn transposed)." in cap
    assert "Rows are partner labels, columns regions." in (tmp_path / "a.coloc.caption.md").read_text()
    rec = json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())
    assert rec["params"]["transposed"] is True
    # group headers are not drawn (the order is kept); the calls style does not take the option
    code, g = run_json("plot", "coloc", calls, "--style", "fold", "--transpose", "--groups", "up:32,31;down:33",
                       "-o", str(tmp_path / "g"))
    assert code == 0 and g["result"]["rows"] == ["32", "31", "33"] and "up" not in seen["texts"]
    assert any("group headers are not" in w for w in g["warnings"])
    code, d = run_json("plot", "coloc", calls, "--transpose", "-o", str(tmp_path / "d"))
    assert code == 0 and seen["style"] == "draw" and any("--transpose" in w and "--style fold" in w
                                                         for w in d["warnings"])


def test_calls_style_blank_title_leaves_no_line(run_json, calls, tmp_path, seen):
    code, a = run_json("plot", "coloc", calls, "-o", str(tmp_path / "a"))
    assert seen["titles"] == ["neighbours of 7:Focus"]
    code, b = run_json("plot", "coloc", calls, "--title", " ", "-o", str(tmp_path / "b"))
    assert code == 0 and seen["titles"] == [] and "neighbours of 7:Focus" not in seen["texts"]
    assert b["result"]["size_mm"][1] < a["result"]["size_mm"][1] - 2.5         # the line is gone


# ---------------------------------------------------------------- the wording of the key (--style fold)

@pytest.fixture
def calls3(tmp_path, run_json):
    """A calls table with every kind of cell: called (clear or testable), an estimate only for each reason (too few
    windows, too few pairs, no hard-label row), and no estimate (no row; the partner too rare in the region)."""
    S, H = [], []
    few, unsup, nohard = {("32", "R2"), ("33", "R5")}, {("32", "R6")}, {("35", "R1")}
    absent, rare = {("34", "R3"), ("34", "R7")}, {("35", "R4")}
    for b, f in {**BASE_FOLD, "35": 0.7}.items():
        for roi in REGIONS:
            if (b, roi) in absent:
                continue
            S.append(pairs_row(roi, b, f, f * 0.8, f * 1.25, n_windows=6 if (b, roi) in few else 12,
                               supported=0 if (b, roi) in unsup else 1,
                               share_b=0.001 if (b, roi) in rare else 0.05))
            if (b, roi) not in nohard:
                H.append(pairs_row(roi, b, f * 0.9, f * 0.7, f * 1.1, mode="hard"))
    pd.DataFrame(S).to_csv(tmp_path / "y.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(tmp_path / "y.hard.pairs.tsv", sep="\t", index=False)
    code, p = run_json("coloc", "calls", str(tmp_path / "y.soft.pairs.tsv"), str(tmp_path / "y.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "y"))
    assert code == 0, p
    assert p["result"]["status_counts"]["estimate only"] == 4 and p["result"]["status_counts"]["not estimated"] == 3
    return str(tmp_path / "y.calls.tsv")


PRINT = ("--font-size", "7", "--print-width-mm", "89", "--trim", "--title", " ")
SHOWN = ("--rows", "35,32,34,31,33", "--cols", "R1,R2,R3,R4,R5,R6,R7,R8", "--label-mode", "members:name")


def test_grey_cells_get_one_key_entry_and_the_caption_tells_the_kinds_apart(run_json, calls3, tmp_path, seen):
    base = ("plot", "coloc", calls3, "--style", "fold", *SHOWN, *PRINT)
    code, p = run_json(*base, "--estimate-only", "grey", "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert p["result"]["size_mm"][0] == pytest.approx(89.0, abs=0.1) and seen["titles"] == []
    assert set(seen["key"]) == {"na"} and seen["info"]["key"] == ["no call"] and "no call" in seen["texts"]
    assert seen["info"]["cells"] == {"fold": 33, "hatch": 0, "na": 7}
    assert p["result"]["grey_cells"] == {"not estimated": 3, "estimate only": 4}
    cap = (tmp_path / "a.coloc.caption.md").read_text()
    # every grey cell is named once, as the figure names it (row × column), with its reason, in the order drawn
    for want in ('Grey ("no call" in the key): 7 cells of two kinds, which the figure draws alike.',
                 "Of these, 3 are not estimated (no row, or the partner is rare in the region): 35 P35 × R4 "
                 "(partner under 0.2% of the region), 34 P34 × R3 (no row), 34 P34 × R7 (no row).",
                 "4 are an estimate only, a fold with too little support for a call (too few windows or pairs, no "
                 "hard-label row, or the focus label is rare in the region): 35 P35 × R1 (no hard-label row), "
                 "32 P32 × R2 (only 6 windows), 32 P32 × R6 (too few pairs), 33 P33 × R5 (only 6 windows).",
                 "The table beside this figure tells the two kinds apart (column status).",
                 "The thresholds are in the Record of `cartoagent coloc calls`."):
        assert want in cap, want
    rec = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert rec["params"]["grey_cells"] == {"not estimated": 3, "estimate only": 4}
    assert "not estimated or estimate only (3 and 4 cells)" in rec["notes"]["reading"]
    for unused in ("na_label", "color_title", "color_ticks"):               # recorded only when given
        assert unused not in rec["params"]
    # a region outside --cols is not counted or named (R9 is left out)
    assert "R9" not in cap
    # --na-label words the entry; the caption quotes it; the Record keeps it
    code, p = run_json(*base, "--estimate-only", "grey", "--na-label", "not called", "-o", str(tmp_path / "b"))
    assert code == 0 and seen["info"]["key"] == ["not called"] and "not called" in seen["texts"]
    assert 'Grey ("not called" in the key): 7 cells of two kinds' in (tmp_path / "b.coloc.caption.md").read_text()
    assert json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())["params"]["na_label"] == "not called"
    # transposed: the cells are named region × partner, as drawn
    code, p = run_json(*base, "--estimate-only", "grey", "--transpose", "--col-labels", "R4=fourth", "-o",
                       str(tmp_path / "t"))
    assert code == 0, p
    assert "fourth × 35 P35 (partner under 0.2% of the region)" in (tmp_path / "t.coloc.caption.md").read_text()
    # the other modes keep their key and caption: the striped cells and the grey ones are told apart on the figure
    code, p = run_json(*base, "-o", str(tmp_path / "h"))
    assert code == 0 and seen["info"]["key"] == ["estimate only: too little support for a call", "not estimated"]
    assert "grey_cells" not in p["result"] and "grey_cells" not in seen["info"]
    cap = (tmp_path / "h.coloc.caption.md").read_text()
    assert "Grey: not estimated (no row, or the partner is rare in the region); 3 cells." in cap
    assert "estimate only, a fold with too little support for a call (too few windows or pairs" in cap
    code, p = run_json(*base, "--na-label", "no estimate", "-o", str(tmp_path / "h2"))
    assert code == 0 and seen["info"]["key"][-1] == "no estimate"
    code, p = run_json(*base, "--estimate-only", "fill", "-o", str(tmp_path / "f"))
    assert code == 0 and seen["info"]["key"] == ["not estimated"] and "grey_cells" not in p["result"]
    # grey without any estimate-only cell on the figure: one kind only, so the entry stays "not estimated"
    code, p = run_json("plot", "coloc", calls3, "--style", "fold", "--rows", "34,31", "--estimate-only", "grey",
                       "-o", str(tmp_path / "g"))
    assert code == 0 and seen["info"]["key"] == ["not estimated"] and "grey_cells" not in p["result"]
    # grey cells that are all an estimate only: one kind, so the caption does not speak of two
    code, p = run_json("plot", "coloc", calls3, "--style", "fold", "--rows", "32,33", "--estimate-only", "grey",
                       "-o", str(tmp_path / "o"))
    assert code == 0 and seen["info"]["key"] == ["no call"]
    assert p["result"]["grey_cells"] == {"not estimated": 0, "estimate only": 3}
    cap = (tmp_path / "o.coloc.caption.md").read_text()
    assert 'Grey ("no call" in the key): 3 are an estimate only' in cap and "two kinds" not in cap
    code, p = run_json(*base, "--na-label", " ", "-o", str(tmp_path / "e"))
    assert code == 4 and "--na-label" in p["message"]
    assert PC.reason_text("few_windows(6);no_hard_row") == "only 6 windows, no hard-label row"
    assert PC.reason_text("focus_rare(<0.002)") == "focus label under 0.2% of the region"
    assert PC.reason_text(None) == "" and PC.reason_text(float("nan")) == "" and PC.reason_text("odd(") == ""


def test_color_title_and_color_ticks(run_json, calls3, tmp_path, seen):
    base = ("plot", "coloc", calls3, "--style", "fold", *SHOWN, *PRINT, "--estimate-only", "grey")
    code, p = run_json(*base, "-o", str(tmp_path / "a"))
    assert code == 0, p
    plain = dict(seen)
    assert plain["bar_title"] == ["fold over chance (obs/exp), 15 µm disk"] and plain["ticks"] == PC.FOLD_LABELS
    # log2 ticks: the same places and colours, a real minus sign, and a title that says log2 too
    code, p = run_json(*base, "--color-ticks", "log2", "-o", str(tmp_path / "b"))
    assert code == 0, p
    assert seen["ticks"] == ["−2", "−1", "0", "1", "2"] and seen["tick_at"] == plain["tick_at"] == [-2, -1, 0, 1, 2]
    assert seen["bar_title"] == [PC.PL.math_text("log₂ fold over chance (obs/exp), 15 µm disk")]
    assert "₂" not in seen["bar_title"][0] and "mathregular{2}" in seen["bar_title"][0]   # in the figure's font
    for key, (kind, color) in seen["cells"].items():
        assert kind == plain["cells"][key][0] and same(color, plain["cells"][key][1]), key
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert "clipped at ×0.25 and ×4" in cap and "−2 is ×0.25, 0 is ×1 and 2 is ×4" in cap
    assert "−2 is ×0.25" not in (tmp_path / "a.coloc.caption.md").read_text()
    rec = json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())
    assert rec["params"]["color_ticks"] == "log2" and "color_title" not in rec["params"]
    # a title of one's own, on two lines: the bar moves down by a line and nothing else changes
    code, p = run_json(*base, "--color-ticks", "log2", "--color-title", "log₂ fold\\n15 µm disk", "-o",
                       str(tmp_path / "c"))
    assert code == 0, p
    assert seen["bar_title"] == [PC.PL.math_text("log₂ fold"), "15 µm disk"] and seen["ticks"][0] == "−2"
    assert seen["size"][1] > plain["size"][1]
    rec = json.loads((tmp_path / "c.coloc.plot.provenance.json").read_text())
    assert rec["params"]["color_title"] == "log₂ fold\\n15 µm disk"
    code, p = run_json(*base, "--color-title", "fold", "-o", str(tmp_path / "d"))
    assert code == 0 and seen["bar_title"] == ["fold"] and seen["ticks"] == PC.FOLD_LABELS
    # the calls style has no such key: the options are named in a warning and its figure stays as it was
    code, p = run_json("plot", "coloc", calls3, "-o", str(tmp_path / "k0"))
    code, q = run_json("plot", "coloc", calls3, "--color-ticks", "log2", "--color-title", "x", "--na-label", "y",
                       "-o", str(tmp_path / "k1"))
    assert code == 0 and any("--color-title" in w and "--color-ticks" in w and "--na-label" in w
                             and "--style fold" in w for w in q["warnings"])
    assert (tmp_path / "k0.coloc.png").read_bytes() == (tmp_path / "k1.coloc.png").read_bytes()
