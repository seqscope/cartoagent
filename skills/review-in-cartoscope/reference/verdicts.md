# Verdicts

`roi review build` writes a sheet with empty `verdict` and `note` columns; `roi review merge` accepts only these
verdicts (any other value exits 4; an empty verdict means "not reviewed yet").

| verdict | meaning | what it does to the reading |
|---|---|---|
| `spillover` | foreign molecules inside the outline come from a neighbour; the outline itself is plausible | the foreign signal is not this cell's expression |
| `merged-cell` | the outline covers two cells | the cell's profile is a mixture; a segmentation flag |
| `real-expression` | the molecules belong to this cell | supports the call being tested |
| `mis-assigned` | the outline is another cell type that passed the call (for a foreign-dominated profile, the cell is the neighbour's type, not the called type) | the call is wrong for this cell |
| `clean` | a reference cell with nothing foreign in it | the reference holds |
| `unclear` | the viewer does not settle it | neither supports nor refutes |

Free text goes in `note`: what was seen, where, and which layer showed it.

## Reading the verdicts

- Report counts per verdict and per class, with the selection rule next to them: a verdict describes the selected
  cells, not the cohort. Twelve cells chosen as the strongest cases say how often the strongest cases are
  artefacts, not how common the effect is.
- A clean reference judged `spillover` or `merged-cell` questions the reference set itself; say so.
- `unclear` is a result. Do not re-ask the reviewer to choose unless the user wants a second pass; a second pass is
  a new sheet column or a new set, never an overwrite.
- The verdict outranks the automated call for that cell in the merged table (`cells_verified.tsv`); keep the
  automated call beside it.
- Cite the Bookmark the reviewer used next to every number that rests on the verdicts.
