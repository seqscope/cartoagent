"""The page docs/first-analysis.md: its commands must be ones the CLI has.

Every `cartoagent ...` line of the page's bash blocks is parsed with the real argparse tree (no command is run,
no network), so a renamed command or option breaks this test and not a user's first analysis. The script the
page shows for the by-hand Part 2 must compile, and the prompts must name the same genes, field and Runbook as
the commands. The numbers of the page are from a run by hand and are not checked here.
"""

import re
import shlex
import textwrap
from pathlib import Path

import pytest

from cartoagent import cli

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "first-analysis.md"
GENES = "PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR"
FIELD = "1100,1100,1700,2700"


def blocks(text, lang):
    """The fenced blocks of one language, dedented (a block may sit inside an admonition)."""
    return [textwrap.dedent(m.group(2))
            for m in re.finditer(r"^([ \t]*)```" + lang + r"\n(.*?)^\1```", text, re.S | re.M)]


def command_lines(text):
    lines = []
    for block in blocks(text, "bash"):
        for line in block.replace("\\\n", " ").splitlines():
            if line.strip():
                lines.append(line.strip())
    return lines


@pytest.fixture(scope="module")
def page():
    return PAGE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def cartoagent_lines(page):
    return [line for line in command_lines(page) if line.startswith("cartoagent ")]


def test_page_has_the_commands(page, cartoagent_lines):
    assert len(cartoagent_lines) >= 15
    other = [line for line in command_lines(page) if not line.startswith("cartoagent ")]
    assert other == ["python3 fill_first_look.py personal/kidney-first-look"]


def test_every_command_parses(cartoagent_lines):
    parser = cli.build_parser()
    for line in cartoagent_lines:
        argv = shlex.split(line)[1:]
        try:
            args = parser.parse_args(argv)
        except SystemExit as e:      # argparse reports a usage error by exiting
            pytest.fail(f"the CLI does not accept this line of docs/first-analysis.md (exit {e.code}): {line}")
        assert callable(getattr(args, "func", None)), line


def test_commands_and_prompts_agree(page, cartoagent_lines):
    detect = [line for line in cartoagent_lines if line.startswith("cartoagent roi detect")]
    assert len(detect) == 1
    argv = shlex.split(detect[0])
    assert argv[argv.index("-g") + 1] == GENES
    assert argv[argv.index("--bbox") + 1] == FIELD
    assert argv[argv.index("--min-frac") + 1] == "0.15"
    prompt = " ".join(line.lstrip("> ") for line in page.splitlines() if line.startswith(">"))
    for gene in GENES.split(","):
        assert gene in prompt, gene
    assert "x 1100 to 1700, y 1100 to 2700" in prompt
    assert "at least 15% of the molecules" in prompt
    assert "kidney-first-look" in prompt
    assert "t12-f24" not in prompt        # the agent has to ask which model
    used = [line for line in cartoagent_lines if " -m " in line]
    assert used and all(shlex.split(line)[shlex.split(line).index("-m") + 1] == "t12-f24" for line in used)


def test_fill_script_compiles_and_matches_the_commands(page):
    scripts = blocks(page, "python")
    assert len(scripts) == 1
    compile(scripts[0], "fill_first_look.py", "exec")
    assert GENES in scripts[0] and FIELD in scripts[0] and "min_frac=0.15" in scripts[0]
    assert "import nbformat" not in scripts[0]      # it must run with any python3


def test_page_is_in_the_site_navigation():
    nav = (REPO / "mkdocs.yml").read_text(encoding="utf-8")
    assert "first-analysis.md" in nav and "coding-agents.md" in nav
    assert nav.index("getting-started.md") < nav.index("coding-agents.md") < nav.index("first-analysis.md")
