# A figure spec holds option values and rewordings, under the commands' own option names

Decided 2026-11-26:

- **A figure spec is a YAML file of option values and text rewordings for the commands that make a figure** (all
  `plot` subcommands, `sankey`, every `draw` subcommand, `figures compose`). It starts with `cartoagent-spec: 1`.
  `all:` holds values for every figure command that has the option (skipped where a command lacks it, so a house
  spec can be passed to every figure; a key that no figure command has is an error that lists the close matches,
  so a misspelt house key cannot pass unseen); a section named as the command is typed (`plot coloc:`, or the
  command's other name, `plot neighbors:`) holds values for that command, and a key it does not have is an error
  that lists the close matches. A key is the option name without the dashes (`font_size` is accepted too), so
  `--help` is the key reference. `texts:` is a list of rewordings, allowed in either place. `null` as a value
  drops what an earlier file gave.
- **Precedence, lowest to highest:** the code default, the `--spec` files in the order given (within a file the
  command's section beats `all:`), `--set OPTION=VALUE`, an option given on the command line. A flag and a
  `--set` that give one option two different values exit 4. A flag that beats a file value logs one info line.
- **A value is typed by the option's own argparse definition** (type, choices, nargs, append, store true or
  false), so no second description of the options exists. `--set` reads its VALUE as YAML where that is safe, and
  as the text typed where it is not (`na-color=#dddddd`, `title=Glomeruli: all` and `title=[draft] x` are texts;
  `null` or `~` means not set). Not settable from a spec or `--set`: positional arguments, `--out`, the options
  that name a Dataset, Sample, Runbook or Names table, `--params`, an option the command cannot run without
  (`sankey --layers`, `figures compose --row`), the spec options themselves, and the global options (`--json`,
  `--dry-run`, `--threads`, `-v`). What is drawn from stays on the command line, so a spec holds the look, not the
  whole recipe. The error names the key.
- **Rewording touches the text of a figure only.** `--text 'MATCH=NEW'` or a `texts:` entry rewrites a text of a
  plot just before every save, and again whenever the figure is measured to trim it or to fit an exact width, so
  those see the new text. MATCH is an id, else the drawn text, else the text as typed in the option; `*` stands for
  any run of characters, and a math subscript reads as its digit (`log2 fold` finds log₂ fold). Only `plot coloc`
  and `plot neighbours` give their texts ids (`title:0`, `key:size-title`); elsewhere a text is found by its
  wording, and equal texts are reworded together. An entry may also set `pt`, `color`, `weight`, `dx_mm`, `dy_mm`;
  a tick label (a row or column name, a number on an axis or colour bar) takes a new text only. An empty
  replacement is refused, so a note cannot be blanked this way. What a rewording cannot do: re-plan a layout that
  is worked out from text widths before drawing (a wider text gets a warning, "laid out for the old text", and
  the option that sets that text, where there is one, lays the figure out right); add or remove a text; change a
  colour, line or position other than of a text. A command section or `--text` that matches nothing exits 4 with
  the list of texts, after the figure is saved; under `all:` an entry that matches nothing is only recorded.
  Figures drawn pixel by pixel (the maps of `draw`, the page and letters of `figures compose`, and scale bars
  inside an input image of `plot panel`) have no text to reword.
- **Everything used is recorded.** When any of the options is used, the Record has `params.spec` (`files`, `set`,
  `values` with each option's value and where it came from, and `texts` with each rewording's old and new text and
  the number of matches `n`) and `inputs.spec` (the spec files, and any file an option value names, hashed as any
  input). Only `plot coloc` and `plot neighbours` write a caption file; it gets one paragraph, "Text reworded on
  the figure after it was drawn", with each old and new text. For the other commands the Record alone holds the
  rewordings. A command line without these options gives the same figure, caption, table and Record as before.
- **There is no code hook.** A spec cannot run code, and a figure is not changed by a script of the agent's own.

## Why there is no separate typed key vocabulary now

A second list of keys (a registry with its own names, types and groups of "looks") would have to be kept in step
with the options of every command, and every new option would need an entry before a spec could set it. The
options already have names, types, choices and help text, and `--help` shows them. Reading a spec through them
costs no per-option code and cannot drift. A key vocabulary can be added later on top of a spec file without
changing the files that exist.

## Consequences

- A new look option needs no new mechanism: it is settable from a spec, `--set` and `--dump-spec` the day it
  exists, and `cartoagent spec keys "<command>"` lists it.
- A wording change that no option covers is a `--text` or a `texts:` entry, not a request for a new option.
  Where an option sets the text (a title, a colour-bar title), the option is the better way: it lays the figure out
  for the new text.
  A new option is asked for only when neither does it.
- A Runbook may keep one house spec and pass it first, with a figure's own spec after it.
