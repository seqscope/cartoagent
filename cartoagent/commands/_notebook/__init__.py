"""Subcommand plugins of `cartoagent notebook` (status, run, show, graph, new, backup).

Contract (cartoagent/plugins.py): one file per subcommand. Each module `<name>.py` defines
`register(sub)`, where `sub` is the group's subparsers object; it adds its subparser with
`sub.add_parser(...)` and sets `func=<callable(args) -> dict | None>` with `set_defaults`.
`_common.py` holds what the subcommands share (finding the Runbook and a notebook).
"""
