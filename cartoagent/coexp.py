"""The earlier name of cartoagent/coloc.py, kept so that a saved script of a Runbook that imports
`cartoagent.coexp` still runs. It is the same module under a second name (every function, also the ones that start
with an underscore, and `CoexpInputError`); new code imports cartoagent.coloc."""

import sys

from cartoagent import coloc

sys.modules[__name__] = coloc
