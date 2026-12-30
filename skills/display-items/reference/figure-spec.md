# Figure spec: file layout and rules

```yaml
cartoagent-spec: 1
all:                       # every figure command that has the option; skipped where a command lacks it
                           # (a key that no figure command has is an error)
  font-size: 7             # option name without the dashes; font_size is accepted too
  dpi: 600
  trim: true
plot <command>:            # the command as typed; a key it does not have is an error with close matches
  color-title: "log2 fold"
  texts:                   # rewording of drawn text; in a command section every entry must match
    - {match: "OLD", text: "NEW", pt: 6, color: "#444444", weight: bold, dx_mm: 0.5, dy_mm: 0}
```

## Rules

- Order, lowest to highest: the default, `--spec` files in order (a command's section beats `all:` within a file),
  `--set`, an option on the command line. A flag and a `--set` that give one option two different values exit 4; a
  flag that beats a spec value logs one info line. `null` as a value drops what an earlier file gave.
- Values are typed as the option itself is typed (a number, a choice, a list, a switch). Not settable:
  positional arguments, `--out`, Dataset, Sample, Runbook and Names options, `--params`, an option the command
  cannot run without (`sankey --layers`, `figures compose --row`), the spec options and the global options
  (`--json`, `--dry-run`, `--threads`, `-v`). What is drawn stays on the command line: a spec keeps the look, not
  the whole recipe, and `--dump-spec` writes the look only (options that pick data, such as `rows`, `cols`,
  `top`, `focus`, are settable and are kept).
- `all:` values reach every command that has the option, also where they do nothing there (`trim: true` on
  `plot panel --strip-mm` gives that command's own warning), and an option of the same name can mean a different
  thing per command (`cell-mm` is a number in `plot crosstab`, `WIDTHxHEIGHT` in `plot coloc`). Put such an
  option in the command's section.
- A section may use either name of a command (`plot neighbors:` or `plot neighbours:`).
- `--set OPTION=VALUE` takes the value as typed: `--set na-color=#dddddd`, `--set 'title=Glomeruli: all'`,
  `--set 'title=[draft] x'`. A bare `true` or `false` is a switch value, so a text of that word needs quotes inside
  the value: `--set 'title="true"'`. `null` means not set.
- `--dump-spec FILE|-` writes the options in force as one command section (the `all:` and command split of the
  files is not kept), a comment after each line says where the value came from (the file's full path, `--set`,
  `command line`), so lines are long. It draws nothing.

## A page style

What every composed page of a Runbook shares, in one file passed as `--spec house.yaml`:

```yaml
cartoagent-spec: 1
figures compose:
  page-size: letter
  margin-mm: "6,top=3"
  tag-style: "pt=9,height=5,fill=#dddddd"
  panel-size: own
  letter-place: corner
  format: png,pdf
  pdf: vector
```

Put a value that holds `=` or `#` in quotes. `--row`, `--out` and the `--tag` text of a figure stay on the command line.

### The tag of a page

`figures compose --tag '<text>'` writes a text of any wording in a box on a fixed page; `\n` (or a real line break)
starts a new line. `--tag-style KEY=VALUE,...`, or `tag-style:` in a spec, sets the keys below; a key that is not named
keeps its default. Lengths are in mm.

| Key | Default | Meaning |
|---|---|---|
| `pt` | 11 | text size in points |
| `font` | the figure font | a font family; one that is not installed is replaced by the figure font, with a warning |
| `weight` | bold | `bold` or `normal` |
| `color` | #262626 | text colour |
| `align` | center | `left`, `center` or `right`: the lines in the box |
| `fill` | #d9d9d9 | colour of the box, or `none` |
| `border` | none | colour of the border, or `none`; it lies inside the box |
| `border-pt` | 0.5 | width of the border in points (give `border` too) |
| `width` | as the text needs | width of the box |
| `height` | 6.5 for one line; more for a large text and for each further line | height of the box |
| `pad` | 2.5 | room left and right of the text |
| `place` | top-right | `top-right`, `top-left`, `bottom-right` or `bottom-left` |
| `offset-x`, `offset-y` | 0 | from that corner of the margins into the page; below 0 into the margin |
| `gap` | 2.25 | room between the tag and the panels |

- The panels start below a tag at the top and end above a tag at the bottom, over the whole width of the page.
- The text is never wrapped or made smaller. When it does not fit a `width` or `height` that was given, the command
  exits 4 and says the size it needs.
- A style that sits in a spec does nothing on a page without a tag; typed on the command line it gives a warning there.

```bash
cartoagent figures compose --row <a>.png,<b>.png --tag 'First line\nsecond line' \
    --tag-style 'place=bottom-left,align=left,fill=none,border=black,weight=normal,pt=9' -o <out>
```

## Rewording text

- `match` is an id from `--list-texts`, else the exact drawn text, else the text as typed in its option; `*` stands
  for any run of characters. A subscript reads as its digit, so `log2 fold` finds log₂ fold. `text` may not be
  empty. To take a text off the figure use `--hide-text MATCH` (repeatable), or `- {match: "MATCH", hide: true}`
  in a spec; it must match a text too, and `--list-texts` marks it `(hidden)`. The place stays empty: the figure is not laid out again.
- Only `plot coloc` and `plot neighbours` give their texts ids (`title:0`, `row:5`, `key:size-title`). In `plot
  crosstab`, `dotplot`, `markers`, `composition`, `panel` and `sankey` a text is found by its wording, so equal
  texts are reworded together (`composition` draws `100%` once per bar), and a match on a number that changes with
  the data is fragile: use `*`.
- A tick label (row and column names, axis and colour-bar numbers) takes a new text only: `pt`, `color`, `weight`,
  `dx_mm`, `dy_mm` on it exit 4 in a command section and are passed by under `all:`. A new text for `100` changes
  every axis that draws `100`; one axis cannot be picked.
- In a command section or with `--text`, an entry that matches nothing exits 4 with the list of texts, after the
  figure was saved. Under `all:` it is recorded with `n` 0 and no message.
- `--list-texts` draws the figure and says for each text whether it can be reworded. A figure drawn as pixels (the
  maps of `draw`, the page and letters of `figures compose`, a scale bar inside an input image of `plot panel`) has
  no text to reword; `--text` there exits 4 after the figure is written.

## Limits

- A rewording does not lay the figure out again where the layout is worked out from text widths before drawing.
  `plot coloc --style fold --print-width-mm 90 --text 'bar-title:0=<long text>'` keeps 90 mm, but the long
  title can run over the key; only a warning ("laid out for the old text") is given. Where an option sets the
  text, use the option (`color-title`, `title`, `col-labels`), from the spec if needed: it lays the figure out
  for the text. Use `--text` for texts no option sets.
- Where a command measures the drawn figure (`plot crosstab`), a longer text changes the figure size. With
  `--print-width-mm` that can end in the command's usual "the names, bars and legends alone take ... mm" error,
  which does not say that the new text is the cause.
- Only text can be changed this way: not the colour of a bar, dot, chip or band, a line width, or the place of a
  key other than through the command's own options. A text cannot be added; it can be hidden (`--hide-text`).
- A rewording can remove a caveat from the picture (a panel title that says "draft names"). The Record and the
  caption keep the old text, but nothing warns. Check the new wording keeps what the old one said.
- Only `plot coloc` and `plot neighbours` write a caption file, so only there the rewordings are also in the
  caption. For the others they are in the Record alone.

## Record, caption, notebooks

- The Record gets `params.spec` and `inputs.spec` only when `--spec`, `--set` or `--text` was used.
  `params.spec` = `files`; `set` (the `--set` items as typed); `values` (one entry per option a spec or `--set`
  gave, `{value, from}`, and an option typed on the command line where it won over a spec value); `texts` (per
  rewording: `match`, `old`, `new` (lists when one entry matched several texts), `n`, `from`, and `pt`, `color`,
  `weight`, `dx_mm`, `dy_mm` when given). `inputs.spec` lists each spec file, and each existing file that an option
  value names, with its hash. An option the command lacks is not listed. The command's own params keep their shape.
- A `*.caption.md` the command writes gets one paragraph after the caption: `Text reworded on the figure after it
  was drawn: "old" -> "new"; ...`.
- In a notebook, `nb.step(..., spec="f.yaml", set={"font-size": 7}, text={"R1": "Region 1"})`; a spec file is an
  input of the step, so editing it makes the notebook out of date. A text that holds `=` goes in a spec file. `show_text=True` shows what the command printed.

## Rewording the caption a command writes

Some commands write a caption beside the figure (`OUT.*.caption.md`). Its sentences can be reworded or taken out
after it is written; the numbers in the other sentences stay as the command wrote them.

- `--caption-text 'MATCH=NEW'` replaces a sentence; `--caption-hide MATCH` takes one out. MATCH is the whole
  sentence, with `*` for any run of characters (`'By those calls*'`). A MATCH that meets no sentence exits 4 and
  lists the sentences.
- `--list-caption` prints the caption sentence by sentence.
- In a spec, under `all:` or a command: `caption-texts:`, a list of `{match, text}` or `{match, hide: true}`.
  Under `all:` an entry that meets no sentence of a command's caption is skipped.
- The Record lists each rewording under `params.spec.caption_texts`.

## A caption of your own (`--caption-file`)

`--caption-file FILE` replaces each caption the command writes with FILE, a Markdown or text template, its fields
filled with the values of this figure. The numbers come from the run, so the caption stays right when the figure
is made again.

- `{caption}` is the caption the command wrote (after `--caption-text` and `--caption-hide`), `{sentence.N}` its
  N-th sentence (from 1), `{params.NAME}` a value of the command's Record and `{result.NAME}` a value of its
  result. A dot names a value inside another: `{params.trim.width_mm}`. `{{` and `}}` are braces themselves.
- A number is written as it is (89.0 as 89), a list as `a, b, c`, true and false as yes and no. A field that holds
  several named values is an error that names the fields inside it.
- `--list-caption-fields` runs the command as usual and prints every field with its value. It works without
  `--caption-file`, to choose the fields.
- A field the figure lacks, or a sentence past the end of the caption, exits 4 with the list of fields; the caption
  stays as the command wrote it. A template that cannot be read, or a brace without its partner, exits 4 before
  anything is drawn.
- In a spec, under `all:` or a command: `caption-file: FILE`, relative to the spec file. Under `all:` it is
  skipped by a command that writes no caption; given on the command line or under the command, that exits 4.
- The Record has `params.spec.caption_file`, and the template under `inputs.spec` with its hash: editing the
  template makes the item out of date. In a notebook, `nb.step(..., caption_file="caption.md")`.
- The line that figure rewording adds (`Text reworded on the figure after it was drawn: ...`) comes after the
  filled template.
