"""The field names of the genes PMTiles that a Catalog entry may give (pmtiles_feature_field, pmtiles_count_field)
reach every punkst command that reads the file itself: region sums, the paired crosstab and pixel DE. No network, no
punkst."""
from types import SimpleNamespace

import pytest
from shapely.geometry import box

from cartoagent import layers as L, molecules as M, summaries as S
from cartoagent.commands import de as DE
from cartoagent.errors import UserFixableError

NAMED = {"pmtiles_feature_field": "symbol", "pmtiles_count_field": "umi"}
FLAGS = ["--pmtiles-feature-field", "symbol", "--pmtiles-count-field", "umi"]


def _ds(cat):
    entry = {"id": "m", "kind": "lda", "decode_id": "m-pixel", "cat": cat, "extra_of": None}
    return SimpleNamespace(name="d", sample="s", model="m", entry=lambda model=None: entry, n_factors=lambda lid: 4,
                           layer_ids=lambda: ["m"], genes_pmtiles=lambda: "/x/genes_all.pmtiles")


def _layer(cat, lid="m"):
    return L.Layer(_ds(cat), lid, "decode", model=lid, decode=f"{lid}-pixel", config=cat)


def test_resolve_keeps_the_catalog_entry():
    assert L.molecule_fields([L.resolve(_ds(NAMED), "m")]) == {"feature_field": "symbol", "count_field": "umi"}
    for cat in ({}, None):
        assert L.molecule_fields([L.resolve(_ds(cat), "m")]) == {"feature_field": None, "count_field": None}


def test_different_names_stop():
    with pytest.raises(UserFixableError, match="different fields"):
        L.molecule_fields([_layer(NAMED), _layer({})])


def test_pixel_de():
    assert DE.pmtiles_flags(_layer(NAMED), "f.txt")[:4] == FLAGS
    plain = DE.pmtiles_flags(_layer({}), "f.txt")
    assert plain[:2] == ["--pmtiles-feature-field", "gene"] and "--pmtiles-count-field" not in plain


@pytest.mark.parametrize("cat", [NAMED, {}])
def test_region_sums_and_crosstab(monkeypatch, tmp_path, cat):
    """The command each builds, taken where it would run."""
    seen = []

    def cached_run(cmd, prefix, **kw):
        seen.append([str(a) for a in cmd(prefix)])
        return False

    monkeypatch.setattr(M, "_cached_run", cached_run)
    monkeypatch.setattr(M, "check_genes_all", lambda ds: None)
    monkeypatch.setattr(M, "require_online", lambda ref: None)
    monkeypatch.setattr(S.tools, "is_dry_run", lambda: True)
    reg = SimpleNamespace(name="r", roi=SimpleNamespace(geom=box(0, 0, 9, 9)), dir=lambda ds: tmp_path)
    assert S.roi_sums(_ds(cat), [_layer(cat)], [reg]) is None
    assert S.crosstab_punkst(_ds(cat), _layer(cat, "a"), _layer(cat, "b"), [reg]) is None
    assert [c[1] for c in seen] == ["tiles2rois", "tile-op"]
    for c in seen:
        at = c.index("--pmtiles") + 2
        assert (c[at:at + 4] == FLAGS) if cat else not [a for a in c if a.endswith("-field")]
