"""Names tables (cartoagent.names), factor_names precedence, runbook checks and the `names` command, offline on a
toy Catalog inside a fake checkout."""

import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
from test_dataset import _tsv, make_multi, make_single  # noqa: E402

from cartoagent import dataset as D, names as N, runbook  # noqa: E402
from cartoagent.dataset import open_dataset  # noqa: E402
from cartoagent.errors import UserFixableError  # noqa: E402

HEADER = ["K", "name", "status", "evidence_top_genes", "evidence_source", "note"]
RB = "names-test"


def _table(path, rows, header=HEADER):
    path.parent.mkdir(parents=True, exist_ok=True)
    _tsv(path, header, rows)
    return path


@pytest.fixture
def rb(checkout, tmp_path, monkeypatch):
    """A Private Runbook with the Alias kid (a toy Catalog with a manual alias for K 1) and a Names table for
    t12-f3: K 0 approved, K 1 draft, K 2 rejected."""
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "data" / "single")
    meta = yaml.safe_load((cat / "catalog.yaml").read_text())
    meta["assets"]["factors"][0]["alias"] = "t12-f3-alias.tsv"
    (cat / "catalog.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    _tsv(cat / "t12-f3-alias.tsv", ["Name", "Alias"], [[1, "TAL manual"]])
    folder = checkout.parent / "ws" / "personal" / RB
    _table(folder / "names" / "kid.t12-f3.tsv", [
        [0, "Podocyte (NPHS1+)", "approved", "NPHS1 PODXL", "published", "approved 2026-11-01 by tester"],
        [1, "TAL (UMOD+)", "draft", "UMOD", "published", ""],
        [2, "Bad name", "rejected", "LRP2", "", ""]])
    (folder / "runbook.yaml").write_text(yaml.safe_dump({
        "name": RB, "title": "names test", "status": "draft", "datasets": {"kid": str(cat)},
        "names": {"kid": {"t12-f3": "names/kid.t12-f3.tsv"}}}, sort_keys=False))
    (folder / "README.md").write_text("# t\n")
    return {"folder": folder, "cat": cat, "table": folder / "names" / "kid.t12-f3.tsv"}


# ---------------------------------------------------------------- reading

def test_five_column_miniagent_table_loads(tmp_path):
    p = _table(tmp_path / "kid.t12-f3.tsv", [[0, "PT (GATM+)", "DRAFT", "GATM NAT8", ""],
                                              [1, "Immune", "Approved", "PTPRC", "one program"]],
               header=["K", "name", "status", "evidence_top_genes", "note"])
    df = N.read_table(p)
    assert list(df.columns[:6]) == list(N.COLUMNS) and list(df["status"]) == ["draft", "approved"]
    assert list(df["evidence_source"]) == ["", ""] and list(df["K"]) == [0, 1]
    assert N.applied_rows(p) == {1: ("Immune", "approved")}
    assert N.applied_rows(p, draft=True) == {0: ("PT (GATM+)", "draft"), 1: ("Immune", "approved")}


def test_bad_tables_refuse(tmp_path):
    p = _table(tmp_path / "bad.tsv", [[0, "a", "maybe", "", "", ""], [0, "b", "draft", "", "", ""],
                                       ["x", "c", "draft", "", "", ""]])
    with pytest.raises(UserFixableError) as e:
        N.read_table(p)
    msg = str(e.value)
    assert "maybe" in msg and "duplicate K 0" in msg and "'x'" in msg
    q = _table(tmp_path / "nostatus.tsv", [[0, "a"]], header=["K", "name"])
    with pytest.raises(UserFixableError, match="missing column"):
        N.read_table(q)


# ---------------------------------------------------------------- precedence

def test_precedence_and_draft_names(rb, tmp_path):
    # no Runbook: Catalog manual alias > alias_ai > K
    ds = open_dataset(str(rb["cat"]))
    assert ds.name_sources("t12-f3") == {0: ("Podocyte", "alias_ai", "draft"),
                                         1: ("TAL manual", "catalog_alias", "published"), 2: ("2", "K", None)}
    # the Runbook's approved rows beat the Catalog; draft and rejected rows do not apply
    ds = open_dataset("kid", runbook=RB)
    assert ds.factor_names() == {0: "Podocyte (NPHS1+)", 1: "TAL manual", 2: "2"}
    assert ds.name_sources()[0] == ("Podocyte (NPHS1+)", "runbook", "approved")
    s = ds.names_summary()["t12-f3"]
    assert s["source_counts"] == {"runbook": 1, "catalog_alias": 1, "K": 1} and s["draft_used"] is False
    # --draft-names applies draft rows (still never the rejected one)
    ds = open_dataset("kid", runbook=RB, draft_names=True)
    assert ds.factor_names() == {0: "Podocyte (NPHS1+)", 1: "TAL (UMOD+)", 2: "2"}
    assert ds.names_summary()["t12-f3"]["draft_used"] is True and ds.names_summary()["t12-f3"]["draft_k"] == [1]
    # --names beats the Runbook; the same status rule applies to it
    ov = _table(tmp_path / "ov.tsv", [[0, "Override zero", "approved", "", "", ""],
                                      [1, "Override one", "draft", "", "", ""], [7, "Out of range", "approved", "", "",
                                                                                ""]])
    ds = open_dataset("kid", runbook=RB, names=[f"t12_f3:{ov}"])
    assert ds.factor_names() == {0: "Override zero", 1: "TAL manual", 2: "2"}
    ds = open_dataset("kid", runbook=RB, names=[f"t12-f3:{ov}"], draft_names=True)
    assert ds.name_sources() == {0: ("Override zero", "override", "approved"),
                                 1: ("Override one", "override", "draft"), 2: ("2", "K", None)}
    # colours and layers carry the same names
    from cartoagent import layers
    assert list(ds.colors("t12-f3")["name"]) == ["Override zero", "Override one", "2"]
    assert layers.resolve(ds, "t12-f3").names[0] == "Override zero"
    with pytest.raises(UserFixableError, match="LAYER:TSV"):
        open_dataset("kid", runbook=RB, names=["no-colon"])
    with pytest.raises(UserFixableError, match="no such file"):
        open_dataset("kid", runbook=RB, names=["t12-f3:/nonexistent/x.tsv"])


def test_cell_model_key_covers_cell_layer(rb):
    _table(rb["folder"] / "names" / "kid.seg.tsv", [[0, "Glom cells", "approved", "", "", ""],
                                                    [1, "Tubule cells", "approved", "", "", ""]])
    meta = runbook.load_meta(rb["folder"])
    meta["names"]["kid"]["seg"] = "names/kid.seg.tsv"
    runbook.write_meta(rb["folder"], meta)
    ds = open_dataset("kid", runbook=RB)
    assert ds.factor_names("seg-cell") == {0: "Glom cells", 1: "Tubule cells"}
    assert ds.factor_names("seg") == {0: "Glom cells", 1: "Tubule cells"}


def test_runbook_names_map_and_sample_keys(checkout, tmp_path, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    multi = make_multi(tmp_path / "data" / "multi")
    folder = checkout.parent / "ws" / "personal" / "ms-names"
    t_all = _table(folder / "names" / "ms.t12-f3.tsv", [[0, "Shared zero", "approved", "", "", ""]])
    t_a = _table(folder / "names" / "ms.a.t12-f3.tsv", [[0, "Sample a zero", "approved", "", "", ""]])
    (folder / "runbook.yaml").write_text(yaml.safe_dump({
        "name": "ms-names", "title": "t", "datasets": {"ms": str(multi)},
        "names": {"ms": {"t12_f3": "names/ms.t12-f3.tsv"}, "ms/a": {"t12-f3": "names/ms.a.t12-f3.tsv"}}}))
    aliases, name, rb_dir, nm = D.runbook_aliases(runbook="ms-names", with_names=True)
    assert aliases == {"ms": str(multi)} and set(nm) == {"ms", "ms/a"}
    assert nm["ms"]["t12-f3"] == folder / "names" / "ms.t12-f3.tsv"            # model ids canonical
    assert len(D.runbook_aliases(runbook="ms-names")) == 3                      # the old 3-tuple stays
    assert open_dataset("ms", runbook="ms-names", sample="a").factor_names()[0] == "Sample a zero"
    assert open_dataset("ms", runbook="ms-names", sample="b").factor_names()[0] == "Shared zero"
    assert t_all.is_file() and t_a.is_file()
    # a malformed names: block is a user-fixable error
    (folder / "runbook.yaml").write_text(yaml.safe_dump({"name": "ms-names", "datasets": {"ms": str(multi)},
                                                         "names": {"ms": "names/ms.t12-f3.tsv"}}))
    with pytest.raises(UserFixableError, match="names.ms must map"):
        open_dataset("ms", runbook="ms-names", sample="a")


# ---------------------------------------------------------------- runbook check

def _errors(folder):
    return [i.message for i in runbook.check(folder).errors]


def test_runbook_check_names(rb):
    folder = rb["folder"]
    assert not [m for m in _errors(folder) if "K " in m or "names" in m], _errors(folder)
    meta = runbook.load_meta(folder)
    # K not covered
    rb["table"].write_text(rb["table"].read_text().rsplit("2\tBad name", 1)[0])
    assert any("K not covered: 2" in m for m in _errors(folder)), _errors(folder)
    # bad status and a duplicate K
    with rb["table"].open("a") as fh:
        fh.write("2\tX\tmaybe\t\t\t\n1\tY\tdraft\t\t\t\n")
    errs = _errors(folder)
    assert any("status 'maybe'" in m for m in errs) and any("duplicate K 1" in m for m in errs), errs
    # a missing file named in runbook.yaml
    meta["names"]["kid"]["seg"] = "names/kid.seg.tsv"
    runbook.write_meta(folder, meta)
    assert any("missing file names/kid.seg.tsv" in m for m in _errors(folder))
    # writer key order: names right after datasets
    keys = list(yaml.safe_load((folder / "runbook.yaml").read_text()))
    assert keys == ["name", "title", "status", "datasets", "names"], keys


def test_new_runbook_has_names(checkout, run_json):
    assert run_json("runbook", "new", "with-names")[0] == 0
    d = checkout.parent / "ws" / "personal" / "with-names"
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    assert meta["names"] == {} and (d / "names").is_dir()
    assert "cartoagent names check" in (d / "README.md").read_text()
    assert "names" in runbook.TRACKED_PARTS


# ---------------------------------------------------------------- approve / reject / check / export

def test_approve_and_reject_touch_only_their_rows(rb, run_json):
    t = rb["table"]
    _table(t, [[0, "Podocyte (NPHS1+)", "DRAFT", "NPHS1 PODXL", "published", "from top genes"],
               [1, "TAL (UMOD+)", "draft", "UMOD", "published", ""],
               [2, "Bad name", "Draft", "LRP2", "", "x"]])
    before = t.read_text().splitlines(keepends=True)
    code, p = run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester", "--note", "UMOD is TAL")
    assert code == 0, p
    after = t.read_text().splitlines(keepends=True)
    assert after[0] == before[0] and after[1] == before[1] and after[3] == before[3]     # other rows byte for byte
    f = after[2].rstrip("\n").split("\t")
    assert f[2] == "approved" and f[5].startswith("approved ") and "by Dr Tester: UMOD is TAL" in f[5]
    store = t.with_name("kid.t12-f3.labels.json")
    S = json.loads(store.read_text())
    assert S["labels"]["factor"]["1"]["label"] == "TAL (UMOD+)" and S["labels"]["factor"]["1"]["pass"] == 1
    assert S["ids"]["factor"] == ["0", "1", "2"] and len(S["build"]) == 16 and S["passes"][0]["by"] == "Dr Tester"
    # approving again or an unknown K refuses and writes nothing
    snap = t.read_text()
    assert run_json("names", "approve", str(t), "--k", "1", "--by", "x")[0] == 4
    assert run_json("names", "approve", str(t), "--k", "9", "--by", "x")[0] == 4
    assert t.read_text() == snap
    # reject: only that row; the store is not touched
    s_before = store.read_text()
    code, p = run_json("names", "reject", str(t), "--k", "2", "--by", "Dr Tester")
    assert code == 0, p
    rows = t.read_text().splitlines(keepends=True)
    assert rows[:3] == after[:3] and rows[3].split("\t")[2] == "rejected" and store.read_text() == s_before
    # --all approves every draft row left (K 0), as pass 2
    code, p = run_json("names", "approve", str(t), "--all", "--by", "Dr Tester")
    assert code == 0 and p["result"]["K"] == [0] and p["result"]["pass"] == 2, p
    assert open_dataset("kid", runbook=RB).factor_names() == {0: "Podocyte (NPHS1+)", 1: "TAL (UMOD+)", 2: "2"}
    # names check: store agrees; a store that disagrees is an error
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 0 and p["result"]["drafts"] == [] and p["result"]["tables"] == ["names/kid.t12-f3.tsv"], p
    S = json.loads(store.read_text())
    S["labels"]["factor"]["1"]["label"] = "something else"
    store.write_text(json.dumps(S))
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 4 and "labels store says 'something else'" in p["message"], p
    assert p["result"]["ok"] is False and len(p["result"]["errors"]) == 1, p        # the full lists under --json


def test_names_check_lists_drafts(rb, run_json):
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 0, p
    assert p["result"]["drafts"] == [{"table": "names/kid.t12-f3.tsv", "K": 1, "name": "TAL (UMOD+)"}]
    # K 0 is approved by hand (no names approve): a warning, not an error
    assert any("no labels store" in w["message"] for w in p["result"]["warnings"])
    code, p = run_json("names", "check")
    assert code == 4 and "--runbook" in p["message"]


def test_refitted_model_refuses(rb, run_json):
    """A labels store of another build (the model matrix changed) refuses approve and merge, and names check
    reports it."""
    t = rb["table"]
    store = t.with_name("kid.t12-f3.labels.json")
    assert run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester")[0] == 0
    old_build = json.loads(store.read_text())["build"]
    # refit: one value of the published model matrix changes
    m = rb["cat"] / "t12-f3-model.tsv"
    m.write_text(m.read_text().replace("UMOD\t0\t9\t1", "UMOD\t0\t8\t1"))
    # K 1 back to draft by hand, then approve again
    t.write_text(t.read_text().replace("TAL (UMOD+)\tapproved", "TAL (UMOD+)\tdraft"))
    snap_t, snap_s = t.read_text(), store.read_text()
    code, p = run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester")
    assert code == 4 and "not this build" in p["message"], p
    assert t.read_text() == snap_t and store.read_text() == snap_s
    assert json.loads(store.read_text())["build"] == old_build
    lf = rb["folder"] / "pass.json"
    lf.write_text(json.dumps({"factor": {"2": "x"}}))
    code, p = run_json("names", "merge", str(store), "--labels", str(lf), "--pass", "9")
    assert code == 4 and "not this build" in p["message"] and store.read_text() == snap_s, p
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 4 and any("not the current build" in e["message"] for e in p["result"]["errors"]), p
    # --no-coverage does not read the Catalog: the build is only a warning
    code, p = run_json("names", "check", "--runbook", RB, "--no-coverage")
    assert code == 0 and any("build not checked" in w["message"] for w in p["result"]["warnings"]), p


def test_rows_approved_by_hand_are_recorded(rb, run_json):
    """K 0 is approved in the table before any store exists: the first approve seeds the store with it, so
    names check stays clean; a row approved by hand later is a warning that approve can clear."""
    t = rb["table"]
    store = t.with_name("kid.t12-f3.labels.json")
    code, p = run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester")
    assert code == 0 and p["result"]["pass"] == 2, p
    S = json.loads(store.read_text())
    assert S["labels"]["factor"]["0"]["label"] == "Podocyte (NPHS1+)" and S["labels"]["factor"]["0"]["pass"] == 1
    assert S["passes"][0]["source"].startswith("existing approved rows")
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 0 and not p["result"]["warnings"], p
    # K 2 approved by hand after the store exists: a warning, and approve records it without editing the table
    t.write_text(t.read_text().replace("Bad name\trejected", "Bad name\tapproved"))
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 0 and any("not in the labels store" in w["message"] for w in p["result"]["warnings"]), p
    snap = t.read_text()
    code, p = run_json("names", "approve", str(t), "--k", "2", "--by", "Dr Tester")
    assert code == 0 and p["result"]["recorded_only"] == [2] and t.read_text() == snap, p
    assert json.loads(store.read_text())["labels"]["factor"]["2"]["label"] == "Bad name"
    code, p = run_json("names", "check", "--runbook", RB)
    assert code == 0 and not p["result"]["warnings"], p
    # approved and recorded: approving again refuses
    code, p = run_json("names", "approve", str(t), "--k", "2", "--by", "Dr Tester")
    assert code == 4 and "recorded" in p["message"], p


def _multi_with_cell_model(tmp_path):
    """make_multi plus a cell model 'seg' fitted per Sample (no multi-sample analysis_type) in each Sample."""
    multi = make_multi(tmp_path / "data" / "multi")
    for s in ("a", "b"):
        sd = multi / f"toy-multi-{s}"
        cat = yaml.safe_load((sd / "catalog.yaml").read_text())
        cat["assets"]["factors"].append({"id": "seg", "decode_id": "seg", "cells_id": "seg", "rgb": "seg-rgb.tsv",
                                         "post": "seg-pseudobulk.tsv"})
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat))
        _tsv(sd / "seg-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 1, 0], [1, 1, 0, 1, 1]])
        _tsv(sd / "seg-pseudobulk.tsv", ["gene", "0", "1"], [["NPHS1", 3, 0], ["UMOD", 1, 7 if s == "a" else 8]])
    return multi


def test_joint_model_names_are_sample_independent(checkout, tmp_path, monkeypatch, run_json):
    """A jointly fitted Model of a Multi-sample dataset: its Names table has no Sample, `names approve` does not ask
    for one, and the labels store build key is the same whichever Sample opens it (as annotate apply uses)."""
    from cartoagent import labels as L
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    multi = _multi_with_cell_model(tmp_path)
    folder = checkout.parent / "ws" / "personal" / "ms-joint"
    t = _table(folder / "names" / "ms.t12-f3.tsv", [[0, "Podocyte", "draft", "", "", ""],
                                                    [1, "TAL", "draft", "", "", ""], [2, "PT", "draft", "", "", ""]])
    (folder / "runbook.yaml").write_text(yaml.safe_dump({
        "name": "ms-joint", "title": "t", "datasets": {"ms": str(multi)},
        "names": {"ms": {"t12-f3": "names/ms.t12-f3.tsv"}}}))
    (folder / "README.md").write_text("# t\n")
    loc = N.locate(t)
    assert loc["sample"] is None and N.is_joint(N.open_located(loc), "t12-f3")
    code, p = run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester")
    assert code == 0, p
    build = json.loads(t.with_name("ms.t12-f3.labels.json").read_text())["build"]
    for s in ("a", "b"):
        assert L.build_key(open_dataset(str(multi / "multi-catalog.yaml"), sample=s), "t12-f3") == build
    code, p = run_json("names", "check", "--runbook", "ms-joint")
    assert code == 0, p


def test_per_sample_model_names_keep_the_sample(checkout, tmp_path, monkeypatch, run_json):
    """A cell model fitted per Sample: its table is per Sample, its build key differs between Samples, and a table
    without a Sample exits 4 instead of asking which Sample (exit 3)."""
    from cartoagent import labels as L
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    multi = _multi_with_cell_model(tmp_path)
    folder = checkout.parent / "ws" / "personal" / "ms-cells"
    t_a = _table(folder / "names" / "ms.a.seg.tsv", [[0, "Glom", "draft", "", "", ""], [1, "Tub", "draft", "", "", ""]])
    t_x = _table(folder / "names" / "ms.seg.tsv", [[0, "Glom", "draft", "", "", ""], [1, "Tub", "draft", "", "", ""]])
    (folder / "runbook.yaml").write_text(yaml.safe_dump({
        "name": "ms-cells", "title": "t", "datasets": {"ms": str(multi)},
        "names": {"ms/a": {"seg": "names/ms.a.seg.tsv"}, "ms": {"seg": "names/ms.seg.tsv"}}}))
    (folder / "README.md").write_text("# t\n")
    ds_a = open_dataset(str(multi / "multi-catalog.yaml"), sample="a")
    ds_b = open_dataset(str(multi / "multi-catalog.yaml"), sample="b")
    assert not N.is_joint(ds_a, "seg") and N.is_joint(ds_a, "t12-f3")
    assert L.build_key(ds_a, "seg") != L.build_key(ds_b, "seg")
    code, p = run_json("names", "approve", str(t_a), "--k", "0", "--by", "Dr Tester")
    assert code == 0, p
    assert json.loads(t_a.with_name("ms.a.seg.labels.json").read_text())["build"] == L.build_key(ds_a, "seg")
    code, p = run_json("names", "approve", str(t_x), "--k", "0", "--by", "Dr Tester")
    assert code == 4 and "fitted per Sample" in p["message"], p


def test_crlf_table_kept_byte_for_byte(rb, run_json):
    t = rb["table"]
    t.write_bytes(t.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    before = t.read_bytes().split(b"\r\n")
    assert run_json("names", "approve", str(t), "--k", "1", "--by", "Dr Tester", "--no-store")[0] == 0
    raw = t.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")              # every line still ends in CRLF
    after = raw.split(b"\r\n")
    assert len(after) == len(before) and after[:2] == before[:2] and after[3:] == before[3:]
    assert b"\tapproved\t" in after[2]
    N.propose(t, {7: "Seven"})
    assert t.read_bytes().endswith(b"7\tSeven\tdraft\t\t\t\r\n") and b"\n" not in t.read_bytes().replace(b"\r\n", b"")


def test_export_formats(rb, tmp_path, run_json):
    t = rb["table"]
    out = tmp_path / "x" / "alias.tsv"
    code, p = run_json("names", "export", str(t), "--format", "cartoscope-alias", "-o", str(out))
    assert code == 0 and p["result"]["left_out"] == [1, 2], p
    assert out.read_text() == "index\talias\n0\tPodocyte (NPHS1+)\n"
    code, p = run_json("names", "export", str(t), "--format", "cartloader-alias", "-o", str(out), "--draft")
    assert code == 0 and p["result"]["draft_rows"] == [1]
    assert out.read_text() == "Name\tAlias\n0\tPodocyte (NPHS1+)\n1\tTAL (UMOD+)\n"
    assert run_json("names", "export", str(t), "--format", "nope", "-o", str(out))[0] == 2


def test_propose_keeps_approved_rows(rb):
    t = rb["table"]
    line0 = t.read_text().splitlines()[1]
    res = N.propose(t, {0: "New zero", 1: {"name": "TAL v2", "evidence_top_genes": "UMOD SLC12A1"}, 5: "Five"},
                    source="annotate", today="2026-11-04")
    assert res == {"added": [5], "updated": [1], "kept": [0]}
    df = N.read_table(t)
    assert df.loc[df.K == 0, "name"].item() == "Podocyte (NPHS1+)"
    assert "proposed 2026-11-04 by annotate: New zero" in df.loc[df.K == 0, "note"].item()
    assert df.loc[df.K == 1, "name"].item() == "TAL v2" and df.loc[df.K == 5, "status"].item() == "draft"
    assert t.read_text().splitlines()[1] != line0          # only the note grew
    new = rb["folder"] / "names" / "fresh.tsv"
    assert N.propose(new, {0: "a"})["added"] == [0] and N.read_table(new).status.tolist() == ["draft"]


# ---------------------------------------------------------------- commands show the names

def test_info_factors_and_show(rb, run_json, tmp_path):
    code, p = run_json("info", "kid", "--runbook", RB, "--factors")
    assert code == 0, p
    rows = {r["K"]: r for r in p["result"]["factors"]["rows"]}
    assert (rows[0]["name"], rows[0]["source"], rows[0]["status"]) == ("Podocyte (NPHS1+)", "runbook", "approved")
    assert (rows[1]["source"], rows[2]["source"]) == ("catalog_alias", "K")
    assert p["names"]["kid"]["t12-f3"]["source_counts"]["runbook"] == 1
    code, p = run_json("info", "kid", "--runbook", RB, "--factors", "--draft-names")
    assert code == 0 and p["result"]["factors"]["rows"][1]["name"] == "TAL (UMOD+)"
    assert p["names"]["kid"]["t12-f3"]["draft_used"] is True
    assert any("draft names" in w for w in p["warnings"])
    ov = _table(tmp_path / "ov.tsv", [[2, "Two by override", "approved", "", "", ""]])
    code, p = run_json("names", "show", "kid", "--runbook", RB, "--names", f"t12-f3:{ov}")
    assert code == 0, p
    r = {x["K"]: x for x in p["result"]["rows"]}
    assert r[2] == {"K": 2, "name": "Two by override", "source": "override", "status": "approved",
                    "catalog_alias": None, "ai_alias": None}
    assert r[1]["catalog_alias"] == "TAL manual" and r[0]["ai_alias"] == "Podocyte"
    assert p["result"]["table"].endswith("names/kid.t12-f3.tsv")
