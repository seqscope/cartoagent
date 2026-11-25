"""The Front page: `index.html` at the top of a Runbook folder, opened by double-click.

    render(ctx, problems=None)   the text of the page (ctx: a context.Context of the Runbook); a part that
                                 could not be made is left out and named in the list `problems`
    page(root, ctx=None)         the same, from the Runbook folder
    PAGE                         'index.html'

What the page shows, top to bottom, and where each part comes from:

    1. the title and the answer                  runbook.yaml `title:` and `summary:`. Between the two, while
                                                 the file of a notebook does not hold the outputs of its run
                                                 (`Context.not_run`): a note that says how many notebooks
                                                 were never run and the command that runs them
    2. What was asked                            runbook.yaml `prompt:`: the summary bullets (without them, the
                                                 prompt itself, or its first paragraph when it is long), the
                                                 label, the agent and the date, and a link to the Prompt page.
                                                 Then each Dataset that was examined, from runbook.yaml
                                                 `datasets:` (`context.datasets_of`): its Alias, the full
                                                 address of its Catalog (s3:// or https://) and the Samples
                                                 runbook.yaml names for it. An Alias given by an id is shown
                                                 with the id and the words that no address is given; nothing
                                                 is looked up
    3. Findings                                  the claims and the sections of the Report as it was last
                                                 exported (`context.report_round`), with its numbers; a figure
                                                 is named by its short name (`figures: ID: short:`) or its
                                                 title and linked to its place in the Report. While no Report
                                                 is on record and a Draft report waits, the findings of the
                                                 Draft are shown instead, each marked "Draft", with a note
                                                 that they are not checked yet (`Context.draft_shown`); a
                                                 reader of an unfinished Runbook then still learns what was
                                                 found. The bar at the top then links the Draft report
                                                 ("Draft report") in place of the Report. With neither, the
                                                 part says that no Report has been exported yet. The part
                                                 never names a folder of the Runbook. While a required
                                                 notebook (`Context.not_run_required`: not one that nothing
                                                 reads) does
                                                 not hold its outputs, or the page where the Report would be
                                                 was not written by `cartoagent report export`
                                                 (`Context.report_by_export`), the findings are shown the way
                                                 a Draft's are: each marked "Not confirmed" in place of its
                                                 status, under a note that says why. Such a page is linked
                                                 as "a page not written by report export", never as the
                                                 Report, with the command that writes the Report.
    4. How the analysis was done                 one entry per notebook in the order of a run, the Report
                                                 notebook first: its title, the `result` of `steps:`, and the
                                                 command that opens it in JupyterLab; "not run" beside a
                                                 notebook that was never run, "outputs missing" beside one
                                                 with cells that hold no stored output. While a display
                                                 item waits to be accepted (its item.json, a tracked file,
                                                 says unchecked, differs or kept-changed): a note that names
                                                 the items, links the review page cache/review/index.html and
                                                 gives the line that writes it (`item_review.front_note`);
                                                 never in a promoted or public Runbook
    5. Run it again                             three commands
    6. Things to ask the agent                   runbook.yaml `asks:`, else sentences made from this Runbook's
                                                 own names. Every sentence starts with "In the Runbook NAME,";
                                                 the page says these words once, lists the sentences without
                                                 them, and the "copy" control of a sentence copies it whole.
                                                 A sentence of `asks:` may be written with or without them

Every command on the page is written to be typed in the Runbook folder, so none carries `--runbook`. The one
exception is the command of the note about notebooks that were never run: it names the Runbook, so that it
also works when it is pasted where the agent works (the folder above).

The page holds no date of writing, no path of this computer and no status of this copy, so the same files give
the same bytes. It never links to a notebook file. Two tracked files are looked for on the disk, because the
page says something else without them: summary/results/report.html (is there a Report to link to) and
summary/results/report.draft.html (is a Draft report waiting). Whether a notebook holds its outputs is read
from the notebook file and its run file, and who wrote the Report page from its Record; all are tracked, so
this is not a status of this copy.

Only the Python standard library, PyYAML and the base of cartoagent are needed.
"""
import posixpath
import re

from cartoagent.pages import DRAFT_PAGE, FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE, STATUS_LABEL
from cartoagent.pages import style
from cartoagent.pages.context import LOCAL_DATASET, NO_ADDRESS, _text, datasets_of, draft_names, replace_refs
from cartoagent.pages.links import rel_href
from cartoagent.pages.markdown import Html, escape, inline, to_html

__all__ = ["render", "page", "PAGE", "GUIDE_DOC", "GUIDE_OPEN", "GUIDE_CLOSE", "STATUS_MEANS", "default_asks",
           "ask_prefix", "split_ask", "step_number", "step_title", "plain_date", "PROMPT_SHOWN"]

PAGE = FRONT_PAGE
GUIDE_DOC = "docs/guides/working-with-an-agent.md"
# The sentence that names the guide stands between these two marks, so that the docs site can put a link to
# its own copy of the guide there (docs/hooks/generated_pages.py); a browser shows nothing for them.
GUIDE_OPEN, GUIDE_CLOSE = "<!--cartoagent:guide-->", "<!--/cartoagent:guide-->"
# What each status of a claim means, said once under the findings for the statuses the page shows.
STATUS_MEANS = {"supported": "the agent checked the statement against the tables behind it",
                "partial": "the tables back only part of the statement",
                "not-supported": "the tables speak against the statement",
                "open": "not settled yet"}
PROMPT_SHOWN = 1500         # a prompt without summary bullets is shown whole up to this many characters
RUN_AGAIN = (("cartoagent notebook run --all", "Runs every notebook again, in order."),
             ("cartoagent report export", "Writes the Report again from the new results."),
             ("cartoagent notebook status", "Says which notebooks are out of date."))
EXPORT = "cartoagent report export"
# the one command that runs every notebook whose file does not hold the outputs of a run (never run, cells
# without stored output, run with --no-save), also one that nothing reads
RUN_NEVER_RUN = "cartoagent notebook run --out-of-date --all --runbook {name}"
NOT_REPORT = "a page not written by report export"
NOT_CONFIRMED = "Not confirmed"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TOKEN = "\x00{}\x00"
_TOKEN_RE = re.compile("\x00(\\d+)\x00")

# The style of this page only (the shared style is in pages.style).
CSS = """
.sub { color: var(--muted); margin-top: 0; }
.answer { font-size: 1.05rem; }
.label { color: var(--muted); font-weight: 400; font-size: .95rem; }
.small { font-size: .9rem; }
.asked-prompt { margin: .6rem 0; }
.finding { border-top: 1px solid var(--border); padding: .4rem 0 .2rem; }
.finding h3 { margin: .5rem 0 .3rem; }
.badge { display: inline-block; font-size: .75rem; font-weight: 600; padding: .05rem .5rem; border-radius: 999px;
  background: var(--open-bg); color: var(--open); margin-right: .5rem; vertical-align: .1em; white-space: nowrap; }
.badge.supported { background: var(--ok-bg); color: var(--ok); }
.badge.partial { background: var(--warn-bg); color: var(--warn); }
.badge.not-supported { background: var(--bad-bg); color: var(--bad); }
.draftnote { border: 1px solid var(--border); border-left: 4px solid var(--warn); border-radius: 6px;
  background: var(--surface); padding: .5rem .8rem; }
.steps { list-style: none; padding-left: 0; }
.steps li { border-top: 1px solid var(--border); padding: .55rem 0; }
.steps li p { margin: .2rem 0; }
.steps .n { display: inline-block; min-width: 2.2rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.steps .result, .steps .open { padding-left: 2.2rem; }
.steps li.start { background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: .6rem .8rem; margin-bottom: .4rem; }
.steps li.start .result, .steps li.start .open { padding-left: 0; }
.cmds { display: grid; grid-template-columns: max-content 1fr; gap: .45rem 1.2rem; align-items: baseline; }
.cmds dd { margin: 0; color: var(--muted); }
.asks li { margin: .3rem 0; }
@media (max-width: 640px) { .cmds { grid-template-columns: 1fr; } .cmds dd { margin-bottom: .4rem; }
  .steps .result, .steps .open { padding-left: 0; } }
""".strip()

# The style of the mark beside a notebook that does not hold its outputs. It is written only on a page that
# shows such a mark, so the page of a Runbook whose notebooks all ran keeps the bytes it had.
CSS_NOT_RUN = (".badge.notrun { background: var(--warn-bg); color: var(--warn); margin-left: .5rem; "
               "margin-right: 0; }")


# ------------------------------------------------------------------------------------------------ small things

def _plain(text):
    """A title without the marks of Markdown, for a place that shows plain text."""
    return re.sub(r"[`*]", "", str(text or "")).strip()


def plain_date(text):
    """A date as people write it: '2026-11-21' -> '21 Nov 2026'. Anything else is returned as it is."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", str(text).strip())
    if not m or not 1 <= int(m.group(2)) <= 12 or not 1 <= int(m.group(3)) <= 31:
        return str(text).strip()
    return f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}"


def step_number(unit):
    """The number at the start of a step's folder ('05-flows-dotplots' -> '05'), or None."""
    m = re.match(r"^(\d+)(?=[-_ .]|$)", posixpath.basename(str(unit)))
    return m.group(1) if m else None


def step_title(title, number=None):
    """A notebook's title for the list of steps: without the leading number when the list shows one."""
    title = _plain(title)
    if number is not None:
        title = re.sub(r"^\d+[.)]?\s+", "", title)
    return title


def default_asks(name, figure=None, claim_title=None, notebook=None):
    """Three or four sentences to give the agent, in this Runbook's own names. `figure`: how a sentence names
    one figure of the Report ("the infiltrate dot plot", or 'the figure “its title”')."""
    out = []
    if figure:
        out.append(f"In the Runbook {name}, which notebook made {figure}?")
    if claim_title:
        out.append(f"In the Runbook {name}, show me the numbers behind the finding “{_plain(claim_title)}”.")
    if notebook:
        out.append(f"In the Runbook {name}, walk me through {notebook}, one step at a time.")
    out.append(f"In the Runbook {name}, what is out of date?")
    return out


def ask_prefix(name):
    """The words every sentence for the agent starts with: they say which Runbook is meant."""
    return f"In the Runbook {name},"


# first words that are written with a small letter after the comma of the prefix
_SMALL = {"a", "an", "the", "what", "which", "why", "how", "where", "when", "who", "is", "are", "was", "were",
          "does", "do", "did", "can", "could", "would", "should", "will", "has", "have", "show", "walk", "list",
          "tell", "explain", "give", "make", "run", "open", "find", "compare", "check", "draw", "add", "write",
          "summarize", "summarise", "describe", "please", "in", "on", "for", "with", "to", "from", "at"}


def split_ask(sentence, name):
    """(the sentence as the list shows it, the sentence as it is copied) for one sentence for the agent.
    Shown: without "In the Runbook NAME," and with a capital first letter. Copied: with these words in front;
    a sentence that was written with them is copied as it was written."""
    sentence = " ".join(str(sentence).split())
    m = re.match(r"in\s+the\s+runbook\s+" + re.escape(str(name)) + r"\s*,\s*", sentence, flags=re.I)
    if m:
        rest, full = sentence[m.end():], sentence
    else:
        rest = sentence
        first = re.match(r"[A-Za-z]+", rest)
        small = rest[:1].lower() + rest[1:] if first and first.group(0).lower() in _SMALL else rest
        full = f"{ask_prefix(name)} {small}"
    if not rest:
        return sentence, sentence
    return rest[:1].upper() + rest[1:], full


# ------------------------------------------------------------------------------------------------ the page

class _Front:
    def __init__(self, ctx):
        self.ctx, self.root, self.name = ctx, ctx.root, ctx.name
        self.meta = ctx.meta
        self.has_report = (self.root / REPORT_PAGE).is_file()
        self.has_draft = (self.root / DRAFT_PAGE).is_file()
        # the page that shows the words this page quotes: the Draft report while its findings are shown here
        self.words_page = DRAFT_PAGE if ctx.draft_shown else REPORT_PAGE if self.has_report else None
        # a page stands where the Report would be, and its Record says `report export` did not write it
        self.not_report = self.has_report and ctx.report_by_export is False

    def report_link(self, text, anchor=None):
        """A place on the page that shows the findings (the Report, or the Draft report while its findings are
        the ones shown here) as a link, or the words alone while there is no such page."""
        if not self.words_page:
            return escape(text)
        return f'<a href="{escape(rel_href(PAGE, self.words_page, anchor))}">{escape(text)}</a>'

    def the_report(self, capital=True):
        """The words "The Report" as a link to it; for a page that `report export` did not write, the words
        that say so."""
        if self.not_report:
            words = NOT_REPORT[:1].upper() + NOT_REPORT[1:] if capital else NOT_REPORT
            return f'<a href="{escape(rel_href(PAGE, REPORT_PAGE))}">{escape(words)}</a>'
        return self.report_link("The Report" if capital else "the Report")

    def export_line(self):
        """What a page that is not the Report is, and the command that writes the Report."""
        return ("It stands where the Report would be, but cartoagent did not check it against the notebooks. "
                "To write the Report, type this in a terminal, in the folder that holds this page: "
                f"{style.copy_control(EXPORT)}")

    def draft_link(self, text="open it"):
        return f'<a href="{escape(rel_href(PAGE, DRAFT_PAGE))}">{escape(text)}</a>'

    def words(self, text, block=True):
        """A text of the Report's words or of runbook.yaml as HTML, with its {{num:}}, {{item:}} and {{claim:}}
        filled in: a number by the text the Report shows; a figure by its short name when it has one, else by
        its title in quotation marks, as a link to its place in the Report; a claim by its title."""
        parts = []

        def one(kind, rid):
            if kind == "num":
                shown = self.ctx.numbers.get(rid)
                parts.append(escape(shown) if shown else f'<span class="muted">{escape(self.ctx.not_found)}</span>')
            elif kind == "item":
                short = self.ctx.figure_short.get(rid)
                if short:
                    parts.append(self.report_link(_plain(short), "item-" + rid))
                else:
                    parts.append(f'“{self.report_link(_plain(self.ctx.figures.get(rid) or rid), "item-" + rid)}”')
            else:
                parts.append(f'“{self.report_link(_plain(self.ctx.claim_titles.get(rid) or rid), "claim-" + rid)}”')
            return _TOKEN.format(len(parts) - 1)

        md = replace_refs(text, one)
        href = self.ctx.links.for_text(PAGE)
        out = to_html(md, href=href, heading_shift=2) if block else inline(md, href)
        return Html(_TOKEN_RE.sub(lambda m: parts[int(m.group(1))], out))

    # -- 1

    def head(self):
        title = _text(self.meta.get("title")) or self.name
        out = [f"<h1>{inline(title)}</h1>", f'<p class="sub">Runbook <code>{escape(self.name)}</code></p>']
        note = self.not_run_note()
        if note:
            out.append(note)
        summary = _text(self.meta.get("summary"))
        if summary:
            out.append(f'<div class="answer">{self.words(summary)}</div>')
        return "\n".join(out)

    def not_run_note(self):
        """The note at the top while the file of a notebook does not hold the outputs of its run; '' otherwise."""
        lacking, never = self.ctx.not_run, self.ctx.never_run
        if not lacking:
            return ""
        n, m = len(lacking), len(self.ctx.notebooks)
        one = n == 1
        it = "it" if one else "them"
        results = bool(self.has_report or self.ctx.draft_shown)     # the page shows results further down
        # a notebook that nothing reads made nothing the Report shows: the findings stand without it
        apart = not self.ctx.not_run_required
        if len(never) == n:
            lead = "The notebook of this Runbook was never run:" if m == 1 else \
                f"{n} of {m} notebooks {'was' if one else 'were'} never run:"
            said = f"{'its file holds' if one else 'their files hold'} no outputs"
            if apart:
                said += (f". Nothing reads what {'it makes' if one else 'they make'}, so nothing in the Report "
                         f"rests on {it}")
            elif results:
                said += f", and the results below were not made by {it}"
        else:
            lead = f"{n} of {m} notebooks {'does' if one else 'do'} not hold the outputs of a run:"
            if apart:
                said = (f"{'its file shows' if one else 'their files show'} the code without all of what it "
                        f"gave. Nothing reads what {'it makes' if one else 'they make'}, so nothing in the "
                        f"Report rests on {it}")
            elif all((self.ctx.stored.get(rel) or {}).get("not_saved") for rel in lacking):
                said = (f"{'its' if one else 'their'} last run did not store its outputs, so the file may show "
                        "older ones" + (f", and the results below cannot be checked against {it}" if results
                                        else ""))
            else:
                said = ("some of the cells have no stored output"
                        + (f", so the results below cannot be checked against {it}" if results else ""))
        said += f". To run {it}:"
        return (f'<p class="draftnote" id="notrun"><b>{escape(lead)}</b> {escape(said)} '
                f"{style.copy_control(RUN_NEVER_RUN.format(name=self.name))}</p>")

    def run_badge(self, notebook):
        """The small mark beside a notebook whose file does not hold its outputs; '' for any other."""
        if notebook in self.ctx.never_run:
            return '<span class="badge notrun">not run</span>'
        if notebook in self.ctx.not_run:
            if (self.ctx.stored.get(notebook) or {}).get("not_saved"):
                return '<span class="badge notrun">outputs not stored</span>'
            return '<span class="badge notrun">outputs missing</span>'
        return ""

    # -- 2

    def prompt_shown(self):
        """The prompt itself, for a Runbook whose prompt has no summary bullets: the whole of the first prompt
        file when it is short, else its first paragraph, as a quote. Empty when it cannot be read."""
        from cartoagent.pages import prompt_page
        p = self.ctx.prompt
        try:
            text = (self.root / p["files"][0]).read_text(encoding="utf-8")
        except (OSError, ValueError, IndexError):
            return ""
        cut = len(prompt_page.asked_text(text)) > PROMPT_SHOWN
        quoted = prompt_page.asked_quote(text, first_only=cut)
        if not quoted:
            return ""
        more = len(p["files"]) - 1
        said = ["The prompt goes on."] if cut else []
        if more:
            said.append("One more prompt followed it." if more == 1 else f"{more} more prompts followed it.")
        return (f'<div class="asked-prompt">{to_html(quoted, href=prompt_page.no_links)}</div>'
                + (f'<p class="muted small">{escape(" ".join(said))}</p>' if said else ""))

    def datasets(self):
        """Where the data came from: each Alias of runbook.yaml `datasets:` with the full address of its
        Catalog, and its Samples when runbook.yaml names them. '' when runbook.yaml names no Dataset."""
        rows = []
        for d in datasets_of(self.meta):
            if d["address"]:
                where = f"read from <code>{escape(d['address'])}</code>"
            elif d["id"]:
                where = f"CartoStore id <code>{escape(d['id'])}</code> ({escape(NO_ADDRESS)})"
            else:
                where = escape(LOCAL_DATASET)
            n = len(d["samples"])
            samples = f"; Sample{'' if n == 1 else 's'}: {escape(', '.join(d['samples']))}" if n else ""
            rows.append(f"<b>{escape(d['alias'])}</b>, {where}{samples}")
        if not rows:
            return ""
        if len(rows) == 1:
            return f'<p class="small" id="datasets">Dataset examined: {rows[0]}</p>'
        return ('<p class="small" id="datasets">Datasets examined:</p><ul class="small">'
                + "".join(f"<li>{r}</li>" for r in rows) + "</ul>")

    def asked(self):
        p = self.ctx.prompt
        label = f' <span class="label">({escape(p["label"])})</span>' if p["label"] else ""
        out = [f'<section id="asked"><h2>What was asked{label}</h2>']
        if not p["files"]:
            out.append("<p>No prompt is saved with this Runbook yet. Save it as a Markdown file in "
                       "<code>prompts/</code> and name it under <code>prompt:</code> in "
                       "<code>runbook.yaml</code>.</p>" + self.datasets() + "</section>")
            return "\n".join(out)
        if p["summary"]:
            out.append("<ul>" + "".join(f"<li>{inline(b)}</li>" for b in p["summary"]) + "</ul>")
        else:
            out.append(self.prompt_shown())
        said = []
        if p["agent"]:
            said.append(f"Given to {escape(p['agent'])}")
        if p["date"]:
            said.append(("on " if said else "Prompt written on ") + escape(plain_date(p["date"])))
        if said:
            out.append(f'<p class="muted small">{" ".join(said)}.</p>')
        out.append(self.datasets())
        out.append(f'<p>To ask the same of your own data, copy <a href="{escape(rel_href(PAGE, PROMPT_PAGE))}">'
                   "the full prompt</a> and change the dataset and the names in it.</p>")
        out.append("</section>")
        return "\n".join(p for p in out if p)

    # -- 3

    def findings(self):
        out = ['<section id="findings"><h2>Findings</h2>']
        draft = self.ctx.draft_shown
        edited = (" The wording of the findings was changed after the Draft report was written, so the findings "
                  "are not repeated here. To write the Draft report again, type this in a terminal, in the folder "
                  f"that holds this page: {style.copy_control(EXPORT)}")
        if not self.has_report and not draft:
            out.append("<p>No findings yet. No Report has been exported yet. To export it, type this in a "
                       f"terminal, in the folder that holds this page: {style.copy_control(EXPORT)}</p>")
            if self.has_draft:
                out.append(f'<p class="small">A Draft report is waiting to be read: {self.draft_link()}.'
                           f"{edited}</p>")
            out.append("</section>")
            return "\n".join(out)
        if self.ctx.words_unknown:
            # neither the Report's words nor the Draft's are on record (context, 4)
            out.append(f"<p>{self.the_report()} has the findings. A Draft report with newer results "
                       f"is waiting to be read: {self.draft_link()}.{edited}</p>")
            if self.not_report:
                out.append(f"<p>{self.export_line()}</p>")
            out.append("</section>")
            return "\n".join(out)
        sections = [s for s in self.ctx.words.get("sections") or [] if isinstance(s, dict)] \
            if isinstance(self.ctx.words.get("sections"), list) else []
        if draft:
            last = ""
            if self.not_report:
                last = f" {self.the_report()} stands where the last Report would be."
            elif self.has_report:
                last = (f' The <a href="{escape(rel_href(PAGE, REPORT_PAGE))}">last Report</a> was written from '
                        "older results.")
            out.append('<p class="draftnote"><b>These findings are a draft.</b> They are the findings of the Draft '
                       f"report ({self.draft_link()}). The agent has not read all of them again against the "
                       "results, so the wording and the numbers may still change. Do not quote them yet."
                       f"{last}</p>")
        # Not settled either: findings whose results the notebooks did not make, and findings shown on a page
        # that `report export` did not write. They are shown the way a Draft's are, without their status.
        # A notebook that nothing reads (exploration) is said at the top and leaves the findings as they are.
        unsure = not draft and bool(self.ctx.not_run_required or self.not_report)
        if unsure:
            if self.ctx.not_run_required:
                # "again" only when there is a Report: a page that `report export` did not write is none
                again = "" if self.not_report else " again"
                why = ("The notebooks that should have made the results behind them do not hold the outputs of "
                       "a run (see the note at the top of this page), so nobody can check or repeat them yet. "
                       "Do not quote them until the notebooks have been run and the Report has been exported"
                       f"{again}.")
            else:
                why = ("The Report has not been written by cartoagent report export, so nothing has checked "
                       "them against the notebooks. Do not quote them yet.")
            out.append(f'<p class="draftnote"><b>These findings are not confirmed.</b> {escape(why)}</p>')
        # what the label on a finding means, and that the names on the figures are drafts, before the first
        # finding that shows them
        seen = {str(c.get("status") or "").strip().lower() for c in self.ctx.claims}
        notes = [] if draft or unsure else \
            [f"{STATUS_LABEL[s]}: {STATUS_MEANS[s]}." for s in STATUS_LABEL if s in seen]
        if (self.ctx.claims or sections) and draft_names(self.root, self.meta):
            notes.append("The names of factors and clusters on the figures are drafts: the agent wrote them from "
                         "the genes of each one, and nobody has approved them yet.")
        if notes:
            out.append(f'<p class="muted small">{" ".join(escape(n) for n in notes)}</p>')
        for c in self.ctx.claims:
            cid = str(c["id"])
            status = str(c.get("status") or "").strip().lower()
            word = STATUS_LABEL.get(status)
            badge = f'<span class="badge {escape(status)}">{escape(word)}</span>' if word else ""
            if draft:       # the status is settled only when the agent has read the finding again
                badge = '<span class="badge">Draft</span>'
            elif unsure:    # and only when the notebooks made the results and the export wrote the Report
                badge = f'<span class="badge">{escape(NOT_CONFIRMED)}</span>'
            title = _text(c.get("title")) or cid
            body = self.words(c["statement"]) if _text(c.get("statement")) else ""
            out.append(f'<div class="finding"><h3>{badge}{self.words(title, block=False)}</h3>{body}</div>')
        shown = len(self.ctx.claims)
        for s in sections:
            title = _text(s.get("title"))
            text = _text(s.get("text"))
            if not (title or text):
                continue
            shown += 1
            out.append('<div class="finding">' + (f"<h3>{self.words(title, block=False)}</h3>" if title else "")
                       + (str(self.words(text)) if text else "") + "</div>")
        if draft:
            if not shown:
                out.append("<p>The Draft report has no findings yet.</p>")
            out.append(f"<p>{self.report_link('The Draft report')} has the figures and the evidence for each "
                       "finding, and says what changed.</p></section>")
            return "\n".join(out)
        if not shown:
            out.append("<p>The Report has no findings yet.</p>")
        if self.not_report:
            out.append(f"<p>There is no Report yet. In its place is {self.the_report(capital=False)}. "
                       f"{self.export_line()}</p>")
        else:
            out.append(f"<p>{self.the_report()} has the figures and the evidence for each finding.</p>")
        if self.has_draft:
            out.append('<p class="small">A Draft report with newer results is waiting to be read: '
                       f"{self.draft_link()}."
                       + ("" if self.not_report else " Quote only the Report until the agent has read the changed "
                          "findings again.") + "</p>")
        out.append("</section>")
        return "\n".join(out)

    # -- 4

    def steps(self):
        order = self.ctx.run_order()
        out = ['<section id="steps"><h2>How the analysis was done</h2>']
        if not order:
            out.append("<p>This Runbook has no notebooks yet. Each step of an analysis is a notebook; ask the agent "
                       "to add the first one.</p></section>")
            return "\n".join(out)
        out.append("<p>Each step is a notebook. To open one in JupyterLab, type the line under it in a terminal, "
                   f"in the folder that holds this page (<code>{escape(self.name)}</code>).</p>")
        try:                    # while a display item waits to be accepted: where its image is (the review page)
            from cartoagent import item_review
            waiting = item_review.front_note(self.root, self.meta)
        except Exception:                               # noqa: BLE001  (the note never costs the part)
            waiting = ""
        if waiting:
            out.append(waiting)
        report = self.ctx.report_notebook
        lis = []
        if report:
            lis.append(f'<li class="start"><p><b>Start here: the Report notebook.</b>{self.run_badge(report)} '
                       "Its first cell lists the steps below, each linked to its notebook.</p>"
                       f'<p class="open">{style.copy_control("cartoagent notebook open " + report)}</p></li>')
        for nb in order:
            if nb == report:
                continue
            unit = self.ctx.unit(nb)
            if unit.startswith("items/"):
                number, title = None, f"Display item {posixpath.basename(unit)}"
            else:
                number = step_number(unit)
                title = step_title(self.ctx.title(nb) or posixpath.basename(nb)[:-len(".ipynb")], number)
            n = f'<span class="n">{escape(number)}</span>' if number else '<span class="n"></span>'
            result = self.ctx.steps.get(nb)
            lis.append(f"<li><p>{n}<b>{inline(title)}</b>{self.run_badge(nb)}</p>"
                       + (f'<p class="result">{self.words(result, block=False)}</p>' if result else "")
                       + f'<p class="open">{style.copy_control("cartoagent notebook open " + nb)}</p></li>')
        out.append(f'<ol class="steps">{"".join(lis)}</ol></section>')
        return "\n".join(out)

    # -- 5

    def run_again(self):
        rows = "".join(f"<dt>{style.copy_control(line)}</dt><dd>{escape(said)}</dd>" for line, said in RUN_AGAIN)
        return ('<section id="again"><h2>Run it again</h2>'
                "<p>Type these in a terminal, in the folder that holds this page.</p>"
                f'<dl class="cmds">{rows}</dl></section>')

    # -- 6

    def asks(self):
        given = self.meta.get("asks")
        asks = [t for t in (_text(a) for a in (given if isinstance(given, list) else [given])) if t]
        if not asks:
            fid = next(iter(self.ctx.figures), None)
            figure = None
            if fid is not None:
                figure = self.ctx.figure_short.get(fid) or f"the figure “{_plain(self.ctx.figures[fid])}”"
            claim = next((_text(c.get("title")) for c in self.ctx.claims if _text(c.get("title"))), None)
            steps = [n for n in self.ctx.run_order() if n != self.ctx.report_notebook]
            asks = default_asks(self.name, figure, claim, steps[0] if steps else None)
        pairs = [split_ask(a, self.name) for a in asks]
        lis = "".join(f"<li>{style.copy_other(inline(shown), full)}</li>" for shown, full in pairs)
        return ('<section id="ask"><h2>Things to ask the agent</h2>'
                "<p>Give the agent a sentence like one of these. Start each with: "
                f"<b>{escape(ask_prefix(self.name))}</b> … The agent then knows which Runbook you mean. "
                "The “copy” control beside a sentence copies it with these words in front.</p>"
                f'<ul class="asks">{lis}</ul>'
                f"<p>{GUIDE_OPEN}How to work with an agent on a Runbook: <code>{escape(GUIDE_DOC)}</code> in the "
                f"cartoagent checkout.{GUIDE_CLOSE}</p></section>")

    # -- the whole page

    def text(self, problems=None):
        """The page. A part that raises is left out, and named in `problems` when a list is given, so that the
        command that writes the page says so."""
        css = CSS + ("\n" + CSS_NOT_RUN if self.ctx.not_run else "")
        parts = [f"<style>\n{css}\n</style>", self.head()]
        named = (("What was asked", self.asked), ("Findings", self.findings),
                 ("How the analysis was done", self.steps), ("Run it again", self.run_again),
                 ("Things to ask the agent", self.asks))
        for name, part in named:
            try:
                parts.append(part())
            except Exception as e:                      # noqa: BLE001  (the other parts are still written)
                if problems is not None:
                    problems.append(f"{PAGE}: the part “{name}” was left out: {type(e).__name__}: {e}")
        title = _plain(_text(self.meta.get("title")) or self.name)
        body = style.sized("\n".join(p for p in parts if p), PAGE, self.root)
        # while the findings shown are the Draft's, the bar links the Draft report: the page with those numbers
        return style.page(title, body, PAGE, self.name, current="front", root=self.root,
                          draft=bool(self.ctx.draft_shown and self.has_draft), report=not self.not_report)


def render(ctx, problems=None):
    """The text of the Front page of the Runbook of `ctx` (a `context.Context`). `problems`: a list that gets
    one line for each part that could not be made."""
    return _Front(ctx).text(problems)


def page(root, ctx=None):
    """The text of the Front page of a Runbook folder. Nothing is written."""
    if ctx is None:
        from cartoagent.pages.context import Context
        ctx = Context(root)
    return render(ctx)
