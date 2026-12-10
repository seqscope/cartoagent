# Bookmark files: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook
they would leave results with no Record. Use them only when the user asks for that.

`cartoagent bookmark` runs the same code as the lite scripts (the file it writes is byte for byte the same) and
adds what cartoagent has: the Dataset may be an Alias of the Runbook or a CartoStore id, factor names come from the
Runbook's Names table, and every writing step leaves a Record.

## The four commands

```bash
cartoagent bookmark write <settings>.yaml [-o <out>.bookmark.json] [-d <ds>] [--names <layer>:<table>] \
    [--draft-names] [--colors <layer>:<table>] [--site <url>]
cartoagent bookmark check <file>.json --settings <settings>.yaml [--report <prefix>]
cartoagent bookmark check <file>.json -d <ds> [--rois <roi>.geojson ...] [--names <layer>:<table>] [--report <prefix>]
cartoagent bookmark read <file>.json -o <prefix>
cartoagent bookmark script upload <file>.json [--name <name>] [--site <url>]
cartoagent bookmark script download --title '<title>' [--description '<text>'] [--save-as <name>.json] [--name <name>]
```

- `write`: the settings file's `dataset:` (or `-d`, which wins) may be anything `-d` takes elsewhere. The command
  opens it and gives lite the s3:// address of its `catalog.yaml`; a local Dataset or Run directory exits 4
  (CartoScope cannot open it from a file), and so does a Multi-sample dataset (give one Sample's Catalog address).
  Default output: the settings file's name with `.bookmark.json`, beside it. Record:
  `<out without .bookmark.json>.bookmark.provenance.json` (the settings, each ROI and table file with its sha256,
  the Catalog address and sha256, the site, where each layer's names came from).
- `check`: exit 0 when the Bookmark matches the analysis, exit 4 when a row is `differs` or `refused` (every row
  is in `result.rows`; the message is the closing sentence and the first differences); notes alone exit 0. A
  failed read over the network exits 5: run it once more. With `--report <prefix>` it also writes
  `<prefix>.check.tsv` and `<prefix>.check.provenance.json`; without it nothing is written (a look, like `info`).
- `read`: no network. Writes lite's files (`<prefix>.settings.yaml`, `<prefix>.rois.geojson`, one ROI file per
  ROI, `<prefix>.<layer>.colors.tsv`, `<prefix>.extra.json`, `<prefix>.read.txt`) and
  `<prefix>.read.provenance.json`. A colours table it writes is taken as it is by `--colors <layer>:<table>` of
  `write`, `check` and the drawing commands.
- `script`: writes the Playwright script under `.playwright-mcp/<name>/` of the folder you work in (default name
  `bookmark`) and prints the one call to make; `upload` copies the Bookmark file there. No Record. Never signs in.
  The upload script works in the current tab when it is empty and in a new tab otherwise; its result says which
  (`tab`), and the download script is run in that tab. `script download` types the title as the description when
  `--description` is left out, because CartoScope downloads nothing without one.

## Names and colours

For each factor layer whose settings have no `names:` line, the names come from cartoagent's own order: `--names`,
else the Runbook's Names table (approved rows; draft rows only with `--draft-names`), else the Catalog's (lite then
reads the Catalog's table, as CartoScope does). A `names:` line in the settings is used as it is, unless `--names`
names that layer. Colours: the settings' `colors:` line or `--colors <layer>:<table>`, else the Catalog's. `check`
picks names and colours up the same way, so "names and colours as the Runbook has them" is checked against the
source the writer used. With draft names, the title or description of the Bookmark says "draft names".

## Where the files go in a Runbook

- The settings file and the ROI files it names live in the Runbook, beside each other, in the unit that makes the
  regions (`<runbook>/common/<NN>-<what>/`, or `<runbook>/rois/` for hand-made ROI files); paths in the settings
  are relative to the settings file. There is no implied ROI folder: name every ROI file.

**A picture of the view.** `cartoagent draw overlay --from <settings>.yaml -o <prefix>` (or `--from <file>.json`)
draws what the Bookmark shows in CartoScope, y up: its layers, colours, ROIs and view, in a window of `--width` by `--height`
screen pixels (default 1600 by 1000). The Dataset is the Bookmark's; a `-d` that names another one exits 4. ROI files
are read relative to the settings file, as `bookmark write` reads them. The caption file lists what was not drawn;
the Record names the file and its sha256. Skill `spatial-maps`, `reference/cartoagent.md`, has the rest.
- The Bookmark file goes to the unit's `results/`. `bookmark write` and `bookmark check --report` are steps of a
  notebook, with a note above them saying what the Bookmark shows; the check's table sits beside the file.
- A file that came back from CartoScope (downloaded by the user or by `script download`) is kept as it came, under
  the unit's `results/`, and checked; `bookmark read` of it is a step too, so its ROI files have a Record.

## Site

`--site` or `$CARTOAGENT_LITE_CARTOSCOPE_SITE` is the one site setting of these commands (default: the test site).
The older `--host` of `cartoscope url` and `cartoscope script` is a separate setting; this step does not change it.

## Signed-in: online Bookmarks

An online Bookmark (a link) is saved only when the user asks for a link, in the user's own browser, after the user
approved that one Bookmark: its title, its description (what it shows: layers, ROIs and their group token, the first
ROI; "draft names" when draft names were uploaded) and **Unlisted**. Never Public; never sign in for the user. The
browser rules are those of skill `cartoscope-roi-geojson`.

- **Save, once per approval.** Playwright MCP: render the script and run it once in the tab that holds the session:
  ```bash
  cartoagent cartoscope script save-bookmark --title '<title>' --description '<what it shows>' \
      --rois .playwright-mcp/<name> -o .playwright-mcp/<name>/save.js
  ```
  `browser_run_code_unsafe({ filename: '.playwright-mcp/<name>/save.js' })` returns `{url, restoreOk, before,
  restore}`. It refuses a guest session (the Save button is greyed out: the user signs in there, themselves),
  types the title and description, selects and checks Unlisted, reads the link from the clipboard and compares a
  fresh restore with the saved session. `--public` is refused. In Claude in Chrome the user presses Save and picks
  Unlisted, or you do it after the approval. If no link came back, look at the page before anything else: a second
  save makes a second Bookmark.
- **Record** every link in the Runbook, in the note above the step whose result it belongs to: the full URL (a
  Bookmark without its URL is lost), title, date, site, Dataset and Sample, and what it shows. A newer Bookmark of
  the same view supersedes the older one: mark the old one superseded and keep it.
- **Title collisions.** A restore keys ROIs by title (`roi-bookmark-<title>`): before uploading onto a restored
  Bookmark, `_cartoRoiIo.duplicateTitles()` must be `{}`; otherwise start from the launch link, or rename one of
  each pair (a batch: confirm it) and save a new Bookmark (approved on its own).
- **Size.** One online save stores the whole session as one item of at most 400 KB (a file may be up to 50 MB):
  `cartoscope stage` flags ROI files over 400 KB, and `cartoagent roi pack` simplifies a large set to fit.
- **Read** a saved link with no browser: `cartoagent roi from-bookmark <id or link> -o <prefix>` (opt-in; skill
  `define-regions`).
- **Factor names** in an online Bookmark: [cartoagent/alias-upload.md](cartoagent/alias-upload.md).

When something in CartoScope does not do what its interface says, follow skill `cartoscope-bug-report`:
confirm it in a fresh session, write a local note, and go on. Never post it.
