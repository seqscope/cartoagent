# The quick route: a Domain partition

`cartoagent domains partition` cuts one Sample into contiguous domains from a Catalog Model's hexagon PMTiles (the file
listed as `hex`, else as `hex_coarse`), with no new fit, and groups the domains into classes. It is an interactive loop with the user, not a batch job: every value is
chosen per iteration, and the user decides from the maps.

```text
choose the Model and values -> partition -> read the map and metrics -> adjust and rerun
  -> subfloor (always) -> label the classes with the user -> rerun with --labels
  -> tree / compose when asked -> CartoScope only through the cartoscope-roi-geojson skill
```

## What the partition does

1. the top factor of each hexagon (`topK`; its posterior is checked against the row maximum);
2. `--smooth` rounds of a 6-nearest-neighbour majority vote (an opening and closing on the hexagon lattice);
3. connected components of one label, linked within `--link-factor` × the measured pitch;
4. the size floor (`--min-hex`, or `--min-area-um2` at the measured pitch): smaller components leave the domains but
   keep their component id, which `subfloor` ranks;
5. alpha-shape polygons per domain (`--alpha` µm);
6. classes: average linkage on the domains' mean posteriors (square root, unit length, cosine), merged while the
   similarity is at least `--cos-cut`; classes are numbered C01, C02 ... by size, domains D001 ... by size.

Every value has no default: it comes from the flag or from the Parameter file's `domains` module (`smooth`,
`min_hex` or `min_area_um2`, `alpha`, `link_factor`, `cos_cut`, `tree_supergroups`), and each flag's help says where
the values it quotes came from. The classes use mean posteriors, not gene profiles: two domains of different tissues
dominated by similar programs can share a class. Holes of ring-shaped domains are dropped from the polygons and
counted in the `holes` property.

Outputs (`-o <prefix>`): `<prefix>.geojson` (classes `DOM.<LABEL>` and domains `DOM.<LABEL>/D###`, a CartoScope ROI
file), `.assignments.tsv.gz` (one row per hexagon), `.classes.tsv`, `.metrics.json` (every value used, with the
Parameter-file origin), `.map.png`.

## Choosing a run

- The Model is the granularity dial: the Catalog's own Models of one family at several K. A higher K gives
  program-scale patches, not tissues.
- The metrics advise: coverage (share of hexagons in a domain), fragment share, boundary density, number of domains,
  median and largest domain. No metric picks the run; the user confirms from the map.
- Each run writes its own prefix: name prefixes by Model and values so earlier runs stay comparable.
- A run on an ROI (`-r`) partitions only the hexagons inside it.

## The sub-floor sweep (always)

A size floor does more than blur labels: it can drop whole instances of exactly the tissue a program is anchored on,
leaving them out of every class-based count. After every partition:

```bash
cartoagent domains subfloor <prefix> -k <K list> [--prep <dir>/prep] -o <prefix>
```

It lists every component under the floor with its hexagons, molecules (when measured), dominant factor and share, and
the mass of the listed factors (`<prefix>.subfloor_domains.tsv`), and gives the dominant-factor census of the
unassigned territory. Any program whose unassigned mass concentrates in a few sub-floor domains gets a follow-up
before any census or removal built on the partition is trusted: overlap with the user's ROIs, the `composition` of
the neighbourhood, marker counts. The dominant factor names a candidate; it never certifies one. When thin structures
are the question, the full route's Small program domains are the tool.

## Labelling the classes

- One batch table: per class its domains, area, cohesion and top factors (`.classes.tsv`, with the Runbook's names),
  plus the map. Drill down only into ambiguous classes, one at a time, with the map and the evidence.
- Evidence ranks: geometry the user drew by hand outranks earlier reviewed labels, which outrank fresh evidence from
  genes and names.
- Write the labels as `class_token<TAB>label` lines in the Runbook and rerun with `--labels`; two tokens given one
  label merge into one class. Members inherit their class's label.
- Labels stay DRAFT until the user approves them. A naming round against the user's Marker reference can read the
  partition (`annotate packets <store> --regions <layer>=<prefix>.geojson`, `characterize-programs` skill).

## Tree and compose

- `cartoagent domains tree <prefix> -o <tree dir>` replays the classes as a full merge log, checks that the cut
  reproduces every domain's class (exit 4 when it does not: report it, do not work around it), sweeps cut heights and
  forms supergroups (`--supergroups N` or `--group-cut C`: a display choice). It writes `tree.json` and a
  self-contained `tree.html` for the user.
- `cartoagent domains compose <prefix> --tree <tree dir>/tree.json --expand <groups> -o <frontier>.geojson` cuts the
  tree at one height and expands the named groups into their classes and member domains, reusing the partition's
  polygons. Titles: `DOM.<LABEL>` (one class), `SUP.<A+B[+n]>` (a group above the class level, named from its two
  largest classes), `DOM.<LABEL>.G<k>` (a group below it), `DOM.<LABEL>/D###` (a member domain). `-r ROI` keeps only
  member domains that touch the ROI. It refuses a result that loses any polygon part.

## CartoScope round trip

Nothing here uploads. Only when the user asks, and only through the `cartoscope-roi-geojson` skill (Bookmarks: `cartoscope-bookmark`):

- Make an upload-size file first: `domains compose ... --expand-all --max-kb 300` simplifies the polygons until the
  payload fits (a Bookmark is one database item of at most 400 KB; leave headroom).
- `cartoagent cartoscope stage --dataset <ds> [--sample <sample>] -r <file>.geojson --out <stage dir>` writes one
  CartoScope ROI object per file with the Sample's `catalogId`. Duplicate titles exit 4.
- The upload is one batch, confirmed once with its titles listed. Upload to a clean session; to discard a candidate,
  reopen the Launch URL rather than reloading.
- In CartoScope, the layer list's search box filters on the title prefix (`DOM.<LABEL>/` for the members of one
  class, `DOM.` for the whole partition), so groups can be hidden, recoloured or removed together.
- A Bookmark save is approved on its own (title, description), always Unlisted. Record its URL in the note above the step it belongs to.
  The title hierarchy in the GeoJSON is the record of the classes: a Bookmark has no group field.
