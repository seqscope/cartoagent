"""Annotation layers: per-molecule categorical labels with top-k (K, P) pairs.

    lay = resolve(ds, "t12-f48")            # pixel-level decode of a model (genes PMTiles columns)
    lay = resolve(ds, "xeniumranger")       # cell-cluster profiles decoded per pixel (decode)
    lay = resolve(ds, "xeniumranger-cell")  # the segmented cell's own cluster
    lays = resolve_many(ds, "t12-f48,xeniumranger-cell")

A segmentation-based factorization (cell model, e.g. Leiden clusters of segmented cells) gives two
layers: '<cell>-cell' (each molecule gets its cell's cluster, from the cells PMTiles) and '<cell>' (the
cluster pseudobulk profiles, ds.model_matrix(<cell>), decoded per pixel by FICTURE2). Cells projected onto
an LDA fit (`<cell>.lda.*`) are not a layer.

A square-bin model (family 'square', e.g. SpaceRanger sq016/sq008 clusters of 16/8 µm squares) has only
'<id>-cell': each molecule takes the cluster of the square holding it. So does a cell model on a platform
whose molecules carry no cell ids (Visium HD): '<cell>-cell' is then attached by point in polygon on the
boundaries PMTiles; molecules outside every cell are missing.

Every layer becomes `<id>_K1 <id>_P1 [.. <id>_K3 <id>_P3]` columns of the molecule table
(cartoagent.molecules). Hard-label layers (`-cell`) have only K1/P1. Missing = K -1, P 0.
"""

import difflib
import functools
import logging

from cartoagent import lite as _lite
from cartoagent.dataset import canonical_layer_id, canonical_model_id
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

_rcache = _lite.load("roi_cache", needs=("catalog_fields",))

KINDS = ("decode", "cell")


def decode_id(ds, model):
    """Column prefix of a model's decode in genes PMTiles (`t12-f48-pixel`, `xeniumranger`), or None."""
    return ds.entry(canonical_model_id(model))["decode_id"]


def molecule_fields(layers):
    """{feature_field, count_field}: the names of the gene and count fields of the genes PMTiles as the Catalog
    entries of these decode layers give them (pmtiles_feature_field, pmtiles_count_field); None for a name the
    Catalog lacks, which punkst then finds itself (gene or feature; count or ct). UserFixableError when the entries
    name different fields: one punkst call reads every input with the same names."""
    found = [_rcache.catalog_fields(getattr(ly, "config", None) or {}) for ly in layers]
    if any(f != found[0] for f in found[1:]):
        raise UserFixableError("the Catalog entries of the selected models or Samples name different fields of the "
                               "genes PMTiles (pmtiles_feature_field, pmtiles_count_field), so they cannot be read "
                               "together")
    return found[0]


def k_cols(lid, k=3):
    """['<lid>_K1', '<lid>_P1', ..] for the top-k slots."""
    return [f"{lid}_{a}{i}" for i in range(1, k + 1) for a in "KP"]


class Layer:
    """A resolved layer. kind: 'decode' (pixel decode of a factor or cell model) or 'cell' (the cell's or
    square's own label)."""

    def __init__(self, ds, lid, kind, model=None, decode=None, config=None):
        self.ds, self.id, self.kind = ds, lid, kind
        self.model = model            # model id ('t12-f48', 'xeniumranger')
        self.decode_id = decode       # genes PMTiles column prefix (decode layers)
        self.config = config or {}    # the model's Catalog entry (decode layers; {} without one)

    def __repr__(self):
        return f"Layer({self.id!r}, kind={self.kind!r}, model={self.model!r}, n_labels={self.n_labels})"

    @property
    def hard(self):
        """True when the layer has one label per molecule (only K1/P1 columns)."""
        return self.kind != "decode"

    @property
    def top_k(self):
        return 1 if self.hard else 3

    @property
    def columns(self):
        return k_cols(self.id, self.top_k)

    @functools.cached_property
    def n_labels(self):
        return self.ds.n_factors(self.id)

    @functools.cached_property
    def names(self):
        """{K: display name} from Dataset.factor_names: --names > the Runbook's approved Names table (draft rows
        with --draft-names) > Catalog manual alias > alias_ai > str(K)."""
        return self.ds.factor_names(self.id)

    @functools.cached_property
    def name_sources(self):
        """{K: (name, source, status)} (Dataset.name_sources)."""
        return self.ds.name_sources(self.id)

    @functools.cached_property
    def colors(self):
        """DataFrame K name hex r g b (0-255)."""
        return self.ds.colors(self.id)

    def pixel_decode(self):
        """Local punkst binary decode prefix for decode layers, or None (Catalogs publish none)."""
        return self.ds.pixel_decode(self.model) if self.kind == "decode" else None

    def describe(self):
        d = {"id": self.id, "kind": self.kind, "model": self.model, "decode_id": self.decode_id,
             "top_k": self.top_k, "n_labels": self.n_labels}
        if self.kind == "cell":
            fam = self.ds.family(self.model)
            if fam == "square":
                d["attach"] = "point in square (boundaries PMTiles)"
                d["labels"] = str(self.ds.boundaries_pmtiles(self.model))
            else:
                d["attach"] = "cell_id join (point in polygon when the molecules carry no cell ids)"
                d["labels"] = str(self.ds.cells_pmtiles(self.model) or self.ds.boundaries_pmtiles(self.model))
            d["family"] = fam
        else:
            d["attach"] = f"genes PMTiles columns {self.decode_id}_K*/P*"
        return d


def resolve(ds, layer_id):
    """Layer for an id (any model spelling; '<cell>-cell')."""
    raw = str(layer_id).strip()
    lid = canonical_layer_id(raw)
    avail = ds.layer_ids()
    dashed = lid.replace(".", "-")
    if dashed.endswith("-lda") and lid not in avail:
        base = dashed[:-len("-lda")]
        what = {base + "-cell": "each molecule gets its cell's cluster",
                base: "the cluster pseudobulk profiles decoded per pixel"}
        alt = [f"'{a}' ({w})" for a, w in what.items() if a in avail]
        if alt:
            raise UserFixableError(
                f"'{raw}' is not a layer: cells projected onto an LDA fit are not compared here. The "
                f"segmentation-based factorization of {base} is {' and '.join(alt)}")
    if lid.endswith("-cell"):
        mid = lid[:-len("-cell")]
        if lid not in avail:
            _unknown(ds, raw, avail)
        return Layer(ds, lid, "cell", model=mid)
    try:
        e = ds.entry(lid)
    except UserFixableError:
        _unknown(ds, raw, avail)
    if not e["decode_id"]:
        hint = f"; use '{lid}-cell' for its cell labels" if e["kind"] in ("cell", "square") else ""
        raise UserFixableError(f"model '{lid}' has no per-molecule decode in {ds.name}/{ds.sample}{hint}")
    return Layer(ds, lid, "decode", model=lid, decode=e["decode_id"], config=e.get("cat"))


def _unknown(ds, raw, avail):
    close = difflib.get_close_matches(str(raw), avail, n=3, cutoff=0.4)
    raise UserFixableError(f"unknown layer '{raw}' in {ds.name}/{ds.sample}"
                           + (f" (did you mean {', '.join(close)}?)" if close else "")
                           + f"; available: {', '.join(avail)}")


def parse_layer_list(spec, ds=None):
    """'a,b' / ['a', 'b,c'] / None -> list of ids (None -> [ds.model])."""
    if spec is None or spec == "" or spec == []:
        if ds is None:
            raise UserFixableError("no layers given and the dataset has no default model; pass --layers")
        if ds.model is None:   # several models (Catalogs have no default): ask, like Dataset.entry(None)
            choices = ds.layer_ids()
            raise AmbiguousError(f"{ds.name}: no layers given and several models; pass --layers "
                                 f"({', '.join(choices)})", choices=choices)
        return [ds.model]
    items = [spec] if isinstance(spec, str) else list(spec)
    out = []
    for it in items:
        if hasattr(it, "id") and hasattr(it, "kind"):
            out.append(it)
            continue
        out += [s.strip() for s in str(it).split(",") if s.strip()]
    return out


def resolve_many(ds, spec=None):
    """List of Layers from a comma list (default: the dataset model); duplicates removed."""
    out, seen = [], set()
    for it in parse_layer_list(spec, ds):
        lay = it if isinstance(it, Layer) else resolve(ds, it)
        if lay.id not in seen:
            seen.add(lay.id)
            out.append(lay)
    return out
