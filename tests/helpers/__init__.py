"""Shared offline test helpers. tests/ is on sys.path (pytest's rootdir conftest import mode), so tests import

    from helpers.catalogs import make_single, make_multi, write_model_tables
    from helpers.frames import fake_molecules, fake_hexes, fake_cells, fake_boundaries, patch_loaders
    from helpers import tissue as TH                   # TH.finished_run(tmp_dir), TH.write_slide, ...
    from helpers.cartoscope import S3_CATALOG, bucket  # noqa: F401  (bucket is a fixture)
    from helpers import singlecell as SX               # SX.make_catalog, SX.opt, SX.filter_rows
    from helpers.live import MULTISAMPLE, BULL2024     # the CartoStore ids the `network` tests read

- catalogs: synthetic local Catalogs (catalog.yaml, multi-catalog.yaml) and per-model tables in the layouts
  the Dataset reads (punkst `Feature 0..K-1` model, bulk DE, aliases, colours, pixel pseudobulk).
- frames: in-memory tables with the column layout of molecules.load_molecules / load_hexes / load_cells /
  load_boundaries, and patch_loaders to make commands read them instead of running punkst or pmpoint.
- tissue: the synthetic Sample of the tissue-domain tests (a `fit prep` folder, seed fits, the program model, the
  test Parameter file) and a finished `tissue-domains run` on it with mocked residue fits.
- cartoscope: a toy Catalog served as an s3:// Catalog (the `bucket` fixture) and the CFG reader of a rendered
  browser script.
- singlecell: the toy Catalog of `sc mex` and the filters a fake tools.run applies to its tables.
- live: the ids of the real CartoStore Datasets that the `network` tests read, in one place.

Test modules import builders from here, not from other test modules. Everything here is offline (live.py only
names Datasets): no network, no external tools, no AWS credentials.

Builds shared by many modules are session fixtures in tests/conftest.py: `tissue_run_one` and `tissue_run_two`
(tissue.finished_run with one and two Tissue sections, built once per test process).
"""
