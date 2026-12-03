# Catalog survey: with cartoagent installed

cartoagent has no command of its own for the survey. Run the lite script from the checkout, as `lite.md` describes,
with the checkout's Python:

```bash
<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/catalog_survey.py --help
```

What is different inside a Runbook:

- **No Record is written.** The script writes plain files and its own settings file. Tell the user that these
  results carry no Record, and keep the settings file beside them.
- **Where the files go.** Give `--out-dir` and `--work` inside the `cache/` of a common group of the Runbook
  (`<runbook>/common/<NN>-<what>/cache/...`), not in the checkout.
- **Related commands.** `cartoagent datasets search` finds Datasets by tissue, platform, organism or disease, and
  `cartoagent genes count` gives each gene's count per Dataset; both write Records. Use them for a single question;
  use the survey for the whole catalog.
