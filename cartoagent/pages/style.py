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

The colours, the fonts and the theme button are those of the Report page (cartoagent/report/assets/tokens.css
and theme.js, used by both), so the pages look like one set and share the reader's choice of theme.
Nothing is loaded from the internet: no font, no script library, no picture, and every script is inline. A page
is complete with scripts turned off: the copy control and the theme button then stay hidden, the line is
selected by hand and the page follows the system's light or dark setting.
"""
import html as _html
import posixpath
import re
from pathlib import Path

from cartoagent.pages import FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE
from cartoagent.pages.links import rel_href
from cartoagent.pages.markdown import Html, escape

__all__ = ["page", "top_bar", "copy_control", "copy_text", "copy_other", "foot", "masked", "index_command", "sized",
           "image_size", "CSS", "SCRIPT", "THEME_SCRIPT", "THEME_BUTTON", "BAR", "BAR_END"]

# The end of the top bar, as a fixed mark in the text of every page. The docs site puts its own link there on
# its copy of a page (docs/hooks/generated_pages.py); a browser shows nothing for it.
BAR_END = "<!--cartoagent:bar-end-->"
# (key, words, file relative to the Runbook, place on that file)
BAR = (("front", "Front page", FRONT_PAGE, None),
       ("prompt", "Prompt", PROMPT_PAGE, None),
       ("report", "Report", REPORT_PAGE, None))

# The colours, the fonts, the theme button and the status tags are those of the Report page: one file
# (cartoagent/report/assets/tokens.css) is put in front of the style of every page, and one script
# (assets/theme.js) stands in the head of every page.
_ASSETS = Path(__file__).resolve().parent.parent / "report" / "assets"
TOKENS = (_ASSETS / "tokens.css").read_text(encoding="utf-8").strip()
THEME_SCRIPT = (_ASSETS / "theme.js").read_text(encoding="utf-8").strip()
# hidden until the script runs (it needs it); its word names the theme a click switches to
THEME_BUTTON = ('<button class="theme-btn" id="theme-btn" type="button" hidden title="Switch between the light and '
                'the dark theme"><span class="dot" aria-hidden="true"></span><span class="w">Dark</span></button>')

CSS = TOKENS + "\n" + """
* { box-sizing: border-box; }
/* the top bar is sticky, so a place a link points at must stop below it (the bar is one row of three or four
   short links, also on a phone) */
html { scroll-padding-top: 4rem; }
html { -webkit-text-size-adjust: 100%; }
/* reading text is serif at 18px; labels, controls and commands are sans or mono; nothing is under 14px; a line
   of prose is held to about 70 characters */
body { margin: 0; background: var(--bg); color: var(--text); font: 18px/1.62 var(--serif);
  text-rendering: optimizeLegibility; -webkit-font-smoothing: antialiased; }
a { color: inherit; text-decoration-color: var(--accent); text-underline-offset: 3px; }
a:hover { color: var(--accent); }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; border-radius: 3px; }
code, pre { font-family: var(--mono); font-size: max(14px, .86em); }
code { background: var(--code-bg); padding: .08em .32em; border-radius: 4px; overflow-wrap: anywhere; }
pre { background: var(--code-bg); border: 1px solid var(--border); border-radius: 6px; padding: .6rem .8rem;
  overflow-x: auto; }
pre code { background: none; padding: 0; overflow-wrap: normal; }
h1, h2, h3 { font-family: var(--serif); font-weight: 700; line-height: 1.14; letter-spacing: -.012em;
  text-wrap: balance; margin: 0; }
h1 { font-size: clamp(32px, 4vw, 52px); line-height: 1.07; letter-spacing: -.02em; max-width: 20em;
  margin-top: 44px; }
h2 { font-size: clamp(26px, 2.7vw, 34px); border-top: 2px solid var(--rule-strong); padding-top: 16px;
  margin: 68px 0 22px; }
h3 { font-size: 22px; line-height: 1.25; margin: 1.3rem 0 .5rem; }
h4, h5, h6 { font: 600 16px/1.3 var(--sans); margin: 1.1rem 0 .3rem; }
p { margin: 0 0 .8em; }
ul, ol { margin: .4rem 0 .9rem; padding-left: 1.3rem; }
li { margin: 0 0 .3em; }
main p, main li, main blockquote, main h3, main h4 { max-width: 36em; }
img { max-width: 100%; height: auto; }
main img { background: var(--card); border: 1px solid var(--plate-edge); border-radius: 6px; padding: 10px;
  box-shadow: var(--shadow); }
table { border-collapse: collapse; font: 400 15px/1.45 var(--sans); }
th, td { text-align: left; vertical-align: top; padding: .4rem 1rem .4rem 0; border-bottom: 1px solid var(--border); }
th { color: var(--muted); font-weight: 600; font-size: 14px; }
details > summary { cursor: pointer; color: var(--muted); font-family: var(--sans); font-size: 16px; }
.topbar { position: sticky; top: 0; z-index: 20; background: color-mix(in srgb, var(--bg) 92%, transparent);
  -webkit-backdrop-filter: blur(10px); backdrop-filter: blur(10px); border-bottom: 1px solid var(--border); }
.topbar-in { max-width: calc(var(--page) + 2 * var(--pad)); margin: 0 auto; padding: 0 var(--pad); display: flex;
  flex-wrap: wrap; gap: 0 4px; align-items: center; min-height: 52px; }
.topbar a { font: 500 14px/1 var(--sans); color: var(--muted); text-decoration: none; padding: 19px 10px 17px;
  border-bottom: 2px solid transparent; }
.topbar .theme-btn + a, .topbar .theme-btn + .off { padding-left: 0; }
.topbar a, .topbar .off { white-space: nowrap; }
.topbar a:hover { color: var(--text); }
.topbar a[aria-current="page"] { color: var(--text); font-weight: 600; border-bottom-color: var(--accent); }
.topbar .off { font: 500 14px/1 var(--sans); color: var(--faint); padding: 19px 10px 17px; }
.topbar .theme-btn { order: 99; margin-left: auto; }
main { max-width: calc(var(--page) + 2 * var(--pad)); margin: 0 auto; padding: 0 var(--pad) 72px; }
.muted, .why { color: var(--muted); }
.why { font-size: .9em; }
.copy { display: inline-flex; flex-wrap: wrap; align-items: center; gap: .4rem; max-width: 100%; }
.copyline { -webkit-user-select: all; user-select: all; padding: .25em .55em; border: 1px solid var(--border);
  font-size: 14px; }
.copybtn { font: 600 14px/1.2 var(--sans); color: var(--text); background: var(--bg);
  border: 1px solid var(--muted); border-radius: 6px; padding: 4px 10px; cursor: pointer; }
.copybtn:hover { border-color: var(--accent); color: var(--accent); }
.copysaid { color: var(--muted); font: 400 14px/1.2 var(--sans); }
blockquote { margin: .8rem 0; padding: .7rem 1.1rem; border-left: 3px solid var(--accent); color: var(--text);
  background: var(--surface-2); border-radius: 0 6px 6px 0; }
blockquote > :last-child { margin-bottom: 0; }
:target { background: var(--hl); outline: 6px solid var(--hl); border-radius: 2px; }
.foot { width: calc(100% - 2 * var(--pad)); max-width: var(--page); margin: 0 auto; padding: 18px 0 40px;
  border-top: 1px solid var(--border); color: var(--muted); font: 400 14px/1.6 var(--sans); }
@media (max-width: 720px) { body { font-size: 17px; } h2 { margin-top: 48px; }
  .theme-btn .w { display: none; } .theme-btn { padding: 8px 10px; } }
@media print { .topbar { position: static; } .copybtn { display: none; } body { font-size: 11pt; } }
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


def top_bar(page_rel, current=None, report=True):
    """The bar at the top of every page. `current`: 'front' | 'prompt' | 'report', the entry that is this page.
    `report`: False while the Runbook has no Report page; the word "Report" is then no link (a link is written
    only when its target exists; `cartoagent report export` writes the pages again)."""
    # the theme button is written first and shown last (the style orders it), so that the bar still ends with
    # its links and the mark BAR_END
    out = [f'<nav class="topbar"><div class="topbar-in">{THEME_BUTTON}']
    for key, words, file, anchor in BAR:
        if key == "report" and not report:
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


def page(title, body, page_rel, runbook, current=None, root=None, foot_more=None, report=None):
    """One whole page as text.

    title      the title of the page (plain text)
    body       the HTML inside <main> (already safe: made with markdown.to_html, links.Links.link, escape)
    page_rel   the file of the page, relative to the Runbook ('index.html', 'prompt.html')
    runbook    the name of the Runbook, for the lines that write the pages again
    current    the entry of the top bar that is this page
    root       the Runbook folder; when given, the paths of this computer are taken out of the text, and the
               top bar links the Report only when its page is there (summary/results/report.html)
    foot_more  one more sentence for the foot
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
        f"<script>\n{THEME_SCRIPT}\n</script>",
        f"<style>\n{CSS}\n</style>",
        "</head>",
        "<body>",
        top_bar(page_rel, current, report=has_report),
        "<main>",
        str(body),
        "</main>",
        foot(runbook, foot_more),
        f"<script>\n{SCRIPT}\n</script>",
        "</body>",
        "</html>",
        ""])
    return masked(text, root) if root is not None else text
