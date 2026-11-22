# One view description drawn two ways; the interactive map is for looking only

Users want to pan and zoom the tissue behind a figure without leaving the notebook. The user decided (2026-11-14)
that cartoagent gets an interactive map, and that it is the interactive counterpart of a static image, for looking
only.

- **One description, two drawings.** One description of a view (data source, layers, colour table, frame or ROI,
  orientation) is drawn two ways: the existing `draw` commands make the static image, and the viewer makes a
  MapLibre + PMTiles map.
- **The static image stays the record.** It is the pixel-checked Display item and it is what the agent
  looks at. The map is optional per item and is shown beside the static image.
- **Nothing a notebook computes depends on the map.** One convenience is allowed: the map can print its current
  view in µm, for pasting into a cell.
- **Scope, in this order,** each measured before the next: (A) images and outlines: H&E and DAPI, cell boundaries,
  ROIs, Tissue sections, regions; (B) coloured label maps (Factors, clusters, domains) in the same colours as the
  static image, with a legend; (C) molecules and gene expression. Regions cartoagent makes (GeoJSON) are overlaid
  directly. Colouring deposited cells from a small id-to-value table comes when it is needed.
- **Data.** The browser reads CartoStore directly over public https (verified: partial-file reads, no proxy, no
  credentials, no local copy). Local files that have tiles (a local cartloader Run directory) are in scope and are
  built after CartoStore. Their tiles are passed over the map's own connection to the notebook session, so only
  the Jupyter port is needed; only files named from Python can be read, anywhere on disk, and no extra package is
  needed. A small local file server is kept only for exported HTML pages. Where there are no tiles (FICTURE2
  output only) there is the static image only, with one line saying why. cartoagent never builds tiles just for
  the map unless asked.
- **Where it runs.** Locally, or on an HPC node through an SSH tunnel, with no second tunnelled port. JupyterLab
  is the only supported front end for the map. The notebooks are ordinary `.ipynb` files and still open and run
  in VS Code, where they show the static images; nothing may depend on the map working there, and it is untested.
- **Where it lives.** Inside the cartoagent package as an optional part (a pip extra), in its own folder with a
  narrow connection to the rest so it can be split out later. Its JavaScript is built once and committed: users
  never need Node, and it is never loaded from a CDN. cartoagent commands never require it.

## Open

- **The route for local files is chosen but not fully verified.** It was run in JupyterLab on one machine and
  worked through a stand-in for a tunnel with every port but the Jupyter one blocked (research note 07). Still
  unverified: a real SSH tunnel to an HPC node; a slow link; raster tiles from local files; and whether the map
  answers while a long cell runs (it did once, and needs a re-check).
- **Molecule tiles are not thinned when zoomed out.** In the survey one zoom-10 tile of one gene bin was 3.9 MB and
  a new view of all genes took 5 to 10 s. Whether scope (C) lives with today's tiles behind guards, or waits for
  thinned tiles made upstream, is not decided; (C) is measured before it is built.

## Considered Options

The reasons are the writer's summary, not the user's words, unless the entry names the user or a research note.

- Embedding CartoScope as the viewer: not doing (the user's decision, 2026-11-14).
- Copying celldega code: not doing (the user's decision, 2026-11-14); its licence is academic-only (research
  note 03). Ideas only.
- The map as the Display item, or as what the agent checks: rejected; a saved notebook holds no map state and a
  clean run without a front end has no map at all, so the map cannot be pixel-checked.
- Two separate descriptions, one for the image and one for the map: rejected; the user could tune one picture
  while the agent checks another.
- Reading analysis inputs from the map (a click, a drawn shape): rejected; the map is for looking only. A view
  printed in µm and pasted into a cell is an ordinary typed input.
- Building tiles for every new result so it can be shown: rejected as a default; it is a copy and a slow step per
  result. Only when asked.
- A separate package or repository from the start: not chosen; an optional part of cartoagent in its own folder is
  enough now, and the narrow connection keeps the split possible.
- Loading the JavaScript from a CDN, or building it on the user's machine: rejected; the map must not depend on
  an outside server for its code, and users must not need Node.

## Consequences

- The browser becomes a second anonymous reader of the same public files; no credentials are involved and nothing
  is written ([0001](0001-public-catalogs-only.md) stands). Driving CartoScope itself stays as in
  [0007](0007-driving-cartoscope-in-the-browser.md).
- A Dataset opened as FICTURE2 output only has no map of its local files ([0010](0010-local-ficture2-route.md)).
- The map adds no test of pixels: the pixel check stays with the static image
  ([0011](0011-notebooks-are-the-analysis.md)).
- A committed JavaScript build has to be rebuilt and re-committed by a developer when the viewer changes.
