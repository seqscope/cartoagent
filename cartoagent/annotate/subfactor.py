"""Sub-factorize: refit the hexagons one or a few programs dominate at a child K, record the lineage, and mark every
label that depended on those programs stale in the Labels store.

Library behind `cartoagent annotate subfactorize` (cartoagent/commands/_annotate/subfactorize.py). Ported from
carto-ops cartoops/subfactor.py (subfactorize, dependents, stale labels, children, fit id, lineage, stale report);
see PROVENANCE.tsv. The fits are local punkst topic-model runs on a subset of a `fit prep` directory
(docs/adr/0005-local-punkst-fits-on-catalog-extracts.md); only Catalog data goes in.

  1 inputs      a Labels store of one Model (names/<alias>[.<sample>].<model>.labels.json) at the current build of
                its Catalog, a `fit prep` directory of that Model (hex.txt, hex.json, <model>.results.tsv: the
                Catalog's theta per hexagon) and, for the dependents, the partitions (region and domain GeoJSON,
                e.g. from `domains partition`) whose labels the store holds. A store that holds labels of a region
                layer or of domains whose partition is not given refuses: their dependents could not be found.
                Program ids must be factor ids of the store and of the results file, given once each.
  2 subset      the prep hexagons whose top program (the argmax of their Catalog theta) is in the program set.
                The results rows are joined to hex.txt on (key, x, y); a results row with no hex row refuses (not
                this prep's results). Hexagons without a theta row (or with an all-zero row) are not in the subset;
                a prep holds only hexagons with molecules, so there is no separate in-tissue mask. Fewer than
                max(min_rows, k) hexagons refuse. The subset is written with hexgrid.write_hex in hex.txt order
                (hex_sub.txt, hex_sub.json, hex_sub.feature.stats.tsv; every selected row kept, keys unchanged).
  3 fit         fit(hex, meta, features, k, seed, prefix) -> <prefix>.results.tsv, once per seed (>= 2 distinct
                seeds, sorted: the smallest seed is the reference). The command's fitter is PunkstFit (punkst
                topic-model through fitprep.topic_model and tools.run; an existing results file is reused); tests
                inject a mock. Seeds run side by side as the usable cores allow. Each results file is read on the
                subset rows (key and coordinates, tissue.peel.labels_on); more than missing_max of the rows without
                a result refuses; <prefix>.model.tsv must sit beside it with factor columns exactly 0..k-1 and the
                same genes in every seed. The fit id hashes the store build, the programs, k, the sorted seeds, the
                fitter's settings, the subset's hex keys and the features file: one fit id is recorded once per
                lineage (a repeat refuses, whatever the seed order).
  4 children    the reference seed's factors are the children <op>.<j>: their share of the reference argmax, top
                genes (share of the beta column) and specific genes (log2 of P(g|j) / P(g|not j), share >=
                spec_share_min), and their partners in every other seed (Hungarian on the beta cosine over shared
                genes; n_seeds = 1 + the seeds whose partner has cosine >= cos_min; stable when n_seeds >=
                seeds_min). Seed agreement = the adjusted Rand index of the argmax over every seed pair, on the
                rows both seeds kept (ari_mean, ari_min).
  5 stale       the dependents of the programs: the programs themselves (their name covers what is now split),
                every domain whose top factor is one of them, and every region (each layer) whose factor mix lists
                one at a share >= min_share (default 0: any listed) or that holds a dependent domain. A labelled
                dependent is marked stale in the Labels store (stale, stale_reason; its label, evidence and history
                stay); an unlabelled one is listed in the op's `unlabelled`, not invented. The next pass that labels
                an item clears its stale flag (labels.merge).
  6 write       every refusal comes before the first write (the subset and the fits, in <out>/<fit id>/); after the
                fits every results file is checked before the store or the lineage is touched. Then the stale marks
                (one write of the store), then the lineage = {name, build, ops: [...]}: by default <stem>.lineage.json
                beside the Labels store (nametable.lineage_path), the file `annotate combine`, `status` and `round`
                read, so combine (C<n>) and sub-factorize (S<n>) ops share one file and one numbering. The op records
                parents -> children with the fit id, seeds, k, settings and seed agreement; the paths it holds (dir,
                subset, store, prep, features, fit results / model, the arguments of the punkst commands) are
                relative to the lineage file's folder, so a tracked names/ folder holds no machine-specific path. A
                dry run reports the subset, the dependents and the punkst commands, and writes nothing.

The children are a Runbook model, not a Catalog model: no Names table row and no Labels store entry is made for
them (ADR 0005); the parent Model, its theta and its labels stay valid.

Values (docs/adr/0006-parameter-files.md): min_rows, missing_max, cos_min, seeds_min and spec_share_min have no code
default (module `subfactor` of a Parameter file, or flags); top_genes is a display count (INHERITED 8). The subset
rule (top program in the set) and the reference seed (the smallest) stay in code.
"""

import datetime as _dt
import hashlib
import json
import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

import numpy as np

from cartoagent import fitprep, hexgrid, labels as L, tools
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

TOOL = "subfactorize"
MODULE = "subfactor"                 # Parameter-file module of this command's values
TOP_GENES = 8                        # INHERITED: carto-ops subfactor K_TOP (genes listed per child; display count)
TOP_GENES_PROVENANCE = "INHERITED: carto-ops subfactor child_top_genes = 8 (genes listed per child, a display count)"
SEEDS = (1, 2, 3)                    # a run parameter (which RNG seeds), not a gate
SETTING_KEYS = ("min_rows", "missing_max", "top_genes", "cos_min", "seeds_min", "spec_share_min")


class SubfactorError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


def _sig(v, digits=4):
    """v to `digits` significant digits (a small positive value stays positive)."""
    return float(f"{float(v):.{digits}g}")


# ---------------------------------------------------------------- 1 inputs

def program_ids(programs, valid, least=1):
    """Sorted int program ids, each in `valid` (factor id strings), given once, at least `least`."""
    ps = list(programs)
    if any(isinstance(p, bool) for p in ps):
        raise SubfactorError(f"programs {ps!r}: integers")
    try:
        ints = [int(p) for p in ps]
    except (TypeError, ValueError):
        raise SubfactorError(f"programs {ps!r}: integers") from None
    errs = []
    if len(ints) < least:
        errs.append(f"{len(ints)} program(s) given, at least {least} needed")
    if len(set(ints)) != len(ints):
        errs.append(f"repeated program(s) {sorted({p for p in ints if ints.count(p) > 1})}")
    bad = sorted({p for p in ints if str(p) not in valid})
    if bad:
        errs.append(f"program(s) {bad} are not factors of this Model ({len(valid)} factors)")
    if errs:
        raise SubfactorError("; ".join(errs))
    return sorted(ints)


def check_settings(s):
    """The validated settings dict {min_rows, missing_max, top_genes, cos_min, seeds_min, spec_share_min}."""
    missing = [k for k in SETTING_KEYS if s.get(k) is None]
    if missing:
        raise SubfactorError(f"settings missing: {', '.join(missing)}")

    def _int(k, lo):
        v = s[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v) or int(v) < lo:
            raise SubfactorError(f"{MODULE}.{k} must be an integer >= {lo}, got {v!r}")
        return int(v)

    def _frac(k):
        v = s[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (math.isfinite(v) and 0 <= v <= 1):
            raise SubfactorError(f"{MODULE}.{k} must be a number in [0, 1], got {v!r}")
        return float(v)
    return {"min_rows": _int("min_rows", 1), "missing_max": _frac("missing_max"), "top_genes": _int("top_genes", 1),
            "cos_min": _frac("cos_min"), "seeds_min": _int("seeds_min", 1), "spec_share_min": _frac("spec_share_min")}


def check_seeds(seeds):
    seeds = list(seeds)
    if any(isinstance(s, bool) or not isinstance(s, int) for s in seeds) or len(set(seeds)) != len(seeds) \
            or len(seeds) < 2:
        raise SubfactorError(f"seeds {seeds!r}: at least 2 distinct integers (seed agreement needs two fits)")
    return sorted(seeds)        # canonical order: the reference seed never depends on the order given


def lineage_path(store_path):
    """The default lineage of a Labels store: <stem>.lineage.json beside it (the file combine, status and round
    read; nametable.lineage_path)."""
    from cartoagent.annotate.nametable import lineage_path as beside
    return beside(store_path)


def load_lineage(path, name, build):
    """(path, lineage) of the lineage file at `path`, or a fresh {name, build, ops: []} when it is missing; another
    name or build refuses (program ids differ between builds)."""
    p = Path(path)
    if not p.is_file():
        return p, {"name": name, "build": build, "ops": []}
    try:
        lin = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SubfactorError(f"cannot read {p}: {e}") from e
    if not isinstance(lin, dict) or not isinstance(lin.get("ops"), list):
        raise SubfactorError(f"{p}: not a lineage file ({{'name', 'build', 'ops'}})")
    if lin.get("name") != name or lin.get("build") != build:
        raise SubfactorError(f"{p}: lineage of {lin.get('name')!r} build {lin.get('build')!r}, this store is "
                             f"{name!r} build {build!r}: program ids differ between builds; give another --lineage")
    return p, lin


def _rel(p, base):
    """`p` relative to the folder `base` (both resolved), with '/' separators."""
    return Path(os.path.relpath(Path(p).resolve(), base)).as_posix()


def _portable(rec, base):
    """The op record as written to the lineage: every path relative to `base` (the lineage file's folder); in the
    punkst commands, absolute path arguments made relative and the executable reduced to its name."""
    def cmd(c):
        if c is None:
            return None
        out = []
        for n, t in enumerate(map(str, c)):
            if os.path.isabs(t):
                t = Path(t).name if n == 0 else _rel(t, base)
            out.append(t)
        return out
    op = dict(rec)
    for key in ("dir", "subset", "store", "prep", "features"):
        if op.get(key) is not None:
            op[key] = _rel(op[key], base)
    op["fits"] = [dict(f, results=_rel(f["results"], base), model=_rel(f["model"], base),
                       **({"command": cmd(f["command"])} if "command" in f else {}))
                  for f in rec.get("fits") or []]
    op["paths"] = "relative to this lineage file's folder"
    return op


def _next_id(lin, prefix):
    return f"{prefix}{1 + sum(1 for o in lin['ops'] if str(o.get('op', '')).startswith(prefix))}"


def _cur_label(store, kind, i):
    e = ((store.get("labels") or {}).get(kind) or {}).get(str(i))
    return e.get("label") if isinstance(e, dict) and str(e.get("label") or "").strip() else None


def _labelled(store, kind):
    return any(_cur_label(store, kind, i) for i in ((store.get("labels") or {}).get(kind) or {}))


def check_partitions(store, parts, store_path="store"):
    """Refuse a partition the store recorded under another key (markerref.check_store_partitions), and a store
    that holds labels of a region layer or of domains whose partition is not given."""
    from cartoagent.annotate.markerref import check_store_partitions, partition_ids
    check_store_partitions(store, parts, store_path)
    ids, _, dom, _ = partition_ids(parts)
    missing = []
    for kind in sorted((store.get("labels") or {})):
        if kind.startswith(L.REGION_PREFIX) and kind not in ids and _labelled(store, kind):
            missing.append(f"{kind} (give --regions {kind[len(L.REGION_PREFIX):]}=PARTITION.geojson)")
        elif kind == "domain" and dom is None and _labelled(store, kind):
            missing.append("domain (give the Domain partition that holds the domains with --regions)")
    if missing:
        raise SubfactorError(f"{store_path}: holds labels of {'; '.join(missing)}: their dependents on the "
                             "programs cannot be found without the partition")


# ---------------------------------------------------------------- 2 the prep and its subset

def prep_files(prep_dir, model):
    """The prep paths of `model` (hexgrid.prep_paths); hex.txt, hex.json and <model>.results.tsv must exist."""
    p = hexgrid.prep_paths(prep_dir, model)
    for key in ("hex", "meta", "results"):
        if not p[key].is_file():
            what = f"a `fit prep` directory of {model} (run `cartoagent fit prep -m {model}`)"
            raise SubfactorError(f"{p[key]} not found: {prep_dir} is not {what}")
    return p


def prep_pitch(meta, model=None):
    """The prep's hexagon pitch: hex.json hex_grid_dist, else hex_size x sqrt(3), else the model id's t<w>."""
    if meta.get("hex_grid_dist"):
        return float(meta["hex_grid_dist"])
    if meta.get("hex_size"):
        return float(meta["hex_size"]) * math.sqrt(3)
    if model:
        return fitprep.model_pitch(model)
    raise SubfactorError("the prep's hex.json gives no hex_grid_dist or hex_size: the hexagon pitch is unknown")


def read_hex_index(hex_path):
    """(keys, x, y) per hex.txt row (hexgrid.iter_hex checks every line)."""
    ks, xs, ys = [], [], []
    for k, hx, hy, _, _ in hexgrid.iter_hex(hex_path):
        ks.append(k); xs.append(hx); ys.append(hy)
    return ks, np.asarray(xs, np.float64), np.asarray(ys, np.float64)


def top_programs(results_path, keys, x, y, pitch):
    """(top factor id per hex row, -1 without a theta row or with an all-zero row; factor ids of the results).
    Results rows are joined to the hex rows on (key, x, y) rounded to coord_decimals(pitch); a results row with no
    hex row, or two hex rows on one (key, x, y), refuse."""
    r = hexgrid.read_results(results_path)
    dec = hexgrid.coord_decimals(pitch, 2)
    pos = {}
    for i, (k, a, b) in enumerate(zip(keys, x, y)):
        key = (k, round(float(a), dec), round(float(b), dec))
        if key in pos:
            raise SubfactorError(f"hex.txt rows {pos[key]} and {i} share key and centre {key}: not a prep hex file")
        pos[key] = i
    top = np.full(len(keys), -1, np.int64)
    fid = np.asarray(r.factors, np.int64)
    lost = 0
    first = None
    for j, k in enumerate(r.keys):
        i = pos.get((k, round(float(r.xy[j, 0]), dec), round(float(r.xy[j, 1]), dec)))
        if i is None:
            lost += 1
            first = first if first is not None else j
            continue
        row = r.theta[j]
        if row.size and float(row.max()) > 0:
            top[i] = int(fid[int(np.argmax(row))])
    if lost:
        raise SubfactorError(f"{results_path}: {lost:,} results row(s) have no hex.txt row with the same key and "
                             f"centre (first: row {first + 2}): not this prep's results")
    return top, [int(f) for f in fid]


def write_subset(hex_path, keep, out_hex, pitch):
    """Write the kept hex.txt rows, in order, as a punkst prep (hexgrid.write_hex: out_hex, its .json and
    .feature.stats.tsv, every kept row written, keys unchanged). Returns the row count."""
    from scipy import sparse
    meta = hexgrid.read_hex_meta(hex_path)
    feats = hexgrid.feature_names(hex_path)
    ks, xs, ys, indptr, idx, cnt = [], [], [], [0], [], []
    for i, (k, hx, hy, _, tk) in enumerate(hexgrid.iter_hex(hex_path)):
        if not keep[i]:
            continue
        ks.append(k); xs.append(hx); ys.append(hy)
        idx.append(tk[:, 0]); cnt.append(tk[:, 1]); indptr.append(indptr[-1] + len(tk))
    ind = np.concatenate(idx) if idx else np.zeros(0, np.int64)
    dat = np.concatenate(cnt) if cnt else np.zeros(0, np.int64)
    m = sparse.csr_matrix((dat, ind, np.asarray(indptr, np.int64)), shape=(len(ks), len(feats)), dtype=np.int64)
    order = hexgrid.write_hex(out_hex, np.asarray(xs), np.asarray(ys), m, feats, pitch,
                              keys=np.asarray(ks, dtype=object), seed=int(meta.get("seed", 1)), min_count=0,
                              sort_keys=False)
    if len(order) != len(ks) or (len(order) and not np.array_equal(order, np.arange(len(ks)))):
        raise SubfactorError(f"{out_hex}: the subset was not written row for row")
    return len(order)


def fit_id(build, programs, k, seeds, settings_key, keys, features):
    """The id of one child fit: a hash of the build, programs, K_child, the sorted seeds, the fitter's settings,
    the subset's hex keys and the features file."""
    h = hashlib.sha256(json.dumps([build, list(programs), int(k), sorted(seeds), settings_key],
                                  sort_keys=True, default=str).encode())
    h.update("\n".join(keys).encode())
    h.update(L.file_sha(features).encode())
    return "sf" + h.hexdigest()[:10]


# ---------------------------------------------------------------- 3 the fitter

class PunkstFit:
    """fit(hex, meta, features, k, seed, prefix) -> <prefix>.results.tsv: punkst topic-model with --transform and
    --reproducible-init through fitprep.topic_model (tools.run), the command `fit lda` runs. epochs: n_epochs, or
    max(min_epochs, round(unit_epochs / n_units)). An existing non-empty results file is reused. Under a dry run
    nothing runs: the command is recorded (tools.commands_run) and n_units comes from the caller."""

    plans = True                     # under a dry run, calling it records the punkst command and writes nothing

    def __init__(self, n_epochs=None, unit_epochs=None, min_epochs=None, minibatch=None, min_count_train=None,
                 reproducible_init=True, threads=None, extra=()):
        if n_epochs is None and (unit_epochs is None or min_epochs is None):
            raise SubfactorError("PunkstFit: give n_epochs, or unit_epochs and min_epochs (the epochs rule)")
        self.n_epochs, self.unit_epochs, self.min_epochs = n_epochs, unit_epochs, min_epochs
        self.minibatch, self.min_count_train = minibatch, min_count_train
        self.reproducible_init, self.threads, self.extra = bool(reproducible_init), threads, list(extra)
        self.records = {}

    def epochs(self, n_units):
        if self.n_epochs is not None:
            return int(self.n_epochs)
        return fitprep.epochs(n_units, self.unit_epochs, self.min_epochs)

    def key(self):
        """The settings that identify a fit (part of the fit id)."""
        return {"n_epochs": self.n_epochs, "unit_epochs": self.unit_epochs, "min_epochs": self.min_epochs,
                "minibatch": self.minibatch, "min_count_train": self.min_count_train,
                "reproducible_init": self.reproducible_init, "extra": self.extra}

    def n_threads(self):
        return tools.threads() if self.threads is None else int(self.threads)

    def __call__(self, hexr, metar, feat, K, seed, prefix, n_units=None):
        n = int(n_units) if n_units is not None else fitprep.n_units(metar)
        r = fitprep.topic_model(hexr, metar, feat, K, seed, prefix, self.epochs(n), minibatch=self.minibatch,
                                min_count_train=self.min_count_train, reproducible_init=self.reproducible_init,
                                extra=self.extra, threads=self.n_threads())
        self.records[int(seed)] = {"reused": r["reused"], "n_epochs": self.epochs(n),
                                   "command": None if r["command"] is None else [str(c) for c in r["command"]]}
        return f"{prefix}.results.tsv"


def _workers(fit, n_seeds):
    """Seed fits at once: as many as fit in the usable cores at the fitter's threads (1 for a fitter without)."""
    from cartoagent.tissue.peel import usable_cores
    t = fit.n_threads() if hasattr(fit, "n_threads") else 1
    return max(1, min(int(n_seeds), usable_cores() // max(1, int(t))))


def read_model_k(model_tsv, k):
    """(genes, beta (G, k)) of a model whose factor columns are exactly 0..k-1."""
    with open(model_tsv) as fh:
        hdr = fh.readline().rstrip("\n").split("\t")
    fcols = [c for c in hdr[1:] if c.strip().lstrip("-").isdigit()]
    if fcols != [str(i) for i in range(k)]:
        raise SubfactorError(f"{model_tsv}: factor columns {fcols[:6]} ({len(fcols)}), not 0..{k - 1}")
    genes, B = hexgrid.read_model(model_tsv, k)
    if len(set(genes)) != len(genes):
        raise SubfactorError(f"{model_tsv}: repeated gene names")
    return genes, B


def read_child(res, k, keys, x, y, pitch, missing_max):
    """(argmax per subset row, -1 where the fit dropped it; genes; beta (G, k); model path) of one child fit."""
    from cartoagent.tissue.peel import labels_on
    if not (isinstance(res, (str, Path)) and os.path.isfile(res)):
        raise SubfactorError(f"the fitter returned {res!r}: no results file")
    res = str(res)
    if not res.endswith(".results.tsv"):
        raise SubfactorError(f"{res}: not <prefix>.results.tsv (its model.tsv is read beside it)")
    try:
        lab = labels_on(res, k, keys, x, y, tol=hexgrid.join_tol(pitch)).astype(np.int64)
    except UserFixableError as e:
        raise SubfactorError(f"{res}: {e}") from e
    miss = float((lab < 0).mean()) if len(lab) else 0.0
    if miss > missing_max:
        raise SubfactorError(f"{res}: {miss:.2%} of the {len(lab):,} subset rows have no result (> "
                             f"{missing_max:.2%}, {MODULE}.missing_max)")
    mod = res[:-len(".results.tsv")] + ".model.tsv"
    if not os.path.isfile(mod):
        raise SubfactorError(f"{mod}: missing (each child fit needs its model.tsv beside its results.tsv)")
    genes, B = read_model_k(mod, k)
    return lab, genes, B, mod


# ---------------------------------------------------------------- 4 children

def _unit_cols(B):
    B = np.asarray(B, np.float64)
    B = B / np.maximum(B.sum(0, keepdims=True), 1e-300)
    return B / np.maximum(np.linalg.norm(B, axis=0, keepdims=True), 1e-300)


def program_match(genes_a, B_a, genes_b, B_b):
    """Hungarian matching of two models' programs on the beta cosine over their shared genes (each column divided
    by its sum, then L2) -> [(a, b, cos)] in a order; [] without a shared gene (not comparable, not 'no match')."""
    from scipy.optimize import linear_sum_assignment
    ib = {g: i for i, g in enumerate(genes_b)}
    shared = [(i, ib[g]) for i, g in enumerate(genes_a) if g in ib]
    if not shared:
        return []
    ia, jb = np.array(shared).T
    C = _unit_cols(np.asarray(B_a)[ia]).T @ _unit_cols(np.asarray(B_b)[jb])
    r, c = linear_sum_assignment(-C)
    return [(int(a), int(b), float(C[a, b])) for a, b in zip(r, c)]


def seed_stability(models, cos_min, seeds_min):
    """One row per program of the first model: {program, partners {i: (partner, cos)} for every other model i (1,
    2, ...; partner -1 and cos None without a match), n_seeds = 1 + the models whose partner has cos >= cos_min,
    stable = n_seeds >= seeds_min}."""
    g1, B1 = models[0]
    match = [{a: (b, c) for a, b, c in program_match(g1, B1, g, B)} for g, B in models[1:]]
    rows = []
    for a in range(np.asarray(B1).shape[1]):
        part, n = {}, 1
        for i, m in enumerate(match, start=1):
            b, c = m.get(a, (-1, None))
            part[i] = (int(b), None if c is None or not math.isfinite(c) else c)
            n += int(c is not None and math.isfinite(c) and c >= cos_min)
        rows.append({"program": a, "partners": part, "n_seeds": n, "stable": n >= seeds_min})
    return rows


def gene_tables(genes, B, k_top, spec_share_min):
    """[{top [[gene, share]], specific [[gene, log2 fold]]}] per column of a (G, K) model: share = beta / its
    column sum; fold = P(g|k) / P(g|not k); specific genes need share >= spec_share_min and fold > 1."""
    B = np.asarray(B, np.float64)
    ck, cg, tot = B.sum(0), B.sum(1), B.sum()
    if (ck <= 0).any():
        raise SubfactorError(f"child factor(s) {[int(j) for j in np.flatnonzero(ck <= 0)]} have no gene weight")
    share = B / ck[None, :]
    rest = (cg[:, None] - B) / np.maximum(tot - ck, 1e-300)[None, :]
    with np.errstate(divide="ignore"):
        fc = np.log2(np.maximum(share, 1e-300) / np.maximum(rest, 1e-300))
    out = []
    for j in range(B.shape[1]):
        s = share[:, j]
        top = np.argsort(-s, kind="stable")[:k_top]
        good = (s >= spec_share_min) & (fc[:, j] > 0)
        sp = [g for g in np.argsort(-np.where(good, fc[:, j], -np.inf), kind="stable")[:k_top] if good[g]]
        out.append({"top": [[genes[g], _sig(s[g])] for g in top],
                    "specific": [[genes[g], _sig(fc[g, j])] for g in sp]})
    return out


def children(op, labs, models, seeds, k, settings):
    """(child records, ari_mean, ari_min, ari pairs) of one child fit; seeds[0] is the reference."""
    from cartoagent.modelqc import adjusted_rand
    pairs = []
    for a, b in combinations(range(len(labs)), 2):
        m = (labs[a] >= 0) & (labs[b] >= 0)
        pairs.append([int(seeds[a]), int(seeds[b]), round(adjusted_rand(labs[a][m], labs[b][m]), 4) if m.any()
                      else None])
    st = seed_stability(models, settings["cos_min"], settings["seeds_min"])
    g0, B0 = models[0]
    gt = gene_tables(g0, B0, settings["top_genes"], settings["spec_share_min"])
    ref = labs[0][labs[0] >= 0]
    share = np.bincount(ref, minlength=k) / max(len(ref), 1)
    out = []
    for j in range(k):
        r = st[j]
        part = {str(seeds[i]): {"partner": b, "cos": None if c is None else round(c, 4)}
                for i, (b, c) in r["partners"].items()}
        out.append({"id": f"{op}.{j}", "factor": j, "share": _sig(share[j]), "top": gt[j]["top"],
                    "specific": gt[j]["specific"], "partners": part, "n_seeds": r["n_seeds"],
                    "stable": bool(r["stable"])})
    ari = [p[2] for p in pairs if p[2] is not None]
    return (out, round(float(np.mean(ari)), 4) if ari else None, round(float(np.min(ari)), 4) if ari else None,
            pairs)


# ---------------------------------------------------------------- 5 stale

def dependents(parts, programs, include_programs=True, min_share=0.0):
    """{kind: {id: reason}} of the items that depend on `programs` (module docstring, step 5); ids as strings in id
    order. parts: partitions read with markerref.read_partition."""
    ch = {int(p) for p in programs}
    out = {}
    if include_programs:
        out["factor"] = {str(p): f"factor {p} was sub-factorized" for p in sorted(ch)}
    dom = {}
    for P in parts:
        for i, d in P["domains"].items():
            if d.get("factor") is not None and int(d["factor"]) in ch:
                dom[str(i)] = f"domain of factor {int(d['factor'])}"
    if dom:
        out["domain"] = dict(sorted(dom.items(), key=lambda t: L._id_order(t[0])))
    fac_of = {str(i): d.get("factor") for P in parts for i, d in P["domains"].items()}
    for P in parts:
        ent = {}
        for r, e in P["regions"].items():
            why = [f"lists factor {int(p)} (share {float(s):.3g})" for p, s in e.get("comp", [])
                   if int(p) in ch and float(s) >= min_share]
            why += [f"holds domain {int(d)} (factor {fac_of[str(d)]})" for d in e.get("members", [])
                    if d is not None and str(d) in dom]
            if why:
                ent[str(r)] = "; ".join(why)
        if ent:
            out[L.REGION_PREFIX + P["layer"]] = dict(sorted(ent.items(), key=lambda t: L._id_order(t[0])))
    return out


def stale_marks(deps, store, op_ref):
    """({kind: {id: stale_reason}} of the labelled dependents, {kind: [ids]} of the unlabelled ones)."""
    marks, unl = {}, {}
    for kind, ent in deps.items():
        for i, why in ent.items():
            if _cur_label(store, kind, i) is None:
                unl.setdefault(kind, []).append(i)
            else:
                marks.setdefault(kind, {})[i] = f"{TOOL} {op_ref}: {why}; re-tag"
    return marks, unl


def mark_stale(store_path, marks, build):
    """Mark the labels of `marks` ({kind: {id: reason}}) stale in one write of the store (labels.mark_stale, with a
    reason per id). The store must be of `build`; unknown kinds or ids refuse and nothing is written."""
    sp = Path(store_path)
    store = L._load_same_build(sp, build)
    valid = L.valid_ids(store)
    errs = [f"{kind}: unknown ids {sorted(set(ent) - valid.get(kind, set()))[:6]}" for kind, ent in marks.items()
            if set(ent) - valid.get(kind, set())]
    if errs:
        raise SubfactorError(f"{sp}: " + "; ".join(errs))
    for kind, ent in marks.items():
        cur = store["labels"].setdefault(kind, {})
        for i, reason in ent.items():
            e = cur.setdefault(str(i), {})
            e["stale"] = True
            e["stale_reason"] = reason
    L._dump(sp, store)
    return {k: sorted(v, key=L._id_order) for k, v in marks.items()}


def stale_items(store):
    """{kind: {id: {label, stale_reason, pass}}} of the labels marked stale (awaiting re-tagging)."""
    out = {}
    for kind, ent in (store.get("labels") or {}).items():
        for i, e in (ent.items() if isinstance(ent, dict) else ()):
            if isinstance(e, dict) and e.get("stale") and e.get("label"):
                out.setdefault(kind, {})[str(i)] = {"label": e["label"], "stale_reason": e.get("stale_reason", ""),
                                                    "pass": e.get("pass")}
    return out


def stale_report(store_path, lineage=None):
    """{"labels": stale_items, "unlabelled": {kind: [ids]}}: the lineage's unlabelled dependents that still have no
    label. lineage: the lineage file (default: <stem>.lineage.json beside the store; missing = no op yet)."""
    store = L.load(store_path)
    unl = {}
    lp = Path(lineage) if lineage is not None else lineage_path(store_path)
    if lp.is_file():
        _, lin = load_lineage(lp, store["name"], store["build"])
        for o in lin["ops"]:
            for kind, ids in (o.get("unlabelled") or {}).items():
                for i in ids:
                    if _cur_label(store, kind, i) is None and i not in unl.get(kind, []):
                        unl.setdefault(kind, []).append(i)
    return {"labels": stale_items(store), "unlabelled": {k: sorted(v, key=L._id_order) for k, v in unl.items()}}


def _counts(d):
    return {k: len(v) for k, v in d.items()}


# ---------------------------------------------------------------- 2-6 subfactorize

def subfactorize(store_path, prep_dir, model, programs, k, out_dir, fit, settings, seeds=SEEDS, parts=(),
                 features=None, build=None, min_share=0.0, note="", dry_run=False, today=None, lineage=None,
                 store=None):
    """Refit the hexagons the program set dominates at K_child = k (module docstring). fit(hex, meta, features, k,
    seed, prefix) -> results.tsv (PunkstFit, or a mock). settings: {min_rows, missing_max, top_genes, cos_min,
    seeds_min, spec_share_min}. build: the current build key of the store's Model (labels.build_key); None reads
    the store's own. lineage: the lineage file (default: <stem>.lineage.json beside the store); the fit folders go
    under out_dir. store: a store dict to read instead of the file, under dry_run only (a dry run on a store that
    is not written yet). Returns the op record with absolute paths (the dry-run record under dry_run)."""
    S = check_settings(settings)
    if isinstance(k, bool) or not isinstance(k, int) or k < 2:
        raise SubfactorError(f"K_child must be an integer >= 2, got {k!r}")
    seeds = check_seeds(seeds)
    if isinstance(min_share, bool) or not isinstance(min_share, (int, float)) or not 0 <= float(min_share) <= 1:
        raise SubfactorError(f"min_share must be a number in [0, 1], got {min_share!r}")
    sp = Path(store_path)
    if store is not None and not dry_run:
        raise SubfactorError("a store dict is read only under a dry run; a run reads the store file")
    if store is None:
        store = L.load(sp) if build is None else L._load_same_build(sp, build)
    build = store["build"]
    name = store["name"]
    ps = program_ids(programs, L.valid_ids(store).get("factor", set()), least=1)
    check_partitions(store, parts, sp)
    pf = prep_files(prep_dir, model)
    feats = Path(features) if features else pf["features"]
    if not feats.is_file():
        raise SubfactorError(f"feature file {feats} not found")
    meta = hexgrid.read_hex_meta(pf["hex"])
    pitch = prep_pitch(meta, model)
    lp, lin = load_lineage(lineage if lineage is not None else lineage_path(sp), name, build)

    keys, hx, hy = read_hex_index(pf["hex"])
    if meta.get("n_units") is not None and int(meta["n_units"]) != len(keys):
        raise SubfactorError(f"{pf['meta']}: n_units {meta['n_units']}, hex.txt has {len(keys):,} rows: not this "
                             "hex file's meta")
    top, fids = top_programs(pf["results"], keys, hx, hy, pitch)
    absent = [p for p in ps if p not in fids]
    if absent:
        raise SubfactorError(f"program(s) {absent} are not factor columns of {pf['results']}")
    keep = np.isin(top, np.asarray(ps, np.int64))
    n_sub, n_theta = int(keep.sum()), int((top >= 0).sum())
    gate = (f"GATE {MODULE}.min_rows={S['min_rows']} subset (top program in {ps}): kept {n_sub:,} of {n_theta:,} "
            f"hexagons with a theta row ({len(keys) - n_theta:,} of {len(keys):,} prep rows have none)")
    log.info(gate)
    if n_sub < max(S["min_rows"], k):
        raise SubfactorError(f"programs {ps}: {n_sub} hexagons have their top program in the set (< "
                             f"{max(S['min_rows'], k)} = max({MODULE}.min_rows, K_child)): too few to refit at "
                             f"K_child = {k}")
    idx = np.flatnonzero(keep)
    skeys = [keys[i] for i in idx]
    skey = fit.key() if hasattr(fit, "key") else None
    fid = fit_id(build, ps, k, seeds, skey, skeys, feats)
    seen = [o["op"] for o in lin["ops"] if o.get("fit_id") == fid]
    if seen:
        raise SubfactorError(f"fit {fid} (programs {ps}, K_child {k}, seeds {seeds}) is already recorded as "
                             f"{seen[0]} in {lp}")
    op = _next_id(lin, "S")
    op_ref = f"{op} (fit {fid})"
    deps = dependents(parts, ps, include_programs=True, min_share=float(min_share))
    marks, unl = stale_marks(deps, store, op_ref)
    fdir = Path(out_dir) / fid
    hs = fdir / "hex_sub.txt"
    ms = hexgrid.meta_path(hs)
    base = {"op": op, "kind": "subfactorize", "store": str(sp.resolve()), "name": name, "build": build,
            "programs": ps, "previous": {str(p): _cur_label(store, "factor", p) for p in ps}, "n_hex": n_sub,
            "n_with_theta": n_theta, "n_prep": len(keys), "k": k, "seeds": seeds, "reference_seed": seeds[0],
            "fit_id": fid, "dir": str(fdir.resolve()), "prep": str(Path(prep_dir).resolve()), "model": model,
            "features": str(feats.resolve()), "lineage": str(lp),
            "settings": S, "fit_settings": skey, "stale": deps, "unlabelled": unl, "gate": gate}
    log.info("%s: sub-factorize programs %s: %s hexagons -> K_child %d x seeds %s (fit %s); stale %s "
             "(unlabelled %s)", op, ps, f"{n_sub:,}", k, seeds, fid, _counts(marks), _counts(unl))
    if dry_run:
        cmds = []
        if getattr(fit, "plans", False) and tools.is_dry_run():   # never run a fitter for real in a dry run
            before = len(tools.commands_run())
            for s in seeds:
                fit(str(hs), str(ms), str(feats), k, s, str(fdir / f"k{k}_s{s}"), n_units=n_sub)
            cmds = tools.commands_run()[before:]
        return dict(base, dry_run=True, commands=cmds, would_mark=marks)

    if write_subset(pf["hex"], keep, hs, pitch) != n_sub:
        raise SubfactorError(f"{hs}: subset written with a row count other than {n_sub}")
    with ThreadPoolExecutor(_workers(fit, len(seeds))) as ex:    # seeds side by side; results in seed order
        res = list(ex.map(lambda s: fit(str(hs), str(ms), str(feats), k, s, str(fdir / f"k{k}_s{s}")), seeds))
    sx, sy = hx[idx], hy[idx]
    labs, models, fits = [], [], []
    for s, r in zip(seeds, res):
        lab, genes, B, mod = read_child(r, k, skeys, sx, sy, pitch, S["missing_max"])
        if models and genes != models[0][0]:
            raise SubfactorError(f"{mod}: genes differ from seed {seeds[0]}'s model (one features file per child "
                                 "fit)")
        labs.append(lab)
        models.append((genes, B))
        rec = {"seed": s, "results": str(Path(r).resolve()), "model": str(Path(mod).resolve()),
               "dropped": int((lab < 0).sum())}
        rec.update(getattr(fit, "records", {}).get(int(s), {}))
        fits.append(rec)
    kids, ari_mean, ari_min, pairs = children(op, labs, models, seeds, k, S)
    rec = dict(base, dir=str(fdir.resolve()), subset=str(hs.resolve()), fits=fits, ari_mean=ari_mean,
               ari_min=ari_min, ari_pairs=pairs, children=kids, note=str(note),
               date=today or _dt.date.today().isoformat())
    lin_op = _portable({k_: v for k_, v in rec.items() if k_ != "lineage"}, lp.parent.resolve())
    new_lin = dict(lin, ops=lin["ops"] + [lin_op])
    L._strict(new_lin)                       # a non-finite number refuses before the store is touched
    marked = mark_stale(sp, marks, build) if marks else {}
    lp.parent.mkdir(parents=True, exist_ok=True)
    L._dump(lp, new_lin)
    rec["marked"] = marked
    return rec
