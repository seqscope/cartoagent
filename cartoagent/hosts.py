"""Where a Factor's signal sits within one Layer: whole-signal hosts, compartment means and gene hosts.

The functions are cartoagent-lite's (`lite/cartoagent_lite/hosts.py`, moved there 2026-12-02; ADR 0022), which has
the definitions; here each one is called with lite's error turned into a UserFixableError (exit 4). The command
(`cartoagent hosts`, cartoagent/commands/hosts.py) loads the tables: the hexagon table of molecules.load_hexes (x y
topK topP 0..K-1, one posterior column per Factor) and the Catalog's per-Sample pixel pseudobulk.

Hexagons hold neighbouring cells, so a host is co-location within a hexagon, not the same cell.

Sources: carto-ops-custom scripts/ms_hosts.py (whole-signal hosts), ms_hex_compartments.py (compartment means),
ms_gene_hosts.py (gene hosts); see PROVENANCE.tsv.
"""

import functools

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_h = _lite.load("hosts", needs=("factor_columns", "posterior_matrix", "lead_excluding", "parse_groups",
                                "signal_hosts", "compartment_of", "compartments", "read_pseudobulk", "gene_hosts",
                                "HostsError"))
OTHER = _h.OTHER


def _own_errors(fn):
    @functools.wraps(fn)
    def call(*a, **kw):
        try:
            return fn(*a, **kw)
        except _h.HostsError as e:
            raise UserFixableError(str(e)) from None
    return call


factor_columns = _own_errors(_h.factor_columns)
posterior_matrix = _own_errors(_h.posterior_matrix)
lead_excluding = _h.lead_excluding
parse_groups = _own_errors(_h.parse_groups)
signal_hosts = _own_errors(_h.signal_hosts)
compartment_of = _h.compartment_of
compartments = _own_errors(_h.compartments)
read_pseudobulk = _h.read_pseudobulk
gene_hosts = _h.gene_hosts
