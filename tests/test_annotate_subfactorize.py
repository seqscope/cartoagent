"""cartoagent.annotate.subfactor and `annotate subfactorize`, offline (every fit is a mock; punkst never runs).

Ported from carto-ops tests/test_subfactor.py (the sub-factorize parts):
  - a 30 x 12 hexagon grid in three programs (columns 0-9, 10-19, 20-29) as a `fit prep` directory; column 19 has no
    theta row (the transform dropped it); program 1 hides two halves (rows 0-5, 6-11) that the mock child fit
    recovers at K_child 2, columns permuted in seed 2, one row dropped by seed 3
  - sub-factorize program 1: the subset is exactly its 108 hexagons with a theta row, in hex.txt order (meta n_units
    108); children S1.0 / S1.1 with share 0.5, ARI 1.0 over every seed pair, partners matched across the permutation;
    dependents: factor 1, its domains, the regions listing it or holding one of its domains (two layers) are marked
    stale with their label text kept; unlabelled dependents are listed, not invented; every other label is untouched;
    --min-share drops a region listing the program below it; a later naming pass clears a stale mark; the lineage
    is <stem>.lineage.json beside the store with paths relative to its folder (none absolute), or the file given
  - refusals write no label and no lineage: an unknown program, K_child 1, one seed, too few hexagons, a results
    file that is not the prep's, a meta of another row count (before the fit directory exists), a lineage of another
    build, a store of another build, a labelled region layer without its partition, the same fit twice (also with
    its seeds in another order, or into another output folder), a fitter that fails, drops 5 % of the rows or
    writes no model; a dry run writes nothing
  - CLI on a toy Catalog in a Runbook: the --dry-run command chain (three punkst topic-model commands, nothing
    written; on a missing store the store is not created), a run with punkst replaced by a fake tools.run (stale
    marks and the lineage beside the store, which `annotate status` reads without --lineage), a Parameter file,
    exit 4 without a gate value, a prep of another model refused
"""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from cartoagent import hexgrid, labels as L, names as N, tools
from cartoagent.annotate import markerref as M, subfactor as SF
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single, model_genes, write_model_tables

NX, NY, G = 30, 12, 12
GENES = [f"g{i}" for i in range(G)]
MODEL = "t1-f4"
BUILD = "b0001"
SETTINGS = {"min_rows": 50, "missing_max": 0.01, "top_genes": 8, "cos_min": 0.8, "seeds_min": 2,
            "spec_share_min": 1e-4}
LABELS = {"factor": {"0": "P zero", "1": "P one", "2": "P two"}, "domain": {"0": "D zero", "2": "D two"},
          "region_tree": {"0": "R zero"},
          "region_alt": {"5": "R five", "6": {"label": "R six", "evidence": "genes: g1 | term: term_x | round 1"},
                         "7": "R seven"}}


def refuses(fn, *want, exc=UserFixableError):
    with pytest.raises(exc) as e:
        fn()
    assert all(w in str(e.value) for w in want), (want, str(e.value))
    return str(e.value)


def _box(x0, y0=0.0):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x0 + 1, y0], [x0 + 1, y0 + 1], [x0, y0 + 1], [x0, y0]]]}


def _fc(path, feats):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": _box(i), "properties": p} for i, p in enumerate(feats)]}))
    return path


class World:
    """The grid as a `fit prep` directory (hex.txt, hex.json, <model>.results.tsv), two partitions and a Labels
    store with one naming pass."""

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        j, i = np.divmod(np.arange(NX * NY), NX)
        self.i, self.j = i, j
        self.keys = [f"{r:08x}" for r in range(len(i))]
        self.kidx = {k: r for r, k in enumerate(self.keys)}
        x, y = i + 0.5 * (j % 2), j * 0.8660254
        rng = np.random.default_rng(3)
        counts = rng.integers(1, 6, (len(i), G))
        self.prep = self.tmp / "prep"
        hexgrid.write_hex(self.prep / "hex.txt", x, y, counts, GENES, 1.0, keys=self.keys, sort_keys=True)
        self.top = np.where(i < 10, 0, np.where(i < 20, 1, 2))
        self.half = (j >= NY // 2).astype(int)                 # program 1's hidden halves
        h = hexgrid.read_hex(self.prep / "hex.txt")
        self.hex_keys, self.hx, self.hy, self.counts = h.keys, h.x, h.y, h.counts
        rows = [r for r, k in enumerate(h.keys) if self.i[self.kidx[k]] != 19]   # column 19: no theta row
        theta = np.full((len(rows), 4), 0.1)
        for n, r in enumerate(rows):
            theta[n, self.top[self.kidx[h.keys[r]]]] = 0.7
        hexgrid.write_results(self.prep / f"{MODEL}.results.tsv", [h.keys[r] for r in rows], h.x[rows], h.y[rows],
                              theta)
        self.tree = _fc(self.tmp / "tree.geojson", [
            {"title": "C0", "level": "class", "class_token": "0", "top_factors": "0:0.67|1:0.33",
             "member_domains": "D0;D2"},
            {"title": "C1", "level": "class", "class_token": "1", "top_factors": "2:0.67|1:0.33",
             "member_domains": "D1;D3"},
            {"title": "D0", "level": "domain", "domain_id": 0, "top_factors": "1:1.0"},
            {"title": "D1", "level": "domain", "domain_id": 1, "kind": "rescued", "top_factors": "1:1.0"},
            {"title": "D2", "level": "domain", "domain_id": 2, "top_factors": "0:1.0"},
            {"title": "D3", "level": "domain", "domain_id": 3, "top_factors": "2:1.0"}])
        self.alt = _fc(self.tmp / "alt.geojson", [
            {"title": "5", "top_factors": "0:0.9|1:0.1", "member_domains": "D2"},
            {"title": "6", "top_factors": "1:1.0", "member_domains": "D0;D1"},
            {"title": "7", "top_factors": "2:1.0", "member_domains": "D3"}])

    def parts(self):
        return [M.read_partition(self.tree, "tree"), M.read_partition(self.alt, "alt")]

    def store(self, d, build=BUILD):
        sp = Path(d) / "names" / f"syn.{MODEL}.labels.json"
        st = L.init(sp, build, {"factor": ["0", "1", "2", "3"]}, name="syn")
        M.register_partitions(sp, st, self.parts())
        L.merge(sp, {"labels": LABELS}, 1)
        return sp

    def mock(self, drop=0, fail=False, model=True):
        """fit(hex, meta, features, K, seed, prefix): child label = the row's half, columns reversed in seed 2; seed 3
        drops one row (plus `drop` more in every seed); beta = 3 marker genes per half."""
        def fit(hexr, metar, feat, K, seed, prefix):
            if fail:
                raise RuntimeError("mock fit failed")
            rows = [ln.split("\t", 3) for ln in open(hexr)]
            perm = np.arange(K)[::-1] if seed == 2 else np.arange(K)
            lab = perm[self.half[[self.kidx[p[0]] for p in rows]]]
            gone = set(range(drop)) | ({len(rows) - 1} if seed == 3 else set())
            with open(f"{prefix}.results.tsv", "w") as fh:
                fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(K))) + "\n")
                for r, (p, lb) in enumerate(zip(rows, lab)):
                    if r in gone:
                        continue
                    q = np.full(K, 0.1 / (K - 1))
                    q[lb] = 0.9
                    fh.write(f"{p[0]}\t{p[1]}\t{p[2]}\t" + "\t".join(f"{v:.4f}" for v in q) + "\n")
            if model:
                B = np.full((G, K), 0.1)
                for h in range(2):
                    B[h * 3:h * 3 + 3, perm[h]] = 10.0
                hexgrid.write_model(f"{prefix}.model.tsv", GENES, B)
            return f"{prefix}.results.tsv"
        return fit


def split(W, sp, out, fit=None, **kw):
    args = dict(prep_dir=W.prep, model=MODEL, programs=[1], k=2, seeds=(1, 2, 3), parts=W.parts(), build=BUILD,
                settings=dict(SETTINGS))
    for key in list(kw):
        if key in args:
            args[key] = kw.pop(key)
    args["settings"].update(kw.pop("settings_update", {}))
    return SF.subfactorize(sp, args["prep_dir"], args["model"], args["programs"], args["k"], out, fit or W.mock(),
                           args["settings"], seeds=args["seeds"], parts=args["parts"], build=args["build"], **kw)


def snap(sp):
    lp = SF.lineage_path(sp)
    return Path(sp).read_bytes(), lp.read_bytes() if lp.exists() else None


@pytest.fixture
def world(tmp_path):
    W = World(tmp_path)
    return W, W.store(tmp_path), tmp_path / "sf"


# ---------------------------------------------------------------- sub-factorize

def test_subfactorize(world):
    W, sp, out = world
    before = L.load(sp)["labels"]
    rec = split(W, sp, out)
    sub = [r for r, k in enumerate(W.hex_keys) if W.top[W.kidx[k]] == 1 and W.i[W.kidx[k]] != 19]
    assert rec["n_hex"] == len(sub) == 108 and rec["n_with_theta"] == 348 and rec["n_prep"] == 360, rec["n_hex"]
    h = hexgrid.read_hex(Path(rec["dir"]) / "hex_sub.txt")
    assert h.keys == [W.hex_keys[r] for r in sub], "subset rows / order"
    assert np.allclose(h.x, W.hx[sub]) and np.allclose(h.y, W.hy[sub])
    assert (h.counts != W.counts[sub]).nnz == 0 and h.features == GENES
    assert json.loads((Path(rec["dir"]) / "hex_sub.json").read_text())["n_units"] == 108
    assert [c["id"] for c in rec["children"]] == ["S1.0", "S1.1"] and rec["op"] == "S1", rec["children"]
    assert all(c["share"] == 0.5 and c["n_seeds"] == 3 and c["stable"] for c in rec["children"]), rec["children"]
    c0 = rec["children"][0]
    assert c0["partners"]["2"]["partner"] == 1 and c0["partners"]["3"]["partner"] == 0, c0
    assert c0["partners"]["2"]["cos"] > 0.99 and c0["top"][0][0] in ("g0", "g1", "g2"), c0
    assert [g for g, _ in c0["specific"][:3]] and {g for g, _ in c0["specific"][:3]} == {"g0", "g1", "g2"}
    assert rec["ari_mean"] == rec["ari_min"] == 1.0 and len(rec["ari_pairs"]) == 3, rec["ari_pairs"]
    assert [f["dropped"] for f in rec["fits"]] == [0, 0, 1], rec["fits"]
    assert rec["reference_seed"] == 1
    assert rec["unlabelled"] == {"domain": ["1"], "region_tree": ["1"]}, rec["unlabelled"]
    stale = {(k, i) for k, v in rec["stale"].items() for i in v}
    assert stale == {("factor", "1"), ("domain", "0"), ("domain", "1"), ("region_tree", "0"), ("region_tree", "1"),
                     ("region_alt", "5"), ("region_alt", "6")}, stale
    assert "holds domain 0 (factor 1)" in rec["stale"]["region_alt"]["6"], rec["stale"]["region_alt"]
    assert rec["marked"] == {"factor": ["1"], "domain": ["0"], "region_tree": ["0"], "region_alt": ["5", "6"]}
    after = L.load(sp)["labels"]
    for kind, i in [("factor", "1"), ("domain", "0"), ("region_tree", "0"), ("region_alt", "5"), ("region_alt", "6")]:
        e, b = after[kind][i], before[kind][i]
        assert e["stale"] is True and e["label"] == b["label"] and e["history"] == b["history"], (kind, i, e)
        assert e["evidence"] == b["evidence"] and e.get("prev") == b.get("prev") and e["pass"] == 1, e
        assert e["stale_reason"].startswith(f"subfactorize S1 (fit {rec['fit_id']}): "), e
        assert e["stale_reason"].endswith("; re-tag"), e
    # the cited genes and declared term of a stale label stay readable: its evidence is untouched
    assert after["region_alt"]["6"]["evidence"] == "genes: g1 | term: term_x | round 1"
    for kind, i in [("factor", "0"), ("factor", "2"), ("domain", "2"), ("region_alt", "7")]:
        assert after[kind][i] == before[kind][i], (kind, i)
    assert "1" not in after.get("region_tree", {}) and "1" not in after["domain"], "an unlabelled dependent got an entry"
    # the lineage sits beside the store (the file combine / status / round read), with paths relative to it
    lp = SF.lineage_path(sp)
    assert lp == sp.with_name(f"syn.{MODEL}.lineage.json") and rec["lineage"] == str(lp) and not list(out.glob("*.lineage.json"))
    lin = json.loads(lp.read_text())
    assert lin["build"] == BUILD and [o["op"] for o in lin["ops"]] == ["S1"] and lin["ops"][0]["fit_id"] == rec["fit_id"]
    op = lin["ops"][0]
    assert op["previous"] == {"1": "P one"} and op["k"] == 2 and op["seeds"] == [1, 2, 3] and op["programs"] == [1]
    assert op["children"] == rec["children"] and op["settings"] == SETTINGS
    fd = f"../sf/{rec['fit_id']}"
    assert op["store"] == sp.name and op["dir"] == fd and op["subset"] == f"{fd}/hex_sub.txt", op
    assert op["prep"] == "../prep" and op["features"] == "../prep/hex.feature.stats.tsv", op
    assert [(f["results"], f["model"]) for f in op["fits"]] == [
        (f"{fd}/k2_s{s}.results.tsv", f"{fd}/k2_s{s}.model.tsv") for s in (1, 2, 3)], op["fits"]
    assert "lineage" not in op and str(W.tmp.resolve()) not in lp.read_text(), "an absolute path in the lineage"
    assert (lp.parent / op["dir"]).resolve() == Path(rec["dir"]), "a lineage path does not resolve"
    rep = SF.stale_report(sp)
    assert set(rep["labels"]) == {"factor", "domain", "region_tree", "region_alt"}, rep
    assert rep["unlabelled"] == {"domain": ["1"], "region_tree": ["1"]}, rep
    # --min-share: a region listing the program below it (and holding none of its domains) is no longer a dependent
    d02 = SF.dependents(W.parts(), [1], True, min_share=0.2)
    assert "5" not in d02["region_alt"] and "0" in d02["region_tree"], d02
    # a later pass that labels a stale item clears it
    L.merge(sp, {"region_tree": {"0": "R zero, re-tagged"}}, 2)
    assert "region_tree" not in SF.stale_items(L.load(sp)), "not cleared"
    # the seed order given never changes the children or the fit id
    sp2 = W.store(W.tmp / "rev")
    rev = split(W, sp2, W.tmp / "sf_rev", seeds=(3, 1, 2))
    assert rev["reference_seed"] == 1 and rev["fit_id"] == rec["fit_id"]
    assert [(c["id"], c["partners"]) for c in rev["children"]] == [(c["id"], c["partners"]) for c in rec["children"]]


def test_refusals(world):
    W, sp, out = world
    rec = split(W, sp, out)
    s0 = snap(sp)
    tmp = W.tmp
    refuses(lambda: split(W, sp, out, programs=[1, 9]), "program(s) [9] are not factors")
    refuses(lambda: split(W, sp, out, programs=[3]), "too few to refit")       # factor 3 is never top
    refuses(lambda: split(W, sp, out, k=1), "K_child must be")
    refuses(lambda: split(W, sp, out, seeds=(1,)), "at least 2 distinct")
    refuses(lambda: split(W, sp, out, settings_update={"min_rows": 500}), "too few to refit")
    refuses(lambda: split(W, sp, out, settings_update={"cos_min": 1.5}), "cos_min must be a number in [0, 1]")
    moved = tmp / "moved"
    shutil.copytree(W.prep, moved)
    lines = (moved / "hex.txt").read_text().splitlines(keepends=True)
    p = lines[40].split("\t")
    p[1] = f"{float(p[1]) + 0.3:.4f}"
    lines[40] = "\t".join(p)
    (moved / "hex.txt").write_text("".join(lines))
    refuses(lambda: split(W, sp, out, prep_dir=moved), "not this prep's results")
    bad = tmp / "bad_meta"
    shutil.copytree(W.prep, bad)
    meta = json.loads((bad / "hex.json").read_text())
    (bad / "hex.json").write_text(json.dumps(dict(meta, n_units=7)))
    refuses(lambda: split(W, sp, tmp / "f0", prep_dir=bad), "not this hex file's meta")
    assert not (tmp / "f0").exists(), "a refused meta wrote the fit directory"
    refuses(lambda: split(W, sp, out), "is already recorded as S1")
    refuses(lambda: split(W, sp, out, seeds=(3, 2, 1)), "is already recorded as S1")   # the same seeds, another order
    # one lineage per store, whatever the output folder: the same fit into a new folder refuses too
    refuses(lambda: split(W, sp, tmp / "f7"), "is already recorded as S1")
    other_lin = tmp / "other.lineage.json"
    other_lin.write_text(json.dumps({"name": "syn", "build": "zzz", "ops": []}))
    refuses(lambda: split(W, sp, tmp / "f8", lineage=other_lin), "lineage of 'syn' build 'zzz'")
    refuses(lambda: split(W, sp, tmp / "f4", build="other"), "not the current build 'other'")
    refuses(lambda: split(W, sp, tmp / "f5", parts=W.parts()[:1]), "region_alt", "without the partition")
    other = _fc(tmp / "tree2.geojson", [{"title": "C0", "level": "class", "class_token": "0", "top_factors": "1:1"}])
    refuses(lambda: split(W, sp, tmp / "f6", parts=[M.read_partition(other, "tree"), W.parts()[1]]),
            "the regions changed")
    # a fitter that fails, drops rows or writes no model: on a store with no op yet (the fit id is new there)
    spf = W.store(tmp / "fresh")
    sf0 = snap(spf)
    refuses(lambda: split(W, spf, tmp / "f1", fit=W.mock(fail=True)), "mock fit failed", exc=RuntimeError)
    refuses(lambda: split(W, spf, tmp / "f2", fit=W.mock(drop=6)), "have no result")
    refuses(lambda: split(W, spf, tmp / "f3", fit=W.mock(model=False)), "model.tsv")
    assert snap(spf) == sf0 and sf0[1] is None, "a failed fit wrote labels or lineage"
    assert snap(sp) == s0, "a refusal wrote labels or lineage"
    assert json.loads(other_lin.read_text())["ops"] == [], "a refusal wrote the --lineage file"
    assert not list(tmp.glob("f*/**/*.lineage.json")), "a lineage in an output folder"
    for d in ("f4", "f5", "f6", "f7", "f8"):
        assert not (tmp / d).exists(), f"a refusal before the fits wrote {d}"
    dry = split(W, sp, tmp / "dry", programs=[0], dry_run=True)
    assert not (tmp / "dry").exists() and dry["n_hex"] == 120 and dry["dry_run"] and snap(sp) == s0, dry
    assert dry["commands"] == [] and dry["would_mark"]["factor"] == {"0": dry["would_mark"]["factor"]["0"]}
    refuses(lambda: split(W, sp, tmp / "f9", store=L.load(sp)), "only under a dry run")
    assert rec["op"] == "S1"
    # a lineage given with `lineage=` takes the op; the default file beside the store is left alone
    sp3 = W.store(tmp / "three")
    alt = tmp / "elsewhere" / "alt.lineage.json"
    r3 = split(W, sp3, tmp / "sf3", lineage=alt)
    assert r3["lineage"] == str(alt) and alt.is_file() and not SF.lineage_path(sp3).exists()
    assert json.loads(alt.read_text())["ops"][0]["store"] == "../three/names/syn.t1-f4.labels.json"
    assert SF.stale_report(sp3, alt)["unlabelled"] == {"domain": ["1"], "region_tree": ["1"]}


def test_dependents_and_matching():
    parts = [{"layer": "x", "regions": {"a": {"comp": [[1, 0.5]], "members": [None]}}, "domains": {}}]
    assert SF.dependents(parts, [1]) == {"factor": {"1": "factor 1 was sub-factorized"},
                                         "region_x": {"a": "lists factor 1 (share 0.5)"}}
    assert SF.dependents(parts, [1], include_programs=False, min_share=0.6) == {}
    B = np.eye(3) + 0.01
    pairs = SF.program_match(["a", "b", "c"], B, ["c", "a", "b"], B[[2, 0, 1]][:, [1, 2, 0]])
    assert [(a, b) for a, b, _ in pairs] == [(0, 2), (1, 0), (2, 1)] and all(c > 0.99 for *_, c in pairs)
    assert SF.program_match(["a"], B[:1], ["z"], B[:1]) == []
    st = SF.seed_stability([(["a", "b", "c"], B), (["x", "y", "z"], B)], 0.8, 2)
    assert all(r["partners"][1] == (-1, None) and r["n_seeds"] == 1 and not r["stable"] for r in st), st
    refuses(lambda: SF.check_settings(dict(SETTINGS, min_rows=None)), "settings missing: min_rows")


# ---------------------------------------------------------------- CLI on a toy Catalog in a Runbook

TOY_MODEL, TOY_K = "t12-f6", 6
GATES = ["--min-rows", "5", "--missing-max", "0.05", "--cos-min", "0.8", "--seeds-min", "2",
         "--spec-share-min", "0.0001", "--n-epochs", "3"]


@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    folder = make_single(tmp_path / "data" / "single")
    genes = model_genes(48)
    write_model_tables(folder, TOY_MODEL, K=TOY_K, genes=genes, seed=1)
    rb = tmp_path / "rb"
    (rb / "names").mkdir(parents=True)
    (rb / "runbook.yaml").write_text(f"name: rb\ndatasets:\n  toy: {folder}\n")
    sp = rb / "names" / f"toy.{TOY_MODEL}.labels.json"
    ds = N.open_located(N.locate(sp))
    sp, st = N.ensure_store(sp, ds=ds)
    L.merge(sp, {"factor": {"2": "Program two", "4": "Program four"}}, 1)
    # a prep: 20 x 10 hexagons at pitch 12; columns 0-9 topped by factor 2, columns 10-19 by factor 4
    prep = tmp_path / "prep"
    j, i = np.divmod(np.arange(200), 20)
    x, y = 12.0 * (i + 0.5 * (j % 2)), 12.0 * 0.8660254 * j
    counts = np.random.default_rng(5).integers(0, 4, (200, len(genes)))
    counts[:, 0] += 1
    order = hexgrid.write_hex(prep / "hex.txt", x, y, counts, genes, 12.0, seed=1)
    h = hexgrid.read_hex(prep / "hex.txt")
    theta = np.full((200, TOY_K), 0.04)
    top = np.where(i < 10, 2, 4)[order]
    theta[np.arange(200), top] = 0.8
    hexgrid.write_results(prep / f"{TOY_MODEL}.results.tsv", h.keys, h.x, h.y, theta)
    shutil.copy(folder / f"{TOY_MODEL}-model.tsv", prep / f"{TOY_MODEL}.model.tsv")
    return tmp_path, rb, sp, prep, genes


def fake_punkst(genes, calls):
    """tools.run stand-in for punkst topic-model: child label = the hexagon's row parity band (y above or below the
    middle), written to <out-prefix>.results.tsv / .model.tsv as punkst would."""
    def run(cmd, stdout=None, check=True, capture=False, cwd=None):
        cmd = [str(c) for c in cmd]
        assert cmd[:2] == ["punkst", "topic-model"], cmd
        calls.append(cmd)
        arg = {cmd[n]: cmd[n + 1] for n in range(2, len(cmd) - 1) if cmd[n].startswith("--")}
        K, pre = int(arg["--n-topics"]), arg["--out-prefix"]
        rows = [ln.split("\t", 3) for ln in open(arg["--in-data"])]
        ys = np.array([float(r[2]) for r in rows])
        lab = (ys > np.median(ys)).astype(int)
        with open(f"{pre}.results.tsv", "w") as fh:
            fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(K))) + "\n")
            for r, lb in zip(rows, lab):
                q = np.full(K, 0.1 / (K - 1))
                q[lb] = 0.9
                fh.write(f"{r[0]}\t{r[1]}\t{r[2]}\t" + "\t".join(f"{v:.4f}" for v in q) + "\n")
        B = np.full((len(genes), K), 0.5)
        for c in range(K):
            B[c * 4:c * 4 + 4, c] = 30.0
        hexgrid.write_model(f"{pre}.model.tsv", genes, B)
        if stdout:
            Path(stdout).write_text("fake punkst\n")
    return run


def test_cli_dry_run_command_chain(toy, run_json, monkeypatch):
    tmp, rb, sp, prep, genes = toy
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(tmp / "no_punkst"))     # never executed under a dry run
    before = sp.read_bytes()
    out = tmp / "res" / "sf"
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "2", "--k-child", "2",
                        "--seeds", "3,1,2", "-o", str(out), "--dry-run", *GATES)
    assert code == 0, js
    r = js["result"]
    assert r["dry_run"] and r["n_hex"] == 100 and r["programs"] == [2] and r["seeds"] == [1, 2, 3], r
    cmds = r["commands"]
    assert len(cmds) == 3 and all("topic-model" in c and "--reproducible-init" in c and "--transform" in c
                                  for c in cmds), cmds
    assert [c.split("--seed ")[1].split()[0] for c in cmds] == ["1", "2", "3"], cmds
    assert all("--n-topics 2" in c and "--n-epochs 3" in c and "hex_sub.txt" in c and "--minibatch-size 500" in c
               for c in cmds), cmds
    assert all(f"{r['fit_id']}/k2_s" in c for c in cmds), cmds
    assert r["stale"] == {"factor": {"2": "factor 2 was sub-factorized"}} and r["would_mark"]["factor"]
    assert not out.exists() and sp.read_bytes() == before, "a dry run wrote"
    # the global --dry-run gives the same plan
    code, js2 = run_json("--dry-run", "annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "2",
                         "--k-child", "2", "-o", str(out), *GATES)
    assert code == 0 and js2["result"]["commands"] == cmds and not out.exists(), js2
    assert not SF.lineage_path(sp).exists(), "a dry run wrote the lineage"
    # a dry run on a store that does not exist yet reports it and creates nothing
    missing = rb / "names" / f"toy2.{TOY_MODEL}.labels.json"
    (rb / "runbook.yaml").write_text((rb / "runbook.yaml").read_text() + f"  toy2: {tmp / 'data' / 'single'}\n")
    names_before = sorted(p.name for p in (rb / "names").iterdir())
    code, js3 = run_json("annotate", "subfactorize", str(missing), "--prep", str(prep), "-k", "2", "--k-child", "2",
                         "-o", str(out), "--dry-run", *GATES)
    assert code == 0 and "does not exist" in js3["result"]["store_note"], js3
    assert js3["result"]["stale"] == {"factor": {"2": "factor 2 was sub-factorized"}}, js3
    assert js3["result"]["would_mark"] == {} and js3["result"]["unlabelled"] == {"factor": ["2"]}, js3
    assert not missing.exists() and sorted(p.name for p in (rb / "names").iterdir()) == names_before, "dry run wrote"
    assert not out.exists()


def test_cli_run_marks_stale(toy, run_json, monkeypatch):
    tmp, rb, sp, prep, genes = toy
    calls = []
    monkeypatch.setattr(tools, "run", fake_punkst(genes, calls))
    out = tmp / "res" / "sf"
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-m", "t12_f6", "-k", "2",
                        "--k-child", "2", "-o", str(out), "--note", "split the band", *GATES)
    assert code == 0, js
    r = js["result"]
    assert len(calls) == 3 and r["n_hex"] == 100 and r["ari_mean"] == 1.0, r
    assert [c["share"] for c in r["children"]] == [0.5, 0.5] and all(c["stable"] for c in r["children"])
    assert r["marked"] == {"factor": ["2"]} and r["unlabelled"] == {}
    st = L.load(sp)
    assert st["labels"]["factor"]["2"]["stale"] is True and st["labels"]["factor"]["2"]["label"] == "Program two"
    assert not st["labels"]["factor"]["4"].get("stale")
    lp = sp.with_name(f"toy.{TOY_MODEL}.lineage.json")          # beside the store, not in OUT
    assert r["lineage"] == str(lp) and not list(out.glob("*.lineage.json")), r["lineage"]
    lin = json.loads(lp.read_text())
    assert lin["ops"][0]["note"] == "split the band" and lin["ops"][0]["fit_settings"]["n_epochs"] == 3
    assert all(f["reused"] is False and f["command"][:2] == ["punkst", "topic-model"] for f in lin["ops"][0]["fits"])
    assert str(tmp.resolve()) not in lp.read_text() and str(tmp) not in lp.read_text(), "absolute path in names/"
    assert all(f"../../res/sf/{r['fit_id']}/hex_sub.txt" in f["command"] for f in lin["ops"][0]["fits"]), \
        lin["ops"][0]["fits"]
    prov = json.loads(Path(r["provenance"]).read_text())
    assert prov["inputs"]["model"] == TOY_MODEL and prov["params"]["k_child"] == 2
    assert {g["key"] for g in prov["params"]["gates"]} >= {"min_rows", "missing_max", "cos_min", "n_epochs"}
    assert r["prep_check"]["checked"] is False
    # `annotate status` reads the lineage beside the store without --lineage: the children are listed
    code, js = run_json("annotate", "status", str(sp), "-o", str(tmp / "st"))
    assert code == 0, js
    kids = [e for e in js["result"]["entries"] if e["key"].startswith(f"{r['fit_id']}:")]
    assert [e["key"] for e in kids] == [f"{r['fit_id']}:0", f"{r['fit_id']}:1"], js["result"]["entries"]
    assert js["result"]["counts"]["model"] == {"child": 2, "store": TOY_K}, js["result"]["counts"]
    doc = json.loads((tmp / "st" / "label_status.json").read_text())
    assert doc["fits"][r["fit_id"]]["op"] == "S1", doc["fits"]
    # one lineage per store: the same fit into a new folder refuses before punkst runs again
    n_calls = len(calls)
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "2", "--k-child", "2",
                        "-o", str(tmp / "res" / "sf2"), *GATES)
    assert code == 4 and "already recorded as S1" in js["message"], js
    assert len(calls) == n_calls and not (tmp / "res" / "sf2").exists()


def test_cli_params_file_and_refusals(toy, run_json, monkeypatch):
    tmp, rb, sp, prep, genes = toy
    monkeypatch.setattr(tools, "run", fake_punkst(genes, []))
    out = tmp / "res" / "sf"
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "4", "--k-child", "2",
                        "-o", str(out), "--n-epochs", "3")
    assert code == 4 and "subfactor.min_rows" in js["message"] and not out.exists(), js
    pf = tmp / "params.yaml"
    pf.write_text("subfactor:\n  min_rows: {value: 5, class: DRAFT, source: test}\n  missing_max: 0.05\n"
                  "  cos_min: 0.8\n  seeds_min: 2\n  spec_share_min: 0.0001\nfit:\n  n_epochs: 3\n")
    (prep / "fit.prep.provenance.json").write_text(json.dumps({"inputs": {"model": "t12-f3"}}))
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "4", "--k-child", "2",
                        "-o", str(out), "--params", str(pf))
    assert code == 4 and "prep of another Model" in js["message"], js
    # a newer prep keeps the Dataset in a record (inputs.dataset = {id, sample, ...}): still checked
    (prep / "fit.prep.provenance.json").write_text(json.dumps(
        {"inputs": {"model": TOY_MODEL, "dataset": {"id": "another-dataset", "sample": None}}}))
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "4", "--k-child", "2",
                        "-o", str(out), "--params", str(pf))
    assert code == 4 and "Dataset 'another-dataset'" in js["message"], js
    (prep / "fit.prep.provenance.json").write_text(json.dumps({"inputs": {"model": TOY_MODEL}}))
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-k", "4", "--k-child", "2",
                        "-o", str(out), "--params", str(pf))
    assert code == 0 and js["result"]["prep_check"]["checked"] and js["result"]["marked"] == {"factor": ["4"]}, js
    g = {x["key"]: x for x in js["result"]["gates"]}
    assert g["min_rows"]["origin"] == "params-file" and g["min_rows"]["class"] == "DRAFT"
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(prep), "-m", "t12-f3", "-k", "4",
                        "--k-child", "2", "-o", str(tmp / "x"), *GATES)
    assert code == 4 and "is of model" in js["message"], js
    code, js = run_json("annotate", "subfactorize", str(sp), "--prep", str(tmp), "-k", "4", "--k-child", "2",
                        "-o", str(tmp / "x"), *GATES)
    assert code == 4 and "not a `fit prep` directory" in js["message"], js
