"""Subcommand plugins of `cartoagent figures` (accept, collect).

Contract (cartoagent/plugins.py): one file per subcommand. Each module `<name>.py` defines
`register(sub)`, where `sub` is the group's subparsers object; it adds its subparser with
`sub.add_parser(...)` and sets `func=<callable(args) -> dict | None>` with `set_defaults`.
The subcommands the group had before (status, check, build, add, verify, ...) stay in commands/figures.py.
"""
