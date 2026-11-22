"""`cartoagent runbook index NAME [--check]`: the command that writes the pages of a Runbook for a web browser
(index.html, the Front page, and prompt.html, the Prompt page) and takes away the files of earlier versions
(guide.html, the page beside each notebook, cache/status.js). No kernel, no network; every Runbook is written
here, in a Workspace of its own. What the pages say is tested with the pages themselves (tests/test_pages_*)."""
import hashlib

import pytest
import yaml

from cartoagent import cli
from helpers import earlier_layout
from helpers import notebooks as NB

NAME = "toy-index"
PAGES = ["prompt.html", "index.html"]
OLD = ["guide.html", "cache/status.js", "common/01-tiles/notebooks/01-tiles.html"]


@pytest.fixture
def toy(workspace):
    """The small notebook Runbook of tests/helpers/notebooks.py, with a prompt, as a personal Runbook."""
    fx = NB.fixture_runbook(workspace / "personal", name=NAME)
    (fx.root / "prompts").mkdir()
    (fx.root / "prompts" / "2026-11-21-tiles.md").write_text("> Make two tiles and a panel.\n")
    meta = yaml.safe_load((fx.root / "runbook.yaml").read_text())
    meta["prompt"] = {"file": "prompts/2026-11-21-tiles.md", "summary": ["Make two tiles.", "Make a panel."]}
    (fx.root / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    return fx.root


def files_of(folder, skip=()):
    """{file relative to the folder: a digest of its bytes}, without the files named in `skip`."""
    out = {}
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        if p.is_file() and rel not in skip:
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def text_run(capsys, *args):
    """Run `cartoagent ARGS` in-process; returns (exit code, what it printed)."""
    with pytest.raises(SystemExit) as e:
        cli.main(list(args))
    got = capsys.readouterr()
    return e.value.code, got.out + got.err


OLD_PAGE = ("<!-- Written by cartoagent (cartoagent runbook index toy-index). Do not edit: this page is written "
            "again after cartoagent commands run. -->\n<!doctype html>\n")


def _old_files(root):
    """The files earlier versions of cartoagent wrote, each beginning as they began."""
    for rel in OLD:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("window.RUNBOOK_STATUS = {};\n" if rel.endswith(".js") else OLD_PAGE)


# ---------------------------------------------------------------- writing

def test_index_writes_the_two_pages(toy, run_json):
    before = files_of(toy)
    code, out = run_json("runbook", "index", NAME)
    assert code == 0 and out["ok"]
    res = out["result"]
    assert res["runbook"] == NAME and res["location"] == "personal" and res["path"] == str(toy)
    assert sorted(res["pages"]) == sorted(PAGES) and res["warnings"] == []
    assert set(PAGES) <= set(res["written"])
    assert "status_file" not in res and res.get("removed", []) == []
    for page in PAGES:
        assert (toy / page).is_file()
    # only files are read: nothing that was there is changed; the new files are the pages
    after = files_of(toy)
    assert {k: after[k] for k in before} == before
    assert set(after) - set(before) == set(PAGES)
    assert not (toy / "cache" / "status.js").exists()


def test_index_takes_away_the_files_of_earlier_versions(toy, run_json, capsys):
    _old_files(toy)
    code, said = text_run(capsys, "runbook", "index", NAME)
    assert code == 0
    for rel in OLD:
        assert not (toy / rel).exists(), rel
    why = "(a page written by an earlier version of cartoagent; it is no longer made)"
    assert f"removed guide.html {why}" in said
    assert f"removed common/01-tiles/notebooks/01-tiles.html {why}" in said
    # a file in such a place that cartoagent did not write is left, and the command says so
    mine = "<html><body>my own export</body></html>\n"
    for rel in ("guide.html", "common/01-tiles/notebooks/01-tiles.html"):
        (toy / rel).write_text(mine)
    code, said = text_run(capsys, "runbook", "index", NAME)
    assert code == 0 and "removed" not in said
    for rel in ("guide.html", "common/01-tiles/notebooks/01-tiles.html"):
        assert (toy / rel).read_text() == mine
        assert f"left as it is: {rel} (cartoagent did not write this file" in said
    (toy / "guide.html").unlink()
    (toy / "common/01-tiles/notebooks/01-tiles.html").unlink()
    # a result file that is HTML is not a page and stays
    (toy / "common/01-tiles/results/flow.sankey.html").write_text("<html></html>")
    assert run_json("runbook", "index", NAME)[0] == 0
    assert (toy / "common/01-tiles/results/flow.sankey.html").is_file()


def test_a_second_run_writes_no_page(toy, run_json):
    run_json("runbook", "index", NAME)
    pages = files_of(toy)
    code, out = run_json("runbook", "index", NAME)
    assert code == 0 and out["result"]["written"] == [] and sorted(out["result"]["pages"]) == sorted(PAGES)
    assert files_of(toy) == pages


def test_what_the_command_prints(toy, capsys):
    code, said = text_run(capsys, "runbook", "index", NAME)
    assert code == 0
    assert "wrote index.html" in said and "wrote prompt.html" in said
    assert "status.js" not in said and "guide" not in said
    last = [ln for ln in said.splitlines() if ln.strip()][-1]
    assert last == f"To start reading, open this file in a web browser (double-click it): {toy / 'index.html'}"
    code, said = text_run(capsys, "runbook", "index", NAME)
    assert code == 0 and "2 page(s) were already up to date" in said and "wrote index.html" not in said


def test_the_place_on_this_computer_is_printed_but_never_written_into_a_page(toy, run_json):
    code, out = run_json("runbook", "index", NAME)
    for page in out["result"]["pages"]:
        text = (toy / page).read_text(encoding="utf-8")
        assert str(toy) not in text and str(toy.parent) not in text
        assert '.ipynb"' not in text                     # a page links to pages and result files, never a notebook


# ---------------------------------------------------------------- --check and --dry-run

def test_check_exits_4_after_runbook_yaml_changes_and_0_after_index(toy, run_json):
    code, out = run_json("runbook", "index", NAME, "--check")
    assert code == 4 and out["error"] == "UserFixableError"       # nothing is written yet
    assert {b["page"]: b["why"] for b in out["result"]["behind"]} == {p: "not written yet" for p in PAGES}
    assert f"cartoagent runbook index {NAME}" in out["message"]
    assert not (toy / "index.html").exists()

    assert run_json("runbook", "index", NAME)[0] == 0
    code, out = run_json("runbook", "index", NAME, "--check")
    assert code == 0 and out["result"] == {"runbook": NAME, "location": "personal", "path": str(toy),
                                           "checked": True, "behind": []}

    meta = yaml.safe_load((toy / "runbook.yaml").read_text())
    meta["title"] = "Two tiles and one panel"
    (toy / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    kept = files_of(toy)
    code, out = run_json("runbook", "index", NAME, "--check")
    assert code == 4
    behind = {b["page"]: b["why"] for b in out["result"]["behind"]}
    assert behind["index.html"] == "not what would be written now"
    assert files_of(toy) == kept                                  # --check writes nothing

    code, out = run_json("runbook", "index", NAME)
    assert code == 0 and "index.html" in out["result"]["written"]
    assert "Two tiles and one panel" in (toy / "index.html").read_text(encoding="utf-8")
    assert run_json("runbook", "index", NAME, "--check")[0] == 0


def test_check_says_which_pages_are_behind(toy, run_json, capsys):
    run_json("runbook", "index", NAME)
    (toy / "prompt.html").unlink()
    code, said = text_run(capsys, "runbook", "index", NAME, "--check")
    assert code == 4
    assert "behind: prompt.html (not written yet)" in said
    assert f"cartoagent runbook index {NAME}" in said
    assert not (toy / "prompt.html").exists()


def test_dry_run_writes_nothing_and_exits_0(toy, capsys):
    kept = files_of(toy)
    code, said = text_run(capsys, "--dry-run", "runbook", "index", NAME)
    assert code == 0 and "would write 2 page(s); nothing was written (--dry-run)" in said
    assert files_of(toy) == kept


# ---------------------------------------------------------------- other Runbooks

def test_a_runbook_made_by_runbook_new(workspace, run_json):
    assert run_json("runbook", "new", "first-look", "--personal")[0] == 0
    folder = workspace / "personal" / "first-look"
    assert not (folder / "README.md").exists()
    code, out = run_json("runbook", "index", "first-look")
    assert code == 0 and out["result"]["warnings"] == []
    assert set(PAGES) <= set(out["result"]["pages"])
    assert run_json("runbook", "index", "first-look", "--check")[0] == 0
    # the pages are tracked files like any other, and the check of the Runbook does not count them as errors
    code, out = run_json("runbook", "check", "first-look")
    assert code == 0
    assert not [i for i in out["result"]["warnings"] if i["path"] in PAGES]


def test_an_earlier_layout_runbook(workspace, run_json):
    assert run_json("runbook", "new", "older", "--personal")[0] == 0
    folder = earlier_layout.make(workspace / "personal" / "older")
    code, out = run_json("runbook", "index", "older")
    assert code == 0 and out["result"]["warnings"] == []
    assert not [p for p in out["result"]["pages"] if p.startswith(("common/", "items/", "summary/"))]
    assert (folder / "index.html").is_file()
    assert run_json("runbook", "index", "older", "--check")[0] == 0


def test_the_public_copy_is_named_with_location(toy, checkout, run_json):
    import shutil
    shutil.copytree(toy, checkout / "runbooks" / NAME)
    code, out = run_json("runbook", "index", NAME, "--location", "public")
    assert code == 0 and out["result"]["location"] == "public"
    assert (checkout / "runbooks" / NAME / "index.html").is_file() and not (toy / "index.html").exists()


def test_the_runbook_is_also_named_with_the_option(toy, run_json):
    """`--runbook NAME` names the Runbook as it does for `report export` and `notebook status`."""
    code, out = run_json("runbook", "index", "--runbook", NAME)
    assert code == 0 and out["result"]["runbook"] == NAME and out["result"]["written"] == PAGES
    assert (toy / "index.html").is_file()
    assert run_json("runbook", "index", "--runbook", NAME, "--check")[0] == 0
    assert run_json("runbook", "index", NAME, "--runbook", NAME)[0] == 0        # the same name twice is one name
    code, out = run_json("runbook", "index", NAME, "--runbook", "another")
    assert code == 4 and "two Runbooks were named" in out["message"]
    code, out = run_json("runbook", "index", "--runbook", "no-such-runbook")
    assert code == 4 and not out["ok"]


def test_an_unknown_runbook_exits_4(workspace, run_json):
    code, out = run_json("runbook", "index", "no-such-runbook")
    assert code == 4 and not out["ok"]
    code, out = run_json("runbook", "index", "no-such-runbook", "--check")
    assert code == 4 and "result" not in out


def _help(name):
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if getattr(a, "choices", None) and "runbook" in a.choices)
    group = sub.choices["runbook"]
    cmd = next(a for a in group._actions if getattr(a, "choices", None) and name in a.choices).choices[name]
    return " ".join(cmd.format_help().split())


def test_the_help_says_what_is_written_and_that_nothing_is_run():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["runbook", "index", "--no-such-option"])
    text = _help("index")
    for words in ("index.html", "prompt.html", "No notebook is run", "--check", "exit 4"):
        assert words in text
    assert "guide.html" not in text and "status.js" not in text


def test_the_help_of_new_and_check_names_no_readme_sections():
    assert "It has no README.md" in _help("new")
    text = _help("check")
    assert "prompt" in text and "Open questions" not in text and "README" not in text
