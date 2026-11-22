# Public Runbooks

Each folder is one worked analysis of public Datasets. Open its `index.html` in a web browser to start.

A Runbook arrives here in one of two ways:

- **By Promotion** of a personal or group Runbook from a Workspace (`cartoagent runbook promote <name>`), after
  the public checks and with the user's consent for each part carried over, transcripts included. This is the
  usual way: every analysis starts private.
- **Created here directly** with `cartoagent runbook new <name> --public`, only when the user said from the start
  that the analysis is public.

Either way, nothing here is committed or pushed without the user's request. See `docs/concepts/private-public.md`
and `docs/guides/writing-runbooks.md`.

## What a Runbook holds

- `index.html`, the Front page: the answer, what was asked, the findings, how the analysis was done, and how to
  run it again.
- `prompt.html`, the Prompt page: the prompt, word for word.
- `summary/results/report.html`, the Report: every finding with its numbers and figures.
- `runbook.yaml`: the title, the answer in brief, the Datasets and the prompt in a few bullets.
- `prompts/`: the prompt as the user gave it. A prompt written down afterwards carries a label that says so.
- `common/` and `items/`: the notebooks that are the analysis, with their results. The Report notebook,
  `summary/notebooks/summary.ipynb`, is the place to start in JupyterLab. Open a notebook with
  `cartoagent notebook open <path>`, typed in the Runbook folder.
- `transcripts/`, when the author agreed.

cartoagent writes the three pages; nobody edits them by hand. A Runbook has no `README.md`.
`docs/guides/writing-runbooks.md` explains each part, and `docs/guides/working-with-an-agent.md` how to work
with an agent on a Runbook. The example to copy is `compare-models-kidney`.

## The Runbooks

Each folder here is one Public Runbook. The docs site lists them all under *Runbooks*, by title and summary, and
shows each one's pages.
