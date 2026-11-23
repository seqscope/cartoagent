"""Finding the substantial changes of a Report from what is on disk (ADR 0015): what makes the next export a
Draft report until the agent has re-checked.

    pending(root, collected, claims, checks, status)   the findings, per claim and for the whole Report
    state(root, collected, claims, claim_id)           what a claim rests on now: what a re-check stores
    data_sha256(root, paths)                           the data hash of a figure, flow or table
    data_options(params)                               the parameters of a Record that are not drawing options
    DRAWING_OPTIONS                                    the written list of drawing options

Nothing is run and nothing is written. File times are never used. The shapes (a finding, the result of
`pending`, the state of a claim) are written in `cartoagent.report.shapes`.

`pending` compares the collected file of the Report notebook's last run, claims.yaml and the notebook status
with the newest re-check of each claim that takes a Draft mark off (`shapes.last_check`: the agent's). The
lead text, sections and questions are one more entry with the id `lead`; it has no status.

The five kinds of change, and the rules that are decisions of this module:

 1. A quoted number. `number-changed`: the text as displayed is not the text stored at the check (a change
    past the displayed digits is not a finding). `number-gone`: the number was collected as MISSING, or the
    words quote a number that no cell gives; found with or without a check, and no re-check clears it.
    `number-source-changed`: the same text, read from another table, row or column. `quotes-changed`: the
    claim quotes a number or figure it did not quote at the check, or no longer quotes one.
 2. A figure's data, `figure-data-changed`: the data hash of the figure (also of a flow, and of a table shown
    in full) is not the one stored at the check. The data hash is worked out from what
    `cartoagent.notebook.status.made_from` gives for the figure's file (for a flow: its JSON and its image):
      - a kept file of a Display item, or a file a step wrote: the (path, sha256) of every file it was made
        from that is not a saved script, as stored when it was made; the Dataset entries; and, for every
        Record behind it, the parameters that are not drawing options (`data_options`). For the Record of a
        cartoagent command only its `params` are read. For the Record of a saved script (nb.script) the hash
        of the script and its command line without `--out` are read too, whole: a script need not put what
        it was called with into `params`, so any edit of the script or of its options counts as a change of
        the data, which can only be too often. The files are the ones the step and the steps behind it in
        the same notebook read; a change further back shows through the content hash of the file read.
      - a file its notebook lists in `makes` and no step wrote (Free cell code): the hash of that notebook's
        code and of every file it needs, as they are now. So it counts as changed whenever the code or an
        input changed, which can only be too often.
      - a file no notebook makes (a hand-made input): the hash of its own content.
    The image's pixels are never compared: an image made again from the same data is not a finding.
    Working files that are not there: a Record under a folder that is never tracked (`cache/`) is not saved
    with the Runbook, so a copy that was handed over may lack it. Its absence is not a change of the data.
    When the hash differs and such a Record is missing, or when the stored hash is the one of a copy that
    lacked them, there is no finding: the figure cannot be compared here, and `pending` says so in a plain
    line (`notes`). What can only be missed then is a change that came together with the loss of the working
    files; a run of the notebook writes them again, and the comparison is whole again.
 3. A Judgement. A claim rests on a Judgement file when a cell `nb.judgement(path, claims=[...])` names it
    (claims=None: every claim, not the lead), when one of its own numbers or figures is read from the file,
    or when a notebook behind its numbers and figures needs the file. `judgement-changed`: the file's content
    is not the content stored at the check, the claim did not rest on the file then, or it rested on the file
    then and does not now (a `nb.judgement` cell taken out or pointed elsewhere). `judgement-older`:
    the notebook status says the Judgement is older than its basis, and the present hash of a changed basis
    file is not the hash stored for it at the check (none stored: a finding). So a re-check clears it and a
    second change of the basis brings it back. A Judgement older than its basis that no claim rests on goes
    to the whole-Report list, where only making the Judgement again clears it. A basis that is not found is
    a note of the status, not a finding. `judgement-older` needs the Record the Judgement command wrote: a
    Judgement file with no Record of what it was made from (`no_recorded_basis`) can only be found as
    `judgement-changed`, and the export says so on the page.
 4. A status. `status-by-hand`: the status in claims.yaml is not the one stored at the check. `never-checked`:
    no re-check by the agent is stored (a new claim, a renamed id, or one only the user checked); for such a
    claim only this, `number-gone` and `not-clean` are found, because there is nothing to compare with.
    `claim-removed` (whole Report): an id with stored re-checks that is no longer in claims.yaml and is not
    noted as taken out on purpose by the agent (`shapes.removed_ids`).
 5. Anything not clean, `not-clean`; no re-check clears it. One finding for each required notebook that is
    out of date, fails or does not keep to its needs / makes list; for each Display item whose item.json does
    not say `verified` or whose newest rebuild differs; and for each made file a claim reads that the status
    lists as not good to read, when it was changed by hand after its notebook made it or when the finding
    about its notebook is not on the claim already. A finding about a notebook marks the claims whose numbers
    and figures that notebook makes, directly or through other notebooks; one that reaches no claim (the
    Report notebook itself, for one) goes to the whole-Report list. Exploration notebooks do not count. A
    number whose table was changed by hand gives no finding of kind 1, and a figure whose file is not good to
    read (changed by hand, or its step edited and not run again) gives none of kind 2: what the disk shows
    was not made by the notebooks as they are, so it is found here and compared after they have run again.
    A collected file that no Clean run wrote is a finding of the whole Report.

Not findings: a caption or a title, a reworded claim that quotes what it quoted, the order of the claims, a
new tool version, Free cell code as such, a basis that is not found, a result kept as not reproducible.
"""

import hashlib
import json
import os
from pathlib import Path

from cartoagent import record_index, tools
from cartoagent.notebook import status as nbstatus
from cartoagent.report import claims as C
from cartoagent.report import shapes

# The drawing options: parameters of a step's Record that change how a figure looks and not what it shows.
# Every other parameter counts as data, so an option that is missing here makes a Draft too often, and one
# wrongly here hides a change of the data. Names are compared in lower case with `-` read as `_`.
# The bare name `color` is not on the list: for `plot crosstab --style dot` it says which quantity the dots show.
DRAWING_OPTIONS = (
    "colors", "cmap", "background_color", "scale_bar_color", "opacity",              # colours
    "dpi", "cell_mm", "panel_mm", "print_width_mm", "facet_height",                  # size
    "font_size", "text_pt",                                                          # fonts
    "legend", "legend_ncol", "legend_title", "legend_merge",                         # legend
    "title", "titles",                                                               # title
    "xlabel", "ylabel", "letters", "first_letter",                                   # labels
    "scale_bar", "scalebar", "no_scalebar_label",                                    # scale bar
    "svg", "format",                                                                 # output format
)

# What a Record's `params` say about the run itself and not about the data: how long the step took. Many
# commands write it, and it differs at every run, so counting it would make every figure "made again from
# different data" each time its notebook is run.
RUN_FACTS = ("elapsed_s",)

_OUT_OPTIONS = ("--out", "-o")                # where a step writes to: not data
_SHORT = 12                                   # characters of a hash shown in a finding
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
_NO_BASELINE = ("never-checked", "number-gone", "not-clean")


# ------------------------------------------------------------------------------------------------ small helpers

def _canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _sha(obj):
    return hashlib.sha256(_canonical(obj).encode("utf-8")).hexdigest()


def _short(sha):
    return sha[:_SHORT] if isinstance(sha, str) and sha else "not there"


def _finding(kind, what, was, now, message):
    return {"kind": kind, "what": str(what), "was": None if was is None else str(was),
            "now": None if now is None else str(now), "message": " ".join(str(message).split())}


def _add(found, finding):
    """Put a finding on a list unless one with the same kind, subject and values is there."""
    key = shapes.cleared(finding)
    if not any(shapes.cleared(f) == key for f in found):
        found.append(finding)


def _where(claim_id):
    return "the lead text" if claim_id == shapes.LEAD_ID else f"claim {claim_id}"


# ------------------------------------------------------------------------------------------------ the data hash

def data_options(params):
    """The parameters of a step's Record that count as data: every key of `params` that is not on the list
    DRAWING_OPTIONS and is not a fact about the run (RUN_FACTS: the time the step took). A key is compared in
    lower case, with `-` read as `_`."""
    if not isinstance(params, dict):
        return {}
    not_data = DRAWING_OPTIONS + RUN_FACTS
    return {str(k): v for k, v in params.items() if str(k).lower().replace("-", "_") not in not_data}


def _datasets(entries):
    rows = [{k: d.get(k) for k in ("alias", "sha256", "catalog_sha256")} for d in entries or [] if isinstance(d, dict)]
    return sorted(rows, key=_canonical)


def _script_args(argv):
    """The command line of a saved script without the place it writes to (`--out X`, `-o X`, `--out=X`)."""
    out, skip = [], False
    for a in [str(x) for x in argv or []]:
        if skip:
            skip = False
        elif a in _OUT_OPTIONS:
            skip = True
        elif not a.startswith(tuple(o + "=" for o in _OUT_OPTIONS)):
            out.append(a)
    return out


def _options(st, record):
    """The data options of one Record (relative to the Runbook), without the paths of this machine; None when
    the Record cannot be read. For the Record of a saved script: also the hash of the script and its command
    line, because a script need not put what it was called with into `params`."""
    rec = record_index._load_json(st.abs(record))
    if not isinstance(rec, dict):
        return None
    options = tools.relativize(data_options(rec.get("params")), st.root)
    script = rec.get("script")
    if isinstance(script, dict):
        return {"params": options, "script_sha256": script.get("sha256"),
                "args": tools.relativize(_script_args(rec.get("argv")), st.root)}
    return options


def _working(record):
    """Whether a Record lies in a folder that is never tracked (cache/ and the like): a working file, which a
    copy of the Runbook may have come without."""
    from cartoagent import runbook as rbmod
    return any(part in rbmod.UNTRACKED_DIRS for part in str(record).split("/")[:-1])


def _data_part(st, rel, cache):
    """What one file's data hash is worked out from (the module text says what, by the kind of the file)."""
    if rel in cache:
        return cache[rel]
    src = nbstatus.made_from(st.root, rel, state=st)
    if src["kind"] in ("item", "step"):
        part = {"path": rel,
                "files": sorted([f["path"], f.get("sha256")] for f in src["files"] if not f.get("script")),
                "datasets": _datasets(src["datasets"]),
                "options": sorted(([r, _options(st, r)] for r in src["records"]), key=_canonical)}
    elif src["kind"] in ("free-cell-code", "no-step"):
        part = {"path": rel, "code": src["code_sha256"],
                "files": sorted([f["path"], f.get("sha256")] for f in src["files"]),
                "datasets": _datasets(src["datasets"])}
    else:
        part = {"path": rel, "content": st.sha(rel)}
    cache[rel] = part
    return part


def data_sha256(root, paths, state=None, _cache=None):
    """The data hash of a figure, flow or table: one hash over what each of its files (`paths`, relative to
    the Runbook or absolute; for a flow its JSON and its image) was made from. It stays the same when a file
    is made again from the same data with other drawing options, and changes with an input file, a Dataset
    entry or a parameter that is not a drawing option. `state`: what
    `cartoagent.notebook.status.load(root)` gave."""
    st = state or nbstatus.load(root)
    cache = {} if _cache is None else _cache
    return _sha([_data_part(st, st.norm(p), cache) for p in paths if p])


def _without_working(parts):
    """(the parts of a data hash as a copy without its working files gives them, the working Records that are
    not there now): the options of every Record under a never-tracked folder read as None."""
    out, missing = [], []
    for part in parts:
        options = part.get("options")
        if isinstance(options, list):
            missing += [r for r, o in options if o is None and _working(r)]
            part = dict(part, options=[[r, None if _working(r) else o] for r, o in options])
        out.append(part)
    return out, missing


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
        self._data, self._quoted, self._files, self._makers, self._rests = {}, {}, {}, {}, {}
        self._older = None
        self.uncompared = {}        # {figure id: [claim ids]}: not compared, working files are missing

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

    def figure_state(self, fid):
        fig = self.figures[fid]
        image = fig.get("image") or (fig.get("path") if fig.get("kind") == "image" else None)
        return {"path": fig.get("path"),
                "data_sha256": data_sha256(self.root, _figure_files(fig), self.st, self._data),
                "image_sha256": self.st.sha(image) if image else None}

    def figure_without_working(self, fid):
        """(the data hash of a figure as a copy without its working files gives it, the working Records behind
        it that are not there now)."""
        parts = [_data_part(self.st, self.st.norm(p), self._data) for p in _figure_files(self.figures[fid]) if p]
        bare, missing = _without_working(parts)
        return _sha(bare), missing


def _lead_words(claims):
    """The lead text, sections and questions in the form `shapes.wording_sha256` reads."""
    return {"id": shapes.LEAD_ID, "statement": claims.get("lead"), "evidence": claims.get("sections") or [],
            "next": [q.get("text") for q in claims.get("questions") or [] if isinstance(q, dict)]}


def _state(g, cid):
    if cid == shapes.LEAD_ID:
        status, words = None, _lead_words(g.claims)
    else:
        c = C.claim(g.claims, cid)
        if c is None:
            raise KeyError(f"no claim '{cid}' in claims.yaml")
        status, words = c.get("status"), c
    q = g.quoted(cid)
    numbers = {}
    for nid in q["numbers"]:
        n = g.numbers.get(nid)
        if isinstance(n, dict):
            numbers[nid] = {"display": str(n.get("display")), "value": n.get("value"), "tsv": n.get("tsv"),
                            "row": n.get("row"), "col": n.get("col")}
    figures = {fid: g.figure_state(fid) for fid in q["figures"] if fid in g.figures}
    judgements = [{"path": path, "sha256": g.st.sha(path), "record": record,
                   "basis": C.judgement_basis(g.root, record, g.st)}
                  for path, record in g.rests_on(cid).items()]
    return {"status": status, "wording_sha256": shapes.wording_sha256(words), "numbers": numbers,
            "figures": figures, "judgements": judgements}


def state(root, collected, claims, claim_id):
    """What a claim (or, with shapes.LEAD_ID, the lead text) rests on now, in the shape a re-check stores
    (shapes.STATE_KEYS; `cartoagent.report.claims.record_check` takes it as `state`): its status, the hash of
    its words, each number it quotes as displayed with its table, row and column, each figure it quotes with
    its data hash and the hash of its image, and each Judgement file it rests on with its hash, its Record
    and the basis files of that Record with their hashes as they are now. A quoted number or figure that no
    cell of the Report notebook gives is left out. `collected` is the collected file as a dict, `claims` what
    claims.load gave."""
    return _state(_Ground(root, collected, claims), claim_id)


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
    its hash. For such a file `judgement-older` can never be found: only a change of the file itself is. The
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


# ------------------------------------------------------------------------------------------------ the five kinds

def _source_text(n):
    row = n.get("row")
    row = "no row filter" if row is None else (f"row {row}" if isinstance(row, int) else "row " + _canonical(row))
    return f"{n.get('tsv')}, {row}, column {n.get('col')}"


def _numbers(g, cid, last, by_hand):
    out, q = [], g.quoted(cid)["numbers"]
    stored = (last or {}).get("numbers") or {}
    for nid in q:
        cur, was = g.numbers.get(nid), stored.get(nid) if last else None
        was_text = was.get("display") if isinstance(was, dict) else None
        if not isinstance(cur, dict):
            out.append(_finding("number-gone", nid, was_text, None,
                                f"{_where(cid)} quotes the number {nid}, and no cell of the Report notebook gives it; "
                                f"add nb.number(\"{nid}\", ...) or reword the claim"))
            continue
        if cur.get("error") is not None or cur.get("display") == "MISSING":
            out.append(_finding("number-gone", nid, was_text, None,
                                f"the number {nid} cannot be read any more ({cur.get('error') or 'missing'}); "
                                "no re-check clears this: point its cell at the right row or reword the claim"))
            continue
        if last is None:
            continue
        if not isinstance(was, dict):
            out.append(_finding("quotes-changed", nid, None, "quoted",
                                f"{_where(cid)} now quotes the number {nid}, which it did not quote when it was last "
                                "checked"))
            continue
        if cur.get("tsv") in by_hand:
            continue                                        # found as not-clean: the disk was not made by a notebook
        if str(cur.get("display")) != str(was.get("display")):
            out.append(_finding("number-changed", nid, was.get("display"), cur.get("display"),
                                f"the number {nid} was {was.get('display')} when {_where(cid)} was last checked and "
                                f"is {cur.get('display')} now"))
        elif _canonical([cur.get("tsv"), cur.get("row"), cur.get("col")]) != \
                _canonical([was.get("tsv"), was.get("row"), was.get("col")]):
            out.append(_finding("number-source-changed", nid, _source_text(was), _source_text(cur),
                                f"the number {nid} still reads {cur.get('display')}, but it is now read from "
                                f"{_source_text(cur)} (it was {_source_text(was)})"))
    if last is not None:
        out += [_finding("quotes-changed", nid, "quoted", None,
                         f"{_where(cid)} no longer quotes the number {nid}, which it quoted when it was last checked")
                for nid in stored if nid not in q]
    return out


def _figures(g, cid, last, not_good):
    """`not_good`: the made files that are not good to read. A figure read from one gets no finding here: its
    stored hashes say nothing until its notebook has run again, and it is found as not clean."""
    out, q = [], g.quoted(cid)["figures"]
    stored = last.get("figures") or {}
    for fid in q:
        was = stored.get(fid)
        if not isinstance(was, dict):
            out.append(_finding("quotes-changed", fid, None, "quoted",
                                f"{_where(cid)} now quotes the figure {fid}, which it did not quote when it was last "
                                "checked"))
            continue
        fig = g.figures.get(fid)
        if fig is None or any(p in not_good for p in _figure_files(fig)):
            continue                # no cell gives it (the Report notebook fails for that), or not good to read
        now = g.figure_state(fid)
        if now["path"] != was.get("path"):
            out.append(_finding("figure-data-changed", fid, was.get("path"), now["path"],
                                f"the figure {fid} is now the file {now['path']} (it was {was.get('path')} when "
                                f"{_where(cid)} was last checked)"))
        elif now["data_sha256"] != was.get("data_sha256"):
            bare, missing = g.figure_without_working(fid)
            if bare == was.get("data_sha256"):
                continue            # stored on a copy without its working files: what is saved is the same
            if missing:
                g.uncompared.setdefault(fid, []).append(cid)
                continue            # working files are not there: no comparison, and no mark (see `pending`)
            out.append(_finding("figure-data-changed", fid, _short(was.get("data_sha256")),
                                _short(now["data_sha256"]),
                                f"the figure {fid} ({now['path']}) was made again from other data since "
                                f"{_where(cid)} was last checked: an input file, a Dataset, a saved script or an "
                                "option that is not a drawing option changed"))
    out += [_finding("quotes-changed", fid, "quoted", None,
                     f"{_where(cid)} no longer quotes the figure {fid}, which it quoted when it was last checked")
            for fid in stored if fid not in q]
    return out


def _older_findings(g, path, basis_stored):
    """The `judgement-older` findings of one Judgement file against the basis hashes stored at a check
    ({basis file: sha256}; empty when nothing is stored)."""
    out = []
    for b in (g.older().get(path) or {}).get("basis") or []:
        if not isinstance(b, dict) or b.get("detail") != "changed" or not b.get("path"):
            continue
        now, was = g.st.sha(b["path"]), basis_stored.get(b["path"])
        if now != was:
            out.append(_finding("judgement-older", path,
                                f"{b['path']} {_short(was)}" if was else None, f"{b['path']} {_short(now)}",
                                f"the saved file {path} is older than what it was made from: {b['path']} changed "
                                "after it was made, and that change has not been checked"))
    return out


def _judgements(g, cid, last):
    out = []
    stored = {j.get("path"): j for j in last.get("judgements") or [] if isinstance(j, dict)}
    for path in g.rests_on(cid):
        was, now = stored.get(path), g.st.sha(path)
        if was is None:
            out.append(_finding("judgement-changed", path, None, _short(now),
                                f"{_where(cid)} now rests on the saved file {path}, which was not among what it "
                                "rested on when it was last checked"))
            continue
        if now != was.get("sha256"):
            out.append(_finding("judgement-changed", path, _short(was.get("sha256")), _short(now),
                                f"the saved file {path} was changed since {_where(cid)} was last checked"))
        out += _older_findings(g, path, {b.get("path"): b.get("sha256") for b in was.get("basis") or []
                                         if isinstance(b, dict)})
    rests = g.rests_on(cid)
    out += [_finding("judgement-changed", path, _short(was.get("sha256")), None,
                     f"{_where(cid)} no longer rests on the saved file {path}, which it rested on when it was "
                     "last checked")
            for path, was in stored.items() if path and path not in rests]
    return out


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
        if why:
            about.append((rel, _finding("not-clean", rel, None, why,
                                        f"the notebook {rel} {why}; run `cartoagent notebook run {rel}` (see "
                                        "`cartoagent notebook status`), then export again")))
        if row.get("kind") == "items":
            said = _item_status(g, row)
            if said:
                name = str(row.get("unit") or rel).split("/")[-1]
                about.append((rel, _finding("not-clean", row.get("unit") or rel, None, said,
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
                               _finding("not-clean", r["path"], None, said,
                                        f"{r['path']} {line}; {again}, then export again"))
    return about, not_good


# ------------------------------------------------------------------------------------------------ pending

UNCOMPARED = ("could not be compared with the last check: this copy of the Runbook came without some of its "
              "working files (the cache folders), which hold part of the record of how it was made. No Claim is "
              "marked for that. A run of its notebook writes the working files again.")


def not_compared(root, collected, claims, checks, status):
    """One plain line for each figure that `pending` could not compare with the last check because working
    files of this copy are missing (`the figure <id> (<path>) could not be compared ...`). Not findings: no
    Claim is marked for them."""
    g = _Ground(root, collected, claims, status)
    _, not_good = _not_clean(g, status)
    for cid in g.ids + [shapes.LEAD_ID]:
        last = shapes.last_check(checks, cid)
        if last is not None:
            _figures(g, cid, last, set(not_good))
    return [f"the figure {fid} ({g.figures[fid].get('path')}) {UNCOMPARED}" for fid in g.uncompared]


def pending(root, collected, claims, checks, status):
    """The substantial changes that no re-check stands behind, from what is on disk:

        {"claims": {"c_inf": [finding, ...], ..., "lead": [...]}, "report": [finding, ...]}

    with an entry for every claim of claims.yaml and for shapes.LEAD_ID (an empty list: nothing pending), and
    the findings that belong to no claim under `report`. A finding is {"kind", "what", "was", "now",
    "message"} (shapes.KINDS). The Report is a Draft report when any list is not empty.

    collected: the collected file as a dict; claims: what `claims.load` gave; checks: what
    `claims.load_checked` gave; status: what `cartoagent.notebook.status.judge(root)` gave, read after the
    run that wrote the collected file. The module text says how each kind is found. A figure that cannot be
    compared because working files of this copy are missing gives no finding; `not_compared` lists those."""
    g = _Ground(root, collected, claims, status)
    about, not_good = _not_clean(g, status)
    by_hand = {p for p, (reason, _, _) in not_good.items() if reason == _BY_HAND}
    out = {"claims": {}, "report": []}
    has_lead = bool(claims.get("lead") or claims.get("sections") or claims.get("questions"))
    used = set()
    for cid in g.ids + [shapes.LEAD_ID]:
        found = []
        last = shapes.last_check(checks, cid)
        if last is None:
            if cid != shapes.LEAD_ID or has_lead:
                shown = shapes.last_check(checks, cid, clearing=False)
                found.append(_finding(
                    "never-checked", cid, None, None,
                    f"{_where(cid)} was checked by the user only; the Draft mark stays until the agent has "
                    "re-checked it" if shown is not None else
                    f"{_where(cid)} has not been checked yet (it is new, or its id was changed)"))
        elif cid != shapes.LEAD_ID:
            now = (C.claim(claims, cid) or {}).get("status")
            if now != last.get("status"):
                found.append(_finding("status-by-hand", cid, last.get("status"), now,
                                      f"the status of claim {cid} is '{now}' and was '{last.get('status')}' when "
                                      "it was last checked; no re-check stands behind the new status"))
        found += _numbers(g, cid, last, by_hand)
        if last is not None:
            found += _figures(g, cid, last, set(not_good))
            found += _judgements(g, cid, last)
        makers, named = g.makers(cid), set()
        for i, (rel, f) in enumerate(about):
            if rel in makers:
                used.add(i)
                named.add(rel)
                _add(found, f)
        for path in g.files(cid):
            # a file that is not good to read: named by itself when it was changed by hand, or when the
            # finding about the notebook that makes it is not on this claim already
            reason, made_by, f = not_good.get(path, (None, None, None))
            if reason == _BY_HAND or (reason and made_by not in named):
                _add(found, f)
        if last is None:
            found = [f for f in found if f["kind"] in _NO_BASELINE]
        out["claims"][cid] = found
    # the whole Report
    if g.collected.get("clean") is not True:
        out["report"].append(_finding("not-clean", g.collected.get("notebook") or shapes.SUMMARY_DIR, None,
                                      "not from a Clean run",
                                      "what the Report notebook collected was not written by a Clean run, so it "
                                      "may hold only a part; run `cartoagent report export`"))
    for i, (_, f) in enumerate(about):
        if i not in used:
            _add(out["report"], f)
    if status is not None and status.get("clean") is False and not about and not not_good:
        out["report"].append(_finding("not-clean", str(status.get("runbook") or "runbook"), None, "not clean",
                                      "the Runbook is not clean; see `cartoagent notebook status`"))
    rested = {p for cid in out["claims"] for p in g.rests_on(cid)}
    for path in g.older():
        if path not in rested:
            for f in _older_findings(g, path, {}):
                f["message"] += "; no claim rests on it, so only making the saved file again clears this"
                _add(out["report"], f)
    removed = shapes.removed_ids(checks)
    for cid in (checks or {}).get("claims") or {}:
        if cid not in g.ids and cid != shapes.LEAD_ID and cid not in removed:
            out["report"].append(_finding(
                "claim-removed", cid, None, None,
                f"claim {cid} has stored re-checks and is no longer in claims.yaml; when it was taken out on "
                f"purpose, note it with `cartoagent report recheck --removed {cid} --note \"...\"`"))
    return out


__all__ = ["DRAWING_OPTIONS", "data_options", "data_sha256", "state", "pending", "no_recorded_basis", "records_elsewhere"]
