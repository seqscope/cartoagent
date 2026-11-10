"""`cartoagent runbook new | list | check | share | commit | promote | transcript`."""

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
                            public=args.public, group=args.group, personal=args.personal)
    loc = runbook.location_of(folder) or ("public" if args.public else "personal")
    cli.echo(f"created {loc} runbook: {folder}")
    note = None
    if loc == "personal" and not args.personal:
        note = ("Personal Runbook: this Workspace has no group repository, so it stays on this machine. To make it "
                "a group Runbook later: clone the group repository yourself into this Workspace (`git clone "
                "https://github.com/<org>/<repository>.git groups/<repository>`), then "
                f"`cartoagent runbook share {args.name} --group <repo>` (and `cartoagent runbook commit "
                f"{args.name}`, then `git -C groups/<repository> push` yourself to share it).")
        cli.echo(note)
    return {"runbook": args.name, "location": loc, "path": str(folder), "note": note}


def cmd_share(args):
    res = runbook.share(args.name, args.group, dry_run=args.dry_run)
    verb = "would move" if args.dry_run else "moved"
    cli.echo(f"{verb} {res['from']} -> {res['to']} (group {res['group']}; not committed: "
             f"`cartoagent runbook commit {args.name}` when the user asks)")
    return res


def cmd_commit(args):
    res = runbook.commit(args.name, message=args.message, dry_run=args.dry_run,
                         location=args.location or "group")
    if args.dry_run:
        cli.echo(f"would commit {len(res['changes'])} change(s) in {res['repo']}: {res['message']}"
                 )
    else:
        cli.echo((f"committed {res['commit']} in {res['repo']}: {res['message']}" if res["commit"]
                  else f"nothing to commit for {args.name}"))
        cli.echo(f"Not pushed: cartoagent never pushes. To share with the group, run yourself: {res['push_command']}")
    return res


def cmd_list(args):
    rows = runbook.list_all()
    if args.location:
        rows = [r for r in rows if runbook._matches(r["location"], args.location)]
    if not rows:
        cli.echo("no runbooks")
    for r in rows:
        cli.echo(f"{r['location']:<24} {r['name']:<32} {r['status'] or '':<10} {r['path']}")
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
                          location=args.location or runbook.PRIVATE,
                          dry_run=args.dry_run_promote)
    verb = "would copy" if res["dry_run"] else "copied"
    cli.echo(f"{verb} {len(res['files'])} file(s) to {res['to']} (transcripts: {'yes' if transcripts else 'no'})")
    for w in res["warnings"]:
        cli.echo(f"  {w}")
    if not res["dry_run"]:
        cli.echo("Nothing was committed. Review with `git status` / `git diff`, then commit when you are satisfied.")
        if res["removed_private"]:
            cli.echo(f"The private copy was {res['removed_how']}.")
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
                        description="A Runbook is one worked analysis of named Datasets, in one of three tiers "
                                    "told apart by its folder: personal (<workspace>/personal/<name>/), group (<workspace>/groups/<repo>/runbooks/<name>/, a clone of a "
                                    "group's private repository) or public (<checkout>/runbooks/<name>/). `share` "
                                    "moves a personal one into a group; `promote` copies one into the public "
                                    "runbooks/ on request.")

    p = sub.add_parser("new", help="create a Runbook from the template in the tier the user named",
                       description="Create a Runbook in the tier the user named: --personal (<workspace>/"
                                   "personal/), --group [REPO] (<workspace>/groups/REPO/runbooks/) or --public "
                                   "(<checkout>/runbooks/). With none of them: personal when the Workspace has no "
                                   "group repository (with a note on how to share it later), else exit 3 listing "
                                   "the choices, so that the user is asked. Personal and group Runbooks need a Workspace. Prints "
                                   "the folder.")
    p.add_argument("name", help="folder name: lowercase letters, digits and hyphens (e.g. kidney-first-look)")
    p.add_argument("--title", help="human title (default: from the name)")
    p.add_argument("--dataset", action="append", metavar="ALIAS=REF",
                   help="a Dataset the runbook uses: Alias = CartoStore id or Catalog URL (repeatable)")
    tier = p.add_mutually_exclusive_group()
    tier.add_argument("--public", action="store_true",
                      help="create it directly in the public runbooks/ (only when the user says it is public)")
    tier.add_argument("--group", nargs="?", const="", metavar="REPO",
                      help="create it in a group repository of the Workspace (groups/REPO/runbooks/); without "
                           "REPO, the only one (exit 3 lists them when there are several)")
    tier.add_argument("--personal", action="store_true",
                      help="create it in the Workspace's personal/ (this machine only)")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("list", help="list Runbooks with their tier and folder")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="only this tier: private (personal or group), personal, group, group:<repo> or public")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("share", help="move a personal Runbook into a group repository (not committed)",
                       description="Move <workspace>/personal/NAME into <workspace>/groups/REPO/runbooks/NAME, "
                                   "results/ included (ignored there). Nothing is committed; `runbook commit` "
                                   "does that when the user asks. --dry-run shows the move.")
    p.add_argument("name")
    p.add_argument("--group", nargs="?", const="", default="", metavar="REPO",
                   help="the group repository (default: the only one; exit 3 lists them when there are several)")
    p.set_defaults(func=cmd_share)

    p = sub.add_parser("commit", help="commit a group Runbook in its group repository (local; never pushes)",
                       description="Run `runbook check` and commit the Runbook's tracked files (results/ and "
                                   "cache/ stay ignored) plus the group's .gitignore when it changed, in its group "
                                   "repository, locally. cartoagent never pushes: it prints the `git push` command for the user. "
                                   "Only for group Runbooks, and only when the user asked. --dry-run lists the "
                                   "changes.")
    p.add_argument("name")
    p.add_argument("-m", "--message", help="commit message (default: '<name>: update')")
    p.add_argument("--location", type=runbook.validate_location, metavar="group:REPO",
                   help="which group's copy, when two group repositories hold a Runbook of this name")
    p.set_defaults(func=cmd_commit)

    p = sub.add_parser("check", help="check structure, README sections, sizes (10 MB warns, 100 MB fails) and, for "
                                     "public ones, machine paths and private references",
                       description="Check a Runbook folder. The README must have the sections Prompt, How the prompt "
                                   "was handled, Results and Reproduce; they should come in that order. Sections "
                                   "out of order, a missing Open questions section, a Decisions section, a missing "
                                   "answer paragraph, an answer paragraph or Prompt left as the template text, or "
                                   "an empty required section only warn. Tracked "
                                   "files over 10 MB warn and over 100 MB fail. Public rules also fail on machine "
                                   "paths, references to personal or group folders and local Dataset paths.")
    p.add_argument("name")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.add_argument("--public", action="store_true", help="apply the public rules to a Private Runbook")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("promote", help="copy a personal or group Runbook into the public runbooks/ after the public "
                                       "checks (never commits)",
                       description="Copy a personal or group Runbook (record + summary/, not results/) into "
                                   "runbooks/<name>. Transcripts go along only with --transcripts (asked "
                                   "interactively when neither flag is given; exit 3 under --json).")
    p.add_argument("name")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--transcripts", dest="transcripts", action="store_true", default=None,
                   help="the user agreed to make the transcripts public")
    g.add_argument("--no-transcripts", dest="transcripts", action="store_false", help="keep transcripts private")
    p.add_argument("--remove-private", action="store_true",
                   help="also remove the private copy (`git rm`, uncommitted, in a group repository; deleted "
                        "outright for a personal one) and move its results/ to the public folder; refused with "
                        "--no-transcripts when it has transcripts, which would be lost")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which private copy to promote when there are several: personal or group:<repo>")
    p.add_argument("--check-only", dest="dry_run_promote", action="store_true",
                   help="run the checks and list the files without copying")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("transcript", help="export a Claude Code session into the runbook's transcripts/")
    p.add_argument("name")
    p.add_argument("--session", help="session .jsonl (default: the latest session of the current directory)")
    p.add_argument("--replies", action="store_true", help="include the agent's replies (*.dialogue.md)")
    p.add_argument("--title", help="document title")
    p.add_argument("--date", help="date prefix of the file name (default: the session's first message)")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.set_defaults(func=cmd_transcript)
