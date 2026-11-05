"""Labels store (cartoagent.labels): merge passes, independent checks, notes, build keys and refusals.

Ported from carto-ops tests/test_annotview.py (test_merge, test_notes and the build-refusal parts of test_refusals)
onto a synthetic store; the build key is taken from a toy Catalog."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_dataset import make_single  # noqa: E402

from cartoagent import labels as L  # noqa: E402
from cartoagent.dataset import open_dataset  # noqa: E402
from cartoagent.errors import UserFixableError  # noqa: E402

BUILD = "b0b0b0b0b0b0b0b0"


def refuses(fn, *needles):
    with pytest.raises(UserFixableError) as e:
        fn()
    for n in needles:
        assert n in str(e.value), (n, str(e.value))


@pytest.fixture
def store(tmp_path):
    p = tmp_path / "names" / "syn.t12-f5.labels.json"
    L.init(p, BUILD, {"factor": range(5), "region_tree": range(24), "domain": range(3)}, name="syn")
    return p


def _load(p):
    return json.loads(Path(p).read_text())


def test_merge(store, tmp_path, run_json):
    first = {"name": "syn", "build": BUILD,
             "labels": {"region_tree": {"3": "tissue three",
                                        "5": {"label": "tissue five", "confidence": "low", "evidence": "genes"}},
                        "factor": {"2": "strip program"}, "domain": {"0": "strip"}}}
    cov = L.merge(store, first, 1)
    assert cov["region_tree"] == "2 / 24", cov
    e3 = _load(store)["labels"]["region_tree"]["3"]
    assert e3["label"] == "tissue three" and e3["pass"] == 1 and e3["stale"] is False, e3
    L.merge(store, {"region_tree": {"3": "tissue three, revised"}}, 2)
    e3 = _load(store)["labels"]["region_tree"]["3"]
    assert e3["label"] == "tissue three, revised" and e3["prev"] == "tissue three" and e3["pass"] == 2, e3
    assert [(h["pass"], h["label"]) for h in e3["history"]] == [(1, "tissue three"), (2, "tissue three, revised")]
    # an independent check is recorded beside the label and never replaces it
    L.merge(store, {"region_tree": {"3": {"label": "another reading", "evidence": "blind"}}}, 1, independent=True)
    e3 = _load(store)["labels"]["region_tree"]["3"]
    assert e3["label"] == "tissue three, revised" and e3["pass"] == 2 and len(e3["history"]) == 2, e3
    assert e3["checks"] == [{"pass": 1, "label": "another reading", "confidence": "", "evidence": "blind"}], e3
    before = store.read_text()
    refuses(lambda: L.merge(store, {"region_tree": {"99": "x"}}, 3), "unknown ids", "99")
    refuses(lambda: L.merge(store, {"region_nope": {"3": "x"}}, 3), "unknown kind")
    refuses(lambda: L.merge(store, {"factor": {"2": "  "}}, 3), "empty")
    refuses(lambda: L.merge(store, {"name": "syn", "build": "0000", "labels": {"factor": {"2": "x"}}}, 3), "build")
    refuses(lambda: L.merge(store, {"name": "other", "labels": {"factor": {"2": "x"}}}, 3), "name")
    refuses(lambda: L.merge(store, {"factor": {"2": "x"}}, 0), "pass")
    refuses(lambda: L.merge(store, {"factor": {"2": "x"}}, 2), "does not increase", "use 3")      # pass 2 exists
    refuses(lambda: L.merge(store, {"factor": {"2": "x"}}, 1, independent=True), "does not increase")
    assert store.read_text() == before, "a refused merge wrote the labels store"
    # the CLI: names merge
    lf = tmp_path / "pass3.json"
    lf.write_text(json.dumps({"name": "syn", "build": BUILD, "labels": {"factor": {"3": "factor three"}}}))
    # (a store outside a Runbook: its Dataset cannot be opened, so the build check is off by hand)
    code, p = run_json("names", "merge", str(store), "--labels", str(lf), "--pass", "3", "--by", "reviewer")
    assert code == 4 and "not an Alias" in p["message"], p
    code, p = run_json("names", "merge", str(store), "--labels", str(lf), "--pass", "3", "--by", "reviewer",
                       "--no-build-check")
    assert code == 0 and p["result"]["coverage"]["factor"] == "2 / 5", p
    S = _load(store)
    assert S["labels"]["factor"]["3"]["label"] == "factor three"
    assert S["labels"]["factor"]["3"]["history"][-1]["by"] == "reviewer"
    assert [x["pass"] for x in S["passes"] if not x["independent"]] == [1, 2, 3]
    code, p = run_json("names", "merge", str(store), "--labels", str(lf), "--pass", "3", "--no-build-check")
    assert code == 4 and "does not increase" in p["message"]
    refuses(lambda: L.merge(store, {"factor": {"4": "x"}}, 4, build="another"), "not the current build")
    # the same build keeps the labels; another build refuses while labels are held
    assert L.load(store, build=BUILD)["labels"]["region_tree"]["3"]["label"] == "tissue three, revised"
    refuses(lambda: L.load(store, build="another"), "not this build")
    refuses(lambda: L.init(store, "another", {"factor": range(5)}), "not this build")
    # independent checks alone are tied to ids too: a checks-only store of another build refuses as well
    only = {"name": "syn", "build": "another", "ids": {"region_tree": ["3"]}, "labels": {"region_tree": {"3": {
        "checks": [{"pass": 1, "label": "x", "confidence": "", "evidence": ""}]}}}}
    other = tmp_path / "only.labels.json"
    other.write_text(json.dumps(only))
    refuses(lambda: L.load(other, build=BUILD), "not this build")
    # an empty store of another build is simply re-keyed
    empty = tmp_path / "empty.labels.json"
    empty.write_text(json.dumps({"name": "e", "build": "old", "labels": {}}))
    assert L.load(empty, build=BUILD)["build"] == BUILD


def test_notes(store):
    """merge_notes: the later t wins per entry, an older one is ignored, refusals write nothing; merge takes a
    notes file's labels as a pass."""
    from cartoagent.names import notes_path
    L.merge(store, {"region_tree": {"3": "tissue three"}}, 1)
    np_ = notes_path(store)

    def note(lab, t, com=""):
        return {"label": lab, "comment": com, "t": t}

    def body(notes, build=BUILD):
        return {"name": "syn", "build": build, "notes": notes}
    L.merge_notes(store, body({"region_tree": {"3": note("mine", "2026-10-17T10:00:00.000Z", "why")}}))
    L.merge_notes(store, body({"region_tree": {"3": note("older", "2026-10-17T09:00:00.000Z"),
                                               "5": note("five", "2026-10-17T09:00:00.000Z")}}))
    N = _load(np_)["notes"]["region_tree"]
    assert N["3"] == note("mine", "2026-10-17T10:00:00.000Z", "why") and N["5"]["label"] == "five", N
    before = np_.read_text()
    refuses(lambda: L.merge_notes(store, body({"region_tree": {"3": note("x", "t")}}, build="0000")), "build")
    refuses(lambda: L.merge_notes(store, body({"region_tree": {"99": note("x", "t")}})), "unknown id")
    refuses(lambda: L.merge_notes(store, body({"region_nope": {"3": note("x", "t")}})), "unknown kind")
    refuses(lambda: L.merge_notes(store, body({"factor": {"2": {"label": "x"}}})), "t required")
    refuses(lambda: L.merge_notes(store, body({"factor": {"2": dict(note("x", "t"), extra=1)}})), "t required")
    refuses(lambda: L.merge_notes(store, body({"factor": {"2": note("x" * (L.NOTE_MAX + 1), "t")}})), "chars")
    for bad_t in ("~", "", "yesterday", "2026-10-17"):                  # t must be a date and time
        refuses(lambda: L.merge_notes(store, body({"factor": {"2": note("x", bad_t)}})), "ISO 8601")
    assert np_.read_text() == before, "a refused notes merge wrote the file"
    # times compare as UTC, not as text: 13:30+02:00 is 11:30Z, older than a 12:00Z edit
    L.merge_notes(store, body({"factor": {"4": note("noon", "2026-10-17T12:00:00.000Z")}}))
    L.merge_notes(store, body({"factor": {"4": note("offset", "2026-10-17T13:30:00+02:00")}}))
    assert _load(np_)["notes"]["factor"]["4"]["label"] == "noon"
    # a notes file that is not a notes document refuses
    good = np_.read_text()
    np_.write_text("[]")
    refuses(lambda: L.merge_notes(store, body({"factor": {"2": note("y", "2026-10-17T12:00:00Z")}})), "not a notes")
    np_.write_text(good)
    # a notes file merges as a pass
    L.merge(store, str(np_), 2)
    S = _load(store)["labels"]
    assert S["region_tree"]["5"]["label"] == "five" and S["region_tree"]["3"]["label"] == "mine"
    assert S["region_tree"]["3"]["prev"] == "tissue three" and S["factor"]["4"]["label"] == "noon"


def test_strict_dump_refuses_non_finite(tmp_path):
    import numpy as np
    p = tmp_path / "nan.json"
    refuses(lambda: L._dump(p, {"a": [1.0, float("nan")]}), "$.a[1]", "not finite")
    refuses(lambda: L._dump(p, {"b": np.float32("inf")}), "not finite")
    assert not p.exists() and not list(tmp_path.glob("nan.json.tmp*"))
    L._dump(p, {"c": np.int64(3), "d": {1, 2}})
    assert json.loads(p.read_text()) == {"c": 3, "d": [1, 2]}


def test_build_key_from_toy_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    cat = make_single(tmp_path / "single")
    ds = open_dataset(str(cat))
    a = L.build_key(ds, "t12-f3")
    assert len(a) == 16 and a == L.build_key(open_dataset(str(cat)), "t12_f3")       # same inputs, same key
    assert L.build_key(ds, "seg-cell") == L.build_key(ds, "seg") != a                 # '-cell' is the same model
    # a refit (one value of the model matrix changed) gives another key
    m = cat / "t12-f3-model.tsv"
    m.write_text(m.read_text().replace("NPHS1\t5", "NPHS1\t6"))
    b = L.build_key(open_dataset(str(cat)), "t12-f3")
    assert b != a, "a refit kept the build key"
    # another Dataset id with the same files: another key
    cat2 = make_single(tmp_path / "single2", id_="toy-other")
    m2 = cat2 / "t12-f3-model.tsv"
    m2.write_text(m.read_text())
    assert L.build_key(open_dataset(str(cat2)), "t12-f3") != b


def test_partitions_and_stale(tmp_path, store):
    part = tmp_path / "regions.geojson"
    part.write_text('{"type": "FeatureCollection", "features": []}')
    k1 = L.partition_key(part)
    L.init(store, BUILD, {"region_peel": range(4)}, partitions={"peel": k1})
    L.merge(store, {"region_peel": {"1": "cortex"}}, 1)
    part.write_text('{"type": "FeatureCollection", "features": [1]}')
    k2 = L.partition_key(part)
    assert k2 != k1
    refuses(lambda: L.init(store, BUILD, {"region_peel": range(4)}, partitions={"peel": k2}), "partition")
    refuses(lambda: L.init(store, BUILD, {"cluster": range(4)}), "unknown kind")
    # stale: marked, then cleared by a later pass that sets the label
    assert L.mark_stale(store, "region_peel", [1], reason="split") == ["1"]
    assert _load(store)["labels"]["region_peel"]["1"]["stale"] is True
    refuses(lambda: L.mark_stale(store, "region_peel", [9]), "unknown ids")
    L.merge(store, {"region_peel": {"1": "outer cortex"}}, 2)
    e = _load(store)["labels"]["region_peel"]["1"]
    assert e["stale"] is False and e["prev"] == "cortex"
    assert L.current(L.load(store), "region_peel") == {"1": "outer cortex"}
    assert L.next_pass(L.load(store)) == 3 and L.next_pass(L.load(store), independent=True) == 1
