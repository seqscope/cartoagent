# Private work lives in Workspaces, in a personal and a group tier

Runbooks come in three tiers, told apart by their folder alone:

- **public:** `<checkout>/runbooks/<name>/`, the public repository, reached by Promotion;
- **group:** `<workspace>/groups/<repo>/runbooks/<name>/`, a clone of a group's private GitHub repository, which
  cartoagent commits to only when the user asks (`runbook commit`, local) and never pushes to or pulls from;
- **personal:** `<workspace>/personal/<name>/`, this machine only; tracking it is the user's business.

A Workspace (a folder outside the checkout where Claude Code is started) holds all private work and its cache. The
checkout holds the tools, the skills and the public Runbooks only, so it can be swapped (`scripts/setup.sh` in the
new one, `cartoagent workspace init` again) or removed (`cartoagent uninstall`) without touching private work. The
Workspace is found from `CARTOAGENT_WORKSPACE` (set by its Claude Code settings) or, in a plain terminal, by walking
up from the current directory.

The tier of a new Runbook is the user's to state. `runbook new` takes `--personal`, `--group [REPO]` or `--public`;
without one it makes a personal Runbook when the Workspace has no group repository (and says how to share it
later), and otherwise exits 3 so that the agent asks.

This supersedes the nested private repository at `<checkout>/private/` (`0003-private-repo-nested-not-submodule.md`).

## Considered options

- One private repository nested in the checkout (0003): it tied private work to an installation (a test checkout
  captured real work, deleting a checkout risked it) and gave no place for work that is neither shared nor public.
- One private root per Workspace, a Workspace per tier: switching tiers would mean switching folders, and moving a
  Runbook from personal to group would mean moving it between Workspaces.
- A tier recorded in `runbook.yaml`: it could disagree with where the folder actually is; the path cannot.
- A default group per Workspace: a Runbook could reach a group without the user naming it; asking costs one question.

## Consequences

- `private init|status` and `CARTOAGENT_PRIVATE` / `CARTOAGENT_PRIVATE_REMOTE` are gone. cartoagent never contacts
  GitHub: the user clones a group repository into `groups/` and pulls and pushes it with git; `repo list` shows the
  local state and prints those commands (`https://` URLs). (`repo`, not `group`, because `groups` already names
  label groups.)
- Skills name a Runbook's folder `<runbook>`: whatever `cartoagent runbook new` or `runbook list` printed.
- `runbook new` refuses a name used in any tier; when two private copies share a name anyway (after a `git pull`),
  commands ask which (`--location personal|group:<repo>`). `--location private` still means "the non-public copy".
- A Workspace's `.gitignore` leaves out `groups/`, caches and results, so `personal/` can be tracked by the user.
- Private docs builds take the Workspace (`make docs-private WORKSPACE=...`) and write only to its `site/`.
- Runbooks of the earlier layouts are not moved automatically: `workspace init` and `uninstall` point them out.
