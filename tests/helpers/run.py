"""The tiny synthetic Run directory of the fic-route tests (tests/data/run/, ADR 0010), and helpers around it.

    from helpers import run as RUN
    root = RUN.copy_run(tmp_path)                 # a private copy of tests/data/run (tests may change it)
    RUN.seed_public_copy(tmp_path / "cache", root)       # its public copy s3://toybucket/... in the download cache
    RUN.write_index(tmp_path / "metadb")          # a CartoStore index listing the public copy (CARTOAGENT_INDEX_URL)

Layout (one Sample rep1, id toy-run):
  fic/samples/rep1/ficture.params.json   model t12_f3 (K 3) with two decode_params entries: t12_f3_pixel
                                         (single-molecule index, mode 0x30041) and t12_f3_res1 (pixel grid,
                                         0x30007); manifest paths start with cartostore/2026_05/.../toy-run/fic/
  fic/samples/rep1/ficture.seg.params.json  cell model seg with absolute paths of another machine
                                         (/net/elsewhere/toy-run/fic/...)
  fic/samples/rep1/rep1.tiled.*, rep1.hex_12.*, rep1.seg.*, rep1.t12_f3.results.tsv.gz; fic/t12_f3.model.tsv ...
  cartl/samples/rep1/catalog.yaml        models t12-f3 and seg; metainfo.yaml records source.catalog
                                         s3://toybucket/toy-collection/toy-run/catalog.yaml and its sha256
  custom/                                an extra folder cartoagent ignores
Run `.venv/bin/python tests/helpers/run.py` to rewrite tests/data/run. Offline: no network, no tools.
"""

import gzip
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

import pandas as pd
import yaml

DATA = Path(__file__).resolve().parent.parent / "data" / "run"
PUBLIC_COPY_URL = "s3://toybucket/toy-collection/toy-run/catalog.yaml"
PUBLIC_COPY_ID = "toy-run"


def copy_run(tmp, name="run"):
    """A copy of tests/data/run at <tmp>/<name>."""
    dest = Path(tmp) / name
    shutil.copytree(DATA, dest)
    return dest


def stamp_fic_caches(folder, ds):
    """Write `<stem>.src.json` (molecules.run_stamp of the Run directory files a real build reads) for every
    fic-route cache a test seeded by hand in `folder`, so molecules._cached_run takes them as cache hits:
    fic.tiled -> <s>.tiled; fic.bin.<id> / fic.probdot.<id> -> that decode's .bin (the ROI's
    fic.bin.<id> extract for prob-dot when the folder holds one); a merged
    fic.<id1>[.<id2>..][.res<r>] -> <s>.tiled and each decode."""
    from cartoagent import layers as L, molecules as M
    tiled = ds.tiled_prefix(record=False)
    pix = {}
    for lid in ds.layer_ids():
        ly = L.resolve(ds, lid)
        if ly.kind == "decode" and ly.decode_id:
            pre = ds.pixel_decode(ly.model, record=False)
            if pre is not None:
                pix[M.safe_name(ly.decode_id)] = pre
    stems = set()
    for f in Path(folder).glob("fic.*"):
        n = f.name
        if n.endswith(".src.json"):
            continue
        for ext in (".marginal.tsv", ".joint.tsv", ".tsv", ".index", ".bin"):
            if n.endswith(ext):
                stems.add(n[:-len(ext)])
                break
    for stem in stems:
        parts = stem.split(".")[1:]
        if parts == ["tiled"]:
            srcs = [tiled]
        elif parts[0] == "probdot" and (Path(folder) / f"fic.bin.{'.'.join(parts[1:])}.bin").is_file():
            srcs = [Path(folder) / f"fic.bin.{'.'.join(parts[1:])}"]   # an ROI: prob-dot of the .bin extract
        elif parts[0] in ("bin", "probdot"):
            srcs = [pix[".".join(parts[1:])]]
        else:
            ids = [x for x in parts if not x.startswith("res")]
            srcs = [tiled] + [pix[i] for i in ids]
        (Path(folder) / f"{stem}.src.json").write_text(json.dumps(M.run_stamp(srcs)) + "\n")


def seed_public_copy(cache, root, catalog_text=None, size=None, tables=None):
    """Put the public copy of `root` into the download cache <cache>/remote/toybucket/... (read with
    CARTOAGENT_OFFLINE=1): its catalog.yaml (a copy of the local one, or `catalog_text`), a metainfo.yaml with
    the local size (or `size`) and the model tables (copies of the local cartl/ ones, which equal fic/'s; `tables`
    {file name: text} replaces or adds files, None as a value leaves that file out). Returns the public copy's catalog
    URL."""
    folder = Path(cache) / "remote" / "toybucket" / "toy-collection" / "toy-run"
    folder.mkdir(parents=True, exist_ok=True)
    local = Path(root) / "cartl" / "samples" / "rep1"
    (folder / "catalog.yaml").write_text(catalog_text if catalog_text is not None
                                         else (local / "catalog.yaml").read_text())
    meta = yaml.safe_load((local / "metainfo.yaml").read_text())
    (folder / "metainfo.yaml").write_text(yaml.safe_dump({"size": size or meta["size"], "N": meta["N"]}))
    files = {f.name: f.read_text() for f in local.glob("*.tsv")}
    files.update(tables or {})
    for name, text in files.items():
        if text is None:
            (folder / name).unlink(missing_ok=True)
        else:
            (folder / name).write_text(text)
    return PUBLIC_COPY_URL


def write_index(folder, ids=(PUBLIC_COPY_ID,)):
    """datasets.parquet + collections.parquet listing the public copy under each id in `ids` (uri
    s3://toybucket/...)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"id": i, "name": "Toy run", "tissue": "kidney", "platform": "Xenium-V1", "organism": "Human",
             "disease": "none", "description": "toy", "uri": "s3://toybucket/toy-collection/toy-run",
             "yaml": "catalog.yaml", "collection": "toy-collection", "collections": ["toy-collection"],
             "N": {"n_count": 30.0, "n_genes": 2.0},
             "size": {"xmin": "0.2", "ymin": "0.1", "xmax": "99.6", "ymax": "49.7"}} for i in ids]
    pd.DataFrame(rows).to_parquet(folder / "datasets.parquet")
    pd.DataFrame([{"collection": "toy-collection", "multisample": None, "name": "Toy collection",
                   "description": "independent", "N_datasets": str(len(rows)), "platform": "Xenium-V1",
                   "tissue": "kidney", "datasets": list(ids)}]).to_parquet(folder / "collections.parquet")
    return folder


def _idx(path, mode):
    path.write_bytes(b"XITSKNUP" + struct.pack("<I", mode) + bytes(20))


def _tsv(path, rows):
    path.write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))


def _gz(path, rows):
    # mtime=0: the same bytes on every rewrite
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as fh:
        fh.write("".join("\t".join(map(str, r)) + "\n" for r in rows).encode())


def write_run(R):
    """Write the tiny Run directory at `R` (tests/data/run is this, checked in). Returns R."""
    R = Path(R)
    F = R / "fic"
    S = F / "samples" / "rep1"
    C = R / "cartl" / "samples" / "rep1"
    for d in (S, C):
        d.mkdir(parents=True, exist_ok=True)
    PRE = "cartostore/2026_05/toy-collection/toy-run/fic"

    params = {
        "in_sge": {"in_tiled": f"{PRE}/samples/rep1/rep1.tiled",
                   "in_feature": f"{PRE}/samples/rep1/rep1.tiled.features.hdr.tsv",
                   "in_minmax": f"{PRE}/samples/rep1/rep1.tiled.coord_range.tsv"},
        "train_params": [{
            "model_type": "lda", "model_id": "t12_f3", "train_width": 12, "n_factor": 3,
            "cmap": f"{PRE}/t12_f3.cmap.tsv", "model_path": f"{PRE}/t12_f3.model.tsv",
            "fit_path": f"{PRE}/samples/rep1/rep1.t12_f3.results.tsv.gz",
            "de_path": f"{PRE}/t12_f3.bulk_chisq.tsv", "info_path": f"{PRE}/t12_f3.factor.info.tsv",
            "decode_params": [
                {"decode_id": "t12_f3_pixel", "fit_width": 12, "anchor_res": 6,
                 "pixel_bin_prefix": f"{PRE}/samples/rep1/rep1.t12_f3_pixel", "pixel_res": "0",
                 "decode_scale": "1",
                 "info_tsv_path": f"{PRE}/samples/rep1/rep1.t12_f3_pixel.factor.info.tsv"},
                {"decode_id": "t12_f3_res1", "fit_width": 12, "anchor_res": 6,
                 "pixel_bin_prefix": f"{PRE}/samples/rep1/rep1.t12_f3_res1", "pixel_res": "1",
                 "decode_scale": "1",
                 "info_tsv_path": f"{PRE}/samples/rep1/rep1.t12_f3_res1.factor.info.tsv"}]}]}
    (S / "ficture.params.json").write_text(json.dumps(params, indent=1) + "\n")
    far = "/net/elsewhere/toy-run/fic/samples/rep1"
    cell = {"cell_params": {
        "model_type": "lda", "model_id": "seg",
        "cmap": f"{far}/rep1.seg.leiden.pseudobulk.cmap.tsv",
        "cluster_pseudobulk": f"{far}/rep1.seg.leiden.pseudobulk.tsv",
        "shared_cluster_pseudobulk": "/net/elsewhere/toy-run/fic/seg.leiden.pseudobulk.tsv",
        "sptsv_prefix": f"{far}/rep1.seg.sptsv", "cell_xy_path": f"{far}/rep1.seg.leiden.xy.tsv.gz",
        "cluster_path": f"{far}/rep1.seg.leiden.tsv.gz", "pixel_bin_prefix": f"{far}/rep1.seg.pixel",
        "pixel_res": "0.5", "decode_scale": "1"}}
    (S / "ficture.seg.params.json").write_text(json.dumps(cell, indent=1) + "\n")

    _tsv(S / "rep1.tiled.tsv", [[1.0, 2.0, "NPHS1", 1], [50.0, 20.0, "UMOD", 1]])
    _idx(S / "rep1.tiled.index", 0x0)
    _tsv(S / "rep1.tiled.coord_range.tsv", [["xmin", 0.2], ["xmax", 99.6], ["ymin", 0.1], ["ymax", 49.7]])
    _tsv(S / "rep1.tiled.features.tsv", [["NPHS1", 10], ["UMOD", 20]])
    _tsv(S / "rep1.tiled.features.hdr.tsv", [["gene", "count"], ["NPHS1", 10], ["UMOD", 20]])
    for name, mode in (("t12_f3_pixel", 0x00030041), ("t12_f3_res1", 0x00030007), ("seg.pixel", 0x00020007)):
        (S / f"rep1.{name}.bin").write_bytes(bytes(16))
        _idx(S / f"rep1.{name}.index", mode)
    _tsv(S / "rep1.t12_f3_pixel.factor.info.tsv", [["Factor", "TopGene_pval"], [0, "NPHS1"]])
    _tsv(S / "rep1.t12_f3_res1.factor.info.tsv", [["Factor", "TopGene_pval"], [0, "UMOD"]])
    _gz(S / "rep1.t12_f3.results.tsv.gz", [["x", "y", "K1", "P1"], [6, 6, 0, 1.0]])
    _gz(S / "rep1.seg.leiden.tsv.gz", [["cell_id", "topK"], ["c1", 0]])
    _gz(S / "rep1.seg.leiden.xy.tsv.gz", [["cell_id", "X", "Y", "topK"], ["c1", 1.0, 2.0, 0]])
    _tsv(S / "rep1.seg.sptsv.tsv", [["c1", 1.0, 2.0, 1, "0 1"]])
    (S / "rep1.seg.sptsv.json").write_text(json.dumps({"features": ["NPHS1", "UMOD"]}) + "\n")
    _tsv(S / "rep1.hex_12.txt", [[0, 1, 1, "0 1"]])
    (S / "rep1.hex_12.json").write_text(json.dumps({"hex_size": 12}) + "\n")
    _tsv(F / "t12_f3.model.tsv", [["gene", 0, 1, 2], ["NPHS1", 5, 1, 0], ["UMOD", 0, 9, 1]])
    rgb = [["Name", "Color_index", "R", "G", "B"], [0, 0, 1, 0, 0], [1, 1, 0, 1, 0], [2, 2, 0, 0, 1]]
    _tsv(F / "t12_f3.cmap.tsv", rgb)
    _tsv(F / "seg.leiden.pseudobulk.tsv", [["gene", 0, 1], ["NPHS1", 3, 0], ["UMOD", 1, 7]])

    cat = {"id": "toy-run", "assets": {
        "sge": {"all": "genes_all.pmtiles", "counts": "genes_bin_counts.json", "bins": ["genes_bin1.pmtiles"]},
        "factors": [
            {"id": "t12-f3", "model_id": "t12-f3", "decode_id": "t12-f3-pixel", "rgb": "t12-f3-rgb.tsv",
             "model": "t12-f3-model.tsv", "pmtiles": {"hex": "t12-f3.pmtiles"}},
            {"id": "seg", "decode_id": "seg", "cells_id": "seg", "post": "seg-pseudobulk.tsv",
             "pmtiles": {"cells": "seg-cells.pmtiles", "boundaries": "seg-boundaries.pmtiles"}}]}}
    text = yaml.safe_dump(cat, sort_keys=False)
    (C / "catalog.yaml").write_text(text)
    _tsv(C / "t12-f3-rgb.tsv", rgb)
    _tsv(C / "t12-f3-model.tsv", [["gene", 0, 1, 2], ["NPHS1", 5, 1, 0], ["UMOD", 0, 9, 1]])
    _tsv(C / "seg-pseudobulk.tsv", [["gene", 0, 1], ["NPHS1", 3, 0], ["UMOD", 1, 7]])
    (C / "genes_bin_counts.json").write_text(json.dumps([{"gene": "NPHS1", "count": 10, "bin": 1},
                                                         {"gene": "UMOD", "count": 20, "bin": 1}]) + "\n")
    for f in ("genes_all.pmtiles", "genes_bin1.pmtiles", "t12-f3.pmtiles", "seg-cells.pmtiles",
              "seg-boundaries.pmtiles"):
        (C / f).write_bytes(b"")
    (C / "metainfo.yaml").write_text(yaml.safe_dump({
        "source": {"catalog": PUBLIC_COPY_URL,
                   "sha256": hashlib.sha256(text.encode()).hexdigest()},
        "size": {"xmin": "0.20", "ymin": "0.10", "xmax": "99.60", "ymax": "49.70"},
        "N": {"n_genes": 2, "n_count": 30.0}}, sort_keys=False))
    # extra folders a Run directory may hold; ignored
    (R / "custom").mkdir(exist_ok=True)
    (R / "custom" / "README").write_text("ignored by cartoagent\n")
    return R


if __name__ == "__main__":
    print(write_run(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA))
