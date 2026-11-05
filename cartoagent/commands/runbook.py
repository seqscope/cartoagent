"""`cartoagent runbook new | list | check | promote | transcript`."""

import sys

from cartoagent import cli, runbook, transcript
from cartoagent.errors import AmbiguousError, UserFixableError


def _parse_datasets(items):
    out = {}
    for it in items or []:
        alias, sep, ref = it.partition("=")
        if not sep or not alias.strip() or not ref.strip():
            raise UserFixableError(f"--dataset expects ALIAS=REF (CartoStore id or Catalog URL), got '{it}'")
        out[alias.strip()] = ref.strip()
    return out


def cmd_new(args):
    folder = runbook.create(args.name, title=args.title, datasets=_parse_datasets(args.dataset),
                            public=args.public)
    loc = "public" if args.public else "private"
    cli.echo(f"created {loc} runbook: {folder}")
    return {"runbook": args.name, "location": loc, "path": str(folder)}


def cmd_list(args):
    rows = runbook.list_all()
    if args.location:
        rows = [r for r in rows if r["location"] == args.location]
    if not rows:
        cli.echo("no runbooks")
    for r in rows:
        cli.echo(f"{r['location']:<8} {r['name']:<32} {r['status'] or '':<12} {r['title'] or ''}")
    return {"runbooks": rows}


def cmd_check(args):
    loc, folder = runbook.find(args.name, args.location)
    public = True if args.public else None
    rep = runbook.check(folder, public=public)
    for i in rep.issues:
        cli.echo(str(i))
    cli.echo(f"{args.name} ({rep.location} rules): {len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    if rep.errors:
        raise UserFixableError(f"runbook '{args.name}' fails {len(rep.errors)} check(s)")
    return rep.as_dict()


def _ask_transcripts(name):
    if cli.json_mode() or not sys.stdin.isatty():
        raise AmbiguousError(f"decide whether the transcripts of '{name}' become public",
                             choices=["--transcripts", "--no-transcripts"])
    ans = input(f"Make the transcripts of '{name}' public too? Review them first. [Y/n] ").strip().lower()
    return ans in ("", "y", "yes")


def cmd_promote(args):
    transcripts = args.transcripts if args.transcripts is not None else _ask_transcripts(args.name)
    res = runbook.promote(args.name, transcripts=transcripts, remove_private=args.remove_private,
                          dry_run=args.dry_run_promote)
    verb = "would copy" if res["dry_run"] else "copied"
    cli.echo(f"{verb} {len(res['files'])} file(s) to {res['to']} (transcripts: {'yes' if transcripts else 'no'})")
    for w in res["warnings"]:
        cli.echo(f"  {w}")
    if not res["dry_run"]:
        cli.echo("Nothing was committed. Review with `git status` / `git diff`, then commit when you are satisfied.")
        if res["removed_private"]:
            cli.echo("The private copy was removed with `git rm` (uncommitted in the private repository).")
    return res


def cmd_transcript(args):
    loc, folder = runbook.find(args.name, args.location)
    session = runbook.latest_session() if args.session in (None, "latest") else args.session
    from pathlib import Path
    sid = Path(session).stem
    kind = "dialogue" if args.replies else "prompts"
    out = folder / "transcripts" / f"{args.date or _session_date(session)}_{sid[:8]}.{kind}.md"
    n = transcript.export(session, out, replies=args.replies, title=args.title)
    cli.echo(f"{out}: {n} entries")
    return {"runbook": args.name, "session": str(session), "out": str(out), "entries": n}


def _session_date(session):
    for ts, _, _ in transcript.entries(session):
        if ts:
            return ts[:10]
    import datetime as dt
    return dt.date.today().isoformat()


def register(subparsers):
    sub = cli.add_group(subparsers, "runbook", help="create, list, check and promote Runbooks",
                        description="A Runbook is one worked analysis of named Datasets. New runbooks are private "
                                    "(private/runbooks/<name>/); `promote` copies one into runbooks/ on request.")

    p = sub.add_parser("new", help="create a Runbook from the template (private unless --public)")
    p.add_argument("name", help="folder name: lowercase letters, digits and hyphens (e.g. kidney-first-look)")
    p.add_argument("--title", help="human title (default: from the name)")
    p.add_argument("--dataset", action="append", metavar="ALIAS=REF",
                   help="a Dataset the runbook uses: Alias = CartoStore id or Catalog URL (repeatable)")
    p.add_argument("--public", action="store_true",
                   help="create it directly in the public runbooks/ (only when the user says it is public)")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("list", help="list private and public Runbooks")
    p.add_argument("--location", choices=["private", "public"])
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="check structure, README sections, sizes (10 MB warns, 100 MB fails) and, for "
                                     "public ones, machine paths and private references",
                       description="Check a Runbook folder. The README must have the sections Prompt, How the prompt "
                                   "was handled, Results and Reproduce; they should come in that order. Sections "
                                   "out of order, a missing Open questions section, a Decisions section, a missing "
                                   "answer paragraph, an answer paragraph or Prompt left as the template text, or "
                                   "an empty required section only warn. Tracked "
                                   "files over 10 MB warn and over 100 MB fail. Public rules also fail on machine "
                                   "paths, private/ references and local Dataset paths.")
    p.add_argument("name")
    p.add_argument("--location", choices=["private", "public"], help="which copy (default: private, then public)")
    p.add_argument("--public", action="store_true", help="apply the public rules to a Private Runbook")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("promote", help="copy a Private Runbook into runbooks/ after the public checks (never commits)",
                       description="Copy private/runbooks/<name> (record + summary/, not results/) into "
                                   "runbooks/<name>. Transcripts go along only with --transcripts (asked "
                                   "interactively when neither flag is given; exit 3 under --json).")
    p.add_argument("name")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--transcripts", dest="transcripts", action="store_true", default=None,
                   help="the user agreed to make the transcripts public")
    g.add_argument("--no-transcripts", dest="transcripts", action="store_false", help="keep transcripts private")
    p.add_argument("--remove-private", action="store_true",
                   help="also `git rm` the private copy (uncommitted) and move its results/ to the public folder")
    p.add_argument("--check-only", dest="dry_run_promote", action="store_true",
                   help="run the checks and list the files without copying")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("transcript", help="export a Claude Code session into the runbook's transcripts/")
    p.add_argument("name")
    p.add_argument("--session", help="session .jsonl (default: the latest session of the current directory)")
    p.add_argument("--replies", action="store_true", help="include the agent's replies (*.dialogue.md)")
    p.add_argument("--title", help="document title")
    p.add_argument("--date", help="date prefix of the file name (default: the session's first message)")
    p.add_argument("--location", choices=["private", "public"])
    p.set_defaults(func=cmd_transcript)
