"""Subcommand plugins: a command group loads its subcommands from a package, one file per subcommand.

A group such as `cartoagent plot` keeps its own subcommands in `commands/plot.py` and loads further ones
from the plugin package `cartoagent/commands/_plot/`:

    def register(subparsers):
        sub = add_group(subparsers, "plot", help=...)
        ...                                                     # the group's own subcommands
        register_subcommands(sub, "cartoagent.commands._plot")  # one module per extra subcommand

Each plugin module defines `register(sub)`, which adds its subparser(s) to the group and sets `func` with
`set_defaults`, exactly like a top-level command module. A new subcommand is a new file: the group module
and cli.py stay untouched, so several people can add subcommands to one group without editing the same file.

Rules: modules are imported in name order; names starting with '_' are skipped (private helpers shared by
the plugins); a module without `register` is imported but registers nothing; an import error propagates
(a broken plugin must fail loudly, not vanish from the CLI).
"""

import importlib
import pkgutil


def plugin_modules(package_name):
    """Names of the plugin modules of a package (sorted; '_'-prefixed names skipped)."""
    pkg = importlib.import_module(package_name)
    return sorted(m.name for m in pkgutil.iter_modules(pkg.__path__) if not m.name.startswith("_"))


def register_subcommands(sub, package_name):
    """Import every plugin module of `package_name` and call its `register(sub)` when it has one.
    Returns the full names of the modules that registered."""
    done = []
    for name in plugin_modules(package_name):
        module = importlib.import_module(f"{package_name}.{name}")
        register = getattr(module, "register", None)
        if callable(register):
            register(sub)
            done.append(module.__name__)
    return done
