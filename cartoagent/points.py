"""Jittered molecule points and their pixel rasterisation (`draw molecules`).

Binned platforms (Visium HD: one record = (2 µm bin, gene, count) at the bin centre) put every
molecule of a bin on one coordinate, so 0.5 µm/px maps are sparse dots on a 2 µm lattice. For
display, each record is expanded into `count` points (one per UMI) and every point is moved by a
uniform offset in [-J, +J) µm on x and y. The offset is a hash of (x, y, gene, occurrence, seed):

- x, y quantized to 0.01 µm (int64), gene = crc32 of its name, occurrence = 0..n-1 over the points
  of all records with that same (x, y, gene) key in table order (a record split across tiles keeps
  distinct points), seed = --seed;
- mixed with splitmix64; the top 53 bits give u in [0, 1) for x, a second round for y.

So a molecule jitters the same way in every frame, layer, run and machine (no RNG state), and reruns
are byte-identical. The key is the molecule's coordinates as the genes PMTiles store them (quantized
to ~0.04 µm by the PMTiles encoding); a table with other coordinates for the same molecules (e.g. raw
FICTURE2 outputs) gives unrelated offsets. The jitter is a display device only; statistics never see it.

Pixel rule (rasterise_labels): every point falls in pixel (floor((x - xmin) / s), floor((y - ymin) / s))
of the frame. A pixel takes the label with the most points; ties go to the highest summed P1, then the
smallest label. Pixels whose points are all unlabelled (K < 0) are reported separately. No colours are
averaged.

Disc rule (paint_discs, `--point-um D`): every point is a filled disc of diameter D µm centred at its
exact (sub-pixel) jittered position; pixel (i, j) belongs to the disc when its centre (i + 0.5, j + 0.5)
lies within D / 2 of the point (a disc smaller than a pixel still paints the pixel holding its centre).
Discs are painted over a background colour in painter order = ascending point hash (the same splitmix64
value that gives the jitter, then x, y): the order is a function of the molecule only, so overlaps are
not biased by label or table order and reruns are byte-identical. Each pixel shows the last disc
covering it; no colours are averaged.
"""

import zlib

import numpy as np

QUANT = 100.0          # 0.01 µm hash grid for x, y
CHUNK = 4_000_000      # records per vectorised chunk (bounds the float64 temporaries)
STAMP_CHUNK = 8_000_000   # disc stamps (points x kernel pixels) per vectorised chunk
MAX_STAMPS = 1_500_000_000  # guard: points x kernel pixels of one disc map (~1 min, bounded memory per chunk)
EDGE_DIM = 0.55        # --point-edge: rim colour = fill colour x EDGE_DIM
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)
_GOLD = np.uint64(0x9E3779B97F4A7C15)


def splitmix64(z):
    """splitmix64 finaliser on a uint64 array (wrapping arithmetic)."""
    z = np.asarray(z, dtype=np.uint64)
    with np.errstate(over="ignore"):
        z = z + _GOLD
        z = (z ^ (z >> np.uint64(30))) * _M1
        z = (z ^ (z >> np.uint64(27))) * _M2
    return z ^ (z >> np.uint64(31))


def gene_hashes(names):
    """crc32 of each gene name (stable across tables, unlike category codes) as uint64."""
    return np.array([zlib.crc32(str(g).encode()) for g in names], dtype=np.uint64)


def record_keys(x, y, ghash):
    """uint64 key per record from (x, y at 0.01 µm, gene hash)."""
    xq = np.rint(np.asarray(x, dtype=np.float64) * QUANT).astype(np.int64).view(np.uint64)
    yq = np.rint(np.asarray(y, dtype=np.float64) * QUANT).astype(np.int64).view(np.uint64)
    return splitmix64(xq ^ splitmix64(yq ^ splitmix64(np.asarray(ghash, dtype=np.uint64))))


def record_offsets(keys, n):
    """Occurrence of each record's first point among the points of earlier records with the same key
    (0 for unique keys). n: points per record."""
    keys = np.asarray(keys)
    off = np.zeros(len(keys), dtype=np.int64)
    if len(keys) < 2:
        return off
    sk = np.sort(keys)                     # fast check first: most tables have no repeated key
    if not (sk[1:] == sk[:-1]).any():
        return off
    order = np.argsort(keys, kind="stable")
    ks = keys[order]
    dup = np.flatnonzero(ks[1:] == ks[:-1]) + 1
    if not len(dup):
        return off
    cs = np.cumsum(np.asarray(n, dtype=np.int64)[order])
    start = np.r_[0, np.flatnonzero(ks[1:] != ks[:-1]) + 1]     # first sorted row of each key group
    grp = np.repeat(np.arange(len(start)), np.diff(np.r_[start, len(ks)]))
    before = cs - np.asarray(n, dtype=np.int64)[order]          # points of earlier rows, all keys
    off[order] = before - before[start][grp]
    return off


def point_hash(keys, occ, seed):
    """uint64 hash per point from the record key, the point's occurrence and the seed (jitter and painter order)."""
    return splitmix64(np.asarray(keys, dtype=np.uint64) ^ splitmix64(
        np.asarray(occ, dtype=np.int64).view(np.uint64) ^ splitmix64(np.uint64(int(seed) & (2**64 - 1)))))


def jitter_offsets(keys, occ, seed, amp, h=None):
    """(dx, dy) uniform in [-amp, amp) µm from the record key, the point's occurrence and the seed
    (h: point_hash of them, if already computed)."""
    h = point_hash(keys, occ, seed) if h is None else h
    h2 = splitmix64(h)
    scale = 2.0 ** -53
    ux = (h >> np.uint64(11)).astype(np.float64) * scale
    uy = (h2 >> np.uint64(11)).astype(np.float64) * scale
    return (2.0 * ux - 1.0) * amp, (2.0 * uy - 1.0) * amp


def expand_points(x, y, gene_hash, n, frame, amp=0.8, seed=0, chunk=CHUNK, exact=False, margin=0.0):
    """Points of the records (n[i] points each, 1 = no expansion), jittered by +-amp µm, as pixel ids
    of `frame` (anything with xmin, ymin, scale, width, height). Returns (rec, pix): the record index
    and the pixel id (row * width + col) of every point that lands inside the frame, in record order.
    exact=True (disc rendering): returns (rec, pix, fx, fy, h) for every point within `margin` pixels of
    the frame, with fx, fy its exact position in pixel units ((x - xmin) / scale, float64), h its point_hash
    (painter order) and pix = -1 for points whose centre is outside the frame."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    n = np.asarray(n, dtype=np.int64)
    keys = record_keys(x, y, gene_hash)
    off = record_offsets(keys, n)
    W, H, s = int(frame.width), int(frame.height), float(frame.scale)
    rdt = np.int32 if len(x) < 2**31 else np.int64        # compact per-point arrays (~30M points: 240 MB)
    pdt = np.int32 if W * H < 2**31 else np.int64
    recs, pixs, fxs, fys, hs = [], [], [], [], []
    for a in range(0, len(x), chunk):
        b = min(len(x), a + chunk)
        rec = np.repeat(np.arange(a, b, dtype=np.int64), n[a:b])
        if not len(rec):
            continue
        # occurrence of each point within its record, plus the record's offset among same-key records
        first = np.cumsum(n[a:b]) - n[a:b]
        occ = np.arange(len(rec), dtype=np.int64) - np.repeat(first, n[a:b]) + off[rec]
        h = point_hash(keys[rec], occ, seed) if (exact or amp > 0) else None
        if amp > 0:
            dx, dy = jitter_offsets(keys[rec], occ, seed, amp, h=h)
            fx = (x[rec] + dx - frame.xmin) / s
            fy = (y[rec] + dy - frame.ymin) / s
        else:
            fx = (x[rec] - frame.xmin) / s
            fy = (y[rec] - frame.ymin) / s
        px, py = np.floor(fx), np.floor(fy)
        inside = (px >= 0) & (px < W) & (py >= 0) & (py < H)
        if exact:
            ok = (fx >= -margin) & (fx < W + margin) & (fy >= -margin) & (fy < H + margin)
            pid = np.where(inside, py * W + px, -1)[ok].astype(np.int64)
            recs.append(rec[ok].astype(rdt))
            pixs.append(pid)
            fxs.append(fx[ok])
            fys.append(fy[ok])
            hs.append(h[ok])
            continue
        ok = inside
        recs.append(rec[ok].astype(rdt))
        pixs.append((py[ok].astype(np.int64) * W + px[ok].astype(np.int64)).astype(pdt))
    if exact:
        if not recs:
            z = np.zeros(0)
            return np.zeros(0, dtype=rdt), np.zeros(0, dtype=np.int64), z, z, np.zeros(0, dtype=np.uint64)
        return tuple(np.concatenate(v) for v in (recs, pixs, fxs, fys, hs))
    if not recs:
        return np.zeros(0, dtype=rdt), np.zeros(0, dtype=pdt)
    return np.concatenate(recs), np.concatenate(pixs)


def density(pix, npix):
    """Points per pixel (int64 array of length npix)."""
    return np.bincount(pix, minlength=npix)


def rasterise_labels(pix, k, p, npix):
    """Majority label per pixel. pix: pixel id per point, k: label (< 0 = unlabelled), p: weight for
    ties (summed per pixel and label; may be all 0). Returns (label, n_label, unlabelled): label per
    pixel (-1 = no labelled point), its point count, and a mask of pixels with only unlabelled points.
    One sort of (pixel, label) keys, then linear passes: score = n * C + summed P with C > any summed
    P orders by count first, then by P; the first group reaching the pixel's maximum is the smallest label."""
    pix = np.asarray(pix, dtype=np.int64)
    k = np.asarray(k, dtype=np.int64)
    lab = k >= 0
    any_pt = np.bincount(pix, minlength=npix) > 0
    out = np.full(npix, -1, dtype=np.int64)
    cnt = np.zeros(npix, dtype=np.int64)
    if lab.any():
        kmax = int(k[lab].max()) + 1
        key = pix[lab] * kmax + k[lab]
        order = np.argsort(key)            # ties only between equal keys: any order gives the same groups
        ks = key[order]
        start = np.r_[0, np.flatnonzero(ks[1:] != ks[:-1]) + 1]
        n = np.diff(np.r_[start, len(ks)])
        psum = np.add.reduceat(np.asarray(p, dtype=np.float64)[lab][order], start)
        gpix, glab = np.divmod(ks[start], kmax)
        del key, order, ks
        score = n * (float(psum.max()) + 1.0) + psum
        seg = np.r_[0, np.flatnonzero(gpix[1:] != gpix[:-1]) + 1]       # groups of one pixel, labels ascending
        segmax = np.maximum.reduceat(score, seg)
        sid = np.repeat(np.arange(len(seg)), np.diff(np.r_[seg, len(gpix)]))
        cand = np.flatnonzero(score == segmax[sid])
        first = cand[np.r_[True, sid[cand[1:]] != sid[cand[:-1]]]]
        out[gpix[first]] = glab[first]
        cnt[gpix[first]] = n[first]
    return out, cnt, any_pt & (out < 0)


def disc_kernel(radius_px):
    """(di, dj) offsets of every pixel that a disc of radius `radius_px` (pixel units) centred anywhere in
    pixel (0, 0) can reach: |offset| - 0.5 per axis (closest approach of a pixel centre) within the radius."""
    R = int(np.ceil(radius_px)) + 1
    d = np.arange(-R, R + 1)
    di, dj = np.meshgrid(d, d, indexing="xy")
    near = np.maximum(np.abs(di) - 0.5, 0) ** 2 + np.maximum(np.abs(dj) - 0.5, 0) ** 2 <= radius_px ** 2
    return di[near].ravel().astype(np.int64), dj[near].ravel().astype(np.int64)


def painter_order(h, fx, fy):
    """Painter order of points: ascending hash, then x, y (a function of the molecules, not of table order)."""
    return np.lexsort((np.asarray(fy), np.asarray(fx), np.asarray(h, dtype=np.uint64)))


def paint_discs(fx, fy, rgb, order, width, height, diameter_px, background=(0, 0, 0), edge_px=0.0,
                edge_dim=EDGE_DIM, max_stamps=MAX_STAMPS, chunk=STAMP_CHUNK):
    """RGB image (height, width, 3) uint8: filled discs of diameter `diameter_px` centred at (fx, fy) (pixel
    units: pixel i covers [i, i + 1)), colour rgb (n x 3 uint8), painted over `background` in `order`
    (painter_order; later discs cover earlier ones). A pixel belongs to a disc when its centre is within the
    radius of the point; the pixel holding the point itself is always painted. edge_px > 0: pixels of the
    disc within edge_px of its rim take colour x edge_dim. Returns (image, stats)."""
    W, H = int(width), int(height)
    r = float(diameter_px) / 2.0
    di, dj = disc_kernel(r)
    n = len(order)
    if n * len(di) > max_stamps:
        raise ValueError(f"{n} points x {len(di)} kernel pixels = {n * len(di):.3g} stamps exceeds {max_stamps:.3g}")
    fx = np.asarray(fx, dtype=np.float64)[order]
    fy = np.asarray(fy, dtype=np.float64)[order]
    top = np.full(W * H, -1, dtype=np.int64)          # winning painter rank * 2 + rim flag per pixel
    per = max(1, chunk // max(1, len(di)))
    r2, inner2 = r * r, max(r - float(edge_px), 0.0) ** 2
    for a in range(0, n, per):
        b = min(n, a + per)
        cx, cy = np.floor(fx[a:b]), np.floor(fy[a:b])
        ii = cx.astype(np.int64)[:, None] + di[None, :]
        jj = cy.astype(np.int64)[:, None] + dj[None, :]
        d2 = (ii + 0.5 - fx[a:b, None]) ** 2 + (jj + 0.5 - fy[a:b, None]) ** 2
        on = (d2 <= r2) | ((di == 0) & (dj == 0))[None, :]
        on &= (ii >= 0) & (ii < W) & (jj >= 0) & (jj < H)
        rank = np.broadcast_to(np.arange(a, b, dtype=np.int64)[:, None], on.shape)[on]
        val = rank * 2 + ((d2[on] > inner2) if edge_px > 0 else 0)
        pid = jj[on] * W + ii[on]
        # later ranks win; within the chunk the flattened order is by rank, so keep each pixel's last stamp
        u, last = np.unique(pid[::-1], return_index=True)
        top[u] = val[len(pid) - 1 - last]
    img = np.empty((W * H, 3), dtype=np.uint8)
    img[:] = np.asarray(background, dtype=np.uint8)
    hit = top >= 0
    col = np.asarray(rgb, dtype=np.uint8)[order][top[hit] // 2]
    if edge_px > 0:
        rim = (top[hit] % 2) == 1
        col[rim] = np.rint(col[rim] * float(edge_dim)).astype(np.uint8)
    img[hit] = col
    return img.reshape(H, W, 3), {"n_stamps": int(n * len(di)), "kernel_px": int(len(di)),
                                  "n_pixels_painted": int(hit.sum())}
