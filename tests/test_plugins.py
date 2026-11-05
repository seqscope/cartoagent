"""Subcommand plugins (cartoagent/plugins.py) and the group shells that load them."""

import argparse
import importlib
import sys
import textwrap

import pytest

from cartoagent import cli, plugins

# subcommands each group defines itself (before any plugin); `de datasets` is an alias of `de samples`
OWN_SUBCOMMANDS = {
    "plot": {"composition", "crosstab", "de", "markers", "panel", "similarity"},
    "roi": {"detect", "make", "show"},
    "de": {"datasets", "region", "samples"},
    "draw": {"cells", "factors", "genes", "hex", "molecules", "raster"},
}
PLUGIN_GROUPS = ("plot", "roi", "de", "draw", "annotate")


def _write_pkg(root, name, modules):
    pkg = root / name
    pkg.mkdir()
    (pkg / "__init__.py").write_text('"""test plugin package"""\n')
    for mod, body in modules.items():
        (pkg / f"{mod}.py").write_text(textwrap.dedent(body))
    return pkg


REGISTER = '''
def register(sub):
    p = sub.add_parser("{name}", help="{name} from a plugin")
    p.add_argument("--n", type=int, default=1)
    p.set_defaults(func=lambda args: {{"plugin": "{name}", "n": args.n}})
'''


@pytest.fixture
def tmp_pkg(tmp_path, monkeypatch):
    """Make a plugin package importable from tmp_path; forget its modules afterwards."""
    monkeypatch.syspath_prepend(str(tmp_path))
    made = []

    def make(name, modules):
        made.append(name)
        return _write_pkg(tmp_path, name, modules)

    yield make
    for key in [k for k in sys.modules if any(k == n or k.startswith(n + ".") for n in made)]:
        sys.modules.pop(key, None)


def _group(name="grp"):
    parser = argparse.ArgumentParser(prog="t")
    subparsers = parser.add_subparsers(dest="command")
    return parser, cli.add_group(subparsers, name, help="a test group")


def _choices(parser, dest):
    return set(next(a for a in parser._actions if a.dest == dest).choices)


def _group_names(parser, group):
    top = next(a for a in parser._actions if a.dest == "command").choices
    return _choices(top[group], f"{group}_command")


# ---------------------------------------------------------------- register_subcommands

def test_plugin_package_shows_up_in_parser(tmp_pkg):
    tmp_pkg("plug_shows", {"beta": REGISTER.format(name="beta"), "alpha": REGISTER.format(name="alpha")})
    parser, sub = _group()
    done = plugins.register_subcommands(sub, "plug_shows")
    assert done == ["plug_shows.alpha", "plug_shows.beta"]          # name order
    args = parser.parse_args(["grp", "beta", "--n", "3"])
    assert args.func(args) == {"plugin": "beta", "n": 3}
    assert set(sub.choices) == {"alpha", "beta"}


def test_underscore_modules_and_modules_without_register_are_skipped(tmp_pkg):
    tmp_pkg("plug_skip", {"_shared": REGISTER.format(name="hidden"),
                          "helper": "VALUE = 1\n",
                          "real": REGISTER.format(name="real")})
    _, sub = _group()
    assert plugins.plugin_modules("plug_skip") == ["helper", "real"]
    assert plugins.register_subcommands(sub, "plug_skip") == ["plug_skip.real"]
    assert set(sub.choices) == {"real"}
    assert "plug_skip._shared" not in sys.modules                 # never imported
    assert "plug_skip.helper" in sys.modules                      # imported, registers nothing


def test_import_errors_propagate(tmp_pkg):
    tmp_pkg("plug_broken", {"bad": "import cartoagent_no_such_module\n", "good": REGISTER.format(name="good")})
    _, sub = _group()
    with pytest.raises(ImportError):
        plugins.register_subcommands(sub, "plug_broken")


def test_plugin_in_a_real_group_reaches_the_cli(tmp_path, monkeypatch, run_json):
    """A module added to a group's plugin package becomes `cartoagent <group> <name>` with the --json contract."""
    pkg = importlib.import_module("cartoagent.commands._plot")
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "zz_probe.py").write_text(textwrap.dedent(REGISTER.format(name="zz-probe")))
    monkeypatch.setattr(pkg, "__path__", [*pkg.__path__, str(extra)])
    try:
        assert "zz-probe" in _group_names(cli.build_parser(), "plot")
        code, payload = run_json("plot", "zz-probe", "--n", "2")
    finally:
        sys.modules.pop("cartoagent.commands._plot.zz_probe", None)
    assert code == 0 and payload["command"] == "plot zz-probe"
    assert payload["result"] == {"plugin": "zz-probe", "n": 2}


# ---------------------------------------------------------------- group shells

@pytest.mark.parametrize("group", PLUGIN_GROUPS)
def test_plugin_packages_exist_and_state_the_contract(group):
    pkg = importlib.import_module(f"cartoagent.commands._{group}")
    assert "register(sub)" in pkg.__doc__ and "one file per subcommand" in pkg.__doc__


def test_plugin_packages_are_not_top_level_commands():
    top = next(a for a in cli.build_parser()._actions if a.dest == "command").choices
    assert not any(name.startswith("_") for name in top)
    assert "annotate" in top


@pytest.mark.parametrize("group", sorted(OWN_SUBCOMMANDS))
def test_group_subcommands_unchanged(group, monkeypatch):
    """Without plugins a group has exactly its own subcommands; plugins only add names."""
    with_plugins = _group_names(cli.build_parser(), group)
    assert OWN_SUBCOMMANDS[group] <= with_plugins
    mod = importlib.import_module(f"cartoagent.commands.{group}")
    seen = []
    monkeypatch.setattr(mod, "register_subcommands", lambda sub, name: seen.append(name) or [])
    assert _group_names(cli.build_parser(), group) == OWN_SUBCOMMANDS[group]
    assert seen == [f"cartoagent.commands._{group}"]


def test_annotate_help(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["annotate", "--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "name every Factor of a Layer jointly from its evidence" in out
    assert "the Claude API is optional" in out


def test_annotate_without_subcommand_is_a_usage_error(run_json):
    code, payload = run_json("annotate")
    assert code == 2 and payload["error"] == "UsageError"


def test_annotate_docstring_lists_the_planned_subcommands():
    mod = importlib.import_module("cartoagent.commands.annotate")
    for name in ("candidates", "evidence", "apply", "call", "run", "verify", "ingest", "view", "reference",
                 "markers-ref", "packets", "gate", "status", "round", "stop", "combine", "subfactorize"):
        assert f"- {name} " in mod.__doc__, name
