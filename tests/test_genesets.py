"""Gene-set over-representation (genestats.ora, stats.hypergeom_tail / bh) and `cartoagent genesets ora`."""

import json

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps

from cartoagent import genestats as G, stats
from cartoagent.errors import UserFixableError


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    return tmp_path


PANEL = [f"G{i:02d}" for i in range(40)]


def test_ora_matches_scipy_with_panel_background():
    selected = PANEL[:8]
    sets = {"hit": PANEL[:6] + ["OUT1", "OUT2"],           # two genes outside the panel: not counted
            "half": PANEL[4:14],
            "miss": PANEL[30:40],
            "tiny": PANEL[:3] + ["OUT3", "OUT4", "OUT5"]}  # 3 panel genes < min_size: not tested
    t = G.ora(selected, PANEL, sets, min_size=5).set_index("set")
    assert "tiny" not in t.index
    N, n = len(PANEL), len(selected)
    for name, K, k in (("hit", 6, 6), ("half", 10, 4), ("miss", 10, 0)):
        assert t.loc[name, "set_size"] == K and t.loc[name, "overlap"] == k
        assert t.loc[name, "background"] == N and t.loc[name, "selected"] == n
        assert t.loc[name, "p"] == pytest.approx(sps.hypergeom.sf(k - 1, N, K, n), rel=1e-12)
        assert t.loc[name, "expected"] == pytest.approx(K * n / N)
    assert t.loc["hit", "genes"] == ",".join(sorted(PANEL[:6]))
    assert list(t["q"]) == pytest.approx(list(stats.bh(t["p"].to_numpy())))


@pytest.mark.parametrize("N,K,n,k", [(20, 5, 4, 2), (100, 10, 10, 3), (500, 50, 30, 9), (12, 12, 5, 5)])
def test_hypergeom_tail_against_scipy(N, K, n, k):
    p, lp = stats.hypergeom_tail(k, N, K, n)
    assert p == pytest.approx(sps.hypergeom.sf(k - 1, N, K, n), rel=1e-10)
    assert lp == pytest.approx(-np.log10(p), rel=1e-10)


def test_select_top_and_threshold():
    s = pd.Series({"a": 3.0, "b": -4.0, "c": 0.5, "d": -0.1, "e": np.nan})
    assert G.select_top(s, "up", top=2) == ["a", "c"]
    assert G.select_top(s, "down", top=1) == ["b"]
    assert G.select_top(s, "up", threshold=1.0) == ["a"]
    assert G.select_top(s, "down", threshold=1.0) == ["b"]


def test_read_gene_sets_gmt_and_json(env):
    gmt = env / "s.gmt"
    gmt.write_text("SET_A\tdesc\tG01\tG02\n# comment\nSET_B\thttp://x\tG03\n")
    assert G.read_gene_sets(gmt) == {"SET_A": ["G01", "G02"], "SET_B": ["G03"]}
    js = env / "c.json"
    js.write_text(json.dumps({"_note": "x", "one": ["G1"], "two": {"genes": ["G2", "G3"]}}))
    assert G.read_gene_sets(js) == {"one": ["G1"], "two": ["G2", "G3"]}
    bad = env / "bad.gmt"
    bad.write_text("ONLY_NAME\n")
    with pytest.raises(UserFixableError):
        G.read_gene_sets(bad)
    with pytest.raises(UserFixableError):
        G.read_gene_sets(env / "missing.gmt")


def _stats_table(path):
    rng = np.random.default_rng(0)
    z = rng.normal(0, 1, len(PANEL))
    z[:8] = 6 + np.arange(8)            # the planted up genes
    z[30:36] = -6 - np.arange(6)        # the planted down genes
    pd.DataFrame({"gene": PANEL + ["CXCL1/2/3"], "z": list(z) + [9.0]}).to_csv(path, sep="\t", index=False)
    return path


def test_genesets_ora_command(env, run_json):
    st = _stats_table(env / "stats.tsv")
    gmt = env / "sets.gmt"
    gmt.write_text("UP_SET\td\t" + "\t".join(PANEL[:6] + ["NOT_ON_PANEL"]) + "\n"
                   "DOWN_SET\td\t" + "\t".join(PANEL[30:36]) + "\n"
                   "NULL_SET\td\t" + "\t".join(PANEL[14:24]) + "\n")
    cur = env / "curated.json"
    cur.write_text(json.dumps({"MIXED": PANEL[5:12]}))
    out = env / "res" / "o"
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--top", "8", "--sets", str(gmt),
                        "--sets", str(cur), "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["background_size"] == 40                  # the panel: the table's genes ('/' names dropped)
    assert r["selected"] == {"up": 8, "down": 8}
    t = pd.read_csv(f"{out}.ora.tsv", sep="\t")
    up = t[t["direction"] == "up"].set_index("set")
    assert up.loc["UP_SET", "set_size"] == 6 and up.loc["UP_SET", "overlap"] == 6
    assert up.loc["UP_SET", "p"] == pytest.approx(sps.hypergeom.sf(5, 40, 6, 8), rel=1e-5)   # TSV: 6 digits
    assert up.loc["MIXED", "collection"] == "curated"
    # BH over every set of the direction, across files
    assert list(up["q"]) == pytest.approx(list(stats.bh(up["p"].to_numpy())), rel=1e-4)
    down = t[t["direction"] == "down"].set_index("set")
    assert down.index[0] == "DOWN_SET"
    assert r["summary"]["up"][0]["set"] == "UP_SET"
    assert (env / "res" / "o.ora.provenance.json").exists()

    # background 'all' adds the set genes outside the panel
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--top", "8", "--sets", str(gmt),
                        "--background", "all", "--direction", "up", "-o", str(out))
    assert code == 0 and js["result"]["background_size"] == 41
    t = pd.read_csv(f"{out}.ora.tsv", sep="\t")
    assert set(t["direction"]) == {"up"}
    assert t.set_index("set").loc["UP_SET", "set_size"] == 7


def test_genesets_ora_errors(env, run_json):
    st = _stats_table(env / "stats.tsv")
    gmt = env / "sets.gmt"
    gmt.write_text("S\td\t" + "\t".join(PANEL[:6]) + "\n")
    code, js = run_json("genesets", "ora", str(st), "--score-col", "nope", "--top", "5", "--sets", str(gmt),
                        "-o", str(env / "o"))
    assert code == 4
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--sets", str(gmt), "-o", str(env / "o"))
    assert code == 2                                    # --top or --threshold is required
    # too few selected genes: the direction is skipped, not an error
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--threshold", "50", "--sets", str(gmt),
                        "-o", str(env / "o"))
    assert code == 0 and js["result"]["n_tested"] == 0
    assert any("not tested" in w for w in js["warnings"])
