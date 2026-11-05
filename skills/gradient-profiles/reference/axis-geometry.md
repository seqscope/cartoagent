# Axis geometry: coordinates, sign convention, band and zones

How `cartoagent profile axis` turns a polyline into coordinates, which molecules it keeps, and what the zone ROI
files hold. The code is `cartoagent/profile.py` (module doc); this page is what you need to draw an axis and to
describe it in a caption.

## 1. Coordinates s and d

- The axis is a polyline P0, P1, .., Pn in µm, in the Catalog frame (y up, as CartoScope shows it).
- Each molecule is projected onto its nearest point of the polyline.
  - `s` = arc length of that point from P0 (µm). `s` runs from 0 at P0 to the axis length at Pn.
  - `d` = signed distance from the molecule to that point (µm).
- The first vertex is the reference end: put it where the comparison starts (unaffected tissue, the surface, the
  lesion core). `profile axis-pick --reverse` or reversing the vertex list flips `s`; it also flips the sign of `d`.

## 2. Sign of d

- **d > 0 is LEFT of the travel direction P0 → Pn in the y-up frame** (the CartoScope view).
- `cartoagent draw` images are y-down (row 0 = ymin), a mirror image of that view, so in a `draw` PNG d > 0
  appears on the **RIGHT** of the travel direction. A `draw` image made with `--orient yup` matches CartoScope
  again: d > 0 on the left.
- Check it on one point when the side matters (basal vs surface, inside vs outside a curve): take the axis
  `P0 = (0, 0)`, `P1 = (100, 0)` (travelling +x). A molecule at (50, 10) has s = 50 and d = +10 (above the line in
  the y-up view, below it in a y-down image). In a real Sample, pick a molecule (or a vertex of the band) on the
  side you care about, read its coordinates from the map's sidecar (`px_to_um`), and see which sign it gets.
- `--depth-range DMIN,DMAX` uses the same sign: `--depth-range=0,100` keeps only the left side (y-up), for example
  the tissue side of an axis drawn along a surface.
- `plot profile --heatmap` draws d > 0 as "left of the axis", with the same convention.

## 3. The band: caps, corners, folds

- Kept molecules: DMIN ≤ d ≤ DMAX (`--band B` is [-B, B]), inside the union of the `-r` ROIs when given, and with
  K1 in the given labels for every `--mask LAYER:K,K`. Only the band's bounding box is extracted.
- **Flat caps:** a molecule whose nearest point is an end vertex reached from beyond the end (before P0 or after
  Pn) is dropped. The band does not wrap round its ends.
- **Corners:** at an outer corner the nearest point is the vertex itself, so the band has a round wedge there; at
  an inner corner the nearer segment wins. Both are exact, but at a tight bend the two sides of the band can meet.
- **Folds:** when the band width exceeds the radius of curvature, or the axis comes back near itself, molecules
  are assigned to whichever part of the axis is nearest, which is not always the part you meant. Keep vertices
  further apart than the band half-width and bends gentle. The command samples for folds and warns; zone
  polygons are then approximate.
- `<out>.profile.band.geojson` is the band polygon as a CartoScope ROI. Draw it on the map
  (`draw factors -r <out>.profile.band.geojson --outline`) and look at it before reading any curve.

## 4. Bins

- Bins of width `--bin` along `s` from 0; the last bin may be shorter (it ends at the axis length).
- `--depth-bin` adds bins along `d` (from DMIN) for the s × d table (`<out>.profile2d.tsv`).
- Per bin: `bin_count` (sum of molecule counts), `labeled_mass` per layer, then per label `mass`, `fraction`
  (of the labelled mass), `per1k` (per 1000 counts of the bin), `n_molecules` (K1 == K) and `coverage`.

## 5. Zones

- `--write-zones S0,S1,..,end` cuts the band into zones [S0, S1), [S1, S2), ..; `end` = the axis length.
- A zone polygon is the set of points whose nearest axis point has s in [s0, s1) and d in [DMIN, DMAX]. It is
  built per segment: rectangles cut at the bisectors of interior vertices, plus the round wedge of an outer
  vertex that lies inside the zone, intersected with the ROI union. A break may sit on a bent vertex.
- The polygons are exact up to the polygon approximation of the arcs, unless the band folds onto a non-adjacent
  part of the axis (warned). `composition -r <out>.zones.rois.geojson` therefore reproduces the band's molecules
  per zone up to boundary rounding.
- **Masks are not in the zone files.** A mask is a per-molecule rule (top label in a set); a polygon cannot hold
  it. A zone file selects the band geometry only. When the profile was masked, restrict the zone analysis in the
  same way where the command allows it (`de region` and `markers` work within each factor or label), and say so.
- Put breaks on multiples of `--bin`, so a zone is a whole number of bins and per-zone sums from the profile
  table equal the zone composition.
- Outputs: `<out>.zones.rois.geojson` (all zones; `composition` reads one ROI per feature),
  `<out>.<zoneNN>.geojson` (one zone each, for `markers` and `de region`, which take one ROI per `-r`) and
  `<out>.zones.tsv` (zone, s_start, s_end, d_min, d_max, area_um2, n_molecules, count, file). The ROI files carry
  the Dataset's Catalog id, so CartoScope accepts them (`--catalog-id` to change it).

## 6. Axes traced from a factor mask

- `profile axis-options` takes the hexagons whose top factor is one of `--factors` (or whose posteriors over them
  reach `--min-posterior`), joins pieces of the mask closer than each `--links` distance, and traces the longest
  path through each piece with at least `--min-points` hexagons. Chains are numbered longest first, per link and
  per Tissue section (`--sections`).
- `profile axis-pick PREFIX --link L --chains I,J` recomputes those chains, takes them in the given order (each
  later chain turned to start at its end nearer the previous one; the gap between them bridged by a straight
  segment) and writes one LineString in µm with a figure beside it.
- A traced axis follows the mask's centre line. It is still a choice (link distance, chains, direction): record
  the command in the Runbook and look at the band on the map as for a hand-drawn axis.

## 7. Curved bands (`profile band`)

- From a centre (`--center X,Y`) and an angle range (`--theta T0,T1`, degrees counter-clockwise from +x in the
  y-up frame; T1 < T0 wraps through 180), the band's inner and outer boundaries are found per angle bin as
  `--quantiles` of the band molecules' radius, smoothed over 5 bins.
- Every band molecule gets a relative depth (0 = outer surface, 1 = inner surface) and an arc position along the
  band's mid-line (µm from T0). `--depth N` gives N equal depth bins, `--depth E0,E1,..` named layers.
- `<out>.band.geometry.json` and `<out>.band.roi.geojson` hold the boundaries: draw them on a map before reading
  depth curves; a centre placed off the curvature centre makes the depth uneven along the arc.
