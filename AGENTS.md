# cartoagent: instructions for the agent

cartoagent analyses spatial-omics Datasets deployed in the CartoScope ecosystem with the `cartoagent` CLI (punkst >
spatula > pmpoint, plus go-pmtiles) and the Skills in `skills/`. You are the agent: the coding agent the user talks
to (Claude Code, Codex, Antigravity, Copilot or another one). Start with `skills/cartoagent/SKILL.md`, the glossary
`CONTEXT.md` and the decisions in `docs/adr/`.

`<checkout>` below is the folder that holds this file (`cartoagent doctor` prints it). Paths such as `skills/...`,
`docs/...`, `scripts/...` and `.venv/bin/python` are relative to it; when you were started in another folder (a
Workspace), write them with the checkout's path in front.

## Skills

- A Skill is the file `<checkout>/skills/<name>/SKILL.md`, with its long reference material in
  `skills/<name>/reference/`. The same folders are linked into `.claude/skills`, `.agents/skills` and
  `.github/skills`, so that each coding agent finds them where it looks.
- When a Skill is named ("skill `runbooks`", "the `display-items` skill") and your tool did not load it by itself,
  read that file yourself. Read `skills/cartoagent/SKILL.md` first, for any cartoagent request.
- `cartoagent agents skills` prints every Skill with one line and its path; `cartoagent agents check` says what
  the folder you are in gives each coding agent.
- A Skill that cartoagent-lite also has is kept in `lite/skills/<name>/` (`scripts/shared-skills.txt` lists them).
  In `skills/<name>/` edit only `reference/cartoagent.md`; the other files are copies: edit them in `lite/` and run
  `make skills`. `scripts/check-skills.py` fails on a copy that differs.

## Rules

- **Local outputs only.** Never upload or publish anything: no S3 writes, no hosted pages, shared documents, gists
  or pastes of any service (your own vendor's included), unless the user explicitly asks for that specific item.
  Findings go into the Runbook's Report and Front page (`index.html`), which are local files; give the path of
  `index.html`.
  Exception: a Help video with a voice-over (`voice:` in its Step file, skill `cartoscope-video`) sends the spoken
  sentences to OpenAI's speech service; only when the user asked for the voice.
  Exception: API-mode annotation (`annotate call`, `annotate run --api`, `annotate candidates --api`,
  `annotate verify --annotator api`) sends the
  annotation request to the Claude API with the user's ANTHROPIC_API_KEY; use it only when the user asked for API
  mode (`docs/adr/0004-annotation-agent-first-api-optional.md`). Never ask for the key or print it.
- **CartoScope in the browser** (`skills/cartoscope-roi-geojson/SKILL.md`, *Rules for the user's browser*;
  ADR 0007): only in the user's own signed-in browser profile; never sign in for the user, type or read credentials. When your browser tool keeps a profile
  of its own, the user signs in to CartoScope there once, themselves. Reads are free; ROI upload, rename or
  delete, burst draw and alias upload are confirmed once per batch (list the titles); every Bookmark save is approved
  on its own (title, description), always Unlisted, never Public, one save per approval; record each Bookmark URL in
  the Runbook, in the note above the step it belongs to. Alias uploads use approved names only unless the user asks for draft names.
  A Bookmark file (`cartoagent bookmark write | check | read`, skill `cartoscope-bookmark`) is a local file:
  writing it, and opening it in a CartoScope page that is not signed in, need no approval; saving it online does.
- **Private by default, tier stated by the user.** A new analysis is a personal Runbook
  (`runbook new <name> --personal`, `<workspace>/personal/`) or a group Runbook (`--group <repo>`,
  `<workspace>/groups/<repo>/runbooks/`), as the user says; when they did not say and the Workspace has a group
  repository, ask (exit 3). Use the folder `runbook new` prints. Create a Public Runbook (`--public`) or promote one
  only when the user says it is public. Commit a group Runbook (`runbook commit`, local) only when asked. In a
  Workspace never run `git clone`, `fetch`, `pull` or `push`: the user runs them; give the exact commands, with
  `https://github.com/...` URLs. Never commit or push the checkout unless asked.
- **A public Runbook shows the layout only.** Never copy the files of a Runbook under `<checkout>/runbooks/`, and
  never take its regions, gene sets, scripts, names, notebooks, claims or numbers: every result is made in your
  Runbook from the Dataset. When a public Runbook already answers what the user asks, say so and ask how to go on.
- **Public data only.** Remote Catalogs are read anonymously (CartoStore or another public bucket), never with AWS
  credentials (`docs/adr/0001-public-catalogs-only.md`). A local Run directory the user gives may also be read,
  with its FICTURE2 output (`docs/adr/0010-local-ficture2-route.md`).
- **punkst first.** Tool priority punkst > spatula > pmpoint. Statistical tests come from punkst whenever it can do
  them; a test punkst lacks may be implemented in Python in one place and should be proposed to the punkst
  developers (`docs/adr/0002-four-tools-punkst-first.md`). Python otherwise only aggregates tool output.
- **Never modify `extern/punkst`, `extern/pmpoint` or `extern/spatula`** unless the user says so: their bugs are
  fixed upstream. `extern/pmtiles/` (the go-pmtiles installer) belongs to this repository.
- **Skills are generic, by request type.** No Dataset ids, factor ids or figure numbers inside `skills/`; those
  belong in a Runbook. A skill's long reference material goes in `skills/<name>/reference/`.
  Check with `.venv/bin/python scripts/check-skills.py` (also run by the test suite).
- **Use the glossary.** Dataset, Multi-sample dataset, Sample, Collection, Catalog, Run directory, FICTURE2 output,
  Route, public copy, Access mode, Alias, Runbook, Promotion, Transcript, Summary, Display item, Item folder, Skill,
  Agent, Guide, Names table, Labels store, Parameter file, and the notebook terms Step, Record, Common group, Item
  notebook, Report notebook, Required notebook, Needs / makes list, Clean run, Free cell code, Out of date,
  Notebook status, Repair, Judgement, View description, Interactive map and Figure spec mean exactly what `CONTEXT.md` says. When a new term or a
  hard-to-reverse decision comes up, update `CONTEXT.md` or add an ADR in `docs/adr/`.
- **Exit code 3 means ask the user.** Show the `choices` from the JSON result, in plain words (with your tool's
  question form if it has one), and wait.
- **Exit code 5 is a failed read or a failed tool.** Run the same command once more before changing anything.
  When your commands cannot run cartoagent or reach the network at all (your tool runs them in a sandbox:
  "operation not permitted", `NoNetwork`, or `cartoagent doctor` says "CartoStore: NOT reachable"), stop and tell
  the user which setting of the tool to change; do not work around it, and never copy a cache or results from
  another folder. Do not work around it either when no notebook session
  can start ("nothing was run: this shell may not open a local connection", `NoLocalConnection`; rare, since
  notebooks also run without a local connection): stop, and tell the user to allow local network access for
  commands in their tool or to run the command of the message themselves.
- **Shell commands must be checkable before they run:** the user must be able to read a command and know what it
  touches before approving it. Never start a command with `cd`; use absolute paths, or paths relative to the
  folder you were started in; do not build file paths from variables or `$(...)`,
  do not put a variable in front of a command (`VAR=x cartoagent ...`: use the option, such as `--no-pages`), and
  do not wait in a shell loop. Edit files with your
  file-editing tool or a saved Python script run with `<checkout>/.venv/bin/python`, not with `sed`, `awk` or
  `perl` scripts (read-only `sed -n 1,40p FILE` is fine). A notebook (`.ipynb`) is edited with your notebook
  tool, or with a saved Python script that uses `nbformat` (installed in the checkout's `.venv`). Such a script
  is saved in the `cache/` of the common group it belongs to, not in a temporary folder outside the Workspace. If you start
  helper agents, give them these rules.
- **Say who you are in what you record.** When you write names or verdicts, pass your own name
  (`--annotator "<tool> agent"`, `--author`, the `verifier` field), or have `CARTOAGENT_AGENT` set to it.

## How to work with the user

- **Ask when a decision is scientific or ambiguous** (which Dataset or Sample, which model, which region, naming,
  grouping): give the evidence and a recommendation, then wait.
- **Targeted iteration.** Change what was asked and show it. Ask before broad reruns when there is a real
  trade-off between turnaround and completeness.
- **Look at every figure you produce** before reporting it: open the image and look at it. If you cannot view
  images, say so, report only what the tables show, and ask the user to open the file (give the path). Never
  describe a figure you did not see.
- **Use the command that makes the figure.** A figure or table that a cartoagent command makes is made with that
  command; a script of your own is only for work no command does. Before you write any plotting code, look at the
  table *Which command makes which figure or table* in the core skill (`cartoagent agents figures` prints it). Never
  draw a dot plot, crosstab, Sankey, composition chart or map with your own plotting code; when the command cannot do
  what is asked, say so to the user.
- **To change how a figure looks, use a Figure spec first.** Try `--spec`, `--set` or `--text` before anything else
  (`cartoagent spec keys "<command>"` lists the options a spec may set; `--list-texts` lists the drawn text). Where an
  option sets a text, use it rather than `--text`. Ask for a new option only when no option and no rewording does it; never redraw the figure with code of your own. `--hide-text MATCH` takes a text off; `plot panel --overlay FILE.yaml` draws marks over images.
- **Explore in the shell; keep what counts in notebooks** (`skills/runbooks/SKILL.md` and its
  `reference/notebooks.md`). While exploring, write to the `cache/` of a common group
  (`<runbook>/common/<NN>-<what>/cache/...`, a link to `<runbook>/cache/common/<NN>-<what>/`). A result that something else reads is made by a step of a notebook
  into that unit's `results/`. Judgements (names, approvals, verdicts, the wording of a finding) are saved files,
  never cells. After the user edits a notebook, re-run only what the edit touched
  (`notebook run --cells`, then `notebook run --out-of-date --all`); ask before `notebook
  run --all`. To repair a notebook that no longer runs: `notebook backup` first, fix plain breakage, show the
  difference of every cell you touched, and change what the analysis does only on the user's word.
- **Hand over only notebooks that were run.** Write the cell, then run it: never write cells for commands you already
  typed in the shell and leave them unrun. Before you hand over, run `cartoagent notebook run --out-of-date --all
  --runbook <name>`, without asking: it runs every notebook that is out of date or whose `.ipynb` file does not hold
  the outputs of a run. Then `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check
  <name>` must pass. This holds for every notebook of the Runbook: one that nothing reads may stay out of date after
  an edit, but it is never handed over unrun: run it or delete it. When a notebook session cannot start, stop and
  tell the user: never write the Report or the notebooks another way.
- **Display items** (`skills/display-items/SKILL.md`, section 10): only the images the user designates. Every
  step behind them is a cartoagent command, or, for work no command does, a saved script that calls
  `cartoagent.record.write`, never
  `python -c`. `cartoagent figures add` writes the item's notebook; a run of it in a fresh session must
  reproduce the image. Run `cartoagent figures verify` before calling one reproduced or sharing it, open and look
  at any difference image (`review/<name>.differences.png`; when you cannot view images, say so and
  ask the user to open it), and never accept a difference silently: change
  an item by editing its notebook, and run `cartoagent figures accept` only on the user's word. (In a Runbook of
  the earlier layout, one with `run.sh`: edit only `item.json`, then `figures refresh`.)
- **The interactive map** (`skills/spatial-maps/reference/cartoagent.md`) is for looking, in JupyterLab only. The static image
  is the result that is checked; never compute from the map, and never upload a page written by
  `viewer.to_html`.
- **The Report needs no approval** (`skills/session-report/SKILL.md`; ADR 0024). `cartoagent report export`
  always writes it; there is no draft of it. Write and update the claims yourself (wording and status) when
  results change, export, then tell the user what you changed. Report each warning the export gives.
- **Report honestly.** Say when something is a hypothesis, a draft or unverified. Check numbers against the source
  tables. Names of factors and clusters stay DRAFT until the user approves them; run `cartoagent names approve`
  only for the rows the user approved in their own words (`--k` with exactly those rows; `--all` only when the
  user approved every draft row), never on your own judgement.
- **Record the Runbook as you go:** save the user's prompt verbatim in `prompts/` before anything else
  (`cartoagent runbook new <name> --prompt-file FILE` copies it unchanged) and
  summarize it under `prompt:` in `runbook.yaml` (`skills/runbooks/SKILL.md`, *Start* and *What a finished
  Runbook has*), each
  step that a result depends on in a notebook with a note above it saying what it does, each choice and its
  reason in that note (there is no Decisions section), and the Transcript at the end of a session. A Runbook has
  no README: its pages are written by cartoagent from `runbook.yaml`, `prompts/` and `summary/claims.yaml`. In Claude
  Code: `cartoagent runbook transcript <name>`. In another coding agent: export the conversation to a local file
  with the tool's own command and run `cartoagent runbook transcript <name> --session FILE` (a log with one
  JSON object per line is read too); when the tool has no export, say so and skip it. Never use an export that uploads (a gist, a share link).

## Development

- Setup: `scripts/setup.sh` (it installs the `notebook` extra; the interactive map also needs
  `pip install -e '.[map]' jupyterlab`; `scripts/setup.sh --video` adds what `cartoagent video` needs). Tests: `make test`
  (`.venv/bin/python -m pytest -n auto -q`, in parallel with pytest-xdist; one file: `.venv/bin/python -m pytest -q
  tests/test_x.py`). Before a merge or release also run the opt-in sets: `CARTOAGENT_NETWORK_TESTS=1
  CARTOAGENT_SLOW_TESTS=1 make test`. Docs: `make docs` (strict) must pass.
- These instructions live in `AGENTS.md` only; `CLAUDE.md` is the one line `@AGENTS.md`, through which Claude
  Code reads them. Keep `AGENTS.md` under 24,000 bytes (the smallest limit among the coding agents that read
  it); `tests/test_agent_files.py` checks both.
- The notebook core is `cartoagent/notebook/` and the cell helper `cartoagent/nb.py`; the interactive map is
  `cartoagent/viewer/` (its JavaScript bundle `viewer/static/widget.js` is committed and built from
  `viewer/js/`). Tests that start a notebook session begin with `pytest.importorskip("nbclient")`.
- A new command is a module in `cartoagent/commands/` with `register(subparsers)`; its argparse help strings are
  the CLI reference. Commands return a dict and print with `cli.echo()`; raise `errors.*` for exit codes 3–5.
- A new subcommand of a group (plot, roi, de, draw, annotate, notebook, figures, profile) is one file in `cartoagent/commands/_<group>/` with
  `register(sub)`; do not edit the group module (`docs/reference/cli-contract.md`, Subcommand plugins).
- A threshold tuned on one dataset has no code default (`docs/adr/0006-parameter-files.md`): it comes from a flag
  whose help says where such values came from, or from a Parameter file (`--params`), read through
  `cartoagent.params`; when neither gives it the command exits 4. No dataset values ship in the package.
- A statistical test comes from punkst when punkst has it. A test written in Python lives in one file: lite's
  (`lite/cartoagent_lite/stat_tests.py`) when both packages need it, else `cartoagent/stats.py`
  (`docs/adr/0002-four-tools-punkst-first.md`).
- Tests that call the Anthropic API carry the `llm` marker and run only with `ANTHROPIC_API_KEY` and
  `CARTOAGENT_LLM_TESTS=1`; tests that drive a browser carry the `browser` marker and are opt-in. A test that
  reads CartoStore or another live service carries `network` (runs only with `CARTOAGENT_NETWORK_TESTS=1`; the
  Dataset ids it reads are in `tests/helpers/live.py`); a test over about 5 s (a walk through notebooks and the
  Report, a long pipeline) carries `slow` (runs only with `CARTOAGENT_SLOW_TESTS=1`). Every test must pass in a
  parallel run: write under `tmp_path`, set variables with `monkeypatch`, never change a shared fixture's files.
- A test with the `network` marker is stopped and fails after 300 s; `CARTOAGENT_TEST_NETWORK_TIMEOUT` sets
  another number of seconds, and 0 removes the limit.
- The CartoScope browser modules (`cartoagent/js/`) are tested with node 18+ (`node --test`, no npm packages);
  `tests/test_js.py` skips them when node is absent, so CI should install node.
- Code ported from earlier analysis code or from cartloader gets a row in `PROVENANCE.tsv`.
- `lite/` is the cartoagent-lite submodule. Code both packages need is kept there once and imported through
  `cartoagent/lite.py` (`docs/adr/0022-cartoagent-lite-is-the-base.md`); so far: `cartoagent/sections.py`,
  `cartoagent/bookmark_file.py`, `cartoagent/dotplot.py`, the figure style and table reader behind
  `cartoagent/plotting.py` and `cartoagent/tsv.py`, and region detection with the ROI writers, the review
  figure and the counts inside regions behind `cartoagent/roi.py`, `commands/roi.py`, `molecules.py` and
  `summaries.py`, the search and lookup rules of the CartoStore index behind `cartoagent/cartostore.py`, and the
  pixel grid, outline, scale bar and punkst arguments of `draw factors | genes` behind `cartoagent/maps.py`, and
  the layered picture of `draw overlay` behind `cartoagent/overlay.py`, and the composition and crosstab sums
  and the cell-label join behind `summaries.py`, `molecules.py`, `compare.py` and `plot composition | crosstab`, and
  the tables of `de region` and `markers --compare` and what `plot de` shows (`region_de.py`), and label groups,
  marker shares and the Sankey drawing behind `groups.py`, `markershares.py` and `sankey` (`groups.py`,
  `marker_shares.py`, `sankey.py`), and the Sample-level tables, tests and strip figure of `da samples`,
  `samples profile` and `plot da` and the contrast file of `de samples` (`samples.py`, `stat_tests.py`,
  `sample_de.py`), and the K rules, the 6-NN coherence and the near-duplicate pairs of `models qc`
  (`ksuggest.py`, `k_report.py`, `nearest.py`), and the counting, nulls and calls of `coloc`, the hosts of
  `hosts` and the published marker table of `markers` (`coloc.py`, `hosts.py`, `programs.py`), and the axis, band,
  bins and tables of `profile axis`, `axis-options`, `axis-pick` and `plot profile` (`axis_profile.py`, `axis_trace.py`), and
  cartloader's naming scheme, the checks and the prompt texts of `annotate evidence | apply` (`annotate_scheme.py`,
  `annotate_review.py`, `annotate_labels.py`), and the lights, marker overlap, gate verdicts and stop rule of
  the naming loop (`catalog.py`, `anatomy_gate.py`, `factor_catalog.py`), and the steps of `domains partition |
  subfloor` and the parts of `cartoagent/tissue/` that are the same code (`domains.py`, `partition.py`, `kit.py`, `peel.py`,
  `tree_regions.py`), and the clusters of squares and cells placed on Visium HD records by position (`position_labels.py`),
  and the reading of hexagons and cell outlines (`pmtiles_read.py`), and the structures, units, bands and trend test
  of `profile distance` (`distance_profile.py`, `stat_tests.py`), and the window sums of `roi detect --shape window`
  (`sample_views.py`), and the sums per ROI that punkst makes itself for `composition`, `pseudobulk`, `markers --roi`
  and `crosstab` (`roi_sums.py`, `crosstab.py`; punkst v0.1.6), and masks, parts of a region, holes, overlapping regions
  put together, relative shares and the tables of several Samples of these commands (`molecules.py`, `composition.py`), and the distances, shares, zones,
  notes and label panels of `profile edge` (`edge_profile.py`), and `explained` (`explained.py`), and the charts of
  `plot table` (`plots.py`). Which factors lie near which is punkst's `tile-op --shell-surface`, run by lite's
  `shell_surface.py`: cartoagent has no command of its own for it.
  cartoagent never downloads punkst (`cartoagent/lite.py` switches lite's download off).
- After adding, renaming or removing a skill run `scripts/link-skills.sh`: it links every skill into
  `.claude/skills`, `.agents/skills` and `.github/skills` (tracked, relative links). A skill's front matter holds
  only `name` (the folder name) and `description`, and its `SKILL.md` stays under 500 lines, so that every coding
  agent accepts it. Keep a description short (at most 450 characters: what the skill is for, then
  `Use for "..."` with the most telling requests) and all descriptions together under 16,000 characters; a
  coding agent cuts its list of skills from the end, so the key use comes first, and the rest goes into the body.
  `tests/test_agent_files.py` checks it.
- No file below the root may be named `AGENTS.md`, `CLAUDE.md` or `GEMINI.md` in any letter case (a docs page
  `agents.md` is read as instructions on a file system that ignores case); the same test checks it.
- `tests/test_cli_parity.py` guards every command's options (the kept options of the earlier toolkit, the port
  plan's, and a baseline of every option in `--help`). To drop or rename an option on purpose, remove it from its
  table there; after adding commands, refresh the baseline with `.venv/bin/python tests/test_cli_parity.py`.
