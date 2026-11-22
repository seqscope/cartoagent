"""Display items (cartoagent.items, `cartoagent figures add | remove | rename | verify | refresh | items`), the
record helper for custom scripts (cartoagent.record), the new record keys (tools.write_provenance), drawing from a
saved data piece (`draw ... --molecules`) and the warnings in `runbook check` and `report check | build`.

Offline and synthetic: a Private Runbook in a fake checkout, a small script that writes a PNG through
cartoagent.record, `plot panel` on it, and the synthetic Catalog of test_cmd_draw with punkst replaced by a fake.
`figures verify` runs the item's rebuild.sh in a subprocess with this cartoagent.
"""

import json
import os
import shlex
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from PIL import Image

from cartoagent import figures as F, items as I, molecules as M, record, tools
from cartoagent.errors import UserFixableError
from test_cmd_draw import BOX, GENES_TSV, cache, fake_tools, synth  # noqa: F401 (fixtures)

SCRIPT = textwrap.dedent('''\
    """Draw a small test image from a TSV of colours (one row per tile)."""
    import sys
    from pathlib import Path

    from PIL import Image

    from cartoagent import record

    tsv, out = sys.argv[1], sys.argv[2]
    rows = [ln.split("\\t") for ln in Path(tsv).read_text().splitlines()[1:] if ln.strip()]
    im = Image.new("RGB", (40, 30), (0, 0, 0))
    for i, (r, g, b) in enumerate(rows):
        for x in range(10 * i, 10 * i + 10):
            for y in range(30):
                im.putpixel((x, y), (int(r), int(g), int(b)))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    record.write(out[:-4], inputs=[tsv], outputs=[out], params={"tiles": len(rows)}, script=__file__)
''')


def cart(run_json, monkeypatch, *args):
    """Run a cartoagent command in-process with sys.argv set to it, as a real run records it."""
    monkeypatch.setattr("sys.argv", ["cartoagent", *args])
    return run_json(*args)


@pytest.fixture
def rb(checkout, run_json):
    code, res = run_json("runbook", "new", "rb-items", "--dataset", "kid=some-dataset-id")
    assert code == 0, res
    from helpers import earlier_layout               # these tests are about items of the earlier layout
    return earlier_layout.make((checkout.parent / "ws" / "personal" / "rb-items").resolve())


@pytest.fixture
def chain(rb, run_json, monkeypatch):
    """colours.tsv (hand-made) -> scripts/make_tile.py (record helper) -> results/tiles/a.png -> plot panel ->
    results/figures/fig.panel.png."""
    (rb / "colours.tsv").write_text("r\tg\tb\n200\t30\t30\n30\t200\t30\n30\t30\t200\n")
    (rb / "scripts").mkdir(exist_ok=True)
    (rb / "scripts" / "make_tile.py").write_text(SCRIPT)
    r = subprocess.run([sys.executable, "scripts/make_tile.py", "colours.tsv", "results/tiles/a.png"], cwd=rb,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    code, res = cart(run_json, monkeypatch, "plot", "panel", str(rb / "results" / "tiles" / "a.png"), "--title",
                     "Tiles", "--um-per-px", "1", "-o", str(rb / "results" / "figures" / "fig"))
    assert code == 0, res
    assert (rb / "results" / "figures" / "fig.panel.png").is_file()
    return rb


def add(run_json, rb, *args):
    return run_json("figures", "add", "--manifest", str(rb), *args)


# ---------------------------------------------------------------- records

def test_write_provenance_new_keys(tmp_path):
    roi = tmp_path / "r.geojson"
    roi.write_text('{"type": "Polygon", "coordinates": [[[0,0],[1,0],[1,1],[0,0]]]}')
    out = tmp_path / "o.png"
    Image.new("RGB", (4, 4)).save(out)
    p = tools.write_provenance(tmp_path / "o", kind="x", inputs={"rois": [{"name": "r", "file": str(roi)}]},
                               outputs=[out], params={})
    rec = json.loads(p.read_text())
    for k in ("cartoagent_version", "git_commit", "argv", "cwd", "time", "inputs", "outputs", "params",
              "external_commands", "notes"):                     # version 1 keys stay
        assert k in rec
    assert rec["record_version"] == tools.RECORD_VERSION and isinstance(rec["code"], dict)
    assert set(rec["tool_versions"]) == set(tools.KNOWN_TOOLS)
    assert rec["python"]["python"] == sys.version.split()[0] and rec["python"]["numpy"] == np.__version__
    assert rec["inputs"]["rois"][0]["sha256"] == tools.sha256_file(roi) and rec["inputs"]["rois"][0]["size"] > 0
    assert rec["output_checksums"] == [{"path": str(out), "sha256": tools.sha256_file(out),
                                        "size": out.stat().st_size}]


def test_code_version_flags_uncommitted_edits(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(git + ["add", "a.py"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "a"], check=True)
    monkeypatch.setattr(tools, "_VERSIONS", {})
    v = tools.code_version(repo)
    assert len(v["commit"]) == 40 and v["uncommitted_edits"] is False and v["changed_files"] == []
    (repo / "a.py").write_text("x = 2\n")
    monkeypatch.setattr(tools, "_VERSIONS", {})
    v = tools.code_version(repo)
    assert v["uncommitted_edits"] is True and v["changed_files"] == ["a.py"]
    # a new file of the package is code that ran; other untracked files (outputs, scratch) are not
    (repo / "cartoagent").mkdir()
    (repo / "cartoagent" / "new.py").write_text("y = 1\n")
    (repo / "notes.txt").write_text("scratch\n")
    monkeypatch.setattr(tools, "_VERSIONS", {})
    assert tools.code_version(repo)["changed_files"] == ["a.py", "cartoagent/new.py"]


def test_record_helper(tmp_path, monkeypatch):
    script = tmp_path / "s.py"
    script.write_text("print(1)\n")
    tsv = tmp_path / "in.tsv"
    tsv.write_text("a\n1\n")
    out = tmp_path / "out.png"
    Image.new("RGB", (3, 3)).save(out)
    monkeypatch.setattr("sys.argv", [str(script), str(tsv), str(out)])
    p = record.write(tmp_path / "out", inputs=[tsv], outputs=[out], params={"k": 1}, script=script)
    rec = json.loads(Path(p).read_text())
    assert rec["argv"] == ["python", str(script.resolve()), str(tsv), str(out)]
    assert rec["script"] == {"path": str(script.resolve()), "sha256": tools.sha256_file(script), "role": "build"}
    assert rec["inputs"]["files"][0]["sha256"] == tools.sha256_file(tsv)
    assert rec["output_checksums"][0]["sha256"] == tools.sha256_file(out) and rec["params"] == {"k": 1}
    with pytest.raises(UserFixableError, match="python -c"):
        record.write(tmp_path / "x", outputs=[out], script="-c")
    with pytest.raises(UserFixableError, match="not written yet"):
        record.write(tmp_path / "x", outputs=[tmp_path / "none.png"], script=script)
    with pytest.raises(UserFixableError, match="role"):
        record.write(tmp_path / "x", outputs=[out], script=script, role="other")


# ---------------------------------------------------------------- the manifest's items list

def test_manifest_items_keep_the_rest(tmp_path):
    m = tmp_path / "figures.yaml"
    m.write_text("# my figures\nfigures:\n  - id: f1  # first\n    kind: main\nitems:\n- name: old\n  image: x.png\n"
                 "# trailing note\npage:\n  width_mm: 100\n")
    F.write_manifest_items(m, [{"name": "a", "image": "results/a.png", "figure": "f1"}, {"name": "b", "image": "b.png"}])
    text = m.read_text()
    assert "# my figures" in text and "# first" in text and "# trailing note" in text and "old" not in text
    assert F.manifest_items(m) == [{"name": "a", "image": "results/a.png", "figure": "f1"},
                                   {"name": "b", "image": "b.png"}]
    assert F.load(m)["page"]["width_mm"] == 100
    new = tmp_path / "sub" / "figures.yaml"
    F.write_manifest_items(new, [{"name": "a", "image": "a.png"}])
    assert F.load(new)["figures"] == [] and F.manifest_items(new)[0]["name"] == "a"


# ---------------------------------------------------------------- add, verify, remove, rename, refresh

def test_add_traces_copies_and_writes_the_bundle(chain, run_json):
    rb = chain
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")
    assert code == 0, res
    folder = rb / "items" / "fig-a"
    item = json.loads((folder / "item.json").read_text())
    assert item["format_version"] == I.FORMAT_VERSION and item["status"] == "unchecked"
    assert [s["command"] for s in item["steps"]] == ["script", "cartoagent plot panel"]
    s1, s2 = item["steps"]
    assert s1["replay"] == "python scripts/make_tile.py inputs/tables/colours.tsv rebuilt/a.png"
    assert s1["script"]["path"] == "scripts/make_tile.py" and (folder / "scripts" / "make_tile.py").is_file()
    assert s2["replay"].startswith("cartoagent plot panel rebuilt/a.png ") and "-o rebuilt/fig" in s2["replay"]
    assert s2["after"] == ["s1"] and item["image"] == {"file": "fig-a.png", "rebuilt": "rebuilt/fig.panel.png"}
    assert {i["path"] for i in item["inputs"]} >= {"inputs/tables/colours.tsv", "scripts/make_tile.py"}
    assert (folder / "fig-a.png").read_bytes() == (rb / "results" / "figures" / "fig.panel.png").read_bytes()
    assert item["outputs"][0]["pixel_sha256"] == I.pixel_digest(folder / "fig-a.png")[0]
    assert item["quick_check"]["ok"] and item["source"]["image"] == "results/figures/fig.panel.png"
    # no machine paths in what the Runbook tracks
    for f in ("item.json", "fig-a.reproduce.md", "rebuild.sh"):
        assert str(rb) not in (folder / f).read_text(), f
    note = (folder / "fig-a.reproduce.md").read_text()
    assert "## To rebuild it, step by step" in note and "Not checked yet" in note and s1["replay"] in note
    sh = (folder / "rebuild.sh").read_text()
    assert s1["replay"] in sh and s2["replay"] in sh and "--from-source" in sh
    assert F.manifest_items(rb / "figures.yaml") == [{"name": "fig-a", "image": "results/figures/fig.panel.png"}]
    # the same image twice, an existing name, a bad name
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-b")
    assert code == 4 and "already the display item" in res["message"]
    code, res = add(run_json, rb, str(rb / "results" / "tiles" / "a.png"), "--name", "fig-a")
    assert code == 4 and "exists" in res["message"]
    code, res = add(run_json, rb, str(rb / "results" / "tiles" / "a.png"), "--name", "bad name")
    assert code == 4 and "item name" in res["message"]
    code, res = add(run_json, rb, str(rb / "results" / "tiles" / "a.png"), "--figure", "nope")
    assert code == 4 and "no such figure" in res["message"]


def test_add_refuses_untraceable_steps(rb, run_json, monkeypatch):
    res_dir = rb / "results" / "maps"
    res_dir.mkdir(parents=True)
    Image.new("RGB", (20, 20), (90, 10, 10)).save(res_dir / "hand.png")         # no record: e.g. python -c
    code, res = add(run_json, rb, str(res_dir / "hand.png"))
    assert code == 4 and "no record" in res["message"] and res["result"]["problems"]
    code, res = cart(run_json, monkeypatch, "plot", "panel", str(res_dir / "hand.png"), "--um-per-px", "1", "-o",
                     str(rb / "results" / "figures" / "p"))
    assert code == 0, res
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "p.panel.png"))
    assert code == 4
    assert any("results/maps/hand.png" in p and "no record" in p for p in res["result"]["problems"])
    assert not (rb / "items").exists() or not any((rb / "items").iterdir())
    # an image the owner supplied, kept in external/, is a hand-made input
    (rb / "external").mkdir()
    Image.new("RGB", (20, 20), (10, 90, 10)).save(rb / "external" / "scheme.png")
    code, res = cart(run_json, monkeypatch, "plot", "panel", str(rb / "external" / "scheme.png"), "--um-per-px",
                     "1", "-o", str(rb / "results" / "figures" / "s"))
    assert code == 0, res
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "s.panel.png"))
    assert code == 0, res
    item = json.loads((rb / "items" / "s-panel" / "item.json").read_text())
    assert [i["path"] for i in item["inputs"]] == ["inputs/images/scheme.png"]
    assert item["steps"][0]["replay"].startswith("cartoagent plot panel inputs/images/scheme.png ")


def test_add_refuses_changed_script_and_inputs(chain, run_json):
    rb = chain
    script = rb / "scripts" / "make_tile.py"
    script.write_text(SCRIPT + "# edited\n")
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"))
    assert code == 4 and any("script" in p and "changed after it ran" in p for p in res["result"]["problems"])
    script.write_text(SCRIPT)
    (rb / "colours.tsv").write_text("r\tg\tb\n1\t2\t3\n")
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"))
    assert code == 4 and any("colours.tsv" in p and "changed after" in p for p in res["result"]["problems"])


def test_verify_identical_then_differs(chain, run_json):
    rb = chain
    assert add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")[0] == 0
    code, res = run_json("figures", "verify", "--manifest", str(rb), "fig-a")
    assert code == 0, res
    (chk,) = res["result"]["items"]
    assert chk["result"] == "verified" and chk["pixels_differ"] == 0 and chk["identical"]
    folder = rb / "items" / "fig-a"
    item = json.loads((folder / "item.json").read_text())
    assert item["status"] == "verified" and len(item["checks"]) == 1
    assert "identical to the original" in (folder / "fig-a.reproduce.md").read_text()
    assert not (folder / "rebuilt").exists()                       # rebuilt in a scratch folder
    # a hand edit of the item's own input: the rebuild differs, with a side-by-side image
    (folder / "inputs" / "tables" / "colours.tsv").write_text("r\tg\tb\n200\t30\t30\n30\t200\t30\n250\t250\t0\n")
    code, res = run_json("figures", "verify", "--manifest", str(rb))
    (chk,) = res["result"]["items"]
    assert chk["result"] == "differs" and chk["pixels_differ"] > 0 and chk["side_by_side"] == "fig-a.differences.png"
    assert chk["inputs_changed"] == ["input inputs/tables/colours.tsv changed"]      # the likely reason, named
    side = Image.open(folder / "fig-a.differences.png")
    orig = Image.open(folder / "fig-a.png")
    assert side.width > 3 * orig.width and side.height >= orig.height
    item = json.loads((folder / "item.json").read_text())
    assert item["status"] == "differs" and [c["result"] for c in item["checks"]] == ["verified", "differs"]
    assert "DIFFERS" in (folder / "fig-a.reproduce.md").read_text()
    assert "Changed since the item was added: input inputs/tables/colours.tsv changed" in \
        (folder / "fig-a.reproduce.md").read_text()
    code, res = run_json("figures", "items", "--manifest", str(rb))
    assert code == 0 and res["result"]["items"][0]["status"] == "differs"
    assert any("differs" in w for w in res["result"]["warnings"])
    # a broken step: failed
    (folder / "scripts" / "make_tile.py").write_text("raise SystemExit(3)\n")
    code, res = run_json("figures", "verify", "--manifest", str(rb), "fig-a")
    assert res["result"]["items"][0]["result"] == "failed"


def test_remove_rename_refresh(chain, run_json):
    rb = chain
    assert add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")[0] == 0
    code, res = run_json("figures", "rename", "--manifest", str(rb), "fig-a", "fig-1a")
    assert code == 0, res
    folder = rb / "items" / "fig-1a"
    assert not (rb / "items" / "fig-a").exists() and (folder / "fig-1a.png").is_file()
    assert (folder / "fig-1a.reproduce.md").is_file() and not (folder / "fig-a.reproduce.md").exists()
    item = json.loads((folder / "item.json").read_text())
    assert item["name"] == "fig-1a" and item["image"]["file"] == "fig-1a.png"
    assert F.manifest_items(rb / "figures.yaml")[0]["name"] == "fig-1a"
    # a hand edit of item.json, then refresh: the note and rebuild.sh follow it
    item["steps"][0]["comment"] = "Tiles are coloured by hand-picked RGB rows."
    item["steps"][1]["replay"] = item["steps"][1]["from_source"] = item["steps"][1]["replay"] + " --title Edited"
    (folder / "item.json").write_text(json.dumps(item))
    code, res = run_json("figures", "refresh", "--manifest", str(rb))
    assert code == 0, res
    sh = (folder / "rebuild.sh").read_text()
    note = (folder / "fig-1a.reproduce.md").read_text()
    assert "# Tiles are coloured by hand-picked RGB rows." in sh and "--title Edited" in sh
    assert "hand-picked RGB rows" in note and "--title Edited" in note
    code, res = run_json("figures", "remove", "--manifest", str(rb), "fig-1a")
    assert code == 0, res
    assert not folder.exists() and F.manifest_items(rb / "figures.yaml") == []
    assert (rb / "results" / "figures" / "fig.panel.png").is_file() and (rb / "scripts" / "make_tile.py").is_file()
    code, res = run_json("figures", "remove", "--manifest", str(rb), "fig-1a")
    assert code == 4


def test_note_and_script_from_item_json():
    item = {"name": "x", "format_version": 1, "image": {"file": "x.png", "rebuilt": "rebuilt/x.panel.png"},
            "status": "unchecked", "checks": [], "data_sources": [
                {"name": "kid", "where": "online Catalog", "address": "s3://b/c/catalog.yaml", "sample": "s1",
                 "dated_id": True}],
            "data": {"saved": True, "total_mb": 1.5}, "rois": [],
            "boxes": [{"step": "s2", "image": "rebuilt/m.t.png", "layer": "t", "roi": None,
                       "bounds_um": [10, 20, 70, 80], "um_per_px": 0.5},
                      {"step": "s3", "image": "rebuilt/o.t.png", "layer": "overview box", "roi": None,
                       "bounds_um": [10, 20, 70, 80], "um_per_px": 2.0}],
            "steps": [{"id": "s1", "what": "Find regions.", "role": "choice", "recompute": "cartoagent roi detect -o r",
                       "saved_outputs": []},
                      {"id": "s2", "what": "Draw.", "role": "build", "from_source": "cartoagent draw factors -o rebuilt/m",
                       "replay": "cartoagent draw factors -o rebuilt/m --molecules inputs/data/m.tsv",
                       "data_piece": "inputs/data/m.tsv", "outputs": ["rebuilt/m.t.png"]},
                      {"id": "s3", "what": "Lay out.", "role": "build", "from_source": "cartoagent plot panel -o rebuilt/x",
                       "replay": "cartoagent plot panel -o rebuilt/x", "outputs": ["rebuilt/x.panel.png"]}],
            "versions": {"cartoagent": [{"commit": "abc", "uncommitted_edits": True}],
                         "python": {"python": "3.12.1", "numpy": "2.0"}}, "good_to_know": []}
    sh = I.render_script(item)
    assert sh.index("draw factors") < sh.index("plot panel") and "roi detect" not in sh
    assert 'if [ "$FROM_SOURCE" = 1 ]; then\n  cartoagent draw factors -o rebuilt/m\nelse' in sh
    note = I.render_note(item)
    assert "s3://b/c/catalog.yaml" in note and "dated id pins the data" in note
    assert "without their `--molecules` option in step(s) s2" in note and "cartoagent roi detect -o r" in note
    assert "with uncommitted edits" in note
    assert "- Python 3.12.1, numpy 2.0" in note
    # the field boxed on a locator is stated without the locator's scale
    assert "- The box of the map `rebuilt/m.t.png`: x 10–70 µm, y 20–80 µm, 0.5 µm per pixel." in note
    assert "- The field boxed on the overview `rebuilt/o.t.png`: x 10–70 µm, y 20–80 µm.\n" in note
    r = subprocess.run(["bash", "-n"], input=sh, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr


def test_step_details_for_people(chain, run_json):
    """A step run from outside the Runbook keeps its folder relative (no machine path in what the Runbook tracks);
    the versions warning ignores steps that are kept as made (never rerun); a gene map names its genes."""
    from types import SimpleNamespace as NS
    rb = chain
    r = subprocess.run([sys.executable, "rb-items/scripts/make_tile.py", "rb-items/colours.tsv",
                        "rb-items/results/tiles/b.png"], cwd=rb.parent, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    code, res = add(run_json, rb, str(rb / "results" / "tiles" / "b.png"), "--name", "b")
    assert code == 0, res
    item = json.loads((rb / "items" / "b" / "item.json").read_text())
    assert item["steps"][0]["cwd"] == ".." and str(rb.parent) not in (rb / "items" / "b" / "item.json").read_text()
    new, old = {"record_version": 2}, {}
    tr = NS(order=["a", "b"], steps={"a": NS(role="saved", rec=old), "b": NS(role="build", rec=new)})
    assert I._versions(tr)["recorded_by_all_steps"] is True
    tr.steps["a"].role = "build"
    assert I._versions(tr)["recorded_by_all_steps"] is False
    st = NS(key=("draw", "genes"), rec={"params": {"genes": "PDPN,EGFL7"}, "notes": {"images": [
        {"frame": {"bounds": [1, 2, 3, 4], "scale": 0.5}}]}}, role="build")
    assert I.describe(st) == ("Draw the gene map of PDPN, EGFL7 (each pixel coloured by the gene of its transcripts) "
                              "over x 1–3 µm, y 2–4 µm at 0.5 µm per pixel.")


# ---------------------------------------------------------------- draw from a saved data piece

def test_saved_table_roundtrip(synth, tmp_path):
    from cartoagent import layers as L
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(synth), model="t12-f4")
    lays = L.resolve_many(ds, "t12-f4,xr-cell")
    df = M.load_molecules(ds, bbox=BOX, layers=lays)
    p = M.write_saved(df, tmp_path / "piece.tsv")
    back = M.read_saved(p, layers=lays)
    assert list(back.columns) == list(df.columns) and back.attrs["route"] == M.SAVED_ROUTE
    for c in df.columns:
        if c != "roi":
            assert (back[c].astype(str).to_numpy() == df[c].astype(str).to_numpy()).all(), c
    assert back["x"].dtype == df["x"].dtype and (back["x"].to_numpy() == df["x"].to_numpy()).all()
    only_a = M.read_saved(p, layers=lays[:1], genes=["A"])
    assert set(only_a["gene"]) == {"A"}
    with pytest.raises(UserFixableError, match="not in the saved table"):
        M.read_saved(p, layers=lays[:1], genes=["Z"])
    raw = tmp_path / "export.tsv"                     # an export names the decode columns by decode id
    raw.write_text(GENES_TSV)
    assert M.read_saved(raw, layers=lays[:1])["t12-f4_K1"].tolist() == [0, 1, 2, 3]
    assert M.saved_files(raw) == (raw, None)
    (tmp_path / "export.index").write_bytes(b"")
    assert M.saved_files(tmp_path / "export") == (raw, tmp_path / "export.index")
    with pytest.raises(UserFixableError, match="no columns for layer"):
        M.read_saved(raw, layers=lays[1:])


def test_draw_from_saved_piece(synth, fake_tools, tmp_path, run_json):
    piece = tmp_path / "p" / "box.genes_all.tsv"
    piece.parent.mkdir()
    piece.write_text(GENES_TSV)
    (tmp_path / "p" / "box.genes_all.index").write_bytes(b"")
    box = ["--bbox", *map(str, BOX), "--scale", "5"]
    code, res = run_json("draw", "factors", "-d", str(synth), *box, "-l", "t12-f4", "--molecules", str(piece),
                         "-o", str(tmp_path / "o" / "f"))
    assert code == 0, res
    cmd = fake_tools[-1]["cmd"]
    assert cmd[cmd.index("--in") + 1] == str(piece)[:-4] and cmd[cmd.index("--result-set") + 1] == "0"
    (img,) = res["result"]["images"]
    assert img["route"] == "saved-export" and img["molecule_route"] == M.SAVED_ROUTE
    prov = json.loads(Path(res["result"]["provenance"]).read_text())
    assert prov["inputs"]["molecules"]["sha256"] == tools.sha256_file(piece)
    # a '-cell' layer needs its columns: an export has none
    code, res = run_json("draw", "factors", "-d", str(synth), *box, "-l", "xr-cell", "--molecules", str(piece),
                         "-o", str(tmp_path / "o" / "c"))
    assert code == 4 and "no columns for layer xr-cell" in res["message"]
    # genes read the export with its index, as on the pmtiles Route
    code, res = run_json("draw", "genes", "-d", str(synth), *box, "-g", "A,B", "--molecules", str(piece),
                         "-o", str(tmp_path / "o" / "g"))
    assert code == 0, res
    cmd = fake_tools[-1]["cmd"]
    assert cmd[cmd.index("--in-tsv") + 1] == str(piece) and cmd[cmd.index("--in-index") + 1].endswith(".index")
    (tmp_path / "p" / "box.genes_all.index").unlink()
    code, res = run_json("draw", "genes", "-d", str(synth), *box, "-g", "A", "--molecules", str(piece),
                         "-o", str(tmp_path / "o" / "g"))
    assert code == 4 and "index" in res["message"]


def test_draw_molecules_from_saved_piece_is_identical(synth, tmp_path, run_json):
    from cartoagent import layers as L
    from cartoagent.dataset import open_dataset
    box = ["--bbox", *map(str, BOX), "--scale", "5", "-l", "t12-f4", "--jitter", "0"]   # the cached box
    code, res = run_json("draw", "molecules", "-d", str(synth), *box, "-o", str(tmp_path / "a"))
    assert code == 0, res
    ds = open_dataset(str(synth), model="t12-f4")
    df = M.load_molecules(ds, bbox=BOX,
                          layers=L.resolve_many(ds, "t12-f4"))
    piece = M.write_saved(df, tmp_path / "piece.tsv")
    code, res2 = run_json("draw", "molecules", "-d", str(synth), *box, "--molecules", str(piece),
                          "-o", str(tmp_path / "b"))
    assert code == 0, res2
    a, b = res["result"]["images"][0]["path"], res2["result"]["images"][0]["path"]
    assert np.array_equal(np.asarray(Image.open(a)), np.asarray(Image.open(b)))


def test_add_saves_data_pieces_and_replays_them(synth, fake_tools, rb, run_json, monkeypatch):
    """Two maps of the synthetic Catalog (a decode layer from the cached export, a '-cell' layer through the molecule
    table) and a panel: the export is copied with its index, the cell layer's table is made, and the replay
    commands draw from them with the same punkst inputs; under the size limit only."""
    maps = rb / "results" / "maps"
    box = ["--bbox", *map(str, BOX), "--scale", "5"]
    assert cart(run_json, monkeypatch, "draw", "factors", "-d", str(synth), *box, "-l", "t12-f4", "-o",
                str(maps / "m"))[0] == 0
    assert cart(run_json, monkeypatch, "draw", "factors", "-d", str(synth), *box, "-l", "xr-cell", "-o",
                str(maps / "c"))[0] == 0
    kp_orig = fake_tools[-1]["in_data"]
    code, res = cart(run_json, monkeypatch, "plot", "panel", str(maps / "m.t12-f4.png"), str(maps / "c.xr-cell.png"),
                     "-o", str(rb / "results" / "figures" / "two"))
    assert code == 0, res
    image = rb / "results" / "figures" / "two.panel.png"
    code, res = add(run_json, rb, str(image), "--name", "two")
    assert code == 0, res
    folder = rb / "items" / "two"
    item = json.loads((folder / "item.json").read_text())
    data = item["data"]
    assert data["saved"] and {p["kind"] for p in data["pieces"]} == {"export", "table"}
    exp = next(p for p in data["pieces"] if p["kind"] == "export")
    assert (folder / exp["path"]).read_text() == GENES_TSV and (folder / exp["index"]).is_file()
    assert exp["from"].startswith("cache:")
    s_m, s_c, s_p = item["steps"]
    assert s_m["replay"] == s_m["from_source"] + f" --molecules {s_m['data_piece']}"
    assert "-d " + I._rel_any(synth / "catalog.yaml", folder) in s_m["replay"]
    assert item["data_sources"][0]["where"] == "local Catalog" and item["boxes"][0]["bounds_um"] == list(BOX)
    # replay from the item folder: the same punkst inputs as the original draws
    monkeypatch.chdir(folder)
    n = len(fake_tools)
    for s in (s_m, s_c):
        code, r = run_json(*shlex.split(s["replay"])[1:])
        assert code == 0, r
    m_cmd, c_rec = fake_tools[n]["cmd"], fake_tools[n + 1]
    assert m_cmd[m_cmd.index("--in") + 1] == str(Path(exp["path"]))[:-4] and "--result-set" in m_cmd
    assert c_rec["in_data"] == kp_orig
    monkeypatch.chdir(rb)
    # over the limit: nothing saved, every step reads the source
    code, res = add(run_json, rb, str(image), "--name", "two-big", "--max-data-mb", "0.0001")
    assert code == 4 and "already the display item" in res["message"]
    run_json("figures", "remove", "--manifest", str(rb), "two")
    code, res = add(run_json, rb, str(image), "--name", "two-big", "--max-data-mb", "0.0001")
    assert code == 0, res
    item = json.loads((rb / "items" / "two-big" / "item.json").read_text())
    assert item["data"]["saved"] is False and not (rb / "items" / "two-big" / "inputs" / "data").exists()
    assert all(s["replay"] == s["from_source"] for s in item["steps"])
    assert any("over 0.0001 MB" in g for g in item["good_to_know"])


def test_choice_steps_are_replayed_from_inputs(rb, run_json, monkeypatch, tmp_path):
    """A script marked role='choice' (e.g. ROIs picked by a rule) is kept: its output goes to inputs/, the rebuild
    skips it and verify --recompute reruns it and compares."""
    (rb / "scripts").mkdir(exist_ok=True)
    (rb / "scripts" / "pick.py").write_text(textwrap.dedent('''\
        import json, sys
        from pathlib import Path
        from cartoagent import record
        out = sys.argv[1]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps({"type": "Feature", "properties": {"name": "box"}, "geometry": {
            "type": "Polygon", "coordinates": [[[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]]}}))
        record.write(out[:-8], outputs=[out], script=__file__, role="choice")
        '''))
    (rb / "scripts" / "tile.py").write_text(textwrap.dedent('''\
        import json, sys
        from pathlib import Path
        from PIL import Image
        from cartoagent import record
        roi, out = sys.argv[1], sys.argv[2]
        xs = [p[0] for p in json.loads(Path(roi).read_text())["geometry"]["coordinates"][0]]
        Image.new("RGB", (int(max(xs)), 10), (10, 120, 10)).save(out)
        record.write(out[:-4], inputs=[roi], outputs=[out], script=__file__)
        '''))
    for cmd in (["scripts/pick.py", "results/roi/box.geojson"],
                ["scripts/tile.py", "results/roi/box.geojson", "results/t.png"]):
        r = subprocess.run([sys.executable, *cmd], cwd=rb, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    code, res = add(run_json, rb, str(rb / "results" / "t.png"), "--name", "t")
    assert code == 0, res
    item = json.loads((rb / "items" / "t" / "item.json").read_text())
    pick, tile = item["steps"]
    assert pick["role"] == "choice" and "recompute" in pick and "replay" not in pick
    assert tile["replay"] == "python scripts/tile.py inputs/rois/box.geojson rebuilt/t.png"
    assert "pick.py" not in (rb / "items" / "t" / "rebuild.sh").read_text()
    code, res = run_json("figures", "verify", "--manifest", str(rb), "t", "--recompute")
    assert code == 0, res
    chk = res["result"]["items"][0]
    assert chk["result"] == "verified" and chk["choices_same"] is True
    assert chk["recompute_results"][0]["outputs"][0]["how"] == "same outlines"
    # a choice step that cannot be rerun (e.g. a network error after writing its outlines) is unknown, not different
    pick_copy = rb / "items" / "t" / "scripts" / "pick.py"
    pick_copy.write_text(pick_copy.read_text() + "raise SystemExit('network down')\n")
    code, res = run_json("figures", "verify", "--manifest", str(rb), "t", "--recompute")
    chk = res["result"]["items"][0]
    assert chk["result"] == "verified" and chk["choices_same"] is None and not chk["recompute_results"][0]["ok"]


# ---------------------------------------------------------------- warnings in runbook check and the Summary

def test_runbook_check_and_summary_marks(chain, run_json, monkeypatch):
    rb = chain
    from cartoagent import runbook as RB
    assert add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")[0] == 0
    issues = [str(i) for i in RB.check(rb).warnings]
    assert any("display item fig-a: not checked yet" in i for i in issues)
    (rb / "items" / "fig-a" / "rebuilt").mkdir()
    (rb / "items" / "fig-a" / "rebuilt" / "x.png").write_bytes(b"x")
    assert not any("rebuilt" in str(rel) for _, rel in RB._tracked_files(rb))
    # the Summary: one image is the item (as a WebP copy), one is not
    summ = rb / "summary"
    code, res = run_json("report", "image", str(rb / "results" / "figures" / "fig.panel.png"),
                         str(summ / "fig.webp"))
    assert code == 0, res
    spec = {"title": "t", "runbook": "rb-items", "round": 1, "date": "2026-11-10", "summary": "s",
            "items": [{"id": "fig", "kind": "image", "path": "summary/fig.webp"},
                      {"id": "tile", "kind": "image", "path": "results/tiles/a.png"}]}
    (summ / "report.yaml").write_text(yaml.safe_dump(spec))
    code, res = run_json("report", "check", "--runbook", "rb-items")
    ws = res["result"]["warnings"]
    assert any("item tile" in w and "is not a display item" in w for w in ws)
    assert any("item fig" in w and "display item fig-a is unchecked" in w for w in ws)
    assert run_json("figures", "verify", "--manifest", str(rb), "fig-a")[0] == 0
    code, res = run_json("report", "check", "--runbook", "rb-items")
    assert not any("item fig:" in w for w in res["result"]["warnings"])
    code, res = run_json("report", "build", "--runbook", "rb-items", "--no-cdn", "--no-history")
    assert code == 0, res
    page = (summ / "report.html").read_text()
    assert 'class="ditem verified"' in page and "display item fig-a: verified" in page
    assert page.count('class="ditem ') == 1


# ---------------------------------------------------------------- review fixes (2026-11-10)

PREFIX_SCRIPT = textwrap.dedent('''\
    """Draw a tile; --out is a prefix the script completes (PREFIX.png); its own -d is a resolution, --json a
    side file, -v verbose."""
    import argparse, json
    from pathlib import Path
    from PIL import Image
    from cartoagent import record
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp")
    ap.add_argument("--out")
    ap.add_argument("-d", type=int, default=10)
    ap.add_argument("--json")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    r, g, b = Path(a.inp).read_text().splitlines()[1].split("\\t")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (a.d, a.d), (int(r), int(g), int(b))).save(a.out + ".png")
    outs = [a.out + ".png"]
    if a.json:
        Path(a.json).write_text(json.dumps({"d": a.d}))
        outs.append(a.json)
    record.write(a.out, inputs=[a.inp], outputs=outs, script=__file__)
''')


def _prefix_item(rb, run_json, name="fig", extra=()):
    (rb / "colours.tsv").write_text("r\tg\tb\n200\t30\t30\n")
    (rb / "scripts").mkdir(exist_ok=True)
    (rb / "scripts" / "fig.py").write_text(PREFIX_SCRIPT)
    r = subprocess.run([sys.executable, "scripts/fig.py", "--in", "colours.tsv", "--out", str(rb / "results" / name),
                        *extra], cwd=rb, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return add(run_json, rb, str(rb / "results" / f"{name}.png"))


def test_script_output_prefix_and_own_options(rb, run_json):
    """A script's --out PREFIX (it writes PREFIX.png) is mapped into rebuilt/, so verify never writes over the
    original; the script's own -d, --json and -v stay as they were."""
    code, res = _prefix_item(rb, run_json, extra=("-d", "12", "--json", "results/fig.json", "-v"))
    assert code == 0, res
    item = json.loads((rb / "items" / "fig" / "item.json").read_text())
    (s1,) = item["steps"]
    assert s1["replay"] == ("python scripts/fig.py --in inputs/tables/colours.tsv --out rebuilt/fig -d 12 "
                            "--json rebuilt/fig.json -v")
    before = tools.sha256_file(rb / "results" / "fig.png")
    code, res = run_json("figures", "verify", "--manifest", str(rb), "fig")
    assert code == 0 and res["result"]["items"][0]["result"] == "verified", res
    assert tools.sha256_file(rb / "results" / "fig.png") == before


def test_rename_keeps_what_the_steps_write(rb, run_json):
    """The rebuilt image is named by the step that writes it, not by the item: a rename leaves it alone."""
    assert _prefix_item(rb, run_json)[0] == 0
    code, res = run_json("figures", "rename", "--manifest", str(rb), "fig", "fig-x")
    assert code == 0, res
    item = json.loads((rb / "items" / "fig-x" / "item.json").read_text())
    assert item["image"] == {"file": "fig-x.png", "rebuilt": "rebuilt/fig.png"}
    code, res = run_json("figures", "verify", "--manifest", str(rb), "fig-x")
    assert res["result"]["items"][0]["result"] == "verified", res


def test_newer_input_than_its_reader_is_refused(chain, run_json):
    """A map drawn again after the panel that shows it was made: the panel holds the older map, so the add is
    refused instead of recording the newer recipe."""
    rb = chain
    (rec,) = (rb / "results" / "figures").glob("fig*.provenance.json")
    d = json.loads(rec.read_text())
    d["time"] = "2000-01-01T00:00:00"
    rec.write_text(json.dumps(d))
    code, res = add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"))
    assert code == 4 and any("made again by" in p and "results/tiles/a.png" in p for p in res["result"]["problems"])


def test_image_made_by_a_choice_command(rb, run_json):
    """The designated image is the map a choice command writes (`domains`): its step is rebuilt, not replayed; and
    an item that cannot be verified does not stop `figures verify` for the others."""
    res_dir = rb / "results"
    res_dir.mkdir(exist_ok=True)
    Image.new("RGB", (8, 8), (1, 2, 3)).save(res_dir / "dom.map.png")
    tools.write_provenance(res_dir / "dom", kind="domains", inputs={}, outputs=[res_dir / "dom.map.png"], params={},
                           argv=["cartoagent", "domains", "-d", "kid", "-o", str(res_dir / "dom")])
    code, res = add(run_json, rb, str(res_dir / "dom.map.png"))
    assert code == 0, res
    item = json.loads((rb / "items" / "dom-map" / "item.json").read_text())
    assert [s["role"] for s in item["steps"]] == ["build"] and item["image"]["rebuilt"] == "rebuilt/dom.map.png"
    assert "-o rebuilt/dom" in item["steps"][0]["replay"] and any("runs it again" in g for g in item["good_to_know"])
    # an item whose item.json lost its rebuilt image: reported, and the next item is still checked
    assert _prefix_item(rb, run_json)[0] == 0
    item["image"]["rebuilt"] = None
    (rb / "items" / "dom-map" / "item.json").write_text(json.dumps(item))
    code, res = run_json("figures", "verify", "--manifest", str(rb))
    got = {r["name"]: r["result"] for r in res["result"]["items"]}
    assert got == {"dom-map": "failed", "fig": "verified"}, res


def test_draw_from_its_own_saved_table_keeps_it_with_its_index(rb, run_json):
    """A draw step that read a saved molecule table (--molecules FILE, here in the cartoagent cache) keeps FILE and
    its .index in inputs/data/; no machine path is left in the commands."""
    from cartoagent import paths
    src = paths.cache_dir() / "exports" / "X.tsv"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("#x\ty\tgene\n1\t1\tA\n")
    src.with_suffix(".index").write_bytes(b"idx")
    out = rb / "results" / "maps" / "g.genes.png"
    out.parent.mkdir(parents=True)
    Image.new("RGB", (4, 4)).save(out)
    tools.write_provenance(rb / "results" / "maps" / "g", kind="genes", inputs={}, outputs=[out], params={},
                           argv=["cartoagent", "draw", "genes", "-d", "kid", "--genes", "A", "--molecules", str(src),
                                 "-o", str(rb / "results" / "maps" / "g")])
    code, res = add(run_json, rb, str(out))
    assert code == 0, res
    folder = rb / "items" / "g-genes"
    item = json.loads((folder / "item.json").read_text())
    data = [i for i in item["inputs"] if i["kind"] == "data"]
    assert [(i["path"], i["index"]) for i in data] == [("inputs/data/X.tsv", "inputs/data/X.index")]
    assert (folder / "inputs/data/X.index").read_bytes() == b"idx" and data[0]["source"] == "cache:exports/X.tsv"
    assert "--molecules inputs/data/X.tsv" in item["steps"][0]["replay"]
    assert str(paths.cache_dir()) not in (folder / "rebuild.sh").read_text()
    assert "data_note" not in item["steps"][0]


def test_local_data_beside_the_runbook_resolves_in_verify(tmp_path):
    """Commands that name ../ paths (a local Run directory beside the Runbook) work in verify's scratch copy."""
    root = tmp_path / "ws" / "personal" / "rb"
    (tmp_path / "ws" / "data").mkdir(parents=True)
    Image.new("RGB", (5, 5), (9, 9, 9)).save(tmp_path / "ws" / "data" / "x.png")
    folder = root / "items" / "x"
    folder.mkdir(parents=True)
    (root / "runbook.yaml").write_text("name: rb\n")
    Image.new("RGB", (5, 5), (9, 9, 9)).save(folder / "x.png")
    item = {"format": "cartoagent display item", "format_version": 1, "name": "x",
            "image": {"file": "x.png", "rebuilt": "rebuilt/x.png"}, "source": {"runbook": "rb"},
            "steps": [{"id": "s1", "what": "Copy.", "role": "build", "replay": "cp ../../../../data/x.png rebuilt/x.png",
                       "from_source": "cp ../../../../data/x.png rebuilt/x.png", "outputs": ["rebuilt/x.png"]}],
            "inputs": [], "outputs": [{"path": "x.png"}], "checks": [], "status": "unchecked"}
    I.write_item(folder, item)
    assert I.verify(root, "x")["result"] == "verified"


def test_hand_edits_of_item_json(chain, run_json, monkeypatch):
    """A multi-line `what` stays a comment in rebuild.sh; an unreadable item.json is warned about (not hidden, not a
    crash); the commands the note and warnings give work from the item folder; versions name their steps."""
    rb = chain
    assert add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")[0] == 0
    folder = rb / "items" / "fig-a"
    note = (folder / "fig-a.reproduce.md").read_text()
    assert "`cartoagent figures verify fig-a --runbook rb-items`" in note
    assert ".venv/bin` first on PATH" in note and "- tools: \n" not in note
    two = {"steps": [{"id": "s1", "role": "build", "code": {"commit": "a"}},
                     {"id": "s2", "role": "saved", "code": {"commit": "b"}},
                     {"id": "s3", "role": "build", "code": {"commit": "a"}}]}
    assert I._commit_steps(two, {"commit": "a"}) == ": made steps s1, s3"
    assert I._commit_steps(two, {"commit": "b"}) == ": made step s2 (results kept as made, never rerun)"
    assert "import cartoagent" in (folder / "rebuild.sh").read_text()
    item = json.loads((folder / "item.json").read_text())
    item["steps"][0]["what"] = "Draw the tiles.\nUses the draft names"
    (folder / "item.json").write_text(json.dumps(item))
    monkeypatch.chdir(folder)                      # no --runbook: the Runbook the current folder is in
    code, res = run_json("figures", "refresh")
    assert code == 0, res
    sh = (folder / "rebuild.sh").read_text()
    assert "# Uses the draft names" in sh and "\nUses the draft names" not in sh
    assert subprocess.run(["bash", "-n", str(folder / "rebuild.sh")]).returncode == 0
    assert run_json("figures", "verify", "fig-a")[1]["result"]["items"][0]["result"] == "verified"
    item["format_version"] = "1"
    (folder / "item.json").write_text(json.dumps(item))
    code, res = run_json("figures", "items")
    assert code == 0 and any("items/fig-a" in w and "format_version" in w for w in res["result"]["warnings"]), res
    (folder / "item.json").write_text("{not json,")
    from cartoagent import runbook as RB
    assert any("items/fig-a" in str(i) and "cannot be read" in str(i) for i in RB.check(rb).warnings)


def test_summary_image_redrawn_and_sankey_images(chain, run_json):
    """A Summary image whose source was drawn again after it became a display item is flagged, not marked
    verified; a Sankey's static image counts as an image the Summary shows."""
    rb = chain
    assert add(run_json, rb, str(rb / "results" / "figures" / "fig.panel.png"), "--name", "fig-a")[0] == 0
    assert run_json("figures", "verify", "--manifest", str(rb), "fig-a")[0] == 0
    (rb / "summary").mkdir(exist_ok=True)
    Image.new("RGB", (6, 6)).save(rb / "summary" / "flows.png")
    spec = {"title": "t", "runbook": "rb-items", "round": 1, "date": "2026-11-10", "summary": "s",
            "items": [{"id": "fig", "kind": "image", "path": "results/figures/fig.panel.png"},
                      {"id": "flow", "kind": "sankey", "png": "summary/flows.png"}]}
    (rb / "summary" / "report.yaml").write_text(yaml.safe_dump(spec))
    code, res = run_json("report", "check", "--runbook", "rb-items")
    ws = res["result"]["warnings"]
    assert any("item flow" in w and "is not a display item" in w for w in ws)
    assert not any("item fig:" in w for w in ws)
    Image.new("RGB", (60, 40), (1, 1, 1)).save(rb / "results" / "figures" / "fig.panel.png")   # drawn again
    code, res = run_json("report", "check", "--runbook", "rb-items")
    assert any("item fig:" in w and "drawn again" in w for w in res["result"]["warnings"])
    code, res = run_json("report", "build", "--runbook", "rb-items", "--no-cdn", "--no-history")
    page = (rb / "summary" / "report.html").read_text()
    assert "image changed since" in page and "fig-a: verified" not in page


def test_cmd_key_skips_the_value_of_a_global_option():
    from cartoagent.items import _cmd_key
    assert _cmd_key(["cartoagent", "--json", "draw", "factors"]) == ("draw", "factors")
    assert _cmd_key(["cartoagent", "--threads", "4", "draw", "factors"]) == ("draw", "factors")
    assert _cmd_key(["cartoagent", "--json", "-t", "4", "roi", "detect", "-o", "x"]) == ("roi", "detect")
    assert _cmd_key(["cartoagent", "--threads=4", "draw", "factors"]) == ("draw", "factors")
