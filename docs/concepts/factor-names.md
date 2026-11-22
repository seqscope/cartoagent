# Factor names

A Factor is a number K inside one Model. Its name is a reading of that number: a guess until someone with the
evidence in front of them accepts it. This page explains where names come from, who writes them, how a name becomes
approved, and which name a command shows. The procedure is the `annotate-factors` skill
(`skills/annotate-factors/SKILL.md`); the exact terms are in the [Glossary](glossary.md).

## Where a Catalog's names come from

A Catalog can carry two alias tables for a Model:

- **the manual alias** (`alias`), written by the data owner. cartoagent treats it as published.
- **the AI alias** (`alias_ai`), written by cartloader's `annotate_bulk_de_with_ai.py` when the Catalog was built. That
  script takes **one factor at a time**: its top bulk-DE genes (by default the top 10 by chi-square and the top 10 by
  fold change, interleaved), the organism and the tissue go into a short prompt, and a language model returns one
  UpperCamelCase name. A factor with fewer than 5 marker genes gets `InsufficientMarkerGenes` without a call;
  repeated names get `_1`, `_2`, ... Each name saw only its own factor's genes: never the other factors, the
  tissue layout, the gene panel or the abundance of the factor.

So every AI alias is a draft. Two factors with the same identity get the same name with a suffix; a program and a
cell type that share genes are not told apart; a marker that is missing from the panel is never noticed. cartoagent
shows AI aliases, but always as draft names.

## Annotating a whole Layer at once

`cartoagent annotate` re-annotates every label of one Layer **jointly**, following cartloader's other scheme,
`annotate_factors_with_llm.py` (prompt joint.v2). The evidence of all labels is shown side by side: marker genes,
abundance, how many genes support each label, how specific each marker is, and, in a Multi-sample dataset, where each
label lies across the Samples. The Annotator must tell look-alikes apart, say when a label is a program rather than a
cell type, and say Unresolved when nothing coherent is there. cartoagent adds fenced evidence of its own (the model
family, the gene panel, shares in the user's regions, which cells carry a label, spatial neighbours, cross-model
stability) and three rules: cite only genes shown for that label, say when a defining marker is off the panel, and let
markers decide while spatial context only supports.

The Annotator is one of two:

| | Agent mode (default) | API mode (opt-in) |
|---|---|---|
| Who answers | the agent of the session (Claude Code, Codex or another one), recorded under its own name | the Claude API, with the user's own `ANTHROPIC_API_KEY` |
| Prompt | cartloader's text plus cartoagent's fenced additions | cartloader's exact request, text only |
| What leaves the machine | nothing | the request |
| When | always, unless the user asks otherwise | unattended runs, the Lambda, or a comparison with a cartloader run |

In API mode the default model is claude-opus-5-5, and claude-sonnet-5-5 is the cheaper choice. cartoagent never asks
for the key and never prints it. Either way, `annotate apply` checks the answer (every label answered once, no
invented gene, no key gene that was not shown for its label) and writes the proposals into the Runbook's Names table
as draft rows. An optional adversarial pass, `annotate verify`, has a Verifier try to refute each name; its
corrections are final, and where it disagrees with the Annotator on the kind of a label the user decides.

## From draft to approved

A Runbook keeps its own names for a Model in a **Names table** (`names/<alias>.<model>.tsv`), one row per K, each with
a **label status**:

```text
draft  ──(the user approves, in their own words)──▶  approved
  └────(the user turns it down)─────────────────────▶  rejected
```

- Every name the Annotator, the Verifier or an AI alias proposes is draft.
- Only the user approves: `cartoagent names approve <table> --k <rows> --by <who>`, run for exactly the rows the user
  approved. Agreement with the AI alias is not approval, and neither is a verify pass or a note on the review page.
- Beside each Names table a **Labels store** (`names/<alias>.<model>.labels.json`) records every naming pass: the
  annotator's, the Verifier's checks, inherited names, the user's notes and approvals, each with its evidence and the
  label it replaced. It is tied to one fit of the Model, so a pass made against a refitted Model is refused.

## Which name a command shows

From strongest to weakest:

1. a Names table given on the command line (`--names LAYER:TSV`);
2. the Runbook's Names table (approved rows; draft rows only with `--draft-names`);
3. the Catalog's manual alias;
4. the Catalog's AI alias (always draft);
5. the number K.

Rejected rows never apply. When draft names are shown (`--draft-names`), the output's provenance says "draft names"
and so must every caption that uses it. `cartoagent names show` lists each label's name with its source and status.

## The naming loop

Names of factors and labels of tissue regions feed each other. Factor names are drafted from genes alone (round 0);
the regions of the Sample are then labelled from their factor mix and their own genes, checked against what the
user's Anatomy reference says each Tissue section can contain, and fed back to rename the factors from where each
one is at home and where else it appears. A round ends with the label status of every name and the stop rule.
When the names are stable, the user makes a Label release (`names release`): a versioned copy of the names with their evidence.

![The naming loop with cartoagent commands: fits and setup, tissue regions, round-0 factor names, then each round region labels, the anatomy gate, the Labels store, the home check, factor renaming, combining or splitting programs, the label status of every name and the stop rule, and finally the Label release. The Marker reference, Anatomy reference and the agent's proposals are the only way outside knowledge enters. The user reviews in the local review page and in CartoScope.](../assets/annotation-loop-light.svg#only-light)
![The naming loop with cartoagent commands: fits and setup, tissue regions, round-0 factor names, then each round region labels, the anatomy gate, the Labels store, the home check, factor renaming, combining or splitting programs, the label status of every name and the stop rule, and finally the Label release. The Marker reference, Anatomy reference and the agent's proposals are the only way outside knowledge enters. The user reviews in the local review page and in CartoScope.](../assets/annotation-loop-dark.svg#only-dark)

Three rules hold in every round:

- **Outside knowledge enters only as files.** Literature, databases and model knowledge reach cartoagent as the
  user's Marker reference and as the agent's proposals file, never as a network call from a command.
- **A gate never confirms.** The anatomy gate can only fail to contradict a region label; "not contradicted" is not
  "correct".
- **A name is supported only by the genes it cites.** A proposal that cites no gene stays provisional; a gene the
  agent was not shown refuses the pass.

Which layer of a Model supports which kind of claim (a name, a domain, a cell's program) is on
[Inference levels](inference-levels.md).
