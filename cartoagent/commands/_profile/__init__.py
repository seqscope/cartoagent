"""Subcommand plugins of `cartoagent profile` (labels and genes along an axis, or by a distance).

Contract (cartoagent/plugins.py): one file per subcommand. Each module `<name>.py` defines
`register(sub)`, where `sub` is the group's subparsers object; it adds its subparser with
`sub.add_parser(...)` and sets `func=<callable(args) -> dict | None>` with `set_defaults`.
`commands/profile.py` loads every module here, in name order, at the end of its own `register()`;
modules whose name starts with '_' are skipped (shared helpers). Import errors propagate.
Commands follow the CLI contract (docs/reference/cli-contract.md): return a dict and print with
`cli.echo()`, raise `errors.*` for exit codes 3-5, run external tools through `tools.run`.
"""
