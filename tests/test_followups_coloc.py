"""Follow-ups to `coloc calls` and `plot coloc` after their first use in a Runbook.

1. `coloc calls` (and `figures compose`) as a notebook step: their Records name their input files the way every
   other command does (inputs.files), each file found and hashed, and reading a Record whose inputs are a list (as
   the earlier version wrote them) does not stop a notebook.
2. One rule decides how many regions a replicated pair needs (exact for 2/3), and `plot coloc` (figure, drawn table,
   caption) agrees with `coloc calls`, also on a calls table written with the share rounded to 0.666667.
4. The caption of `plot coloc` says "draft names" only when draft names are shown.
8. `plot coloc --label-mode`: the help says which mode gives 'K name'.

Offline: hand-made pairs tables (as in test_coloc) and the small notebook Runbook of tests/helpers."""

import json
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX, record_index as RI
from helpers import notebooks as NB
from test_coloc import pairs_row

# ================================================================ synthetic tables

# partner -> [(region, kind)]: 'up' a clear call above x1, 'ns' a testable region without a call
CASES = {
    "31": ["up"] * 4 + ["ns"] * 2,               # 4 of 6: replicated (needs 4)
    "32": ["up"] * 6 + ["ns"] * 3,               # 6 of 9: replicated (needs 6)
    "33": ["up"] * 3 + ["ns"] * 3,               # 3 of 6: not replicated
}
REGIONS = [f"R{i}" for i in range(1, 10)]


def replication_tables():
    """Soft and hard pairs tables of focus 7 against 31, 32, 33 over up to nine regions."""
    S, H = [], []
    for b, kinds in CASES.items():
        for roi, kind in zip(REGIONS, kinds):
            lo, hi = (1.5, 2.6) if kind == "up" else (0.8, 2.6)
            S.append(pairs_row(roi, b, 2.0, lo, hi))
            H.append(pairs_row(roi, b, 1.8, 1.4, 2.2, mode="hard"))
    return pd.DataFrame(S), pd.DataFrame(H)


def write_pairs(folder):
    folder.mkdir(parents=True, exist_ok=True)
    soft, hard = replication_tables()
    soft.to_csv(folder / "x.soft.pairs.tsv", sep="\t", index=False)
    hard.to_csv(folder / "x.hard.pairs.tsv", sep="\t", index=False)
    return folder / "x.soft.pairs.tsv", folder / "x.hard.pairs.tsv"


def _png(path, color, size=(40, 30)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


# ================================================================ 1. Records of coloc calls and figures compose

def test_a_record_whose_inputs_are_a_list_is_read(tmp_path):
    """A Record of the earlier `coloc calls` (inputs a list of {file}) gives its files and does not raise."""
    a = tmp_path / "a.tsv"
    a.write_text("x\n1\n")
    rec = {"argv": ["cartoagent", "coloc", "calls"], "cwd": str(tmp_path), "outputs": [],
           "inputs": [{"file": "a.tsv", "sha256": "0"}, {"file": "gone/b.tsv"}]}
    (tmp_path / "gone").mkdir()
    st = RI.Step(tmp_path / "x.coloc-calls.provenance.json", rec)
    refs, missing = RI.file_refs(st)
    assert refs == [str(a.resolve())] and missing == [str((tmp_path / "gone" / "b.tsv").resolve())]
    # any other shape of `inputs` is passed over
    for odd in ("a.tsv", 3, None, ["a.tsv"]):
        RI.file_refs(RI.Step(tmp_path / "y.provenance.json", dict(rec, inputs=odd)))


def test_coloc_calls_and_compose_records_name_files_like_other_commands(tmp_path, run_json):
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    rec = json.loads((tmp_path / "x.coloc-calls.provenance.json").read_text())
    assert isinstance(rec["inputs"], dict)
    files = rec["inputs"]["files"]
    assert [f["file"] for f in files] == [str(soft), str(hard)]
    assert all(len(f["sha256"]) == 64 and f["size"] > 0 for f in files)
    _png(tmp_path / "a.png", "red")
    _png(tmp_path / "b.png", "blue")
    code, p = run_json("figures", "compose", "--row", f"{tmp_path / 'a.png'},{tmp_path / 'b.png'}", "--dpi", "50",
                       "-o", str(tmp_path / "page"))
    assert code == 0, p
    rec = json.loads((tmp_path / "page.compose.provenance.json").read_text())
    assert [f["file"] for f in rec["inputs"]["files"]] == [str(tmp_path / "a.png"), str(tmp_path / "b.png")]
    assert all(len(f["sha256"]) == 64 for f in rec["inputs"]["files"])


def test_coloc_calls_and_compose_as_notebook_steps(checkout, workspace, monkeypatch, run_json):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import notebook as NBK
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS"):
        monkeypatch.delenv(name, raising=False)
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    soft, hard = write_pairs(fx.loose / "results" / "coloc")
    a, b = _png(fx.loose / "results" / "a.png", "red"), _png(fx.loose / "results" / "b.png", "blue")
    NB.write_nb(fx.loose_nb, [
        "from cartoagent.nb import notebook\n\n"
        'nb = notebook(needs=[], makes=["results/coloc/x7.calls.tsv", "results/coloc/x7.replication.tsv", '
        '"results/page.compose.png"])',
        'nb.step("coloc calls", "results/coloc/x.soft.pairs.tsv", "results/coloc/x.hard.pairs.tsv", focus="7", '
        'radius=15, out="results/coloc/x7")',
        'nb.step("figures compose", row="results/a.png,results/b.png", dpi=50, out="results/page")'])
    code, out = run_json("notebook", "run", "02-loose", "--runbook", str(fx.root))
    assert code == 0, out.get("message")
    calls = fx.loose / "results" / "coloc" / "x7.calls.tsv"
    page = fx.loose / "results" / "page.compose.png"
    assert calls.is_file() and page.is_file()
    # the run file lists what each step read
    run = NB.read_runfile(fx.loose_nb)
    reads = {r["path"] if isinstance(r, dict) else r for st in run["steps"] for r in st.get("reads", [])}
    for f in (soft, hard, a, b):
        assert fx.rel(f) in reads, (f, reads)
    # and the Records are indexed as the notebook reads them: input files typed relative to the unit folder, each
    # one found and hashed
    for rp, want in ((calls.with_name("x7.coloc-calls.provenance.json"), [soft, hard]),
                     (page.with_name("page.compose.provenance.json"), [a, b])):
        rec = json.loads(rp.read_text())
        st = RI.Step(rp, dict(rec, cwd=str(fx.loose)))
        refs, missing = RI.file_refs(st)
        assert {str(f.resolve()) for f in want} <= set(refs) and not missing
        assert [f["file"] for f in rec["inputs"]["files"]] == [fx.rel(f)[len("common/02-loose/"):] for f in want]
        assert all(len(f["sha256"]) == 64 and f["size"] > 0 for f in rec["inputs"]["files"])


# ================================================================ 2. replicated: one rule, exact for 2/3

def test_the_share_is_read_exactly():
    for text in ("2/3", "4/6", "0.667", "0.666667", 0.666667, np.float64(0.666667), 2 / 3, Fraction(2, 3)):
        assert CX.as_share(text) == Fraction(2, 3), text
    assert CX.as_share("0.666666") == Fraction(333333, 500000)       # not the rounding of 2/3: kept as typed
    assert CX.as_share("0.3") == Fraction(3, 10) and CX.as_share("0.5") == Fraction(1, 2)
    assert CX.as_share("1") == 1 and CX.as_share("0.333") == Fraction(1, 3)
    # a two-digit share is the percentage typed, never a nearby fraction (0.55 is close to 6/11, 0.62 to 5/8)
    for text, want in (("0.55", Fraction(11, 20)), ("0.67", Fraction(67, 100)), ("0.62", Fraction(31, 50)),
                       (0.55, Fraction(11, 20)), ("0.33", Fraction(33, 100))):
        assert CX.as_share(text) == want, text
    assert CX.needed(11, "0.55") == 7 and CX.needed(6, "0.67") == 5      # as before this change
    # the share typed while the count was wrong (0.666666) keeps working and is stored as typed
    assert [CX.needed(t, "0.666666") for t in (6, 9)] == [4, 6] and CX.share_text("0.666666") == "0.666666"
    for text in ("2/3", "0.5", "0.75", "0.666666", "1", "7/13"):
        assert CX.as_share(CX.share_text(CX.as_share(text))) == CX.as_share(text)   # written and read back
    assert CX.share_text(Fraction(2, 3)) == "2/3" and CX.share_text(Fraction(1, 2)) == "0.5"
    for bad in ("x", "1/0", "", None):
        with pytest.raises(CX.ColocInputError):
            CX.as_share(bad)
    assert [CX.needed(t, share) for t in (6, 9, 3) for share in ("2/3", 0.666667)] == [4, 4, 6, 6, 2, 2]
    assert CX.is_replicated(4, 0, 6, 0.666667) and CX.is_replicated(6, 0, 9, "0.666667")
    assert not CX.is_replicated(3, 0, 6, 0.666667)


def _expected(rep):
    r = rep.set_index("partner")
    assert r.loc["31", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [6, 4, 4, True]
    assert r.loc["32", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [9, 6, 6, True]
    assert r.loc["33", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [6, 3, 4, False]


def _draw_and_capture(monkeypatch):
    """Keep the text colours of the counts column that `plot coloc` draws."""
    from cartoagent.commands._plot import coloc as PC
    seen = {}
    real = PC.draw

    def spy(cells, summ, *a, **kw):
        fig, W, H, info = real(cells, summ, *a, **kw)
        texts = {t.get_text(): t.get_color() for ax in fig.axes for t in ax.texts}
        seen.update({p: texts.get(t) for p, t in zip(summ["partner"].astype(str), summ["disk_text"])})
        return fig, W, H, info
    monkeypatch.setattr(PC, "draw", spy)
    return seen


@pytest.mark.parametrize("old", [False, True], ids=["as written now", "share rounded to 0.666667"])
def test_table_figure_and_caption_agree_on_replicated(tmp_path, run_json, monkeypatch, old):
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    assert sorted(p["result"]["replicated"]) == ["31", "32"]
    assert p["result"]["rules"]["replication_share"] == "2/3"
    calls_path = tmp_path / "x.calls.tsv"
    calls = pd.read_csv(calls_path, sep="\t", dtype=str)
    assert set(calls["replication_share"]) == {"2/3"}                  # reads back exactly
    if old:                                     # as the committed version wrote it
        calls["replication_share"] = "0.666667"
        calls.to_csv(calls_path, sep="\t", index=False)
    rep = pd.read_csv(tmp_path / "x.replication.tsv", sep="\t", dtype={"partner": str})
    _expected(rep)
    seen = _draw_and_capture(monkeypatch)
    code, p = run_json("plot", "coloc", str(calls_path), "-o", str(tmp_path / "fig"))
    assert code == 0, p
    assert sorted(p["result"]["replicated"]) == ["31", "32"]
    assert seen["31"] == "black" and seen["32"] == "black" and seen["33"] != "black"   # text colour in the figure
    drawn = pd.read_csv(tmp_path / "fig.coloc.tsv", sep="\t", dtype={"partner": str})
    counts = drawn[drawn.part == "counts"].set_index("partner")
    assert counts["replicated"].astype(str).str.lower().map({"true": True, "false": False}).to_dict() == \
        rep.set_index("partner")["replicated"].to_dict()                # the drawn table = replication.tsv
    assert counts.loc[["31", "32", "33"], "needed"].tolist() == [4, 6, 4]
    cap = (tmp_path / "fig.coloc.caption.md").read_text()
    assert "2 of 3 partners are replicated" in cap and "at least 2/3 of" in cap


# ================================================================ 4. draft names in the caption

def _names(path, rows):
    pd.DataFrame([{"K": k, "name": n, "status": s, "evidence_top_genes": "", "evidence_source": "",
                   "note": ""} for k, n, s in rows]).to_csv(path, sep="\t", index=False)
    return path


def test_caption_says_draft_names_only_when_they_are_shown(tmp_path, run_json):
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    calls = str(tmp_path / "x.calls.tsv")
    approved = _names(tmp_path / "approved.tsv", [(31, "Alpha cells", "approved"), (32, "Beta cells", "approved"),
                                                  (33, "Gamma cells", "approved"), (7, "Focus cells", "approved")])
    drafts = _names(tmp_path / "drafts.tsv", [(31, "Alpha cells", "approved"), (32, "Beta cells", "draft")])

    def caption(*opts):
        code, p = run_json("plot", "coloc", calls, *opts, "-o", str(tmp_path / "fig"))
        assert code == 0, p
        rec = json.loads((tmp_path / "fig.coloc.plot.provenance.json").read_text())
        return (tmp_path / "fig.coloc.caption.md").read_text(), p["result"], rec

    for opts in ((), ("--names", f"L:{approved}"), ("--names", f"L:{drafts}")):   # draft rows not applied
        cap, res, rec = caption(*opts)
        assert "draft" not in cap.lower(), opts
        assert res.get("names_note") is None and rec["params"].get("names_note") is None
    cap, res, rec = caption("--names", f"L:{drafts}", "--draft-names")
    assert "draft names" in cap and res["names_note"] == "draft names"
    assert rec["params"]["names_note"] == "draft names"
    # names a draft-names run of `coloc` wrote into the pairs tables: the calls Record says so, and the figure too
    for f in (soft, hard):
        rec = {"argv": ["cartoagent", "coloc"], "outputs": [str(f)], "inputs": {}, "params": {},
               "names": {"toy": {"L": {"draft_used": True}}}}
        (tmp_path / f.name.replace(".pairs.tsv", ".coloc.provenance.json")).write_text(json.dumps(rec))
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0 and p["result"]["names_note"] == "draft names"
    cap, res, rec = caption()
    assert "draft names" in cap and rec["params"]["names_note"] == "draft names"
    # ... unless every shown label is renamed by an approved row
    cap, res, rec = caption("--names", f"L:{approved}")
    assert "draft" not in cap.lower() and rec["params"].get("names_note") is None
    cap, res, rec = caption("--names", f"L:{drafts}")          # 33 and the focus keep the names of the draft run
    assert "draft names" in cap


# ================================================================ 8. label modes

def test_label_mode_help_says_which_mode_gives_k_name(capsys, tmp_path, run_json):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["plot", "coloc", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "members:name gives 'K name'" in text and "K:name (default" in text
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    for mode, want in (("K:name", "31:P31"), ("members:name", "31 P31")):
        code, p = run_json("plot", "coloc", str(tmp_path / "x.calls.tsv"), "--label-mode", mode,
                           "-o", str(tmp_path / mode.replace(":", "_")))
        assert code == 0, p
        drawn = pd.read_csv(tmp_path / f"{mode.replace(':', '_')}.coloc.tsv", sep="\t", dtype={"partner": str})
        assert drawn[drawn.part == "counts"].set_index("partner").at["31", "label"] == want


def test_an_image_whose_record_has_list_inputs_can_become_a_display_item(checkout, workspace, monkeypatch):
    """`figures add` traces an image made by the earlier `figures compose` (its Record lists the inputs) without
    stopping on that list."""
    from cartoagent import item_notebook as N
    monkeypatch.chdir(workspace)
    fx = NB.fixture_runbook(workspace / "personal", made=True)
    root = fx.root
    made = _png(root / "common" / "01-tiles" / "cache" / "try" / "page.compose.png", "white")
    rec = {"argv": ["cartoagent", "figures", "compose", "--row", f"{NB.TILE_A},{NB.TILE_B}", "--out",
                    "common/01-tiles/cache/try/page"], "cwd": str(root), "time": "2026-11-20T10:00:00",
           "inputs": [{"file": str(root / NB.TILE_A)}, {"file": str(root / NB.TILE_B)}], "outputs": [str(made)],
           "params": {}}
    (made.parent / "page.compose.provenance.json").write_text(json.dumps(rec))
    plan = N.add_image(root, made, name="page", dry_run=True)
    assert plan["needs"] == [f"../../{NB.TILE_A}", f"../../{NB.TILE_B}"]
    assert plan["makes"] == ["results/page.compose.png"]
