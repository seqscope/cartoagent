# Multi-species FICTURE2 runs

How to run cartloader and FICTURE2 on chips that carry more than one species (a barnyard reference, or two species'
tissue on one chip) and on chips that carry many Tissue sections, without the failures that finish with exit 0.

It was written from a Stereo-seq run (SAW `count`, cartloader `feature_run_together`, FICTURE2) on four chips with
two species, and is organised around what went wrong, because on this pipeline almost nothing fails loudly: the
expensive mistakes returned exit 0, wrote plausible outputs and were caught only by an independent check. Nothing
here depends on the biology or on Stereo-seq; it is all tool behaviour. §1 applies to any cartloader run on a
reference with more than one species, §3 to any chip with several Tissue sections.

**Status**: written against SAW 8.2.2, cartloader (`feature_run_together`) and FICTURE2 as of 2026. The feature-key
behaviour in §1 comes from one version of cartloader's `sge_helper` platform table; check it against the cartloader
you run and its upstream docs.

Scope: SAW `count` → cartloader ingest → FICTURE2 → PMTiles → a local Catalog directory → `cartoagent info`.

## 1. cartloader keys features by gene name

This is the most important point of the guide.

`sge_convert` builds its feature list from **`gene_name`**, and uses `gene_id` only where a gene has no name. For
`bgi_stereoseq` this is hard-coded, for a good reason: gene symbols are what CartoScope shows, and the
exclude-feature patterns (`Gm[0-9]`, `mt-`, `Rps`, `Rpl`) are written for symbols.

That is right for one species. With two, **orthologous genes are summed into one feature**. Measured on a human
(GENCODE) plus quail (NCBI RefSeq) barnyard:

| | count |
|---|---|
| gene ids in the GEF | 74,787 (all unique) |
| unique gene names | 61,151 |
| **keys shared by both species** | **13,116** |
| share of counts on shared keys | **70%** of a whole chip; 56–72% of single-species crops |

A second effect: **NCBI RefSeq GTFs often have no `gene_name` attribute**, so those genes are keyed by `gene_id`. The
feature list then mixes symbols for one species (`TSPAN6`) with ids for the other (`LOC146757432`), and a collision
happens wherever one species' name equals the other's id.

### What you will see

- **A feature list built on `gene_id` matches nothing.** The run stops with
  `ERROR: no feature survived the filters (universe: multi.union_features.tsv, 60971 features)`.
- **The other species' list seems to work, which is worse.** When a species' `gene_id` is its feature key, an
  id-based list matches, the run finishes, writes PMTiles and looks fine, while most of its features carry both
  species' counts. A check such as "no `ENSG` ids in the model" passes and proves nothing, because the other
  species' features appear as symbols, not as `ENSG` ids.
- **It cannot be repaired afterwards.** `transcripts.unsorted.tsv` stores the feature as a plain string per row
  (`X Y gene count`, e.g. `280.00 6446.50 AHI1 1`). Both species' rows already read `AHI1`; only the sum is left, and
  no renaming afterwards recovers the split.

The same holds for any Catalog built this way. If `cartoagent info <catalog> -g <gene>` finds one feature for a gene
both species carry, its counts and every factor that uses it may be a sum of two species.

### The fix: ingest on `gene_id`, rename, then model

The rename has exactly one place it can go, so the run has three phases:

```
A   run_together --skip ficture,cells,cartload,images \
        --colname-transcript-feature geneID          # ingest only; ids stay unambiguous
B   <your rename script> --out-dir <run dir>         # ids -> "<species>.<symbol>"
C   run_together ...                                 # make skips ingest (its mk/sge.<chip>.done marker exists)
```

- `--colname-transcript-feature` is passed through to `--csv-colname-feature-name`. Check with `--dry-run` that the
  `sge_convert` line it prints carries the option, and that skipping the later stages really leaves an ingest-only
  plan. Both are one-line checks, and both have been wrong.
- Phase B must **stop with an error if nothing maps**. A rename that maps nothing is exactly the case where ingest
  fell back to `gene_name`; a silent no-op there costs the whole run.
- Prefixing to `human.SOX2` / `quail.LOC146757432` also shows the species in every factor's top genes, turns the
  FICTURE2 feature filter into a prefix match instead of a 60,000-line list, and keeps a later reader from confusing
  the two. **Prefix the include list too**: an unprefixed list against prefixed features gives the silent zero
  again.

### Better: prefix when you build the reference

If you build a new reference, give both `gene_id` and `gene_name` a species prefix in the concatenated GTF. Then no
collision can happen anywhere downstream and none of the above applies. It is not an option only when the counts
already exist and aligning again would cost too much.

### Best: one reference per species

When the question allows it, align each species to its own reference. One species in the index means one species
in the GEF, and no shared key can exist. Everything above is a workaround for not doing this.

## 2. Multi-species references: assert what you rely on

A barnyard reference separates the species **only if their `gene_id` sets do not overlap**: the GEF keys expression
by `gene_id` alone and has no species column. If two species share an id, the aligner merges them and every species
call downstream is wrong, with no error anywhere.

One build passed only by luck of naming conventions: GENCODE uses versioned accessions (`ENSG00000000003.16`),
RefSeq bare symbols (`ARMC4`). Two RefSeq annotations would collide outright, and the gene *names* of those same two
species already collide 12,750 times.

- **Check the ids before building the index.** Extract `gene_id` per species prefix and stop on any overlap. It takes
  seconds and runs before an index build of several hours.
- **Check that the built index holds every species you declared**, by reading `STAR/chrName.txt` from the index
  itself, never from a done-marker. For a single-species index, check the converse: no contigs outside the expected
  prefix, so a barnyard index cannot pass as single-species. Only the diagonal of the truth table passes.

Two traps when diagnosing:

- **Matching on the wrong key looks like a disaster.** Comparing GEF `geneID` with GTF `gene_name` reported "99% of
  counts unclassifiable"; it was an artefact. The unmatched examples gave it away: they were `ENSG…` ids. Look at
  what failed to match before you conclude anything from a match rate.
- **Assign species by `gene_id`, never by `gene_name`** (§1).

## 3. Splitting a chip into Tissue sections

A chip with many Tissue sections must be split before any per-section number means anything. cartoagent does this
with `cartoagent sections detect` and the `skills/section-identification/SKILL.md` skill (mask, split, rejoin,
number, review, one ROI per Tissue section). What follows is why the recipe has the shape it has.

Three masks are available, and each fails in its own way:

| Mask | Failure |
|---|---|
| matrix tissue cut (count density) | a diffuse background lawn **joins** Tissue sections: on one chip 43% of bins had at least one count, and all sections merged into one blob at every threshold |
| nucleus or cell-bin centroids | a morphological opening on sparse points **cuts thin parts off** sections |
| the vendor's tissue-cut image mask | correct outlines, but **joins sections that touch** |

No single threshold fixes both directions. On one chip, neighbouring Tissue sections were at least 846 µm apart while
fragments sat 56–177 µm from their parent; on another, real neighbours were only about 200 µm apart. **The
distributions overlap between chips**, so a global distance or area cut that fixes one chip breaks another.

The recipe that worked:

1. **Extent** from the vendor's image-derived tissue mask: no lawn, no cut-off parts, and insensitive to its own
   threshold anywhere between 0.1 and 0.5 coverage.
2. **Separation** from connected components of the nucleus mask, which stop at section borders where the image mask
   does not.
3. **Split** an extent component only where it holds two or more cores of comparable size. This is a ratio without
   a scale, because absolute scale is what differs between chips: a detached piece is a few percent of its parent,
   two touching sections are within a factor of a few. A component without a core stays whole (a small real section
   is not deleted for being too small to seed), and the split stays inside the component (a core cannot take tissue
   from a neighbour).
4. **Rejoin** pieces of one Tissue section that the grid still separates, by single linkage on the edge-to-edge gap,
   with the threshold **read from each chip**: sort the nearest-neighbour gaps of the pieces and cut at the largest
   multiplicative jump. Multiplicative, because within-section and between-section gaps differ by a factor, not by a
   constant. Single linkage, because a section broken into a chain of six pieces rejoins without any one gap
   spanning the whole section.

Checked against a hand-curated grouping of one chip: **1770 of 1770 pairwise agreements**, every group identical,
not only the same count. The per-chip thresholds came out 430, 205, 58 and 50 µm: a five-fold spread, which is the
case against a global constant. (`cartoagent sections pin` keeps such a reviewed grouping as a test.)

Checks that caught real errors:

- **Report the share of counts inside Tissue sections.** It rose from 78% to 91% and from 67% to 77% when the mask
  improved. A segmentation that looks cleaner while dropping tissue is worse.
- **A Tissue section can have tissue and nuclei and no transcripts.** Give it a third class, `undetermined`, rather
  than a forced yes or no; folding it into the majority invents a section and biases what you compute from the
  class.
- **Check the count against an independent source.** The collaborator's own count of mounted sections was about half
  what detection reported, which is how the over-segmentation was found. Detection agreeing with itself is not
  evidence.
- **Know which ids you compare.** Detection order and the reordered ids of a plot are different numberings. An early
  analysis paired them wrongly and produced a plausible, entirely artefactual statistic. cartoagent keeps detection
  ids (S01, S02 ...) apart from reviewed reference ids (`sections catalog`) for this reason.

## 4. Assigning a species to each Tissue section

- **Use the exon-restricted fraction, not total counts.** One species' gene models often take up the other species'
  unspliced reads: those loci are about 0% exonic and can make up most of the apparent cross-species signal on a chip
  without the second species. Restricting to exons removes that annotation artefact without changing the reference,
  and leaves the conserved-CDS floor that really has to be subtracted.
- **Chips without the second species give the cross-mapping floor, but check that they really lack it.** One
  designated negative control carried two Tissue sections of the other species, found by per-section assignment and
  confirmed independently. Its chip-level average as the floor would have folded real signal into the floor,
  silently.
- **Take the floor from the Tissue sections assigned to the expected species**, not from a chip average: a chip
  average assumes the annotation is complete, and segmentation lets you check that.
- **Report the margin, not only the call.** A cut at 0.5 inside an empty gap 0.5 wide is a different claim from one on
  a knife edge; plot it so a reader can see which.
- A check that does **not** separate the classes, recorded so nobody repeats it: the exonic fraction of the
  cross-species signal itself is about 0.87–0.90 in both classes. It shows the floor is conserved CDS rather than an
  intronic artefact, and says nothing about tissue against artefact. Gene identity does: a hot spot is a handful of
  conserved housekeeping genes; real tissue is thousands of genes, and its top list matches a known positive
  section's rather than the same chip's background.

## 5. Runtime: measure each stage

A runtime estimator projected about 33 h for a sweep that took about **95 min**, 20 times less. Its main anchor was a
fixed per-cohort cost taken from a 30-section cohort that never scaled down to a 2-section one, and it had no term
at all for tiling, which turned out to be the largest cost.

Anchor on the `mk/*.done` marker times of a real run instead: they give each stage's wall-clock time for free, and
they are the same markers that let a run resume. Measured for one cohort (2 chips, one hexagon width, four factor
counts):

| Stage | Wall time | Grows with |
|---|---|---|
| ingest (`gef2gem` → `sge_convert`) | 55 min | chips × counts |
| FICTURE2 multi (prepare + train) | 71 min | the cohort's data volume × widths |
| FICTURE2 cells | 15 min | cohort |
| `run_cartload2` (PMTiles and Catalog) | 127 min | chips × models |

Name what each stage grows with rather than scaling the total. Widths and factor counts do not scale alike:
`multi_prepare` runs once per (cohort, width), so more factor counts are nearly free and another width is not.

## 6. Running long jobs

General rules; each one cost time on this run.

- **Never write to a script a running job is executing.** Bash reads a script as it goes and keeps a byte offset;
  rewriting it mid-run drops the interpreter into the middle of a token. Copying a file over it, pushing it to a
  remote host and saving it in an editor all count. Write `<name>_v2.sh` and point the launcher at that.
- **A missing session looks the same as a finished one.** Test a positive done-marker for completion, never the
  absence of a process. A watcher must cover every end state (success, failure, stall, gone), or silence looks like
  progress.
- **`bash -n` checks syntax, not run time.** `local a="$1" b="$DIR/$a"` parses and then fails under `set -u`, because
  every right-hand side expands before any assignment. Test the path that runs. If your own shell is zsh, remember
  that it does not split unquoted expansions: a loop over `$FLAGS` behaves differently there than in the bash script
  you test, and can report a false failure.
- **Read the tool's own tally.** A slide generator silently dropped slides and figures and said so only in its
  "Generated N slides with M images" line. Compare whatever count a generator prints with what its input declares.
- **Quoting through many layers fails silently.** A five-stage chain inlined through several remote-shell, sudo and
  tmux layers returned success, created no session and wrote no log. Copy a script file and give the launcher one
  path.
- **Pin the working directory in the script, per job.** Every path given to `saw count` was absolute, but snakemake
  creates its work directory relative to the current directory: a run launched from an inherited directory died
  after 28 s with `PermissionError`, after about 40 min of data staging. With `--nolock`, two jobs that share a work
  directory have nothing stopping them colliding.
- **Move failed builds aside; do not delete them.** A superseded build is the comparison that shows what a fix
  bought.
- **A dry-run check must accept "planned or already done".** A gate that required a stage in the plan failed a
  healthy resume, because make leaves out stages whose markers exist.

## 7. cartloader facts worth knowing first

- **Cloning a conda environment does not build the compiled submodules.** You find them one failed run at a time
  unless you list them: `grep -rhoE 'submodules/[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+' --include='*.py' cartloader/`.
- **A passing `--dry-run` checks the plan, not the tools.** It only writes the Makefile; a missing binary shows up
  only when the step runs.
- **`--skip images` may be required.** The image stage defaults to a `geotiff2pmtiles` binary that is not a declared
  submodule and has no public repository. Build the basemap separately with the gdal method, and copy the exact
  command (including georeference bounds, which exist only once the model has its coordinate space) from the
  generated Makefile rather than rebuilding it from the docs.
- **Cell-layer inputs must cover the same area as the matrix.** If you crop the bin-level matrix, drop the cell layer
  rather than pairing a whole-chip cell file with a cropped matrix; `run_together` builds the bin-only plan when the
  cell input is absent.
- **Give each run its own markers.** Fixed `done` / `failed` names in a shared work directory let a second
  configuration overwrite the first one's result, and that result is what a driver reads to decide success.

## 8. Before you launch

1. The species' `gene_id` sets do not overlap: checked, not assumed.
2. The built index holds every declared species and only those, read from `chrName.txt`.
3. The feature key is decided **before ingest**. With several species: ingest on `gene_id` and rename, or prefix
   when you build the reference. Renaming after ingest is impossible.
4. Every feature list overlaps the feature set by a non-zero count: checked before launch.
5. The Tissue-section split is checked against something outside the detector.
6. Each stage's runtime comes from marker times of a real run, not from a projection.
7. Every long job has a positive done-marker, a watcher that covers every end state, and a versioned script path so
   it cannot be edited mid-run.

## 9. The result: a local Catalog

`run_cartload2` (phase C) writes `catalog.yaml` and its PMTiles into the run's output directory. Check it as in
[the cartloader guide](cartloader-docker.md#step-2-check-the-catalog-is-complete), then open it:

```bash
cartoagent info /path/to/run/cartl/<sample-id>
cartoagent info /path/to/run/cartl/<sample-id> -g human.SOX2,quail.SOX2   # both species' copies are separate features
```

On this machine, point `-d` at the Run directory itself (`/path/to/run`, which holds `fic/` and `cartl/`) to use the
fic route: commands read the FICTURE2 output directly, which is faster, and `--source pmtiles` reads the Catalog
instead ([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

Uploading the Catalog to S3 is not a step of this guide: cartoagent never writes to S3
(`docs/adr/0001-public-catalogs-only.md`). If you publish it, you do so yourself, with your own credentials.

To split the Sample into Tissue sections, follow `skills/section-identification/SKILL.md`.
