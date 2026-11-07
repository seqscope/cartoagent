"""Offline end-to-end chains: several cartoagent commands run one after another on toy Catalogs, each reading
what the previous one wrote. Nothing external runs: the molecule / hexagon / boundary loaders are patched
(tests/helpers, which also hold the shared builders: the synthetic tissue Sample, the served s3:// Catalog and the
`sc mex` toy Catalog), punkst and pmpoint are fakes behind tools.run, the annotator and the Verifier are written
answers (agent mode, no API key), no Rscript and no browser start; node checks the rendered browser script when
installed.

Each test is one chain that a user session would run:
- Names: `names approve`, then `composition` and `plot composition --names` (legend names change);
- CartoScope: `roi from-cells`, then `cartoscope stage`, then `cartoscope script review-session` (node --check);
- Annotation: `annotate evidence`, an agent's annotations JSON, `annotate apply --names-out`,
  `annotate verify` (a fake verifier), `annotate view build`;
- Tissue domains: `fit prep`, `fit lda` (fake punkst), `tissue-domains run` with mocked residue fits,
  `tissue-domains figures`;
- Cells: `sc mex`, then `de cells --methods wilcox`.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from helpers import singlecell as SX, tissue as TP
from helpers.cartoscope import S3_CATALOG, bucket, script_cfg  # noqa: F401  (bucket: a fixture)
from helpers.catalogs import make_single, model_genes, write_model_tables, write_table
from helpers.frames import fake_boundaries, fake_cells, fake_molecules, patch_loaders

from cartoagent import labels as L, molecules as M, names as N, plotting as P, tools
from cartoagent.tissue import peel as PEEL


@pytest.fixture
def env(checkout, tmp_path, monkeypatch):
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


def _legends(monkeypatch):
    seen = []
    orig = P.place_legends

    def spy(fig, specs, *a, **kw):
        seen.extend(specs)
        return orig(fig, specs, *a, **kw)
    monkeypatch.setattr(P, "place_legends", spy)
    return seen


def _labels(seen, layer):
    return [lab for spec in seen if spec["title"] == layer for lab, _ in spec["entries"]]


# ---------------------------------------------------------------- names approve -> plot composition --names

def test_names_approve_then_plot_composition(env, checkout, run_json, monkeypatch):
    cat = make_single(env / "data" / "single")
    assert run_json("runbook", "new", "e2e-names")[0] == 0
    rb = checkout.parent / "ws" / "personal" / "e2e-names"
    table = rb / "names" / "kid.t12-f3.tsv"
    table.parent.mkdir(exist_ok=True)
    write_table(table, ["K", "name", "status", "evidence_top_genes", "evidence_source", "note"],
                [[0, "Podocyte", "approved", "NPHS1", "published", ""],
                 [1, "Thick ascending limb", "draft", "UMOD", "published", ""],
                 [2, "Proximal tubule", "draft", "LRP2", "published", ""]])
    meta = yaml.safe_load((rb / "runbook.yaml").read_text())
    meta["datasets"] = {"kid": str(cat)}
    meta["names"] = {"kid": {"t12-f3": "names/kid.t12-f3.tsv"}}
    (rb / "runbook.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))

    patch_loaders(monkeypatch, molecules=fake_molecules(400, layers={"t12-f3": 3}, seed=3))
    out = rb / "results" / "toy"
    code, res = run_json("composition", "-d", "kid", "--runbook", "e2e-names", "-m", "t12-f3", "--layers", "t12-f3",
                         "-o", str(out))
    assert code == 0, res
    comp = Path(res["result"]["outputs"][0])
    assert res["names"]["kid"]["t12-f3"]["source_counts"]["runbook"] == 1          # only K 0 is approved
    seen = _legends(monkeypatch)
    names_arg = f"t12-f3:{table}"

    def plot(prefix):
        seen.clear()
        code, res = run_json("plot", "composition", str(comp), "--names", names_arg, "-o", str(out) + prefix)
        assert code == 0, res
        return _labels(seen, "t12-f3")

    before = plot(".before")
    assert "0:Podocyte" in before and "1:Thick ascending limb" not in before          # a draft row is not applied

    code, res = run_json("names", "approve", str(table), "--k", "1", "--by", "Dr Tester", "--note", "UMOD high")
    assert code == 0, res
    after = plot(".after")
    assert "1:Thick ascending limb" in after and "2:Proximal tubule" not in after   # K 1 only, K 2 still draft
    assert [lab for lab in before if not lab.startswith("1:")] == [lab for lab in after if not lab.startswith("1:")]

    # the Runbook names reach a fresh table too: no --names needed once the row is approved
    code, res = run_json("composition", "-d", "kid", "--runbook", "e2e-names", "-m", "t12-f3", "--layers", "t12-f3",
                         "-o", str(out) + ".2")
    assert code == 0, res
    assert res["names"]["kid"]["t12-f3"]["source_counts"]["runbook"] == 2
    tab = pd.read_csv(res["result"]["outputs"][0], sep="\t")
    assert set(tab.loc[tab["K"] == 1, "name"]) == {"Thick ascending limb"}
    seen.clear()
    code, res = run_json("plot", "composition", res["result"]["outputs"][0], "-o", str(out) + ".fresh")
    assert code == 0, res
    assert "1:Thick ascending limb" in _labels(seen, "t12-f3") and res["result"].get("names_note") is None


# ---------------------------------------------------------------- roi from-cells -> cartoscope stage -> review-session

def _node_check(*paths):
    node = shutil.which("node")
    if node is None:
        return False
    for path in paths:
        r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, f"{path}: {r.stderr}"
    return True


def test_cells_to_cartoscope_review_session(bucket, tmp_path, monkeypatch, run_json):
    monkeypatch.chdir(tmp_path)
    cells = fake_cells(n=40, K=3, bbox=(0, 0, 100, 50), seed=11, cell_model="seg")
    patch_loaders(monkeypatch, boundaries=fake_boundaries(cells=cells, side=3.0, cell_model="seg"))
    out = tmp_path / "out" / "k1"
    code, res = run_json("roi", "from-cells", S3_CATALOG, "--bbox", "0,0,100,50", "--cell-model", "seg",
                         "--factors", "1", "-o", str(out))
    assert code == 0, res
    expect = sorted(f"XR_{c}" for c in cells.loc[cells["K"] == 1, "cell_id"])
    assert sorted(f"XR_{r['cell_id']}" for r in res["result"]["rois"]) == expect

    code, res = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", f"{out}.rois.geojson", "--group", "k1",
                         "--playwright", "e2e", "-o", str(tmp_path / "stage"))
    assert code == 0, res
    stage = Path(".playwright-mcp") / "e2e"
    man = json.loads((stage / "manifest.json").read_text())
    assert sorted(r["title"] for r in man["rois"]) == [f"k1/{t}" for t in expect]
    assert man["catalog_id"] == "toy-single"
    per_roi = sorted(p.name for p in (stage / "per_roi").glob("*.geojson"))
    assert len(per_roi) == len(expect)

    script = stage / "session.js"
    code, res = run_json("cartoscope", "script", "review-session", "-d", S3_CATALOG, "--rois", str(stage),
                         "--layers-under", "bg:dapi", "--layers-under", "factor:seg,mode=CELLS",
                         "--genes-over", "Podo=NPHS1:#007fff", "--first-roi", expect[0], "-o", str(script))
    assert code == 0, res
    cfg = script_cfg(script.read_text())
    assert cfg["catalogId"] == "toy-single" and cfg["firstRoi"] == f"k1/{expect[0]}"
    assert cfg["roiFiles"] == per_roi and cfg["roiDir"] == str(stage / "per_roi")
    assert "Save and share" not in script.read_text()                     # never saves a Bookmark
    _node_check(script, *sorted((stage / "js").glob("*.js")))


# ---------------------------------------------------------------- annotate evidence -> apply -> verify -> view

def _agent_answer(evi):
    """What the Claude Code agent writes after reading OUT.prompt.md: one annotation per usable factor."""
    anns = []
    for p in evi["profiles"]:
        if p["factor"] not in evi["usable"]:
            continue
        label = f"Type {p['factor']}"
        anns.append({"factor": p["factor"], "label": label, "alias": label.replace(" ", ""), "kind": "cell_type",
                     "compartment": "epithelial", "confidence": "high", "key_genes": p["marker_genes"][:3],
                     "alternatives": [], "rationale": "markers " + ",".join(p["marker_genes"][:3]),
                     "in_candidate_set": False})
    return {"dataset_summary": "toy kidney", "annotations": anns}


def _verifier_answer(out, corrected):
    """A fake Verifier: upholds every annotation except `corrected`, which it calls technical noise."""
    anns = {a["factor"]: a for a in json.loads(Path(f"{out}.annotations.json").read_text())["annotations"]}
    man = json.loads(Path(f"{out}.verify.manifest.json").read_text())
    for name, ids in man["batches"].items():
        reviews = []
        for f in ids:
            a = anns[f]
            r = {"factor": f, "upheld": True, "issue": "", "verdict": "RELIABLE-PROGRAM", "unit": "CELL-IDENTITY",
                 "corrected_label": a["label"], "corrected_alias": a["alias"], "corrected_second_best": "",
                 "evidence": f"territory of {f}"}
            if f == corrected:
                r.update(upheld=False, issue="no territory", verdict="NOISE", unit="TECHNICAL",
                         corrected_label=f"Noise {f}", corrected_alias=f"Noise{f}")
            reviews.append(r)
        Path(f"{out}.{name}.review.json").write_text(json.dumps({"reviews": reviews, "summary": "ok"}))
    return man


def test_annotation_chain_agent_mode(env, run_json):
    tools.configure()
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    out = env / "res" / "f6"
    code, res = run_json("annotate", "evidence", str(folder), "-l", "t12-f6", "--organism", "human",
                         "--tissue", "kidney", "--context-region", "none", "-o", str(out))
    assert code == 0, res
    assert res["result"]["n_usable"] == 6 and Path(f"{out}.prompt.md").is_file()
    evi = json.loads(Path(f"{out}.evidence.json").read_text())

    # the agent's answer, then apply: DRAFT rows in a Names table and a first pass in its Labels store
    Path(f"{out}.annotations.json").write_text(json.dumps(_agent_answer(evi)))
    table = env / "names" / "toy.t12-f6.tsv"
    code, res = run_json("annotate", "apply", f"{out}.annotations.json", "--names-out", str(table),
                         "--annotator", "Claude Code agent")
    assert code == 0, res
    assert res["result"]["issues"]["error"] == 0 and res["result"]["names_out"]["added"] == list(range(6))
    df = N.read_table(table)
    assert set(df["status"]) == {"draft"} and df.loc[3, "name"] == "Type 3"
    store = N.store_path(table)
    assert L.current(L.load(store)) == {str(k): f"Type {k}" for k in range(6)}

    # verify (agent mode): prompts and a manifest, a fake Verifier's answers, then the merge
    code, res = run_json("annotate", "verify", str(out), "--batch", "0")
    assert code == 0, res
    assert res["result"]["mode"] == "agent"
    _verifier_answer(out, corrected="3")
    code, res = run_json("annotate", "verify", str(out), "--merge")
    assert code == 0, res
    assert res["result"]["n_corrected"] == 1
    verdicts = pd.read_csv(f"{out}.verdicts.tsv", sep="\t", dtype=str, keep_default_na=False).set_index("K")
    assert (verdicts.loc["3", "verdict"], verdicts.loc["3", "label"]) == ("NOISE", "Noise 3")
    assert verdicts.loc["3", "proposed_label"] == "Type 3"
    assert N.read_table(table).loc[3, "status"] == "draft"          # verify never approves a name

    # the review page: the corrected factor leads the queue, the store's history reaches its card
    view = env / "view"
    code, res = run_json("annotate", "view", "build", str(store), "--evidence", str(out), "-o", str(view))
    assert code == 0, res
    html = Path(res["result"]["page"]).read_text(encoding="utf-8")
    data = json.loads(re.search(r'<script type="application/json" id="view-data">(.*?)</script>', html, re.S)[1])
    assert data["factors"][0]["K"] == "3" and data["factors"][0]["tier"] == 0
    assert data["factors"][0]["label"] == "Noise 3"
    f1 = next(f for f in data["factors"] if f["K"] == "1")
    assert f1["store"]["label"] == "Type 1" and f1["store"]["history"][0]["by"] == "Claude Code agent"
    assert not re.findall(r"<script[^>]+src=", html)                  # self-contained


# ---------------------------------------------------------------- fit prep -> fit lda -> tissue-domains run -> figures

FINE = "t18-f26"                       # a K = 26 program model on 18 um hexagons, as the synthetic Sample's `fine`


@pytest.fixture(autouse=True)
def _restore_logging():
    """`run_json` points the root logger at pytest's capture stream; put the handlers back after each test."""
    import logging
    root = logging.getLogger()
    keep = (list(root.handlers), root.level)
    yield
    root.handlers[:] = keep[0]
    root.setLevel(keep[1])


def _synthetic_catalog(folder, monkeypatch, seed=11):
    """A toy Catalog that serves test_tissue_pipeline's synthetic Sample (one Tissue section) through the patched
    loaders: hexagon PMTiles of model FINE at the design's centres (theta = the fine programs) and a genes_all export
    with every hexagon's molecules at its centre. Returns the design and a coordinate -> design row lookup."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(seed)
    S = TP.section_design(rng)
    lam = S["base"][S["tis"]] * S["jit"][S["blk"]] * 50
    st = S["strip"] >= 0
    lam[st] = 0.4 * lam[st] + 0.6 * S["strip_p"][S["strip"][st]] * 50
    cnt = rng.poisson(lam)
    n, KF = len(S["x"]), TP.KF
    Pm = np.full((n, KF), 0.25 / (KF - 1))
    Pm[np.arange(n), S["tis"]] = 0.75
    Pm[st] = 0.1 / (KF - 2)
    Pm[st, S["tis"][st]] = 0.3
    Pm[np.flatnonzero(st), 24 + S["strip"][st]] = 0.6
    genes = [f"g{g}" for g in range(TP.F)]

    folder = make_single(folder)
    write_model_tables(folder, FINE, K=KF, genes=genes, seed=0, manual_alias=False)
    mass = ((Pm / Pm.sum(1, keepdims=True)) * cnt.sum(1)[:, None]).sum(0)
    B = np.vstack([S["base"], S["strip_p"]]).T * mass[None, :]
    pd.DataFrame(B, index=pd.Index(genes, name="Feature"), columns=[str(k) for k in range(KF)]).to_csv(
        folder / f"{FINE}-model.tsv", sep="\t", float_format="%.4f")
    cat = yaml.safe_load((folder / "catalog.yaml").read_text())
    entry = next(f for f in cat["assets"]["factors"] if f["id"] == FINE)
    entry["pmtiles"] = {"hex": f"{FINE}.pmtiles"}
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    (folder / f"{FINE}.pmtiles").write_bytes(b"")

    hexes = pd.DataFrame({"roi": "all", "x": S["x"], "y": S["y"], "topK": Pm.argmax(1), "topP": Pm.max(1)})
    for k in range(KF):
        hexes[k] = Pm[:, k]
    hexes.attrs.update({"model": FINE, "source": "fake"})
    rows, cols = np.nonzero(cnt)
    export = folder.parent / "export" / "genes_all.tsv"
    export.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"#X": S["x"][rows].round(4), "Y": S["y"][rows].round(4), "feature": np.array(genes)[cols],
                  "count": cnt[rows, cols]}).to_csv(export, sep="\t", index=False)
    patch_loaders(monkeypatch, hexes=hexes)
    monkeypatch.setattr(M, "export_genes_all", lambda ds, region=None, bbox=None, refresh=False, decode_ids=None:
                        str(export)[:-4])
    tree = cKDTree(np.column_stack([S["x"], S["y"]]))

    def row_of(x, y):
        return tree.query(np.column_stack([x, y]))[1]
    return folder, S, cnt, row_of


def _hex_rows(path):
    rows = [line.split("\t", 3)[:3] for line in open(path)]
    return [r[0] for r in rows], np.array([[float(r[1]), float(r[2])] for r in rows])


def _write_fit(prefix, keys, xy, labels, k, model=None):
    with open(f"{prefix}.results.tsv", "w") as fh:
        fh.write("#random_key\tx\ty\t" + "\t".join(map(str, range(k))) + "\n")
        for key, (x, y), lab in zip(keys, xy, labels):
            q = np.full(k, 0.01)
            q[lab % k] = 0.77
            fh.write(f"{key}\t{x:.4f}\t{y:.4f}\t" + "\t".join(f"{v:.3f}" for v in q) + "\n")
    if model is not None:
        model.to_csv(f"{prefix}.model.tsv", sep="\t", float_format="%.4f")


class FakePunkst:
    """tools.run for `punkst topic-model` (the seed fits of `fit lda`): every hexagon gets its design block label,
    with 2 % label noise per seed, and the model matrix is the design's tissue profiles."""

    def __init__(self, S, row_of, genes):
        self.S, self.row_of, self.calls = S, row_of, []
        self.model = pd.DataFrame(S["base"].T * 1000.0, index=pd.Index(genes, name="Feature"))

    def __call__(self, cmd, stdout=None, **kw):
        cmd = [str(c) for c in cmd]
        assert cmd[:2] == ["punkst", "topic-model"], cmd
        self.calls.append(cmd)
        arg = {cmd[i]: cmd[i + 1] for i in range(2, len(cmd) - 1) if cmd[i].startswith("--")}
        k, seed = int(arg["--n-topics"]), int(arg["--seed"])
        keys, xy = _hex_rows(arg["--in-data"])
        lab = self.S["lab"][self.row_of(xy[:, 0], xy[:, 1])].astype(int)
        rng = np.random.default_rng(seed)
        flip = rng.random(len(lab)) < 0.02
        lab = np.where(flip, rng.integers(0, k, len(lab)), lab)
        self.model.columns = range(self.model.shape[1])
        _write_fit(arg["--out-prefix"], keys, xy, lab, k, self.model.iloc[:, :k])
        if stdout:
            Path(stdout).write_text("fake punkst topic-model\n")


def test_fit_prep_to_tissue_domains_figures(env, tmp_path, monkeypatch, run_json):
    folder, S, cnt, row_of = _synthetic_catalog(env / "data" / "syn", monkeypatch)
    d = env / "td"
    prep = d / "prep"

    # 1. fit prep: Catalog molecules onto the model's hexagon centres, theta and beta from the Catalog
    code, res = run_json("fit", "prep", str(folder), "--model", FINE, "-o", str(prep))
    assert code == 0, res
    r = res["result"]
    assert r["route"] == "hexagon-pmtiles" and r["n_hexagons"] == len(S["x"])
    assert r["molecules_assigned"] == int(cnt.sum()) and r["molecules_unassigned"] == 0
    for f in ("hex.txt", "hex.json", "hex.feature.stats.tsv", f"{FINE}.results.tsv", f"{FINE}.model.tsv"):
        assert (prep / f).is_file(), f

    # 2. fit lda: three K = 24 seed fits on the prep (punkst faked)
    fake = FakePunkst(S, row_of, [f"g{g}" for g in range(TP.F)])
    monkeypatch.setattr(tools, "run", fake)
    code, res = run_json("fit", "lda", str(prep), "--k", "24", "--seeds", "1,2,3", "--n-epochs", "2")
    assert code == 0, res
    assert len(fake.calls) == 3 and all((prep / f"k24_s{s}.results.tsv").is_file() for s in (1, 2, 3))

    # 3. tissue-domains run on the prep, residue fits mocked (each residue hexagon keeps its block label)
    def residue_fit(hexr, metar, feat, k, sd, prefix):
        keys, xy = _hex_rows(hexr)
        Path(prefix).parent.mkdir(parents=True, exist_ok=True)
        _write_fit(prefix, keys, xy, S["lab"][row_of(xy[:, 0], xy[:, 1])].astype(int), k)
        return f"{prefix}.results.tsv"
    monkeypatch.setattr(PEEL, "make_punkst_fit", lambda *a, **k: residue_fit)
    TP.write_params(d / "params.json")
    cfg = dict(name="syn", out="out", prep="prep", fine=FINE, seeds=[f"prep/k24_s{s}.results.tsv" for s in (1, 2, 3)],
               lattice_um=TP.PITCH, units_per_um=1.0, params=["params.json"], sections="none", thin={"n_null": 2})
    cfg_path = TP.write_cfg(d, cfg)
    code, res = run_json("tissue-domains", "dry-run", cfg_path)
    assert code == 0, res
    code, res = run_json("tissue-domains", "run", cfg_path)
    assert code == 0, res
    assert res["result"]["outcome"] == "complete", res["result"]
    code, res = run_json("tissue-domains", "status", cfg_path)
    assert code == 0 and res["result"]["status"]["home"] == "done", res

    # 4. figures: the overview of the finished run, names from the Catalog marked DRAFT
    code, res = run_json("tissue-domains", "figures", cfg_path, "--dataset", str(folder))
    assert code == 0, res
    out = Path(res["result"]["out_dir"])
    assert out == d / "out" / "figures"
    for f in ("overview.pdf", "overview.png", "overview.caption.md", "overview.message.md", "figures.provenance.json"):
        assert (out / f).stat().st_size > 0, f
    assert set(res["result"]["panels"]) == {"A", "B", "C", "D"}
    a = res["result"]["panels"]["A"]
    assert a["regions"] == 24 and a["coverage"] == 1.0           # one Tissue region per synthetic tissue
    assert res["result"]["names"] == "draft" and FINE in res["result"]["names_from"]
    cap = (out / "overview.caption.md").read_text()
    assert "Program names are draft names" in cap and "v1" not in cap


# ---------------------------------------------------------------- sc mex -> de cells (Wilcoxon)

def _sc_sample(folder, rng, up):
    """One Sample of a toy Multi-sample dataset for `sc mex`: 40 segmented cells (cell model xr, label = index % 2,
    named Podocyte / Tubule by the AI alias) with molecules of genes A-D; in an `up` Sample the label-0 cells carry
    extra molecules of A."""
    cat = SX.make_catalog(folder)
    cells, bnd, mol = [], [], []
    for i in range(40):
        cx, cy, k, cid = 6 + 12 * (i % 8), 5 + 10 * (i // 8), i % 2, f"c{i}"
        cells.append({"x": cx, "y": cy, "cell_id": cid, "topK": k})
        bnd.append({"X": cx, "Y": cy, "Vertices": json.dumps([[cx - 3, cy - 3], [cx + 3, cy - 3], [cx + 3, cy + 3],
                                                              [cx - 3, cy + 3]]), "cell_id": cid, "topK": k})
        genes = list(rng.choice(["A", "B", "C", "D"], int(rng.integers(8, 14)))) + (["A"] * 6 if up and k == 0 else [])
        mol += [(round(cx + rng.uniform(-2, 2), 3), round(cy + rng.uniform(-2, 2), 3), g, 1, cid) for g in genes]
    m = pd.DataFrame(mol, columns=["x", "y", "gene", "count", "cell_id"])
    m["t12-f4-pixel_K1"] = 0
    m["t12-f4-pixel_P1"] = 0.8
    cat.update(mol=m, cells=pd.DataFrame(cells), bnd=pd.DataFrame(bnd))
    return cat


def test_sc_mex_then_de_cells_wilcox(env, tmp_path, monkeypatch, run_json):
    from cartoagent.commands import sc as SCM
    monkeypatch.setattr(SCM, "genes_max_zoom", lambda ds: 18)
    root = tmp_path / "multi"
    rng = np.random.default_rng(5)
    samples = {s: _sc_sample(root / f"toy-multi-{s}", rng, up=s.startswith("b")) for s in ("a1", "a2", "b1", "b2")}
    (root / "multi-catalog.yaml").write_text("id: toy-multi\nsamples:\n" + "".join(
        f"  {s}: toy-multi-{s}/catalog.yaml\n" for s in samples))
    by_dir = {str(c["dir"].resolve()): c for c in samples.values()}

    def run(cmd, stdout=None, check=True, capture=False, cwd=None):
        """punkst export-pmtiles / pmpoint export-polygon served from the Sample's in-memory tables."""
        cmd = [str(c) for c in cmd]
        src = Path(SX.opt(cmd, "--in"))
        cat = by_dir[str(src.parent.resolve())]
        if cmd[:2] == ["punkst", "export-pmtiles"]:
            t = SX.filter_rows(cat["mol"] if src.name == "genes_all.pmtiles" else cat["cells"], cmd)
            out = SX.opt(cmd, "--out")
            Path(f"{out}.tsv").write_text("#" + t.to_csv(sep="\t", index=False, na_rep="NA"))
            Path(f"{out}.index").write_bytes(b"")
        elif cmd[:2] == ["pmpoint", "export-polygon"]:
            cat["bnd"].to_csv(SX.opt(cmd, "--out-tsv"), sep="\t", index=False, na_rep="NA")
        else:
            raise AssertionError(f"unexpected tool call: {cmd}")
    monkeypatch.setattr(tools, "run", run)

    mex = tmp_path / "mex"
    code, res = run_json("sc", "mex", str(root), "--whole", "--cell-model", "xr", "--min-tx", "1", "-o", str(mex))
    assert code == 0, res
    assert [s["sample"] for s in res["result"]["samples"]] == list(samples) and res["result"]["n_cells"] == 160
    for s in samples:
        assert (mex / s / "matrix.mtx.gz").is_file() and (mex / s / "cells.tsv.gz").is_file()

    out = tmp_path / "de" / "podo"
    code, res = run_json("de", "cells", "--mex", str(mex), "--groups", "A:a1,a2;B:b1,b2", "-k", "0",
                         "--methods", "wilcox", "--min-count", "10", "--min-cells-per-sample", "10", "-o", str(out))
    assert code == 0, res
    r = res["result"]
    assert r["contrast"] == "A_vs_B" and r["summary"]["wilcox"]["0"]["top_up"][0] == "A"
    t = pd.read_csv(f"{out}.wilcox.tsv", sep="\t").set_index("gene")
    assert t.loc["A", "log2fc_B_vs_A"] > 0.5 and t.loc["A", "direction"] == "B" and t.loc["A", "fdr"] < 1e-3
    assert t.loc["A", "name"] == "Podocyte"                        # the label name carried by the MEX cells table
    assert t.loc["A", "n_units_A"] == 40 and t.loc["A", "n_units_B"] == 40   # 20 label-0 cells per Sample
    assert Path(f"{out}.de.provenance.json").is_file()
