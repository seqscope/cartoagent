"""Where things live: the checkout, the Workspace, the Runbooks of each tier, the cache.

Runbooks come in three tiers, told apart by their folder alone:
  public    <checkout>/runbooks/<name>/                 the public repository; reached only by Promotion
  group     <workspace>/groups/<repo>/runbooks/<name>/  a clone of a group's private GitHub repository
  personal  <workspace>/personal/<name>/                this machine only; tracking it is the user's business

A Workspace (`cartoagent workspace init`) is a folder outside the checkout whose .claude/settings.local.json names
this checkout as CARTOAGENT_HOME. cartoagent reads that file itself, so the Workspace is found under any coding
agent and in a plain terminal, by walking up from the current directory (Claude Code also passes the settings on
as environment variables). The other settings of the file (the Runbook, the threads, offline) are put into the
environment when a command starts (`apply_workspace_env`). The checkout holds no private work.

Environment overrides (all optional):
  CARTOAGENT_HOME       the cartoagent checkout (default: the directory above this package, if it has pyproject.toml)
  CARTOAGENT_WORKSPACE  the Workspace (default: found from the current directory)
  CARTOAGENT_CACHE      extract and download cache (default: <workspace>/cache, else <checkout>/cache, or
                        /tmp/cartoagent-cache in Lambda, or ~/.cache/cartoagent when there is neither)
"""

import json
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
WORKSPACE_SETTINGS = Path(".claude") / "settings.local.json"


def in_lambda():
    return bool(os.environ.get("AWS_LAMBDA_RUNTIME_API") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def home():
    """The cartoagent checkout (has pyproject.toml, skills/, runbooks/), or None for a plain package install."""
    env = os.environ.get("CARTOAGENT_HOME")
    if env:
        return Path(env).expanduser().resolve()
    cand = PACKAGE_DIR.parent
    return cand if (cand / "pyproject.toml").is_file() else None


def require_home():
    from cartoagent.errors import UserFixableError
    h = home()
    if h is None:
        raise UserFixableError("this command needs a cartoagent checkout; set CARTOAGENT_HOME to its path")
    return h


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def workspace_env(folder):
    """The cartoagent environment a Workspace's settings set ({} when there is none or it cannot be read)."""
    try:
        cfg = json.loads((Path(folder) / WORKSPACE_SETTINGS).read_text())
    except (OSError, ValueError):
        return {}
    env = cfg.get("env") if isinstance(cfg, dict) else None
    return {k: str(v) for k, v in env.items() if k.startswith("CARTOAGENT_")} if isinstance(env, dict) else {}


def workspace_dir(start=None):
    """The Workspace: CARTOAGENT_WORKSPACE, else the Workspace of this checkout that contains `start` (default: the
    current directory), i.e. the nearest ancestor whose .claude/settings.local.json sets CARTOAGENT_HOME to this
    checkout. Inside the checkout there is no Workspace. None when there is none."""
    env = os.environ.get("CARTOAGENT_WORKSPACE")
    if env and start is None:
        return Path(env).expanduser().resolve()
    h = home()
    if h is None:
        return None
    try:
        here = Path(start or os.getcwd()).expanduser().resolve()
    except OSError:
        return None
    if _inside(here, h):
        return None
    for d in (here, *here.parents):
        named = workspace_env(d).get("CARTOAGENT_HOME")
        if named:
            return d if Path(named).expanduser().resolve() == h else None
    return None


WORKSPACE_ENV_KEYS = ("CARTOAGENT_RUNBOOK", "CARTOAGENT_THREADS", "CARTOAGENT_OFFLINE")


def apply_workspace_env():
    """Put the Runbook, threads and offline settings of the Workspace (`workspace init --runbook / --threads /
    --offline`) into the environment of this process, each only when it is not set already. Claude Code passes
    the settings file on by itself; another coding agent or a plain terminal does not, and without this a
    Workspace set to offline would still read the network there. Returns what was applied; never raises."""
    applied = {}
    try:
        ws = workspace_dir()
        if ws is None:
            return applied
        env = workspace_env(ws)
        for key in WORKSPACE_ENV_KEYS:
            if env.get(key) and key not in os.environ:
                os.environ[key] = applied[key] = env[key]
    except Exception:   # noqa: BLE001 - settings that cannot be read never stop a command
        pass
    return applied


def personal_dir():
    ws = workspace_dir()
    return ws / "personal" if ws else None


def groups_dir():
    ws = workspace_dir()
    return ws / "groups" if ws else None


def group_names():
    """The group repositories of the Workspace: git clones directly under groups/, sorted. A folder there that is
    not a git repository (a failed clone, a folder made by hand) is not a group repository."""
    g = groups_dir()
    if not g or not g.is_dir():
        return []
    return sorted(d.name for d in g.iterdir()
                  if d.is_dir() and not d.is_symlink() and not d.name.startswith(".") and (d / ".git").exists())


def group_repo(name):
    g = groups_dir()
    return g / name if g else None


def cache_dir():
    env = os.environ.get("CARTOAGENT_CACHE")
    if env:
        return Path(env).expanduser().resolve()
    if in_lambda():
        return Path("/tmp/cartoagent-cache")
    ws = workspace_dir()
    if ws is not None:
        return ws / "cache"
    h = home()
    if h is not None:
        return h / "cache"
    return Path.home() / ".cache" / "cartoagent"


def public_runbooks_dir():
    h = home()
    return h / "runbooks" if h else None
