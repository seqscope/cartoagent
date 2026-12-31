"""One walk through the Report route, with real sessions and the real commands, on the small Runbook of
tests/helpers/summary.py. Nothing is replaced by a stand-in. Needs the notebook extra. No network, no Dataset.

The walk (`test_the_walk_...`):

  1. the Runbook on the old route (summary/report.yaml and the stand-in notebook), its notebooks run for real;
     the old page is built;
  2. `report convert`, `report export`: the Report at once, with nothing to approve; the numbers are read from
     the same rows as on the old route;
  3. each kind of change is made the way it really happens (a cell of an upstream notebook is edited, the
     notebooks are run clean, the Display item is accepted, export). Every export writes the Report; what the
     export says about it is read from its result:
       - a Judgement cell is added to the Report notebook        the Report, nothing said
       - a caption edited and a claim reworded                  the Report, with the new words
       - a status edited in claims.yaml                         the Report; the change is printed
       - a code cell of a common notebook edited, not run       the Report, with `not-clean` warnings that name
                                                                the notebooks to run; --strict exits 4
       - that notebook run (the seed of the tiles changed)      a warning for the Display item until it is
                                                                accepted; then the changed numbers are printed
       - a data or drawing option of the step behind the panel  the Report

Two more tests change a file by hand (a result table at a displayed digit; an image replaced): the export
writes the Report and warns (`not-clean`, "changed by hand"), and running the notebook that makes the file
takes the warning away.

Every test here starts real Jupyter kernels many times (about 80 s in all), so the file is marked `slow`: run it
with CARTOAGENT_SLOW_TESTS=1, before a merge or a release. test_report_changes and test_report_export cover each
step without a kernel walk.
"""

import hashlib
import json

import pytest
import yaml

from cartoagent import cli
from cartoagent import notebook as NBK
from cartoagent.report import shapes
from helpers import notebooks as NB
from helpers import summary as S

AT = ("--runbook", "toy")
TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"
REPORT_NB = f"{shapes.SUMMARY_DIR}/{shapes.NOTEBOOK_FILE}"
WHOLE = "(whole Report)"

pytestmark = pytest.mark.slow


# ------------------------------------------------------------------------------------------------ fixtures

@pytest.fixture
def run(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, the JSON payload, what was printed for a person)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *[str(a) for a in args]])
        cap = capsys.readouterr()
        out = cap.out.strip().splitlines()
        assert len(out) == 1, f"--json must print exactly one line on stdout, got: {out}"
        return e.value.code, json.loads(out[0]), cap.err
    return _run


@pytest.fixture
def personal(workspace, monkeypatch, tmp_path):
    """The personal folder of an isolated Workspace, for a Runbook that `--runbook toy` finds."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return workspace / "personal"


# ------------------------------------------------------------------------------------------------ small helpers

def ok(got):
    code, res, err = got
    assert code == 0, res.get("message") or res
    return res["result"], err


def found(result):
    """{claim id or WHOLE: [(kind, what)]} of an export's result: what is not in order, by the claim it stands
    behind (WHOLE: behind no claim in particular)."""
    out = {}
    for p in result["problems"]:
        for cid in p["claims"] or [WHOLE]:
            out.setdefault(cid, []).append((p["kind"], p["what"]))
    return out


def kinds(result):
    return {p["kind"] for p in result["problems"]}


def finding(result, claim_id, kind, what):
    return next(p for p in result["problems"] if p["kind"] == kind and p["what"] == what and claim_id in p["claims"])


def edit_cell(notebook, old, new):
    """Change the text of the one cell of a notebook that holds `old`, as an edit in JupyterLab would."""
    nb = json.loads(notebook.read_text(encoding="utf-8"))
    hits = [c for c in nb["cells"] if old in "".join(c["source"])]
    assert len(hits) == 1, (old, len(hits))
    hits[0]["source"] = "".join(hits[0]["source"]).replace(old, new).splitlines(keepends=True)
    notebook.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def add_cell_before(notebook, marker, source):
    """Put a new code cell before the first cell that holds `marker`."""
    nb = json.loads(notebook.read_text(encoding="utf-8"))
    at = next(i for i, c in enumerate(nb["cells"]) if marker in "".join(c["source"]))
    nb["cells"].insert(at, {"cell_type": "code", "id": "added-by-the-walk", "metadata": {}, "execution_count": None,
                            "outputs": [], "source": source.splitlines(keepends=True)})
    notebook.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def edit_words(root, change):
    """Change summary/claims.yaml: `change` gets the words as a dict."""
    path = shapes.files(root)["claims"]
    words = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(words)
    path.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True), encoding="utf-8")


def claim_of(words, claim_id):
    return next(c for c in words["claims"] if c["id"] == claim_id)


def collected_numbers(root):
    """{id: the text displayed} as the last run of the Report notebook collected the numbers."""
    data = json.loads(shapes.files(root)["collected"].read_text(encoding="utf-8"))
    return {nid: n["display"] for nid, n in data["numbers"].items()}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_and_accept(run):
    """What follows a change upstream: the notebooks that are out of date are run clean; the Display item's new
    image differs from the kept one, and is accepted (in a real session: on the user's word)."""
    res, _ = ok(run("notebook", "run", "--out-of-date", "--all", *AT))
    assert res["failed"] == [], res["failed"]
    code, out, _ = run("figures", "verify", "01-panel", *AT)
    assert code == 4 and out["result"]["items"][0]["result"] == "differs", out
    res, _ = ok(run("figures", "accept", "01-panel", *AT))
    assert res["status"] == "verified"


def first_run(run):
    """Every notebook of the fixture run for real (the fixture's results and Records are stand-ins), and the
    panel's real image kept as the Display item."""
    res, _ = ok(run("notebook", "run", "--all", *AT))
    assert res["failed"] == [], res["failed"]
    run_and_accept(run)


def report_is_there(root, result, err, in_order=True):
    """The export wrote the Report (it always does), and nothing of the Draft report of earlier versions."""
    f = shapes.files(root)
    assert result["html"] == str(f["html"]) and f["html"].is_file() and not f["old_draft"].exists()
    assert not f["old_pending"].exists() and not (f["claims"].parent / shapes.OLD_CHECKED_FILE).exists()
    assert f"Report written: {f['html']}" in [line.rstrip() for line in err.splitlines()]
    page = f["html"].read_text(encoding="utf-8")
    assert "Newer results exist" not in page and "<title>DRAFT" not in page and "draft-banner" not in page
    if in_order:
        assert result["problems"] == [], found(result)
    return page


def strict_exits_4(run):
    code, out, _ = run("report", "export", "--strict", *AT)
    assert code == 4 and out["message"].startswith("Report written: ") and "not in order:" in out["message"], out


# ------------------------------------------------------------------------------------------------ the walk

def test_the_walk_from_the_old_route_to_the_report_and_through_each_change(personal, run):
    old = S.fixture_spec(personal)
    root, f = old.root, shapes.files(old.root)
    tiles_nb, panel_nb = old.base.tiles_nb, old.base.panel_nb

    # ---- 1. the old route, with results the notebooks really made
    first_run(run)
    ok(run("notebook", "run", "--out-of-date", "--all", *AT))          # the stand-in notebook, after the accept
    code, out, _ = run("notebook", "status", "--strict", *AT)
    assert code == 0 and out["result"]["clean"] is True, out
    old_check, _ = ok(run("report", "check", "--numbers", *AT))
    assert [n["id"] for n in old_check["numbers"]] == list(S.NUMBERS)
    S.build_old_route(old)
    spec_bytes = old.spec.read_bytes()

    # ---- 2. convert, export: the Report, at once
    res, _ = ok(run("report", "convert", *AT))
    assert res["written"] is True and shapes.route(root) == "report" and old.spec.read_bytes() == spec_bytes
    new_export, err = ok(run("report", "export", "--strict", *AT))
    report_is_there(root, new_export, err)
    assert shapes.OLD_SPEC_FILE in err and "is not read" in err         # the old spec is still there, and unused
    code, out, _ = run("notebook", "status", "--strict", *AT)
    assert code == 0 and out["result"]["clean"] is True, out
    assert old.spec.read_bytes() == spec_bytes and (old.summary / "report.html").is_file()   # nothing old removed
    new_check, _ = ok(run("report", "check", "--numbers", *AT))          # the same numbers, read from the same rows
    assert new_check["numbers"] == old_check["numbers"]
    assert all(n["source"] and n["source"]["tsv"] == S.NUMBERS[n["id"]][0] for n in new_check["numbers"])

    # ---- 3. a Judgement cell: report.yaml could not name the names table, so the converter wrote none
    assert "nb.judgement" not in f["notebook"].read_text(encoding="utf-8")
    add_cell_before(f["notebook"], "nb.claim(", f'nb.judgement("../{S.NAMES}", claims=["c_names"])')
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)

    # ---- words. a caption edited and a claim reworded: the Report, with the new words
    def reword(words):
        words["figures"]["panel"]["caption"] = "Tile a on the left, tile b on the right."
        claim_of(words, "c_size")["interpretation"] = "Pixel by pixel, the two tiles can be compared."
    edit_words(root, reword)
    res, err = ok(run("report", "export", *AT))
    page = report_is_there(root, res, err)
    assert "Tile a on the left, tile b on the right." in page and "Pixel by pixel, the two tiles" in page

    # ---- a status edited in claims.yaml: the Report says it at once, and the command prints the change
    edit_words(root, lambda words: claim_of(words, "c_red").update(status="supported"))
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)
    assert res["changed_since"] == "the last export"                   # claims.yaml names its round
    assert len(res["what_changed"]) == 1 and res["what_changed"][0].endswith("status partial -> supported")
    assert "What changed since the last export:" in err and res["what_changed"][0] in err
    snap = json.loads((f["history"] / "round-001.json").read_text(encoding="utf-8"))
    assert next(c for c in snap["claims"] if c["id"] == "c_red")["status"] == "supported"
    # ... and changed back: again the Report, again said
    edit_words(root, lambda words: claim_of(words, "c_red").update(status="partial"))
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)
    assert res["what_changed"][0].endswith("status supported -> partial")
    res, err = ok(run("report", "export", *AT))                         # nothing changed: nothing is said
    assert res["what_changed"] == [] and "What changed" not in err

    # ---- not clean: a code cell of a common notebook is edited and nothing is run
    numbers_1 = collected_numbers(root)
    edit_cell(tiles_nb, f"SEED = {NB.SEED}", "SEED = 7")
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err, in_order=False)
    assert kinds(res) == {"not-clean"}
    marks = found(res)
    assert ("not-clean", TILES_NB) in marks["c_size"] and ("not-clean", PANEL_NB) in marks["c_size"]
    assert ("not-clean", TILES_NB) in marks["c_red"] and ("not-clean", FLOW_NB) in marks["c_red"]
    assert ("not-clean", TILES_NB) in marks[shapes.LEAD_ID]
    assert "c_names" not in marks                                       # nothing it rests on is made by a notebook
    assert marks[WHOLE] == [("not-clean", REPORT_NB)]
    # each warning names the command that fixes it, and the page lists the same at its top
    assert f"cartoagent notebook run {TILES_NB} --runbook toy" in err
    page = f["html"].read_text(encoding="utf-8")
    assert f"{TILES_NB} is out of date" in page[page.index('<div class="warns"'):page.index('<section id="claims">')]
    strict_exits_4(run)

    # ---- the notebooks are run: the changes the new seed caused
    res, _ = ok(run("notebook", "run", "--out-of-date", "--all", *AT))
    assert res["failed"] == []
    # the panel was drawn again and its kept image is the old one: a warning until it is accepted
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err, in_order=False)
    assert ("not-clean", "items/01-panel") in found(res)["c_size"]
    assert "not-clean" not in {kind for kind, _ in found(res).get("c_red", [])}
    assert "cartoagent figures verify 01-panel" in err
    numbers_2 = collected_numbers(root)
    changed = [nid for nid in numbers_1 if numbers_1[nid] != numbers_2[nid]]
    assert "red_a" in changed and "red_b" in changed and "size_a" not in changed
    # the numbers that moved are printed, each with what it was and what it is
    for nid in changed:
        assert any(f"({nid}): {numbers_1[nid]} -> {numbers_2[nid]}" in line for line in res["what_changed"]), nid
    assert numbers_2["red_a"] in f["html"].read_text(encoding="utf-8")
    code, out, _ = run("figures", "verify", "01-panel", *AT)
    assert code == 4 and out["result"]["items"][0]["result"] == "differs"
    ok(run("figures", "accept", "01-panel", *AT))
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)
    assert res["what_changed"] == []                                    # the numbers were said by the export before

    # ---- the basis changes once more
    edit_cell(tiles_nb, "SEED = 7", "SEED = 8")
    run_and_accept(run)
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)
    assert any("(red_a): " in line for line in res["what_changed"])

    # ---- a data option of the step that draws the panel (how many micrometres a pixel is)
    edit_cell(panel_nb, 'titles="a,b"', 'titles="a,b", um_per_px=0.5')
    run_and_accept(run)
    res, err = ok(run("report", "export", *AT))
    report_is_there(root, res, err)

    # ---- a drawing option of that step, run clean and accepted
    image = sha(root / NB.PANEL_PNG)
    edit_cell(panel_nb, 'titles="a,b"', 'titles="left,right"')
    run_and_accept(run)
    assert sha(root / NB.PANEL_PNG) != image
    res, err = ok(run("report", "export", "--strict", *AT))
    report_is_there(root, res, err)

    # ---- the end: clean, and the round is still round 1
    code, out, _ = run("notebook", "status", "--strict", *AT)
    assert code == 0 and out["result"]["clean"] is True, out
    assert res["round"] == 1 and sorted(p.name for p in f["history"].iterdir()) == ["round-001.json",
                                                                                    "round-001.spec.yaml"]


# ------------------------------------------------------------------------------------------------ changed by hand

@pytest.fixture
def report(personal, run):
    """The Runbook on the Report route with real results and the Report exported."""
    fx = S.fixture_summary(personal)
    first_run(run)
    res, err = ok(run("report", "export", *AT))
    report_is_there(fx.root, res, err)
    return fx


def test_a_result_table_edited_at_a_displayed_digit_is_not_clean_and_not_a_changed_number(report, run):
    fx = report
    table = fx.root / S.FLOW_TABLE
    made = table.read_text()
    row = next(line for line in made.splitlines() if line.startswith("a\t")).split("\t")
    table.write_text(made.replace("\t".join(row), "\t".join(row[:-1] + ["0.912345"])))
    assert table.read_text() != made

    res, err = ok(run("report", "export", *AT))
    report_is_there(fx.root, res, err, in_order=False)
    assert collected_numbers(fx.root)["share_a"] == "0.912"            # the page shows the table as it is now
    marks = found(res)
    assert marks["c_red"] == [("not-clean", S.FLOW_TABLE)] and marks[shapes.LEAD_ID] == [("not-clean", S.FLOW_TABLE)]
    assert finding(res, "c_red", "not-clean", S.FLOW_TABLE)["now"] == "changed by hand"
    assert kinds(res) == {"not-clean"} and "c_size" not in marks
    assert f"cartoagent notebook run {FLOW_NB} --runbook toy" in err
    strict_exits_4(run)

    # running what is out of date is not enough: the notebook that makes the table is named and must be run
    code, out, _ = run("notebook", "run", "--out-of-date", "--all", *AT)
    assert code == 4 and FLOW_NB in out["message"] and table.read_text() != made
    ok(run("notebook", "run", FLOW_NB, *AT))
    assert table.read_text() == made
    res, err = ok(run("report", "export", *AT))
    report_is_there(fx.root, res, err)


def test_an_image_replaced_by_hand_is_not_clean_and_not_a_changed_figure(report, run):
    from PIL import Image
    fx = report
    image = fx.root / NB.TILE_A
    made = image.read_bytes()
    Image.new("RGB", (NB.SIZE, NB.SIZE), "red").save(image)
    assert image.read_bytes() != made

    res, err = ok(run("report", "export", *AT))
    report_is_there(fx.root, res, err, in_order=False)
    assert kinds(res) == {"not-clean"}
    marks = found(res)
    assert marks["c_red"] == [("not-clean", NB.TILE_A)]
    assert finding(res, "c_red", "not-clean", NB.TILE_A)["now"] == "changed by hand"
    assert marks["c_size"] == [("not-clean", PANEL_NB)]                 # the panel is drawn from that image
    strict_exits_4(run)

    code, out, _ = run("notebook", "run", "--out-of-date", "--all", *AT)
    assert code == 4 and TILES_NB in out["message"] and image.read_bytes() != made
    ok(run("notebook", "run", TILES_NB, *AT))
    assert image.read_bytes() == made
    res, err = ok(run("report", "export", *AT))
    report_is_there(fx.root, res, err)
