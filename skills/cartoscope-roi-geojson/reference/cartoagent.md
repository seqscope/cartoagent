# CartoScope ROIs in the browser: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the files of `lite.md` by yourself: inside a Runbook the
ROIs would be staged and read with no Record. Use them only when the user asks for that.

cartoagent stages the ROI files, writes the browser scripts and reads what comes back, each with a Record. Its
browser modules (`cartoagent/js/cartoscope/*.js`) have the same functions as lite's, plus a few more: a download
saved as a file (`saveAs`), an upload read from a local server (`fetchFrom`), and the exact map transform of burst
draw. Setup for a person: `docs/guides/cartoscope-browser.md`.

## Can it open in CartoScope?

CartoScope reads only Catalogs in a public bucket. Before anything else:

```bash
cartoagent --json info -d <ds> [-s <sample>]     # result.capabilities.browser, result.access
```

| `capabilities.browser` | Meaning | What you do |
|---|---|---|
| `self` | a remote Catalog (`access.mode` remote) | go on |
| `public_copy` | local data (a Run directory or a local Catalog) with a verified **public copy** (same id, shared Models, bbox and checksum agree), or a `local-fic` run, which uses its public copy as its Catalog | go on, and tell the user that the session shows the public copy (`access.public_copy.id`), not the local files; only Layers the public copy holds can be added (`capabilities.local_only_layers` are refused); numbers from the browser are the public Catalog's |
| `false` | local data with no verified public copy (`access.public_copy_problem` says why) | stop: no browser. Offer the *Headless first* rows below, and `cartoagent cartoscope stage` so the ROIs are ready to upload by hand later. If the user knows the public Catalog of this data, add it as the Alias `public:` (skill `find-datasets`) and check again |

`cartoagent cartoscope url` follows the same rule: the public copy's launch link with a warning, or exit 4 whose
`result.headless` lists the commands to use instead. Asking for the browser also compares the model tables of local
data with the public copy's (same genes, number of Factors, values up to file rounding); a difference exits 4
naming the Model (`result.model_values`): treat it as no public copy.

## Headless first

Open a browser only for what needs one. These read the same Catalog with no browser and give tables you can cite
(`docs/reference/cartoscope-equivalents.md` has the same list with what was measured):

| The user wants | Use instead of the browser |
|---|---|
| the launch link of a Dataset, or a Bookmark link | `cartoagent cartoscope url -d <ds> [-s <sample>] [--host test.cartoscope.app] [--bookmark ID]` |
| factor composition of an ROI (ROI Stats > Factor) | `cartoagent composition -d <ds> -s <sample> -r <roi>.geojson -o <out>` |
| genes enriched in an ROI (ROI Stats > Gene) | `cartoagent genes enrich -d <ds> -s <sample> -r <roi>.geojson [--background <bg>.geojson] -o <out>` (default background: the ROI's bounding box), or within each factor `cartoagent markers -r <roi>.geojson --rest -o <out>` |
| two ROIs compared (Comparison) | `cartoagent markers --compare -r <a> -r <b>` (quick chi-square), `cartoagent de region -r <a> -r <b>` (punkst conditional DE) |
| Comparison > Conditional counts | `cartoagent pseudobulk --hard --long -r <a> -r <b>` (matched 99.8% of browser rows; `skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md`) |
| a Bookmark of the analysis (layers, ROIs, view) | `cartoagent bookmark write <settings>.yaml` (a Bookmark file, no browser; skill `cartoscope-bookmark`) |
| the ROIs of a Bookmark file | `cartoagent bookmark read <file>.json -o <prefix>` |
| the ROIs of a saved online Bookmark | `cartoagent roi from-bookmark <id or link> -o <prefix>` (opt-in; exit 4 "not configured" sends you to the browser) |
| one ROI per segmented cell | `cartoagent roi from-cells ...` (skill `define-regions`) |
| a map or a figure | `cartoagent draw factors -d <ds> -s <sample> -o <out>` and the other drawing commands (skill `spatial-maps`) |

The browser is needed for: looking at the tissue with the user, ROIs that exist only in the live session (drawn and
not yet saved), freehand drawing (skill `cartoscope-burst-draw`), putting ROIs or names into a session, and the
browser's own fold-change and p-value columns when the user asks for those exact numbers. Then read the grid with
`_cartoFiber.gridApi('<preset>')` (presets `roiEnrichment`, `factorOverview`, `geneOverview`, `conditional`), never
from a screenshot, and say where the numbers came from. Select the ROI first (`_cartoFlows.selectRoi('<title>', {})`,
the full exact title) and put the factor layer in HEX or RAW_PIXEL mode; the Gene table opens sorted by fold change,
which puts genes with one or two molecules first. The Comparison flows of the modules are stale on the current build
([cartoagent/compat.md](cartoagent/compat.md)): use the headless commands.

## Site

`cartoscope url` and `cartoscope script` take `--host`; the default is `main.cartoscope.app`, and
`test.cartoscope.app` is used only when the user says so. A Bookmark of one site does not open on the other.
Bookmark files have their own site setting (`--site` of the `cartoagent bookmark` commands, or
`$CARTOAGENT_LITE_CARTOSCOPE_SITE`;
the main site by default).

## Choose the driver

| Driver | When | Notes |
|---|---|---|
| **Playwright MCP** (any agent that can add an MCP server) | scripted, repeatable setups: `cartoscope script review-session`, `save-bookmark`, `alias-upload` | a persistent profile; when the user wants an online Bookmark they sign in there once, themselves; scripts run with the server's tool `browser_run_code_unsafe({ filename })`; files must lie under `.playwright-mcp/` |
| **Claude in Chrome** (Claude Code only) | the user wants to watch or take over, in their own everyday Chrome | reads and clicks through the extension; the user picks files in file dialogs themselves; the rendered Playwright scripts do not run here |
| **your agent's own browser tool** | neither of the two is there | it must use a browser profile that is the user's own. Treat it as Claude in Chrome when it cannot load local files into the page |

Ask which one when it is not clear. With no browser tool at all, use *Headless first*. Limits of each driver and
how to read large results: [cartoagent/harness.md](cartoagent/harness.md).

## Session setup with cartoagent

1. **Open the session:** `cartoagent cartoscope url -d <ds> -s <sample>` prints the launch link. A local Dataset
   gets its public copy's link (a warning says so) or none (exit 4).
2. **The modules:** `cartoagent cartoscope stage ... --playwright <name>` copies them into
   `.playwright-mcp/<name>/js/`: `fiber.js`, `ui.js`, `roi_io.js`, `flows.js` and `burst.js`. Load them in that
   order with `addScriptTag({ path })`.
3. **The Dataset:** `catalog_id` and `zoom` from the staged `manifest.json`, or from `cartoagent info` (for a public
   copy session the public copy's id, which `cartoscope stage` writes as `catalog_id`).

## Get ROIs out

Prefer a download to a large tool result:

```javascript
() => window._cartoRoiIo.downloadRoisGeojson({ catalogId: '<catalog id>', saveAs: '<name>.geojson' })
  .then(r => JSON.stringify(r))
```

The browser saves the FeatureCollection as a download (Playwright MCP: in its output folder under
`.playwright-mcp/`; Chrome: the user's download folder) and returns `{saved, bytes, features}`. The `padTo` call of
the skill works too: its spilled tool-result file is read as it is. Then:

```bash
cartoagent roi show -d <ds> -s <sample> -r <download>.geojson -o <out>         # every ROI on the factor map
cartoagent roi make --from <download>.geojson --from-name '<title>' --name <name> -o <prefix>
```

Always show the ROIs with `roi show` and ask the user whether they landed where they meant. For a saved Bookmark
try `roi from-bookmark` first.

## Put ROIs in

1. **Stage** the set: `cartoagent cartoscope stage -d <ds> -s <sample> -r <rois>.geojson [--group <token>]
   --playwright <name>`. It writes one CartoScope object per file (`per_roi/NN_<title>.geojson`) with the Sample's
   catalogId and zoom, refuses duplicate titles, flags files over the 400 KB an online Bookmark item holds (many
   ROIs: `cartoagent roi pack` first), writes `stage_rois.js` for the one-ROI-per-call route and copies the modules.
2. **Confirm** the batch (site, Dataset and Sample, count, titles).
3. **Upload** into a session with no duplicate titles:
   - a whole review session in one script: `cartoagent cartoscope script review-session` (layers, upload, framing;
     it saves nothing; skill `define-regions`, `reference/cartoagent/per-cell-review.md`), or
   - upload only: `setInputFiles` with the `per_roi/` files, as in the skill;
   - no `setInputFiles` (Claude in Chrome): the user picks the `per_roi/` files in the Upload dialog, or, with
     `cartoagent cartoscope serve <set>` running and the modules in the page,
     `_cartoRoiIo.uploadRois(null, { catalogId, fetchFrom: 'http://127.0.0.1:<port>/manifest.json', title })`, one ROI
     per call. The server binds to 127.0.0.1 only and serves only the staged set.
4. **Check** the count and the titles, then keep the session as a Bookmark file (skill `cartoscope-bookmark`).

Without a browser tool, hand the user the staged folder and say how to upload it (ROI drawer, Upload, pick the
`per_roi/` files). The file format and the measured timings: [cartoagent/upload.md](cartoagent/upload.md).

## Factor names (aliases)

Uploading a Names table's approved names into the factor layers of a session is a batch change (confirm once),
followed by an online Bookmark save (approved on its own): `cartoagent cartoscope script alias-upload`. Procedure:
skill `cartoscope-bookmark`, `reference/cartoagent/alias-upload.md`. A Bookmark file takes the names with no browser.

## When the page does not behave

The modules rely on CartoScope's page internals, which are not an API. Every module error names
[cartoagent/compat.md](cartoagent/compat.md): what was checked live, on which build and site. Look up the function
there before calling it, and record a first live use there. What the screens are for, in the user's own words:
[cartoagent/cartoscope-ui.md](cartoagent/cartoscope-ui.md).

When something in CartoScope does not do what its interface says, follow skill `cartoscope-bug-report`:
confirm it in a fresh session, write a local note, and go on. Never post it.

## Pages

- [cartoagent/harness.md](cartoagent/harness.md): Playwright MCP and Claude in Chrome limits, reading large results
- [cartoagent/upload.md](cartoagent/upload.md): the ROI upload format and measured behaviour
- [cartoagent/compat.md](cartoagent/compat.md): build facts, per-function live checks, headless parity
- [cartoagent/cartoscope-ui.md](cartoagent/cartoscope-ui.md): the CartoScope screens, from the user manual
