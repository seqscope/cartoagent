"""Help videos of CartoScope, replayed from a step file (`cartoagent video`).

A step file is YAML: the Dataset, the window, the pace, an optional voice-over, and a list of steps. Each step is
one action a user would do in CartoScope (add a layer or a gene, change a layer's mode or model, highlight a factor,
zoom, draw an ROI, open the ROI statistics, click) with an optional caption and an optional spoken sentence.
`record` replays the steps in a hidden browser, draws a title card, captions, callouts and a cursor into the page,
takes the browser's frames, plays the waiting for the page fast, and writes an MP4, a caption file, chapter lines,
a Bookmark file of the session at the end and a record of the run. With `voice:` the captions (or each step's
`say:`) are spoken by OpenAI's speech service, and only those sentences are sent. `check` replays the same steps
without recording and names the first step that fails. `from-bookmark` writes the step file that rebuilds a
Bookmark file by hand; `record` of that file (it has `rebuilds:`) then lists how the recording's Bookmark file
differs from the given one.

    title: "CartoScope: look at one factor"
    subtitle: A public Dataset of CartoStore
    dataset: s3://<bucket>/<path>/catalog.yaml   # or  url: https://main.cartoscope.app/dataset?uri=...
    site: main                          # main (default) | test | a host name
    window: [1920, 1080]
    pace: normal                        # slow | normal | fast | a number (1 = normal, larger = slower)
    end: "Next: genes and regions of interest"
    bookmark: true                      # false: no Bookmark file at the end
    voice: alloy                        # optional: true, a voice name, or {name, model, instructions, speed}
    say: In this video we look at one factor.    # spoken over the title card (needs voice)
    pronounce: {FICTURE: fick-chur}     # how the voice says a word; captions keep the spelling
    rebuilds: saved.bookmark.json       # written by from-bookmark: the Bookmark file to compare with
    steps:
      - chapter: Open the Dataset
      - do: load_dataset
        caption: A Dataset link opens a summary first.
      - do: add_layer
        kind: factor                    # factor | background | gene
        name: t12-f24                   # part of the layer's name in the "Add ... Layer" window
      - do: set_mode                    # the display mode of a factor layer
        mode: RASTER
      - do: set_layer                   # another model in the same row
        to: t12-f48
      - do: factor_panel                # open the Factor drawer of the layer
      - do: highlight                   # double-click factor chips (needs a mode that shows single factors)
        factors: [3]
      - do: reset_factors
      - do: gene_panel                  # open the Gene drawer
      - do: add_gene                    # search a gene in the Gene drawer and add it as a layer
        gene: GENE1
        say: Search gene one, and add it.   # spoken instead of the caption
      - do: zoom_to                     # drag and scroll until this box fills the visible map
        center: [5200, 4100]            # um
        width: 2500                     # um; or  zoom: 3.5  (the map zoom of a Bookmark file)
      - do: roi_panel                   # open the ROI drawer
      - do: draw_roi                    # the polygon tool: one click per point, then the name and Create
        name: Region A
        points: [[5000, 4000], [5400, 4000], [5200, 4300]]   # um, at least 3
        data: all                       # all (default) | level | none
      - do: roi_stats                   # ROI Stats of the ROI drawer
        view: factor                    # gene (default) | factor
      - do: click                       # anything not covered: one of text / role+name / css
        text: Colors
      - do: type                        # click a text field and type into it
        css: 'input[placeholder="Filter value"]'
        value: GENE1
      - do: hover                       # rest the pointer on a control (as click) or at: [x, y] um of the map
        text: Inspect
      - do: drag                        # a control (or at:) onto another control, or by: [dx, dy] pixels
        css: '.handle'
        onto: {text: Factor}
      - do: slider                      # drag a slider to a value (in a layer's row with layer:)
        layer: "24"
        value: 0.4
      - do: upload                      # the control that opens the file window, and a file next to the step file
        text: Upload
        file: rois/region.geojson
      - do: scroll                      # the mouse wheel over a control, else the map
        by: [0, 360]
      - do: press
        key: Escape
      - do: save_bookmark               # download the Bookmark file at this point (shown with show: true)
      - do: wait
        seconds: 2
      - caption: A step with only a caption shows it for its reading time.

Every step also takes `caption`, `say` (spoken instead of the caption), `chapter`, `label` (the callout's text),
`show: false` (done, but cut from the video: a setup step) and `wait` (the longest time in seconds to wait for the
page after it, default 25).

The parts that need a browser (playwright) and an encoder (imageio-ffmpeg, or an ffmpeg that runs) are imported only
when used: `pip install 'cartoagent[video]'`, then `playwright install chromium` once.
"""

import asyncio
import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import yaml

from cartoagent.errors import ToolFailure, UserFixableError

FPS = 30
PACES = {"slow": 1.3, "normal": 1.0, "fast": 0.75}
CHARS_PER_SECOND = 20.0          # reading speed of a caption
MIN_CAPTION_S = 1.4
QUIET_S = 0.8                    # the page has settled when no frame and no request came for this long
WAIT_HEAD_S = 0.25               # of the waiting after an action, what plays at normal speed first
WAIT_FAST_S = 0.5                # the rest of the waiting (the page loading) plays fast, in this many seconds
MIN_WAIT_S = 0.9                 # a shorter wait is left as it is
LAYER_KINDS = {"factor": "Factor Set Layer", "background": "Background Layer", "gene": "Gene (Gene Group) Layer"}
ACTIONS = {
    "load_dataset": (), "add_layer": ("kind", "name"), "set_mode": ("mode",), "set_layer": ("to",),
    "factor_panel": (), "highlight": ("factors",), "reset_factors": (), "zoom_to": ("center",),
    "click": (), "type": ("css", "value"), "wait": ("seconds",), "save_bookmark": (),
    "gene_panel": (), "add_gene": ("gene",), "roi_panel": (), "draw_roi": ("points", "name"), "roi_stats": (),
    "hover": (), "drag": (), "slider": ("value",), "upload": ("file",), "scroll": ("by",), "press": ("key",),
}
LOCATOR_KEYS = {"text", "role", "name", "css", "nth", "exact"}       # how a step names a control
ROI_DATA = {"none": r"^GeoJSON.only", "level": r"^(Load data based on current level|Custom zoom level)",
            "all": r"^(Load all data immediately|Full resolution)"}      # the wording differs between sites
STEP_KEYS = {"do", "caption", "label", "show", "wait", "chapter", "kind", "name", "mode", "to", "layer", "factors",
             "center", "width", "text", "role", "css", "exact", "seconds", "double", "title", "description", "nth",
             "gene", "points", "data", "view", "say", "zoom", "value", "at", "onto", "by", "file", "key", "at_once"}
TOP_KEYS = {"title", "subtitle", "dataset", "sample", "url", "site", "window", "pace", "end", "steps", "bookmark",
            "voice", "say", "rebuilds", "pronounce"}
DRAW_HEAD_POINTS = 8             # of a long ROI outline, the first clicks play at normal speed
DRAW_FAST_S = 9.0                # and the rest plays fast, in this many seconds
VOICE_KEYS = {"model", "name", "instructions", "speed"}
VOICE_DEFAULT = {"model": "gpt-4o-mini-tts", "name": "alloy"}
VOICE_URL = "https://api.openai.com/v1/audio/speech"
VOICE_RATE = 48000
VOICE_TAIL_S = 0.35               # the pause after a spoken sentence


# ---------------------------------------------------------------------------------------------------------------
# the step file
# ---------------------------------------------------------------------------------------------------------------

def load_steps(path):
    """Read and check a step file. Returns the dict with defaults filled in; raises UserFixableError naming the
    step and the key that is wrong."""
    path = Path(path)
    if not path.is_file():
        raise UserFixableError(f"step file not found: {path}")
    try:
        spec = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise UserFixableError(f"{path}: not valid YAML: {e}")
    if not isinstance(spec, dict):
        raise UserFixableError(f"{path}: a step file is a mapping with 'title', 'dataset' or 'url', and 'steps'")
    unknown = sorted(set(spec) - TOP_KEYS)
    if unknown:
        raise UserFixableError(f"{path}: unknown key(s) {', '.join(unknown)} (known: {', '.join(sorted(TOP_KEYS))})")
    if not spec.get("title"):
        raise UserFixableError(f"{path}: 'title' is missing")
    if bool(spec.get("dataset")) == bool(spec.get("url")):
        raise UserFixableError(f"{path}: give exactly one of 'dataset' (a Catalog address or Dataset id) and 'url'")
    spec["window"] = parse_window(spec.get("window") or [1920, 1080])
    spec["pace"] = parse_pace(spec.get("pace", "normal"))
    spec["voice"] = parse_voice(spec.get("voice"))
    for k in ("title", "subtitle", "end", "say", "rebuilds"):
        if spec.get(k) is not None and not isinstance(spec[k], str):
            raise UserFixableError(f"{path}: '{k}' must be text (put it in quotes)")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps:
        raise UserFixableError(f"{path}: 'steps' must be a list with at least one step")
    for i, st in enumerate(steps, 1):
        where = f"{path}: step {i}"
        if not isinstance(st, dict):
            raise UserFixableError(f"{where}: a step is a mapping, e.g. '- do: load_dataset'")
        unknown = sorted(set(st) - STEP_KEYS)
        if unknown:
            raise UserFixableError(f"{where}: unknown key(s) {', '.join(unknown)}")
        for k in ("caption", "say", "chapter"):
            if st.get(k) is not None and not isinstance(st[k], str):
                raise UserFixableError(f"{where}: '{k}' must be text (put it in quotes)")
        for k in ("wait", "seconds"):
            if st.get(k) is not None and not (_is_number(st[k]) and st[k] >= 0):
                raise UserFixableError(f"{where}: '{k}' is a number of seconds")
        if st.get("nth") is not None and not (isinstance(st["nth"], int) and not isinstance(st["nth"], bool)):
            raise UserFixableError(f"{where}: 'nth' is a whole number (0 = the first)")
        do = st.get("do")
        if do is None:
            if not (st.get("caption") or st.get("chapter") or st.get("say")):
                raise UserFixableError(f"{where}: needs 'do', 'caption', 'say' or 'chapter'")
            continue
        if not isinstance(do, str) or do not in ACTIONS:
            raise UserFixableError(f"{where}: unknown action {do!r} (known: {', '.join(ACTIONS)})")
        missing = [k for k in ACTIONS[do] if st.get(k) in (None, "", [])]
        if missing:
            raise UserFixableError(f"{where} ({do}): missing {', '.join(missing)}")
        if do == "add_layer" and st["kind"] not in LAYER_KINDS:
            raise UserFixableError(f"{where}: kind must be one of {', '.join(LAYER_KINDS)}")
        if do == "click" and not (st.get("text") or st.get("css") or (st.get("role") and st.get("name"))
                                  or st.get("at") is not None):
            raise UserFixableError(f"{where} (click): give 'text', 'css', 'role' with 'name', or 'at' (a place on "
                                   "the map, [x, y] in um)")
        if do == "highlight":
            st["factors"] = [str(f) for f in (st["factors"] if isinstance(st["factors"], list) else [st["factors"]])]
        if do == "draw_roi":
            pts = st["points"]
            if not (isinstance(pts, list) and len(pts) >= 3 and all(
                    isinstance(q, list) and len(q) == 2 and all(_is_number(v) for v in q) for q in pts)):
                raise UserFixableError(f"{where} (draw_roi): points is a list of at least 3 [x, y] pairs in um")
            if st.get("data", "all") not in ROI_DATA:
                raise UserFixableError(f"{where} (draw_roi): data must be one of {', '.join(ROI_DATA)}")
        if do == "roi_stats" and st.get("view", "gene") not in ("gene", "factor"):
            raise UserFixableError(f"{where} (roi_stats): view is gene or factor")
        if do == "zoom_to":
            c, size = st["center"], (st["width"] if st.get("width") is not None else st.get("zoom"))
            if not (isinstance(c, list) and len(c) == 2 and all(_is_number(v) for v in c)) \
                    or (st.get("width") is None) == (st.get("zoom") is None) or not _is_number(size) or size <= 0:
                raise UserFixableError(f"{where} (zoom_to): center is [x, y] in um, with either width (um of the "
                                       "visible map) or zoom (the map zoom of a Bookmark; center is then the middle "
                                       "of the map right of the layer list)")
        _check_new_action(do, st, where)
    spec["_dir"] = str(path.parent.resolve())
    apply_pronunciation(spec, path)
    return spec


def _check_locator(st, where, what="the control"):
    """A control is named by one of text, css, or role with name (and nth, exact)."""
    if not (st.get("text") or st.get("css") or (st.get("role") and st.get("name"))):
        raise UserFixableError(f"{where}: name {what} with 'text', 'css', or 'role' with 'name'")


def _is_point(v):
    return isinstance(v, list) and len(v) == 2 and all(_is_number(q) for q in v)


def _check_new_action(do, st, where):
    """The keys of hover, drag, slider, upload, scroll and press, and 'at' on click."""
    if do in ("hover", "click", "drag") and st.get("at") is not None:
        if not _is_point(st["at"]):
            raise UserFixableError(f"{where} ({do}): at is a place on the map, [x, y] in um")
    elif do in ("hover", "drag"):
        _check_locator(st, f"{where} ({do})")
    if do == "drag":
        if (st.get("onto") is None) == (st.get("by") is None):
            raise UserFixableError(f"{where} (drag): give either 'onto' (the control to drop on) or 'by' ([dx, dy] "
                                   "in pixels of a 1920-wide window)")
        if st.get("onto") is not None:
            if not isinstance(st["onto"], dict) or set(st["onto"]) - LOCATOR_KEYS:
                raise UserFixableError(f"{where} (drag): onto is a mapping with {', '.join(sorted(LOCATOR_KEYS))}")
            _check_locator(st["onto"], f"{where} (drag, onto)")
        elif not _is_point(st["by"]):
            raise UserFixableError(f"{where} (drag): by is [dx, dy] in pixels")
    if do == "slider" and not _is_number(st["value"]):
        raise UserFixableError(f"{where} (slider): value is a number, in the units the slider shows")
    if do == "upload":
        _check_locator(st, f"{where} (upload)", "the control that opens the file window")
        if not isinstance(st["file"], str):
            raise UserFixableError(f"{where} (upload): file is a path, relative to the step file")
    if do == "scroll" and not _is_point(st["by"]):
        raise UserFixableError(f"{where} (scroll): by is [dx, dy] in pixels (positive dy scrolls down)")
    if do == "press" and not isinstance(st["key"], str):
        raise UserFixableError(f"{where} (press): key is a key name, e.g. Enter or Escape")


def apply_pronunciation(spec, path="the step file"):
    """`pronounce:` at the top maps a word to how the voice should say it (FICTURE: fick-chur). Every spoken
    sentence (the top 'say', each step's 'say' or else its caption) gets the respelling; the caption on screen
    keeps the word as written. A word matches whole, case as written, and may be followed by digits
    (FICTURE2 -> fick-chur2); the longest word is replaced first."""
    rules = spec.get("pronounce")
    if rules is None:
        return
    if not isinstance(rules, dict) or not all(isinstance(k, str) and k and isinstance(v, str) and v
                                              for k, v in rules.items()):
        raise UserFixableError(f"{path}: 'pronounce' maps a word to how it is spoken, e.g. FICTURE: fick-chur")
    words = sorted(rules, key=len, reverse=True)
    pat = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(w) for w in words) + r")(?![A-Za-z])")

    def respell(text):
        return pat.sub(lambda m: rules[m.group(1)], text) if text else text

    if spec.get("say"):
        spec["say"] = respell(spec["say"])
    for st in spec["steps"]:
        spoken = st.get("say") or st.get("caption")
        if spoken and respell(spoken) != spoken:
            st["say"] = respell(spoken)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def parse_window(value):
    """[W, H] or 'WxH' in pixels; even numbers (the encoder needs them), 640x360 to 3840x2160."""
    if isinstance(value, str):
        m = re.fullmatch(r"\s*(\d+)\s*[xX,]\s*(\d+)\s*", value)
        value = [int(m.group(1)), int(m.group(2))] if m else None
    if not (isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(v, int) for v in value)):
        raise UserFixableError("window: give the width and height in pixels, e.g. [1920, 1080] or 1280x720")
    w, h = value
    if not (640 <= w <= 3840 and 360 <= h <= 2160):
        raise UserFixableError(f"window {w}x{h}: allowed are 640x360 to 3840x2160")
    if w % 2 or h % 2:
        raise UserFixableError(f"window {w}x{h}: the width and the height must be even numbers")
    return [w, h]


def parse_pace(value):
    if isinstance(value, str) and value in PACES:
        return PACES[value]
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise UserFixableError(f"pace {value!r}: slow, normal, fast, or a number (1 = normal, larger = slower)")
    if not 0.3 <= v <= 3:
        raise UserFixableError(f"pace {value!r}: a number from 0.3 to 3")
    return v


def reading_seconds(text, pace=1.0):
    """How long a caption must stay to be read."""
    return max(MIN_CAPTION_S, len(text or "") / CHARS_PER_SECOND) * pace


# ---------------------------------------------------------------------------------------------------------------
# the timeline: cuts, captions, chapters (no browser needed)
# ---------------------------------------------------------------------------------------------------------------

def merge_cuts(cuts):
    """Sorted, non-overlapping (start, end, keep) intervals of the recording. `keep` is how many seconds of video
    the interval gets: 0 cuts it out, a small number plays it fast. (start, end) alone means keep 0. Where two
    overlap, the smaller keep wins."""
    out = []
    for c in sorted((c[0], c[1], (c[2] if len(c) > 2 else 0.0)) for c in cuts if c[1] > c[0]):
        a, b, k = c
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = min(out[-1][2], k)
        else:
            out.append([a, b, k])
    return [(a, b, min(k, b - a)) for a, b, k in out]


def out_time(t, cuts):
    """The time in the video of the recording time t, with the (merged) intervals cut or played fast."""
    gone = 0.0
    for a, b, k in cuts:
        if t >= b:
            gone += (b - a) - k
        elif t > a:
            gone += (t - a) * (1 - k / (b - a))
    return t - gone


def rec_time(v, cuts, start):
    """The inverse of out_time: the recording time shown at video time v (counted from the recording time
    `start`). At a cut it is the end of the cut."""
    v += out_time(start, cuts)
    t_prev, v_prev = float("-inf"), None
    for a, b, k in cuts:
        va = out_time(a, cuts)
        if v < va:
            break
        if v < va + k:
            return a + (v - va) / k * (b - a)
        t_prev, v_prev = b, va + k
    return v if v_prev is None else t_prev + (v - v_prev)


def pick_frames(frame_times, cuts, start, end, fps=FPS):
    """For each frame of the video, the index of the recorded frame to show: the last one at or before the
    recording time of that moment."""
    cuts = merge_cuts(cuts)
    if not frame_times:
        return []
    total = out_time(end, cuts) - out_time(start, cuts)
    picks, j = [], 0
    for n in range(max(1, int(round(total * fps)))):
        t = rec_time(n / fps, cuts, start) + 1e-6
        while j + 1 < len(frame_times) and frame_times[j + 1] <= t:
            j += 1
        picks.append(j)
    return picks


def srt_time(s):
    s = max(0.0, s)
    ms = int(round(s * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt_text(captions):
    """captions: (start, end, text) in video seconds."""
    rows = [(a, b, t) for a, b, t in captions if b - a > 0.05]
    return "".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(rows, 1))


def chapter_lines(chapters):
    """YouTube chapter lines: the first must be 0:00."""
    out = []
    for i, (t, title) in enumerate(chapters):
        s = 0 if i == 0 else int(t)
        out.append(f"{s // 60}:{s % 60:02d} {title}")
    return "\n".join(out) + ("\n" if out else "")


# ---------------------------------------------------------------------------------------------------------------
# the encoder
# ---------------------------------------------------------------------------------------------------------------

def find_ffmpeg():
    """An ffmpeg that runs and has H.264: $CARTOAGENT_FFMPEG, the one of the imageio-ffmpeg package, or `ffmpeg`."""
    tried = []
    cands = [os.environ.get("CARTOAGENT_FFMPEG")]
    try:
        import imageio_ffmpeg
        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        tried.append("the imageio-ffmpeg package is not installed")
    cands.append(shutil.which("ffmpeg"))
    for c in cands:
        if not c:
            continue
        try:
            r = subprocess.run([c, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            tried.append(f"{c}: {e}")
            continue
        if r.returncode == 0 and "libx264" in r.stdout:
            return c
        tried.append(f"{c}: does not run or has no H.264 encoder")
    raise UserFixableError("no video encoder: install it with  pip install 'cartoagent[video]'  or point "
                           "CARTOAGENT_FFMPEG at an ffmpeg with libx264 (" + "; ".join(tried) + ")")


def encode(ffmpeg, frame_paths, picks, size, out_mp4, fps=FPS):
    w, h = size
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
           "-vf", f"scale={w}:{h}:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
           "-movflags", "+faststart", str(out_mp4)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    last, data = None, None
    try:
        for i in picks:
            if i != last:
                data, last = Path(frame_paths[i]).read_bytes(), i
            p.stdin.write(data)
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode(errors="replace")
    if p.wait() != 0:
        raise ToolFailure(f"ffmpeg failed: {err.strip()[-400:]}")


# ---------------------------------------------------------------------------------------------------------------
# the voice-over (optional): the captions spoken by a text-to-speech service
# ---------------------------------------------------------------------------------------------------------------

def parse_voice(value):
    """'voice' of a step file: true, a voice name, or a mapping with model, name, instructions, speed."""
    if value in (None, False, "", "none", "off"):
        return None
    if value is True:
        value = {}
    if isinstance(value, str):
        value = {"name": value}
    if not isinstance(value, dict) or set(value) - VOICE_KEYS:
        raise UserFixableError(f"'voice' is true, a voice name, or a mapping with {', '.join(sorted(VOICE_KEYS))}")
    return {**VOICE_DEFAULT, **value}


def voice_key():
    """The key of the speech service: $OPENAI_API_KEY, or the file $CARTOAGENT_OPENAI_KEY_FILE names, or
    ~/.config/cartoagent/openai_key. It is never printed or written anywhere."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        f = Path(os.environ.get("CARTOAGENT_OPENAI_KEY_FILE") or Path.home() / ".config/cartoagent/openai_key")
        if f.is_file():
            key = f.read_text().strip()
    if not key:
        raise UserFixableError("the Step file asks for a voice-over, which needs a key of the speech service: set "
                               "OPENAI_API_KEY, or put the key in ~/.config/cartoagent/openai_key; or record with "
                               "--no-voice")
    if not (key.isascii() and key.isprintable() and " " not in key):
        raise UserFixableError("the key of the speech service must be one line of plain characters with no spaces "
                               "(check OPENAI_API_KEY or the key file; the key is not shown here)")
    return key


def speak(text, voice, wav_path, ffmpeg, key):
    """One sentence to a WAV file (48 kHz, one channel). Sends the text, and nothing else, to the speech service."""
    import urllib.error
    import urllib.request
    body = {"model": voice["model"], "voice": voice["name"], "input": text, "response_format": "wav"}
    for k in ("instructions", "speed"):
        if voice.get(k) not in (None, ""):
            body[k] = voice[k]
    req = urllib.request.Request(VOICE_URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:300].replace(key, "<key>")
        raise ToolFailure(f"the speech service refused the request ({e.code}): {msg}")
    except Exception as e:          # also an error of the http library; none may show the key
        raise ToolFailure(f"the speech service could not be reached: {str(e)[:300].replace(key, '<key>')}")
    wav_path = Path(wav_path)
    tmp = Path(str(wav_path) + ".raw")
    part = wav_path.with_name(wav_path.stem + ".part.wav")      # the clip gets its name only when it is whole
    tmp.write_bytes(raw)
    try:
        r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(tmp), "-ar", str(VOICE_RATE), "-ac", "1",
                            "-c:a", "pcm_s16le", str(part)], capture_output=True, text=True)
        if r.returncode != 0:
            raise ToolFailure(f"ffmpeg could not read the speech: {r.stderr.strip()[-300:]}")
        part.replace(wav_path)
    finally:
        tmp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)


def wav_seconds(path):
    import wave
    with wave.open(str(path)) as w:
        return w.getnframes() / float(w.getframerate())


def spoken_texts(spec):
    """What is spoken: the 'say' of the top (over the title card) and, for each shown step, its 'say' or caption."""
    out = [spec["say"]] if spec.get("say") else []
    for st in spec["steps"]:
        if st.get("show", True) and (st.get("say") or st.get("caption")):
            out.append(st.get("say") or st["caption"])
    return out


def prepare_voice(spec, folder, ffmpeg):
    """Make (or find, from an earlier recording) one WAV per spoken text. Returns {text: (path, seconds)} and the
    number of characters sent to the speech service."""
    import wave
    voice = spec["voice"]
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    clips, key, sent = {}, None, 0
    for text in spoken_texts(spec):
        if text in clips:
            continue
        name = hashlib.sha1(json.dumps([voice, text], sort_keys=True).encode()).hexdigest()[:16]
        wav = folder / f"{name}.wav"
        seconds = None
        if wav.is_file():
            try:
                seconds = wav_seconds(wav)
            except (wave.Error, EOFError):          # a clip that was not written to its end: make it again
                wav.unlink()
        if seconds is None:
            key = key or voice_key()
            speak(text, voice, wav, ffmpeg, key)
            sent += len(text)
            seconds = wav_seconds(wav)
        clips[text] = (str(wav), seconds)
    return clips, sent


def mix_voice(ffmpeg, mp4, placed, seconds):
    """Put the spoken clips at their times (video seconds) and write them into the MP4 as its sound."""
    import wave

    import numpy as np
    track = np.zeros(int((seconds + 0.5) * VOICE_RATE), dtype=np.float32)
    for start, path in placed:
        with wave.open(str(path)) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
        i = max(0, int(start * VOICE_RATE))
        a = a[:max(0, len(track) - i)]
        track[i:i + len(a)] += a
    wav = Path(str(mp4) + ".voice.wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(VOICE_RATE)
        w.writeframes(np.clip(track, -32767, 32767).astype(np.int16).tobytes())
    tmp = Path(str(mp4) + ".mux.mp4")
    r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(mp4), "-i", str(wav), "-map", "0:v", "-map",
                        "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart",
                        str(tmp)], capture_output=True, text=True)
    wav.unlink(missing_ok=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise ToolFailure(f"ffmpeg could not add the voice-over: {r.stderr.strip()[-300:]}")
    tmp.replace(mp4)


# ---------------------------------------------------------------------------------------------------------------
# a Bookmark file: the steps that rebuild it by hand, and how a recording's Bookmark file differs from it
# ---------------------------------------------------------------------------------------------------------------

EARTH_R = 6378137.0
UM_PER_PX_AT_ZOOM_0 = 2 * math.pi * EARTH_R / 512        # CartoScope's map: 1 um = 1 m of Web Mercator


def _um(lng, lat):
    return EARTH_R * math.radians(lng), EARTH_R * math.asinh(math.tan(math.radians(lat)))


def _ring_area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2.0


def bookmark_state(b):
    """What a Bookmark file holds, in the words of a Step file: the Dataset, the layers from the bottom up, the
    ROIs, the view (centre in um, zoom) and the open tab of the ROI drawer; and what it holds that is not read."""
    if not isinstance(b, dict) or b.get("format") != "cartoscope-bookmark":
        raise UserFixableError("not a CartoScope Bookmark file (its 'format' is not 'cartoscope-bookmark')")
    if b.get("kind", "single") != "single":
        raise UserFixableError("this Bookmark file is of a Multi-sample dataset: steps are written for one Sample only")
    ds = b.get("dataset") or {}
    if not ds.get("uri"):
        raise UserFixableError("the Bookmark file names no Dataset")
    out = {"title": b.get("title") or "a Bookmark", "dataset": ds["uri"].rstrip("/") + "/" + (ds.get("yaml") or
           "catalog.yaml"), "layers": [], "rois": [], "view": None, "roi_tab": None, "skipped": []}
    vs = b.get("viewState") or {}
    if all(isinstance(vs.get(k), (int, float)) for k in ("lng", "lat", "zoom")):
        x, y = _um(vs["lng"], vs["lat"])
        out["view"] = {"center": [round(x, 1), round(y, 1)], "zoom": round(float(vs["zoom"]), 2)}
    for a in b.get("assets") or []:
        kind, opt = a.get("assetType"), a.get("options") or {}
        shown = (a.get("styles") or {}).get("visibility", True)
        if kind == "factor":
            mode = next((m for m, on in (a.get("toggledOptions") or {}).items() if on), None)
            tog = a.get("factorToggleStates") or opt.get("factorToggleStates") or []
            on = [i for i, t in enumerate(tog) if t]
            out["layers"].append({"kind": "factor", "name": a.get("factorId") or a.get("title"), "mode": mode,
                                  "highlight": on if 0 < len(on) < len(tog) else [], "visible": shown})
        elif kind == "gene":
            out["layers"].append({"kind": "gene", "name": a.get("title"), "visible": shown})
        elif kind in ("background", "bg", "image", "basemap"):
            out["layers"].append({"kind": "background", "name": a.get("title"), "visible": shown})
        elif kind == "roi":
            geom = ((opt.get("geometry") or {}).get("geometry") or {})
            polys = geom.get("coordinates") or []
            polys = [polys] if geom.get("type") == "Polygon" else polys
            rings = [[[float(q[0]), float(q[1])] for q in p[0]] for p in polys if p and len(p[0]) >= 4]
            if rings:
                out["rois"].append({"name": re.sub(r"^#\d+", "", a.get("title") or "ROI").strip() or "ROI",
                                    "rings": rings, "data": opt.get("expectedLoadingOption") or "all"})
        elif kind == "bookmark_metadata":
            dr = opt.get("roiDrawer") or {}
            if opt.get("openRoiDrawer") and dr.get("activeTab") == "stats":
                out["roi_tab"] = (dr.get("stats") or {}).get("viewType") or "gene"
        elif kind == "orientation":
            if opt.get("bearing") or opt.get("pitch") or opt.get("flipHorizontal"):
                out["skipped"].append("the map is rotated, tilted or flipped")
        else:
            out["skipped"].append(f"a layer of type {kind!r} ({a.get('title')})")
    return out


def _outline(ring, most=60):
    """An outline of at most `most` points for clicking (each point is one click in the video)."""
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    most = max(3, int(most))
    if len(pts) <= most:
        return pts
    step = len(pts) / float(most)
    spaced = [pts[int(i * step)] for i in range(most)]
    try:
        from shapely.geometry import Polygon
    except ImportError:
        return spaced
    poly, tol = Polygon(pts), 1.0
    for _ in range(200):
        s = poly.simplify(tol)
        if s.geom_type == "Polygon" and len(s.exterior.coords) - 1 <= most:
            out = [[x, y] for x, y in list(s.exterior.coords)[:-1]]
            return out if len(out) >= 3 else spaced
        tol *= 1.3
    return spaced


def steps_from_bookmark(b, bookmark_path, site="test", most_points=60):
    """A Step file (as text) whose steps rebuild the session of a Bookmark file by hand from the Dataset's plain
    link: each layer added and set, the view found, each ROI drawn. The captions are plain first drafts."""
    st = bookmark_state(b)
    steps, notes = [{"chapter": "Open the Dataset"},
                    {"do": "load_dataset", "caption": "Open the Dataset's link and click Load."}], list(st["skipped"])
    if st["layers"]:
        steps.append({"chapter": "Layers"})
    for ly in st["layers"]:
        if ly["kind"] == "gene":
            steps.append({"do": "add_gene", "gene": ly["name"],
                          "caption": f"Search {ly['name']} in the Gene drawer and add it as a layer."})
        else:
            what = "factor" if ly["kind"] == "factor" else "background"
            steps.append({"do": "add_layer", "kind": ly["kind"], "name": ly["name"],
                          "caption": f"Add the {what} layer {ly['name']}."})
        if ly.get("mode"):
            steps.append({"do": "set_mode", "mode": ly["mode"], "layer": ly["name"],
                          "caption": f"Set its display mode to {ly['mode']}."})
        if ly.get("highlight"):
            hl = ly["highlight"]
            steps.append({"do": "factor_panel", "layer": ly["name"]})
            steps.append({"do": "highlight", "factors": hl, "caption": "Double-click factor" + (
                f" {hl[0]}" if len(hl) == 1 else "s " + ", ".join(str(k) for k in hl[:-1]) + f" and {hl[-1]}") +
                " to show only " + ("it." if len(hl) == 1 else "them.")})
        if not ly.get("visible", True):
            notes.append(f"the layer {ly['name']} is hidden in the Bookmark; the steps leave it shown")
    if st["rois"]:
        steps.append({"chapter": "Regions"})
        xs = [q[0] for r in st["rois"] for ring in r["rings"] for q in ring]
        ys = [q[1] for r in st["rois"] for ring in r["rings"] for q in ring]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        steps.append({"do": "zoom_to", "center": [round((min(xs) + max(xs)) / 2), round((min(ys) + max(ys)) / 2)],
                      "width": round(max(1.5 * w, 1.95 * h, 50)),
                      "caption": "Scroll in to where the region" + ("s are." if len(st["rois"]) > 1 else " is.")})
        for r in st["rois"]:
            ring = max(r["rings"], key=_ring_area)
            if len(r["rings"]) > 1:
                notes.append(f"the ROI {r['name']} has {len(r['rings'])} parts; only the largest is drawn")
            pts = _outline(ring, most_points)
            if len(pts) < len(ring) - 1:
                notes.append(f"the outline of the ROI {r['name']} is drawn with {len(pts)} points instead of "
                             f"{len(ring) - 1}")
            steps.append({"do": "draw_roi", "name": r["name"], "points": [[round(x, 1), round(y, 1)] for x, y in pts],
                          "data": r["data"] if r["data"] in ROI_DATA else "all",
                          "caption": f"Take the polygon tool, click along the outline and name the region "
                                     f"{r['name']}."})
        if st["roi_tab"]:
            steps.append({"do": "roi_stats", "view": st["roi_tab"],
                          "caption": "Open ROI Stats" + (" and switch to Factor view." if st["roi_tab"] == "factor"
                                                         else ".")})
    if st["view"]:
        steps.append({"chapter": "The view"})
        steps.append({"do": "zoom_to", "center": st["view"]["center"], "zoom": st["view"]["zoom"],
                      "caption": "Move and scroll the map to the view of the Bookmark."})
    spec = {"title": "CartoScope: rebuild a saved session by hand",
            "subtitle": re.sub(r"^CartoScope:\s*", "", st["title"]), "dataset": st["dataset"], "site": site, "window": [1920, 1080],
            "pace": "normal", "rebuilds": str(bookmark_path), "steps": steps}

    class _Flow(list):
        pass

    def flow(d, node):
        return d.represent_sequence("tag:yaml.org,2002:seq", node, flow_style=True)
    dumper = type("D", (yaml.SafeDumper,), {})
    dumper.add_representer(_Flow, flow)
    for s in steps:
        for k in ("points", "center", "factors"):
            if k in s:
                s[k] = _Flow(_Flow(q) if isinstance(q, list) else q for q in s[k])
    spec["window"] = _Flow(spec["window"])
    text = yaml.dump(spec, Dumper=dumper, sort_keys=False, allow_unicode=True, width=10000)
    head = "# Written by `cartoagent video from-bookmark`: the steps that rebuild a Bookmark file by hand.\n" \
           "# The captions are first drafts: edit them. Not rebuilt: " + ("; ".join(notes) if notes else "nothing") + ".\n"
    return head + text, notes


def bookmark_differences(given, made, tol_um=None):
    """Sentences on how the Bookmark file of a recording (made) differs from the one it rebuilds (given)."""
    g, m, out = bookmark_state(given), bookmark_state(made), []
    if g["dataset"] != m["dataset"]:
        out.append(f"the Dataset differs: {m['dataset']} instead of {g['dataset']}")
    key = lambda ly: (ly["kind"], ly["name"])                                  # noqa: E731
    gl, ml = {key(x): x for x in g["layers"]}, {key(x): x for x in m["layers"]}
    for k in gl:
        if k not in ml:
            out.append(f"the {k[0]} layer {k[1]} is missing")
            continue
        for what, word in (("mode", "display mode"), ("highlight", "highlighted factors"), ("visible", "visibility")):
            if gl[k].get(what) != ml[k].get(what):
                out.append(f"the {word} of {k[1]} is {ml[k].get(what)} instead of {gl[k].get(what)}")
    out += [f"the {k[0]} layer {k[1]} is extra" for k in ml if k not in gl]
    if [key(x) for x in g["layers"] if key(x) in ml] != [key(x) for x in m["layers"] if key(x) in gl]:
        out.append("the layers are in another order")
    gr, mr = {r["name"]: r for r in g["rois"]}, {r["name"]: r for r in m["rois"]}
    for name, r in gr.items():
        if name not in mr:
            out.append(f"the ROI {name} is missing")
            continue
        a, b2 = sum(map(_ring_area, r["rings"])), sum(map(_ring_area, mr[name]["rings"]))
        if a <= 0:                                   # a given outline with no area: nothing to take a share of
            if b2 > 0:
                out.append(f"the ROI {name} has an area of {b2:,.0f} um2, and no area in the given Bookmark file")
            continue
        line = f"the ROI {name} has {b2 / a * 100 - 100:+.1f}% of area ({b2:,.0f} instead of {a:,.0f} um2)"
        try:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            pa = unary_union([Polygon(x).buffer(0) for x in r["rings"]])
            pb = unary_union([Polygon(x).buffer(0) for x in mr[name]["rings"]])
            both = pa.union(pb).area
            share = pa.intersection(pb).area / both if both > 0 else 0.0
            far = max(pa.hausdorff_distance(pb), 0.0)
            line = (f"the ROI {name} was drawn by hand: it shares {share * 100:.1f}% of its area with the given one, "
                    f"and its outline is at most {far:.1f} um away")
            if share > 0.9999:
                line = None
        except ImportError:
            if abs(b2 / a - 1) < 1e-4:
                line = None
        if line:
            out.append(line)
    out += [f"the ROI {name} is extra" for name in mr if name not in gr]
    if g["view"] and m["view"]:
        um_px = UM_PER_PX_AT_ZOOM_0 / 2 ** g["view"]["zoom"]
        d = math.hypot(g["view"]["center"][0] - m["view"]["center"][0], g["view"]["center"][1] - m["view"]["center"][1])
        tol = tol_um if tol_um is not None else 20 * um_px                     # 20 pixels of the given view
        if d > tol or abs(g["view"]["zoom"] - m["view"]["zoom"]) > 0.08:
            out.append(f"the view differs: centre {d:.1f} um away, zoom {m['view']['zoom']:.2f} instead of "
                       f"{g['view']['zoom']:.2f}")
    if g["roi_tab"] != m["roi_tab"]:
        out.append(f"the ROI drawer shows {m['roi_tab'] or 'no statistics'} instead of {g['roi_tab'] or 'no statistics'}")
    return out


# ---------------------------------------------------------------------------------------------------------------
# what is drawn into the page
# ---------------------------------------------------------------------------------------------------------------

OVERLAY_JS = r"""
(scale) => {
  if (window.__cartoTour) return;
  const root = document.createElement('div');
  root.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none;' +
    'font-family:-apple-system,BlinkMacSystemFont,Helvetica,Arial,sans-serif';
  document.documentElement.appendChild(root);
  const px = (v) => (v * scale) + 'px';
  const mk = (css) => { const d = document.createElement('div'); d.style.cssText = css; root.appendChild(d); return d; };
  const card = mk('position:absolute;inset:0;background:#0b1220;color:#fff;display:flex;flex-direction:column;' +
    'align-items:center;justify-content:center;opacity:0;transition:opacity .35s');
  const cap = mk('position:absolute;box-sizing:border-box;background:rgba(11,18,32,.93);color:#fff;font-size:' + px(28) +
    ';line-height:1.3;padding:' + px(12) + ' ' + px(26) + ';border-radius:' + px(12) +
    ';border:1px solid rgba(255,255,255,.28);opacity:0;transition:opacity .2s;text-align:center');
  const ring = mk('position:absolute;box-sizing:border-box;border:' + px(4) + ' solid #ffd21f;border-radius:' + px(9) +
    ';box-shadow:0 0 0 ' + px(5) + ' rgba(255,210,31,.3);opacity:0;transition:opacity .15s');
  const tag = mk('position:absolute;background:#ffd21f;color:#111;font-size:' + px(22) + ';font-weight:600;padding:' +
    px(7) + ' ' + px(14) + ';border-radius:' + px(8) + ';opacity:0;transition:opacity .15s;white-space:nowrap');
  const cur = mk('position:absolute;left:0;top:0;transform:translate(' + (innerWidth / 2) + 'px,' + (innerHeight / 2) +
    'px);opacity:0');
  const cs = 26 * scale;
  cur.innerHTML = '<svg width="' + cs + '" height="' + cs + '" viewBox="0 0 24 24" style="display:block">' +
    '<path d="M2 1l16 12-7 1.3 4 7.4-3 1.5-3.9-7.5L3 20.5z" fill="#fff" stroke="#000" stroke-width="1.5"/></svg>';
  const rip = mk('position:absolute;box-sizing:border-box;width:' + px(44) + ';height:' + px(44) + ';margin:' + px(-22) +
    ' 0 0 ' + px(-22) + ';border-radius:50%;border:' + px(4) + ' solid #ffd21f;opacity:0');
  // a near-invisible dot whose short animation makes the browser send frames after an overlay change, also when
  // the page itself is still (otherwise a new caption may never reach the video)
  const kick = mk('position:absolute;left:0;top:0;width:2px;height:2px;background:#000;opacity:0.02');
  const nudge = () => kick.animate([{transform: 'translateX(0px)'}, {transform: 'translateX(1px)'}],
                                   {duration: 600, iterations: 1});
  window.__cartoTour = {
    card(title, sub) {
      nudge();
      cur.style.opacity = 0;             // no pointer on the title and end cards (it comes back with the next move)
      card.textContent = '';
      const a = document.createElement('div'); a.textContent = title;
      a.style.cssText = 'font-size:' + px(60) + ';font-weight:700;max-width:80%;text-align:center';
      const b = document.createElement('div'); b.textContent = sub || '';
      b.style.cssText = 'font-size:' + px(30) + ';margin-top:' + px(22) + ';opacity:.8;max-width:75%;text-align:center';
      card.appendChild(a); card.appendChild(b); card.style.opacity = 1;
    },
    cardOff() { card.style.opacity = 0; nudge(); },
    caption(t) {
      nudge();
      if (!t) { cap.style.opacity = 0; return; }
      // bottom centre of the window; at most 60% of its width, so a long caption wraps instead of
      // reaching the overview map (lower left) or the scale bar (lower right)
      cap.textContent = t;
      cap.style.maxWidth = (innerWidth * 0.6) + 'px';
      cap.style.left = '0px'; cap.style.bottom = px(40);
      const w = cap.offsetWidth;
      cap.style.left = ((innerWidth - w) / 2) + 'px';
      cap.style.opacity = 1;
    },
    callout(x, y, w, h, label) {
      nudge();
      const p = 6 * scale;
      ring.style.left = (x - p) + 'px'; ring.style.top = (y - p) + 'px';
      ring.style.width = (w + 2 * p) + 'px'; ring.style.height = (h + 2 * p) + 'px';
      ring.style.opacity = 1;
      if (!label) { tag.style.opacity = 0; return; }
      tag.textContent = label;
      const tw = tag.offsetWidth, th = tag.offsetHeight, g = 18 * scale;
      // the label goes beside the ring where it hides no text of the page (a list row's own name, the next chip):
      // right, left, above, below, in that order; the first place that is on screen and free of text wins
      const fit = (tx, ty) => [Math.min(Math.max(8, tx), innerWidth - tw - 8), Math.min(Math.max(8, ty), innerHeight - th - 8)];
      const cands = [fit(x + w + p + g, y + h / 2 - th / 2), fit(x - p - g - tw, y + h / 2 - th / 2),
                     fit(x + w / 2 - tw / 2, y - p - g - th), fit(x + w / 2 - tw / 2, y + h + p + g)];
      const clear = (tx, ty) => {
        if (tx < x + w + p && tx + tw > x - p && ty < y + h + p && ty + th > y - p) return false;   // on the ring
        for (let i = 0; i <= 4; i++) for (let j = 0; j <= 2; j++) {
          const e = document.elementFromPoint(tx + tw * i / 4, ty + th * j / 2);
          if (!e || e.tagName === 'CANVAS') continue;
          for (const n of e.childNodes) if (n.nodeType === 3 && n.textContent.trim()) return false;
        }
        return true;
      };
      const [tx, ty] = cands.find(([a, b]) => clear(a, b)) || cands[0];
      tag.style.left = tx + 'px'; tag.style.top = ty + 'px'; tag.style.opacity = 1;
    },
    calloutOff() { ring.style.opacity = 0; tag.style.opacity = 0; nudge(); },
    labelOff() { tag.style.opacity = 0; nudge(); },
    key(name) {
      // a key that is pressed: a badge above the caption
      nudge();
      tag.textContent = '⌨ ' + name;
      tag.style.left = ((innerWidth - tag.offsetWidth) / 2) + 'px';
      tag.style.top = (innerHeight - 130 * scale - tag.offsetHeight) + 'px';
      tag.style.opacity = 1;
    },
    cursor(x, y, ms) {
      cur.style.opacity = 1;
      cur.style.transition = 'transform ' + ms + 'ms cubic-bezier(.4,0,.2,1)';
      cur.style.transform = 'translate(' + (x - 2 * scale) + 'px,' + (y - 1 * scale) + 'px)';
    },
    ripple(x, y) {
      rip.style.left = x + 'px'; rip.style.top = y + 'px';
      rip.animate([{opacity: 1, transform: 'scale(.4)'}, {opacity: 0, transform: 'scale(1.7)'}], {duration: 380});
    },
  };
}
"""


class StepFailed(UserFixableError):
    """A step did not find its control or did not have its effect. `step` is its number (from 1)."""

    def __init__(self, step, msg):
        super().__init__(f"step {step}: {msg}")
        self.step = step


# ---------------------------------------------------------------------------------------------------------------
# the session: a browser page, the recording, and the CartoScope actions
# ---------------------------------------------------------------------------------------------------------------

class Session:
    def __init__(self, page, cdp, spec, workdir, record=True):
        self.page, self.cdp, self.spec, self.record = page, cdp, spec, record
        self.w, self.h = spec["window"]
        self.pace = spec["pace"] if record else 0.0
        self.scale = self.w / 1920.0
        self.frames_dir = Path(workdir) / "frames"
        self.frame_times, self.frame_paths = [], []
        self.cuts, self.captions, self.chapters = [], [], []
        self.t_start = self.t_end = None
        self.last_frame = 0.0
        self.caption_since = None           # (recording time, text) of the caption on screen
        self.clips = spec.get("_clips") or {}      # the voice-over: {text: (wav, seconds)}
        self.spoken, self.say_since = [], None     # (recording time, wav) of each clip; the one being spoken
        self.console, self.failed_requests = [], []
        self.step_no = 0
        page.on("console", lambda m: self.console.append(f"{m.type}: {m.text[:300]}") if m.type == "error" else None)
        page.on("requestfailed", lambda r: self.failed_requests.append(r.url[:300]))
        self.inflight, self.last_net = {}, 0.0          # requests under way: the layers are still loading
        page.on("request", self._req_start)
        page.on("requestfinished", self._req_end)
        page.on("requestfailed", self._req_end)

    def _req_start(self, r):
        self.inflight[id(r)] = time.time()
        self.last_net = time.time()

    def _req_end(self, r):
        self.inflight.pop(id(r), None)
        self.last_net = time.time()

    def loading(self):
        """Requests under way that started in the last 20 s (a connection that stays open is not loading)."""
        now = time.time()
        return any(now - t < 20 for t in self.inflight.values())

    # ---- recording ------------------------------------------------------------------------------------------
    async def start(self):
        if not self.record:
            self.t_start = time.time()
            return
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.cdp.on("Page.screencastFrame", lambda ev: asyncio.ensure_future(self._frame(ev)))
        # every second frame of the browser's 60 per second: the video has 30, and the frames are large files
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": self.w,
                                                     "maxHeight": self.h, "everyNthFrame": 2})
        self.t_start = time.time()

    async def _frame(self, ev):
        t = time.time()
        path = self.frames_dir / f"{len(self.frame_paths):06d}.jpg"
        path.write_bytes(base64.b64decode(ev["data"]))
        self.frame_times.append(t)
        self.frame_paths.append(path)
        self.last_frame = t
        try:
            await self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
        except Exception:
            pass

    async def stop(self):
        await self.caption(None)
        self.t_end = time.time()
        if self.record:
            await self.sleep(0.3, scaled=False)
            await self.cdp.send("Page.stopScreencast")

    def video_time(self, t=None):
        cuts = merge_cuts(self.cuts)
        return out_time(time.time() if t is None else t, cuts) - out_time(self.t_start, cuts)

    async def sleep(self, seconds, scaled=True):
        s = seconds * (self.pace if scaled else 1.0)
        if s > 0:
            await self.page.wait_for_timeout(int(s * 1000))

    async def settle(self, timeout=25.0, cut_from=None):
        """Wait until the page has finished: no request under way, and no new frame or request for QUIET_S (or
        the timeout). In the video this waiting plays fast, so a layer fills in at once instead of in blocks."""
        t0 = time.time() if cut_from is None else cut_from
        await self.page.wait_for_timeout(250)
        while time.time() - t0 < timeout:
            last = max(self.last_net, self.last_frame if self.record else 0.0, t0)
            if not self.loading() and time.time() - last >= QUIET_S:
                break
            await self.page.wait_for_timeout(100)
        if not self.record:
            return
        a, b = t0 + WAIT_HEAD_S, time.time() - 0.05
        if b - a >= MIN_WAIT_S:
            self.cuts.append((a, b, WAIT_FAST_S))

    async def js(self, call, *args):
        if not self.record:
            return
        await self.page.evaluate(OVERLAY_JS, self.scale)
        await self.page.evaluate(f"(a) => window.__cartoTour.{call}(...a)", list(args))

    # ---- titles ---------------------------------------------------------------------------------------------
    async def caption(self, text):
        now = time.time()
        if self.caption_since:
            t0, old = self.caption_since
            self.captions.append((t0, now, old))
        self.caption_since = (now, text) if text else None
        await self.js("caption", text or "")

    async def caption_read(self):
        """Hold until the caption on screen has been up for its reading time, counted in video time."""
        if not (self.record and self.caption_since):
            return
        t0, text = self.caption_since
        shown = self.video_time() - self.video_time(t0)
        await self.sleep(max(0.0, reading_seconds(text) - shown / max(self.pace, 1e-6)))

    def say(self, text):
        """Start a spoken sentence now (it is put into the sound track at this moment of the video)."""
        if self.record and text in self.clips:
            wav, seconds = self.clips[text]
            self.spoken.append((time.time(), wav))
            self.say_since = (time.time(), seconds)

    async def say_done(self):
        """Hold until the sentence being spoken has ended, counted in video time."""
        if not (self.record and self.say_since):
            return
        t0, seconds = self.say_since
        self.say_since = None
        gone = self.video_time() - self.video_time(t0)
        await self.sleep(max(0.0, seconds + VOICE_TAIL_S - gone), scaled=False)

    async def card(self, title, sub, seconds, keep=False):
        """A card over the page; keep=True (the end card) leaves it up to the last frame."""
        await self.js("calloutOff")
        await self.js("card", title, sub or "")
        await self.sleep(seconds)
        if keep:
            return
        await self.js("cardOff")
        await self.sleep(0.45, scaled=False)

    # ---- pointing and clicking ------------------------------------------------------------------------------
    async def box(self, locator, what):
        """The bounding box of a control once it has stopped moving (menus and windows open with an animation)."""
        try:
            await locator.wait_for(state="visible", timeout=20000)
        except Exception:
            raise StepFailed(self.step_no, f"did not find {what}")
        prev = None
        for _ in range(25):
            b = await locator.bounding_box()
            if b and prev and all(abs(b[k] - prev[k]) < 0.5 for k in ("x", "y", "width", "height")):
                return b
            prev = b
            await self.page.wait_for_timeout(80)
        if not prev:
            raise StepFailed(self.step_no, f"{what} is not on screen")
        return prev

    async def point(self, x, y):
        await self.js("cursor", x, y, int(380 * self.pace))
        await self.page.mouse.move(x, y, steps=6)
        await self.sleep(0.40)

    async def click(self, locator, what, label=None, double=False, shown=True):
        b = await self.box(locator, what)
        cx, cy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        if shown:
            await self.point(cx, cy)
            await self.js("callout", b["x"], b["y"], b["width"], b["height"], label or "")
            await self.sleep(0.45 + len(label or "") / 28.0)
            await self.js("ripple", cx, cy)
        if double:
            await self.page.mouse.dblclick(cx, cy)
        else:
            await self.page.mouse.click(cx, cy)
        if shown:
            # off at once: a click often moves the layout (a menu closes, a page loads), and a ring left in place
            # would then sit on another control
            await self.js("calloutOff")
            await self.sleep(0.25)
        return time.time()

    # ---- CartoScope controls --------------------------------------------------------------------------------
    def layer_row(self, layer=None):
        rows = self.page.locator('[role="button"]:has([role="combobox"])')
        return (rows.filter(has_text=layer) if layer else rows).first

    async def do_load_dataset(self, st):
        t = await self.click(self.page.locator('[role="dialog"] button', has_text=re.compile(r"^Load$")).first,
                             "the Load button of the launch window", st.get("label") or "Load")
        try:
            await self.page.locator('button[aria-label="Add gene, factor, or background layers."], '
                                    '[aria-label="Add gene, factor, or background layers."] button').first.wait_for(
                state="visible", timeout=120000)
        except Exception:
            raise StepFailed(self.step_no, "the map view did not open after Load")
        return t

    async def do_add_layer(self, st):
        item = LAYER_KINDS[st["kind"]]
        await self.click(self.page.get_by_role("button", name="Add gene, factor, or background layers."),
                         "the Load button above the layer list", "Add a layer")
        await self.click(self.page.get_by_text(item, exact=True), f"'{item}' in the menu", item)
        dlg = self.page.locator('[role="dialog"]').last
        row = dlg.locator("p", has_text=st["name"]).first
        try:
            await row.wait_for(state="visible", timeout=20000)
        except Exception:
            names = await dlg.locator("p").all_text_contents()
            raise StepFailed(self.step_no, f"no layer with {st['name']!r} in its name; the window lists: "
                             + "; ".join(n for n in names[1:] if n and not n.startswith("Add to")))
        await self.click(row.locator("xpath=..").locator("svg").first, "the plus sign of the layer",
                         st.get("label") or "Add this layer")
        return await self.click(dlg.get_by_role("button", name="Done"), "Done", "Done")

    async def _select(self, combo, option, what, label):
        await self.click(combo, what, label)
        opt = self.page.locator('[role="option"]', has_text=option).first
        try:
            await opt.wait_for(state="visible", timeout=8000)
        except Exception:
            have = await self.page.locator('[role="option"]').all_text_contents()
            await self.page.keyboard.press("Escape")
            raise StepFailed(self.step_no, f"{what} has no choice {option!r}; it offers: {', '.join(have[1:])}")
        return await self.click(opt, f"the choice {option!r}", option if len(option) < 30 else None)

    async def do_set_mode(self, st):
        combo = self.layer_row(st.get("layer")).locator('[role="combobox"]').nth(1)
        return await self._select(combo, st["mode"], "the display mode of the layer", st.get("label") or "Display mode")

    async def do_set_layer(self, st):
        combo = self.layer_row(st.get("layer")).locator('[role="combobox"]').nth(0)
        return await self._select(combo, st["to"], "the model of the layer", st.get("label") or "Model")

    async def factor_panel_open(self):
        return await self.page.get_by_text("Explore Factors", exact=True).is_visible()

    async def do_factor_panel(self, st):
        if await self.factor_panel_open():
            return time.time()
        row = self.layer_row(st.get("layer"))
        t = await self.click(row.locator("button").nth(1), "the Factor drawer button of the layer",
                             st.get("label") or "Open the Factor drawer")
        try:
            await self.page.get_by_text("Explore Factors", exact=True).wait_for(state="visible", timeout=20000)
        except Exception:
            raise StepFailed(self.step_no, "the Factor drawer did not open")
        await self.page.mouse.move(self.w * 0.5, self.h * 0.5)       # off the button: its tooltip covers the list
        return t

    def chip(self, k):
        return self.page.locator(f"xpath=//p[normalize-space()='Factors']/following::p[normalize-space()='{k}'][1]")

    async def do_highlight(self, st):
        if not await self.factor_panel_open():
            raise StepFailed(self.step_no, "the Factor drawer is closed: add a 'factor_panel' step before 'highlight'")
        t = time.time()
        labels = st.get("label")
        for i, k in enumerate(st["factors"]):
            lab = labels[i] if isinstance(labels, list) and i < len(labels) else (labels if isinstance(labels, str)
                                                                                  else f"Factor {k}")
            t = await self.click(self.chip(k), f"the chip of factor {k}", lab, double=True)
            await self.page.mouse.move(self.w * 0.45, self.h * 0.5)   # the chip's details box covers its neighbours
            await self.js("cursor", self.w * 0.45, self.h * 0.5, int(300 * self.pace))
        return t

    async def do_reset_factors(self, st):
        return await self.click(self.page.locator("xpath=//p[normalize-space()='Factors']/following::*"
                                                  "[normalize-space()='Reset'][1]"),
                                "Reset in the Factors list", st.get("label") or "Reset")

    async def click_at(self, b, label=None, double=False):
        """Point at a box on screen (x, y, width, height), show the callout and click its middle."""
        cx, cy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        if self.record and self.pace > 0:
            await self.point(cx, cy)
            await self.js("callout", b["x"], b["y"], b["width"], b["height"], label or "")
            await self.sleep(0.45 + len(label or "") / 28.0)
            await self.js("ripple", cx, cy)
        await (self.page.mouse.dblclick(cx, cy) if double else self.page.mouse.click(cx, cy))
        if self.record and self.pace > 0:
            await self.js("calloutOff")
            await self.sleep(0.25)
        return time.time()

    async def _drawer(self, name, marker, label):
        """Open one of the drawers of the top bar unless it is open (marker: a locator only it shows)."""
        if await marker.count() and await marker.first.is_visible():
            return time.time()
        t = await self.click(self.page.locator(f'button[aria-label^="Toggle {name} drawer"]').first,
                             f"the {name} button of the top bar", label)
        try:
            await marker.first.wait_for(state="visible", timeout=20000)
        except Exception:
            raise StepFailed(self.step_no, f"the {name} drawer did not open")
        await self.page.mouse.move(self.w * 0.5, self.h * 0.6)        # off the button: its tooltip covers the drawer
        await self.page.wait_for_timeout(300)
        return t

    async def do_gene_panel(self, st):
        return await self._drawer("Gene", self.page.get_by_role("button", name="Gene List"),
                                  st.get("label") or "Open the Gene drawer")

    async def do_roi_panel(self, st):
        return await self._drawer("ROI", self.page.get_by_role("button", name="Show marker genes for ROI."),
                                  st.get("label") or "Open the ROI drawer")

    async def do_add_gene(self, st):
        gene = str(st["gene"])
        await self.do_gene_panel({})
        # the search box of the gene list; a multi-sample session has a filter row in its place
        box = self.page.locator('input[type="search"][placeholder="Type to search"], input[placeholder="Filter value"]')
        if not (await box.count() and await box.first.is_visible()):
            # the magnifier is the third button after the Single / Group choice (an older site: after 'Mode')
            find = self.page.locator("xpath=//button[@aria-label='Gene group mode']/following::button[3]")
            if not await find.count():
                find = self.page.locator("xpath=//p[normalize-space()='Mode']/following::button[3]")
            await self.click(find, "the search button of the gene list", "Search")
        try:
            await box.first.wait_for(state="visible", timeout=8000)
        except Exception:
            raise StepFailed(self.step_no, "the search box of the gene list did not open")
        await self.click(box.first, "the search box of the gene list", None)
        await self.page.keyboard.press("ControlOrMeta+a")
        await self.page.keyboard.type(gene, delay=int(70 * self.pace))
        row = self.page.locator("p", has_text=re.compile("^" + re.escape(gene) + "$")).first
        try:
            await row.wait_for(state="visible", timeout=8000)
        except Exception:
            raise StepFailed(self.step_no, f"the gene list has no gene {gene!r} (is it on the panel?)")
        return await self.click(row.locator("xpath=..").locator("svg").first, "the plus sign of the gene",
                                st.get("label") or f"Add {gene}")

    async def tool_box(self, index):
        """The box of a drawing tool: the tools are the last five buttons of the column at the left of the map
        (polygon, wand, brush, eraser, delete). They have no names."""
        boxes = await self.page.evaluate("""() => {
            const bs = [...document.querySelectorAll('button')].map(b => b.getBoundingClientRect())
                .filter(r => r.width > 18 && r.width < 44 && r.height > 18 && r.height < 44);
            const col = {};
            for (const r of bs) { const k = Math.round(r.x); (col[k] = col[k] || []).push(r); }
            let best = [];
            for (const k in col) if (col[k].length > best.length && +k < innerWidth * 0.4) best = col[k];
            best.sort((a, b) => a.y - b.y);
            return best.slice(-5).map(r => ({x: r.x, y: r.y, width: r.width, height: r.height}));
        }""")
        if len(boxes) < 5:
            raise StepFailed(self.step_no, "did not find the drawing tools at the left of the map")
        return boxes[index]

    async def do_draw_roi(self, st):
        await self.do_roi_panel({})
        _, box = await self.view()
        vx, vy, vw, vh = await self.visible_map(box)
        pts = [await self.to_screen(float(x), float(y)) for x, y in st["points"]]
        if any(not (vx + 4 <= x <= vx + vw - 4 and vy + 4 <= y <= vy + vh - 4) for x, y in pts):
            raise StepFailed(self.step_no, "a point of the ROI is outside the visible map: add a 'zoom_to' step "
                                           "before it that shows the whole region")
        await self.click_at(await self.tool_box(0), "Polygon tool")
        quick = min(1.0, 12.0 / len(pts))           # a long outline is clicked faster
        t_draw = None
        for i, (x, y) in enumerate(pts):
            if i == DRAW_HEAD_POINTS:
                t_draw = time.time()
            await self.js("cursor", x, y, int(260 * self.pace * quick))
            await self.page.mouse.move(x, y, steps=8)
            await self.sleep(0.22 * quick)
            last = i == len(pts) - 1
            await self.js("ripple", x, y)
            if last and t_draw and self.record and time.time() - t_draw > DRAW_FAST_S + 2:
                self.cuts.append((t_draw, time.time(), DRAW_FAST_S))     # the rest of a long outline plays fast
            await (self.page.mouse.dblclick(x, y) if last else self.page.mouse.click(x, y))
            await self.page.wait_for_timeout(120)
        name = self.page.locator('input[placeholder="Enter Name Here"]')
        try:
            await name.first.wait_for(state="visible", timeout=10000)
        except Exception:
            raise StepFailed(self.step_no, "the ROI drawer did not ask for a name after the polygon was closed")
        await self.click(name.first, "the name of the ROI", "Name the ROI")
        if str(st["name"]).strip():          # the field holds a default '#NNNNN': replace it; a blank name keeps it
            await self.page.keyboard.press("ControlOrMeta+a")
            await self.page.keyboard.type(str(st["name"]), delay=int(55 * self.pace))
        await self.click(self.page.get_by_text(re.compile(ROI_DATA[st.get("data", "all")])).first, "the data option",
                         "Load its data")
        t = await self.click(self.page.locator("button", has_text=re.compile(r"^Create$")).last, "Create", "Create")
        try:
            await self.page.locator("p", has_text=str(st["name"])).first.wait_for(state="visible", timeout=60000)
        except Exception:
            raise StepFailed(self.step_no, "the new ROI did not appear in the ROI drawer")
        return t

    async def do_roi_stats(self, st):
        await self.do_roi_panel({})
        t = await self.click(self.page.get_by_role("button", name="Show marker genes for ROI."),
                             "ROI Stats", st.get("label") or "ROI Stats")
        view = st.get("view", "gene")
        btn = self.page.get_by_role("button", name="Factor view" if view == "factor" else "Gene view")
        try:
            await btn.first.wait_for(state="visible", timeout=30000)
        except Exception:
            raise StepFailed(self.step_no, "the ROI statistics did not open")
        if view == "factor":
            t = await self.click(btn.first, "Factor view", "Factor view")
        return t

    def locate(self, st):
        """The control a step names: css, role with name, or text (with nth and exact). Returns (locator, what)."""
        if st.get("css"):
            loc, what = self.page.locator(st["css"]), f"the control {st['css']!r}"
        elif st.get("role"):
            loc, what = self.page.get_by_role(st["role"], name=st["name"], exact=bool(st.get("exact", True))), \
                f"the {st['role']} {st['name']!r}"
        else:
            loc, what = self.page.get_by_text(st["text"], exact=bool(st.get("exact", True))), f"the text {st['text']!r}"
        return loc.nth(int(st.get("nth", 0))), what

    async def map_box(self, at):
        """A small box around a place on the map given in um; it must be on the visible map."""
        _, box = await self.view()
        vx, vy, vw, vh = await self.visible_map(box)
        x, y = await self.to_screen(float(at[0]), float(at[1]))
        if not (vx + 4 <= x <= vx + vw - 4 and vy + 4 <= y <= vy + vh - 4):
            raise StepFailed(self.step_no, f"[{at[0]:g}, {at[1]:g}] um is not on the visible map: add a 'zoom_to' "
                                           "step before it")
        r = 16 * self.scale
        return {"x": x - r, "y": y - r, "width": 2 * r, "height": 2 * r}

    async def do_click(self, st):
        if st.get("at") is not None:
            return await self.click_at(await self.map_box(st["at"]), st.get("label"), double=bool(st.get("double")))
        loc, what = self.locate(st)
        return await self.click(loc, what, st.get("label"), double=bool(st.get("double")))

    async def do_hover(self, st):
        """Rest the pointer on a control or a place of the map, so that its tooltip or preview shows."""
        if st.get("at") is not None:
            b = await self.map_box(st["at"])
        else:
            loc, what = self.locate(st)
            b = await self.box(loc, what)
        cx, cy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        shown = self.record and self.pace > 0
        if shown:
            await self.point(cx, cy)
            await self.js("callout", b["x"], b["y"], b["width"], b["height"], st.get("label") or "")
            await self.sleep(0.6 + len(st.get("label") or "") / 28.0)
            await self.js("labelOff")       # the ring stays while the pointer rests; the label would hide the tooltip
        await self.page.mouse.move(cx + 1, cy + 1)          # a last small move: hover handlers fire on movement
        await self.page.mouse.move(cx, cy)
        await self.sleep(float(st.get("seconds", 1.2)), scaled=False)
        if shown:
            await self.js("calloutOff")
        return time.time()

    async def drag_path(self, sx, sy, ex, ey, start_box, label):
        """Press at (sx, sy), move to (ex, ey) and let go, with the callout at the start."""
        if self.record and self.pace > 0:
            await self.point(sx, sy)
            await self.js("callout", start_box["x"], start_box["y"], start_box["width"], start_box["height"],
                          label or "")
            await self.sleep(0.45 + len(label or "") / 28.0)
            await self.js("ripple", sx, sy)
        else:
            await self.page.mouse.move(sx, sy)
        await self.page.mouse.down()
        await self.page.mouse.move(sx + 4 * self.scale, sy + 4 * self.scale, steps=2)   # past a drag threshold
        await self.page.wait_for_timeout(120)
        await self.js("cursor", ex, ey, int(650 * self.pace))
        await self.page.mouse.move(ex, ey, steps=24)
        await self.page.wait_for_timeout(180)
        await self.page.mouse.up()
        if self.record and self.pace > 0:
            await self.sleep(0.25)
            await self.js("calloutOff")
        return time.time()

    async def do_drag(self, st):
        """Drag a control (or a place of the map) onto another control, or by [dx, dy] pixels."""
        if st.get("at") is not None:
            b = await self.map_box(st["at"])
        else:
            loc, what = self.locate(st)
            b = await self.box(loc, what)
        sx, sy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        if st.get("onto") is not None:
            loc2, what2 = self.locate(st["onto"])
            b2 = await self.box(loc2, what2)
            ex, ey = b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] / 2
        else:
            ex, ey = sx + float(st["by"][0]) * self.scale, sy + float(st["by"][1]) * self.scale
        return await self.drag_path(sx, sy, ex, ey, b, st.get("label") or "Drag")

    async def do_slider(self, st):
        """Set a slider (role slider or a range input; in a layer's row with 'layer') to a value, by dragging its
        handle as a user does, then by the arrow keys for the last steps."""
        scope = self.layer_row(st.get("layer")) if st.get("layer") else self.page
        inp = scope.locator(st.get("css") or '[role="slider"], input[type="range"]').nth(int(st.get("nth", 0)))
        try:
            await inp.wait_for(state="attached", timeout=20000)
        except Exception:
            raise StepFailed(self.step_no, "did not find the slider")
        info = await inp.evaluate("""(e) => {
            const num = (a, b) => { const v = parseFloat(e.getAttribute(a) ?? e[b]); return isNaN(v) ? null : v; };
            let root = e, r = e.getBoundingClientRect();
            while (root.parentElement && r.width < 40) { root = root.parentElement; r = root.getBoundingClientRect(); }
            return {min: num('aria-valuemin', 'min'), max: num('aria-valuemax', 'max'),
                    now: num('aria-valuenow', 'value'), step: num('step', 'step'),
                    box: {x: r.x, y: r.y, width: r.width, height: r.height}};
        }""")
        lo, hi, now, b = info["min"], info["max"], info["now"], info["box"]
        if lo is None or hi is None or now is None or hi <= lo:
            raise StepFailed(self.step_no, "the slider does not say its range")
        want = min(max(float(st["value"]), lo), hi)
        cy = b["y"] + b["height"] / 2
        sx = b["x"] + (now - lo) / (hi - lo) * b["width"]
        ex = b["x"] + (want - lo) / (hi - lo) * b["width"]
        t = await self.drag_path(sx, cy, ex, cy, b, st.get("label") or "Slide")
        step = info["step"] or (hi - lo) / 100.0
        for _ in range(200):                                    # the arrow keys do the last steps exactly
            got = await inp.evaluate("(e) => parseFloat(e.getAttribute('aria-valuenow') ?? e.value)")
            if got is None or abs(got - want) <= step / 2:
                break
            await inp.focus()
            await self.page.keyboard.press("ArrowRight" if got < want else "ArrowLeft")
        return t

    async def do_upload(self, st):
        """Click the control that opens the file window and give it a file of the Runbook (nothing leaves the
        browser unless the site sends it)."""
        f = Path(st["file"])
        f = f if f.is_absolute() else Path(self.spec.get("_dir", ".")) / f
        if not f.is_file():
            raise StepFailed(self.step_no, f"the file to open is not there: {f}")
        loc, what = self.locate(st)
        async with self.page.expect_file_chooser(timeout=20000) as chooser:
            t = await self.click(loc, what, st.get("label") or "Open a file")
        await (await chooser.value).set_files(str(f))
        return t

    async def do_scroll(self, st):
        """Turn the mouse wheel over a control (or the middle of the map) by [dx, dy] pixels."""
        if st.get("text") or st.get("css") or st.get("role"):
            loc, what = self.locate(st)
            b = await self.box(loc, what)
            x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        else:
            x, y = self.w * 0.6, self.h * 0.5
            r = 30 * self.scale
            b = {"x": x - r, "y": y - r, "width": 2 * r, "height": 2 * r}
        shown = self.record and self.pace > 0
        if shown:
            await self.point(x, y)
            await self.js("callout", b["x"], b["y"], b["width"], b["height"], st.get("label") or "Scroll")
            await self.sleep(0.45 + len(st.get("label") or "Scroll") / 28.0)
        else:
            await self.page.mouse.move(x, y)
        dx, dy = float(st["by"][0]), float(st["by"][1])
        n = max(1, int(max(abs(dx), abs(dy)) // 120))
        for _ in range(n):
            await self.page.mouse.wheel(dx / n, dy / n)
            await self.sleep(0.06)
        if shown:
            await self.js("calloutOff")
        return time.time()

    async def do_press(self, st):
        shown = self.record and self.pace > 0
        if shown:
            await self.js("key", st.get("label") or st["key"])
            await self.sleep(0.5 + len(st.get("label") or st["key"]) / 28.0)
        await self.page.keyboard.press(st["key"])
        if shown:
            await self.sleep(0.3)
            await self.js("calloutOff")
        return time.time()

    async def do_type(self, st):
        """Click a text field and type into it (a link or an address, a name)."""
        box = self.page.locator(st["css"]).nth(int(st.get("nth", 0)))
        await self.click(box, f"the field {st['css']!r}", st.get("label"))
        text = str(st["value"])
        if st.get("at_once"):
            # a field that applies every partial value (a colour's HEX: '#' alone is black) gets the whole value
            # in one change, then Enter
            await box.fill(text)
            await self.page.keyboard.press("Enter")
            return time.time()
        await self.page.keyboard.press("ControlOrMeta+a")
        await self.page.keyboard.type(text, delay=int(min(55, 1800 / max(len(text), 1)) * self.pace))
        return time.time()

    async def do_wait(self, st):
        await self.sleep(float(st["seconds"]), scaled=False)
        return None

    # ---- the map view -------------------------------------------------------------------------------------------
    async def view(self):
        """The visible map in um, from CartoScope's own readout: (x0, x1, y0, y1), and the map's box on screen."""
        info = await self.page.evaluate(r"""() => {
            const ps = [...document.querySelectorAll('p')];
            const at = (lab) => { const p = ps.find(e => e.textContent.trim() === lab); return p ? p.parentElement.textContent : ''; };
            let r = null;        // the main map is the largest canvas (the overview map and the UMAP are canvases too)
            for (const c of document.querySelectorAll('canvas')) {
                const q = c.getBoundingClientRect();
                if (!r || q.width * q.height > r.width * r.height) r = q;
            }
            return {x: at('X:'), y: at('Y:'), box: r ? [r.x, r.y, r.width, r.height] : null};
        }""")
        num = r"(-?\d+(?:\.\d+)?)"
        mx = re.search(r"\[\s*" + num + r"\s*,\s*" + num, info["x"] or "")
        my = re.search(r"\[\s*" + num + r"\s*,\s*" + num, info["y"] or "")
        if not (mx and my and info["box"]):
            raise StepFailed(self.step_no, "could not read the map's X and Y range (the box at the lower left of the "
                                           "layer list must be open)")
        x0, x1, y0, y1 = float(mx.group(1)), float(mx.group(2)), float(my.group(1)), float(my.group(2))
        # The canvas also lies under the layer list at the left, but the X range is that of the part to the right
        # of it; the Y range is that of the whole height. So the scale comes from Y, and the left edge from it.
        bx, by, bw, bh = info["box"]
        w = abs(x1 - x0) / (abs(y1 - y0) / bh)
        return (x0, x1, y0, y1), [bx + bw - w, by, w, bh]

    async def visible_map(self, box):
        """The part of the map's box that no drawer covers (the Gene, Factor and ROI drawers open at the right)."""
        x, y, w, h = box
        edge = await self.page.evaluate("""() => {
            let e = document.elementFromPoint(innerWidth - 30, innerHeight * 0.55);
            if (!e || e.tagName === 'CANVAS') return null;
            let r = e.getBoundingClientRect();
            while (e.parentElement) {
                const q = e.parentElement.getBoundingClientRect();
                if (q.x < innerWidth * 0.45 || q.width <= 0) break;
                e = e.parentElement; r = q;
            }
            return r.x > innerWidth * 0.45 ? r.x : null;
        }""")
        right = min(x + w, edge - 16 * self.scale) if edge else x + w
        return x, y, right - x, h

    async def to_screen(self, ux, uy):
        """Where a place given in um is on screen. CartoScope's Y readout grows upwards on screen."""
        (x0, x1, y0, y1), (bx, by, bw, bh) = await self.view()
        return bx + (ux - x0) / (x1 - x0) * bw, by + (y1 - uy) / (y1 - y0) * bh

    async def do_zoom_to(self, st):
        ux, uy = float(st["center"][0]), float(st["center"][1])
        _, box = await self.view()
        vx, vy, vw, vh = await self.visible_map(box)
        cx, cy = vx + vw / 2, vy + vh / 2
        if st.get("zoom") is not None:              # the view of a Bookmark: a map zoom, and the centre of the map
            want = UM_PER_PX_AT_ZOOM_0 / 2 ** float(st["zoom"]) * vw
            cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2      # the middle of the map right of the layer list
        else:
            want = float(st["width"])
        m = 40 * self.scale

        def clamp(x, y):
            return min(max(x, vx + m), vx + vw - m), min(max(y, vy + m), vy + vh - m)

        async def drag_to_middle():
            # drag the place to the middle of the visible map; a place far off screen takes several drags
            for _ in range(8):
                sx, sy = await self.to_screen(ux, uy)
                dx, dy = cx - sx, cy - sy
                if abs(dx) < 3 and abs(dy) < 3:
                    return
                ax, ay = clamp(cx - dx / 2, cy - dy / 2)
                ex, ey = clamp(ax + dx, ay + dy)
                await self.point(ax, ay)
                await self.page.mouse.down()
                await self.js("cursor", ex, ey, int(450 * self.pace))
                await self.page.mouse.move(ex, ey, steps=16)
                await self.page.wait_for_timeout(120)             # no fling: stop before letting go
                await self.page.mouse.up()
                await self.page.wait_for_timeout(450)
            raise StepFailed(self.step_no, f"could not bring [{ux:g}, {uy:g}] um to the middle of the map")

        # scroll at the place itself (CartoScope zooms about the cursor), then drag it to the middle
        sx, sy = await self.to_screen(ux, uy)
        if not (vx + m <= sx <= vx + vw - m and vy + m <= sy <= vy + vh - m):
            await drag_to_middle()                                   # it is off screen: bring it in first
            sx, sy = await self.to_screen(ux, uy)
        await self.point(sx, sy)
        shown = self.record and self.pace > 0
        if shown:          # a ring at the place where the wheel turns: the map zooms about it
            r = 30 * self.scale
            await self.js("callout", sx - r, sy - r, 2 * r, 2 * r, st.get("label") or "Scroll to zoom")
            await self.sleep(0.45 + len(st.get("label") or "Scroll to zoom") / 28.0)
        have = None
        for _ in range(500):
            (x0, x1, _y0, _y1), box = await self.view()
            have = abs(x1 - x0) * vw / box[2]
            ratio = have / want
            if (0.995 if st.get("zoom") is not None else 0.97) <= ratio <= (1.005 if st.get("zoom") is not None else 1.03):
                break
            step = 120 if (ratio > 2 or ratio < 0.5) else max(2, min(120, 260 * abs(ratio - 1)))
            await self.page.mouse.wheel(0, -step if ratio > 1 else step)
            await self.page.wait_for_timeout(45 if self.record else 25)
        else:
            raise StepFailed(self.step_no, f"could not reach a visible width of {want:g} um (now {have:.0f} um)")
        if shown:
            await self.js("calloutOff")
        await self.page.wait_for_timeout(350)
        await drag_to_middle()
        return time.time()          # the drag and the scroll stay in the video; only the loading after them plays fast

    # ---- the Bookmark file ------------------------------------------------------------------------------------
    async def do_save_bookmark(self, st, out_path=None):
        """Download the session as a Bookmark file (Save and share current work > Offline > Download): no sign-in,
        nothing is stored on the site."""
        shown = st.get("show", False)
        title = st.get("title") or self.spec["title"]
        desc = st.get("description") or "Saved at the end of a cartoagent video."
        btn = self.page.locator('[aria-label^="Save and share current work"] button, '
                                'button[aria-label^="Save and share current work"]').first
        if not await btn.count():           # a site that gives the button no name: the one left of Help
            btn = self.page.locator("xpath=//button[@aria-label='Help & Documentation']/preceding::button[1]")
        if not await btn.count() or await btn.is_disabled():
            raise StepFailed(self.step_no, "'Save and share current work' is switched off on this site for a visitor who "
                             "is not signed in (the test site offers it)")
        await self.click(btn, "Save and share current work", "Save as a Bookmark", shown=shown)
        dlg = self.page.locator('[role="dialog"]').last
        boxes = dlg.locator('input[type="text"], input:not([type]), textarea:not([aria-hidden="true"])')
        try:
            await boxes.first.wait_for(state="visible", timeout=15000)
        except Exception:
            raise StepFailed(self.step_no, "the Bookmark window did not open")
        named = dlg.locator('input[placeholder*="title" i]'), dlg.locator('textarea[placeholder*="description" i]')
        first, second = (named[0].first, named[1].first) if await named[0].count() and await named[1].count() \
            else (boxes.nth(0), boxes.nth(1))
        await first.click()
        await self.page.keyboard.type(title, delay=18 if shown else 0)
        await second.click()
        await self.page.keyboard.type(desc, delay=18 if shown else 0)
        dl = dlg.locator("button", has_text=re.compile(r"^Download$")).first
        if not await dl.count():
            await self.page.keyboard.press("Escape")
            raise StepFailed(self.step_no, "the Bookmark window has no Download button (is the browser signed in?)")
        async with self.page.expect_download(timeout=60000) as info:
            await self.click(dl, "Download", "Download", shown=shown)
        download = await info.value
        out_path = out_path or getattr(self, "bookmark_out", None)
        if out_path:
            await download.save_as(str(out_path))
            self.bookmark_saved = str(out_path)
        await self.page.wait_for_timeout(500)
        if await dlg.is_visible():
            await self.page.keyboard.press("Escape")
        return time.time()

    # ---- one step -------------------------------------------------------------------------------------------
    async def tidy(self):
        """Close notices that would cover the page ('Data is thinned at this zoom level')."""
        b = self.page.get_by_role("button", name="Don't show this again")
        if await b.count() and await b.first.is_visible():
            await b.first.click()
            await self.page.wait_for_timeout(200)

    async def run_step(self, n, st):
        self.step_no = n
        shown = st.get("show", True) and self.record
        t_begin = time.time()
        if st.get("chapter") and self.record:
            self.chapters.append((t_begin, st["chapter"]))
        if shown and (st.get("say") or st.get("caption")):
            self.say(st.get("say") or st["caption"])
        if st.get("caption") and shown:
            await self.caption(st["caption"])
            await self.sleep(0.3 + 0.15 * reading_seconds(st["caption"]))
        do = st.get("do")
        if do:
            was, self.pace = self.pace, (self.pace if shown else 0.0)
            try:
                if do == "save_bookmark":
                    t_act = await self.do_save_bookmark(st)
                else:
                    t_act = await getattr(self, "do_" + do)(st)
            except StepFailed:
                raise
            except Exception as e:
                raise StepFailed(n, f"{do}: {str(e).splitlines()[0][:300]}")
            finally:
                self.pace = was
            if do != "wait":
                await self.settle(float(st.get("wait", 25)), cut_from=t_act)
            await self.tidy()
        if self.record and not st.get("show", True):
            self.cuts.append((t_begin, time.time(), 0.0))
        elif st.get("caption") or do or (shown and st.get("say")):
            await self.caption_read() if st.get("caption") else await self.sleep(0.35)
            await self.say_done()


# ---------------------------------------------------------------------------------------------------------------
# record and check
# ---------------------------------------------------------------------------------------------------------------

def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


async def _run(spec, url, out, record, workdir, headed=False, keep_frames=False):
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise UserFixableError("the browser driver is not installed: pip install 'cartoagent[video]'  and then "
                               "playwright install chromium")
    w, h = spec["window"]
    out = Path(out)
    result = {"steps": len(spec["steps"]), "url": url, "window": [w, h]}
    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=not headed, args=["--use-angle=metal" if os.uname().sysname
                                              == "Darwin" else "--use-gl=angle", "--enable-gpu",
                                              "--ignore-gpu-blocklist", "--hide-scrollbars"])
        except Exception as e:
            raise UserFixableError(f"could not start the browser ({str(e).splitlines()[0][:200]}): run  "
                                   "playwright install chromium")
        ctx = await browser.new_context(viewport={"width": w, "height": h}, accept_downloads=True)
        page = await ctx.new_page()
        cdp = await ctx.new_cdp_session(page)
        s = Session(page, cdp, spec, workdir, record=record)
        s.bookmark_out = Path(str(out) + ".bookmark.json") if record else None
        failed = None
        try:
            try:
                await page.goto(url, wait_until="networkidle", timeout=120000)
            except Exception as e:
                raise UserFixableError(f"could not open {url}: {str(e).splitlines()[0][:200]}")
            if record:
                await s.js("card", spec["title"], spec.get("subtitle") or "")
            await s.start()
            if record:
                s.chapters.append((s.t_start, "Introduction"))
                if spec.get("say"):
                    await s.sleep(0.3, scaled=False)
                    s.say(spec["say"])
                await s.sleep(2.2)
                await s.say_done()
                await s.js("cardOff")
                await s.sleep(0.5, scaled=False)
            for n, st in enumerate(spec["steps"], 1):
                await s.run_step(n, st)
            await s.caption(None)
            if getattr(s, "bookmark_saved", None):
                result["bookmark"] = s.bookmark_saved
            # the Bookmark file of the end state: always written, shown only when a step asked for it
            if spec.get("bookmark", True) and not any(st.get("do") == "save_bookmark" for st in spec["steps"]):
                t0 = time.time()
                try:
                    s.step_no = len(spec["steps"]) + 1
                    await s.do_save_bookmark({"show": False}, out_path=Path(str(out) + ".bookmark.json"))
                    result["bookmark"] = str(out) + ".bookmark.json"
                except StepFailed as e:
                    result["bookmark_error"] = str(e)
                s.cuts.append((t0, time.time(), 0.0))
            if record and spec.get("end"):
                await s.card(spec["end"], "", 2.0, keep=True)
            await s.stop()
        except StepFailed as e:
            failed = e
            try:
                shot = Path(str(out) + f".failed-step-{e.step}.png")
                await page.screenshot(path=str(shot))
                result["screenshot"] = str(shot)
            except Exception:
                pass
        finally:
            result["console_errors"] = s.console[-30:]
            result["failed_requests"] = s.failed_requests[-30:]
            await ctx.close()
            await browser.close()
    if failed:
        failed.result = result
        raise failed
    if not record:
        return result
    if not s.frame_times:
        raise ToolFailure("the browser delivered no frames")
    cuts = merge_cuts(s.cuts)
    picks = pick_frames(s.frame_times, cuts, s.t_start, s.t_end)
    mp4 = Path(str(out) + ".mp4")
    encode(find_ffmpeg(), s.frame_paths, picks, (w, h), mp4)
    vt = lambda t: out_time(t, cuts) - out_time(s.t_start, cuts)     # noqa: E731
    if s.spoken:
        mix_voice(find_ffmpeg(), mp4, [(vt(t), wav) for t, wav in s.spoken], len(picks) / FPS)
        result["voice"] = {**spec["voice"], "sentences": len(s.spoken)}
    Path(str(out) + ".srt").write_text(srt_text([(vt(a), vt(b), t) for a, b, t in s.captions]))
    Path(str(out) + ".chapters.txt").write_text(chapter_lines([(vt(t), c) for t, c in s.chapters]))
    result.update({"video": str(mp4), "captions": str(out) + ".srt", "chapters": str(out) + ".chapters.txt",
                   "seconds": round(len(picks) / FPS, 1), "recorded_seconds": round(s.t_end - s.t_start, 1),
                   "cut_seconds": round(sum(b - a - k for a, b, k in cuts), 1), "fps": FPS,
                   "frames_from_browser": len(s.frame_times), "mp4_mb": round(mp4.stat().st_size / 1e6, 2)})
    if not keep_frames:
        shutil.rmtree(s.frames_dir, ignore_errors=True)
    return result


def run(steps_path, url, out, record=True, workdir=None, headed=False, keep_frames=False, spec=None):
    """Replay a step file. record=True writes <out>.mp4, .srt, .chapters.txt, .bookmark.json and .video.json;
    record=False only replays (the `check`). Returns the result dict; raises StepFailed for a step that fails."""
    spec = spec or load_steps(steps_path)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(workdir) if workdir else Path(str(out) + ".work")
    sent = 0
    if record:
        ffmpeg = find_ffmpeg()                          # fail before the browser starts
        if spec.get("voice"):
            spec["_clips"], sent = prepare_voice(spec, str(out) + ".voice", ffmpeg)
    result = asyncio.run(_run(spec, url, out, record, workdir, headed=headed, keep_frames=keep_frames))
    result["steps_file"] = str(steps_path)
    result["steps_sha256"] = _sha(steps_path)
    if record and spec.get("rebuilds"):
        given = Path(steps_path).parent / spec["rebuilds"]
        result["rebuilds"] = str(given)
        if not given.is_file():
            result["differences"] = [f"the Bookmark file to compare with was not found: {given}"]
        elif not result.get("bookmark"):
            result["differences"] = ["this recording has no Bookmark file to compare"]
        else:
            try:
                result["differences"] = bookmark_differences(json.loads(given.read_text()),
                                                             json.loads(Path(result["bookmark"]).read_text()))
            except (ValueError, OSError, UserFixableError) as e:        # the video is made: say it, do not fail
                result["differences"] = [f"the Bookmark files could not be compared: {e}"]
    if result.get("voice"):
        result["voice"]["characters_sent"] = sent
        result["voice"]["clips"] = str(out) + ".voice"
    if record:
        Path(str(out) + ".video.json").write_text(json.dumps(result, indent=1) + "\n")
        if not keep_frames:
            shutil.rmtree(workdir, ignore_errors=True)
    return result
