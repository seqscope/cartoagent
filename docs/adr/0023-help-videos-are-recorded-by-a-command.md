# Help videos are recorded from a Step file by a command

Decided 2026-12-06. This adds a kind of item to the Runbook layout of
[0011](0011-notebooks-are-the-analysis.md) and [0021](0021-one-cache-directory-per-runbook.md). It also adds to
the browser rules of [0007](0007-driving-cartoscope-in-the-browser.md): until now the `cartoscope` commands only
wrote scripts for a browser tool, and none of them opened CartoScope.

A Help video is a short video that shows how to do one task in CartoScope.

## What is decided

- **A command records it.** `cartoagent video record` replays a Step file. The agent first explores CartoScope
  without recording, then writes the Step file. A live session is not recorded.
- **Every step that teaches is a real action** in CartoScope's interface. Setup steps are allowed. They are
  marked in the Step file (`show: false`), cut from the video, and named in the agent's handover.
- **The first commands that open CartoScope themselves.** `video record` and `video check` use a hidden browser
  that is not signed in. They read a public Dataset through the site and upload nothing. The browser driver and
  the encoder are an optional extra: `pip install 'cartoagent[video]'`.
- **Captions first, a voice-over on request.** The video has captions, a caption file and chapter lines. The user
  first chose no voice-over, then (the same day) asked for one made by OpenAI's speech service with a key of
  their own: it is off unless the Step file has `voice:`, and then the spoken sentences, and nothing else, are
  sent to that service.
- **The waiting for the page plays fast in the video; it is not shown at its real length.** A caption stays on
  screen for its reading time. The pace and the window size are set in the Step file, or by options of the
  command.
- **The agent writes Bookmark files only.** A Bookmark link is made by a person and given to the agent.
- **A Help video lives in an Item folder of a Runbook like a Display item, but it is not one.** It is handled by
  `cartoagent video`, not by `cartoagent figures`. It is checked by replaying its steps, not by comparing
  images. The Report links it and does not embed it.
- **A likely bug of CartoScope** is confirmed in a fresh session, written up as a local note, worked around, and
  never posted by the agent (skill `cartoscope-bug-report`).

## Considered Options

The reasons are the writer's summary, not the user's words.

- Recording a live session with the user or the agent in it: not chosen; a take with wrong clicks and waiting
  cannot be repaired, and a Step file can be fixed and recorded again.
- Treating the video as a Display item: rejected; two recordings never have the same pixels, so comparing
  images cannot tell a good recording from a broken one.

## Consequences

- Most CartoScope controls have no names. The recorder finds them by their place in the page, so a change of the
  site can break a step. `cartoagent video check` replays the steps and names the first one that fails.
- Two recordings never have the same pixels. A Help video is recorded again, not compared.
- A computer without the `video` extra can still read and edit a Step file, but cannot record or check it.
