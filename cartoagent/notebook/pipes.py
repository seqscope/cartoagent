"""A notebook session that needs no local connection: the second way `notebook.runner` can run cells.

The usual session is a Jupyter kernel, which the runner reaches over local network connections. Some shells may
not open any (a coding agent that runs its commands in a sandbox). There the runner starts this module as a
process of its own (`python -m cartoagent.notebook.pipes`) and talks to it over two pipes, which every shell
allows. The process holds one IPython shell, as a kernel does, runs one cell for each request and sends back
what the cell showed.

    Session(nb, timeout)        takes the place of nbclient's NotebookClient in the runner: the same three calls
                                (reset_execution_trackers, setup_kernel, execute_cell) with the same errors
                                (CellExecutionError, CellTimeoutError, DeadKernelError), so the runner's code is
                                one for both ways.
    main(argv)                  the other end: the process that runs the cells.

What is the same as in a kernel: this interpreter; the working folder (the notebook's) first on the module path;
one namespace for all cells; the cell numbers; what a cell prints, shows (`display`, with display ids and
`clear_output`), gives as its last value and raises, stored in the notebook in the same form; the lines a
process started by a cell prints; TERM, PAGER and the colour variables a kernel sets; no command history kept on
disk. What differs: the IPython settings and startup files in the user's home are not read; `input()` fails at
once; the text of a traceback names cells the way plain IPython does.

Between the two processes, one line of JSON each way:

    request   {"code": "...", "store_history": true}
    answer    {"events": [...], "execution_count": 3 | null, "error": {"ename", "evalue", "traceback"} | null}
    events    {"t": "stream", "name": "stdout" | "stderr", "text": "..."}
              {"t": "display", "data": {...}, "metadata": {...}, "display_id": "..." | null, "update": false}
              {"t": "result", "execution_count": 3, "data": {...}, "metadata": {...}}
              {"t": "error", "ename": "...", "evalue": "...", "traceback": [...]}
              {"t": "clear", "wait": false}

The first line the process sends is {"ready": true}.
"""

import codecs
import contextlib
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
import uuid
import warnings

START_SECONDS = 120          # the longest wait for the process to say it is ready
END_SECONDS = 5              # the longest wait for it to end by itself when the run is over
_MODULE = "cartoagent.notebook.pipes"


# ================================================================ the runner's end

class SessionNotStarted(RuntimeError):
    """The process that runs the cells ended before it was ready."""


class Session:
    """Runs the cells of `nb` (an nbformat notebook) in a process of its own, reached over two pipes."""

    def __init__(self, nb, timeout=None):
        self.nb, self.timeout = nb, timeout
        self.proc = None
        self._to = self._from = None
        self._buf = b""
        self._busy = False
        self.reset_execution_trackers()

    def reset_execution_trackers(self):
        self._shown = {}              # display id -> the outputs shown with it, in every cell
        self._clear_next = False      # clear_output(wait=True): the cell's outputs go when the next one comes

    @contextlib.contextmanager
    def setup_kernel(self, cwd=None, env=None, cleanup_kc=True):
        """Start the process, give the session, and end the process (and what it started) on the way out."""
        self._start(cwd, env)
        try:
            yield
        finally:
            self._stop()

    def _start(self, cwd, env):
        to_r, to_w = os.pipe()            # requests: the runner writes, the session reads
        from_r, from_w = os.pipe()        # answers: the session writes, the runner reads
        try:
            # a group of its own, as a kernel has: Ctrl-C in the terminal reaches the runner only, and what the
            # cells started can be ended with the session
            self.proc = subprocess.Popen(
                [sys.executable, "-m", _MODULE, str(to_r), str(from_w)], cwd=cwd, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, pass_fds=(to_r, from_w),
                start_new_session=True)
        except BaseException:
            for fd in (to_r, to_w, from_r, from_w):
                os.close(fd)
            raise
        os.close(to_r)
        os.close(from_w)
        self._to, self._from = to_w, from_r
        try:
            first = self._read(START_SECONDS)
        except BaseException:
            self._stop()
            raise
        if first is None or not first.get("ready"):
            self._stop()
            raise SessionNotStarted("the notebook session ended before it was ready (its last lines are above)")

    def _stop(self):
        proc, self.proc = self.proc, None
        for fd in (self._to, self._from):
            if fd is not None:
                with contextlib.suppress(OSError):
                    os.close(fd)
        self._to = self._from = None
        if proc is None:
            return
        if not self._busy:                 # nothing is running: closing the requests lets it end by itself
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(END_SECONDS)
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (OSError, AttributeError):
                proc.kill()
        with contextlib.suppress(Exception):
            proc.wait(END_SECONDS)

    def _read(self, timeout):
        """The next answer as a dict; None when the process ended. Raises TimeoutError after `timeout` s."""
        end = None if timeout is None else time.monotonic() + timeout
        while b"\n" not in self._buf:
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                raise TimeoutError
            ready, _, _ = select.select([self._from], [], [], 0.5 if left is None else min(0.5, left))
            if not ready:
                if self.proc.poll() is not None and not select.select([self._from], [], [], 0)[0]:
                    return None
                continue
            chunk = os.read(self._from, 1 << 16)
            if not chunk:
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return json.loads(line.decode("utf-8"))

    def execute_cell(self, cell, index, store_history=True):
        """Run one cell and put its outputs and its number into `cell`, as nbclient does."""
        from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError
        cell["outputs"] = []
        self._clear_next = False
        self._busy = True
        try:
            os.write(self._to, (json.dumps({"code": cell["source"], "store_history": bool(store_history)})
                                + "\n").encode("utf-8"))
        except OSError as e:
            raise DeadKernelError("Kernel died") from e
        try:
            answer = self._read(self.timeout)
        except TimeoutError:
            raise CellTimeoutError.error_from_timeout_and_cell("Cell execution timed out", self.timeout,
                                                               cell) from None
        if answer is None:
            raise DeadKernelError("Kernel died")
        self._busy = False
        for event in answer.get("events") or []:
            self._event(cell, index, event)
        if answer.get("execution_count") is not None:
            cell["execution_count"] = answer["execution_count"]
        error = answer.get("error")
        if error:
            raise CellExecutionError.from_cell_and_msg(cell, error)
        return cell

    def _event(self, cell, index, event):
        """One thing the cell showed, added to its outputs the way nbclient adds a kernel's message."""
        from nbformat.v4 import output_from_msg
        kind, outs = event.get("t"), cell["outputs"]
        if kind == "clear":
            if event.get("wait"):
                self._clear_next = True
            else:
                self._clear(cell, index)
            return
        if kind == "display" and event.get("update"):
            for _, out in self._shown.get(event.get("display_id"), []):
                out["data"], out["metadata"] = event["data"], event["metadata"]
            return
        if self._clear_next:
            self._clear(cell, index)
        if kind == "stream":
            # one output for what a cell prints to one stream until it shows something else: a kernel sends
            # what was printed within a fifth of a second as one piece, so lines to stdout with a line to
            # stderr between them are one output there too
            for out in reversed(outs):
                if out["output_type"] != "stream":
                    break
                if out["name"] == event["name"]:
                    out["text"] += event["text"]
                    return
            content = {"name": event["name"], "text": event["text"]}
        elif kind == "display":
            content = {"data": event["data"], "metadata": event["metadata"]}
        elif kind == "result":
            content = {"data": event["data"], "metadata": event["metadata"],
                       "execution_count": event["execution_count"]}
        elif kind == "error":
            content = {"ename": event["ename"], "evalue": event["evalue"], "traceback": event["traceback"]}
        else:
            return
        msg_type = {"display": "display_data", "result": "execute_result"}.get(kind, kind)
        out = output_from_msg({"header": {"msg_type": msg_type}, "content": content})
        if kind == "display" and event.get("display_id"):
            same = self._shown.setdefault(event["display_id"], [])
            for _, old in same:                   # a display id shown again: every earlier one follows it
                old["data"], old["metadata"] = out["data"], out["metadata"]
            same.append((index, out))
        outs.append(out)

    def _clear(self, cell, index):
        self._clear_next = False
        del cell["outputs"][:]
        for key in list(self._shown):
            self._shown[key] = [(i, o) for i, o in self._shown[key] if i != index]


# ================================================================ the other end: the process that runs the cells

class _Cell:
    """What the running cell has shown so far."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events = None

    def add(self, event):
        with self.lock:
            if self.events is None:           # between two cells (a thread of an earlier cell): nowhere to go
                return
            last = self.events[-1] if self.events else None
            if event["t"] == "stream" and last and last["t"] == "stream" and last["name"] == event["name"]:
                last["text"] += event["text"]
            else:
                self.events.append(event)


class _Stream:
    """sys.stdout or sys.stderr of the session: what is written goes to the running cell."""

    encoding, errors, newlines, closed = "utf-8", "replace", None, False

    def __init__(self, name, fd, cell):
        self.name, self._fd, self._cell = f"<{name}>", fd, cell
        self._stream = name

    def write(self, text):
        if not isinstance(text, str):
            raise TypeError(f"write() argument must be str, not {type(text).__name__}")
        if text:
            self._cell.add({"t": "stream", "name": self._stream, "text": text})
        return len(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        pass

    def fileno(self):
        return self._fd

    def isatty(self):
        return False

    def readable(self):
        return False

    def writable(self):
        return True

    def seekable(self):
        return False

    def close(self):
        pass


class _Watch(threading.Thread):
    """Reads what is written straight to file 1 or 2 (a process a cell started, a C library) and gives it to
    the stream of the same name. `sync` waits until everything written so far has arrived."""

    def __init__(self, fd, stream):
        super().__init__(daemon=True)
        self.fd, self.stream = fd, stream
        self.read_fd, write_fd = os.pipe()
        os.dup2(write_fd, fd)
        os.close(write_fd)
        os.set_inheritable(self.read_fd, False)
        self.mark = b"\0cartoagent-" + uuid.uuid4().hex.encode() + b"\0"
        self.seen = threading.Event()
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def run(self):
        held = b""
        while True:
            try:
                chunk = os.read(self.read_fd, 1 << 16)
            except OSError:
                return
            if not chunk:
                return
            held += chunk
            while self.mark in held:
                before, held = held.split(self.mark, 1)
                self._give(before)
                self.seen.set()
            keep = next((n for n in range(min(len(self.mark) - 1, len(held)), 0, -1)
                         if self.mark.startswith(held[-n:])), 0)       # the start of a mark may be at the end
            self._give(held[:len(held) - keep])
            held = held[len(held) - keep:]

    def _give(self, data):
        text = self.decoder.decode(data)
        if text:
            self.stream.write(text)

    def sync(self, seconds=2.0):
        self.seen.clear()
        try:
            os.write(self.fd, self.mark)
        except OSError:
            return
        self.seen.wait(seconds)


def _plain(obj):
    """JSON text of an answer. What a kernel would turn into JSON on the way (bytes, dates) is turned the same
    way; anything else that is not JSON becomes its text."""
    try:
        from jupyter_client.jsonutil import json_default
        return json.dumps(obj, default=json_default)
    except Exception:   # noqa: BLE001 - no jupyter_client, or a value it does not know
        return json.dumps(obj, default=str)


def _shell(cell):
    """The IPython shell of the session: every output goes to `cell`."""
    from IPython.core.displayhook import DisplayHook
    from IPython.core.displaypub import DisplayPublisher
    from IPython.core.error import StdinNotImplementedError
    from IPython.core.interactiveshell import InteractiveShell
    from traitlets import Type
    from traitlets.config import Config

    class Publisher(DisplayPublisher):
        def publish(self, data, metadata=None, source=None, *, transient=None, update=False, **kwargs):
            cell.add({"t": "display", "data": data, "metadata": metadata or {},
                      "display_id": (transient or {}).get("display_id"), "update": bool(update)})

        def clear_output(self, wait=False):
            cell.add({"t": "clear", "wait": bool(wait)})

    class Hook(DisplayHook):
        """The last value of a cell: an output with the cell's number, not a line `Out[3]: ...`."""

        def start_displayhook(self):
            self._shown = None

        def write_output_prompt(self):
            pass

        def write_format_data(self, format_dict, md_dict=None):
            self._shown = (format_dict, md_dict or {})

        def finish_displayhook(self):
            if self._shown and self._shown[0]:
                cell.add({"t": "result", "execution_count": self.prompt_count, "data": self._shown[0],
                          "metadata": self._shown[1]})
            self._shown = None

    class Shell(InteractiveShell):
        displayhook_class = Type(Hook)
        display_pub_class = Type(Publisher)
        last_traceback = None

        def init_environment(self):       # what a kernel sets for the processes its cells start
            os.environ.update(TERM="xterm-color", CLICOLOR="1", FORCE_COLOR="1", CLICOLOR_FORCE="1",
                              PAGER="cat", GIT_PAGER="cat")

        def _showtraceback(self, etype, evalue, stb):
            self.last_traceback = list(stb or [])
            cell.add({"t": "error", "ename": str(etype.__name__), "evalue": str(evalue),
                      "traceback": self.last_traceback})

        def enable_gui(self, gui=None):   # no window system here; a kernel has its own way
            pass

    config = Config()
    config.HistoryManager.hist_file = ":memory:"          # the command history is never written to disk
    with warnings.catch_warnings():
        # IPython's remark about the virtual environment it runs in is no news here: this is the interpreter
        # cartoagent itself runs with
        warnings.filterwarnings("ignore", message="Attempting to work in a virtualenv")
        shell = Shell.instance(config=config)

    def no_input(*args, **kwargs):
        raise StdinNotImplementedError("input() was called, and a notebook run by cartoagent cannot ask for input.")

    import builtins
    builtins.input = no_input
    return shell


def main(argv=None):
    """Run cells until the requests end. argv: the file numbers of the two pipes (requests, answers)."""
    argv = sys.argv[1:] if argv is None else argv
    requests_fd, answers_fd = int(argv[0]), int(argv[1])
    for fd in (requests_fd, answers_fd):                  # never handed on to a process a cell starts
        os.set_inheritable(fd, False)
    # as a kernel does: the working folder is not on the module path while the session's own modules load, and
    # is its first entry when the cells run
    here = os.getcwd()
    sys.path[:] = [p for p in sys.path if p not in ("", here)]
    cell = _Cell()
    shell = _shell(cell)
    sys.path.insert(0, "")
    sys.argv = [""]
    sys.stdout.flush()
    sys.stderr.flush()
    outside = os.dup(2)                                   # the caller's stderr, for the session's own trouble
    os.set_inheritable(outside, False)
    streams = {"stdout": _Stream("stdout", 1, cell), "stderr": _Stream("stderr", 2, cell)}
    watches = [_Watch(1, streams["stdout"]), _Watch(2, streams["stderr"])]
    for w in watches:
        w.start()
    sys.stdout, sys.stderr = streams["stdout"], streams["stderr"]

    answers = os.fdopen(answers_fd, "w", encoding="utf-8")

    def send(obj):
        answers.write(_plain(obj) + "\n")
        answers.flush()

    send({"ready": True})
    try:
        _serve(requests_fd, shell, cell, watches, send)
    except BaseException:   # noqa: BLE001 - the session itself broke: say it where the caller's user reads it
        import traceback
        with os.fdopen(outside, "w", encoding="utf-8", errors="replace") as fh:
            fh.write("the notebook session stopped with an error of its own:\n" + traceback.format_exc())
        return 1
    return 0


def _serve(requests_fd, shell, cell, watches, send):
    with os.fdopen(requests_fd, "r", encoding="utf-8") as requests:
        for line in requests:
            if not line.strip():
                continue
            req = json.loads(line)
            keep = bool(req.get("store_history", True))
            count = shell.execution_count
            shell.last_traceback = None
            error = None
            with cell.lock:
                cell.events = []
            try:
                res = shell.run_cell(req["code"], store_history=keep, silent=False)
                exc = res.error_before_exec or res.error_in_exec
                if exc is not None:
                    try:
                        text = str(exc)
                    except Exception:   # noqa: BLE001 - an error whose text cannot be made
                        text = ""
                    error = {"ename": type(exc).__name__, "evalue": text,
                             "traceback": shell.last_traceback or []}
            except KeyboardInterrupt:
                error = {"ename": "KeyboardInterrupt", "evalue": "", "traceback": []}
            for w in watches:
                w.sync()
            with cell.lock:
                events, cell.events = cell.events, None
            send({"events": events, "execution_count": count if keep else None, "error": error})


if __name__ == "__main__":
    sys.exit(main())
