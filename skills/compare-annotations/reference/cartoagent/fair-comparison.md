# Making a layer comparison fair

Reviewers check these. State each one in the report.

## Granularity

- The number of labels a layer resolves in a region mostly follows how many labels the method has. Compare at
  matched resolution: a program Model whose K is close to the number of cell clusters, and show a ladder of Models
  (e.g. the Catalog's K = 10, 24, 48) next to the cell layer.
- Lead with what is spatially resolved (maps, gene evidence), not with label counts.

## Label sets

- A reference-based or external method can only call the classes it has. Check its label list (`info --factors
  <layer>`) before interpreting a catch-all: if it has no immune class, "Other" inside an infiltrate is
  automatic, not a finding.
- Read the cell clusters' genes as carefully as the programs': a cluster named after a cell type can be a mixed
  profile.

## Who drew the outlines

- ROIs detected from one layer's labels favour that layer. Repeat on outlines from the other layer
  (`roi detect -l <cm> -k <K,K>` on the per-pixel cluster decode, or `-g <markers>`), or on user-drawn regions,
  and report both.
- Tight detected circles exclude capsules and borders; check with a buffered copy (`roi make --from ... --buffer`).

## Coverage

- Quote `coverage` (composition) and `both_coverage` (crosstab) for every layer. If a method leaves many
  molecules unlabelled, find out why (thresholds, molecules outside cells) before presenting coverage as a
  result.
- Different tissue types differ in molecule density; give molecules per µm² (`n_molecules` / ROI area) when
  comparing regions.

## Matching labels and marker shares

- Fix each Gene set's matching labels with the user **before** reading the shares, and record them in the
  gene-sets file. Choosing them after seeing which layer scores well biases the comparison.
- A layer with more labels can split a marker class over several of them; compare at the level of label groups
  when the layers' granularity differs, and show the per-label bar beside it.
- Put the marker ceiling next to every per-cell share: a cell layer below its ceiling has room to improve; a pixel
  layer above it shows a limit of one label per cell, not a better clustering. Details:
  [marker-shares.md](marker-shares.md).

## Reading a misassignment claim

A claim "segmentation calls region X cell type A, the pixel programs say B" needs:
1. the crosstab: A's `frac_of_a` mostly on B's program, in this ROI and in comparable ROIs;
2. A's own counts in the ROI (`pseudobulk -l <cm>-cell --hard` column for A, or `markers -r <roi> -l <cm>-cell`):
   B's genes outnumber A's canonical genes;
3. raw gene maps (`draw genes`) showing B's markers where the A cells are;
4. the whole-Sample colour table, so A is not coloured like B by construction.

## Resolution summary (aggregation only)

From `composition.tsv` and `crosstab.tsv`, per ROI and layer: coverage; labels ≥ 5% and ≥ 1%; effective number of
labels (exp of the Shannon entropy of the fractions); top 3 labels; for each A label ≥ 5% of the ROI how it
splits over B labels ≥ 5%; for each B label ≥ 5% which A labels contribute ≥ 10%. Write sentences with numbers,
e.g. "In <roi>, segmentation assigns 60% of molecules to one leukocyte cluster; the programs split it into T
(39%) and B (33%)". This is arithmetic on the tables, no new test. `resolution_summary.py` (beside this page) computes these
tables from `composition.tsv` and `crosstab.tsv` (ROIs keyed sample/roi when the tables hold several Samples).
