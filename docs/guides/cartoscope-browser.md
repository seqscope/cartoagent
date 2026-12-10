# Letting the agent use CartoScope in your browser

Most cartoagent work needs no browser: it reads the Catalogs CartoScope reads. A few things need CartoScope itself:
uploading ROIs into a session for you to look at, renaming or deleting ROIs, drawing many ROIs quickly, putting
factor names into a session, and saving the session as a Bookmark. For those, the agent drives a browser on your
machine, in a browser profile that you signed into yourself. This page sets that up once and says what the agent
will ask before it acts. The agent's own instructions are the `cartoscope-roi-geojson`, `cartoscope-burst-draw` and
`cartoscope-bookmark` skills; the `cartoscope-video` skill makes a Help video and the `cartoscope-bug-report` skill
writes up a likely bug as a local note. A Help video needs none of this setup: `cartoagent video record` opens its
own hidden browser, not signed in ([Help videos of CartoScope](help-videos.md)).

## Choose a driver

| | Playwright MCP | Claude in Chrome |
|---|---|---|
| which agents | any agent that can add an MCP server | Claude Code only |
| what it drives | a separate browser window with its own profile | your everyday Chrome |
| good for | prepared review sessions run as one script (`cartoagent cartoscope script ...`) | watching the agent, or taking over yourself |
| local files | the agent can hand files to the page (ROI upload, alias upload) | you pick files in CartoScope's dialogs yourself |

You can set up both and say which one to use. An agent with a browser tool of its own can use that instead,
in a browser profile you signed into yourself; what it can do there depends on the tool
([Using your coding agent](../coding-agents.md)). With no browser at all, the agent uses the commands that need none.

## Playwright MCP with a persistent profile

1. Install Node.js 18 or newer.
2. Add the Playwright MCP server to your agent, with a profile folder that keeps your sign-in between sessions.
   The server is the same for every agent:
   ```bash
   npx @playwright/mcp@latest --user-data-dir ~/.cache/cartoagent/playwright-profile
   ```
   In Claude Code, this line adds it:
   ```bash
   claude mcp add playwright -- npx @playwright/mcp@latest --user-data-dir ~/.cache/cartoagent/playwright-profile
   ```
   In another agent, add a server named `playwright` with that command the way the agent adds MCP servers (its
   settings or its own `mcp add` command).
   Pin a version instead of `@latest` if you want the setup to stay the same (`npx @playwright/mcp@<version>`);
   `npx @playwright/mcp@latest --help` lists the options of your version.
3. Start your agent from the folder you work in (the repository root or your Workspace). The agent writes the
   files the browser reads under `.playwright-mcp/` in that folder, where the Playwright MCP may read them.
4. The rendered scripts are run with the Playwright MCP tool that runs a script file (`browser_run_code_unsafe` in
   the version the scripts were written for; some agents show it with the server's name in front). If your
   version names it differently, tell the agent.

## Claude in Chrome

For Claude Code only. Install the Claude in Chrome extension in your Chrome, then start Claude Code with Chrome enabled
(`claude --chrome`, or `/chrome` in a running session). The agent then works in your open tabs. It cannot hand
local files to a page: when an upload is needed, it tells you which files to pick in CartoScope's dialog.

## Sign in yourself

Reading CartoScope needs no account. Saving a Bookmark does: CartoScope greys out the Save button in a guest
session. Sign in yourself, once, in the browser the agent uses (the account icon at the top right of CartoScope).
For the Playwright MCP, ask the agent to open `https://main.cartoscope.app`, sign in in that window, and close
nothing: the profile folder keeps the sign-in.

The agent never signs in for you, never types or reads a password, and never asks for one. If it reports that
Save is disabled, sign in and tell it to go on.

## What the agent asks before acting

| What | You are asked |
|---|---|
| opening a Dataset, a Bookmark or a Bookmark file, reading the page, reading or downloading ROIs, downloading a Bookmark file | nothing (these are reads) |
| uploading ROIs, renaming or deleting ROIs, burst drawing, uploading factor names | once per batch: the agent shows the host, the Dataset, the count and the titles (or the names file and layers) and waits for your yes |
| saving an online Bookmark (a link) | every time, on its own: the agent shows the title, the description and "Unlisted", and saves only after your yes |

Bookmarks the agent saves are always **Unlisted**: not listed in CartoScope, but anyone who has the link can open
it. The agent never makes a Bookmark Public; you can change that yourself in CartoScope. Factor names are uploaded
only when you have approved them in the Runbook's Names table, unless you ask for draft names, and then the
Bookmark says "draft names". Every Bookmark the agent saves is recorded, with its link, in the Runbook, in the note above the step it belongs to.

Changes in a CartoScope tab (uploads, renames, names) exist only in that tab until a Bookmark is saved: closing
the tab loses them.

## Which CartoScope

The agent uses `https://main.cartoscope.app` unless you say otherwise. Say "use test.cartoscope.app" for the test
deployment (it also runs multi-sample sessions); the commands take `--host test.cartoscope.app`.

**Local data shows its public copy.** A Dataset read from your machine (a Run directory or a local Catalog) opens in
CartoScope only through its verified public copy: `cartoagent cartoscope url` then gives the public copy's link and
warns that the page shows the public copy. Layers only the local data holds cannot be added to the page. Without a
public copy there is no browser session; the agent offers the commands that need none
([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

**Bookmarks do not cross domains.** A Bookmark saved on `test.cartoscope.app` does not open on
`main.cartoscope.app`, and the reverse. To look at the same Dataset on the other host, open its launch link there
(`cartoagent cartoscope url -d <dataset> --host <host>`).

## Bookmark files

A Bookmark can also be a file, which needs no account at all. The agent writes one from a short settings file
(the Dataset, the layers, the ROI files and the view) with `cartoagent bookmark write`, checks it against the
analysis with `cartoagent bookmark check`, and gives it to you. To open it: go to `https://test.cartoscope.app/datasets`,
click **Bookmark** at the top right, choose the file, click **Preview**, then **Open bookmark**. To keep what you
see as a file: click **Save and share current work** (the bookmark icon), type a title and a description (it needs both) and, with no account, click
**Download**; give the file to the agent, which checks it and reads its ROIs back with `cartoagent bookmark read`.
Nothing of this asks for your approval, because nothing is saved online. Bookmark files are meant for the test site
for now (`--site` or `CARTOAGENT_LITE_CARTOSCOPE_SITE` changes it). On that site a file does not bring back a
rotation or a flip of the map, and a file whose Dataset was changed by hand opens without a warning, so the agent
checks any file that came from elsewhere before relying on it.

## Optional: reading Bookmarks without a browser

`cartoagent roi from-bookmark` can read a saved Bookmark's ROIs without opening a browser, anonymously, the way
CartoScope's own page reads it. It is off until you configure it with two values from CartoScope's deployment
(`CARTOAGENT_APPSYNC_ENDPOINT` and `CARTOAGENT_COGNITO_IDENTITY_POOL`, as environment variables or in
`~/.config/cartoagent/cartoscope.json`); `cartoagent doctor` says whether it is configured. Keep those values out
of the repository and out of Runbooks.

## When something breaks

CartoScope's page is not an API, and a new CartoScope release can break a browser step. The agent's error then
names the step and points to the compatibility notes of the `cartoscope-roi-geojson` skill (`reference/cartoagent/compat.md`), which record what was
checked on which host and date. Reads and analyses without the browser keep working.
