---
name: cartoscope-bug-report
description: >
  Write up a likely bug of CartoScope met while working in the browser: confirm that it repeats in a fresh session,
  then write a short local note with the site, the Dataset link, numbered steps, what was expected, what happened,
  the page's errors and a screenshot; on request a short video that reproduces it. Use for "CartoScope bug", "this
  control does nothing", "the map is wrong", "report this to the CartoScope developers", "reproduce the bug".
---

# CartoScope bug reports

Use this whenever something in CartoScope does not do what its interface says, in any skill that drives the
browser (`cartoscope-roi-geojson`, `cartoscope-bookmark`, `cartoscope-burst-draw`, `cartoscope-video`). The result
is a local note the user can send to the CartoScope developers. You never post it anywhere.

## 1. Is it a bug of CartoScope?

Rule these out first, and say in the note that you did:

- **Your own step.** The control was not on screen, a window was still opening, the layer was still loading, or
  the click landed on a tooltip. Wait for the page and try once more.
- **The Dataset.** A layer the Catalog does not have, a gene that is not on the panel, a file that is missing in
  the bucket (a failed request for the Dataset's own files is a problem of the Dataset, not of CartoScope: report
  it as that).
- **A limit CartoScope states itself.** A greyed control with a tooltip that says why (a mode that does not show
  single factors, a control that needs a sign-in) is not a bug. Quote the tooltip.
- **Your browser tool.** Something that fails only in a hidden browser may not fail for a person. Say which
  browser you used.

## 2. Does it repeat?

Open the Dataset's plain link in a fresh session (a new page, not signed in, nothing uploaded) and do the fewest
steps that show the problem. Do it twice.

- Repeats both times: a confirmed bug. Write the note.
- Repeats sometimes: write the note and say how often (for example "2 of 5 tries").
- Does not repeat: do not write a bug note. Mention it in your handover as something seen once.

## 3. The note

One file per bug, in the Runbook: `bugs/<date>-<a few words>.md`, with its screenshot beside it. Plain words, no
guess at the cause unless the page's own error states one.

```markdown
# <what is wrong, in one line>

- Site: <https://main.cartoscope.app or the test site>, seen on <date>
- Browser: <which browser and whether hidden or the user's own>, not signed in
- Dataset: <the launch link of the Dataset>
- Repeats: <always | n of m tries>

## Steps
1. Open the link and click Load.
2. ...

## Expected
<what the interface says should happen>

## What happens
<what you saw; quote any message of the page>

## Errors the page printed
<console errors and failed requests during the steps, or "none">

## Files
- <screenshot.png>
- <a Bookmark file of the state just before the last step, when the site lets a visitor save one>

## Ruled out
<which of the four checks of section 1 you made>
```

Keep the steps to the fewest that show it. Leave out the user's own data: a private Dataset or ROI is described,
not attached, unless the user says to attach it.

## 4. Go on with the task

Find another way to do what the task needs and say in your handover which way you took. List every bug note at
the end of your report, with its path and one line.

## 5. A video that reproduces it, on request

Only when the user asks. Write a Step file with the steps of the note (skill `cartoscope-video`), with a caption
for each step and a last caption that states what should have happened. `cartoagent video record` stops at a step
that fails; when the bug is a control that cannot be clicked, end the Step file one step before it and let the
last caption name it. Keep the Step file and the video beside the note.

## Rules

- Local files only. Never open an issue, send a message or post the note yourself; give the user the path.
- Never sign in to reproduce a bug. When it needs a signed-in session, write the steps and ask the user to try
  them in their own browser.
- A Bookmark link in a note comes from the user; you write Bookmark files only.
