# Cross-platform benchmark: with cartoagent installed

cartoagent has no command of its own for the panel grid. Run the lite script from the checkout, as `lite.md`
describes, with the checkout's Python:

```bash
<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/platform_panels.py --help
```

The spread of marker genes beyond a region (skill section 8) is also a lite script with no cartoagent command:
`<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/boundary_spread.py --help`, as section 5 of
`lite.md` describes. It writes no Record.

What is different inside a Runbook:

- **No Record is written.** The script writes plain files and its own settings file. Tell the user that these
  results carry no Record, and keep the settings file and `SELECTION.md` beside the figure.
- **Where the files go.** Give `--out-dir` and `--work` inside the `cache/` of a common group of the Runbook
  (`<runbook>/common/<NN>-<what>/cache/...`), not in the checkout.
- **punkst.** The script uses the punkst that cartoagent uses (`CARTOAGENT_PUNKST`, else the checkout's
  `extern/punkst/bin`, else `PATH`); give it with `--punkst` when the script does not find it.
- **Related commands.** `cartoagent genes count` gives each gene's count per Dataset with a Record, and
  `cartoagent draw genes` draws one Dataset's genes for an ROI or a box. A figure the user wants to keep as a
  display item is made with cartoagent's own drawing commands (skill `display-items`).
