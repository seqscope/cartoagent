# {{title}}

> Status: draft · created {{date}} · Datasets and skills: see `runbook.yaml`

One paragraph: what was asked, and the answer in brief.

## Prompt

The user's prompt, verbatim. When there are several, give each one with its date.

> 

## How the prompt was handled

The main part of the page, written for a reader, not as a command log. How the question was interpreted, which
Datasets and models were used and why, what was measured and why, how the parts fit together, and what was
checked along the way. Describe each scientific choice (which region, which model) where it was made.

## Results

The findings that answer the prompt. Mark each one confirmed, hypothesis or draft, and show the figure or table
in `summary/` that supports it (figures as WebP: `cartoagent report image`). End with a direct answer to each
question in the prompt.

## Reproduce

Requirements: a cartoagent checkout with the tools built (`cartoagent doctor`).

| Part of the prompt | Skill | Command(s) | Outputs |
|---|---|---|---|
|  |  |  |  |

When a Dataset is a local Run directory (an Alias with `local:` and `public:` in `runbook.yaml`), mark each output that only its FICTURE2 output can make as *local-only*; elsewhere `run.sh` uses the public Catalog, and `--source pmtiles` gives its numbers.

Steps, in order (`bash run.sh` runs them all and writes `results/`, which is not tracked):

1. `cartoagent ...`: what this step does.

Label names come from the Names tables in `names/` (wired in `runbook.yaml` under `names:`); `cartoagent names check --runbook NAME` lists their coverage and the rows still DRAFT.

## Open questions

- 
