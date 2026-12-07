---
name: cartoscope-video
description: >
  Make a Help video of CartoScope: explore a Dataset, write a Step file (one real action and one caption per
  step), and record an MP4 with title card, captions, callouts and cursor, plus caption file, chapter lines and
  a Bookmark file; also the video that rebuilds a given Bookmark. Use for "make a tutorial video", "record
  CartoScope", "help video", "video for YouTube", "video from this bookmark", "re-record the video".
---

# Help videos of CartoScope

A Help video shows how to do one task in CartoScope. It is recorded from a **Step file** by a command, not by you
driving the browser while a recorder runs:

1. **Explore, unrecorded.** Find what the video will show.
2. **Write the Step file.** One real action per step, one caption per step.
3. **Record.** `cartoagent video record` replays the Step file in a hidden browser and writes the MP4.
4. **Look at it, hand it over** with the Step file and the list of what the user must confirm.

A person can record the same video again with the one command of step 3, with no agent. The commands and every
key of a Step file are in `reference/cartoagent.md`.

## Rules

- **Nothing is uploaded.** The video, the caption file and the Bookmark file are local files. Never post a video
  to YouTube or any other service, and never make a Bookmark link: the user does both. When a Bookmark link is
  needed in a video, the user gives it to you. One exception, only on the user's word: a voice-over sends the
  spoken sentences to a speech service (the commands page says how).
- **Not signed in.** The recorder opens CartoScope as a visitor. It never signs in and saves nothing on the site.
- **The main site** unless the user names the test site, or the Dataset opens only there. Say which site a video
  was recorded on.
- **Every step that teaches is a real action** in CartoScope's interface: a click, a choice in a menu, a drag, a
  scroll, a double-click. A setup step (`show: false`) is allowed, is cut from the video, and is named in your
  handover.
- **What a caption states must be true and checked.** A number, a gene or a name in a caption comes from a
  cartoagent command you ran in the Runbook, not from memory. A name you chose yourself for a factor, a cluster or
  a region is a DRAFT: list every one in the handover, with the factor and the genes behind it, and do not write
  "draft" into the picture. Names the Dataset publishes, and names the user gave, are not drafts.
- **A step that does not work may be a bug of CartoScope.** Check it in a fresh session, write the note of skill
  `cartoscope-bug-report`, find another way to show the task, and go on.

## 1. Explore

Work in a Runbook (skill `runbooks`): the exploring behind the captions is then on record. Use the ordinary
commands for the content (skills `find-datasets`, `characterize-programs`, `define-regions`, `spatial-maps`), and a
browser tool for the interface: open the Dataset's link (`cartoagent cartoscope url`), try each action once, and
note the exact names CartoScope shows (a layer's name in the "Add ... Layer" window, a display mode, a factor's
number). CartoScope numbers factors as the model does.

Decide before writing:

- **One task per video**, about 30 to 90 seconds. A second task is a second video.
- **The order a new user would follow**, with the fewest steps that reach the result.
- **Where on the tissue.** Places are given in micrometres, the same numbers as in cartoagent's tables and in
  the box at the lower left of CartoScope's layer list. CartoScope draws Y upwards, so its picture is the
  top-to-bottom mirror of a cartoagent map; check a place in the browser before you record. When the user
  shows a view (a screenshot with that box), take the X and Y ranges from it.

## 2. Write the Step file

Keep it in the video's Item folder (below). The top names the title, the Dataset by its full Catalog address, the
window and the pace; then the steps. `chapter:` lines split the video into parts, which become the chapter lines.

Captions:

- One or two short sentences, in the present tense, saying what the viewer does and what they then see.
- Name a control as CartoScope writes it.
- No caption says more than the picture shows at that moment.
- The length of a caption sets how long its step stays on screen, so a long caption slows the video.

Run `cartoagent video check STEPS.yaml` first: it replays the steps without recording, in about a quarter of the
time, and names the first step that fails.

## 3. Record

`cartoagent video record STEPS.yaml -o <item folder>/results/<name>` writes the MP4, the caption file (`.srt`), the
chapter lines, the Bookmark file of the session at the end when the site offers one to a visitor, and a record of
the run (`.video.json`). The waiting for the page plays fast, so a layer fills in at once. `--pace` and
`--window` change the speed and the size without editing the Step file.

## 4. Look, then hand over

Open the video's frames and look at them before you report: take a still at the end of every caption (the commands
page says how) and check that the map shows what the caption says, that no callout covers what it points at, and
that the place is the one meant. If you cannot view images, say so and ask the user to play the video.

Hand over, in this order: the path of the MP4 and its length; what it shows, one line per chapter; the draft names
and every other statement the user must confirm; the setup steps that were cut; any bug notes; what was not done.
Changing a caption or a step is an edit of the Step file and one more recording.

## When the user edits the wording or the voice

The user may change a caption or a spoken sentence themselves, or ask you to. Both are lines of the Step file:

- what is shown: `caption:` of the step;
- what is spoken, when it should differ from the caption: `say:` of the step (a word the voice reads badly is
  written as it should sound, a gene name letter by letter);
- the voice and how it speaks: `voice:` at the top.

Change only the lines asked for, record again with the same `-o` (sentences that did not change are not sent to
the speech service again; a change of `voice:` sends them all again), and say which sentences changed. Do not reword other captions on the way.

## Where a video lives

In an Item folder of the Runbook, like a Display item, but handled by `cartoagent video`, never by `cartoagent
figures`:

```
items/<NN>-<name>/
  steps.yaml              the Step file
  rebuild.sh              the one record command
  results/<name>.mp4  .srt  .chapters.txt  .bookmark.json  .video.json
```

The Report links the MP4; it never embeds it.

## The video that rebuilds a Bookmark

Given a Bookmark file, the video shows how to reach the same session by hand from the Dataset's plain link: each
layer added and set, each ROI drawn, the view found. `cartoagent video
from-bookmark BOOKMARK.json -o STEPS.yaml` writes the Step file; rewrite its draft captions, then record on the
test site (only that site gives a visitor a Bookmark file; never sign in). The record command compares the
Bookmark file of the recording with the given one and prints the differences: list every one in the handover.
An ROI drawn by hand differs from the given one by a few micrometres, and that is expected.

## When CartoScope changed

A control that moved or was renamed breaks a step. `cartoagent video check` on the Step files of a Runbook shows
which. A named action (`add_layer`, `set_mode`, ...) is repaired once, in `cartoagent/video.py`; a `click` step is
repaired in its Step file. Then record again.
