# Driving the browser: harness limits and tricks

These are properties of the tools that drive the browser, not of CartoScope. Other pages refer here instead of
repeating them.

## Playwright MCP

The tool names below are the server's own (`browser_evaluate`, `browser_run_code_unsafe`, `browser_file_upload`).
Your agent may show them with a prefix that names the server; they are the same tools.

- **Run one file, not long inline code.** `browser_evaluate` fails on function bodies over about 3 KB ("Passed
  function is not well-serializable!"), which is only a handful of ROIs of inline JSON. Never put data literals in
  evaluated code. Put data in a file and load it (`stage_rois.js` sets `window._roiUploadData`; load it with
  `addScriptTag({ path })`), or run a rendered script with `browser_run_code_unsafe({ filename })`.
- **Files must lie under the runner's allowed roots**, usually `.playwright-mcp/` in the folder where the runner
  was started (the folder you were started in). `cartoscope stage --playwright <name>` and `-o .playwright-mcp/<name>/...`
  put files there. The rendered scripts name files relative to that folder.
- **Downloads** a page triggers are saved by the runner in its output folder; `download.saveAs(path)` in a script
  picks the name.
- **File choosers are intercepted.** A `waitForEvent('filechooser')` inside `run_code` never resolves: the call
  returns with "Modal state: File chooser" as soon as the chooser opens. Feed it with
  `browser_file_upload({ paths: [...] })`, then call the script again. A script that needs this keeps its place on
  the page (`alias_upload.js` uses `window.__aliasUpload`). An `<input type=file>` that is already in the page
  takes `locator.setInputFiles([...])` directly, with no chooser (the ROI Upload).
- **Popovers close when a `run_code` call ends** (Edit Layer, bulk appearance, the Load menu). Keep every
  popover-driven sequence inside one call.
- **Script tags and `window` state do not survive a navigation or reload.** Load the modules again and set
  `window._cartoCatalog` again after each one.
- **One page, one agent.** Several agents on one page corrupt each other's state (one switches an ROI while another
  reads). Run browser work in one agent at a time, never in the background.

## Large results

A tool result over about 400,000 characters is written to a temporary file instead of returned inline.
`downloadRoisGeojson({ catalogId, padTo: 410000 })` forces that on purpose, so a large ROI set never passes
through the conversation. Read the file with cartoagent, which accepts it plain or double-encoded and drops the
`_pad` field:

```bash
cartoagent roi show -d <ds> -s <sample> -r <tool-result-file> -o <out>
cartoagent roi make --from <tool-result-file> --from-name '<title>' --name <name> -o <prefix>
```

`saveAs` (a browser download) avoids the spill altogether and is preferred. If a large result comes back inline,
save it to a file with your file-editing tool at once; never paste it into a shell command.

## Reading the page

- **Never click by coordinates.** MUI overlays intercept pointer events and Playwright's checks then time out.
  Select elements by role, accessible name and text, as the modules do.
- **Never read a table from a screenshot.** `_cartoFiber.gridApi('<preset>')` returns every row of a MUI DataGrid
  with numbers as numbers (presets: `roiEnrichment`, `conditional`, `factorOverview`, `geneOverview`); the DOM
  shows about 50 virtualized rows as text.
- At most one orientation screenshot per step, and look at it before reporting.
- `findShapeArray()` throws "no shape array" on a session with no ROIs yet: that means 0, not an error.

## Claude in Chrome

Claude Code only. An agent's own browser tool that cannot load local files into the page has the same limits.

- It drives the user's everyday Chrome, in the user's signed-in session, through the extension: page reading,
  clicks, typing, and a JavaScript tool.
- It cannot load local files into the page: there is no `addScriptTag({ path })` and no `setInputFiles`. Ways
  in, in order of preference: the user picks the files in CartoScope's own dialog (Upload, Upload Alias);
  `cartoagent cartoscope serve <set>` and `_cartoRoiIo.uploadRois(null, { catalogId, fetchFrom:
  'http://127.0.0.1:<port>/manifest.json', title })` once the modules are in the page. Getting the modules
  themselves into the page this way has not been checked live; say so before relying on it.
- The rendered Playwright scripts (`review-session`, `save-bookmark`, `alias-upload`) do not run here. Follow
  their steps by hand, or switch to the Playwright MCP for them.
- The same permission gates apply: the user watching does not replace the confirmation of a batch or the approval
  of a Bookmark.
