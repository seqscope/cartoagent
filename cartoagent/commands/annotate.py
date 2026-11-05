"""`cartoagent annotate <subcommand>`: name every Factor of a Layer jointly from its evidence.

Annotation reads the evidence of all labels of one Layer together (marker genes, the Marker reference,
composition and location, crosstabs with other Layers) and writes one draft name per label into the Names
table and the Labels store. Two modes:

- agent mode (default): the Claude Code agent reads the evidence packets and writes the annotations JSON
  itself; no API key is needed;
- API mode (optional): cartoagent sends the evidence to the Claude API with ANTHROPIC_API_KEY.

Names stay drafts (label status) until the user approves them; only approved names override Catalog names.

Subcommands (one file each in cartoagent/commands/_annotate/, loaded by cartoagent/plugins.py; a
subcommand with a dash lives in a file with an underscore, e.g. markers-ref in markers_ref.py):

- candidates    candidate names for the labels (API mode)
- evidence      the evidence of every label of a Layer from the Catalog, and the agent-mode prompt
- apply         check an annotations JSON and write the Names table, review tables and an HTML report
- call          send one annotation request to the Claude API (ANTHROPIC_API_KEY)
- run           evidence, request and apply in one go (API mode)
- verify        an adversarial check of the names against the evidence
- ingest        read verified annotations into the Labels store
- view          a local review page of the labels (cards, probes, notes)
- reference     project reference profiles onto the labels
- markers-ref   check the user's Marker reference against a Model's panel
- packets       write the evidence packets the annotator reads; packets merge records its proposals
- gate          the anatomy gate: which region and domain names the Anatomy reference contradicts (never confirms)
- status        each name's gene support and home-check light, with its label status
- round         record a naming round (a snapshot of every label of the Labels store)
- stop          the stop rule: stop when nothing changed and nothing is stale, or at the round budget
- combine       read several Factors as one; their dependent region and domain labels become stale
- subfactorize  refit one or a few programs locally at a child K (punkst); mark dependent labels stale

The Label release itself is `cartoagent names release`.
"""

from cartoagent.cli import add_group
from cartoagent.plugins import register_subcommands

HELP = ("name every Factor of a Layer jointly from its evidence; the Claude Code agent annotates by default, "
        "the Claude API is optional")


def register(subparsers):
    sub = add_group(subparsers, "annotate", help=HELP)
    register_subcommands(sub, "cartoagent.commands._annotate")
