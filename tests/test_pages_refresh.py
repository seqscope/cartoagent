"""The pages of a Runbook for a web browser are brought up to date by the commands that change what they list
(index.html, prompt.html and the first cell of the Report notebook).

The rules, one test each: which commands; only the outermost command and never one a notebook step runs; never
with --dry-run; only after exit 0 or after a failed `notebook run`; only when the Runbook has its Front page;
never with CARTOAGENT_PAGES=off; a failure of the writing is one warning and changes neither the exit code nor
the result. Then the commands that write the pages inside their own work: `runbook new`, `runbook commit` (before
it adds files), `runbook share`, `runbook promote` (in the copy) and `report export` (the Prompt page before the
Report page, the Front page after it).

Most tests need no session: the command is a stand-in registered under the real name, so that the whole of
`cli.invoke` runs. The tests at the end run real commands; two of them start a session. No network.
"""
import argparse
import hashlib
import json
import re
import time

import pytest
import yaml

from cartoagent import cli, errors, runbook
from cartoagent import notebook as NBK
from cartoagent import pages as P
from cartoagent.pages import write as pages_write
from helpers import earlier_layout
from helpers import notebooks as NB
from helpers import summary as S
import test_runbook as TR

group_clone = TR.group_clone        # a group repository cloned into the Workspace (no network)

NAME = "toy"
NOT_UPDATED = "the pages were not updated: "
REAL_PARSER = cli.build_parser      # the tests put stand-in commands in its place


def about_pages(out):
    """The warnings of a result that are about the pages (a failed command also lists its own error there)."""
    return [w for w in out["warnings"] if NOT_UPDATED in w]
# section 5.1 of the plan, without the commands that write the pages inside their own work
LISTED = {"notebook new", "notebook run", "notebook backup",
          "figures add", "figures remove", "figures rename", "figures accept", "figures verify", "figures refresh",
          "report recheck", "report convert", "annotate apply", "names approve", "roi review merge"}


@pytest.fixture(autouse=True)
def pages_on(monkeypatch, workspace):
    """The automatic writing is on, whatever the test suite sets, and nothing says a notebook step is running."""
    monkeypatch.chdir(workspace)
    for name in (pages_write.ENV_SWITCH, NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, NBK.ENV_STEP, "JPY_SESSION_NAME",
                 "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def toy(workspace):
    """The small notebook Runbook, everything made without a session, as a personal Runbook. No pages yet."""
    return TR._toy(workspace / "personal").root


@pytest.fixture
def paged(toy):
    """The same Runbook with its pages written."""
    res = pages_write.write_all(toy)
    assert res["problems"] == [] and (toy / P.FRONT_PAGE).is_file()
    return toy


def retitle(root, title="Another title"):
    """Change the Runbook by hand so that its pages are behind."""
    meta = yaml.safe_load((root / "runbook.yaml").read_text())
    meta["title"] = title
    (root / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    return title


def behind(root):
    return [b["page"] for b in pages_write.check(root)]


def tree(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def stand_ins(monkeypatch, commands):
    """Register stand-in commands under real names: {"figures add": function(args)}. Everything else of
    `cli.invoke` is the real code."""
    def build():
        parser = argparse.ArgumentParser(prog="cartoagent")
        parser.add_argument("--json", action="store_true")
        parser.add_argument("-v", "--verbose", action="count", default=0)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--threads", "-t", type=int, default=None)
        top = parser.add_subparsers(dest="command")
        groups = {}
        for words, func in commands.items():
            words, sub, path = words.split(), top, ()
            for w in words[:-1]:
                path += (w,)
                if path not in groups:
                    groups[path] = sub.add_parser(w).add_subparsers(dest=f"{w}_command")
                sub = groups[path]
            p = sub.add_parser(words[-1])
            p.add_argument("--runbook")
            p.add_argument("--restore")
            p.add_argument("--manifest")
            p.add_argument("--out")
            p.set_defaults(func=func)
        return parser
    monkeypatch.setattr(cli, "build_parser", build)


def changing(root, result=None, error=None):
    """A stand-in command: it changes the Runbook (so the pages are behind), then returns or raises."""
    def func(args):
        retitle(root, "Changed by the command")
        if error is not None:
            raise error
        return dict(result or {"done": True})
    return func


def real_commands():
    """Every command of the real parser, with all its words: {"roi review merge", ...}."""
    found = set()

    def walk(parser, words):
        subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not subs and words:
            found.add(" ".join(words))
        for action in subs:
            for name, sub in action.choices.items():
                walk(sub, words + [name])
    walk(cli.build_parser(), [])
    return found


# ================================================================ which commands

def test_the_list_is_the_one_of_the_plan_and_names_real_commands():
    assert set(cli.PAGE_COMMANDS) == LISTED
    # after a failed notebook run too (the cells before the one that failed have run), and after a `figures add`
    # that asks or a `figures verify` that finds a difference: both wrote item.json, and the Front page says
    # while a Display item waits to be accepted (tests/test_figures_review.py)
    assert set(cli.PAGE_COMMANDS_AFTER_FAILURE) == {"notebook run", "figures add", "figures verify"}
    real = real_commands()
    assert LISTED <= real, sorted(LISTED - real)
    # these write the pages inside their own work, so the end-of-command writing does not name them
    assert {"runbook new", "runbook share", "runbook commit", "runbook promote", "runbook index",
            "report export"} <= real
    args = argparse.Namespace(command="roi", roi_command="review", review_command="merge")
    assert cli._full_command_name(args) == "roi review merge" and cli._command_name(args) == "roi review"


@pytest.mark.parametrize("command", sorted(LISTED))
def test_after_each_listed_command_the_pages_are_current(paged, run_json, monkeypatch, command):
    stand_ins(monkeypatch, {command: changing(paged)})
    extra = ["--restore", "20261115-fix"] if command == "notebook backup" else []
    code, out = run_json(*command.split(), "--runbook", NAME, *extra)
    assert code == 0 and out["result"] == {"done": True} and out["warnings"] == []
    assert behind(paged) == []                                   # `runbook index --check` would exit 0
    assert "Changed by the command" in (paged / P.FRONT_PAGE).read_text()
    assert not (paged / P.STATUS_FILE).exists()                  # no status file any more


def test_index_check_agrees_after_a_listed_command(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged)})
    assert run_json("figures", "add", "--runbook", NAME)[0] == 0
    monkeypatch.setattr(cli, "build_parser", REAL_PARSER)        # the real parser again
    code, out = run_json("runbook", "index", NAME, "--check")
    assert code == 0 and out["result"]["behind"] == []


@pytest.mark.parametrize("command", ["notebook status", "runbook check", "plot panel", "report check", "names show",
                                     "figures status", "annotate evidence"])
def test_a_command_not_on_the_list_writes_nothing(paged, run_json, monkeypatch, command):
    stand_ins(monkeypatch, {command: changing(paged)})
    assert run_json(*command.split(), "--runbook", NAME)[0] == 0
    kept = tree(paged)
    assert P.FRONT_PAGE in behind(paged)
    assert tree(paged) == kept


def test_a_copy_for_safety_writes_nothing_but_putting_one_back_does(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"notebook backup": changing(paged)})
    assert run_json("notebook", "backup", "--runbook", NAME)[0] == 0
    assert P.FRONT_PAGE in behind(paged)
    assert run_json("notebook", "backup", "--runbook", NAME, "--restore", "20261115-fix")[0] == 0
    assert behind(paged) == []


# ================================================================ when nothing is written

def test_dry_run_writes_nothing(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged)})
    code, out = run_json("--dry-run", "figures", "add", "--runbook", NAME)
    assert code == 0 and out["warnings"] == []
    kept = tree(paged)
    assert P.FRONT_PAGE in behind(paged) and tree(paged) == kept
    # an option of the command's own that says the same
    args = argparse.Namespace(command="figures", figures_command="add", runbook=NAME, dry_run_promote=True)
    monkeypatch.setitem(cli._DEPTH, "n", 1)
    cli._pages_after(args, {})
    assert P.FRONT_PAGE in behind(paged)


OLD_PAGE = ("<!-- Written by cartoagent (cartoagent runbook index toy). Do not edit: this page is written again "
            "after cartoagent commands run. -->\n<!doctype html>\n<html></html>\n")


def test_a_command_says_which_old_page_it_took_away_and_leaves_a_file_it_did_not_write(paged, run_json,
                                                                                         monkeypatch):
    """The pages are brought up to date at the end of many commands. A page that an earlier version of
    cartoagent wrote is deleted then, with one line that says so. A file of the same name that cartoagent did
    not write (the user's own guide.html, the export `jupyter nbconvert --to html` leaves beside a notebook)
    is never deleted, by any command."""
    mine = {"guide.html": "<html><body>my own notes</body></html>\n",
            "common/01-tiles/notebooks/01-tiles.html": "<!DOCTYPE html>\n<html>nbconvert</html>\n"}
    old = "common/02-loose/notebooks/02-loose.html"
    for rel, text in {**mine, old: OLD_PAGE}.items():
        (paged / rel).write_text(text)
    stand_ins(monkeypatch, {"figures add": changing(paged)})
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["warnings"] == [] and not (paged / old).exists()
    (paged / old).write_text(OLD_PAGE)
    res = pages_write.write_all(paged)
    assert res["removed"] == [old] and res["left"] == sorted(mine, reverse=True)
    for rel, text in mine.items():
        assert (paged / rel).read_text() == text, rel
    # the line a command prints for the page it took away
    (paged / old).write_text(OLD_PAGE)
    args = argparse.Namespace(command="figures", figures_command="add", runbook=NAME)
    monkeypatch.setitem(cli._DEPTH, "n", 1)
    import logging
    heard = []
    handler = logging.Handler(level=logging.INFO)
    handler.emit = heard.append
    logger = logging.getLogger("cartoagent")
    monkeypatch.setattr(logger, "level", logging.INFO)
    logger.addHandler(handler)
    try:
        cli._pages_after(args, {})
    finally:
        logger.removeHandler(handler)
    assert not (paged / old).exists()
    said = [r.getMessage() for r in heard if "removed" in r.getMessage()]
    assert said == [f"removed {old} (a page written by an earlier version of cartoagent; it is no longer made)"]
    for rel, text in mine.items():
        assert (paged / rel).read_text() == text, rel


def test_the_switch_turns_the_writing_off(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged)})
    for value in ("off", "OFF", "0", "no"):
        monkeypatch.setenv(pages_write.ENV_SWITCH, value)
        assert run_json("figures", "add", "--runbook", NAME)[0] == 0
        assert P.FRONT_PAGE in behind(paged), value
    monkeypatch.setenv(pages_write.ENV_SWITCH, "on")
    assert run_json("figures", "add", "--runbook", NAME)[0] == 0
    assert behind(paged) == []


@pytest.mark.parametrize("variable", [NBK.ENV_STEP, NBK.ENV_NOTEBOOK])
def test_a_command_run_by_a_notebook_step_writes_nothing(paged, run_json, monkeypatch, variable):
    # the cell helper runs a step's command with CARTOAGENT_STEP set, inside a session that has
    # CARTOAGENT_NOTEBOOK; the notebook run around it writes the pages once, when it ends
    assert set(cli._STEP_ENV) == {NBK.ENV_STEP, NBK.ENV_NOTEBOOK}
    stand_ins(monkeypatch, {"figures add": changing(paged)})
    monkeypatch.setenv(variable, json.dumps({"notebook": "x"}) if variable == NBK.ENV_STEP else "x.ipynb")
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["warnings"] == []
    assert P.FRONT_PAGE in behind(paged)


def test_only_the_outermost_command_writes(paged, run_json, monkeypatch):
    seen = []

    def inner(args):
        retitle(paged, "Changed by the inner command")
        return {"inner": True}

    def outer(args):
        code, payload = cli.invoke(["figures", "add", "--runbook", NAME])
        seen.append((code, behind(paged)))                        # the inner command has ended; nothing written yet
        return {"outer": True}

    stand_ins(monkeypatch, {"figures add": inner, "plot panel": outer, "figures verify": outer})
    assert run_json("plot", "panel", "--runbook", NAME)[0] == 0                    # the outer one is not listed
    assert seen[-1][0] == 0 and P.FRONT_PAGE in seen[-1][1] and P.FRONT_PAGE in behind(paged)
    assert run_json("figures", "verify", "--runbook", NAME)[0] == 0                # the outer one is listed
    assert P.FRONT_PAGE in seen[-1][1] and behind(paged) == []
    assert cli._DEPTH["n"] == 0


def test_a_failed_command_writes_nothing_except_a_failed_notebook_run(paged, run_json, monkeypatch):
    failed = errors.UserFixableError("cell 3 failed")
    failed.result = {"failed": [{"notebook": "common/01-tiles/notebooks/01-tiles.ipynb"}]}
    # (`figures add` and `figures verify` also write after a failure: tests/test_figures_review.py)
    stand_ins(monkeypatch, {"figures rename": changing(paged, error=errors.UserFixableError("no such item")),
                            "report recheck": changing(paged, error=errors.AmbiguousError("which claim?")),
                            "notebook new": changing(paged, error=ValueError("a bug")),
                            "notebook run": changing(paged, error=failed)})
    for command, exit_code in (("figures rename", 4), ("report recheck", 3), ("notebook new", 1)):
        code, out = run_json(*command.split(), "--runbook", NAME)
        assert code == exit_code and about_pages(out) == []
        assert P.FRONT_PAGE in behind(paged), command
    code, out = run_json("notebook", "run", "--runbook", NAME)
    assert code == 4 and out["message"] == "cell 3 failed" and out["result"] == failed.result
    assert about_pages(out) == []
    assert behind(paged) == []
    # a check of the Display items that finds an image that differs (exit 4) writes the pages: it wrote the
    # item's state, and the Front page says while a Display item waits to be accepted. `figures refresh` that
    # fails writes none
    differs = errors.UserFixableError("1 display item(s) not verified: 02-zoom (kept-changed)")
    for command, written in (("figures verify", True), ("figures refresh", False)):
        stand_ins(monkeypatch, {command: changing(paged, error=differs)})
        retitle(paged, f"Before {command}")
        pages_write.write_all(paged)
        code, out = run_json(*command.split(), "--runbook", NAME)
        assert code == 4 and about_pages(out) == [], command
        assert (P.FRONT_PAGE not in behind(paged)) is written, command


def test_a_usage_error_of_notebook_run_writes_nothing(paged, run_json, monkeypatch):
    def func(args):
        raise errors.UsageError("give --all or notebook names, not both")
    stand_ins(monkeypatch, {"notebook run": func})
    retitle(paged)
    assert run_json("notebook", "run", "--runbook", NAME)[0] == 2
    assert P.FRONT_PAGE in behind(paged)


def test_no_pages_appear_in_a_runbook_without_a_front_page(toy, run_json, monkeypatch, workspace):
    stand_ins(monkeypatch, {"figures add": changing(toy)})
    kept_names = set(tree(toy))
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["warnings"] == []
    # nothing new anywhere, the one cache folder included (it is made with the units, ADR 0021), and no review page
    assert set(tree(toy)) == kept_names and not list(toy.rglob("*.html")) and not (toy / "review").exists()
    # a Runbook of the earlier layout: the same
    monkeypatch.setattr(cli, "build_parser", REAL_PARSER)
    monkeypatch.setenv(pages_write.ENV_SWITCH, "off")
    assert run_json("runbook", "new", "oldone")[0] == 0
    monkeypatch.delenv(pages_write.ENV_SWITCH)
    old = earlier_layout.make(workspace / "personal" / "oldone")
    stand_ins(monkeypatch, {"figures add": changing(old)})
    assert run_json("figures", "add", "--runbook", "oldone")[0] == 0
    assert not list(old.rglob("*.html")) and not (old / "cache").exists()


# ================================================================ a failure of the writing

def test_a_page_writer_that_fails_changes_neither_exit_code_nor_result(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged, result={"name": "panel", "status": "verified"})})

    def broken(root):
        raise RuntimeError("disk full")
    monkeypatch.setattr(pages_write, "write_all", broken)
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["ok"] and out["result"] == {"name": "panel", "status": "verified"}
    assert out["warnings"] == [NOT_UPDATED + "RuntimeError: disk full"]

    # one page that could not be made: the others are written, and it is one warning
    monkeypatch.setattr(pages_write, "write_all",
                        lambda root: {"written": [], "removed": [], "problems": ["index.html: KeyError: 'x'"]})
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["warnings"] == [NOT_UPDATED + "index.html: KeyError: 'x'"]

    # the same for a failed notebook run: its exit code, message and result stay
    failed = errors.UserFixableError("cell 3 failed")
    failed.result = {"failed": ["x"]}
    stand_ins(monkeypatch, {"notebook run": changing(paged, error=failed)})
    monkeypatch.setattr(pages_write, "write_all", broken)
    code, out = run_json("notebook", "run", "--runbook", NAME)
    assert code == 4 and out["message"] == "cell 3 failed" and out["result"] == {"failed": ["x"]}
    assert about_pages(out) == [NOT_UPDATED + "RuntimeError: disk full"]


def test_a_failure_while_finding_the_runbook_is_one_warning(paged, run_json, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged)})

    def lost(args, result):
        raise OSError("no such folder")
    monkeypatch.setattr(cli, "_pages_root", lost)
    code, out = run_json("figures", "add", "--runbook", NAME)
    assert code == 0 and out["result"] == {"done": True}
    assert out["warnings"] == [NOT_UPDATED + "OSError: no such folder"]


def test_the_warning_is_printed_once_for_a_person(paged, capsys, monkeypatch):
    stand_ins(monkeypatch, {"figures add": changing(paged)})

    def broken(root):
        raise RuntimeError("disk full")
    monkeypatch.setattr(pages_write, "write_all", broken)
    with pytest.raises(SystemExit) as e:
        cli.main(["figures", "add", "--runbook", NAME])
    said = capsys.readouterr()
    assert e.value.code == 0
    assert (said.out + said.err).count(NOT_UPDATED) == 1


# ================================================================ which Runbook

def test_the_runbook_is_found_the_way_the_commands_find_it(paged, run_json, monkeypatch, workspace, tmp_path):
    def check(*argv, result=None, env=None, cwd=None):
        retitle(paged, f"Title {time.perf_counter_ns()}")
        stand_ins(monkeypatch, {"figures add": lambda args: dict(result or {})})
        if env:
            monkeypatch.setenv("CARTOAGENT_RUNBOOK", env)
        monkeypatch.chdir(cwd or tmp_path)
        assert P.FRONT_PAGE in behind(paged)
        assert run_json("figures", "add", *argv)[0] == 0
        monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
        return behind(paged) == []

    assert check("--runbook", NAME)                                   # by name
    assert check("--runbook", str(paged))                             # by folder
    assert check("--manifest", str(paged / "figures.yaml"))           # the figures commands
    assert check(env=NAME)
    assert check(result={"folder": str(paged / "items" / "01-panel")})    # a file the command says it wrote
    assert check("--out", str(paged / "common" / "01-tiles" / "results" / "tiles"))
    assert check(cwd=paged / "common" / "01-tiles")                   # run inside the Runbook
    assert not check()                                                # nothing names a Runbook: nothing is written
    assert not check("--runbook", "no-such-runbook")


# ================================================================ `runbook new`

def test_runbook_new_writes_the_pages_of_the_empty_runbook(workspace, run_json, monkeypatch):
    code, out = run_json("runbook", "new", "fresh", "--title", "A fresh look")
    assert code == 0 and out["warnings"] == []
    d = workspace / "personal" / "fresh"
    assert (d / P.FRONT_PAGE).is_file() and (d / P.PROMPT_PAGE).is_file()
    assert not (d / P.GUIDE_PAGE).exists() and not (d / P.STATUS_FILE).exists()
    assert behind(d) == []
    assert "A fresh look" in (d / P.FRONT_PAGE).read_text()
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(d)}
    assert {P.FRONT_PAGE, P.PROMPT_PAGE} <= tracked
    # the check of a fresh Runbook has nothing to say about its pages, also under the public rules
    for public in (None, True):
        rep = runbook.check(d, public=public)
        said = [str(i) for i in rep.issues]
        assert not [i for i in rep.issues if str(i.path).endswith(".html") or " is behind" in i.message
                    or "are behind" in i.message], said
        # nothing sends the agent to the layout of earlier versions (report.yaml, `report build`)
        assert not [s for s in said if "report.yaml" in s or "report build" in s or "Summary page" in s], said
        # what the Front page still needs is named, with the file and the key to fill in
        level = "error" if public else "warning"
        assert f"{level}: runbook.yaml: summary: is empty" in " ".join(said)
        assert f"{level}: prompts/: no prompt" in " ".join(said)
    # with the switch off, no page
    monkeypatch.setenv(pages_write.ENV_SWITCH, "off")
    assert run_json("runbook", "new", "bare")[0] == 0
    bare = workspace / "personal" / "bare"
    assert not list(bare.rglob("*.html")) and not (bare / "cache").exists()


def test_a_page_writer_that_fails_does_not_stop_runbook_new(workspace, run_json, monkeypatch):
    def broken(root):
        raise RuntimeError("disk full")
    monkeypatch.setattr(pages_write, "write_all", broken)
    code, out = run_json("runbook", "new", "fresh")
    assert code == 0 and out["result"]["runbook"] == "fresh"
    assert out["warnings"] == [NOT_UPDATED + "RuntimeError: disk full"]
    assert (workspace / "personal" / "fresh" / "runbook.yaml").is_file()


# ================================================================ `notebook new` (a real command, no session)

def test_notebook_new_adds_the_new_notebook_to_the_front_page(paged, run_json):
    code, out = run_json("notebook", "new", "--common", "late", "--title", "Late steps", "--runbook", NAME)
    assert code == 0, out
    assert out["warnings"] == []
    assert not list(paged.rglob("notebooks/*.html")) and behind(paged) == []
    front = (paged / P.FRONT_PAGE).read_text()
    assert "Late steps" in front and f"cartoagent notebook open {out['result']['notebook']}" in front
    # --dry-run: nothing, not even the notebook
    kept = tree(paged)
    code, out = run_json("--dry-run", "notebook", "new", "--common", "later", "--runbook", NAME)
    assert code == 0 and tree(paged) == kept


# ================================================================ commit, share, promote

def test_commit_writes_the_pages_before_it_adds_files(checkout, group_clone):
    fx = TR._toy(group_clone / "runbooks")
    root = fx.root
    pages_write.write_all(root)
    title = retitle(root, "The title that is committed")
    assert P.FRONT_PAGE in behind(root)

    kept = tree(root)
    dry = runbook.commit(NAME, dry_run=True)
    assert dry["commit"] is None and tree(root) == kept             # --dry-run writes nothing
    res = runbook.commit(NAME, message="toy: first")
    assert res["commit"] and behind(root) == []
    files = TR._git("-C", str(group_clone), "ls-files").split()
    for page in (P.FRONT_PAGE, P.PROMPT_PAGE):
        assert f"runbooks/toy/{page}" in files, page
    assert not [f for f in files if f.endswith((P.GUIDE_PAGE, "01-tiles.html"))]
    assert not [f for f in files if f.endswith("status.js") or "/cache/" in f]
    committed = TR._git("-C", str(group_clone), "show", f"HEAD:runbooks/toy/{P.FRONT_PAGE}")
    assert title in committed and committed == (root / P.FRONT_PAGE).read_text()
    assert TR._git("-C", str(group_clone), "status", "--porcelain").split() == []
    # nothing changed: nothing to commit, and no page is written again
    assert runbook.commit(NAME)["commit"] is None


def test_commit_gives_no_pages_to_a_runbook_without_a_front_page(checkout, group_clone):
    fx = TR._toy(group_clone / "runbooks")
    assert runbook.commit(NAME, message="toy: first")["commit"]
    assert not [f for f in TR._git("-C", str(group_clone), "ls-files").split() if f.endswith(".html")]
    assert not list(fx.root.rglob("*.html"))


def test_share_brings_the_pages_along(checkout, group_clone, paged, workspace):
    retitle(paged, "Shared with the group")
    kept = tree(paged)
    dry = runbook.share(NAME, "lab", dry_run=True)
    assert dry["dry_run"] and tree(paged) == kept
    res = runbook.share(NAME, "lab")
    dest = group_clone / "runbooks" / NAME
    assert res["to"] == str(dest) and not paged.exists()
    assert behind(dest) == [] and "Shared with the group" in (dest / P.FRONT_PAGE).read_text()


def test_a_promoted_copy_has_its_pages_and_passes_the_public_rules(checkout, workspace, run_json):
    fx = TR._toy(workspace / "personal")
    root = fx.root
    TR._sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)        # this group is left out as large
    pages_write.write_all(root)
    assert not (root / P.STATUS_FILE).exists()
    retitle(root, "The promoted title")                                     # the private pages are behind now
    code, out = run_json("runbook", "promote", NAME, "--no-transcripts")
    assert code == 0, out
    assert [w for w in out["result"]["warnings"] if "behind" in w]          # said, and not an error
    dest = checkout / "runbooks" / NAME
    # the pages were written again in the copy
    assert behind(dest) == [] and "The promoted title" in (dest / P.FRONT_PAGE).read_text()
    assert P.FRONT_PAGE in behind(root)                                     # the private copy is not written to
    assert (dest / P.PROMPT_PAGE).is_file() and not (dest / P.GUIDE_PAGE).exists()
    assert not list(dest.rglob("notebooks/*.html"))
    # no status of this computer in the copy
    assert not (dest / "cache").exists() and not list(dest.rglob("status.js"))
    # what was left out is never linked
    assert not (dest / "common/01-tiles/results").exists()
    for page in (P.FRONT_PAGE, P.PROMPT_PAGE):
        text = (dest / page).read_text()
        assert not re.search(r'(?:href|src)="[^"]*01-tiles/results/', text), page
    # the public rules, pages present: no error, and nothing to say about a page
    rep = runbook.check(dest, public=True)
    assert not rep.errors, [str(i) for i in rep.errors]
    assert not [str(i) for i in rep.issues if str(i.path).endswith(".html")]
    for page in dest.rglob("*.html"):
        text = page.read_text()
        assert "/Users/" not in text and "/private/" not in text and "personal/" not in text, page


def test_promote_dry_run_and_a_runbook_without_pages(checkout, workspace, run_json):
    fx = TR._toy(workspace / "personal")
    code, out = run_json("runbook", "promote", NAME, "--no-transcripts")
    assert code == 0, out
    dest = checkout / "runbooks" / NAME
    assert not list(dest.rglob("*.html")) and not (dest / "cache").exists()         # none before, none after
    assert not list(fx.root.rglob("*.html"))


# ================================================================ real runs (a session)

@pytest.fixture
def session():
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")


def test_notebook_run_brings_the_pages_up_to_date_also_when_it_fails(session, workspace, run_json):
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    root = fx.root
    assert run_json("runbook", "index", NAME)[0] == 0                # the pages exist from here on

    code, out = run_json("notebook", "run", "01-tiles", "--runbook", NAME)
    assert code == 0, out
    assert not [w for w in out["warnings"] if w.startswith(NOT_UPDATED)]
    assert behind(root) == []

    # one cell: the pages are current, and bringing them up to date takes well under 2 seconds here
    code, out = run_json("notebook", "run", "01-tiles", "--cells", str(NB.TILES_STEP), "--runbook", NAME)
    assert code == 0, out
    assert behind(root) == []
    retitle(root)
    start = time.perf_counter()
    res = pages_write.refresh_after("notebook run", root)
    assert time.perf_counter() - start < 2.0 and res["warning"] is None and res["written"]

    # a run that fails: the exit code is the run's, and the pages are of now
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS[:2] + ["rows = [1, 2]\nrows[5]"])
    retitle(root, "Changed before a failing run")
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", NAME)
    assert code == 4 and "IndexError" in out["message"]
    assert not [w for w in out["warnings"] if w.startswith(NOT_UPDATED)]
    assert behind(root) == [] and "Changed before a failing run" in (root / P.FRONT_PAGE).read_text()


def test_report_export_writes_the_pages_in_the_order_the_links_need(session, workspace, run_json, monkeypatch):
    fx = S.fixture_summary(workspace / "personal")
    root = fx.root
    assert not list(root.rglob("*.html"))                            # no page of any kind yet
    order = []
    keep = P.write_text

    def noting(path, text):
        order.append(str(path))
        return keep(path, text)
    monkeypatch.setattr(P, "write_text", noting)
    for module in ("prompt_page", "write", "report_cell"):
        mod = __import__(f"cartoagent.pages.{module}", fromlist=["x"])
        if hasattr(mod, "write_text"):
            monkeypatch.setattr(mod, "write_text", noting)

    code, out = run_json("report", "export", "--runbook", NAME)
    assert code == 0, out
    res = out["result"]
    assert not [w for w in res["warnings"] + out["warnings"] if NOT_UPDATED in w]
    page = root / "summary" / "results" / ("report.draft.html" if res["is_draft"] else "report.html")
    assert page.is_file()
    # an export creates the pages of a Runbook that had none
    for rel in (P.FRONT_PAGE, P.PROMPT_PAGE, P.SOURCES_FILE):
        assert (root / rel).is_file(), rel
    assert not (root / P.GUIDE_PAGE).exists() and not (root / P.STATUS_FILE).exists()
    assert behind(root) == []

    def first(rel):
        return next(i for i, p in enumerate(order) if p == str(root / rel))

    def last(rel):
        return max(i for i, p in enumerate(order) if p == str(root / rel))
    # the facts file, then the Prompt page, ... then the Front page
    assert first(P.SOURCES_FILE) < first(P.PROMPT_PAGE) < last(P.FRONT_PAGE)
    assert page.stat().st_mtime_ns >= (root / P.PROMPT_PAGE).stat().st_mtime_ns
    assert (root / P.FRONT_PAGE).stat().st_mtime_ns >= page.stat().st_mtime_ns
    # so every link of the Report page to a page of the Runbook leads somewhere, the Front page among them
    text = page.read_text()
    hrefs = set(re.findall(r'href="(\.\./\.\./[^"#]+\.html)', text))
    assert hrefs == {"../../index.html", "../../prompt.html"}
    for href in hrefs:
        assert (page.parent / href).resolve().is_file(), href
    # the Front page was written after the Report page, so it says which of the two there is
    front = (root / P.FRONT_PAGE).read_text()
    assert ("report.draft.html" in front) == bool(res["is_draft"])

    # `report recheck` is on the list: the Front page follows what was recorded
    monkeypatch.setattr(P, "write_text", keep)
    if res["is_draft"]:
        code, out = run_json("report", "recheck", "--runbook", NAME, "--all", "--note", "Read again; it stands.")
        assert code == 0, out
        assert behind(root) == []


def test_report_export_writes_no_page_with_the_switch_off(session, workspace, run_json, monkeypatch):
    fx = S.fixture_summary(workspace / "personal")
    monkeypatch.setenv(pages_write.ENV_SWITCH, "off")
    code, out = run_json("report", "export", "--runbook", NAME)
    assert code == 0, out
    made = sorted(p.relative_to(fx.root).as_posix() for p in fx.root.rglob("*.html"))
    assert made and all(p.startswith("summary/results/report") for p in made), made
    assert not (fx.root / P.STATUS_FILE).exists()
    assert (fx.root / P.SOURCES_FILE).is_file()                      # the facts file is part of the export itself
