---
name: cartoscope-browser
description: >
  Work in CartoScope itself, in the user's own browser: view a Dataset, download drawn ROIs, upload,
  rename or delete ROIs, burst-draw, upload factor names, an Unlisted Bookmark when asked; the permission gates.
  Use for "open this in CartoScope", "download the ROIs I drew", "upload these ROIs", "burst draw",
  "Playwright", "Claude in Chrome".
---

# CartoScope in the browser

**Scope in full.** Work in CartoScope itself, in the user's own browser, for the few things that need it: viewing a
Dataset or a Bookmark, getting the ROIs of a live session out as GeoJSON, putting ROIs in (upload), renaming or
deleting them, burst-drawing many ROIs, uploading factor names (aliases), opening and downloading Bookmark files
(no account), and saving the session as an Unlisted Bookmark when the user asks for a link. Covers whether the Dataset opens there (remote, or local via a verified public copy; else headless), the
driver (a Playwright MCP server, or Claude in Chrome), session setup (`cartoscope url`, browser modules,
window._cartoCatalog), the permission gates (reads free; session changes confirmed once per batch; each Bookmark
approved on its own, always Unlisted; never sign in for the user), and which browser numbers have a headless
command. Use for "open this in CartoScope", "download the ROIs I drew", "upload these ROIs", "rename / delete
ROIs", "burst draw", "save a bookmark", "load this bookmark", "ROI Stats", "upload aliases", "set up CartoScope",
"Playwright", "Claude in Chrome".

CartoScope runs in the user's browser and keeps its state in one tab: the Dataset, the layers, the ROIs and the
view. Nothing in that tab is saved until a Bookmark is saved, as a file or online. cartoagent drives that tab only
in the user's own browser profile, which the user signed into themselves
(`docs/adr/0007-driving-cartoscope-in-the-browser.md`); opening or downloading a Bookmark file needs no sign-in, so
it may also run in a browser that is not signed in.
Setup for a person: `docs/guides/cartoscope-browser.md`.

## Step 0: can this Dataset open in CartoScope?

CartoScope reads only Catalogs in a public bucket. Before anything else:

```bash
cartoagent --json info -d <ds> [-s <sample>]     # result.capabilities.browser, result.access
```

| `capabilities.browser` | Meaning | What you do |
|---|---|---|
| `self` | a remote Catalog (`access.mode` remote) | proceed |
| `public_copy` | local data (a Run directory or a local Catalog) with a verified **public copy** (same id, shared Models, bbox and checksum agree), or a `local-fic` run, which uses its public copy as its Catalog | proceed, and tell the user that the session shows the public copy (`access.public_copy.id`), not the local files; only Layers the public copy holds can be added (`capabilities.local_only_layers` are refused); numbers from the browser are the public Catalog's, while headless commands on the run may read the FICTURE2 output |
| `false` | local data with no verified public copy (`access.public_copy_problem` says why) | stop: no browser. Offer the Headless first rows below, and `cartoagent cartoscope stage` so the ROIs are ready to upload by hand later. If the user knows the public Catalog of this data, add it as the Alias `public:` (skill `find-datasets`) and check again |

`cartoagent cartoscope url` follows the same rule: the public copy's Launch URL with a warning, or exit 4 whose
`result.headless` lists the commands to use instead. Asking for the browser (alias upload included) also compares
the model tables of local data with the public copy's (same genes, number of Factors and values up to file rounding); a difference exits 4
naming the Model and how it differs (`result.model_values`): the public copy would show other factors, so treat it as no
public copy. Never serve a local Catalog to CartoScope.

## Headless first

Open a browser only for what needs one. Everything below reads the same Catalog without a browser, and gives
tables you can cite. For a person, `docs/reference/cartoscope-equivalents.md` lists the same mapping with what
was measured.

| The user wants | Use instead of the browser |
|---|---|
| the launch URL of a Dataset, or a Bookmark link | `cartoagent cartoscope url -d <ds> [-s <sample>] [--host test.cartoscope.app] [--bookmark ID]` |
| factor composition of an ROI (ROI Stats > Factor) | `cartoagent composition -d <ds> -s <sample> -r <roi>.geojson -o <out>` |
| genes enriched in an ROI (ROI Stats > Gene) | `cartoagent genes enrich -d <ds> -s <sample> -r <roi>.geojson [--background <bg>.geojson] -o <out>` (default background: the ROI's bounding box, not the whole section), or within each factor `cartoagent markers -r <roi>.geojson --rest -o <out>` |
| two ROIs compared (Comparison) | `cartoagent markers --compare -r <a> -r <b>` (quick chi-square), `cartoagent de region -r <a> -r <b>` (punkst conditional DE) |
| Comparison > Conditional counts | `cartoagent pseudobulk --hard --long -r <a> -r <b>` (matched 99.8% of browser rows; `skills/compare-conditions/reference/cartoscope-conditional.md`) |
| a Bookmark of the analysis (layers, ROIs, view) | `cartoagent bookmark write <settings>.yaml` (a Bookmark file, no browser; skill `cartoscope-bookmark`) |
| the ROIs of a Bookmark file | `cartoagent bookmark read <file>.json -o <prefix>` |
| the ROIs of a saved online Bookmark | `cartoagent roi from-bookmark <id or link> -o <prefix>` (opt-in; exit 4 "not configured" sends you here) |
| one ROI per segmented cell | `cartoagent roi from-cells ...` (`skills/define-regions/SKILL.md`) |
| a map or a figure | `cartoagent draw ...` (`skills/spatial-maps/SKILL.md`) |

The browser is needed for: looking at the tissue with the user, ROIs that exist only in the live session (drawn
and not yet saved), freehand drawing (burst draw), putting ROIs or names into a session, saving a Bookmark, and
the browser's own fold-change and p-value columns when the user asks for those exact numbers
([reference/roi-stats.md](reference/roi-stats.md)).

## Permission gates

These are rules, not defaults. Say them to the user the first time you drive the browser in a session.

- **Reads need nothing.** Opening a launch URL or a Bookmark, reading the page, reading ROIs or grids, and
  downloading the ROIs as GeoJSON are reads. Writing a Bookmark file and opening it in a page that is not signed in
  are reads: no approval. Downloading the session as a Bookmark file (Offline) is a read too.
- **Session changes are confirmed once per batch.** ROI upload, rename and delete, burst draw, and alias upload
  change the tab's session (not anything saved). Before each batch, show: the host and Dataset (Sample), what will
  happen, the count, and the list of titles (or old -> new names, or the layers and the names file). Wait for a
  yes; then run the whole batch. A new or changed batch is a new confirmation.
- **Each online Bookmark is approved on its own.** An online Bookmark save is a write under the user's account. Show the
  title, the description (what it shows: layers, ROIs, first ROI; "draft names" when draft names were uploaded)
  and the visibility, which is always **Unlisted**. Never Public; a Public Bookmark is a choice the user makes in
  CartoScope by hand. One approval = one save; never save in a loop or retry a save without asking (a second save
  makes a second Bookmark).
- **Never sign in for the user** and never type, read or store credentials. A guest session cannot save (the
  Save button is greyed out); ask the user to sign in themselves in that browser profile.
- **Host.** The default host is `main.cartoscope.app`; use `test.cartoscope.app` only when the user says so
  (`--host test.cartoscope.app`). Bookmarks do not cross domains: a Bookmark of one host does not open on the
  other. Bookmark files are opened on the test site for now (`cartoagent bookmark ... --site`, or
  `$CARTOAGENT_LITE_CARTOSCOPE_SITE`, a setting of its own).
- **Nothing leaves the machine** except what CartoScope itself does in the user's tab. Downloads go to local
  files; the loopback server (`cartoscope serve`) binds to 127.0.0.1 only.

## Choose the driver

| Driver | When | Notes |
|---|---|---|
| **Playwright MCP** (any agent that can add an MCP server) | scripted, repeatable setups: `cartoscope script review-session`, `save-bookmark`, `alias-upload` | a persistent profile the user signed into once, themselves; scripts run with the server's tool `browser_run_code_unsafe({ filename })`; files must lie under `.playwright-mcp/` |
| **Claude in Chrome** (Claude Code only) | the user wants to watch or take over, in their own everyday Chrome where they are signed in | reads and clicks through the extension; the user picks files in file dialogs themselves; the rendered Playwright scripts do not run here |
| **your agent's own browser tool** | neither of the two is there | it must use a browser profile that is the user's own. When the tool keeps a separate profile, the user signs in to CartoScope there once, themselves. Treat it as Claude in Chrome when it cannot load local files into the page; the rendered Playwright scripts run only where Playwright's `page` object is given to them |

Ask which one when it is not clear. With no browser tool at all, use the headless commands (*Headless first*). Harness limits and tricks for both: [reference/harness.md](reference/harness.md).

## Session setup

1. **Open the session.** `cartoagent cartoscope url -d <ds> -s <sample>` prints the launch URL: a new session with
   no ROIs, which opens a dialog whose confirm button is **Load**. A Bookmark link opens a saved session instead.
   A local Dataset gets its public copy's launch URL (a warning says so) or none (exit 4; step 0).
2. **Wait for the Dataset.** A large session takes 10 to 30 s or more; do not judge the first snapshot. A 404 for
   the Bookmark URL in the console while it loads is expected.
3. **Load the browser modules** (Playwright: `addScriptTag({ path })`), in this order: `js/fiber.js`, `js/ui.js`,
   `js/roi_io.js`, `js/flows.js`, then `js/burst.js` when burst drawing. `cartoagent cartoscope stage` copies them
   into `<set>/js/`. Load them again after every navigation or reload: script tags do not survive it.
4. **Declare the Dataset**, from the staged `manifest.json` (`catalog_id`, `zoom`) or from `cartoagent info`
   (`sample_id`, the Catalog's id; for a public copy session the public copy's id, which `cartoscope stage` writes as
   `catalog_id`):
   ```javascript
   () => { window._cartoCatalog = { catalogId: '<catalog id>', zoomLevel: <zoom> }; return 'set'; }
   ```
   Uploads, downloads and burst draw refuse to run when their `catalogId` differs from this (a check that you are
   in the session you think you are in).

## Getting ROIs out (a read)

```javascript
() => window._cartoRoiIo.downloadRoisGeojson({ catalogId: '<catalog id>', saveAs: '<name>.geojson' })
  .then(r => JSON.stringify(r))
```

The browser saves the FeatureCollection as a download (Playwright MCP: in its output folder under
`.playwright-mcp/`; Chrome: the user's download folder) and returns `{saved, bytes, features}`. Coordinates are
the Catalog's µm. Then:

```bash
cartoagent roi show -d <ds> -s <sample> -r <download>.geojson -o <out>         # every ROI on the factor map
cartoagent roi make --from <download>.geojson --from-name '<title>' --name <name> -o <prefix>
```

Without `saveAs` the collection comes back as the tool result; large results spill to a file
([reference/harness.md](reference/harness.md)), which `roi make --from` reads as it is. For a saved Bookmark,
try `roi from-bookmark` first.

## Putting ROIs in (a batch: confirm once)

1. **Stage** the set: `cartoagent cartoscope stage -d <ds> -s <sample> -r <rois>.geojson [--group <token>]
   --playwright <name>`. It writes one CartoScope object per file (`per_roi/NN_<title>.geojson`), checks titles
   are unique, flags files over the 400 KB a Bookmark item holds, and copies the browser modules.
2. **Confirm** the batch (host, Dataset, count, titles).
3. **Upload** into a session with no duplicate titles (`_cartoRoiIo.duplicateTitles()` returns `{}`; a launch URL
   session is the clean base):
   - a whole review session in one script: `cartoagent cartoscope script review-session` (layers, upload,
     framing; it never saves), or
   - upload only: ROI drawer -> **Upload** (this mounts the file input) -> Playwright
     `setInputFiles([...per_roi files])` in one call, then wait until `_cartoFiber.findShapeArray().length`
     reaches the count;
   - no `setInputFiles` (Claude in Chrome): the user picks the `per_roi/` files in the Upload dialog, or, one ROI
     per call, `_cartoRoiIo.uploadRois([window._roiUploadData[i]], { catalogId })` after loading
     `stage_rois.js`, or `uploadRois(null, { catalogId, fetchFrom: 'http://127.0.0.1:<port>/manifest.json',
     title })` with `cartoagent cartoscope serve <set>` running.
4. **Check** the count and the titles. The ROIs live in the tab until a Bookmark is saved.

Upload facts and timings: [reference/upload.md](reference/upload.md).

## Rename and delete (a batch: confirm once)

Exact titles only. Both drive CartoScope's Manage panel, which must be open first; they check their effect in the
panel and refuse rather than guess (no match, duplicate titles):

```javascript
() => window._cartoFlows.ensureRoiPanel({ tab: 'Manage' })
  .then(() => window._cartoRoiIo.renameRois([{ from: '<old>', to: '<new>' }]))
  .then(r => JSON.stringify(r))
```

`deleteRois(['<title>', ...])` resolves `{deleted, notFound, confirmed}`. Renames and deletions are session state
until the next Bookmark save.

## Burst draw (a batch: confirm once)

The user draws polygons; each finished polygon becomes a numbered ROI with no Create click. Confirm the prefix,
the first number, the colour and the maximum count first. Procedure, the exact transform and the 3-ROI check:
[reference/burst-draw.md](reference/burst-draw.md).

## Bookmarks

A Bookmark is first a file (skill `cartoscope-bookmark`): no account, no approval. Write it from a settings file
with `cartoagent bookmark write`, check it with `cartoagent bookmark check`, open it with the upload steps
(`cartoagent bookmark script upload`, or the user's own clicks on the catalog page: **Bookmark**, **Preview**,
**Open bookmark**), and get a session back as a file with **Save and share current work** > Offline > **Download**
(`cartoagent bookmark script download`), then `bookmark check` and `bookmark read` it. Save an online Bookmark only
when the user asks for a link:

**Online (signed in)**

- **Save** (approved on its own, always Unlisted): `cartoagent cartoscope script save-bookmark --title '<t>'
  --description '<d>' --rois <set> -o .playwright-mcp/<name>/save.js`, run once in the tab that holds the session.
  It refuses a guest session, selects and checks Unlisted, reads the URL from the clipboard and compares a fresh
  restore with the saved session (`restoreOk`). In Claude in Chrome, the user presses Save and picks Unlisted
  themselves, or you do it after the approval; never choose Public.
- **Record** every Bookmark in the Runbook, in the note above the step whose result it belongs to: the full URL, title, date, host
  and what it shows. A newer Bookmark supersedes an older one: mark the old row superseded, never delete it.
- **Read**: open the link (a read), or `cartoagent roi from-bookmark` (headless, opt-in). A file: `cartoagent
  bookmark read`.

What a Bookmark keeps and loses, restore timing, title collisions and the 400 KB limit:
[reference/bookmarks.md](reference/bookmarks.md).

## Factor names (aliases)

Uploading a Names table's names into the factor layers of a session is a batch change (confirm once) followed by a
Bookmark save (approved on its own): `cartoagent cartoscope script alias-upload`. Approved names only, unless the
user asks for draft names. Procedure: `skills/review-in-cartoscope/reference/aliases.md`.

## When the page does not behave

The browser modules and scripts rely on CartoScope's page internals, which are not an API. Every module error names
the compatibility notes: [reference/compat.md](reference/compat.md) (what was checked live, on which build). Look
up the function there before calling it, and record a first live use there. What the screens are for, in the
user's own words: [reference/cartoscope-ui.md](reference/cartoscope-ui.md).

## References

- [reference/harness.md](reference/harness.md): Playwright MCP and Claude in Chrome limits, reading large results
- [reference/bookmarks.md](reference/bookmarks.md): files first; save, restore, record, what a Bookmark holds
- [reference/upload.md](reference/upload.md): the ROI upload format and measured behaviour
- [reference/roi-stats.md](reference/roi-stats.md): ROI Stats and Comparison in the browser, and the commands that do the same without the browser
- [reference/burst-draw.md](reference/burst-draw.md): burst draw with the exact Web-Mercator transform
- [reference/cartoscope-ui.md](reference/cartoscope-ui.md): the CartoScope screens, from the user manual
- [reference/compat.md](reference/compat.md): build facts, per-function live checks, headless parity
