"""`cartoagent figures review` (cartoagent/commands/_figures/review.py, cartoagent/item_review.py): one local page
with the images of display items that wait to be accepted, the note of the Front page while an item waits, and
the messages that name the page. On the small notebook Runbook of tests/helpers/notebooks.py, with three items:
one verified, one whose rebuild differs, one new. The first test starts notebook sessions (the notebook extra);
the others write their files here. No network, no Dataset.
"""

import html
import json
import re
import shlex
from pathlib import Path

import pytest
from PIL import Image

from cartoagent import cli, item_review as R
from cartoagent import notebook as NBK
from cartoagent.notebook import layout
from cartoagent.pages import front_page, write as pages_write
from helpers import notebooks as NB

PAGE = "review/index.html"


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, never run, as a personal Runbook of an isolated Workspace."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    # the pages are written at the end of the commands here (conftest turns that off for the other tests)
    for name in (pages_write.ENV_SWITCH, NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME",
                 "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def panel_cells(titles="a,b"):
    cells = list(NB.PANEL_CELLS)
    cells[NB.PANEL_STEP] = cells[NB.PANEL_STEP].replace('titles="a,b"', f'titles="{titles}"')
    return cells


def more_item(root, name, titles="a,b"):
    unit = NB._unit(root, f"items/{name}")
    return NB.write_nb(unit / "notebooks" / f"{name}.ipynb", panel_cells(titles))


TWO_CELLS = list(NB.PANEL_CELLS[:3]) + [
    'nb.step("plot panel", "../../common/01-tiles/results/tiles.b.png", '
    '"../../common/01-tiles/results/tiles.a.png", titles="s,t", out="results/second")']
TWO_CELLS[1] = TWO_CELLS[1].replace('"results/panel.panel.pdf",',
                                    '"results/panel.panel.pdf",\n        "results/second.panel.png",')


def section(text, name):
    """The part of the page about one item."""
    m = re.search(rf'<section class="item" id="item-{re.escape(name)}">.*?</section>', text, re.S)
    assert m, name
    return m.group(0)


def srcs(html):
    return re.findall(r'<img src="([^"]+)"', html)


@pytest.mark.slow           # runs notebooks in Jupyter kernels (about 25 s)
def test_three_items_on_one_page(fx, run_json, tmp_path):
    root, rb = fx.root, str(fx.root)
    edited = more_item(root, "02-edited")
    more_item(root, "03-fresh", titles="x,y")
    (root / "summary").mkdir(exist_ok=True)
    (root / "summary" / "claims.yaml").write_text(
        "title: T\nfigures:\n  fresh:\n    title: The fresh panel\n    caption: Two tiles, **side by side**.\n")
    pages_write.write_all(root)                                 # the Runbook has its Front page
    assert "wait" not in (root / "index.html").read_text()
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", rb)
    assert code == 0, out

    # ---- a new item: `figures add` asks (exit 3) and says where the image is and which command shows it
    for name in ("01-panel", "02-edited"):
        code, out = run_json("figures", "add", "--item", name, "--runbook", rb)
        assert code == 3, out
        code, out = run_json("figures", "accept", name, "--runbook", rb)
        assert code == 0, out
    assert "wait" not in (root / "index.html").read_text()      # both accepted: nothing waits
    code, out = run_json("figures", "add", "--item", "03-fresh", "--runbook", rb)
    assert code == 3 and out["choices"] == ["figures accept 03-fresh"], out
    shown = root / "cache/items/03-fresh/rebuilt/panel.panel.png"       # the real place (ADR 0021)
    assert str(shown) in out["message"] and shown.is_file()
    assert "cartoagent figures review --runbook toy" in out["message"] and PAGE in out["message"]
    assert out["result"]["image_to_show"] == str(shown)
    assert out["result"]["review"] == "cartoagent figures review --runbook toy"
    assert not (root / "items/03-fresh/results/panel.panel.png").exists()
    # the Front page was written again after the exit 3 and now links the review page
    front = (root / "index.html").read_text()
    assert "1 display item waits to be accepted" in front and "03-fresh" in front
    assert 'href="review/index.html"' in front and "cartoagent figures review" in front
    assert pages_write.check(root) == []                        # ... and is what would be written now

    # ---- a rebuild that differs: `figures verify` (exit 4) names the page too
    NB.write_nb(edited, panel_cells("a,c"))
    code, out = run_json("figures", "verify", "02-edited", "--runbook", rb)
    assert code == 4 and "cartoagent figures review --runbook toy" in out["message"], out
    assert "2 display items wait to be accepted" in (root / "index.html").read_text()
    code, out = run_json("figures", "verify", "01-panel", "--runbook", rb)
    assert code == 0 and "figures review" not in json.dumps(out)

    # ---- the page
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.glob("items/*/item.json")}
    before.update({p.relative_to(root).as_posix(): p.read_bytes() for p in root.glob("items/*/results/*")})
    code, out = run_json("figures", "review", "--runbook", rb)
    assert code == 0, out
    res = out["result"]
    assert res["page"] == str(root / PAGE) and (root / PAGE).is_file()
    assert {r["name"]: r["state"] for r in res["items"]} == {
        "01-panel": "same", "02-edited": "differs", "03-fresh": "new"}
    assert res["waiting"] == ["02-edited", "03-fresh"]
    assert res["summary"] == ("3 display items: 2 wait to be accepted (1 new, never accepted; 1 differs from the "
                              "kept image); 1 same as the kept image")
    # nothing in results/ and no item.json changed
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.glob("items/*/item.json")}
    after.update({p.relative_to(root).as_posix(): p.read_bytes() for p in root.glob("items/*/results/*")})
    assert after == before
    # its Record: inputs as a dict, paths relative to the Runbook
    rec = json.loads(Path(res["record"]).read_text())
    assert isinstance(rec["inputs"], dict) and rec["outputs"] == [PAGE]
    assert {"file": "cache/items/03-fresh/rebuilt/panel.panel.png"}.items() <= rec["inputs"]["files"][-1].items()

    text = (root / PAGE).read_text()
    assert res["summary"] in text and "only on the user's word" in html.unescape(text)
    assert "<script src" not in text and "http://" not in text and "https://" not in text      # self-contained
    assert "color-scheme: light dark" in text and "light-dark(" in text        # light and dark, by the system
    # every image and link of the page leads to a file that is there, by relative path
    for src in srcs(text):
        assert not src.startswith(("/", "file:", "data:")) and (root / "review" / src).resolve().is_file(), src
        assert "cache" not in src.split("/")                    # nothing the page shows lies in the cache
    new = section(text, "03-fresh")
    assert "new, never accepted" in new
    # the new image is shown from its copy in review/images/, and named where `figures accept` takes it from
    assert srcs(new) == ["images/03-fresh/panel.panel.png"]
    assert (root / "review/images/03-fresh/panel.panel.png").read_bytes() == shown.read_bytes()
    assert "<code>cache/items/03-fresh/rebuilt/panel.panel.png</code>" in new
    assert not (root / "review/images/01-panel").exists()       # same as kept: nothing to copy
    assert "cartoagent figures accept 03-fresh --runbook toy" in new and "figures verify" not in new
    assert "The fresh panel" in new and "<strong>side by side</strong>" in new and "summary/claims.yaml" in new
    size = R.print_size(shown)
    assert f"{size['px'][0]} × {size['px'][1]} px" in new and " mm at " in new and " dpi" in new
    dif = section(text, "02-edited")
    assert "differs from the kept image" in dif and "pixels differ" in dif
    assert srcs(dif) == ["images/02-edited/panel.panel.png",
                         "../items/02-edited/results/panel.panel.png",
                         "02-edited.differences.png"]
    assert "cartoagent figures accept 02-edited --runbook toy" in dif
    same = section(text, "01-panel")
    assert "same as the kept image" in same and srcs(same) == ["../items/01-panel/results/panel.panel.png"]
    assert "figures accept" not in same

    # every command line of the page is one the real parser takes, for this Runbook and an item of the page
    parser = cli.build_parser()
    lines = [html.unescape(x) for x in re.findall(r'<code class="copyline">(.*?)</code>', text)]
    assert len(lines) >= 3
    for line in lines:
        words = shlex.split(line)
        ns = parser.parse_args(words[1:])
        assert words[0] == "cartoagent" and ns.runbook == "toy", line
    assert "accepted</span>" not in text.replace("never accepted</span>", "")      # no badge says "accepted"

    # ---- an item that makes two images: the page shows both, since `figures accept` copies both
    two = NB.write_nb(NB._unit(root, "items/04-two") / "notebooks" / "04-two.ipynb", TWO_CELLS)
    code, out = run_json("figures", "add", "--item", "04-two", "--runbook", rb)
    assert code == 3, out
    row = R.states(root, ["04-two"], runbook="toy")[0]
    assert row["state"] == "new" and [o["file"] for o in row["others"]] == ["results/second.panel.png"]
    assert row["others"][0]["state"] == "new" and "results/panel.panel.pdf" in row["also_copied"]
    code, out = run_json("figures", "review", "--runbook", rb, "--items", "04-two")
    assert code == 0, out
    sec = section((root / PAGE).read_text(), "04-two")
    assert srcs(sec) == ["images/04-two/panel.panel.png", "images/04-two/second.panel.png"]
    assert "Accepting also copies" in sec and "results/panel.panel.pdf" in sec
    # a page for some items leaves the copies of the other items alone
    assert (root / "review/images/03-fresh/panel.panel.png").is_file()
    code, out = run_json("figures", "accept", "04-two", "--runbook", rb)
    assert code == 0, out
    assert not (root / "review/images/04-two").exists()         # accepted: the copy is taken away
    row = R.states(root, ["04-two"], runbook="toy")[0]
    assert row["state"] == "same" and row["others"] == [] and row["commands"] == []
    # the second image alone changes: `figures verify` compares the item's image only and says verified; the
    # page keeps that state and shows the image that is not as kept, with the accept line
    cells = list(TWO_CELLS)
    cells[3] = cells[3].replace('titles="s,t"', 'titles="s,u"')
    NB.write_nb(two, cells)
    code, out = run_json("figures", "verify", "04-two", "--runbook", rb)
    assert code == 0 and out["result"]["items"][0]["result"] == "verified", out
    row = R.states(root, ["04-two"], runbook="toy")[0]
    assert row["state"] == "same" and not row["waits"] and "1 other image of the item is not as kept" in row["detail"]
    assert row["others"][0]["state"] == "differs" and row["others"][0]["kept"] == "items/04-two/results/second.panel.png"
    assert [c["line"] for c in row["commands"]] == ["cartoagent figures accept 04-two --runbook toy"]
    sec = section(R.render(root, [row]), "04-two")
    # (rendered from the states alone, with no copy made: the image is linked where it is)
    assert srcs(sec) == ["../items/04-two/results/panel.panel.png",
                         "../cache/items/04-two/rebuilt/second.panel.png",
                         "../items/04-two/results/second.panel.png"]
    assert "Nothing to accept" not in sec
    code, out = run_json("figures", "accept", "04-two", "--runbook", rb)
    assert code == 0, out

    # ---- a kept image that was accepted and is gone is not called new (`figures verify`: unchecked)
    gone = root / "items/01-panel/results/panel.panel.png"
    kept_bytes = gone.read_bytes()
    gone.unlink()
    row = R.states(root, ["01-panel"], runbook="toy")[0]
    assert row["state"] == "kept-missing" and row["waits"] and row["kept"] is None
    assert "was accepted" in row["detail"] and "same pixels as the accepted one" in row["detail"]
    sec = section(R.render(root, [row]), "01-panel")
    assert "never accepted" not in sec and "missing from results/" in sec
    gone.write_bytes(kept_bytes)
    assert R.states(root, ["01-panel"], runbook="toy")[0]["state"] == "same"

    # ---- --items (with or without the number) and --reference
    ref = tmp_path / "published page.png"
    Image.new("RGB", (40, 20), (200, 30, 30)).save(ref)
    pdf = tmp_path / "published.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    code, out = run_json("figures", "review", "--runbook", rb, "--items", "fresh,02-edited",
                         "--reference", str(ref), str(pdf))
    assert code == 0 and [r["name"] for r in out["result"]["items"]] == ["03-fresh", "02-edited"], out
    text = (root / PAGE).read_text()
    assert 'id="item-01-panel"' not in text and text.index('id="reference"') < text.index('id="item-03-fresh"')
    assert "reference/01-published%20page.png" in srcs(text)
    assert (root / "review/reference/01-published page.png").read_bytes() == ref.read_bytes()
    assert 'href="reference/02-published.pdf"' in text
    assert str(tmp_path) not in text.replace(str(root), "")      # no path of the reference's own folder
    # a reference given from the page's own folder (the copy an earlier page shows) is read before it is emptied
    code, out = run_json("figures", "review", "--runbook", rb, "--reference",
                         str(root / "review/reference/01-published page.png"))
    assert code == 0 and out["result"]["references"][0]["name"] == "published page.png", out
    assert (root / "review/reference/01-published page.png").read_bytes() == ref.read_bytes()
    assert sorted(p.name for p in (root / "review").iterdir()) == [
        "02-edited.differences.png", "images", "index.html", "index.review.provenance.json", "reference"]
    assert sorted(p.name for p in (root / "review/images").iterdir()) == ["02-edited", "03-fresh"]
    code, out = run_json("figures", "review", "--runbook", rb, "--items", "nope")
    assert code == 4 and "--items nope" in out["message"]
    code, out = run_json("figures", "review", "--runbook", rb, "--reference", str(tmp_path / "missing.png"))
    assert code == 4 and "no such file" in out["message"]
    # a later page without --reference keeps no old copy
    code, out = run_json("--dry-run", "figures", "review", "--runbook", rb)
    assert code == 0 and out["result"]["dry_run"] is True
    code, out = run_json("figures", "review", "--runbook", rb)
    assert code == 0 and not (root / "review/reference").exists()

    # ---- a rebuild that is not of the notebook as it is now: verify first, then accept
    NB.write_nb(root / "items/03-fresh/notebooks/03-fresh.ipynb", panel_cells("x,z"))
    row = next(r for r in R.states(root, ["03-fresh"], runbook="toy"))
    assert row["state"] == "new" and "edited" in row["rebuild_problem"]
    assert [c["line"].split()[2] for c in row["commands"]] == ["verify", "accept"]

    # ---- once every waiting item is accepted, the Front page links nothing
    for name in ("02-edited", "03-fresh"):
        run_json("figures", "verify", name, "--runbook", rb)
        code, out = run_json("figures", "accept", name, "--runbook", rb)
        assert code == 0, out
    front = (root / "index.html").read_text()
    assert "wait" not in front and "review/index.html" not in front
    assert not any((root / "review/images").iterdir())          # nothing waits: no copy is left


def test_notebook_run_names_the_page_when_a_new_image_differs():
    src = (Path(cli.__file__).parent / "commands" / "_notebook" / "run.py").read_text()
    said = src[src.index("the new image differs from the kept one"):]
    assert "cartoagent figures review{_option(root)}" in said[:700]


def item_folder(root, name, status, image=True):
    d = root / "items" / name
    NB.write_nb(d / "notebooks" / f"{name}.ipynb", NB.PANEL_CELLS)
    item = {"format": "cartoagent display item", "format_version": 2, "name": name, "title": None, "figure": None,
            "notebook": f"notebooks/{name}.ipynb", "image": {"file": "results/x.png"}, "files": [],
            "status": status, "checks": [], "accepted": []}
    (d / "item.json").write_text(json.dumps(item))
    return d


def test_the_front_page_note_follows_item_json_and_stays_out_of_promoted_pages(tmp_path, checkout):
    root = tmp_path / "rb"
    root.mkdir()
    (root / "runbook.yaml").write_text("name: rb\ntitle: T\n")
    assert R.front_note(root, {}) == ""
    item_folder(root, "01-a", "verified")
    assert R.recorded_waiting(root) == [] and R.front_note(root, {}) == ""
    item_folder(root, "02-b", "unchecked")
    item_folder(root, "03-c", "differs")
    assert R.recorded_waiting(root) == ["02-b", "03-c"]
    note = R.front_note(root, {})
    assert "2 display items wait to be accepted" in note and 'href="review/index.html"' in note
    assert "cartoagent figures review" in note and str(tmp_path) not in note
    page = front_page.page(root)
    # the note is on the Front page whether or not the review page was written (the same files, the same page)
    assert 'href="review/index.html"' in page
    # a promoted Runbook, and one in the public folder, never get it: review/ is not copied there
    assert R.front_note(root, {"promoted": {"date": "2026-11-25"}}) == ""
    (root / "runbook.yaml").write_text("name: rb\ntitle: T\npromoted:\n  date: '2026-11-25'\n")
    assert "review/index.html" not in front_page.page(root)
    public = checkout / "runbooks" / "pub"
    public.mkdir()
    (public / "runbook.yaml").write_text("name: pub\ntitle: T\n")
    item_folder(public, "01-a", "unchecked")
    assert R.recorded_waiting(public) == ["01-a"] and R.front_note(public, {}) == ""
    assert "review/index.html" not in front_page.page(public)
    # the review page is never a tracked file of the Runbook
    from cartoagent import runbook as rbmod
    assert rbmod._never_tracked(PAGE) and rbmod._never_tracked("review/reference/01-x.png")


def test_states_without_a_run_and_text_that_is_escaped(tmp_path):
    """Items written here (no notebook was run): the rebuild is one no clean run wrote, so nothing can be accepted
    before `figures verify`; a caption, a title and a file name with HTML in them are shown as text."""
    root = tmp_path / "rb"
    root.mkdir()
    (root / "runbook.yaml").write_text("name: rb\ntitle: T\n")
    with pytest.raises(Exception, match="no display items of the notebook layout"):
        R.states(root)
    for i in range(1, 31):
        d = item_folder(root, f"{i:02d}-it", "unchecked")
        item = json.loads((d / "item.json").read_text())
        item.update(image={"file": "results/panel.panel.png"}, title="A <i>title</i> & more")
        (d / "item.json").write_text(json.dumps(item))
        layout.rebuilt_dir(d, make=True).mkdir()                   # <runbook>/cache/items/<name>/rebuilt
        Image.new("RGB", (60, 30), "white").save(d / "cache/rebuilt/panel.panel.png", dpi=(300, 300))
        if i % 3 == 0:
            (d / "results").mkdir()
            Image.new("RGB", (60, 30), "white" if i % 2 else "black").save(d / "results/panel.panel.png")
    (root / "items/01-it/cache/rebuilt/panel.panel.caption.md").write_text(
        'Shows <script>alert(1)</script> and <img src=x onerror=alert(1)> [x](javascript:alert(1))\n')
    res = R.write(root, runbook="rb")
    rows = {r["name"]: r for r in res["items"]}
    assert len(rows) == 30 and res["summary"].startswith("30 display items: 25 wait to be accepted (20 new, never "
                                                         "accepted; 5 differ")
    # no clean run wrote these rebuilds: verify comes before accept, and a "same" one is not called settled
    assert [c["line"].split()[2] for c in rows["01-it"]["commands"]] == ["verify", "accept"]
    assert rows["03-it"]["state"] == "same" and "a new run may give another image" in rows["03-it"]["detail"]
    assert [c["line"].split()[2] for c in rows["03-it"]["commands"]] == ["verify"]
    assert rows["06-it"]["state"] == "differs"
    text = (root / PAGE).read_text()
    assert text.count('<section class="item" id="item-') == 30 and text.count('<li><a href="#item-') == 30
    assert "<script>alert" not in text and "<img src=x" not in text and "<i>title</i>" not in text
    assert 'href="javascript:' not in text and "A &lt;i&gt;title&lt;/i&gt; &amp; more" in text
    # the Runbook folder is moved: every image and link of the page still leads to a file
    moved = tmp_path / "else where" / "rb2"
    moved.parent.mkdir()
    root.rename(moved)
    from urllib.parse import unquote
    for src in srcs(text):
        assert (moved / "review" / unquote(src)).resolve().is_file(), src
    # ... and none of them lies in the cache: the page still shows its images on a copy without the cache
    import shutil
    shutil.rmtree(moved / "cache")
    for d in moved.glob("items/*/cache"):
        d.unlink()
    for src in srcs(text):
        assert (moved / "review" / unquote(src)).resolve().is_file(), src
    # the note of the Front page names six items and counts the rest
    assert "01-it, 02-it, 03-it, 04-it, 05-it, 06-it and 24 more" in R.front_note(moved, {})


def test_print_size_and_the_caption_file(tmp_path):
    p = tmp_path / "a.png"
    Image.new("RGB", (600, 300), "white").save(p, dpi=(300, 300))
    size = R.print_size(p)
    assert size == {"px": [600, 300], "dpi": 300, "mm": [50.8, 25.4]}
    assert R.size_words(size) == "50.8 × 25.4 mm at 300 dpi (600 × 300 px)"
    q = tmp_path / "b.png"
    Image.new("RGB", (10, 10), "white").save(q)
    assert R.print_size(q)["mm"] is None and "no dpi" in R.size_words(R.print_size(q))
    assert R.print_size(tmp_path / "none.png") is None
    # the caption a plot command wrote beside the image: the rebuilt one first, with or without the plot kind
    item = tmp_path / "items" / "01-a"
    (item / "results").mkdir(parents=True)
    layout.rebuilt_dir(item, make=True).mkdir()
    assert R._caption_file(item, "results/x.panel.png") is None
    (item / "results" / "x.caption.md").write_text("kept words\n")
    assert R._caption_file(item, "results/x.panel.png") == ("kept words", "results/x.caption.md")
    (item / "cache" / "rebuilt" / "x.panel.caption.md").write_text("new words\n")
    assert R._caption_file(item, "results/x.panel.png") == ("new words", "cache/rebuilt/x.panel.caption.md")


def test_summary_line_in_plain_words():
    rows = [{"state": "same", "waits": False}]
    assert R.summary_line(rows) == "1 display item: none waits to be accepted; 1 same as the kept image"
    rows = [{"state": "new", "waits": True}, {"state": "no-rebuild", "waits": False}]
    assert R.summary_line(rows) == ("2 display items: 1 waits to be accepted (1 new, never accepted); 1 no rebuilt "
                                    "image yet")
