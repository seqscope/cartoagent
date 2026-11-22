"""A command acts on the Runbook folder in front of the user, and its hints name the folder it worked on.

The case (a fresh reader's walk): a Runbook `toy` is in the Workspace, and a copy of it, also a folder named
`toy`, was handed over and lies somewhere else. Every page and hint of the copy says `--runbook toy`. Typed in
a terminal opened inside the copy, that must work on the copy, with one line saying so; typed anywhere else it
means the Workspace's Runbook, as before. A hint that a command prints names the Runbook the way that reaches
the folder it worked on: the name when the name leads there, else the path the user gave.

The Runbook is the fixture of tests/helpers/summary.py (three notebooks, an item, the Report notebook).
"""

import hashlib
import json
import shutil

import pytest

from cartoagent import cli
from cartoagent import notebook as NBK
from cartoagent import runbook as rbmod
from cartoagent.report import shapes
from helpers import summary as S

NOTE_HERE = "Using the Runbook folder you are in"
TILES_UNIT = "common/01-tiles"
TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"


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
def text(capsys):
    """Run `cartoagent ARGS` as a person does: (exit code, stdout, stderr)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main([str(a) for a in args])
        cap = capsys.readouterr()
        return e.value.code, cap.out, cap.err
    return _run


@pytest.fixture
def two(workspace, monkeypatch, tmp_path):
    """(the Runbook `toy` of the Workspace, a copy of it in another place, also a folder named `toy`). The
    current folder is a third place."""
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    home = S.fixture_summary(workspace / "personal").root
    copy = tmp_path / "handed over" / "toy"
    shutil.copytree(home, copy)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    return home, copy


def tree(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def said_here(err, warnings, home, copy):
    """The note, two short lines: which folder is used, and where the other Runbook of that name is. It is
    good news, so it is not marked as a warning; under --json it is kept in `warnings`, as one entry."""
    lines = err.splitlines()
    at = [i for i, line in enumerate(lines) if NOTE_HERE in line]
    assert len(at) == 1, err
    assert lines[at[0]] == f"{NOTE_HERE}: {copy.resolve()}"
    assert lines[at[0] + 1] == f"(another Runbook named toy is at {home}; it is not touched)"
    assert not [line for line in lines[at[0]:at[0] + 2] if "WARNING" in line or "cartoagent]" in line]
    assert [w for w in warnings if NOTE_HERE in w] == [lines[at[0]] + "\n" + lines[at[0] + 1]]
    return True


# ------------------------------------------------------------------------------------------------ the one place

def test_find_gives_the_folder_the_user_stands_in(two, monkeypatch, caplog):
    home, copy = two
    assert rbmod.find("toy") == ("personal", home)                    # from elsewhere: as before, and nothing said
    assert not [r for r in caplog.records if NOTE_HERE in r.getMessage()]
    for inside in (copy, copy / "common" / "01-tiles" / "notebooks"):
        monkeypatch.chdir(inside)
        rbmod.new_command()
        assert rbmod.find("toy") == ("personal", copy.resolve())
    said = [r.getMessage() for r in caplog.records if NOTE_HERE in r.getMessage()]
    assert len(said) == 2 and str(home) in said[0]                    # once for each command
    assert rbmod.find("toy") == ("personal", copy.resolve()) and len(caplog.records) == 2   # not said twice
    # a place asked for by name is that place
    assert rbmod.find("toy", "personal") == ("personal", home)
    # the folder above the copy: the folder named toy that is in front of the user
    monkeypatch.chdir(copy.parent)
    rbmod.new_command()
    assert rbmod.find("toy") == ("personal", copy.resolve())
    assert "in the current folder" in caplog.records[-1].getMessage()


def test_a_copy_in_a_renamed_folder_is_still_the_runbook_its_pages_name(two, monkeypatch, caplog):
    """Review: a copy whose folder was renamed ("toy 2", an unpacked archive) still prints `--runbook toy` on
    its pages, and that command, typed inside it, silently acted on the Workspace's Runbook. The name of its
    runbook.yaml counts as its name."""
    home, copy = two
    other = copy.parent / "toy 2"
    copy.rename(other)
    assert "name: toy" in (other / "runbook.yaml").read_text()
    monkeypatch.chdir(other / "summary")
    rbmod.new_command()
    assert rbmod.find("toy") == ("personal", other.resolve())
    said = [r.getMessage() for r in caplog.records if NOTE_HERE in r.getMessage()]
    assert len(said) == 1 and str(home) in said[0] and str(other.resolve()) in said[0]
    assert rbmod.reach(other) == "toy"                                # the name on its pages reaches it from here
    # a Runbook of another name (folder and runbook.yaml): the name means what it meant
    text = (other / "runbook.yaml").read_text().replace("name: toy", "name: something-else")
    (other / "runbook.yaml").write_text(text)
    caplog.clear()
    rbmod.new_command()
    assert rbmod.find("toy") == ("personal", home)
    assert not [r for r in caplog.records if NOTE_HERE in r.getMessage()]
    # and a copy with no Runbook of that name anywhere else is used without a word
    lone = other.parent / "only-here"
    other.rename(lone)
    monkeypatch.chdir(lone)
    assert rbmod.find("only-here") == ("personal", lone.resolve())
    assert not [r for r in caplog.records if NOTE_HERE in r.getMessage()]


def test_a_shell_with_session_variables_changes_nothing(two, monkeypatch, caplog):
    """Review: with CARTOAGENT_RECORD_ROOT (or the notebook variables) set in the shell, the rule was switched
    off without a word and a command typed inside the copy wrote into the Workspace's Runbook. The rule no
    longer reads the environment; the cell helper asks for the other answer by a keyword."""
    home, copy = two
    monkeypatch.chdir(copy / "common" / "01-tiles" / "notebooks")
    for name in (NBK.ENV_NOTEBOOK, "CARTOAGENT_STEP", "CARTOAGENT_RECORD_ROOT"):
        monkeypatch.setenv(name, str(copy / TILES_NB))
    rbmod.new_command()
    assert rbmod.find("toy") == ("personal", copy.resolve())
    assert len([r for r in caplog.records if NOTE_HERE in r.getMessage()]) == 1
    # what the cell helper asks: where the name leads from the places cartoagent keeps Runbooks, without a word
    caplog.clear()
    rbmod.new_command()
    assert rbmod.find("toy", here=False) == ("personal", home)
    assert not caplog.records


def test_a_lookup_that_only_words_a_hint_says_nothing(two, monkeypatch, caplog):
    """Review (must-fix): the line "using the Runbook folder you are in ... this command does not touch it" was
    printed by commands that worked on the Workspace's Runbook, because the lookup that words a hint said it."""
    home, copy = two
    monkeypatch.chdir(copy)
    rbmod.new_command()
    assert rbmod.reach(home) == str(home) and rbmod.reach(copy) == "toy"
    assert rbmod.find("toy", say=False) == ("personal", copy.resolve())
    assert not [r for r in caplog.records if NOTE_HERE in r.getMessage()]


def test_a_stray_folder_with_a_runbook_yaml_does_not_take_the_name(two, monkeypatch, caplog):
    """Review: a folder that merely holds a subfolder `toy` with some file runbook.yaml took the command. A bare
    name must be a Runbook's folder (its runbook.yaml has a `name:`); a path written out is taken at its word."""
    home, copy = two
    stray = copy.parent.parent / "unrelated" / "toy"
    stray.mkdir(parents=True)
    (stray / "runbook.yaml").write_text("title: not a Runbook\n")
    monkeypatch.chdir(stray.parent)
    assert rbmod.find("toy") == ("personal", home)
    assert rbmod.find("./toy") == ("personal", stray.resolve())
    assert not [r for r in caplog.records if NOTE_HERE in r.getMessage()]    # only one Runbook was in question


def test_commands_on_the_other_runbook_do_not_say_the_line(two, run, text, monkeypatch):
    """Standing in the copy: a path to the Workspace's Runbook, `runbook check NAME --location personal` and
    `runbook promote NAME` work on the Workspace's Runbook and must not say that they use the copy."""
    home, copy = two
    monkeypatch.chdir(copy)
    code, res, err = run("notebook", "status", "--runbook", home)
    assert code == 0 and NOTE_HERE not in err and not any(NOTE_HERE in w for w in res["warnings"])
    code, out, err = text("notebook", "status", "--runbook", home)
    assert f"Runbook folder: {home}" in out.splitlines()[1]           # the folder the answer is about
    code, out, err = text("runbook", "check", "toy", "--location", "personal")
    assert NOTE_HERE not in err and "toy (personal rules)" in out + err
    code, res, err = run("runbook", "promote", "toy", "--no-transcripts", "--check-only")
    assert NOTE_HERE not in err and not any(NOTE_HERE in w for w in (res.get("warnings") or []))
    # with no name at all, inside the Runbook: that Runbook
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    code, res, err = run("runbook", "index")
    assert code == 0 and res["result"]["path"] == str(copy.resolve()) and not (home / "index.html").exists()
    code, res, err = run("names", "check")
    assert "pass --runbook" not in json.dumps(res)
    monkeypatch.chdir(copy.parent.parent / "elsewhere")
    code, res, err = run("runbook", "index")
    assert code == 4 and "inside the Runbook's folder" in res["message"]


def test_how_a_hint_names_the_runbook(two, monkeypatch):
    home, copy = two
    assert rbmod.reach(home) == "toy" and rbmod.option(home) == " --runbook toy"
    # the copy from elsewhere: the name would lead to the Workspace's Runbook, so the path
    assert rbmod.reach(copy) == f"'{copy.resolve()}'"                  # quoted for the shell (a space in it)
    assert rbmod.option(None) == ""
    # standing in the copy, the name leads to it
    monkeypatch.chdir(copy / "summary")
    assert rbmod.reach(copy) == "toy"
    assert rbmod.reach(home) == f"{home}"                             # and no longer to the other one


# ------------------------------------------------------------------------------------------------ through the CLI

def test_notebook_status_and_made_by_read_the_copy(two, run, monkeypatch):
    home, copy = two
    shutil.rmtree(home / TILES_UNIT)                                  # the two now differ
    code, res, err = run("notebook", "status", "--runbook", "toy")
    assert code == 0 and TILES_NB not in [n["notebook"] for n in res["result"]["notebooks"]]
    assert NOTE_HERE not in err and not any(NOTE_HERE in w for w in res["warnings"])

    monkeypatch.chdir(copy / "items")
    code, res, err = run("notebook", "status", "--runbook", "toy")
    assert code == 0 and TILES_NB in [n["notebook"] for n in res["result"]["notebooks"]]
    assert said_here(err, res["warnings"], home, copy)
    code, res, err = run("notebook", "made-by", "common/01-tiles/results/tiles.tsv", "--runbook", "toy")
    assert code == 0, res
    (a,) = res["result"]["results"]
    assert a["exists"] is True and a["notebook"] == TILES_NB
    assert a["to_try"].endswith(" --runbook toy")                     # typed here, the name leads to the copy
    assert said_here(err, res["warnings"], home, copy)


def test_notebook_backup_copies_the_copy(two, run, monkeypatch):
    home, copy = two
    before = tree(home)
    monkeypatch.chdir(copy)
    code, res, err = run("notebook", "backup", TILES_UNIT, "--label", "before-change", "--runbook", "toy")
    assert code == 0, res
    assert list((copy / "backups").iterdir()) and not (home / "backups").exists() and tree(home) == before
    assert said_here(err, res["warnings"], home, copy)
    code, res, _ = run("notebook", "backup", "--list", "--runbook", "toy")
    assert code == 0 and len(res["result"]["backups"]) == 1


def test_notebook_open_and_run_name_the_copy(two, run, monkeypatch):
    home, copy = two
    before = tree(home)
    monkeypatch.chdir(copy)
    code, res, err = run("--dry-run", "notebook", "open", "01-tiles", "--runbook", "toy")
    assert code == 0, res
    assert str(copy.resolve()) in json.dumps(res["result"]) and str(home) not in json.dumps(res["result"])
    assert said_here(err, res["warnings"], home, copy)
    shutil.rmtree(home / TILES_UNIT)
    code, res, err = run("--dry-run", "notebook", "run", "01-tiles", "--runbook", "toy")
    assert code == 0 and res["result"]["would_run"] == [TILES_NB]     # the Workspace's Runbook no longer has it
    assert said_here(err, res["warnings"], home, copy)
    assert {k: v for k, v in tree(home).items()} == {k: v for k, v in before.items()
                                                    if not k.startswith(TILES_UNIT + "/")}


def test_runbook_index_and_check_work_on_the_copy(two, run, monkeypatch):
    home, copy = two
    before = tree(home)
    monkeypatch.chdir(copy)
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    code, res, err = run("runbook", "index", "toy")
    assert code == 0, res
    assert res["result"]["path"] == str(copy.resolve()) and (copy / "index.html").is_file()
    assert not (home / "index.html").exists() and tree(home) == before
    assert said_here(err, res["warnings"], home, copy)
    import re

    def errors_of(err):
        return int(re.search(r"toy \(\w+ rules\): (\d+) error\(s\)", err).group(1))

    monkeypatch.chdir(copy.parent.parent / "elsewhere")
    code, res, err = run("runbook", "check", "toy")                   # from elsewhere: the Workspace's, as before
    at_home = errors_of(err)
    assert NOTE_HERE not in err
    (copy / "runbook.yaml").write_text((copy / "runbook.yaml").read_text() + "status: no-such-status\n")
    monkeypatch.chdir(copy)
    code, res, err = run("runbook", "check", "toy")                   # the copy has one more thing wrong
    assert code == 4 and errors_of(err) == at_home + 1 and "no-such-status" in err
    assert said_here(err, res["warnings"], home, copy)


def test_figures_verify_works_on_the_copy(two, run, monkeypatch):
    home, copy = two
    shutil.rmtree(home / "items")
    (home / "figures.yaml").unlink(missing_ok=True)
    monkeypatch.chdir(copy)
    code, res, err = run("--dry-run", "figures", "items", "--runbook", "toy")
    assert code == 0, res
    assert S.ITEM_NAME in json.dumps(res["result"])                   # the item only the copy still has
    assert said_here(err, res["warnings"], home, copy)


def test_report_export_and_recheck_on_the_copy_and_their_hints(two, run, text, monkeypatch):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    home, copy = two
    before = tree(home)
    f = shapes.files(copy.resolve())

    # standing in the copy: the name is the copy, and so the hints may use the name
    monkeypatch.chdir(copy / "summary")
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["is_draft"] is True and r["draft"] == str(f["draft"]) and f["draft"].is_file()
    assert tree(home) == before and not shapes.files(home)["draft"].exists()
    assert said_here(err, res["warnings"], home, copy)
    assert all("--runbook toy" in line for line in r["next"] if "cartoagent " in line)
    # without --runbook, inside the Runbook: the same folder
    code, res, _ = run("report", "recheck", "--claim", "c_size", "--note", "Read again.", "--by", "user")
    assert code == 0 and res["result"]["file"] == str(f["checked"]) and not shapes.files(home)["checked"].exists()
    assert res["result"]["next"] == ["cartoagent report export --runbook toy"]

    # from elsewhere, the copy given by its path: every hint prints that path, never the bare name
    monkeypatch.chdir(copy.parent.parent / "elsewhere")
    code, out, err = text("report", "export", "--runbook", copy)
    assert code == 0, err
    assert NOTE_HERE not in err
    last = out.rstrip("\n").split("\n\n")[-1].splitlines()
    assert last[0].startswith(f"DRAFT report written: {f['draft']} (")
    hints = [line.strip() for line in out.splitlines() if line.strip().startswith("cartoagent ")]
    assert hints and all(line.endswith(f"--runbook '{copy}'") for line in hints), hints
    assert "--runbook toy" not in out
    code, out, err = text("notebook", "status", "--runbook", copy)
    assert code == 0 and "--runbook toy" not in out
    code, res, err = run("report", "recheck", "--runbook", copy, "--claim", "c_size", "--note", "Read again.")
    assert code == 0 and res["result"]["next"] == [f"cartoagent report export --runbook '{copy}'"]
    assert tree(home) == before
