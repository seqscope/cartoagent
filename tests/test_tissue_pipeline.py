"""cartoagent.tissue.pipeline and `cartoagent tissue-domains`: the tissue-domain pipeline end to end on a synthetic Sample
(ported from carto-ops tests/test_tissue_domains.py; offline: mocked residue fits, no punkst, patched Catalog loaders).

The synthetic Sample is a `fit prep` directory: a hexagon lattice of 6 x 6 blocks (18 x 18 hexagons at 18 um), 24
tissues (12 covering two blocks, 12 alone), two thin strips of their own programs inside two blocks, three K = 24 seed
fits (2 % label noise each, with model matrices), a K = 26 program model (`fine`) and its results.

  - one Tissue section: sections "auto" == "none", output for output; the kit cuts; both strips are small program
    domains; a second run skips every stage; a copied run with the home stage removed rebuilds only home
  - two offset copies 600 um apart (the copy carries a per-gene batch effect): detection finds two Tissue sections and
    the run stops (exit 3) until they are accepted; then each tissue is one class and one peel region across both
    sections, the same coarse domains and fine units in both, and the section ids agree from sections.npz through the
    census; an existing kit without nn_sections warns
  - keys: every setting stales the stage that reads it and the stages after; a Parameter-file value stales the stages
    that read its module (a source-only edit stales nothing); a moved Runbook keeps its keys; an input edited in place
    (same size) stales its readers; seed models are read by the tree only
  - --draw: the draws run apart and the draw of record waits for both; --only refuses without its upstream stage; an
    unfinished draw from another config refuses (exit 3) and --remove-stale clears it; an existing kit replays the peel
  - a lattice the hex rows do not have stops before the kit; NO-CLEAN-CUT is a completed result; floor descent: a
    descended kit stops (exit 3) until --proceed-descended, then the peel takes the kit's floor; a kit built under the
    other floor rule refuses
  - resume integrity: DAMAGED outputs refuse (exit 3) and --remove-stale rebuilds; an upstream rebuilt with other
    outputs stales its consumers; a stale draw is never compared with a current one
  - locks: a second run waits for a building stage and then skips it
  - the tree route: clean cuts below min_classes stop with exit 3 and the lambdas as choices; a chosen lambda runs on
    through home
  - init on a toy Catalog (patched loaders): prep + config with paths relative to the config, the `fit lda` runs still
    needed, and the CLI's exit-3 payloads

The gate values are carto-ops' pup_xenium5k profile values the stage tests use (test data only, never a package default).
"""
import gzip
import json
import os
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import tools
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tissue import peel as PEEL
from cartoagent.tissue import pipeline as TD

# The synthetic Sample and its builders live in tests/helpers/tissue.py (shared with other test modules).
from helpers.tissue import (BS, F, FINE, FS, FT, K, KF, NB, OFF, PITCH, QUIET, param_values,  # noqa: F401,E402
                            run, section_design, write_cfg, write_params, write_slide)


def status(cfg_path, overrides=None):
    return TD.status(TD.load_config(cfg_path, overrides))


def content(path):
    """Comparable content of an output: npz -> arrays, gz -> text, provenance JSON -> nothing, else bytes."""
    if path.endswith(".npz"):
        z = np.load(path)
        return {k: z[k].tolist() for k in z.files}
    if path.endswith(".gz"):
        return gzip.open(path, "rt").read()
    return open(path, "rb").read()


def outputs(root):
    out = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f in ("STAGE.json", "RUN.json", "summary.json", "census.json") or f.endswith((".lock", ".provenance.json")):
                continue
            out[os.path.relpath(os.path.join(dp, f), root)] = os.path.join(dp, f)
    return out


def same_partition(a, b):
    """a and b label the same rows the same way up to a renaming (-1 = no label, kept as is)."""
    if not np.array_equal(a < 0, b < 0):
        return False
    pairs = set(zip(a[a >= 0].tolist(), b[b >= 0].tolist()))
    return len(pairs) == len({p[0] for p in pairs}) == len({p[1] for p in pairs})


def refused(fn, kind=UserFixableError):
    with pytest.raises(kind) as e:
        fn()
    return e.value


@pytest.fixture(autouse=True)
def _restore_logging():
    """`run_json` points the root logger at pytest's capture stream; put the handlers back after each test."""
    import logging
    root = logging.getLogger()
    keep = (list(root.handlers), root.level)
    yield
    root.handlers[:] = keep[0]
    root.setLevel(keep[1])


@pytest.fixture(scope="module")
def one(tmp_path_factory):
    """One section, run twice (sections auto and none) through home."""
    d = tmp_path_factory.mktemp("one")
    cfg, _, fit = write_slide(d, 1)
    pa = write_cfg(d, dict(cfg, out="out_auto"), "auto.json")
    pn = write_cfg(d, dict(cfg, out="out_none", sections="none"), "none.json")
    ra = run(pa, fit)
    rn = run(pn, fit)
    return dict(d=str(d), cfg=cfg, fit=fit, pa=pa, pn=pn, ra=ra, rn=rn)


@pytest.fixture(scope="module")
def two(tmp_path_factory):
    """Two offset copies: the sections gate, then (accepted) a full run."""
    d = tmp_path_factory.mktemp("two")
    cfg, cp, fit = write_slide(d, 2)
    p = os.path.join(str(d), "config.json")
    e = refused(lambda: run(p, fit), AmbiguousError)
    r = run(p, fit, accept_sections=True)
    return dict(d=str(d), cfg=cfg, cp=cp, fit=fit, p=p, gate=e, r=r)


# ================================================================ one section

def test_one_section_auto_equals_none(one):
    assert one["ra"]["outcome"] == "complete" and one["rn"]["outcome"] == "complete", (one["ra"], one["rn"])
    oa, on = outputs(f"{one['d']}/out_auto"), outputs(f"{one['d']}/out_none")
    oa.pop("sections/review.png", None)                  # detection only: "none" has no review figure
    assert set(oa) == set(on), set(oa) ^ set(on)
    for k in on:
        a_, n_ = content(oa[k]), content(on[k])
        if k == "coarse/coarse_inputs.npz":              # the one representational difference: ids (all 0) vs none
            assert set(a_.pop("sec")) == {0} and "sec" not in n_
            for key in ("kit", "peel"):                   # paths under each run's own out directory
                assert a_.pop(key) != n_.pop(key)
        if k == "sections/sections.npz" or k.endswith(".json"):
            continue
        assert a_ == n_, f"one section: {k} differs between sections auto and none"
    kit = TD.read_marker(f"{one['d']}/out_auto/kit")["info"]
    assert kit["cut"] is not None and kit["n_domains"] == NB * NB and kit["n_sections"] == 1, kit
    assert TD.read_marker(f"{one['d']}/out_auto/sections")["info"]["n_sections"] == 1
    st = json.load(open(f"{one['d']}/out_auto/home/STATUS.json"))
    assert st["n_sections"] == 1 and "large" in st["home_kept"], st
    units = [line.split("\t") for line in open(f"{one['d']}/out_auto/thin/thin_units.tsv")][1:]
    assert {"24", "25"} <= {u[1] for u in units}, "both strips are small program domains"
    for f in ("region_composition.tsv", "large_domains.tsv.gz", "home_verdicts.tsv", "pair_verdicts.tsv"):
        assert os.path.exists(f"{one['d']}/out_auto/home/{f}"), f
    assert set(status(one["pa"]).values()) == {"done", "not used (regions peel)"}
    run_json = json.load(open(f"{one['d']}/out_auto/RUN.json"))
    assert run_json["kit"]["cut"] == kit["cut"] and run_json["home"]["n_sections"] == 1


def test_resume_skips_and_a_setting_stales_its_stage(one, tmp_path):
    msgs = []
    r = TD.run(TD.load_config(one["pa"]), fit=one["fit"], log=msgs.append)
    stages = TD.route_stages(TD.load_config(one["pa"]))
    assert sum("skipped" in m for m in msgs) == len(stages) and r["outcome"] == "complete", msgs
    # a copy of the run with the home stage removed: every other stage is reused, home is rebuilt
    d = one["d"]
    shutil.copytree(f"{d}/out_auto", f"{d}/out_copy")
    shutil.rmtree(f"{d}/out_copy/home")
    pc = write_cfg(d, dict(one["cfg"], out="out_copy"), "copy.json")
    msgs = []
    TD.run(TD.load_config(pc), fit=one["fit"], log=msgs.append)
    assert sum("skipped" in m for m in msgs) == len(stages) - 1, msgs
    a = pd.read_csv(f"{d}/out_auto/home/pair_verdicts.tsv", sep="\t")
    b = pd.read_csv(f"{d}/out_copy/home/pair_verdicts.tsv", sep="\t")
    pd.testing.assert_frame_equal(a, b)


# ================================================================ two sections

def test_two_sections_gate_and_run(two, one):
    e = two["gate"]
    assert isinstance(e, TD.SectionsReview) and e.exit_code == 3 and e.choices == TD.SECTIONS_CHOICES, e
    assert e.result["gate"] == "sections-review" and e.result["n_sections"] == 2, e.result
    out = f"{two['d']}/out"
    assert os.path.exists(f"{out}/sections/review.png") and json.load(open(f"{out}/{TD.ACCEPTED}"))["n_sections"] == 2
    assert two["r"]["outcome"] == "complete", two["r"]
    cp = two["cp"]
    n1 = int((cp == 0).sum())
    ncl = sum(1 for _ in open(f"{out}/kit/classes.tsv")) - 1
    ncl1 = sum(1 for _ in open(f"{one['d']}/out_auto/kit/classes.tsv")) - 1
    assert ncl == ncl1, "classes span both sections: the one-section class count"
    sec = np.load(f"{out}/sections/sections.npz")["section"]
    assert np.array_equal(sec, cp), "sections auto: one section per copy"
    km = TD.read_marker(f"{out}/kit")["info"]
    assert km["cut"] is not None and km["n_sections"] == 2 and "nn_sections\t2" in open(f"{out}/kit/kit_report.txt").read()
    # peel: both draws, the draw of record, the same regions per section
    pm = TD.read_marker(f"{out}/peel")["info"]
    assert pm["record_draw"] == "draw1", pm                    # identical draws (mocked fits): ties go to draw 1
    rows = {n: np.load(f"{out}/peel/draw{n}/peel_syn_rows.npz") for n in (1, 2)}
    assert np.array_equal(rows[1]["bed"], rows[2]["bed"])
    bed, intis = rows[1]["bed"].astype(int), rows[1]["intissue"]
    assert np.array_equal(intis[:n1], intis[n1:]) and np.array_equal(bed[:n1], bed[n1:]), \
        "one tissue, one region across sections"
    # coarse: section ids by position; the same coarse domains per section
    cz = np.load(f"{out}/coarse/coarse_inputs.npz")
    cxy, csec, cdom = cz["xy"], cz["sec"], cz["coarse_dom"]
    assert np.array_equal(csec, (cxy[:, 0] >= OFF - 300).astype(int))
    a, b = csec == 0, csec == 1
    assert np.allclose(cxy[b] - [OFF, 0], cxy[a]) and same_partition(cdom[a], cdom[b])
    # thin: two sections; the same fine units per section
    assert json.load(open(f"{out}/thin/summary.json"))["n_sections"] == 2
    units = {line.split("\t")[0]: line.split("\t")[1] for line in open(f"{out}/thin/thin_units.tsv").readlines()[1:]}
    per, by_unit = {0: set(), 1: set()}, {}
    for line in gzip.open(f"{out}/thin/thin_assignments.tsv.gz", "rt").readlines()[1:]:
        xs, ys, u = line.rstrip("\n").split("\t")[:3]
        xv = float(xs)
        s = int(xv >= OFF - 300)
        by_unit.setdefault(u, set()).add(s)
        per[s].add((units[u], round(xv - s * OFF, 2), ys))
    assert all(len(v) == 1 for v in by_unit.values()) and per[0] and per[0] == per[1]
    assert {"24", "25"} <= {p_ for p_, _, _ in per[0]}
    # home: the census used the Sample's section ids
    cz_ = np.load(f"{out}/home/census/census.npz")
    assert cz_["n_rows"].tolist() == np.bincount(sec).tolist()
    st = json.load(open(f"{out}/home/STATUS.json"))
    assert st["n_sections"] == 2 and "home_kept" in st
    hv = open(f"{out}/home/home_verdicts.tsv").read().splitlines()
    assert hv[0].split("\t")[:3] == ["ds", "factor", "bed"] and {"T24", "T25"} <= {r.split("\t")[2] for r in hv[1:]}
    pl = pd.read_csv(f"{out}/home/fragment_pools_labelled.tsv", sep="\t")
    assert len(pl) == len(pd.read_csv(f"{out}/thin/fragment_pools.tsv", sep="\t"))


def test_existing_kit_without_nn_sections_warns(two):
    d, out = two["d"], f"{two['d']}/out"
    shutil.copytree(f"{out}/kit", f"{d}/kit_a22")
    with open(f"{d}/kit_a22/kit_report.txt", "w") as fh:
        fh.write("".join(line for line in open(f"{out}/kit/kit_report.txt") if not line.startswith("nn_sections")))
    np.savetxt(f"{d}/sec_ids.txt", np.load(f"{out}/sections/sections.npz")["section"], fmt="%d")
    for kdir, ids, want in (("kit_a22", "sec_ids.txt", "the Sample holds 2 Tissue sections"),
                            ("kit_a22", "auto", "if the Sample holds several"), ("out/kit", "sec_ids.txt", None)):
        pk = write_cfg(d, dict(two["cfg"], out="out_k22", kit=kdir, sections=ids), "kit22.json")
        errs, warns, _, _ = TD.dry_run(pk, log=QUIET)
        hit = [w for w in warns if "nn_sections" in w]
        assert not errs and (bool(hit) and want in hit[0] if want else not hit), (kdir, ids, errs, warns)
    msgs = []
    pk = write_cfg(d, dict(two["cfg"], out="out_k22", kit="kit_a22", sections="sec_ids.txt"), "kit22.json")
    TD.run(TD.load_config(pk), fit=two["fit"], log=msgs.append, until="kit")
    assert any(m.startswith("WARNING kit: the Sample holds 2 Tissue sections") for m in msgs), msgs
    assert TD.sections_review(TD.load_config(pk)) == "not needed", "a file naming every row needs no review"


def test_every_setting_stales_its_stage(two, tmp_path):
    d, cfg, p = two["d"], two["cfg"], two["p"]
    stages = list(TD.route_stages(TD.load_config(p)))
    assert all(v == "done" for k, v in status(p).items() if not k.startswith("tree")), status(p)
    first_stale = {("thin", "n_null"): "thin", ("thin", "enrichment_remainder"): "thin", ("home", "chunk"): "home",
                   ("home", "rho_check"): "home", ("home", "large_domains"): "home", ("sections_gap_um", None): "sections",
                   ("sections_min_mm2", None): "sections", ("k", None): "kit", ("floor_area_um2", None): "peel",
                   ("floor_descent", None): "kit", ("kit_nn_run_wide", None): "kit"}
    vals = {"n_null": 3, "enrichment_remainder": True, "chunk": 1000, "rho_check": False, "large_domains": False,
            "sections_gap_um": 50.0, "sections_min_mm2": 0.5, "k": 23, "floor_area_um2": 5e4, "floor_descent": False,
            "kit_nn_run_wide": True}
    for (k, sub), stage in first_stale.items():
        c2 = dict(cfg, **{k: dict(cfg.get(k, {}), **{sub: vals[sub]})}) if sub else dict(cfg, **{k: vals[k]})
        st_ = status(write_cfg(d, c2, "toggle.json"))
        i = stages.index(stage)
        assert all(st_[s] == "done" for s in stages[:i]), (k, sub, st_)
        assert all(st_[s] == "stale" for s in stages[i:]), (k, sub, st_)
    # the ruling flags are in no key
    for flag in ("descended_kit_proceed",):
        assert set(status(write_cfg(d, dict(cfg, **{flag: True}), "flag.json")).values()) == set(status(p).values())
    # a run on a changed config refuses (exit 3) with the remove / keep choices
    p2 = write_cfg(d, dict(cfg, thin={"n_null": 3}), "changed.json")
    e = refused(lambda: run(p2, two["fit"]), TD.StageRefused)
    assert "different config" in str(e) and e.choices == TD.STALE_CHOICES and e.result["stage"] == "thin", e


def test_parameter_values_stale_their_readers(two, tmp_path):
    d, cfg = two["d"], two["cfg"]
    stages = list(TD.route_stages(TD.load_config(two["p"])))
    k0 = {s: TD.stage_key(TD.load_config(two["p"]), s) for s in stages}
    for module, key, value, first in (("thin_tier", "c1_abs", 0.2, "coarse"), ("kit", "gap_ratio", 7.5, "kit"),
                                      ("home_check", "rho_min", 0.95, "home"), ("peel", "bar", 0.8, "peel")):
        vals = param_values()
        vals[module][key] = value
        write_params(f"{d}/p_{module}.json", vals)
        c = TD.load_config(write_cfg(d, dict(cfg, params=[f"p_{module}.json"]), "pk.json"))
        moved = [s for s in stages if TD.stage_key(c, s) != k0[s]]
        assert moved == stages[stages.index(first):], (module, key, moved)
    write_params(f"{d}/p_src.json", source="reworded source only")
    c = TD.load_config(write_cfg(d, dict(cfg, params=["p_src.json"]), "pk.json"))
    assert {s: TD.stage_key(c, s) for s in stages} == k0, "a source-only edit staled a stage"


def test_moved_runbook_and_inputs(two, tmp_path):
    d2 = f"{tmp_path}/moved"
    shutil.copytree(two["d"], d2)
    assert set(status(f"{d2}/config.json").values()) == {"done", "not used (regions peel)"}, \
        "relative paths: the moved Runbook keeps its keys"
    st_tree = status(f"{d2}/config.json", {"regions": "tree"})
    assert st_tree["tree"] == "pending" and st_tree["peel"] == "not used (regions tree)" and st_tree["coarse"] == "stale"
    with open(f"{d2}/prep/k24_s2.model.tsv", "a") as fh:     # seed models: read by the tree only
        fh.write("\n")
    assert set(status(f"{d2}/config.json").values()) == {"done", "not used (regions peel)"}
    with open(f"{d2}/prep/{FINE}.model.tsv", "a") as fh:
        fh.write("\n")
    st_m = status(f"{d2}/config.json")
    assert st_m["peel"] == "done" and st_m["coarse"] == st_m["thin"] == st_m["home"] == "stale", st_m


# ================================================================ draws, config, kit floor

@pytest.fixture(scope="module")
def draws(tmp_path_factory):
    d = tmp_path_factory.mktemp("draws")
    cfg, _, fit = write_slide(d, 1, seed=5)
    return dict(d=str(d), cfg=cfg, fit=fit, p=os.path.join(str(d), "config.json"))


def test_draws_run_apart(draws):
    d, p, fit = draws["d"], draws["p"], draws["fit"]
    c = TD.load_config(p)
    r = run(p, fit, until="peel", draw=2)
    assert r["outcome"].startswith("waiting for draw 1"), r["outcome"]
    assert TD.read_marker(f"{c['out']}/peel/draw2") is not None and TD.read_marker(f"{c['out']}/peel") is None
    e = refused(lambda: run(p, fit, only="coarse"))
    assert "has not run" in str(e) and e.exit_code == 4
    st = TD.status(c)
    assert st["peel.draw2"] == "done" and st["peel.draw1"] == "pending" and st["peel"] == "pending", st
    assert TD.read_marker(f"{c['out']}/peel/draw2")["info"]["fit_seeds"] == [4, 5, 6]
    # an unfinished draw directory left by another config is refused (exit 3), not resumed; --remove-stale clears it
    os.makedirs(f"{c['out']}/peel/draw1/r1", exist_ok=True)
    json.dump({"key": "0000000000000000"}, open(f"{c['out']}/peel/draw1/.BUILDING.json", "w"))
    assert TD.status(c)["peel.draw1"] == "stale"
    e = refused(lambda: run(p, fit, until="peel", draw=1), TD.StageRefused)
    assert "UNFINISHED" in str(e) and e.exit_code == 3
    r = run(p, fit, until="peel", draw=1, remove=True)
    assert f"{c['out']}/peel/draw1" in r["removed"] and r["outcome"] == "stopped after peel", r
    assert TD.read_marker(f"{c['out']}/peel")["info"]["record_draw"] == "draw1"
    assert not os.path.exists(f"{c['out']}/peel/draw1/.BUILDING.json")
    # --draw with the tree route, or with a stage before the peel, is refused
    refused(lambda: run(p, fit, overrides={"regions": "tree"}, draw=1))
    refused(lambda: run(p, fit, until="kit", draw=1))


def test_existing_kit_replays_the_peel(draws):
    d, cfg, fit = draws["d"], draws["cfg"], draws["fit"]
    run(draws["p"], fit, until="peel")
    pk = write_cfg(d, dict(cfg, out="out_kit", kit="out/kit"), "kit.json")
    errs, warns, _, _ = TD.dry_run(pk, log=QUIET)
    assert not errs and any("used as is" in w for w in warns), (errs, warns)
    run(pk, fit, until="peel", draw=1)
    assert TD.read_marker(f"{d}/out_kit/kit")["info"]["source"] == "out/kit"
    assert open(f"{d}/out_kit/kit/seeds.tsv").read() == open(f"{d}/out/kit/seeds.tsv").read()
    k0 = TD.stage_key(TD.load_config(pk), "kit")
    za, zb = np.load(f"{d}/out/peel/draw1/peel_syn_rows.npz"), np.load(f"{d}/out_kit/peel/draw1/peel_syn_rows.npz")
    assert all(np.array_equal(za[k], zb[k]) for k in za.files), "the copied kit gives the same peel"
    keep = open(f"{d}/out/kit/seeds.tsv").read()
    with open(f"{d}/out/kit/seeds.tsv", "a") as fh:            # an edited seed record stales the copied kit
        fh.write("other\t/x\t1\t0\n")
    assert TD.stage_key(TD.load_config(pk), "kit") != k0
    open(f"{d}/out/kit/seeds.tsv", "w").write(keep)


def test_lattice_and_no_clean_cut(draws):
    d, cfg, fit = draws["d"], draws["cfg"], draws["fit"]
    p9 = write_cfg(d, dict(cfg, out="out9", lattice_um=9.0), "l9.json")
    errs, _, _, _ = TD.dry_run(p9, log=QUIET)
    assert any("measured pitch" in e for e in errs), errs
    for kw in (dict(only="sections"), dict(until="kit")):
        assert "measured pitch" in str(refused(lambda: run(p9, fit, **kw)))
    assert "'sections' has not run" in str(refused(lambda: run(p9, fit, only="kit")))
    # NO-CLEAN-CUT: the same rows read as a 12 um lattice (floor 450 > every 324-hexagon block), single floor: a
    # completed result, not an error
    p12 = write_cfg(d, dict(cfg, out="out12", lattice_um=12.0, units_per_um=1.5, floor_descent=False), "l12.json")
    r = run(p12, fit)
    assert r["outcome"] == "NO-CLEAN-CUT" and "peel" not in r["stages"], r
    st = status(p12)
    assert st["kit"] == "done" and st["peel"] == "pending" and TD.read_marker(f"{d}/out12/kit")["info"]["cut"] is None
    assert "floor_rung" not in open(f"{d}/out12/kit/kit_report.txt").read()
    assert run(p12, fit, only="peel")["outcome"] == "NO-CLEAN-CUT"
    # the floor rule is part of the kit's key; an existing kit built under the other rule is refused
    p12d = write_cfg(d, dict(cfg, out="out12", lattice_um=12.0, units_per_um=1.5), "l12d.json")
    assert status(p12d)["kit"] == "stale"
    pkk = write_cfg(d, dict(cfg, out="out12k", lattice_um=12.0, units_per_um=1.5, kit="out12/kit"), "l12k.json")
    e = refused(lambda: run(pkk, fit, until="kit"))
    assert "single-floor rule" in str(e) and "rebuild that kit" in str(e), e
    _, w12, _, _ = TD.dry_run(pkk, log=QUIET)
    assert any("single-floor rule" in w and "run refuses" in w for w in w12), w12


def test_descended_kit_gate(draws, monkeypatch):
    d, cfg, fit = draws["d"], draws["cfg"], draws["fit"]
    p12e = write_cfg(d, dict(cfg, out="out12e", lattice_um=12.0, units_per_um=1.5), "l12e.json")
    e = refused(lambda: run(p12e, fit), TD.DescendedKit)
    assert "descended to rung 1 (225 hexagons)" in str(e) and "class_sections.tsv" in str(e), e
    assert e.choices == TD.DESCENDED_CHOICES and e.result["floor_rung"] == 1 and e.exit_code == 3
    ki = TD.read_marker(f"{d}/out12e/kit")["info"]
    assert ki["floor_rung"] == 1 and ki["floor"] == 225 and ki["cut"] is not None, ki
    assert os.path.exists(f"{d}/out12e/kit/class_sections.tsv") and os.path.exists(f"{d}/out12e/kit/class_seed_ari.tsv")
    assert status(p12e)["kit"] == "done" and status(p12e)["peel.draw1"] == "pending"
    # the user rules to proceed: the peel runs at the KIT's integer floor (9 um at 2 units/um: rung 2, 200 hexagons)
    p9 = write_cfg(d, dict(cfg, out="out9d", lattice_um=9.0, units_per_um=2.0), "l9d.json")
    errs, w9, _, _ = TD.dry_run(write_cfg(d, dict(cfg, out="out9d", lattice_um=9.0, units_per_um=2.0,
                                                    descended_kit_proceed=True), "l9w.json"), log=QUIET)
    assert any("without a ruling" in w for w in w9), w9
    seen, orig = [], PEEL.run

    def spy(*a, **kw):
        seen.append(kw.get("floor_hex"))
        return orig(*a, **kw)
    monkeypatch.setattr(PEEL, "run", spy)
    run(p9, fit, overrides={"descended_kit_proceed": True}, until="peel", draw=1)
    k9 = TD.read_marker(f"{d}/out9d/kit")["info"]
    assert k9["floor_rung"] == 2 and k9["floor"] == 200 and seen == [200], (k9, seen)
    # a cached draw never carries the peel past a missing ruling
    e = refused(lambda: run(p9, fit, until="peel", draw=1), TD.DescendedKit)
    assert "descended to rung" in str(e)


def test_config_and_dry_run_errors(draws, run_json):
    d, cfg, p = draws["d"], draws["cfg"], draws["p"]
    for bad, msg in ((dict(cfg, bogus=1), "unknown keys"), (dict(cfg, floor_descent="yes"), "floor_descent is true / false"),
                     (dict(cfg, descended_kit_proceed=1), "descended_kit_proceed is true / false"),
                     ({k: v for k, v in cfg.items() if k != "fine"}, "missing required"),
                     (dict(cfg, seeds=cfg["seeds"][:1]), "at least two seed fits"),
                     (dict(cfg, noise={"knownnoise": "x.tsv"}), "noise: unknown"),
                     (dict(cfg, thin={"nnull": 3}), "thin: unknown"), (dict(cfg, regions="both"), "regions"),
                     (dict(cfg, params=["nosuch.json"]), "not found")):
        e = refused(lambda: TD.load_config(write_cfg(d, bad, "bad.json")), ValueError)
        assert msg in str(e) and isinstance(e, UserFixableError), (msg, e)
    assert TD.load_config(write_cfg(d, dict(cfg, seeds=cfg["seeds"][:1], regions="tree"), "one.json"))["seeds"]
    open(f"{d}/noise.tsv", "w").write("fac\n1\n")
    errs, _, _, _ = TD.dry_run(write_cfg(d, dict(cfg, seeds=[f"prep/{FINE}.results.tsv"] * 3,
                                                 noise={"known_noise": "noise.tsv"}, sections="nosuch.txt"), "bad.json"),
                               log=QUIET)
    assert any("not a K = 24" in e for e in errs) and any("noise.known_noise" in e for e in errs) \
        and any("sections: missing" in e for e in errs), errs
    lines = open(f"{d}/prep/{FINE}.results.tsv").read().split("\n", 1)   # program ids that are not 0..K-1
    open(f"{d}/prep/ids.results.tsv", "w").write("#random_key\tx\ty\t" + "\t".join(str(i + 1) for i in range(KF))
                                                 + "\n" + lines[1])
    shutil.copy(f"{d}/prep/{FINE}.model.tsv", f"{d}/prep/ids.model.tsv")
    errs, _, _, _ = TD.dry_run(write_cfg(d, dict(cfg, fine="ids"), "bad.json"), log=QUIET)
    assert any("0..K-1" in e for e in errs), errs
    # a Parameter file without a module's values: every missing value is an error line (the run would exit 4)
    vals = param_values()
    del vals["home_check"]["v1_alpha"]
    vals["kit"].pop("gap_ratio")
    write_params(f"{d}/partial.json", vals)
    errs, _, _, _ = TD.dry_run(write_cfg(d, dict(cfg, params=["partial.json"]), "bad.json"), log=QUIET)
    assert any("kit.gap_ratio" in e for e in errs) and any("home_check.v1_alpha" in e for e in errs), errs
    code, js = run_json("tissue-domains", "dry-run", write_cfg(d, dict(cfg, params=["partial.json"]), "bad.json"))
    assert code == 4 and js["result"]["errors"], js
    code, js = run_json("tissue-domains", "dry-run", p)
    assert code == 0 and js["result"]["ok"] and js["result"]["status"]["kit"] in ("done", "pending"), js
    _, wf, _, _ = TD.dry_run(write_cfg(d, dict(cfg, floor_descent=False), "nofd.json"), log=QUIET)
    assert any("single-floor rule" in w for w in wf), wf
    run(p, draws["fit"], until="sections")
    _, _, _, notes = TD.dry_run(p, log=QUIET)
    assert any(n.startswith("kit floor: rung 0 = 200 hexagons") and "smallest section (11664 hexagons)" in n
               and "descends to AREA_FLOOR/2, /4 (100, 50 hexagons)" in n for n in notes), notes


# ================================================================ resume integrity, locks

def test_resume_integrity(one, tmp_path):
    d = f"{tmp_path}/integ"
    cfg, _, fit = write_slide(d, 1)                             # the inputs of the one-section run, byte for byte
    shutil.copytree(f"{one['d']}/out_auto", f"{d}/out")
    p = f"{d}/config.json"
    done = {"done", "not used (regions peel)"}
    assert set(status(p).values()) == done, status(p)
    m = TD.read_marker(f"{d}/out/thin")
    assert m["build"] == TD.manifest_build_id(m["manifest"]) and "thin_units.tsv" in m["manifest"]
    # a same-size edit of an input stales the stages that read it
    raw = open(f"{d}/prep/{FINE}.model.tsv", "rb").read()
    i = raw.index(b"\n") + 1 + raw[raw.index(b"\n") + 1:].index(b".") + 1
    edited = raw[:i] + (b"1" if raw[i:i + 1] != b"1" else b"2") + raw[i + 1:]
    assert len(edited) == len(raw)
    open(f"{d}/prep/{FINE}.model.tsv", "wb").write(edited)
    st = status(p)
    assert st["peel"] == "done" and st["coarse"] == st["thin"] == st["home"] == "stale", st
    open(f"{d}/prep/{FINE}.model.tsv", "wb").write(raw)
    assert set(status(p).values()) == done
    # a truncated output: DAMAGED, the run refuses (exit 3); the same bytes with a new mtime are done again
    pv = f"{d}/out/home/pair_verdicts.tsv"
    keep = open(pv, "rb").read()
    open(pv, "wb").write(keep[: len(keep) // 2])
    assert status(p)["home"] == "damaged"
    e = refused(lambda: run(p, fit), TD.StageRefused)
    assert "DAMAGED" in str(e) and "pair_verdicts.tsv" in str(e) and e.result["state"] == "damaged", e
    _, warns, _, _ = TD.dry_run(p, log=QUIET)
    assert any("home is DAMAGED" in w for w in warns), warns
    open(pv, "wb").write(keep)
    os.utime(pv, ns=(1, 1))
    assert status(p)["home"] == "done"
    os.remove(f"{d}/out/thin/thin_units.tsv")
    e = refused(lambda: run(p, fit, only="home"), TD.StageRefused)
    assert "'thin' is DAMAGED" in str(e) and "thin_units.tsv missing" in str(e), e
    # --remove-stale (the user's word): the damaged thin stage and home are rebuilt, the rest is reused
    msgs = []
    r = TD.run(TD.load_config(p), fit=fit, log=msgs.append, remove=True)
    assert r["outcome"] == "complete" and {f"{d}/out/thin", f"{d}/out/home"} <= set(r["removed"]), r["removed"]
    assert sum("skipped" in m_ for m_ in msgs) == 4 and set(status(p).values()) == done, msgs
    # a stage rebuilt under the same config with other outputs: its consumers are stale through its build id
    tbody = TD.BODIES["thin"]

    def thin_rebuilt(cfg_, out, log):
        info = tbody(cfg_, out, log)
        open(os.path.join(out, "thin_units.tsv"), "a").write("# rebuilt\n")
        return info
    shutil.rmtree(f"{d}/out/thin")
    TD.BODIES["thin"] = thin_rebuilt
    try:
        run(p, fit, until="thin")
    finally:
        TD.BODIES["thin"] = tbody
    st = status(p)
    assert st["coarse"] == st["thin"] == "done" and st["home"] == "stale", st
    e = refused(lambda: run(p, fit), TD.StageRefused)
    assert "home" in str(e) and "upstream build" in str(e), e
    # the peel rebuilt with other outputs: coarse, thin and home are stale
    body = TD.BODIES_PEEL["draw"]

    def rebuilt(cfg_, out, log, fit_, n):
        info = body(cfg_, out, log, fit_, n)
        open(os.path.join(out, "peel_syn_rounds.tsv"), "a").write("# rebuilt\n")
        return info
    shutil.rmtree(f"{d}/out/peel")
    TD.BODIES_PEEL["draw"] = rebuilt
    try:
        run(p, fit, until="peel")
    finally:
        TD.BODIES_PEEL["draw"] = body
    st = status(p)
    assert st["peel"] == "done" and st["coarse"] == st["thin"] == st["home"] == "stale", st
    e = refused(lambda: run(p, fit), TD.StageRefused)
    assert "coarse" in str(e) and "upstream build" in str(e), e
    # draw 1 built under one config, the floor then changed and draw 2 run: draw 1 is stale, no draw of record
    po = write_cfg(d, dict(cfg, out="out_d"), "d_a.json")
    run(po, fit, until="peel", draw=1)
    pb = write_cfg(d, dict(cfg, out="out_d", floor_area_um2=5e4), "d_b.json")
    e = refused(lambda: run(pb, fit, until="peel", draw=2), TD.StageRefused)
    assert "draw1" in str(e) and "STALE" in str(e), e
    assert TD.read_marker(f"{d}/out_d/peel") is None
    st = status(pb)
    assert st["peel.draw1"] == "stale" and st["peel.draw2"] == "done" and st["peel"] == "pending", st
    assert "has not run" in str(refused(lambda: run(pb, fit, only="coarse")))
    r = run(pb, fit, until="peel", remove=True)
    assert r["removed"][0].endswith("draw1") and TD.read_marker(f"{d}/out_d/peel")["info"]["record_draw"]


def test_lock_waits_then_skips(one):
    c = TD.load_config(one["pa"])
    msgs, err = [], []

    def go():
        try:
            TD.run(c, fit=one["fit"], log=msgs.append)
        except Exception as e:                    # noqa: BLE001 - reported below
            err.append(e)
    with TD._lock(os.path.join(c["out"], ".home.lock")):
        t = threading.Thread(target=go)
        t.start()
        time.sleep(1.0)
        assert t.is_alive() and not any(m.startswith("home") for m in msgs), msgs
    t.join(60)
    assert not t.is_alive() and not err, err
    assert any(m.startswith("home: done") and "skipped" in m for m in msgs), msgs


# ================================================================ the tree route

def test_tree_route(two, monkeypatch):
    """The tree route in place of the peel. On the synthetic Sample the tree finds no clean cut at any lambda (its
    regions' consensus profiles are one-hot): a completed result. The lambda question (exit 3) and a chosen lambda
    through home are checked with run_tree replaced by stand-ins that write its output contract (tissue.tree has its
    own tests)."""
    from cartoagent.tissue import tree as TR
    d = two["d"]
    pt = write_cfg(d, dict(two["cfg"], out="out_tree", regions="tree", tree={"min_classes": 40}), "tree.json")
    r = run(pt, two["fit"], accept_sections=True)
    assert r["outcome"] == "NO-CLEAN-CUT" and "coarse" not in r["stages"], r
    assert TD.read_marker(f"{d}/out_tree/tree")["info"]["outcome"] == "NO-CLEAN-CUT"
    st = status(pt)
    assert st["tree"] == "done" and st["coarse"] == "pending" and st["peel"] == "not used (regions tree)" \
        and "peel.draw1" not in st, st
    assert run(pt, two["fit"], only="coarse")["outcome"] == "NO-CLEAN-CUT"
    assert not os.path.exists(f"{d}/out_tree/coarse"), "no coarse build is started on a NO-CLEAN-CUT tree"

    def asks(prep, kit_dir, P, out=None, **kw):              # clean cuts below min_classes: the user picks a lambda
        os.makedirs(out, exist_ok=True)
        open(f"{out}/lambda_path.tsv", "w").write("lam\tclasses\n100\t12\n1000\t5\n")
        raise TR.LambdaChoice("no lambda gives a clean cut with >= 40 classes",
                              choices=["--lam 100 (12 classes)", "--lam 1000 (5 classes)"])

    def chosen(prep, kit_dir, P, out=None, lam="auto", **kw):  # the peel's regions of record as the chosen lambda
        os.makedirs(out, exist_ok=True)
        rec = f"{two['d']}/out/peel/draw1/peel_syn"
        shutil.copy(f"{rec}_rows.npz", f"{out}/tree_{int(lam)}_rows.npz")
        shutil.copy(f"{rec}_beds.tsv", f"{out}/tree_{int(lam)}_beds.tsv")
        return dict(outcome="chosen", lam=lam, tag=str(int(lam)), classes=5, cut=0.9,
                    rows=f"{out}/tree_{int(lam)}_rows.npz", beds=f"{out}/tree_{int(lam)}_beds.tsv")
    monkeypatch.setattr(TR, "run_tree", asks)
    with pytest.raises(AmbiguousError) as e:
        run(pt, two["fit"], overrides={"lam": "auto", "min_classes": 41}, remove=True)   # the old tree is stale
    assert e.value.exit_code == 3 and e.value.choices == ["--lam 100 (12 classes)", "--lam 1000 (5 classes)"]
    assert not os.path.exists(f"{d}/out_tree/tree/.BUILDING.json"), "a question leaves no unfinished build"
    assert not os.path.exists(f"{d}/out_tree/tree/STAGE.json")
    monkeypatch.setattr(TR, "run_tree", chosen)
    r = run(pt, two["fit"], overrides={"lam": "100"})
    assert r["outcome"] == "complete", r
    assert TD.read_marker(f"{d}/out_tree/tree")["info"]["rows"] == "tree_100_rows.npz"
    st = status(pt, {"lam": "100"})
    assert st["home"] == "done" and st["tree"] == "done", st
    assert status(pt)["tree"] == "stale", "another lambda is another tree stage"
    hv = pd.read_csv(f"{d}/out_tree/home/home_verdicts.tsv", sep="\t")
    assert len(hv) and set(hv.ds) == {"syn"}


# ================================================================ init and the CLI

@pytest.fixture
def toy_prep(tmp_path, monkeypatch):
    """A toy Catalog with patched loaders (as tests/test_fit.py)."""
    import test_fit as TF
    from cartoagent import molecules as M
    from helpers.catalogs import make_single
    from helpers.frames import fake_hexes, patch_loaders
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    cat = make_single(tmp_path / "cat")
    hexes = fake_hexes(n=30, K=3, pitch=TF.PITCH, seed=1, origin=(20.0, 20.0))
    export = TF._write_export(tmp_path / "export" / "genes_all.tsv", TF._molecules(hexes))
    patch_loaders(monkeypatch, hexes=hexes)
    monkeypatch.setattr(M, "export_genes_all", lambda ds, region=None, bbox=None, refresh=False, decode_ids=None:
                        str(export)[:-4])
    return cat


def test_init_writes_prep_and_config(toy_prep, tmp_path, run_json):
    (tmp_path / "rb").mkdir()
    pf = write_params(tmp_path / "rb" / "params.json")
    out = tmp_path / "rb" / "results" / "tissue"
    code, js = run_json("tissue-domains", "init", str(toy_prep), "--model", "t12-f3", "-o", str(out))
    assert code == 2, js                                        # --params is required
    code, js = run_json("tissue-domains", "init", str(toy_prep), "--model", "t12-f3", "--params", pf, "-o", str(out),
                        "--k", "4")
    assert code == 0, js
    r = js["result"]
    assert r["fits_needed"] == [1, 2, 3] and "fit lda" in r["commands"][0] and "--seeds 1,2,3" in r["commands"][0]
    doc = json.load(open(out / "config.json"))
    assert doc["prep"] == "prep" and doc["fine"] == "t12-f3" and doc["k"] == 4 and doc["lattice_um"] == 12.0
    assert doc["seeds"] == [f"prep/k4_s{s}.results.tsv" for s in (1, 2, 3)]
    assert doc["params"] == ["../../params.json"] and doc["units_per_um"] == 1.0
    assert (out / "prep" / "hex.txt").exists() and (out / "prep" / "fit.prep.provenance.json").exists()
    from cartoagent.tissue import home as hc
    assert hc.theta_source(out / "prep", "t12-f3") == "catalog", "the home check knows the theta is the Catalog's"
    errs, _, cfg, _ = TD.dry_run(str(out / "config.json"), log=QUIET)
    assert cfg is not None and sum("fit lda" in e for e in errs) == 3, errs
    code, js = run_json("tissue-domains", "init", str(toy_prep), "--model", "t12-f3", "--params", pf, "-o", str(out))
    assert code == 4 and "--force" in js["message"], js


def test_cli_run_status_and_exit3_payloads(tmp_path, run_json, monkeypatch):
    d = tmp_path / "cli"
    cfg, _, fit = write_slide(d, 2)
    monkeypatch.setattr(PEEL, "make_punkst_fit", lambda *a, **k: fit)   # the residue fits: mocked, never punkst
    p = str(d / "config.json")
    code, js = run_json("tissue-domains", "run", p)
    assert code == 3 and js["choices"] == TD.SECTIONS_CHOICES and js["result"]["gate"] == "sections-review", js
    code, js = run_json("tissue-domains", "status", p)
    assert code == 0 and js["result"]["status"]["sections"] == "done" and js["result"]["sections_review"] == "needed"
    code, js = run_json("tissue-domains", "run", p, "--accept-sections", "--until", "coarse")
    assert code == 0 and js["result"]["outcome"] == "stopped after coarse", js
    assert js["result"]["status"]["coarse"] == "done" and js["result"]["provenance"]
    p2 = write_cfg(d, dict(cfg, floor_area_um2=5e4), "changed.json")
    code, js = run_json("tissue-domains", "run", p2)
    assert code == 3 and js["choices"] == TD.STALE_CHOICES and js["result"]["gate"] == "stale-stage", js
    code, js = run_json("tissue-domains", "status", p2)
    assert set(js["result"]["refused"]) == {"peel", "coarse", "peel.draw1", "peel.draw2"}, js
    d1 = tmp_path / "cli1"
    cfg1, _, fit1 = write_slide(d1, 1)
    monkeypatch.setattr(PEEL, "make_punkst_fit", lambda *a, **k: fit1)
    p12 = write_cfg(d1, dict(cfg1, out="out12", lattice_um=12.0, units_per_um=1.5), "l12.json")
    code, js = run_json("tissue-domains", "run", p12)
    assert code == 3 and js["choices"] == TD.DESCENDED_CHOICES and js["result"]["gate"] == "descended-kit", js
    code, js = run_json("tissue-domains", "run", p12, "--proceed-descended", "--until", "peel")
    assert code == 0 and js["result"]["status"]["peel"] == "done", js
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "cartoagent")
    code, js = run_json("tissue-domains", "run", p)
    assert code == 4 and "command line only" in js["message"]
    assert tools.is_dry_run() is False
