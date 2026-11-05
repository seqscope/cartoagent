# The private repository

Private Runbooks live in a separate git repository cloned into `private/` inside your checkout. It is not a
submodule: the public repository ignores `private/` and never records it. The design is in
[Private and public work](../concepts/private-public.md).

## First time: create it

```bash
cartoagent private init                     # git init private/ with its .gitignore and README (no commit)
git -C private remote add origin git@github.com:<you>/cartoagent-private.git   # a PRIVATE repository
git -C private add -A && git -C private commit -m "Start private runbooks"
git -C private push -u origin HEAD
```

## Another machine: clone it

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git && cd cartoagent
cartoagent private init --remote git@github.com:<you>/cartoagent-private.git
# or: CARTOAGENT_PRIVATE_REMOTE=git@github.com:<you>/cartoagent-private.git scripts/setup.sh
```

## Daily use

```bash
cartoagent private status
cartoagent runbook new my-analysis --dataset kidney=xenium-human-kidney-igan-bull2024-20260516
# ... work in Claude Code; results/ stays untracked ...
cartoagent runbook check my-analysis
git -C private add runbooks/my-analysis && git -C private commit -m "my-analysis: round 1"
```

Commit each round's record and Summary; earlier rounds stay in history, so no `deprecated/` folder is needed.

## What must never happen

- `private/` as a submodule of the public repository (it would expose the private remote's URL).
- Private Runbook pages or files in the public `site/`: `make docs-private` writes only to `private/site/`, and
  the docs hook forces any private build there.
- Data or large results in either repository: `results/` and `cache/` are ignored; files over 100 MB fail
  `runbook check`.
