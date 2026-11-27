# Personal, group and public Runbooks

cartoagent is a public package, but most analyses start as unpublished work. A Runbook lives in one of three tiers,
and its **folder alone says which**:

```text
cartoagent/                          the checkout: public repository (github.com/seqscope/cartoagent)
  runbooks/<name>/                   PUBLIC Runbooks: by Promotion (or runbook new --public)

my-workspace/                        a Workspace: where you start your agent (cartoagent workspace init)
  personal/<name>/                   PERSONAL Runbooks: this machine only, never pushed by cartoagent
  groups/<repository>/               a clone of a group repository (a private GitHub repository)
    runbooks/<name>/                 GROUP Runbooks: shared when you commit and then push with git
  cache/                             downloads and Extracts (untracked)
  .gitignore                         cache  groups/  site/  personal/*/results/ ...
  AGENTS.md  CLAUDE.md               the agent's instructions, written by workspace init
  .claude/  .agents/  .github/       skill links (and, in .claude/, the settings) written by workspace init (untracked)
```

The checkout holds the tools, the skills and the public Runbooks only, so it can be replaced or uninstalled without
touching any private work.

- **Personal:** for work that is yours alone. cartoagent never tracks it; keep `personal/` in git yourself if you
  like (the Workspace's `.gitignore` already leaves out results, caches and the group clones).
- **Group:** for a group or project. Each group repository is a private GitHub repository cloned under `groups/`
  ([Group repositories](../guides/group-repositories.md)); cartoagent commits there only when you ask and never
  pulls or pushes: you run `git pull` and `git push` yourself.
- **Public:** in the cartoagent repository itself, by Promotion.

## Choosing the tier

You say it in words; you never give a folder.

| You say | Command | Folder |
|---|---|---|
| "start a personal Runbook X" | `runbook new X --personal` | `personal/X/` |
| "start a group Runbook X in cartoagent-seqscope" | `runbook new X --group cartoagent-seqscope` | `groups/cartoagent-seqscope/runbooks/X/` |
| "start a Runbook X" (tier not said) | `runbook new X` | the Workspace has no group repository: `personal/X/`, with a note on how to share it later; it has one: the agent asks you (exit 3 lists `--personal` and each `--group`) |
| "this analysis is public" | `runbook new X --public` | `<checkout>/runbooks/X/` |

Moving between tiers:

- personal → group: `runbook share X --group <repository>` (moves the folder, results included; nothing committed).
- personal or group → public: `runbook promote X` (below).

`runbook new` refuses a name that exists in any tier, and `runbook list` shows each Runbook's tier and folder. A
name can still appear twice: after a Promotion the private copy stays (unless `--remove-private`), and a `git pull`
can bring a colleague's Runbook with a name you also use. Commands then act on the private copy over the public
one, and when two private copies share the name they stop (exit 3) and ask which (`--location personal` or
`--location group:<repo>`).

## What is tracked

Group and public repositories track the same parts of a Runbook:

| Part | Tracked? | Content |
|---|---|---|
| `index.html`, `prompt.html` | yes | the Front page and the Prompt page, written by cartoagent; the docs site shows them |
| `runbook.yaml` | yes | name, title, summary (the answer in brief), the prompt in brief, status, Datasets by Alias, skills used |
| `prompts/`, `names/`, `params/` | yes | the prompts verbatim, Names tables, Parameter files |
| `transcripts/` | yes (public only with your consent) | exported sessions: a Claude Code session filtered by cartoagent, a log of another agent with one JSON object per line written the same way, or the conversation another agent exported, kept as it is |
| `common/<group>/` | yes: `notebooks/` (with the run files), `scripts/` and `results/` | the notebooks that are the analysis and what they make for others. When a group's `results/` holds a file over 10 MB or more than 50 MB in total, that folder is left out, and each command says so in one line |
| `figures.yaml`, `items/` | yes | the figures manifest with its list of display items, and one folder per item: its notebook, the kept image in `results/`, `item.json` and `rebuild.sh` ([Reproducible display items](../guides/reproducible-display-items.md)) |
| `summary/` | yes | the Report (`results/report.html`), its notebook, its words (`claims.yaml`), the record of re-checks (`claims.checked.json`). In a Runbook that still has a `report.yaml`: that file and `report.html` |
| `cache/`, `backups/` at any depth (the `cache` link of a unit too) | **never** | working files, logs, the newest rebuild of each item, copies made before a repair |
| `review/`, `previews/` of a unit | **never** | the review page with its image copies and the small copies of notebook pictures; copied with the Runbook to another computer, not committed or promoted |

Two keys of `runbook.yaml` change what is kept: `untracked:` (patterns of files to leave out, for example
`items/*/results/`) and `tracked:` (a large common group to keep in). Details:
[Notebooks reference](../reference/notebooks.md#what-is-under-version-control).

A Runbook of the earlier layout has `run.sh` (tracked; it rebuilds everything) and one top-level `results/`
folder (never tracked) in place of `common/`; its `items/*/rebuilt/` folders are not tracked.

File sizes: anything over 10 MB draws a warning from `cartoagent runbook check`, and anything over 100 MB
(GitHub's per-file limit) is an error. Earlier rounds live in the group repository's git history, so there are no
`deprecated/` folders.

## Promotion

```bash
cartoagent runbook check kidney-first-look --public          # preview the public checks
cartoagent runbook promote kidney-first-look --transcripts   # or --no-transcripts
```

Promotion:

1. runs the public checks, and stops on any error:
   - every Dataset is named by a CartoStore id or a public URL; an Alias with `local:` (a Run directory or Catalog
     on your machine) also needs `public:`, and the result lists the outputs made from the FICTURE2 output read
     directly (`--source fic`, or `auto` on a Run directory)
   - no machine-specific absolute paths (`/Users/…`, `/home/…`) outside the transcripts
   - no references to personal or group Runbook folders (`personal/…`, `groups/…/runbooks`)
   - no file over 100 MB
2. copies the tracked parts listed above (never a `cache/` or `backups/` folder, a left-out `results/` folder of
   a large common group, or the top-level `results/` of the earlier layout) into the checkout's
   `runbooks/<name>/`, and lists each display item with its state (a warning for each one not verified). Transcripts are
   copied only with `--transcripts`. Without either flag it asks interactively; under `--json` it exits 3 so the
   agent asks you.
3. writes a `promoted:` block (date, tier it came from, group commit, transcripts yes/no) into the copied
   `runbook.yaml`.
4. **never commits.** Review with `git status` and `git diff` in the checkout, then commit yourself (or open a pull
   request).

Add `--remove-private` to also remove the private copy (`git rm`, uncommitted, in a group repository). The
top-level `results/` of a Runbook of the earlier layout is then moved to the public folder, where it is again
untracked.

Transcripts can contain unpublished results and machine paths. In transcripts, path findings are warnings, not
errors, so that you review them rather than have them silently rejected.

## Agents and the tiers

- An agent creates a group Runbook only when you name a group (or choose one when asked), and a Public Runbook only
  when you say the analysis is public.
- It commits a group Runbook only when you ask, never clones, pulls or pushes (it gives you the git commands), and
  never commits the public checkout.
- If it is unsure where something belongs, it asks you.
