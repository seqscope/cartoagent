"""The small Markdown converter of the pages (cartoagent.pages.markdown).

  1. every form the cell helper and the notes of the kidney notebooks use converts (texts copied from
     runbooks/compare-models-kidney into tests/data/pages/kidney-markdown.json)
  2. the forms one by one: headings, lists (also nested and numbered), fenced blocks, code, bold, italic, links,
     pictures, and the <img ... width> form nb.show writes
  3. hostile text is escaped: tags, scripts, javascript: and other addresses that are not local, raw HTML
  4. quotes (>) stay quotes, also with other blocks inside
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from cartoagent.pages import markdown as M

DATA = Path(__file__).parent / "data" / "pages" / "kidney-markdown.json"
ALLOWED = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "li", "pre", "code", "strong", "em", "a", "img",
           "blockquote"}
ATTRS = {"a": {"href"}, "img": {"src", "alt", "width", "loading"}}


class Reader(HTMLParser):
    """What a browser would make of the HTML: tags, attributes, addresses, and the text outside code."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.open, self.addresses, self.text, self.code = [], [], [], [], []
        self.problems = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag not in ALLOWED:
            self.problems.append(f"tag <{tag}>")
        for k, v in attrs:
            if k not in ATTRS.get(tag, ()):
                self.problems.append(f"attribute {k} on <{tag}>")
            if k in ("href", "src"):
                self.addresses.append(v)
        if tag != "img":
            self.open.append(tag)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.problems.append(f"</{tag}> does not close the last open tag")

    def handle_data(self, data):
        (self.code if "code" in self.open else self.text).append(data)

    def handle_comment(self, data):
        self.problems.append("a comment")


def read(html):
    r = Reader()
    r.feed(html)
    r.close()
    assert not r.problems and not r.open, (r.problems, r.open, html[:400])
    return r


def texts():
    return json.loads(DATA.read_text(encoding="utf-8"))["texts"]


def test_the_copied_texts_cover_the_forms_in_use():
    forms = {f for t in texts() for f in t["forms"]}
    assert {"heading", "ul", "ol", "fence", "img", "link", "bold", "italic", "code", "warning", "number", "flow",
            "item"} <= forms
    assert {t["kind"] for t in texts()} == {"note", "output"}


@pytest.mark.parametrize("t", texts(), ids=lambda t: f"{Path(t['notebook']).stem}-{t['cell']}-{t['kind']}")
def test_every_form_of_the_kidney_notebooks_converts(t):
    html = M.to_html(t["text"])
    assert html == M.to_html(t["text"])                                   # the same bytes on a second writing
    r = read(html)
    outside = "".join(r.text)
    # nothing of the Markdown is left as typed outside code
    assert "](" not in outside and "**" not in outside and "```" not in outside and "![" not in outside, outside
    assert not re.search(r"(^|\n)#{1,6} ", outside) and not re.search(r"(^|\n)- ", outside)
    want = {"heading": "h1 h2 h3".split(), "ul": ["ul"], "ol": ["ol"], "fence": ["pre"], "img": ["img"],
            "link": ["a"], "bold": ["strong"], "italic": ["em"], "code": ["code"]}
    for form in t["forms"]:
        if form in want:
            assert set(want[form]) & set(r.tags), (form, html[:300])
    # every address is a local one, kept as written
    for a in r.addresses:
        assert M.local_address(a) == a and a in t["text"]
    # every word is still there (compare without the Markdown signs and the white space)
    import html as H
    plain = re.sub(r"[\s`*#\[\]()!-]", "", H.unescape(html))
    for word in re.findall(r"[A-Za-z0-9_]{4,}", re.sub(r"(?m)^```\w*$", "", t["text"]))[:200]:
        assert word in plain
    assert "/Users/" not in html and "/private/" not in html and "http" not in html.lower()


def test_headings_paragraphs_and_shift():
    html = M.to_html("# One\n\nfirst line\nsecond line\n\n## Two ##\n###### Six\n####### seven")
    assert html.split("\n")[0] == "<h1>One</h1>"
    assert "<p>first line\nsecond line</p>" in html
    assert "<h2>Two</h2>" in html and "<h6>Six</h6>" in html
    assert "<p>####### seven</p>" in html                                 # not a heading: shown as typed
    assert M.to_html("# One\n##### Five", heading_shift=2) == "<h3>One</h3>\n<h6>Five</h6>"
    assert M.to_html("") == "" and M.to_html("\n\n  \n") == ""


def test_lists():
    assert M.to_html("- a\n- b") == "<ul><li>a</li><li>b</li></ul>"
    assert M.to_html("1. a\n2. b") == "<ol><li>a</li><li>b</li></ol>"
    assert M.to_html("* a\n  wrapped\n\n* b") == "<ul><li>a\nwrapped</li><li>b</li></ul>"
    nested = M.to_html("- a\n  - a1\n  - a2\n- b\n    1. b1\n- c")
    assert nested == "<ul><li>a<ul><li>a1</li><li>a2</li></ul></li><li>b<ol><li>b1</li></ol></li><li>c</li></ul>"
    read(nested)
    assert M.to_html("- a\n\ntext") == "<ul><li>a</li></ul>\n<p>text</p>"
    assert M.to_html("- a\n1. b") == "<ul><li>a</li></ul><ol><li>b</li></ol>"
    assert M.to_html("-not a list") == "<p>-not a list</p>"
    deep = "\n".join("  " * i + "- x" for i in range(40))                 # depth has a limit; nothing breaks
    read(M.to_html(deep))


def test_fenced_blocks_keep_their_text():
    html = M.to_html("before\n```text\n# not a heading\n- not a list <b>\n  **kept**\n```\nafter")
    assert "<pre><code># not a heading\n- not a list &lt;b&gt;\n  **kept**</code></pre>" in html
    assert html.startswith("<p>before</p>") and html.endswith("<p>after</p>")
    # a block that is never closed runs to the end
    assert M.to_html("```\na\n\nb") == "<pre><code>a\n\nb</code></pre>"
    assert M.to_html("~~~\n```\n~~~") == "<pre><code>```</code></pre>"


def test_code_bold_italic():
    assert M.inline("`a*b*c` and **bold `x`** and *it*") == \
        "<code>a*b*c</code> and <strong>bold <code>x</code></strong> and <em>it</em>"
    assert M.inline("``a ` b``") == "<code>a ` b</code>"
    assert M.inline("2 * 3 * 4 and a*b*c and file_name_x") == "2 * 3 * 4 and a*b*c and file_name_x"
    assert M.inline("`glom_t48` = **0.773**  (x.tsv, row 2, f1)") == \
        "<code>glom_t48</code> = <strong>0.773</strong>  (x.tsv, row 2, f1)"
    assert M.inline("**not closed") == "**not closed"


def test_links_and_pictures():
    assert M.inline("[results/a.tsv](../results/a.tsv), [b](b_(1).png)") == \
        '<a href="../results/a.tsv">results/a.tsv</a>, <a href="b_(1).png">b</a>'
    assert M.inline("![a.png](../results/a.png)") == '<img src="../results/a.png" alt="a.png" loading="lazy">'
    assert M.inline("[**bold** `c`](x.html#made-results/a.b.png)") == \
        '<a href="x.html#made-results/a.b.png"><strong>bold</strong> <code>c</code></a>'
    assert M.inline("[top](#notebooks)") == '<a href="#notebooks">top</a>'
    # the form nb.show writes when a width is given, and only that form
    assert M.inline('<img src="../results/a.png" alt="a.png" width="480">') == \
        '<img src="../results/a.png" alt="a.png" width="480" loading="lazy">'
    assert M.inline('<img src="../results/a.png" alt="a.png">') == \
        '<img src="../results/a.png" alt="a.png" loading="lazy">'
    assert "<img" not in M.inline('<img src="a.png" alt="a" width="480" onerror="x()">')
    assert "<img" not in M.inline('<img alt="a" src="a.png">')


def test_href_function_decides():
    def href(address, image=False):
        if address.endswith(".ipynb"):
            return address[:-6] + ".html"
        if "cache/" in address:
            return M.Html("<code>cache/x.png</code> (not kept in git)")
        return None

    assert M.inline("[n](a.ipynb)", href) == '<a href="a.html">n</a>'
    assert M.inline("![p](../cache/x.png)", href) == "<code>cache/x.png</code> (not kept in git)"
    assert M.inline("[t](other.txt) ![p](q.png)", href) == "t (<code>other.txt</code>) p (<code>q.png</code>)"


HOSTILE = [
    "<script>alert(1)</script>",
    "text <b onclick=\"x()\">bold</b> <iframe src=\"https://example.org\"></iframe>",
    "[click](javascript:alert(1))",
    "[click](JaVaScRiPt:alert(1))",
    "[click](data:text/html;base64,PHNjcmlwdD4=)",
    "[click](vbscript:x) [f](file:///etc/passwd) [m](mailto:a@b.c)",
    "[out](https://example.org/x) ![pic](http://example.org/p.png) [net](//example.org/x)",
    "[root](/etc/passwd) [back](..\\..\\x) ![p](/abs.png)",
    '[q](x"onmouseover="alert(1)) [r](x\'y) [s](a`b)',
    '![a"onerror="alert(1)](p.png)',
    '<img src="javascript:alert(1)" alt="a" width="10">',
    '<img src="p.png" alt="a" width="10"><script>x</script>',
    '<img src="x&quot; onerror=&quot;alert(1)" alt="a" width="10">',
    "# <img src=x onerror=alert(1)>\n- <svg onload=alert(1)>\n1. </li></ol><script>x</script>",
    "```\n</code></pre><script>alert(1)</script>\n```",
    "`</code><script>alert(1)</script>`",
    "**<script>x</script>** *<u>i</u>*",
    "[<script>x</script>](a.html)",
    "<!-- a comment --> <style>body{display:none}</style> &lt;already&gt; &amp;",
    "<a href=\"javascript:alert(1)\">x</a>",
    "[x](java\tscript:alert(1)) [y](java\nscript:alert(1))",
    "[z](&#106;avascript:alert(1)) [w](%6Aavascript:x)",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_text_is_escaped(text):
    html = M.to_html(text)
    r = read(html)                                    # only the tags and attributes of the converter
    assert "script" not in r.tags and "iframe" not in r.tags
    for a in r.addresses:                             # an address that is used is a local one
        assert M.local_address(a) == a, a
        assert ":" not in re.split(r"[/?#]", a)[0], a
        assert not re.match(r"(?i)\s*(javascript|data|vbscript|file|https?|mailto):", a)
        assert not a.startswith("/") and "\\" not in a
    lowered = html.lower()
    assert "<script" not in lowered and "<iframe" not in lowered and "<style" not in lowered
    assert "<svg" not in lowered and "<b " not in lowered and "<!--" not in lowered
    assert not re.search(r"<[^>]*\son\w+\s*=", html)  # no event attribute inside any tag
    # what was typed is still there to read
    import html as H
    shown = H.unescape(html).lower()
    for word in re.findall(r"[a-z]{5,}", text.lower())[:6]:
        assert word in shown or word == "width"       # the name of an attribute of a refused <img>


def test_an_address_written_with_entities_or_percent_signs_makes_no_script_link():
    # as written this is the file "&" and a place "#106;avascript:..." on it; the & is escaped once more, so a
    # browser never reads an entity there
    assert M.inline("[z](&#106;avascript:alert(1))") == '<a href="&amp;#106;avascript:alert(1)">z</a>'
    assert "<a" not in M.inline("[z](a:b/c)")                             # a colon before the first / is refused
    assert M.inline("[w](%6Aavascript%3Ax)") == '<a href="%6Aavascript%3Ax">w</a>'   # a file name, nothing more


def test_local_address():
    ok = ["a.html", "../results/a.png", "x/y.html#made-results/a.b.png", "#top", "a%20b.png", "?x=1"]
    for a in ok:
        assert M.local_address(a) == a
    for a in ["", "http://x", "HTTPS://x", "javascript:x", "data:x", "file:///x", "//x", "/x", "a b", "a\\b",
              'a"b', "a<b", "x:y", "mailto:a@b", "a:b/c", "%6A:x"]:
        assert M.local_address(a) is None, a
    assert M.local_address("#top", image=True) is None


def test_long_text_is_quick():
    import time
    text = ("- warning: `x` **draft** [a](../results/a.tsv) *it* text " * 40 + "\n") * 60    # about 140 kB
    start = time.perf_counter()
    read(M.to_html(text + "**" * 2000 + "[" * 2000 + "`" * 999))
    assert time.perf_counter() - start < 5


def test_a_quote_stays_a_quote_and_holds_other_blocks():
    html = M.to_html("Before.\n> Use **this**:\n>\n> - one\n> - two\n>> inner <b>\nAfter.")
    assert html == ("<p>Before.</p>\n<blockquote>\n<p>Use <strong>this</strong>:</p>\n<ul><li>one</li><li>two</li>"
                    "</ul>\n<blockquote>\n<p>inner &lt;b&gt;</p>\n</blockquote>\n</blockquote>\n<p>After.</p>")
    deep = M.to_html(">" * 20 + " x")
    assert deep.count("<blockquote>") == M.MAX_DEPTH + 1 and "&gt;" in deep
