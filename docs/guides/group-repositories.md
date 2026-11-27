# Group repositories

A group repository is a **private GitHub repository** that one group or project uses to share its Runbooks, for
example `seqscope/cartoagent-seqscope`. Each member clones it into their Workspace at
`<workspace>/groups/<repository>/`; its Runbooks live in `runbooks/<name>/` inside it. The three tiers are described
in [Personal, group and public Runbooks](../concepts/private-public.md).

**cartoagent never contacts GitHub.** It does not clone, fetch, pull or push: you run those git commands yourself,
and cartoagent (or the agent, when you ask) tells you the exact commands. `cartoagent runbook commit` only makes a
local commit.

## Set one up (once per group)

1. Create an **empty, private** repository on GitHub and give the group members access.
2. Each member clones it into their Workspace's `groups/` folder:

```bash
cd ~/carto-work
git clone https://github.com/<org>/<repository>.git groups/<repository>
```

Any git clone directly under `groups/` is a group repository; nothing else needs registering. GitHub asks you to
sign in the first time (a personal access token or the GitHub CLI's `gh auth login`; cartoagent never sees it).

## Daily use

```bash
cartoagent runbook new kidney-igan --group <repository>   # a new group Runbook
cartoagent runbook share my-draft --group <repository>    # move a personal Runbook into the group (not committed)
cartoagent runbook commit kidney-igan -m "kidney-igan: round 1"   # a local commit of that Runbook only
cartoagent repo list                                      # each repository: Runbooks, uncommitted, not pushed,
                                                          # and the git commands below
```

You share and update with git yourself:

```bash
git -C groups/<repository> push                 # share your commits (the first time: push -u origin HEAD)
git -C groups/<repository> pull --ff-only       # bring in the other members' work
```

With the agent you ask in words: *"start a group Runbook called kidney-igan in cartoagent-seqscope"*, *"share
my-draft with the group"*, *"commit kidney-igan"*. The agent commits **only when you ask**, and only group Runbooks; it
never pushes or pulls, and gives you the commands when you ask how. `runbook commit` runs `runbook check` first and
refuses a Runbook with errors (a file over 100 MB, for example).

`runbook commit` commits only that Runbook's folder (and the repository's `.gitignore` when it changed), so other
work in progress in the clone is left alone. It first adds cartoagent's ignore lines (working files in `cache/` and the `cache` link of each unit, the review page and `previews/`,
copies made before a repair in `backups/`, built docs, and the top-level `results/` of a Runbook of the earlier
layout) to the clone's `.gitignore` when they are missing, and refuses a commit that would contain them. In a
Runbook made of notebooks the notebooks and their results are committed; the `results/` of a large common group
is left out, and the command says so in one line
([what is under version control](../reference/notebooks.md#what-is-under-version-control)). A folder under `groups/` that is not a git clone is not a group repository.

## What must never happen

- A group repository that is public on GitHub: the Runbooks in it are unpublished work.
- Group Runbook pages in the public `site/`: `make docs-private WORKSPACE=<folder>` writes only to the Workspace's
  `site/`, and the docs hook forces any private build there.
- Data or large results in the repository: caches are ignored, the results of a large common group are left
  out, and files over 100 MB fail `runbook check`.
