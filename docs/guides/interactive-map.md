# The interactive map

In a notebook you can look at a region live, with pan and zoom, beside its static image. The map is for
looking. The static image is the result: it is the one that is checked, kept as a display item and shown in a
report, and no analysis may depend on what the map happens to show.

The map works in JupyterLab only. It is not CartoScope and it does not need a CartoScope session.

## Install

```bash
pip install 'cartoagent[map]' jupyterlab
```

Use JupyterLab 4.4 or newer, in the same Python environment as cartoagent. With an older JupyterLab the map
still works, but while a cell is running it waits for the cell to end before it loads new tiles.

## One description, two drawings

A cell describes the view once. The static images and the map are both made from that description, so they
show the same frame at the same scale:

```python
from cartoagent import viewer

desc = viewer.describe("kidney", bbox=[1255, 1895, 1515, 2155], scale=0.5, layers=["dapi", "cells"])
nb.draw(desc, out="cache/maps/field")     # the static images
viewer.show_map(desc)                     # the map, below the cell
```

- `"kidney"` is the Dataset's Alias in `runbook.yaml`. In this example it stands for
  `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml`.
- `bbox` is the frame in µm, as in the `cartoagent draw` commands. To frame one ROI instead, give
  `roi="../../common/01-regions/results/glom.glom_05.geojson", pad=25`.
- `scale` is µm per pixel of the static image; `orient` and `rotate_deg` turn the view as `--orient` and
  `--rotate-deg` do.
- `layers` are drawn from bottom to top: an image layer by its name (`"dapi"`, or an H&E image the Dataset has),
  `"cells"` for the cell outlines of the default segmentation, or `"cells:<cell model>"`.
- `outlines=["<file>.geojson"]` draws ROI outlines on top.

`nb.draw` runs one `cartoagent draw` command for each kind of layer and writes
`cache/maps/field.dapi-raster.png` and `cache/maps/field.xeniumranger-cells.png` here. Each is an ordinary step
with its own record. `viewer.show_map` first prints one line that describes the view:

```text
map: dapi, cells; frame 1255 1895 1515 2155 µm; orientation raw
```

Then it shows the map, in a box of the same pixel size as the static image, with a switch for each layer and a
scale bar.

## Looking around, then fixing the view

While you explore, keep the map in a name and ask it for the view you have moved to:

```python
m = viewer.show_map(desc)
```

```python
m.print_view()        # prints the current view as --bbox ... in µm
```

Copy the numbers into `viewer.describe(...)` and run the cell again: the static image is then drawn for that
view. Before the notebook is run from top to bottom in a fresh session, write the line as `viewer.show_map(desc)`
alone and take `m.print_view()` out: in such a run there is no map and `m` would be empty.

## Where the data is read from

| The Dataset is | The map |
|---|---|
| in CartoStore or another public bucket | your browser reads the tiles directly from the bucket |
| local files with tiles (a local Catalog, or a Run directory with its PMTiles) | the tiles go through the connection JupyterLab already has with the notebook; no web server is started and no second port is opened |
| local FICTURE2 output only, with no tiles | no map: one line says so, and the static image is made as usual |

**On a cluster, through an SSH tunnel.** Because local tiles travel over JupyterLab's own connection, forwarding
the one JupyterLab port is enough. On the cluster:

```bash
jupyter lab --no-browser --port 8888
```

On your laptop:

```bash
ssh -N -L 8888:localhost:8888 <user>@<login node>
```

Then open the address JupyterLab printed in your laptop's browser. For a Dataset in a public bucket the browser
on your laptop reads the tiles itself, so the laptop needs internet access; the cluster node does not.

## When there is no map

`viewer.show_map` never stops a notebook. When it cannot show a map it prints one line that says why, and the
static image is still made:

- the notebook is not open in JupyterLab (it was run from the command line);
- the extra is not installed: `pip install 'cartoagent[map]'`;
- the Dataset has no tiles;
- `CARTOAGENT_OFFLINE` is set and the tiles would come from the network;
- none of the layers of the view can be shown on a map.

A run by `cartoagent notebook run` prints only the first line and stores no map in the notebook file, so the
file does not change from run to run.

## A page to open without JupyterLab

```python
viewer.to_html(desc, "results/field.map.html", image="cache/maps/field.dapi-raster.png", title="Field")
```

writes one local HTML file with the map and, beside it, the static image. It opens from disk in a browser and
loads nothing but the tiles, which the browser reads from the public bucket. It works for a Dataset in a public
bucket only: a page opened from disk cannot read your local files, so a view with a local layer is refused with
one line. The page is a local file; cartoagent never uploads it.

## In a display item

An item notebook may show the map beside its image. Nothing changes for the item: `cartoagent figures verify`
compares the static image only, and the map is never stored or compared.

## Not built yet

- Maps coloured by label: factors and hexagons.
- Molecules and genes on the map.

Draw those as static images with `cartoagent draw factors`, `draw hex`, `draw genes` and `draw molecules`.
