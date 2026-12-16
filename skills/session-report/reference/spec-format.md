# Report spec format (the report.yaml route)

This file is for the `report.yaml` route only: a session with no Runbook, a Runbook of the earlier layout (one
with `run.sh`), and a Runbook that already had a `summary/report.yaml` before it got notebooks and has not been
changed over yet (`cartoagent report convert`). A Runbook with `summary/claims.yaml` has no spec: see
[cells-and-claims.md](cells-and-claims.md). In such a Runbook `report build` refuses (exit 4, "nothing was
written: ...") to write a page into `summary/`, also with a spec given by path: its Report is written only by
`cartoagent report export`, which runs its notebooks and checks every number against them. Never write a new
`report.yaml` into a Runbook that has notebooks: there `report init` and `report build` refuse the same way.
Start its Report with `cartoagent notebook new --report --runbook <name>`, then `cartoagent report export
--runbook <name>`.

`cartoagent report --help` lists the keys; `report init` writes a commented starter. Paths are relative to the
Runbook folder (or to `base:` / `--base`). A spec outside a Runbook must keep `base:` (`report init -o` writes
`base: "."`); without it paths resolve against the cartoagent checkout, not the spec's folder.

The example below is written for a Runbook in the notebook layout that still has its spec: tables and images
are read where their notebook made them (`common/<NN>-<what>/results/`, `items/<NN>-<name>/results/`), and a
table of such a folder is linked from the page, not copied. In a Runbook of the earlier layout the same keys
take paths under its top-level `results/`, `commands:` may name `run.sh`, and `provenance:` is
`["results/**/*.provenance.json"]`.

```yaml
title: "<the question, understandable alone>"
runbook: <name>
round: 2                          # bump each round; build diffs against the previous round
date: 2026-11-03                  # default today
summary: |                        # markdown-lite: **bold**, *italic*, `code`, [a](url), - lists
  The answer: one short paragraph of paper prose, **key phrases** bold, numbers as {{num:frac_a}}.
context: {Dataset: "<alias> (<Dataset id>), Sample <sample>", Layers: "<model>, <cm>-cell"}
numbers:
  frac_a:
    label: "<factor K> (DRAFT name) fraction in <roi>"
    tsv: common/<NN>-<what>/results/<prefix>.composition.tsv
    row: {roi: <roi>, layer: <model>, K: 9}     # column filters; must match exactly one row
    col: fraction
    format: ".1%"                 # python format spec; optional unit:, tol: (relative, default 0.005), note:
  n_rois: {label: "ROIs detected", tsv: common/<NN>-<what>/results/<prefix>.counts.tsv, row: {metric: n_rois}, col: value}
claims:
  - id: c1
    title: "<a question of the prompt answered, in the user's words>"
    status: partial               # supported | partial | not-supported | open
    statement: "... {{num:frac_a}} ... see {{item:maps}}"
    evidence: [{item: maps}, {number: frac_a, note: "why it matters"}, {path: common/<NN>-<what>/results/x.tsv}, {text: "note"}]
    interpretation: "what it means, kept apart from what was measured"
    caveats: ["coverage ...", "names are AI-generated (DRAFT)", "ROI chosen by largest area of N"]
    next: ["the analysis that would settle it"]
sections: [{title: "Background", text: "..."}]   # optional free text
items:
  - {id: maps, kind: image, title: "...", path: items/<NN>-<name>/results/<figure>.panel.png,
     pdf: items/<NN>-<name>/results/<figure>.panel.pdf, group: "<region>", caption: "..."}
  - {id: flow, kind: sankey, title: "...", spec: common/<NN>-<what>/results/<prefix>.sankey.json,
     png: common/<NN>-<what>/results/<prefix>.sankey.png}
  - {id: comp, kind: table, path: common/<NN>-<what>/results/<prefix>.composition.tsv,
     columns: [roi, K, name, fraction], max_rows: 200}
  - {id: note, kind: text, title: "...", text: "..."}
questions: [{text: "Which ROI is representative?", claim: c1}]
commands: [{title: "run every notebook", text: "cartoagent notebook run --all --runbook <name>"},
           {title: "one-off", text: "cartoagent ..."}]
provenance: ["common/*/results/**/*.provenance.json", "items/*/results/*.provenance.json"]
```

## The optional parts of the page

A spec may also hold the keys that shape the page for a reader who was not in the session: `kicker`,
`key_counts`, `source`, `introduction` (`question`, `approach`, `follows`), `terms` and `limits` at the top;
`glance`, `strength`, `figure`, `look` and `crop` in a claim (`figure:` names an item of `items:`); `prompt` and
`settles` in an entry of `questions:`. They are the same keys as in `claims.yaml`:
[cells-and-claims.md](cells-and-claims.md), *The optional parts of the page*, has the example, and the skill
says what to write in each. A spec without them builds the page it always built. On this route the page has an
introduction only when the spec gives one (there is no saved prompt to fall back on), and `report check` gives
no notes about missing parts.

## Rules the checker enforces

- Every path exists; every `{{num:}}`, `{{item:}}`, `{{claim:}}` is defined; statuses are valid.
- An optional part of the wrong shape is an error (`strength` other than solid, suggestive or exploratory; a
  `crop` that is not two numbers from 0 to 1; a claim's `figure` that is not in `items`).
- A `row:` filter matching 0 or > 1 rows is an error: add columns (e.g. `layer`, `sample`) until it is unique.
- `value:` next to `tsv:` must agree within `tol`, else error. `value:` alone is allowed but flagged unchecked.
- Typed percentages in summary, statements and questions are warnings: cite them as `{{num:}}`.
- `--strict` turns warnings into errors (use before Promotion).

## Items

- `image`: a PNG or WebP (embedded; PNGs over 100 KB as lossless WebP, scaled down to `--max-px` 2000 only when
  that makes them smaller, lossy WebP only past `--max-image-mb` 2.5; `pdf:` is linked).
  Click to enlarge; tick several to compare side by side. In a Runbook, an image that is a display item
  (`cartoagent figures add`; its `path` inside `items/<name>/`, the image it was made from, or a copy
  with the same pixels such as its WebP in `summary/`) gets a mark below it: verified with the date of the
  check, unchecked, differs or failed. `report check` warns about every other image.
- `sankey`: `spec:` the `<out>[.<roi>].sankey.json` from `cartoagent sankey` (interactive; plotly.js from a
  pinned CDN, or a built-in SVG renderer with `--no-cdn`) and/or `png:` as static fallback. Hand-written JSON:
  `{"nodes":[{"id","label","color","stage"}], "links":[{"source","target","value"}], "stages":[...],
  "unit":"molecules"}`.
- `table`: a TSV, sortable and filterable; `columns:` and `max_rows:` keep it small. TSVs cited by numbers are
  added automatically.
- "How it was made" for each item comes from its neighbouring `.provenance.json` (or `provenance:`).

## Rounds

`build` snapshots each round into `<html dir>/report/history/round-NNN.{json,spec.yaml}` and shows what changed
since the previous round (claims, statuses, numbers). Rebuilding the same round overwrites its snapshot. In a
Runbook these snapshots sit in `summary/` and are tracked with it; they are small.
