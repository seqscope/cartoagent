"""cartoagent.colors: palettes, colour tables (cartloader -rgb.tsv, R G B tables, K/hex tables), punkst --in-color."""

import pytest

from cartoagent import colors as C
from cartoagent.errors import UserFixableError


def test_hex_rgb_roundtrip():
    assert C.hex_to_rgb("#ff6565") == (255, 101, 101)
    assert C.hex_to_rgb("f66") == (255, 102, 102)
    assert C.rgb_to_hex(255, 101, 101) == "#ff6565"
    assert C.rgb_to_hex((300, -4, 0.4)) == "#ff0000"
    with pytest.raises(UserFixableError):
        C.hex_to_rgb("#12345")
    with pytest.raises(UserFixableError):
        C.hex_to_rgb("zzzzzz")


def test_palette_sizes_and_determinism():
    assert C.palette(5) == C.OKABE_ITO[:5]
    assert C.palette(12) == C.TAB20[:12]
    p = C.palette(40)
    assert len(p) == 40 and len(set(p)) == 40 and p == C.palette(40)


def test_make_table_sorted_and_fill_missing():
    t = C.make_table([2, 0], ["#000000", "#ffffff"], ["b", "a"])
    assert list(t.columns) == C.COLUMNS and list(t.K) == [0, 2] and list(t.name) == ["a", "b"]
    full = C.fill_missing(t, 4)
    assert list(full.K) == [0, 1, 2, 3]


def test_read_cartloader_rgb(tmp_path):
    p = tmp_path / "m-rgb.tsv"
    p.write_text("Name\tColor_index\tR\tG\tB\n1\t1\t1.0\t0.0\t0.0\n0\t0\t0.0\t0.0\t1.0\n")
    t = C.read_color_table(p)
    assert list(t.K) == [0, 1] and list(t.hex) == ["#0000ff", "#ff0000"]


def test_read_layer_colors_layer_filter(tmp_path):
    p = tmp_path / "legend.tsv"
    p.write_text("layer\tK\tname\thex\nA\t0\tx\t#111111\nB\t0\ty\t#222222\n")
    assert C.read_layer_colors(p, layer="B").hex.tolist() == ["#222222"]
    with pytest.raises(UserFixableError):
        C.read_layer_colors(p, layer="C")
    with pytest.raises(UserFixableError):
        C.read_layer_colors(tmp_path / "missing.tsv")


def test_write_punkst_color_table_fills_gaps(tmp_path):
    t = C.make_table([0, 2], ["#ff0000", "#00ff00"])
    out = C.write_punkst_color_table(t, tmp_path / "c.tsv")
    lines = out.read_text().splitlines()
    assert lines[0].startswith("R\tG\tB")
    assert lines[1].split("\t")[:3] == ["255", "0", "0"]
    assert lines[2].split("\t")[3] == C.MISSING_HEX            # gap K=1 written grey
    assert C.read_color_table(out).hex.tolist() == ["#ff0000", C.MISSING_HEX, "#00ff00"]


def test_override_and_shade():
    base = C.generated_table(3, names=["a", "b", "c"])
    out, uncovered = C.override(base, C.make_table([1, 5], ["#000000", "#ffffff"]))
    assert out.set_index("K").at[1, "hex"] == "#000000" and out.set_index("K").at[1, "name"] == "b"
    assert 5 in set(out.K) and uncovered == [0, 2]
    s = C.shade("#808080", 1)
    assert s != "#808080" and C.distance(s, "#808080") >= 40
