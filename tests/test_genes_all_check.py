"""genes_all.pmtiles completeness check (molecules.genes_all_completeness / check_genes_all, `info --check-genes-all`).

Offline tests use the toy single-sample Catalog (tests/helpers/catalogs.make_single: genes_bin1 holds NPHS1,
genes_bin2 UMOD) with PMTiles placeholders that carry the PMTiles magic bytes, and a fake `punkst export-pmtiles`
(tools.run monkeypatched) that writes tiny exports: every gene bin holds 100 molecules; genes_all holds all of
them (complete), 2 of 200 (1% kept), 160 of 200 (80% kept), all of them with decode labels on 10%, or all of
them with labels on 195 (five unlabelled molecules are normal). Flags of the fake punkst: 'drop' empties the decode
column of genes_all exports outside the check (a dropped tile the check tile does not see), 'drop_bins' does the same
to gene-bin exports, 'fail' names archives whose export fails (an int: that many times).
The network test reads a CartoStore Catalog whose exported genes_all lacks most decode labels in the check tile.
"""

import json
import logging
import os
import urllib.request
from pathlib import Path

import pytest

from cartoagent import molecules as M, roi as R, tools
from cartoagent.dataset import open_dataset
from cartoagent.errors import ToolFailure, UserFixableError
from helpers.catalogs import make_single

DEC = "t12-f3-pixel"
BBOX = "0,0,100,50"
XPRIME = "xenium-prime-mouse-brain-coronal-ff-20251231"


def _bins():
    """{archive name: rows (x, y, gene, count, K1)} of the gene bins: 100 NPHS1 at y 10, 100 UMOD at y 20."""
    return {"genes_bin1": [(i + 0.5, 10.0, "NPHS1", 1, i % 3) for i in range(100)],
            "genes_bin2": [(i + 0.5, 20.0, "UMOD", 1, (i + 1) % 3) for i in range(100)]}


def _genes_all(kind):
    rows = _bins()["genes_bin1"] + _bins()["genes_bin2"]
    if kind == "complete":
        return rows
    if kind == "one_percent":
        return rows[:2]
    if kind == "eighty":
        return rows[:160]
    if kind == "decode_ten":   # every molecule, but decode labels only on every tenth
        return [r if i % 10 == 0 else r[:4] + (None,) for i, r in enumerate(rows)]
    if kind == "decode_five":   # five unlabelled molecules
        return [r if i >= 5 else r[:4] + (None,) for i, r in enumerate(rows)]
    raise ValueError(kind)


def _opt(cmd, flag):
    return cmd[cmd.index(flag) + 1] if flag in cmd else None


@pytest.fixture
def toy(tmp_path, monkeypatch):
    """Factory: the toy Catalog with genes_all of a given kind; tools.run is a fake punkst. Returns (folder, calls)."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL", M.ALLOW_INCOMPLETE_ENV):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    calls, state = [], {"kind": "complete", "drop": False, "drop_bins": False, "fail": {}}

    def run(cmd, stdout=None, check=True, capture=False, cwd=None):
        cmd = [str(c) for c in cmd]
        calls.append(cmd)
        if tools.is_dry_run():
            return None
        assert cmd[:2] == ["punkst", "export-pmtiles"], cmd
        name = Path(_opt(cmd, "--in")).name.removesuffix(".pmtiles")
        if state["fail"].get(name):
            state["fail"][name] -= 1
            raise ToolFailure(f"command failed (exit 1): load_pmtiles_archive: cannot open PMTiles source {name}")
        rows = _genes_all(state["kind"]) if name == "genes_all" else _bins()[name]
        in_check = M.CHECK_KEY in _opt(cmd, "--out")
        if not in_check and state["drop" if name == "genes_all" else "drop_bins"]:
            rows = [r[:4] + (None,) for r in rows]
        if _opt(cmd, "--xmin") is not None:
            x0, y0, x1, y1 = (float(_opt(cmd, f)) for f in ("--xmin", "--ymin", "--xmax", "--ymax"))
        else:
            (roi,) = R.load_rois(_opt(cmd, "--extract-region-geojson"))
            x0, y0, x1, y1 = roi.geom.bounds
        rows = [r for r in rows if x0 <= r[0] <= x1 and y0 <= r[1] <= y1]
        out = _opt(cmd, "--out")
        body = "".join(f"{x}\t{y}\t{g}\t{c}\t{'' if k is None else k}\t{'' if k is None else 0.9}\n"
                       for x, y, g, c, k in rows)
        Path(f"{out}.tsv").write_text(f"#x\ty\tgene\tcount\t{DEC}_K1\t{DEC}_P1\n" + body)
        Path(f"{out}.index").write_bytes(b"")
        return None

    monkeypatch.setattr(tools, "run", run)

    def make(kind="complete", **flags):
        state.update({"kind": kind, "drop": False, "drop_bins": False, "fail": {}, **flags})
        folder = make_single(tmp_path / f"cat-{kind}")
        for f in ("genes_all", "genes_bin1", "genes_bin2"):
            (folder / f"{f}.pmtiles").write_bytes(M.PMTILES_MAGIC + b"\x03" + bytes(120))
        return folder
    return make, calls


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


# ---------------------------------------------------------------- pure helpers

def test_z18_tile_box_and_parse_box():
    x0, x1, y0, y1 = M.z18_tile_box(50, 25)
    assert x0 <= 50 < x1 and y0 <= 25 <= y1
    assert x1 - x0 == pytest.approx(M.CHECK_TILE_UM, abs=1e-3) == pytest.approx(152.874, abs=1e-3)
    assert (x0, y0) == (0.0, 0.0)            # tile edges fall on multiples of the tile size from the origin
    assert M.z18_tile_box(1000.0, 4000.0)[0] == pytest.approx(6 * M.CHECK_TILE_UM, abs=1e-3)
    assert M.parse_box("1,2,3,4") == (1.0, 2.0, 3.0, 4.0)
    for bad in ("1,2,3", "2,1,3,4", "a,b,c,d", "1,2,4,3"):
        with pytest.raises(UserFixableError):
            M.parse_box(bad)


# ---------------------------------------------------------------- the fraction, cache, thresholds

def test_complete_genes_all_is_cached_and_silent(toy, caplog):
    make, calls = toy
    ds = open_dataset(str(make("complete")))
    rec = M.genes_all_completeness(ds)
    assert rec["kept"] == 1.0 and rec["genes_all_count"] == rec["gene_bins_count"] == 200
    assert rec["n_gene_bins"] == 2 and rec["box"] == list(M.z18_tile_box(50, 25)) and rec["tile_zoom"] == 18
    assert rec["decode_kept"] == {DEC: 1.0} and rec["decode_in_gene_bins"] == [DEC]
    assert rec["decode_labelled"] == rec["decode_labelled_gene_bins"] == {DEC: 1.0}
    assert len(calls) == 3                                   # genes_all + 2 gene bins over one tile
    assert all(_opt(c, "--xmin") == "0.0" for c in calls)
    cache = json.loads(M._check_cache_file(ds).read_text())
    assert cache["default"]["kept"] == 1.0
    again = M.genes_all_completeness(open_dataset(str(make("complete"))))   # a new Dataset object: disk cache
    assert again["cached"] and again["kept"] == 1.0 and len(calls) == 3
    with caplog.at_level(logging.INFO, logger="cartoagent"):
        M.check_genes_all(ds)
    assert not _warnings(caplog)
    p = M.export_genes_all(ds, bbox=(0, 0, 100, 50))
    assert Path(f"{p}.tsv").exists()


def test_one_percent_kept_exits_4_and_env_overrides(toy, caplog, monkeypatch):
    make, calls = toy
    ds = open_dataset(str(make("one_percent")))
    rec = M.genes_all_completeness(ds)
    assert rec["kept"] == pytest.approx(0.01) and rec["genes_all_count"] == 2 and rec["gene_bins_count"] == 200
    with pytest.raises(UserFixableError, match=r"keeps only 1\.0%.*--genes.*CARTOAGENT_ALLOW_INCOMPLETE") as e:
        M.export_genes_all(ds, bbox=(0, 0, 100, 50))
    assert e.value.exit_code == 4
    with pytest.raises(UserFixableError):
        M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    ds = open_dataset(str(make("one_percent")))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))
    assert len(df) == 2 and df.attrs["genes_all_kept"]["kept"] == pytest.approx(0.01)
    (w,) = _warnings(caplog)
    assert "genes_all_kept=0.0100" in w and "used anyway" in w
    assert M.session_genes_all_kept()[f"{ds.name}/{ds.sample}"]["kept"] == pytest.approx(0.01)


def test_eighty_percent_warns_once(toy, caplog):
    make, _ = toy
    ds = open_dataset(str(make("eighty")))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))
        M.load_molecules(ds, layers=[], bbox=(0, 0, 50, 50))
    (w,) = _warnings(caplog)
    assert "keeps only 80.0%" in w and "genes_all_kept=0.8000" in w


def test_gene_filtered_roi_reads_gene_bins_when_genes_all_is_incomplete(toy, caplog):
    make, calls = toy
    ds = open_dataset(str(make("one_percent")))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=[DEC.removesuffix("-pixel")], genes=["UMOD"], bbox=(0, 0, 100, 50))
    assert len(df) == 100 and set(df["gene"]) == {"UMOD"} and (df["t12-f3_K1"] >= 0).all()
    assert [Path(j["source"]).name for j in df.attrs["joins"]] == ["genes_bin2.tsv"]
    assert df.attrs["joins"][0]["decode_labelled"] == {DEC: 1.0}
    (w,) = _warnings(caplog)                       # the switch is announced; genes_all itself was not read
    assert "keeps 1.0% of the molecules" in w and "reading 1 genes_bin file(s)" in w
    exported = [Path(_opt(c, "--out")).name for c in calls]
    assert not any(n.endswith("genes_all") and "genes_all_check" not in _opt(c, "--out")
                   for n, c in zip(exported, calls))


def test_decode_labels_missing_in_genes_all(toy, caplog, monkeypatch):
    """Counts complete, decode labels on 10% of the exported molecules: a decode Layer over all genes exits 4 (the
    export read is measured); counts-only reads warn; a few-gene query reads the gene bins, which label more in the
    check tile (and are measured too)."""
    make, _ = toy
    ds = open_dataset(str(make("decode_ten")))
    rec = M.genes_all_completeness(ds)
    assert rec["kept"] == 1.0 and rec["decode_kept"][DEC] == pytest.approx(0.1)
    assert rec["decode_labelled"][DEC] == pytest.approx(0.1) and rec["decode_labelled_gene_bins"][DEC] == 1.0
    with pytest.raises(UserFixableError, match="no decode label.*punkst export-pmtiles.*integer and string") as e:
        M.load_molecules(ds, layers=["t12-f3"], bbox=(0, 0, 100, 50))
    assert e.value.exit_code == 4
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))
    assert len(df) == 200 and any("decode labels cover only" in w for w in _warnings(caplog))
    df = M.load_molecules(ds, layers=["t12-f3"], genes=["NPHS1"], bbox=(0, 0, 100, 50))
    assert len(df) == 100 and (df["t12-f3_K1"] >= 0).all()
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    df = M.load_molecules(open_dataset(str(make("decode_ten"))), layers=["t12-f3"], bbox=(0, 0, 100, 50))
    assert (df["t12-f3_K1"] >= 0).sum() == 20 and list(df.columns[-6:]) == [
        "t12-f3_K1", "t12-f3_P1", "t12-f3_K2", "t12-f3_P2", "t12-f3_K3", "t12-f3_P3"]   # top-1 decode padded


def test_labels_dropped_outside_the_check_tile_still_exit_4(toy, caplog, monkeypatch):
    """The check tile is fully labelled, but the export the command reads lost its labels (another tile): the
    export is measured itself, so the decode read exits 4 (and warns with the override); counts-only reads run."""
    make, _ = toy
    ds = open_dataset(str(make("complete", drop=True)))
    assert M.genes_all_completeness(ds)["decode_labelled"] == {DEC: 1.0}
    with pytest.raises(UserFixableError, match="no decode label") as e:
        M.load_molecules(ds, layers=["t12-f3"], bbox=(0, 0, 100, 50))
    assert e.value.exit_code == 4
    assert len(M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))) == 200
    with pytest.raises(UserFixableError, match="no decode label"):
        M.export_genes_all(ds, bbox=(0, 0, 100, 50), decode_ids=[DEC])
    p = M.export_genes_all(ds, bbox=(0, 0, 100, 50))           # no decode read: no label check
    assert json.loads(Path(f"{p}.labels.json").read_text())["shares"] == {DEC: [0.0, 200.0]}
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=["t12-f3"], bbox=(0, 0, 100, 50))
    assert (df["t12-f3_K1"] < 0).all() and df.attrs["joins"][0]["decode_labelled"] == {DEC: 0.0}
    assert any("carry a decode label" in w and "used anyway" in w for w in _warnings(caplog))


def test_gene_bin_exports_are_measured_too(toy):
    """A gene-filtered query that switched to the gene bins exits 4 when the bin export lost its labels."""
    make, _ = toy
    ds = open_dataset(str(make("one_percent", drop_bins=True)))
    with pytest.raises(UserFixableError, match=r"no decode label.*genes_bin2\.tsv"):
        M.load_molecules(ds, layers=["t12-f3"], genes=["UMOD"], bbox=(0, 0, 100, 50))


def test_a_few_unlabelled_molecules_are_normal(toy, caplog):
    make, _ = toy
    ds = open_dataset(str(make("decode_five")))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=["t12-f3"], bbox=(0, 0, 100, 50))
    assert (df["t12-f3_K1"] < 0).sum() == 5 and df.attrs["joins"][0]["decode_labelled"] == {DEC: 0.975}
    assert not _warnings(caplog)


def test_tile_export_is_retried(toy, monkeypatch):
    make, calls = toy
    monkeypatch.setattr("time.sleep", lambda s: None)
    ds = open_dataset(str(make("complete", fail={"genes_bin2": 1})))
    assert M.genes_all_completeness(ds)["kept"] == 1.0 and len(calls) == 4


def test_check_that_cannot_run_does_not_fail_the_command(toy, caplog, monkeypatch):
    """An export of the check that keeps failing: the check is recorded as unchecked with a warning, the command
    goes on, and nothing is cached (the next command measures again)."""
    make, _ = toy
    monkeypatch.setattr("time.sleep", lambda s: None)
    ds = open_dataset(str(make("complete", fail={"genes_bin2": 99})))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        df = M.load_molecules(ds, layers=[], bbox=(0, 0, 100, 50))
    assert len(df) == 200 and df.attrs["genes_all_kept"]["unchecked"] == "tool_failed"
    assert any("not checked" in w and "cannot open PMTiles source" in w for w in _warnings(caplog))
    assert not M._check_cache_file(ds).exists()


def test_molecule_key_follows_the_archive_zoom():
    """Coordinates exported at zoom 19 (genes_all of dense Catalogs) key consistently at zoom 19; at zoom 18 they
    can land on a cell edge, so keys of two zooms do not agree."""
    step19 = 2.0 * M.PMT_BOUND / 2 ** (19 + 12)
    raw = [10.0 + 0.3 * M.PMT_STEP, 10.0 + 0.7 * M.PMT_STEP]
    q19 = [(round((x + M.PMT_BOUND) / step19)) * step19 - M.PMT_BOUND for x in raw]
    k_raw = M.molecule_key(raw, [5.0, 5.0], ["A", "A"], zoom=19)
    k_exp = M.molecule_key(q19, [5.0, 5.0], ["A", "A"], zoom=19)
    assert (k_raw[["a", "b"]].to_numpy() == k_exp[["a", "b"]].to_numpy()).all()
    assert M.PMT_STEP == pytest.approx(2 * step19)


def test_unverifiable_cases_do_not_block(tmp_path, monkeypatch, caplog):
    """Placeholder (non-PMTiles) files and Catalogs without gene bins: no check, no warning, no tool run."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    monkeypatch.setattr(tools, "run", lambda *a, **k: pytest.fail("a tool ran"))
    ds = open_dataset(str(make_single(tmp_path / "plain")))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        rec = M.check_genes_all(ds)
    assert rec["kept"] is None and rec["unchecked"] == "not_pmtiles" and not _warnings(caplog)
    assert not M._check_cache_file(ds).exists()


def test_dry_run_measures_nothing(toy):
    make, calls = toy
    ds = open_dataset(str(make("one_percent")))
    tools.configure(dry_run=True)
    try:
        rec = M.genes_all_completeness(ds)
    finally:
        tools.configure()
    assert rec["kept"] is None and rec["unchecked"] == "dry_run" and calls
    assert not M._check_cache_file(ds).exists()


# ---------------------------------------------------------------- CLI

def test_info_check_genes_all(toy, run_json):
    make, _ = toy
    folder = make("one_percent")
    code, js = run_json("info", str(folder), "--check-genes-all")
    assert code == 0, js
    c = js["result"]["genes_all_check"]
    assert js["result"]["genes_all_kept"] == pytest.approx(0.01) and c["status"] == "fail"
    assert c["decode_status"] == {DEC: "ok"} and any("genes_all_kept=0.01" in w for w in js["warnings"])
    code, js = run_json("info", str(folder), "--check-genes-all", "--box", "0,100,0,50")
    assert code == 0 and js["result"]["genes_all_check"]["box"] == [0, 100, 0, 50]
    code, js = run_json("info", str(folder), "--box", "0,100,0,50")
    assert code == 4


def test_info_check_text(toy, capsys):
    from cartoagent import cli
    make, _ = toy
    with pytest.raises(SystemExit) as e:
        cli.main(["info", str(make("eighty")), "--check-genes-all"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "genes_all kept 80.0% of the gene-bin molecules (160 of 200 in 2 genes_bin files" in out
    assert "warn" in out and DEC in out


def test_info_check_reports_lost_labels(toy, run_json):
    make, _ = toy
    code, js = run_json("info", str(make("decode_ten")), "--check-genes-all")
    assert code == 0, js
    c = js["result"]["genes_all_check"]
    assert c["status"] == "ok" and c["decode_status"] == {DEC: "fail"}
    assert c["decode_labelled"][DEC] == pytest.approx(0.1) and c["decode_labelled_gene_bins"] == {DEC: 1.0}
    assert any("decode t12-f3-pixel labelled 0.1 fail" in w for w in js["warnings"])


def test_info_check_reports_a_tool_failure(toy, run_json, monkeypatch):
    """`info --check-genes-all` reports a failing export (exit 5); nothing is cached."""
    make, _ = toy
    monkeypatch.setattr("time.sleep", lambda s: None)
    folder = make("complete", fail={"genes_bin2": 99})
    code, js = run_json("info", str(folder), "--check-genes-all")
    assert code == 5 and "cannot open PMTiles source" in js["message"]


def test_extract_exits_4_then_runs_with_override(toy, run_json, tmp_path, monkeypatch):
    make, _ = toy
    folder = make("one_percent")
    out = tmp_path / "x"
    code, js = run_json("extract", "-d", str(folder), "--bbox", BBOX, "-l", "t12-f3", "-o", str(out))
    assert code == 4 and "keeps only 1.0%" in js["message"]
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    code, js = run_json("extract", "-d", str(folder), "--bbox", BBOX, "-l", "t12-f3", "-o", str(out))
    assert code == 0, js
    assert any("genes_all_kept=0.0100" in w for w in js["warnings"])


# ---------------------------------------------------------------- real data (network)

@pytest.fixture
def online(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv(M.ALLOW_INCOMPLETE_ENV, raising=False)
    tools.configure()
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen("https://cartostore.s3.amazonaws.com/metadb/datasets.parquet", timeout=10).close()
    except urllib.error.HTTPError:
        pass
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


@pytest.mark.network
def test_xenium_prime_decode_labels_lost_on_export(online):
    """Measured 2026-11-04: on this Catalog the genes_all export keeps every molecule (max zoom 19), but punkst
    export-pmtiles writes the t12 decode column empty for the zoom-19 sub-tiles of the check tile whose column mixes
    integers with an 'NA' string (3 of 4), so only about a quarter of the exported molecules carry a label. A decode
    read of that box measures its own export and exits 4."""
    ds = open_dataset(XPRIME)
    rec = M.genes_all_completeness(ds)
    assert rec["kept"] > 0.99 and rec["gene_bins_count"] > 1000 and rec["n_gene_bins"] > 10
    dec = ds.entry("t12-f24")["decode_id"]
    assert dec in rec["decode_in_gene_bins"] and rec["decode_labelled"][dec] < M.GENES_ALL_FAIL
    x0, x1, y0, y1 = rec["box"]
    with pytest.raises(UserFixableError, match="no decode label"):
        M.export_genes_all(ds, bbox=(x0, y0, x1, y1), decode_ids=[dec])
