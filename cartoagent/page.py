"""`--page {light,dark}`: the page a figure is saved on, white (the default) or black.

One place for the option, used by every command that has `--trim` (`trim.add_options` adds both: every
`cartoagent plot ...`, `cartoagent sankey`). Like any option of a figure command it can be set from a figure spec
(`page: dark`, or `--set page=dark`), and `cartoagent spec keys "plot panel"` lists it.

What a dark page is: the figure is drawn as for a white page; at save time its neutral colours (white, black and
greys) get the opposite lightness, so letters, titles, axes, ticks, frames, legend text and outlines read on black,
and the file's page is black. Images (maps, DAPI), the faces of scatter dots, meshes, colour bars, bars and colour
chips, every saturated colour, and what is drawn on top of a map (a legend inside it, a scale bar, outlines) keep
their colours. The work is done by cartoagent-lite's figstyle (`set_page`, `paged`), so its own `save_figure`
honours the page too; `plotting.save_figure`, `figures.save_exact` and the measuring of `--trim`
(`trim.ink_boxes_px`, which then looks for what differs from the black page) consult it.

Wiring: `figspec.run` runs every command inside `paging(from_args(args))`, after a spec has set its values, so
a command needs no code of its own beyond having the option. The Record of a figure saved on a dark page holds
`params.page: dark` (`figspec.for_record`); on a light page the Record is as before.
"""

from contextlib import contextmanager

PAGES = ("light", "dark")
DEFAULT = "light"


def add_options(p):
    """Add --page to a parser (or an argument group)."""
    p.add_argument("--page", choices=PAGES, default=DEFAULT,
                   help="the page the figure is saved on: light (white, default) or dark (black). On a dark page "
                        "the neutral colours of text, axes, ticks, frames and outlines get the opposite lightness "
                        "(black text turns white, #555 turns #aaa); images (maps, DAPI), dots, colour scales, "
                        "bars, colour chips, saturated colours and whatever is drawn on a map keep their "
                        "colours. --trim then cuts to what differs from the black page")


def from_args(args):
    """The page of a command line: 'light' or 'dark' ('light' for a command without the option)."""
    return getattr(args, "page", None) or DEFAULT


def _figstyle():
    from cartoagent import lite
    return lite.load("figstyle", needs=("set_page", "paged"))


@contextmanager
def paging(name):
    """While open, every figure saved (cartoagent's savers and cartoagent-lite's figstyle.save_figure) and every
    figure measured for --trim is on the page `name`. A light page with figstyle not yet loaded imports nothing."""
    import sys
    name = name or DEFAULT
    if name == DEFAULT and "cartoagent_lite.figstyle" not in sys.modules:
        yield name
        return
    fs = _figstyle()
    before = fs.set_page(name)
    try:
        yield name
    finally:
        fs.set_page(before)


def active():
    """The page of the running command ('light' when cartoagent-lite's figstyle is not loaded)."""
    import sys
    fs = sys.modules.get("cartoagent_lite.figstyle")
    return fs.page() if fs is not None and hasattr(fs, "page") else DEFAULT


def paged(fig):
    """`with page.paged(fig) as bg:` - cartoagent-lite's figstyle.paged: bg is the savefig facecolor."""
    return _figstyle().paged(fig)
