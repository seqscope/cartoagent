"""Where things live: the checkout, the private repository, the cache.

Environment overrides (all optional):
  CARTOAGENT_HOME     the cartoagent checkout (default: the directory above this package, if it has pyproject.toml)
  CARTOAGENT_PRIVATE  the private repository (default: <home>/private)
  CARTOAGENT_CACHE    extract and download cache (default: <private>/cache, or /tmp/cartoagent-cache in Lambda,
                      or ~/.cache/cartoagent when there is no checkout)
"""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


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


def private_dir():
    env = os.environ.get("CARTOAGENT_PRIVATE")
    if env:
        return Path(env).expanduser().resolve()
    h = home()
    return h / "private" if h else None


def cache_dir():
    env = os.environ.get("CARTOAGENT_CACHE")
    if env:
        return Path(env).expanduser().resolve()
    if in_lambda():
        return Path("/tmp/cartoagent-cache")
    p = private_dir()
    if p is not None and p.is_dir():
        return p / "cache"
    return Path.home() / ".cache" / "cartoagent"


def public_runbooks_dir():
    h = home()
    return h / "runbooks" if h else None


def private_runbooks_dir():
    p = private_dir()
    return p / "runbooks" if p else None
