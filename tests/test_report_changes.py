"""cartoagent.report.changes: finding the substantial changes of a Report from disk, on the fixture of
tests/helpers/summary.py.

The Report notebook's cells run as plain Python in a Clean run (no kernel), with the real cell helper, the real
cartoagent.report.claims and the real notebook status; nothing is replaced. `export` stands for the part of
`cartoagent report export` that removes the collected file and runs the Report notebook; `recheck` for
`cartoagent report recheck` (it stores what `changes.state` gives with `claims.record_check`). A result that
"its notebook made again" is written by the test, and the stored hashes are brought in line (`remake`).
"""

import json

import pytest
import yaml

from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent import tools
from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing, runfile, status
from cartoagent.report import changes, shapes
from cartoagent.report import claims as C
from helpers import notebooks as NB
from helpers import summary as S

SUMMARY_NB = "summary/notebooks/summary.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
EVERY = ["c_size", "c_red", "c_names", shapes.LEAD_ID]


# ------------------------------------------------------------------------------------------------ helpers

def export(fx):
    """What the export does before it looks for changes: remove the collected file and run the Report notebook
    in a Clean run that collects what can be collected."""
    mp = fx.mp
    (fx.summary / shapes.COLLECTED_FILE).unlink(missing_ok=True)
    mp.setenv(NBK.ENV_CLEAN_RUN, "1")
    mp.setenv(NBK.ENV_NOTEBOOK, str(fx.notebook))
    ns = {}
    for row in hashing.cells(fx.notebook):
        if row["type"] != "code":
            continue
        if "nb" in ns:
            ns["nb"]._cell(row["index"])
        exec(row["source"], ns)                        # noqa: S102 - the fixture's own cells
    runfile.finish_clean(fx.notebook, {"ok": True, "date": NB.CLEAN_DATE,
                                       "code_sha256": hashing.code_sha256(fx.notebook), "seconds": 1,
                                       "cartoagent": {"version": NB.__version__, "commit": None}})
    mp.delenv(NBK.ENV_CLEAN_RUN)
    return collected(fx)


def collected(fx):
    return json.loads((fx.summary / shapes.COLLECTED_FILE).read_text(encoding="utf-8"))


def find(fx):
    p = changes.pending(fx.root, collected(fx), C.load(fx.claims), C.load_checked(fx.root), status.judge(fx.root))
    assert shapes.findings_problems(p) == []
    return p


def kinds(p, cid):
    return [f["kind"] for f in p["claims"][cid]]


def of(p, cid, kind):
    return [f for f in p["claims"][cid] if f["kind"] == kind]


def nothing(p):
    return not p["report"] and not any(p["claims"].values())


def key(fx, p, cid):
    return shapes.pending_key(p["claims"][cid], tools.sha256_file(fx.claims),
                              tools.sha256_file(fx.summary / shapes.COLLECTED_FILE))


def recheck(fx, *ids, by="agent"):
    """Store a re-check of these claims (default: every claim and the lead) for the findings as they are."""
    p, words, col = find(fx), C.load(fx.claims), collected(fx)
    for cid in ids or list(p["claims"]):
        state = changes.state(fx.root, col, words, cid)
        assert shapes.state_problems(state) == []
        clear = [f for f in p["claims"][cid] if f["kind"] not in shapes.NOT_CLEARABLE]
        C.record_check(fx.root, cid, "read again; it still stands", by, "2026-11-20T10:00:00", state, clear,
                       key(fx, p, cid), tool="cartoagent test")


def remake(fx, *rels):
    """These files were made again by their notebooks: bring the stored hashes of the run files, Records and
    item.json in line. The record of re-checks is left as it was."""
    path = shapes.files(fx.root)["checked"]
    keep = path.read_text() if path.is_file() else None
    S.rehash(fx.root, rels)
    if keep is not None:
        path.write_text(keep)


def set_share(fx, text):
    """Write tile a's share in the flow table; returns the text that was there."""
    table = fx.root / S.FLOW_TABLE
    lines = table.read_text().splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("a\t"))
    cells = lines[at].split("\t")
    was, cells[2] = cells[2], text
    lines[at] = "\t".join(cells)
    table.write_text("\n".join(lines) + "\n")
    return was


def edit_claims(fx, change):
    words = yaml.safe_load(fx.claims.read_text())
    change(words)
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))


def claim_of(words, cid):
    return next(c for c in words["claims"] if c["id"] == cid)


def set_params(fx, record, params):
    path = fx.root / record
    rec = json.loads(path.read_text())
    rec["params"] = params
    path.write_text(json.dumps(rec, indent=2) + "\n")


def rewrite(fx, changes_by_index, needs=None):
    cells = list(S.SUMMARY_CELLS)
    if needs is not None:
        cells[1] = S._declaration(needs)
    for i, source in changes_by_index.items():
        cells[i] = source
    NB.write_nb(fx.notebook, [c for c in cells if c is not None])


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """The Runbook on the new route, its Report notebook run once in a Clean run; no claim checked yet."""
    monkeypatch.chdir(tmp_path)                        # the helper changes the working folder: put it back after
    for name in (NBK.ENV_CLEAN_RUN, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(shapes.ENV_COLLECT, "1")
    monkeypatch.setattr(nbmod, "_display", lambda bundle, metadata=None, display_id=None, update=False: display_id)
    fx = S.fixture_summary(tmp_path)
    fx.mp = monkeypatch
    export(fx)
    return fx


@pytest.fixture
def fx(fresh):
    """The same with every claim and the lead re-checked by the agent: nothing is pending."""
    recheck(fresh)
    p = find(fresh)
    assert nothing(p), p
    assert sorted(p["claims"]) == sorted(EVERY)
    return fresh


# ------------------------------------------------------------------------------------------------ kind 4: a status

def test_claim_that_was_never_checked_is_a_finding(fresh):
    p = find(fresh)
    assert {cid: kinds(p, cid) for cid in EVERY} == {cid: ["never-checked"] for cid in EVERY}
    assert p["report"] == []
    assert status.judge(fresh.root)["clean"] is True


def test_check_by_the_user_is_kept_and_does_not_take_the_draft_mark_off(fresh):
    recheck(fresh, "c_size", by="user")
    recheck(fresh, "c_red")
    p = find(fresh)
    assert kinds(p, "c_size") == ["never-checked"] and "by the user" in p["claims"]["c_size"][0]["message"]
    assert kinds(p, "c_red") == []
    checks = C.load_checked(fresh.root)
    assert shapes.last_check(checks, "c_size") is None
    assert shapes.last_check(checks, "c_size", clearing=False)["by"] == "user"
    recheck(fresh, "c_size")
    assert kinds(find(fresh), "c_size") == []


def test_status_changed_by_hand_is_found_and_changes_the_key(fx):
    before = find(fx)
    edit_claims(fx, lambda w: claim_of(w, "c_size").update(status="partial"))
    after = find(fx)                                   # the status was edited after the findings were worked out
    (f,) = of(after, "c_size", "status-by-hand")
    assert (f["what"], f["was"], f["now"]) == ("c_size", "supported", "partial")
    assert key(fx, after, "c_size") != key(fx, before, "c_size")
    assert kinds(after, "c_red") == []
    export(fx)
    p = find(fx)
    assert kinds(p, "c_size") == ["status-by-hand"] and p["report"] == []
    recheck(fx, "c_size")
    assert nothing(find(fx))


def test_key_of_a_claim_changes_when_only_claims_yaml_changes(fx):
    p = find(fx)
    k = key(fx, p, "c_red")
    edit_claims(fx, lambda w: w.update(subtitle="round one"))
    assert find(fx)["claims"]["c_red"] == p["claims"]["c_red"] and key(fx, find(fx), "c_red") != k


def test_claim_taken_out_or_renamed(fx):
    edit_claims(fx, lambda w: (claim_of(w, "c_names").update(id="c_named"), w["questions"].clear()))
    rewrite(fx, {S.CELL_JUDGEMENT: f'nb.judgement("../{S.NAMES}", claims=["c_named"])',
                 S.CELL_CLAIMS[2]: 'nb.claim("c_named")'})
    export(fx)
    p = find(fx)
    assert kinds(p, "c_named") == ["never-checked"] and "c_names" not in p["claims"]
    assert [(f["kind"], f["what"]) for f in p["report"]] == [("claim-removed", "c_names")]
    C.record_removed(fx.root, "c_names", "renamed", "user", "2026-11-20T10:00:00")
    assert [f["kind"] for f in find(fx)["report"]] == ["claim-removed"]     # the user's note clears nothing
    C.record_removed(fx.root, "c_names", "renamed to c_named", "agent", "2026-11-20T10:01:00")
    assert find(fx)["report"] == []
    recheck(fx, "c_named", shapes.LEAD_ID)
    assert nothing(find(fx))


# ------------------------------------------------------------------------------------------------ kind 1: a number

def test_number_changed_at_the_digits_displayed(fx):
    was = collected(fx)["numbers"]["share_a"]["display"]
    set_share(fx, "0.250000")
    remake(fx, S.FLOW_TABLE)
    export(fx)
    p = find(fx)
    (f,) = of(p, "c_red", "number-changed")
    assert (f["what"], f["was"], f["now"]) == ("share_a", was, "0.250") and was != "0.250"
    assert kinds(p, "c_red") == ["number-changed"] and kinds(p, shapes.LEAD_ID) == ["number-changed"]
    assert kinds(p, "c_size") == [] and p["report"] == []
    assert kinds(p, "c_names") == ["judgement-older"]      # the names table was made from the flow table
    recheck(fx, "c_red", shapes.LEAD_ID, "c_names")
    assert nothing(find(fx))
    entry = shapes.last_check(C.load_checked(fx.root), "c_red")
    assert entry["cleared"] == [{"kind": "number-changed", "what": "share_a", "was": was, "now": "0.250"}]
    assert entry["numbers"]["share_a"]["display"] == "0.250"


def test_change_past_the_displayed_digits_is_not_a_finding(fx):
    was = set_share(fx, "0.000000")
    set_share(fx, was[:-1] + ("1" if was[-1] != "1" else "2"))
    remake(fx, S.FLOW_TABLE)
    export(fx)
    p = find(fx)
    assert kinds(p, "c_red") == [] and kinds(p, shapes.LEAD_ID) == [] and kinds(p, "c_size") == []
    assert p["report"] == []


def test_number_whose_row_is_gone(fx):
    table = fx.root / S.FLOW_TABLE
    table.write_text("".join(ln for ln in table.read_text().splitlines(keepends=True) if not ln.startswith("a\t")))
    remake(fx, S.FLOW_TABLE)
    assert export(fx)["numbers"]["share_a"]["display"] == "MISSING"
    p = find(fx)
    (f,) = of(p, "c_red", "number-gone")
    assert f["what"] == "share_a" and f["now"] is None
    assert "number-changed" not in kinds(p, "c_red") and "number-gone" in kinds(p, shapes.LEAD_ID)
    # the Report notebook collected a missing number: it did not run clean, which no re-check clears either
    assert [(f["kind"], f["what"]) for f in p["report"]] == [("not-clean", SUMMARY_NB)]
    assert "number-gone" in shapes.NOT_CLEARABLE and "not-clean" in shapes.NOT_CLEARABLE
    with pytest.raises(UserFixableError):
        C.record_check(fx.root, "c_red", "note", "agent", "2026-11-20T10:00:00",
                       changes.state(fx.root, collected(fx), C.load(fx.claims), "c_red"),
                       p["claims"]["c_red"], key(fx, p, "c_red"), tool="cartoagent test")


def test_number_gone_is_found_for_a_claim_that_was_never_checked(fresh):
    table = fresh.root / S.FLOW_TABLE
    table.write_text("".join(ln for ln in table.read_text().splitlines(keepends=True) if not ln.startswith("a\t")))
    remake(fresh, S.FLOW_TABLE)
    export(fresh)
    assert kinds(find(fresh), "c_red") == ["never-checked", "number-gone"]


def test_same_text_from_another_table_is_a_finding(fx):
    numbers = S.SUMMARY_CELLS[S.CELL_NUMBERS].replace('nb.number("red_a", TILES', 'nb.number("red_a", SHARES')
    assert numbers != S.SUMMARY_CELLS[S.CELL_NUMBERS]
    rewrite(fx, {S.CELL_NUMBERS: numbers})
    export(fx)
    p = find(fx)
    (f,) = p["claims"]["c_red"]
    assert (f["kind"], f["what"]) == ("number-source-changed", "red_a")
    assert NB.TILE_TABLE in f["was"] and S.FLOW_TABLE in f["now"]
    assert kinds(p, "c_size") == [] and p["report"] == []
    recheck(fx, "c_red")
    assert nothing(find(fx))


def test_claim_that_quotes_something_else_is_a_finding(fx):
    def change(w):
        claim_of(w, "c_size")["statement"] += " Red sum {{num:red_a}}."
        red = claim_of(w, "c_red")
        red["evidence"] = [e for e in red["evidence"] if e.get("item") != "tile_a"]

    edit_claims(fx, change)
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"], f["was"], f["now"]) for f in p["claims"]["c_size"]] == \
        [("quotes-changed", "red_a", None, "quoted")]
    assert [(f["kind"], f["what"], f["was"], f["now"]) for f in p["claims"]["c_red"]] == \
        [("quotes-changed", "tile_a", "quoted", None)]
    recheck(fx, "c_size", "c_red")
    assert nothing(find(fx))


# ------------------------------------------------------------------------------------------------ kind 2: a figure

def test_every_drawing_option_is_named():
    assert set(changes.DRAWING_OPTIONS) == {
        "colors", "cmap", "background_color", "scale_bar_color", "opacity",
        "dpi", "cell_mm", "panel_mm", "print_width_mm", "facet_height",
        "font_size", "text_pt",
        "legend", "legend_ncol", "legend_title", "legend_merge",
        "title", "titles",
        "xlabel", "ylabel", "letters", "first_letter",
        "scale_bar", "scalebar", "no_scalebar_label",
        "svg", "format"}
    # `color` of `plot crosstab --style dot` is which quantity the dots show: data, not a drawing option
    crosstab = {"style": "dot", "size": "frac_of_a", "color": "log2oe", "cmap": "RdBu_r"}
    assert changes.data_options(crosstab) == {"style": "dot", "size": "frac_of_a", "color": "log2oe"}
    assert changes.data_options(dict(crosstab, color="frac_of_a")) != changes.data_options(crosstab)
    assert len(changes.DRAWING_OPTIONS) == len(set(changes.DRAWING_OPTIONS))
    for name in changes.DRAWING_OPTIONS:
        assert changes.data_options({name: 1, "min_share": 0.1}) == {"min_share": 0.1}
    assert changes.data_options({"font-size": 7, "DPI": 300, "roi": "a.geojson", "size": 24}) == \
        {"roi": "a.geojson", "size": 24}
    assert changes.data_options(None) == {}


def test_the_time_a_step_took_is_not_data():
    """Many commands write `elapsed_s` into the params of their Record. It differs at every run, so a figure made
    again by a plain run of its notebook must not count as made from different data."""
    assert changes.RUN_FACTS == ("elapsed_s",) and not set(changes.RUN_FACTS) & set(changes.DRAWING_OPTIONS)
    first = {"layers": ["a", "b"], "min_node": 0.02, "elapsed_s": 0.61}
    again = dict(first, elapsed_s=0.59)
    assert changes.data_options(first) == changes.data_options(again) == {"layers": ["a", "b"], "min_node": 0.02}
    assert changes.data_options(dict(first, min_node=0.05)) != changes.data_options(first)


def test_drawing_option_alone_is_not_a_finding_and_a_data_option_is(fx):
    before = changes.data_sha256(fx.root, [S.FLOW_JSON, S.FLOW_PNG])
    set_params(fx, S.FLOW_RECORD, {"dpi": 300, "title": "Red", "colors": "colors.tsv", "legend": False})
    export(fx)
    assert nothing(find(fx))
    assert changes.data_sha256(fx.root, [S.FLOW_JSON, S.FLOW_PNG]) == before
    set_params(fx, S.FLOW_RECORD, {"dpi": 300, "min_share": 0.1})
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_red"]] == [("figure-data-changed", "flow")]
    assert all(kinds(p, cid) == [] for cid in ("c_size", "c_names", shapes.LEAD_ID)) and p["report"] == []
    recheck(fx, "c_red")
    assert nothing(find(fx))


def set_record(fx, record, change):
    path = fx.root / record
    rec = json.loads(path.read_text())
    change(rec)
    path.write_text(json.dumps(rec, indent=2) + "\n")


def test_saved_script_run_with_another_option_or_edited_is_a_finding(fx):
    # the fixture's script writes params={}: what it was called with is only in the Record's command line
    rec = json.loads((fx.root / S.FLOW_RECORD).read_text())
    assert rec["params"] == {} and rec["script"]["path"] == S.FLOW_SCRIPT and "--out" in rec["argv"]
    before = changes.data_sha256(fx.root, [S.FLOW_JSON, S.FLOW_PNG])
    # another place to write to is not a change of the data
    set_record(fx, S.FLOW_RECORD, lambda r: r["argv"].__setitem__(r["argv"].index("--out") + 1, "results/flow2"))
    assert changes.data_sha256(fx.root, [S.FLOW_JSON, S.FLOW_PNG]) == before
    export(fx)
    assert nothing(find(fx))
    # the step ran again with an option the script does not put into params
    set_record(fx, S.FLOW_RECORD, lambda r: r["argv"].extend(["--boost", "3"]))
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_red"]] == [("figure-data-changed", "flow")]
    assert all(kinds(p, cid) == [] for cid in ("c_size", "c_names", shapes.LEAD_ID)) and p["report"] == []
    recheck(fx, "c_red")
    assert nothing(find(fx))
    # the script itself was edited and the step ran again: same inputs, same options
    script = fx.root / S.FLOW_SCRIPT
    script.write_text(script.read_text() + "\n# computes something else now\n")
    remake(fx, S.FLOW_SCRIPT)
    assert json.loads((fx.root / S.FLOW_RECORD).read_text())["script"]["sha256"] == tools.sha256_file(script)
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_red"]] == [("figure-data-changed", "flow")]
    assert "a saved script" in p["claims"]["c_red"][0]["message"]
    recheck(fx, "c_red")
    assert nothing(find(fx))


def test_image_made_again_from_the_same_data_is_not_a_finding(fx):
    was = shapes.last_check(C.load_checked(fx.root), "c_red")["figures"]["flow"]
    (fx.root / S.FLOW_PNG).write_bytes(S.png_bytes((40, 20), bytes([9, 9, 9]) * 800))
    remake(fx, S.FLOW_PNG)
    export(fx)
    assert nothing(find(fx))
    now = changes.state(fx.root, collected(fx), C.load(fx.claims), "c_red")["figures"]["flow"]
    assert now["data_sha256"] == was["data_sha256"] and now["image_sha256"] != was["image_sha256"]


def test_a_copy_without_its_working_files_marks_no_claim(fx, monkeypatch):
    """Review (must-fix): a Runbook copied without its cache folders (the pages call them working files, never
    tracked) became a Draft at the first export, "made again from other data", though nothing had changed: a
    Record under cache/ that is not there read as a change of the data."""
    assert changes._working("items/01-panel/cache/maps/a.factors.provenance.json")
    assert changes._working("common/01-tiles/cache/x.provenance.json")
    assert not changes._working("items/01-panel/results/panel.plot.provenance.json")
    assert not changes._working(S.FLOW_RECORD)
    # the fixture keeps the flow's Record beside its result; here it stands in for a working file
    monkeypatch.setattr(changes, "_working", lambda record: str(record) == S.FLOW_RECORD)
    args = lambda: (fx.root, collected(fx), C.load(fx.claims), C.load_checked(fx.root), status.judge(fx.root))  # noqa: E731
    assert changes.not_compared(*args()) == []
    kept = (fx.root / S.FLOW_RECORD).read_bytes()
    (fx.root / S.FLOW_RECORD).unlink()
    p = changes.pending(*args())
    assert not [f for fs in p["claims"].values() for f in fs if f["kind"] == "figure-data-changed"], p
    said = changes.not_compared(*args())
    assert len(said) == 1 and said[0].startswith(f"the figure flow ({S.FLOW_JSON}) could not be compared")
    assert "No Claim is marked for that." in said[0] and "cache folders" in said[0]
    # a re-check stored on such a copy is not a change either once the working files are there again
    stored = changes.state(fx.root, collected(fx), C.load(fx.claims), "c_red")["figures"]["flow"]["data_sha256"]
    (fx.root / S.FLOW_RECORD).write_bytes(kept)
    g = changes._Ground(fx.root, collected(fx), C.load(fx.claims))
    assert g.figure_without_working("flow") == (stored, []) and g.figure_state("flow")["data_sha256"] != stored
    # with the working files there, a change of the data is still found
    set_params(fx, S.FLOW_RECORD, {"min_share": 0.1})
    p = changes.pending(*args())
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_red"]] == [("figure-data-changed", "flow")]
    assert changes.not_compared(*args()) == []


def test_figure_and_table_made_again_from_other_data(fx):
    # the step that made the tiles and their table ran with another seed
    set_params(fx, S.TILES_RECORD, {"seed": 2, "dpi": 150})
    export(fx)
    p = find(fx)
    assert sorted((f["kind"], f["what"]) for f in p["claims"]["c_red"]) == \
        [("figure-data-changed", "tile_a"), ("figure-data-changed", "tiles")]     # an image, and a table cited
    assert kinds(p, "c_size") == [] and p["report"] == []
    recheck(fx, "c_red")
    # an input of the Display item was made again with other content
    (fx.root / NB.TILE_A).write_bytes(S.png_bytes((24, 24), bytes([1, 2, 3]) * 576))
    remake(fx, NB.TILE_A)
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_size"]] == [("figure-data-changed", "panel")]
    assert [(f["kind"], f["what"]) for f in p["claims"][shapes.LEAD_ID]] == [("figure-data-changed", "panel")]
    assert kinds(p, "c_red") == []


def test_figure_with_no_record_changes_with_its_notebook_code_or_inputs_only(fx):
    free_png = "common/04-free/results/free.png"
    unit = NB._unit(fx.root, "common/04-free")
    declare = ('from cartoagent.nb import notebook\n\n'
               'nb = notebook(needs=["../01-tiles/results/tiles.tsv"], makes=["results/free.png"])')

    def write_free(colour):
        nb = NB.write_nb(unit / "notebooks" / "04-free.ipynb",
                         [declare, f'from PIL import Image\nImage.new("RGB", (2, 2), "{colour}").save('
                                   '"results/free.png")'])
        NB.write_runfile(nb, [], clean=True, root=fx.root)

    write_free("red")
    (fx.root / free_png).write_bytes(S.png_bytes((2, 2), bytes([255, 0, 0]) * 4))
    cells = list(S.SUMMARY_CELLS)
    cells[1] = S._declaration(S.SUMMARY_NEEDS + ["../" + free_png])
    cells.insert(S.CELL_JUDGEMENT, f'nb.figure("free", "../{free_png}")')
    NB.write_nb(fx.notebook, cells)
    edit_claims(fx, lambda w: (claim_of(w, "c_size")["evidence"].append({"item": "free"}),
                               w["figures"].update(free={"title": "A free figure"})))
    export(fx)
    assert status.made_from(fx.root, free_png)["kind"] == "free-cell-code"
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_size"]] == [("quotes-changed", "free")]
    recheck(fx, "c_size")
    assert nothing(find(fx))
    export(fx)                                         # nothing changed: not a finding
    assert nothing(find(fx))
    write_free("blue")                                 # the code of its notebook changed
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_size"]] == [("figure-data-changed", "free")]
    assert kinds(p, "c_red") == []
    recheck(fx, "c_size")
    assert nothing(find(fx))
    table = fx.root / NB.TILE_TABLE                     # an input of its notebook was made again
    table.write_text(table.read_text() + "c\t24\t1\t0\n")
    remake(fx, NB.TILE_TABLE)
    export(fx)
    assert ("figure-data-changed", "free") in [(f["kind"], f["what"]) for f in find(fx)["claims"]["c_size"]]


# ------------------------------------------------------------------------------------------------ kind 3: a Judgement

def test_judgement_older_than_its_basis_is_cleared_by_a_recheck_and_found_again(fx):
    was = set_share(fx, "0.000000")
    set_share(fx, was[:-1] + ("1" if was[-1] != "1" else "2"))
    remake(fx, S.FLOW_TABLE)                           # the basis of the names table changes
    export(fx)
    p = find(fx)
    (f,) = p["claims"]["c_names"]
    assert (f["kind"], f["what"]) == ("judgement-older", S.NAMES) and S.FLOW_TABLE in f["now"]
    assert all(kinds(p, cid) == [] for cid in ("c_size", "c_red", shapes.LEAD_ID)) and p["report"] == []
    recheck(fx, "c_names", by="user")
    assert kinds(find(fx), "c_names") == ["judgement-older"]       # stored and shown; the Draft stays
    recheck(fx, "c_names")                             # a re-check is recorded: no finding
    assert nothing(find(fx))
    stored = shapes.last_check(C.load_checked(fx.root), "c_names")["judgements"]
    assert stored == [{"path": S.NAMES, "sha256": tools.sha256_file(fx.root / S.NAMES), "record": S.NAMES_RECORD,
                       "basis": [{"path": S.FLOW_TABLE, "sha256": tools.sha256_file(fx.root / S.FLOW_TABLE)}]}]
    set_share(fx, was[:-1] + ("3" if was[-1] != "3" else "4"))      # the basis changes again
    remake(fx, S.FLOW_TABLE)
    export(fx)
    p = find(fx)
    (again,) = p["claims"]["c_names"]
    assert again["kind"] == "judgement-older" and again["was"] != f["was"] and again["now"] != f["now"]


def test_names_table_that_was_changed_is_a_finding(fx):
    names = fx.root / S.NAMES
    names.write_text(names.read_text().replace("Tile B\tapproved", "Tile B, right\tapproved"))
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_names"]] == [("judgement-changed", S.NAMES)]
    assert all(kinds(p, cid) == [] for cid in ("c_size", "c_red", shapes.LEAD_ID)) and p["report"] == []
    recheck(fx, "c_names")
    assert nothing(find(fx))


def test_a_judgement_with_no_record_of_its_basis_is_named(fx):
    """Without the Record of the command that made a Judgement file, a change of its evidence cannot be found:
    `no_recorded_basis` names the file and the claims that rest on it, and the export says so."""
    from cartoagent.report import export as E
    c = export(fx)
    words = C.load(fx.claims)
    assert changes.no_recorded_basis(fx.root, c, words) == {}             # the fixture's names table has its Record
    (fx.root / S.NAMES_RECORD).unlink()
    c = export(fx)
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    set_share(fx, "0.123456")
    remake(fx, S.FLOW_TABLE)                           # what the names were made from changes: not found
    export(fx)
    assert "judgement-older" not in [f["kind"] for fs in find(fx)["claims"].values() for f in fs]
    spec = type("Spec", (), {"collected": collected(fx), "words": words})
    (line,) = E.no_basis_lines(fx.root, spec)
    assert line.startswith("1 saved file(s) that claim c_names rests on have no Record of what they were made from")
    assert S.NAMES in line and "is not found" in line and "annotate apply --names-out" in line


def test_taking_the_judgement_cell_out_does_not_clear_its_finding(fx):
    names = fx.root / S.NAMES
    names.write_text(names.read_text().replace("Tile B\tapproved", "Tile B, right\tapproved"))
    export(fx)
    assert [(f["kind"], f["what"]) for f in find(fx)["claims"]["c_names"]] == [("judgement-changed", S.NAMES)]
    rewrite(fx, {S.CELL_JUDGEMENT: None})              # the nb.judgement cell is deleted, no re-check
    export(fx)
    p = find(fx)
    (f,) = p["claims"]["c_names"]
    assert (f["kind"], f["what"], f["now"]) == ("judgement-changed", S.NAMES, None) and f["was"]
    assert "no longer rests on" in f["message"]
    recheck(fx, "c_names")
    assert nothing(find(fx))
    assert shapes.last_check(C.load_checked(fx.root), "c_names")["judgements"] == []


def test_judgement_that_no_claim_rests_on_goes_to_the_whole_report(fx):
    other, record = "names/other.tsv", "names/other.apply.provenance.json"
    (fx.root / other).write_text("row\tname\n1\tOne\n")
    (fx.root / record).write_text(json.dumps({
        "cartoagent_version": NB.__version__, "argv": ["cartoagent", "annotate", "apply", "--names-out", other],
        "cwd": ".", "time": NB.CLEAN_DATE,
        "inputs": {"evidence": NB.LOOSE_TABLE, "evidence_sha256": tools.sha256_file(fx.root / NB.LOOSE_TABLE)},
        "outputs": [other], "params": {}, "record_version": 2}, indent=2) + "\n")
    assert nothing(find(fx))
    loose = fx.root / NB.LOOSE_TABLE
    loose.write_text(loose.read_text() + "9\t9\n")
    remake(fx, NB.LOOSE_TABLE)
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["report"]] == [("judgement-older", other)]
    assert not any(p["claims"].values())


# ------------------------------------------------------------------------------------------------ kind 5: not clean

def test_file_changed_by_hand_is_not_clean_and_no_number_or_figure_finding(fx):
    table = fx.root / NB.TILE_TABLE
    lines = table.read_text().splitlines()
    cells = lines[1].split("\t")
    assert cells[0] == "a"
    cells[1], cells[2] = "99", str(int(cells[2]) + 1000)       # size_a and red_a as displayed both change
    lines[1] = "\t".join(cells)
    table.write_text("\n".join(lines) + "\n")
    c = export(fx)
    assert c["numbers"]["size_a"]["display"] == "99"
    p = find(fx)
    every = [f for fs in p["claims"].values() for f in fs] + p["report"]
    assert every and {f["kind"] for f in every} == {"not-clean"}
    assert [f["what"] for f in p["claims"]["c_size"]] == [NB.TILE_TABLE]
    assert "changed by hand" in p["claims"]["c_size"][0]["message"]
    whats = [f["what"] for f in p["claims"]["c_red"]]
    assert FLOW_NB in whats and NB.TILE_TABLE in whats          # the flow notebook reads the edited table
    assert SUMMARY_NB in [f["what"] for f in p["report"]]


def test_notebook_out_of_date_marks_the_claims_it_reaches(fx):
    cells = list(S.FLOW_CELLS)
    cells[S.FLOW_STEP] = cells[S.FLOW_STEP].replace('out="results/flow"', 'out="results/flow" ')
    NB.write_nb(fx.flow_nb, cells)                     # the step cell was edited and not run again
    p = find(fx)
    assert [(f["kind"], f["what"]) for f in p["claims"]["c_red"]] == [("not-clean", FLOW_NB)]
    assert [(f["kind"], f["what"]) for f in p["claims"][shapes.LEAD_ID]] == [("not-clean", FLOW_NB)]
    assert kinds(p, "c_size") == [] and kinds(p, "c_names") == []
    assert FLOW_NB not in [f["what"] for f in p["report"]]
    assert SUMMARY_NB in [f["what"] for f in p["report"]]       # it reads what the flow notebook makes


def test_display_item_that_is_not_verified(fx):
    path = fx.root / S.PANEL_ITEM
    item = json.loads(path.read_text())
    item["status"] = "unchecked"
    path.write_text(json.dumps(item, indent=2) + "\n")
    export(fx)
    p = find(fx)
    assert [(f["kind"], f["what"], f["now"]) for f in p["claims"]["c_size"]] == \
        [("not-clean", "items/01-panel", "unchecked")]
    assert kinds(p, shapes.LEAD_ID) == ["not-clean"] and kinds(p, "c_red") == [] and p["report"] == []


def test_a_file_below_a_changed_cell_is_never_said_to_come_from_an_edited_step():
    """The status gives `cause: "cell-above-changed"` for a file whose own cell nobody edited; the finding must
    not say that its step was edited."""
    nb = "common/01-tiles/notebooks/01-tiles.ipynb"
    rows = [{"path": "common/01-tiles/results/a.png", "detail": "step-edited", "made_by": nb,
             "cause": status.ABOVE_CHANGED, "cell": 9, "above": [7], "changed": [7]},
            {"path": "common/01-tiles/results/b.png", "detail": "step-edited", "made_by": nb}]
    _, not_good = changes._not_clean(None, {"results": rows})
    reason, maker, waits = not_good["common/01-tiles/results/a.png"]
    assert (reason, maker) == ("step-edited", nb) and "edited" not in waits["message"] + str(waits["now"])
    assert "has not been run since a cell above it changed" in waits["message"]
    assert f"run `cartoagent notebook run {nb}` to make it again, then export again" in waits["message"]
    _, _, edited = not_good["common/01-tiles/results/b.png"]
    assert "was made by a step that was edited since" in edited["message"]


def test_collected_file_of_a_run_by_hand_is_not_clean(fx):
    c = collected(fx)
    c["clean"] = False
    p = changes.pending(fx.root, c, C.load(fx.claims), C.load_checked(fx.root), status.judge(fx.root))
    assert [(f["kind"], f["what"]) for f in p["report"]] == [("not-clean", SUMMARY_NB)]
    assert not any(p["claims"].values())


# ------------------------------------------------------------------------------------------------ not substantial

def test_caption_rewording_and_order_are_not_findings(fx):
    def change(w):
        w["figures"]["panel"]["caption"] = "Both tiles, a on the left."
        w["figures"]["flow"]["title"] = "Red by tile"
        size = claim_of(w, "c_size")
        size["title"] = "Both tiles are of one size"
        size["interpretation"] = "A pixel of one tile can be set against the same pixel of the other."
        size["caveats"] = ["Two tiles only."]
        w["claims"].reverse()
        w["lead"] = "Of the red signal of the two tiles, tile a has {{num:share_a}}. See {{item:panel}}.\n"

    edit_claims(fx, change)
    stale = find(fx)                                   # the Report notebook reads claims.yaml: run it again
    assert [(f["kind"], f["what"]) for f in stale["report"]] == [("not-clean", SUMMARY_NB)]
    assert not any(stale["claims"].values())
    export(fx)
    assert nothing(find(fx))
    assert changes.state(fx.root, collected(fx), C.load(fx.claims), "c_size")["wording_sha256"] != \
        shapes.last_check(C.load_checked(fx.root), "c_size")["wording_sha256"]


def test_new_tool_version_and_exploration_notebook_are_not_findings(fx):
    path = runfile.path_of(fx.notebook)
    run = json.loads(path.read_text())
    run["clean"]["cartoagent"] = {"version": "0.0.0-older", "commit": None}
    path.write_text(json.dumps(run, indent=1) + "\n")
    NB.write_nb(fx.base.loose_nb, list(NB.LOOSE_CELLS) + ['nb.table("results/loose.tsv")\nprint("looked")'])
    judged = status.judge(fx.root)
    assert any(n.get("note") == "tool_changed" for n in judged["notes"])
    loose = next(r for r in judged["notebooks"] if r["notebook"] == fx.rel(fx.base.loose_nb))
    assert loose["exploration"] is True
    assert nothing(find(fx))


# ------------------------------------------------------------------------------------------------ the state

def test_state_is_what_a_recheck_stores(fx):
    words, c = C.load(fx.claims), collected(fx)
    red = changes.state(fx.root, c, words, "c_red")
    assert shapes.state_problems(red) == [] and set(red) == set(shapes.STATE_KEYS)
    assert red["status"] == "partial" and list(red["numbers"]) == ["share_a", "red_a", "red_b"]
    assert red["numbers"]["share_a"] == {"display": c["numbers"]["share_a"]["display"],
                                         "value": c["numbers"]["share_a"]["value"], "tsv": S.FLOW_TABLE,
                                         "row": {"tile": "a"}, "col": "share"}
    assert list(red["figures"]) == ["flow", "tile_a", "tiles"]
    assert red["figures"]["flow"] == {"path": S.FLOW_JSON,
                                      "data_sha256": changes.data_sha256(fx.root, [S.FLOW_JSON, S.FLOW_PNG]),
                                      "image_sha256": tools.sha256_file(fx.root / S.FLOW_PNG)}
    assert red["figures"]["tiles"]["image_sha256"] is None and red["judgements"] == []
    names = changes.state(fx.root, c, words, "c_names")
    assert [j["path"] for j in names["judgements"]] == [S.NAMES] and names["numbers"] == {}
    lead = changes.state(fx.root, c, words, shapes.LEAD_ID)
    assert lead["status"] is None and list(lead["numbers"]) == ["share_a"] and list(lead["figures"]) == ["panel"]
    assert lead["judgements"] == [] and shapes.state_problems(lead) == []
    with pytest.raises(KeyError):
        changes.state(fx.root, c, words, "c_nobody")


def test_a_record_written_elsewhere_in_the_runbook_counts(fx):
    """`annotate apply --names-out` is typed in the shell, in the folder above the Runbook, and writes its Record
    beside the annotations: the folder of the Names table holds none, and the paths of the Record start at the
    folder the command was typed in. The Names table still has a Record of what it was made from, so the
    export does not say it has none."""
    import json
    from cartoagent.report import export as E
    words = C.load(fx.claims)
    rec = json.loads((fx.root / S.NAMES_RECORD).read_text())
    (fx.root / S.NAMES_RECORD).unlink()
    c = export(fx)
    assert [j["record"] for j in c["judgements"] if j["path"] == S.NAMES] == [None]     # none beside the table
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    above = f"personal/{fx.root.name}/"
    rec.update(cwd=str(fx.root.parent.parent), outputs=[above + S.NAMES],
               inputs={"evidence": above + S.FLOW_TABLE, "evidence_sha256": rec["inputs"]["evidence_sha256"]})
    elsewhere = "common/annotate.annotations.provenance.json"
    (fx.root / elsewhere).write_text(json.dumps(rec))
    assert changes.records_elsewhere(fx.root) == {S.NAMES: elsewhere}
    assert changes.no_recorded_basis(fx.root, c, words) == {}
    spec = type("Spec", (), {"collected": c, "words": words})
    assert E.no_basis_lines(fx.root, spec) == []
    # a Record of a command that writes no Judgement, or one that stores no input with its hash, does not count
    (fx.root / elsewhere).write_text(json.dumps(dict(rec, argv=["cartoagent", "composition"])))
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    (fx.root / elsewhere).write_text(json.dumps(dict(rec, inputs={"evidence": above + S.FLOW_TABLE})))
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}


def test_the_note_about_a_file_with_no_record_can_be_followed(fx):
    """What remains of the note says that nothing has to be run again, and names commands that are typed in a
    terminal: it never sends the reader to a notebook, which refuses those commands."""
    from cartoagent.report import export as E
    words = C.load(fx.claims)
    (fx.root / S.NAMES_RECORD).unlink()
    spec = type("Spec", (), {"collected": export(fx), "words": words})
    (line,) = E.no_basis_lines(fx.root, spec)
    assert line.endswith(
        "A change of such a file itself is found and makes a Draft; a change of the evidence behind it is not "
        "found. Nothing has to be run again for this, and a file written by hand has no Record. A Names table or "
        "a verdicts table gets its Record from the command that writes it, typed in a terminal and not in a "
        "notebook cell (names: `cartoagent annotate apply --names-out`; verdicts: `cartoagent annotate verify "
        "--merge`); keep the Record that command writes beside its other results.")
    assert "run its notebook" not in line and "notebook run" not in line
    assert E.no_basis_short(line)[2] == f"Nothing to do now. The file: {S.NAMES}."
