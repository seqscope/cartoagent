"""The cell forms of the Report notebook in `cartoagent.nb`: nb.number, nb.figure, nb.sankey, nb.data_table,
nb.judgement, nb.claim and nb.lead, on the fixture of tests/helpers/summary.py.

The cells run as plain Python, in the order of the saved notebook (`nb._cell(index)` says which cell is running);
no kernel, no network. The code of the packages built beside this one (cartoagent.report.claims and the three
check functions of cartoagent.report.spec) is replaced by the stand-ins of helpers.summary, which have the
signatures fixed in cartoagent.report.shapes. One test runs the same cells with nothing replaced
(test_real_claims_and_checks_give_the_same_collected_file); tests/test_nb_run.py does so in a real session.
"""

import json
import re
import sys
import types

import pytest
import yaml

import cartoagent.report as R
from cartoagent import __version__
from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent import tools
from cartoagent.notebook import hashing, runfile, status
from cartoagent.report import shapes, spec
from helpers import notebooks as NB
from helpers import summary as S

CLAIMS_REL = "summary/claims.yaml"
NOT_AN_ITEM = "is not a display item"
TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"
FORMS = 13                                         # calls of a cell form in the fixture's Report notebook
TEXTS = FORMS + 1                                  # ... and the lines the first cell shows about the needs list
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


@pytest.fixture
def shown(monkeypatch):
    """Every text the cells show, in order."""
    out = []

    def display(bundle, metadata=None, display_id=None, update=False):
        out.append(bundle.get("text/markdown") or bundle.get("text/plain") or "")
        return display_id

    monkeypatch.setattr(nbmod, "_display", display)
    return out


@pytest.fixture
def fx(tmp_path, monkeypatch, shown):
    """The Runbook on the new route, its Report notebook not yet run, with the stand-ins in place."""
    monkeypatch.chdir(tmp_path)                        # the helper changes the working folder: put it back after
    for name in (NBK.ENV_CLEAN_RUN, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    fake = types.ModuleType("cartoagent.report.claims")
    fake.load, fake.quoted = S.claims_load, S.claims_quoted
    monkeypatch.setitem(sys.modules, "cartoagent.report.claims", fake)
    monkeypatch.setattr(R, "claims", fake, raising=False)
    for name in ("check_typed_percentages", "check_draft_names", "check_display_item"):
        monkeypatch.setattr(spec, name, getattr(S, name), raising=False)
    return S.fixture_summary(tmp_path)


def run_cells(monkeypatch, fx, last=None):
    """Run the code cells of the Report notebook in order, up to the cell at index `last`; return the helper."""
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(fx.notebook))
    ns = {}
    for row in hashing.cells(fx.notebook):
        if row["type"] != "code" or (last is not None and row["index"] > last):
            continue
        if "nb" in ns:
            ns["nb"]._cell(row["index"])
        exec(row["source"], ns)                        # noqa: S102 - the fixture's own cells
    return ns["nb"]


def rewrite(fx, changes):
    """Write the Report notebook again with some cells replaced: {index: new source}."""
    cells = list(S.SUMMARY_CELLS)
    for i, source in changes.items():
        cells[i] = source
    NB.write_nb(fx.notebook, cells)


def collected(fx):
    return json.loads((fx.summary / shapes.COLLECTED_FILE).read_text(encoding="utf-8"))


def entries(fx, partial=False):
    return runfile.load(fx.notebook, partial=partial)["steps"]


def reads_of(fx, cell, partial=False):
    """The paths each entry of one cell read, one set per helper call, in the order of the calls."""
    sha = {r["index"]: r for r in hashing.cells(fx.notebook)}[cell]["cell_sha256"]
    return [{f["path"] for f in e["reads"]} for e in entries(fx, partial) if e["cell_sha256"] == sha]


def clean_block(fx):
    return {"ok": True, "date": NB.CLEAN_DATE, "code_sha256": hashing.code_sha256(fx.notebook), "seconds": 1,
            "cartoagent": {"version": __version__, "commit": None}}


def summary_row(fx):
    judged = status.judge(fx.root)
    assert NBK.status_problems(judged) == []
    return next(r for r in judged["notebooks"] if r["notebook"] == fx.rel(fx.notebook))


# ---------------------------------------------------------------- the cells are step cells

def test_cells_of_the_forms_are_step_cells_that_get_entries(fx):
    rows = {r["index"]: r for r in hashing.cells(fx.notebook)}
    for i in (S.CELL_NUMBERS, S.CELL_SHARE, S.CELL_ITEM_FIGURE, S.CELL_FIGURE, S.CELL_SANKEY, S.CELL_TABLE,
              S.CELL_JUDGEMENT, *S.CELL_CLAIMS, S.CELL_LEAD):
        assert rows[i]["kind"] == "step" and rows[i]["records"] is True, rows[i]["source"]
    assert set(hashing.REPORT_CALLS) <= set(hashing.HELPER_CALLS) & set(hashing.RECORDING_CALLS)
    assert hashing.classify('x = nb.number("a", T, row={"k": 1}, col="c")') == "step"
    assert hashing.classify('for I in ["a", "b"]:\n    nb.claim(I)') == "step"
    assert hashing.classify('other.number("a", T, col="c")') == "free"
    # the result of a form is not carried to the cells below, like the result of any helper call
    assert hashing.carried('x = nb.number("a", T, row={"k": 1}, col="c")') == ""


# ---------------------------------------------------------------- each form on the fixture

def test_each_form_adds_its_part_to_the_collected_file(fx, monkeypatch):
    run_cells(monkeypatch, fx)
    c = collected(fx)
    assert shapes.collected_problems(c) == []
    assert c["notebook"] == "summary/notebooks/summary.ipynb"
    assert c["code_sha256"] == hashing.code_sha256(fx.notebook)
    assert c["claims_sha256"] == tools.sha256_file(fx.claims)
    assert list(c["numbers"]) == list(S.NUMBERS)
    n = c["numbers"]["share_a"]
    table = (fx.root / S.FLOW_TABLE).read_text().splitlines()
    cell = next(ln.split("\t")[2] for ln in table[1:] if ln.startswith("a\t"))
    assert n["value"] == float(cell) and n["display"] == f"{float(cell):.3f}" and n["error"] is None
    assert n["source"] == {"tsv": S.FLOW_TABLE, "row_index": 0, "col": "share"}
    assert (n["tsv"], n["row"], n["col"], n["format"]) == (S.FLOW_TABLE, {"tile": "a"}, "share", ".3f")
    assert n["label"] == "tile a, share of the red signal"
    assert c["numbers"]["size_a"]["value"] == NB.SIZE and c["numbers"]["size_a"]["display"] == str(NB.SIZE)
    figs = {f["id"]: f for f in c["figures"]}
    assert list(figs) == ["panel", "tile_a", "flow", "tiles"]          # the order of their cells
    panel = figs["panel"]
    assert (panel["kind"], panel["path"], panel["item"]) == ("image", NB.PANEL_PNG, S.ITEM_NAME)
    assert panel["display_item"] == {"name": S.ITEM_NAME, "status": "verified"}
    assert panel["record"] == S.PANEL_RECORD and panel["caption"] == "The two tiles side by side."
    assert panel["notebook"] == "items/01-panel/notebooks/01-panel.ipynb"
    assert c["clean"] is False                         # cells run by hand: not the file of a Clean run
    tile = figs["tile_a"]
    assert (tile["path"], tile["copy"], tile["item"], tile["display_item"]) == (NB.TILE_A, S.COPY, None, None)
    assert tile["record"] == S.TILES_RECORD and tile["notebook"] == "common/01-tiles/notebooks/01-tiles.ipynb"
    flow = figs["flow"]
    assert (flow["kind"], flow["path"], flow["image"]) == ("sankey", S.FLOW_JSON, S.FLOW_PNG)
    assert flow["record"] == S.FLOW_RECORD and flow["notebook"] == "common/03-flow/notebooks/03-flow.ipynb"
    tiles = figs["tiles"]
    assert (tiles["kind"], tiles["path"]) == ("table", NB.TILE_TABLE)
    assert (tiles["columns"], tiles["max_rows"]) == (S.TABLE_COLUMNS, S.TABLE_MAX_ROWS)
    assert c["judgements"] == [{"path": S.NAMES, "sha256": tools.sha256_file(fx.root / S.NAMES),
                                "record": S.NAMES_RECORD, "claims": ["c_names"]}]
    assert c["claims"] == ["c_size", "c_red", "c_names"] and c["lead"] is True
    assert c["errors"] == []
    # today's warning for an image that is not a Display item: the tile, and the image of the flow
    assert len(c["warnings"]) == 2 and all(NOT_AN_ITEM in w for w in c["warnings"])
    assert c["warnings"][0].startswith(f"item tile_a: {NB.TILE_A} ")
    assert c["warnings"][1].startswith(f"item flow: {S.FLOW_PNG} ")


def test_each_form_shows_its_short_text(fx, monkeypatch, shown):
    run_cells(monkeypatch, fx)
    assert shown[0] == "" or "working folder" not in shown[0]          # the first line is printed, not displayed
    by_start = {t.split("\n")[0]: t for t in shown}
    c = collected(fx)
    share = c["numbers"]["share_a"]["display"]
    assert by_start[f"`share_a` = **{share}**"].split("\n") == [
        f"`share_a` = **{share}**", "",
        f"- read from [{S.FLOW_TABLE}](../../{S.FLOW_TABLE}), row 1, column share",
        f"- Made by: [common/03-flow](../../{FLOW_NB}) (saved script scripts/flow.py)"]
    panel = by_start["`panel`: Both tiles"]
    assert panel.split("\n") == [
        "`panel`: Both tiles", "", "![panel.panel.png](../../items/01-panel/results/panel.panel.png)", "",
        "Tile a (left) and tile b (right).", "",               # the caption claims.yaml gives
        f"- Made by: [items/01-panel](../../{PANEL_NB}), the notebook of Display item {S.ITEM_NAME} "
        "(step `plot panel`)",
        f"- File: [{NB.PANEL_PNG}](../../{NB.PANEL_PNG})",
        f"- Display item {S.ITEM_NAME}: verified"]
    tile = by_start["`tile_a`: Tile a"]
    assert tile.split("\n") == [
        "`tile_a`: Tile a", "", "![tiles.a.png](../../common/01-tiles/results/tiles.a.png)", "", "Tile a alone.", "",
        f"- Made by: [common/01-tiles](../../{TILES_NB}) (saved script scripts/tiles.py)",
        f"- File: [{NB.TILE_A}](../../{NB.TILE_A})",
        "- Rebuilt by its notebook. It is not a Display item, so a new image is not compared with the old one.",
        f"- small copy: summary/{S.COPY} (written by `cartoagent report export`)"]
    # the warning for an image that is not a Display item is a plain sentence in the cell; the collected file,
    # which `report export` and the agent read, keeps the warning
    assert "warning" not in tile and NOT_AN_ITEM not in tile
    assert c["warnings"][0].startswith(f"item tile_a: {NB.TILE_A} {NOT_AN_ITEM}")
    flow = by_start[f"`flow`: Red signal by tile (flow: {S.FLOW_JSON})"]
    assert flow.split("\n")[2:] == [
        "![flow.sankey.png](../../common/03-flow/results/flow.sankey.png)", "", "Each tile's red sum.", "",
        f"- Made by: [common/03-flow](../../{FLOW_NB}) (saved script scripts/flow.py)",
        f"- Files: [{S.FLOW_JSON}](../../{S.FLOW_JSON}), [{S.FLOW_PNG}](../../{S.FLOW_PNG})",
        "- Rebuilt by its notebook. It is not a Display item, so a new image is not compared with the old one."]
    table = by_start[f"`tiles`: The tiles table (table: {NB.TILE_TABLE}, 2 rows)"]
    assert "tile  size  red_sum" in table and "mean_rgb" not in table.replace("red_sum", "")
    assert table.split("\n")[-2:] == [
        f"- Made by: [common/01-tiles](../../{TILES_NB}) (saved script scripts/tiles.py)",
        f"- File: [{NB.TILE_TABLE}](../../{NB.TILE_TABLE})"]
    names = by_start[f"`{S.NAMES}` (claim c_names rests on it)"]
    assert "Tile A" in names and names.endswith(nbmod.SAVED_FILE_LINE)
    assert names.split("\n")[-4:] == [
        f"- File: [{S.NAMES}](../../{S.NAMES})",
        "- a Judgement file: decided, not computed. Running notebooks does not change it.", "",
        nbmod.SAVED_FILE_LINE]
    red = by_start["`c_red` · partial · **Tile a carries about half of the red signal**"]
    assert f"Its share is **{share}** (red sum **{c['numbers']['red_a']['display']}**" in red
    # a reference to a figure, flow or table is named, and does not look like a link (it is not one here)
    assert "*flow: Red signal by tile*" in red and "{{" not in red and "[" not in red
    assert f"- tile a, share of the red signal: {share}" in red and "- *figure: Tile a* (tile a alone)" in red
    assert "- *table: The tiles table*" in red
    assert "they follow *claim: The two tiles have the same size*." in \
        by_start["`c_names` · open · **The tile names are settled**"]
    assert "- Draw a third tile." in red and red.endswith(nbmod.SAVED_FILE_LINE)
    lead = by_start["**toy: findings**"]
    assert f"Tile a carries **{share}** of the red signal" in lead and "- Dataset: none" in lead
    assert "**How the tiles were made**" in lead and "- Is a third tile needed? (claim c_red)" in lead
    assert lead.endswith(nbmod.SAVED_FILE_LINE)


def test_stored_cell_text_holds_no_time_and_no_machine_path(fx, monkeypatch, shown, tmp_path):
    run_cells(monkeypatch, fx)
    first = list(shown)
    assert len(first) == TEXTS                         # the first cell's lines, then one text per call of a form
    for text in first:
        assert str(tmp_path) not in text and str(fx.root) not in text and "/Users/" not in text
        assert not re.search(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d|\d\d:\d\d:\d\d", text), text
        assert nbmod.NOT_RECORDED not in text
    del shown[:]
    run_cells(monkeypatch, fx)                         # a second session shows the same text
    assert shown == first
    c = json.dumps(collected(fx))
    assert str(tmp_path) not in c


# ---------------------------------------------------------------- the run-file entries

def test_reads_of_each_call_are_the_files_of_the_table_and_nothing_else(fx, monkeypatch):
    run_cells(monkeypatch, fx)
    obj = runfile.load(fx.notebook)
    assert NBK.runfile_problems(obj) == []
    assert len(obj["steps"]) == 13
    for e in obj["steps"]:
        assert e["record"] is None and e["needs"] == [] and e["writes"] == [] and e["datasets"] == []
        assert e["command"].startswith("nb.") and e["clean"] is False
        for f in e["reads"]:
            assert f["sha256"] == tools.sha256_file(fx.root / f["path"])
    assert [e["command"] for e in obj["steps"]] == \
        ["nb.number"] * 4 + ["nb.figure"] * 2 + ["nb.sankey", "nb.data_table", "nb.judgement"] \
        + ["nb.claim"] * 3 + ["nb.lead"]
    assert reads_of(fx, S.CELL_NUMBERS) == [{NB.TILE_TABLE}] * 3       # three calls in one cell, three entries
    assert reads_of(fx, S.CELL_SHARE) == [{S.FLOW_TABLE}]
    assert reads_of(fx, S.CELL_ITEM_FIGURE) == [{NB.PANEL_PNG, S.PANEL_RECORD, S.PANEL_ITEM, S.PANEL_CAPTION}]
    assert reads_of(fx, S.CELL_FIGURE) == [{NB.TILE_A, S.TILES_RECORD}]
    assert reads_of(fx, S.CELL_SANKEY) == [{S.FLOW_JSON, S.FLOW_PNG, S.FLOW_RECORD}]
    assert reads_of(fx, S.CELL_TABLE) == [{NB.TILE_TABLE, S.TILES_RECORD}]
    assert reads_of(fx, S.CELL_JUDGEMENT) == [{S.NAMES, S.NAMES_RECORD}]
    for i in (*S.CELL_CLAIMS, S.CELL_LEAD):
        assert reads_of(fx, i) == [{CLAIMS_REL}]
    # no cell reads the record of re-checks that an earlier version kept
    assert not any(f["path"].endswith(shapes.OLD_CHECKED_FILE) for e in obj["steps"] for f in e["reads"])


def test_figure_with_a_caption_file_reads_it(fx, monkeypatch, shown):
    cap = fx.root / "common/01-tiles/results/tiles.a.caption.md"
    cap.write_text("Tile a, drawn from the seed.\n")
    words = yaml.safe_load(fx.claims.read_text())
    del words["figures"]["tile_a"]["caption"]
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False))
    run_cells(monkeypatch, fx, last=S.CELL_FIGURE)
    assert reads_of(fx, S.CELL_FIGURE) == [{NB.TILE_A, S.TILES_RECORD, fx.rel(cap)}]
    assert collected(fx)["figures"][1]["caption"] == "Tile a, drawn from the seed."
    assert "Tile a, drawn from the seed." in shown[-1]


def test_clean_run_of_the_report_notebook_is_not_undeclared(fx, monkeypatch):
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    run_cells(monkeypatch, fx)
    assert runfile.load(fx.notebook) is None           # the steps are collected in the partial file
    assert len(entries(fx, partial=True)) == 13 and all(e["clean"] for e in entries(fx, partial=True))
    runfile.finish_clean(fx.notebook, clean_block(fx))
    row = summary_row(fx)
    assert "undeclared" not in row["categories"], row["why"]
    assert row["categories"] == ["up-to-date"] and row["out_of_date"] is False and row["run_clean"] is True
    # a table the Report reads changes: the Report notebook is out of date
    table = fx.root / NB.TILE_TABLE
    table.write_text(table.read_text() + "c\t24\t1\t0\n")
    row = summary_row(fx)
    assert "input-changed" in row["categories"] and row["out_of_date"] is True
    assert any(y.get("path") == NB.TILE_TABLE for y in row["why"])


def test_collected_file_says_whether_a_clean_run_wrote_it(fx, monkeypatch):
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    run_cells(monkeypatch, fx)
    whole = collected(fx)
    assert whole["clean"] is True and len(whole["numbers"]) == 4 and whole["lead"] is True
    # one cell run again by hand in a new session: the file now holds a part only, and says so
    monkeypatch.delenv(NBK.ENV_CLEAN_RUN)
    run_cells(monkeypatch, fx, last=S.CELL_NUMBERS)
    part = collected(fx)
    assert part["clean"] is False and part["code_sha256"] == whole["code_sha256"]
    assert len(part["numbers"]) == 3 and part["claims"] == [] and part["lead"] is False
    assert shapes.collected_problems(part) == []


def test_real_claims_and_checks_give_the_same_collected_file(tmp_path, monkeypatch, shown):
    """The fixture's cells with nothing replaced: the real cartoagent.report.claims and the real check
    functions of cartoagent.report.spec."""
    from cartoagent.report import claims as real
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    assert sys.modules["cartoagent.report.claims"] is real and real.load is not S.claims_load
    assert spec.check_display_item is not S.check_display_item
    real_fx = S.fixture_summary(tmp_path)
    run_cells(monkeypatch, real_fx)
    c = collected(real_fx)
    assert shapes.collected_problems(c) == [] and c["errors"] == []
    assert len(c["warnings"]) == 2 and all(NOT_AN_ITEM in w for w in c["warnings"])
    assert c["warnings"][0].startswith(f"item tile_a: {NB.TILE_A} ")
    assert c["warnings"][1].startswith(f"item flow: {S.FLOW_PNG} ")
    assert c["claims"] == ["c_size", "c_red", "c_names"] and c["lead"] is True
    assert c["claims_sha256"] == tools.sha256_file(real_fx.claims)
    assert real.unmatched(real.load(real_fx.claims), c["numbers"], [f["id"] for f in c["figures"]]) == []
    assert len(shown) == TEXTS and not any(nbmod.NOT_RECORDED in t for t in shown)


def test_claims_yaml_edit_makes_the_report_notebook_out_of_date(fx, monkeypatch):
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    run_cells(monkeypatch, fx)
    runfile.finish_clean(fx.notebook, clean_block(fx))
    fx.claims.write_text(fx.claims.read_text() + "subtitle: round one\n")
    row = summary_row(fx)
    assert any(y.get("category") == "input-changed" and y.get("path") == CLAIMS_REL for y in row["why"])


def test_text_that_is_not_in_the_saved_file_is_not_recorded(fx, monkeypatch, shown):
    nb = run_cells(monkeypatch, fx, last=S.CELL_NUMBERS)
    before = entries(fx)
    nb._cell(source='nb.number("extra", TILES, row={"tile": "b"}, col="size")')
    nb.number("extra", "../" + NB.TILE_TABLE, row={"tile": "b"}, col="size")
    assert entries(fx) == before
    assert nbmod.NOT_RECORDED in shown[-1]
    assert collected(fx)["numbers"]["extra"]["value"] == NB.SIZE     # the part is collected all the same


# ---------------------------------------------------------------- a number that is missing

@pytest.mark.parametrize("cell, message", [
    ('nb.number("share_a", SHARES, row={"tile": "zz"}, col="share", format=".3f")', "matches 0 rows"),
    ('nb.number("share_a", SHARES, row={"tile": "a"}, col="nope")', "column 'nope' not in"),
    ('nb.number("share_a", "../common/03-flow/results/none.tsv", row={"tile": "a"}, col="share")',
     "table not found"),
])
def test_number_that_is_missing_fails_the_cell_or_is_collected_as_missing(fx, monkeypatch, shown, cell, message):
    rewrite(fx, {S.CELL_SHARE: cell})
    with pytest.raises(nbmod.StepFailed) as e:
        run_cells(monkeypatch, fx)
    assert e.value.exit_code == 4 and e.value.command == "nb.number"
    assert e.value.message.startswith("nb.number: number share_a: ") and message in e.value.message
    assert str(fx.root) not in str(e.value)
    assert "share_a" not in collected(fx)["numbers"] and reads_of(fx, S.CELL_SHARE) == []
    # with the switch the export sets, the number is collected as missing and the other cells run
    monkeypatch.setenv(shapes.ENV_COLLECT, "1")
    del shown[:]
    run_cells(monkeypatch, fx)
    c = collected(fx)
    assert shapes.collected_problems(c) == []
    n = c["numbers"]["share_a"]
    assert (n["value"], n["display"], n["source"]) == (None, "MISSING", None) and message in n["error"]
    assert c["errors"] == [f"number share_a: {n['error']}"]
    assert list(c["numbers"]) == list(S.NUMBERS) and c["claims"] == ["c_size", "c_red", "c_names"] and c["lead"]
    assert any(t.startswith("`share_a` = **MISSING** (") for t in shown)
    assert any("Its share is **MISSING**" in t for t in shown)
    want = [set()] if "table not found" in message else [{S.FLOW_TABLE}]
    assert reads_of(fx, S.CELL_SHARE) == want


def test_number_that_matches_two_rows_fails(fx, monkeypatch):
    rewrite(fx, {S.CELL_SHARE: 'nb.number("any", TILES, row={"size": %d}, col="red_sum")' % NB.SIZE})
    with pytest.raises(nbmod.StepFailed, match="matches 2 rows"):
        run_cells(monkeypatch, fx, last=S.CELL_SHARE)


def test_failed_form_is_noted_in_a_clean_run(fx, monkeypatch):
    rewrite(fx, {S.CELL_SHARE: 'nb.number("share_a", SHARES, row={"tile": "zz"}, col="share")'})
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    with pytest.raises(nbmod.StepFailed):
        run_cells(monkeypatch, fx)
    fail = runfile.load(fx.notebook, partial=True)["last_failure"]
    assert (fail["kind"], fail["exit_code"], fail["cell_index"]) == ("step", 4, S.CELL_SHARE)
    assert "matches 0 rows" in fail["message"]


def test_clean_run_that_collected_a_missing_number_is_not_up_to_date(fx, monkeypatch):
    rewrite(fx, {S.CELL_SHARE: 'nb.number("share_a", SHARES, row={"tile": "zz"}, col="share")'})
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    monkeypatch.setenv(shapes.ENV_COLLECT, "1")
    run_cells(monkeypatch, fx)                         # no cell fails: the export collects what it can
    c = collected(fx)
    assert c["clean"] is True and len(c["errors"]) == 1 and c["numbers"]["share_a"]["display"] == "MISSING"
    by_clean = {e["clean"] for e in entries(fx, partial=True) if e["command"] != "nb.number"}
    numbers = [e["clean"] for e in entries(fx, partial=True) if e["command"] == "nb.number"]
    assert by_clean == {True} and numbers == [True, True, True, False]   # the entry of the missing number
    runfile.finish_clean(fx.notebook, clean_block(fx))
    row = summary_row(fx)
    assert row["out_of_date"] is True and row["run_clean"] is False
    assert {"detail": "not-run-clean", "cells": [S.CELL_SHARE]} in row["why"]
    judged = status.judge(fx.root)
    assert judged["clean"] is False and fx.rel(fx.notebook) in judged["out_of_date"]


# ---------------------------------------------------------------- the two files must agree

def test_claim_that_cites_what_no_cell_above_defined_fails(fx, monkeypatch):
    cells = dict(enumerate(S.SUMMARY_CELLS))
    rewrite(fx, {S.CELL_SHARE: cells[S.CELL_CLAIMS[1]], S.CELL_CLAIMS[1]: cells[S.CELL_SHARE]})
    with pytest.raises(nbmod.StepFailed) as e:
        run_cells(monkeypatch, fx)
    m = e.value.message
    assert m.startswith("nb.claim: claim c_red: ")
    assert "{{num:share_a}} is not defined by a cell above (nb.number)" in m
    assert "{{item:flow}} is not defined by a cell above" in m and "{{item:tiles}}" in m
    assert "red_a" not in m
    assert collected(fx)["claims"] == []


def test_claim_that_is_not_in_the_words_file_fails(fx, monkeypatch):
    rewrite(fx, {S.CELL_CLAIMS[0]: 'nb.claim("c_none")'})
    with pytest.raises(nbmod.StepFailed, match=r"no claim 'c_none' \(its claims: c_size, c_red, c_names\)"):
        run_cells(monkeypatch, fx)


def test_lead_fails_for_words_about_a_figure_no_cell_defines(fx, monkeypatch):
    rewrite(fx, {S.CELL_FIGURE: "NOTE = 1"})            # tile_a is cited by c_red and has words in claims.yaml
    with pytest.raises(nbmod.StepFailed, match=r"claim c_red: \{\{item:tile_a\}\} is not defined"):
        run_cells(monkeypatch, fx)
    rewrite(fx, {})
    words = yaml.safe_load(fx.claims.read_text())
    words["figures"]["ghost"] = {"title": "A figure with no cell"}
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False))
    with pytest.raises(nbmod.StepFailed) as e:
        run_cells(monkeypatch, fx)
    assert e.value.command == "nb.lead" and "`figures: ghost` has words but no cell defines" in e.value.message
    assert collected(fx)["lead"] is False and collected(fx)["claims"] == ["c_size", "c_red", "c_names"]


def test_lead_fails_for_a_judgement_of_an_unknown_claim(fx, monkeypatch):
    rewrite(fx, {S.CELL_JUDGEMENT: f'nb.judgement("../{S.NAMES}", claims=["c_gone"])'})
    with pytest.raises(nbmod.StepFailed, match="names claim c_gone, which is not in claims.yaml"):
        run_cells(monkeypatch, fx)


def test_missing_words_file_stops_claim_but_not_figure(fx, monkeypatch, shown):
    fx.claims.unlink()
    with pytest.raises(nbmod.StepFailed, match="summary/claims.yaml is not there"):
        run_cells(monkeypatch, fx)
    assert [f["id"] for f in collected(fx)["figures"]] == ["panel", "tile_a", "flow", "tiles"]
    assert any(t.startswith("`panel`\n") and "The two tiles side by side." in t for t in shown)


def test_typed_percentage_is_a_warning(fx, monkeypatch, shown):
    words = yaml.safe_load(fx.claims.read_text())
    words["claims"][0]["statement"] += " About 50% of it."
    words["lead"] += " Roughly 12.5 % more."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False))
    run_cells(monkeypatch, fx)
    warned = [w for w in collected(fx)["warnings"] if "typed percentage" in w]
    assert [w.split(":")[0] for w in warned] == ["claim c_size.statement", "summary"]
    assert "50%" in warned[0] and "12.5%" in warned[1]
    assert any(t.startswith("`c_size`") and "- warning: claim c_size.statement: typed percentage" in t
               for t in shown)


def test_draft_names_and_unverified_item_are_warnings(fx, monkeypatch, shown):
    rec = fx.root / S.PANEL_RECORD
    obj = json.loads(rec.read_text())
    obj["params"] = {"names_note": "draft names"}
    rec.write_text(json.dumps(obj, indent=2) + "\n")
    item = fx.root / S.PANEL_ITEM
    obj = json.loads(item.read_text())
    obj["status"] = "unchecked"
    item.write_text(json.dumps(obj, indent=2) + "\n")
    run_cells(monkeypatch, fx, last=S.CELL_ITEM_FIGURE)
    c = collected(fx)
    assert c["figures"][0]["display_item"] == {"name": S.ITEM_NAME, "status": "unchecked"}
    assert len(c["warnings"]) == 2
    assert c["warnings"][0].startswith("item panel: drawn with draft names (panel.panel.plot.provenance.json)")
    assert c["warnings"][1].startswith(f"item panel: display item {S.ITEM_NAME} is unchecked")
    assert f"- Display item {S.ITEM_NAME}: unchecked" in shown[-1] and shown[-1].count("- warning: ") == 2
    # a caption that says so in claims.yaml takes the first warning away
    words = yaml.safe_load(fx.claims.read_text())
    words["figures"]["panel"]["caption"] = "Both tiles (draft names)."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False))
    run_cells(monkeypatch, fx, last=S.CELL_ITEM_FIGURE)
    assert [w.split(":")[1].strip()[:12] for w in collected(fx)["warnings"]] == ["display item"]


def test_file_with_no_record_says_so_and_does_not_say_what_made_it(fx, monkeypatch, shown):
    """A table written by hand, in no makes list. The cell sees only that no Record was found; whether a file
    was made by Free cell code is for `status.made_from` to say, which knows the notebooks."""
    loose = "common/02-loose/results/by-hand.tsv"
    (fx.root / loose).write_text("k\tv\na\t1\n")
    needs = S.SUMMARY_NEEDS + ["../" + loose]
    rewrite(fx, {1: S._declaration(needs), S.CELL_TABLE: f'nb.data_table("tiles", "../{loose}")'})
    run_cells(monkeypatch, fx, last=S.CELL_TABLE)
    part = collected(fx)["figures"][-1]
    assert (part["path"], part["record"], part["notebook"]) == (loose, None, None)
    assert "free_code" not in part and shapes.collected_problems(collected(fx)) == []
    assert shown[-1].endswith(nbmod.NO_RECORD_LINE) and nbmod.NO_RECORD_LINE == "- no Record found for this file"
    assert "made by code" not in shown[-1] and "not a cartoagent command" not in shown[-1]
    assert reads_of(fx, S.CELL_TABLE) == [{loose}]
    assert status.made_from(fx.root, loose)["kind"] == "no-notebook"


# ---------------------------------------------------------------- parts replace each other; a session starts anew

def test_part_with_the_same_id_replaces_the_older_one_and_a_session_starts_anew(fx, monkeypatch):
    nb = run_cells(monkeypatch, fx)
    first = collected(fx)
    for i in (S.CELL_FIGURE, S.CELL_NUMBERS, S.CELL_JUDGEMENT, S.CELL_CLAIMS[0], S.CELL_LEAD):
        nb._cell(i)
        exec({r["index"]: r for r in hashing.cells(fx.notebook)}[i]["source"],      # noqa: S102
             {"nb": nb, "TILES": "../" + NB.TILE_TABLE, "SHARES": "../" + S.FLOW_TABLE})
    again = collected(fx)
    assert again == first                              # same parts, same order, each warning once
    assert len(entries(fx)) == 13
    # a cell is changed and the notebook run in a new session: the part of the old cell is gone
    rewrite(fx, {S.CELL_NUMBERS: 'nb.number("size_a", TILES, row={"tile": "a"}, col="size")',
                 S.CELL_CLAIMS[1]: "NOTE = 2", S.CELL_SHARE: "NOTE = 1"})
    words = yaml.safe_load(fx.claims.read_text())
    words["lead"] = "Tile a is {{num:size_a}} pixels wide."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False))
    run_cells(monkeypatch, fx)
    c = collected(fx)
    assert list(c["numbers"]) == ["size_a"] and c["claims"] == ["c_size", "c_names"]
    assert c["code_sha256"] == hashing.code_sha256(fx.notebook) != first["code_sha256"]
    assert shapes.collected_problems(c) == []


# ---------------------------------------------------------------- what a cell may not say

@pytest.mark.parametrize("cell, message", [
    ('nb.figure("x")', "give the image's path, or item="),
    (f'nb.figure("x", "../{NB.TILE_A}", item="{S.ITEM_NAME}")', "one of the two"),
    ('nb.figure("x", item="no-such-item")', "no display item 'no-such-item'"),
    ('nb.figure("x", "../common/01-tiles/results/none.png")', "common/01-tiles/results/none.png: this image is not"),
    (f'nb.figure("x", "../{NB.TILE_A}", copy="img/x.webp")', "give a file name with no folder"),
    (f'nb.figure("a b", "../{NB.TILE_A}")', "the id 'a b' must be text of letters"),
    (f'nb.figure("lead", "../{NB.TILE_A}")', "the id 'lead' is kept for the lead text"),
    (f'nb.sankey("x", "../{S.FLOW_TABLE}")', "is not a JSON object"),
    (f'nb.sankey("x", "../{S.FLOW_JSON}", copy="x.webp")', "copy= needs image="),
    ('nb.data_table("x", TILES, columns=["tile", "nope"])', "has no column nope (it has: tile, size, red_sum"),
    ('nb.data_table("x", TILES, max_rows=0)', "max_rows must be a whole number above 0"),
    ('nb.judgement("../names/none.tsv")', "names/none.tsv: this saved file is not there"),
    (f'nb.judgement("../{S.NAMES}", claims="c_names")', "claims must be a list of claim ids"),
    ('nb.number("x", TILES, row={"tile": "a"})', "say the column"),
    ('nb.number("x", "/etc/hosts", row=0, col="a")', "is outside the Runbook"),
])
def test_cell_that_cannot_go_on_says_why_in_one_line(fx, monkeypatch, cell, message):
    rewrite(fx, {S.CELL_NUMBERS: cell})
    with pytest.raises(nbmod.StepFailed) as e:
        run_cells(monkeypatch, fx, last=S.CELL_NUMBERS)
    assert message in e.value.message and "\n" not in e.value.message
    assert str(fx.root) not in e.value.message
    assert e.value.exit_code == 4


def test_forms_belong_in_the_report_notebook(fx, monkeypatch):
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(fx.flow_nb))
    nb = nbmod.notebook(needs=["../01-tiles/results/tiles.tsv"], makes=[])
    nb._cell(S.FLOW_STEP)
    with pytest.raises(nbmod.NotebookError, match="nb.number belongs in the Report notebook"):
        nb.number("x", "../01-tiles/results/tiles.tsv", row={"tile": "a"}, col="size")
    assert not (fx.flow / shapes.COLLECTED_FILE).exists()


def test_judgement_that_is_not_a_table_shows_its_first_lines(fx, monkeypatch, shown):
    verdict = fx.root / "names" / "verdict.yaml"
    verdict.write_text("".join(f"line{i}: ok\n" for i in range(30)))
    rewrite(fx, {S.CELL_JUDGEMENT: 'nb.judgement("../names/verdict.yaml")'})
    run_cells(monkeypatch, fx, last=S.CELL_JUDGEMENT)
    text = shown[-1]
    assert text.startswith("`names/verdict.yaml` (every claim rests on it)")
    assert "line19: ok" in text and "line20: ok" not in text and "(20 of 30 lines)" in text
    assert collected(fx)["judgements"] == [{"path": "names/verdict.yaml", "sha256": tools.sha256_file(verdict),
                                            "record": None, "claims": None}]


# ---------------------------------------------------------------- the print check of the figures manifest

def test_print_check_runs_for_a_figure_the_manifest_lists(fx, monkeypatch, shown):
    from cartoagent import figures as F
    (fx.root / "figures.yaml").write_text(yaml.safe_dump({"figures": [
        {"id": "fig-tiles", "kind": "main", "parts": [{"source": "external", "file": NB.TILE_A}]},
        {"id": "fig-other", "kind": "main", "parts": [{"source": "external", "file": NB.TILE_B}]}]}))
    seen = []

    def check_figure(man, fig, use=None):
        seen.append(fig["id"])
        return [(p, [("FAIL", "text below 5 pt"), ("INFO", "a note"), ("WARN", "image below 300 dpi")], {})
                for p in fig["parts"]]

    monkeypatch.setattr(F, "check_figure", check_figure)
    run_cells(monkeypatch, fx, last=S.CELL_FIGURE)
    assert seen == ["fig-tiles"]                       # only the figure that lists this image
    warned = [w for w in collected(fx)["warnings"] if "print check" in w]
    assert warned == [f"item tile_a: print check of figure fig-tiles, {NB.TILE_A}: FAIL text below 5 pt",
                      f"item tile_a: print check of figure fig-tiles, {NB.TILE_A}: WARN image below 300 dpi"]
    assert all(f"- warning: {w}" in shown[-1] for w in warned)
    # a manifest that cannot be read is a warning, never a failed cell
    (fx.root / "figures.yaml").write_text("figures: 3\n")
    run_cells(monkeypatch, fx, last=S.CELL_FIGURE)
    assert any("the print check could not be run" in w for w in collected(fx)["warnings"])
    assert str(fx.root) not in json.dumps(collected(fx))


# ---------------------------------------------------------------- where each thing comes from, by link

def test_first_cell_says_which_notebooks_the_needs_list_reads_from(fx, monkeypatch, shown):
    run_cells(monkeypatch, fx, last=1)
    assert shown == [
        f"- Reads from:\n  - [common/01-tiles](../../{TILES_NB})\n  - [common/03-flow](../../{FLOW_NB})\n"
        f"  - [items/01-panel](../../{PANEL_NB})\n"
        f"- Also reads: `{S.NAMES}`, `{S.NAMES_RECORD}` (no notebook makes these)"]


def test_every_link_is_relative_and_leads_to_a_file_of_the_runbook(fx, monkeypatch, shown):
    run_cells(monkeypatch, fx)
    links = [(text, m.group(1)) for text in shown for m in LINK.finditer(text)]
    assert len(links) > 20
    for text, address in links:
        assert not address.startswith(("/", "http", "file:")) and "#" not in address, address
        assert not address.endswith(".html"), address                  # JupyterLab cannot show a page properly
        target = (fx.notebook.parent / address).resolve()
        assert target.is_file() and fx.root.resolve() in target.parents, address
    notebooks = {a for _, a in links if a.endswith(".ipynb")}
    assert notebooks == {f"../../{TILES_NB}", f"../../{FLOW_NB}", f"../../{PANEL_NB}"}
    for text in shown:
        # no cell number of another notebook: it is wrong as soon as a cell is added above
        assert not re.search(r"\bcells? \d", text), text
        # a path shown to people starts at the Runbook folder; `../` is only inside a link target
        assert "../" not in LINK.sub("", text), text


def test_made_by_names_the_step_that_wrote_the_table_not_the_plot_made_from_it(fx, monkeypatch, shown):
    """A table and the plot made from it share a name, so the Record found by the table's name is the plot's.
    The line names the step that wrote the table, as `notebook made-by` and the Notebook page do."""
    from cartoagent.notebook import where
    plot_record = S.FLOW_TABLE[:-len(".tsv")] + ".plot.provenance.json"
    plot_png = S.FLOW_TABLE[:-len(".tsv")] + ".png"
    (fx.root / plot_png).write_bytes((fx.root / S.FLOW_PNG).read_bytes())
    row = {r["index"]: r for r in hashing.cells(fx.flow_nb)}[S.FLOW_STEP]
    NB._stand_in_record(fx.root, plot_record, ["cartoagent", "--json", "plot", "marker-shares", S.FLOW_TABLE],
                        [plot_png], {"notebook": FLOW_NB, "key": hashing.step_key(row["cell_sha256"], 1),
                                     "cell_sha256": row["cell_sha256"], "reads": []})
    NB.write_runfile(fx.flow_nb, [
        {"cell": S.FLOW_STEP, "n": 0, "command": "cartoagent composition", "record": S.FLOW_RECORD,
         "reads": [NB.TILE_TABLE], "needs": [NB.TILE_TABLE], "writes": [S.FLOW_TABLE, S.FLOW_JSON, S.FLOW_PNG]},
        {"cell": S.FLOW_STEP, "n": 1, "command": "cartoagent plot marker-shares", "record": plot_record,
         "reads": [S.FLOW_TABLE], "writes": [plot_png, plot_record]}], clean=True, root=fx.root)
    assert where.of_file(fx.root, S.FLOW_TABLE)["command"] == "cartoagent composition"      # what made-by says
    run_cells(monkeypatch, fx, last=S.CELL_SHARE)
    assert shown[-1].split("\n")[-1] == f"- Made by: [common/03-flow](../../{FLOW_NB}) (step `composition`)"


def test_made_by_names_the_heading_above_the_step_as_the_notebook_is_now(fx, monkeypatch, shown):
    head, decl, step = S.FLOW_CELLS
    NB.write_nb(fx.flow_nb, [head, decl, ("md", "## Shares by tile\n\nOne row for each tile."), step])
    run_cells(monkeypatch, fx, last=S.CELL_SHARE)
    made = f"- Made by: [common/03-flow](../../{FLOW_NB})"
    assert shown[-1].split("\n")[-1] == made + ", under \"Shares by tile\" (saved script scripts/flow.py)"
    # the cell of that step is edited: which cell it was cannot be told, and the line says so
    NB.write_nb(fx.flow_nb, [head, decl, ("md", "## Shares by tile"), step.replace("results/flow", "results/f2")])
    run_cells(monkeypatch, fx, last=S.CELL_SHARE)
    assert shown[-1].split("\n")[-1] == \
        made + " (saved script scripts/flow.py); its cell was edited after this file was made"
    # the entry of the cell is the same either way: the Record is read for these words only
    assert reads_of(fx, S.CELL_SHARE) == [{S.FLOW_TABLE}]


def test_file_the_runbook_does_not_keep_gets_no_link(fx, monkeypatch, shown):
    meta = fx.root / "runbook.yaml"
    meta.write_text(meta.read_text() + f"untracked:\n- {S.FLOW_TABLE}\n")
    run_cells(monkeypatch, fx, last=S.CELL_SHARE)
    line = shown[-1].split("\n")[2]
    assert line == (f"- read from `{S.FLOW_TABLE}` (not kept in git; listed under untracked: in runbook.yaml), "
                    "row 1, column share")
    # the rule does not look at the disk: a kept file that is missing here would still be linked
    assert f"[{NB.TILE_TABLE}](../../{NB.TILE_TABLE})" in shown[-2]


def test_number_and_table_say_when_their_step_read_judgement_files(fx, monkeypatch, shown):
    meta = fx.root / "runbook.yaml"
    meta.write_text(meta.read_text() + f"judgements:\n- {NB.TILE_TABLE}\n")
    run_cells(monkeypatch, fx, last=S.CELL_SHARE)
    judged = (f"- made from 1 Judgement file (decided, not computed), such as `{NB.TILE_TABLE}`; running notebooks "
              "does not change it; to change one, ask the agent")
    assert shown[-1].split("\n")[-1] == judged          # the flow step read the tiles table
    assert "Judgement" not in shown[-2]                 # the tiles step read no such file


def test_new_lines_leave_the_code_hash_alone_and_stay_small(fx, monkeypatch, shown):
    before = hashing.code_sha256(fx.notebook)
    run_cells(monkeypatch, fx)
    assert max(len(t.encode()) for t in shown) < 100_000
    obj = json.loads(fx.notebook.read_text())
    code = [c for c in obj["cells"] if c["cell_type"] == "code"]
    for cell, text in zip(code, shown):
        cell["outputs"] = [{"output_type": "display_data", "metadata": {}, "data": {"text/markdown": text}}]
    fx.notebook.write_text(json.dumps(obj, indent=1) + "\n")
    assert hashing.code_sha256(fx.notebook) == before
    assert fx.notebook.stat().st_size < 1_000_000
    # what one figure cell adds for its two lines: well under 1 kB
    tile = next(t for t in shown if t.startswith("`tile_a`"))
    assert sum(len(ln) for ln in tile.split("\n") if ln.startswith(("- Made by", "- File"))) < 400


# ---------------------------------------------------------------- the status the Front page shows

