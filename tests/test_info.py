"""`cartoagent info` and `cartoagent datasets` through the CLI (synthetic Catalogs; network tests marked)."""

import pytest
import yaml

from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)


def test_info_local(run_json, store):
    code, p = run_json("info", str(store["single"]))
    assert code == 0, p
    r = p["result"]
    assert r["name"] == "toy-single" and r["model"] == "t12-f3" and r["n_genes"] == 2
    assert [(m["id"], m["kind"], m["n_factors"]) for m in r["models"]] == [("t12-f3", "lda", 3), ("seg", "cell", 2)]
    assert r["layers"] == ["t12-f3", "seg", "seg-cell"] and r["bbox"] == [0.0, 0.0, 100.0, 50.0]
    assert r["assets"]["rasters"] == ["sge", "dapi", "t12-f3"]


def test_info_option_form_and_genes(run_json, store):
    code, p = run_json("info", "-d", "toy-single", "-g", "UMOD,UMDO")
    assert code == 0
    genes = {g["gene"]: g for g in p["result"]["genes"]}
    assert genes["UMOD"]["in_panel"] and genes["UMOD"]["bin"] == 2
    assert not genes["UMDO"]["in_panel"] and genes["UMDO"]["suggest"] == ["UMOD"]


def test_info_factors(run_json, store):
    code, p = run_json("info", "toy-single", "--factors")
    assert code == 0
    rows = p["result"]["factors"]["rows"]
    assert [r["name"] for r in rows] == ["Podocyte", "ThickAscendingLimb", "2"] and rows[0]["hex"].lower() == "#ff0000"


def test_info_multi_lists_samples(run_json, store):
    code, p = run_json("info", "toy-multi")
    assert code == 0 and p["result"] == {"name": "toy-multi", "samples": ["a", "b"], "sample": None}
    code, p = run_json("info", "toy-multi", "--sample", "b")
    assert code == 0 and p["result"]["sample_id"] == "toy-multi-b"
    assert p["result"]["multi_sample_dataset"]["id"] == "toy-multi"


def test_ambiguous_exit_3_with_choices(run_json, store):
    code, p = run_json("info", "toy-coll")                    # a Collection: pick a member
    assert code == 3 and p["choices"] == ["toy-single"]
    from cartoagent import dataset as D
    ds = D.open_dataset("toy-single")
    ds.model = None
    with pytest.raises(D.AmbiguousError) as e:                 # several models: --model
        ds.entry()
    assert e.value.exit_code == 3


def test_info_errors(run_json, store, env):
    code, p = run_json("info", "toy-singel")
    assert code == 4 and "did you mean toy-single" in p["message"]
    code, p = run_json("info")
    assert code == 2
    code, p = run_json("info", "toy-multi", "--sample", "zzz")
    assert code == 4


def test_info_runbook_alias(run_json, store, checkout):
    folder = checkout.parent / "ws" / "personal" / "rb-info"
    folder.mkdir(parents=True)
    (folder / "runbook.yaml").write_text(yaml.safe_dump({"name": "rb-info", "datasets": {"m": "toy-multi"}}))
    code, p = run_json("info", "m", "--runbook", "rb-info")
    assert code == 0 and p["result"]["samples"] == ["a", "b"]
    code, p = run_json("info", "m", "--runbook", "rb-info", "-s", "a")
    assert code == 0 and p["result"]["alias"] == "m" and p["result"]["id"] == "toy-multi"


def test_datasets_commands(run_json, store):
    code, p = run_json("datasets", "search", "kidney", "--multisample")
    assert code == 0 and [r["id"] for r in p["result"]["rows"]] == ["toy-multi-a", "toy-multi-b"]
    assert p["result"]["rows"][0]["N"] == {"n_count": 30.0, "n_genes": 2.0}
    code, p = run_json("datasets", "search", "--limit", "1")
    assert p["result"]["n_matches"] == 3 and len(p["result"]["rows"]) == 1
    code, p = run_json("datasets", "show", "toy-multi-b")
    assert code == 0 and p["result"]["parent"]["sample"] == "b"
    assert p["result"]["catalog"].endswith("toy-multi-b/catalog.yaml")
    code, p = run_json("datasets", "show", "toy-multi")
    assert p["result"]["kind"] == "multisample" and p["result"]["members"] == ["toy-multi-a", "toy-multi-b"]
    code, p = run_json("datasets", "show", "nope")
    assert code == 4
    code, p = run_json("datasets", "collections", "--no-multisample")
    assert code == 0 and [r["id"] for r in p["result"]["rows"]] == ["toy-coll"]


@pytest.mark.network
def test_network_info(run_json, env):
    code, p = run_json("info", "xenium-human-kidney-igan-healthy-multisample-20260717", "-s", "igan")
    assert code == 0 and "t12-f48" in [m["id"] for m in p["result"]["models"]]
    code, p = run_json("info", "xenium-human-kidney-igan-bull2024-20260516")
    assert code == 0 and "t12-f48" in [m["id"] for m in p["result"]["models"]]
