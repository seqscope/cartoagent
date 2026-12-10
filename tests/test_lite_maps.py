"""The pixel grid, the overlays and the punkst argument lists of `draw factors | genes` are kept once, in
cartoagent-lite (`cartoagent_lite.maps`; docs/adr/0022-cartoagent-lite-is-the-base.md): `commands/draw.py` hands out
lite's functions under its own names, lite's errors come out as cartoagent's, the command text of a dry run is what
it was, lite's sidecar of an unturned image is byte for byte `orient.write_sidecar`'s, and cartoagent never
downloads punkst, also through a lite function. Offline."""

import logging
import os
import stat

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import MultiPolygon, Polygon

from cartoagent import lite, maps as mapsmod, orient as orientmod, roi as R, tools
from cartoagent.commands import draw as D
from cartoagent.errors import UserFixableError

lm = lite.load("maps")
lp = lite.load("punkst_run")


def _program(path, text):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


# ---------------------------------------------------------------- one copy

def test_draw_hands_out_lites_functions():
    assert issubclass(D.Frame, lm.Frame) and issubclass(D.Frame, mapsmod.Frame)
    for name in ("expansion_note", "scalebar_units", "scalebar_label_pt"):
        assert getattr(D, name) is getattr(lm, name), name
    assert D._legend is lm.legend_rows and D._font is lm._font
    for name in ("DEFAULT_SCALE", "MIN_MOL_PER_PX", "MAX_DENSITY_SCALE", "AUTO_SCALES", "MAX_PIXELS", "PT_MM",
                 "SCALEBAR_LABEL_DIV"):
        assert getattr(D, name) == getattr(lm, name), name
    fr = D.make_frame((0.2, 0.2, 10.1, 5.0), scale=2)
    assert type(fr) is D.Frame and fr.bounds == (0.0, 0.0, 12.0, 6.0) and fr.region().key
    assert type(D.box_frame((0, 0, 10, 10), scale=1)) is D.Frame
    assert D.make_frame((0, 0, 100, 100), whole=True).region().name == "all"


def test_lites_errors_and_notes_are_cartoagents(caplog):
    for fn, words in ((lambda: D.make_frame((0, 0, 0.4, 10), scale=0.5), "image would be 1x20 px; check "
                       "--bbox/--scale"),
                      (lambda: D.Frame(0, 0, 0.4, 10, 0.5), "check --bbox/--scale"),
                      (lambda: D.make_frame((0, 0, 10, 10), scale=-1), "--scale must be > 0"),
                      (lambda: D.auto_scale((0, 0, 1, 1), 0), "--scale must be > 0"),
                      (lambda: D.make_frame((5, 0, 5, 10)), "empty box"),
                      (lambda: D.scalebar_label_px((100, 100), 7, None), "needs both --scalebar-pt")):
        with pytest.raises(UserFixableError, match=words):
            fn()
    with caplog.at_level(logging.INFO, logger="cartoagent"):
        fr = D.box_frame((900.3, 4000.2, 1100.7, 4200.1), scale=2)
        D.make_frame((0, 0, 20000, 20000))
    assert fr.given == (900.3, 4000.2, 1100.7, 4200.1) and fr.describe()["bbox_snapped"] is True
    text = caplog.text
    assert "the box 900.3 4000.2 1100.7 4200.1 was widened to the --scale 2 grid" in text
    assert "frame 20000x20000 um: --scale 5 um/px (auto, <= 16 Mpx)" in text


# ---------------------------------------------------------------- the command text of a dry run

def test_dry_run_command_text_is_pinned(monkeypatch, tmp_path):
    monkeypatch.setenv("CARTOAGENT_PUNKST", "/opt/tools/punkst")
    fr = D.make_frame((865, 3965, 1135, 4230), scale=1)
    box = "--xmin 865.000000 --xmax 1135.000000 --ymin 3965.000000 --ymax 4230.000000 --scale 1"
    tools.configure(dry_run=True)
    try:
        tools.run(["punkst", *mapsmod.draw_factors_args(fr, tmp_path / "f.png", prefix="/c/genes_all", result_set=2,
                                                        in_color=tmp_path / "colors.tsv")])
        tools.run(["punkst", *mapsmod.draw_factors_args(fr, tmp_path / "f.png", prefix="/c/genes_all", result_set=2,
                                                        channels=([13, 5], ["#ff0000", "#00ff00"]), top_only=True,
                                                        island_smooth=2, fill_empty_islands=True, min_prob=0.3)])
        tools.run(["punkst", *mapsmod.draw_factors_args(fr, tmp_path / "f.png", prefix="/run/s.m_pixel", binary=True,
                                                        in_color="c.tsv")])
        tools.run(["punkst", *mapsmod.draw_factors_args(fr, tmp_path / "f.png", in_data=tmp_path / "x.kp.tsv",
                                                        in_color="c.tsv")])
        tools.run(["punkst", *mapsmod.draw_genes_args(fr, tmp_path / "g.png", "/c/genes_all.tsv",
                                                      "/c/genes_all.index", (0, 1, 2, 3), ["PTPRC", "CD3E"],
                                                      ["#E69F00", "#56B4E9"], threads=8, density_background=True,
                                                      background_max=0.25, density_quantile=0.99)])
        got = tools.commands_run()
    finally:
        tools.configure(dry_run=False)
    t = str(tmp_path)
    assert got == [
        f"/opt/tools/punkst draw-pixel-factors --in /c/genes_all --filter --result-set 2 --suppress-kp-warnings "
        f"--in-color {t}/colors.tsv {box} --out {t}/f.png",
        f"/opt/tools/punkst draw-pixel-factors --in /c/genes_all --filter --result-set 2 --suppress-kp-warnings "
        f"--channel-list 13 5 --color-list ff0000 00ff00 --top-only --island-smooth 2 --fill-empty-islands "
        f"--min-prob 0.3 {box} --out {t}/f.png",
        f"/opt/tools/punkst draw-pixel-factors --in /run/s.m_pixel --binary --filter --in-color c.tsv {box} "
        f"--out {t}/f.png",
        f"/opt/tools/punkst draw-pixel-factors --in-data {t}/x.kp.tsv --suppress-kp-warnings --in-color c.tsv {box} "
        f"--out {t}/f.png",
        f"/opt/tools/punkst draw-pixel-features --in-tsv /c/genes_all.tsv --in-index /c/genes_all.index --icol-x 0 "
        f"--icol-y 1 --icol-feature 2 --icol-val 3 --feature-list PTPRC CD3E --color-list E69F00 56B4E9 "
        f"--density-background --background-max 0.25 --density-adjust-quantile 0.99 {box} --threads 8 "
        f"--out {t}/g.png"]


# ---------------------------------------------------------------- sidecar and overlays

@pytest.mark.parametrize("box, scale", [((865, 3965, 1135, 4230), 1), ((0, 0, 100, 60), 0.5),
                                        ((-832, 3, 12288, 23811), 8), ((900.3, 4000.2, 1100.7, 4200.1), 2)])
def test_lite_sidecar_is_orients_sidecar_for_an_unturned_image(tmp_path, box, scale):
    fr = D.box_frame(box, scale=scale)
    extra = {"kind": "factors", "layer": "m", "pixel_mode": "blend", "scalebar": {"tissue_um": 100.0, "units": 100.0}}
    a, b = tmp_path / "a" / "x.png", tmp_path / "b" / "x.png"
    a.parent.mkdir()
    b.parent.mkdir()
    place = orientmod.Orient.parse("raw").place(fr.xmin, fr.ymin, fr.scale, fr.width, fr.height)
    orientmod.write_sidecar(a, place, extra)
    lm.write_sidecar(b, fr, extra)
    assert (a.parent / "x.png.json").read_bytes() == (b.parent / "x.png.json").read_bytes()


def test_outline_from_shapely_is_lites_outline_from_rings(tmp_path):
    fr = D.make_frame((0, 0, 100, 60), scale=0.5)
    geom = MultiPolygon([Polygon([(20, 10), (50, 12), (45, 50), (20, 40)]), Polygon([(60, 20), (90, 20), (75, 55)])])
    roi = R.Roi("r", geom, {"color": "#ffcc00"})
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    for p in (a, b):
        Image.new("RGB", fr.size, (10, 20, 30)).save(p)
    D.add_outline(a, [roi], fr, "roi", 3)
    lm.add_outline(b, [("#ffcc00", [np.asarray(p.exterior.coords) for p in geom.geoms])], fr, 3)
    assert a.read_bytes() == b.read_bytes()
    assert (np.asarray(Image.open(a)) == (255, 204, 0)).all(axis=2).sum() > 100
    D.add_scalebar(a, fr, 20, color="#00ff00")
    lm.add_scalebar(b, fr, 20, color=(0, 255, 0))
    assert a.read_bytes() == b.read_bytes()


# ---------------------------------------------------------------- punkst: never downloaded by cartoagent

def test_cartoagent_never_downloads_punkst(monkeypatch, tmp_path):
    assert lp.ALLOW_DOWNLOAD is False, "cartoagent/lite.py switches lite's download off when it loads punkst_run"
    assert lite.load("punkst_run").ALLOW_DOWNLOAD is False
    for name in ("CARTOAGENT_PUNKST", "CARTOAGENT_LITE_PUNKST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    asked = []

    def opener(req, timeout=None):
        asked.append(req.full_url)
        raise AssertionError("no request may be made")
    want = "cartoagent does not download punkst: run scripts/build-tools.sh punkst or set CARTOAGENT_PUNKST."
    with pytest.raises(lp.PunkstError) as e:
        lp.ensure(tmp_path / "work")
    assert str(e.value) == want
    with pytest.raises(lp.PunkstError) as e:
        lp.download(tmp_path / "work", tier="x86_64", glibc="2.35", opener=opener)
    assert str(e.value) == want and asked == [] and not (tmp_path / "work").exists()
    # cartoagent's own finder: the name, the checkout, PATH; never a lite working folder, never lite's old name
    bundled = lp.bundled(tmp_path / "work")
    bundled.parent.mkdir(parents=True)
    _program(bundled, "#!/bin/sh\nexit 0\n")
    monkeypatch.setattr(tools.paths, "home", lambda: None)
    monkeypatch.setenv("CARTOAGENT_LITE_PUNKST", str(bundled))
    assert tools.find_binary("punkst") is None
    with pytest.raises(UserFixableError, match="cannot find 'punkst': run scripts/build-tools.sh punkst or set "
                                               "CARTOAGENT_PUNKST"):
        tools.binary("punkst")
    monkeypatch.setenv("CARTOAGENT_PUNKST", "/opt/tools/punkst")
    assert tools.find_binary("punkst") == "/opt/tools/punkst"
    assert lp.ENV == "CARTOAGENT_PUNKST", "one name for both packages"


def test_the_download_is_off_whichever_lite_module_cartoagent_loads():
    """Lite functions import punkst_run late, inside the function; the switch must be off by then, also in a process
    that never asked `lite.load` for punkst_run itself."""
    import subprocess
    import sys
    code = ("import sys\nfrom cartoagent import lite\nlite.load('maps')\n"
            "from cartoagent_lite import punkst_run as pr\nprint(pr.ALLOW_DOWNLOAD)\n")
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


def test_doctor_names_the_subcommands_punkst_lacks(tmp_path, monkeypatch, run_json):
    old = _program(tmp_path / "punkst", "#!/bin/sh\ncase \"$1\" in export-pmtiles|de-chisq) exit 0;; esac\nexit 1\n")
    lacks = tools.punkst_lacks(old)
    assert "draw-pixel-factors" in lacks and "draw-pixel-features" in lacks and "export-pmtiles" not in lacks
    assert tools.punkst_lacks(str(tmp_path / "nothing")) == [], "no program: 'MISSING' says it, not this check"
    new = tmp_path / "new"
    new.mkdir()
    assert tools.punkst_lacks(_program(new / "punkst", "#!/bin/sh\nexit 0\n")) == []
    monkeypatch.setenv("CARTOAGENT_PUNKST", old)
    code, res = run_json("doctor", "--offline")
    assert code == 0, res.get("message")
    assert res["result"]["tools"]["punkst"]["lacks"] == lacks
    assert os.path.basename(res["result"]["tools"]["punkst"]["path"]) == "punkst"
