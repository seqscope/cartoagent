"""viewer/coords.py: µm <-> lon/lat, zoom <-> µm per pixel, and the camera rule against cartoagent.orient."""

import math

import numpy as np
import pytest

from cartoagent import raster
from cartoagent.viewer import coords, host

ORIENTS = ["raw", "rot90", "rot180", "rot270", "yup", "yup+rot90", "yup+rot180", "yup+rot270"]
FREE = [("raw", 30.0), ("yup", 30.0), ("rot90", -17.5), ("yup+rot180", 200.0)]


class _Sample:
    """Enough of a Dataset for frames_for when bbox or ROI and scale are given."""

    def bbox(self):
        return (0.0, 0.0, 4000.0, 9000.0)

    def molecule_density(self):
        return None


def test_same_constant_as_raster():
    assert coords.R == raster.R


@pytest.mark.parametrize("x,y", [(0.0, 0.0), (1835.01, 7951.81), (-250.5, 12.25), (123456.789, -98765.4321),
                                 (2.0e6, 3.5e6)])
def test_um_lonlat_round_trip(x, y):
    lon, lat = coords.um_to_lonlat(x, y)
    bx, by = coords.lonlat_to_um(lon, lat)
    assert abs(bx - x) < 1e-6 and abs(by - y) < 1e-6
    rx, ry = raster.lonlat_to_um(lon, lat)            # the function the draw commands use
    assert abs(rx - x) < 1e-6 and abs(ry - y) < 1e-6


def test_header_example():
    """The header corner of the kidney Dataset as the survey note prints it: lon 0.016485, lat 0.071432.

    What is tested to 0.01 µm: the conversion against the Web Mercator formula written out here, which gives
    1835.10, 7951.78 µm for that corner.

    NOT VERIFIED: the plan pairs this corner with 1835.01, 7951.81 µm "within 0.01 µm". Those numbers are the
    box of the Dataset's metainfo, a second source, and they are 0.09 and 0.03 µm away. Printing a degree with
    six decimals moves a point by at most 0.056 µm, so rounding does not explain the x difference; the header
    has to be read again at full precision (it stores degrees times 1e7) to say whether the note has a typing
    slip or the two boxes really differ. Until then the pair is only checked loosely (0.15 µm)."""
    lon, lat = 0.016485, 0.071432
    earth = 6378137.0                                                    # the Web Mercator radius, in metres
    want_x = earth * math.radians(lon)
    want_y = earth * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    x, y = coords.lonlat_to_um(lon, lat)
    assert abs(x - want_x) < 0.01 and abs(y - want_y) < 0.01
    assert abs(x - 1835.10) < 0.01 and abs(y - 7951.78) < 0.01
    back = coords.um_to_lonlat(x, y)
    assert abs(back[0] - lon) < 1e-9 and abs(back[1] - lat) < 1e-9
    assert abs(x - 1835.01) < 0.15 and abs(y - 7951.81) < 0.15           # the unverified pair of the plan


@pytest.mark.parametrize("zoom", [0, 5, 14, 18, 22])
def test_zoom_and_um_per_px(zoom):
    assert coords.um_per_px(zoom) == pytest.approx(raster.um_per_px(zoom, 512), rel=1e-12)
    assert coords.um_per_px(zoom, 256) == pytest.approx(raster.um_per_px(zoom, 256), rel=1e-12)
    assert coords.zoom_for(coords.um_per_px(zoom)) == pytest.approx(zoom, abs=1e-9)


def test_zoom_for_fractional_and_bad():
    z = coords.zoom_for(1.25)
    assert coords.um_per_px(z) == pytest.approx(1.25, rel=1e-12)
    assert z == pytest.approx(math.log2(2 * raster.R / 512 / 1.25))
    with pytest.raises(ValueError):
        coords.zoom_for(0)


def test_camera_rule_values():
    assert coords.camera_rule(False, 0) == (True, 0.0)
    assert coords.camera_rule(False, 90) == (True, 90.0)
    assert coords.camera_rule(False, 270) == (True, -90.0)
    assert coords.camera_rule(False, 180) == (True, 180.0)
    assert coords.camera_rule(True, 0) == (False, 0.0)
    assert coords.camera_rule(True, 90) == (False, -90.0)
    assert coords.camera_rule(True, 180) == (False, 180.0)
    assert coords.camera_rule(True, 270) == (False, 90.0)
    for flip in (False, True):
        for a in np.arange(0, 360, 7.5):
            _, b = coords.camera_rule(flip, a)
            assert -180 < b <= 180


def _frame(scale=1.25):
    return host.frames_for(_Sample(), bbox=[600, 3000, 1400, 3500], scale=scale)[0][1]


@pytest.mark.parametrize("spec", ORIENTS)
def test_camera_reproduces_placement_axes(spec):
    frame = _frame()
    place = host.placement(frame, spec)
    cam = coords.camera(frame.bounds, frame.scale, place.orient.flip, place.orient.angle)
    assert cam["mirror"] is (not place.orient.flip)
    assert coords.axes(cam["mirror"], cam["bearing"]) == place.axes()


@pytest.mark.parametrize("spec,deg", [(s, None) for s in ORIENTS] + FREE)
def test_camera_puts_every_point_where_the_static_image_has_it(spec, deg):
    """In a box of the static image's pixel size, the camera shows each µm point at the pixel the oriented
    static image has it (Placement.to_px), for the eight exact orientations and for free angles."""
    for scale in (1.0, 1.25):
        frame = _frame(scale)
        place = host.placement(frame, spec, deg)
        cam = coords.camera(frame.bounds, frame.scale, place.orient.flip, place.orient.angle)
        pts = [(frame.xmin, frame.ymin), (frame.xmax, frame.ymin), (frame.xmax, frame.ymax),
               (frame.xmin, frame.ymax), (777.7, 3141.5), (1399.0, 3001.0)]
        for x, y in pts:
            u, v = coords.um_to_screen(x, y, cam, place.size)
            pu, pv = place.to_px(x, y)
            # free angles: the static image is rounded up to whole pixels, so its middle can sit up to half a
            # pixel from the middle of the turned frame
            tol = 1e-6 if place.orient.exact else 0.5 + 1e-6
            assert abs(u - float(pu)) <= tol and abs(v - float(pv)) <= tol
            bx, by = coords.screen_to_um(u, v, cam, place.size)
            assert abs(bx - x) < 1e-6 and abs(by - y) < 1e-6


def test_free_angle_has_no_axes():
    assert coords.axes(True, 30.0) is None


def test_camera_fields():
    frame = _frame(1.25)
    cam = coords.camera(frame.bounds, frame.scale)
    assert cam["center_um"] == [(frame.xmin + frame.xmax) / 2, (frame.ymin + frame.ymax) / 2]
    assert cam["center"] == list(coords.um_to_lonlat(*cam["center_um"]))
    assert cam["um_per_px"] == 1.25 and cam["mirror"] is True and cam["bearing"] == 0.0
    assert coords.um_per_px(cam["zoom"]) == pytest.approx(1.25, rel=1e-12)


@pytest.mark.parametrize("kw", [dict(bbox=[601.3, 3000.2, 1399.9, 3500.4], scale=1.25),
                                dict(bbox=[600, 3000, 1400, 3500], pad=25.0, scale=0.5),
                                dict(bbox=[10, 20, 3000, 2000], scale=2.0)])
def test_frame_corners_equal_frames_for(kw):
    """The corners sent to the map are the corners of the frame the draw command uses (snapped to the scale
    grid, pad added), not the numbers typed."""
    frame = host.frames_for(_Sample(), **kw)[0][1]
    corners = coords.frame_corners(frame.bounds)
    want = [(frame.xmin, frame.ymax), (frame.xmax, frame.ymax), (frame.xmax, frame.ymin), (frame.xmin, frame.ymin)]
    assert len(corners) == 4
    for (lon, lat), (x, y) in zip(corners, want):
        rx, ry = raster.lonlat_to_um(lon, lat)
        assert abs(rx - x) < 1e-6 and abs(ry - y) < 1e-6
    assert frame.xmin % frame.scale == pytest.approx(0, abs=1e-9)


def test_frame_corners_of_an_roi_frame(tmp_path):
    import json
    roi = tmp_path / "f.geojson"
    roi.write_text(json.dumps({"type": "Feature", "properties": {"name": "F"}, "geometry": {
        "type": "Polygon", "coordinates": [[[610.2, 3010.1], [900.0, 3010.1], [900.0, 3400.7], [610.2, 3010.1]]]}}))
    frame = host.frames_for(_Sample(), roi=[str(roi)], pad=10.0, scale=1.0)[0][1]
    assert frame.bounds == (600.0, 3000.0, 910.0, 3411.0)
    lon, lat = coords.frame_corners(frame.bounds)[3]
    assert raster.lonlat_to_um(lon, lat) == pytest.approx((600.0, 3000.0), abs=1e-6)
