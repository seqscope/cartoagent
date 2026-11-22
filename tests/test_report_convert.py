"""`cartoagent.report.convert`: a report.yaml and the stand-in notebook become summary/claims.yaml and the Report
notebook, on the fixture of tests/helpers/summary.py (`fixture_spec`). No kernel, no network: the converted
cells are run as plain Python where a test runs them, with the real helper, claims and check functions."""

import json
from pathlib import Path

import pytest
import yaml

import cartoagent.report as R
from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing, parse
from cartoagent.report import claims as C
from cartoagent.report import convert, shapes
from helpers import notebooks as NB
from helpers import summary as S


@pytest.fixture
def fx(tmp_path):
    return S.fixture_spec(tmp_path)


def tree(root):
    """Every file under a folder with its bytes."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


def code(result_or_path):
    """The sources of the code cells, in order."""
    if isinstance(result_or_path, dict):
        return [s for k, s in result_or_path["cells"] if k == "code"]
    return [r["source"] for r in hashing.cells(result_or_path) if r["type"] == "code"]


def edit_spec(fx, change):
    doc = yaml.safe_load(fx.spec.read_text())
    change(doc)
    fx.spec.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


def run_cells(monkeypatch, fx):
    """Run the code cells of the Report notebook in order, as plain Python; return what they collected."""
    monkeypatch.chdir(fx.root)
    for name in (NBK.ENV_CLEAN_RUN, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(nbmod, "_display", lambda bundle, metadata=None, display_id=None, update=False: display_id)
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(fx.notebook))
    ns = {}
    for row in hashing.cells(fx.notebook):
        if row["type"] != "code":
            continue
        if "nb" in ns:
            ns["nb"]._cell(row["index"])
        exec(row["source"], ns)                        # noqa: S102 - the cells the converter wrote
    return json.loads((fx.summary / shapes.COLLECTED_FILE).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the two files

def test_claims_yaml_passes_its_check_and_holds_the_same_words(fx, tmp_path):
    res = convert.run(fx.spec, fx.root)
    claims = fx.summary / shapes.CLAIMS_FILE
    assert res["written"] is True and res["claims"] == claims and res["notebook"] == fx.notebook
    assert claims.read_text(encoding="utf-8") == res["claims_yaml"]
    raw = yaml.safe_load(claims.read_text(encoding="utf-8"))
    assert shapes.claims_problems(raw) == []
    assert not set(raw) & set(shapes.OLD_SPEC_ONLY)
    words = C.load(claims)
    want = S.fixture_summary(tmp_path / "new")
    assert words == C.load(want.claims)
    # every claim, section and question of report.yaml is there, text unchanged
    old = S.spec_dict()
    assert raw["lead"] == old["summary"] and raw["context"] == old["context"]
    assert raw["claims"] == old["claims"] and raw["sections"] == old["sections"]
    assert raw["questions"] == old["questions"]
    assert raw["figures"] == S.FIGURE_WORDS
    assert (raw["title"], raw["round"], raw["date"]) == (old["title"], old["round"], old["date"])
    assert shapes.route(fx.root) == "report"


def test_every_cell_is_a_step_cell_and_every_part_has_its_cell(fx):
    before = fx.spec.read_bytes()
    res = convert.run(fx.spec, fx.root)
    rows = hashing.cells(fx.notebook)
    kinds = [r["kind"] for r in rows if r["type"] == "code"]
    assert kinds[0] == "declaration" and kinds[1] == "constants" and set(kinds[2:]) == {"step"}
    assert all(r["records"] is True for r in rows if r.get("kind") == "step")
    assert parse.free_cells(fx.notebook) == []
    cells = code(fx.notebook)
    assert cells == code(res)
    assert cells[1].splitlines()[0] == f'TILES = "../{NB.TILE_TABLE}"'
    # the numbers: one cell for each table, the lines of the fixture's own Report notebook
    assert cells[2] == S.SUMMARY_CELLS[S.CELL_NUMBERS]
    assert cells[3] == S.SUMMARY_CELLS[S.CELL_SHARE].replace("SHARES", "FLOW_SHARES")
    # figures, the flow and the table, in the order of report.yaml
    assert cells[4:8] == [S.SUMMARY_CELLS[i] for i in (S.CELL_ITEM_FIGURE, S.CELL_FIGURE, S.CELL_SANKEY,
                                                       S.CELL_TABLE)]
    assert cells[8:] == ['nb.claim("c_size")', 'nb.claim("c_red")', 'nb.claim("c_names")', "nb.lead()"]
    assert res["counts"] == {"numbers": 4, "number_cells": 2, "claims": 3, "figures": 2, "flows": 1, "tables": 1,
                             "judgements": 0, "sections": 1, "questions": 1, "copies": 1}
    # report.yaml is left in place, unchanged
    assert fx.spec.read_bytes() == before
    assert not any("report.yaml" in c or "report build" in c or "report image" in c for c in cells)


def test_needs_are_the_stand_ins_plus_what_the_cells_read(fx):
    res = convert.run(fx.spec, fx.root)
    decl = parse.declaration(fx.notebook)
    assert decl.problem is None and decl.makes == [] and decl.needs == res["needs"]
    assert decl.needs[0] == "claims.yaml"
    assert "report.yaml" not in decl.needs and "../README.md" not in decl.needs
    assert set(decl.needs) == set(S.SUMMARY_NEEDS)


def test_without_a_notebook_the_needs_are_what_the_cells_read(fx):
    fx.notebook.unlink()
    res = convert.run(fx.spec, fx.root)
    # Records, item.json and the caption file of the Display item are on the list; the names table, which
    # report.yaml does not show, is not
    assert set(res["needs"]) == set(S.SUMMARY_NEEDS) - {"../" + S.NAMES, "../" + S.NAMES_RECORD}
    assert f'nb.figure("tile_a", "../{NB.TILE_A}")' in code(res)          # no pair known: no copy=
    assert res["counts"]["copies"] == 0


def test_dry_run_writes_nothing(fx):
    before = tree(fx.root)
    res = convert.run(fx.spec, fx.root, dry_run=True)
    assert tree(fx.root) == before
    assert res["written"] is False and res["dry_run"] is True
    assert shapes.claims_problems(yaml.safe_load(res["claims_yaml"])) == []
    assert res["counts"]["numbers"] == 4 and "nb.lead()" in code(res)
    assert shapes.route(fx.root) == "spec"


def test_a_converted_runbook_is_not_converted_again(fx):
    convert.run(fx.spec, fx.root)
    before = tree(fx.root)
    with pytest.raises(UserFixableError, match="already there"):
        convert.run(fx.spec, fx.root)
    assert tree(fx.root) == before


def test_converted_cells_run_and_collect_what_the_old_route_shows(fx, monkeypatch):
    spec, numbers, problems = R.check(fx.spec)
    assert problems.errors == []
    convert.run(fx.spec, fx.root)
    c = run_cells(monkeypatch, fx)
    assert shapes.collected_problems(c) == [] and c["errors"] == []
    assert list(c["numbers"]) == list(numbers)
    for nid, n in numbers.items():
        got = c["numbers"][nid]
        assert (got["display"], got["value"], got["label"]) == (n["display"], n["value"], n["label"])
        assert got["source"] == n["source"]
    assert [(f["id"], f["kind"]) for f in c["figures"]] == [(it["id"], it["kind"]) for it in spec.items]
    by_id = {f["id"]: f for f in c["figures"]}
    assert by_id["panel"]["item"] == S.ITEM_NAME and by_id["panel"]["path"] == NB.PANEL_PNG
    assert by_id["tile_a"]["copy"] == S.COPY and by_id["tile_a"]["path"] == NB.TILE_A
    assert (by_id["flow"]["path"], by_id["flow"]["image"]) == (S.FLOW_JSON, S.FLOW_PNG)
    assert by_id["tiles"]["columns"] == S.TABLE_COLUMNS and by_id["tiles"]["max_rows"] == S.TABLE_MAX_ROWS
    assert c["claims"] == [x["id"] for x in spec.claims] and c["lead"] is True
    words = C.load(fx.summary / shapes.CLAIMS_FILE)
    assert C.unmatched(words, c["numbers"], [f["id"] for f in c["figures"]]) == []


# ---------------------------------------------------------------- small copies

def test_copy_in_summary_is_traced_to_its_image(fx):
    (fx.summary / S.COPY).write_bytes(b"a small copy")

    def change(doc):
        doc["items"][1]["path"] = f"summary/{S.COPY}"
        doc["items"][2]["png"] = "summary/flow.webp"
    edit_spec(fx, change)
    (fx.summary / "flow.webp").write_bytes(b"a small copy")
    res = convert.run(fx.spec, fx.root, figures={"flow.webp": S.FLOW_PNG}, dry_run=True)
    cells = code(res)
    assert S.SUMMARY_CELLS[S.CELL_FIGURE] in cells                         # the pair of the FIGURES list
    assert f'nb.sankey("flow", "../{S.FLOW_JSON}", image="../{S.FLOW_PNG}", copy="flow.webp")' in cells
    assert res["counts"]["copies"] == 2 and res["warnings"] == []
    assert not any(n.endswith(".webp") for n in res["needs"])


def test_copy_is_traced_by_its_record_or_kept_with_a_warning(fx):
    fx.notebook.unlink()
    (fx.summary / S.COPY).write_bytes(b"a small copy")
    edit_spec(fx, lambda doc: doc["items"][1].update(path=f"summary/{S.COPY}"))
    res = convert.run(fx.spec, fx.root, dry_run=True)
    assert f'nb.figure("tile_a", "{S.COPY}")' in code(res)
    assert any("small copy" in w and "tile_a" in w for w in res["warnings"])
    (fx.summary / "tile-a.image.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "report", "image"], "cwd": "summary",
         "inputs": {"files": [{"file": "../" + NB.TILE_A, "sha256": "0" * 64}]}, "outputs": ["summary/" + S.COPY]}))
    res = convert.run(fx.spec, fx.root, dry_run=True)
    assert S.SUMMARY_CELLS[S.CELL_FIGURE] in code(res) and res["warnings"] == []


def test_figures_list_with_names_and_f_texts_is_read(fx):
    folder = "../" + str(Path(NB.TILE_A).parent.as_posix())
    cells = list(S.STAND_IN_CELLS)
    cells[2] = (f'TILES_DIR = "{folder}"\n'
                f'FIGURES = [\n    (f"{{TILES_DIR}}/{Path(NB.TILE_A).name}", "{S.COPY}"),\n'
                f'    (TILES_DIR + "/{Path(NB.TILE_B).name}", "tile-b.webp"),\n]')
    cells.append("import os\nprint(os.getcwd())")
    NB.write_nb(fx.notebook, cells)
    old = convert.read_stand_in(fx.notebook, fx.root)
    assert old["figures"] == {S.COPY: NB.TILE_A, "tile-b.webp": NB.TILE_B} and old["problem"] is None
    assert old["needs"][0] == "report.yaml"
    assert old["other"] == ["import os"]
    res = convert.run(fx.spec, fx.root, dry_run=True)
    assert any("not carried over" in w and "import os" in w for w in res["warnings"])
    assert res["backup"] is None and not (fx.root / "backups").exists()        # a dry run copies nothing
    # the real run keeps the notebook as it was before it writes the new one, and says where
    before = fx.notebook.read_bytes()
    res = convert.run(fx.spec, fx.root)
    kept = fx.root / res["backup"] / "summary" / "notebooks" / "summary.ipynb"
    assert res["backup"].startswith("backups/") and kept.read_bytes() == before
    assert fx.notebook.read_bytes() != before and any(res["backup"] in w for w in res["warnings"])


def test_a_plain_stand_in_is_replaced_without_a_backup(fx):
    res = convert.run(fx.spec, fx.root)
    assert res["backup"] is None and not (fx.root / "backups").exists()


# ---------------------------------------------------------------- what has no successor

def test_evidence_by_file_gets_a_cell_and_cites_it(fx):
    def change(doc):
        doc["claims"][1]["evidence"] += [{"path": S.FLOW_TABLE, "note": "the shares"}, {"path": NB.TILE_TABLE}]
        doc["claims"][2]["evidence"] = [{"path": S.NAMES, "note": "approved names"}]
        doc["claims"][0]["evidence"].append({"path": S.NAMES})
    edit_spec(fx, change)
    res = convert.run(fx.spec, fx.root)
    raw = yaml.safe_load((fx.summary / shapes.CLAIMS_FILE).read_text(encoding="utf-8"))
    assert shapes.claims_problems(raw) == []
    by_id = {c["id"]: c for c in raw["claims"]}
    # a table a notebook made: one more table cell, cited by its new id; a table already shown: its id
    assert by_id["c_red"]["evidence"][-2:] == [{"item": "flow.shares", "note": "the shares"}, {"item": "tiles"}]
    assert raw["figures"]["flow.shares"] == {"title": "flow.shares.tsv"}
    cells = code(res)
    assert 'nb.data_table("flow.shares", FLOW_SHARES)' in cells
    # a saved file outside the notebooks' results: a Judgement cell that names the claims resting on it
    assert f'nb.judgement("../{S.NAMES}", claims=["c_size", "c_names"])' in cells
    assert by_id["c_names"]["evidence"] == [{"text": f"`{S.NAMES}` (a saved file)", "note": "approved names"}]
    assert not any("path" in e for c in raw["claims"] for e in c.get("evidence") or [])
    assert res["counts"]["tables"] == 2 and res["counts"]["judgements"] == 1
    assert {"../" + S.NAMES, "../" + S.NAMES_RECORD} <= set(res["needs"])
    assert all(r["kind"] in ("declaration", "constants", "step")
               for r in hashing.cells(fx.notebook) if r["type"] == "code")


@pytest.mark.parametrize("change, message", [
    (lambda doc: doc["numbers"].update(typed={"label": "typed", "value": 3}), "typed in report.yaml"),
    (lambda doc: doc["items"][1].update(path="../outside.png"), "outside the Runbook"),
    (lambda doc: (doc["items"].append({"id": "words", "kind": "text", "title": "T", "text": "x"}),
                  doc["claims"][0]["evidence"].append({"item": "words"})), "text items that the words cite"),
    (lambda doc: doc["claims"][0].update(status="maybe"), "problem"),
    (lambda doc: doc["claims"][0].update(statement="See {{num:nowhere}}."), "nowhere"),
])
def test_what_cannot_be_converted_is_named_and_nothing_is_written(fx, change, message):
    edit_spec(fx, change)
    before = tree(fx.root)
    with pytest.raises(UserFixableError, match=message):
        convert.run(fx.spec, fx.root)
    assert tree(fx.root) == before


def test_text_item_becomes_a_section_and_dropped_keys_are_said(fx):
    def change(doc):
        doc["items"].append({"id": "words", "kind": "text", "title": "A note", "text": "Some words."})
        doc["notes"] = "not for the page"
        doc["claims"][2].pop("status")
        doc["questions"].append("A plain question?")
        doc["numbers"]["size_a"]["value"] = 16
    edit_spec(fx, change)
    res = convert.run(fx.spec, fx.root)
    raw = yaml.safe_load(res["claims_yaml"])
    assert raw["sections"][-1] == {"title": "A note", "text": "Some words."} and "words" not in raw["figures"]
    assert raw["claims"][2]["status"] == "open" and raw["questions"][-1] == "A plain question?"
    said = " | ".join(res["warnings"])
    assert "item words" in said and "'notes'" in said and "number size_a" in said
    assert C.load(fx.summary / shapes.CLAIMS_FILE)["questions"][-1]["text"] == "A plain question?"


def test_multi_line_text_is_written_as_a_block(fx):
    res = convert.run(fx.spec, fx.root, dry_run=True)
    assert res["claims_yaml"].startswith("# The words of the Report")
    assert "lead: |\n  Tile a carries {{num:share_a}}" in res["claims_yaml"]


def test_the_converted_notebook_names_no_page_for_the_browser(fx):
    """The first note of the converted Report notebook says what the notebook is, and names no page for the web
    browser (a notebook links only to notebooks; the list of steps is added by `cartoagent runbook index`)."""
    convert.run(fx.spec, fx.root)
    first = json.loads(fx.notebook.read_text(encoding="utf-8"))["cells"][0]
    note = "".join(first["source"])
    assert first["cell_type"] == "markdown" and note.startswith("# Report")
    assert note.endswith("they are not carried into the Report.")
    for path in ("index.html", "guide.html", "summary/notebooks/summary.html", "Pages of this Runbook"):
        assert path not in note, path
    assert "](" not in note and "<a " not in note and "../" not in note
    for bad in ("/Users/", "/private/", "/home/", "http", str(fx.root)):
        assert bad not in note, bad
