---
name: runbooks
description: >
  Start, record, check and promote cartoagent Runbooks: one worked analysis of named Datasets, kept private by
  default, personal (a Workspace's personal/) or group (a group repository cloned into its groups/) as the user
  says, shared with the group and copied into the public repository only when the user asks. Use when beginning a
  new analysis, choosing personal or group, sharing with a group, committing a group Runbook (the user pushes), saving
  prompts, writing the README, exporting the session transcript, writing the Summary, checking sizes and paths,
  keeping display items (items/) tracked and verified, or promoting to public. Trigger phrases: "new
  runbook", "start an analysis", "record this", "save the prompt", "export the transcript", "make this public",
  "promote", "is this ready to share", "private or public".
---

# Runbooks

A Runbook is one worked analysis of named Datasets. Its `README.md` is also its docs page: it explains how a
prompt was handled and what it produced. Layout and tracking rules: `docs/concepts/private-public.md`; the README
sections in detail: `docs/guides/writing-runbooks.md`.

```text
README.md  runbook.yaml  run.sh     record (tracked)
prompts/   transcripts/             record (tracked; transcripts public only with consent)
summary/                            the Summary: report.html + the images/tables the README shows (tracked)
figures.yaml  items/<name>/         the figures manifest with its list of display items, one folder per item (tracked;
                                    items/*/rebuilt/ is not)
results/                            everything run.sh writes (never tracked)
```

The `summary:` key of `runbook.yaml` is a one-line description of the analysis (the docs list of Runbooks shows it), not the
Summary: the Summary is the `summary/` folder.

## Start

1. **Pick a name** for the question, 3–64 lowercase letters, digits and hyphens: `kidney-igan-glomeruli`, not
   `analysis1`.
2. **The tier is the user's to state.** Personal (this machine only), group (a group repository, shared when
   committed, then pushed by the user) or public:
   ```bash
   cartoagent runbook new <name> --personal --title "<title>" --dataset <alias>=<CartoStore id or Catalog URL>
   cartoagent runbook new <name> --group <repo> ...       # "a group Runbook in <repo>"
   ```
   - The user named the tier ("personal", "group Runbook in cartoagent-seqscope"): pass that flag.
   - The user did not say: run it without a flag. With no group repository attached it makes a personal Runbook
     and prints a note; **tell the user** it is personal and how to make it a group Runbook later
     (the user clones the group repository: `git clone https://github.com/<org>/<repository>.git
     groups/<repository>`; then `runbook share <name> --group <repo>`). With a group repository attached it
     exits 3 with the choices (`--personal`, `--group <repo>`): ask the user, then run again with their choice.
   - The user names a group that is not in the Workspace: give them the `git clone https://...` command to run;
     never clone it yourself.
   - It prints the Runbook's folder: that is `<runbook>` in every command.
   - No Workspace (exit 4): ask the user to run `cartoagent workspace init <folder>` and restart Claude Code there.
   - The user says the analysis is public from the start: `--public`.
3. **Save the prompt verbatim** as `prompts/<date>-<topic>.md`, and put it in the README's *Prompt* section
   (dated, when there are several).
4. **Local data** (a Run directory or a local Catalog the user names): edit the Alias in `runbook.yaml` with the
   Edit tool so it holds both places (`runbook new --dataset` writes only a single reference):
   ```yaml
   datasets:
     <alias>:
       local: <path relative to the Runbook folder>
       public: <CartoStore id or Catalog URL of the public copy>   # ref: is a synonym
   ```
   Commands use `local:` where it exists on this machine and `public:` otherwise (with a warning), so `run.sh`
   reruns anywhere. Ask the user for the public reference when you do not know it; an Alias with only `local:`
   works in a Private Runbook (`runbook check` warns) but cannot be promoted. Details: skill `find-datasets`,
   `reference/local-runs.md`.

## During the analysis

- **Write outputs under `results/`:** `-o <runbook>/results/<prefix>`.
- **Write *How the prompt was handled* as you go.** It is the main part of the README, a narrative for a reader,
  not a command log: how you interpreted the question, which Datasets and models you used and why, what you
  measured and why, how the parts fit together, what you checked. Describe each scientific choice (which region,
  which model) where it was made, with who made it and why; quote the user when you can. There is no Decisions
  section.
- **Keep the *Reproduce* section in step:** a table (part of the prompt -> skill -> command(s) -> outputs), then
  the commands in order, each with one line saying what it does.
- **Keep `run.sh` in step** with the commands that produced the current results, so a fresh checkout can rerun
  it. It must start from Aliases that reach a Catalog (`public:`), not from local-only files.
- **Say the route.** On a Run directory most molecule commands read the FICTURE2 output (`--source auto`); each
  `.provenance.json` records the route. In the *Reproduce* table mark a result **local-only** when only the fic
  route makes it (a further decode Layer `<m>-<decode>`, `de samples --method pois` on the run's hexagons,
  `sc mex` from the run's cell table) and say that `--source pmtiles` gives the public numbers.
- **Copy into `summary/` only what the README shows** (figures, small tables, `report.html`). Copy figures as
  lossless WebP, `cartoagent report image results/<figure>.png summary/x.webp` (every pixel kept, about half the
  size of the PNG), and link them relatively: `![…](summary/x.webp)`.
- **Display items.** An image the user keeps as a result (a Summary image, a figure for a paper) becomes a
  display item that anyone in the group can rebuild without an agent: `cartoagent figures add
  <runbook>/results/<image>.png --runbook <name>`, then `cartoagent figures verify --runbook <name>` (skill
  `display-items`, section 10). Its folder `items/<name>/` is tracked with the Runbook. Every step behind such
  an image is a cartoagent command or a saved script in `scripts/` that calls `cartoagent.record.write`; never
  `python -c`. Designate only the images the user names; offer it for the Summary's images.
- **Write *Results*:** each finding marked confirmed, hypothesis or draft, with its numbers and the `summary/`
  figure or table that shows it, then a direct answer to each question of the prompt. If there is no clear
  answer, say so and give the numbers. Names stay DRAFT until the user approves them.
- **Put the answer in brief** in the paragraph under the title.

## End of a session or round

```bash
cartoagent runbook transcript <name>              # the user's messages from the latest session
cartoagent runbook transcript <name> --replies    # with the agent's replies
cartoagent runbook check <name>                   # structure, README sections, sizes (10 MB warns, 100 MB fails)
```

`runbook check` also warns about each display item that is not verified (`items/: display item <item>: not
checked yet ...`, or how many pixels its rebuild differs by). These warnings never block: run `cartoagent figures
verify --runbook <name>`, Read any `<item>.differences.png`, and tell the user each item's state.

Then, for a group Runbook, offer to commit it; run it only when the user says so:

```bash
cartoagent runbook commit <name> -m "<name>: round N"   # checks first; a local commit of this Runbook only
```

It prints the `git push` command: give it to the user, who pushes. Never run `git push`, `pull`, `fetch` or `clone`
yourself.

A personal Runbook is never committed by cartoagent (the user tracks `personal/` if they wish). When the user asks
to share it with the group: `cartoagent runbook share <name> --group <repo>`, then `runbook commit` on request.
`cartoagent repo list` shows what is uncommitted or not pushed, and the commands the user runs to pull the other
members' work (`git -C groups/<repo> pull --ff-only`) and to push.

## Promotion (only when the user asks)

1. **Preview the public checks:**
   ```bash
   cartoagent runbook check <name> --public
   ```
   Fix every error. Fix each machine path (`/Users/…`) or reference to a personal or group folder in the README, `run.sh` or
   `summary/`. Replace any local Dataset path with a CartoStore id or public URL, or keep it as the `local:` of an
   Alias that also has `public:` (relative to the Runbook folder; an absolute `local:` is an error under the public
   rules). An Alias with only `local:` is refused.
2. **Ask about transcripts:** "Should the transcripts become public too?" Transcript warnings list machine paths
   and remind the user to look for unpublished results.
3. **Promote:**
   ```bash
   cartoagent runbook promote <name> --transcripts      # or --no-transcripts
   ```
   It exits 3 under `--json` if neither flag is given. Add `--remove-private` only if the user wants the
   private copy removed.
4. **Report what was copied.** Remind the user it is uncommitted: review with `git status` and `git diff`, then
   commit. The docs site shows the new page after `make docs`. The result lists `local_aliases` and
   `fic_route_outputs` (results whose provenance records the fic route): check that the README marks each of those
   local-only, and tell the user which they are. It also lists `items`, each display item with its state
   (`items/` is copied, `items/*/rebuilt/` is not): name every item that is not verified. Better: run
   `cartoagent figures verify --runbook <name>` before promoting, so that every item arrives verified.

## Don'ts

- Don't put Dataset-specific facts into `skills/`; they belong in the Runbook.
- Don't move results or data into tracked folders to make the Summary complete. Regenerate them with `run.sh`.
- Don't create a Public Runbook, promote or commit without the user's explicit request; never clone, pull or push.
