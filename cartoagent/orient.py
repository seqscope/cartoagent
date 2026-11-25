"""Image orientation of spatial maps: `--orient SPEC` and `--rotate-deg A`.

Raw images (`cartoagent draw`, punkst draw-*, `roi show`) have column 0 = xmin and row 0 = ymin, i.e. y
points down. An orientation is an optional vertical flip followed by a clockwise rotation, both
as seen on screen (y down):

    raw           as drawn (default)
    yup           vertical flip: y points up, the CartoScope view
    rot90|rot180|rot270     clockwise rotation (after the flip, if any)
    yup+rot90     CartoScope view rotated 90 deg clockwise = the transpose of the raw image
    transpose     alias of yup+rot90

These eight cover every flip/rotation of a rectangle (a horizontal mirror is yup+rot180). Write the
flip first ('rot90+yup' is rejected, so the order is never ambiguous). Multiples of 90 deg are exact
pixel permutations (no resampling).

`--rotate-deg A` adds an arbitrary clockwise angle after SPEC. When the total is a multiple of 90 it
is exact as above; otherwise the image is resampled by nearest neighbour, the frame is EXPANDED to
the bounding box of the rotated frame (no pixel of the frame is lost) and the corners are filled
black. Pixel size (µm/px) is unchanged by any orientation.

Coordinates: continuous pixel coordinates (u, v), pixel (c, r) covers [c, c+1) x [r, r+1) (its
centre is c+0.5, r+0.5). `Placement.um_to_px` is the 2x3 affine map from µm (x, y) to output
(u, v); `px_to_um` its inverse. Both are recorded in draw provenance and in each image's
`<png>.json` sidecar, so later tools can put µm coordinates on an oriented image.
"""

import json
import math
from pathlib import Path

import numpy as np

from cartoagent.errors import UserFixableError

FLIP_TOKENS = ("yup",)
ROT_TOKENS = {"rot0": 0, "rot90": 1, "rot180": 2, "rot270": 3}
SPEC_HELP = ("raw (default; y down, as drawn), yup (CartoScope view, y up), rot90|rot180|rot270 "
             "(clockwise, after any flip), e.g. yup+rot90 (= transpose)")


class Orient:
    """A flip (y) followed by a clockwise rotation. quarter: 0..3 quarter turns (exact);
    deg: the whole clockwise angle when it is not a multiple of 90 (then quarter is 0)."""

    def __init__(self, flip=False, quarter=0, deg=0.0, spec=None):
        total = (90.0 * int(quarter) + float(deg or 0.0)) % 360.0
        q = round(total / 90.0)
        if abs(total - 90.0 * q) < 1e-9:
            self.quarter, self.deg = q % 4, 0.0
        else:
            self.quarter, self.deg = 0, total
        self.flip = bool(flip)
        self.spec = spec
        self.smooth = 1        # --rotate-smooth N: N x N samples per output pixel under a free rotation

    # ------------------------------------------------------------ parsing

    @classmethod
    def parse(cls, spec="raw", rotate_deg=None):
        spec_s = "raw" if spec is None else str(spec).strip().lower()
        toks = [t.strip() for t in spec_s.replace(" ", "").split("+") if t.strip()] or ["raw"]
        flip, quarter = False, 0
        if toks == ["transpose"]:
            flip, quarter = True, 1
        else:
            seen_rot = False
            for i, t in enumerate(toks):
                if t == "raw":
                    if i != 0:
                        raise UserFixableError(f"--orient {spec!r}: 'raw' can only come first ({SPEC_HELP})")
                elif t in FLIP_TOKENS:
                    if i != 0 or flip:
                        raise UserFixableError(f"--orient {spec!r}: write the flip first, e.g. 'yup+rot90' "
                                               f"(the flip is applied before the rotation)")
                    flip = True
                elif t in ROT_TOKENS:
                    if seen_rot:
                        raise UserFixableError(f"--orient {spec!r}: one rotation only")
                    seen_rot, quarter = True, ROT_TOKENS[t]
                elif t == "transpose":
                    raise UserFixableError(f"--orient {spec!r}: 'transpose' (= yup+rot90) cannot be combined")
                else:
                    raise UserFixableError(f"--orient: unknown token {t!r} in {spec!r} ({SPEC_HELP})")
        deg = 0.0
        if rotate_deg not in (None, ""):
            try:
                deg = float(rotate_deg)
            except (TypeError, ValueError):
                raise UserFixableError(f"--rotate-deg must be a number, got {rotate_deg!r}") from None
            if not math.isfinite(deg):
                raise UserFixableError(f"--rotate-deg must be finite, got {rotate_deg!r}")
        return cls(flip, quarter, deg, spec=spec_s if rotate_deg in (None, "") else f"{spec_s} --rotate-deg {deg:g}")

    @classmethod
    def from_args(cls, args):
        o = cls.parse(getattr(args, "orient", None) or "raw", getattr(args, "rotate_deg", None))
        n = getattr(args, "rotate_smooth", None)
        if n is not None:
            if int(n) != n or not 1 <= n <= 8:
                raise UserFixableError(f"--rotate-smooth must be a whole number from 1 to 8, got {n!r}")
            o.smooth = int(n)
        return o

    @classmethod
    def from_meta(cls, meta):
        """Orient from a `Placement.describe()` dict (provenance / sidecar)."""
        if not meta:
            return cls()
        o = cls(meta.get("flip_y", False), 0, meta.get("rotate_cw_deg", 0.0), spec=meta.get("spec"))
        o.smooth = int(meta.get("rotate_smooth") or 1)
        return o

    # ------------------------------------------------------------ properties

    @property
    def angle(self):
        """Total clockwise rotation in degrees, [0, 360)."""
        return float(90 * self.quarter) if self.exact else self.deg

    @property
    def exact(self):
        return self.deg == 0.0

    @property
    def identity(self):
        return not self.flip and self.exact and self.quarter == 0

    @property
    def name(self):
        """Canonical spec: raw | yup | [yup+]rot90.. | [yup+]rot<deg> (arbitrary angle)."""
        parts = ["yup"] if self.flip else []
        if self.angle:
            parts.append(f"rot{self.angle:g}")
        return "+".join(parts) or "raw"

    def __repr__(self):
        return f"Orient({self.name})"

    def __eq__(self, other):
        return isinstance(other, Orient) and (self.flip, self.quarter, self.deg) == (other.flip, other.quarter,
                                                                                      other.deg)

    def linear(self):
        """2x2 matrix acting on raw pixel offsets (u right, v down): rotation @ flip."""
        if self.exact:
            c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[self.quarter]
        else:
            a = math.radians(self.deg)
            c, s = math.cos(a), math.sin(a)
        rot = np.array([[c, -s], [s, c]], dtype=float)      # clockwise on screen (y down)
        flip = np.diag([1.0, -1.0 if self.flip else 1.0])
        return rot @ flip

    def out_size(self, width, height):
        """(W', H') of the oriented image of a W x H raw image."""
        if self.exact:
            return (int(height), int(width)) if self.quarter % 2 else (int(width), int(height))
        L = np.abs(self.linear())
        w, h = L @ np.array([width, height], dtype=float)
        return int(math.ceil(w - 1e-6)), int(math.ceil(h - 1e-6))

    def px_matrix(self, width, height):
        """3x3 affine from raw continuous pixel coords (u, v) to output pixel coords."""
        L = self.linear()
        W2, H2 = self.out_size(width, height)
        t = np.array([W2 / 2.0, H2 / 2.0]) - L @ np.array([width / 2.0, height / 2.0])
        M = np.eye(3)
        M[:2, :2], M[:2, 2] = L, t
        if self.exact:
            M = np.rint(M)                                     # integers: an exact permutation
        return M

    # ------------------------------------------------------------ images

    def apply(self, arr, fill=None):
        """Oriented copy of an image array (H, W[, C]), row 0 = top. Exact for multiples of 90 deg;
        nearest neighbour otherwise, with `fill` outside the source (default black; opaque for RGBA)."""
        arr = np.asarray(arr)
        if self.exact:
            out = arr[::-1] if self.flip else arr
            return np.ascontiguousarray(np.rot90(out, k=-self.quarter, axes=(0, 1)))
        if self.smooth > 1 and arr.dtype == np.uint8 and arr.ndim == 3:
            return self.resample_smooth(arr, self.smooth, fill)
        return self.resample(arr, fill)

    def resample_smooth(self, arr, n, fill=None, rows=512):
        """Like `resample`, with n x n samples spread over each output pixel and averaged, so that the edge
        between two colours under a free rotation is a blend, not a staircase. For 8-bit colour images; done
        `rows` output rows at a time to keep the memory small."""
        arr = np.asarray(arr)
        H, W = arr.shape[:2]
        W2, H2 = self.out_size(W, H)
        inv = np.linalg.inv(self.px_matrix(W, H))
        if fill is None:
            fill = (0, 0, 0, 255) if arr.shape[2] == 4 else 0
        fill = np.broadcast_to(np.asarray(fill, dtype=np.float32), (arr.shape[2],))
        out = np.empty((H2, W2, arr.shape[2]), dtype=np.uint8)
        offs = (np.arange(n) + 0.5) / n
        for r0 in range(0, H2, rows):
            r1 = min(H2, r0 + rows)
            acc = np.zeros((r1 - r0, W2, arr.shape[2]), dtype=np.float32)
            for dy in offs:
                for dx in offs:
                    jj, ii = np.meshgrid(np.arange(r0, r1) + dy, np.arange(W2) + dx, indexing="ij")
                    u = inv[0, 0] * ii + inv[0, 1] * jj + inv[0, 2]
                    v = inv[1, 0] * ii + inv[1, 1] * jj + inv[1, 2]
                    c, r = np.floor(u + 1e-9).astype(int), np.floor(v + 1e-9).astype(int)
                    ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
                    part = np.empty(acc.shape, dtype=np.float32)
                    part[...] = fill
                    part[ok] = arr[r[ok], c[ok]]
                    acc += part
            out[r0:r1] = np.clip(np.rint(acc / (n * n)), 0, 255).astype(np.uint8)
        return out

    def resample(self, arr, fill=None):
        """Nearest-neighbour resampling of `arr` through px_matrix (any angle; exact for 90s too)."""
        arr = np.asarray(arr)
        H, W = arr.shape[:2]
        W2, H2 = self.out_size(W, H)
        inv = np.linalg.inv(self.px_matrix(W, H))
        jj, ii = np.meshgrid(np.arange(H2) + 0.5, np.arange(W2) + 0.5, indexing="ij")
        u = inv[0, 0] * ii + inv[0, 1] * jj + inv[0, 2]
        v = inv[1, 0] * ii + inv[1, 1] * jj + inv[1, 2]
        c, r = np.floor(u + 1e-9).astype(int), np.floor(v + 1e-9).astype(int)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        out = np.empty((H2, W2) + arr.shape[2:], dtype=arr.dtype)
        if fill is None:
            fill = (0, 0, 0, 255) if arr.ndim == 3 and arr.shape[2] == 4 else 0
        out[...] = fill
        out[ok] = arr[r[ok], c[ok]]
        return out

    def scatter(self, arr):
        """Oriented copy of a SPARSE point image (H, W, C): each drawn (non-black) source pixel is moved to the output
        pixel that contains its centre's image (forward mapping), instead of resampling. Under a free rotation,
        nearest-neighbour resampling drops some isolated pixels, doubles others and chews the edges of round dots;
        scattering keeps every drawn pixel once (two landing on one output pixel: the later one wins).
        Returns (out, inside): inside = output pixels whose centre maps into the source frame."""
        arr = np.asarray(arr)
        H, W = arr.shape[:2]
        W2, H2 = self.out_size(W, H)
        M = self.px_matrix(W, H)
        r, c = np.nonzero(arr[..., :3].any(axis=2))
        u = M[0, 0] * (c + 0.5) + M[0, 1] * (r + 0.5) + M[0, 2]
        v = M[1, 0] * (c + 0.5) + M[1, 1] * (r + 0.5) + M[1, 2]
        cu, rv = np.floor(u).astype(int), np.floor(v).astype(int)
        ok = (cu >= 0) & (cu < W2) & (rv >= 0) & (rv < H2)
        out = np.zeros((H2, W2) + arr.shape[2:], dtype=arr.dtype)
        if arr.shape[2] == 4:
            out[..., 3] = 255
        out[rv[ok], cu[ok]] = arr[r[ok], c[ok]]
        inside = self.resample(np.ones((H, W), np.uint8), fill=0).astype(bool)
        return out, inside

    def apply_png(self, path):
        """Orient a PNG in place. Returns its new size (W, H)."""
        from PIL import Image
        im = Image.open(path)
        if im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA" if "A" in im.mode or "transparency" in im.info else "RGB")
        out = Image.fromarray(self.apply(np.asarray(im)))
        out.save(path)
        return out.size

    def place(self, xmin, ymin, scale, width, height):
        return Placement(self, xmin, ymin, scale, width, height)


class Placement:
    """An Orient bound to a raw pixel grid: column 0 at x = xmin, row 0 at y = ymin, `scale` µm/px,
    raw size width x height. Maps µm to output pixels and orients images of that grid."""

    def __init__(self, orient, xmin, ymin, scale, width, height):
        self.orient = orient if isinstance(orient, Orient) else Orient.parse(orient)
        self.xmin, self.ymin, self.scale = float(xmin), float(ymin), float(scale)
        self.raw_size = (int(width), int(height))

    @classmethod
    def from_meta(cls, meta):
        """Placement from its describe() dict."""
        b = meta["bounds"]
        return cls(Orient.from_meta(meta), b[0], b[1], meta["um_per_px"], *meta["raw_size"])

    @property
    def size(self):
        return self.orient.out_size(*self.raw_size)

    @property
    def identity(self):
        return self.orient.identity

    def matrix(self):
        """3x3 affine µm (x, y, 1) -> output pixel (u, v, 1)."""
        s = self.scale
        um = np.array([[1 / s, 0, -self.xmin / s], [0, 1 / s, -self.ymin / s], [0, 0, 1]])
        return self.orient.px_matrix(*self.raw_size) @ um

    @property
    def um_to_px(self):
        return self.matrix()[:2].tolist()

    @property
    def px_to_um(self):
        return np.linalg.inv(self.matrix())[:2].tolist()

    def to_px(self, x, y):
        """µm -> continuous output pixel coordinates (as Frame.to_px for raw)."""
        M = self.matrix()
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        return M[0, 0] * x + M[0, 1] * y + M[0, 2], M[1, 0] * x + M[1, 1] * y + M[1, 2]

    def to_um(self, u, v):
        Mi = np.linalg.inv(self.matrix())
        u, v = np.asarray(u, dtype=float), np.asarray(v, dtype=float)
        return Mi[0, 0] * u + Mi[0, 1] * v + Mi[0, 2], Mi[1, 0] * u + Mi[1, 1] * v + Mi[1, 2]

    def display_matrix(self):
        """shapely affine_transform parameters [a, b, d, e, xoff, yoff]: µm -> output pixel * scale
        (µm-sized display units, origin at the image's top-left, x right, y down)."""
        M = self.matrix() * self.scale
        return [M[0, 0], M[0, 1], M[1, 0], M[1, 1], M[0, 2], M[1, 2]]

    def axes(self):
        """{'right': '+x'|'-x'|'+y'|'-y', 'down': ...}: which µm axis runs along the output's
        horizontal (left to right) and vertical (top to bottom); None for arbitrary angles."""
        if not self.orient.exact:
            return None
        Li = np.rint(np.linalg.inv(self.orient.linear())).astype(int)

        def name(col):
            i = int(np.argmax(np.abs(col)))
            return ("+" if col[i] > 0 else "-") + "xy"[i]
        return {"right": name(Li[:, 0]), "down": name(Li[:, 1])}

    def apply(self, arr, fill=None):
        return self.orient.apply(arr, fill)

    def apply_png(self, path):
        return self.orient.apply_png(path)

    def scatter_png(self, path):
        """Orient a sparse point PNG in place by forward mapping (Orient.scatter). Returns the `inside` mask."""
        from PIL import Image
        im = Image.open(path)
        im = im.convert("RGBA" if "A" in im.mode or "transparency" in im.info else "RGB")
        out, inside = self.orient.scatter(np.asarray(im))
        Image.fromarray(out).save(path)
        return inside

    def describe(self):
        W, H = self.raw_size
        r = lambda m: [[round(float(v), 9) for v in row] for row in m]   # noqa: E731
        return {"spec": self.orient.spec or self.orient.name, "name": self.orient.name,
                "flip_y": self.orient.flip, "rotate_cw_deg": self.orient.angle, "exact": self.orient.exact,
                "rotate_smooth": self.orient.smooth,
                "bounds": [self.xmin, self.ymin, self.xmin + W * self.scale, self.ymin + H * self.scale],
                "um_per_px": self.scale, "raw_size": [W, H], "size": list(self.size),
                "axes": self.axes(), "um_to_px": r(self.um_to_px), "px_to_um": r(self.px_to_um),
                "pixel_convention": "pixel (c, r) covers [c, c+1) x [r, r+1) in (u, v); row 0 at the top"}


def add_args(p):
    """--orient and --rotate-deg (shared by `cartoagent draw *`, `roi show`, `plot panel`)."""
    p.add_argument("--orient", default="raw", metavar="SPEC", help=f"image orientation: {SPEC_HELP}")
    p.add_argument("--rotate-deg", type=float, metavar="A",
                   help="extra clockwise rotation in degrees after --orient (multiples of 90 exact; other angles: "
                        "nearest neighbour, frame expanded to the rotated bounding box, corners black)")
    p.add_argument("--rotate-smooth", type=int, default=None, metavar="N",
                   help="with an angle that is not a multiple of 90: average N x N samples per pixel, so that the "
                        "edges between colours are blended and not stair-stepped (2 or 3 for a figure in print; "
                        "default 1 = nearest neighbour, every pixel keeps one label's exact colour). Not applied "
                        "to sparse molecule maps drawn with --fill-empty")
    return p


def write_sidecar(png, placement, extra=None):
    """<png>.json: um_per_px, bounds and the orientation (affine µm -> pixel) of an image."""
    d = {"image": Path(png).name, "um_per_px": placement.scale,
         "bounds": placement.describe()["bounds"], "size": list(placement.size),
         "orient": placement.describe()}
    d.update(extra or {})
    p = Path(f"{png}.json")
    p.write_text(json.dumps(d, indent=1) + "\n")
    return str(p)
