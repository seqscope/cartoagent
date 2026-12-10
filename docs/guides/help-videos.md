# Help videos of CartoScope

A **Help video** is a short video that shows how to do one task in CartoScope: a title card, the real actions in
the page with a cursor and yellow callouts, a caption for each step, and an end card. It is recorded by the command
`cartoagent video record` from a **Step file**, a YAML file that lists what a user does, one action per step. The
same Step file records the same video again at any time, with one command and no agent.

This page lets you record a first video yourself. An agent follows the `cartoscope-video` skill
(`skills/cartoscope-video/SKILL.md`), which describes the same steps.

## What a Help video is and how it is made

A video is made in four steps:

1. **Explore, unrecorded.** Open the Dataset in CartoScope (`cartoagent cartoscope url -d <Catalog address>` prints
   its link), try each action once, and note the exact names CartoScope shows: a layer's name in the
   "Add ... Layer" window, a display mode, the number of a factor, the X and Y ranges of a place.
2. **Write the Step file.** One real action per step, and one caption per step that says what the viewer does
   and then sees.
3. **Record.** `cartoagent video record` replays the Step file and writes the MP4 and the files beside it.
4. **Look at it.** Take stills at the moments that matter and check that the map shows what each caption says.
   A change is an edit of the Step file and one more recording.

What the command does:

- It opens CartoScope in a hidden browser on your computer, at the size of the window you give.
- The browser is **not signed in**. It reads a public Dataset through the site, as any visitor does.
- It replays each step as a user would: it moves a cursor to the control, rings it with a callout, and clicks,
  drags or scrolls. Captions, callouts and the cursor are drawn into the page.
- It writes local files only. It **uploads nothing**, saves nothing on the site, and makes no Bookmark link. The
  one exception is a voice-over, which you ask for in the Step file: its spoken sentences are sent to a speech
  service (see [A voice-over](#a-voice-over-optional)).

What it does not do: it does not sign in, it does not post the video anywhere, and it does not check that a caption
is true. What a caption says is your responsibility.

These are the only cartoagent commands that open CartoScope themselves. For an agent that drives your own browser,
see [Letting the agent use CartoScope in your browser](cartoscope-browser.md).

## Setup, once

The commands need two optional packages, a browser driver (playwright) and a video encoder (imageio-ffmpeg), and
a browser for playwright to drive. `scripts/setup.sh` makes the checkout's environment with uv, so install them
with uv into that environment, then download the browser:

```bash
uv pip install --python <checkout>/.venv/bin/python -e '<checkout>[video]'
<checkout>/.venv/bin/playwright install chromium
```

`<checkout>` is the folder of your cartoagent copy (`cartoagent doctor` prints it). In an environment made with
plain pip, the first line is:

```bash
<checkout>/.venv/bin/pip install -e '<checkout>[video]'
```

`scripts/setup.sh --video` does both steps as part of the ordinary setup. The browser download is about 230 MB. If
it fails, the rest of the setup still finishes and says what to run by hand.

When either part is missing, `cartoagent video record` stops before the browser starts and says what to install.

**The encoder.** The recorder needs an `ffmpeg` that can write H.264 video. It looks, in this order, at the
environment variable `CARTOAGENT_FFMPEG`, at the `ffmpeg` that comes with the imageio-ffmpeg package, and at an
`ffmpeg` on your `PATH`, and takes the first one that runs and has the H.264 encoder (libx264). Set
`CARTOAGENT_FFMPEG` only when you want to use an `ffmpeg` of your own, for example in your shell profile:

```bash
export CARTOAGENT_FFMPEG=/path/to/ffmpeg
```

**Disk space.** While it records, the command keeps the browser's frames on disk, up to about 2.5 MB per second
of recording, until the MP4 is written. A 90-second recording needs up to about 250 MB of free disk for a moment.
The frames are deleted when the MP4 is written.

## A first video

Save this as `steps.yaml`. The Catalog address, the layer name and the factor number are made up: put in the ones
of your Dataset, as CartoScope shows them.

```yaml
title: "CartoScope: look at one factor"
subtitle: A public Dataset of CartoStore
dataset: s3://<bucket>/<path>/catalog.yaml
window: [1920, 1080]
pace: normal
end: "Next: genes and regions of interest"
steps:
  - chapter: Open the Dataset
  - do: load_dataset
    caption: A Dataset link opens a summary first. Click Load to open the map.
  - chapter: Factors
  - do: add_layer
    kind: factor
    name: t12-f24
    caption: Add the 24 factors of the model as a layer.
  - do: set_mode
    mode: RAW_PIXEL
    caption: In raw-pixel mode every dot is one molecule, coloured by its factor.
  - do: factor_panel
    caption: Open the Factor drawer to see the factors one by one.
  - do: highlight
    factors: [3]
    caption: Double-click a factor to highlight it.
  - do: reset_factors
    caption: Reset in the Factors list brings all factors back.
```

First check that every step still finds its control. This replays the steps in the hidden browser without
recording, and names the first step that fails:

```bash
cartoagent video check steps.yaml
```

Then record:

```bash
cartoagent video record steps.yaml -o results/first
```

`-o` is the start of the names of the files it writes (here `results/first`; the folder is made if needed). When
it is done, it prints the path of the MP4, its length in seconds and its size, how many seconds were recorded,
and how many of those seconds were taken out (waiting played fast, and setup steps cut). It writes:

| File | What it is |
|---|---|
| `results/first.mp4` | the video: H.264, 30 frames per second, at the size of the window |
| `results/first.srt` | the captions with their times, a caption file that video players and video sites read |
| `results/first.chapters.txt` | chapter lines, one per `chapter:`, for a video description; the first is `0:00 Introduction` |
| `results/first.bookmark.json` | the session at the end as a Bookmark file, only when the site lets a visitor download one (see [Bookmark files](#bookmark-files)) |
| `results/first.video.json` | a record of the run: the Step file and its sha256, the link, the window, the times, the Bookmark file or why there is none, the errors and failed requests the page printed, the voice and how many characters were sent (with `voice`), and the differences from the Bookmark file named under `rebuilds` |
| `results/first.voice/` | only with `voice`: the spoken sentences, one sound file each, used again by the next recording (see [A voice-over](#a-voice-over-optional)) |

While it records, the frames are kept in `results/first.work/` and deleted at the end.

## The Step file in full

A Step file is a YAML mapping with the keys below. A key that is not in these tables stops the command with exit
code 4 and names the key. `cartoagent video check` and `record` both read the whole file first and name the step
and the key that are wrong, before the browser starts.

### The top of the file

| Key | Default | Meaning |
|---|---|---|
| `title` | required | the text of the title card at the start |
| `subtitle` | none | a second, smaller line on the title card |
| `dataset` | | the Dataset: its full Catalog address (`s3://.../catalog.yaml`) or its Dataset id. Give `dataset` or `url`, not both |
| `url` | | instead of `dataset`: an `https://` CartoScope link to open |
| `sample` | none | the Sample to open, for a Multi-sample dataset (used with `dataset`) |
| `site` | `main` | `main` (main.cartoscope.app), `test` (test.cartoscope.app) or a host name; used with `dataset`, not with `url` |
| `window` | `[1920, 1080]` | the size of the browser window and of the video in pixels: `[W, H]` or `WxH`, even numbers, from 640x360 to 3840x2160. Captions and callouts grow and shrink with the width |
| `pace` | `normal` | `slow`, `normal`, `fast`, or a number from 0.3 to 3 (1 = normal, larger = slower; `slow` is 1.3 and `fast` 0.75) |
| `end` | none | one line for an end card, shown for 2 seconds (times the pace) |
| `bookmark` | `true` | `false`: do not download a Bookmark file at the end |
| `voice` | none | a voice-over: see [A voice-over](#a-voice-over-optional) |
| `say` | none | the sentence spoken over the title card (needs `voice`) |
| `rebuilds` | none | a Bookmark file, its path from the Step file's folder: after recording, the Bookmark file of the recording is compared with it (written by `video from-bookmark`, see [The video that rebuilds a Bookmark file](#the-video-that-rebuilds-a-bookmark-file)) |
| `steps` | required | the list of steps, at least one |

### Keys every step takes

| Key | Default | Meaning |
|---|---|---|
| `do` | none | the action (next table). A step with no `do` needs a `caption`, a `say` or a `chapter` |
| `caption` | none | shown from the start of the step until the next caption; the step stays at least the caption's reading time |
| `label` | each action has its own | the text of the yellow callout beside the control that is clicked |
| `show` | `true` | `false`: the step is done but cut from the video (a setup step); its caption is not shown |
| `wait` | `25` | the longest time, in seconds, to wait for the page after the action (not used by the `wait` action) |
| `chapter` | none | starts a part of the video and becomes a chapter line; may stand alone or on a step |
| `say` | the caption | what the voice-over speaks at this step instead of the caption (needs `voice` at the top) |

A step with only a `caption` shows it for its reading time. A step with only a `chapter` starts a part and shows
nothing.

### Actions

| `do:` | Keys | What happens in CartoScope |
|---|---|---|
| `load_dataset` | | clicks **Load** in the window a Dataset link opens, then waits up to 2 minutes for the map |
| `add_layer` | `kind` (required: `factor`, `background` or `gene`), `name` (required: part of the layer's name) | the button above the layer list, then **Factor Set Layer**, **Background Layer** or **Gene (Gene Group) Layer** in the menu, the plus sign of the layer whose name contains `name`, and **Done** |
| `set_mode` | `mode` (required: as the menu writes it, for example `RASTER` or `RAW_PIXEL`), `layer` | the display-mode menu of the layer's row |
| `set_layer` | `to` (required: part of the model's name), `layer` | the model menu of the layer's row: another model in the same row |
| `factor_panel` | `layer` | opens the Factor drawer of the layer (nothing happens when it is open) |
| `highlight` | `factors` (required: a number or a list), `label` (one text, or a list with one per factor) | double-clicks the chip of each factor in the Factor drawer. The drawer must be open, and the display mode must show single factors |
| `reset_factors` | | **Reset** in the Factors list |
| `gene_panel` | | opens the Gene drawer |
| `add_gene` | `gene` (required) | opens the Gene drawer, types the gene into its search box and clicks its plus sign: the gene becomes a layer |
| `roi_panel` | | opens the ROI drawer |
| `draw_roi` | `points` (required: at least 3 `[x, y]` pairs in µm), `name` (required), `data` (`all`, `level` or `none`; default `all`) | opens the ROI drawer, takes the polygon tool, clicks each point and double-clicks the last, types the name, picks the data option and clicks **Create**. Every point must be on the visible map: put a `zoom_to` before it |
| `roi_stats` | `view` (`gene` or `factor`; default `gene`) | **ROI Stats** in the ROI drawer, then **Factor view** when `view: factor` |
| `zoom_to` | `center` (required: `[x, y]` in µm), and `width` (in µm) or `zoom` | drags the place to the middle of the visible map and scrolls until the visible width is `width` (within 3 percent). Give `width` or `zoom`, not both. With `zoom` (the map zoom of a Bookmark file, reached within 0.5 percent) the centre is the middle of the map right of the layer list, as a Bookmark file stores it |
| `click` | one of `text`, `css`, or `role` with `name`; `nth` (default 0), `double` (default false), `exact` (default true) | clicks a control no action covers: the control with that text, that CSS selector, or that role and name. `nth` picks among several matches, counted from 0 |
| `type` | `css` (required: the text field), `value` (required), `nth` | clicks a text field and types the value into it |
| `wait` | `seconds` (required) | nothing happens; the picture stays for that many seconds |
| `save_bookmark` | `title` (default: the Step file's title), `description` (default "Saved at the end of a cartoagent video."), `show` | clicks **Save and share current work**, types the title and description and clicks **Download**. The cursor and callouts are drawn only with `show: true` |

`layer` (for `set_mode`, `set_layer` and `factor_panel`) is part of the text of a row in the layer list. Without it
the first row is used.

The values the `data` key of `draw_roi` stands for are the three choices CartoScope offers when an ROI is created:
`all` is "Load all data immediately (slow for large ROIs)", `level` is "Load data based on current level", and
`none` is "GeoJSON only (no data loading)".

`save_bookmark` as a step: the file the step downloads is `OUT.bookmark.json`, and no second one is downloaded at
the end. Use the step only to show the saving in the video; without it the file is written at the end anyway.

### A longer example

A video about an immune infiltrate in a kidney section: add the factors, check with a marker gene, zoom in, draw
the region and ask what is enriched in it. The address, the factor numbers, the place and the corner points are
made up; take yours from your own exploring and the cartoagent tables of your Runbook. The captions here describe
the actions only: a number or a gene a caption names must come from a command you ran.

```yaml
title: "CartoScope: find an immune infiltrate and ask what is in it"
subtitle: A human kidney section, a public Dataset of CartoStore
dataset: s3://<bucket>/<path>/catalog.yaml
window: [1920, 1080]
pace: normal
steps:
  - chapter: Open the Dataset
  - do: load_dataset
    caption: Open the Dataset and click Load.
  - chapter: Factors
  - do: add_layer
    kind: factor
    name: t12-f24
    caption: Add the 24 factors as a layer.
  - do: set_mode
    mode: RAW_PIXEL
    caption: Raw-pixel mode lets you look at single factors.
  - do: factor_panel
  - do: highlight
    factors: [4, 13]
    label: ["4: B cells", "13: T cells"]
    caption: Double-click the B-cell and T-cell factors. They gather in a few dense spots.
  - chapter: Marker genes
  - do: add_gene
    gene: MS4A1
    caption: Check with a marker gene. Search MS4A1, a B-cell gene, in the Gene drawer and add it.
  - do: zoom_to
    center: [1000, 4600]
    width: 1000
    caption: Scroll in to the largest spot.
  - chapter: Draw the region
  - do: draw_roi
    name: Immune infiltrate
    points: [[800, 4300], [1000, 4750], [1200, 4950], [1300, 4650], [1150, 4350]]
    caption: Open the ROI drawer, take the polygon tool and click around the spot. A double-click closes the shape.
  - chapter: What is enriched
  - do: roi_stats
    view: gene
    caption: ROI Stats lists the genes enriched in the region.
  - do: roi_stats
    view: factor
    caption: Factor view does the same for factors.
```

## How the video is paced

The video should move at the speed a person can follow, not at the speed of the network. The recorder does this:

- **Captions stay for their reading time.** A caption stays at least its length divided by 20 characters per
  second, and never less than 1.4 seconds, times the pace. A long caption therefore slows the video.
- **The waiting for the page plays fast.** After each action the recorder waits until no request is under way and
  nothing has changed on screen for 0.8 seconds, or until the step's `wait` runs out. In the video, the first
  quarter second of that waiting plays at normal speed and the rest is squeezed into half a second, so a layer
  fills in at once instead of in blocks. When that rest is shorter than 0.9 seconds, it is left as it was. The
  drags and scrolls of `zoom_to` stay at normal speed; only the loading after them plays fast.
- **A long ROI outline plays fast.** Each point of `draw_roi` is one click. An outline of more than 12 points is
  clicked faster, and when the clicks after the first 8 would take more than 11 seconds, the video squeezes them
  into 9 seconds. The first 8 clicks, the name and **Create** are not squeezed.
- **Setup steps are cut.** A step with `show: false` is done, but the time it took is cut from the video. Use it
  for things the viewer need not see, such as adding a layer the video does not talk about.
- **The title card** stays about 2 seconds, the end card 2 seconds, both times the pace. With a voice-over the
  title card stays until its `say` has been spoken. The Bookmark file downloaded at the end is cut from the
  video.

Two options change the video without editing the Step file:

- `--pace slow|normal|fast|N` replaces the Step file's `pace`: how fast the cursor moves and how long captions
  stay.
- `--window WxH` replaces the Step file's `window`, for example `--window 1280x720` for a smaller video.

Other options of both commands: `--site main|test|HOST` replaces the Step file's `site` (use the test site only
when the Dataset opens only there), and `--headed` shows the browser window while it replays. `record` also takes
`--no-bookmark` (no Bookmark file at the end), `--no-voice` (no voice-over, nothing sent) and `--keep-frames`
(keep the frames in `OUT.work/frames/`; they are large, so delete `OUT.work/` afterwards). `check` takes `-o` for
the name of the screenshot of a failed step. The [CLI](../cli.md) page lists every option.

## A voice-over (optional)

With `voice:` in the Step file the captions are spoken, and the speech is the sound of the MP4:

```yaml
voice:
  name: alloy                  # a voice of the speech service
  instructions: A calm, clear narrator of a short software tutorial.
say: In this video we find a region and ask what is enriched in it.     # spoken over the title card
steps:
  - do: add_gene
    gene: MS4A1
    caption: Search MS4A1 in the Gene drawer and add it.
    say: Search M S 4 A 1 in the Gene drawer, and add it.               # spoken instead of the caption
```

- `voice` is `true`, a voice name, or a mapping with `name` (default `alloy`), `model` (default
  `gpt-4o-mini-tts`), `instructions` (how to speak) and `speed`.
- Each shown step speaks its `say`, or else its caption. A step with `show: false` speaks nothing.
- When the voice reads a word badly, there are four ways to fix it:
  - write the word in `say:` as it should sound;
  - write a gene name or an abbreviation as letters with spaces (`M S 4 A 1`);
  - write a number as words (`factor thirteen`);
  - write a rule in `instructions:` of `voice:` (for example "read gene names letter by letter"). It holds for
    every sentence, but a change of `voice:` sends every sentence to the speech service again.
- A step stays until its sentence has ended, so the video gets longer than without the voice.
- **The spoken text is sent to OpenAI's speech service**, and nothing else is: no Dataset, no file, no name of
  yours. This is the one thing the command sends anywhere, and only when the Step file has `voice:`.
  `--no-voice` records without it.
- The key is read from `OPENAI_API_KEY`, or from the file `~/.config/cartoagent/openai_key` (another file:
  `CARTOAGENT_OPENAI_KEY_FILE`). It is never printed or written into a result. A key that may only use the audio
  service is enough.
- The spoken clips are kept in `OUT.voice/`. A sentence that did not change is not sent again when you record
  again with the same `-o`. After recording, the command prints the voice, the number of sentences and the number
  of characters sent.
- The speech service asks that listeners are told the voice is made by a computer: say so where you post the
  video.

## Places on the tissue

`zoom_to` and `draw_roi` take places in **micrometres (µm)**, the same numbers as in the tables of cartoagent (for
example `roi detect` and the `.rois.tsv` file of a region).

CartoScope shows the range of the visible map in a box at the lower left of the layer list, as `X: [from, to]`
and `Y: [from, to]`. The recorder reads that box to know where it is, so the box must be open while a `zoom_to` or
`draw_roi` step runs.

CartoScope draws Y upwards: larger Y is higher on the screen. A cartoagent map draws larger Y lower down. So the
picture in CartoScope is the top-to-bottom mirror of a cartoagent map of the same Dataset, while the numbers agree.
A structure at the top of a cartoagent map is near the bottom in CartoScope. Check a place in the browser before
you record.

To take a view from a screenshot of CartoScope that shows the box, with no drawer open at the right:

- `center` is the middle of each range: `[(X from + X to) / 2, (Y from + Y to) / 2]`.
- `width` is `X to - X from`.

`zoom_to` fits `center` and `width` to the part of the map that no drawer covers. The Gene, Factor and ROI drawers
open at the right and cover part of the map. With a drawer open, `width` is fitted into the narrower part that is
left, so the map is drawn smaller, and the X range in the box is wider than `width`.

For `draw_roi`, every point must lie on the visible map after the step before it; otherwise the step fails and
says to add a `zoom_to` that shows the whole region. Each point is one click in the video, so simplify the
outline of a detected region to about ten points.

## Looking at the result

Look at the video before you show it to anyone: check that the map shows what each caption says, that no callout
covers what it points at, and that the place is the one you meant. A still at a given second, here 42, is one
`ffmpeg` command:

```bash
ffmpeg -ss 42 -i results/first.mp4 -frames:v 1 results/first.at-42.jpg
```

When you have no `ffmpeg` of your own, use the one of the imageio-ffmpeg package; this prints its path:

```bash
<checkout>/.venv/bin/python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"
```

The caption file (`.srt`) holds each caption with the times it is on screen. A video player can show it under the
video, and video sites take it as the subtitles of a video. The chapter lines (`.chapters.txt`) look like this:

```text
0:00 Introduction
0:05 Open the Dataset
0:11 Factors
```

YouTube reads such lines in a video's description as chapters. The first line is always `0:00 Introduction`, the
title card.

Posting the video to YouTube or anywhere else is done by you, the person. The command never uploads anything, and
an agent never posts a video for you.

## Where a video lives in a Runbook

A Help video belongs in an Item folder of the Runbook, like a Display item, but it is not one: two recordings of a
live site never have the same pixels, so it is checked by replaying its steps (`cartoagent video check`), not by
comparing images. It is handled by `cartoagent video`, never by `cartoagent figures`, and it is not listed in
`figures.yaml`.

```text
items/<NN>-<name>/
  steps.yaml              the Step file
  rebuild.sh              the one record command
  results/<name>.mp4  .srt  .chapters.txt  .bookmark.json  .video.json
```

The record command for that folder is, for example:

```bash
cartoagent video record items/03-infiltrate-video/steps.yaml -o items/03-infiltrate-video/results/infiltrate
```

The Report links the MP4; it never embeds it. The exploring behind the captions (the commands that found the
factors, the genes and the region) belongs in the Runbook's notebooks like any other analysis.

## Bookmark files

At the end of a recording, the command downloads the session as a Bookmark file, `OUT.bookmark.json`, through
CartoScope's own **Save and share current work** > **Download**. This works only when the site lets a visitor who
is not signed in download one. Nothing is saved on the site.

main.cartoscope.app switches **Save and share current work** off for a visitor who is not signed in, so no Bookmark
file is written there (observed on 2026-12-06). The command then says so, writes the reason into `OUT.video.json`,
and still writes the video. test.cartoscope.app offers the download to a visitor; record there (`--site test`)
only when you want the Bookmark file and the Dataset opens there.

A Bookmark link (a saved Bookmark on the site) needs a signed-in account, so it is made by a person, never by the
command or by an agent. When a video needs a Bookmark link, you make it and give it to whoever writes the Step file.

### The video that rebuilds a Bookmark file

```bash
cartoagent video from-bookmark BOOKMARK.json -o steps.yaml
cartoagent video record steps.yaml -o results/rebuild
```

The first command reads a Bookmark file and writes the Step file that reaches the same session by hand from the
Dataset's plain link: each layer with its display mode and its highlighted factors, each ROI drawn with the polygon
tool, the ROI statistics when they were open, and the view. The captions are first drafts for you to rewrite. An
outline is drawn with at most 60 points (`--max-points`), since each point is one click in the video.

The Step file names the Bookmark file under `rebuilds:` and uses the test site (`--site` writes another). After
recording, the second command compares the Bookmark file of the recording with the given one. It prints
`compared with <the given file>:` and either `no difference` or the number of differences, then each difference
as a sentence: a layer that is missing or extra, another display mode, other highlighted factors, another
visibility, another order of the layers, an ROI that is missing or extra, how much of its area a hand-drawn ROI
shares with the given one and how far its outline is at most, a view more than 20 pixels or 0.08 zoom away, and
other ROI statistics. The same sentences go into `OUT.video.json`.

Some things are not rebuilt, and the first command lists them under `not rebuilt`: a hidden layer (the steps leave
it shown), a layer of another type, a rotated, tilted or flipped map, all but the largest part of an ROI with
several parts, and an outline cut down to fewer points. Colours are not rebuilt and not listed. A Bookmark file of
a Multi-sample dataset is refused.

### Several samples side by side

A Multi-sample dataset has no launch link. Start the Step file at the site's home page with `url:` instead of
`dataset:`, and open the samples with `click` and `type` steps:

```yaml
url: https://test.cartoscope.app/
steps:
  - do: click
    css: 'button[aria-label="Load an external dataset via its URL"]'
    caption: On the home page, click URL.
  - do: click
    text: Multiple Datasets
  - do: type
    css: 'input[placeholder*="multi-sample"]'
    value: s3://<bucket>/<path>/multi-catalog.yaml
  - do: click
    css: '[role="dialog"] button:text-is("Load")'
  - do: click
    css: '[role="dialog"] button:text-is("Launch")'
    wait: 90
```

After that, `add_layer` and `add_gene` add a layer to every sample at once. Many samples load slowly: give those
steps a long `wait`, and look at a still of every sample, because one may stay empty.

How to open, check and read a Bookmark file: the `cartoscope-bookmark` skill and
[Letting the agent use CartoScope in your browser](cartoscope-browser.md#bookmark-files).

## When a step fails

A step that does not find its control, or does not have its effect, stops the command with **exit code 4**. The
message names the step by its number (counted from 1) and what went wrong, and a screenshot of the page at that
moment is written beside the output:

- `record`: `OUT.failed-step-N.png`
- `check`: `<STEPS>.check.failed-step-N.png` (the Step file's name without `.yaml`, plus `.check`), or the prefix
  given with `-o`

Open the screenshot first. Messages you may see, and what to do:

| Message | What to do |
|---|---|
| `no layer with '<name>' in its name; the window lists: ...` | use a part of one of the names listed |
| `... has no choice '<mode>'; it offers: ...` | write the mode or model as the menu offers it |
| `the Factor drawer is closed: add a 'factor_panel' step before 'highlight'` | add that step |
| `a point of the ROI is outside the visible map` | add or widen a `zoom_to` before `draw_roi` |
| `could not read the map's X and Y range` | open the box at the lower left of the layer list |
| `did not find ...` | the control is not on screen, or CartoScope changed (below) |

A failed recording leaves its frames in `OUT.work/`: delete that folder.

**After CartoScope changed.** A control that moved or was renamed breaks a step. Run `cartoagent video check` on
each Step file to find which step. A named action (`add_layer`, `set_mode`, ...) is repaired once, in
`cartoagent/video.py`; a `click` step is repaired in its Step file. Then record again. `--headed` lets you watch the
browser while it replays.

**A step that does not work may be a bug of CartoScope.** Check it once more in a fresh session. When it repeats,
write a short local note with the `cartoscope-bug-report` skill (`skills/cartoscope-bug-report/SKILL.md`): the
site, the Dataset link, numbered steps, what was expected, what happened and a screenshot. You send it to the
CartoScope developers yourself.

Other exit codes: 4 also for a mistake in the Step file, a missing package or encoder, or a voice-over with no key
(the message says which), and 5 when the encoder fails, the browser delivered no frames, or the speech service
refused the request or could not be reached.

## Limits

- The recorder finds most controls by their place in the page (the second menu of a layer's row, the chip with a
  number), because few of CartoScope's controls have names. A change of the site can break a step;
  `cartoagent video check` finds it.
- `zoom_to` and `draw_roi` read the visible range from the box at the lower left of the layer list, which must be
  open.
- The drawing tools have no names: the recorder takes the last five buttons of the column at the left of the map.
- A recording keeps up to about 2.5 MB of frames per second until the MP4 is written: a 90-second video needs up
  to about 250 MB of free disk for a moment.
- Two recordings differ in their pixels. Compare videos by their Step files and their Bookmark files, never by
  images.

### Not covered yet

The wand, brush and eraser tools, the panel that compares two ROIs, colours and other layer settings, uploading a
Bookmark file as the start of a video. Until then, use a
`click` step for single controls, and say in the video's notes what could not be shown.
