"""cartoagent.compare: model specs, gene selection, transforms, similarity, matching and the spatial
co-occurrence tables, on synthetic genes x factors matrices (no Catalog needed)."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import compare as C
from cartoagent.errors import UserFixableError

GENES = [f"g{i:02d}" for i in range(20)]


def _ref(name, mat, names=None):
    ds = SimpleNamespace(name=name, sample=None, is_multi_sample=False,
                         genes=lambda: pd.DataFrame({"gene": GENES[:15]}))
    return C.ModelRef(ds, "m", mat, names or {}, {})


@pytest.fixture()
def models():
    """A: 3 factors on disjoint gene blocks; B: the same blocks permuted (B0=A2, B1=A0) and a 4th noise factor."""
    rng = np.random.default_rng(1)
    base = np.zeros((20, 3))
    for k in range(3):
        base[k * 6:(k + 1) * 6, k] = 10
    base += rng.uniform(0, 0.5, base.shape)
    a = pd.DataFrame(base, index=GENES, columns=[0, 1, 2])
    b = pd.DataFrame(np.column_stack([base[:, 2], base[:, 0], rng.uniform(0, 1, 20)]), index=GENES,
                     columns=[0, 1, 2])
    a2 = a.copy()
    a2[3] = base[:, 1]
    return _ref("dsA", a2, {3: "three"}), _ref("dsB", b)


def test_parse_model_spec():
    assert C.parse_model_spec("ds:s1:t12-f48") == ("ds", "s1", "t12-f48")
    assert C.parse_model_spec("ds:t12-f48") == ("ds", None, "t12-f48")
    assert C.parse_model_spec("t12-f48", dataset="ds", sample="s") == ("ds", "s", "t12-f48")
    assert C.parse_model_spec("s3://bucket/x/catalog.yaml:m") == ("s3://bucket/x/catalog.yaml", None, "m")
    with pytest.raises(UserFixableError):
        C.parse_model_spec("t12-f48")


def test_transforms_and_similarity():
    p = np.array([[0.5, 0.1], [0.5, 0.9]])
    for how in C.TRANSFORMS:
        assert C.transform(p, how).shape == p.shape
    with pytest.raises(UserFixableError):
        C.transform(p, "bad")
    s = C.similarity(p, p, "cosine")
    assert np.allclose(np.diag(s), 1.0)
    assert C.similarity(p, p, "spearman").shape == (2, 2)
    ra, rb = C.ranks(np.array([[0.9, 0.1], [0.2, 0.8]]))
    assert ra.tolist() == [[1, 2], [2, 1]] and rb.tolist() == [[1, 2], [2, 1]]
    assert sorted(C.hungarian(np.array([[0.1, 0.9], [0.8, 0.2]]))) == [(0, 1), (1, 0)]


def test_select_genes(models, tmp_path):
    a, b = models
    genes, notes = C.select_genes(a, b, "shared")
    assert len(genes) == 20 and notes["used"] == 20
    genes, notes = C.select_genes(a, b, "panel")
    assert len(genes) == 15
    f = tmp_path / "genes.txt"
    f.write_text("gene\n" + "\n".join(GENES[:12]) + "\nnotagene\n")
    genes, notes = C.select_genes(a, b, str(f))
    assert len(genes) == 12 and notes["file_genes"] == 13
    f.write_text("\n".join(GENES[:3]))
    with pytest.raises(UserFixableError, match="only 3 genes"):
        C.select_genes(a, b, str(f))


def test_compare_matches_blocks(models):
    a, b = models
    pairs, matched, info = C.compare(a, b)
    assert len(pairs) == 4 * 3 and info["n_a"] == 4 and info["n_b"] == 3
    m = matched[matched.status == "matched"].set_index("K_a")
    assert m.at[2, "K_b"] == 0 and m.at[0, "K_b"] == 1 and m.at[2, "mutual_best"]
    weak_or_unmatched = matched[matched.status.isin(["weak", "unmatched_a"])]
    assert len(matched) == 4 and len(weak_or_unmatched) >= 1
    assert matched.loc[matched.K_a == 3, "name_a"].iloc[0] == "three"
    assert m.at[2, "top_genes_a"] and set(info["order_a"]) == {0, 1, 2, 3}
    assert list(matched.columns[:len(C.MATCH_COLS)]) == C.MATCH_COLS


def test_spatial_tables(models):
    a, b = models
    df = pd.DataFrame({"x": [0.0, 1, 2, 3], "y": 0.0, "gene": "g", "count": [1, 1, 2, 1], "roi": "all",
                       "a_K1": [2, 2, 0, 1], "a_P1": [1.0, 1.0, 1.0, 1.0],
                       "b_K1": [0, 0, 1, 2], "b_P1": [1.0, 1.0, 1.0, 1.0]})
    ct = C.spatial_crosstab(a, b, df, coverage=0.9)
    assert ct.set_index(["K_a", "K_b"]).at[(2, 0), "joint"] == 2.0 and ct.both_coverage.iloc[0] == 0.9
    pairs, matched, _ = C.compare(a, b)
    p2, m2 = C.add_spatial(pairs, matched, ct)
    row = m2[(m2.status == "matched") & (m2.K_a == 2)].iloc[0]
    assert row.spatial_agrees and row.spatial_frac_of_a == 1.0
    agr = C.spatial_agreement(m2)
    assert agr["n_agree"] >= 2 and 0 < agr["mass_share_agree"] <= 1
    assert C.safe_label("a b:c/d") == "a_b_c_d"


# ---------------------------------------------------------------- one molecule Route for both sides (ADR 0010)

@pytest.fixture
def run_ds(tmp_path, monkeypatch):
    """The synthetic Run directory (tests/data/run: local-run, fic Route), offline."""
    from cartoagent import tools
    from cartoagent.dataset import open_dataset
    from helpers import run as RUN
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return open_dataset(str(RUN.copy_run(tmp_path)))


def test_joint_route(run_ds):
    """Raw FICTURE2 and PMTiles coordinates do not join: both decodes take one Route, or exit 4."""
    from cartoagent import layers as laymod
    ds = run_ds
    f3, res1 = laymod.resolve(ds, "t12-f3"), laymod.resolve(ds, "t12-f3-res1")
    a = SimpleNamespace(ds=ds, label="run:t12-f3")
    remote = SimpleNamespace(ds=SimpleNamespace(access={"mode": "remote", "fic": False, "lambda": False}),
                             label="public:t12-f3")
    assert C.joint_route(a, f3, a, res1) == "fic"                        # both sides of the run: fic
    assert C.joint_route(a, f3, a, f3, "pmtiles") == "pmtiles"
    assert C.joint_route(a, f3, remote, f3) == "pmtiles"                 # auto Routes differ: both from PMTiles
    with pytest.raises(UserFixableError, match="different Routes"):
        C.joint_route(a, res1, remote, f3)                               # a fic-only decode against a Catalog
    with pytest.raises(UserFixableError, match="remote Catalog"):
        C.joint_route(a, f3, remote, f3, "fic")
    assert ds.fic_files_used() == []                                     # route checks are not reads


# ---------------------------------------------------------------- the calculation is cartoagent-lite's (ADR 0022)

def test_compare_is_lite_with_scipy(models, monkeypatch):
    """compare() runs lite's compare_models.compare with scipy's matching, plotting.cluster_order and the Catalog's
    panel; lite's own numpy matching gives the same pairs and the same tables."""
    from cartoagent import lite
    cm = lite.load("compare_models")
    seen = {}
    real = cm.compare

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)
    monkeypatch.setattr(cm, "compare", spy)
    a, b = models
    pairs, matched, info = C.compare(a, b)
    assert seen["match"] is C.hungarian and seen["panel"] is C._panel and seen["order"] is C._cluster_order
    monkeypatch.setattr(cm, "compare", real)
    lp, lm, linfo = cm.compare(a, b)                 # numpy matching and numpy order
    pd.testing.assert_frame_equal(pairs, lp)
    pd.testing.assert_frame_equal(matched, lm)
    assert sorted(info["order_b"]) == sorted(linfo["order_b"])
    assert set(pairs.dataset_a) == {"dsA"} and set(pairs.layer_a) == {"m"}
    rng = np.random.default_rng(0)
    for _ in range(50):
        s = rng.random(tuple(int(x) for x in rng.integers(1, 9, 2)))
        assert sorted(C.hungarian(s)) == sorted(cm.one_to_one(s))


def test_lite_errors_are_user_fixable(models):
    a, b = models
    with pytest.raises(UserFixableError, match="unknown metric"):
        C.compare(a, b, metric="bad")
    with pytest.raises(UserFixableError, match="was not found"):
        C.read_gene_file("/nonexistent/genes.txt")
