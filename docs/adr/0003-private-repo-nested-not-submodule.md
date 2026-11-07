# Private work lives in a separate repo cloned into `private/`, not a submodule

**Superseded** by `0009-workspace-keeps-its-own-work.md`: private work now lives in Workspaces, in a personal and a group tier. Kept for the record.

New analyses start as private Runbooks under `private/runbooks/`, and `private/` is an independent git repository
with its own private remote, cloned by hand into the public checkout and listed in the public `.gitignore`. It is
deliberately not a git submodule: a submodule would write the private remote's URL into the public `.gitmodules`
and make `--recurse-submodules` try to fetch it. A Runbook moves from private to public only through an explicit
promotion the user confirms; the public repo never references the private one.

## Consequences

- Setting up a machine is two clones: the public repo with `--recurse-submodules` (for `extern/`), then the private
  repo into `private/` for those who have access.
- Both repos track only a Runbook's record (README, spec, script, prompts, transcripts) and its Summary; full
  results and `cache/` are tracked by neither and are rebuilt by the Runbook's script. Per-file sizes above 10 MB
  draw a warning and above 100 MB (GitHub's limit) are refused.
- A Runbook also tracks `names/`: its Names tables, their labels stores, the annotations JSON the agent wrote and
  the candidate lists used. Responses of the Anthropic API (`.llm/`) stay untracked in `results/`; their sha256
  goes into the provenance.
- A Runbook also tracks its Parameter files (`params/`), the tuned gate values its commands read
  (`0006-parameter-files.md`).
- Promotion carries transcripts by default, but only after the user agrees for that Runbook.
- Everything about a Private Runbook stays under `private/`, documentation included: its tutorial page is generated
  from `private/runbooks/<name>/README.md`, a docs build that includes private Runbooks writes only to `private/site/`,
  and the public `docs/` and `site/` never contain a private page or a link to one.
