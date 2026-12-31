"""`cartoagent genesets ora|fetch`: gene-set over-representation of the top genes of a per-gene statistic, and the
download of public MSigDB gene-set files.

    cartoagent genesets ora STATS.tsv --score-col z (--top N | --threshold T) --sets sets.gmt [--sets more.json]
        [--background panel|all|@FILE] [--direction both|up|down] -o OUT

STATS.tsv is any per-gene table (from de, markers, profile ...): a gene column (--gene-col, default 'gene', else the
first column) and a numeric score column. Per direction the selected genes are the N highest (up) or lowest (down)
scores, or those with score >= T (up) / <= -T (down). Each set is restricted to the background; p is the exact
hypergeometric tail P(X >= overlap) (stats.hypergeom_tail) and q is Benjamini-Hochberg over every set tested in that
direction (stats.bh). Gene-set files are local GMT or JSON {set: [genes]} files: the user's own, or MSigDB files
written by `genesets fetch` (read unchanged; their source, release, sha256 and the MSigDB licence note go into the
provenance). ora downloads nothing. GSEA is not included.

Output: <out>.ora.tsv (collection set direction set_size overlap selected background expected fold_enrichment p
log10p q genes, sorted by direction then p) and <out>.ora.provenance.json.

    cartoagent genesets fetch msigdb --release VER --collections H,C2:CP:REACTOME,.. --species human|mouse --out DIR

downloads the public MSigDB GMT files (gene symbols) over HTTPS without credentials into DIR, with a manifest
DIR/msigdb.sources.json (URL, release, sha256, licence note) and a provenance JSON, and prints the MSigDB licence
terms (cartoagent.genesets_fetch; docs/adr/0008). A file already present with a matching sha256 is not downloaded
again; downloads are cached under the cartoagent cache.
"""

import logging
from pathlib import Path

import pandas as pd

from cartoagent import genesets_fetch as F, genestats as G, paths, tools
from cartoagent.cli import add_group, echo, stripped
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

MIN_SELECTED = 5   # INHERITED: the earlier enrichment script run_ora skips a direction with fewer selected genes


def register(subparsers):
    sub = add_group(subparsers, "genesets", help="gene-set over-representation (ORA) of a ranked gene table; "
                                                 "MSigDB gene-set downloads",
                    description="Gene-set statistics on per-gene tables cartoagent writes (de, markers, ...), with "
                                "local gene-set files (the user's own, or MSigDB files from `genesets fetch`). Only "
                                "over-representation (ora) is offered; GSEA is not included.")
    _register_fetch(sub)
    p = sub.add_parser("ora", help="hypergeometric over-representation of the top genes in gene sets (BH q)",
                       description="Hypergeometric over-representation of the top genes of a per-gene table in gene "
                                   "sets. Per direction (up = highest scores, down = lowest), the selected genes are "
                                   "tested against the background (by default the genes of the table: the panel), "
                                   "p is the exact hypergeometric tail and q is Benjamini-Hochberg over the sets "
                                   "tested in that direction. A direction with fewer than 5 selected genes is not "
                                   "tested (INHERITED: the earlier enrichment script). Gene sets come from local GMT "
                                   "or JSON files (MSigDB files from `genesets fetch` included); ora downloads "
                                   "nothing.")
    p.add_argument("stats", metavar="STATS.tsv", help="per-gene table with a gene column and a score column")
    p.add_argument("--score-col", required=True, type=stripped, help="the score column (e.g. z, log2fc, beta)")
    p.add_argument("--gene-col", type=stripped, default=None, help="the gene column (default 'gene', else the "
                                                                    "first column)")
    sel = p.add_mutually_exclusive_group(required=True)
    sel.add_argument("--top", type=int, help="select the N highest (up) and N lowest (down) scores")
    sel.add_argument("--threshold", type=float, help="select genes with score >= T (up) and <= -T (down)")
    p.add_argument("--direction", choices=("both", "up", "down"), default="both",
                   help="which end(s) of the ranking to test (default both)")
    p.add_argument("--sets", action="append", required=True, metavar="FILE",
                   help="gene-set file: GMT (name, description, genes per line) or JSON {set: [genes]}; repeatable, "
                        "each file is one collection named by its file stem")
    p.add_argument("--background", default="panel", metavar="panel|all|@FILE",
                   help="panel (default): the genes of the table with a score; all: those plus every gene of the "
                        "sets (only right when the table covers the whole transcriptome); @FILE: one gene per line")
    p.add_argument("--min-size", type=int, default=5,
                   help="test only sets with at least this many background genes (default 5: CONVENTION, a usual "
                        "ORA lower bound; the earlier enrichment script required 4 background genes and 4 selected "
                        "genes per set). Decides which sets are tested and enter BH")
    p.add_argument("--max-size", type=int, default=500,
                   help="test only sets with at most this many background genes (default 500: CONVENTION, the "
                        "usual GSEA/ORA upper bound; the earlier enrichment script had none). Decides which sets are "
                        "tested and enter BH")
    p.add_argument("--min-overlap", type=int, default=1,
                   help="the summary shows sets with at least this many selected genes (default 1: CONVENTION, "
                        "display only); every tested set is in the TSV and in the BH correction")
    p.add_argument("--ignore-case", action="store_true",
                   help="match gene names case-insensitively (all names upper-cased), e.g. mouse symbols against "
                        "human-style sets")
    p.add_argument("--exclude", metavar="REGEX",
                   help="drop genes whose name matches this regular expression (e.g. control probes)")
    p.add_argument("--top-sets", type=int, default=15, help="sets shown per direction in the summary (default 15)")
    p.add_argument("--out", "-o", required=True, help="output prefix: writes <out>.ora.tsv and provenance")
    p.set_defaults(func=run_ora)


def _register_fetch(sub):
    f = sub.add_parser("fetch", help="download public MSigDB gene-set files (GMT, gene symbols) into a local folder",
                       description="Download the GMT files (gene symbols) of public MSigDB collections over HTTPS, "
                                   "without credentials, into --out, with a manifest msigdb.sources.json (URL, "
                                   "release, species, sha256, number of sets, licence note) and a provenance JSON. "
                                   "A file already in --out whose sha256 matches the manifest is not downloaded "
                                   "again; downloads are cached under the cartoagent cache (CARTOAGENT_CACHE). "
                                   "`genesets ora --sets DIR/<file>.gmt` reads the files unchanged. The MSigDB "
                                   "licence terms are printed: read them, and name the release in the Runbook. "
                                   "Nothing is uploaded.")
    f.add_argument("source", choices=("msigdb",), help="the gene-set source (only msigdb)")
    f.add_argument("--release", required=True, type=stripped,
                   help="MSigDB release, e.g. 2026.2 (the species suffix .Hs/.Mm is added from --species), or 7.5.1 "
                        "for an older human release. No default: name the release the analysis uses; the list is "
                        f"at {F.BASE_URL}/")
    f.add_argument("--collections", required=True, type=stripped,
                   help="comma-separated collection codes: H, C1..C9, C2:CP:REACTOME, C2:CP:WIKIPATHWAYS, C5:GO:BP, "
                        "C8 ... (human) or MH, M2:CP:REACTOME, M5:GO:BP, M8 ... (mouse); ALL = the whole release; a "
                        "file stem such as c2.cp.reactome also works")
    f.add_argument("--species", required=True, choices=tuple(F.SPECIES), help="human (Hs) or mouse (Mm) gene sets")
    f.add_argument("--out", "-o", required=True,
                   help="folder for the GMT files and msigdb.sources.json (e.g. a Runbook's ref/msigdb/)")
    f.add_argument("--refresh", action="store_true",
                   help="download again even when a file with a matching sha256 is present or cached")
    f.add_argument("--base-url", default=F.BASE_URL, help=f"MSigDB release folder URL (https; default {F.BASE_URL})")
    f.set_defaults(func=run_fetch)


def run_fetch(args):
    from cartoagent.dataset import offline
    out = Path(args.out)
    if out.exists() and not out.is_dir():
        raise UserFixableError(f"--out {out}: is a file; give a folder")
    recs = F.fetch(args.release, args.collections, args.species, out, base_url=args.base_url,
                   cache=paths.cache_dir(), refresh=args.refresh, offline=offline(), dry_run=tools.is_dry_run())
    version = recs[0]["release"] if recs else F.version_id(args.release, args.species)
    for r in recs:
        n = f"{r['n_sets']} sets, " if r.get("n_sets") is not None else ""
        echo(f"  {r['status']:<14} {r['collection']:<20} {n}{r['file']}")
    if tools.is_dry_run():
        echo("dry run: nothing downloaded")
        return {"dry_run": True, "release": version, "files": recs}
    manifest = out / F.MANIFEST
    prov = tools.write_provenance(
        out / "msigdb", kind="fetch",
        inputs={"source": "MSigDB", "release": version, "species": args.species,
                "collections": args.collections, "base_url": args.base_url},
        outputs=[r["file"] for r in recs] + [str(manifest)],
        params={"refresh": args.refresh},
        notes={"files": {Path(r["file"]).name: {k: r.get(k) for k in ("url", "sha256", "bytes", "n_sets",
                                                                      "downloaded", "status")} for r in recs},
               "licence": F.LICENCE_NOTE, "licence_url": F.LICENCE_URL})
    echo(f"MSigDB {version} ({args.species}): {len(recs)} file(s) in {out}")
    echo("")
    echo(F.LICENCE_NOTE)
    echo("")
    echo(f"  {manifest}")
    if prov:
        echo(f"  {prov}")
    return {"source": "msigdb", "release": version, "species": args.species, "out": str(out),
            "files": recs, "manifest": str(manifest), "licence": F.LICENCE_NOTE, "licence_url": F.LICENCE_URL,
            "provenance": str(prov) if prov else None}


def _read_background(spec, scores, sets, norm):
    s = str(spec).strip()
    if s == "panel":
        return set(scores.index)
    if s == "all":
        bg = set(scores.index)
        for coll in sets.values():
            for genes in coll.values():
                bg |= {norm(g) for g in genes}
        return bg
    if s.startswith("@"):
        path = Path(s[1:])
        if not path.is_file():
            raise UserFixableError(f"--background {spec}: no such file")
        return {norm(g) for line in path.read_text().splitlines() for g in line.split("#", 1)[0].split() if g}
    raise UserFixableError(f"--background must be panel, all or @FILE, got {spec!r}")


def load_scores(path, score_col, gene_col=None, norm=str, exclude=None):
    """Series gene -> score from a per-gene table (genes normalised by `norm`; NaN scores dropped; a gene listed
    twice keeps its first row; names with '/' (several genes on one probe) dropped)."""
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"stats table not found: {p}")
    t = read_tsv(p)
    gcol = gene_col or ("gene" if "gene" in t.columns else t.columns[0])
    for c in (gcol, score_col):
        if c not in t.columns:
            raise UserFixableError(f"{p}: no column {c!r}; columns: {', '.join(map(str, t.columns))}")
    genes = t[gcol].astype(str).map(norm)
    sc = pd.to_numeric(t[score_col], errors="coerce")
    s = pd.Series(sc.to_numpy(), index=genes.to_numpy()).dropna()
    s = s[~s.index.duplicated(keep="first")]
    multi = [g for g in s.index if "/" in g]
    if multi:
        log.info("%d gene names with '/' (several genes on one probe) dropped: %s", len(multi), ", ".join(multi[:10]))
        s = s.drop(multi)
    if exclude is not None:
        drop = [g for g in s.index if exclude.search(g)]
        if drop:
            log.info("--exclude dropped %d genes", len(drop))
            s = s.drop(drop)
    if not len(s):
        raise UserFixableError(f"{p}: no gene has a numeric {score_col!r}")
    return s


def run_ora(args):
    if args.top is not None and args.top < 1:
        raise UserFixableError(f"--top must be >= 1, got {args.top}")
    if args.threshold is not None and args.threshold < 0:
        raise UserFixableError(f"--threshold must be >= 0, got {args.threshold}")
    if args.min_size < 1 or args.max_size < args.min_size:
        raise UserFixableError("need 1 <= --min-size <= --max-size")

    def norm(g):
        g = str(g).strip()
        return g.upper() if args.ignore_case else g

    exclude = G.compile_exclude(args.exclude)
    scores = load_scores(args.stats, args.score_col, args.gene_col, norm, exclude)
    sets = {}
    for f in args.sets:
        name = Path(f).stem
        if name in sets:
            name = f"{name}_{len(sets) + 1}"
        sets[name] = {k: [norm(g) for g in v] for k, v in G.read_gene_sets(f).items()}
    background = _read_background(args.background, scores, sets, norm)
    if exclude is not None:
        background = {g for g in background if not exclude.search(g)}
    outside = [g for g in scores.index if g not in background]
    if outside:
        log.warning("%d scored genes are outside the background and are not tested", len(outside))
    scores = scores[scores.index.isin(background)]
    directions = ("up", "down") if args.direction == "both" else (args.direction,)
    frames, sel_info = [], {}
    for d in directions:
        sel = G.select_top(scores, d, top=args.top, threshold=args.threshold)
        sel_info[d] = len(sel)
        if len(sel) < MIN_SELECTED:
            log.warning("%s: %d selected genes (< %d); not tested", d, len(sel), MIN_SELECTED)
            continue
        for coll, ss in sets.items():
            t = G.ora(sel, background, ss, min_size=args.min_size, max_size=args.max_size)
            if len(t):
                t.insert(0, "direction", d)
                t.insert(0, "collection", coll)
                frames.append(t)
    cols = ["collection", "set", "direction", "set_size", "overlap", "selected", "background", "expected",
            "fold_enrichment", "p", "log10p", "q", "genes"]
    if frames:
        res = pd.concat(frames, ignore_index=True)
        # BH over every set tested in a direction (all collections together), as the earlier enrichment script ran it
        from cartoagent import stats
        for d in res["direction"].unique():
            m = res["direction"] == d
            res.loc[m, "q"] = stats.bh(res.loc[m, "p"].to_numpy())
        order = {d: i for i, d in enumerate(directions)}
        res = res.assign(_o=res["direction"].map(order)).sort_values(["_o", "p", "set"], kind="mergesort")
        res = res.drop(columns="_o").reset_index(drop=True)[cols]
    else:
        res = pd.DataFrame(columns=cols)
    out = tools.ensure_parent(args.out)
    outputs = [write_tsv(res, f"{out}.ora.tsv")]
    n_sets = sum(len(v) for v in sets.values())
    echo(f"ORA  {args.stats}  score {args.score_col}  background {args.background} ({len(background)} genes); "
         f"{n_sets} sets in {len(sets)} file(s); selected " + ", ".join(f"{d} {n}" for d, n in sel_info.items()))
    summary = {}
    for d in directions:
        sub = res[(res["direction"] == d) & (res["overlap"] >= args.min_overlap)].head(args.top_sets)
        summary[d] = [{"collection": r.collection, "set": r.set, "overlap": int(r.overlap),
                       "set_size": int(r.set_size), "p": G.finite(r.p), "q": G.finite(r.q)}
                      for r in sub.itertuples(index=False)]
        echo(f"  {d}: {int((res['direction'] == d).sum())} sets tested, "
             f"{int(((res['direction'] == d) & (res['q'] < 0.05)).sum())} with q < 0.05")
        for r in sub.itertuples(index=False):
            echo(f"    {r.set:<50} {int(r.overlap):>3}/{int(r.set_size):<4} p {r.p:.2e}  q {r.q:.2e}  "
                 f"[{r.collection}]")
    par = {"score_col": args.score_col, "gene_col": args.gene_col, "top": args.top, "threshold": args.threshold,
           "direction": args.direction, "background": args.background, "background_size": len(background),
           "min_size": args.min_size, "max_size": args.max_size, "ignore_case": args.ignore_case,
           "exclude": args.exclude, "selected": sel_info, "min_selected": MIN_SELECTED,
           "test": "hypergeometric upper tail (stats.hypergeom_tail), BH per direction (stats.bh)"}
    sources = {str(f): G.gene_set_source(f) for f in args.sets}
    sources = {k: v for k, v in sources.items() if v}
    notes = None
    if sources:
        notes = {"licence": F.LICENCE_NOTE, "licence_url": F.LICENCE_URL}
        for f, s in sources.items():
            echo(f"  sets {Path(f).name}: MSigDB {s.get('release')} ({s.get('collection')}), sha256 "
                 f"{str(s.get('sha256'))[:12]}{'; MODIFIED since download' if s.get('modified') else ''}")
        echo(f"  MSigDB licence: see {F.LICENCE_URL} (note in the provenance)")
    prov = tools.write_provenance(out, kind="ora", inputs={"stats": str(args.stats),
                                                           "sets": [str(f) for f in args.sets],
                                                           "set_sources": sources},
                                  outputs=outputs, params=par, notes=notes)
    for o in outputs:
        echo(str(o))
    return {"stats": str(args.stats), "background_size": len(background), "selected": sel_info,
            "n_tested": int(len(res)), "summary": summary, "set_sources": sources,
            "outputs": [str(o) for o in outputs],
            "provenance": str(prov) if prov else None}
