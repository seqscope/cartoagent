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
            renderer = fig.canvas.get_renderer()
            out.clear()
            out.update(cells=cells, key=key, info=info, size=(W, H), style=name,
                       boxes=[(t.get_gid(), t.get_window_extent(renderer)) for t in ax.texts
                              if (t.get_gid() or "").startswith(("key-text:", "bar-title:"))],
                       dots=sum(1 for q in ax.lines if q.get_gid() == "no-call-dots"),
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
                       stripes=len(ax.lines), axes=len(fig.axes),
                       patches={q.get_gid(): q for q in ax.patches if q.get_gid()})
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
                 "--no-call {fill,grey,hatch}", "--no-call-color HEX", "--no-call-label TEXT",
                 "--mark-clear {outline,dot,none}", "--mark-color HEX", "--mark-width-pt PT", "--mark-size-mm MM",
                 "--mark-label TEXT", "--col-labels", "carries no interval"):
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


# ---------------------------------------------------------------- testable cells without a clear call (--no-call)

S2D_ROWS = ["6", "4", "61", "0", "1", "21", "86", "2", "28", "23", "9", "16", "76", "93", "24"]
S2D_COLS = [f"R{i}" for i in range(1, 9)]
# 120 cells: 39 clear calls; 64 testable without a clear call (45 whose interval includes x1, 12 whose fold is
# small and 7 whose hard-label run has the other sign); 14 not estimated (10 without a row, 4 with a rare partner);
# 3 estimate only (too few windows)
S2D_GROUPS = (["clear"] * 39 + ["ci"] * 45 + ["small"] * 12 + ["hard"] * 7 + ["absent"] * 10 + ["rare"] * 4
              + ["few"] * 3)


def s2d_pairs(folder):
    """Write the soft and hard pairs tables of a figure like the one the request was about: 15 partners of focus
    7 in 8 regions, the cells of each group spread over the grid. Returns {(partner, region): group}."""
    order = np.random.default_rng(5).permutation(len(S2D_GROUPS))
    group = {(p, roi): S2D_GROUPS[order[i * 8 + j]] for i, p in enumerate(S2D_ROWS)
             for j, roi in enumerate(S2D_COLS)}
    S, H = [], []
    for n, ((p, roi), g) in enumerate(group.items()):
        if g == "absent":
            continue
        up = n % 2 == 0
        fold, lo, hi, hard = {
            "clear": (2.2, 1.6, 3.0, 2.0) if up else (0.4, 0.3, 0.55, 0.5),
            "ci": (0.72, 0.44, 1.27, 0.8) if up else (1.3, 0.9, 1.8, 1.2),
            "small": (1.25, 1.1, 1.4, 1.2),
            "hard": (1.8, 1.4, 2.3, 0.8),
            "rare": (1.5, 1.1, 2.0, 1.4),
            "few": (1.6, 1.1, 2.2, 1.5)}[g]
        S.append(pairs_row(roi, p, fold, lo, hi, n_windows=4 if g == "few" else 12,
                           share_b=0.001 if g == "rare" else 0.05))
        H.append(pairs_row(roi, p, hard, hard * 0.8, hard * 1.2, mode="hard"))
    pd.DataFrame(S).to_csv(folder / "nmj.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(folder / "nmj.hard.pairs.tsv", sep="\t", index=False)
    return group


@pytest.fixture
def s2d(tmp_path, run_json):
    """(path of the calls table, {(partner, region): group}) of the figure the request was about."""
    group = s2d_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(tmp_path / "nmj.soft.pairs.tsv"), str(tmp_path / "nmj.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "nmj66"))
    assert code == 0, p
    assert p["result"]["status_counts"] == {"testable": 64, "clear": 39, "not estimated": 14, "estimate only": 3}
    return str(tmp_path / "nmj66.calls.tsv"), group


def s2d_command(calls):
    return ("plot", "coloc", calls, "--style", "fold", "--estimate-only", "grey", "--na-label", "not estimated",
            "--color-title", "log₂ fold", "--color-ticks", "log2", "--rows", ",".join(S2D_ROWS),
            "--cols", ",".join(S2D_COLS), "--label-mode", "members:name", *PRINT)


def no_overlap(boxes):
    for i, (g1, b1) in enumerate(boxes):
        for g2, b2 in boxes[i + 1:]:
            assert not b1.overlaps(b2), (g1, g2)


def test_no_call_grey_sets_apart_the_cells_without_a_clear_call(run_json, s2d, tmp_path, seen):
    calls, group = s2d
    base = s2d_command(calls)
    code, p = run_json(*base, "--no-call", "grey", "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert p["result"]["size_mm"][0] == pytest.approx(89.0, abs=0.1)
    # the cells drawn of each group: 39 coloured, 64 light grey, 17 grey (14 without an estimate, 3 estimate only)
    kinds = [k for k, _ in seen["cells"].values()]
    assert len(kinds) == 120
    assert {k: kinds.count(k) for k in set(kinds)} == {"fold": 39, "no-call": 64, "na": 17}
    for (partner, roi), (kind, color) in seen["cells"].items():
        g = group[(partner, roi)]
        want = {"clear": "fold", "ci": "no-call", "small": "no-call", "hard": "no-call"}.get(g, "na")
        assert kind == want, (partner, roi, g)
        if kind == "no-call":
            assert same(color, to_rgb(PC.NO_CALL_COLOR))
    # the light grey is lighter than the na grey and not the colour of x1
    lum = lambda c: sum(to_rgb(c)) / 3                                          # noqa: E731
    assert lum(PC.NA_COLOR) + 0.03 < lum(PC.NO_CALL_COLOR) < lum(PC.fold_color(0.0)) - 0.03
    assert seen["info"]["cells"] == {"fold": 39, "hatch": 0, "na": 17, "no-call": 64}
    # the key: an entry of its own, then the na entry as given; none overlaps another or the colour bar title
    assert seen["info"]["key"] == ["no clear call", "not estimated"] and set(seen["key"]) == {"no-call", "na"}
    assert same(seen["key"]["no-call"], to_rgb(PC.NO_CALL_COLOR)) and same(seen["key"]["na"], to_rgb(PC.NA_COLOR))
    no_overlap(seen["boxes"])
    groups = {"clear call": 39, "no clear call": 64, "no clear call, interval includes ×1": 45,
              "no clear call, interval excludes ×1": 19, "estimate only": 3, "not estimated": 14}
    assert p["result"]["cell_groups"] == groups and p["result"]["grey_cells"] == {"not estimated": 14,
                                                                                  "estimate only": 3}
    cap = (tmp_path / "a.coloc.caption.md").read_text()
    for want in ("Cells by call (120 in all): 39 clear calls, coloured by their fold; 64 testable cells without a "
                 'clear call, drawn in light grey ("no clear call" in the key): 45 whose 95% interval includes ×1 '
                 "and 19 whose interval excludes ×1 but whose fold is small or whose hard-label run has the other "
                 "sign; 14 not estimated; 3 estimate only.",
                 "whose 95% window interval excludes ×1, whose fold is large enough (|log₂ fold| ≥ 0.5) and whose "
                 "hard-label run has the same sign.",
                 'Grey ("not estimated" in the key): 17 cells of two kinds'):
        assert want in cap, want
    assert "does not tell them apart" not in cap
    t = table(tmp_path / "a")
    cells = t[t["part"] == "cell"]
    assert cells["drawn_as"].value_counts().to_dict() == {"no-call": 64, "fold": 39, "na": 14 + 3}
    assert set(cells[cells["drawn_as"] == "no-call"]["status"]) == {"testable"}
    rec = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert rec["params"]["no_call"] == "grey" and rec["params"]["cell_groups"] == groups
    assert "no_call_color" not in rec["params"] and "no_call_label" not in rec["params"]
    assert "light grey) = testable without a clear call" in rec["notes"]["reading"]
    # without --na-label the grey entry does not read "no call" next to "no clear call"
    code, p = run_json(*[a for a in base if a not in ("--na-label", "not estimated")], "--no-call", "grey",
                       "-o", str(tmp_path / "b"))
    assert code == 0 and seen["info"]["key"] == ["no clear call", "not tested"]
    no_overlap(seen["boxes"])
    # the call without --no-call is as before: coloured by the fold, no entry, no count in the caption or Record
    code, p = run_json(*base, "-o", str(tmp_path / "c"))
    assert code == 0, p
    kinds = [k for k, _ in seen["cells"].values()]
    assert kinds.count("fold") == 39 + 64 and kinds.count("na") == 17
    assert seen["info"]["cells"] == {"fold": 103, "hatch": 0, "na": 17} and seen["info"]["key"] == ["not estimated"]
    assert "no_call" not in seen["info"] and "cell_groups" not in p["result"]
    assert "Cells by call" not in (tmp_path / "c.coloc.caption.md").read_text()
    t = table(tmp_path / "c")
    assert set(t[t["part"] == "cell"]["drawn_as"]) == {"fold", "na"}
    rec = json.loads((tmp_path / "c.coloc.plot.provenance.json").read_text())
    assert not {"no_call", "cell_groups"} & set(rec["params"]) and "clear call" not in rec["notes"]["reading"]
    # --no-call fill draws as before, and the caption counts the groups and says the figure does not tell them apart
    code, p = run_json(*base, "--no-call", "fill", "-o", str(tmp_path / "f"))
    assert code == 0 and seen["info"]["key"] == ["not estimated"]
    assert [k for k, _ in seen["cells"].values()].count("no-call-fill") == 64
    assert not any(same(c, to_rgb(PC.NO_CALL_COLOR)) for k, c in seen["cells"].values() if k == "no-call-fill")
    cap = (tmp_path / "f.coloc.caption.md").read_text()
    assert "64 testable cells without a clear call, coloured by their fold: 45 whose" in cap
    assert ("The 64 testable cells without a clear call are coloured by their estimate like the clear calls: the "
            "figure does not tell them apart.") in cap
    t = table(tmp_path / "f")
    assert (t["drawn_as"] == "no-call-fill").sum() == 64


def test_no_call_hatch_puts_dots_unlike_the_stripes_of_an_estimate_only(run_json, s2d, tmp_path, seen):
    calls, _ = s2d
    base = [a for a in s2d_command(calls) if a not in ("--estimate-only", "grey")]      # estimate only: stripes
    code, p = run_json(*base, "--no-call", "hatch", "-o", str(tmp_path / "h"))
    assert code == 0, p
    kinds = [k for k, _ in seen["cells"].values()]
    assert kinds.count("no-call-hatch") == 64 and kinds.count("hatch") == 3 and kinds.count("fold") == 39
    for kind, color in seen["cells"].values():
        if kind == "no-call-hatch":                                             # the fold, under the dots
            assert not same(color, to_rgb(PC.NO_CALL_COLOR))
    assert seen["dots"] == 64 + 1                                              # the cells and the key
    assert seen["outlines"] == 3 + 1                                           # only the striped cells and key
    assert seen["info"]["key"] == ["no clear call", "estimate only: too little support for a call", "not estimated"]
    no_overlap(seen["boxes"])
    cap = (tmp_path / "h.coloc.caption.md").read_text()
    assert ('64 testable cells without a clear call, coloured by their fold under grey dots ("no clear call" in '
            "the key)") in cap and "White stripes over the colour" in cap
    t = table(tmp_path / "h")
    assert t[t["part"] == "cell"]["drawn_as"].value_counts().to_dict() == {
        "no-call-hatch": 64, "fold": 39, "na": 14, "hatch": 3}


def test_no_call_label_and_color_of_ones_own(run_json, s2d, tmp_path, seen):
    calls, _ = s2d
    base = s2d_command(calls)
    code, p = run_json(*base, "--no-call", "grey", "--no-call-color", "#f2e6d9", "--no-call-label",
                       "not significant", "-o", str(tmp_path / "u"))
    assert code == 0, p
    assert seen["info"]["key"] == ["not significant", "not estimated"]
    assert same(seen["key"]["no-call"], to_rgb("#f2e6d9"))
    assert all(same(c, to_rgb("#f2e6d9")) for k, c in seen["cells"].values() if k == "no-call")
    assert 'drawn in the colour #f2e6d9 ("not significant" in the key)' in (tmp_path / "u.coloc.caption.md").read_text()
    rec = json.loads((tmp_path / "u.coloc.plot.provenance.json").read_text())
    assert rec["params"]["no_call_color"] == "#f2e6d9" and rec["params"]["no_call_label"] == "not significant"
    # the options where they are not used: a warning, and the figure as without them
    code, p = run_json(*base, "--no-call", "hatch", "--no-call-color", "#f2e6d9", "-o", str(tmp_path / "w1"))
    assert code == 0 and any("--no-call-color" in w and "--no-call grey" in w for w in p["warnings"])
    code, p = run_json(*base, "--no-call-label", "x", "-o", str(tmp_path / "w2"))
    assert code == 0 and any("--no-call-label" in w for w in p["warnings"]) and seen["info"]["key"] == [
        "not estimated"]
    code, p = run_json("plot", "coloc", calls, "--no-call", "grey", "--no-call-label", "x", "-o", str(tmp_path / "w3"))
    assert code == 0 and any("--no-call," in w and "--no-call-label" in w and "--style fold" in w
                             for w in p["warnings"])
    # errors the user can fix
    code, p = run_json(*base, "--no-call", "grey", "--no-call-color", "greyish", "-o", str(tmp_path / "e1"))
    assert code == 4 and "--no-call-color" in p["message"]
    code, p = run_json(*base, "--no-call", "grey", "--no-call-label", " ", "-o", str(tmp_path / "e2"))
    assert code == 4 and "--no-call-label" in p["message"]
    # a calls table without the column reason: the two kinds are told apart by the interval, as `coloc calls` does
    old = pd.read_csv(calls, sep="\t", dtype=str).drop(columns=["reason"])
    old.to_csv(tmp_path / "old.calls.tsv", sep="\t", index=False)
    code, p = run_json(*s2d_command(str(tmp_path / "old.calls.tsv")), "--no-call", "grey", "-o", str(tmp_path / "o"))
    assert code == 0, p
    assert p["result"]["cell_groups"]["no clear call, interval includes ×1"] == 45
    assert "whose fold is large enough and whose" in (tmp_path / "o.coloc.caption.md").read_text()   # no threshold
    # ... and without an interval either: the caption says they are not told apart, and guesses nothing
    old.loc[old["status"] == "testable", "ci_lo"] = ""
    old.to_csv(tmp_path / "old2.calls.tsv", sep="\t", index=False)
    code, p = run_json(*s2d_command(str(tmp_path / "old2.calls.tsv")), "--no-call", "grey", "-o",
                       str(tmp_path / "o2"))
    assert code == 0, p
    assert p["result"]["cell_groups"]["no clear call"] == 64
    assert p["result"]["cell_groups"]["no clear call, interval includes ×1"] is None
    assert "is not told apart" in (tmp_path / "o2.coloc.caption.md").read_text()


# ---------------------------------------------------------------- one key line per distinct look and text

def test_kinds_drawn_alike_with_one_text_share_one_key_line(run_json, s2d, tmp_path, seen):
    """--no-call grey and the not-estimated cells in one colour with one text: one key line, not two that look
    alike; the caption and the Record still count each kind."""
    calls, _ = s2d
    text = "not significant|testable"
    base = ("plot", "coloc", calls, "--style", "fold", "--estimate-only", "grey", "--no-call", "grey",
            "--no-call-color", "#dddddd", "--na-color", "#dddddd", "--na-label", text, "--no-call-label", text,
            "--color-title", "log₂ fold", "--color-ticks", "log2", *PRINT)
    code, p = run_json(*base, "-o", str(tmp_path / "m"))
    assert code == 0, p
    assert list(seen["key"]) == ["no-call+na"] and same(seen["key"]["no-call+na"], to_rgb("#dddddd"))
    assert seen["info"]["key"] == [text] and text in seen["texts"]                # the | kept
    assert [g for g, _ in seen["boxes"] if g.startswith("key-text:")] == ["key-text:no-call+na"]
    grey = [k for k, c in seen["cells"].values() if same(c, to_rgb("#dddddd"))]
    assert len(grey) == 81 and sorted(set(grey)) == ["na", "no-call"]
    assert seen["info"]["key_lines"] == [{"text": text, "kinds": {"no clear call": 64, "not estimated": 14,
                                                                  "estimate only": 3}}]
    assert not p["warnings"]
    cap = (tmp_path / "m.coloc.caption.md").read_text()
    for want in ("64 testable cells without a clear call, drawn in the colour #dddddd", "45 whose 95% interval "
                 "includes ×1 and 19 whose interval excludes ×1", f'Grey ("{text}" in the key): 17 cells of two kinds',
                 f'One key entry ("{text}") stands for 81 cells of three kinds, which the figure draws alike: 64 '
                 "testable without a clear call, 14 not estimated and 3 estimate only."):
        assert want in cap, want
    rec = json.loads((tmp_path / "m.coloc.plot.provenance.json").read_text())
    assert rec["params"]["key_lines"] == seen["info"]["key_lines"] and rec["params"]["key"] == [text]
    assert rec["params"]["cells"] == {"fold": 39, "hatch": 0, "na": 17, "no-call": 64}
    t = table(tmp_path / "m")
    assert t[t["part"] == "cell"]["drawn_as"].value_counts().to_dict() == {"no-call": 64, "fold": 39, "na": 17}
    # alike but worded apart: both lines stay, with one warning
    code, p = run_json(*base[:-len(PRINT)], "--no-call-label", "other", "-o", str(tmp_path / "w"))
    assert code == 0 and seen["info"]["key"] == ["other", text] and set(seen["key"]) == {"no-call", "na"}
    assert "key_lines" not in seen["info"]
    assert sum("two key entries look the same" in w for w in p["warnings"]) == 1
    # one text on two looks: the user changes a label or a colour
    code, p = run_json(*base, "--no-call-color", "#ebebeb", "-o", str(tmp_path / "e"))
    assert code == 4 and "--no-call-label" in p["message"] and "--no-call-color" in p["message"], p
    # key entries that differ today are drawn as before: one line each, no merge recorded, no warning
    code, p = run_json(*s2d_command(calls), "--no-call", "grey", "-o", str(tmp_path / "d"))
    assert code == 0 and seen["info"]["key"] == ["no clear call", "not estimated"]
    assert set(seen["key"]) == {"no-call", "na"} and "key_lines" not in seen["info"] and not p["warnings"]
    assert "One key entry" not in (tmp_path / "d.coloc.caption.md").read_text()
    assert PC.merge_key([("hatch", "a"), ("na", "b")], lambda k: ("#dddddd", None if k == "na" else "stripes")) == [
        (("hatch",), "a"), (("na",), "b")]


# ---------------------------------------------------------------- the clear calls marked (--mark-clear)

S2D_SPEC = ('cartoagent-spec: 1\nplot coloc:\n  style: fold\n  no-call: fill\n  estimate-only: grey\n'
            '  na-color: "#dddddd"\n  na-label: "not testable"\n  mark-clear: outline\n  mark-color: "#000000"\n'
            '  mark-width-pt: 0.8\n  mark-label: "significant (clear call)"\n')


def mark_command(calls, *more):
    return ("plot", "coloc", calls, *more, "--color-title", "log₂ fold", "--color-ticks", "log2", "--rows",
            ",".join(S2D_ROWS), "--cols", ",".join(S2D_COLS), "--label-mode", "members:name", *PRINT)


def marks(seen):
    """{(partner, region): the mark's patch} of the cells, and the key's mark (or None)."""
    out = {tuple(g.split(":")[1:]): q for g, q in seen["patches"].items() if g.startswith("mark:")}
    return out, seen["patches"].get("key-mark")


def inside(inner, outer):
    """The patch `inner`, with half its line width, lies within the rectangle patch `outer` (mm)."""
    t = inner.get_linewidth() * 25.4 / 72 / 2
    a, b = inner.get_bbox(), outer.get_bbox()
    e = 1e-9
    return (a.x0 - t >= b.x0 - e and a.y0 - t >= b.y0 - e and a.x1 + t <= b.x1 + e and a.y1 + t <= b.y1 + e)


def test_mark_clear_outline_frames_the_clear_calls_on_every_testable_colour(run_json, s2d, tmp_path, seen):
    """The spec of the request: every testable cell coloured by its fold, the clear calls framed, grey only for
    the cells that are not testable."""
    from matplotlib.patches import Rectangle
    calls, group = s2d
    spec = tmp_path / "s2d.spec.yaml"
    spec.write_text(S2D_SPEC, encoding="utf-8")
    code, p = run_json("spec", "check", str(spec))
    assert code == 0, p
    code, p = run_json(*mark_command(calls, "--spec", str(spec)), "-o", str(tmp_path / "m"))
    assert code == 0, p
    assert p["result"]["size_mm"][0] == pytest.approx(89.0, abs=0.1)              # --print-width-mm 89 --trim
    t = table(tmp_path / "m")
    cells = t[t["part"] == "cell"]
    l2 = {(r.partner, r.roi): r.log2fold for r in cells.itertuples()}
    kinds = [k for k, _ in seen["cells"].values()]
    assert {k: kinds.count(k) for k in set(kinds)} == {"fold": 39, "no-call-fill": 64, "na": 17}
    for (partner, roi), (kind, color) in seen["cells"].items():
        if kind == "na":                                                          # not testable: grey
            assert group[(partner, roi)] in ("absent", "rare", "few") and same(color, to_rgb("#dddddd"))
        else:                                                                     # the fill is the fold
            assert same(color, PC.fold_color(l2[(partner, roi)]))
    # exactly 39 frames, each on a clear cell and inside it, in black at 0.8 pt
    m, key_mark = marks(seen)
    assert len(m) == 39 and {group[c] for c in m} == {"clear"}
    for (partner, roi), q in m.items():
        assert isinstance(q, Rectangle) and not q.get_fill() and same(q.get_edgecolor(), (0, 0, 0))
        assert q.get_linewidth() == pytest.approx(0.8)
        cell = seen["patches"][f"cell:{partner}:{roi}:fold"]
        assert inside(q, cell) and q.get_bbox().width < cell.get_width()
    assert seen["frames"] == 39 + 1                                               # and the key's
    # the key: the colour bar, one grey entry, one entry with the frame; nothing overlaps
    assert seen["info"]["key"] == ["not testable", "significant (clear call)"]
    assert list(seen["key"]) == ["na", "mark"] and same(seen["key"]["mark"], to_rgb("white"))
    assert isinstance(key_mark, Rectangle) and inside(key_mark, seen["patches"]["key:mark"])
    assert [g for g, _ in seen["boxes"] if g.startswith("key-text:")] == ["key-text:na", "key-text:mark"]
    no_overlap(seen["boxes"])
    # the caption: the mark, the rule, and the cells of each group, without "does not tell them apart"
    cap = (tmp_path / "m.coloc.caption.md").read_text()
    for want in ("Cells by call (120 in all): 39 clear calls, coloured by their fold; 64 testable cells without a "
                 "clear call, coloured by their fold: 45 whose",
                 'A black frame inside the cell marks each of the 39 clear calls ("significant (clear call)" in the '
                 "key). A clear call is a testable cell",
                 "whose fold is large enough (|log₂ fold| ≥ 0.5) and whose hard-label run has the same sign.",
                 'Grey ("not testable" in the key): 17 cells of two kinds'):
        assert want in cap, want
    assert "does not tell them apart" not in cap
    # the drawn table: the mark of each cell; drawn_as as without the mark
    assert cells["mark"].fillna("").value_counts().to_dict() == {"outline": 39, "": 81}
    assert set(cells[cells["mark"] == "outline"]["status"]) == {"clear"}
    assert cells["drawn_as"].value_counts().to_dict() == {"no-call-fill": 64, "fold": 39, "na": 17}
    # the Record and the result
    rec = json.loads((tmp_path / "m.coloc.plot.provenance.json").read_text())
    want = {"mark_clear": "outline", "mark_count": 39, "mark_color": "#000000", "mark_width_pt": 0.8,
            "mark_label": "significant (clear call)"}
    assert {k: rec["params"][k] for k in want} == want and "mark_size_mm" not in rec["params"]
    assert {k: p["result"][k] for k in want} == want
    assert p["result"]["cell_groups"]["clear call"] == 39 and rec["params"]["no_call"] == "fill"
    assert "a frame inside the cell = clear call" in rec["notes"]["reading"]


def test_mark_clear_dot_is_black_on_light_fills_and_white_on_dark(run_json, s2d, tmp_path, seen):
    from matplotlib.patches import Ellipse
    calls, group = s2d
    t = pd.read_csv(calls, sep="\t", dtype=str)                    # a third of the clear calls stronger: dark fills
    clear = t.index[t["status"] == "clear"]
    for ix in clear[::3]:
        t.loc[ix, "log2fold"] = "1.9" if float(t.loc[ix, "log2fold"]) > 0 else "-1.9"
    t.to_csv(tmp_path / "strong.calls.tsv", sep="\t", index=False)
    base = mark_command(str(tmp_path / "strong.calls.tsv"), "--style", "fold", "--no-call", "fill",
                        "--estimate-only", "grey", "--na-label", "not testable", "--mark-clear", "dot")
    code, p = run_json(*base, "-o", str(tmp_path / "d"))
    assert code == 0, p
    assert p["result"]["size_mm"][0] == pytest.approx(89.0, abs=0.1)
    m, key_mark = marks(seen)
    assert len(m) == 39 and {group[c] for c in m} == {"clear"}
    cw, ch = seen["info"]["cell_mm"]
    inks = []
    for (partner, roi), q in m.items():
        assert isinstance(q, Ellipse) and q.width == pytest.approx(PC.MARK_SIZE * min(cw, ch), abs=1e-3)
        fill = seen["cells"][(partner, roi)][1]
        inks.append(PC.mark_ink(fill))
        assert same(q.get_facecolor(), to_rgb(inks[-1]))
        cell = seen["patches"][f"cell:{partner}:{roi}:fold"].get_bbox()
        assert cell.x0 < q.center[0] - q.width / 2 and q.center[0] + q.width / 2 < cell.x1
    assert inks.count("#ffffff") == 13 and inks.count("#000000") == 26              # the stronger third: white
    assert PC.mark_ink(PC.fold_color(2.0)) == PC.mark_ink(PC.fold_color(-2.0)) == "#ffffff"
    assert PC.mark_ink(PC.fold_color(0.0)) == PC.mark_ink(PC.fold_color(0.5)) == "#000000"
    assert seen["info"]["key"] == ["not testable", "clear call"] and isinstance(key_mark, Ellipse)
    no_overlap(seen["boxes"])
    t = table(tmp_path / "d")
    assert t[t["part"] == "cell"]["mark"].fillna("").value_counts().to_dict() == {"dot": 39, "": 81}
    cap = (tmp_path / "d.coloc.caption.md").read_text()
    assert ('A dot at the centre of the cell, black on a light fill and white on a dark one, marks each of the 39 '
            'clear calls ("clear call" in the key).') in cap
    # a colour and a size of one's own
    code, p = run_json(*base, "--mark-color", "#00aa00", "--mark-size-mm", "0.6", "-o", str(tmp_path / "d2"))
    assert code == 0 and not p["warnings"], p
    m, _ = marks(seen)
    assert all(same(q.get_facecolor(), to_rgb("#00aa00")) and q.width == pytest.approx(0.6) for q in m.values())
    assert p["result"]["mark_color"] == "#00aa00" and p["result"]["mark_size_mm"] == 0.6
    assert "A dot in the colour #00aa00 at the centre of the cell marks" in (tmp_path / "d2.coloc.caption.md").read_text()


def test_mark_clear_goes_with_every_no_call_and_estimate_only(run_json, s2d, tmp_path, seen):
    calls, group = s2d
    for i, (nc, est, n_key) in enumerate((("grey", "grey", ["no clear call", "not tested", "clear call"]),
                                          ("hatch", "hatch", ["no clear call", "estimate only: too little support "
                                                              "for a call", "not estimated", "clear call"]),
                                          ("fill", "fill", ["not estimated", "clear call"]))):
        code, p = run_json(*mark_command(calls, "--style", "fold", "--no-call", nc, "--estimate-only", est,
                                         "--mark-clear", "outline"), "-o", str(tmp_path / f"c{i}"))
        assert code == 0, p
        m, _ = marks(seen)
        assert len(m) == 39 and {group[c] for c in m} == {"clear"}
        assert seen["info"]["key"] == n_key
        no_overlap(seen["boxes"])
        assert p["result"]["size_mm"][0] == pytest.approx(89.0, abs=0.1)
    # transposed: the same 39 cells
    code, p = run_json(*mark_command(calls, "--style", "fold", "--transpose", "--mark-clear", "dot"),
                       "-o", str(tmp_path / "tr"))
    assert code == 0, p
    m, _ = marks(seen)
    assert len(m) == 39 and {group[c] for c in m} == {"clear"}


def test_without_mark_clear_nothing_changes(run_json, s2d, tmp_path, seen):
    calls, _ = s2d
    base = s2d_command(calls)
    code, p = run_json(*base, "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert not marks(seen)[0] and marks(seen)[1] is None and "mark" not in seen["key"]
    assert not [k for k in p["result"] if k.startswith("mark")] and "cell_groups" not in p["result"]
    rec = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert not [k for k in rec["params"] if k.startswith("mark")] and "cell_groups" not in rec["params"]
    assert "mark" not in table(tmp_path / "a").columns
    assert "Cells by call" not in (tmp_path / "a.coloc.caption.md").read_text()
    # --mark-clear none: as without it
    code, p = run_json(*base, "--mark-clear", "none", "-o", str(tmp_path / "b"))
    assert code == 0 and not p["warnings"], p
    for ext in ("caption.md", "tsv", "png"):
        assert (tmp_path / f"a.coloc.{ext}").read_bytes() == (tmp_path / f"b.coloc.{ext}").read_bytes(), ext


def test_mark_options_warnings_and_errors(run_json, s2d, tmp_path, seen):
    calls, _ = s2d
    base = s2d_command(calls)
    # the look of a mark without a mark: a warning, nothing marked
    code, p = run_json(*base, "--mark-color", "#ff0000", "--mark-label", "x", "-o", str(tmp_path / "w1"))
    assert code == 0 and not marks(seen)[0]
    assert any("--mark-color, --mark-label" in w and "--mark-clear outline or dot" in w for w in p["warnings"]), p
    code, p = run_json(*base, "--mark-clear", "outline", "--mark-size-mm", "1", "-o", str(tmp_path / "w2"))
    assert code == 0 and any("--mark-size-mm" in w and "dot only" in w for w in p["warnings"])
    assert "mark_size_mm" not in p["result"]
    code, p = run_json(*base, "--mark-clear", "dot", "--mark-width-pt", "1", "-o", str(tmp_path / "w3"))
    assert code == 0 and any("--mark-width-pt" in w and "outline only" in w for w in p["warnings"])
    assert "mark_width_pt" not in p["result"]
    code, p = run_json(*base, "--mark-clear", "dot", "--mark-size-mm", "9", "-o", str(tmp_path / "w4"))
    assert code == 0 and any("larger than" in w for w in p["warnings"])
    # --style calls: named with the other options of the fold style
    code, p = run_json("plot", "coloc", calls, "--mark-clear", "outline", "--mark-label", "x", "-o",
                       str(tmp_path / "w5"))
    assert code == 0 and any("--mark-clear, --mark-label" in w and "--style fold only" in w for w in p["warnings"])
    # errors the user can fix
    for i, (opts, word) in enumerate(((("--mark-color", "greyish"), "--mark-color"),
                                      (("--mark-label", " "), "--mark-label"),
                                      (("--mark-width-pt", "0"), "--mark-width-pt"),
                                      (("--mark-size-mm", "-1"), "--mark-size-mm"))):
        code, p = run_json(*base, "--mark-clear", "outline", *opts, "-o", str(tmp_path / f"e{i}"))
        assert code == 4 and word in p["message"], p
    # a figure without a clear call: no mark, no key entry, the caption says so
    t = pd.read_csv(calls, sep="\t", dtype=str)
    t.loc[t["status"] == "clear", "status"] = "testable"
    t.to_csv(tmp_path / "none.calls.tsv", sep="\t", index=False)
    code, p = run_json(*s2d_command(str(tmp_path / "none.calls.tsv")), "--mark-clear", "outline",
                       "-o", str(tmp_path / "n"))
    assert code == 0 and not marks(seen)[0] and seen["info"]["key"] == ["not estimated"]
    assert p["result"]["mark_count"] == 0
    assert "no cell of the figure is one" in (tmp_path / "n.coloc.caption.md").read_text()


# ---------------------------------------------------------------- what the caption reports (--caption)

def fold_only(calls):
    return ("plot", "coloc", calls, "--style", "fold", "--no-call", "fill", "--estimate-only", "fill",
            "--mark-clear", "none", "--na-label", "no estimate (program < 0.1%)", "--rows", ",".join(S2D_ROWS),
            "--cols", ",".join(S2D_COLS), "--label-mode", "members:name", *PRINT)


def test_caption_figure_reports_only_what_a_fold_figure_draws(run_json, s2d, tmp_path):
    calls, group = s2d
    code, p = run_json(*fold_only(calls), "-o", str(tmp_path / "full"))
    assert code == 0, p
    full = (tmp_path / "full.coloc.caption.md").read_text()
    assert "By those calls" in full and "caption" not in p["result"]            # the default: as before
    code, p = run_json(*fold_only(calls), "--caption", "figure", "-o", str(tmp_path / "fig"))
    assert code == 0, p
    cap = (tmp_path / "fig.coloc.caption.md").read_text()
    shown = "no interval, call or test is shown"
    assert shown in cap
    rest = cap.replace(shown, "")
    for word in ("clear", "testable", "estimate only", "interval", "95%", "replicat", "call", "threshold"):
        assert word not in rest, word
    assert "observed / expected" in cap and "clipped at ×0.25 and ×4" in cap
    assert '("no estimate (program < 0.1%)" in the key)' in cap and "14 cells:" in cap
    assert p["result"]["caption"] == "figure"
    rec = json.loads((tmp_path / "fig.coloc.plot.provenance.json").read_text())
    assert rec["params"]["caption"] == "figure"
    # the table beside the figure keeps the calls
    assert (tmp_path / "fig.coloc.tsv").read_text() == (tmp_path / "full.coloc.tsv").read_text()
    # the same words set from a figure spec
    code, p = run_json(*fold_only(calls), "--set", "caption=figure", "-o", str(tmp_path / "set"))
    assert code == 0, p
    assert shown in (tmp_path / "set.coloc.caption.md").read_text()


def test_caption_figure_keeps_the_calls_a_figure_draws_and_none_writes_no_file(run_json, s2d, tmp_path):
    calls, _ = s2d
    cmd = [a for a in fold_only(calls)]
    cmd[cmd.index("--mark-clear") + 1] = "outline"
    code, p = run_json(*cmd, "--caption", "figure", "-o", str(tmp_path / "m"))
    assert code == 0, p
    cap = (tmp_path / "m.coloc.caption.md").read_text()
    assert "marks each of the 39 clear calls" in cap and "A clear call is a testable cell" in cap
    assert "By those calls" not in cap and "no interval, call or test is shown" not in cap
    code, p = run_json(*fold_only(calls), "--caption", "none", "-o", str(tmp_path / "n"))
    assert code == 0, p
    assert not (tmp_path / "n.coloc.caption.md").exists() and (tmp_path / "n.coloc.tsv").exists()
    rec = json.loads((tmp_path / "n.coloc.plot.provenance.json").read_text())
    assert rec["params"]["caption"] == "none" and not any("caption.md" in f for f in rec["params"]["also_written"])


# ---------------------------------------------------------------- the caption reworded by the user

def test_caption_sentences_are_reworded_and_hidden_from_the_command_line_and_a_spec(run_json, s2d, tmp_path):
    calls, _ = s2d
    code, p = run_json(*fold_only(calls), "-o", str(tmp_path / "a"))
    assert code == 0, p
    full = (tmp_path / "a.coloc.caption.md").read_text()
    rec0 = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert "spec" not in rec0["params"] and "caption_texts" not in p["result"]
    code, p = run_json(*fold_only(calls), "--caption-hide", "By those calls*", "--caption-text",
                       "The colour is the fold alone*=Only the fold is shown.", "--list-caption",
                       "-o", str(tmp_path / "b"))
    assert code == 0, p
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert "By those calls" not in cap and "Only the fold is shown." in cap and cap.endswith("\n")
    assert "a strong colour is not by itself" not in cap
    # nothing else changed: the first sentences and the last one are as the command wrote them
    from cartoagent.figspec import caption_sentences
    old, new = [s for s, _ in caption_sentences(full.rstrip())], [s for s, _ in caption_sentences(cap.rstrip())]
    assert len(new) == len(old) - 1 and new[:3] == old[:3] and new[-1] == old[-1]
    rows = p["result"]["caption_texts"]
    assert [r["n"] for r in rows] == [1, 1] and rows[1]["hidden"] and rows[0]["new"] == "Only the fold is shown."
    assert p["result"]["caption_sentences"][0]["sentences"] == new
    rec = json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())
    assert rec["params"]["spec"]["caption_texts"] == [
        {"match": "The colour is the fold alone*", "new": "Only the fold is shown.", "from": "--caption-text"},
        {"match": "By those calls*", "hidden": True, "from": "--caption-hide"}]
    # the same from a spec; under `all:` a rewording that meets no sentence is skipped, under the command it is not
    spec = tmp_path / "s.yaml"
    spec.write_text('cartoagent-spec: 1\nall:\n  caption-texts:\n    - {match: "No such sentence*", hide: true}\n'
                    'plot coloc:\n  caption-texts:\n    - {match: "By those calls*", hide: true}\n')
    code, p = run_json("spec", "check", str(spec))
    assert code == 0, p
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "-o", str(tmp_path / "c"))
    assert code == 0, p
    assert "By those calls" not in (tmp_path / "c.coloc.caption.md").read_text()
    # a rewording that meets no sentence: exit 4, with the sentences
    code, p = run_json(*fold_only(calls), "--caption-hide", "By thse calls*", "-o", str(tmp_path / "d"))
    assert code == 4 and "matched no sentence" in str(p) and "Neighbours of" in str(p)
    code, p = run_json(*fold_only(calls), "--caption-text", "By those calls*=", "-o", str(tmp_path / "e"))
    assert code == 4 and "--caption-hide" in str(p)


# ---------------------------------------------------------------- a caption of one's own (--caption-file)

TEMPLATE = ("**Neighbours of focus {params.focus}** ({params.radius} µm disk; {params.cells.na} cells without an "
            "estimate; {params.print_width_mm} mm wide, trimmed: {params.trim.trimmed}; regions {params.cols}).\n\n"
            "{sentence.1}\n\n{caption}\n\nBraces as written: {{like this}}.\n")


def test_caption_file_fills_a_template_with_the_fields_of_the_figure(run_json, s2d, tmp_path):
    calls, _ = s2d
    code, p = run_json(*fold_only(calls), "-o", str(tmp_path / "a"))
    assert code == 0, p
    full = (tmp_path / "a.coloc.caption.md").read_text().rstrip()
    assert "caption_file" not in p["result"] and "caption_fields" not in p["result"]     # nothing without the option
    from cartoagent.figspec import caption_sentences
    first = caption_sentences(full)[0][0]
    tpl = tmp_path / "cap.md"
    tpl.write_text(TEMPLATE)
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "b"))
    assert code == 0, p
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert cap == ("**Neighbours of focus 7** (15 µm disk; 14 cells without an estimate; 89 mm wide, trimmed: yes; "
                   f"regions R1, R2, R3, R4, R5, R6, R7, R8).\n\n{first}\n\n{full}\n\nBraces as written: "
                   "{like this}.\n")
    assert p["result"]["caption_file"] == str(tpl)
    rec = json.loads((tmp_path / "b.coloc.plot.provenance.json").read_text())
    assert rec["params"]["spec"]["caption_file"] == str(tpl)
    entry = [e for e in rec["inputs"]["spec"] if e.get("option") == "caption-file"]
    assert len(entry) == 1 and entry[0]["file"] == str(tpl) and entry[0]["sha256"]
    # with --caption-hide: the template gets the caption as reworded, and its sentences are counted after it
    tpl.write_text("{caption}\n\nLast: {sentence.12}")
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "--caption-hide", "By those calls*",
                       "-o", str(tmp_path / "c"))
    assert code == 0, p
    cap = (tmp_path / "c.coloc.caption.md").read_text()
    assert "By those calls" not in cap and cap.endswith("\n")
    assert cap.split("\n\n")[-1] == "Last: " + caption_sentences(full)[-1][0] + "\n"
    # the line that figure rewording adds comes after the filled template
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "--text", "R1=Region 1",
                       "-o", str(tmp_path / "d"))
    assert code == 0, p
    cap = (tmp_path / "d.coloc.caption.md").read_text()
    assert cap.startswith(full[:40]) and cap.rstrip().endswith('"R1" -> "Region 1".')
    assert "Last: " in cap and cap.index("Last: ") < cap.index("Text reworded on the figure")


def test_caption_file_errors_say_which_fields_there_are(run_json, s2d, tmp_path):
    calls, _ = s2d
    tpl = tmp_path / "cap.md"
    # a field the figure lacks: exit 4 after drawing, with the fields; the caption stays as the command wrote it
    tpl.write_text("Disk {params.radiuss} µm. {caption}")
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "a"))
    assert code == 4 and "{params.radiuss} is not a field" in str(p)
    assert "params.radius" in str(p) and "sentence.1 to sentence.13" in str(p) and "--list-caption-fields" in str(p)
    assert (tmp_path / "a.coloc.caption.md").read_text().startswith("Neighbours of")
    for text, want in (("{sentence.99}", "the caption has 13 sentence"),
                       ("{params.cells}", "name one inside it, e.g. {params.cells.fold}")):
        tpl.write_text(text)
        code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "b"))
        assert code == 4 and want in str(p), p
    # a malformed template or an unknown kind of field: exit 4 before anything is drawn
    for text, want in (("Focus {params.focus", "no '}' closes"), ("a } alone", "no '{' opens"),
                       ("{focus}", "{focus} is not a field"), ("{sentence.x}", "a whole number from 1")):
        tpl.write_text(text)
        code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "early"))
        assert code == 4 and want in str(p), p
        assert not (tmp_path / "early.coloc.png").exists()
    code, p = run_json(*fold_only(calls), "--caption-file", str(tmp_path / "none.md"), "-o", str(tmp_path / "e"))
    assert code == 4 and "cannot read the caption template" in str(p) and not (tmp_path / "e.coloc.png").exists()
    # --caption none writes no caption file, so there is nothing to fill
    tpl.write_text("{caption}")
    code, p = run_json(*fold_only(calls), "--caption", "none", "--caption-file", str(tpl), "-o", str(tmp_path / "n"))
    assert code == 4 and "--caption none" in str(p)


def test_list_caption_fields(run_json, s2d, tmp_path):
    calls, _ = s2d
    code, p = run_json(*fold_only(calls), "--list-caption-fields", "-o", str(tmp_path / "a"))
    assert code == 0, p
    (one,) = p["result"]["caption_fields"]
    assert one["caption"].endswith("a.coloc.caption.md")
    f = one["fields"]
    assert str(f["params.radius"]) == "15" and f["params.cells.na"] == 14 and f["result.status_counts.clear"] == 39
    assert f["sentence.1"].startswith("Neighbours of") and f["caption"].startswith(f["sentence.1"])
    assert not any(k.startswith("result.caption_fields") for k in f)
    # nothing else changes: the caption is the one the command wrote
    code, p = run_json(*fold_only(calls), "-o", str(tmp_path / "b"))
    assert (tmp_path / "a.coloc.caption.md").read_text() == (tmp_path / "b.coloc.caption.md").read_text()


def test_caption_file_from_a_spec(run_json, s2d, tmp_path):
    calls, _ = s2d
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "all.md").write_text("ALL {params.focus}\n")
    (specs / "own.md").write_text("OWN {params.radius}\n")
    (tmp_path / "cli.md").write_text("CLI {sentence.1}\n")
    # under `all:`, relative to the spec file
    spec = specs / "s.yaml"
    spec.write_text("cartoagent-spec: 1\nall:\n  caption-file: all.md\n")
    code, p = run_json("spec", "check", str(spec))
    assert code == 0, p
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert (tmp_path / "a.coloc.caption.md").read_text() == "ALL 7\n"
    rec = json.loads((tmp_path / "a.coloc.plot.provenance.json").read_text())
    assert rec["params"]["spec"]["caption_file"] == "all.md"
    assert any(e.get("option") == "caption-file" and e["file"] == str(specs / "all.md") and e["sha256"]
               for e in rec["inputs"]["spec"])
    # the command's section wins over `all:`, and the command line over both
    spec.write_text("cartoagent-spec: 1\nall:\n  caption-file: all.md\nplot coloc:\n  caption-file: own.md\n")
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "-o", str(tmp_path / "b"))
    assert code == 0 and (tmp_path / "b.coloc.caption.md").read_text() == "OWN 15\n"
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "--caption-file", str(tmp_path / "cli.md"),
                       "-o", str(tmp_path / "c"))
    assert code == 0 and (tmp_path / "c.coloc.caption.md").read_text().startswith("CLI Neighbours of")
    # --dump-spec writes the key, its path relative to the spec it writes
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "--dump-spec", str(tmp_path / "d.yaml"),
                       "-o", str(tmp_path / "d"))
    assert code == 0 and "caption-file: specs/own.md" in (tmp_path / "d.yaml").read_text()
    # under `all:`, a command that writes no caption file skips it; under the command it does not
    spec.write_text("cartoagent-spec: 1\nall:\n  caption-file: all.md\n")
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "--caption", "none", "-o", str(tmp_path / "e"))
    assert code == 0 and not (tmp_path / "e.coloc.caption.md").exists()
    spec.write_text("cartoagent-spec: 1\nplot coloc:\n  caption-file: all.md\n")
    code, p = run_json(*fold_only(calls), "--spec", str(spec), "--caption", "none", "-o", str(tmp_path / "f"))
    assert code == 4 and "--caption none" in str(p)
    # `spec check` reads the template
    (specs / "bad.md").write_text("{params.focus")
    (specs / "kind.md").write_text("{focus}")
    spec.write_text("cartoagent-spec: 1\nall:\n  caption-file: bad.md\nplot coloc:\n  caption-file: kind.md\n"
                    "plot neighbours:\n  caption-file: missing.md\n")
    code, p = run_json("spec", "check", str(spec))
    problems = p["result"]["files"][0]["problems"]
    assert code == 4 and len(problems) == 3, problems
    assert "no '}' closes" in problems[0] and "{focus} is not a field" in problems[1]
    assert "cannot read" in problems[2]


def test_nb_step_passes_caption_file():
    from cartoagent.nb import _option_args
    assert _option_args({"caption_file": "x.md", "list_caption_fields": True}) == [
        "--caption-file", "x.md", "--list-caption-fields"]


def test_caption_file_on_plot_neighbours_uses_its_own_fields(run_json, tmp_path):
    from test_plot_neighbours_more import contacts, write
    ct = write(tmp_path, "t.contacts.tsv", contacts(own=True))
    tpl = tmp_path / "cap.md"
    tpl.write_text("Region {params.rois} ({params.windows_used.R1} windows; {params.cells.dot} dots). {sentence.2}")
    code, p = run_json("plot", "neighbours", ct, "--order", "given", "--min-share", "0", "--roi", "R1",
                       "--caption-file", str(tpl), "-o", str(tmp_path / "a"))
    assert code == 0, p
    assert (tmp_path / "a.neighbours.caption.md").read_text() == (
        "Region R1 (14 windows; 20 dots). Rows are the label whose neighbourhood is described, columns the "
        "neighbouring label.\n")
    # a field of `plot coloc` is not one of this figure
    tpl.write_text("{params.focus}")
    code, p = run_json("plot", "neighbours", ct, "--order", "given", "--min-share", "0", "--roi", "R1",
                       "--caption-file", str(tpl), "-o", str(tmp_path / "b"))
    assert code == 4 and "{params.focus} is not a field" in str(p) and "params.rois" in str(p)


def test_caption_file_edge_cases(run_json, s2d, tmp_path):
    calls, _ = s2d
    code, p = run_json(*fold_only(calls), "-o", str(tmp_path / "a"))
    full = (tmp_path / "a.coloc.caption.md").read_text()
    tpl = tmp_path / "cap.md"
    # braces beside fields, and braces in a filled-in value: a value is never read as a template again
    tpl.write_text("{{{params.focus}}} {{}} {{{{x}}}} {caption}")
    code, p = run_json(*fold_only(calls), "--caption-text", "Rows are partner labels*={params.focus} {{ } {nope}",
                       "--caption-file", str(tpl), "-o", str(tmp_path / "b"))
    assert code == 0, p
    cap = (tmp_path / "b.coloc.caption.md").read_text()
    assert cap.startswith("{7} {} {{x}} ") and "{params.focus} {{ } {nope} Colour: fold" in cap
    # a template with a byte-order mark; a digit that is not 0-9 is not a number (exit 4, no traceback)
    tpl.write_bytes(b"\xef\xbb\xbfFocus {params.focus}")
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "c"))
    assert code == 0 and (tmp_path / "c.coloc.caption.md").read_text() == "Focus 7\n"
    for text, want in (("{sentence.²}", "a whole number from 1"), (" \n", "is empty")):
        tpl.write_text(text)
        code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "early"))
        assert code == 4 and want in str(p), p
        assert not (tmp_path / "early.coloc.png").exists()
    tpl.write_text("{params.rows.²}")
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "-o", str(tmp_path / "d"))
    assert code == 4 and "is not a field of this figure" in str(p)
    # an empty path is an error, not a run without the template
    code, p = run_json(*fold_only(calls), "--caption-file", "", "-o", str(tmp_path / "e"))
    assert code == 4 and "takes the path" in str(p) and not (tmp_path / "e.coloc.png").exists()
    # a template with a problem leaves the caption whole, and the line of the figure rewording is still added
    tpl.write_text("{params.nope}")
    code, p = run_json(*fold_only(calls), "--caption-file", str(tpl), "--text", "R1=Region 1",
                       "-o", str(tmp_path / "f"))
    assert code == 4
    cap = (tmp_path / "f.coloc.caption.md").read_text()
    assert cap.startswith(full.rstrip()) and cap.rstrip().endswith('"R1" -> "Region 1".')
    # a dry run reads and checks the template, and writes nothing
    spec = tmp_path / "s.yaml"
    tpl.write_text("Focus {params.focus}")
    spec.write_text("cartoagent-spec: 1\nall:\n  caption-file: cap.md\n")
    code, p = run_json("--dry-run", *fold_only(calls), "--spec", str(spec), "-o", str(tmp_path / "g"))
    assert code == 0 and not (tmp_path / "g.coloc.caption.md").exists() and "caption_file" not in p["result"]
