"""The narrow connection: the only file of the viewer that imports the rest of cartoagent.

Everything the viewer takes from cartoagent goes through the functions here, so moving the viewer out later means
rewriting this file only. Heavy modules (the command parser, the draw commands) are imported inside the functions,
so importing the viewer stays light.

Three parts: the real command parser, orientation and frames, and the opened Dataset (its files, its Access
mode, its colours and its ROI files) for the map message.
"""

import contextlib
import io

from cartoagent.errors import UserFixableError

__all__ = ["UserFixableError", "draw_parser", "draw_subparser", "parse_draw", "option_defaults", "extra_args",
           "named_options", "general_options", "orient", "placement", "frames_for",
           "open_dataset", "is_remote", "to_https", "offline", "offline_refusal", "map_availability", "raster_names",
           "raster_listed", "raster_ref",
           "cells_ref", "background_hex", "color_hex", "load_rois", "dataset_bbox", "expansion"]

DRAW_KINDS = ("raster", "cells")        # the draw commands a view description can stand for in step A
_PARSER = {}


# ---------------------------------------------------------------- the real command parser

def draw_parser():
    """The real `cartoagent` parser (built once), so option names in a view description cannot drift."""
    if "parser" not in _PARSER:
        from cartoagent import cli
        _PARSER["parser"] = cli.build_parser()
    return _PARSER["parser"]


def _choices(parser):
    for a in parser._actions:                    # argparse keeps subcommands on its subparsers action
        if getattr(a, "choices", None) and isinstance(a.choices, dict):
            return a.choices
    return {}


def draw_subparser(kind):
    """The parser of `cartoagent draw <kind>`."""
    try:
        return _choices(_choices(draw_parser())["draw"])[kind]
    except KeyError:
        raise UserFixableError(f"cartoagent has no command 'draw {kind}'") from None


def parse_draw(argv):
    """Parse an argument list `["draw", "<kind>", ...]` with the real parser. Returns the parsed arguments;
    raises UserFixableError with the parser's own message when the list is not accepted."""
    argv = [str(a) for a in argv]
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return draw_parser().parse_args(argv)
    except SystemExit:
        lines = [ln for ln in err.getvalue().strip().splitlines() if ln.strip()]
        why = lines[-1].strip() if lines else "not accepted"
        raise UserFixableError(f"not a valid cartoagent draw command: {why}") from None


def option_defaults(kind):
    """{argument name: default} of every option of `cartoagent draw <kind>`."""
    return {a.dest: a.default for a in draw_subparser(kind)._actions if a.option_strings and a.dest != "help"}


def extra_args(kind, args, skip):
    """The options of a parsed `draw <kind>` command that are not in `skip` and differ from their default, written
    back as an argument list (the pass-through list `draw_extra` of a view description)."""
    out = []
    for a in draw_subparser(kind)._actions:
        if not a.option_strings or a.dest == "help" or a.dest in skip:
            continue
        v = getattr(args, a.dest, a.default)
        if v == a.default:
            continue
        opt = max(a.option_strings, key=len)
        if isinstance(v, bool):
            out.append(opt)
        elif isinstance(v, (list, tuple)) and a.nargs in ("+", "*"):
            out += [opt] + [_text(x) for x in v]
        elif isinstance(v, (list, tuple)):                 # a repeatable option
            for x in v:
                out += [opt, _text(x)]
        elif a.nargs == "?" and v == a.const:
            out.append(opt)
        else:
            out += [opt, _text(v)]
    return out


def named_options(kind, argv):
    """[(argument name, option as written)] for every option of `cartoagent draw <kind>` that a list of
    arguments names, in order. Short forms (`-o`), shortened names (`--ou`) and `--name=value` are recognised as
    the parser recognises them; values and unknown words are skipped."""
    actions = [a for a in draw_subparser(kind)._actions if a.option_strings]
    out = []
    for tok in argv:
        if not tok.startswith("-") or tok in ("-", "--"):
            continue
        name = tok.split("=", 1)[0]
        hit = [a for a in actions if name in a.option_strings]
        if not hit and name.startswith("--"):
            hit = [a for a in actions if any(o.startswith(name) for o in a.option_strings)]
        if not hit and not name.startswith("--"):               # -oVALUE
            hit = [a for a in actions if name[:2] in a.option_strings]
        if len(hit) == 1:
            out.append((hit[0].dest, name))
    return out


def general_options():
    """{option: number of values it takes} of the options that come before the command name (`--json`, `-v`,
    `--dry-run`, `--threads N`)."""
    return {o: (0 if a.nargs == 0 else 1) for a in draw_parser()._actions
            for o in a.option_strings if a.dest != "help" and not isinstance(getattr(a, "choices", None), dict)}


def _text(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


# ---------------------------------------------------------------- orientation and frames

def orient(spec="raw", rotate_deg=None):
    """The `cartoagent.orient.Orient` of `--orient SPEC --rotate-deg A` (raises UserFixableError on a bad value).
    `.flip` and `.angle` are what `coords.camera_rule` takes."""
    from cartoagent.orient import Orient
    return Orient.parse(spec, rotate_deg)


def placement(frame, spec="raw", rotate_deg=None):
    """The `Placement` of a draw `Frame` in an orientation; `.size` is the pixel size of the static image."""
    return orient(spec, rotate_deg).place(frame.xmin, frame.ymin, frame.scale, frame.width, frame.height)


def frames_for(ds, roi=(), bbox=None, pad=0.0, scale=None):
    """The frames the draw commands use for these arguments: [(tag, Frame, [Roi])], see
    `cartoagent.commands.draw.frames_for`. `roi` are GeoJSON paths, `bbox` is [xmin, ymin, xmax, ymax] in µm."""
    from cartoagent.commands import draw
    return draw.frames_for(ds, list(roi or []), list(bbox) if bbox is not None else None, float(pad or 0.0), scale)


# ---------------------------------------------------------------- the opened Dataset

NO_TILES_LINE = ("no map: this Dataset was opened as FICTURE2 output only (local-fic), which has no tiles; the "
                 "static image is shown.")


def open_dataset(spec, sample=None, runbook=None):
    """Open the Dataset of a view description, as the commands do (`runbook` None = the active Runbook of the
    environment, so a Runbook Alias resolves)."""
    from cartoagent import dataset
    return dataset.open_dataset(spec, sample=sample, runbook=runbook)


def is_remote(ref):
    from cartoagent import dataset
    return dataset.is_remote(ref)


def to_https(ref):
    """s3://bucket/key -> the https address the browser reads (regional host when CARTOAGENT_S3_REGION is set)."""
    from cartoagent import dataset
    return dataset.to_https(ref)


def offline():
    from cartoagent import dataset
    return dataset.offline()


def map_availability(ds):
    """(True, "") when the Dataset has tiles a map can show, else (False, the one line saying why not). Uses
    what `cartoagent info` prints: the Access mode."""
    if (getattr(ds, "access", None) or {}).get("mode") == "local-fic":
        return False, NO_TILES_LINE
    return True, ""


def _local_only(ds):
    try:
        return set(ds.capabilities().get("local_only_layers") or [])
    except Exception:       # noqa: BLE001 - a Dataset that cannot say is treated as having none
        return set()


def raster_names(ds):
    """The raster names of the Dataset that have tiles (basemaps and model rasters)."""
    gone = _local_only(ds)
    return [n for n in ds.raster_names() if n not in gone]


def raster_ref(ds, name):
    """The PMTiles file of a raster of the Dataset: a local Path, a URL, or None when the Dataset has no such
    raster with tiles (a name that exists only as local FICTURE2 output counts as none)."""
    from cartoagent import dataset
    if dataset.canonical_model_id(str(name)) in _local_only(ds):
        return None
    return ds.raster_pmtiles(name)


def cells_ref(ds, cell_model=None):
    """(the PMTiles file of the cell outlines, the cell model's id, "") or (None, id or None, why not in a few
    words). `cell_model` None = the Dataset's only cell model."""
    from cartoagent.errors import AmbiguousError
    try:
        mid = ds.cell_entry(cell_model)["id"]
    except AmbiguousError as e:
        return None, None, (f"this Sample has several cell models ({', '.join(e.choices or [])}); name one in the "
                            f"layer (\"cells:<cell model>\")")
    except UserFixableError:
        return None, None, (f"no cell model '{cell_model}' in this Catalog" if cell_model
                            else "no cell model in this Catalog") + _models_hint(ds)
    if mid in _local_only(ds):
        return None, mid, f"cell model '{mid}' exists only as local FICTURE2 output, which has no tiles"
    ref = ds.boundaries_pmtiles(mid)
    if ref is None:
        if _listed(ds.cell_entry(mid), "boundaries"):
            return None, mid, f"the Catalog lists the cell outlines of cell model '{mid}' but their file is missing"
        return None, mid, f"no cell outlines for cell model '{mid}' in this Catalog"
    return ref, mid, ""


def _listed(entry, key):
    """True when the Catalog entry of a model names a PMTiles file under `key` (the file itself may be gone)."""
    pm = ((entry or {}).get("cat") or {}).get("pmtiles")
    return isinstance(pm, dict) and bool(pm.get(key))


def raster_listed(ds, name):
    """True when the Catalog lists a raster with tiles under this name (its file may still be missing)."""
    from cartoagent import dataset
    key = str(name)
    return bool({key, key.replace("-", "_"), key.replace("_", "-"), dataset.canonical_model_id(key)}
                & set(raster_names(ds)))


def offline_refusal(err):
    """True when an error is cartoagent's own refusal to use the network while CARTOAGENT_OFFLINE is set (its
    message names the variable), not a mistake that would fail online too."""
    return offline() and "CARTOAGENT_OFFLINE" in str(err)


def _models_hint(ds):
    models = list(getattr(ds, "cell_models", None) or [])
    return f" (cell models: {', '.join(models)})" if models else ""


def color_hex(value):
    """A colour as the draw commands accept it ('white', '#fff', '255,255,255') -> '#rrggbb'."""
    from cartoagent import raster
    return "#%02x%02x%02x" % tuple(raster.parse_color(value))


def background_hex(ds, name, given=None):
    """The background colour behind a raster, as `draw raster` chooses it: `given` (the layer's own) when set,
    else white for brightfield (H&E) and black otherwise."""
    from cartoagent import raster
    if given:
        return color_hex(given)
    return "#%02x%02x%02x" % tuple(raster.default_background(name, raster.raster_kind(ds, name)))


def load_rois(path):
    """The shapes of a GeoJSON of ROIs, Tissue sections or domains, in µm: a list of `cartoagent.roi.Roi`
    (`.name`, `.geom`, `.color`)."""
    from cartoagent import roi
    return roi.load_rois(path)


def dataset_bbox(ds):
    """(xmin, ymin, xmax, ymax) of the Sample in µm."""
    return tuple(float(v) for v in ds.bbox())


def expansion(ds):
    """The Expansion factor of the Dataset (1.0 unless it is an expansion assay)."""
    return float(ds.expansion or 1.0)
