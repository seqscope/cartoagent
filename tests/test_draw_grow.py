"""`draw factors --grow K,K:UM [--grow-min N] [--grow-order K,K]`: rare labels enlarged for visibility.

Offline, on the small synthetic Catalog of test_draw_mask_majority (its punkst export pre-placed in the cache; no
tool is run). The molecules (1 µm pixels, --scale 1): label 3 has one molecule in pixel (20, 10), which label 0
wins, and one in pixel (30, 15), which it wins; labels 1 and 2 share pixels (2, 3), (10, 5) and (12, 5), with 7
molecules of label 1 and 5 of label 2 in all.
"""

import json

import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import Polygon

from cartoagent import raster as RA
from cartoagent.commands import draw as D
from cartoagent.errors import UserFixableError
from test_draw_mask_majority import COLORS, MOLS, _args, cache, no_tools, px, rgb, synth  # noqa: F401 (fixtures)

GOLD = (255, 208, 0)
GREY = (64, 64, 64)


def _disk(c0, r0, radius, shape=(20, 40)):
    """Pixel (c0, r0) grown by `radius` pixels on every side: the pixels whose centre lies within radius + 1/2
    of its centre (a round disk 2 radius + 1 pixels across)."""
    rr, cc = np.mgrid[:shape[0], :shape[1]]
    return (cc - c0) ** 2 + (rr - r0) ** 2 <= (radius + 0.5) ** 2 + 1e-9


def _draw(run_json, d, out, *extra):
    code, res = run_json(*_args(d, "--pixel-mode", "majority", *extra, "-o", str(out)))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    return img, rgb(img["path"]), res["result"]


HIGHLIGHT = ("--channels", "3", "--colors", "#ffd000", "--others", "#404040")


# ---------------------------------------------------------------- pure parts

def test_grow_disks_is_a_disk_of_the_radius_whatever_the_edge():
    seed = np.zeros((20, 40), dtype=bool)
    seed[10, 20] = seed[0, 39] = True
    for radius in (0, 1, 2.5, 3, 7):
        got = RA.grow_disks(seed, radius)
        assert np.array_equal(got, _disk(20, 10, radius) | _disk(39, 0, radius))
    assert not RA.grow_disks(np.zeros((5, 5), dtype=bool), 3).any()
    one = np.zeros((20, 20), dtype=bool)
    one[10, 10] = True
    d3 = RA.grow_disks(one, 3)
    assert d3[10].sum() == d3[:, 10].sum() == 7                      # 3 pixels on every side: 7 across
    assert [int(d3[10 + i].sum()) for i in range(4)] == [7, 7, 5, 3]  # round, no spike on the axes


def test_majority_raster_counts_a_label_where_another_wins():
    x, y, k, p = (np.array(v) for v in zip(*MOLS))
    mr = RA.MajorityRaster(0, 0, 1, 40, 20)
    mr.add(x, y, k, p)
    lab, _ = mr.labels()
    n3 = mr.counts(3)
    assert lab[10, 20] == 0 and n3[10, 20] == 1 and n3[15, 30] == 1 and n3.sum() == 2
    assert mr.counts(1)[3, 2] == 3 and mr.counts(1).sum() == 7 and mr.counts(2).sum() == 5


def test_parse_grow_and_its_errors():
    assert D.parse_grow(["66,93:24", "5:8"]) == ({66: 24.0, 93: 24.0, 5: 8.0}, None)
    assert D.parse_grow(["1,2:3"], "2,1") == ({1: 3.0, 2: 3.0}, [2, 1])
    for specs, order, n in ((["3"], None, 1), (["3:x"], None, 1), (["3:-1"], None, 1), ([":3"], None, 1),
                            (["3:1", "3:2"], None, 1), (["1,2:3"], "1", 1), ([], "1", 1), (["3:1"], None, 0)):
        with pytest.raises(UserFixableError):
            D.parse_grow(specs, order, n)


# ---------------------------------------------------------------- the map

def test_one_molecule_in_a_pixel_another_label_wins_becomes_a_disk(synth, no_tools, tmp_path, run_json,
                                                                    monkeypatch):
    d, _ = synth
    _, base, _ = _draw(run_json, d, tmp_path / "base", *HIGHLIGHT)
    assert px(base, 20, 10) == GREY                                # label 0 wins the pixel: grey without --grow
    logged, info = [], D.log.info
    monkeypatch.setattr(D.log, "info", lambda msg, *a, **k: (logged.append(msg % a if a else msg), info(msg, *a)))
    img, a, res = _draw(run_json, d, tmp_path / "grow", *HIGHLIGHT, "--grow", "3:3")
    disk = _disk(20, 10, 3) | _disk(30, 15, 3)
    assert (a[disk] == GOLD).all()                                 # the label's colour, a disk of radius 3 px
    assert np.array_equal(a[~disk], base[~disk])                   # every other pixel as without --grow
    g = img["grow"]
    assert g["labels"][0]["K"] == 3 and g["labels"][0]["um"] == 3 and g["labels"][0]["radius_px"] == 3
    assert g["labels"][0]["n_seed_pixels"] == 2 and g["labels"][0]["n_pixels_painted"] == int(disk.sum())
    assert g["not_to_scale"] is True and "enlarged by 3 µm for visibility" in g["note"]
    assert "not to scale" in g["note"]
    # the Record, the sidecar (for `plot panel`), the legend, the printed line and the log say it
    prov = json.loads(open(res["provenance"]).read())
    assert prov["notes"]["images"][0]["grow"]["note"] == g["note"]
    assert prov["params"]["grow"] == ["3:3"] and prov["params"]["grow_min"] == 1
    side = json.loads(open(img["path"] + ".json").read())
    assert side["grow"]["not_to_scale"] is True and "not to scale" in side["grow"]["note"]
    assert side["grow"]["labels"] == [{"K": 3, "name": side["grow"]["labels"][0]["name"], "color": "#ffd000",
                                       "um": 3.0}]
    leg = pd.read_csv(res["legend"], sep="\t")
    assert leg.loc[leg["K"] == 3, "note"].iloc[0] == "enlarged by 3 µm for visibility; not to scale"
    assert any("not to scale" in m for m in logged)
    assert D.grow_note(g["labels"], short=True) == "label 3 enlarged by 3 µm for visibility: not to scale"


def test_the_radius_is_tissue_um(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    img, a, _ = _draw(run_json, d, tmp_path / "s2", "--channels", "3", "--colors", "#ffd000", "--others",
                      "#404040", "--scale", "2", "--grow", "3:4")
    assert img["grow"]["labels"][0]["radius_px"] == 2                 # 4 µm at 2 µm per pixel
    assert np.array_equal((a == GOLD).all(axis=2), _disk(10, 5, 2, (10, 20)) | _disk(15, 7, 2, (10, 20)))


def test_draw_order_rarest_last_or_as_given(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    img, a, _ = _draw(run_json, d, tmp_path / "o1", "--grow", "1,2:1")
    assert img["grow"]["draw_order"] == [1, 2]                     # 7 molecules of label 1, 5 of label 2: 2 on top
    assert px(a, 10, 5) == COLORS[2] and px(a, 11, 5) == COLORS[2] and px(a, 2, 3) == COLORS[2]
    img, b, _ = _draw(run_json, d, tmp_path / "o2", "--grow", "1,2:1", "--grow-order", "2,1")
    assert img["grow"]["draw_order"] == [2, 1] and img["grow"]["order"] == "as --grow-order"
    assert px(b, 10, 5) == COLORS[1] and px(b, 11, 5) == COLORS[1] and px(b, 2, 3) == COLORS[1]


def test_grow_min(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    _, base, _ = _draw(run_json, d, tmp_path / "b")
    img, a, _ = _draw(run_json, d, tmp_path / "m3", "--grow", "1:2", "--grow-min", "3")
    disk = _disk(2, 3, 2)                                          # only pixel (2, 3) holds 3 molecules of label 1
    assert (a[disk] == COLORS[1]).all() and np.array_equal(a[~disk], base[~disk])
    assert img["grow"]["labels"][0]["n_seed_pixels"] == 1 and img["grow"]["min_molecules"] == 3
    assert "at least 3 molecules" in img["grow"]["note"]
    _, c, _ = _draw(run_json, d, tmp_path / "m2", *HIGHLIGHT, "--grow", "3:2", "--grow-min", "2")
    _, hb, _ = _draw(run_json, d, tmp_path / "hb", *HIGHLIGHT)
    assert np.array_equal(c, hb)                                   # no pixel holds 2 molecules of label 3


def test_with_mask_roi_only_pixels_inside_seed_and_the_disk_is_cut(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    poly = Polygon([(16, 6), (25, 6), (25, 14), (16, 14)])
    m = tmp_path / "m.geojson"
    m.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "box"}, "geometry": shapely.geometry.mapping(poly)}]}))
    img, a, _ = _draw(run_json, d, tmp_path / "mk", *HIGHLIGHT, "--grow", "3:5", "--mask-roi", str(m),
                      "--bbox", "0", "0", "40", "20")
    rr, cc = np.mgrid[:20, :40]
    inside = shapely.contains_xy(poly, cc + 0.5, rr + 0.5)
    assert np.array_equal((a == GOLD).all(axis=2), _disk(20, 10, 5) & inside)   # (30, 15) is outside: no disk
    assert not a[~inside].any()
    assert img["grow"]["labels"][0]["n_seed_pixels"] == 1 and "mask-roi" in img["grow"]["seeds"]


def test_orientation_and_fill(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    _, raw, _ = _draw(run_json, d, tmp_path / "raw", *HIGHLIGHT, "--grow", "3:2")
    _, yup, _ = _draw(run_json, d, tmp_path / "yup", *HIGHLIGHT, "--grow", "3:2", "--orient", "yup")
    assert np.array_equal(yup, raw[::-1])
    img, f, _ = _draw(run_json, d, tmp_path / "fill", *HIGHLIGHT, "--grow", "3:2", "--fill-empty", "4")
    disk = _disk(20, 10, 2) | _disk(30, 15, 2)
    assert (f[disk] == GOLD).all()                                 # on top of the fill, never dimmed
    assert "after the display fill" in img["grow"]["applied"]
    assert not (f[~disk] == GOLD).all(axis=1).any()                # the fill spread no gold of the disks
    # a free rotation re-projects the map before the fill: the disks are drawn in the frame and rotated onto it,
    # still on top of the fill
    img, r, _ = _draw(run_json, d, tmp_path / "rot", *HIGHLIGHT, "--grow", "3:2", "--fill-empty", "2",
                      "--rotate-deg", "30")
    assert "after the display fill" in img["grow"]["applied"] and "rotated" in img["grow"]["applied"]
    assert 0.8 * disk.sum() <= (r == GOLD).all(axis=2).sum() <= 1.2 * disk.sum()


def test_plain_errors(synth, tmp_path, run_json):
    d, _ = synth
    code, res = run_json(*_args(d, "--grow", "3:3", "-o", str(tmp_path / "x")))          # blend: punkst draws
    assert code == 4 and "--pixel-mode majority" in res["message"]
    code, res = run_json(*_args(d, "--island-smooth", "1", "--grow", "3:3", "-o", str(tmp_path / "x")))
    assert code == 4 and "--pixel-mode majority" in res["message"]
    code, res = run_json(*_args(d, "--pixel-mode", "majority", *HIGHLIGHT, "--grow", "1:3", "-o",
                                str(tmp_path / "x")))
    assert code == 4 and "not in --channels" in res["message"]
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--grow", "3", "-o", str(tmp_path / "x")))
    assert code == 4 and "K,K:UM" in res["message"]
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--grow", "3:3", "--rigid", "r.json", "-o",
                                str(tmp_path / "x")))
    assert code == 4 and "--rigid" in res["message"]


# ---------------------------------------------------------------- found in review

def test_grow_disks_in_bands_is_exact_and_small_in_memory(monkeypatch):
    import tracemalloc

    from scipy import ndimage
    rng = np.random.default_rng(0)
    for band in (1, 50, 400):                                      # bands of a few rows, whatever the radius
        monkeypatch.setattr(RA, "GROW_BAND_PIXELS", band)
        for radius in (0.4, 1, 2.5, 7, 30):
            seed = rng.random((97, 131)) < 0.004
            want = ndimage.distance_transform_edt(~seed) <= radius + 0.5 + 1e-9
            assert np.array_equal(RA.grow_disks(seed, radius), want), (band, radius)
    monkeypatch.undo()
    # a map of 24 megapixels with seeds all over it: the whole-image distance transform takes about 30 bytes per
    # pixel (0.7 GB here); in bands the working memory stays near the result's own size
    seed = np.zeros((4000, 6000), dtype=bool)
    seed[rng.integers(0, 4000, 200), rng.integers(0, 6000, 200)] = True
    tracemalloc.start()
    out = RA.grow_disks(seed, 3)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert out.sum() >= 200 and peak < 250e6


def test_mask_roi_counts_what_is_painted_and_says_the_disk_ends_at_the_polygon(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    poly = Polygon([(16, 6), (25, 6), (25, 14), (16, 14)])
    m = tmp_path / "m.geojson"
    m.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "box"}, "geometry": shapely.geometry.mapping(poly)}]}))
    img, a, _ = _draw(run_json, d, tmp_path / "mk", *HIGHLIGHT, "--grow", "3:5", "--mask-roi", str(m))
    gold = int((a == GOLD).all(axis=2).sum())
    assert 0 < gold < int(_disk(20, 10, 5).sum())                  # cut at the polygon
    assert img["grow"]["labels"][0]["n_pixels_painted"] == gold    # the Record counts what the image shows
    assert "ends at the polygon" in img["grow"]["seeds"] and "inside the frame" in img["grow"]["frame"]


def test_a_label_without_a_molecule_in_the_frame_is_named_in_a_warning(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    img, a, res = _draw(run_json, d, tmp_path / "w", "--grow", "1,3:2", "--grow-min", "2")
    assert img["grow"]["labels"][0]["n_seed_pixels"] > 0           # label 1 has pixels with two molecules
    assert "label 3 has no pixel with at least 2 molecules" in img["grow"]["warning"]
    img, _, _ = _draw(run_json, d, tmp_path / "ok", "--grow", "1,3:2")
    assert "warning" not in img["grow"]


def test_groups_legend_names_the_enlarged_members(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    g = tmp_path / "groups.tsv"
    g.write_text("group\tcolor\nTissue\t#888888\nRare\t#ffcc00\n\nlayer\tlabel\tgroup\n"
                 "m4\t0\tTissue\nm4\t1\tTissue\nm4\t2\tRare\nm4\t3\tRare\n")
    img, a, res = _draw(run_json, d, tmp_path / "g", "--groups", str(g), "--grow", "3:2")
    assert (a[_disk(20, 10, 2) | _disk(30, 15, 2)] == (255, 204, 0)).all()     # in the group's colour
    leg = pd.read_csv(res["legend"], sep="\t").fillna("")
    assert leg.loc[leg["name"] == "Rare", "note"].iloc[0] == "label 3 enlarged by 2 µm for visibility; not to scale"
    assert leg.loc[leg["name"] == "Tissue", "note"].iloc[0] == ""
