"""Figure specs (cartoagent/figspec.py): `--spec`, `--set`, `--text`, `--dump-spec`, `--list-texts` on the figure
commands, and `cartoagent spec check | keys`.

Offline, on small tables made here: a composition table (saved through plotting.save_figure) and a calls table
of `coloc calls` (`plot coloc --style fold --print-width-mm --trim`: saved through figures.save_exact after the
figure was laid out again, so the measuring loop is covered).
"""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from PIL import Image

from cartoagent import cli, figspec, nb as NBH, record_index as R
from cartoagent.notebook import status as S

import test_cmd_plot as TP
import test_plot_coloc_fold as TF
from helpers import notebooks as NB
from test_coloc import pairs_row

HOUSE = "cartoagent-spec: 1\nall:\n  font-size: 8\n  dpi: 150\n"


@pytest.fixture
def comp(tmp_path):
    return str(TP._tsv(TP.composition_df(), tmp_path / "c.composition.tsv"))


@pytest.fixture
def calls(tmp_path, run_json):
    S_, H = [], []
    for b, f in TF.BASE_FOLD.items():
        for roi in TF.REGIONS:
            if (b, roi) in TF.ABSENT:
                continue
            S_.append(pairs_row(roi, b, f, f * 0.8, f * 1.25, n_windows=4 if (b, roi) in TF.FEW else 12))
            H.append(pairs_row(roi, b, f * 0.9, f * 0.7, f * 1.1, mode="hard"))
    pd.DataFrame(S_).to_csv(tmp_path / "x.soft.pairs.tsv", sep="\t", index=False)
    pd.DataFrame(H).to_csv(tmp_path / "x.hard.pairs.tsv", sep="\t", index=False)
    code, p = run_json("coloc", "calls", str(tmp_path / "x.soft.pairs.tsv"), str(tmp_path / "x.hard.pairs.tsv"),
                       "--focus", "7", "--radius", "15", "-o", str(tmp_path / "x"))
    assert code == 0, p
    return str(tmp_path / "x.calls.tsv")


def spec(tmp_path, text, name="house.yaml"):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def record(prefix):
    return json.loads(Path(f"{prefix}.plot.provenance.json").read_text())


def dumped(p):
    """(values, comments) of a --dump-spec result: {key: value} of the command section, {key: where from}."""
    text = p["result"]["spec_text"]
    data = yaml.safe_load(text)
    section = data[p["result"]["command"]]
    lines = [line for line in text.splitlines() if line.startswith("  ") and not line.lstrip().startswith("-")]
    notes = {line.split(":")[0].strip(): line.split("#", 1)[1].strip() for line in lines if "#" in line}
    return section, notes


# ---------------------------------------------------------------- order and origins

def test_order_default_files_set_flag(run_json, comp, tmp_path):
    a = spec(tmp_path, HOUSE + "  width: 50\nplot composition:\n  dpi: 200\n")
    b = spec(tmp_path, "cartoagent-spec: 1\nall:\n  width: 60\n", "b.yaml")
    code, p = run_json("plot", "composition", comp, "--spec", a, "--spec", b, "--set", "font-size=9",
                       "--title", "T", "--dump-spec", "-", "-o", str(tmp_path / "o"))
    assert code == 0, p
    values, notes = dumped(p)
    # in a file the command's section beats all:, a later file beats an earlier one, --set beats the files
    assert values == {"dpi": 200, "width": 60, "font-size": 9, "title": "T"}
    assert notes["dpi"] == f"{a} (plot composition)" and notes["width"] == f"{b} (all)"
    assert notes["font-size"] == "--set" and notes["title"] == "command line"
    assert not list(tmp_path.glob("o.*"))                       # --dump-spec draws nothing

    # an option typed on the command line beats a file (one info line), and the Record says where each came from
    out = tmp_path / "o"
    code, p = run_json("plot", "composition", comp, "--spec", a, "--dpi", "100", "-o", str(out))
    assert code == 0, p
    got = record(f"{out}.composition")["params"]["spec"]
    assert got["files"] == [a] and got["set"] == [] and got["texts"] == []
    assert got["values"] == {"font-size": {"value": 8.0, "from": f"{a} (all)"},
                             "width": {"value": 50.0, "from": f"{a} (all)"},
                             "dpi": {"value": 100, "from": "command line"}}


def test_flag_and_set_with_two_values_exit_4(run_json, comp, tmp_path):
    code, p = run_json("plot", "composition", comp, "--set", "dpi=200", "--dpi", "100", "-o", str(tmp_path / "o"))
    assert code == 4 and "--dpi is given twice" in p["message"] and "--set dpi" in p["message"]
    code, p = run_json("plot", "composition", comp, "--set", "dpi=100", "--dpi", "100", "--dump-spec", "-",
                       "-o", str(tmp_path / "o"))
    assert code == 0 and dumped(p)[0] == {"dpi": 100}            # the same value twice is no conflict


@pytest.mark.parametrize("item, said", [
    ("font-sise=7", "close: font-size"),                         # unknown: close matches
    ("dpi=many", "invalid int value"),                           # not a value of the option's type
    ("label-mode=nope", "invalid choice"),                       # not one of its choices
    ("out=x", "cannot be set from a spec"),                      # where the figure goes
    ("dataset=x", "cannot be set from a spec"),
    ("names=a:b.tsv", "cannot be set from a spec"),
    ("spec=x.yaml", "cannot be set from a spec"),                # the spec options themselves
    ("json=true", "an option of cartoagent itself"),             # a global option
    ("inputs=x.tsv", "is an argument of"),                       # a positional
    ("trim=maybe", "is a switch"),
    ("novalue", "OPTION=VALUE"),
])
def test_a_key_or_value_that_cannot_be_set_exits_4(run_json, comp, tmp_path, item, said):
    code, p = run_json("plot", "composition", comp, "--set", item, "-o", str(tmp_path / "o"))
    assert code == 4 and p["error"] == "UserFixableError", p
    assert said in p["message"] and item.split("=")[0] in p["message"], p["message"]
    assert not list(tmp_path.glob("o.*"))


def test_a_file_error_names_the_file_and_the_key(run_json, comp, tmp_path):
    for text, said in (
            ("cartoagent-spec: 1\nplot composition:\n  colour: x\n", "'colour' is not an option"),
            ("cartoagent-spec: 1\nplot composition:\n  dpi: [1, 2]\n", "'dpi' under 'plot composition'"),
            ("cartoagent-spec: 1\nplot compositon:\n  dpi: 1\n", "close: plot composition"),
            ("cartoagent-spec: 1\nall:\n  dpi: 1\n  dpi: 2\n", "'dpi' is given twice"),
            ("cartoagent-spec: 1\nall:\n  width: .nan\n", "NaN"),
            ("cartoagent-spec: 2\nall: {}\n", "starts with the line `cartoagent-spec: 1`"),
            ("all:\n  dpi: 100\n", "starts with the line `cartoagent-spec: 1`"),
            ("cartoagent-spec: 1\nall:\n  out: x\n", "cannot be set from a spec"),
            ("cartoagent-spec: 1\ntexts: []\n", "put `texts:` under"),
            ("cartoagent-spec: 1\nall:\n  texts:\n    - {match: a, size: 3}\n", "unknown field size")):
        f = spec(tmp_path, text, "bad.yaml")
        code, p = run_json("plot", "composition", comp, "--spec", f, "-o", str(tmp_path / "o"))
        assert code == 4 and f in p["message"] and said in p["message"], (text, p["message"])
    code, p = run_json("plot", "composition", comp, "--spec", str(tmp_path / "none.yaml"), "-o", str(tmp_path / "o"))
    assert code == 4 and "cannot read the figure spec" in p["message"]


def test_all_is_skipped_where_a_command_lacks_the_option(run_json, comp, tmp_path):
    f = spec(tmp_path, HOUSE + "  print-width-mm: 90\n  col-rotation: 45\n  legend: off\n")
    code, p = run_json("plot", "composition", comp, "--spec", f, "--dump-spec", "-", "-o", str(tmp_path / "o"))
    assert code == 0, p
    assert dumped(p)[0] == {"font-size": 8, "dpi": 150}          # plot composition has neither of the other three
    # null takes back what an earlier file set; on / off stay words (they are choices of some options)
    g = spec(tmp_path, "cartoagent-spec: 1\nall:\n  dpi: null\n", "g.yaml")
    code, p = run_json("plot", "composition", comp, "--spec", f, "--spec", g, "--dump-spec", "-", "-o", "x")
    assert code == 0 and dumped(p)[0] == {"font-size": 8}
    assert figspec._yaml("a: off\nb: yes\nc: true\n") == {"a": "off", "b": "yes", "c": True}


def test_a_section_under_the_other_name_of_a_command_applies(run_json, calls, tmp_path):
    f = spec(tmp_path, "cartoagent-spec: 1\ncartoagent plot coexp:\n  dpi: 120\n")
    code, p = run_json("plot", "coloc", calls, "--spec", f, "--dump-spec", "-", "-o", "x")
    assert code == 0 and dumped(p)[0] == {"dpi": 120}


# ---------------------------------------------------------------- a house spec changes the figure

def test_a_house_spec_changes_size_and_text(run_json, comp, tmp_path):
    code, a = run_json("plot", "composition", comp, "--list-texts", "-o", str(tmp_path / "a"))
    assert code == 0, a
    code, b = run_json("plot", "composition", comp, "--spec", spec(tmp_path, HOUSE), "--list-texts",
                       "-o", str(tmp_path / "b"))
    assert code == 0, b
    wa, wb = (Image.open(tmp_path / f"{n}.composition.png").width for n in "ab")
    assert wb < 0.7 * wa                                         # 150 dpi in place of 300
    pt = lambda p: max(t["pt"] for t in p["result"]["figure_texts"][0]["texts"] if t["text"] == "glom")  # noqa: E731
    assert pt(a) == 6.5 and pt(b) == 8.0
    # --list-texts alone changes nothing and is not recorded
    assert "spec" not in record(tmp_path / "a.composition")["params"]
    assert "spec" not in record(tmp_path / "a.composition")["inputs"]


def test_without_the_options_nothing_differs(run_json, comp, tmp_path, monkeypatch):
    """No second parse, no active spec, no `spec` in the Record; the PNG is the one of any other plain run. (The
    bytes and Record params of six commands were also compared with those of the code before this module.)"""
    monkeypatch.setattr(figspec, "_given", lambda *a: pytest.fail("argv parsed again without a spec option"))
    monkeypatch.setattr(figspec, "resolve", lambda *a: pytest.fail("resolved without a spec option"))
    seen = []
    apply = figspec.apply
    monkeypatch.setattr(figspec, "apply", lambda *a, **k: (seen.append(figspec.active()), apply(*a, **k))[1])
    png = []
    for name in "ab":
        code, p = run_json("plot", "composition", comp, "-o", str(tmp_path / name))
        assert code == 0 and "figure_texts" not in p["result"]
        rec = record(tmp_path / f"{name}.composition")
        assert "spec" not in rec["params"] and "spec" not in rec["inputs"]
        png.append((tmp_path / f"{name}.composition.png").read_bytes())
    assert png[0] == png[1] and seen and set(seen) == {None}


# ---------------------------------------------------------------- rewording drawn text

def texts_of(p, i=0):
    return {t["gid"] or t["text"]: t for t in p["result"]["figure_texts"][i]["texts"]}


def test_text_rewords_a_title_a_key_entry_and_a_tick_label(run_json, comp, tmp_path):
    """plot composition, saved through plotting.save_figure."""
    out = tmp_path / "o"
    f = spec(tmp_path, "cartoagent-spec: 1\nall:\n  texts:\n    - {match: no such text, text: x}\n"
                       "plot composition:\n  texts:\n"
                       "    - {match: '0:Podocyte', text: '0:Podocytes', color: '#c00000', weight: bold, pt: 7}\n")
    code, p = run_json("plot", "composition", comp, "--title", "My title", "--spec", f, "--text", "My*=Shares",
                       "--text", "50=half", "--list-texts", "-o", str(out))
    assert code == 0, p
    got = texts_of(p)
    assert got["My title"]["reworded_to"] == "Shares" and got["My title"]["kind"] == "text"
    assert got["0:Podocyte"]["reworded_to"] == "0:Podocytes" and got["0:Podocyte"]["pt"] == 7.0
    assert got["50"]["kind"] == "tick label" and got["50"]["reworded_to"] == "half"
    assert "reworded_to" not in got["glom"] and got["glom"]["rewordable"] is True
    rows = {t["match"]: t for t in record(f"{out}.composition")["params"]["spec"]["texts"]}
    assert rows["My*"] == {"match": "My*", "old": "My title", "new": "Shares", "n": 1, "from": "--text"}
    assert rows["0:Podocyte"]["n"] == 2 and rows["0:Podocyte"]["color"] == "#c00000"   # one per legend
    assert rows["50"]["old"] == "50" and rows["50"]["new"] == "half" and rows["50"]["n"] == 1
    assert rows["no such text"]["n"] == 0                        # under all: a rewording need not match
    assert any("wider" in w or "wide where" in w for w in p["warnings"])           # 'Shares' fits; Podocytes grew
    # the picture differs from the plain one
    code, q = run_json("plot", "composition", comp, "--title", "My title", "-o", str(tmp_path / "plain"))
    assert (tmp_path / "plain.composition.png").read_bytes() != Path(f"{out}.composition.png").read_bytes()


def test_texts_reword_a_colour_bar_title_and_a_key_entry_of_a_figure_laid_out_again(run_json, calls, tmp_path):
    """plot coloc --style fold --print-width-mm --trim: laid out again (trim.fit_width), saved by save_exact."""
    out = tmp_path / "f"
    f = spec(tmp_path, "cartoagent-spec: 1\nplot coloc:\n  style: fold\n  print-width-mm: 90\n  trim: true\n"
                       "  color-title: log₂ fold\n  texts:\n"
                       "    - {match: 'log₂ fold', text: 'log₂ fold (soft labels)'}\n"
                       "    - {match: 'key-text:na', text: no estimate}\n"
                       "    - {match: 'title:0', text: Neighbours of the focus, dy_mm: 0.5}\n")
    code, p = run_json("plot", "coloc", calls, "--spec", f, "--list-texts", "-o", str(out))
    assert code == 0, p
    got = texts_of(p)
    assert got["bar-title:0"]["reworded_to"] == "log$_{\\mathregular{2}}$ fold (soft labels)"   # as typed, then drawn
    assert got["key-text:na"]["text"] == "not estimated" and got["key-text:na"]["reworded_to"] == "no estimate"
    assert got["title:0"]["reworded_to"] == "Neighbours of the focus"
    rec = record(f"{out}.coloc")
    assert [(t["match"], t["n"]) for t in rec["params"]["spec"]["texts"]] == [
        ("log₂ fold", 1), ("key-text:na", 1), ("title:0", 1)]
    assert rec["params"]["spec"]["values"]["color-title"] == {"value": "log₂ fold", "from": f"{f} (plot coloc)"}
    assert rec["params"]["trim"]["size_mm"][0] == pytest.approx(90, abs=0.1)        # still the width asked for
    cap = Path(f"{out}.coloc.caption.md").read_text().strip().splitlines()[-1]
    assert cap.startswith("Text reworded on the figure after it was drawn: ")
    assert '"not estimated" -> "no estimate"' in cap and "Neighbours of the focus" in cap


def test_a_rewording_that_must_match_and_does_not_exits_4(run_json, comp, tmp_path):
    code, p = run_json("plot", "composition", comp, "--text", "no such text=x", "-o", str(tmp_path / "o"))
    assert code == 4 and "'no such text' (--text) matched no text" in p["message"]
    assert "'glom'" in p["message"] and "--list-texts" in p["message"]            # the texts of the figure
    f = spec(tmp_path, "cartoagent-spec: 1\nplot composition:\n  texts:\n    - {match: zzz, pt: 9}\n")
    code, p = run_json("plot", "composition", comp, "--spec", f, "-o", str(tmp_path / "o"))
    assert code == 4 and "'zzz'" in p["message"] and f in p["message"]


def test_an_empty_replacement_is_refused(run_json, comp, tmp_path):
    for args in (("--text", "glom="), ("--text", "glom=  "),
                 ("--spec", spec(tmp_path, "cartoagent-spec: 1\nall:\n  texts:\n    - {match: glom, text: ''}\n"))):
        code, p = run_json("plot", "composition", comp, *args, "-o", str(tmp_path / "o"))
        assert code == 4 and "is empty" in p["message"] and "glom" in p["message"], p
        assert not list(tmp_path.glob("o.*"))
    # a tick label takes a new text only: a size for it is an error where it must match, passed by under all:
    f = spec(tmp_path, "cartoagent-spec: 1\nplot composition:\n  texts:\n    - {match: '50', pt: 9}\n")
    code, p = run_json("plot", "composition", comp, "--spec", f, "-o", str(tmp_path / "o"))
    assert code == 4 and "matched only a tick label" in p["message"]
    f = spec(tmp_path, "cartoagent-spec: 1\nall:\n  texts:\n    - {match: '50', pt: 9}\n")
    code, p = run_json("plot", "composition", comp, "--spec", f, "-o", str(tmp_path / "o"))
    assert code == 0, p


# ---------------------------------------------------------------- --dump-spec

def test_dump_spec_from_flags_gives_the_same_figure_again(run_json, calls, tmp_path):
    flags = ("--style", "fold", "--print-width-mm", "90", "--font-size", "7", "--trim", "--col-rotation", "45",
             "--color-title", "log₂ fold", "--title", " ", "--text", "not estimated=no estimate")
    code, a = run_json("plot", "coloc", calls, *flags, "-o", str(tmp_path / "a"))
    assert code == 0, a
    f = tmp_path / "specs" / "fold.yaml"
    code, d = run_json("plot", "coloc", calls, *flags, "--dump-spec", str(f), "-o", str(tmp_path / "none"))
    assert code == 0 and d["result"]["spec"] == str(f) and not list(tmp_path.glob("none.*"))
    text = f.read_text()
    assert "# command line" in text and "# --text" in text and "  out:" not in text and calls not in text
    assert yaml.safe_load(text)["plot coloc"]["title"] == " "
    code, b = run_json("plot", "coloc", calls, "--spec", str(f), "-o", str(tmp_path / "b"))
    assert code == 0, b
    assert (tmp_path / "a.coloc.png").read_bytes() == (tmp_path / "b.coloc.png").read_bytes()
    vals = record(tmp_path / "b.coloc")["params"]["spec"]["values"]
    assert vals["font-size"] == {"value": 7.0, "from": f"{f} (plot coloc)"} and vals["trim"]["value"] is True


# ---------------------------------------------------------------- the Record, and out of date

def test_the_spec_file_is_hashed_and_a_set_value_is_no_missing_file(run_json, comp, tmp_path):
    f = spec(tmp_path, HOUSE)
    (tmp_path / "sub").mkdir()
    out = tmp_path / "o"
    code, p = run_json("plot", "composition", comp, "--spec", f, "--set", f"title={tmp_path}/sub/gone.v2",
                       "--text", f"glom={tmp_path}/sub/also.gone", "-o", str(out))
    assert code == 0, p
    path = Path(f"{out}.composition.plot.provenance.json")
    rec = json.loads(path.read_text())
    assert rec["inputs"]["spec"] == [{"file": f, "sha256": hashlib.sha256(Path(f).read_bytes()).hexdigest(),
                                      "size": len(HOUSE)}]
    assert rec["params"]["spec"]["set"] == [f"title={tmp_path}/sub/gone.v2"]
    refs, missing = R.file_refs(R.Step(path, rec))
    assert str(Path(f).resolve()) in [str(Path(r).resolve()) for r in refs] and missing == []
    # a file that an option set from a spec names is an input too
    colors = tmp_path / "colors.tsv"
    pd.DataFrame({"K": [0, 1], "name": ["a", "b"], "hex": ["#111111", "#222222"]}).to_csv(colors, sep="\t",
                                                                                         index=False)
    code, p = run_json("plot", "composition", comp, "--set", f"colors=f6:{colors}", "-o", str(out))
    assert code == 0, p
    assert record(f"{out}.composition")["inputs"]["spec"][0]["file"] == str(colors)
    assert record(f"{out}.composition")["inputs"]["spec"][0]["option"] == "colors"


def test_editing_the_spec_makes_the_step_out_of_date(tmp_path):
    """The run file of a notebook holds the hash of every file a step read (the spec is one: it is named in the
    step's argv and under inputs.spec of its Record); a spec edited afterwards makes the notebook out of date."""
    fx = NB.fixture_runbook(tmp_path)
    house = fx.panel / "cache" / "house.yaml"
    house.write_text(HOUSE)
    rel = fx.rel(house)
    NB.write_runfile(fx.panel_nb, [{"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                                    "record": "items/01-panel/results/panel.panel.plot.provenance.json",
                                    "reads": [NB.TILE_A, NB.TILE_B, rel], "writes": [NB.PANEL_PNG, NB.PANEL_PDF]}])
    row = lambda: next(r for r in S.judge(fx.root)["notebooks"] if r["notebook"] == fx.rel(fx.panel_nb))  # noqa: E731
    assert row()["out_of_date"] is False
    house.write_text(HOUSE.replace("8", "9"))
    after = row()
    assert after["out_of_date"] is True and "input-changed" in after["categories"]
    assert {"category": "input-changed", "path": rel, "detail": "changed"} in after["why"]


def test_nb_step_options(tmp_path):
    assert NBH._option_args({"spec": "house.yaml", "set": {"color-title": "x y", "trim": True, "dpi": 600,
                                                           "cols": ["a", "b"], "title": None},
                             "text": {"old": "new"}}) == [
        "--spec", "house.yaml", "--set", "color-title=x y", "--set", "trim=true", "--set", "dpi=600",
        "--set", 'cols=["a", "b"]', "--set", "title=null", "--text", "old=new"]
    assert NBH._option_args({"spec": ["a.yaml", "b.yaml"]}) == ["--spec", "a.yaml", "--spec", "b.yaml"]


# ---------------------------------------------------------------- where the options are, and `cartoagent spec`

def test_every_figure_command_has_the_options_and_no_other_command():
    parser = cli.build_parser()
    want = {"--spec", "--set", "--text", "--dump-spec", "--list-texts"}
    names = set()
    for words, p in figspec.leaves(parser):
        has = want & {s for a in p._actions for s in a.option_strings}
        name = " ".join(words)
        if words[0] in ("plot", "draw", "sankey") or name == "figures compose":
            assert has == want, name
            names.add(name)
        else:
            assert not has, name
    assert {"plot dotplot", "plot presence", "plot verdicts", "plot coloc", "plot panel", "sankey", "draw factors",
            "draw hex", "figures compose"} <= names


def test_an_option_a_command_requires_stays_on_the_command_line(run_json, tmp_path):
    code, p = run_json("sankey", "-l", "a,b", "--set", "layers=c,d", "-o", str(tmp_path / "s"))
    assert code == 4 and "'layers' cannot be set from a spec" in p["message"]
    code, p = run_json("sankey", "-l", "a,b", "--font-size", "7", "--set", "total-width-mm=120", "--dump-spec", "-",
                       "-o", str(tmp_path / "s"))
    assert code == 0 and dumped(p)[0] == {"total-width-mm": 120, "font-size": 7}     # no layers, no out
    # a figure drawn pixel by pixel: options are set as anywhere, a rewording has nothing to match
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    for f in (a, b):
        Image.new("RGB", (60, 40), "white").save(f)
    code, p = run_json("figures", "compose", "--row", f"{a},{b}", "--set", "gap-mm=4", "-o", str(tmp_path / "c"))
    assert code == 0, p
    rec = json.loads((tmp_path / "c.compose.provenance.json").read_text())
    assert rec["params"]["spec"]["values"] == {"gap-mm": {"value": 4.0, "from": "--set"}}
    code, p = run_json("figures", "compose", "--row", f"{a},{b}", "--text", "A=B", "-o", str(tmp_path / "c"))
    assert code == 4 and "drawn pixel by pixel" in p["message"]


def test_help_says_what_rewording_cannot_reach(capsys):
    with pytest.raises(SystemExit):
        cli.main(["draw", "factors", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "drawn pixel by pixel" in text and "--dump-spec FILE" in text and "cartoagent spec keys" in text


def test_spec_keys(run_json):
    code, p = run_json("spec", "keys", "plot coloc", "--grep", "color-ti")
    assert code == 0 and p["result"]["command"] == "plot coloc"
    assert [k["name"] for k in p["result"]["keys"]] == ["color-title", "color-ticks"]
    code, p = run_json("spec", "keys", "plot", "composition")
    keys = {k["name"]: k for k in p["result"]["keys"]}
    assert keys["dpi"]["type"] == "whole number" and keys["dpi"]["default"] == 300
    assert keys["trim"]["type"].startswith("switch") and "K:name" in keys["label-mode"]["choices"]
    assert not {"out", "dataset", "sample", "runbook", "names", "draft-names", "spec", "set", "text",
                "dump-spec", "list-texts", "help"} & set(keys)
    code, p = run_json("spec", "keys", "plot colocc")
    assert code == 4 and "close: plot coloc" in p["message"]


def test_spec_check(run_json, tmp_path):
    good = spec(tmp_path, HOUSE + "  print-width-mm: 90\nplot coloc:\n  color-ticks: log2\n  texts:\n"
                                  "    - {match: R1, text: R1 (masseter)}\n")
    code, p = run_json("spec", "check", good)
    assert code == 0 and p["result"]["files"][0]["ok"] is True
    assert p["result"]["files"][0]["sections"] == {"all": {"options": 3, "texts": 0},
                                                   "plot coloc": {"options": 1, "texts": 1}}
    code, p = run_json("spec", "check", good, "--for", "plot composition")
    assert code == 0 and p["result"]["files"][0]["sections"]["all"]["skipped"] == ["print-width-mm"]
    bad = spec(tmp_path, "cartoagent-spec: 1\nall:\n  no-such: 1\n  dpi: many\nplot coloc:\n  style: nope\n"
                         "  colour-title: x\n", "bad.yaml")
    code, p = run_json("spec", "check", good, bad)
    assert code == 4 and [f["ok"] for f in p["result"]["files"]] == [True, False]
    said = " | ".join(p["result"]["files"][1]["problems"])
    assert "'no-such' is not an option of any figure command" in said and "invalid int value: 'many'" in said
    assert "invalid choice: 'nope'" in said and "close: color-title" in said
    assert len(p["result"]["files"][1]["problems"]) == 4


# ---------------------------------------------------------------- found on a real Dataset

def test_set_takes_a_colour_and_a_text_with_a_colon_or_brackets(run_json, calls, tmp_path):
    """'#ffcc00' is a YAML comment and 'a: b' a YAML mapping: as a --set VALUE they are the text typed."""
    code, p = run_json("plot", "coloc", calls, "--style", "fold", "--set", "na-color=#ffcc00",
                       "--set", "title=Focus: neighbours [draft]", "--list-texts", "-o", str(tmp_path / "o"))
    assert code == 0, p
    vals = record(tmp_path / "o.coloc")["params"]["spec"]["values"]
    assert vals["na-color"] == {"value": "#ffcc00", "from": "--set"}
    assert vals["title"]["value"] == "Focus: neighbours [draft]"
    assert texts_of(p)["title:0"]["text"] == "Focus: neighbours [draft]"
    code, d = run_json("plot", "coloc", calls, "--set", "title=null", "--dump-spec", "-", "-o", str(tmp_path / "n"))
    assert code == 0 and "title" not in dumped(d)[0]             # null still means: not set


def test_a_key_under_all_that_no_figure_command_has_exits_4(run_json, comp, tmp_path):
    f = spec(tmp_path, "cartoagent-spec: 1\nall:\n  font-sise: 7\n")
    code, p = run_json("plot", "composition", comp, "--spec", f, "-o", str(tmp_path / "o"))
    assert code == 4 and "'font-sise' is not an option of any figure command" in p["message"]
    assert "close: font-size" in p["message"] and not list(tmp_path.glob("o.*"))


def test_a_math_text_is_matched_as_it_reads(run_json, calls, tmp_path):
    """A title drawn as log$_{\\mathregular{2}}$ is found by 'log2 ...' and by 'log₂ ...'."""
    for i, match in enumerate(("log2 fold", "log₂ fold", "log2*")):
        code, p = run_json("plot", "coloc", calls, "--style", "fold", "--color-title", "log₂ fold",
                           "--text", f"{match}=fold (log2)", "--list-texts", "-o", str(tmp_path / f"m{i}"))
        assert code == 0, p
        assert texts_of(p)["bar-title:0"]["reworded_to"] == "fold (log2)"
    assert figspec._bare("log$_\\mathregular{2}$ enrichment\nx") == "log2 enrichment\nx"
    assert figspec._bare("log$_2$ fold, 5 µm²") == "log2 fold, 5 µm2"       # small digits read as digits


def test_a_tick_label_beyond_the_axis_is_not_a_text_of_the_figure():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    ax.set_xticks([0, 1, 2, 3])
    ax.set_xlim(0.5, 2.5)                       # the ticks 0 and 3 are not drawn
    ax.set_yticks([])
    st = figspec.State("plot x")
    st.list_texts = True
    st.add_text({"match": "3", "text": "three"}, must=True, source="--text")
    st.add_text({"match": "2", "text": "two"}, must=True, source="--text")
    with figspec._activated(st):
        figspec.apply(fig, final=True, prefix="p")
    plt.close(fig)
    assert st.total == [0, 1]
    assert [(t["text"], t.get("reworded_to")) for t in st.figures[0]["texts"]] == [("1", None), ("2", "two")]
    assert all(t["pt"] > 0 for t in st.figures[0]["texts"])


def test_dump_spec_keeps_a_text_of_several_lines_on_one_line(run_json, comp, tmp_path):
    f = spec(tmp_path, "cartoagent-spec: 1\nplot composition:\n  title: \"Shares:\\nby region\"\n  texts:\n"
                       "    - {match: 'glom', text: \"Glomerulus\\n(pooled)\", pt: 6}\n")
    code, d = run_json("plot", "composition", comp, "--spec", f, "--dump-spec", "-", "-o", str(tmp_path / "o"))
    assert code == 0, d
    text = d["result"]["spec_text"]
    assert all(line.startswith(("#", "cartoagent-spec", "plot composition:", "  ")) and line.strip()
               for line in text.splitlines())
    sec = figspec._yaml(text)["plot composition"]
    assert sec["title"] == "Shares:\nby region"
    assert sec["texts"] == [{"match": "glom", "text": "Glomerulus\n(pooled)", "pt": 6.0}]


def test_the_caption_line_follows_one_blank_line(run_json, calls, tmp_path):
    code, p = run_json("plot", "coloc", calls, "--text", "title:0=Neighbours", "-o", str(tmp_path / "c"))
    assert code == 0, p
    cap = (tmp_path / "c.coloc.caption.md").read_text()
    assert "\n\nText reworded on the figure after it was drawn: " in cap and "\n\n\n" not in cap
    assert cap.endswith('-> "Neighbours".\n')


def test_a_crosstab_laid_out_to_a_print_width_keeps_it_with_a_reworded_key_title(run_json, tmp_path):
    """plot crosstab --style dot --print-width-mm: the width search of plot.py measures the reworded figure."""
    t = str(TP._tsv(TP.crosstab_df(), tmp_path / "ct.crosstab.tsv"))
    code, p = run_json("plot", "crosstab", t, "--style", "dot", "--print-width-mm", "120", "--trim",
                       "--text", "share of row label=share of the label", "--list-texts", "-o", str(tmp_path / "ct"))
    assert code == 0, p
    assert len(p["result"]["figure_texts"]) == 2                 # one figure per ROI
    for i, rec in enumerate(sorted(tmp_path.glob("ct.*.plot.provenance.json"))):
        r = json.loads(rec.read_text())
        assert r["params"]["spec"]["texts"][0]["n"] == 1
        assert texts_of(p, i)["share of row label"]["reworded_to"] == "share of the label"
    for png in tmp_path.glob("ct.*.png"):
        with Image.open(png) as im:
            assert im.size[0] / im.info["dpi"][0] * 25.4 == pytest.approx(120, abs=0.2)
