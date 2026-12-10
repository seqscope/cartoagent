"""Marker shares: which label each Layer gives to the molecules of known marker genes.

A gene-sets file names marker genes of cell types or structures, and optionally which label of each Layer
counts as the matching one (the user's decision, recorded in the file). `cartoagent composition --gene-sets`
sums, per gene set and Layer, the marker molecules each label receives; `cartoagent plot marker-shares` draws
them; `cartoagent marker-ceiling` (cartoagent/ceiling.py) reads the same file.

Gene-sets file (TSV, columns read by name, '#' lines and blank lines ignored):

    set           gene     match                       class
    Endothelial   PECAM1   t12-f48:7;xeniumranger:3
    Endothelial   CD34
    Mesangial     PDGFRB   t12-f48:12;topact:Mix

- `set` and `gene` are required; a `gene` cell may hold a comma list. Set order = file order.
- `match` (optional) gives the matching labels of the set: items separated by ';', each `LAYER:T,T` or
  `T,T` (no layer: every Layer without its own item). A target T is a label K (integer) or a label name; for a
  table made with --groups, a group name. An item for a model also covers its '<model>-cell' Layer unless that
  Layer has its own item. The match of a set may be split over its rows; the items are joined. Names that hold
  ',' or ';' cannot be given by name: use K.
- `class` (optional, read by marker-ceiling only): the marker class of the set. Without it, sets that match the
  same labels of the ceiling's Layer form one class.

Shares table (<out>.marker-shares.tsv), one row per set x Layer x unit x label:

    set layer K name mass fraction coverage <per> n_molecules matching  (+ color total_mass labeled_mass genes
    match sample dataset, and groups members background with --groups)

- <per> is `roi` or `gene` (--per): the ROI or marker gene the row sums; the value 'pooled' sums them all (every
  ROI, every gene of the set).
- mass: the set's marker count the label receives. Hard (default): count of the molecules whose top label K1 is
  K. Soft (--soft): count * P over K1..K3.
- K = -1, name 'No call': the marker count no label receives (unlabelled molecules; with --soft also the
  probability left beyond K3). Fractions = mass / total marker count of the unit, so they sum to 1 with the No
  call row.
- coverage = labelled mass / total marker count (1 - No call fraction).
- n_molecules: molecules whose K1 is K (No call: molecules with no K1).
- matching: True for the set's matching labels in this Layer, False otherwise (No call: False); empty when the
  file gives no match for this Layer.

match_summary gives, per set x Layer x unit, the share in the matching labels (match_share) and, when coverage is
below 1, the same share of the labelled molecules only (match_share_of_labelled = match_share / coverage).
Python here only sums counts (docs/adr/0002).

The gene sets, the matching labels, the shares and their summary are cartoagent-lite's
(cartoagent_lite/marker_shares.py; docs/adr/0022-cartoagent-lite-is-the-base.md), kept once; this module gives them
cartoagent's Layers, log and exit codes.
"""

import functools
import logging

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_ms = _lite.load("marker_shares", needs=("GeneSet", "shares", "match_summary", "recompute_matching", "read_gene_sets"))

log = logging.getLogger("cartoagent")

POOLED = _ms.POOLED
NO_CALL = _ms.NO_CALL
NO_CALL_K = _ms.NO_CALL_K
NO_CALL_HEX = _ms.NO_CALL_HEX
PER = _ms.PER
COLUMNS = _ms.COLUMNS
GeneSet = _ms.GeneSet
columns = _ms.columns
all_genes = _ms.all_genes
items_for = _ms.items_for
matching_mask = _ms.matching_mask
has_match = _ms.has_match


def _user(fn, **fixed):
    """fn with lite's MarkerSharesError turned into UserFixableError (exit 4) and its notes into log warnings."""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        try:
            return fn(*a, **{**fixed, **k})
        except _ms.MarkerSharesError as e:
            raise UserFixableError(str(e).rstrip(".")) from None
    return wrapped


parse_match = _user(_ms.parse_match)
read_gene_sets = _user(_ms.read_gene_sets)
parse_gene_set_args = _user(_ms.parse_gene_set_args)
combine = _user(_ms.combine)
apply_match_file = _user(_ms.apply_match_file)
resolve_targets = _user(_ms.resolve_targets, note=log.warning)
matching_ks = _user(_ms.matching_ks, note=log.warning)
per_column = _user(_ms.per_column)
match_summary = _user(_ms.match_summary)
recompute_matching = _user(_ms.recompute_matching, note=log.warning)


class _LiteLayer:
    """A Layer as cartoagent-lite reads it: id, n_labels, names {K: name}, colors {K: hex}."""

    def __init__(self, lay):
        self.id, self.n_labels, self.names = lay.id, lay.n_labels, lay.names
        try:
            self.colors = dict(zip(lay.colors["K"].astype(int), lay.colors["hex"]))
        except Exception:   # noqa: BLE001  colours are cosmetic; never fail a table on them
            self.colors = {}


def shares(df, layers, sets, hard=True, per="roi", identity=None, groups=None):
    """Long shares table (module doc) for the molecule table `df` (columns count roi gene <layer>_K1..) and Layer
    objects `layers`. per: 'roi' or 'gene' (rows per ROI or per marker gene, plus the pooled rows). identity:
    {sample, dataset} columns. groups: {layer id: {group name: [K]}} for group names in match targets.
    cartoagent-lite's marker_shares.shares."""
    return _user(_ms.shares, note=log.warning)(df, [_LiteLayer(ly) for ly in layers], sets, hard=hard, per=per,
                                               identity=identity, groups=groups)
