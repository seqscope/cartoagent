# Gradients around structures, along bands and along an Axis

`<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell
variables); a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a
Runbook of the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## Gene trends with the distance to a structure (`profile distance`)

```bash
cartoagent profile distance <ds> --structure-genes <G,G> --units bins:20 -g <GENES> --bands 0,<D1>,<D2>,.. [--null shuffle:200] -o <out>
cartoagent profile distance <ds> --structure-factors <layer>:<K,K> --host-factors <layer>:<K,K> --units bins:20 -g <GENES> -o <out>
cartoagent profile meta <out>.*.distance.stats.tsv --sample-sheet <donors>.tsv --rim <N> --far <N> -o <out>.meta
```

- It finds the Structures (connected tissue marked by the genes or Factors), measures each host unit's distance to
  the nearest one and tests each gene for a log-linear trend: beta < 0 = lower farther away.
- The mask and unit thresholds, the distance bands (`--bands`) and `profile meta`'s rim and far (`--rim`, `--far`)
  were tuned on one study and have no default: the first run exits 4 naming each. Ask the user, or put reviewed
  values in the Runbook's Parameter file (module `profile_distance`: `bands_um`, `rim_um`, `far_um`, ...).
- The exposure floors (`paired_min_exposure`, `strata_min_exposure`, `shape_min_exposure`) and `near_um` are DRAFT
  values from one study. They scale with sequencing depth and structure size: review them in the Parameter file for
  each new platform or depth.
- Look at `<out>.distance.map.png` before reading the tables.
- Read `frac` (composition) together with `dens` (density) and `minor` (without the dominant genes): a gene can
  change its share only because another gene changes.
- A null sd well above 1 means spatial autocorrelation. Use the calibrated meta estimate (`<estimate>_cal`); subset
  estimates such as `minor`, `near` and `clean` borrow the `frac` null sd, `clean_dens` the `dens` one.
- `profile meta` combines one unit kind at a time (bins or cells); a mix exits 4. Several Samples: run with
  `--sample all` (or one run per Dataset), then `profile meta` with a Sample sheet naming the donors.

## Layered bands (`profile band`)

`cartoagent profile band <ds> --center X,Y --theta T0,T1 --band-mask <layer>:<K,K> -o <out>` gives each point its
relative depth (0 outer, 1 inner) and arc position along a curved band (cornea, skin, cortex). Draw the depth table
with `cartoagent plot profile`.

## Picking an Axis (`profile axis-options`, `profile axis-pick`)

```bash
cartoagent profile axis-options <ds> --model <model> --factors <K,K> --links 200,400,600 --min-points <N> -o <out>
cartoagent profile axis-pick <out> --link <L> --chains <I>[,<J>] -o <out>.axis.geojson
cartoagent profile axis <ds> --axis-file <out>.axis.geojson ...
```

`axis-options` exits 3 with numbered candidate chains: show `<out>.options.png` and let the user pick. Its
`--min-points` and `--links` have no default (or `axis_options.*` in the Parameter file): ask the user for `<N>`, or
use the Runbook's Parameter file.
