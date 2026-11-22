"""The map widget: the anywidget class that shows a map message in JupyterLab (ADR 0016).

This is the only file of the viewer that imports anywidget (the optional extra `pip install 'cartoagent[map]'`).
`cartoagent.viewer.show_map` imports it only when a map is about to be shown.

    Map(message, *, height=None, files=None)   the widget; `message` is the map message of `resolve.resolve`,
                     `files` its table of local files ({short key: path})
    Map.status       what the browser reported: loaded, errors, the header of each file, bytes read (read it;
                     the browser writes it)
    Map.view_text    the current view as text (the browser writes it)
    Map.print_view() prints that text and returns nothing, so no cell can compute from it
    Map.range_reply(request) -> (reply, buffers)
                     the answer to one byte-range request of the browser (see below)
    show_map(desc, *, height=None, runbook=None) -> Map | None
                     resolves the description, shows the map and returns it; or prints the one line saying why
                     there is no map and returns None

`Map.status` and `Map.print_view()` are for interactive use only: `cartoagent.viewer.show_map` returns None in a
Clean run (and whenever there is no map), so a required notebook does not keep or use the returned map.

The map is drawn in a box that has the pixel size of the static image and shows the same frame at the same µm
per pixel. `height` (screen pixels) draws it at another height instead, with the frame still filling the box.
The browser draws it smaller by itself when the cell is narrower than the static image.

Where the tiles come from
-------------------------
Remote files (CartoStore or another public bucket) are read by the browser directly, as byte ranges; the kernel
is not in the data path.

Local files are read through the map's own connection to the kernel, the one every Jupyter widget already has.
No web server is started and no second port is opened, so the map works wherever the notebook itself works
(also through one forwarded port). The browser sends

    {"type": "range", "id": "4fz1k9:7", "key": "k1", "offset": 0, "length": 16384}

and the kernel answers with

    {"type": "range_reply", "id": "4fz1k9:7", "etag": "..."}         and the bytes as one binary buffer, or
    {"type": "range_reply", "id": "4fz1k9:7", "error": "one line"}   when it cannot (with the etag of the file
                                                                     when the request starts after its end)

The rules of this route:

- `id` is made by the browser and handed back unchanged. One map can be drawn several times (shown in two
  cells, or on a page that was loaded again); every drawing hears every answer, so each drawing puts a random
  part of its own in front of its count and takes only the answers to its own requests.
- `key` is a short id made by `resolve.py`. Only the files in this map's own table can be read; the table belongs
  to the map object, so two maps never read each other's files. No path is sent to the browser, also not inside
  an error line, and none is stored in a saved notebook.
- One request reads at most MAX_RANGE_BYTES (draft: 32 MB). A request that starts inside the file and runs past
  its end gets the bytes that are there, as a web server would answer.
- Every request gets an answer. A request that cannot be met (unknown key, too long, a file that was deleted
  after the map was made, a faulty request) gets an error line; nothing is raised and nothing is left waiting.
- `etag` changes when the file changes (its size and the time it was last written). The browser compares the
  etag of every answer with the one the file's header was read with; when they differ (the file was replaced
  while the map is open) it reads the header and the directories again and asks once more. A request that
  starts after the end of the file is refused with the file's etag beside the error line, so a file that was
  replaced by a shorter one is noticed the same way. Tiles that are already drawn stay as they are until the
  map is moved away from them.
- The browser sets no time limit: a request waits until the kernel answers it. It ends without an answer only
  when the map has moved on, or when the kernel can no longer be reached (it was stopped or restarted, or the
  cell was run again, which closes the earlier map); the map then shows one line saying so.

While a cell is running (measured with JupyterLab 4.6 and ipykernel 7.4; JupyterLab 4.4 or newer with ipykernel
7 or newer handle these requests apart from the running cell):

- a cell that waits, runs a program (the usual `nb.run` step) or runs Python code: the map keeps reading
  tiles, in well under a second (a little slower beside busy Python code);
- a cell that sits in long C calls which keep the interpreter to themselves (one long call into a compiled
  library, for example): the requests wait, in the worst case until the cell ends. The map shows what it has
  and fills in then.

With an older JupyterLab or ipykernel every request waits until the cell ends, and the map fills in then.

Shown twice in one cell run (`viewer.show_map(desc)` as the last line of a cell shows the map, and Jupyter would then
show the returned value again), the map appears once: the second showing in the same cell run is skipped.

Run again, a cell replaces its map: the map that an earlier run of the same cell showed is closed, so the kernel
does not keep one map for every time a cell was run. A map shown by another cell, or earlier in the same run, is
left alone.
"""

import copy
import os
import pathlib

import anywidget
import traitlets

_STATIC = pathlib.Path(__file__).parent / "static"

MAX_RANGE_BYTES = 32 * 1024 * 1024       # the most one request of the browser may read from a local file (draft)

NO_FRONT_END_LINE = "no map: no notebook is open to show it in (the map needs JupyterLab); the static image is shown."

# The error lines of the local route. None of them holds a path.
RANGE_FAULTY = "a request for bytes needs a key, a whole-number offset (0 or more) and a whole-number length (1 or more)"
RANGE_UNKNOWN = "this map has no local file with the key '{key}'"
RANGE_TOO_LONG = "a request for {length} bytes is over the limit of {limit} bytes for one request"
RANGE_GONE = ("the local file of this layer is no longer there (it was moved or deleted after the map was made); "
              "run the cell again")
RANGE_PAST_END = "the request starts at byte {offset}, after the end of the file ({size} bytes)"
RANGE_UNREADABLE = "the local file of this layer could not be read ({reason})"


class RangeRefused(Exception):
    """A byte-range request that cannot be met; its text is the one line sent to the browser. `etag` is the
    etag of the file when it is known (the request started after the end of the file), else None."""

    def __init__(self, line, etag=None):
        super().__init__(line)
        self.etag = etag


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


class Map(anywidget.AnyWidget):
    """The live map of one view description. Make it with `cartoagent.viewer.show_map(desc)`."""

    _esm = _STATIC / "widget.js"
    message = traitlets.Dict().tag(sync=True)
    height = traitlets.Int(0).tag(sync=True)
    status = traitlets.Dict().tag(sync=True)
    view_text = traitlets.Unicode("").tag(sync=True)

    def __init__(self, message, *, height=None, files=None):
        if height is not None and (isinstance(height, bool) or not isinstance(height, int) or height <= 0):
            raise ValueError(f"height is a whole number of screen pixels above 0, got {height!r}")
        # short key -> local file; nothing else may be read by the browser, and the table is this map's own
        self._files = {str(k): pathlib.Path(p) for k, p in dict(files or {}).items()}
        self._shown_in = None                  # the cell run in which `show_map` displayed this map
        super().__init__(message=copy.deepcopy(message), height=int(height or 0))
        self.on_msg(_answer)

    def print_view(self):
        """Print the current view as text (`--bbox XMIN YMIN XMAX YMAX` in µm, the centre and µm per pixel).
        Returns nothing."""
        print(self.view_text or "the map has not reported its view yet (it is still loading, or it is not shown)")

    # ---- local files: byte ranges over the widget's own channel

    def read_range(self, key, offset, length):
        """(the bytes, the etag) of one range of one of this map's local files. Raises RangeRefused, with the
        one line for the browser, when the request cannot be met."""
        if not isinstance(key, str) or not _whole(offset) or not _whole(length) or offset < 0 or length < 1:
            raise RangeRefused(RANGE_FAULTY)
        path = self._files.get(key)
        if path is None:
            raise RangeRefused(RANGE_UNKNOWN.format(key=key[:40]))
        if length > MAX_RANGE_BYTES:
            raise RangeRefused(RANGE_TOO_LONG.format(length=length, limit=MAX_RANGE_BYTES))
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                if offset >= st.st_size:
                    raise RangeRefused(RANGE_PAST_END.format(offset=offset, size=st.st_size),
                                       etag=f"{st.st_mtime_ns}-{st.st_size}")
                f.seek(offset)
                data = f.read(length)
        except (FileNotFoundError, NotADirectoryError):
            raise RangeRefused(RANGE_GONE) from None
        except OSError as e:                    # the text of the error itself would hold the path
            raise RangeRefused(RANGE_UNREADABLE.format(reason=e.strerror or type(e).__name__)) from None
        return data, f"{st.st_mtime_ns}-{st.st_size}"

    def range_reply(self, request):
        """The answer to one request of the browser, as (reply, buffers): the reply names the request's id and
        holds either an etag (the bytes are then the one buffer) or an error line (no buffer; the etag of the
        file is beside it when the request started after the end of the file). Never raises."""
        rid = request.get("id") if isinstance(request, dict) else None
        reply = {"type": "range_reply", "id": rid}
        try:
            if not isinstance(request, dict):
                raise RangeRefused(RANGE_FAULTY)
            data, etag = self.read_range(request.get("key"), request.get("offset"), request.get("length"))
        except RangeRefused as e:
            reply["error"] = str(e)
            if e.etag:
                reply["etag"] = e.etag
            return reply, []
        except Exception as e:                  # noqa: BLE001 - whatever happens, the browser gets an answer
            reply["error"] = RANGE_UNREADABLE.format(reason=type(e).__name__)
            return reply, []
        reply["etag"] = etag
        return reply, [data]

    def _ipython_display_(self, **kwargs):
        # Jupyter shows the value of the last line of a cell; `show_map` has then already shown the map.
        if self._shown_in is not None and self._shown_in == _cell_run():
            return
        from IPython.display import display
        data = self._repr_mimebundle_(**kwargs)
        metadata = None
        if isinstance(data, tuple):                    # (data, metadata), as anywidget returns it
            data, metadata = data
        if data:
            display(data, metadata=metadata or None, raw=True)


def _answer(widget, content, buffers):
    """Called for every message the browser sends to a map: answers the byte-range requests, ignores the rest."""
    if not isinstance(content, dict) or content.get("type") != "range":
        return
    reply, data = widget.range_reply(content)
    widget.send(reply, buffers=data or None)


def _shell():
    try:
        from IPython import get_ipython
    except ImportError:
        return None
    return get_ipython()


def _cell_run():
    """The number of the cell run in progress, or None outside IPython."""
    ip = _shell()
    return getattr(ip, "execution_count", None) if ip is not None else None


def _cell_id():
    """The id JupyterLab gives the cell that is running, or None when it cannot be told."""
    try:
        parent = _shell().kernel.get_parent()
        cell = (parent.get("metadata") or {}).get("cellId")
    except Exception:       # noqa: BLE001 - no kernel, or a kernel that does not say
        return None
    return cell if isinstance(cell, str) and cell else None


def _has_front_end():
    """True inside a Jupyter kernel (a notebook front end may be attached)."""
    return getattr(_shell(), "kernel", None) is not None


_SHOWN = {}        # cell id -> (number of the cell run, the maps that run showed)


def _replace_earlier(m, cell, run):
    """Remember that the cell `cell` showed the map `m` in the cell run `run`, and close the maps an earlier run
    of that cell showed (their output is gone from the page: the new run replaced it)."""
    if cell is None or run is None:
        return
    was = _SHOWN.get(cell)
    if was is not None and was[0] == run:
        was[1].append(m)
        return
    _SHOWN[cell] = (run, [m])
    for old in (was[1] if was else []):
        try:
            old.close()
        except Exception:       # noqa: BLE001 - a map that cannot be closed is only left behind
            pass


def show_map(desc, *, height=None, runbook=None):
    """Show the map of a view description and return it, or print the one line saying why there is no map and
    return None. A faulty description is an error, as in `resolve.resolve`. Layers read from a local file are
    shown through the map's own channel (see the top of this file)."""
    from . import resolve
    if not _has_front_end():
        print(NO_FRONT_END_LINE)
        return None
    r = resolve.resolve(desc, runbook=runbook)
    if not r.ok:
        print(r.why)
        return None
    m = Map(r.message, height=height, files=r.files)
    from IPython.display import display
    display(m)
    m._shown_in = _cell_run()
    _replace_earlier(m, _cell_id(), m._shown_in)
    return m
