"""`cartoagent roi make|detect|show`, `cartoagent extract`, `cartoagent raster show|crop` through the CLI.

Offline tests use a synthetic local Catalog (two LDA models, a raster basemap and a model raster) whose genes_all
extracts are pre-placed in the extract cache, so punkst never runs; drawing and raster tile reads are replaced by
fakes where a tool would be needed. Network tests (marked) read the public bull2024 IgAN kidney Dataset and the
IgAN / non-diseased Multi-sample dataset on CartoStore over anonymous HTTPS, on small boxes.
"""

import json
import os

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import molecules as M, raster as rastmod, roi as roimod
from cartoagent.commands import raster as RC, roi as R
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv

from test_molecules import cache, online  # noqa: F401  (fixtures)

BULL = "xenium-human-kidney-igan-bull2024-20260516"
MULTI = "xenium-human-kidney-igan-healthy-multisample-20260717"


# ---------------------------------------------------------------- synthetic Catalog

def _molecules(seed=0, n=60000):
    """Uniform background (factor 0) with two target disks (factor 5) of radius 60 and 45 µm in 1000 x 600 µm."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, 1000, n), rng.uniform(0, 600, n)
    k = np.zeros(n, dtype=int)
    for cx, cy, r in ((250, 300, 60), (700, 250, 45)):
        k[np.hypot(x - cx, y - cy) < r] = 5
    return pd.DataFrame({"#x": np.round(x, 3), "y": np.round(y, 3), "gene": np.where(k == 5, "G5", "G0"),
                         "count": 1, "cell_id": "UNASSIGNED",
                         "t12-f3-pixel_K1": 0, "t12-f3-pixel_P1": 1.0, "t12-f3-pixel_K2": -1, "t12-f3-pixel_P2": 0.0,
                         "t12-f3-pixel_K3": -1, "t12-f3-pixel_P3": 0.0,
                         "t12-f6-pixel_K1": k, "t12-f6-pixel_P1": 0.9, "t12-f6-pixel_K2": 1, "t12-f6-pixel_P2": 0.1,
                         "t12-f6-pixel_K3": 2, "t12-f6-pixel_P3": 0.0})


def _place(ds, region, df, cache_dir):
    """Pre-place a genes_all extract of `region` in the cache (so no punkst export runs)."""
    d = cache_dir / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / region.key
    d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / "genes_all.tsv", sep="\t", index=False)
    (d / "genes_all.index").write_bytes(b"")
    return d


@pytest.fixture
def synth(tmp_path, cache):  # noqa: F811
    """Local Catalog 'synth' (0..1000 x 0..600 µm): models t12-f6 (target factor 5 = two disks) and t12-f3, a dapi
    basemap and a t12-f6 raster (empty stand-ins), a t12-f6 model matrix (gene G5 -> factor 5). The whole-Sample
    genes_all extract is cached."""
    from cartoagent.dataset import open_dataset
    d = tmp_path / "synth"
    d.mkdir()
    cat = {"id": "synth", "assets": {
        "sge": {"all": "genes_all.pmtiles"},
        "basemap": {"dapi": "dapi.pmtiles"},
        "factors": [
            {"id": "t12-f6", "decode_id": "t12-f6-pixel", "rgb": "t12-f6-rgb.tsv", "model": "t12-f6-model.tsv",
             "pmtiles": {"raster": "t12-f6-raster.pmtiles"}},
            {"id": "t12-f3", "decode_id": "t12-f3-pixel"}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    (d / "metainfo.yaml").write_text(yaml.safe_dump({"size": {"xmin": 0, "ymin": 0, "xmax": 1000, "ymax": 600}}))
    (d / "t12-f6-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n" + "".join(
        f"{k}\t{k}\t{r}\t{g}\t{b}\n" for k, (r, g, b) in enumerate(
            [(0.5, 0.5, 0.5), (0, 0, 1), (0, 1, 0), (1, 1, 0), (0, 1, 1), (1, 0, 0)])))
    (d / "t12-f6-model.tsv").write_text("gene\t0\t1\t2\t3\t4\t5\nG0\t50\t1\t1\t1\t1\t1\nG5\t1\t1\t1\t1\t1\t90\n")
    for f in ("genes_all.pmtiles", "dapi.pmtiles", "t12-f6-raster.pmtiles"):
        (d / f).write_bytes(b"")
    ds = open_dataset(str(d), model="t12-f6")
    (whole,) = M.regions()
    _place(ds, whole, _molecules(), cache)
    return d


@pytest.fixture
def fake_draw(monkeypatch):
    """punkst draw-pixel-factors and the raster resample replaced by fakes returning RGB arrays (row 0 = ymin):
    every pixel grey for a full map, red where x < the middle for a highlight."""
    calls = []

    def punkst(prefix, rs, bounds, scale, out_png, colors=None, channels=None):
        calls.append({"route": "punkst", "result_set": rs, "channels": channels, "prefix": str(prefix)})
        w, h = int((bounds[2] - bounds[0]) / scale) + 1, int((bounds[3] - bounds[1]) / scale) + 1
        img = np.full((h, w, 3), 128, dtype=np.uint8)
        if channels is not None:
            img[:] = 0
            img[:, : w // 2] = (255, 0, 0)
        return img

    def raster(ref, bounds, scale, out_png):
        calls.append({"route": "raster", "ref": str(ref)})
        w, h = int(round((bounds[2] - bounds[0]) / scale)), int(round((bounds[3] - bounds[1]) / scale))
        return np.full((h, w, 3), 90, dtype=np.uint8)

    monkeypatch.setattr(R, "_punkst_image", punkst)
    monkeypatch.setattr(R, "_raster_image", raster)
    return calls


@pytest.fixture
def ca(run_json):
    """run_json with every argument passed through str() (numbers, paths)."""
    return lambda *a: run_json(*map(str, a))


# ---------------------------------------------------------------- pure helpers

def test_parse_helpers():
    assert R.parse_factors("3, 5") == [3, 5] and R.parse_factors(None) == []
    with pytest.raises(UserFixableError):
        R.parse_factors("3,x")
    with pytest.raises(UserFixableError):
        R.parse_factors("6", n=6)
    poly = R.parse_polygon("0,0 10,0 10,10 0,10")
    assert poly.area == pytest.approx(100)
    for bad in ("0,0 1,1", "0,0 10,10 10,0 0,10", "0,0 1 2,2"):     # too few, bow-tie, bad vertex
        with pytest.raises(UserFixableError):
            R.parse_polygon(bad)
    assert R.auto_scale((0, 0, 8000, 2000)) == 2.0 and R.auto_scale((0, 0, 100, 100)) == 0.5
    hexes, tables = R.split_colors(["#ff0000,#00ff00"])
    assert hexes == "#ff0000,#00ff00" and tables == {}
    with pytest.raises(UserFixableError):
        R.split_colors(["#ff0000", "#00ff00"])


def test_split_colors_tables(tmp_path):
    a, b = tmp_path / "a.tsv", tmp_path / "b.tsv"
    a.write_text("K\thex\n1\t#ff0000\n2\t#00ff00\n")
    b.write_text("K\thex\n2\t#0000ff\n")
    _, tables = R.split_colors([f"t12_f6:{a}", f"t12_f6:{b}"])     # repeated layer: later rows win
    t = R.layer_override(tables, "t12-f6")
    assert dict(zip(t["K"], t["hex"])) == {1: "#ff0000", 2: "#0000ff"}
    assert R.layer_override(tables, "t12-f3") is None


# ---------------------------------------------------------------- roi make

def test_roi_make(ca, tmp_path):
    code, p = ca("roi", "make", "--circle", 100, 200, 50, "--name", "c1", "-o", str(tmp_path / "one"))
    assert code == 0, p.get("message")
    r = roimod.load_roi(tmp_path / "one.geojson")
    assert r.name == "c1" and r.tool_ok and abs(r.area - np.pi * 2500) / (np.pi * 2500) < 0.002
    assert p["result"]["rois"][0]["kind"] == "circle"
    assert (tmp_path / "one.rois.provenance.json").exists()

    code, p = ca("roi", "make", "--circle", 0, 0, 10, "--box", 0, 0, 5, 8, "--polygon", "20,0 30,0 25,10",
                       "--name", "t", "--color", "#FF0000", "-o", str(tmp_path / "three"))
    assert code == 0, p.get("message")
    assert [r["kind"] for r in p["result"]["rois"]] == ["circle", "rect", "polygon"]
    assert roimod.load_roi(tmp_path / "three.t_2.geojson").area == pytest.approx(40)
    assert roimod.load_roi(tmp_path / "three.t_3.geojson").area == pytest.approx(50)
    coll = roimod.load_rois(tmp_path / "three.rois.geojson")
    assert [c.name for c in coll] == ["t_1", "t_2", "t_3"] and coll[1].color == "#FF0000"

    assert ca("roi", "make", "-o", str(tmp_path / "none"))[0] == 4
    assert ca("roi", "make", "--polygon", "0,0 1,1", "-o", str(tmp_path / "bad"))[0] == 4
    assert ca("roi", "make", "--buffer", "5", "--circle", 0, 0, 1, "-o", str(tmp_path / "bad"))[0] == 4
    code, p = ca("roi")
    assert code == 2


def test_roi_make_copy_and_dry_run(ca, tmp_path):
    src = roimod.write_roi(tmp_path / "src.geojson", roimod.circle(0, 0, 20), "glom_7", "#123456", "cat-1",
                           kind="circle", score=0.9)
    code, p = ca("roi", "make", "--from", str(src), "--name", "glom_A", "--buffer", "5",
                       "-o", str(tmp_path / "copy"))
    assert code == 0, p.get("message")
    doc = json.loads((tmp_path / "copy.geojson").read_text())
    assert doc["title"] == "glom_A" and doc["color"] == "#123456" and doc["catalogId"] == "cat-1"
    props = doc["geometry"]["properties"]
    assert props["copied_from"].endswith(":glom_7") and props["buffer_um"] == 5 and props["score"] == 0.9
    assert roimod.load_roi(tmp_path / "copy.geojson").area == pytest.approx(np.pi * 25 ** 2, rel=0.01)
    assert ca("roi", "make", "--from", str(src), "--circle", 0, 0, 1, "-o", str(tmp_path / "x"))[0] == 4

    code, p = ca("--dry-run", "roi", "make", "--circle", 0, 0, 5, "-o", str(tmp_path / "dry"))
    assert code == 0 and p["result"]["dry_run"] and not (tmp_path / "dry.geojson").exists()


# ---------------------------------------------------------------- roi detect

def test_roi_detect_synthetic(ca, synth, tmp_path, fake_draw):
    out = tmp_path / "res" / "disk"
    code, p = ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "-k", "5", "--min-mass", "100",
                       "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["factors"] == [5] and r["n_molecules"] == 60000 and len(r["rois"]) == 2
    got = sorted((x["cx"], x["cy"], x["radius"]) for x in r["rois"])
    for (cx, cy, rad), (ex, ey, er) in zip(got, [(250, 300, 60), (700, 250, 45)]):
        assert abs(cx - ex) < 3 and abs(cy - ey) < 3 and abs(rad - er) < 6
    tab = read_tsv(f"{out}.rois.tsv")
    assert list(tab.roi_id) == ["roi_01", "roi_02"] and list(tab.columns[:4]) == ["roi_id", "kind", "cx", "cy"]
    doc = json.loads(open(f"{out}.roi_01.geojson").read())
    assert doc["catalogId"] == "synth" and doc["geometry"]["properties"]["factors"] == "5"
    assert [x.name for x in roimod.load_rois(f"{out}.rois.geojson")] == ["roi_01", "roi_02"]
    assert os.path.getsize(f"{out}.overview.png") > 1000
    prov = json.loads(open(f"{out}.rois.provenance.json").read())
    assert prov["params"]["min_frac"] == 0.5 and prov["params"]["factors"] == [5] and prov["inputs"]["map"] == "punkst"
    # the overview: punkst on the cached whole-Sample export, t12-f6 is the 2nd result set, factor 5 highlighted
    assert [c["route"] for c in fake_draw] == ["punkst", "punkst"]
    assert fake_draw[0]["result_set"] == 1 and fake_draw[1]["channels"][0] == ["5"]


def test_roi_detect_markers_bbox_and_blob(ca, synth, tmp_path, cache, fake_draw):  # noqa: F811
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f6")
    bbox = (100, 150, 400, 450)                                   # holds only the first disk's centre
    lb = R.load_bounds(ds, roimod.parse_bbox(",".join(map(str, bbox))), "blob", pad=5)
    assert lb == (0.0, 0.0, 605.0, 600.0)                          # bbox + 200 µm + pad margin, clipped to the Sample
    (reg,) = M.regions(None, lb)
    _place(ds, reg, _molecules(), cache)
    out = tmp_path / "blob"
    code, p = ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "-g", "G5,NOPE", "--shape", "blob",
                       "--bbox", ",".join(map(str, bbox)), "--pad", "5", "--min-mass", "100", "--no-overview",
                       "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["factors"] == [5] and len(r["rois"]) == 1 and r["rois"][0]["kind"] == "blob"
    assert abs(r["rois"][0]["cx"] - 250) < 5 and r["marker_pick"][0]["K"] == 5
    assert "NOPE" in " ".join(p["warnings"])
    picks = read_tsv(f"{out}.factors.tsv")
    assert picks.loc[picks.picked, "K"].tolist() == [5]
    assert not (tmp_path / "blob.overview.png").exists() and fake_draw == []


def test_roi_detect_target_genes_is_model_free(ca, synth, tmp_path, fake_draw):
    out = tmp_path / "genes"
    code, p = ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "--target", "genes", "-g", "G5,NOPE",
                 "--min-mass", "100", "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["genes"] == ["G5"] and r["factors"] == [] and len(r["rois"]) == 2
    assert "NOPE" in " ".join(p["warnings"])
    got = sorted((x["cx"], x["cy"]) for x in r["rois"])
    for (cx, cy), (ex, ey) in zip(got, [(250, 300), (700, 250)]):
        assert abs(cx - ex) < 3 and abs(cy - ey) < 3
    tab = read_tsv(f"{out}.rois.tsv")
    assert set(tab["genes"]) == {"G5"} and tab["factors"].isna().all()
    prov = json.loads(open(f"{out}.rois.provenance.json").read())
    assert prov["params"]["target"] == "genes" and prov["params"]["genes"] == ["G5"]
    assert prov["notes"]["missing_genes"] == ["NOPE"]
    assert not (tmp_path / "genes.factors.tsv").exists()          # no factor was picked
    assert [c["route"] for c in fake_draw] == ["raster"]           # the layer's own map, nothing highlighted
    props = json.loads(open(f"{out}.roi_01.geojson").read())["geometry"]["properties"]
    assert props["genes"] == "G5" and props["target"] == "genes" and "factors" not in props
    code, p = ca("roi", "make", "--from", f"{out}.roi_01.geojson", "--name", "g1", "-o", str(tmp_path / "g1"))
    assert code == 0, p.get("message")
    props = json.loads((tmp_path / "g1.geojson").read_text())["geometry"]["properties"]
    assert props["genes"] == "G5" and props["target"] == "genes"


def test_roi_detect_target_genes_is_independent_of_the_labels(ca, synth, tmp_path, cache):  # noqa: F811
    """Relabel every molecule as factor 0: factor detection finds nothing, gene detection still finds both disks."""
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f6")
    (whole,) = M.regions()
    df = _molecules()
    df["t12-f6-pixel_K1"] = 0
    _place(ds, whole, df, cache)
    args = ("roi", "detect", "-d", str(synth), "-m", "t12-f6", "--min-mass", "100", "--no-overview")
    assert len(ca(*args, "-k", "5", "-o", str(tmp_path / "f"))[1]["result"]["rois"]) == 0
    assert len(ca(*args, "--target", "genes", "-g", "G5", "-o", str(tmp_path / "g"))[1]["result"]["rois"]) == 2


def test_roi_detect_target_genes_errors(ca, synth, tmp_path):
    base = ("roi", "detect", "-d", str(synth), "-m", "t12-f6", "--target", "genes", "-o", str(tmp_path / "x"))
    assert ca(*base)[0] == 4                                         # no --marker-genes
    assert ca(*base, "-g", "G5", "-k", "5")[0] == 4                  # --factors makes it not model-free
    code, p = ca(*base, "-g", "NOPE")
    assert code == 4 and "none of --marker-genes" in p["message"]


def test_roi_detect_errors(ca, synth, tmp_path):
    code, p = ca("roi", "detect", "-d", str(synth), "-k", "5", "-o", str(tmp_path / "x"))
    assert code == 3 and p["choices"] == ["t12-f6", "t12-f3"]           # several models: ask
    assert ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "-o", str(tmp_path / "x"))[0] == 4
    assert ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "-k", "6", "-o", str(tmp_path / "x"))[0] == 4
    code, p = ca("roi", "detect", "-d", str(synth), "-m", "t12-f6", "-k", "5", "--bbox", "2000,0,3000,10",
                       "-o", str(tmp_path / "x"))
    assert code == 4 and "does not overlap" in p["message"]


def test_roi_detect_dry_run(ca, synth, tmp_path):
    code, p = ca("--dry-run", "roi", "detect", "-d", str(synth), "-m", "t12-f6", "-k", "5",
                       "--bbox", "10,10,20,20", "-o", str(tmp_path / "dry"))
    assert code == 0, p.get("message")
    cmds = p["result"]["commands"]
    assert len(cmds) == 1 and "export-pmtiles" in cmds[0] and "--extract-region-geojson" in cmds[0]
    assert not (tmp_path / "dry.rois.tsv").exists()


# ---------------------------------------------------------------- roi show

def test_map_route(synth):
    from cartoagent import layers as laymod
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f6")
    ly, ly3 = laymod.resolve(ds, "t12-f6"), laymod.resolve(ds, "t12-f3")
    assert R.map_route(ds, ly)[0] == "raster"
    assert R.map_route(ds, ly, highlight=True) == ("punkst", None)
    assert R.map_route(ds, ly, "punkst") == ("punkst", None)
    assert R.map_route(ds, ly3) == ("punkst", None)                 # no raster for t12-f3
    with pytest.raises(UserFixableError):
        R.map_route(ds, ly, "raster", highlight=True)
    with pytest.raises(UserFixableError):
        R.map_route(ds, ly3, "raster")


def test_roi_show(ca, synth, tmp_path, cache, fake_draw):  # noqa: F811
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f6")
    (zoomed,) = M.regions(None, (140.0, 155.0, 795.0, 410.0))       # the --zoom box below: punkst draws its export
    _place(ds, zoomed, _molecules(), cache)
    roimod.write_roi(tmp_path / "a.geojson", roimod.circle(250, 300, 60), "disk_a")
    roimod.write_roi(tmp_path / "b.geojson", roimod.circle(700, 250, 45), "disk_b")
    rois = ["-r", str(tmp_path / "a.geojson"), "-r", str(tmp_path / "b.geojson")]
    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", *rois, "-o", str(tmp_path / "whole"))
    assert code == 0, p.get("message")
    assert p["result"]["params"]["map"] == "raster" and p["result"]["rois"] == ["disk_a", "disk_b"]
    assert fake_draw[-1]["route"] == "raster" and fake_draw[-1]["ref"].endswith("t12-f6-raster.pmtiles")
    assert os.path.getsize(tmp_path / "whole.overview.png") > 1000

    tsv = tmp_path / "c.tsv"
    tsv.write_text("K\thex\n5\t#00e5ff\n")
    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", *rois, "--zoom", "-k", "5",
                       "--colors", f"t12-f6:{tsv}", "--orient", "yup", "--title", "", "-o", str(tmp_path / "zoom"))
    assert code == 0, p.get("message")
    par = p["result"]["params"]
    assert par["map"] == "punkst" and par["factors"] == [5] and par["title"] == "" and par["orient"] == "yup"
    assert par["bounds"] == [140.0, 155.0, 795.0, 410.0]               # ROI bbox + 50 µm, clipped to the Sample
    assert fake_draw[-1]["channels"] == (["5"], ["#00e5ff"])           # the recoloured highlight
    from PIL import Image
    px = np.asarray(Image.open(tmp_path / "zoom.overview.png").convert("RGB")).reshape(-1, 3)
    assert ((px == (255, 0, 0)).all(1)).sum() > 500 and ((px == (0x40, 0x40, 0x40)).all(1)).sum() > 500
    prov = json.loads((tmp_path / "zoom.overview.provenance.json").read_text())
    assert prov["notes"]["orient"]["name"] == "yup" and prov["notes"]["orient"]["flip_y"]

    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", "--zoom", "-o", str(tmp_path / "x"))
    assert code == 4 and "--zoom needs" in p["message"]
    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", *rois, "--colors", f"t12-f3:{tsv}",
                       "-o", str(tmp_path / "x"))
    assert code == 4 and "t12-f3" in p["message"]
    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", "-k", "5", "--map", "raster",
                       "-o", str(tmp_path / "x"))
    assert code == 4
    code, p = ca("roi", "show", "-d", str(synth), "-m", "t12-f6", "-k", "1,5", "--colors", "#ffffff",
                       "-o", str(tmp_path / "x"))
    assert code == 4 and "one colour per -k factor" in p["message"]


def test_place_labels_avoid_overlap(tmp_path):
    """Two touching ROIs: their names do not overlap each other."""
    rois = [roimod.Roi("left_roi", roimod.circle(100, 100, 30)), roimod.Roi("right_roi", roimod.circle(150, 100, 30))]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(4, 4), dpi=100)
    ax.set_xlim(0, 300)
    ax.set_ylim(300, 0)
    R.place_labels(fig, ax, rois, 2.0, [])
    boxes = [t.get_window_extent(fig.canvas.get_renderer()) for t in ax.texts]
    plt.close(fig)
    assert len(boxes) == 2 and not boxes[0].overlaps(boxes[1])


# ---------------------------------------------------------------- extract

def test_extract_synthetic(ca, synth, tmp_path, cache, monkeypatch):  # noqa: F811
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f6")
    roimod.write_roi(tmp_path / "glom.geojson", roimod.circle(250, 300, 60), "glom")
    (reg,) = M.regions([tmp_path / "glom.geojson"])
    df = _molecules()
    inside = roimod.contains_xy(reg.roi, df["#x"], df["y"])
    _place(ds, reg, df[inside], cache)
    crops = []

    def fake_crop(ref, bounds, out_png, zoom=None, background=None):
        crops.append((str(ref), tuple(bounds), zoom, background))
        return {"path": str(out_png), "zoom": 20, "um_per_px": 0.2, "size": [10, 10], "bounds": list(bounds),
                "tiles": 1, "missing_tiles": 0}

    monkeypatch.setattr(rastmod, "raster_crop", fake_crop)
    monkeypatch.setattr(rastmod, "describe", lambda ref: {"zooms": [{"zoom": 20, "um_per_px": 0.2}]})
    out = tmp_path / "ex" / "glom"
    code, p = ca("extract", "-d", str(synth), "-m", "t12-f6", "-r", str(tmp_path / "glom.geojson"),
                       "-l", "t12-f6,t12-f3", "-g", "G5", "--raster", "dapi", "--pad", "10", "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["layers"] == ["t12-f6", "t12-f3"] and r["regions"] == ["glom"] and r["molecules"]["glom"] == r["n_molecules"]
    mol = read_tsv(f"{out}.molecules.tsv")
    assert set(mol["gene"]) == {"G5"} and set(mol["roi"]) == {"glom"} and (mol["t12-f6_K1"] == 5).all()
    cov = {c["layer"]: c["coverage"] for c in r["coverage"]}
    assert cov == {"t12-f6": pytest.approx(1.0), "t12-f3": pytest.approx(1.0)}
    assert crops == [(str(synth / "dapi.pmtiles"), (180.0, 230.0, 320.0, 370.0), None, None)]
    assert r["rasters"][0]["raster"] == "dapi" and str(out) + ".dapi.png" in r["outputs"]
    prov = json.loads((tmp_path / "ex" / "glom.extract.provenance.json").read_text())
    assert prov["inputs"]["rois"][0]["hash"] == reg.key and prov["params"]["genes"] == ["G5"]

    code, p = ca("extract", "-d", str(synth), "-m", "t12-f6", "--no-molecules", "--raster", "hne",
                       "-o", str(out))
    assert code == 4 and "no raster 'hne'" in p["message"]
    code, p = ca("extract", "-d", str(synth), "-m", "t12-f6", "-l", "t12-f9", "-o", str(out))
    assert code == 4


def test_extract_dry_run(ca, synth, tmp_path):
    code, p = ca("--dry-run", "extract", "-d", str(synth), "-m", "t12-f6", "--bbox", "10,10,30,30",
                       "-o", str(tmp_path / "dry"))
    assert code == 0, p.get("message")
    assert any("export-pmtiles" in c and "genes_all.pmtiles" in c for c in p["result"]["commands"])
    assert not (tmp_path / "dry.molecules.tsv").exists()


# ---------------------------------------------------------------- raster

def test_raster_show_and_crop(ca, synth, tmp_path, monkeypatch):
    hdr = {"tile_type": "png", "minzoom": 10, "maxzoom": 12, "tile_px": 512, "bounds_um": [0, 0, 1000, 600],
           "header_source": "fake", "zooms": [{"zoom": z, "um_per_px": 0.1 * 2 ** (12 - z)} for z in (10, 11, 12)]}
    monkeypatch.setattr(rastmod, "describe", lambda ref: dict(hdr))
    code, p = ca("raster", "show", "-d", str(synth))
    assert code == 0, p.get("message")
    rows = {r["name"]: r for r in p["result"]["rasters"]}
    assert set(rows) == {"dapi", "t12-f6"} and rows["dapi"]["kind"] == "continuous" and rows["t12-f6"]["kind"] == "label"
    assert ca("raster", "show", "-d", str(synth), "--raster", "hne")[0] == 4

    monkeypatch.setattr(rastmod, "raster_crop", lambda ref, b, out, zoom=None, background=None: {
        "path": out, "zoom": zoom or 12, "um_per_px": 0.1, "size": [1, 1], "bounds": list(b), "tiles": 4,
        "missing_tiles": 1})
    roimod.write_roi(tmp_path / "a.geojson", roimod.circle(250, 300, 60), "a")
    roimod.write_roi(tmp_path / "b.geojson", roimod.circle(700, 250, 45), "b")
    code, p = ca("raster", "crop", "-d", str(synth), "--raster", "dapi,t12-f6", "-r", str(tmp_path / "a.geojson"),
                       "-r", str(tmp_path / "b.geojson"), "-o", str(tmp_path / "crop"))
    assert code == 0, p.get("message")
    assert [(c["roi"], c["raster"]) for c in p["result"]["crops"]] == [("a", "dapi"), ("b", "dapi"), ("a", "t12-f6"),
                                                                        ("b", "t12-f6")]
    assert p["result"]["outputs"][0] == f"{tmp_path / 'crop'}.a.dapi.png"
    assert (tmp_path / "crop.raster.provenance.json").exists()
    # the whole Sample at max zoom (60 Mpx) is refused above the limit, naming a zoom that fits
    monkeypatch.setattr(RC, "MAX_CROP_PX", 20e6)
    code, p = ca("raster", "crop", "-d", str(synth), "--raster", "dapi", "-o", str(tmp_path / "all"))
    assert code == 4 and "--zoom 11" in p["message"]
    assert ca("raster", "crop", "-d", str(synth), "--raster", "dapi", "--zoom", "10",
                    "-o", str(tmp_path / "all"))[0] == 0
    assert ca("raster", "crop", "-d", str(synth), "-o", str(tmp_path / "x"))[0] == 2   # --raster required


# ---------------------------------------------------------------- real data (network)

@pytest.mark.network
def test_extract_bull2024_box(ca, online, tmp_path):  # noqa: F811
    """Molecules with a decode and a cell layer, cells and a DAPI crop of a 100 x 100 µm box."""
    out = tmp_path / "box"
    code, p = ca("extract", "-d", BULL, "-m", "t12-f48", "--bbox", "900,4000,1000,4100",
                       "-l", "t12-f48,xeniumranger-cell", "--cells", "--raster", "dapi", "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["n_molecules"] > 1000
    cov = {c["layer"]: c["coverage"] for c in r["coverage"]}
    assert cov["t12-f48"] > 0.95 and 0.3 < cov["xeniumranger-cell"] <= 1.0
    assert r["cells"]["bbox"] > 10 and r["boundaries"]["bbox"] >= r["cells"]["bbox"]
    from PIL import Image
    im = Image.open(f"{out}.dapi.png")
    assert abs(im.size[0] - 670) < 5 and abs(im.size[1] - 670) < 5      # z19: 0.149 µm/px


@pytest.mark.network
def test_detect_and_show_bull2024(ca, online, tmp_path):  # noqa: F811
    """A glomerulus (factors 25/27 of t12-f48, picked from two marker genes) in a 400 x 350 µm box."""
    out = tmp_path / "glom"
    code, p = ca("roi", "detect", "-d", BULL, "-m", "t12-f48", "-g", "PTGDS,IL1RL1",
                       "--bbox", "1150,1350,1550,1700", "-o", str(out))
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["factors"] == [25, 27] and len(r["rois"]) == 1
    g = r["rois"][0]
    assert abs(g["cx"] - 1341) < 10 and abs(g["cy"] - 1526) < 10 and 70 < g["radius"] < 90 and g["score"] > 0.85
    assert json.loads(open(f"{out}.roi_01.geojson").read())["catalogId"] == BULL
    code, p = ca("roi", "show", "-d", BULL, "-m", "t12-f48", "-r", f"{out}.roi_01.geojson", "--zoom",
                       "-k", "25,27", "-o", str(tmp_path / "show"))
    assert code == 0 and p["result"]["params"]["map"] == "punkst"
    assert os.path.getsize(tmp_path / "show.overview.png") > 10000


@pytest.mark.network
def test_multisample_needs_sample(ca, online, tmp_path):  # noqa: F811
    code, p = ca("raster", "show", "-d", MULTI)
    assert code == 3 and p["choices"] == ["igan", "nondiseased"]
    code, p = ca("raster", "show", "-d", MULTI, "-s", "nondiseased", "--raster", "dapi")
    assert code == 0 and p["result"]["sample"] == "nondiseased" and p["result"]["rasters"][0]["maxzoom"] >= 17
