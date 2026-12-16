"""Judging the state of a notebook Runbook from what is on disk (ADR 0013). Nothing is run and nothing is
written: the notebooks are read as JSON, the run files are read, and every file a run file names is hashed again.
File times are never used; "changed" always means the content hash differs.

    judge(root, notebooks=None)          the status shape of `cartoagent.notebook` (its text shows it)
    good_to_read(root, path, state=None) (True, None) or (False, reason); reason is one of NBK.FILE_REASONS
    evidence(root, notebook, state=None) clear evidence that something a notebook needs must be re-run first:
                                         [{path, reason, notebook, command}], one per needed file
    graph(root, state=None)              {nodes, edges: [{from, to, files}], run_order, rules}
    judgements_older(root, state=None)   the Judgement files whose basis has changed since they were made
                                         (reported under `notes` of judge; nothing is out of date for it)
    made_from(root, path, state=None, deep=False)
                                         what a result file was made from: files, Dataset entries, step Records,
                                         and whether a step wrote it at all (the function text has the shape)
    makers_behind(root, paths, state=None)
                                         the notebooks that make these files, directly or through other notebooks
    load(root)                           the State these share; pass it on to read the Runbook only once
    required(root, state=None)           {notebook: whether it is a required notebook}; no file is hashed

Words used below, all over the entries of a run file whose cell is still in the notebook ("live" entries):

    current entry    hashing.is_current: the cell is in the file and its context hash is the stored one
    made file        a file a live entry wrote under the unit's results/. In an item, a file written to
                     rebuilt/x in the item's cache counts as the made file results/x
    external read    a `reads` or `needs` path of an entry that no step of the same notebook wrote

The rules that are decisions of this module (the plan left them open):

    - A read is a saved script when a folder named scripts/ is on its path. A changed script makes the notebook
      "edited" (detail `script`), not "input-changed". The scripts of the notebook's own unit need no entry in
      its needs list.
    - A made file is judged over its whole chain inside the notebook: the entry that wrote it, the live entries
      that wrote the intermediates that entry read, and so on. Every entry of the chain must be current and
      written in a clean run, and every file the chain read from outside the notebook must be unchanged. So a
      step run by hand that wrote only an intermediate makes the results behind it `not-run-clean`, and they
      are clear evidence for their readers (the owner has not confirmed this; the other choice is to count
      only the step that wrote the result).
    - An intermediate of the same notebook (a file in cache/) that is gone now is passed over, for the notebook
      and for its readers, so results stay good to read after the cache was emptied or on a fresh clone. When
      the intermediate is there with other content than the step read, the made file is `input-changed` and
      the notebook itself is `input-changed` (detail `intermediate-changed`), so it is on the out-of-date
      list. Content that the same step or a later step of the notebook left there (a file updated in place) is
      not a change. An intermediate whose writing cell was edited or removed makes the made file `step-edited`.
    - A result of a large common group whose results/ is not on this computer at all (left out of a copy or a
      fresh clone, as `layout.left_out_groups` leaves it out of git) is passed over in the same way for the
      notebooks that read it and for what they made: they stay up to date, and their kept files good to read.
      The group is told large by the sizes its run files recorded, since the files are gone (`State.
      left_out_here`). The group itself says "not made yet on this machine", and `evidence` still lists the
      file (with `left_out: True`), so that a run of a reader is told to make it first. Once any of those files
      is back, a gone one is missing as usual.
    - When every made file of a notebook is gone the detail is "not made yet on this machine". This is also
      what a notebook with one made file says after that file was deleted by hand: the disk cannot tell the two
      apart (the owner has not confirmed this wording for a hand deletion). Either way the notebook is out of
      date and running it makes the file.
    - A made file that no live entry wrote, in a notebook with Free cell code, is good to read when the last
      clean run was of the code as it is now.
    - The Runbook is clean when no required notebook is out of date, fails or is `undeclared`. A result
      changed by hand is reported and does not make the Runbook not clean on its own.
    - An exploration notebook (a common notebook nothing reads) gets its categories like any other; it is left
      out of the Runbook's `out_of_date` list and never makes the Runbook not clean: it may stay out of date.
      It may not stay without the outputs of a run, which is another rule and holds for every notebook
      (cartoagent.notebook.stored, cartoagent.runbook.without_outputs). A notebook whose needs /
      makes list cannot be read is always a required notebook, because whether something reads it cannot be
      told.
    - A Record (`*.provenance.json`) is listed among the writes of the step that wrote it. It may be read
      without being named in a needs list, and written without being named in a makes list; when it is named
      in both, it gives an edge of the graph like any other file. A needs entry that is a Record or a caption
      / message file (`*.caption.md`, `*.message.md`) under a unit's results/ is never "a needed result that no
      notebook makes" (the Report notebook reads the Records and captions of the figures it shows, and must
      name the caption in its needs list).
    - A Display item with `made_from` in its item.json (format 2) is judged `edited` and `input-changed`
      against `made_from`, not against its run file. Its kept files are compared with the hashes in item.json,
      and are good to read by the same rule (code, reads and datasets of `made_from`, the hash in item.json);
      a run of the item notebook by hand changes nothing there. A changed saved script among the reads of
      `made_from` makes the item `edited` (detail `script`), so `made_from.reads` must hold the scripts.
    - A recording cell with no entry of its text and context as they are now is told apart by its own text.
      No live entry has its text: the cell itself was edited, or is new (`step-edited`). A live entry has its
      text and another context hash: the cell is as it was when it ran, and a cell above it that sets a value
      it may use was changed, added or removed since (`cell-above-changed`, with `above`: the cells that may
      be the one, and `changed`: those of them shown to have changed). Such a cell is never called edited.
      `above` is found from the entries of the last clean run (also those of cells that are gone now): the
      context hash of a cell is the hash of everything above it, so a cell whose context hash now is among
      the ones that run stored has nothing changed above it (the first code cell never has), and the change
      lies between the last such cell and the cell asked about. Of the cells there, those that set a value
      for the cells below count, but for a step cell whose text has an entry of that clean run (its text is
      as it was). When the cell's own entries are from a try, there is no clean run to go by and `above` is
      empty. A cell of `above` is in `changed` when the run file shows that another text stood in its place:
      it has no entry of the clean run, and an entry of the clean run whose cell is gone has its context
      hash. (This can name a cell wrongly in one case: a step cell that was only tried, beside a cell that
      was deleted. A cell that was removed leaves no other trace, so the words stay "may".) A made file
      whose entry is not current is `step-edited` as before (the reason keys are read by other modules);
      when every entry of its chain that is not current is of this second kind, the evidence and the
      `needs-not-ready` reason also carry `cause: "cell-above-changed"`, `cell`, `above` and `changed`.
    - "A makes entry that no step wrote" (`declared-not-made`) is reported only for the code as it is: when the
      last clean run was of this code, or every recording cell has an entry. An edited step cell alone is
      `edited`, not `undeclared`.
    - A Judgement older than its basis (ADR 0014) is found from the Records of the Runbook, not from file
      times. A Judgement file is an output of a Record written by a Judgement command (annotate, names,
      roi review), when that Record is the newest one that lists the file (by the time written in the Records).
      Its basis is every input of that Record stored with a sha256: a dict with `file` and `sha256`, or a pair
      of keys `<name>` and `<name>_sha256` (as `annotate apply` writes them). The file is reported when such an
      input is on disk with other content. An input that is not found at the path the Record names is listed
      with the detail `not found`: the disk cannot tell whether it changed (it was moved or deleted, or it is
      an emptied cache or a fresh clone), so the Judgement cannot be compared. When nothing changed and
      something was not found, the note is `judgement_basis_not_found` and says so. A path the Record names is
      looked for under its working folder, the Runbook and the Record's folder, and, for a Record written
      from outside the Runbook folder or on another machine, by the part of the path after the Runbook's
      folder name. This covers `annotate apply`, `annotate call`, `annotate verify` and
      `roi review build|merge`: each stores its inputs with a sha256. When the Record also stores `<name>_content_sha256` and the
      content, read as `annotate apply` reads it, is the same, the input is not changed (the evidence made
      again by a clean run differs only in its date). Records in backups/, transcripts/ and hidden folders are
      not read. The finding is a note; no notebook is out of date and the Runbook is not less clean for it.
    - The files of `cartoagent report export` are not "a result that no notebook makes". When a unit's
      results/ holds a Record written by `report export`, these are passed over like Records and caption
      files: every output the Record names, and, with <name> the first part of the Record's file name
      (`report` for report.report.provenance.json), <name>.html, <name>.draft.html and everything under
      <name>/history/. The last three are passed over by name because the Record is written again at every
      export and names only what that export wrote: the round snapshots of earlier exports are in no Record
      any more, and <name>.draft.html is a page an earlier version wrote (the next export removes it).
    - An entry of a run file that stores `reads` and an empty `needs` list (the calls of the Report notebook
      that run in the session: nb.number, nb.figure, ...) is judged like any other entry. Nothing here reads
      the needs list from an entry alone: the files a notebook needs are taken from its first cell, and an
      entry's `reads` and `needs` are only compared with the disk. So a file such a call read that has other
      content now makes the notebook `input-changed`, and a file of the needs list that no call read is not
      compared (it is the note `declared_not_read`).
    - `made_from` gives the hashes a file was made from as they were stored when it was made (the run-file
      entry of the step that wrote it and the entries behind it in the same notebook; for a kept file of a
      Display item, `made_from` of item.json). So they change only when the file is made again. A file that
      its notebook lists in `makes` and no step wrote (Free cell code: no Record, no entry) has no stored
      hashes; for it `made_from` gives the notebook, the hash of its code and the files it needs with their
      hashes as they are now, which can only say "changed" too often, never hide a change.
"""

import json
import os
import posixpath
from pathlib import Path

import yaml

from .. import __version__
from .. import notebook as NBK
from .. import record_index as _record_index
from .. import tools
from . import hashing, layout, parse, runfile

NOTE_SUFFIXES = (".caption.md", ".message.md")              # the same as items.NOTE_SUFFIXES
RECORD_SUFFIX = ".provenance.json"
JUDGEMENT_COMMANDS = tuple(_record_index.SAVED_COMMANDS) + (("roi", "review"),)
EVIDENCE_REASONS = NBK.FILE_REASONS + ("maker-fails", "no-notebook")
NOT_MADE_HERE = "not made yet on this machine"
REBUILT_DIFFERS = "rebuilt image differs, not accepted"
ABOVE_CHANGED = "cell-above-changed"     # a cell as it was when it ran, below a cell that changed since
JUDGEMENT_OLDER = "judgement_older_than_basis"
JUDGEMENT_NO_BASIS = "judgement_basis_not_found"
EXPORT_COMMAND = ("report", "export")                       # its files are never "a result no notebook makes"
MADE_KINDS = ("item", "step", "free-cell-code", "no-step", "no-notebook")
FREE_CODE_MADE = "made by code that is not a cartoagent command"
NO_STEP_MADE = "its notebook lists it in makes, but no step of the notebook wrote it"
NO_NOTEBOOK_MADE = "no notebook makes this file"
_NO_RECORDS_IN = ("backups", "transcripts", "node_modules")    # folders whose Records are never read
_SHA_KEY, _CONTENT_KEY = "_sha256", "_content_sha256"
_ORDER = [c for c in NBK.CATEGORIES if c not in ("up-to-date", "no-notebook")]
_KIND = {k: i for i, k in enumerate(NBK.UNIT_KINDS)}


# ------------------------------------------------------------------------------------------------ small helpers

def _files(value):
    """The well-formed {path, sha256} dicts of a list from a run file or an item.json."""
    return [f for f in value or [] if isinstance(f, dict) and isinstance(f.get("path"), str)]


def _is_script(path):
    return "scripts" in path.split("/")[:-1]


def _in_results(path):
    """Whether a path (relative to the Runbook) lies under the results/ folder of a unit."""
    p = path.split("/")
    return (len(p) > 3 and p[0] in ("common", "items") and p[2] == "results") or \
        (len(p) > 2 and p[0] == "summary" and p[1] == "results")


def _texts(value):
    if isinstance(value, str):
        value = [value]
    return [v.strip().strip("/") for v in value or [] if isinstance(v, str) and v.strip()]


class _Nb:
    """One notebook as read from disk."""

    def __init__(self, state, path, unit):
        self.path, self.unit, self.kind = path, unit, unit.kind
        self.rel = layout.rel_to_root(state.root, path)
        self.problem, self.rows, self.code, self.free = None, [], None, []
        self.decl = parse.Declaration()
        try:
            nb = parse.read(path)
        except ValueError as e:
            nb, self.problem = None, str(e)
        if nb is not None:
            self.decl = parse.declaration(nb)
            self.problem = self.decl.problem
            self.rows = hashing.cells(nb)
            self.code = hashing.code_sha256(nb)
            self.free = parse.free_cells(nb)
        if self.problem:
            self.needs_rb, self.makes_rb = [], []
        else:
            self.needs_rb = [(e, state.to_runbook(unit.rel, e)) for e in self.decl.files]
            self.makes_rb = [(e, state.to_runbook(unit.rel, e)) for e in self.decl.makes if not layout.is_dataset(e)]
        self.rf, self.rf_problem = runfile.load(path), None
        if self.rf is None and runfile.path_of(path).is_file():
            self.rf_problem = "the run file is not JSON"
        elif self.rf is not None and NBK.runfile_problems(self.rf):
            self.rf, self.rf_problem = None, NBK.runfile_problems(self.rf)[0]
        steps = [s for s in (self.rf or {}).get("steps") or [] if isinstance(s, dict)]
        self.steps = steps
        here = {r.get("cell_sha256") for r in self.rows if r.get("cell_sha256")}
        self.live = [s for s in steps if s.get("cell_sha256") in here]
        self.current = [s for s in self.live if hashing.is_current(None, s, rows=self.rows)]
        self.clean = (self.rf or {}).get("clean") or None
        # every file the live entries wrote: {name it counts under: (entry, write, path it was written to)};
        # the last entry that wrote a file wins
        self.writers, self.own_writes = {}, set()
        for s in self.live:
            for w in _files(s.get("writes")):
                name = self.made_name(w["path"])
                self.writers[name] = (s, w, w["path"])
                self.own_writes.update((name, w["path"]))
        # files only an entry wrote whose cell is no longer in the notebook (the cell was edited or removed)
        self.dead_writes = {w["path"] for s in steps if isinstance(s, dict) for w in _files(s.get("writes"))} \
            - self.own_writes
        self.item = self._item() if self.kind == "items" else None
        self.made_from = (self.item or {}).get("made_from") if isinstance((self.item or {}).get("made_from"), dict) \
            else None

    def made_name(self, path):
        """The name a written file counts under: in an item, rebuilt/x in the item's cache stands for
        results/x (the run file names it cache/items/<name>/rebuilt/x; a run file written before the cache
        was moved names it items/<name>/cache/rebuilt/x, which counts the same)."""
        below = layout.rebuilt_name(self.unit.rel, path) if self.kind == "items" else None
        if below is not None:
            return f"{self.unit.rel}/results/{below}"
        return path

    def _item(self):
        try:
            obj = json.loads((self.unit.path / "item.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return obj if isinstance(obj, dict) and obj.get("format_version") == 2 else None

    def kept(self):
        """[(path relative to the Runbook, sha256)] of the kept files an item.json names (image, then files)."""
        if not self.item:
            return []
        out = []
        image = self.item.get("image")
        for f in ([image] if isinstance(image, dict) else []) + list(self.item.get("files") or []):
            name = f.get("file") or f.get("path") if isinstance(f, dict) else None
            if isinstance(name, str) and isinstance(f.get("sha256"), str):
                out.append((posixpath.normpath(f"{self.unit.rel}/{name}"), f["sha256"]))
        return out

    def recording_cells(self):
        return [r for r in self.rows if r.get("kind") == "step" and r.get("records")]

    def entries_of(self, row, entries):
        return [s for s in entries if s.get("cell_sha256") == row["cell_sha256"]
                and s.get("context_sha256") == row["context_sha256"]]

    def makes(self, path):
        return any(layout.matches(m, path) for _, m in self.makes_rb)

    def changed_above(self, row):
        """For a cell that has no entry of its text and context as they are now: None when no live entry has
        its text either (the cell itself was edited, or is new). Else the cell is as it was when it ran and
        something above it changed: {"above": the positions of the cells above it that may be the one that
        changed, in file order (empty when that cannot be told), "changed": those of them that are shown to
        have changed}. The module text has the rule."""
        old = [s for s in self.live if s.get("cell_sha256") == row.get("cell_sha256")]
        if not old:
            return None
        code = [r for r in self.rows if "cell_sha256" in r and r["index"] < row["index"]]
        if not code or not all(s.get("clean") for s in old):
            return {"above": [], "changed": []}             # entries of a try: no clean run to compare with
        clean = [s for s in self.steps if s.get("clean")]
        seen = {s.get("context_sha256") for s in clean}
        as_it_was = {s.get("cell_sha256") for s in clean}   # the texts that ran in the last clean run
        here = {r["cell_sha256"] for r in self.rows if "cell_sha256" in r}
        gone = {s.get("context_sha256") for s in clean if s.get("cell_sha256") not in here}
        start = max([r["index"] for r in code if r.get("context_sha256") in seen] + [code[0]["index"]])
        name = self.decl.var or "nb"
        above, changed = [], []
        for r in code:
            if r["index"] < start:
                continue
            if r.get("kind") == "step":
                if r["cell_sha256"] in as_it_was or not hashing.carried(r["source"], name).strip():
                    continue
                if r.get("context_sha256") in gone:
                    changed.append(r["index"])
            elif r.get("kind") not in hashing.CONTEXT_KINDS:
                continue
            above.append(r["index"])
        return {"above": above, "changed": changed}

    def row_of(self, entry):
        """The cell of the notebook, as it is now, that has the text of this entry; None when it is gone."""
        return next((r for r in self.rows if r.get("cell_sha256") == entry.get("cell_sha256")), None)


class State:
    """A Runbook read once: its notebooks, their run files, and the hashes of files as they are now (each file
    is hashed at most once)."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        try:
            meta = yaml.safe_load((self.root / "runbook.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            meta = None
        self.meta = meta if isinstance(meta, dict) else {}
        self.name = str(self.meta.get("name") or self.root.name)
        self.judgements = _texts(self.meta.get("judgements"))
        self.kept = {posixpath.normpath(t) for t in _texts(self.meta.get("kept_not_reproducible"))}
        self.units = layout.units(self.root)
        self.nbs = [_Nb(self, p, u) for u in self.units for p in layout.unit_notebooks(u)]
        self.by_rel = {n.rel: n for n in self.nbs}
        self._sha, self._ds, self._good, self._judgement, self._evidence = {}, {}, {}, {}, {}
        self._cause = {}                # made file -> {cause, cell, above}, for a file that waits for its cell
        self._graph = None
        self._away = None               # large common groups whose results/ is not on this computer

    # paths
    def to_runbook(self, unit_rel, entry):
        """A needs / makes entry relative to the Runbook; one that leaves the Runbook becomes absolute, which is
        how a run file names such a file."""
        rb = layout.to_runbook(unit_rel, entry)
        if rb.startswith("../") or rb == "..":
            return posixpath.normpath(self.root.as_posix() + "/" + rb)
        return rb

    def abs(self, rel):
        return Path(rel) if rel.startswith("/") else self.root / rel

    def norm(self, path):
        """A path given by a caller (absolute, or relative to the Runbook) as the run files write it."""
        text = str(path)
        return runfile.rel_path(text, self.root) if os.path.isabs(text) else posixpath.normpath(text)

    def sha(self, rel):
        """sha256 of a file as it is now, or None when it is not there."""
        if rel not in self._sha:
            p = self.abs(rel)
            self._sha[rel] = tools.sha256_file(p) if p.is_file() else None
        return self._sha[rel]

    def glob(self, pattern):
        """The files on disk that fit a path pattern (`*` and `?` inside one path part), relative to the Runbook."""
        parts = pattern.split("/")
        found = ["/"] if pattern.startswith("/") else [""]
        for part in (p for p in parts if p):
            nxt = []
            for base in found:
                folder = Path(base) if base.startswith("/") else self.root / base
                if layout.has_wildcard(part):
                    try:
                        names = sorted(os.listdir(folder))
                    except OSError:
                        names = []
                    names = [x for x in names if layout.matches(part, x)]
                else:
                    names = [part] if (folder / part).exists() else []
                nxt += [posixpath.join(base, x) if base else x for x in names]
            found = nxt
        return [f for f in found if self.abs(f).is_file()]

    # notebooks
    def find(self, notebook):
        """The notebook a caller named: its path, its path relative to the Runbook, or a name `layout.resolve`
        accepts."""
        if isinstance(notebook, _Nb):
            return notebook
        text = str(notebook)
        rel = layout.rel_to_root(self.root, text) if os.path.isabs(text) else posixpath.normpath(text)
        if rel in self.by_rel:
            return self.by_rel[rel]
        return self.by_rel[layout.rel_to_root(self.root, layout.resolve(self.root, text))]

    def maker(self, path):
        """The notebook whose makes list names this file, or None."""
        return next((n for n in self.nbs if n.makes(path)), None)

    def left_out_here(self, rel):
        """Whether a file is gone because it is a result of a large common group whose results/ is not on this
        computer at all: a copy or a fresh clone leaves such a group out (layout.left_out_groups). The group is
        large by the sizes its run files recorded for what they wrote under results/ (over LARGE_FILE_BYTES in
        one file or LARGE_GROUP_BYTES in total), it is not named under `tracked:`, and none of those files is
        on disk now. Such a file is not a changed input of the notebooks that read it."""
        if self._away is None:
            self._away = set()
            tracked = _texts(self.meta.get("tracked"))
            for unit in {n.unit.rel for n in self.nbs if n.kind == "common"}:
                if layout.tracked_names_group(tracked, unit):
                    continue
                pre = unit + "/results/"
                made = {name: w.get("size") for n in self.nbs if n.unit.rel == unit
                        for name, (_, w, to) in n.writers.items() if name.startswith(pre) and to == name}
                sizes = [s for s in made.values() if isinstance(s, int)]
                large = bool(sizes) and (max(sizes) > NBK.LARGE_FILE_BYTES or sum(sizes) > NBK.LARGE_GROUP_BYTES)
                if large and all(self.sha(name) is None for name in made):
                    self._away.add(unit)
        return self.sha(rel) is None and any(rel.startswith(u + "/results/") for u in self._away)

    def input_changed(self, f):
        """Whether a file a step read ({path, sha256}) is on disk with other content, or is gone. A result of a
        large group that is not on this computer (`left_out_here`) is not a change."""
        return self.sha(f["path"]) != f.get("sha256") and not self.left_out_here(f["path"])

    def dataset_changed(self, d):
        alias = d.get("alias")
        if alias not in self._ds:
            self._ds[alias] = runfile.dataset_entry(self.root, alias)
        now = self._ds[alias]
        return now.get("sha256") != d.get("sha256") or now.get("catalog_sha256") != d.get("catalog_sha256")

    def is_judgement(self, path):
        """Whether a file is a Judgement file: it fits the `judgements:` list of runbook.yaml, or the newest
        Record beside it that lists it was written by a Judgement command (annotate, names, roi review)."""
        if path not in self._judgement:
            self._judgement[path] = any(layout.patterns_overlap(j, path) for j in self.judgements) or \
                self._record_is_judgement(path)
        return self._judgement[path]

    def _record_is_judgement(self, path):
        file = self.abs(path)
        newest = None
        try:
            beside = sorted(file.parent.glob("*" + RECORD_SUFFIX))
        except OSError:
            beside = []
        for rp in beside:
            rec = _record_index._load_json(rp)
            if not isinstance(rec, dict):
                continue
            for o in rec.get("outputs") or []:
                o = str(o)
                if Path(o).name == file.name and any(Path(os.path.normpath(str(b / o))) == file
                                                     for b in (self.root, file.parent, Path("/"))):
                    when = str(rec.get("time") or "")
                    if newest is None or when >= newest[0]:
                        newest = (when, _record_index._cmd_key(rec.get("argv") or []))
        return newest is not None and any(newest[1][:len(c)] == c for c in JUDGEMENT_COMMANDS)

    def fails(self, n):
        """The `fails` findings of a notebook (empty when it does not fail)."""
        if n.problem:
            return [{"category": "fails", "detail": "declaration", "message": n.problem}]
        lf = (n.rf or {}).get("last_failure")
        if isinstance(lf, dict) and lf.get("code_sha256") == n.code and \
                (not n.clean or str(lf.get("date") or "") > str(n.clean.get("date") or "")):
            return [{"category": "fails", "detail": lf.get("kind"), "cell": lf.get("cell_index"),
                     "message": lf.get("message")}]
        return []


def load(root):
    """Read a Runbook once. Pass the result as `state` to the other functions."""
    return State(root)


# ------------------------------------------------------------------------------------------------ the graph

def _in_cycle(nodes, out_edges):
    """The nodes that can reach themselves."""
    hit = set()
    for start in nodes:
        seen, todo = set(), list(out_edges.get(start, ()))
        while todo:
            x = todo.pop()
            if x == start:
                hit.add(start)
                break
            if x not in seen:
                seen.add(x)
                todo += out_edges.get(x, ())
    return hit


def _build_graph(st):
    edges = []
    for a in st.nbs:
        for b in st.nbs:
            if a is b:
                continue
            files = [need for need, rb in b.needs_rb if any(layout.covers(m, rb) for _, m in a.makes_rb)]
            if files:
                edges.append({"from": a.rel, "to": b.rel, "files": files})
    key = {n.rel: (_KIND[n.kind], n.rel) for n in st.nbs}
    out_edges, waiting = {}, {n.rel: 0 for n in st.nbs}
    for e in edges:
        out_edges.setdefault(e["from"], []).append(e["to"])
        waiting[e["to"]] += 1
    order, left = [], dict(waiting)
    while True:
        ready = sorted((r for r, k in left.items() if k == 0), key=key.get)
        if not ready:
            break
        r = ready[0]
        order.append(r)
        del left[r]
        for t in out_edges.get(r, ()):
            if t in left:
                left[t] -= 1
    cycle = _in_cycle(list(left), out_edges)
    order += sorted(left, key=key.get)                      # what a cycle holds back goes last
    rules = []
    for n in st.nbs:
        if n.rel in cycle:
            rules.append({"rule": "cycle", "notebook": n.rel, "path": None,
                          "notebooks": sorted(cycle, key=key.get)})
        for typed, rb in n.needs_rb:
            top = rb.split("/")[0]
            own = rb.startswith(n.unit.rel + "/")
            if n.kind == "items" and top == "items" and not own:
                rules.append({"rule": "item-reads-item", "notebook": n.rel, "path": typed})
            elif n.kind == "items" and top == "summary":
                rules.append({"rule": "item-reads-summary", "notebook": n.rel, "path": typed})
            elif n.kind == "common" and top in ("items", "summary"):
                rules.append({"rule": "common-reads-later", "notebook": n.rel, "path": typed})
            # a Record or a caption / message file is written beside a result and is named in no makes list
            if _in_results(rb) and not rb.endswith(RECORD_SUFFIX) and not rb.endswith(NOTE_SUFFIXES) \
                    and not any(layout.covers(m, rb) for o in st.nbs for _, m in o.makes_rb):
                found = st.glob(rb) if layout.has_wildcard(rb) else [rb]
                if not (any(layout.patterns_overlap(j, rb) for j in st.judgements)
                        or (found and all(st.is_judgement(f) for f in found))):
                    rules.append({"rule": "needs-unmade", "notebook": n.rel, "path": typed})
    return {"nodes": [n.rel for n in st.nbs], "edges": edges, "run_order": order, "rules": rules}


def graph(root, state=None):
    """Which notebook needs what another makes, from the needs / makes lists alone (no file on disk decides an
    edge, so the graph is the same after a deletion and on a fresh clone):

        {"nodes": [notebook, ...], "edges": [{"from", "to", "files": [needs entries as typed]}],
         "run_order": [...], "rules": [{"rule", "notebook", "path"}]}

    run_order holds every notebook, makers before readers, ties by kind (common, items, summary) and name; the
    notebooks a cycle holds back come last. A cycle is not raised here: it is a `cycle` entry of rules."""
    st = state or load(root)
    if st._graph is None:
        st._graph = _build_graph(st)
    return st._graph


# ------------------------------------------------------------------------------------------------ one file

def _read_files(entry):
    return _files(entry.get("reads")) + _files(entry.get("needs"))


def _chain(n, entry):
    """One entry and the entries behind it inside its own notebook: the live entries that wrote the files it
    read, the ones that wrote what those read, and so on."""
    out, todo = [], [entry]
    while todo:
        e = todo.pop(0)
        if any(e is x for x in out):
            continue
        out.append(e)
        for f in _read_files(e):
            w = n.writers.get(n.made_name(f["path"]))
            if w is not None:
                todo.append(w[0])
    return out


def _own_changed(st, n, entry, f):
    """Whether a file a step read from its own notebook is on disk with other content than the step read. A
    file that is gone is not a change (an emptied cache), and neither is the content the same step or a later
    step of the notebook left there (a file updated in place)."""
    now = st.sha(f["path"])
    if now is None or now == f.get("sha256"):
        return False
    w = n.writers.get(n.made_name(f["path"]))
    if w is not None and now == w[1].get("sha256"):
        pos = {id(s): i for i, s in enumerate(n.live)}
        if pos.get(id(w[0]), -1) >= pos.get(id(entry), len(pos)):
            return False
    return True


def _entry_reason(st, n, entry):
    """Why a file this entry wrote is not good to read, over the entry's chain: None or one of FILE_REASONS."""
    chain = _chain(n, entry)
    if any(e not in n.current for e in chain) or \
            any(f["path"] in n.dead_writes for e in chain for f in _read_files(e)):
        return "step-edited"
    if not all(e.get("clean") for e in chain):
        return "not-run-clean"
    for e in chain:
        for f in _read_files(e):
            if f["path"] in n.own_writes:
                if _own_changed(st, n, e, f):
                    return "input-changed"
            elif st.input_changed(f):
                return "input-changed"
        if any(st.dataset_changed(d) for d in e.get("datasets") or [] if isinstance(d, dict)):
            return "input-changed"
    return None


def _waits_for(n, entry):
    """For a file whose entry gave `step-edited`: {"cause": "cell-above-changed", "cell", "above"} when no cell
    behind it was edited itself, so the file only waits for its cell to be run again: every entry of the chain
    that is not current has the text of a cell of the notebook as it is now, and no file the chain read was
    written by a cell that is gone. None otherwise. `cell` is the first such cell in file order; `above` and
    `changed` are the cells that may have changed and those shown to have (`_Nb.changed_above`)."""
    chain = _chain(n, entry)
    if any(f["path"] in n.dead_writes for e in chain for f in _read_files(e)):
        return None
    cells, above, changed = [], [], []
    for e in chain:
        if e in n.current:
            continue
        row = n.row_of(e)
        found = n.changed_above(row) if row is not None else None
        if found is None:
            return None
        cells.append(row["index"])
        above += found["above"]
        changed += found["changed"]
    if not cells:
        return None
    return {"cause": ABOVE_CHANGED, "cell": min(cells), "above": sorted(set(above)), "changed": sorted(set(changed))}


def _made_from_reason(st, n):
    """The same for a kept file of an item with `made_from`."""
    mf = n.made_from
    if mf.get("code_sha256") != n.code:
        return "step-edited"
    if any(st.input_changed(f) for f in _read_files(mf)) or \
            any(st.dataset_changed(d) for d in mf.get("datasets") or [] if isinstance(d, dict)):
        return "input-changed"
    return None


def _good(st, rel):
    if rel in st._good:
        return st._good[rel]
    m = st.maker(rel)
    now = st.sha(rel)
    if now is None:
        res = (False, "missing")
    elif m is None or rel in st.kept:
        res = (True, None)
    elif m.made_from and rel in dict(m.kept()):
        reason = _made_from_reason(st, m) or ("changed-by-hand" if now != dict(m.kept())[rel] else None)
        res = (reason is None, reason)
    elif rel not in m.writers:
        if m.free and m.clean and m.clean.get("code_sha256") == m.code:
            res = (True, None)                              # made by Free cell code in a clean run of this code
        else:
            res = (False, "step-edited" if m.rf else "not-run-clean")
    else:
        entry, write, written_to = m.writers[rel]
        expect = write.get("sha256") if written_to == rel else dict(m.kept()).get(rel, now)
        reason = _entry_reason(st, m, entry)
        if reason:
            res = (False, reason)
            cause = _waits_for(m, entry) if reason == "step-edited" else None
            if cause:
                st._cause[rel] = cause
        elif now != expect:
            res = (False, "changed-by-hand")
        else:
            res = (True, None)
    st._good[rel] = res
    return res


def good_to_read(root, path, state=None):
    """Whether a file can be read as it is (the test behind "use the results on disk"): (True, None), or
    (False, reason) with reason one of NBK.FILE_REASONS.

    path: absolute, or relative to the Runbook. A file a notebook makes is good to read when the entry that
    wrote it is current and was written in a clean run, every reads / needs / datasets hash of that entry
    equals what is on disk, the same holds for the entries of the same notebook that wrote the intermediates
    it read, and the file's own hash equals the one the entry stored. A kept file of an item with `made_from`
    is judged against `made_from` and the hash in item.json instead. A file no notebook makes
    (a hand-made input, a Names table) is good to read when it is there. A file listed under
    `kept_not_reproducible:` in runbook.yaml is good to read when it is there."""
    st = state or load(root)
    return _good(st, st.norm(path))


# ------------------------------------------------------------------------------------------------ evidence

def _needed_files(st, n):
    out = []
    for _, rb in n.needs_rb:
        if layout.has_wildcard(rb):
            out += st.glob(rb)
            out += [w for o in st.nbs for w in o.writers if layout.matches(rb, w)]      # also the deleted ones
        else:
            out.append(rb)
    for s in n.live:
        out += [f["path"] for f in _files(s.get("reads")) + _files(s.get("needs"))
                if f["path"] not in n.own_writes and f["path"] not in n.dead_writes]
    out += [f["path"] for f in _files((n.made_from or {}).get("reads"))]
    own_scripts = n.unit.rel + "/scripts/"
    return [f for f in dict.fromkeys(out) if not f.startswith(own_scripts)]


def _find_evidence(st, n):
    if n.rel in st._evidence:
        return st._evidence[n.rel]
    out, seen, todo = [], set(), _needed_files(st, n)
    while todo:
        f = todo.pop(0)
        if f in seen:
            continue
        seen.add(f)
        m = st.maker(f)
        if m is n:
            continue
        if m is None:
            if f.endswith(RECORD_SUFFIX) or f.endswith(NOTE_SUFFIXES):
                continue        # a Record or a caption / message file that no makes list names is not followed
            if _in_results(f) and not st.is_judgement(f):
                out.append({"path": f, "reason": "no-notebook", "notebook": None, "command": None})
            elif st.sha(f) is None:
                out.append({"path": f, "reason": "missing", "notebook": None, "command": None})
            continue
        ok, reason = _good(st, f)
        if st.fails(m):
            ok, reason = False, "maker-fails"
        if not ok:
            out.append({"path": f, "reason": reason, "notebook": m.rel,
                        "command": f"cartoagent notebook run {m.rel}"})
            if reason == "step-edited" and f in st._cause:
                out[-1].update(st._cause[f])
            if reason == "missing" and st.left_out_here(f):
                out[-1]["left_out"] = True                  # a run must make it first; a status does not hold it
        # go on with what the file was made from; the maker's own intermediates are judged with the file itself
        # and are never walked as files of their own (a gone one is an emptied cache, not a missing input)
        if m.made_from and f in dict(m.kept()):
            todo += [x["path"] for x in _read_files(m.made_from)]
        elif f in m.writers:
            todo += [x["path"] for e in _chain(m, m.writers[f][0]) for x in _read_files(e)
                     if x["path"] not in m.own_writes]
    st._evidence[n.rel] = out
    return out


def evidence(root, notebook, state=None):
    """Clear evidence that something a notebook needs must be re-run first, judged per needed file:

        [{"path": <relative to the Runbook>, "reason": ..., "notebook": <the notebook to re-run> | None,
          "command": "cartoagent notebook run <notebook>" | None}]

    The files walked are the ones the notebook needs (its needs list, and what its steps read), then the files
    the steps that wrote those read, and so on. reason is one of NBK.FILE_REASONS (the file is not good to
    read), 'maker-fails' (the notebook that makes it fails to run) or 'no-notebook' (a file under a unit's
    results/ that no notebook makes and that is not a Judgement file). An entry with the reason `step-edited`
    whose cell was not edited itself also has `cause: "cell-above-changed"`, `cell`, `above` and `changed` (the
    module text has the rule): the file waits for its cell to be run again. An entry `missing` for a result of a
    large common group that is not on this computer also has `left_out: True`: a run of the notebook must make
    it first, but the notebook is not out of date for it. An empty list means: use the results on
    disk as they are. A new or edited cell of a needed notebook that wrote no file in the walk is not evidence."""
    st = state or load(root)
    return [dict(e) for e in _find_evidence(st, st.find(notebook))]


# ------------------------------------------------------------------------------------------------ one notebook

def _edited(st, n):
    if n.made_from:
        if n.made_from.get("code_sha256") != n.code:
            return [{"category": "edited", "detail": "code-changed",
                     "message": "the code is not the code the kept image was made from"}]
        return [{"category": "edited", "detail": "script", "path": p}
                for p in dict.fromkeys(f["path"] for f in _files(n.made_from.get("reads"))
                                       if _is_script(f["path"]) and st.sha(f["path"]) != f.get("sha256"))]
    if n.rf is None:
        return [{"category": "edited", "detail": "never_run"}]
    out = []
    for row in n.recording_cells():
        if not n.entries_of(row, n.live):
            above = n.changed_above(row)
            if above is None:                               # no entry has its text: edited itself, or new
                out.append({"category": "edited", "detail": "step-edited", "cell": row["index"]})
            else:                                           # as it was when it ran; a cell above it changed
                out.append({"category": "edited", "detail": ABOVE_CHANGED, "cell": row["index"], **above})
    if n.free and (not n.clean or n.clean.get("code_sha256") != n.code):
        out.append({"category": "edited", "detail": "free-cell-code", "cells": [c["index"] for c in n.free]})
    seen = set()
    for s in n.current:
        for f in _files(s.get("reads")):
            if _is_script(f["path"]) and f["path"] not in seen and st.sha(f["path"]) != f.get("sha256"):
                seen.add(f["path"])
                out.append({"category": "edited", "detail": "script", "path": f["path"]})
    return out


def _input_changed(st, n):
    out, seen = [], set()

    def file(f, entry=None):
        p = f["path"]
        if p in seen or _is_script(p):
            return
        if p in n.own_writes:                               # an intermediate: only other content on disk counts
            if entry is not None and _own_changed(st, n, entry, f):
                seen.add(p)
                out.append({"category": "input-changed", "path": p, "detail": "intermediate-changed"})
            return
        seen.add(p)
        now = st.sha(p)
        if st.input_changed(f):
            out.append({"category": "input-changed", "path": p, "detail": "missing" if now is None else "changed"})

    def dataset(d):
        key = "dataset:" + str(d.get("alias"))
        if key not in seen:
            seen.add(key)
            if st.dataset_changed(d):
                out.append({"category": "input-changed", "path": key, "detail": "changed"})

    if n.made_from:
        sources = [n.made_from]
    else:
        sources = n.current
    for s in sources:
        for f in _read_files(s):
            file(f, None if n.made_from else s)
        for d in s.get("datasets") or []:
            if isinstance(d, dict):
                dataset(d)
    return out


def _made_targets(n):
    """{made file: sha256 it should have} for the files compared under result-changed: what the live entries
    wrote under the unit's results/ (not the files an item wrote to rebuilt/ in its cache), and the kept files an
    item.json names."""
    pre = n.unit.rel + "/results/"
    out = {name: w.get("sha256") for name, (_, w, to) in n.writers.items() if name.startswith(pre) and to == name}
    out.update(n.kept())
    return out


def _rebuilt_differs(st, n):
    """The kept images of an item whose newest rebuild (rebuilt/ in the item's cache) has other pixels."""
    if n.kind != "items":
        return []
    image = (n.item or {}).get("image")
    if isinstance(image, dict) and isinstance(image.get("file"), str):
        names = [posixpath.normpath(f"{n.unit.rel}/{image['file']}")]
    else:
        names = [rb for _, rb in n.makes_rb if rb.lower().endswith(".png") and not layout.has_wildcard(rb)]
    out = []
    pre = n.unit.rel + "/results/"
    for name in names:
        if not name.startswith(pre):
            continue
        kept, rebuilt = st.abs(name), layout.rebuilt_dir(n.unit) / name[len(pre):]
        if not (kept.is_file() and rebuilt.is_file()) or st.sha(name) == tools.sha256_file(rebuilt):
            continue
        try:
            from .. import items
            same = items.compare_images(kept, rebuilt)["identical"]
        except Exception:                                   # not an image that can be read: say nothing
            continue
        if not same:
            out.append(name)
    return out


def _result_changed(st, n, kept_notes):
    out, missing = [], []
    targets = _made_targets(n)
    for name, expect in targets.items():
        now = st.sha(name)
        if now is None:
            missing.append(name)
        elif now != expect:
            if name in st.kept:
                kept_notes.append({"note": "kept, not reproducible", "notebook": n.rel, "path": name})
            else:
                out.append({"category": "result-changed", "path": name, "detail": "changed"})
    if missing and len(missing) == len(targets):
        out.append({"category": "result-changed", "detail": NOT_MADE_HERE, "paths": missing})
    else:
        out += [{"category": "result-changed", "path": p, "detail": "missing"} for p in missing]
    out += [{"category": "result-changed", "path": p, "detail": REBUILT_DIFFERS} for p in _rebuilt_differs(st, n)]
    return out, missing


def _undeclared(st, n, rules):
    out, seen = [], set()
    out += [{"category": "undeclared", "detail": "entry", "message": line} for line in parse.entry_problems(n.decl)]
    unit = n.unit.rel + "/"
    for s in n.live:
        for f in _files(s.get("reads")):
            p = f["path"]
            if p in seen or p in n.own_writes or p in n.dead_writes or p.startswith(unit + "scripts/"):
                continue
            seen.add(p)
            if p.endswith(RECORD_SUFFIX):                   # a Record may be read without being declared
                continue
            if not any(layout.matches(rb, p) for _, rb in n.needs_rb):
                out.append({"category": "undeclared", "path": p, "detail": "read-not-declared"})
    for name, (_, _, written_to) in n.writers.items():
        if not layout.in_unit(n.unit.rel, written_to):
            out.append({"category": "undeclared", "path": written_to, "detail": "write-outside-unit"})
        elif name.startswith(unit + "results/") and not n.makes(name) \
                and not name.endswith(RECORD_SUFFIX) and not name.endswith(NOTE_SUFFIXES):
            out.append({"category": "undeclared", "path": name, "detail": "write-not-declared"})
    # only for the code as it is: after an edit the old entries are gone and say nothing about what is made
    as_now = bool(n.clean) and (n.clean.get("code_sha256") == n.code
                                or all(n.entries_of(r, n.live) for r in n.recording_cells()))
    if as_now and n.clean.get("ok", True):
        for typed, rb in n.makes_rb:
            if any(layout.matches(rb, w) for w in n.writers):
                continue
            if n.free and (st.glob(rb) if layout.has_wildcard(rb) else st.sha(rb) is not None):
                continue                                    # made by Free cell code
            out.append({"category": "undeclared", "path": typed, "detail": "declared-not-made"})
    out += [dict(r, category="undeclared") for r in rules if r["notebook"] == n.rel]
    return out


def _counts(n, needed_by):
    """Whether a notebook is a required one: an Item notebook or the Report notebook, or a common notebook
    that something reads. A notebook whose list cannot be read counts: whether something reads it cannot be
    told."""
    return n.kind != "common" or bool(needed_by) or bool(n.problem)


def required(root, state=None):
    """{notebook: whether it is a required notebook} for every notebook of the Runbook, from the needs / makes
    lists alone (no file is hashed). The others are exploration notebooks: common notebooks nothing reads."""
    st = state or load(root)
    g = graph(root, st)
    is_read = {e["from"] for e in g["edges"]}           # the notebooks that make something another one reads
    return {n.rel: _counts(n, n.rel in is_read) for n in st.nbs}


def _judge_notebook(st, n, g, notes):
    needed_by = [e["to"] for e in g["edges"] if e["from"] == n.rel]
    counts = _counts(n, needed_by)
    rules = g["rules"]
    why, missing = st.fails(n), []
    if not n.problem:
        why += _edited(st, n)
        why += _input_changed(st, n)
        changed, missing = _result_changed(st, n, notes)
        why += changed
        why += _undeclared(st, n, rules)
    found = {y["category"] for y in why}
    cats = [c for c in _ORDER if c in found] or ["up-to-date"]
    row = {"notebook": n.rel, "unit": n.unit.rel, "kind": n.kind, "required": counts,
           "exploration": not counts, "primary": cats[0], "categories": cats}
    run_clean = None
    if counts:
        cells, run_clean = [], not n.problem
        for r in n.recording_cells():
            entries = n.entries_of(r, n.live)
            if not entries:
                run_clean = False
            elif not all(s.get("clean") for s in entries):
                run_clean = False
                cells.append(r["index"])
        if cells:
            why.append({"detail": "not-run-clean", "cells": cells})
    behind = [] if n.problem else [e for e in _find_evidence(st, n)
                                   if e["reason"] in NBK.FILE_REASONS and not e.get("left_out")]
    for e in behind:
        why.append({"detail": "needs-not-ready", "path": e["path"], "reason": e["reason"], "notebook": e["notebook"]})
        why[-1].update({k: e[k] for k in ("cause", "cell", "above", "changed") if k in e})
    row["out_of_date"] = bool(not n.problem and ("edited" in cats or "input-changed" in cats or missing or behind
                                                 or run_clean is False))
    if counts:
        row["run_clean"] = bool(run_clean)
    if any(y.get("detail") == REBUILT_DIFFERS for y in why):
        row["check_state"] = "unchecked"
    tool = (n.clean or {}).get("cartoagent")
    tool_changed = False
    if isinstance(tool, dict):
        commit = tools.code_version().get("commit") if tool.get("commit") else None
        tool_changed = tool.get("version") != __version__ or bool(commit and commit != tool.get("commit"))
    row.update(why=why, needs=list(n.decl.needs), makes=list(n.decl.makes), needed_by=needed_by,
               free_cells=n.free, last_clean=(n.clean or {}).get("date"), seconds=(n.clean or {}).get("seconds"),
               tool_changed=tool_changed)
    if tool_changed:
        notes.append({"note": "tool_changed", "notebook": n.rel,
                      "message": "cartoagent has changed since the last clean run; nothing is out of date for it"})
    if n.rf_problem:
        notes.append({"note": "run_file_unreadable", "notebook": n.rel, "message": n.rf_problem})
    if n.live and not n.free and not n.problem:
        read = {f["path"] for s in n.live for f in _files(s.get("reads"))}
        for typed, rb in n.needs_rb:
            if not any(layout.matches(rb, p) for p in read):
                notes.append({"note": "declared_not_read", "notebook": n.rel, "path": typed})
    return row


# ------------------------------------------------------------------------------------------------ judgements

def _record_paths(st, rec, folder, text):
    """Where the file a Record names may be, most likely first: the path as written (absolute, or relative to
    the Record's working folder, to the Runbook, or to the folder of the Record), then the part of it after
    the Runbook's folder name put under the Runbook (a Record written from outside the Runbook folder, read
    on another machine or after the checkout moved)."""
    text = str(text)
    if not text or _record_index._is_url(text):
        return []
    cwd = str(rec.get("cwd") or ".")
    out = [Path(os.path.normpath(str(base / text)))
           for base in ((Path(cwd) if os.path.isabs(cwd) else st.root / cwd), st.root, folder)]
    parts = out[0].parts
    out += [st.root.joinpath(*parts[i + 1:]) for i, part in enumerate(parts[:-1]) if part == st.root.name]
    return out


def _record_file(st, rec, folder, text):
    """The file a Record names, or None when it is not on disk."""
    return next((p for p in _record_paths(st, rec, folder, text) if p.is_file()), None)


def _not_found(st, rec, folder, text):
    """How to show a file a Record names that is not on disk: relative to the Runbook when the path lies in
    it, else as written."""
    inside = [p for p in reversed(_record_paths(st, rec, folder, text)) if st.root in p.parents]
    return layout.rel_to_root(st.root, inside[0]) if inside else str(text)


def _basis(inputs):
    """[(name, path as written, sha256, content sha256 or None)] of the inputs a Record stores with a sha256."""
    out = []
    if isinstance(inputs, list):
        for v in inputs:
            out += _basis(v)
    if not isinstance(inputs, dict):
        return out
    if isinstance(inputs.get("file"), str) and isinstance(inputs.get("sha256"), str):
        out.append((None, inputs["file"], inputs["sha256"], None))
    for key, sha in inputs.items():
        if not key.endswith(_SHA_KEY) or key.endswith(_CONTENT_KEY):
            if isinstance(sha, (dict, list)):
                out += _basis(sha)
            continue
        name = key[:-len(_SHA_KEY)]
        named, content = inputs.get(name), inputs.get(name + _CONTENT_KEY)
        if isinstance(named, str) and isinstance(sha, str):
            out.append((name, named, sha, content if isinstance(content, str) else None))
        elif isinstance(named, list) and isinstance(sha, dict):         # {file name: sha256} for a list of files
            content = content if isinstance(content, dict) else {}
            for f in named:
                short = Path(str(f)).name
                if isinstance(sha.get(short), str):
                    out.append((name, str(f), sha[short], content.get(short)))
    return out


def _same_content(name, path, expect):
    """Whether a changed input still has the content hash its Record stored, read as `annotate apply` reads
    it. False when that cannot be told."""
    try:
        from ..commands._annotate import apply as A
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
        return (A.evidence_content_sha(obj) if name == "evidence" else A.answer_content_sha(obj)) == expect
    except Exception:                                       # not readable as that kind of file: it has changed
        return False


def judgements_older(root, state=None):
    """The Judgement files that are older than their basis (ADR 0014): something the Judgement was made from
    has other content now than when it was made. Reported only; nothing is out of date because of it.

        [{"note": "judgement_older_than_basis", "path": <the Judgement file, relative to the Runbook>,
          "record": <its Record>, "command": "annotate apply",
          "basis": [{"path": <relative to the Runbook>, "detail": "changed" | "not found"}],
          "message": <one plain line>}]

    One entry per Judgement file. `basis` holds only the files that changed or were not found. When none
    changed and some were not found the note is "judgement_basis_not_found": the Judgement cannot be compared.
    The module text says which files count and how the basis is read."""
    st = state or load(root)
    newest = {}                                             # file -> (time, command key, Record, its dict)
    for base, dirs, files in os.walk(st.root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in _NO_RECORDS_IN)
        for name in sorted(files):
            if not name.endswith(RECORD_SUFFIX):
                continue
            rp = Path(base) / name
            rec = _record_index._load_json(rp)
            if not isinstance(rec, dict):
                continue
            entry = (str(rec.get("time") or ""), _record_index._cmd_key(rec.get("argv") or []), rp, rec)
            for o in rec.get("outputs") or []:
                file = _record_file(st, rec, rp.parent, o)
                if file is not None and file != rp and (file not in newest or entry[0] >= newest[file][0]):
                    newest[file] = entry
    out, changed_of = [], {}
    for file in sorted(newest):
        _, key, rp, rec = newest[file]
        if not any(key[:len(c)] == c for c in JUDGEMENT_COMMANDS):
            continue
        if rp not in changed_of:
            changed, seen = [], set()
            for name, text, sha, content in _basis(rec.get("inputs")):
                src = _record_file(st, rec, rp.parent, text)
                rel = layout.rel_to_root(st.root, src) if src is not None else _not_found(st, rec, rp.parent, text)
                if rel in seen or (src is not None and st.sha(rel) == sha):
                    continue
                seen.add(rel)
                if src is None:
                    changed.append({"path": rel, "detail": "not found"})
                elif not (content and _same_content(name, src, content)):
                    changed.append({"path": rel, "detail": "changed"})
            changed_of[rp] = changed
        if changed_of[rp]:
            basis = [dict(b) for b in changed_of[rp]]
            older = ", ".join(b["path"] for b in basis if b["detail"] == "changed")
            gone = ", ".join(b["path"] for b in basis if b["detail"] == "not found")
            message = ("this Judgement is older than what it was made from: " + older + " changed after it was "
                       "made. " if older else "this Judgement cannot be compared with what it was made from. ")
            if gone:
                message += ("Not found where its Record names it: " + gone + " (moved, deleted, or not made on "
                            "this machine). ")
            out.append({"note": JUDGEMENT_OLDER if older else JUDGEMENT_NO_BASIS,
                        "path": layout.rel_to_root(st.root, file),
                        "record": layout.rel_to_root(st.root, rp), "command": " ".join(key), "basis": basis,
                        "message": message + "Nothing is run again because of it; ask the agent to check the "
                                             "Judgement again"})
    return out


# ------------------------------------------------------------------------------------------------ made from

def _writer(st, rel):
    """The notebook that makes a file: the one whose makes list names it, else the one a live entry of which
    wrote it (a Record is named in no makes list)."""
    return st.maker(rel) or next((n for n in st.nbs if rel in n.writers), None)


def _stored(files):
    """[{path, sha256, script}] of {path, sha256} entries, each path once."""
    out = {}
    for f in files:
        out.setdefault(f["path"], {"path": f["path"], "sha256": f.get("sha256"), "script": _is_script(f["path"])})
    return list(out.values())


def _dataset_list(entries):
    out = {}
    for d in entries:
        if isinstance(d, dict) and d.get("alias") is not None:
            out.setdefault(str(d["alias"]), dict(d))
    return list(out.values())


def _step_rows(n, entries):
    return [{"notebook": n.rel, "key": e.get("key"), "command": e.get("command"), "record": e.get("record")}
            for e in entries]


def _entry_records(entries):
    """The Records of run-file entries: the one each names, and every Record among its writes."""
    out = []
    for e in entries:
        out += [e["record"]] if isinstance(e.get("record"), str) else []
        out += [w["path"] for w in _files(e.get("writes")) if w["path"].endswith(RECORD_SUFFIX)]
    return list(dict.fromkeys(out))


def _source(st, rel):
    """What one file was made from (the shape of `made_from`, without `behind`)."""
    m = _writer(st, rel)
    out = {"path": rel, "kind": "no-notebook", "notebook": m.rel if m else None, "recorded": False,
           "code_sha256": None, "files": [], "datasets": [], "records": [], "steps": [], "message": NO_NOTEBOOK_MADE}
    if m is None:
        return out
    out["message"] = None
    if m.made_from and rel in dict(m.kept()):
        mf = m.made_from
        records = [posixpath.normpath(f"{m.unit.rel}/{m.item['record']}")] \
            if isinstance(m.item.get("record"), str) else []
        records += [r for r in _entry_records(m.live) if r not in records]
        out.update(kind="item", recorded=bool(records), code_sha256=mf.get("code_sha256"),
                   files=_stored(_read_files(mf)), datasets=_dataset_list(mf.get("datasets") or []),
                   records=records, steps=_step_rows(m, m.live))
    elif rel in m.writers:
        chain = _chain(m, m.writers[rel][0])
        records = _entry_records(chain)
        out.update(kind="step", recorded=bool(records), code_sha256=m.code,
                   files=_stored(f for e in chain for f in _read_files(e) if f["path"] not in m.own_writes),
                   datasets=_dataset_list(d for e in chain for d in e.get("datasets") or []),
                   records=records, steps=_step_rows(m, chain))
    else:
        out.update(kind="free-cell-code" if m.free else "no-step", code_sha256=m.code,
                   files=_stored({"path": f, "sha256": st.sha(f)} for f in _needed_files(st, m)),
                   datasets=_dataset_list(runfile.dataset_entry(st.root, a) for a in m.decl.datasets),
                   message=FREE_CODE_MADE if m.free else NO_STEP_MADE)
    return out


def _walk_sources(st, rels):
    """The sources of these files and of every file behind them that a notebook makes, each file once, the
    files given first."""
    out, seen, todo = [], set(), list(rels)
    while todo:
        f = todo.pop(0)
        if f in seen:
            continue
        seen.add(f)
        src = _source(st, f)
        out.append(src)
        if src["notebook"] is not None:
            todo += [x["path"] for x in src["files"]]
    return out


def made_from(root, path, state=None, deep=False):
    """What a result file was made from, read from the run files and item.json (nothing is run):

        {"path": <relative to the Runbook>,
         "kind": "item" | "step" | "free-cell-code" | "no-step" | "no-notebook",
         "notebook": <the notebook that makes it> | None,
         "recorded": true | false,           whether a Record of a step stands behind it
         "code_sha256": ...,                 see below
         "files": [{"path", "sha256", "script": true | false}],
         "datasets": [{"alias", "sha256"[, "catalog_sha256"]}],
         "records": [<Record, relative to the Runbook>],
         "steps": [{"notebook", "key", "command", "record"}],
         "message": <one plain line> | None}

    kind 'item': a kept file of a Display item whose item.json has `made_from`. files and datasets are those of
    `made_from` (its reads and needs, with the hashes stored when the kept image was made), code_sha256 is the
    code it was made from, records are the item's Record and the Records of the item notebook's steps.
    kind 'step': a step of a notebook wrote the file. files are what that step read from outside its notebook,
    and what the steps of the same notebook behind it read (the chain a file is judged over), with the hashes
    stored when they ran; code_sha256 is the notebook's code as it is now.
    kind 'free-cell-code': the notebook lists the file in `makes`, no step wrote it and the notebook has Free
    cell code. There is no Record and no stored hash, so `recorded` is false, `message` says the file was made
    by code that is not a cartoagent command, code_sha256 is the notebook's code as it is now and files are
    every file the notebook needs with its hash as it is now (None when it is not there).
    kind 'no-step': the same, for a notebook with no Free cell code (never run, or the writing cell is gone).
    kind 'no-notebook': no notebook makes the file (a hand-made input, a Judgement file); everything is empty.

    A saved script among the files has `script: true`. deep=True adds `behind`: the same dict for every file
    behind this one that a notebook makes (the files of `files`, what those were made from, and so on)."""
    st = state or load(root)
    walked = _walk_sources(st, [st.norm(path)]) if deep else [_source(st, st.norm(path))]
    out = walked[0]
    if deep:
        out["behind"] = [s for s in walked[1:] if s["notebook"] is not None]
    return out


def makers_behind(root, paths, state=None):
    """The notebooks that make these files, directly or through other notebooks, in run order: the notebook
    that makes each file, the notebooks that make what it was made from (as `made_from` gives it, file by
    file), and so on. For a file that no step wrote (Free cell code) the walk goes on through everything its
    notebook needs. paths: absolute, or relative to the Runbook."""
    st = state or load(root)
    found = {s["notebook"] for s in _walk_sources(st, [st.norm(p) for p in paths]) if s["notebook"] is not None}
    return [r for r in graph(root, st)["run_order"] if r in found]


# ------------------------------------------------------------------------------------------------ the results

_REASON_CATEGORY = {"step-edited": "edited", "input-changed": "input-changed", "changed-by-hand": "result-changed",
                    "missing": "result-changed", "not-run-clean": "up-to-date"}


def _export_files(st, unit):
    """(files, folders) of `report export` in a unit's results/, relative to the Runbook: see the module text.
    Both are empty when results/ holds no Record of that command."""
    files, folders = set(), []
    folder = unit.path / "results"
    try:
        records = sorted(folder.glob("*" + RECORD_SUFFIX))
    except OSError:
        records = []
    for rp in records:
        rec = _record_index._load_json(rp)
        if not isinstance(rec, dict):
            continue
        argv = [str(a) for a in rec.get("argv") or []]
        if _record_index._cmd_key(argv)[:2] != EXPORT_COMMAND and \
                not any(tuple(argv[i:i + 2]) == EXPORT_COMMAND for i in range(len(argv))):
            continue
        for o in rec.get("outputs") or []:
            file = _record_file(st, rec, rp.parent, o)
            if file is not None:
                files.add(layout.rel_to_root(st.root, file))
        name = rp.name[:-len(RECORD_SUFFIX)].split(".")[0]
        base = layout.rel_to_root(st.root, folder)
        files.update((f"{base}/{name}.html", f"{base}/{name}.draft.html"))
        folders.append(f"{base}/{name}/history/")
    return files, tuple(folders)


def _result_rows(st, units):
    rows = []
    for u in units:
        mine = [n for n in st.nbs if n.unit.rel == u.rel]
        pre = u.rel + "/results/"
        exported, export_folders = _export_files(st, u)
        on_disk = []
        for base, dirs, files in os.walk(u.path / "results"):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            on_disk += [layout.rel_to_root(st.root, Path(base) / f) for f in sorted(files) if not f.startswith(".")]
        recorded = [w for n in mine for w in n.writers if w.startswith(pre)]
        recorded += [p for n in mine for p, _ in n.kept()]
        for path in sorted(set(on_disk) | set(recorded)):
            n = next((x for x in mine if path in x.writers), None) or next((x for x in mine if x.makes(path)), None)
            if n is None or not n.makes(path):
                if path.endswith(RECORD_SUFFIX) or path.endswith(NOTE_SUFFIXES) or st.is_judgement(path):
                    continue
                if path in exported or path.startswith(export_folders):     # the files of `report export`
                    continue
                rows.append({"path": path, "made_by": n.rel if n else None, "category": "no-notebook"})
                continue
            made_by = n.rel if path in n.writers or not n.free else "free cell code"
            ok, reason = _good(st, path)
            row = {"path": path, "made_by": made_by, "category": _REASON_CATEGORY.get(reason, "up-to-date")}
            if reason:
                row["detail"] = reason
                if reason == "step-edited" and path in st._cause:
                    row["cause"] = st._cause[path]["cause"]
            elif path in st.kept:
                row["detail"] = "kept, not reproducible"
            rows.append(row)
    return rows


def judge(root, notebooks=None):
    """The state of a Runbook, from files only. The result has the status shape written in `cartoagent.notebook`
    (`NBK.status_problems` checks it).

    notebooks: paths or names of notebooks; then `notebooks` and `results` hold only those notebooks and the
    results of their units. The graph, `rules`, `run_order`, `out_of_date` and `clean` are always of the whole
    Runbook.

    Beyond the fixed keys, a notebook row may carry `check_state: "unchecked"` (an item whose newest rebuild
    differs from the kept image). Each `why` entry has a category (and `path`, `detail`), or only a detail:
    `not-run-clean` with the cells run by hand, `needs-not-ready` with a needed file that is not good to read.
    Under the category `edited`, the detail `step-edited` names a cell whose own text was edited (or a new
    cell), and `cell-above-changed` a cell that is as it was when it ran, with `above`: the cells above it
    that may have changed since (empty when that cannot be told) and `changed`: those of them that are shown
    to have changed. A `needs-not-ready` entry and a row of
    `results` whose file waits for such a cell carry `cause: "cell-above-changed"` beside the reason.
    `notes` holds findings in no category: declared_not_read, tool_changed, run_file_unreadable,
    "kept, not reproducible", judgement_older_than_basis (a Judgement file whose basis has changed) and
    judgement_basis_not_found (one whose basis is not at the recorded path); the last two come from
    `judgements_older` and are of the whole Runbook, so they are listed only when no notebooks are named."""
    st = load(root)
    g = graph(root, st)
    notes = []
    rows = {n.rel: _judge_notebook(st, n, g, notes) for n in st.nbs}
    out_of_date = [r for r in g["run_order"] if rows[r]["out_of_date"] and not rows[r]["exploration"]]
    clean = not any(not r["exploration"] and (r["out_of_date"] or "fails" in r["categories"]
                                              or "undeclared" in r["categories"]) for r in rows.values())
    # a break of a layout rule counts for every notebook, also one nothing reads yet
    clean = clean and not any("undeclared" in rows[r["notebook"]]["categories"] for r in g["rules"])
    chosen = st.nbs if notebooks is None else [st.find(x) for x in notebooks]
    chosen_rel = {n.rel for n in chosen}
    chosen_units = {n.unit.rel for n in chosen}
    if notebooks is not None:
        notes = [x for x in notes if x.get("notebook") in chosen_rel]
    else:
        notes += judgements_older(root, st)
    return {"runbook": st.name, "clean": clean,
            "notebooks": [rows[n.rel] for n in st.nbs if n.rel in chosen_rel],
            "results": _result_rows(st, [u for u in st.units if notebooks is None or u.rel in chosen_units]),
            "rules": [dict(r) for r in g["rules"]], "run_order": list(g["run_order"]),
            "out_of_date": out_of_date, "notes": notes}
