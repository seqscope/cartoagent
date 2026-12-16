# Help videos: commands and the Step file

## Setup, once

```
uv pip install --python <checkout>/.venv/bin/python -e '<checkout>[video]'
<checkout>/.venv/bin/playwright install chromium
```

The first installs the browser driver and a video encoder into the checkout's environment, the way
`scripts/setup.sh` installs the rest (an environment made with plain pip: `<checkout>/.venv/bin/pip install -e
'<checkout>[video]'`); the second downloads the browser. `cartoagent video
record` says so when either is missing. An encoder of your own is used when `CARTOAGENT_FFMPEG` names an `ffmpeg`
with H.264.

## Commands

| To do | Command |
|---|---|
| the Dataset's link, for exploring in a browser tool | `cartoagent cartoscope url -d <Catalog address>` |
| replay without recording; names the first step that fails | `cartoagent video check STEPS.yaml` |
| record | `cartoagent video record STEPS.yaml -o OUT` |
| the Step file that rebuilds a Bookmark file | `cartoagent video from-bookmark BOOKMARK.json -o STEPS.yaml` |
| another size or speed, Step file unchanged | `--window 1280x720`, `--pace slow\|normal\|fast\|N` |
| the test site | `--site test` (when the user says so, or for a Bookmark file: only the test site gives a visitor one) |
| watch the browser while it replays | `--headed` |
| keep the browser's frames, to look at one moment | `--keep-frames` (they are large: delete `OUT.work/` after) |
| record without the voice-over the Step file asks for (nothing is sent) | `--no-voice` |
| record without the Bookmark file at the end | `--no-bookmark` |
| the most points of an ROI outline that `from-bookmark` writes | `--max-points N` (default 60) |

`record` writes `OUT.mp4` (H.264, 30 frames per second), `OUT.srt`, `OUT.chapters.txt`, `OUT.bookmark.json` and
`OUT.video.json`, and with a voice-over the folder `OUT.voice/`. A step that fails ends the command with exit
code 4, names the step, and leaves a screenshot `OUT.failed-step-N.png`: open it.

The Bookmark file is downloaded through CartoScope's own "Save and share current work". A site that switches that
control off for a visitor gives none: the command says so and the video is still written.

A still at a given second, to look at the result:

```
<ffmpeg> -ss 42 -i OUT.mp4 -frames:v 1 OUT.at-42.jpg
```

## The Step file

```yaml
title: "CartoScope: <the task>"          # the title card
subtitle: <the Dataset in a few words>
dataset: s3://<bucket>/<path>/catalog.yaml   # the full Catalog address; or  url: https://...
site: main                               # main (default) | test | a host name
window: [1920, 1080]                     # pixels, even numbers, 640x360 to 3840x2160
pace: normal                             # slow | normal | fast | a number (1 = normal, larger = slower)
end: "<one line for the end card>"       # optional
bookmark: true                           # false: no Bookmark file at the end
voice: alloy                             # optional, only on the user's word (below)
say: "<a sentence over the title card>"  # optional, needs voice
pronounce: {FICTURE: fick-chur}          # optional: how the voice says a word; captions keep the spelling
rebuilds: <BOOKMARK.json>                # written by from-bookmark: the Bookmark file to compare with
steps:
  - chapter: <title of a part>
  - do: <action>
    caption: <what the viewer does and sees>
```

Every step takes these keys:

| Key | Meaning |
|---|---|
| `do` | the action (next table); a step with no `do` needs a `caption`, a `say` or a `chapter` |
| `caption` | shown from the start of the step until the next caption; stays at least its reading time |
| `label` | the text of the yellow callout (each action has a default) |
| `show: false` | do the step but cut it from the video (a setup step) |
| `wait` | the longest time in seconds to wait for the page after the action (default 25); the waiting plays fast in the video |
| `chapter` | starts a part of the video; may stand alone or on a step |
| `say` | what the voice-over speaks at this step instead of the caption (needs `voice`) |

Actions:

| `do:` | Keys | What happens in CartoScope |
|---|---|---|
| `load_dataset` | | clicks **Load** in the window a Dataset link opens |
| `add_layer` | `kind` (factor, background, gene), `name` (part of the layer's name) | **Load** above the layer list, the kind, the plus sign of the layer, **Done** |
| `set_mode` | `mode` (as the menu writes it, e.g. RASTER), `layer` (optional: part of the row's text) | the display-mode menu of the layer's row |
| `set_layer` | `to` (part of the model's name), `layer` | the model menu of the layer's row |
| `factor_panel` | `layer` | opens the Factor drawer of the layer |
| `highlight` | `factors` (a list), `label` (a text, or one per factor) | double-clicks each factor's chip in the Factor drawer; the mode must show single factors (the chip's tooltip says which modes do) |
| `reset_factors` | | **Reset** in the Factors list |
| `gene_panel` | | opens the Gene drawer |
| `add_gene` | `gene` | opens the Gene drawer, searches the gene and clicks its plus sign: the gene becomes a layer |
| `roi_panel` | | opens the ROI drawer |
| `draw_roi` | `points` (at least 3 [x, y] pairs in um), `name`, `data` (all, level, none; default all) | the polygon tool, one click per point and a double-click on the last, then the name, the data option and **Create**. Every point must be on the visible map: put a `zoom_to` before it |
| `roi_stats` | `view` (gene, factor; default gene) | **ROI Stats** in the ROI drawer, then **Factor view** when asked: what is enriched in the ROI against the rest of the tissue |
| `zoom_to` | `center` [x, y] in um, and either `width` in um or `zoom`, not both | drags the place to the middle of the visible map and scrolls until the visible width is `width`. With `zoom` (the map zoom of a Bookmark file) the centre is the middle of the map right of the layer list, as a Bookmark stores it |
| `click` | one of `text`, `css`, or `role` with `name`; `nth`, `double`, `exact`; or `at` [x, y] in um | clicks a control no action covers, or a place on the map (a cell in Inspect's click mode) |
| `type` | `css` (the field), `value`; `nth`; `at_once: true` | clicks a text field and types into it; with `at_once` the whole value goes in as one change, then Enter (a colour's HEX field applies every partial value, so typed key by key it may end black) |
| `hover` | a control (as `click`) or `at` [x, y] in um; `seconds` (default 1.2) | rests the pointer there, so a tooltip, a preview or Inspect's hover readout shows |
| `drag` | a control (as `click`) or `at`; then `onto` (a mapping naming a control as `click` does) or `by` [dx, dy] in pixels of a 1920-wide window | presses, moves and lets go: a layer's handle onto another row, the edge of a panel |
| `slider` | `value` (in the slider's own units), `layer` (part of a layer row's text) or `css`, `nth` | drags the handle of a slider (role slider or a range input) to the value, then the arrow keys for the last steps |
| `upload` | `file` (a path relative to the Step file), and the control that opens the file window (as `click`) | clicks the control and gives the file window that file (an ROI file of the Runbook) |
| `scroll` | `by` [dx, dy] in pixels (positive dy scrolls down); a control (as `click`), else the middle of the map | turns the mouse wheel over a list, a panel or the map |
| `press` | `key` (Enter, Escape, ...) | presses a key |
| `wait` | `seconds` | nothing; the picture stays |
| `save_bookmark` | `title`, `description`, `show` | downloads the session as a Bookmark file; shown only with `show: true` |

A step with only a `caption` shows it for its reading time: its length at 20 characters per second, at least
1.4 seconds, times the pace. A long ROI outline (`draw_roi` with more than 8 points whose later clicks would take
more than 11 seconds) plays fast after its first 8 clicks, in 9 seconds.

`save_bookmark` as a step: the file the step downloads is `OUT.bookmark.json`, and no second one is downloaded at
the end.

## A voice-over

Only when the user asks for one. `voice:` at the top of the Step file (`true`, a voice name, or a mapping with
`name`, `model`, `instructions`, `speed`) makes the recorder speak each shown step's `say`, or else its caption, and
`say:` at the top is spoken over the title card. A step stays until its sentence has ended. Use `say` to spell what
a voice reads badly: respell the word in `say:`, write letters with spaces (`M S 4 A 1`) and numbers as words, or
put a rule in `instructions:` of `voice:`, which holds for every sentence but sends every sentence again.
`pronounce:` at the top maps a word to its spoken form for the whole file (`FICTURE: fick-chur`): every spoken
sentence, the title card's included, gets the respelling, whole words only (FICTURE2 becomes fick-chur2), while
the caption on screen keeps the word as written. Only sentences that contain such a word are sent again.

The spoken text, and nothing else, is sent to OpenAI's speech service: tell the user so before the first
recording with a voice. The key comes from `OPENAI_API_KEY` or the file `~/.config/cartoagent/openai_key`; never
ask for the key, read it aloud or print it. `--no-voice` records without sending anything. The clips are kept in
`OUT.voice/` and reused for sentences that did not change; any change of `voice:` makes all of them new.

## A Bookmark file, and the test site

`video from-bookmark` writes the Step file that rebuilds a Bookmark file by hand: each layer with its mode and its
highlighted factors, each ROI drawn with the polygon tool (an outline of at most `--max-points` points), the ROI
statistics when they were open, and the view. Its captions are first drafts: rewrite them. The Step file names
the Bookmark file under `rebuilds:`, and `record` then compares the Bookmark file of the recording with it and
prints `compared with <file>:`, then `no difference` or each difference as a sentence (also in `OUT.video.json`).
An ROI drawn by hand always differs a little; the sentence says by how much. `from-bookmark` lists under `not
rebuilt` a hidden layer, a layer of another type, a rotated or flipped map, the smaller parts of an ROI and an
outline cut down to fewer points; colours are not rebuilt, and a Bookmark file of a Multi-sample dataset is
refused.

The test site words some controls differently (the data options of a new ROI, the gene search, an unnamed
Bookmark button); the named actions know both wordings. A statistics table also has other columns there, so a
caption that quotes a number must be checked on the site the video is recorded on.

## Several samples side by side

A Multi-sample dataset has no launch link: it is opened from the home page. Give `url:` (the site's home page)
instead of `dataset:`, and begin with `click` and `type` steps: **URL**, **Multiple Datasets**, the address of the
multi-sample Catalog, **Load**, **Launch**. After that `add_layer` and `add_gene` work as for one Sample and add
the layer to every sample. Seven samples load slowly: give those steps a long `wait` (90 to 150), and look at a
still of every sample before handing over, because one sample may stay empty.

## What is not covered yet

The wand, brush and eraser tools as named actions, the panel that compares two ROIs, colours and other layer
settings as named actions, uploading a Bookmark file as the start of a video. Until then: `click`, `type`,
`hover`, `drag`, `slider`, `scroll` and `press` steps for single controls, and tell the user what could not be
shown.

Captions sit at the bottom centre of the window, at most 60% of its width.

Callouts: every click, hover, drag, slider, scroll and zoom shows a yellow ring with its `label` (a default when
none is given); the label is put on the side of the ring where it hides no text of the page. The ring goes the
moment a click lands; on a `hover` it stays while the pointer rests and only the label goes, so the tooltip shows;
a `press` shows a key badge above the caption. The pointer is hidden on the title and end cards, and the end card
stays to the last frame. `draw_roi` replaces CartoScope's default '#NNNNN' name with `name`; a blank name keeps
the default.

## Places and corner points

`zoom_to` and `draw_roi` take micrometres, the same numbers as the tables of cartoagent (`roi detect`, the
`.rois.tsv` of a region). CartoScope draws Y upwards, so its map is the top-to-bottom mirror of a cartoagent map of
the same Dataset; the numbers agree. For the corner points of a detected region, simplify its outline to about ten
points: every point is one click in the video.

## Limits

- The recorder finds most controls by their place in the page (the second menu of a layer's row, the chip with a
  number), because few of CartoScope's controls have names. A change of the site can break a step; `video check`
  finds it.
- `zoom_to` and `draw_roi` read the visible range from the box at the lower left of the layer list, which must
  be open.
- The drawing tools have no names: the recorder takes the last five buttons of the column at the left of the map.
- A recording keeps up to about 2.5 MB of frames per second until the MP4 is written: a 90-second video needs
  up to about 250 MB of free disk for a moment.
- Two recordings differ in their pixels. Compare videos by their steps and their Bookmark files, never by images.
