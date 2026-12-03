# Using your coding agent

cartoagent is a command (`cartoagent ...`), a file of instructions and a set of skills. Any coding agent that can
do three things can work with it:

1. **run shell commands** in the folder it was started in, with network access to the public data;
2. **read and edit files** there;
3. **read the instructions**: the file `AGENTS.md` (Claude Code reads `CLAUDE.md`, whose one line points to it).

Two more things help, and the instructions say what the agent does without them: **viewing an image** it made
(otherwise it must say so and ask you to open the file) and **loading skills by itself** (otherwise it reads
the skill files it is pointed to).

This page says, for each tool, where to start it, which files it reads, and the one setting it usually needs.
Then check your set-up with [A first analysis: IgAN kidney](first-analysis.md).

!!! note "What has been run"
    cartoagent has been developed and run with Claude Code. Everything this page says about Codex, Antigravity,
    Copilot, Cursor and Gemini CLI comes from those tools' own documentation as read on 2026-11-21; none of
    them was run by us. Where the documentation says nothing, this page says "not documented". Settings and
    command names of these tools change; when one here does not match your version, your tool's own
    documentation is right.

## The files an agent reads

`cartoagent workspace init <folder>` (step 3 of [Getting started](getting-started.md)) puts these into your
Workspace; the checkout has files of the same names.

| File or folder | What it is | Read by |
|---|---|---|
| `AGENTS.md` | the instructions. In a Workspace it is short: where the checkout and the skills are, where work is kept, and a line that sends the agent to the checkout's `AGENTS.md`. That one holds the rules in full and how the agent works with you | Codex, Antigravity, Copilot, Cursor; Gemini CLI after one setting |
| `CLAUDE.md` | one line, `@AGENTS.md` | Claude Code (it reads `AGENTS.md` through that line) |
| `.claude/skills/` | one link per skill | Claude Code |
| `.agents/skills/` | one link per skill | Codex, Antigravity, Cursor, Gemini CLI, Copilot CLI |
| `.github/skills/` | one link per skill | Copilot in VS Code, Copilot CLI |

Each link points to `skills/<name>/` in the checkout, so there is one copy of every skill, and updating the
checkout updates them all. A skill is a file `SKILL.md` with a name and a description; the agent loads it when
your request fits the description.

## Check the set-up

In your Workspace, before you start the agent:

```bash
cartoagent agents check
```

```text
folder:        /path/to/carto-work  (a Workspace of /path/to/cartoagent)
instructions:  AGENTS.md, 1,234 bytes; CLAUDE.md imports it
skills:        19 in /path/to/cartoagent/skills; their descriptions are 7,827 characters in all
recorded name: agent  (written with names and verdicts; set CARTOAGENT_AGENT to change it)

tool               instructions            skills                              program
Claude Code        CLAUDE.md -> AGENTS.md  19 of 19 linked (.claude/skills)    claude: found
Codex              AGENTS.md               19 of 19 linked (.agents/skills)    codex: found
Antigravity        AGENTS.md               19 of 19 linked (.agents/skills) *  agy: not found
Copilot (VS Code)  AGENTS.md               19 of 19 linked (.github/skills) *  code: found
Copilot CLI        AGENTS.md               19 of 19 linked (.github/skills) *  copilot: not found
Cursor             AGENTS.md               19 of 19 linked (.agents/skills) *  agent: not found
Gemini CLI         AGENTS.md               19 of 19 linked (.agents/skills) *  gemini: not found

* Antigravity, Copilot (VS Code), Copilot CLI, Cursor, Gemini CLI: following a link to a skill folder is not in the documentation of these tools, so cartoagent cannot tell whether they find the linked skills. Ask the agent which cartoagent skills it has; if it lists none, `cartoagent workspace init --copy-skills` here writes copies in place of the links.
Copilot (VS Code): `code` is VS Code itself; Copilot is an extension of it.
Cursor: its command-line tool is the program `agent`; another program of that name is also reported as found.
Gemini CLI: reads AGENTS.md only after the user setting context.fileName names it.
Nothing was run: "found" means the program is on PATH, not that it was started.
```

The row of your tool should show its instructions, every skill linked (or copied) and its program found. The
sizes and the found / not found column are those of your machine. A `*` marks links in the folder of a tool
whose documentation does not say that it follows links: the files are in place, and whether the tool finds
them is for you to see. The command only reads files and looks for each program; it starts no agent. It cannot
tell whether the tool really loads what is there, so also ask the agent itself, once it runs:

> Which cartoagent skills do you have?

It should list `cartoagent`, `find-datasets`, `define-regions`, `runbooks` and the others (19 in all).
`cartoagent agents skills` prints the same list for you to compare.

### When the agent lists no skills

1. **It was started in another folder.** Start it in the Workspace.
2. **It was running before the links were made.** Start a new session.
3. **Its tool does not follow links.** Following links is documented for Claude Code and Codex only. Make real
   copies in place of the links, then start a new session:

    ```bash
    cartoagent workspace init --copy-skills
    ```

    The copies go into `.agents/skills/` and `.github/skills/` of the Workspace (`.claude/skills/` keeps its
    links). They do not follow the checkout: run the same line again after you update cartoagent;
    `cartoagent agents check` says when they are out of date. `cartoagent workspace init --no-copy-skills` goes
    back to links.
4. **The tool has no skills at all, or still lists none.** The agent can work without: `AGENTS.md` tells it
   that a skill is the file `skills/<name>/SKILL.md` in the checkout, to read `skills/cartoagent/SKILL.md`
   first, and that `cartoagent agents skills` prints every skill with its path. You can say it too: *"Read the
   cartoagent skill files that fit my request before you start."*

## Tool by tool

In every tool, the folder to start in is your Workspace (here `~/carto-work`), not the checkout. For a tool
other than Claude Code and Codex there is a second reason: the checkout holds links to the skills and nothing
else, and only a Workspace can hold copies (`--copy-skills`) for a tool that does not follow links.

### Claude Code

- **Start:** `cd ~/carto-work && claude`. The first time it asks whether you trust the folder: say yes.
- **Instructions:** `CLAUDE.md`, which brings in `AGENTS.md`.
- **Skills:** `.claude/skills/`. `/skills` lists them.
- **Setting:** none is needed. It asks before each new kind of command; "yes, and don't ask again" keeps your
  answer for the folder.
- **Conversation:** `cartoagent runbook transcript <name>` finds the session by itself and writes it into the
  Runbook's `transcripts/`.
- **With Claude Code's sandbox turned on** (often the rule on a shared cluster), commands see only what the
  sandbox settings allow. cartoagent needs three things, set in `settings.json` (`.claude/settings.json` of the
  Workspace, or your user settings); the keys are those of Claude Code's sandboxing documentation:

    ```json
    {
      "sandbox": {
        "enabled": true,
        "network": {"allowedDomains": ["cartostore.s3.amazonaws.com"]},
        "filesystem": {
          "allowRead": ["/path/to/cartoagent"],
          "allowWrite": ["/path/to/carto-work"]
        }
      }
    }
    ```

    - **Network:** `sandbox.network.allowedDomains` must hold `cartostore.s3.amazonaws.com` (and the host of any
      other public bucket you read). No AWS command-line tool and no credentials are needed: the data is public
      and read without signing in.
    - **Reading:** where your site hides folders from sandboxed commands, the checkout must be readable
      (`sandbox.filesystem.allowRead`). Adding a folder with `/add-dir` or `additionalDirectories` gives write
      access to it; it does not make a hidden folder readable.
    - **Writing:** the Workspace and the cache must be writable (`sandbox.filesystem.allowWrite`, or start
      Claude Code in the Workspace). `cartoagent doctor` says which of the two cannot be written. On a cluster
      the same storage is often mounted read-only under one path and writable under another: use the writable
      path in `CARTOAGENT_WORKSPACE`.
    - **The Python of the checkout:** `scripts/setup.sh` makes `.venv` with uv, which keeps the Python it
      downloads under your home folder. When the sandbox hides the home folder, every command fails with "bad
      interpreter" before cartoagent can say anything. Make the environment with the Python inside the checkout
      instead: remove `.venv`, then run `CARTOAGENT_PYTHON_IN_CHECKOUT=1 scripts/setup.sh`. `cartoagent doctor`
      prints a note when the Python is reached through the home folder.
    - **Commands without a variable in front:** a command such as `CARTOAGENT_PAGES=off cartoagent ...` asks for
      approval every time, because the rule that allows `cartoagent` does not look past a variable. Use the
      option instead (`cartoagent --no-pages ...`).

### Codex

- **Start:** `cd ~/carto-work && codex` (the IDE extension and the desktop app read the same files when the
  Workspace is the folder they have open). Codex reads `AGENTS.md` once, at the start: start a new session after
  `workspace init`.
- **Instructions:** `AGENTS.md`.
- **Skills:** `.agents/skills/`. `/skills` lists them; `$<name>` in a prompt asks for one.
- **Setting: network.** Codex runs commands in a sandbox with the network turned off, and cartoagent reads
  public data over the network. Approve network access when Codex asks, or allow it for the sandbox in
  `~/.codex/config.toml`:

    ```toml
    [sandbox_workspace_write]
    network_access = true
    ```

    A folder that is not under version control (a new Workspace is not) may start read-only until you trust it;
    cartoagent has to write into the Workspace (`personal/`, `groups/`, `cache/`).

    Until the network is allowed, a command that reads data stops with `NoNetwork` (exit code 5) and
    `cartoagent doctor` prints "CartoStore: NOT reachable"; both say "Stop and tell the user to allow network
    access for commands in their coding tool". The agent should then stop and tell you; it must not copy a cache
    or results from another folder. The sandbox also refuses writes to your home folder, so cartoagent keeps the
    settings folders of matplotlib and IPython under the Workspace `cache/config/`.
- **Setting: notebooks.** None is needed to run them. Codex's default sandbox (`workspace-write` with
  `network_access = false`) refuses local connections as well as the network, and a notebook session normally
  uses one (127.0.0.1). cartoagent then runs the notebook without a connection and says so in one line; the
  notebooks and the results are the same. Whether `network_access = true` also allows local connections we
  have not tested. `cartoagent doctor` says which case you are in:
  [Can notebooks run under your agent?](#can-notebooks-run-under-your-agent)
- **Conversation:** an export command is not documented. To keep a Transcript, give a local file of the
  conversation: `cartoagent runbook transcript <name> --session FILE`. A log with one JSON object per line that
  says who spoke and what (Codex's session file is one) is read as it is.

### Antigravity

- **Start:** open the Workspace folder in the Antigravity app, or `cd ~/carto-work && agy`.
- **Instructions:** `AGENTS.md`.
- **Skills:** `.agents/skills/`. `/<name>` asks for one; `/skills reload` in the command-line tool reads the
  folder again. In our runs it read the linked skills; if it lists no skills, use `--copy-skills` (above).
- **Setting: network.** With the default permissions Antigravity runs commands in a sandbox and asks when one
  needs the network. Approve it, or add an allow rule for the command to your own settings
  (`~/.gemini/antigravity-cli/settings.json`); the rule has the form `command(cartoagent)`.
  In our runs the sandbox refused to start cartoagent at all, because the checkout is outside the Workspace:
  the command ends with exit code 127 and "operation not permitted: .../cartoagent". Allow the command (the rule
  above, or approve it to run outside the sandbox) before the analysis starts; the agent should tell you when
  it sees this message, not run each command outside the sandbox by itself. It opened the PNG images that
  commands wrote.
- **Setting: notebooks.** As for Codex: where the sandbox refuses local connections, cartoagent runs the
  notebooks without one. If `cartoagent doctor` still says no, approve the command outside the sandbox, or
  run that one command in your own terminal
  ([Can notebooks run under your agent?](#can-notebooks-run-under-your-agent)).
- **Conversation:** an export command is not documented. The command-line tool keeps a log with one JSON object
  per line (`transcript_full.jsonl`, under `~/.gemini/antigravity-cli/brain/<session>/`);
  `cartoagent runbook transcript <name> --session FILE` reads it and keeps the prompts (with `--replies` the
  replies too), without tool output.

### Copilot in VS Code

- **Start:** open the Workspace folder in VS Code (*File > Open Folder*), open the Chat view and choose agent
  mode. Commands run in VS Code's terminal: check there that `which cartoagent` prints
  `~/.local/bin/cartoagent` (see the troubleshooting table of [Getting started](getting-started.md) when a
  Python environment that VS Code activates brings another `cartoagent`).
- **Instructions:** `AGENTS.md`.
- **Skills:** `.github/skills/`. `/<name>` asks for one. Whether VS Code follows links is not documented: if it
  lists no skills, use `--copy-skills` (above).
- **Setting: terminal approval.** By default Copilot asks before every terminal command. Approve them, or
  add a rule to `chat.tools.terminal.autoApprove` in your *User* settings (rules in the settings of a folder
  are not applied): `"cartoagent": true`.
- **Recorded name:** when the Claude Code extension is installed too, VS Code's terminal looks like a Claude
  Code session to cartoagent; set `CARTOAGENT_AGENT` (below) so that Copilot's work is recorded under its
  own name.
- **Conversation:** the command *Chat: Export Chat...* writes a JSON file; a right-click in the conversation
  and *Copy All* gives Markdown to paste into a file. Either file goes to
  `cartoagent runbook transcript <name> --session FILE`.

### Copilot CLI

- **Start:** `cd ~/carto-work && copilot`.
- **Instructions:** `AGENTS.md`, and also `CLAUDE.md` (its one line adds nothing twice).
- **Skills:** `.github/skills/`, `.claude/skills/` and `.agents/skills/`. `/skills list` lists them. Because
  it reads all three folders it may show each skill more than once; what it does then is not documented.
- **Setting: approval.** It asks before each command, once or for the rest of the session. To allow the
  command from the start: `copilot --allow-tool 'shell(cartoagent)'`.
- **Conversation:** `/share file PATH` writes Markdown; give that file to
  `cartoagent runbook transcript <name> --session FILE`. Never use `/share gist`: it uploads the conversation.

### Cursor

- **Start:** open the Workspace folder in Cursor, or `cd ~/carto-work && agent` (the Cursor command-line tool
  is a program called `agent`).
- **Instructions:** `AGENTS.md` (the command-line tool also reads `CLAUDE.md`).
- **Skills:** `.agents/skills/`, and also `.claude/skills/`. Links to skill folders were reported in Cursor's
  forum as not followed, and later as fixed: if it lists no skills, use `--copy-skills` (above).
- **Setting:** its run mode decides which commands run without asking; choose one that lets `cartoagent` reach
  the network.
- **Conversation:** an export command is not documented.

### Gemini CLI

Google has announced that Gemini CLI is replaced by the Antigravity command-line tool (`agy`); prefer that.

- **Start:** `cd ~/carto-work && gemini`.
- **Instructions:** Gemini CLI reads `GEMINI.md`, not `AGENTS.md`, unless you name it in your own Gemini CLI
  settings (`settings.json`):

    ```json
    {"context": {"fileName": ["AGENTS.md", "GEMINI.md"]}}
    ```

- **Skills:** `.agents/skills/`. It asks you before it loads one.
- **Setting and conversation:** not looked up.

## Can notebooks run under your agent?

A Runbook is finished only when each of its notebooks has been run, also one that nothing else reads, so that
the notebook file holds what every step printed. Ask the agent to run `cartoagent doctor` at the start (it is told to), and read this line:

| `cartoagent doctor` prints | It means | What to do |
|---|---|---|
| `notebooks can run here: yes` | commands the agent runs may open local connections | nothing |
| `notebooks can run here: yes (this shell may not open local connections, so notebooks run without one; ...)` | the agent's sandbox refuses local connections; cartoagent runs notebooks another way, with the same results | nothing. JupyterLab (`cartoagent notebook open`) needs a terminal of your own |
| `notebooks can run here: no: this shell may not open a local connection, ...` | no notebook can run where the agent works | allow local network access for commands in the tool's settings (Codex: the sandbox's network setting above; Antigravity: approve the command outside the sandbox). Or type the command the line gives in your own terminal, `cartoagent notebook run --out-of-date --all --runbook NAME`, and tell the agent to go on |
| `notebooks can run here: no (install the notebook extra: pip install 'cartoagent[notebook]')` | the notebook packages are missing | run `scripts/setup.sh` in the checkout again |

When a notebook cannot run, the agent is told to stop and tell you. It must never write the Report or the
notebooks another way. A Runbook made that way shows it: the front page says how many notebooks were never run
and marks the findings "Not confirmed", `cartoagent runbook check` fails, and `cartoagent report export` and
`cartoagent report build` write no page ("no page was written: ...", "nothing was written: ..."). One command
puts it right once notebooks can run: `cartoagent notebook run --out-of-date --all --runbook NAME`.

## What differs by tool

| | Instructions | Skills folder | Shell and network | Views an image it made | Conversation to a file |
|---|---|---|---|---|---|
| Claude Code | `CLAUDE.md`, which brings in `AGENTS.md` | `.claude/skills` | asks per command | yes (run by us) | `cartoagent runbook transcript` |
| Codex | `AGENTS.md` | `.agents/skills` | sandbox; network off until allowed | not documented | a session file that `runbook transcript --session` reads |
| Antigravity | `AGENTS.md` | `.agents/skills` | sandbox; asks for the network, and for cartoagent itself | yes (in our runs) | a log file that `runbook transcript --session` reads |
| Copilot in VS Code | `AGENTS.md` | `.github/skills` | asks per command | not documented | *Chat: Export Chat...*, *Copy All* |
| Copilot CLI | `AGENTS.md` (and `CLAUDE.md`) | `.github/skills`, `.claude/skills`, `.agents/skills` | asks per command | not documented | `/share file PATH` |
| Cursor | `AGENTS.md` | `.agents/skills` (also `.claude/skills`) | run modes | screenshots of its browser are documented | not documented |

"Not documented" under *Views an image it made* does not mean the agent cannot: try it with the map of the
[first analysis](first-analysis.md). The instructions tell an agent that cannot view an image to say so, to
report only what the tables show, and to give you the path of the file. Compare what it says about a figure
with the figure.

## Approving commands

Approving each command yourself is the safe way to start: you see what the agent runs.

A rule that lets every `cartoagent` command run without asking saves many clicks. Know what it covers: a few
cartoagent commands are ones the instructions keep for your word (`names approve`, `figures accept`,
`runbook promote`, `runbook commit`, `uninstall`). The agent is told to run them only when you asked; an
approval rule removes your second look. cartoagent itself never uploads anything and never runs `git clone`,
`fetch`, `pull` or `push`.

Do not give a blanket approval for all shell commands or for file writes outside the Workspace.

## Recording which agent did the work

When the agent writes factor names or verdicts, cartoagent records who wrote them. The name is decided when
the command runs:

| Where the command runs | Recorded name |
|---|---|
| `CARTOAGENT_AGENT` is set | that name |
| a command run by Claude Code (it sets `CLAUDECODE=1` for the commands it runs) | `Claude Code agent` |
| anywhere else: another agent, your own terminal, a notebook you run in JupyterLab | `agent` |

For an agent other than Claude Code, set its name once in the terminal or the tool's environment settings,
before you start it:

```bash
export CARTOAGENT_AGENT="Codex agent"
```

With it, `cartoagent runbook transcript <name>` also knows that the conversation is not a Claude Code session,
and asks for the file (`--session FILE`) instead of looking for one. (The name for Claude Code itself is
`Claude Code agent`; `Claude` and `Claude agent` are read as the same.) A command you type yourself is recorded
as `agent` too, unless you say who wrote the names (`--annotator`, `--author`).

A conversation file from another tool is kept in the Runbook's `transcripts/`. A log with one JSON object per
line that says who spoke and what is written as Markdown (`<date>_<name>-<8 characters>.prompts.md`), without
tool output; any other file is kept as it was exported, and cartoagent does not filter it. A file that is
neither is refused: "FILE cannot be read as a conversation: it is neither a Claude Code session nor a log with
one JSON object per line that says who spoke (role, type or source) and what (content or text). ...". Read it before you share the Runbook or make it public. A second export with the same file
name and date does not replace the first: it is kept beside it with a number in its name.

## CartoScope in a browser

Most analyses need no browser. For the few that do (see
[Driving CartoScope in the browser](guides/cartoscope-browser.md)):

- **Any agent that can add an MCP server** (most of the above; see your tool's documentation) can use the
  Playwright MCP server with a profile folder of its own; you sign in to CartoScope in that window once,
  yourself.
- **Claude in Chrome** (Claude Code only) and Antigravity's `/browser` drive your everyday Chrome, where you
  are already signed in.
- **A browser built into the tool** (the Codex desktop app, Cursor, the Antigravity app) keeps a profile of its
  own: sign in there once, yourself. The agent never signs in for you and never types a password.

## What is not known yet

These can only be settled by running each tool; the [first analysis](first-analysis.md) is the test.

- Whether Copilot, Cursor and Gemini CLI follow the links in the skills folders (the fallback
  is `--copy-skills`, in a Workspace).
- Whether every tool shows every skill description in full. Codex limits the list of skills it shows the
  model to 2% of the model's context window (8,000 characters only when it does not know the window; the setting
  `skills.max_context_tokens` gives another value). Claude Code gives the list 1% of the context window (the
  setting `skillListingBudgetFraction` gives another share): it always lists every skill name and drops the
  descriptions of the skills used least. cartoagent keeps its descriptions under 16,000 characters together;
  the limits of the other tools are not documented. If an agent does not pick a skill by itself, name the
  skill in your prompt or ask it to read the skill file.
- Whether notebooks run without a local connection under Codex's and Antigravity's own sandboxes. We tested
  it on macOS in a sandbox that denies all network, not under those tools themselves. Also whether Codex's
  `network_access = true` allows local connections.
- Whether a tool that reads two skills folders lists each skill twice.
- Whether Codex and Copilot can open a PNG that a command wrote.
- What a command blocked by a sandbox prints under Copilot, Cursor and Gemini CLI, and so how clearly the
  agent can tell you which setting to change.
