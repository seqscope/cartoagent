# Three models of one kidney section: glomeruli and an immune infiltrate

> Status: draft · created 2026-11-04, re-annotated 2026-11-05 · Datasets and skills: see `runbook.yaml` · all
> factor and cluster names are **draft names** until the user approves them
>
> **Summary page:** [summary/report.html](summary/report.html), a self-contained local page (open it in a
> browser) with the claims and their status, every number read from its table, the figures, the interactive
> Sankeys, the old-vs-new names table and the open questions. Built from `summary/report.yaml` by `run.sh`
> section 14.

The question was how three models of one Xenium kidney section characterize glomeruli and an immune infiltrate:
the 48-factor pixel-level LDA (t12-f48), a projection of 31 snRNA-seq cell types (scres1), and Xenium Ranger's
cell clusters. In the **immune infiltrate, t12-f48 is the clear winner**. Its mean marker F1 over eight immune
cell types is 0.47, against 0.26 for snRNA-seq and 0.18 and 0.19 for Xenium Ranger. It resolves four of the eight
types (T, cytotoxic T/NK, B and plasma cells) and has its own factors for proliferation and IFN-γ response; the
other models resolve none of the eight. In the **glomeruli there is no clear winner**: t12-f48 (0.77) and Xenium
Ranger's clusters decoded per pixel (0.76) are tied, ahead of snRNA-seq (0.70) and Xenium Ranger's segmented
cells (0.63). The results come from one section, five glomeruli and one infiltrate.

The second round (2026-11-05) **re-annotated every layer without the Catalog's names**. The Catalog's AI names
were contradicted by the genes for 20 of 127 labels. t12-f48's factor 31, the Catalog's "StromalFibroblastProgram",
is glomerular epithelium (draft name "Glomerular epithelium, podocyte-like"; Verifier: UNCERTAIN, second best
parietal epithelial cells): it holds 90% of the podocyte proxy genes and concentrates at the glomerular edge, but
these genes and its placement do not separate podocytes from parietal epithelium.
The scores do not depend on names, so they did not change; the figures now show the new names with factor numbers.

## Prompt

2026-11-04 (also in `prompts/2026-11-04-compare-models.md`):

> I want you to look at this particular dataset :
> s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml
> and answer to the following prompt:
>
> This dataset has five different projections. xeniumranger (from Xenium Ranger cell segmentation), snRNA-seq
> projection, and three LDA projections (t12-f10, f12-f24, f12-f48). I want you to compare t12-f48
> (FICTURE2-LDA-48), snRNA-seq (FICTURE2-snRNA), xeniumranger, focusing on (a) glomeulri, and (b) immune
> infiltration region in the middle. I want you to objectively compare (i) how well key cell types and gene
> programs are characterized for each region (glomeruli and immune infiltrate sepatately), (ii) how similar and
> different each model's characterizations when comparing the pixel level inference, and (iii) what are
> advantages and disadvantages of characterizing glomerular and immune cell types and gene programs. If there is
> a clear winner state so, if not, please described more details of your quantitative evaluations.

2026-11-04, after the first round (also in `prompts/2026-11-04-redo-annotations-figures.md`):

> I don't like current visualization. If you see the miniagent examples, there are many useful visualizations,
> including dotplots, sankey plots, cross-tab (prob-dot) plots, and I do not see many here. I do see sankey plots,
> but I want you to provide factor number to make sure that we know which factor we are talking about. I do think
> that factor 31 should be podocyte, but maybe your annotation is outdated? [...] Try to redo your annotations
> without relying on the default annotation in the cartostore that is using outdated annotations. Provide a
> summary comparing old and new annotations so that we can see how the annotations were updated.

## How the prompt was handled

### What was compared

The Dataset is one Xenium section of an IgA nephropathy kidney: 377 genes, 3,266,118 molecules,
1830 × 7945 µm. It is not in the CartoStore index, so it is read from its Catalog URL (Alias `kidney-sc`). The
three models in the prompt give four ways to label each molecule:

| Layer | Model | How it labels a molecule |
|---|---|---|
| `t12-f48` | FICTURE2 LDA (a topic model) with 48 factors, learned on this section without segmentation | its most likely factor at that pixel |
| `scres1` | FICTURE2 projection of 31 snRNA-seq cell types (fixed reference profiles) | its most likely reference type at that pixel |
| `xeniumranger` | Xenium Ranger's 24 cell clusters, their profiles decoded per pixel | its most likely cluster at that pixel |
| `xeniumranger-cell` | Xenium Ranger's 24 cell clusters, by segmentation | the cluster of the segmented cell that holds it |

Using Xenium Ranger's clusters twice separates the effect of the cluster profiles from that of segmentation.
Throughout, each molecule takes its single most likely label (`--hard`). Every layer labels at least 97% of the
molecules in every region ([composition](summary/regions.composition.tsv)). A label is written K*n* or *n*:name;
the number means nothing outside its model. The 24-factor LDA of this section (t12-f24), which has as many labels
as Xenium Ranger, was scored as a check; it is not one of the compared models.

### Keeping it objective

"Objectively" was taken to mean that no model may define the regions it is scored on, or the truth it is scored
against:

1. **The regions come from marker genes alone** (`roi detect --target genes`), with no model involved.
2. **The cell types come from canonical marker genes** in the panel ([markers.tsv](summary/markers.tsv)).
3. **Scores ignore label names.** A label is judged by the molecules it holds; names only help the reader.
4. **Names come from the evidence, not the Catalog** (second round, below).

Limits: the genes that find the regions overlap the scored marker sets (raising every model's capture); the
mesangial set was chosen from the same five glomeruli; detection by marker genes finds intact glomeruli only; the
models have different numbers of labels (48, 31, 24).

### How the run went

1. **Maps first.** Maps of the whole section showed the infiltrate in the middle and round glomeruli.
2. **Choosing the genes.** The panel lacks every usual podocyte marker (NPHS1, NPHS2, PODXL, WT1); PDPN, GPRC5A,
   SNCA and IGF1 outline the glomeruli instead.
3. **Model-free detection.** A gene target was added to `roi detect` (`--target genes`). A first try with PTGDS
   also picked up the capsule and fibroblasts; adding the glomerular capillary genes fixed it.
4. **Scoring** from pseudobulk tables, then reading maps, flows and per-label marker genes.
5. **Independent review** of the scoring found that one- and two-gene sets looked specific in unrelated labels
   and that models splitting a cell type were penalised; the scoring was revised. Both winner calls held.
6. **The user found the figures and names lacking** (second prompt). The Catalog's names are AI aliases written
   before this analysis, and the first round had to quote them. cartoagent then ported the rest of miniagent,
   carto-ops and cartloader's annotation tools (Tiers 2 and 3), and this Runbook was redone with them:
7. **Re-annotation** of all four layers by an Annotator that never saw the old names, checked by an independent
   Verifier (below). Five labels got a class change or a correction the user should decide on.
8. **New figures:** marker dot plots, marker-share bars, crosstab dot plots and Sankeys with factor numbers on
   every node, all drawn with the new draft names.
9. **Factor 31.** The Verifier downgraded the Annotator's "Podocytes" to "podocyte-like glomerular epithelium"
   because podocytes and parietal cells cannot be told apart by these genes. A radial profile and the maps were
   added to test where the factor lies.

### Finding the regions

**Glomeruli.** The signature is the four podocyte proxy genes plus the capillary genes EGFL7, RAMP2, CD34,
PECAM1 and ECSCR. Detection found five glomeruli, with radii of 58 to 87 µm and 57,944 molecules
([table](summary/glomeruli.rois.tsv)); all five sit on glomeruli in the maps.

**Infiltrate.** 33 pan-immune genes, a smoothed blob detection restricted to the middle of the section.
`infiltrate_01` covers 0.168 mm² and holds 187,586 molecules, 35% of them from immune genes
([table](summary/infiltrate.rois.tsv)).

![The section with the five glomeruli and the infiltrate (t12-f48 map, rotated 90°)](summary/regions.webp)

### Re-annotating the labels (old vs new names)

Skill `annotate-factors`, the cartloader scheme (prompt joint.v2) with Claude Code agents in place of the API:

1. `cartoagent annotate evidence` for each layer (organism human, tissue "kidney (IgA nephropathy study)"; the
   glomeruli and the infiltrate as ROI groups): each label's marker genes, specificity, abundance, ROI shares,
   the segmented cells it lies in and its spatial neighbours. scres1 was read as cell types (`--mode cell_type`).
2. **The Annotator**, a separate agent per layer that was not allowed to open the Catalog's names or this README,
   wrote one JSON answer per layer ([annotations/](annotations/)). `annotate apply` checked it (every label once,
   no gene cited that is not shown for that label).
3. **The Verifier**, another separate agent per layer told to refute each name, re-read the evidence
   (`annotate verify`) and gave each label a verdict ([verdicts](annotations/)). Its corrections are final; a
   class disagreement goes to the user.
4. `apply_verdicts.py` carried the 16 Verifier corrections into the answers, and `annotate apply --names-out`
   wrote the **draft** rows of the Names tables in [names/](names/). `runbook.yaml` lists the tables, so every
   command of this Runbook shows them with `--draft-names`.

**What changed** ([full table](summary/annotations.old-vs-new.tsv): old AI alias, Annotator, final name, verdict,
key genes and a note for every label; the reading of each change is in [names-changes.tsv](names-changes.tsv)):

| Layer | Labels | Same | Refined | Renamed (old contradicted) | Now unresolved | Verdicts: reliable / real-but-unstable / uncertain / noise |
|---|---|---|---|---|---|---|
| t12-f48 | 48 | 17 | 20 | 7 (4) | 4 | 31 / 10 / 4 / 3 |
| t12-f24 | 24 | 6 | 10 | 7 (7) | 1 | 18 / 2 / 3 / 1 |
| xeniumranger | 24 | 5 | 13 | 4 (3) | 2 | 15 / 3 / 4 / 0 (2 not verified: too few markers) |
| scres1 | 31 | 4 | 13 | 14 (6) | 0 | 15 / 7 / 9 / 0 |

The changes that matter for this question:

| Layer | K | Old (Catalog AI alias) | New (draft) | Why |
|---|---|---|---|---|
| t12-f48 | 31 | StromalFibroblastProgram | Glomerular epithelium, podocyte-like (PDPN+ GPRC5A+) | PDPN, GPRC5A, SNCA, IGF1 exclusive to it; at the glomerular edge; Verifier: UNCERTAIN (below) |
| t12-f48 | 12 | LymphaticEndothelium | Venous peritubular endothelium (DNASE1L3+ ACKR1+) | venous genes, not lymphatic |
| t12-f48 | 34 | GlomerularEndothelium | TAL and peritubular mixed program (UMOD+ HEMGN+) | UMOD-led, not glomerular |
| t12-f48 | 26 | InjuredEndothelialStressProgram | Tubular injury stress program (ADAMTS1+ SST+ EDN1+) | on injured and TAL cells |
| t12-f48 | 44–47 | four AI names | Unresolved (45–47 NOISE) | unrelated genes, no coherent company |
| t12-f24 | 21 | Pericyte | Mesangial cells (glomerular PDGFRB+ IL1RL1+) | 71% of its mass in the glomeruli |
| t12-f24 | 7 | GlomerularEndothelium | ACKR1+ peritubular and venular endothelium | ACKR1, not glomerular |
| xeniumranger | 12 | ParietalEpithelialCell | Podocytes with glomerular spill-over | podocyte proxy genes exclusive to it |
| xeniumranger | 22 | MastCell | Mesangial-like glomerular cells mixed with mast cells | 61% of its mass in the glomeruli |
| scres1 | 19 | VascularSmoothMuscle | Stromal cells: fibroblast, VSMC/pericyte and mesangial | holds all stroma, 30% of glomerular mass |
| scres1 | 9 | DistalNephronNeuronalProgram | Residual sink for unmatched immune and cycling genes | takes LILRA4, S100A12, CPA3, TOP2A |
| scres1 | 26 | PodocyteProgram | Collecting duct-like CYSLTR2+ CCNO+ | no podocyte genes |
| scres1 | 13 | VascularSmoothMuscleCell | Connecting tubule SLC8A1+ | reference markers of connecting tubule |

For scres1, most reference markers are not on this 377-gene panel (20 of about 520 are); its labels are reference
cell types, several of which barely occur on this section, and four labels hold 82% of the decoded molecules.

**Factor 31: podocytes or parietal epithelium?** The Annotator named it "Podocytes (PDPN+ GPRC5A+)" (medium
confidence). The Verifier's verdict is **UNCERTAIN**, with the name "Glomerular epithelium, podocyte-like" and the
second best "Parietal epithelial cells". Its reason, verbatim: *"Podocyte identity is a proxy (canonical podocyte
genes off panel) and the spatial evidence does not separate podocytes from parietal epithelium: only 45.1 % of the
factor's mass lies in the glomerular ROIs (x25.4), against 78.6 % for the tuft program 27 it supposedly coats; 31
has about twice as much mass outside the ROIs as 27 (0.48 % vs 0.24 % of all counts), the pattern expected of
Bowman's capsule / periglomerular cells rather than tuft-bound podocytes. Its company also includes the tubular
stress factor 26 (x5.0). PDPN and GPRC5A pin glomerular epithelium, not podocyte versus PEC."* Two further checks,
neither of which settles it:

- **Radial profile.** The ROI edge (radius 1) is a circle fitted to a signature that includes the podocyte genes,
  so the profile cannot separate the outer tuft from the capsule. With that limit: factor 31 concentrates at the
  glomerular edge. Pooled, 29% of it lies within 0.8 radii, 54% between 0.8 and 1.2 and 17% beyond 1.2 (within
  crops of radius + 60 µm), and its profile peaks just beyond the ROI edge, slightly further out than the podocyte
  proxy genes (30%, 49%, 21%). The tuft program 27 and the mesangial-candidate genes peak inside (27: 58%, 37%,
  5%) ([zones](summary/glomeruli.radial-zones.tsv)).
- **The map of one glomerulus.** In glom_05 the podocyte labels of all three models (t12-f48 31, scres1 17,
  xeniumranger 12) form patches along the capillary loops and the outer surface of the tuft, on the tuft side of
  the dark ring of Bowman's space; the capsule beyond carries little. This is one glomerulus. Outside the five
  ROIs, factor 31 forms a few small clusters and scattered spots ([overview](summary/k31-overview.webp)), which may
  include glomeruli the detection missed.

So the evidence is mixed: the genes and the glom_05 map fit podocytes; the mass outside the ROIs and the radial
peak at the edge fit the Verifier's capsule / periglomerular reading. The name stays draft until the user decides.

![Radial profile around the five glomeruli: share of molecules / share of area against distance from the centre](summary/k31-radial.webp)

### (i) Scoring cell types and gene programs

[markers.tsv](summary/markers.tsv) lists disjoint marker sets per region: in the glomeruli the podocyte (4 proxy
genes), glomerular endothelium (9) and a candidate mesangial set (PDGFRB plus IL1RL1, CRHBP, TBX3, INMT, the
non-endothelial, non-podocyte genes ≥ 5× enriched in these glomeruli; [enrichment](summary/glomeruli.enrichment.tsv));
in the infiltrate nine immune cell types and three programs; in both, background lineage sets.

For each set, layer and label: **capture** (share of the set's molecules the label holds), **specificity** (share
of the label's marker molecules, over every set including background, that belong to this set; same-lineage sets
do not count against each other) and **F1**. The reported label has the highest F1. A set is **resolved** when the
labels it dominates hold at least half of its molecules. Cell types and programs are averaged separately; mast
cells (89 molecules) are left out of the means.

### (ii) Comparing the pixel-level labels

For each pair of layers, `cartoagent crosstab` counts the molecules that carry each pair of labels; NMI, ARI and
two one-way measures ("A within B" = 1 when A subdivides B) summarise it
([agreement](summary/pairs.agreement.tsv), [best matches](summary/pairs.best-match.tsv)). Crosstab dot plots,
Sankeys and marker-share bars draw the same tables. `cartoagent compare-models` compared the gene profiles.

## Results

### (a) Glomeruli

**(i) t12-f48 and Xenium Ranger's pixel decode are tied.**

| Marker F1 (best label) | t12-f48 | snRNA-seq | Xenium Ranger, pixels | Xenium Ranger, cells | *t12-f24 (check)* |
|---|---|---|---|---|---|
| Podocyte | **0.76** (31) | 0.67 (17) | 0.71 (12) | 0.56 (12) | *0.73 (16)* |
| Glomerular endothelium | 0.79 (5) | 0.65 (25) | **0.83** (19) | 0.69 (19) | *0.87 (10)* |
| Mesangial (candidate) | 0.77 (27) | **0.78** (19) | 0.76 (22) | 0.65 (22) | *0.82 (21)* |
| **Mean** | **0.773** | 0.700 | 0.764 | 0.630 | *0.808* |

([scores](summary/glomeruli.scores.tsv), [means](summary/glomeruli.summary.tsv),
[per glomerulus](summary/glomeruli.per-roi-f1.tsv): t12-f48 ahead in three, the pixel decode in two, no gap
above 0.04; Xenium Ranger's segmented cells behind both in all five; snRNA-seq behind the pixel decode in all
five and behind t12-f48 in four: in glom_03 it is ahead of t12-f48, 0.773 against 0.758.)

The dot plot shows what each model makes of the glomerulus. In t12-f48, the podocyte-like factor 31, the tuft
program 27 and capillary endothelium 5 each hold most of one block of marker genes (27 falls just short of the
score's ownership rule: its mesangial-set enrichment is 1.9, below 2). snRNA-seq's podocyte label 17 is as
clean, but it splits the glomerular endothelium between 24 and 25, and the mesangial-candidate genes go to its
stromal catch-all 19. Xenium Ranger's cells keep podocytes apart (12) but mix the rest: 22 is mesangial-like with
mast cells, 19 endothelium with adipocytes, 17 thick-ascending-limb doublets.

![Glomeruli: marker genes (columns) by label (rows) of each model; dot area ~ sqrt(share of the gene's molecules within the model), colour = log2 enrichment against the model's other labels (draft names)](summary/glomeruli-dotplot.webp)

The marker-share bars give the same reading as one number per set: the share of the set's molecules in the label
named for it. Podocyte markers: t12-f48 90%, Xenium Ranger pixels 78%, snRNA-seq 67%, Xenium Ranger cells 57%.
Glomerular endothelium: 69%, 84%, 38% (snRNA-seq's split) and 65%
([table](summary/glomeruli.marker-shares.tsv)).

![Glomeruli: which label of each layer receives each marker set's molecules; the right column is the share in the label named for that cell type (draft names)](summary/glomeruli-marker-shares.webp)

![glom_05 in each layer: orange = the podocyte label; blue = the endothelial label holding most glomerular endothelium markers (snRNA-seq 25; its label 24 "Glomerular endothelium" is grey); green = the mesangial-candidate label; all other labels grey; the Xenium Ranger cells panel uses the xeniumranger colours (draft names)](summary/glomerulus-maps.webp)

**(ii) The two models learned from this section agree most.** t12-f48 and Xenium Ranger's pixel decode have
NMI 0.55 and ARI 0.49; snRNA-seq and the pixel decode 0.47 / 0.43; Xenium Ranger's two layers 0.43 / 0.47;
t12-f48 and snRNA-seq 0.38 / 0.33. The podocyte labels match closely: 97% of snRNA-seq 17 falls in t12-f48 31.
The main disagreement is the border between endothelium and mesangium: t12-f48's tuft program 27 holds 46% of
glomerular molecules and takes in Xenium Ranger's 22 (97% of it) and most of snRNA-seq's stromal 19 in the
glomeruli. On the measured genes, the glomerular profiles of t12-f48 and Xenium Ranger are nearly the same
(cosine 0.91 to 0.97); snRNA-seq's match at 0.41 to 0.53 ([similarity](summary/similarity.t12-f48.scres1.tsv)).

![Flows of glomerular molecules between snRNA-seq, t12-f48 and Xenium Ranger cells, with factor numbers (draft names)](summary/glomeruli-flows.webp)

![glom_05: t12-f48 (rows) against snRNA-seq (columns); dot area = share of the row label, colour = log2 observed/expected (draft names)](summary/glom_05-crosstab-scres1.webp)

### (b) Immune infiltrate

**(i) t12-f48 resolves the infiltrate; the other two models do not.**

| Marker F1 (best label) | t12-f48 | snRNA-seq | Xenium Ranger, pixels | Xenium Ranger, cells | *t12-f24 (check)* |
|---|---|---|---|---|---|
| T cell | **0.73** (13) | 0.52 | 0.44 | 0.49 | *0.65* |
| Cytotoxic T / NK | 0.63 (22) | 0.18 | 0.16 | 0.20 | ***0.65*** |
| Treg | 0.13 | 0.04 | 0.04 | 0.05 | *0.16* |
| B cell | **0.75** (17) | 0.39 | 0.38 | 0.35 | *0.52* |
| Plasma cell | **0.67** (23) | 0.17 | 0.16 | 0.15 | *0.64* |
| Macrophage / monocyte | **0.40** (15) | 0.28 | 0.22 | 0.20 | *0.39* |
| Dendritic cell | **0.37** (25) | 0.20 | 0.03 | 0.03 | *0.12* |
| Plasmacytoid DC | 0.05 | **0.31** (9) | 0.03 | 0.04 | *0.05* |
| **Mean, 8 cell types** | **0.467** | 0.261 | 0.183 | 0.188 | *0.398* |
| **Cell types resolved** | **4** | 0 | 0 | 0 | *3* |
| Proliferation (program) | **0.89** (38) | 0.25 | 0.02 | 0.03 | *0.03* |
| IFN-γ response (program) | **0.85** (40) | 0.54 (0) | 0.02 | 0.03 | *0.07* |
| CCL19 stroma (program) | 0.20 (20) | **0.33** (19) | 0.09 | 0.11 | *0.12* |

([scores](summary/infiltrate.scores.tsv), [means](summary/infiltrate.summary.tsv))

The dot plot shows the difference at a glance. t12-f48 has a factor of its own for six of the eight immune types
(the Treg genes fall in 13 and 40, the pDC genes in 13): T-cell zone program 13,
cytotoxic CD8 T 22, NK 43, naive B 17, plasma 23, resident macrophages 10, classical monocytes 15, non-classical
monocytes 37, cDC2 25, mast cells 41, plus a cell-cycle program 38 and an IFN-γ niche 40 that carries the Treg
genes. snRNA-seq has one immune label (29, "T cell and macrophage") and puts the genes no reference type covers
into 9 (the pDC, mast and cycling genes). Xenium Ranger's cells have one immune cluster (23), and the B-cell genes
go partly to a proximal-tubule cluster (2).

![Immune infiltrate: marker genes by label of each model (draft names)](summary/infiltrate-dotplot.webp)

In the marker-share bars a label counts as matching only when its name names the cell type. A catch-all label
that names several types (Xenium Ranger's 23 names T, B and plasma cells and macrophages) matches each of them,
so its high shares there mean "everything in one label", not resolution; the F1 table above penalises that, the
bars do not. snRNA-seq has no label for cytotoxic T/NK, B, plasma, dendritic or mast cells (no match given)
([table](summary/infiltrate.marker-shares.tsv)).

![Immune infiltrate: which label of each layer receives each marker set's molecules (draft names)](summary/infiltrate-marker-shares.webp)

![The infiltrate in each layer: t12-f48's immune factors and programs in distinct colours; the single immune label of the other layers in pink; all other labels grey (draft names)](summary/infiltrate-maps.webp)

**Where t12-f48 is not best.** No layer resolves Tregs; t12-f48 keeps FOXP3 and CTLA4 partly in 13 and partly
in 40. snRNA-seq scores best for plasmacytoid DCs (0.31) on label 9, which the re-annotation showed is a sink for
genes its reference cannot place, not a pDC label. For CCL19 stroma snRNA-seq keeps CCL19 in its stromal 19;
t12-f48 splits it between 13, 17 and 20. In snRNA-seq the IFN-γ genes fall into the distal-nephron catch-all 0.

**The number of factors matters (one fit per K).** t12-f24 resolves three cell types (its 13 holds T and
cytotoxic T cells together); its 4 is a B-cell-rich lymphoid aggregate program that also takes the myeloid, DC,
proliferation and CCL19 markers. Its mean (0.398) is well above Xenium Ranger (0.18) and snRNA-seq (0.26) and
below t12-f48 (0.47). Only t12-f48 resolves the proliferation and IFN-γ programs.

**(ii) The models agree on where the infiltrate is, not on what is in it.** Overall agreement is low for every
pair (NMI 0.16 to 0.32). t12-f48's labels sit inside Xenium Ranger's pixel labels (0.54) but not the other way
round (0.16): t12-f48 subdivides Xenium Ranger's single immune cluster. 96% of snRNA-seq's immune label 29 falls
in Xenium Ranger's 23. 65% of the infiltrate's molecules come from non-immune genes, so these measures also
reflect the stroma and tubules in the region. In the crosstab, about a quarter of t12-f48's naive B factor 17
falls in Xenium Ranger's proximal-tubule cluster 2: B-cell-rich cells were segmented or clustered with tubule
cells (hypothesis; not tested which).

![Flows of infiltrate molecules between snRNA-seq, t12-f48 and Xenium Ranger cells, with factor numbers (draft names)](summary/infiltrate-flows.webp)

![The infiltrate: t12-f48 (rows) against Xenium Ranger cells (columns) (draft names)](summary/infiltrate_01-crosstab-xeniumranger-cell.webp)

### (iii) Advantages and disadvantages

These are properties of the three fitted models, not of their methods in general.

- **t12-f48 (pixel-level LDA, 48 factors).** *Advantages:* the finest immune resolution, including programs that
  are not cell types; tied best in glomeruli; no reference and no segmentation needed. *Disadvantages:* factors
  must be named from their genes (the Catalog's AI names were wrong for 4 of 48 factors, including the podocyte
  factor); a factor can mix neighbouring cells (27: mesangium with some endothelium); some factors are noise
  (45–47); 24 factors give cleaner glomerular cell types and 48 resolve the immune cells.
- **snRNA-seq projection (31 reference types).** *Advantages:* a clean podocyte label; labels fixed in advance,
  comparable across sections. *Disadvantages:* it can show only the types in its reference, which has one immune
  type; on this panel four labels hold 82% of the molecules and genes of missing types land in unrelated labels
  (9); its profiles match the tissue less closely. *What would help:* a reference with immune subtypes.
- **Xenium Ranger (24 clusters of segmented cells).** *Advantages:* a cell-level view; its profiles decoded per
  pixel are tied best in glomeruli. *Disadvantages:* one cluster for the whole infiltrate; B-cell-rich cells in a
  tubule cluster; several mixed clusters (22, 19, 17); per-cell labels score below the same profiles per pixel.
  *What would help:* re-clustering the immune cells at a higher resolution.

### Answers

| | (a) Glomeruli | (b) Immune infiltrate |
|---|---|---|
| **(i) characterization** | No clear winner: t12-f48 0.773 and Xenium Ranger's pixel decode 0.764 are tied; snRNA-seq 0.700; Xenium Ranger cells 0.630 | **t12-f48**: 0.467 against 0.261, 0.183 and 0.188; 4 cell types resolved against 0; the only model with proliferation and IFN-γ factors |
| **(ii) pixel-level similarity** | t12-f48 and Xenium Ranger agree most (NMI 0.55); they differ on the endothelium–mesangium border | all lump the region but t12-f48, which subdivides their immune label |
| **(iii) trade-offs** | more factors split glomerular cells slightly (t12-f24 0.808); segmentation costs F1 | resolution needs many factors or an immune-rich reference |
| **names** | t12-f48 31 is glomerular epithelium (podocytes or parietal cells; Verifier UNCERTAIN), not a stromal fibroblast | the Catalog's immune names were mostly right; scres1's catch-all labels are now named as such |

## Reproduce

Requirements: a cartoagent checkout with the tools built (`cartoagent doctor`) and its `.venv` (pandas,
matplotlib). From the repository root: `CARTOAGENT=.venv/bin/cartoagent bash runbooks/compare-models-kidney/run.sh`
(about 15 minutes the first time). It uses the Runbook (`CARTOAGENT_RUNBOOK=compare-models-kidney`), so every
command reads the draft Names tables; the Annotator's and Verifier's answers are recorded in `annotations/` and
not re-run.

| Part of the prompt | Skill | Command(s) | Outputs |
|---|---|---|---|
| look at the Dataset and its models | find-datasets | `info` | `results/info/` |
| (a) glomeruli, (b) the infiltrate | define-regions | `roi detect --target genes`, `roi show` | [regions](summary/regions.webp) |
| new names, old vs new | annotate-factors | `annotate evidence`, (agents), `annotate verify`, `annotate apply --names-out`, `names_compare.py` | [names/](names/), [old vs new](summary/annotations.old-vs-new.tsv) |
| (i) cell types and programs | compare-annotations, characterize-programs | `composition`, `pseudobulk --hard`, `markers`, `score.py markers`, `plot dotplot`, `composition --gene-sets`, `plot marker-shares` | [scores](summary/infiltrate.scores.tsv), [dot plot](summary/infiltrate-dotplot.webp), [marker shares](summary/glomeruli-marker-shares.webp) |
| (ii) pixel-level similarity | compare-annotations, compare-models | `crosstab --hard`, `score.py agreement`, `compare-models`, `sankey --label-mode K:name`, `plot crosstab --style dot` | [agreement](summary/pairs.agreement.tsv), [flows](summary/infiltrate-flows.webp), [crosstab](summary/glom_05-crosstab-scres1.webp) |
| factor 31 | spatial-maps | `extract --bbox`, `radial.py`, `roi show -k 31,27` | [radial](summary/k31-radial.webp), [overview](summary/k31-overview.webp) |
| show the evidence | spatial-maps | `draw factors --channels`, `plot panel` | [glomerulus](summary/glomerulus-maps.webp), [infiltrate](summary/infiltrate-maps.webp) |

The numbered sections of `run.sh` have every command with its exact parameters (`D` = the Alias `kidney-sc`,
`GLOM` the five glomeruli, `INF` the infiltrate, `DN` = `--draft-names`):

1. `info`: the models, layers and the Catalog's (old) names.
2. `roi detect --target genes -g PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR --shape circle --sigma 12 --min-frac 0.15 ...`: the glomeruli.
3. `roi detect --target genes -g <33 immune genes> --shape blob --sigma 20 --min-frac 0.2 --bbox 500,3800,1800,5600 ...`: the infiltrate.
   **3b.** `annotate evidence` per layer; `apply_verdicts.py annotations/<layer>`; `annotate apply ... --names-out names/kidney-sc.<layer>.tsv`; `names_compare.py`.
4. `roi show --map raster --orient rot90`: the overview.
5. `composition --layers t12-f48,scres1,xeniumranger,xeniumranger-cell,t12-f24 --hard`.
6. `pseudobulk -l <layer> --hard` per layer, and the whole section for t12-f48.
7. `score.py enrich`, then `score.py markers` per region.
8. `crosstab --a <layer> --b <layer> --hard` for six pairs; `score.py agreement`.
9. `pseudobulk --pool` and `markers --pseudobulk` (glomeruli), `markers --roi "$INF"`.
10. `compare-models --models <a>,<b> --genes panel` for three pairs.
11. `draw factors --top-only --channels ...` and `plot panel`: the maps.
    **11b** `draw factors` and `draw genes` in a 60 µm box of glom_05 at 0.5 µm per pixel, `plot panel --overview`:
    the magnified view.
12. `sankey --layers scres1,t12-f48,xeniumranger-cell --hard --label-mode K:name`;
    **12b** `plot dotplot` per region; **12c** `composition --gene-sets marker-sets.<region>.tsv` and
    `plot marker-shares`; **12d** `plot crosstab --style dot`; **12e** `extract --bbox` per glomerulus,
    `radial.py`, `roi show -k 31,27`.
13. `report image` and `cp`: the WebP figures and tables in `summary/`.

**Display items.** Two figures can be rebuilt without running `run.sh` or any AI agent: the glomerulus maps
(`items/glom_05-panel/`, the image of `summary/glomerulus-maps.webp`) and the magnified view of glom_05
(`items/glom_05-zoom/`). Each folder holds the image as made, the small piece of data it needs, the glomerulus
outline and the Names tables it used, `rebuild.sh` and a note (`<name>.reproduce.md`) that explains every command.
`cartoagent figures verify --runbook compare-models-kidney` rebuilds both with the installed cartoagent and
compares them pixel by pixel with the originals; both came out identical on 2026-11-10, from the saved data and
from the online Catalog.

## Open questions

- **Approve the names.** All 127 rows of the four Names tables are draft. Five labels need a decision first, where
  the Verifier changed the class: t12-f24 4 (B cells → lymphoid aggregate niche) and scres1 9, 18, 22 and 23
  (reference identities that act as sinks or technical profiles on this section). For t12-f48 31: "Podocytes"
  (the Annotator, and the maps) or "Glomerular epithelium, podocyte-like" (the Verifier)?
- **One section.** One donor, five intact glomeruli and one infiltrate; no uncertainty is attached to the
  infiltrate scores.
- **Panel gaps.** Podocytes are read through four proxy genes; the mesangial set is a candidate chosen from these
  glomeruli.
- **One K per region?** t12-f24 for glomeruli and t12-f48 for the infiltrate may be the practical choice. t12-f10
  was not scored.
- **Soft labels.** Scores use each molecule's single most likely label.
- **Gaps found in cartoagent** (to fix in the CLI, not here): no command writes a Verifier's corrections into the
  Names table (`apply_verdicts.py` does it for now); `annotate evidence` for an external model lists reference
  marker genes that are not on the panel, without flagging them; `annotate evidence` was run without `--vet`, so
  the Verifier had no stability or territory column. `score.py` could become an option of `compare-models`.
