"""CartoScope and gallery links, the Expansion factor, the Sample sheet and the runbook.yaml keys that set them.

Offline: synthetic Catalogs under a fake bucket folder, served for https://toy-bucket.s3.amazonaws.com/<key> by a
patched urlopen, and a local CartoStore index (CARTOAGENT_INDEX_URL) whose rows point at s3://toy-bucket/....
The Sample-sheet tests port carto-ops-custom tests/test_ms_vetting.py (test_registry_and_yaml,
test_scope_unit_patient, test_dataset_resolution) to dataset.sample_metadata.
"""

import io
import json
import logging
import urllib.error
import urllib.parse

import pandas as pd
import pytest
import yaml
from PIL import Image

from cartoagent import cartostore, dataset as D, runbook as rbmod
from cartoagent.commands import draw as DR
from cartoagent.dataset import open_dataset, sample_groups, sample_metadata
from cartoagent.errors import AmbiguousError, UserFixableError
from helpers.catalogs import make_multi, make_single
from test_cmd_draw import BOX, cache, fake_tools, synth  # noqa: F401  (fixtures)

BUCKET = "toy-bucket"
HOST = f"https://{BUCKET}.s3.amazonaws.com/"


# ---------------------------------------------------------------- fixtures

def _index(folder, root):
    """datasets.parquet + collections.parquet over the Catalogs under `root` (uri = s3://toy-bucket/data/...):
    a Collection with a '(v0)' near-duplicate, two Collections sharing one name, and a Multi-sample dataset."""
    folder.mkdir(parents=True, exist_ok=True)
    s3 = f"s3://{BUCKET}/data"
    common = {"tissue": "brain", "organism": "Mouse (Mus musculus)", "yaml": "catalog.yaml", "disease": "normal",
              "N": {"n_count": 30.0, "n_genes": 2.0}, "size": {"xmin": "0", "ymin": "0", "xmax": "1", "ymax": "1"}}
    rows = [dict(common, id="toy-single", name="Toy single", platform="Xenium-V1", uri=f"{s3}/single",
                 collection="toy-coll", collections=["toy-coll", "toy-coll-v0"], description="a toy"),
            dict(common, id="seqscopex-toy", name="Toy expansion", platform="Seq-Scope-X", uri=f"{s3}/sx",
                 collection="toy-coll", collections=["toy-coll"], description="expanded")]
    for s in ("a", "b"):
        rows.append(dict(common, id=f"toy-multi-{s}", name=f"Toy multi {s}", platform="Xenium-V1",
                         uri=f"{s3}/multi/toy-multi-{s}", collection="toy-multi", collections=["toy-multi"],
                         description=None))
    pd.DataFrame(rows).to_parquet(folder / "datasets.parquet")
    coll = [
        {"collection": "toy-coll", "multisample": None, "name": "Toy Brain Collection Across Platforms",
         "datasets": ["toy-single", "seqscopex-toy"]},
        {"collection": "toy-coll-v0", "multisample": None, "name": "Toy Brain Collection Across Platforms (v0)",
         "datasets": ["toy-single"]},
        {"collection": "twin-a", "multisample": None, "name": "Twin Name", "datasets": ["toy-single"]},
        {"collection": "twin-b", "multisample": None, "name": "Twin Name", "datasets": ["seqscopex-toy"]},
        {"collection": "toy-multi", "multisample": f"{s3}/multi/multi-catalog.yaml", "name": "Toy Multi-sample Brain",
         "datasets": ["toy-multi-a", "toy-multi-b"]},
    ]
    pd.DataFrame([dict(c, description="d", N_datasets=str(len(c["datasets"])), platform="Multiple", tissue="brain")
                  for c in coll]).to_parquet(folder / "collections.parquet")
    return folder


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    """Catalogs under <tmp>/bucket/data/{single,sx,multi,other} served over a fake S3 https endpoint, and the
    index. Returns {root, single, sx, multi, other, calls}."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION"):
        monkeypatch.delenv(v, raising=False)
    root = tmp_path / "bucket"
    single = make_single(root / "data" / "single", id_="toy-single")
    sx = make_single(root / "data" / "sx", id_="seqscopex-toy")
    multi = make_multi(root / "data" / "multi", id_="toy-multi")
    other = make_single(root / "data" / "other", id_="not-indexed")
    index = _index(tmp_path / "metadb", root)
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(index))
    calls = []

    def urlopen(url, timeout=None):
        calls.append(url)
        if not url.startswith(HOST):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        p = root / url[len(HOST):]
        if not p.is_file():
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return io.BytesIO(p.read_bytes())
    monkeypatch.setattr(D.urllib.request, "urlopen", urlopen)
    D.expansion_table.cache_clear()
    yield {"root": root, "single": single, "sx": sx, "multi": multi, "other": other, "calls": calls}
    D.expansion_table.cache_clear()


def _enc(s):
    return urllib.parse.quote(s, safe="")


# ---------------------------------------------------------------- link parsing

def test_parse_dataset_links_encoded_and_plain():
    enc = "https://main.cartoscope.app/dataset?uri=" + _enc("s3/cartostore/data/batch=2025_12/coll/ds-1")
    plain = "https://test.cartoscope.app/dataset?uri=s3/cartostore/data/batch=2025_12/coll/ds-1"
    full = "https://v3o-main.carto-scope.org/dataset?uri=" + _enc("s3://cartostore/data/batch=2025_12/coll/ds-1/")
    twice = "https://main.cartoscope.app/dataset?uri=" + _enc(_enc("s3/cartostore/data/batch=2025_12/coll/ds-1"))
    for link in (enc, plain, full, twice):
        got = D.parse_cartoscope_link(link)
        assert got["kind"] == "uri" and got["url"] == "s3://cartostore/data/batch=2025_12/coll/ds-1", link
    https = "https://main.cartoscope.app/dataset?uri=" + _enc("https://cartostore.s3.amazonaws.com/data/x/ds-2")
    assert D.parse_cartoscope_link(https)["url"] == "s3://cartostore/data/x/ds-2"
    # a literal '+' in a plain uri= stays '+' (parse_qs would make it a space); an encoded one decodes to '+'
    for link in ("https://main.cartoscope.app/dataset?uri=s3/cartostore/data/a+b/ds-1",
                 "https://main.cartoscope.app/dataset?uri=" + _enc("s3/cartostore/data/a+b/ds-1")):
        assert D.parse_cartoscope_link(link)["url"] == "s3://cartostore/data/a+b/ds-1", link


def test_parse_gallery_bookmark_and_non_links():
    g = D.parse_cartoscope_link("https://main.cartoscope.app/datasets?collections=mouse+brain+collection")
    assert g["kind"] == "gallery" and g["collection"] == "mouse brain collection" and g["platform"] is None
    g = D.parse_cartoscope_link("https://main.cartoscope.app/datasets?platform=Seq-Scope-X")
    assert g["kind"] == "gallery" and g["platform"] == "Seq-Scope-X" and g["collection"] is None
    assert D.parse_cartoscope_link("https://main.cartoscope.app/dataset?bookmark=abc-123")["kind"] == "bookmark"
    # a dataset link with a bookmark appended names the Dataset by its uri=
    both = D.parse_cartoscope_link("https://main.cartoscope.app/dataset?uri=s3/cartostore/data/x/ds-1&bookmark=b-1")
    assert both["kind"] == "uri" and both["url"] == "s3://cartostore/data/x/ds-1"
    # Catalog URLs, ids and paths are not CartoScope links
    for ref in ("https://cartostore.s3.amazonaws.com/data/x/catalog.yaml", "s3://cartostore/data/x",
                "toy-single", "data/single"):
        assert D.parse_cartoscope_link(ref) is None
    with pytest.raises(UserFixableError, match="names no Dataset"):
        D.parse_cartoscope_link("https://main.cartoscope.app/summary/")


def test_bookmark_link_exits_4(bucket):
    with pytest.raises(UserFixableError, match="Bookmark"):
        open_dataset("https://main.cartoscope.app/dataset?bookmark=abc-123")


# ---------------------------------------------------------------- opening links

def test_dataset_link_resolves_through_the_index(bucket):
    link = "https://main.cartoscope.app/dataset?uri=" + _enc(f"s3/{BUCKET}/data/single")
    ds = open_dataset(link)
    assert ds.id == "toy-single" and ds.catalog_url == f"s3://{BUCKET}/data/single/catalog.yaml"
    assert ds.platform() == "Xenium-V1"
    # the launch uri round-trips to the link's own encoding
    assert ds.cartoscope_uri() == _enc(f"s3/{BUCKET}/data/single")
    assert D.parse_cartoscope_link("https://main.cartoscope.app/dataset?uri=" + ds.cartoscope_uri())["url"] == \
        f"s3://{BUCKET}/data/single"


def test_dataset_link_to_a_sample_folder(bucket):
    plain = f"https://test.cartoscope.app/dataset?uri=s3/{BUCKET}/data/multi/toy-multi-b"
    ds = open_dataset(plain)
    assert ds.id == "toy-multi-b" and ds.sample == "b" and ds.parent["id"] == "toy-multi"
    assert ds.cartoscope_uri() == _enc(f"s3/{BUCKET}/data/multi/toy-multi-b")
    # opened from the multi-catalog, the uri is the Sample's own folder
    ms = open_dataset("toy-multi", sample="a")
    assert ms.cartoscope_uri() == _enc(f"s3/{BUCKET}/data/multi/toy-multi-a")


def test_dataset_link_not_in_the_index_reads_the_folder(bucket):
    ds = open_dataset("https://main.cartoscope.app/dataset?uri=" + _enc(f"s3/{BUCKET}/data/other"))
    assert ds.id == "not-indexed" and ds.catalog_url == f"s3://{BUCKET}/data/other/catalog.yaml"
    assert ds.platform() is None


def test_local_catalog_has_no_cartoscope_uri(bucket):
    assert open_dataset(str(bucket["single"])).cartoscope_uri() is None


def test_local_catalog_public_copy_by_index_id(bucket):
    """A local copy of an indexed Dataset: no Launch URL of its own, its verified public copy's instead (ADR 0010)."""
    ds = open_dataset(str(bucket["single"]))
    assert ds.access["mode"] == "local-catalog" and not ds.access["browser"]
    public_copy = ds.public_copy()
    assert public_copy["matched_by"] == "index-id"
    assert public_copy["catalog_url"] == f"s3://{BUCKET}/data/single/catalog.yaml"
    assert public_copy["checks"]["models"]["ok"] and public_copy["checks"]["bbox"]["ok"]
    assert public_copy["cartoscope_uri"] == _enc(f"s3/{BUCKET}/data/single")
    assert ds.access["launch_from"] == "public_copy" and ds.cartoscope_uri() is None


def test_collection_link_exact_name(bucket):
    base = "https://main.cartoscope.app/datasets?collections="
    # exact name (case and '+' ignored) wins over its '(v0)' near-duplicate; two members -> ask
    with pytest.raises(AmbiguousError) as e:
        open_dataset(base + "toy+brain+collection+across+platforms")
    assert e.value.choices == ["toy-single", "seqscopex-toy"]
    # the platform filter leaves one member: open it
    ds = open_dataset(base + "Toy+Brain+Collection+Across+Platforms&platform=seq-scope-x")
    assert ds.id == "seqscopex-toy"
    # the near-duplicate by its own exact name: one member
    assert open_dataset(base + "toy+brain+collection+across+platforms+(v0)").id == "toy-single"
    # a Multi-sample dataset by name: opened (its Sample still has to be picked)
    with pytest.raises(AmbiguousError) as e:
        open_dataset(base + "toy+multi-sample+brain")
    assert e.value.choices == ["a", "b"]
    assert open_dataset(base + "toy+multi-sample+brain", sample="b").sample_id() == "toy-multi-b"


def test_collection_link_near_duplicates_and_twins_exit_3(bucket, run_json):
    with pytest.raises(AmbiguousError) as e:
        open_dataset("https://main.cartoscope.app/datasets?collections=toy+brain+collection")
    assert set(e.value.choices) == {"toy-coll", "toy-coll-v0"}
    with pytest.raises(AmbiguousError) as e:
        cartostore.find_collection("twin name")
    assert e.value.choices == ["twin-a", "twin-b"]
    with pytest.raises(UserFixableError, match="no Collection"):
        cartostore.find_collection("nothing like this at all")
    code, res = run_json("info", "https://main.cartoscope.app/datasets?collections=Twin+Name")
    assert code == 3 and res["choices"] == ["twin-a", "twin-b"]


def test_platform_link(bucket):
    assert open_dataset("https://main.cartoscope.app/datasets?platform=Seq-Scope-X").id == "seqscopex-toy"
    with pytest.raises(AmbiguousError) as e:
        open_dataset("https://main.cartoscope.app/datasets?platform=Xenium")
    assert e.value.choices == ["toy-single", "toy-multi-a", "toy-multi-b"]


def test_datasets_search_takes_names_and_links(bucket, run_json):
    code, res = run_json("datasets", "search", "--collection", "Toy Brain Collection Across Platforms")
    assert code == 0 and [r["id"] for r in res["result"]["rows"]] == ["toy-single", "seqscopex-toy"]
    link = "https://main.cartoscope.app/datasets?collections=toy+brain+collection+across+platforms&platform=Seq-Scope-X"
    for argv in (["--collection", link], [link]):
        code, res = run_json("datasets", "search", *argv)
        assert code == 0 and [r["id"] for r in res["result"]["rows"]] == ["seqscopex-toy"], argv
        assert res["result"]["collection"] == "toy-coll" and res["result"]["platform"] == "Seq-Scope-X"
    code, res = run_json("datasets", "search", "--collection", "toy brain collection")
    assert code == 3 and set(res["choices"]) == {"toy-coll", "toy-coll-v0"}
    code, res = run_json("datasets", "search", "--collection", "toy-multi")   # ids still work
    assert code == 0 and res["result"]["n_matches"] == 2
    code, res = run_json("datasets", "show", f"https://main.cartoscope.app/dataset?uri=s3/{BUCKET}/data/sx")
    assert code == 0 and res["result"]["id"] == "seqscopex-toy"


# ---------------------------------------------------------------- Expansion factor

def test_expansion_table_ships_seq_scope_x():
    D.expansion_table.cache_clear()
    t = D.expansion_table()
    assert t[("platform", "seq-scope-x")][0] == 3.0


def test_expansion_from_platform_and_describe(bucket):
    ds = open_dataset("seqscopex-toy")
    assert ds.expansion == 3.0 and ds.expansion_info["source"].startswith("expansion.tsv platform Seq-Scope-X")
    d = ds.describe()
    assert d["expansion"]["factor"] == 3.0 and d["platform"] == "Seq-Scope-X" and d["expansion"]["warning"] is None
    assert d["organism"] == "Mouse (Mus musculus)" and d["organism_source"] == "CartoStore index"
    assert open_dataset("toy-single").expansion == 1.0


def test_expansion_warns_for_an_unlisted_expansion_like_dataset(bucket, tmp_path, caplog):
    folder = make_single(tmp_path / "local" / "sx2", id_="seqscopex-unlisted")
    ds = open_dataset(str(folder))
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        assert ds.expansion == 1.0
    assert "looks like an expansion assay" in caplog.text
    assert ds.describe()["expansion"]["warning"]


def test_expansion_by_dataset_id_row(bucket, tmp_path, monkeypatch):
    t = tmp_path / "expansion.tsv"
    t.write_text("kind\tkey\tfactor\tsource\ndataset\ttoy-single\t2\ttest\nplatform\tSeq-Scope-X\t3\tx\n")
    monkeypatch.setattr(D, "EXPANSION_TABLE", t)
    D.expansion_table.cache_clear()
    assert open_dataset("toy-single").expansion == 2.0
    t.write_text("kind\tkey\tfactor\tsource\nplatform\tSeq-Scope-X\tthree\tx\n")
    D.expansion_table.cache_clear()
    with pytest.raises(UserFixableError, match="not a number"):
        open_dataset("toy-single").expansion


def test_expansion_3_scale_bar_is_600_units(tmp_path):
    """A 200 µm tissue bar of an expansion-3 Dataset spans 600 Catalog units (600 px at 1 unit/px)."""
    assert DR.scalebar_units(200, 3) == 600 and DR.scalebar_units(200) == 200
    fr = DR.make_frame((0, 0, 800, 200), scale=1.0)
    assert DR.tissue_um_per_px(fr, 3) == pytest.approx(1 / 3)
    widths = {}
    for e in (1, 3):
        p = tmp_path / f"bar{e}.png"
        Image.new("RGB", fr.size).save(p)
        widths[e] = DR.add_scalebar(p, fr, 200, label=False, expansion=e)
        a = __import__("numpy").asarray(Image.open(p).convert("RGB")).astype(int)
        y1 = fr.height - max(4, round(min(fr.size) * 0.04))
        assert (a[y1 - 1].sum(1) == 765).sum() == widths[e]
    assert widths == {1: 200, 3: 600}
    assert DR.expansion_note(3) == "expansion-corrected (3x)" and DR.expansion_note(1) == ""


def test_draw_reports_tissue_um_for_expansion(synth, fake_tools, tmp_path, monkeypatch, run_json):
    t = tmp_path / "expansion.tsv"
    t.write_text("kind\tkey\tfactor\tsource\ndataset\tsynth\t3\ttest\n")
    monkeypatch.setattr(D, "EXPANSION_TABLE", t)
    D.expansion_table.cache_clear()
    try:
        out = tmp_path / "o" / "box"
        code, res = run_json("draw", "factors", "-d", str(synth), "--bbox", *map(str, BOX), "--scale", "5",
                             "-l", "t12-f4", "--scalebar", "20", "-o", str(out))
    finally:
        D.expansion_table.cache_clear()
    assert code == 0, res.get("message")
    r = res["result"]
    img = r["images"][0]
    assert r["expansion"] == 3 and img["scalebar"] == {"tissue_um": 20, "units": 60}
    assert img["frame"]["tissue_um_per_px"] == pytest.approx(5 / 3)
    prov = json.loads(open(r["provenance"]).read())
    assert prov["inputs"]["expansion"]["factor"] == 3
    # the <png>.json sidecar carries the Expansion factor so `plot panel` can draw a tissue-µm bar
    sidecars = [p for p in r["outputs"] if p.endswith(".png.json")]
    assert len(sidecars) == 1, r["outputs"]
    side = json.loads(open(sidecars[0]).read())
    assert side["expansion"] == 3 and side["tissue_um_per_px"] == pytest.approx(5 / 3)
    assert side["um_per_px"] == pytest.approx(5)


# ---------------------------------------------------------------- runbook.yaml keys

def _runbook(checkout, name, meta):
    d = checkout.parent / "ws" / "personal" / name
    rbmod.create(name) if not d.exists() else None
    m = rbmod.load_meta(d)
    m.update(meta)
    rbmod.write_meta(d, m)
    return d


def test_runbook_alias_mapping_sets_expansion_and_context(checkout, bucket, monkeypatch):
    d = _runbook(checkout, "links-one", {
        "tissue": {"sx/seqscopex-toy": "spleen", "sx": "tissue"}, "organism": {"sx": "mouse"},
        "datasets": {"sx": {"ref": "seqscopex-toy", "expansion": 2.5}, "plain": "toy-single"}})
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "links-one")
    ds = open_dataset("sx")
    assert ds.expansion == 2.5 and "runbook.yaml" in ds.expansion_info["source"]
    assert ds.tissue == "spleen" and ds.organism == "mouse"
    assert open_dataset("plain").expansion == 1.0
    # opened by its id inside the Runbook, the Alias's settings still apply
    assert open_dataset("seqscopex-toy").expansion == 2.5
    # the writer keeps the documented order, top level and inside an Alias
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    keys = list(meta)
    assert keys.index("datasets") < keys.index("organism") < keys.index("tissue") < keys.index("names")
    assert list(meta["datasets"]["sx"]) == ["ref", "expansion"]
    assert not rbmod.check(d).errors


def test_runbook_check_reports_bad_keys(checkout, bucket):
    d = _runbook(checkout, "links-bad", {
        "datasets": {"a": {"ref": "toy-single", "expansion": 0, "colour": "red"}, "b": {"expansion": 2}},
        "organism": {"zz": "mouse"}, "tissue": "kidney",
        "samples": {"a": {"s1": {"organ": ["x", "y"], "basis": "t"}}}})
    msgs = " | ".join(i.message for i in rbmod.check(d).errors)
    for want in ("unknown key(s) colour", "datasets.b: no Dataset reference", "expansion of 'a' must be a number",
                 "organism: 'zz' is not an Alias", "tissue must map", "field 'organ' must be one value"):
        assert want in msgs, want
    # the same Alias set in two places is refused
    d2 = _runbook(checkout, "links-twice", {"datasets": {"a": {"ref": "toy-single", "expansion": 2}},
                                            "expansion": {"a": 3}})
    assert any("also set under datasets.a.expansion" in i.message for i in rbmod.check(d2).errors)
    # a Sample listed twice in runbook.yaml is an error, not a silently lost row
    (d2 / "runbook.yaml").write_text("name: links-twice\ntitle: t\nstatus: draft\ndatasets:\n  m:\n    ref: toy-multi\n"
                                     "    samples:\n      a: {organ: x, basis: t}\n      a: {organ: y, basis: t}\n")
    assert any("duplicate key 'a'" in i.message for i in rbmod.check(d2).errors)


# ---------------------------------------------------------------- Sample sheet (ported test_ms_vetting.py)

def _sheet_runbook(checkout, name, samples, ref="toy-multi"):
    return _runbook(checkout, name, {"datasets": {"m": {"ref": ref, "samples": samples}}})


def test_sheet_registry_and_yaml(checkout, bucket, monkeypatch, tmp_path):
    """Ported test_registry_and_yaml: the sheet's keys match the multi-catalog's Samples; a renamed Sample, an
    n_samples that disagrees with the listed Samples, and a value that is not one value are refused (exit 4)."""
    samples = {"a": {"organ": "lung", "preservation": "FFPE", "tumor": True, "basis": "t"},
               "b": {"organ": "node", "preservation": "FFPE", "tumor": False, "basis": "t"}}
    _sheet_runbook(checkout, "sheet-one", samples)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "sheet-one")
    ds = open_dataset("m", sample="a")
    meta = sample_metadata(ds)
    assert list(meta) == ["a", "b"] and meta["b"] == {"organ": "node", "preservation": "FFPE", "tumor": False,
                                                       "basis": "t"}
    # a renamed Sample (c is not in the multi-catalog) is reported
    _sheet_runbook(checkout, "sheet-one", {"a": samples["a"], "c": samples["b"]})
    with pytest.raises(UserFixableError, match="not a Sample of m: c"):
        sample_metadata(open_dataset("m", sample="a"))
    # n_samples disagreeing with the listed block refuses
    mc = bucket["multi"] / "multi-catalog.yaml"
    root = yaml.safe_load(mc.read_text())
    mc.write_text(yaml.safe_dump(dict(root, n_samples=3)))
    local = open_dataset(str(bucket["multi"]), sample="a")
    with pytest.raises(UserFixableError, match="n_samples 3"):
        D.sheet_samples(local)
    mc.write_text(yaml.safe_dump(root))
    # one value per field (a list is refused), from a TSV too; a Sample may be named by its Dataset id
    tsv = tmp_path / "sheet.tsv"
    tsv.write_text("sample\torgan\tbasis\ntoy-multi-a\tlung\tuser\nb\tnode\tuser\n")
    assert sample_metadata(open_dataset(str(bucket["multi"]), sample="b"), sheet=tsv) == {
        "a": {"organ": "lung", "basis": "user"}, "b": {"organ": "node", "basis": "user"}}
    _sheet_runbook(checkout, "sheet-one", {"a": {"organ": ["lung"], "basis": "t"}})
    with pytest.raises(UserFixableError, match="one value"):
        sample_metadata(open_dataset("m", sample="a"))


def test_sheet_group_field_patient(checkout, bucket, monkeypatch):
    """Ported test_scope_unit_patient: a one-organ cohort groups by patient; the organ field gives one group; a
    group field some Sample lacks asks the user (exit 3) with the fields every Sample has."""
    _sheet_runbook(checkout, "sheet-two", {k: {"organ": "lung", "patient": f"P{k}", "basis": "Sample names"}
                                           for k in ("a", "b")})
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "sheet-two")
    ds = open_dataset("m", sample="a")
    assert set(sample_groups(ds, "organ").values()) == {"lung"}
    assert sample_groups(ds, "patient") == {"a": "Pa", "b": "Pb"}
    with pytest.raises(AmbiguousError) as e:
        sample_groups(ds, "tumor")
    assert e.value.choices == ["organ", "patient"]
    # TODO counts as missing; a Sample absent from the sheet lacks every field
    _sheet_runbook(checkout, "sheet-two", {"a": {"organ": "lung", "patient": "TODO", "basis": "draft"},
                                           "b": {"organ": "lung", "patient": "P2", "basis": "draft"}})
    with pytest.raises(AmbiguousError, match="'patient' is missing for Sample\\(s\\) a"):
        sample_metadata(open_dataset("m", sample="a"), require="patient")
    _sheet_runbook(checkout, "sheet-two", {"a": {"organ": "lung", "basis": "draft"}})
    # no field shared by every Sample: nothing to choose from, so exit 4 (fill in the sheet), not exit 3
    with pytest.raises(UserFixableError, match="no field is given for every Sample"):
        sample_metadata(open_dataset("m", sample="a"), require=["organ"])


def test_sheet_resolution(checkout, bucket, monkeypatch, tmp_path, caplog):
    """Ported test_dataset_resolution: an explicit TSV > the runbook.yaml sheet > none; nothing to read with a
    required field exits 4; a Sample given twice (key and id, or two TSV rows) exits 4."""
    ds = open_dataset("toy-multi", sample="a")                   # no Runbook, no TSV
    assert sample_metadata(ds) == {}
    with pytest.raises(UserFixableError, match="no Sample sheet"):
        sample_metadata(ds, require="organ")
    _sheet_runbook(checkout, "sheet-three", {"a": {"organ": "lung", "basis": "rb"}, "b": {"organ": "node"}})
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "sheet-three")
    rb = open_dataset("m", sample="a")
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        assert sample_metadata(rb)["a"]["basis"] == "rb"
    assert "no basis for Sample(s) b" in caplog.text
    tsv = tmp_path / "s.tsv"
    tsv.write_text("sample\torgan\tbasis\na\tkidney\ttsv\nb\tkidney\ttsv\n")
    assert sample_groups(rb, "organ", sheet=tsv) == {"a": "kidney", "b": "kidney"}       # the TSV wins
    tsv.write_text("sample\torgan\tbasis\na\tkidney\ttsv\ntoy-multi-a\tlung\ttsv\n")
    with pytest.raises(UserFixableError, match="more than once: a"):
        sample_metadata(rb, sheet=tsv)
    tsv.write_text("sample\torgan\tbasis\nb\tkidney\ttsv\nb\tlung\ttsv\n")
    with pytest.raises(UserFixableError, match="more than once: b"):
        sample_metadata(rb, sheet=tsv)
    with pytest.raises(UserFixableError, match="not found"):
        sample_metadata(rb, sheet=tmp_path / "missing.tsv")
    # a Sample opened by its own Dataset id is checked against the whole multi-catalog
    one = open_dataset("toy-multi-b")
    assert D.sheet_samples(one)[0] == ["a", "b"]
    (tmp_path / "ok.tsv").write_text("sample\tcondition\tbasis\na\tdisease\tt\nb\tcontrol\tt\n")
    assert sample_groups(one, "condition", sheet=tmp_path / "ok.tsv") == {"a": "disease", "b": "control"}
