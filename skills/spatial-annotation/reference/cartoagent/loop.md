# The region naming loop: pass ledger, commands and failure catalogue

The code is the specification: `cartoagent/annotate/markerref.py` (packets, proposals, merge),
`cartoagent/annotate/gate.py` (the anatomy gate), `cartoagent/annotate/nametable.py` (status, rounds, stop,
release), `cartoagent/annotate/view.py` (the review page, region mode and the hand-off) and `cartoagent/labels.py`
(the Labels store). Where this page and a module docstring differ, the docstring is right.

## Two counters

- **Pass** (`--pass`): every write into the Labels store carries one (`annotate packets merge`, `annotate gate run`,
  `names merge`, `annotate combine`). Use a new, higher pass for every write. The gate counts *distinct passes* to
  decide that a term keeps failing.
- **Round** (`annotate round --round N`): a snapshot of every label after a full turn of the loop. Rounds are numbered
  0, 1, 2, ... with no gap. The stop rule compares the last two.

A ledger that works: round 0 names = pass 1; then per round i (i >= 1) the tags, the gate, the user's page notes,
the renames and any combine take the next five passes, and round i is recorded at the end.

| Round | Tags | Gate | Page notes | Renames | Combine | Round recorded |
|---|---|---|---|---|---|---|
| 0 | | | | pass 1 | | 0 |
| 1 | pass 2 | pass 3 | pass 4 | pass 5 | pass 6 | 1 |
| 2 | pass 7 | pass 8 | pass 9 | pass 10 | pass 11 | 2 |

A pass with nothing to write is skipped (the next write takes the next free number); never reuse a number.

## Commands per step

Round 0 (genes only):

```bash
cartoagent annotate packets <store> -d <ds> --ref <ref>.tsv --round 0 -o <dir>/packets_r0.json
cartoagent annotate packets merge <store> --proposals <dir>/names_r0.json --pass 1 --by <who>
cartoagent annotate status <store> -d <ds> --ref <ref>.tsv -o <dir>/status_r0
cartoagent annotate round <store> --round 0
```

Round i:

```bash
# tags (region_<layer> and domain proposals only)
cartoagent annotate packets <store> -d <ds> --ref <ref>.tsv --round <i> --regions <layer>=<part> \
   --verdicts <run>/home/pair_verdicts.tsv --kinds region domain -o <dir>/packets_r<i>_regions.json
cartoagent annotate packets merge <store> --proposals <dir>/tags_r<i>.json --pass <P> --by <who>
# anatomy gate (dry run first)
cartoagent annotate gate run <store> --anatomy <anat>.tsv --ref <ref>.tsv --regions <layer>=<part> --pass <P+1> --dry-run
cartoagent annotate gate run <store> --anatomy <anat>.tsv --ref <ref>.tsv --regions <layer>=<part> --pass <P+1> \
   -o <dir>/gate_r<i>.json
# the page, then the user's notes as a pass
cartoagent annotate view build <store> --regions <layer>=<part> --regions <run> \
   --packets <dir>/packets_r<i>_regions.json -o <dir>/view
cartoagent annotate view serve <dir>/view
cartoagent names merge <store> --labels <dir>/view/notes.json --pass <P+2> --by <user>
# renames (factor proposals only), built after the gate
cartoagent annotate packets <store> -d <ds> --ref <ref>.tsv --round <i> --regions <layer>=<part> \
   --verdicts <run>/home/pair_verdicts.tsv --kinds factor -o <dir>/packets_r<i>_names.json
cartoagent annotate packets merge <store> --proposals <dir>/names_r<i>.json --pass <P+3> --by <who>
# status, round, stop
cartoagent annotate status <store> -d <ds> --ref <ref>.tsv --verdicts <run>/home/pair_verdicts.tsv -o <dir>/status_r<i>
cartoagent annotate round <store> --round <i>
cartoagent annotate stop <store> --budget <B>
```

Release (on the user's go):

```bash
cartoagent names release <store> --version <n> --budget <B> --regions <layer>=<part> \
   --verdicts <run>/home/pair_verdicts.tsv --ref <ref>.tsv -o <dir>/release
```

With a tissue-domains run as the regions, write `--regions <run>` (or `--regions <layer>=<run>`) wherever
`--regions <layer>=<part>` appears above. Without a tissue-domains run there is no verdict table: leave `--verdicts`
out and every light reads grey (not measured).

## Which regions go where

| Input | Packets, gate, release | Review page |
|---|---|---|
| Domain partition (`domains partition`: classes and domains) | yes (`--regions LAYER=PARTITION.geojson`) | yes |
| A tissue-domains run (Tissue regions, small and rescued program domains, home check) | yes (`--regions RUN`; `--verdicts RUN/home/pair_verdicts.tsv` for the lights) | yes (`--regions RUN`) |

The page and the packets name a layer the same way (a partition: the file name before its first `.`; a run: its
name; or `LAYER=`), so a region id on the page is the id in the packets and the Labels store. A run's regions are
its stable beds (id = the bed number), its domains the kept thin units (T<n>) and the rescued large domains
(L<program>.<n>). The gate reads a run's own Tissue section ids (0, 1, ...; none for a one-section run) and outlines
its regions from their hexagons, so `--sections` and `--adjacency --touch-um` work on it as on a partition.

## The review page in region mode

- **Map**: one region layer at a time; *Show* switches between regions with fine domains, regions only, fine domains
  only, the top factor per hexagon, and regions coloured by label group. *Section* restricts to one Tissue section.
  Shift-click always selects the region.
- **Evidence**: per fine domain its kind, top factor, size and region; per region its hexagons, sections, specific
  genes, Marker reference hits and rejected terms (with `--packets`), factor and program mix with each factor's
  genes, light and current label.
- **Annotation**: the label history of the selected item (each pass with its evidence), the independent checks
  (other annotators and the anatomy gate) and your notes, which save as you type.
- **Compare with**: borders of A and B, a contingency table, ARI, nesting, the B partners of a clicked A region and a
  per-region alluvial; peel rounds when a layer's beds file has a `round` column.
- **Alluvial**: every ticked layer as one column; order by size, by barycentre sweeps, or by a precomputed ordering
  (`--allu-order`, for example from wompwomp).
- **ROI overlay**: load a GeoJSON in Catalog coordinates (an ROI exported from CartoScope) to see which regions it
  covers. The file stays in the browser.

## Failure catalogue

| Symptom | Cause | Fix |
|---|---|---|
| `packets merge`: "kind 'region_<layer>' has no packet in round 0" | region labels proposed from round-0 packets | regions start at round 1 |
| `packets merge`: "cited gene(s) ... are not in its evidence_genes" | a gene the packet did not show | redo the pass on the packet; never widen the evidence by hand |
| `packets merge`: "confidence ... is reserved" or "'\|' in ..." | `approved`, `stale`, `combined` or `anatomy_gate...` written by the agent, or a `\|` in term, note or sources | fix the proposals file |
| `packets merge`: refuses a factor | the user approved its Names table row | record a second opinion with `--independent` |
| packets, gate or page: "the store holds labels of partition ..." | the partition was remade (another smoothing, floor or cut) | move the store aside as a record and start at round 0 again, with the old names as evidence for the agent, not as merged labels |
| page: "labelled ids ... are not in this source" | another partition or run under a layer name the store already labelled | name the new layer differently (`LAYER=PATH`), or move the store aside |
| page: "rows have no hexagon within ... another hexagon lattice" | two sources on different hexagon lattices (another model or prep) | give sources of one Model's hexagons only |
| page: "factors ... are not labels of the store ... another Model" | the store belongs to another Model than the regions | use the store of the regions' Model |
| page, packets, gate or release: "the home stage has not run" | a tissue-domains run that stopped early | `cartoagent tissue-domains run <config>` through home |
| gate: "sections [...] hold regions but have no anatomy row" | a run with several Tissue sections, an Anatomy reference without a row per section | add a row for each section id the run lists (`<run>/sections/sections.tsv`) |
| page: "--packets ...: build ..." | packets of another store or build | rebuild the packets for this store |
| page: region genes "not measured" | a partition without a genes property, no packets and no tissue run | add `--packets`, or a tissue run of the same hexagons |
| page: the button says it needs `annotate view serve` | the page was opened as a file | serve it, or run `cartoagent annotate view handoff` |
| hand-off: `too_big` | the outline is over one Bookmark item (400 KB) | split the region (define-regions) or show a coarser layer |
| `annotate gate run`: many `unresolved` | free-text labels with no declared `term` | have the annotator declare the term, or accept that the gate cannot judge them |
| `annotate round`: "the next round is N" | a skipped or repeated round number | record round N |
| `names release`: "labels changed since round N" | a merge after the last round | record a round, then rerun `annotate stop` |
| `annotate stop` keeps continuing on stale items | a combine or sub-factorize left dependents stale | tag them again in the next round |

## What this does not establish

- That a named region is that tissue. The gate only removes labels the Anatomy reference rules out.
- That a supported name is right: it cites genes the factor distinguishes by, nothing more.
- That a green light makes a name true: the light is about place, the support about the name.
- That the loop converged to the best names.
