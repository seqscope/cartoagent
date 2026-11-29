"""Co-localization of labels within a radius, per region, with a spatial null (`cartoagent coloc`; the command
was called `coexp` before, and that name still works).

Co-localization here means: two labels sit in DIFFERENT pixels closer than a distance more often than a null
expects. The same pixel is never counted. (In microscopy the word often means two signals that overlap in one
pixel. That is not what is counted here: what two labels share inside one pixel is left out on purpose.)

Pure module: numpy + pandas (scipy is not needed). The command layer (commands/coloc.py) reads the molecules and
the regions and calls `tokens_from_molecules`, `run_region`, `make_calls`; `plot coloc` reads `grid_table`.

Ported from miniagent (miniagent/coexp.py and `ma coexp run`; PROVENANCE.tsv). Kept unchanged from that module:
the pixel tokens of hard labels, the windows on the absolute grid and their order, the window gates, the pooling
over windows, the window bootstrap and its draws (`boot_multipliers`), the percentile rule and the support rule.
The soft tokens, the pixel-grid counting, the rings and the quasi-independence null follow the definitions that the
earlier analysis checked by brute force (below); tests/test_coloc.py repeats that check.

Tokens (what is counted)
  Molecules are put on square pixels of `pixel_um` (2 um) on the absolute grid floor(x / pixel_um).
  soft   one token per pixel and label: mass = sum over the pixel's molecules of count x P over the molecule's top
         labels (<layer>_K1.., <layer>_P1..).
  hard   one token per pixel: the label with the largest summed mass (ties: the lowest id), mass 1.
  Listed labels keep their id; every other label becomes the one token `other`. `-k all` lists every label, so
  `other` is then empty.

Windows (the replicates)
  Square windows of `window_um` (250) on the absolute grid floor(x / window_um) of the pixel centre. A window is
  used when it holds at least `min_window_tokens` (20) tokens and, when a region polygon is given, at least
  `min_window_area` (0.1) of its area lies inside the polygon (`area_fn`: area of polygon and window in common).
  Pairs across window edges are not counted, and the expected counts are fitted inside each window.

Counts (window w, labels a and b)
  disk r       O_ab = sum over ordered pairs of DIFFERENT pixels p, q with |p - q| < r (pixel centres, strict) of
               m_a(p) x m_b(q). The centre pixel is excluded, so the posterior mass two labels share inside one
               pixel never counts.
  ring r0-r1   the same with r0 <= |p - q| < r1 (= disk r1 minus disk r0): no pixel pair of the disk r0.
  The sums are made with one fast Fourier transform per label on the window's pixel grid (`grid_counts`).

Expected counts
  qi    quasi-independence of the full label x label contact table of the window: Q_ab = n_a n_b - S_ab (n = label
        mass in the window, S_ab = sum over pixels of m_a m_b, the pairs that sit in one pixel), Q_aa = 0, and
        E_ab = u_a v_b Q_ab with u, v found by iterative proportional fitting so that every label's row and column
        totals of the cross-label counts (a != b) are reproduced. Each label keeps its own number of neighbours,
        and its own clustering (the diagonal) is left out, so a label that is dense or clumped is not enriched
        with everything. The table is the FULL one: every listed label and `other`. A shorter label list merges
        labels into `other`, which changes the expected counts of the listed pairs. With three labels or fewer
        the fit reproduces every count (fold x1 everywhere). So a window where fewer than four labels have mass
        gets E = 0 and is left out of the pooling (as the earlier analysis left such windows out), and a region
        needs at least four labels (`run_region`).
        The folds of one label are relative to each other: a label that sits with one strong partner has lower
        folds with every other label.
  nbr   the earlier neighbourhood-ratio null of miniagent coexp.1, hard labels only: E_ab = T_a (n_b - [a = b]) /
        (N - 1), T_a = all neighbours of a. Kept to compare with results made before the qi null.

Self pairs (`self_null`, `cartoagent coloc --self`): one more row per label, a == b
  obs        O_aa of the window: ordered pairs of DIFFERENT pixels within the band, both of label a (mass product
             for soft tokens). Each pair of pixels is counted in both orders, as the directed table counts it.
  labelling  (default) random labelling of the occupied pixels of the window. The places of the tissue's pixels
             are kept, and which pixel carries which label vector is shuffled. With n occupied pixels (pixels with
             any token), P ordered pairs of different occupied pixels within the band and m_a(p) the mass of label
             a in pixel p, a shuffle puts two different vectors i != j on an ordered pair of pixels with
             probability 1 / (n (n - 1)), so the expected product on one pair is
             (sum_{i != j} m_a(i) m_a(j)) / (n (n - 1)) = (n_a^2 - S_aa) / (n (n - 1)), and over the P pairs
               E_aa = P x (n_a^2 - S_aa) / (n (n - 1)).
             Exact, no simulation (`expected_self`; tests/test_coloc_self.py checks it against every
             shuffle).
  csr        complete spatial randomness inside the whole window: the same formula with every pixel of the window
             counted as occupied. Tissue never fills a window (lumens, the region edge, empty space), so under csr
             every label looks clumped; it is offered only to compare.
  The windows are those where the cross-label null was fitted, and the pooling, the window bootstrap (the same
  draws: `boot_multipliers` of the same seed), n_windows and the support rule are those of every other row. The
  rows carry `null` = labelling or csr; the cross-label rows of the same table carry `null` = qi and are not
  changed by the option. A self fold is a clumping index on another scale than the cross-label folds: a label that
  fills cells or forms a structure is always above x1. Compare labels with each other, and the disk with the
  ring; never a self fold with a cross-label fold. `make_calls` leaves self rows out.

Pooling and interval (unchanged from miniagent)
  A window where E_ab = 0 is left out of that pair. fold = sum_w (O_ab + O_ba) / sum_w (E_ab + E_ba); obs and exp
  in the table are half of those sums (the number of a-b pixel pairs, mass weighted). ci_lo, ci_hi: 2.5 and 97.5
  percentiles of the fold over `n_boot` (1000) resamples of the windows with replacement (seed 1; the same draws
  for every pair and radius). Windows are neighbouring tiles, not independent replicates: the interval is
  approximate, and with fewer than `min_ci_windows` (8) windows it is not reliable (ci_reliable = 0).
  n_windows = windows where both labels have at least `min_points` (10; pixels for hard labels, mass for soft
  ones) and E_ab > 0. supported = obs >= `min_o` (20), exp >= `min_e` (10) and n_windows >= `min_windows` (3).

The directed table (`region_tables`, OUT.contacts.tsv; drawn by `plot neighbours`)
  One row per ordered pair (a, b) of reported labels and per disk or ring, a == b and `other` included.
  obs        sum over the windows of O_ab, direction a -> b. A window adds to (a, b) when E_ab > 0 there, as in the
             pairs table. A label's pairs with itself (a == b) have no expected count under qi: they are summed
             over the windows where the null was fitted (at least four labels with mass).
  row_total  sum of obs over EVERY label b of the region, the label itself and the labels left out of the tables
             (report_min_share) included; row_share = obs / row_total, the share of label a's neighbours within the
             band that are label b. With every label reported, the row_share values of one label a sum to 1.
  exp        sum over the same windows of E_ab; empty for a == b under qi, unless the run had `self_null`: then
             exp, fold, log2fold, the interval, n_windows and the support of a == b are those of the self row, and
             the column `null` names the null of every row.
  fold, log2fold, ci_lo, ci_hi, n_windows, supported, ci_reliable: those of the unordered pair, exactly the row of
             the pairs table (both directions summed), so the fold of (a, b) equals the fold of (b, a). Relation to
             the pairs table: pairs.obs = (obs_ab + obs_ba) / 2, pairs.exp = (exp_ab + exp_ba) / 2, pairs.fold =
             (obs_ab + obs_ba) / (exp_ab + exp_ba). Under qi the counts and the fitted table are symmetric, so
             obs_ab = obs_ba and exp_ab = exp_ba up to rounding and the fold is also obs / exp of the row. For
             a == b: empty under qi; under nbr fold = obs / exp with no interval.

Calls (`make_calls`; rules of the earlier analysis)
  testable       both labels >= `min_share` (0.2%) of the region, the soft row supported, n_windows >=
                 `min_windows` (8), and a hard row for the same pair;
  clear          testable, the 95% interval excludes x1, |log2 fold| >= `min_log2` (0.5), hard row of the same sign;
  estimate only  a row exists but it is not testable;
  not estimated  no row, or the partner is below `min_share` of the region;
  replicated     clear in the same direction in >= ceil(`share` x T) of T >= `min_testable` testable regions, and
                 clear in the opposite direction in none (share 2/3, T >= 3). `needed` counts with the exact
                 fraction (`as_share`): 2/3 x 6 = 4, 2/3 x 9 = 6. The calls table stores the share as text that
                 reads back exactly ('2/3'); a decimal of three or more digits that is the rounding of a simple
                 fraction (0.667, 0.666667, as earlier tables stored 2/3) is read as that fraction;
  ring call      among the testable regions, the ring's interval excludes x1 (replication: the same count rule).
"""

import logging
import math
from decimal import Decimal, InvalidOperation
from fractions import Fraction

import numpy as np
import pandas as pd

log = logging.getLogger("cartoagent")

VERSION = "coloc.2"
OTHER = "other"
RADII = (7.0, 15.0, 30.0)
WINDOW_UM = 250.0
PIXEL_UM = 2.0
MIN_O, MIN_E, MIN_WINDOWS, MIN_POINTS = 20.0, 10.0, 3, 10
MIN_WINDOW_TOKENS = 20
MIN_WINDOW_AREA = 0.1          # fraction of the window area inside the region polygon
MIN_CI_WINDOWS = 8
N_BOOT, SEED = 1000, 1
DIGITS = 2                     # decimals of token coordinates when a token is given its window (as miniagent)
EXPECT = ("qi", "nbr")
SELF_NULLS = ("labelling", "csr")    # nulls of a label's pairs with itself (self_null); the module text has both
IPF_TOL, IPF_MAX_ITER = 1e-12, 20000   # as the earlier analysis's own check of the fit
QI_MIN_LABELS = 4             # fewer labels with mass in a window: the fit reproduces every count there
FFT_TOL = 1e-11                # soft counts below this x n_a x n_b are rounding noise of the transform: set to 0
BOOT_CHUNK = 4000              # pairs bootstrapped at a time (memory)

# calls
CALL_MIN_WINDOWS = 8
CALL_MIN_LOG2 = 0.5
CALL_MIN_SHARE = 0.002
CALL_SHARE = Fraction(2, 3)
SHARE_MAX_DENOMINATOR = 12     # a decimal close to p/q with q up to this is read as p/q ...
SHARE_MIN_DIGITS = 3           # ... when it has at least this many digits after the point (0.55 stays 55%)
CALL_MIN_TESTABLE = 3
STATUS = ("clear", "testable", "estimate only", "not estimated")

PAIR_COLS = ["roi", "a", "b", "radius", "band", "r_in", "r_out", "obs", "exp", "fold", "log2fold", "ci_lo", "ci_hi",
             "n_windows", "windows_used", "supported", "ci_reliable", "share_a", "share_b", "mode", "expect"]
WINDOW_COLS = ["roi", "window", "x0", "y0", "x1", "y1", "area_in_region", "radius", "band", "a", "b", "n_a", "n_b",
               "obs", "exp"]
CALL_COLS = ["focus", "partner", "roi", "radius", "fold", "log2fold", "ci_lo", "ci_hi", "n_windows", "supported",
             "share_focus", "share_partner", "hard_fold", "hard_log2fold", "ring", "ring_fold", "ring_ci_lo",
             "ring_ci_hi", "ring_n_windows", "status", "testable", "clear", "call", "ring_call", "reason",
             "min_testable", "replication_share"]
CONTACT_COLS = ["roi", "a", "b", "radius", "band", "r_in", "r_out", "obs", "row_total", "row_share", "exp", "fold",
                "log2fold", "ci_lo", "ci_hi", "n_windows", "windows_used", "supported", "ci_reliable", "share_a",
                "share_b", "mode", "expect"]
REPLICATION_COLS = ["focus", "partner", "radius", "n_rois_with_row", "n_testable", "n_clear_up", "n_clear_down",
                    "needed", "replicated", "direction", "verdict", "median_fold_testable", "min_fold_testable",
                    "max_fold_testable", "disk_text", "ring", "ring_n_up", "ring_n_down", "ring_replicated",
                    "ring_direction", "ring_median_fold", "ring_text", "per_roi"]


class ColocInputError(ValueError):
    """An option or input is unusable (the command layer turns it into exit 4)."""


CoexpInputError = ColocInputError      # the name before the rename, for a saved script that catches it


# ---------------------------------------------------------------------------------------------- options

def parse_radii(spec):
    """'7,15,30' or ['7', '15', '30'] or numbers -> sorted distinct floats."""
    items = spec if isinstance(spec, (list, tuple)) else [spec]
    out = []
    for it in items:
        for t in str(it).replace(" ", ",").split(","):
            if t.strip():
                try:
                    out.append(float(t))
                except ValueError:
                    raise ColocInputError(f"--radii: '{t}' is not a number (give e.g. 7,15,30)") from None
    return sorted(set(out))


def validate_options(radii=RADII, window_um=WINDOW_UM, pixel_um=PIXEL_UM, min_window_tokens=MIN_WINDOW_TOKENS,
                     min_window_area=MIN_WINDOW_AREA, n_boot=N_BOOT, expect="qi", soft=True):
    """Cheap option checks, made before any molecule is read."""
    radii = [float(r) for r in (radii or [])]
    if not radii or min(radii) <= 0 or not all(math.isfinite(r) for r in radii):
        raise ColocInputError("--radii must be positive numbers, e.g. 7,15,30")
    if not (pixel_um and float(pixel_um) > 0):
        raise ColocInputError(f"--pixel-um must be above 0, not {pixel_um}")
    if min(radii) <= float(pixel_um):
        raise ColocInputError(f"the smallest radius ({min(radii):g} um) must be larger than the pixel "
                              f"({float(pixel_um):g} um): a smaller disk holds no neighbouring pixel")
    if not (window_um and float(window_um) > 0):
        raise ColocInputError(f"--window-um must be above 0, not {window_um}")
    if float(window_um) < 2 * max(radii):
        raise ColocInputError(f"--window-um {float(window_um):g} is smaller than twice the largest radius "
                              f"({max(radii):g} um): most neighbourhoods would be cut by the window edge")
    if int(min_window_tokens) < 2:
        raise ColocInputError("--min-window-tokens must be at least 2")
    if not 0 <= float(min_window_area) <= 1:
        raise ColocInputError("--min-window-area is a fraction of the window area (0 to 1)")
    if int(n_boot) < 0:
        raise ColocInputError("--boot must be 0 or more")
    if expect not in EXPECT:
        raise ColocInputError(f"--expect must be one of {', '.join(EXPECT)}, not {expect!r}")
    if expect == "nbr" and soft:
        raise ColocInputError("--expect nbr is the earlier null for hard labels: add --hard, or use --expect qi")


def band_list(radii):
    """The disks (one per radius) and then the rings between consecutive radii:
    [{label, band, r_in, r_out}], label '15' for a disk and 'ring:15-30' for a ring."""
    radii = sorted({float(r) for r in radii})
    out = [{"label": f"{r:g}", "band": "disk", "r_in": 0.0, "r_out": r} for r in radii]
    out += [{"label": f"ring:{a:g}-{b:g}", "band": "ring", "r_in": a, "r_out": b} for a, b in zip(radii, radii[1:])]
    return out


def band_label(text):
    """A user's radius or ring ('15', '15.0', 'ring:15-30', '15-30') -> the label used in the tables."""
    s = str(text).strip()
    if s.startswith("ring:"):
        s = s[5:]
    try:
        if "-" in s:
            a, b = (float(v) for v in s.split("-", 1))
            return f"ring:{a:g}-{b:g}"
        return f"{float(s):g}"
    except ValueError:
        raise ColocInputError(f"'{text}' is not a radius (15) or a ring (15-30)") from None


# ---------------------------------------------------------------------------------------------- tokens

def layer_columns(df, layer):
    """(K columns, P columns) of a layer in a molecule table: <layer>_K1.. and <layer>_P1.."""
    kc = [c for c in (f"{layer}_K{i}" for i in range(1, 10)) if c in df.columns]
    pc = [c for c in (f"{layer}_P{i}" for i in range(1, 10)) if c in df.columns]
    if not kc or len(kc) != len(pc):
        raise ColocInputError(f"the molecule table has no label columns for layer '{layer}' "
                              f"({layer}_K1, {layer}_P1 ...)")
    return kc, pc


def parse_labels(spec):
    """'all' -> None; 'K,K' -> distinct non-negative integers in the order given."""
    if spec is None or str(spec).strip().lower() == "all":
        return None
    out = []
    for t in str(spec).split(","):
        t = t.strip()
        if not t:
            continue
        if not t.isdigit():
            raise ColocInputError(f"-k: '{t}' is not a label id (give 'all' or integers K,K)")
        out.append(int(t))
    if not out:
        raise ColocInputError("-k: give 'all' or a list of label ids K,K")
    return list(dict.fromkeys(out))


def pixel_mass(x, y, count, ks, ps, pixel_um=PIXEL_UM):
    """Label mass per pixel: DataFrame ix iy k m, one row per pixel and label. m = sum over the pixel's molecules of
    count x P over the label slots (entries with K < 0, or P not above 0, are skipped)."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ks = np.asarray(ks).reshape(x.size, -1)
    ps = np.asarray(ps, dtype=float).reshape(x.size, -1)
    n, k = ks.shape
    cnt = np.ones(n) if count is None else np.asarray(count, dtype=float)
    empty = pd.DataFrame({"ix": np.zeros(0, np.int64), "iy": np.zeros(0, np.int64), "k": np.zeros(0, np.int64),
                          "m": np.zeros(0)})
    if n == 0:
        return empty
    ix = np.repeat(np.floor(x / pixel_um).astype(np.int64), k)
    iy = np.repeat(np.floor(y / pixel_um).astype(np.int64), k)
    kk = ks.ravel().astype(np.int64)
    mm = (ps * cnt[:, None]).ravel()
    ok = (kk >= 0) & (mm > 0) & np.isfinite(mm)
    if not ok.any():
        return empty
    g = pd.DataFrame({"ix": ix[ok], "iy": iy[ok], "k": kk[ok], "m": mm[ok]})
    return g.groupby(["ix", "iy", "k"], sort=False)["m"].sum().reset_index()


def make_tokens(x, y, count, ks, ps, labels=None, soft=True, pixel_um=PIXEL_UM):
    """Molecules -> (tokens, label names). tokens: DataFrame ix iy token mass, one row per pixel (hard) or per
    pixel and label (soft); label names: the listed ids as text, in the order given (all: ascending), then
    'other'. labels None = every label that occurs."""
    g = pixel_mass(x, y, count, ks, ps, pixel_um)
    listed = sorted(int(k) for k in g["k"].unique()) if labels is None else [int(k) for k in labels]
    names = [str(k) for k in listed] + [OTHER]
    if g.empty:
        return pd.DataFrame({"ix": g["ix"], "iy": g["iy"], "token": np.zeros(0, object), "mass": g["m"]}), names
    if not soft:
        # the pixel's top label: largest summed mass, ties to the lowest id (as miniagent factor_tokens)
        key = pd.MultiIndex.from_arrays([g["ix"].to_numpy(), g["iy"].to_numpy()]).factorize()[0]
        order = np.lexsort((g["k"].to_numpy(), -g["m"].to_numpy(), key))
        g = g.iloc[order]
        g = g[~pd.Series(key[order]).duplicated().to_numpy()].assign(m=1.0)
    tok = np.where(np.isin(g["k"].to_numpy(), listed), g["k"].astype(str).to_numpy(), OTHER).astype(object)
    out = pd.DataFrame({"ix": g["ix"].to_numpy(), "iy": g["iy"].to_numpy(), "token": tok, "mass": g["m"].to_numpy()})
    if soft:       # several unlisted labels of one pixel are one 'other' token
        out = out.groupby(["ix", "iy", "token"], sort=False)["mass"].sum().reset_index()
    return out, names


def tokens_from_molecules(df, layer, labels=None, soft=True, pixel_um=PIXEL_UM):
    """Molecule table (x y [count] <layer>_K1 <layer>_P1 ..) -> (tokens, label names, info)."""
    kc, pc = layer_columns(df, layer)
    cnt = df["count"].to_numpy() if "count" in df.columns else None
    tokens, names = make_tokens(df["x"].to_numpy(), df["y"].to_numpy(), cnt, df[kc].to_numpy(), df[pc].to_numpy(),
                                labels=labels, soft=soft, pixel_um=pixel_um)
    n_pix = int(len(tokens[["ix", "iy"]].drop_duplicates())) if len(tokens) else 0
    info = {"molecules": int(len(df)), "tokens": int(len(tokens)), "pixels": n_pix, "label_slots": len(kc),
            "pixel_um": float(pixel_um), "mode": "soft" if soft else "hard", "labels": len(names) - 1}
    return tokens, names, info


# ---------------------------------------------------------------------------------------------- counting

def _fast_len(n):
    """Smallest length >= n whose only prime factors are 2, 3 and 5 (fast transform sizes)."""
    n = int(n)
    while True:
        m = n
        for p in (2, 3, 5):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def disk_kernel(radius, pixel_um, shape):
    """0/1 array of `shape` for a circular convolution: 1 at the pixel offsets (dx, dy) != (0, 0) whose centre
    distance is below `radius` (strict), offsets wrapped around the array edges."""
    r = int(math.ceil(radius / pixel_um))
    d = np.arange(-r, r + 1)
    inside = ((d[:, None] ** 2 + d[None, :] ** 2) * float(pixel_um) ** 2) < float(radius) ** 2
    inside[r, r] = False
    K = np.zeros(shape)
    dx, dy = np.nonzero(inside)
    K[(dx - r) % shape[0], (dy - r) % shape[1]] = 1.0
    return K


def grid_counts(ix, iy, li, mass, L, radii, pixel_um=PIXEL_UM, integer=False):
    """Pair counts of one window on its pixel grid.
    ix, iy: pixel indices of the tokens; li: label index (0..L-1); mass: token mass.
    Returns (O, n, S): O (R, L, L) with O[r, a, b] = sum over ordered pairs of different pixels p, q closer than
    radii[r] of m_a(p) m_b(q); n (L,) label mass; S (L, L) = sum over pixels of m_a m_b (pairs within one pixel).
    integer: the masses are whole numbers (hard labels), so the counts are rounded to whole numbers."""
    radii = [float(r) for r in radii]
    O = np.zeros((len(radii), L, L))
    n = np.zeros(L)
    S = np.zeros((L, L))
    if len(ix) == 0:
        return O, n, S
    ix, iy = np.asarray(ix, np.int64), np.asarray(iy, np.int64)
    present, lp = np.unique(np.asarray(li), return_inverse=True)
    x0, y0 = ix.min(), iy.min()
    H, W = int(ix.max() - x0 + 1), int(iy.max() - y0 + 1)
    M = np.zeros((len(present), H, W))
    np.add.at(M, (lp, ix - x0, iy - y0), np.asarray(mass, float))
    flat = M.reshape(len(present), -1)
    n[present] = flat.sum(1)
    S[np.ix_(present, present)] = flat @ flat.T
    pad = int(math.ceil(max(radii) / pixel_um))
    shape = (_fast_len(H + pad), _fast_len(W + pad))
    F = np.fft.rfft2(M, s=shape)
    scale = np.outer(n[present], n[present])
    for r_i, r in enumerate(radii):
        FK = np.fft.rfft2(disk_kernel(r, pixel_um, shape))
        C = np.fft.irfft2(F * FK[None], s=shape)[:, :H, :W].reshape(len(present), -1)
        o = flat @ C.T
        o = np.rint(o) if integer else np.where(o < FFT_TOL * scale, 0.0, o)
        O[r_i][np.ix_(present, present)] = np.maximum(o, 0.0)
    return O, n, S


def to_bands(O_disks, radii, scale=None, integer=False):
    """Disk counts (R, L, L), radii ascending -> band counts (R + R - 1, L, L) in the order of band_list: the disks,
    then the rings (disk r1 minus disk r0)."""
    if len(radii) < 2:
        return O_disks.copy()
    rings = O_disks[1:] - O_disks[:-1]
    if integer:
        rings = np.rint(rings)
    elif scale is not None:
        rings = np.where(rings < FFT_TOL * scale, 0.0, rings)
    return np.concatenate([O_disks, np.maximum(rings, 0.0)], 0)


def pixel_pairs(ix, iy, radii, pixel_um=PIXEL_UM):
    """Ordered pairs of different pixels closer than each radius among the pixels (ix, iy), each given once:
    array (R,). The same kernel and transform as grid_counts, on a 0/1 grid."""
    radii = [float(r) for r in radii]
    out = np.zeros(len(radii))
    ix, iy = np.asarray(ix, np.int64), np.asarray(iy, np.int64)
    if len(ix) < 2:
        return out
    x0, y0 = ix.min(), iy.min()
    H, W = int(ix.max() - x0 + 1), int(iy.max() - y0 + 1)
    M = np.zeros((H, W))
    M[ix - x0, iy - y0] = 1.0
    pad = int(math.ceil(max(radii) / pixel_um))
    shape = (_fast_len(H + pad), _fast_len(W + pad))
    F = np.fft.rfft2(M, s=shape)
    for r_i, r in enumerate(radii):
        C = np.fft.irfft2(F * np.fft.rfft2(disk_kernel(r, pixel_um, shape)), s=shape)[:H, :W]
        out[r_i] = max(float(np.rint((M * C).sum())), 0.0)
    return out


def window_pixels(w, window_um, pixel_um):
    """How many pixels have their centre in window index w along one axis (the rule window_stats assigns with)."""
    lo = int(math.floor(w * window_um / pixel_um)) - 2
    hi = int(math.ceil((w + 1) * window_um / pixel_um)) + 2
    c = np.round((np.arange(lo, hi + 1) + 0.5) * pixel_um, DIGITS)
    return int((np.floor(c / window_um) == w).sum())


# ---------------------------------------------------------------------------------------------- expected counts

def expected_self(n, S_diag, pairs, n_pixels):
    """Expected count of a label's pairs with itself when the label vectors are dealt at random over `n_pixels`
    pixels: E_aa = P x (n_a^2 - S_aa) / (n (n - 1)) (the module text derives it).
    n: (L,) label mass; S_diag: (L,) sum over pixels of m_a^2; pairs: (B,) ordered pairs of different pixels
    within each band among those pixels. Returns (B, L)."""
    n, S_diag, pairs = np.asarray(n, float), np.asarray(S_diag, float), np.asarray(pairs, float)
    if n_pixels < 2:
        return np.zeros((len(pairs), len(n)))
    return pairs[:, None] * np.maximum(n * n - S_diag, 0.0)[None, :] / (float(n_pixels) * (n_pixels - 1.0))


def expected_qi(O, n, S, tol=IPF_TOL, max_iter=IPF_MAX_ITER):
    """Quasi-independence expected counts of one window. O: (B, L, L) counts per band; n: (L,) label mass;
    S: (L, L) within-pixel products. Q_ab = n_a n_b - S_ab, Q_aa = 0; E_ab = u_a v_b Q_ab, with u and v fitted so
    that the row and column totals of the cross-label counts (a != b) are reproduced. Returns (E, converged per
    band). A label without cross-label counts gets E = 0 in its row and column."""
    O = np.asarray(O, float)
    n = np.asarray(n, float)
    B, L = O.shape[0], O.shape[-1]
    E = np.zeros_like(O)
    keep = np.flatnonzero(n > 0)
    if len(keep) < 2:
        return E, np.ones(B, bool)
    Q = np.outer(n[keep], n[keep]) - np.asarray(S, float)[np.ix_(keep, keep)]
    np.fill_diagonal(Q, 0.0)
    Q = np.maximum(Q, 0.0)
    Oc = O[:, keep][:, :, keep].copy()
    idx = np.arange(len(keep))
    Oc[:, idx, idx] = 0.0
    R, C = Oc.sum(2), Oc.sum(1)                       # (B, l)
    u, v = np.ones_like(R), np.ones_like(C)
    den = np.where(R > 0, R, 1.0)
    done = np.zeros(B, bool)
    for _ in range(int(max_iter)):
        qv = v @ Q.T
        u = np.divide(R, qv, out=np.zeros_like(R), where=qv > 0)
        qu = u @ Q
        v = np.divide(C, qu, out=np.zeros_like(C), where=qu > 0)
        err = np.max(np.abs(u * (v @ Q.T) - R) / den, axis=1)
        done = err < tol
        if done.all():
            break
    E[np.ix_(np.arange(B), keep, keep)] = u[:, :, None] * v[:, None, :] * Q[None]
    return E, done


def expected_nbr(O, n):
    """The neighbourhood-ratio expected counts of miniagent coexp.1 (one class of labels; hard tokens):
    E_ab = T_a (n_b - [a = b]) / (N - 1), T_a = sum over c of O_ac. O: (..., L, L), self pairs already removed."""
    O = np.asarray(O, float)
    n = np.asarray(n, float)
    L = O.shape[-1]
    nb = np.maximum(n[..., None, :] - np.eye(L), 0.0)
    T = O.sum(-1)
    D = n.sum(-1)[..., None] - 1.0
    with np.errstate(divide="ignore", invalid="ignore"):
        E = T[..., :, None] * nb / D[..., :, None]
    return np.where(D[..., :, None] > 0, E, 0.0)


# ---------------------------------------------------------------------------------------------- windows

def window_stats(tokens, labels, radii=RADII, window_um=WINDOW_UM, pixel_um=PIXEL_UM, expect="qi", area_fn=None,
                 min_window_tokens=MIN_WINDOW_TOKENS, min_window_area=MIN_WINDOW_AREA, self_null=None):
    """Counts and expected counts per window. tokens: DataFrame ix iy token mass; labels: the full label list
    (tokens with other labels are dropped). Returns a dict:
      bands      band_list(radii)
      windows    [{id, wx, wy, x0, y0, x1, y1, area, tokens, used}] for every window that holds tokens, sorted by
                 (wx, wy) as miniagent sorts them (the bootstrap draws follow this order)
      n_all      (windows, L) label mass per window;  n, O, E: the used windows only, O and E (W, bands, L, L)
      converged  share of qi fits that reached the tolerance
      too_few_labels  used windows where fewer than QI_MIN_LABELS labels have mass (qi: E = 0 there)
      E_self     with self_null ('labelling' or 'csr'): (W, bands, L) expected counts of each label's pairs with
                 itself in the used windows (expected_self); else None
    """
    radii = sorted({float(r) for r in radii})
    L = len(labels)
    lab_idx = {lab: i for i, lab in enumerate(labels)}
    tok = tokens[tokens["token"].isin(list(lab_idx))]
    if len(tok) < len(tokens):
        log.info("coloc: %d tokens with labels outside the list were dropped", len(tokens) - len(tok))
    if tok.empty:
        raise ColocInputError("no tokens: none of the listed labels occurs in the region")
    ix, iy = tok["ix"].to_numpy(np.int64), tok["iy"].to_numpy(np.int64)
    li = tok["token"].map(lab_idx).to_numpy(np.int64)
    mass = tok["mass"].to_numpy(float)
    integer = bool(np.all(mass == np.rint(mass)))
    cx = np.round((ix + 0.5) * pixel_um, DIGITS)
    cy = np.round((iy + 0.5) * pixel_um, DIGITS)
    wx = np.floor(cx / window_um).astype(np.int64)
    wy = np.floor(cy / window_um).astype(np.int64)
    uniq, wi = np.unique(np.stack([wx, wy], 1), axis=0, return_inverse=True)
    wi = np.asarray(wi).reshape(-1)
    W_all = len(uniq)
    n_all = np.zeros((W_all, L))
    np.add.at(n_all, (wi, li), mass)
    n_tok = np.bincount(wi, minlength=W_all)
    windows = []
    for i, (a, b) in enumerate(uniq):
        box = (float(a * window_um), float(b * window_um), float((a + 1) * window_um), float((b + 1) * window_um))
        area = float(area_fn(*box)) if area_fn else None
        big = area is None or area >= min_window_area * window_um ** 2
        windows.append({"id": f"w{int(a)}_{int(b)}", "wx": int(a), "wy": int(b), "x0": box[0], "y0": box[1],
                        "x1": box[2], "y1": box[3], "area": area, "tokens": int(n_tok[i]),
                        "enough_tokens": bool(n_tok[i] >= min_window_tokens), "enough_area": bool(big),
                        "used": bool(n_tok[i] >= min_window_tokens and big)})
    used = np.array([w["used"] for w in windows], bool)
    if not used.any():
        raise ColocInputError(f"no window of {window_um:g} um has at least {min_window_tokens} tokens "
                              f"(--min-window-tokens) and {min_window_area:g} of its area inside the region "
                              "(--min-window-area): the region is too small or too empty for this window size")
    bands = band_list(radii)
    order = np.argsort(wi, kind="stable")
    bounds = np.searchsorted(wi[order], np.arange(W_all + 1))
    O = np.zeros((int(used.sum()), len(bands), L, L))
    E = np.zeros_like(O)
    E_self = np.zeros((O.shape[0], len(bands), L)) if self_null else None
    full = {}                          # csr: pixel pairs of a whole window, by its size in pixels
    n_conv = n_fit = n_few = 0
    for j, w in enumerate(np.flatnonzero(used)):
        sel = order[bounds[w]:bounds[w + 1]]
        Od, nw, S = grid_counts(ix[sel], iy[sel], li[sel], mass[sel], L, radii, pixel_um, integer=integer)
        O[j] = to_bands(Od, radii, scale=np.outer(nw, nw), integer=integer)
        if self_null == "labelling":   # the occupied pixels of the window: those with any token
            pix = np.unique(np.stack([ix[sel], iy[sel]], 1), axis=0)
            Pd = pixel_pairs(pix[:, 0], pix[:, 1], radii, pixel_um)
            E_self[j] = expected_self(nw, np.diag(S), to_bands(Pd[:, None, None], radii, integer=True)[:, 0, 0],
                                      len(pix))
        elif self_null == "csr":       # every pixel of the window
            size = (window_pixels(windows[w]["wx"], window_um, pixel_um),
                    window_pixels(windows[w]["wy"], window_um, pixel_um))
            if size not in full:
                gx, gy = np.meshgrid(np.arange(size[0]), np.arange(size[1]), indexing="ij")
                Pd = pixel_pairs(gx.ravel(), gy.ravel(), radii, pixel_um)
                full[size] = to_bands(Pd[:, None, None], radii, integer=True)[:, 0, 0]
            E_self[j] = expected_self(nw, np.diag(S), full[size], size[0] * size[1])
        if expect == "qi" and int((nw > 0).sum()) < QI_MIN_LABELS:
            n_few += 1                 # the fit would give E = O: the window says nothing, so it is left out
        elif expect == "qi":
            E[j], conv = expected_qi(O[j], nw, S)
            n_conv += int(conv.sum())
            n_fit += len(conv)
        else:
            E[j] = expected_nbr(O[j], nw)
    return {"bands": bands, "windows": windows, "n_all": n_all, "n": n_all[used], "O": O, "E": E,
            "integer": integer, "converged": (n_conv / n_fit) if n_fit else None, "too_few_labels": n_few,
            "E_self": E_self}


# ---------------------------------------------------------------------------------------------- pooling

def boot_multipliers(W, n_boot=N_BOOT, seed=SEED):
    """(n_boot, W) window multiplicities of a with-replacement bootstrap; the same for a seed (as miniagent)."""
    rng = np.random.default_rng(seed)
    if W == 0 or n_boot <= 0:
        return np.zeros((0, W))
    return np.stack([np.bincount(rng.integers(0, W, W), minlength=W) for _ in range(n_boot)]).astype(float)


def _ratio(O, E):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(E > 0, O / E, np.nan)


def _log2(v):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log2(v)


def _pct(a, q):
    """nanpercentile over axis 0 without all-nan warnings (as miniagent)."""
    out = np.full(a.shape[1:], np.nan)
    if a.shape[0] == 0:
        return out
    ok = np.isfinite(a) | np.isinf(a)
    has = ok.any(0)
    if has.any():
        aa = np.where(ok, a, np.nan)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            out = np.nanpercentile(aa, q, axis=0)
        out = np.where(has, out, np.nan)
    return out


def pool_pairs(O, E, n, ia, ib, min_points=MIN_POINTS, n_boot=N_BOOT, seed=SEED, mult=None):
    """Pool the windows for the label pairs (ia[i], ib[i]), both directions summed, and bootstrap over windows.
    O, E: (W, B, L, L); n: (W, L). Returns a dict of (B, P) arrays: O_sym, E_sym (sums of both directions), fold,
    ci_lo, ci_hi (fold scale), n_windows, O_ab, E_ab (direction a -> b). A window where E_ab = 0 does not add its
    O_ab (the pair cannot be judged there)."""
    O, E, n = np.asarray(O, float), np.asarray(E, float), np.asarray(n, float)
    ia, ib = np.asarray(ia, np.int64), np.asarray(ib, np.int64)
    W = O.shape[0]
    if mult is None:
        mult = boot_multipliers(W, n_boot, seed)
    Oab, Oba = O[:, :, ia, ib], O[:, :, ib, ia]            # (W, B, P)
    Eab, Eba = E[:, :, ia, ib], E[:, :, ib, ia]
    Oab, Oba = np.where(Eab > 0, Oab, 0.0), np.where(Eba > 0, Oba, 0.0)
    ok = ((n[:, ia] >= min_points) & (n[:, ib] >= min_points))[:, None, :] & (Eab > 0)
    Osym, Esym = Oab.sum(0) + Oba.sum(0), Eab.sum(0) + Eba.sum(0)
    shp = Osym.shape
    lo, hi = np.full(shp, np.nan), np.full(shp, np.nan)
    if mult.shape[0]:
        flat = [a.reshape(W, -1) for a in (Oab, Oba, Eab, Eba)]
        lo_f, hi_f = lo.reshape(-1), hi.reshape(-1)
        for s in range(0, flat[0].shape[1], BOOT_CHUNK):
            cols = slice(s, s + BOOT_CHUNK)
            ob = mult @ flat[0][:, cols] + mult @ flat[1][:, cols]
            eb = mult @ flat[2][:, cols] + mult @ flat[3][:, cols]
            rb = _ratio(ob, eb)
            lo_f[cols], hi_f[cols] = _pct(rb, 2.5), _pct(rb, 97.5)
    return {"O_sym": Osym, "E_sym": Esym, "fold": _ratio(Osym, Esym), "ci_lo": lo, "ci_hi": hi,
            "n_windows": ok.sum(0), "O_ab": Oab.sum(0), "E_ab": Eab.sum(0), "O_ba": Oba.sum(0), "E_ba": Eba.sum(0),
            "n_boot": int(mult.shape[0])}


# ---------------------------------------------------------------------------------------------- one region

def label_key(lab):
    """Sort key of a label name: ids by number, then 'other' and any other text."""
    s = str(lab)
    return (0, int(s), "") if s.isdigit() else (1, 0, s)


def contacts_table(roi, labels, bands, O, E, n, keep, share, pooled, ia, ib, sup, ci_ok, expect="qi", mode="soft",
                   min_points=MIN_POINTS, min_o=MIN_O, min_e=MIN_E, min_windows=MIN_WINDOWS,
                   min_ci_windows=MIN_CI_WINDOWS, own=None):
    """The directed label x label table of one region (CONTACT_COLS; the module text says what each column is).
    O, E: (W, B, L, L) of the windows used; n: (W, L); keep: the indices of the reported labels; pooled: the result
    of pool_pairs for the pairs (ia, ib), with sup and ci_ok (B, P) as the pairs table has them.
    own: the self rows of the run, {null, pooled, sup, ci_ok} for the labels `keep` in that order (region_tables);
    they fill exp, fold, the interval, n_windows and the support of a == b, and the table gets the column `null`."""
    W, B, L = O.shape[0], O.shape[1], O.shape[-1]
    if not len(keep):
        return pd.DataFrame(columns=CONTACT_COLS)
    eye = np.eye(L, dtype=bool)
    fitted = E.reshape(W, B, -1).sum(-1) > 0                         # (W, B): the null was fitted in this window
    gate = E > 0
    if expect == "qi":                # no expected count for a label's own pairs: the windows where the fit was made
        gate = np.where(eye[None, None], fitted[:, :, None, None], gate)
    obs = np.where(gate, O, 0.0).sum(0)                              # (B, L, L), direction a -> b
    exp = np.where(gate, E, 0.0).sum(0)
    total = obs.sum(-1)                                              # (B, L): every label b, reported or not
    enough = n >= min_points                                         # (W, L)
    nan = np.full((B, L, L), np.nan)
    fold, lo, hi, nw, sp, rel = (nan.copy() for _ in range(6))
    if len(ia):
        for m, v in ((fold, pooled["fold"]), (lo, pooled["ci_lo"]), (hi, pooled["ci_hi"]),
                     (nw, pooled["n_windows"]), (sp, sup), (rel, ci_ok)):
            m[:, ia, ib] = v
            m[:, ib, ia] = v
    d = np.arange(L)
    nw[:, d, d] = (enough[:, None, :] & gate[:, :, d, d]).sum(0)
    if expect == "qi":
        exp[:, d, d] = np.nan
    else:                             # nbr: a label's own pairs have an expected count, and so a fold (no interval)
        fold[:, d, d] = _ratio(obs[:, d, d], exp[:, d, d])
        sp[:, d, d] = (obs[:, d, d] >= min_o) & (exp[:, d, d] >= min_e) & (nw[:, d, d] >= min_windows)
        rel[:, d, d] = nw[:, d, d] >= min_ci_windows
    keep = np.asarray(keep, np.int64)
    if own is not None:
        ps = own["pooled"]
        for m, v in ((exp, ps["E_ab"]), (fold, ps["fold"]), (lo, ps["ci_lo"]), (hi, ps["ci_hi"]),
                     (nw, ps["n_windows"]), (sp, own["sup"]), (rel, own["ci_ok"])):
            m[:, keep, keep] = v
    ra, rb = np.repeat(keep, len(keep)), np.tile(keep, len(keep))
    rows = []
    for bi, band in enumerate(bands):
        tot = total[bi, ra]
        rows.append(pd.DataFrame({
            "roi": str(roi), "a": [labels[i] for i in ra], "b": [labels[i] for i in rb], "radius": band["label"],
            "band": band["band"], "r_in": band["r_in"], "r_out": band["r_out"], "obs": obs[bi, ra, rb],
            "row_total": tot, "row_share": np.divide(obs[bi, ra, rb], tot, out=np.full(len(ra), np.nan),
                                                     where=tot > 0),
            "exp": exp[bi, ra, rb], "fold": fold[bi, ra, rb], "log2fold": _log2(fold[bi, ra, rb]),
            "ci_lo": lo[bi, ra, rb], "ci_hi": hi[bi, ra, rb], "n_windows": nw[bi, ra, rb].astype(int),
            "windows_used": W, "supported": sp[bi, ra, rb], "ci_reliable": rel[bi, ra, rb], "share_a": share[ra],
            "share_b": share[rb], "mode": mode, "expect": expect}))
        if own is not None:
            rows[-1]["null"] = np.where(ra == rb, own["null"], expect)
    return pd.concat(rows, ignore_index=True)[CONTACT_COLS + (["null"] if own is not None else [])]


def run_region(tokens, labels, roi="all", **kw):
    """The result block of one region: (pairs DataFrame, windows DataFrame or None, info dict).
    pairs: one row per unordered pair of different labels and per disk or ring (PAIR_COLS); a < b in label order.
    Labels below `report_min_share` of the region's mass are left out of the tables (they stay in the null).
    With self_null also one row per label with a == b, after the other rows, and the column `null`.
    Options: those of region_tables."""
    return region_tables(tokens, labels, roi=roi, **kw)[:3]


def region_tables(tokens, labels, roi="all", radii=RADII, window_um=WINDOW_UM, pixel_um=PIXEL_UM, expect="qi",
                  area_fn=None, soft=True, n_boot=N_BOOT, seed=SEED, min_o=MIN_O, min_e=MIN_E,
                  min_windows=MIN_WINDOWS, min_points=MIN_POINTS, min_window_tokens=MIN_WINDOW_TOKENS,
                  min_window_area=MIN_WINDOW_AREA, min_ci_windows=MIN_CI_WINDOWS, report_min_share=0.0,
                  windows_table=False, contacts=False, self_null=None):
    """run_region and, with contacts, the directed table: (pairs, windows or None, info, contacts or None).
    contacts: one row per ordered pair of reported labels, a label with itself included (contacts_table).
    self_null: None, or the null of a label's pairs with itself ('labelling' or 'csr'; the module text): the pairs
    table then has one more row per reported label (a == b) after the cross-label rows, and both tables the column
    `null`. The cross-label rows are the same with and without it."""
    if self_null is not None and self_null not in SELF_NULLS:
        raise ColocInputError(f"the null of self pairs must be one of {', '.join(SELF_NULLS)}, not {self_null!r}")
    if self_null and expect != "qi":
        raise ColocInputError("self pairs (--self) go with --expect qi: the nbr null already gives a label's pairs "
                              "with itself an expected count of its own")
    ws = window_stats(tokens, labels, radii, window_um, pixel_um, expect, area_fn, min_window_tokens,
                      min_window_area, self_null=self_null)
    bands, n, O, E = ws["bands"], ws["n"], ws["O"], ws["E"]
    L, W = len(labels), O.shape[0]
    total = ws["n_all"].sum()
    share = ws["n_all"].sum(0) / total if total > 0 else np.zeros(L)
    nsum = n.sum(0)
    if expect == "qi" and int((nsum > 0).sum()) < 4:
        raise ColocInputError(
            f"the null needs at least four labels with molecules in the region ('other' counts as one), and there "
            f"are {int((nsum > 0).sum())}: with three or fewer it reproduces every count, so every fold would be "
            "x1. Use -k all, or list at least three labels")
    keep = [i for i in range(L) if nsum[i] > 0 and share[i] >= report_min_share]
    ia = np.array([a for u, a in enumerate(keep) for b in keep[u + 1:]], np.int64)
    ib = np.array([b for u, a in enumerate(keep) for b in keep[u + 1:]], np.int64)
    mode = "soft" if soft else "hard"
    info = {"roi": str(roi), "windows": len(ws["windows"]), "windows_used": W,
            "windows_too_few_tokens": int(sum(not w["enough_tokens"] for w in ws["windows"])),
            "windows_outside_region": int(sum(w["enough_tokens"] and not w["enough_area"] for w in ws["windows"])),
            "window_ids": [w["id"] for w in ws["windows"] if w["used"]],
            "ci_reliable": bool(W >= min_ci_windows), "labels_reported": len(keep),
            "labels_with_mass": int((ws["n_all"].sum(0) > 0).sum()), "total_mass": float(total),
            "qi_fits_converged": ws["converged"], "windows_too_few_labels": ws["too_few_labels"],
            "shares": {labels[i]: float(share[i]) for i in keep}}
    rows = []
    P = sup = ci_ok = None
    if len(ia):
        P = pool_pairs(O, E, n, ia, ib, min_points=min_points, n_boot=n_boot, seed=seed)
        obs, exp = P["O_sym"] / 2.0, P["E_sym"] / 2.0
        sup = (obs >= min_o) & (exp >= min_e) & (P["n_windows"] >= min_windows)
        ci_ok = P["n_windows"] >= min_ci_windows
        l2 = _log2(P["fold"])
        for bi, band in enumerate(bands):
            rows.append(pd.DataFrame({
                "roi": str(roi), "a": [labels[i] for i in ia], "b": [labels[i] for i in ib],
                "radius": band["label"], "band": band["band"], "r_in": band["r_in"], "r_out": band["r_out"],
                "obs": obs[bi], "exp": exp[bi], "fold": P["fold"][bi], "log2fold": l2[bi], "ci_lo": P["ci_lo"][bi],
                "ci_hi": P["ci_hi"][bi], "n_windows": P["n_windows"][bi].astype(int), "windows_used": W,
                "supported": sup[bi].astype(int), "ci_reliable": ci_ok[bi].astype(int),
                "share_a": share[ia], "share_b": share[ib], "mode": mode, "expect": expect}))
    own = None
    pair_cols = PAIR_COLS
    if self_null:
        pair_cols = PAIR_COLS + ["null"]
        info["self_null"] = self_null
        for r in rows:
            r["null"] = expect
    if self_null and len(keep):
        kk = np.asarray(keep, np.int64)
        fitted = E.reshape(W, len(bands), -1).sum(-1) > 0         # the windows where the cross-label null was fitted
        Es = np.zeros_like(E)
        Es[:, :, kk, kk] = np.where(fitted[:, :, None], ws["E_self"][:, :, kk], 0.0)
        # the same pooling and the same bootstrap draws as the cross-label rows (boot_multipliers of this seed)
        PS = pool_pairs(O, Es, n, kk, kk, min_points=min_points, n_boot=n_boot, seed=seed)
        obs_s, exp_s = PS["O_sym"] / 2.0, PS["E_sym"] / 2.0       # O_aa and E_aa: ordered pairs of pixels
        sup_s = (obs_s >= min_o) & (exp_s >= min_e) & (PS["n_windows"] >= min_windows)
        ci_s = PS["n_windows"] >= min_ci_windows
        l2s = _log2(PS["fold"])
        own = {"null": self_null, "pooled": PS, "sup": sup_s, "ci_ok": ci_s}
        for bi, band in enumerate(bands):
            rows.append(pd.DataFrame({
                "roi": str(roi), "a": [labels[i] for i in kk], "b": [labels[i] for i in kk],
                "radius": band["label"], "band": band["band"], "r_in": band["r_in"], "r_out": band["r_out"],
                "obs": obs_s[bi], "exp": exp_s[bi], "fold": PS["fold"][bi], "log2fold": l2s[bi],
                "ci_lo": PS["ci_lo"][bi], "ci_hi": PS["ci_hi"][bi], "n_windows": PS["n_windows"][bi].astype(int),
                "windows_used": W, "supported": sup_s[bi].astype(int), "ci_reliable": ci_s[bi].astype(int),
                "share_a": share[kk], "share_b": share[kk], "mode": mode, "expect": expect, "null": self_null}))
    pairs = pd.concat(rows, ignore_index=True)[pair_cols] if rows else pd.DataFrame(columns=pair_cols)
    wtab = None
    if windows_table:
        parts = []
        used = [w for w in ws["windows"] if w["used"]]
        for wi_, w in enumerate(used):
            for bi, band in enumerate(bands):
                if not len(ia):
                    continue
                both = (n[wi_, ia] > 0) & (n[wi_, ib] > 0)
                if not both.any():
                    continue
                a_, b_ = ia[both], ib[both]
                parts.append(pd.DataFrame({
                    "roi": str(roi), "window": w["id"], "x0": w["x0"], "y0": w["y0"], "x1": w["x1"], "y1": w["y1"],
                    "area_in_region": w["area"], "radius": band["label"], "band": band["band"],
                    "a": [labels[i] for i in a_], "b": [labels[i] for i in b_], "n_a": n[wi_, a_], "n_b": n[wi_, b_],
                    "obs": (O[wi_, bi, a_, b_] + O[wi_, bi, b_, a_]) / 2.0,
                    "exp": (E[wi_, bi, a_, b_] + E[wi_, bi, b_, a_]) / 2.0}))
        wtab = pd.concat(parts, ignore_index=True)[WINDOW_COLS] if parts else pd.DataFrame(columns=WINDOW_COLS)
    ctab = None
    if contacts:
        ctab = contacts_table(roi, labels, bands, O, E, n, keep, share, P, ia, ib, sup, ci_ok, expect=expect,
                              mode=mode, min_points=min_points, min_o=min_o, min_e=min_e, min_windows=min_windows,
                              min_ci_windows=min_ci_windows, own=own)
    return pairs, wtab, info, ctab


# ---------------------------------------------------------------------------------------------- calls

def read_pairs(paths):
    """One or several OUT.pairs.tsv (a path, a comma list or a list) -> one table, labels as text."""
    if isinstance(paths, (str, bytes)) or hasattr(paths, "__fspath__"):
        paths = [p for p in str(paths).split(",") if p.strip()]
    frames = []
    for p in paths:
        t = pd.read_csv(p, sep="\t", dtype={"a": str, "b": str, "roi": str, "radius": str})
        miss = [c for c in ("roi", "a", "b", "radius", "fold", "ci_lo", "ci_hi", "n_windows") if c not in t.columns]
        if miss:
            raise ColocInputError(f"{p}: not a table of `cartoagent coloc` (no column {', '.join(miss)})")
        t["radius"] = [band_label(v) for v in t["radius"]]
        frames.append(t)
    if not frames:
        raise ColocInputError("no pairs table given")
    return pd.concat(frames, ignore_index=True)


def _pair_index(t, focus):
    """Rows of a pairs table that involve `focus`, indexed by (roi, radius, partner)."""
    focus = str(focus)
    s = t[(t["a"] == focus) | (t["b"] == focus)].copy()
    first = s["a"] == focus
    s["partner"] = np.where(first, s["b"], s["a"])
    if "share_a" in s.columns:
        s["share_focus"] = np.where(first, s["share_a"], s["share_b"])
        s["share_partner"] = np.where(first, s["share_b"], s["share_a"])
    s = s.drop_duplicates(["roi", "radius", "partner"])
    return s.set_index(["roi", "radius", "partner"])


def count_text(up, dn, T):
    """'9/9 ↑', '5/7 ↓', '2↑1↓/8' or '0/4': regions with a call / testable regions."""
    if up and dn:
        return f"{up}↑{dn}↓/{T}"
    if up:
        return f"{up}/{T} ↑"
    if dn:
        return f"{dn}/{T} ↓"
    return f"0/{T}"


def as_share(value):
    """A replication share as an exact Fraction. Takes a fraction ('2/3', also '4/6'), a decimal ('0.75') or a
    number. A decimal with at least SHARE_MIN_DIGITS digits after the point that is the rounding of a simple
    fraction p/q (q up to SHARE_MAX_DENOMINATOR) to the digits it has is read as p/q: '0.667' and '0.666667' (as
    calls tables of the earlier version stored 2/3) are 2/3. Anything else is kept as typed: '0.666666' is not the
    rounding of 2/3, '0.3' is 3/10, and a two-digit share is a percentage ('0.55' is 55%, not 6/11; '0.67' is 67%).
    Raises ColocInputError."""
    if isinstance(value, Fraction):
        return value
    text = str(value).strip() if value is not None and not isinstance(value, bool) else ""
    if isinstance(value, float):
        text = repr(float(value))       # the shortest text that gives this number: 0.666667, 0.6666666666666666
    try:
        if "/" in text:
            num, _, den = text.partition("/")
            return Fraction(Fraction(num.strip()), Fraction(den.strip()))
        dec = Decimal(text)
        exact = Fraction(dec)
    except (ValueError, ZeroDivisionError, InvalidOperation, TypeError, OverflowError):
        raise ColocInputError(f"'{value}' is not a share: give a fraction (2/3) or a number (0.75)") from None
    if not dec.is_finite():
        raise ColocInputError(f"'{value}' is not a share: give a fraction (2/3) or a number (0.75)")
    if exact.denominator <= SHARE_MAX_DENOMINATOR or -dec.as_tuple().exponent < SHARE_MIN_DIGITS:
        return exact
    # half of the last digit given (at least 1e-12, for a number such as 2 / 3 computed in floating point)
    half_unit = max(Fraction(1, 2) * Fraction(10) ** dec.as_tuple().exponent, Fraction(1, 10 ** 12))
    for q in range(2, SHARE_MAX_DENOMINATOR + 1):
        near = Fraction(round(exact * q), q)
        if abs(near - exact) <= half_unit:
            return near
    return exact


def share_text(share):
    """The text a calls table and a Record store for a share, read back exactly by as_share: '2/3', '0.75', '1'
    (a decimal when the fraction has one, else p/q)."""
    f = as_share(share)
    d = f.denominator
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    if d != 1:
        return f"{f.numerator}/{f.denominator}"
    text = format(Decimal(f.numerator) / Decimal(f.denominator), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def needed(T, share=CALL_SHARE):
    """Regions that must agree among T testable ones: ceil(share x T), with the share as an exact fraction
    (as_share), so 2/3 x 6 is 4 and 2/3 x 9 is 6 whether the share was given as 2/3, 0.667 or 0.666667. The one
    rule `coloc calls` and `plot coloc` both count with."""
    return int(math.ceil(as_share(share) * T)) if T else 0


def is_replicated(up, dn, T, share=CALL_SHARE, min_testable=CALL_MIN_TESTABLE):
    need = needed(T, share)
    return bool(T >= min_testable and ((up >= need and dn == 0) or (dn >= need and up == 0)))


def _log2_of(fold):
    if fold is None or (isinstance(fold, float) and math.isnan(fold)):
        return float("nan")
    return float("-inf") if fold <= 0 else math.log2(fold)


def make_calls(soft, hard, focus, radius, ring=None, min_windows=CALL_MIN_WINDOWS, min_log2=CALL_MIN_LOG2,
               min_share=CALL_MIN_SHARE, share=CALL_SHARE, min_testable=CALL_MIN_TESTABLE, rois=None):
    """Calls of one focus label against every partner, per region, and their replication over regions.
    soft, hard: pairs tables (read_pairs) of the soft and the hard-label run; hard may be None.
    radius: the disk ('15'); ring: the ring ('15-30') or None. Returns (calls, replication) DataFrames."""
    focus, radius = str(focus), band_label(radius)
    ring = band_label(ring) if ring else None
    # a label's pairs with itself (`coloc --self`) are on another scale and get no call
    soft = soft[soft["a"].astype(str) != soft["b"].astype(str)]
    if hard is not None:
        hard = hard[hard["a"].astype(str) != hard["b"].astype(str)]
    S = _pair_index(soft, focus)
    H = _pair_index(hard, focus) if hard is not None and len(hard) else None
    if S.empty:
        raise ColocInputError(f"label {focus} is in no row of the soft pairs table: it was not listed in -k, or it "
                              "is below --report-min-share in every region")
    have = set(S.index.get_level_values("radius"))
    for what, lab in (("--radius", radius), ("--ring", ring)):
        if lab and lab not in have:
            raise ColocInputError(f"{what} {lab}: the pairs table has {', '.join(sorted(have))}")
    roi_order = list(dict.fromkeys(soft["roi"].astype(str))) if rois is None else [str(r) for r in rois]
    disk = S[S.index.get_level_values("radius") == radius]
    partners = sorted(set(disk.index.get_level_values("partner")), key=label_key)
    rows = []

    def get(T, roi, rad, p):
        k = (roi, rad, p)
        return T.loc[k] if T is not None and k in T.index else None

    for p in partners:
        for roi in roi_order:
            r = get(S, roi, radius, p)
            rec = dict.fromkeys(CALL_COLS)
            rec.update(focus=focus, partner=p, roi=roi, radius=radius, ring=ring, min_testable=int(min_testable),
                       replication_share=share_text(share), testable=False, clear=False, ring_call="")
            if r is None or pd.isna(r["fold"]):
                rec.update(status="not estimated", call="absent", reason="no_row")
                rows.append(rec)
                continue
            fold, lo, hi = float(r["fold"]), float(r["ci_lo"]), float(r["ci_hi"])
            l2 = _log2_of(fold)
            sup = bool(int(r["supported"])) if "supported" in r.index and pd.notna(r["supported"]) else True
            sf = float(r["share_focus"]) if "share_focus" in r.index else float("nan")
            sp = float(r["share_partner"]) if "share_partner" in r.index else float("nan")
            rec.update(fold=fold, log2fold=l2, ci_lo=lo, ci_hi=hi, n_windows=int(r["n_windows"]), supported=int(sup),
                       share_focus=sf, share_partner=sp)
            h = get(H, roi, radius, p)      # a hard row without a fold is still a hard row (its sign never agrees)
            if h is not None:
                rec.update(hard_fold=float(h["fold"]), hard_log2fold=_log2_of(float(h["fold"])))
            if ring:
                g = get(S, roi, ring, p)
                if g is not None:
                    rec.update(ring_fold=float(g["fold"]), ring_ci_lo=float(g["ci_lo"]),
                               ring_ci_hi=float(g["ci_hi"]), ring_n_windows=int(g["n_windows"]))
            if sp < min_share:          # the partner is too rare in this region: no estimate is shown
                rec.update(status="not estimated", call="absent", reason=f"partner_rare(<{min_share:g})")
                rows.append(rec)
                continue
            reason = []
            if sf < min_share:
                reason.append(f"focus_rare(<{min_share:g})")
            if not sup:
                reason.append("unsupported")
            if int(r["n_windows"]) < min_windows:
                reason.append(f"few_windows({int(r['n_windows'])})")
            if h is None:
                reason.append("no_hard_row")
            testable = not reason
            sign = 1 if l2 > 0 else -1
            ci_ok = (lo > 1) if sign > 0 else (hi < 1)
            fold_ok = abs(l2) >= min_log2
            hard_ok = h is not None and bool(np.sign(rec["hard_log2fold"]) == sign)
            clear = bool(testable and ci_ok and fold_ok and hard_ok)
            if testable and not clear:
                reason += [t for ok_, t in ((ci_ok, "ci_includes_1"), (fold_ok, f"|log2|<{min_log2:g}"),
                                            (hard_ok, "hard_sign_differs")) if not ok_]
            call = ("up" if sign > 0 else "down") if clear else ("ns" if testable else "untestable")
            ring_call = ""
            if testable and ring and rec["ring_ci_lo"] is not None:
                ring_call = "up" if rec["ring_ci_lo"] > 1 else "down" if rec["ring_ci_hi"] < 1 else "ns"
            rec.update(testable=testable, clear=clear, call=call, ring_call=ring_call, reason=";".join(reason),
                       status="clear" if clear else "testable" if testable else "estimate only")
            rows.append(rec)
    calls = pd.DataFrame(rows, columns=CALL_COLS)
    return calls, replication(calls, share=share, min_testable=min_testable)


def table_share(calls):
    """The replication share a calls table carries (exact: '2/3', or 0.666667 as earlier tables stored it), or the
    default 2/3."""
    if "replication_share" in calls.columns and calls["replication_share"].notna().any():
        return as_share(calls["replication_share"].dropna().iloc[0])
    return CALL_SHARE


def replication(calls, share=None, min_testable=None, rois=None):
    """Replication over regions of a calls table (one row per focus and partner). share / min_testable default to
    the values the calls table carries. rois: count only these regions."""
    if share is None:
        share = table_share(calls)
    if min_testable is None:
        min_testable = int(calls["min_testable"].dropna().iloc[0]) if "min_testable" in calls.columns and \
            calls["min_testable"].notna().any() else CALL_MIN_TESTABLE
    c = calls if rois is None else calls[calls["roi"].astype(str).isin([str(r) for r in rois])]
    out = []
    for (focus, partner), g in c.groupby(["focus", "partner"], sort=False):
        t = g[g["testable"].astype(bool)]
        T = len(t)
        up, dn = int((t["call"] == "up").sum()), int((t["call"] == "down").sum())
        rep = is_replicated(up, dn, T, share, min_testable)
        if rep:
            verdict = "replicated_up" if up else "replicated_down"
        elif up and dn:
            verdict = "conflicting"
        elif up or dn:
            verdict = "partial_up" if up else "partial_down"
        else:
            verdict = "none" if T else "untestable"
        rup, rdn = int((t["ring_call"] == "up").sum()), int((t["ring_call"] == "down").sum())
        has_ring = g["ring"].notna().any() and bool(str(g["ring"].dropna().iloc[0]))
        lf = pd.to_numeric(t["log2fold"], errors="coerce")
        rf = pd.to_numeric(t["ring_fold"], errors="coerce") if has_ring else pd.Series(dtype=float)
        cells = []
        for x in g.itertuples(index=False):
            if x.fold is None or pd.isna(x.fold):
                cells.append(f"{x.roi}:-")
                continue
            mark = {"up": "+", "down": "-", "ns": "ns", "untestable": "?", "absent": "-"}.get(x.call, "?")
            cells.append(f"{x.roi}:x{x.fold:.2f}[{x.ci_lo:.2f},{x.ci_hi:.2f}]{mark}")
        out.append({
            "focus": focus, "partner": partner, "radius": g["radius"].iloc[0],
            "n_rois_with_row": int(pd.to_numeric(g["fold"], errors="coerce").notna().sum()), "n_testable": T,
            "n_clear_up": up, "n_clear_down": dn, "needed": needed(T, share), "replicated": rep,
            "direction": "up" if up and not dn else "down" if dn and not up else "",
            "verdict": verdict,
            "median_fold_testable": float(2 ** lf.median()) if T else float("nan"),
            "min_fold_testable": float(pd.to_numeric(t["fold"]).min()) if T else float("nan"),
            "max_fold_testable": float(pd.to_numeric(t["fold"]).max()) if T else float("nan"),
            "disk_text": count_text(up, dn, T),
            "ring": g["ring"].dropna().iloc[0] if has_ring else None,
            "ring_n_up": rup if has_ring else None, "ring_n_down": rdn if has_ring else None,
            "ring_replicated": is_replicated(rup, rdn, T, share, min_testable) if has_ring else None,
            "ring_direction": ("up" if rup and not rdn else "down" if rdn and not rup else "") if has_ring else None,
            "ring_median_fold": float(rf.median()) if has_ring and T and rf.notna().any() else float("nan"),
            "ring_text": count_text(rup, rdn, T) if has_ring else None,
            "per_roi": " ".join(cells)})
    return pd.DataFrame(out, columns=REPLICATION_COLS)


# ---------------------------------------------------------------------------------------------- figure table

def parse_groups(spec):
    """'replicated:93,76;not replicated:24,2' -> [(header, [partner, ...])]."""
    out = []
    for part in str(spec or "").split(";"):
        if not part.strip():
            continue
        name, sep, body = part.partition(":")
        items = [t.strip() for t in body.split(",") if t.strip()]
        if not sep or not name.strip() or not items:
            raise ColocInputError(f"--groups '{part.strip()}': write 'HEADER:K,K;HEADER:K,K'")
        out.append((name.strip(), items))
    return out


def grid_table(calls, focus=None, rows=None, cols=None, groups=None):
    """What `plot coloc` draws: (cells, summary, row groups, columns, focus).
    cells: the calls rows of the shown partners and regions, with `row`, `col` and `group`;
    summary: one row per shown partner with the 'clear / testable' counts over the SHOWN regions;
    row groups: [(header or None, [partner])]."""
    c = calls.copy()
    for col in ("focus", "partner", "roi"):
        c[col] = c[col].astype(str)
    foci = list(dict.fromkeys(c["focus"]))
    if focus is None:
        if len(foci) != 1:
            raise ColocInputError(f"the calls table holds several focus labels ({', '.join(foci)}): give --focus")
        focus = foci[0]
    c = c[c["focus"] == str(focus)]
    if c.empty:
        raise ColocInputError(f"--focus {focus}: the calls table has focus {', '.join(foci)}")
    all_rois = list(dict.fromkeys(c["roi"]))
    all_partners = list(dict.fromkeys(c["partner"]))
    cols = [str(v) for v in cols] if cols else all_rois
    bad = [v for v in cols if v not in all_rois]
    if bad:
        raise ColocInputError(f"--cols: no region {', '.join(bad)} in the calls table (it has {', '.join(all_rois)})")
    if groups:
        row_groups = [(h, [str(p) for p in ps]) for h, ps in groups]
        if rows:
            raise ColocInputError("give --rows or --groups, not both (--groups also sets the row order)")
    else:
        row_groups = [(None, [str(p) for p in rows] if rows else all_partners)]
    shown = [p for _, ps in row_groups for p in ps]
    bad = [p for p in shown if p not in all_partners]
    if bad:
        raise ColocInputError(f"no partner {', '.join(bad)} in the calls table (it has {', '.join(all_partners)})")
    if len(set(shown)) != len(shown):
        raise ColocInputError("a partner is listed twice in --rows / --groups")
    c = c[c["partner"].isin(shown) & c["roi"].isin(cols)].copy()
    group_of = {p: h for h, ps in row_groups for p in ps}
    c["row"] = c["partner"].map({p: i for i, p in enumerate(shown)})
    c["col"] = c["roi"].map({r: j for j, r in enumerate(cols)})
    c["group"] = c["partner"].map(group_of)
    c = c.sort_values(["row", "col"]).reset_index(drop=True)
    rep = replication(c, rois=cols)
    rep["row"] = rep["partner"].astype(str).map({p: i for i, p in enumerate(shown)})
    rep["group"] = rep["partner"].astype(str).map(group_of)
    return c, rep.sort_values("row").reset_index(drop=True), row_groups, cols, str(focus)
