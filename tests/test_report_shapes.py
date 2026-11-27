"""cartoagent.report.shapes: the shapes the Report route shares (claims.yaml, the collected file, the pending
file, claims.checked.json, a finding), their checkers, and the fixture and saved page the other tests of this
route stand on (tests/helpers/summary.py, tests/data/summary/old-route.report.html)."""

import copy
import json

import yaml

from cartoagent import report as R
from cartoagent.notebook import hashing, layout, status
from cartoagent.report import shapes
from helpers import notebooks as NB
from helpers import summary as S

A, B, C = "a" * 64, "b" * 64, "c" * 64

CLAIMS_EXAMPLE = """\
title: "Kidney: findings"
subtitle: "round two"
round: 2
date: 2026-11-20
lead: |
  The programs lead in the infiltrate ({{num:inf_t48}}).
context: {Dataset: "kidney", Layers: "t12-f48"}
claims:
  - id: c_inf
    title: "Programs resolve the infiltrate"
    status: supported   # supported | partial | not-supported | open
    statement: "Mean F1 {{num:inf_t48}}. {{item:inf_dot}}"
    evidence: [{item: inf_dot, note: "the dot plot"}, {number: inf_t48_prog}]
    interpretation: "It holds for three cell types."
    caveats: ["One Sample."]
    next: ["Repeat on a second Sample."]
  - id: c_names
    title: "Names"
    status: open
sections: [{title: "Method", text: "As before."}]
questions: [{text: "Approve the names?", claim: c_names}]
figures:                # words about figures, tables and flows, by the id the cell gives
  glom_dot: {title: "Glomeruli", caption: "Dot plot.", group: "Glomeruli"}
"""


def checked_example():
    return {"format": "cartoagent claim checks", "format_version": 1,
            "claims": {"c_inf": {"checks": [
                {"date": "2026-11-20T10:02:11", "by": "agent",
                 "note": "inf_t48 went from 0.412 to 0.398 after the regions were re-detected; status kept",
                 "status": "supported", "wording_sha256": A,
                 "numbers": {"inf_t48": {"display": "0.398", "value": 0.3981,
                                         "tsv": "common/04-scores/results/infiltrate.summary.tsv",
                                         "row": {"layer": "t12-f48"}, "col": "mean_f1_cell_types"}},
                 "figures": {"inf_dot": {"path": "common/07-flows-dotplots/results/infiltrate.dotplot.png",
                                         "data_sha256": B, "image_sha256": C}},
                 "judgements": [{"path": "names/kidney-sc.t12-f48.tsv", "sha256": A,
                                 "record": "names/kidney-sc.t12-f48.provenance.json",
                                 "basis": [{"path": "common/02-annotation-evidence/results/annotations.evidence.json",
                                            "sha256": B}]}],
                 "cleared": [{"kind": "number-changed", "what": "inf_t48", "was": "0.412", "now": "0.398"}],
                 "pending_key": "0123456789abcdef", "tool": "cartoagent 0.x (commit)"}]}},
            "removed": [{"id": "c_old", "date": "2026-11-20T10:05:00", "by": "agent", "note": "merged into c_inf"}]}


def finding(kind="number-changed", what="inf_t48", was="0.412", now="0.398"):
    return {"kind": kind, "what": what, "was": was, "now": now,
            "message": f"the number {what} was {was} when this finding was last checked and is {now} now"}


def collected_example():
    return {"format": shapes.COLLECTED_FORMAT, "format_version": 1, "notebook": "summary/notebooks/summary.ipynb",
            "code_sha256": A, "clean": True, "run_date": "2026-11-20T10:00:03", "claims_sha256": B,
            "numbers": {
                "size_a": {"id": "size_a", "label": "tile a, side in pixels", "note": None, "value": 24,
                           "display": "24", "error": None,
                           "source": {"tsv": NB.TILE_TABLE, "row_index": 0, "col": "size"},
                           "tsv": NB.TILE_TABLE, "row": {"tile": "a"}, "col": "size", "format": None, "unit": None},
                "gone": {"id": "gone", "label": "gone", "note": None, "value": None, "display": "MISSING",
                         "error": "row filter {'tile': 'z'} matches 0 rows of x.tsv (need exactly 1)",
                         "source": None, "tsv": NB.TILE_TABLE, "row": {"tile": "z"}, "col": "size",
                         "format": None, "unit": None}},
            "figures": [
                {"id": "panel", "kind": "image", "path": NB.PANEL_PNG, "image": None, "item": S.ITEM_NAME,
                 "copy": None, "record": S.PANEL_RECORD, "caption": "The two tiles side by side.",
                 "display_item": {"name": S.ITEM_NAME, "status": "verified"},
                 "notebook": "items/01-panel/notebooks/01-panel.ipynb"},
                {"id": "tile_a", "kind": "image", "path": NB.TILE_A, "copy": S.COPY},
                {"id": "flow", "kind": "sankey", "path": S.FLOW_JSON, "image": S.FLOW_PNG},
                {"id": "tiles", "kind": "table", "path": NB.TILE_TABLE, "columns": ["tile", "size"], "max_rows": 50}],
            "judgements": [{"path": S.NAMES, "sha256": C, "record": S.NAMES_RECORD, "claims": ["c_names"]}],
            "claims": ["c_size", "c_red", "c_names"], "lead": True, "warnings": [], "errors": []}


def named(problems, *words):
    """Whether one line of `problems` holds every one of `words`."""
    return any(all(w in line for w in words) for line in problems)


# ------------------------------------------------------------------------------------------------ claims.yaml

def test_claims_example_of_the_plan_passes():
    assert shapes.claims_problems(yaml.safe_load(CLAIMS_EXAMPLE)) == []
    assert shapes.claims_problems(S.claims_dict()) == []
    assert shapes.claims_problems({}) == []                       # a starter with nothing in it yet


def test_claims_problems_are_named():
    good = yaml.safe_load(CLAIMS_EXAMPLE)

    def problems(change):
        obj = copy.deepcopy(good)
        change(obj)
        return shapes.claims_problems(obj)

    assert named(problems(lambda o: o["claims"][0].update(status="proven")), "c_inf", "status 'proven'")
    assert named(problems(lambda o: o["claims"][0].pop("status")), "c_inf", "no status")
    assert named(problems(lambda o: o["claims"][0].pop("id")), "claims[0]", "no id")
    assert named(problems(lambda o: o["claims"][0].update(id="c inf")), "id 'c inf'")
    assert named(problems(lambda o: o["claims"][1].update(id="c_inf")), "c_inf", "used twice")
    assert named(problems(lambda o: o["claims"][0].update(id="lead")), "kept for the lead text")
    assert named(problems(lambda o: o["claims"][0].pop("title")), "c_inf", "no title")
    assert named(problems(lambda o: o["claims"][0].update(evidence=[{"path": "x.tsv"}])), "evidence[0]")
    assert named(problems(lambda o: o["claims"][0].update(evidence=[{"item": "x", "path": "x.tsv"}])),
                 "names a file")
    assert named(problems(lambda o: o["questions"][0].update(claim="c_none")), "'c_none' is not in claims")
    assert named(problems(lambda o: o["figures"]["glom_dot"].update(path="x.png")), "glom_dot", "'path'")
    assert named(problems(lambda o: o.update(numbers={})), "'numbers' belongs to report.yaml")
    assert named(problems(lambda o: o.update(summary="x")), "'summary'", "`lead:`")
    assert named(problems(lambda o: o.update(colour="x")), "unknown key 'colour'")
    assert named(problems(lambda o: o.update(round="two")), "round")
    assert shapes.claims_problems([]) == ["claims.yaml must be a mapping"]
    # today's accepted spellings of a status are not a problem of the file (claims.load brings them in line)
    assert problems(lambda o: o["claims"][0].update(status="Partly")) == []


# ------------------------------------------------------------------------------------------------ findings

def test_findings_and_the_pending_file():
    f = finding()
    assert shapes.finding_problems(f) == []
    for kind in shapes.KINDS:
        assert shapes.finding_problems(dict(f, kind=kind, was=None)) == []
    assert named(shapes.finding_problems(dict(f, kind="number-moved")), "unknown kind 'number-moved'")
    assert named(shapes.finding_problems({k: v for k, v in f.items() if k != "message"}), "no 'message'")
    assert named(shapes.finding_problems(dict(f, now=0.398)), "'now' must be text")
    assert set(shapes.NOT_CLEARABLE) <= set(shapes.KINDS)

    result = {"claims": {"c_inf": [f], "c_names": [], shapes.LEAD_ID: []},
              "report": [finding("claim-removed", "c_old", "supported", None)]}
    assert shapes.findings_problems(result) == []
    assert named(shapes.findings_problems({"claims": {"c_inf": [dict(f, kind="x")]}, "report": []}),
                 "claims.c_inf[0]", "unknown kind")
    assert named(shapes.findings_problems({"claims": {}}), "no 'report'")

    key = shapes.pending_key([f], A, B)
    pending = {"format": shapes.PENDING_FORMAT, "format_version": 1, "date": "2026-11-20T10:01:00",
               "claims_sha256": A, "collected_sha256": B,
               "claims": {"c_inf": {"findings": [f], "key": key},
                          "c_names": {"findings": [], "key": shapes.pending_key([], A, B)}},
               "report": []}
    assert shapes.pending_problems(pending) == []
    assert named(shapes.pending_problems(dict(pending, claims_sha256="abc")), "claims_sha256")
    assert named(shapes.pending_problems(dict(pending, claims={"c_inf": {"findings": [f]}})), "c_inf", "key")
    assert named(shapes.pending_problems(dict(pending, format="x")), "format")


def test_pending_key():
    f, g = finding(), finding("figure-data-changed", "inf_dot", None, None)
    key = shapes.pending_key([f, g], A, B)
    assert key == shapes.pending_key([g, dict(f, message="said another way")], A, B)     # order and wording
    assert key != shapes.pending_key([f], A, B)                     # another finding
    assert key != shapes.pending_key([dict(f, now="0.399"), g], A, B)
    assert key != shapes.pending_key([f, g], C, B)                  # claims.yaml edited after the export
    assert key != shapes.pending_key([f, g], A, C)                  # the notebook was run again
    assert shapes.cleared(f) == {"kind": "number-changed", "what": "inf_t48", "was": "0.412", "now": "0.398"}


# ------------------------------------------------------------------------------------------------ the record of checks

def test_checked_example_of_the_plan_passes():
    assert shapes.checked_problems(checked_example()) == []
    assert shapes.checked_problems(shapes.empty_checked()) == []
    entry = checked_example()["claims"]["c_inf"]["checks"][0]
    assert shapes.state_problems({k: entry[k] for k in shapes.STATE_KEYS}) == []
    # the lead entry has no status
    lead = checked_example()
    lead["claims"][shapes.LEAD_ID] = {"checks": [dict(entry, status=None)]}
    assert shapes.checked_problems(lead) == []


def test_checked_problems_are_named():
    def problems(change):
        obj = checked_example()
        change(obj["claims"]["c_inf"]["checks"][0], obj)
        return shapes.checked_problems(obj)

    assert named(problems(lambda e, o: e.update(by="reviewer")), "'by' is 'reviewer'")
    assert named(problems(lambda e, o: e.update(note="  ")), "a note is required")
    assert named(problems(lambda e, o: e.pop("note")), "no 'note'")
    assert named(problems(lambda e, o: e.update(status="proven")), "status 'proven'")
    assert named(problems(lambda e, o: e["numbers"]["inf_t48"].pop("display")), "inf_t48", "no 'display'")
    assert named(problems(lambda e, o: e["numbers"]["inf_t48"].update(tsv="/abs/x.tsv")), "relative to the Runbook")
    assert named(problems(lambda e, o: e["figures"]["inf_dot"].update(data_sha256="x")), "data_sha256")
    assert named(problems(lambda e, o: e["judgements"][0].pop("basis")), "no 'basis'")
    assert named(problems(lambda e, o: e["judgements"][0]["basis"].append({"path": "x"})), "basis[1]")
    assert named(problems(lambda e, o: e["cleared"].append({"kind": "nope", "what": "x", "was": None, "now": None})),
                 "cleared[1]", "unknown kind")
    assert named(problems(lambda e, o: o["removed"][0].pop("note")), "removed[0]", "no 'note'")
    assert named(problems(lambda e, o: o.update(format="x")), "format")


def test_a_users_recheck_is_shown_but_does_not_clear():
    checked = checked_example()
    entries = checked["claims"]["c_inf"]["checks"]
    entries.append(dict(entries[0], date="2026-11-21T09:00:00", by="user", note="read it again; still right"))
    assert shapes.checked_problems(checked) == []
    assert shapes.CLEARS_DRAFT == ("agent",) and set(shapes.BY) == {"agent", "user"}
    assert shapes.last_check(checked, "c_inf")["by"] == "agent"                    # findings: against this one
    assert shapes.last_check(checked, "c_inf", clearing=False)["by"] == "user"     # the page: shows this one
    assert shapes.last_check(checked, "c_none") is None
    assert shapes.last_check(shapes.empty_checked(), "c_inf") is None
    only_user = {"claims": {"c_inf": {"checks": [entries[-1]]}}}
    assert shapes.last_check(only_user, "c_inf") is None
    assert shapes.last_check(only_user, "c_inf", clearing=False)["by"] == "user"


def test_wording_hash_leaves_the_status_out():
    c = S.claims_dict()["claims"][0]
    h = shapes.wording_sha256(c)
    assert h == shapes.wording_sha256(dict(c, status="open"))
    assert h != shapes.wording_sha256(dict(c, statement=c["statement"] + " More."))
    assert h == shapes.wording_sha256(dict(c, interpretation=c["interpretation"], next=[]))


# ------------------------------------------------------------------------------------------------ the collected file

def test_collected_example_passes():
    assert shapes.collected_problems(collected_example()) == []


def test_collected_problems_are_named():
    def problems(change):
        obj = collected_example()
        change(obj)
        return shapes.collected_problems(obj)

    assert named(problems(lambda o: o.pop("code_sha256")), "no 'code_sha256'")
    # whether a Clean run wrote the file is stored: a file of cells run by hand may hold only a part
    assert named(problems(lambda o: o.pop("clean")), "no 'clean'")
    assert named(problems(lambda o: o.update(clean="yes")), "clean", "true or false")
    assert problems(lambda o: o.update(clean=False)) == []
    # the cells do not say what made a file (the export asks status.made_from)
    assert named(problems(lambda o: o["figures"][0].update(free_code=True)), "panel", "unknown key 'free_code'")
    assert named(problems(lambda o: o["numbers"]["size_a"].update(tsv="/tmp/x.tsv")), "size_a", "relative")
    assert named(problems(lambda o: o["numbers"]["size_a"].update(source=None)), "size_a", "source")
    assert named(problems(lambda o: o["numbers"]["gone"].update(display="0")), "gone", "MISSING")
    assert named(problems(lambda o: o["numbers"]["size_a"].update(id="other")), "size_a", "'other'")
    assert named(problems(lambda o: o["figures"][0].pop("id")), "figures[0]", "no id")
    assert named(problems(lambda o: o["figures"][1].update(kind="text")), "tile_a", "kind 'text'")
    assert named(problems(lambda o: o["figures"][1].update(copy="../x.webp")), "tile_a", "file name")
    assert named(problems(lambda o: o["figures"].append(dict(o["figures"][1]))), "tile_a", "used twice")
    assert named(problems(lambda o: o["figures"][0].update(display_item="verified")), "panel", "display_item")
    assert named(problems(lambda o: o["judgements"][0].update(claims="c_names")), "judgements[0].claims")
    assert named(problems(lambda o: o.update(lead="yes")), "lead")
    assert named(problems(lambda o: o.update(extra=1)), "unknown key 'extra'")


# ------------------------------------------------------------------------------------------------ the fixture

def test_fixture_summary(tmp_path):
    fx = S.fixture_summary(tmp_path)
    f = shapes.files(fx.root)
    assert shapes.route(fx.root) == "report"
    assert f["claims"] == fx.claims and f["notebook"] == fx.notebook
    assert f["html"] == fx.summary / "results" / "report.html"
    assert f["draft"].name == "report.draft.html" and f["collected"].parent == layout.cache_dir(fx.summary, make=False)
    words = yaml.safe_load(fx.claims.read_text())
    assert shapes.claims_problems(words) == []
    # the cells of the Report notebook: a declaration, constants, and one or more calls of the cell forms each
    source = "\n".join(c for c in S.SUMMARY_CELLS if isinstance(c, str))
    for call in ("nb.number(", "nb.figure(", "nb.sankey(", "nb.data_table(", "nb.judgement(", "nb.claim(",
                 "nb.lead()", "item=", "copy="):
        assert call in source, call
    assert len(hashing.cells(fx.notebook)) == len(S.SUMMARY_CELLS)
    # every id the words use is defined by a cell, and every `figures:` entry has its cell
    claims = S.claims_load(fx.claims)
    assert [c["id"] for c in claims["claims"]] == ["c_size", "c_red", "c_names"]
    for cid in [c["id"] for c in claims["claims"]] + [shapes.LEAD_ID]:
        q = S.claims_quoted(claims, cid)
        assert set(q["numbers"]) <= set(S.NUMBERS), cid
        assert set(q["figures"]) <= set(S.FIGURE_WORDS), cid
    assert S.claims_quoted(claims, "c_red") == {"numbers": ["share_a", "red_a", "red_b"],
                                               "figures": ["flow", "tile_a", "tiles"], "claims": []}
    assert S.claims_quoted(claims, "c_names")["claims"] == ["c_size"]
    assert S.claims_quoted(claims, shapes.LEAD_ID) == {"numbers": ["share_a"], "figures": ["panel"], "claims": []}
    for fid in S.FIGURE_WORDS:
        assert f'"{fid}"' in source, fid
    # every file the cells read is on the needs list and on disk
    for need in S.SUMMARY_NEEDS:
        assert (fx.summary / need).resolve().is_file(), need
    # everything but the Report notebook (never run) is up to date, and the Judgement is not older than its basis
    judged = status.judge(fx.root)
    states = {n["notebook"]: n["categories"] for n in judged["notebooks"]}
    assert states.pop("summary/notebooks/summary.ipynb") != ["up-to-date"]
    assert set(map(tuple, states.values())) == {("up-to-date",)} and len(states) == 4
    assert status.judgements_older(fx.root) == []
    (fx.root / S.FLOW_TABLE).write_text((fx.root / S.FLOW_TABLE).read_text() + "c\t1\t0.000001\n")
    older = status.judgements_older(fx.root)
    assert [(o["path"], o["record"]) for o in older] == [(S.NAMES, S.NAMES_RECORD)]


def test_fixture_pngs_do_not_depend_on_the_encoder(tmp_path):
    from PIL import Image
    rgb = bytes(range(256)) * 3 + bytes(96)                          # 16 x 18 pixels
    data = S.png_bytes((16, 18), rgb)
    (tmp_path / "x.png").write_bytes(data)
    with Image.open(tmp_path / "x.png") as im:
        assert im.size == (16, 18) and im.mode == "RGB" and im.tobytes() == rgb
    fx = S.fixture_summary(tmp_path / "rb")
    for rel in S.PNGS:
        with Image.open(fx.root / rel) as im:
            assert (fx.root / rel).read_bytes() == S.png_bytes(im.size, im.tobytes()), rel
    # the hashes stored in the run files and Records are those of the files as written
    for nb in fx.notebooks[:4]:
        run = NB.read_runfile(nb)
        for step in run["steps"]:
            for e in step["reads"] + step["needs"] + step["writes"]:
                assert e["sha256"] == S.sha256(fx.root / e["path"]), (nb.name, e["path"])
    item = json.loads((fx.root / S.PANEL_ITEM).read_text())
    assert item["image"]["sha256"] == S.sha256(fx.root / NB.PANEL_PNG)


# ------------------------------------------------------------------------------------------------ the saved page

def test_old_route_build_gives_the_saved_page(tmp_path):
    saved = S.SAVED_PAGE.read_bytes()
    fx = S.fixture_spec(tmp_path / "one")
    assert shapes.route(fx.root) == "spec"
    res = S.build_old_route(fx)
    assert res["out"] == fx.summary / "report.html" and res["errors"] == []
    assert res["out"].read_bytes() == saved
    # a second build into the same folder (now with a round snapshot beside it) and one somewhere else
    assert S.build_old_route(fx)["out"].read_bytes() == saved
    other = S.fixture_spec(tmp_path / "two" / "deeper")
    assert S.build_old_route(other)["out"].read_bytes() == saved
    assert str(tmp_path).encode() not in saved and b"/Users/" not in saved
    for text in (b"Built " + S.BUILT.encode(), b"display item 01-panel: verified", b'id="claim-c_red"',
                 b'id="item-flow"', b"is not a display item"):
        assert text in saved, text


def test_old_route_and_the_new_words_say_the_same(tmp_path):
    """fixture_spec and fixture_summary hold the same findings, and the stand-in check functions give the
    warnings `report check` gives today."""
    fx = S.fixture_spec(tmp_path)
    spec, numbers, pr = R.check(fx.spec)
    assert pr.errors == []
    words = S.claims_dict()
    assert spec.summary == words["lead"] and spec.context == words["context"]
    assert [(c["id"], c["status"], c.get("statement")) for c in spec.claims] == \
        [(c["id"], c["status"], c.get("statement")) for c in words["claims"]]
    assert {it["id"]: it.get("caption") for it in spec.items} == \
        {k: v.get("caption") for k, v in words["figures"].items()}
    assert list(numbers) == list(S.NUMBERS)
    assert numbers["size_a"]["display"] == "24" and numbers["share_a"]["display"].startswith("0.")
    assert len(numbers["share_a"]["display"]) == 5
    for nid, (tsv, row, col, fmt, label) in S.NUMBERS.items():
        assert f'nb.number("{nid}"' in "\n".join(c for c in S.SUMMARY_CELLS if isinstance(c, str))
        assert numbers[nid]["source"]["tsv"] == tsv and numbers[nid]["label"] == label
    warnings = []
    for it in spec.items:
        img = it.get("path") if it["kind"] == "image" else it.get("png")
        if img:
            warnings += S.check_display_item(fx.root, it["id"], fx.root / img)
        if it["kind"] == "image":
            warnings += S.check_draft_names(it["id"], it.get("title"), it.get("caption"), [])
    warnings += S.check_typed_percentages("summary", spec.summary)
    assert warnings == pr.warnings and len(warnings) == 2
    assert S.check_typed_percentages("claim c1.statement", "up by 12 % and `5%`, {{num:x}}") == [
        "claim c1.statement: typed percentage(s) 12%; if a result, cite it as {{num:<id>}} from a TSV row"]


def test_signatures_are_written_down():
    doc = shapes.__doc__
    for name in ("pending(root, collected, claims, checks, status)", "to_spec(root)", "run(root, out=None",
                 "run(spec_path, root, figures=None, dry_run=False)", "load(path, problems=None)",
                 "record_check(root, claim, note, by, now, state, cleared, key)", "quoted(claims, claim_id)",
                 "check_typed_percentages(where, text)", "check_draft_names(item_id, title, caption, records)",
                 "check_display_item(base, item_id, image, shown=None, items=None)"):
        assert name in doc, name
    for kind in ("number-changed", "number-gone", "number-source-changed", "quotes-changed",
                 "figure-data-changed", "judgement-older", "judgement-changed", "status-by-hand",
                 "never-checked", "claim-removed", "not-clean"):
        assert kind in shapes.KINDS
    assert len(shapes.KINDS) == 11
    assert (shapes.CLAIMS_FILE, shapes.CHECKED_FILE) == ("claims.yaml", "claims.checked.json")
    assert shapes.DRAFT_HTML.endswith("report.draft.html")
