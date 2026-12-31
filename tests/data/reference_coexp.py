#!/usr/bin/env python3
"""Molecule-radius co-occurrence of genes and/or programs from punkst `cooccurrence` (standalone module).

Pure module: stdlib + numpy + pandas, no package imports, so it also runs as a script
(`python reference_coexp.py run --molecules M.tsv ...` on an extracted molecule table). In the earlier analysis code
(not distributed) a thin command wrapper resolved the dataset, ROI and decode and called `run_coexp`.

Subcommands
  run      tokens -> punkst `pts2tiles` + `cooccurrence` per window and radius (+ one whole-region run per radius)
           -> observed / expected tables, window bootstrap, spectrum summary.
  summary  print the top pairs and the spectrum rows of a finished run.

Tokens (what a point is)
  genes    one point per record of each listed gene (Xenium / CosMx: one molecule). A record with count c > 1 (Visium
           HD: one gene in one 2 um bin, c UMIs) stays ONE point: expanding it into c points at one place would add
           c(c-1) same-gene pairs at distance 0 (UMI multiplicity, not spatial clustering). Records with count > 1
           are counted in the provenance and logged. --gene-other token adds every unlisted gene's records as one
           'other' gene token (background: the null is then the whole transcriptome, not just the listed genes;
           costly at large radii, as every molecule of the region becomes a point); default drop.
  factors  one point per raster pixel of --pixel-um (default 2 um) at the pixel centre: the top-k posterior
           probabilities of the molecules in the pixel are summed per program (times the molecule count), the
           argmax is the pixel's hard label (ties: lowest id). Listed programs keep their id; the others become one
           'other' token (--other token, default) or are dropped (--other drop). Why pixels and not molecules: a
           region of 10 M molecules gives about 0.4 M pixels at 2 um, which keeps the punkst runs at 20-50 um
           tractable, and every molecule of a pixel would carry nearly the same smoothed posterior anyway.
  mixed    genes and factors in one run: tokens 'g:<gene>' and 'f:<id>' (classes g and f), so gene x program
           pairs come out too. Expectations never mix classes (below).

Windows (replicates) and the whole-region run
  Square windows of --window-um (default 250) on the absolute grid floor(x / W), floor(y / W) tile the region.
  The tokens are tiled once with `pts2tiles --tile-size W`, so one window = one punkst tile, and each window x
  radius is one `cooccurrence --bounding-boxes x0 y0 x1 y1` run (rectangle = the tile; punkst rectangles are
  half-open [x0, x1) x [y0, y1), as is floor()). Only the window's points enter the kd-tree, so pairs across window
  edges are NOT counted; that is consistent with expectations computed from the window's own composition. Points
  near a window edge have truncated neighbourhoods; E below uses the observed neighbour counts of the a-points, so
  this lowers O and E alike. Windows with fewer than --min-window-tokens (>= 2) tokens, or with less than
  --min-window-area (default 0.1) x W^2 of their area inside the region (slivers that only hold tokens rounded or
  pixel-centred just past the edge), are not run (marginals: run = 0).
  The whole-region run ('roi') uses shifted coordinates and one tile larger than the region, so no pair is lost
  at tile edges; its O / E (composition of the whole region) are reported next to the window-pooled values.

Statistics (window w, radius r, labels a, b; class(b) = genes or programs)
  punkst C_ab(w, r) = number of ordered (i, j) with label(i) = a, label(j) = b and |x_i - x_j| < r (strict),
  including i = j (every point counts itself at distance 0). C is symmetric.
  n_a        points of label a in w;  N_k = sum of n_c over labels c of class k.
  O_ab       C_ab for a != b;  O_aa = C_aa - n_a (self pairs removed).
  T_a,k      all non-self neighbours of a-points that are of class k = sum_{c in k} O_ac (a-a pairs INCLUDED when
             a is in class k).
  E_ab       T_a,k * (n_b - [a == b]) / (N_k - [a in class k]),  k = class(b)
             = (neighbours of a-points in b's class) x (b's share of the other points of that class): the
             neighbourhood ratio p(b | within r of an a) / p(b). Same class: unbiased under the full permutation
             of the labels within the class and window (E[T_a,k] = P_k n_a / N_k, P_k = non-self neighbour pairs
             of the class). Gene x program (a not in k): exact under permuting the labels of class k. It scales
             with how dense a's own neighbourhoods are, so a label sitting in dense tissue does not look enriched
             with everything. Not symmetric: E_ab != E_ba (as in `ma cooc`). Over a row, sum_{b in k} E_ab =
             sum_{b in k} O_ab: within a class the OE of a's partners, a itself included, average to 1 (weighted by
             E), i.e. it measures what a's neighbourhood is made of relative to the class composition. With few
             labels (and no --gene-other background) that composition is the listed labels only.
  E_perm     full-permutation null (labels shuffled within window and class, a's neighbourhood not conditioned
             on): same class P_k n_a (n_b - [a == b]) / (N_k (N_k - 1)); across classes P_gk n_a n_b / (N_g N_k),
             P_gk = gene-program neighbour pairs. Symmetric; reported as E_perm / log2oe_perm (no interval).
  oe         sum_w O / sum_w E over the windows (Mantel-Haenszel style: expectations stay within window);
             log2oe = log2(oe); lOE = log2((O + 5) / (E + 5)) with pooled O, E (ranks pairs, damps small counts).
  ci_lo/hi   95% percentile bootstrap over windows (resample windows with replacement, --boot 1000, --seed 1, the
             same draws for every radius and pair), on the log2 OE scale. Windows are adjacent tiles, spatially
             autocorrelated, not independent replicates: the interval is approximate and optimistic, and with few
             windows it is about the min / max of the per-window ratios. ci_reliable = n_windows >=
             --min-ci-windows (8); do not quote intervals with ci_reliable = 0.
  n_windows  windows where both labels have >= --min-points (10) points and E > 0; frac_windows_oe_gt1 = share of
             them with O / E > 1 (direction consistency). A diagnostic count only: O, E, oe and the bootstrap pool
             ALL used windows, including those where a label has < 10 points, so for a rare label the pooled
             value can rest partly on points outside the n_windows windows (check PREFIX.windows.tsv.gz).
  supported  O >= --min-o (20), E >= --min-e (10) and n_windows >= --min-windows (3): enough counts to read the
             ratio; it says nothing about the interval.
  log2oe_sym symmetric pair value log2((O_ab + O_ba) / (E_ab + E_ba)) (ci_sym_lo/hi, same bootstrap).
  log2oe_rel_rmax  log2oe(r) - log2oe(largest radius): excess at r beyond the regional association at the
             largest radius ("local excess"; E already removes the window composition).
  roi        O_roi, E_roi, log2oe_roi: the same formulas on the whole-region run (one composition, no edge loss).

Spectrum (--order NAME=l1,l2,l3,...; repeatable)
  For each order and radius, every unordered pair of listed labels gets step = |i - j| and the symmetric value
  (--spectrum-stat log2oe, or lOE). Rows: step_median (median over the pairs at that step), contrast_step1_vs_rest
  (median at step 1 minus median at steps >= 2; > 0 = neighbours co-occur more than non-neighbours), spearman (rho
  of pair value vs step; < 0 = co-occurrence falls along the order). Intervals: the same window bootstrap;
  ci_reliable = every pair of the row has >= --min-ci-windows windows.

Outputs (PREFIX = --out)
  PREFIX.pairs.tsv            radius a b name_a name_b class_a class_b order step n_a n_b O E oe log2oe ci_lo ci_hi
                              ci_reliable lOE log2oe_sym ci_sym_lo ci_sym_hi n_windows frac_windows_oe_gt1
                              supported log2oe_rel_rmax E_perm log2oe_perm O_roi E_roi log2oe_roi
  PREFIX.windows.tsv.gz       window x0 y0 x1 y1 radius a b n_a n_b N_class O E oe used
  PREFIX.marginals.tsv        scope window x0 y0 x1 y1 area_um2 label name class n_points share_of_class
                              mean_top1_frac run   (mean_top1_frac per window for window rows)
  PREFIX.spectrum.tsv         order stat radius kind step n_pairs n_supported value ci_lo ci_hi ci_reliable
                              n_boot_valid pairs
  PREFIX.runtime.tsv          scope radius step wall_s max_rss_mb exit cmd   (max_rss_mb: the punkst child's own
                              peak, VmHWM sampled from /proc every <= 0.1 s, a lower bound; NA when the run ended
                              before the first sample or off Linux)
  PREFIX.coexp.provenance.json  options, inputs (md5, size), punkst path and commit, label dictionary, checks
  PREFIX.tokens.tsv.gz        (--keep-tokens) x y token class window
  PREFIX.raw/                 punkst outputs per run: <scope>.r<r>.marginals.tsv and .mtx.tsv or .dense.tsv (punkst
                              writes the dense form when more than 40% of the label x label cells are non-zero);
                              labels.tsv; run.key (tokens md5, window size, labels: --reuse only keeps finished
                              runs whose key matches, otherwise every run is redone)
  Work files go to a fresh run-owned directory <name>.coexp-work.XXXX next to PREFIX (or in --work D), removed
  at the end, also on failure, unless --keep-work; --work D itself is never removed.

Exit codes of the script: 0 ok, 4 input error (fix the options), 5 punkst failed or a count check failed.
"""

import argparse
import gzip
import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

if __name__ == "__main__":      # run as a script (or through a symlink): keep sibling modules off sys.path
    _here = os.path.dirname(os.path.realpath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.realpath(p or os.getcwd()) != _here]

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

VERSION = "coexp.1"
RADII = (3.0, 5.0, 10.0, 20.0, 50.0)
WINDOW_UM = 250.0
PIXEL_UM = 2.0
PSEUDO = 5.0
MIN_O, MIN_E, MIN_WINDOWS, MIN_POINTS = 20.0, 10.0, 3, 10
MIN_WINDOW_TOKENS = 20
MIN_WINDOW_AREA = 0.1         # fraction of W^2 inside the region
MIN_CI_WINDOWS = 8
N_BOOT, SEED = 1000, 1
OTHER = "other"
DIGITS = 2                    # decimals of token coordinates (window assignment uses the rounded values)
MD5_MAX_BYTES = 1 << 30       # inputs larger than this get size + mtime only
STATS = ("log2oe", "lOE")
EXIT_INPUT, EXIT_TOOL = 4, 5


class CoexpError(RuntimeError):
    """An external command failed or a consistency check of its output failed."""


class CoexpInputError(CoexpError):
    """An option or input is unusable (fix the call, not the tool)."""


def log(msg):
    print(f"[coexp] {msg}", file=sys.stderr, flush=True)


def validate_options(radii=RADII, window_um=WINDOW_UM, pixel_um=PIXEL_UM, min_window_tokens=MIN_WINDOW_TOKENS,
                     min_window_area=MIN_WINDOW_AREA, n_boot=N_BOOT, other="token", gene_other="drop"):
    """Cheap option checks (raise CoexpInputError); the command wrapper calls this before any extraction."""
    radii = [float(r) for r in (radii or [])]
    if not radii or min(radii) <= 0 or not all(math.isfinite(r) for r in radii):
        raise CoexpInputError("--radii must be positive numbers")
    if not (window_um and float(window_um) > 0 and float(window_um) == int(float(window_um))):
        raise CoexpInputError(f"--window-um must be a positive integer (punkst tile sizes are integers), "
                              f"not {window_um}")
    if not (pixel_um and float(pixel_um) > 0):
        raise CoexpInputError(f"--pixel-um must be > 0, not {pixel_um}")
    if int(min_window_tokens) < 2:
        raise CoexpInputError("--min-window-tokens must be >= 2 (punkst skips windows with fewer than 2 points)")
    if not 0 <= float(min_window_area) <= 1:
        raise CoexpInputError("--min-window-area is a fraction of the window area (0-1)")
    if int(n_boot) < 0:
        raise CoexpInputError("--boot must be >= 0")
    if other not in ("token", "drop"):
        raise CoexpInputError(f"--other must be token or drop, not {other!r}")
    if gene_other not in ("token", "drop"):
        raise CoexpInputError(f"--gene-other must be token or drop, not {gene_other!r}")


# ---------------------------------------------------------------------------------------------- running punkst

def _proc_hwm_kb(pid, name):
    """VmHWM (kB) of a running process from /proc, only once it runs `name` (after exec; before exec a vfork'ed
    child still shows the parent's memory). None if unavailable."""
    try:
        with open(f"/proc/{pid}/status") as f:
            txt = f.read()
    except OSError:
        return None
    nm = hwm = None
    for line in txt.splitlines():
        if line.startswith("Name:"):
            nm = line.split(":", 1)[1].strip()
        elif line.startswith("VmHWM:"):
            hwm = int(line.split()[1])
    return hwm if nm == name[:15] else None


class Runner:
    """Runs external commands, records wall time and the child's own peak RSS (VmHWM sampled from /proc while it
    runs: a lower bound, None when it ended before the first sample; ru_maxrss of wait4 would report the forked
    Python parent's peak). Thread safe."""

    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.records = []
        self._lock = threading.Lock()

    def __call__(self, cmd, scope="", radius="", step="", log_path=None):
        cmd = [str(c) for c in cmd]
        printable = shlex.join(cmd)
        if self.dry_run:
            print(printable)
            with self._lock:
                self.records.append(dict(scope=scope, radius=radius, step=step, wall_s=0.0, max_rss_mb=None, exit=0,
                                         cmd=printable))
            return None
        t0 = time.time()
        name = os.path.basename(cmd[0])
        peak = None
        fh = open(log_path, "w") if log_path else open(os.devnull, "w")
        try:
            try:
                p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
            except OSError as e:
                raise CoexpError(f"cannot run {cmd[0]}: {e}") from e
            dt = 0.005
            while p.poll() is None:
                v = _proc_hwm_kb(p.pid, name)
                if v is not None:
                    peak = v if peak is None else max(peak, v)
                time.sleep(dt)
                dt = min(dt * 2, 0.1)
        finally:
            fh.close()
        rec = dict(scope=scope, radius=radius, step=step, wall_s=round(time.time() - t0, 3),
                   max_rss_mb=None if peak is None else round(peak / 1024.0, 1), exit=p.returncode, cmd=printable)
        with self._lock:
            self.records.append(rec)
        if p.returncode != 0:
            tail = ""
            if log_path and os.path.exists(log_path):
                with open(log_path) as f:
                    tail = "\n".join(f.read().strip().splitlines()[-15:])
            raise CoexpError(f"command failed (exit {p.returncode}): {printable}\n{tail}")
        return rec


def punkst_commit(punkst):
    """git commit of the punkst source tree holding the binary (<tree>/bin/punkst), or None."""
    root = os.path.dirname(os.path.dirname(os.path.realpath(shutil.which(punkst) or punkst)))
    try:
        r = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True)
        d = subprocess.run(["git", "-C", root, "describe", "--tags", "--always"], capture_output=True, text=True)
    except OSError:
        return None
    return {"commit": r.stdout.strip() or None, "describe": d.stdout.strip() or None, "tree": root}


def file_info(path):
    """{'path', 'bytes', 'mtime', 'md5'} (md5 None above MD5_MAX_BYTES or for directories)."""
    try:
        st = os.stat(path)
    except OSError:
        return {"path": str(path), "bytes": None, "md5": None}
    info = {"path": str(path), "bytes": st.st_size,
            "mtime": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)), "md5": None}
    if os.path.isfile(path) and st.st_size <= MD5_MAX_BYTES:
        h = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 22), b""):
                h.update(chunk)
        info["md5"] = h.hexdigest()
    elif os.path.isfile(path):
        info["md5_note"] = f"skipped (> {MD5_MAX_BYTES >> 20} MB)"
    return info


# ---------------------------------------------------------------------------------------------- tokens

def split_list(s):
    if s is None:
        return []
    items = s if isinstance(s, (list, tuple)) else [s]
    return [t.strip() for it in items for t in str(it).split(",") if t.strip()]


def parse_factors(s):
    out = []
    for t in split_list(s):
        if not t.lstrip("-").isdigit() or int(t) < 0:
            raise CoexpInputError(f"--factors: '{t}' is not a program id (non-negative integer)")
        out.append(int(t))
    return list(dict.fromkeys(out))


def gene_tokens(x, y, gene, count, genes, prefix="", other="drop", info=None):
    """Points of the listed genes, ONE per record whatever its count (a count c > 1 is UMI multiplicity in one
    bin, not c separate places). Records with count < 1 are dropped. other='token': the records of every
    unlisted gene become one prefix+'other' token. DataFrame x y token cls. info (dict) gets the record counts."""
    gene = np.asarray(gene).astype(str)
    listed = np.isin(gene, list(genes))
    keep = listed | (other == "token")
    cnt = None if count is None else np.asarray(count)
    if cnt is not None:
        low = keep & (cnt < 1)
        if low.any():
            log(f"{int(low.sum())} gene records with count < 1 dropped")
            keep &= ~low
    n_multi = int((keep & (cnt > 1)).sum()) if cnt is not None else 0
    if n_multi:
        log(f"{n_multi} gene records have count > 1 (binned platform?): each is ONE point (records, not UMIs)")
    tok = np.where(listed[keep], gene[keep], OTHER).astype(object)
    if prefix:
        tok = np.char.add(prefix, tok.astype(str))
    if info is not None:
        info.update(gene_records=int((listed & keep).sum()), gene_records_count_gt1=n_multi,
                    gene_max_count=int(cnt[keep].max()) if cnt is not None and keep.any() else 1,
                    gene_other=other, gene_other_records=int((keep & ~listed).sum()))
    return pd.DataFrame({"x": np.asarray(x, dtype=float)[keep], "y": np.asarray(y, dtype=float)[keep],
                         "token": tok, "cls": "g"})


def factor_tokens(x, y, count, ks, ps, factors, pixel_um=PIXEL_UM, other="token", prefix=""):
    """Hard top-1 program per raster pixel of pixel_um: per pixel, sum count * P over the top-k slots of every
    molecule inside, by program; argmax (ties -> lowest id). Point at the pixel centre. Listed programs keep their
    id, others -> 'other' (other='token') or are dropped (other='drop'). Pixels with no labelled mass are dropped.
    Returns DataFrame x y token cls top1_frac (top-1 mass / labelled mass of the pixel)."""
    if other not in ("token", "drop"):
        raise CoexpInputError(f"--other must be token or drop, not {other!r}")
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ks, ps = np.asarray(ks).reshape(x.size, -1), np.asarray(ps, dtype=float).reshape(x.size, -1)
    n, k = ks.shape
    cnt = np.ones(n) if count is None else np.asarray(count, dtype=float)
    empty = pd.DataFrame({"x": [], "y": [], "token": [], "cls": [], "top1_frac": []})
    if n == 0:
        return empty
    ix = np.floor(x / pixel_um).astype(np.int64)
    iy = np.floor(y / pixel_um).astype(np.int64)
    ix0, iy0 = ix.min(), iy.min()
    ny = int(iy.max() - iy0 + 1)
    pix = (ix - ix0) * ny + (iy - iy0)
    kk = ks.ravel().astype(np.int64)
    mm = (ps * cnt[:, None]).ravel()
    pp = np.repeat(pix, k)
    ok = (kk >= 0) & (mm > 0) & np.isfinite(mm)
    if not ok.any():
        return empty
    g = pd.DataFrame({"pix": pp[ok], "k": kk[ok], "m": mm[ok]}).groupby(["pix", "k"], sort=False)["m"].sum()
    g = g.reset_index()
    tot = g.groupby("pix", sort=False)["m"].sum()
    order = np.lexsort((g["k"].to_numpy(), -g["m"].to_numpy(), g["pix"].to_numpy()))
    top = g.iloc[order].drop_duplicates("pix", keep="first")
    px = top["pix"].to_numpy()
    lab = top["k"].to_numpy()
    frac = top["m"].to_numpy() / tot.loc[px].to_numpy()
    cx = ((px // ny) + ix0 + 0.5) * pixel_um
    cy = ((px % ny) + iy0 + 0.5) * pixel_um
    listed = np.isin(lab, list(factors))
    tok = np.where(listed, lab.astype(str), OTHER).astype(object)
    if other == "drop":
        cx, cy, tok, frac = cx[listed], cy[listed], tok[listed], frac[listed]
    if prefix:
        tok = np.char.add(prefix, tok.astype(str))
    return pd.DataFrame({"x": cx, "y": cy, "token": tok, "cls": "f", "top1_frac": frac})


def layer_columns(df, layer):
    """(K columns, P columns) of a decode layer in a molecule table: <layer>_K1.. / <layer>_P1.. (or K1.. / P1..)."""
    for pre in (f"{layer}_", ""):
        kc = [c for c in (f"{pre}K{i}" for i in range(1, 10)) if c in df.columns]
        pc = [c for c in (f"{pre}P{i}" for i in range(1, 10)) if c in df.columns]
        if kc and len(kc) == len(pc):
            return kc, pc
    raise CoexpInputError(f"no decode columns for layer '{layer}' ({layer}_K1/_P1 ...) in the molecule table")


def tokens_from_molecules(df, genes=None, factors=None, layer=None, pixel_um=PIXEL_UM, other="token",
                          gene_other="drop"):
    """Molecule table (x y gene [count] [<layer>_K1 _P1 ..]) -> (tokens, labels, classes, info).
    tokens: DataFrame x y token cls [top1_frac]; labels: dictionary order (genes as given, then the gene 'other'
    background with gene_other='token', then programs as given, then the program 'other'); classes: {label:
    'g'|'f'}. Mixed runs prefix tokens 'g:' / 'f:'."""
    genes, factors = list(genes or []), list(factors or [])
    if not genes and not factors:
        raise CoexpInputError("give --genes and/or --factors")
    if gene_other not in ("token", "drop"):
        raise CoexpInputError(f"--gene-other must be token or drop, not {gene_other!r}")
    if genes and OTHER in genes:
        raise CoexpInputError(f"a gene named '{OTHER}' clashes with the background token")
    mixed = bool(genes) and bool(factors)
    gp, fp = ("g:", "f:") if mixed else ("", "")
    cnt = df["count"].to_numpy() if "count" in df.columns else None
    parts, info = [], {}
    if genes:
        t = gene_tokens(df["x"].to_numpy(), df["y"].to_numpy(), df["gene"].to_numpy(), cnt, genes, prefix=gp,
                        other=gene_other, info=info)
        parts.append(t)
        info["gene_points"] = len(t)
    if factors:
        if layer is None:
            raise CoexpInputError("--factors needs the decode layer (--layer)")
        kc, pc = layer_columns(df, layer)
        t = factor_tokens(df["x"].to_numpy(), df["y"].to_numpy(), cnt, df[kc].to_numpy(), df[pc].to_numpy(),
                          factors, pixel_um=pixel_um, other=other, prefix=fp)
        parts.append(t)
        info.update(factor_molecules=int(len(df)), factor_pixels=int(len(t)), top_k=len(kc), pixel_um=pixel_um,
                    other=other)
    tokens = pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0]
    glabs = [gp + g for g in genes] + ([gp + OTHER] if genes and gene_other == "token" else [])
    flabs = [fp + str(k) for k in factors] + ([fp + OTHER] if factors and other == "token" else [])
    labels = glabs + flabs
    classes = {**{lab: "g" for lab in glabs}, **{lab: "f" for lab in flabs}}
    return tokens, labels, classes, info


# ---------------------------------------------------------------------------------------------- punkst tables

def read_cooc(prefix, L):
    """punkst cooccurrence outputs -> (C (L, L) int64, marginals {idx: (count, n_points, used, neighbours)}).
    The matrix is <prefix>.mtx.tsv (f1 f2 value) or, when denser than the sparsity threshold, <prefix>.dense.tsv
    (M x M, M = largest label index present + 1); neither exists when no point had a neighbour pair."""
    C = np.zeros((L, L), dtype=np.int64)
    marg = {}
    mpath = f"{prefix}.marginals.tsv"
    if os.path.exists(mpath):
        with open(mpath) as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) >= 6 and p[0].isdigit():
                    marg[int(p[0])] = tuple(int(v) for v in p[2:6])
    if os.path.exists(f"{prefix}.mtx.tsv"):
        with open(f"{prefix}.mtx.tsv") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3:
                    C[int(p[0]), int(p[1])] += int(round(float(p[2])))
    elif os.path.exists(f"{prefix}.dense.tsv"):
        rows = [ln.split() for ln in open(f"{prefix}.dense.tsv") if ln.strip()]
        M = len(rows)
        if M > L:
            raise CoexpError(f"{prefix}.dense.tsv is {M} x {M}, more than the {L} labels")
        C[:M, :M] = np.array([[int(round(float(v))) for v in r] for r in rows], dtype=np.int64)
    elif os.path.exists(f"{prefix}.mtx.bin") or os.path.exists(f"{prefix}.dense.bin"):
        raise CoexpError(f"{prefix}: binary punkst output is not read here (run without --binary)")
    return C, marg


def check_counts(scope, C, marg, n, labels):
    """punkst marginals vs the token counts, symmetry, self counts. Returns a list of problems (empty = ok)."""
    bad = []
    for i, lab in enumerate(labels):
        if i in marg:
            if marg[i][1] != n[i]:
                bad.append(f"{scope}: {lab} punkst n_points {marg[i][1]} != tokens {int(n[i])}")
            if C[i].sum() != marg[i][3]:
                bad.append(f"{scope}: {lab} row sum {int(C[i].sum())} != punkst neighbours {marg[i][3]}")
        elif n[i] > 0 and n.sum() >= 2:
            bad.append(f"{scope}: {lab} has {int(n[i])} tokens but no punkst marginal")
    if not (C == C.T).all():
        bad.append(f"{scope}: matrix not symmetric")
    d = np.diag(C)
    if ((d < n) & (n > 0) & (n.sum() >= 2)).any():
        bad.append(f"{scope}: diagonal below the self counts")
    return bad


# ---------------------------------------------------------------------------------------------- statistics

def expected(C, n, cls):
    """Observed (self pairs removed) and expected counts (neighbourhood ratio).
    C: (..., L, L) punkst counts including self pairs; n: (..., L) points per label; cls: (L,) class codes.
    O_ab = C_ab (a != b), O_aa = C_aa - n_a.
    E_ab = T_a,k * (n_b - [a == b]) / (N_k - [a in k]), k = class(b), T_a,k = sum_{c in k} O_ac (a-a included)."""
    C = np.asarray(C, dtype=float)
    n = np.asarray(n, dtype=float)
    cls = np.asarray(cls)
    L = C.shape[-1]
    idx = np.arange(L)
    eye = np.eye(L)
    O = C.copy()
    O[..., idx, idx] -= n
    E = np.zeros_like(O)
    nb = np.maximum(n[..., None, :] - eye, 0.0)                    # (..., L, L): n_b - [a == b]
    for k in np.unique(cls):
        inb = cls == k
        Nk = n[..., inb].sum(-1)                                   # (...)
        T = O[..., :, inb].sum(-1)                                 # (..., L) non-self neighbours of a in class k
        D = Nk[..., None] - inb.astype(float)                      # (..., L): N_k - [a in k]
        with np.errstate(divide="ignore", invalid="ignore"):
            Eab = T[..., :, None] * nb / D[..., :, None]
        Eab = np.where(D[..., :, None] > 0, Eab, 0.0)
        E[..., :, inb] = Eab[..., :, inb]
    return O, E


def expected_perm(O, n, cls):
    """Full-permutation expectation (labels shuffled within window and class): symmetric.
    Same class k: P_k n_a (n_b - [a == b]) / (N_k (N_k - 1)), P_k = sum_{c, d in k} O_cd.
    Classes g != k: P_gk n_a n_b / (N_g N_k), P_gk = sum_{c in g, d in k} O_cd. O: self pairs removed."""
    O = np.asarray(O, dtype=float)
    n = np.asarray(n, dtype=float)
    cls = np.asarray(cls)
    L = O.shape[-1]
    eye = np.eye(L)
    Ep = np.zeros_like(O)
    codes = np.unique(cls)
    for g in codes:
        ig = cls == g
        Ng = np.asarray(n[..., ig].sum(-1))
        for k in codes:
            ik = cls == k
            Nk = np.asarray(n[..., ik].sum(-1))
            P = np.asarray(O[..., ig, :][..., :, ik].sum((-1, -2)))
            num = n[..., ig][..., :, None] * (n[..., ik][..., None, :] - (eye[np.ix_(ig, ik)] if g == k else 0.0))
            den = Ng * (Nk - 1) if g == k else Ng * Nk
            with np.errstate(divide="ignore", invalid="ignore"):
                blk = np.where(den[..., None, None] > 0, P[..., None, None] * np.maximum(num, 0.0)
                               / den[..., None, None], 0.0)
            Ep[np.ix_(*([np.arange(s) for s in O.shape[:-2]] + [np.flatnonzero(ig), np.flatnonzero(ik)]))] = blk
    return Ep


def boot_multipliers(W, n_boot=N_BOOT, seed=SEED):
    """(n_boot, W) window multiplicities of a with-replacement bootstrap; deterministic for a seed."""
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
    """nanpercentile over axis 0 without all-nan warnings."""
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


def _pct1(v, q):
    """Percentile of a 1-D sample that may hold -inf (log2 of a zero count): linear interpolation, or the nearest
    order statistic where interpolation would meet an infinity."""
    v = np.asarray(v, float)
    if not len(v):
        return float("nan")
    with np.errstate(invalid="ignore"):
        out = float(np.percentile(v, q))
    return float(np.percentile(v, q, method="nearest")) if math.isnan(out) else out


def pool(O, E, n, min_points=MIN_POINTS, n_boot=N_BOOT, seed=SEED, mult=None):
    """Pool per-window O, E (W, R, L, L) Mantel-Haenszel style and bootstrap over windows.
    n: (W, L) points per label per window. Returns a dict of (R, L, L) arrays (and the bootstrap sums)."""
    O, E, n = np.asarray(O, float), np.asarray(E, float), np.asarray(n, float)
    W = O.shape[0]
    Os, Es = O.sum(0), E.sum(0)
    Osym, Esym = Os + np.swapaxes(Os, -1, -2), Es + np.swapaxes(Es, -1, -2)
    oew = _ratio(O, E)
    ok = (n[:, :, None] >= min_points) & (n[:, None, :] >= min_points)
    ok = ok[:, None, :, :] & (E > 0)
    n_win = ok.sum(0)
    gt1 = (ok & (np.nan_to_num(oew, nan=0.0) > 1)).sum(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        frac = np.where(n_win > 0, gt1 / np.maximum(n_win, 1), np.nan)
    if mult is None:
        mult = boot_multipliers(W, n_boot, seed)
    B = mult.shape[0]
    Ob = (mult @ O.reshape(W, -1)).reshape((B,) + O.shape[1:])
    Eb = (mult @ E.reshape(W, -1)).reshape((B,) + E.shape[1:])
    Obs, Ebs = Ob + np.swapaxes(Ob, -1, -2), Eb + np.swapaxes(Eb, -1, -2)
    lo, hi = _pct(_ratio(Ob, Eb), 2.5), _pct(_ratio(Ob, Eb), 97.5)
    slo, shi = _pct(_ratio(Obs, Ebs), 2.5), _pct(_ratio(Obs, Ebs), 97.5)
    oe = _ratio(Os, Es)
    return dict(O=Os, E=Es, oe=oe, log2oe=_log2(oe), loe=np.log2((Os + PSEUDO) / (Es + PSEUDO)),
                ci_lo=_log2(lo), ci_hi=_log2(hi), Osym=Osym, Esym=Esym, log2oe_sym=_log2(_ratio(Osym, Esym)),
                ci_sym_lo=_log2(slo), ci_sym_hi=_log2(shi), n_windows=n_win, frac_gt1=frac,
                Ob_sym=Obs, Eb_sym=Ebs, n_boot=B)


def supported(P, min_o=MIN_O, min_e=MIN_E, min_windows=MIN_WINDOWS):
    return (P["O"] >= min_o) & (P["E"] >= min_e) & (P["n_windows"] >= min_windows)


def _value(O, E, stat):
    if stat == "lOE":
        return np.log2((O + PSEUDO) / (E + PSEUDO))
    return _log2(_ratio(O, E))


def _rank(v):
    """Average ranks (ties share the mean rank); -inf ranks lowest."""
    v = np.asarray(v, dtype=float)
    order = np.argsort(v, kind="mergesort")
    r = np.empty(len(v))
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        r[order[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return r


def spearman(a, b):
    """Spearman rho (Pearson on average ranks); nan when either side is constant or n < 3."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    keep = ~(np.isnan(a) | np.isnan(b))
    a, b = a[keep], b[keep]
    if len(a) < 3:
        return float("nan")
    ra, rb = _rank(a), _rank(b)
    sa, sb = ra.std(), rb.std()
    if sa == 0 or sb == 0:
        return float("nan")
    return float(((ra - ra.mean()) * (rb - rb.mean())).mean() / (sa * sb))


def _median(v):
    v = np.asarray(v, float)
    v = v[~np.isnan(v)]
    return float(np.median(v)) if len(v) else float("nan")


def spectrum(P, labels, radii, orders, stat="log2oe", sup=None, min_ci_windows=MIN_CI_WINDOWS):
    """Rows of the spectrum table (see the module doc). orders: [(name, [labels in order])]."""
    if stat not in STATS:
        raise CoexpInputError(f"--spectrum-stat must be one of {', '.join(STATS)}")
    pos = {lab: i for i, lab in enumerate(labels)}
    rows = []
    B = P["n_boot"]
    for name, seq in orders:
        idx = [pos[s] for s in seq if s in pos]
        for ri, r in enumerate(radii):
            pairs = []
            for u in range(len(idx)):
                for w in range(u + 1, len(idx)):
                    a, b = idx[u], idx[w]
                    if P["Esym"][ri, a, b] > 0:
                        pairs.append((a, b, w - u))
            if not pairs:
                continue
            steps = np.array([s for _, _, s in pairs])
            val = np.array([_value(P["Osym"][ri, a, b], P["Esym"][ri, a, b], stat) for a, b, _ in pairs])
            bval = np.stack([_value(P["Ob_sym"][:, ri, a, b], P["Eb_sym"][:, ri, a, b], stat)
                             for a, b, _ in pairs], 1) if B else np.zeros((0, len(pairs)))
            nsup = np.array([bool(sup[ri, a, b] and sup[ri, b, a]) if sup is not None else False
                             for a, b, _ in pairs])
            nwin = np.array([min(P["n_windows"][ri, a, b], P["n_windows"][ri, b, a]) for a, b, _ in pairs])
            names = lambda m: ";".join(f"{labels[a]}-{labels[b]}" for (a, b, _), k in zip(pairs, m) if k)  # noqa

            def emit(kind, step, mask, fn):
                v = fn(val[mask], steps[mask])
                bv = np.array([fn(bval[i][mask], steps[mask]) for i in range(B)]) if B else np.array([])
                ok = bv[~np.isnan(bv)]
                lo, hi = _pct1(ok, 2.5), _pct1(ok, 97.5)
                rows.append(dict(order=name, stat=stat, radius=r, kind=kind, step=step, n_pairs=int(mask.sum()),
                                 n_supported=int(nsup[mask].sum()), value=v, ci_lo=lo, ci_hi=hi,
                                 ci_reliable=bool(nwin[mask].min() >= min_ci_windows), n_boot_valid=int(len(ok)),
                                 pairs=names(mask)))

            for s in sorted(set(steps.tolist())):
                emit("step_median", s, steps == s, lambda v, st: _median(v))
            if (steps == 1).any() and (steps >= 2).any():
                emit("contrast_step1_vs_rest", "", np.ones(len(steps), bool),
                     lambda v, st: _median(v[st == 1]) - _median(v[st >= 2]))
            if len(set(steps.tolist())) >= 2 and len(steps) >= 3:
                emit("spearman", "", np.ones(len(steps), bool), lambda v, st: spearman(v, st))
    return rows


# ---------------------------------------------------------------------------------------------- writing

def _f(v):
    if v is None:
        return "NA"
    if isinstance(v, (bool, np.bool_)):
        return "1" if v else "0"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        v = float(v)
        if math.isnan(v):
            return "nan"
        if math.isinf(v):
            return "inf" if v > 0 else "-inf"
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        return f"{v:.6g}"
    return str(v)


def write_rows(path, header, rows):
    """TSV (gzip when the path ends in .gz); rows are dicts (by header name) or sequences."""
    op = gzip.open if str(path).endswith(".gz") else open
    with op(path, "wt") as f:
        f.write("\t".join(header) + "\n")
        for r in rows:
            vals = [r.get(h) for h in header] if isinstance(r, dict) else list(r)
            f.write("\t".join(_f(v) for v in vals) + "\n")
    return str(path)


def read_table(path):
    op = gzip.open if str(path).endswith(".gz") else open
    with op(path, "rt") as f:
        hdr = f.readline().rstrip("\n").lstrip("#").split("\t")
        return [dict(zip(hdr, ln.rstrip("\n").split("\t"))) for ln in f if ln.strip()]


def write_tokens_tsv(path, x, y, tok):
    """#x y token count(=1) with DIGITS decimals (the punkst input)."""
    df = pd.DataFrame({"x": x, "y": y, "token": tok, "count": 1})
    with open(path, "w") as f:
        f.write("#x\ty\ttoken\tcount\n")
        df.to_csv(f, sep="\t", header=False, index=False, float_format=f"%.{DIGITS}f")


# ---------------------------------------------------------------------------------------------- the run

def _rfmt(r):
    return f"{float(r):g}"


def parse_orders(specs, labels):
    """--order 'NAME=a,b,c' or 'a,b,c' (named order1, order2 ..) -> [(name, [label, ...])]. In a mixed run a bare
    name is matched to 'g:<name>' or 'f:<name>' when unambiguous."""
    out = []
    lset = set(labels)
    for i, s in enumerate(specs or []):
        name, _, body = s.partition("=") if "=" in s else (f"order{i + 1}", "", s)
        seq = []
        for t in split_list(body):
            if t in lset:
                seq.append(t)
                continue
            cand = [p + t for p in ("g:", "f:") if p + t in lset]
            if len(cand) != 1:
                raise CoexpInputError(f"--order {name}: '{t}' is not a label of this run ({', '.join(labels)})"
                                      if not cand else f"--order {name}: '{t}' is ambiguous ({', '.join(cand)})")
            seq.append(cand[0])
        if len(seq) < 2:
            raise CoexpInputError(f"--order {name}: needs at least 2 labels")
        out.append((name.strip(), seq))
    return out


def run_coexp(tokens, labels, classes, out, punkst, radii=RADII, window_um=WINDOW_UM, threads=8, jobs=None,
              work=None, keep_work=False, keep_tokens=False, roi_run=True, reuse=False, dry_run=False, orders=None,
              names=None, n_boot=N_BOOT, seed=SEED, min_o=MIN_O, min_e=MIN_E, min_windows=MIN_WINDOWS,
              min_points=MIN_POINTS, min_window_tokens=MIN_WINDOW_TOKENS, spectrum_stat="log2oe", area_fn=None,
              inputs=None, extra_provenance=None, runner=None, token_info=None, min_window_area=MIN_WINDOW_AREA,
              min_ci_windows=MIN_CI_WINDOWS):
    """Run punkst over windows and radii, pool and write the tables. tokens: DataFrame x y token cls [top1_frac].
    Work files go to a fresh run-owned directory under `work` (default: the folder of `out`), removed at the end,
    also on failure, unless keep_work; `work` itself is never removed. Returns the output paths ([] in dry-run).
    Raises CoexpInputError for unusable options / inputs, CoexpError when punkst fails or its counts do not
    match the tokens."""
    validate_options(radii, window_um, min_window_tokens=min_window_tokens, min_window_area=min_window_area,
                     n_boot=n_boot)
    if spectrum_stat not in STATS:
        raise CoexpInputError(f"--spectrum-stat must be one of {', '.join(STATS)}")
    out = str(out)
    base = os.path.basename(out) or "coexp"
    work_root = os.path.abspath(work) if work else (os.path.dirname(os.path.abspath(out)) or ".")
    if dry_run:
        work_dir = os.path.join(work_root, f"{base}.coexp-work.XXXXXXXX")
    else:
        os.makedirs(work_root, exist_ok=True)
        work_dir = tempfile.mkdtemp(prefix=f"{base}.coexp-work.", dir=work_root)
    try:
        return _run_coexp(tokens, labels, classes, out, punkst, radii=radii, window_um=window_um, threads=threads,
                          jobs=jobs, work=work_dir, keep_work=keep_work, keep_tokens=keep_tokens, roi_run=roi_run,
                          reuse=reuse, dry_run=dry_run, orders=orders, names=names, n_boot=n_boot, seed=seed,
                          min_o=min_o, min_e=min_e, min_windows=min_windows, min_points=min_points,
                          min_window_tokens=min_window_tokens, spectrum_stat=spectrum_stat, area_fn=area_fn,
                          inputs=inputs, extra_provenance=extra_provenance, runner=runner, token_info=token_info,
                          min_window_area=min_window_area, min_ci_windows=min_ci_windows)
    finally:
        if not dry_run:
            if keep_work:
                log(f"work files kept in {work_dir}")
            else:
                shutil.rmtree(work_dir, ignore_errors=True)


def _hash_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_coexp(tokens, labels, classes, out, punkst, radii, window_um, threads, jobs, work, keep_work, keep_tokens,
               roi_run, reuse, dry_run, orders, names, n_boot, seed, min_o, min_e, min_windows, min_points,
               min_window_tokens, spectrum_stat, area_fn, inputs, extra_provenance, runner, token_info,
               min_window_area, min_ci_windows):
    """The body of run_coexp; `work` is the run-owned work directory (already created unless dry_run)."""
    t0 = time.time()
    radii = sorted({float(r) for r in radii})
    window_um = int(float(window_um))
    if len(set(labels)) != len(labels):
        raise CoexpInputError("duplicate labels")
    if any(any(c.isspace() for c in lab) for lab in labels):
        raise CoexpInputError("labels must not contain white space")
    names = names or {}
    orders = parse_orders(orders, labels) if orders and isinstance(orders[0], str) else (orders or [])
    jobs = max(1, int(jobs or threads))
    raw = f"{out}.raw"
    if not dry_run:
        os.makedirs(raw, exist_ok=True)
    runner = runner or Runner(dry_run=dry_run)
    L = len(labels)
    lab_idx = {lab: i for i, lab in enumerate(labels)}
    cls_list = [classes[lab] for lab in labels]
    cls_codes = np.array([sorted(set(cls_list)).index(c) for c in cls_list])

    tok = tokens[tokens["token"].isin(list(lab_idx))].reset_index(drop=True)
    if len(tok) < len(tokens):
        log(f"{len(tokens) - len(tok)} tokens with labels outside the dictionary dropped")
    if tok.empty:
        raise CoexpInputError("no tokens: none of the listed genes / programs occur in the region")
    x = np.round(tok["x"].to_numpy(dtype=float), DIGITS)
    y = np.round(tok["y"].to_numpy(dtype=float), DIGITS)
    li = tok["token"].map(lab_idx).to_numpy()
    wx = np.floor(x / window_um).astype(np.int64)
    wy = np.floor(y / window_um).astype(np.int64)
    uniq, wi = np.unique(np.stack([wx, wy], 1), axis=0, return_inverse=True)
    wi = np.asarray(wi).reshape(-1)
    wins = [(int(a), int(b)) for a, b in uniq]          # sorted by (wx, wy)
    n_all = np.zeros((len(wins), L), dtype=np.int64)
    np.add.at(n_all, (wi, li), 1)
    wbox = lambda w: (w[0] * window_um, w[1] * window_um, (w[0] + 1) * window_um, (w[1] + 1) * window_um)  # noqa
    areas = [area_fn(*wbox(w)) if area_fn else None for w in wins]
    big = np.array([a is None or a >= min_window_area * window_um ** 2 for a in areas], dtype=bool)
    enough = n_all.sum(1) >= min_window_tokens
    used = enough & big
    used_w = [w for w, u in zip(wins, used) if u]
    if not used_w:
        raise CoexpInputError(f"no window has >= {min_window_tokens} tokens (--min-window-tokens) and >= "
                              f"{min_window_area:g} of its area inside the region (--min-window-area)")
    n_sliver = int((enough & ~big).sum())
    wid = lambda w: f"w{w[0]}_{w[1]}"   # noqa: E731
    log(f"{len(tok)} tokens, {L} labels, {len(wins)} windows of {window_um:g} um ({int(used.sum())} used"
        + (f"; {n_sliver} with < {min_window_area:g} of their area in the region left out" if n_sliver else "")
        + f"), radii {', '.join(_rfmt(r) for r in radii)}")
    if len(used_w) < min_ci_windows:
        log(f"only {len(used_w)} windows (< --min-ci-windows {min_ci_windows}): bootstrap intervals are not "
            "reliable (ci_reliable = 0)")

    # dictionary and tiled inputs
    dict_path = os.path.join(raw, "labels.tsv")
    tok_path = os.path.join(work, "tokens.tsv")
    tmpdir = os.path.join(work, "tmp")
    tok_md5 = None
    win_prefix = os.path.join(work, "tokens.win")
    jobs_list = []

    def raw_prefix(scope, r):
        return os.path.join(raw, f"{scope}.r{_rfmt(r)}")

    def done(scope, r):
        return os.path.exists(raw_prefix(scope, r) + ".done")

    if not dry_run:
        with open(dict_path, "w") as f:
            f.write("".join(f"{lab}\n" for lab in labels))
        os.makedirs(tmpdir, exist_ok=True)
        write_tokens_tsv(tok_path, x, y, tok["token"].to_numpy())
        tok_md5 = file_info(tok_path)
        if tok_md5.get("md5") is None:
            tok_md5["md5"] = _hash_file(tok_path)
        # --reuse is safe only for punkst outputs of the same tokens, windows and labels
        key = f"{VERSION}\t{tok_md5['md5']}\twindow_um={window_um}\t{','.join(labels)}"
        key_path = os.path.join(raw, "run.key")
        old = None
        if os.path.exists(key_path):
            with open(key_path) as f:
                old = f.read().strip()
        if old != key:
            stale = [f for f in os.listdir(raw) if f.endswith(".done")]
            if stale:
                log(f"{raw}: the {len(stale)} finished punkst runs there belong to other tokens / windows / labels"
                    + ("; --reuse ignored, all runs are redone" if reuse else "; cleared"))
                for f in stale:
                    os.remove(os.path.join(raw, f))
            with open(key_path, "w") as f:
                f.write(key + "\n")
    elif reuse:
        reuse = False                     # dry-run cannot check the run key: print every command

    need_win = not (reuse and all(done(wid(w), r) for w in used_w for r in radii))
    if need_win:
        runner([punkst, "pts2tiles", "--in-tsv", tok_path, "--icol-x", 0, "--icol-y", 1, "--icol-feature", 2,
                "--icol-int", 3, "--tile-size", f"{window_um:g}", "--temp-dir", tmpdir, "--out-prefix", win_prefix,
                "--threads", threads], scope="windows", step="pts2tiles", log_path=os.path.join(work, "pts2tiles.win.log"))
    shift = (math.floor(x.min()), math.floor(y.min()))
    roi_tile = int(math.ceil(max(x.max() - shift[0], y.max() - shift[1]))) + 1
    roi_prefix = os.path.join(work, "tokens.roi")
    if roi_run and not (reuse and all(done("roi", r) for r in radii)):
        roi_tok = os.path.join(work, "tokens.roi.tsv")
        if not dry_run:
            write_tokens_tsv(roi_tok, np.round(x - shift[0], DIGITS), np.round(y - shift[1], DIGITS),
                             tok["token"].to_numpy())
        runner([punkst, "pts2tiles", "--in-tsv", roi_tok, "--icol-x", 0, "--icol-y", 1, "--icol-feature", 2,
                "--icol-int", 3, "--tile-size", roi_tile, "--temp-dir", tmpdir, "--out-prefix", roi_prefix,
                "--threads", threads], scope="roi", step="pts2tiles", log_path=os.path.join(work, "pts2tiles.roi.log"))
        for r in radii:
            jobs_list.append(("roi", r, None, roi_prefix))
    for w in used_w:
        for r in radii:
            if not (reuse and done(wid(w), r)):
                jobs_list.append((wid(w), r, wbox(w), win_prefix))

    def one(job):
        scope, r, box, pre = job
        rp = raw_prefix(scope, r)
        for ext in (".mtx.tsv", ".dense.tsv", ".marginals.tsv", ".done"):
            if os.path.exists(rp + ext):
                os.remove(rp + ext)
        cmd = [punkst, "cooccurrence", "--in-tsv", pre + ".tsv", "--in-index", pre + ".index", "--feature-dict",
               dict_path, "--icol-x", 0, "--icol-y", 1, "--icol-feature", 2, "--icol-val", 3, "--radius", _rfmt(r),
               "--out", rp, "--threads", 1]
        if box is not None:
            cmd += ["--bounding-boxes"] + [f"{v:.6f}" for v in box]
        runner(cmd, scope=scope, radius=_rfmt(r), step="cooccurrence", log_path=rp + ".log")
        if not dry_run:
            open(rp + ".done", "w").close()
            if os.path.exists(rp + ".log"):
                os.remove(rp + ".log")

    tr = time.time()
    if jobs > 1 and len(jobs_list) > 1:
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            list(ex.map(one, jobs_list))
    else:
        for j in jobs_list:
            one(j)
    t_punkst = time.time() - tr
    if dry_run:
        return []

    # read back
    ta = time.time()
    R = len(radii)
    Cw = np.zeros((len(used_w), R, L, L), dtype=np.int64)
    nw = n_all[used]
    problems = []
    for i, w in enumerate(used_w):
        for ri, r in enumerate(radii):
            C, marg = read_cooc(raw_prefix(wid(w), r), L)
            problems += check_counts(f"{wid(w)} r{_rfmt(r)}", C, marg, nw[i], labels)
            Cw[i, ri] = C
    n_roi = n_all.sum(0)
    if roi_run:
        Croi = np.zeros((R, L, L), dtype=np.int64)
        for ri, r in enumerate(radii):
            C, marg = read_cooc(raw_prefix("roi", r), L)
            problems += check_counts(f"roi r{_rfmt(r)}", C, marg, n_roi, labels)
            Croi[ri] = C
    if problems:
        raise CoexpError("punkst counts do not match the tokens:\n  " + "\n  ".join(problems[:20]))
    O, E = expected(Cw, nw[:, None, :], cls_codes)
    Eps = expected_perm(O, nw[:, None, :], cls_codes).sum(0)
    P = pool(O, E, nw, min_points=min_points, n_boot=n_boot, seed=seed)
    sup = supported(P, min_o, min_e, min_windows)
    ci_ok = P["n_windows"] >= min_ci_windows
    if roi_run:
        Oroi, Eroi = expected(Croi, n_roi[None, :], cls_codes)
    order_of = {}
    for name, seq in orders:
        for u in range(len(seq)):
            for v in range(len(seq)):
                if u != v:
                    order_of.setdefault((seq[u], seq[v]), (name, abs(u - v)))
    nsum = nw.sum(0)
    paths = []

    # pairs
    rows = []
    rmax = R - 1
    err = np.seterr(invalid="ignore", divide="ignore")
    for ri, r in enumerate(radii):
        for a in range(L):
            for b in range(L):
                if nsum[a] == 0 or nsum[b] == 0:
                    continue
                la, lb = labels[a], labels[b]
                on, st = order_of.get((la, lb), ("", ""))
                rows.append(dict(
                    radius=r, a=la, b=lb, name_a=names.get(la, la), name_b=names.get(lb, lb),
                    class_a=cls_list[a], class_b=cls_list[b], order=on, step=st, n_a=nsum[a], n_b=nsum[b],
                    O=P["O"][ri, a, b], E=P["E"][ri, a, b], oe=P["oe"][ri, a, b], log2oe=P["log2oe"][ri, a, b],
                    ci_lo=P["ci_lo"][ri, a, b], ci_hi=P["ci_hi"][ri, a, b], ci_reliable=bool(ci_ok[ri, a, b]),
                    lOE=P["loe"][ri, a, b],
                    log2oe_sym=P["log2oe_sym"][ri, a, b], ci_sym_lo=P["ci_sym_lo"][ri, a, b],
                    ci_sym_hi=P["ci_sym_hi"][ri, a, b], n_windows=P["n_windows"][ri, a, b],
                    frac_windows_oe_gt1=P["frac_gt1"][ri, a, b], supported=bool(sup[ri, a, b]),
                    log2oe_rel_rmax=P["log2oe"][ri, a, b] - P["log2oe"][rmax, a, b],
                    E_perm=Eps[ri, a, b], log2oe_perm=_log2(_ratio(P["O"][ri, a, b], Eps[ri, a, b])),
                    O_roi=Oroi[ri, a, b] if roi_run else None, E_roi=Eroi[ri, a, b] if roi_run else None,
                    log2oe_roi=_log2(_ratio(Oroi[ri, a, b], Eroi[ri, a, b])) if roi_run else None))
    np.seterr(**err)
    hdr = ["radius", "a", "b", "name_a", "name_b", "class_a", "class_b", "order", "step", "n_a", "n_b", "O", "E",
           "oe", "log2oe", "ci_lo", "ci_hi", "ci_reliable", "lOE", "log2oe_sym", "ci_sym_lo", "ci_sym_hi",
           "n_windows", "frac_windows_oe_gt1", "supported", "log2oe_rel_rmax", "E_perm", "log2oe_perm", "O_roi",
           "E_roi", "log2oe_roi"]
    paths.append(write_rows(f"{out}.pairs.tsv", hdr, rows))

    # windows
    oew = _ratio(O, E)
    wrows = []
    for i, w in enumerate(used_w):
        box = wbox(w)
        for ri, r in enumerate(radii):
            for a in range(L):
                for b in range(L):
                    if nw[i, a] == 0 or nw[i, b] == 0:
                        continue
                    Nk = nw[i, cls_codes == cls_codes[b]].sum()
                    wrows.append((wid(w), *box, r, labels[a], labels[b], nw[i, a], nw[i, b], Nk, O[i, ri, a, b],
                                  E[i, ri, a, b], oew[i, ri, a, b],
                                  bool(nw[i, a] >= min_points and nw[i, b] >= min_points)))
    paths.append(write_rows(f"{out}.windows.tsv.gz", ["window", "x0", "y0", "x1", "y1", "radius", "a", "b", "n_a",
                                                     "n_b", "N_class", "O", "E", "oe", "used"], wrows))

    # marginals (mean_top1_frac per window for the window rows)
    s1 = np.zeros((len(wins), L))
    c1 = np.zeros((len(wins), L))
    if "top1_frac" in tok.columns:
        tf = tok["top1_frac"].to_numpy(dtype=float)
        okf = ~np.isnan(tf)
        np.add.at(s1, (wi[okf], li[okf]), tf[okf])
        np.add.at(c1, (wi[okf], li[okf]), 1.0)

    def top1_of(wmask):
        s, c = s1[wmask].sum(0), c1[wmask].sum(0)
        return [float(s[i] / c[i]) if c[i] > 0 else None for i in range(L)]

    mrows = []

    def marg_rows(scope, wname, box, area, n, run, top1):
        for i, lab in enumerate(labels):
            Nk = n[cls_codes == cls_codes[i]].sum()
            mrows.append(dict(scope=scope, window=wname, x0=box[0], y0=box[1], x1=box[2], y1=box[3], area_um2=area,
                              label=lab, name=names.get(lab, lab), **{"class": cls_list[i]}, n_points=n[i],
                              share_of_class=(n[i] / Nk) if Nk else float("nan"), mean_top1_frac=top1[i], run=run))

    for i, w in enumerate(wins):
        one_w = np.zeros(len(wins), dtype=bool)
        one_w[i] = True
        marg_rows("window", wid(w), wbox(w), areas[i], n_all[i], bool(used[i]), top1_of(one_w))
    bb = (float(x.min()), float(y.min()), float(x.max()), float(y.max()))
    marg_rows("windows_used", "ALL", bb, None, nsum, True, top1_of(used))
    marg_rows("roi", "roi", bb, None, n_roi, bool(roi_run), top1_of(np.ones(len(wins), dtype=bool)))
    paths.append(write_rows(f"{out}.marginals.tsv", ["scope", "window", "x0", "y0", "x1", "y1", "area_um2", "label",
                                                     "name", "class", "n_points", "share_of_class", "mean_top1_frac",
                                                     "run"], mrows))

    # spectrum
    srows = spectrum(P, labels, radii, orders, stat=spectrum_stat, sup=sup,
                     min_ci_windows=min_ci_windows) if orders else []
    paths.append(write_rows(f"{out}.spectrum.tsv", ["order", "stat", "radius", "kind", "step", "n_pairs",
                                                    "n_supported", "value", "ci_lo", "ci_hi", "ci_reliable",
                                                    "n_boot_valid", "pairs"], srows))
    if keep_tokens:
        tpath = f"{out}.tokens.tsv.gz"
        with gzip.open(tpath, "wt") as f:
            f.write("x\ty\ttoken\tclass\twindow\n")
            pd.DataFrame({"x": x, "y": y, "token": tok["token"].to_numpy(), "class": tok["cls"].to_numpy(),
                          "window": np.array([wid(w) for w in wins], dtype=object)[wi]}).to_csv(
                f, sep="\t", header=False, index=False, float_format=f"%.{DIGITS}f")
        paths.append(tpath)
    t_agg = time.time() - ta

    # runtime + provenance
    import resource
    py_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    recs = list(runner.records)
    rt = [(r["scope"], r["radius"], r["step"], r["wall_s"], r["max_rss_mb"], r["exit"], r["cmd"]) for r in recs]
    rss = [r["max_rss_mb"] for r in recs if r["max_rss_mb"] is not None]
    rt.append(("ALL", "", "punkst_wall", round(t_punkst, 3), max(rss) if rss else None, 0, f"jobs={jobs}"))
    rt.append(("ALL", "", "aggregate_python", round(t_agg, 3), round(py_rss, 1), 0, ""))
    total = time.time() - t0
    rt.append(("ALL", "", "total_wall", round(total, 3), round(py_rss, 1), 0, ""))
    paths.append(write_rows(f"{out}.runtime.tsv", ["scope", "radius", "step", "wall_s", "max_rss_mb", "exit", "cmd"],
                            rt))
    prov = dict(
        version=VERSION, argv=sys.argv, time=time.strftime("%Y-%m-%dT%H:%M:%S"), punkst=punkst,
        punkst_source=punkst_commit(punkst),
        params=dict(radii=radii, window_um=window_um, threads=threads, jobs=jobs, roi_run=roi_run, n_boot=n_boot,
                    seed=seed, min_o=min_o, min_e=min_e, min_windows=min_windows, min_points=min_points,
                    min_window_tokens=min_window_tokens, min_window_area=min_window_area,
                    min_ci_windows=min_ci_windows, pseudocount=PSEUDO, spectrum_stat=spectrum_stat,
                    orders=[[n_, s_] for n_, s_ in orders], digits=DIGITS, roi_shift=list(shift),
                    roi_tile_size=roi_tile, reuse=reuse),
        labels=[dict(index=i, label=lab, name=names.get(lab, lab), cls=cls_list[i], n_points=int(n_roi[i]))
                for i, lab in enumerate(labels)],
        tokens=dict(n=int(len(tok)), file=tok_md5, **(token_info or {})),
        windows=dict(n=len(wins), used=len(used_w), excluded_small_area=n_sliver,
                     excluded_few_tokens=int((~enough).sum()), ci_reliable_all=len(used_w) >= min_ci_windows,
                     ids=[wid(w) for w in used_w]),
        inputs=inputs or {}, outputs=paths, work_dir=work if keep_work else None,
        runtime=dict(total_wall_s=round(total, 1), punkst_s=round(t_punkst, 1), aggregate_s=round(t_agg, 1),
                     python_max_rss_mb=round(py_rss, 1), n_commands=len(recs),
                     note="per-command max_rss_mb is the punkst child's own VmHWM, sampled (a lower bound)"),
        checks="punkst n_points per label == token counts, row sums == punkst neighbour totals, symmetric, "
               "diagonal >= self counts: all passed",
        notes=["punkst counts neighbours at distance < r (strict) and each point with itself; O removes the self "
               "pairs",
               "pairs across window edges are not counted (rectangle filter before the kd-tree)",
               "E: neighbourhood ratio T_a,k (n_b - [a == b]) / (N_k - [a in k]), a-a pairs included in T; "
               "E_perm: full label permutation within window and class",
               "gene tokens: one point per record (count > 1 is not expanded)",
               "factor tokens: hard top-1 program per pixel (sum of the top-k posteriors of its molecules)",
               "expectations never mix classes (genes vs programs)",
               "windows are adjacent tiles, not independent replicates: intervals are approximate"])
    if extra_provenance:
        prov.update(extra_provenance)
    ppath = f"{out}.coexp.provenance.json"
    with open(ppath, "w") as f:
        json.dump(prov, f, indent=1, default=str)
    paths.append(ppath)
    log(f"done in {total:.1f}s (punkst {t_punkst:.1f}s, {len(recs)} commands)")
    return paths


# ---------------------------------------------------------------------------------------------- summary

def summary(out, radius=None, top=10, all_pairs=False, file=None):
    """Text summary: per radius, the top ordered pairs (a != b) by lOE (supported only unless all_pairs), then the
    spectrum rows."""
    file = file or sys.stdout
    rows = read_table(f"{out}.pairs.tsv")
    radii = sorted({float(r["radius"]) for r in rows})
    if radius is not None:
        radii = [r for r in radii if abs(r - float(radius)) < 1e-9]
        if not radii:
            raise CoexpInputError(f"radius {radius} not in {out}.pairs.tsv")
    for r in radii:
        sel = [x for x in rows if float(x["radius"]) == r and x["a"] != x["b"]
               and (all_pairs or x["supported"] == "1")]
        sel.sort(key=lambda x: -float(x["lOE"]))
        show = sel if len(sel) <= 2 * top else sel[:top] + [None] + sel[-top:]
        print(f"# r = {r:g} um: {len(sel)} {'' if all_pairs else 'supported '}ordered pairs by lOE, "
              f"{'all' if len(sel) <= 2 * top else f'top and bottom {top}'} (log2 OE [95% CI], O, E, "
              "direction consistency over windows)", file=file)
        for x in show:
            if x is None:
                print("  ...", file=file)
                continue
            flag = "" if x.get("ci_reliable", "1") == "1" else " (CI unreliable: few windows)"
            print(f"  {x['a']:>10} -> {x['b']:<10} {float(x['log2oe']):+6.2f} [{float(x['ci_lo']):+.2f}, "
                  f"{float(x['ci_hi']):+.2f}]  O={float(x['O']):.0f} E={float(x['E']):.1f}  "
                  f"OE>1 in {float(x['frac_windows_oe_gt1']):.0%} of {x['n_windows']} windows{flag}", file=file)
    sp = f"{out}.spectrum.tsv"
    if os.path.exists(sp):
        srows = read_table(sp)
        if radius is not None:
            srows = [s for s in srows if abs(float(s["radius"]) - float(radius)) < 1e-9]
        if srows:
            print("# spectrum (order, radius, kind, step: value [95% CI], pairs)", file=file)
            for s in srows:
                flag = "" if s.get("ci_reliable", "1") == "1" else " CI unreliable (few windows)"
                print(f"  {s['order']} r={float(s['radius']):g} {s['kind']} {s['step']}: {float(s['value']):+.3f} "
                      f"[{float(s['ci_lo']):+.3f}, {float(s['ci_hi']):+.3f}] n={s['n_pairs']} "
                      f"({s['n_supported']} supported){flag} {s['pairs']}", file=file)
    return 0


# ---------------------------------------------------------------------------------------------- CLI

def add_run_args(p):
    g = p.add_argument_group("tokens")
    g.add_argument("--genes", "-g", help="comma list of genes (one point per record = molecule on Xenium)")
    g.add_argument("--factors", "-k", help="comma list of program ids (one point per --pixel-um pixel, hard top-1)")
    g.add_argument("--other", choices=("token", "drop"), default="token",
                   help="pixels whose top program is not listed: one 'other' token (default) or dropped")
    g.add_argument("--gene-other", choices=("token", "drop"), default="drop",
                   help="records of unlisted genes: dropped (default; the null is the listed genes) or one 'other' "
                        "gene token (the null is the whole transcriptome; every molecule becomes a point: slow at "
                        "large radii)")
    g.add_argument("--pixel-um", type=float, default=PIXEL_UM, help="pixel of the program tokens (um, default 2)")
    s = p.add_argument_group("scales and replicates")
    s.add_argument("--radii", type=float, nargs="+", default=list(RADII), help="radii in um (default 3 5 10 20 50)")
    s.add_argument("--window-um", type=float, default=WINDOW_UM,
                   help="square replicate windows on the absolute grid (um, default 250)")
    s.add_argument("--min-window-tokens", type=int, default=MIN_WINDOW_TOKENS,
                   help="windows with fewer tokens are not run (default 20, at least 2)")
    s.add_argument("--min-window-area", type=float, default=MIN_WINDOW_AREA,
                   help="windows with less than this fraction of their area inside the region are not run "
                        "(default 0.1)")
    s.add_argument("--no-roi-run", dest="roi_run", action="store_false",
                   help="skip the whole-region run (one tile; the slowest run at large radii)")
    t = p.add_argument_group("statistics")
    t.add_argument("--boot", type=int, default=N_BOOT, help="bootstrap replicates over windows (default 1000)")
    t.add_argument("--seed", type=int, default=SEED)
    t.add_argument("--min-o", type=float, default=MIN_O, help="support: pooled O >= (default 20)")
    t.add_argument("--min-e", type=float, default=MIN_E, help="support: pooled E >= (default 10)")
    t.add_argument("--min-windows", type=int, default=MIN_WINDOWS,
                   help="support: windows where both labels have >= --min-points points (default 3)")
    t.add_argument("--min-points", type=int, default=MIN_POINTS, help="per-window points per label (default 10)")
    t.add_argument("--min-ci-windows", type=int, default=MIN_CI_WINDOWS,
                   help="ci_reliable needs this many windows (default 8; windows are adjacent tiles, not "
                        "independent replicates)")
    t.add_argument("--order", action="append", default=[], metavar="[NAME=]L1,L2,..",
                   help="ordered labels for the spectrum test (repeatable), e.g. fibre=Myh7,Myh2,Myh1,Myh4")
    t.add_argument("--spectrum-stat", choices=STATS, default="log2oe",
                   help="pair value in the spectrum: log2oe (default) or lOE (pseudocount 5)")
    o = p.add_argument_group("run")
    o.add_argument("--jobs", type=int, help="punkst runs in parallel (default: --threads)")
    o.add_argument("--work", metavar="D",
                   help="where the run-owned work folder <name>.coexp-work.XXXX is made (default: the folder of "
                        "PREFIX); only that folder is removed, never D")
    o.add_argument("--keep-work", action="store_true", help="keep the work folder (tiled token files)")
    o.add_argument("--keep-tokens", action="store_true", help="write PREFIX.tokens.tsv.gz")
    o.add_argument("--reuse", action="store_true",
                   help="reuse finished punkst runs in PREFIX.raw/ when they belong to the same tokens, window size "
                        "and labels (raw/run.key); otherwise all runs are redone")
    return p


def add_summary_args(p):
    p.add_argument("--radius", type=float, help="one radius only")
    p.add_argument("--top", type=int, default=10, help="pairs per radius (default 10; also the bottom 10)")
    p.add_argument("--all", dest="all_pairs", action="store_true", help="include unsupported pairs")
    return p


def build_parser():
    ap = argparse.ArgumentParser(prog="coexp.py", description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="tokens from a molecule table -> punkst -> tables")
    p.add_argument("--molecules", required=True,
                   help="molecule TSV(.gz) with x y gene [count] [<layer>_K1 <layer>_P1 ..], e.g. an extracted table "
                        "(already restricted to the region)")
    p.add_argument("--layer", help="decode column prefix for --factors (e.g. t12-f192)")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax (um) filter")
    p.add_argument("--punkst", default=os.environ.get("CARTOAGENT_PUNKST", "punkst"))
    p.add_argument("--out", "-o", required=True)
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--dry-run", action="store_true")
    add_run_args(p)
    p = sub.add_parser("summary", help="print the top pairs and the spectrum")
    p.add_argument("--out", "-o", required=True)
    add_summary_args(p)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.cmd:
        build_parser().print_help()
        return 2
    try:
        if args.cmd == "summary":
            try:
                return summary(args.out, args.radius, args.top, args.all_pairs)
            except FileNotFoundError as e:
                raise CoexpInputError(f"{e.filename}: run `coexp.py run -o {args.out}` first") from e
        validate_options(args.radii, args.window_um, args.pixel_um, args.min_window_tokens, args.min_window_area,
                         args.boot, args.other, args.gene_other)
        area_fn = None
        if args.bbox:
            try:
                x0, y0, x1, y1 = (float(v) for v in args.bbox.split(","))
            except ValueError as e:
                raise CoexpInputError(f"--bbox must be xmin,ymin,xmax,ymax, not {args.bbox!r}") from e

            def area_fn(a0, b0, a1, b1):
                return max(0.0, min(a1, x1) - max(a0, x0)) * max(0.0, min(b1, y1) - max(b0, y0))
        if not os.path.exists(args.molecules):
            raise CoexpInputError(f"--molecules: no such file: {args.molecules}")
        df = pd.read_csv(args.molecules, sep="\t", low_memory=False)
        df.columns = [c.lstrip("#") for c in df.columns]
        df = df.rename(columns={"X": "x", "Y": "y", "feature": "gene", "Feature": "gene"})
        if args.bbox:
            df = df[(df.x >= x0) & (df.x < x1) & (df.y >= y0) & (df.y < y1)].reset_index(drop=True)
        genes, factors = split_list(args.genes), parse_factors(args.factors)
        tokens, labels, classes, info = tokens_from_molecules(df, genes, factors, args.layer, args.pixel_um,
                                                              args.other, args.gene_other)
        paths = run_coexp(tokens, labels, classes, args.out, args.punkst, args.radii, args.window_um, args.threads,
                          args.jobs, args.work, args.keep_work, args.keep_tokens, args.roi_run, args.reuse,
                          args.dry_run, args.order, None, args.boot, args.seed, args.min_o, args.min_e,
                          args.min_windows, args.min_points, args.min_window_tokens, args.spectrum_stat,
                          area_fn=area_fn, inputs={"molecules": file_info(args.molecules)}, token_info=info,
                          min_window_area=args.min_window_area, min_ci_windows=args.min_ci_windows)
    except CoexpInputError as e:
        log(f"error: {e}")
        return EXIT_INPUT
    except CoexpError as e:
        log(f"error: {e}")
        return EXIT_TOOL
    for p in paths:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
