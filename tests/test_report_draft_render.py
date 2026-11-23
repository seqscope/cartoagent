"""cartoagent.report.render on the Report route: the one switch `ctx_info["report"]` (the Draft banner and
marks, the "checked" line, which notebook made a figure, the notebook list, Free cell code, which pages of the
Runbook the page may link to) and the "newer results exist" line. Without the switch the page is the saved page
of `report build`, byte for byte. The "made by" lines and their links are in tests/test_report_links.py."""

import importlib
import re

from cartoagent import report as R
from cartoagent.report import shapes

# the package gives the name `render` to the function, so the module is fetched by its full name
RD = importlib.import_module("cartoagent.report.render")
from cartoagent.report.spec import Problems, TableCache, check_spec, load_spec
from helpers import notebooks as NB
from helpers import summary as S

TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"
BANNER = "Results changed after these Claims were last checked."


def finding(kind, what, was, now, message):
    f = {"kind": kind, "what": what, "was": was, "now": now, "message": message}
    assert shapes.finding_problems(f) == []
    return f


F_NUMBER = finding("number-changed", "share_a", "0.412", "0.398",
                   "the number share_a was 0.412 when this finding was last checked and is 0.398 now")
F_FIGURE = finding("figure-data-changed", "flow", None, None, "the figure flow was made again from different data")
F_LEAD = finding("number-changed", "share_a", "0.412", "0.398", "the Summary text quotes share_a, which changed")
F_REPORT = finding("not-clean", FLOW_NB, None, None, "the notebook 03-flow is out of date <run it again>")


def pending(**claims):
    out = {"claims": {"c_size": [], "c_red": [], "c_names": [], shapes.LEAD_ID: []}, "report": []}
    out["report"] = claims.pop("report", [])
    out["claims"].update(claims)
    assert shapes.findings_problems(out) == []
    return out


def check_entry(date, by, note):
    return {"date": date, "by": by, "note": note, "status": "supported", "wording_sha256": "0" * 64, "numbers": {},
            "figures": {}, "judgements": [], "cleared": [], "pending_key": "k", "tool": "cartoagent test"}


def checks():
    obj = shapes.empty_checked()
    obj["claims"] = {
        "c_size": {"checks": [check_entry("2026-11-10T09:00:00", "agent", "read the table again")]},
        "c_red": {"checks": [check_entry("2026-11-11T09:00:00", "agent", "first check <ok>"),
                             check_entry("2026-11-12T09:00:00", "user", "looked at the flow myself")]}}
    assert shapes.checked_problems(obj) == []
    return obj


def page_of(fx, report=None, commands=True):
    """The page of fx.spec, rendered as `cartoagent.report.build` does it (first round, fixed build time), with
    `report` as the switch. Nothing is written."""
    pr = Problems()
    spec = load_spec(fx.spec, problems=pr)
    if not commands:
        spec.commands = []
    tables = TableCache()
    numbers = check_spec(spec, pr, tables)
    assert pr.errors == []
    from cartoagent.report import history as H
    out = fx.summary / "report.html"
    snap = H.snapshot(spec, numbers, 0, spec.date)
    rnd = H.choose_round(spec.round, snap, [])
    snap["round"] = rnd
    info = {"out": out, "tables": tables, "warnings": [], "diff": None, "history": [snap], "history_enabled": True,
            "history_dir": R.default_history_dir(out), "round": rnd, "date": spec.date, "built": S.BUILT,
            "max_px": 2000, "max_image_bytes": 2_500_000, "cdn": True, "build_cmd": S.BUILD_CMD,
            "version": S.VERSION, "git_commit": None,
            "check_warnings": list(pr.warnings), "log": False}
    if report is not None:
        info["report"] = report
    first, img_bytes = RD.render(spec, numbers, dict(info))
    info.update(n_images=first.count('id="img-'), img_mb=img_bytes / 1e6)
    return RD.render(spec, numbers, info)[0]


def article(page, cid):
    m = re.search(rf'<article class="claim" id="claim-{cid}".*?</article>', page, re.S)
    assert m, cid
    return m.group(0)


def local_links(page):
    """Every href and src of the page that is a file path (not an anchor, a web address or embedded data)."""
    found = re.findall(r'(?:href|src)="([^"]*)"', page)
    return sorted({u for u in found if u and not re.match(r"^(#|https?://|data:|mailto:)", u)})


# ------------------------------------------------------------------------------------------------ no switch

def test_without_the_switch_the_page_is_the_saved_page(tmp_path):
    saved = S.SAVED_PAGE.read_bytes()
    fx = S.fixture_spec(tmp_path)
    assert S.build_old_route(fx)["out"].read_bytes() == saved
    # the way this file renders is the way `report build` renders
    assert page_of(fx).encode("utf-8") == saved
    for text in (b"DRAFT", b"draft-banner", b"draft-mark", RD.NOTICE_OPEN.encode(), b"Not checked yet",
                 b"madeby", b"nblist"):
        assert text not in saved


def test_the_names_shared_with_shapes_agree():
    assert RD.LEAD_ID == shapes.LEAD_ID and RD.CLEARS_DRAFT == shapes.CLEARS_DRAFT
    assert set(RD.BY_LABEL) == set(shapes.BY)
    assert RD.DRAFT_PAGE == shapes.DRAFT_HTML.rsplit("/", 1)[-1]


def test_the_draft_styles_are_a_file_of_their_own():
    css = (RD.ASSETS / "report.css").read_text()
    assert "draft-banner" not in css and "draft-mark" not in css
    extra = (RD.ASSETS / "draft.css").read_text()
    for name in (".draft-banner", ".draft-mark", ".draft-tag", ".checked", ".madeby", ".nblist", ".origin",
                 ".copybtn", ".copyline"):
        assert name in extra
    # a figure or table opened by its address is framed and stops below the bar; in the enlarged view a path
    # is light on the dark ground of that view
    assert ".card:target, details.tbl:target { outline:" in extra and "scroll-margin-top" in extra
    assert "scroll-margin-top: 9.5rem" not in extra          # the height of the bar is not a fixed number
    assert ".ov-cap code, .ov-cap .copyline { background: #2a2a2a; color: #eee;" in extra
    # the copy controls are a script file of their own too, and load nothing
    assert "copybtn" not in (RD.ASSETS / "report.js").read_text()
    links_js = (RD.ASSETS / "links.js").read_text()
    assert "fetch(" not in links_js and "http" not in links_js and "querySelector(\"#" not in links_js


# ------------------------------------------------------------------------------------------------ the Draft page

def test_a_draft_has_the_banner_twice_and_a_mark_on_each_changed_claim(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rep = {"draft": True, "checks": checks(),
           "pending": pending(c_red=[F_NUMBER, F_FIGURE], lead=[F_LEAD], report=[F_REPORT])}
    page = page_of(fx, rep)
    assert page.count('class="draft-banner"') == 2 and page.count(BANNER) == 2
    # the top banner points down at the marks, the bottom one up
    assert page.count("1 of 3 Claims are marked below. Do not quote from this page.") == 1
    assert page.count("1 of 3 Claims are marked above. Do not quote from this page.") == 1
    assert page.index("marked below") < page.index('class="hero"') < page.index("marked above")
    assert page.count("The Summary text is marked too.") == 2
    # the finding that belongs to no claim follows the banner text, both times, with its text made safe
    assert page.count("the notebook 03-flow is out of date &lt;run it again&gt;") == 2
    assert "<run it again>" not in page
    top, bottom = [m.start() for m in re.finditer('class="draft-banner"', page)]
    assert top < page.index('class="hero"') and bottom > page.index('id="provenance"')
    assert bottom < page.index("</main>")
    # the title
    assert "<title>DRAFT: toy: findings</title>" in page
    assert '<span class="brand"><span class="draft-tag">DRAFT</span> toy: findings</span>' in page
    assert '<h1><span class="draft-tag">DRAFT</span> toy: findings</h1>' in page
    # the marked claim says what changed, one line per finding
    red = article(page, "c_red")
    assert 'data-draft="1"' in red and red.count('class="draft-mark"') == 1
    assert "was 0.412 when this finding was last checked and is 0.398 now</li>" in red
    assert "was made again from different data</li>" in red
    # the others have no mark
    for cid in ("c_size", "c_names"):
        a = article(page, cid)
        assert "draft-mark" not in a and "data-draft" not in a and "DRAFT" not in a
    assert page.count('class="draft-mark"') == 2          # c_red and the Summary text
    summary = page[page.index('<section id="summary">'):page.index('<section id="claims">')]
    assert "the Summary text quotes share_a, which changed" in summary


def test_a_mark_names_things_as_the_page_does_with_the_id_in_small_type(tmp_path):
    """A finding names a figure, a number and a Claim by id. The mark shows the title the page shows, with the id
    after it in small type; without the small ids it is the sentence `report export` prints in the terminal."""
    import html as _html
    E = importlib.import_module("cartoagent.report.export")
    fx = S.fixture_spec(tmp_path)
    spec = load_spec(fx.spec, problems=Problems())
    names = E.plain_names(spec)
    assert names["claims"]["c_red"].startswith("Claim 2 ") and names["figures"] and names["numbers"].get("share_a")
    fid = next(iter(names["figures"]))
    messages = ["the number share_a was 0.412 when claim c_red was last checked and is 0.398 now",
                f"the figure {fid} (some/file.png) was made again from other data since claim c_red was last "
                "checked: an input file <or an option> changed",
                "claim c_red2 is not a Claim of this page, and the figure no_such_figure is not a figure"]
    fs = [finding("number-changed", "share_a", "0.412", "0.398", messages[0]),
          finding("figure-data-changed", fid, "aaaa", "bbbb", messages[1]),
          finding("not-clean", "x", None, None, messages[2])]
    red = article(page_of(fx, {"draft": True, "pending": pending(c_red=fs)}), "c_red")
    lis = re.findall(r"<li>(.*?)</li>", red[red.index('class="draft-mark"'):red.index('class="stmt')], re.S)
    assert len(lis) == 3
    # the title first, the id after it in small type
    assert f'the figure &quot;{_html.escape(names["figures"][fid])}&quot; <span class="src">({fid})</span>' in lis[1]
    assert f'{_html.escape(names["claims"]["c_red"])} <span class="src">(c_red)</span> was last checked' in lis[0]
    assert '<span class="src">(share_a)</span>' in lis[0] and "&lt;or an option&gt;" in lis[1]
    assert "claim c_red2 is not a Claim" in lis[2] and "the figure no_such_figure" in lis[2]      # not known: as is
    # in step with the terminal
    for li, message in zip(lis, messages):
        bare = _html.unescape(re.sub(r' <span class="src">\([^)]*\)</span>', "", li))
        assert bare == E.in_plain_words(message, names)


def test_a_first_export_says_not_checked_yet_and_not_that_results_changed(tmp_path):
    """Before the first re-check every finding is `never-checked`: nothing changed, so the page must not say so."""
    fx = S.fixture_spec(tmp_path)

    def never(cid, message):
        return finding("never-checked", cid, None, None, message)
    new = {cid: [never(cid, f"claim {cid} has not been checked yet (it is new, or its id was changed)")]
           for cid in ("c_size", "c_red", "c_names")}
    new[shapes.LEAD_ID] = [never(shapes.LEAD_ID, "the lead text has not been checked yet")]
    page = page_of(fx, {"draft": True, "pending": pending(**new)})
    assert "Results changed" not in page and BANNER not in page
    assert page.count("These Claims have not been checked against the results yet. 3 of 3 Claims are marked") == 2
    assert "This Claim has not been checked against the results yet. Do not quote it." in article(page, "c_red")
    summary = page[page.index('<section id="summary">'):page.index('<section id="claims">')]
    assert "This text has not been checked against the results yet. Do not quote it." in summary
    # one claim that changed among claims never checked: the banner keeps the general sentence, each mark its own
    new["c_red"] = [F_NUMBER]
    page = page_of(fx, {"draft": True, "pending": pending(**new)})
    assert page.count(BANNER) == 2
    assert "Results changed after this Claim was last checked." in article(page, "c_red")
    assert "This Claim has not been checked against the results yet." in article(page, "c_size")


def test_a_finding_with_no_message_still_gets_a_line(tmp_path):
    fx = S.fixture_spec(tmp_path)
    bare = {"kind": "number-changed", "what": "size_a", "was": "8", "now": "9"}
    page = page_of(fx, {"pending": {"claims": {"c_size": [bare]}, "report": []}})
    assert "<li>number-changed: size_a (was 8, now 9)</li>" in article(page, "c_size")
    assert page.count('class="draft-banner"') == 2          # a finding makes a Draft when `draft` is not given


def test_nothing_pending_is_not_a_draft_and_shows_who_checked(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, {"pending": pending(), "checks": checks()})
    for text in ("draft-banner\"", "draft-mark\"", "DRAFT", "data-draft"):
        assert text not in page.split("</style>", 1)[1]
    assert "<title>toy: findings</title>" in page
    assert "10 Nov 2026, 09:00, checked by the agent: read the table again" in article(page, "c_size")
    # a check by the user is shown with its note, says that it does not clear a Draft, and the agent's stays shown
    red = article(page, "c_red")
    assert "12 Nov 2026, 09:00, checked by the user: looked at the flow myself" in red
    assert "only a re-check by the agent takes a Draft mark off" in red
    assert "11 Nov 2026, 09:00, checked by the agent: first check &lt;ok&gt;" in red
    assert red.index("checked by the user") < red.index("checked by the agent")
    assert "takes a Draft mark off" not in article(page, "c_size")
    assert "Not checked yet." in article(page, "c_names")


def test_the_check_of_the_summary_text_is_shown(tmp_path):
    fx = S.fixture_spec(tmp_path)

    def summary(rep):
        page = page_of(fx, rep)
        return page[page.index('<section id="summary">'):page.index('<section id="claims">')]

    # nothing stored and nothing marked for the Summary text: no line, and never "Not checked yet."
    assert 'class="checked"' not in summary({"pending": pending(), "checks": checks()})
    obj = checks()
    obj["claims"][shapes.LEAD_ID] = {"checks": [check_entry("2026-11-13T09:00:00", "agent", "lead read again")]}
    assert shapes.checked_problems(obj) == []
    text = summary({"pending": pending(), "checks": obj})
    assert "13 Nov 2026, 09:00, checked by the agent: lead read again" in text
    assert "draft-mark" not in text and "takes a Draft mark off" not in text
    # a check by the user is shown with its note, above the agent's, and takes no mark off
    obj["claims"][shapes.LEAD_ID]["checks"].append(check_entry("2026-11-14T09:00:00", "user", "lead read by me"))
    text = summary({"pending": pending(lead=[F_LEAD]), "checks": obj})
    assert "14 Nov 2026, 09:00, checked by the user: lead read by me" in text
    assert "only a re-check by the agent takes a Draft mark off" in text
    assert text.index("checked by the user") < text.index("checked by the agent")
    assert 'class="draft-mark"' in text
    # marked and never checked: the line says so
    assert "Not checked yet." in summary({"pending": pending(lead=[F_LEAD]), "checks": checks()})


def test_a_user_check_does_not_hide_a_mark(tmp_path):
    """The page draws what `pending` says: a claim the user checked last still carries its mark."""
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, {"pending": pending(c_red=[F_NUMBER]), "checks": checks()})
    red = article(page, "c_red")
    assert 'class="draft-mark"' in red and "checked by the user" in red
    assert page.count(BANNER) == 2


def test_figures_say_which_notebook_made_them_as_plain_text(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rep = {"figures": {"panel": {"notebook": PANEL_NB, "free_code": False},
                       "flow": {"notebook": FLOW_NB, "free_code": True},
                       "tiles": {"notebook": TILES_NB},
                       "tile_a": {"notebook": None, "free_code": False}}}
    page = page_of(fx, rep)

    def card(iid):
        m = re.search(rf'<figure class="card[^"]*" id="item-{iid}".*?</figure>', page, re.S)
        return m.group(0)
    assert f'<span class="madeby">made by <code>{PANEL_NB}</code></span>' in card("panel")
    assert "not a cartoagent command" not in card("panel")
    assert f"made by <code>{FLOW_NB}</code>" in card("flow")
    assert '<span class="madeby free">made by code that is not a cartoagent command</span>' in card("flow")
    assert "madeby" not in card("tile_a")
    table = re.search(r'<details class="tbl" id="item-tiles".*?</table></div></div></details>', page,
                      re.S).group(0)
    assert f"made by <code>{TILES_NB}</code>" in table
    for nb in (PANEL_NB, FLOW_NB, TILES_NB):
        assert nb not in " ".join(local_links(page))


def test_commands_list_the_notebooks_and_free_cell_code(tmp_path):
    fx = S.fixture_spec(tmp_path)
    notebooks = [
        {"path": TILES_NB, "title": "the tiles", "command": f"cartoagent notebook run {TILES_NB}"},
        {"path": FLOW_NB, "command": f"cartoagent notebook run {FLOW_NB}",
         "free_code": [{"cell": 4, "code": "x = 1 < 2\nopen('extra.tsv', 'w')"}, "print('by hand')"],
         "free_files": ["common/03-flow/results/extra.tsv"]}]
    page = page_of(fx, {"notebooks": notebooks}, commands=False)
    cmd = page[page.index('<section id="commands">'):page.index('<section id="provenance">')]
    assert "No command files listed in the spec." not in page
    assert cmd.index(TILES_NB) < cmd.index(FLOW_NB)
    # the short name first, with the path on hover; under it the whole line that opens the notebook in
    # JupyterLab, with its copy control (the reader does not put the command together from a sentence)
    line = f"cartoagent notebook open {TILES_NB}"
    assert (f'<li><span class="nbname" title="{TILES_NB}">the tiles</span><div class="runline"><span class="copy">'
            f'<code class="copyline">{line}</code><button type="button" class="copybtn" data-copy="{line}">copy'
            '</button>') in cmd
    assert f'<li><span class="nbname" title="{FLOW_NB}">03-flow</span><div class="runline">' in cmd
    assert f'<code class="copyline">cartoagent notebook open {FLOW_NB}</code>' in cmd
    assert "notebook run" not in cmd and "--runbook" not in cmd and "copy notebook path" not in cmd
    assert "followed by its path" not in cmd
    assert ("To read or change a notebook, open it in JupyterLab: type its line in a terminal, in the Runbook "
            "folder (the folder that holds index.html), or ask the agent to open it.") in cmd
    assert "<a " not in cmd                                                 # no link to a notebook or its page
    assert "<h2>Notebooks, in the order of a run</h2>" in cmd
    assert "Code in this notebook that is not a cartoagent command (not tested): 2 cells; it made 1 file<" in cmd
    assert "(s)" not in cmd
    assert cmd.count("not a cartoagent command (not tested)") == 1          # the tiles notebook has none
    assert "x = 1 &lt; 2" in cmd and "cell 4" in cmd and "print(&#x27;by hand&#x27;)" in cmd
    assert "<li><code>common/03-flow/results/extra.tsv</code></li>" in cmd
    assert "href" not in cmd
    # with command files in the spec as well, they follow the notebooks
    both = page_of(fx, {"notebooks": notebooks})
    cmd = both[both.index('<section id="commands">'):both.index('<section id="provenance">')]
    assert cmd.index(FLOW_NB) < cmd.index("README.md")
    # no notebooks given on this route: still not the old sentence
    none = page_of(fx, {"notebooks": []}, commands=False)
    assert "No command files listed in the spec." not in none and "No notebooks listed." in none
    # the old route keeps its sentence
    assert "No command files listed in the spec." in page_of(fx, commands=False)


def test_notes_are_plain_lines_under_the_summary(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, {"notes": ["a newer tool version <0.2> wrote some Records"]})
    summary = page[page.index('<section id="summary">'):page.index('<section id="claims">')]
    assert '<span class="badge">1 note</span>' in summary
    assert "a newer tool version &lt;0.2&gt; wrote some Records" in summary
    two = page_of(fx, {"notes": ["one", "two"]})
    assert '<span class="badge">2 notes</span>' in two and "note(s)" not in two
    assert "draft-banner\"" not in page


def allowed_target(parts):
    """The rule for a local link of the Report page, on the parts of its target's path from the Runbook folder:
    the page's own folder summary/, a result of a notebook, and the Front page and the Prompt page at the top.
    Never a notebook file and never a page beside a notebook."""
    if parts[-1].endswith(".ipynb"):
        return False
    if parts[0] == "summary":
        return True
    if parts in (("index.html",), ("prompt.html",)):
        return True
    return parts[0] in ("common", "items") and len(parts) > 3 and parts[2] == "results"


def test_the_switch_links_only_to_the_pages_of_the_runbook(tmp_path):
    """The rule: a local link stays in the page's folder, goes to a result of a notebook of the same Runbook, or
    goes to a page of the Runbook that is there (the Front page, the Prompt page). A notebook file, and a page
    beside a notebook, is never a link: "made by" names the notebook as plain text. Everything else the switch
    adds (Free cell code and its files, the Draft page, a page that is not there) is plain text."""
    fx = S.fixture_spec(tmp_path)
    plain = local_links(page_of(fx))
    page_nb = "common/03-flow/notebooks/03-flow.html"
    rep = {"draft": True, "checks": checks(), "notes": ["see ../README.md"],
           "pending": pending(c_red=[F_NUMBER], report=[F_REPORT]),
           "figures": {"panel": {"notebook": PANEL_NB, "page": "items/01-panel/notebooks/01-panel.html"},
                       "flow": {"notebook": FLOW_NB, "free_code": True, "page": page_nb,
                                "anchor": "made-results/flow.sankey.json"},
                       "tiles": {"notebook": TILES_NB, "page": "common/01-tiles/notebooks/01-tiles.html"},
                       # facts that name something other than a page of the Runbook are never made a link
                       "tile_a": {"notebook": TILES_NB, "page": TILES_NB}},
           "notebooks": [{"path": FLOW_NB, "command": f"cartoagent notebook run {FLOW_NB}",
                          "free_code": ["open('../../README.md')"], "free_files": ["README.md"]}]}
    # no page of the Runbook is there: nothing is added, the notebooks are plain paths
    page = page_of(fx, rep)
    assert local_links(page) == plain
    assert f"made by <code>{FLOW_NB}</code>" in page and "rb-page" not in page.split("</style>", 1)[1]
    # the pages are there: the Front page and the Prompt page are linked; a page beside a notebook (of an
    # earlier version) and the guide never are
    for rel in ("index.html", "prompt.html", "guide.html", page_nb):
        (fx.root / rel).write_text("<!doctype html><title>a page</title>\n")
    page = page_of(fx, rep)
    added = sorted(set(local_links(page)) - set(plain))
    assert added == ["../index.html", "../prompt.html"]
    bar = page[page.index('<nav class="toc"'):page.index("</nav>")]
    assert re.findall(r'class="rb-page" href="([^"]+)"[^>]*>([^<]+)<', bar) == [
        ("../index.html", "Front page"), ("../prompt.html", "Prompt"), ("#summary", "Report")]
    assert '<a href="#commands">Notebooks</a>' in bar and "How to change something" not in bar
    assert f"made by <code>{PANEL_NB}</code>" in page and f"made by <code>{FLOW_NB}</code>" in page
    # a page the caller will write in the same run is linked as if it were there
    (fx.root / "index.html").unlink()
    rep["pages"] = ["index.html"]
    page = page_of(fx, rep)
    assert "../index.html" in local_links(page)
    for u in local_links(page):
        target = (fx.summary / u.split("#")[0]).resolve()
        assert allowed_target(target.relative_to(fx.root).parts), u
        assert ".ipynb" not in u
    assert str(tmp_path) not in page and "/Users/" not in page
    line = RD.newer_results_line("2026-11-15")
    assert "href" not in line and "src=" not in line
    # the page of `report build` links to none of them, with the pages there or not
    assert local_links(page_of(fx)) == plain


# ------------------------------------------------------------------------------------------------ the line

def test_the_newer_results_line_goes_in_once(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, {"pending": pending()})
    assert page.count(RD.NOTICE_OPEN + RD.NOTICE_CLOSE) == 1
    assert page.index(RD.NOTICE_OPEN) < page.index('class="hero"')
    kept = fx.summary / "results" / "report.html"
    kept.write_text(page, encoding="utf-8")
    assert RD.put_newer_results(kept, "2026-11-15") is True
    once = kept.read_text(encoding="utf-8")
    text = ("Newer results exist and have not been re-checked. This page shows the Claims as of 2026-11-15; "
            "see <code>report.draft.html</code>.")
    assert once.count(text) == 1 and once.count("Newer results exist") == 1
    assert once.index(text) < once.index('class="hero"')
    assert len(once) == len(page) + len(RD.newer_results_line("2026-11-15"))
    # a second time changes nothing
    assert RD.put_newer_results(kept, "2026-11-15") is False
    assert kept.read_text(encoding="utf-8") == once
    # a later Draft export with another date replaces the line
    assert RD.put_newer_results(kept, "2026-11-20") is True
    later = kept.read_text(encoding="utf-8")
    assert later.count("Newer results exist") == 1 and "as of 2026-11-20" in later and "2026-11-15;" not in later
    # and it can be taken off again: the page is as it was written
    assert RD.clear_newer_results(kept) is True
    assert kept.read_text(encoding="utf-8") == page
    assert RD.clear_newer_results(kept) is False


def test_the_line_on_a_page_with_no_marked_place(tmp_path):
    """A page written by `report build` has no marked place: the line goes right after <main>, still once."""
    fx = S.fixture_spec(tmp_path)
    old = S.build_old_route(fx)["out"]
    before = old.read_text(encoding="utf-8")
    assert RD.clear_newer_results(old) is False and old.read_text(encoding="utf-8") == before
    assert RD.put_newer_results(old, "2026-11-15") is True
    assert RD.put_newer_results(old, "2026-11-15") is False
    after = old.read_text(encoding="utf-8")
    assert after.count("Newer results exist") == 1
    assert after.index("Newer results exist") < after.index('class="hero"')
    try:
        RD.put_notice("<html><body>not a report</body></html>", "x")
    except ValueError as e:
        assert "no <main>" in str(e)
    else:
        raise AssertionError("a page with no <main> must be refused")


def test_the_fixture_notebooks_are_where_this_file_says(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rels = [fx.rel(p) for p in fx.notebooks]
    for nb in (TILES_NB, FLOW_NB, PANEL_NB):
        assert nb in rels
    assert (fx.root / NB.TILE_TABLE).is_file()


def test_the_context_block_gives_the_full_address_of_each_dataset(tmp_path):
    """The rows come from runbook.yaml when the page is written: they are in no spec and no round, so a Report
    written before is not out of date for them."""
    from types import SimpleNamespace
    render = RD
    address = "s3://bucket/data/batch=2026_05/collection/xenium-human-kidney-20260615/catalog.yaml"
    (tmp_path / "runbook.yaml").write_text(
        "name: toy\ndatasets:\n"
        f"  kidney:\n    ref: {address}\n    samples:\n      s1: {{region: cortex, basis: user}}\n"
        "  brain: some-dataset-id-20260101\n  mine:\n    local: ../../data/secret-run\n")
    spec = SimpleNamespace(base=tmp_path, context={"Models": "two"})
    rows = render._dataset_rows(spec)
    assert (f'<tr><th>Dataset kidney</th><td><code style="overflow-wrap:anywhere">{address}</code>; Sample: s1'
            "</td></tr>") in rows
    assert ("<tr><th>Dataset brain</th><td>CartoStore id <code>some-dataset-id-20260101</code> (runbook.yaml gives "
            "this id and no address)</td></tr>") in rows
    assert ("<tr><th>Dataset mine</th><td>a folder on the computer where the analysis was run (runbook.yaml names "
            "no public copy)</td></tr>") in rows and "secret-run" not in rows
    # an address the words of claims.yaml already give is not said twice
    spec.context = {"Dataset": f"kidney, `{address}`"}
    assert "Dataset kidney" not in render._dataset_rows(spec) and "Dataset brain" in render._dataset_rows(spec)
    # no runbook.yaml, or no Dataset in it: no row
    assert render._dataset_rows(SimpleNamespace(base=tmp_path / "none", context={})) == ""


def test_the_report_page_shows_the_address_and_the_spec_does_not_hold_it(tmp_path):
    fx = S.fixture_spec(tmp_path)
    address = "https://example.org/data/toy/catalog.yaml"
    meta = fx.root / "runbook.yaml"
    text = meta.read_text()
    assert "datasets: {}\n" in text
    meta.write_text(text.replace("datasets: {}\n", f"datasets:\n  toy: {address}\n"))
    row = f'<tr><th>Dataset toy</th><td><code style="overflow-wrap:anywhere">{address}</code></td></tr>'
    # the page of the Report route has the row, first in the block under the Summary
    assert f'<table class="ctx">{row}' in page_of(fx, {})
    # the page `report build` has always written does not change
    assert "Dataset toy" not in page_of(fx)
    # and the spec the round is stored from does not hold the address
    assert address not in str(load_spec(fx.spec, problems=Problems()).context)
