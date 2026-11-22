"""The interactive map of a notebook (ADR 0016): one view description, two drawings.

A view description says what to show (Dataset, Sample, frame in µm, orientation, layers). The static image is made
from it by the `cartoagent draw` commands and stays the record; the map shows the same description live in
JupyterLab and is never the record.

Public functions:

    describe(dataset, *, sample=None, bbox=None, roi=(), pad=0.0, scale=None, orient="raw", rotate_deg=None,
             layers=("dapi",), outlines=(), scalebar=None) -> ViewDescription
    load(path) -> ViewDescription                    a saved <name>.view.json
    ViewDescription.save(path), .draw_commands(out), .from_draw_argv(argv), .to_dict()
    ViewDescription.map_only_notes() -> [str]        one plain line for each field that is set and that only the
                                                     map uses (a layer switched off, an opacity, an outline
                                                     left out of the static image); `nb.draw` prints them

The map message (what Python hands to the widget; an example is tests/data/viewer/message.example.json):

    frame_lonlat   the four corners of the frame as [lon, lat], in the order (xmin, ymax), (xmax, ymax),
                   (xmax, ymin), (xmin, ymin)
    bearing, mirror, aspect, max_bounds, expansion, background, notes
    box            [width, height]: the pixel size of the static image; the map is drawn in a box of exactly
                   this size
    um_per_px      the static image's own Catalog µm per pixel; the first view uses it unchanged
    layers         one object per layer: id, kind, label, visible, opacity, source, role, paint, colors,
                   geojson, min_show_zoom, max_request_bytes

    `box` and `um_per_px` are the names cartoagent/viewer/js/src/index.js reads; without them the map is sized
    from `height` or the width of the cell and the scale is fitted to the frame.

    show_map(desc, *, height=None, runbook=None) -> Map | None
                                                     prints one fixed line (layers, frame in µm, orientation),
                                                     then shows the map and returns it, or prints the one line
                                                     saying why there is none and returns None. During a Clean
                                                     run only the fixed line is printed. The map makes no file
                                                     and no Record. `height`: screen pixels; None = the pixel
                                                     size of the static image
    availability(desc, *, runbook=None) -> (bool, str)
                                                     whether `show_map` would show a map, and the line when
                                                     not
    Map.print_view()                                 prints the current view as `--bbox ...` in µm
    Map.status                                       what the browser reported (loaded, errors, bytes read)

    The returned map is for interactive use only. `show_map` returns None during a Clean run, without the
    optional extra and outside a notebook, so a line such as `m.print_view()` or `m.status` stops a Clean run
    with an error. In a required notebook write `viewer.show_map(desc)` alone, without keeping its value (a
    cell that keeps it also counts as Free cell code); use `m = viewer.show_map(desc)` while exploring and take
    those lines out before the notebook is run clean.

    to_html(desc, path, *, image=None, title=None, runbook=None) -> Path
                                                     writes the map as ONE local HTML page that opens from disk
                                                     without JupyterLab (`viewer/export.py`): the map bundle,
                                                     the map message and, with `image`, the static PNG beside
                                                     the map are all inside the file; only tile requests to the
                                                     public bucket leave the page. A layer read from a local
                                                     file is refused with one line. Needs no optional extra.
                                                     The page is never uploaded by cartoagent

How it meets the notebook core is written in `cartoagent/notebook/__init__.py` (the five interface points).

Importing this package imports nothing else: not the rest of cartoagent, and not anywidget, which only
`viewer/widget.py` may import and which is installed with the optional extra `pip install 'cartoagent[map]'`.
Only `viewer/host.py` may import other parts of cartoagent, and the other files reach it only inside the
functions that need it.
"""

import os

from .description import ViewDescription, describe, load

__all__ = ["ViewDescription", "load", "describe", "show_map", "availability", "to_html"]

ENV_CLEAN_RUN = "CARTOAGENT_CLEAN_RUN"      # set by the notebook core during a Clean run (its ENV_CLEAN_RUN)
NO_EXTRA_LINE = ("no map: the optional extra is not installed (pip install 'cartoagent[map]'); the static image "
                 "is shown.")


def _num(v):
    return f"{float(v):g}"


def show_line(desc):
    """The fixed line `show_map` always prints first: layers, frame in µm and orientation, taken from the
    description alone (no path, no id, nothing read), so a Clean run stores the same text every time."""
    names = [e.get("name") or e.get("label") or e["kind"] for e in desc.layers]
    f = desc.frame
    if f["bbox"]:
        frame = "frame " + " ".join(_num(v) for v in f["bbox"]) + " µm"
    elif f["roi"]:
        frame = "frame: the ROI" + (f" with {_num(f['pad'])} µm around it" if f["pad"] else "")
    else:
        frame = "frame: the whole Sample"
    turn = desc.orient + (f", turned {_num(desc.rotate_deg)} degrees" if desc.rotate_deg else "")
    return f"map: {', '.join(names)}; {frame}; orientation {turn}"


def _as_description(desc):
    return desc if isinstance(desc, ViewDescription) else ViewDescription(desc)


def show_map(desc, *, height=None, runbook=None):
    """Show the live map of a view description below the cell, and return it (None when there is no map).

    Always prints one fixed line first. During a Clean run (no front end) that line is all: nothing is opened
    and nothing is read. Otherwise the map is shown, or one line says why there is none (the extra is not
    installed, the Dataset has no tiles, the offline switch is set, ...). The static image stays the record.

    The returned map (`print_view()`, `status`) is for interactive use only: the value is None in a Clean run,
    so a required notebook calls `viewer.show_map(desc)` without keeping its value."""
    desc = _as_description(desc)
    print(show_line(desc))
    if os.environ.get(ENV_CLEAN_RUN):
        return None
    try:
        from . import widget
    except ImportError:
        print(NO_EXTRA_LINE)
        return None
    return widget.show_map(desc, height=height, runbook=runbook)


def to_html(desc, path, *, image=None, title=None, runbook=None):
    """Write the live map of a view description as one HTML page that opens from disk, and return its path.
    `image` is the static PNG of the same description, put beside the map. A layer read from a local file, or
    a description with no map, is refused with one line (see `viewer/export.py`)."""
    from . import export
    return export.to_html(_as_description(desc), path, image=image, title=title, runbook=runbook)


def availability(desc, *, runbook=None):
    """(True, "") when `show_map` can show this view as a map, else (False, the one line saying why not). Opens the
    Dataset; shows nothing."""
    from . import resolve
    desc = _as_description(desc)
    try:
        from . import widget
    except ImportError:
        return False, NO_EXTRA_LINE
    r = resolve.resolve(desc, runbook=runbook)
    if not r.ok:
        return False, r.why
    return True, ""         # layers read from a local file are shown too, over the map's own channel
