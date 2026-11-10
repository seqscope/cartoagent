"""Local FICTURE2 output of a Run directory (the fic route, docs/adr/0010-local-ficture2-route.md).

A Run directory is the output root of one cartloader run on this machine:

    <dir>/fic/samples/<s>/ficture.params.json        FICTURE2 output, one folder per Sample (the manifest)
    <dir>/fic/samples/<s>/ficture.<cell>.params.json  cell (segmentation) model manifests (`cell_params`)
    <dir>/fic/ficture.multi.params.json               present for a multi-sample run
    <dir>/cartl/...catalog.yaml                       the Catalog cartloader built from it (optional)

    root = find_run(path)                 # any of <dir>, <dir>/fic, <dir>/cartl[/samples/<s>[/catalog.yaml]]
    cats, multi = local_catalogs(root)    # {cartl folder key or None: catalog.yaml}, multi-catalog.yaml or None
    fs = FicSample(root, "rep1")
    fs.pixel_decode("t12-f48")            # <s>.t12_f48_pixel prefix (.bin/.index), or None
    fs.tiled_prefix()                     # <s>.tiled prefix (.tsv/.index), or None
    index_info(fs.pixel_decode("t12-f48"))  # {mode, k, binary, single_molecule, three_d}

Paths inside the manifests carry the original run's root (`cartostore/2026_05/<collection>/<id>/fic/...`, or an
absolute path of another machine); `FicSample.rebase` maps them under this run's fic/. LDA files are found by
naming convention (`<m>.model.tsv`, `<s>.<m>_pixel.bin`), cell files by their rebased manifest keys.

The route is off in AWS Lambda (`route_allowed`): Lambda reads Catalogs only.

Ported from miniagent (miniagent/miniagent/dataset.py: _Fic, _fic_samples, _local_catalogs, _match_sample,
Dataset._fic_path; miniagent/miniagent/molecules.py: _index_mode, is_single_molecule), with these changes:
rebase splits at the last `/fic/` whose remainder exists, a suffix match of two fic Samples asks the user (exit 3),
a Catalog without a Sample folder is never keyed by a folder name, and every decode_params entry is exposed.
"""

import glob
import json
import logging
import os
import shlex
import struct
from pathlib import Path

import yaml

from cartoagent import paths
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

PARAMS = "ficture.params.json"
MULTI_PARAMS = "ficture.multi.params.json"
CATALOG_NAMES = ("catalog.yaml", "multi-catalog.yaml")
# The options of `spatula pixel2sptsv` that decide which cells and genes the per-cell table keeps (extern/spatula
# cmd_pixel2sptsv.cpp): genes whose count over all molecules in cells is under --min-feature-count are dropped
# first, then cells whose count over the kept genes is under --min-cell-count; --ignore-ids are cell ids meaning
# "not in a cell" (not used when --include-id-list or --exclude-id-list is given); the gene lists, regular
# expressions and substrings keep or drop genes, the id lists keep or drop cells. Absent options take spatula's
# default: 1, 1, SPTSV_IGNORE_IDS, and no gene or cell list.
SPTSV_IGNORE_IDS = "UNASSIGNED,-1,0,NA"   # spatula pixel2sptsv's --ignore-ids default (cmd_pixel2sptsv.cpp)
SPTSV_FILTER_OPTS = {"--min-cell-count": "min_cell_count", "--min-feature-count": "min_feature_count",
                     "--ignore-ids": "ignore_ids",
                     "--include-id-list": "include_id_list", "--exclude-id-list": "exclude_id_list",
                     "--include-feature-list": "include_feature_list", "--exclude-feature-list": "exclude_feature_list",
                     "--include-feature-regex": "include_feature_regex", "--exclude-feature-regex": "exclude_feature_regex",
                     "--include-feature-substr": "include_feature_substr",
                     "--exclude-feature-substr": "exclude_feature_substr"}
SPTSV_FILTER_DEFAULTS = {"min_cell_count": 1, "min_feature_count": 1, "ignore_ids": SPTSV_IGNORE_IDS,
                         **{k: None for k in SPTSV_FILTER_OPTS.values() if k not in ("min_cell_count",
                                                                                      "min_feature_count",
                                                                                      "ignore_ids")}}
MAX_CLIMB = 3          # find_run looks at a path and at most this many parents (cartl/samples/<s>/catalog.yaml)

# punkst index header (extern/punkst/src/tile_io.hpp IndexHeader; src/tileoperator_base.cpp): 8-byte magic
# PUNKST_INDEX_MAGIC 0x50554E4B53544958 little-endian ("XITSKNUP"), then uint32 mode. Format constants.
INDEX_MAGIC = b"XITSKNUP"
MODE_BINARY = 0x1            # binary records (.bin); text (.tsv) otherwise
MODE_3D = 0x10               # 3D coordinates (refused by the fic route)
MODE_SINGLE_MOLECULE = 0x40  # one record per molecule, with its feature (gene)


def _decode_key(decode_id):
    """Comparable form of a decode id: cartloader writes t12_f3_res1 in decode_params and t12-f3-res1 in the
    Catalog."""
    return str(decode_id).strip().replace("_", "-").lower() if decode_id else None


def _canon(model):
    """Same rule as dataset.canonical_model_id: t12_f48 / t12-f48 / t12_f48_pixel -> t12-f48."""
    if model is None:
        return None
    m = str(model).strip().replace("_", "-")
    return m[:-len("-pixel")] if m.endswith("-pixel") else m


def route_allowed():
    """False in AWS Lambda (or while lambda_handler runs a command, CARTOAGENT_LAMBDA=1): the fic route is CLI only."""
    return not (paths.in_lambda() or os.environ.get("CARTOAGENT_LAMBDA", "") not in ("", "0"))


# ---------------------------------------------------------------- discovery

def fic_samples(root):
    """Sorted Sample folder names of fic/samples/*/ficture.params.json under a Run directory ([] when none)."""
    d = Path(root) / "fic" / "samples"
    return sorted(p.parent.name for p in d.glob(f"*/{PARAMS}")) if d.is_dir() else []


def is_run_root(p):
    return bool(fic_samples(p))


def nested_fic(p):
    """<p>/fic when FICTURE2 output sits one level deeper (<p>/fic/fic/samples/*/ficture.params.json), else None."""
    p = Path(p)
    return p / "fic" if p.is_dir() and is_run_root(p / "fic") else None


def find_run(path):
    """The Run directory a path belongs to, or None. The root is the first of `path` (its folder for a file) and
    up to MAX_CLIMB parents that holds fic/samples/*/ficture.params.json, and `path` must be the root itself, lie
    under its fic/ or cartl/, or be its own catalog file, so that <dir>, <dir>/fic, <dir>/cartl,
    <dir>/cartl/samples/<s> and <dir>/cartl/samples/<s>/catalog.yaml all open the same run, while a Catalog kept
    elsewhere under the run (e.g. <dir>/custom/...) stays a plain local Catalog. A nested <dir>/fic/fic is found
    from <dir>/fic (its root), not from <dir> (see nested_fic)."""
    p = Path(os.path.expanduser(str(path))).absolute()
    start = p if p.is_dir() else p.parent
    for d in [start, *start.parents][:MAX_CLIMB + 1]:
        if not is_run_root(d):
            continue
        if p == d or p.parent == d and p.name in CATALOG_NAMES:
            return d
        for sub in ("fic", "cartl"):
            try:
                p.relative_to(d / sub)
                return d
            except ValueError:
                pass
        return None
    return None


def local_catalogs(root):
    """({cartl folder key or None: catalog.yaml Path}, multi-catalog.yaml Path or None) of a Run directory, in
    miniagent's order: cartl/multi-catalog.yaml or <dir>/multi-catalog.yaml (keys: its Samples), else
    cartl/samples/*/catalog.yaml, cartl/*/catalog.yaml (key: the folder name), cartl/catalog.yaml or
    <dir>/catalog.yaml (key None: a Catalog with no Sample folder). A cartl/ without a catalog gives ({}, None)."""
    root = Path(root)
    for base in (root / "cartl", root):
        mc = base / "multi-catalog.yaml"
        if mc.is_file():
            try:
                samples = (yaml.safe_load(mc.read_text()) or {}).get("samples") or {}
            except (OSError, yaml.YAMLError) as e:
                raise UserFixableError(f"cannot read {mc}: {e}") from e
            return {str(s): mc.parent / str(rel) for s, rel in samples.items()}, mc
    found = {}
    cart = root / "cartl"
    for p in sorted(cart.glob("samples/*/catalog.yaml")) + sorted(cart.glob("*/catalog.yaml")):
        found.setdefault(p.parent.name, p)
    for p in (cart / "catalog.yaml", root / "catalog.yaml"):
        if p.is_file():
            found.setdefault(None, p)
    return found, None


def match_samples(keys, samples):
    """{key: fic Sample or None} for Catalog Sample keys (cartl folder names, multi-catalog keys, or None for a
    Catalog with no Sample folder) against the fic Sample folders. A key matches a Sample exactly or by the suffix
    '-<sample>' ('<multi id>-igan' -> 'igan'); a key two Samples match by suffix asks the user (AmbiguousError,
    exit 3). The key None maps to the only fic Sample, and asks when there are several. A key no Sample matches
    maps to None (that Sample has no fic route)."""
    samples = list(samples)
    out = {}
    for key in keys:
        if key is None:
            if len(samples) > 1:
                raise AmbiguousError(f"the Catalog has no Sample folder and fic/samples holds {len(samples)} "
                                     f"Samples ({', '.join(samples)}): point -d at one Sample's catalog or pass "
                                     "--sample", choices=samples)
            out[key] = samples[0] if samples else None
            continue
        key = str(key)
        if key in samples:
            out[key] = key
            continue
        hit = [s for s in samples if key.endswith("-" + s)]
        if len(hit) > 1:
            raise AmbiguousError(f"Catalog Sample '{key}' matches several FICTURE2 Sample folders (fic/samples/) by the end of "
                                 f"its name ({', '.join(hit)})",
                                 choices=hit)
        out[key] = hit[0] if hit else None
    return out


def id_candidates(root):
    """Dataset ids a Run directory may carry, for finding its public copy by id: the folder before the first
    'fic' of the manifests' in_tiled path, then the Run directory's name (its parent's for a nested '<dir>/fic')."""
    root = Path(root)
    out = []
    for s in fic_samples(root):
        try:
            d = json.loads((root / "fic" / "samples" / s / PARAMS).read_text())
        except (OSError, ValueError):
            continue
        parts = str((d.get("in_sge") or {}).get("in_tiled") or "").split("/")
        if "fic" in parts and parts.index("fic") > 0:
            out.append(parts[parts.index("fic") - 1])
    out.append(root.name if root.name != "fic" else root.parent.name)
    return list(dict.fromkeys(x for x in out if x))


# ---------------------------------------------------------------- punkst index header

def _index_file(path):
    s = str(path)
    return Path(s if s.endswith(".index") else s + ".index")


def index_mode(path):
    """punkst index header mode of `<prefix>.index` (or an .index path); UserFixableError for another format."""
    p = _index_file(path)
    try:
        with open(p, "rb") as fh:
            head = fh.read(12)
    except OSError as e:
        raise UserFixableError(f"cannot read {p}: {e}") from e
    if len(head) < 12 or head[:8] != INDEX_MAGIC:
        raise UserFixableError(f"{p} is not a punkst index (no XITSKNUP header)")
    return struct.unpack("<I", head[8:12])[0]


def index_info(path):
    """{mode, k (labels per record: mode >> 16), binary, single_molecule, three_d} of a punkst index."""
    m = index_mode(path)
    return {"mode": m, "k": m >> 16, "binary": bool(m & MODE_BINARY),
            "single_molecule": bool(m & MODE_SINGLE_MOLECULE), "three_d": bool(m & MODE_3D)}


def is_single_molecule(path):
    """True when the records are single molecules with their gene (a decode at pixel_res 0); False for a decode
    on a pixel grid, which needs the tiled molecules (--pts) to be joined."""
    return bool(index_mode(path) & MODE_SINGLE_MOLECULE)


def is_3d(path):
    return bool(index_mode(path) & MODE_3D)


# ---------------------------------------------------------------- one Sample

def _exists_like(p):
    """A file, or a prefix with at least one '<prefix>.<ext>' file."""
    p = Path(p)
    return p.exists() or any(p.parent.glob(glob.escape(p.name) + ".*"))


class FicSample:
    """FICTURE2 output of one Sample of a Run directory: fic/samples/<s>/ficture*.params.json + shared fic/ files.

    root: the Run directory; dir: <root>/fic; sdir: <root>/fic/samples/<s>; manifest: ficture.params.json;
    cell_manifests: {cell model id: cell_params}; multi: a multi-sample run (fic/ficture.multi.params.json).
    (Ported from miniagent/miniagent/dataset.py _Fic and Dataset._fic_path.)"""

    def __init__(self, root, sample):
        self.root = Path(root)
        self.dir = self.root / "fic"
        self.sample = str(sample)
        self.sdir = self.dir / "samples" / self.sample
        p = self.sdir / PARAMS
        if not p.is_file():
            raise UserFixableError(f"{p}: not found (no FICTURE2 output for Sample '{sample}')")
        self.manifest = self._json(p)
        self.multi = (self.dir / MULTI_PARAMS).is_file()
        self.multi_manifest = self._json(self.dir / MULTI_PARAMS) if self.multi else None
        self.train = {}
        for t in self.manifest.get("train_params") or []:
            if isinstance(t, dict) and t.get("model_id"):
                self.train.setdefault(_canon(t["model_id"]), t)
        self.cell_manifests = {}
        self.cell_files = {}
        for cp in sorted(self.sdir.glob("ficture.*.params.json")):
            d = self._json(cp).get("cell_params")
            if isinstance(d, dict):
                cid = _canon(d.get("model_id") or cp.name.split(".")[1])
                self.cell_manifests.setdefault(cid, d)
                self.cell_files.setdefault(cid, cp)

    @staticmethod
    def _json(p):
        try:
            d = json.loads(Path(p).read_text())
        except (OSError, ValueError) as e:
            raise UserFixableError(f"cannot read {p}: {e}") from e
        if not isinstance(d, dict):
            raise UserFixableError(f"{p}: expected a JSON object")
        return d

    def __repr__(self):
        return f"FicSample({str(self.root)!r}, {self.sample!r})"

    def params_files(self):
        """The manifests of this Sample: ficture.params.json, the cell manifests and the multi manifest."""
        out = [self.sdir / PARAMS] + list(self.cell_files.values())
        return out + ([self.dir / MULTI_PARAMS] if self.multi else [])

    # ------------------------------------------------ paths

    def rebase(self, p):
        """A manifest path on this machine: an existing absolute path as is; else the part after the last '/fic/'
        whose remainder exists under this run's fic/ (a file, or a prefix of files), else after the last '/fic/';
        a relative path without '/fic/' is taken under fic/. None for an empty value."""
        if not p:
            return None
        s = str(p)
        if os.path.isabs(s) and _exists_like(s):
            return Path(s)
        probe = s if s.startswith("/") else "/" + s
        cuts = []
        i = probe.find("/fic/")
        while i >= 0:
            cuts.append(probe[i + len("/fic/"):])
            i = probe.find("/fic/", i + 1)
        for rest in reversed(cuts):
            if _exists_like(self.dir / rest):
                return self.dir / rest
        if cuts:
            return self.dir / cuts[-1]
        return Path(s) if os.path.isabs(s) else self.dir / s

    def s(self, name):
        """<sdir>/<sample>.<name>."""
        return self.sdir / f"{self.sample}.{name}"

    def stem(self, model):
        """File stem of a model in fic/: the underscore form (t12_f48) by default, the hyphen form when only that
        exists on disk (externally named models such as sc-level2 keep their hyphens)."""
        dash = _canon(model)
        under = dash.replace("-", "_")
        if under == dash:
            return under
        for c in (under, dash):
            if ((self.dir / f"{c}.model.tsv").exists() or (self.dir / f"{c}.cmap.tsv").exists()
                    or Path(f"{self.s(c)}_pixel.index").exists() or Path(f"{self.s(c)}.results.tsv.gz").exists()):
                return c
        return under

    def models(self):
        """Model ids of this Sample's FICTURE2 output: LDA (and other train_params) models, then cell models."""
        return list(self.train) + [c for c in self.cell_manifests if c not in self.train]

    def is_cell(self, model):
        mid = _canon(model)
        return mid in self.cell_manifests and mid not in self.train

    def decodes(self, model, main=None):
        """Every decode_params entry of a model, each with `layer` (the Layer id: the model id for the main decode,
        '<model>-<decode>' for the others, '<model>-d<i>' for a non-main '<model>_pixel' at position i), `prefix` (rebased pixel_bin_prefix, by convention when the manifest has
        none) and `available` (.bin and .index exist); the main decode comes first. A cell model has one decode
        (its cell_params).

        `main` is the decode_id of the Catalog's model entry: that decode is the model's Layer, as on the PMTiles
        route. cartloader's catalog builder (ficture2_helper.ficture2_params_to_factor_assets) keeps the LAST
        decode_params entry of a model with several, so the position in decode_params is not enough. Without a
        Catalog entry (or no decode matches it) the first entry is the main decode."""
        mid = _canon(model)
        if self.is_cell(mid):
            c = self.cell_manifests[mid]
            pre = self.rebase(c.get("pixel_bin_prefix")) or self.s(f"{self.stem(mid)}.pixel")
            return [{"layer": mid, "model": mid, "decode_id": c.get("model_id") or mid, "prefix": pre,
                     "pixel_res": c.get("pixel_res"), "available": _decode_ok(pre), "params": c}]
        t = self.train.get(mid)
        if t is None:
            return []
        raw = []
        for d in t.get("decode_params") or [{}]:
            if not isinstance(d, dict):
                continue
            did = d.get("decode_id") or f"{self.stem(mid)}_pixel"
            pre = self.rebase(d.get("pixel_bin_prefix"))
            raw.append((d, did, self.s(did) if pre is None else pre))
        want = _decode_key(main)
        main_i = next((i for i, (_, did, _) in enumerate(raw) if want and _decode_key(did) == want), 0)
        out = []
        for i, (d, did, pre) in enumerate(raw):
            cd = _canon(did)
            if i == main_i:
                layer = mid
            elif cd == mid:   # '<m>_pixel' is not the main decode: '<m>-pixel' would read as the model itself
                layer = f"{mid}-d{i}"
            elif cd.startswith(mid + "-"):
                layer = cd
            else:
                layer = f"{mid}-{cd}"
            out.append({"layer": layer, "model": mid, "decode_id": did, "prefix": pre,
                        "pixel_res": d.get("pixel_res"), "available": _decode_ok(pre), "params": d})
        return out[main_i:main_i + 1] + out[:main_i] + out[main_i + 1:]

    def pixel_decode(self, model, layer=None, main=None):
        """Prefix of a model's punkst decode (`<prefix>.bin` + `.index` exist), or None. `layer` picks a further
        decode_params entry by its Layer id, `main` is the Catalog's decode_id of the model (decodes())."""
        for d in self.decodes(model, main=main):
            if (layer is None and d["layer"] == _canon(model)) or (layer is not None and d["layer"] == layer):
                return d["prefix"] if d["available"] else None
        return None

    def tiled_prefix(self):
        """Prefix of the tiled molecules (`<s>.tiled.tsv` + `.index`), or None."""
        cands = [self.rebase((self.manifest.get("in_sge") or {}).get("in_tiled")), self.s("tiled")]
        for p in cands:
            if p is not None and Path(f"{p}.tsv").is_file() and Path(f"{p}.index").is_file():
                return p
        return None

    def hex_results(self, model):
        """Per-Sample hexagon results `<s>.<m>.results.tsv.gz` (theta per hexagon, with x, y), or None."""
        mid = _canon(model)
        t = self.train.get(mid) or {}
        for p in (self.rebase(t.get("fit_path")), self.s(f"{self.stem(mid)}.results.tsv.gz")):
            if p is not None and str(p).endswith(".results.tsv.gz") and p.is_file():
                return p
        return None

    def _cell_key(self, cell, key):
        c = self.cell_manifests.get(_canon(cell)) or {}
        return self.rebase(c.get(key))

    def cluster_path(self, cell):
        """`<s>.<c>.leiden.tsv.gz` (cell_id, cluster), or None."""
        p = self._cell_key(cell, "cluster_path")
        return p if p is not None and p.is_file() else None

    def cell_xy(self, cell):
        """`<s>.<c>.leiden.xy.tsv.gz` (cell_id, X, Y, cluster), or None."""
        p = self._cell_key(cell, "cell_xy_path")
        return p if p is not None and p.is_file() else None

    def sptsv_prefix(self, cell):
        """Prefix of the cell x gene sparse TSV (`<prefix>.tsv` + `.json`), or None."""
        p = self._cell_key(cell, "sptsv_prefix")
        return p if p is not None and Path(f"{p}.tsv").is_file() and Path(f"{p}.json").is_file() else None

    def makefiles(self):
        """The Makefiles cartloader left in this run's fic/ (`*.mk`, `Makefile*`), in name order."""
        out = sorted(self.dir.glob("*.mk")) + sorted(self.dir.glob("Makefile*"))
        return [f for f in dict.fromkeys(out) if f.is_file()]

    def sptsv_filter(self, cell):
        """The filter `spatula pixel2sptsv` applied when this run wrote the per-cell table of a cell model, read from
        the command in the run's own Makefiles (the one whose --out is this Sample's `<s>.<c>.sptsv`):
        {every SPTSV_FILTER_OPTS key (None: not given and no default), ignore_ids_used (False when an id list replaces
        --ignore-ids), defaulted (min counts and ignore ids absent from the command, so spatula's default),
        makefile}. None when no such command is found (filter unknown)."""
        pre = self.sptsv_prefix(cell) or self._cell_key(cell, "sptsv_prefix")
        if pre is None:
            return None
        name = Path(str(pre)).name
        for mk in self.makefiles():
            try:
                lines = mk.read_text(errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if "pixel2sptsv" not in line:
                    continue
                try:
                    words = shlex.split(line)
                except ValueError:
                    continue
                outs = [words[i + 1] for i, w in enumerate(words[:-1]) if w == "--out"]
                if not any(Path(o).name == name for o in outs):
                    continue
                got, defaulted = {}, []
                for opt, key in SPTSV_FILTER_OPTS.items():
                    vals = [words[i + 1] for i, w in enumerate(words[:-1]) if w == opt]
                    if vals:
                        got[key] = int(vals[-1]) if key.startswith("min_") and vals[-1].lstrip("-").isdigit() \
                            else vals[-1]
                    else:
                        got[key] = SPTSV_FILTER_DEFAULTS[key]
                        if got[key] is not None:
                            defaulted.append(key)
                used = not (got.get("include_id_list") or got.get("exclude_id_list"))
                return dict(got, ignore_ids_used=used, defaulted=defaulted, makefile=str(mk))
        return None

    def hex_units(self, width):
        """{'txt', 'json'} of this Sample's hexagon units at a width (`<s>.hex_<N>.txt/.json`), or None. The width
        comes from the caller (a flag or Parameter file); nothing here picks one."""
        n = int(width) if float(width) == int(float(width)) else width
        txt, js = self.s(f"hex_{n}.txt"), self.s(f"hex_{n}.json")
        return {"txt": txt, "json": js} if txt.is_file() and js.is_file() else None

    def model_tsv(self, model):
        """The model matrix of a model in fic/ (`<m>.model.tsv`; a cell model's shared cluster pseudobulk), or None."""
        mid = _canon(model)
        if self.is_cell(mid):
            p = self._cell_key(mid, "shared_cluster_pseudobulk") or self._cell_key(mid, "cluster_pseudobulk")
        else:
            t = self.train.get(mid) or {}
            p = self.rebase(t.get("model_path"))
            if p is None or not p.is_file():
                p = self.dir / f"{self.stem(mid)}.model.tsv"
        return p if p is not None and p.is_file() else None

    def table(self, model, what, level="model"):
        """A small per-model table in fic/ (rgb | model | info | de | post), or None: for a Catalog key the cartl
        Catalog lacks. level 'model' = fit-level tables, else this Sample's decode tables."""
        mid = _canon(model)
        if what == "model":
            return self.model_tsv(mid)
        if self.is_cell(mid):
            shared = level == "model"
            key = {"rgb": "cmap", "info": "shared_cluster_info" if shared else "cluster_info",
                   "de": "shared_cluster_de" if shared else "cluster_de",
                   "post": "cluster_pseudobulk"}.get(what)
            p = self._cell_key(mid, key) if key else None
        else:
            fm = self.stem(mid)
            fit = level == "model"
            p = {"rgb": self.dir / f"{fm}.cmap.tsv",
                 "info": self.dir / f"{fm}.factor.info.tsv" if fit else self.s(f"{fm}_pixel.factor.info.tsv"),
                 "de": self.dir / f"{fm}.bulk_chisq.tsv" if fit else self.s(f"{fm}_pixel.bulk_chisq.tsv"),
                 "post": self.s(f"{fm}_pixel.pseudobulk.tsv.gz")}.get(what)
        return p if p is not None and Path(p).is_file() else None

    def features(self):
        """`<s>.tiled.features.tsv` (gene, count; no header), or None."""
        p = self.s("tiled.features.tsv")
        return p if p.is_file() else None

    def coord_range(self):
        """{xmin, ymin, xmax, ymax} (µm, floats) from `<s>.tiled.coord_range.tsv`, or None."""
        p = self.rebase((self.manifest.get("in_sge") or {}).get("in_minmax"))
        if p is None or not p.is_file():
            p = self.s("tiled.coord_range.tsv")
        if not p.is_file():
            return None
        d = {}
        for ln in p.read_text().splitlines():
            parts = ln.split("\t")
            if len(parts) >= 2:
                d[parts[0].strip()] = parts[1].strip()
        try:
            return {k: float(d[k]) for k in ("xmin", "ymin", "xmax", "ymax")}
        except (KeyError, ValueError):
            return None


def _decode_ok(prefix):
    return prefix is not None and Path(f"{prefix}.bin").is_file() and Path(f"{prefix}.index").is_file()
