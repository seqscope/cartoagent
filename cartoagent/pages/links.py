"""Links between the files of one Runbook, as the pages write them.

This is the one place that decides whether a local link is made and how it is written:

    Links(root).decide(file)             linked or not, and why not
    Links(root).link(page, file, text)   the HTML: a link, or the plain path with its reason
    Links(root).for_text(page)           the same decision for the links and pictures of a note (markdown.to_html)
    rel_href(page, file, anchor)         the relative address from one page to a file

The rule: a link is made when the Runbook's tracking rules keep the file, and never because the file happens to
be on this disk. Not linked, and printed as a plain path with the reason: the working folders (cache/, backups/,
the results/ at the top of an earlier-layout Runbook), the results of a common group left out because they are
large, and the files named under `untracked:` in runbook.yaml. So the same commit gives the same page on every
computer. A file that should be there and is not is a matter for `cartoagent notebook status`, not for a page.

All paths are text with `/`, relative to the Runbook folder. All addresses written are relative and stay inside
the Runbook. A page for the browser never links to an .ipynb file: `for_text` prints such a link as the plain
path of the notebook (a browser shows a notebook file as raw text; it is opened in JupyterLab).
"""
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from cartoagent.pages.markdown import Html, escape, local_address

__all__ = ["Links", "Decision", "rel_href", "normal"]

TRACKED, WORKING, LARGE, UNTRACKED, OUTSIDE = "tracked", "working", "large", "untracked", "outside"
WHY = {
    WORKING: "not kept in git; a working file of this computer",
    LARGE: "not kept in git; the results of this group are large",
    UNTRACKED: "not kept in git; listed under untracked: in runbook.yaml",
    OUTSIDE: "not part of this Runbook",
}
_GROUP_RESULTS = re.compile(r"^/(common/[^/*?]+/results/)$")


def normal(path):
    """A path relative to the Runbook in its one written form ('a/./b/../c' -> 'a/c'), or None when it is
    absolute or leaves the Runbook."""
    s = Path(path).as_posix() if isinstance(path, Path) else str(path).replace("\\", "/")
    if not s or s.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", s):
        return None
    n = posixpath.normpath(s)
    if n == ".." or n.startswith("../"):
        return None
    return "" if n == "." else n


def rel_href(page, target, anchor=None):
    """The relative address from `page` to `target` (both relative to the Runbook), with `#anchor` when given:
    ('summary/results/report.html', 'index.html') -> '../../index.html'."""
    page, target = normal(page), normal(target)
    if page is None or target is None:
        raise ValueError("a link is written between two files inside the Runbook")
    if target == page and anchor:
        return "#" + quote(str(anchor), safe="/")
    to = posixpath.relpath(target or ".", posixpath.dirname(page) or ".")
    return quote(to, safe="/") + ("#" + quote(str(anchor), safe="/") if anchor else "")


def _split(address):
    """(path, anchor) of an address, both without their percent signs; the part after `?` is dropped."""
    path, _, anchor = str(address).partition("#")
    return unquote(path.partition("?")[0]), unquote(anchor) or None


@dataclass(frozen=True)
class Decision:
    """Whether a file of the Runbook gets a link. `kind`: tracked | working | large | untracked | outside.
    `reason`: the words to print beside the plain path when no link is made (None for a link)."""
    rel: str
    linked: bool
    kind: str
    reason: str = None


class Links:
    """The link decisions of one Runbook folder.

    root      the Runbook folder
    rules     the result of runbook.tracking(root), when the caller has it
    made_by   a function (path relative to the Runbook) -> the name of the notebook that makes that file
              ("03 Region tables"), or None; used only in the reason beside a path that is not linked"""

    def __init__(self, root, rules=None, made_by=None):
        from cartoagent import runbook            # here, so that importing the pages stays cheap
        self.root = Path(root)
        self._never = runbook._never_tracked
        self.rules = runbook.tracking(self.root) if rules is None else rules
        self.made_by = made_by
        # A group left out because it is large is known in two ways: its size on this disk, and the line the
        # Runbook's own .gitignore holds for it. The second is a tracked file, so a copy that came through git
        # (where those results are not on the disk at all) decides the same.
        large = {g["results"] for g in self.rules.left_out}
        try:
            have = runbook.gitignore_state(self.root, self.rules)["have"] or []
        except OSError:
            have = []
        for line in have:
            m = _GROUP_RESULTS.match(line)
            if m:
                large.add(m.group(1))
        self.large = tuple(sorted(large))

    def decide(self, rel):
        """The Decision for one file (or folder), from the tracking rules alone."""
        n = normal(rel)
        if n is None:
            return Decision(str(rel), False, OUTSIDE, WHY[OUTSIDE])
        if not n:
            return Decision("", True, TRACKED)
        if self._never(n + "/x" if str(rel).endswith("/") else n):
            kind = WORKING
        elif any((n + "/").startswith(g) for g in self.large):
            kind = LARGE
        elif self.rules.skips(n):
            kind = UNTRACKED
        else:
            return Decision(n, True, TRACKED)
        maker = self.made_by(n) if self.made_by is not None else None
        return Decision(n, False, kind, f"not kept in git; made by running {maker}" if maker else WHY[kind])

    def href(self, page, target, anchor=None):
        """The address from `page` to `target`, or None when no link is made to it."""
        d = self.decide(target)
        return rel_href(page, d.rel, anchor) if d.linked else None

    def plain(self, target):
        """The HTML for a file that gets no link: its path from the Runbook folder and the reason."""
        d = target if isinstance(target, Decision) else self.decide(target)
        why = f' <span class="why">({escape(d.reason)})</span>' if d.reason else ""
        return Html(f'<span class="nolink"><code>{escape(d.rel)}</code>{why}</span>')

    def link(self, page, target, text=None, anchor=None, cls=None):
        """The HTML that names `target` on `page`: a link with `text` (the path when left out), or the plain path
        with its reason. `text` is plain text and is escaped; pass an `Html` to keep tags."""
        d = self.decide(target)
        if not d.linked:
            return self.plain(d)
        label = text if isinstance(text, Html) else escape(d.rel if text is None else text)
        attr = f' class="{escape(cls)}"' if cls else ""
        return Html(f'<a href="{escape(rel_href(page, d.rel, anchor))}"{attr}>{label}</a>')

    def for_text(self, page, base=None):
        """The `href` function for markdown.to_html, for text shown on `page`.

        base   the folder the addresses of the text start from, relative to the Runbook (default: the folder of
               `page`; for a note or a stored output it is the folder of the notebook)

        A link to a notebook becomes the plain path of the notebook. A link or picture whose file is not kept in
        git becomes the plain path with its reason. An address that leaves the Runbook, or is not a local one, makes
        no link (markdown shows the text and the address)."""
        page = normal(page)
        folder = posixpath.dirname(page) if base is None else (normal(base) or "")

        def href(address, image=False):
            if local_address(address, image=image) is None:
                return None
            if address.startswith("#"):
                return address
            path, anchor = _split(address)
            target = normal(posixpath.join(folder, path)) if path else None
            if not target:
                return None
            if target.endswith(".ipynb") and not image:
                return Html(f"<code>{escape(target)}</code>")
            d = self.decide(target + ("/" if path.endswith("/") else ""))
            return rel_href(page, d.rel, anchor) if d.linked else self.plain(d)

        return href
