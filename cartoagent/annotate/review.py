"""Checks and review tables for an annotations JSON (agent mode: the agent wrote it from the prompt of
`cartoagent annotate evidence`; API mode: the Claude API's answer saved by cartoagent).

The code is cartoagent-lite's (`lite/cartoagent_lite/annotate_review.py`, moved there 2026-12-02; ADR 0022):
validate, merge_answers, review_table, diff_table, validation_table, names_proposals and store_labels are defined
in that file's text, and every name of it is a name of this module. Kept here: load_json with lite's error as a
UserFixableError (exit 4).
"""

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_r = _lite.load("annotate_review", needs=("validate", "merge_answers", "review_table", "diff_table",
                                          "validation_table", "counts", "names_proposals", "store_labels",
                                          "load_json", "stem", "ReviewError"))
globals().update({_k: _v for _k, _v in vars(_r).items() if not _k.startswith("__")})


def load_json(path, what):
    """A JSON file, or UserFixableError (exit 4) naming what it should be."""
    try:
        return _r.load_json(path, what)
    except _r.ReviewError as e:
        raise UserFixableError(str(e)) from None
