"""`cartoagent video`: the step file, the pace and the timeline. No browser is started here; a recording against
CartoScope is tried by hand (it needs the site)."""
import pytest

from cartoagent import video as V
from cartoagent.errors import UserFixableError


def write(tmp_path, text):
    p = tmp_path / "steps.yaml"
    p.write_text(text)
    return p


GOOD = """
title: T
url: https://main.cartoscope.app/dataset?uri=x
window: 1280x720
pace: fast
steps:
  - chapter: Open
  - do: load_dataset
    caption: Click Load.
  - do: add_layer
    kind: factor
    name: t12-f48
  - do: highlight
    factors: 7
  - do: zoom_to
    center: [100, 200]
    width: 500
"""


def test_step_file_is_read_with_defaults(tmp_path):
    spec = V.load_steps(write(tmp_path, GOOD))
    assert spec["window"] == [1280, 720] and spec["pace"] == V.PACES["fast"]
    assert spec["steps"][3]["factors"] == ["7"]


@pytest.mark.parametrize("change, said", [
    (("do: load_dataset", "do: load"), "step 2: unknown action 'load'"),
    (("    kind: factor\n", ""), "step 3 (add_layer): missing kind"),
    (("kind: factor", "kind: genes"), "step 3: kind must be one of"),
    (("    width: 500\n", "    width: 0\n"), "step 5 (zoom_to)"),
    (("title: T\n", ""), "'title' is missing"),
    (("window: 1280x720", "window: 1281x720"), "even numbers"),
    (("pace: fast", "pace: hurry"), "pace 'hurry'"),
    (("    caption: Click Load.", "    captions: Click Load."), "step 2: unknown key(s) captions"),
])
def test_a_wrong_step_file_names_the_step(tmp_path, change, said):
    with pytest.raises(UserFixableError) as e:
        V.load_steps(write(tmp_path, GOOD.replace(*change)))
    assert said in str(e.value)


def test_caption_time_follows_its_length():
    assert V.reading_seconds("Short.") == V.MIN_CAPTION_S
    long = "x" * 200
    assert V.reading_seconds(long) == pytest.approx(10.0)
    assert V.reading_seconds(long, pace=0.75) == pytest.approx(7.5)


def test_waiting_is_cut_or_played_fast():
    # 10-16 s is cut (two overlapping cuts), 20-24 s plays in 1 s
    cuts = V.merge_cuts([(10, 14), (13, 16), (20, 24, 1.0), (5, 5)])
    assert cuts == [(10, 16, 0.0), (20, 24, 1.0)]
    assert V.out_time(9, cuts) == 9 and V.out_time(12, cuts) == 10 and V.out_time(18, cuts) == 12
    assert V.out_time(22, cuts) == pytest.approx(14.5) and V.out_time(30, cuts) == pytest.approx(21)
    for v in (0.0, 9.5, 11.0, 14.2, 14.9, 15.0, 20.0):
        assert V.out_time(V.rec_time(v, cuts, 0.0), cuts) == pytest.approx(v)
    assert V.rec_time(10.0, cuts, 0.0) == pytest.approx(16.0)          # a cut jumps to its end
    # frames once a second from 0 to 30 s: the video is 21 s long, shows no frame from inside the cut,
    # and runs through the fast part four frames a second
    times = [float(t) for t in range(31)]
    picks = V.pick_frames(times, cuts, 0.0, 30.0, fps=4)
    assert len(picks) == 84
    assert not any(10 < times[i] < 16 for i in picks)
    assert picks[0] == 0 and picks[-1] == 29
    assert [times[i] for i in picks[56:60]] == [20.0, 21.0, 22.0, 23.0]
    # an interval inside a cut is cut with it
    assert V.merge_cuts([(0, 10, 0.0), (2, 5, 0.5)]) == [(0, 10, 0.0)]


def test_caption_file_and_chapter_lines():
    srt = V.srt_text([(0.0, 2.5, "One."), (2.5, 2.52, "too short"), (3661.2, 3662.0, "Two.")])
    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,500\nOne.\n\n2\n01:01:01,200 --> 01:01:02,000\nTwo.")
    assert V.chapter_lines([(0.4, "Intro"), (75.9, "Zoom")]) == "0:00 Intro\n1:15 Zoom\n"


def test_voice_settings_and_what_is_spoken(tmp_path):
    assert V.parse_voice(None) is None and V.parse_voice(False) is None
    assert V.parse_voice(True) == V.VOICE_DEFAULT
    assert V.parse_voice("sage")["name"] == "sage" and V.parse_voice("sage")["model"] == V.VOICE_DEFAULT["model"]
    with pytest.raises(UserFixableError):
        V.parse_voice({"pitch": 2})
    spec = {"say": "Hello.", "steps": [{"do": "load_dataset", "caption": "Click Load."},
                                       {"do": "wait", "seconds": 1, "caption": "Hidden.", "show": False},
                                       {"caption": "MS4A1 fills it.", "say": "M S 4 A 1 fills it."},
                                       {"chapter": "Next"}]}
    assert V.spoken_texts(spec) == ["Hello.", "Click Load.", "M S 4 A 1 fills it."]


def test_no_key_for_the_voice_is_a_plain_message(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("CARTOAGENT_OPENAI_KEY_FILE", str(tmp_path / "none"))
    with pytest.raises(UserFixableError, match="--no-voice"):
        V.voice_key()


def _bookmark(rois=1):
    ring = [[100.0 + 50 * i, 200.0 + (30 if i % 2 else 0)] for i in range(8)] + [[450.0, 400.0], [100.0, 400.0]]
    return {"format": "cartoscope-bookmark", "version": 1, "kind": "single", "title": "CartoScope: a view",
            "viewState": {"lng": 0.0, "lat": 0.0, "zoom": 15.0},
            "dataset": {"uri": "s3://bucket/path/ds", "yaml": "catalog.yaml"},
            "assets": [
                {"assetType": "factor", "factorId": "t12-f24", "title": "t12-f24: x",
                 "toggledOptions": {"HEX": False, "RAW_PIXEL": True},
                 "factorToggleStates": [k in (4, 13) for k in range(24)]},
                {"assetType": "gene", "title": "MS4A1"},
            ] + [{"assetType": "roi", "title": "#12345Region A", "options": {
                "expectedLoadingOption": "all", "geometry": {"geometry": {
                    "type": "MultiPolygon", "coordinates": [[ring + [ring[0]]]]}}}}] * rois + [
                {"assetType": "bookmark_metadata", "options": {
                    "openRoiDrawer": True, "roiDrawer": {"activeTab": "stats", "stats": {"viewType": "factor"}}}}]}


def test_steps_that_rebuild_a_bookmark(tmp_path):
    text, notes = V.steps_from_bookmark(_bookmark(), "given.bookmark.json")
    f = tmp_path / "steps.yaml"
    f.write_text(text)
    spec = V.load_steps(f)
    assert spec["dataset"] == "s3://bucket/path/ds/catalog.yaml" and spec["rebuilds"] == "given.bookmark.json"
    does = [s.get("do") for s in spec["steps"] if s.get("do")]
    assert does == ["load_dataset", "add_layer", "set_mode", "factor_panel", "highlight", "add_gene", "zoom_to",
                    "draw_roi", "roi_stats", "zoom_to"]
    by = {s["do"]: s for s in spec["steps"] if s.get("do")}
    assert by["set_mode"]["mode"] == "RAW_PIXEL" and by["highlight"]["factors"] == ["4", "13"]
    assert by["draw_roi"]["name"] == "Region A" and len(by["draw_roi"]["points"]) == 10
    assert spec["steps"][-1]["zoom"] == 15.0 and notes == []


def test_bookmark_differences_are_sentences():
    a, b = _bookmark(), _bookmark()
    assert V.bookmark_differences(a, b) == []
    b["assets"][0]["toggledOptions"] = {"HEX": True, "RAW_PIXEL": False}
    b["assets"].pop(1)
    b["viewState"]["zoom"] = 14.0
    out = V.bookmark_differences(a, b)
    assert any("display mode of t12-f24" in s for s in out) and any("gene layer MS4A1 is missing" in s for s in out)
    assert any(s.startswith("the view differs") for s in out)
    with pytest.raises(UserFixableError):
        V.bookmark_state({"format": "other"})


@pytest.mark.parametrize("change, said", [
    (("    width: 500\n", "    width: wide\n"), "step 5 (zoom_to)"),
    (("    width: 500\n", "    width: 500\n    zoom: 12\n"), "step 5 (zoom_to)"),
    (("    width: 500\n", ""), "step 5 (zoom_to)"),
    (("center: [100, 200]", "center: [left, 200]"), "step 5 (zoom_to)"),
    (("do: load_dataset", "do: [load_dataset]"), "step 2: unknown action"),
    (("    caption: Click Load.", "    caption: 5"), "step 2: 'caption' must be text"),
    (("    caption: Click Load.", "    wait: soon"), "step 2: 'wait' is a number of seconds"),
    (("  - chapter: Open", "  - do: type\n    css: input"), "step 1 (type): missing value"),
    (("  - chapter: Open", "  - do: type\n    value: x"), "step 1 (type): missing css"),
    (("  - chapter: Open", "  - do: draw_roi\n    name: A\n    points: [[0, 0], [1, a], [2, 2]]"), "step 1 (draw_roi)"),
    (("title: T\n", "title: T\nrebuilds: 3\n"), "'rebuilds' must be text"),
])
def test_wrong_types_in_a_step_file_are_named_too(tmp_path, change, said):
    with pytest.raises(UserFixableError) as e:
        V.load_steps(write(tmp_path, GOOD.replace(*change)))
    assert said in str(e.value)


def test_a_spoken_sentence_needs_no_voice(tmp_path):
    spec = V.load_steps(write(tmp_path, GOOD.replace("  - chapter: Open", "  - say: Welcome.")))
    assert spec["voice"] is None and spec["steps"][0] == {"say": "Welcome."}


def test_the_key_of_the_speech_service_is_never_in_a_message(tmp_path, monkeypatch):
    secret = "sk-test-0123456789"
    monkeypatch.setenv("OPENAI_API_KEY", secret + "\nsecond line")
    with pytest.raises(UserFixableError) as e:
        V.voice_key()
    assert secret not in str(e.value)
    monkeypatch.setenv("OPENAI_API_KEY", " " + secret + "\n")
    assert V.voice_key() == secret

    import urllib.request

    def refuse(req, timeout=None):
        raise ValueError("Invalid header value b'Bearer " + secret + "'")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(V.ToolFailure) as e:
        V.speak("Hello.", dict(V.VOICE_DEFAULT), tmp_path / "a.wav", "ffmpeg", secret)
    assert secret not in str(e.value) and "<key>" in str(e.value)


def test_a_clip_that_failed_is_not_taken_for_a_finished_one(tmp_path, monkeypatch):
    import types
    import urllib.request
    import wave

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"sound"

    def half(cmd, **kw):                    # an encoder that writes part of the file and fails
        open(cmd[-1], "wb").write(b"RIFF")
        return types.SimpleNamespace(returncode=1, stderr="broken")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: Answer())
    monkeypatch.setattr(V.subprocess, "run", half)
    with pytest.raises(V.ToolFailure):
        V.speak("Hello.", dict(V.VOICE_DEFAULT), tmp_path / "a.wav", "ffmpeg", "k")
    assert list(tmp_path.iterdir()) == []

    # a clip of an earlier recording is used again; one that cannot be read is made again
    made = []

    def speak(text, voice, wav, ffmpeg, key):
        made.append(text)
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(V.VOICE_RATE)
            w.writeframes(b"\0\0" * V.VOICE_RATE)
    monkeypatch.setattr(V, "speak", speak)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    spec = {"voice": dict(V.VOICE_DEFAULT), "steps": [{"caption": "One."}, {"caption": "One."}]}
    clips, sent = V.prepare_voice(spec, tmp_path / "v", "ffmpeg")
    assert made == ["One."] and sent == 4 and clips["One."][1] == pytest.approx(1.0)
    assert V.prepare_voice(spec, tmp_path / "v", "ffmpeg")[1] == 0 and made == ["One."]
    open(clips["One."][0], "wb").close()
    clips, sent = V.prepare_voice(spec, tmp_path / "v", "ffmpeg")
    assert made == ["One.", "One."] and sent == 4 and clips["One."][1] == pytest.approx(1.0)


def test_clips_are_mixed_with_no_clip_and_with_one_past_the_end(tmp_path, monkeypatch):
    import types
    import wave
    np = pytest.importorskip("numpy")
    clip = tmp_path / "c.wav"
    with wave.open(str(clip), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(V.VOICE_RATE)
        w.writeframes((np.ones(3 * V.VOICE_RATE, dtype=np.int16) * 100).tobytes())
    lengths = []

    def mux(cmd, **kw):
        with wave.open(cmd[cmd.index("-i", 5) + 1]) as w:
            lengths.append(w.getnframes())
        open(cmd[-1], "wb").write(b"mp4")
        return types.SimpleNamespace(returncode=0, stderr="")
    monkeypatch.setattr(V.subprocess, "run", mux)
    mp4 = tmp_path / "v.mp4"
    for placed in ([], [(1.0, clip), (9.0, clip), (-1.0, clip)]):
        mp4.write_bytes(b"x")
        V.mix_voice("ffmpeg", mp4, placed, 2.0)
    assert lengths == [int(2.5 * V.VOICE_RATE)] * 2 and mp4.read_bytes() == b"mp4"


def test_odd_regions_in_a_bookmark(tmp_path):
    b = _bookmark()
    roi = next(a for a in b["assets"] if a["assetType"] == "roi")
    geom = roi["options"]["geometry"]["geometry"]
    # a Polygon is read as a MultiPolygon is
    one = {**b, "assets": [{**roi, "options": {**roi["options"], "geometry": {"geometry": {
        "type": "Polygon", "coordinates": geom["coordinates"][0]}}}}]}
    assert V.bookmark_state(one)["rois"][0]["rings"] == V.bookmark_state(b)["rois"][0]["rings"]
    # a ring of fewer than 3 points is no region; a file with no layers and no view still reads
    geom["coordinates"] = [[[[0, 0], [1, 1], [0, 0]]]]
    assert V.bookmark_state(b)["rois"] == []
    bare = V.bookmark_state({"format": "cartoscope-bookmark", "dataset": {"uri": "s3://b/d"}})
    assert bare["layers"] == [] and bare["view"] is None and bare["dataset"] == "s3://b/d/catalog.yaml"
    # a region with no area gives a sentence or nothing, never a division by zero
    flat, full = _bookmark(), _bookmark()
    next(a for a in flat["assets"] if a["assetType"] == "roi")["options"]["geometry"]["geometry"]["coordinates"] = [
        [[[0, 0], [10, 0], [20, 0], [0, 0]]]]
    assert V.bookmark_differences(flat, flat) == []
    assert any("no area in the given" in s for s in V.bookmark_differences(flat, full))
    assert any(s.startswith("the ROI Region A") for s in V.bookmark_differences(full, flat))


def test_an_outline_ends_and_keeps_three_points():
    import math
    circle = [[100 * math.cos(i / 200 * 2 * math.pi), 100 * math.sin(i / 200 * 2 * math.pi)] for i in range(200)]
    for most in (60, 3, 2, 0):
        pts = V._outline(circle + [circle[0]], most)
        assert 3 <= len(pts) <= max(3, most)
    line = [[float(i), 0.0] for i in range(100)]                 # no area at all
    assert len(V._outline(line + [line[0]], 10)) >= 3
    assert V._outline([[0, 0], [1, 0], [1, 1], [0, 0]], 60) == [[0, 0], [1, 0], [1, 1]]


def test_a_bookmark_that_cannot_be_compared_keeps_the_record(tmp_path, monkeypatch):
    steps = write(tmp_path, GOOD.replace("title: T\n", "title: T\nrebuilds: sub/given.bookmark.json\n"))
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "given.bookmark.json").write_text("not json")
    made = tmp_path / "out" / "v.bookmark.json"

    async def no_browser(spec, url, out, record, workdir, headed=False, keep_frames=False):
        made.write_text("{}")
        return {"bookmark": str(made)}
    monkeypatch.setattr(V, "_run", no_browser)
    monkeypatch.setattr(V, "find_ffmpeg", lambda: "ffmpeg")
    res = V.run(steps, "https://x", tmp_path / "out" / "v")
    assert res["rebuilds"] == str(tmp_path / "sub" / "given.bookmark.json")       # beside the Step file
    assert len(res["differences"]) == 1 and "could not be compared" in res["differences"][0]
    assert (tmp_path / "out" / "v.video.json").is_file()


def test_a_step_with_only_a_spoken_sentence_is_held_until_it_ends(tmp_path):
    import asyncio
    import time
    waited = []

    class Page:
        def on(self, *a):
            pass

        async def wait_for_timeout(self, ms):
            waited.append(ms)

        async def evaluate(self, *a):
            pass

    spec = {"window": [1280, 720], "pace": 1.0, "_clips": {"Hello.": ("hello.wav", 2.0)}}
    s = V.Session(Page(), None, spec, tmp_path)
    s.t_start = time.time()
    asyncio.run(s.run_step(1, {"say": "Hello."}))
    assert [w for _, w in s.spoken] == ["hello.wav"] and sum(waited) >= 2000
    waited.clear()
    asyncio.run(s.run_step(2, {"chapter": "Next"}))
    assert waited == []


NEW_ACTIONS = """
title: T
url: https://main.cartoscope.app/dataset?uri=x
steps:
  - do: hover
    text: Inspect
  - do: hover
    at: [100, 200]
  - do: click
    at: [100, 200]
  - do: drag
    css: '.handle'
    onto: {text: Factor, nth: 1}
  - do: drag
    role: slider
    name: Opacity
    by: [-80, 0]
  - do: slider
    layer: "24"
    value: 0.4
  - do: upload
    text: Upload
    file: rois/eye.geojson
  - do: scroll
    by: [0, 360]
  - do: press
    key: Escape
"""


def test_new_actions_are_read(tmp_path):
    spec = V.load_steps(write(tmp_path, NEW_ACTIONS))
    assert [st["do"] for st in spec["steps"]] == ["hover", "hover", "click", "drag", "drag", "slider", "upload",
                                                  "scroll", "press"]
    assert spec["_dir"] == str(tmp_path.resolve())


@pytest.mark.parametrize("change, said", [
    (("    text: Inspect\n", ""), "step 1 (hover): name the control"),
    (("    at: [100, 200]\n  - do: click", "    at: [100]\n  - do: click"), "step 2 (hover): at is a place"),
    (("    onto: {text: Factor, nth: 1}\n", ""), "step 4 (drag): give either 'onto'"),
    (("onto: {text: Factor, nth: 1}", "onto: {colour: red}"), "step 4 (drag): onto is a mapping"),
    (("    value: 0.4\n", "    value: half\n"), "step 6 (slider): value is a number"),
    (("    text: Upload\n", ""), "step 7 (upload): name the control that opens the file window"),
    (("    by: [0, 360]\n", ""), "step 8 (scroll): missing by"),
])
def test_new_actions_name_what_is_wrong(tmp_path, change, said):
    with pytest.raises(UserFixableError) as e:
        V.load_steps(write(tmp_path, NEW_ACTIONS.replace(*change)))
    assert said in str(e.value)


def test_pronunciation_respells_only_what_is_spoken(tmp_path):
    text = """
title: T
url: https://main.cartoscope.app/dataset?uri=x
voice: alloy
say: Programs from FICTURE2 and FICTURE.
pronounce: {FICTURE: fick-chur}
steps:
  - do: load_dataset
    caption: Add the FICTURE layer.
  - caption: FICTURES and NOFICTURE stay as they are.
  - caption: Spoken differently.
    say: The FICTURE model.
"""
    spec = V.load_steps(write(tmp_path, text))
    assert spec["say"] == "Programs from fick-chur2 and fick-chur."
    assert spec["steps"][0]["caption"] == "Add the FICTURE layer."
    assert spec["steps"][0]["say"] == "Add the fick-chur layer."
    assert "say" not in spec["steps"][1]
    assert spec["steps"][2]["say"] == "The fick-chur model."
    assert V.spoken_texts(spec)[1] == "Add the fick-chur layer."
    with pytest.raises(UserFixableError, match="'pronounce' maps a word"):
        V.load_steps(write(tmp_path, text.replace("{FICTURE: fick-chur}", "[FICTURE]")))
