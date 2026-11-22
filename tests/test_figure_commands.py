"""The list "which command makes which figure or table" (cartoagent/figure_commands.py): every command and option
it names exists, every command on it ends its --help with an example that the real parser accepts, `cartoagent
agents figures` prints it, and the table of the core skill is the same text. Offline; nothing is run."""

import argparse
import re
import shlex
from pathlib import Path

import pytest

from cartoagent import cli, figure_commands as FC

ROOT = Path(__file__).resolve().parents[1]


def _walk(parser, path=()):
    """{'plot dotplot': parser} for every command and group."""
    out = {" ".join(path): parser} if path else {}
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            for name, sp in a.choices.items():
                out.update(_walk(sp, path + (name,)))
    return out


@pytest.fixture(scope="module")
def parser():
    return cli.build_parser()


@pytest.fixture(scope="module")
def tree(parser):
    return _walk(parser)


def _options(p):
    return {s for a in p._actions for s in a.option_strings}


def _command_lines(text):
    """The `cartoagent ...` lines of an example (a line ending with a backslash continues on the next)."""
    joined = re.sub(r"\\\n\s*", "", text)
    return [line.strip() for line in joined.splitlines() if line.strip().startswith("cartoagent ")]


def _parses(parser, line):
    """The real parser accepts the line (commands, options, choices and number types), or the reason it does not."""
    words = shlex.split(line)
    assert words[0] == "cartoagent"
    try:
        parser.parse_args(words[1:])
    except SystemExit as e:
        return f"exit {e.code}"
    return None


def test_rows_are_complete_and_name_real_commands_and_skills(tree):
    ids = [r["id"] for r in FC.ROWS]
    assert len(ids) == len(set(ids))
    for r in FC.ROWS:
        assert r["ask"] and r["skill"] and r["example"].startswith("cartoagent "), r["id"]
        assert (ROOT / "skills" / r["skill"] / "SKILL.md").is_file(), (r["id"], r["skill"])
        assert FC.commands(r), r["id"]
        for step in r["steps"]:
            for alt in FC._alternatives(step):
                cmd = FC.command_of(alt)
                assert cmd in tree, f"{r['id']}: no command `cartoagent {cmd}`"
                missing = [o for o in FC.options_of(alt) if o not in _options(tree[cmd])]
                assert not missing, f"{r['id']}: `cartoagent {cmd}` has no option {missing}"
        # the example is a line of the last command of the row (the one that makes the figure or table)
        assert FC.command_of(r["example"].removeprefix("cartoagent ")).startswith(FC.commands(r)[-1]), r["id"]


def test_the_list_covers_the_usual_requests():
    asks = " | ".join(r["ask"].lower() for r in FC.ROWS)
    for word in ("dot plot of marker genes by label", "top marker genes of one layer", "crosstab", "sankey",
                 "stacked bars", "marker shares", "marker ceiling", "similarity heatmap", "volcano", "strip plot",
                 "profile", "map of factors", "stain image", "cell outlines", "molecules", "hexagon",
                 "side by side", "review map"):
        assert word in asks, word
    used = set(FC.all_commands())
    assert {"pseudobulk", "markers", "plot dotplot", "plot markers", "crosstab", "plot crosstab", "sankey",
            "composition", "plot composition", "plot marker-shares", "plot ceiling", "compare-models",
            "plot similarity", "plot de", "plot da", "plot profile", "draw factors", "draw genes", "draw raster",
            "draw cells", "draw molecules", "draw hex", "plot panel", "roi show"} <= used
    by_id = {r["id"]: r for r in FC.ROWS}
    assert FC.chain(by_id["marker-dotplot"]) == "pseudobulk --hard --pool -> markers --pseudobulk -> plot dotplot"
    assert by_id["marker-dotplot"]["skill"] == "compare-annotations"
    for rid in ("crosstab-table", "crosstab-figure", "flows", "composition-table", "composition-bars"):
        assert by_id[rid]["skill"] == "compare-annotations"


def test_every_command_on_the_list_ends_its_help_with_an_example(tree):
    for cmd in FC.all_commands():
        assert cmd in FC.EXAMPLES, f"no example text for `cartoagent {cmd}` in figure_commands.EXAMPLES"
        epilog = tree[cmd].epilog or ""
        assert epilog.startswith("example"), (f"`cartoagent {cmd} --help` has no example: add "
                                              f"`**FC.help_example(\"{cmd}\")` to its add_parser call")
        assert "cartoagent " in epilog and FC.epilog(cmd) in epilog, cmd
        assert tree[cmd].formatter_class is FC.ExampleHelp, cmd
        # the command's own line is among its examples
        assert any(line.startswith(f"cartoagent {cmd} ") for line in _command_lines(epilog)), cmd
    for cmd in ("marker-ceiling", "de region", "de samples", "da samples", "profile axis"):
        assert cmd in FC.all_commands() and f"cartoagent {cmd} " in tree[cmd].format_help(), cmd


def test_the_hint_promises_only_what_the_help_gives(tree):
    """The sentence about --help says the example holds placeholders, in every place it is printed."""
    want = "ends with an example; put your own names in place of DS and OUT."
    assert FC.HELP_HINT == "The `--help` of each command " + want
    for where in (FC.text(), FC.markdown_block(), FC.GROUP_EPILOG, tree["plot"].epilog, tree["draw"].epilog):
        assert want in where and "example that runs" not in where


def test_a_dot_plot_is_redrawn_to_another_prefix(parser, tree):
    """A redraw with --tidy to the prefix of the first run replaces the Record that names the gene counts and
    markers tables, so the row and the --help example write it to another prefix, and say why."""
    row = next(r for r in FC.ROWS if r["id"] == "marker-dotplot")
    first, again = shlex.split(row["example"]), shlex.split(row["redraw"])
    assert "--tidy" in again and "--block" not in again
    assert again[again.index("--tidy") + 1] == first[first.index("-o") + 1] + ".dotplot.tsv"
    assert again[again.index("-o") + 1] != first[first.index("-o") + 1]
    assert f"  redraw:   {row['redraw']}" in FC.text() and "another prefix than the first run" in FC.text()
    assert next(r for r in FC.rows() if r["id"] == "marker-dotplot")["redraw"] == row["redraw"]
    lines = [shlex.split(line) for line in _command_lines(tree["plot dotplot"].epilog)]
    drawn = [w for w in lines if w[1:3] == ["plot", "dotplot"]]
    assert len(drawn) == 2 and "--block" in drawn[0] and "--tidy" in drawn[1]
    out = [w[w.index("-o") + 1] for w in drawn]
    assert out[0] != out[1] and drawn[1][drawn[1].index("--tidy") + 1] == out[0] + ".dotplot.tsv"
    note = re.sub(r"\s+", " ", tree["plot dotplot"].format_help())
    assert ("Write a redraw to another prefix than the first run (the last line): at the same prefix it replaces "
            "the Record that names the gene counts and markers tables.") in note


def test_every_example_line_is_accepted_by_the_parser(parser, tree):
    lines = [(f"row {r['id']}", r[key]) for r in FC.ROWS for key in ("example", "redraw") if r.get(key)]
    for cmd, ex in FC.EXAMPLES.items():
        assert cmd in tree, cmd
        lines += [(f"EXAMPLES[{cmd!r}]", line) for text in ex["lines"] for line in _command_lines(text)]
    # and whatever any command's --help ends with, whether it came from EXAMPLES or not
    for cmd, p in tree.items():
        lines += [(f"{cmd} --help", line) for line in _command_lines(p.epilog or "")]
    assert len(lines) > 60
    bad = [(where, line, why) for where, line in lines if (why := _parses(parser, line))]
    assert not bad, "\n".join(f"{w}: {line}  ({why})" for w, line, why in bad)


def test_examples_use_placeholders_not_a_dataset(tree):
    """An example names no real Dataset, no machine path and no web address."""
    for cmd, ex in FC.EXAMPLES.items():
        text = "\n".join(ex["lines"]) + (ex.get("note") or "")
        for bad in ("/Users/", "/home/", "s3://", "http", "~/"):
            assert bad not in text, (cmd, bad)
        for line in _command_lines("\n".join(ex["lines"])):
            m = re.search(r"(?:-d|--dataset) (\S+)", line)
            assert m is None or m.group(1) == "DS", (cmd, line)


def test_help_keeps_the_example_lines_and_wraps_the_rest(tree):
    p = tree["plot dotplot"]
    text = p.format_help()
    for line in FC.DOTPLOT_LINES:                      # as written, continuation lines included
        assert "  " + line in text
    assert ("example (two layers in one region; run the first two lines once per layer; the last line draws the "
            "figure again with wider cells):") in text
    assert "--tidy OUT.dotplot.tsv redraws a" in re.sub(r"\s+", " ", text)
    assert "--block computes the standard measures" in re.sub(r"\s+", " ", text)
    # the description and the notes are still wrapped to the terminal
    head = text.split("\nexample")[0]
    assert max(len(line) for line in head.splitlines()) <= 100
    note = text.split(FC.DOTPLOT_LINES[-1].splitlines()[-1])[1]     # what follows the last example line
    assert max(len(line) for line in note.splitlines()) <= 100
    # a command that had closing words keeps them, after the example
    sankey = tree["sankey"].format_help()
    assert sankey.index("example:") < sankey.index("Several ROIs give one figure set each")
    assert "--hard --pool NAME -o OUT" in sankey
    assert "A side is DATASET[:SAMPLE]:MODEL" in tree["compare-models"].format_help()


def test_plot_help_tells_markers_from_dotplot_and_points_to_the_list(tree, parser):
    text = re.sub(r"\s+", " ", tree["plot"].format_help())
    assert "markers top marker genes of ONE layer (dot plot or heatmap)" in text
    assert ("dotplot chosen marker genes by label, for one or several layers or models (the standard marker dot "
            "plot)") in text
    assert "`cartoagent agents figures`" in text
    assert "ends with an example; put your own names in place of DS and OUT." in text
    assert "`cartoagent agents figures`" in re.sub(r"\s+", " ", tree["draw"].format_help())
    assert "figures" in tree["agents"].format_help()


def test_agents_figures_prints_the_list(run_json, capsys):
    code, res = run_json("agents", "figures")
    assert code == 0, res.get("message")
    rows = res["result"]["figures"]
    assert [r["id"] for r in rows] == [r["id"] for r in FC.ROWS]
    first = rows[0]
    assert set(first) == {"id", "ask", "commands", "chain", "skill", "example", "redraw"}   # redraw: this row only
    assert set(rows[1]) == {"id", "ask", "commands", "chain", "skill", "example"}
    assert first["commands"] == ["pseudobulk", "markers", "plot dotplot"]
    assert res["result"]["rule"] == FC.RULE
    de = next(r for r in rows if r["id"] == "de")
    assert de["commands"] == ["de region", "de samples", "plot de"] and "de region or de samples" in de["chain"]


def test_agents_figures_text_and_markdown(capsys):
    assert cli.invoke(["agents", "figures"])[0] == 0
    out = capsys.readouterr().out
    assert out.rstrip("\n") == FC.text()
    assert "commands: pseudobulk --hard --pool -> markers --pseudobulk -> plot dotplot" in out
    assert "recipe:   skill compare-annotations" in out and FC.RULE in out
    for r in FC.ROWS:
        assert r["ask"] in out and r["example"] in out
    assert cli.invoke(["agents", "figures", "--markdown"])[0] == 0
    out = capsys.readouterr().out
    assert out.rstrip("\n") == FC.markdown_block()
    lines = FC.markdown().splitlines()
    assert lines[0].startswith("| Asked for |") and len(lines) == 2 + len(FC.ROWS)
    assert all(line.count("|") == 4 for line in lines)          # no cell holds a bar
    assert "`pseudobulk --hard --pool`, then `markers --pseudobulk`, then `plot dotplot`" in lines[2]


def test_markdown_block_is_found_in_a_text():
    text = "# Skill\n\nbefore\n\n" + FC.markdown_block() + "\n\nafter\n"
    assert FC.block_in(text) == FC.markdown_block()
    assert FC.block_in("# Skill\n\nno table here\n") is None
    assert FC.block_in(text.replace("dot plot of marker genes", "dot plot of genes")) != FC.markdown_block()


def test_the_core_skill_holds_the_same_table():
    skill = ROOT / "skills" / "cartoagent" / "SKILL.md"
    block = FC.block_in(skill.read_text())
    if block is None:
        pytest.skip("skills/cartoagent/SKILL.md does not hold the table yet: paste the output of `cartoagent "
                    "agents figures --markdown` (the two comment lines included) where the table belongs")
    assert block == FC.markdown_block(), ("the table in skills/cartoagent/SKILL.md differs from the list in "
                                          "cartoagent/figure_commands.py: replace it with the output of "
                                          "`cartoagent agents figures --markdown`")
