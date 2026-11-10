# cartoagent

cartoagent answers scientific questions about spatial-omics datasets that have been deployed to the CartoScope
ecosystem, by extracting and analysing regions of their published PMTiles and tables.

## Language

### Data

**Dataset**:
One cartloader output, named by its id (its CartoStore id, or its URL when it is not in CartoStore). A
single-sample Dataset (`catalog.yaml`) holds one Sample; a Multi-sample dataset (`multi-catalog.yaml`) holds one
single-sample Dataset per Sample. It is opened from a Catalog or from a Run directory, and its Access mode says
which.
_Avoid_: sample (for a Multi-sample dataset), registry entry

**Multi-sample dataset**:
A Dataset made of several single-sample Datasets, one per Sample, described by a `multi-catalog.yaml`. The Models
that file lists were fitted jointly and projected uniformly onto every Sample, so their Factors mean the same thing
across Samples. A Model listed only in one Sample's `catalog.yaml` (for example the platform's own cell
clustering) was fitted on that Sample alone, and its Factors do not carry over to the other Samples.
_Avoid_: collection, merged dataset, multi-catalog (as a noun)

**Sample**:
The specimen one single-sample Dataset covers, identified by its Sample ID: the id of that Dataset. A Sample of a
Multi-sample dataset also has a short name, its key in `multi-catalog.yaml` (`igan` for
`...-multisample-20260717-igan`), and either name selects it with `--sample`.
_Avoid_: section (a slice of the specimen is a Tissue section), replicate (unless that is what it biologically is)

**Tissue section**:
One physical slice of tissue on a slide or chip. One Sample may hold several Tissue sections (serial sections, or
several specimens on one chip). Each detected Tissue section gets a detection id (S01, S02 ..., in row-major order;
the ids change when the detected set changes); a reviewed mapping turns detection ids into persistent reference ids.
_Avoid_: sample (for one slice of a multi-section Sample), slide, chip, section (alone, when Sample could be meant)

**Sample sheet**:
Inferred metadata about the Samples of a Multi-sample dataset (patient, organ, condition, ...): one row per Sample
with the basis of its values, kept in the Runbook (`samples:` of the Dataset's Alias in `runbook.yaml`) or in a TSV
(sample, fields..., basis). Its values are what the user or the agent concluded, never Catalog facts; its keys must
be Samples of the `multi-catalog.yaml`.
_Avoid_: registry, sample metadata (alone), sample table

**Expansion factor**:
How many Catalog coordinate units one tissue micrometre spans in an expansion assay (Seq-Scope-X: 3); 1 for every
other Dataset. It comes from the Runbook (`expansion:` of the Alias), else from the table shipped with cartoagent, by
Dataset id, then by platform. Scale bars and µm per pixel are given in tissue µm and labelled "expansion-corrected
(3x)".
_Avoid_: magnification, zoom, scale (alone)

**Collection**:
A curated set of independent Datasets grouped for browsing or comparison, with no shared models.
_Avoid_: multi-sample dataset, study, project

**Catalog**:
The cartloader file describing a Dataset (`catalog.yaml`, or `multi-catalog.yaml` for a Multi-sample dataset) together
with the files it references, reachable by an anonymous public URL (`s3://` or `https://`) or a local directory path
(for example the `cartl/` folder of a Run directory).
_Avoid_: dataset folder, deployment, registry entry

**Run directory**:
The output root of one cartloader run on this machine: its FICTURE2 output in `fic/` and, usually, the Catalog
built from it in `cartl/`. Given as the folder itself, its `fic/` or `cartl/` folder, or a Sample's Catalog in it.
_Avoid_: local dataset, data folder, run (alone)

**FICTURE2 output**:
The `fic/` folder of a Run directory: per Sample, the molecules, the decodes of every Model and the per-cell
tables, described by one parameter file per Sample. It exists only where the run was made; it is not part of a
Catalog.
_Avoid_: fic files, raw output, binaries (alone)

**Route**:
Where the molecules and their Layers of one command are read from: the Catalog route (the Catalog's PMTiles) or the
fic route (the FICTURE2 output of a Run directory). For single-molecule decodes both give the same masses per gene
and Factor; for pixel-mode decodes the fic route labels a few percent more molecules (the PMTiles lose molecules on
pixel edges), so composition, markers and DE differ slightly. The fic route also keeps every decode of the run. A
command records the route it took; never mix routes in one comparison.
_Avoid_: source (except as the option name), backend, mode

**Public copy**:
The online copy of a local Dataset: the same Dataset deployed as a Catalog on CartoStore or another public bucket.
It is accepted only when it has the same id and its Models, bbox and (when recorded) checksum agree with the local
data; when the browser is asked for, its model tables must also have the same genes, Factors and values. A local
Dataset opens in CartoScope only through its public copy, and only Layers the public copy holds can be shown.
_Avoid_: remote copy, mirror, deployed version

**Access mode**:
What the input of a Dataset allows, decided when it opens: `remote` (a public Catalog: Catalog route, CartoScope),
`local-run` (a Run directory with its Catalog: both routes, CartoScope only through a public copy), `local-catalog`
(a local Catalog: Catalog route, CartoScope only through a public copy) or `local-fic` (a Run directory without a
Catalog, paired with its public copy).
_Avoid_: remote/local (alone), input type

**Alias**:
A short name a Runbook gives to a Dataset it uses, valid only inside that Runbook. It may also carry the Dataset's
Expansion factor and Sample sheet, and, for local data, both a local path (used where it exists) and the id or URL
of its public copy.
_Avoid_: dataset name, nickname

**CartoStore**:
The public bucket `s3://cartostore/` that holds hundreds of Catalogs and a searchable index of them (`metadb/`).
_Avoid_: the S3 repo, the store

**Public bucket**:
An S3 bucket whose Catalog files can be read without credentials; it need not allow listing, so a Catalog is reached
only through its `catalog.yaml` and the paths it references.
_Avoid_: open bucket, private bucket (out of scope)

### Models

**Model**:
A fitted annotation of a Dataset, listed in its Catalog, whose labels are Factors. Its family decides how the
Factors are read (`info` prints it as the family): a pixel-level LDA fit (`lda`, `t{w}-f{n}`, learned without
segmentation) gives transcriptional programs, a Cell model (`cell`) gives cell types, a square-bin model (`square`,
clusters of fixed-size square bins such as SpaceRanger `sq016`) gives cell types mixed at bin boundaries, and an
external model (`external`, for example single-cell clusters projected onto the data) gives either, depending on its
source.
_Avoid_: fit (alone), factorization, annotation (alone), method

**Factor**:
One label of a Model, identified by its number K within that Model: a program of an LDA fit or a cluster of a Cell
model or square-bin model. (The `K=` that `info` prints next to a Model is its number of Factors.) K means nothing
outside its Model; it means the same in every Sample of a Multi-sample dataset only for a jointly fitted Model, not
for a Model fitted on one Sample alone. The name a Catalog gives a Factor is usually AI-generated and stays DRAFT
until the user approves it; approved names live in the Runbook's Names table.
_Avoid_: topic, cell type (a reading of a Factor, not the Factor), cluster (for an LDA fit)

**Layer**:
One way a Model labels the molecules of a Sample. The decode Layer, named by the Model id, gives each molecule its
most likely Factors with their probabilities, without cell boundaries; the `<cell>-cell` Layer of a Cell model or
square-bin model gives each molecule the Factor of the cell or square bin holding it. A molecule a Layer does not
label is missing, never a Factor.
_Avoid_: annotation (alone), track, channel

**Cell model**:
A Model whose Factors are clusters of segmented cells, read as cell types. It has a `<cell>-cell` Layer and usually
also a decode Layer of the same cluster profiles, so the two isolate segmentation from pixel-level decoding. Cells
projected onto an LDA fit are an intermediate step of building it, not a Cell model. A square-bin model is read
the same way, with fixed-size square bins in place of segmented cells.
_Avoid_: segmentation (for the clusters), cell types (for the Model)

**Label group**:
A named set of labels from one or more Layers (Factors, cell clusters, external labels) that a groups file maps
together so different methods can be compared. A group has a colour and an order, and may be a background group
("everything else"). Figures can show a group with the label ids it holds ('10, 37 Macrophage').
_Avoid_: cluster group, category, meta-label

**Names table**:
A Runbook's own names for the Factors of one Model: one row per Factor with its name, its label status, the top
genes and source of its evidence, and a note. Once a Runbook wires a Names table in, every command shows its
approved names in place of the Catalog's; draft names are shown only on request, and outputs then say "draft
names". A name is approved only on the user's word.
_Avoid_: factor_names file, labels file, DRAFT table, alias file

**Label status**:
Whether the user has accepted a name in a Names table: draft, approved or rejected. A Catalog's AI-generated names
are always draft; a name the Catalog's author set by hand counts as published.
_Avoid_: name state, approval flag

**Labels store**:
The record of every naming pass over the Factors of one Model, kept beside its Names table: per Factor, the current
label, its confidence and evidence, the pass that set it, the previous label, and the history of passes and
independent checks. It is tied to one fit of the Model (Dataset, Sample, Model and the published model matrix), so a
pass made against a refitted Model is refused.
_Avoid_: labels file, annotation cache

**Label release**:
A versioned local copy of one Labels store's names, made when the stop rule says stop (or recorded as open at the
user's request): the store with its history, the Names table and lineage beside it, each Factor's gene support and
home-check light, the region and domain labels, the proposed Marker reference diff, what is still unresolved, and
the inputs with their sha256. A version is never overwritten. Nothing is uploaded; draft names stay draft in it.
_Avoid_: release (alone), publish, snapshot, freeze

**Round** (of naming):
One iteration of the naming loop, recorded as a snapshot of every label of a Labels store. Rounds are numbered 0, 1,
2, ... (round 0 = the genes-only names). The stop rule compares the last two: stop when no label changed and nothing
is stale, or when the round budget the user chose is reached.
_Avoid_: pass (a pass is one write of labels into the store; a round may hold several)

**Annotation**:
One naming pass over every Factor of one Layer, made jointly from the evidence of all its Factors (marker genes,
abundance, differential expression, specificity and, in a Multi-sample dataset, where each Factor lies across the
Samples). It follows cartloader's annotation scheme and gives one draft name per Factor; the names stay draft until
the user approves them in the Names table.
_Avoid_: labelling, auto-naming

**Annotator**:
Who writes an Annotation's answer from its prompt: the Claude Code agent (agent mode, the default; no API key) or
the Claude API (API mode: cartloader's exact request, sent with the user's own API key). The Annotator is recorded
with the result.
_Avoid_: labeller, LLM (as a role name)

**Verifier**:
Who checks an Annotation adversarially after it is written: the Claude Code agent (agent mode, the default) or the
Claude API (API mode). It is told to refute, re-reads the evidence itself, never sees the names in use, and gives
each Factor a Verdict and a unit. Its corrections are final; where its class of a Factor differs from the
Annotator's, the Factor is flagged for the user, never resolved silently. Recorded in the verdicts table.
_Avoid_: reviewer (alone), checker, second annotator

**Verdict**:
The Verifier's judgement of whether a Factor is a real program: RELIABLE-PROGRAM, REAL-BUT-UNSTABLE, UNCERTAIN or
NOISE. NOISE needs both an unstable container (low cross-model stability, few effective genes, an empty slot, trace
mass) and no coherent company or territory. A Verdict is not a name and never approves one.
_Avoid_: status (that is label status), score, quality

**Scope** (of a label across a Multi-sample dataset):
Where a label is found across units, where a unit is a Sample or a value of a Sample sheet field (donor, condition):
none, unique (one unit), subset (two or more units, not all) or shared (every unit). A label is found in a Sample
when that Sample holds at least 10% of its share normalised across Samples (cartloader's found_in).
_Avoid_: pan-, organ scope (unless the unit is an organ), presence (for the scope itself)

### Regions

**ROI**:
A region of interest on one Sample, in the Catalog's micrometre coordinates, kept as a CartoScope GeoJSON file so
that CartoScope and every tool read the same shape; one file may hold several ROIs.
_Avoid_: mask, selection, bounding box (a box is not an ROI until it is written as one)

**Field**:
A fixed-size rectangular ROI chosen for a magnified view: the W x H µm window where the target Factors or genes are
strongest, with its score against the Sample's mean.
_Avoid_: panel (a panel is the figure), crop

**Axis**:
A polyline drawn through the tissue in the Catalog's micrometre coordinates, along which a profile is measured.
Each molecule gets `s`, the distance along the Axis from its first vertex to the molecule's nearest point on it, and
`d`, its signed distance to that point, positive to the left of the direction of travel in CartoScope's y-up view
(so on the right in y-down `cartoagent draw` images). Molecules beyond either end are not on the Axis.
_Avoid_: line, path, transect (unless the user says it), gradient (the gradient is what a profile measures)

**Zone**:
The part of an Axis band between two positions along it, written as an ROI so that punkst tests (`composition`,
`markers`, `de region`) can compare positions along the Axis.
_Avoid_: bin (a bin is a step of the profile table), segment (a piece of the polyline), region (alone)

**Domain partition**:
The tissue domains of one Sample made from a Catalog model's hexagons with no new fit: each hexagon's top Factor,
smoothed by a neighbour majority vote, cut into connected domains above a size floor, and grouped into classes by
the similarity of their mean Factor posteriors. Kept as one ROI file with two levels, classes and their domains.
Class labels are drafts until the user approves them; areas under the floor are candidates, never findings.
_Avoid_: segmentation (that is cells), clustering (alone)

**Tissue region**:
A region of similar overall gene make-up that returns across seed fits of a small-K domain model of one Sample.
Every in-tissue hexagon ends in exactly one Tissue region; what no stable region takes is "unassigned tissue". A
region that needed more than one attempt, or that does not return in a second draw, is "draw-dependent". Regions are
named by tissue from their composition in a fine Model's programs; the name stays a draft until the user approves it.
_Avoid_: bed (in reports), domain (a domain is one connected component of the domain model), cluster

**Tissue class**:
The slide-wide class a domain of the domain model belongs to: domains are grouped by the similarity of their gene
profiles and cut where the gap rule finds a clean cut. One tissue is one Tissue class on every Tissue section. When
the gap rule finds no clean cut (NO-CLEAN-CUT) there are no Tissue classes; that is a result, not an error.
_Avoid_: kit class (in reports), cell type, cluster

**Large program domain**:
A contiguous area of one Sample where one Factor of an LDA Model dominates, at or above an area floor: a domain of a
Domain partition or of the tissue-domain maps. Its label is the Factor that dominates it.
_Avoid_: coarse domain (in user-facing text), tier-1 domain, large domain (alone)

**Small program domain**:
A thin or small coherent structure of one Factor that the floor of the Large program domains discards, or that never
dominates a hexagon (a sheath, an epithelium, a vessel wall, a nerve). It is admitted by coherence, a third-program
test, a shape test, distinct gene profiles and two nulls. Its kind says how its shape passed (thin, compact,
interface, zone, embedded), or that the nulls flagged it (a satellite of a Large program domain of the same Factor in
the same Tissue section, or background).
_Avoid_: thin domain, fine domain, tier-2 unit

**Fragment pool**:
The pieces of one Factor's field that are too small to be a Small program domain, on hexagons no domain owns, pooled
over the Sample. A pool is only a proposal: it is marked when it reaches the size of a Small program domain and both
nulls, pooled the same way, stay under the bar; it is never a domain.
_Avoid_: fragment unit, micro-domain

**Program supported**:
The home check's label for a Factor of an LDA fit in one of its beds (its own units, a coarse family, a Large program
domain or a Tissue region): its own core genes rise in the bed beyond what random genes of the same abundance reach,
beyond the bed's rare-probe background, and at least a set share of their molecules is attributed to that Factor.
The other labels are "genes only" (core genes enriched, but another check fails), "no qualifying core evidence" and
"unassessable" (no measurable core gene, or no Factor mass in the bed). Descriptive codes such as GENUINE never mean
Program supported.
_Avoid_: genuine, verified, present (alone), home (for the label)

**Structure**:
In a distance profile, a connected piece of tissue marked by a gene or Factor signal (an islet, a glomerulus, a
follicle) to which distances are measured; smaller marked pieces are "small components".
_Avoid_: object, ROI (a Structure is found from the signal, not drawn)

**Extract**:
The molecules (with the requested Layers), hexagons, cells or raster crops of an ROI or a whole Sample, pulled from
a Catalog's files or a Run directory's FICTURE2 output (by Route) and kept locally so that later analyses of the
same ROI do not read them again.
_Avoid_: download, subset, export

**Cell matrix**:
The cells x genes counts of one Sample, summed from the molecules of its Catalog and kept with a cells table
(position, label, counts): one column per segmented cell, or per fixed-size square pseudo-cell for a Dataset whose
molecules carry no cell ids. Built from tiles below the archive's maximum zoom it holds a subsample of the
molecules and is not for per-cell differential expression. On a Run directory it may instead come from the
per-cell table FICTURE2 made, which keeps only the genes and cells that passed that run's count filter.
_Avoid_: sptsv, count matrix (alone), single-cell object

**Rigid alignment**:
The mirror, clockwise rotation and translation that map one Sample's micrometre frame (the moving Sample) onto
another's (the fixed Sample), found by matching coarse density images of both (a tissue mask and the shares of the
label groups both Samples have); used to move ROIs between the two Samples and to draw the moving Sample in the
fixed Sample's axes. Scale is checked, never applied.
_Avoid_: registration (for this rigid step), warping

### Analysis inputs

**Parameter file**:
A YAML or JSON file in a Runbook that holds gate values tuned on, or declared for, its Datasets (floors, bands, K,
gene lists, coordinate units), each with its class (TUNED, NULL, DECLARED, INHERITED, DRAFT, RULING, CONVENTION,
PHYSICAL) and its source. A value given on the command line overrides it; a value tuned on one Dataset has no
built-in default, so a command that needs one and finds none stops and names it.
_Avoid_: profile (alone), config, defaults file

**Gene set**:
A named list of marker genes of one cell type or structure, kept in a gene-sets file (set, gene, and optionally the
matching labels and a class). Which labels of each Layer count as a set's matching labels is the user's choice, and
the file records it so that every table and figure reads the same decision. A marker class is one or more Gene sets
whose markers the same matching labels cover.
_Avoid_: marker list (alone), signature (for a scored gene list), panel (the platform's gene list)

**Marker reference**:
A file the user supplies (TSV or JSON) that lists named terms (cell types, structures, programs), each with
positive and negative marker genes and optionally a parent term, synonyms, a stage window, a location and the terms
expected to touch it. Annotation scores the genes of each label against it (exact hypergeometric overlap) and the
anatomy gate reads its parents, synonyms and adjacency. cartoagent ships none; a Runbook keeps or names the one it
used.
_Avoid_: marker catalog, catalog (for this file), marker list (alone)

**Anatomy reference**:
A file the user supplies (TSV or JSON) with one row per Tissue section saying which Marker reference terms are
present, absent, outside the imaged field or looked for and not found there, which pairs are expected to touch,
and the section's stage. The anatomy gate turns a region or domain label into "unknown" only when its term (or a
parent term) is absent in every section the region covers; it never confirms a label.
_Avoid_: anatomy file, anatomy table, ground truth

**Reference profile**:
A gene x cell type table from outside the Catalog, for example the pseudobulk of a single-cell atlas per cell type,
that labels are compared with. It comes from a local file the user supplies or is built from the CELLxGENE Census
(`annotate reference build`); an optional sidecar JSON gives the nuclei and donors per type and, for a Census build,
the release, collection and datasets. It is named with its sha256 in the provenance. It describes a cohort, not the
donors of the Dataset: a match says a label resembles a reference cell type, not that its cells come from those donors.
_Avoid_: atlas (for the table), ground truth, signature (a gene set, not a profile)

### CartoScope

**CartoScope session**:
The state of one CartoScope browser tab: the Dataset, the layers and their order and colours, the ROIs and the
view. ROIs drawn or uploaded there, renames and alias uploads exist only in that tab until a Bookmark saves them.
_Avoid_: workspace, project, view (alone)

**Launch URL**:
The CartoScope link that opens one Sample of a Dataset as a new CartoScope session, with no ROIs and no saved
state. Only a Catalog in a Public bucket has one; local data has the Launch URL of its public copy, or none.
_Avoid_: dataset link (alone), share link

**Bookmark**:
A saved CartoScope session, identified by an id and opened by its link: the Dataset it shows, the view, the layers
with their colours and every ROI of the session. It names a view, not a Dataset. A Bookmark is saved Public or
Unlisted; Unlisted means not listed, and anyone with the id can open it. cartoagent reads Bookmarks only when the
user has set up the read, and saves one only in the user's browser, with the user's approval for that Bookmark,
always Unlisted.
_Avoid_: saved session, snapshot, save point

### Knowledge

**Skill**:
Generic instructions for one type of request (what to ask, which commands to chain, what to check, when to stop for
the user), with any long reference material in its own folder; it names no specific Catalog, factor or figure.
_Avoid_: workflow, recipe

**Runbook**:
One worked analysis of named Catalogs: its prompts, a script that reproduces it and a README that explains how the
prompts were handled and what they produced; the README doubles as a tutorial page.
_Avoid_: use case, example, case study

**Private Runbook**:
A Runbook that is not public: a Personal Runbook or a Group Runbook. Every new analysis starts as one unless the user
says it is public.
_Avoid_: draft runbook

**Personal Runbook**:
A Private Runbook in a Workspace's `personal/<name>/`: on this machine only; cartoagent never tracks or pushes it.
_Avoid_: local runbook, scratch runbook

**Group Runbook**:
A Private Runbook in a Group repository (`<workspace>/groups/<repo>/runbooks/<name>/`), shared with the group when
the user commits it (on request, through cartoagent) and pushes it (with git, themselves).
_Avoid_: shared runbook, team runbook

**Group repository**:
A private GitHub repository through which one group or project shares its Group Runbooks, cloned into a Workspace's
`groups/<repo>/` by the user with `git clone`; cartoagent never clones, pulls or pushes it.
_Avoid_: private repository (alone), team repo

**Public Runbook**:
A Runbook in the public repository under `runbooks/`, reached by Promotion, or created there directly when the user
says from the start that the analysis is public.
_Avoid_: official runbook, shared runbook

**Promotion**:
Copying a Private Runbook into the public repository at the user's request, after checks and with the user's consent
for each part that is carried over (transcripts included).
_Avoid_: publish, export, release

**Transcript**:
The exported record of the sessions behind a Runbook: the user's prompts and the agent's replies.
_Avoid_: log, chat history

**Summary**:
The small, self-contained part of a Runbook's results that is kept under version control (an HTML report and the few
images or tables it shows); everything else the Runbook produces is regenerated by its script. The `summary:` key
of `runbook.yaml` (and of a report spec) is not the Summary: it is a one-paragraph description.
_Avoid_: report (alone), results, outputs

**Display item**:
An image the user designates (a figure or a panel of one) that a person must be able to rebuild without an agent:
it has its own tracked folder `items/<name>/` in the Runbook with the image as made, a complete record, a note for
people, a rebuild script and the inputs it needs; `figures verify` rebuilds it and compares. Other images are not
display items. Its state is unchecked, verified (the rebuild is identical), differs or failed.
_Avoid_: final figure, deliverable, bundle, package

**Item folder**:
The folder `items/<name>/` of one Display item: the image as made, `item.json` (the complete record, the one file
edited by hand), the note `<name>.reproduce.md` and `rebuild.sh` (both written from `item.json`), and `inputs/`
and `scripts/` with what the rebuild needs, including the part of the data the image reads when it is small (at
most 20 MB).
It is enough on its own to rebuild the image; its `rebuilt/` subfolder is never tracked.
_Avoid_: bundle, package, item bundle

**Guide**:
A procedure a person follows that is not an analysis request, such as building the tools or deploying a Catalog.
_Avoid_: runbook (in the carto-ops sense), how-to

**Workspace**:
A folder outside the checkout where Claude Code is started for cartoagent work: `cartoagent workspace init` links
the checkout's Skills into it and sets the cartoagent environment for it. It holds all private work: Personal
Runbooks in `personal/`, clones of Group repositories in `groups/`, and the cache; the checkout provides only the
tools, the Skills and the Public Runbooks, so it can be replaced or uninstalled without touching private work.
_Avoid_: project, environment, sandbox
