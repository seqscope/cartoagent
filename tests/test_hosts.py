"""Whole-signal hosts, compartment means and gene hosts (cartoagent/hosts.py) and `cartoagent hosts`."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from helpers.catalogs import make_multi, make_single, write_model_tables
from helpers.frames import fake_hexes, patch_loaders

from cartoagent import hosts as H
from cartoagent.errors import UserFixableError


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


def _hex_table(rows):
    """load_hexes layout from [(p0, p1, p2), ..]."""
    P = np.array(rows, dtype=float)
    df = pd.DataFrame({"roi": "all", "x": np.arange(len(P), dtype=float), "y": 0.0,
                       "topK": P.argmax(1), "topP": P.max(1)})
    for k in range(P.shape[1]):
        df[k] = P[:, k]
    return df


# 60 hexagons led by 0 carrying k=2 at 0.2; 30 led by 1 without k; 10 led by k=2 itself (second: 1)
SYN = [(0.7, 0.1, 0.2)] * 60 + [(0.1, 0.9, 0.0)] * 30 + [(0.1, 0.3, 0.6)] * 10


# ---------------------------------------------------------------- library

def test_lead_excludes_k():
    P = np.array(SYN)
    lead = H.lead_excluding(P, 2)
    assert 2 not in set(lead)
    assert (lead[-10:] == 1).all()          # where k leads, the second Factor becomes the lead
    assert (lead[:60] == 0).all()


def test_signal_hosts_fraction_and_enrichment():
    s, t = H.signal_hosts(np.array(SYN), 2)
    mass = 60 * 0.2 + 10 * 0.6
    assert s["n_hex"] == 100
    assert s["mass"] == pytest.approx(mass)
    assert s["share"] == pytest.approx(mass / 100.0)
    assert 2 not in set(t["lead"])
    r0 = t.set_index("lead").loc[0]
    r1 = t.set_index("lead").loc[1]
    assert r0["fraction"] == pytest.approx(12 / mass)
    assert r0["hex_fraction"] == pytest.approx(0.6)
    assert r0["enrichment"] == pytest.approx((12 / mass) / 0.6)
    assert r1["fraction"] == pytest.approx(6 / mass)
    assert r1["hex_fraction"] == pytest.approx(0.4)
    assert t["fraction"].sum() == pytest.approx(1.0)
    assert list(t["rank"]) == [1, 2] and t.iloc[0]["lead"] == 0


def test_signal_hosts_k_on_one_lead_is_enriched():
    # k sits only on hexagons led by 1, which lead 10% of hexagons -> fraction 1, enrichment 10
    rows = [(0.9, 0.1, 0.0)] * 90 + [(0.1, 0.6, 0.3)] * 10
    _, t = H.signal_hosts(np.array(rows), 2)
    r = t.set_index("lead").loc[1]
    assert r["fraction"] == pytest.approx(1.0)
    assert r["enrichment"] == pytest.approx(10.0)


def test_signal_hosts_bad_factor():
    with pytest.raises(UserFixableError):
        H.signal_hosts(np.array(SYN), 3)


def test_compartments_first_group_wins_and_other():
    P = np.array(SYN)
    c = H.compartments(P, 2, [("g0", [0]), ("g01", [0, 1])], high=0.5).set_index("compartment")
    assert list(c.index) == ["g0", "g01", "other"]
    assert c.loc["g0", "n_hex"] == 60                  # lead 0 goes to the first group listing it
    assert c.loc["g01", "n_hex"] == 40                 # lead 1 (incl. the 10 hexagons k leads)
    assert c.loc["other", "n_hex"] == 0
    assert c.loc["g0", "mean_posterior"] == pytest.approx(0.2)
    assert c.loc["g01", "mean_posterior"] == pytest.approx(6 / 40)
    assert c.loc["g01", "n_hex_high"] == 10
    assert np.isnan(c.loc["g0", "enrichment_vs_other"])   # empty 'other'
    assert c["signal_share"].sum() == pytest.approx(1.0)
    c2 = H.compartments(P, 2, [("g0", [0])]).set_index("compartment")
    assert c2.loc["g0", "enrichment_vs_other"] == pytest.approx(0.2 / (6 / 40))


def test_parse_groups():
    assert H.parse_groups(["a=1,2", "b=0"], 3) == [("a", [1, 2]), ("b", [0])]
    for bad in (["a"], ["other=1"], ["a=1", "a=2"], ["a=7"], ["a=x"]):
        with pytest.raises(UserFixableError):
            H.parse_groups(bad, 3)


def test_gene_hosts_sum_to_gene_total():
    pb = pd.DataFrame({0: [10.0, 0.0, 5.0], 1: [30.0, 0.0, 5.0], 2: [60.0, 0.0, 0.0]},
                      index=pd.Index(["A", "B", "C"], name="gene"))
    t = H.gene_hosts(pb, ["A", "B", "C"])
    a = t[t["gene"] == "A"]
    assert a["count"].sum() == pytest.approx(100.0)
    assert (a["gene_count"] == 100.0).all()
    assert list(a["factor"]) == [2, 1, 0] and list(a["rank"]) == [1, 2, 3]
    assert a["per10k"].iloc[0] == pytest.approx(1e4 * 100 / 110)
    assert a["fraction"].sum() == pytest.approx(1.0)
    b = t[t["gene"] == "B"]
    assert len(b) == 1 and b["factor"].iloc[0] == -1    # no counts: one row, no host
    assert t[t["gene"] == "C"]["count"].sum() == pytest.approx(10.0)


# ---------------------------------------------------------------- command

@pytest.fixture
def toy(env):
    folder = make_single(env / "single")
    write_model_tables(folder, model_id="t12-f3", K=3)
    return folder


def test_hosts_command_factors_groups_genes(toy, env, monkeypatch, run_json):
    hx = _hex_table(SYN)
    calls = patch_loaders(monkeypatch, hexes=hx)
    out = env / "res" / "h"
    code, js = run_json("hosts", str(toy), "-l", "t12-f3", "-k", "2,0", "--group", "g0=0", "--genes",
                        "G000,g001,NOPE", "-o", str(out))
    assert code == 0, js
    assert calls["hexes"] and calls["hexes"][0]["model"] == "t12-f3"
    r = js["result"]
    assert r["model"] == "t12-f3" and r["factors"] == [2, 0]
    assert r["missing_genes"] == {r["samples"][0]: ["NOPE"]}
    hosts = pd.read_csv(f"{out}.hosts.tsv", sep="\t")
    h2 = hosts[hosts["factor"] == 2]
    assert 2 not in set(h2["lead"])
    assert h2["fraction"].sum() == pytest.approx(1.0)
    assert h2.iloc[0]["lead"] == 0 and h2.iloc[0]["rank"] == 1
    groups = pd.read_csv(f"{out}.hosts.groups.tsv", sep="\t")
    assert set(groups["compartment"]) == {"g0", "other"}
    gh = pd.read_csv(f"{out}.gene_hosts.tsv", sep="\t")
    pb = H.read_pseudobulk(toy / "t12-f3-pixel-pseudobulk.tsv.gz")
    for g in ("G000", "G001"):
        assert gh[gh["gene"] == g]["count"].sum() == pytest.approx(pb.loc[g].sum())
        assert gh[gh["gene"] == g]["gene_count"].iloc[0] == pytest.approx(pb.loc[g].sum())
    prov = json.loads((env / "res" / "h.hosts.provenance.json").read_text())
    assert "co-location" in prov["notes"]["reading"]
    assert prov["inputs"]["dataset"]["input_kind"] == "local-catalog" and calls["hexes"][0]["source"] == "auto"
    assert any(g["key"] == "high_posterior" for g in r["gates"])
    assert "not the same cell" in r["note"]


def test_hosts_records_the_hexagon_route(env, monkeypatch, run_json):
    """On a Run directory the hexagons may come from the fic Route: --source reaches load_hexes and the provenance
    names the Route and the Dataset record (review finding: it named the hexagon PMTiles)."""
    from helpers import run as RUN
    from cartoagent import runbook
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (env / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(env / "noindex"))
    run = RUN.copy_run(env)
    seen = []

    def hexes(ds, *a, **kw):
        seen.append(kw.get("source"))
        df = _hex_table([(0.7, 0.2, 0.1)] * 5)
        df.attrs.update(route="fic" if kw.get("source") != "pmtiles" else "pmtiles", source="x.results.tsv.gz")
        return df

    patch_loaders(monkeypatch, hexes=hexes)
    for src, route in (("auto", "fic"), ("pmtiles", "pmtiles")):
        out = env / "res" / src
        code, js = run_json("hosts", str(run), "-l", "t12-f3", "-k", "0", "--source", src, "-o", str(out))
        assert code == 0, js
        prov = json.loads(Path(f"{out}.hosts.provenance.json").read_text())
        assert prov["inputs"]["route"] == route and prov["inputs"]["dataset"]["input_kind"] == "local-run"
    assert seen == ["auto", "pmtiles"]
    (env / "rb" / "results").mkdir(parents=True)
    for src in ("auto", "pmtiles"):
        (env / "rb" / "results" / f"{src}.hosts.provenance.json").write_text(
            (env / "res" / f"{src}.hosts.provenance.json").read_text())
    assert runbook.fic_route_outputs(env / "rb") == ["results/auto.hosts.provenance.json"]


def test_hosts_needs_factors_or_genes(toy, env, run_json):
    code, js = run_json("hosts", str(toy), "-l", "t12-f3", "-o", str(env / "x"))
    assert code == 4
    code, js = run_json("hosts", str(toy), "-l", "t12-f3", "--group", "a=1", "--genes", "G000",
                        "-o", str(env / "x"))
    assert code == 4


def test_hosts_factor_out_of_range(toy, env, monkeypatch, run_json):
    patch_loaders(monkeypatch, hexes=fake_hexes(K=3))
    code, js = run_json("hosts", str(toy), "-l", "t12-f3", "-k", "5", "-o", str(env / "x"))
    assert code == 4 and "outside" in js["message"]


def test_hosts_gene_mode_every_sample(env, monkeypatch, run_json):
    folder = make_multi(env / "multi")
    for s in ("a", "b"):
        write_model_tables(folder / f"toy-multi-{s}", model_id="t12-f3", K=3, seed=1 if s == "a" else 2)
    out = env / "res" / "m"
    code, js = run_json("hosts", str(folder), "--sample", "all", "-l", "t12-f3", "--genes", "G003",
                        "-o", str(out))
    assert code == 0, js
    assert js["result"]["samples"] == ["a", "b"]
    gh = pd.read_csv(f"{out}.gene_hosts.tsv", sep="\t")
    assert set(gh["sample"]) == {"a", "b"}
    for s in ("a", "b"):
        pb = H.read_pseudobulk(folder / f"toy-multi-{s}" / "t12-f3-pixel-pseudobulk.tsv.gz")
        assert gh[gh["sample"] == s]["count"].sum() == pytest.approx(pb.loc["G003"].sum())
    # a Multi-sample dataset without --sample asks (exit 3)
    code, js = run_json("hosts", str(folder), "-l", "t12-f3", "--genes", "G003", "-o", str(out))
    assert code == 3


def test_hosts_dry_run_lists_commands_and_writes_nothing(toy, env, run_json):
    out = env / "res" / "dry"
    code, js = run_json("--dry-run", "hosts", str(toy), "-l", "t12-f3", "-k", "2", "--genes", "G000",
                        "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["dry_run"] and r["factors"] == [2]
    assert any(c.startswith("# read the hexagons of ") for c in r["commands"])   # read in Python, no program
    assert not (env / "res").exists()
