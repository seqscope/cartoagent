"""Bookmark files: write a CartoScope Bookmark file from a settings file with no browser, check one against the
analysis, read one back into ROI files and settings, and render the Playwright steps that upload or download one.

The code is `cartoagent_lite.bookmark_file`, in cartoagent-lite (the `lite/` folder of the checkout;
docs/adr/0022-cartoagent-lite-is-the-base.md, step 7). This module gives it to cartoagent: `write`, `check`, `read`
and `script` are lite's, with lite's errors turned into cartoagent's: a settings or input problem
(`BookmarkFileError`, a YAML form lite does not read) is `BookmarkError` (exit 4, same sentence); a file that could
not be read over the network (`FetchError`) is `ToolFailure` (exit 5).

cartoagent's own here: `fetcher()`, which reads the Dataset's files through cartoagent's cache and
CARTOAGENT_OFFLINE (`dataset.fetch`) and does range reads (the PMTiles header of the pixel table) with a `Range`
request. lite builds every link of the file from the Catalog address itself, so CARTOAGENT_S3_REGION changes where
files are read from, never a link written into a Bookmark file. Records are written by `cartoagent bookmark`, not
here (lite writes plain result files only).
"""
import functools
import urllib.error
import urllib.request

from cartoagent import lite as _lite
from cartoagent.errors import ToolFailure, UserFixableError

_bf = _lite.load("bookmark_file", needs=("write", "check", "read", "script", "site", "parse_address",
                                         "load_settings", "default_out", "BookmarkFileError", "FetchError"))
_my = _lite.load("miniyaml")

SITE_DEFAULT = _bf.SITE_DEFAULT
SITE_ENV = _bf.SITE_ENV
ROI_TOL_UM = _bf.ROI_TOL_UM
BookmarkFileError = _bf.BookmarkFileError
FetchError = _bf.FetchError
YamlError = getattr(_my, "YamlError", ValueError)


class BookmarkError(UserFixableError, ValueError):
    """A settings, Bookmark or input problem the user can fix (exit 4); the message is lite's sentence."""


def _plain(fn):
    """fn with lite's errors turned into cartoagent's (same text)."""
    @functools.wraps(fn)
    def call(*a, **k):
        try:
            return fn(*a, **k)
        except FetchError as e:
            raise ToolFailure(str(e)) from None
        except (BookmarkFileError, YamlError) as e:
            raise BookmarkError(str(e)) from None
    call.__module__ = __name__
    return call


write = _plain(_bf.write)
check = _plain(_bf.check)        # with both settings_path and dataset, dataset wins (an Alias resolved here)
read = _plain(_bf.read)
load_settings = _plain(_bf.load_settings)
default_out = _bf.default_out
script = _plain(_bf.script)
site = _plain(_bf.site)
parse_address = _plain(_bf.parse_address)


def _fetch_error(url, message, status=None):
    return FetchError(message, url=url, status=status)


def fetcher():
    """A lite fetcher, fetcher(url, start=None, length=None) -> bytes, over cartoagent's file reading.

    Whole files: `dataset.fetch` (cartoagent's cache; CARTOAGENT_OFFLINE uses the cached copy). Range reads: from
    the cached copy when the whole file is cached, else one anonymous GET with a `Range` header; an answer that is
    the whole file (no 206, or longer than asked) is cut here. HTTP 403 / 404 -> FetchError with .status set; any
    other failed read -> FetchError (exit 5 once it reaches the command)."""
    from cartoagent import dataset as D

    def fetch(url, start=None, length=None):
        if start is None and length is None:
            try:
                p = D.fetch(url, missing_ok=True)
            except UserFixableError as e:
                raise _fetch_error(url, str(e)) from None
            if p is None:
                raise _fetch_error(url, f"cannot read {url}: HTTP 404 (missing, or not public)", 404)
            try:
                return p.read_bytes()
            except OSError as e:
                raise _fetch_error(url, f"cannot read {url}: {e}") from None
        start = int(start or 0)
        cached = D.fetch(url, cached_only=True) if D.is_remote(url) else D.fetch(url)
        if cached is not None:
            try:
                with open(cached, "rb") as fh:
                    fh.seek(start)
                    return fh.read(length) if length is not None else fh.read()
            except OSError as e:
                raise _fetch_error(url, f"cannot read {url}: {e}") from None
        if D.offline():
            raise _fetch_error(url, f"CARTOAGENT_OFFLINE is set and {url} is not cached")
        end = "" if length is None else str(start + int(length) - 1)
        req = urllib.request.Request(D.to_https(url), headers={"Range": f"bytes={start}-{end}",
                                                               "User-Agent": "cartoagent"})
        try:
            r = D.urllib.request.urlopen(req, timeout=60)
            try:
                data = r.read()
                status = getattr(r, "status", None) or getattr(r, "code", None)
            finally:
                close = getattr(r, "close", None)
                if close:
                    close()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise _fetch_error(url, f"cannot read {url}: HTTP {e.code} (missing, or not public)", e.code) \
                    from None
            raise _fetch_error(url, f"cannot read {url}: HTTP {e.code}", e.code) from None
        except OSError as e:
            why = D.network_failure(e)
            msg = f"cannot read {url}: {why}. {D.NO_NETWORK_ADVICE}" if why else f"cannot read {url}: {e!r}"
            raise _fetch_error(url, msg) from None
        if status != 206 or (length is not None and len(data) > int(length)):
            if status != 206:
                data = data[start:]
            if length is not None:
                data = data[:int(length)]
        return data

    return fetch
