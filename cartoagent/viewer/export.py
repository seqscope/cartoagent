"""The map of a view description as one HTML page that opens from disk, with no JupyterLab (ADR 0016).

    to_html(desc, path, *, image=None, title=None, runbook=None) -> Path

The page is ONE local file and holds everything it needs:

- the map bundle `viewer/static/widget.js`, byte for byte the committed file, as base64 text;
- the map message of the description (`resolve.resolve`), as JSON;
- a small stand-in for the Jupyter widget model (the bundle only reads `message` and `height` from it and writes
  `status` and `view_text` to it), so the same bundle draws the map with the same controls;
- when `image` is given, the static image as a plain PNG, shown to the left of the map (below it on a narrow
  screen). The static image stays the record; the map is never the record;
- the licences of the software inside the bundle.

Nothing is loaded from elsewhere: no CDN, no script or style file beside the page. When the page is open, the
only requests that leave it are the byte ranges of the tiles, read by the browser from the public bucket; the
page itself names the addresses it may read from and the browser refuses every other (its Content-Security-Policy
line). The page is written to disk and never uploaded by cartoagent.

A layer read from a local file cannot be shown: a browser does not let a page opened from disk read other files,
and such a page has no kernel to ask. A description with such a layer is refused with one line and no file is
written; so is a description that has no map at all (the line of `resolve.resolve` says why).

The same description gives the same file, byte for byte: no time, no machine name and no path is written.

This file imports no anywidget, so a page can be written without the optional extra `cartoagent[map]`.
"""

import base64
import html
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from .description import ViewDescription

_STATIC = Path(__file__).parent / "static"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_TITLE = "Interactive map"
LOCAL_LINE = ("no page: {layers} read from a local file, and a page opened from disk cannot read local files "
              "(only layers of a Dataset in a public bucket can be shown on such a page); the static image is "
              "the record.")
NO_MAP_LINE = "no page: there is no map to put on it ({why})"

_CSS = """
html { background: #ffffff; color: #222222; }
body { margin: 0; padding: 16px; font: 14px/1.45 system-ui, sans-serif; background: #ffffff; color: #222222; }
h1 { font-size: 18px; margin: 0 0 4px; }
.line { margin: 0 0 12px; font-family: monospace; font-size: 12px; }
.pair { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; }
figure { margin: 0; min-width: 0; }
figure.static { flex: 0 1 auto; max-width: 100%; }
figure.static img { display: block; max-width: 100%; height: auto; }
figure.live { flex: 1 1 320px; }
figcaption { font-size: 12px; margin: 0 0 4px; opacity: 0.8; }
.problem { color: #b00020; }
details { margin-top: 20px; font-size: 12px; }
details pre { white-space: pre-wrap; font-size: 11px; }
"""

# The stand-in for the Jupyter widget model, and the start of the map. `send` is what a map uses to ask a kernel
# for bytes of a local file; this page has no kernel, and `to_html` refuses such layers before a page is written.
_START = """
const text = (id) => document.getElementById(id).textContent;
const values = { message: JSON.parse(text("cartoagent-map-message")), height: 0, status: {}, view_text: "" };
const heard = {};
const model = {
  get: (name) => values[name],
  set: (name, value) => { values[name] = value; },
  save_changes: () => {},
  on: (name, fn) => { (heard[name] = heard[name] || []).push(fn); },
  off: (name, fn) => { heard[name] = (heard[name] || []).filter((f) => f !== fn); },
  send: () => { throw new Error("this page has no kernel to read local files from"); },
};
const page = { model, values, drawn: false, problem: null };
window.__cartoagentPage = page;                       // for the browser test
try {
  const packed = atob(text("cartoagent-map-bundle").trim());
  const bytes = new Uint8Array(packed.length);
  for (let i = 0; i < packed.length; i++) bytes[i] = packed.charCodeAt(i);
  const bundle = await import(URL.createObjectURL(new Blob([bytes], { type: "text/javascript" })));
  await bundle.default.render({ model, el: document.getElementById("cartoagent-map") });
  page.drawn = true;
} catch (e) {
  page.problem = String((e && e.message) || e);
  const line = document.getElementById("cartoagent-map-problem");
  line.textContent = "The map could not be drawn in this browser (" + page.problem + "). The static image is the record.";
  line.hidden = false;
}
"""


def _error(msg):
    from . import host
    return host.UserFixableError(msg)


def _json_for_page(value):
    """JSON that is safe inside a <script> element (no character that could end the element or start a comment)."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    for ch, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        text = text.replace(ch, esc)
    return text


def _origins(message):
    """The addresses (scheme and host) the page reads tiles from, sorted."""
    found = set()
    for layer in message["layers"]:
        url = (layer.get("source") or {}).get("url")
        if url:
            parts = urlsplit(url)
            found.add(f"{parts.scheme}://{parts.netloc}")
    return sorted(found)


def _policy(message):
    """The Content-Security-Policy of the page: its own inline code and the bundle (a blob), inline styles,
    images held in the page, and requests to the tile addresses of the message only."""
    connect = " ".join(["blob:", "data:", *_origins(message)])
    # MapLibre starts its worker from a data: address when the page was opened from disk, else from a blob
    return ("default-src 'none'; script-src 'unsafe-inline' blob:; worker-src blob: data:; child-src blob: data:; "
            f"style-src 'unsafe-inline'; img-src data: blob:; connect-src {connect}")


def _read_image(image):
    path = Path(image)
    if not path.is_file():
        raise _error(f"the static image {image} is not there; make it first (the draw commands of the "
                     f"description), or leave image= out")
    data = path.read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise _error(f"the static image {image} is not a PNG file; give the .png the draw commands wrote")
    return data


def _static_caption(images):
    """The caption of the static image. `images` is how many static images the draw commands of the description
    make (one per draw command), or None when that is not known. With more than one, the image on the page shows
    only some of the layers, and the caption must not call it the whole record."""
    if images == 1:
        return "Static image (the record)"
    if images is None:
        return "Static image (the record may hold more images, one per draw command)"
    return (f"Static image: one of the {images} that together are the record (one per draw command); "
            f"it shows only some of the layers")


def _count_images(desc):
    """How many static images the draw commands of the description make, or None when they cannot be listed."""
    try:
        return len(desc.draw_commands("image"))
    except Exception:
        return None


def page_html(message, line, *, image_png=None, title=None, images=1):
    """The text of the page for one map message. `line` is the fixed line of the description (layers, frame,
    orientation); `image_png` the bytes of the static image, or None; `images` how many static images the
    description has in all (see `_static_caption`)."""
    bundle = (_STATIC / "widget.js").read_bytes()
    licences = (_STATIC / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    title = title or DEFAULT_TITLE
    where = ", ".join(o.split("://", 1)[1] for o in _origins(message))
    reads = (f"Live map: drag to move, scroll to zoom. It reads its tiles from {where} while this page is open."
             if where else "Live map: drag to move, scroll to zoom.")
    static = ""
    if image_png is not None:
        static = (f'<figure class="static"><figcaption>{html.escape(_static_caption(images))}</figcaption>'
                  '<img id="cartoagent-static-image" alt="the static image of this view" '
                  f'src="data:image/png;base64,{base64.b64encode(image_png).decode("ascii")}"></figure>\n')
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{html.escape(_policy(message), quote=True)}">\n'
        f"<title>{html.escape(title)}</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n"
        f"<h1>{html.escape(title)}</h1>\n"
        f'<p class="line">{html.escape(line)}</p>\n'
        '<div class="pair">\n'
        f"{static}"
        f'<figure class="live"><figcaption>{html.escape(reads)}</figcaption><div id="cartoagent-map"></div></figure>\n'
        "</div>\n"
        '<p id="cartoagent-map-problem" class="problem" hidden></p>\n'
        "<details><summary>Licences of the software inside this page</summary>"
        f"<pre>{html.escape(licences, quote=False)}</pre></details>\n"
        f'<script type="application/json" id="cartoagent-map-message">{_json_for_page(message)}</script>\n'
        f'<script type="text/plain" id="cartoagent-map-bundle">{base64.b64encode(bundle).decode("ascii")}</script>\n'
        f'<script type="module">{_START}</script>\n'
        "</body>\n</html>\n")


def to_html(desc, path, *, image=None, title=None, runbook=None):
    """Write the live map of a view description as one HTML page that opens from disk, and return its path.

    image     the static image of the same description (a PNG); it is put inside the page, beside the map.
              One image only: when the description makes several (one per draw command), the caption says
              that this is one of them and not the whole record
    title     the heading of the page (None = "Interactive map")
    runbook   passed on when the Dataset is opened, so a Runbook Alias resolves (None = as the commands do)

    Refused with one line, and nothing is written, when a layer is read from a local file or when the
    description has no map at all. The page is a local file; cartoagent never uploads it."""
    from . import resolve, show_line
    if not isinstance(desc, ViewDescription):
        desc = ViewDescription(desc)
    r = resolve.resolve(desc, runbook=runbook)
    if not r.ok:
        raise _error(NO_MAP_LINE.format(why=r.why))
    local = [f"layer '{e['label']}'" for e in r.message["layers"] if "key" in (e.get("source") or {})]
    if local:
        names = (local[0] + " is") if len(local) == 1 else (", ".join(local[:-1]) + " and " + local[-1] + " are")
        raise _error(LOCAL_LINE.format(layers=names))
    image_png = _read_image(image) if image is not None else None
    images = _count_images(desc) if image_png is not None else 1
    text = page_html(r.message, show_line(desc), image_png=image_png, title=title, images=images)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path
