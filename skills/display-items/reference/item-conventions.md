# Display-item conventions

The detail behind skill `display-items`: the file set of one item, sizes and fonts at print, the dot-plot
encoding, `plot panel` print options, and the figures manifest that `cartoagent figures` reads.

## File set of one item

| File | What it holds | Where |
|---|---|---|
| `<item>.message.md` | the main-text paragraph the item supports, with its key numbers; written first | the item's folder |
| `<item>.png` | the item at 300 dpi or more (what you and the user look at) | the item's folder |
| `<item>.pdf` | the same item, vector, text editable (TrueType embedded) | the item's folder |
| `<item>.svg` | strongly encouraged for matplotlib or R plots (`--svg`), skipped for raster maps; text stays text | the item's folder |
| `<item>.caption.md` | the legend: title, encodings, methods, thresholds, numbers, caveats, "draft names" | the item's folder |
| `<item>.*.provenance.json` | the command, inputs, parameters and the font used | the item's folder |

"The item's folder" is `items/<NN>-<name>/results/` for a display item, the `results/` of a common group for a
figure other notebooks read, and the group's `cache/` while exploring. In a Runbook of the earlier layout (one
with `run.sh`) it is the top-level `results/`.

Do not copy an item into `summary/`: the Report reads it from the item's folder. A
legend may refer to another figure as `{fig:ID}` or `{fig:ID:B}`; `cartoagent figures legends` resolves it.

## Sizes, text and fonts at print

| Quantity | Value |
|---|---|
| one journal column | about 89 mm wide |
| full page | at most 180 mm wide, 243 mm tall (the content box `figures check` uses) |
| smallest text | 5 pt at print (`figures check` fails smaller vector text) |
| panel letters | 13 pt bold |
| labels / legends / scale bars | 6 to 7 pt |
| images | at least 300 dpi at print (maps keep every pixel in the PDF) |
| font | Arial when installed, else Liberation Sans, else DejaVu Sans; recorded in provenance |

Mathtext in a print figure uses the same family, so log₂ and −log₁₀ match the text. Subscripts are smaller
than the text around them: at 6.5 pt a mathtext subscript is set at about 4.5 pt, so the check reports it. Use a
larger base size, or the Unicode subscripts (₂, ₁₀), which are set at the text's size (the font draws them small).

## `plot panel` at print size

| Option | Effect |
|---|---|
| `--print-width-mm 180` | the PDF and PNG are exactly 180 mm wide; panels keep one mm per µm and the widest row fills the width |
| `--text-pt label=7,letter=13` | point sizes at print; keys label, letter, legend, scalebar, note (print defaults 7, 13, 6, 6, 6) |
| `--letters top` | A, B ... above each panel, title beside the letter; `--letters` alone: a, b ... left of the title |
| `--first-letter P` | continue the letters of another figure or page; past Z come AA, AB ... |
| `--absent-note TEXT` | an image path that does not exist (or `-`) becomes a grey cell with TEXT |
| `--svg` | also an SVG with editable text |
| `--overview WHOLE.png` | the locator row above the panels (skill `spatial-maps`) |
| `--strip-mm 7.53 --letter A --title "One\ntwo"` | a strip of fixed height above the image (14 pt bold letter top left, 7 pt bold title bottom-aligned); the figure has exactly its laid-out size, so items made one by one line up in `figures compose` |
| `--title-gap-mm 2.2` | with `--strip-mm`: the space between the right edge of the letter and the start of the title (default 1.2 mm; with `--one-letter`, the row's title); a strip without a letter is not changed |
| `--strip-mm 7.53 --letter C --title T --titles 'i,ii,iii' --one-letter` | several images that are ONE panel: one strip as wide as the row (one letter, one title, still exactly 7.53 mm high), the tile titles (7 pt, `--text-pt tile=PT`) in a line of their own under it; `--panel-mm` is the width of one tile, `--print-width-mm` the width of the row |
| `--legend LAYER:TSV:K,K --legend-gap-mm 0 --legend-no-title` | the legend below the images: `--legend-gap-mm MM` is the space between the bottom of the images and the top of the legend (default 1.5 mm; 0 puts it directly under them); `--legend-no-title` draws no heading line (an empty `--legend-title ""` does the same for one legend; with no title given the heading is the layer's name); `--legend-pad-mm MM` is the space between the rows of entries. With `--strip-mm` the figure's height still holds the legend exactly |
| `--legend-inside LAYER:[COLORS.tsv:]K,K` | a one-column legend in the map's empty space (5 pt bold; `--text-pt inside=PT`) |
| `--legend-inside-where upper-left\|upper-right\|lower-left\|lower-right\|top-row\|bottom-row` | a fixed corner or row on every image, 1.2 mm from the edges (`--legend-inside-offset-mm DX,DY`); default `auto` |
| `--legend-inside-ncol N`, `--legend-inside-box [on\|off\|fill=..,alpha=..]`, `--legend-inside-chip square\|number`, `--legend-inside-weight bold\|normal` | columns, a box behind the legend (added by itself over drawn pixels), label number inside the colour square, text weight |
| `--overlay FILE.yaml` | marks over every image: lines, polygons, circles, markers with text; `key:` adds a legend line; writes `<prefix>.overlays.tsv` |
| `--legend-shares COMPOSITION.tsv[:ROI]` | adds "77.7%" to each line of `--legend-inside` (100 x `fraction`, one decimal) |
| `--scale-bar UM --scale-bar-where black-space\|lower-left\|lower-right\|upper-left\|upper-right` | a bar 0.5 mm thick, label beside it in readable units; `--scale-bar-pt PT`, `--scale-bar-label TEXT` |
| `--inset IMAGE.png --inset-pos CORNER --inset-frac F` | a closer draw over a corner (white 0.8 pt border) and its box on the map (solid white 0.6 pt); `--inset-scale-bar UM` |
| `--roi-style solid` | `--roi` outlines as solid lines (default dashed) |
| `--connectors sides` (also `--overview-connectors sides`) | dashed lines from the box to the image's left and right edges; with `--overview-box` and no `--overview` the image itself is the locator |

The output bytes repeat from run to run (no creation date in the PDF or SVG, SVG ids from content), so a changed
file means changed content. The result lists each panel's letter and image, the size in mm and each image's dpi at
print; images under 300 dpi are warned about.

## Dot plots

One encoding for every marker dot plot: what size and colour mean, the legends and the colour limit are in skill
`marker-dotplot`, `reference/dots.md` (the recipe is on that skill's commands page).

Never scale across methods. `plot dotplot` writes the tidy table beside the figure; keep it, and redraw from it with
`--tidy` when only the look changes, to another prefix than the first run (at the same prefix the redraw replaces
the Record that names the gene counts and markers tables).

For print: the colour bar reads "log₂ enrichment" with true minus signs; `--block-title-align right` sets each bold
block title to end where the row names end; a theme name with its own line break (`--genes 'First line
/\nsecond line:GENE1'`) is set on exactly those lines and stays level with the other theme headings, without the
thin line of a raised heading (a neighbour it would run into is raised instead). `--theme-headings level` keeps
every theme heading on one base line in one font size: a heading wider than its columns wraps onto more lines (at
spaces or after "/"), growing upward, and no heading is made smaller. A one-word heading wider than its columns
(a theme of one gene) reaches over its neighbours' columns, and they wrap to leave it room; when that is not
enough, headings move a little sideways over a neighbour that has room on one side. Only when nothing makes room is
a heading raised, and a warning names it. To keep it level then, give every theme heading a smaller font with
`--theme-font-pt PT` (default 6 pt, half a point under `--font-size`; try 5 for one-word headings over three
columns at `--cell-mm 2.7`), or more columns or a larger `--cell-mm`. `--theme-font-pt` changes the theme
headings alone, never the gene names or row names; keep it at 5 pt or more for print. The default, `raise`, wraps
a long heading once, makes it smaller, and raises a heading that would run into its neighbour.

## Sankeys for print

`sankey` options that change the look only (the masses and tables stay the same): `--total-width-mm MM` (the
whole figure, node labels included, is MM wide, and the PDF and PNG are saved at exactly that size; when MM is
too narrow for the labels the command exits 4 and names the least width that fits; `--width` is
the diagram without its labels), `--align top`
(columns start at the top; centred by default), `--node-gap-mm MM[,SMALL]` (space between nodes, 1.6 mm, and
next to a node too small to be labelled, 0.56 mm by default), `--label-collide down` (labels that would overlap
move down, with no leader lines; the figure grows at the bottom when labels end below the diagram),
`--no-label-box` (no pale box behind middle-column labels; the white outline
stays), `--band-alpha A` (band opacity, 0.45 by default), `--node-outline-color COLOR` (with `--node-outline PT`
for its width).

## The figures manifest

`<Runbook>/figures.yaml`; every path in it is relative to the Runbook. Its own outputs (`build_record.json`,
`STATUS.md`, `figures.pdf`, `legends.md`, `proof/`) go to `summary/results/figures/` (`results/figures/` in a
Runbook of the earlier layout, one with `run.sh`; the key `out_dir:` names another folder). The example below
uses the folders of the notebook layout; in the earlier layout the same keys take paths under `results/`.

```yaml
title: Figures of <the analysis>
page:                       # optional; the default page has a 180 x 243 mm content box
  width_mm: 190.5
  height_mm: 254
  header: "Figure {num}"
limits:                     # optional
  min_pt: 5
  min_dpi: 300
  require_arial: false      # true: a non-Arial font is a FAIL, not a WARN
scheme_pdf: external/scheme.pdf          # optional: the rough scheme the pages start from
figures:
  - id: overview                         # stable; never a number
    kind: main
    title: Where the programs lie
    use: parts                           # parts (default) or scheme
    scheme: {page: 1}                    # its page in scheme_pdf (optional clip_mm: [x0, y0, x1, y1] from top left)
    parts:                               # stacked top to bottom on the page
      - source: built
        file: common/<NN>-<what>/results/overview.panel.pdf
        build: cartoagent plot panel common/<NN>-<what>/cache/maps/a.png common/<NN>-<what>/cache/maps/b.png --print-width-mm 180 -o common/<NN>-<what>/results/overview
        inputs: [common/<NN>-<what>/cache/maps/a.png, common/<NN>-<what>/cache/maps/b.png]
      - source: external                 # a file the owner supplied
        file: external/schematic.pdf
        width_mm: 120                    # printed width (a PNG without dpi needs it)
        raster_text_pt: 6                # smallest text drawn into pixels, pt at that width
    legend: {file: common/<NN>-<what>/results/overview.caption.md}     # default: per part, its file name without .pdf/.png
                                         # plus .caption.md (overview.panel.caption.md), else the item prefix
                                         # without the plot kind (overview.caption.md)
    approved: "2026-11-04 (owner)"       # only on the owner's word
  - id: overview-detail
    kind: supp
    of: overview                         # numbered S1 (S1a, S1b when there are several)
    draft: true                          # numbered S1*
    hold: waiting for the owner's schematic
    text_waiver: {min_pt: 4.5, note: "owner, <date>: dense axis labels"}
items:                                   # display items, kept by `figures add | remove | rename`
  - name: 01-overview-maps               # folder items/01-overview-maps/
    image: items/01-overview-maps/results/overview.panel.png
    figure: overview                     # optional: the figure it belongs to (its number is shown beside it)
```

Further keys of `page:`: `size: letter`, `a4` or `WIDTHxHEIGHT` (in place of `width_mm` and `height_mm`); `margin_mm`
(one number, `"5,top=3"`, or a mapping of sides); `header_place: edge` (default, flush with the corner of the page),
`margin` (inside the margins) or `none` (no box and no room for it); `header_gap_mm`, `header_color` and `header_fill`.
A figure may have a `header:` of its own; with `header_place: margin` a `\n` in it starts a new line (then set
`header_mm`, the height of the box). The tag of a composed page has more keys (`figure-spec.md`). Pages made with `figures compose` are joined into one PDF at full size with
`page: {size: letter, margin_mm: 0, header_place: none}`; then also set the `limits:` `max_width_mm` and
`max_height_mm` to the page, or `figures check` fails a part larger than 180 x 243 mm.

| Key | Meaning |
|---|---|
| `kind` / `of` | main, or supp of a main figure id |
| `use` | what the assembled page shows: the parts, or the rough scheme page |
| `parts[].source` | built (a `build` command and its `inputs`), external (owner's file), scheme |
| `build` | one program and its arguments, run from the Runbook folder; a list for several; no shell syntax (use `bash script.sh`) |
| `inputs` | files, folders or globs whose content decides whether the part is stale |
| `approved` | the date and who approved the current version; an approval is not a freeze |
| `hold` / `awaiting` | why the figure is not rebuilt or switched yet |
| `text_waiver` / `dpi_waiver` | a lower floor the owner accepted, with a note |
| `legend` | `{file, section}` or a list of them (the `## ...` section whose heading contains `section`) |
| `items` | the display items (`name`, `image`, `figure`); format in docs/reference/display-items-format.md |

`figures check` measures each part at the size its page places it: the part within the content box, vector text
present and at least `min_pt`, fonts, images at least `min_dpi`, and `raster_text_pt` against the floor. A part
larger than the content box is a FAIL even though `assemble` would shrink it: build it at its final size.
