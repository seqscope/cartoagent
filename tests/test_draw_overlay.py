"""`cartoagent draw overlay` over cartoagent-lite's overlay (cartoagent/overlay.py; docs/adr/0022): on lite's toy
Catalog folder with lite's stand-in for punkst (lite/tests/regions_toy.py) and image and cell tiles written with
lite/tests/pmtiles_toy.py. The command writes lite's five files and a Record that names the layers and the chosen
values, the stacked picture is byte for byte the lite script's for the same stack, punkst runs through tools.run
(listed in the Record, and by a dry run), and lite's stops come out as cartoagent's exit codes. Hexagons and cells
filled by cluster are read with no punkst; --from draws a Bookmark settings file or Bookmark file with its Dataset
(or the same Dataset as -d), and the Record names the file and its sha256. Offline."""

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import cli, overlay as OV, tools
from cartoagent.errors import ToolFailure, UserFixableError
from test_dataset import env  # noqa: F401

LITE = Path(__file__).resolve().parents[1] / "lite"
sys.path.insert(0, str(LITE / "tests"))
import pmtiles_toy as tiles  # noqa: E402
import regions_toy as toy  # noqa: E402
sys.path.pop(0)

Z, TX, TY = 18, 131072, 131071       # the tile that covers x 0..152.9 µm, y 0..152.9 µm
BLUE = (15, 115, 230)
BOX = ["--bbox", "20", "20", "120", "120"]


def _png(a):
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, format="PNG")
    return buf.getvalue()


def _catalog(folder):
    """lite's toy Catalog with a stain (dapi), a solid picture (hne), cell boundaries and a gene table."""
    d = folder / "toy-regions"
    shutil.copytree(toy.TOY, d)
    text = (d / "catalog.yaml").read_text()
    for old, new in (("    all: genes_all.pmtiles\n", "    all: genes_all.pmtiles\n    counts: genes_bin_counts.json\n"),
                     ("      raster: toyR-pixel-raster.pmtiles\n",
                      "      raster: toyR-pixel-raster.pmtiles\n      boundaries: toy-boundaries.pmtiles\n"),
                     ("  basemap:\n", "  basemap:\n    dapi: dapi.pmtiles\n    hne: hne.pmtiles\n")):
        assert old in text, old
        text = text.replace(old, new)
    (d / "catalog.yaml").write_text(text)
    (d / "genes_all.pmtiles").write_bytes(b"PMTiles stand-in: the punkst stand-in reads FAKE_PUNKST_SOURCE")
    (d / "genes_bin_counts.json").write_text(json.dumps([{"gene": g, "bin": 1, "count": 10}
                                                         for g in ("G0a", "G0b", "G1a", "G1b", "G2a", "G3a", "GX")]))
    with open(d / "metainfo.yaml", "a") as fh:
        fh.write("N:\n  n_genes: 7\n  n_count: 30000.0\n")
    stain = np.zeros((256, 256, 4), np.uint8)
    stain[20:120, 20:120] = BLUE + (255,)
    tiles.write_archive(str(d / "dapi.pmtiles"), {(Z, TX, TY): _png(stain)}, tile_type=2, metadata={})
    solid = np.full((256, 256, 3), (230, 120, 180), np.uint8)
    tiles.write_archive(str(d / "hne.pmtiles"), {(Z, TX, TY): _png(solid)}, tile_type=2, metadata={})
    cells = tiles.vector_tile([{"name": "cells", "features": [
        {"id": i, "attrs": {"cell_id": f"c{i}", "topK": k},
         "rings": [[(u, v), (u + 600, v), (u + 600, v + 600), (u, v + 600)]]}
        for i, (u, v, k) in enumerate([(700, 1000, "1"), (1500, 1000, "1"), (700, 1800, "3")])]}])
    tiles.write_archive(str(d / "toy-boundaries.pmtiles"), {(Z, TX, TY): cells},
                        metadata={"vector_layers": [{"id": "cells", "fields": {"cell_id": "String", "topK": "String"}}]})
    # two hexagons (squares here): top factor 1 in the west, top factor 2 in the east, stored as two pieces
    hexes = tiles.vector_tile([{"name": "hex", "features": [
        {"id": i, "attrs": {"lon": 30.0 + i, "lat": 100.0, "topK": k, "topP": 0.9, str(k): 0.9},
         "rings": [[(u, 1000), (u + w, 1000), (u + w, 1600), (u, 1600)]]}
        for i, u, w, k in [(1, 700, 600, 1), (2, 1500, 300, 2), (2, 1800, 300, 2)]]}])
    tiles.write_archive(str(d / "toyR.pmtiles"), {(Z, TX, TY): hexes},
                        metadata={"vector_layers": [{"id": "hex", "fields": {k: "Number" for k in
                                                                              ("lon", "lat", "topK", "topP", "1", "2")}}]})
    return d


@pytest.fixture
def toycat(env, monkeypatch):  # noqa: F811
    cat = _catalog(env)
    mol = toy.write_molecules(str(env / "molecules.tsv"))
    punkst = toy.stand_in(str(env))
    log = env / "punkst.log"
    log.write_text("")
    monkeypatch.setenv("CARTOAGENT_PUNKST", punkst)
    monkeypatch.setenv("FAKE_PUNKST_SOURCE", mol)
    monkeypatch.setenv("FAKE_PUNKST_LOG", str(log))
    return {"cat": cat, "punkst": punkst, "mol": mol, "log": log, "tmp": env}


def _lite(toycat, out, name, *argv):
    """lite's script on the same Catalog folder; returns its stacked PNG."""
    r = subprocess.run([sys.executable, str(LITE / "cartoagent_lite" / "overlay.py"), "--catalog-dir",
                        str(toycat["cat"]), "--name", name, "--out-dir", str(out), "--work",
                        str(toycat["tmp"] / "lite-work"), "--punkst", toycat["punkst"], *argv],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out / f"{name}.overlay.png"


def _settings(toycat):
    """A Bookmark settings file beside its ROI file (a relative path), naming the toy Catalog folder."""
    d = toycat["tmp"] / "unit"
    d.mkdir(exist_ok=True)
    (d / "roi.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "patch", "color": "#00ff00"},
         "geometry": {"type": "Polygon", "coordinates": [[[40, 40], [100, 40], [100, 100], [40, 100], [40, 40]]]}}]}))
    s = d / "toy.bookmark.yaml"
    s.write_text(f"title: toy view\ndataset: {toycat['cat']}\nlayers:\n  - kind: background\n    id: dapi\n"
                 "  - kind: factor\n    id: toyR\n    mode: hex\n"
                 "rois:\n  - file: roi.geojson\n    color: \"#FF0000\"\n"
                 "view:\n  box: [20, 20, 120, 120]\n  canvas: [400, 400]\n  margin: 0\n")
    return s


def _draw(argv):
    return cli.invoke(["--json", "draw", "overlay", *argv])


def _files(prefix):
    return {k: Path(f"{prefix}.overlay.{k}") for k in ("png", "png.json", "figure.png", "legend.tsv", "caption.md",
                                                        "provenance.json")}


def test_files_record_and_the_same_picture_as_lite(toycat):
    out = toycat["tmp"] / "maps" / "df"
    code, res = _draw(["-d", str(toycat["cat"]), *BOX, "--layer", "dapi", "--layer", "factors:toyR,only=1+3",
                       "-o", str(out)])
    assert code == 0, res
    f = _files(out)
    assert all(p.exists() for p in f.values()), [k for k, p in f.items() if not p.exists()]
    side = json.loads(f["png.json"].read_text())
    assert side["kind"] == "overlay" and side["stack"] == ["dapi", "factors:toyR,only=1+3"] and side["um_per_px"] == 0.25
    rec = json.loads(f["provenance.json"].read_text())
    assert rec["inputs"]["layers"] == ["dapi", "factors:toyR,only=1+3"]
    assert rec["inputs"]["dataset"]["route"] == "pmtiles"
    stack = rec["notes"]["stacks"][0]
    assert stack["layers"][0]["form"] == "see-through stain" and stack["layers"][1]["only"] == [1, 3]
    assert stack["layers"][1]["factor_pixel_um"] == 0.5 and stack["auto"] is True
    cmds = rec["external_commands"]
    assert [c.split()[1] for c in cmds] == ["export-pmtiles", "draw-pixel-factors"], cmds
    assert cmds[0].startswith(toycat["punkst"] + " export-pmtiles --in " + str(toycat["cat"] / "genes_all.pmtiles"))
    assert "caption" not in Image.open(f["figure.png"]).info, "no caption text on the figure"
    assert "Layers, bottom to top:" in f["caption.md"].read_text(encoding="utf-8")
    assert res["result"]["provenance"] == str(f["provenance.json"]) and len(res["result"]["outputs"]) == 5
    # the lite script, same Dataset folder, box and layers: the same picture, byte for byte
    lite_out = toycat["tmp"] / "lite-out"
    r = subprocess.run([sys.executable, str(LITE / "cartoagent_lite" / "overlay.py"), "--dataset", toy.ADDR,
                        "--catalog-dir", str(toycat["cat"]), "--box", "20,20,120,120", "--layer", "dapi",
                        "--layer", "factors:toyR,only=1+3", "--name", "df", "--out-dir", str(lite_out), "--work",
                        str(toycat["tmp"] / "lite-work"), "--punkst", toycat["punkst"]],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for k in ("png", "figure.png", "legend.tsv"):
        assert (lite_out / f"df.overlay.{k}").read_bytes() == f[k].read_bytes(), k


def test_image_and_cells_run_no_punkst_and_regions_get_outlines(toycat, monkeypatch):
    roi = toycat["tmp"] / "patch.geojson"
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "patch", "color": "#00ff00"},
         "geometry": {"type": "Polygon", "coordinates": [[[40, 40], [100, 40], [100, 100], [40, 100], [40, 40]]]}}]}))
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(toycat["tmp"] / "no-such-punkst"))
    out = toycat["tmp"] / "maps" / "ic"
    code, res = _draw(["-d", str(toycat["cat"]), "-r", str(roi), "--pad", "20", "--layer", "dapi", "--layer", "cells",
                       "-o", str(out)])
    assert code == 0, res
    rec = json.loads(_files(out)["provenance.json"].read_text())
    assert rec["external_commands"] == [] and rec["inputs"]["dataset"]["route"] is None
    assert rec["inputs"]["rois"][0]["name"] == "patch"
    side = json.loads(_files(out)["png.json"].read_text())
    assert side["stack"] == ["dapi", "cells", "roi"] and side["bounds"] == [20.0, 20.0, 120.0, 120.0]
    a = np.asarray(Image.open(_files(out)["png"]))
    assert tuple(a[80, 200]) == (0, 255, 0), "the ROI outline on top: y = 40 is row 80"


def test_dry_run_lists_the_frame_and_writes_nothing(toycat):
    out = toycat["tmp"] / "maps" / "dry"
    code, res = cli.invoke(["--json", "--dry-run", "draw", "overlay", "-d", str(toycat["cat"]), *BOX,
                            "--layer", "dapi", "--layer", "genes:G1a", "-o", str(out)])
    assert code == 0 and res["result"]["dry_run"] is True, res
    assert res["result"]["frames"][0]["size"] == [400, 400]
    assert not (toycat["tmp"] / "maps").exists() or not any((toycat["tmp"] / "maps").iterdir())


@pytest.mark.parametrize("argv, code, words", [
    ([*BOX], 4, "give at least one --layer"),
    (["--layer", "dapi"], 4, "give the region to draw"),
    ([*BOX, "--layer", "nuclei"], 4, "This Dataset has no image 'nuclei'; its images are: dapi, hne, sge."),
    ([*BOX, "--layer", "cells", "--layer", "hne"], 4, "hne is a solid picture"),
    ([*BOX, "--layer", "dapi,shine=2"], 4, "'shine=2' is not a setting of the layer 'dapi'"),
    ([*BOX, "--layer", "factors:toyR,only=9"], 4, "Model toyR has no factor 9; its factors are 0 to 3."),
    ([*BOX, "--layer", "genes:G1a+G9"], 4, "Gene G9 is not on the panel of this Dataset"),
])
def test_stops_are_cartoagents(toycat, argv, code, words):
    out = toycat["tmp"] / "maps" / "x"
    got, res = _draw(["-d", str(toycat["cat"]), *argv, "-o", str(out)])
    assert got == code, res
    assert words in res["message"] and "\n" not in res["message"], res
    assert not list((toycat["tmp"] / "maps").glob("x.*")) if (toycat["tmp"] / "maps").exists() else True


def test_lite_errors_map_to_exit_codes():
    def raiser(e):
        def fn():
            raise e
        return OV._plain(fn)
    lt = OV._lt
    with pytest.raises(ToolFailure, match="could not be read"):
        raiser(lt.TilesError("x.pmtiles could not be read (timed out)."))()
    with pytest.raises(UserFixableError, match="No tile"):
        raiser(lt.TilesError("No tile of dapi.pmtiles covers this box."))()
    with pytest.raises(ToolFailure):
        raiser(OV._bf.FetchError("cannot read u", url="u"))()
    with pytest.raises(UserFixableError, match="A --layer is empty"):
        OV.parse_layer("")


def test_punkst_is_never_downloaded(toycat, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_PUNKST")
    monkeypatch.setattr(tools, "find_binary", lambda tool: None)
    out = toycat["tmp"] / "maps" / "np"
    code, res = _draw(["-d", str(toycat["cat"]), *BOX, "--layer", "factors:toyR", "-o", str(out)])
    assert code == 4 and "cannot find 'punkst'" in res["message"], res
    assert not (toycat["tmp"] / "work").exists()


def test_hexagons_and_cells_by_cluster_need_no_punkst_and_match_lite(toycat, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(toycat["tmp"] / "no-such-punkst"))
    out = toycat["tmp"] / "maps" / "hc"
    layers = ["dapi", "hexagons:toyR,only=1,edge=on", "cells,fill=cluster,only=3,outline=white"]
    code, res = _draw(["-d", str(toycat["cat"]), *BOX, *[a for x in layers for a in ("--layer", x)], "-o", str(out)])
    assert code == 0, res
    rec = json.loads(_files(out)["provenance.json"].read_text())
    assert rec["external_commands"] == [] and "bookmark" not in rec["inputs"]
    lay = rec["notes"]["stacks"][0]["layers"]
    assert lay[1]["hexagons"] == 2 and lay[1]["file"] == "toyR.pmtiles" and lay[2]["fill"] == "cluster", lay
    monkeypatch.setenv("CARTOAGENT_PUNKST", toycat["punkst"])
    png = _lite(toycat, toycat["tmp"] / "lite-hc", "hc", "--dataset", toy.ADDR, "--box", "20,20,120,120",
                *[a for x in layers for a in ("--layer", x)])
    assert png.read_bytes() == _files(out)["png"].read_bytes()


def test_from_a_settings_file_takes_its_dataset_layers_rois_and_view(toycat, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(toycat["tmp"] / "no-such-punkst"))
    s = _settings(toycat)
    out = toycat["tmp"] / "maps" / "s"
    code, res = _draw(["--from", str(s), "-o", str(out)])
    assert code == 0, res
    f = _files(out)
    side = json.loads(f["png.json"].read_text())
    assert side["stack"] == ["dapi,opacity=0.8", "hexagons:toyR,opacity=0.8", "roi"], side["stack"]
    assert side["orient"]["flip_y"] is True and side["bookmark"]["form"] == "Bookmark settings file"
    rec = json.loads(f["provenance.json"].read_text())
    bm = rec["inputs"]["bookmark"]
    assert bm["file"] == str(s.resolve()) and bm["sha256"] == tools.sha256_file(s) and bm["rois"] == ["patch"], bm
    assert rec["notes"]["bookmark"]["window_px"] == [400, 400] and res["result"]["bookmark"]["title"] == "toy view"
    assert "# toy view (the view of a Bookmark)" in f["caption.md"].read_text(encoding="utf-8")
    assert "patch\t#ff0000" in f["legend.tsv"].read_text().lower(), "the ROI file read beside the settings file"
    monkeypatch.setenv("CARTOAGENT_PUNKST", toycat["punkst"])
    png = _lite(toycat, toycat["tmp"] / "lite-s", "s", "--dataset", toy.ADDR, "--from", str(s))
    assert png.read_bytes() == f["png"].read_bytes()
    code, res = _draw(["--from", str(s), "--width", "200", "--height", "200", "--layer", "cells", "-o", str(out) + "w"])
    assert code == 0, res
    side = json.loads(Path(f"{out}w.overlay.png.json").read_text())
    assert side["stack"] == ["dapi,opacity=0.8", "hexagons:toyR,opacity=0.8", "roi", "cells"] and side["bookmark"]["window_px"] == [200, 200]


def test_from_a_bookmark_file_and_the_same_dataset_as_d(toycat, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(toycat["tmp"] / "no-such-punkst"))
    s = _settings(toycat)
    bf = OV._bf
    book = toycat["tmp"] / "unit" / "toy.bookmark.json"
    bf.write(str(s), str(book), fetcher=bf.folder_fetcher(str(toycat["cat"]), bf.parse_address(toy.ADDR).https_folder),
             dataset=toy.ADDR)
    bm = json.loads(book.read_text())
    bm["dataset"]["uri"], bm["dataset"]["yaml"] = str(toycat["cat"]), "catalog.yaml"     # the Catalog folder here
    book.write_text(json.dumps(bm))
    out = toycat["tmp"] / "maps" / "j"
    code, res = _draw(["--from", str(book), "--width", "400", "--height", "400", "-o", str(out)])
    assert code == 0, res
    rec = json.loads(_files(out)["provenance.json"].read_text())
    assert rec["inputs"]["bookmark"]["form"] == "Bookmark file"
    assert rec["inputs"]["bookmark"]["sha256"] == tools.sha256_file(book)
    code, res = _draw(["-d", str(toycat["cat"]), "--from", str(book), "-o", str(out) + "d"])
    assert code == 0, res
    other = toycat["tmp"] / "other"
    shutil.copytree(toycat["cat"], other)
    code, res = _draw(["-d", str(other), "--from", str(book), "-o", str(out) + "x"])
    assert code == 4 and "The Bookmark is of the Dataset" in res["message"] and "\n" not in res["message"], res
    assert not Path(f"{out}x.overlay.png").exists()
    code, res = _draw(["--from", str(toycat["tmp"] / "none.json"), "-o", str(out) + "n"])
    assert code == 4 and "was not found" in res["message"], res
    code, res = _draw(["-d", str(toycat["cat"]), *BOX, "--layer", "dapi", "--width", "400", "--height", "400", "-o", str(out) + "n"])
    assert code == 4 and "--width and --height go with --from" in res["message"], res
