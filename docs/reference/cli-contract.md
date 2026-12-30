# CLI contract

What scripts, agents and the Lambda handler can rely on for every `cartoagent` command.

## Exit codes

| Code | Meaning | What the caller does |
|---|---|---|
| 0 | success | |
| 1 | internal error: an unexpected exception (a cartoagent bug or an input it does not handle) | report it; rerun with `-vv` for the traceback |
| 2 | usage error (bad options, a command group without a subcommand) | fix the call |
| 3 | **ambiguous: ask the user** (several Samples, which model, whether transcripts go public, …) | show `choices` to the user and wait |
| 4 | user-fixable (missing file, unknown Dataset, a Bookmark link given as a Dataset, failed check, incomplete genes_all or lost decode labels) | read the message; fix or ask |
| 5 | an external tool failed (punkst, spatula, pmpoint, pmtiles), the public data could not be reached at all (`NoNetwork`), or no notebook session could start (`NoLocalConnection`: the shell may not open a local connection) | read the message (last lines of the tool's stderr); for `NoNetwork` and `NoLocalConnection`, stop: the user changes a setting of their tool or runs the command themselves |

`NoNetwork` is raised when a remote Catalog or the CartoStore index gets no answer and no cached copy exists:
"cannot read s3://.../catalog.yaml: the connection was refused or blocked ([Errno 61] Connection refused). No
command can read the data from here. Stop and tell the user to allow network access for commands in their coding
tool; do not copy a cache from another folder." The middle part names the cause (the name of the server could not
be looked up; the connection was refused or blocked; the server did not answer in time; the server could not be
reached). `cartoagent doctor` prints the same advice under "CartoStore: NOT reachable (...)" and gives it as
`network.advice` in its JSON result. An answer of the server with an error (HTTP 403, 404) stays exit 4. With a
cached copy the command goes on and warns "cannot read <ref>: <cause>; using the cached copy (N h old)".

An option given without its value (exit 2) is followed by one line that says what the option takes:
"--genes/-g needs a value after it. It takes: comma list of genes, e.g. --genes NPHS1,PODXL: ...".

At start-up cartoagent sets `MPLCONFIGDIR` and `IPYTHONDIR` to `<cache>/config/matplotlib` and
`<cache>/config/ipython` when the variable is not set and the usual folder under the home folder cannot be
written (a sandbox); otherwise it leaves both alone.

## `--json`

`--json` is a global option and comes before the command:

```bash
cartoagent --json doctor --offline
```

stdout then carries exactly **one JSON object**; human-readable text and logs go to stderr.

```json
{"ok": true, "command": "runbook new", "exit_code": 0,
 "result": {"runbook": "kidney-first-look", "location": "personal", "path": "…", "note": "…"},
 "warnings": []}
```

```json
{"ok": false, "command": "runbook promote", "exit_code": 3, "error": "AmbiguousError",
 "message": "decide whether the transcripts of 'kidney-first-look' become public",
 "choices": ["--transcripts", "--no-transcripts"], "warnings": []}
```

Three optional keys:

- **`names`**: a command that read label names adds a top-level `names` object,
  `{"<dataset>": {"<layer>": {"source_counts": {source: n}, "draft_used": bool, "n": int, "draft_k": [K],
  "tables": [path]}}}` (`draft_k` and `tables` only when they apply). The `source_counts` keys are `override`
  (`--names`), `runbook` (the Runbook's Names table), `catalog_alias`, `alias_ai` and `K` (no name). When
  `draft_used` is true, outputs and captions must say "draft names". The key is absent when no names were read.
- **`genes_all_kept`**: a command that checked a Sample's `genes_all.pmtiles` adds
  `{"<dataset>/<sample>": {"kept": f, "decode_labelled": {decode: f}, "decode_kept": {decode: f},
  "genes_all_count": n, "gene_bins_count": n, "box": [...]}}` (`reason` and `unchecked` when the check could not
  run). `kept` is the share of the gene bins' molecules that genes_all holds in a check tile; `decode_labelled` is
  the share of exported molecules that carry a label of each decode Layer. Below half of either, the command
  exits 4 (also with this key) unless `CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1`; every export actually read for a
  decode Layer is also measured on its own. `cartoagent info DATASET --check-genes-all` prints the check.
- **`result` on a failure**: a failing command (exit 4 included) may also carry `result` when it has structured
  detail to return. For example, a failing `names check` puts its full `errors`, `warnings` and `drafts` lists
  there, while `message` shows only the first few errors. A command sets it with
  `err = UserFixableError(...); err.result = {...}; raise err`.

## Provenance

Every command that writes analysis outputs also writes `<out>[.<kind>].provenance.json`. It records:

- the cartoagent version and git commit
- the exact command line and working directory
- the time
- inputs, outputs and parameters
- every external tool command that ran
- which label names it read (`names`, the same object as in the `--json` result), when it read any
- the genes_all checks it ran (`genes_all_kept`, the same object as in the `--json` result), when it ran any
- the full code commit and whether the checkout had uncommitted edits (and in which files), the versions of punkst,
  spatula, pmpoint, pmtiles and of Python and its plotting libraries, the checksum of each output and of each
  input file it names (record version 2; keys in [Display items format](display-items-format.md))

A custom script writes the same record with `cartoagent.record.write(...)`, so that `cartoagent figures add` can
trace a display item through it.

Commands that share an output prefix use different `<kind>`s, so they never overwrite each other's
provenance.

**A command run as a step of a notebook** (through the cell helper, [Notebooks reference](notebooks.md)) writes
the same record, with two differences: the record has a `step` key (`notebook`, `key`, `cell_sha256`, `reads`)
naming the cell that ran it, and its paths are relative to the Runbook, so a record kept beside tracked results
holds no machine path. The helper tells the command about the step through environment variables:

| Variable | Set by | Meaning |
|---|---|---|
| `CARTOAGENT_NOTEBOOK` | `notebook run`, for the session | the notebook being run |
| `CARTOAGENT_CLEAN_RUN` | `notebook run`, for the session | `1` during a run of the whole notebook in a fresh session |
| `CARTOAGENT_STEP` | the helper, for one step | JSON `{notebook, key, cell_sha256, reads}`, copied into the record |
| `CARTOAGENT_STEP_LOG` | the helper, for one step | a file that gets the path of each record the step writes |
| `CARTOAGENT_RECORD_ROOT` | the helper, for one step | the Runbook folder that record paths are relative to |

`cartoagent notebook run` exits 0 when every notebook ran; 3 when a step needs a decision (its `choices` are
passed through) or when `--out-of-date` is given alone; 4 when a notebook failed in its own code, something must
be run first, or a layout rule is broken; 5 when a tool of a step failed or no notebook session could start.
`--out-of-date --all` runs every out-of-date required notebook and every notebook, required or not, whose file
does not hold the outputs of a run made in this Runbook; the result of an `--out-of-date` run lists under
`no_outputs` what still holds none. A run of the whole notebook writes the Runbook's name into the run file
(`clean.runbook`). `cartoagent notebook status --strict` exits 4 when a required notebook is not in order, or
when any notebook does not hold the outputs of a run or was run in another Runbook (`hand_over` in its result:
`ready`, `no_outputs`, `never_run`, `run_elsewhere`, `why`, `command`). `cartoagent runbook check` gives an error
for the same notebooks. `cartoagent figures verify` exits 4 for an item of the
notebook layout that is not verified, and 3 when a step needs a decision.

`cartoagent report export` always writes the Report and exits 0, also when it warns that something behind the
Report is not in order (a required notebook out of date or failing, a Display item that is not verified, a
table or image changed by hand, a number that cannot be read). With `--strict` it exits 4 after such a warning;
the page is still written, and the message starts with `Report written: <path>` and lists what is not in
order. There is no Draft report and no `report recheck`
(`docs/adr/0024-no-draft-report-the-export-always-writes-the-report.md`). It exits 4 or 5 and writes no page when the Report notebook fails for another reason
than a number whose row is gone, and 4 ("no page was written: ...") when another notebook does not hold the
outputs of a run; `cartoagent report check` without a spec path then says "nothing was checked: ...". Its `--json` result gives the page (`html`), what is not in order
(`problems`: each with `kind` `not-clean` or `number-gone`, `what`, `now`, `message` and the `claims` it stands
behind), what changed (`what_changed`, plain lines, against `changed_since`: "round N" or "the last export"),
and every warning (`warnings`). `cartoagent report check` and
`report build` with a spec path keep their exit codes: 4 on errors, and on warnings with `--strict`. `report
init` and `report build` exit 4 and write nothing ("nothing was written: ...") when the file would land in the
`summary/` of a Runbook that has `summary/claims.yaml`, or that has notebooks and no `summary/report.yaml`:
there the Report is written only by `report export`. The files
and fields: [Notebooks reference](notebooks.md#the-report).

## Global options

| Option | Effect |
|---|---|
| `--json` | one JSON result on stdout |
| `--dry-run` | print external tool commands instead of running them |
| `-v` / `-vv` | log tool commands / debug |
| `--threads N` | threads for the tools (default `CARTOAGENT_THREADS` or 8) |

## Subcommand plugins

A command group (`cartoagent plot`, `roi`, `de`, `draw`, `annotate`, `notebook`, `figures`, `profile`) loads extra subcommands from its plugin
package `cartoagent/commands/_<group>/`. The rule is one file per subcommand:

```python
# cartoagent/commands/_plot/dotplot.py
from cartoagent.cli import echo


def register(sub):                     # sub: the group's subparsers
    p = sub.add_parser("dotplot", help="...")
    p.add_argument("--out", "-o", required=True, help="...")
    p.set_defaults(func=run)


def run(args):
    ...
    echo("wrote ...")
    return {"outputs": [...]}
```

- The group module calls `plugins.register_subcommands(sub, "cartoagent.commands._<group>")` at the end of its
  own `register()`. Adding a subcommand never edits the group module or `cli.py`.
- Modules load in name order. A module whose name starts with `_` is skipped, so it can hold helpers shared
  by the plugins. A module without `register` is imported and adds nothing.
- An import error in a plugin stops the CLI: a broken subcommand fails loudly instead of disappearing.
- A subcommand with a dash lives in a file with an underscore (`markers-ref` in `markers_ref.py`).
- Plugin subcommands follow this contract like any other command: they return a dict, print with
  `cli.echo()`, raise `errors.*` for exit codes 3 to 5, run external tools through `tools.run`, and write
  provenance with `tools.write_provenance`.
- A subcommand that needs its own dry run gives its option a separate `dest` (for example `annotate gate run
  --dry-run` stores `gate_dry_run`), so it does not overwrite the global `--dry-run`.

## Threshold flags

Some commands decide with a threshold (a gate value): a minimum share, a cut on a score, a band that counts as
"concentrated". These values are often tuned by hand on one Dataset and do not carry over to another. The rules:

- **Every threshold is a flag, and its help states the value's provenance**: what it was calibrated on (for
  example "calibrated on one mouse pup model; descriptive band"), or that it is a draft or a starting value.
  A default without a stated provenance is a bug.
- **Values tuned on one Dataset do not ship as defaults.** When a command needs such a value and none is
  given, it exits 4 and names the flag (and the Parameter file key) to set. Physical constants and
  conventions may have defaults; their help says so.
- **Tuned values may come from a Parameter file** with `--params FILE|DIR` (repeatable; later files override
  earlier ones). A Parameter file is Dataset data: it lives in the Runbook, never in the package or in a
  skill. A value on the command line wins over the Parameter file, which wins over the flag's default.
  `cartoagent params show` prints the values of Parameter files; `cartoagent params init --from FILE|DIR`
  starts one from another (a carto-ops profile directory is read unchanged), marking every value INHERITED.
  Modules ported whole keep carto-ops' module and key names (`kit`, `peel`, `thin_tier`, `home_check`,
  `tree_regions`, `sections`). The vetting checks of `annotate evidence --vet` read module `vetting`
  (`xk_stable_min`, `xk_low_max`: no default, exit 4 when xk is measured; `empty_slot_frac`: no default, exit 4
  with `--vet`; `focus_hotspot_frac`, `class_share_floor`, `class_share_top`), so carto-ops' `factor_xk.*` and
  `factor_evidence.*` keys must be renamed. Other modules: `profile_distance` (`profile distance` and `profile
  meta`: the mask thresholds, `bands_um`, `rim_um`, `far_um`), `reference` (`annotate reference`: `min_r`,
  `min_margin`, `min_weight`), `markerref` and `gate` (`annotate packets`, `annotate gate`; `markerref.gene_count` and
  `gate.persist_passes` are also read by `annotate status` and `names release`), `presence` (`plot presence`:
  `enrich_min`, no default), `subfactor` (`annotate subfactorize`: `min_rows`, `missing_max`, `cos_min`,
  `seeds_min`, `spec_share_min`, no defaults), `models_qc` (`models qc`: no defaults; the carto-ops starting
  values are in the example file `docs/reference/params/models_qc.example.yaml`) and `qc` (`qc nuclear`,
  `qc artefact`; carto-ops' `qc_checks.*` keys are hexagon-based and are not read).
- **The values used are reported.** The `--json` result (`gates`) and the provenance JSON list each threshold
  with its value and where it came from (flag, Parameter file, default or unmeasured), with its class and
  source.
- **Some commands read more than one gate.** For example `roi detect --shape window` reads the Parameter-file
  keys `roi.window_min_host` (TUNED: no default), `roi.window_min_tissue` (INHERITED 0.8),
  `roi.window_step_um` (12: INHERITED for factor scoring, CONVENTION for gene scoring) and
  `roi.window_max_ratio` (INHERITED 8), and returns them under `gates`.
- **Unmeasured is not negative.** When a check could not run (an optional detector is off, a table is
  missing, too few units), its result is reported as `not measured`, never as a failed or negative check
  (not `0`, not `false`).

## Tabular data

- Read every TSV **by header name**, stripping a leading `#` from the first header token; punkst versions differ
  in column order.
- A missing label (punkst K = -1 / P = 0, pmpoint `NA`, a molecule absent from a layer) is *missing*, never a
  label. Report coverage next to every composition or cross-tabulation.
