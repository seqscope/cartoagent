"""viewer/description.py: the view description, its checks, its file form and its two draw mappings."""

import json

import pytest

from cartoagent import viewer
from cartoagent.errors import UserFixableError
from cartoagent.viewer import ViewDescription, host

BBOX = [600, 3000, 1400, 3500]


def _desc(**kw):
    kw.setdefault("bbox", BBOX)
    return viewer.describe("kidney-sc", **kw)


# ---------------------------------------------------------------- fields and defaults

def test_view_fills_defaults():
    d = _desc(layers=("dapi", "cells", "cells:xeniumranger"),
              outlines=["rois/glom.geojson", ("rois/sec.geojson", "sections")]).to_dict()
    assert d["version"] == 1 and d["dataset"] == "kidney-sc" and d["sample"] is None
    assert d["frame"] == {"bbox": [600.0, 3000.0, 1400.0, 3500.0], "roi": [], "pad": 0.0, "scale": None}
    assert d["orient"] == "raw" and d["rotate_deg"] is None and d["scalebar"] is None
    assert [e["kind"] for e in d["layers"]] == ["raster", "cells", "cells", "outline", "outline"]
    assert d["layers"][0] == {"kind": "raster", "visible": True, "opacity": 1.0, "name": "dapi", "zoom": None,
                              "resample": None, "background": None, "draw_extra": []}
    assert d["layers"][1] == {"kind": "cells", "visible": True, "opacity": 1.0, "cell_model": None, "fill": True,
                              "edges": None, "edge_width_um": None, "colors": None, "unlabeled": None,
                              "draw_extra": []}
    assert d["layers"][2]["cell_model"] == "xeniumranger"
    assert d["layers"][3] == {"kind": "outline", "visible": True, "opacity": 1.0, "file": "rois/glom.geojson",
                              "label": "glom", "color": "#ffffff", "width": 2}
    assert d["layers"][4]["label"] == "sections"


def test_fill_and_colors_are_kept_as_fields():
    d = _desc(layers=[{"kind": "cells", "cell_model": "xr", "fill": False, "edges": "fill",
                       "colors": "colors/xr.tsv", "unlabeled": "#222222"}])
    e = d.layers[0]
    assert e["fill"] is False and e["colors"] == "colors/xr.tsv" and e["edges"] == "fill"
    assert e["unlabeled"] == "#222222"


def test_properties_are_copies():
    d = _desc()
    d.layers[0]["name"] = "changed"
    d.frame["bbox"][0] = -1
    assert d.layers[0]["name"] == "dapi" and d.frame["bbox"][0] == 600.0
    assert d == _desc() and d != _desc(pad=1)
    assert "kidney-sc" in repr(d)


# ---------------------------------------------------------------- save and load

def test_save_load_round_trip(tmp_path):
    d = viewer.describe("kidney-sc", sample="s1", roi=["../../common/01-regions/results/glom.geojson"], pad=25,
                    scale=0.5, orient="yup+rot90", rotate_deg=12.5, scalebar=100,
                    layers=("dapi", {"kind": "cells", "cell_model": "xr", "edges": "#000000", "opacity": 0.6,
                                     "draw_extra": ["--grow", "0.1"]}),
                    outlines=[("../../common/01-regions/results/glom.geojson", "glomeruli")])
    p = d.save(tmp_path / "sub" / "fig1a.view.json")
    assert p.is_file()
    assert json.loads(p.read_text()) == d.to_dict()
    back = viewer.load(p)
    assert back == d and back.to_dict() == d.to_dict()
    assert ViewDescription(d.to_dict()) == d


def test_load_errors(tmp_path):
    with pytest.raises(UserFixableError, match="not found"):
        viewer.load(tmp_path / "none.view.json")
    bad = tmp_path / "bad.view.json"
    bad.write_text("{not json")
    with pytest.raises(UserFixableError, match="not valid JSON"):
        viewer.load(bad)


# ---------------------------------------------------------------- bad input

def _raw(**over):
    d = {"dataset": "kidney-sc", "frame": {"bbox": BBOX}, "layers": [{"kind": "raster", "name": "dapi"}]}
    d.update(over)
    return d


@pytest.mark.parametrize("over,match", [
    (dict(layers=[{"kind": "points"}]), "unknown kind 'points'"),
    (dict(frame={"bbox": [10, 0, 10, 5]}), "min below max"),
    (dict(frame={"bbox": [0, 9, 10, 5]}), "min below max"),
    (dict(frame={"bbox": [0, 0, 10]}), r"\[xmin, ymin, xmax, ymax\]"),
    (dict(frame={"bbox": BBOX, "roi": ["/data/rois/a.geojson"]}), "absolute path"),
    (dict(frame={"bbox": BBOX, "roi": ["~/rois/a.geojson"]}), "absolute path"),
    (dict(layers=[{"kind": "outline", "file": "/tmp/a.geojson"}]), "absolute path"),
    (dict(layers=[{"kind": "cells", "cell_model": "xr", "colors": "/tmp/c.tsv"}]), "absolute path"),
    (dict(dataset="/data/run1"), "absolute path"),
    (dict(dataset=""), "dataset must be text"),
    (dict(version=2), "version 2"),
    (dict(layers=[]), "at least one layer"),
    (dict(frame={"bbox": BBOX, "zoom": 3}), "unknown field 'zoom' in frame"),
    (dict(colour="red"), "unknown field 'colour'"),
    (dict(layers=[{"kind": "raster", "name": "dapi", "edges": "#fff"}]), "unknown field 'edges'"),
    (dict(layers=[{"kind": "raster"}]), "name of layer 1"),
    (dict(layers=[{"kind": "raster", "name": "dapi,hne"}]), "one layer for each"),
    (dict(layers=[{"kind": "raster", "name": "dapi", "opacity": 1.5}]), "between 0 and 1"),
    (dict(layers=[{"kind": "cells", "colors": "c.tsv"}]), "must also name its cell_model"),
    (dict(layers=[{"kind": "outline", "file": "a.geojson", "width": 0}]), "whole number of pixels"),
    (dict(orient="sideways"), "unknown token"),
    (dict(orient="rot90+yup"), "flip first"),
    (dict(frame={"bbox": BBOX, "scale": 0}), "above 0"),
    (dict(scalebar="long"), "must be a number"),
])
def test_bad_input_messages(over, match):
    with pytest.raises(UserFixableError, match=match):
        ViewDescription(_raw(**over))


def test_urls_are_not_paths():
    for ref in ("s3://cartostore/a/b/catalog.yaml", "https://example.org/x/catalog.yaml", "kidney-sc",
                "data/run1"):
        assert ViewDescription(_raw(dataset=ref)).dataset == ref


@pytest.mark.parametrize("kind", ["factors", "hex", "genes", "molecules"])
def test_reserved_kinds_refused(kind):
    with pytest.raises(UserFixableError, match="not built yet"):
        ViewDescription(_raw(layers=[{"kind": "raster", "name": "dapi"}, {"kind": kind}]))
    with pytest.raises(UserFixableError, match="not built yet"):
        ViewDescription.from_draw_argv(["draw", kind, "-d", "kidney-sc", "--out", "cache/a"])


def test_view_argument_errors():
    with pytest.raises(UserFixableError, match="a layer is a name"):
        viewer.describe("kidney-sc", layers=[3])
    with pytest.raises(UserFixableError, match="an outline is"):
        viewer.describe("kidney-sc", outlines=[("a", "b", "c")])


# ---------------------------------------------------------------- to draw commands

def test_draw_commands_share_frame_and_orientation():
    d = viewer.describe("kidney-sc", sample="s1", bbox=BBOX, pad=25, scale=1.25, orient="yup", rotate_deg=30,
                    scalebar=100, layers=("dapi", "cells:xr"))
    cmds = d.draw_commands("cache/fig1a")
    assert cmds == [
        ["draw", "raster", "--dataset", "kidney-sc", "--sample", "s1", "--out", "cache/fig1a",
         "--bbox", "600", "3000", "1400", "3500", "--pad", "25", "--scale", "1.25", "--orient", "yup",
         "--rotate-deg", "30", "--scalebar", "100", "--raster", "dapi"],
        ["draw", "cells", "--dataset", "kidney-sc", "--sample", "s1", "--out", "cache/fig1a",
         "--bbox", "600", "3000", "1400", "3500", "--pad", "25", "--scale", "1.25", "--orient", "yup",
         "--rotate-deg", "30", "--scalebar", "100", "--cell-model", "xr"]]
    a, b = (host.parse_draw(c) for c in cmds)
    for name in ("bbox", "roi", "pad", "scale", "orient", "rotate_deg", "scalebar", "outline", "dataset",
                 "sample", "out"):
        assert getattr(a, name) == getattr(b, name)


def test_draw_commands_defaults_are_left_out():
    cmds = viewer.describe("kidney-sc").draw_commands("cache/a")
    assert cmds == [["draw", "raster", "--dataset", "kidney-sc", "--out", "cache/a", "--raster", "dapi"]]


def test_rasters_with_the_same_settings_share_a_command():
    d = _desc(layers=("dapi", "hne", {"kind": "raster", "name": "t12-f48", "resample": "nearest"}, "cells"))
    cmds = d.draw_commands("cache/a")
    assert [c[1] for c in cmds] == ["raster", "raster", "cells"]
    assert cmds[0][cmds[0].index("--raster") + 1] == "dapi,hne"
    assert cmds[0][cmds[0].index("--out") + 1] == "cache/a"
    assert cmds[1][cmds[1].index("--out") + 1] == "cache/a.2"        # its own provenance file
    assert cmds[1][-4:] == ["--raster", "t12-f48", "--resample", "nearest"]
    assert cmds[2][cmds[2].index("--out") + 1] == "cache/a"


def test_outline_in_frame_roi_becomes_outline():
    d = viewer.describe("kidney-sc", roi=["rois/glom_05.geojson"], pad=25,
                    outlines=["rois/glom_05.geojson", "rois/all.geojson"])
    c = d.draw_commands("cache/a")[0]
    assert c.count("--roi") == 1 and c[c.index("--roi") + 1] == "rois/glom_05.geojson"   # the frame is not changed
    assert c[c.index("--outline") + 1] == "#ffffff" and "--outline-width" not in c


def test_other_outline_files_are_added_only_with_a_bbox():
    d = _desc(outlines=[{"file": "rois/all.geojson", "color": "roi", "width": 3}])
    c = d.draw_commands("cache/a")[0]
    assert c[c.index("--roi") + 1] == "rois/all.geojson"
    assert c[c.index("--outline") + 1] == "roi" and c[c.index("--outline-width") + 1] == "3"
    no_box = viewer.describe("kidney-sc", outlines=["rois/all.geojson"]).draw_commands("cache/a")[0]
    assert "--roi" not in no_box and "--outline" not in no_box


def test_outlines_in_two_colours_are_refused_for_the_static_image():
    d = _desc(outlines=[{"file": "a.geojson", "color": "#ff0000"}, {"file": "b.geojson", "color": "#00ff00"}])
    with pytest.raises(UserFixableError, match="one colour and one width"):
        d.draw_commands("cache/a")


def test_cells_arguments():
    d = _desc(layers=[{"kind": "cells", "cell_model": "xr", "opacity": 0.6, "edges": "#000000",
                       "edge_width_um": 0.5, "colors": "colors/xr.tsv", "unlabeled": "none",
                       "draw_extra": ["--grow", "0.1"]}])
    c = d.draw_commands("cache/a")[0]
    assert c[c.index("--cell-model"):] == ["--cell-model", "xr", "--opacity", "0.6", "--edges", "#000000",
                                           "--edge-width", "0.5", "--colors", "xr-cell:colors/xr.tsv",
                                           "--unlabeled", "none", "--grow", "0.1"]
    a = host.parse_draw(c)
    assert a.opacity == 0.6 and a.edge_width == 0.5 and a.grow == 0.1 and a.colors == ["xr-cell:colors/xr.tsv"]


def test_cells_without_fill():
    d = _desc(layers=[{"kind": "cells", "fill": False, "edges": "#ffffff"}])
    c = d.draw_commands("cache/a")[0]
    assert c[c.index("--opacity") + 1] == "0" and c[c.index("--edges") + 1] == "#ffffff"
    with pytest.raises(UserFixableError, match="fill false and no edges"):
        _desc(layers=[{"kind": "cells", "fill": False}]).draw_commands("cache/a")


def test_draw_commands_refusals():
    with pytest.raises(UserFixableError, match="absolute path"):
        _desc().draw_commands("/tmp/out")
    only_outline = ViewDescription(_raw(layers=[{"kind": "outline", "file": "a.geojson"}]))
    with pytest.raises(UserFixableError, match="no raster or cells layer"):
        only_outline.draw_commands("cache/a")


def test_negative_coordinates_are_accepted_by_the_parser():
    c = viewer.describe("kidney-sc", bbox=[-120.5, -30, 400, 250.25]).draw_commands("cache/a")[0]
    assert host.parse_draw(c).bbox == ["-120.5", "-30", "400", "250.25"]


DESCRIPTIONS = [
    dict(),
    dict(bbox=BBOX, layers=("dapi", "cells")),
    dict(sample="s1", bbox=BBOX, pad=25, scale=1.25, orient="yup+rot90", rotate_deg=30, scalebar=100,
         layers=("hne", "cells:xeniumranger"), outlines=["rois/a.geojson"]),
    dict(bbox=BBOX, roi=["rois/glom_05.geojson", "rois/glom_06.geojson"], pad=10, layers=("dapi", "sge", "cells"),
         outlines=[{"file": "rois/glom_05.geojson", "color": "roi", "width": 4},
                   {"file": "rois/glom_06.geojson", "color": "roi", "width": 4}]),
    dict(bbox=[-120.5, -30, 400, 250.25], layers=[
        {"kind": "raster", "name": "dapi", "zoom": 16, "resample": "bilinear", "background": "white"},
        {"kind": "raster", "name": "t12-f48", "resample": "nearest", "draw_extra": ["--refresh"]},
        {"kind": "cells", "cell_model": "xr", "fill": False, "edges": "fill", "edge_width_um": 0.5,
         "colors": "colors/xr.tsv", "unlabeled": "#222222", "draw_extra": ["--grow", "0.1", "--rigid", "a.rigid.json"]},
        {"kind": "cells", "cell_model": "cartloader", "opacity": 0.4}]),
]


@pytest.mark.parametrize("kw", DESCRIPTIONS)
def test_every_argument_list_is_accepted_by_the_real_parser(kw):
    d = viewer.describe("kidney-sc", **kw)
    cmds = d.draw_commands("cache/fig")
    assert cmds
    for c in cmds:
        assert all(isinstance(x, str) for x in c)
        a = host.parse_draw(c)                       # raises when the real parser refuses the list
        assert a.command == "draw" and a.draw_command == c[1] and a.dataset == "kidney-sc"
        assert a.out.startswith("cache/fig")


def test_parse_draw_refuses_an_unknown_option():
    with pytest.raises(UserFixableError, match="not a valid cartoagent draw command"):
        host.parse_draw(["draw", "raster", "-d", "x", "--out", "o", "--raster", "dapi", "--no-such-option"])


# ---------------------------------------------------------------- from a draw command, and the round trip

def test_from_draw_argv_raster():
    d = ViewDescription.from_draw_argv(
        ["cartoagent", "draw", "raster", "-d", "kidney-sc", "-s", "s1", "-o", "cache/a", "--raster", "dapi,hne",
         "--bbox", "600,3000,1400,3500", "--pad", "25", "--scale", "1.25", "--orient", "yup", "--rotate-deg", "30",
         "--scale-bar", "100", "--zoom", "16", "--resample", "lanczos", "--background", "white",
         "-r", "rois/a.geojson", "--outline", "--outline-width", "3", "--no-scalebar-label"]).to_dict()
    assert d["dataset"] == "kidney-sc" and d["sample"] == "s1"
    assert d["frame"] == {"bbox": [600.0, 3000.0, 1400.0, 3500.0], "roi": ["rois/a.geojson"], "pad": 25.0,
                          "scale": 1.25}
    assert d["orient"] == "yup" and d["rotate_deg"] == 30.0 and d["scalebar"] == 100.0
    assert [(e["kind"], e.get("name")) for e in d["layers"]] == [("raster", "dapi"), ("raster", "hne"),
                                                                 ("outline", None)]
    for e in d["layers"][:2]:
        assert (e["zoom"], e["resample"], e["background"]) == (16, "lanczos", "white")
        assert e["draw_extra"] == ["--no-scalebar-label"]
    assert d["layers"][2] == {"kind": "outline", "visible": True, "opacity": 1.0, "file": "rois/a.geojson",
                              "label": "a", "color": "#ffffff", "width": 3}


def test_from_draw_argv_cells():
    d = ViewDescription.from_draw_argv(
        ["draw", "cells", "-d", "kidney-sc", "--out", "cache/a", "--bbox", "600", "3000", "1400", "3500",
         "--cell-model", "xr", "--opacity", "0.5", "--edges", "fill", "--edge-width", "0.5",
         "--colors", "xr:colors/xr.tsv", "--unlabeled", "none", "--grow", "0.1", "--refresh",
         "--groups", "groups.tsv", "--rigid", "a.rigid.json"])
    e = d.layers[0]
    assert e["kind"] == "cells" and e["cell_model"] == "xr" and e["opacity"] == 0.5 and e["edges"] == "fill"
    assert e["edge_width_um"] == 0.5 and e["colors"] == "colors/xr.tsv" and e["unlabeled"] == "none"
    assert e["fill"] is True
    assert e["draw_extra"] == ["--refresh", "--rigid", "a.rigid.json", "--grow", "0.1", "--groups", "groups.tsv"]
    assert d.uses_rigid()
    assert not _desc().uses_rigid()


def test_from_draw_argv_keeps_colour_tables_it_cannot_place():
    d = ViewDescription.from_draw_argv(
        ["draw", "cells", "-d", "kidney-sc", "--out", "cache/a", "--colors", "xr-cell:a.tsv", "--colors",
         "xr-cell:b.tsv"])
    e = d.layers[0]
    assert e["colors"] is None and e["draw_extra"] == ["--colors", "xr-cell:a.tsv", "--colors", "xr-cell:b.tsv"]
    assert d.draw_commands("cache/a")[0][-4:] == ["--colors", "xr-cell:a.tsv", "--colors", "xr-cell:b.tsv"]


def test_from_draw_argv_refusals():
    with pytest.raises(UserFixableError, match="must start with"):
        ViewDescription.from_draw_argv(["plot", "panel"])
    with pytest.raises(UserFixableError, match="cannot be turned into a view description"):
        ViewDescription.from_draw_argv(["draw", "nothing", "-d", "x", "--out", "o"])
    with pytest.raises(UserFixableError, match="not a valid cartoagent draw command"):
        ViewDescription.from_draw_argv(["draw", "raster", "-d", "x", "--out", "o"])       # --raster is required
    with pytest.raises(UserFixableError, match="min below max"):
        ViewDescription.from_draw_argv(["draw", "raster", "-d", "x", "--out", "o", "--raster", "dapi",
                                        "--bbox", "5", "0", "1", "9"])


ARGVS = [
    ["draw", "raster", "--dataset", "kidney-sc", "--out", "cache/a", "--raster", "dapi"],
    ["draw", "raster", "--dataset", "kidney-sc", "--sample", "s1", "--out", "cache/a",
     "--bbox", "600", "3000", "1400", "3500", "--roi", "rois/a.geojson", "--roi", "rois/b.geojson", "--pad", "25",
     "--scale", "1.25", "--orient", "yup+rot90", "--rotate-deg", "30", "--scalebar", "100",
     "--outline", "roi", "--outline-width", "3",
     "--raster", "dapi,hne", "--zoom", "16", "--resample", "lanczos", "--background", "white",
     "--no-scalebar-label"],
    ["draw", "cells", "--dataset", "kidney-sc", "--out", "cache/a", "--roi", "rois/a.geojson", "--pad", "10",
     "--outline", "#ffffff",
     "--cell-model", "xr", "--opacity", "0.5", "--edges", "fill", "--edge-width", "0.5",
     "--colors", "xr-cell:colors/xr.tsv", "--unlabeled", "none", "--refresh", "--grow", "0.1"],
    ["draw", "cells", "--dataset", "s3://cartostore/a/b/catalog.yaml", "--out", "cache/a",
     "--bbox", "-120.5", "-30", "400", "250.25", "--orient", "rot270"],
]


@pytest.mark.parametrize("argv", ARGVS)
def test_round_trip_from_a_draw_command(argv):
    """draw command -> description -> draw command gives the same list, and the same description again."""
    d = ViewDescription.from_draw_argv(argv)
    cmds = d.draw_commands("cache/a")
    assert cmds == [argv]
    assert ViewDescription.from_draw_argv(cmds[0]) == d


@pytest.mark.parametrize("kw", [
    dict(bbox=BBOX, layers=("dapi",)),
    dict(sample="s1", bbox=BBOX, pad=25, scale=1.25, orient="yup+rot90", rotate_deg=30, scalebar=100,
         layers=("hne",), roi=["rois/a.geojson"], outlines=["rois/a.geojson"]),
    dict(roi=["rois/glom_05.geojson"], pad=10, layers=("cells:xr",),
         outlines=[{"file": "rois/glom_05.geojson", "color": "roi", "width": 4}]),
    dict(bbox=BBOX, layers=[{"kind": "cells", "cell_model": "xr", "opacity": 0.4, "edges": "#000000",
                             "edge_width_um": 0.5, "colors": "colors/xr.tsv", "unlabeled": "#222222",
                             "draw_extra": ["--grow", "0.1"]}]),
    dict(bbox=BBOX, layers=("dapi", "hne")),
])
def test_round_trip_from_a_description(kw):
    """description -> draw command -> description gives the same description (one command's worth of layers)."""
    d = viewer.describe("kidney-sc", **kw)
    cmds = d.draw_commands("cache/a")
    assert len(cmds) == 1
    assert ViewDescription.from_draw_argv(cmds[0]) == d


def test_round_trip_layer_by_layer():
    """A description with a raster and a cells layer: each command gives back that layer with the same frame,
    orientation and outlines."""
    d = viewer.describe("kidney-sc", bbox=BBOX, scale=1.0, orient="yup", layers=("dapi", "cells:xr"),
                    roi=["rois/a.geojson"], outlines=["rois/a.geojson"])
    whole = d.to_dict()
    for cmd, layer in zip(d.draw_commands("cache/a"), whole["layers"][:2]):
        back = ViewDescription.from_draw_argv(cmd).to_dict()
        assert back["layers"] == [layer, whole["layers"][2]]
        assert {k: back[k] for k in back if k != "layers"} == {k: whole[k] for k in whole if k != "layers"}


# ---------------------------------------------------------------- where the two drawings could differ

def test_frame_roi_without_an_outline_layer_is_refused_when_an_outline_is_drawn():
    d = _desc(roi=["a.geojson"], outlines=["b.geojson"])
    with pytest.raises(UserFixableError, match="a.geojson has no outline layer"):
        d.draw_commands("cache/a")
    ok = _desc(roi=["a.geojson"], outlines=["a.geojson", "b.geojson"]).draw_commands("cache/a")[0]
    assert ok.count("--roi") == 2 and "--outline" in ok
    plain = _desc(roi=["a.geojson"]).draw_commands("cache/a")[0]          # no outline drawn: nothing to refuse
    assert plain.count("--roi") == 1 and "--outline" not in plain


def test_two_frame_roi_files_need_a_bbox():
    with pytest.raises(UserFixableError, match="2 ROI files and no bbox"):
        viewer.describe("kidney-sc", roi=["a.geojson", "b.geojson"])
    with pytest.raises(UserFixableError, match="2 ROI files and no bbox"):
        ViewDescription.from_draw_argv(["draw", "raster", "-d", "k", "--out", "o", "--raster", "dapi",
                                        "-r", "a.geojson", "-r", "b.geojson"])
    assert _desc(roi=["a.geojson", "b.geojson"]).frame["roi"] == ["a.geojson", "b.geojson"]
    assert viewer.describe("kidney-sc", roi="a.geojson").frame["roi"] == ["a.geojson"]


@pytest.mark.parametrize("extra,match", [
    (["--out", "cache/x"], "--out, which has a field of its own; set the out argument"),
    (["-o", "cache/x"], "-o, which has a field of its own"),
    (["--out=cache/x"], "--out, which has a field of its own"),
    (["--bbox", "0", "0", "1", "1"], "set frame bbox instead"),
    (["--dataset", "other"], "set dataset instead"),
    (["--roi", "a.geojson"], "set frame roi instead"),
    (["--orient", "yup"], "set orient instead"),
    (["--pad", "0"], "set frame pad instead"),
    (["--opacity", "0.5"], "set opacity of the layer instead"),
    (["--edge-width", "1"], "set edge_width_um of the layer instead"),
    (["--groups", "/abs/g.tsv"], "absolute path"),
    (["--rigid", "~/a.rigid.json"], "absolute path"),
    (["--runbook", "/abs/rb"], "absolute path"),
    (["--names", "xr:/abs/names.tsv"], "absolute path"),
    (["--colors", "xr-cell:/abs/c.tsv"], "absolute path"),
    (["--no-such-option"], "not a valid cartoagent draw command"),
])
def test_draw_extra_is_checked(extra, match):
    with pytest.raises(UserFixableError, match=match):
        _desc(layers=[{"kind": "cells", "draw_extra": extra}])


def test_draw_extra_of_a_raster_layer_is_checked():
    with pytest.raises(UserFixableError, match="--zoom, which has a field of its own; set zoom of the layer"):
        _desc(layers=[{"kind": "raster", "name": "dapi", "draw_extra": ["--zoom", "16"]}])
    with pytest.raises(UserFixableError, match="set name of the layer"):
        _desc(layers=[{"kind": "raster", "name": "dapi", "draw_extra": ["--raster", "hne"]}])
    ok = _desc(layers=[{"kind": "raster", "name": "dapi",
                        "draw_extra": ["--refresh", "--rigid", "a.rigid.json", "--names", "t12:names/a.tsv"]}])
    assert ok.draw_commands("cache/a")[0][-5:] == ["--refresh", "--rigid", "a.rigid.json", "--names",
                                                   "t12:names/a.tsv"]


def test_from_draw_argv_refuses_absolute_paths_in_every_option():
    base = ["draw", "cells", "-d", "k", "--out", "cache/a"]
    for more in (["--runbook", "/abs/rb"], ["--groups", "/abs/g.tsv"], ["--rigid", "/abs/r.json"],
                 ["--roi", "/abs/a.geojson"]):
        with pytest.raises(UserFixableError, match="absolute path"):
            ViewDescription.from_draw_argv(base + more)


def test_numpy_numbers_are_accepted_and_saved_plain(tmp_path):
    np = pytest.importorskip("numpy")
    d = viewer.describe("kidney-sc", bbox=np.array([600, 3000, 1400, 3500]), pad=np.float32(2), scale=np.float64(0.5),
                    scalebar=np.int64(100), rotate_deg=np.int32(30),
                    layers=[{"kind": "raster", "name": "dapi", "zoom": np.int64(16), "opacity": np.float32(0.5)}],
                    outlines=[{"file": "a.geojson", "width": np.int64(3)}])
    data = d.to_dict()
    assert data["frame"] == {"bbox": [600.0, 3000.0, 1400.0, 3500.0], "roi": [], "pad": 2.0, "scale": 0.5}
    assert data["layers"][0]["zoom"] == 16 and data["layers"][1]["width"] == 3
    for v in data["frame"]["bbox"] + [data["frame"]["pad"], data["scalebar"], data["rotate_deg"],
                                      data["layers"][0]["opacity"]]:
        assert type(v) is float
    assert type(data["layers"][0]["zoom"]) is int and type(data["layers"][1]["width"]) is int
    assert viewer.load(d.save(tmp_path / "a.view.json")) == d            # plain JSON
    assert d == viewer.describe("kidney-sc", bbox=(600, 3000, 1400, 3500), pad=2, scale=0.5, scalebar=100,
                            rotate_deg=30, layers=[{"kind": "raster", "name": "dapi", "zoom": 16, "opacity": 0.5}],
                            outlines=[{"file": "a.geojson", "width": 3}])
    for bad in (np.array([1, 2, 3]), "1 2 3 4", 5, [0, 0, True, 4], [0, 0, float("nan"), 4]):
        with pytest.raises(UserFixableError, match="bbox"):
            viewer.describe("kidney-sc", bbox=bad)
    with pytest.raises(UserFixableError, match="whole number"):
        _desc(layers=[{"kind": "raster", "name": "dapi", "zoom": 16.5}])


def test_general_options_before_draw_are_dropped():
    plain = ["draw", "cells", "-d", "k", "--out", "cache/a", "--bbox", "0", "0", "10", "10"]
    want = ViewDescription.from_draw_argv(plain)
    for head in (["-v"], ["-vv"], ["--json"], ["--dry-run"], ["--threads", "4"], ["-t", "4"], ["--threads=4"],
                 ["cartoagent", "--json", "-v", "--threads", "4"]):
        assert ViewDescription.from_draw_argv(head + plain) == want
    assert want.draw_commands("cache/a") == [plain[:2] + ["--dataset", "k"] + plain[4:]]
    with pytest.raises(UserFixableError, match="must start with"):
        ViewDescription.from_draw_argv(["--threads", "4", "plot", "panel"])


def test_rasters_are_joined_only_when_next_to_each_other():
    """The commands keep the order of the layers: dapi, cells, hne is three commands, not `dapi,hne` then cells."""
    cmds = _desc(layers=("dapi", "cells", "hne")).draw_commands("cache/a")
    assert [(c[1], c[c.index("--out") + 1]) for c in cmds] == [("raster", "cache/a"), ("cells", "cache/a"),
                                                              ("raster", "cache/a.2")]
    assert cmds[0][-1] == "dapi" and cmds[2][-1] == "hne"
    split = _desc(layers=("dapi", {"kind": "raster", "name": "t12", "resample": "nearest"}, "hne"))
    assert [c[c.index("--raster") + 1] for c in split.draw_commands("cache/a")] == ["dapi", "t12", "hne"]


def test_fields_only_the_map_uses():
    d = _desc(layers=[{"kind": "raster", "name": "dapi", "opacity": 0.3},
                      {"kind": "cells", "fill": False, "edges": "#ffffff", "opacity": 0.5},
                      {"kind": "cells", "opacity": 0.4, "visible": False}],
              outlines=[{"file": "a.geojson", "opacity": 0.2}])
    cmds = d.draw_commands("cache/a")
    assert "--opacity" not in cmds[0]                                     # draw raster has no such option
    assert cmds[1][cmds[1].index("--opacity") + 1] == "0"
    assert cmds[2][cmds[2].index("--opacity") + 1] == "0.4"               # switched off on the map, still drawn
    notes = d.map_only_notes()
    assert len(notes) == 4
    assert "layer 1 (dapi) has opacity 0.3 on the map" in notes[0]
    assert "layer 2 (cells) has opacity 0.5 on the map" in notes[1] and "unfilled" in notes[1]
    assert "layer 3 (cells) is switched off on the map" in notes[2]
    assert "layer 4 (a) has opacity 0.2 on the map" in notes[3]
    assert _desc(layers=("dapi", "cells")).map_only_notes() == []
    left_out = viewer.describe("kidney-sc", outlines=["rois/all.geojson"]).map_only_notes()
    assert len(left_out) == 1 and "on the map only" in left_out[0]


def test_cells_without_fill_round_trip():
    d = _desc(layers=[{"kind": "cells", "fill": False, "edges": "#ffffff"}])
    back = ViewDescription.from_draw_argv(d.draw_commands("cache/a")[0])
    assert back == d and back.layers[0]["fill"] is False and back.layers[0]["opacity"] == 1.0
