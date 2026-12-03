# cartoagent works with any coding agent: one instructions file, one skill source

cartoagent was written for Claude Code: its instructions were `CLAUDE.md`, its skills were found only through
`.claude/skills`, and several rules named Claude Code's tools. The user asked (2026-11-21) that it work with other
coding agents too, naming Codex, Antigravity and Copilot Chat.

An **Agent** (glossary) is the coding agent the user talks to. It needs three things: a shell, a way to edit
files, and to read `AGENTS.md`.

- **`AGENTS.md` is the one instructions file.** Codex, Antigravity, Copilot (in VS Code and the CLI) and Cursor
  read it by default; no other name is read by more than two of them.
- **`CLAUDE.md` is the one line `@AGENTS.md`**, a real file. Claude Code reads `AGENTS.md` by itself only when
  there is no `CLAUDE.md`, and only in recent versions; the import works in every version. A tool that reads both
  files gets one extra line, not the text twice.
- **`AGENTS.md` stays under 24,000 bytes**, the smallest per-file limit among these tools (Antigravity's; Codex's
  is 32 KiB). A test holds it.
- **Rules are stated by purpose, with a fallback,** where they used to name a tool feature: look at a figure, and
  when the agent cannot view images it says so and asks the user to open the file; edit with the agent's own
  file-editing tool or a saved script; export the conversation with the tool's own command when it is not Claude
  Code, and skip the Transcript when the tool has none.
- **`skills/<name>/SKILL.md` stays the one source of a Skill.** Each skill is linked, one relative link per
  skill, into three folders: `.claude/skills` (Claude Code), `.agents/skills` (Codex, Antigravity, Cursor, Gemini
  CLI, Copilot CLI) and `.github/skills` (Copilot in VS Code). The links are tracked. All three folders are
  always filled; there is no option to choose tools.
- **A Workspace gets the same three folders** from `cartoagent workspace init`, and `--copy-skills` writes real
  copies into `.agents/skills` and `.github/skills` for a tool that does not follow links.
- **A tool that loads no skills still works:** `AGENTS.md` says that a Skill is a file and that the agent reads
  it when one is named; `cartoagent agents skills` prints the list from the files each time, so there is no index
  to keep in step.
- **Skill front matter holds only `name` and `description`**, inside the limits of the shared Agent Skills
  format (name = folder name, description at most 1024 characters, `SKILL.md` under 500 lines). A test holds it.
- **Skill descriptions are short** (at most 450 characters each, under 16,000 together since 2026-12-03; 8,000
  before): a tool shows its model the list of Skills within a budget and cuts what is beyond it, the ends of
  descriptions first, so the key use comes first. Codex: 2% of the context window (about 16,000 characters on a
  200,000-token window), 8,000 characters only when it does not know the window, and `skills.max_context_tokens`
  sets another value. Claude Code: 1% of the context window by default (`skillListingBudgetFraction`); every skill
  name stays listed and the descriptions of the least used skills are dropped first. The longer text is the first
  paragraph of each Skill's body.
- **No page for people is named `agents.md`**: on a file system that ignores letter case a tool reads it as a
  nested `AGENTS.md`. The page is `docs/coding-agents.md`; a test holds the rule.
- **The kernel's connection file is kept in the cache** (`<Workspace>/cache/kernels`), so that `notebook run`
  writes nothing outside the folder a sandboxed agent may write to. The kernel still uses local TCP ports.
- **The agent's name is recorded, not assumed:** names and verdicts carry the name the agent passes, or
  `CARTOAGENT_AGENT`.
- **Claude Code's behaviour does not change.** Everything is added beside it; the Workspace is still marked by
  `.claude/settings.local.json`, which cartoagent reads itself.
- **API mode is a separate matter** ([0004](0004-annotation-agent-first-api-optional.md)): it still means the
  Claude API, whichever coding agent is in use.

## Open

- **Only Claude Code has been run.** That Codex, Antigravity, Copilot and Cursor read `AGENTS.md` from a
  Workspace, follow the skill links and list every skill is taken from their documentation (read 2026-11-21).
- **Links.** Following linked skill folders is documented for Claude Code and Codex only. `--copy-skills` covers a
  Workspace; the checkout keeps tracked links.
- **Listing twice.** A tool that reads two of the three folders may list each skill twice; not documented either
  way.
- **Length of the skill list.** Codex cuts its list of skills at a share of the context window (8,000 characters
  when it does not know the window); the descriptions total about 18,400. Shortening them would change how Claude
  Code picks skills; the user has not decided.
- **Viewing images** is not in the documentation of Codex, Antigravity or Copilot. The fallback rule is written;
  whether an agent keeps to it is unknown.
- **Network.** Codex and Antigravity run commands in a sandbox without network until the user allows it; the
  error an agent sees there is not known.
- **Transcript.** No conversation export is documented for Codex, Antigravity or Cursor.
- **Windows.** Tracked links need symlink support in git; not looked at.

## Considered Options

The reasons are the writer's summary, not the user's words.

- One instructions file per tool (`GEMINI.md`, `.github/copilot-instructions.md`, `.cursor/rules`,
  `.agents/rules`): rejected; each would be a copy that can drift. Gemini CLI needs one user setting to read
  `AGENTS.md`, which the docs give.
- `CLAUDE.md` as a link to `AGENTS.md`: rejected; it breaks on Windows checkouts and gives a tool that reads both
  names two identical files.
- No `CLAUDE.md` at all: rejected; older versions of Claude Code would read no instructions.
- One link for the whole `skills/` folder: rejected; Antigravity looks one level deep, and per-skill links are
  what Claude Code and Codex document.
- Copies of the skills in the checkout: rejected; a copy can differ from its source, and the tracked links cost
  nothing. Copies are offered only in a Workspace, on request.
- Shipping allow lists for shell commands (`.claude/settings.json`, `.codex/rules`, `.cursor/cli.json`):
  rejected; one would change Claude Code's behaviour, Codex's is experimental, and Antigravity and Copilot have no
  project file. The docs give the setting to add by hand.
- A stored index of skills, or Antigravity's `.agents/skills.json`: rejected; a stored list drifts, and the links
  already cover it.
- Reading other tools' session files for the Transcript: rejected; none of their formats is documented. The
  tool's own export is kept as it is.
- Moving the Workspace marker out of `.claude/`: not done, to leave Claude Code and existing Workspaces as they
  are. A user who deletes `.claude/` unmakes the Workspace.

## Consequences

- A rule is changed in `AGENTS.md` only.
- After adding, renaming or removing a skill, `scripts/link-skills.sh` updates three folders, and the links are
  committed with the skill.
- [0009](0009-workspace-keeps-its-own-work.md) stands, with "the agent" where it says Claude Code.
- A Runbook made under a tool with no conversation export has no Transcript unless the user saves the
  conversation by hand.
