"""The Prompt page: `prompt.html` at the top of a Runbook folder, the prompt(s) the analysis answers, word for word.

    render(ctx, problems=None)   the text of the page (ctx: a context.Context of the Runbook)
    page(root, ctx=None)         the same, from the Runbook folder
    laid_out(text)               a prompt file's Markdown with its line breaks decided (see below)
    asked_text(text)             the prompt as plain text, for the "copy the prompt" control
    asked_quote(text)            the prompt itself as a quote, for the Front page
    PAGE                         'prompt.html'

The page shows the title "Prompt: <title of the Runbook>", the label of runbook.yaml `prompt:` in parentheses,
who the prompt was given to and when, then each prompt file as it is written (Markdown; a quote stays a quote),
with a control that copies the prompt as plain text so that it can be given to an agent again. The files are
those of `prompt: file:` in runbook.yaml, else the Markdown files in prompts/ (`context.prompt_of`). It links
back to the Front page and to the Report, and to nothing else. A page that stands where the Report would be
but was not written by `cartoagent report export` (`context.report_by_export`) is not linked: the Front page
says what it is.

Line breaks. A prompt file is often wrapped at a fixed width, and a browser wraps it again, so the lines of the
file are not kept as they are. Inside a paragraph a line break is kept only where the writer meant one: before
a line that starts a numbered or lettered point ("(i)", "(a)", "1.", "2)") or a list item, and after a line that
ends a sentence when the next line starts a new one. Every other line is joined to the one before it. No word
is changed.
"""
import re

from cartoagent.pages import FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE
from cartoagent.pages import style
from cartoagent.pages.front_page import plain_date
from cartoagent.pages.links import rel_href
from cartoagent.pages.markdown import escape, to_html

__all__ = ["render", "page", "laid_out", "asked_text", "asked_quote", "no_links", "PAGE", "REUSE"]

PAGE = PROMPT_PAGE
REUSE = "To ask the same of your own data, copy the prompt and change the dataset and the names in it."

CSS = """
h1 { font-size: clamp(28px, 3.1vw, 40px); }
.sub { font: 400 15px/1.5 var(--sans); color: var(--muted); margin: 14px 0 0; }
.label { font: 400 18px/1.3 var(--sans); color: var(--muted); }
.prompt { background: var(--surface-2); border-left: 3px solid var(--accent); border-radius: 0 6px 6px 0;
  padding: 18px 24px 10px; margin: 12px 0 22px; max-width: 46em; }
.prompt h2 { border-top: 0; padding-top: 0; margin: 1.2rem 0 .5rem; font-size: 24px; }
.fname { color: var(--muted); font: 400 14px/1.4 var(--sans); margin: 18px 0 0; }
.reuse { margin-top: 26px; font: 400 16px/1.5 var(--sans); color: var(--muted); }
""".strip()

_QUOTE = re.compile(r"^ {0,3}> ?(.*)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]")
# a line that starts a point of its own: "(i) ", "(a) ", "(12) ", "1. ", "2) ", "a) ", or a list item
_POINT = re.compile(r"^\s*(\((\d{1,3}|[A-Za-z]|[ivxIVX]{1,5})\)|(\d{1,3}|[a-z]|[ivx]{1,5})[.)]|[-*+])[ \t]+\S")
_SENTENCE_ENDS = re.compile(r"[.?!:][\"')\]”’]*$")
_SENTENCE_STARTS = re.compile(r"^[\"'(\[“‘]*[A-Z0-9]")


def _plain(text):
    return re.sub(r"[`*]", "", str(text or "")).strip()


def no_links(address, image=False):
    """A prompt is shown as it was typed: a link or a picture in it is shown as its text with the address beside
    it, never followed (its address was written from another folder, and the pages never link to a notebook)."""
    return None


def _blocks(lines):
    """The lines of a text (without quote marks) as blocks: ("para", [the lines to keep apart]) and ("code",
    [the lines of a fenced block, untouched]). See the module text for which line breaks are kept."""
    out, para, i = [], [], 0

    def close():
        if para:
            out.append(("para", list(para)))
            para.clear()

    while i < len(lines):
        line = lines[i].rstrip()
        m = _FENCE.match(line)
        if m:
            close()
            body = [line]
            i += 1
            while i < len(lines):
                body.append(lines[i].rstrip())
                i += 1
                if re.match(r"^ {0,3}" + re.escape(m.group(1)[0]) + "{" + str(len(m.group(1))) + r",}\s*$",
                            body[-1]):
                    break
            out.append(("code", body))
            continue
        i += 1
        if not line.strip():
            close()
            continue
        if not para:
            para.append(line)
            continue
        before = para[-1]
        apart = (_POINT.match(line) or _HEADING.match(line) or _HEADING.match(before)
                 or line.lstrip().startswith(">") or before.lstrip().startswith(">")
                 or (_SENTENCE_ENDS.search(before) and _SENTENCE_STARTS.match(line.strip())))
        if apart:
            para.append(line)
        else:
            para[-1] = before + " " + line.strip()
    close()
    return out


def _runs(text):
    """The lines of a prompt file as runs of (quoted or not, [lines]); the lines of a quote are without `>`."""
    runs = []
    for line in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = _QUOTE.match(line)
        quoted, body = bool(m), (m.group(1) if m else line)
        if runs and runs[-1][0] == quoted:
            runs[-1][1].append(body)
        else:
            runs.append((quoted, [body]))
    return runs


def laid_out(text):
    """The Markdown of a prompt file with its line breaks decided: each kept line is a paragraph of its own and
    every other line break is gone. Quotes stay quotes and fenced blocks stay as they are."""
    parts = []
    for quoted, lines in _runs(text):
        md = "\n\n".join("\n\n".join(body) if kind == "para" else "\n".join(body) for kind, body in _blocks(lines))
        if not md:
            continue
        parts.append("\n".join((">" + (" " + ln if ln else "")) for ln in md.split("\n")) if quoted else md)
    return "\n\n".join(parts) + "\n"


def _asked(text):
    """The blocks of the prompt itself: of the quoted part of the file when it has one (the rest of such a file
    is the record's own heading and notes), else of the whole file."""
    runs = _runs(text)
    if any(quoted and any(ln.strip() for ln in lines) for quoted, lines in runs):
        runs = [r for r in runs if r[0]]
    return [block for _, lines in runs for block in _blocks(lines)]


def asked_text(text):
    """The prompt as plain text, as it would be typed to an agent, without the `>` marks of a quote. Lines are
    joined as in `laid_out`; paragraphs are one empty line apart."""
    return "\n\n".join("\n".join(body) for _, body in _asked(text)).strip()


def asked_quote(text, first_only=False):
    """The prompt itself as one Markdown quote, laid out as on this page, for the Front page of a Runbook whose
    prompt has no summary bullets. `first_only`: its first paragraph alone."""
    blocks = _asked(text)[:1] if first_only else _asked(text)
    md = "\n\n".join("\n\n".join(body) if kind == "para" else "\n".join(body) for kind, body in blocks)
    return "\n".join((">" + (" " + ln if ln else "")) for ln in md.split("\n")) if md.strip() else ""


def render(ctx, problems=None):
    """The text of the Prompt page of the Runbook of `ctx` (a `context.Context`). `problems`: a list that gets
    one line for each prompt file that could not be read."""
    p = ctx.prompt
    title = _plain(ctx.meta.get("title") if isinstance(ctx.meta.get("title"), str) else "") or ctx.name
    label = f' <span class="label">({escape(p["label"])})</span>' if p["label"] else ""
    out = [f"<style>\n{CSS}\n</style>", f"<h1>Prompt: {escape(title)}{label}</h1>"]
    said = []
    if p["agent"]:
        said.append(f"Given to {escape(p['agent'])}")
    if p["date"]:
        said.append(("on " if said else "Written on ") + escape(plain_date(p["date"])))
    out.append(f'<p class="sub">Runbook <code>{escape(ctx.name)}</code>'
               + (f" · {' '.join(said)}." if said else "") + "</p>")
    if not p["files"]:
        out.append("<p>No prompt is saved with this Runbook yet. Save it as a Markdown file in <code>prompts/</code> "
                   "and name it under <code>prompt:</code> in <code>runbook.yaml</code>.</p>")
    texts = []
    for rel in p["files"]:
        try:
            texts.append((rel, (ctx.root / rel).read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            texts.append((rel, None))
            if problems is not None:
                problems.append(f"{PAGE}: {rel} could not be read: {type(e).__name__}: {e}")
    if any(text and text.strip() for _, text in texts):
        out.append(f'<p class="reuse">{escape(REUSE)}</p>')
    for rel, text in texts:
        if len(texts) > 1 or text is None:
            out.append(f'<p class="fname"><code>{escape(rel)}</code></p>')
        if text is None:
            out.append("<p>This file could not be read.</p>")
            continue
        if text.strip():
            out.append(str(style.copy_text(asked_text(text), "copy the prompt")))
        out.append(f'<div class="prompt">{to_html(laid_out(text), href=no_links, heading_shift=1)}</div>')
    back = [f'<a href="{escape(rel_href(PAGE, FRONT_PAGE))}">the Front page</a>']
    by_export = getattr(ctx, "report_by_export", None) is not False
    if by_export and (ctx.root / REPORT_PAGE).is_file():
        back.append(f'<a href="{escape(rel_href(PAGE, REPORT_PAGE))}">the Report</a>')
    out.append(f"<p>The results are on {' and in '.join(back)}.</p>")
    return style.page(f"Prompt: {title}", "\n".join(out), PAGE, ctx.name, current="prompt", root=ctx.root,
                      foot_more="To change the prompt, edit its file in prompts/.", report=by_export)


def page(root, ctx=None):
    """The text of the Prompt page of a Runbook folder. Nothing is written."""
    if ctx is None:
        from cartoagent.pages.context import Context
        ctx = Context(root)
    return render(ctx)
