"""A small Markdown converter for the pages of a Runbook.

It turns the notes of a notebook and the Markdown that the cell helper stores (cartoagent.nb) into HTML. It
understands a fixed set of forms and shows everything else as plain text:

    headings (# to ######)          paragraphs                 lists (-, *, +, 1.), also nested
    **bold**   *italic*   `code`    fenced blocks (```)        [text](address)   ![text](address)
    quotes (> at the start of each line), also holding the other blocks
    <img src="..." alt="..." width="N">    exactly as nb.show writes it

Every character of the text is escaped, so a note cannot put a tag or a script on a page. An address is used
only when `href` allows it; by default that is an address inside the folder (no scheme such as http: or
javascript:, nothing that starts with / or goes through a backslash). A link or picture that is not allowed is
shown as its text with the address beside it.

Not understood, and so shown as typed: tables, _underscore italic_, raw HTML, backslash escapes, link titles,
numbered references.
"""
import html
import re

__all__ = ["to_html", "inline", "Html", "local_address", "escape"]

MAX_DEPTH = 6        # of lists inside lists, and of bold inside links inside bold


class Html(str):
    """Text that is already safe HTML. An `href` function returns one to put its own HTML in the place of a link
    or a picture (for example a plain path with the reason no link is made)."""


def escape(text):
    """`text` for the body of a page or for a quoted attribute."""
    return html.escape(str(text), quote=True)


_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_UNSAFE = re.compile(r"[\x00-\x20\x7f\\<>\"'`]")


def local_address(address, image=False):
    """The default `href`: the address itself when it stays inside the folder (a relative path, or a place on the
    same page), else None. Refused: any scheme (http:, javascript:, data:, file:), an address that starts with /
    or //, one with a colon before its first /, and one with a backslash, a space, a quote or a control
    character."""
    if not address or _UNSAFE.search(address) or _SCHEME.match(address) or address.startswith("/"):
        return None
    if ":" in re.split(r"[/?#]", address, maxsplit=1)[0]:      # a colon before the first / could be read as a scheme
        return None
    if image and address.startswith("#"):
        return None
    return address


_ADDRESS = r"[^()\s]*(?:\([^()\s]*\)[^()\s]*)*"
_INLINE = re.compile(r"""
    (?P<code>(?P<ticks>`+)(?P<codetext>.+?)(?<!`)(?P=ticks)(?!`))
  | (?P<imgtag><img\ src="(?P<tsrc>[^"<>]*)"\ alt="(?P<talt>[^"<>]*)"(?:\ width="(?P<twidth>\d{1,5})")?>)
  | (?P<img>!\[(?P<alt>[^\[\]]*)\]\((?P<src>""" + _ADDRESS + r""")\))
  | (?P<link>\[(?P<label>(?:[^\[\]]|\[[^\[\]]*\])+)\]\((?P<url>""" + _ADDRESS + r""")\))
  | (?P<bold>\*\*(?P<btext>(?=\S).+?(?<=\S))\*\*)
  | (?P<ital>(?<![\w*])\*(?P<itext>(?=[^\s*])[^*]*?(?<=[^\s*]))\*(?![\w*]))
""", re.X | re.S)


def _refused(text, address):
    """A link or picture that is not made: its text, and the address beside it when that says more."""
    if not address or address == text:
        return f"<code>{escape(text)}</code>" if text else ""
    return f"{escape(text)} (<code>{escape(address)}</code>)" if text else f"<code>{escape(address)}</code>"


def inline(text, href=None, _depth=0, _in_link=False):
    """One run of text (no blocks) as HTML: code, pictures, links, bold and italic; the rest escaped."""
    href = href or local_address
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        kind = next(k for k in ("code", "imgtag", "img", "link", "bold", "ital") if m.group(k) is not None)
        if (kind == "link" and _in_link) or (kind in ("link", "bold", "ital") and _depth >= MAX_DEPTH):
            continue
        out.append(escape(text[pos:m.start()]))
        pos = m.end()
        if kind == "code":
            out.append(f"<code>{escape(m.group('codetext').strip() or m.group('codetext'))}</code>")
        elif kind in ("img", "imgtag"):
            src, alt = (m.group("src"), m.group("alt")) if kind == "img" else (m.group("tsrc"), m.group("talt"))
            if kind == "imgtag":
                src, alt = html.unescape(src), html.unescape(alt)
            to = href(src, image=True)
            if isinstance(to, Html):
                out.append(to)
            elif to:
                width = f' width="{int(m.group("twidth"))}"' if kind == "imgtag" and m.group("twidth") else ""
                out.append(f'<img src="{escape(to)}" alt="{escape(alt)}"{width} loading="lazy">')
            else:
                out.append(_refused(alt, src))
        elif kind == "link":
            to = href(m.group("url"), image=False)
            if isinstance(to, Html):
                out.append(to)
            elif to:
                label = inline(m.group("label"), href, _depth + 1, True)
                out.append(f'<a href="{escape(to)}">{label}</a>')
            else:
                out.append(_refused(m.group("label"), m.group("url")))
        elif kind == "bold":
            out.append(f"<strong>{inline(m.group('btext'), href, _depth + 1, _in_link)}</strong>")
        else:
            out.append(f"<em>{inline(m.group('itext'), href, _depth + 1, _in_link)}</em>")
    out.append(escape(text[pos:]))
    return "".join(out)


_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([\w+.\-]*)\s*$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$")
_QUOTE = re.compile(r"^ {0,3}> ?(.*)$")


def _blocks(lines):
    """The blocks of a text: ("code", lines) | ("heading", level, text) | ("list", items) | ("quote", lines) |
    ("para", lines), where an item is [indent, ordered, lines] and the lines of a quote are without their `>`."""
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = _FENCE.match(line)
        if m:
            fence, body = m.group(1), []
            i += 1
            while i < n and not re.match(r"^ {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*$",
                                         lines[i]):
                body.append(lines[i])
                i += 1
            i += 1                                   # the closing fence (or the end of the text)
            yield ("code", body)
            continue
        m = _HEADING.match(line)
        if m:
            yield ("heading", len(m.group(1)), m.group(2))
            i += 1
            continue
        if _QUOTE.match(line):
            body = []
            while i < n and _QUOTE.match(lines[i]):
                body.append(_QUOTE.match(lines[i]).group(1))
                i += 1
            yield ("quote", body)
            continue
        if _ITEM.match(line):
            items = []
            while i < n:
                m = _ITEM.match(lines[i])
                if m:
                    items.append([len(m.group(1).expandtabs(4)), m.group(2)[0].isdigit(), [m.group(3)]])
                elif not lines[i].strip():
                    # a blank line ends the list unless another item follows it
                    j = i
                    while j < n and not lines[j].strip():
                        j += 1
                    if j < n and _ITEM.match(lines[j]):
                        i = j
                        continue
                    break
                elif _FENCE.match(lines[i]) or _HEADING.match(lines[i]) or _QUOTE.match(lines[i]):
                    break
                else:
                    items[-1][2].append(lines[i].strip())    # the next line of the same item
                i += 1
            yield ("list", items)
            continue
        para = []
        while i < n and lines[i].strip() and not (_FENCE.match(lines[i]) or _HEADING.match(lines[i])
                                                  or _ITEM.match(lines[i]) or _QUOTE.match(lines[i])):
            para.append(lines[i].strip())
            i += 1
        yield ("para", para)


def _list_html(items, href):
    """Nested lists from items of [indent, ordered, lines]: a deeper indent opens a list inside the item above."""
    out, stack = [], []            # stack of (indent, tag)
    for indent, ordered, lines in items:
        tag = "ol" if ordered else "ul"
        while len(stack) > 1 and indent < stack[-1][0]:
            out.append(f"</li></{stack.pop()[1]}>")
        if not stack:
            out.append(f"<{tag}>")
            stack.append((indent, tag))
        elif indent >= stack[-1][0] + 2 and len(stack) < MAX_DEPTH:
            out.append(f"<{tag}>")                   # a list inside the item above, which stays open
            stack.append((indent, tag))
        elif stack[-1][1] != tag:                    # a numbered list after a bulleted one, at the same depth
            level = stack.pop()
            out.append(f"</li></{level[1]}><{tag}>")
            stack.append((level[0], tag))
        else:
            out.append("</li>")
        out.append("<li>" + inline("\n".join(lines), href))
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return "".join(out)


def to_html(text, href=None, heading_shift=0, _depth=0):
    """`text` (Markdown) as HTML.

    href            a function (address, image=False) that returns the address to write, None to make no link or
                    picture (the text and the address are shown instead), or an `Html` to put in its place. The
                    default is `local_address`. `cartoagent.pages.links.Links.for_text` gives the one the pages
                    use.
    heading_shift   added to the level of every heading (a note's `#` becomes <h2> with 1), never past <h6>."""
    href = href or local_address
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []
    for block in _blocks(lines):
        if block[0] == "code":
            out.append("<pre><code>" + escape("\n".join(block[1])) + "</code></pre>")
        elif block[0] == "heading":
            level = max(1, min(6, block[1] + int(heading_shift)))
            out.append(f"<h{level}>{inline(block[2], href)}</h{level}>")
        elif block[0] == "list":
            out.append(_list_html(block[1], href))
        elif block[0] == "quote":
            inner = "\n".join(block[1])
            body = to_html(inner, href, heading_shift, _depth + 1) if _depth < MAX_DEPTH \
                else "<p>" + escape(inner) + "</p>"
            out.append(f"<blockquote>\n{body}\n</blockquote>")
        else:
            out.append("<p>" + inline("\n".join(block[1]), href) + "</p>")
    return "\n".join(out)
