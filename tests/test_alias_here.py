"""An Alias belongs to its Runbook: where a command is typed decides whether the name is known.

The case (met by the owner): `cartoagent info kidney-sc`, typed in a terminal, ended with "unknown dataset
'kidney-sc'", although a Runbook gives that name to a Dataset. Two rules follow, both in the one place a Dataset
word is resolved (cartoagent.dataset.open_dataset):

- typed inside a Runbook's folder (at its top or in any folder below), with no `--runbook`, no
  `$CARTOAGENT_RUNBOOK` and no `--out` inside another Runbook, the Aliases of that Runbook are known, and what is
  opened is what `--runbook NAME` opens;
- typed elsewhere, the error names the Runbooks that give the word to a Dataset and the command to type.
"""

import json
import shutil

import pytest
import yaml

from cartoagent import cli
from cartoagent import dataset as D
from cartoagent import runbook as rbmod
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError
from test_dataset import env, make_single, store  # noqa: F401  (fixtures)

OLD_SENTENCE = "not a Runbook Alias, a local Catalog, a Catalog URL or a CartoStore id"


def _runbook(base, name, datasets, own_name=None):
    folder = base / name
    (folder / "common" / "01-look" / "cache").mkdir(parents=True)
    (folder / "runbook.yaml").write_text(yaml.safe_dump({"name": own_name or name, "title": name,
                                                         "datasets": datasets}))
    return folder


@pytest.fixture
def place(store, checkout, workspace, monkeypatch, tmp_path):  # noqa: F811
    """A personal Runbook `rb-a` (Alias kid -> the CartoStore id toy-single), a second Catalog `other` for the
    Runbooks a test adds, and the current folder outside every Runbook."""
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    a = _runbook(workspace / "personal", "rb-a", {"kid": "toy-single"})
    other = make_single(tmp_path / "data" / "other", id_="toy-other")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    rbmod.new_command()
    return {"a": a, "other": other, "elsewhere": elsewhere, "public": checkout / "runbooks",
            "personal": workspace / "personal"}


@pytest.fixture
def run(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, the JSON payload, what was printed for a person)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *[str(a) for a in args]])
        cap = capsys.readouterr()
        out = cap.out.strip().splitlines()
        assert len(out) == 1, out
        return e.value.code, json.loads(out[0]), cap.err
    return _run


def _record(ds):
    """The Dataset part of a Record, without the time-dependent parts (there are none today; kept as is)."""
    return json.loads(json.dumps(ds.provenance_record(), default=str))


# ------------------------------------------------------------------------------------------------ standing inside

def test_inside_the_runbook_its_alias_is_known_and_the_record_is_the_same(place, monkeypatch):
    named = open_dataset("kid", runbook="rb-a")
    for inside in (place["a"], place["a"] / "common" / "01-look" / "cache"):
        monkeypatch.chdir(inside)
        ds = open_dataset("kid")
        assert (ds.name, ds.alias, ds.id, ds.runbook) == ("kid", "kid", "toy-single", "rb-a")
        assert ds.runbook_dir == named.runbook_dir and ds.catalog_url == named.catalog_url
        assert _record(ds) == _record(named)                 # what a Record holds is what --runbook rb-a gives
        assert ds.describe()["runbook"] == "rb-a"
    # a word that is not an Alias is opened as before, and the error for an unknown word lists the Aliases
    assert open_dataset("toy-single").alias is None
    with pytest.raises(UserFixableError, match="Aliases of runbook rb-a: kid"):
        open_dataset("kidd")


def test_inside_through_the_command_line(place, run, monkeypatch):
    code, res, _ = run("info", "kid")
    assert code == 4
    monkeypatch.chdir(place["a"] / "common")
    code, res, err = run("info", "kid")
    assert code == 0, res
    assert res["result"]["alias"] == "kid" and res["result"]["runbook"] == "rb-a"
    assert "Using the Runbook folder" not in err             # one Runbook of that name: nothing more to say
    code, named, _ = run("info", "kid", "--runbook", "rb-a")
    assert code == 0 and named["result"] == res["result"]


def test_a_copy_elsewhere_says_which_folder_is_used(place, monkeypatch, tmp_path, caplog):
    """The Runbook the user stands in is a copy; the same name leads elsewhere from other folders. The Alias is
    read from the copy, and the two lines the other commands print say so. A renamed copy keeps the name its
    pages print."""
    copy = tmp_path / "handed over" / "rb-a 2"
    shutil.copytree(place["a"], copy)
    (copy / "runbook.yaml").write_text(yaml.safe_dump({"name": "rb-a", "datasets": {"kid": str(place["other"])}}))
    monkeypatch.chdir(copy)
    rbmod.new_command()
    with caplog.at_level("INFO", logger="cartoagent"):
        ds = open_dataset("kid")
    assert ds.runbook == "rb-a" and ds.runbook_dir == copy.resolve() and "other" in str(ds.catalog_url)
    said = [r.getMessage() for r in caplog.records if "Using the Runbook folder you are in" in r.getMessage()]
    assert len(said) == 1 and str(place["a"]) in said[0]
    # a word that is no Alias does not make the command talk about Runbooks
    caplog.clear()
    rbmod.new_command()
    open_dataset("toy-single")
    assert not [r for r in caplog.records if "Using the Runbook folder" in r.getMessage()]


def test_runbook_option_and_environment_win_over_the_folder(place, monkeypatch):
    _runbook(place["personal"], "rb-b", {"kid": str(place["other"])})
    monkeypatch.chdir(place["a"])
    assert open_dataset("kid").id == "toy-single"
    ds = open_dataset("kid", runbook="rb-b")
    assert ds.runbook == "rb-b" and "other" in str(ds.catalog_url)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "rb-b")
    ds = open_dataset("kid")
    assert ds.runbook == "rb-b" and "other" in str(ds.catalog_url)
    assert open_dataset("kid", runbook="rb-a").id == "toy-single"      # the option wins over the variable
    monkeypatch.delenv("CARTOAGENT_RUNBOOK")
    # an --out path inside another Runbook still names that Runbook
    ds = open_dataset("kid", out=str(place["personal"] / "rb-b" / "common" / "01-look" / "cache" / "x"))
    assert ds.runbook == "rb-b"


def test_a_folder_that_is_not_a_readable_runbook_changes_nothing(place, monkeypatch, tmp_path, caplog):
    """Safe form: without --runbook, a runbook.yaml above the current folder that cannot be used (a mistake in
    it, or some other file of that name) must not break a command that worked before."""
    stray = tmp_path / "stray"
    (stray / "sub").mkdir(parents=True)
    (stray / "runbook.yaml").write_text("- not\n- a mapping\n")
    monkeypatch.chdir(stray / "sub")
    assert open_dataset("toy-single").id == "toy-single"
    assert [r for r in caplog.records if "not used to look up names" in r.getMessage()]
    with pytest.raises(UserFixableError, match="expected a mapping"):
        open_dataset("toy-single", runbook=str(stray))                # named: the mistake is an error, as before


def test_an_alias_that_means_something_else_outside_is_said(place, monkeypatch, caplog):
    """Standing in a Runbook must not change quietly which Dataset a word reads: an Alias that is also a
    CartoStore id, or a folder in the current folder, is opened as the Alias with one warning that says so and
    how to ask for the other. With --runbook the Runbook was asked for and nothing is added."""
    _runbook(place["personal"], "rb-c", {"toy-single": str(place["other"]), "sub": "toy-single",
                                         "same": "toy-single"})
    c = place["personal"] / "rb-c"
    (c / "sub").mkdir()
    monkeypatch.chdir(c)

    def warned(word, **kw):
        caplog.clear()
        with caplog.at_level("WARNING", logger="cartoagent"):
            ds = open_dataset(word, **kw)
        return ds, [r.getMessage() for r in caplog.records if "is also a" in r.getMessage()]

    ds, said = warned("toy-single")
    assert ds.alias == "toy-single" and "other" in str(ds.catalog_url)
    assert len(said) == 1 and said[0].startswith("'toy-single' is also a CartoStore id; it is read here as the "
                                                 "name (Alias) the Runbook rb-c gives to a Dataset")
    ds, said = warned("sub")
    assert ds.alias == "sub" and ds.id == "toy-single"
    assert len(said) == 1 and "'sub' is also a folder or file in the current folder" in said[0] \
        and said[0].endswith("type ./sub")
    assert warned("same")[1] == []                           # an Alias of one meaning: nothing to say
    assert warned("toy-single", runbook="rb-c")[1] == []     # the Runbook was named
    monkeypatch.chdir(place["elsewhere"])
    ds, said = warned("toy-single")                          # outside, the word is the CartoStore id, as ever
    assert ds.alias is None and ds.id == "toy-single" and said == []


def test_an_out_path_in_another_runbook_folder_is_not_read_with_this_ones_aliases(place, monkeypatch, tmp_path):
    """--out inside a Runbook folder that no place cartoagent looks in holds (a copy), typed inside another
    Runbook: the Aliases of the Runbook stood in are not used for it (as before the current folder counted)."""
    copy = _runbook(tmp_path / "copies", "rb-z", {"kid": str(place["other"])})
    monkeypatch.chdir(place["a"])
    out = str(copy / "common" / "01-look" / "cache" / "x")
    assert D._active_runbook(None, out) == (None, None, None)
    with pytest.raises(UserFixableError, match="unknown dataset 'kid'"):
        open_dataset("kid", out=out)
    assert open_dataset("kid", out=out, runbook="rb-a").id == "toy-single"
    # an --out inside the Runbook stood in, or outside every Runbook, leaves the Runbook stood in
    assert open_dataset("kid", out=str(place["a"] / "common" / "01-look" / "cache" / "x")).runbook == "rb-a"
    assert open_dataset("kid", out=str(tmp_path / "nowhere" / "x")).runbook == "rb-a"


def test_the_list_of_aliases_follows_a_full_stop(place, monkeypatch):
    monkeypatch.chdir(place["a"])
    with pytest.raises(UserFixableError) as e:
        open_dataset("kidd")
    assert str(e.value).endswith("Search with `cartoagent datasets search TEXT`. Aliases of runbook rb-a: kid")


# ------------------------------------------------------------------------------------------------ standing outside

def test_outside_one_runbook_gives_the_name(place, run):
    code, res, err = run("info", "kid")
    assert code == 4 and res["error"] == "UserFixableError"
    msg = res["message"]
    assert msg.startswith("unknown dataset 'kid': 'kid' is a name (Alias) that the Runbook rb-a gives to a Dataset.")
    assert "Add the Runbook: cartoagent --json info kid --runbook rb-a   (or type the command inside that " \
           f"Runbook's folder, {place['a']})." in msg
    assert OLD_SENTENCE not in msg
    assert res["result"]["alias_of_runbooks"] == [{"runbook": "rb-a", "location": "personal",
                                                   "option": "--runbook rb-a", "folder": str(place["a"])}]
    assert "[cartoagent ERROR] UserFixableError: unknown dataset 'kid'" in err
    # the command the message gives does work
    code, res, _ = run("info", "kid", "--runbook", "rb-a")
    assert code == 0 and res["result"]["runbook"] == "rb-a"


def test_outside_two_runbooks_are_listed(place, run):
    _runbook(place["public"], "rb-pub", {"kid": str(place["other"]), "more": "toy-single"})
    code, res, _ = run("info", "kid")
    assert code == 4 and res["error"] == "UserFixableError"
    msg = res["message"]
    assert "several Runbooks give to a Dataset" in msg and "rb-a (personal), rb-pub (public)" in msg
    assert "for example: cartoagent --json info kid --runbook rb-a " in msg
    assert [r["runbook"] for r in res["result"]["alias_of_runbooks"]] == ["rb-a", "rb-pub"]
    # at most five are named
    for i in range(6):
        _runbook(place["public"], f"rb-x{i}", {"kid": "toy-single"})
    code, res, _ = run("info", "kid")
    listed = res["message"].split("same one: ")[1].split(". Add the Runbook")[0]
    assert listed.count("(") == D.MAX_RUNBOOKS_NAMED and listed.endswith(", and more")


def test_a_named_runbook_without_the_alias_names_the_one_that_has_it(place):
    _runbook(place["public"], "rb-pub", {"more": "toy-single"})
    with pytest.raises(UserFixableError) as e:
        open_dataset("kid", runbook="rb-pub")
    msg = str(e.value)
    assert msg.startswith("unknown dataset 'kid' in the Runbook rb-pub: 'kid' is a name (Alias) that the Runbook rb-a")
    assert "Give that Runbook: --runbook rb-a   (or type" in msg and msg.endswith("Aliases of runbook rb-pub: more")


def test_a_command_that_names_another_runbook_is_not_printed_twice_over(place, run):
    _runbook(place["public"], "rb-pub", {"more": "toy-single"})
    code, res, _ = run("info", "kid", "--runbook", "rb-pub")
    assert code == 4 and "Give that Runbook: --runbook rb-a" in res["message"]
    assert "--runbook rb-pub --runbook" not in res["message"]


def test_a_word_no_runbook_defines_keeps_the_sentence(place, run):
    code, res, _ = run("info", "nothing-of-that-name")
    assert code == 4 and res["error"] == "UserFixableError"
    assert res["message"].startswith(f"unknown dataset 'nothing-of-that-name': {OLD_SENTENCE}")
    assert "Search with `cartoagent datasets search TEXT`" in res["message"]
    assert "alias_of_runbooks" not in (res.get("result") or {})
    # a runbook.yaml that cannot be read does not get in the way of the hint or of the sentence
    broken = place["public"] / "rb-broken"
    broken.mkdir()
    (broken / "runbook.yaml").write_text("datasets: [unclosed\n")
    code, res, _ = run("info", "nothing-of-that-name")
    assert code == 4 and OLD_SENTENCE in res["message"]
    code, res, _ = run("info", "kid")
    assert code == 4 and "the Runbook rb-a gives to a Dataset" in res["message"]
