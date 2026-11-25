"""`cartoagent coloc --contacts-table` and `cartoagent plot neighbours` (cartoagent/coloc.py `contacts_table`,
commands/_plot/neighbours.py).

Offline, on synthetic molecule tables made here, as tests/test_coloc.py makes them. `tissue` has twelve labels with
known neighbourhoods: 0, 1, 2 share clusters; 3, 4, 5 share other clusters; 6 (common) and 7 (rare) share a third
kind of cluster; 8 and 9 are kept apart; 10 is placed at random; 11 is the background.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX
from cartoagent.commands._plot import neighbours as NB
from test_coloc import LAYER, _read, fake, molecules, row  # noqa: F401  (fake is a fixture)
from test_dataset import env, store  # noqa: F401  (fixtures)

BANDS = ["7", "15", "30", "ring:7-15", "ring:15-30"]


def tissue(seed=0, width=1000, height=750, x0=0.0, y0=0.0):
    rng = np.random.default_rng(seed)
    xs, ys, ks = [], [], []

    def clusters(n, pick, size=60):
        for c in rng.uniform(0, 1, (n, 2)) * (width, height):
            p = c + rng.normal(0, 5, (size, 2))
            xs.append(p[:, 0])
            ys.append(p[:, 1])
            ks.append(pick(size))

    clusters(45, lambda m: rng.integers(0, 3, m))
    clusters(45, lambda m: rng.integers(3, 6, m))
    clusters(45, lambda m: np.where(rng.random(m) < 0.9, 6, 7))
    n = 3000                                                  # 8 left, 9 right of every 250 um column: never close
    col = rng.integers(0, width // 250, 2 * n) * 250.0
    off = rng.uniform(0, 80, 2 * n)
    xs += [col[:n] + off[:n], col[n:] + 170 + off[n:]]
    ys += [rng.uniform(0, height, n), rng.uniform(0, height, n)]
    ks += [np.full(n, 8), np.full(n, 9)]
    for lab, m in ((10, 3000), (11, 30000)):
        p = rng.uniform(0, 1, (m, 2)) * (width, height)
        xs.append(p[:, 0])
        ys.append(p[:, 1])
        ks.append(np.full(m, lab))
    x, y, k = np.concatenate(xs), np.concatenate(ys), np.concatenate(ks)
    ok = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    return molecules(x[ok] + x0, y[ok] + y0, k[ok], second=11, rng=rng)


def tables(df, roi="r", soft=True, labels=None, **kw):
    tok, labs, _ = CX.tokens_from_molecules(df, "L", labels, soft=soft)
    return CX.region_tables(tok, labs, roi=roi, soft=soft, contacts=True, n_boot=kw.pop("n_boot", 100), **kw)


@pytest.fixture(scope="module")
def soft():
    """(pairs, contacts) of one region, soft labels."""
    pr, _, _, ct = tables(tissue(0))
    return pr, ct


@pytest.fixture(scope="module")
def three(tmp_path_factory):
    """A contacts table of three regions (soft labels) with label names, written as `cartoagent coloc` writes it,
    and the hard table of the same regions: {soft, hard: path, table: the soft table}."""
    d = tmp_path_factory.mktemp("nb")
    names = {str(k): n for k, n in enumerate(
        ["Podocyte", "Mesangial", "Glomerular endothelium", "T cell", "B cell", "Plasma cell",
         "Proximal tubule", "Injured tubule", "Collecting duct", "Thick limb", "Fibroblast", "Interstitium"])}
    out = {}
    for mode in ("soft", "hard"):
        parts = [tables(tissue(10 + i), roi=f"roi_{c}", soft=mode == "soft")[3] for i, c in enumerate("abc")]
        ct = pd.concat(parts, ignore_index=True)
        ct.insert(3, "name_a", ct["a"].map(names))
        ct.insert(4, "name_b", ct["b"].map(names))
        ct["layer"], ct["sample"], ct["dataset"] = "L", "s", "toy"
        out[mode] = str(d / f"t.{mode}.contacts.tsv")
        ct.to_csv(out[mode], sep="\t", index=False, float_format="%.6g")
    out["table"] = NB.read_contacts([out["soft"]])
    return out


def cell(ct, a, b, band):
    r = ct[(ct["a"] == str(a)) & (ct["b"] == str(b)) & (ct["radius"] == str(band))]
    assert len(r) == 1, (a, b, band, len(r))
    return r.iloc[0]


# ---------------------------------------------------------------------------------------------- the contacts table

def test_columns_and_row_shares_sum_to_one(soft):
    _, ct = soft
    assert list(ct.columns) == CX.CONTACT_COLS
    assert set(ct["radius"]) == set(BANDS) and len(ct) == 12 * 12 * 5        # every ordered pair, a == b included
    tot = ct.groupby(["radius", "a"])["row_share"].sum()
    assert np.allclose(tot.to_numpy(), 1.0, atol=1e-9)
    assert np.allclose(ct["obs"] / ct["row_total"], ct["row_share"])
    hard = tables(tissue(0), soft=False)[3]
    assert np.allclose(hard.groupby(["radius", "a"])["row_share"].sum().to_numpy(), 1.0, atol=1e-9)
    assert set(hard["mode"]) == {"hard"} and set(ct["mode"]) == {"soft"}


def test_labels_left_out_of_the_tables_stay_in_the_shares():
    full = tables(tissue(0))[3]
    part = tables(tissue(0), report_min_share=0.01)[3]
    assert "7" not in set(part["a"]) and "7" in set(full["a"])              # the rare label is not reported
    a, b = cell(full, 6, 0, "15"), cell(part, 6, 0, "15")
    assert a["row_total"] == pytest.approx(b["row_total"]) and a["row_share"] == pytest.approx(b["row_share"])
    assert part[part["radius"] == "15"].groupby("a")["row_share"].sum().max() < 1.0


def test_contacts_agree_with_the_pairs_table(soft):
    """pairs.obs = (obs_ab + obs_ba) / 2, pairs.exp = (exp_ab + exp_ba) / 2, and fold, interval, windows and
    support are the pair's, the same both ways."""
    pr, ct = soft
    for p in pr.itertuples(index=False):
        ab, ba = cell(ct, p.a, p.b, p.radius), cell(ct, p.b, p.a, p.radius)
        assert (ab["obs"] + ba["obs"]) / 2 == pytest.approx(p.obs, rel=1e-9, abs=1e-9)
        assert (ab["exp"] + ba["exp"]) / 2 == pytest.approx(p.exp, rel=1e-9, abs=1e-9)
        for r in (ab, ba):
            for c in ("fold", "ci_lo", "ci_hi"):
                assert r[c] == pytest.approx(getattr(p, c), nan_ok=True)
            assert int(r["n_windows"]) == p.n_windows and int(r["supported"]) == p.supported
            assert int(r["ci_reliable"]) == p.ci_reliable
        if p.exp > 0:
            assert (ab["obs"] + ba["obs"]) / (ab["exp"] + ba["exp"]) == pytest.approx(p.fold)
        # the null of the full table is symmetric: each direction alone gives the same numbers
        assert ab["obs"] == pytest.approx(ba["obs"], rel=1e-6, abs=1e-6)
        assert ab["exp"] == pytest.approx(ba["exp"], rel=1e-6, abs=1e-6)
        assert ab["share_a"] == pytest.approx(p.share_a) and ab["share_b"] == pytest.approx(p.share_b)


def test_shared_clusters_are_red_both_ways_with_different_sizes(soft):
    _, ct = soft
    ab, ba = cell(ct, 6, 7, "15"), cell(ct, 7, 6, "15")
    assert ab["share_a"] > 5 * ba["share_a"]                                 # 6 is far more common than 7
    assert ab["log2fold"] > 1 and ba["log2fold"] == pytest.approx(ab["log2fold"])       # red, the same both ways
    assert ab["supported"] == 1 and ba["supported"] == 1
    assert ba["row_share"] > 3 * ab["row_share"]           # most neighbours of 7 are 6; few neighbours of 6 are 7
    for a, b in ((0, 1), (1, 2), (3, 5)):
        assert cell(ct, a, b, "15")["log2fold"] > 1 and cell(ct, b, a, "15")["log2fold"] > 1
    assert cell(ct, 0, 4, "15")["log2fold"] < 0                              # the two blocks are not together


def test_separated_labels_are_blue(soft):
    _, ct = soft
    for band in ("15", "30"):
        r = cell(ct, 8, 9, band)
        assert r["fold"] < 0.25 and cell(ct, 9, 8, band)["fold"] == pytest.approx(r["fold"])
        assert r["exp"] > 10 and r["row_share"] < 0.01
    assert cell(ct, 8, 9, "15")["supported"] == 0          # never seen together: no fold may be read


def test_the_ring_holds_no_pixel_pair_of_the_disk(soft):
    _, ct = soft
    wide = ct.pivot_table(index=["a", "b"], columns="radius", values="obs", aggfunc="first")
    assert np.allclose(wide["ring:15-30"], wide["30"] - wide["15"], rtol=1e-6, atol=1e-6)
    assert np.allclose(wide["ring:7-15"], wide["15"] - wide["7"], rtol=1e-6, atol=1e-6)
    # labels that only meet inside their 5 um clusters: most of the disk's pairs, few of the ring's
    disk, ring = cell(ct, 7, 6, "15"), cell(ct, 7, 6, "ring:15-30")
    assert ring["row_share"] < 0.5 * disk["row_share"] and ring["fold"] < disk["fold"]


def test_a_label_with_itself_has_a_share_and_no_fold(soft):
    _, ct = soft
    d = ct[ct["a"] == ct["b"]]
    assert len(d) == 12 * 5 and (d["obs"] > 0).all() and (d["row_share"] > 0).all()
    for c in ("exp", "fold", "log2fold", "ci_lo", "ci_hi", "supported"):
        assert d[c].isna().all(), c
    assert (d["n_windows"] > 0).all()
    assert cell(ct, 0, 0, "7")["row_share"] > cell(ct, 0, 11, "7")["row_share"] * 0.2     # a clumped label
    off = ct[ct["a"] != ct["b"]]
    assert off["exp"].notna().all() and off["supported"].isin([0, 1]).all()
    # the earlier null (hard labels) gives a label's own pairs an expected count, and so a fold
    nbr = tables(tissue(0), soft=False, expect="nbr")[3]
    dn = nbr[(nbr["a"] == nbr["b"]) & (nbr["radius"] == "15")]
    assert dn["exp"].notna().all() and (dn["fold"] > 1).any() and dn["ci_lo"].isna().all()


def test_other_label_of_a_short_list_is_a_row_and_a_column():
    ct = tables(tissue(0), labels=[0, 1, 6, 7])[3]
    assert set(ct["a"]) == {"0", "1", "6", "7", "other"} == set(ct["b"])
    assert np.allclose(ct.groupby(["radius", "a"])["row_share"].sum().to_numpy(), 1.0)
    assert cell(ct, 7, "other", "15")["row_share"] > 0


# ---------------------------------------------------------------------------------------------- the figure's table

def test_pooling_two_regions_equals_the_hand_computation(three):
    t = three["table"]
    g = NB.panel_table(t, "15", ["roi_a", "roi_b"]).set_index(["a", "b"])
    s = t[(t["radius"] == "15") & t["roi"].isin(["roi_a", "roi_b"])]

    def tot(a, b, c):
        return float(s[(s["a"] == a) & (s["b"] == b)][c].sum())

    for a, b in (("6", "7"), ("7", "6"), ("0", "4"), ("8", "9")):
        r = g.loc[(a, b)]
        assert r["obs"] == pytest.approx(tot(a, b, "obs")) and r["exp"] == pytest.approx(tot(a, b, "exp"))
        assert r["share"] == pytest.approx(tot(a, b, "obs") / tot(a, b, "row_total"))
        want = (tot(a, b, "obs") + tot(b, a, "obs")) / (tot(a, b, "exp") + tot(b, a, "exp"))
        assert r["fold"] == pytest.approx(want) and r["n_regions"] == 2
        assert r["n_windows"] == tot(a, b, "n_windows") and np.isnan(r["ci_lo"])
        assert g.loc[(b, a)]["fold"] == pytest.approx(r["fold"])                 # the colour is symmetric
    d = g.loc[("6", "6")]
    assert d["share"] == pytest.approx(tot("6", "6", "obs") / tot("6", "6", "row_total")) and np.isnan(d["fold"])
    assert g.groupby(level="a")["share"].sum().to_numpy() == pytest.approx(1.0, abs=1e-4)   # a table read back
    # one region: the table's own fold, support and interval
    one = NB.panel_table(t, "15", ["roi_c"]).set_index(["a", "b"])
    src = cell(t[t["roi"] == "roi_c"], 6, 7, "15")
    assert one.loc[("6", "7")]["fold"] == pytest.approx(src["fold"])
    assert one.loc[("6", "7")]["ci_lo"] == pytest.approx(src["ci_lo"])
    assert one.loc[("6", "7")]["supported"] == src["supported"]


def test_pooled_support_uses_the_gates_over_the_regions_together(three):
    t = three["table"]
    g = NB.panel_table(t, "15", ["roi_a", "roi_b", "roi_c"])
    g["kind"] = [NB.cell_kind(r) for _, r in g.iterrows()]
    k = g.set_index(["a", "b"])["kind"]
    assert k[("6", "7")] == "dot" and k[("6", "6")] == "self"
    assert k[("8", "9")] in ("unsupported", "empty")                 # never together: no fold may be read
    strict = NB.panel_table(t, "15", ["roi_a", "roi_b", "roi_c"], gates=(1e9, 10, 3))
    assert (strict[strict["a"] != strict["b"]]["supported"] == 0).all()
    assert {NB.cell_kind(r) for _, r in strict.iterrows()} <= {"unsupported", "self", "empty"}


def test_share_of_others_leaves_the_label_itself_out(three):
    t = three["table"]
    a = NB.panel_table(t, "15", ["roi_a"], share_of="all").set_index(["a", "b"])
    o = NB.panel_table(t, "15", ["roi_a"], share_of="others").set_index(["a", "b"])
    assert np.isnan(o.loc[("0", "0")]["share"]) and NB.cell_kind(o.loc[("0", "0")]) == "empty"
    own = a.loc[("0", "0")]["obs"]
    want = a.loc[("0", "1")]["obs"] / (a.loc[("0", "1")]["row_total"] - own)
    assert o.loc[("0", "1")]["share"] == pytest.approx(want)
    assert o.loc[("0", "1")]["share"] > a.loc[("0", "1")]["share"]
    assert o.groupby(level="a")["share"].sum().to_numpy() == pytest.approx(1.0, abs=1e-4)
    assert o.loc[("0", "1")]["fold"] == pytest.approx(a.loc[("0", "1")]["fold"])       # the colour does not change


def test_cell_kinds_and_bands():
    r = pd.Series({"share": 0.1, "log2fold": 1.0, "supported": 1.0, "self": False})
    assert NB.cell_kind(r) == "dot"
    assert NB.cell_kind(pd.Series({**r, "supported": 0.0})) == "unsupported"
    assert NB.cell_kind(pd.Series({**r, "log2fold": np.nan, "self": True})) == "self"
    assert NB.cell_kind(pd.Series({**r, "log2fold": np.nan})) == "unsupported"
    assert NB.cell_kind(pd.Series({**r, "share": 0.0})) == "empty"
    assert NB.default_bands(set(BANDS)) == ["15"] and NB.default_bands({"15"}) == ["15"]      # one band
    assert NB.default_bands({"10", "20", "ring:10-20"}) == ["10"]
    assert NB.parse_bands("15, 15-30", set(BANDS)) == ["15", "ring:15-30"]
    with pytest.raises(Exception, match="no band 50"):
        NB.parse_bands("50", set(BANDS))
    assert NB.size_steps(0.5) == [0.02, 0.05, 0.2, 0.5] and NB.nice_max(0.23) == 0.3 and NB.nice_max(0.3) == 0.3
    assert NB.dot_mm(0.25, 1.0, 4.0) == pytest.approx(2.0)                   # area proportional to the share
    assert NB.dot_mm(0.0625, 1.0, 4.0, "sqrt") == pytest.approx(2.0)


# ---------------------------------------------------------------------------------------------- the command

def _drawn(path):
    return pd.read_csv(path, sep="\t", dtype={"a": str, "b": str, "band": str})


def test_plot_disk_beside_ring_pooled(run_json, three, tmp_path):
    out = tmp_path / "fig"
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15,ring:15-30", "--layout", "full", "-o",
                       str(out))
    assert code == 0, p
    res = p["result"]
    assert res["bands"] == ["15", "ring:15-30"] and res["rois"] == ["roi_a", "roi_b", "roi_c"]
    assert res["order"] == "cluster" and res["rows"] == res["cols"] and len(res["rows"]) == 11
    assert res["labels_left_out"] == 1 and "7" not in res["rows"]            # label 7 is below 1% of the regions
    for suf in ("pdf", "png", "tsv", "caption.md", "plot.provenance.json"):
        assert (tmp_path / f"fig.neighbours.{suf}").stat().st_size > 0, suf
    # --order cluster: the labels that share clusters are side by side
    pos = {k: i for i, k in enumerate(res["rows"])}
    for block in (("0", "1", "2"), ("3", "4", "5")):
        at = sorted(pos[k] for k in block)
        assert at[-1] - at[0] == 2, (block, res["rows"])
    d = _drawn(tmp_path / "fig.neighbours.tsv")
    assert list(d["panel"].unique()) == ["15 µm disk", "15–30 µm ring"] and len(d) == 2 * 11 * 11
    assert set(d["regions"]) == {"roi_a,roi_b,roi_c"} and set(d["n_regions"]) == {3}
    disk = d[d["band"] == "15"]
    assert disk.groupby("a")["row_share"].sum().max() <= 1.0 + 1e-6
    assert (disk[disk["a"] == disk["b"]]["kind"] == "self").all() and disk[disk["a"] == disk["b"]]["fold"].isna().all()
    one = disk[(disk["a"] == "0") & (disk["b"] == "1")].iloc[0]
    assert one["kind"] == "dot" and one["log2fold"] > 1 and one["label_a"] == "0:Podocyte"
    assert set(d["kind"]) <= {"dot", "self", "unsupported", "empty"}
    assert disk[(disk["a"] == "8") & (disk["b"] == "9")].iloc[0]["kind"] in ("unsupported", "empty")
    assert d["row"].tolist()[:11] == [0] * 11 and d["col"].tolist()[:11] == list(range(11))
    rec = json.loads((tmp_path / "fig.neighbours.plot.provenance.json").read_text())
    assert rec["inputs"]["files"][0]["file"].endswith("t.soft.contacts.tsv")
    assert [Path(f).name for f in rec["params"]["also_written"]] == ["fig.neighbours.tsv", "fig.neighbours.caption.md"]
    assert rec["params"]["support"] == {"min_o": 20, "min_e": 10, "min_windows": 3}
    assert rec["params"]["windows_used"] == {"roi_a": 12, "roi_b": 12, "roi_c": 12}
    cap = (tmp_path / "fig.neighbours.caption.md").read_text()
    for want in ("15 µm disk and the 15–30 µm ring", "3 regions put together", "soft labels", "Dot size: the share",
                 "Dot colour: fold over chance", "The colour is the same both ways", "Grey dot: a label next to "
                 "itself", "Empty ring with a slash: too few pairs", "shares no pixel pair with the disk",
                 "12 per region (36 in all)", "1 of 12 labels are below 1%", "fitted inside each window"):
        assert want in cap, want
    assert "draft names" not in cap
    # the same order for the hard figure, read from the table the first figure wrote
    code, p = run_json("plot", "neighbors", three["hard"], "--band", "15,ring:15-30", "--rows",
                       f"@{tmp_path / 'fig.neighbours.tsv'}:a", "-o", str(tmp_path / "hard"))
    assert code == 0, p
    assert p["result"]["rows"] == res["rows"] and p["result"]["order"] == "given"
    assert "hard labels" in (tmp_path / "hard.neighbours.caption.md").read_text()


def test_plot_rows_cols_min_share_one_region_and_print_width(run_json, three, tmp_path):
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--roi", "roi_b", "--rows", "6,7,0",
                       "--cols", "all", "--min-share", "0.03", "--print-width-mm", "89", "--label-mode", "K",
                       "-o", str(tmp_path / "a"))
    assert code == 0, p
    res = p["result"]
    assert res["rows"] == ["6", "7", "0"] and res["rois"] == ["roi_b"] and res["size_mm"][0] == pytest.approx(89.0)
    assert "7" not in res["cols"] and set(res["cols"]) < set(map(str, range(12))) and res["labels_left_out"] >= 1
    from PIL import Image
    with Image.open(tmp_path / "a.neighbours.png") as im:
        assert im.size[0] == pytest.approx(89 / 25.4 * 300, abs=2)
    d = _drawn(tmp_path / "a.neighbours.tsv")
    assert set(d["a"]) == {"6", "7", "0"} and d["ci_lo"].notna().any()         # one region keeps its interval
    assert d[(d["a"] == "7") & (d["b"] == "6")].iloc[0]["row_share"] > 0.2     # most neighbours of 7 are 6
    assert "region roi_b" in (tmp_path / "a.neighbours.caption.md").read_text()
    # two different sets, the order given; a list read from a file
    lists = tmp_path / "lists.tsv"
    lists.write_text("immune\t3,4,5\nglom\t0,1,2\n")
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--rows", f"@{lists}:immune", "--cols",
                       "0,1,2,11", "-o", str(tmp_path / "b"))
    assert code == 0 and p["result"]["rows"] == ["3", "4", "5"] and p["result"]["cols"] == ["0", "1", "2", "11"]
    rec = json.loads((tmp_path / "b.neighbours.plot.provenance.json").read_text())
    assert rec["inputs"]["rows_file"]["key"] == "immune"
    assert _drawn(tmp_path / "b.neighbours.tsv")["kind"].isin(["self"]).sum() == 0        # no label on both axes
    # --min-share 0 shows every label; share and given orders; --share-of others
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--min-share", "0", "--order", "share",
                       "--share-of", "others", "-o", str(tmp_path / "c"))
    assert code == 0 and len(p["result"]["rows"]) == 12 and p["result"]["labels_left_out"] == 0
    assert p["result"]["rows"][0] == "11" and p["result"]["rows"][-1] == "7"
    d = _drawn(tmp_path / "c.neighbours.tsv")
    assert (d[d["a"] == d["b"]]["kind"] == "empty").all() and set(d["share_of"]) == {"others"}
    assert d.groupby("a")["row_share"].sum().to_numpy() == pytest.approx(1.0, abs=1e-4)
    assert "other labels" in (tmp_path / "c.neighbours.caption.md").read_text()
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--order", "given", "-o",
                       str(tmp_path / "d"))
    assert code == 0 and p["result"]["rows"] == [str(k) for k in range(12) if k != 7]
    # one panel per region; 183 mm
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--by-roi", "--print-width-mm", "183",
                       "--font-size", "7", "-o", str(tmp_path / "e"))
    assert code == 0 and p["result"]["size_mm"][0] == pytest.approx(183.0)
    assert list(_drawn(tmp_path / "e.neighbours.tsv")["panel"].unique()) == ["roi_a", "roi_b", "roi_c"]
    assert "one panel per region" in (tmp_path / "e.neighbours.caption.md").read_text()


def test_plot_errors(run_json, three, tmp_path):
    out = str(tmp_path / "bad")
    for extra, msg in ((["--band", "50"], "no band 50"), (["--roi", "nowhere"], "no region nowhere"),
                       (["--rows", "40"], "no label 40"), (["--min-share", "0.9"], "lower --min-share"),
                       (["--by-roi", "--band", "15,30"], "one --band"), (["--print-width-mm", "20"], "wider"),
                       (["--rows", "x"], "not a label number"), (["--size-max", "3"], "--size-max")):
        code, p = run_json("plot", "neighbours", three["soft"], *extra, "-o", out)
        assert code == 4 and msg in p["message"], (extra, p)
    code, p = run_json("plot", "neighbours", three["soft"], three["hard"], "-o", out)
    assert code == 4 and "hard and soft labels" in p["message"]
    code, p = run_json("plot", "neighbours", three["soft"], three["soft"], "-o", out)
    assert code == 4 and "more than once" in p["message"]
    pairs = tmp_path / "x.pairs.tsv"
    pd.DataFrame({"roi": ["r"], "a": ["0"], "b": ["1"], "radius": ["15"], "obs": [1.0], "fold": [1.0]}).to_csv(
        pairs, sep="\t", index=False)
    code, p = run_json("plot", "neighbours", str(pairs), "-o", out)
    assert code == 4 and "--contacts-table" in p["message"]
    code, p = run_json("plot", "neighbours", str(tmp_path / "none.contacts.tsv"), "-o", out)
    assert code == 4 and "no such contacts table" in p["message"]


def test_unsupported_cells_are_marked_on_the_figure(run_json, three, tmp_path):
    """A table whose pairs of two labels are too few is drawn with empty rings with a slash, and the caption
    counts them."""
    t = pd.read_csv(three["soft"], sep="\t", dtype={"a": str, "b": str, "radius": str})
    t = t[t["roi"] == "roi_a"].copy()
    weak = ((t["a"] == "0") & (t["b"] == "1")) | ((t["a"] == "1") & (t["b"] == "0"))
    t.loc[weak, "supported"] = 0
    path = tmp_path / "w.contacts.tsv"
    t.to_csv(path, sep="\t", index=False)
    code, p = run_json("plot", "neighbours", str(path), "--band", "15", "--layout", "full", "-o",
                       str(tmp_path / "w"))
    assert code == 0, p
    d = _drawn(tmp_path / "w.neighbours.tsv")
    k = d.set_index(["a", "b"])["kind"]
    assert k[("0", "1")] == "unsupported" and k[("1", "0")] == "unsupported" and k[("0", "2")] == "dot"
    n = int((d["kind"] == "unsupported").sum())
    assert p["result"]["cells"]["unsupported"] == n >= 2
    assert f"{n} of {len(d)} cells are such rings" in (tmp_path / "w.neighbours.caption.md").read_text()


def test_the_slash_stays_inside_its_cell_and_the_ring_has_the_size_of_the_share():
    """The mark of a cell without a fold: the ring is as large as the share says (no smallest size, so that 'read
    the size only' holds), the slash is always there and never leaves the cell."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle
    for rad, limit, ring in ((1.5, 1.6, True), (0.2, 0.8, True), (0.01, 0.8, False), (3.0, 0.56, True)):
        fig, ax = plt.subplots()
        NB.crossed_ring(ax, 10.0, 10.0, rad, limit=limit)
        circles = [p for p in ax.patches if isinstance(p, Circle)]
        assert bool(circles) == ring and all(c.get_radius() == pytest.approx(rad) for c in circles)
        (line,) = ax.lines
        x, y = line.get_xdata(), line.get_ydata()
        assert max(abs(np.asarray(x) - 10.0).max(), abs(np.asarray(y) - 10.0).max()) <= limit + 1e-9
        assert abs(x[1] - x[0]) >= min(2 * limit, 2 * NB.SLASH_MIN * 0.7) - 1e-9          # never a point
        plt.close(fig)


def test_regions_together_say_which_region_weighs_most(run_json, three, tmp_path, monkeypatch):
    """Regions are summed, so a large region outweighs the others: the caption and the Record name the region that
    gives the most pairs, and the command warns when it gives more than half of them."""
    t = pd.read_csv(three["soft"], sep="\t", dtype={"a": str, "b": str, "radius": str})
    big = t["roi"] == "roi_a"
    for c in ("obs", "row_total", "exp"):
        t.loc[big, c] = t.loc[big, c] * 10
    path = tmp_path / "big.contacts.tsv"
    t.to_csv(path, sep="\t", index=False)
    warned = []
    monkeypatch.setattr(NB.log, "warning", lambda msg, *a: warned.append(msg % a))
    code, p = run_json("plot", "neighbours", str(path), "--band", "15", "-o", str(tmp_path / "big"))
    assert code == 0, p
    assert any("roi_a gives" in w and "--by-roi" in w for w in warned), warned
    rec = json.loads((tmp_path / "big.neighbours.plot.provenance.json").read_text())
    top = rec["params"]["largest_region"]
    assert top["roi"] == "roi_a" and 0.75 < top["share_of_pairs"] < 0.9
    cap = (tmp_path / "big.neighbours.caption.md").read_text()
    assert f"the largest, roi_a, gives {100 * top['share_of_pairs']:.0f}% of them" in cap
    # equal regions: named in the caption, no warning; one region or one panel per region: nothing to say
    warned.clear()
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "-o", str(tmp_path / "even"))
    code2, q = run_json("plot", "neighbours", three["soft"], "--band", "15", "--by-roi", "-o",
                        str(tmp_path / "each"))
    assert code == 0 and code2 == 0
    assert not any("gives" in w for w in warned), warned
    assert "the largest, roi_" in (tmp_path / "even.neighbours.caption.md").read_text()
    assert "the largest, roi_" not in (tmp_path / "each.neighbours.caption.md").read_text()
    assert "largest_region" not in json.loads(
        (tmp_path / "each.neighbours.plot.provenance.json").read_text())["params"]


def test_caption_says_what_the_colour_cannot_show(run_json, three, tmp_path):
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--roi", "roi_a", "--layout", "full",
                       "-o", str(tmp_path / "c"))
    assert code == 0, p
    cap = (tmp_path / "c.neighbours.caption.md").read_text()
    for want in ("labels that keep fully apart show as rings or empty cells, not as dark blue dots",
                 "the fold alone, without its interval", "`cartoagent coloc calls`"):
        assert want in cap, want


def _params(prefix):
    return json.loads(Path(f"{prefix}.neighbours.plot.provenance.json").read_text())["params"]


def test_the_size_scale_comes_from_the_other_labels(run_json, three, tmp_path):
    """A label is mostly next to itself. Its own share must not set the scale, or every other dot is small: the
    largest dot is the largest share of another label, larger shares get that dot and the key reads '>='."""
    args = ("plot", "neighbours", three["soft"], "--band", "15", "--rows", "8,9,10", "--layout", "full")
    code, p = run_json(*args, "-o", str(tmp_path / "a"))
    assert code == 0, p
    d = _drawn(tmp_path / "a.neighbours.tsv")
    own, other = d[d["kind"] == "self"]["row_share"], d[d["kind"] == "dot"]["row_share"]
    smax = p["result"]["size_max"]
    assert other.max() <= smax < own.max(), (other.max(), smax, own.max())
    par = _params(tmp_path / "a")
    over = par["shares_above_size_max"]
    assert over["n"] == over["n_self"] == int((own > smax).sum()) > 0 and over["max"] == pytest.approx(own.max(), rel=1e-4)
    assert par["size_key"][-1] == f"≥{100 * smax:g}%" and not par["size_key"][0].startswith("≥")
    cap = (tmp_path / "a.neighbours.caption.md").read_text()
    assert f"the largest dot is a share of {100 * smax:g}% or more ({over['n']} larger shares" in cap
    assert "all of them a label next to itself" in cap and "`--size-max 1` draws every share to scale" in cap
    # --size-max 1: every share to scale, nothing said about larger shares
    code, p = run_json(*args, "--size-max", "1", "-o", str(tmp_path / "b"))
    assert code == 0 and p["result"]["size_max"] == 1
    par = _params(tmp_path / "b")
    assert par["shares_above_size_max"]["n"] == 0 and par["size_key"][-1] == "100%"
    assert "or more (" not in (tmp_path / "b.neighbours.caption.md").read_text()
    # the label itself left out of the share: nothing is above the largest dot
    code, p = run_json(*args, "--share-of", "others", "-o", str(tmp_path / "c"))
    assert code == 0 and _params(tmp_path / "c")["shares_above_size_max"]["n"] == 0


def test_a_cell_without_a_fold_does_not_set_the_size_scale():
    """One large share with too few pairs for a fold (a small region) must not make every coloured dot small."""
    rows = []
    for a, b, share, kind in (("0", "1", 0.2, "dot"), ("1", "0", 0.1, "dot"), ("2", "0", 0.95, "unsupported"),
                              ("0", "2", 0.01, "unsupported")):
        rows.append({"a": a, "b": b, "share": share, "kind": kind, "self": False})
    shown = pd.DataFrame(rows)
    assert NB.default_size_max(shown) == 0.2
    assert NB.default_size_max(shown[shown["kind"] == "unsupported"]) == 1.0      # no coloured dot: any share


def test_labels_left_out_are_said_on_the_figure(run_json, three, tmp_path):
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--layout", "full", "-o",
                       str(tmp_path / "a"))
    assert code == 0 and p["result"]["labels_left_out"] == 1
    assert "1 of 12 labels are below 1% of the region and are not shown (--min-share)." in " ".join(
        _params(tmp_path / "a")["notes"])
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--min-share", "0", "--layout", "full",
                       "-o", str(tmp_path / "b"))
    assert code == 0 and not any("not shown" in n for n in _params(tmp_path / "b")["notes"])
    # rows chosen by hand (as for the hard figure in the order of the soft one): the figure still says it
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15", "--rows", "0,1,2,3", "--layout", "full",
                       "-o", str(tmp_path / "c"))
    par = _params(tmp_path / "c")
    assert code == 0 and par["labels_left_out"] == 0 and par["labels_not_shown"] == 8
    assert "8 of 12 labels are not shown (the rows and columns were chosen)." in " ".join(par["notes"])
    assert "8 of 12 labels are not shown (the rows and columns were chosen); they are counted in the shares" in (
        tmp_path / "c.neighbours.caption.md").read_text()


def test_many_region_panels_go_on_several_rows(run_json, three, tmp_path):
    """--by-roi with a set width: the panels wrap rather than shrink their cells below about 2.4 mm."""
    base = ("plot", "neighbours", three["soft"], "--band", "15", "--label-mode", "K", "--layout", "full")
    code, p = run_json(*base, "--by-roi", "--print-width-mm", "89", "-o", str(tmp_path / "a"))
    assert code == 0, p
    par = _params(tmp_path / "a")
    assert (par["panel_cols"], par["panel_rows"]) == (2, 2) and par["cell_mm"][0] >= 2.4
    assert p["result"]["size_mm"][0] == pytest.approx(89.0)
    # set by hand: one panel per row, and all three in one row (smaller cells)
    code, p = run_json(*base, "--by-roi", "--print-width-mm", "89", "--panel-cols", "1", "-o", str(tmp_path / "b"))
    one = _params(tmp_path / "b")
    assert code == 0 and (one["panel_cols"], one["panel_rows"]) == (1, 3) and one["cell_mm"][0] > par["cell_mm"][0]
    code, p = run_json(*base, "--by-roi", "--print-width-mm", "89", "--panel-cols", "3", "-o", str(tmp_path / "c"))
    row = _params(tmp_path / "c")
    assert code == 0 and (row["panel_cols"], row["panel_rows"]) == (3, 1) and row["cell_mm"][0] < 2.4
    assert row["size_mm"][1] < par["size_mm"][1] < one["size_mm"][1]
    # the disk and its ring stay side by side unless asked
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15,ring:15-30", "-o", str(tmp_path / "d"))
    assert code == 0 and (_params(tmp_path / "d")["panel_cols"], _params(tmp_path / "d")["panel_rows"]) == (2, 1)
    code, p = run_json("plot", "neighbours", three["soft"], "--band", "15,ring:15-30", "--panel-cols", "1", "-o",
                       str(tmp_path / "e"))
    assert code == 0 and (_params(tmp_path / "e")["panel_cols"], _params(tmp_path / "e")["panel_rows"]) == (1, 2)
    code, p = run_json(*base, "--panel-cols", "0", "-o", str(tmp_path / "f"))
    assert code == 4 and "--panel-cols" in p["message"]


def test_counts_and_shares_equal_a_count_by_hand():
    """obs and row_share against a count that shares nothing with cartoagent/coloc.py: every pair of 2 um pixels of
    one 250 um window, by its distance, in an L-shaped region; soft and hard labels, a disk and a ring."""
    rng = np.random.default_rng(3)
    n = 9000
    x, y = rng.uniform(0, 500, n), rng.uniform(0, 500, n)
    k = rng.choice(6, n, p=[0.3, 0.25, 0.2, 0.15, 0.07, 0.03])
    k = np.where((k < 2) & (x % 100 < 30), 1 - k, k)             # some structure: stripes swap labels 0 and 1
    keep = ~((x >= 250) & (y >= 250))                             # the L: three windows of four
    df = molecules(x[keep], y[keep], k[keep], second=5, rng=rng)
    for is_soft in (True, False):
        pr, _, info, ct = tables(df, soft=is_soft, n_boot=0)
        assert info["windows_used"] == 3
        labs = sorted(set(ct["a"]), key=int)
        idx = {v: i for i, v in enumerate(labs)}
        pix = {}
        for xx, yy, k1, p1, k2, p2 in df[["x", "y", "L_K1", "L_P1", "L_K2", "L_P2"]].itertuples(index=False):
            m = pix.setdefault((int(xx // 2), int(yy // 2)), np.zeros(len(labs)))
            m[idx[str(k1)]] += p1
            if k2 >= 0:
                m[idx[str(k2)]] += p2
        keys = np.array(list(pix))
        V = np.array(list(pix.values()))
        if not is_soft:                                           # the top label of the pixel, ties to the lowest id
            V = np.eye(len(labs))[V.argmax(1)]
        c = keys * 2.0 + 1.0
        win = (c // 250).astype(int)
        want = {"15": np.zeros((len(labs),) * 2), "ring:15-30": np.zeros((len(labs),) * 2)}
        for w in np.unique(win, axis=0):
            s = (win == w).all(1)
            cw, vw = c[s], V[s]
            d2 = ((cw[:, None, :] - cw[None, :, :]) ** 2).sum(-1)
            np.fill_diagonal(d2, np.inf)
            want["15"] += vw.T @ (d2 < 225).astype(float) @ vw
            want["ring:15-30"] += vw.T @ ((d2 >= 225) & (d2 < 900)).astype(float) @ vw
        for band, O in want.items():
            g = ct[ct["radius"] == band]
            got = g.pivot(index="a", columns="b", values="obs").reindex(index=labs, columns=labs).to_numpy()
            share = g.pivot(index="a", columns="b", values="row_share").reindex(index=labs, columns=labs).to_numpy()
            assert got == pytest.approx(O, rel=1e-9, abs=1e-6), (is_soft, band)
            assert share == pytest.approx(O / O.sum(1, keepdims=True), rel=1e-9, abs=1e-9), (is_soft, band)


# ---------------------------------------------------------------------------------------------- the CLI, end to end

def test_cli_contacts_table_and_plot(run_json, fake):  # noqa: F811
    out = fake["out"]
    roi = fake["rois"]("r1", "r2", "r3")
    base = ["coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "-k", "all", "--soft", "--boot", "100"]
    code, p = run_json(*base, "-o", str(out / "plain"))
    assert code == 0, p
    code, q = run_json(*base, "--contacts-table", "-o", str(out / "with"))
    assert code == 0, q
    # without the option: the files and the Record of before
    assert sorted(f.name for f in out.glob("plain.*")) == ["plain.coloc.provenance.json", "plain.pairs.tsv"]
    assert [Path(o).name for o in p["result"]["outputs"]] == ["plain.pairs.tsv"]
    rec = json.loads((out / "plain.coloc.provenance.json").read_text())
    assert "contacts_table" not in rec["params"] and [Path(o).name for o in rec["outputs"]] == ["plain.pairs.tsv"]
    pd.testing.assert_frame_equal(_read(out / "plain.pairs.tsv"), _read(out / "with.pairs.tsv"))
    assert list(_read(out / "plain.pairs.tsv").columns) == [
        "roi", "a", "b", "name_a", "name_b", "radius", "band", "r_in", "r_out", "obs", "exp", "fold", "log2fold",
        "ci_lo", "ci_hi", "n_windows", "windows_used", "supported", "ci_reliable", "share_a", "share_b", "mode",
        "expect", "layer", "sample", "dataset"]
    # with it: the table, named in the Record
    rec = json.loads((out / "with.coloc.provenance.json").read_text())
    assert [Path(o).name for o in rec["outputs"]] == ["with.pairs.tsv", "with.contacts.tsv"]
    assert Path(rec["params"]["contacts_table"]).name == "with.contacts.tsv"
    ct = _read(out / "with.contacts.tsv")
    assert len(ct) == 3 * 5 * 5 * 5 and ct["name_a"].iloc[0] == "Alpha" and set(ct["layer"]) == {LAYER}
    assert ct.groupby(["roi", "radius", "a"])["row_share"].sum().to_numpy() == pytest.approx(1.0, abs=1e-4)
    pt = _read(out / "with.pairs.tsv")
    for r in ("r1", "r3"):
        c = ct[ct["roi"] == r]
        pr = row(pt[pt["roi"] == r], 0, 1, "15")
        ab, ba = cell(c, 0, 1, "15"), cell(c, 1, 0, "15")
        assert (ab["obs"] + ba["obs"]) / 2 == pytest.approx(pr["obs"], rel=1e-4)
        assert (ab["exp"] + ba["exp"]) / 2 == pytest.approx(pr["exp"], rel=1e-4)
        assert ab["fold"] == pytest.approx(pr["fold"]) == pytest.approx(ba["fold"])
    # a short list: 'other' is in the table, and never on the figure
    code, s = run_json(*base[:7], "-k", "0,1,2", "--contacts-table", "--boot", "50", "-o", str(out / "short"))
    assert code == 0 and "other" in set(_read(out / "short.contacts.tsv")["a"])
    code, f = run_json("plot", "neighbours", str(out / "short.contacts.tsv"), "--band", "15", "-o", str(out / "s"))
    assert code == 0 and f["result"]["rows"] and "other" not in f["result"]["rows"]
    assert "'other'" in (out / "s.neighbours.caption.md").read_text()
    # the figure, with names and colours from the Dataset; default output prefix and default bands
    code, f = run_json("plot", "neighbours", str(out / "with.contacts.tsv"), "-d", "toy-single")
    assert code == 0, f
    assert f["result"]["bands"] == ["15"] and (out / "with.neighbours.png").exists()         # one band, one panel
    d = pd.read_csv(out / "with.neighbours.tsv", sep="\t", dtype={"a": str, "b": str})
    assert {"0 Alpha", "1 Beta", "2 Gamma"} <= set(d["label_a"]) and len(set(d["label_a"])) == 5   # names from -d
    first = d[(d["a"] == "0") & (d["b"] == "1")].iloc[0]
    assert first["kind"] == "dot" and first["log2fold"] > 0.5
    # `coloc --contacts-table` wrote the fold of each label with itself, so the diagonal is coloured
    own = d[d["a"] == d["b"]]
    assert len(own) == 5 and set(own["kind"]) == {"self fold"} and own["fold"].notna().all()
    assert set(own["null"]) == {"labelling"}
    rec = json.loads((out / "with.neighbours.plot.provenance.json").read_text())
    assert rec["inputs"]["files"] == [{"file": str(out / "with.contacts.tsv")}] or \
        rec["inputs"]["files"][0]["file"].endswith("with.contacts.tsv")


def test_help_ends_with_an_example(capsys):
    from cartoagent import cli
    for words, want in ((["plot", "neighbours"], ["example:", "--contacts-table", "--band 15,ring:15-30",
                                                  "share of the row label's neighbours", "ring with a slash",
                                                  "--layout", "--row-share", "--vlim", "--band ring:15-30",
                                                  "plot neighbours OUT.contacts.tsv -d DS -o OUT"]),
                        (["plot", "neighbors"], ["example:", "--share-of"]),
                        (["coloc"], ["--contacts-table", "plot neighbours", "ORDERED pair", "--no-self",
                                     "without having to ask for it"])):
        with pytest.raises(SystemExit) as e:
            cli.main([*words, "--help"])
        text = " ".join(capsys.readouterr().out.split())
        assert e.value.code == 0
        for w in want:
            assert w in text, (words, w)
