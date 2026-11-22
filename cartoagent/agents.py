"""Which coding agents cartoagent is set up for, and how each one finds the instructions and the Skills.

An Agent (Claude Code, Codex, Antigravity, Copilot, Cursor, Gemini CLI ...) needs three things from the folder it
is started in: the instructions (`AGENTS.md`; Claude Code reads `CLAUDE.md`, whose one line imports it), the Skills
(one entry per Skill in the folder the tool looks in: a link to `<checkout>/skills/<name>`, or a copy) and a shell
that can run `cartoagent`. This module holds the table of tools (`TOOLS`), the Skill index (`skill_index`), the
state of the Skill folders of a checkout or a Workspace (`skill_folder_state`), the copies a Workspace may hold in
place of links (`copy_skill`), the name recorded with names and verdicts (`agent_name`) and the check behind
`cartoagent agents check` (`check`). Nothing here starts an agent or contacts a service: a program is looked up
on PATH only.
"""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

INSTRUCTIONS = "AGENTS.md"
CLAUDE_FILE = "CLAUDE.md"
IMPORT_LINE = "@AGENTS.md"
INSTRUCTIONS_LIMIT = 24000          # bytes: the smallest per-file limit among the tools (Antigravity)
SKILL_DIRS = (".claude/skills", ".agents/skills", ".github/skills")
LINK_ONLY_DIR = ".claude/skills"    # never holds copies: Claude Code follows links
COPY_MARKER = ".cartoagent-copy.json"
ENV_AGENT = "CARTOAGENT_AGENT"
CLAUDE_CODE_AGENT = "Claude Code agent"
SUMMARY_CHARS = 160
# All Skill descriptions together. A tool shows its model the list of Skills within a budget (Codex: 2% of the
# context window, or 8,000 characters when it does not know the window) and cuts descriptions beyond it.
DESCRIPTIONS_LIMIT = 8000

# name: the tool as written in the docs; instructions: the file it reads by itself; skills: the folders it looks
# in, the first one being the one cartoagent counts on; program: its command, looked up on PATH and never run;
# follows_links: True only where the tool's own documentation says it follows a link to a Skill folder (for the
# others a linked Skill may or may not be found, and `workspace init --copy-skills` is the way out).
TOOLS = (
    {"name": "Claude Code", "instructions": CLAUDE_FILE, "skills": (".claude/skills",), "program": "claude",
     "follows_links": True, "note": ""},
    {"name": "Codex", "instructions": INSTRUCTIONS, "skills": (".agents/skills",), "program": "codex",
     "follows_links": True, "note": ""},
    {"name": "Antigravity", "instructions": INSTRUCTIONS, "skills": (".agents/skills",), "program": "agy",
     "follows_links": False, "note": ""},
    {"name": "Copilot (VS Code)", "instructions": INSTRUCTIONS, "skills": (".github/skills",), "program": "code",
     "follows_links": False, "note": "`code` is VS Code itself; Copilot is an extension of it"},
    {"name": "Copilot CLI", "instructions": INSTRUCTIONS,
     "skills": (".github/skills", ".claude/skills", ".agents/skills"), "program": "copilot",
     "follows_links": False, "note": ""},
    {"name": "Cursor", "instructions": INSTRUCTIONS, "skills": (".agents/skills", ".claude/skills"),
     "program": "agent", "follows_links": False,
     "note": "its command-line tool is the program `agent`; another program of that name is also reported as "
             "found"},
    {"name": "Gemini CLI", "instructions": INSTRUCTIONS, "skills": (".agents/skills",), "program": "gemini",
     "follows_links": False, "note": "reads AGENTS.md only after the user setting context.fileName names it"},
)
LINKS_NOTE = ("following a link to a skill folder is not in the documentation of these tools, so cartoagent cannot "
              "tell whether they find the linked skills")


# ---------------------------------------------------------------- the name recorded with names and verdicts

def agent_name():
    """Who is recorded as the writer of names, candidate lists and verdicts in agent mode: $CARTOAGENT_AGENT when
    set (for example "Codex agent"); else "Claude Code agent" in a shell started by Claude Code (CLAUDECODE=1);
    else "agent"."""
    named = (os.environ.get(ENV_AGENT) or "").strip()
    if named:
        return named
    return CLAUDE_CODE_AGENT if os.environ.get("CLAUDECODE") == "1" else "agent"


def is_claude_code(name=None):
    """True when the recorded name (default: `agent_name()`) is Claude Code's: it holds "Claude Code", or is
    just "Claude" or "Claude agent". A longer name that starts with Claude ("Claude in another tool") is taken
    for that other tool."""
    name = " ".join((agent_name() if name is None else name).lower().replace("-", " ").split())
    return "claude code" in name or name in ("claude", "claude agent")


def named_other_agent():
    """The agent $CARTOAGENT_AGENT names when it is not Claude Code, else None."""
    named = (os.environ.get(ENV_AGENT) or "").strip()
    return named if named and not is_claude_code(named) else None


def provider(name=None):
    """The `provider` written into an agent-made candidate list: "claude-code-agent" as before for Claude Code,
    "agent" for any other agent."""
    return "claude-code-agent" if is_claude_code(name) else "agent"


# ---------------------------------------------------------------- the Skill index

def _front_matter(text):
    """The front matter of a SKILL.md as a dict ({} when there is none or it cannot be read)."""
    m = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.S)
    if not m:
        return {}
    try:
        import yaml
        data = yaml.safe_load(m.group(1))
    except Exception:   # noqa: BLE001 - a front matter that is not YAML is reported as empty, never a crash
        return {}
    return data if isinstance(data, dict) else {}


def first_sentence(text, limit=SUMMARY_CHARS):
    """The first sentence of a description on one line, cut at `limit` characters."""
    text = " ".join(str(text or "").split())
    m = re.search(r"(?<=[.!?])\s", text)
    if m:
        text = text[:m.start()]
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def skill_names(home):
    root = Path(home) / "skills" if home else None
    return sorted(d.name for d in root.iterdir() if (d / "SKILL.md").is_file()) if root and root.is_dir() else []


def skill_index(home):
    """Every Skill of the checkout `home`, read from the front matter each time (nothing is stored): a list of
    {name, summary, description, description_chars, path, lines}, sorted by name. `name` is the folder name."""
    rows = []
    for name in skill_names(home):
        path = Path(home) / "skills" / name / "SKILL.md"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        desc = " ".join(str(_front_matter(text).get("description") or "").split())
        rows.append({"name": name, "summary": first_sentence(desc), "description": desc,
                     "description_chars": len(desc), "path": str(path), "lines": len(text.splitlines())})
    return rows


# ---------------------------------------------------------------- links and copies of Skills in a folder

_SKIP = {"__pycache__", ".DS_Store", COPY_MARKER}


def tree_hashes(folder):
    """{relative path: sha256} of every file under `folder`, without caches and the copy marker."""
    folder = Path(folder)
    out = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not (set(p.relative_to(folder).parts) & _SKIP) and p.suffix != ".pyc":
            out[p.relative_to(folder).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def read_marker(entry):
    """The copy marker of a copied Skill folder, or None when `entry` is not a copy made by cartoagent."""
    try:
        data = json.loads((Path(entry) / COPY_MARKER).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else None


def skill_state(entry, source):
    """How one Skill stands in a Skill folder: 'linked' (a link to `source`), 'other-link' (a link elsewhere),
    'dangling' (a link to nothing), 'missing', 'own' (a real folder cartoagent did not make), 'copied' (a copy
    equal to `source`), 'out of date' (an unedited copy of an earlier `source`) or 'edited' (a copy changed by
    hand)."""
    entry, source = Path(entry), Path(source)
    if entry.is_symlink():
        if not entry.exists():
            return "dangling"
        return "linked" if entry.resolve() == source.resolve() else "other-link"
    if not entry.exists():
        return "missing"
    marker = read_marker(entry)
    if marker is None:
        return "own"
    now = tree_hashes(entry)
    if now != marker["files"]:
        return "edited"
    return "copied" if source.is_dir() and now == tree_hashes(source) else "out of date"


def copy_skill(source, entry):
    """Write a real copy of the Skill folder `source` at `entry` (which must not exist), with the marker that
    lets a later run tell an unedited copy from a folder of the user's own."""
    source, entry = Path(source), Path(entry)
    shutil.copytree(source, entry, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", COPY_MARKER))
    (entry / COPY_MARKER).write_text(json.dumps(
        {"made_by": "cartoagent workspace init --copy-skills", "from": str(source),
         "files": tree_hashes(entry)}, indent=1) + "\n")


def skill_folder_state(root, home, rel):
    """The state of one Skill folder `root/rel` against the Skills of the checkout `home`:
    {folder, exists, states: {skill: state}, extra: [...]} where `extra` lists entries made by cartoagent for a
    Skill the checkout no longer has (dangling links, links into the checkout, copies)."""
    root, home = Path(root), Path(home)
    dest = root / rel
    want = skill_names(home)
    states = {n: skill_state(dest / n, home / "skills" / n) for n in want}
    extra = []
    if dest.is_dir():
        for p in sorted(dest.iterdir()):
            if p.name in states or p.name.startswith("."):
                continue
            if p.is_symlink():
                if not p.exists() or _inside(Path(os.path.realpath(p)), (home / "skills").resolve()):
                    extra.append(p.name)
            elif p.is_dir() and read_marker(p) is not None:
                extra.append(p.name)
    return {"folder": rel, "exists": dest.is_dir(), "states": states, "extra": extra}


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _names(names, most=4):
    names = list(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def describe_folder(state):
    """(ok, text) for one Skill folder: 'N of M linked', 'N of M copied', and what is wrong when something is."""
    states = state["states"]
    total = len(states)
    by = {}
    for name, s in states.items():
        by.setdefault(s, []).append(name)
    linked, copied = len(by.get("linked", [])), len(by.get("copied", []))
    if not state["exists"] or (not linked and not copied and set(by) <= {"missing"}):
        return False, "none (no " + state["folder"] + ")"
    parts = []
    if linked or not copied:
        parts.append(f"{linked} of {total} linked")
    if copied:
        parts.append(f"{copied} of {total} copied")
    for key, label in (("out of date", "out of date"), ("edited", "copies edited by hand"), ("missing", "missing"),
                       ("dangling", "links to nothing"), ("other-link", "links to another place"),
                       ("own", "your own folders")):
        if by.get(key):
            parts.append(f"{label}: {_names(by[key])}")
    if state["extra"]:
        parts.append(f"no longer a skill: {_names(state['extra'])}")
    usable = linked + copied + len(by.get("own", [])) + len(by.get("edited", []))
    ok = total > 0 and usable == total and not by.get("out of date") and not state["extra"]
    return ok, "; ".join(parts)


# ---------------------------------------------------------------- the check

def instructions_state(root):
    """What the instruction files of `root` look like: AGENTS.md (found, bytes, within the limit) and CLAUDE.md
    (found, whether one of its lines is the import `@AGENTS.md`, and whether it is the file an earlier
    `workspace init` wrote, unedited: that one held the Workspace instructions itself)."""
    root = Path(root)
    agents_md, claude_md = root / INSTRUCTIONS, root / CLAUDE_FILE
    size = agents_md.stat().st_size if agents_md.is_file() else None
    imports = earlier = False
    if claude_md.is_file():
        try:
            text = claude_md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        imports = any(line.strip() == IMPORT_LINE for line in text.splitlines())
        if not imports:
            from cartoagent.commands import workspace     # here: that module imports this one
            earlier = workspace.is_template_claude_md(text)
    return {"agents_md": str(agents_md) if size is not None else None, "bytes": size, "limit": INSTRUCTIONS_LIMIT,
            "within_limit": size is not None and size <= INSTRUCTIONS_LIMIT,
            "claude_md": str(claude_md) if claude_md.is_file() else None, "claude_md_imports": imports,
            "claude_md_earlier": earlier}


def _tool_instructions(tool, ins):
    """(ok, text): can this tool reach the instructions in the folder?"""
    have = ins["agents_md"] is not None
    if tool["instructions"] == CLAUDE_FILE:
        if ins["claude_md"] and ins["claude_md_imports"]:
            return have, "CLAUDE.md -> AGENTS.md" if have else "CLAUDE.md imports AGENTS.md, which is missing"
        if ins["claude_md"] and ins.get("claude_md_earlier"):
            return True, "CLAUDE.md (written by an earlier cartoagent)"
        if ins["claude_md"]:
            return True, "CLAUDE.md (your own; it does not import AGENTS.md)"
        return have, "AGENTS.md (no CLAUDE.md)" if have else "none"
    return have, "AGENTS.md" if have else "none"


def which_folder(folder, home):
    """(kind, root): what `folder` is for the checkout `home` and where its agent files are: ('checkout', home)
    inside the checkout, ('workspace', <the Workspace>) inside a Workspace of it, else ('folder', folder)."""
    from cartoagent import paths
    folder = Path(folder).expanduser().resolve()
    if home is not None and _inside(folder, Path(home)):
        return "checkout", Path(home)
    ws = paths.workspace_dir(start=folder)
    if ws is not None:
        return "workspace", ws
    return "folder", folder


def check(folder, home):
    """What an agent started in `folder` finds: the result of `cartoagent agents check`. Reads files and looks
    programs up on PATH; runs nothing and writes nothing."""
    kind, root = which_folder(folder, home)
    ins = instructions_state(root)
    index = skill_index(home) if home is not None else []
    folders = {rel: skill_folder_state(root, home, rel) for rel in SKILL_DIRS} if home is not None else {}
    described = {rel: describe_folder(st) for rel, st in folders.items()}
    tools = []
    for tool in TOOLS:
        ok_ins, text_ins = _tool_instructions(tool, ins)
        rels = [r for r in tool["skills"] if r in described]
        best = next((r for r in rels if described[r][0]), rels[0] if rels else None)
        ok_sk, text_sk = described[best] if best else (False, "no checkout: set CARTOAGENT_HOME")
        path = shutil.which(tool["program"])
        # links in the folder this tool reads, and nothing in its documentation that says it follows them
        unsure = bool(best) and not tool["follows_links"] and "linked" in folders[best]["states"].values()
        tools.append({"tool": tool["name"], "instructions": text_ins, "instructions_ok": ok_ins,
                      "skills_folder": best, "skills": text_sk, "skills_ok": ok_sk,
                      "follows_links": tool["follows_links"], "links_not_documented": unsure,
                      "program": tool["program"], "program_found": path is not None, "program_path": path,
                      "note": tool["note"]})
    return {"folder": str(root), "asked": str(Path(folder).expanduser().resolve()), "kind": kind,
            "home": str(home) if home is not None else None, "agent": agent_name(),
            "instructions": ins, "tools": tools,
            "skill_folders": {rel: {"ok": described[rel][0], "text": described[rel][1],
                                    "states": st["states"], "extra": st["extra"]} for rel, st in folders.items()},
            "skills": {"count": len(index), "description_chars": sum(r["description_chars"] for r in index),
                       "description_limit": DESCRIPTIONS_LIMIT}}
