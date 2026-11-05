"""Anatomy gate: test the region and domain labels of a Labels store against the user's Anatomy reference.

Factor names are not gated here: they rest on their genes (annotate packets). A label naming a structure the Anatomy
reference says is ABSENT from every Tissue section its region covers is contradicted: the label becomes "unknown",
so the next naming round proposes it again. Everything else passes as "not contradicted", never as confirmed. The
gate changes labels only that way; a term that keeps failing earns a report line recommending a look at lambda / K,
never an automatic change.

  1 anatomy     the Anatomy reference: a TSV (one row per Tissue section, list cells separated by `;`) or a JSON
                file ({"sections": [...]} or a bare list of objects). Fields: section (required: a Tissue section
                id, e.g. S01 or a reference id), plane, stage (a number in the Marker reference's stage scale),
                present, absent, not_in_field, not_identified (structure lists), adjacent (pairs expected to touch
                in that section: `a|b` cells in a TSV; [a, b] or "a|b" in JSON), rois, note (carried into the
                report, not read). Every structure resolves through the Marker reference (term or synonym,
                case-insensitive) to its term. Every error is collected and refused together (exit 4): an unknown
                field, an empty section id or one listed twice, a stage that is not a number, a structure the
                Marker reference does not know, a structure in two lists of one section, a structure absent or not
                in field while one of its children (reference parents) is present there, an adjacency cell that is
                not a pair or pairs a structure with itself.
  2 sections    the Tissue sections each region and domain covers: its own `sections` / `section` property in the
                partition; else the features of a sections GeoJSON (--sections; id = its `section` property or its
                title) its polygon overlaps; else the Sample is one section, and the Anatomy reference must then
                have exactly one row. Every section holding a region needs a row (a row may list nothing: a section
                left out would pass every label unchecked), and every row must name a known section. A
                tissue-domains run given as a partition (markerref.read_tissue_run) carries its own section ids
                ('0', '1', ... from its sections stage) when it has two or more sections, and none when it has one
                (the one-section rule then applies); its regions and domains are outlined from their hexagons, so
                --sections and the adjacency check work on them as on a partition.
  3 term        per region or domain label (kinds region_<layer> and domain of the store; a domain is judged over
                its own sections): "unknown" is skipped; the whole label (stripped, case-insensitive) as a reference
                term or synonym, else the `term: X` the proposal declared (annotate packets merge writes it into the
                label's evidence). No substring search: a label naming no term this way is `unresolved` (reported,
                never judged).
  4 verdict     T contradicts section s when T or one of its reference ancestors is listed absent in s. The label
                is `contradicted` when that holds in EVERY section the region covers. Otherwise `not_contradicted`,
                with warnings: contradicted in some sections only, T (or an ancestor) not in field in a section (not
                in field never rejects), a section stage outside T's stage window. "not identified" and an unlisted
                structure are no evidence of absence; a listed present T (or a child of T) is reported as such and
                is still only "not contradicted".
  5 write       every refusal comes before the first write. Each judged label gets an independent check through
                labels.merge (label = the label checked, confidence `anatomy_gate:<status>`, evidence
                `term=<T> | sections=<ids> | <reason> | anatomy <sha12>`), then a pass sets every contradicted label
                to "unknown" (history and prev kept). --dry-run writes no label.
  6 persistent  per term, the distinct passes whose anatomy-gate checks found it contradicted (this run included),
                and per region the same over every term it was labelled with. At `persist` passes or more:
                `RECOMMEND revisit lambda / K: ...`, a report line only (a region gets its own line when it failed
                under two or more terms). The count is per label term and per region, not per absent structure.
  7 adjacency   (optional) the expected neighbours of a not-contradicted label's term T: the Anatomy reference's
                pairs naming T in the region's sections and the Marker reference's `adjacent` pairs naming T (read
                both ways), less those absent or not in field in every one of its sections. Two regions of one
                layer touch when their polygons lie within `touch_um` micrometres and they share a section
                (shapely; this replaces carto-ops qc_checks.hex_graph). A region whose layer holds a region carrying
                an expected neighbour (its term or a child of it), none of which it touches, gets the warning `no
                expected neighbour touches`; with no carrier in the layer the check is `untestable`. A warning,
                never a reject.

Values (docs/adr/0006-parameter-files.md): persist (Parameter-file key gate.persist_passes) defaults to 2, INHERITED
from the carto-ops pup / MOSTA profiles (DRAFT there); touch_um (gate.touch_um) has no default: it depends on the
partition's geometry, and --adjacency without it exits 4.

Ported from carto-ops cartoops/anatomy_gate.py; see PROVENANCE.tsv.
"""

import logging
import math
import re
from pathlib import Path

from cartoagent import labels as L
from cartoagent.annotate import markerref as M
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

GATE = M.GATE
UNKNOWN = "unknown"
FIELDS = ("section", "plane", "stage", "present", "absent", "not_in_field", "not_identified", "adjacent", "rois",
          "note")
STATUSES = ("present", "absent", "not_in_field", "not_identified")
CHECK_EV = re.compile(r"^term=(.+?) \| ")              # the term of an anatomy-gate check's evidence
PERSIST = 2
PERSIST_PROVENANCE = ("INHERITED: carto-ops anatomy_gate.persist_passes = 2 (pup_xenium5k and mosta_stereoseq "
                      "profiles, DRAFT there)")


class GateError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError."""


def _order(s):
    s = str(s)
    return (0, int(s), "") if re.fullmatch(r"-?\d+", s) else (1, 0, s)


# ---------------------------------------------------------------- terms

def term_index(ref):
    """(names {TERM or SYNONYM upper: term}, parent {term: parent or None}) of a Marker reference."""
    names, parent = {}, {}
    for t in ref["terms"]:
        parent[t["term"]] = t["parent"]
        for k in [t["term"]] + t["synonyms"]:
            names[k.strip().upper()] = t["term"]
    return names, parent


def lineage(term, parent):
    """[term, its parent, ..., the root] (load_reference refuses cycles)."""
    out = [term]
    while parent.get(out[-1]) is not None:
        out.append(parent[out[-1]])
    return out


def _decl_term(evidence):
    """The `term: X` a proposal declared in a label's evidence, or None."""
    for part in str(evidence or "").split(" | "):
        if part.startswith("term: "):
            return part[len("term: "):].strip() or None
    return None


def label_term(entry, names):
    """(term or None, how) of a label entry (module docstring, step 3): how = "label", "declared term" or None."""
    t = names.get(str(entry.get("label", "")).strip().upper())
    if t is not None:
        return t, "label"
    d = _decl_term(entry.get("evidence"))
    if d is not None and d.upper() in names:
        return names[d.upper()], "declared term"
    return None, None


# ---------------------------------------------------------------- 1 anatomy

def _pairs(v):
    """Adjacency pairs of a cell: `a|b;c|d`, or a JSON list of [a, b] / "a|b". -> ([(a, b)], [bad items])."""
    items = v if isinstance(v, list) else M.cell_list(v)
    out, bad = [], []
    for it in items:
        p = it if isinstance(it, list) else str(it).split("|")
        p = [str(x).strip() for x in p]
        if len(p) != 2 or not all(p):
            bad.append(it)
        else:
            out.append((p[0], p[1]))
    return out, bad


def _section_id(s):
    """A section id as text: an integral number reads as its integer ('1.0' -> '1'); blank -> None."""
    if s is None or isinstance(s, bool):
        return None
    if isinstance(s, (int, float)):
        if isinstance(s, float) and not (math.isfinite(s) and s.is_integer()):
            return None
        return str(int(s))
    t = str(s).strip()
    return t or None


def load_anatomy(path, ref):
    """The Anatomy reference (module docstring, step 1) -> {"path", "sha256", "sections": {section id: {plane,
    stage, present, absent, not_in_field, not_identified (sorted terms), adjacent [[a, b]] (terms), rois, note}}}.
    ref: load_reference's dict or a path. Every error refuses together (GateError, exit 4)."""
    p = Path(path)
    if not p.is_file():
        raise GateError(f"Anatomy reference not found: {p}")
    ref = M.as_reference(ref)
    names, parent = term_index(ref)
    errs, secs = [], {}
    try:
        rows = M.read_rows(p, "Anatomy reference", "sections")
    except M.MarkerRefError as e:
        raise GateError(str(e)) from e
    for where, r in rows:
        bad = sorted(set(r) - set(FIELDS))
        if bad:
            errs.append(f"{where}: unknown field(s) {bad} (allowed {list(FIELDS)})")
        sid = _section_id(r.get("section"))
        if sid is None or "|" in sid or "," in sid:
            errs.append(f"{where}: section {r.get('section')!r} is not a section id")
            continue
        where = f"{where} (section {sid})"
        if sid in secs:
            errs.append(f"{where}: listed twice")
            continue
        d = dict(plane=str(r.get("plane") or "").strip(), stage=M.stage_value(r.get("stage"), where, errs),
                 rois=M.cell_list(r.get("rois")), note=str(r.get("note") or "").strip())
        owner = {}
        for st in STATUSES:
            terms = []
            for x in M.cell_list(r.get(st)):
                t = names.get(x.upper())
                if t is None:
                    errs.append(f"{where}: {st} structure {x!r} is not a Marker reference term or synonym")
                    continue
                if t in owner and owner[t] != st:
                    errs.append(f"{where}: {t!r} is both {owner[t]} and {st}")
                owner.setdefault(t, st)
                terms.append(t)
            d[st] = sorted(set(terms))
        for pr in d["present"]:                         # a present child under an absent / not-in-field ancestor
            for a in lineage(pr, parent)[1:]:
                if a in d["absent"] or a in d["not_in_field"]:
                    errs.append(f"{where}: {a!r} is {'absent' if a in d['absent'] else 'not_in_field'} but its "
                                f"child {pr!r} is present")
        prs, badp = _pairs(r.get("adjacent"))
        if badp:
            errs.append(f"{where}: adjacent {badp[:4]} are not pairs a|b")
        adj = []
        for a, b in prs:
            ta, tb = names.get(a.upper()), names.get(b.upper())
            for x, t in ((a, ta), (b, tb)):
                if t is None:
                    errs.append(f"{where}: adjacent structure {x!r} is not a Marker reference term or synonym")
            if ta is not None and tb is not None:
                if ta == tb:
                    errs.append(f"{where}: adjacent pair {a!r}|{b!r} names one term")
                else:
                    adj.append(sorted([ta, tb]))
        d["adjacent"] = sorted(map(list, {tuple(q) for q in adj}))
        secs[sid] = d
    if errs:
        raise GateError(f"{p}: " + "; ".join(errs))
    return dict(path=str(p.resolve()), sha256=L.file_sha(p), sections=dict(sorted(secs.items(),
                                                                               key=lambda t: _order(t[0]))))


def as_anatomy(anat, ref):
    return load_anatomy(anat, ref) if isinstance(anat, (str, Path)) else anat


# ---------------------------------------------------------------- 2 sections

def read_sections(path):
    """{section id: shapely geometry} of a Tissue sections GeoJSON (id = the `section` property, else the
    feature's title)."""
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from cartoagent import roi as roimod
    out, errs = {}, []
    for i, (name, g, props) in enumerate(roimod.iter_features(path)):
        sid = _section_id(props.get("section")) or _section_id(name)
        if sid is None:
            errs.append(f"feature #{i + 1}: no section id (a `section` property or a title)")
            continue
        geom = shape(g)
        out[sid] = unary_union([out[sid], geom]) if sid in out else geom
    if errs:
        raise GateError(f"{path}: " + "; ".join(errs))
    if not out:
        raise GateError(f"{path}: no Tissue section feature")
    return out


def assign_sections(parts, anat, sections=None):
    """({(kind, id): [section ids]}, known section ids, mode) for the regions and domains of the partitions
    (module docstring, step 2). mode: 'partition', 'sections file' or 'one section'. Refuses a mix of regions with
    and without their own sections, a region overlapping no section, and (one-section mode) an Anatomy reference
    with other than one row."""
    items = []
    for P in parts:
        for r, e in P["regions"].items():
            items.append(((L.REGION_PREFIX + P["layer"], r), e))
        for d, e in P["domains"].items():
            items.append((("domain", d), e))
    own = [k for k, e in items if e["sections"] is not None]
    if own:
        missing = [f"{k[0]} {k[1]}" for k, e in items if e["sections"] is None]
        if missing:
            raise GateError(f"regions {missing[:6]} carry no sections property while others do: give every region "
                            "its sections, or none and a sections file")
        out = {k: sorted(set(e["sections"]), key=_order) for k, e in items}
        known = {s for v in out.values() for s in v}
        return out, known, "partition"
    if sections is not None:
        secs = read_sections(sections) if isinstance(sections, (str, Path)) else sections
        out, none = {}, []
        for k, e in items:
            hit = sorted((s for s, g in secs.items() if e["geom"].intersection(g).area > 0), key=_order)
            if not hit:
                none.append(f"{k[0]} {k[1]}")
            out[k] = hit
        if none:
            raise GateError(f"regions {none[:6]} overlap no Tissue section of {sections}")
        return out, set(secs), "sections file"
    ids = list(anat["sections"])
    if len(ids) != 1:
        raise GateError(f"{anat['path']}: {len(ids)} sections, but the regions carry no section ids and no "
                        "sections file was given: the Sample is one section, so give one row (or --sections)")
    return {k: [ids[0]] for k, _ in items}, {ids[0]}, "one section"


def check_sections(anat, want, known, where="anatomy"):
    """Refuse unless every section holding a region has an anatomy row and every row names a known section."""
    have = set(anat["sections"])
    errs = []
    if want - have:
        errs.append(f"sections {sorted(want - have, key=_order)[:8]} hold regions but have no anatomy row (a row "
                    "may list nothing; a section left out would pass every label unchecked)")
    if have - set(known):
        errs.append(f"anatomy sections {sorted(have - set(known), key=_order)[:8]} are not sections of the regions "
                    f"{sorted(known, key=_order)[:8]} (another Sample or another section table?)")
    if errs:
        raise GateError(f"{where}: " + "; ".join(errs))


# ---------------------------------------------------------------- 4 verdict

def judge(term, sections, anat, parent, stage_window=None):
    """The verdict of one label's term over its region's sections (module docstring, step 4) -> {status, sections,
    contradicted [[section, structure]], not_in_field [[section, structure]], present [sections], warnings,
    reason}."""
    lin = lineage(term, parent)
    con, nif, pres, warn = [], [], [], []
    for s in sections:
        a = anat["sections"][s]
        hit = next((x for x in lin if x in a["absent"]), None)
        if hit is not None:
            con.append([s, hit])
            continue
        out = next((x for x in lin if x in a["not_in_field"]), None)
        if out is not None:
            nif.append([s, out])
        elif any(term in lineage(p, parent) for p in a["present"]):
            pres.append(s)
        if stage_window is not None and a["stage"] is not None:
            lo, hi = stage_window
            if (lo is not None and a["stage"] < lo) or (hi is not None and a["stage"] > hi):
                warn.append(f"section {s} stage {a['stage']:g} outside {term!r}'s stage window "
                            f"[{'' if lo is None else f'{lo:g}'}, {'' if hi is None else f'{hi:g}'}]")
    status = "contradicted" if sections and len(con) == len(sections) else "not_contradicted"
    if con and status != "contradicted":
        warn.append(f"absent in section(s) {[s for s, _ in con]} only, of {list(sections)}")
    if nif:
        warn.append("not in field in section(s) " + ", ".join(f"{s} ({x})" for s, x in nif))
    if status == "contradicted":
        reason = "absent in section(s) " + ", ".join(f"{s} ({x})" for s, x in con)
    elif pres:
        reason = f"listed present in section(s) {pres}"
    else:
        reason = "not described in its section(s)"
    return dict(status=status, sections=list(sections), contradicted=con, not_in_field=nif, present=pres,
                warnings=warn, reason=reason)


# ---------------------------------------------------------------- 6 persistent

def gate_checks(store):
    """[(kind, id, pass, status, term)] of every anatomy-gate check in a store's region and domain kinds. A check
    tagged `anatomy_gate:` whose evidence does not parse refuses (the gate wrote it; a hand edit is not skipped)."""
    out = []
    for kind, ent in (store.get("labels") or {}).items():
        if not (kind.startswith(L.REGION_PREFIX) or kind == "domain") or not isinstance(ent, dict):
            continue
        for i, e in ent.items():
            for c in (e.get("checks") or []) if isinstance(e, dict) else []:
                conf = str(c.get("confidence", ""))
                if not conf.startswith(GATE + ":"):
                    continue
                m = CHECK_EV.match(str(c.get("evidence", "")))
                if not m:
                    raise GateError(f"{kind} {i}: an {GATE} check with evidence {c.get('evidence')!r} (expected "
                                    "'term=<T> | ...')")
                out.append((kind, str(i), int(c.get("pass")), conf[len(GATE) + 1:], m.group(1)))
    return out


def persistent(checks, persist):
    """[{by: "term", term, passes, items}] of the terms found contradicted in >= persist distinct passes, then
    [{by: "region", item, terms, passes}] of the regions contradicted in >= persist distinct passes under two or
    more terms; most passes first."""
    if isinstance(persist, bool) or not isinstance(persist, int) or persist < 1:
        raise GateError(f"persist must be an integer >= 1, got {persist!r}")
    by, reg = {}, {}
    for kind, i, p, status, term in checks:
        if status == "contradicted":
            d = by.setdefault(term, dict(passes=set(), items=set()))
            d["passes"].add(p)
            d["items"].add(f"{kind}:{i}")
            r = reg.setdefault(f"{kind}:{i}", dict(passes=set(), terms=set()))
            r["passes"].add(p)
            r["terms"].add(term)
    out = [dict(by="term", term=t, passes=sorted(d["passes"]), items=sorted(d["items"])) for t, d in by.items()
           if len(d["passes"]) >= persist]
    regs = [dict(by="region", item=k, terms=sorted(r["terms"]), passes=sorted(r["passes"])) for k, r in reg.items()
            if len(r["passes"]) >= persist and len(r["terms"]) >= 2]
    return (sorted(out, key=lambda d: (-len(d["passes"]), d["term"])) +
            sorted(regs, key=lambda d: (-len(d["passes"]), d["item"])))


# ---------------------------------------------------------------- 7 adjacency

def contacts(regions, secmap, kind, touch_um):
    """{region id: set of region ids it touches} on one layer: polygons within `touch_um` µm that share a
    section."""
    ids = sorted(regions, key=_order)
    out = {}
    for a_i, a in enumerate(ids):
        for b in ids[a_i + 1:]:
            if not set(secmap[(kind, a)]) & set(secmap[(kind, b)]):
                continue
            if regions[a]["geom"].distance(regions[b]["geom"]) <= touch_um:
                out.setdefault(a, set()).add(b)
                out.setdefault(b, set()).add(a)
    return out


def reference_adjacency(ref, names):
    """{term: set of terms} of the Marker reference's `adjacent` lists, both ways (a lists b: b touches a too)."""
    out = {}
    for t in ref["terms"]:
        for x in t["adjacent"]:
            u = names.get(x.strip().upper())
            if u is None:
                raise GateError(f"Marker reference: {t['term']!r} lists adjacent {x!r}, which is not a term or "
                                "synonym")
            out.setdefault(t["term"], set()).add(u)
            out.setdefault(u, set()).add(t["term"])
    return out


def expected_neighbours(term, sections, anat, ref_adj, parent):
    """Sorted terms expected to touch `term` in its region's sections (module docstring, step 7)."""
    exp = set(ref_adj.get(term, ()))
    for s in sections:
        for a, b in anat["sections"][s]["adjacent"]:
            if term in (a, b):
                exp.add(b if a == term else a)
    exp.discard(term)

    def gone(t, s):
        a = anat["sections"][s]
        return any(x in a["absent"] or x in a["not_in_field"] for x in lineage(t, parent))
    return sorted(t for t in exp if not all(gone(t, s) for s in sections))


# ---------------------------------------------------------------- run

def check(anatomy, ref, store=None, parts=(), sections=None):
    """Validate an Anatomy reference against the Marker reference and, with partitions, their sections (and the
    store's recorded partitions). -> summary dict."""
    ref = M.as_reference(ref)
    anat = as_anatomy(anatomy, ref)
    res = dict(path=anat["path"], sha256=anat["sha256"], sections=len(anat["sections"]),
               absent=sum(len(s["absent"]) for s in anat["sections"].values()),
               not_in_field=sum(len(s["not_in_field"]) for s in anat["sections"].values()),
               adjacency_pairs=sum(len(s["adjacent"]) for s in anat["sections"].values()))
    parts = list(parts)
    if store is not None:
        st = L.load(store)
        M.check_store_partitions(st, parts, str(store))
        res["store"] = str(store)
    if parts:
        secmap, known, mode = assign_sections(parts, anat, sections)
        check_sections(anat, {s for v in secmap.values() for s in v}, known, anat["path"])
        res.update(section_mode=mode, regions=len(secmap))
    return res


def run(store_path, anatomy, ref, pass_no, parts=(), sections=None, out=None, adjacency=False, touch_um=None,
        persist=PERSIST, dry_run=False, by=None):
    """The gate over a Labels store (module docstring). anatomy / ref: paths or loaded dicts; parts: read_partition
    dicts of every layer whose regions the store labels (and of its domains). -> the report (written to `out` when
    given). Nothing is written when anything refuses."""
    if isinstance(pass_no, bool) or not isinstance(pass_no, int) or pass_no < 1:
        raise GateError(f"pass must be an integer >= 1, got {pass_no!r}")
    if isinstance(persist, bool) or not isinstance(persist, int) or persist < 1:
        raise GateError(f"persist must be an integer >= 1, got {persist!r}")
    if adjacency and (touch_um is None or not (isinstance(touch_um, (int, float)) and math.isfinite(touch_um)
                                               and touch_um >= 0)):
        raise GateError(f"--adjacency needs a touch distance >= 0 in µm, got {touch_um!r}")
    ref = M.as_reference(ref)
    anat = as_anatomy(anatomy, ref)
    names, parent = term_index(ref)
    window = {t["term"]: t["stage"] for t in ref["terms"]}
    ref_adj = reference_adjacency(ref, names) if adjacency else {}
    st = L.load(store_path)
    parts = list(parts)
    M.check_store_partitions(st, parts, str(store_path))
    by_layer = {P["layer"]: P for P in parts}
    dom_part = next((P for P in parts if P["domains"]), None)
    items, skipped = [], {"unknown": 0, "not gated": 0}
    # every refusal about the store's kinds before the sections are assigned
    for kind in sorted(st.get("labels") or {}):
        ent = st["labels"][kind]
        if not isinstance(ent, dict):
            continue
        labelled = [i for i, e in ent.items() if isinstance(e, dict) and str(e.get("label") or "").strip()]
        if not labelled:
            continue
        if kind.startswith(L.REGION_PREFIX):
            layer = kind[len(L.REGION_PREFIX):]
            if layer not in by_layer:
                raise GateError(f"{store_path}: {kind} holds labels, but no partition of layer {layer!r} was given "
                                f"(--regions {layer}=PARTITION.geojson)")
            pool = by_layer[layer]["regions"]
        elif kind == "domain":
            if dom_part is None:
                raise GateError(f"{store_path}: domain holds labels, but no partition with domains was given")
            pool = dom_part["domains"]
        else:
            continue
        miss = sorted((i for i in labelled if i not in pool), key=_order)
        if miss:
            raise GateError(f"{store_path}: {kind} ids {miss[:6]} are not in the partition")
    secmap, known, mode = assign_sections(parts, anat, sections) if parts else ({}, set(), None)
    if parts:
        check_sections(anat, {s for v in secmap.values() for s in v}, known, anat["path"])
    for kind in sorted(st.get("labels") or {}):
        ent = st["labels"][kind]
        if not isinstance(ent, dict):
            continue
        layer = kind[len(L.REGION_PREFIX):] if kind.startswith(L.REGION_PREFIX) else None
        if layer is None and kind != "domain":          # factor names are gated through their genes, not here
            skipped["not gated"] += sum(1 for e in ent.values() if isinstance(e, dict) and e.get("label"))
            continue
        for i in sorted(ent, key=_order):
            e = ent[i]
            if not isinstance(e, dict) or not str(e.get("label") or "").strip():
                continue
            lab = e["label"].strip()
            if lab.lower() == UNKNOWN:
                skipped["unknown"] += 1
                continue
            term, how = label_term(e, names)
            secs = list(secmap[(kind, str(i))])
            it = dict(kind=kind, layer=layer, id=str(i), label=lab, term=term, term_from=how, sections=secs)
            if term is None:
                it.update(status="unresolved", warnings=[], reason="names no reference term (whole label or "
                                                                  "declared term)")
            else:
                if "|" in term:
                    raise GateError(f"Marker reference term {term!r} holds '|' (the check evidence splits on it)")
                it.update(judge(term, secs, anat, parent, window.get(term)))
            items.append(it)
    if adjacency:
        post = {(it["layer"], it["id"]): it["term"] for it in items
                if it["status"] == "not_contradicted" and it["layer"] is not None}
        touch = {}
        for it in items:
            if it["status"] != "not_contradicted" or it["layer"] is None:   # between regions of one layer only
                continue
            exp = expected_neighbours(it["term"], it["sections"], anat, ref_adj, parent)
            if not exp:
                continue
            if it["layer"] not in touch:
                touch[it["layer"]] = contacts(by_layer[it["layer"]]["regions"], secmap, it["kind"], touch_um)
            carriers = sorted((r for (ly, r), t in post.items() if ly == it["layer"] and r != it["id"]
                               and any(x in exp for x in lineage(t, parent))), key=_order)
            near = sorted(set(carriers) & touch[it["layer"]].get(it["id"], set()), key=_order)
            v = "untestable" if not carriers else "touches" if near else "no expected neighbour touches"
            it["adjacency"] = dict(expected=exp, carriers=carriers, touching=near, verdict=v)
            if v == "no expected neighbour touches":
                it["warnings"].append(f"adjacency: touches no region carrying {exp} (carriers {carriers})")
    sha = anat["sha256"][:12]
    checks, fails, new = {}, {}, []
    for it in items:
        if it["status"] == "unresolved":
            continue
        ev = f"term={it['term']} | sections={','.join(map(str, it['sections']))} | {it['reason']} | anatomy {sha}"
        checks.setdefault(it["kind"], {})[it["id"]] = dict(label=it["label"], confidence=f"{GATE}:{it['status']}",
                                                           evidence=ev)
        new.append((it["kind"], it["id"], pass_no, it["status"], it["term"]))
        if it["status"] == "contradicted":
            fails.setdefault(it["kind"], {})[it["id"]] = dict(
                label=UNKNOWN, confidence=GATE,
                evidence=f"{GATE} pass {pass_no}: {it['label']!r} ({it['term']}) {it['reason']}; re-propose")
    pers = persistent(gate_checks(st) + new, persist)   # the passes already recorded + this one
    recs = ["RECOMMEND revisit lambda / K: " + (
        f"term {p['term']!r} contradicted by the anatomy gate in {len(p['passes'])} passes {p['passes']} on "
        f"{len(p['items'])} region(s) {p['items'][:6]}" if p["by"] == "term" else
        f"region {p['item']} contradicted by the anatomy gate in {len(p['passes'])} passes {p['passes']} under "
        f"terms {p['terms'][:6]}") + " (a report line only: nothing was changed)" for p in pers]
    n = {s: sum(1 for it in items if it["status"] == s) for s in ("contradicted", "not_contradicted", "unresolved")}
    nwarn = sum(len(it.get("warnings", [])) for it in items)
    rep = dict(name=st.get("name"), build=st.get("build"), store=str(Path(store_path).resolve()), pass_no=pass_no,
               dry_run=bool(dry_run),
               anatomy=dict(path=anat["path"], sha256=anat["sha256"], sections=anat["sections"]),
               marker_reference=dict(path=ref["path"], sha256=ref["sha256"], terms=len(ref["terms"])),
               partitions={P["layer"]: dict(path=P["path"], key=P["key"]) for P in parts},
               section_mode=mode, settings=dict(persist=persist, adjacency=bool(adjacency),
                                                touch_um=touch_um if adjacency else None),
               counts=dict(n, warnings=nwarn, skipped=skipped), items=items, persistent=pers, recommendations=recs)
    L._strict(rep)                                      # a non-finite number refuses before the labels are touched
    if not dry_run and checks:
        last_c, last_p = L.last_pass(st, independent=True), L.last_pass(st)
        if pass_no <= last_c or (fails and pass_no <= last_p):
            need = max(last_c, last_p if fails else 0) + 1
            raise GateError(f"{store_path}: pass {pass_no} does not increase (the store has independent check "
                            f"{last_c} and pass {last_p}): use --pass {need} or higher")
        doc = {"name": st["name"], "build": st["build"]}
        L.merge(store_path, dict(doc, labels=checks), pass_no, independent=True, by=by,
                source="annotate gate run (anatomy gate checks)", build=st["build"])
        if fails:
            L.merge(store_path, dict(doc, labels=fails), pass_no, by=by,
                    source="annotate gate run (contradicted -> unknown)", build=st["build"])
    if out is not None:
        L._dump(out, rep)
    return rep
