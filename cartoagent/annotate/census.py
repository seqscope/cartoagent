"""Build a single-cell reference from the CELLxGENE Census: per-cell-type pseudobulk over a gene list.

Ported from carto-ops-custom scripts/ms_sc_reference.py (written for multi-sample factor vetting, first used on a
brain Xenium dataset). For the Census datasets whose collection name starts with --collection (and, optionally,
whose title starts with --title), it reads random contiguous blocks of primary nuclei (fixed seed; contiguous
because scattered nuclei are about 100x slower to read), sums their raw counts per cell type over the genes, and
writes

    <out>.tsv    gene x cell type, counts per 10k over the genes read (the table `annotate reference` reads)
    <out>.json   the sidecar refproj reads: {census, organism, collection, title, datasets,
                 types: {type: {nuclei, donors, available}}, blocks, block, seed, split, ...}

so `annotate reference --reference <out>.tsv` and `annotate evidence --reference <out>.tsv` use it unchanged
(--min-nuclei there reads the nuclei per type from the sidecar).

The Census SOMA store is read anonymously from its public S3 bucket (no credentials; docs/adr/0008) through the
optional dependency `cellxgene-census` (which brings `tiledbsoma`): `pip install '.[census]'`. It is not in the
Docker image. Nothing is uploaded.

Changes from the source:
- the genes come from a Dataset of the Catalog (the model's genes with --layer, else the Sample's genes) or a local
  file, not from a carto-ops registry; Census names are matched exactly, then case-insensitively (the reference
  then carries the panel's spelling);
- the Census release has no default: carto-ops used 2025-11-10, which is named in the help;
- --min-nuclei (the source's --min-cells, 200) has no default: every type is kept, and the sidecar records the
  nuclei per type so `annotate reference --min-nuclei` can leave sparse types out later;
- blocks do not overlap: the source drew block starts at random and two blocks could share nuclei (counted twice);
  here whole blocks of the storage order are drawn without replacement, and when --blocks covers every block all
  primary nuclei are read;
- --cell-type-col picks the obs column that names the types (default cell_type, as in the source);
- the S3 CA bundle comes from SSL_CERT_FILE when set (the source hard-coded a path of its machine);
- a type with no counts on the genes is left out with a warning (CP10k is undefined).
"""

import datetime as _dt
import json
import logging
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

BUCKET = "s3://cellxgene-census-public-us-west-2/cell-census"
REGION = "us-west-2"
ORGANISMS = {"homo_sapiens": "homo_sapiens", "human": "homo_sapiens", "mus_musculus": "mus_musculus",
             "mouse": "mus_musculus"}
SOURCE_RELEASE = "2025-11-10"       # the release carto-ops used (named in the help, never a default)
BLOCKS = 30                         # INHERITED: ms_sc_reference.py --blocks (sampling size, not a gate)
BLOCK = 20000                       # INHERITED: ms_sc_reference.py --block (nuclei per contiguous block)
SPLIT = " | "                       # refproj.SPLIT: '<type> | normal' / '<type> | disease'
INSTALL_HINT = ("the Census builder needs the optional dependency cellxgene-census (with tiledbsoma): "
                "pip install '.[census]' (or pip install cellxgene-census) in the cartoagent environment; it is not "
                "in the Docker image")


# ---------------------------------------------------------------- opening the store

def check_release(release):
    rel = str(release or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rel):
        raise UserFixableError(f"--census {release!r}: give a Census release date such as {SOURCE_RELEASE} (the S3 "
                               f"folder name under {BUCKET}/)")
    return rel


def organism(value):
    o = ORGANISMS.get(str(value or "").strip().lower())
    if o is None:
        raise UserFixableError(f"--organism must be homo_sapiens (human) or mus_musculus (mouse), got {value!r}")
    return o


def store_uri(release):
    return f"{BUCKET}/{check_release(release)}/soma/"


def require_soma():
    """The tiledbsoma module (exit 4 with the install hint when the optional dependency is missing)."""
    try:
        import tiledbsoma
    except ImportError as e:
        raise UserFixableError(INSTALL_HINT) from e
    return tiledbsoma


def open_census(release):
    """The Census SOMA collection of a release, read anonymously (no AWS credentials). Exit 4 when tiledbsoma is
    missing, exit 5 when the store cannot be opened."""
    tiledbsoma = require_soma()
    cfg = {"vfs.s3.region": REGION, "vfs.s3.no_sign_request": "true"}
    if os.environ.get("SSL_CERT_FILE"):
        cfg["vfs.s3.ca_file"] = os.environ["SSL_CERT_FILE"]
    uri = store_uri(release)
    try:
        ctx = tiledbsoma.SOMATileDBContext(tiledb_config=cfg)
        return tiledbsoma.open(uri, context=ctx)
    except Exception as e:  # noqa: BLE001 (tiledb raises its own error types)
        raise ToolFailure(f"cannot open the Census store {uri}: {e}") from e


def _df(read):
    """A SOMA read (.concat().to_pandas()) as a DataFrame."""
    return read.concat().to_pandas()


# ---------------------------------------------------------------- genes

def read_gene_file(path):
    """Genes of a local file: one per line (or the first column of a TSV with a 'gene' header); '#' comments."""
    p = Path(str(path)).expanduser()
    if not p.is_file():
        raise UserFixableError(f"--genes {path}: no such file (give 'catalog' or a file with one gene per line)")
    genes = []
    for i, line in enumerate(p.read_text().splitlines()):
        g = line.split("#", 1)[0].split("\t", 1)[0].strip()
        if not g or (i == 0 and g.lower() in ("gene", "genes", "feature", "feature_name")):
            continue
        genes.append(g)
    genes = list(dict.fromkeys(genes))
    if not genes:
        raise UserFixableError(f"--genes {p}: no genes")
    return genes


def match_var(var, genes):
    """(var rows to read sorted by soma_joinid, their names in the panel's spelling, panel genes missing).
    Exact names first, then case-insensitive."""
    from cartoagent.genestats import match_genes
    names = var["feature_name"].astype(str)
    found, missing = match_genes(genes, names.unique())
    to_panel = {}
    for panel, census in found.items():
        to_panel.setdefault(census, panel)
    v = var[names.isin(to_panel)].copy()
    v["gene"] = v["feature_name"].astype(str).map(to_panel)
    v = v.sort_values("soma_joinid", kind="mergesort")
    return v["soma_joinid"].to_numpy(dtype=np.int64), v["gene"].tolist(), sorted(missing)


# ---------------------------------------------------------------- blocks

def pick_blocks(n, block, blocks, seed):
    """Start rows of non-overlapping contiguous blocks of `block` rows out of `n` (sorted). All blocks when
    `blocks` covers them."""
    if n <= 0:
        return np.zeros(0, dtype=np.int64)
    starts = np.arange(0, n, block, dtype=np.int64)
    if blocks >= len(starts):
        return starts
    rng = np.random.default_rng(seed)
    return np.sort(rng.choice(starts, size=blocks, replace=False))


# ---------------------------------------------------------------- the build

def select_datasets(c, collection, title=None):
    ds = _df(c["census_info"]["datasets"].read())
    for col in ("collection_name", "dataset_id"):
        if col not in ds.columns:
            raise ToolFailure(f"census_info/datasets has no {col} column")
    D = ds[ds["collection_name"].astype(str).str.startswith(collection)]
    if title:
        if "dataset_title" not in D.columns:
            raise ToolFailure("census_info/datasets has no dataset_title column")
        D = D[D["dataset_title"].astype(str).str.startswith(title)]
    if D.empty:
        names = sorted(ds["collection_name"].astype(str).unique())
        hint = [n for n in names if collection.lower() in n.lower()][:10]
        raise UserFixableError(f"no Census collection starts with {collection!r}"
                               + (f" and has a dataset title starting with {title!r}" if title else "")
                               + (f"; similar collections: {'; '.join(hint)}" if hint else ""))
    return D.reset_index(drop=True)


def build(c, org, collection, genes, title=None, cell_type_col="cell_type", min_nuclei=None, blocks=BLOCKS,
          block=BLOCK, seed=0, split=None, progress=None):
    """Per-cell-type pseudobulk of the Census datasets of `collection` over `genes`.

    `c` is an open Census SOMA collection (or a stand-in with the same reads). Returns (gene x type CP10k DataFrame,
    meta dict for the sidecar)."""
    say = progress or (lambda s: log.info("%s", s))
    if block < 1 or blocks < 1:
        raise UserFixableError("--blocks and --block must be at least 1")
    D = select_datasets(c, collection, title)
    if org not in c["census_data"]:
        raise UserFixableError(f"--organism {org}: not in this Census release")
    hs = c["census_data"][org]
    cols = ["soma_joinid", "dataset_id", "is_primary_data", "donor_id", cell_type_col]
    if split == "disease":
        cols.append("disease")
    ids = "','".join(D["dataset_id"].astype(str))
    try:
        obs = _df(hs.obs.read(value_filter=f"dataset_id in ['{ids}'] and is_primary_data == True",
                              column_names=list(dict.fromkeys(cols))))
    except (KeyError, ValueError) as e:
        raise UserFixableError(f"Census obs: cannot read the columns {', '.join(cols)} ({e}); --cell-type-col must "
                               "be an obs column such as cell_type") from e
    missing_cols = [col for col in cols if col not in obs.columns]
    if missing_cols:
        raise UserFixableError(f"Census obs has no column {', '.join(missing_cols)}")
    obs = obs[obs["dataset_id"].astype(str).isin(set(D["dataset_id"].astype(str)))
              & obs["is_primary_data"].astype(bool)]
    if obs.empty:
        raise UserFixableError(f"the {len(D)} Census dataset(s) of {collection!r} hold no primary nuclei for {org}: "
                               "only primary data is read, and a dataset that repeats nuclei published elsewhere "
                               "(e.g. one tissue of an atlas) has none; choose the collection or title that holds "
                               "the primary copy")
    for col in ("donor_id", cell_type_col) + (("disease",) if split == "disease" else ()):
        obs[col] = obs[col].astype(str)
    obs["group"] = obs[cell_type_col]
    if split == "disease":
        obs["group"] = obs[cell_type_col] + SPLIT + np.where(obs["disease"] == "normal", "normal", "disease")
    var = _df(hs.ms["RNA"].var.read(column_names=["soma_joinid", "feature_name"]))
    gid, gname, missing = match_var(var, genes)
    if not len(gid):
        raise UserFixableError(f"none of the {len(genes)} genes is in the Census {org} features: check the gene "
                               "symbols and --organism")
    obs = obs.sort_values("soma_joinid", kind="mergesort").reset_index(drop=True)
    n = len(obs)
    starts = pick_blocks(n, block, blocks, seed)
    groups = sorted(obs["group"].unique())
    gix = {g: i for i, g in enumerate(groups)}
    sums = np.zeros((len(gid), len(groups)))
    ncell = np.zeros(len(groups), dtype=np.int64)
    donors = [set() for _ in groups]
    X = hs.ms["RNA"]["X"]["raw"]
    for b, st in enumerate(starts):
        sub = obs.iloc[int(st):int(st) + block]
        cid = sub["soma_joinid"].to_numpy(dtype=np.int64)
        gcode = sub["group"].map(gix).to_numpy().astype(int)
        row_g = dict(zip(cid.tolist(), gcode.tolist()))
        for gi, dn in zip(gcode, sub["donor_id"]):
            donors[gi].add(dn)
        np.add.at(ncell, gcode, 1)
        for t in X.read(coords=(cid, gid)).tables():
            ci = np.asarray(t["soma_dim_0"].to_numpy())
            if not len(ci):
                continue
            gi_ = np.fromiter((row_g[int(x)] for x in ci), int, len(ci))
            gj = np.searchsorted(gid, np.asarray(t["soma_dim_1"].to_numpy()))
            np.add.at(sums, (gj, gi_), np.asarray(t["soma_data"].to_numpy(), dtype=float))
        say(f"  block {b + 1}/{len(starts)}: {len(cid)} nuclei")
    available = obs["group"].value_counts().to_dict()
    cols_out, meta_types, dropped, empty = {}, {}, [], []
    for g, i in gix.items():
        if ncell[i] == 0:
            continue
        if min_nuclei is not None and ncell[i] < min_nuclei:
            dropped.append(g)
            continue
        if sums[:, i].sum() <= 0:
            empty.append(g)
            continue
        cols_out[g] = sums[:, i]
        meta_types[g] = {"nuclei": int(ncell[i]), "donors": len(donors[i]), "available": int(available.get(g, 0))}
    if empty:
        log.warning("left out %d type(s) with no counts on the genes: %s", len(empty), ", ".join(empty[:10]))
    if len(cols_out) < 2:
        raise UserFixableError(f"only {len(cols_out)} cell type(s) left after the filters: a reference needs at "
                               "least two (read more blocks, lower --min-nuclei, or check --cell-type-col)")
    M = pd.DataFrame(cols_out, index=pd.Index(gname, name="gene"))
    M = M.groupby(level=0).sum()          # a gene name can map to two Census feature ids
    M = M.reindex(sorted(M.index))
    cp10k = M / M.sum(axis=0) * 1e4
    rec_cols = [c_ for c_ in ("dataset_id", "dataset_title", "collection_name", "dataset_total_cell_count")
                if c_ in D.columns]
    datasets = [{k: (v.item() if hasattr(v, "item") else v) for k, v in r.items()}
                for r in D[rec_cols].to_dict("records")]
    meta = {"census": None, "organism": org, "collection": collection, "title": title, "datasets": datasets,
            "cell_type_col": cell_type_col, "blocks": int(len(starts)), "block": int(block), "seed": int(seed),
            "split": split, "min_nuclei": min_nuclei, "nuclei_primary": int(n),
            "nuclei_read": int(ncell.sum()), "types": meta_types, "types_dropped_min_nuclei": sorted(dropped),
            "types_without_counts": sorted(empty), "panel_genes": len(genes),
            "panel_genes_missing_from_reference": missing}
    return cp10k, meta


def output_paths(out, name):
    """(<prefix>.tsv, <prefix>.json): --out is a prefix, or a folder (existing, or ending in '/') that receives
    <name>.tsv."""
    s = str(out)
    p = Path(s).expanduser()
    if s.endswith(("/", os.sep)) or p.is_dir():
        p = p / name
    elif p.name.endswith(".tsv"):
        p = p.with_name(p.name[:-4])
    return p.with_name(p.name + ".tsv"), p.with_name(p.name + ".json")


def default_name(collection, title=None):
    s = re.sub(r"[^a-z0-9]+", "-", f"{collection} {title or ''}".lower()).strip("-")
    return f"census-{s[:60].rstrip('-') or 'reference'}"


def write(cp10k, meta, tsv, sidecar, release, uri, genes_source):
    """Write the reference TSV and its sidecar JSON (refproj.read_reference / read_sidecar read them)."""
    from cartoagent.tsv import write_tsv
    tsv.parent.mkdir(parents=True, exist_ok=True)
    write_tsv(cp10k.round(4).reset_index(), tsv, float_format="%.4f")
    doc = dict(meta, census=release, uri=uri, genes_source=genes_source,
               created=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               units="counts per 10k over the genes read (raw Census counts summed per type)",
               source="CELLxGENE Census (anonymous read of the public SOMA store)")
    sidecar.write_text(json.dumps(doc, indent=1, default=str) + "\n", encoding="utf-8")
    return tsv, sidecar
