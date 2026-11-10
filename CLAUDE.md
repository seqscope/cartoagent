# cartoagent: instructions for Claude Code

cartoagent analyses spatial-omics Datasets deployed in the CartoScope ecosystem with the `cartoagent` CLI (punkst >
spatula > pmpoint, plus go-pmtiles) and the Claude Code skills in `skills/`. Start with `skills/cartoagent/SKILL.md`,
the glossary `CONTEXT.md` and the decisions in `docs/adr/`.

## Rules

- **Local outputs only.** Never upload or publish anything: no S3 writes, no claude.ai artifacts or docs, no gists,
  unless the user explicitly asks for that specific item. Summarize findings as local files, preferably a
  self-contained HTML report in the Runbook's `summary/`, and give the path.
  Exception: API-mode annotation (`annotate call`, `annotate run --api`, `annotate candidates --api`,
  `annotate verify --annotator api`) sends the
  annotation request to the Claude API with the user's ANTHROPIC_API_KEY; use it only when the user asked for API
  mode (`docs/adr/0004-annotation-agent-first-api-optional.md`). Never ask for the key or print it.
- **CartoScope in the browser** (`skills/cartoscope-browser/SKILL.md`, ADR 0007): only in the user's own signed-in
  browser profile; never sign in for the user, type or read credentials. Reads are free; ROI upload, rename or
  delete, burst draw and alias upload are confirmed once per batch (list the titles); every Bookmark save is approved
  on its own (title, description), always Unlisted, never Public, one save per approval; record each Bookmark URL in
  the Runbook README. Alias uploads use approved names only unless the user asks for draft names.
- **Private by default, tier stated by the user.** A new analysis is a personal Runbook
  (`runbook new <name> --personal`, `<workspace>/personal/`) or a group Runbook (`--group <repo>`,
  `<workspace>/groups/<repo>/runbooks/`), as the user says; when they did not say and the Workspace has a group
  repository, ask (exit 3). Use the folder `runbook new` prints. Create a Public Runbook (`--public`) or promote one
  only when the user says it is public. Commit a group Runbook (`runbook commit`, local) only when asked. In a
  Workspace never run `git clone`, `fetch`, `pull` or `push`: the user runs them; give the exact commands, with
  `https://github.com/...` URLs. Never commit or push the checkout unless asked.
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
  Guide, Names table, Labels store, Parameter file mean exactly what `CONTEXT.md` says. When a new term or a
  hard-to-reverse decision comes up, update `CONTEXT.md` or add an ADR in `docs/adr/`.
- **Exit code 3 means ask the user.** Show the `choices` from the JSON result and wait.
- **Bash commands must be checkable before they run.** Never start a command with `cd` (the session already runs
  in the repository root); use repository-relative or absolute paths; do not build file paths from variables or
  `$(...)`. Edit files with the Edit/Write tools or a Python script run with `.venv/bin/python`, not with `sed`,
  `awk` or `perl` scripts (read-only `sed -n 1,40p FILE` is fine). Repeat this rule in subagent prompts.

## How to work with the user

- **Ask when a decision is scientific or ambiguous** (which Dataset or Sample, which model, which region, naming,
  grouping): give the evidence and a recommendation, then wait.
- **Targeted iteration.** Change what was asked and show it. Ask before broad reruns when there is a real
  trade-off between turnaround and completeness.
- **Look at every figure you produce** (Read the PNG) before reporting it.
- **Display items** (`skills/display-items/SKILL.md`, section 10): only the images the user designates. Every
  step behind them is a cartoagent command or a saved script that calls `cartoagent.record.write`, never
  `python -c`. Run `cartoagent figures verify` before calling one reproduced or sharing it, Read any
  `<name>.differences.png`, and never accept a difference silently; edit only `item.json`, then `figures refresh`.
- **Report honestly.** Say when something is a hypothesis, a draft or unverified. Check numbers against the source
  tables. Names of factors and clusters stay DRAFT until the user approves them; run `cartoagent names approve`
  only for the rows the user approved in their own words (`--k` with exactly those rows; `--all` only when the
  user approved every draft row), never on your own judgement.
- **Record the Runbook as you go:** key prompts verbatim in `prompts/`, each choice and its reason in the
  README's *How the prompt was handled* (there is no Decisions section),
  `cartoagent runbook transcript <name>` at the end of a session.

## Development

- Setup: `scripts/setup.sh`. Tests: `.venv/bin/python -m pytest -q`. Docs: `make docs` (strict) must pass.
- A new command is a module in `cartoagent/commands/` with `register(subparsers)`; its argparse help strings are
  the CLI reference. Commands return a dict and print with `cli.echo()`; raise `errors.*` for exit codes 3–5.
- A new subcommand of a group (plot, roi, de, draw, annotate) is one file in `cartoagent/commands/_<group>/` with
  `register(sub)`; do not edit the group module (`docs/reference/cli-contract.md`, Subcommand plugins).
- A threshold tuned on one dataset has no code default (`docs/adr/0006-parameter-files.md`): it comes from a flag
  whose help says where such values came from, or from a Parameter file (`--params`), read through
  `cartoagent.params`; when neither gives it the command exits 4. No dataset values ship in the package.
- Statistical tests written in Python live in `cartoagent/stats.py` only (`docs/adr/0002-four-tools-punkst-first.md`).
- Tests that call the Anthropic API carry the `llm` marker and run only with `ANTHROPIC_API_KEY` and
  `CARTOAGENT_LLM_TESTS=1`; tests that drive a browser carry the `browser` marker and are opt-in.
- The CartoScope browser modules (`cartoagent/js/`) are tested with node 18+ (`node --test`, no npm packages);
  `tests/test_js.py` skips them when node is absent, so CI should install node.
- Code ported from carto-ops, carto-ops-custom, miniagent or cartloader gets a row in `PROVENANCE.tsv`.
- After adding, renaming or removing a skill run `scripts/link-skills.sh`.
- `tests/test_cli_parity.py` guards every command's options (miniagent's kept options, the port plan's, and a
  baseline of every option in `--help`). To drop or rename an option on purpose, remove it from its table there;
  after adding commands, refresh the baseline with `.venv/bin/python tests/test_cli_parity.py`.
