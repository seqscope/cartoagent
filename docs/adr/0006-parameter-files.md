# Parameter files: no silent tuned defaults

The earlier analysis code moved every dataset-specific gate value (floors, bands, K, gene lists, coordinate units) out of its code
into per-dataset profiles shipped in its repository, under the ruling "profile, not default". cartoagent ports the
analyses that use these gates, but it ships no dataset data: Datasets come from public Catalogs, and what is learned
about one Dataset belongs to the Runbook that studied it.

So a gate value tuned on one dataset has no code default in cartoagent. A command takes it from a flag, whose help
says where such values came from, or from a Parameter file passed with `--params FILE|DIR` (repeatable; a later
file wins per value). When neither gives it, the command exits 4 and names the `module.key` and the flag.
Parameter files live in the Runbook, never in the package or a skill.

- Every value carries a class (TUNED, NULL, DECLARED, INHERITED, DRAFT, RULING, CONVENTION, PHYSICAL) and a source;
  other classes are refused, as are NaN and Infinity. A bare value in a Parameter file is DECLARED, with the file
  as its source.
- Generic values (a convention, a physical constant) may stay code defaults, stated with their class; a TUNED code
  default is refused.
- A gate's starting value that its author set or checked on one or two datasets (a DRAFT value of the earlier code such as
  `models qc`'s min_gain or min_cells) is not a code default either. It ships only as an example Parameter file
  under `docs/reference/params/`, each value with where it came from; the command's help and its exit 4 point to
  that file (`cartoagent params init --from` copies it into a Runbook).
- An optional detector whose inputs are not given returns UNMEASURED and is reported as not measured, never as
  negative.
- Each command that reads gates returns them in its `--json` result (`gates`: value, origin flag / params-file /
  default / unmeasured, class, source) and in its provenance JSON.
- Profile directories of the earlier code are read unchanged; `cartoagent params init --from DIR` copies one into a Runbook,
  marking every value INHERITED and keeping its original class, source and note in the new note.

## Consequences

- A first run on a new Dataset stops early with exit 4 for each tuned value it needs, rather than silently reusing
  values set on another tissue.
- Runbooks that reproduce an earlier analysis copy its profile in once and review each INHERITED value.
- A Runbook tracks its Parameter files (under `params/`) like its prompts and Names tables.
