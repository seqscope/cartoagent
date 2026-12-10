"""`cartoagent video`: help videos of CartoScope, replayed from a step file.

    cartoagent video record STEPS.yaml -o OUT [--window WxH] [--pace slow|normal|fast|N] [--no-bookmark]
                                              [--no-voice] [--keep-frames] [--site main|test|HOST] [--headed]
    cartoagent video check  STEPS.yaml [-o OUT] [--window WxH] [--site main|test|HOST] [--headed]
    cartoagent video from-bookmark BOOKMARK.json -o STEPS.yaml [--site main|test|HOST] [--max-points N]

`record` opens CartoScope in a hidden browser (not signed in), replays the steps of the file as a user would do
them, and writes
  <out>.mp4            the video (H.264, 30 frames per second): title card, captions, callouts, a cursor; the
                       waiting for the page plays fast; with 'voice' in the step file, the spoken captions as sound
  <out>.srt            the captions with their times
  <out>.chapters.txt   chapter lines for a video description
  <out>.bookmark.json  the session at the end as a Bookmark file (downloaded in the page; nothing is saved online)
  <out>.video.json     what was recorded: the step file and its sha256, the link, the window, the times, the
                       errors the page printed, and the differences from the Bookmark file under 'rebuilds'
  <out>.voice/         the spoken sentences, one WAV each, reused when the same sentence is recorded again
`check` replays the same steps without recording and names the first step that fails: run it after CartoScope
changed. `from-bookmark` reads a Bookmark file and writes the step file that rebuilds its session by hand, with no
browser. The step file is described in `cartoagent/video.py` and in the skill `cartoscope-video`.

These are the only cartoagent commands that open CartoScope themselves. They read a public Dataset through the
site as any visitor does, never sign in and upload nothing. The one thing sent anywhere: with 'voice' in the step
file, `record` sends the spoken sentences, and nothing else, to OpenAI's speech service.
"""

import logging
from pathlib import Path

from cartoagent import cartoscope as C, video as V
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

DESCRIPTION = (
    "Help videos of CartoScope. A step file (YAML) lists what a user does in CartoScope, one action per step, each "
    "with an optional caption: load the Dataset, add a layer or a gene, change a layer's mode or model, open the "
    "Factor, Gene or ROI drawer, highlight factors, zoom to a place given in um, draw an ROI, open the ROI "
    "statistics, or click a named control. `record` replays the steps in a hidden browser that is not signed in "
    "and writes an MP4 with a title card, captions, callouts and a cursor, a caption file, chapter lines, a Bookmark "
    "file of the session at the end and a record of the run. With 'voice' in the step file the captions are also "
    "spoken: only those sentences are sent to OpenAI's speech service (--no-voice sends nothing). `check` replays "
    "without recording and names the first step that fails. `from-bookmark` writes the step file that rebuilds a "
    "Bookmark file by hand, with no browser. Needs the optional packages: pip install 'cartoagent[video]', then "
    "playwright install chromium.")


def register(subparsers):
    p = subparsers.add_parser("video", help="record a help video of CartoScope from a step file, or check that its "
                                            "steps still replay", description=DESCRIPTION)
    sub = p.add_subparsers(dest="subcommand", metavar="<subcommand>")
    r = sub.add_parser("record", help="replay a step file in a hidden browser and write the MP4, captions, chapters "
                                      "and Bookmark file",
                       description="Replay STEPS in a hidden browser and write <out>.mp4, <out>.srt, "
                                   "<out>.chapters.txt, <out>.bookmark.json and <out>.video.json. The waiting for "
                                   "the page plays fast, and each caption stays as long as it takes to read.")
    _common(r)
    r.add_argument("--out", "-o", required=True, metavar="OUT",
                   help="output prefix, e.g. items/01-muscle-video/results/muscle")
    r.add_argument("--pace", default=None, metavar="slow|normal|fast|N",
                   help="how fast the cursor moves and how long captions stay (default: the step file's 'pace', else "
                        "normal; a number scales the times, 1 = normal, larger = slower)")
    r.add_argument("--no-bookmark", action="store_true",
                   help="do not download the session at the end as <out>.bookmark.json")
    r.add_argument("--no-voice", action="store_true",
                   help="record without the voice-over the step file asks for ('voice'): nothing is sent to the "
                        "speech service")
    r.add_argument("--keep-frames", action="store_true",
                   help="keep the browser's frames in <out>.work/frames/ (for looking at one moment)")
    r.set_defaults(func=cmd_record)
    c = sub.add_parser("check", help="replay a step file without recording; names the first step that fails",
                       description="Replay STEPS in a hidden browser without recording. Exit 0 when every step "
                                   "found its control; exit 4 names the step that failed and writes a screenshot "
                                   "to <out>.failed-step-N.png (default <STEPS>.check).")
    _common(c)
    c.add_argument("--out", "-o", default=None, metavar="OUT",
                   help="prefix for the screenshot of a failed step (default: STEPS without .yaml, plus .check)")
    c.set_defaults(func=cmd_check)
    f = sub.add_parser("from-bookmark", help="write the step file that rebuilds a Bookmark file by hand",
                       description="Read a CartoScope Bookmark file and write a step file whose steps reach the same "
                                   "session by hand from the Dataset's plain link: each layer added and set, each "
                                   "ROI drawn with the polygon tool, the view found. The captions are first drafts "
                                   "to edit. `record` of that step file then compares the Bookmark file of the "
                                   "recording with the given one and lists the differences. No browser, no network.")
    f.add_argument("bookmark", metavar="BOOKMARK.json", help="the Bookmark file")
    f.add_argument("--out", "-o", required=True, metavar="STEPS.yaml", help="the step file to write")
    f.add_argument("--site", default="test", metavar="main|test|HOST",
                   help="the site written into the step file (default test: the site that gives a visitor a Bookmark "
                        "file)")
    f.add_argument("--max-points", type=int, default=60, metavar="N",
                   help="the most points of an ROI outline (each is one click in the video; default 60)")
    f.set_defaults(func=cmd_from_bookmark)
    p.set_defaults(func=lambda args: p.print_help() or {"status": "usage", "exit_code": 2})


def _common(p):
    p.add_argument("steps", metavar="STEPS.yaml", help="the step file")
    p.add_argument("--window", default=None, metavar="WxH",
                   help="the size of the browser window in pixels (default: the step file's 'window', else "
                        "1920x1080); captions and callouts scale with the width")
    p.add_argument("--site", default=None, metavar="main|test|HOST",
                   help="the CartoScope site (default: the step file's 'site', else main.cartoscope.app; "
                        "test.cartoscope.app only when the user says so)")
    p.add_argument("--headed", action="store_true", help="show the browser window while it replays")


def _site(name):
    if name in (None, "", "main"):
        return None
    return "test.cartoscope.app" if name == "test" else name


def _prepare(args):
    spec = V.load_steps(args.steps)
    if args.window:
        spec["window"] = V.parse_window(args.window)
    if getattr(args, "pace", None):
        spec["pace"] = V.parse_pace(args.pace)
    if getattr(args, "no_voice", False) or not hasattr(args, "no_voice"):
        spec["voice"] = None
    if getattr(args, "no_bookmark", False):
        spec["bookmark"] = False
    host = _site(args.site or spec.get("site"))
    if spec.get("url"):
        url = spec["url"]
        if not str(url).startswith("https://"):
            raise UserFixableError(f"{args.steps}: 'url' must be an https:// CartoScope link")
    else:
        from cartoagent.dataset import open_dataset
        ds = open_dataset(spec["dataset"], sample=spec.get("sample"))
        url = C.launch_url(ds, host=host)
    return spec, url


def cmd_record(args):
    spec, url = _prepare(args)
    res = V.run(args.steps, url, args.out, record=True, headed=args.headed, keep_frames=args.keep_frames, spec=spec)
    echo(f"{res['video']}  {res['seconds']} s  {res['mp4_mb']} MB  "
         f"({res['recorded_seconds']} s recorded, {res['cut_seconds']} s of waiting shortened)")
    for k in ("captions", "chapters", "bookmark"):
        if res.get(k):
            echo(f"  {k:9s} {res[k]}")
    if res.get("voice"):
        v = res["voice"]
        echo(f"  voice     {v['name']} ({v['model']}), {v['sentences']} sentences; "
             f"{v['characters_sent']} characters sent to the speech service")
    if "differences" in res:
        echo(f"  compared with {res['rebuilds']}: " + ("no difference" if not res["differences"] else
                                                       f"{len(res['differences'])} difference(s)"))
        for d in res["differences"]:
            echo(f"    {d}")
    if res.get("bookmark_error"):
        echo(f"  no Bookmark file: {res['bookmark_error']}")
    if res.get("console_errors"):
        echo(f"  the page printed {len(res['console_errors'])} error(s): see {args.out}.video.json")
    return {"status": "ok", **res}


def cmd_from_bookmark(args):
    import json
    import os
    src, out = Path(args.bookmark), Path(args.out)
    if not src.is_file():
        raise UserFixableError(f"Bookmark file not found: {src}")
    try:
        b = json.loads(src.read_text())
    except ValueError as e:
        raise UserFixableError(f"{src}: not valid JSON: {e}")
    out.parent.mkdir(parents=True, exist_ok=True)
    text, notes = V.steps_from_bookmark(b, os.path.relpath(src.resolve(), out.parent.resolve()), site=args.site,
                                        most_points=max(3, args.max_points))
    out.write_text(text)
    spec = V.load_steps(out)
    echo(f"{out}  {len(spec['steps'])} steps; the captions are drafts to edit")
    for n in notes:
        echo(f"  not rebuilt: {n}")
    return {"status": "ok", "steps_file": str(out), "steps": len(spec["steps"]), "not_rebuilt": notes}


def cmd_check(args):
    spec, url = _prepare(args)
    spec["bookmark"] = False
    out = args.out or (str(Path(args.steps).with_suffix("")) + ".check")
    res = V.run(args.steps, url, out, record=False, headed=args.headed, spec=spec)
    echo(f"all {res['steps']} steps replayed on {url.split('/dataset')[0]}")
    return {"status": "ok", **res}
