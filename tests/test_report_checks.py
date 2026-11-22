"""The three checks of cartoagent.report.spec that both routes call: check_typed_percentages (one text),
check_draft_names (one image and its Records) and check_display_item (one image a page shows). `check_spec`
calls the same functions, so the warnings of `report check` are the ones it printed before the checks could be
called one at a time: the functions `_before_*` below are that earlier code, kept here word for word to compare
with. The page of the fixture still equals the saved page."""

import json
import re
from pathlib import Path

import pytest
import yaml

from cartoagent import items as I
from cartoagent import report as R
from cartoagent.report import spec as SP
from helpers import notebooks as NB
from helpers import summary as S

NOT_AN_ITEM = ("item {id}: {path} is not a display item; make it one with `cartoagent figures add "
               "<its source image>` so that it can be rebuilt without an agent")
AS_BUILT = [NOT_AN_ITEM.format(id="tile_a", path=NB.TILE_A), NOT_AN_ITEM.format(id="flow", path=S.FLOW_PNG)]
PCT = "{where}: typed percentage(s) {hits}; if a result, cite it as {{{{num:<id>}}}} from a TSV row"
DRAFT = 'item {id}: drawn with draft names ({record}) but its caption does not say "draft names"'


# ------------------------------------------------------------------ the code as it was before

def _before_typed_percentages(spec, pr):
    fields = [("summary", spec.summary)] + [(f"claim {c['id']}.statement", c.get("statement")) for c in spec.claims] \
        + [(f"question {q['id']}", q.get("text")) for q in spec.questions]
    for where, text in fields:
        t = re.sub(r"`[^`]*`", "", SP.REF_RE.sub("", str(text or "")))
        hits = SP._TYPED_PCT.findall(t)
        if hits:
            pr.warn(f"{where}: typed percentage(s) {', '.join(dict.fromkeys(h.replace(' ', '') for h in hits))}; "
                    "if a result, cite it as {{num:<id>}} from a TSV row")


def _before_draft_names(spec, pr):
    for it in spec.items:
        if it.get("kind") != "image":
            continue
        text = f"{it.get('title') or ''} {it.get('caption') or ''}".lower()
        if "draft names" in text:
            continue
        for f in SP._item_provenance(spec, it):
            try:
                prov = json.loads(Path(f).read_text())
            except (OSError, ValueError):
                continue
            if isinstance(prov, dict) and SP._used_draft_names(prov):
                pr.warn(f"item {it['id']}: drawn with draft names ({Path(f).name}) but its caption does not say "
                        "\"draft names\"")
                break


def _before_display_items(spec, pr):
    base = Path(spec.base)
    if not (base / "runbook.yaml").is_file():
        return
    items = I.list_items(base)
    for it in spec.items:
        img = it.get("path") if it.get("kind") == "image" else it.get("png")
        if not img:
            continue
        p = spec.resolve(img)
        if not p.is_file():
            continue
        d = I.item_for_image(base, p, items)
        if d is None:
            pr.warn(f"item {it['id']}: {img} is not a display item; make it one with `cartoagent figures add "
                    "<its source image>` so that it can be rebuilt without an agent")
        elif not I.image_matches(d, p):
            if d.get("format_version") == 2:
                how = (f"compare the two (`cartoagent figures verify {d['name']}`), then take the new image "
                       f"(`cartoagent figures accept {d['name']}`)")
            else:
                how = (f"add it again (`{I._cmd('remove', d)}`, then `cartoagent figures add "
                       f"{(d.get('source') or {}).get('image')} --name {d['name']}`)")
            pr.warn(f"item {it['id']}: {img} was drawn again after it became display item {d['name']}, so the "
                    f"item keeps an older image; {how} or restore the image")
        elif d.get("status") != "verified":
            pr.warn(f"item {it['id']}: display item {d['name']} is {d.get('status', 'unchecked')} "
                    f"(`{I._cmd('verify', d)}`)")


def before(spec):
    pr = SP.Problems()
    _before_typed_percentages(spec, pr)
    _before_draft_names(spec, pr)
    _before_display_items(spec, pr)
    return pr.warnings


def checked(fx):
    """`report check` of the fixture's spec: (spec, warnings)."""
    spec, _, pr = R.check(fx.spec)
    assert pr.errors == []
    return spec, pr.warnings


def rewrite(fx, change):
    d = S.spec_dict()
    change(d)
    fx.spec.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True))


def draft_record(fx, rel, how="note"):
    """Make the Record `rel` say that draft names were used."""
    p = fx.root / rel
    rec = json.loads(p.read_text())
    if how == "note":
        rec.setdefault("params", {})["names_note"] = "draft names"
    else:
        rec["names"] = {"kid": {"t12-f48": {"draft_used": 3}}}
    p.write_text(json.dumps(rec, indent=2) + "\n")
    return p


# ------------------------------------------------------------------ the fixture, as built

def test_report_check_of_the_fixture_warns_as_before(tmp_path):
    fx = S.fixture_spec(tmp_path)
    spec, warnings = checked(fx)
    assert warnings == AS_BUILT
    assert warnings == before(spec)


def test_page_of_the_fixture_is_the_saved_page(tmp_path):
    res = S.build_old_route(S.fixture_spec(tmp_path))
    assert res["errors"] == [] and res["warnings"][:2] == AS_BUILT
    assert res["out"].read_bytes() == S.SAVED_PAGE.read_bytes()


def test_report_check_command_prints_the_same_warnings(tmp_path, capsys):
    from cartoagent import cli
    fx = S.fixture_spec(tmp_path)
    code, res = cli.invoke(["--json", "report", "check", str(fx.spec)])
    assert code == 0, res
    assert (res.get("result") or res)["warnings"] == AS_BUILT
    printed = [line.split("\t", 1)[1] for line in capsys.readouterr().err.splitlines() if line.startswith("WARNING\t")]
    assert printed == AS_BUILT


# ------------------------------------------------------------------ every warning at once

def test_every_warning_is_the_same_as_before(tmp_path):
    fx = S.fixture_spec(tmp_path)

    def change(d):
        d["summary"] = "Tile a carries 45 % of the red signal, 45% in all, and `10%` in code; {{num:share_a}}."
        d["claims"][0]["statement"] = "A share of 12.5% and 3%."
        d["claims"][0]["interpretation"] = "An interpretation with 77% is not looked at."
        d["questions"] = [{"text": "Is 5% enough?", "claim": "c_red"}]
        d["items"][1]["provenance"] = S.TILES_RECORD
    rewrite(fx, change)
    draft_record(fx, S.TILES_RECORD)
    draft_record(fx, S.PANEL_RECORD, how="layers")
    item = json.loads((fx.root / S.PANEL_ITEM).read_text())
    item["status"] = "unchecked"
    (fx.root / S.PANEL_ITEM).write_text(json.dumps(item, indent=2) + "\n")

    spec, warnings = checked(fx)
    assert warnings == [
        PCT.format(where="summary", hits="45%"),
        PCT.format(where="claim c_size.statement", hits="12.5%, 3%"),
        PCT.format(where="question q1", hits="5%"),
        DRAFT.format(id="panel", record=Path(S.PANEL_RECORD).name),
        DRAFT.format(id="tile_a", record=Path(S.TILES_RECORD).name),
        "item panel: display item 01-panel is unchecked (`cartoagent figures verify 01-panel`)",
        AS_BUILT[0], AS_BUILT[1],
    ]
    assert warnings == before(spec)


def test_caption_that_says_draft_names_is_not_warned(tmp_path):
    fx = S.fixture_spec(tmp_path)

    def change(d):
        d["items"][0]["caption"] = "Both tiles (Draft names)."
        d["items"][1]["title"] = "Tile a, draft names"
        d["items"][1]["provenance"] = S.TILES_RECORD
    rewrite(fx, change)
    draft_record(fx, S.TILES_RECORD)
    draft_record(fx, S.PANEL_RECORD)
    spec, warnings = checked(fx)
    assert warnings == AS_BUILT == before(spec)


@pytest.mark.parametrize("version", [2, 1])
def test_image_drawn_again_is_the_same_as_before(tmp_path, monkeypatch, version):
    fx = S.fixture_spec(tmp_path)
    item = json.loads((fx.root / S.PANEL_ITEM).read_text())
    item["format_version"] = version
    if version == 1:
        item["source"] = {"image": "results/old.png", "runbook": "toy"}
    monkeypatch.setattr(I, "list_items", lambda root, unreadable=None: [dict(item, folder=str(fx.root / "items/01-panel"))])
    monkeypatch.setattr(I, "image_matches", lambda d, p: False)
    spec, warnings = checked(fx)
    assert warnings == before(spec)
    start = f"item panel: {NB.PANEL_PNG} was drawn again after it became display item 01-panel, so the item " \
            "keeps an older image; "
    if version == 2:
        how = ("compare the two (`cartoagent figures verify 01-panel`), then take the new image "
               "(`cartoagent figures accept 01-panel`)")
    else:
        how = ("add it again (`cartoagent figures remove 01-panel --runbook toy`, then `cartoagent figures add "
               "results/old.png --name 01-panel`)")
    assert warnings[0] == start + how + " or restore the image"
    assert warnings[1:] == AS_BUILT


def test_no_display_item_warning_outside_a_runbook(tmp_path):
    fx = S.fixture_spec(tmp_path)
    (fx.root / "runbook.yaml").unlink()
    spec, warnings = checked(fx)
    assert warnings == [] == before(spec)
    assert SP.check_display_item(fx.root, "tile_a", fx.root / NB.TILE_A) == []


# ------------------------------------------------------------------ one text

@pytest.mark.parametrize("text, hits", [
    ("A share of 45%.", "45%"),
    ("45 % here, 45% there and 3.5% more", "45%, 3.5%"),
    ("thresholds `10%` are code", None),
    ("cited {{num:share_a}} only", None),
    ("x1.5% and v2% are parts of words", None),
    ("", None),
    (None, None),
])
def test_typed_percentages_of_one_text(text, hits):
    got = SP.check_typed_percentages("claim c1.statement", text)
    assert got == ([PCT.format(where="claim c1.statement", hits=hits)] if hits else [])
    assert got == S.check_typed_percentages("claim c1.statement", text)


# ------------------------------------------------------------------ one image and its Records

def test_draft_names_of_one_image(tmp_path):
    fx = S.fixture_spec(tmp_path)
    plain = fx.root / S.FLOW_RECORD
    note = draft_record(fx, S.TILES_RECORD)
    layers = draft_record(fx, S.PANEL_RECORD, how="layers")
    broken = fx.root / "broken.provenance.json"
    broken.write_text("{not json")
    missing = fx.root / "none.provenance.json"
    assert SP.check_draft_names("fig", "T", "C", [plain]) == []
    assert SP.check_draft_names("fig", "T", "C", []) == [] == SP.check_draft_names("fig", None, None, None)
    assert SP.check_draft_names("fig", "T", "C", [note]) == [DRAFT.format(id="fig", record=note.name)]
    assert SP.check_draft_names("fig", None, None, [str(layers)]) == [DRAFT.format(id="fig", record=layers.name)]
    # the first Record that says so is named, once; unreadable Records are passed over
    assert SP.check_draft_names("fig", "T", "C", [broken, missing, plain, layers, note]) \
        == [DRAFT.format(id="fig", record=layers.name)]
    assert SP.check_draft_names("fig", "T", "drawn with Draft Names", [note]) == []
    assert SP.check_draft_names("fig", "draft names", None, [note]) == []
    for args in (("fig", "T", "C", [note]), ("fig", "T", "draft names", [note]), ("fig", "T", "C", [plain])):
        assert SP.check_draft_names(*args) == S.check_draft_names(*args)


# ------------------------------------------------------------------ one image a page shows

def test_display_item_of_one_image(tmp_path):
    fx = S.fixture_spec(tmp_path)
    root = fx.root
    assert SP.check_display_item(root, "panel", root / NB.PANEL_PNG) == []
    # the path printed is relative to the Runbook unless `shown` says otherwise
    assert SP.check_display_item(root, "tile_a", root / NB.TILE_A) == [AS_BUILT[0]]
    assert SP.check_display_item(str(root), "tile_a", str(root / NB.TILE_A), shown="../x/a.png") \
        == [NOT_AN_ITEM.format(id="tile_a", path="../x/a.png")]
    # an image that is not there, and a list of items given by the caller
    assert SP.check_display_item(root, "gone", root / "common/none.png") == []
    assert SP.check_display_item(root, "panel", root / NB.PANEL_PNG, items=[]) \
        == [NOT_AN_ITEM.format(id="panel", path=NB.PANEL_PNG)]
    assert SP.check_display_item(root, "tile_a", root / NB.TILE_A, items=I.list_items(root)) == [AS_BUILT[0]]
    item = json.loads((root / S.PANEL_ITEM).read_text())
    item["status"] = "differs"
    (root / S.PANEL_ITEM).write_text(json.dumps(item, indent=2) + "\n")
    assert SP.check_display_item(root, "panel", root / NB.PANEL_PNG) \
        == ["item panel: display item 01-panel is differs (`cartoagent figures verify 01-panel`)"]
    assert SP.check_display_item(root, "panel", root / NB.PANEL_PNG) \
        == S.check_display_item(root, "panel", root / NB.PANEL_PNG)
    assert SP.check_display_item(root, "tile_a", root / NB.TILE_A) \
        == S.check_display_item(root, "tile_a", root / NB.TILE_A)


def test_display_item_image_outside_the_runbook(tmp_path):
    fx = S.fixture_spec(tmp_path / "rb")
    out = tmp_path / "elsewhere.png"
    out.write_bytes((fx.root / NB.TILE_A).read_bytes())
    assert SP.check_display_item(fx.root, "x", out) == [NOT_AN_ITEM.format(id="x", path=str(out))]


# ------------------------------------------------------------------ a caption that leans on another figure

LEANS = ('note for the author: item {id}: its caption begins "{words}", which points to another figure; a figure '
         "can be opened alone, so say in the caption itself what it shows")


@pytest.mark.parametrize("caption, words", [
    ("As above, for tile b.", "As above"),
    ("as above but in grey", "as above"),
    ("As the panel before, zoomed in.", "As the"),
    ("  *As above*, with names.", "As above"),
    ("Tile a alone.", None),
    ("Shown as above the fold.", None),                   # only the beginning counts
    ("Aspect ratio kept.", None),
    ("As theory predicts, red is brighter.", None),       # "As the" as whole words only
    ("", None),
    (None, None),
])
def test_caption_of_one_item(caption, words):
    want = [LEANS.format(id="fig", words=words)] if words else []
    assert SP.check_caption_alone("fig", caption) == want


def test_caption_note_is_a_warning_for_the_author_and_nothing_else(tmp_path):
    fx = S.fixture_spec(tmp_path)
    as_built = checked(fx)[1]
    assert not [w for w in as_built if w.startswith(SP.AUTHOR_NOTE)]

    def lean(d):
        d["items"][1]["caption"] = "As above, for tile a alone."
        d["items"][3]["caption"] = "As the table of the tiles notebook."
    rewrite(fx, lean)
    spec, warnings = checked(fx)                           # no error: `checked` asserts it
    notes = [LEANS.format(id="tile_a", words="As above"), LEANS.format(id="tiles", words="As the")]
    # the notes come after every warning there was, and those are unchanged
    assert warnings == as_built + notes == before(spec) + notes


def test_caption_note_never_makes_a_draft(tmp_path):
    """On the Report route the note is listed with the check warnings of the page. A Draft comes only from a
    finding (`pending`), so the page is not a Draft, and nothing on it is marked."""
    from test_report_draft_render import page_of, pending
    fx = S.fixture_spec(tmp_path)
    rewrite(fx, lambda d: d["items"][1].update(caption="As above, for tile a alone."))
    note = LEANS.format(id="tile_a", words="As above")
    for switch in ({}, {"pending": pending()}):
        page = page_of(fx, switch)
        body = page.split("</style>", 1)[1]
        # with the two "not a display item" lines of the fixture, which are one kind; the note is a line of
        # its own, as it was written
        assert f'<p class="warn-one">{note.replace(chr(34), "&quot;")}</p>' in body
        assert "3 check warnings</span> of 2 kinds</p>" in body
        assert "DRAFT" not in body and 'class="draft-mark"' not in body and 'class="draft-banner"' not in body
        assert not page.startswith("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
                                   "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
                                   "<meta name=\"generator\" content=\"cartoagent report\">\n<title>DRAFT")
