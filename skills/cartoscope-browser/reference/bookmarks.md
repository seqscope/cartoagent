# Bookmarks: files first; save, restore, record

## Files first

A Bookmark is first a file: CartoScope downloads and uploads it with no account (skill `cartoscope-bookmark`).
Write it from a settings file (`cartoagent bookmark write`), check it (`cartoagent bookmark check`), open it on the
catalog page (**Bookmark**, **Preview**, **Open bookmark**) and download the session as a file (**Save and share
current work** > Offline > **Download**), then check and read that file (`cartoagent bookmark read`). No approval
is needed for any of this. The rest of this page is about online Bookmarks (a link), which need the user's account
and are saved only when the user asks for a link.

## Online Bookmarks

A Bookmark is CartoScope's only saved state. It keeps the view, the layers with their colours and settings, every
ROI of the session and the factor names (aliases) uploaded to each factor layer. Anything else in a tab is lost
when the tab closes. cartoagent saves a Bookmark only in the user's browser, only after the user approved that one
Bookmark, and always Unlisted. Unlisted means not listed: anyone who has the id can open it.

## Saving online (approved on its own)

1. Ask for the approval of this one Bookmark: title, description, Unlisted. The description says what the
   Bookmark shows (layers, ROIs and their group token, the first ROI to look at) and "draft names" when draft
   names were uploaded.
2. Playwright MCP: render and run the save script once.
   ```bash
   cartoagent cartoscope script save-bookmark --title '<title>' --description '<what it shows>' \
       --rois .playwright-mcp/<name> -o .playwright-mcp/<name>/save.js
   ```
   `browser_run_code_unsafe({ filename: '.playwright-mcp/<name>/save.js' })` returns `{url, restoreOk, before,
   restore}`. `--public` is refused. `--rois` lets the script load `js/fiber.js` in the fresh page it opens to
   compare the restore with the saved session.
3. Claude in Chrome: the bookmark icon ("Save and share current work"), then the dialog: type the title and the
   description (both are required; Create does nothing when either is empty), check that **Unlisted** is selected,
   move the pointer away from the Unlisted tooltip (it covers Create), press **Create**. CartoScope copies the URL
   to the clipboard ("Bookmark created successfully! URL copied to clipboard").
4. If no URL came back, look at the page before doing anything else: a second save makes a second Bookmark.

Facts the save script checks for you:

- The Save button is greyed out in a guest session (not signed in). The script stops with that message; the user
  signs in through the account icon in that browser profile and you run it again. Never sign in for the user.
- The dialog's text fields ignore values set from JavaScript; the script clicks each field and types.
- The visibility is checked as selected before Create; when Unlisted cannot be selected nothing is saved.

## Recording

Every Bookmark goes into the Runbook, in the note above the step whose result it supports: the full URL (a Bookmark without its
URL is lost), title, date, host, the Dataset and Sample, and what it shows. A newer Bookmark of the same view
supersedes the older one: mark the old one superseded and keep it. Never record a Bookmark only in the
conversation.

## Restoring (a read)

- Open the link. A Bookmark restores lazily: the ROI list after about 5 s, then each ROI's data and the layers;
  gene layers come last (about 40 s for a few dozen ROIs). Poll for what you need
  (`_cartoUi.waitFullyLoaded`, `_cartoFiber.findShapeArray().length`) instead of judging the first screenshot.
- A 404 for the Bookmark URL in the console during loading is expected. A Bookmark that still fails after a minute
  is a network or server problem, not an expired id; try again, then ask the user.
- **Bookmarks do not cross domains.** A Bookmark saved on `test.cartoscope.app` does not open on
  `main.cartoscope.app` and the reverse. On the other host, open the Dataset's launch URL instead.
- After a navigation, load the browser modules again.

## What a restore keeps and loses

| Kept | Not kept, or not applied |
|---|---|
| view (centre, zoom), layers and their order, colours, gene-group radius and opacity, a hidden factor layer, the factor layer's mode | polygons drawn but not created as ROIs |
| a Bookmark file: the same, and ROI renames (the file holds the titles as they are at download) | a Bookmark file on the test site: rotation and flip are not restored; files over 50 MB or with more than 1000 layers and ROIs are refused |
| every ROI with its title, colour and geometry | the Factor-drawer solo set: stored, but not applied to the map on restore. Show the row, open the Factor drawer from the row, double-click any tile twice |
| uploaded factor names (aliases), per factor layer | ROI load status: ROIs show *Loading* until someone presses "Load all ROI data" (the Bookmark does not need it) |

ROI titles: older notes say a restore brought back the stored titles, not renames; renames now go through the
Manage panel, which updates both of CartoScope's ROI stores. After a rename and a save, check the titles in the
restore (or with `roi from-bookmark`) before relying on them.

## Title collisions

A restore gives every ROI the id `roi-bookmark-<title>`. Two ROIs with one title then share one React key and the
layer list duplicates their rows on every re-render (measured: 2 rows, 3 after one upload, 4 after a search). The
saved data is not damaged, but the session becomes unreadable. So:

- `cartoscope stage` and `roi review build` refuse duplicate titles;
- before uploading onto a restored Bookmark, `_cartoRoiIo.duplicateTitles()` must return `{}` (`uploadRois`
  refuses otherwise);
- when a Bookmark already has duplicates, start from the launch URL instead, or rename one of each pair (a batch:
  confirm it) and save a new Bookmark (approved on its own).

## Size

The 400 KB rule is for online Bookmarks only; a Bookmark file may be up to 50 MB with up to 1000 layers and ROIs.
One online save stores the whole session as one database item of at most 400 KB. Many detailed ROIs can exceed it:
`cartoscope stage` flags files over 400 KB, and `cartoagent roi pack` simplifies a large set to fit one Bookmark.

## Reading a Bookmark without a browser

`cartoagent roi from-bookmark ID|URL -o <prefix>` reads the Dataset, view, layer colours and ROIs of a saved
Bookmark anonymously, as every CartoScope visitor's browser does. It is off until the user sets
`CARTOAGENT_APPSYNC_ENDPOINT` and `CARTOAGENT_COGNITO_IDENTITY_POOL` (or `~/.config/cartoagent/cartoscope.json`);
never ask for or write those values in the repository. Without them it exits 4 and the browser is the route. It
reads one host's Bookmarks only. Exit 5 means the Bookmark holds ROIs without geometry: nothing is written; use the
browser download instead. ROIs drawn after the last save exist only in the tab: the browser download is the only
way to get them.
