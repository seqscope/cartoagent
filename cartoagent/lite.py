"""Finds and imports cartoagent-lite, the package cartoagent is built on (the git submodule at <checkout>/lite).

Code both packages need is kept once, in cartoagent-lite (docs/adr/0022-cartoagent-lite-is-the-base.md); a cartoagent
module gets it with `load(name)`. There is no second install: the folder that holds `cartoagent_lite/` is put first
on `sys.path` (a plain path entry, so worker processes can unpickle lite objects too).

cartoagent never downloads punkst (ADR 0022): every `load(...)` switches lite's download off (NO_DOWNLOAD), so a
lite function called from a cartoagent command stops with one sentence where a lite script would fetch the release.
"""
import importlib
import sys
from pathlib import Path

from cartoagent import paths
from cartoagent.errors import UserFixableError

FETCH = "Run this in the checkout: git submodule update --init lite"
CLONE = "git clone --recurse-submodules https://github.com/seqscope/cartoagent.git"
NO_DOWNLOAD = {"punkst_run": "ALLOW_DOWNLOAD"}     # lite module -> its switch that cartoagent turns off on import


class LiteMissing(UserFixableError):
    """cartoagent-lite cannot be imported, or is older than this cartoagent needs (exit 4); the message says what to run."""


def roots():
    """Folders that may hold cartoagent_lite/, first match wins: next to this package, then CARTOAGENT_HOME."""
    out = [paths.PACKAGE_DIR.parent / "lite"]
    h = paths.home()
    if h is not None and h / "lite" not in out:
        out.append(h / "lite")
    return out


def folder():
    """The first root that holds cartoagent_lite/__init__.py, or None."""
    for r in roots():
        if (r / "cartoagent_lite" / "__init__.py").is_file():
            return r
    return None


def _missing():
    """The LiteMissing for 'no cartoagent_lite/ in any root'."""
    for r in roots():
        if r.is_dir():
            return LiteMissing(f"cartoagent needs the cartoagent-lite code in {r}, and that folder is empty. {FETCH}")
    return LiteMissing("cartoagent needs cartoagent-lite, which comes with a cartoagent checkout (its lite/ folder). "
                       f"Get a checkout with: {CLONE}")


def load(name, needs=()):
    """The module cartoagent_lite.<name>. Raises LiteMissing with what to run when it cannot be had, or when it lacks a
    name in `needs`."""
    if "cartoagent_lite" not in sys.modules:
        f = folder()
        if f is not None and str(f) not in sys.path:
            sys.path.insert(0, str(f))
    try:
        mod = importlib.import_module("cartoagent_lite." + name)
    except ModuleNotFoundError as e:
        if not (e.name or "").startswith("cartoagent_lite"):
            raise
        if folder() is None:
            raise _missing() from None
        raise LiteMissing(f"the cartoagent-lite code in {folder()} has no module cartoagent_lite.{name}; it is older "
                          f"than this cartoagent needs. {FETCH}") from None
    for symbol in needs:
        if not hasattr(mod, symbol):
            where = getattr(sys.modules.get("cartoagent_lite"), "__file__", None)
            where = str(Path(where).parent.parent) if where else "lite/"
            raise LiteMissing(f"the cartoagent-lite code in {where} is older than this cartoagent needs "
                              f"(cartoagent_lite.{name} has no {symbol}). {FETCH}")
    _switch_downloads_off()
    return mod


def _switch_downloads_off():
    """Turn off every switch of NO_DOWNLOAD, whichever lite module was asked for: lite functions import punkst_run
    late, inside the function, so the switch is set as soon as cartoagent loads anything from lite."""
    for other, switch in NO_DOWNLOAD.items():
        try:
            m = importlib.import_module("cartoagent_lite." + other)
        except ModuleNotFoundError:
            continue                    # an older lite without that module has no download to switch off
        if hasattr(m, switch):
            setattr(m, switch, False)
