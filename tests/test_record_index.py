"""Reading Records (cartoagent.record_index): the files a step read, for a command Record and a script Record; files
in the cartoagent cache are left out; a `name=path` argument is found only by `record_index.file_refs`; the old names
in cartoagent.items are the same objects and keep the old behaviour. Offline, files in tmp_path only.
"""

import json
from pathlib import Path

import pytest

from cartoagent import items as I, paths, record_index as R


@pytest.fixture
def work(tmp_path, monkeypatch):
    """A working folder with a few input files, and a cartoagent cache folder beside it."""
    cache = tmp_path / "cache"
    (cache / "tiles").mkdir(parents=True)
    monkeypatch.setattr(paths, "cache_dir", lambda: cache)
    w = tmp_path / "work"
    (w / "rois").mkdir(parents=True)
    (w / "results").mkdir()
    (w / "scripts").mkdir()
    for rel in ("rois/glom.geojson", "rois/other.geojson", "colors.tsv", "names.tsv", "table.tsv",
                "scripts/score.py"):
        (w / rel).write_text("x\n")
    (cache / "tiles" / "piece.tsv").write_text("x\n")
    return w


def step(work, argv, outputs=(), **more):
    """A Step read from a Record written in `work/results/`."""
    rec = {"argv": list(argv), "cwd": str(work), "outputs": list(outputs), "time": "2026-11-15T10:00:00", **more}
    p = work / "results" / "out.png.provenance.json"
    p.write_text(json.dumps(rec))
    return R.Step(p, rec)


def rel(paths_, work):
    return sorted(Path(p).relative_to(work.resolve()).as_posix() for p in paths_)


def test_old_names_are_the_moved_objects():
    for name in ("Records", "Step", "_file_refs", "_abs", "_cmd_key", "_is_url"):
        assert getattr(I, name) is getattr(R, name), name
    assert I.ITEMS_DIR == "items" and I.REBUILT_DIR == "rebuilt"


def test_refs_of_a_command_record(work):
    (work / "results" / "out.png").write_text("img")
    st = step(work, ["cartoagent", "--threads", "4", "draw", "factors", "-d", "kidney", "--colors=colors.tsv",
                     "--roi", "rois/glom.geojson", "--overlay", "outline:rois/other.geojson:white",
                     "--genes", "rois/gone.tsv", "-o", "results/out.png", "https://example.org/a.tsv"],
              outputs=["results/out.png"],
              inputs={"dataset": {"file": "table.tsv"}, "roi": {"file": "rois/glom.geojson"}},
              names={"kidney": {"factor": {"tables": ["names.tsv"]}}})
    assert st.key == ("draw", "factors") and st.command == "cartoagent draw factors" and st.role == "build"
    refs, missing = R.file_refs(st)
    # option values, the path inside an 'A:path:B' value, inputs.*.file and the Names table; not the Dataset
    # argument, not the output, not a URL; each file once
    assert rel(refs, work) == ["colors.tsv", "names.tsv", "rois/glom.geojson", "rois/other.geojson"]
    assert rel(missing, work) == ["rois/gone.tsv"]
    assert R._file_refs(st) == (refs, missing)


def test_refs_of_a_script_record(work):
    st = step(work, ["python", "scripts/score.py", "table.tsv", "results/score.tsv"],
              outputs=["results/score.tsv"],
              script={"path": "scripts/score.py", "role": "choice"},
              inputs={"images": ["rois/glom.geojson"]})
    (work / "results" / "score.tsv").write_text("x\n")
    assert st.key == ("script",) and st.command == "script" and st.script == "scripts/score.py"
    assert st.role == "choice"
    refs, missing = R.file_refs(st)
    # the script itself (argv[1]) is not an input file of the step; its arguments and inputs.images are
    assert rel(refs, work) == ["rois/glom.geojson", "table.tsv"]
    assert missing == []


def test_cache_files_are_dropped(work):
    piece = paths.cache_dir() / "tiles" / "piece.tsv"
    st = step(work, ["cartoagent", "draw", "genes", "--molecules", str(piece), "--colors", "colors.tsv"])
    refs, missing = R.file_refs(st)
    assert rel(refs, work) == ["colors.tsv"] and missing == []


def test_name_equals_path_found_only_by_the_new_function(work):
    st = step(work, ["cartoagent", "composition", "-r", "glom=rois/glom.geojson", "--roi=other=rois/other.geojson",
                     "-r", "lost=rois/lost.geojson", "--top", "k=3"])
    refs, missing = R.file_refs(st)
    assert rel(refs, work) == ["rois/glom.geojson", "rois/other.geojson"]
    assert rel(missing, work) == ["rois/lost.geojson"]
    assert R.file_refs(st, split_equals=False) == ([], [])
    assert I._file_refs(st) == ([], [])


def test_a_file_whose_name_has_an_equals_sign_is_kept_whole(work):
    (work / "k=12.tsv").write_text("x\n")
    st = step(work, ["cartoagent", "markers", "--table", "k=12.tsv"])
    assert rel(R.file_refs(st)[0], work) == ["k=12.tsv"]
    assert rel(I._file_refs(st)[0], work) == ["k=12.tsv"]


def test_comma_lists_give_every_path_only_by_the_new_function(work):
    (work / "table2.tsv").write_text("x\n")
    st = step(work, ["cartoagent", "x", "-r", "a=rois/glom.geojson,b=rois/other.geojson,c=rois/lost.geojson",
                     "--panel", "Title=factor:table.tsv,table2.tsv:names.tsv", "--genes", "A=B=colors.tsv",
                     "--palette", "red,blue"])
    refs, missing = R.file_refs(st)
    # every pair of a comma list, and every file of a comma list inside an 'A:files:B' value; a value is cut
    # at its first `=` only, so 'A=B=colors.tsv' gives nothing
    assert rel(refs, work) == ["names.tsv", "rois/glom.geojson", "rois/other.geojson", "table.tsv", "table2.tsv"]
    assert rel(missing, work) == ["rois/lost.geojson"]
    assert rel(R.file_refs(st, split_equals=False)[0], work) == ["names.tsv"]
    assert R.file_refs(st, split_equals=False)[1] == []


def test_a_file_whose_name_has_a_comma_is_kept_whole(work):
    (work / "a,b.tsv").write_text("x\n")
    st = step(work, ["cartoagent", "markers", "--table", "a,b.tsv"])
    assert rel(R.file_refs(st)[0], work) == ["a,b.tsv"]


def test_records_finds_the_newest_producer(work):
    out = work / "results" / "a.png"
    out.write_text("img")
    old = work / "results" / "a.png.provenance.json"
    new = work / "results" / "a.again.provenance.json"
    old.write_text(json.dumps({"argv": ["cartoagent", "plot", "panel"], "cwd": str(work),
                               "outputs": ["results/a.png"], "time": "2026-11-01T10:00:00"}))
    new.write_text(json.dumps({"argv": ["cartoagent", "plot", "panel"], "outputs": ["a.png"],
                               "time": "2026-11-02T10:00:00"}))      # no cwd: relative to the Record's folder
    (work / "items" / "x").mkdir(parents=True)
    (work / "items" / "x" / "b.provenance.json").write_text(json.dumps(
        {"argv": [], "cwd": str(work), "outputs": ["results/a.png"], "time": "2026-11-09T10:00:00"}))
    recs = R.Records(work)
    assert Path(recs.producer(out)) == new.resolve()          # items/ is not searched
    assert recs.producer(work / "table.tsv") is None


def test_cmd_key_abs_and_url(work):
    assert R._cmd_key(["cartoagent", "-t", "4", "roi", "detect", "x"]) == ("roi", "detect")
    assert R._cmd_key(["python3", "s.py"]) == ("script",)
    assert R._cmd_key(["ls"]) == ("other",) and R._cmd_key([]) == ("other",)
    assert R._abs("rois/../colors.tsv", str(work)) == (work / "colors.tsv").resolve()
    assert R._is_url("s3://bucket/x") and not R._is_url("rois/x.tsv")
