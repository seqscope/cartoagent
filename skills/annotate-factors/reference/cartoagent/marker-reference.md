# Marker reference, Anatomy reference, packets and proposals

A naming pass against the user's own knowledge reads two files the user supplies, the **Marker reference** and the
**Anatomy reference**, and exchanges two files with the agent: the **evidence packets** it reads and the
**proposals** it writes back. cartoagent ships no content for any of them: no term, no marker gene, no structure
list. Every example below is synthetic (`term_*`, `g<i>`). A Runbook keeps the reference files it used (or names
where they came from); the commands record their sha256.

The code is the specification: `cartoagent/annotate/markerref.py` (reference, universe, overlap, packets,
proposals) and `cartoagent/annotate/gate.py` (Anatomy reference, the gate). Where this page and a module docstring
differ, the docstring is right.

## The Marker reference

One row per term. It is read by `annotate markers-ref check`, `annotate packets` (marker overlap), `annotate gate`
(terms, synonyms, parents, stage windows, adjacency) and the proposed reference diff of `annotate status`, which
is written against it and never edits it.

**TSV.** A header row, then one row per term; tab-separated; list cells separated by `;`; lines starting with `#`
and blank lines are skipped.

```text
term	parent	synonyms	positive	negative	stage_min	stage_max	location	adjacent	sources
term_a			g0;g1				outer layer		reference v1
term_a1	term_a	term_a_one	g2	g7	2	4		term_b	note 3
term_b			g3;g4						reference v1
term_c			g5
```

**JSON.** `{"terms": [...]}` or a bare list of the same objects. Lists may be JSON lists or `;`-separated strings;
`"stage": [min, max]` may replace `stage_min` / `stage_max` (not both in one term).

```json
{"terms": [{"term": "term_a", "positive": ["g0", "g1"], "location": "outer layer"},
           {"term": "term_a1", "parent": "term_a", "synonyms": ["term_a_one"], "positive": ["g2"],
            "negative": ["g7"], "stage": [2, 4], "adjacent": ["term_b"]}]}
```

| Field | Required | Meaning |
|---|---|---|
| `term` | yes | the name a label resolves to; unique, case-insensitive |
| `parent` | no | another term; the gate reads ancestry (an absent parent contradicts its children) |
| `synonyms` | no | other names of the term; a label equal to a synonym resolves to the term |
| `positive` | yes, at least 1 | marker genes expected in the term's factors and regions |
| `negative` | no | genes that argue against the term (subtracted in the overlap score) |
| `stage_min`, `stage_max` | no | a numeric window in the reference's own stage scale; either end may be open |
| `location` | no | free text, carried into every hit of the term |
| `adjacent` | no | terms expected to touch this one; read both ways by the gate's adjacency check |
| `sources` | no | where the row came from (a citation, a database release, an agent pass) |

Refused, all errors reported together (exit 4): an unknown column or key; an empty term; a duplicate term, or a
synonym naming another term (case-insensitive); an unknown parent; a parent cycle; an `adjacent` name that is no term
or synonym, or the term itself; no positive marker; a gene both positive and negative; a marker holding a comma or a
space (a cell separated with `,` instead of `;`); a stage that is not a number; `stage_min > stage_max`; a JSON term
with both `stage` and `stage_min` / `stage_max`.

```bash
cartoagent annotate markers-ref check <ref>.tsv -d <ds> [-s <sample>] -m <model>     # or --universe <genes>
```

It lists the **untestable** terms: no positive marker on the panel. They are never reported as hits; they were not
measured, which is not "tested and absent".

## The universe

The genes a label's genes were drawn from: by default the genes of the Catalog's model matrix of the Model, or a
punkst `model.tsv` (first column, header `Feature ...`) or a list with one gene per line (optional header `gene`)
given with `--universe`. Duplicates refuse, including two genes equal up to case, because matching is
case-insensitive.

One universe per Model. A region model and a program model can have different gene lists (one fitted on every gene,
the other with technical genes left out); each packet's overlap is computed on its own Model's universe. Check the
reference against each Model's panel separately.

## The Anatomy reference

One row per Tissue section: what the person who knows the specimen says about that section. Read by
`annotate gate check` and `annotate gate run`.

**TSV.** Read like the Marker reference. Structure lists are `;`-separated; `adjacent` cells hold pairs `a|b`,
several separated by `;`.

```text
section	plane	stage	present	absent	not_in_field	not_identified	adjacent	rois	note
S01	transverse	3	term_b	term_a	term_c			roi_s01.geojson	synthetic
S02	transverse	6	term_a1			term_b	term_a1|term_c
```

With the Marker reference above, section S01 contradicts any label resolving to `term_a` or its child `term_a1` on a
region lying only in S01; section S02 says nothing against `term_b` (not identified is not absent).

**JSON.** `{"sections": [...]}` or a bare list; `adjacent` as `[["a", "b"], ...]` or `["a|b", ...]`.

| Field | Required | Meaning |
|---|---|---|
| `section` | yes | the Tissue section id (a detection id such as S01, or a reviewed reference id) |
| `plane` | no | free text, carried into the report |
| `stage` | no | a number in the Marker reference's stage scale; a term whose window excludes it gets a warning |
| `present` | no | structures seen in this section |
| `absent` | no | structures that cannot be in this section. **The only list that contradicts a label** |
| `not_in_field` | no | structures outside the imaged field. Warns, never contradicts |
| `not_identified` | no | structures looked for and not found. No evidence of absence |
| `adjacent` | no | pairs expected to touch in this section |
| `rois`, `note` | no | carried into the report, not read |

Every structure resolves to a Marker reference term or synonym (case-insensitive). Every section that holds a region
or domain needs a row, even an empty one: a section left out would pass every label unchecked. Refused, all together:
an unknown field; an empty section id or one listed twice; a stage that is not a number; a structure the Marker
reference does not know; a structure in two lists of one section; a structure absent or not in field while one of
its children is present there; an adjacency cell that is not a pair, or pairs a structure with itself.

**How a label is judged** (region labels and domain labels only; factor names rest on their genes): the label
resolves to a term by its whole text (term or synonym), else by the `term` its proposal declared; there is no
substring search. It is **contradicted** when the term or an ancestor is listed `absent` in every section its region
covers; it then becomes `unknown`, its old label stays in `prev` and `history`, and the next round proposes again.
Everything else is **not contradicted**, never "confirmed". A term contradicted in two or more distinct passes earns
a `RECOMMEND revisit lambda / K` line in the report for the user to read; nothing changes automatically.

## Evidence packets (what the agent reads)

Written by `cartoagent annotate packets <store> --ref <ref> --round N -o <packets>.json`; never edited by hand.

```text
{"name", "build", "round", "marker_reference": {path, sha256, terms}, "universe": {n, sha256},
 "partitions": {layer: {path, key, regions, domains}}, "verdicts", "sources", "settings": {...},
 "rules": [...], "items": {kind: {id: item}}}
```

| Kind | Round | Item fields |
|---|---|---|
| `factor` | 0 and later | top genes (largest share of the label's model-matrix column), specific genes (the Catalog's published DE), reference hits, `evidence_genes`; from round 1 the current label, the regions whose mix lists it, and `home` / `abroad` beds from a home-check verdict table (`--verdicts`; "not measured" without one) |
| `region_<layer>` | 1 and later | the region's own genes, its factor mix with the current labels, its domains, reference hits, the current label, `rejected` (terms the gate contradicted, with their passes), `evidence_genes` |
| `domain` | 1 and later | the domain's top factor, its genes and label, its region, `rejected`, `evidence_genes` |

Round 0 has no region, no domain, no current label and no home verdict: names come from genes alone. `--kinds`
writes packets for some kinds only, and a merge then refuses proposals for the others. Regions and domains come from
`--regions LAYER=PARTITION.geojson` (for example a `domains partition` file); the Labels store records each layer's
partition, so a pass against another partition refuses.

A reference hit is `{term, parent, score, p_pos, h, K, n, N, genes, p_neg, neg_genes, off_panel, in_window,
location}`: the exact hypergeometric tail of the positive markers in the item's genes (N universe genes, n item
genes, K positive markers on the panel, h of them in the item), minus the same evidence for the negative markers
(`score = -log10 p_pos + log10 p_neg`), the top 5 terms by default (`--top`). `in_window` is false when `--stage`
falls outside the term's window: reported, never dropped. An abroad bed is a location, not a verdict; a second site
counts only when it is 'program supported'.

## Proposals (what the agent writes)

```json
{"name": "<name>", "build": "<build>", "round": 0,
 "proposals": {"factor": {"3": {"label": "term_a", "genes": ["g0", "g2"], "term": "term_a",
                                "confidence": "proposed", "note": "g0 top-1", "sources": ["reference v1"]},
                          "5": {"label": "unknown", "genes": []}}}}
```

| Field | Meaning |
|---|---|
| `label` | the proposed name; required, non-empty. `unknown` is a valid label |
| `genes` | the genes the name rests on; each must be in that item's `evidence_genes` |
| `term` | the reference term the name means, when the label is free text (the gate and the diff read it) |
| `confidence` | free text, default `proposed`; a name citing no gene stays `provisional` whatever it claims; `approved`, `stale`, `combined` and `anatomy_gate...` belong to the tools and refuse |
| `note` | free text, kept in the evidence |
| `sources` | where the reasoning came from (literature, a database, a web page, a model); a list or a `;` string |

`name`, `build` and `round` must equal the packets', and the packets must be of the store's current build. Refused,
all together: a kind or id with no packet; a field outside the six; an empty label; a cited gene outside the item's
`evidence_genes` (the agent was not shown it); a reserved confidence; a `|` in `term`, `note` or a source (the
evidence parts are split on ` | `); a factor whose Names table row the user approved (record a second opinion with
`--independent`, which goes under `checks` and never replaces the label).

```bash
cartoagent annotate packets merge <store> --proposals <proposals>.json --packets <packets>.json --pass N
```

The cited genes, term, sources and note become the label's evidence text (`genes: g0, g2 | term: term_a | sources:
... | note: ... | round 0`), and the store keeps the history and the previous label.

## When a name counts as supported

A name is **supported** only when it is not `unknown`, `stale` or `provisional`, every gene it cites is among the
label's top or specific genes, and at least one cited gene is among its specific (distinguishing) genes. Anything
else is provisional. Supported is about the genes a name cites; it is not approval, which stays with the user.
