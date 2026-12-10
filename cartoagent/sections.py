"""Tissue sections: find the Tissue sections on a slide or chip and give them reviewable, stable ids.

The section-finding code is `cartoagent_lite.sections`, in cartoagent-lite (the `lite/` folder of the checkout;
docs/adr/0022-cartoagent-lite-is-the-base.md). This module gives it to cartoagent: every function is lite's, and
lite's errors come out as cartoagent's exit-4 errors (`SectionsError`, `MissingParam`, `NoFloor`, each also a
ValueError). Values come as function arguments or `DetectParams` fields (docs/adr/0006-parameter-files.md), never
from a lite profile: a missing one raises `MissingParam` naming the Parameter-file key `sections.<key>`.

cartoagent's own here: the three error classes, `review_figure` (lite's drawing, `draw_review`, in cartoagent's figure
style and saved with cartoagent's routine) and `write_detection` / `write_points`, which use that figure.
"""
import functools

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_ls = _lite.load("sections", needs=("MissingParam", "write_detection", "draw_review", "out_path"))
_lp = _lite.load("profiles")


class SectionsError(UserFixableError, ValueError):
    """An input or result problem the user can fix (exit 4)."""


class MissingParam(SectionsError):
    """A step needs a value that was not given. `module` / `key` name it as a Parameter-file entry (sections.<key>);
    `arg` is the argument or DetectParams field that carries it."""

    def __init__(self, key, arg=None, module=_ls.MOD):
        self.module, self.key, self.arg = module, key, arg or key
        super().__init__(f"missing value {module}.{key} ({self.arg}): no default, because a value tuned on one "
                         f"dataset is not a default for another; pass it explicitly")

    def __reduce__(self):
        return (MissingParam, (self.key, self.arg, self.module))


class NoFloor(SectionsError):
    """`floor_from_valley` found no count floor it could stand behind; the message gives the reason."""


def _plain(fn):
    """fn with lite's errors turned into this module's (same text; MissingParam keeps key, arg and module)."""
    @functools.wraps(fn)
    def call(*a, **k):
        try:
            return fn(*a, **k)
        except _ls.MissingParam as e:
            raise MissingParam(e.key, e.arg, e.module) from None
        except _lp.ProfileRequired as e:
            raise MissingParam(e.key, None, e.module) from None
        except _ls.NoFloor as e:
            raise NoFloor(str(e)) from None
        except _ls.SectionsError as e:
            raise SectionsError(str(e)) from None
    call.__module__ = __name__          # so a wrapped function pickles as cartoagent.sections.<name>
    return call


MOD = _ls.MOD
PARAM_DOCS = _ls.PARAM_DOCS
POINT_KEYS = _ls.POINT_KEYS
VALLEY_KEYS = _ls.VALLEY_KEYS
HEXAGON_KEYS = _ls.HEXAGON_KEYS
DetectParams = _ls.DetectParams
GEOM = _ls.GEOM
EXCLUDED = _ls.EXCLUDED
REVIEW_COLS = _ls.REVIEW_COLS

SHARED = ("merge_fields", "check_params", "count_valley", "count_valley_explain", "floor_from_valley", "tissue_mask",
          "label_components", "label_by_extent", "extract", "number", "relabel", "assign_points", "component_gaps",
          "gap_threshold", "merge_by_gap", "merge_components", "pairwise_agreement", "groups_to_map", "identify",
          "detect", "hexagon_sections", "_lattice_components", "split_touching", "review_flags", "lattice_cell_um2",
          "point_sections", "inner_point", "merge_geometries", "build_catalog", "read_rows", "write_rows",
          "read_groups", "read_points", "point_rows", "review_rows", "pin", "write_catalog")
for _name in SHARED:
    globals()[_name] = _plain(getattr(_ls, _name))
del _name


def review_figure(comp, sec, um_per_bin, out_png, title="", section_ids=None):
    """The review figure (lite's draw_review: each section filled in one colour, every pre-merge component outlined
    and numbered) in cartoagent's figure style. Writes a PNG; returns its path."""
    from . import plotting
    plotting.style()
    fig, ax = plotting.plt.subplots(figsize=(15, 15), dpi=110)
    _ls.draw_review(ax, comp, sec, um_per_bin, title, section_ids)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.tight_layout()
    out = str(out_png)
    prefix = out[:-4] if out.lower().endswith(".png") else out
    return plotting.save_figure(fig, prefix, dpi=110, formats=("png",))[0]


def write_detection(res, out, um_per_bin, title=""):
    """lite's write_detection under the prefix `out` (<out>.components.tsv, <out>.sections.tsv, <out>.sections.npz,
    <out>.review.png), with cartoagent's review_figure. Returns {name: path}."""
    return _plain(_ls.write_detection)(res, out, um_per_bin, title, figure=review_figure)


def write_points(xy_um, res, out, prefix="S", title=""):
    """lite's write_points under the prefix `out`, with cartoagent's review_figure. Returns {name: path} plus rows and
    review_rows."""
    return _plain(_ls.write_points)(xy_um, res, out, prefix=prefix, title=title, figure=review_figure)
