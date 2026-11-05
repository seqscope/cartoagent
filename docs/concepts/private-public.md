# Private and public work

cartoagent is a public package, but most analyses start as unpublished work. Two git repositories keep them
apart. The private one is nested in your checkout as `private/`; it is not a submodule:

```text
cartoagent/                  public repo  (github.com/seqscope/cartoagent)
  .gitignore                 contains /private/  → the public repo never sees anything below
  runbooks/<name>/           Public Runbooks
  private/                   private repo (your own private remote), cloned here by hand
    .gitignore               cache/  runbooks/*/results/  site/
    runbooks/<name>/         Private Runbooks: every new analysis starts here
    cache/                   cartoagent's cache (untracked)
    site/                    docs built with Private Runbooks included (untracked)
```

`private/` is **not a submodule**. A submodule would write the private remote's URL into the public `.gitmodules`.
A recursive clone of the public repository therefore never brings `private/` along: you clone it separately, and
only if you have access.

## What each repository tracks

Both repositories use the same Runbook layout:

| Part | Tracked? | Content |
|---|---|---|
| `README.md` | yes | the answer in brief, the prompt, how it was handled, results, how to reproduce, open questions; becomes the docs page |
| `runbook.yaml` | yes | name, title, summary, status, Datasets by Alias, skills used |
| `run.sh` | yes | rebuilds `results/` from the Catalogs |
| `prompts/` | yes | the key briefs, verbatim |
| `transcripts/` | yes (public only with your consent) | exported Claude Code sessions |
| `summary/` | yes | the Summary: `report.html` and the few images/tables the README shows |
| `results/` | **never** | everything `run.sh` produces |

File sizes: anything over 10 MB draws a warning from `cartoagent runbook check`, and anything over 100 MB
(GitHub's per-file limit) is an error. Earlier rounds live in the private repository's git history, so there are
no `deprecated/` folders.

## Promotion

```bash
cartoagent runbook check kidney-first-look --public          # preview the public checks
cartoagent runbook promote kidney-first-look --transcripts   # or --no-transcripts
```

Promotion:

1. runs the public checks, and stops on any error:
   - every Dataset is named by a CartoStore id or a public URL
   - no machine-specific absolute paths (`/Users/…`, `/home/…`) outside the transcripts
   - no references to `private/`
   - no file over 100 MB
2. copies the record and `summary/` (never `results/`) into `runbooks/<name>/`. Transcripts are copied only with
   `--transcripts`. Without either flag it asks interactively; under `--json` it exits 3 so the agent asks you.
3. writes a `promoted:` block (date, private commit, transcripts yes/no) into the copied `runbook.yaml`.
4. **never commits.** Review with `git status` and `git diff`, then commit yourself.

Add `--remove-private` to also `git rm` the private copy (uncommitted in the private repository) and move its
`results/` to the public folder, where it is again untracked.

Transcripts can contain unpublished results and machine paths. In transcripts, path findings are warnings, not
errors, so that you review them rather than have them silently rejected.

## Agents and the private/public boundary

- An agent never creates a Public Runbook unless you say the analysis is public (`runbook new --public`).
- If it is unsure where something belongs, it asks you.
- An agent never commits or pushes either repository unless you ask.
