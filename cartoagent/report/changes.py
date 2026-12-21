"""What is not in order behind a Report, found from what is on disk (ADR 0024): the warnings of an export.

    problems(root, collected, claims, status, missing)   the findings, each with the claims it stands behind
    no_recorded_basis(root, collected, claims)            saved files a claim rests on that have no Record
    records_elsewhere(root)                               the Records that Judgement commands wrote elsewhere

Nothing is run and nothing is written. File times are never used. Nothing here stops a page or changes its
name: `cartoagent report export` always writes the Report, prints these findings as warnings and shows them in
the warnings block of the page, each with the command that fixes it. What changed since the last round (numbers
that moved, claims whose words or status changed) is another thing: `cartoagent.report.history.diff` finds it
from the round snapshots.

A finding is {"kind", "what", "now", "message", "claims"} (`shapes.finding_problems`). The two kinds:

 1. `number-gone`: a number the Report quotes was collected as MISSING (its table, column or row is not
    there). The page shows MISSING for it.
 2. `not-clean`: one finding for each required notebook that is out of date, fails or does not keep to its
    needs / makes list; for each Display item whose item.json does not say `verified` or whose newest rebuild
    differs; and for each made file a claim reads that the status lists as not good to read, when it was
    changed by hand after its notebook made it or when no finding names the notebook that makes it.
    Exploration notebooks do not count.

`claims` of a finding: the ids of the claims (shapes.LEAD_ID for the lead text, sections and questions) whose
numbers and figures it reaches: a notebook reaches a claim when it makes what the claim reads, directly or
through other notebooks. An empty list: it reaches no claim (the Report notebook itself, for one).

A claim rests on a Judgement file when a cell `nb.judgement(path, claims=[...])` names it (claims=None: every
claim, not the lead), when one of its own numbers or figures is read from the file, or when a notebook behind
its numbers and figures needs the file (`no_recorded_basis` uses this).
"""

import json
import os
from pathlib import Path

from cartoagent import record_index
from cartoagent.notebook import status as nbstatus
from cartoagent.report import claims as C
from cartoagent.report import shapes

_BY_HAND = "changed-by-hand"
# why a made file is not good to read (NBK.FILE_REASONS), as the finding says it: (short, in a sentence)
_NOT_GOOD = {"changed-by-hand": "changed by hand", "step-edited": "its step was edited",
             "input-changed": "an input changed", "not-run-clean": "not made in a Clean run", "missing": "missing"}
_NOT_GOOD_LINE = {"changed-by-hand": "was changed by hand after its notebook made it",
                  "step-edited": "was made by a step that was edited since, or is no longer there",
                  "input-changed": "was made from a file that has changed since",
                  "not-run-clean": "was not made in a Clean run",
                  "missing": "is not there"}
# a file whose own cell was not edited: it waits for a run because a cell above its cell changed (the status
# gives `cause: "cell-above-changed"` beside the reason `step-edited`)
_ABOVE_CHANGED = "cell-above-changed"
_WAITS = ("the cell that makes it waits for a run",
          "was made by a cell that has not been run since a cell above it changed")


def _finding(kind, what, now, message):
    return {"kind": kind, "what": str(what), "now": None if now is None else str(now),
            "message": " ".join(str(message).split()), "claims": []}


def _figure_files(fig):
    return [p for p in (fig.get("path"), fig.get("image")) if isinstance(p, str) and p]


# ------------------------------------------------------------------------------------------------ what a claim rests on

class _Ground:
    """The Runbook and the collected file read once, for the claims of one call."""

    def __init__(self, root, collected, claims, status=None):
        self.st = nbstatus.load(root)
        self.root = self.st.root
        self.collected = collected if isinstance(collected, dict) else {}
        self.claims = claims
        self.numbers = self.collected.get("numbers") or {}
        self.figures = {f["id"]: f for f in self.collected.get("figures") or [] if isinstance(f, dict) and "id" in f}
        self.judgements = [j for j in self.collected.get("judgements") or [] if isinstance(j, dict)]
        self.ids = [c["id"] for c in claims.get("claims") or []]
        self.status = status if isinstance(status, dict) else None
        self._quoted, self._files, self._makers, self._rests = {}, {}, {}, {}
        self._older = None

    def quoted(self, cid):
        if cid not in self._quoted:
            self._quoted[cid] = C.quoted(self.claims, cid)
        return self._quoted[cid]

    def files(self, cid):
        """The files the numbers and figures of a claim are read from, relative to the Runbook."""
        if cid not in self._files:
            q, out = self.quoted(cid), []
            for nid in q["numbers"]:
                n = self.numbers.get(nid)
                if isinstance(n, dict) and isinstance(n.get("tsv"), str):
                    out.append(n["tsv"])
            for fid in q["figures"]:
                if fid in self.figures:
                    out += _figure_files(self.figures[fid])
            self._files[cid] = list(dict.fromkeys(out))
        return self._files[cid]

    def makers(self, cid):
        """The notebooks that make what a claim reads, directly or through other notebooks."""
        if cid not in self._makers:
            out = list(nbstatus.makers_behind(self.root, self.files(cid), self.st))
            for fid in self.quoted(cid)["figures"]:
                nb = (self.figures.get(fid) or {}).get("notebook")
                if isinstance(nb, str) and nb not in out:
                    out.append(nb)
            self._makers[cid] = out
        return self._makers[cid]

    def older(self):
        """{Judgement file: its note} for the Judgements the notebook status calls older than their basis."""
        if self._older is None:
            notes = (self.status or {}).get("notes") if self.status is not None else \
                nbstatus.judgements_older(self.root, self.st)
            self._older = {n["path"]: n for n in notes or []
                           if isinstance(n, dict) and n.get("note") == nbstatus.JUDGEMENT_OLDER and n.get("path")}
        return self._older

    def rests_on(self, cid):
        """{Judgement file: its Record or None} for the Judgement files a claim rests on, in the order met."""
        if cid in self._rests:
            return self._rests[cid]
        out = {}
        for j in self.judgements:
            named = j.get("claims")
            if isinstance(j.get("path"), str) and ((named is None and cid != shapes.LEAD_ID) or cid in (named or [])):
                out[j["path"]] = j.get("record")
        reached = list(self.files(cid))
        for rel in self.makers(cid):
            n = self.st.by_rel.get(rel)
            if n is not None:
                reached += nbstatus._needed_files(self.st, n)
        cells = {j.get("path"): j.get("record") for j in self.judgements}
        for f in dict.fromkeys(reached):
            if f not in out and not f.endswith(nbstatus.RECORD_SUFFIX) and self.st.sha(f) is not None \
                    and self.st.is_judgement(f):
                out[f] = cells.get(f) or (self.older().get(f) or {}).get("record")
        self._rests[cid] = out
        return out


def records_elsewhere(root, state=None):
    """{file: its Record}, both relative to the Runbook, for every file that a Record anywhere in the Runbook
    lists among its outputs, when that Record was written by a Judgement command (`annotate apply`,
    `annotate verify`, `names ...`, `roi review`); of several Records the newest. This is how the Record of a
    Names table is found: `annotate apply --names-out` is typed in the shell and writes its Record beside the
    annotations, not beside the Names table, so the folder of the table holds none. The paths of a Record may
    be relative to the Runbook, to the folder the command was typed in, or to the Record's own folder
    (`status._record_paths` gives each place). The same Records are read by `status.judgements_older`."""
    st = state or nbstatus.load(root)
    newest = {}
    for base, dirs, files in os.walk(st.root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in nbstatus._NO_RECORDS_IN)
        for name in sorted(files):
            if not name.endswith(nbstatus.RECORD_SUFFIX):
                continue
            rp = Path(base) / name
            rec = record_index._load_json(rp)
            if not isinstance(rec, dict):
                continue
            key = record_index._cmd_key(rec.get("argv") or [])
            if not any(key[:len(c)] == c for c in nbstatus.JUDGEMENT_COMMANDS):
                continue
            when = str(rec.get("time") or "")
            for o in rec.get("outputs") or []:
                # the file in THIS Runbook: a Record typed in the folder above names the same file of the
                # folder it was written in first, which is another file once the Runbook was copied
                file = next((p for p in nbstatus._record_paths(st, rec, rp.parent, o)
                             if st.root in p.parents and p.is_file()), None)
                if file is not None and file != rp and (file not in newest or when >= newest[file][0]):
                    newest[file] = (when, rp)
    return {file.relative_to(st.root).as_posix(): rp.relative_to(st.root).as_posix()
            for file, (_, rp) in newest.items()}


def no_recorded_basis(root, collected, claims):
    """{Judgement file: [the ids that rest on it]} for the Judgement files a claim (or the lead text) rests on
    that have no Record naming what they were made from: no Record at all, or one that stores no input with
    its hash. For such a file the notebook status cannot say that it is older than what it was made from. The
    export says so on the page and prints it (`export.no_basis_lines`). Nothing is run or written.

    The Record is the one the cell of the Report notebook found beside the file; when it found none (or one
    without a basis), the Record a Judgement command wrote elsewhere in the Runbook (`records_elsewhere`):
    the notebook status compares that Record's basis (`status.judgements_older`), so a change of the evidence
    is found for it and the file is not named here."""
    g = _Ground(root, collected, claims)
    out, elsewhere = {}, None
    for cid in g.ids + [shapes.LEAD_ID]:
        for path, record in g.rests_on(cid).items():
            if path in out:
                out[path].append(cid)
            elif not record or not C.judgement_basis(g.root, record, g.st):
                if elsewhere is None:
                    elsewhere = records_elsewhere(g.root, g.st)
                other = elsewhere.get(path)
                if not other or not _stores_basis(g.st, other):
                    out[path] = [cid]
    return out


def _stores_basis(st, record):
    """Whether the Record `record` (relative to the Runbook) stores, with its hash, at least one input file
    that is on disk: then `status.judgements_older` can compare it."""
    rp = st.root / record
    rec = record_index._load_json(rp)
    if not isinstance(rec, dict):
        return False
    return any(p.is_file() for _, text, _, _ in nbstatus._basis(rec.get("inputs"))
               for p in nbstatus._record_paths(st, rec, rp.parent, text))


# ------------------------------------------------------------------------------------------------ not clean

def _item_status(g, row):
    """What is not in order with the Display item of an item notebook's row: text, or None."""
    try:
        item = json.loads((g.root / row["unit"] / "item.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(item, dict) or item.get("format_version") != 2:
        return None
    if item.get("status") != "verified":
        return str(item.get("status") or "unchecked")
    if row.get("check_state") == "unchecked":
        return "its newest rebuild differs from the kept image"
    return None


def _not_clean(g, status):
    """(findings about notebooks and items as [(notebook, finding)], {a made file that is not good to read:
    (reason, the notebook that makes it or None, finding)})."""
    about, not_good = [], {}
    report_nb = f"{shapes.SUMMARY_DIR}/{shapes.NOTEBOOK_FILE}"
    for row in (status or {}).get("notebooks") or []:
        if not isinstance(row, dict) or row.get("exploration"):
            continue
        rel, cats = row.get("notebook"), row.get("categories") or []
        why = None
        if "fails" in cats:
            why = "fails to run"
        elif row.get("out_of_date"):
            why = "is out of date"
        elif "undeclared" in cats:
            why = "does not keep to its needs / makes list"
        if why and rel == report_nb and why == "is out of date":
            # the export has just run the Report notebook: it is out of date only because something it reads
            # is, and running it again by itself changes nothing
            about.append((rel, _finding("not-clean", rel, why,
                                        f"the Report notebook {rel} is out of date because something it reads "
                                        "is not in order (see `cartoagent notebook status`). The export runs "
                                        "this notebook itself: fix what the other warnings name, then export "
                                        "again")))
        elif why:
            about.append((rel, _finding("not-clean", rel, why,
                                        f"the notebook {rel} {why}; run `cartoagent notebook run {rel}` (see "
                                        "`cartoagent notebook status`), then export again")))
        if row.get("kind") == "items":
            said = _item_status(g, row)
            if said:
                name = str(row.get("unit") or rel).split("/")[-1]
                about.append((rel, _finding("not-clean", row.get("unit") or rel, said,
                                            f"the Display item {name} is not verified ({said}); run `cartoagent "
                                            f"figures verify {name}`, then export again")))
    for r in (status or {}).get("results") or []:
        if not isinstance(r, dict) or not r.get("path") or r.get("detail") not in _NOT_GOOD:
            continue
        made_by = r.get("made_by") if "/" in str(r.get("made_by") or "") else None
        again = f"run `cartoagent notebook run {made_by}` to make it again" if made_by \
            else "make it again with its notebook"
        said, line = _NOT_GOOD[r["detail"]], _NOT_GOOD_LINE[r["detail"]]
        if r["detail"] == "step-edited" and r.get("cause") == _ABOVE_CHANGED:
            said, line = _WAITS
        not_good[r["path"]] = (r["detail"], made_by,
                               _finding("not-clean", r["path"], said,
                                        f"{r['path']} {line}; {again}, then export again"))
    return about, not_good


# ------------------------------------------------------------------------------------------------ problems

def problems(root, collected, claims, status, missing=None):
    """What is not in order behind the Report, as a list of findings (the module text has the kinds and the
    shape). An empty list: nothing to warn about.

    collected: the collected file as a dict; claims: what `claims.load` gave; status: what
    `cartoagent.notebook.status.judge(root)` gave, read after the run that wrote the collected file; missing:
    {number id: why} for the numbers collected as MISSING (`collect.missing_numbers`)."""
    g = _Ground(root, collected, claims, status)
    about, not_good = _not_clean(g, status)
    ids = g.ids + [shapes.LEAD_ID]
    out = []
    for nid, why in (missing or {}).items():
        f = _finding("number-gone", nid, "MISSING",
                     f"the number {nid} could not be read ({why}); the page shows MISSING for it. Point its cell "
                     "at the right table, row and column, or reword what quotes it, then export again")
        f["claims"] = [cid for cid in ids if nid in g.quoted(cid)["numbers"]]
        out.append(f)
    named = set()
    for rel, f in about:
        f["claims"] = [cid for cid in ids if rel in g.makers(cid)]
        named.add(rel)
        out.append(f)
    for path, (reason, made_by, f) in not_good.items():
        # a file that is not good to read: named by itself when it was changed by hand, or when no finding
        # names the notebook that makes it; and only when a claim reads it
        readers = [cid for cid in ids if path in g.files(cid)]
        if readers and (reason == _BY_HAND or made_by not in named):
            f["claims"] = readers
            out.append(f)
    if status is not None and status.get("clean") is False and not about and not not_good:
        out.append(_finding("not-clean", str(status.get("runbook") or "runbook"), "not clean",
                            "the Runbook is not clean; see `cartoagent notebook status`"))
    seen, unique = set(), []
    for f in out:
        key = (f["kind"], f["what"], f["now"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


__all__ = ["problems", "no_recorded_basis", "records_elsewhere"]
