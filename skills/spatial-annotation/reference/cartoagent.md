# Spatial annotation: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: they keep the labels
in another file (an annotation view folder, not the Labels store), need a region run made from local fits, and
inside a Runbook they would leave results with no Record. Use them only when the user asks for that.

This page was the skill `annotate-regions` until 2026-12-02. The loop is the one of `SKILL.md`; the commands here run
it on a Labels store. They compute with the same code as the lite scripts where the two do the same thing: the
traffic lights, the marker overlap, the home and abroad rows, the check of your proposals, how a label resolves to
a term, the gate's verdict, the terms that keep failing, the expected neighbours, the changed labels between two
rounds, the stop rule, and the gene tables of sub-factorize children (`catalog.py`, `anatomy_gate.py`,
`factor_catalog.py`, `annotview.py` of cartoagent-lite).

**Words.** In `SKILL.md`, "marker reference" is the Marker reference, "anatomy reference" the Anatomy reference,
"labels file" the Labels store, "the build" the store's build key together with the partition key of each region
layer, "status" the support of a name (`annotate status`; Label status is the Names table's draft / approved),
"program" and "factor" both a Factor of the store's Model (one kind, `factor`), "a region run" a finished
`tissue-domains run`, "a quick partition" a Domain partition (`domains partition`), and "a release folder" a Label
release.

**What differs from the lite scripts** (each side keeps its own behaviour):

- *Stale.* Here a stale label is a flag of the Labels store beside its confidence; in lite `stale` is the
  confidence itself. Both count as provisional and both keep the stop rule from stopping.
- *Expected neighbours.* Here two regions touch when their outlines are within `--touch-um` (no default: the user
  gives the distance) and share a Tissue section; lite takes neighbouring hexagons of the build.
- *Section ids* are text here (Tissue section ids) and whole numbers in a lite build.
- *One kind of factor.* Here regions and programs come from one Model; lite names the coarse model's factors and
  the fine model's programs separately.
- *Approved names.* Here a factor the user approved in the Names table refuses a new proposal, and `approved` is a
  confidence only `names approve` writes.
- *The number of passes before the gate recommends a revisit* is `--persist` here (a stated default of 2) and a key
  of the dataset profile in lite.

**The short route of `SKILL.md` ("From a deployed Dataset, no fit").** With the installed command this is not a
separate route: `domains partition` writes the Domain partition and the loop of this page runs on it (`--regions
<layer>=<part>`, section 0 below), with a Labels store, the Names table and Records. The lite script
`region_names.py` exists for a session with no installed command; it reads the same partition files and writes an
annotation view folder, which the commands here do not read. Its region genes come by default from the factors'
published gene tables weighted by the region's factor make-up; here a partition's region genes are its genes property
or the packets'. Do not mix the two in one Runbook: names made with the lite script are in no Labels store, so
`annotate status`, `names approve` and `names release` do not see them.

**Scope in full.** Run the naming loop over the regions of one Sample and the factors behind them with cartoagent:
round 0 names the factors from their genes (`annotate packets --round 0`, the agent's proposals, `annotate packets
merge`); each round then tags the regions and fine domains of a Domain partition or a tissue-domains run, runs the
anatomy gate against the user's Anatomy reference, shows it all on the local review page (`annotate view build
--regions`: map, region evidence, label history, home-check lights, compare mode, alluvials), renames factors with
the region labels as evidence, reports label status (`annotate status`), records the round, applies the stop rule
and, on the user's go, writes a Label release (`names release`). Use for "name the tissue regions", "label the
regions", "name the domains", "annotation loop", "round 0 names", "evidence packets", "anatomy gate", "home and
abroad", "stop rule", "release the labels", "send this region to CartoScope".

This skill names **regions, the fine domains inside them and the factors behind both**, round by round, until the
names stop moving. Factor names label regions, the anatomy gate removes region labels a Tissue section cannot hold,
region labels feed back into the factor names, and a stop rule decides when to release.

Everything is a **draft** in the Labels store: what a reader concluded from the evidence shown, with its history. It
is never a call that a region is a tissue or a factor a cell type. Names become approved only on the user's word
(`names approve`, see `annotate-factors`). All outputs are local files.

To name every factor of a Layer once, cartloader's way (one joint request), use `annotate-factors`. This skill is the
loop around regions; the two share the Labels store and the Names table. The formats of the Marker reference, the
Anatomy reference, the packets and the proposals are in
[../../annotate-factors/reference/cartoagent/marker-reference.md](../../annotate-factors/reference/cartoagent/marker-reference.md). The pass
ledger, the full command list per step and the failure catalogue are in [cartoagent/loop.md](cartoagent/loop.md).

Placeholders: `<ds>` the Dataset (an Alias of the Runbook), `<store>` = `names/<alias>.<model>.labels.json`,
`<part>` a Domain partition `PREFIX.geojson` (with `PREFIX.assignments.tsv.gz` beside it), `<run>` a finished
`tissue-domains run` (its output folder or config.json), `<ref>` the Marker reference, `<anat>` the Anatomy
reference, `<dir>` = `<runbook>/common/<NN>-<what>/results/annotate/regions`
(the `results/` of a common group, not its `cache/`: the proposals, gate results and rounds kept there are
Judgements, listed under `judgements:` in `runbook.yaml`; `<runbook>/results/annotate/regions` in a Runbook of
the earlier layout, one with `run.sh`; skill `cartoagent`, *Where outputs go*). Write paths out in full.

## What the loop claims, and what it does not

- A factor name carries two things, never folded into one: its **support** (`supported` when it cites genes that
  distinguish the factor, else `provisional` with reasons) and its **light** (where the program's own genes are,
  from the home check: green program supported, amber genes only, red no qualifying core evidence, grey not
  measured).
- A region label that passed the anatomy gate is **not contradicted**, never confirmed.
- "Stable" at the stop rule means no label moved over one round, under one Marker reference, one Anatomy reference
  and one build. It is not the best set of names.
- **cartoagent calls no network and no LLM in this loop.** Literature, databases and model knowledge enter only as
  the Marker reference the user supplies and the proposals file you write.

## Anti-circularity rules

1. **Round 0 is genes only.** Factor names come from their top and specific genes and the Marker reference. Round-0
   packets carry no region, domain, label or verdict; a region or domain proposal refuses. (Enforced.)
2. **Names cite shown genes.** Every proposal lists the genes it rests on, all from that item's `evidence_genes`; a
   gene you were not shown refuses the whole merge. A name citing no gene is merged as `provisional`. (Enforced.)
3. **The gate never confirms; it only fails to contradict.** A label whose term (or a parent term) is absent in every
   section its region covers becomes `unknown`; the next round proposes again, and its packet lists the rejected
   terms. Do not re-propose a rejected term, or a sibling under the same absent parent, without new evidence.
4. **A region label does not rename its own factor in the same pass.** Tag regions and domains with packets built
   with `--kinds region domain`; rename factors only from packets built afterwards with `--kinds factor`, after the
   gate. The merge refuses the other kinds. A factor name still cites the factor's own genes.
5. **Nothing changes K, λ or the reference by itself.** A gate `RECOMMEND revisit lambda / K` line is a question for
   the user; `annotate status --ref` writes a proposed reference diff and never edits the reference; `combine` and
   `subfactorize` run only on the user's decision. Log every such decision in the note above the step it
   changes.

## 0. Setup (once per Sample)

1. **Regions.** Two sources, used the same way by the packets, the gate, the release and the review page
   (`--regions`):
   - a Domain partition from the Catalog's hexagons (`domains partition`, see `tissue-domains`): its classes are the
     regions, its domains the fine domains;
   - a finished `tissue-domains run` (`<run>`): its stable Tissue regions are the regions (id = the bed number;
     the layer is the run's name unless you write `LAYER=<run>`), its small and rescued program domains the fine
     domains, and `<run>/home/pair_verdicts.tsv` gives the lights. Its Tissue section ids are the run's own (0, 1,
     ...); a one-section run is one section, so the Anatomy reference has one row.

   Give each source under the same layer name in every command, so the ids match the Labels store.
2. **The user's files.** The Marker reference and the Anatomy reference come from the user; cartoagent ships none.
   Check them; show the untestable terms (no positive marker on the panel) to the user:

   ```bash
   cartoagent annotate markers-ref check <ref>.tsv -d <ds> -m <model>
   cartoagent annotate gate check <store> --anatomy <anat>.tsv --ref <ref>.tsv --regions <layer>=<part>   # or --regions <run>
   ```
3. **The round budget** is the user's choice: ask for it before round 0.

## 1. Round 0: factor names from genes only

```bash
cartoagent annotate packets <store> -d <ds> --ref <ref>.tsv --round 0 -o <dir>/packets_r0.json
# the naming pass: read packets_r0.json, write <dir>/names_r0.json (below)
cartoagent annotate packets merge <store> --proposals <dir>/names_r0.json --pass 1 --by <who>
cartoagent annotate status <store> -d <ds> --ref <ref>.tsv -o <dir>/status_r0
cartoagent annotate round <store> --round 0
```

## 2. Each round i = 1, 2, ...

| Step | Who | Command |
|---|---|---|
| tag regions and domains | **you**, then the tool | `annotate packets <store> -d <ds> --ref <ref> --round i --regions <layer>=<part> --verdicts <pair_verdicts>.tsv --kinds region domain -o packets_ri_regions.json`; your proposals; `annotate packets merge ... --pass P` |
| anatomy gate | tool | `annotate gate run <store> --anatomy <anat> --ref <ref> --regions <layer>=<part> --pass P+1 -o gate_ri.json` (`--dry-run` first; `--adjacency --touch-um <µm>` when the user gives the distance) |
| review | the user | `annotate view build <store> --regions <layer>=<part> [--regions <run>] --packets packets_ri_regions.json -o <dir>/view`, then `annotate view serve <dir>/view`; merge the user's notes with `names merge <store> --labels <dir>/view/notes.json --pass P+2` |
| rename factors | **you**, then the tool | `annotate packets ... --round i --regions ... --verdicts ... --kinds factor -o packets_ri_names.json` (built **after** the gate: each factor lists the regions holding it, with their gated labels); your proposals; `annotate packets merge ... --pass P+3` |
| combine / sub-factorize | **the user decides** | `annotate combine` or `annotate subfactorize` (`--dry-run` first; see `annotate-factors`) |
| status | tool | `annotate status <store> -d <ds> --ref <ref> --verdicts <pair_verdicts>.tsv -o <dir>/status_ri` |
| stop? | tool | `annotate round <store> --round i`, then `annotate stop <store> --budget <B>` |

With a tissue-domains run as the regions, write `--regions <run>` wherever the table says `--regions <layer>=<part>`
(packets, gate, page and release alike), and `--verdicts <run>/home/pair_verdicts.tsv`.

Pass numbers go up with every write into the store (the gate counts distinct passes); a round is recorded once per
iteration. The ledger that works is in [cartoagent/loop.md](cartoagent/loop.md).

**Report each gate run**: every `CONTRADICTED` and `WARN` line, and any `RECOMMEND revisit lambda / K` line as a
question to the user. Revisiting means a new partition, so the old store is moved aside as a record.

## 3. The naming pass (you are the annotator)

1. Read the packets file whole. Name only the kinds it holds. Do **not** open the Names table, `names show` or the
   Catalog's alias tables first: you would copy them.
2. Per item start from its genes (`top`, `specific`, a region's own `genes`) and its Marker reference hits (`term`,
   `score`, `genes`, `neg_genes`, `in_window`). From round 1 also read: for a factor the regions holding it and its
   home and abroad rows with their lights; for a region its factor mix with the current names, its domains and
   `rejected`; for a domain its top factor and region.
3. Consult sources as needed (literature, curated databases, model knowledge). They inform the name and are listed
   in `sources`; they never add a gene to the citation.
4. Write one proposal per item: `label`, `genes` (from `evidence_genes` only, at least one distinguishing gene when
   you can), `term` (when the label is free text, an interface or a synonym the reference lacks), `confidence`,
   `note`, `sources`. `unknown` is a good answer when the evidence does not decide. A region label may be a tissue,
   an interface between two, or `unknown`; a factor name covers its home and its abroad.
5. Save `{"name", "build", "round", "proposals": {...}}` with the packets' name, build and round, merge it, and read
   the provisional count back to the user.

An independent pass (an annotator that saw none of the earlier passes) is merged with `--independent`: it goes under
`checks` and never changes the label.

## 4. The review page

```bash
cartoagent annotate view build <store> --regions <layer>=<part> [--regions <run>] [--packets <packets>.json] \
   [--evidence <out>] [--allu-order <order>.json] -o <dir>/view
cartoagent annotate view serve <dir>/view            # http://127.0.0.1:8765/annotate.html, this machine only
```

- One layer per source, on the hexagons of the first source (a source on another lattice refuses). The build records
  each layer's region ids and the domain ids in the Labels store, so notes on the page and `names merge` accept them.
- Per region: hexagons, Tissue sections, factor mix (mean posterior), program mix (top-factor share), specific genes
  (a tissue run: from its fit prep counts; a partition: its genes property or the packets'), Marker reference hits
  and rejected terms (with `--packets`), fine domains, label history and independent checks, lights per factor.
- **Compare with** puts two layers side by side (borders, contingency, ARI, nesting, per-region partners); the
  whole-map alluvial shows how regions split and merge across layers. Overlap is not correctness.
- Notes typed on the page are drafts; merge them as a pass of their own. A label set after the gate is not gated
  until the next round.
- Look at the page (or a screenshot) before you report on it.

## 5. CartoScope

The page's **queue for CartoScope** button (served pages only), or `cartoagent annotate view handoff <dir>/view
--layer <layer> --region <id>`, writes `<dir>/view/handoff/<layer>.<id>.geojson` (the region's outline in Catalog
coordinates, CartoScope ROI format) and a queue entry. **Nothing is uploaded.** Then follow
[cartoagent/cartoscope-handoff.md](cartoagent/cartoscope-handoff.md): a Bookmark file of the queued regions first
(skill `cartoscope-bookmark`); a live upload only when asked (skill `cartoscope-roi-geojson`):
`cartoagent cartoscope stage --dataset <ds> --roi <file>` prepares the upload; uploads are confirmed once per batch
(list the titles); every Bookmark save is approved on its own, always Unlisted. Record a saved Bookmark with
`cartoagent annotate view handoff-done <dir>/view --id <layer>.<id> --bookmark <url>` and in the note above the step it belongs to.

## 6. Stop and release

- `annotate stop` says stop (no label changed between the last two rounds and nothing is stale, or the budget is
  reached) or why the loop continues (changed labels, stale items, a first round, a changed build or lineage).
- Release only when the user says so:

  ```bash
  cartoagent names release <store> --version <n> --budget <B> --regions <layer>=<part> \
     [--verdicts <pair_verdicts>.tsv] [--ref <ref>.tsv] -o <dir>/release
  ```

  `--allow-open` (release while the rule says continue) only on the user's explicit word; it is recorded. A Label
  release is a local folder; draft names stay draft in it. Record its path in the note above the step that wrote it.

## Report each round

The pass numbers used; items proposed, merged and left provisional per kind; the gate's counts (contradicted, not
contradicted, unresolved, warnings) and any `RECOMMEND` line; factors per light and supported vs provisional; any
combine or sub-factorize and what went stale; the stop decision and its reason; the page's path. Call every name
draft, supported or provisional, never confirmed, and cite numbers from the files, not from memory.

## Ask the user when

- The Marker reference, the Anatomy reference or the round budget is missing.
- The gate prints `RECOMMEND revisit lambda / K`, or a factor's home and abroad read as two things (sub-factorize?).
- Two factors should be read as one (combine), or a release is wanted while the rule says continue.
- Any name should become approved.
