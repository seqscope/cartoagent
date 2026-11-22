"""What every page of a Runbook shares: the style, the top bar, the copy control and the foot.

    page(title, body, page_rel, runbook)    one whole page as text
    top_bar(page_rel)                       Front page · Prompt · Report
    copy_control(line)                      a line to copy (a command, a path) with its "copy" control
    copy_text(text, words)                  a control that copies a longer text which the page shows elsewhere
    copy_other(shown, text)                 a sentence with a control that copies a longer form of it
    foot(runbook)                           the last line: written by cartoagent, do not edit, how to refresh
    masked(text, root)                      `text` without the paths of this computer
    sized(html, page_rel, root)             `html` with the width and height of each picture written on it
    image_size(path)                        (width, height) of a picture file

The colours are those of the Report page (cartoagent/report/assets/report.css), so the pages look like one set.
Nothing is loaded from the internet: no font, no script library, no picture, and every script is inline. A page
is complete with scripts turned off: the copy control then stays hidden and the line is selected by hand.
"""
import html as _html
import posixpath
import re

from cartoagent.pages import DRAFT_PAGE, FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE
from cartoagent.pages.links import rel_href
from cartoagent.pages.markdown import Html, escape

__all__ = ["page", "top_bar", "copy_control", "copy_text", "copy_other", "foot", "masked", "index_command", "sized",
           "image_size", "CSS", "SCRIPT", "BAR", "BAR_END"]

# The end of the top bar, as a fixed mark in the text of every page. The docs site puts its own link there on
# its copy of a page (docs/hooks/generated_pages.py); a browser shows nothing for it.
BAR_END = "<!--cartoagent:bar-end-->"
# (key, words, file relative to the Runbook, place on that file)
BAR = (("front", "Front page", FRONT_PAGE, None),
       ("prompt", "Prompt", PROMPT_PAGE, None),
       ("report", "Report", REPORT_PAGE, None))

CSS = """
:root {
  --bg: #fbfaf8; --surface: #ffffff; --surface-2: #f3f1ed; --border: #dedad3;
  --text: #1d1c1a; --muted: #5f5b54; --faint: #8a857c;
  --accent: #2856b8; --accent-soft: #e6ecfa; --hl: #fff3b0;
  --ok: #1e7a3c; --ok-bg: #e2f3e7; --warn: #8a5a00; --warn-bg: #fbefd2;
  --bad: #b3261e; --bad-bg: #fbe3e1; --open: #4a5568; --open-bg: #e9ecf1;
  --code-bg: #f4f2ee;
  --font: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #151514; --surface: #1d1d1b; --surface-2: #262624; --border: #3a3936;
    --text: #ecebe7; --muted: #b0aca3; --faint: #858178;
    --accent: #8fb0ff; --accent-soft: #24304d; --hl: #5a4b0e;
    --ok: #7fd49a; --ok-bg: #173323; --warn: #f0c46a; --warn-bg: #3a2e12;
    --bad: #ff9b92; --bad-bg: #3d1a17; --open: #b9c2d0; --open-bg: #2a2f38;
    --code-bg: #232321; color-scheme: dark;
  }
}
* { box-sizing: border-box; }
/* the top bar is sticky, so a place a link points at must stop below it (the bar is one row of three or four
   short links, also on a phone) */
html { scroll-padding-top: 4rem; }
body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.55 var(--font);
  -webkit-font-smoothing: antialiased; }
a { color: var(--accent); }
code, pre { font-family: var(--mono); font-size: .88em; }
code { background: var(--code-bg); padding: .05em .3em; border-radius: 4px; overflow-wrap: anywhere; }
pre { background: var(--code-bg); border: 1px solid var(--border); border-radius: 8px; padding: .6rem .8rem;
  overflow-x: auto; }
pre code { background: none; padding: 0; overflow-wrap: normal; }
h1, h2, h3, h4 { line-height: 1.25; margin: 1.4rem 0 .5rem; }
h1 { font-size: 1.7rem; margin-top: .6rem; }
h2 { font-size: 1.3rem; }
h3 { font-size: 1.08rem; }
h4, h5, h6 { font-size: .95rem; margin: 1rem 0 .3rem; }
p { margin: .5rem 0; }
ul, ol { margin: .4rem 0; padding-left: 1.4rem; }
img { max-width: 100%; height: auto; }
table { border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; padding: .3rem .7rem .3rem 0; border-bottom: 1px solid var(--border); }
th { color: var(--muted); font-weight: 600; font-size: .85rem; }
details > summary { cursor: pointer; color: var(--muted); }
.topbar { position: sticky; top: 0; z-index: 20; background: var(--bg); border-bottom: 1px solid var(--border); }
.topbar-in { max-width: 1100px; margin: 0 auto; padding: .45rem 16px; display: flex; flex-wrap: wrap;
  gap: .1rem .3rem; align-items: center; }
.topbar a { color: var(--muted); text-decoration: none; padding: .25rem .55rem; border-radius: 6px;
  font-size: .92rem; }
.topbar a, .topbar .off { white-space: nowrap; }
.topbar a:hover { background: var(--surface-2); color: var(--text); }
.topbar a[aria-current="page"] { color: var(--text); font-weight: 650; background: var(--surface-2); }
.topbar .off { color: var(--faint); padding: .25rem .55rem; font-size: .92rem; }
main { max-width: 1100px; margin: 0 auto; padding: 8px 16px 32px; }
.muted, .why { color: var(--muted); }
.why { font-size: .9em; }
.copy { display: inline-flex; flex-wrap: wrap; align-items: center; gap: .4rem; max-width: 100%; }
.copyline { -webkit-user-select: all; user-select: all; padding: .2em .5em; border: 1px solid var(--border); }
.copybtn { font: inherit; font-size: .8rem; color: var(--text); background: var(--surface);
  border: 1px solid var(--border); border-radius: 6px; padding: .1rem .5rem; cursor: pointer; }
.copybtn:hover { background: var(--surface-2); }
.copysaid { color: var(--muted); font-size: .8rem; }
blockquote { margin: .6rem 0; padding: .1rem 1rem; border-left: 4px solid var(--border); color: var(--text);
  background: var(--surface); border-radius: 0 8px 8px 0; }
:target { background: var(--hl); outline: 6px solid var(--hl); border-radius: 2px; }
.foot { max-width: 1100px; margin: 0 auto; padding: 12px 16px 28px; border-top: 1px solid var(--border);
  color: var(--muted); font-size: .88rem; }
@media print { .topbar { position: static; } .copybtn { display: none; } }
""".strip()

# The copy control tries the browser's own way, then the older way, and says so when neither works; the line
# itself is always selected by one click (the style above), with or without scripts. The second part opens a
# closed section that holds the place a link points at; the place is looked up by its id as written, because an
# id may hold `/` and `.`. A picture that arrives late pushes the page down, so the page goes to the place again
# when the page and each picture have loaded, until the reader scrolls, clicks or types. (Pictures also carry
# their width and height, so with scripts turned off the page is laid out before they arrive.)
SCRIPT = """
(function () {
  function say(btn, words) {
    var s = btn.nextElementSibling;
    if (s && s.className === 'copysaid') { s.textContent = words; }
  }
  function oldWay(line) {
    try {
      var r = document.createRange(); r.selectNodeContents(line);
      var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      return document.execCommand('copy');
    } catch (e) { return false; }
  }
  function copy(btn) {
    var line = btn.parentNode.querySelector('.copyline');
    var text = line.textContent;
    function second() {
      if (line.hidden) { say(btn, 'select the text on the page and copy it by hand'); return; }
      say(btn, oldWay(line) ? 'copied' : 'select the line and copy it by hand');
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { say(btn, 'copied'); }, second);
    } else { second(); }
  }
  var btns = document.querySelectorAll('.copybtn');
  for (var i = 0; i < btns.length; i++) {
    btns[i].hidden = false;
    btns[i].addEventListener('click', function (ev) { copy(ev.currentTarget); });
  }
  var place = null, moved = false;
  function again() { if (place && !moved) { place.scrollIntoView(); } }
  function show() {
    var id = '';
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { id = location.hash.slice(1); }
    var el = id ? document.getElementById(id) : null;
    place = el; moved = false;
    if (!el) { return; }
    for (var p = el; p; p = p.parentElement) { if (p.tagName === 'DETAILS') { p.open = true; } }
    el.scrollIntoView();
  }
  function byHand() { moved = true; }
  var hands = ['wheel', 'touchstart', 'keydown', 'mousedown'];
  for (var h = 0; h < hands.length; h++) { window.addEventListener(hands[h], byHand, true); }
  window.addEventListener('hashchange', show);
  window.addEventListener('load', again);
  document.addEventListener('load', function (ev) {
    if (ev.target && ev.target.tagName === 'IMG') { again(); }
  }, true);
  show();
})();
""".strip()

def masked(text, root):
    """`text` without the absolute paths of this computer (tools.mask_machine_paths; a path inside the Runbook
    folder `root` becomes relative to it). Every page passes through it before it is written."""
    from cartoagent import tools
    return tools.mask_machine_paths(text, root)


def index_command(runbook):
    """The line that writes the pages again."""
    return f"cartoagent runbook index {runbook}"


def image_size(path):
    """(width, height) in pixels of a PNG, GIF or JPEG file, read from its first bytes with the standard library;
    any other picture through Pillow when it is installed. None when the file is not there or cannot be read."""
    import struct
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
            elif head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
            elif head[:2] == b"\xff\xd8":
                fh.seek(2)
                w = h = 0
                while True:
                    mark = fh.read(4)
                    if len(mark) < 4 or mark[0] != 0xFF:
                        return None
                    size = struct.unpack(">H", mark[2:4])[0]
                    if 0xC0 <= mark[1] <= 0xCF and mark[1] not in (0xC4, 0xC8, 0xCC):
                        h, w = struct.unpack(">HH", fh.read(5)[1:5])
                        break
                    fh.seek(size - 2, 1)
            else:
                try:
                    from PIL import Image
                    with Image.open(path) as im:
                        w, h = im.size
                except Exception:                           # noqa: BLE001  (no Pillow, or not a picture)
                    return None
    except (OSError, ValueError, struct.error):
        return None
    return (int(w), int(h)) if w > 0 and h > 0 else None


_IMG = re.compile(r'<img src="([^"<>]*)" alt="([^"<>]*)"(?: width="(\d{1,5})")? loading="lazy">')


def sized(html, page_rel, root):
    """`html` with the width and the height written on every picture `markdown` made (`<img src alt [width]
    loading>`), read from the picture file in the Runbook folder `root`, so that the browser knows how much room
    a picture takes before it has loaded and a link to a place further down lands on that place. A picture
    shown at a chosen width keeps that width; its height follows from the shape of the file. A picture whose
    file is not there, or whose size cannot be read, is left as it is."""
    import os
    from urllib.parse import unquote
    folder = posixpath.dirname(str(page_rel))

    def one(m):
        src = unquote(_html.unescape(m.group(1)).partition("#")[0].partition("?")[0])
        rel = posixpath.normpath(posixpath.join(folder, src))
        if rel.startswith(("../", "/")) or rel == "..":
            return m.group(0)
        size = image_size(os.path.join(str(root), rel))
        if size is None:
            return m.group(0)
        w, h = size
        if m.group(3):
            shown = int(m.group(3))
            w, h = shown, max(1, round(h * shown / w))
        return f'<img src="{m.group(1)}" alt="{m.group(2)}" width="{w}" height="{h}" loading="lazy">'

    return Html(_IMG.sub(one, str(html)))


NO_REPORT = "The Report is not written yet"
DRAFT_WORDS = "Draft report"


def top_bar(page_rel, current=None, report=True, draft=False):
    """The bar at the top of every page. `current`: 'front' | 'prompt' | 'report', the entry that is this page.
    `report`: False while the Runbook has no Report page; the word "Report" is then no link (a link is written
    only when its target exists; `cartoagent report export` writes the pages again). `draft`: True on a page
    that shows the findings of the Draft report; the last entry is then "Draft report" and links that page, so
    that the reader lands on the numbers the page quotes."""
    out = ['<nav class="topbar"><div class="topbar-in">']
    for key, words, file, anchor in BAR:
        if key == "report" and draft:
            words, file = DRAFT_WORDS, DRAFT_PAGE
        elif key == "report" and not report:
            out.append(f'<span class="off" title="{escape(NO_REPORT)}">{escape(words)}</span>')
            continue
        here = ' aria-current="page"' if key == current else ""
        out.append(f'<a href="{escape(rel_href(page_rel, file, anchor))}"{here}>{escape(words)}</a>')
    out.append(f"{BAR_END}</div></nav>")
    return Html("".join(out))


def copy_control(line, block=False):
    """A line for the reader to copy (a command, a path), with a "copy" control. One click on the line selects
    all of it, also with scripts turned off; the control appears only when scripts run. `block`: on a line of
    its own."""
    tag = "div" if block else "span"
    return Html(f'<{tag} class="copy"><code class="copyline">{escape(line)}</code>'
                '<button type="button" class="copybtn" hidden>copy</button>'
                f'<span class="copysaid" aria-live="polite"></span></{tag}>')


def copy_text(text, words="copy"):
    """A control that copies `text`, for a text the page already shows in another form (the prompt, shown as
    laid-out paragraphs and copied as plain text). The text is kept in a hidden element, so the control works
    in a page opened by double-click; with scripts turned off the control stays hidden and the reader selects
    the text on the page."""
    return Html('<div class="copy"><button type="button" class="copybtn" hidden>'
                f'{escape(words)}</button><span class="copysaid" aria-live="polite"></span>'
                f'<pre class="copyline" hidden>{escape(text)}</pre></div>')


def copy_other(shown, text):
    """A sentence the page shows (`shown`, HTML) with a "copy" control that copies `text`, a longer form of it
    kept in a hidden element. With scripts turned off the control stays hidden."""
    return Html(f'<span class="copy"><span class="copyshown">{shown}</span>'
                '<button type="button" class="copybtn" hidden>copy</button>'
                '<span class="copysaid" aria-live="polite"></span>'
                f'<span class="copyline" hidden>{escape(text)}</span></span>')


def foot(runbook, more=None):
    """The last line of a page. `more`: one more sentence (plain text)."""
    extra = f" {escape(more)}" if more else ""
    return Html('<footer class="foot">cartoagent wrote this page and writes it again whenever one of its commands '
                f"changes the Runbook, so an edit here would be lost.{extra} To write it again now, type: "
                f"{copy_control(index_command(runbook))}</footer>")


def _comment(runbook):
    words = (f"Written by cartoagent ({index_command(runbook)}). Do not edit: this page is written again after "
             "cartoagent commands run. To change what it shows, change the Runbook and run that command.")
    return "<!-- " + words.replace("--", "- -").replace(">", "") + " -->"


def page(title, body, page_rel, runbook, current=None, root=None, foot_more=None, draft=False, report=None):
    """One whole page as text.

    title      the title of the page (plain text)
    body       the HTML inside <main> (already safe: made with markdown.to_html, links.Links.link, escape)
    page_rel   the file of the page, relative to the Runbook ('index.html', 'prompt.html')
    runbook    the name of the Runbook, for the lines that write the pages again
    current    the entry of the top bar that is this page
    root       the Runbook folder; when given, the paths of this computer are taken out of the text, and the
               top bar links the Report only when its page is there (summary/results/report.html)
    foot_more  one more sentence for the foot
    draft      True when the page shows the findings of the Draft report: the top bar then links the Draft
               report in place of the Report
    report     False when the page at summary/results/report.html is not the Report (`cartoagent report export`
               did not write it): the top bar then names the Report without a link, as before the first export

    The text has no date and no time; the same arguments give the same bytes."""
    import os
    has_report = report is not False and (root is None or os.path.isfile(os.path.join(str(root), REPORT_PAGE)))
    text = "\n".join([
        _comment(runbook),
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(title)}</title>",
        f"<style>\n{CSS}\n</style>",
        "</head>",
        "<body>",
        top_bar(page_rel, current, report=has_report, draft=draft),
        "<main>",
        str(body),
        "</main>",
        foot(runbook, foot_more),
        f"<script>\n{SCRIPT}\n</script>",
        "</body>",
        "</html>",
        ""])
    return masked(text, root) if root is not None else text
