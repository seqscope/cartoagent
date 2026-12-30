"""Co-localization of labels within a radius, per region, with a spatial null (`cartoagent coloc`; the command
was called `coexp` before, and that name still works).

The code is cartoagent-lite's (`lite/cartoagent_lite/coloc.py`, moved there 2026-12-02; ADR 0022): the tokens, the
windows, the counts, the nulls, the pooling, the interval, the directed table and the calls are defined in that
file's text, and every name of it is a name of this module. The command layer (commands/coloc.py) reads the
molecules and the regions and calls `tokens_from_molecules`, `region_tables`, `make_calls`; `plot coloc` reads
`grid_table`; `plot neighbours` reads `panel_table` and `region_shares`. Tables of several Samples go through
`regions_apart` first (a region name such as 'all' becomes SAMPLE/REGION). The region polygon of a window is cut
with shapely here (commands/coloc.py); lite cuts it without shapely (`clip_area`), to the same area.
"""

from cartoagent import lite as _lite

_c = _lite.load("coloc", needs=("tokens_from_molecules", "region_tables", "run_region", "make_calls", "grid_table",
                                "read_pairs", "panel_table", "region_shares", "window_stats", "replication",
                                "ColocInputError", "clip_area", "regions_apart", "shared_regions", "sample_ids",
                                "one_layer"))
globals().update({_k: _v for _k, _v in vars(_c).items() if not _k.startswith("__")})
