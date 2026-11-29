"""`cartoagent runbook new | list | check | index | share | commit | promote | transcript | move-cache |
copy-rules`."""

import sys

from cartoagent import agents, cli, runbook, transcript
from cartoagent.errors import AmbiguousError, UserFixableError


def _parse_datasets(items):
    out = {}
    for it in items or []:
        alias, sep, ref = it.partition("=")
        if not sep or not alias.strip() or not ref.strip():
            raise UserFixableError(f"--dataset expects ALIAS=REF (CartoStore id or Catalog URL), got '{it}'")
        out[alias.strip()] = ref.strip()
    return out


def _prompt_text(source):
    """The prompt for `runbook new --prompt-file`: the text of the file, or of standard input for `-`."""
    import os
    from pathlib import Path
    if source is None:
        return None
    if source == "-":
        text = sys.stdin.read()
    else:
        path = Path(source).expanduser()
        if not path.is_file():
            raise UserFixableError(f"--prompt-file: no such file: {path}")
        text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        raise UserFixableError("--prompt-file: the prompt is empty; give the text the user typed, word for word")
    return text, (os.environ.get(agents.ENV_AGENT) or "").strip() or None


def cmd_new(args):
    given = _prompt_text(args.prompt_file)
    folder = runbook.create(args.name, title=args.title, datasets=_parse_datasets(args.dataset),
                            public=args.public, group=args.group, personal=args.personal,
                            prompt=given[0] if given else None, agent=given[1] if given else None)
    loc = runbook.location_of(folder) or ("public" if args.public else "personal")
    cli.echo(f"created {loc} runbook: {folder}")
    saved = None
    if given:
        saved = runbook.prompt_files(folder)[0][0]
        cli.echo(f"saved the prompt, word for word: {folder / saved}")
        cli.echo("Next, in runbook.yaml: say what was asked in 4 to 6 bullets under prompt: summary:")
    else:
        cli.echo("No prompt was saved. Save the prompt the user gave, word for word, as a Markdown file in "
                 "prompts/ and name it under prompt: in runbook.yaml (or create the Runbook with --prompt-file).")
    note = None
    if loc == "personal" and not args.personal:
        note = ("Personal Runbook: this Workspace has no group repository, so it stays on this machine. To make it "
                "a group Runbook later: clone the group repository yourself into this Workspace (`git clone "
                "https://github.com/<org>/<repository>.git groups/<repository>`), then "
                f"`cartoagent runbook share {args.name} --group <repo>` (and `cartoagent runbook commit "
                f"{args.name}`, then `git -C groups/<repository> push` yourself to share it).")
        cli.echo(note)
    return {"runbook": args.name, "location": loc, "path": str(folder), "note": note, "prompt": saved}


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


def _named(args):
    """(location, folder) of the Runbook `check` and `index` work on: the one named, or with no name the
    Runbook the current folder lies in. `args.name` is then set to the way a command names that folder."""
    if args.name:
        return runbook.find(args.name, args.location)
    here = runbook.standing_in() if not args.location else None
    if here is None:
        raise UserFixableError("give the name of the Runbook (cartoagent runbook list shows them), or type the "
                               "command inside the Runbook's folder")
    args.name = runbook.reach(here)
    return runbook._tier_of(here), here


def cmd_check(args):
    loc, folder = _named(args)
    public = True if args.public else None
    rep = runbook.check(folder, public=public)
    for i in rep.issues:
        cli.echo(str(i))
    cli.echo(f"{args.name} ({rep.location} rules): {len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    if rep.errors:
        raise UserFixableError(f"runbook '{args.name}' fails {len(rep.errors)} check(s)")
    return rep.as_dict()


def cmd_index(args):
    from cartoagent.pages import write as pages_write
    named = getattr(args, "runbook_opt", None)
    if named and args.name and named != args.name:
        raise UserFixableError(f"two Runbooks were named ({args.name} and --runbook {named}): name one")
    args.name = args.name or named
    loc, folder = _named(args)
    if args.check or getattr(args, "dry_run", False):
        behind = pages_write.check(folder)
        for b in behind:
            cli.echo(f"behind: {b['page']} ({b['why']})")
        res = {"runbook": args.name, "location": loc, "path": str(folder), "checked": True, "behind": behind}
        if not behind:
            cli.echo(f"{args.name}: every page is up to date")
        elif args.check:
            err = UserFixableError(f"{len(behind)} page(s) of '{args.name}' are behind; to write them: "
                                   f"cartoagent runbook index {args.name}")
            err.result = res
            raise err
        else:
            cli.echo(f"would write {len(behind)} page(s); nothing was written (--dry-run)")
        return res
    res = pages_write.write_all(folder)
    written, made = list(res.get("written") or []), list(res.get("pages") or [])
    for page in written:
        cli.echo(f"wrote {page}")
    for page in res.get("removed") or []:
        cli.echo(f"removed {page} (a page written by an earlier version of cartoagent; it is no longer made)")
    for page in res.get("left") or []:
        cli.echo(f"left as it is: {page} (cartoagent did not write this file; a Runbook has no such page, so "
                 "move it out of the Runbook's tracked folders)")
    same = len([p for p in made if p not in written])
    if same:
        cli.echo(f"{same} page(s) were already up to date")
    for line in res.get("problems") or []:
        cli.echo(f"warning: not written: {line}")
    cli.echo(f"To start reading, open this file in a web browser (double-click it): {folder / _front_page()}")
    out = {"runbook": args.name, "location": loc, "path": str(folder), "pages": made, "written": written,
           "warnings": list(res.get("problems") or [])}
    out["removed"] = list(res.get("removed") or [])
    out["left"] = list(res.get("left") or [])
    return out


def cmd_move_cache(args):
    from cartoagent.notebook import move_cache
    loc, folder = _named(args)
    res = move_cache.move(folder, dry_run=args.dry_run or args.dry_run_move)
    for line in move_cache.lines(res, args.name):
        cli.echo(line)
    if res["moved"]:
        cli.echo(f"To see that nothing else changed: cartoagent notebook status --runbook {args.name}")
    res.update(location=loc, name=args.name)
    return res


def cmd_copy_rules(args):
    from pathlib import Path
    from cartoagent.notebook import copy_rules, move_cache
    loc, folder = _named(args)
    found = copy_rules.rules(folder)
    text = copy_rules.exclude_file(found)
    out = None
    if args.out:
        out = Path(args.out).expanduser()
        if out.is_dir():
            raise UserFixableError(f"--out {args.out} is a folder: give the name of the file to write, for "
                                   f"example {out / (folder.name + '.leave-out.txt')}")
        if not out.parent.is_dir():
            raise UserFixableError(f"--out: the folder {out.parent} is not there: make it, or name a file in a "
                                   "folder that is")
        if not args.dry_run:
            out.write_text(text, encoding="utf-8")
        cli.echo(f"{'would write' if args.dry_run else 'wrote'} {out}")
    else:
        cli.echo(text.rstrip("\n"))
        cli.echo("")
    for row in found["left_out"]:
        if row["files"] > 1 or row["bytes"] >= 1024 ** 2:      # a unit's link is one tiny file: not worth a line
            cli.echo(f"left out: {row['path']} {copy_rules.size_text(row['bytes'])} ({row['why']})")
    cli.echo(f"Left out of the copy: {copy_rules.size_text(found['left_out_bytes'])} in "
             f"{found['left_out_files']} file(s). Copied: {copy_rules.size_text(found['kept_bytes'])} in "
             f"{found['kept_files']} file(s).")
    line = copy_rules.command(found, out=str(out) if out else None, dest=args.to)
    cli.echo("To copy the Runbook, run yourself" + ("" if args.to else
             f" (put the other computer and the folder there in place of {copy_rules.DEST})") + ":")
    cli.echo(f"  {line}")
    cli.echo("Copy with rsync, as above. zip and scp -r follow the link `cache` of each unit and would copy the "
             "cache as well.")
    note = move_cache.notice(folder, args.name)
    if note:
        cli.echo(note)
    return {**found, "name": args.name, "location": loc, "out": str(out) if out else None, "exclude_file": text,
            "command": line}


def _front_page():
    from cartoagent import pages
    return getattr(pages, "FRONT_PAGE", "index.html")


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
    import datetime as dt
    from pathlib import Path
    loc, folder = runbook.find(args.name, args.location)
    found = args.session in (None, "latest")
    if found:
        other = agents.named_other_agent()
        if other:
            raise UserFixableError(
                f"{agents.ENV_AGENT} names {other}, whose sessions cartoagent cannot find by itself: export the "
                "conversation to a local file with that agent's own command (never one that uploads it) and pass "
                "--session FILE; when the agent has no export, this session has no Transcript")
        session = runbook.latest_session()
    else:
        session = Path(args.session).expanduser()
        if not session.is_file():
            raise UserFixableError(f"no such file: {session}")
    source = transcript.kind_of(session)
    if source is None:
        raise UserFixableError(
            f"{session} cannot be read as a conversation: it is neither a Claude Code session nor a log with one "
            "JSON object per line that says who spoke (role, type or source) and what (content or text). Export "
            "the conversation with your agent's own command and pass that file "
            f"({', '.join(transcript.EXPORT_SUFFIXES)}: kept as exported)")
    sid = Path(session).stem
    if source == "log":
        # the file name of a log is often the same for every conversation (transcript_full.jsonl): a few
        # characters from its first line keep two conversations of one day apart
        import hashlib
        with open(session, "rb") as fh:
            sid = f"{sid[:24]}-{hashlib.sha256(fh.readline()).hexdigest()[:8]}"
    if source == "export":
        date = args.date or dt.date.fromtimestamp(Path(session).stat().st_mtime).isoformat()
        first = folder / "transcripts" / f"{date}_{sid}.export{Path(session).suffix.lower()}"
        out, state = transcript.export_target(session, first)
        size = transcript.keep_export(session, out)
        cli.echo(f"{out}: {size:,} bytes, {transcript.EXPORT_NOTE}")
        cli.echo(f"  from {session}")
        if state == "same":
            cli.echo("  this export was already kept under that name; nothing changed")
        elif state == "numbered":
            cli.echo(f"  {first.name} holds another conversation and was left as it is; this one got a number "
                     "in its name")
        if args.replies or args.title:
            cli.echo("  --replies and --title apply to a Claude Code session or a conversation log (.jsonl) "
                     "only; the export was not changed")
        return {"runbook": args.name, "session": str(session), "out": str(out), "entries": None, "kind": source,
                "bytes": size, "note": transcript.EXPORT_NOTE, "target": state}
    kind = "dialogue" if args.replies else "prompts"
    name = sid if source == "log" else sid[:8]
    out = folder / "transcripts" / f"{args.date or _session_date(session)}_{name}.{kind}.md"
    n = transcript.export(session, out, replies=args.replies, title=args.title,
                          what="the conversation log" if source == "log" else "Claude Code session")
    what = transcript.describe(session)
    cli.echo(f"{out}: {n} entries")
    cli.echo(f"  {'conversation log' if source == 'log' else 'session'} {session} ({what['span']})")
    cli.echo(f"  first prompt: {what['first_prompt'] or '(none)'}")
    if found:
        cli.echo("  This is the latest Claude Code session of the current folder. If you worked in another coding "
                 "agent, it is not your session: export that conversation and pass --session FILE.")
    return {"runbook": args.name, "session": str(session), "out": str(out), "entries": n, "kind": source,
            "span": what["span"], "first_prompt": what["first_prompt"], "found": found}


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
                                   "the choices, so that the user is asked. Personal and group Runbooks need a Workspace. "
                                   "The new Runbook is in the notebook layout: runbook.yaml, prompts/ for the "
                                   "prompt word for word, names/, transcripts/, summary/ and the empty common/ "
                                   "and items/, which `cartoagent notebook new` fills. With --prompt-file the "
                                   "prompt is saved in prompts/ and named under prompt: in runbook.yaml; "
                                   "without it that block is left as comments to fill in. It has no README.md: "
                                   "the Front page index.html and the Prompt page prompt.html are written by "
                                   "cartoagent. Prints the folder.")
    p.add_argument("name", help="folder name: lowercase letters, digits and hyphens (e.g. kidney-first-look)")
    p.add_argument("--title", help="human title (default: from the name)")
    p.add_argument("--prompt-file", metavar="FILE",
                   help="the prompt the user gave, word for word, as a text file (- reads standard input). It is "
                        "copied unchanged to prompts/<date>-question.md and named under prompt: in runbook.yaml "
                        f"with today's date and the agent named by ${agents.ENV_AGENT}")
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
                       description="Run `runbook check` and commit the Runbook's tracked files (cache/, backups/ "
                                   "and, in a Runbook of the earlier layout, the top-level results/ stay "
                                   "ignored; the results/ of a large common group are left out) plus the group's .gitignore when it changed, in its group "
                                   "repository, locally. cartoagent never pushes: it prints the `git push` command for the user. "
                                   "Only for group Runbooks, and only when the user asked. --dry-run lists the "
                                   "changes.")
    p.add_argument("name")
    p.add_argument("-m", "--message", help="commit message (default: '<name>: update')")
    p.add_argument("--location", type=runbook.validate_location, metavar="group:REPO",
                   help="which group's copy, when two group repositories hold a Runbook of this name")
    p.set_defaults(func=cmd_commit)

    p = sub.add_parser("check", help="check the prompt, the pages, the notebooks, sizes (10 MB warns, 100 MB fails) "
                                     "and, for public ones, machine paths and private references",
                       description="Check a Runbook folder. The prompt must be there and not empty: the file named "
                                   "under prompt: in runbook.yaml, or the Markdown files of prompts/ (a missing "
                                   "prompt warns, and fails under the public rules). The same holds for what the "
                                   "Front page needs: summary: in runbook.yaml (the answer), prompt: summary: "
                                   "(what was asked, in bullets), and in summary/claims.yaml evidence for every "
                                   "claim that is not open and a result line under steps: for every notebook of "
                                   "a common group. A number written in digits in the answer or in a result line "
                                   "that the Report (or the Draft report that waits) shows nowhere warns, also "
                                   "under the public rules: a reader cannot check it. A guide.html, an HTML page beside a notebook, or a link from "
                                   "a notebook to an .html page also warns, and fails under the public rules: "
                                   "pages link only to pages and notebooks only to notebooks. Tracked files over 10 MB warn and over 100 MB fail. Public rules also "
                                   "fail on machine paths, references to personal or group folders and local "
                                   "Dataset paths.")
    p.add_argument("name", nargs="?", default=None,
                   help="the Runbook (default: the Runbook the current folder lies in)")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.add_argument("--public", action="store_true", help="apply the public rules to a Private Runbook")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("index", help="write the pages of a Runbook for a web browser: index.html (the Front page) "
                                     "and prompt.html (the Prompt page)",
                       description="Write the pages a person opens in a web browser, at the top of the Runbook "
                                   "folder: index.html (the Front page: the answer, what was asked, the findings, "
                                   "how the analysis was done, how to run it again and what to ask the agent) and "
                                   "prompt.html (the prompt, word for word). Also brings the first cell of the "
                                   "Report notebook up to date (what was found, what was asked and the steps), "
                                   "and deletes the pages that earlier versions of cartoagent wrote and that are "
                                   "no longer made; a file in such a place that cartoagent did not write is left "
                                   "as it is and named. No notebook is "
                                   "run and no result is changed. A page is written only when its content "
                                   "differs. Run it after editing runbook.yaml, claims.yaml or a notebook by "
                                   "hand. Prints what it wrote and the file to open. With --check: write "
                                   "nothing, list the pages that are not what would be written now, and exit 4 "
                                   "when there is one.")
    p.add_argument("name", nargs="?", default=None,
                   help="the Runbook (default: the Runbook the current folder lies in)")
    p.add_argument("--runbook", dest="runbook_opt", metavar="NAME", default=None,
                   help="the Runbook, named as `report export` and `notebook status` name it; the same as "
                        "giving NAME without the option")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.add_argument("--check", action="store_true",
                   help="write nothing; list the pages that are behind and exit 4 when there is one")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser(
        "move-cache", help="move a Runbook of the old layout to the one cache folder <runbook>/cache/ (runs "
                           "nothing, changes no result)",
        description="For a Runbook made before the cache was moved: its units keep their working files in a "
                    "folder inside the unit (common/<group>/cache, items/<name>/cache, summary/cache). This "
                    "command moves each of those folders to <runbook>/cache/<unit path>/ and leaves a link "
                    "named cache in the unit, so every path typed in a cell still works. It also writes the "
                    "paths of cache files in the run files at their new place (no hash changes), moves the "
                    "difference images, the review page and its reference images to review/, and makes the "
                    "saved notebook outputs show their images from results/ or from small previews in "
                    "previews/ instead of from the cache. No notebook is run, no cell is edited and no result "
                    "changes: `notebook status` says the same before and after. The files it rewrites (run "
                    "files, notebooks, item.json) are first copied to backups/<date>-before-move-cache/. "
                    "Running it again does nothing. --dry-run lists what it would do. `runbook check` says "
                    "when a Runbook still needs this.")
    p.add_argument("name", nargs="?", default=None,
                   help="the Runbook, by name or by its folder (default: the Runbook the current folder lies in)")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.add_argument("--dry-run", dest="dry_run_move", action="store_true",
                   help="change nothing; list what would be moved and rewritten")
    p.set_defaults(func=cmd_move_cache)

    p = sub.add_parser(
        "copy-rules", help="print what a copy of a Runbook to another computer leaves out, as an rsync exclude "
                           "file, and the rsync command to copy it",
        description="To read a Runbook on another computer (a laptop), copy its folder without the files that "
                    "are not needed for reading. This command prints that list as an rsync exclude file, the "
                    "size that is left out and the size that is copied, and the full rsync command. Left out: "
                    "the cache (<runbook>/cache/ and the link named cache in each unit), backups/, and the "
                    "results/ of a common group that is large (a file over 10 MB, or more than 50 MB in "
                    "total; a group named under tracked: in runbook.yaml is copied). Always copied: the "
                    "pages, the notebooks, the results/ of every Item folder and of summary/ whatever their "
                    "size, review/ and the previews/ of each unit. The list is made from the folder as it is "
                    "now and does not need `runbook commit`; make it again when the Runbook has grown. "
                    "Nothing is copied by this command. On the copy, the pages, the notebooks and `notebook "
                    "status` work; a command that needs the cache says that it was not copied.")
    p.add_argument("name", nargs="?", default=None,
                   help="the Runbook, by name or by its folder (default: the Runbook the current folder lies in)")
    p.add_argument("--out", "-o", metavar="FILE",
                   help="also write the list to this file; the printed rsync command then uses it "
                        "(--exclude-from=FILE). Without it the list is printed and the command names every "
                        "pattern itself")
    p.add_argument("--to", metavar="DEST",
                   help="where the copy goes, as rsync takes it (for example me@laptop:work/NAME or "
                        "/Volumes/disk/NAME), to print the command ready to run")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.set_defaults(func=cmd_copy_rules)

    p = sub.add_parser("promote", help="copy a personal or group Runbook into the public runbooks/ after the public "
                                       "checks (never commits)",
                       description="Copy a personal or group Runbook (its tracked files: the record, the "
                                   "notebooks in common/ and items/ with their results, and summary/; never "
                                   "cache/, backups/ or the top-level results/ of the earlier layout) into "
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

    p = sub.add_parser(
        "transcript", help="put the record of a session into the runbook's transcripts/",
        description="Put the record of a session into the Runbook's transcripts/. A Claude Code session file "
                    "(.jsonl; without --session the latest one of the current folder) is written as Markdown: the "
                    "user's prompts, and with --replies the agent's replies; tool calls and tool output are left "
                    "out. The conversation log of another coding agent (.jsonl with one JSON object per "
                    "line that says who spoke, in role, type or source, and what, in content or text; for "
                    "example Antigravity's transcript_full.jsonl) is given with --session and written as "
                    "Markdown the same way. The export of another coding agent, made with that agent's own command "
                    f"({', '.join(transcript.EXPORT_SUFFIXES)}), is given with --session and copied unchanged to "
                    "transcripts/<date>_<name>.export.<ext>: it is not filtered, so review it before Promotion. "
                    "Any other file is refused (exit 4). With "
                    f"{agents.ENV_AGENT} naming another agent, --session is required. The message names the "
                    "session file, its time span and its first prompt.")
    p.add_argument("name")
    p.add_argument("--session", metavar="FILE",
                   help="a Claude Code session .jsonl (default: the latest session of the current directory), "
                        "the conversation log of another coding agent (.jsonl, one JSON object per line), or "
                        "the export of another coding agent (.md, .txt, .html, .json), kept as it is")
    p.add_argument("--replies", action="store_true",
                   help="include the agent's replies (*.dialogue.md); a Claude Code session or a "
                        "conversation log (.jsonl) only")
    p.add_argument("--title", help="document title")
    p.add_argument("--date", help="date prefix of the file name (default: the session's first message)")
    p.add_argument("--location", type=runbook.validate_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public (default: the private one, then public)")
    p.set_defaults(func=cmd_transcript)
