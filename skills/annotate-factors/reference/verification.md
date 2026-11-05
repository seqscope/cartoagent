# Verifying an annotation

`cartoagent annotate verify` is an adversarial check of the Annotator's names by a Verifier. This page says what the
Verifier's job is, how its result is merged, and the rules that bind any review of the annotation, including a
review of the review.

## The pass

```bash
cartoagent annotate verify <out>                 # agent mode: prompts; --annotator api sends them (user's request only)
cartoagent annotate verify <out> --merge         # after every <out>.batchNN.review.json is written
```

1. **Anchor.** Answer `<out>.verify.anchor.prompt.md` first, into `<out>.verify.anchor.md`: the high-mass, stable
   factors whose identity the territory confirms, and the names their territory contradicts. The anchor map is fixed
   for the run; every batch orients against it.
2. **Verify each batch** (`--batch`, default 24 factors): read `<out>.batchNN.verify.prompt.md` and its evidence TSV
   and write `<out>.batchNN.review.json`. The Verifier is told to refute. It re-reads the evidence itself, checks the
   territory first, and gives each factor a Verdict, a unit, a final name and a second-best name. It never opens the
   Names table, `<out>.names.json`, the Catalog's aliases or earlier verdicts: the names in use never reach the
   prompts.
3. **Merge.** `--merge` checks every answer before writing anything and writes `<out>.verdicts.tsv`:
   - the manifest pins the evidence bundle by sha256; an evidence or annotations file changed after the prompts were
     written refuses (the answers would describe a bundle that no longer exists): run `annotate verify <out>` again
     and redo the batches;
   - a missing batch, a duplicate or foreign factor, a verdict or unit outside the rubric, an "upheld" record that
     changes the name, or an empty final name refuses;
   - the Verifier's corrections are final; a field it leaves out falls back to the Annotator's;
   - `class_disagreement` is 1 where the Annotator's kind (cell type, program, unresolved) and the Verifier's class
     differ. Those factors go to the user first. They are never resolved silently.
4. **Synthesise.** `<out>.verify.synthesize.prompt.md` asks for the human-readable summary. The machine-readable
   result is always `<out>.verdicts.tsv`, never parsed back out of prose.

`plot verdicts <out>.verdicts.tsv` draws the Annotator-versus-Verifier matrix.

**One automated round.** A second automated pass would see the first round's labels and rationalise them. Iterate
only with the user's input: their notes, their probes, or a new single-factor pass they ask for.

## Inherited names and verdicts

Earlier work (the Catalog's aliases, an earlier Names table, a verdicts table from elsewhere) is carried into the
Labels store unchanged, as one pass with confidence `inherited`:

```bash
cartoagent annotate ingest -d <ds> -l <layer> --from catalog|<names>.tsv|<verdicts>.tsv --store <store>
```

Nothing is re-judged at ingest, and "inherited" is the confidence: inventing a level would fake precision. To audit
inherited verdicts, run a fresh verify pass and merge it with `--inherited <prior>.tsv` (the prior verdicts never
reach the prompts), then ingest with `--audit <out>.agreement.tsv`. Review the disagreements first, and decompose
them: every one gets a reason, "open" is allowed, and the report says "N of M remain open".

## Rules for any reviewer

Say first what job the review is for, then choose the reviewer for that job:

| Job | What it needs |
|---|---|
| construction | writing the pages and tables a person decides from |
| mechanical verification | recounting denominators, recomputing every published number at its published rounding, following every link and every consumer of a changed value; care, not brilliance |
| adversarial refutation | overturning a plausible claim: the Verifier's job, and the hardest one |
| independent audit | catching what every model of one family misses the same way: a reviewer from another model family, when the user has one |

A stronger reviewer of the same family does not replace an independent one, and an independent reviewer does not
replace the mechanical recount. Four rules bind every one of these jobs:

1. **Reproduce before you critique.** A reviewer of work that extends or regenerates a file first rebuilds that
   file from its inputs and confirms the match. A finding from a reviewer who could not reproduce the baseline is a
   finding about their setup.
2. **A finding is itself a claim.** Recompute it from the files before changing anything it touches. A plausible
   correction that is itself wrong makes the result worse. This is why the Verifier's corrections are final but
   class disagreements go to the user.
3. **Record the model that ran, not the one requested.** In API mode the answering model is read from the response
   and recorded in the provenance and as the annotator. In agent mode record the session's model where the harness
   shows it; where it does not, say so instead of claiming it.
4. **Check against a reference pinned when the result was made**, never against the current state of a file that a
   later step could have rewritten. A freshness check compares a hash captured at generation time (the verify
   manifest, a provenance sha256), and it prints what it compared, paths and hashes, so it cannot claim more than it
   did. A bulk copy or restore into a results folder voids every freshness assumption there: re-run the producers.

When no reviewer of another family is available, use at least three independent reviewers of the same family, each
bound by rule 1, pool and deduplicate their findings, and check each under rule 2 before any edit. Say that this was
the substitution: it restores depth and independence of attention, not independence of family.

## What verification never does

- It never approves a name. Approval is `names approve`, on the user's word.
- It never softens a verdict. NOISE stays NOISE in every summary of it.
- It never lets a probe, a note or a later look at the maps change a verdict silently. A change is a new pass with
  its trigger recorded.
