# cartloader's annotation rules, and cartoagent's three additions

## Source and version

| What | Where |
|---|---|
| Script | cartloader `cartloader/scripts/annotate_factors_with_llm.py` (joint annotation) and `cartloader/scripts/generate_candidate_labels_with_llm.py` (candidate lists) |
| Prompt versions | `joint.v2` (annotation), `candidates.v1` (candidate lists) |
| Ported from | cartloader commit `7ac3c1c`, checked identical against commit `a8ca14b` on 2026-11-04 |
| Port in cartoagent | `cartoagent/annotate/scheme.py` (`PROMPT_SOURCE` records the above; `evidence.json` carries it) |
| Fidelity test | `tests/test_annotate_scheme.py` compares the request byte for byte with goldens made from cartloader (`scripts/refresh-annotate-goldens.py`), and with a local cartloader checkout when `CARTOAGENT_CARTLOADER` is set |

When cartloader changes its prompt, the port changes with it and this page is updated from the new text. The prompt
in `<out>.prompt.md` is the authority: if this page and the prompt differ, follow the prompt and report the
difference.

## The prompt's 13 instructions (cartloader, verbatim)

`${label_rule}` in rule 2 is one of two sentences: with an open candidate list "Use a candidate label when it fits.
When none fits well, write a new, more accurate label in the same style and set in_candidate_set to false."; with
`--closed` "Choose label only from the candidate labels (or Unresolved)."

1. Annotate every factor listed under "Factors to annotate" exactly once, using its id.
2. `${label_rule}`
3. Compare factors with each other. When two factors share a biological identity, give them labels that state what
   distinguishes them (state, program, subtype or sample of origin), not identical labels.
4. A factor can be a program rather than a cell type (e.g. cell cycle, interferon response, hypoxia, stress). Choose
   the kind that best explains its marker genes.
5. If the marker genes do not support any coherent identity, use the label "Unresolved" with kind "unresolved" and
   low confidence. Do not guess.
6. confidence: "high" when several specific markers agree, "medium" when the call is likely but partly ambiguous,
   "low" otherwise.
7. alias: UpperCamelCase display name without spaces, at most 40 characters. Spell words out rather than
   abbreviating them (OvarianCarcinomaSERPINA5+ not OvCaSERPINA5, NaiveCentralMemoryT not NaiveCMT); keep gene
   symbols as written and only standard abbreviations (NK, DC, CD8, ECM).
8. alternatives: other interpretations the marker genes also support, best first, at most 3, each with its own kind,
   confidence and the marker genes that support it. List one whenever a second reading is genuinely plausible: the
   factor read as a transcriptional program instead of a cell type or vice versa (e.g. proliferating T cells vs a
   G2/M cell-cycle program), two cell types that share the factor, or a cell state vs its parent type. Leave the list
   empty when the call is unambiguous.
9. compartment of the label: "epithelial", "immune", "stromal" (fibroblasts, smooth muscle, pericytes, adipocytes,
   mesenchyme), "vascular" (blood and lymphatic endothelium), "neural" (neurons, glia), "malignant" (tumour cells),
   "program" (a program not tied to one compartment) or "other".
10. key_genes: the 3-6 marker genes that most support the label.
11. rationale: at most 200 characters naming the genes that drove the call.
12. in_candidate_set: true only if label is copied exactly from the candidate labels.
13. dataset_summary: 3-6 sentences on what these factors show about the dataset as a whole: the compartments and
    major populations represented, notable programs, sample- or tissue-specific factors, and factors that look
    technical or unresolved.

The prompt ends: "Return only the JSON object required by the schema." Everything after that line is cartoagent's.

## cartoagent's rules 14-16 (agent mode only)

They sit under the heading "Additional instructions (cartoagent; not part of cartloader's scheme)", with the output
path and the schema. `--no-extensions` leaves them out.

14. Use only genes shown for that factor (marker_genes, markers_by_sample, cartoagent.decoded_markers) as key_genes
    and as alternative genes. Never cite a gene that is not in the evidence, and never claim that a canonical marker
    is expressed when it is absent from the gene panel.
15. Targeted panels miss many canonical markers. When the defining marker of a type is not on the panel (check the
    gene panel list), say so in the rationale and lower the confidence rather than inventing it.
16. The cartoagent evidence (roi, cell_context, neighbours) can support or contradict a reading, but marker genes
    decide the label; say in the rationale when it drove a choice between alternatives. The genes in
    cartoagent.cell_context belong to other layers' labels, not to the factor. A neighbour that many factors cite
    (cited_by) is common company, not evidence that the two factors form one structure.

## How the evidence notes read (cartloader)

- **marker_genes**: the top genes by chi-square and the top genes by fold enrichment against all other factors,
  interleaved, most characteristic first.
- **abundance**: the factor's share of all counts ("major" at least 0.5%, "minor", "trace" below 0.1%).
  **de_support**: how many genes are significantly enriched ("strong" above 150, "moderate", "weak" at most 30). A
  trace factor with weak support and genes that share no coherent biology is usually noise or a very rare population.
- **marker_specificity**: per marker, "exclusive" (at least half of its expression is in this factor), "highest",
  "top3" or "shared". Exclusive and highest genes define the factor; shared genes are context.
- **found_in / distribution** (Multi-sample dataset): "specific" (essentially one Sample), "restricted" (one or two
  tissue contexts) or "shared" (many).
- **markers_by_sample**: the top genes recomputed within each Sample; the label must still fit all of them.

## What `annotate apply` does with the answer (cartloader's post-processing, plus checks)

| Step | Rule |
|---|---|
| schema | cartloader's response schema; with `--closed` the label must be a candidate or Unresolved |
| coverage | every requested factor answered exactly once; a factor answered in two batch files, or a usable factor no file answered, is an error |
| genes | a gene off the panel, in key_genes or in an alternative, is an error ("invented"); a key gene not shown for the factor is an error, an alternative's gene not shown for it a warning |
| alias | normalised as cartloader does (spaces removed with each word capitalised, characters outside `A-Za-z0-9+-/` dropped, never truncated); repeated aliases get `_1`, `_2` ... in the alias table |
| confidence | high, medium, low become 0.9, 0.6, 0.3 |
| too few markers | a factor with fewer than `--min-markers` marker genes was never sent; it is written Unresolved, "too few marker genes" |
| flags | low confidence, unresolved, a label shared by several factors, a rationale over 200 characters, more than 3 alternatives, `in_candidate_set` recomputed |

Errors exit 4 and are listed in `<out>.validation.tsv`; `--allow-errors` writes the other factors (never with
`--names-out`).
