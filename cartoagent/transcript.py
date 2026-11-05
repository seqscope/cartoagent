"""Export a Claude Code session transcript (JSONL) to Markdown for a Runbook's transcripts/.

Keeps what the user asked (and optionally the agent's user-visible replies); drops tool calls, tool output,
thinking and system reminders. Pasted images appear as "[image]". Review before Promotion: prompts can contain
machine paths and unpublished results.
"""

import json
import re
from pathlib import Path

DROP_TAGS = re.compile(r"<(system-reminder|ide_opened_file|ide_selection|command-message|command-name|"
                       r"command-args|local-command-stdout|task-notification)>.*?</\1>", re.S)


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
        if d.get("isSidechain") or d.get("isMeta"):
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
