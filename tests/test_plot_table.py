"""`cartoagent plot table KIND TABLE` (cartoagent/commands/_plot/table.py): every kind from a small table, the names and
colours of label numbers, rows and order, the exact size, the figure spec options and the errors. Offline."""

import json

import pytest
from matplotlib.colors import to_hex
from PIL import Image

from cartoagent import cli, figure_commands as FC
from cartoagent.commands._plot import table as TB

POD = "Podocyte (NPHS1, NPHS2)"


def write(path, header, rows):
    path.write_text("\t".join(header) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return str(path)


@pytest.fixture
def ratios(tmp_path):
    """A label x region table: K 4 and 7 have three regions, 12 two, 'other' one."""
    rows = [(k, r, v, c) for k, vals, c in (("4", (1.0, 2.0, 4.0), "a"), ("7", (-1.0, -2.0, -1.5), "b"),
                                            ("12", (0.5, "", 0.25), "a"), ("other", (0.1, "", ""), "b"))
            for r, v in zip(("R1", "R2", "R3"), vals)]
    return write(tmp_path / "ratios.tsv", ["K", "region", "ratio", "zone"], rows)


@pytest.fixture
def names(tmp_path):
    return write(tmp_path / "names.tsv", ["K", "name", "status"],
                 [(4, "Tubule", "approved"), (7, POD, "approved"), (12, "Mesangium", "draft")])


@pytest.fixture
def genes(tmp_path):
    rows = [(f"G{i}", round(-2 + i * 0.1, 3), 10 ** -(abs(i - 20) / 4), "up" if i > 30 else "", i * 10) for i in range(40)]
    return write(tmp_path / "genes.tsv", ["gene", "log2fc", "p", "class", "molecules"], rows)


@pytest.fixture
def drawn(monkeypatch):
    """The figures drawn, kept open: [figure, ...]."""
    figs = []
    old = TB._plots.draw_table

    def keep(*a, **kw):
        out = old(*a, **kw)
        figs.append(out[0])
        return out
    monkeypatch.setattr(TB._plots, "draw_table", keep)
    return figs


def ticks(fig, axis="y"):
    return [t.get_text() for t in getattr(fig.axes[0], f"get_{axis}ticklabels")()]


def record(res):
    return json.loads(open(res["result"]["figures"][0]["provenance"]).read())


def test_every_kind_writes_its_files_at_the_exact_size(tmp_path, run_json, ratios, genes):
    est = write(tmp_path / "est.tsv", ["K", "v", "lo", "hi", "sd", "x"],
                [(1, 2, 1, 3, 0.5, "in"), (2, -1, -2, 0.5, 0.4, "out")])
    sets = write(tmp_path / "sets.tsv", ["member", "set"], [("a", "A"), ("b", "A"), ("b", "B"), ("c", "B")])
    calls = {
        "bars": [est, "--label", "K", "--value", "v", "--spread", "sd"],
        "lines": [est, "--x", "x", "--y", "v", "--low", "lo", "--high", "hi"],
        "forest": [est, "--label", "K", "--estimate", "v", "--low", "lo", "--high", "hi", "--sort", "down"],
        "heatmap": [ratios, "--row", "K", "--col", "region", "--value", "ratio", "--center", "0"],
        "volcano": [genes, "--effect", "log2fc", "--p", "p", "--label", "gene", "--p-max", "0.01"],
        "box": [ratios, "--value", "ratio", "--group", "zone"],
        "violin": [ratios, "--value", "ratio", "--group", "zone", "--sort", "up"],
        "ridge": [ratios, "--value", "ratio", "--group", "zone", "--bandwidth", "0.5", "--median"],
        "upset": [sets, "--set-col", "set", "--set", "font-size=7"],
        "scatter": [genes, "--x", "log2fc", "--y", "molecules", "--size", "molecules", "--group", "class"],
        "points": [ratios, "--label", "K", "--value", "ratio", "--vline", "0"],
    }
    assert set(calls) == set(TB._plots.KINDS) == set(TB.EXAMPLES)
    for kind, opts in calls.items():
        out = tmp_path / "out" / "fig"
        code, res = run_json("plot", "table", kind, *opts, "--print-width-mm", "80", "-o", str(out))
        assert code == 0, (kind, res)
        r = res["result"]
        assert r["kind"] == "table" and r["chart"] == kind and r["size_mm"][0] == 80, r
        assert r["figures"][0]["pdf"] == f"{out}.{kind}.pdf"
        with Image.open(f"{out}.{kind}.png") as im:
            assert abs(im.width - 945) <= 1, kind                         # 80 mm at 300 dpi
        cap = open(r["caption"]).read()
        assert r["caption"] == f"{out}.{kind}.caption.md" and f"From the table {opts[0].split('/')[-1]}." in cap
        rec = record(res)
        assert rec["params"]["chart"] == kind and rec["inputs"]["files"][0]["file"] == opts[0]
        assert rec["inputs"]["files"][0]["sha256"] and rec["notes"]["rows"] >= rec["notes"]["rows_drawn"] > 0
        if kind == "upset":
            assert rec["params"]["font_size"] == 7 and rec["params"]["columns"]["set_col"] == "set"


def test_points_medians_order_and_record(run_json, ratios, drawn):
    code, res = run_json("plot", "table", "points", ratios, "--label", "K", "--value", "ratio", "--show-n",
                         "--where", "region=R1,R2,R3", "--where", "K=4,7,12")
    assert code == 0, res
    assert ticks(drawn[0]) == ["4 (3)", "12 (2)", "7 (3)"]
    r = res["result"]
    assert r["order"] == ["4", "12", "7"] and r["rows_drawn"] == 9 and r["layer"] is None
    assert r["medians"] == {"4": {"n": 3, "median": 2.0}, "7": {"n": 3, "median": -1.5}, "12": {"n": 2, "median": 0.375}}
    assert r["figures"][0]["prefix"] == ratios.removesuffix(".tsv") + ".points"       # the default prefix
    rec = record(res)
    assert rec["params"]["where"] == ["region=R1,R2,R3", "K=4,7,12"] and rec["params"]["columns"] == {
        "label": "K", "value": "ratio"}
    assert rec["notes"]["rows"] == 12 and rec["notes"]["rows_drawn"] == 9
    assert "Rows drawn: region = R1,R2,R3; K = 4,7,12." in open(r["caption"]).read()


def test_names_and_colours_of_a_layer(tmp_path, run_json, ratios, names, drawn):
    base = ["plot", "table", "points", ratios, "--label", "K", "--value", "ratio", "--names", f"t12-f48:{names}"]
    code, res = run_json(*base, "-o", str(tmp_path / "a"))
    assert code == 0, res
    assert ticks(drawn[-1]) == ["4:Tubule", "12", "other", f"7:{POD}"]            # a draft name is not applied
    assert res["result"]["layer"] == "t12-f48" and res["result"]["order"] == [4, 12, "other", 7]
    assert res["result"]["names_note"] is None
    assert {to_hex(c.get_facecolors()[0]) for c in drawn[-1].axes[0].collections} == {TB._plots.BASE.lower()}
    # draft rows on request; the caption and the Record say so
    code, res = run_json(*base, "--draft-names", "--label-mode", "name", "-o", str(tmp_path / "b"))
    assert code == 0 and ticks(drawn[-1])[1] == "Mesangium" and res["result"]["names_note"] == "draft names"
    assert "Label names are draft names." in open(res["result"]["caption"]).read()
    assert record(res)["params"]["names_note"] == "draft names"
    # a colour table of the layer; a single colour by number wins over it; a name with commas by its text
    colors = write(tmp_path / "colors.tsv", ["K", "hex"], [(4, "#112233"), (7, "#445566"), (12, "#778899")])
    code, res = run_json(*base, "--label-mode", "name", "--colors", f"t12_f48:{colors}", "--colors",
                         f"4=#ff0000,{POD}=#00ff00", "--order", f"{POD},4", "-o", str(tmp_path / "c"))
    assert code == 0, res
    assert ticks(drawn[-1]) == [POD, "Tubule", "12", "other"]
    dots = [to_hex(c.get_facecolors()[0]) for c in drawn[-1].axes[0].collections]
    assert dots == ["#00ff00", "#ff0000", "#778899", TB._plots.OTHER.lower()]
    assert record(res)["notes"]["color_sources"] == {"t12-f48": colors}
    # 'points': every other one
    code, res = run_json(*base, "--colors", "4=#ff0000,points=#b4b4b4,nobody=#000000", "-o", str(tmp_path / "d"))
    dots = [to_hex(c.get_facecolors()[0]) for c in drawn[-1].axes[0].collections]
    assert code == 0 and dots == ["#ff0000"] + ["#b4b4b4"] * 3
    assert any("nobody" in w for w in res["warnings"]) and not any("points" in w for w in res["warnings"])


def test_names_and_colours_from_the_table_itself(tmp_path, run_json, drawn):
    t = write(tmp_path / "t.tsv", ["K", "name", "color", "v", "lo", "hi"],
              [(1, "Same", "#ff0000", 1, 0, 2), (2, "Same", "#00ff00", 2, 1, 3), (3, "Other one", "", 3, 2, 4)])
    code, res = run_json("plot", "table", "forest", t, "--label", "K", "--estimate", "v", "--low", "lo", "--high", "hi",
                         "--layer", "t12-f48", "--label-mode", "name")
    assert code == 0, res
    assert ticks(drawn[-1]) == ["1:Same", "2:Same", "Other one"]             # two labels with one name are both drawn
    assert any("have the same name 'Same'" in w for w in res["warnings"])
    dots = [to_hex(ln.get_markerfacecolor()) for ln in drawn[-1].axes[0].lines if ln.get_marker() == "o"]
    assert dots == ["#ff0000", "#00ff00", "#808080"]                          # grey: a label without a colour
    # the columns beside K_a are name_a and color_a
    t = write(tmp_path / "u.tsv", ["K_a", "name", "name_a", "v"], [(1, "x", "A", 1), (2, "y", "B", 2)])
    code, res = run_json("plot", "table", "bars", t, "--label", "K_a", "--value", "v", "--layer", "t12-f48")
    assert code == 0 and ticks(drawn[-1], "x") == ["1:A", "2:B"]


def test_forest_without_intervals(tmp_path, run_json, drawn):
    """A row without an interval shows its estimate alone; the caption counts such rows; none at all is a warning."""
    head, opts = ["K", "v", "lo", "hi"], ["--label", "K", "--estimate", "v", "--low", "lo", "--high", "hi"]
    t = write(tmp_path / "some.tsv", head, [(1, 1, 0, 2), (2, 2, "", 3)])
    code, res = run_json("plot", "table", "forest", t, *opts, "-o", str(tmp_path / "some"))
    assert code == 0 and not res["warnings"], res
    assert [x.get_text() for x in drawn[-1].axes[0].texts] == ["1.00 (0.00 to 2.00)", "2.00"]
    assert "1 row has no interval." in open(res["result"]["caption"]).read()
    t = write(tmp_path / "none.tsv", head, [(1, 1, "", ""), (2, 2, "", "")])
    code, res = run_json("plot", "table", "forest", t, *opts, "-o", str(tmp_path / "none"))
    assert code == 0 and [w for w in res["warnings"] if "without intervals" in w], res
    assert [x.get_text() for x in drawn[-1].axes[0].texts] == ["1.00", "2.00"]
    cap = open(res["result"]["caption"]).read()
    assert "No row has an interval." in cap and "with their intervals" not in cap and "nan" not in cap


def test_names_and_colours_of_a_dataset(tmp_path, run_json, monkeypatch, drawn):
    """-d with --layer: the colour table of the Catalog reaches the dots."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    d = tmp_path / "synth"
    d.mkdir()
    for f in ("genes_all.pmtiles", "xr-cells.pmtiles", "xr-boundaries.pmtiles"):
        (d / f).write_bytes(b"")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n0\t0\t1.0\t0.0\t0.0\n1\t1\t0.0\t0.0\t1.0\n")
    (d / "catalog.yaml").write_text(
        "id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n  factors:\n"
        "  - id: xr\n    cells_id: xr\n    rgb: xr-rgb.tsv\n    pmtiles:\n      cells: xr-cells.pmtiles\n"
        "      boundaries: xr-boundaries.pmtiles\n")
    t = write(tmp_path / "t.tsv", ["K", "v"], [(0, 1), (0, 2), (1, 5)])
    code, res = run_json("plot", "table", "points", t, "--label", "K", "--value", "v", "-d", str(d), "--layer", "xr-cell")
    assert code == 0, res
    assert ticks(drawn[-1]) == ["1", "0"]
    assert [to_hex(c.get_facecolors()[0]) for c in drawn[-1].axes[0].collections] == ["#0000ff", "#ff0000"]
    assert record(res)["notes"]["color_sources"] == {"xr-cell": "dataset synth"}


def test_layer_column_genes_and_groups(tmp_path, run_json, names, genes, drawn):
    t = write(tmp_path / "t.tsv", ["x", "y", "who", "K"], [(1, 1, "a", 4), (2, 3, "b", 7), (3, 2, "c", 4)])
    code, res = run_json("plot", "table", "scatter", t, "--x", "x", "--y", "y", "--label", "who", "--group", "K",
                         "--layer-col", "K", "--layer", "t12-f48", "--names", f"t12-f48:{names}", "--label-mode",
                         "name", "--order", "7", "--genes", "b,zz", "--colors", "7=#123456")
    assert code == 0, res
    ax = drawn[-1].axes[0]
    assert [x.get_text() for x in ax.get_legend().get_texts()] == [POD, "Tubule"]
    assert to_hex(ax.collections[0].get_facecolors()[0]) == "#123456"
    assert [x.get_text() for x in ax.texts] == ["b"] and any("zz" in w for w in res["warnings"])
    # a group of label numbers for lines, box, violin and ridge is the default column
    code, res = run_json("plot", "table", "box", t, "--value", "y", "--group", "K", "--names", f"t12-f48:{names}")
    assert code == 0 and ticks(drawn[-1], "x") == ["4:Tubule", f"7:{POD}"]
    assert res["result"]["medians"]["4"] == {"n": 2, "median": 1.5}


def test_a_figure_spec_and_the_texts(tmp_path, run_json, ratios):
    spec = tmp_path / "fig.yaml"
    spec.write_text("cartoagent-spec: 1\nplot table points:\n  print-width-mm: 60\n  sort: up\n  x-label: 'log₂ ratio'\n")
    code, res = run_json("plot", "table", "points", ratios, "--label", "K", "--value", "ratio", "--spec", str(spec),
                         "--text", "other=The rest", "--list-texts")
    assert code == 0, res
    r = res["result"]
    assert r["size_mm"][0] == 60 and r["order"][0] == "7" and record(res)["params"]["spec"]["files"] == [str(spec)]
    texts = r["figure_texts"][0]["texts"]
    assert any(t.get("reworded_to") == "The rest" for t in texts)
    assert any(t["text"].startswith("log$_{") for t in texts)                 # a subscript in the font of the figure
    assert "log₂ ratio of each K" in open(r["caption"]).read()                # and plain in the caption


def test_trim_keeps_the_width_and_svg(tmp_path, run_json, ratios):
    out = tmp_path / "t"
    code, res = run_json("plot", "table", "points", ratios, "--label", "K", "--value", "ratio", "--trim",
                         "--print-width-mm", "70", "--svg", "-o", str(out))
    assert code == 0, res
    assert abs(res["result"]["size_mm"][0] - 70) < 0.1 and res["result"]["figures"][0]["trim"]["trimmed"]
    assert (tmp_path / "t.points.svg").is_file() and str(tmp_path / "t.points.svg") in res["result"]["outputs"]


def test_two_runs_give_the_same_image_and_a_dry_run_writes_nothing(tmp_path, run_json, genes):
    args = ["plot", "table", "volcano", genes, "--effect", "log2fc", "--p", "p", "--label", "gene", "--group", "class"]
    for name in ("a", "b"):
        assert run_json(*args, "-o", str(tmp_path / name))[0] == 0
    assert (tmp_path / "a.volcano.png").read_bytes() == (tmp_path / "b.volcano.png").read_bytes()
    assert (tmp_path / "a.volcano.pdf").read_bytes() == (tmp_path / "b.volcano.pdf").read_bytes()
    code, res = run_json("--dry-run", *args, "-o", str(tmp_path / "dry"))
    assert code == 0 and res["result"]["outputs"] == [] and res["result"]["caption"] is None
    assert not list(tmp_path.glob("dry*"))


@pytest.mark.parametrize("more, says", [
    (["volcano", "GENES", "--effect", "log2fc", "--p", "p"], "--group COL (a class for each point) or --p-max P"),
    (["points", "RATIOS", "--label", "nope", "--value", "ratio"], "no column 'nope' (--label)"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--where", "K=99"], "leaves no rows"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--colors", "red"], "LAYER:TSV (a colour table) or NAME=#HEX"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--colors", "4=nocolour"], "not a colour"),
    (["points", "RATIOS", "--label", "region", "--value", "ratio", "--layer", "t12-f48"], "holds no label numbers (K)"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--layer", "t12-f48", "--layer-col", "zone"],
     "not a column this chart uses"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--names", "t12-f48:NAMES", "--names", "t12-f96:NAMES"],
     "say with --layer which"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "-d", "somewhere"], "--layer says which layer's labels"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--order", "4", "--sort", "up"], "not both"),
    (["points", "RATIOS", "--label", "K", "--value", "ratio", "--print-width-mm", "8", "--height-mm", "6"],
     "no room for the plot at this size"),
    (["upset", "RATIOS", "--member", "region", "--set-col", "zone", "--layer", "t12-f48"], "--layer is not used by upset"),
    (["points", "RATIOS.none", "--label", "K", "--value", "ratio"], "There is no table"),
])
def test_errors_exit_4_in_one_sentence(run_json, ratios, names, genes, more, says):
    code, res = run_json("plot", "table", *(a.replace("RATIOS", ratios).replace("NAMES", names).replace("GENES", genes)
                                            for a in more))
    assert code == 4 and says in res["message"], res


def test_a_text_that_is_cut_is_warned_about(tmp_path, run_json):
    t = write(tmp_path / "t.tsv", ["x", "y", "g"], [(i, i, "a group with a very long name " * 3) for i in range(5)])
    code, res = run_json("plot", "table", "lines", t, "--x", "x", "--y", "y", "--group", "g", "--print-width-mm", "60")
    assert code == 0 and any("reaches beyond the figure and is cut" in w for w in res["warnings"]), res
    code, res = run_json("plot", "table", "lines", t, "--x", "x", "--y", "y", "--group", "g", "--trim")
    assert code == 0 and not any("is cut" in w for w in res["warnings"]), res


def _leaf(parser, *words):
    for w in words:
        parser = next(a.choices for a in parser._actions if getattr(a, "choices", None) and w in a.choices)[w]
    return parser


def test_every_help_ends_with_an_example_that_parses(monkeypatch):
    parser = cli.build_parser()
    for kind, line in TB.EXAMPLES.items():
        p = _leaf(parser, "plot", "table", kind)
        assert p.epilog.startswith("example") and p.formatter_class is FC.ExampleHelp
        assert line.split()[:4] == ["cartoagent", "plot", "table", kind]
        assert "%(" not in p.format_help()
    # the group takes the example of the list of figure commands once it is there
    monkeypatch.setitem(FC.EXAMPLES, "plot table", {"lines": [TB.EXAMPLES["points"]], "note": None})
    p = _leaf(cli.build_parser(), "plot", "table")
    assert p.epilog == FC.epilog("plot table") and p.formatter_class is FC.ExampleHelp
