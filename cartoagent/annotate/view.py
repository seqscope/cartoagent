"""The local review page of a Layer's labels: one self-contained HTML page, a person's notes, and a loopback server.

`cartoagent annotate view build STORE -o VIEW_DIR` reads the outputs of the annotation loop and writes
VIEW_DIR/annotate.html (every value embedded; no external URL is fetched), VIEW_DIR/view.json (what the server needs:
the Labels store, its name and build) and VIEW_DIR/annotate.provenance.json.

Inputs (all local files):
  STORE        the Labels store, names/<alias>.<model>.labels.json: its name and build, the ids a note may name,
               and each label's history (passes and independent checks)
  --evidence   OUT of `annotate evidence`: OUT.evidence.json (marker genes, the vetting columns: territory,
               cross-model stability, hotspot neighbours, mass ...), the annotator's OUT[.batchNN].annotations.json
               (its label, alias, kind, confidence, key genes, alternatives and rationale) and, by default,
               OUT.verdicts.tsv
  --verdicts   a verdicts table of `annotate verify` (or of `annotate ingest`): verdict, unit, upheld, the
               Verifier's issue and evidence sentence, class disagreement, provenance
  --probes     a folder of local probes: <p>.composition.tsv (`cartoagent composition`) with an optional
               <p>.markers.tsv (`cartoagent markers --roi`; for a table of several ROIs, one <p>.<roi>.markers.tsv
               per ROI or a roi column, so each probe shows its own ROI's genes); probes.tsv (probe K note) says which labels a probe is
               about, else a probe shows on the card of every label in its top PROBE_TOP by fraction
  --maps       a folder of PNG maps (`roi show -k K`, `draw factors --channels K`): maps.tsv (file K caption) says
               which label a map shows, else the file name does (a whole token K<k> or factor<k> naming an exact label
               id; a lower-case k<n> is a Model's K and is not read); a map that
               names no label is an overview map. <item>.caption.md beside a map is its caption. Maps are
               embedded as lossless WebP (cartoagent.images) up to --max-embed-mb in all; the rest are written
               to VIEW_DIR/maps/ and linked
  --cartoscope-url  a CartoScope link (a Bookmark or a dataset link) for every card, or K=URL for one label

The review queue is ordered by doubt (tier_of): 0 verifier-corrected, class disagreement, a name shared with
another label, or an inherited verdict the audit disagreed with; 1 a former Unresolved label (or an inherited one
without a name); 2 low confidence; 3 the rest. Within a tier, heavier labels come first.

Page order (ported from the earlier analysis code): the decision object first (the name and verdict under
review, who last touched it, the Verifier's issue before the annotator's rationale it may undercut, both quoted
verbatim), the discriminating evidence second (company, container, genes with lift-only genes flagged, maps, local
probes), context last and labelled as context. Uncertainty is kept and verdicts are shown as written: a NOISE
verdict reads NOISE.

Notes: the page keeps a person's label and comment per label ({label, comment, t}) in the browser and, when served
by `annotate view serve`, PUTs them to VIEW_DIR/notes.json (labels.merge_notes: the later t wins per entry; same
name and build as the store). A decision is a note: accept (label = the reviewed name, comment "[accept] ..."),
rename (label = the new name, "[rename] ..."), flag (no label, "[flag] ..."). "Download decisions" saves notes.json
and review_state.tsv (K decision name note date). `cartoagent names merge STORE --labels VIEW_DIR/notes.json --pass
N` turns the noted labels into a pass of the Labels store.

Region mode (`--regions [LAYER=]PARTITION.geojson | [LAYER=]TISSUE_RUN`, repeatable) fills the page's region slot
with a map of the regions and the evidence a person needs to name them. Inputs are the outputs of `domains
partition` (PREFIX.geojson with PREFIX.assignments.tsv.gz beside it: the Catalog's hexagons of one Model) and of
`tissue-domains run` (the run's output folder or its config.json; Catalog-derived `fit prep` rows), never raw fits:
  rows      the hexagon rows of the first source are the frame of every array; each later source's rows must land
            on a frame row within pitch / 4 (the same lattice), else the build refuses. Sections come from the
            tissue run (sections/sections.npz) or a partition's `sections` property; in-tissue from the run's
            `intissue` (a partition's hexagons are all tissue)
  layers    one region layer per source: a partition's classes (id = class_token, as `annotate packets` names
            them), a tissue run's stable Tissue regions of the draw of record (or the tree's chosen lambda; id =
            the bed number; RESIDUE and unstable beds are not regions). A digits-only layer name refuses
  evidence  per region: hexagons, Tissue sections, the factor mix (mean posterior of the Model over its hexagons,
            top COMP_TOP), the program mix (share of its hexagons whose top factor it is), its fine domains and its
            specific genes (a tissue run: sqrt share of the region's molecules minus sqrt share of all in-tissue
            molecules, from the run's `fit prep` hex.txt, only genes detected in the region and enriched; a
            partition: its `genes` property when it has one, else the packets' region genes; else none)
  fine      fine domains from the first source that has them: a partition's domains (id = domain_id), or a tissue
            run's small program domains (thin units of programs the home check kept in the fine tier, not
            satellite or background) and rescued large domains of programs kept in the large tier (id = the unit)
  factors   top and specific genes per factor from `--packets` (the evidence the annotator was shown), else the
            marker genes of `--evidence`; lights from the tissue run's home_verdicts.tsv, else the packets' home
            rows; labels, history and independent checks from the Labels store
The build registers each layer's region ids (kind region_<layer>, with its partition key) and the domain ids (the
union over every source with domains) in the Labels store (labels.init; a partition whose labelled ids are gone
refuses before anything is written), so the page's notes and `names merge` accept them. The store is written last,
after the page, regions.npz and view.json. Compare mode, the per-region and whole-map alluvials (weighted crossings
and the best-match colouring after wompwomp, Rich, Oakes & Pachter, arXiv:2509.03761, MIT; `--allu-order` an
ordering precomputed by an alluvial-ordering tool such as wompwomp), peel rounds
(a beds file with a `round` column) and an ROI overlay run in the page. The hand-off button POSTs one region to
`annotate view serve`, which writes VIEW_DIR/handoff/<layer>.<region>.geojson (its hexagon outline in Catalog
coordinates, CartoScope ROI format) and queues it in VIEW_DIR/handoff.json; nothing is uploaded: `cartoagent
cartoscope stage --roi` takes it from there, under the browser consent rules.

Ported from the earlier analysis code (page, notes and serve: _strict JSON, the loopback-only server with its
Host check, the PUT size cap; region mode: layers, region evidence, fine domains, bed rounds, the alluvial ordering
check, the hand-off queue, and the page's map, compare, alluvial and ROI views), the earlier analysis
an earlier review-site script (strict / lenient TSV reader, priority tiers, card order, lift-only flag, neighbours
as links, probe section, CartoScope panel) and the earlier analysis code (tier reasons, one
embedded page, accept / rename / flag decisions); see PROVENANCE.tsv.
"""

import base64
import datetime as _dt
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import urllib.parse
from pathlib import Path

from cartoagent import labels as L, paths
from cartoagent.annotate.schema import SCOPE_TEXT
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PAGE_NAME = "annotate.html"
VIEW_META = "view.json"
NOTES_NAME = "notes.json"
REVIEW_STATE = "review_state.tsv"
TEMPLATE = paths.PACKAGE_DIR / "templates" / "annotate" / "annotate.html"
DATA_TOKEN = "__VIEW_DATA__"
REGION_SLOT = "<!--__REGION_PANELS__-->"
NOTES_MAX_BYTES = 4 << 20        # one PUT body (the earlier annotview NOTES_MAX_BYTES)
MAX_EMBED_MB = 24.0              # CONVENTION: embedded map bytes per page; the rest are linked files
PROBE_TOP = 8                    # CONVENTION: the earlier probe section, a probe without an index shows on the cards
                                 # of the labels in its top 8 by fraction
PROBE_GENES = 15                 # display count: genes of the label listed per probe
DEFAULT_PORT = 8765              # CONVENTION: the earlier annotview serve
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")
IMAGE_EXT = (".png", ".webp", ".jpg", ".jpeg")
_JSON_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", " ": "\\u2028", " ": "\\u2029"}
_TOKEN_SEP = r"(?:^|[._\s-])"     # a label token in a map's file name starts and ends at a separator
_TOKEN_END = r"(?=$|[._\s-])"
DECISIONS = ("accept", "rename", "flag")
REGION_DATA_ID = "region-data"
REGIONS_NPZ = "regions.npz"      # the frame arrays the hand-off outlines regions from
HANDOFF_NAME = "handoff.json"    # the hand-off queue
HANDOFF_DIR = "handoff"
HANDOFF_POST_MAX = 4096          # one POST body (the earlier annotview)
HANDOFF_MAX_BYTES = 400_000      # CONVENTION: one CartoScope Bookmark item (`cartoscope stage` flags larger files)
HANDOFF_TOL_PITCH = 1.0          # CONVENTION: the earlier annotview handoff: outlines simplified at one pitch
REGION_GENES = 25                # display count: region-specific genes kept per region (the earlier annotview)
COMP_TOP = 5                     # display count: top factors / programs listed per region (the earlier annotview)
SKIP_UNIT_KINDS = ("satellite", "background")   # thin-unit kinds the home check leaves out (its own vocabulary)
LAYER_RE = re.compile(r"^[A-Za-z0-9_-]+$")
#: A CartoScope Bookmark link: https on a CartoScope host (cartoscope.app or carto-scope.org, or a subdomain such as
#: main.cartoscope.app / test.cartoscope.app; dataset.CARTOSCOPE_HOST_RE), then a path. Matched whole (fullmatch).
BOOKMARK_RE = re.compile(r"https://(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)*carto-?scope\.(?:app|org)"
                         r"/\S+", re.I)

TIER_LABEL = {
    0: "verifier-corrected, annotator and verifier disagree on the class, the name is shared with another label, "
       "or the audit disagreed with an inherited verdict",
    1: "the annotator left it Unresolved, or an inherited verdict came without a name",
    2: "low confidence",
    3: "everything else: the annotator and the verifier were sure",
}
# One line of plain meaning per verdict (the rubric of cartoagent/annotate/prompts/rubric.md).
VERDICT_TEXT = {
    "RELIABLE-PROGRAM": "a real, stable expression program: stable across models, a coherent gene territory and "
                        "coherent neighbours",
    "REAL-BUT-UNSTABLE": "real biology (coherent territory and neighbours) whose factor is unstable across models",
    "UNCERTAIN": "not shown to be noise, but the evidence cannot settle what it is",
    "NOISE": "an unstable factor with incoherent neighbours: no coherent biology",
}
UNIT_TEXT = {
    "CELL-IDENTITY": "a cell type", "CELL-STATE-PROGRAM": "a state or program within cells",
    "TISSUE-NICHE": "a mix of cell types that share a place", "TECHNICAL": "a technical signal",
}


# ---------------------------------------------------------------- TSV reader (the earlier review-site TSV)

def tsv(path, strict=True):
    """Rows of a TSV as dicts. strict=True (machine-written tables): a short or long row refuses (exit 4) naming
    path:line, because dict(zip(...)) would silently shift a card. strict=False (hand-edited overlays: probes.tsv,
    maps.tsv): pad or trim to the header with one counted warning. Blank lines are skipped."""
    try:
        fh = open(path, encoding="utf-8")
    except OSError as e:
        raise UserFixableError(f"cannot read {path}: {e}") from e
    with fh:
        hdr = fh.readline().rstrip("\r\n").split("\t")
        rows, fixed = [], 0
        for ln, line in enumerate(fh, 2):
            if not line.strip():
                continue
            p = line.rstrip("\r\n").split("\t")
            if len(p) != len(hdr):
                if strict:
                    raise UserFixableError(f"{path}:{ln}: {len(p)} fields, header has {len(hdr)}")
                fixed += 1
                p = (p + [""] * len(hdr))[:len(hdr)]
            rows.append(dict(zip(hdr, p)))
    if fixed:
        log.warning("%s: %d row(s) padded or trimmed to the %d-column header", path, fixed, len(hdr))
    return rows


# ---------------------------------------------------------------- priority tiers

def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().casefold()


def collisions(factors):
    """{K: [other K with the same final name]} (alias, else label; case and spacing ignored; empty and Unresolved
    names never collide)."""
    by = {}
    for f in factors:
        n = _norm(f.get("alias") or f.get("label"))
        if n and not n.startswith("unresolved"):
            by.setdefault(n, []).append(f["K"])
    return {k: [o for o in ks if o != k] for ks in by.values() if len(ks) > 1 for k in ks}


def tier_of(f, shared=()):
    """(tier, reasons) of one label record (module docstring). f: K, upheld ('0' / '1' / ''), class_disagreement,
    provenance, confidence, label, alias, proposed_label, annotator_class. shared: the other labels with its name."""
    prov = str(f.get("provenance") or "")
    why = []
    if str(f.get("upheld")) == "0":
        why.append("the verifier corrected the annotator")
    if str(f.get("class_disagreement")) == "1":
        why.append(f"annotator class {f.get('annotator_class') or '?'} against verifier class "
                   f"{f.get('verifier_class') or '?'}")
    if shared:
        why.append("name shared with " + ", ".join(f"K{k}" for k in shared))
    if prov.endswith("audit-disagree"):
        why.append("the audit disagreed with the inherited verdict")
    if why:
        return 0, why
    if (str(f.get("annotator_class")) == "unresolved"
            or _norm(f.get("proposed_label")).startswith("unresolved")):
        return 1, ["the annotator left it Unresolved"]
    if prov.startswith("inherited") and not (f.get("alias") or f.get("label")):
        return 1, ["inherited without a name"]
    if str(f.get("confidence")) == "low":
        return 2, ["low confidence"]
    return 3, []


# ---------------------------------------------------------------- evidence text parsers

def split_items(text):
    """Comma-separated items, commas inside parentheses kept ('1 (x2.1, cited by 3), 4 x1.5')."""
    return [s.strip() for s in re.split(r",\s*(?![^()]*\))", str(text or "")) if s.strip()]


def parse_genes(text):
    """[(gene, value)] of 'G1:12,G2:9' or 'G1 12, G2 9'; [] for 'not measured', 'no mass' and other prose."""
    out = []
    for it in split_items(text):
        m = re.fullmatch(r"([A-Za-z0-9][\w.\-/]*)\s*[: ]\s*(-?\d+(?:\.\d+)?(?:e-?\d+)?)x?", it)
        if not m:
            return []
        out.append((m.group(1), m.group(2)))
    return out


def parse_neighbours(text):
    """[{k, fold, cited, text}] of hotspot neighbours ('3 x2.1 (cited by 4), ...'); [] when none parse."""
    out = []
    for it in split_items(text):
        m = re.match(r"^(\S+?)\s*\(?\s*x(\d+(?:\.\d+)?)", it)
        if not m:
            continue
        c = re.search(r"cited by (\d+)", it)
        out.append({"k": m.group(1), "fold": m.group(2), "cited": c.group(1) if c else "", "text": it})
    return out


# ---------------------------------------------------------------- inputs

def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_verdicts(path):
    """{K: row} of a verdicts table, checked as a strict TSV first (a shifted row refuses) and then read by
    annotate.verify.read_verdicts (this package's OUT.verdicts.tsv, the earlier analysis's verdicts_<arm>.tsv)."""
    from cartoagent.annotate import verify as V
    tsv(path, strict=True)
    return {r["K"]: {k: unquote(v) for k, v in r.items()} for r in V.read_verdicts(path)}


_QUOTED = re.compile(r'"(?:[^"]|"")*"')


def unquote(v):
    """A field as written: pandas' to_csv (QUOTE_MINIMAL, as annotate verify writes OUT.verdicts.tsv) wraps a field
    holding a double quote in quotes and doubles the inner ones; verify.read_verdicts reads with QUOTE_NONE, so the
    wrapping survives. A field that is exactly such a wrapping is unwrapped, so a quoted sentence shows verbatim."""
    if isinstance(v, str) and len(v) >= 2 and _QUOTED.fullmatch(v):
        return v[1:-1].replace('""', '"')
    return v


def read_evidence(out):
    """(evidence dict, {K: annotator proposal}, annotations files) of OUT; the proposals are {} when the annotator
    has not answered yet. An annotations file that fails `annotate apply`'s checks refuses (exit 4)."""
    from cartoagent.annotate import verify as V
    evi = V.load_evidence(out)
    files = V.annotation_files(out, evi)
    if not all(Path(f).is_file() for f in files):
        log.warning("%s: no annotations JSON beside the evidence; the cards show the evidence without a proposal", out)
        return evi, {}, []
    _, raw, files = V.load_inputs(out)
    return evi, raw, [str(f) for f in files]


def _proposal(a):
    if not a:
        return None
    alts = [{"label": str(x.get("label", "")), "kind": str(x.get("kind", "")),
             "confidence": str(x.get("confidence", "")), "genes": [str(g) for g in x.get("genes") or []]}
            for x in a.get("alternatives") or [] if isinstance(x, dict)]
    return {"label": str(a.get("label", "")), "alias": str(a.get("alias", "")), "kind": str(a.get("kind", "")),
            "compartment": str(a.get("compartment", "")), "confidence": str(a.get("confidence", "")),
            "key_genes": [str(g) for g in a.get("key_genes") or []], "alternatives": alts,
            "rationale": str(a.get("rationale", ""))}


VETTING_SHOWN = ("mass", "eff_genes", "territory", "xk", "xk_min", "neighbours", "cited_by", "conc_top1",
                 "focus", "focus_neighbours", "focus_cited_by", "class_shares", "hexagons")


def _evidence_block(evi, k):
    """The evidence of label K for its card: cartloader's evidence, the vetting columns, the other additions."""
    prof = next((p for p in evi.get("profiles") or [] if str(p.get("factor")) == k), None)
    ext = (evi.get("ext") or {}).get(k) or {}
    vet = ext.get("vetting") if isinstance(ext.get("vetting"), dict) else {}
    ev = (prof or {}).get("evidence") or {}
    terr_text = str(vet.get("territory", "")) if vet else ""
    terr = parse_genes(terr_text)
    tset = {g for g, _ in terr}
    spec = ev.get("marker_specificity") or {}
    markers = [{"gene": g, "specificity": str(spec.get(g, "")), "lift_only": bool(terr) and g not in tset}
               for g in (prof or {}).get("marker_genes") or []]
    nb_text = str(vet.get("neighbours", "")) if vet else ""
    if not nb_text and isinstance(ext.get("neighbours"), dict):
        nb_text = str(ext["neighbours"].get("hotspots", ""))
    other = {key: v for key, v in ext.items() if key not in ("vetting", "samples")}
    return {
        "samples": _samples_block(evi, ev, ext),
        "usable": k in set(map(str, evi.get("usable") or [])),
        "share": ev.get("share"), "abundance": ev.get("abundance", ""), "de_support": ev.get("de_support", ""),
        "n_de": ev.get("n_de", ""), "distribution": ev.get("distribution", ""),
        "found_in": list(ev.get("found_in_samples") or []), "markers_by_sample": ev.get("markers_by_sample") or {},
        "markers": markers, "territory": [[g, v] for g, v in terr], "territory_text": terr_text,
        "neighbours": parse_neighbours(nb_text), "neighbours_text": nb_text,
        "vetting": {key: vet[key] for key in VETTING_SHOWN if key in vet},
        "vetting_other": {key: v for key, v in vet.items() if key not in VETTING_SHOWN},
        "other": other,
    }


def _samples_block(evi, ev, ext):
    """Presence of one label in each Sample of a Multi-sample dataset (the earlier multi-sample review site's 'Presence
    by sample' and hosts table, from what `annotate evidence` records): the within-Sample share (the "samples"
    addition), whether cartloader's found_in lists the Sample, and the label's top genes within that Sample
    (markers_by_sample). None for a single Sample."""
    tissue = {str(s.get("name")): str(s.get("tissue") or "") for s in evi.get("samples") or [] if isinstance(s, dict)}
    sx = ext.get("samples") if isinstance(ext.get("samples"), dict) else {}
    found = [str(s) for s in ev.get("found_in_samples") or []]
    mbs = ev.get("markers_by_sample") or {}
    names = list(tissue) or list(dict.fromkeys(found + [str(s) for s in mbs]
                                               + [k[len("share_"):] for k in sx if k.startswith("share_")]))
    if not names:
        return None
    rows = []
    for s in names:
        v = sx.get(f"share_{s}")
        try:
            share = None if v is None or v == "" else float(v)
        except (TypeError, ValueError):
            share = None
        rows.append({"sample": s, "tissue": tissue.get(s, ""), "share": share, "found_in": s in found,
                     "markers": [str(g) for g in mbs.get(s) or []]})
    return {"scope": str(sx.get("scope") or ""), "scope_units": [str(u) for u in sx.get("scope_units") or []],
            "distribution": str(ev.get("distribution") or ""), "rows": rows}


def _mass(f):
    e = f.get("evidence") or {}
    v = (e.get("vetting") or {}).get("mass")
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%", str(v or ""))
    if m:
        return float(m.group(1)) / 100
    try:
        return float(e.get("share"))
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- maps

def _caption(img):
    """The first paragraph of <item>.caption.md beside an image, '' when there is none."""
    stem = img.name
    for ext in IMAGE_EXT:
        if stem.lower().endswith(ext):
            stem = stem[:-len(ext)]
            break
    p = img.with_name(stem + ".caption.md")
    if not p.is_file():
        return ""
    text = p.read_text(encoding="utf-8").strip()
    return re.split(r"\n\s*\n", text)[0].replace("\n", " ").strip()


def map_labels(filename, ids):
    """The labels a map's file name names: a whole token K<id> or factor<id> (factor-<id>, factor_<id>), matched
    against the store's exact ids. A lower-case k<n> is not read: it is how model ids and file names give a
    Model's K (k24), which must not attach a map to label 24. Ids in the order they appear in the name."""
    stem = Path(filename).stem
    hits = []
    for k in ids:
        m = re.search(_TOKEN_SEP + r"(?:K|[Ff]actor[-_]?)" + re.escape(str(k)) + _TOKEN_END, stem)
        if m:
            hits.append((m.start(), str(k)))
    return [k for _, k in sorted(hits)]


def find_maps(maps_dir, ids):
    """({K: [(path, caption)]}, [(path, caption)] overview maps) of a maps folder (module docstring)."""
    d = Path(maps_dir)
    if not d.is_dir():
        raise UserFixableError(f"--maps {maps_dir}: not a folder")
    ids = set(ids)
    per, overview = {}, []
    idx = d / "maps.tsv"
    listed = set()
    if idx.is_file():
        for r in tsv(idx, strict=False):
            fn, k = (r.get("file") or "").strip(), (r.get("K") or "").strip()
            p = d / fn
            if not fn or not p.is_file():
                log.warning("%s: map %r not found; skipped", idx, fn)
                continue
            cap = (r.get("caption") or "").strip() or _caption(p)
            listed.add(p.name)
            if k in ids:
                per.setdefault(k, []).append((p, cap))
            elif k:
                log.warning("%s: K %r is not a label of the store; map %s skipped", idx, k, fn)
            else:
                overview.append((p, cap))
    for p in sorted(d.iterdir()):
        if p.name in listed or not p.is_file() or p.suffix.lower() not in IMAGE_EXT:
            continue
        ks = map_labels(p.name, ids)
        if ks:
            for k in ks:
                per.setdefault(k, []).append((p, _caption(p)))
        else:
            overview.append((p, _caption(p)))
    return per, overview


def _safe(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "map"


def encode_maps(order, out_dir, cap_bytes):
    """Embed maps as lossless WebP, in queue order, until cap_bytes are used; the rest go to out_dir/maps/ and are
    linked. order: [(key, path, caption)]. Returns ([image dicts], {key: [index]}, info)."""
    from cartoagent import images as IM
    imgs, refs, seen, names = [], {}, {}, set()
    used, linked = 0, 0
    for key, p, cap in order:
        rp = Path(p).resolve()
        if rp in seen:
            refs.setdefault(key, []).append(seen[rp])
            continue
        data, mime, info = IM.compact(rp, fmt="webp")
        if used + len(data) <= cap_bytes:
            src = f"data:{mime};base64," + base64.b64encode(data).decode()
            used += len(data)
            how = "embedded"
        else:
            ext = ".webp" if mime == "image/webp" else Path(p).suffix.lower()
            stem, n = _safe(Path(p).stem), 1
            dest = Path(out_dir) / "maps" / (stem + ext)
            while dest.name in names:
                n += 1
                dest = dest.with_name(f"{stem}-{n}{ext}")
            names.add(dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            src = f"maps/{dest.name}"
            linked += 1
            how = "linked"
        seen[rp] = len(imgs)
        refs.setdefault(key, []).append(len(imgs))
        imgs.append({"src": src, "name": Path(p).name, "caption": cap, "size": info["size"], "bytes": len(data),
                     "how": how, "file": str(rp)})
    if linked:
        log.warning("maps: %d embedded (%.1f MB), %d over the %.1f MB cap written to %s/maps/ and linked", len(imgs)
                    - linked, used / 1e6, linked, cap_bytes / 1e6, out_dir)
    return imgs, refs, {"embedded_bytes": used, "embedded": len(imgs) - linked, "linked": linked}


# ---------------------------------------------------------------- probes

def _probe_files(probes_dir):
    d = Path(probes_dir)
    if not d.is_dir():
        raise UserFixableError(f"--probes {probes_dir}: not a folder")
    return d, sorted(d.glob("*.composition.tsv"))


def _read_markers(mp, layer, roi=None):
    """{K: [gene, ...]} of a markers table (`cartoagent markers --roi`), best rank first; rows of `roi` only when
    the table has a roi column."""
    mrows = tsv(mp, strict=True)
    genes = {}
    for r in mrows:
        if layer and r.get("layer") not in (None, "", layer) and len({x.get("layer") for x in mrows}) > 1:
            continue
        if roi is not None and r.get("roi") not in (None, "") and r.get("roi") != roi:
            continue
        genes.setdefault(str(r.get("K", "")), []).append((float(r.get("rank") or 0), r.get("gene", "")))
    return {k: [g for _, g in sorted(v)][:PROBE_GENES] for k, v in genes.items()}


def _probe_markers(d, prefix, roi, roi_names, layer):
    """The markers of one probe ROI: <p>.<roi>.markers.tsv, else <p>.markers.tsv when it can only be this ROI's
    (a roi column, or a composition table with one ROI). `markers --roi` tests one ROI, so a shared file for a
    table of several ROIs would put one ROI's genes on every probe: it is skipped with a warning."""
    own = d / f"{prefix}.{_safe(roi)}.markers.tsv"
    if own.is_file():
        return _read_markers(own, layer)
    mp = d / f"{prefix}.markers.tsv"
    if not mp.is_file():
        return {}
    with open(mp) as fh:
        has_roi = "roi" in fh.readline().rstrip("\n").split("\t")
    if has_roi or len(roi_names) == 1:
        return _read_markers(mp, layer, roi if has_roi else None)
    log.warning("%s: %d ROIs in %s.composition.tsv but the markers table has no roi column; its genes are not "
                "shown (write one %s.<roi>.markers.tsv per ROI)", mp, len(roi_names), prefix, prefix)
    return {}


def read_probes(probes_dir, ids, layer=None, names=None):
    """{K: [probe dicts]} of a probes folder (module docstring). A probe is one ROI of a <p>.composition.tsv:
    its composition on the view's layer (top PROBE_TOP by fraction, with names), the rank of K there, and K's
    genes from <p>.markers.tsv. Probes inform a review; they never change a verdict."""
    d, comps = _probe_files(probes_dir)
    ids = set(ids)
    index = {}
    if (d / "probes.tsv").is_file():
        for r in tsv(d / "probes.tsv", strict=False):
            name, k = (r.get("probe") or "").strip(), (r.get("K") or "").strip()
            if name and k:
                index.setdefault(name, []).append((k, (r.get("note") or "").strip()))
    out = {}
    for cp in comps:
        prefix = cp.name[:-len(".composition.tsv")]
        rows = tsv(cp, strict=True)
        if rows and not {"roi", "layer", "K", "fraction"} <= set(rows[0]):
            raise UserFixableError(f"{cp}: not a composition table of `cartoagent composition` (roi layer K "
                                   "fraction ...)")
        lays = sorted({r["layer"] for r in rows})
        if layer and layer in lays:
            rows = [r for r in rows if r["layer"] == layer]
        elif len(lays) > 1:
            log.warning("%s: layers %s, none is %s; probe skipped", cp, lays, layer)
            continue
        roi_names = list(dict.fromkeys(r["roi"] for r in rows))
        for roi in roi_names:
            rr = [r for r in rows if r["roi"] == roi]
            genes = _probe_markers(d, prefix, roi, roi_names, layer)

            def frac(r):
                try:
                    return float(r["fraction"])
                except ValueError:
                    return 0.0
            ranked = sorted(rr, key=lambda r: -frac(r))
            rank = {r["K"]: i + 1 for i, r in enumerate(ranked) if frac(r) > 0}
            top = [[r["K"], (names or {}).get(r["K"]) or r.get("name", ""), round(frac(r), 4)]
                   for r in ranked[:PROBE_TOP] if frac(r) > 0]
            name = prefix if len(set(r["roi"] for r in rows)) == 1 else f"{prefix}:{roi}"
            targets = index.get(name) or index.get(prefix)
            if targets is None:
                targets = [(k, "") for k, _, _ in top]
            cov = rr[0].get("coverage", "") if rr else ""
            for k, note in targets:
                if k not in ids:
                    log.warning("%s: probe %s names K %s, not a label of the store; skipped", d, name, k)
                    continue
                out.setdefault(k, []).append({
                    "probe": name, "roi": roi, "note": note, "file": cp.name, "coverage": cov,
                    "rank": rank.get(k, 0), "n_labels": len(rank), "top": top, "genes": genes.get(k, []),
                    "listed": index.get(name) is not None or index.get(prefix) is not None})
    return out


# ---------------------------------------------------------------- CartoScope links

def parse_cartoscope(specs, ids):
    """(base URL or None, {K: URL}) of --cartoscope-url values (URL, or K=URL). Only http(s) links pass."""
    base, per = None, {}
    for s in specs or []:
        s = s.strip()
        k, url = (s.split("=", 1) if re.match(r"^[A-Za-z0-9_-]+=", s) and not re.match(r"^https?://", s, re.I)
                  else (None, s))
        u = urllib.parse.urlparse(url)
        if u.scheme.lower() not in ("http", "https") or not u.netloc:
            raise UserFixableError(f"--cartoscope-url {s!r}: an http(s) link (a Bookmark or dataset link)")
        if k is None:
            base = url
        elif k not in ids:
            raise UserFixableError(f"--cartoscope-url {s!r}: K {k} is not a label of the store")
        else:
            per[k] = url
    return base, per


# ---------------------------------------------------------------- notes

def read_notes(path, store):
    """The notes document at `path` when it is of the store's name and build, else None (logged)."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("%s: not read (%s); the page starts without it", p, e)
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("notes"), dict):
        log.warning("%s: not a notes document; the page starts without it", p)
        return None
    if doc.get("build") != store.get("build") or doc.get("name") != store.get("name"):
        log.warning("%s: notes of %s build %s, not this store (%s build %s); not loaded: move it away", p,
                    doc.get("name"), doc.get("build"), store.get("name"), store.get("build"))
        return None
    return doc


def decision_of(note):
    """(decision, text) of a note: '[accept] text' -> ('accept', 'text'); a plain labelled note -> ('note', ...)."""
    c = str((note or {}).get("comment") or "")
    m = re.match(r"^\[(accept|rename|flag)\]\s?", c)
    if m:
        return m.group(1), c[m.end():]
    return ("note", c) if str((note or {}).get("label") or "").strip() or c.strip() else (None, "")


def review_state_rows(notes):
    """review_state.tsv rows (K decision name note date) of a notes document (what the page's download writes)."""
    from cartoagent.annotate.scheme import factor_sort_key
    rows = []
    ent = (notes or {}).get("notes", {}).get("factor", {})
    for k in sorted(ent, key=factor_sort_key):
        dec, text = decision_of(ent[k])
        if dec is None:
            continue
        rows.append({"K": k, "decision": dec, "name": str(ent[k].get("label") or ""), "note": text,
                     "date": str(ent[k].get("t") or "")[:10]})
    return rows


# ---------------------------------------------------------------- region mode: sources

def _np():
    import numpy as np
    return np


def _ord(s):
    s = str(s)
    return (0, int(s), "") if re.fullmatch(r"-?\d+", s) else (1, 0, s)


def _sig(v, digits=4):
    """v to `digits` significant digits (a small positive score stays positive)."""
    return float(f"{float(v):.{digits}g}")


def parse_region_spec(spec):
    """'LAYER=PATH' or 'PATH' -> (layer or None, path)."""
    s = str(spec).strip()
    if "=" in s and not os.path.exists(s):
        layer, _, path = s.partition("=")
        return layer.strip(), path.strip()
    return None, s


def check_layer_name(layer, seen=()):
    if not isinstance(layer, str) or not LAYER_RE.match(layer) or layer.isdigit():
        raise UserFixableError(f"region layer {layer!r}: letters, digits, '_' and '-', and not digits only (the page "
                               "would list a digits-only layer first)")
    if layer in seen:
        raise UserFixableError(f"region layer {layer!r} given twice: name each source LAYER=PATH")
    return layer


def _read_tsv(path, what):
    import pandas as pd
    try:
        return pd.read_csv(path, sep="\t")
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {path} ({what}): {e}") from e


def _need_cols(df, cols, path):
    miss = [c for c in cols if c not in df.columns]
    if miss:
        raise UserFixableError(f"{path}: no {', '.join(repr(c) for c in miss)} column")


def partition_source(path, layer=None):
    """A `domains partition` output as a region source: PARTITION.geojson (classes and domains, read as `annotate
    packets` reads them) with PREFIX.assignments.tsv.gz beside it (one row per Catalog hexagon: x y topK domain class
    p<K>...)."""
    np = _np()
    from cartoagent import domains as DM
    from cartoagent.annotate import markerref as MR
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"--regions {path}: not found")
    layer = check_layer_name(layer or MR.default_layer(p))
    part = MR.read_partition(p, layer)
    name = p.name
    if not name.endswith(".geojson"):
        raise UserFixableError(f"--regions {path}: a partition is PREFIX.geojson (`domains partition`), with "
                               "PREFIX.assignments.tsv.gz beside it")
    asg = DM.paths(str(p)[:-len(".geojson")])["assignments"]
    if not asg.is_file():
        raise UserFixableError(f"--regions {path}: no {asg.name} beside it (the hexagon rows `domains partition` "
                               "writes with the GeoJSON)")
    df, P, fids = DM.read_assignments(asg)
    ids = sorted(part["regions"], key=_ord)
    rix = {r: i for i, r in enumerate(ids)}
    dom = df["domain"].to_numpy(np.int64)
    lab = np.full(len(df), -1, np.int64)
    doms, fd = [], np.full(len(df), -1, np.int64)
    sec, sec_names = None, []
    if part["domains"]:
        tok = {int(d): e["class_token"] for d, e in part["domains"].items()}
        miss = sorted(set(np.unique(dom[dom > 0]).tolist()) - set(tok))
        if miss:
            raise UserFixableError(f"{asg}: domains {miss[:6]} have no domain feature in {p.name}: the GeoJSON and the "
                                   "assignments are not one partition")
        lut = np.full(int(max(tok) if tok else 0) + 1, -1, np.int64)
        fdl = np.full(len(lut), -1, np.int64)
        sec_names = sorted({e["sections"][0] for e in part["domains"].values() if e["sections"]}, key=_ord)
        sec_ix = {s: i for i, s in enumerate(sec_names)}
        seclut = np.zeros(len(lut), np.int64)
        for j, d in enumerate(sorted(tok)):
            e = part["domains"][str(d)]
            if tok[d] is not None and tok[d] in rix:
                lut[d] = rix[tok[d]]
            fdl[d] = j
            if e["sections"]:                    # a domain lies in one Tissue section (its first listed)
                seclut[d] = sec_ix[e["sections"][0]]
            doms.append({"id": str(d), "kind": "domain", "unit": e["name"] or f"D{d:03d}", "program": e["factor"],
                         "shape": None, "extent_um": None, "width": None})
        ok = dom > 0
        lab[ok] = lut[np.minimum(dom[ok], len(lut) - 1)]
        fd[ok] = fdl[np.minimum(dom[ok], len(fdl) - 1)]
        if sec_names:
            sec = np.where(ok, seclut[np.minimum(dom, len(lut) - 1)], 0)
    else:                                        # a partition of classes only: the assignments' class column
        cls = df["class"].astype(str).to_numpy()
        for r, i in rix.items():
            lab[cls == r] = i
    if not (lab >= 0).any():
        raise UserFixableError(f"{p}: no hexagon of {asg.name} falls in a region of the GeoJSON")
    x, y = df["x"].to_numpy(np.float64), df["y"].to_numpy(np.float64)
    from cartoagent import hexgrid
    genes = {rix[r]: [[g, None] for g in part["regions"][r]["genes"]] for r in ids if part["regions"][r]["genes"]}
    return dict(kind="partition", layer=layer, path=str(p.resolve()), key=part["key"], ids=ids, x=x, y=y,
                pitch=hexgrid.sample_pitch(np.column_stack([x, y])), sec=sec, inn=np.ones(len(df), bool), lab=lab,
                P=P, fids=[int(f) for f in fids], top=df["topK"].to_numpy(np.int64), fd=fd if doms else None,
                doms=doms, genes=genes, genes_source="the partition's genes property" if genes else None,
                home=None, rounds=None, calibration=None, hexfile=None, section_names=sec_names or None,
                files={"geojson": str(p.resolve()), "assignments": str(asg.resolve())},
                region_names={rix[r]: part["regions"][r]["name"] for r in ids})


def _marker_info(d):
    p = Path(d) / "STAGE.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("info") or {}
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {p}: {e}") from e


def tissue_run_files(path):
    """{run, rows, beds, name, prep, config} of a tissue-domains run (its output folder or its config.json): the
    Tissue regions of the draw of record (peel) or of the chosen lambda (tree). The home stage must have run."""
    p = Path(path)
    cfg = None
    if p.is_file() and p.suffix == ".json":
        from cartoagent.tissue import pipeline as TD
        cfg = TD.load_config(str(p))
        TD._require(cfg, "home")
        rows, beds = TD._record_draw(cfg)
        return dict(run=Path(cfg["out"]), rows=Path(rows), beds=Path(beds), name=cfg["name"], prep=Path(cfg["prep"]),
                    config=str(p.resolve()))
    if not p.is_dir():
        raise UserFixableError(f"--regions {path}: not a partition GeoJSON, a tissue-domains output folder or its "
                               "config.json")
    if _marker_info(p / "home") is None:
        raise UserFixableError(f"--regions {path}: the home stage has not run (no home/STAGE.json): run "
                               "`cartoagent tissue-domains run` through home first")
    peel, tree = _marker_info(p / "peel"), _marker_info(p / "tree")
    if peel is not None and peel.get("record_draw"):
        d = p / "peel" / str(peel["record_draw"])
        cand = sorted(d.glob("peel_*_rows.npz"))
        if len(cand) != 1:
            raise UserFixableError(f"{d}: {len(cand)} peel_<name>_rows.npz files; expected one")
        rows = cand[0]
        name = rows.name[len("peel_"):-len("_rows.npz")]
        beds = rows.with_name(f"peel_{name}_beds.tsv")
    elif tree is not None:
        if tree.get("outcome") != "chosen" or not tree.get("rows"):
            raise UserFixableError(f"{p}/tree: {tree.get('outcome')}: no Tissue regions to show")
        rows, beds, name = p / "tree" / tree["rows"], p / "tree" / tree["beds"], "tree"
        ts = p / "thin" / "summary.json"         # the run's name (thin records it), as the config.json route gives
        if ts.is_file():
            try:
                name = str(json.loads(ts.read_text(encoding="utf-8")).get("dataset") or name)
            except (OSError, ValueError):
                pass
    else:
        raise UserFixableError(f"--regions {path}: no peel or tree stage (peel/STAGE.json, tree/STAGE.json)")
    prep = None
    co = p / "coarse" / "coarse_inputs.npz"
    if co.is_file():                             # prep_dir is stored relative to the config's folder
        z = _np().load(co)
        rel = str(z["prep_dir"].item()) if "prep_dir" in z.files else None
        for base in (p.parent, p):
            if rel and (base / rel / "hex.txt").is_file():
                prep = (base / rel).resolve()
                break
    return dict(run=p, rows=rows, beds=beds, name=name, prep=prep, config=None)


def stable_beds(beds_tsv):
    """Bed ids that are regions: stable 1, n_hex > 0, bed >= 0, not the peel's RESIDUE bed."""
    b = _read_tsv(beds_tsv, "beds")
    _need_cols(b, ("bed", "stable", "n_hex"), beds_tsv)
    keep = (b.stable.astype(int) == 1) & (b.n_hex.astype(int) > 0) & (b.bed.astype(int) >= 0)
    if "top_genes" in b.columns:
        keep &= b.top_genes.astype(str) != "RESIDUE"
    return set(b.bed[keep].astype(int))


def bed_rounds(beds_tsv, hex_of_bed, index_of_bed):
    """{rounds, beds} of a beds file with a `round` column (None without one): per bed its round, its hexagons on
    this layer's map (0 for a bed that is not a region), stable, residue, merged_into, its first 3 top genes, and r /
    merged_r, the layer indices the page selects (-1 none). A round that is not an integer refuses."""
    b = _read_tsv(beds_tsv, "beds")
    if "round" not in b.columns:
        return None
    _need_cols(b, ("bed", "stable"), beds_tsv)
    beds = []
    for r in b.itertuples():
        try:
            rd = int(str(r.round))
        except ValueError:
            raise UserFixableError(f"{beds_tsv}: bed {r.bed}: round {r.round!r} is not an integer") from None
        bed = int(r.bed)
        tg = str(getattr(r, "top_genes", "") if str(getattr(r, "top_genes", "")) != "nan" else "")
        mi = str(getattr(r, "merged_into", "") if str(getattr(r, "merged_into", "")) != "nan" else "")
        try:                                     # a sparse column reads as float: 3.0 -> "3"
            mi = str(int(float(mi))) if mi else ""
        except ValueError:
            pass
        beds.append(dict(bed=bed, round=rd, hex=int(hex_of_bed.get(bed, 0)),
                         stable=str(r.stable).strip() in ("1", "1.0", "True", "true"), residue=tg == "RESIDUE",
                         merged_into=mi or None, r=index_of_bed.get(bed, -1),
                         merged_r=index_of_bed.get(int(mi), -1) if mi.lstrip("-").isdigit() else -1,
                         genes=[] if tg == "RESIDUE" else [g.split(":")[0] for g in tg.split(";") if g][:3]))
    return dict(rounds=sorted({d["round"] for d in beds}), beds=beds)


def home_verdicts(path):
    """{program: {tier: {verdict, kept, hex[, presence]}}} of a home check's home_verdicts.tsv."""
    v = _read_tsv(path, "home verdicts")
    _need_cols(v, ("factor", "tier", "verdict", "kept", "hex"), path)
    out = {}
    v1 = "presence" in v.columns
    for r in v.itertuples():
        e = out.setdefault(int(r.factor), {})[str(r.tier)] = dict(
            verdict=str(r.verdict), kept=str(r.kept).strip().lower() == "true",
            hex=int(float(r.hex)) if str(r.hex) not in ("", "nan") else 0)
        if v1 and isinstance(r.presence, str) and r.presence.strip():
            e["presence"] = r.presence
    return out


def _join(fx, fy, px, py, tol, what):
    """Frame row of every row (px, py), all within tol (the same lattice), else exit 4."""
    np = _np()
    from cartoagent import hexgrid
    if not len(px):
        return np.zeros(0, np.int64)
    try:
        ii, ok, _ = hexgrid.kdtree_join(np.asarray(fx, float), np.asarray(fy, float), np.asarray(px, float),
                                        np.asarray(py, float), tol)
    except hexgrid.HexgridError as e:
        raise UserFixableError(f"{what}: {e}") from e
    if not ok.all():
        raise UserFixableError(f"{what}: {int((~ok).sum()):,} of {len(ok):,} rows have no hexagon within {tol:g} "
                               "coordinate units: another hexagon lattice")
    return ii.astype(np.int64)


def tissue_fine_domains(run, home, fx, fy, tol):
    """(fine-domain index per frame row (-1 none), [domain dicts]) of a tissue run: small = thin units of programs
    the home check kept in the fine tier (not satellite / background); rescued = rescued large domains of programs
    kept in the large tier (hexagons already in a small domain stay with it). Non-rescued large domains are pieces
    of a region and never become a fine domain."""
    np = _np()
    kf = {p for p, t in home.items() if t.get("fine", {}).get("kept")}
    kl = {p for p, t in home.items() if t.get("large", {}).get("kept")}
    fd = np.full(len(fx), -1, np.int64)
    doms = []
    up, ap = run / "thin" / "thin_units.tsv", run / "thin" / "thin_assignments.tsv.gz"
    if up.is_file() and ap.is_file():
        U, A = _read_tsv(up, "thin units"), _read_tsv(ap, "thin assignments")
        _need_cols(U, ("unit", "program", "kind"), up)
        _need_cols(A, ("x", "y", "unit"), ap)
        U = U[U.program.astype(int).isin(sorted(kf)) & ~U.kind.astype(str).isin(SKIP_UNIT_KINDS)]
        A = A[A.unit.isin(set(U.unit))]
        ii = _join(fx, fy, A.x.to_numpy(float), A.y.to_numpy(float), tol, f"{ap} (kept units)")
        rows_of = {}
        for u, i in zip(A.unit.to_numpy(), ii):
            rows_of.setdefault(u, []).append(int(i))

        def num(v):
            return float(v) if v is not None and str(v) not in ("", "nan") else None
        for u in U.itertuples():
            i = np.array(sorted(rows_of.get(u.unit, [])), np.int64)
            if not len(i):
                raise UserFixableError(f"{up}: kept unit {u.unit} has no hexagon in {ap}")
            fd[i] = len(doms)
            doms.append(dict(id=str(u.unit), kind="small", unit=str(u.unit), program=int(u.program),
                             shape=str(u.kind), extent_um=num(getattr(u, "extent_um", None)),
                             width=num(getattr(u, "width", None))))
    lp = run / "home" / "large_domains.tsv.gz"
    if lp.is_file():
        Lt = _read_tsv(lp, "large domains")
        _need_cols(Lt, ("x", "y", "program", "domain", "rescued"), lp)
        Lt = Lt[(Lt.rescued.astype(int) == 1) & Lt.program.astype(int).isin(sorted(kl))]
        ii = _join(fx, fy, Lt.x.to_numpy(float), Lt.y.to_numpy(float), tol, f"{lp} (rescued, kept large)")
        Lt = Lt.assign(row=ii)
        absorbed = []
        for (p, dm), g in Lt.groupby(["program", "domain"], sort=True):
            i = g.row.to_numpy(np.int64)
            i = i[fd[i] < 0]
            if not len(i):
                absorbed.append(f"L{int(p)}.{int(dm)}")
                continue
            fd[i] = len(doms)
            doms.append(dict(id=f"L{int(p)}.{int(dm)}", kind="rescued", unit=f"L{int(p)}.{int(dm)}", program=int(p),
                             shape=None, extent_um=None, width=None))
        if absorbed:
            log.info("rescued domains with every hexagon already in a small domain (not shown as rescued): %s",
                     absorbed)
    return fd, doms, sorted(kf), sorted(kl)


def tissue_source(path, layer=None):
    """A finished tissue-domains run as a region source (module docstring, region mode)."""
    np = _np()
    from cartoagent import hexgrid
    f = tissue_run_files(path)
    run = f["run"]
    layer = check_layer_name(layer or re.sub(r"[^A-Za-z0-9_-]", "_", f["name"]) or "tissue")
    sp = run / "sections" / "sections.npz"
    if not sp.is_file():
        raise UserFixableError(f"{sp}: missing (the run's sections stage)")
    z = np.load(sp)
    for k in ("x", "y", "section"):
        if k not in z.files:
            raise UserFixableError(f"{sp}: no {k!r} array")
    x, y, sec = z["x"].astype(np.float64), z["y"].astype(np.float64), z["section"].astype(np.int64)
    pitch = hexgrid.sample_pitch(np.column_stack([x, y]))
    tol = pitch / 4
    rz = np.load(f["rows"])
    for k in ("x", "y", "bed"):
        if k not in rz.files:
            raise UserFixableError(f"{f['rows']}: no {k!r} array")
    ii = _join(x, y, rz["x"], rz["y"], tol, str(f["rows"]))
    bed = np.full(len(x), -1, np.int64)
    bed[ii] = rz["bed"].astype(np.int64)
    inn = np.zeros(len(x), bool)
    inn[ii] = rz["intissue"].astype(bool) if "intissue" in rz.files else True
    keep = sorted(stable_beds(f["beds"]))
    ids = [str(b) for b in keep]
    lut = {b: i for i, b in enumerate(keep)}
    lab = np.full(len(x), -1, np.int64)
    for b, i in lut.items():
        lab[bed == b] = i
    lab[~inn] = -1
    if not (lab >= 0).any():
        raise UserFixableError(f"{f['beds']}: no stable Tissue region holds an in-tissue hexagon")
    hex_of_bed = {int(b): int(c) for b, c in zip(*np.unique(bed[(lab >= 0)], return_counts=True))}
    rounds = bed_rounds(f["beds"], hex_of_bed, lut)
    P, fids, top = None, None, np.full(len(x), -1, np.int64)
    co = run / "coarse" / "coarse_inputs.npz"
    if co.is_file():
        cz = np.load(co)
        if {"xy", "P", "factor_ids"} <= set(cz.files):
            ci = _join(x, y, cz["xy"][:, 0], cz["xy"][:, 1], tol, f"{co} (program posteriors)")
            fids = [int(v) for v in cz["factor_ids"]]
            P = np.zeros((len(x), len(fids)), np.float32)
            P[ci] = cz["P"]
            top[ci] = np.asarray(fids)[np.asarray(cz["P"]).argmax(1)]
    hv = run / "home" / "home_verdicts.tsv"
    home = home_verdicts(hv) if hv.is_file() else {}
    fd, doms, kf, kl = tissue_fine_domains(run, home, x, y, tol)
    cal = None
    stp = run / "home" / "STATUS.json"
    if stp.is_file():
        try:
            cal = json.loads(stp.read_text(encoding="utf-8")).get("calibration")
        except (OSError, ValueError):
            cal = None
    hexfile = None
    if f["prep"] is not None and (Path(f["prep"]) / "hex.txt").is_file():
        hexfile = str(Path(f["prep"]) / "hex.txt")
    from cartoagent import labels as LB
    files = {"rows": str(Path(f["rows"]).resolve()), "beds": str(Path(f["beds"]).resolve()), "sections": str(sp)}
    if f["config"]:
        files["config"] = f["config"]
    return dict(kind="tissue", layer=layer, path=str(Path(path).resolve()), key=LB.partition_key(f["rows"]), ids=ids,
                x=x, y=y, pitch=pitch, sec=sec, inn=inn, lab=lab, P=P, fids=fids, top=top,
                fd=fd if doms else None, doms=doms, genes={}, genes_source=None, home=home, kept=dict(fine=kf, large=kl),
                rounds=rounds, calibration=cal, hexfile=hexfile, files=files, region_names={}, section_names=None)


def read_region_source(spec, seen=()):
    layer, path = parse_region_spec(spec)
    if layer is not None:
        check_layer_name(layer, seen)
    p = Path(path)
    S = tissue_source(p, layer) if (p.is_dir() or (p.is_file() and p.suffix == ".json")) \
        else partition_source(p, layer)
    check_layer_name(S["layer"], seen)
    return S


# ---------------------------------------------------------------- region mode: evidence

def region_genes(hexfile, row_of_hex_layers, n_regions, n_frame, frame_x, frame_y, tol):
    """{layer: {region index: [[gene, score]]}} from a `fit prep` hex.txt: per region the sqrt share of its molecules
    minus the sqrt share of all in-tissue molecules (only genes detected in the region and enriched), top
    REGION_GENES. row_of_hex_layers: {layer: dom per frame row (region index, n for in-tissue rows without one, -1
    off tissue)}."""
    np = _np()
    from cartoagent import hexgrid
    from cartoagent.tissue.peel import _add
    names = hexgrid.feature_names(hexfile)
    hx, hy = [], []
    for _, x, y, _, _ in hexgrid.iter_hex(hexfile):
        hx.append(x)
        hy.append(y)
    hx, hy = np.asarray(hx), np.asarray(hy)
    from scipy.spatial import cKDTree
    dd, ii = cKDTree(np.column_stack([frame_x, frame_y])).query(np.column_stack([hx, hy]))
    ok = dd <= tol
    if not ok.all():
        log.warning("%s: %d of %d hex rows are not on the frame's hexagons; left out of the region genes", hexfile,
                    int((~ok).sum()), len(ok))
    doms = {L: np.where(ok, d[np.where(ok, ii, 0)], -1) for L, d in row_of_hex_layers.items()}
    G = {L: np.zeros((n_regions[L] + 1, len(names)), np.int64) for L in doms}
    for i, (_, _, _, _, tk) in enumerate(hexgrid.iter_hex(hexfile)):
        if len(tk) and int(tk[:, 0].max()) >= len(names):
            raise UserFixableError(f"{hexfile}: gene index {int(tk[:, 0].max())} >= n_features {len(names)}")
        for L, d in doms.items():
            if d[i] >= 0:
                _add(G[L], int(d[i]), tk)
    out = {}
    for L, g in G.items():
        g = g.astype(np.float64)
        bg = g.sum(0)
        sbg = np.sqrt(bg / max(bg.sum(), 1))
        out[L] = {}
        for r in range(n_regions[L]):
            if g[r].sum() <= 0:
                continue
            sc = np.sqrt(g[r] / max(g[r].sum(), 1)) - sbg
            rank = [j for j in np.argsort(-sc, kind="stable") if g[r][j] > 0 and sc[j] > 0][:REGION_GENES]
            out[L][r] = [[names[j], _sig(sc[j])] for j in rank]
    return out


def _group_sum(idx, n, w=None):
    np = _np()
    return np.bincount(idx, weights=w, minlength=n)[:n]


def layer_evidence(lab, inn, sec, P, fids, top, fd, n_regions):
    """{region index: {hex, sections, comp, programs, fine_domains}} of one layer on the frame rows."""
    np = _np()
    m = (lab >= 0) & inn
    li = lab[m]
    hexn = _group_sum(li, n_regions)
    out = {int(r): {"hex": int(hexn[r]), "sections": []} for r in np.flatnonzero(hexn > 0)}
    sm = sec[m].astype(np.int64)
    base = int(sm.max()) + 1 if len(sm) else 1
    for v in np.unique(li * base + sm):
        out[int(v // base)]["sections"].append(int(v % base))
    for r in out:
        out[r]["comp"], out[r]["programs"], out[r]["fine_domains"] = [], [], []
    if P is not None:
        Pm = P[m]
        S = np.vstack([_group_sum(li, n_regions, Pm[:, k].astype(np.float64)) for k in range(Pm.shape[1])]).T
        for r in out:
            c = S[r] / max(out[r]["hex"], 1)
            out[r]["comp"] = [[int(fids[j]), round(float(c[j]), 4)] for j in np.argsort(-c, kind="stable")[:COMP_TOP]
                              if c[j] > 0]
    tm = m & (top >= 0)
    if tm.any():
        tv = top[tm]
        uniq = np.unique(tv)
        pos = np.searchsorted(uniq, tv)
        cnt = np.zeros((n_regions, len(uniq)), np.int64)
        np.add.at(cnt, (lab[tm], pos), 1)
        for r in out:
            tot = cnt[r].sum()
            if tot:
                o = np.argsort(-cnt[r], kind="stable")[:COMP_TOP]
                out[r]["programs"] = [[int(uniq[j]), round(float(cnt[r, j] / tot), 4)] for j in o if cnt[r, j] > 0]
    if fd is not None:
        fm = m & (fd >= 0)
        nf = int(fd.max()) + 1
        for v in np.unique(lab[fm] * nf + fd[fm]):
            out[int(v // nf)]["fine_domains"].append(int(v % nf))
    return out


def _b64(a, t):
    np = _np()
    return base64.b64encode(np.ascontiguousarray(a, dtype=t).tobytes()).decode()


def check_order(src, ids, where="--allu-order"):
    """A precomputed alluvial ordering {"layers": [layer, ...], "order": {layer: [region id, ...]}, "method"}
    checked against the build's layers {layer: [region ids]} (ids as text or integers): >= 2 known layers in the
    build's layer order, known region ids, no repeats. Returns {layers, order (region indices), method}."""
    if isinstance(src, (str, Path)):
        try:
            src = json.loads(Path(src).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise UserFixableError(f"{where}: {e}") from e
    if not isinstance(src, dict) or not isinstance(src.get("layers"), list) or not isinstance(src.get("order"), dict):
        raise UserFixableError(f'{where}: {{"layers": [layer, ...], "order": {{layer: [region id, ...]}}}}')
    lay = src["layers"]
    errs = []
    if not all(isinstance(k, str) for k in lay) or len(lay) < 2 or len(set(lay)) != len(lay):
        errs.append(f"layers {lay!r}: at least 2 layer names, no repeats")
        lay = [k for k in lay if isinstance(k, str)]
    order = {}
    for k in lay:
        if k not in ids:
            errs.append(f"layer {k!r} is not in this build ({list(ids)})")
            continue
        v = src["order"].get(k, [])
        if not isinstance(v, list) or any(isinstance(i, bool) or not isinstance(i, (int, str)) for i in v):
            errs.append(f"order[{k!r}]: a list of region ids")
            continue
        pos = {str(r): i for i, r in enumerate(ids[k])}
        bad = sorted({str(i) for i in v if str(i) not in pos}, key=_ord)
        if bad:
            errs.append(f"order[{k!r}]: unknown region ids {bad[:6]}")
        if len({str(i) for i in v}) != len(v):
            errs.append(f"order[{k!r}]: repeated ids")
        order[k] = [pos[str(i)] for i in v if str(i) in pos]
    extra = sorted(set(src["order"]) - set(lay))
    if extra:
        errs.append(f"order names layers not in `layers`: {extra}")
    if [k for k in ids if k in lay] != [k for k in lay if k in ids]:
        errs.append(f"layers {lay!r} are not in the build's layer order {list(ids)} (the page's columns follow it)")
    if errs:
        raise UserFixableError(f"{where}: " + "; ".join(errs))
    return {"layers": list(lay), "order": order, "method": str(src.get("method", ""))}


def read_packets(path, store):
    """The packets JSON of `annotate packets` for this store (same name and build), else exit 4."""
    try:
        pk = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"--packets {path}: {e}") from e
    if not isinstance(pk, dict) or not isinstance(pk.get("items"), dict):
        raise UserFixableError(f"--packets {path}: not a packets file of `annotate packets` (items)")
    for k in ("name", "build"):
        if pk.get(k) != store.get(k):
            raise UserFixableError(f"--packets {path}: {k} {pk.get(k)!r}, the Labels store is {store.get(k)!r}")
    return pk


_TIER_OF_BED = {"T": "fine", "CF": "coarse", "L": "large"}


def _packet_home(rows):
    """{tier: {verdict, presence, kept, hex}} of a packets factor's own home beds (T / CF / L)."""
    out = {}
    if not isinstance(rows, list):
        return out
    for r in rows:
        m = re.match(r"^(T|CF|L)\d+$", str(r.get("bed", "")))
        if not m:
            continue
        e = {"verdict": str(r.get("verdict") or ""), "kept": None, "hex": None}
        if r.get("presence"):
            e["presence"] = str(r["presence"])
        out[_TIER_OF_BED[m.group(1)]] = e
    return out


def _hits(items, n=3):
    return [{"term": str(h.get("term")), "score": h.get("score"), "genes": list(h.get("genes") or [])}
            for h in (items or [])[:n] if isinstance(h, dict)]


def build_regions(sources, store, packets=None, evi=None, order=None):
    """(page document, frame arrays) of the region sources (module docstring, region mode). Reads every input and
    checks every refusal; writes nothing."""
    np = _np()
    F0 = sources[0]
    x, y, pitch = F0["x"], F0["y"], F0["pitch"]
    n = len(x)
    tol = pitch / 4
    inn = F0["inn"].copy()
    sec, sec_names = F0["sec"], F0.get("section_names")
    layers, ids, idx_of = {}, {}, {}
    for S in sources:
        idx = np.arange(n) if S is F0 else _join(x, y, S["x"], S["y"], tol, f"--regions {S['path']}")
        idx_of[S["layer"]] = idx
        lab = np.full(n, -1, np.int64)
        lab[idx] = S["lab"]
        if sec is None and S["sec"] is not None:
            sec = np.zeros(n, np.int64)
            sec[idx] = S["sec"]
            sec_names = S.get("section_names")
        layers[S["layer"]] = lab
        ids[S["layer"]] = list(S["ids"])
    sec = np.zeros(n, np.int64) if sec is None else sec
    for lab in layers.values():
        lab[~inn] = -1
    PS = next((S for S in sources if S["P"] is not None), None)
    P, fids, top = None, [], np.full(n, -1, np.int64)
    if PS is not None:
        idx = idx_of[PS["layer"]]
        P = np.zeros((n, PS["P"].shape[1]), np.float32)
        P[idx] = PS["P"]
        fids = PS["fids"]
        top[idx] = PS["top"]
    elif any(S["top"] is not None for S in sources):
        TS = next(S for S in sources if S["top"] is not None)
        top[idx_of[TS["layer"]]] = TS["top"]
    DS = next((S for S in sources if S["fd"] is not None), None)
    fd, doms = None, []
    if DS is not None:
        fd = np.full(n, -1, np.int64)
        fd[idx_of[DS["layer"]]] = DS["fd"]
        fd[~inn] = -1
        doms = [dict(d) for d in DS["doms"]]
        for j, d in enumerate(doms):
            m = fd == j
            d["hex"] = int(m.sum())
            d["sections"] = sorted(int(s) for s in np.unique(sec[m]))
            d["region"] = {L: int(np.bincount(v[m][v[m] >= 0]).argmax()) if (v[m] >= 0).any() else -1
                           for L, v in layers.items()}
            if d.get("program") is None and (top[m] >= 0).any():
                d["program"] = int(np.bincount(top[m][top[m] >= 0]).argmax())
    regions = {L: layer_evidence(lab, inn, sec, P, fids, top, fd, len(ids[L])) for L, lab in layers.items()}
    genes_note = {}
    HS = next((S for S in sources if S.get("hexfile")), None)
    if HS is not None:
        doms_in = {L: np.where(inn, np.where(lab >= 0, lab, len(ids[L])), -1) for L, lab in layers.items()}
        rg = region_genes(HS["hexfile"], doms_in, {L: len(ids[L]) for L in layers}, n, x, y, tol)
        for L, g in rg.items():
            for r, gl in g.items():
                if r in regions[L]:
                    regions[L][r]["genes"] = gl
            genes_note[L] = ("sqrt share in the region minus sqrt share in all in-tissue hexagons, from the "
                             f"{HS['layer']} run's fit prep hex.txt; only genes detected in the region and enriched")
    pitems = (packets or {}).get("items") or {}
    for S in sources:
        L = S["layer"]
        for r, e in regions[L].items():
            if "genes" not in e:
                own = S["genes"].get(r)
                pr = (pitems.get("region_" + L) or {}).get(ids[L][r]) or {}
                if own:
                    e["genes"] = own
                    genes_note.setdefault(L, S["genes_source"])
                elif pr.get("genes"):
                    e["genes"] = [[g, None] for g in pr["genes"]]
                    genes_note.setdefault(L, "the packets' region genes")
                else:
                    e["genes"] = []
            pr = (pitems.get("region_" + L) or {}).get(ids[L][r]) or {}
            e["hits"] = _hits(pr.get("hits"))
            e["rejected"] = list(pr.get("rejected") or [])
            e["name"] = S["region_names"].get(r) or ""
        genes_note.setdefault(L, "not measured (no gene counts: a partition without a genes property, no packets "
                                 "region genes and no tissue run with its fit prep)")
    # factor tables (one Model: the store's)
    fset = {int(k) for k in fids} | {int(v) for v in np.unique(top[top >= 0])}
    for L in regions:
        for e in regions[L].values():
            fset |= {k for k, _ in e["comp"]} | {k for k, _ in e["programs"]}
    for d in doms:
        if d.get("program") is not None:
            fset.add(int(d["program"]))
    pf = pitems.get("factor") or {}
    prof = {str(p.get("factor")): p for p in (evi or {}).get("profiles") or []}
    home = next((S["home"] for S in sources if S.get("home")), None)
    factors = {}
    for k in sorted(fset):
        it = pf.get(str(k)) or {}
        e = {"top": [[g, v] for g, v in it.get("top") or []], "specific": [[g, v] for g, v in it.get("specific") or []],
             "hits": _hits(it.get("hits"))}
        if not e["specific"] and str(k) in prof:
            e["specific"] = [[g, None] for g in prof[str(k)].get("marker_genes") or []]
        if home is not None:
            e["home"] = home.get(k, {})
        elif it.get("home") and isinstance(it.get("home"), list):
            e["home"] = _packet_home(it["home"])
        factors[str(k)] = e
    gene_src = ("the packets of `annotate packets` (top: model-matrix share; specific: the Catalog's DE)" if pf else
                "the marker genes of the annotation evidence" if prof else "none given (build with --packets)")
    rounds = {S["layer"]: S["rounds"] for S in sources if S.get("rounds")}
    labs = store.get("labels") or {}
    keep = ("label", "confidence", "evidence", "pass", "prev", "history", "checks", "stale", "stale_reason")
    labels = {kind: {i: {k: v for k, v in e.items() if k in keep} for i, e in ent.items() if isinstance(e, dict)}
              for kind, ent in labs.items() if kind in ("factor", "domain") or kind.startswith("region_")}
    o = check_order(order, ids) if order is not None else None
    cal = next((S["calibration"] for S in sources if S.get("calibration")), None)
    kept = next((S.get("kept") for S in sources if S.get("kept")), None)
    doc = {
        "n": n, "pitch": round(float(pitch), 4),
        "frame": "Catalog coordinates of the hexagon centres (x right, y down, as `cartoagent draw` images)",
        "layer_order": list(layers), "x": _b64(x, "<f4"), "y": _b64(y, "<f4"), "sec": _b64(sec, "<i4"),
        "inn": _b64(inn, "u1"), "layers": {L: _b64(v, "<i4") for L, v in layers.items()}, "ids": ids,
        "top": _b64(top, "<i4"), "fd": _b64(fd if fd is not None else np.full(n, -1), "<i4"),
        "regions": {L: {str(r): e for r, e in R.items()} for L, R in regions.items()}, "fine_domains": doms,
        "factors": factors, "factor_genes_source": gene_src, "region_genes_source": genes_note, "rounds": rounds,
        "order": o, "labels": labels, "calibration": cal, "kept": kept, "k": len(fids) or len(fset),
        "section_names": [str(s) for s in sec_names] if sec_names else None,
        "sources": [{"layer": S["layer"], "kind": S["kind"], "path": S["path"], "key": S["key"]} for S in sources],
        "packets": bool(packets), "domain_source": DS["layer"] if DS is not None else None,
        "handoff_max_bytes": HANDOFF_MAX_BYTES,
    }
    arrays = {"x": x, "y": y, "sec": sec, "inn": inn, **{f"layer_{L}": v for L, v in layers.items()}}
    return doc, arrays


def region_registration(store_path, store, sources):
    """(ids {kind: [ids]}, keys {layer: partition key}, changed) the build records in the Labels store: each layer's
    region ids (region_<layer>) and the domain ids, the union over every source with domains (in source order), so
    a later `annotate packets`, `gate` or `names release` on any one of the sources finds its domain ids. Every
    refusal (a labelled id the new ids lack, a layer whose labelled partition changed) is raised here; nothing is
    written."""
    ids, keys = {}, {}
    for S in sources:
        ids[L.REGION_PREFIX + S["layer"]] = list(S["ids"])
        keys[S["layer"]] = S["key"]
    dom = []
    for S in sources:
        if S["fd"] is not None:
            dom += [str(d["id"]) for d in S["doms"] if str(d["id"]) not in dom]
    if dom:
        ids["domain"] = dom
    errs = []
    for layer, key in keys.items():
        old = (store.get("partitions") or {}).get(layer)
        kind = L.REGION_PREFIX + layer
        if old is not None and old != key and L._has_labels({kind: (store.get("labels") or {}).get(kind) or {}}):
            errs.append(f"layer {layer!r}: the store holds labels of partition {old}, this source is {key} (the regions "
                        "changed)")
    for kind, new in ids.items():
        have = {i for i, e in ((store.get("labels") or {}).get(kind) or {}).items()
                if isinstance(e, dict) and (e.get("label") or e.get("history") or e.get("checks"))}
        gone = sorted(have - {str(i) for i in new}, key=_ord)
        if gone:
            errs.append(f"{kind}: labelled ids {gone[:6]} are not in this source")
    if errs:
        raise UserFixableError(f"{store_path}: " + "; ".join(errs) + " (another partition or run? move the store "
                               "away and label again, or name the layer differently with LAYER=PATH)")
    cur = {k: sorted(str(i) for i in (store.get("ids") or {}).get(k) or []) for k in ids}
    same = all(cur[k] == sorted(str(i) for i in v) for k, v in ids.items()) and all(
        (store.get("partitions") or {}).get(lay) == key for lay, key in keys.items())
    return ids, keys, not same


def register_regions(store_path, store, sources):
    """Record the region and domain ids of region_registration in the Labels store (labels.init). Returns (the store,
    written?): written only when something changed."""
    ids, keys, changed = region_registration(store_path, store, sources)
    if not changed:
        return store, False
    return L.init(store_path, store["build"], ids, name=store.get("name"), partitions=keys), True


def region_panels(doc):
    """The region slot's content: the region data as a JSON block (\\u escapes, as the view data)."""
    blob = json.dumps(L._strict(doc), allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    blob = "".join(_JSON_ESCAPES.get(c, c) for c in blob)
    return f'<script type="application/json" id="{REGION_DATA_ID}">{blob}</script>'


# ---------------------------------------------------------------- region mode: CartoScope hand-off

def _read_handoff(view_dir, key):
    p = Path(view_dir) / HANDOFF_NAME
    if not p.is_file():
        return {"regions_key": key, "queue": {}}
    try:
        q = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"{p}: {e}") from e
    if not isinstance(q, dict) or not isinstance(q.get("queue"), dict):
        raise UserFixableError(f"{p}: not a hand-off queue ({{'regions_key', 'queue'}}): move it away")
    if q.get("regions_key") != key:
        raise UserFixableError(f"{p}: a hand-off queue of other regions ({q.get('regions_key')!r}, this view is "
                               f"{key!r}): move it away (keep it as a record)")
    return q


def _now_utc():
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def handoff(view_dir, layer, region, tol_pitch=HANDOFF_TOL_PITCH):
    """Queue one region for CartoScope: write VIEW_DIR/handoff/<layer>.<region>.geojson (its in-tissue hexagons'
    outline, simplified at tol_pitch, in Catalog coordinates, CartoScope ROI format) and its entry in
    VIEW_DIR/handoff.json. Nothing is uploaded: `cartoagent cartoscope stage --roi FILE` prepares the upload, which
    follows the browser consent rules. Sending a region again rewrites its outline and keeps a recorded Bookmark."""
    np = _np()
    from shapely.geometry import MultiPolygon, Polygon
    from cartoagent import hexgrid, roi as roimod
    d = Path(view_dir)
    meta = read_view(d)
    reg = meta.get("regions")
    if not reg:
        raise UserFixableError(f"{d}: built without --regions: nothing to hand off")
    layer, region = str(layer), str(region)
    if layer not in reg["ids"]:
        raise UserFixableError(f"layer {layer!r} not in {list(reg['ids'])}")
    if region not in reg["ids"][layer]:
        raise UserFixableError(f"region {region!r} not in layer {layer!r}")
    z = np.load(d / REGIONS_NPZ)
    lab = z[f"layer_{layer}"]
    r = reg["ids"][layer].index(region)
    mask = z["inn"].astype(bool) & (lab == r)
    if not mask.any():
        raise UserFixableError(f"region {region} of layer {layer!r}: no hexagon in tissue")
    try:
        feats = hexgrid.layer_outlines(z["x"], z["y"], lab, float(reg["pitch"]), mask=mask, tol_pitch=tol_pitch,
                                       prefix=layer, sections=z["sec"])
    except hexgrid.HexgridError as e:
        raise UserFixableError(f"region {region} of layer {layer!r}: {e}") from e
    polys = [Polygon(poly[0], poly[1:]) for f in feats for poly in f["geometry"]["coordinates"]]
    geom = MultiPolygon(polys) if len(polys) > 1 else polys[0]
    rid = f"{layer}.{region}"
    gp = d / HANDOFF_DIR / f"{_safe(rid)}.geojson"
    roimod.write_roi(gp, geom, rid, catalog_id="", layer=layer, region=region, hexagons=int(mask.sum()),
                     source="annotate view hand-off", frame="Catalog coordinates")
    size = gp.stat().st_size
    q = _read_handoff(d, reg["key"])
    old = q["queue"].get(rid, {})
    q["queue"][rid] = dict(id=rid, layer=layer, region=region, file=str(gp.relative_to(d)), bytes=size,
                           hexagons=int(mask.sum()), t=_now_utc(),
                           status="done" if old.get("bookmark") else ("too_big" if size > HANDOFF_MAX_BYTES
                                                                       else "queued"),
                           bookmark=old.get("bookmark"),
                           next=f"cartoagent cartoscope stage --dataset <ds> --roi {gp} --group {_safe(layer)[:8]}")
    L._dump(d / HANDOFF_NAME, q)
    return q["queue"][rid]


def handoff_done(view_dir, rid, bookmark):
    """Record the CartoScope Bookmark URL saved (on the user's approval) for a queued region."""
    if not BOOKMARK_RE.fullmatch(str(bookmark or "")):
        raise UserFixableError(f"--bookmark {bookmark!r}: a Bookmark URL on a CartoScope host (https://"
                               "main.cartoscope.app/..., https://test.cartoscope.app/...)")
    d = Path(view_dir)
    meta = read_view(d)
    reg = meta.get("regions") or {}
    q = _read_handoff(d, reg.get("key"))
    if rid not in q["queue"]:
        raise UserFixableError(f"{rid!r} is not in the hand-off queue ({sorted(q['queue'])})")
    q["queue"][rid].update(status="done", bookmark=bookmark, t_done=_now_utc())
    L._dump(d / HANDOFF_NAME, q)
    return q["queue"][rid]


# ---------------------------------------------------------------- build

def _store_entry(store, k):
    e = ((store.get("labels") or {}).get("factor") or {}).get(k) or {}
    keep = ("label", "confidence", "evidence", "pass", "prev", "history", "checks", "stale", "stale_reason")
    return {x: e[x] for x in keep if x in e}


def _records(store, evi, raw, verdicts):
    from cartoagent.annotate.scheme import factor_sort_key
    ids = [str(i) for i in (store.get("ids") or {}).get("factor") or []]
    if not ids:
        raise UserFixableError("the Labels store lists no factor ids (`names merge` or `annotate apply "
                               "--names-out` creates them from the Dataset)")
    known = set(ids)
    seen = set(verdicts) | set(raw) | ({str(p.get("factor")) for p in (evi or {}).get("profiles") or []})
    bad = sorted(seen - known, key=factor_sort_key)
    if bad:
        raise UserFixableError(f"labels {bad[:8]} are not in the Labels store (K {ids[0]}..{ids[-1]}): the "
                               "evidence or verdicts are of another model")
    keys = [k for k in ids if k in seen] if seen else ids
    recs = []
    for k in keys:
        v = verdicts.get(k) or {}
        a = _proposal(raw.get(k))
        label = v.get("label") or (a or {}).get("label", "")
        alias = v.get("alias") or (a or {}).get("alias", "")
        rec = {
            "K": k, "verdict": v.get("verdict", ""), "unit": v.get("unit", ""), "label": label, "alias": alias,
            "second_best": v.get("second_best", "") if v else next(
                (x["label"] for x in (a or {}).get("alternatives") or []), ""),
            "confidence": v.get("confidence") or (a or {}).get("confidence", ""),
            "upheld": v.get("upheld", ""), "class_disagreement": v.get("class_disagreement", ""),
            "issue": v.get("issue", ""), "verifier_evidence": v.get("evidence", ""),
            "current_name": v.get("current_name", ""), "provenance": v.get("provenance", ""),
            "annotator_class": v.get("annotator_class") or ((a or {}).get("kind") or ""),
            "verifier_class": v.get("verifier_class", ""), "verifier": v.get("verifier", ""),
            "inherited_verdict": v.get("inherited_verdict", ""),
            "annotator": v.get("annotator", ""), "self_check": v.get("self_check", ""),
            "proposed_label": v.get("proposed_label") or (a or {}).get("label", ""),
            "proposed_alias": v.get("proposed_alias") or (a or {}).get("alias", ""),
            "verified": bool(v), "proposal": a, "store": _store_entry(store, k),
            "evidence": _evidence_block(evi, k) if evi else None,
        }
        recs.append(rec)
    shared = collisions(recs)
    for r in recs:
        r["tier"], r["why"] = tier_of(r, shared.get(r["K"], ()))
        r["mass"] = _mass(r)
    recs.sort(key=lambda r: (r["tier"], -r["mass"], factor_sort_key(r["K"])))
    return recs


def render_page(data, region_panels=""):
    """The page: the template with the data as a JSON block whose '<', '>' and '&' are \\u escapes (no text of the
    data can close the block) and the region panels in their slot."""
    tpl = TEMPLATE.read_text(encoding="utf-8")
    if DATA_TOKEN not in tpl or REGION_SLOT not in tpl:
        raise RuntimeError(f"{TEMPLATE}: the data token or the region slot is missing")
    blob = json.dumps(L._strict(data), allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    blob = "".join(_JSON_ESCAPES.get(c, c) for c in blob)
    return tpl.replace(REGION_SLOT, region_panels or "").replace(DATA_TOKEN, blob)


def build(store, out_dir, evidence=None, verdicts=None, probes=None, maps=None, cartoscope=(),
          max_embed_mb=MAX_EMBED_MB, regions=(), packets=None, allu_order=None, now=None):
    """Write VIEW_DIR/annotate.html and VIEW_DIR/view.json (module docstring); with `regions` also the region
    panels, VIEW_DIR/regions.npz and the region ids in the Labels store. Every input is read and every refusal
    checked before the first write. Returns a summary dict (outputs, counts, inputs)."""
    from cartoagent.annotate import verify as V
    sp = Path(store).resolve()
    st = L.load(sp)
    if not st.get("build"):
        raise UserFixableError(f"{sp}: the Labels store has no build key")
    regions = list(regions or [])
    if evidence is None and verdicts is None and not regions:
        raise UserFixableError("give --evidence OUT and/or --verdicts FILE (and/or --regions): the page needs the "
                               "annotation outputs")
    if (packets is not None or allu_order is not None) and not regions:
        raise UserFixableError("--packets and --allu-order go with --regions")
    if max_embed_mb < 0:
        raise UserFixableError("--max-embed-mb must be >= 0")
    out = V.out_of(evidence) if evidence else None
    evi, raw, ann_files = (read_evidence(out) if out else (None, {}, []))
    vpath = Path(verdicts) if verdicts else (Path(V.paths(out)["verdicts"]) if out else None)
    vt = {}
    if vpath is not None and vpath.is_file():
        vt = read_verdicts(vpath)
    elif verdicts:
        raise UserFixableError(f"--verdicts {verdicts}: not found")
    elif vpath is not None:
        log.warning("%s: no verdicts table; the cards show the annotator's proposals (not verified)", vpath)
        vpath = None
    own = [k for k, r in vt.items() if str(r.get("self_check", "")) == "1"]
    if own:
        log.warning("%s: %d of %d verdicts were written by the agent that wrote the names (%s); this is not an "
                    "independent check. Have another agent or a person answer the verify prompts, then run "
                    "`cartoagent annotate verify %s --merge` and build this page again",
                    vpath, len(own), len(vt), vt[own[0]].get("annotator") or "the annotator",
                    V.out_of(vpath))
    srcs, rdoc, rarr = [], None, None
    if regions:
        seen = []
        for spec in regions:
            S = read_region_source(spec, seen)
            seen.append(S["layer"])
            srcs.append(S)
        pk = read_packets(packets, st) if packets else None
        rdoc, rarr = build_regions(srcs, st, packets=pk, evi=evi, order=allu_order)
        known = {str(i) for i in (st.get("ids") or {}).get("factor") or []}
        bad = sorted({k for k in rdoc["factors"] if k not in known}, key=_ord) if known else []
        if bad:
            raise UserFixableError(f"factors {bad[:8]} of the regions' Model are not labels of the store {sp.name}: "
                                   "the regions are of another Model")
    recs = _records(st, evi, raw, vt)
    ids = [r["K"] for r in recs]
    all_ids = [str(i) for i in (st.get("ids") or {}).get("factor") or []]
    base, per = parse_cartoscope(cartoscope, set(all_ids))
    layer = (evi or {}).get("layer")
    names = {r["K"]: r["label"] for r in recs}
    pr = read_probes(probes, all_ids, layer=layer, names=names) if probes else {}
    mp, overview = find_maps(maps, all_ids) if maps else ({}, [])
    od = Path(out_dir)
    if od.exists() and not od.is_dir():
        raise UserFixableError(f"-o {out_dir}: not a folder")
    notes = read_notes(od / NOTES_NAME, st)
    rkey = None
    if rdoc is not None:
        rkey = hashlib.sha256("|".join(f"{S['layer']}={S['key']}" for S in srcs).encode()).hexdigest()[:16]
        try:
            rdoc["handoff"] = _read_handoff(od, rkey)
        except UserFixableError as e:
            log.warning("%s; the page starts with an empty hand-off queue", e)
            rdoc["handoff"] = {"regions_key": rkey, "queue": {}}
        reg_ids, reg_keys, registered = region_registration(sp, st, srcs)   # refusals now; written after the page
    od.mkdir(parents=True, exist_ok=True)
    order = [(r["K"], p, c) for r in recs for p, c in mp.get(r["K"], [])]
    order += [(k, p, c) for k in all_ids if k not in set(ids) for p, c in mp.get(k, [])]
    order += [("_overview", p, c) for p, c in overview]
    imgs, refs, minfo = encode_maps(order, od, int(max_embed_mb * 1e6))
    for r in recs:
        r["maps"] = refs.get(r["K"], [])
        r["probes"] = pr.get(r["K"], [])
        r["cartoscope"] = per.get(r["K"]) or base or ""
    for i in imgs:
        i.pop("file", None)
    when = (now or _dt.datetime.now()).isoformat(timespec="seconds")
    data = {
        "name": st["name"], "build": st["build"], "store": sp.name, "generated": when,
        "dataset": (evi or {}).get("dataset", ""), "sample": (evi or {}).get("sample", ""),
        "layer": layer or "", "model": (evi or {}).get("model", ""), "organism": (evi or {}).get("organism", ""),
        "tissues": (evi or {}).get("tissues", []), "n_store_labels": len(all_ids),
        "factors": recs, "images": imgs, "overview_maps": refs.get("_overview", []),
        "notes": (notes or {}).get("notes", {}), "tier_labels": {str(k): v for k, v in TIER_LABEL.items()},
        "verdict_text": VERDICT_TEXT, "unit_text": UNIT_TEXT, "probe_top": PROBE_TOP, "scope_text": SCOPE_TEXT,
        "self_checked": own, "annotator": (vt[own[0]].get("annotator") or "") if own else "",
        "sources": {"evidence": Path(V.paths(out)["evidence"]).name if out else "",
                    "verdicts": vpath.name if vpath else "", "annotations": [Path(f).name for f in ann_files],
                    "probes": str(probes or ""), "maps": str(maps or "")},
        "merge_command": f"cartoagent names merge {sp} --labels {od.resolve() / NOTES_NAME} --pass N",
    }
    html = render_page(data, region_panels(rdoc) if rdoc is not None else "")
    page = od / PAGE_NAME
    tmp = page.with_name(page.name + ".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(page)
    meta = {"name": st["name"], "build": st["build"], "store": str(sp), "page": PAGE_NAME, "notes": NOTES_NAME,
            "generated": when, "labels": len(recs)}
    extra_out = []
    if rdoc is not None:
        np = _np()
        npz = od / REGIONS_NPZ
        tmpz = od / (REGIONS_NPZ + ".tmp.npz")
        np.savez_compressed(tmpz, **rarr)
        tmpz.replace(npz)
        meta["regions"] = {"key": rkey, "pitch": rdoc["pitch"], "ids": rdoc["ids"], "layers": rdoc["layer_order"],
                           "sources": rdoc["sources"]}
        extra_out.append(str(npz))
    L._dump(od / VIEW_META, meta)
    if rdoc is not None and registered:          # the Labels store last: only once the page and its files are written
        st = L.init(sp, st["build"], reg_ids, name=st.get("name"), partitions=reg_keys)
    tiers = {t: sum(1 for r in recs if r["tier"] == t) for t in TIER_LABEL}
    inputs = {"store": str(sp), "store_sha256": _sha(sp)}
    if out:
        inputs.update(evidence=V.paths(out)["evidence"], evidence_sha256=_sha(V.paths(out)["evidence"]),
                      annotations=ann_files)
    if vpath:
        inputs.update(verdicts=str(vpath), verdicts_sha256=_sha(vpath))
    if probes:
        inputs["probes"] = str(probes)
    if maps:
        inputs["maps"] = str(maps)
    res = {"page": str(page), "view": str(od / VIEW_META), "outputs": [str(page), str(od / VIEW_META)] + extra_out
           + [str(od / i["src"]) for i in imgs if i["how"] == "linked"],
           "labels": len(recs), "tiers": tiers, "verified": sum(1 for r in recs if r["verified"]),
           "maps": minfo, "probes": sum(len(v) for v in pr.values()), "notes_loaded": notes is not None,
           "bytes": page.stat().st_size, "inputs": inputs, "name": st["name"], "build": st["build"]}
    if rdoc is not None:
        for S in srcs:
            for k, f in S["files"].items():
                inputs[f"regions.{S['layer']}.{k}"] = f
                if Path(f).is_file():
                    inputs[f"regions.{S['layer']}.{k}_sha256"] = _sha(f)
        if packets:
            inputs.update(packets=str(Path(packets).resolve()), packets_sha256=_sha(packets))
        if allu_order is not None and not isinstance(allu_order, dict):
            inputs.update(allu_order=str(Path(allu_order).resolve()), allu_order_sha256=_sha(allu_order))
        res["regions"] = {L_: len(rdoc["regions"][L_]) for L_ in rdoc["layer_order"]}
        res["region_layers"] = [{"layer": S["layer"], "kind": S["kind"], "path": S["path"], "regions": len(S["ids"]),
                                 "genes": rdoc["region_genes_source"].get(S["layer"])} for S in srcs]
        res["fine_domains"] = len(rdoc["fine_domains"])
        res["store_registered"] = registered
        res["factor_genes"] = rdoc["factor_genes_source"]
    return res


# ---------------------------------------------------------------- serve (loopback only)

def is_loopback(host):
    """True when `host` names a loopback address (127.0.0.0/8, ::1, a name resolving to one)."""
    h = str(host or "").strip().strip("[]")
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.gethostbyname(h)).is_loopback
    except (OSError, ValueError, UnicodeError):
        return False


def read_view(view_dir):
    """view.json of a built view folder (exit 4 when it is missing)."""
    p = Path(view_dir) / VIEW_META
    if not p.is_file():
        raise UserFixableError(f"{view_dir}: no {VIEW_META} (run `cartoagent annotate view build` first)")
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"{p}: {e}") from e
    if not isinstance(meta, dict) or not meta.get("store"):
        raise UserFixableError(f"{p}: not a view description (name, build, store)")
    return meta


def save_notes(view_dir, body, meta=None):
    """Merge one PUT body into VIEW_DIR/notes.json through the Labels store's rules (labels.merge_notes)."""
    meta = meta or read_view(view_dir)
    return L.merge_notes(meta["store"], body, notes_file=Path(view_dir) / NOTES_NAME)


def serve(view_dir, port=DEFAULT_PORT, host="127.0.0.1", log_fn=None):
    """A ThreadingHTTPServer for VIEW_DIR that answers GET/HEAD, PUT /notes.json (save_notes) and, for a page built
    with --regions, POST /handoff.json (handoff: writes a local GeoJSON and a queue entry, uploads nothing). Loopback only:
    a host that is not a loopback address refuses (exit 4), since anyone who reaches the port could write notes;
    a request whose Host header is not a loopback name with this port gets 403, so a page that rebinds its own
    domain to 127.0.0.1 can neither read the page nor write notes. Directory listings are off."""
    import http.server
    if not is_loopback(host):
        raise UserFixableError(f"--host {host!r} is not a loopback address: notes would be writable from the "
                               "network. Use 127.0.0.1 (or localhost)")
    d = Path(view_dir).resolve()
    meta = read_view(d)
    if not (d / meta.get("page", PAGE_NAME)).is_file():
        raise UserFixableError(f"{d}: no {PAGE_NAME} (run `cartoagent annotate view build` first)")
    if not Path(meta["store"]).is_file():
        raise UserFixableError(f"{meta['store']}: the Labels store of this view is missing")
    lock = threading.Lock()
    say = log_fn or log.info

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(d), **kw)

        def log_message(self, fmt, *a):
            if self.command in ("PUT", "POST"):
                say(f"{self.address_string()} {fmt % a}")

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _host_ok(self):
            h = (self.headers.get("Host") or "").strip().lower()
            port_ = self.server.server_address[1]
            if h in {f"{n}:{port_}" for n in LOOPBACK_HOSTS}:
                return True
            self._send(403, {"error": f"Host {h!r} is not this loopback server"})
            return False

        def list_directory(self, path):
            self.send_error(403, "directory listing is off")
            return None

        def do_GET(self):   # noqa: N802 - http.server naming
            if self._host_ok():
                super().do_GET()

        def do_HEAD(self):   # noqa: N802
            if self._host_ok():
                super().do_HEAD()

        def do_PUT(self):   # noqa: N802
            if not self._host_ok():
                return
            if self.path.split("?")[0] != "/" + NOTES_NAME:
                return self._send(404, {"error": f"only /{NOTES_NAME} accepts PUT"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= NOTES_MAX_BYTES:
                return self._send(413, {"error": f"Content-Length {self.headers.get('Content-Length')!r} "
                                                 f"(1..{NOTES_MAX_BYTES} bytes)"})
            try:
                body = json.loads(self.rfile.read(n))
                with lock:
                    cur = save_notes(d, body, meta)
            except (UserFixableError, ValueError, RecursionError, TypeError, AttributeError, KeyError) as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
            self._send(200, {"saved": NOTES_NAME, "entries": sum(len(v) for v in cur["notes"].values())})

        def do_POST(self):   # noqa: N802 - the hand-off button: queue one region's outline (nothing is uploaded)
            if not self._host_ok():
                return
            if self.path.split("?")[0] != "/" + HANDOFF_NAME:
                return self._send(404, {"error": f"only /{HANDOFF_NAME} accepts POST"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= HANDOFF_POST_MAX:
                return self._send(413, {"error": f"Content-Length {self.headers.get('Content-Length')!r} "
                                                 f"(1..{HANDOFF_POST_MAX} bytes)"})
            try:
                body = json.loads(self.rfile.read(n))
                with lock:
                    e = handoff(d, body["layer"], body["region"])
            except (UserFixableError, ValueError, RecursionError, TypeError, AttributeError, KeyError) as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
            say(f"hand-off queued: {e['id']} ({e['status']}, {e['bytes']} bytes) -> {e['file']}")
            self._send(200, e)

    bind = str(host).strip().strip("[]")

    class Server(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in bind else socket.AF_INET
        daemon_threads = True

    try:
        srv = Server((bind, int(port)), Handler)
    except OSError as e:
        raise UserFixableError(f"cannot listen on {host}:{port} ({e}); pick another --port") from e
    return srv
