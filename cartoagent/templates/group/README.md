# cartoagent group Runbooks

This repository holds the group Runbooks of one group or project, shared through this private GitHub repository.
Each member clones it into a cartoagent Workspace with `cartoagent repo add <this repository's URL>`, which puts
it at `<workspace>/groups/<repository>/`.

- `runbooks/<name>/`: one analysis each. Tracked: `README.md`, `runbook.yaml`, `run.sh`, `prompts/`, `names/`,
  `params/`, `transcripts/`, `summary/`. Untracked: `results/` (rebuilt by `run.sh`).

Start one with `cartoagent runbook new <name> --group <repository>`, move a personal one here with
`cartoagent runbook share <name> --group <repository>`, and commit (and push) it with
`cartoagent runbook commit <name> [--push]`. `cartoagent runbook promote <name>` copies one into the public
cartoagent repository; it never commits.
