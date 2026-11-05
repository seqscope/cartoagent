"""The tissue-domain pipeline: one config per Sample, run as resumable stages on a `fit prep` directory.

Library behind `cartoagent tissue-domains` (cartoagent/commands/tissue_domains.py). Ported from carto-ops
cartoops/tissue_domains.py (see PROVENANCE.tsv). Every decision is made by the stage modules (cartoagent.sections,
cartoagent.tissue.kit / peel / tree / thin / home); this module orders them, records what each stage was built from, and
refuses to reuse a stage that no longer matches its inputs.

Stages (each writes into <out>/<stage>/):
  sections  Tissue section id per hex row: "auto" (sections.hexagon_sections: tissue apart by more than
            sections.hexagon_gap_um of glass), "none" (one section) or a file of one id per hex row (-1 = detect that
            row). Computed once; every later stage reads sections/sections.npz. When detection found more than one
            Tissue section the run stops (exit 3) until the user accepts them (`run --accept-sections`), pins a file
            or sets "none". The acceptance is tied to the sections build (<out>/sections.accepted.json).
  kit       tissue.kit.build on the seed fits of the small-K domain model: slide-wide domains, the gap-rule cut and
            the Tissue classes; each domain's nearest neighbour is searched in its own Tissue section unless
            kit_nn_run_wide. NO-CLEAN-CUT is a completed result: the kit stage completes and the peel does not run.
            A descended kit (floor_rung > 0) stops before the peel (exit 3) until the user rules
            (`run --proceed-descended` or descended_kit_proceed in the config).
  peel      tissue.peel on the kit, two draws (peel/draw1, peel/draw2: their own residue-fit seeds, so they can run as
            two jobs), then the draw of record (the draw with the larger stable share).
  tree      (in place of the peel, regions "tree") tissue.tree.run_tree: tree regions cut from a per-section Ward
            tree, classes by the gap rule, lambda chosen as asked (--lam, --min-classes, --target-classes). A tree
            NO-CLEAN-CUT is a completed result; clean cuts that never reach min_classes stop with exit 3.
  coarse    tissue.thin.results_inputs on the fine model (the prep's <fine>.results.tsv) with the record draw's
            regions as the coarse map (large program domains = components of one stable region >= the kit floor).
  thin      tissue.thin.run_results: small program domains, fragment pools (proposals) and coarse families.
  home      tissue.home: beds -> census -> verdicts (presence rule v1) on the record draw's rows, the large program
            domains, region composition and fragment-pool labels (report only).

Resume and refusal. A stage finishes by writing <stage>/STAGE.json: its key, a summary (`info`), an output manifest
(every file it wrote: size, mtime, blake2b digest) and a build id (the digest of the manifest). A stage whose marker
carries the current key AND whose files still match the manifest is skipped. A different key is STALE, a missing,
resized or rewritten output is DAMAGED, and an unfinished build left by another config (its .BUILDING.json key differs)
is refused too: all three exit 3 with the choices remove (`run --remove-stale` deletes that stage and every later one)
or keep. The key hashes the config entries the stage reads (paths relative to the config file's directory plus each
input file's content digest, so a Runbook moved elsewhere keeps its keys and a file edited in place does not), the
Parameter-file VALUES of the modules the stage reads (a provenance or note edit stales nothing), and each upstream
stage's key and build id (an upstream rebuilt with other outputs stales every consumer). The peel's own key also folds
in both draws' build ids, and both draws must be current before the draw of record is chosen. Every stage holds a lock
(<out>/.<stage>.lock) while it builds, so a second job waits and then skips.

Config (JSON; relative paths resolve against the config file's directory; `cartoagent tissue-domains init` writes one):
  name            short name of the run (peel_<name>_* files, the ds column)                     required
  prep            the `fit prep` directory (hex.txt, hex.json, hex.feature.stats.tsv)            required
  fine            the program model in the prep: <prep>/<fine>.results.tsv and .model.tsv         required
  seeds           the domain model's seed fits (results.tsv paths, reference first; `fit lda`    required
                  writes <prep>/k<K>_s<seed>.results.tsv and .model.tsv). The peel needs >= 2
  lattice_um      hexagon pitch in tissue micrometres                                             required
  params          Parameter files (modules sections, kit, peel, tree_regions, thin_tier,          default: none
                  home_check, tissue_domains); every gate value comes from them (exit 4 when
                  one is missing)
  out             output root                                                                     default "."
  units_per_um    coordinate units per tissue micrometre (the Expansion factor)                   default 1 (Catalog um)
  k, floor_descent  the kit's K and floor rule                                    default kit.k_dom, kit.floor_descent
  floor_area_um2  the peel's domain floor as an area                              default peel.floor_hex18 as an area
  fit_features    features file handed to punkst residue fits                     default the prep's feature stats
  record          record classes of the peel's class veto: "kit" or an npz with `cls`            default "kit"
  sections        "auto" | "none" | file of one id per hex row (-1 = detect)                       default "auto"
  sections_gap_um, sections_min_mm2           default sections.hexagon_gap_um, sections.hexagon_min_mm2
  kit             an existing kit directory used as is (kit_report.txt, domain_map.npz, classes.tsv,
                  prof_genes_x_domains.tsv.gz[, seeds.tsv]) instead of building one
  regions         "peel" | "tree": the Tissue regions route                                        default "peel"
  tree            {"lam": "auto" | lambda, "min_classes": N, "target_classes": N}                  lam "auto"
  noise           {"declared", "known_noise", "noise_candidates", "controls", "drop_genes"}: TSV paths, all optional
  thin            {"n_null", "seed", "enrichment_remainder"}   default tissue_domains.thin_n_null (else 20, DRAFT),
                                                               0, tissue_domains.a23_enrichment_remainder (else false)
  home            {"chunk", "rho_check", "large_domains"}      default 250 (memory only), auto (off when the fine
                                                               theta is the Catalog's projection), tissue_domains.
                                                               home_large_domains (else true, DRAFT)
  descended_kit_proceed, kit_nn_run_wide      default tissue_domains.<key> (else false); in no stage key
  threads         punkst threads of a residue fit (in no key)                                      default --threads
  dataset         where the prep came from (Dataset, Sample, model; written by init, read by no stage)
"""
import contextlib
import gzip
import hashlib
import json
import logging
import os
import shutil
import time

import numpy as np

from cartoagent import __version__, hexgrid
from cartoagent import params as PM
from cartoagent.errors import AmbiguousError, UserFixableError

_LOG = logging.getLogger("cartoagent")

STAGES = ("sections", "kit", "peel", "tree", "coarse", "thin", "home")
ROUTES = ("peel", "tree")                        # the two ways to Tissue regions: one runs, the other is "not used"
DRAWS = (1, 2)
UPSTREAM = {"sections": (), "kit": ("sections",), "peel": ("sections", "kit"), "tree": ("sections",),
            "coarse": ("peel",), "thin": ("coarse",), "home": ("thin",)}
STAGE_KEYS = {                                   # the config entries each stage reads (its key also folds upstream keys)
    "sections": ("hex", "sections", "sections_gap_um", "sections_min_mm2", "lattice_um", "units_per_um"),
    "kit": ("name", "hex", "features", "seeds", "lattice_um", "units_per_um", "k", "floor_descent", "kit_nn_run_wide"),
    "peel": ("name", "meta", "fit_features", "seeds", "floor_area_um2", "record", "k"),
    "tree": ("hex", "features", "seeds", "seed_models", "lattice_um", "units_per_um", "tree"),
    "coarse": ("hex", "fine"),
    "thin": ("fine", "thin"),
    "home": ("name", "hex", "features", "fine", "noise", "home"),
}
PARAM_MODULES = {                                # the Parameter-file modules each stage's code reads (its own and callees')
    "sections": ("sections",),
    "kit": ("kit",),
    "peel": ("peel", "kit", "sections"),
    "tree": ("tree_regions", "kit", "peel"),
    "coarse": ("thin_tier", "kit"),
    "thin": ("thin_tier", "sections"),
    "home": ("home_check", "thin_tier", "sections"),
}
REQUIRED = ("name", "prep", "fine", "seeds", "lattice_um")
OPTIONAL = ("params", "out", "units_per_um", "k", "floor_descent", "floor_area_um2", "fit_features", "record", "sections",
            "sections_gap_um", "sections_min_mm2", "kit", "regions", "tree", "noise", "thin", "home",
            "descended_kit_proceed", "kit_nn_run_wide", "threads", "dataset", "comment")
NOISE_KEYS = {"declared": ("factor", "reason"), "known_noise": ("factor",), "noise_candidates": ("factor",),
              "controls": ("factor", "bed", "role"), "drop_genes": ("gene",)}
TREE_KEYS = ("lam", "min_classes", "target_classes")
KIT_FILES = ("kit_report.txt", "domain_map.npz", "classes.tsv", "prof_genes_x_domains.tsv.gz")
MARKER_FILES = ("STAGE.json", ".STAGE.json.tmp", ".BUILDING.json")
#: Measured hex pitch vs lattice_um x units_per_um (PHYSICAL: a wrong units_per_um is off by a whole factor, a lattice
#: of record by > 33 %; carto-ops' tissue_domains.LATTICE_TOL).
LATTICE_TOL = 0.25
ACCEPTED = "sections.accepted.json"
#: Code defaults of the pipeline's own settings (module tissue_domains), each with its provenance (ADR 0006).
TD_DEFAULTS = {
    "descended_kit_proceed": (False, "CONVENTION: a descended kit stops before the peel until the user rules (exit 3)"),
    "kit_nn_run_wide": (False, "CONVENTION: the gap rule's nearest neighbour is searched within each Tissue section "
                               "(carto-ops ruling); run-wide only for one specimen's serial sections"),
    "home_large_domains": (True, "DRAFT: every coarse domain is its program's large program domain (carto-ops "
                                 "default, no calibration cited)"),
    "thin_n_null": (20, "DRAFT: 20 draws of each thin-tier null (carto-ops example config)"),
    "a23_enrichment_remainder": (False, "DRAFT: thin-tier enrichment against the whole section (carto-ops default "
                                        "off)"),
}
STALE_CHOICES = ["remove: rerun with --remove-stale (deletes this stage and every later stage directory, then "
                 "rebuilds them)", "keep: leave the outputs as they are and stop here"]
SECTIONS_CHOICES = ["accept the detected sections: rerun with --accept-sections",
                    "pin your own grouping: write one section id per hex row to a file and set \"sections\" to it in "
                    "the config", "one section: set \"sections\" to \"none\" in the config"]
DESCENDED_CHOICES = ["proceed at the descended floor: rerun with --proceed-descended (or set descended_kit_proceed "
                     "true in the config)", "stop: keep the kit as the result and do not run the peel"]


class PipelineError(UserFixableError, ValueError):
    """A config, input or stage order the user can fix (exit 4)."""


class StageRefused(AmbiguousError):
    """A stale, damaged or foreign unfinished stage: remove it (and every later stage) or keep it (exit 3)."""

    def __init__(self, msg, stage, path, state):
        super().__init__(msg, choices=STALE_CHOICES)
        self.result = {"gate": "stale-stage", "stage": stage, "path": str(path), "state": state}


class SectionsReview(AmbiguousError):
    """Detected Tissue sections the user has not reviewed (exit 3)."""


class DescendedKit(AmbiguousError):
    """A descended kit: the user rules before the peel runs (exit 3)."""


def _log_default(msg):
    _LOG.info(msg)


# -------------------------------------------------------------------------------------------------------- config ------
def load_config(src, overrides=None):
    """Normalized config dict from a JSON path or a dict (relative paths against the file's directory, or the current
    directory for a dict). overrides: {regions, lam, min_classes, target_classes, descended_kit_proceed} from the
    command line (None = not given). Raises PipelineError (exit 4, also a ValueError) listing every problem."""
    if isinstance(src, dict):
        raw, base = dict(src), os.getcwd()
    else:
        try:
            with open(src) as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            raise PipelineError(f"config {src} not found (`cartoagent tissue-domains init` writes one)") from None
        except ValueError as e:
            raise PipelineError(f"config {src}: not JSON ({e})") from None
        base = os.path.dirname(os.path.abspath(src))
    if not isinstance(raw, dict):
        raise PipelineError("config: a JSON object is expected")
    ov = {k: v for k, v in (overrides or {}).items() if v is not None}
    errs = []
    unknown = sorted(set(raw) - set(REQUIRED) - set(OPTIONAL))
    if unknown:
        errs.append(f"unknown keys {unknown}")
    errs += [f"missing required key {k!r}" for k in REQUIRED if k not in raw]
    if errs:
        raise PipelineError("config: " + "; ".join(errs))

    def path(p):
        p = os.path.expanduser(str(p))
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    plist = raw.get("params", []) or []
    plist = [plist] if isinstance(plist, str) else list(plist)
    try:
        P = PM.load([path(p) for p in plist])
    except UserFixableError as e:
        raise PipelineError(f"config params: {e}") from None

    def setting(key, td_key=None, module="tissue_domains", kind=bool):
        """The config's value, else the Parameter files' tissue_domains.<td_key>, else the stated default."""
        dflt, prov = TD_DEFAULTS[td_key or key]
        v = P.get(module, td_key or key, flag=(f"{key} (config)", raw.get(key)), default=dflt, provenance=prov)
        if kind is bool and not isinstance(v, bool):
            errs.append(f"{key} is true / false")
        return v

    def optional(module, key, value):
        """The config's value, else the Parameter files', else None (the stage then reads it and exits 4 if missing)."""
        if value is not None:
            return value
        v = P.get(module, key, default=PM.UNMEASURED)
        return None if PM.is_unmeasured(v) else v

    prep = path(raw["prep"])
    pp = hexgrid.prep_paths(prep)
    c = dict(name=str(raw["name"]), base=base, out=path(raw.get("out", ".")), prep=prep, hex=str(pp["hex"]),
             meta=str(pp["meta"]), features=str(pp["features"]), params=[path(p) for p in plist], P=P,
             config=None if isinstance(src, dict) else os.path.abspath(src))
    c["fit_features"] = path(raw["fit_features"]) if raw.get("fit_features") else c["features"]
    try:
        c["lattice_um"] = float(raw["lattice_um"])
        c["units_per_um"] = float(raw.get("units_per_um", 1.0))
    except (TypeError, ValueError):
        errs.append("lattice_um and units_per_um are numbers")
        c["lattice_um"] = c["units_per_um"] = 1.0
    if not (c["lattice_um"] > 0 and c["units_per_um"] > 0):
        errs.append("lattice_um and units_per_um must be > 0")
    fine = raw["fine"]
    if not isinstance(fine, str) or not fine or os.sep in fine:
        errs.append("fine: the program model's name in the prep directory (<prep>/<fine>.results.tsv and .model.tsv)")
        fine = "fine"
    fp = hexgrid.prep_paths(prep, fine)
    c["fine"] = {"model": fine, "results": str(fp["results"]), "model_file": str(fp["model"])}
    seeds = raw["seeds"]
    c["seeds"] = []
    if not isinstance(seeds, list) or not seeds:
        errs.append("seeds: a list of the domain model's seed results.tsv paths, reference first")
        seeds = []
    for s in seeds:
        s = s.get("results") if isinstance(s, dict) and set(s) <= {"results", "model"} else s
        if not isinstance(s, str) or not s:
            errs.append(f"seeds: each entry is a results.tsv path, got {s!r}")
            continue
        c["seeds"].append(path(s))
    c["seed_models"] = [s[:-len(".results.tsv")] + ".model.tsv" if s.endswith(".results.tsv") else s + ".model.tsv"
                        for s in c["seeds"]]
    k = raw.get("k")
    if k is not None and (isinstance(k, bool) or not isinstance(k, int) or k < 1):
        errs.append(f"k: a positive integer, got {k!r}")
    c["k"] = optional("kit", "k_dom", k)
    fd = raw.get("floor_descent")
    if fd is not None and not isinstance(fd, bool):
        errs.append("floor_descent is true / false")
    c["floor_descent"] = optional("kit", "floor_descent", fd)
    c["floor_area_um2"] = float(raw["floor_area_um2"]) if raw.get("floor_area_um2") is not None else None
    rec = raw.get("record", "kit")
    c["record"] = rec if rec == "kit" else path(rec)
    sec = raw.get("sections", "auto")
    c["sections"] = sec if sec in ("auto", "none") else path(sec)
    for k_ in ("sections_gap_um", "sections_min_mm2"):
        v = raw.get(k_)
        c[k_] = None if v is None else float(v)
        if v is not None and not float(v) > 0:
            errs.append(f"{k_} must be > 0")
    c["kit"] = path(raw["kit"]) if raw.get("kit") else None
    c["descended_kit_proceed"] = setting("descended_kit_proceed")
    if ov.get("descended_kit_proceed"):
        c["descended_kit_proceed"] = True
    c["kit_nn_run_wide"] = setting("kit_nn_run_wide")
    reg = ov.get("regions", raw.get("regions", "peel"))
    if reg not in ROUTES:
        errs.append(f"regions: 'peel' or 'tree', got {reg!r}")
        reg = "peel"
    c["regions"] = reg
    if reg == "peel" and 0 < len(c["seeds"]) < 2:
        errs.append("seeds: the peel needs at least two seed fits (stability is a return across seeds)")
    tr = raw.get("tree", {}) or {}
    bad = sorted(set(tr) - set(TREE_KEYS)) if isinstance(tr, dict) else ["(not an object)"]
    if bad:
        errs.append(f"tree: unknown keys {bad} (allowed {list(TREE_KEYS)})")
        tr = {}
    tr = {**tr, **{k_: ov[k_] for k_ in TREE_KEYS if k_ in ov}}
    lam = tr.get("lam", "auto")
    if lam != "auto":
        try:
            lam = float(lam)
        except (TypeError, ValueError):
            errs.append(f"tree.lam: 'auto' or a lambda on the grid, got {lam!r}")
            lam = "auto"
    c["tree"] = {"lam": lam, "min_classes": None if tr.get("min_classes") is None else int(tr["min_classes"]),
                 "target_classes": None if tr.get("target_classes") is None else int(tr["target_classes"])}
    noise = raw.get("noise", {}) or {}
    bad = sorted(set(noise) - set(NOISE_KEYS))
    if bad:
        errs.append(f"noise: unknown keys {bad} (allowed {sorted(NOISE_KEYS)})")
    c["noise"] = {k_: path(v) for k_, v in noise.items() if k_ in NOISE_KEYS and v}
    thin = raw.get("thin", {}) or {}
    bad = sorted(set(thin) - {"n_null", "seed", "enrichment_remainder"})
    if bad:
        errs.append(f"thin: unknown keys {bad} (allowed n_null, seed, enrichment_remainder)")
    er = P.get("tissue_domains", "a23_enrichment_remainder", flag=("thin.enrichment_remainder (config)",
                                                                    thin.get("enrichment_remainder")),
               default=TD_DEFAULTS["a23_enrichment_remainder"][0], provenance=TD_DEFAULTS["a23_enrichment_remainder"][1])
    nn = P.get("tissue_domains", "thin_n_null", flag=("thin.n_null (config)", thin.get("n_null")),
               default=TD_DEFAULTS["thin_n_null"][0], provenance=TD_DEFAULTS["thin_n_null"][1])
    if not isinstance(er, bool):
        errs.append("thin.enrichment_remainder is true / false")
    c["thin"] = dict(n_null=int(nn), seed=int(thin.get("seed", 0)), enrichment_remainder=bool(er))
    home = raw.get("home", {}) or {}
    bad = sorted(set(home) - {"chunk", "rho_check", "large_domains"})
    if bad:
        errs.append(f"home: unknown keys {bad} (allowed chunk, rho_check, large_domains)")
    rho = home.get("rho_check")
    if rho is not None and not isinstance(rho, bool):
        errs.append("home.rho_check is true / false (or null: automatic)")
    lg = P.get("tissue_domains", "home_large_domains", flag=("home.large_domains (config)", home.get("large_domains")),
               default=TD_DEFAULTS["home_large_domains"][0], provenance=TD_DEFAULTS["home_large_domains"][1])
    if not isinstance(lg, bool):
        errs.append("home.large_domains is true / false")
    c["home"] = dict(chunk=int(home.get("chunk", 250)), rho_check=rho, large_domains=bool(lg))
    if c["home"]["chunk"] < 1:
        errs.append("home.chunk must be > 0")
    th = raw.get("threads")
    c["threads"] = None if th is None else int(th)
    c["dataset"] = raw.get("dataset")
    c["gates"] = P.report()
    if errs:
        raise PipelineError("config: " + "; ".join(errs))
    return c


def route_stages(cfg):
    """The stages this config runs, in order (the other route's stage left out)."""
    return tuple(s for s in STAGES if s not in ROUTES or s == cfg["regions"])


def upstream(cfg, stage):
    """The stages this one reads: an existing kit (config `kit`, copied as is) reads no section ids; coarse reads the
    peel's draw of record, or the tree regions and the kit (whose floor and domain map the coarse map uses)."""
    if stage == "coarse":
        return ("peel",) if cfg["regions"] == "peel" else ("kit", "tree")
    return () if stage == "kit" and cfg.get("kit") else UPSTREAM[stage]


_DIGESTS = {}                                    # (realpath, size, mtime_ns) -> digest: each file is hashed once per process


def file_digest(path):
    """blake2b (128 bit) of the file's bytes, streamed; cached by (real path, size, mtime)."""
    st = os.stat(path)
    ck = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
    if ck not in _DIGESTS:
        h = hashlib.blake2b(digest_size=16)
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 22), b""):
                h.update(chunk)
        _DIGESTS[ck] = h.hexdigest()
    return _DIGESTS[ck]


def _fingerprint(cfg, v):
    """A config value as it enters a key: an absolute path -> its path relative to the config directory (+ the content
    digest for a file)."""
    if isinstance(v, dict):
        return {k: _fingerprint(cfg, x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_fingerprint(cfg, x) for x in v]
    if isinstance(v, str) and os.path.isabs(v):
        rel = os.path.relpath(v, cfg["base"])
        return [rel, file_digest(v)] if os.path.isfile(v) else rel
    return v


def stage_dir(cfg, stage):
    return os.path.join(cfg["out"], stage)


def _marker_dir(cfg, stage, draw=None):
    return os.path.join(stage_dir(cfg, stage), f"draw{draw}") if draw else stage_dir(cfg, stage)


def build_id(cfg, stage, draw=None):
    """The build id in the stage's (or peel draw's) STAGE.json, None when it has not finished."""
    m = read_marker(_marker_dir(cfg, stage, draw))
    return None if m is None else m.get("build")


def stage_key(cfg, stage, draw=None):
    """Hash of the config entries this stage reads (paths relative to the config directory, file content digests), the
    Parameter-file values of the modules it reads, and each upstream stage's key and build id; the peel (draw None) also
    folds in both draws' build ids."""
    if stage == "kit" and cfg.get("kit"):         # an existing kit: its files are the stage's input
        own = {"kit": {f: _fingerprint(cfg, os.path.join(cfg["kit"], f)) for f in KIT_FILES + ("seeds.tsv",)
                       if os.path.exists(os.path.join(cfg["kit"], f))}, "floor_descent": cfg["floor_descent"]}
    else:
        own = {k: _fingerprint(cfg, cfg[k]) for k in STAGE_KEYS[stage]}
    own["params"] = cfg["P"].values(PARAM_MODULES[stage])
    up = [[stage_key(cfg, u), build_id(cfg, u)] for u in upstream(cfg, stage)]
    doc = dict(stage=stage, own=own, up=up, draw=draw)
    if stage == "peel" and draw is None:
        doc["draws"] = [build_id(cfg, "peel", n) for n in DRAWS]
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ markers, locks ------
def output_manifest(d, skip_dirs=()):
    """{relative path: [size, mtime_ns, digest]} of every file under d except the markers and the subdirectories
    skip_dirs (the peel's draws, which carry their own manifests)."""
    man = {}
    for dp, dns, fns in os.walk(d):
        if dp == d:
            dns[:] = [x for x in dns if x not in skip_dirs]
        for f in fns:
            if f in MARKER_FILES:
                continue
            p = os.path.join(dp, f)
            st = os.stat(p)
            man[os.path.relpath(p, d)] = [st.st_size, st.st_mtime_ns, file_digest(p)]
    return dict(sorted(man.items()))


def manifest_build_id(man):
    """The build id: digest of the manifest's names, sizes and content digests (mtimes left out: a byte-identical
    rebuild or a copy keeps it)."""
    blob = json.dumps([[k, v[0], v[2]] for k, v in sorted(man.items())])
    return hashlib.blake2b(blob.encode(), digest_size=16).hexdigest()


def check_manifest(d, m):
    """The problems with stage directory d against its marker's manifest: [] when every recorded output is present
    with its size and content (the digest is recomputed only when the mtime moved)."""
    man = m.get("manifest")
    if man is None or m.get("build") is None:
        return ["STAGE.json has no output manifest"]
    if manifest_build_id(man) != m["build"]:
        return ["the manifest does not match the build id"]
    bad = []
    for rel, (size, mtime, dig) in man.items():
        p = os.path.join(d, rel)
        if not os.path.isfile(p):
            bad.append(f"{rel} missing")
            continue
        st = os.stat(p)
        if st.st_size != size:
            bad.append(f"{rel} is {st.st_size} bytes, built {size}")
        elif st.st_mtime_ns != mtime and file_digest(p) != dig:
            bad.append(f"{rel} content changed")
    return bad


def read_marker(d):
    p = os.path.join(d, "STAGE.json")
    if not os.path.exists(p):
        return None
    with open(p) as fh:
        return json.load(fh)


def _write_marker(d, doc):
    tmp = os.path.join(d, ".STAGE.json.tmp")
    with open(tmp, "w") as fh:
        json.dump(doc, fh, indent=1, default=str)
    os.replace(tmp, os.path.join(d, "STAGE.json"))


@contextlib.contextmanager
def _lock(path):
    import fcntl
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _brief(bad):
    return "; ".join(bad[:5]) + ("; ..." if len(bad) > 5 else "")


def _done(cfg, d, key, what):
    """Marker of a finished build in d, None when there is none; another key, or outputs that no longer match the
    manifest, refuse (exit 3)."""
    m = read_marker(d)
    if m is None:
        return None
    if m["key"] != key:
        hint = (" (if only a draw was rebuilt, --remove-stale keeps the other draw)" if what == "peel" else "")
        raise StageRefused(f"{what}: {d} is STALE: it was built from a different config or upstream build (key "
                           f"{m['key']}, now {key}); remove it and every later stage to rebuild them{hint}",
                           what, d, "stale")
    bad = check_manifest(d, m)
    if bad:
        raise StageRefused(f"{what}: {d} is DAMAGED (outputs no longer match STAGE.json: {_brief(bad)}); remove it "
                           f"and every later stage to rebuild them", what, d, "damaged")
    return m


def _build(cfg, d, lockname, key, what, body, log, skip_dirs=()):
    with _lock(os.path.join(cfg["out"], f".{lockname}.lock")):
        m = _done(cfg, d, key, what)
        if m is not None:
            log(f"{what}: done ({m['finished']}), skipped")
            return m
        os.makedirs(d, exist_ok=True)
        bp = os.path.join(d, ".BUILDING.json")
        if os.path.exists(bp):                   # an unfinished build: resume it only under the same config
            with open(bp) as fh:
                old = json.load(fh).get("key")
            if old != key:
                raise StageRefused(f"{what}: {d} holds an UNFINISHED build from a different config (key {old}, now "
                                   f"{key}); its partial outputs (e.g. residue fits) would be reused: remove it",
                                   what, d, "stale")
            log(f"{what}: resuming an unfinished build (same config)")
        else:
            with open(bp, "w") as fh:
                json.dump(dict(key=key, started=time.strftime("%Y-%m-%d %H:%M:%S")), fh)
        t = time.time()
        log(f"{what}: building in {d}")
        try:
            info = body(d) or {}
        except AmbiguousError:                   # a question, not a failure: the answer is a new config, start clean
            os.remove(bp)
            raise
        man = output_manifest(d, skip_dirs)
        m = dict(stage=what, key=key, finished=time.strftime("%Y-%m-%d %H:%M:%S"), seconds=round(time.time() - t, 1),
                 cartoagent=__version__, info=info, build=manifest_build_id(man), manifest=man)
        _write_marker(d, m)
        os.remove(bp)
        log(f"{what}: done in {m['seconds']:.0f}s")
        return m


def _state(cfg, d, stage, draw=None):
    """'done' | 'pending' | 'unfinished' (a build under this config was cut short: a rerun resumes it) | 'stale' |
    'damaged'."""
    m = read_marker(d)
    if m is None:
        bp = os.path.join(d, ".BUILDING.json")
        if not os.path.exists(bp):
            return "pending"
        with open(bp) as fh:
            old = json.load(fh).get("key")
        return "unfinished" if old == stage_key(cfg, stage, draw) else "stale"
    if m["key"] != stage_key(cfg, stage, draw):
        return "stale"
    return "damaged" if check_manifest(d, m) else "done"


def _current(cfg, stage):
    """The stage's marker when it is done under this config with its outputs intact, else None."""
    d = stage_dir(cfg, stage)
    m = read_marker(d)
    return m if m is not None and m["key"] == stage_key(cfg, stage) and not check_manifest(d, m) else None


def _require(cfg, stage):
    """The stage's marker when it is done under this config with its outputs intact (the peel: both draws too)."""
    if stage == "peel" and read_marker(stage_dir(cfg, "kit")) is not None:
        _descended_check(cfg)
    d = stage_dir(cfg, stage)
    m = read_marker(d)
    if m is None:
        raise PipelineError(f"stage {stage!r} has not run: run it first (or run without --only)")
    if stage == "peel":
        _draws_current(cfg)
    if m["key"] != stage_key(cfg, stage):
        raise StageRefused(f"stage {stage!r} is STALE: it was built from a different config or upstream build; remove "
                           f"{d} and every later stage to rebuild them", stage, d, "stale")
    bad = check_manifest(d, m)
    if bad:
        raise StageRefused(f"stage {stage!r} is DAMAGED ({_brief(bad)}); remove {d} and every later stage to rebuild "
                           f"them", stage, d, "damaged")
    return m


def _draws_current(cfg):
    """Both peel draws' markers, each checked against its current key and its manifest; a missing, stale or damaged
    draw stops (the draw of record never compares a current draw with one built under another config)."""
    out = []
    for n in DRAWS:
        dn = _marker_dir(cfg, "peel", n)
        m = read_marker(dn)
        if m is None:
            raise PipelineError(f"peel draw{n} has not finished: run it first")
        if m["key"] != stage_key(cfg, "peel", n):
            raise StageRefused(f"peel draw{n}: {dn} is STALE (built from a different config or upstream build, key "
                               f"{m['key']}, now {stage_key(cfg, 'peel', n)}); remove it and rebuild it before the "
                               f"draw of record is chosen", f"peel.draw{n}", dn, "stale")
        bad = check_manifest(dn, m)
        if bad:
            raise StageRefused(f"peel draw{n}: {dn} is DAMAGED ({_brief(bad)}); remove it and rebuild it",
                               f"peel.draw{n}", dn, "damaged")
        out.append(m)
    return out


# --------------------------------------------------------------------------------------------------------- gates ------
def _accepted_path(cfg):
    return os.path.join(cfg["out"], ACCEPTED)


def sections_review(cfg):
    """'not needed' (one section, "none", a file that names every row, or the stage not done yet), 'accepted' (the
    current sections build was accepted) or 'needed'."""
    m = _current(cfg, "sections")
    if m is None or not m["info"].get("detected") or int(m["info"]["n_sections"]) < 2:
        return "not needed"
    try:
        with open(_accepted_path(cfg)) as fh:
            ok = json.load(fh).get("build") == m["build"]
    except (OSError, ValueError):
        ok = False
    return "accepted" if ok else "needed"


def _gate_sections(cfg, accept, log):
    """Stop (exit 3) before any stage reads detected Tissue sections the user has not reviewed; --accept-sections
    records the acceptance of this sections build."""
    st = sections_review(cfg)
    if st != "needed":
        return st
    m = _current(cfg, "sections")
    if accept:
        with open(_accepted_path(cfg), "w") as fh:
            json.dump(dict(build=m["build"], n_sections=m["info"]["n_sections"],
                           accepted=time.strftime("%Y-%m-%d %H:%M:%S")), fh, indent=1)
            fh.write("\n")
        log(f"sections: the user accepted {m['info']['n_sections']} detected Tissue sections")
        return "accepted"
    d = stage_dir(cfg, "sections")
    err = SectionsReview(f"sections: detection found {m['info']['n_sections']} Tissue sections (hexagons per section "
                         f"{m['info'].get('n_hex_per_section')}); every later stage judges per section, so the user "
                         f"reviews them first: {d}/review.png and {d}/sections.tsv"
                         + (f"; review flags in {d}/review_flags.tsv" if m["info"].get("review_flags") else ""),
                         choices=SECTIONS_CHOICES)
    err.result = {"gate": "sections-review", "n_sections": m["info"]["n_sections"],
                  "review": [f"{d}/review.png", f"{d}/sections.tsv"], "flags": m["info"].get("review_flags")}
    raise err


def _kit_floor_rule_stale(cfg, rep, where=None):
    """Stop when a kit was built under the other floor rule than the config's floor_descent and the rule would change
    it: descent on and a NO-CLEAN-CUT kit without floor_rung (built under the single floor), or descent off and a
    floor_rung line. A rung-0 kit with a cut is the same under both rules."""
    fd = cfg["floor_descent"]
    if fd is None:
        return
    where = where or stage_dir(cfg, "kit")
    fix = (f"move {where} aside to rebuild" if where == stage_dir(cfg, "kit") else
           "rebuild that kit, or set floor_descent to match it")
    if fd and rep.get("cut", "None") == "None" and "floor_rung" not in rep:
        raise PipelineError(f"kit: {where} was built under the single-floor rule (NO-CLEAN-CUT, no floor_rung line) but "
                            f"floor_descent is on; {fix} under floor descent")
    if not fd and "floor_rung" in rep:
        raise PipelineError(f"kit: {where} was built under floor descent (floor_rung {rep['floor_rung']}) but "
                            f"floor_descent is off; {fix} under the single floor")


def _descended_check(cfg):
    """Stop (exit 3) on a descended kit unless the user ruled to proceed. Called on every path to the peel (fresh
    draws, cached draws, the record, downstream stages): the ruling is in no stage key."""
    from cartoagent.tissue import kit
    rep = kit.read_report(stage_dir(cfg, "kit"))
    _kit_floor_rule_stale(cfg, rep)
    rung = int(rep.get("floor_rung", 0) or 0)
    if rung > 0 and not cfg["descended_kit_proceed"]:
        d = stage_dir(cfg, "kit")
        err = DescendedKit(f"kit floor descended to rung {rung} ({rep['floor']} hexagons): its class map is not of "
                           f"record until the user rules; read {d}/class_sections.tsv and {d}/class_seed_ari.tsv",
                           choices=DESCENDED_CHOICES)
        err.result = {"gate": "descended-kit", "floor_rung": rung, "floor": int(rep["floor"]),
                      "review": [f"{d}/class_sections.tsv", f"{d}/class_seed_ari.tsv"]}
        raise err
    return rung


# ------------------------------------------------------------------------------------------------------- helpers ------
def _sections_arg(cfg):
    """Section ids per hex row from the sections stage, or None (config "none" = every module's one-section path)."""
    if cfg["sections"] == "none":
        return None
    return np.load(os.path.join(stage_dir(cfg, "sections"), "sections.npz"))["section"].astype(np.int64)


def _n_sections_known(cfg):
    """The Sample's section count when known without detecting, else None."""
    if cfg["sections"] == "none":
        return 1
    m = _current(cfg, "sections")
    if m is not None:
        return int(m["info"]["n_sections"])
    if cfg["sections"] != "auto" and os.path.exists(cfg["sections"]):
        ids = np.loadtxt(cfg["sections"], dtype=np.int64, ndmin=1)
        if len(ids) and ids.min() >= 0:
            return int(len(np.unique(ids)))
    return None


def _kit_nn_warning(cfg, rep):
    """An existing kit whose kit_report.txt has no nn_sections line was built on one section or with the slide-wide
    nearest neighbour; the warning text when the Sample holds, or may hold, several Tissue sections."""
    if "nn_sections" in rep:
        return None
    n = _n_sections_known(cfg)
    if n == 1:
        return None
    lead = f"the Sample holds {n} Tissue sections but" if n else "if the Sample holds several Tissue sections,"
    return (f"kit: {lead} the existing kit {cfg['kit']} has no nn_sections line: its cut and classes came from the "
            f"slide-wide nearest neighbour, not the within-section search (NO-CLEAN-CUT or classes split by section are "
            f"possible); rebuild the kit unless this is a replay")


def _check_kit_stage(cfg):
    """_kit_floor_rule_stale on <out>/kit when it holds a finished kit."""
    d = stage_dir(cfg, "kit")
    if read_marker(d) is not None and os.path.exists(os.path.join(d, "kit_report.txt")):
        from cartoagent.tissue.kit import read_report
        _kit_floor_rule_stale(cfg, read_report(d))


def _hex_rows_xy(cfg):
    """x, y of the hex rows: from the sections stage when it is current, else one pass over the hex file."""
    if _current(cfg, "sections") is not None:
        z = np.load(os.path.join(stage_dir(cfg, "sections"), "sections.npz"))
        return z["x"].astype(np.float64), z["y"].astype(np.float64)
    from cartoagent.tissue.kit import read_hex_index
    return read_hex_index(cfg["hex"])[1:3]


def rows_on_hex(cfg, xy):
    """Hex row of every row of xy: the nearest within pitch / 4 coordinate units; every row must find one."""
    tol = cfg["lattice_um"] * cfg["units_per_um"] / 4
    hx, hy = _hex_rows_xy(cfg)
    xy = np.asarray(xy, np.float64)
    ii, ok, _ = hexgrid.kdtree_join(hx, hy, xy[:, 0], xy[:, 1], tol)
    if not ok.all():
        raise PipelineError(f"{int((~ok).sum())} rows have no hex row within pitch / 4 ({tol} coordinate units): the "
                            f"fine fit and the hex file are not the same lattice")
    return ii


def measured_pitch(x, y, n=20000, seed=0):
    """Median nearest-neighbour distance of the hex rows (coordinate units) on a sample of up to n rows."""
    from scipy.spatial import cKDTree
    xy = np.column_stack([x, y]).astype(np.float64)
    pick = np.random.default_rng(seed).choice(len(xy), min(n, len(xy)), replace=False) if len(xy) > n else np.arange(len(xy))
    d = cKDTree(xy).query(xy[pick], k=2)[0][:, 1]
    d = d[d > 0]
    return float(np.median(d)) if len(d) else float("nan")


def check_lattice(cfg, x, y):
    """None, or the error when the hex rows' measured pitch is off lattice_um x units_per_um by > LATTICE_TOL (a wrong
    units_per_um or lattice_um otherwise ends as a NO-CLEAN-CUT, or hours of peel before the thin tier refuses)."""
    want = cfg["lattice_um"] * cfg["units_per_um"]
    got = measured_pitch(x, y)
    if not abs(got / want - 1) <= LATTICE_TOL:
        return (f"hex rows: measured pitch {got:.3f} coordinate units, but lattice_um {cfg['lattice_um']} x "
                f"units_per_um {cfg['units_per_um']} = {want:.3f} (off by > {LATTICE_TOL:.0%}): set units_per_um / "
                f"lattice_um for this Dataset")
    return None


def _record_draw(cfg):
    """(rows npz, beds tsv) of the Tissue regions: the tree's chosen lambda, or the peel's draw of record."""
    if cfg["regions"] == "tree":
        m = _require(cfg, "tree")
        if m["info"].get("outcome") != "chosen":
            raise PipelineError(f"tree regions: {m['info'].get('outcome')}: no region files to read (a completed "
                                f"result: the pipeline stops after the tree stage)")
        d = stage_dir(cfg, "tree")
        return os.path.join(d, m["info"]["rows"]), os.path.join(d, m["info"]["beds"])
    m = _require(cfg, "peel")
    d = os.path.join(stage_dir(cfg, "peel"), m["info"]["record_draw"])
    return os.path.join(d, f"peel_{cfg['name']}_rows.npz"), os.path.join(d, f"peel_{cfg['name']}_beds.tsv")


def _review_png(path, xy_um, sec, pitch_um):
    """Hexagons coloured by Tissue section (one raster bin per lattice pitch) with the section ids at their centroids;
    y down, as `cartoagent draw` images."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    S = int(sec.max()) + 1
    lo = xy_um.min(0)
    ij = np.floor((xy_um - lo) / pitch_um).astype(np.int64)
    img = np.full((int(ij[:, 1].max()) + 1, int(ij[:, 0].max()) + 1), np.nan)
    img[ij[:, 1], ij[:, 0]] = sec % 20
    ext = [lo[0], lo[0] + img.shape[1] * pitch_um, lo[1] + img.shape[0] * pitch_um, lo[1]]
    w, h = ext[1] - ext[0], ext[2] - ext[3]
    fig, ax = plt.subplots(figsize=(8, max(2.5, min(8, 8 * h / max(w, 1e-9)))))
    tab = plt.get_cmap("tab20").colors
    cmap = ListedColormap([tab[i] for i in list(range(0, 20, 2)) + list(range(1, 20, 2))]).with_extremes(bad="white")
    ax.imshow(np.ma.masked_invalid(img), cmap=cmap, vmin=0, vmax=19, extent=ext, interpolation="nearest")
    for s_ in range(S):
        c = xy_um[sec == s_].mean(0)
        ax.text(c[0], c[1], str(s_), ha="center", va="center", fontsize=11, weight="bold",
                bbox=dict(facecolor="white", alpha=0.8, edgecolor="none", pad=1.5))
    ax.set_xlabel("x (µm)")
    ax.set_ylabel("y (µm, down)")
    ax.set_title(f"{S} Tissue section(s): check that each piece of tissue has one id")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


# -------------------------------------------------------------------------------------------------------- stages ------
def stage_sections(cfg, d, log):
    from cartoagent import sections as SEC
    from cartoagent.tissue.kit import read_hex_index
    P = cfg["P"]
    _, x, y, tot = read_hex_index(cfg["hex"])
    err = check_lattice(cfg, x, y)
    if err:
        raise PipelineError(err)
    src = cfg["sections"]
    upu = cfg["units_per_um"]
    xy_um = np.column_stack([x, y]) / upu
    detected = False
    if src == "none":
        sec = np.zeros(len(x), np.int64)
    else:                                        # "auto", or the caller's ids (>= 0 win, -1 = detect) through the detector
        ids = None
        if src != "auto":
            ids = np.loadtxt(src, dtype=np.int64, ndmin=1)
            if len(ids) != len(x) or ids.min() < -1:
                raise PipelineError(f"sections file {src}: {len(ids)} ids for {len(x)} hex rows; ids >= 0 (or -1 = "
                                    f"detect)")
        detected = ids is None or bool((ids < 0).any())
        gap = P.get("sections", "hexagon_gap_um", flag=("sections_gap_um (config)", cfg["sections_gap_um"]))
        mm2 = P.get("sections", "hexagon_min_mm2", flag=("sections_min_mm2 (config)", cfg["sections_min_mm2"]))
        sss = P.get("sections", "hexagon_small_slide_share", default=PM.UNMEASURED)
        sec = SEC.hexagon_sections(xy_um, cfg["lattice_um"], ids=ids, gap_um=gap, min_mm2=mm2,
                                   small_slide_share=None if PM.is_unmeasured(sss) else sss)
    np.savez_compressed(os.path.join(d, "sections.npz"), x=x, y=y, section=sec)
    S = int(sec.max()) + 1
    hex_mm2 = (3 ** 0.5 / 2) * cfg["lattice_um"] ** 2 / 1e6
    with open(os.path.join(d, "sections.tsv"), "w") as fh:
        fh.write("section\tn_hex\tarea_mm2\tmolecules\tx_min_um\tx_max_um\ty_min_um\ty_max_um\n")
        for s in range(S):
            m = sec == s
            fh.write(f"{s}\t{int(m.sum())}\t{m.sum() * hex_mm2:.3f}\t{int(tot[m].sum())}\t{x[m].min() / upu:.1f}\t"
                     f"{x[m].max() / upu:.1f}\t{y[m].min() / upu:.1f}\t{y[m].max() / upu:.1f}\n")
    flags = "not measured"                       # report-only review flags when the Parameter files declare their values
    fv = {k: P.get("sections", k, default=PM.UNMEASURED) for k in ("flag_frag_frac", "flag_pair_mult", "flag_reach_um")}
    if detected and not any(PM.is_unmeasured(v) for v in fv.values()):
        rows = SEC.review_flags(xy_um, sec, cfg["lattice_um"], **fv)
        with open(os.path.join(d, "review_flags.tsv"), "w") as fh:
            fh.write("section\tn_hex\tflag\tneighbour\tneighbour_n_hex\tgap_um\n")
            for r in rows:
                fh.write("\t".join("" if v is None else str(v) for v in r) + "\n")
        flags = len(rows)
    if detected:
        _review_png(os.path.join(d, "review.png"), xy_um, sec, cfg["lattice_um"])
    counts = np.bincount(sec).tolist()
    log(f"sections ({src}): {S} over {len(x):,} hex rows; hexagons per section {counts}")
    return dict(n_sections=S, n_hex=int(len(x)), source=src if src in ("auto", "none") else os.path.relpath(src, cfg["base"]),
                detected=detected, n_hex_per_section=counts, review_flags=flags)


def stage_kit(cfg, d, log):
    from cartoagent.tissue import kit
    if cfg.get("kit"):                           # an existing kit, used as is (copied, so every later stage reads <out>/kit)
        rep = kit.read_report(cfg["kit"])
        _kit_floor_rule_stale(cfg, rep, cfg["kit"])
        if rep.get("profile") == "composition":
            raise PipelineError(f"{cfg['kit']}: a composition kit is not supported by the pipeline (it would apply its "
                                f"composition cut to gene profiles)")
        for f in KIT_FILES + ("seeds.tsv",):     # seeds.tsv: optional
            if os.path.exists(os.path.join(cfg["kit"], f)):
                shutil.copy2(os.path.join(cfg["kit"], f), os.path.join(d, f))
        rep = kit.read_report(d)
        cut = None if rep.get("cut", "None") == "None" else float(rep["cut"])
        log(f"kit: existing kit {cfg['kit']} (cut {cut}, {rep.get('n_domains')} domains, floor {rep.get('floor')}"
            + (f", floor_rung {rep['floor_rung']}" if "floor_rung" in rep else "") + ")")
        w = _kit_nn_warning(cfg, rep)
        if w:
            log(f"WARNING {w}")
        if cut is None:
            log("kit: NO-CLEAN-CUT (a completed result): no Tissue classes; the peel does not run on this kit")
        return dict(cut=cut, floor=int(rep["floor"]), n_domains=int(rep["n_domains"]), n_hex=int(rep["n_hex"]),
                    source=os.path.relpath(cfg["kit"], cfg["base"]),
                    **({"floor_rung": int(rep["floor_rung"])} if "floor_rung" in rep else {}))
    err = check_lattice(cfg, *_hex_rows_xy(cfg))
    if err:
        raise PipelineError(err)
    sec = None if cfg["kit_nn_run_wide"] else _sections_arg(cfg)
    if cfg["kit_nn_run_wide"]:
        log("kit: kit_nn_run_wide: the gap rule's nearest neighbour is searched among all of the run's domains")
    r = kit.build(cfg["hex"], cfg["features"], cfg["seeds"], cfg["lattice_um"], d, cfg["name"],
                  units_per_um=cfg["units_per_um"], k=cfg["k"], log=log, sections=sec,
                  floor_descent=cfg["floor_descent"], params=cfg["P"])
    if r["cut"] is None:
        log("kit: NO-CLEAN-CUT (a completed result): no Tissue classes; the peel does not run on this kit"
            + (f" (floor descent exhausted at rung {r['floor_rung']})" if r.get("floor_rung") else ""))
    elif r["floor_rung"]:
        log(f"kit: floor descended to rung {r['floor_rung']} ({r['floor']} hexagons): the class map is not of record "
            f"until the user rules (kit/class_sections.tsv, kit/class_seed_ari.tsv)")
    return {k: v for k, v in r.items() if k not in ("out", "gates")}


def stage_peel_draw(cfg, d, log, fit, draw):
    from cartoagent.tissue import peel
    kit_m = _require(cfg, "kit")
    if kit_m["info"]["cut"] is None:
        raise PipelineError("the kit has no clean cut (NO-CLEAN-CUT): no class map, the peel cannot run")
    sec = _sections_arg(cfg)
    flags = {"k": ("k (config)", cfg["k"])} if cfg["k"] is not None else None
    seeds = peel.draw_seeds(draw, len(cfg["seeds"]))
    bed, beds, rounds = peel.run_with_kit(
        cfg["hex"], cfg["meta"], cfg["fit_features"], cfg["seeds"], stage_dir(cfg, "kit"), cfg["record"], d, fit,
        pitch_um=cfg["lattice_um"], units_per_um=cfg["units_per_um"], min_area_um2=cfg["floor_area_um2"],
        descended_kit_proceed=cfg["descended_kit_proceed"], sections=sec, name=cfg["name"], params=cfg["P"],
        flags=flags, threads=cfg["threads"], fit_seeds=seeds)
    res = beds[-1]["bed"]
    intis = np.load(os.path.join(d, f"peel_{cfg['name']}_rows.npz"))["intissue"]
    stable = (bed >= 0) & (bed != res) & intis
    return dict(rounds=len(rounds), stop=rounds[-1].get("stop", ""), peeled_beds=sum(1 for b in beds if b["bed"] >= 0) - 1,
                stable_share=round(float(stable.sum() / max(intis.sum(), 1)), 4), fit_seeds=list(seeds))


def stage_peel_compare(cfg, d, log):
    from cartoagent.tissue import peel
    summ = peel.compare_draws(d, cfg["name"], params=cfg["P"])
    log(f"peel: draw of record {summ['record_draw']}; stable shares {summ['stable_share']}; draw-dependent share "
        f"{summ['draw_dependent_share']}")
    return dict(record_draw=summ["record_draw"], stable_share=summ["stable_share"],
                draw_dependent_share=summ["draw_dependent_share"], beds_of_record=summ["beds_of_record"])


def stage_tree(cfg, d, log):
    from cartoagent.tissue import tree
    sec = None if cfg["sections"] == "none" else os.path.join(stage_dir(cfg, "sections"), "sections.npz")
    t = cfg["tree"]
    s = tree.run_tree(cfg["prep"], cfg.get("kit") or stage_dir(cfg, "kit"), cfg["P"], out=d,
                      seeds=list(zip(cfg["seeds"], cfg["seed_models"])), sections=sec,
                      units_per_um=cfg["units_per_um"], lattice_um=cfg["lattice_um"], lam=t["lam"],
                      min_classes=t["min_classes"], target_classes=t["target_classes"], log=log)
    if s.get("outcome") != "chosen":
        log(f"tree: {s.get('outcome')} (a completed result): no Tissue regions; the pipeline stops after the tree stage")
    return dict(outcome=s.get("outcome"), lam=s.get("lam"), tag=s.get("tag"), classes=s.get("classes"), cut=s.get("cut"),
                rows=os.path.basename(s["rows"]) if s.get("rows") else None,
                beds=os.path.basename(s["beds"]) if s.get("beds") else None,
                excluded_factors=s.get("excluded_factors"), sections_skipped=s.get("sections_skipped"))


COARSE_ARRAYS = ("xy", "P", "lab0", "coarse_dom", "coarse_lab", "factor_ids", "hb", "mol", "sec")
COARSE_SCALARS = ("floor", "pitch0", "dropped", "kit_unmatched", "results", "model", "prep_dir", "kit", "mol_source",
                  "label_rule")
COARSE_PATHS = ("results", "model", "prep_dir", "kit")


def stage_coarse(cfg, d, log):
    from cartoagent.tissue import thin
    rows, beds = _record_draw(cfg)
    log(f"coarse: Tissue regions {os.path.relpath(rows, cfg['out'])} ({cfg['regions']})")
    dd = thin.results_inputs(cfg["prep"], cfg["fine"]["model"], stage_dir(cfg, "kit"), rows, beds, sections=None,
                             params=cfg["P"])
    sec = _sections_arg(cfg)
    if sec is not None:                          # the Sample's section ids, carried onto the deduplicated fine rows
        dd["sec"] = sec[rows_on_hex(cfg, dd["xy"])]
    save = {k: dd[k] for k in COARSE_ARRAYS if dd.get(k) is not None}
    rel = lambda v: os.path.relpath(v, cfg["base"])   # noqa: E731 - paths stored relative to the config directory
    save.update({k: np.asarray(rel(dd[k]) if k in COARSE_PATHS else dd[k]) for k in COARSE_SCALARS})
    if dd.get("peel"):
        save["peel"] = np.asarray([rel(v) for v in dd["peel"]])
    np.savez(os.path.join(d, "coarse_inputs.npz"), **save)
    cd, cl, hb, fid = dd["coarse_dom"], dd["coarse_lab"], dd["hb"], dd["factor_ids"]
    s_all = dd["sec"] if dd["sec"] is not None else np.zeros(len(cd), np.int64)
    with open(os.path.join(d, "coarse_domains.tsv"), "w") as fh:
        fh.write("domain\tbed\tsection\tn_hex\tlabel\n")
        for k in range(int(cd.max()) + 1):
            m = cd == k
            fh.write(f"{k}\t{int(np.unique(hb[m])[0])}\t{int(np.bincount(s_all[m]).argmax())}\t{int(m.sum())}\t"
                     f"{int(fid[cl[k]])}\n")
    return dict(n_hex=int(len(cd)), coarse_domains=int(cd.max()) + 1, hex_in_domain=round(float((cd >= 0).mean()), 4),
                floor=int(dd["floor"]), n_sections=int(len(np.unique(s_all))))


def load_coarse(cfg):
    z = np.load(os.path.join(stage_dir(cfg, "coarse"), "coarse_inputs.npz"))
    d = {k: (z[k] if k in z.files else None) for k in COARSE_ARRAYS}
    d.update({k: z[k].item() for k in COARSE_SCALARS})
    for k in COARSE_PATHS:
        d[k] = os.path.normpath(os.path.join(cfg["base"], d[k]))
    d["peel"] = [os.path.normpath(os.path.join(cfg["base"], str(v))) for v in z["peel"]] if "peel" in z.files else None
    return d


def stage_thin(cfg, d, log):
    from cartoagent.tissue import thin
    summ = thin.run_results(load_coarse(cfg), d, cfg["lattice_um"], units_per_um=cfg["units_per_um"],
                            n_null=cfg["thin"]["n_null"], seed=cfg["thin"]["seed"], source=f"tissue-domains:{cfg['name']}",
                            dataset=cfg["name"], enrichment_remainder=cfg["thin"]["enrichment_remainder"], params=cfg["P"])
    return dict(n_sections=summ.get("n_sections"), admitted=summ.get("admitted"), admitted_hex=summ.get("admitted_hex"),
                admitted_by_kind=summ.get("admitted_by_kind"), fragment_pools=summ.get("fragment_pools"),
                coarse_family_domains_without_bed=summ.get("coarse_family_domains_without_bed"))


def stage_home(cfg, d, log):
    import pandas as pd
    from cartoagent.tissue import home as hc
    from cartoagent.tissue import thin
    P = cfg["P"]
    thin_d = stage_dir(cfg, "thin")
    rows, beds = _record_draw(cfg)
    fam = os.path.join(thin_d, "coarse_family.tsv.gz")
    if os.path.exists(fam):
        with gzip.open(fam, "rt") as fh:         # no coarse family -> no CF beds (an empty table would claim nothing)
            fam = fam if len(fh.readlines()) > 1 else None
    else:
        fam = None
    units = os.path.join(thin_d, "thin_units.tsv")
    pitch = cfg["lattice_um"] * cfg["units_per_um"]
    large = None
    if cfg["home"]["large_domains"]:             # every coarse domain as its program's large domain (rescued = a family)
        co = load_coarse(cfg)
        lt = hc.large_domains(co["xy"], co["coarse_dom"], co["coarse_lab"], co["factor_ids"],
                              pd.read_csv(fam, sep="\t") if fam else None, pitch)
        large = os.path.join(d, "large_domains.tsv.gz")
        lt.to_csv(large, sep="\t", index=False)
        log(f"large program domains: {lt.domain.nunique()} domains, {lt.program.nunique()} programs, "
            f"{int(lt.groupby('domain').rescued.first().sum()) if len(lt) else 0} rescued")
    hc.run_beds(units, os.path.join(thin_d, "thin_assignments.tsv.gz"), os.path.join(d, "thin_beds.npz"), pitch,
                rows=rows, families=fam, large=large)
    sec = "none" if cfg["sections"] == "none" else os.path.join(stage_dir(cfg, "sections"), "sections.npz")
    cen = os.path.join(d, "census")
    noise = cfg["noise"]
    hc.run_census(cfg["prep"], cfg["fine"]["model"], os.path.join(d, "thin_beds.npz"), cen, peel_rows=rows,
                  peel_beds=beds, controls=noise.get("controls"), sections=sec, chunk=cfg["home"]["chunk"],
                  units_per_um_=cfg["units_per_um"], P=P)
    st = hc.run_verdicts(cen, d, declared=noise.get("declared"), known_noise=noise.get("known_noise"),
                         noise_candidates=noise.get("noise_candidates"), controls=noise.get("controls"),
                         drop_genes=noise.get("drop_genes"), units=units, families=fam, large=large, ds=cfg["name"],
                         rho_check=cfg["home"]["rho_check"], P=P)
    hc.region_composition(pd.read_csv(os.path.join(cen, "theta_mass_beds.tsv"), sep="\t"), P=P).to_csv(
        os.path.join(d, "region_composition.tsv"), sep="\t", index=False)   # naming aid for Tissue regions (report only)
    pools = os.path.join(thin_d, "fragment_pools.tsv")
    if os.path.exists(pools):                    # report only: kind, borderline and background flag per fragment pool
        with open(os.path.join(thin_d, "summary.json")) as fh:
            min_size = json.load(fh)["min_size"]
        hv = os.path.join(d, "home_verdicts.tsv")
        lab = hc.pool_labels(pd.read_csv(pools, sep="\t"),
                             pd.read_csv(hv, sep="\t") if os.path.exists(hv) else pd.DataFrame(columns=hc.HOME_COLS),
                             pd.read_csv(os.path.join(d, "background_flags.tsv"), sep="\t"),
                             thin.ThinParams.of(P)["c5_null"], min_size, P=P)
        lab.to_csv(os.path.join(d, "fragment_pools_labelled.tsv"), sep="\t", index=False)
    return dict(home_kept=st.get("home_kept"), n_sections=st.get("n_sections"),
                background_flagged=st.get("background_flagged"))


BODIES = {"sections": stage_sections, "kit": stage_kit, "tree": stage_tree, "coarse": stage_coarse,
          "thin": stage_thin, "home": stage_home}


# ----------------------------------------------------------------------------------------------------------- run ------
def run_peel(cfg, draws=DRAWS, fit=None, log=_log_default):
    """The peel's draws (each its own stage marker) and, once both exist and are current, the draw of record. Returns
    the peel marker, or None while a draw is missing."""
    d = stage_dir(cfg, "peel")
    if read_marker(stage_dir(cfg, "kit")) is not None:
        _descended_check(cfg)                    # before any cached draw or record is reused
    m = _done(cfg, d, stage_key(cfg, "peel"), "peel")
    if m is not None:
        _draws_current(cfg)                      # the draws the record was chosen from must still be intact
        log(f"peel: done ({m['finished']}), skipped")
        return m
    for n in draws:
        _build(cfg, _marker_dir(cfg, "peel", n), f"peel_draw{n}", stage_key(cfg, "peel", n), f"peel draw{n}",
               lambda out, n=n: BODIES_PEEL["draw"](cfg, out, log, fit, n), log)
    missing = [n for n in DRAWS if read_marker(_marker_dir(cfg, "peel", n)) is None]
    if missing:
        log(f"peel: draw(s) {missing} not done yet; the draw of record is chosen once both draws exist")
        return None
    _draws_current(cfg)                          # both keys current, both manifests intact, before comparing
    return _build(cfg, d, "peel", stage_key(cfg, "peel"), "peel", lambda out: BODIES_PEEL["compare"](cfg, out, log),
                  log, skip_dirs=tuple(f"draw{n}" for n in DRAWS))


BODIES_PEEL = {"draw": stage_peel_draw, "compare": stage_peel_compare}


def remove_stale(cfg, log=_log_default):
    """Delete the first stale, damaged or foreign-unfinished stage of this config's route and every later stage
    directory (a stale peel draw alone: that draw and the peel's record files). Only on the user's word
    (`run --remove-stale`). Returns the paths removed."""
    st = status(cfg)
    order = route_stages(cfg)
    bad = ("stale", "damaged")
    first, draws_bad = None, []
    for s in order:
        if s == "peel":
            draws_bad = [n for n in DRAWS if st.get(f"peel.draw{n}") in bad]
        if st.get(s) in bad or draws_bad:
            first = s
            break
    if first is None:
        return []
    removed = []
    i = order.index(first)
    if first == "peel":                          # keep the current draws: only a bad draw and the record are rebuilt
        removed += [_marker_dir(cfg, "peel", n) for n in draws_bad]
        removed += [os.path.join(stage_dir(cfg, "peel"), f)
                    for f in ("STAGE.json", "beds_of_record.tsv", "draw_of_record.json", ".BUILDING.json")]
        later = order[i + 1:]
    else:
        later = order[i:]
    removed += [stage_dir(cfg, s) for s in later]
    out = []
    for p in removed:
        if os.path.isdir(p):
            shutil.rmtree(p)
            out.append(p)
        elif os.path.isfile(p):
            os.remove(p)
            out.append(p)
    if first == "sections" and os.path.exists(_accepted_path(cfg)):
        os.remove(_accepted_path(cfg))
        out.append(_accepted_path(cfg))
    for p in out:
        log(f"removed {p}")
    return out


def run(cfg, until=None, only=None, draw=None, fit=None, log=_log_default, accept_sections=False, remove=False):
    """Run the stages of the config's route in order (until = last stage; only = that stage alone, its upstream must
    be done; draw = the one peel draw to run). cfg: a load_config result or a config path. fit(hex, meta, features, K,
    seed, prefix) -> results.tsv replaces punkst for the residue fits. accept_sections: the user accepted the detected
    Tissue sections. remove: delete a stale or damaged stage and every later one first (remove_stale).
    Returns {stages: {stage: info}, outcome, status, removed}. outcome: 'complete', 'stopped after <stage>',
    'NO-CLEAN-CUT' (kit or tree: a completed result), or 'waiting for draw <n>'."""
    if not isinstance(cfg, dict):
        cfg = load_config(cfg)
    os.makedirs(cfg["out"], exist_ok=True)
    removed = remove_stale(cfg, log) if remove else []
    _check_kit_stage(cfg)
    order = route_stages(cfg)
    for st_, what in ((only, "--only"), (until, "--until")):
        if st_ and st_ not in order:
            raise PipelineError(f"{what} {st_}: this config's Tissue regions come from the {cfg['regions']} (regions "
                                f"{cfg['regions']}); stages: {', '.join(order)}")
    if draw and cfg["regions"] != "peel":
        raise PipelineError("--draw applies to the peel; this config's Tissue regions come from the tree")
    if draw and ((only and only != "peel") or (until and order.index(until) < order.index("peel"))):
        raise PipelineError("--draw applies to the peel stage")
    if only:
        todo = [only]
        for u in upstream(cfg, only):
            _require(cfg, u)
    else:
        todo = list(order[: order.index(until) + 1]) if until else list(order)
    out, outcome = {}, None
    for s in todo:
        if s != "sections":
            _gate_sections(cfg, accept_sections, log)
        if s == "peel":
            km = _require(cfg, "kit")
            if km["info"]["cut"] is None:
                outcome = "NO-CLEAN-CUT"
                break
            m = run_peel(cfg, (draw,) if draw else DRAWS, fit, log)
            if m is None:
                outcome = "waiting for draw " + ", ".join(str(n) for n in DRAWS
                                                          if read_marker(_marker_dir(cfg, "peel", n)) is None)
                break
        else:
            if s == "coarse" and cfg["regions"] == "tree" and _require(cfg, "tree")["info"].get("outcome") != "chosen":
                outcome = "NO-CLEAN-CUT"         # the tree found no Tissue regions: a completed result
                break
            m = _build(cfg, stage_dir(cfg, s), s, stage_key(cfg, s), s, lambda d, s=s: BODIES[s](cfg, d, log), log)
        out[s] = m
        if s == "kit" and cfg["regions"] == "peel" and m["info"].get("cut") is None:
            outcome = "NO-CLEAN-CUT"             # a completed result: the peel does not run
            break
        if s == "tree" and m["info"].get("outcome") != "chosen":
            outcome = "NO-CLEAN-CUT"
            break
    if outcome is None:
        last = todo[-1]
        outcome = "complete" if last == "home" else f"stopped after {last}"
    with open(os.path.join(cfg["out"], "RUN.json"), "w") as fh:
        json.dump({s: (read_marker(stage_dir(cfg, s)) or {}).get("info") for s in order}, fh, indent=1, default=str)
    return dict(stages={s: m["info"] for s, m in out.items()}, outcome=outcome, status=status(cfg), removed=removed)


def status(cfg):
    """{stage: 'done' | 'pending' | 'unfinished' | 'stale' | 'damaged'} for every stage of the config's route, plus
    'peel.draw1' / 'peel.draw2' on the peel route (a draw can be stale while the peel stage itself is pending) and
    'not used (regions ...)' for the other route's stage."""
    st = {}
    for s in STAGES:
        if s in ROUTES and s != cfg["regions"]:
            st[s] = f"not used (regions {cfg['regions']})"
        else:
            st[s] = _state(cfg, stage_dir(cfg, s), s)
    if cfg["regions"] == "peel":
        for n in DRAWS:
            st[f"peel.draw{n}"] = _state(cfg, _marker_dir(cfg, "peel", n), "peel", n)
    return st


# ------------------------------------------------------------------------------------------------------- dry run ------
def _header(path):
    with open(path) as fh:
        return fh.readline().rstrip("\n").lstrip("#").split("\t")


def _need(fn, errs):
    """Run a Parameter-file read; a missing value becomes an error line (the run would exit 4)."""
    try:
        return fn()
    except UserFixableError as e:
        errs.append(str(e))
        return None


def dry_run(src, overrides=None, log=_log_default):
    """Validate the config, its inputs and the Parameter-file values every stage will read, without computing
    anything. Returns (errors, warnings, cfg or None, notes)."""
    from cartoagent.tissue import home as hc
    from cartoagent.tissue import kit as K_
    from cartoagent.tissue import peel as PL
    from cartoagent.tissue import thin as TH
    errs, warns, notes = [], [], []
    try:
        cfg = load_config(src, overrides)
    except UserFixableError as e:
        return [str(e)], [], None, []
    P = cfg["P"]
    files = [("prep hex", cfg["hex"]), ("prep meta", cfg["meta"]), ("prep features", cfg["features"]),
             ("fit_features", cfg["fit_features"]), ("fine.results", cfg["fine"]["results"]),
             ("fine.model", cfg["fine"]["model_file"])]
    files += [(f"seed {i}", s) for i, s in enumerate(cfg["seeds"], 1)]
    if cfg["regions"] == "tree":
        files += [(f"seed {i} model", s) for i, s in enumerate(cfg["seed_models"], 1)]
    if cfg["record"] != "kit":
        files.append(("record", cfg["record"]))
    if cfg.get("kit"):
        files += [(f"kit {f}", os.path.join(cfg["kit"], f)) for f in KIT_FILES if f != "classes.tsv"]
    if cfg["sections"] not in ("auto", "none"):
        files.append(("sections", cfg["sections"]))
    files += [(f"noise.{k}", v) for k, v in cfg["noise"].items()]
    present = {}
    for what, p in files:
        ok = os.path.isfile(p) and os.path.getsize(p) > 0
        present[what] = ok
        if not ok:
            errs.append(f"{what}: missing or empty: {p}"
                        + (" (run `cartoagent fit lda` for the seed fits)" if what.startswith("seed") else ""))
    n_hex = None
    if present.get("prep hex"):
        p = _header(cfg["hex"])
        try:
            float(p[1]); float(p[2]); int(p[4])
        except (ValueError, IndexError):
            errs.append(f"prep hex: first row is not 'key x y n_features n_molecules tokens...': {p[:6]}")
        else:
            from cartoagent.tissue.kit import read_hex_index
            _, hx, hy, _ = read_hex_index(cfg["hex"])
            n_hex = len(hx)
            err = check_lattice(cfg, hx, hy)
            if err:
                errs.append(err)
    if present.get("prep meta"):
        try:
            with open(cfg["meta"]) as fh:
                meta = json.load(fh)
        except ValueError as e:
            meta = {}
            errs.append(f"prep meta: not JSON ({e})")
        miss = [k for k in ("n_features", "dictionary", "n_units") if k not in meta]
        if miss and meta:
            errs.append(f"prep meta: missing {miss}")
        elif meta and present.get("prep features"):
            nf = sum(1 for line in open(cfg["features"]) if not line.startswith("#") and line.strip())
            if nf != int(meta["n_features"]):
                warns.append(f"prep features: {nf} names, hex.json n_features {meta['n_features']} (the kit and census "
                             f"index hex tokens by the features file; it must be the hex build's own list)")
            if n_hex is not None and int(meta["n_units"]) != n_hex:
                warns.append(f"hex.json n_units {meta['n_units']} vs {n_hex} hex rows")
    for i, s in enumerate(cfg["seeds"], 1):
        if present.get(f"seed {i}") and cfg["k"] is not None:
            h = _header(s)
            if h[3:] != [str(t) for t in range(int(cfg["k"]))]:
                errs.append(f"seed {i}: not a K = {cfg['k']} results.tsv (topic columns {h[3:6]}... {len(h) - 3})")
    if present.get("fine.results") and present.get("fine.model"):
        h = [t.strip() for t in _header(cfg["fine"]["results"])[3:]]
        hm = [c.strip() for c in _header(cfg["fine"]["model_file"])[1:]]
        want = [str(t) for t in range(len(h))]
        if h != want:                            # the thin tier writes ids, the home check reads them back as columns
            errs.append(f"fine.results: topic columns must be the ids 0..K-1 in order (got {h[:4]}... {len(h)} columns)")
        if hm != want:
            errs.append(f"fine.model: program columns must be 0..{len(h) - 1} in order, as in the results (got "
                        f"{hm[:4]}... {len(hm)} columns)")
    if cfg["record"] != "kit" and present.get("record") and n_hex is not None:
        z = np.load(cfg["record"])
        if "cls" not in z.files or len(z["cls"]) != n_hex:
            errs.append(f"record: an npz with one `cls` per hex row ({n_hex}) is required")
    if cfg["sections"] not in ("auto", "none") and present.get("sections") and n_hex is not None:
        ids = np.loadtxt(cfg["sections"], dtype=np.int64, ndmin=1)
        if len(ids) != n_hex or ids.min() < -1:
            errs.append(f"sections: one id per hex row ({n_hex}), ids >= 0 (or -1 = detect that row)")
    if cfg.get("kit") and all(present.get(f"kit {f}") for f in KIT_FILES if f != "classes.tsv"):
        rep_ = K_.read_report(cfg["kit"])
        if abs(float(rep_.get("lattice_um", cfg["lattice_um"])) / cfg["lattice_um"] - 1) > 1e-6:
            errs.append(f"kit: lattice_um {rep_.get('lattice_um')} in {cfg['kit']}, config {cfg['lattice_um']}")
        if n_hex is not None and rep_.get("n_hex") and int(rep_["n_hex"]) > n_hex:
            errs.append(f"kit: {rep_['n_hex']} kit rows, more than the {n_hex} hex rows")
        warns.append(f"kit: the existing kit {cfg['kit']} is used as is (cut {rep_.get('cut')}); the seeds feed the "
                     f"{cfg['regions']} only")
        w = _kit_nn_warning(cfg, rep_)
        if w:
            warns.append(w)
        try:
            _kit_floor_rule_stale(cfg, rep_, cfg["kit"])
        except PipelineError as e:
            warns.append(f"{e} (run refuses)")
    for k, p in cfg["noise"].items():
        if present.get(f"noise.{k}"):
            cols = _header(p)
            miss = [c for c in NOISE_KEYS[k] if c not in cols]
            if miss:
                errs.append(f"noise.{k}: needs columns {list(NOISE_KEYS[k])}, has {cols}")
    # every Parameter-file value the stages will read (exit 4 at run time otherwise)
    if cfg["sections"] != "none":
        _need(lambda: P.get("sections", "hexagon_gap_um", flag=("sections_gap_um", cfg["sections_gap_um"])), errs)
        _need(lambda: P.get("sections", "hexagon_min_mm2", flag=("sections_min_mm2", cfg["sections_min_mm2"])), errs)
    fl = {"k_dom": ("k (config)", cfg["k"]), "floor_descent": ("floor_descent (config)", cfg["floor_descent"])}
    kprm = None if cfg.get("kit") else _need(lambda: K_.kit_params(P, {k: v for k, v in fl.items() if v[1] is not None}),
                                             errs)
    if cfg["regions"] == "peel":
        _need(lambda: PL.peel_params(P), errs)
        try:
            PL.fit_settings(P)
        except UserFixableError as e:
            warns.append(f"{e} (needed only when a residue fit runs punkst)")
    else:
        from cartoagent.tissue import tree as TR
        _need(lambda: TR.settings(P), errs)
        _need(lambda: TR.gap_params(P), errs)
        _need(lambda: TR.dense_frac(P), errs)
        if cfg["tree"]["lam"] == "auto" and cfg["tree"]["target_classes"] is None:
            _need(lambda: P.get("tree_regions", "min_classes", flag=("--min-classes", cfg["tree"]["min_classes"])), errs)
    tp = TH.ThinParams(P, {"units_per_um": cfg["units_per_um"]})
    _need(lambda: tp.need(*(TH._run_groups(tp, cfg["thin"]["n_null"], None if cfg["sections"] == "none" else [0],
                                           None, TH.PHYS, TH.PHYS, TH.PHYS, False, False)
                            + list(TH.PHYS_KEYS) + list(TH.PEEL))), errs)
    _need(lambda: hc.gates(P, hc.GATES_ALL), errs)
    for key, want in (("a23_specific", True), ("a24_exact", True), ("presence_rule", "v1")):
        v = P.get("tissue_domains", key, default=PM.UNMEASURED)
        if not PM.is_unmeasured(v) and v != want:
            warns.append(f"tissue_domains.{key} = {v!r} in the Parameter files: cartoagent's home check always applies "
                         f"presence rule v1 with the specific-gene rule and the exact test; the value is not used")
    if kprm is not None and cfg["regions"] == "peel":
        area, rungs = kprm["area_floor_um2"], kprm["floor_rungs"]
        if cfg["floor_area_um2"] is not None and abs(cfg["floor_area_um2"] / area - 1) > 1e-3:
            warns.append(f"floor_area_um2 {cfg['floor_area_um2']:.0f} um^2 differs from the kit's {area:.0f} um^2: the "
                         f"peel's floor and the coarse domains' (kit) floor will disagree")
        floors = [K_.area_floor(cfg["lattice_um"], area / r, params=kprm) for r in rungs]
        small = ""
        if _current(cfg, "sections") is not None:
            with open(os.path.join(stage_dir(cfg, "sections"), "sections.tsv")) as fh:
                nh = [int(line.split("\t")[1]) for line in list(fh)[1:]]
            if nh:
                small = f" = {floors[0] / min(nh):.1%} of the smallest section ({min(nh)} hexagons)"
        notes.append(f"kit floor: rung 0 = {floors[0]} hexagons ({area:,.0f} um^2){small}; "
                     + (f"if < {kprm['band_min']} domains reach the band, the kit descends to "
                        + ", /".join(f"AREA_FLOOR/{r}" if i == 0 else str(r) for i, r in enumerate(rungs[1:]))
                        + f" ({', '.join(str(f) for f in floors[1:])} hexagons)"
                        if kprm["floor_descent"] else "floor descent off"))
        if not kprm["floor_descent"]:
            warns.append("floor_descent false: the single-floor rule; a Sample whose domains do not reach the area "
                         "floor ends NO-CLEAN-CUT")
    if cfg["descended_kit_proceed"]:
        warns.append("descended_kit_proceed true: a descended kit's class map goes to the peel without a ruling")
    kd = stage_dir(cfg, "kit")
    if os.path.exists(os.path.join(kd, "kit_report.txt")) and read_marker(kd) is not None:
        try:
            _kit_floor_rule_stale(cfg, K_.read_report(kd))
        except PipelineError as e:
            warns.append(f"{e} (run refuses)")
    if cfg["regions"] == "peel":
        from cartoagent import tools
        if not tools.find_binary("punkst"):
            warns.append("punkst is not on PATH (or CARTOAGENT_PUNKST): the peel's residue fits need it unless every "
                         "fit is already on disk")
    parent = os.path.dirname(cfg["out"]) or "."
    if not os.path.isdir(parent):
        errs.append(f"out: parent directory {parent} does not exist")
    st = status(cfg) if os.path.isdir(cfg["out"]) else {s: "pending" for s in route_stages(cfg)}
    for s_, v in st.items():
        if v in ("stale", "damaged"):
            why = ("built from another config or upstream build" if v == "stale" else
                   "outputs no longer match its STAGE.json")
            warns.append(f"{s_} is {v.upper()} ({why}): run refuses until {s_.replace('.', '/')} and every later stage "
                         f"directory is removed (run --remove-stale)")
    rv = sections_review(cfg) if os.path.isdir(cfg["out"]) else "not needed"
    if rv == "needed":
        warns.append("sections: the detected Tissue sections await review (run stops with exit 3 until "
                     "--accept-sections, a pinned file or \"none\")")
    notes.insert(0, f"config {cfg['name']}: out {cfg['out']}; lattice {cfg['lattice_um']} um at {cfg['units_per_um']} "
                    f"units/um; {n_hex if n_hex is not None else '?'} hex rows; sections {cfg['sections']}; regions "
                    f"{cfg['regions']}; record {cfg['record']}")
    notes.insert(1, "stages: " + "  ".join(f"{s}={v}" for s, v in st.items()))
    for n in notes:
        log(n)
    for w in warns:
        log(f"WARNING {w}")
    for e in errs:
        log(f"ERROR {e}")
    return errs, warns, cfg, notes


# ---------------------------------------------------------------------------------------------------------- init ------
def seed_paths(prep_rel, k, n_seeds):
    """The seed results `fit lda <prep> --k K --seeds 1..n` writes, relative to the config directory."""
    return [os.path.join(prep_rel, f"k{int(k)}_s{s}.results.tsv") for s in range(1, int(n_seeds) + 1)]


def write_config(path, doc, force=False):
    """Write a config JSON; an existing file is refused unless force."""
    if os.path.exists(path) and not force:
        raise PipelineError(f"{path} exists; pass --force to rewrite it (stages built under it may then be stale)")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    return path
