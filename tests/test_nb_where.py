"""Where in a notebook a step is (cartoagent/notebook/where.py): cell number, heading above, names used, files
read from other units, and "edited since". No kernel, no network; every notebook and run file is written here."""
import json

from cartoagent.notebook import hashing, where as W
from helpers import notebooks as NB

UNIT = "common/07-flows-dotplots"
NOTEBOOK = f"{UNIT}/notebooks/07-flows-dotplots.ipynb"
PB = "common/03-region-tables/results/pb"
MK = "common/03-region-tables/results/markers"

DECL = '''from cartoagent.nb import notebook

nb = notebook(
    needs=["dataset:kidney-sc", "../../common/03-region-tables/results/pb/*.pseudobulk.tsv",
           "../../common/03-region-tables/results/markers/*.markers.tsv", "../../names/kidney-sc.*.tsv"],
    makes=["results/*.sankey.png", "results/*.dotplot.png", "results/*.dotplot.tsv",
           "results/*.marker-shares.tsv", "results/*.marker-shares.png"],
)'''
VALUES = '''D = "kidney-sc"
GLOM = "../../common/01-regions/results/glom.rois.geojson"
INF = "../../common/01-regions/results/infiltrate.infiltrate_01.geojson"
PB = "../../common/03-region-tables/results/pb"
MK = "../../common/03-region-tables/results/markers"
CROSSTAB = "../../common/04-scores/results/crosstab"'''
SANKEY = '''FLOW_LAYERS = "scres1,t12-f48"
nb.step("sankey", dataset=D, roi=GLOM, layers=FLOW_LAYERS, out="results/glomeruli")
nb.step("sankey", dataset=D, roi=INF, layers=FLOW_LAYERS, out="results/infiltrate")'''
DOT_GLOM = '''GENES_GLOM = ("Podocyte:PDPN,GPRC5A;"
              "Immune:PTPRC,CD14")
nb.step("plot dotplot", dataset=D, block=[f"t12-f48=t12-f48:{PB}/t12-f48.glomeruli.pseudobulk.tsv:"
                                          f"{MK}/t12-f48.glomeruli.markers.tsv"],
        genes=GENES_GLOM, out="results/glomeruli")'''
DOT_INF = '''GENES_INF = ("T cell:TRAC,CD3E;"
             "B cell:MS4A1,CD79A")
nb.step("plot dotplot", dataset=D, draft_names=True,
        block=[f"t12-f48=t12-f48:{PB}/t12-f48.infiltrate_01.pseudobulk.tsv:{MK}/t12-f48.infiltrate.markers.tsv"],
        genes=GENES_INF, out="results/infiltrate")'''
SHARES = '''for R, ROI in [("glomeruli", GLOM), ("infiltrate", INF)]:
    nb.step("composition", dataset=D, roi=ROI, gene_sets=f"../../marker-sets.{R}.tsv", out=f"results/{R}")
    nb.step("plot marker-shares", f"results/{R}.marker-shares.tsv", dataset=D, out=f"results/{R}")'''
CELLS = [
    ("md", "# 07 Flows and dot plots: the layers against each other\n\nFour kinds of figure.\n"),      # 0
    DECL,                                                                                            # 1
    VALUES,                                                                                          # 2
    ("md", "## Flows between the three models"),                                                     # 3
    SANKEY,                                                                                          # 4
    ("md", "## Marker genes by label\n\nRows: the labels of each model.\n\n```\n# not a heading\n```"),  # 5
    DOT_GLOM,                                                                                        # 6
    DOT_INF,                                                                                         # 7
    ("md", "## Marker shares ##"),                                                                   # 8
    SHARES,                                                                                          # 9
]
RES = f"{UNIT}/results"
STEPS = [
    {"cell": 4, "n": 0, "command": "cartoagent sankey",
     "writes": [f"{RES}/glomeruli.sankey.png", f"{RES}/glomeruli.sankey.provenance.json"]},
    {"cell": 4, "n": 1, "command": "cartoagent sankey",
     "writes": [f"{RES}/infiltrate.sankey.png", f"{RES}/infiltrate.sankey.provenance.json"]},
    {"cell": 6, "command": "cartoagent plot dotplot",
     "reads": [f"{PB}/t12-f48.glomeruli.pseudobulk.tsv", f"{MK}/t12-f48.glomeruli.markers.tsv"],
     "writes": [f"{RES}/glomeruli.dotplot.png", f"{RES}/glomeruli.dotplot.tsv",
                f"{RES}/glomeruli.dotplot.plot.provenance.json"]},
    {"cell": 7, "command": "cartoagent plot dotplot", "record": f"{RES}/infiltrate.dotplot.plot.provenance.json",
     "reads": [f"{PB}/t12-f48.infiltrate_01.pseudobulk.tsv", f"{MK}/t12-f48.infiltrate.markers.tsv",
               "names/kidney-sc.t12-f48.tsv"],
     "writes": [f"{RES}/infiltrate.dotplot.png", f"{RES}/infiltrate.dotplot.tsv",
                f"{RES}/infiltrate.dotplot.plot.provenance.json"]},
    {"cell": 9, "n": 0, "command": "cartoagent composition", "writes": [f"{RES}/glomeruli.marker-shares.tsv"]},
    {"cell": 9, "n": 1, "command": "cartoagent plot marker-shares",
     "reads": [f"{RES}/glomeruli.marker-shares.tsv"], "writes": [f"{RES}/glomeruli.marker-shares.png"]},
    {"cell": 9, "n": 2, "command": "cartoagent composition", "writes": [f"{RES}/infiltrate.marker-shares.tsv"]},
    {"cell": 9, "n": 3, "command": "cartoagent plot marker-shares",
     "reads": [f"{RES}/infiltrate.marker-shares.tsv"], "writes": [f"{RES}/infiltrate.marker-shares.png"]},
]


def _runbook(tmp_path, cells=CELLS, steps=STEPS):
    """A kidney-shaped Runbook with one notebook, its run file, and a small file for every path named."""
    root = tmp_path / "rb"
    root.mkdir()
    (root / "runbook.yaml").write_text("name: rb\n", encoding="utf-8")
    for s in steps:
        for rel in list(s.get("reads", ())) + list(s.get("writes", ())):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text(rel + "\n", encoding="utf-8")
    nb = NB.write_nb(root / NOTEBOOK, cells)
    NB.write_runfile(nb, steps)
    return root, nb


# ------------------------------------------------------------------------------------------------ the place

def test_kidney_shaped_file_gives_cell_heading_and_names(tmp_path):
    root, _ = _runbook(tmp_path)
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["notebook"] == NOTEBOOK and p["file"] == f"{RES}/infiltrate.dotplot.png"
    assert p["cell"] == 7 and p["cell_id"] == "c7"
    assert p["heading"] == "Marker genes by label"            # two cells up; the `#` line in the fence is not one
    assert p["sets"] == ["GENES_INF"]
    assert p["uses"] == [{"name": "D", "cell": 2}, {"name": "PB", "cell": 2}, {"name": "MK", "cell": 2}]
    assert p["command"] == "cartoagent plot dotplot"
    assert p["edited_since"] is False and p["context_changed"] is False and p["problem"] is None
    assert p["reads"] == [
        {"path": f"{PB}/t12-f48.infiltrate_01.pseudobulk.tsv", "unit": "common/03-region-tables"},
        {"path": f"{MK}/t12-f48.infiltrate.markers.tsv", "unit": "common/03-region-tables"},
        {"path": "names/kidney-sc.t12-f48.tsv", "unit": None}]
    assert p["made"] == [f"{RES}/infiltrate.dotplot.png", f"{RES}/infiltrate.dotplot.tsv"]
    assert p["records"] == [f"{RES}/infiltrate.dotplot.plot.provenance.json"]
    json.dumps(p)                                             # plain data, ready for --json
    assert str(tmp_path) not in json.dumps(p)                 # no machine path


def test_step_block_of_a_record_gives_notebook_key_cell_heading(tmp_path):
    root, nb = _runbook(tmp_path)
    entry = NB.read_runfile(nb)["steps"][3]
    step = {"notebook": NOTEBOOK, "key": entry["key"], "cell_sha256": entry["cell_sha256"], "reads": []}
    p = W.of_step(root, step)
    assert (p["notebook"], p["key"], p["cell"], p["heading"]) == (NOTEBOOK, entry["key"], 7, "Marker genes by label")
    assert p["command"] == "cartoagent plot dotplot" and p["made"]      # taken from the run file by the key
    # the same from the Record file, and from the run-file entry itself
    record = root / RES / "infiltrate.dotplot.plot.provenance.json"
    record.write_text(json.dumps({"argv": ["cartoagent"], "step": step}), encoding="utf-8")
    assert W.of_record(root, f"{RES}/infiltrate.dotplot.plot.provenance.json") == p
    assert W.of_record(root, record) == p
    assert W.of_step(root, entry, notebook=NOTEBOOK) == p
    assert W.of_step(root, entry, notebook=nb) == p
    # a key alone is enough to find the cell
    assert W.of_step(root, {"notebook": NOTEBOOK, "key": entry["key"]})["cell"] == 7
    # nothing to go by
    assert W.of_step(root, entry) is None                                # a run-file entry names no notebook
    assert W.of_record(root, "no/such.provenance.json") is None
    record.write_text(json.dumps({"argv": ["cartoagent"]}), encoding="utf-8")
    assert W.of_record(root, record) is None                             # a Record no step wrote


def test_note_added_above_shifts_the_cell_number_and_keeps_the_match(tmp_path):
    root, nb = _runbook(tmp_path)
    shifted = CELLS[:2] + [("md", "A new note.\n\n### About the values")] + CELLS[2:]
    NB.write_nb(nb, shifted)                                             # the run file is left as it was
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["cell"] == 8 and p["cell_id"] == "c8" and p["heading"] == "Marker genes by label"
    assert p["edited_since"] is False and p["context_changed"] is False  # notes are not part of any hash
    assert p["uses"] == [{"name": "D", "cell": 3}, {"name": "PB", "cell": 3}, {"name": "MK", "cell": 3}]
    b = W.book(root, NOTEBOOK)
    assert b.cells()[3]["heading"] == "About the values" and b.edited_since() == []


def test_edited_cell_gives_edited_since_and_no_cell(tmp_path):
    root, nb = _runbook(tmp_path)
    edited = list(CELLS)
    edited[7] = DOT_INF.replace("TRAC,CD3E", "TRAC,CD3E,CD2")
    NB.write_nb(nb, edited)
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["edited_since"] is True and p["cell"] is None and p["cell_id"] is None and p["heading"] is None
    assert p["sets"] == [] and p["uses"] == []
    assert p["made"] == [f"{RES}/infiltrate.dotplot.png", f"{RES}/infiltrate.dotplot.tsv"]   # still from the run file
    assert p["command"] == "cartoagent plot dotplot"
    # the cell beside it is untouched
    assert W.of_file(root, f"{RES}/glomeruli.dotplot.png")["cell"] == 6
    b = W.book(root, NOTEBOOK)
    assert [e["made"] for e in b.edited_since()] == [p["made"]]
    assert b.cells()[7]["steps"] == [] and b.cells()[7]["made"] == []
    # editing only spaces at line ends is not an edit
    NB.write_nb(nb, CELLS[:7] + [DOT_INF.replace("\n", "   \n") + "\n\n"] + CELLS[8:])
    assert W.of_file(root, f"{RES}/infiltrate.dotplot.png")["cell"] == 7


def test_value_edited_above_keeps_the_cell_and_says_context_changed(tmp_path):
    root, nb = _runbook(tmp_path)
    edited = list(CELLS)
    edited[2] = VALUES.replace('"kidney-sc"', '"kidney-other"')
    NB.write_nb(nb, edited)
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["cell"] == 7 and p["edited_since"] is False and p["context_changed"] is True


def test_file_rewritten_by_the_new_cell_wins_over_the_old_entry(tmp_path):
    """After an edit and `notebook run --cells`, the run file has the old entry (its cell is gone) and the new
    one. The file belongs to the cell that is in the notebook now."""
    root, nb = _runbook(tmp_path)
    edited = list(CELLS)
    edited[7] = DOT_INF.replace("TRAC,CD3E", "TRAC,CD3E,CD2")
    NB.write_nb(nb, edited)
    old = NB.read_runfile(nb)
    new = NB.write_runfile(nb, [STEPS[3]], clean=False)["steps"][0]
    old["steps"].insert(0, new)                                # also when the new entry is not the last one
    (root / NOTEBOOK).with_name("07-flows-dotplots.run.json").write_text(json.dumps(old), encoding="utf-8")
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["cell"] == 7 and p["edited_since"] is False and p["key"] == new["key"]
    assert len(W.book(root, NOTEBOOK).edited_since()) == 1


def test_loop_cell_gives_one_cell_for_many_files(tmp_path):
    root, _ = _runbook(tmp_path)
    files = [f"{RES}/glomeruli.marker-shares.tsv", f"{RES}/glomeruli.marker-shares.png",
             f"{RES}/infiltrate.marker-shares.tsv", f"{RES}/infiltrate.marker-shares.png"]
    places = [W.of_file(root, f) for f in files]
    assert [p["cell"] for p in places] == [9, 9, 9, 9]
    assert len({p["key"] for p in places}) == 4 and {p["heading"] for p in places} == {"Marker shares"}
    assert places[0]["sets"] == []                             # loop names are not values of the cell
    assert places[0]["uses"] == [{"name": "GLOM", "cell": 2}, {"name": "INF", "cell": 2}, {"name": "D", "cell": 2}]
    assert places[1]["reads"] == [] and places[0]["command"] == "cartoagent composition"   # own-unit file: not listed
    cell = W.book(root, NOTEBOOK).cells()[9]
    assert cell["made"] == files and [s["command"] for s in cell["steps"]] == [
        "cartoagent composition", "cartoagent plot marker-shares"] * 2
    # two calls in one cell without a loop
    assert [W.of_file(root, f"{RES}/{r}.sankey.png")["cell"] for r in ("glomeruli", "infiltrate")] == [4, 4]


def test_cell_with_no_heading_above_gives_none(tmp_path):
    cells = [("md", "# Only a title\n\nSome words."), DECL, 'nb.step("info", out="results/a")',
             ("md", "Words, no heading."), 'nb.step("info", out="results/b")']
    steps = [{"cell": 2, "writes": [f"{RES}/a.tsv"]}, {"cell": 4, "writes": [f"{RES}/b.tsv"]}]
    root, _ = _runbook(tmp_path, cells, steps)
    assert W.of_file(root, f"{RES}/a.tsv")["heading"] is None      # the title is not a heading above a cell
    b = W.of_file(root, f"{RES}/b.tsv")
    assert b["cell"] == 4 and b["heading"] is None and b["uses"] == [] and b["sets"] == []


def test_second_heading_of_the_first_note_counts(tmp_path):
    cells = [("md", "# Title\n\n## First part"), DECL, 'nb.step("info", out="results/a")']
    root, _ = _runbook(tmp_path, cells, [{"cell": 2, "writes": [f"{RES}/a.tsv"]}])
    assert W.of_file(root, f"{RES}/a.tsv")["heading"] == "First part"


def test_values_from_a_values_cell_and_from_an_earlier_step_cell(tmp_path):
    cells = [
        ("md", "# T"), DECL,
        'D = "kidney-sc"\nSIZE = 3',                                                         # 2 values
        'from cartoagent import viewer\nGENES = "A,B"\nr = nb.step("info", dataset=D, out="results/a")\n'
        'desc = viewer.describe(dataset=D, layers="x")',                                     # 3 step
        'D2 = D\nnb.step("plot x", dataset=D2, genes=GENES, n=SIZE, out="results/b")\n'
        'nb.draw(desc, out="results/c")\nprint(r, len(GENES), viewer)',                      # 4 (free: print)
        'SIZE = 5',                                                                          # 5 values, set again
        'nb.step("info", n=SIZE, out="results/d")',                                          # 6
    ]
    steps = [{"cell": 3, "writes": [f"{RES}/a.tsv"]}, {"cell": 4, "writes": [f"{RES}/b.tsv"]},
             {"cell": 6, "writes": [f"{RES}/d.tsv"]}]
    root, _ = _runbook(tmp_path, cells, steps)
    a, b, d = (W.of_file(root, f"{RES}/{x}.tsv") for x in "abd")
    assert a["sets"] == ["GENES", "desc"] and a["uses"] == [{"name": "D", "cell": 2}]   # not r: a helper result
    assert b["sets"] == ["D2"]
    assert b["uses"] == [{"name": "D", "cell": 2}, {"name": "GENES", "cell": 3}, {"name": "SIZE", "cell": 2},
                         {"name": "desc", "cell": 3}, {"name": "r", "cell": 3}]     # not nb, print, len, viewer
    assert d["uses"] == [{"name": "SIZE", "cell": 5}]                               # the last cell above that sets it
    rows = W.book(root, NOTEBOOK).cells()
    assert rows[2]["sets"] == ["D", "SIZE"] and rows[2]["used_by"] == [3, 4]
    assert rows[3]["used_by"] == [4] and rows[5]["used_by"] == [6] and rows[1]["used_by"] == []
    assert [r["kind"] for r in rows] == ["text", "declaration", "constants", "step", "free", "constants", "step"]


def test_names_inside_functions_and_comprehensions_are_not_values_from_above(tmp_path):
    cells = [("md", "# T"), DECL, 'ITEMS = ["a", "b"]\nx = 1',
             'def f(x, y=ITEMS):\n    z = x\n    return z\nnames = [x for x in ITEMS]\nx += 1\n'
             'nb.step("info", out=f"results/{names[0]}")']
    root, _ = _runbook(tmp_path, cells, [{"cell": 3, "writes": [f"{RES}/a.tsv"]}])
    p = W.of_file(root, f"{RES}/a.tsv")
    assert p["uses"] == [{"name": "ITEMS", "cell": 2}, {"name": "x", "cell": 2}]    # x only through `x += 1`
    assert p["sets"] == ["names", "x"]


# ------------------------------------------------------------------------------------------------ the rest

def test_title_of_a_notebook(tmp_path):
    root, nb = _runbook(tmp_path)
    want = "07 Flows and dot plots: the layers against each other"
    assert W.title(nb) == W.title(hashing.read(nb)) == W.book(root, NOTEBOOK).title == want
    assert W.title(NB.write_nb(tmp_path / "a.ipynb", [DECL, ("md", "Words first.\n\n## Then a heading ##")])) == \
        "Then a heading"
    assert W.title(NB.write_nb(tmp_path / "b.ipynb", [("md", "No heading."), ("md", "# Later")])) is None
    assert W.title(NB.write_nb(tmp_path / "c.ipynb", [DECL])) is None
    assert W.title(tmp_path / "missing.ipynb") is None
    assert W.headings("#not one\n```\n# nor this\n```\n~~~\n## nor this\n~~~\n  ### Yes `code`  \n####\n") == \
        [(3, "Yes `code`")]


def test_files_each_cell_makes(tmp_path):
    root, _ = _runbook(tmp_path)
    rows = W.book(root, NOTEBOOK).cells()
    assert [r["index"] for r in rows] == list(range(10))
    assert {r["index"]: r["made"] for r in rows if r["made"]} == {
        4: [f"{RES}/glomeruli.sankey.png", f"{RES}/infiltrate.sankey.png"],
        6: [f"{RES}/glomeruli.dotplot.png", f"{RES}/glomeruli.dotplot.tsv"],
        7: [f"{RES}/infiltrate.dotplot.png", f"{RES}/infiltrate.dotplot.tsv"],
        9: [f"{RES}/glomeruli.marker-shares.tsv", f"{RES}/glomeruli.marker-shares.png",
            f"{RES}/infiltrate.marker-shares.tsv", f"{RES}/infiltrate.marker-shares.png"]}
    assert rows[4]["steps"][0]["records"] == [f"{RES}/glomeruli.sankey.provenance.json"]
    assert rows[2]["sets"] == ["D", "GLOM", "INF", "PB", "MK", "CROSSTAB"] and rows[2]["used_by"] == [4, 6, 7, 9]
    assert [r["heading"] for r in rows] == [None, None, None] + ["Flows between the three models"] * 2 + \
        ["Marker genes by label"] * 3 + ["Marker shares"] * 2


def test_file_no_step_made_and_paths_in_other_forms(tmp_path):
    root, _ = _runbook(tmp_path)
    assert W.of_file(root, f"{RES}/nothing.png") is None
    assert W.of_file(root, "names/kidney-sc.t12-f48.tsv") is None            # read by a step, made by none
    assert W.of_file(root, f"{PB}/t12-f48.glomeruli.pseudobulk.tsv") is None  # its unit has no notebook here
    png = f"{RES}/infiltrate.dotplot.png"
    assert W.of_file(root, root / png)["cell"] == 7                           # an absolute path
    assert W.of_file(root, f"{UNIT}/notebooks/../results/infiltrate.dotplot.png")["file"] == png
    assert W.of_file(root, str(root / png))["file"] == png


def test_file_written_by_a_notebook_of_another_unit_is_still_found(tmp_path):
    root, nb = _runbook(tmp_path)
    other = "common/09-other/results/x.tsv"
    (root / "common/09-other/results").mkdir(parents=True)
    (root / other).write_text("x\n", encoding="utf-8")
    NB.write_runfile(nb, STEPS[:3] + [dict(STEPS[3], writes=STEPS[3]["writes"] + [other])])
    assert W.of_file(root, other)["cell"] == 7


def test_reads_from_outside_the_runbook_are_counted_not_listed(tmp_path):
    root, nb = _runbook(tmp_path)
    outside = {"path": str(tmp_path / "elsewhere" / "big.tsv"), "sha256": "0" * 64, "size": 1}
    NB.write_runfile(nb, [dict(STEPS[3], reads=STEPS[3]["reads"] + [outside])])
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["reads_outside"] == 1 and len(p["reads"]) == 3
    assert str(tmp_path) not in json.dumps(p)


def test_notebook_missing_or_broken_and_no_run_file(tmp_path):
    root, nb = _runbook(tmp_path)
    entry = NB.read_runfile(nb)["steps"][3]
    nb.write_text("{ not json", encoding="utf-8")
    p = W.of_file(root, f"{RES}/infiltrate.dotplot.png")
    assert p["cell"] is None and p["edited_since"] is False and p["problem"]
    assert p["made"] and W.book(root, NOTEBOOK).cells() == [] and W.book(root, NOTEBOOK).edited_since() == []
    nb.unlink()
    assert W.of_step(root, entry, notebook=NOTEBOOK)["problem"]
    assert W.of_file(root, f"{RES}/infiltrate.dotplot.png") is None           # the unit has no notebook now
    # a notebook that was never run: no run file
    NB.write_nb(nb, CELLS)
    nb.with_name("07-flows-dotplots.run.json").unlink()
    assert W.of_file(root, f"{RES}/infiltrate.dotplot.png") is None
    b = W.book(root, NOTEBOOK)
    assert b.runfile is None and all(c["made"] == [] for c in b.cells()) and b.cells()[7]["sets"] == ["GENES_INF"]
    # a step whose cell could not be told when it ran (the Record says recorded: false)
    p = W.of_step(root, {"notebook": NOTEBOOK, "key": None, "cell_sha256": None, "recorded": False})
    assert p["cell"] is None and p["edited_since"] is False and p["problem"] is None
