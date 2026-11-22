"""`cartoagent.report.export.run` and `cartoagent.report.collect.to_spec` on the fixture of
tests/helpers/summary.py: from a Clean run of the Report notebook to the Report, or to a Draft report.

The Report notebook runs in a real session, with the real cell helper, the real cartoagent.report.claims and
the real check functions of cartoagent.report.spec: nothing of those is replaced. The one thing replaced is
`cartoagent.report.changes.pending`, which is built beside this code and has its own tests: here a stand-in
with the signature fixed in cartoagent.report.shapes gives the findings a test asks for. No network.
"""

import json
import re
import sys
import types

import pytest
import yaml

import cartoagent.report as R
from cartoagent import errors
from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent.notebook import status
from cartoagent.report import claims as C
from cartoagent.report import shapes, spec
from helpers import summary as S

REPORT_NB = "summary/notebooks/summary.ipynb"
NEWER = "Newer results exist and have not been re-checked."
BANNER = "Results changed after these Claims were last checked."
F_NUMBER = {"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.398",
            "message": "the number share_a was 0.412 when this finding was last checked and is 0.398 now"}
F_REPORT = {"kind": "judgement-changed", "what": S.NAMES, "was": None, "now": None,
            "message": "the names table was changed after the findings were last checked"}


def quiet(line):
    pass


@pytest.fixture
def stub(monkeypatch):
    """`changes.pending` replaced: it gives the findings in `stub.claims` (id: [finding]) and `stub.report`,
    and keeps what it was called with in `stub.calls`."""
    box = types.SimpleNamespace(claims={}, report=[], calls=[])

    def pending(root, collected, claims, checks, status):
        box.calls.append({"root": root, "collected": collected, "claims": claims, "checks": checks,
                          "status": status})
        out = {"claims": {c["id"]: [] for c in claims["claims"]}, "report": list(box.report)}
        out["claims"][shapes.LEAD_ID] = []
        for cid, fs in box.claims.items():
            out["claims"][cid] = list(fs)
        return out

    fake = types.ModuleType("cartoagent.report.changes")
    fake.pending = pending
    monkeypatch.setitem(sys.modules, "cartoagent.report.changes", fake)
    monkeypatch.setattr(R, "changes", fake, raising=False)
    return box


@pytest.fixture
def fx(tmp_path, monkeypatch, stub):
    """The Runbook on the Report route, its Report notebook not yet run."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return S.fixture_summary(tmp_path)


def export(fx, **options):
    from cartoagent.report import export as E
    return E.run(fx.root, progress=quiet, **options)


def files(fx):
    return shapes.files(fx.root)


def local_links(page):
    """Every href and src of the page that is a file path (not an anchor, a web address or embedded data)."""
    found = re.findall(r'(?:href|src)="([^"]*)"', page)
    return sorted({u for u in found if u and not re.match(r"^(#|https?://|data:|mailto:)", u)})


def links_stay_inside(fx, page_path):
    """The rule of test_report_links_only_inside_html_folder as the renderer keeps it on this route: a local
    link stays in the page's own folder, or goes to a result of a notebook of the same Runbook (the Runbook
    folder is shared as a whole). Notebooks, the README, claims.yaml and the Records are plain text."""
    page = page_path.read_text(encoding="utf-8")
    links = local_links(page)
    assert links, "the page of the fixture links to the originals of its figures"
    for u in links:
        assert not u.startswith("/"), u
        target = (page_path.parent / u).resolve()
        parts = target.relative_to(fx.root).parts
        inside = target.is_relative_to(page_path.parent.resolve())
        assert inside or (parts[0] in ("common", "items") and parts[2] == "results"), u
        assert not u.endswith((".ipynb", ".md", ".yaml", ".provenance.json")), u
    assert str(fx.root) not in page and str(fx.root.parent) not in page
    return page


def section(page, sid):
    m = re.search(rf'<section id="{sid}">.*?</section>', page, re.S)
    assert m, sid
    return m.group(0)


def report_row(fx):
    judged = status.judge(fx.root)
    assert NBK.status_problems(judged) == []
    return judged, next(r for r in judged["notebooks"] if r["notebook"] == REPORT_NB)


# ------------------------------------------------------------------------------------------------ no session

def test_a_runbook_on_another_route_is_refused(tmp_path, stub):
    from cartoagent.report import export as E
    old = S.fixture_spec(tmp_path / "old")
    with pytest.raises(errors.UserFixableError, match="report build.*report convert"):
        E.run(old.root)
    assert not shapes.files(old.root)["collected"].exists()
    (old.spec).unlink()
    with pytest.raises(errors.UserFixableError, match="notebook new --report"):
        E.run(old.root)
    new = S.fixture_summary(tmp_path / "new")
    assert E.check_route(new.root) == []
    (new.summary / shapes.OLD_SPEC_FILE).write_text("title: old\n")
    assert E.check_route(new.root) == [E.OLD_SPEC_LINE]           # both files: the Report route, with one line
    new.notebook.unlink()
    with pytest.raises(errors.UserFixableError, match="no Report notebook"):
        E.run(new.root)
    assert stub.calls == []


def test_to_spec_needs_the_collected_file(tmp_path):
    from cartoagent.report import collect
    fx = S.fixture_summary(tmp_path)
    with pytest.raises(errors.UserFixableError, match="report export"):
        collect.to_spec(fx.root)
    shapes.files(fx.root)["collected"].write_text("{}")
    with pytest.raises(errors.UserFixableError, match="does not have its shape"):
        collect.to_spec(fx.root)


def test_the_lines_of_a_draft_name_each_finding_and_what_to_run():
    from cartoagent.report import export as E
    gone = {"kind": "number-gone", "what": "red_b", "was": "7", "now": None, "message": "red_b has no row"}
    stale = {"kind": "not-clean", "what": "common/03-flow/notebooks/03-flow.ipynb", "was": None, "now": None,
             "message": "03-flow is out of date"}
    result = {"is_draft": True, "draft": "summary/results/report.draft.html", "html": None, "n_marked": 2,
              "n_claims": 3, "messages": [], "size_mb": 0.1,
              "pending": {"claims": {"c_size": [], "c_red": [F_NUMBER], "c_names": [gone]}, "report": [stale]}}
    # the short form (the message of a Draft under --strict)
    out = E.brief_lines(result)
    assert out[0] == "DRAFT report: summary/results/report.draft.html  (2 of 3 claims marked)"
    assert "c_red  number-changed  share_a  0.412 -> 0.398" in out
    assert "c_names  number-gone  red_b  7 -> (none)" in out
    assert "(whole Report)  not-clean  common/03-flow/notebooks/03-flow.ipynb" in out
    nxt = out[out.index("Next:") + 1:]
    assert nxt[0].strip().startswith("cartoagent notebook run --out-of-date --all ")
    assert any("red_b" in line for line in nxt)
    # what the command prints: the findings, an empty line, then the page and what to do next as the last lines
    said = E.lines(dict(result, runbook_arg="toy"))
    for line in ("c_red  number-changed  share_a  0.412 -> 0.398", "c_names  number-gone  red_b  7 -> (none)",
                 "(whole Report)  not-clean  common/03-flow/notebooks/03-flow.ipynb"):
        assert line in said and said.index(line) < said.index("")
    # with the titles of the pages (what `run` gives): one sentence for each finding under its Claim, and no
    # id, kind word or hash for the reader to decode
    names = {"claims": {"c_red": 'Claim 2 "Red is rare"', "c_names": 'Claim 3 "The names"'},
             "figures": {"tile_a": "Tile a, all classes"}, "numbers": {"share_a": "share of red in tile a"}}
    finding = dict(F_NUMBER, message="the number share_a was 0.412 when claim c_red was last checked and is "
                                     "0.398 now")
    figure = {"kind": "figure-data-changed", "what": "tile_a", "was": "2ee136e9984c", "now": "30dcef0767bc",
              "message": "the figure tile_a (common/01-tiles/results/tiles.a.png) was made again from other data "
                         "since claim c_red was last checked: an input file changed"}
    verify = {"kind": "not-clean", "what": "items/01-panel", "was": None, "now": "unchecked",
              "message": "the Display item 01-panel is not verified (unchecked); run `cartoagent figures verify "
                         "01-panel`, then export again"}
    plain = E.changed_lines({"claims": {"c_size": [], "c_red": [finding, figure], "lead": [verify]},
                             "report": [stale]}, names, "toy")
    assert plain == [
        'Claim 2 "Red is rare":',
        '  - The number "share of red in tile a" was 0.412 when Claim 2 "Red is rare" was last checked and is '
        "0.398 now.",
        '  - The figure "Tile a, all classes" (common/01-tiles/results/tiles.a.png) was made again from other data '
        'since Claim 2 "Red is rare" was last checked: an input file changed.',
        "The Summary text:",
        "  - The Display item 01-panel is not verified (unchecked); run `cartoagent figures verify 01-panel "
        "--runbook toy`, then export again.",
        "The whole Report:", "  - 03-flow is out of date."]
    assert not [ln for ln in plain if "figure-data-changed" in ln or "2ee136e9984c" in ln or "c_red" in ln]
    shown = E.lines(dict(result, runbook_arg="toy", what_changed=plain))
    assert shown[0] == "What changed since each Claim was last read:" and shown[1:len(plain) + 1] == plain
    assert "c_red  number-changed  share_a  0.412 -> 0.398" not in shown
    # an id that is the start of another id is not taken for it
    assert E.in_plain_words("claim c_red2 and claim c_red", names) == 'claim c_red2 and Claim 2 "Red is rare"'
    last = said[said.index("") + 1:]
    assert last == E.result_lines(dict(result, runbook_arg="toy"))
    assert last[0] == "DRAFT report written: summary/results/report.draft.html (there is no Report yet)"
    assert last[1].strip().startswith("2 of 3 Claims marked") and last[2] == "What to do next:"
    steps = [line.strip() for line in last[3:]]
    assert steps.index("cartoagent notebook run --out-of-date --all --runbook toy") \
        < steps.index("cartoagent report export --runbook toy")
    assert any("red_b" in line for line in steps)
    assert f'"{E.ASK_AGENT}"' in steps
    assert ('cartoagent report recheck --claim c_red --by user --note "what I changed; the conclusion is unchanged" '
            "--runbook toy") in steps and E.USER_READING in steps
    assert not [line for line in said if "report recheck" in line and "--by user" not in line]
    kept = E.result_lines(dict(result, html="summary/results/report.html"))
    assert kept[0] == ("DRAFT report written: summary/results/report.draft.html (the last Report is kept at "
                       "summary/results/report.html)")
    # with the Runbook's name every command can be run as printed
    named = E.next_commands(result["pending"], "toy")
    assert named[0].startswith("cartoagent notebook run --out-of-date --all --runbook toy ")
    assert named[0].endswith("(then `cartoagent report export --runbook toy` again)")
    assert named[-1].startswith('cartoagent report recheck --runbook toy --claim c_red --note "..."')
    # c_names holds a finding no re-check can clear, so only c_red is offered for a re-check
    assert [line.strip() for line in nxt if "recheck" in line] == [
        'cartoagent report recheck --claim c_red --note "..."    (after reading each claim again)']
    done = {"is_draft": False, "html": "summary/results/report.html", "size_mb": 0.1, "round": 2,
            "previous_round": None, "n_claims": 3, "n_items": 4, "n_images": 2,
            "pending": {"claims": {}, "report": []}}
    assert E.brief_lines(done) == ["Report: summary/results/report.html"]
    said = E.lines(done)
    assert said[:2] == ["", "Report written: summary/results/report.html"] and said[-1].startswith("Next: open it")
    # the round: nothing in brackets unless a previous round is kept
    assert said[2].strip() == "round 2; 3 Claims, 4 figures and tables; 0.1 MB"
    assert "index.html" in said[-1] and "Front page" in said[-1]
    # with the kinds known, the words of the Front page (no "items", which the pages use for Display items)
    counted = E.result_lines(dict(done, n_kinds={"figures": 3, "tables": 1}))
    assert counted[1].strip() == "round 2; 3 Claims, 3 figures, 1 table; 0.1 MB"
    assert E.round_text(dict(done, previous_round=1, history_dir="summary/history", diff_changes=1)) == \
        "round 2 (previous round kept at summary/history/round-001.json; 1 change since)"


def test_the_warnings_are_counted_by_kind_with_a_few_examples():
    from cartoagent.report import export as E
    assert E.warning_summary([]) == []
    same = [f"item fig_{i}: results/p{i}.png is not a display item of this Runbook" for i in range(16)]
    other = ["report.draft.html is 31.2 MB (> 25 MB): too big to e-mail", "claim c_a: the caption cites no number"]
    out = E.warning_summary(same + other, full_list="summary/cache/report.warnings.txt")
    # counted and worded as the Report page does at its top (one count, one sentence for each kind)
    assert out[0] == "18 check warnings of 3 kinds (none of them stopped the page; the page lists them at its top):"
    assert out[1].startswith("  - 16 figures are not Display items. Each is made again by its notebook, but it is "
                             "not compared pixel by pixel with a kept image. To make the first one a Display item: ")
    assert out[1].endswith("To make the first one a Display item: cartoagent figures add results/p0.png")
    assert "<its source image>" not in "\n".join(out) and "without an agent" not in "\n".join(out)
    assert out[2:6] == ["      figure fig_0 (results/p0.png)", "      figure fig_1 (results/p1.png)",
                        "      figure fig_2 (results/p2.png)", "      ... and 13 more"]
    assert out[6:8] == [f"  - {w}" for w in other]
    # a figure by the title the pages give it; a warning the page shows as a note is printed whole, as a note
    note = "12 saved files that claim c_names rests on have no Record of what they were made from " + "x" * 300
    named = E.warning_summary(same + [note], check=same, names={"figures": {"fig_0": "The overview"}},
                              runbook="toy", full_list="summary/cache/report.warnings.txt (in the Runbook folder)")
    assert named[0] == "16 check warnings (none of them stopped the page; the page lists them at its top):"
    assert named[1].endswith("cartoagent figures add results/p0.png --runbook toy")
    assert named[2] == '      "The overview" (results/p0.png)'
    assert named[-3:] == ["1 note:", f"  - {note}",
                          "Every warning in full: summary/cache/report.warnings.txt (in the Runbook folder)"]
    assert not [ln for ln in named + out if " -v" in ln]              # -v is the debug level: never advised
    assert out[-1] == "Every warning in full: summary/cache/report.warnings.txt" and len(out) == 9
    # the same thing said of several figures is one kind, also behind "note for the author:"
    notes = [f'note for the author: item f{i}: its caption begins "As {w}", which points to another figure'
             for i, w in enumerate(("above", "the", "the"))]
    said = E.warning_summary(notes)
    assert said[0] == "3 check warnings (none of them stopped the page; the page lists them at its top):"
    assert said[1].startswith("  - 3 captions begin with words that point to another figure.")
    assert said[2] == '      figure f0: begins "As above"'
    # the note about saved files with no Record (one sentence of about 700 characters where it is stored) is
    # three short lines in the terminal: what, why it matters, nothing to do now
    stored = ("12 saved file(s) that claim c_names and the Summary text rest on have no Record of what they were "
              "made from (common/02-evidence/results/a.diff.tsv, common/02-evidence/results/b.tsv, "
              "common/02-evidence/results/c.tsv, common/02-evidence/results/d.tsv and 8 more). A change of such "
              "a file itself is found and makes a Draft; a change of the evidence behind it is not found. For "
              "that, the command that made the file must have written its Record (for names: `cartoagent "
              "annotate apply --names-out`).")
    short = E.warning_summary([stored], check=[], names={"claims": {"c_names": 'Claim 4 "a long title"'}})
    assert short == [
        "1 note:",
        "  - 12 saved files behind Claim 4 and the Summary text have no Record of what they were made from.",
        "    Why it matters: a change of such a file is found and makes a Draft; a change of the evidence behind "
        "it is not found.",
        "    Nothing to do now. The files: common/02-evidence/results/a.diff.tsv and 11 more."]
    assert max(len(line) for line in short) < 130
    one = E.no_basis_short("1 saved file(s) that claim c_a rests on have no Record of what they were made from "
                           "(names/a.tsv). A change of such a file itself is found")
    assert one[0] == "1 saved file behind claim c_a has no Record of what it was made from." and \
        one[2] == "Nothing to do now. The file: names/a.tsv."
    assert E.no_basis_short("a file " + "x" * 40) is None
    # a warning of its own is printed whole: a sentence cut in the middle tells the reader nothing to do
    long = "a file " + "x" * 400
    assert f"  - {long}" in E.warning_summary([long])


# ------------------------------------------------------------------------------------------------ the Report

def test_nothing_pending_writes_the_report_a_snapshot_and_a_record(fx, stub):
    from cartoagent.report import export as E
    f = files(fx)
    # a collected file left by an older run: never read
    f["collected"].write_text(json.dumps({"format": shapes.COLLECTED_FORMAT, "numbers": {"ghost_number": {}}}))
    res = export(fx)

    # the real helper, claims and check functions were used: nothing of them is replaced
    assert sys.modules["cartoagent.report.claims"] is C and C.__file__.endswith("claims.py")
    assert nbmod.Notebook.claim.__module__ == "cartoagent.nb"
    for name in ("check_typed_percentages", "check_draft_names", "check_display_item"):
        assert getattr(spec, name).__module__ == "cartoagent.report.spec"
    call = stub.calls[-1]
    assert len(stub.calls) == 1 and call["claims"] == C.load(fx.claims)
    assert shapes.collected_problems(call["collected"]) == [] and call["collected"]["clean"] is True
    assert "ghost_number" not in call["collected"]["numbers"] and list(call["collected"]["numbers"]) == list(S.NUMBERS)
    assert call["checks"] == shapes.empty_checked() and NBK.status_problems(call["status"]) == []
    assert len(res["warnings"]) == 2 and all("is not a display item" in w for w in res["warnings"])

    # the Report, no Draft
    assert res["is_draft"] is False and res["draft"] is None and res["html"] == str(f["html"])
    assert f["html"].is_file() and not f["draft"].exists()
    page = links_stay_inside(fx, f["html"])
    assert "ghost_number" not in page and BANNER not in page and NEWER not in page
    assert "<title>toy: findings</title>" in page and "MISSING" not in page
    share = call["collected"]["numbers"]["share_a"]["display"]                      # as the cell displayed it
    assert re.fullmatch(r"0\.\d{3}", share) and re.search(rf'<a class="num" href="#row-[^"]+"[^>]*>{share}</a>', page)
    for cid in ("c_size", "c_red", "c_names"):
        assert f'id="claim-{cid}"' in page
    for fid in ("panel", "tile_a", "flow", "tiles"):
        assert f'id="item-{fid}"' in page
    assert "Not checked yet." in page

    # the Commands part lists the notebooks, as plain paths in run order; the Records part is not empty
    commands = section(page, "commands")
    listed = re.findall(r'<li><span class="nbname" title="([^"]+\.ipynb)">', commands)
    assert listed == status.graph(fx.root)["run_order"] and listed[-1] == REPORT_NB
    # the line that runs a notebook names it as the status and the other pages do, not by its long path
    assert 'data-copy="cartoagent notebook open common/03-flow/notebooks/03-flow.ipynb"' in commands
    assert "cartoagent notebook run" not in commands and "--runbook" not in commands
    assert "href" not in commands and "No command files listed" not in commands
    records = section(page, "provenance")
    for rec in (S.FLOW_RECORD, S.TILES_RECORD, S.PANEL_RECORD):
        assert rec in records
    assert "<code>../claims.yaml</code>" in records
    assert "made by <code>items/01-panel/notebooks/01-panel.ipynb</code>" in page
    assert "made by <code>common/03-flow/notebooks/03-flow.ipynb</code>" in page

    # the round snapshot: today's shape, with claims.yaml as the round's spec
    hist = sorted(p.name for p in f["history"].iterdir())
    assert hist == ["round-001.json", "round-001.spec.yaml"] and res["round"] == 1
    assert (f["history"] / "round-001.spec.yaml").read_bytes() == fx.claims.read_bytes()
    snap = json.loads((f["history"] / "round-001.json").read_text())
    assert [c["id"] for c in snap["claims"]] == ["c_size", "c_red", "c_names"]
    assert snap["numbers"]["share_a"]["display"] == share
    assert set(snap["items"]) == {"panel", "tile_a", "flow", "tiles"}

    # the Record, the pending file
    rec = json.loads(f["record"].read_text())
    assert res["record"] == str(f["record"]) and rec["argv"] == ["cartoagent", "report", "export"]
    assert rec["params"]["draft"] is False and rec["params"]["pending"] == {"claims": {}, "report": []}
    assert rec["inputs"]["claims"] == "summary/claims.yaml"
    assert rec["inputs"]["collected"]["file"] == "summary/cache/summary.collected.json"
    assert rec["inputs"]["collected"]["sha256"] == S.sha256(f["collected"])
    assert "summary/results/report.html" in rec["outputs"] and str(fx.root) not in f["record"].read_text()

    # the facts file: what made each figure, flow, table and number, among the outputs of the Record
    from cartoagent import pages
    assert res["sources"] == str(f["sources"]) == str(fx.root / pages.SOURCES_FILE)
    assert pages.SOURCES_FILE in rec["outputs"]
    sources_text = f["sources"].read_text()
    sources = pages.read_sources(fx.root)
    assert pages.check_sources(sources) == [] and str(fx.root) not in sources_text
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b|/Users/|/private/|/home/|\"cell\"|\"heading\"", sources_text)
    assert [(e["kind"], e["id"] or e["file"]) for e in sources["entries"]] == [
        ("figure", "panel"), ("figure", "tile_a"), ("flow", "flow"), ("table", "tiles"),
        ("number", "red_a"), ("number", "red_b"), ("number", "share_a"), ("number", "size_a"),
        ("table file", S.NB.TILE_TABLE), ("table file", S.FLOW_TABLE)]
    assert all(e["notebook"] and e["step"] and e["command"] for e in sources["entries"])
    panel, = pages.entries_of(sources, id="panel")
    assert (panel["made"], panel["item"], panel["notebook"]) == ("item", S.ITEM_NAME,
                                                                 "items/01-panel/notebooks/01-panel.ipynb")
    share, = pages.entries_of(sources, id="share_a")
    assert (share["file"], share["row"], share["column"], share["made"]) == (S.FLOW_TABLE, 1, "share", "step")
    assert share["claims"] == ["c_red"] and share["rests_on"] == []
    # one row has one number wherever a person or the agent sees it: the stored output of the cell, the facts
    # file and `notebook made-by` (the data row counted from 1)
    from cartoagent.commands._notebook import made_by
    stored = "".join("".join(o.get("data", {}).get("text/markdown", ""))
                     for c in json.loads(f["notebook"].read_text())["cells"] for o in c.get("outputs", []))
    for nid in S.NUMBERS:
        entry, = pages.entries_of(sources, id=nid, kind="number")
        in_cell = re.search(rf"`{nid}` = [^\n]*\n\n- read from [^\n]*, row (\d+), column {entry['column']}\n", stored)
        assert in_cell, nid
        asked = made_by.answer(fx.root, entry["file"], sources=sources, asked=nid)["report"][0]
        assert asked["id"] == nid and int(in_cell.group(1)) == entry["row"] == asked["row"] >= 1, nid
    share = call["collected"]["numbers"]["share_a"]["display"]

    pend = json.loads(f["pending"].read_text())
    assert shapes.pending_problems(pend) == [] and pend["report"] == []
    assert set(pend["claims"]) == {"c_size", "c_red", "c_names", shapes.LEAD_ID}
    assert pend["claims_sha256"] == S.sha256(fx.claims) and pend["collected_sha256"] == S.sha256(f["collected"])

    # the small copy for the README: written once, and not again while its image is unchanged
    copy = fx.summary / S.COPY
    assert res["copies"] == [str(copy)] and copy.is_file()
    assert rec["inputs"]["copies"] == [{"file": S.NB.TILE_A, "copy": S.COPY, "sha256": S.sha256(fx.root / S.NB.TILE_A),
                                        "size": (fx.root / S.NB.TILE_A).stat().st_size}]
    copy.write_bytes(b"the copy as the first export left it")        # a marker: a second write would replace it

    # the status after the export: the Report notebook ran clean, and the export's files are no stray results
    judged, row = report_row(fx)
    assert row["out_of_date"] is False and row["run_clean"] is True and judged["clean"] is True
    assert not [r for r in judged["results"] if r["category"] == "no-notebook"]

    # the images of the page were kept as encoded, one entry per image; the next export reads them
    kept = sorted(p.name for p in (fx.summary / E.EMBED_CACHE).iterdir())
    assert len(kept) == page.count('id="img-') >= 2 and all(n.endswith(".json") for n in kept)
    RD = sys.modules["cartoagent.report.render"]
    RD._EMBED_CACHE.clear()
    encoded = []
    real = RD._embed_image
    stub_encode = lambda *a, **k: encoded.append(a[0]) or real(*a, **k)       # noqa: E731
    RD._embed_image = stub_encode
    try:
        again = export(fx)
    finally:
        RD._embed_image = real
    assert encoded == [] and sorted(p.name for p in (fx.summary / E.EMBED_CACHE).iterdir()) == kept
    images = lambda text: re.findall(r'src="(data:image/[^"]+)"', text)       # noqa: E731
    assert images(f["html"].read_text()) == images(page) and len(images(page)) >= 1
    assert again["copies"] == [] and copy.read_bytes() == b"the copy as the first export left it"
    assert f["sources"].read_text() == sources_text                  # two exports give the same bytes
    assert again["round"] == 1 and sorted(p.name for p in f["history"].iterdir()) == hist
    # the image changes: the copy is written again
    from PIL import Image
    with Image.open(fx.root / S.NB.TILE_A) as im:
        size = im.size
    (fx.root / S.NB.TILE_A).write_bytes(S.png_bytes(size, bytes([9, 9, 9]) * (size[0] * size[1])))
    third = export(fx)
    assert third["copies"] == [str(copy)] and copy.read_bytes() != b"the copy as the first export left it"
    # ... and encoded again for the page; the entry of the image as it was is removed
    now_kept = sorted(p.name for p in (fx.summary / E.EMBED_CACHE).iterdir())
    assert len(now_kept) == len(kept) and len(set(now_kept) - set(kept)) == 1
    # an entry that was changed on disk is not used: the image is encoded again and the entry written again
    entry = fx.summary / E.EMBED_CACHE / now_kept[0]
    good = entry.read_text()
    entry.write_text(good.replace('"uri": "data:image/', '"uri": "data:image/x'))
    RD._EMBED_CACHE.clear()
    export(fx)
    assert entry.read_text() == good and "data:image/x" not in f["html"].read_text()
    assert shapes.ENV_COLLECT not in __import__("os").environ


def test_a_finding_writes_a_draft_and_marks_the_kept_report(fx, stub):
    from cartoagent.report import export as E
    f = files(fx)
    first = export(fx)
    assert first["is_draft"] is False
    kept = f["html"].read_text()
    record_text, record_before = f["record"].read_text(), json.loads(f["record"].read_text())

    stub.claims = {"c_red": [F_NUMBER]}
    stub.report = [F_REPORT]
    res = export(fx)
    assert res["is_draft"] is True and res["draft"] == str(f["draft"]) and res["html"] == str(f["html"])
    assert res["n_marked"] == 1 and res["n_claims"] == 3 and res["history_files"] == []
    draft = links_stay_inside(fx, f["draft"])
    assert draft.count(BANNER) == 2 and "<title>DRAFT: toy: findings</title>" in draft
    # the mark names the number by its label, with the id in small type after it
    assert "1 of 3 Claims are marked below" in draft
    assert ('<span class="src">(share_a)</span>' + F_NUMBER["message"].split("share_a", 1)[1]) in draft
    assert F_NUMBER["message"] not in draft
    assert F_REPORT["message"] in draft
    marked = re.findall(r'<article class="claim" id="claim-([^"]+)"[^>]*data-draft="1"', draft)
    assert marked == ["c_red"]
    # no snapshot for a Draft; the kept Report gets its line, once
    assert sorted(p.name for p in f["history"].iterdir()) == ["round-001.json", "round-001.spec.yaml"]
    now = f["html"].read_text()
    assert now.count(NEWER) == 1 and f"as of {S.DATE}" in now and "report.draft.html" in now
    assert now.replace(re.search(r"<!--cartoagent report notice-->.*?<!--/cartoagent report notice-->", now,
                                 re.S).group(0), "<!--cartoagent report notice--><!--/cartoagent report notice-->") \
        == kept
    # the pending file: the findings and one key per claim
    pend = json.loads(f["pending"].read_text())
    assert shapes.pending_problems(pend) == []
    assert pend["claims"]["c_red"]["findings"] == [F_NUMBER] and pend["report"] == [F_REPORT]
    assert pend["claims"]["c_red"]["key"] == shapes.pending_key([F_NUMBER], pend["claims_sha256"],
                                                                pend["collected_sha256"])
    assert pend["claims"]["c_red"]["key"] != pend["claims"]["c_size"]["key"]
    # the Draft has its own Record; the Record of the kept Report is as it was
    assert f["record"].read_text() == record_text and res["record"] == str(f["draft_record"])
    rec = json.loads(f["draft_record"].read_text())
    assert rec["params"]["draft"] is True and rec["time"] >= record_before["time"]
    assert rec["params"]["pending"] == {"claims": {"c_red": [shapes.cleared(F_NUMBER)]},
                                        "report": [shapes.cleared(F_REPORT)]}
    assert "summary/results/report.draft.html" in rec["outputs"]
    # a Draft export writes the facts file too (the same facts here), and its Record lists it
    assert "summary/sources.json" in rec["outputs"] and res["sources"] == first["sources"] == str(f["sources"])
    out = E.lines(res)
    assert f"DRAFT report written: {f['draft']} (the last Report is kept at {f['html']})" in out
    assert E.brief_lines(res)[0] == f"DRAFT report: {f['draft']}  (1 of 3 claims marked)"
    assert "c_red  number-changed  share_a  0.412 -> 0.398" not in out
    assert out[0] == "What changed since each Claim was last read:"
    assert out[1].startswith("Claim 2") and out[1].endswith(":")
    assert out[2].startswith("  - The number ") and out[2].endswith(" was last checked and is 0.398 now.")
    assert "The whole Report:" in out
    # neither page is a stray result for the status
    assert not [r for r in status.judge(fx.root)["results"] if r["category"] == "no-notebook"]

    # --strict: a Draft is an error, after the files were written; the line is still there once
    f["old_spec"].write_text("title: an old file that is not read\n")
    with pytest.raises(errors.UserFixableError, match="DRAFT report") as strict:
        export(fx, strict=True)
    # the error is about the Draft: the notice about the old report.yaml is not part of its text
    assert str(strict.value).startswith(f"DRAFT report: {f['draft']}") and "is still there" not in str(strict.value)
    f["old_spec"].unlink()
    assert f["draft"].is_file() and f["html"].read_text().count(NEWER) == 1

    # nothing pending again, in a second round: a new Report, the Draft is gone, and the page shows the
    # changes since the first round
    stub.claims, stub.report = {}, []
    words = yaml.safe_load(fx.claims.read_text())
    words["round"] = 2
    words["claims"][1]["status"] = "supported"
    words["claims"][1]["statement"] += " It is about half."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    second = export(fx)
    assert second["is_draft"] is False and second["round"] == 2 and second["previous_round"] == 1
    assert not f["draft"].exists() and not f["draft_record"].exists()
    assert second["record"] == str(f["record"]) and json.loads(f["record"].read_text())["params"]["draft"] is False
    page = f["html"].read_text()
    assert NEWER not in page and BANNER not in page
    changes = section(page, "changes")
    assert "Compared with round 1" in changes and "Status changes" in changes and "Edited statements" in changes
    assert "<ins>" in changes and "status was Partial" in page
    assert sorted(p.name for p in f["history"].iterdir()) == ["round-001.json", "round-001.spec.yaml",
                                                              "round-002.json", "round-002.spec.yaml"]
    assert (f["history"] / "round-002.spec.yaml").read_bytes() == fx.claims.read_bytes()
    assert E.brief_lines(second) == [f"Report: {f['html']}"]
    said = E.lines(second)
    # the figures a script drew are named before the result, which stays last
    assert second["script_figures"] and said[0] == "Warning: " + second["script_figures"][0]
    said = said[len(second["script_figures"]):]
    assert said[:2] == ["", f"Report written: {f['html']}"]
    assert said[2].strip().startswith(f"round 2 (previous round kept at {f['history'] / 'round-001.json'}; ")


def test_a_picture_the_export_did_not_write_is_left_as_it_is(fx, stub):
    from cartoagent.report import export as E
    f = files(fx)
    copy = fx.summary / S.COPY
    copy.write_bytes(b"my own picture")
    stub.claims = {"c_red": [F_NUMBER]}                             # a Draft
    res = export(fx)
    assert res["is_draft"] is True and res["copies"] == [] and copy.read_bytes() == b"my own picture"
    (said,) = [w for w in res["warnings"] if S.COPY in w]
    assert "left as it is" in said and "report export" in said
    rec = json.loads(f["draft_record"].read_text())
    assert rec["inputs"]["copies"] == [] and not any(o.endswith(S.COPY) for o in rec["outputs"])
    assert export(fx)["copies"] == [] and copy.read_bytes() == b"my own picture"       # also the next time
    # moved away: a copy that is missing is written also by a Draft, the lines say so, and from then on the
    # export keeps it up to date
    copy.unlink()
    res = export(fx)
    assert res["copies"] == [str(copy)] and copy.read_bytes() != b"my own picture"
    assert any(S.COPY in line and "have not been re-checked" in line for line in E.lines(res))
    stub.claims = {}
    done = export(fx)                # the Report: the Draft's Record is gone and the Report's Record has the copy
    assert done["is_draft"] is False and done["copies"] == [] and not f["draft_record"].exists()
    assert [r["copy"] for r in json.loads(f["record"].read_text())["inputs"]["copies"]] == [S.COPY]
    # a copy `report image` wrote (its Record is beside it) is the tool's own, and is written again
    other = S.fixture_summary(fx.root.parent / "other")
    theirs = other.summary / S.COPY
    theirs.write_bytes(b"written by report image")
    (other.summary / "tile-a.image.provenance.json").write_text("{}")
    assert export(other)["copies"] == [str(theirs)]


def test_a_draft_leaves_the_small_copies_of_the_last_report_alone(fx, stub):
    """The README shows the small copies. While a Draft is waiting they stay the pictures of the last Report;
    they are written again when the Report is written."""
    from PIL import Image
    from cartoagent.report import export as E
    f = files(fx)
    copy = fx.summary / S.COPY
    first = export(fx)
    assert first["is_draft"] is False and first["copies"] == [str(copy)]
    of_the_report = copy.read_bytes()
    row, = json.loads(f["record"].read_text())["inputs"]["copies"]
    # the image is made again from other values, and a Claim is marked: a Draft
    with Image.open(fx.root / S.NB.TILE_A) as im:
        size = im.size
    (fx.root / S.NB.TILE_A).write_bytes(S.png_bytes(size, bytes([9, 9, 9]) * (size[0] * size[1])))
    assert S.sha256(fx.root / S.NB.TILE_A) != row["sha256"]
    stub.claims = {"c_red": [F_NUMBER]}
    for _ in range(2):                                              # also a second Draft export
        res = export(fx)
        assert res["is_draft"] is True and res["copies"] == [] and copy.read_bytes() == of_the_report
        assert not any(S.COPY in line for line in E.lines(res))
        rec = json.loads(f["draft_record"].read_text())
        assert rec["inputs"]["copies"] == [row]                     # what is known about the copy on disk
    assert json.loads(f["record"].read_text())["inputs"]["copies"] == [row]
    # the Claim was read again: the Report is written, and the copy with it
    stub.claims = {}
    done = export(fx)
    assert done["is_draft"] is False and done["copies"] == [str(copy)] and copy.read_bytes() != of_the_report
    now, = json.loads(f["record"].read_text())["inputs"]["copies"]
    assert now["sha256"] == S.sha256(fx.root / S.NB.TILE_A)
    assert export(fx)["copies"] == []


def test_a_change_that_is_taken_back_leaves_the_small_copy_untouched(fx, stub):
    from PIL import Image
    copy = fx.summary / S.COPY
    export(fx)
    good = (fx.root / S.NB.TILE_A).read_bytes()
    copy.write_bytes(b"the copy as the Report left it")              # a marker: any write would replace it
    with Image.open(fx.root / S.NB.TILE_A) as im:
        size = im.size
    (fx.root / S.NB.TILE_A).write_bytes(S.png_bytes(size, bytes([9, 9, 9]) * (size[0] * size[1])))
    stub.claims = {"c_red": [F_NUMBER]}
    assert export(fx)["is_draft"] is True
    (fx.root / S.NB.TILE_A).write_bytes(good)                        # the change is taken back
    stub.claims = {}
    back = export(fx)
    assert back["is_draft"] is False and back["copies"] == []
    assert copy.read_bytes() == b"the copy as the Report left it"


def test_a_page_of_another_tool_at_out_is_not_marked_and_the_draft_is_still_reported(fx, stub):
    from cartoagent.report import export as E
    page = fx.summary / "results" / "page.html"
    page.write_text("<html><body>not a cartoagent page</body></html>")
    stub.claims = {"c_red": [F_NUMBER]}
    res = export(fx, out=page)
    assert res["is_draft"] is True and res["draft"] == str(page.with_name("page.draft.html"))
    assert page.read_text() == "<html><body>not a cartoagent page</body></html>"
    (said,) = [w for w in res["warnings"] if "page.html" in w]
    assert "was not put at its top" in said and "left as it is" in said
    assert res["record"] == str(page.with_name("page.draft.report.provenance.json"))
    assert "c_red  number-changed  share_a  0.412 -> 0.398" in E.brief_lines(res)
    assert "What changed since each Claim was last read:" in E.lines(res)


def test_a_missing_number_gives_a_draft_and_the_status_does_not_call_the_run_clean(fx, stub):
    f = files(fx)
    table = fx.root / S.FLOW_TABLE
    table.write_text(table.read_text().replace("\na\t", "\nz\t"))          # the row of share_a is gone
    # `report check` on this route: the notebook runs, the pending file is written, no page
    checked = export(fx, write_page=False)
    assert checked["is_draft"] is True and checked["html"] is None and checked["draft"] is None
    assert f["pending"].is_file() and not f["html"].exists() and not f["draft"].exists()
    assert not f["record"].exists() and not f["history"].exists() and not (fx.summary / S.COPY).exists()
    assert not f["sources"].exists() and "sources" not in checked            # a check writes no facts file

    res = export(fx)
    from cartoagent import pages
    from cartoagent.report import collect
    gone_number, = pages.entries_of(pages.read_sources(fx.root), id="share_a")
    assert (gone_number["file"], gone_number["row"], gone_number["column"]) == (S.FLOW_TABLE, collect.ROW_NOT_FOUND,
                                                                                "share")
    assert res["is_draft"] is True and res["html"] is None and len(res["errors"]) == 1
    assert res["errors"][0].startswith("number share_a: row filter")
    gone = [x for x in res["pending"]["report"] if x["kind"] == "number-gone"]
    assert [x["what"] for x in gone] == ["share_a"] and shapes.finding_problems(gone[0]) == []
    assert not f["html"].exists() and not f["history"].exists()
    draft = links_stay_inside(fx, f["draft"])
    assert "MISSING" in draft and draft.count(BANNER) == 2 \
        and '<span class="src">(share_a)</span> could not be read' in draft
    assert "ERROR: number share_a" in draft
    # the other cells ran: every claim and figure is there
    c = json.loads(f["collected"].read_text())
    assert c["clean"] is True and c["claims"] == ["c_size", "c_red", "c_names"] and c["lead"] is True
    assert c["numbers"]["share_a"]["display"] == "MISSING" and len(c["errors"]) == 1
    # the status does not report the Report notebook as run clean after this run
    judged, row = report_row(fx)
    assert row["run_clean"] is False and row["out_of_date"] is True
    assert REPORT_NB in judged["out_of_date"] and judged["clean"] is False
    assert shapes.ENV_COLLECT not in __import__("os").environ

    # a finding of `changes.pending` for the number: no second one is added
    stub.claims = {"c_red": [{"kind": "number-gone", "what": "share_a", "was": "0.412", "now": None,
                              "message": "share_a has no row any more"}]}
    again = export(fx)
    assert again["pending"]["report"] == [] and again["n_marked"] == 1


def test_a_notebook_that_was_never_run_writes_no_page_at_all(fx, stub):
    """Neither the Report nor a Draft: the page would rest on results no notebook made. The Report notebook is
    not run either. A notebook that ran and is out of date still gives a Draft (the test above)."""
    f = files(fx)
    tiles = fx.root / "common/01-tiles/notebooks/01-tiles.ipynb"
    run_file = tiles.with_name("01-tiles.run.json")
    as_run = tiles.read_bytes(), run_file.read_bytes()
    S.NB.clear_outputs(tiles)
    run_file.unlink()
    before = fx.notebook.read_bytes()
    with pytest.raises(errors.UserFixableError) as e:
        export(fx)
    assert str(e.value) == (
        "no page was written: 1 notebook was never run, so the Report would rest on results no notebook made: "
        "common/01-tiles/notebooks/01-tiles.ipynb. Run: cartoagent notebook run --out-of-date --all --runbook toy, "
        "then cartoagent report export --runbook toy")
    for name in ("html", "draft", "pending", "record", "draft_record", "collected", "sources"):
        assert not f[name].exists(), name
    assert fx.notebook.read_bytes() == before and stub.calls == []
    # `report check` on this route stops the same way
    with pytest.raises(errors.UserFixableError) as e:
        export(fx, write_page=False)
    assert str(e.value).startswith("nothing was checked: 1 notebook was never run, so the Report would rest on")
    assert str(e.value).endswith("then cartoagent report check --runbook toy")
    # a notebook that is up to date and whose file lost the output of a step (run with --no-save, or cleared
    # in an editor) is not run by --out-of-date: the message names it
    tiles.write_bytes(as_run[0])
    run_file.write_bytes(as_run[1])
    panel = fx.root / "items/01-panel/notebooks/01-panel.ipynb"
    nb = json.loads(panel.read_text())
    nb["cells"][S.NB.PANEL_STEP].update(outputs=[])
    panel.write_text(json.dumps(nb))
    with pytest.raises(errors.UserFixableError) as e:
        export(fx)
    assert "cartoagent notebook run --out-of-date --all --runbook toy, then" in str(e.value)
    assert not f["html"].exists() and not f["draft"].exists()


def test_the_figures_a_script_drew_are_named_in_the_printed_lines(fx, stub):
    from cartoagent.report import export as E
    res = export(fx)
    assert res["script_figures"][0] == (
        "common/01-tiles/results/tiles.a.png was drawn by the script common/01-tiles/scripts/tiles.py, not by a "
        "cartoagent command. If it is a dot plot, crosstab, Sankey, composition bar chart or map, draw it with "
        "the command instead: cartoagent agents figures lists them.")
    assert all("drawn by the script" not in w for w in res["warnings"])      # a hint: not counted on the page
    said = E.lines(res)
    assert said.index("Warning: " + res["script_figures"][0]) < said.index("")
    # the image of the Display item was drawn by `cartoagent plot panel`: no line for it
    assert E.script_figures(fx.root, {"figures": [{"id": "p", "kind": "image", "path": S.NB.PANEL_PNG}]}) == []
    assert E.script_figures(fx.root, {"figures": [{"id": "x", "kind": "image", "path": "common/none.png"}]}) == []


def test_another_failure_of_the_report_notebook_writes_no_page(fx, stub):
    f = files(fx)
    words = yaml.safe_load(fx.claims.read_text())
    words["claims"][0]["statement"] += " See {{num:not_defined}}."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    with pytest.raises(errors.UserFixableError) as e:
        export(fx)
    text = str(e.value)
    assert "did not run through (cell 10)" in text and "{{num:not_defined}} is not defined" in text
    assert "No page was written" in text and str(fx.root) not in text
    for name in ("html", "draft", "pending", "record", "collected"):
        assert not f[name].exists(), name
    assert stub.calls == [] and not (fx.summary / S.COPY).exists()


# ------------------------------------------------------------------------------------------------ the pages

def _sha_in_record(res, rel):
    record = json.loads(open(res["record"], encoding="utf-8").read())
    (row,) = [f for f in record["inputs"]["files"] if f["file"] == rel]
    return row["sha256"]


def test_the_record_names_the_report_notebook_as_it_is_on_disk(fx, stub, monkeypatch):
    """The first cell of the Report notebook shows what was asked and the result of each step, and an export
    may have to write it again. The Record is written after that, so the checksum it stores is the checksum of
    the file, also when the bullets of the prompt or a step's result changed since the last export."""
    from cartoagent import tools
    from cartoagent.pages import report_cell
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    nb_rel = f"{shapes.SUMMARY_DIR}/{shapes.NOTEBOOK_FILE}"
    first = export(fx)
    assert first["is_draft"] is False and (fx.root / "index.html").is_file()
    assert _sha_in_record(first, nb_rel) == tools.sha256_file(fx.notebook)

    # a bullet of the prompt changes: known before the notebook runs, so the notebook is written once
    meta = yaml.safe_load((fx.root / "runbook.yaml").read_text())
    (fx.root / "prompts").mkdir(exist_ok=True)
    (fx.root / "prompts" / "q.md").write_text("Compare the tiles.\n")
    meta["prompt"] = {"file": "prompts/q.md", "summary": ["Compare the two tiles.", "Say which is redder."]}
    (fx.root / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    assert report_cell.behind(fx.root)
    second = export(fx)
    assert not report_cell.behind(fx.root) and "- Say which is redder." in fx.notebook.read_text()
    assert _sha_in_record(second, nb_rel) == tools.sha256_file(fx.notebook)

    # a step's result quotes a number: its text is known only after the run, and the Record still fits
    words = yaml.safe_load(fx.claims.read_text())
    words["steps"] = [{"notebook": "common/01-tiles/notebooks/01-tiles.ipynb",
                       "result": "Tile a is {{num:size_a}} pixels wide."}]
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    third = export(fx)
    assert third["is_draft"] is False and not report_cell.behind(fx.root)
    assert re.search(r"Tile a is \d+ pixels wide\.", fx.notebook.read_text())
    assert _sha_in_record(third, nb_rel) == tools.sha256_file(fx.notebook)
    assert status.judge(fx.root)["clean"] is True          # a note is no part of what the status compares


def test_the_front_page_shows_the_words_and_numbers_of_the_report_while_a_draft_waits(fx, stub, monkeypatch):
    """After a claim is reworded and a Draft is exported, the Front page still says what the Report says: the
    words and the numbers of one export, never the new words beside the old numbers."""
    from cartoagent.pages import front_page
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    export(fx)
    said = re.sub(r"<[^>]+>", "", front_page.page(fx.root).split('<section id="findings">')[1].split("</section>")[0])
    words = yaml.safe_load(fx.claims.read_text())
    words["claims"][0]["statement"] = "REWORDED. " + words["claims"][0]["statement"]
    words["claims"][0]["status"] = "open"
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    stub.claims = {words["claims"][0]["id"]: [{"kind": "quotes-changed", "what": words["claims"][0]["id"],
                                               "was": None, "now": None, "message": "the wording changed"}]}
    res = export(fx)
    assert res["is_draft"] is True and files(fx)["draft"].is_file()
    front = (fx.root / "index.html").read_text()
    after = re.sub(r"<[^>]+>", "", front.split('<section id="findings">')[1].split("</section>")[0])
    assert "REWORDED" not in front and "REWORDED" in files(fx)["draft"].read_text()
    assert after.startswith(said.split("The Report has the figures")[0]) and "A Draft report with newer results" in after
    assert "REWORDED" not in fx.notebook.read_text().split("cartoagent:end")[0]


def test_a_runbook_without_display_items_has_no_warning_for_figures_that_are_not_one(fx, stub, monkeypatch):
    """Where no figure is a Display item, "this figure is not a display item" is true of every figure: the
    Report does not open with a count of check warnings for it, and no figure is called "not pixel-checked"."""
    from cartoagent import items as I
    from cartoagent.report import export as E
    not_item = ("item tile_a: common/01-tiles/results/tiles.a.png is not a display item; make it one with "
                "`cartoagent figures add <its source image>` so that it can be rebuilt without an agent")
    other = "claim c_red: status 'supported' but no item/number evidence"
    assert E.check_lines(fx.root, [not_item, other]) == ([not_item, other], True)      # this Runbook has one
    with_item = export(fx)
    assert [w for w in with_item["warnings"] if "is not a display item" in w]
    page = files(fx)["html"].read_text()
    assert "check warnings" in page and "not pixel-checked" in page

    monkeypatch.setattr(I, "list_items", lambda root, *a, **k: [])
    assert E.check_lines(fx.root, [not_item, other]) == ([other], False)
    res = export(fx)
    assert not [w for w in res["warnings"] + res["check_warnings"] if "is not a display item" in w]
    page = files(fx)["html"].read_text()
    assert "check warning" not in page and "Display item" not in page.split("</style>", 1)[1].split("<script", 1)[0]
    assert "pixel-checked" not in page and "made by <code>" in page
    record = json.loads(open(res["record"], encoding="utf-8").read())
    assert not [w for w in record["notes"]["warnings"] if "is not a display item" in w]


def test_the_note_about_untested_code_points_at_a_part_that_is_on_the_page():
    from cartoagent.report import export as E
    notes = E.page_notes({"notebooks": [{"notebook": "common/05-x/notebooks/05-x.ipynb", "free_cells": [3]},
                                        {"notebook": "common/06-y/notebooks/06-y.ipynb", "free_cells": [1, 2]}]})
    assert notes == [
        'common/05-x/notebooks/05-x.ipynb has 1 cell of code that is not a cartoagent command; that code is not '
        'tested (see "Notebooks, in the order of a run" below).',
        'common/06-y/notebooks/06-y.ipynb has 2 cells of code that is not a cartoagent command; that code is not '
        'tested (see "Notebooks, in the order of a run" below).']
