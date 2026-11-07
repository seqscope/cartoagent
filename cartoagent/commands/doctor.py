"""`cartoagent doctor`: check the environment (tools, paths, Workspace and its Runbook tiers, CartoStore reachability, and
whether the opt-in CartoScope bookmark read is configured; that check makes no network call)."""

import platform
import sys
import urllib.error
import urllib.request
from pathlib import Path

from cartoagent import __version__, bookmark, cli, paths, tools
from cartoagent.commands.workspace import workspace_status
from cartoagent.errors import UserFixableError

CARTOSTORE_PROBE = "https://cartostore.s3.amazonaws.com/metadb/metaSummary.tsv"
REQUIRED = ("punkst", "pmpoint", "spatula", "pmtiles")


def _probe(url, timeout=10):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": f"cartoagent/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except (urllib.error.URLError, OSError) as e:
        return False, str(getattr(e, "reason", e))


def cmd_doctor(args):
    rep = {"cartoagent": __version__, "python": sys.version.split()[0],
           "platform": f"{platform.system()} {platform.machine()}", "lambda": paths.in_lambda(),
           "home": str(paths.home()) if paths.home() else None,
           "workspace_dir": str(paths.workspace_dir()) if paths.workspace_dir() else None,
           "personal": str(paths.personal_dir()) if paths.personal_dir() else None,
           "groups": [], 
           "cache": str(paths.cache_dir()), "tools": {}, "network": None,
           "bookmark_read": bookmark.config_status()}
    missing = []
    for t in REQUIRED:
        b = tools.find_binary(t)
        rep["tools"][t] = {"path": b, "version": tools.tool_version(t) if b else None}
        if not b:
            missing.append(t)
    if not args.offline:
        ok, msg = _probe(CARTOSTORE_PROBE)
        rep["network"] = {"cartostore": ok, "detail": msg}

    cli.echo(f"cartoagent {rep['cartoagent']}  python {rep['python']}  {rep['platform']}"
             + ("  (AWS Lambda)" if rep["lambda"] else ""))
    cli.echo(f"checkout: {rep['home'] or '(none: package install)'}")
    if rep["workspace_dir"]:
        from cartoagent.commands.repo import _describe, status
        rep["groups"] = [status(paths.group_repo(g)) for g in paths.group_names()]
        cli.echo(f"Workspace: {rep['workspace_dir']}")
        cli.echo(f"  personal Runbooks: {rep['personal']}")
        if rep["groups"]:
            for st in rep["groups"]:
                cli.echo("  group " + _describe(st))
        else:
            cli.echo("  group repositories: none (cartoagent repo add <git URL>)")
    else:
        cli.echo("Workspace: none (personal and group Runbooks need one: cartoagent workspace init <folder>)")
    legacy = paths.home() / "private" / "runbooks" if paths.home() else None
    if legacy is not None and legacy.is_dir() and any((d / "runbook.yaml").is_file() for d in legacy.iterdir()):
        rep["legacy_private"] = str(legacy)
        cli.echo(f"note: {legacy} holds Runbooks of an earlier version; cartoagent no longer looks there. Move them "
                 "into a Workspace's personal/ or a group repository's runbooks/")
    cli.echo(f"cache:    {rep['cache']}")
    for t, v in rep["tools"].items():
        cli.echo(f"{t:<8} {v['path'] or 'MISSING: ' + tools.INSTALL_HINT[t]}"
                 + (f"  [{v['version']}]" if v.get("version") else ""))
    br = rep["bookmark_read"]
    if br["configured"]:
        src = "+".join(sorted({v for v in br["source"].values() if v}))
        cli.echo(f"CartoScope bookmark read: configured (from {src})")
    else:
        why = br["error"] or ("opt-in; set " + ", ".join(bookmark.CONFIG[k][0] for k in br["missing"])
                              + f" or write {br['file']}")
        cli.echo(f"CartoScope bookmark read: not configured ({why})")
    rep["workspace"] = workspace_status(Path.cwd(), paths.home())
    ws = rep["workspace"]
    if ws:
        stale = ws["missing"] + ws["stale"]
        cli.echo(f"workspace: {ws['folder']}  {ws['skills']} skills linked"
                 + (f"  (out of date: {', '.join(stale)}; run `cartoagent workspace init`)" if stale else ""))
    if rep["network"] is not None:
        cli.echo(f"CartoStore: {'reachable' if rep['network']['cartostore'] else 'NOT reachable'} "
                 f"({rep['network']['detail']})")
    if missing and args.strict:
        raise UserFixableError(f"missing tools: {', '.join(missing)}")
    rep["missing"] = missing
    return rep


def register(subparsers):
    p = subparsers.add_parser("doctor", help="check tools, paths, the Workspace with its group repositories, and "
                                               "CartoStore access")
    p.add_argument("--offline", action="store_true", help="skip the network check")
    p.add_argument("--strict", action="store_true", help="exit 4 when a tool is missing")
    p.set_defaults(func=cmd_doctor)
