"""Several layers of a Dataset stacked in one picture (`cartoagent draw overlay`), kept once in cartoagent-lite.

`cartoagent_lite.overlay` (the `lite/` folder of the checkout; docs/adr/0022-cartoagent-lite-is-the-base.md) parses
the --layer texts, chooses the auto values, draws the stack and writes the five files (the stacked PNG, its sidecar,
the figure with legend and scale bar and no caption text, the legend table and the caption Markdown file). This
module gives it to cartoagent:

- `Source` reads through cartoagent: the Catalog through cartoagent's file cache (a local Catalog folder is read in
  place), punkst found by cartoagent's rule (`tools.binary`, never downloaded), every punkst run through `tools.run`
  (so `--dry-run` lists it and the Record's `external_commands` holds it), the molecule table of a box kept in
  cartoagent's extract cache.
- The hexagon files and image tiles of a remote Catalog are read with lite's reader at the https address cartoagent
  gives them (`dataset.to_https`, as `molecules.read_hexagons` does); the hexagon file is `hex`, else
  `hex_coarse` (lite's `datasets.hexagon_file`).
- `--from`: lite reads the Bookmark file or settings file (`read_bookmark`) with the Catalog opened here, and
  `apply_view`, `view_scale` and `as_view` place its layers, area and y direction, as lite's script does.
- lite's errors come out as cartoagent's: a read that failed is ToolFailure (exit 5), anything else UserFixableError
  (exit 4), with lite's sentence.

The Record is written by `commands/_draw/overlay.py`, not here.
"""
import functools
import logging
from pathlib import Path

from cartoagent import bookmark_file as cbf, dataset as D, lite as _lite, molecules as M, tools
from cartoagent.errors import ToolFailure, UserFixableError

_ov = _lite.load("overlay", needs=("parse_layer", "Source", "draw", "write", "plan", "OverlayError", "read_bookmark",
                                   "bookmark_dataset", "apply_view", "view_scale", "as_view", "window_of"))
_lm = _lite.load("maps", needs=("MapsError", "nice_scalebar", "MAX_PIXELS"))
_lr = _lite.load("regions", needs=("RegionsError", "rings_of", "molecules_prefix"))
_lp = _lite.load("punkst_run", needs=("PunkstError", "export_pmtiles_args", "too_old_sentence",
                                      "old_labels_sentence"))
_lt = _lite.load("pmtiles_read", needs=("TilesError", "open_archive"))
_bf = _lite.load("bookmark_file", needs=("load_catalog", "parse_address", "folder_fetcher", "BookmarkFileError",
                                         "FetchError"))
log = logging.getLogger("cartoagent")

PUNKST_NEEDS = ("export-pmtiles", "draw-pixel-factors", "draw-pixel-features")
MAX_PIXELS = _lm.MAX_PIXELS
LOCAL_BUCKET = "local-catalog"      # the made-up s3 address lite is given for a Catalog folder on this machine
READ_FAILED = ("could not be read", "is cut short")


def _plain(fn):
    """fn with lite's errors turned into cartoagent's (same sentence)."""
    @functools.wraps(fn)
    def call(*a, **k):
        try:
            return fn(*a, **k)
        except _bf.FetchError as e:
            raise ToolFailure(str(e)) from None
        except _lt.TilesError as e:
            raise (ToolFailure if any(w in str(e) for w in READ_FAILED) else UserFixableError)(str(e)) from None
        except (_ov.OverlayError, _lm.MapsError, _lr.RegionsError, _lp.PunkstError, _bf.BookmarkFileError) as e:
            raise UserFixableError(str(e)) from None
    return call


parse_layer = _plain(_ov.parse_layer)
draw = _plain(_ov.draw)
write = _plain(_ov.write)
plan = _plain(_ov.plan)
nice_scalebar = _lm.nice_scalebar
read_bookmark = _plain(_ov.read_bookmark)
bookmark_dataset = _plain(_ov.bookmark_dataset)
apply_view = _plain(_ov.apply_view)
view_scale = _ov.view_scale
as_view = _ov.as_view
window_of = _plain(_ov.window_of)


def regions_of(rois):
    """lite's regions [(title, colour, [ring, ...])] from cartoagent ROIs (shapely geometry; exterior rings)."""
    return [(r.name, r.color, _lr.rings_of(r)) for r in rois]


@_plain
def lite_catalog(ds):
    """(lite Catalog of the Dataset's Sample, its local folder or None). A remote Catalog is read through cartoagent's
    file cache; a local one from its folder, under a made-up s3:// address (lite needs one; nothing is read there)."""
    url = ds.sample_catalog_url()
    if D.is_remote(url):
        return _bf.load_catalog(_bf.parse_address(D.to_s3(url)), cbf.fetcher()), None
    p = Path(url)
    folder, yaml = (p, "catalog.yaml") if p.is_dir() else (p.parent, p.name)
    addr = _bf.parse_address(f"s3://{LOCAL_BUCKET}/{M.safe_name(ds.sample or folder.name)}/{yaml}")
    return _bf.load_catalog(addr, _bf.folder_fetcher(folder, addr.https_folder)), folder


def work_dir(ds):
    """Where the molecule table of a box, the colour tables and the layer pictures are kept: the Dataset's extract
    cache (`<cache>/extracts/<dataset key>/<sample>/overlay`)."""
    return M.cache_root() / M.dataset_key(ds) / M.safe_name(ds.sample) / "overlay"


class Source(_ov.Source):
    """lite's Source, reading through cartoagent (module docstring)."""

    def __init__(self, ds, work=None):
        catalog, folder = lite_catalog(ds)
        super().__init__(catalog, work or work_dir(ds), punkst=None,
                         catalog_dir=str(folder) if folder is not None else None, say=lambda m: log.info("%s", m))
        self.ds = ds
        self.molecules_read = False

    def binary(self):
        if self._binary is None:
            path = tools.binary("punkst")              # CARTOAGENT_PUNKST, extern/punkst/bin, PATH; never a download
            lacks = tools.punkst_lacks(path, PUNKST_NEEDS)
            if lacks:
                raise UserFixableError(_lp.too_old_sentence(path, lacks[0]))
            if tools.punkst_old(path):
                raise UserFixableError(_lp.old_labels_sentence(path))
            self._binary = path
        return self._binary

    def run(self, args):
        self.binary()
        tools.run(["punkst", *args])

    def archive(self, value):
        """A PMTiles file the Catalog names: from the Catalog folder on this machine, else at cartoagent's https
        address of it."""
        if self.catalog_dir:
            return super().archive(value)
        return _lt.open_archive(D.to_https(D.to_s3(self.catalog.link(value))))

    def molecules(self, frame):
        """`punkst export-pmtiles` of the frame's box of genes_all.pmtiles, kept in the extract cache."""
        ref = self.ds.genes_pmtiles()
        if ref is None:
            raise UserFixableError(f"{self.ds.name}/{self.ds.sample}: the Catalog references no genes_all.pmtiles, "
                                   "so factors and genes cannot be drawn")
        self.molecules_read = True
        exp = _lr.molecules_prefix(self.work, self.catalog.address.catalog_id, frame.bounds)
        done = Path(f"{exp}.done")
        if Path(f"{exp}.tsv").exists() and Path(f"{exp}.index").exists() and done.exists():
            log.info("molecules: %s.tsv (cached)", exp)
            return exp
        self.binary()
        D.require_online(ref)
        exp.parent.mkdir(parents=True, exist_ok=True)
        done.unlink(missing_ok=True)
        tools.run(["punkst", *_lp.export_pmtiles_args(M.punkst_src(ref), exp, box=frame.bounds)])
        done.write_text("complete\n")
        return exp


source = _plain(Source)
