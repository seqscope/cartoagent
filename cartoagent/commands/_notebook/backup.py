"""`cartoagent notebook backup`: copy units before a repair, list the copies, put one back.

    cartoagent notebook backup UNIT [UNIT ...] [--label TEXT] [--reason TEXT]    copy before a repair
    cartoagent notebook backup --list
    cartoagent notebook backup --restore STAMP [UNIT ...]

A backup copies notebooks/, scripts/ and results/ of the named units, and the files directly in the unit folder
(an item's item.json and rebuild.sh), to `<runbook>/backups/<date and time>[-label]/<unit path>/` and writes
`backup.json` there (the units, every file with its sha256, the reason). cache/ is not copied. --restore first
copies the present state of those units (label before-restore), then puts the backup back; cache/ is left as it
is. backups/ is never tracked. A UNIT is `common/01-regions`, `items/01-panel`, `summary`, or the folder name
alone. The repair itself is described in the runbooks skill; this command only keeps the copies.
"""

from cartoagent import tools
from cartoagent.cli import echo
from cartoagent.errors import UsageError
from cartoagent.notebook import backup as B

from . import _common as C


def register(sub):
    p = sub.add_parser(
        "backup", help="copy units before a repair, list the copies, put one back",
        description="Copy notebooks/, scripts/ and results/ of the named units to <runbook>/backups/<date and "
                    "time>[-label]/ with a backup.json (files and their sha256). --list shows the backups; "
                    "--restore STAMP first copies the present state, then puts that backup back. cache/ is "
                    "never copied or changed. Local files only.")
    p.add_argument("units", nargs="*", metavar="UNIT",
                   help="common/01-regions, items/01-panel, summary, or the folder name alone. With --restore: "
                        "only these units of the backup (default: all of them)")
    C.add_runbook_arg(p)
    p.add_argument("--label", metavar="TEXT", help="a short word added to the backup's folder name")
    p.add_argument("--reason", metavar="TEXT", help="why the copy is made; kept in backup.json")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--list", action="store_true", help="list the backups of the Runbook, oldest first")
    g.add_argument("--restore", metavar="STAMP",
                   help="put this backup back (its folder name under backups/, or the start of it)")
    p.set_defaults(func=run)


def _size(n):
    return f"{n / 1024 ** 2:.1f} MB" if n >= 1024 ** 2 else f"{n / 1024:.1f} kB"


def run(args):
    root = C.runbook_root(args)
    if args.list:
        if args.units:
            raise UsageError("--list takes no UNIT")
        found = B.list_backups(root)
        for b in found:
            echo(f"{b['stamp']}: {', '.join(b['units'])} ({b['files']} file(s), {_size(b['bytes'] or 0)})"
                 + (f"; {b['reason']}" if b.get("reason") else ""))
        if not found:
            echo("no backups")
        return {"backups": found}
    if args.restore:
        if tools.is_dry_run():
            found = B._find(root, args.restore)
            echo(f"would restore {found['backup']}")
            return {"would_restore": found["backup"], "units": args.units or found["units"]}
        res = B.restore(root, args.restore, units=args.units or None)
        echo(f"restored {res['restored']}: {', '.join(res['units'])} ({res['files']} file(s))")
        if res["backup"]:
            echo(f"  the state before the restore is kept in {res['backup']}")
        return res
    if not args.units:
        raise UsageError("say which units to copy (e.g. common/01-regions), or give --list or --restore STAMP")
    if tools.is_dry_run():
        units = [u.rel for u in B.find_units(root, args.units)]
        echo("would copy " + ", ".join(units))
        return {"would_copy": units}
    res = B.make(root, args.units, label=args.label, reason=args.reason)
    echo(f"backup {res['backup']}: {', '.join(res['units'])} ({res['files']} file(s), {_size(res['bytes'])})")
    return res
