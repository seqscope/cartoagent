# cartoagent private runbooks

This repository holds Private Runbooks for cartoagent. It is cloned into `<cartoagent>/private/`, which the public
cartoagent repository ignores (`/private/` in its `.gitignore`); it is not a submodule.

- `runbooks/<name>/`: one analysis each. Tracked: `README.md`, `runbook.yaml`, `run.sh`, `prompts/`,
  `transcripts/`, `summary/`. Untracked: `results/` (rebuilt by `run.sh`).
- `cache/`: cartoagent's extract and download cache (untracked).
- `site/`: docs built with private runbooks included (`CARTOAGENT_DOCS_PRIVATE=1 mkdocs build`; untracked).

Move a runbook to the public repository with `cartoagent runbook promote <name>`; it never commits.
