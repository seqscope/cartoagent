# Marker reference, Anatomy reference, packets and proposals

The two input files are the user's. cartoagent ships no term, marker gene or structure list. A Runbook keeps the
files it used (or names where they came from) and the commands record their sha256.

## Marker reference (one row per term)

A TSV with list cells separated by `;`, or a JSON file (`{"terms": [...]}` or a bare list of objects).

| Field | Required | Meaning |
|---|---|---|
| `term` | yes | the name of a cell type, structure or program |
| `parent` | no | a broader term (must itself be a term); used by the anatomy gate |
| `synonyms` | no | other names of the term (case-insensitive; may not name another term) |
| `positive` | yes, at least one | marker genes expected in the term |
| `negative` | no | genes expected outside it (a gene cannot be both positive and negative) |
| `stage_min`, `stage_max` | no | a numeric window in the reference's own stage scale (JSON may give `"stage": [min, max]`) |
| `location` | no | free text |
| `adjacent` | no | terms expected to touch this one |
| `sources` | no | where the markers came from |

Every error is collected and refused together (exit 4): an unknown column, an empty or duplicate term, an unknown
parent or a parent cycle, an adjacent name that is no term, no positive marker, a cell separated with `,` or a
space instead of `;`, a stage that is not a number or min > max. `annotate markers-ref` checks a file against a
Model's panel before any packet is written.

## Anatomy reference (one row per Tissue section)

A TSV (lists separated by `;`) or a JSON file (`{"sections": [...]}` or a bare list).

| Field | Meaning |
|---|---|
| `section` | the Tissue section id (required, text) |
| `plane`, `stage` | the section's plane; its stage in the Marker reference's stage scale |
| `present`, `absent` | structures seen, and structures known to be absent, in that section |
| `not_in_field` | structures outside the imaged field (never a reason to reject) |
| `not_identified` | structures looked for and not found (no evidence of absence) |
| `adjacent` | pairs expected to touch (`a\|b` in a TSV) |
| `rois`, `note` | carried into the report, not read |

Every structure resolves to a Marker reference term or synonym. Every section that holds a region needs a row,
even an empty one: a section left out would pass every label unchecked.

## Packets (what the annotator reads)

`annotate packets STORE --round N` writes one item per label. Kinds: `factor`, `region_<layer>` (one per partition
layer) and `domain`. Round 0 holds factor packets and genes only (no current label). Round 1 and later add the
current labels, region and domain packets from `--regions LAYER=PARTITION.geojson` and, with a home-check verdict
table (`--verdicts`), `home` and `abroad` per factor (otherwise "not measured").

Each item lists:

- `hits`: the Marker reference terms that overlap its genes, ranked by score (exact hypergeometric tail of the
  positive markers minus that of the negative markers). A term with no positive marker on the panel is untestable,
  never "tested and absent".
- `evidence_genes`: the only genes a proposed name may cite.
- `rejected` (regions and domains): the terms the anatomy gate contradicted for it, with their passes.

## Proposals (what the annotator writes)

```json
{"name": "...", "build": "...", "round": 1,
 "proposals": {"factor": {"3": {"label": "...", "genes": ["..."], "term": "...", "confidence": "high",
                                "note": "...", "sources": ["..."]}}}}
```

- `name`, `build` and `round` must be those of the packets, and the packets those of the store's current build.
- Every cited gene must be in that item's `evidence_genes`. A name with no cited gene stays `provisional`.
- The confidences the tools reserve (`approved`, `stale`, `combined`, `anatomy_gate...`) refuse, and so does a `|`
  in a term, note or source.
- A factor the user approved in the Names table refuses; record a second opinion with `packets merge
  --independent`, which goes under `checks` and never replaces the label.
- `"unknown"` is a valid label.

## The anatomy gate

`annotate gate run STORE --anatomy ANAT --ref REF --regions LAYER=PARTITION.geojson --pass N` judges region and domain
labels only. A label is contradicted (it becomes "unknown") only when its term, or a parent term, is listed absent in
every section its region covers. Everything else is "not contradicted", which is not a confirmation. A term that keeps
failing gets a `RECOMMEND revisit lambda / K` line for the user to read; nothing acts on it automatically.
`--adjacency` (with `--touch-um`, which has no default) adds a warning when no expected neighbour touches a region.
