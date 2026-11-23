"""Put the record of a session into a Runbook's transcripts/.

Two kinds of input:

- a Claude Code session file (JSONL): written out as Markdown, keeping what the user asked (and optionally the
  agent's user-visible replies) and dropping tool calls, tool output, thinking and system reminders. Pasted
  images appear as "[image]".
- a plain conversation log of another coding agent (JSONL: one JSON object per line that says who spoke, in
  `role`, `type` or `source`, and what, in `content` or `text`; Antigravity's `transcript_full.jsonl` is one):
  written out as Markdown the same way (`log_entries`). Lines of anyone but the user and the agent (tool
  output, checkpoints), the agent's thinking and its tool calls are dropped; a field or a line that is not
  understood is skipped, never an error.
- the export of another coding agent, made with that tool's own command (a `.md`, `.txt`, `.html` or `.json`
  file): copied unchanged (`keep_export`).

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


# ---- a plain conversation log: one JSON object per line, who spoke and what

_WHO_FIELDS = ("role", "type", "source", "sender", "author", "speaker")
_TEXT_FIELDS = ("content", "text", "message", "body")
_TIME_FIELDS = ("timestamp", "created_at", "time", "ts", "date")
_NESTED = ("message", "payload", "item", "data")           # where some tools put the message of a line
_USER_REQUEST = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S)


def _speaker(d):
    """'user', 'agent' or None for one object of a log. The first of the fields role, type, source, sender,
    author, speaker that the object has decides; a value that names neither the user nor the agent (tool
    output, a system line, anything unknown) gives None, and the line is left out."""
    for k in _WHO_FIELDS:
        v = d.get(k)
        if not isinstance(v, str) or not v.strip():
            continue
        v = v.strip().lower()
        if v.startswith(("user", "human")):
            return "user"
        if v.startswith(("assistant", "agent", "model", "ai", "bot")) or "response" in v or "reply" in v:
            return "agent"
        return None
    return None


def _plain_text(value):
    """The text of a content field: a string, a list of strings or of blocks with `text`, or a mapping with
    `text` or `content`; '' for anything else."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [_plain_text(b) if isinstance(b, str) else
                 (b.get("text") if isinstance(b, dict) and isinstance(b.get("text"), str) else "") for b in value]
        return "\n\n".join(p for p in parts if p)
    if isinstance(value, dict):
        return _plain_text(value.get("text") or value.get("content") or "")
    return ""


def _stamp(d):
    for k in _TIME_FIELDS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:19].replace("T", " ")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            import datetime
            try:
                return datetime.datetime.fromtimestamp(v / 1000 if v > 1e11 else v).isoformat(" ", "seconds")
            except (OverflowError, OSError, ValueError):
                return ""
    return ""


def _log_entry(d):
    """(timestamp, 'user' | 'agent', text) of one object of a log, or None when it is not something the user or
    the agent said. The message may be the object itself or sit one level down (message, payload, item, data)."""
    if not isinstance(d, dict):
        return None
    for obj in [d] + [d[k] for k in _NESTED if isinstance(d.get(k), dict)]:
        who = _speaker(obj)
        if who is None:
            continue
        text = next((t for t in (_plain_text(obj.get(k)) for k in _TEXT_FIELDS) if t.strip()), "")
        if who == "user":
            asked = _USER_REQUEST.findall(text)            # Antigravity wraps what the user typed
            if asked:
                text = "\n\n".join(asked)
        text = clean(text)
        if who == "user" and text.lstrip().startswith(("# AGENTS.md instructions", "<environment_context>")):
            return None                                    # put there by the coding tool, not typed by the user
        if text:
            return _stamp(obj) or _stamp(d), who, text
    return None


def log_entries(path, replies=False):
    """(timestamp, who, text) for each user message (and agent reply when `replies`) of a plain conversation
    log. A line that is not JSON, or says nothing by the user or the agent, is skipped."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                found = _log_entry(json.loads(line))
            except ValueError:
                continue
            if found and (found[1] == "user" or replies):
                yield found[0], "User" if found[1] == "user" else "Agent", found[2]


def is_plain_log(path):
    """True when `path` is a conversation log this module can read: at least one line is a JSON object with
    something the user said."""
    try:
        return next(log_entries(path), None) is not None
    except OSError:
        return False


def entries(path, replies=False):
    """(timestamp, who, text) for each user message (and agent reply when `replies`): of a Claude Code session
    file, or of a plain conversation log of another tool (`log_entries`)."""
    if not is_claude_code_session(path):
        yield from log_entries(path, replies)
        return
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
    """'claude-code' (a Claude Code session file), 'log' (a plain conversation log of another tool, one JSON
    object per line), 'export' (a file another agent's export command wrote: kept as it is) or None (none of
    them: the caller refuses it)."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".jsonl":
        return "claude-code" if is_claude_code_session(p) else "log" if is_plain_log(p) else None
    return "export" if suffix in EXPORT_SUFFIXES else None


def describe(session):
    """The time span and the first prompt of a Claude Code session, to show which session was exported:
    {span, first_prompt}."""
    rows = [r for r in entries(session) if r[1].startswith("User")]
    stamps = [r[0] for r in entries(session, replies=True) if r[0]]
    first = " ".join(rows[0][2].split()) if rows else ""
    return {"span": f"{stamps[0]} to {stamps[-1]}" if stamps else "no times recorded",
            "first_prompt": first if len(first) <= 100 else first[:97].rstrip() + "..."}


def export(session, out, replies=False, title=None, what="Claude Code session"):
    """Write the Markdown transcript of `session` to `out`; returns the number of entries. `what`: what kind
    of file the session is, for the first line of the page."""
    sid = Path(session).stem
    rows = list(entries(session, replies))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    span = f"{rows[0][0]} to {rows[-1][0]}" if rows else "empty"
    n_user = sum(1 for r in rows if r[1].startswith("User"))
    n_agent = sum(1 for r in rows if r[1] == "Agent")
    head = [f"# {title or 'Session ' + sid}", "",
            f"Exported from {what} `{sid}` ({span}); {n_user} user messages"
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
