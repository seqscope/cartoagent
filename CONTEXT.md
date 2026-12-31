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
Who writes an Annotation's answer from its prompt: the Agent (agent mode, the default; no API key) or
the Claude API (API mode: cartloader's exact request, sent with the user's own API key). The Annotator is recorded
with the result, under the Agent's own name (for example "Codex agent") or the model that answered.
_Avoid_: labeller, LLM (as a role name)

**Verifier**:
Who checks an Annotation adversarially after it is written: the Agent (agent mode, the default) or the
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
_Avoid_: mask (for a region: a Mask is a choice of labels, not a shape), selection, bounding box (a box is not an
ROI until it is written as one)

**Mask**:
A choice of molecules by their top label in one Layer (`--mask LAYER:K,K` keeps them, `--mask-not` leaves them
out), not by where they lie. With a Mask, every total, share and coverage is over the kept molecules only.
_Avoid_: ROI, region (a Mask has no shape)

**Part** (of a region):
One piece of a region split by a property of its molecules (`--by COLUMN[:CUT,CUT]`: inside a cell or not, the
gene, or a further column of a Run directory's molecule table). The parts of a region add up to the region.
_Avoid_: sub-region, sub-ROI (a Part has no outline of its own)

**Relative share**:
A label's share after some labels are left out (`--exclude-labels`) or among a few chosen ones (`--within`): the
column `fraction_rel`, with `fraction_rel_of` saying what it is a share of. The plain share (`fraction`) is always
of all labelled mass.
_Avoid_: normalised share (alone), fraction (alone, which is the share of all labels)

**Overlay**:
A YAML file of marks (lines, polygons, circles, markers with text) in micrometre coordinates, drawn over the images
of a `plot panel` figure; it adds to the picture and never changes the data.
_Avoid_: annotation layer (annotation means naming labels)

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
follicle) to which distances are measured; smaller marked pieces are "small components". It can also be given as
outlines (nuclei, cells, a drawn region). `profile edge` writes the ones it finds as outlines
(`<out>.edge.structure.geojson`).
_Avoid_: object, ROI (an ROI is where we look; a Structure is what distances are measured to)

**Signed distance**:
In `profile edge`, the distance of a molecule, hexagon or cell to the nearest edge of a Structure in µm: below 0
inside, above 0 outside. A distance zone is a named range of it.
_Avoid_: depth (that is along a curved band), Zone (alone: that is a part of an Axis band)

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
always Unlisted. A Bookmark kept as a file is a Bookmark file.
_Avoid_: saved session, snapshot, save point

**Bookmark file**:
The JSON file CartoScope downloads and uploads with no account (Save and share current work > Offline > Download;
the Bookmark button of the catalog page): the same Dataset, view, layers and ROIs as a Bookmark, kept as a local
file. cartoagent writes one from Bookmark settings with no browser, checks one against the analysis and reads one
back into ROI files (`cartoagent bookmark`). Writing one, and opening it in a CartoScope page that is not signed
in, need no approval.
_Avoid_: offline bookmark (in prose), session file, bookmark JSON

**Bookmark settings**:
The small YAML file a Bookmark file is written from: a title, the Dataset by its Catalog address (or an Alias),
the layers to show bottom first, the ROI files and the view. It lives in the Runbook beside the ROI files it names.
_Avoid_: bookmark config, bookmark spec

**Help video**:
A short video that shows how to do one task in CartoScope: a title card, the real actions in the page with a cursor
and callouts, a caption per step, a spoken voice-over when the user asks for one, and the session at the end as a
Bookmark file when the site offers one. It is
recorded by `cartoagent video record` from a Step file, in a hidden browser that is not signed in, and can be
recorded again at any time. It lives in an Item folder of a Runbook like a Display item, but it is not one: two
recordings of a live site never have the same pixels, so it is checked by replaying its steps
(`cartoagent video check`), not by comparing images. The Report links it and never embeds it.
_Avoid_: screencast, demo, tutorial (for the file), movie

**Step file**:
The YAML file a Help video is recorded from: the Dataset, the window size, the pace, an optional voice-over, and
the list of steps. A step is one action a user would do in CartoScope (add a layer or a gene, change a layer's mode,
highlight a factor, zoom to a place given in um, draw an ROI, open the ROI statistics, click a named control) with
an optional caption and an optional spoken sentence (`say:`). A step marked `show: false` is done but cut from the
video: a setup step. The agent writes the Step file after exploring; the exploring itself is not recorded.
`cartoagent video from-bookmark` writes a Step file that rebuilds a Bookmark file by hand.
_Avoid_: storyboard, script (it is not code), scenario

### Knowledge

**Agent**:
The coding agent the user talks to, for example Claude Code, Codex, Antigravity or Copilot; it reads the
instructions (`AGENTS.md`) and the Skills and runs cartoagent commands. Not the Claude API of API mode.
_Avoid_: assistant, bot, model, LLM (as a name for the Agent)

**Skill**:
Generic instructions for one type of request (what to ask, which commands to chain, what to check, when to stop for
the user), with any long reference material in its own folder; it names no specific Catalog, factor or figure. It
is the file `skills/<name>/SKILL.md` of the checkout, linked into the folders where each Agent looks for skills;
an Agent that does not find it there reads the file itself.
_Avoid_: workflow, recipe

**cartoagent-lite**:
The package cartoagent is built on: a plugin that needs no install, with the code and the Skills both packages
share. In a checkout it is the folder `lite/` (a git submodule).
_Avoid_: lite package, lite plugin

**Runbook**:
One worked analysis of named Catalogs: the prompt that started it, saved word for word, the notebooks that are
the analysis and reproduce it, and the Report with its findings. A person reads it from its Front page and its
Prompt page in a web browser. (A Runbook written before notebooks has a script in their place.)
_Avoid_: use case, example, case study, notebook (a Runbook holds several)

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
The exported record of the sessions behind a Runbook: the user's prompts and the Agent's replies. cartoagent
reads and filters a Claude Code session itself, and a log of another Agent that holds one JSON object per line;
any other file an Agent exported is kept as exported.
_Avoid_: log, chat history

**Summary**:
The small, self-contained part of a Runbook's results that is kept under version control (the few images or tables
worth keeping, and a Report when one was exported and kept); everything else the Runbook produces is regenerated by
its notebooks. Two things with a similar name are not the Summary: the `summary:` key of `runbook.yaml`, the
answer in two or three sentences, and the Report notebook, which states the findings. In the Runbook layout of
2026-11-15 the results of Display items and the Report are tracked by default (the user can opt out), the
results of a Common group when small, and `cache`, `review/` and `previews/` never (ADR 0021); what the
Summary is in that layout is not decided (ADR 0012, open). A copy of a Runbook to another computer always
takes the results of Display items and of `summary/`, and leaves out the cache and the large results of
Common groups.
_Avoid_: report (that is the Report), summary notebook, results, outputs

**Display item**:
An image the user designates (a figure or a panel of one) that a person must be able to rebuild without an agent:
it has its own Item folder in the Runbook with the image as made, a short machine-readable record, the
Item notebook that draws it and a one-line rebuild script; `figures verify` runs the Item notebook clean and
compares the images pixel by pixel. An image with no notebook that reproduces it is not a Display item, and other
images are not Display items. Its state is unchecked, verified (the rebuild is identical), differs or failed. It
may also be marked Out of date, and it can be verified and Out of date at once. The static image is the Display
item even when an Interactive map is shown beside it.
_Avoid_: final figure, deliverable, bundle, package

**Item folder**:
The folder `items/<name>/` of one Display item: `item.json` (the short machine-readable record), `rebuild.sh`
(one line that runs the notebook), and what every unit of work in a Runbook has: the folders `notebooks/` (the
Item notebook), `scripts/` (saved scripts), `results/` (the Display item itself: image, caption, table, ready to
copy) and `previews/` (small copies of the images its steps made in the cache, so the notebook shows them
without the cache; never tracked), and a link named `cache` to the unit's folder in the Runbook's one cache
directory, `<runbook>/cache/items/<name>/` (working files a re-run refills; never tracked, and left out when
the Runbook is copied to another computer; ADR 0021). Its notebook reads the results of Common
groups, so it does not rebuild the image from its own folder alone; whether the Item folder together with
`common/` is always enough is not decided (ADR 0012, open). Not decided (ADR 0011, open): whether `item.json`
is still edited by hand. (An Item folder made before notebooks has the older layout, with an
`inputs/` folder and a note `<name>.reproduce.md` and no notebook, until it is converted.)
_Avoid_: bundle, package, item bundle

**Guide**:
A procedure a person follows that is not an analysis request, such as building the tools or deploying a Catalog.
_Avoid_: runbook (for a procedure), how-to

**Workspace**:
A folder outside the checkout where the Agent is started for cartoagent work: `cartoagent workspace init` links
the checkout's Skills into it, writes the instructions the Agent reads there and sets the cartoagent environment
for it. It holds all private work: Personal
Runbooks in `personal/`, clones of Group repositories in `groups/`, and the cache; the checkout provides only the
tools, the Skills and the Public Runbooks, so it can be replaced or uninstalled without touching private work.
_Avoid_: project, environment, sandbox

### Notebooks

**Step**:
One recorded call of a cartoagent command or function, or one recorded run of a saved script, that saves its
result to files. In a notebook one cell holds one Step. A Judgement is not a Step.
Whether Free cell code is a Step is not decided (ADR 0011, open).
_Avoid_: stage, task, job, cell (a cell holds a Step)

**Record**:
The file a cartoagent command writes beside its outputs saying how they were made: the command, its parameters,
its input and output files and the tool version. A saved result is tied to its parameters and input files, and
is Out of date when any of them changes (the content of a file, not its date). A change of the tool
version is reported and does not make it Out of date. (The "record" of a Display item, `item.json`,
is a different, shorter file about one image.)
_Avoid_: log, metadata, history

**Common group**:
One folder `common/<group>/` of a Runbook: set-up, exploration and results that Display items or later Common
groups read. A Runbook can have several, added as the request evolves. Its name carries the number in which it
was added and what it holds, as in `common/01-regions`; Display items are named the same way. Like an Item
folder it has `notebooks/`, `scripts/`, `results/`, `previews/` and the link `cache` (ADR 0021), and so has
`summary/`.
_Avoid_: stage, phase, shared folder, pipeline

**Shared-step notebook**:
A notebook in a Common group that does one piece of work several Display items or later Common groups use and
writes named result files for them.
_Avoid_: pipeline notebook, main notebook, common notebook

**Item notebook**:
The small notebook in a Display item's Item folder that reads the result files it needs and draws that item.
_Avoid_: figure notebook, plot script, rebuild script (that is the one line that runs it)

**Report notebook**:
The one notebook of a Runbook behind its Report. Its cells say where each number, figure, flow and table of the
Report comes from, and show each Claim with its numbers filled in. The words themselves (the Claims, the lead
text, the captions) are a Judgement, kept in a saved file beside the notebook; the notes in the notebook are for
its reader and are not carried into the Report. Each figure, flow, table and number cell also says which
notebook and Step made the file it reads; an export keeps the same facts in `summary/sources.json`, a tracked
file the pages for a web browser are written from. Its first cell is kept up to date by cartoagent: the prompt
in brief and the Steps in order, each linked to its notebook; it is the place to start in JupyterLab. Exported,
it gives the Report. It is not the Summary. Its folder is `summary/` and its file is `summary.ipynb`.
_Avoid_: summary notebook, summary (alone)

**Required notebook**:
A notebook that must pass a Clean run for the Runbook to be clean: every Item notebook, the Report notebook, and
a notebook in a Common group when it makes something another notebook reads. The other notebooks of a Common
group are exploration: they are shown and may stay Out of date without making the Runbook not clean. They are
still never handed over unrun: one whose file does not hold the outputs of a run made in this Runbook (never
run, or run in another Runbook and copied here) is run by `notebook run
--out-of-date --all`, and until then `notebook status --strict`, `runbook check` and `report export` refuse.
_Avoid_: notebook that counts, must-pass notebook, official notebook

**Needs / makes list**:
What a notebook says, in its first cell, it reads (needs) and writes (makes). cartoagent works out the order of
the notebooks from these lists and checks each list against what a run really read and wrote.
_Avoid_: manifest, dependencies (alone), inputs and outputs (those are a Record's)

**Clean run**:
A notebook run from top to bottom in a fresh session, started by one command, redoing every Step and reusing no
saved result. The Notebook status counts the results of a Required notebook only when they come from a
Clean run; after cells were run by hand, in any order, it says "its results come from cells run one at a time,
not from a run of the whole notebook" (`run_clean` false in its JSON). Re-running
chosen cells or notebooks is the everyday way of working. A Clean run of the whole Runbook redoes everything.
A Clean run writes what its cells printed into the notebook file, and a Runbook is handed over only when every
notebook, Required or not, holds the outputs of its Clean run (ADR 0019).
Rebuilding or checking one Display item runs its Item notebook clean and uses the results of the Common groups
on disk when the Notebook status shows them up to date; when it shows that one needs re-running, the command
stops and names what to re-run first.
_Avoid_: rerun (alone), fresh run, full run

**Free cell code**:
Code typed directly in a notebook cell that is not a call of a cartoagent command or function. It is allowed,
is to be recorded, and is flagged in the Report as untested. Complex one-time code goes in a saved script that a
cell runs, not in Free cell code. Its results cannot be Display items until a Record kind for it exists
(ADR 0011, open).
_Avoid_: custom step, inline script, ad hoc code

**Out of date**:
Said of a result, a notebook or a Display item when something it was made from (its parameters or input files)
has changed since it was made. "Changed" means the content of a file changed (its hash), not its date. A new
tool version alone does not make anything Out of date, and neither does editing only the text cells of a
notebook: only code cells count as an edit. An Out-of-date Display item keeps its previous image in `results/`
until the rebuilt one, written to the item's `cache/` first, passes the check or the user accepts it, and may
still be verified; the page and images for looking at the two are kept in the Runbook's `review/` folder. The Notebook status category "something it reads has changed" is Out of date; whether the
categories "notebook edited" and "result changed by hand" also count is not decided (ADR 0012, open).
_Avoid_: dirty, invalid

**Notebook status**:
Where each notebook and each result of a Runbook stands, judged only from the files on disk, one of seven: up to
date; notebook edited since its results (code cells only); something it reads has changed since its results were
made; result changed or deleted by hand; reads or writes something undeclared; fails to run; or a result no
notebook makes (Judgement files are not listed as such). For a Required notebook it also says whether its
results come from a Clean run (`run_clean` in its JSON; in words, "its results come from cells run one at a
time, not from a run of the whole notebook"). A notebook that was never run as a whole reads "never run", and
the last line says when the Runbook is not ready to hand over: a notebook, Required or not, whose file does not
hold the outputs of a run.
_Avoid_: label status (that is about names), state (alone), health

**Repair**:
A change the agent makes to a notebook so that it runs again. A plain Repair fixes the Needs / makes list or plain
breakage (a renamed file, a path, a column name). A change to what the analysis does (a threshold, a filter, a
method, the regions compared) is not a plain Repair and needs the user's word. Before any Repair a dated
backup of the `notebooks/`, `scripts/` and `results/` folders of the units of work being repaired is saved;
where it is kept is not decided (ADR 0013, open).
_Avoid_: auto-fix, migration

**Judgement**:
Something decided by the agent or the user, not computed: the agent's Annotation of Factors, the user's verdicts on
reviewed cells (review sheets), an approved name, the wording and status of a Claim. It is kept as a saved file
that notebooks read and show, and re-running a notebook never re-makes it. The files stay where they are today
(names in the Runbook's `names/`, review sheets beside the results they refer to; the words of the Report in
`summary/claims.yaml`). The Verifier's Verdicts are Judgements too.
_Avoid_: manual step, decision (alone), choice (alone)

**Claim**:
One finding of a Report: a title, a statement, a status (supported, partial, not-supported or open), the numbers
it quotes and the figures and tables behind it. A number is never typed into a Claim; it is read from a result
table. The wording and the status of a Claim are a Judgement: the agent writes them and updates them when
the results change, and tells the user what it changed; no run re-makes them and nobody has to approve them. A figure behind a Claim should be a Display item; one that is not may be shown, and the Report
says so beside it.
A Claim may also carry a strength (solid, suggestive or exploratory): how far to trust it, judged by
independent donors, samples or sections. The strength is not the status: a Claim can be supported and still
exploratory.
_Avoid_: result (alone), conclusion

**Report**:
The local HTML file with the findings of a Runbook, made on request by exporting the Report notebook after a
Clean run of that notebook alone. It shows each Claim with its status, its numbers and the figures behind it. Every
export writes it: there is no draft of it and nothing to approve first. The export prints what changed since
the last export (numbers that moved, Claims that are new or gone, a status or a statement that changed), and
the page shows the changes since the round before under "Changes". When something behind the Report is not in
order (a Required notebook Out of date or failing, a Display item failing its check, a result changed by hand,
a number whose row is gone), the page is still written, and the export gives a warning for each, in the
terminal and at the top of the page, with the command that fixes it; `report export --strict` then ends with
exit code 4. Its section of figures is called Figures (a Display item is only a kept
image that is checked pixel by pixel), and its list of notebooks "Notebooks, in the order of a run"; under each
figure and table a line "made by" names, as plain text, the notebook, the cell and the heading of the Step that
made it. It is never uploaded. It is
tracked by default; the user can opt out. A Clean run of the whole Runbook does not make it.
_Avoid_: summary (alone), report spec, write-up, draft report, final report

**Front page**:
The page `index.html` at the top of a Runbook folder, written by cartoagent and opened by double-click in a web
browser. It says what the Runbook found and how: the answer in two or three sentences, what was asked, the
findings of the last Report with their numbers, each notebook in the order of a run with its result in one line
and the command that opens it, the commands that run the analysis again, and things to ask the agent. Before
the first Report it says that there are no findings yet. It links only
to the Prompt page, the Report and result files, never to a notebook. It holds no date other than the date of the prompt, no machine path, and
nothing about what is out of date. It is a local file and is never published.
_Avoid_: home page, dashboard, index (alone)

**Prompt page**:
The page `prompt.html` at the top of a Runbook folder, written by cartoagent: the prompts that started the
Runbook, word for word as saved in `prompts/`. A prompt that was written down afterwards, and not saved when it
was given, carries a label that says so.
_Avoid_: prompt log, request page

### Map

**View description**:
One description of what to show of a Sample: the data source, the layers, the colour table, the frame or ROI and
the orientation. The same description is drawn as a static image and as an Interactive map.
_Avoid_: map spec, style, view (alone, also a CartoScope session's), bookmark

**Interactive map**:
The pan-and-zoom drawing of a View description in a notebook, for looking only (in code: `cartoagent.viewer`). It is optional, it is shown beside
the static image, and nothing an analysis computes may depend on it. It is not CartoScope and not a CartoScope
session.
_Avoid_: widget, CartoScope (for this map), live figure

**Figure spec**:
A YAML file of option values and text rewordings for the commands that make a figure, given with `--spec FILE`
(repeatable; a later file wins). A key is an option name of the command without the dashes, so `--help` is the
key reference; `all:` holds values for every figure command that has the option, a section named as the command
(`plot coloc:`) holds values for that command, and `texts:` rewords text drawn on the figure. `--set` and an
option on the command line beat the file. Whatever a spec changes is recorded in the Record (`params.spec`,
`inputs.spec`). A spec holds the look, not the data a figure is drawn from. It is not a
Parameter file: a Parameter file holds tuned gate values of an analysis, a Figure spec only how a figure looks.
_Avoid_: style file, theme, config
