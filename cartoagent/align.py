"""Rigid alignment of two Samples (e.g. serial sections imaged on two platforms) from coarse images.

A `Rigid` maps the MOVING frame (x, y in µm) to the FIXED frame (x', y' in µm):

    (x', y') = scale * R(angle) @ F(mirror) @ (x, y) + (tx, ty)

F(mirror) = diag(1, -1) (y -> -y) when mirror is set, R(angle) = [[cos, -sin], [sin, cos]]. With y pointing
down (raw `cartoagent draw` images, punkst), R(angle) turns the image `angle` degrees CLOCKWISE on screen and F is
a vertical flip, exactly as `cartoagent draw --orient yup --rotate-deg angle` (cartoagent.orient: rotation after
the flip). So a moving-frame map drawn with `rigid_to_orient(rigid)` has its pixel axes parallel to the fixed
frame's µm axes: crop it at `um_to_px(rigid.invert(fixed point))` and it lines up with a raw fixed-frame map (no
warping: a rotation, an optional flip and a translation only; scale is only checked, never applied to images).

`search_rigid` finds (mirror, angle, tx, ty) maximising the cosine similarity of per-channel density images
(e.g. a tissue mask and a few abundant cell-type groups) over all translations at once (FFT cross-correlation),
for every mirror x angle. It is geometry and image matching only, not statistics.

Density images (`align search`, `search_pair`): the molecules (or hexagons) of each Sample are summed on a
pixel grid (per pixel: total count, labelled mass, and the mass of each label group of a groups file), then per
stage the sums are coarsened, gaussian-smoothed and turned into channels:

    tissue   1 where the smoothed total is >= tissue_frac x its 95th percentile over non-empty pixels, else 0
    <group>  smoothed group mass / smoothed labelled mass, inside the tissue mask (0 outside)

Fractions (not densities) make platforms with different capture efficiency comparable. Search: every
mirror x angle at the coarse pixel, then +-span degrees around the best angle in fine steps at the refine pixel,
then a scale check (0.95..1.05) at the refined angle (reported, never applied).
"""

import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

__all__ = ["Rigid", "rotate_stack", "xcorr_cosine", "search_rigid", "warp_to_fixed", "dice", "rigid_to_orient",
           "load_rigid", "moving_bounds", "parse_angles", "parse_sample_ref", "Sums", "search_pair"]

TISSUE = "tissue"
SCALES = tuple(np.round(np.arange(0.95, 1.0501, 0.01), 3))   # the scale check (never applied)
AWAY_DEG = 15.0          # runner-up angle: best of the same mirror at least this far from the best angle


# ---------------------------------------------------------------- the transform (ported verbatim)

class Rigid:
    def __init__(self, mirror=False, angle_deg=0.0, tx=0.0, ty=0.0, scale=1.0):
        self.mirror, self.angle_deg = bool(mirror), float(angle_deg) % 360.0
        self.tx, self.ty, self.scale = float(tx), float(ty), float(scale)

    def linear(self):
        a = math.radians(self.angle_deg)
        R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        return self.scale * R @ np.diag([1.0, -1.0 if self.mirror else 1.0])

    def matrix(self):
        M = np.eye(3)
        M[:2, :2], M[:2, 2] = self.linear(), (self.tx, self.ty)
        return M

    def apply(self, x, y):
        """moving µm -> fixed µm."""
        M = self.matrix()
        x, y = np.asarray(x, float), np.asarray(y, float)
        return M[0, 0] * x + M[0, 1] * y + M[0, 2], M[1, 0] * x + M[1, 1] * y + M[1, 2]

    def invert(self, x, y):
        """fixed µm -> moving µm."""
        Mi = np.linalg.inv(self.matrix())
        x, y = np.asarray(x, float), np.asarray(y, float)
        return Mi[0, 0] * x + Mi[0, 1] * y + Mi[0, 2], Mi[1, 0] * x + Mi[1, 1] * y + Mi[1, 2]

    def apply_geom(self, geom, inverse=False):
        """A shapely geometry mapped moving -> fixed (inverse: fixed -> moving)."""
        from shapely.affinity import affine_transform
        M = np.linalg.inv(self.matrix()) if inverse else self.matrix()
        return affine_transform(geom, [M[0, 0], M[0, 1], M[1, 0], M[1, 1], M[0, 2], M[1, 2]])

    def orient_args(self):
        """(spec, rotate_deg) for `cartoagent draw --orient SPEC --rotate-deg A`: the moving map in fixed axes."""
        return ("yup" if self.mirror else "raw"), self.angle_deg

    def to_dict(self):
        return {"mirror": self.mirror, "angle_deg": round(self.angle_deg, 4), "tx": round(self.tx, 3),
                "ty": round(self.ty, 3), "scale": self.scale,
                "matrix_moving_to_fixed": [[round(float(v), 9) for v in r] for r in self.matrix()[:2]]}

    @classmethod
    def from_dict(cls, d):
        return cls(str(d.get("mirror")).lower() in ("1", "true", "yes"), float(d["angle_deg"]),
                   float(d["tx"]), float(d["ty"]), float(d.get("scale", 1.0) or 1.0))

    def __repr__(self):
        return (f"Rigid(mirror={self.mirror}, angle={self.angle_deg:g}, t=({self.tx:.1f}, {self.ty:.1f}), "
                f"scale={self.scale:g})")

    def json(self):
        return json.dumps(self.to_dict())


def rotate_stack(stack, origin, um_per_px, mirror=False, angle_deg=0.0, scale=1.0, order=1):
    """Resample a (C, H, W) image stack (row 0 = ymin, column 0 = xmin, pixel `um_per_px`, frame origin
    `origin` = (xmin, ymin) in µm) through q = scale * R @ F @ (x, y) onto an axis-aligned grid of the same pixel
    size that holds the whole rotated frame. Returns (out, q_origin): q_origin = µm of out's top-left corner."""
    from scipy.ndimage import affine_transform
    stack = np.asarray(stack, dtype=float)
    C, H, W = stack.shape
    L = Rigid(mirror, angle_deg, 0, 0, scale).linear()
    x0, y0 = origin
    p = float(um_per_px)
    corners = np.array([[x0, y0], [x0 + W * p, y0], [x0, y0 + H * p], [x0 + W * p, y0 + H * p]]) @ L.T
    q0 = corners.min(axis=0)
    W2, H2 = (np.ceil((corners.max(axis=0) - q0) / p - 1e-6)).astype(int)
    # output pixel (r, c) centre q = q0 + p * (c + .5, r + .5); source µm = L^-1 q; source pixel = (µm - o)/p - .5
    Li = np.linalg.inv(L)
    # in (row, col) index space: src = A @ dst + b
    A = np.array([[Li[1, 1], Li[1, 0]], [Li[0, 1], Li[0, 0]]])
    qc = q0 + 0.5 * p                                   # µm of output pixel (0, 0) centre (x, y)
    src0 = Li @ qc                                     # its source µm
    b = np.array([(src0[1] - y0) / p - 0.5, (src0[0] - x0) / p - 0.5])
    A, b = np.round(A, 12), np.round(b, 9)              # float noise would push edge pixels just outside the frame
    out = np.stack([affine_transform(ch, A, offset=b, output_shape=(H2, W2), order=order, mode="constant",
                                     cval=0.0) for ch in stack])
    return out, (float(q0[0]), float(q0[1]))


def _fft_corr(a, b, shape):
    fa = np.fft.rfft2(a, shape)
    fb = np.fft.rfft2(b, shape)
    return np.fft.irfft2(fa * np.conj(fb), shape)


def xcorr_cosine(fixed, moving, weights=None):
    """Mean over channels of the cosine similarity sum(F[i+s] M[i]) / (|F| |M|) for every integer shift s
    (rows, cols) of `moving` inside `fixed`, both (C, H, W). Returns (score map, shape of the padded grid);
    entry [dr, dc] (wrapped) is the shift that places moving pixel (r, c) on fixed pixel (r + dr, c + dc)."""
    C = fixed.shape[0]
    w = np.ones(C) if weights is None else np.asarray(weights, float)
    w = w / w.sum()
    shape = (fixed.shape[1] + moving.shape[1], fixed.shape[2] + moving.shape[2])
    tot = np.zeros(shape)
    for c in range(C):
        nf, nm = np.linalg.norm(fixed[c]), np.linalg.norm(moving[c])
        if nf == 0 or nm == 0:
            continue
        tot += w[c] * _fft_corr(fixed[c], moving[c], shape) / (nf * nm)
    return tot, shape


def _peak(score, shape):
    i = int(np.argmax(score))
    r, c = np.unravel_index(i, score.shape)
    best = float(score[r, c])

    def sub(v_m, v_0, v_p):                          # parabolic sub-pixel offset
        d = v_m - 2 * v_0 + v_p
        return 0.0 if d == 0 else 0.5 * (v_m - v_p) / d
    H, W = score.shape
    dr = sub(score[(r - 1) % H, c], best, score[(r + 1) % H, c])
    dc = sub(score[r, (c - 1) % W], best, score[r, (c + 1) % W])
    rr = r if r <= shape[0] // 2 else r - shape[0]
    cc = c if c <= shape[1] // 2 else c - shape[1]
    return best, rr + dr, cc + dc


def search_rigid(fixed, fixed_origin, moving, moving_origin, um_per_px, angles=range(0, 360),
                 mirrors=(False, True), scale=1.0, weights=None):
    """Exhaustive rigid search. fixed / moving: (C, H, W) density stacks at the same `um_per_px`, row 0 = ymin.
    Returns (best Rigid, best score, table rows [{mirror, angle_deg, score, tx, ty}] for every candidate)."""
    p = float(um_per_px)
    rows = []
    for m in mirrors:
        for a in angles:
            rot, q0 = rotate_stack(moving, moving_origin, p, m, a, scale)
            score, shape = xcorr_cosine(fixed, rot, weights)
            s, dr, dc = _peak(score, shape)
            # moving rotated µm q maps to fixed µm: q - q0 + f0 + p * (dc, dr)
            tx = fixed_origin[0] - q0[0] + p * dc
            ty = fixed_origin[1] - q0[1] + p * dr
            rows.append({"mirror": bool(m), "angle_deg": float(a), "scale": float(scale), "score": s,
                         "tx": tx, "ty": ty})
    best = max(rows, key=lambda r: r["score"])
    return Rigid(best["mirror"], best["angle_deg"], best["tx"], best["ty"], best["scale"]), best["score"], rows


def warp_to_fixed(moving, moving_origin, rigid, fixed_shape, fixed_origin, um_per_px, order=1):
    """Resample a moving (C, H, W) stack onto the fixed grid through `rigid` (for scoring and outlines only;
    display images are drawn by `cartoagent draw --orient/--rotate-deg` and cropped, never resampled here)."""
    from scipy.ndimage import affine_transform
    p = float(um_per_px)
    Mi = np.linalg.inv(rigid.matrix())
    Li, ti = Mi[:2, :2], Mi[:2, 2]
    A = np.array([[Li[1, 1], Li[1, 0]], [Li[0, 1], Li[0, 0]]])
    qc = np.array(fixed_origin, float) + 0.5 * p
    src0 = Li @ qc + ti
    b = np.array([(src0[1] - moving_origin[1]) / p - 0.5, (src0[0] - moving_origin[0]) / p - 0.5])
    A, b = np.round(A, 12), np.round(b, 9)
    return np.stack([affine_transform(np.asarray(ch, float), A, offset=b, output_shape=fixed_shape,
                                      order=order, mode="constant", cval=0.0) for ch in moving])


def dice(a, b):
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    s = a.sum() + b.sum()
    return float(2 * (a & b).sum() / s) if s else float("nan")


# ---------------------------------------------------------------- reading a rigid, and what draw needs

def load_rigid(src):
    """(Rigid, document) from a <out>.rigid.json path, its parsed dict, a bare Rigid dict or a Rigid."""
    if isinstance(src, Rigid):
        return src, {"rigid": src.to_dict()}
    if isinstance(src, (str, Path)):
        p = Path(src)
        if not p.exists():
            raise UserFixableError(f"rigid file not found: {p}")
        try:
            src = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            raise UserFixableError(f"{p} is not valid JSON: {e}") from e
    if not isinstance(src, dict):
        raise UserFixableError(f"not a rigid transform: {type(src).__name__}")
    d = src.get("rigid", src)
    try:
        return Rigid.from_dict(d), src
    except (KeyError, TypeError, ValueError) as e:
        raise UserFixableError(f"not a rigid transform (needs mirror, angle_deg, tx, ty): {e}") from e


def rigid_to_orient(rigid):
    """The `cartoagent draw` arguments that draw a moving-frame map with its pixel axes parallel to the fixed
    frame's µm axes: {'orient': 'yup' | 'raw', 'rotate_deg': A}. `rigid`: a Rigid, a rigid.json path or dict.
    Draw the moving map over `moving_bounds(rigid, fixed_box)` with these, then crop the oriented image at the
    pixel of `rigid.invert(fixed_box corner)` (orient.Placement.to_px) to line it up with the fixed map."""
    r, _ = load_rigid(rigid)
    if abs(r.scale - 1.0) > 1e-9:
        log.warning("rigid scale %g is not applied to images (maps keep their own µm/px)", r.scale)
    spec, deg = r.orient_args()
    return {"orient": spec, "rotate_deg": float(deg)}


def moving_bounds(rigid, fixed_bounds, pad=0.0):
    """(xmin, ymin, xmax, ymax) in the moving frame that covers the fixed box `fixed_bounds` (+ pad µm)."""
    r, _ = load_rigid(rigid)
    x0, y0, x1, y1 = (float(v) for v in fixed_bounds)
    xs, ys = r.invert([x0, x1, x0, x1], [y0, y0, y1, y1])
    return (float(xs.min()) - pad, float(ys.min()) - pad, float(xs.max()) + pad, float(ys.max()) + pad)


# ---------------------------------------------------------------- argument parsing

def parse_sample_ref(spec):
    """'DATASET[:SAMPLE]' -> (dataset, sample or None). Parsed from the right, so an s3:// or https:// Catalog
    URL or a path may contain ':' (a part containing '/' is never a Sample)."""
    s = str(spec).strip()
    if not s:
        raise UserFixableError("empty dataset reference")
    head, sep, tail = s.rpartition(":")
    if sep and head and tail and "/" not in tail and not head.endswith(("s3", "http", "https")):
        return head, tail
    return s, None


def parse_angles(spec):
    """'START:STOP:STEP' (STOP excluded, like range) or a comma list -> list of angles in degrees."""
    s = str(spec).strip()
    try:
        if ":" in s:
            parts = [float(v) for v in s.split(":")]
            if len(parts) == 2:
                parts.append(1.0)
            a, b, st = parts
            if st <= 0 or b <= a:
                raise ValueError("need START < STOP and STEP > 0")
            out = [float(v) for v in np.round(np.arange(a, b - 1e-9, st), 6)]
        else:
            out = [float(v) for v in s.split(",") if v.strip()]
    except ValueError as e:
        raise UserFixableError(f"--angles {spec!r}: {e} (use START:STOP:STEP, e.g. 0:360:1, or a list)") from None
    if not out:
        raise UserFixableError(f"--angles {spec!r}: no angle")
    return out


def mirrors_for(mode):
    """--mirror auto|yes|no -> the mirror flags to search."""
    m = str(mode).lower()
    if m == "auto":
        return (False, True)
    if m in ("yes", "true"):
        return (True,)
    if m in ("no", "false"):
        return (False,)
    raise UserFixableError(f"--mirror must be auto, yes or no, not {mode!r}")


# ---------------------------------------------------------------- density images

@dataclass
class Sums:
    """Per-pixel sums of one Sample on a base grid (row 0 = ymin, column 0 = xmin): total weight (molecule
    count, or hexagons), labelled mass (sum of P over labelled slots) and the mass of each group."""
    origin: tuple
    px: float
    total: np.ndarray                      # (H, W)
    labelled: np.ndarray                   # (H, W)
    groups: np.ndarray                     # (G, H, W)
    group_names: list = field(default_factory=list)

    @property
    def shape(self):
        return self.total.shape

    def bounds(self):
        H, W = self.shape
        return [self.origin[0], self.origin[1], self.origin[0] + W * self.px, self.origin[1] + H * self.px]


def base_grid(bounds, px, coarse_px):
    """(origin, (H, W)) of a grid of `px` covering `bounds`, origin snapped to the `coarse_px` lattice and the
    size a multiple of coarse_px / px (so coarse blocks tile it exactly)."""
    f = int(round(coarse_px / px))
    x0 = math.floor(bounds[0] / coarse_px) * coarse_px
    y0 = math.floor(bounds[1] / coarse_px) * coarse_px
    W = max(1, math.ceil((bounds[2] - x0) / coarse_px - 1e-9)) * f
    H = max(1, math.ceil((bounds[3] - y0) / coarse_px - 1e-9)) * f
    return (float(x0), float(y0)), (int(H), int(W))


def _pixel_index(x, y, origin, px, shape):
    H, W = shape
    c = np.floor((np.asarray(x, float) - origin[0]) / px).astype(np.int64)
    r = np.floor((np.asarray(y, float) - origin[1]) / px).astype(np.int64)
    ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
    return r * W + c, ok


def sums_from_points(x, y, weight, slots_k, slots_p, lut, n_groups, origin, px, shape, group_names=()):
    """Sums of labelled points. slots_k / slots_p: (n, k) label slots (K -1 = missing) and their P; lut maps a
    label K to a group index (0..n_groups-1; other values are not a channel but still count as labelled)."""
    H, W = shape
    HW = H * W
    idx, ok = _pixel_index(x, y, origin, px, shape)
    w = np.asarray(weight, float)
    idx, w = idx[ok], w[ok]
    total = np.bincount(idx, weights=w, minlength=HW)
    labelled = np.zeros(HW)
    groups = np.zeros(max(n_groups, 0) * HW)
    if slots_k is not None and len(lut):
        K = np.asarray(slots_k)[ok].astype(np.int64)
        P = np.asarray(slots_p, float)[ok]
        for i in range(K.shape[1]):
            k, p = K[:, i], P[:, i]
            lab = k >= 0
            labelled += np.bincount(idx[lab], weights=(w * p)[lab], minlength=HW)
            g = np.where(lab & (k < len(lut)), lut[np.clip(k, 0, len(lut) - 1)], -1)
            sel = (g >= 0) & (g < n_groups)
            if n_groups and sel.any():
                groups += np.bincount(g[sel] * HW + idx[sel], weights=(w * p)[sel], minlength=n_groups * HW)
    return Sums(origin, float(px), total.reshape(H, W), labelled.reshape(H, W),
                groups.reshape(max(n_groups, 0), H, W), list(group_names))


def sums_from_hexes(x, y, probs, lut, n_groups, origin, px, shape, group_names=()):
    """Sums of hexagons (weight 1 each): probs (n, K) factor probabilities; lut maps factor K to a group."""
    H, W = shape
    HW = H * W
    idx, ok = _pixel_index(x, y, origin, px, shape)
    idx = idx[ok]
    P = np.nan_to_num(np.asarray(probs, float)[ok]) if probs is not None else np.zeros((len(idx), 0))
    total = np.bincount(idx, minlength=HW).astype(float)
    labelled = np.bincount(idx, weights=P.sum(axis=1), minlength=HW) if P.shape[1] else np.zeros(HW)
    groups = np.zeros((max(n_groups, 0), HW))
    for k in range(min(P.shape[1], len(lut))):
        g = int(lut[k])
        if 0 <= g < n_groups:
            groups[g] += np.bincount(idx, weights=P[:, k], minlength=HW)
    return Sums(origin, float(px), total.reshape(H, W), labelled.reshape(H, W),
                groups.reshape(max(n_groups, 0), H, W), list(group_names))


def _coarsen(a, f):
    """Sum f x f blocks of the last two axes (their sizes are multiples of f)."""
    if f == 1:
        return a
    *lead, H, W = a.shape
    return a.reshape(*lead, H // f, f, W // f, f).sum(axis=(-3, -1))


def _smooth(a, sigma):
    from scipy.ndimage import gaussian_filter
    if not sigma:
        return a
    return gaussian_filter(a, sigma, mode="constant")


def channels(sums, factor, sigma_px, tissue_frac, names):
    """(C, H, W) channel stack of `names` (TISSUE and/or group names) at sums.px * factor, and its origin.
    See the module docstring for the definitions."""
    tot = _smooth(_coarsen(sums.total, factor), sigma_px)
    nz = tot[tot > 0]
    thr = tissue_frac * float(np.quantile(nz, 0.95)) if len(nz) else np.inf
    tissue = (tot >= thr) & (tot > 0)
    lab = _smooth(_coarsen(sums.labelled, factor), sigma_px)
    out = []
    for nm in names:
        if nm == TISSUE:
            out.append(tissue.astype(float))
            continue
        g = _smooth(_coarsen(sums.groups[sums.group_names.index(nm)], factor), sigma_px)
        with np.errstate(invalid="ignore", divide="ignore"):
            frac = np.where(lab > 0, g / np.where(lab > 0, lab, 1.0), 0.0)
        out.append(np.where(tissue, frac, 0.0))
    return np.stack(out), sums.origin


# ---------------------------------------------------------------- the two-stage search

def _ang_dist(a, b):
    return abs(((a - b) + 180.0) % 360.0 - 180.0)


def _diagnostics(F, Mv, rigid, fixed_origin, moving_origin, px, names, rows, best1):
    """Overlap and agreement of the aligned tissue masks and channels on the fixed grid (descriptive)."""
    W = warp_to_fixed(Mv, moving_origin, rigid, F.shape[1:], fixed_origin, px)
    tf, tw, tm = F[0] > 0.5, W[0] > 0.5, Mv[0] > 0.5
    inter = int((tf & tw).sum())
    union = tf | tw
    pear = {}
    for i, nm in enumerate(names):
        if nm == TISSUE:
            continue
        a, b = F[i][union], W[i][union]
        pear[nm] = float(np.corrcoef(a, b)[0, 1]) if len(a) > 1 and a.std() > 0 and b.std() > 0 else None
    same = [r for r in rows if r["mirror"] == best1["mirror"] and _ang_dist(r["angle_deg"], best1["angle_deg"])
            > AWAY_DEG]
    other = [r for r in rows if r["mirror"] != best1["mirror"]]
    second = max(same, key=lambda r: r["score"]) if same else None
    best_other = max(other, key=lambda r: r["score"]) if other else None
    a2 = px * px / 1e6
    return {
        "tissue_dice": dice(tf, tw),
        "frac_fixed_tissue_covered": float(inter / tf.sum()) if tf.sum() else None,
        "frac_moving_tissue_in_overlap": float(inter / tm.sum()) if tm.sum() else None,
        "fixed_tissue_mm2": float(tf.sum() * a2), "moving_tissue_mm2": float(tm.sum() * a2),
        "overlap_tissue_mm2": float(inter * a2),
        "pearson_in_tissue_union": pear,
        "runner_up_same_mirror": second, "best_other_mirror": best_other,
        "margin_same_mirror": (best1["score"] - second["score"]) if second else None,
        "margin_other_mirror": (best1["score"] - best_other["score"]) if best_other else None,
    }, W


def search_pair(fixed, moving, names, um_per_px, refine_px=None, angles=range(0, 360), mirrors=(False, True),
                refine_span=2.0, refine_step=0.1, sigma_px=(1.0, 1.5), tissue_frac=0.1, scale_check=True):
    """Two-stage rigid search of `moving` (Sums) onto `fixed` (Sums) on the channels `names`.

    Stage 1: every mirror x angle at um_per_px. Stage 2 (refine_px): +-refine_span degrees around the stage-1
    angle in refine_step steps at refine_px, same mirror. Scale check at the final angle. Both Sums must share
    the base pixel (refine_px, or um_per_px without refinement). Returns a dict: rigid (Rigid), score, stage1 /
    stage2 / scale rows, best_scale, diagnostics, and the final images (fixed, warped moving) for overlays."""
    base = fixed.px
    if abs(moving.px - base) > 1e-9:
        raise UserFixableError("fixed and moving density grids have different pixel sizes")
    f1 = int(round(um_per_px / base))
    if f1 < 1 or abs(f1 * base - um_per_px) > 1e-6:
        raise UserFixableError(f"--um-per-px {um_per_px:g} must be a whole multiple of --refine {base:g}")
    s1, s2 = (float(sigma_px), float(sigma_px)) if np.ndim(sigma_px) == 0 else (sigma_px[0], sigma_px[-1])
    F1, fo = channels(fixed, f1, s1, tissue_frac, names)
    M1, mo = channels(moving, f1, s1, tissue_frac, names)
    for side, st in (("fixed", F1), ("moving", M1)):
        empty = [nm for nm, ch in zip(names, st) if not ch.any()]
        if TISSUE in empty or len(empty) == len(names):
            raise UserFixableError(f"{side} Sample: no tissue in the density image (no molecules on the grid?)")
        if empty:
            log.warning("%s Sample: channel(s) %s are empty; they add nothing to the score", side, ", ".join(empty))
    log.info("align stage 1: %d mirror(s) x %d angles at %g µm/px (%s vs %s px)", len(mirrors), len(angles),
             um_per_px, "x".join(map(str, F1.shape[1:])), "x".join(map(str, M1.shape[1:])))
    best1, sc1, rows1 = search_rigid(F1, fo, M1, mo, um_per_px, angles=angles, mirrors=mirrors)
    best1_row = max(rows1, key=lambda r: r["score"])
    rigid, score, rows2, px = best1, sc1, [], float(um_per_px)
    Ff, Mf = F1, M1
    if refine_px and f1 > 1:
        Ff, _ = channels(fixed, 1, s2, tissue_frac, names)
        Mf, _ = channels(moving, 1, s2, tissue_frac, names)
        angs = [float(a) for a in np.round(np.arange(best1.angle_deg - refine_span,
                                                     best1.angle_deg + refine_span + 1e-9, refine_step), 4)]
        log.info("align stage 2: %d angles around %g deg at %g µm/px", len(angs), best1.angle_deg, base)
        rigid, score, rows2 = search_rigid(Ff, fo, Mf, mo, base, angles=angs, mirrors=(best1.mirror,))
        px = base
    scale_rows = []
    if scale_check:
        for k in SCALES:
            _, scv, rr = search_rigid(Ff, fo, Mf, mo, px, angles=[rigid.angle_deg], mirrors=(rigid.mirror,),
                                      scale=float(k))
            scale_rows += rr
    best_scale = max(scale_rows, key=lambda r: r["score"]) if scale_rows else None
    diag, warped = _diagnostics(Ff, Mf, rigid, fo, mo, px, names, rows1, best1_row)
    diag.update({"stage1": {**best1.to_dict(), "score": sc1, "um_per_px": float(um_per_px)},
                 "final_um_per_px": px})
    if best_scale is not None:
        diag["scale_check"] = {"best_scale": best_scale["scale"], "best_score": best_scale["score"],
                               "score_at_1": next((r["score"] for r in scale_rows if abs(r["scale"] - 1) < 1e-9),
                                                  None), "applied": False}
    return {"rigid": rigid, "score": float(score), "stage1": rows1, "stage2": rows2, "scale": scale_rows,
            "diagnostics": diag, "fixed_image": Ff, "warped_moving": warped, "fixed_origin": fo, "px": px}
