"""Coordinates of the map: Catalog µm <-> longitude / latitude, zoom <-> µm per pixel, and the camera that shows
a frame in a given orientation (ADR 0016: the map and the static image have the same framing).

Pure Python: this file imports nothing from cartoagent (the tests compare it with `cartoagent.raster` and
`cartoagent.orient`).

Catalog µm are Web-Mercator metres (EPSG:3857). A MapLibre screen pixel at zoom z covers 2*R / 2^z / 512 µm.

The camera rule (proved in JupyterLab before this file was written). An orientation of the draw commands is an
optional vertical flip (`yup`) followed by a clockwise turn by `angle` degrees. MapLibre shows y up and can turn
(its bearing) but cannot mirror, so:

    yup family (flip):       no mirror, bearing = -angle
    raw family (no flip):    the whole map element is mirrored top to bottom, bearing = +angle

The bearing is kept in (-180, 180]. The first view is set with centre + zoom + bearing in a box that has exactly
the pixel size of the static image; `fitBounds` is not used (it would change the scale a little at free angles).
"""

import math

R = 20037508.342789244          # half the width of the Web-Mercator world in metres (= cartoagent.raster.R)
TILE_PX = 512                   # MapLibre's zoom levels are defined for 512-pixel tiles


# ---------------------------------------------------------------- µm <-> lon/lat

def um_to_lonlat(x, y):
    """Catalog µm (x, y) -> (longitude, latitude) in degrees. The inverse of `cartoagent.raster.lonlat_to_um`."""
    lon = float(x) / R * 180.0
    lat = math.degrees(math.atan(math.sinh(float(y) * math.pi / R)))
    return lon, lat


def lonlat_to_um(lon, lat):
    """(longitude, latitude) in degrees -> Catalog µm (x, y)."""
    x = float(lon) * R / 180.0
    y = math.log(math.tan(math.pi / 4 + math.radians(float(lat)) / 2)) * R / math.pi
    return x, y


# ---------------------------------------------------------------- zoom <-> µm per pixel

def um_per_px(zoom, tile_px=TILE_PX):
    """µm covered by one screen pixel at a (fractional) MapLibre zoom."""
    return 2 * R / 2 ** float(zoom) / tile_px


def zoom_for(um_px, tile_px=TILE_PX):
    """The MapLibre zoom at which one screen pixel covers `um_px` µm."""
    um_px = float(um_px)
    if not um_px > 0:
        raise ValueError(f"µm per pixel must be above 0, got {um_px!r}")
    return math.log2(2 * R / tile_px / um_px)


# ---------------------------------------------------------------- orientation -> camera

def _bearing(deg):
    """An angle in degrees brought into (-180, 180]."""
    b = math.fmod(float(deg), 360.0)
    if b > 180.0:
        b -= 360.0
    elif b <= -180.0:
        b += 360.0
    return 0.0 if b == 0 else b          # never -0.0


def camera_rule(flip, angle):
    """(mirror, bearing) for an orientation: `flip` = the `yup` flip, `angle` = its clockwise turn in degrees."""
    if flip:
        return False, _bearing(-float(angle))
    return True, _bearing(float(angle))


def frame_corners(bounds):
    """The four corners of a frame (xmin, ymin, xmax, ymax in µm) as [lon, lat] pairs, in the order
    (xmin, ymax), (xmax, ymax), (xmax, ymin), (xmin, ymin): the order of the map message's `frame_lonlat`."""
    xmin, ymin, xmax, ymax = (float(v) for v in bounds)
    return [list(um_to_lonlat(x, y)) for x, y in ((xmin, ymax), (xmax, ymax), (xmax, ymin), (xmin, ymin))]


def camera(bounds, scale, flip=False, angle=0.0):
    """The first view of a frame: a dictionary with

        center_um   the middle of the frame in µm
        center      the same as [lon, lat]
        um_per_px   = `scale`, the µm per pixel of the static image
        zoom        the MapLibre zoom for that scale
        bearing     degrees, in (-180, 180]
        mirror      true when the map element is mirrored top to bottom

    `bounds` are the frame's own (snapped) bounds, as the draw command uses them. The map's box must have the
    pixel size of the static image (`Placement.size`); the middle of the frame is then the middle of the box, for
    every orientation."""
    xmin, ymin, xmax, ymax = (float(v) for v in bounds)
    cx, cy = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
    mirror, bearing = camera_rule(flip, angle)
    return {"center_um": [cx, cy], "center": list(um_to_lonlat(cx, cy)), "um_per_px": float(scale),
            "zoom": zoom_for(scale), "bearing": bearing, "mirror": mirror}


# ---------------------------------------------------------------- what the camera shows (used by the tests)

def screen_matrix(mirror, bearing):
    """2x2 matrix [[a, b], [c, d]] from a µm offset (dx, dy) to a screen offset in µm-sized units (right, down)
    for a map with this mirror and bearing. Divide by µm per pixel to get pixels."""
    t = math.radians(float(bearing))
    c, s = math.cos(t), math.sin(t)
    # y up, then the map content turned anticlockwise by the bearing (MapLibre: the bearing direction points up)
    m = [[c, -s], [-s, -c]]
    if mirror:
        m = [m[0], [-m[1][0], -m[1][1]]]
    return m


def um_to_screen(x, y, cam, size):
    """µm -> screen pixel (u right, v down) in a box of `size` = (width, height) pixels showing camera `cam`."""
    m = screen_matrix(cam["mirror"], cam["bearing"])
    dx, dy = float(x) - cam["center_um"][0], float(y) - cam["center_um"][1]
    s = cam["um_per_px"]
    return (size[0] / 2.0 + (m[0][0] * dx + m[0][1] * dy) / s,
            size[1] / 2.0 + (m[1][0] * dx + m[1][1] * dy) / s)


def screen_to_um(u, v, cam, size):
    """Screen pixel (u right, v down) -> µm; the inverse of `um_to_screen`."""
    m = screen_matrix(cam["mirror"], cam["bearing"])
    det = m[0][0] * m[1][1] - m[0][1] * m[1][0]          # +1 or -1
    du, dv = (float(u) - size[0] / 2.0) * cam["um_per_px"], (float(v) - size[1] / 2.0) * cam["um_per_px"]
    return (cam["center_um"][0] + (m[1][1] * du - m[0][1] * dv) / det,
            cam["center_um"][1] + (-m[1][0] * du + m[0][0] * dv) / det)


def axes(mirror, bearing):
    """{'right': '+x' | '-x' | '+y' | '-y', 'down': ...}: which µm axis runs left to right and top to bottom on
    the screen, as `Placement.axes()` reports it for the static image. None when the bearing is not a quarter
    turn."""
    if abs(float(bearing) / 90.0 - round(float(bearing) / 90.0)) > 1e-9:
        return None
    m = [[round(v) for v in row] for row in screen_matrix(mirror, bearing)]

    def name(row):
        i = 0 if row[0] else 1
        return ("+" if row[i] > 0 else "-") + "xy"[i]
    return {"right": name(m[0]), "down": name(m[1])}
