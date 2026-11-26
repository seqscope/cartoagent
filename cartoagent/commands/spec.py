"""`cartoagent spec check|keys`: figure specs (option values and text rewordings for the figure commands).

check  reads one or more figure specs and says what is wrong in them: a key that is not an option of its
       command, a value the option does not take, a section that is not a figure command. Nothing is drawn.
           cartoagent spec check house.yaml fig2.yaml [--for "plot coloc"]
keys   lists the options of one figure command that a spec may set: name, type, default, choices, help.
           cartoagent spec keys "plot coloc" [--grep title]

A figure spec is given to a figure command with `--spec FILE` (see cartoagent/figspec.py for the file and the
order in which values win).
"""

from cartoagent import figspec, figure_commands as FC
from cartoagent.cli import add_group, echo
from cartoagent.errors import UserFixableError


def register(subparsers):
    sub = add_group(subparsers, "spec", help="figure specs: check a file, list the options a spec may set",
                    description="A figure spec is a YAML file of option values and text rewordings for the "
                                "commands that make a figure (plot, sankey, draw, figures compose), given to "
                                "them with --spec FILE. It starts with `cartoagent-spec: 1`; `all:` holds values "
                                "for every figure command that has the option, and a section named as the "
                                "command is typed (`plot coloc:`) holds values for that command. A key is an "
                                "option name without the dashes.")

    p = sub.add_parser("check", help="say what is wrong in figure specs (exit 4 when anything is)",
                       description="Read figure specs and check every key and value against the options of the "
                                   "commands: each command section against its command, and `all:` against every "
                                   "figure command that has the key (with --for, against that command, and the "
                                   "keys it lacks are listed as skipped). Whether a rewording under `texts:` "
                                   "matches a text is only known when the figure is drawn.")
    p.add_argument("files", nargs="+", metavar="FILE", help="a figure spec (YAML)")
    p.add_argument("--for", dest="command_for", default=None, metavar="COMMAND",
                   help="check `all:` as this command would read it, e.g. --for \"plot coloc\"")
    p.set_defaults(func=run_check)

    p = sub.add_parser("keys", help="the options of a figure command that a spec may set",
                       **FC.help_example("spec keys"),
                       description="List the options of one figure command that a figure spec (or --set) may "
                                   "set: the key (the option without its dashes), what it takes, its default, "
                                   "its choices and its help. The arguments, --out and the options that say "
                                   "which data is read are not on the list: they stay on the command line.")
    p.add_argument("command_words", nargs="+", metavar="COMMAND",
                   help="the figure command as typed, e.g. \"plot coloc\" or plot coloc")
    p.add_argument("--grep", default=None, metavar="TEXT",
                   help="only the options whose name or help holds TEXT (letter case ignored)")
    p.set_defaults(func=run_keys)


def _parser():
    from cartoagent import cli
    return cli.build_parser()


def run_check(args):
    parser = _parser()
    command = None
    if args.command_for:
        command, _ = figspec.keys_of(parser, args.command_for)
    rows, bad = [], 0
    for f in args.files:
        problems, sections = figspec.check_file(parser, f, command)
        rows.append({"file": str(f), "ok": not problems, "sections": sections, "problems": problems})
        bad += bool(problems)
        if problems:
            echo(f"{f}: {len(problems)} problem(s)")
            for line in problems:
                echo(f"  {line}")
        else:
            said = ", ".join(f"{name} ({s['options']} option(s), {s['texts']} rewording(s))"
                             for name, s in sections.items()) or "no section"
            echo(f"{f}: ok. {said}")
            for name, s in sections.items():
                if s.get("skipped"):
                    echo(f"  `cartoagent {command}` lacks, and skips: {', '.join(s['skipped'])}")
    result = {"files": rows, "for": command}
    if bad:
        err = UserFixableError(f"{bad} of {len(rows)} figure spec(s) have problems: "
                               + " | ".join(p for r in rows for p in r["problems"][:3]))
        err.result = result
        raise err
    return result


def run_keys(args):
    command, rows = figspec.keys_of(_parser(), " ".join(args.command_words))
    if args.grep:
        g = args.grep.lower()
        rows = [r for r in rows if g in r["name"].lower() or g in r["help"].lower()]
    echo(f"options of `cartoagent {command}` that a figure spec may set ({len(rows)}):")
    for r in rows:
        default = "" if r["default"] in (None, [], False) else f" [default {r['default']}]"
        choices = f" one of: {', '.join(map(str, r['choices']))}." if r["choices"] else ""
        echo(f"  {r['name']}: {r['type']}{default}.{choices} {r['help']}".rstrip())
    return {"command": command, "keys": rows}
