"""Follow-ups of `plot panel` and `plot crosstab` found while building print figures:

- `plot panel --strip-mm --one-letter`: a row of tiles that is ONE panel gets one letter and one panel title in the
  strip (whose height stays exactly --strip-mm) and the tile titles (--titles) in a line under the strip, above
  each tile; scale bars and legends inside the map still go on single tiles;
- `plot crosstab --print-width-mm MM`: the saved figure is exactly MM wide (the cell width follows from it);
- `plot crosstab --rows/--cols @FILE[:COLUMN_OR_KEY]` (and `plot similarity`): the K list read from a file, which
  the Record keeps (hashed) as an input.

Synthetic maps with `cartoagent draw` sidecars and small hand-made tables; sizes are measured on the written PDF
(pypdf) and PNG."""

import json

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import figures as F, panel_print as PP, tools
from cartoagent.orient import Orient, write_sidecar

pytest.importorskip("pypdf")

DPI = 600
PX = DPI / 25.4                       # pixels per mm of the PNG
TILE, STRIP = 20.0, 7.53
W, H, UPP = 400, 400, 0.5             # a 200 x 200 µm window
COLORS = np.array([(0, 0, 0), (230, 60, 60), (60, 200, 90), (70, 110, 240)], "uint8")


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _tile(path, origin):
    """A 200 µm window: three colours in its lower half, black (empty) above, with its sidecar."""
    yy, xx = np.mgrid[0:H, 0:W]
    lab = np.where(yy >= H // 2, 1 + (xx // 40 + yy // 60) % 3, 0)
    Image.fromarray(COLORS[lab]).save(path)
    write_sidecar(path, Orient.parse("raw").place(origin[0], origin[1], UPP, W, H), {"kind": "factors"})
    return str(path)


def _tiles(tmp_path, n=4):
    return [_tile(tmp_path / f"w{i}.t12-f48.png", (1000.0 + 500 * i, 2000.0)) for i in range(n)]


def _spans(pdf):
    out = {}
    for s in F.measure_pdf(pdf)["spans"]:
        out.setdefault(s["text"], []).append(round(s["size"], 2))
    return out


def _png(prefix):
    return np.asarray(Image.open(f"{prefix}.panel.png").convert("RGB")).astype(int)


ONE = ["--panel-mm", str(TILE), "--strip-mm", str(STRIP), "--dpi", str(DPI), "--letter", "C",
       "--title", "Panel title", "--titles", "i,ii,iii,iv", "--one-letter"]


# ---------------------------------------------------------------- 5. plot panel --one-letter

def test_one_letter_row_of_tiles(tmp_path, run_json):
    imgs = _tiles(tmp_path)
    code, res = run_json("plot", "panel", *imgs, *ONE, "--scale-bar", "50", "--scale-bar-pt", "7",
                         "--scale-bar-where", "black-space", "-o", str(tmp_path / "row"))
    assert code == 0, res
    r = res["result"]
    # one strip for the row: one letter, one title; the tile titles in their own line under it
    assert len(r["strips"]) == 1
    s = r["strips"][0]
    assert s["letter"] == "C" and s["title"] == "Panel title" and s["strip_mm"] == STRIP
    band = r["tile_titles"]["band_mm"]
    assert [t["title"] for t in r["tile_titles"]["tiles"]] == ["i", "ii", "iii", "iv"]
    assert 2.5 < band < 4.5
    # the page: four tiles 2 mm apart, the strip, the tile-title line and the tiles; nothing else
    assert r["size_mm"] == pytest.approx([4 * TILE + 3 * 2.0, STRIP + band + TILE], abs=0.011)
    # sizes in the PDF: the letter once at 14 pt, the title once at 7 pt (bold), tile titles at 7 pt
    sp = _spans(tmp_path / "row.panel.pdf")
    assert sp["C"] == [14] and "D" not in sp and "E" not in sp
    assert sp["Panel title"] == [7]
    for t in ("i", "ii", "iii", "iv"):
        assert sp[t] == [7]
    assert r["text_pt"]["tile"] == 7 and r["text_pt"]["letter"] == 14 and r["text_pt"]["label"] == 7
    # the PNG: the strip holds the letter and the title, the tile titles lie between the strip and the tiles
    png = _png(tmp_path / "row")
    ink = png.sum(-1) < 380
    strip_px, band_px = int(STRIP * PX), int((STRIP + band) * PX)
    title_rows = np.flatnonzero(ink[:strip_px - 1].any(1))
    assert title_rows.size and title_rows[-1] < strip_px                      # letter and title in the strip
    for k in range(4):                                                        # each tile title over its tile
        x0 = int(round(k * (TILE + 2.0) * PX))
        cell = ink[strip_px + 1:band_px - 1, x0:x0 + int(TILE * PX)]
        assert cell.any(), f"no tile title over tile {k}"
        assert np.flatnonzero(cell.any(0))[0] / PX == pytest.approx(PP.TITLE_LEFT_MM, abs=0.4)
    dark = (png.sum(-1) < 60).mean(1) > 0.3                                   # rows of the (black) tiles
    assert int(np.argmax(dark)) == pytest.approx((STRIP + band) * PX, abs=1.5)
    # the scale bar still goes on one tile (the last)
    assert len(r["scale_bars"]) == 1 and r["scale_bars"][0]["image"] == imgs[-1]
    prov = json.loads((tmp_path / "row.panel.plot.provenance.json").read_text())
    assert prov["params"]["one_letter"] is True and prov["params"]["tile_titles"]["band_mm"] == band


def test_one_letter_widths_and_rules(tmp_path, run_json):
    imgs = _tiles(tmp_path)
    # --print-width-mm: the whole row is that wide; the strip stays exactly --strip-mm high
    code, res = run_json("plot", "panel", *imgs, *ONE, "--scale-bar", "0", "--print-width-mm", "120",
                         "-o", str(tmp_path / "wide"))
    assert code == 0, res
    r = res["result"]
    page = __import__("pypdf").PdfReader(str(tmp_path / "wide.panel.pdf")).pages[0]
    assert float(page.mediabox.width) == pytest.approx(120 * 72 / 25.4, abs=0.02)
    tile = (120 - 3 * 2.0) / 4
    assert r["size_mm"][1] == pytest.approx(STRIP + r["tile_titles"]["band_mm"] + tile, abs=0.011)
    # no --titles: no tile-title line, the tiles start right under the strip
    code, res = run_json("plot", "panel", *imgs, *ONE[:-3], "--one-letter", "--scale-bar", "0",
                         "-o", str(tmp_path / "bare"))
    assert code == 0, res
    assert res["result"]["size_mm"] == pytest.approx([4 * TILE + 6, STRIP + TILE], abs=0.011)
    assert len(res["result"]["strips"]) == 1 and "tile_titles" not in res["result"]
    # --text-pt tile=6 sets the tile titles' size
    code, res = run_json("plot", "panel", *imgs, *ONE, "--text-pt", "tile=6", "--scale-bar", "0",
                         "-o", str(tmp_path / "six"))
    assert code == 0 and _spans(tmp_path / "six.panel.pdf")["ii"] == [6]
    # --one-letter needs the strip, and one row of tiles
    code, res = run_json("plot", "panel", *imgs, "--one-letter", "--letter", "C", "-o", str(tmp_path / "x"))
    assert code == 4 and "--strip-mm" in res["message"]
    code, res = run_json("plot", "panel", *imgs, *ONE, "--ncol", "2", "-o", str(tmp_path / "y"))
    assert code == 4 and "one row" in res["message"]
    # without --one-letter nothing changes: a letter per image
    code, res = run_json("plot", "panel", *imgs[:2], "--panel-mm", str(TILE), "--strip-mm", str(STRIP), "--letter",
                         "C", "--titles", "One,Two", "--scale-bar", "0", "-o", str(tmp_path / "old"))
    assert code == 0 and [x["letter"] for x in res["result"]["letters"]] == ["C", "D"]
    assert "tile" not in res["result"]["text_pt"] and "tile_titles" not in res["result"]


# ---------------------------------------------------------------- crosstab tables

JOINT = np.array([[400.0, 30.0, 10.0, 5.0],
                  [150.0, 290.0, 7.0, 20.0],
                  [70.0, 13.0, 30.0, 60.0]])


def crosstab_table(roi="region"):
    rs, cs, tot = JOINT.sum(1), JOINT.sum(0), JOINT.sum()
    rows = []
    for a in range(JOINT.shape[0]):
        for b in range(JOINT.shape[1]):
            ex = rs[a] * cs[b] / tot
            rows.append({"roi": roi, "layer_a": "cells", "K_a": a, "name_a": f"Cluster {a}", "color_a": "#1b9e77",
                         "layer_b": "progs", "K_b": b, "name_b": f"Program {b}", "color_b": "#d95f02",
                         "joint": JOINT[a, b], "expected": ex, "log2oe": np.log2((JOINT[a, b] + 0.5) / (ex + 0.5)),
                         "frac_of_a": JOINT[a, b] / rs[a], "frac_of_b": JOINT[a, b] / cs[b], "log10p": 2.0,
                         "both_coverage": 0.9})
    return pd.DataFrame(rows)


@pytest.fixture
def table(tmp_path):
    p = tmp_path / "x.crosstab.tsv"
    crosstab_table().to_csv(p, sep="\t", index=False)
    return str(p)


def _pdf_width_mm(path):
    page = __import__("pypdf").PdfReader(str(path)).pages[0]
    return float(page.mediabox.width) * 25.4 / 72


# ---------------------------------------------------------------- 6. plot crosstab --print-width-mm

@pytest.mark.parametrize("style", ["heatmap", "dot"])
@pytest.mark.parametrize("mm", [70.0, 110.0])
def test_crosstab_print_width(tmp_path, run_json, table, style, mm):
    out = tmp_path / f"{style}{mm:g}"
    code, res = run_json("plot", "crosstab", table, "--style", style, "--print-width-mm", f"{mm:g}", "-o", str(out))
    assert code == 0, res
    blk, = res["result"]["blocks"]
    assert _pdf_width_mm(f"{out}.crosstab.pdf") == pytest.approx(mm, abs=0.02)
    png = Image.open(f"{out}.crosstab.png")
    assert png.size[0] == pytest.approx(mm / 25.4 * 300, abs=1.5)
    assert blk["cell_mm"] > 0
    prov = json.loads(open(f"{out}.crosstab.plot.provenance.json").read())
    assert prov["params"]["print_width_mm"] == mm and prov["params"]["cell_mm"] == blk["cell_mm"]


def test_crosstab_print_width_rules(tmp_path, run_json, table):
    # a wider page gives wider cells
    cells = []
    for mm in (80, 120):
        code, res = run_json("plot", "crosstab", table, "--style", "dot", "--print-width-mm", str(mm),
                             "-o", str(tmp_path / f"d{mm}"))
        assert code == 0, res
        cells.append(res["result"]["blocks"][0]["cell_mm"])
    assert cells[1] > cells[0]
    # --row-mm keeps its meaning: the row height, apart from the derived column width
    code, res = run_json("plot", "crosstab", table, "--style", "dot", "--print-width-mm", "100", "--row-mm", "2.5",
                         "-o", str(tmp_path / "rows"))
    assert code == 0, res
    prov = json.loads((tmp_path / "rows.crosstab.plot.provenance.json").read_text())
    assert prov["params"]["row_mm"] == 2.5
    assert _pdf_width_mm(tmp_path / "rows.crosstab.pdf") == pytest.approx(100, abs=0.02)
    # --cell-mm and --print-width-mm both set the cell width: refused
    code, res = run_json("plot", "crosstab", table, "--print-width-mm", "100", "--cell-mm", "4",
                         "-o", str(tmp_path / "both"))
    assert code == 4 and "--cell-mm" in res["message"]
    # too narrow for the names and legends
    code, res = run_json("plot", "crosstab", table, "--style", "dot", "--print-width-mm", "15",
                         "-o", str(tmp_path / "narrow"))
    assert code == 4 and "--print-width-mm" in res["message"]
    # without the option the figure is as before (--cell-mm default 3.2)
    code, res = run_json("plot", "crosstab", table, "-o", str(tmp_path / "plain"))
    assert code == 0 and "cell_mm" not in res["result"]["blocks"][0]
    prov = json.loads((tmp_path / "plain.crosstab.plot.provenance.json").read_text())
    assert "print_width_mm" not in prov["params"]


# ---------------------------------------------------------------- 7. --rows/--cols @FILE

def test_k_list_file_forms(tmp_path):
    from cartoagent.commands import plot as C
    one = tmp_path / "one.txt"
    one.write_text("K\n2\n0\n\n# a comment\n1\n")
    assert C.k_list(f"@{one}", "--rows")[0] == [2, 0, 1]
    bare = tmp_path / "bare.txt"
    bare.write_text("3\n1\n")
    ks, src = C.k_list(f"@{bare}", "--rows")
    assert ks == [3, 1] and src == {"file": str(bare), "key": None, "option": "--rows"}
    tab = tmp_path / "chosen.tsv"
    tab.write_text("K\tname\tkeep\n5\tA\tyes\n2\tB\tno\n")
    assert C.k_list(f"@{tab}", "--cols")[0] == [5, 2]                     # the K column
    assert C.k_list(f"@{tab}:K", "--cols")[0] == [5, 2]
    lists = tmp_path / "lists.tsv"
    lists.write_text("xeniumranger\t3,1,2\nproseg\t0, 2\n")
    assert C.k_list(f"@{lists}:xeniumranger", "--cols")[0] == [3, 1, 2]
    assert C.k_list(f"@{lists}:proseg", "--cols")[0] == [0, 2]
    head = tmp_path / "head.tsv"
    head.write_text("list\tmembers\nfirst\t4,5\n")
    assert C.k_list(f"@{head}:first", "--rows")[0] == [4, 5]
    assert C.k_list(f"@{head}:members", "--rows")[0] == [4, 5]              # a column of comma lists
    # the file `skills/display-items/scripts/k_lists.py -o` writes: a header, then LAYER<TAB>K,K per layer
    kl = tmp_path / "x.klists.tsv"
    kl.write_text("layer\tK\nt12-f48\t3,7,12\ncells\t1,2\n")
    assert C.k_list(f"@{kl}:t12-f48", "--cols")[0] == [3, 7, 12]
    assert C.k_list(f"@{kl}:cells", "--cols")[0] == [1, 2]
    with pytest.raises(Exception, match="several lists"):
        C.k_list(f"@{kl}", "--cols")
    assert C.k_list("2, 0,1", "--rows") == ([2, 0, 1], None)
    assert C.k_list(None, "--rows") == ([], None)
    from cartoagent.errors import UserFixableError
    for spec, words in ((f"@{tmp_path / 'nope.tsv'}:x", "no such file"),
                        (f"@{lists}:missing", "missing"),
                        (f"@{tab}:name", "not a label number"),
                        (f"@{head}", "name one"),
                        ("1,x", "not a label number")):
        with pytest.raises(UserFixableError, match=words):
            C.k_list(spec, "--rows")


def test_crosstab_rows_cols_from_file(tmp_path, run_json, table):
    lists = tmp_path / "lists.tsv"
    lists.write_text("chosen\t3,1\nother\t0\n")
    rows = tmp_path / "rows.tsv"
    rows.write_text("K\tname\n2\tC\n0\tA\n")
    for style in ("heatmap", "dot"):
        out = tmp_path / f"f.{style}"
        code, res = run_json("plot", "crosstab", table, "--style", style, "--rows", f"@{rows}",
                             "--cols", f"@{lists}:chosen", "-o", str(out))
        assert code == 0, res
        blk, = res["result"]["blocks"]
        assert blk["rows"] == [2, 0] and blk["cols"] == [3, 1]
        prov = json.loads(open(f"{out}.crosstab.plot.provenance.json").read())
        ins = prov["inputs"]
        assert ins["rows_file"]["file"] == str(rows) and ins["rows_file"]["sha256"]
        assert ins["cols_file"]["file"] == str(lists) and ins["cols_file"]["key"] == "chosen"
        assert ins["cols_file"]["sha256"] == tools.sha256_file(lists)
    code, res = run_json("plot", "crosstab", table, "--cols", f"@{lists}:absent", "-o", str(tmp_path / "bad"))
    assert code == 4 and "absent" in res["message"]
    code, res = run_json("plot", "crosstab", table, "--rows", f"@{tmp_path / 'gone.tsv'}", "-o", str(tmp_path / "g"))
    assert code == 4 and "no such file" in res["message"]


def test_similarity_rows_from_file(tmp_path, run_json):
    rows = []
    for a in range(3):
        for b in range(3):
            rows.append({"K_a": a, "name_a": f"a{a}", "K_b": b, "name_b": f"b{b}",
                         "similarity": 0.9 if a == b else 0.05})
    tsv = tmp_path / "x.compare-models.tsv"
    pd.DataFrame(rows).to_csv(tsv, sep="\t", index=False)
    keep = tmp_path / "keep.txt"
    keep.write_text("2\n0\n")
    code, res = run_json("plot", "similarity", str(tsv), "--rows", f"@{keep}", "--cols", f"@{keep}",
                         "--order", "K", "-o", str(tmp_path / "s"))
    assert code == 0, res
    assert sorted(res["result"]["rows"]) == [0, 2] and sorted(res["result"]["cols"]) == [0, 2]
    prov = json.loads((tmp_path / "s.similarity.plot.provenance.json").read_text())
    assert prov["inputs"]["rows_file"]["file"] == str(keep) and prov["inputs"]["rows_file"]["sha256"]


# ---------------------------------------------------------------- review additions

def test_one_letter_strip_lines_up_with_a_single_item(tmp_path, run_json):
    """A row of tiles (--one-letter) and a single-image item with the same --strip-mm: the letter has the same
    place and size (14 pt cap height) in both strips, and the row's tiles start one tile-title line lower."""
    imgs = _tiles(tmp_path)
    code, row = run_json("plot", "panel", *imgs, "--panel-mm", str(TILE), "--strip-mm", str(STRIP), "--dpi", str(DPI),
                         "--letter", "E", "--title", "Row", "--titles", "T1,T2,T3,T4", "--one-letter",
                         "--scale-bar", "0", "-o", str(tmp_path / "row"))
    assert code == 0, row
    code, one = run_json("plot", "panel", imgs[0], "--panel-mm", str(TILE), "--strip-mm", str(STRIP), "--dpi",
                         str(DPI), "--letter", "E", "--title", "Row", "--scale-bar", "0", "-o", str(tmp_path / "one"))
    assert code == 0, one
    band = row["result"]["tile_titles"]["band_mm"]
    assert row["result"]["size_mm"][1] == pytest.approx(one["result"]["size_mm"][1] + band, abs=0.011)
    a, b = _png(tmp_path / "row"), _png(tmp_path / "one")
    strip_px = int(STRIP * PX) - 1
    left = int(15 * PX)                                   # the letter and the title, left of 15 mm in both
    for axis in (0, 1):                                   # the same ink rows and columns, to the pixel grid
        ia, ib = [np.flatnonzero((x[:strip_px, :left].sum(-1) < 380).any(1 - axis)) for x in (a, b)]
        assert abs(ia[0] - ib[0]) <= 1 and abs(ia[-1] - ib[-1]) <= 1
    assert (np.abs(a[:strip_px, :left] - b[:strip_px, :left]).sum(-1) > 380).mean() < 0.002
    letter = np.flatnonzero((a[:strip_px, :int(3 * PX)].sum(-1) < 380).any(1))
    cap_pt = (letter[-1] - letter[0] + 1) / PX / (25.4 / 72) / PP.CAP
    assert cap_pt == pytest.approx(14, abs=0.4)
    tops = [int(np.argmax(((x.sum(-1) < 60).mean(1) > 0.2))) for x in (a, b)]
    assert (tops[0] - tops[1]) / PX == pytest.approx(band, abs=0.1)
    # the tile titles are 7 pt: the cap height of 'T' in the line under the strip
    t = np.flatnonzero((a[strip_px + 2:tops[0], :int(TILE * PX)].sum(-1) < 380).any(1))
    assert (t[-1] - t[0] + 1) / PX / (25.4 / 72) / PP.CAP == pytest.approx(7, abs=0.4)


def test_crosstab_print_width_long_names_and_big_dots(tmp_path, run_json):
    df = crosstab_table()
    df["name_a"] = [f"A rather long cluster name number {k} of the tissue" for k in df["K_a"]]
    long = tmp_path / "long.crosstab.tsv"
    df.to_csv(long, sep="\t", index=False)
    for style, mm in (("heatmap", 89), ("heatmap", 183), ("dot", 120), ("dot", 183)):
        out = tmp_path / f"l.{style}{mm}"
        code, res = run_json("plot", "crosstab", str(long), "--style", style, "--print-width-mm", str(mm),
                             "-o", str(out))
        assert code == 0, res
        assert _pdf_width_mm(f"{out}.crosstab.pdf") == pytest.approx(mm, abs=0.02)
        # with four columns in a wide figure the dots get large: the command says how to keep them small
        big = [w for w in res["warnings"] if "--dot-max-mm" in w]
        assert bool(big) == (style == "dot" and res["result"]["blocks"][0]["cell_mm"] * 0.95 > 5), res["warnings"]
    code, res = run_json("plot", "crosstab", str(long), "--style", "dot", "--print-width-mm", "183", "--dot-max-mm",
                         "3", "-o", str(tmp_path / "capped"))
    assert code == 0 and not [w for w in res["warnings"] if "--dot-max-mm" in w]
    assert _pdf_width_mm(tmp_path / "capped.crosstab.pdf") == pytest.approx(183, abs=0.02)
    # two regions in one table: every block's figure has the asked width
    two = pd.concat([crosstab_table("r1"), crosstab_table("r2")])
    p2 = tmp_path / "two.crosstab.tsv"
    two.to_csv(p2, sep="\t", index=False)
    code, res = run_json("plot", "crosstab", str(p2), "--print-width-mm", "90", "-o", str(tmp_path / "two"))
    assert code == 0 and len(res["result"]["blocks"]) == 2
    for pdf in [f for f in res["result"]["outputs"] if f.endswith(".pdf")]:
        assert _pdf_width_mm(pdf) == pytest.approx(90, abs=0.02)


def test_k_list_several_lists_and_byte_order_mark(tmp_path):
    from cartoagent.commands import plot as C
    from cartoagent.errors import UserFixableError
    kl = tmp_path / "x.klists.tsv"
    kl.write_text("layer\tK\nt12-f48\t3,7,12\ncells\t1,2\n")
    with pytest.raises(UserFixableError, match="several lists"):     # not the two lists read as one
        C.k_list(f"@{kl}:K", "--cols")
    bom = tmp_path / "bom.txt"
    bom.write_bytes(b"\xef\xbb\xbf2\r\n0\r\n")                        # a list saved by a spreadsheet program
    assert C.k_list(f"@{bom}", "--rows")[0] == [2, 0]
