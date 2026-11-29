# cartoagent-lite is the base; cartoagent is built on it

Decided 2026-11-28. Status: steps 1 to 3 and 7 are done; the other steps are not built yet.

Two packages serve two ways of working, and one is a subset of the other.

- **cartoagent-lite** is a Claude plugin (Claude Code, Cowork, and each skill also as one uploaded folder in
  claude.ai chat). It needs no installed command. It works on Datasets deployed in CartoStore and on other
  public resources reached over https. It replaces carto-ops, which gets no more changes.
- **cartoagent** is a package that is installed, for Claude Code, Codex or Gemini on a laptop or an HPC
  server. It holds cartoagent-lite as a git submodule and adds what needs a server or a kept analysis: model
  fits and pipelines, Runbooks, notebooks, Records, Display items and Reports.

## What is decided

- **Lite is the base.** A piece both packages need is kept once, in cartoagent-lite; cartoagent imports it.
  cartoagent's own adapted copies (sections, tissue domains, ROI tools) are replaced one at a time.
  cartoagent imports lite through `cartoagent/lite.py` from `<checkout>/lite`, with no second install.
- **"Lite" means no install and no command line, not small.** Nothing is taken out of lite. The heavy work
  it holds (seed fits, the fit harness, SLURM templates, the tissue-domain pipeline) stays there, and each
  skill says in one line where it can run: anywhere, or only with a server and local data. Skills of the
  second kind are left out when skills are packed for claude.ai chat.
- **Authorship.** ChangHee Lee stays the primary author of cartoagent-lite, under the MIT licence. Code
  taken into lite from cartoagent gets a row in lite's `PROVENANCE.tsv` naming where it came from.
- **Reading data.** Both packages read PMTiles with punkst. In a hosted chat box lite tries to download the
  punkst release for the machine and run it; where no binary can be had, lite's plain Python code reads in
  its place. cartoagent has no such second way: it stops with an error when punkst is missing.
- **One skill name, one task.** A skill both packages have has one `SKILL.md`, kept in cartoagent-lite. The
  commands are in `reference/`: `reference/lite.md` (the lite scripts) and, in cartoagent's copy only,
  `reference/cartoagent.md` (the `cartoagent` commands). `SKILL.md` says: if `reference/cartoagent.md` is in
  this folder, follow it; otherwise follow `reference/lite.md`. A lite-only install has no
  `reference/cartoagent.md`, so there is nothing to choose.
- **The check in `reference/cartoagent.md`.** It opens with a check that the `cartoagent` command runs. If it
  does not, the agent stops and tells the user; it uses the lite scripts only when the user asks, because
  inside a Runbook they would leave results with no Record.
- **How cartoagent's skill folders are made.** `skills/<name>/` in cartoagent keeps its own
  `reference/cartoagent.md`; `SKILL.md` and `reference/lite.md` are copied from the submodule by a build
  step, and `scripts/check-skills.py` fails on a stale copy. Copies, not links, so that Windows and a pip
  install work. Skills only cartoagent has (runbooks, display-items, session-report) stay whole in cartoagent.
  The rule: every file under `lite/skills/<name>/` is copied to the same path under `skills/<name>/`; in that
  folder cartoagent owns only `reference/cartoagent.md` (and anything under `reference/cartoagent/`), which
  must not exist in lite. `scripts/shared-skills.txt` lists the shared skills, `scripts/build-skills.py` makes
  the copies (tracked files), and `make skills` runs it and then the check.
- **No Records in lite.** Lite writes plain result files into one results folder that can be zipped as it
  is; working files are kept apart so they are left out. Being able to make a result again is not a goal of
  lite: the chat session is the account of how it was made. The cartoagent command that calls a lite
  function writes the Record.

## Steps

1. Rename carto-ops to cartoagent-lite (`cartoops` to `cartoagent_lite`, `CARTOOPS_*` to
   `CARTOAGENT_LITE_*`), importable on its own. Done; its 39 test files pass unchanged.
2. Add cartoagent-lite to cartoagent as a submodule. Done: it is at `lite/`.
3. Carry one skill all the way through as the worked example (section-identification): one function in
   lite, cartoagent calling it, one `SKILL.md`, two commands files, the build step. Done.
4. Lite reading from PMTiles: fetch and run the punkst release, and the plain Python reader for where no
   binary can be had. Results folder and the zip of it.
5. Pack each lite skill as one folder with the code it needs, for claude.ai chat.
6. Replace cartoagent's remaining copies of lite code skill by skill.
   The marker dot plot is the first: its drawing, numbers and style are in lite; lite draws it for a deployed
   Dataset from the published tables.
7. Bookmarks as files. The CartoScope at test.cartoscope.app can download a Bookmark as a JSON file and
   upload one from its catalog page, with no account. The file form was read from the site on 2026-11-28
   (`format: cartoscope-bookmark`, `version: 1`; ROIs as GeoJSON in micrometres; links taken from
   `catalog.yaml`; unknown keys are ignored; only the time field differs between two downloads). Decided:
   - The code lives in lite and is shared by both packages. The site is test.cartoscope.app for now, with
     one setting to change it.
   - **Write.** A small settings file (YAML: the Dataset, the layers to show, the ROI files, the view) is
     turned into a Bookmark file with no browser. The file carries one key of ours that says what made it:
     the settings, the ROI files and the tool version.
   - **Check.** A Bookmark typically loads ROIs, gene layers and factor layers. A command checks a Bookmark
     file, ours or one downloaded from CartoScope, against what the Runbook provides: the same Dataset, each
     layer present in its Catalog with the links the Catalog gives, each ROI equal to an ROI file of the
     Runbook, factor names and colours as the Runbook has them. This is what "reproducible" means here.
   - **Upload and download by browser**, and reading a downloaded Bookmark into ROI GeoJSON and settings.
   - The skills that now need a signed-in account (review in CartoScope, saving a Bookmark) are reworked to
     use files.
   Known limits of the test build: rotation and flip are not restored from a file; a file whose Dataset
   was changed by hand is accepted without a warning.
   Built as `cartoagent_lite.bookmark_file` (with `cartoagent_lite.miniyaml`), called by `cartoagent
   bookmark write | check | read | script`; skill `cartoscope-bookmark` is shared. The first version refuses
   or reports, never guesses: gene groups, hidden factors, Multi-sample datasets, Datasets outside S3,
   rotation and flip, and online Bookmarks are not written.
   Live test on the test site, not signed in, 2026-11-28, with the public IgAN kidney Dataset: written files
   opened with the Dataset, the view, both kinds of background, a factor layer in the RASTER and HEX modes, a gene
   layer, ROIs (titles, colours, a hole) and given factor names and colours; a file downloaded from each restored
   session checked clean against its settings. What the site showed and what is still untested is in the limits
   section of skill `cartoscope-bookmark`.

## Open

- cartoagent is under Apache-2.0 and lite under MIT. Code moved from cartoagent into lite changes licence;
  the owners have to agree to that.
- The punkst v0.1.3 release has Linux x86_64 builds only, so on a Mac lite uses a punkst the user already
  has, or the plain Python reader.
- claude.ai chat reaches only the web hosts its user has allowed; the release download and CartoStore have
  to be among them.
