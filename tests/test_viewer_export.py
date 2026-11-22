"""viewer/export.py: the map of a view description as one HTML page that opens from disk.

Toy Catalogs only (tests/helpers/catalogs.py); nothing is read from the network and no browser is started. A
Dataset in a public bucket is imitated by making the toy Dataset answer with s3:// references. The page is
opened in a browser by the opt-in test tests/test_viewer_browser_export.py.
"""
import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from shapely.geometry import box

from cartoagent import roi as roimod
from cartoagent import viewer
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError
from cartoagent.viewer import export, host, resolve as R
from helpers.catalogs import make_single

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "cartoagent" / "viewer" / "static"
BBOX = [10, 5, 90, 45]                      # inside the toy Sample (0..100 x 0..50 µm)
S3 = "s3://toy-bucket/coll/toy-single/"
BUCKET = "https://toy-bucket.s3.amazonaws.com"
CDNS = ("unpkg.com", "jsdelivr.net", "cdnjs.cloudflare.com", "esm.sh", "skypack.dev", "googleapis.com",
        "cloudflare.com", "maplibre.org/")


@pytest.fixture
def unit(tmp_path, monkeypatch):
    """A unit folder (the current folder) with a toy Catalog in data/single whose tile files are not empty."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    folder = make_single(tmp_path / "data" / "single")
    for name in ("dapi.pmtiles", "sge-dark.pmtiles", "seg-boundaries.pmtiles", "t12-f3-raster.pmtiles"):
        (folder / name).write_bytes(b"PMTiles" + name.encode())
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def remote(unit, monkeypatch):
    """The toy Dataset answers as a Catalog in a public bucket does. Returns the unit folder."""
    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setattr(ds, "raster_pmtiles", lambda name: S3 + f"{name}.pmtiles")
    monkeypatch.setattr(ds, "boundaries_pmtiles", lambda cm=None: S3 + "seg-boundaries.pmtiles")
    monkeypatch.setattr(host, "open_dataset", lambda spec, sample=None, runbook=None: ds)
    return unit


def _view(**kw):
    kw.setdefault("bbox", BBOX)
    kw.setdefault("scale", 0.5)
    kw.setdefault("layers", ("dapi", "cells"))
    return viewer.describe("data/single", **kw)


def _png(path, size=(160, 80)):
    from PIL import Image
    Image.new("RGB", size, (10, 40, 200)).save(path)
    return path


def _block(text, element_id):
    """The text inside the <script> element with this id."""
    m = re.search(rf'<script type="[^"]+" id="{element_id}">(.*?)</script>', text, re.S)
    assert m, f"the page has no element {element_id}"
    return m.group(1)


def _files(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


# ---------------------------------------------------------------- the page

def test_one_file_with_everything_inside(remote):
    before = _files(remote)
    out = viewer.to_html(_view(), "pages/map.html")
    assert out == Path("pages/map.html") and out.is_file()
    assert _files(remote) == sorted(before + ["pages/map.html"])            # one file, nothing beside it
    text = out.read_text(encoding="utf-8")
    assert text.startswith("<!doctype html>")
    # nothing is loaded from elsewhere
    assert not re.search(r"<script[^>]*\ssrc\s*=", text, re.I), "the page loads a script file"
    assert not re.search(r"<link\b", text, re.I) and "@import" not in text and "<iframe" not in text.lower()
    for name in CDNS:
        assert name not in text, f"the page names {name}"
    # no path of this machine
    for part in (str(remote), str(remote.resolve()), str(ROOT), str(Path.home()), "data/single", "file://"):
        assert part not in text, part
    # the fixed line of the description, and where the tiles are read from
    assert "map: dapi, cells; frame 10 5 90 45 µm; orientation raw" in text
    assert "It reads its tiles from toy-bucket.s3.amazonaws.com while this page is open." in text
    assert "Licences of the software inside this page" in text and "maplibre-gl" in text


def test_holds_the_bundle_of_the_stamp(remote):
    text = viewer.to_html(_view(), "map.html").read_text(encoding="utf-8")
    bundle = base64.b64decode(_block(text, "cartoagent-map-bundle"))
    stamp = json.loads((STATIC / "widget.build.json").read_text())
    assert hashlib.sha256(bundle).hexdigest() == stamp["bundle_sha256"]
    assert bundle == (STATIC / "widget.js").read_bytes()


def test_holds_the_map_message(remote):
    desc = _view()
    text = viewer.to_html(desc, "map.html").read_text(encoding="utf-8")
    message = json.loads(_block(text, "cartoagent-map-message"))
    assert message == json.loads(json.dumps(R.resolve(desc).message))
    assert [e["source"] for e in message["layers"]] == [{"url": f"{BUCKET}/coll/toy-single/dapi.pmtiles"},
                                                        {"url": f"{BUCKET}/coll/toy-single/seg-boundaries.pmtiles"}]


def test_only_the_tile_addresses_may_be_read(remote):
    """The page's own policy line: nothing by default, and requests only to the addresses of its tiles."""
    text = viewer.to_html(_view(), "map.html").read_text(encoding="utf-8")
    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', text)
    assert m
    policy = dict(part.strip().split(" ", 1) for part in m.group(1).replace("&#x27;", "'").split(";"))
    assert policy["default-src"] == "'none'"
    assert policy["connect-src"].split() == ["blob:", "data:", BUCKET]
    assert "http" not in policy["script-src"] and "http" not in policy["img-src"] and "http" not in policy["style-src"]
    assert "unsafe-eval" not in m.group(1)


def test_static_image_is_inside_the_page(remote):
    png = _png(remote / "fig.png")
    text = viewer.to_html(_view(), "map.html", image="fig.png").read_text(encoding="utf-8")
    m = re.search(r'<img id="cartoagent-static-image" [^>]*src="data:image/png;base64,([A-Za-z0-9+/=]+)"', text)
    assert m and base64.b64decode(m.group(1)) == png.read_bytes()
    # two layers make two static images (one per draw command): the one on the page is not the whole record
    assert len(_view().draw_commands("image")) == 2
    assert "Static image: one of the 2 that together are the record" in text
    assert "Static image (the record)" not in text
    one = viewer.to_html(_view(layers=("dapi",)), "one.html", image="fig.png").read_text(encoding="utf-8")
    assert len(_view(layers=("dapi",)).draw_commands("image")) == 1
    assert "Static image (the record)" in one and "one of the" not in one
    assert text.index("cartoagent-static-image") < text.index('id="cartoagent-map"')      # image left, map right
    assert "fig.png" not in text
    without = viewer.to_html(_view(), "bare.html").read_text(encoding="utf-8")
    assert "<img" not in without


def test_same_description_gives_the_same_bytes(remote):
    _png(remote / "fig.png")
    a = viewer.to_html(_view(), "a.html", image="fig.png", title="One view").read_bytes()
    b = viewer.to_html(_view(), "b.html", image="fig.png", title="One view").read_bytes()
    assert a == b
    assert not list(remote.glob("*.part"))


def test_title_and_names_cannot_break_the_page(remote):
    d = remote / "rois"
    roimod.write_roi(d / "odd.geojson", box(20, 10, 40, 30), "</script><script>alert(1)</script>", color="#D55E00",
                     catalog_id="")
    desc = _view(outlines=[("rois/odd.geojson", "odd <b>&</b> name")])
    text = viewer.to_html(desc, "map.html", title="A <i>title</i> & more").read_text(encoding="utf-8")
    assert "<title>A &lt;i&gt;title&lt;/i&gt; &amp; more</title>" in text
    assert "<i>title</i>" not in text and "alert(1)</script>" not in text
    assert text.count("<script") == 3 and text.count("</script>") == 3
    message = json.loads(_block(text, "cartoagent-map-message"))
    assert message["layers"][2]["label"] == "odd <b>&</b> name"
    assert message["layers"][2]["geojson"]["features"][0]["properties"]["name"] == "</script><script>alert(1)</script>"
    assert "<title>Interactive map</title>" in viewer.to_html(_view(), "plain.html").read_text(encoding="utf-8")


def test_a_plain_dictionary_is_taken_too(remote):
    out = viewer.to_html(_view().to_dict(), "map.html")
    assert "map: dapi, cells; frame 10 5 90 45 µm" in out.read_text(encoding="utf-8")


# ---------------------------------------------------------------- refused, with one line

def test_local_files_are_refused_with_the_line(unit):
    before = _files(unit)
    with pytest.raises(UserFixableError) as e:
        viewer.to_html(_view(), "map.html")
    line = str(e.value)
    assert line == ("no page: layer 'dapi' and layer 'cells' are read from a local file, and a page opened from "
                    "disk cannot read local files (only layers of a Dataset in a public bucket can be shown on "
                    "such a page); the static image is the record.")
    assert "\n" not in line and str(unit) not in line and ".pmtiles" not in line
    assert _files(unit) == before                                            # nothing was written


def test_one_local_layer_is_enough_to_refuse(unit, monkeypatch):
    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setattr(ds, "raster_pmtiles", lambda name: S3 + f"{name}.pmtiles")       # the cells stay local
    monkeypatch.setattr(host, "open_dataset", lambda spec, sample=None, runbook=None: ds)
    with pytest.raises(UserFixableError, match=r"^no page: layer 'cells' is read from a local file, and"):
        viewer.to_html(_view(), "map.html")
    assert not (unit / "map.html").exists()


def test_no_map_is_refused_with_its_line(remote, monkeypatch):
    """A description that has no map gives no page; the line is the one `show_map` would print. Here: the offline
    switch is set and the page would read its tiles from the network."""
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    with pytest.raises(UserFixableError) as e:
        viewer.to_html(_view(), "map.html")
    assert str(e.value) == ("no page: there is no map to put on it (no map: CARTOAGENT_OFFLINE is set and this "
                            "view reads its tiles from the network; the static image is shown.)")
    assert not (remote / "map.html").exists()


def test_image_that_is_missing_or_not_a_png_is_refused(remote):
    (remote / "fig.jpg").write_bytes(b"\xff\xd8\xff\xe0 not a png")
    with pytest.raises(UserFixableError, match="is not a PNG file"):
        viewer.to_html(_view(), "map.html", image="fig.jpg")
    with pytest.raises(UserFixableError, match="is not there"):
        viewer.to_html(_view(), "map.html", image="nothing.png")
    assert not (remote / "map.html").exists()


# ---------------------------------------------------------------- the optional extra is not needed

def test_page_is_written_without_anywidget(tmp_path):
    """`export.py` imports no anywidget: a page of a map message is written with anywidget made unimportable."""
    example = ROOT / "tests" / "data" / "viewer" / "message.example.json"
    out = tmp_path / "page.html"
    code = (
        "import json, sys\n"
        "sys.modules['anywidget'] = None\n"
        "from cartoagent.viewer import export\n"
        f"msg = json.loads(open({str(example)!r}).read())\n"
        f"open({str(out)!r}, 'w', encoding='utf-8').write(export.page_html(msg, 'map: example'))\n"
        "assert sys.modules['anywidget'] is None and 'ipywidgets' not in sys.modules\n"
        "print('ok')\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-2000:]
    text = out.read_text(encoding="utf-8")
    assert json.loads(_block(text, "cartoagent-map-message")) == json.loads(example.read_text())
    assert export.DEFAULT_TITLE in text
