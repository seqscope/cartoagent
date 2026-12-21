# One cache directory per Runbook; what is needed to look at a Runbook is kept outside it

Decided 2026-11-27. This amends the layout of [0011](0011-notebooks-are-the-analysis.md) and
[0012](0012-notebooks-share-through-files.md) and the snapshot rule of
[0013](0013-state-is-judged-from-disk.md). The aim: a Runbook can be copied to another computer without its
working files, and its pages, notebooks and Display items can still be looked at there.

```
runbooks/<name>/
  common/<group>/   notebooks/ scripts/ results/ previews/   cache -> ../../cache/common/<group>
  items/<name>/     notebooks/ scripts/ results/ previews/   cache -> ../../cache/items/<name>   item.json  rebuild.sh
  summary/          notebooks/ scripts/ results/ previews/   cache -> ../cache/summary
  review/           the review page and the images it shows
  cache/            common/<group>/  items/<name>/  summary/   the working files of every unit
```

- **One cache directory.** The working files of every unit are kept under `<runbook>/cache/`, at the unit's own
  path (`cache/items/<name>/`). A file belongs there when a re-run makes it again and nobody needs it to look at
  a page, a notebook or a Display item. Rebuilt images that wait to be accepted, logs and the Report's working
  files stay in the cache. `<runbook>/cache` may itself be a link to another disk.
- **A link named `cache` in each unit.** A unit has three real folders (`notebooks/`, `scripts/`, `results/`)
  and a relative link `cache` that leads to its folder in the cache directory. A cell still types
  `cache/maps/a.png`, so no notebook, skill example or hash changes. cartoagent makes the link, and repairs one
  that leads nowhere, when a unit's cache is first used (a fresh clone has no links).
- **One spelling in what is recorded.** A run file, a Record and a page name a cache file at its real place,
  `cache/items/<name>/maps/a.png`, never through the link. Records written before this keep their text.
- **`review/`.** The review page, the copies of reference images, the new image of an item that waits to be
  accepted and the difference images are kept in `<runbook>/review/`, not in the cache.
- **`previews/` of a unit.** Every image a step makes in the cache gets a small copy (PNG, at most 1000 px on
  the long side) in `<unit>/previews/<notebook stem>/`, named by the image's path below the cache with `/`
  written as `--`. The saved notebook output links to the preview. Previews are written again when the step
  runs again and removed for a notebook when it is run from the top. Nothing reads them as an input; they are
  never hashed or judged.
- **What is tracked.** `cache` (the directory and the links), `review/` and `previews/` never. The rest as in
  0012.
- **What a copy to another computer leaves out.** `cache/`, the `cache` links, `backups/`, and the large
  `results/` of Common groups (the ones left out of tracking, 0012). Always copied: the `results/` of every
  Display item and of the Summary, `review/` and `previews/`. `cartoagent runbook copy-rules` writes the list of what to leave out and prints the rsync line;
  it does not depend on a commit having been made. A whole Runbook is copied with rsync or tar and that list,
  not with zip or `scp -r`, which follow the links and copy the cache twice.
- **A copy without its cache says so.** A command that needs a cache file (reviewing or accepting a rebuilt
  image, running single cells; until
  [0024](0024-no-draft-report-the-export-always-writes-the-report.md) also re-checking the Report) answers "the cache was not copied; do this on the
  computer that ran the notebooks". Status and `runbook check` give the same answers with and without the cache.
- **One layout.** An existing Runbook is moved once by a command; no re-run is needed and no hash changes.
  Until then a real folder `<unit>/cache` is left as it is and `runbook check` says in one line what to run.
- **Snapshots (0013)** still copy `notebooks/`, `scripts/` and `results/` only.

The place of the cache, the link and the recorded spelling are owned by one module
(`cartoagent/notebook/layout.py`).

## Considered Options

The reasons are the writer's summary, not the user's words.

- No links, a new form typed in cells (`nb.cache("maps/a")`): rejected; every notebook would have to be re-run
  and two layouts read for a long time.
- Leaving each unit's `cache/` in place and moving only what is looked at: not chosen; the user wants one
  directory that can be left out or put on another disk.
- A new top folder for large kept results: rejected; it changes every path into a Common group's `results/` and
  what "results" means.
- Saving only the path of a step image in the notebook output: rejected by the user; a copy without the cache
  should still show pictures, hence the previews.

## Consequences

- Windows without links is not supported (as in [0017](0017-any-coding-agent.md), links there are unexamined).
- An item that reads a Common group whose large results were left out can be looked at on the copy but not
  rebuilt there.
