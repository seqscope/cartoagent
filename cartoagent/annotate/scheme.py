"""cartloader's factor-annotation scheme: annotate_factors_with_llm.py (prompt joint.v2) and
generate_candidate_labels_with_llm.py (prompt candidates.v1), ported line by line (PROMPT_SOURCE).

The code is cartoagent-lite's (`lite/cartoagent_lite/annotate_scheme.py`, moved there 2026-12-02; ADR 0022): the
statistics, the marker genes, the evidence per factor, the prompt texts, the response schema and the post-processing
are defined in that file's text, and every name of it is a name of this module. Kept here: the one error as a
UserFixableError (prompt_context), and the check against a local cartloader checkout ($CARTOAGENT_CARTLOADER,
prompt_source).

For the same inputs, build_request(..., ext=None) returns exactly cartloader's (name, system, user, schema, ids).
tests/test_annotate_scheme.py checks this byte for byte against goldens made from cartloader by
scripts/refresh-annotate-goldens.py, and against a local cartloader checkout when CARTOAGENT_CARTLOADER is set.
"""

import logging
import os
import re
from pathlib import Path

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_s = _lite.load("annotate_scheme", needs=("build_profiles", "build_request", "prompt_context", "response_schema",
                                          "to_annotations", "alias_table", "candidate_request",
                                          "candidate_postprocess", "SchemeError"))
globals().update({_k: _v for _k, _v in vars(_s).items() if not _k.startswith("__")})

log = logging.getLogger("cartoagent")
CARTLOADER_ENV = "CARTOAGENT_CARTLOADER"


def prompt_context(usable, samples, tissues, candidates, organism, mode, closed):
    """lite's prompt_context, with its error as a UserFixableError (exit 4)."""
    try:
        return _s.prompt_context(usable, samples, tissues, candidates, organism, mode, closed)
    except _s.SchemeError as e:
        raise UserFixableError(str(e)) from None


# =====================================================================================================
# Where the port came from: the optional local cartloader checkout ($CARTOAGENT_CARTLOADER)
# =====================================================================================================

def cartloader_dir():
    """The cartloader checkout named by $CARTOAGENT_CARTLOADER, or None when it is unset or holds no
    annotate_factors_with_llm.py. Only read, never written."""
    root = os.environ.get(CARTLOADER_ENV)
    if not root:
        return None
    p = Path(root).expanduser()
    return p if (p / CARTLOADER_SCRIPT).exists() else None


def _script_version(path):
    m = re.search(r'^PROMPT_VERSION\s*=\s*"([^"]+)"', Path(path).read_text(encoding="utf-8"), flags=re.M)
    return m.group(1) if m else None


def prompt_source():
    """PROMPT_SOURCE, plus what the local cartloader checkout has now when $CARTOAGENT_CARTLOADER is set: the
    script paths, their _s.PROMPT_VERSION and the commit. Logs a warning when a version differs from the port."""
    from cartoagent import tools

    src = dict(_s.PROMPT_SOURCE)
    d = cartloader_dir()
    if d is None:
        return src
    script, cand_script = d / CARTLOADER_SCRIPT, d / CARTLOADER_CANDIDATES_SCRIPT
    src["local_script"] = str(script)
    src["local_prompt_version"] = _script_version(script)
    if cand_script.exists():
        src["local_candidates_script"] = str(cand_script)
        src["local_candidate_prompt_version"] = _script_version(cand_script)
    src["local_commit"] = tools.git_commit(d)
    for key, ported, rel in (("local_prompt_version", _s.PROMPT_VERSION, CARTLOADER_SCRIPT),
                             ("local_candidate_prompt_version", _s.CANDIDATE_PROMPT_VERSION,
                              CARTLOADER_CANDIDATES_SCRIPT)):
        if src.get(key) and src[key] != ported:
            log.warning("cartloader's %s now has prompt %s, but cartoagent ported %s: review "
                        "cartoagent/annotate/scheme.py and run scripts/refresh-annotate-goldens.py",
                        rel, src[key], ported)
    return src
