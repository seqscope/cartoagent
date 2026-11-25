"""The facts file of the Report, `summary/sources.json`: what made each figure, flow, table and number
(`cartoagent.report.collect.source_facts`, written by `cartoagent.report.export.write_sources`).

The Runbook is the fixture of tests/helpers/summary.py, with a few files added here: a Judgement file named by
`judgements:` in runbook.yaml, a notebook whose table is made by Free cell code, and a table made by hand. What
the Report notebook would have collected is written out by hand below, so no notebook session is started. The
export itself, with a real session, is in tests/test_report_export.py. No network.
"""

import json
import re
import types

import pytest

from cartoagent import pages, runbook
from cartoagent.notebook import status
from cartoagent.pages import links
from cartoagent.report import claims as C
from cartoagent.report import collect, shapes
from helpers import notebooks as NB
from helpers import summary as S

TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
FREE_NB = "common/04-free/notebooks/04-free.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"
FREE_TABLE = "common/04-free/results/free.tsv"
VERDICTS = "common/03-flow/results/flow.verdicts.tsv"
HAND_TABLE = "markers.tsv"
FREE_CELLS = [
    'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=["results/free.tsv"])',
    "import pandas as pd\npd.DataFrame({'x': [1]}).to_csv('results/free.tsv', sep='\\t', index=False)",
]


def number(nid, table, row_index, col, missing=False):
    n = {"id": nid, "label": nid, "note": None, "tsv": table, "row": {"tile": "a"}, "col": col, "format": None,
         "unit": None}
    if missing:
        return dict(n, value=None, display="MISSING", error=f"no row of {table} matches", source=None)
    return dict(n, value=1.0, display="1", error=None, source={"tsv": table, "row_index": row_index, "col": col})


def figure(fid, kind, path, **more):
    return dict({"id": fid, "kind": kind, "path": path, "image": None, "item": None, "copy": None,
                 "columns": None, "max_rows": None, "record": None, "caption": None, "display_item": None,
                 "notebook": None}, **more)


def collected_by_hand():
    """What the cells of the Report notebook of this fixture would have written down."""
    return {
        "numbers": {"size_a": number("size_a", NB.TILE_TABLE, 0, "size"),
                    "red_a": number("red_a", NB.TILE_TABLE, 0, "red_sum"),
                    "red_b": number("red_b", NB.TILE_TABLE, 1, "red_sum"),
                    "share_a": number("share_a", S.FLOW_TABLE, 0, "share")},
        "figures": [figure("panel", "image", NB.PANEL_PNG, item=S.ITEM_NAME, record=S.PANEL_RECORD,
                           display_item={"name": S.ITEM_NAME, "status": "verified"}, notebook=PANEL_NB),
                    figure("tile_a", "image", NB.TILE_A, copy=S.COPY, record=S.TILES_RECORD, notebook=TILES_NB),
                    figure("flow", "sankey", S.FLOW_JSON, image=S.FLOW_PNG, record=S.FLOW_RECORD, notebook=FLOW_NB),
                    figure("tiles", "table", NB.TILE_TABLE, record=S.TILES_RECORD, notebook=TILES_NB),
                    figure("shares", "table", S.FLOW_TABLE, record=S.FLOW_RECORD, notebook=FLOW_NB),
                    figure("free", "table", FREE_TABLE),
                    figure("by_hand", "table", HAND_TABLE)],
    }


@pytest.fixture
def fx(tmp_path):
    """The Runbook of the summary fixture, plus: the flow step reads the Names table and a verdicts file that
    runbook.yaml names under `judgements:`; a notebook whose table is made by Free cell code; a table made by
    hand."""
    fx = S.fixture_summary(tmp_path)
    root = fx.root
    meta = root / "runbook.yaml"
    meta.write_text(meta.read_text() + "judgements:\n- common/03-flow/results/*.verdicts.tsv\n")
    (root / VERDICTS).write_text("tile\tverdict\na\tsupported\n")
    NB.write_runfile(fx.flow_nb, [{"cell": S.FLOW_STEP, "command": "python scripts/flow.py", "record": S.FLOW_RECORD,
                                   "reads": [S.FLOW_SCRIPT, NB.TILE_TABLE, S.NAMES, VERDICTS],
                                   "needs": [NB.TILE_TABLE],
                                   "writes": [S.FLOW_TABLE, S.FLOW_JSON, S.FLOW_PNG]}], clean=True, root=root)
    free = NB._unit(root, "common/04-free")
    free_nb = NB.write_nb(free / "notebooks" / "04-free.ipynb", FREE_CELLS)
    (root / FREE_TABLE).write_text("x\n1\n")
    NB.write_runfile(free_nb, [], clean=True, root=root)
    (root / HAND_TABLE).write_text("gene\tcell_type\nNPHS1\tpodocyte\n")
    return fx


def facts(fx, collected=None):
    return collect.source_facts(fx.root, collected or collected_by_hand(), C.load(fx.claims))


def text_of(fx, collected=None):
    text, bad = collect.sources_text(facts(fx, collected)["entries"])
    assert bad == []
    return text


def entry(found, kind, key):
    """The one entry of a kind with this id (or, for a table file, this file)."""
    hits = [e for e in found["entries"] if e["kind"] == kind and (e["id"] or e["file"]) == key]
    assert len(hits) == 1, (kind, key, hits)
    return hits[0]


# ------------------------------------------------------------------------------------------------ first: no fault

def test_the_file_changes_nothing_in_the_status_or_the_runbook_check(fx):
    """A new file in summary/ is no stray result and no fault: the notebook status and `runbook check` say the
    same with it as without it, and it is a tracked file."""
    path = shapes.files(fx.root)["sources"]
    assert path == fx.root / pages.SOURCES_FILE and not path.exists()
    judged, issues = status.judge(fx.root), [str(i) for i in runbook.check(fx.root).issues]
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}

    assert pages.write_text(path, text_of(fx)) is True
    assert status.judge(fx.root) == judged
    # but for the one hint the file makes possible: a warning (never an error) for each script that drew a
    # figure the file lists, one line per script; every other line of the check is as it was
    from cartoagent.report import export as E
    said = [str(i) for i in runbook.check(fx.root).issues]
    OWN = (" If no command draws it, give the reason once in runbook.yaml (own_scripts: {<script path>: <reason>}) "
           "and this warning becomes a note.")
    hints = [f"warning: {figure}: {E.script_figure_text(script)}{OWN}"
             for figure, script in ((NB.TILE_A, "common/01-tiles/scripts/tiles.py"), (S.FLOW_JSON, S.FLOW_SCRIPT))]
    assert [line for line in said if line not in hints] == issues
    assert sorted(line for line in said if line in hints) == sorted(hints) and len(said) == len(issues) + 2
    assert not [r for r in status.judge(fx.root)["results"] if r["path"].startswith("summary/")]
    assert {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)} == tracked | {pages.SOURCES_FILE}
    assert pages.check_sources(pages.read_sources(fx.root)) == []


# ------------------------------------------------------------------------------------------------ the entries

def test_every_figure_flow_table_and_number_has_an_entry_with_its_maker(fx):
    found = facts(fx)
    kinds = [(e["kind"], e["id"] or e["file"]) for e in pages.sources_object(found["entries"])["entries"]]
    assert kinds == [("figure", "panel"), ("figure", "tile_a"), ("flow", "flow"),
                     ("table", "by_hand"), ("table", "free"), ("table", "shares"), ("table", "tiles"),
                     ("number", "red_a"), ("number", "red_b"), ("number", "share_a"), ("number", "size_a"),
                     ("table file", NB.TILE_TABLE), ("table file", S.FLOW_TABLE)]
    for e in found["entries"]:
        assert set(e) <= set(pages.SOURCE_KEYS) and e["made"] in pages.MADE
        if (e["id"] or e["file"]) not in ("free", "by_hand"):
            assert e["notebook"] and e["step"] and e["command"], e

    tile = entry(found, "figure", "tile_a")
    key = next(s["key"] for s in NB.read_runfile(fx.base.tiles_nb)["steps"])
    assert tile == {"id": "tile_a", "kind": "figure", "file": NB.TILE_A, "notebook": TILES_NB, "step": key,
                    "command": "python scripts/tiles.py", "item": None, "made": "step", "rests_on": [],
                    "claims": ["c_red"]}
    flow = entry(found, "flow", "flow")
    assert (flow["file"], flow["notebook"], flow["made"], flow["claims"]) == (S.FLOW_JSON, FLOW_NB, "step", ["c_red"])

    # a number names its table, the row of data counted from 1 (as the cell and the page print it; the
    # collected file holds row_index 1, counted from 0), and the column
    red_b = entry(found, "number", "red_b")
    assert (red_b["file"], red_b["row"], red_b["column"]) == (NB.TILE_TABLE, 2, "red_sum")
    assert entry(found, "number", "red_a")["row"] == 1
    assert (red_b["notebook"], red_b["made"], red_b["claims"]) == (TILES_NB, "step", ["c_red"])
    assert "row" not in tile and "column" not in tile

    # a table stands behind the claims that quote it and the claims that quote a number read from its file
    assert entry(found, "table", "tiles")["claims"] == ["c_red", "c_size"]
    assert entry(found, "table file", NB.TILE_TABLE)["claims"] == ["c_size", "c_red"]
    assert entry(found, "table file", S.FLOW_TABLE)["claims"] == ["c_red"]
    assert entry(found, "figure", "panel")["claims"] == ["c_size"]


def test_a_command_of_cartoagent_is_named_without_the_program(fx):
    assert entry(facts(fx), "figure", "panel")["command"] == "plot panel"


def test_a_table_lists_the_judgement_files_and_names_tables_behind_it_and_a_score_table_does_not(fx):
    found = facts(fx)
    rests = [VERDICTS, S.NAMES]                         # in the order of their paths
    assert sorted(rests) == rests
    assert entry(found, "table", "shares")["rests_on"] == rests
    assert entry(found, "number", "share_a")["rests_on"] == rests
    assert entry(found, "table file", S.FLOW_TABLE)["rests_on"] == rests
    # the tiles table is made from a seed alone: nothing decided by a person stands behind it
    assert entry(found, "table", "tiles")["rests_on"] == []
    assert entry(found, "number", "size_a")["rests_on"] == []
    assert entry(found, "table file", NB.TILE_TABLE)["rests_on"] == []
    # the list is kept for tables and numbers; the page writer still gets it for a flow
    assert entry(found, "flow", "flow")["rests_on"] == [] and found["made_by"]["flow"]["rests_on"] == rests


def test_only_what_the_step_itself_read_stands_behind_a_table(fx):
    """A run-file entry also stores the rest of the notebook's needs list (`needs`), for the question "is this
    out of date". A Names table that is only there is not behind the table: the step never opened it. (A
    notebook whose needs list names `names/*.tsv` would otherwise put every Names table behind each of its
    tables.) It is behind the table once the step read it."""
    run = fx.root / TILES_NB.replace(".ipynb", ".run.json")
    d = json.loads(run.read_text(encoding="utf-8"))
    step = next(s for s in d["steps"] if any(w.get("path") == NB.TILE_TABLE for w in s.get("writes") or []))
    names = {"path": S.NAMES, "sha256": "0" * 64, "size": 1}
    assert S.NAMES not in [f.get("path") for f in step.get("reads") or []]
    step["needs"] = list(step.get("needs") or []) + [names]
    run.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    found = facts(fx)
    assert entry(found, "table", "tiles")["rests_on"] == []
    assert entry(found, "number", "size_a")["rests_on"] == []
    step["reads"] = list(step.get("reads") or []) + [names]
    run.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    assert entry(facts(fx), "table", "tiles")["rests_on"] == [S.NAMES]


def test_a_names_table_is_known_from_runbook_yaml_alone(fx):
    """Without the Record that says `annotate apply` wrote it, the Names table is still found: runbook.yaml lists
    it under `names:`."""
    (fx.root / S.NAMES_RECORD).unlink()
    assert entry(facts(fx), "table", "shares")["rests_on"] == [VERDICTS]
    meta = fx.root / "runbook.yaml"
    meta.write_text(meta.read_text().replace("names: {}", "names: {toy: {tiles: " + S.NAMES + "}}"))
    assert entry(facts(fx), "table", "shares")["rests_on"] == [VERDICTS, S.NAMES]


def test_an_item_free_cell_code_and_a_file_no_notebook_makes(fx):
    found = facts(fx)
    panel = entry(found, "figure", "panel")
    assert (panel["made"], panel["item"], panel["notebook"]) == ("item", S.ITEM_NAME, PANEL_NB)
    free = entry(found, "table", "free")
    assert (free["made"], free["notebook"], free["step"], free["command"]) == ("free cell code", FREE_NB, None, None)
    hand = entry(found, "table", "by_hand")
    assert (hand["made"], hand["notebook"], hand["step"], hand["item"]) == ("no notebook", None, None, None)
    assert found["made_by"]["free"]["free_code"] is True and found["made_by"]["free"]["cell"] is None
    assert found["made_by"]["by_hand"]["cell"] is None and found["made_by"]["tiles"]["free_code"] is False


def test_a_number_that_could_not_be_read_keeps_its_table_and_column(fx):
    collected = collected_by_hand()
    collected["numbers"]["red_b"] = number("red_b", NB.TILE_TABLE, None, "red_sum", missing=True)
    found = facts(fx, collected)
    red_b = entry(found, "number", "red_b")
    assert (red_b["file"], red_b["row"], red_b["column"]) == (NB.TILE_TABLE, collect.ROW_NOT_FOUND, "red_sum")
    assert collect.sources_text(found["entries"])[1] == []


# ------------------------------------------------------------------------------------------------ a tracked file

def test_no_date_no_machine_path_no_cell_number_and_the_same_bytes_twice(fx):
    text = text_of(fx)
    assert text == text_of(fx) and text.endswith("\n")
    obj = json.loads(text)
    assert obj["version"] == pages.SOURCES_VERSION and pages.check_sources(obj) == []
    for word in ("/Users/", "/private/", "/home/", "/var/", str(fx.root), str(fx.root.parent), "http"):
        assert word not in text, word
    assert not re.search(r"\b(19|20)\d\d-\d\d-\d\d\b|\b\d\d:\d\d\b", text)            # no date, no time
    keys = {k for e in obj["entries"] for k in e}
    assert keys <= set(pages.SOURCE_KEYS)
    assert not keys & {"cell", "cell_id", "heading", "title", "anchor", "page", "edited_since", "date", "status"}
    for e in obj["entries"]:
        for p in [e["file"], e["notebook"], *e["rests_on"]]:
            assert p is None or (links.normal(p) == p and (fx.root / p).exists()), p


def test_a_note_moved_or_renamed_changes_the_page_facts_and_not_the_file(fx):
    """The heading above a step and the title of a notebook are of the notebook as it is now: the page writer
    gets them, the tracked file does not hold them."""
    before = text_of(fx)
    was = facts(fx)["made_by"]["tile_a"]
    assert (was["heading"], was["title"]) == (None, "Tiles")
    cells = list(NB.TILES_CELLS)
    cells[0] = ("md", "# Two tiles\n\nTwo small tiles and a table, for the item.")
    cells.insert(NB.TILES_STEP, ("md", "## Draw the tiles\n\nThe colours come from the seed."))
    NB.write_nb(fx.base.tiles_nb, cells)
    now = facts(fx)["made_by"]["tile_a"]
    assert (now["heading"], now["title"], now["edited_since"]) == ("Draw the tiles", "Two tiles", False)
    assert text_of(fx) == before


# ------------------------------------------------------------------------------------------------ for the page

def test_the_page_writer_gets_notebook_heading_item_and_steps(fx):
    found = facts(fx)
    made_by, by_file = found["made_by"], found["made_by_file"]
    assert set(made_by) == {"panel", "tile_a", "flow", "tiles", "shares", "free", "by_hand"}
    assert set(by_file) == {NB.TILE_TABLE, S.FLOW_TABLE}                 # the tables the page adds by itself
    # no "anchor": it named a step on the page beside a notebook, and no such page is written any more
    keys = {"notebook", "free_code", "file", "made", "item", "title", "cell", "heading", "step",
            "command", "edited_since", "steps", "rests_on"}
    assert all(set(m) == keys for m in list(made_by.values()) + list(by_file.values()))

    tile = made_by["tile_a"]
    assert tile["notebook"] == TILES_NB and isinstance(tile["cell"], int)
    assert (tile["title"], tile["steps"], tile["item"], tile["free_code"]) == ("Tiles", 1, None, False)
    assert tile["cell"] == NB.TILES_STEP and not hasattr(links, "made_anchor")

    panel = made_by["panel"]
    assert (panel["item"], panel["made"]) == (S.ITEM_NAME, "item")
    assert panel["cell"] == NB.PANEL_STEP and panel["steps"] == 1
    assert made_by["flow"]["cell"] == by_file[S.FLOW_TABLE]["cell"] == S.FLOW_STEP
    assert by_file[NB.TILE_TABLE] == made_by["tiles"]


def test_a_kept_image_that_is_a_copy_points_at_the_last_step_of_its_item_notebook(fx):
    """An item notebook may make its image under cache/ and `figures accept` keeps a copy of it: the place to
    show is then the step that made the image the copy was taken from."""
    root = fx.root
    made = "items/01-panel/cache/rebuilt/panel.panel.png"
    (root / made).parent.mkdir(parents=True)
    (root / made).write_bytes((root / NB.PANEL_PNG).read_bytes())
    (root / made).with_suffix(".pdf").write_bytes((root / NB.PANEL_PDF).read_bytes())
    NB.write_runfile(fx.base.panel_nb, [{"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                                         "record": S.PANEL_RECORD, "reads": [NB.TILE_A, NB.TILE_B],
                                         "writes": [made[:-len("png")] + "pdf", made]}], clean=True, root=root)
    panel = facts(fx)["made_by"]["panel"]
    assert (panel["made"], panel["item"], panel["notebook"]) == ("item", S.ITEM_NAME, PANEL_NB)
    assert panel["cell"] == NB.PANEL_STEP and panel["command"] == "plot panel"


def test_an_edited_cell_is_said_and_the_file_still_has_its_notebook(fx):
    cells = list(NB.TILES_CELLS)
    cells[NB.TILES_STEP] = cells[NB.TILES_STEP].replace("seed=SEED", "seed=SEED + 1")
    NB.write_nb(fx.base.tiles_nb, cells)
    tile = facts(fx)["made_by"]["tile_a"]
    assert tile["edited_since"] is True and tile["heading"] is None
    assert tile["notebook"] == TILES_NB and tile["made"] == "step"


# ------------------------------------------------------------------------------------------------ writing it

def test_write_sources_writes_only_when_the_text_differs_and_never_a_wrong_shape(fx):
    from cartoagent.report import export as E
    path = shapes.files(fx.root)["sources"]
    spec = types.SimpleNamespace(sources=facts(fx)["entries"])
    warnings = []
    assert E.write_sources(fx.root, spec, warnings) == path and warnings == []
    assert path.read_text() == text_of(fx)
    first = path.stat().st_mtime_ns
    assert E.write_sources(fx.root, spec, warnings) == path and path.stat().st_mtime_ns == first

    # facts without the shape: nothing is written, one plain line, the file of the earlier export stays
    bad = types.SimpleNamespace(sources=spec.sources + [dict(spec.sources[0])])
    assert E.write_sources(fx.root, bad, warnings) == path and path.read_text() == text_of(fx)
    assert len(warnings) == 1 and "summary/sources.json was not written" in warnings[0]
    assert "listed twice" in warnings[0] and str(fx.root) not in warnings[0]
    path.unlink()
    assert E.write_sources(fx.root, bad, []) is None and not path.exists()
