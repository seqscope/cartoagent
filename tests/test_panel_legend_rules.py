"""`cartoagent plot panel`: the options of the legend inside the map (--legend-inside-where, -ncol, -box, -chip,
-offset-mm) from a Figure spec and their mistakes, and the scale bar that keeps one corner and gives way to the
legend. Synthetic maps with `cartoagent draw` sidecars; places are read from the command's result."""

import json

import numpy as np
import pytest
from PIL import Image

from cartoagent import panel_print as PP, tools
from cartoagent.orient import Orient, write_sidecar

UPP = 0.5
ORIGIN = (1000.0, 2000.0)
COLORS = np.array([(0, 0, 0), (230, 60, 60), (60, 200, 90), (70, 110, 240)], "uint8")
EDGE = PP.EDGE_MM


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _map(path, density, w=460, h=460, seed=0):
    """A w x h px label map at 0.5 µm/px with `density` of its pixels drawn (three colours on black)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    lab = np.where(rng.random((h, w)) < density, 1 + (xx // 40 + yy // 60) % 3, 0)
    Image.fromarray(COLORS[lab]).save(path)
    write_sidecar(path, Orient.parse("raw").place(ORIGIN[0], ORIGIN[1], UPP, w, h), {"kind": "factors"})
    return str(path)


def _legend(tmp_path):
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nt12-f48\t1\tMyofiber\t#e63c3c\n"
                                         "t12-f48\t2\tStroma\t#3cc85a\nt12-f48\t3\tVessel\t#466ef0\n")
    return f"t12-f48:{tmp_path / 'colors.tsv'}:1,2,3"


DENSITIES = (0.0, 0.05, 0.4, 0.9)


def test_options_come_from_a_spec_and_mistakes_exit_4(tmp_path, run_json):
    legend = _legend(tmp_path)
    m = _map(tmp_path / "m.png", 0.3)
    base = ["plot", "panel", m, "-o", str(tmp_path / "s"), "--panel-mm", "23", "--dpi", "300", "--legend-inside",
            legend]
    code, res = run_json(*base, "--set", "legend-inside-where=upper-right", "--set", "legend-inside-chip=number",
                         "--set", "legend-inside-box=alpha=0.9")
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert rec["where"] == "upper-right" and rec["chip"] == "number" and rec["box"]["alpha"] == 0.9
    for bad, word in ((["--legend-inside-box", "colour=red"], "fill"), (["--legend-inside-box", "alpha=2"], "alpha"),
                      (["--legend-inside-box", "fill=notacolour"], "colour"),
                      (["--legend-inside-offset-mm", "3"], "DX,DY"), (["--legend-inside-offset-mm", "-1,2"], "0"),
                      (["--legend-inside-ncol", "0"], "1 or more")):
        code, res = run_json(*base, *[f"{bad[0]}={bad[1]}"])
        assert code == 4 and word in json.dumps(res, ensure_ascii=False), (bad, res)


# ---------------------------------------------------------------- the scale bar keeps its corner, or gives way

def test_scale_bar_corner_is_the_same_on_every_map_and_moves_for_the_legend(tmp_path, run_json):
    legend = _legend(tmp_path)
    maps = [_map(tmp_path / f"m{i}.png", d, seed=i) for i, d in enumerate(DENSITIES)]
    for where in ("lower-right", "upper-left"):
        bars = []
        for i, m in enumerate(maps):
            code, res = run_json("plot", "panel", m, "-o", str(tmp_path / f"bar{i}"), "--panel-mm", "23", "--dpi",
                                 "300", "--scale-bar", "50", "--scale-bar-where", where)
            assert code == 0, res
            bars.append(res["result"]["scale_bars"][0])
        assert all((b["where"], b["x_mm"], b["y_mm"]) == (where, bars[0]["x_mm"], bars[0]["y_mm"]) for b in bars)
    assert bars[0]["x_mm"] == pytest.approx(EDGE) and bars[0]["y_mm"] == pytest.approx(EDGE)
    # the legend takes the bar's corner: the bar goes across, to the lower left
    wide = _map(tmp_path / "wide.png", 0.4, w=700, h=500)
    code, res = run_json("plot", "panel", wide, "-o", str(tmp_path / "move"), "--panel-mm", "35", "--dpi", "300",
                         "--scale-bar", "50", "--scale-bar-where", "lower-right", "--legend-inside", legend,
                         "--legend-inside-where", "lower-right")
    assert code == 0, res
    bar, = res["result"]["scale_bars"]
    assert bar["where"] == "lower-left" and bar["moved_from"] == "lower-right" and bar["x_mm"] == pytest.approx(EDGE)
    # a legend along the bottom takes both lower corners: the bar goes up
    code, res = run_json("plot", "panel", maps[2], "-o", str(tmp_path / "up"), "--panel-mm", "30", "--dpi", "300",
                         "--scale-bar", "50", "--scale-bar-where", "lower-left", "--legend-inside", legend,
                         "--legend-inside-where", "bottom-row")
    assert code == 0 and res["result"]["scale_bars"][0]["where"] == "upper-left"
    # the thin default bar (no print option) gives way too
    code, res = run_json("plot", "panel", wide, "-o", str(tmp_path / "thin"), "--panel-mm", "35", "--dpi", "300",
                         "--legend-inside", legend, "--legend-inside-where", "lower-right")
    assert code == 0 and res["result"]["scale_bar_moved"] == [{"image": wide, "from": "lower-right",
                                                               "to": "lower-left"}]


# ---------------------------------------------------------------- bug: a reworded --legend line is not "cut"
