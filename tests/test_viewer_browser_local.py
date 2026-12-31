"""The map of local files in JupyterLab: tiles read over the map's own channel (cartoagent/viewer/widget.py).

Opt-in: CARTOAGENT_BROWSER_TESTS=1; markers `browser` and `network`; skipped with a reason unless anywidget,
jupyterlab and playwright import and the `pmtiles` program (go-pmtiles) is installed.

The data is a small piece of the public IgAN kidney Dataset on CartoStore, cut once with `pmtiles extract` into
a temporary folder that lies OUTSIDE the folder JupyterLab serves: the DAPI image (raster tiles, up to zoom 17)
and the cell outlines (vector tiles), with a small Catalog beside them. The network is used for that cut only;
the map itself reads nothing from the network. To skip the cut (about a minute), name a folder that already
holds `dapi.pmtiles` and `xeniumranger-boundaries.pmtiles` of this frame in CARTOAGENT_BROWSER_LOCAL_TILES.

Checked:

  1. the map of the local Catalog draws: both headers read, the tile size read from one raster tile, lit
     pixels, cell outlines after zooming in; every byte came over the channel; the browser asked no web server
     for a tile (no request names a tile file, none leaves the Jupyter address); no path is in the message
  2. the same through one forwarded port, the way a notebook on a remote machine is reached: the browser may
     talk to one port only, and that port is not the one JupyterLab listens on
  3. while a long cell is running in the same kernel (waiting, working in pure Python, waiting for a program,
     and two cells that sit in long C calls), the map is moved to tiles it has not read: how long until they
     are drawn, and whether the cell was still running then. The numbers are written to `busy.json`. For the
     first three kinds the tiles must be drawn while the cell runs; for the C-call cells the numbers are only
     written down (there the map may have to wait until the cell ends), and the tiles must be drawn in the end
  4. a local file deleted while the map is open gives one plain line under the map, and no path
  5. one map shown in two cells: both drawings are moved at the same moment to different places and each
     shows what it shows when moved alone; the same after the page was loaded again
  6. a local file replaced while the map is open: the map reads the new file (its header and directories
     again), without an error line

Screenshots and `busy.json` are written to the folder named by CARTOAGENT_BROWSER_SHOTS, or to the test's
temporary folder.
"""
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
from pathlib import Path

import pytest

from helpers.live import BULL2024

ROOT = Path(__file__).resolve().parent.parent
DATASET = BULL2024                 # public, on CartoStore (the id is kept in tests/helpers/live.py)
FRAME = [600.0, 3000.0, 1400.0, 3500.0]                     # Catalog µm
SCALE = 1.25                                                # µm per pixel: the static image is 640 x 400
CUT = [450.0, 2800.0, 1550.0, 3700.0]                       # the piece that is cut out, µm
RASTER_MAXZOOM = 17                                         # keeps the cut small (about 7 MB)
TILES = ("dapi.pmtiles", "xeniumranger-boundaries.pmtiles")
CELL_SECONDS = 12                                           # how long each long cell runs

VIEW = ("from cartoagent import viewer\n"
        "desc = viewer.describe({dataset!r}, bbox={frame!r}, scale={scale!r}, layers=('dapi', 'cells'))\n"
        "m = viewer.show_map(desc)\n")
STATE = ("s = m.status\n"
         "print('loaded', s.get('loaded'), 'errors', len(s.get('errors', [])), 'tile px', s.get('tile_px'),\n"
         "      'http', s['bytes']['http_requests'], 'channel', s['bytes']['channel_requests'] > 0)\n"
         "m.print_view()\n")
LONG_CELLS = {
    "waiting (time.sleep)":
        f"import time\ntime.sleep({CELL_SECONDS})\nprint('done')\n",
    "working in pure Python (a loop that never waits)":
        f"import time\nend = time.time() + {CELL_SECONDS}\nn = 0\nwhile time.time() < end:\n    n += 1\nprint('done')\n",
    "waiting for a program (subprocess.run)":
        f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'import time; time.sleep({CELL_SECONDS})'])\n"
        "print('done')\n",
}
# cells that sit in C calls, which keep the interpreter to themselves: only measured, see the top of this file
C_CALL_CELLS = {
    "many C calls of about half a second (sum(range(30e6)) in a loop)":
        f"import time\nend = time.time() + {CELL_SECONDS}\nn = 0\nwhile time.time() < end:\n"
        "    n += sum(range(30_000_000))\nprint('done')\n",
    "one long C call (sum(range(1e9)))":
        "x = sum(range(1_000_000_000))\nprint('done')\n",
}
# where the map is moved to for each measurement: (x, y in µm, zoom levels closer in than the first view).
# Four places on tissue two levels closer in, one below the other and 250 µm apart (the first and the last lie
# outside the frame, inside the cut piece); then the middle of the frame one level closer in and one level
# further out. So each move needs tiles no earlier view has read.
PLACES = {"kernel idle": (1250.0, 2880.0, 2), "waiting (time.sleep)": (1250.0, 3130.0, 2),
          "working in pure Python (a loop that never waits)": (1250.0, 3380.0, 2),
          "waiting for a program (subprocess.run)": (1250.0, 3630.0, 2),
          "many C calls of about half a second (sum(range(30e6)) in a loop)": (1250.0, 3250.0, 1),
          "one long C call (sum(range(1e9)))": (1250.0, 3250.0, -1)}
SMALLER = [1000.0, 3250.0, 1550.0, 3700.0]                  # the piece of the file that replaces another, µm


# ---- the local data ---------------------------------------------------------------------------------------

def _extract(source, out, box_um, *more):
    """`pmtiles extract` of the piece `box_um` (µm) of one tile file (a URL or a local file)."""
    from cartoagent.viewer import coords
    a, b = coords.um_to_lonlat(box_um[0], box_um[1]), coords.um_to_lonlat(box_um[2], box_um[3])
    bbox = ",".join(f"{v:.9f}" for v in (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
    r = subprocess.run(["pmtiles", "extract", str(source), str(out), f"--bbox={bbox}", *more],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0 and Path(out).stat().st_size > 10000, r.stderr[-1500:]


def _cut_tiles(folder):
    """Cut the piece CUT of the public Dataset's DAPI and cell-outline tiles into `folder` (network)."""
    from cartoagent.dataset import open_dataset, to_https
    from cartoagent.viewer import host
    ds = open_dataset(DATASET)
    refs = {"dapi.pmtiles": (ds.raster_pmtiles("dapi"), ["--maxzoom", str(RASTER_MAXZOOM)]),
            "xeniumranger-boundaries.pmtiles": (host.cells_ref(ds, "xeniumranger")[0], [])}
    for name, (ref, more) in refs.items():
        _extract(to_https(ref), folder / name, CUT, *more)
    return ds.bbox()


def _local_catalog(folder, tiles_from, bbox):
    """A small Catalog around the two cut tile files: a DAPI basemap and one cell model."""
    import yaml
    folder.mkdir(parents=True)
    for name in TILES:
        shutil.copyfile(tiles_from / name, folder / name)
    (folder / "catalog.yaml").write_text(yaml.safe_dump({"id": folder.name, "assets": {
        "factors": [{"id": "xeniumranger", "decode_id": "xeniumranger", "cells_id": "xeniumranger",
                     "pmtiles": {"boundaries": "xeniumranger-boundaries.pmtiles"}}],
        "basemap": {"dapi": "dapi.pmtiles"}}}, sort_keys=False))
    (folder / "metainfo.yaml").write_text(yaml.safe_dump({"size": dict(zip(("xmin", "ymin", "xmax", "ymax"),
                                                                           (str(v) for v in bbox)))}))


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    """A private JupyterLab, a headless browser, the local data and the notebooks of this file. Always stopped
    at the end."""
    pytest.importorskip("anywidget")
    pytest.importorskip("jupyterlab")
    pytest.importorskip("playwright")
    if not shutil.which("pmtiles"):
        pytest.skip("the pmtiles program (go-pmtiles) is not installed; it cuts the local test data")
    from helpers import lab as L
    base = tmp_path_factory.mktemp("viewer_local")
    root, outside = base / "root", base / "outside"
    root.mkdir()
    ready = os.environ.get("CARTOAGENT_BROWSER_LOCAL_TILES")
    if ready and all((Path(ready) / name).is_file() for name in TILES):
        tiles, bbox = Path(ready), (4.71, 6.53, 1835.01, 7951.81)
    else:
        tiles = base / "cut"
        tiles.mkdir()
        bbox = _cut_tiles(tiles)
    for name in ("kidney-cut", "kidney-gone", "kidney-replaced"):
        _local_catalog(outside / name, tiles, bbox)
    # another DAPI file of the same place with fewer tiles, so that its tiles lie at other positions in the file
    _extract(tiles / "dapi.pmtiles", outside / "other-dapi.pmtiles", SMALLER)
    assert (outside / "other-dapi.pmtiles").stat().st_size < (tiles / "dapi.pmtiles").stat().st_size
    view = VIEW.format(dataset="../outside/kidney-cut", frame=FRAME, scale=SCALE)
    L.write_notebook(root / "local.ipynb", [view, STATE])
    L.write_notebook(root / "port.ipynb", [view, STATE])
    L.write_notebook(root / "busy.ipynb", [view, *LONG_CELLS.values(), *C_CALL_CELLS.values()])
    L.write_notebook(root / "twice.ipynb", [view, "from IPython.display import display\ndisplay(m)\n"])
    L.write_notebook(root / "replaced.ipynb", [
        VIEW.format(dataset="../outside/kidney-replaced", frame=FRAME, scale=SCALE),
        "import os\nos.replace('../outside/other-dapi.pmtiles', '../outside/kidney-replaced/dapi.pmtiles')\n"
        "print('replaced')\n", STATE])
    L.write_notebook(root / "gone.ipynb", [
        VIEW.format(dataset="../outside/kidney-gone", frame=FRAME, scale=SCALE),
        "import os\nos.remove('../outside/kidney-gone/xeniumranger-boundaries.pmtiles')\nprint('removed')\n", STATE])
    shots = Path(os.environ.get("CARTOAGENT_BROWSER_SHOTS") or base / "shots")
    shots.mkdir(parents=True, exist_ok=True)

    class Session:
        pass
    s = Session()
    s.L, s.shots, s.root, s.outside = L, shots, root, outside
    with L.running_lab(root, base / "work") as lab, L.browser() as b:
        s.lab, s.browser = lab, b
        yield s
    assert L.port_is_free(lab.port), f"port {lab.port} is still in use"


# ---- small helpers ----------------------------------------------------------------------------------------

def _hook(i=0):
    return f"(window.__cartoagentMaps || [])[{i}]"


def _pixels(page, session, name, i=0):
    """The pixels of the box of map `i` (the switches and the scale bar hidden)."""
    import numpy as np
    from PIL import Image
    sel = "'.cartoagent-map-panel, .cartoagent-map-scale'"
    page.evaluate(f"(() => {{ for (const e of {_hook(i)}.box.querySelectorAll({sel})) e.style.visibility = 'hidden'; }})()")
    path = session.L.shot(page, session.shots / f"{name}.png", i)
    page.evaluate(f"(() => {{ for (const e of {_hook(i)}.box.querySelectorAll({sel})) e.style.visibility = 'visible'; }})()")
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def _open(session, notebook, lab=None):
    L = session.L
    page = L.open_notebook(session.browser, lab or session.lab, notebook)
    try:
        L.run_cell(page, 0)
        L.wait_for_maps(page, 1)
    except Exception:
        page.screenshot(path=str(session.shots / f"FAILED_{Path(notebook).stem}.png"))
        raise
    return page


def _status(page):
    return page.evaluate(f"JSON.parse(JSON.stringify({_hook()}.status))")


def _lit(page, session, name):
    """The share of pixels of the map box that are not dark (the switches and the scale bar hidden)."""
    return float((_pixels(page, session, name).max(axis=2) > 40).mean())


def _tile_requests(page):
    """The requests of the page that name a tile file or leave for a bucket."""
    return [(s, u) for s, u in page.responses if ".pmtiles" in u or "cartostore" in u or "amazonaws" in u]


def _check_local_map(page, session, name):
    """What every map of the local Catalog must show; returns its status."""
    st = _status(page)
    assert st["loaded"] is True and st["errors"] == [], st
    assert st["headers"]["l0"]["tile_type"] in ("png", "jpeg", "webp")
    assert st["headers"]["l1"]["tile_type"] == "mvt" and st["headers"]["l1"]["source_layer"]
    assert st["tile_px"] == {"l0": 512}                    # read from one raster tile that came over the channel
    assert st["box"] == [640, 400] and st["um_per_px"] == pytest.approx(SCALE)
    assert st["bytes"]["http_requests"] == 0 and st["bytes"]["http_bytes"] == 0
    assert st["bytes"]["channel_requests"] > 0 and st["bytes"]["channel_bytes"] > 100000
    assert _lit(page, session, name) > 0.05, "the map is dark"
    # cell outlines after zooming in on tissue
    from cartoagent.viewer import coords
    page.evaluate(f"{_hook()}.map.jumpTo({{center: {list(coords.um_to_lonlat(1250, 3250))!r}, "
                  f"zoom: {_hook()}.map.getZoom() + 2}})")
    session.L.settle(page)
    assert page.evaluate(f"{_hook()}.map.queryRenderedFeatures({{layers: ['l1']}}).length") > 0
    session.L.shot(page, session.shots / f"{name}_zoomed_in.png")
    page.evaluate(f"{_hook()}.reset()")
    session.L.settle(page)
    assert _status(page)["errors"] == []
    assert not page.console_errors, page.console_errors
    return _status(page)


# ---- 1. the local route ------------------------------------------------------------------------------------

@pytest.mark.browser
@pytest.mark.network
def test_local_files_are_read_over_the_channel(session):
    L = session.L
    page = _open(session, "local.ipynb")
    try:
        st = _check_local_map(page, session, "local_map")
        # no web server was asked for a tile, and nothing left the Jupyter address
        assert _tile_requests(page) == []
        assert all(u.startswith(session.lab.base + "/") or u.startswith(("data:", "blob:")) for _, u in page.responses), \
            sorted({u.split("?")[0] for _, u in page.responses if not u.startswith(session.lab.base)})[:5]
        # the message in the page holds keys only: no folder, no file name
        text = page.evaluate(f"JSON.stringify({_hook()}.message)")
        assert '"key":"k0"' in text and '"key":"k1"' in text
        for part in ("kidney-cut", "outside", ".pmtiles", str(session.outside)):
            assert part not in text, part
        out = L.cell_text(page, 0)
        assert out.startswith("map: dapi, cells; frame 600 3000 1400 3500 µm; orientation raw")
        assert re.search(r"data read: [\d.]+ (kB|MB) from local files in \d+ requests", out), out
        assert "cannot show yet" not in out
        # the Python side has what the browser reported
        L.run_cell(page, 1)
        said = L.cell_text(page, 1).replace("\xa0", " ")
        assert "loaded True errors 0 tile px {'l0': 512} http 0 channel True" in said
        assert "--bbox 600.0 3000.0 1400.0 3500.0   centre 1000.0 3250.0   1.2500 µm per pixel" in said
        print(f"local map: {st['bytes']['channel_requests']} requests, {st['bytes']['channel_bytes']} bytes over the channel")
    finally:
        page.context.close()


# ---- 2. one forwarded port ---------------------------------------------------------------------------------

class Forward:
    """A plain forwarder: listens on a free loopback port and passes every connection on to `to_port`. It
    stands in for `ssh -L <port>:localhost:<to_port>`."""

    def __init__(self, to_port):
        self.to_port, self._open, self._stopping = to_port, [], False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stopping:
            try:
                a, _ = self.sock.accept()
            except OSError:
                return
            try:
                b = socket.create_connection(("127.0.0.1", self.to_port), timeout=10)
                b.settimeout(None)
            except OSError:
                a.close()
                continue
            self._open += [a, b]
            for src, dst in ((a, b), (b, a)):
                threading.Thread(target=self._pipe, args=(src, dst), daemon=True).start()

    @staticmethod
    def _pipe(src, dst):
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for s in (src, dst):
                with contextlib.suppress(OSError):
                    s.shutdown(socket.SHUT_RDWR)

    def stop(self):
        self._stopping = True
        with contextlib.suppress(OSError):
            self.sock.close()
        for s in self._open:
            with contextlib.suppress(OSError):
                s.close()


@pytest.mark.browser
@pytest.mark.network
def test_local_files_through_one_forwarded_port(session):
    """The browser may reach one port only, a forwarded one; JupyterLab's own port and everything else is
    refused. The map of local files still draws: the tiles travel with the notebook's own connection."""
    L = session.L
    fwd = Forward(session.lab.port)
    allowed = f"127.0.0.1:{fwd.port}"

    # the same JupyterLab, seen through the forwarded port
    url = f"http://{allowed}/lab/tree/port.ipynb?token={session.lab.token}&reset"
    refused, sockets = [], []

    def guard(route):
        asked = route.request.url
        if asked.startswith((f"http://{allowed}/", "data:", "blob:")):
            route.continue_()
        else:
            refused.append(asked)
            route.abort()

    ctx =session.browser.new_context(viewport={"width": 1400, "height": 1100}, device_scale_factor=1)
    ctx.route("**/*", guard)
    page = ctx.new_page()
    page.responses, page.console_errors = [], []
    page.on("response", lambda r: page.responses.append((r.status, r.url)))
    page.on("websocket", lambda ws: sockets.append(ws.url))
    try:
        session.lab.stop_kernels()
        page.goto(url)
        page.wait_for_selector(".jp-Notebook .jp-Cell", timeout=90000)
        page.wait_for_function(
            "(() => { const w = window.jupyterapp && window.jupyterapp.shell && window.jupyterapp.shell.currentWidget; "
            "const s = w && w.sessionContext && w.sessionContext.session; "
            "return s && s.kernel && s.kernel.status === 'idle'; })()", timeout=90000)
        L.run_cell(page, 0)
        L.wait_for_maps(page, 1)
        st = _check_local_map(page, session, "port_map")
        assert _tile_requests(page) == []
        assert page.responses and all(u.startswith((f"http://{allowed}/", "data:", "blob:")) for _, u in page.responses)
        assert sockets and all(u.startswith(f"ws://{allowed}/") for u in sockets), sockets
        assert not any(f":{session.lab.port}/" in u for u in refused), refused       # nothing even tried the other port
        assert fwd.port != session.lab.port
        L.run_cell(page, 1)
        assert "loaded True errors 0 tile px {'l0': 512} http 0 channel True" in L.cell_text(page, 1)
        print(f"through port {fwd.port} only: {st['bytes']['channel_requests']} requests, "
              f"{st['bytes']['channel_bytes']} bytes over the channel; {len(refused)} other requests refused")
    except Exception:
        with contextlib.suppress(Exception):
            page.screenshot(path=str(session.shots / "FAILED_port.png"))
        raise
    finally:
        ctx.close()
        session.lab.stop_kernels()
        fwd.stop()
    assert L.port_is_free(fwd.port), f"the forwarded port {fwd.port} is still in use"


# ---- 3. while a cell is running -----------------------------------------------------------------------------

def _start_cell(page, index):
    """Start one cell and return at once, while it runs."""
    page.evaluate(
        "(i) => { const nb = window.jupyterapp.shell.currentWidget.content; nb.activeCellIndex = i; "
        "window.jupyterapp.commands.execute('notebook:run-cell'); }", index)


def _move_and_time(page, place, limit_s=CELL_SECONDS + 30):
    """Move the map to a place whose tiles it has not read. Returns how many byte requests the move made, the
    seconds from the move until the last of them was answered, and the seconds until every tile of the new view
    was drawn (`drawn` false when that did not happen within the limit)."""
    from cartoagent.viewer import coords
    return page.evaluate(
        f"""async ([lon, lat, limit, closer]) => {{
          const h = {_hook()}; const stats = h.status.bytes; const before = {{...stats}};
          const sleep = (ms) => new Promise(r => setTimeout(r, ms));
          const kernel = () => window.jupyterapp.shell.currentWidget.sessionContext.session.kernel.status;
          const at_start = kernel();
          const t = performance.now();
          h.map.jumpTo({{center: [lon, lat], zoom: h.home_zoom + closer}});
          let seen = stats.channel_requests, last_reply = null, quiet_since = null, drawn = null;
          while (performance.now() - t < limit * 1000) {{
            const now = performance.now();
            if (stats.channel_requests !== seen) {{ seen = stats.channel_requests; last_reply = now; quiet_since = null; drawn = null; }}
            const still = h.map.loaded() && h.map.areTilesLoaded() && !h.map.isMoving();
            if (!still) {{ quiet_since = null; drawn = null; }}
            else {{
              if (quiet_since === null) {{ quiet_since = now; drawn = now; }}
              if (now - quiet_since > 600) break;          // nothing asked and nothing answered for a while
            }}
            await sleep(5);
          }}
          const done = quiet_since !== null;
          return {{drawn: done, requests: stats.channel_requests - before.channel_requests,
                  bytes: stats.channel_bytes - before.channel_bytes,
                  seconds_to_last_answer: last_reply === null ? null : (last_reply - t) / 1000,
                  seconds_to_drawn: done ? (drawn - t) / 1000 : null,
                  kernel_at_start: at_start, errors: h.status.errors.length}}; }}""",
        [*coords.um_to_lonlat(*place[:2]), limit_s, place[2]])


@pytest.mark.browser
@pytest.mark.network
def test_map_answers_while_a_cell_is_running(session):
    """The map is moved to new tiles while a long cell runs in the same kernel. Written down for each kind of
    cell: seconds until the tiles are drawn, and whether the cell was still running then."""
    import ipykernel
    import jupyterlab
    L = session.L
    page = _open(session, "busy.ipynb")
    rows = []
    try:
        page.evaluate(f"(() => {{ const h = {_hook()}; h.home_zoom = h.map.getZoom(); }})()")
        row = _move_and_time(page, PLACES["kernel idle"])
        L.settle(page)
        rows.append({"cell": "none (kernel idle)", **row})
        for index, name in enumerate([*LONG_CELLS, *C_CALL_CELLS], start=1):
            _start_cell(page, index)
            page.wait_for_timeout(1500)
            row = _move_and_time(page, PLACES[name], limit_s=CELL_SECONDS + (30 if name in LONG_CELLS else 140))
            row["cell_still_running_when_drawn"] = "done" not in L.cell_text(page, index)
            row["must_be_drawn_while_the_cell_runs"] = name in LONG_CELLS
            rows.append({"cell": name, **row})
            L.shot(page, session.shots / f"busy_{index}.png")
            L.wait_kernel_idle(page, timeout=400000)
            L.settle(page)
            assert "done" in L.cell_text(page, index)
        for r in rows:
            for k in ("seconds_to_last_answer", "seconds_to_drawn"):
                r[k] = None if r[k] is None else round(r[k], 3)
        report = {"jupyterlab": jupyterlab.__version__, "ipykernel": ipykernel.__version__,
                  "cell_seconds": CELL_SECONDS, "rows": rows}
        (session.shots / "busy.json").write_text(json.dumps(report, indent=1))
        print(json.dumps(report, indent=1))
        # every move was drawn in the end, from the channel, without an error line
        for r in rows:
            assert r["drawn"] and r["requests"] > 0 and r["bytes"] > 0 and r["errors"] == 0, r
        checked = [r for r in rows[1:] if r["must_be_drawn_while_the_cell_runs"]]
        assert len(checked) == len(LONG_CELLS) and len(rows) == 1 + len(LONG_CELLS) + len(C_CALL_CELLS)
        for r in checked:
            assert r["kernel_at_start"] == "busy", r        # the cell really was running when the map was moved
        # with this JupyterLab and ipykernel the requests are answered while a cell waits, runs Python code or
        # waits for a program. During a cell that sits in C calls they may wait until the cell ends: those two
        # rows are only written down (JupyterLab may even still show the kernel as idle at their start)
        if _tuple(jupyterlab.__version__) >= (4, 4) and _tuple(ipykernel.__version__) >= (7, 0):
            for r in checked:
                assert r["cell_still_running_when_drawn"] and r["seconds_to_drawn"] < CELL_SECONDS - 3, r
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


def _tuple(version):
    return tuple(int(p) for p in re.findall(r"\d+", version)[:2])


# ---- 4. a file that goes away ------------------------------------------------------------------------------

@pytest.mark.browser
@pytest.mark.network
def test_deleted_local_file_gives_one_plain_line(session):
    L = session.L
    page = _open(session, "gone.ipynb")
    try:
        h = _hook()
        assert _status(page)["errors"] == []
        L.run_cell(page, 1)
        assert "removed" in L.cell_text(page, 1)
        from cartoagent.viewer import coords
        zoom = page.evaluate(f"{h}.map.getZoom()")
        for place in ((700.0, 3100.0), (1300.0, 3400.0), (1000.0, 3250.0)):    # closer in: new tiles of the deleted file
            page.evaluate(f"{h}.map.jumpTo({{center: {list(coords.um_to_lonlat(*place))!r}, zoom: {zoom + 2}}})")
            L.settle(page)
        page.wait_for_timeout(500)
        lines = page.locator(".cartoagent-map-error")
        assert lines.count() == 1, [lines.nth(i).inner_text() for i in range(lines.count())]
        text = lines.first.inner_text()
        assert text.startswith("layer 'cells': the local file of this layer is no longer there"), text
        assert "run the cell again" in text
        for part in ("kidney-gone", "outside", ".pmtiles", "/"):
            assert part not in text, text
        st = _status(page)
        assert len(st["errors"]) == 1 and st["bytes"]["http_requests"] == 0
        assert page.evaluate(f"{h}.map.getLayer('l0') != null")           # the image layer goes on
        L.shot(page, session.shots / "gone_one_line.png")
        L.run_cell(page, 2)
        assert "loaded True errors 1 " in L.cell_text(page, 2)
    finally:
        page.context.close()


# ---- 5. one map shown twice ----------------------------------------------------------------------------------

def _move_both_and_compare(page, session, name):
    """Move the two drawings at the same moment to two different places, then the first one alone to the place
    of the second. Returns the share of pixels in which the second drawing differs from the first moved alone."""
    import numpy as np
    from cartoagent.viewer import coords
    L = session.L
    for i in (0, 1):
        page.evaluate(f"{_hook(i)}.reset()")
        L.settle(page, i)
    p1, p2 = list(coords.um_to_lonlat(700.0, 3100.0)), list(coords.um_to_lonlat(1300.0, 3400.0))
    page.evaluate(f"""([p1, p2]) => {{ const a = {_hook(0)}, b = {_hook(1)}; const z = a.map.getZoom() + 2;
        a.map.jumpTo({{center: p1, zoom: z}}); b.map.jumpTo({{center: p2, zoom: z}}); }}""", [p1, p2])
    L.settle(page, 0)
    L.settle(page, 1)
    page.wait_for_timeout(500)
    together = _pixels(page, session, f"{name}_second_moved_together", 1)
    page.evaluate(f"([p2]) => {{ {_hook(0)}.map.jumpTo({{center: p2}}); }}", [p2])
    L.settle(page, 0)
    page.wait_for_timeout(500)
    alone = _pixels(page, session, f"{name}_first_moved_alone", 0)
    assert together.shape == alone.shape
    assert float((alone.max(axis=2) > 40).mean()) > 0.05, "the place is dark: nothing to compare"
    for i in (0, 1):
        assert page.evaluate(f"{_hook(i)}.status.errors") == []
    return float((np.abs(together - alone).max(axis=2) > 24).mean())


@pytest.mark.browser
@pytest.mark.network
def test_one_local_map_shown_twice(session):
    """`m = viewer.show_map(desc)` in one cell and `display(m)` in another: two drawings of one map. Both hear every
    answer of the kernel; each must take only the answers to its own requests."""
    L = session.L
    page = _open(session, "twice.ipynb")
    try:
        L.run_cell(page, 1)
        L.wait_for_maps(page, 2)
        assert page.evaluate(f"{_hook(0)}.id !== {_hook(1)}.id")
        assert _move_both_and_compare(page, session, "twice") < 0.01
        # the page loaded again: both drawings start together, on a kernel that still has the map
        page.evaluate("window.jupyterapp.commands.execute('docmanager:save')")
        page.wait_for_timeout(2000)
        page.reload()
        page.wait_for_selector(".jp-Notebook .jp-Cell", timeout=90000)
        L.wait_for_maps(page, 2)
        for i in (0, 1):
            st = page.evaluate(f"JSON.parse(JSON.stringify({_hook(i)}.status))")
            assert st["loaded"] is True and st["errors"] == [] and st["bytes"]["channel_requests"] > 0, st
        assert _move_both_and_compare(page, session, "twice_after_reload") < 0.01
        assert _tile_requests(page) == []
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


# ---- 6. a file that is replaced -------------------------------------------------------------------------------

@pytest.mark.browser
@pytest.mark.network
def test_replaced_local_file_is_read_again(session):
    """The DAPI file is replaced, while the map is open, by another file of the same place whose tiles lie at
    other positions. The map notices (the kernel's answers name another etag), reads the header and the
    directories of the new file and draws its tiles; reading the new file with the old directories would give
    broken tiles and an error line."""
    from cartoagent.viewer import coords
    L = session.L
    page = _open(session, "replaced.ipynb")
    try:
        h = _hook()
        before = _status(page)
        assert before["errors"] == []
        L.run_cell(page, 1)
        assert "replaced" in L.cell_text(page, 1)
        zoom = page.evaluate(f"{h}.map.getZoom()")
        for place in ((1300.0, 3550.0), (1150.0, 3350.0)):         # inside the new file, closer in: tiles not read yet
            page.evaluate(f"{h}.map.jumpTo({{center: {list(coords.um_to_lonlat(*place))!r}, zoom: {zoom + 2}}})")
            L.settle(page)
        page.wait_for_timeout(500)
        st = _status(page)
        assert st["errors"] == [], st["errors"]
        assert page.locator(".cartoagent-map-error").count() == 0
        assert st["bytes"]["channel_requests"] > before["bytes"]["channel_requests"]
        assert _lit(page, session, "replaced_new_file") > 0.05, "the tiles of the new file are not drawn"
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()
