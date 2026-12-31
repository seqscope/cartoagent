"""mkdocs hook: generate pages at build time; nothing generated is written into docs/.

- CONTEXT.md                           -> concepts/glossary.md
- the argparse definitions             -> cli.md (every command, subcommand and option)
- skills/<name>/SKILL.md               -> skills/<name>.md            (+ skills/index.md)
- a Runbook's pages for the web browser, which cartoagent writes: index.html (the Front page), prompt.html (the
  Prompt page) and summary/results/report.html (the Report) -> the same places under runbooks/<name>/, with the
  files they link to or show (up to 2 MB each; never a notebook, a cache/ or backups/ file, a file of review/ or
  of a unit's previews/, the words file of the Report or its facts file). On the copy, a link or picture whose file is not on the site becomes its plain path,
  the top bar of the Front page and the Prompt page gets a link back to the list of Runbooks, and the guide is
  linked as a page of the site instead of being named by its path. No README.md is read.
- runbooks/index.md lists the Runbooks by the title and summary of their runbook.yaml, each linked to its Front
  page on the site.
- a Workspace's personal/<name>/ and groups/<repo>/runbooks/<name>/ are included the same way ONLY when
  CARTOAGENT_DOCS_PRIVATE=1 and CARTOAGENT_WORKSPACE names the Workspace (`make docs-private WORKSPACE=...`).
  Such a build is forced into <workspace>/site/ so that no private page can reach the public site/.

Files under docs/ that mkdocs.yml's exclude_docs drops (hooks/, adr/) are not pages, so a code span naming one stays
plain code.

Relative links in generated pages are rewritten to the generated page or copied file they point to; links to
other repo files become inline code. In every page, an inline code span that is exactly the repo path of a site
page (`docs/getting-started.md`, `skills/<name>/SKILL.md`, ...) becomes a link. Lists right after a paragraph get
a blank line (GitHub vs Python-Markdown) and placeholders such as <PATH> outside code are escaped.

mkdocs.yml names `skills/index.md` and `runbooks/index.md` as single nav entries; on_config expands the skills one
so a new skill appears without editing mkdocs.yml. A Runbook is reached from runbooks/index.md (its pages are HTML
files, not pages of the site).
"""
from __future__ import annotations

import argparse
import html
import os
import posixpath
import re
from pathlib import Path
from urllib.parse import quote, unquote

import yaml
from mkdocs.structure.files import File

_PAGES: dict[str, tuple[str, str | None]] = {}   # docs uri -> (markdown, repo-relative source)
_STATIC: dict[str, Path] = {}                     # docs uri -> absolute source path of a copied file
_HTML: dict[str, str] = {}                        # docs uri -> text of a copied page of a Runbook, links adjusted
_SRC2URI: dict[str, str] = {}                     # repo-relative source path -> docs uri
_REPO: Path | None = None

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
# a Markdown link (its label may hold code spans, as in [`run.sh`](run.sh)) or a bare code span; scanned left to
# right, so a link is matched before its label is split into code spans, and links inside a code span stay as is
_LINK_OR_CODE = re.compile(r"(!?\[(?:[^\]`]|`[^`]*`)*\])\(\s*([^)\s]+)(\s+\"[^\"]*\")?\s*\)|`+[^`]*`+")
_FENCE = re.compile(r"^\s*(```|~~~)")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def private_enabled() -> bool:
    return os.environ.get("CARTOAGENT_DOCS_PRIVATE", "") not in ("", "0")


def private_workspace():
    """The Workspace whose personal and group Runbooks a private build includes."""
    ws = os.environ.get("CARTOAGENT_WORKSPACE", "")
    if not ws:
        raise SystemExit("CARTOAGENT_DOCS_PRIVATE=1 needs CARTOAGENT_WORKSPACE (make docs-private WORKSPACE=<folder>)")
    return Path(ws).expanduser().resolve()


def _split_front(text: str) -> tuple[dict, str]:
    m = _FRONT.match(text)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    return (meta if isinstance(meta, dict) else {}), text[m.end():]


def _first_sentence(s: str) -> str:
    s = " ".join(str(s).split())
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    return m.group(1) if m else s


def _h1(body: str) -> str | None:
    m = re.search(r"^# (.+)$", body, re.M)
    return m.group(1).strip() if m else None


def _outside_fences(text: str, fn_line) -> str:
    out, fence = [], None
    for line in text.split("\n"):
        m = _FENCE.match(line)
        if m:
            tok = m.group(1)
            if fence is None:
                fence = tok
            elif tok == fence:
                fence = None
            out.append(line)
            continue
        out.append(line if fence else fn_line(line))
    return "\n".join(out)


def _rewrite_links(md: str, src: str, uri: str) -> str:
    """Rewrite relative links of a page generated from repo file `src` and served at docs `uri`."""
    src_dir, uri_dir = posixpath.dirname(src), posixpath.dirname(uri)

    def repl(m: re.Match) -> str:
        label, target, title = m.group(1), m.group(2), m.group(3) or ""
        if label is None:   # a code span outside any link: leave it
            return m.group(0)
        if target.startswith("#") or _SCHEME.match(target) or target.startswith("/"):
            return m.group(0)
        path, _, anchor = target.partition("#")
        repo_path = posixpath.normpath(posixpath.join(src_dir, path))
        if repo_path.endswith("/") or (_REPO and (_REPO / repo_path).is_dir()):
            for cand in (posixpath.join(repo_path, "README.md"), posixpath.join(repo_path, "SKILL.md"),
                         posixpath.join(repo_path, _FRONT_PAGE)):
                if cand in _SRC2URI:
                    repo_path = cand
                    break
        dest = _SRC2URI.get(repo_path)
        if dest is None:
            text = label[1:-1] if not label.startswith("!") else label[2:-1]
            if not text or text.strip("`").strip() == repo_path:
                return f"`{repo_path}`"
            return f"{text} (`{repo_path}`)"
        rel = posixpath.relpath(dest, uri_dir or ".")
        return f"{label}({rel}{'#' + anchor if anchor else ''}{title})"

    return _outside_fences(md, lambda line: _LINK_OR_CODE.sub(repl, line))


def _link_code_paths(md: str, uri: str) -> str:
    uri_dir = posixpath.dirname(uri)
    code = re.compile(r"(?<!\[)`([^`\s]+)`(?!\])")

    def fn_line(line: str) -> str:
        def repl(m: re.Match) -> str:
            path, _, anchor = m.group(1).partition("#")
            dest = _SRC2URI.get(path)
            if dest is None or dest == uri or not dest.endswith(".md"):
                return m.group(0)
            rel = posixpath.relpath(dest, uri_dir or ".")
            return f"[`{m.group(1)}`]({rel}{'#' + anchor if anchor else ''})"
        return code.sub(repl, line)

    return _outside_fences(md, fn_line)


_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,2}[.)])\s+\S")


def _blank_before_lists(md: str) -> str:
    out, fence, prev, in_list = [], None, "", False
    for line in md.split("\n"):
        m = _FENCE.match(line)
        if m:
            tok = m.group(1)
            fence = tok if fence is None else (None if tok == fence else fence)
            out.append(line)
            prev, in_list = line, False
            continue
        if fence is None:
            is_item = bool(_ITEM.match(line))
            if is_item and prev.strip() and not in_list and not prev.lstrip().startswith("|"):
                out.append("")
            if is_item:
                in_list = True
            elif line.strip() and not line[:1].isspace():
                in_list = False
        out.append(line)
        prev = line
    return "\n".join(out)


_HTML_TAGS = set("a abbr b br code del details div em figcaption figure hr i img ins kbd li mark ol p picture "
                 "pre s small source span strong sub summary sup table tbody td th thead tr u ul video".split())
_ANGLE = re.compile(r"<(?!!--)(/?)([^\s<>/]*)")
_AUTOLINK = re.compile(r"<(?:[A-Za-z][A-Za-z0-9+.-]*:[^\s<>]*|[^\s<>@]+@[^\s<>@]+)>")
_CODE_SPAN = re.compile(r"(`+)(?:[^`\n]|\n(?![ \t]*\n)|`(?!\1))*?\1(?!`)")


def _escape_placeholders(md: str) -> str:
    def esc(text: str) -> str:
        def repl(m: re.Match) -> str:
            if m.group(2).lower() in _HTML_TAGS or _AUTOLINK.match(text, m.start()):
                return m.group(0)
            return "&lt;" + m.group(0)[1:]
        return _ANGLE.sub(repl, text)

    chunks, buf, fence = [], [], None
    for line in md.split("\n"):
        m = _FENCE.match(line)
        if m and (fence is None or m.group(1) == fence):
            if fence is None:
                chunks.append(("text", "\n".join(buf)))
                buf, fence = [line], m.group(1)
            else:
                buf.append(line)
                chunks.append(("code", "\n".join(buf)))
                buf, fence = [], None
            continue
        buf.append(line)
    chunks.append(("code" if fence else "text", "\n".join(buf)))
    out = []
    for kind, text in chunks:
        if kind == "text":
            pos, parts = 0, []
            for c in _CODE_SPAN.finditer(text):
                parts.append(esc(text[pos:c.start()]))
                parts.append(c.group(0))
                pos = c.end()
            parts.append(esc(text[pos:]))
            text = "".join(parts)
        out.append(text)
    return "\n".join(out)


# ---------------------------------------------------------------- CLI reference

def _machine_path(value) -> bool:
    """True for a default that is an absolute path inside this checkout or the home folder: it names the
    builder's machine, so the public CLI page must not print it."""
    if not isinstance(value, (str, os.PathLike)):
        return False
    text = os.fspath(value)
    if not os.path.isabs(text):          # '~/.cache/...' says where on any machine, so it stays
        return False
    path = Path(text)
    roots = [Path.home(), Path(__file__).resolve().parents[2]] + ([_REPO] if _REPO else [])
    for root in roots:
        try:
            path.resolve().relative_to(root.resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


def _cli_reference() -> str:
    from cartoagent.cli import build_parser

    lines = ["# CLI reference", "",
             "Generated from the argparse definitions at docs build time, so it always matches the code. "
             "Every command accepts the global options; with `--json` it prints exactly one JSON object "
             "(see [CLI contract](reference/cli-contract.md)).", ""]

    def fmt_action(a: argparse.Action) -> str | None:
        if isinstance(a, (argparse._HelpAction, argparse._VersionAction, argparse._SubParsersAction)):
            return None
        name = ", ".join(f"`{o}`" for o in a.option_strings) if a.option_strings else f"`{a.dest}`"
        meta = ""
        if a.option_strings and a.nargs != 0:
            meta = f" `{a.metavar or a.dest.upper()}`"
        extra = []
        if a.choices:
            extra.append("one of " + ", ".join(f"`{c}`" for c in a.choices))
        if a.required and a.option_strings:
            extra.append("required")
        if (a.default not in (None, False, argparse.SUPPRESS, []) and a.option_strings
                and not _machine_path(a.default)):
            extra.append(f"default `{a.default}`")
        help_ = (a.help or "").replace("|", "/").replace("\n", " ")
        if extra:
            help_ += f" ({'; '.join(extra)})"
        return f"| {name}{meta} | {help_} |"

    def table(p: argparse.ArgumentParser) -> list[str]:
        rows = [r for r in (fmt_action(a) for a in p._actions) if r]
        return (["| Argument | Description |", "|---|---|"] + rows + [""]) if rows else []

    def subparsers(p):
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                helps = {c.dest: c.help for c in a._choices_actions}
                first = {}                   # a subcommand with an alias is listed once, under its own name
                for n, sp in a.choices.items():
                    first.setdefault(id(sp), n)
                return [(n, sp, helps.get(n)) for n, sp in a.choices.items() if first[id(sp)] == n]
        return []

    root = build_parser()
    lines += ["## Global options", ""] + table(root)
    for name, sp, help_ in subparsers(root):
        lines += [f"## `cartoagent {name}`", "", (sp.description or help_ or ""), ""]
        subs = subparsers(sp)
        if not subs:
            lines += table(sp)
        for sname, ssp, shelp in subs:
            lines += [f"### `cartoagent {name} {sname}`", "", (ssp.description or shelp or ""), ""]
            subsubs = subparsers(ssp)   # a nested group (e.g. `roi review build|merge`, from a plugin)
            if not subsubs:
                lines += table(ssp)
            for tname, tsp, thelp in subsubs:
                lines += [f"#### `cartoagent {name} {sname} {tname}`", "", (tsp.description or thelp or ""),
                          ""] + table(tsp)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- collection

def _runbook_meta(folder: Path) -> dict:
    try:
        meta = yaml.safe_load((folder / "runbook.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        meta = {}
    return meta if isinstance(meta, dict) else {}


# the names are those of cartoagent/pages (FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE) and cartoagent/report/shapes.py
# (CLAIMS_FILE, REPORT_HTML, and the files an earlier version wrote: OLD_CHECKED_FILE, OLD_DRAFT_HTML,
# OLD_DRAFT_RECORD_FILE), under summary/
_FRONT_PAGE, _PROMPT_PAGE = "index.html", "prompt.html"
_REPORT_PAGE = "results/report.html"
_RUNBOOK_PAGES = (_FRONT_PAGE, _PROMPT_PAGE, "summary/" + _REPORT_PAGE)
_REPORT_WORKING_FILES = ("claims.yaml", "claims.checked.json", "results/report.draft.html",
                         "results/report.draft.report.provenance.json")
# the facts file of the Report (cartoagent/pages: SOURCES_FILE, there with "summary/" in front)
_SOURCES_FILE = "sources.json"
_LINKED_RESULT_MAX_BYTES = 2_000_000
_NOT_COPIED_DIRS = {"cache", "backups", ".ipynb_checkpoints"}
# copied with a Runbook but never tracked in git (cartoagent.runbook.viewing_only): the review page with its images
# at the top, and the small pictures of steps in each unit
_REVIEW_DIR, _PREVIEWS_DIR = "review", "previews"


def _viewing_only(parts: list[str]) -> bool:
    """Whether a path of a Runbook (its parts) is in review/ at the top or in the previews/ of a unit."""
    if parts[0] == _REVIEW_DIR:
        return True
    if parts[0] == "summary":
        return len(parts) > 1 and parts[1] == _PREVIEWS_DIR
    return parts[0] in ("common", "items") and len(parts) > 2 and parts[2] == _PREVIEWS_DIR


def _summary_working_file(rel: Path) -> bool:
    """A file under a Runbook's summary/ that is never copied to the site, even when a page links to it: the
    working files of its notebook (cache/), the notebook's run file (notebooks/<name>.run.json), the words file
    of the Report (claims.yaml), the facts file of the pages (sources.json), and three files an earlier version
    wrote that a Runbook may still hold (claims.checked.json, a Draft report and its Record)."""
    return (rel.parts[0] == "cache" or (rel.parts[0] == "notebooks" and rel.name.endswith(".run.json"))
            or rel.as_posix() in _REPORT_WORKING_FILES or rel.as_posix() == _SOURCES_FILE)


# ---------------------------------------------------------------- the pages of a Runbook for the browser

_NOT_ON_SITE = "not on this site; it is in the Runbook folder"
_SKIPPED = re.compile(r"(<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->)", re.S | re.I)
_IMG_TAG = re.compile(r'<img\b[^>]*?\ssrc="([^"]*)"[^>]*>', re.S)
_A_TAG = re.compile(r'<a\b[^>]*?\shref="([^"]*)"[^>]*>(.*?)</a>', re.S)
_SRC_ATTR = re.compile(r'<(?:source|video|audio|embed|iframe)\b[^>]*?\ssrc="([^"]*)"', re.S)
_TAG = re.compile(r"<[^>]+>")


def _browser_pages(folder: Path) -> dict[str, str]:
    """{path relative to the Runbook: text} of the pages for the web browser in a Runbook folder that are there:
    the Front page, the Prompt page and the Report. A Draft report, a guide.html and a page beside a notebook,
    which earlier versions wrote, are not among them."""
    out = {}
    for rel in _RUNBOOK_PAGES:
        try:
            out[rel] = (folder / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def _target(page: str, address: str) -> str | None:
    """The file an address on the page `page` names, as a path from the Runbook folder ("" for the folder
    itself); None for an address that is not a file of the Runbook (a place on the same page, http:, mailto:, a
    path that leaves the folder)."""
    address = html.unescape(address)
    if not address or address.startswith(("#", "/", "?")) or _SCHEME.match(address):
        return None
    path = unquote(address.partition("#")[0].partition("?")[0])
    rel = posixpath.normpath(posixpath.join(posixpath.dirname(page), path))
    if rel == ".." or rel.startswith("../"):
        return None
    return "" if rel == "." else rel


def _outside_scripts(text: str, fn) -> str:
    parts = _SKIPPED.split(text)
    return "".join(part if i % 2 else fn(part) for i, part in enumerate(parts))


def _copyable(rel: str, folder: Path) -> bool:
    """Whether a file a page links to is copied to the site: a file of the Runbook of at most 2 MB that is not a
    notebook, not a page that earlier versions wrote (guide.html, a page beside a notebook), not a README.md of
    an earlier layout, in no cache/ or backups/ folder, not in review/ or a unit's previews/ (never tracked), and
    not a working file of summary/."""
    parts = rel.split("/")
    if not rel or posixpath.normpath(rel) != rel or ".." in parts or _NOT_COPIED_DIRS & set(parts[:-1]) \
            or _viewing_only(parts):
        return False
    low = rel.lower()
    if low.endswith(".ipynb") or (low.endswith((".html", ".htm")) and "notebooks" in parts[:-1]):
        return False
    if rel in ("guide.html", "README.md") or (parts[0] == "summary" and len(parts) > 1
                                              and _summary_working_file(Path(*parts[1:]))):
        return False
    f = folder / rel
    return f.is_file() and not f.is_symlink() and f.stat().st_size <= _LINKED_RESULT_MAX_BYTES


def _linked_files(texts: dict[str, str], folder: Path) -> list[str]:
    """The files the pages link to or show (links, pictures, media), as paths from the Runbook folder, that are
    copied to the site (`_copyable`). The pages themselves are not among them. Anything else is not copied; the
    page then prints its path."""
    found = set()
    for page, text in texts.items():
        for part in _SKIPPED.split(text)[::2]:
            for address in [m.group(1) for m in _A_TAG.finditer(part)] + _IMG_TAG.findall(part) \
                    + _SRC_ATTR.findall(part):
                rel = _target(page, address)
                if rel and rel not in texts:
                    found.add(rel)
    return sorted(rel for rel in found if _copyable(rel, folder))


# Two fixed marks in the pages cartoagent writes (cartoagent/pages/style.py BAR_END, front_page.py GUIDE_OPEN and
# GUIDE_CLOSE): the end of the top bar, and the sentence that names the guide by its path in the checkout.
_BAR_END = "<!--cartoagent:bar-end-->"
_GUIDE_MARK = re.compile(r"<!--cartoagent:guide-->.*?<!--/cartoagent:guide-->", re.S)
_GUIDE_PAGE = "guides/working-with-an-agent"       # a page of this site (docs/guides/working-with-an-agent.md)
_LIST_PAGE = "runbooks/index.html"


def _site_marks(text: str, uri: str, guide: bool) -> str:
    """What only the site's copy of a page gets, at the two marks: a link "All Runbooks" at the end of the top
    bar (the site's list of Runbooks; the local page has no such list to go back to), and, when the site has
    the guide, a link to it in place of its path in the checkout. `uri`: the page on the site."""
    up = posixpath.relpath(".", posixpath.dirname(uri) or ".")
    text = text.replace(_BAR_END, f'<a href="{html.escape(up + "/" + _LIST_PAGE)}">All Runbooks</a>', 1)
    if guide:
        link = (f'<a href="{html.escape(up + "/" + _GUIDE_PAGE + ".html")}">How to work with an agent on a '
                "Runbook</a>.")
        text = _GUIDE_MARK.sub(lambda m: link, text, count=1)
    return text


def _page_for_site(text: str, page: str, copied: set[str], uri: str | None = None, guide: bool = False) -> str:
    """A page of a Runbook as it is copied to the site.

    page      the page, as a path from the Runbook folder
    copied    the files of the Runbook that are on the site (the pages included), as paths from the Runbook folder
    uri       where the page is on the site ("runbooks/<name>/index.html"); when given, the page gets the link
              back to the site's list of Runbooks and, with `guide`, the link to the guide (`_site_marks`)

    A link or a picture whose file is not on the site becomes its plain path with the words "not on this site":
    a reader of the site never clicks into nothing. Scripts, styles and comments are left as they are."""

    def plain(rel: str, inner: str = "") -> str:
        path = html.escape(rel or ".")
        words = _TAG.sub("", inner).strip()
        lead = "" if not words or html.unescape(words) == (rel or ".") else inner + " "
        return (f'{lead}<span class="nolink"><code>{path}</code> '
                f'<span class="why">({_NOT_ON_SITE})</span></span>')

    def img(m: re.Match) -> str:
        rel = _target(page, m.group(1))
        return m.group(0) if rel is None or rel in copied else plain(rel)

    def a(m: re.Match) -> str:
        rel = _target(page, m.group(1))
        if rel is None or rel in copied:
            return m.group(0)
        if _NOT_ON_SITE in m.group(2):      # a picture inside the link was already turned into its path
            return m.group(2)
        return plain(rel, m.group(2))

    out = _outside_scripts(text, lambda part: _A_TAG.sub(a, _IMG_TAG.sub(img, part)))
    return _site_marks(out, uri, guide) if uri else out


def _collect(repo: Path, docs_dir: Path, exclude=None):
    _PAGES.clear()
    _STATIC.clear()
    _HTML.clear()
    _SRC2URI.clear()
    for p in sorted(docs_dir.rglob("*.md")):
        uri = p.relative_to(docs_dir).as_posix()
        if exclude is not None and exclude.match_file(uri):
            continue   # excluded from the site (exclude_docs): not a page, so never a link target
        _SRC2URI[p.relative_to(repo).as_posix()] = uri
    _SRC2URI["README.md"] = "index.md"

    # ---- glossary
    ctx = repo / "CONTEXT.md"
    if ctx.is_file():
        _SRC2URI["CONTEXT.md"] = "concepts/glossary.md"
        body = ctx.read_text(encoding="utf-8")
        body = re.sub(r"^# .+$", "# Glossary", body, count=1, flags=re.M)
        body = body.replace("\n## Language\n", "\n*Generated from `CONTEXT.md`, the project's glossary: one meaning per "
                                               "term, and the words to avoid.*\n", 1)
        _PAGES["concepts/glossary.md"] = (body, "CONTEXT.md")

    # ---- CLI reference
    _PAGES["cli.md"] = (_cli_reference(), None)

    # ---- skills
    skills = []
    for p in sorted((repo / "skills").glob("*/SKILL.md")):
        meta, body = _split_front(p.read_text(encoding="utf-8"))
        name = str(meta.get("name") or p.parent.name)
        src, uri = p.relative_to(repo).as_posix(), f"skills/{p.parent.name}.md"
        skills.append((name, str(meta.get("description") or ""), src, uri, body))
        _SRC2URI[src] = uri

    # ---- runbooks: public, then private (local builds only)
    runbooks = []   # (name, location, title, summary, status, folder, uri of the Front page or None)
    sources = [("public", repo / "runbooks", "runbooks")]
    if private_enabled():
        ws = private_workspace()
        sources.append(("private", ws / "personal", str(ws / "personal")))
        for g in sorted((ws / "groups").iterdir()) if (ws / "groups").is_dir() else []:
            sources.append(("private", g / "runbooks", str(g / "runbooks")))
    for loc, root, rel_root in sources:
        if not root.is_dir():
            continue
        for d in sorted(x for x in root.iterdir() if (x / "runbook.yaml").is_file()):
            if d.name in [r[0] for r in runbooks]:
                continue   # a name exists in both places: the public one wins
            meta = _runbook_meta(d)
            base, texts = f"runbooks/{d.name}/", _browser_pages(d)
            for rel in _linked_files(texts, d):
                _STATIC[base + rel] = d / rel
                _SRC2URI[f"{rel_root}/{d.name}/{rel}"] = base + rel
            for rel in texts:
                _SRC2URI[f"{rel_root}/{d.name}/{rel}"] = base + rel
            copied = {u[len(base):] for u in _STATIC if u.startswith(base)} | set(texts)
            for rel, text in texts.items():
                _HTML[base + rel] = _page_for_site(text, rel, copied, uri=base + rel,
                                                   guide=(docs_dir / (_GUIDE_PAGE + ".md")).is_file())
            front = base + _FRONT_PAGE if _FRONT_PAGE in texts else None
            summary = " ".join(str(meta.get("summary") or "").split())
            runbooks.append((d.name, loc, str(meta.get("title") or d.name), summary, str(meta.get("status") or ""),
                             f"{rel_root}/{d.name}", front))

    # ---- skill pages
    for name, desc, src, uri, body in skills:
        title = _h1(body)
        note = (f'!!! abstract "Skill `{name}`"\n'
                + "".join(f"    {ln}\n" for ln in (desc.strip() or "(no description)").split("\n"))
                + f"\n    Source: `{src}` (generated page; edit the source). "
                f"Your agent loads it by its name; an agent that did not load it reads this file.\n")
        md = (re.sub(r"^# .+$", lambda m: m.group(0) + "\n\n" + note, body, count=1, flags=re.M)
              if title else f"# {name}\n\n{note}\n{body}")
        _PAGES[uri] = (_rewrite_links(md, src, uri), src)
    rows = "\n".join(f"| [{n}]({posixpath.basename(u)}) | {_first_sentence(d).replace('|', '/')} |"
                     for n, d, _, u, _ in skills)
    _PAGES["skills/index.md"] = (
        "# Skills\n\n"
        "Skills for the agent, one per *type of request*, parameterised by Dataset, regions, layers and factors; "
        "they name no specific Dataset or figure. Each page is generated from `skills/<name>/SKILL.md`; the "
        "description in the box is what a coding agent uses to decide when to load the skill, and "
        "`cartoagent agents skills` prints the list with each file's path. Run "
        "`scripts/link-skills.sh` after adding, renaming or removing one.\n\n"
        + ("| Skill | Use for |\n|---|---|\n" + rows + "\n" if rows else "*No skills yet.*\n"), None)

    # ---- the list of Runbooks
    lines = ["# Runbooks", "",
             "Each Runbook is one worked analysis of named Datasets. Its Front page gives the answer, the prompt, "
             "the findings, how the analysis was done and how to run it again; the Report holds the figures and "
             "the evidence.", ""]
    for loc, head in (("public", "Public runbooks"), ("private", "Private runbooks (local build only)")):
        sel = [r for r in runbooks if r[1] == loc]
        if loc == "private" and not private_enabled():
            continue
        lines += [f"## {head}", ""]
        if loc == "private":
            lines += ["These pages exist only in the Workspace's `site/`. To publish one: "
                      "`cartoagent runbook promote NAME`.", ""]
        if not sel:
            lines += ["*None yet.*", ""]
            continue
        lines += ["| Runbook | Summary | Status |", "|---|---|---|"]
        for n, _, t, summ, st, _, front in sel:
            title = t.replace("|", "/").replace("[", "(").replace("]", ")")
            name = f"[{title}]({posixpath.relpath(front, 'runbooks')})" if front else \
                f"{title} (no pages yet: `cartoagent runbook index {n}`)"
            lines.append(f"| {name} | {summ.replace('|', '/')} | {st} |")
        lines.append("")
    _PAGES["runbooks/index.md"] = ("\n".join(lines), None)
    return skills, runbooks


def _expand_nav(nav, skills, runbooks):
    if not isinstance(nav, list):
        return nav
    out = []
    for item in nav:
        if isinstance(item, dict) and len(item) == 1:
            (title, val), = item.items()
            if val == "skills/index.md":
                item = {title: ["skills/index.md"] + [{n: u} for n, _, _, u, _ in skills]}
            elif isinstance(val, list):
                item = {title: _expand_nav(val, skills, runbooks)}
        out.append(item)
    return out


def on_config(config):
    global _REPO
    _REPO = Path(config.config_file_path).resolve().parent
    if private_enabled():
        site = Path(config.site_dir).resolve()
        private_site = (private_workspace() / "site").resolve()
        if private_site not in (site, *site.parents):
            config.site_dir = str(private_site)   # never let a private build land in the public site/
    skills, runbooks = _collect(_REPO, Path(config.docs_dir), config.exclude_docs)
    config.nav = _expand_nav(config.nav, skills, runbooks)
    return config


def on_files(files, config):
    for uri, (content, _src) in _PAGES.items():
        if files.get_file_from_path(uri) is None:
            files.append(File.generated(config, uri, content=content))
    for uri, content in _HTML.items():
        if files.get_file_from_path(uri) is None:
            files.append(File.generated(config, uri, content=content))
    for uri, path in _STATIC.items():
        if files.get_file_from_path(uri) is None:
            files.append(File.generated(config, uri, abs_src_path=str(path)))
    return files


def on_page_markdown(markdown, page, config, files):
    md = _escape_placeholders(_blank_before_lists(markdown))
    return _link_code_paths(md, page.file.src_uri)


def on_serve(server, config, builder):
    if _REPO is not None:
        for d in ("skills", "runbooks", "CONTEXT.md", "cartoagent/commands"):
            if (_REPO / d).exists():
                server.watch(str(_REPO / d))
        if private_enabled():
            ws = private_workspace()
            for d in [ws / "personal", *sorted((ws / "groups").glob("*/runbooks"))]:
                if d.exists():
                    server.watch(str(d))
    return server
