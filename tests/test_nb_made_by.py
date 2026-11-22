"""`cartoagent notebook made-by`: which notebook and which cell made a file, asked by file path or by an id of the
Report. No kernel, no network; every notebook, run file and summary/sources.json is written here."""
import json

import pytest

from cartoagent import pages
from cartoagent.commands._notebook import made_by as MB
from helpers import notebooks as NB

NAME = "kid"
TABLES_NB = "common/03-tables/notebooks/03-tables.ipynb"
DOTS_NB = "common/07-dots/notebooks/07-dots.ipynb"
ITEM_NB = "items/01-panel/notebooks/01-panel.ipynb"
REPORT_NB = "summary/notebooks/summary.ipynb"
PB = "common/03-tables/results/inf.pseudobulk.tsv"
FREE = "common/03-tables/results/free.tsv"
NEVER = "common/03-tables/results/never.tsv"
DOT = "common/07-dots/results/inf.dotplot.png"
DOT_RECORD = "common/07-dots/results/inf.dotplot.plot.provenance.json"
SHARES = "common/07-dots/results/inf.shares.tsv"
NAMES = "names/kid.t12.tsv"
VERDICTS = "common/02-evidence/results/cells.verdicts.tsv"
HAND = "markers.tsv"
KEPT = "items/01-panel/results/panel.png"
WAITING = "items/01-panel/cache/rebuilt/panel.png"
ITEM_MAP = "items/01-panel/cache/maps/a.png"

TABLES_CELLS = [
    ("md", "# 03 Tables\n"),                                                                        # 0
    'from cartoagent.nb import notebook\n\n'
    'nb = notebook(needs=["dataset:kid"], makes=["results/*.pseudobulk.tsv", "results/free.tsv"])',   # 1
    ("md", "## Pseudobulk"),                                                                        # 2
    'nb.step("pseudobulk", dataset="kid", out="results/inf")',                                      # 3
    'open("results/free.tsv", "w").write("a\\n")',                                                  # 4
]
DOTS_DECL = ('from cartoagent.nb import notebook\n\n'
             'nb = notebook(needs=["dataset:kid", "../../common/03-tables/results/*.pseudobulk.tsv", '
             '"../../names/kid.*.tsv"], makes=["results/*.dotplot.png", "results/*.shares.tsv"])')
DOTS_STEP = ('GENES_INF = "T cell:TRAC,CD3E"\n'
             'nb.step("plot dotplot", dataset=D, block=[f"t12=t12:{PB}/inf.pseudobulk.tsv"], genes=GENES_INF,\n'
             '        out="results/inf")')
DOTS_CELLS = [
    ("md", "# 07 Dot plots\n\nOne figure.\n"),                                                       # 0
    DOTS_DECL,                                                                                      # 1
    'D = "kid"\nPB = "../../common/03-tables/results"',                                             # 2
    ("md", "## Marker genes by label"),                                                             # 3
    DOTS_STEP,                                                                                      # 4
    'nb.step("composition", dataset=D, out="results/inf")',                                         # 5
]
ITEM_CELLS = [
    ("md", "# Panel\n"),                                                                            # 0
    'from cartoagent.nb import notebook\n\n'
    'nb = notebook(needs=["dataset:kid", "../../names/kid.*.tsv"], makes=["results/panel.png"])',    # 1
    ("md", "## The panel"),                                                                         # 2
    'nb.step("draw factors", dataset="kid", out="cache/maps/a")',                                   # 3
    'nb.step("plot panel", "cache/maps/a.png", dataset="kid", out="results/panel")',                # 4
]
REPORT_CELLS = [
    ("md", "# Report\n"),
    'from cartoagent.nb import notebook\n\n'
    'nb = notebook(needs=["../common/07-dots/results/*.dotplot.png", "../common/07-dots/results/*.shares.tsv", '
    '"../items/01-panel/results/panel.png"], makes=["results/report.html"])',
    'nb.figure("inf_dot", "../common/07-dots/results/inf.dotplot.png")',
]


def _write(root, rel, text=None):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(rel + "\n" if text is None else text, encoding="utf-8")
    return p


def _sources(root):
    entries = [
        pages.source_entry("figure", DOT, id="inf_dot", notebook=DOTS_NB, step="k:0", command="plot dotplot",
                           claims=["c_inf"]),
        pages.source_entry("figure", KEPT, id="panel", notebook=ITEM_NB, item="01-panel", claims=["c_inf", "c_g"]),
        pages.source_entry("number", SHARES, id="a_share", row=5, column="share", notebook=DOTS_NB,
                           command="composition", claims=["c_g"]),
        pages.source_entry("number", SHARES, id="inf_share", row=2, column="share", notebook=DOTS_NB,
                           command="composition", claims=["c_inf"], rests_on=[VERDICTS, NAMES]),
        pages.source_entry("number", SHARES, id="z_share", row=7, column="share", notebook=DOTS_NB,
                           command="composition"),
        pages.source_entry("table", VERDICTS, id="verdicts", made="no notebook"),
        pages.source_entry("table file", SHARES, notebook=DOTS_NB, command="composition"),
    ]
    obj = pages.sources_object(entries)
    assert pages.check_sources(obj) == []
    _write(root, pages.SOURCES_FILE, pages.sources_text(obj))


@pytest.fixture
def rb(tmp_path, checkout, monkeypatch):
    """A small Runbook shaped like the kidney one: a shared-step notebook read by another, an Item notebook, a
    Report notebook, a Judgement file and a hand-made file. Returns its folder."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    root = tmp_path / NAME
    _write(root, "runbook.yaml", f"name: {NAME}\njudgements:\n- common/02-evidence/results/*.verdicts.tsv\n")
    for rel in (PB, FREE, DOT, DOT_RECORD, SHARES, NAMES, VERDICTS, HAND, KEPT, WAITING, ITEM_MAP):
        _write(root, rel)
    (root / "common/02-evidence/notebooks").mkdir(parents=True)
    _write(root, "items/01-panel/item.json", json.dumps({
        "format": "cartoagent display item", "format_version": 2, "name": "01-panel",
        "notebook": "notebooks/01-panel.ipynb", "image": {"file": "results/panel.png"}, "files": []}))
    NB.write_runfile(NB.write_nb(root / TABLES_NB, TABLES_CELLS), [
        {"cell": 3, "command": "cartoagent pseudobulk", "writes": [PB]}])
    NB.write_runfile(NB.write_nb(root / DOTS_NB, DOTS_CELLS), [
        {"cell": 4, "command": "cartoagent plot dotplot", "record": DOT_RECORD, "reads": [PB, NAMES],
         "writes": [DOT, DOT_RECORD]},
        {"cell": 5, "command": "cartoagent composition", "writes": [SHARES]}])     # a step with no Record
    NB.write_runfile(NB.write_nb(root / ITEM_NB, ITEM_CELLS), [
        {"cell": 3, "command": "cartoagent draw factors", "writes": [ITEM_MAP]},
        {"cell": 4, "command": "cartoagent plot panel", "reads": [NAMES], "writes": [WAITING]}])
    NB.write_runfile(NB.write_nb(root / REPORT_NB, REPORT_CELLS), [
        {"cell": 2, "command": "nb.figure", "reads": [DOT]}])
    _sources(root)
    return root


def _snapshot(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


def _one(run_json, root, target):
    code, out = run_json("notebook", "made-by", target, "--runbook", str(root))
    assert code == 0 and out["ok"], out
    res = out["result"]
    assert res["runbook"] == NAME and res["asked"] == target
    (a,) = res["results"]
    return a


# ------------------------------------------------------------------------------------------------ a step

def test_file_path_and_report_id_give_the_same_answer(rb, run_json):
    by_file = _one(run_json, rb, DOT)
    by_id = _one(run_json, rb, "inf_dot")
    assert by_file == by_id
    a = by_id
    assert a["file"] == DOT and a["exists"] is True and a["made"] == "step"
    assert a["report"] == [{"id": "inf_dot", "kind": "figure", "claims": ["c_inf"]}]
    assert (a["notebook"], a["cell"], a["heading"]) == (DOTS_NB, 4, "Marker genes by label")
    assert a["command"] == "cartoagent plot dotplot"
    assert a["values"] == [{"cell": 4, "names": ["GENES_INF"]}, {"cell": 2, "names": ["D", "PB"]}]
    assert a["reads"] == [{"path": PB, "unit": "common/03-tables"}, {"path": NAMES, "unit": None}]
    assert a["reads_outside"] == 0 and a["records"] == [DOT_RECORD]
    assert a["read_by"] == [REPORT_NB]
    assert a["to_try"] == f"cartoagent notebook run 07-dots --cells 4 --runbook {NAME}"
    assert a["edited_since"] is False and a["context_changed"] is False
    assert a["item"] is None and a["message"] is None


def test_the_shape_of_the_json_result(rb, run_json):
    a = _one(run_json, rb, DOT)
    assert sorted(a) == sorted([
        "file", "exists", "report", "rests_on", "made", "notebook", "command", "cell", "heading", "edited_since",
        "context_changed", "values", "reads", "reads_outside", "records", "read_by", "item", "to_try",
        "message"])
    assert a["made"] in MB.MADE
    assert str(rb) not in json.dumps(a), "no machine path in the answer"


def test_the_file_may_be_typed_from_the_current_folder_or_in_full(rb, run_json, monkeypatch):
    want = _one(run_json, rb, DOT)
    full = _one(run_json, rb, str(rb / DOT))
    assert full == want
    monkeypatch.chdir(rb / "common/07-dots")
    code, out = run_json("notebook", "made-by", "results/inf.dotplot.png")       # the Runbook is found from it
    assert code == 0 and out["result"]["results"] == [want]


def test_a_number_names_its_row_and_column_and_the_step_of_its_table(rb, run_json):
    a = _one(run_json, rb, "inf_share")
    assert a["file"] == SHARES and a["cell"] == 5 and a["notebook"] == DOTS_NB
    # the number that was asked comes first; the other numbers read from the same table follow
    assert a["report"][0] == {"id": "inf_share", "kind": "number", "claims": ["c_inf"], "row": 2, "column": "share"}
    assert [r["id"] for r in a["report"]] == ["inf_share", "a_share", "z_share"]
    assert a["rests_on"] == sorted([VERDICTS, NAMES])      # what the cell of the Report notebook says too
    assert a["records"] == []                              # this step wrote no Record; the cell is still found
    assert a["to_try"] == f"cartoagent notebook run 07-dots --cells 5 --runbook {NAME}"
    # asked by its file, nothing is put first and every Judgement file behind any of its numbers is named
    b = _one(run_json, rb, SHARES)
    assert [r["id"] for r in b["report"]] == ["a_share", "inf_share", "z_share"]
    assert b["rests_on"] == a["rests_on"] and _one(run_json, rb, "z_share")["rests_on"] == []


def test_a_number_that_was_asked_is_alone_on_the_first_line(rb, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "made-by", "inf_share", "--runbook", str(rb)])
    assert e.value.code == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"{SHARES}   (Report number inf_share = row 2, column share; behind claim c_inf)"
    assert lines[1].split() == "also the Report also takes from this file: number a_share, number z_share".split()
    assert lines[2].split()[:2] == ["made", "by"] and "cell 5" in lines[2]
    rests = next(ln for ln in lines if ln.strip().startswith("reads "))
    assert ("2 Judgement files (decided, not computed; running a notebook does not change those; to change one, "
            "ask the agent)") in rests
    assert VERDICTS in rests and NAMES in rests
    assert all(len(ln) < 260 for ln in lines), "no run-on line"


# ------------------------------------------------------------------------------------------------ files cartoagent writes outside a step

REPORT_PAGE_RECORD = "summary/results/report.report.provenance.json"
COPY, COPY_RECORD = "summary/regions.webp", "summary/regions.image.provenance.json"


def _record(root, rel, argv, outputs, step=None):
    _write(root, rel, json.dumps({"argv": argv, "outputs": outputs, "time": "t1", **({"step": step} if step else {})}))


def test_the_report_page_and_its_small_copies_name_report_export(rb, run_json, capsys):
    _write(rb, pages.REPORT_PAGE)
    _write(rb, COPY)
    _record(rb, REPORT_PAGE_RECORD, ["cartoagent", "report", "export", "--runbook", NAME], [pages.REPORT_PAGE, COPY])
    _record(rb, COPY_RECORD, ["cartoagent", "--json", "report", "image", "x.png"], [COPY],
            step={"notebook": REPORT_NB, "key": "k:0"})
    for target, record in ((pages.REPORT_PAGE, REPORT_PAGE_RECORD), (COPY, COPY_RECORD)):
        a = _one(run_json, rb, target)
        assert a["made"] == "command" and a["command"] == "cartoagent report export", target
        assert a["notebook"] is None and a["cell"] is None and a["records"] == [record]
        assert a["message"].startswith("written by `cartoagent report export`"), a["message"]
        assert "run that command to write it again" in a["message"]
        assert "made by hand" not in a["message"] and "no run changes it" not in a["message"]
        assert a["to_try"] == f"cartoagent report export --runbook {NAME}"
    assert "through `cartoagent report image`" in _one(run_json, rb, COPY)["message"]


def test_a_names_table_is_decided_not_computed(rb, run_json):
    meta = rb / "runbook.yaml"
    meta.write_text(meta.read_text() + f"names:\n  kid:\n    t12: {NAMES}\n")
    c = _one(run_json, rb, NAMES)
    assert c["made"] == "judgement" and c["notebook"] is None and c["to_try"] is None
    assert c["message"] == ("a Names table: decided, not computed; no notebook makes it and no run changes it; to "
                            "change a name, ask the agent")
    assert c["read_by"] == [DOTS_NB, ITEM_NB]


def test_the_text_form(rb, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "made-by", "inf_dot", "--runbook", str(rb)])
    assert e.value.code == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"{DOT}   (Report figure inf_dot; behind claim c_inf)"
    assert lines[1].split() == f'made by {DOTS_NB}, cell 4, under "Marker genes by label"'.split()
    assert lines[2].split() == "values GENES_INF (cell 4); D, PB (cell 2)".split()
    assert lines[3].split() == f"reads {PB}, {NAMES}".split()
    assert lines[4].split() == f"read by {REPORT_NB}".split()
    assert lines[5].split() == f"to try cartoagent notebook run 07-dots --cells 4 --runbook {NAME}".split()
    assert len(lines) == 6
    assert str(rb) not in "\n".join(lines)


# ------------------------------------------------------------------------------------------------ other cases

def test_an_item(rb, run_json, capsys):
    a = _one(run_json, rb, KEPT)
    assert a == _one(run_json, rb, "panel")
    assert a["made"] == "item" and a["notebook"] == ITEM_NB and a["cell"] == 4 and a["heading"] == "The panel"
    assert a["item"] == {"name": "01-panel", "kept": True, "new_version": WAITING}
    assert a["report"] == [{"id": "panel", "kind": "figure", "claims": ["c_inf", "c_g"]}]
    assert a["read_by"] == [REPORT_NB]
    assert a["to_try"] == f"cartoagent notebook run 01-panel --cells 4 --runbook {NAME}"
    # a file the Item notebook makes on the way is not a kept file
    b = _one(run_json, rb, ITEM_MAP)
    assert b["made"] == "item" and b["cell"] == 3
    assert b["item"] == {"name": "01-panel", "kept": False, "new_version": None}
    capsys.readouterr()
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["notebook", "made-by", KEPT, "--runbook", str(rb)])
    text = capsys.readouterr().out
    assert "behind claims c_inf, c_g" in text
    assert "a run never overwrites it" in text and WAITING in text
    assert f"cartoagent figures accept 01-panel --runbook {NAME}" in text and "only on your word" in text


def test_a_judgement_file(rb, run_json):
    a = _one(run_json, rb, VERDICTS)
    assert a == _one(run_json, rb, "verdicts")
    assert a["made"] == "judgement" and a["notebook"] is None and a["cell"] is None and a["to_try"] is None
    assert a["message"] == "no notebook makes this file and no run changes it; to change it, ask the agent"


def test_an_edited_cell_says_edited_since(rb, run_json, capsys):
    cells = list(DOTS_CELLS)
    cells[4] = DOTS_STEP.replace("TRAC,CD3E", "TRAC,CD3E,CD2")
    NB.write_nb(rb / DOTS_NB, cells)
    a = _one(run_json, rb, DOT)
    assert a["made"] == "step" and a["notebook"] == DOTS_NB
    assert a["edited_since"] is True and a["cell"] is None and a["heading"] is None and a["to_try"] is None
    assert "edited since" in a["message"] and f"cartoagent notebook status --runbook {NAME}" in a["message"]
    # the other step of the notebook is still found
    assert _one(run_json, rb, SHARES)["cell"] == 5


def test_a_value_edited_above_the_cell_is_said(rb, run_json, capsys):
    cells = list(DOTS_CELLS)
    cells[2] = 'D = "kid"\nPB = "../../common/03-tables/results"\nEXTRA = 1'
    NB.write_nb(rb / DOTS_NB, cells)
    a = _one(run_json, rb, DOT)
    assert a["cell"] == 4 and a["edited_since"] is False and a["context_changed"] is True
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["notebook", "made-by", DOT, "--runbook", str(rb)])
    assert "was edited since the file was made" in capsys.readouterr().out


def test_a_file_with_no_record(rb, run_json):
    # written by Python code in a cell that is not a cartoagent command
    a = _one(run_json, rb, FREE)
    assert a["made"] == "free cell code" and a["notebook"] == TABLES_NB and a["cell"] is None
    assert "no Record" in a["message"]
    assert a["to_try"] == f"cartoagent notebook run 03-tables --runbook {NAME}"
    # made by hand: no notebook
    b = _one(run_json, rb, HAND)
    assert b["made"] == "no notebook" and b["notebook"] is None and b["to_try"] is None
    assert b["message"].startswith("no notebook of this Runbook makes this file")
    assert "made by hand, or brought in" in b["message"] and "no run changes it" not in b["message"]
    # a Names table is read by the notebooks that list it (runbook.yaml of this fixture does not list it)
    c = _one(run_json, rb, NAMES)
    assert c["made"] == "no notebook" and c["read_by"] == [DOTS_NB, ITEM_NB]


def test_a_listed_file_no_step_wrote(rb, run_json):
    cells = [c for c in TABLES_CELLS[:4]]
    cells[1] = cells[1].replace('"results/free.tsv"', '"results/never.tsv"')
    NB.write_nb(rb / TABLES_NB, cells)
    a = _one(run_json, rb, NEVER)
    assert a["made"] == "no step" and a["exists"] is False and a["notebook"] == TABLES_NB
    assert "has not been run" in a["message"]


def test_unknown_id_exits_4_and_lists_the_ids_of_the_report(rb, run_json):
    code, out = run_json("notebook", "made-by", "inf_dott", "--runbook", str(rb))
    assert code == 4 and not out["ok"]
    msg = out["message"]
    assert "'inf_dott' is not an id of the Report" in msg
    assert "figures: inf_dot, panel" in msg and "numbers: a_share, inf_share, z_share" in msg and "tables: verdicts" in msg
    code, out = run_json("notebook", "made-by", "common/07-dots/results/nothing.png", "--runbook", str(rb))
    assert code == 4 and "inf_dot" in out["message"]


def test_without_the_sources_file_paths_work_and_ids_are_explained(rb, run_json):
    (rb / pages.SOURCES_FILE).unlink()
    a = _one(run_json, rb, DOT)
    assert a["cell"] == 4 and a["report"] == []
    code, out = run_json("notebook", "made-by", "inf_dot", "--runbook", str(rb))
    assert code == 4
    assert "summary/sources.json" in out["message"] and "cartoagent report export" in out["message"]


def test_a_file_outside_the_runbook_exits_4(rb, run_json, tmp_path):
    other = tmp_path / "elsewhere.tsv"
    other.write_text("x\n")
    code, out = run_json("notebook", "made-by", str(other), "--runbook", str(rb))
    assert code == 4 and "lies outside the Runbook" in out["message"]


def test_nothing_on_disk_changes(rb, run_json, tmp_path):
    before = _snapshot(tmp_path)
    for target in (DOT, "inf_dot", "inf_share", KEPT, VERDICTS, FREE, HAND, NAMES):
        code, _ = run_json("notebook", "made-by", target, "--runbook", str(rb))
        assert code == 0
    code, _ = run_json("notebook", "made-by", "no_such_id", "--runbook", str(rb))
    assert code == 4
    assert _snapshot(tmp_path) == before


def test_many_reads_are_cut_in_the_text_and_whole_in_json(rb, run_json, capsys):
    more = [f"common/03-tables/results/m{i}.pseudobulk.tsv" for i in range(9)]
    for rel in more:
        _write(rb, rel)
    NB.write_runfile(rb / DOTS_NB, [
        {"cell": 4, "command": "cartoagent plot dotplot", "reads": more + [{"path": str(rb.parent / "outside.tsv"), "sha256": "0" * 64, "size": 1}],
         "writes": [DOT]}])
    a = _one(run_json, rb, DOT)
    assert [r["path"] for r in a["reads"]] == more and a["reads_outside"] == 1
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["notebook", "made-by", DOT, "--runbook", str(rb)])
    text = capsys.readouterr().out
    assert "and 3 more (all of them with --json)" in text and "1 file outside the Runbook" in text
    assert str(rb.parent) not in text
