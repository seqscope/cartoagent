"""The optional parts of the Report page: kicker, key counts, source line, introduction, terms, limits, and for
a claim a glance sentence, a strength, a figure at full width with its "look" line and a crop, and a next step
with a prompt to copy. The same keys in report.yaml (`report build`) and in claims.yaml (`report export`).

A file written before these parts gives the page it gave (tests/data/summary/old-route.report.html is that
page; test_report_route_render.py compares it). Here: the keys are accepted and checked, each part is drawn,
the page has its order, and the advice for the author is given. No kernel, no network.
"""

import importlib
import re

import pytest
import yaml

import test_report_route_render as T
from cartoagent.report import claims as C
from cartoagent.report import shapes
from cartoagent.report import spec as SP
from helpers import summary as S

RD = importlib.import_module("cartoagent.report.render")     # the package gives the name `render` to the function


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """(the page of a report.yaml with every part, the same with the Report switch, the fixture)."""
    fx = S.fixture_spec(tmp_path_factory.mktemp("parts"), parts=True)
    return T.page_of(fx), T.page_of(fx, report={"notebooks": [], "display_items": False}), fx


def body(page):
    return page[page.index("<main>"):page.index("</main>")]


# ------------------------------------------------------------------------------------------------ the keys

def test_claims_yaml_takes_the_new_keys_and_still_refuses_unknown_ones():
    doc = S.with_page_parts(S.claims_dict())
    assert shapes.claims_problems(doc) == []
    assert shapes.claims_problems(S.claims_dict()) == []
    bad = dict(doc, banner="x")
    assert any("unknown key 'banner'" in p for p in shapes.claims_problems(bad))
    bad = S.with_page_parts(S.claims_dict())
    bad["claims"][0]["colour"] = "red"
    assert any("claim c_size: unknown key 'colour'" in p for p in shapes.claims_problems(bad))


@pytest.mark.parametrize("change, said", [
    (lambda d: d.update(key_counts=[{"value": 2}]), "key_counts[0] needs a value and a label"),
    (lambda d: d.update(key_counts="2 tiles"), "key_counts must be a list"),
    (lambda d: d.update(introduction={"why": "x"}), "introduction: unknown key 'why'"),
    (lambda d: d.update(introduction="text"), "introduction must be a mapping"),
    (lambda d: d.update(terms=[{"term": "Tile"}]), "terms[0] needs a term and a meaning"),
    (lambda d: d.update(limits={"a": 1}), "limits must be a list of text"),
    (lambda d: d.update(kicker=["a"]), "kicker must be one line of text"),
    (lambda d: d["claims"][0].update(strength="strong"), "strength 'strong' is not one of solid, suggestive"),
    (lambda d: d["claims"][0].update(crop="left half"), "crop 'left half' is not two numbers"),
    (lambda d: d["claims"][2].update(look="see"), "claim c_names: look is given but no figure"),
    (lambda d: d["questions"][0].update(prompt=["a"]), "questions[0]: prompt must be text"),
])
def test_a_part_of_the_wrong_shape_is_named(change, said):
    doc = S.with_page_parts(S.claims_dict())
    change(doc)
    assert any(said in p for p in shapes.claims_problems(doc)), shapes.claims_problems(doc)


def test_the_loader_brings_the_parts_to_one_form_and_leaves_an_earlier_file_as_it_was(tmp_path):
    old = tmp_path / "old.yaml"
    old.write_text(yaml.safe_dump(S.claims_dict(), sort_keys=False))
    words = C.load(old)
    assert set(words["claims"][0]) == set(shapes.CLAIM_KEYS)            # no new key on a claim that has none
    assert set(words["questions"][0]) == {"id", "text", "claim"}
    assert (words["kicker"], words["key_counts"], words["terms"], words["limits"]) == (None, [], [], [])
    assert words["introduction"] == {"question": None, "approach": None, "follows": None}

    new = tmp_path / "new.yaml"
    new.write_text(yaml.safe_dump(S.with_page_parts(S.claims_dict()), sort_keys=False, allow_unicode=True))
    words = C.load(new)
    assert words["terms"][0] == {"term": "Tile", "meaning": "a small square image"}
    assert words["key_counts"][0] == {"value": "2", "label": "tiles"}
    assert words["claims"][0]["strength"] == "solid" and words["claims"][0]["figure"] == "panel"
    assert words["questions"][0]["prompt"].startswith("Draw a third tile")
    # what the new texts quote counts as quoted: the figure of a claim, the numbers of the limits and the terms
    assert "panel" in C.quoted(words, "c_size")["figures"]
    assert "tile_a" in C.quoted(words, "c_red")["figures"]
    lead = C.quoted(words, shapes.LEAD_ID)
    assert {"size_a", "red_a"} <= set(lead["numbers"]) and "c_names" in lead["claims"]


def test_report_yaml_takes_the_same_keys(tmp_path):
    fx = S.fixture_spec(tmp_path, parts=True)
    pr = SP.Problems()
    spec = SP.load_spec(fx.spec, problems=pr)
    SP.check_spec(spec, pr)
    assert pr.errors == [] and not any("unknown" in w for w in pr.warnings)
    assert spec.kicker.startswith("Synthetic tiles") and len(spec.limits) == 2
    assert spec.introduction["follows"].startswith("Finding 1")

    doc = S.with_page_parts(S.spec_dict())
    doc["claims"][0]["figure"] = "nothing"
    doc["claims"][1]["figure"] = "tiles"                    # a table: it has no image to show
    doc["limits"].append("See {{num:none}}.")
    fx.spec.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    pr = SP.Problems()
    SP.check_spec(SP.load_spec(fx.spec, problems=pr), pr)
    assert "claim c_size: figure 'nothing' is not in items" in pr.errors
    assert "limits: reference {{num:none}} is not defined" in pr.errors
    assert any(w.startswith("claim c_red: figure 'tiles' is a table") for w in pr.warnings)


def test_crop_is_two_numbers_from_0_to_1():
    assert SP.parse_crop("0-0.55") == (0.0, 0.55)
    assert SP.parse_crop("0.2 to 1") == (0.2, 1.0)
    assert SP.parse_crop("0.6-0.2") is None and SP.parse_crop("0-2") is None and SP.parse_crop(None) is None


# ------------------------------------------------------------------------------------------------ the page

def test_each_part_is_on_the_page(pages):
    page = body(pages[0])
    assert '<p class="label kicker">Synthetic tiles · two colours · a toy</p><h1>' in page
    # key counts (a number of the page may stand in one) and the source line, under the lead
    counts = re.search(r'<dl class="counts" style="--n:2">.*?</dl>', page, re.S).group(0)
    assert "<dt>2</dt><dd>tiles</dd>" in counts and re.search(r"<dt><a class=\"num\"[^>]*>24</a></dt>", counts)
    assert '<p class="source">Made for the tests; see <a href="https://example.org/helper">the helper</a>.</p>' in page
    # the glance row: the title, the sentence (with its number as plain text: the row is one link), the status
    row = re.search(r'<li><a href="#claim-c_size">.*?</a></li>', page, re.S).group(0)
    assert '<span class="g-line">Both tiles are 24 pixels wide.</span>' in row and row.count("<a ") == 1
    assert '<a href="#claim-c_names"><span class="g-n">3</span><span class="g-claim">' in page     # no sentence
    # the introduction and the terms
    intro = re.search(r'<section id="introduction">.*?</section>', page, re.S).group(0)
    for name in ("The question", "The approach", "What follows"):
        assert f'<span class="label">{name}</span>' in intro
    assert '<details class="fold terms"><summary>Terms used on this page</summary>' in intro
    assert "<dt>Tile</dt><dd>a small square image</dd>" in intro
    # strength: beside the status of the claim, and its key once above the claims
    one = T.article(page, "c_size")
    assert '<span class="c-tags"><span class="pill st-supported">Supported</span><span class="strength" ' \
           'data-strength="solid">' in one
    assert "strength" not in T.article(page, "c_names")
    key = re.search(r'<p class="strength-key">.*?</p>', page, re.S).group(0)
    assert key.count('class="strength"') == 2 and "Exploratory" not in key
    # the limits and the next steps
    assert '<section id="limits"><h2>What these results do not show</h2><ul class="limits"><li><strong>Sample ' \
           'size.</strong>' in page
    assert '<section id="questions"><h2>Next steps</h2>' in page
    assert '<div class="settles"><span class="label">Settles</span> whether two tiles are enough.</div>' in page


def test_the_figure_of_a_claim_stands_under_its_statement_and_can_be_cropped(pages):
    page = body(pages[0])
    one = T.article(page, "c_size")
    assert one.index('class="stmt prose"') < one.index('<figure class="plate') < one.index('class="fold claim-more"')
    plate = re.search(r'<figure class="plate.*?</figure>', one, re.S).group(0)
    assert 'data-open="panel"' in plate and '<img data-ref="panel"' in plate        # the image of the gallery
    assert '<span class="crop" style="--x0:0;--span:0.5;--ar:24/24">' in plate      # the left half of 48 x 24
    assert "Click for the whole figure" in plate
    assert '<figcaption class="legend">Tile a is on the <strong>left</strong>.</figcaption>' in plate
    assert 'class="thumb"' not in one                       # not a second time as a small picture in the fold
    assert "both tiles side by side" in one                 # its evidence note stays
    two = T.article(page, "c_red")
    plate = re.search(r'<figure class="plate.*?</figure>', two, re.S).group(0)
    assert "crop" not in plate and "figcaption" not in plate and "Click to enlarge" in plate
    assert 'class="thumb" type="button" data-open="flow"' in two         # the other figure keeps its thumbnail
    assert "<figure class=\"plate" not in T.article(page, "c_names")
    # the image is in the file once
    assert pages[0].count('id="img-panel"') == 1


def test_finding_n_is_a_link_to_that_claim(pages):
    page = body(pages[0])
    intro = re.search(r'<section id="introduction">.*?</section>', page, re.S).group(0)
    assert '<a href="#claim-c_size">Finding 1</a> gives the sizes and <a href="#claim-c_red">Finding 2</a>' in intro
    assert "<code>Finding 3</code>" in intro and "Finding 9 is no claim" in intro
    assert '<a href="#claim-c_names">The tile names are settled</a>' in intro       # {{claim:id}}
    assert RD.link_findings("<p>Claims 2 and <a href='x'>Finding 1</a></p>", [{"id": "a"}, {"id": "b"}]) == \
        "<p><a href=\"#claim-b\">Claims 2</a> and <a href='x'>Finding 1</a></p>"


def test_a_prompt_stands_in_a_box_with_a_button_that_copies_it(pages):
    page = body(pages[0])
    box = re.search(r'<div class="prompt">.*?</div>', page, re.S).group(0)
    assert '<code id="qp-q1">Draw a third tile and compare its red sum\nwith &lt;the other two&gt; &amp; report.' \
           '</code>' in box
    assert '<button class="copy" type="button" data-target="qp-q1">Copy</button>' in box
    assert page.count('class="prompt"') == 1                # the question written as plain text has no box
    assert "A box holds a request to paste to the agent" in page
    js = (RD.ASSETS / "report.js").read_text()
    assert 'getElementById(b.getAttribute("data-target"))' in js and "button.copy" in js


def test_the_order_of_the_page(pages):
    for page, gallery in ((pages[0], "Gallery"), (pages[1], "Figures")):
        main = body(page)
        ids = re.findall(r'<section id="([^"]+)"', main)
        assert ids == ["summary", "introduction", "claims", "sec-1", "gallery", "tables", "limits", "questions",
                       "changes", "commands", "provenance"]
        summary = main[:main.index('<section id="introduction"')]
        marks = ['class="label kicker"', "<h1", 'class="prose lead', 'class="glance"', 'class="counts"',
                 'class="source"', 'id="context"']
        assert [summary.index(m) for m in marks] == sorted(summary.index(m) for m in marks)
        bar = re.search(r'<nav class="toc".*?</nav>', page, re.S).group(0)
        names = re.findall(r'<a href="#[^"]*"[^>]*>([^<]*)</a>', bar)
        assert names == ["Summary", "Introduction", "Claims (3)", "How the tiles were made", gallery, "Tables",
                         "Limits", "Next steps (2)", "Changes", "Commands" if gallery == "Gallery" else "Notebooks",
                         "Provenance"]


def test_a_file_without_the_parts_has_none_of_them_on_its_page(tmp_path):
    page = body(T.page_of(S.fixture_spec(tmp_path)))
    for mark in ('id="introduction"', 'id="limits"', 'class="counts"', 'class="source"', "kicker", "g-line",
                 'class="strength', 'class="plate', 'class="prompt"', 'class="settles"', "c-tags"):
        assert mark not in page, mark
    assert "Questions these results leave open, each a possible next request." in page


# ------------------------------------------------------------------------------------------------ the Report route

def test_the_question_and_the_approach_come_from_the_runbook_when_the_words_do_not_give_them(tmp_path):
    fx = S.fixture_spec(tmp_path)
    asked = ["Are the two tiles **the same** size?", "Which carries more <red>?"]
    page = body(T.page_of(fx, report={"prompt": asked, "steps": ["Tile a: {{num:size_a}} pixels.", "Flow drawn."]}))
    intro = re.search(r'<section id="introduction">.*?</section>', page, re.S).group(0)
    assert '<span class="label">The question</span>' in intro
    assert "<li>Are the two tiles <strong>the same</strong> size?</li><li>Which carries more &lt;red&gt;?</li>" in intro
    assert '<span class="label">The approach</span>' in intro
    assert re.search(r"<ol><li>Tile a: <a class=\"num\"[^>]*>24</a> pixels.</li><li>Flow drawn.</li></ol>", intro)
    assert "What follows" not in intro and "Terms used" not in intro
    # the words of the file come first
    doc = S.spec_dict()
    doc["introduction"] = {"question": "Our own question.", "approach": "Our own approach."}
    fx.spec.write_text(yaml.safe_dump(doc, sort_keys=False))
    page = body(T.page_of(fx, report={"prompt": asked, "steps": ["Flow drawn."]}))
    assert "Our own question." in page and "Our own approach." in page
    assert "<strong>the same</strong>" not in page and "Flow drawn." not in page
    # the page of `report build` has no Runbook to ask: no introduction without the key
    assert 'id="introduction"' not in body(T.page_of(S.fixture_spec(tmp_path / "b")))


def test_the_advice_for_the_author(tmp_path):
    fx = S.fixture_spec(tmp_path)
    spec = SP.load_spec(fx.spec)
    advice = SP.writing_advice(spec)
    assert len(advice) == 2 and all(a.startswith(SP.AUTHOR_NOTE) for a in advice)
    assert "does not say what was asked" in advice[0] and "`introduction:`" in advice[0]
    assert "`limits:`" in advice[1]
    assert len(SP.writing_advice(spec, prompt_saved=True)) == 1              # the saved prompt is the question

    doc = S.with_page_parts(S.spec_dict())
    fx.spec.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    assert SP.writing_advice(SP.load_spec(fx.spec)) == []
    doc["summary"] = "word " * 111 + "{{num:size_a}}"
    doc["claims"] += [dict(doc["claims"][2], id=f"c_more{i}") for i in range(4)]
    fx.spec.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    advice = SP.writing_advice(SP.load_spec(fx.spec))
    assert len(advice) == 2
    assert "the lead text has 112 words" in advice[0]
    assert "has 7 claims and 5 of them have no `strength:`" in advice[1]


def test_the_converter_carries_the_parts_over(tmp_path):
    from cartoagent.report import convert
    fx = S.fixture_spec(tmp_path, parts=True)
    res = convert.run(fx.spec, fx.root, dry_run=True)
    words = yaml.safe_load(res["claims_yaml"])
    assert shapes.claims_problems(words) == []
    for k in SP.PAGE_KEYS:
        assert words[k] == S.PAGE_PARTS[k], k
    assert words["claims"][0]["figure"] == "panel" and words["claims"][0]["crop"] == "0-0.5"
    assert words["questions"][0]["settles"] == S.QUESTION_PARTS["settles"]


def test_a_note_for_the_author_does_not_count_under_report_check_strict(tmp_path, monkeypatch):
    """`report check --strict` counts the check warnings, never the advice on the words."""
    import argparse
    from cartoagent import errors
    from cartoagent.commands import report as cmd
    from cartoagent.report import collect, export as E
    note = "note for the author: the page does not say what the results do not show"
    res = {"warnings": [note], "advice": [note], "errors": [], "problems": [], "n_claims": 1, "n_items": 0,
           "what_changed": [], "html": None}
    monkeypatch.setattr(E, "run", lambda folder, **kw: res)
    monkeypatch.setattr(E, "lines", lambda r: [])
    monkeypatch.setattr(collect, "read_collected", lambda folder: {"numbers": {}})
    args = argparse.Namespace(strict=True, numbers=False)
    assert cmd._check_report(args, "toy", tmp_path)["warnings"] == [note]        # exit 0: the note is advice
    res["warnings"] = [note, "item x: not a display item"]
    with pytest.raises(errors.UserFixableError, match=r"1 warning\(s\) \(--strict\)"):
        cmd._check_report(args, "toy", tmp_path)
