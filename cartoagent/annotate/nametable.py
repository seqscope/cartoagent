"""Label support, naming rounds, the stop rule, the Label release and combine, for the labels of one Model.

This module decides nothing. Names stay the labels of the Labels store (cartoagent.labels) and of the Names table
beside it; this module reads them, judges their gene evidence, reports, and writes local files only. It calls no
network and no LLM, and it never writes the Marker reference.

  1 identity   a label is (fit, K): factor K of the store is `<build>:<K>` (the build key fixes what K means), and
               a child of a sub-factorize op in the lineage is `<fit id>:<j>`. A lineage file of another name or
               build refuses.
  2 lights     home and abroad come from the home check's pair_verdicts table (markerref.home_abroad): home = the
               factor's own beds T<K> (tier fine), CF<K> (coarse) and L<K> (large); abroad = every other scored bed,
               sorted by enrichment (locations, not verdicts: a second site counts only when 'program supported').
               Each row's light comes from its presence rule v1 label (program supported green, genes only amber,
               no qualifying core evidence red, unassessable grey; a table without presence_v1 reads its pre-v1
               codes as legacy). The headline light is the best home light (green > amber > red), grey without
               one. Without a verdict table every light is grey and home / abroad are null: not measured. A P<b>
               bed names region b of the store's region_peel kind when the store has that region.
  3 support    per factor, from its store entry and its gene tables (top and specific genes, as the packets list
               them): `supported` when the name is not "unknown", the label is not stale, its confidence is not
               provisional, its evidence cites genes (`genes: a, b`, as `annotate packets merge` writes it), every
               cited gene is among its top / specific genes, and at least one cited gene is among its specific
               (distinguishing) genes; else `provisional`, with every failed condition as a reason. A name the user
               approved (`names approve`) is judged on the evidence of the latest pass that gave the same name.
               Children are provisional until a pass names them. Support and light are reported side by side, never
               folded into each other; the Label status (draft, approved or rejected, from the Names table beside
               the store) is reported beside both.
  4 ref diff   with a Marker reference: names resolve to its terms (the whole name as a term or synonym, else the
               term the proposal declared). new = supported names that resolve to no term (proposed with their cited
               genes as positive markers); renamed = supported names that reach a term only through the declared
               term (a synonym to add), or relabelled (prev) from another term; unsupported = named but provisional
               factors, and the terms only provisional factors resolve to; markers = cited genes of supported
               factors missing from their term's positive markers; conflicts = cited genes their term lists as
               negative. It is a proposal written beside the other outputs; writing it over the Marker reference
               refuses.
  5 rounds     `round` appends a snapshot to <stem>.rounds.json beside the store: the build, the lineage read
               ({path, ops} or null), every factor, region_<layer> and domain label, the stale labels and the
               unlabelled stale dependents, and the highest pass. Rounds are numbered 0, 1, 2, ... one after the
               other (round 0 = the genes-only names); any other number refuses. Rounds are snapshots, never
               inferred from pass numbers.
  6 stop       over the last two snapshots: stop when no label changed between them and nothing is stale
               (stable), or when the last round number has reached the budget (budget B = round 0 plus B rounds);
               the decision names which (stable, budget or both), or why it continues (changed labels, stale items,
               a first round, a build change, a lineage that changed between the rounds).
  7 release    <out>/release_v<N>/ (an existing version refuses: a Label release is never overwritten): the store
               (history included), the Names table and the lineage when present, label_status.json,
               region_labels.json (the region and domain labels, with hexagons and sections when the partitions
               are given), ref_diff.json (with a Marker reference), unresolved.tsv and provenance.json (inputs with
               sha256, parameters, the rounds ledger, the stop decision). Refused with no round recorded, while the
               stop rule says continue (unless allow_open, which records an open release), and when the build, the
               lineage, the labels, the stale labels or the unlabelled dependents differ from the last round's
               snapshot (record a round first). Every refusal comes before the first write; the bundle is written
               to a temporary directory and renamed into place.
  8 combine    two or more factors under one parent label (the user's choice): one pass sets each factor's label to
               the parent (history and prev keep the old names; confidence `combined`; evidence `combine C<n>:
               factors [...] -> <label>`). Bookkeeping only: no fit. Every dependent of those factors in the given
               partitions (a domain whose factor is one of them; a region whose factor mix lists one at
               min_share or more, or that holds such a domain) is marked stale in the store (its label text kept),
               and the op is appended to the lineage. A factor already in an earlier combine group, a label or note
               holding '|', and a partition the store recorded but not given refuse; nothing is written then.

unresolved.tsv lists: provisional factors and children (with their reasons), factors with any red home tier even
under a better headline, unlabelled / unknown / stale regions, unknown or stale domains (untagged domains are
counted, not listed), unlabelled stale dependents, and terms (or regions under two or more terms) the anatomy gate
contradicted in `persist` or more passes: revisit lambda / K, the user's choice.

Lineage file (<stem>.lineage.json beside the store, or a file given with --lineage) = {"name", "build", "ops":
[...]}; an op is {op, kind: "combine" | "subfactorize", pass_no, factors, ...}; a sub-factorize op also carries
fit_id, k, seeds and children [{id, factor, share, top, specific, n_seeds, stable}] and may carry `unlabelled`
{kind: [ids]}. `programs` is read as a synonym of `factors`.

Values: GENES_SHOWN (specific genes listed per entry) is a display cut; persist (anatomy_gate passes) is read by
the command from --persist or the Parameter file (INHERITED 2, as `annotate gate run`). No dataset value lives here.

Ported from carto-ops cartoops/factor_catalog.py (lights, status, diff, rounds, stop, release) and the combine and
stale parts of cartoops/subfactor.py; see PROVENANCE.tsv.
"""

import csv
import datetime as _dt
import logging
import os
import re
import shutil
from pathlib import Path

from cartoagent import labels as L
from cartoagent.annotate import gate as G, markerref as M
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

TOOL = "cartoagent"
SUPPORTED, PROVISIONAL = "supported", "provisional"
GREY = "grey"
RANK = {"green": 0, "amber": 1, "red": 2, GREY: 3}   # headline light: the best (lowest) over a factor's home tiers
TIER = {"T": "fine", "CF": "coarse", "L": "large"}   # the home check's own-bed prefixes
PEEL_BED = re.compile(r"^P(\d+)$")                    # a peel bed of the home check = a region of region_peel
GENES_SHOWN = 6                                      # CONVENTION: specific genes listed per entry (a display cut;
#                                                      support is judged on the full gene tables)
COMBINED = "combined"                                # confidence of a factor label set by combine
APPROVED = "approved"                                # confidence `names approve` writes
NOT_MEASURED = "not measured (no home-check verdict table)"
CHILD_REASON = "child fit: no pass names it yet"


class NameTableError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


def _order(s):
    s = str(s)
    return (0, int(s), "") if re.fullmatch(r"-?\d+", s) else (1, 0, s)


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- files beside the store

def stem(store_path):
    n = Path(store_path).name
    return n[:-len(".labels.json")] if n.endswith(".labels.json") else Path(store_path).stem


def _beside(store_path, suffix):
    p = Path(store_path)
    return p.with_name(stem(p) + suffix)


def rounds_path(store_path):
    """The rounds ledger beside a Labels store: <stem>.rounds.json."""
    return _beside(store_path, ".rounds.json")


def lineage_path(store_path):
    """The lineage of combine and sub-factorize ops beside a Labels store: <stem>.lineage.json."""
    return _beside(store_path, ".lineage.json")


def names_table_path(store_path):
    """The Names table beside a Labels store: <stem>.tsv."""
    return _beside(store_path, ".tsv")


def _sha(p):
    return L.file_sha(p) if p is not None and Path(p).is_file() else None


def _inputs(**files):
    """{role: {path, sha256}} of every given file that exists."""
    return {k: dict(path=str(Path(p).resolve()), sha256=L.file_sha(p)) for k, p in files.items()
            if p is not None and Path(p).is_file()}


# ---------------------------------------------------------------- lineage

def load_lineage(path, name, build, required=False):
    """(path or None, lineage {"name", "build", "ops"}) of a lineage file. A missing file is "no op yet" unless
    `required` (a path the user gave: a typo is not "no op"); another name or build, or a file that is not a
    lineage, refuses."""
    p = Path(path)
    if not p.is_file():
        if required:
            raise NameTableError(f"{p}: no such lineage file (omit --lineage to read <stem>.lineage.json beside the "
                                 "store)")
        return None, dict(name=name, build=build, ops=[])
    lin = L._read_json(p)
    if not isinstance(lin, dict) or not isinstance(lin.get("ops"), list):
        raise NameTableError(f"{p}: not a lineage file ({{'name', 'build', 'ops'}})")
    if lin.get("name") != name or lin.get("build") != build:
        raise NameTableError(f"{p}: lineage of {lin.get('name')!r} build {lin.get('build')!r}, this store is "
                             f"{name!r} build {build!r}: factor ids differ between builds")
    return p, lin


def _lineage(store_path, store, lineage=None):
    if lineage is not None:
        return load_lineage(lineage, store.get("name"), store.get("build"), required=True)
    return load_lineage(lineage_path(store_path), store.get("name"), store.get("build"))


def _op_factors(o):
    return [int(p) for p in (o.get("factors") if o.get("factors") is not None else o.get("programs") or [])]


# ---------------------------------------------------------------- gene tables

def tables_from_packets(packets, store):
    """({factor id: {top, specific}}, source text) from an `annotate packets` file of the store's name and build:
    the genes the annotator was shown."""
    pk = M._read(packets, "packets")
    if not isinstance(pk, dict) or not isinstance(pk.get("items"), dict) or "factor" not in pk["items"]:
        raise NameTableError(f"{packets}: not a packets file with factor packets (annotate packets)")
    if pk.get("name") != store.get("name") or pk.get("build") != store.get("build"):
        raise NameTableError(f"{packets}: packets of {pk.get('name')!r} build {pk.get('build')!r}, the store is "
                             f"{store.get('name')!r} build {store.get('build')!r}: write the packets again")
    tables = {str(i): dict(top=list(it.get("top") or []), specific=list(it.get("specific") or []))
              for i, it in pk["items"]["factor"].items()}
    src = (pk.get("sources") or {}).get("specific_genes") or "not recorded"
    where = "" if isinstance(packets, dict) else f" {Path(packets).name}"
    return tables, f"packets{where} (specific genes: {src})"


# ---------------------------------------------------------------- 2 lights

def headline(rows):
    """The best light over home rows (green > amber > red), grey without one."""
    return min((r["light"] for r in rows or ()), key=RANK.__getitem__, default=GREY)


def home_rows(rows):
    """Home rows of markerref.home_abroad with their tier (fine T<K>, coarse CF<K>, large L<K>)."""
    out = []
    for r in rows or ():
        m = M.OWN_BED.match(r["bed"])
        out.append(dict(r, tier=TIER.get(m.group(1)) if m else None))
    return sorted(out, key=lambda r: (r["tier"] or "", r["bed"]))


def abroad_rows(rows, store):
    """Abroad rows, a P<b> bed naming region b of the store's region_peel kind (with its current label)."""
    peel = L.valid_ids(store).get(L.REGION_PREFIX + "peel", set())
    out = []
    for r in rows or ():
        r = dict(r)
        m = PEEL_BED.match(r["bed"])
        if m and m.group(1) in peel:
            r["region"] = dict(layer="peel", id=m.group(1), label=_label(store, L.REGION_PREFIX + "peel", m.group(1)))
        out.append(r)
    return out


# ---------------------------------------------------------------- 3 support

def _entry_of(store, kind, i):
    e = ((store.get("labels") or {}).get(kind) or {}).get(str(i))
    return e if isinstance(e, dict) else None


def _label(store, kind, i):
    e = _entry_of(store, kind, i)
    return e.get("label") if e and str(e.get("label") or "").strip() else None


def cited_genes(evidence):
    """The genes a label's evidence cites (`genes: a, b`, markerref.proposals_to_labels); [] when none."""
    for part in str(evidence or "").split(" | "):
        if part.startswith("genes: "):
            rest = part[len("genes: "):].strip()
            return [] if rest.startswith("none cited") else [g.strip() for g in rest.split(",") if g.strip()]
    return []


def basis(e):
    """The step a label is judged on: the entry itself, or, for a name the user approved, the latest earlier pass
    that gave the same name (its confidence and evidence)."""
    if str(e.get("confidence") or "") != APPROVED:
        return e
    for h in reversed(e.get("history") or []):
        if h.get("label") == e.get("label") and str(h.get("confidence") or "") != APPROVED:
            return h
    return e


def judge(e, item):
    """(support, reasons, cited, distinguishing) of one store entry (or None) against its gene tables (module
    docstring, step 3)."""
    lab = str((e or {}).get("label") or "").strip()
    if not lab:
        return PROVISIONAL, ["unnamed"], [], []
    if lab.lower() == G.UNKNOWN:
        return PROVISIONAL, ["unknown"], [], []
    why = []
    b = basis(e)
    if e.get("stale"):
        why.append("stale: re-tag (a combine or sub-factorize op changed what it depends on)")
    if str(b.get("confidence") or "") == M.PROVISIONAL:
        why.append("confidence provisional")
    cited = cited_genes(b.get("evidence"))
    ev = {g.upper(): g for g in M.genes_of(item)}
    spec = {g.upper() for g, _ in item.get("specific", [])}
    if not cited:
        why.append("no cited gene")
    out = [g for g in cited if g.upper() not in ev]
    if out:
        why.append(f"cited gene(s) {out[:6]} are not among its top / specific genes")
    dist = [ev[g.upper()] for g in cited if g.upper() in spec]
    if cited and not dist:
        why.append("no cited gene is among its specific (distinguishing) genes")
    return (PROVISIONAL if why else SUPPORTED), why, cited, dist


def table_rows(store_path, table=None):
    """{K string: {name, status}} of the Names table beside the store (or `table`); {} when there is none."""
    from cartoagent import names as N
    p = Path(table) if table is not None else names_table_path(store_path)
    if not p.is_file():
        return {}
    rows, problems = N.parse(p)
    if problems:
        log.warning("Names table %s: %s", p, "; ".join(f"line {ln}: {m}" if ln else m for ln, m in problems[:4]))
    return {str(r["K"]): dict(name=r["name"], status=r["status"]) for r in rows}


def label_status_of(e, row):
    """The Label status of a store label: the Names table row's status when the row gives the same name; draft when
    the row names something else or there is no row (approved when `names approve` wrote it); None without a
    label."""
    lab = str((e or {}).get("label") or "").strip()
    if not lab:
        return None
    if row is not None and str(row.get("name") or "").strip() == lab:
        return row["status"]
    return APPROVED if row is None and str(e.get("confidence") or "") == APPROVED else "draft"


def _entry(key, fit, model, index, e, item, support, why, cited, dist, row=None):
    e = e or {}
    return dict(key=key, fit=fit, model=model, index=index, name=str(e.get("label") or "").strip() or None,
                confidence=str(e.get("confidence") or ""), pass_no=e.get("pass"), prev=e.get("prev"),
                stale=bool(e.get("stale")), declared_term=G._decl_term(basis(e).get("evidence") if e else None),
                support=support, reasons=why, cited=cited, distinguishing=dist,
                specific=[g for g, _ in item.get("specific", [])][:GENES_SHOWN],
                label_status=label_status_of(e, row), names_table=row)


def status_doc(store_path, tables, verdicts=None, lineage=None, table=None, sources=None):
    """The label status document of one Labels store (module docstring, steps 1-3) -> dict (nothing written).
    tables: {factor id: {top, specific}} (markerref.gene_tables or tables_from_packets)."""
    sp = Path(store_path)
    st = L.load(sp)
    b, name = st.get("build"), st.get("name")
    lin_p, lin = _lineage(sp, st, lineage)
    fids = sorted(L.valid_ids(st).get("factor", set()), key=_order)
    if not fids:
        raise NameTableError(f"{sp}: no factor ids in the store (it is created by `names approve`, `annotate "
                             "packets` or `annotate apply`)")
    tables = {str(k): v for k, v in tables.items()}
    miss, extra = [i for i in fids if i not in tables], sorted(set(tables) - set(fids), key=_order)
    if miss or extra:
        raise NameTableError(f"{sp}: the gene tables do not match the store's factors (missing {miss[:6]}, extra "
                             f"{extra[:6]}): another model?")
    if verdicts is not None and not Path(verdicts).is_file():
        raise NameTableError(f"verdict table not found: {verdicts}")
    ha = M.home_abroad(verdicts, [int(i) for i in fids]) if verdicts is not None else None
    rows = table_rows(sp, table)
    fits = {b: dict(model="store", k=len(fids))}
    by_factor = {}
    for o in lin["ops"]:
        for p in _op_factors(o):
            rec = dict(op=o.get("op"), kind=o.get("kind"))
            if o.get("kind") == "combine":
                rec.update(label=o.get("label"), factors=_op_factors(o))
            else:
                rec.update(fit_id=o.get("fit_id"), children=[f"{o.get('fit_id')}:{c.get('factor', j)}"
                                                             for j, c in enumerate(o.get("children") or [])])
            by_factor.setdefault(p, []).append(rec)
    entries = []
    for i in fids:
        e = _entry_of(st, "factor", i)
        ent = _entry(f"{b}:{i}", b, "store", int(i) if re.fullmatch(r"-?\d+", i) else i, e, tables[i],
                     *judge(e, tables[i]), row=rows.get(i))
        if ha is not None:
            h = ha.get(int(i), {"home": [], "abroad": []})
            home = home_rows(h["home"])
            ent.update(light=headline(home), home=home, abroad=abroad_rows(h["abroad"], st))
        else:
            ent.update(light=GREY, home=None, abroad=None)
        ent["lineage"] = by_factor.get(int(i))
        entries.append(ent)
    for o in lin["ops"]:
        if o.get("kind") != "subfactorize":
            continue
        fid = str(o.get("fit_id"))
        fits[fid] = dict(model="child", k=o.get("k"), seeds=o.get("seeds"), op=o.get("op"), parents=_op_factors(o),
                         parent_fit=b)
        for j, c in enumerate(o.get("children") or []):
            idx = c.get("factor", j)
            ent = _entry(f"{fid}:{idx}", fid, "child", idx, None, c, PROVISIONAL, [CHILD_REASON], [], [])
            ent.update(light=GREY, home=None, abroad=None,
                       lineage=dict(op=o.get("op"), parents=_op_factors(o), parent_fit=b, share=c.get("share"),
                                    n_seeds=c.get("n_seeds"), stable=c.get("stable")))
            entries.append(ent)

    def cnt(f):
        return {k: sum(1 for e in entries if f(e) == k) for k in sorted({str(f(e)) for e in entries})}
    return dict(name=name, build=b, fits=fits, entries=entries,
                home_check="pair_verdicts table" if verdicts is not None else NOT_MEASURED,
                note="support (gene evidence), light (home check) and label status (the user's decision) are "
                     "reported side by side; none is folded into another",
                sources=dict(sources or {}),
                inputs=_inputs(store=sp, names_table=table if table is not None else names_table_path(sp),
                               lineage=lin_p, verdicts=verdicts),
                counts=dict(support=cnt(lambda e: e["support"]), light=cnt(lambda e: e["light"]),
                            label_status=cnt(lambda e: e["label_status"]), model=cnt(lambda e: e["model"])))


# ---------------------------------------------------------------- 4 ref diff

def ref_diff(doc, ref):
    """The proposed diff of a label status document against the Marker reference (module docstring, step 4) ->
    the proposal. ref: a path or markerref.load_reference's dict. Nothing is written."""
    ref = M.as_reference(ref)
    names, _ = G.term_index(ref)
    by = {t["term"]: t for t in ref["terms"]}

    def resolve(nm, declared):
        t = names.get(str(nm).strip().upper())
        if t is not None:
            return t, "label"
        if declared and declared.strip().upper() in names:
            return names[declared.strip().upper()], "declared term"
        return None, None

    new, renamed, unsupported, markers_add, conflicts, used = {}, [], [], {}, [], {}
    for e in doc["entries"]:
        nm = e["name"]
        if not nm or nm.lower() == G.UNKNOWN:
            continue
        term, how = resolve(nm, e["declared_term"])
        if term is not None:
            used.setdefault(term, []).append(e["support"])
        if e["support"] != SUPPORTED:
            unsupported.append(dict(item=e["key"], name=nm, term=term, reasons=e["reasons"]))
            continue
        if term is None:
            d = new.setdefault(nm.upper(), dict(term=nm, positive=[], items=[], sources=[]))
            d["positive"] += [g for g in e["cited"] if g not in d["positive"]]
            d["items"].append(e["key"])
            d["sources"].append(f"label status {e['key']}")
        else:
            if how == "declared term":
                renamed.append(dict(item=e["key"], name=nm, term=term, via="declared term",
                                    proposal=f"add {nm!r} as a synonym of {term!r}"))
            pos = {g.upper() for g in by[term]["positive"]}
            neg = {g.upper() for g in by[term]["negative"]}
            add = [g for g in e["cited"] if g.upper() not in pos and g.upper() not in neg]
            if add:
                m = markers_add.setdefault(term, dict(term=term, add_positive=[], items=[]))
                m["add_positive"] += [g for g in add if g not in m["add_positive"]]
                m["items"].append(e["key"])
            bad = [g for g in e["cited"] if g.upper() in neg]
            if bad:
                conflicts.append(dict(item=e["key"], name=nm, term=term, negative_cited=bad))
        prev = e.get("prev")
        if prev and str(prev).strip().lower() != G.UNKNOWN:
            pt, _ = resolve(prev, None)
            if pt != term:
                renamed.append(dict(item=e["key"], name=nm, term=term, via="relabelled", prev=prev, prev_term=pt))
    return dict(name=doc["name"], build=doc["build"],
                marker_reference=dict(path=ref["path"], sha256=ref["sha256"], terms=len(ref["terms"])),
                note="a proposal: nothing here is written to the Marker reference; a person edits that file",
                new=list(new.values()), renamed=renamed, unsupported=unsupported,
                terms_unsupported=sorted(t for t, s in used.items() if SUPPORTED not in s),
                markers=list(markers_add.values()), conflicts=conflicts)


def write_proposal(path, diff):
    """Write a ref diff; a path that is the Marker reference itself refuses."""
    if os.path.realpath(path) == os.path.realpath(diff["marker_reference"]["path"]):
        raise NameTableError(f"{path} is the Marker reference: the diff is a proposal beside it, never a write to "
                             "it")
    L._dump(path, diff)
    return Path(path)


def write_status(out_dir, doc, diff=None, ref_path=None):
    """Write <out>/label_status.json (and ref_diff.json with a diff). -> [paths]. An output path that is the
    Marker reference refuses before anything is written."""
    out = Path(out_dir)
    sp, dp = out / "label_status.json", out / "ref_diff.json"
    for p in ([sp] + ([dp] if diff is not None else [])):
        rp = ref_path or (diff or {}).get("marker_reference", {}).get("path")
        if rp and os.path.realpath(p) == os.path.realpath(rp):
            raise NameTableError(f"{p} is the Marker reference: choose another -o (it is never overwritten)")
    paths = []
    if diff is not None:
        paths.append(write_proposal(dp, diff))
    L._dump(sp, doc)
    return [sp] + paths


# ---------------------------------------------------------------- 5 rounds

def stale_report(store, lin=None):
    """{"labels": {kind: {id: {label, reason, pass}}}, "unlabelled": {kind: [ids]}}: labels marked stale, and
    stale dependents without a label (flagged in the store, or listed in a lineage op and still unlabelled)."""
    labs, unl = {}, {}
    for kind, ent in (store.get("labels") or {}).items():
        if not isinstance(ent, dict):
            continue
        for i, e in ent.items():
            if not isinstance(e, dict) or not e.get("stale"):
                continue
            if str(e.get("label") or "").strip():
                labs.setdefault(kind, {})[str(i)] = dict(label=e["label"], reason=e.get("stale_reason", ""),
                                                        **{"pass": e.get("pass")})
            else:
                unl.setdefault(kind, set()).add(str(i))
    for o in (lin or {}).get("ops") or []:
        for kind, ids in (o.get("unlabelled") or {}).items():
            for i in ids:
                if _label(store, kind, i) is None:
                    unl.setdefault(kind, set()).add(str(i))
    return dict(labels={k: dict(sorted(v.items(), key=lambda t: _order(t[0]))) for k, v in sorted(labs.items())},
                unlabelled={k: sorted(v, key=_order) for k, v in sorted(unl.items())})


def snapshot(store_path, lineage=None):
    """{build, lineage, labels {kind: {id: label}}, stale {kind: [ids]}, unlabelled {kind: [ids]}, n_stale,
    max_pass} of the store now. lineage = {path, ops: [op ids]} of the lineage read, or None (no lineage file)."""
    sp = Path(store_path)
    st = L.load(sp)
    lin_p, lin = _lineage(sp, st, lineage)
    labs = {}
    for kind, ent in sorted((st.get("labels") or {}).items()):
        if not L.kind_ok(kind) or not isinstance(ent, dict):
            continue
        for i, e in ent.items():
            if isinstance(e, dict) and str(e.get("label") or "").strip():
                labs.setdefault(kind, {})[str(i)] = e["label"]
    rep = stale_report(st, lin)
    stale = {k: sorted(v, key=_order) for k, v in rep["labels"].items()}
    n = sum(len(v) for v in stale.values()) + sum(len(v) for v in rep["unlabelled"].values())
    return dict(build=st.get("build"),
                lineage=dict(path=str(lin_p.resolve()), ops=[o.get("op") for o in lin["ops"]]) if lin_p else None,
                labels=labs, stale=stale, unlabelled=rep["unlabelled"], n_stale=n, max_pass=L.last_pass(st))


def load_rounds(store_path):
    """(path, ledger {"name", "rounds": [...]}) beside the store: a fresh ledger when absent; a ledger of another
    store refuses."""
    st = L.load(store_path)
    p = rounds_path(store_path)
    if not p.is_file():
        return p, dict(name=st.get("name"), rounds=[])
    R = L._read_json(p)
    if not isinstance(R, dict) or not isinstance(R.get("rounds"), list) or R.get("name") != st.get("name"):
        raise NameTableError(f"{p}: not the rounds ledger of {st.get('name')!r} ({{'name', 'rounds'}})")
    return p, R


def record_round(store_path, round_no, lineage=None):
    """Append the snapshot of round `round_no` to the ledger (module docstring, step 5). -> (snapshot, path)."""
    if isinstance(round_no, bool) or not isinstance(round_no, int) or round_no < 0:
        raise NameTableError(f"round must be an integer >= 0, got {round_no!r}")
    p, R = load_rounds(store_path)
    want = R["rounds"][-1]["round"] + 1 if R["rounds"] else 0
    if round_no != want:
        raise NameTableError(f"round {round_no}: the next round is {want} (rounds go 0, 1, 2, ... one per "
                             "iteration: the budget counts them)")
    s = dict(round=round_no, recorded=_now(), **snapshot(store_path, lineage))
    L._dump(p, dict(R, rounds=R["rounds"] + [s]))
    return s, p


# ---------------------------------------------------------------- 6 stop

def label_changes(a, b):
    """{kind: [ids]} whose label differs between two snapshots' labels (added, removed or changed)."""
    out = {}
    for kind in sorted(set(a) | set(b)):
        x, y = a.get(kind, {}), b.get(kind, {})
        ids = sorted((i for i in set(x) | set(y) if x.get(i) != y.get(i)), key=_order)
        if ids:
            out[kind] = ids
    return out


def stop_decision(rounds, budget):
    """The stop rule over a rounds ledger (module docstring, step 6) -> {stop, reasons, round, budget, changed,
    n_changed, n_stale, open, message}."""
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise NameTableError(f"budget must be an integer >= 1 (rounds), got {budget!r}")
    rs = rounds["rounds"] if isinstance(rounds, dict) else rounds
    if not rs:
        raise NameTableError("no round recorded: record one (`annotate round`) before asking the stop rule")
    last = rs[-1]
    changed, why = {}, []
    if len(rs) < 2:
        why.append("first round: nothing to compare")
    elif rs[-2]["build"] != last["build"]:
        why.append(f"build changed ({rs[-2]['build']} -> {last['build']}): ids are not comparable")
    elif rs[-2].get("lineage") != last.get("lineage"):
        why.append(f"lineage changed ({rs[-2].get('lineage')} -> {last.get('lineage')}): a combine or "
                   "sub-factorize op ran, or another lineage file was read")
    else:
        changed = label_changes(rs[-2]["labels"], last["labels"])
        if changed:
            why.append(f"{sum(len(v) for v in changed.values())} label(s) changed since round {rs[-2]['round']}")
    if last["n_stale"]:
        why.append(f"{last['n_stale']} stale item(s)")
    reasons = (["stable"] if not why else []) + (["budget"] if last["round"] >= budget else [])
    msg = (f"stop: {' + '.join(reasons)} (round {last['round']} of budget {budget})" if reasons else
           f"continue: {'; '.join(why)} (round {last['round']} of budget {budget})")
    return dict(stop=bool(reasons), reasons=reasons, round=last["round"], budget=budget, changed=changed,
                n_changed=sum(len(v) for v in changed.values()), n_stale=last["n_stale"], open=why, message=msg)


# ---------------------------------------------------------------- 7 release

def _region_kinds(store):
    return sorted(k for k in L.valid_ids(store) if k.startswith(L.REGION_PREFIX))


def unresolved(doc, store, lin=None, persist=G.PERSIST):
    """([(kind, id, name, reason)] still open in a Label release (module docstring), GATE dict {domains,
    untagged})."""
    rows, n_dom, n_untagged = [], 0, 0
    for e in doc["entries"]:
        kind = "factor" if e["model"] == "store" else "child"
        if e["support"] != SUPPORTED:
            pre = "approved name; gene evidence: " if e.get("label_status") == APPROVED else ""
            rows.append((kind, e["key"], e["name"] or "", pre + "; ".join(e["reasons"])))
        red = [h for h in e["home"] or () if h["light"] == "red"]
        if red:                                          # any red tier, also under a better headline
            rows.append((kind, e["key"], e["name"] or "", "home verdict red: " + ", ".join(
                f"{h['tier'] or h['bed']} {h.get('presence') or h['verdict']}" for h in red)
                + f" (headline {e['light']})"))
    ids = L.valid_ids(store)
    for kind in _region_kinds(store) + (["domain"] if "domain" in ids else []):
        for i in sorted(ids[kind], key=_order):
            e = _entry_of(store, kind, i) or {}
            lab = str(e.get("label") or "").strip()
            n_dom += kind == "domain"
            if not lab:
                if kind != "domain":
                    rows.append((kind, i, "", "unlabelled"))
                else:                                    # an untagged domain is the common case: counted
                    n_untagged += 1
            elif lab.lower() == G.UNKNOWN:
                rows.append((kind, i, lab, "unknown"))
            elif e.get("stale"):
                rows.append((kind, i, lab, "stale: re-tag"))
    for kind, i_s in stale_report(store, lin)["unlabelled"].items():
        rows += [(kind, i, "", "unlabelled dependent of a combine or sub-factorize op") for i in i_s]
    for d in G.persistent(G.gate_checks(store), persist):
        if d["by"] == "term":
            rows.append(("term", d["term"], "", f"contradicted by the anatomy gate in passes {d['passes']} "
                                                f"({', '.join(d['items'])}): revisit lambda / K (the user's choice)"))
        else:
            kind, i = d["item"].rsplit(":", 1)
            rows.append((kind, i, "", f"contradicted by the anatomy gate in passes {d['passes']} under terms "
                                      f"{d['terms']}: revisit lambda / K (the user's choice)"))
    return rows, dict(domains=n_dom, untagged=n_untagged)


def region_labels(store, parts=()):
    """{name, build, layers: {layer: {id: {label, confidence, evidence, pass_no, stale, hex, sections}}}, domains:
    {...}}: the region and domain labels of the store, with their footprint from the partitions given (hex and
    sections null for a layer not given)."""
    by_layer = {P["layer"]: P for P in parts}
    dom_part = next((P for P in parts if P["domains"]), None)

    def ent(kind, i, extra):
        e = _entry_of(store, kind, i) or {}
        return dict(label=e.get("label"), confidence=e.get("confidence", ""), evidence=e.get("evidence", ""),
                    pass_no=e.get("pass"), stale=bool(e.get("stale")), **extra)

    def foot(item, more=()):
        if item is None:
            return dict(hex=None, sections=None, **{k: None for k in more})
        return dict(hex=item["hex"], sections=item["sections"], **{k: item.get(k) for k in more})
    ids = L.valid_ids(store)
    layers = {}
    for kind in _region_kinds(store):
        ly = kind[len(L.REGION_PREFIX):]
        P = by_layer.get(ly)
        layers[ly] = {i: ent(kind, i, foot(P["regions"].get(i) if P else None))
                      for i in sorted(ids[kind], key=_order)}
    doms = {i: ent("domain", i, foot(dom_part["domains"].get(i) if dom_part else None, ("kind", "factor")))
            for i in sorted(ids.get("domain", ()), key=_order)}
    return dict(name=store.get("name"), build=store.get("build"),
                partitions={ly: dict(path=P["path"], key=P["key"]) for ly, P in by_layer.items()},
                layers=layers, domains=doms)


def release(store_path, out_dir, version, budget, tables, verdicts=None, lineage=None, ref=None, allow_open=False,
            persist=G.PERSIST, parts=(), table=None, sources=None, inputs=None, gates=None, dry_run=False):
    """Write the Label release <out>/release_v<version>/ (module docstring, step 7). -> {path, stop, counts,
    unresolved, gate, files}. tables: the gene tables, or a zero-argument callable returning them (called only
    after every refusal about versions, rounds and moved labels). inputs: extra {role: path} recorded with sha256.
    gates: the gate values used (the Params report: value, source, provenance per key), or a zero-argument
    callable returning them after the tables are read; recorded in provenance.json.
    dry_run: every check runs, nothing is written."""
    sp = Path(store_path)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise NameTableError(f"version must be an integer >= 1, got {version!r}")
    dest = Path(out_dir) / f"release_v{version}"
    if dest.exists():
        raise NameTableError(f"{dest}: exists (a Label release is never overwritten: give the next version)")
    for f in (verdicts, ref if not isinstance(ref, dict) else None):
        if f is not None and not Path(f).is_file():
            raise NameTableError(f"not found: {f}")
    rp, R = load_rounds(sp)
    if not R["rounds"]:
        raise NameTableError(f"{rp}: no round recorded: record one (`annotate round`) before a Label release, open "
                             "or not")
    stop = stop_decision(R, budget)
    if not allow_open and not stop["stop"]:
        raise NameTableError(f"the stop rule says {stop['message']}: release refused (--allow-open records an open "
                             "release)")
    now, last = snapshot(sp, lineage), R["rounds"][-1]
    moved = [k for k in ("build", "lineage", "stale", "unlabelled") if last.get(k) != now[k]]
    if moved:
        raise NameTableError(f"{', '.join(moved)} differ from round {last['round']}'s snapshot "
                             f"({ {k: last.get(k) for k in moved} } -> { {k: now[k] for k in moved} }): record a round "
                             "first (with the same --lineage), so the release is a recorded state")
    ch = label_changes(last["labels"], now["labels"])
    if ch:
        raise NameTableError(f"labels changed since round {last['round']} ({ {k: len(v) for k, v in ch.items()} }): "
                             "record a round first, so the release is a recorded state")
    st = L.load(sp)
    M.check_store_partitions(st, parts, str(sp))
    tb = tables() if callable(tables) else tables
    doc = status_doc(sp, tb, verdicts, lineage, table, sources)
    diff = ref_diff(doc, ref) if ref is not None else None
    lin_p, lin = _lineage(sp, st, lineage)
    unres, gate = unresolved(doc, st, lin, persist)
    tbl = Path(table) if table is not None else names_table_path(sp)
    from cartoagent import __version__
    prov = dict(tool=f"{TOOL} names release", cartoagent_version=__version__, what="Label release",
                name=st.get("name"), build=st.get("build"), version=version, created=_now(),
                inputs=_inputs(store=sp, names_table=tbl, lineage=lin_p, rounds=rp, verdicts=verdicts,
                               marker_reference=None if ref is None or isinstance(ref, dict) else ref,
                               **{f"partition_{P['layer']}": P["path"] for P in parts},
                               **{k: v for k, v in (inputs or {}).items() if v is not None}),
                parameters=dict(budget=budget, allow_open=bool(allow_open), persist=persist),
                gates=list((gates() if callable(gates) else gates) or []),
                sources=dict(sources or {}), stop=stop, rounds=R["rounds"],
                counts=dict(doc["counts"], unresolved=len(unres)))
    if diff is not None and isinstance(ref, dict):
        prov["inputs"]["marker_reference"] = dict(path=diff["marker_reference"]["path"],
                                                  sha256=diff["marker_reference"]["sha256"])
    files = [sp.name] + ([tbl.name] if tbl.is_file() else []) + ([lin_p.name] if lin_p else []) + [
        "label_status.json", "region_labels.json"] + (["ref_diff.json"] if diff is not None else []) + [
        "unresolved.tsv", "provenance.json"]
    res = dict(path=str(dest), stop=stop, counts=prov["counts"], unresolved=len(unres), gate=gate, files=files,
               open=bool(allow_open and not stop["stop"]), dry_run=bool(dry_run))
    if dry_run:
        return res
    tmp = Path(out_dir) / f".release_v{version}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)                               # a crashed earlier attempt: never released
    tmp.mkdir(parents=True)
    shutil.copyfile(sp, tmp / sp.name)
    if tbl.is_file():
        shutil.copyfile(tbl, tmp / tbl.name)
    if lin_p:
        shutil.copyfile(lin_p, tmp / lin_p.name)
    L._dump(tmp / "label_status.json", doc)
    L._dump(tmp / "region_labels.json", region_labels(st, parts))
    if diff is not None:
        L._dump(tmp / "ref_diff.json", diff)
    with open(tmp / "unresolved.tsv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["kind", "id", "name", "reason"])
        w.writerows([[str(c).replace("\t", " ").replace("\n", " ") for c in r] for r in unres])
    L._dump(tmp / "provenance.json", prov)
    os.replace(tmp, dest)
    return res


# ---------------------------------------------------------------- 8 combine and stale

def factor_ids(store, factors, least=1):
    """Sorted int factor ids, each a factor of the store, given once, at least `least`. Else NameTableError."""
    ps = list(factors)
    if any(isinstance(p, bool) for p in ps):
        raise NameTableError(f"factors {ps!r}: integers")
    try:
        ints = [int(p) for p in ps]
    except (TypeError, ValueError):
        raise NameTableError(f"factors {ps!r}: integers") from None
    errs = []
    if len(ints) < least:
        errs.append(f"{len(ints)} factor(s) given, at least {least} needed")
    if len(set(ints)) != len(ints):
        errs.append(f"repeated factor(s) {sorted({p for p in ints if ints.count(p) > 1})}")
    valid = L.valid_ids(store).get("factor", set())
    bad = sorted({p for p in ints if str(p) not in valid})
    if bad:
        errs.append(f"factor(s) {bad} are not factors of the store ({len(valid)} factors)")
    if errs:
        raise NameTableError("; ".join(errs))
    return sorted(ints)


def dependents(parts, factors, min_share=0.0):
    """{kind: {id: reason}} of the region and domain ids that depend on `factors` in the partitions (module
    docstring, step 8), ids as strings in id order."""
    ch = {int(p) for p in factors}
    out, dom, home = {}, {}, {}
    for P in parts:
        for d, x in P["domains"].items():
            if x["factor"] is not None and int(x["factor"]) in ch:
                dom[str(d)] = f"domain of factor {int(x['factor'])}"
                home[str(d)] = (P["layer"], x)
    if dom:
        out["domain"] = dict(sorted(dom.items(), key=lambda t: _order(t[0])))
    for P in parts:
        ent = {}
        for r, e in P["regions"].items():
            why = [f"lists factor {int(k)} (share {float(s):.3g})" for k, s in e["comp"]
                   if int(k) in ch and float(s) >= min_share]
            for d, (ly, x) in home.items():
                num = int(d) if re.fullmatch(r"-?\d+", d) else None
                held = ly == P["layer"] and ((e["class_token"] is not None and x["class_token"] == e["class_token"])
                                             or (num is not None and num in e["members"]))
                if held:
                    why.append(f"holds domain {d} (factor {int(x['factor'])})")
            if why:
                ent[str(r)] = "; ".join(why)
        if ent:
            out[L.REGION_PREFIX + P["layer"]] = dict(sorted(ent.items(), key=lambda t: _order(t[0])))
    return out


def _next_op(lin, prefix):
    return f"{prefix}{1 + sum(1 for o in lin['ops'] if str(o.get('op', '')).startswith(prefix))}"


def mark_stale(store_path, deps, op, build=None):
    """Mark every dependent stale in one write (its label text kept; a later pass that sets it clears the flag).
    -> {kind: [ids without a label]}."""
    sp = Path(store_path)
    st = L.load(sp) if build is None else L._load_same_build(sp, build)
    valid, errs = L.valid_ids(st), []
    for kind, ent in deps.items():
        bad = [i for i in ent if str(i) not in valid.get(kind, set())]
        if bad:
            errs.append(f"{kind}: ids {bad[:6]} are not in the store")
    if errs:
        raise NameTableError(f"{sp}: " + "; ".join(errs) + " (another partition?)")
    unl = {}
    for kind, ent in deps.items():
        cur = st["labels"].setdefault(kind, {})
        for i, why in ent.items():
            e = cur.setdefault(str(i), {})
            e["stale"] = True
            e["stale_reason"] = f"{op}: {why}; re-tag"
            if not str(e.get("label") or "").strip():
                unl.setdefault(kind, []).append(str(i))
    L._dump(sp, st)
    return unl


def combine(store_path, factors, label, pass_no, parts=(), note="", min_share=0.0, lineage=None, by=None,
            dry_run=False):
    """Combine >= 2 factors under one parent label and mark their dependents stale (module docstring, step 8).
    -> the op record (with `lineage`, the lineage file written, and `written`)."""
    if isinstance(pass_no, bool) or not isinstance(pass_no, int) or pass_no < 1:
        raise NameTableError(f"pass must be an integer >= 1, got {pass_no!r}")
    if isinstance(min_share, bool) or not isinstance(min_share, (int, float)) or not 0 <= float(min_share) <= 1:
        raise NameTableError(f"min share must be a number in [0, 1], got {min_share!r}")
    if not isinstance(label, str) or not label.strip():
        raise NameTableError("combine needs a non-empty parent label")
    if "|" in label or "|" in str(note or ""):
        raise NameTableError(f"combine label {label!r} / note {note!r}: '|' separates evidence parts (a note "
                             "could declare a term)")
    sp = Path(store_path)
    st = L.load(sp)
    ks = factor_ids(st, factors, least=2)
    parts = list(parts)
    M.partition_ids(parts)                               # two partitions of one layer refuse
    M.check_store_partitions(st, parts, str(sp))
    missing = sorted(set(st.get("partitions") or {}) - {P["layer"] for P in parts})
    if missing:
        raise NameTableError(f"{sp}: the store holds labels cut from partition layer(s) {missing}: give each with "
                             "--regions LAYER=PARTITION.geojson so their dependents can be marked stale")
    last = L.last_pass(st)
    if pass_no <= last:
        raise NameTableError(f"pass {pass_no} does not increase: the store already has pass {last} (use "
                             f"{last + 1})")
    lp = Path(lineage) if lineage is not None else lineage_path(sp)
    _, lin = load_lineage(lp, st.get("name"), st.get("build"))
    taken = {p: o.get("op") for o in lin["ops"] if o.get("kind") == "combine" for p in _op_factors(o)}
    clash = sorted(p for p in ks if p in taken)
    if clash:
        raise NameTableError(f"factor(s) {clash} already combined in {sorted({taken[p] for p in clash})}: one "
                             "group per factor")
    op = _next_op(lin, "C")
    deps = dependents(parts, ks, float(min_share))
    valid = L.valid_ids(st)
    bad = [f"{kind}: {[i for i in ent if i not in valid.get(kind, set())][:6]}" for kind, ent in deps.items()
           if any(i not in valid.get(kind, set()) for i in ent)]
    if bad:
        raise NameTableError(f"{sp}: dependents not in the store ({'; '.join(bad)}): record the partition with "
                             "`annotate packets --regions` first")
    unl = {kind: [i for i in ent if _label(st, kind, i) is None] for kind, ent in deps.items()}
    unl = {k: v for k, v in unl.items() if v}
    ev = f"combine {op}: factors {ks} -> {label.strip()!r}" + (f" | note: {note}" if note else "")
    rec = dict(op=op, kind="combine", pass_no=pass_no, factors=ks, label=label.strip(), note=str(note or ""),
               previous={str(p): _label(st, "factor", p) for p in ks}, min_share=float(min_share),
               stale=deps, unlabelled=unl, recorded=_now())
    new_lin = dict(lin, ops=lin["ops"] + [rec])
    L._strict(new_lin)                                   # a non-finite number refuses before the store is touched
    if dry_run:
        return dict(rec, lineage=str(lp), written=False)
    L.merge(sp, {"name": st.get("name"), "build": st.get("build"),
                 "labels": {"factor": {str(p): dict(label=label.strip(), confidence=COMBINED, evidence=ev)
                                       for p in ks}}},
            pass_no, by=by, source=f"annotate combine {op}", build=st.get("build"))
    if deps:
        mark_stale(sp, deps, f"combine {op}", build=st.get("build"))
    L._dump(lp, new_lin)
    return dict(rec, lineage=str(lp), written=True)
