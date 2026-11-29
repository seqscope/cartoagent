"""Multi-method marker dot plot with gene themes (`cartoagent plot dotplot`): metrics and drawing.

One block of rows per method (an annotation layer of one Sample in one scope: the whole Sample, an ROI, pooled
ROIs), genes in columns grouped into themes. For gene g and row label k of a method:

- size = share_within_method = c_gk / c_g, the share of the gene's molecules (within the method and scope) held by
  label k; c_g sums over ALL labels of the method, shown or not. Dot area ~ sqrt(share) by default.
- colour = log2_enrichment of g in k against the other labels of the same method: log2(fold change) of punkst
  de-chisq 1-vs-rest where punkst reports (g, k); otherwise the pseudobulk rate ratio with pseudocount 0.5, a
  descriptive ratio, not a test. Lumped rows ('All other ...', label groups) always take the ratio.
- nothing is scaled across methods: every block's numbers come from its own pseudobulk.

The code is `cartoagent_lite.dotplot`, in cartoagent-lite (the `lite/` folder of the checkout;
docs/adr/0022-cartoagent-lite-is-the-base.md): the readers, the numbers, the table checks, the table preparation
and the drawing (`plot_dotplot`, the only one) are lite's. This module gives them to cartoagent: every function is
lite's, lite's `DotplotError` comes out as this module's `DotplotError` (exit 4, same sentence), and lite's notes go
to the logger "cartoagent" (so they reach `--json` warnings). The command, its options, the Palette, label groups,
Figure specs, trim and the Record stay in `cartoagent/commands/_plot/dotplot.py`.
"""
import functools
import logging

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_ld = _lite.load("dotplot", needs=("plot_dotplot", "block_rows", "block_table", "join_blocks", "published_block",
                                   "pick_top", "DotplotError"))
log = logging.getLogger("cartoagent")


class DotplotError(UserFixableError, ValueError):
    """An input or table problem the user can fix (exit 4); the message is lite's sentence."""


def _plain(fn, warns=False):
    """fn with lite's DotplotError turned into this module's (same text); warns: lite's notes go to log.warning."""
    @functools.wraps(fn)
    def call(*a, **k):
        if warns:
            k.setdefault("warn", log.warning)
        try:
            return fn(*a, **k)
        except _ld.DotplotError as e:
            raise DotplotError(str(e)) from None
    call.__module__ = __name__
    return call


SHARED = ("read_pseudobulk", "counts_frame", "parse_genes", "read_genes_tsv", "method_metrics", "check_shares",
          "check_tidy", "parse_block", "parse_rows", "size_ref", "marker_names", "block_table", "reorder_tidy",
          "published_de", "pick_top", "wrap_heading", "fold_changes")
WARNS = ("read_markers", "theme_headers", "plot_dotplot", "block_rows", "join_blocks", "published_block")
SAME = ("TIDY_COLS", "DETAIL_COLS", "SHARE_REF", "VLIM", "CELL_MM", "S_MAX", "DOT_FILL", "PSEUDO", "OTHER_K",
        "OTHER_TOKEN", "EDGE", "CHIP_EDGE", "SEP", "BRACKET", "SIZE_TITLE", "CBAR_TITLE", "MINUS", "ROW_PAD_MM",
        "TITLE_ALIGNS", "SRC_PUNKST", "SRC_RATIO", "TEXT_COLS", "OTHER_MEASURES", "SHARE_TOL", "SUM_TOL",
        "HDR_MIN_FS", "HDR_GAP_MM", "HEADING_MODES", "HDR_LEVEL_GAP_MM", "HEADING_VALIGNS", "HEADING_WRAPS",
        "HDR_MAX_SHIFT", "_WALL", "_Measure", "_spread", "_cbar_labels", "breaks_as_text", "text_as_breaks",
        "theme_of", "layer_key", "others_name", "Published", "LITE_SIZE_TITLE", "LITE_CBAR_TITLE", "TOP_DEFAULT")
for _name in SHARED:
    globals()[_name] = _plain(getattr(_ld, _name))
for _name in WARNS:
    globals()[_name] = _plain(getattr(_ld, _name), warns=True)
for _name in SAME:
    globals()[_name] = getattr(_ld, _name)
del _name
