"""The local route of the map (cartoagent/viewer/widget.py): byte ranges of local files over the widget's own
channel. No browser and no network: the requests the browser would send are handed to the map directly, through
the same entry Jupyter uses for a message from the page, and what the map sends back is caught.

Checked: exact bytes at the start, in the middle and at the end of a file; an unknown key, an over-long request,
a faulty request and a deleted file each give an error reply (never an exception, never no answer); no error
line holds a path; two maps do not share keys; a cell that is run again closes the map of its earlier run;
`show_map` hands local layers to the map; and a local file that is not a PMTiles file is left out when the map
is made.
"""
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("anywidget")

from cartoagent import viewer                                   # noqa: E402
from cartoagent.viewer import resolve as R, widget              # noqa: E402
from helpers.catalogs import make_single                        # noqa: E402

MESSAGE = {"layers": []}
DATA = bytes(range(256)) * 400                                  # 102400 bytes, every position told apart
DATA = b"PMTiles" + DATA[7:]


@pytest.fixture
def tiles(tmp_path):
    p = tmp_path / "somewhere" / "cells.pmtiles"
    p.parent.mkdir()
    p.write_bytes(DATA)
    return p


def _map(files):
    """A map whose replies are caught in `m.sent` as (reply, buffers) instead of going to a page."""
    m = widget.Map(MESSAGE, files=files)
    m.sent = []
    m.send = lambda content, buffers=None: m.sent.append((content, list(buffers or [])))
    return m


def _ask(m, **request):
    """Hand one message of the page to the map, as Jupyter does, and return the one reply."""
    before = len(m.sent)
    m._handle_custom_msg({"type": "range", **request}, [])
    assert len(m.sent) == before + 1, "every request gets exactly one answer"
    return m.sent[-1]


def _etag(p):
    st = os.stat(p)
    return f"{st.st_mtime_ns}-{st.st_size}"


# ---- the bytes

@pytest.mark.parametrize("offset,length", [(0, 1), (0, 16384), (51200, 4096), (51201, 1), (len(DATA) - 4096, 4096),
                                           (len(DATA) - 1, 1), (0, len(DATA))])
def test_exact_bytes_at_the_start_middle_and_end(tiles, offset, length):
    m = _map({"k1": tiles})
    reply, buffers = _ask(m, id=7, key="k1", offset=offset, length=length)
    assert reply == {"type": "range_reply", "id": 7, "etag": _etag(tiles)}
    assert len(buffers) == 1 and bytes(buffers[0]) == DATA[offset:offset + length]


def test_a_range_that_runs_past_the_end_gets_what_is_there(tiles):
    m = _map({"k1": tiles})
    reply, buffers = _ask(m, id=1, key="k1", offset=len(DATA) - 10, length=16384)
    assert "error" not in reply and bytes(buffers[0]) == DATA[-10:]
    reply, buffers = _ask(m, id=2, key="k1", offset=len(DATA), length=10)
    assert reply["error"] == f"the request starts at byte {len(DATA)}, after the end of the file ({len(DATA)} bytes)"
    assert buffers == []
    assert reply["etag"] == _etag(tiles)        # so the browser can tell a file that was replaced by a shorter one


def test_etag_changes_when_the_file_changes(tiles):
    m = _map({"k1": tiles})
    first = _ask(m, id=1, key="k1", offset=0, length=8)[0]["etag"]
    tiles.write_bytes(DATA + b"more")
    second = _ask(m, id=2, key="k1", offset=0, length=8)[0]["etag"]
    assert first != second


# ---- requests that cannot be met

def _error(m, **request):
    reply, buffers = _ask(m, **request)
    # an error answer names the file's etag only when the request started after the end of the file
    assert set(reply) - {"etag"} == {"type", "id", "error"} and reply["type"] == "range_reply" and buffers == []
    assert ("etag" in reply) == reply["error"].startswith("the request starts at byte")
    assert reply["id"] == request.get("id")
    assert isinstance(reply["error"], str) and reply["error"] and "\n" not in reply["error"]
    return reply["error"]


def test_unknown_key(tiles):
    m = _map({"k1": tiles})
    assert _error(m, id=3, key="k9", offset=0, length=10) == "this map has no local file with the key 'k9'"
    # a path instead of a key is only an unknown key: nothing outside the table is read
    assert "no local file with the key" in _error(m, id=4, key=str(tiles), offset=0, length=10)
    assert "no local file with the key" in _error(m, id=5, key="../cells.pmtiles", offset=0, length=10)


def test_over_long_request(tiles):
    m = _map({"k1": tiles})
    assert widget.MAX_RANGE_BYTES == 32 * 1024 * 1024
    too = widget.MAX_RANGE_BYTES + 1
    assert _error(m, id=5, key="k1", offset=0, length=too) == (
        f"a request for {too} bytes is over the limit of {widget.MAX_RANGE_BYTES} bytes for one request")
    reply, buffers = _ask(m, id=6, key="k1", offset=0, length=widget.MAX_RANGE_BYTES)     # the limit itself is fine
    assert "error" not in reply and bytes(buffers[0]) == DATA


def test_deleted_file(tiles):
    m = _map({"k1": tiles})
    assert "error" not in _ask(m, id=1, key="k1", offset=0, length=10)[0]
    tiles.unlink()
    line = _error(m, id=2, key="k1", offset=0, length=10)
    assert line.startswith("the local file of this layer is no longer there") and "run the cell again" in line
    tiles.parent.rmdir()                                         # the folder gone too
    assert _error(m, id=3, key="k1", offset=0, length=10) == line


@pytest.mark.parametrize("request_", [
    {"id": 1, "key": "k1", "offset": -1, "length": 10},
    {"id": 2, "key": "k1", "offset": 0, "length": 0},
    {"id": 3, "key": "k1", "offset": 0, "length": -5},
    {"id": 4, "key": "k1", "offset": "0", "length": 10},
    {"id": 5, "key": "k1", "offset": 0.5, "length": 10},
    {"id": 6, "key": "k1", "offset": True, "length": 10},
    {"id": 7, "key": "k1", "offset": 0},
    {"id": 8, "key": None, "offset": 0, "length": 10},
    {"id": 9, "key": ["k1"], "offset": 0, "length": 10},
    {"id": 10, "offset": 0, "length": 10},
    {"key": "k1", "offset": 0, "length": 0},
])
def test_faulty_request(tiles, request_):
    m = _map({"k1": tiles})
    assert _error(m, **request_).startswith("a request for bytes needs a key")


def test_unreadable_file_and_folder(tiles, tmp_path):
    m = _map({"k1": tiles.parent, "k2": tiles})
    assert "could not be read" in _error(m, id=1, key="k1", offset=0, length=10)          # a folder
    if os.name != "nt" and os.geteuid() != 0:
        tiles.chmod(0)
        try:
            assert "could not be read" in _error(m, id=2, key="k2", offset=0, length=10)
        finally:
            tiles.chmod(0o644)


def test_no_error_line_holds_a_path(tiles):
    m = _map({"k1": tiles, "k2": tiles.parent / "never.pmtiles", "k3": tiles.parent})
    for i, request_ in enumerate([
            {"key": "k9", "offset": 0, "length": 1}, {"key": "k2", "offset": 0, "length": 1},
            {"key": "k3", "offset": 0, "length": 1}, {"key": "k1", "offset": 10 ** 9, "length": 1},
            {"key": "k1", "offset": 0, "length": 10 ** 9}, {"key": "k1", "offset": -1, "length": 1}]):
        line = _error(m, id=i, **request_)
        for part in (str(tiles.parent), "somewhere", "cells.pmtiles", "never.pmtiles", os.sep):
            assert part not in line, (line, part)
    assert "somewhere" not in json.dumps(m.message) and "_files" not in m.keys                # never sent to the page


def test_range_reply_never_raises(tiles):
    m = _map({"k1": tiles})
    for bad in (None, "range", 7, [], {}, {"type": "range"}):
        reply, buffers = m.range_reply(bad)
        assert reply["type"] == "range_reply" and reply["error"] and buffers == []
    m._files["k1"] = object()                                     # a table damaged by hand
    reply, buffers = m.range_reply({"id": 1, "key": "k1", "offset": 0, "length": 1})
    assert reply["id"] == 1 and reply["error"] and buffers == []


def test_other_messages_are_ignored(tiles):
    m = _map({"k1": tiles})
    for content in ({"type": "snapshot"}, {"id": 1, "key": "k1", "offset": 0, "length": 1}, "range", None, 3):
        m._handle_custom_msg(content, [])
    assert m.sent == []


# ---- one table per map

def test_two_maps_do_not_share_keys(tmp_path):
    a_file, b_file = tmp_path / "a.pmtiles", tmp_path / "b.pmtiles"
    a_file.write_bytes(b"PMTiles of map A")
    b_file.write_bytes(b"PMTiles of map B, and longer")
    files = {"k0": a_file}
    a, b = _map(files), _map({"k0": b_file, "k1": a_file})
    files["k5"] = b_file                                          # the table given is copied, not kept
    assert bytes(_ask(a, id=1, key="k0", offset=0, length=100)[1][0]) == b"PMTiles of map A"
    assert bytes(_ask(b, id=1, key="k0", offset=0, length=100)[1][0]) == b"PMTiles of map B, and longer"
    assert bytes(_ask(b, id=2, key="k1", offset=0, length=100)[1][0]) == b"PMTiles of map A"
    assert "no local file with the key 'k1'" in _error(a, id=2, key="k1", offset=0, length=100)
    assert "no local file with the key 'k5'" in _error(a, id=3, key="k5", offset=0, length=100)
    assert a.sent is not b.sent and len(a.sent) == 3 and len(b.sent) == 2
    assert not hasattr(widget, "_FILES"), "the table of files belongs to the map, not to the module"
    none = _map(None)
    assert "no local file" in _error(none, id=1, key="k0", offset=0, length=1)


# ---- a cell that is run again replaces its map

def test_a_cell_run_again_closes_its_earlier_map(monkeypatch):
    monkeypatch.setattr(widget, "_SHOWN", {})
    closed = []

    class Fake:
        def __init__(self, name):
            self.name = name

        def close(self):
            closed.append(self.name)

    a, b, c, d, e = (Fake(n) for n in "abcde")
    widget._replace_earlier(a, "cell-1", 3)
    widget._replace_earlier(b, "cell-1", 3)                      # two maps in one run of one cell: both stay
    widget._replace_earlier(c, "cell-2", 4)                      # another cell: untouched
    assert closed == []
    widget._replace_earlier(d, "cell-1", 5)                      # cell-1 run again
    assert closed == ["a", "b"]
    widget._replace_earlier(e, None, 6)                          # a cell that cannot be told: nothing is closed
    widget._replace_earlier(e, "cell-2", None)
    assert closed == ["a", "b"] and set(widget._SHOWN) == {"cell-1", "cell-2"}


# ---- from the description to the map

@pytest.fixture
def unit(tmp_path, monkeypatch):
    """A unit folder with a toy Catalog in data/single whose tile files start as PMTiles files do."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL",
              "CARTOAGENT_CLEAN_RUN"):
        monkeypatch.delenv(v, raising=False)
    folder = make_single(tmp_path / "data" / "single")
    for name in ("dapi.pmtiles", "seg-boundaries.pmtiles"):
        (folder / name).write_bytes(b"PMTiles" + name.encode())
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _view(**kw):
    return viewer.describe("data/single", bbox=[10, 5, 90, 45], scale=0.5, **kw)


def test_show_map_hands_local_layers_to_the_map(unit, monkeypatch, capsys):
    shown = []
    monkeypatch.setattr(widget, "_has_front_end", lambda: True)
    monkeypatch.setattr("IPython.display.display", lambda m, **kw: shown.append(m))
    m = widget.show_map(_view(layers=("dapi", "cells")))
    assert capsys.readouterr().out == ""                         # no "cannot show yet" line any more
    assert shown == [m] and isinstance(m, widget.Map)
    assert [layer["source"] for layer in m.message["layers"]] == [{"key": "k0"}, {"key": "k1"}]
    assert not any("local file" in n for n in m.message["notes"])
    assert str(unit) not in json.dumps(m.message) and ".pmtiles" not in json.dumps(m.message)
    m.sent = []
    m.send = lambda content, buffers=None: m.sent.append((content, list(buffers or [])))
    assert bytes(_ask(m, id=1, key="k0", offset=0, length=100)[1][0]) == b"PMTilesdapi.pmtiles"
    assert bytes(_ask(m, id=2, key="k1", offset=7, length=3)[1][0]) == b"seg"
    assert "no local file" in _error(m, id=3, key="k2", offset=0, length=1)


def test_availability_of_local_files(unit, monkeypatch):
    """`viewer.availability` says what `viewer.show_map` does: local tile files are shown; a local Run without tiles
    gives the one line saying why there is only the static image."""
    assert viewer.availability(_view(layers=("dapi", "cells"))) == (True, "")       # every layer a local file
    assert viewer.availability(_view(layers=("dapi",))) == (True, "")
    assert not hasattr(widget, "without_local_layers") and not hasattr(widget, "NO_LOCAL_LINE")
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(unit / "data" / "single"))
    monkeypatch.setitem(ds.access, "mode", "local-fic")                             # FICTURE2 output only
    resolve = R.resolve
    monkeypatch.setattr(R, "resolve", lambda desc, **kw: resolve(desc, ds=ds, **kw))
    ok, why = viewer.availability(_view(layers=("dapi", "cells")))
    assert not ok and "\n" not in why
    assert why == ("no map: this Dataset was opened as FICTURE2 output only (local-fic), which has no tiles; "
                   "the static image is shown.")


def test_a_local_file_that_is_not_pmtiles_is_left_out_when_the_map_is_made(unit):
    folder = unit / "data" / "single"
    (folder / "seg-boundaries.pmtiles").write_bytes(b"<html>not tiles</html>")
    r = R.resolve(_view(layers=("dapi", "cells")), base=unit)
    assert r.ok and [layer["kind"] for layer in r.message["layers"]] == ["raster"]
    assert r.notes == ["the file of the cell outlines of 'seg' is not a PMTiles file; the map leaves it out"]
    assert r.files == {"k0": (folder / "dapi.pmtiles").resolve()}            # the other file is never handed out
    (folder / "dapi.pmtiles").write_bytes(b"PMT")
    r = R.resolve(_view(layers=("dapi",)), base=unit)
    assert not r.ok and "the file of raster 'dapi' is not a PMTiles file" in r.why and r.files == {}
    (folder / "dapi.pmtiles").write_bytes(b"")
    r = R.resolve(_view(layers=("dapi",)), base=unit)
    assert not r.ok and "the file of raster 'dapi' is missing or empty" in r.why


# ---- the browser's side of the channel (cartoagent/viewer/js/src/sources.mjs), run with node

def test_the_id_of_a_request_comes_back_unchanged(tiles):
    """The browser's ids are texts ("<random part>:<count>"); the kernel hands them back as they are."""
    m = _map({"k1": tiles})
    assert _ask(m, id="4fz1k9:12", key="k1", offset=0, length=4)[0]["id"] == "4fz1k9:12"
    assert _ask(m, id="4fz1k9:13", key="k9", offset=0, length=4)[0]["id"] == "4fz1k9:13"


SOURCES_CHECK = r"""
import assert from "node:assert/strict";
const { KernelSource, KERNEL_MAX_BYTES, newStats } = await import(process.argv[2]);

// a widget as the page sees it: every drawing has its own `model` object, and all of them hear every answer
function widget() {
  const drawings = [];
  const w = { sent: [], broken: false,
    drawing() {
      const on = {};
      const model = { on: (name, f) => { (on[name] = on[name] || []).push(f); },
        send: (msg) => { if (w.broken) throw new Error("Cannot send"); w.sent.push(msg); } };
      drawings.push(on);
      return model;
    },
    answer(msg, buffers) { for (const on of drawings) for (const f of on["msg:custom"] || []) f(msg, buffers); },
    close() { for (const on of drawings) for (const f of on["comm:close"] || []) f(); } };
  return w;
}
const bytes = (...v) => new Uint8Array(v).buffer;
const tick = () => new Promise((r) => setTimeout(r, 0));
const line = async (p) => { try { await p; } catch (e) { return String(e.message); } return null; };

{ // an answer, and an error answer
  const w = widget(), stats = newStats(), s = new KernelSource("k1", w.drawing(), stats, null, "m1/k1");
  assert.equal(s.getKey(), "m1/k1");
  const p = s.getBytes(10, 3);
  assert.deepEqual({ ...w.sent[0], id: 0 }, { type: "range", id: 0, key: "k1", offset: 10, length: 3 });
  assert.match(w.sent[0].id, /^[0-9a-z]+:1$/);
  w.answer({ type: "range_reply", id: w.sent[0].id, etag: "e1" }, [new Uint8Array([1, 2, 3])]);
  const r = await p;
  assert.deepEqual([...new Uint8Array(r.data)], [1, 2, 3]);
  assert.equal(r.etag, "e1");
  assert.deepEqual(stats, { http_requests: 0, http_bytes: 0, channel_requests: 1, channel_bytes: 3 });
  const q = s.getBytes(0, 5);
  w.answer({ type: "range_reply", id: w.sent[1].id, error: "this map has no local file with the key 'k1'" }, []);
  assert.equal(await line(q), "this map has no local file with the key 'k1'");
  const n = s.getBytes(0, 5);
  w.answer({ type: "range_reply", id: w.sent[2].id, etag: "e1" }, []);
  assert.equal(await line(n), "the kernel answered without data");
  assert.equal(stats.channel_requests, 1);
}
{ // a request that is too long is not sent
  const w = widget(), s = new KernelSource("k1", w.drawing(), newStats());
  assert.match(await line(s.getBytes(0, KERNEL_MAX_BYTES + 1)), /is over the limit of 33554432 bytes/);
  const small = new KernelSource("k1", w.drawing(), newStats(), 100);
  assert.match(await line(small.getBytes(0, 101)), /is over the limit of 100 bytes/);
  assert.equal(w.sent.length, 0);
}
{ // aborted before and after sending
  const w = widget(), stats = newStats(), s = new KernelSource("k1", w.drawing(), stats);
  const before = new AbortController();
  before.abort();
  await assert.rejects(s.getBytes(0, 5, before.signal), { name: "AbortError" });
  assert.equal(w.sent.length, 0);
  const after = new AbortController();
  const p = s.getBytes(0, 5, after.signal);
  after.abort();
  await assert.rejects(p, { name: "AbortError" });
  w.answer({ type: "range_reply", id: w.sent[0].id, etag: "e1" }, [bytes(1)]);     // too late: not counted
  assert.equal(stats.channel_requests, 0);
}
{ // one widget drawn twice: both drawings hear every answer, and each takes only its own
  const w = widget(), a = new KernelSource("k1", w.drawing(), newStats()), b = new KernelSource("k1", w.drawing(), newStats());
  const pa = a.getBytes(0, 1), pb = b.getBytes(100, 1);
  assert.notEqual(w.sent[0].id, w.sent[1].id);
  w.answer({ type: "range_reply", id: w.sent[1].id, etag: "e" }, [bytes(22)]);
  w.answer({ type: "range_reply", id: w.sent[0].id, etag: "e" }, [bytes(11)]);
  assert.deepEqual([...new Uint8Array((await pa).data)], [11]);
  assert.deepEqual([...new Uint8Array((await pb).data)], [22]);
  // two sources of one drawing share its count
  const m = w.drawing(), c = new KernelSource("k0", m, newStats()), d = new KernelSource("k1", m, newStats());
  c.getBytes(0, 1).catch(() => {}); d.getBytes(0, 1).catch(() => {});
  assert.equal(w.sent[2].id.split(":")[0], w.sent[3].id.split(":")[0]);
  assert.deepEqual([w.sent[2].id.split(":")[1], w.sent[3].id.split(":")[1]], ["1", "2"]);
}
{ // an answer that comes late (the kernel was busy) is still taken: there is no time limit
  const w = widget(), stats = newStats(), s = new KernelSource("k1", w.drawing(), stats);
  let state = "waiting";
  const p = s.getBytes(0, 2).then((r) => { state = "answered"; return r; }, () => { state = "failed"; });
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(state, "waiting");
  w.answer({ type: "range_reply", id: w.sent[0].id, etag: "e" }, [bytes(5, 6)]);
  assert.equal((await p).data.byteLength, 2);
  assert.equal(state, "answered");
}
{ // the kernel is gone: sending fails, and every waiting request ends with the one line
  const w = widget(), s = new KernelSource("k1", w.drawing(), newStats());
  const waiting = s.getBytes(0, 2);
  w.broken = true;
  const failed = await line(s.getBytes(2, 2));
  assert.match(failed, /^this map is no longer connected to the kernel .*run the cell again/);
  assert.equal(await line(waiting), failed);
}
{ // the widget was closed (the cell was run again): waiting requests end, later ones are not sent
  const w = widget(), s = new KernelSource("k1", w.drawing(), newStats());
  const waiting = s.getBytes(0, 2);
  w.close();
  assert.match(await line(waiting), /no longer connected to the kernel/);
  assert.match(await line(s.getBytes(0, 2)), /no longer connected to the kernel/);
  assert.equal(w.sent.length, 1);
}
{ // the file was replaced: the etag of the answer is not the one the header was read with
  const w = widget(), stats = newStats(), s = new KernelSource("k1", w.drawing(), stats);
  const same = s.getBytes(0, 1, undefined, "e1");
  w.answer({ type: "range_reply", id: w.sent[0].id, etag: "e1" }, [bytes(1)]);
  assert.equal((await same).etag, "e1");
  const other = s.getBytes(0, 1, undefined, "e1");
  w.answer({ type: "range_reply", id: w.sent[1].id, etag: "e2" }, [bytes(1)]);
  const e = await other.then(() => null, (x) => x);
  assert.equal(e && e.constructor.name, "EtagMismatch");          // pmtiles then reads header and directories again
  assert.match(e.message, /changed while it was being read/);
  assert.equal(stats.channel_requests, 1);
  // replaced by a shorter file: the request starts after its end; the error answer names the new etag
  const past = s.getBytes(900, 1, undefined, "e1");
  w.answer({ type: "range_reply", id: w.sent[2].id, etag: "e2", error: "the request starts at byte 900, after the end" }, []);
  const e2 = await past.then(() => null, (x) => x);
  assert.equal(e2 && e2.constructor.name, "EtagMismatch");
  // the same error answer for a file that did not change stays an error line
  const plain = s.getBytes(900, 1, undefined, "e2");
  w.answer({ type: "range_reply", id: w.sent[3].id, etag: "e2", error: "the request starts at byte 900, after the end" }, []);
  assert.match(await line(plain), /after the end/);
}
await tick();
console.log("sources ok");
"""


def test_the_browser_side_of_the_channel(tmp_path):
    """sources.mjs with a stand-in for the widget: an answer, an error answer, a request that is too long,
    aborted before and after sending, one widget drawn twice, a late answer, a kernel that is gone, a closed
    widget, a replaced file. Skipped without node 18+ or without the installed packages of the map's
    JavaScript (`npm --prefix cartoagent/viewer/js ci`)."""
    import shutil
    import subprocess
    js = Path(widget.__file__).resolve().parent / "js"
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    if not (js / "node_modules" / "pmtiles").is_dir():
        pytest.skip("the packages of the map's JavaScript are not installed (npm --prefix cartoagent/viewer/js ci)")
    script = tmp_path / "check.mjs"
    script.write_text(SOURCES_CHECK)
    r = subprocess.run([node, str(script), (js / "src" / "sources.mjs").as_uri()], capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0 and "sources ok" in r.stdout, (r.stdout + r.stderr)[-3000:]
