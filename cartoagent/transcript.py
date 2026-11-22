"""Put the record of a session into a Runbook's transcripts/.

Two kinds of input:

- a Claude Code session file (JSONL): written out as Markdown, keeping what the user asked (and optionally the
  agent's user-visible replies) and dropping tool calls, tool output, thinking and system reminders. Pasted
  images appear as "[image]".
- the export of another coding agent, made with that tool's own command (a `.md`, `.txt`, `.html` or `.json`
  file): copied unchanged (`keep_export`). No other vendor's session format is parsed.

Review before Promotion: prompts can contain machine paths and unpublished results, and an export kept as it is
may also hold tool output.
"""

import json
import re
import shutil
from pathlib import Path

DROP_TAGS = re.compile(r"<(system-reminder|ide_opened_file|ide_selection|command-message|command-name|"
                       r"command-args|local-command-stdout|task-notification)>.*?</\1>", re.S)
EXPORT_SUFFIXES = (".md", ".txt", ".html", ".json")     # what a coding agent's own export command writes
EXPORT_NOTE = "kept as exported, not filtered: review before Promotion"


def clean(text):
    text = DROP_TAGS.sub("", text)
    text = re.sub(r"</?pasted_content[^>]*>", "", text)
    return text.strip()


def _blocks_text(content):
    if isinstance(content, str):
        return clean(content), 0
    parts, images = [], 0
    for b in content or []:
        if b.get("type") == "text":
            parts.append(b.get("text", ""))
        elif b.get("type") == "image":
            images += 1
    return clean("\n\n".join(parts)), images


def entries(path, replies=False):
    """(timestamp, who, text) for each user message (and agent reply when `replies`)."""
    for line in open(path, encoding="utf-8"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("isSidechain") or d.get("isMeta"):
            continue
        t, ts = d.get("type"), (d.get("timestamp") or "")[:19].replace("T", " ")
        if t == "user":
            content = (d.get("message") or {}).get("content")
            if isinstance(content, list) and any(b.get("type") == "tool_result" for b in content):
                continue
            text, images = _blocks_text(content)
            if text or images:
                yield ts, "User", text + ("\n\n" + " ".join(["[image]"] * images) if images else "")
        elif t == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
            text, images = _blocks_text(d["attachment"].get("prompt"))
            if text or images:
                yield ts, "User (sent while the agent was working)", text + (" [image]" * images)
        elif t == "assistant" and replies:
            text, _ = _blocks_text((d.get("message") or {}).get("content"))
            if text:
                yield ts, "Agent", text


def is_claude_code_session(path):
    """True when `path` is a Claude Code session file: at least one line is a JSON object of type user or
    assistant with a `message` that has `content`. A session file of another agent has no such line."""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if (isinstance(d, dict) and d.get("type") in ("user", "assistant")
                        and isinstance(d.get("message"), dict) and "content" in d["message"]):
                    return True
    except (OSError, UnicodeDecodeError):
        return False
    return False


def kind_of(path):
    """'claude-code' (a Claude Code session file), 'export' (a file another agent's export command wrote: kept
    as it is) or None (neither: the caller refuses it)."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".jsonl":
        return "claude-code" if is_claude_code_session(p) else None
    return "export" if suffix in EXPORT_SUFFIXES else None


def describe(session):
    """The time span and the first prompt of a Claude Code session, to show which session was exported:
    {span, first_prompt}."""
    rows = [r for r in entries(session) if r[1].startswith("User")]
    stamps = [r[0] for r in entries(session, replies=True) if r[0]]
    first = " ".join(rows[0][2].split()) if rows else ""
    return {"span": f"{stamps[0]} to {stamps[-1]}" if stamps else "no times recorded",
            "first_prompt": first if len(first) <= 100 else first[:97].rstrip() + "..."}


def export(session, out, replies=False, title=None):
    """Write the Markdown transcript of `session` to `out`; returns the number of entries."""
    sid = Path(session).stem
    rows = list(entries(session, replies))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    span = f"{rows[0][0]} to {rows[-1][0]}" if rows else "empty"
    n_user = sum(1 for r in rows if r[1].startswith("User"))
    n_agent = sum(1 for r in rows if r[1] == "Agent")
    head = [f"# {title or 'Session ' + sid}", "",
            f"Exported from Claude Code session `{sid}` ({span}); {n_user} user messages"
            + (f", {n_agent} agent replies" if replies else "") + ".", ""]
    body = []
    for ts, who, text in rows:
        body += [f"## {who} · {ts}", "", text, ""]
    out.write_text("\n".join(head + body), encoding="utf-8")
    return len(rows)


def export_target(source, out):
    """Where the export `source` is kept, so that an earlier Transcript is never replaced by another
    conversation: (path, 'new' | 'same' | 'numbered'). `out` when no file is there ('new') or the file there
    has the same bytes ('same'); else the first free `<name>-2.export<ext>`, `<name>-3.export<ext>` ...
    ('numbered'), or the one among them that already holds these bytes ('same')."""
    source, out = Path(source), Path(out)
    data = source.read_bytes()
    tail = ".export" + out.suffix if out.name.endswith(".export" + out.suffix) else out.suffix
    stem = out.name[:-len(tail)] if tail else out.name
    candidate, n = out, 1
    while candidate.exists():
        if candidate.is_file() and candidate.read_bytes() == data:
            return candidate, "same"
        n += 1
        candidate = out.with_name(f"{stem}-{n}{tail}")
    return candidate, "new" if n == 1 else "numbered"


def keep_export(source, out):
    """Copy the export of another coding agent to `out`, byte for byte; returns its size in bytes."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, out)
    return out.stat().st_size
