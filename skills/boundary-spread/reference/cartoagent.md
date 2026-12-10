# Boundary spread: with cartoagent installed

cartoagent has no command of its own for this measure. Run the lite script from the checkout, as `lite.md`
describes, with the checkout's Python:

```bash
<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/boundary_spread.py --help
```

What is different inside a Runbook:

- **No Record is written.** The script writes plain files and its own settings file. Tell the user that these
  results carry no Record, and keep the settings file beside the figures.
- **Where the files go.** Give `--out-dir` and `--work` inside the `cache/` of a common group of the Runbook
  (`<runbook>/common/<NN>-<what>/cache/...`), not in the checkout.
- **punkst.** Give the punkst that cartoagent uses with `--punkst` (`CARTOAGENT_PUNKST`, else the checkout's
  `extern/punkst/bin`) when the script does not find it.
- **The outlines.** `cartoagent roi detect` or `roi make` (skill `define-regions`) writes the outline file of a
  region in the Dataset's own coordinates; `roi show` shows where it lands. Give the regions the same names in
  every Dataset.
- **Related commands.** `cartoagent profile distance` (skill `gradient-profiles`) gives the genes by the distance
  to structures in one region, with a Record and a trend test; it does not compare platforms.
