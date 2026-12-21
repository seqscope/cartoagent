"""`cartoagent.report.export.run` and `cartoagent.report.collect.to_spec` on the fixture of
tests/helpers/summary.py: from a Clean run of the Report notebook to the Report (always the Report: ADR 0024).

The Report notebook runs in a real session, with the real cell helper, the real cartoagent.report.claims and
the real check functions of cartoagent.report.spec: nothing of those is replaced. The one thing replaced is
`cartoagent.report.changes.problems`, which has its own tests (test_report_changes.py): here a stand-in gives
the findings a test asks for; one test lets the real function answer. No network.
"""

import json
import re
import sys
import types

import pytest
import yaml

from cartoagent import errors
from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent.notebook import status
from cartoagent.report import claims as C
from cartoagent.report import shapes, spec
from helpers import summary as S

REPORT_NB = "summary/notebooks/summary.ipynb"
F_NOTEBOOK = {"kind": "not-clean", "what": "common/03-flow/notebooks/03-flow.ipynb", "now": "is out of date",
              "claims": ["c_red"],
              "message": "the notebook common/03-flow/notebooks/03-flow.ipynb is out of date; run `cartoagent "
                         "notebook run common/03-flow/notebooks/03-flow.ipynb` (see `cartoagent notebook status`), "
                         "then export again"}
F_ITEM = {"kind": "not-clean", "what": "items/01-panel", "now": "unchecked", "claims": [],
          "message": "the Display item 01-panel is not verified (unchecked); run `cartoagent figures verify "
                     "01-panel`, then export again"}


def quiet(line):
    pass


@pytest.fixture
def stub(monkeypatch):
    """`changes.problems` replaced: it gives the findings in `stub.found` and keeps what it was called with in
    `stub.calls`. With `stub.found = None` the real function answers."""
    from cartoagent.report import changes
    box = types.SimpleNamespace(found=[], calls=[])
    real = changes.problems

    def problems(root, collected, claims, status, missing=None):
        box.calls.append({"root": root, "collected": collected, "claims": claims, "status": status,
                          "missing": missing})
        if box.found is None:
            return real(root, collected, claims, status, missing)
        return [dict(x) for x in box.found]

    monkeypatch.setattr(changes, "problems", problems)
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


def test_the_printed_lines_say_what_changed_what_is_not_in_order_and_the_page():
    from cartoagent.report import export as E
    names = {"claims": {"c_red": 'Claim 2 "Red is rare"', "c_names": 'Claim 3 "The names"'},
             "figures": {"tile_a": "Tile a, all classes"}, "numbers": {"share_a": "share of red in tile a"}}
    # what is not in order: one sentence each, titles in place of ids, every command typed as printed, and the
    # claims the thing stands behind
    gone = {"kind": "number-gone", "what": "share_a", "now": "MISSING", "claims": ["c_red", shapes.LEAD_ID],
            "message": "the number share_a could not be read (row filter matches no row); the page shows MISSING "
                       "for it"}
    said = E.problem_lines([F_NOTEBOOK, F_ITEM, gone], names, "toy")
    assert said == [
        "The notebook common/03-flow/notebooks/03-flow.ipynb is out of date; run `cartoagent notebook run "
        "common/03-flow/notebooks/03-flow.ipynb --runbook toy` (see `cartoagent notebook status --runbook toy`), "
        'then export again. It stands behind Claim 2 "Red is rare".',
        "The Display item 01-panel is not verified (unchecked); run `cartoagent figures verify 01-panel --runbook "
        "toy`, then export again",
        'The number "share of red in tile a" could not be read (row filter matches no row); the page shows '
        'MISSING for it. It stands behind Claim 2 "Red is rare" and the Summary text.']
    assert not [ln for ln in said if "c_red" in ln or "not-clean" in ln]
    # an id that is the start of another id is not taken for it
    assert E.in_plain_words("claim c_red2 and claim c_red", names) == 'claim c_red2 and Claim 2 "Red is rare"'

    # what changed since the last round: from the difference of two round snapshots
    from cartoagent.report import history as H
    old = {"round": 1, "date": "2026-11-01", "title": "t",
           "claims": [{"id": "c_red", "title": "Red is rare", "status": "partial", "statement": "Red is rare."},
                      {"id": "c_old", "title": "An old one", "status": "open", "statement": "x"}],
           "numbers": {"share_a": {"label": "share of red in tile a", "value": 0.412, "display": "0.412"}},
           "items": {"tile_a": "Tile a, all classes"}, "questions": ["Why?"]}
    new = {"round": 2, "date": "2026-11-20", "title": "t",
           "claims": [{"id": "c_red", "title": "Red is rare", "status": "supported",
                       "statement": "Red is rare. It is about half."},
                      {"id": "c_names", "title": "The names", "status": "open", "statement": "y"}],
           "numbers": {"share_a": {"label": "share of red in tile a", "value": 0.398, "display": "0.398"}},
           "items": {"tile_a": "Tile a, all classes", "flow": "The flow"}, "questions": ["Why?", "How?"]}
    changed = E.changed_lines(H.diff(old, new), names)
    assert changed == [
        '  - New: Claim 3 "The names" (open)',
        '  - Taken out: the claim "An old one"',
        '  - Claim 2 "Red is rare": status partial -> supported',
        '  - Claim 2 "Red is rare": the statement was reworded',
        '  - The number "share of red in tile a" (share_a): 0.412 -> 0.398',
        '  - Figures and tables new: "The flow"',
        "  - Next steps: 1 new, 0 taken out"]
    assert E.changed_lines(None, names) == [] and E.changed_lines(H.diff(new, new), names) == []

    # what the command prints: what changed, an empty line, then the page as the last lines
    done = {"html": "summary/results/report.html", "size_mb": 0.1, "round": 2, "previous_round": 1,
            "n_claims": 3, "n_items": 4, "n_images": 2, "problems": [], "problem_lines": [],
            "what_changed": changed, "changed_since": "round 1", "messages": []}
    out = E.lines(done)
    assert out[0] == "What changed since round 1:" and out[1:len(changed) + 1] == changed
    last = out[out.index("") + 1:]
    assert last == E.result_lines(done) and last[0] == "Report written: summary/results/report.html"
    assert last[1].strip() == "round 2 (previous round kept at round 1); 3 Claims, 4 figures and tables; 0.1 MB"
    assert last[-1].startswith("Next: open it") and "index.html" in last[-1] and "Front page" in last[-1]
    assert len(last) == 3
    # a first round: nothing changed, nothing in brackets
    first = E.lines(dict(done, previous_round=None, what_changed=[]))
    assert first[:2] == ["", "Report written: summary/results/report.html"]
    assert first[2].strip() == "round 2; 3 Claims, 4 figures and tables; 0.1 MB"
    # with the kinds known, the words of the Front page (no "items", which the pages use for Display items)
    counted = E.result_lines(dict(done, n_kinds={"figures": 3, "tables": 1}, previous_round=None))
    assert counted[1].strip() == "round 2; 3 Claims, 3 figures, 1 table; 0.1 MB"
    assert E.round_text(dict(done, previous_round=1, history_dir="summary/history", diff_changes=1)) == \
        "round 2 (previous round kept at summary/history/round-001.json; 1 change since)"
    # something is not in order: the page is still "Report written", with one more line that says so
    warned = E.result_lines(dict(done, problems=[F_NOTEBOOK], problem_lines=said[:1]))
    assert warned[0] == "Report written: summary/results/report.html" and len(warned) == 4
    assert warned[2].strip().startswith("1 of the warnings above says that something behind the Report is not in "
                                        "order; each names the command that fixes it.")
    # under --strict the same is the message of exit code 4, and it says the page was written
    text = E.strict_text(dict(done, problems=[F_NOTEBOOK], problem_lines=said[:1]))
    assert text.splitlines()[0] == "Report written: summary/results/report.html"
    assert text.splitlines()[1] == "1 thing behind it is not in order:" and said[0] in text
    assert text.endswith("(--strict: the page was written; the exit code is 4 because of the above)")
    # a result with no page (`report check`): no last lines
    assert E.result_lines(dict(done, size_mb=None)) == [] and "" not in E.lines(dict(done, size_mb=None))
    # nothing anywhere asks for an approval, a re-check or a Draft
    everything = "\n".join(out + warned + said + [text]).lower()
    for word in ("draft", "recheck", "re-check", "approve", "read again"):
        assert word not in everything, word


def test_the_warnings_are_counted_by_kind_with_a_few_examples():
    from cartoagent.report import export as E
    assert E.warning_summary([]) == []
    same = [f"item fig_{i}: results/p{i}.png is not a display item of this Runbook" for i in range(16)]
    other = ["report.html is 31.2 MB (> 25 MB): too big to e-mail", "claim c_a: the caption cites no number"]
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
              "common/02-evidence/results/c.tsv, common/02-evidence/results/d.tsv and 8 more). So nothing can "
              "say when the evidence behind such a file has changed since it was written. For "
              "that, the command that made the file must have written its Record (for names: `cartoagent "
              "annotate apply --names-out`).")
    short = E.warning_summary([stored], check=[], names={"claims": {"c_names": 'Claim 4 "a long title"'}})
    assert short == [
        "1 note:",
        "  - 12 saved files behind Claim 4 and the Summary text have no Record of what they were made from.",
        "    Why it matters: nothing can say when the evidence behind such a file has changed since it was "
        "written.",
        "    Nothing to do now. The files: common/02-evidence/results/a.diff.tsv and 11 more."]
    assert max(len(line) for line in short) < 130
    one = E.no_basis_short("1 saved file(s) that claim c_a rests on have no Record of what they were made from "
                           "(names/a.tsv). So nothing can say when the evidence behind it changed")
    assert one[0] == "1 saved file behind claim c_a has no Record of what it was made from." and \
        one[2] == "Nothing to do now. The file: names/a.tsv."
    assert E.no_basis_short("a file " + "x" * 40) is None
    # a warning of its own is printed whole: a sentence cut in the middle tells the reader nothing to do
    long = "a file " + "x" * 400
    assert f"  - {long}" in E.warning_summary([long])


# ------------------------------------------------------------------------------------------------ the Report

def test_an_export_writes_the_report_a_snapshot_and_a_record(fx, stub):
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
    assert call["missing"] == {} and NBK.status_problems(call["status"]) == []
    advice = [w for w in res["warnings"] if w.startswith(spec.AUTHOR_NOTE + ": the page does not say")]
    rest = [w for w in res["warnings"] if w not in advice]
    assert len(rest) == 2 and all("is not a display item" in w for w in rest)
    # advice on the words, for the author (no question, no limits): printed as notes, never put on the page
    assert len(advice) == 2 and not [w for w in advice if w in res["check_warnings"]]
    assert "does not say" not in f["html"].read_text(encoding="utf-8")

    # the Report; none of the files an earlier version wrote, and no key of theirs in the result
    assert res["problems"] == [] and res["what_changed"] == [] and res["html"] == str(f["html"])
    assert not {"draft", "is_draft", "pending", "pending_file", "n_marked"} & set(res)
    assert f["html"].is_file() and not f["old_draft"].exists() and not f["old_pending"].exists()
    assert not (fx.summary / shapes.OLD_CHECKED_FILE).exists()           # never written
    page = links_stay_inside(fx, f["html"])
    assert "ghost_number" not in page and "DRAFT" not in page.split("</style>", 1)[1]
    assert "<title>toy: findings</title>" in page and "MISSING" not in page
    share = call["collected"]["numbers"]["share_a"]["display"]                      # as the cell displayed it
    assert re.fullmatch(r"0\.\d{3}", share) and re.search(rf'<a class="num" href="#row-[^"]+"[^>]*>{share}</a>', page)
    for cid in ("c_size", "c_red", "c_names"):
        assert f'id="claim-{cid}"' in page
    for fid in ("panel", "tile_a", "flow", "tiles"):
        assert f'id="item-{fid}"' in page
    assert "Not checked yet." not in page and "checked by" not in page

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

    # the Record
    rec = json.loads(f["record"].read_text())
    assert res["record"] == str(f["record"]) and rec["argv"] == ["cartoagent", "report", "export"]
    assert rec["params"]["problems"] == [] and "draft" not in rec["params"] and "pending" not in rec["params"]
    assert rec["inputs"]["claims"] == "summary/claims.yaml"
    assert rec["inputs"]["collected"]["file"] == "cache/summary/summary.collected.json"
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


def test_a_warning_still_writes_the_report_and_strict_exits_4_after_it(fx, stub):
    from cartoagent.report import export as E
    f = files(fx)
    first = export(fx)
    assert first["problems"] == []
    # what an earlier version left: a Draft report with its Record, the pending file, the record of re-checks
    f["old_draft"].write_text("<html>an old Draft report</html>")
    f["old_draft_record"].write_text("{}")
    f["old_pending"].write_text("{}")
    left = fx.summary / shapes.OLD_CHECKED_FILE
    left.write_text("this is not even JSON: nothing reads it")

    stub.found = [F_NOTEBOOK, F_ITEM]
    res = export(fx)
    # the page is the Report: same file, same Record, a round, and no Draft anywhere
    assert res["html"] == str(f["html"]) and res["record"] == str(f["record"])
    assert [p["what"] for p in res["problems"]] == [F_NOTEBOOK["what"], F_ITEM["what"]]
    assert not f["old_draft"].exists() and not f["old_draft_record"].exists() and not f["old_pending"].exists()
    assert left.read_text() == "this is not even JSON: nothing reads it"       # ignored, and left alone
    page = links_stay_inside(fx, f["html"])
    body = page.split("</style>", 1)[1]
    assert "<title>toy: findings</title>" in page and "DRAFT" not in body and "Do not quote" not in body
    assert 'data-draft' not in page and "Newer results exist" not in page
    # the warnings are first in the list of the result, and in the warnings block at the top of the page
    assert res["warnings"][:2] == res["problem_lines"] == res["check_warnings"][:2]
    assert res["problem_lines"][0].endswith('It stands behind Claim 2 "Red is rarer in tile b".') or \
        "It stands behind Claim 2" in res["problem_lines"][0]
    warns = page[page.index('<div class="warns"'):page.index('<section id="claims">')]
    assert "is out of date; run <code>cartoagent notebook run common/03-flow/notebooks/03-flow.ipynb --runbook toy" \
        in warns
    assert "run <code>cartoagent figures verify 01-panel --runbook toy</code>" in warns
    rec = json.loads(f["record"].read_text())
    assert rec["params"]["problems"] == [{k: p[k] for k in ("kind", "what", "now", "claims")}
                                         for p in (F_NOTEBOOK, F_ITEM)]
    assert rec["notes"]["warnings"][:2] == res["problem_lines"]
    out = E.lines(res)
    assert f"Report written: {f['html']}" in out
    assert any(line.strip().startswith("2 of the warnings above say that something behind the Report is not in "
                                       "order") for line in out)
    counted = E.warning_summary(res["warnings"], check=res["check_warnings"], names=res["names"], runbook="toy")
    assert counted[0].startswith("4 check warnings") and counted[1] == "  - " + res["problem_lines"][0]
    # the page is no stray result for the status
    assert not [r for r in status.judge(fx.root)["results"] if r["category"] == "no-notebook"]

    # --strict: exit code 4 after everything was written; the notice about the old report.yaml is not its text
    f["old_spec"].write_text("title: an old file that is not read\n")
    f["html"].unlink()
    with pytest.raises(errors.UserFixableError) as strict:
        export(fx, strict=True)
    text = str(strict.value)
    assert text.startswith(f"Report written: {f['html']}\n2 things behind it are not in order:")
    assert "is still there" not in text and "--strict: the page was written" in text
    assert f["html"].is_file() and json.loads(f["record"].read_text())["params"]["problems"]
    f["old_spec"].unlink()
    # with nothing to warn about, --strict changes nothing (the other check warnings do not count)
    stub.found = []
    plain = export(fx, strict=True)
    assert plain["problems"] == [] and plain["warnings"]

    # a second round: the claims were changed, the export says what changed and the page shows it
    words = yaml.safe_load(fx.claims.read_text())
    words["round"] = 2
    words["claims"][1]["status"] = "supported"
    words["claims"][1]["statement"] += " It is about half."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    second = export(fx)
    assert second["round"] == 2 and second["previous_round"] == 1 and second["diff_changes"] == 2
    assert [line.split(": ", 1)[1] for line in second["what_changed"]] == [
        "status partial -> supported", "the statement was reworded"]
    assert all(line.startswith("  - Claim 2 ") for line in second["what_changed"])
    page = f["html"].read_text()
    changes = section(page, "changes")
    assert "Compared with round 1" in changes and "Status changes" in changes and "Edited statements" in changes
    assert "<ins>" in changes and "status was Partial" in page
    assert sorted(p.name for p in f["history"].iterdir()) == ["round-001.json", "round-001.spec.yaml",
                                                              "round-002.json", "round-002.spec.yaml"]
    assert (f["history"] / "round-002.spec.yaml").read_bytes() == fx.claims.read_bytes()
    said = E.lines(second)
    assert said[0] == "What changed since round 1:" and said[1:3] == second["what_changed"]
    # the figures a script drew are named before the result, which stays last
    assert second["script_figures"] and said[3] == "Warning: " + second["script_figures"][0]
    said = said[3 + len(second["script_figures"]):]
    assert said[:2] == ["", f"Report written: {f['html']}"]
    assert said[2].strip().startswith(f"round 2 (previous round kept at {f['history'] / 'round-001.json'}; ")


def test_a_picture_the_export_did_not_write_is_left_as_it_is(fx, stub):
    f = files(fx)
    copy = fx.summary / S.COPY
    copy.write_bytes(b"my own picture")
    res = export(fx)
    assert res["copies"] == [] and copy.read_bytes() == b"my own picture"
    (said,) = [w for w in res["warnings"] if S.COPY in w]
    assert "left as it is" in said and "report export" in said
    rec = json.loads(f["record"].read_text())
    assert rec["inputs"]["copies"] == [] and not any(o.endswith(S.COPY) for o in rec["outputs"])
    assert export(fx)["copies"] == [] and copy.read_bytes() == b"my own picture"       # also the next time
    # moved away: the copy is written, and from then on the export keeps it up to date, also when the export
    # has something to warn about
    copy.unlink()
    stub.found = [F_NOTEBOOK]
    res = export(fx)
    assert res["copies"] == [str(copy)] and copy.read_bytes() != b"my own picture"
    assert [r["copy"] for r in json.loads(f["record"].read_text())["inputs"]["copies"]] == [S.COPY]
    assert export(fx)["copies"] == []
    # a copy `report image` wrote (its Record is beside it) is the tool's own, and is written again
    other = S.fixture_summary(fx.root.parent / "other")
    theirs = other.summary / S.COPY
    theirs.write_bytes(b"written by report image")
    (other.summary / "tile-a.image.provenance.json").write_text("{}")
    assert export(other)["copies"] == [str(theirs)]


def test_a_report_at_another_place_has_its_record_and_rounds_beside_it(fx, stub):
    f = files(fx)
    page = fx.summary / "results" / "page.html"
    page.with_name("page.draft.html").write_text("<html>a Draft an earlier version left beside it</html>")
    stub.found = [F_NOTEBOOK]
    res = export(fx, out=page)
    assert res["html"] == str(page) and "cartoagent report" in page.read_text()[:400]
    assert res["record"] == str(page.with_name("page.report.provenance.json"))
    assert not page.with_name("page.draft.html").exists() and not f["html"].exists()
    assert all(str(page.parent) in p for p in res["history_files"]) and res["history_files"]
    with pytest.raises(errors.UserFixableError, match="must end in .html"):
        export(fx, out=fx.summary / "results" / "page.txt")


def test_a_missing_number_is_a_warning_and_the_status_does_not_call_the_run_clean(fx, stub):
    from cartoagent.report import export as E
    stub.found = None                                                    # the real `changes.problems`
    f = files(fx)
    table = fx.root / S.FLOW_TABLE
    table.write_text(table.read_text().replace("\na\t", "\nz\t"))          # the row of share_a is gone
    # `report check` on this route: the notebook runs, no page
    checked = export(fx, write_page=False)
    assert checked["html"] is None and [p["kind"] for p in checked["problems"]].count("number-gone") == 1
    assert not f["html"].exists() and not f["old_draft"].exists() and not f["old_pending"].exists()
    assert not f["record"].exists() and not f["history"].exists() and not (fx.summary / S.COPY).exists()
    assert not f["sources"].exists() and "sources" not in checked            # a check writes no facts file
    assert E.result_lines(checked) == []

    res = export(fx)
    from cartoagent import pages
    from cartoagent.report import collect
    gone_number, = pages.entries_of(pages.read_sources(fx.root), id="share_a")
    assert (gone_number["file"], gone_number["row"], gone_number["column"]) == (S.FLOW_TABLE, collect.ROW_NOT_FOUND,
                                                                                "share")
    # the page is the Report, with MISSING where the number would be and the warning at its top
    assert res["html"] == str(f["html"]) and len(res["errors"]) == 1
    assert res["errors"][0].startswith("number share_a: row filter")
    gone = [x for x in res["problems"] if x["kind"] == "number-gone"]
    assert [x["what"] for x in gone] == ["share_a"] and shapes.finding_problems(gone[0]) == []
    assert "c_red" in gone[0]["claims"]
    assert f["html"].is_file() and f["history"].is_dir() and not f["old_draft"].exists()
    page = links_stay_inside(fx, f["html"])
    assert "MISSING" in page and "DRAFT" not in page.split("</style>", 1)[1]
    warns = page[page.index('<div class="warns"'):page.index('<section id="claims">')]
    assert "could not be read" in warns and "the page shows MISSING for it" in warns
    assert "Point its cell at the right table, row and column, or reword what quotes it" in warns
    line, = [w for w in res["problem_lines"] if "could not be read" in w]
    assert line.startswith("The number ") and "It stands behind Claim 2" in line
    # the table was changed by hand after its notebook made it: one more warning, with the command
    by_hand = [x for x in res["problems"] if x["kind"] == "not-clean" and x["what"] == S.FLOW_TABLE]
    assert by_hand and "was changed by hand after its notebook made it" in by_hand[0]["message"]
    # the other cells ran: every claim and figure is there
    c = json.loads(f["collected"].read_text())
    assert c["clean"] is True and c["claims"] == ["c_size", "c_red", "c_names"] and c["lead"] is True
    assert c["numbers"]["share_a"]["display"] == "MISSING" and len(c["errors"]) == 1
    # the status does not report the Report notebook as run clean after this run
    judged, row = report_row(fx)
    assert row["run_clean"] is False and row["out_of_date"] is True
    assert REPORT_NB in judged["out_of_date"] and judged["clean"] is False
    assert shapes.ENV_COLLECT not in __import__("os").environ
    with pytest.raises(errors.UserFixableError, match="--strict: the page was written"):
        export(fx, strict=True)


def test_a_notebook_that_was_never_run_writes_no_page_at_all(fx, stub):
    """No page: it would rest on results no notebook made. The Report notebook is not run either. A notebook
    that ran and is out of date is only a warning, and the Report is written."""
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
    for name in ("html", "record", "collected", "sources"):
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
    assert not f["html"].exists()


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
    for name in ("html", "record", "collected"):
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
    assert first["problems"] == [] and (fx.root / "index.html").is_file()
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
    assert third["problems"] == [] and not report_cell.behind(fx.root)
    assert re.search(r"Tile a is \d+ pixels wide\.", fx.notebook.read_text())
    assert _sha_in_record(third, nb_rel) == tools.sha256_file(fx.notebook)
    assert status.judge(fx.root)["clean"] is True          # a note is no part of what the status compares


def test_the_front_page_shows_the_words_of_the_report_until_the_next_export(fx, stub, monkeypatch):
    """After a claim is reworded, the Front page still says what the Report says (the words and the numbers of
    one export, never new words beside old numbers); the next export writes both again, with no step between."""
    from cartoagent.pages import front_page
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    export(fx)
    said = re.sub(r"<[^>]+>", "", front_page.page(fx.root).split('<section id="findings">')[1].split("</section>")[0])
    words = yaml.safe_load(fx.claims.read_text())
    words["claims"][0]["statement"] = "REWORDED. " + words["claims"][0]["statement"]
    words["claims"][0]["status"] = "open"
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    before = re.sub(r"<[^>]+>", "", front_page.page(fx.root).split('<section id="findings">')[1].split("</section>")[0])
    assert before == said and "REWORDED" not in before
    res = export(fx)
    assert res["html"] == str(files(fx)["html"]) and not files(fx)["old_draft"].exists()
    front = (fx.root / "index.html").read_text()
    after = re.sub(r"<[^>]+>", "", front.split('<section id="findings">')[1].split("</section>")[0])
    assert "REWORDED" in after and "REWORDED" in files(fx)["html"].read_text()
    assert "Draft" not in after and "The Report has the figures and the evidence for each finding." in after
    # the fixture names its round (`round: 1`), so this export wrote the same round again: what changed is said
    # against that round as the export before left it
    assert res["previous_round"] is None and res["round"] == 1 and res["changed_since"] == "the last export"
    assert [line.split(": ", 1)[1] for line in res["what_changed"]] == ["status supported -> open",
                                                                         "the statement was reworded"]
    from cartoagent.report import export as E
    assert "What changed since the last export:" in E.lines(res)
    again = export(fx)
    assert again["what_changed"] == [] and not [x for x in E.lines(again) if x.startswith("What changed")]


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


def test_an_export_draws_the_optional_parts_and_fills_the_introduction_from_the_runbook(fx, stub):
    words = S.with_page_parts(S.claims_dict())
    del words["introduction"]["question"], words["introduction"]["approach"]
    words["steps"] = [{"notebook": "common/01-tiles/notebooks/01-tiles.ipynb",
                       "result": "Two tiles of {{num:size_a}} pixels."},
                      {"notebook": "common/03-flow/notebooks/03-flow.ipynb"}]
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    meta = yaml.safe_load((fx.root / "runbook.yaml").read_text())
    meta["prompt"] = {"summary": ["Are the two tiles the same size?"]}
    (fx.root / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    res = export(fx)
    assert res["problems"] == [] and res["errors"] == []
    assert not [w for w in res["warnings"] if w.startswith(spec.AUTHOR_NOTE + ": the page")]   # nothing to advise
    page = files(fx)["html"].read_text(encoding="utf-8")
    main = page[page.index("<main>"):page.index("</main>")]
    assert re.findall(r'<section id="([^"]+)"', main) == [
        "summary", "introduction", "claims", "sec-1", "gallery", "tables", "limits", "questions", "changes",
        "commands", "provenance"]
    intro = section(main, "introduction")
    assert "<li>Are the two tiles the same size?</li>" in intro                 # the summary of the saved prompt
    assert re.search(r'<ol><li>Two tiles of <a class="num"[^>]*>24</a> pixels.</li></ol>', intro)     # the steps
    assert '<a href="#claim-c_size">Finding 1</a>' in intro and "Terms used on this page" in intro
    assert 'class="label kicker"' in main and 'class="counts"' in main and 'class="strength-key"' in main
    assert re.search(r'<figure class="plate[^>]*>.*?data-open="panel".*?class="crop"', main, re.S)
    assert '<div class="prompt"><code id="qp-q1">Draw a third tile' in main
    # the figure a claim shows counts as quoted by it (summary/sources.json)
    src = json.loads(files(fx)["sources"].read_text(encoding="utf-8"))
    tile = next(r for r in src["entries"] if r.get("id") == "tile_a")
    assert "c_red" in tile["claims"]


def test_the_note_about_untested_code_points_at_a_part_that_is_on_the_page():
    from cartoagent.report import export as E
    notes = E.page_notes({"notebooks": [{"notebook": "common/05-x/notebooks/05-x.ipynb", "free_cells": [3]},
                                        {"notebook": "common/06-y/notebooks/06-y.ipynb", "free_cells": [1, 2]}]})
    assert notes == [
        'common/05-x/notebooks/05-x.ipynb has 1 cell of code that is not a cartoagent command; that code is not '
        'tested (see "Notebooks, in the order of a run" below).',
        'common/06-y/notebooks/06-y.ipynb has 2 cells of code that is not a cartoagent command; that code is not '
        'tested (see "Notebooks, in the order of a run" below).']
