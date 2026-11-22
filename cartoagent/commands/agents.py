"""`cartoagent agents check | skills`: what a coding agent finds in a folder, and the list of Skills.

cartoagent works with any coding agent that can run shell commands, edit files and read `AGENTS.md` (Claude Code
reads `CLAUDE.md`, whose one line imports it). `agents check` says, for the checkout or a Workspace, whether each
tool can reach the instructions and the Skills, and whether its program is installed; it reads files and looks
programs up on PATH, and never starts an agent. `agents skills` prints every Skill with one line and the path of
its SKILL.md, for an agent whose tool did not list the Skills by itself.
"""

from pathlib import Path

from cartoagent import agents, cli, paths
from cartoagent.errors import UserFixableError


def _row(cells, widths):
    return "  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip()


def cmd_check(args):
    home = paths.home()
    rep = agents.check(Path(args.dir), home)
    kind = {"checkout": "the checkout", "workspace": f"a Workspace of {rep['home']}",
            "folder": "not the checkout and not a Workspace: run `cartoagent workspace init` here"}[rep["kind"]]
    cli.echo(f"folder:        {rep['folder']}  ({kind})")
    ins = rep["instructions"]
    if ins["agents_md"]:
        size = f"AGENTS.md, {ins['bytes']:,} bytes"
        if not ins["within_limit"]:
            size += f" (over {ins['limit']:,} bytes: some tools cut a longer file)"
        if ins["claude_md"]:
            size += "; CLAUDE.md imports it" if ins["claude_md_imports"] else \
                "; CLAUDE.md does not import it (add the line `@AGENTS.md`)"
        else:
            size += "; no CLAUDE.md"
    elif ins["claude_md"] and ins["claude_md_earlier"]:
        size = ("no AGENTS.md; CLAUDE.md was written by an earlier cartoagent (`cartoagent workspace init` here "
                "writes AGENTS.md and makes CLAUDE.md the one line that imports it)")
    else:
        size = "no AGENTS.md" + ("; CLAUDE.md found" if ins["claude_md"] else "")
    cli.echo(f"instructions:  {size}")
    sk = rep["skills"]
    over = sk["description_chars"] > sk["description_limit"]
    cli.echo(f"skills:        {sk['count']} in {Path(rep['home']) / 'skills' if rep['home'] else '(no checkout)'}; "
             f"their descriptions are {sk['description_chars']:,} characters in all"
             + (f" (over {sk['description_limit']:,}: a tool that limits its list of skills may cut them; "
                "shorten the descriptions)" if over else ""))
    cli.echo(f"recorded name: {rep['agent']}  (written with names and verdicts; set {agents.ENV_AGENT} to change it)")
    # whether this shell can run a notebook: a coding agent that runs its commands in a sandbox may not open a
    # local connection (cartoagent.notebook.runner.can_run_here)
    from cartoagent.notebook import runner
    rep["notebooks"] = runner.can_run_here()
    cli.echo(rep["notebooks"]["text"])
    cli.echo()
    rows = [("tool", "instructions", "skills", "program")]
    for t in rep["tools"]:
        skills = t["skills"] + (f" ({t['skills_folder']})" if t["skills_folder"] and t["skills_ok"] else "") \
            + (" *" if t["links_not_documented"] else "")
        rows.append((t["tool"], t["instructions"], skills,
                     f"{t['program']}: {'found' if t['program_found'] else 'not found'}"))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for r in rows:
        cli.echo(_row(r, widths))
    cli.echo()
    unsure = [t["tool"] for t in rep["tools"] if t["links_not_documented"]]
    if unsure:
        way = ("`cartoagent workspace init --copy-skills` here writes copies in place of the links"
               if rep["kind"] == "workspace" else
               "start it in a Workspace, where `cartoagent workspace init --copy-skills` writes copies in place "
               "of the links (the checkout holds links only)")
        cli.echo(f"* {', '.join(unsure)}: {agents.LINKS_NOTE}. Ask the agent which cartoagent skills it has; if "
                 f"it lists none, {way}.")
    for t in rep["tools"]:
        if t["note"]:
            cli.echo(f"{t['tool']}: {t['note']}.")
    cli.echo("Nothing was run: \"found\" means the program is on PATH, not that it was started.")
    if rep["kind"] == "workspace" and not all(f["ok"] for f in rep["skill_folders"].values()):
        cli.echo("To bring the skill folders up to date: `cartoagent workspace init` in this Workspace "
                 "(add --copy-skills when your tool does not follow links).")
    return rep


def cmd_skills(args):
    home = paths.require_home()
    index = agents.skill_index(home)
    if args.name:
        row = next((r for r in index if r["name"] == args.name), None)
        if row is None:
            raise UserFixableError(f"no skill named '{args.name}' (have: {', '.join(r['name'] for r in index)})")
        cli.echo(f"{row['name']}  ({row['lines']} lines)")
        cli.echo(f"  read: {row['path']}")
        cli.echo(f"  {row['description']}")
        return {"home": str(home), "skills": [row]}
    width = max((len(r["name"]) for r in index), default=0)
    for r in index:
        cli.echo(f"{r['name']:<{width}}  {r['summary']}")
        cli.echo(f"{'':<{width}}  {r['path']}")
    cli.echo(f"{len(index)} skills. A skill is its SKILL.md: read the file when a skill is named and your tool did "
             "not load it; `cartoagent agents skills NAME` prints one skill's full description.")
    return {"home": str(home), "skills": index}


def cmd_figures(args):
    """`agents figures`: which command makes which figure or table (cartoagent/figure_commands.py)."""
    from cartoagent import figure_commands as FC
    cli.echo(FC.markdown_block() if args.markdown else FC.text())
    return {"heading": FC.HEADING, "rule": FC.RULE, "figures": FC.rows()}


def register(subparsers):
    sub = cli.add_group(subparsers, "agents",
                        help="what a coding agent finds in a folder (instructions, skills), and the list of skills")
    p = sub.add_parser(
        "check", help="say, for each coding agent, whether DIR gives it the instructions and the skills",
        description="For DIR (the checkout, or a Workspace of it) print the instructions found (AGENTS.md, its "
                    "size, whether CLAUDE.md imports it) and one row per tool (Claude Code, Codex, Antigravity, "
                    "Copilot in VS Code, Copilot CLI, Cursor, Gemini CLI): whether it can reach the instructions, "
                    "how many skills are linked or copied in the folder it looks in, and whether its program is "
                    "on PATH. A row marked * has links in a folder of a tool whose documentation does not say "
                    "that it follows links. One line says whether notebooks can run in the shell this command was "
                    "typed in (\"notebooks can run here: yes\" or \"no\", with what to tell the user; in a shell "
                    "that may not open a local connection one small test cell is run to see it). Reads "
                    "files only: no agent is started and nothing is written. Always exits 0; the JSON result "
                    "has the same facts.")
    p.add_argument("dir", nargs="?", default=".", help="the folder (default: the current one)")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser(
        "skills", help="print every skill with one line and the path of its SKILL.md",
        description="Print every skill of the checkout: its name, the first sentence of its description and the "
                    "path of its SKILL.md, read from the files each time. With NAME, one skill with its full "
                    "description. For an agent whose tool did not list the skills by itself: read the file of "
                    "the skill that fits the request, skills/cartoagent/SKILL.md first.")
    p.add_argument("name", nargs="?", help="one skill (default: all)")
    p.set_defaults(func=cmd_skills)
    p = sub.add_parser(
        "figures", help="which command makes which figure or table, by the words of the request",
        description="Print the list of figures and tables that cartoagent commands make, one entry for each kind: "
                    "the request in plain words (a dot plot of marker genes by label, a crosstab, flows, stacked "
                    "bars, a volcano, a map ...), the commands to run in order, the skill that holds the worked "
                    "recipe, and one example. Read it before drawing a figure: a figure or table on the list is "
                    "made with its command, and a saved script is only for work that no command does. With "
                    "--json the same list is the result.",
        epilog="example:\n  cartoagent agents figures\n  cartoagent --json agents figures",
        formatter_class=_example_help())
    p.add_argument("--markdown", action="store_true",
                   help="print the list as the Markdown table that skills/cartoagent/SKILL.md holds, with the "
                        "two comment lines that mark where it starts and ends")
    p.set_defaults(func=cmd_figures)


def _example_help():
    from cartoagent import figure_commands as FC
    return FC.ExampleHelp
