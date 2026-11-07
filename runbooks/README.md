# Public Runbooks

Each folder is one worked analysis of public Datasets: `README.md` (the tutorial, also a docs page),
`runbook.yaml`, `run.sh`, `prompts/`, `transcripts/` (when the author agreed), `summary/`. `results/` is rebuilt
by `run.sh` and never tracked.

A Runbook arrives here in one of two ways:

- **By Promotion** of a personal or group Runbook from a Workspace (`cartoagent runbook promote <name>`), after
  the public checks and with the user's consent for each part carried over, transcripts included. This is the
  usual way: every analysis starts private.
- **Created here directly** with `cartoagent runbook new <name> --public`, only when the user said from the start
  that the analysis is public.

Either way, nothing here is committed or pushed without the user's request. See `docs/concepts/private-public.md`
and `docs/guides/writing-runbooks.md`.

## What a Runbook README contains

1. The title and one paragraph: what was asked, and the answer in brief.
2. **Prompt**: the user's prompt(s), verbatim.
3. **How the prompt was handled**: the main part. How the question was read, which Datasets and models were
   used, what was measured and why, and what was checked.
4. **Results**: the findings, each marked confirmed, hypothesis or draft, with the figures and tables from
   `summary/`, and a direct answer to each question of the prompt.
5. **Reproduce**: a table from each part of the prompt to the skill and commands used, then the commands in
   order. `run.sh` runs them all.
6. **Open questions**.

`cartoagent runbook check <name>` checks these sections. `docs/guides/writing-runbooks.md` explains each one.

## The Runbooks

Each folder here is one Public Runbook. The docs site lists them all under *Runbooks*, one page each, generated
from its `README.md`.
