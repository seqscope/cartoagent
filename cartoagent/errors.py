"""Error kinds with stable exit codes, so skills, agents and the Lambda handler can react to failures.

exit 2: usage error (argparse, or a command run without a subcommand)
exit 3: ambiguous input: ask the user (`choices` lists the candidates when known)
exit 4: user-fixable (missing file, bad ROI, unknown gene, failed check)
exit 5: external tool failure (punkst / spatula / pmpoint / pmtiles returned non-zero)
"""


class CartoagentError(Exception):
    exit_code = 1


class UsageError(CartoagentError):
    exit_code = 2


class AmbiguousError(CartoagentError):
    """`choices`: the candidates the user must pick from (e.g. Sample ids), when known."""
    exit_code = 3

    def __init__(self, msg="", choices=None):
        super().__init__(msg)
        self.choices = list(choices) if choices is not None else None


class UserFixableError(CartoagentError):
    exit_code = 4


class ToolFailure(CartoagentError):
    exit_code = 5
