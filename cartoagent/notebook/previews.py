"""Previews: small copies of the images that steps make in a unit's cache (ADR 0021).

The cache of a Runbook is not copied with it, so a link from a notebook to an image in the cache leads nowhere
on a copy. For every image a step makes in the cache, the cell helper therefore writes a small copy here and
the text the notebook stores links to that copy:

    <unit>/previews/<notebook stem>/<path below cache with '/' written as '--'>      (always a PNG)

A preview is at most NBK.PREVIEW_MAX_PX pixels on its long side. It is copied with the Runbook and never tracked
in git. It is written again each time its step runs, and a notebook's previews are removed when the notebook is
run from the top, so none is left of an image the notebook no longer makes. No step reads a preview, and no
preview is hashed or judged: a missing or old one changes nothing but what a reader sees.

    write(notebook, image)      write the preview of one cache image; its path, or None when there is none
    link(notebook, image)       the link from the notebook file to that preview (text), whether or not it is there
    clear(notebook)             remove the previews of one notebook

Where a preview goes is decided in cartoagent.notebook.layout (`preview_path`, `previews_dir`).
"""

import os
import shutil
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent.notebook import layout

__all__ = ["IMAGE_SUFFIXES", "write", "link", "clear"]

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")     # the images that get a preview


def _source(notebook, image):
    raw = Path(image)
    return raw if raw.is_absolute() else layout.unit_of(notebook).path / raw


def write(notebook, image):
    """Write the preview of `image`, an image a step of `notebook` made in the cache of the notebook's unit
    (an absolute path, or as typed in a cell: 'cache/maps/a.png'). Returns the preview's path, or None when
    there is no preview: the image is not in that cache, is not one of IMAGE_SUFFIXES, or cannot be read as an
    image. An older preview of the same image is replaced, or removed when the image can no longer be read.
    Never raises: a preview only helps a reader."""
    try:
        if Path(str(image)).suffix.lower() not in IMAGE_SUFFIXES:
            return None
        dest = layout.preview_path(notebook, image)
        if dest is None:
            return None
        src = _source(notebook, image)
        tmp = dest.with_name(dest.name + ".tmp")
        try:
            from PIL import Image
            dest.parent.mkdir(parents=True, exist_ok=True)
            limit = Image.MAX_IMAGE_PIXELS
            Image.MAX_IMAGE_PIXELS = None           # a map at print size is larger than Pillow's default limit
            try:
                with Image.open(src) as im:
                    im.load()
                    if im.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                    if max(im.size) > NBK.PREVIEW_MAX_PX:
                        im.thumbnail((NBK.PREVIEW_MAX_PX, NBK.PREVIEW_MAX_PX))
                    im.save(tmp, format="PNG", optimize=True)     # no date and no text chunk: same image, same bytes
            finally:
                Image.MAX_IMAGE_PIXELS = limit
            os.replace(tmp, dest)
            return dest
        except Exception:   # noqa: BLE001 - not an image Pillow reads, or the folder cannot be written
            tmp.unlink(missing_ok=True)
            dest.unlink(missing_ok=True)
            return None
    except Exception:       # noqa: BLE001 - e.g. the notebook is not in a unit
        return None


def link(notebook, image):
    """The link from the notebook file to the preview of `image` ('../previews/<stem>/maps--a.png'), or None
    when `image` is not in the cache of the notebook's unit. Text only; nothing is made or looked at."""
    try:
        dest = layout.preview_path(notebook, image)
    except Exception:       # noqa: BLE001
        return None
    if dest is None:
        return None
    return Path(os.path.relpath(dest, Path(notebook).resolve().parent)).as_posix()


def clear(notebook):
    """Remove the previews of one notebook (<unit>/previews/<notebook stem>/), and the unit's previews folder
    when nothing is left in it. Done when the notebook is run from the top. Never raises."""
    try:
        folder = layout.previews_dir(layout.unit_of(notebook), notebook)
        shutil.rmtree(folder, ignore_errors=True)
        try:
            folder.parent.rmdir()                   # only when empty
        except OSError:
            pass
    except Exception:       # noqa: BLE001
        pass
