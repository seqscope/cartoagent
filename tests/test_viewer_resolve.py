"""viewer/resolve.py: from a view description and its opened Dataset to the map message.

Toy Catalogs only (tests/helpers/catalogs.py); nothing is read from the network. A remote Dataset is imitated by
making the toy Dataset answer with s3:// references.
"""

import json
from pathlib import Path

import pytest
from shapely.geometry import MultiPolygon, Polygon, box

from cartoagent import roi as roimod
from cartoagent import viewer
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError
from cartoagent.viewer import coords, host, resolve as R
from helpers.catalogs import make_single

EXAMPLE = json.loads((Path(__file__).parent / "data" / "viewer" / "message.example.json").read_text())
BBOX = [10, 5, 90, 45]                      # inside the toy Sample (0..100 x 0..50 µm)
S3 = "s3://toy-bucket/coll/toy-single/"


# ---------------------------------------------------------------- fixtures

@pytest.fixture
def unit(tmp_path, monkeypatch):
    """A unit folder with a toy Catalog in data/single whose tile files are not empty. Returns the folder."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    folder = make_single(tmp_path / "data" / "single")
    for name in ("dapi.pmtiles", "sge-dark.pmtiles", "seg-boundaries.pmtiles", "t12-f3-raster.pmtiles"):
        (folder / name).write_bytes(b"PMTiles" + name.encode())
    return tmp_path


def _view(**kw):
    kw.setdefault("bbox", BBOX)
    kw.setdefault("scale", 0.5)
    return viewer.describe("data/single", **kw)


def _remote(ds, monkeypatch):
    """Make an opened toy Dataset answer as a Catalog in a public bucket does."""
    monkeypatch.setattr(ds, "raster_pmtiles", lambda name: S3 + f"{name}.pmtiles")
    monkeypatch.setattr(ds, "boundaries_pmtiles", lambda cm=None: S3 + "seg-boundaries.pmtiles")
    return ds


def _rois(unit):
    """Three files as the commands write them: one ROI, Tissue sections, domains (one with a hole and two
    parts)."""
    d = unit / "rois"
    roimod.write_roi(d / "glom.geojson", box(20, 10, 40, 30), "glom_05", color="#D55E00", catalog_id="")
    roimod.write_roi_collection(d / "sections.rois.geojson", [
        roimod.Roi("S01", box(0, 0, 50, 50), {"color": "#0072B2"}),
        roimod.Roi("S02", box(50, 0, 100, 50), {"color": "#009E73"})])
    ring = Polygon([(10, 10), (30, 10), (30, 30), (10, 30)], [[(15, 15), (25, 15), (25, 25), (15, 25)]])
    roimod.write_roi_collection(d / "domains.geojson", [
        roimod.Roi("cortex", MultiPolygon([ring, box(60, 10, 80, 30)]), {"color": "#CC79A7"}),
        roimod.Roi("medulla", box(40, 35, 60, 45), {"color": "#F0E442"}),
        roimod.Roi("papilla", box(85, 35, 95, 45), {"color": "#56B4E9"})])
    return d


# ---------------------------------------------------------------- the shape of the message

def _same_type(got, want):
    if isinstance(want, bool) or isinstance(got, bool):
        return isinstance(got, bool) and isinstance(want, bool)
    if isinstance(want, (int, float)):
        return isinstance(got, (int, float))
    return isinstance(got, type(want))


def check_message(msg):
    """The message has the fields of tests/data/viewer/message.example.json, with values of the same kind, and
    is plain JSON."""
    assert json.loads(json.dumps(msg)) == msg                               # plain JSON, nothing else
    assert list(msg) == list(EXAMPLE)
    for k, want in EXAMPLE.items():
        assert _same_type(msg[k], want), k
    assert len(msg["frame_lonlat"]) == 4 and all(len(p) == 2 for p in msg["frame_lonlat"])
    assert len(msg["box"]) == 2 and all(isinstance(v, int) and v > 0 for v in msg["box"])
    assert [len(p) for p in msg["max_bounds"]] == [2, 2]
    assert all(isinstance(n, str) and "\n" not in n for n in msg["notes"])
    by_kind = {e["kind"]: e for e in EXAMPLE["layers"]}
    ids = [e["id"] for e in msg["layers"]]
    assert len(set(ids)) == len(ids)
    for e in msg["layers"]:
        want = by_kind[e["kind"]]
        assert list(e) == list(want), e["id"]
        assert e["role"] == want["role"]
        assert e["colors"] is None and e["min_show_zoom"] is None and e["max_request_bytes"] is None
        assert isinstance(e["label"], str) and e["label"]
        assert isinstance(e["visible"], bool) and 0 <= e["opacity"] <= 1
        if want["source"] is None:
            assert e["source"] is None
        else:
            assert list(e["source"]) in (["url"], ["key"])
        assert (e["paint"] is None) == (want["paint"] is None)
        if want["paint"] is not None:
            assert list(e["paint"]) == list(want["paint"])
        assert (e["geojson"] is None) == (want["geojson"] is None)
        if e["geojson"] is not None:
            assert e["geojson"]["type"] == "FeatureCollection"
            for f in e["geojson"]["features"]:
                assert list(f) == list(want["geojson"]["features"][0])
                assert list(f["properties"]) == ["name", "color"]


def test_example_passes_its_own_check():
    check_message(EXAMPLE)


def test_message_has_the_shape_of_the_example(unit):
    d = _rois(unit)
    r = R.resolve(_view(layers=("dapi", "cells"), outlines=[("rois/glom.geojson", "glomeruli")]), base=unit)
    assert r.ok and r.why == "" and d.is_dir()
    check_message(r.message)
    assert [e["id"] for e in r.message["layers"]] == ["l0", "l1", "l2"]
    assert [e["kind"] for e in r.message["layers"]] == ["raster", "cells", "outline"]
    assert [e["label"] for e in r.message["layers"]] == ["dapi", "cells", "glomeruli"]
    assert r.message["notes"] == r.notes


# ---------------------------------------------------------------- where the files are read from

def test_remote_reference_becomes_https(unit, monkeypatch):
    ds = _remote(open_dataset(str(unit / "data" / "single")), monkeypatch)
    r = R.resolve(_view(layers=("dapi", "cells")), base=unit, ds=ds)
    check_message(r.message)
    assert [e["source"] for e in r.message["layers"]] == [
        {"url": "https://toy-bucket.s3.amazonaws.com/coll/toy-single/dapi.pmtiles"},
        {"url": "https://toy-bucket.s3.amazonaws.com/coll/toy-single/seg-boundaries.pmtiles"}]
    assert r.files == {}
    monkeypatch.setenv("CARTOAGENT_S3_REGION", "us-west-2")
    r = R.resolve(_view(layers=("dapi",)), base=unit, ds=ds)
    assert r.message["layers"][0]["source"]["url"] == host.to_https(S3 + "dapi.pmtiles")
    assert ".s3.us-west-2.amazonaws.com/" in r.message["layers"][0]["source"]["url"]


def test_local_reference_becomes_a_key_and_no_path_is_sent(unit):
    _rois(unit)
    r = R.resolve(_view(layers=("dapi", "sge", "cells", "dapi"), outlines=["rois/glom.geojson"]), base=unit)
    check_message(r.message)
    sources = [e["source"] for e in r.message["layers"]]
    assert sources == [{"key": "k0"}, {"key": "k1"}, {"key": "k2"}, {"key": "k0"}, None]   # one key per file
    folder = (unit / "data" / "single").resolve()
    assert r.files == {"k0": folder / "dapi.pmtiles", "k1": folder / "sge-dark.pmtiles",
                       "k2": folder / "seg-boundaries.pmtiles"}
    text = json.dumps(r.message)
    for part in (str(unit), str(unit.resolve()), "data/single", "rois/", ".pmtiles", ".geojson"):
        assert part not in text, part


def test_colors_is_null_for_every_layer(unit):
    _rois(unit)
    desc = _view(layers=("dapi", {"kind": "cells", "cell_model": "seg", "colors": "colors/seg.tsv"}),
                 outlines=["rois/glom.geojson"])
    r = R.resolve(desc, base=unit)
    assert len(r.message["layers"]) == 3 and all(e["colors"] is None for e in r.message["layers"])


# ---------------------------------------------------------------- cells

def test_filled_cells_give_the_one_line_note(unit):
    r = R.resolve(_view(layers=("dapi", "cells", "cells:seg")), base=unit)
    assert r.notes.count(R.CELL_COLOURS_NOTE) == 1                     # said once, also for two layers
    assert [e["label"] for e in r.message["layers"]] == ["dapi", "cells (seg)", "cells (seg)"]
    cells = r.message["layers"][1]
    assert cells["role"] == "polygons" and cells["paint"] == {"edges": "#ffffff", "edge_width_um": None}

    plain = {"kind": "cells", "fill": False, "edges": "255,0,0", "edge_width_um": 0.5, "opacity": 0.4,
             "visible": False}
    r = R.resolve(_view(layers=("dapi", plain)), base=unit)
    assert R.CELL_COLOURS_NOTE not in r.notes
    cells = r.message["layers"][1]
    assert cells["paint"] == {"edges": "#ff0000", "edge_width_um": 0.5}
    assert cells["opacity"] == 0.4 and cells["visible"] is False

    r = R.resolve(_view(layers=({"kind": "cells", "fill": False, "edges": "fill"},)), base=unit)
    assert R.CELL_COLOURS_NOTE in r.notes and r.message["layers"][0]["paint"]["edges"] == "#ffffff"


def test_cells_without_outlines_are_left_out_with_a_line(unit, monkeypatch):
    r = R.resolve(_view(layers=("dapi", "cells:nosuch")), base=unit)
    assert [e["kind"] for e in r.message["layers"]] == ["raster"]
    assert any("no cell model 'nosuch'" in n and "seg" in n for n in r.notes)

    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setattr(ds, "capabilities", lambda: {"local_only_layers": ["seg"]})
    r = R.resolve(_view(layers=("dapi", "cells")), base=unit, ds=ds)
    assert [e["kind"] for e in r.message["layers"]] == ["raster"]
    assert any("only as local FICTURE2 output" in n for n in r.notes)


# ---------------------------------------------------------------- outlines

def test_roi_section_and_domain_files_become_lonlat_geojson(unit):
    _rois(unit)
    desc = _view(layers=("dapi",), outlines=[
        {"file": "rois/glom.geojson", "color": "roi"},
        {"file": "rois/sections.rois.geojson", "label": "sections", "color": "yellow", "width": 3},
        {"file": "rois/domains.geojson", "color": "roi", "opacity": 0.5}])
    r = R.resolve(desc, base=unit)
    check_message(r.message)
    glom, sections, domains = r.message["layers"][1:]
    assert [len(e["geojson"]["features"]) for e in (glom, sections, domains)] == [1, 2, 3]
    assert [e["label"] for e in (glom, sections, domains)] == ["glom", "sections", "domains"]
    assert glom["paint"] == {"color": "roi", "width": 2}
    assert sections["paint"] == {"color": "#ffff00", "width": 3} and domains["opacity"] == 0.5
    props = lambda e: [(f["properties"]["name"], f["properties"]["color"]) for f in e["geojson"]["features"]]  # noqa: E731
    assert props(glom) == [("glom_05", "#D55E00")]
    assert props(sections) == [("S01", "#0072B2"), ("S02", "#009E73")]
    assert props(domains) == [("cortex", "#CC79A7"), ("medulla", "#F0E442"), ("papilla", "#56B4E9")]

    # coordinates are lon/lat of the µm shape: back in µm they are the box 20..40 x 10..30
    geom = glom["geojson"]["features"][0]["geometry"]
    assert geom["type"] == "Polygon" and len(geom["coordinates"]) == 1
    um = [coords.lonlat_to_um(lon, lat) for lon, lat in geom["coordinates"][0]]
    assert min(x for x, _ in um) == pytest.approx(20, abs=1e-3) and max(x for x, _ in um) == pytest.approx(40, abs=1e-3)
    assert min(y for _, y in um) == pytest.approx(10, abs=1e-3) and max(y for _, y in um) == pytest.approx(30, abs=1e-3)
    assert all(abs(lon) < 0.01 and abs(lat) < 0.01 for lon, lat in geom["coordinates"][0])

    # a shape with two parts and a hole: its two outer rings only, as the static image outlines it
    cortex = domains["geojson"]["features"][0]["geometry"]
    assert cortex["type"] == "MultiPolygon" and [len(p) for p in cortex["coordinates"]] == [1, 1]


def test_outline_over_the_cap_is_left_out_with_a_line(unit, monkeypatch):
    _rois(unit)
    monkeypatch.setattr(R, "MAX_OUTLINE_BYTES", 300)
    r = R.resolve(_view(layers=("dapi",), outlines=["rois/glom.geojson", "rois/domains.geojson"]), base=unit)
    assert [e["label"] for e in r.message["layers"]] == ["dapi", "glom"]
    assert any(n.startswith("outline 'domains' is left out of the map: its 3 shapes") for n in r.notes)


def test_missing_outline_file_is_refused(unit):
    with pytest.raises(UserFixableError, match="not found"):
        R.resolve(_view(layers=("dapi",), outlines=["rois/nosuch.geojson"]), base=unit)


# ---------------------------------------------------------------- layers that cannot be shown

def test_missing_raster_is_left_out_with_a_line(unit):
    r = R.resolve(_view(layers=("hne", "dapi")), base=unit)
    check_message(r.message)
    assert [e["id"] for e in r.message["layers"]] == ["l1"] and r.message["layers"][0]["label"] == "dapi"
    assert r.notes == ["no raster 'hne' in this Catalog (rasters: sge, dapi, t12-f3); the map leaves it out"]


def test_empty_file_is_left_out_with_a_line(unit):
    (unit / "data" / "single" / "dapi.pmtiles").write_bytes(b"")
    r = R.resolve(_view(layers=("dapi", "sge")), base=unit)
    assert [e["label"] for e in r.message["layers"]] == ["sge"] and list(r.files) == ["k0"]
    assert r.notes == ["the file of raster 'dapi' is missing or empty; the map leaves it out"]


def test_missing_file_is_left_out_with_a_line_that_says_so(unit):
    (unit / "data" / "single" / "dapi.pmtiles").unlink()
    (unit / "data" / "single" / "seg-boundaries.pmtiles").unlink()
    r = R.resolve(_view(layers=("dapi", "sge", "cells")), base=unit)
    assert [e["label"] for e in r.message["layers"]] == ["sge"]
    assert r.notes == ["the Catalog lists raster 'dapi' but its file is missing; the map leaves it out",
                       "the Catalog lists the cell outlines of cell model 'seg' but their file is missing; the map "
                       "leaves the cell outlines out"]
    (unit / "data" / "single" / "t12-f3-raster.pmtiles").unlink()                   # a model raster too
    r = R.resolve(_view(layers=("t12-f3", "sge")), base=unit)
    assert r.notes == ["the Catalog lists raster 't12-f3' but its file is missing; the map leaves it out"]


def test_several_cell_models_and_none_named(unit):
    import yaml
    path = unit / "data" / "single" / "catalog.yaml"
    cat = yaml.safe_load(path.read_text())
    cat["assets"]["factors"].append({"id": "seg2", "decode_id": "seg2", "cells_id": "seg2", "rgb": "seg-rgb.tsv",
                                     "post": "seg-pseudobulk.tsv",
                                     "pmtiles": {"cells": "seg-cells.pmtiles", "boundaries": "seg-boundaries.pmtiles"}})
    path.write_text(yaml.safe_dump(cat, sort_keys=False))
    r = R.resolve(_view(layers=("dapi", "cells")), base=unit)
    assert [e["kind"] for e in r.message["layers"]] == ["raster"]
    assert r.notes == ["this Sample has several cell models (seg, seg2); name one in the layer "
                       "(\"cells:<cell model>\"); the map leaves the cell outlines out"]
    r = R.resolve(_view(layers=("dapi", "cells:seg2")), base=unit)
    assert [e["label"] for e in r.message["layers"]] == ["dapi", "cells"] and r.notes == [R.CELL_COLOURS_NOTE]


def test_no_layer_left_means_no_map(unit):
    r = R.resolve(_view(layers=("hne",)), base=unit)
    assert not r.ok and r.message is None and r.files == {}
    assert r.why.startswith("no map: none of the layers") and "no raster 'hne'" in r.why and "\n" not in r.why
    assert R.availability(_view(layers=("hne",)), base=unit) == (False, r.why)
    assert R.availability(_view(), base=unit) == (True, "")


def test_ficture2_output_only_means_no_map(unit, monkeypatch):
    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setitem(ds.access, "mode", "local-fic")
    r = R.resolve(_view(), base=unit, ds=ds)
    assert not r.ok and r.message is None
    assert r.why == ("no map: this Dataset was opened as FICTURE2 output only (local-fic), which has no tiles; "
                     "the static image is shown.")


def test_offline_rule(unit, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    assert R.resolve(_view(layers=("dapi", "cells")), base=unit).ok                # local files: no network
    ds = _remote(open_dataset(str(unit / "data" / "single")), monkeypatch)
    r = R.resolve(_view(layers=("dapi",)), base=unit, ds=ds)
    assert not r.ok and "CARTOAGENT_OFFLINE is set" in r.why and r.why.startswith("no map: ")
    monkeypatch.delenv("CARTOAGENT_OFFLINE")
    assert R.resolve(_view(layers=("dapi",)), base=unit, ds=ds).ok


def test_offline_with_local_and_remote_sources_means_no_map(unit, monkeypatch):
    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setattr(ds, "boundaries_pmtiles", lambda cm=None: S3 + "seg-boundaries.pmtiles")
    mixed = R.resolve(_view(layers=("dapi", "cells")), base=unit, ds=ds)
    assert [list(e["source"]) for e in mixed.message["layers"]] == [["key"], ["url"]]
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    r = R.resolve(_view(layers=("dapi", "cells")), base=unit, ds=ds)
    assert not r.ok and r.message is None and r.files == {}
    assert "CARTOAGENT_OFFLINE is set and this view reads its tiles from the network" in r.why
    assert R.resolve(_view(layers=("dapi",)), base=unit, ds=ds).ok                 # the local layer alone: a map


def test_offline_opening_the_dataset(unit, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    # a Catalog in a bucket that is not cached: no map, with the reason
    r = R.resolve(viewer.describe("s3://toy-bucket/coll/toy-single/catalog.yaml", bbox=BBOX, layers=("dapi",)), base=unit)
    assert not r.ok and r.why.startswith("no map: the Dataset could not be opened without the network (")
    assert "CARTOAGENT_OFFLINE is set" in r.why and r.why.endswith("the static image is shown.")
    # a mistyped local folder is a mistake offline as it is online
    with pytest.raises(UserFixableError, match="catalog not found"):
        R.resolve(viewer.describe("data/nosuch", bbox=BBOX, layers=("dapi",)), base=unit)
    monkeypatch.delenv("CARTOAGENT_OFFLINE")
    with pytest.raises(UserFixableError, match="catalog not found"):
        R.resolve(viewer.describe("data/nosuch", bbox=BBOX, layers=("dapi",)), base=unit)


def test_runbook_reaches_the_opening_of_the_dataset(unit, monkeypatch):
    from cartoagent import dataset
    real, seen = dataset.open_dataset, []

    def opener(spec, sample=None, runbook=None, **kw):
        seen.append((spec, sample, runbook))
        return real(str(unit / "data" / "single"))                  # as the Alias 'kidney' of that Runbook would

    monkeypatch.setattr(dataset, "open_dataset", opener)
    desc = viewer.describe("kidney", bbox=BBOX, scale=0.5, layers=("dapi",))
    assert R.resolve(desc, base=unit, runbook="my-runbook").ok
    assert R.availability(desc, base=unit, runbook="my-runbook") == (True, "")
    assert R.resolve(desc, base=unit).ok
    assert seen == [("kidney", None, "my-runbook"), ("kidney", None, "my-runbook"), ("kidney", None, None)]


def test_rigid_means_no_map(unit):
    desc = _view(layers=({"kind": "cells", "draw_extra": ["--rigid", "other/rigid.json"]},))
    r = R.resolve(desc, base=unit)
    assert not r.ok and "--rigid" in r.why and r.why.startswith("no map: ")


# ---------------------------------------------------------------- frame, camera, background, expansion

def test_frame_and_camera_are_the_draw_commands_own(unit):
    ds = open_dataset(str(unit / "data" / "single"))
    for orient, rotate in (("raw", None), ("rot90", None), ("yup", None), ("yup+rot270", None), ("raw", 30),
                           ("yup", 30)):
        desc = _view(bbox=[10.2, 5.1, 90.3, 44.9], scale=0.5, orient=orient, rotate_deg=rotate)
        msg = R.resolve(desc, base=unit, ds=ds).message
        frame = host.frames_for(ds, [], desc.frame["bbox"], 0.0, 0.5)[0][1]
        place = host.placement(frame, orient, rotate)
        o = host.orient(orient, rotate)
        assert msg["frame_lonlat"] == coords.frame_corners(frame.bounds)
        assert msg["box"] == list(place.size) and msg["um_per_px"] == 0.5
        assert msg["aspect"] == pytest.approx(place.size[0] / place.size[1])
        assert (msg["mirror"], msg["bearing"]) == coords.camera_rule(o.flip, o.angle)
        (west, south), (east, north) = msg["max_bounds"]
        for lon, lat in msg["frame_lonlat"]:
            assert west < lon < east and south < lat < north
        turned = [n for n in msg["notes"] if "turned by 30 degrees" in n]
        assert len(turned) == (1 if rotate else 0)
    assert R.resolve(_view(), base=unit, ds=ds).message["mirror"] is True          # raw: mirrored, not turned
    assert R.resolve(_view(), base=unit, ds=ds).message["bearing"] == 0


def test_frame_without_a_scale_is_the_draw_commands_own(unit):
    ds = open_dataset(str(unit / "data" / "single"))
    for orient in ("raw", "rot90"):
        desc = viewer.describe("data/single", bbox=BBOX, layers=("dapi",), orient=orient)
        assert desc.frame["scale"] is None
        msg = R.resolve(desc, base=unit, ds=ds).message
        frame = host.frames_for(ds, [], BBOX, 0.0, None)[0][1]              # the automatic µm per pixel
        assert msg["um_per_px"] == float(frame.scale) and msg["um_per_px"] > 0
        assert msg["box"] == list(host.placement(frame, orient).size)
        assert msg["frame_lonlat"] == coords.frame_corners(frame.bounds)


def test_frame_from_one_roi_file_and_pad(unit):
    _rois(unit)
    ds = open_dataset(str(unit / "data" / "single"))
    desc = viewer.describe("data/single", roi=["rois/glom.geojson"], pad=5, scale=0.5, layers=("dapi",),
                       outlines=["rois/glom.geojson"])
    msg = R.resolve(desc, base=unit, ds=ds).message
    frame = host.frames_for(ds, [str(unit / "rois" / "glom.geojson")], None, 5.0, 0.5)[0][1]
    assert frame.bounds == (15.0, 5.0, 45.0, 35.0)
    assert msg["frame_lonlat"] == coords.frame_corners(frame.bounds) and msg["box"] == [60, 60]


def test_one_roi_file_with_several_shapes_and_no_bbox_is_refused(unit):
    _rois(unit)
    desc = viewer.describe("data/single", roi=["rois/sections.rois.geojson"], layers=("dapi",))
    with pytest.raises(UserFixableError, match="holds 2 shapes and there is no bbox"):
        R.resolve(desc, base=unit)
    with_bbox = viewer.describe("data/single", bbox=BBOX, roi=["rois/sections.rois.geojson"], layers=("dapi",))
    assert R.resolve(with_bbox, base=unit).ok                          # with a bbox the shapes are only outlined


def test_background_is_the_lowest_raster_s(unit, monkeypatch):
    assert R.resolve(_view(layers=("dapi",)), base=unit).message["background"] == "#000000"
    assert R.resolve(_view(layers=({"kind": "raster", "name": "dapi", "background": "white"}, "sge")),
                     base=unit).message["background"] == "#ffffff"
    ds = _remote(open_dataset(str(unit / "data" / "single")), monkeypatch)
    monkeypatch.setattr(ds, "basemap_names", lambda: ["hne", "dapi"])
    assert R.resolve(_view(layers=("hne", "dapi")), base=unit, ds=ds).message["background"] == "#ffffff"
    _rois(unit)
    only_outline = viewer.describe("data/single", bbox=BBOX, layers=[{"kind": "outline", "file": "rois/glom.geojson"}])
    assert R.resolve(only_outline, base=unit).message["background"] == "#000000"


def test_expansion_is_carried(unit, monkeypatch):
    ds = open_dataset(str(unit / "data" / "single"))
    assert R.resolve(_view(), base=unit, ds=ds).message["expansion"] == 1.0
    monkeypatch.setattr(type(ds), "expansion", property(lambda self: 4.0))
    assert R.resolve(_view(), base=unit, ds=ds).message["expansion"] == 4.0


def test_paths_are_read_from_the_current_folder_by_default(unit, monkeypatch):
    _rois(unit)
    monkeypatch.chdir(unit)
    r = R.resolve(_view(layers=("dapi",), outlines=["rois/glom.geojson"]).to_dict())      # a plain dictionary too
    assert r.ok and len(r.message["layers"]) == 2 and "Resolved(2 layer(s), 1 local file(s))" == repr(r)
