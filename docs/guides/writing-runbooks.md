# Writing a runbook

A Runbook records one worked analysis so that anyone can reproduce it and, once public, learn from it. Its
`README.md` *is* the docs page. The page explains how a prompt was handled and what it produced. It is not a
command log, although it also lists the commands.

## Create

```bash
cartoagent runbook new kidney-glomeruli --personal \
    --title "Glomeruli in a kidney Dataset" \
    --dataset kidney=xenium-human-kidney-igan-bull2024-20260516
```

Run in a Workspace, this creates `personal/kidney-glomeruli/` from the template (`--group <repo>` instead:
`groups/<repo>/runbooks/kidney-glomeruli/`):

```text
README.md        answer · Prompt · How the prompt was handled · Results · Reproduce · Open questions
runbook.yaml     name, title, summary (a one-paragraph description), status, created, datasets (Alias -> id or URL), skills
run.sh           runs the Reproduce steps and rebuilds results/ (untracked); keep it runnable from a fresh checkout
prompts/         the prompts, verbatim (dated files, e.g. 2026-11-03-question.md)
transcripts/     cartoagent runbook transcript <name> [--replies]
summary/         report.html + the few images (WebP) and TSV files the README shows
results/         everything run.sh writes (never tracked)
```

Two more parts appear once you keep figures as results: `figures.yaml`, the figures manifest with its list of
display items, and `items/<name>/`, one tracked folder per display item that rebuilds that one image without an
agent ([Reproducible display items](reproducible-display-items.md)).

Use `--public` only when you have decided the analysis is public from the start.

### `runbook.yaml` Datasets and context

`datasets:` maps an Alias to a Dataset reference. An Alias can also be a mapping that carries the Dataset's
Expansion factor and a Sample sheet; `organism:` and `tissue:` give context by `<alias>` or `<alias>/<sample>`:

```yaml
datasets:
  kidney: xenium-human-kidney-igan-bull2024-20260516          # Alias -> reference
  brain:
    ref: <Multi-sample dataset id>                           # the reference
    expansion: 1                                             # Expansion factor (overrides cartoagent's table)
    samples:                                                 # Sample sheet: what you concluded, with its basis
      s1: {region: hippocampus, patient: m1, basis: "Sample name; user, 2026-11-04"}
organism: {kidney: human}
tissue: {kidney: kidney, brain/s1: hippocampus}
```

`expansion:` and `samples:` may instead be top-level maps keyed by Alias (not both places for one Alias). A
Sample sheet's keys must be Samples of the Dataset, and its values are never presented as Catalog facts. A key
repeated in one mapping of `runbook.yaml` is an error (exit 4 for every command that reads the Runbook, and an
error in `runbook check`), and so is an Alias with no reference.

**Local data.** An Alias for a Run directory or Catalog on your machine takes two keys:

```yaml
datasets:
  kidney:
    local: ../../data/kidney-run                             # relative to the Runbook folder, or ~/...
    public: xenium-human-kidney-igan-bull2024-20260516       # its public copy (ref: is a synonym)
```

Commands use `local:` when that path exists on this machine and `public:` otherwise, with a warning, so `run.sh` also
runs where the local data is absent. `public:` also names the public copy that CartoScope shows. An Alias with only
`local:` is a warning in a private Runbook and an error under the public rules; under those rules `local:` must be
relative or start with `~`. Promotion needs `public:` for every Alias with `local:`
([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

## The README, section by section

The sections come in this order. `cartoagent runbook check` fails when one of Prompt, How the prompt was handled,
Results or Reproduce is missing. It warns when Open questions or the answer paragraph is missing, when the
sections are out of order, and when the README has a Decisions section. It also warns when the answer
paragraph or a required section is empty or still holds the template text, so a fresh README from
`cartoagent runbook new` passes with warnings until you fill it in.

### Title and answer

Under the title, one paragraph: what was asked, and the answer in brief. A reader who stops here should know
the outcome.

### Prompt

The user's prompt, verbatim. When the analysis took several prompts, give each one with its date. Save the same
text in `prompts/`.

### How the prompt was handled

This is the main part of the page. Write it for a reader who wants to understand the analysis, not to rerun it:

- how the question was interpreted, and what it was split into;
- which Datasets, Samples and models were used, and why;
- what was measured, and why that measure answers the question;
- how the parts fit together;
- what was checked along the way (coverage, sanity checks, figures looked at).

Describe each scientific choice (which region, which model, which threshold) where it was made, with the reason.
There is no separate Decisions section.

### Results

The findings that answer the prompt. For each one:

- mark it **confirmed**, **hypothesis** or **draft** (names stay DRAFT until the user approves them);
- give its key numbers;
- show the figure or table in `summary/` that supports it.

End with a direct answer to each question of the prompt. If there is no clear answer, say so and give the
numbers that show why.

Copy figures into `summary/` as lossless WebP
(`cartoagent report image results/glom.overview.png summary/glomeruli.webp`: every pixel kept, usually 40-60%
smaller than the PNG) and link them relatively: `![Glomeruli](summary/glomeruli.webp)`. The docs build copies
`summary/` next to the page.

### Reproduce

First a table that decomposes the prompt into operations:

| Part of the prompt | Skill | Command(s) | Outputs |
|---|---|---|---|
| find the glomeruli | define-regions | `cartoagent roi detect ...` | `results/glom.geojson` |

Then the commands in order, each with one line saying what it does. `run.sh` runs the same commands, so
`bash run.sh` rebuilds `results/`.

When a Dataset is a local Run directory, mark each output that only its FICTURE2 output can make as *local-only*
(the run's further decodes, hexagon units reused by `de samples --method pois|nb` or `fit prep`, `sc mex` from the
run's cell × gene table). Elsewhere `run.sh` falls back to the public Catalog, and `--source pmtiles` gives the
public numbers. `runbook promote` lists the outputs whose provenance records the fic route.

### Open questions

What the analysis could not settle, and what would settle it.

## Record as you go

- **Prompts.** Save each prompt verbatim in `prompts/`.
- **Transcripts.** `cartoagent runbook transcript <name>` exports the latest Claude Code session of the current
  directory: your messages only by default, add `--replies` for the agent's replies too. Pass `--session FILE` for
  another session.
- **Choices.** Note each scientific choice and its reason in *How the prompt was handled* when it is made.

## Make `run.sh` honest

- Start from the Catalogs (CartoStore ids or URLs), never from files only you have. Local data goes through an
  Alias with `local:` and `public:`, so the public Catalog stands in elsewhere.
- Write only under `results/` (`OUT="$HERE/results"`).
- Use the same `cartoagent` commands as the Reproduce section, in the same order.

## Check, commit, promote

```bash
cartoagent figures verify --runbook kidney-glomeruli # rebuild every display item and compare with the original
cartoagent runbook check kidney-glomeruli            # structure, README sections, sizes; items not verified
cartoagent runbook check kidney-glomeruli --public   # also the public rules
cartoagent runbook commit kidney-glomeruli -m "kidney-glomeruli: round 1"   # group Runbooks: a local commit
git -C groups/<repository> push                                                # sharing it is yours to do
cartoagent runbook promote kidney-glomeruli --no-transcripts      # when you decide it is public
```

## Good runbooks

- **Answer one prompt.** An unrelated question belongs in another Runbook.
- **Explain before listing.** The reader should understand the analysis from *How the prompt was handled*
  without reading the commands.
- **Show the evidence.** Every finding cites a Summary figure or table and its numbers.
- **Make every Summary image a display item** (`cartoagent figures add`, then `figures verify`), so that a
  reader can rebuild it from `items/` alone; `cartoagent report check` warns about each one that is not.
- **Stay small.** The Summary is what a reader needs to see, not every intermediate.
