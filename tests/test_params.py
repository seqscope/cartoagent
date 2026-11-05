"""Parameter files (cartoagent/params.py, `cartoagent params`): load and merge, carto-ops profile directories read
unchanged, the exit-4 refusal naming module.key and the flag, flag > file > default precedence, UNMEASURED, malformed
files refused, the --json 'gates' list, and `params init` marking every value INHERITED.

Ported in part from carto-ops tests/test_profiles.py (load, merge, missing value, UNMEASURED, malformed fragments)."""

import argparse
import copy
import json
import pickle
import shutil
from pathlib import Path

import pytest
import yaml

from cartoagent import cli, params as PM
from cartoagent.errors import UserFixableError

CARTOOPS_PROFILES = Path("/Users/hmkang/code/working/carto-agents/carto-ops/data/profiles")

KIT = {"band_min": {"value": 20, "provenance": "INHERITED: ficture2 domain_kit default", "source": "cartoops/kit.py:176"},
       "_comment": "comment keys are not loaded"}
QC = {"tech_genes": {"value": ["Gm42418", "AY036118"], "provenance": "DRAFT", "source": "cartoops/qc_checks.py",
                     "note": "pup / MOSTA artefact genes"}}


def write(d, fn, obj_or_text):
    p = Path(d) / fn
    p.write_text(obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text))
    return p


@pytest.fixture
def frag_dir(tmp_path):
    d = tmp_path / "profile"
    d.mkdir()
    write(d, "kit.json", KIT)
    write(d, "qc_checks.json", QC)
    write(d, "README.md", "not a fragment")
    return d


@pytest.fixture
def yaml_file(tmp_path):
    p = tmp_path / "params.yaml"
    p.write_text(
        "_comment: top-level comment\n"
        "sections:\n"
        "  min_count: 20\n"
        "  merge_gap_um:\n"
        "    value: 150\n"
        "    class: tuned\n"
        "    source: tuned on sample A\n"
        "    note: three sections\n"
        "  _note: comment key\n"
        "kit:\n"
        "  band_min: {value: 30, class: RULING, source: user 2026-11-04}\n"
        "  extra: {value: {a: 1}, provenance: 'CONVENTION: an object value', source: here}\n")
    return p


# ---------------------------------------------------------------- load and merge

def test_load_fragment_dir_and_merge(frag_dir):
    P = PM.load(str(frag_dir))
    assert P.modules() == ["kit", "qc_checks"]
    assert P.keys("kit") == ["band_min"], "comment key loaded"
    assert P.get("kit", "band_min") == 20
    assert P.get("qc_checks", "tech_genes") == ["Gm42418", "AY036118"]
    e = P.entry("kit", "band_min")
    assert e["class"] == "INHERITED" and e["source"] == "cartoops/kit.py:176"
    assert e["provenance"] == "INHERITED: ficture2 domain_kit default" and e["file"] == str(frag_dir)
    assert P.entry("qc_checks", "tech_genes")["note"] == "pup / MOSTA artefact genes"
    assert P.has("kit", "band_min") and not P.has("kit", "gap_ratio") and not P.has("peel", "bar")
    assert P.values(["kit"]) == {"kit": {"band_min": 20}}


def test_load_yaml_file(yaml_file):
    P = PM.load(yaml_file)
    assert P.get("sections", "min_count") == 20
    e = P.entry("sections", "min_count")
    assert e["class"] == "DECLARED" and e["source"] == str(yaml_file), "a bare value is DECLARED, sourced to the file"
    assert P.entry("sections", "merge_gap_um")["class"] == "TUNED", "class is case-insensitive"
    assert P.keys("sections") == ["merge_gap_um", "min_count"]
    assert P.get("kit", "extra") == {"a": 1}
    assert P.entry("kit", "extra")["class"] == "CONVENTION"
    assert "_comment" not in P.modules()


def test_json_file_and_later_file_wins(tmp_path, yaml_file, frag_dir):
    j = write(tmp_path, "over.json", {"kit": {"band_min": {"value": 40, "class": "DRAFT", "source": "me"}}})
    P = PM.load([str(frag_dir), str(yaml_file), str(j)])
    assert P.files == [str(frag_dir), str(yaml_file), str(j)]
    assert P.get("kit", "band_min") == 40 and P.entry("kit", "band_min")["file"] == str(j)
    assert P.get("qc_checks", "tech_genes") == ["Gm42418", "AY036118"], "merge is per value, not per module"
    assert PM.load([str(j), str(frag_dir)]).get("kit", "band_min") == 20


def test_relative_path_against_base_dir(tmp_path, monkeypatch, yaml_file):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert PM.load("params.yaml", base_dir=tmp_path).get("sections", "min_count") == 20
    with pytest.raises(PM.ParamsError, match="not found"):
        PM.load("params.yaml")


@pytest.mark.parametrize("name", ["pup_xenium5k", "mosta_stereoseq"])
def test_reads_a_copy_of_a_cartoops_profile_unchanged(tmp_path, name):
    src = CARTOOPS_PROFILES / name
    if not src.is_dir():
        pytest.skip("carto-ops checkout not present")
    dst = tmp_path / name
    shutil.copytree(src, dst)
    before = {p.name: p.read_bytes() for p in dst.iterdir()}
    P = PM.load(str(dst))
    assert "_meta" in P.modules() and "kit" in P.modules()
    assert P.get("_meta", "lattice_um") == 18 and P.entry("_meta", "lattice_um")["class"] == "DECLARED"
    n_json = sum(1 for p in dst.iterdir() if p.suffix == ".json")
    assert len(P.modules()) == n_json
    for r in P.rows():
        assert r["class"] in PM.CLASSES and r["source"]
    assert {p.name: p.read_bytes() for p in dst.iterdir()} == before, "reading changed the directory"


# ---------------------------------------------------------------- missing values, precedence, UNMEASURED

def test_missing_required_exits_4_naming_key_and_flag(frag_dir):
    P = PM.load(str(frag_dir))
    with pytest.raises(PM.ParamsRequired) as ei:
        P.get("kit", "gap_ratio", flag="--gap-ratio")
    e = ei.value
    assert isinstance(e, UserFixableError) and e.exit_code == 4
    assert "kit.gap_ratio" in str(e) and "--gap-ratio" in str(e) and str(frag_dir) in str(e)
    assert (e.module, e.key, e.flag) == ("kit", "gap_ratio", "--gap-ratio")
    e2 = pickle.loads(pickle.dumps(e))              # a worker's refusal reaches the parent intact
    assert type(e2) is PM.ParamsRequired and str(e2) == str(e)
    with pytest.raises(PM.ParamsRequired, match=r"peel\.bar.*none was given"):
        PM.Params.none().get("peel", "bar")


def test_flag_precedence():
    ns = argparse.Namespace(band_min=None, gap=7.5, params=[])
    P = PM.Params(args=ns, data={"kit": {"band_min": {"value": 20, "class": "TUNED", "source": "s", "file": "f"},
                                         "gap_ratio": {"value": 5.0, "class": "TUNED", "source": "s", "file": "f"}}})
    assert P.get("kit", "band_min", flag="--band-min") == 20             # flag not given -> file
    assert P.get("kit", "gap_ratio", flag="--gap-ratio", dest="gap") == 7.5   # flag wins over file
    assert P.get("kit", "x", flag=("--x", 3)) == 3                        # (name, value) pair
    assert P.get("kit", "y", flag=("--y", None), default=2, provenance="PHYSICAL: lattice") == 2
    rep = {(r["module"], r["key"]): r for r in P.report()}
    assert rep[("kit", "band_min")]["origin"] == "params-file" and rep[("kit", "band_min")]["class"] == "TUNED"
    assert rep[("kit", "gap_ratio")]["origin"] == "flag" and rep[("kit", "gap_ratio")]["source"] == "command line --gap-ratio"
    assert rep[("kit", "y")]["origin"] == "default" and rep[("kit", "y")]["class"] == "PHYSICAL"


def test_code_default_needs_a_class_and_never_tuned():
    P = PM.Params.none()
    with pytest.raises(ValueError, match="provenance"):
        P.get("kit", "band_min", default=20)
    with pytest.raises(ValueError, match="TUNED"):
        P.get("kit", "band_min", default=20, provenance="TUNED: on the pup")


def test_unmeasured_default(frag_dir):
    P = PM.load(str(frag_dir))
    v = P.get("qc_checks", "mito_regex", default=PM.UNMEASURED)
    assert PM.is_unmeasured(v) and v is PM.UNMEASURED and str(v) == "UNMEASURED"
    assert P.get("kit", "band_min", default=PM.UNMEASURED) == 20, "a declared value wins over the default"
    for other in (None, 0, False, [], "", "UNMEASURED"):
        assert not PM.is_unmeasured(other) and v != other
    with pytest.raises(TypeError):
        bool(v)
    assert copy.copy(v) is v and copy.deepcopy(v) is v and pickle.loads(pickle.dumps(v)) is v
    rep = [r for r in P.report() if r["key"] == "mito_regex"][0]
    assert rep["value"] == "UNMEASURED" and rep["origin"] == "unmeasured"
    json.dumps(P.report(), allow_nan=False)


def test_returns_copies(frag_dir):
    P = PM.load(str(frag_dir))
    P.get("qc_checks", "tech_genes").append("Mki67")
    P.entry("qc_checks", "tech_genes")["value"].append("Malat1")
    P.to_dict()["qc_checks"]["tech_genes"]["value"].clear()
    assert P.get("qc_checks", "tech_genes") == ["Gm42418", "AY036118"]


# ---------------------------------------------------------------- malformed input

FRAGMENT_BAD = {
    "dup key": '{"a": {"value": 1, "provenance": "DRAFT", "source": "x"}, '
               '"a": {"value": 2, "provenance": "DRAFT", "source": "x"}}',
    "unknown field": {"a": {"value": 1, "provenance": "DRAFT", "source": "x", "vlaue": 2}},
    "missing provenance": {"a": {"value": 1, "source": "x"}},
    "missing source": {"a": {"value": 1, "provenance": "DRAFT"}},
    "missing value": {"a": {"provenance": "DRAFT", "source": "x"}},
    "unclassed provenance": {"a": {"value": 1, "provenance": "set by me", "source": "x"}},
    "empty source": {"a": {"value": 1, "provenance": "RULING", "source": " "}},
    "bare value": {"a": 1},
    "not an object": "[1, 2]",
    "bad json": "{",
    "NaN value": '{"a": {"value": NaN, "provenance": "DRAFT", "source": "x"}}',
    "Infinity in a list": '{"a": {"value": [1, Infinity], "provenance": "DRAFT", "source": "x"}}',
    "class field (carto-ops refused it)": {"a": {"value": 1, "class": "DRAFT", "source": "x"}},
    "class beside provenance": {"a": {"value": 1, "class": "DRAFT", "provenance": "DRAFT", "source": "x"}},
}


@pytest.mark.parametrize("label", sorted(FRAGMENT_BAD))
def test_malformed_fragment_refused(tmp_path, label):
    write(tmp_path, "kit.json", FRAGMENT_BAD[label])
    with pytest.raises(PM.ParamsError, match="kit.json") as ei:
        PM.load(str(tmp_path))
    assert ei.value.exit_code == 4


def test_fragment_name_and_missing_dir(tmp_path):
    write(tmp_path, "kit-v2.json", {})
    with pytest.raises(PM.ParamsError, match="identifier"):
        PM.load(str(tmp_path))
    with pytest.raises(PM.ParamsError, match="not found"):
        PM.load(str(tmp_path / "missing_dir"))


@pytest.mark.parametrize("cls", PM.CLASSES)
def test_every_class_accepted(tmp_path, cls):
    write(tmp_path, "kit.json", {"a": {"value": 1, "provenance": f"{cls.lower()}: on X", "source": "x"}})
    assert PM.load(str(tmp_path)).entry("kit", "a")["class"] == cls


YAML_BAD = {
    "dup key": "kit:\n  a: 1\n  a: 2\n",
    "unknown class": "kit:\n  a: {value: 1, class: GUESSED, source: x}\n",
    "missing class": "kit:\n  a: {value: 1, source: x}\n",
    "missing source": "kit:\n  a: {value: 1, class: DRAFT}\n",
    "typo field": "kit:\n  a: {vlaue: 1, class: DRAFT, source: x}\n",
    "nan": "kit:\n  a: .nan\n",
    "inf in list": "kit:\n  a: [1, .inf]\n",
    "module not mapping": "kit: 3\n",
    "not a mapping": "- 1\n- 2\n",
    "bad yaml": "kit: [1,\n",
    "bad module name": "kit-v2:\n  a: 1\n",
    "class and provenance disagree": "kit:\n  a: {value: 1, class: DRAFT, provenance: 'TUNED: x', source: x}\n",
    "provenance without class word beside class": "kit:\n  a: {value: 1, class: DRAFT, provenance: 'set by me', source: x}\n",
}


@pytest.mark.parametrize("label", sorted(YAML_BAD))
def test_malformed_yaml_refused(tmp_path, label):
    p = write(tmp_path, "p.yaml", YAML_BAD[label])
    with pytest.raises(PM.ParamsError, match="p.yaml"):
        PM.load(str(p))


def test_class_and_provenance_that_agree(tmp_path):
    p = write(tmp_path, "p.yaml", "kit:\n  a: {value: 1, class: tuned, provenance: 'TUNED: on X', source: x}\n")
    e = PM.load(str(p)).entry("kit", "a")
    assert e["class"] == "TUNED" and e["provenance"] == "TUNED: on X"


def test_provenance_and_note_kept_apart(frag_dir):
    P = PM.load(str(frag_dir))
    rows = {r["key"]: r for r in P.rows()}
    assert rows["tech_genes"]["provenance"] == "DRAFT" and rows["tech_genes"]["note"] == "pup / MOSTA artefact genes"
    assert rows["band_min"]["provenance"] == "INHERITED: ficture2 domain_kit default" and rows["band_min"]["note"] == ""
    P.get("qc_checks", "tech_genes")
    P.get("kit", "band_min")
    P.get("kit", "rings", default=1, provenance="PHYSICAL: first ring")
    rep = {r["key"]: r for r in P.report()}
    assert rep["tech_genes"]["note"] == "pup / MOSTA artefact genes" and rep["tech_genes"]["provenance"] == "DRAFT"
    assert rep["band_min"]["provenance"] == "INHERITED: ficture2 domain_kit default" and "note" not in rep["band_min"]
    assert rep["rings"]["provenance"] == "PHYSICAL: first ring"


def test_provenance_text():
    assert PM.provenance_text("TUNED: on sample A") == "on sample A"
    assert PM.provenance_text("declared") == "" and PM.provenance_text(None) == ""
    assert PM.provenance_text("RULING - user 2026-11-04") == "user 2026-11-04"


def test_add_params_arg_repeatable(frag_dir, yaml_file):
    ap = PM.add_params_arg(argparse.ArgumentParser())
    assert ap.parse_args([]).params == [] and PM.from_args(ap.parse_args([])).modules() == []
    ns = ap.parse_args(["--params", str(frag_dir), "--params", str(yaml_file)])
    assert PM.from_args(ns).get("kit", "band_min") == 30


# ---------------------------------------------------------------- through the CLI

@pytest.fixture
def gate_command(monkeypatch):
    """A throwaway `gatecheck` command that reads gates the way a real command does."""
    orig = cli._discover

    def discover(subparsers):
        orig(subparsers)
        p = subparsers.add_parser("gatecheck")
        PM.add_params_arg(p)
        p.add_argument("--band-min", type=int, default=None)

        def run(args):
            P = PM.from_args(args)
            P.get("kit", "band_min", flag="--band-min")
            P.get("qc", "tech_genes", default=PM.UNMEASURED)
            P.get("kit", "rings", default=1, provenance="PHYSICAL: first ring of a hexagonal lattice")
            return {"gates": P.report()}
        p.set_defaults(func=run)

    monkeypatch.setattr(cli, "_discover", discover)


def test_cli_exit_4_names_key_and_flag(gate_command, run_json):
    code, out = run_json("gatecheck")
    assert code == 4 and out["error"] == "ParamsRequired"
    assert "kit.band_min" in out["message"] and "--band-min" in out["message"]


def test_cli_json_gates_list(gate_command, run_json, frag_dir):
    code, out = run_json("gatecheck", "--params", str(frag_dir))
    assert code == 0
    gates = out["result"]["gates"]
    assert [(g["module"], g["key"], g["origin"]) for g in gates] == [
        ("kit", "band_min", "params-file"), ("qc", "tech_genes", "unmeasured"), ("kit", "rings", "default")]
    assert gates[0]["value"] == 20 and gates[0]["class"] == "INHERITED" and gates[0]["file"] == str(frag_dir)
    assert gates[1]["value"] == "UNMEASURED"
    code, out = run_json("gatecheck", "--params", str(frag_dir), "--band-min", "7")
    g = out["result"]["gates"][0]
    assert (g["value"], g["origin"], g["flag"]) == (7, "flag", "--band-min")


def test_cli_show(run_json, frag_dir, yaml_file):
    code, out = run_json("params", "show", str(frag_dir), str(yaml_file), "--module", "kit")
    assert code == 0
    rows = {r["key"]: r for r in out["result"]["rows"]}
    assert set(rows) == {"band_min", "extra"} and rows["band_min"]["value"] == 30
    assert rows["band_min"]["class"] == "RULING" and rows["band_min"]["source"] == "user 2026-11-04"
    code, out = run_json("params", "show", str(frag_dir), "--module", "nope")
    assert code == 4 and "nope" in out["message"]
    code, out = run_json("params", "show", str(frag_dir / "absent.yaml"))
    assert code == 4


def test_cli_show_text(capsys, frag_dir):
    with pytest.raises(SystemExit) as e:
        cli.main(["params", "show", str(frag_dir)])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "module" in out and "class" in out and "band_min" in out and "INHERITED" in out


@pytest.mark.parametrize("suffix", [".yaml", ".json"])
def test_cli_init_marks_inherited(run_json, tmp_path, frag_dir, yaml_file, suffix):
    out_path = tmp_path / "rb" / f"params{suffix}"
    code, out = run_json("params", "init", "--from", str(frag_dir), "--from", str(yaml_file), "-o", str(out_path))
    assert code == 0 and out["result"]["n_values"] == 5   # kit.band_min in both files counts once
    assert (tmp_path / "rb" / "params.provenance.json").is_file()
    P = PM.load(str(out_path))
    for r in P.rows():
        assert r["class"] == "INHERITED", r
    assert P.entry("kit", "band_min")["source"] == f"copied from {yaml_file}"
    assert P.get("kit", "band_min") == 30 and P.get("kit", "extra") == {"a": 1}
    note = P.entry("sections", "merge_gap_um")["note"]
    assert note == "was TUNED (source: tuned on sample A); note: three sections"
    assert P.entry("qc_checks", "tech_genes")["note"] == \
        "was DRAFT (source: cartoops/qc_checks.py); note: pup / MOSTA artefact genes", "bare class word skipped"
    assert P.entry("qc_checks", "tech_genes")["source"] == f"copied from {frag_dir}"
    if suffix == ".yaml":
        assert yaml.safe_load(out_path.read_text())["kit"]["band_min"]["class"] == "INHERITED"
    code, out = run_json("params", "init", "--from", str(frag_dir), "-o", str(out_path))
    assert code == 4 and "--force" in out["message"]
    code, out = run_json("params", "init", "--from", str(frag_dir), "-o", str(out_path), "--force", "-M", "kit")
    assert code == 0 and PM.load(str(out_path)).modules() == ["kit"]


def test_cli_init_keeps_provenance_and_note(run_json, tmp_path):
    d = tmp_path / "profile"
    d.mkdir()
    write(d, "kit.json", {"gap": {"value": 5, "provenance": "TUNED: on the pup at 18 um", "source": "kit.py:9",
                                  "note": "between-band gap"}})
    out_path = tmp_path / "params.yaml"
    code, out = run_json("params", "init", "--from", str(d), "-o", str(out_path))
    assert code == 0
    P = PM.load(str(out_path))
    assert P.entry("kit", "gap")["note"] == \
        "was TUNED (source: kit.py:9): on the pup at 18 um; note: between-band gap"
    P.get("kit", "gap")
    assert "between-band gap" in P.report()[0]["note"]


def test_cli_init_from_cartoops_profile(run_json, tmp_path):
    src = CARTOOPS_PROFILES / "pup_xenium5k"
    if not src.is_dir():
        pytest.skip("carto-ops checkout not present")
    dst = tmp_path / "pup"
    shutil.copytree(src, dst)
    out_path = tmp_path / "params.yaml"
    code, out = run_json("params", "init", "--from", str(dst), "-o", str(out_path), "-M", "kit", "-M", "_meta")
    assert code == 0
    P = PM.load(str(out_path))
    assert P.modules() == ["_meta", "kit"] and P.get("kit", "k_dom") == 24
    assert P.entry("kit", "k_dom")["note"].startswith("was TUNED")
    panel = P.entry("_meta", "panel")["note"]
    assert "targeted panel: genes outside it are absent, not zero" in panel, panel
