"""One walk through the Report route, with real sessions and the real commands, on the small Runbook of
tests/helpers/summary.py. Nothing is replaced by a stand-in. Needs the notebook extra. No network, no Dataset.

The walk (`test_the_walk_...`):

  1. the Runbook on the old route (summary/report.yaml and the stand-in notebook), its notebooks run for real;
     the old page is built;
  2. `report convert`, `report export`: the Report at once, with nothing to approve (ADR 0024);
  3. the Report is compared with the old page in code: the numbers and where they are read, the round
     snapshot, the words of the page, the embedded images pixel by pixel, the flow and the tables;
  4. each kind of change is made the way it really happens (a cell of an upstream notebook is edited, the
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
"""

import base64
import hashlib
import io
import json
import re
from html.parser import HTMLParser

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


# ------------------------------------------------------------------------------------------------ reading a page

LEFT_OUT_SECTIONS = ("commands", "provenance")           # the Commands part and the Records part
# the notebook behind a figure and the control that copies its path; the note under
# "The command this step ran"; the line that says where the words of the claims are kept
# the check warnings by kind; the line that stays in view over a table
LEFT_OUT_CLASSES = ("madeby", "copybtn", "hownote", "claims-kept", "warns", "tbl-from")
VOID = {"meta", "img", "input", "br", "hr", "link"}
# words the Report says differently from the page of the old route (old: new); the rest must be the same
RENAMED = {
    "Gallery": "Figures",
    "Display items": "Figures",
    "How it was made": "The command this step ran",
    "Numbers in the claims link to their source row, which is highlighted.":
        "Click a number in the text to see the table row it comes from. A cell the text cites is underlined and "
        "rounded as in the text; hover over it for the full value.",
    "Commands": "Notebooks",                 # in the top bar; the part itself is left out above
}
# words of the old route that the Report does not say in its header: it says them once, under Provenance
DROPPED = {"Local file; not published"}
_TIME = re.compile(r"^(made |Date )?(\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?)$")
_ITEM_MARK = re.compile(r"^display item (\S+: \w[\w ]*?)(?: (\d{4}-\d\d-\d\d))?$")
_WARNING = re.compile(r"^\d+ check warnings?$|^item \S+: \S+ is not a display item; ")


def same_words(words):
    """The words of a page of the old route as the Report says them: the renamed headings, and a date or a time
    as people write it ("15 Nov 2026, 22:47"). The check warnings are left out: the Report lists them by kind
    (`Page.left["warns"]`)."""
    from cartoagent.report.render import plain_time
    out = [_TIME.sub(lambda m: (m.group(1) or "") + plain_time(m.group(2)), RENAMED.get(w, w))
           for w in words if not _WARNING.match(w) and w not in DROPPED]
    # the mark of a Display item: the word as the pages write it, and its date as the other dates of the page
    return [_ITEM_MARK.sub(lambda m: f"Display item {m.group(1)}"
                           + (f" {plain_time(m.group(2))}" if m.group(2) else ""), w) for w in out]


class Page(HTMLParser):
    """A Report page taken apart: the visible words outside the parts that are meant to differ between the old
    route and the new one, those parts on their own, the anchors, the embedded images, the JSON blocks and the
    tables."""

    def __init__(self, text):
        super().__init__()
        self.stack = []                                   # (tag, left-out part or None, id)
        self.words, self.anchors = [], set()
        self.left = {k: [] for k in LEFT_OUT_SECTIONS + LEFT_OUT_CLASSES}
        self.built, self.how, self.marks = [], 0, []
        self.images, self.json_text, self.tables = {}, {}, {}
        self._table = None
        self.feed(text)
        self.close()

    def _part(self):
        return next((part for _, part, _ in reversed(self.stack) if part), None)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        part = None
        if tag == "section" and a.get("id") in LEFT_OUT_SECTIONS:
            part = a["id"]
        else:
            part = next((c for c in classes if c in LEFT_OUT_CLASSES), None)
        if a.get("id") and not part and not self._part():
            self.anchors.add(a["id"])
        if tag == "img" and str(a.get("id") or "").startswith("img-"):
            self.images[a["id"]] = a.get("src")
        if tag == "details" and "how" in classes:
            self.how += 1
        if tag == "table" and a.get("id") and not self._part():
            self._table = self.tables.setdefault(a["id"], [])
        elif tag == "tr" and self._table is not None:
            self._table.append([])
        elif tag in ("td", "th") and self._table:
            self._table[-1].append("")
        if tag == "script" and a.get("type") == "application/json":
            self.json_text[a.get("id")] = ""
        if tag not in VOID:
            mark = a.get("id") if tag == "script" else ("ditem" if "ditem" in classes else None)
            if tag == "td" and "cited" in classes and a.get("data-v"):
                mark = ("full", a["data-v"])              # a cited cell shows fewer digits; its full value counts
            self.stack.append((tag, part, mark))

    def handle_endtag(self, tag):
        if tag == "table":
            self._table = None
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "script":
            if self.stack[-1][2] in self.json_text:
                self.json_text[self.stack[-1][2]] += data
            return
        if any(tag == "style" for tag, _, _ in self.stack):
            return
        text = " ".join(data.split())
        if not text:
            return
        if isinstance(self.stack[-1][2], tuple) if self.stack else False:
            text = self.stack[-1][2][1]
        if self._table and self._table[-1] and self.stack[-1][0] in ("td", "th"):
            self._table[-1][-1] += text
        part = self._part()
        if part:
            self.left[part].append(text)
        elif text.startswith("Built "):
            self.built.append(text)                       # the build line: the time differs
        else:
            self.words.append(text)
            if self.stack and self.stack[-1][2] == "ditem":
                self.marks.append(text)

    def data(self, block_id):
        return json.loads(self.json_text[block_id])

    def pixels(self, image_id):
        """(size, the decoded pixels) of an embedded image."""
        from PIL import Image
        head, _, body = self.images[image_id].partition(",")
        assert head.startswith("data:image/") and head.endswith(";base64"), head
        with Image.open(io.BytesIO(base64.b64decode(body))) as im:
            im = im.convert("RGBA")
            return im.size, im.tobytes()


# ------------------------------------------------------------------------------------------------ the walk

def test_the_walk_from_the_old_route_to_the_report_and_through_each_change(personal, run):
    from cartoagent import report as R
    from cartoagent.report import collect
    from cartoagent.report import history as H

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
    old_spec, old_numbers, old_problems = R.check(old.spec)
    assert old_problems.errors == []
    old_snapshot = H.snapshot(old_spec, old_numbers, 1, S.DATE)
    old_built = S.build_old_route(old)
    old_page = Page((old.summary / "report.html").read_text(encoding="utf-8"))
    old_round = json.loads((old.summary / "report" / "history" / "round-001.json").read_text(encoding="utf-8"))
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
    new_page = Page(f["html"].read_text(encoding="utf-8"))

    # ---- 3. the Report is the page the old route made
    # check 1: the numbers, their displayed text, and the table, row and column each is read from
    new_check, _ = ok(run("report", "check", "--numbers", *AT))
    assert new_check["numbers"] == old_check["numbers"]
    assert all(n["source"] and n["source"]["tsv"] == S.NUMBERS[n["id"]][0] for n in new_check["numbers"])
    # check 2: the findings as a round snapshot
    new_spec, new_numbers, new_problems = collect.to_spec(root)
    assert new_problems.errors == []
    assert H.snapshot(new_spec, new_numbers, 1, S.DATE) == old_snapshot
    new_round = json.loads((f["history"] / "round-001.json").read_text(encoding="utf-8"))
    assert new_round == old_round
    assert (f["history"] / "round-001.spec.yaml").read_bytes() == f["claims"].read_bytes()
    # check 3: the words of the page, without the parts that are meant to differ
    assert new_page.words == same_words(old_page.words)
    # a cell the text cites has a place of its own on the Report; the page of the old route has none
    assert {a for a in new_page.anchors if not a.startswith("cell-")} == old_page.anchors
    # the page of the old route says when it was built in its header; the Report says it once, under Provenance
    assert len(old_page.built) == 1 and new_page.built == []
    new_text = f["html"].read_text(encoding="utf-8")
    assert "<tr><th>Built</th><td><code>" in new_text and "<span>Built" not in new_text
    assert new_page.how == old_page.how == 3                             # "How it was made": one per image
    assert new_page.marks == same_words(old_page.marks) and len(new_page.marks) == 1
    assert new_page.marks[0].startswith("Display item 01-panel: verified ") and "-" not in new_page.marks[0][-11:]
    assert "01-panel" in new_page.marks[0] and "verified" in new_page.marks[0]
    not_item = [w for w in old_built["warnings"] if "is not a display item" in w]
    assert len(not_item) == 2 and [w for w in new_export["warnings"] if "is not a display item" in w] == not_item
    assert not any("draft names" in w for w in new_export["warnings"])
    # the Report says them once, as one kind, with the two figures in a folded list
    warns = " ".join(new_page.left["warns"])
    assert warns.startswith("2 check warnings 2 figures are not Display items.")
    assert all(w.split(": ", 1)[1].split(" is not")[0] in warns for w in not_item)
    assert sum(1 for w in old_page.words if _WARNING.match(w)) == 3      # the count and the two lines
    # ... and those parts on their own
    assert old_page.left["madeby"] == []
    assert 'class="checked"' not in new_text and "checked by" not in new_text
    not_checked = "Rebuilt by its notebook; not pixel-checked."         # said of a figure that is no display item
    # the cell of each step follows its notebook, as plain text (", cell 3")
    cells = [w for w in new_page.left["madeby"] if re.fullmatch(r", cell \d+", w)]
    assert len(cells) == 5
    assert [w for w in new_page.left["madeby"] if w not in cells] == ["made by", PANEL_NB, "made by", TILES_NB, not_checked,
                                       "made by", FLOW_NB, not_checked,  # panel, tile_a, flow, then the two tables
                                       "made by", TILES_NB, "made by", FLOW_NB]
    commands = new_page.left["commands"]
    listed = [TILES_NB, "common/02-loose/notebooks/02-loose.ipynb", FLOW_NB, PANEL_NB, REPORT_NB]
    # the notebooks, in run order, each with the line that opens it
    assert [w for w in commands if w.startswith("cartoagent notebook open ")] == [
        f"cartoagent notebook open {nb}" for nb in listed]
    assert "README.md" in old_page.left["commands"] and "README.md" not in commands
    records = " ".join(new_page.left["provenance"])
    assert all(r in records for r in (S.TILES_RECORD, S.FLOW_RECORD, S.PANEL_RECORD))
    # check 4: the embedded images, pixel by pixel
    assert set(new_page.images) == set(old_page.images) == {"img-panel", "img-tile_a", "img-flow"}
    for image_id in old_page.images:
        assert new_page.pixels(image_id) == old_page.pixels(image_id), image_id
    # check 5: the flow handed to the page, and the tables
    assert new_page.data("sk-flow") == old_page.data("sk-flow")
    assert len(new_page.data("sk-flow")["links"]) == 2
    items_new, items_old = new_page.data("report-data")["items"], old_page.data("report-data")["items"]
    assert list(items_new) == list(items_old) == ["panel", "tile_a", "flow"]
    for item_id in items_old:                                           # all but the link, which is relative to the page
        new, was = dict(items_new[item_id]), dict(items_old[item_id])
        # the Report shows the notebook and the command below the caption, so they are part of the caption there
        caption, mark, origin = new["caption_html"].partition('<div class="origin">')
        assert mark and "made by" in origin and new["how"] is None
        if was["how"]:
            assert was["how"].split(" --")[0] in origin, item_id
        new["caption_html"] = caption
        assert {k: v for k, v in new.items() if k not in ("orig", "how")} == \
               {k: v for k, v in was.items() if k not in ("orig", "how")}, item_id
    assert new_page.tables == old_page.tables
    assert set(new_page.tables) == {"tbl-tiles", "tbl-src-common-03-flow-results-flow-shares-tsv"}
    assert new_page.tables["tbl-tiles"][0] == ["#"] + S.TABLE_COLUMNS and len(new_page.tables["tbl-tiles"]) == 3

    # ---- 4. a Judgement cell: report.yaml could not name the names table, so the converter wrote none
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
