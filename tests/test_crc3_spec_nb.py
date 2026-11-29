"""Requests of the Fig. 3 build (colorectal cancer): a --genes text never read as a file (4.1), nb.step(text=...)
passed on as --text (4.5), --hide-text / `hide: true` to take a text off a figure (4.8), and the line-up and
wrapping of the theme headings of `plot dotplot` (--theme-valign, --theme-wrap). Synthetic tables, offline."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import dotplot as D, nb as nbmod, record_index, tools
from cartoagent import notebook as NBK
from cartoagent.errors import UserFixableError
from helpers import notebooks as NB

# 40 genes in the first theme, then a theme name with a '/': the text before the '/' is far longer than a file
# name may be (255 bytes)
BASAL = [f"BASALGENE{i:02d}" for i in range(40)]
CYCLE = ["CDC6", "MCM2"]
GLYCO = ["PGK1", "ENO1", "LDHA"]
GENES = BASAL + CYCLE + GLYCO
LONG = "Basal:" + ",".join(BASAL) + ";G1/S:" + ",".join(CYCLE) + ";Glycolysis:" + ",".join(GLYCO)
SHORT = "Basal:BASALGENE00,BASALGENE01,BASALGENE02;G1/S:CDC6,MCM2;Glycolysis:PGK1,ENO1,LDHA"


def _pb(path, n_labels=4, seed=3):
    rng = np.random.default_rng(seed)
    m = rng.poisson(3.0, size=(len(GENES), n_labels)).astype(float)
    for i in range(len(GENES)):
        m[i, i % n_labels] += 100.0
    df = pd.DataFrame(m, columns=[str(k) for k in range(n_labels)])
    df.insert(0, "gene", GENES)
    df.to_csv(path, sep="\t", index=False)
    return path


def _record(prefix):
    return json.loads(Path(f"{prefix}.dotplot.plot.provenance.json").read_text())


@pytest.fixture
def pb(tmp_path):
    return _pb(tmp_path / "a.pseudobulk.tsv")


def dotplot(run_json, pb, out, *extra, genes=SHORT):
    return run_json("plot", "dotplot", "--block", f"Programs=t1-f4:{pb}", "--genes", genes, "-o", str(out), *extra)


# ---------------------------------------------------------------- 4.1: a --genes text is never a file

@pytest.mark.parametrize("text", [LONG, "a/" + "x" * 300, "a\0b/c", "~nouser" + "x" * 300 + "/a"])
def test_any_text_is_safe_where_a_path_is_looked_for(tmp_path, text):
    assert len(LONG.split("/")[0]) > 255
    assert tools.is_file(text) is False and tools.is_file(text, exists=True) is False
    root = tmp_path / "rb"
    root.mkdir()
    # the Record of a notebook step: its arguments are made relative to the Runbook (argv looked at as paths)
    p = tools.write_provenance(str(root / "o"), kind="plot", argv=["plot", "dotplot", "--genes", text, text],
                               inputs={"file": text, "more": [{"file": text}]}, outputs=[text], params={},
                               relative_to=str(root))
    rec = json.loads(Path(p).read_text())
    assert rec["argv"][3] == text and rec["output_checksums"] == []
    step = record_index.Step(p, dict(rec, cwd=str(root), argv=["cartoagent", "plot", "dotplot", "--genes", text,
                                                               text, "--x=" + text, "L:" + text]))
    for split in (True, False):
        refs, missing = record_index.file_refs(step, split_equals=split)
        assert refs == [] and missing == []
    assert record_index._abs(text, str(root)).is_absolute()


def test_long_genes_on_the_command_line_and_as_a_notebook_step_record(tmp_path, run_json, pb, monkeypatch):
    code, res = dotplot(run_json, pb, tmp_path / "plain", genes=LONG)
    assert code == 0, res.get("message")
    # as a notebook step writes it: relative to a Runbook folder
    monkeypatch.setenv(NBK.ENV_RECORD_ROOT, str(tmp_path))
    code, res = dotplot(run_json, pb, tmp_path / "step", genes=LONG)
    assert code == 0, res.get("message")
    assert LONG in _record(tmp_path / "step")["argv"]


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    monkeypatch.delenv(NBK.ENV_CLEAN_RUN, raising=False)
    monkeypatch.delenv("JPY_SESSION_NAME", raising=False)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def _start(monkeypatch, path, **kw):
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(path))
    return nbmod.notebook(**kw)


def test_nb_step_plot_dotplot_with_a_long_genes_text(fx, monkeypatch):
    """The report: nb.step("plot dotplot", genes="Basal:...;G1/S:...") drew the figure, then stopped with
    "File name too long" (the part before the '/' of G1/S was looked up as a file)."""
    (fx.loose / "cache").mkdir(exist_ok=True)
    _pb(fx.loose / "cache" / "a.pseudobulk.tsv")
    nb = _start(monkeypatch, fx.loose_nb)
    nb._cell(NB.LOOSE_STEP)
    res = nb.step("plot dotplot", block="Programs=t1-f4:cache/a.pseudobulk.tsv", genes=LONG, out="cache/dots")
    assert res.exit_code == 0
    assert (fx.loose / "cache" / "dots.dotplot.png").is_file()
    entry = NB.read_runfile(fx.loose_nb)["steps"][0]
    assert [r["path"] for r in entry["reads"]] == ["cache/common/02-loose/a.pseudobulk.tsv"]     # its real place


# ---------------------------------------------------------------- 4.5: nb.step(text=...) is --text

def _fake(seen):
    def run(self, argv, env, log_path, live=None):
        seen.append(list(argv))
        return 0, json.dumps({"ok": True, "result": {}}), []
    return run


@pytest.mark.parametrize("text, words", [
    ({"R1": "R1 (masseter)"}, ["--text", "R1=R1 (masseter)"]),
    (["R1=a", "R2=b"], ["--text", "R1=a", "--text", "R2=b"]),
    (("R1=a", "R2=b"), ["--text", "R1=a", "--text", "R2=b"]),
    ("R1=a", ["--text", "R1=a"]),
])
def test_text_given_to_step_reaches_the_command(fx, monkeypatch, text, words):
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", _fake(seen))
    nb = _start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    nb.step("plot dotplot", "--tidy", "t.tsv", text=text, out="cache/x")
    assert seen[0][-len(words) - 2:] == [*words, "--out", "cache/x"]


def test_text_true_and_show_text_show_what_was_printed(fx, monkeypatch):
    seen = []

    def run(self, argv, env, log_path, live=None):
        seen.append(list(argv))
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write("dataset   kid\n")
        return 0, json.dumps({"ok": True, "result": {}}), []
    monkeypatch.setattr(nbmod.Notebook, "_process", run)
    nb = _start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    for kw in ({"text": True}, {"show_text": True}):
        res = nb.step("info", "kid", **kw)
        assert seen[-1] == [sys.executable, "-m", "cartoagent", "--json", "info", "kid"]
        assert "dataset   kid" in res.text()
    res = nb.step("info", "kid", text=False)
    assert "--text" not in seen[-1] and "```" not in res.text()


# ---------------------------------------------------------------- 4.8: taking a text off a figure

def test_empty_replacement_names_the_way_to_hide(tmp_path, run_json, pb):
    code, res = dotplot(run_json, pb, tmp_path / "x", "--text", "Basal=")
    assert code == 4 and "--hide-text 'Basal'" in res["message"] and "hide: true" in res["message"]
    code, res = dotplot(run_json, pb, tmp_path / "x", "--text", "Basal= ")
    assert code == 4 and "--hide-text" in res["message"]


def test_hide_text_on_the_command_line(tmp_path, run_json, pb):
    code, res = dotplot(run_json, pb, tmp_path / "plain")
    assert code == 0
    plain = _record(tmp_path / "plain")
    assert "spec" not in plain["params"]                    # nothing new without the option
    code, res = dotplot(run_json, pb, tmp_path / "x", "--hide-text", "Basal", "--hide-text", "CDC6",
                        "--list-texts")
    assert code == 0, res.get("message")
    texts = _record(tmp_path / "x")["params"]["spec"]["texts"]
    assert [(t["match"], t["old"], t["new"], t["hidden"], t["from"]) for t in texts] == [
        ("Basal", "Basal", "", True, "--hide-text"), ("CDC6", "CDC6", "", True, "--hide-text")]
    assert all(t["n"] >= 1 for t in texts)
    listed = {t["text"]: t for f in res["result"]["figure_texts"] for t in f["texts"]}
    assert listed["Basal"].get("hidden") and listed["CDC6"].get("hidden")
    assert not listed["Glycolysis"].get("hidden")
    # the figure differs from the plain one
    assert Path(f"{tmp_path / 'x'}.dotplot.png").read_bytes() != Path(f"{tmp_path / 'plain'}.dotplot.png").read_bytes()


def test_hide_text_that_matches_nothing_or_is_blank(tmp_path, run_json, pb):
    code, res = dotplot(run_json, pb, tmp_path / "x", "--hide-text", "No such heading")
    assert code == 4 and "matched no text" in res["message"]
    code, res = dotplot(run_json, pb, tmp_path / "x", "--hide-text", " ")
    assert code == 4 and "--hide-text takes the text" in res["message"]


def test_hide_in_a_spec_and_dump_spec(tmp_path, run_json, pb):
    spec = tmp_path / "s.yaml"
    spec.write_text('cartoagent-spec: 1\nplot dotplot:\n  texts:\n    - {match: "Glycolysis", hide: true}\n')
    code, res = dotplot(run_json, pb, tmp_path / "x", "--spec", str(spec))
    assert code == 0, res.get("message")
    (t,) = _record(tmp_path / "x")["params"]["spec"]["texts"]
    assert t["hidden"] is True and t["new"] == "" and t["n"] == 1
    code, res = dotplot(run_json, pb, tmp_path / "x", "--hide-text", "Basal", "--dump-spec", "-")
    assert code == 0 and '{match: Basal, hide: true}' in res["result"]["spec_text"]
    for bad, says in (('{match: "Basal", hide: true, text: "B"}', "takes no text"),
                      ('{match: "Basal", hide: "yes"}', "true or false"),
                      ('{match: "Basal", text: ""}', "--hide-text 'Basal'")):
        spec.write_text(f'cartoagent-spec: 1\nplot dotplot:\n  texts:\n    - {bad}\n')
        code, res = dotplot(run_json, pb, tmp_path / "x", "--spec", str(spec))
        assert code == 4 and says in res["message"], res["message"]


# ---------------------------------------------------------------- plot dotplot: theme headings

THEMES = [("Basal", ["A1", "A2", "A3"]), ("G1/S", ["B1", "B2"]), ("Proximal\ntubule", ["C1", "C2", "C3"]),
          ("Glycolysis", ["D1", "D2", "D3", "D4"]), ("Immune / lymphoid cells", ["E1", "E2", "E3"])]


def _tidy():
    return pd.DataFrame([{"block": "M", "label": lab, "colour": "#888888", "gene": g, "theme": th,
                          "share_within_method": 1 / 3, "log2_enrichment": 0.5}
                         for lab in ("0 a", "1 b", "2 c") for th, gs in THEMES for g in gs])


def _base_lines(fig):
    """{heading: (first line's base line, last line's base line)} in pixels."""
    r = fig.canvas.get_renderer()
    out = {}
    for t in fig.axes[0].texts:
        if t.get_text():
            y = t.get_transform().transform(t.get_position())[1]
            ys = [y + xy[1] for _, _, xy in t._get_layout(r)[1]]
            out[t.get_text()] = (ys[0], ys[-1])
    return out


@pytest.mark.parametrize("mode", ["raise", "level"])
def test_theme_valign(mode):
    import matplotlib.pyplot as plt
    lines = {}
    for va in D.HEADING_VALIGNS:
        fig, info = D.plot_dotplot(_tidy(), theme_headings=mode, theme_valign=va, cell_mm=3.4)
        assert info["raised_themes"] == []
        lines[va] = _base_lines(fig)
        plt.close(fig)
    # as before: the lowest edge on one line, so a heading with a 'y' stands higher than one without
    assert lines["edge"]["Glycolysis"][1] > lines["edge"]["Basal"][1] + 0.5
    assert len({round(last, 3) for _, last in lines["bottom"].values()}) == 1
    assert len({round(first, 3) for first, _ in lines["top"].values()}) == 1
    two = lines["top"]["Proximal\ntubule"]
    assert two[0] > two[1]                                  # its second line reaches down toward the bracket


def test_theme_wrap_none_and_wrong_values():
    import matplotlib.pyplot as plt
    for mode in ("raise", "level"):
        fig, _ = D.plot_dotplot(_tidy(), theme_headings=mode, theme_wrap="none", cell_mm=3.4)
        heads = [t.get_text() for t in fig.axes[0].texts if t.get_text()]
        assert "Immune / lymphoid cells" in heads and "Proximal\ntubule" in heads   # own line break kept
        plt.close(fig)
    fig, _ = D.plot_dotplot(_tidy(), theme_headings="level", cell_mm=3.4)
    assert "Immune /\nlymphoid\ncells" in [t.get_text() for t in fig.axes[0].texts]
    plt.close(fig)
    with pytest.raises(UserFixableError, match="edge, bottom, top"):
        D.plot_dotplot(_tidy(), theme_valign="middle")
    with pytest.raises(UserFixableError, match="auto or none"):
        D.plot_dotplot(_tidy(), theme_wrap="always")


def test_dotplot_records_the_heading_options_only_when_given(tmp_path, run_json, pb):
    code, _ = dotplot(run_json, pb, tmp_path / "plain")
    assert code == 0
    params = _record(tmp_path / "plain")["params"]
    assert "theme_valign" not in params and "theme_wrap" not in params
    code, res = dotplot(run_json, pb, tmp_path / "x", "--theme-valign", "bottom", "--theme-wrap", "none")
    assert code == 0, res.get("message")
    params = _record(tmp_path / "x")["params"]
    assert params["theme_valign"] == "bottom" and params["theme_wrap"] == "none"
    code, res = dotplot(run_json, pb, tmp_path / "y", "--set", "theme-valign=top")
    assert code == 0 and _record(tmp_path / "y")["params"]["theme_valign"] == "top"
    code, res = dotplot(run_json, pb, tmp_path / "z", "--set", "theme-valign=middle")
    assert code == 4
