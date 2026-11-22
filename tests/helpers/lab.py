"""Start and stop a private JupyterLab for the opt-in browser tests of the map (cartoagent.viewer), and drive
notebooks in it with Playwright.

    with running_lab(root, work) as lab:      # a JupyterLab on a free loopback port; always stopped at the end
        with browser() as b:                  # headless Chromium; always closed at the end
            page = open_notebook(b, lab, "one.ipynb")
            run_all(page)                     # or run_cell(page, 0)
            wait_for_maps(page, 1)

`root` is the folder JupyterLab serves (the notebooks are written there); `work` holds its configuration, data
and runtime folders, so nothing of the user's own Jupyter is read or written. The server listens on 127.0.0.1
only, with a token made for this run. `Lab.stop()` ends the server and its kernels and checks that the port is
free again.

Needs the packages of the extra `map-test` (anywidget, jupyterlab, playwright) and a Chromium installed for
Playwright (`.venv/bin/python -m playwright install chromium`).
"""
import contextlib
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAPS = "(window.__cartoagentMaps || [])"          # the hook each drawn map adds to the page (viewer/js/src/index.js)


def free_port():
    """A loopback port that is free now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_is_free(port):
    """True when nothing answers on this loopback port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) != 0


class Lab:
    """One private JupyterLab server."""

    def __init__(self, root, work):
        self.root, self.work = Path(root), Path(work)
        self.port, self.token, self.proc = None, None, None
        self.log = self.work / "jupyterlab.log"

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def url(self, notebook):
        return f"{self.base}/lab/tree/{notebook}?token={self.token}&reset"

    def _env(self):
        env = dict(os.environ)
        for name, sub in (("JUPYTER_CONFIG_DIR", "config"), ("JUPYTER_DATA_DIR", "data"),
                          ("JUPYTER_RUNTIME_DIR", "runtime"), ("JUPYTERLAB_SETTINGS_DIR", "settings"),
                          ("JUPYTERLAB_WORKSPACES_DIR", "workspaces"), ("IPYTHONDIR", "ipython")):
            (self.work / sub).mkdir(parents=True, exist_ok=True)
            env[name] = str(self.work / sub)
        env["JUPYTER_PREFER_ENV_PATH"] = "1"
        env.pop("CARTOAGENT_CLEAN_RUN", None)             # the kernels must show maps
        env.pop("CARTOAGENT_OFFLINE", None)
        # no news and no update check: nothing but the tiles is read from the network
        notify = self.work / "settings" / "@jupyterlab" / "apputils-extension"
        notify.mkdir(parents=True, exist_ok=True)
        (notify / "notification.jupyterlab-settings").write_text(
            json.dumps({"fetchNews": "false", "checkForUpdates": False}))
        # every cell is kept in the page, also when it is scrolled out of sight
        tracker = self.work / "settings" / "@jupyterlab" / "notebook-extension"
        tracker.mkdir(parents=True, exist_ok=True)
        (tracker / "tracker.jupyterlab-settings").write_text(json.dumps({"windowingMode": "none"}))
        return env

    def start(self, timeout=90):
        self.root.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.port, self.token = free_port(), secrets.token_hex(16)
        cmd = [sys.executable, "-m", "jupyterlab", "--no-browser", "--expose-app-in-browser",
               "--ServerApp.ip=127.0.0.1", f"--ServerApp.port={self.port}", "--ServerApp.port_retries=0",
               f"--IdentityProvider.token={self.token}", f"--ServerApp.root_dir={self.root}"]
        with open(self.log, "w") as log:
            self.proc = subprocess.Popen(cmd, env=self._env(), cwd=self.root, stdout=log, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"JupyterLab stopped while starting; see {self.log}:\n{self.log.read_text()[-2000:]}")
            try:
                with urllib.request.urlopen(f"{self.base}/api/status?token={self.token}", timeout=2) as r:
                    if r.status == 200:
                        return self
            except (urllib.error.URLError, OSError):
                time.sleep(0.3)
        self.stop()
        raise RuntimeError(f"JupyterLab did not answer on port {self.port} within {timeout} s; see {self.log}")

    def _api(self, path, method="GET"):
        req = urllib.request.Request(f"{self.base}{path}?token={self.token}", method=method)
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read()
        return json.loads(body) if body else None

    def stop_kernels(self):
        """End every session, so the next notebook starts a fresh kernel."""
        for s in self._api("/api/sessions") or []:
            with contextlib.suppress(urllib.error.URLError, OSError):
                self._api(f"/api/sessions/{s['id']}", method="DELETE")

    def stop(self, timeout=20):
        """End the server and its kernels. Returns True when the port is free afterwards."""
        if self.proc is None:
            return True
        if self.proc.poll() is None:
            with contextlib.suppress(Exception):
                self.stop_kernels()
            self.proc.terminate()
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass
        with contextlib.suppress(ProcessLookupError, PermissionError):      # anything left of its process group
            os.killpg(self.proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(timeout=10)
        end = time.time() + 10
        while time.time() < end and not port_is_free(self.port):
            time.sleep(0.2)
        return port_is_free(self.port)


@contextlib.contextmanager
def running_lab(root, work):
    lab = Lab(root, work).start()
    try:
        yield lab
    finally:
        free = lab.stop()
        assert free, f"port {lab.port} is still in use after JupyterLab was stopped"


@contextlib.contextmanager
def browser():
    """Headless Chromium with software WebGL (so it also runs on a machine without a GPU)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        try:
            yield b
        finally:
            b.close()


def write_notebook(path, cells):
    """Write a notebook with these code cells (a list of source texts)."""
    import nbformat
    nb = nbformat.v4.new_notebook()
    nb.cells = [nbformat.v4.new_code_cell(src) for src in cells]
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3 (ipykernel)", "language": "python"}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, str(path))
    return Path(path)


def open_notebook(b, lab, notebook, viewport=(1400, 1100), touch=False):
    """A new page showing the notebook, with a fresh kernel that is ready. The page records what it asked the
    network for: `page.responses` is a list of (status, url), `page.console_errors` a list of texts."""
    lab.stop_kernels()
    ctx = b.new_context(viewport={"width": viewport[0], "height": viewport[1]}, has_touch=touch,
                        device_scale_factor=1)
    page = ctx.new_page()
    page.responses, page.console_errors = [], []
    page.on("response", lambda r: page.responses.append((r.status, r.url)))
    page.on("console", lambda m: page.console_errors.append(m.text[:300]) if m.type == "error" else None)
    page.goto(lab.url(notebook))
    page.wait_for_selector(".jp-Notebook .jp-Cell", timeout=90000)
    page.wait_for_function("window.jupyterapp && window.jupyterapp.shell && window.jupyterapp.shell.currentWidget "
                           "&& window.jupyterapp.shell.currentWidget.sessionContext", timeout=90000)
    page.wait_for_function(
        "(() => { const k = window.jupyterapp.shell.currentWidget.sessionContext.session; "
        "return k && k.kernel && k.kernel.status === 'idle'; })()", timeout=90000)
    return page


def run_all(page):
    """Run every cell of the open notebook and wait until the kernel is idle again."""
    page.evaluate("window.jupyterapp.commands.execute('notebook:run-all-cells')")
    wait_kernel_idle(page)


def run_cell(page, index):
    """Run one cell of the open notebook (0 = the first) and wait until the kernel is idle again."""
    page.evaluate(
        "async (i) => { const nb = window.jupyterapp.shell.currentWidget.content; nb.activeCellIndex = i; "
        "await window.jupyterapp.commands.execute('notebook:run-cell'); }", index)
    wait_kernel_idle(page)


def wait_kernel_idle(page, timeout=180000):
    page.wait_for_timeout(300)
    page.wait_for_function(
        "(() => { const w = window.jupyterapp.shell.currentWidget; const s = w && w.sessionContext.session; "
        "return s && s.kernel && s.kernel.status === 'idle' "
        "&& ![...document.querySelectorAll('.jp-Notebook .jp-InputPrompt')].some(e => e.textContent.includes('*')); })()",
        timeout=timeout)


def wait_for_maps(page, n, timeout=120000):
    """Wait until `n` maps are drawn on the page and each has loaded its first view."""
    page.wait_for_function(f"{MAPS}.length >= {n} && {MAPS}.every(h => h.ready)", timeout=timeout)
    for i in range(n):
        settle(page, i)


def settle(page, i=0):
    """Wait until map `i` has stopped moving and has drawn every tile of its view."""
    page.evaluate(f"""async () => {{ const h = {MAPS}[{i}]; const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      await sleep(350); let n = 0;
      while ((h.map.isMoving() || !h.map.loaded() || !h.map.areTilesLoaded()) && n++ < 600) await sleep(50);
      await new Promise(r => {{ h.map.once('render', r); h.map.triggerRepaint(); }}); await sleep(150); return n; }}""")


def box_rect(page, i=0):
    """[left, top, width, height] of the box of map `i` in the page, after scrolling it into view."""
    page.evaluate(f"{MAPS}[{i}].box.scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(250)
    return page.evaluate(f"(() => {{ const r = {MAPS}[{i}].box.getBoundingClientRect(); "
                         f"return [r.left, r.top, r.width, r.height]; }})()")


def shot(page, path, i=0):
    """A screenshot of the box of map `i` (PNG). Returns the path."""
    x, y, w, h = box_rect(page, i)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), clip={"x": x, "y": y, "width": w, "height": h})
    return Path(path)


def cell_text(page, index):
    """The output text of cell `index` ('' when it has none)."""
    return page.evaluate(
        "(i) => { const c = document.querySelectorAll('.jp-Notebook .jp-Cell')[i]; "
        "const o = c && c.querySelector('.jp-Cell-outputArea'); return o ? o.innerText : ''; }", index)
