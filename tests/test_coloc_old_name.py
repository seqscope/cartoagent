"""The earlier name of `cartoagent coloc`: `coexp`, `coexp calls` and `plot coexp` are aliases that behave as
before the rename. They write the files they always wrote (OUT.coexp.provenance.json, OUT.coexp-calls..., the
figure OUT.coexp.png ...) with the same tables, and say in one line that the command is now called coloc. So a
notebook written with `nb.step("coexp calls", ...)` and `nb.step("plot coexp", ...)` runs, and a second look at it
finds it up to date. Each alias is listed once in `cartoagent --help`, in the docs CLI reference, and has its own
row in the parity baseline.
"""

import importlib.util
import json
from pathlib import Path

import pytest

from helpers import notebooks as NB
from test_coloc import LAYER, _read, fake  # noqa: F401  (fake is a fixture)
from test_dataset import env, store  # noqa: F401  (fixtures)
from test_followups_coloc import write_pairs

REPO = Path(__file__).resolve().parent.parent
SAID = "is now called `cartoagent"


@pytest.fixture
def run_all(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, payload, what went to stderr)."""
    from cartoagent import cli

    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *args])
        cap = capsys.readouterr()
        return e.value.code, json.loads(cap.out.strip().splitlines()[-1]), cap.err
    return _run


def test_old_names_write_what_they_wrote_and_new_names_write_coloc(run_all, fake):  # noqa: F811
    out = fake["out"]
    roi = fake["rois"]("r1", "r2", "r3")
    runs = {}
    for name in ("coexp", "coloc"):
        for mode in ("soft", "hard"):
            code, p, err = run_all(name, "-d", "toy-single", "-l", LAYER, "-r", roi, "-k", "all", f"--{mode}",
                                   "--boot", "100", "--contacts-table", "-o", str(out / name / f"x.{mode}"))
            assert code == 0 and p["command"] == name, p
            assert err.count(SAID) == (1 if name == "coexp" else 0), err
            assert not any(SAID in w for w in p.get("warnings", []))            # a line of the log, not a warning
        code, p, err = run_all(name, "calls", str(out / name / "x.soft.pairs.tsv"),
                               str(out / name / "x.hard.pairs.tsv"), "--focus", "0", "--radius", "15", "-o",
                               str(out / name / "x"))
        assert code == 0 and p["command"] == f"{name} calls", p
        assert err.count(SAID) == (1 if name == "coexp" else 0) and ("`cartoagent coloc calls`" in err) == (
            name == "coexp")
        code, p, err = run_all("plot", name, str(out / name / "x.calls.tsv"), "-o", str(out / name / "fig"))
        assert code == 0 and p["command"] == f"plot {name}" and p["result"]["kind"] == name, p
        assert err.count(SAID) == (1 if name == "coexp" else 0)
        runs[name] = sorted(f.name for f in (out / name).iterdir())
    assert runs["coexp"] == sorted([
        "x.soft.pairs.tsv", "x.soft.contacts.tsv", "x.soft.coexp.provenance.json",
        "x.hard.pairs.tsv", "x.hard.contacts.tsv", "x.hard.coexp.provenance.json",
        "x.calls.tsv", "x.replication.tsv", "x.coexp-calls.provenance.json",
        "fig.coexp.pdf", "fig.coexp.png", "fig.coexp.tsv", "fig.coexp.caption.md", "fig.coexp.plot.provenance.json"])
    assert runs["coloc"] == sorted(n.replace("coexp", "coloc") for n in runs["coexp"])
    # the same tables, byte for byte, under both names
    for f in ("x.soft.pairs.tsv", "x.hard.pairs.tsv", "x.soft.contacts.tsv", "x.calls.tsv", "x.replication.tsv"):
        assert (out / "coexp" / f).read_bytes() == (out / "coloc" / f).read_bytes(), f
    assert (out / "coexp" / "fig.coexp.tsv").read_bytes() == (out / "coloc" / "fig.coloc.tsv").read_bytes()
    assert "null" not in _read(out / "coexp" / "x.soft.pairs.tsv").columns
    # the Records: the version text of before under the old name; otherwise the same parameters
    old = json.loads((out / "coexp" / "x.soft.coexp.provenance.json").read_text())
    new = json.loads((out / "coloc" / "x.soft.coloc.provenance.json").read_text())
    assert old["params"]["version"] == "coexp.2" and new["params"]["version"] == "coloc.2"
    assert "coexp" in old["argv"] and "coloc" in new["argv"]
    drop = ("version", "elapsed_s", "contacts_table")
    assert {k: v for k, v in old["params"].items() if k not in drop} == \
        {k: v for k, v in new["params"].items() if k not in drop}
    assert Path(old["params"]["contacts_table"]).name == "x.soft.contacts.tsv"
    # the caption names the command the user typed
    assert "`cartoagent coexp`" in (out / "coexp" / "fig.coexp.caption.md").read_text()
    assert "`cartoagent coloc`" in (out / "coloc" / "fig.coloc.caption.md").read_text()
    # a figure of the neighbours reads the gates from a Record of either name
    from cartoagent.commands._plot import neighbours as PN
    for name in ("coexp", "coloc"):
        rec = out / name / f"x.soft.{name}.provenance.json"
        d = json.loads(rec.read_text())
        d["params"]["gates"]["min_o"] = 33
        rec.write_text(json.dumps(d))
        assert PN.record_gates([out / name / "x.soft.contacts.tsv"])[0] == 33


def test_each_name_is_listed_once(capsys):
    from cartoagent import cli
    for words, old in ((["--help"], "coloc (coexp)"), (["plot", "--help"], "coloc (coexp)")):
        with pytest.raises(SystemExit):
            cli.main(words)
        text = capsys.readouterr().out
        rows = [ln for ln in text.splitlines() if ln.strip().startswith(("coloc", "coexp"))]
        assert len(rows) == 1 and rows[0].strip().startswith(old), rows
    # the docs CLI reference: one section for each command, under its new name
    spec = importlib.util.spec_from_file_location("generated_pages_c", REPO / "docs" / "hooks" / "generated_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ref = mod._cli_reference()
    for head in ("## `cartoagent coloc`", "### `cartoagent coloc calls`", "### `cartoagent plot coloc`"):
        assert ref.count(head + "\n") == 1, head
    for head in ("`cartoagent coexp`\n", "`cartoagent coexp calls`\n", "`cartoagent plot coexp`\n"):
        assert not any(ln.startswith("#") and ln.endswith(head.strip()) for ln in ref.splitlines()), head
    # the parity baseline: one row per name, the same options
    import test_cli_parity as TP
    tree = dict(TP.walk(cli.build_parser()))
    for new, was in (("coloc", "coexp"), ("coloc calls", "coexp calls"), ("plot coloc", "plot coexp")):
        assert tree[new] is tree[was]
        assert TP.BASELINE_OPTIONS[new] == TP.BASELINE_OPTIONS[was]
    # the help of the old name is the help of the new one, with its example
    with pytest.raises(SystemExit):
        cli.main(["coexp", "calls", "--help"])
    assert "cartoagent coloc calls OUT.soft.pairs.tsv" in " ".join(capsys.readouterr().out.split())


def test_a_notebook_written_with_the_old_names_stays_up_to_date(checkout, workspace, monkeypatch, run_json):
    """What a Runbook made before the rename holds: steps typed as `coexp calls` and `plot coexp`. They run under
    the aliases, write the old file names, and `notebook status` finds the notebook up to date on a second look
    (nothing in the judgement depends on the command's name: the cell's code, the files read and the files made)."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import notebook as NBK
    from cartoagent.notebook import status as S
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS"):
        monkeypatch.delenv(name, raising=False)
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    write_pairs(fx.loose / "cache")                  # stand-ins for the pairs tables an earlier `coexp` run wrote
    made = ["x7.calls.tsv", "x7.replication.tsv", "x7.coexp.png", "x7.coexp.pdf"]
    NB.write_nb(fx.loose_nb, [
        "from cartoagent.nb import notebook\n\n"
        'nb = notebook(needs=["cache/x.soft.pairs.tsv", "cache/x.hard.pairs.tsv"], '
        'makes=[' + ", ".join(f'"results/coexp/{m}"' for m in made) + "])",
        'nb.step("coexp calls", "cache/x.soft.pairs.tsv", "cache/x.hard.pairs.tsv", focus="7", '
        'radius=15, out="results/coexp/x7")',
        'nb.step("plot coexp", "results/coexp/x7.calls.tsv", out="results/coexp/x7")'])
    code, out = run_json("notebook", "run", "02-loose", "--runbook", str(fx.root))
    assert code == 0, out.get("message")
    folder = fx.loose / "results" / "coexp"
    names = sorted(f.name for f in folder.iterdir())
    assert names == sorted(made + ["x7.coexp.tsv", "x7.coexp.caption.md", "x7.coexp-calls.provenance.json",
                                   "x7.coexp.plot.provenance.json"]), names
    assert not [n for n in names if "coloc" in n]
    rec = json.loads((folder / "x7.coexp-calls.provenance.json").read_text())
    assert "coexp" in rec["argv"] and "coloc" not in rec["argv"]
    assert rec["step"]["notebook"].endswith("02-loose.ipynb")

    def look():
        row = next(r for r in S.judge(fx.root)["notebooks"] if r["notebook"].endswith("02-loose.ipynb"))
        return row

    first = look()
    assert first["out_of_date"] is False and not first.get("problem"), first
    assert not {"edited", "input-changed", "fails", "undeclared", "not-run"} & set(first["categories"]), first
    stamps = {f.name: f.stat().st_mtime_ns for f in folder.iterdir()}
    second = look()
    assert second == first
    code, out = run_json("notebook", "status", "02-loose", "--runbook", str(fx.root))
    assert code == 0, out
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", str(fx.root))
    assert code == 0 and not any("02-loose" in str(r) for r in out["result"]["ran"]), out["result"]["ran"]
    assert stamps == {f.name: f.stat().st_mtime_ns for f in folder.iterdir()}, "nothing was made again"
