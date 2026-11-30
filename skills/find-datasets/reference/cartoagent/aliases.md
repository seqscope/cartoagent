# Add an Alias to a Runbook

New Runbook: `cartoagent runbook new <name> --dataset <alias>=<Catalog address>` (skill `runbooks`, *Start*:
the full address, not the id alone). Existing Runbook: add a line under `datasets:` in its `runbook.yaml` with your
file-editing tool:
```yaml
datasets:
  <alias>: <Catalog address (s3://.../catalog.yaml), or path relative to the Runbook>
organism: {<alias>: <human|mouse|...>}
tissue: {<alias>: "<tissue (condition)>", "<alias>/<sample>": "<this Sample's tissue>"}
```
- Alias: short, lowercase, about the role (`tissue`, `disease`, `control`), valid only inside that Runbook.
- **Organism and tissue:** top-level maps keyed by `<alias>` or `<alias>/<sample>` (the Sample's own entry wins).
  `info` prints them, and annotation reads them; a missing value makes annotation exit 3. Take them from the
  user or from what the Catalog plainly states; never guess, and say where they came from in a comment in `runbook.yaml`.
- An Alias can also be a mapping that carries the Expansion factor and a **Sample sheet** (what the user or you
  concluded about each Sample, with its basis; never presented as Catalog facts):
  ```yaml
  datasets:
    <alias>:
      ref: <Catalog address, or path>
      expansion: 3                       # only for an expansion assay whose factor is not known to cartoagent
      samples:
        <sample>: {condition: <value>, donor: <value>, basis: "<where this came from>"}
  ```
  `expansion:` and `samples:` may instead be top-level maps keyed by Alias (not both places for one Alias). The
  Sample sheet's keys must be Samples of the `multi-catalog.yaml`. `da samples` and other group comparisons
  read their groups from it.
- **Local data:** give the Alias both a local path and its public reference, so the Runbook reruns anywhere:
  ```yaml
  datasets:
    <alias>:
      local: <Run directory or Catalog, relative to the Runbook folder>
      public: <Catalog address of the public copy>    # ref: is a synonym
  ```
  The local path is used where it exists, else the public one with a warning. `public:` also names the
  public copy for CartoScope and pairs a Run directory that has no `cartl/` Catalog. An Alias with only `local:` works
  in a Private Runbook (`runbook check` warns); Promotion needs `public:`. Never write a machine path into a Runbook
  meant for the group or the public: keep it relative.
- **No Sample sheet yet?** `cartoagent samples profile <alias> -o <out>.profile` gives per-Sample marker levels,
  enriched genes, Sample similarity and a XIST / Y-gene sex check. Write what you conclude into `samples:` with
  its basis (for example "samples profile: XIST high, no Y genes") and show it to the user.
- **Multi-sample dataset:** alias the Multi-sample dataset id (needed for `de samples`). Pass `-s <sample>` to
  per-Sample commands (`info`, `composition`, `draw`, `de region`, ...); `de samples` names its Samples with
  `--samples A,B` and refuses `-s`. Aliasing a Sample's own id (`<parent>-<sample>`) also works without `-s`, but
  then that Alias cannot reach the other Samples.
- An Alias belongs to its Runbook. It resolves with `--runbook <name>` / `CARTOAGENT_RUNBOOK`, when the command's
  `-o` lies inside the Runbook, or when the command is typed inside the Runbook's folder. Anywhere else the word is
  an "unknown dataset" (exit 4); the message names the Runbooks that define it (`alias_of_runbooks` in the
  `--json` result): add `--runbook <name>`, and tell the user which Runbook the name came from. A warning
  "is also a CartoStore id" or "is also a folder" means the word has a second meaning outside the Runbook's
  folder: tell the user which one was read. Verify: `cartoagent info <alias> --runbook <name>`; then `cartoagent runbook check <name>`
  (a key repeated in one mapping of `runbook.yaml` is an error).
- Say why this Dataset, Sample, model and Layer were chosen in the note above the first step that uses them.
