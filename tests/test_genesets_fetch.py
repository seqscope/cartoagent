"""MSigDB gene-set download (cartoagent.genesets_fetch, `cartoagent genesets fetch msigdb`) and `genesets ora` reading
the downloaded files unchanged. Offline: a local HTTP server stands in for the MSigDB release folders.

The one network test downloads a small real collection; it is opt-in (CARTOAGENT_NETWORK_TESTS=1)."""

import functools
import http.server
import json
import os
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import genesets_fetch as F, genestats as G
from cartoagent.errors import UserFixableError

PANEL = [f"G{i:02d}" for i in range(40)]
HALLMARK = ("HALLMARK_UP\thttps://www.gsea-msigdb.org/gsea/msigdb/human/geneset/HALLMARK_UP\t"
            + "\t".join(PANEL[:6]) + "\n"
            "HALLMARK_NULL\thttps://www.gsea-msigdb.org/gsea/msigdb/human/geneset/HALLMARK_NULL\t"
            + "\t".join(PANEL[14:24]) + "\n")
REACTOME = "REACTOME_DOWN\turl\t" + "\t".join(PANEL[30:36]) + "\n"


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        self.server.requests.append(self.path)
        return super().do_GET()


@pytest.fixture
def server(tmp_path):
    """A local MSigDB stand-in: <root>/2026.2.Hs/{h.all,c2.cp.reactome}, <root>/2026.2.Mm/mh.all and a GMT that is
    really an HTML page. Yields (base URL, list of requested paths)."""
    root = tmp_path / "www"
    hs = root / "2026.2.Hs"
    hs.mkdir(parents=True)
    (hs / "h.all.v2026.2.Hs.symbols.gmt").write_text(HALLMARK)
    (hs / "c2.cp.reactome.v2026.2.Hs.symbols.gmt").write_text(REACTOME)
    (hs / "c8.all.v2026.2.Hs.symbols.gmt").write_text("<html><body>error</body></html>\n")
    mm = root / "2026.2.Mm"
    mm.mkdir()
    (mm / "mh.all.v2026.2.Mm.symbols.gmt").write_text(HALLMARK)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Handler, directory=str(root)))
    httpd.requests = []
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", httpd.requests
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


# ---------------------------------------------------------------- names

def test_version_and_collection_names():
    assert F.version_id("2026.2", "human") == "2026.2.Hs"
    assert F.version_id("2026.2.Mm", "mouse") == "2026.2.Mm"
    assert F.version_id("7.5.1", "human") == "7.5.1"
    for rel, sp in (("2026.2.Mm", "human"), ("7.5.1", "mouse"), ("latest", "human"), ("2021.1", "human")):
        with pytest.raises(UserFixableError):
            F.version_id(rel, sp)
    assert F.collection_stem("H", "human") == "h.all"
    assert F.collection_stem("C2:CP:REACTOME", "human") == "c2.cp.reactome"
    assert F.collection_stem("c5:go:bp", "human") == "c5.go.bp"
    assert F.collection_stem("C8", "human") == "c8.all"
    assert F.collection_stem("ALL", "human") == "msigdb"
    assert F.collection_stem("c2.cp.wikipathways", "human") == "c2.cp.wikipathways"
    assert F.collection_stem("MH", "mouse") == "mh.all" and F.collection_stem("M5:GO:BP", "mouse") == "m5.go.bp"
    with pytest.raises(UserFixableError, match="mouse collections"):
        F.collection_stem("C2:CP:REACTOME", "mouse")
    with pytest.raises(UserFixableError, match="--species mouse"):
        F.collection_stem("MH", "human")
    assert F.file_url(F.BASE_URL, "2026.2.Hs", F.file_name("h.all", "2026.2.Hs")) == (
        "https://data.broadinstitute.org/gsea-msigdb/msigdb/release/2026.2.Hs/h.all.v2026.2.Hs.symbols.gmt")
    with pytest.raises(UserFixableError, match="https"):
        F.check_base("http://example.org/msigdb")


def test_licence_note_names_the_terms_page():
    assert F.LICENCE_URL in F.LICENCE_NOTE and "Creative Commons Attribution 4.0" in F.LICENCE_NOTE
    assert "check the current terms" in F.LICENCE_NOTE and "KEGG" in F.LICENCE_NOTE


# ---------------------------------------------------------------- the command

def _fetch(run_json, base, out, *extra, collections="H,C2:CP:REACTOME", species="human"):
    return run_json("genesets", "fetch", "msigdb", "--release", "2026.2", "--collections", collections,
                    "--species", species, "--base-url", base, "-o", str(out), *extra)


def test_fetch_writes_gmt_manifest_provenance_and_licence(env, server, run_json):
    base, requests = server
    out = env / "ref" / "msigdb"
    code, js = _fetch(run_json, base, out)
    assert code == 0, js
    r = js["result"]
    assert r["release"] == "2026.2.Hs" and [f["status"] for f in r["files"]] == ["downloaded", "downloaded"]
    h = out / "h.all.v2026.2.Hs.symbols.gmt"
    assert h.read_text() == HALLMARK                                       # unchanged bytes
    man = json.loads((out / F.MANIFEST).read_text())
    rec = man["files"][h.name]
    assert rec["sha256"] == F.sha256(h) and rec["n_sets"] == 2 and rec["release"] == "2026.2.Hs"
    assert rec["url"] == f"{base}/2026.2.Hs/{h.name}" and rec["collection"] == "H"
    assert man["licence"] == F.LICENCE_NOTE and r["licence"] == F.LICENCE_NOTE
    prov = json.loads((out / "msigdb.fetch.provenance.json").read_text())
    assert prov["inputs"]["release"] == "2026.2.Hs" and prov["notes"]["licence_url"] == F.LICENCE_URL
    assert prov["notes"]["files"][h.name]["sha256"] == rec["sha256"]
    assert len(requests) == 2
    assert (env / "cache" / "msigdb" / "2026.2.Hs" / h.name).is_file()        # cached under CARTOAGENT_CACHE

    # present with a matching sha256: no download
    code, js = _fetch(run_json, base, out)
    assert code == 0 and {f["status"] for f in js["result"]["files"]} == {"present"} and len(requests) == 2
    # removed or edited in --out: copied back from the cache, still no download
    h.unlink()
    (out / "c2.cp.reactome.v2026.2.Hs.symbols.gmt").write_text("EDITED\td\tG01\n")
    code, js = _fetch(run_json, base, out)
    assert code == 0 and {f["status"] for f in js["result"]["files"]} == {"cache"} and len(requests) == 2
    assert h.read_text() == HALLMARK
    # another folder reuses the cache; --refresh downloads again
    code, js = _fetch(run_json, base, env / "other", collections="H")
    assert code == 0 and js["result"]["files"][0]["status"] == "cache" and len(requests) == 2
    code, js = _fetch(run_json, base, out, "--refresh", collections="H")
    assert code == 0 and js["result"]["files"][0]["status"] == "downloaded" and len(requests) == 3
    assert set(json.loads((out / F.MANIFEST).read_text())["files"]) == {
        h.name, "c2.cp.reactome.v2026.2.Hs.symbols.gmt"}                     # earlier rows kept


def test_fetch_mouse_offline_and_errors(env, server, run_json, monkeypatch):
    base, requests = server
    code, js = _fetch(run_json, base, env / "mm", collections="MH", species="mouse")
    assert code == 0 and Path(js["result"]["files"][0]["file"]).name == "mh.all.v2026.2.Mm.symbols.gmt"
    code, js = _fetch(run_json, base, env / "x", collections="C5:GO:BP")
    assert code == 4 and "HTTP 404" in js["message"]
    code, js = _fetch(run_json, base, env / "x", collections="C8")
    assert code == 5 and "not a GMT line" in js["message"]
    assert not (env / "x" / "c8.all.v2026.2.Hs.symbols.gmt").exists()
    code, js = _fetch(run_json, base, env / "x", collections="C2:CP:REACTOME", species="mouse")
    assert code == 4 and "mouse collections" in js["message"]
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    n = len(requests)
    code, js = _fetch(run_json, base, env / "y", collections="C2:CP:REACTOME")
    assert code == 4 and "not cached" in js["message"] and len(requests) == n
    code, js = _fetch(run_json, base, env / "y", collections="MH", species="mouse")
    assert code == 0 and js["result"]["files"][0]["status"] == "cache"


def test_fetch_dry_run_downloads_nothing(env, server, run_json):
    base, requests = server
    code, js = run_json("--dry-run", "genesets", "fetch", "msigdb", "--release", "2026.2", "--collections", "H",
                        "--species", "human", "--base-url", base, "-o", str(env / "d"))
    assert code == 0 and js["result"]["files"][0]["status"] == "would download"
    assert not requests and not (env / "d").exists()


def _stats_table(path):
    rng = np.random.default_rng(0)
    z = rng.normal(0, 1, len(PANEL))
    z[:8] = 6 + np.arange(8)
    z[30:36] = -6 - np.arange(6)
    pd.DataFrame({"gene": PANEL, "z": z}).to_csv(path, sep="\t", index=False)
    return path


def test_ora_reads_fetched_files_unchanged_and_names_their_source(env, server, run_json):
    base, _ = server
    out = env / "msig"
    assert _fetch(run_json, base, out)[0] == 0
    h = out / "h.all.v2026.2.Hs.symbols.gmt"
    re_ = out / "c2.cp.reactome.v2026.2.Hs.symbols.gmt"
    assert G.read_gene_sets(h) == {"HALLMARK_UP": PANEL[:6], "HALLMARK_NULL": PANEL[14:24]}
    st = _stats_table(env / "stats.tsv")
    res = env / "res" / "o"
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--top", "8", "--sets", str(h),
                        "--sets", str(re_), "-o", str(res))
    assert code == 0, js
    t = pd.read_csv(f"{res}.ora.tsv", sep="\t")
    up = t[t["direction"] == "up"].set_index("set")
    assert up.loc["HALLMARK_UP", "overlap"] == 6 and up.loc["HALLMARK_UP", "collection"] == h.stem
    assert t[t["direction"] == "down"].iloc[0]["set"] == "REACTOME_DOWN"
    src = js["result"]["set_sources"][str(h)]
    assert src["release"] == "2026.2.Hs" and src["sha256"] == F.sha256(h) and src["modified"] is False
    prov = json.loads(Path(f"{res}.ora.provenance.json").read_text())
    assert prov["inputs"]["set_sources"][str(re_)]["collection"] == "C2:CP:REACTOME"
    assert prov["notes"]["licence"] == F.LICENCE_NOTE
    # an edited file is flagged; a user's own file has no source
    h.write_text(HALLMARK + "EXTRA\td\tG01\tG02\n")
    assert G.gene_set_source(h)["modified"] is True
    own = env / "own.gmt"
    own.write_text(REACTOME)
    assert G.gene_set_source(own) == {}
    code, js = run_json("genesets", "ora", str(st), "--score-col", "z", "--top", "8", "--sets", str(own),
                        "-o", str(res) + "2")
    assert code == 0 and js["result"]["set_sources"] == {}
    assert json.loads(Path(f"{res}2.ora.provenance.json").read_text())["notes"] is None


# ---------------------------------------------------------------- opt-in network test

@pytest.mark.network
@pytest.mark.skipif(os.environ.get("CARTOAGENT_NETWORK_TESTS") != "1",
                    reason="network test: set CARTOAGENT_NETWORK_TESTS=1 to run")
def test_network_msigdb_hallmark(tmp_path, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_OFFLINE", raising=False)
    recs = F.fetch(os.environ.get("CARTOAGENT_TEST_MSIGDB", "2024.1"), "H", "human", tmp_path / "out",
                   cache=tmp_path / "cache")
    sets = G.read_gene_sets(recs[0]["file"])
    assert len(sets) == 50 and "HALLMARK_HYPOXIA" in sets and recs[0]["sha256"]
