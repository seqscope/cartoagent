# Group repositories

A group repository is a **private GitHub repository** that one group or project uses to share its Runbooks, for
example `seqscope/cartoagent-seqscope`. Each member clones it into their Workspace; cartoagent puts the clone at
`<workspace>/groups/<repository>/`, and its Runbooks live in `runbooks/<name>/` inside it. The three tiers are
described in [Personal, group and public Runbooks](../concepts/private-public.md).

## Set one up (once per group)

1. Create an **empty, private** repository on GitHub and give the group members access.
2. In your Workspace, attach it:

```bash
cartoagent repo add git@github.com:<org>/<repository>.git      # or the https URL
```

This clones it into `groups/<repository>/` and adds cartoagent's ignore lines to its `.gitignore` (`results/`,
caches and built docs are never tracked). The `.gitignore` change is committed with the first `runbook commit`.

Each member runs the same `repo add` in their own Workspace.

## Daily use

```bash
cartoagent runbook new kidney-igan --group <repository>   # a new group Runbook
cartoagent runbook share my-draft --group <repository>    # move a personal Runbook into the group (not committed)
cartoagent runbook commit kidney-igan -m "kidney-igan: round 1" --push
cartoagent repo pull                                      # bring in the other members' work (fast-forward only)
cartoagent repo list                                      # each repository: Runbooks, uncommitted, not pushed
```

In Claude Code you ask in words: *"start a group Runbook called kidney-igan in cartoagent-seqscope"*, *"share
my-draft with the group"*, *"commit and push kidney-igan"*. Claude commits or pushes **only when you ask**, and only
group Runbooks; `runbook commit` runs `runbook check` first and refuses a Runbook with errors (a file over 100 MB,
for example).

`runbook commit` commits only that Runbook's folder (and the repository's `.gitignore` when it changed), so other
work in progress in the clone is left alone. It first adds cartoagent's ignore lines to the clone's `.gitignore`
when they are missing (a clone made with plain `git clone`), and refuses a commit that would contain `results/` or
`cache/`. A folder under `groups/` that is not a git clone is not a group repository. Without an upstream branch yet (a new, empty repository), `--push` sets
it.

## What must never happen

- A group repository that is public on GitHub: the Runbooks in it are unpublished work.
- Group Runbook pages in the public `site/`: `make docs-private WORKSPACE=<folder>` writes only to the Workspace's
  `site/`, and the docs hook forces any private build there.
- Data or large results in the repository: `results/` and caches are ignored, and files over 100 MB fail
  `runbook check`.
