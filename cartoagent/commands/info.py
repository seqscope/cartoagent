"""`cartoagent info`: Dataset summary (Samples, models, layers, bbox, assets), factor table, gene bins, and the
genes_all.pmtiles check (--check-genes-all: the molecules genes_all keeps compared with the genes_bin<N>.pmtiles,
and the share of exported molecules with a decode label in each, over one small box;
molecules.genes_all_completeness).

On a Multi-sample dataset without --sample, `info` lists the Samples and exits 0 (every other command exits 3
there); the result is {name, samples, sample: null}."""

import difflib
import logging

from cartoagent.cli import add_dataset_args, echo
from cartoagent.dataset import MODEL_FAMILIES, canonical_layer_id, open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")


def register(subparsers):
    p = subparsers.add_parser(
        "info", help="Dataset summary: Samples, models, layers, factors, bbox, assets",
        description="Summarize a Dataset from its Catalog. Human-readable by default; --json for the result object.")
    add_dataset_args(p, roi=False, positional=True)
    p.add_argument("--factors", nargs="?", const="", default=None, metavar="LAYER",
                   help="print a factor table (K, name, where the name comes from, label status, color, top "
                        "genes) for LAYER (default: the model; e.g. xeniumranger-cell). Sources: override (--names), "
                        "runbook (Names table), catalog_alias, alias_ai (AI-generated, DRAFT), K")
    p.add_argument("--top", type=int, default=8, help="top genes per factor in --factors (default 8)")
    p.add_argument("--genes", "-g", help="comma list of genes, e.g. --genes NPHS1,PODXL: whether each is on the panel (in_panel), its "
                                         "genes_bin<N>.pmtiles and count; genes not on the panel are listed "
                                         "with suggestions (exit 0)")
    p.add_argument("--full", action="store_true",
                   help="with --factors/-g/--check-genes-all: also print the Dataset summary (default: only those "
                        "tables)")
    p.add_argument("--check-genes-all", action="store_true",
                   help="compare genes_all.pmtiles with the genes_bin<N>.pmtiles over one small box (punkst "
                        "export-pmtiles of each) and report the fraction of molecules genes_all keeps, and per decode "
                        "id the share of exported molecules with a label in genes_all and in the gene bins (punkst "
                        "export-pmtiles drops a decode column for a whole tile when the tile mixes integer and 'NA' "
                        "values). Below 95%% commands warn; below 50%% commands that read genes_all exit 4 "
                        "(CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1 overrides); commands that read decode labels "
                        "measure their own exports the same way. The result is cached per Dataset in the extract "
                        "cache; a failed export is reported (exit 5)")
    p.add_argument("--box", metavar="x0,x1,y0,y1",
                   help="with --check-genes-all: the box in µm (default: the zoom-18 tile, 152.87 µm, at the "
                        "Sample's centre, or a nearby one with molecules)")
    p.add_argument("--refresh", action="store_true", help="with --check-genes-all: measure again, ignoring the cache")
    p.set_defaults(func=run)


def factor_table(ds, layer, top=8):
    """Rows {K, name, source, status, hex, top_genes} for a layer; top genes from published info/de; source and
    status from Dataset.name_sources (where the name comes from and its label status)."""
    lid = canonical_layer_id(layer)
    col = ds.colors(lid)
    src = ds.name_sources(lid)
    genes = ds.top_genes(lid[:-5] if lid.endswith("-cell") else lid, n=top)
    return [{"K": int(r.K), "name": r.name, "source": src.get(int(r.K), (None, "K", None))[1],
             "status": src.get(int(r.K), (None, "K", None))[2], "hex": r.hex, "top_genes": genes.get(int(r.K), [])}
            for r in col.itertuples(index=False)]


def gene_table(ds, genes):
    """Rows {gene, in_panel, bin, count, pmtiles, suggest} for the requested genes, in order.
    Genes not on the panel get in_panel False (and close matches in `suggest`) instead of an error,
    so one call answers "which of these markers can I use"."""
    genes = list(dict.fromkeys(genes))
    gdf = ds.genes()
    counts = dict(zip(gdf["gene"], gdf["count"]))
    known = list(counts)
    present = [g for g in genes if g in counts]
    bins = ds.gene_bins(present) if present else {}
    where = {}
    if present:
        files = ds.genes_pmtiles(present, max_bins=len(present) + 1)
        where = {g: str(f) for f, gs in files.items() for g in gs}
    rows = []
    for g in genes:
        if g in counts:
            rows.append({"gene": g, "in_panel": True, "bin": bins.get(g), "count": int(counts.get(g, 0)),
                         "pmtiles": where.get(g), "suggest": []})
        else:
            rows.append({"gene": g, "in_panel": False, "bin": None, "count": 0, "pmtiles": None,
                         "suggest": difflib.get_close_matches(g, known, n=3)})
    return rows


def _input_lines(acc, cap):
    """The 'input' and 'CartoScope' lines of `info`: what was opened, where molecules are read from, and whether
    CartoScope can show it, in words (the Access mode name in parentheses, as in --json)."""
    mode = acc.get("mode")
    fic = "fic" in (cap.get("routes") or [])
    folder = f" (FICTURE2 Sample folder fic/samples/{acc['fic_sample']})" if acc.get("fic_sample") else ""
    if mode == "remote":
        what = "a Catalog in a public bucket (remote): reads its PMTiles"
    elif mode == "local-run":
        what = ("a cartloader Run directory on this machine (local-run): "
                + ("reads its FICTURE2 output" + folder + " by default (--source fic) or the Catalog's PMTiles "
                   "(--source pmtiles)" if fic else "reads its Catalog's PMTiles (no FICTURE2 output for this Sample)"))
    elif mode == "local-fic":
        what = ("FICTURE2 output with no cartl/ Catalog (local-fic): reads the FICTURE2 output" + folder
                + ", and the file list and factor tables of its public copy (the same Dataset online)")
    else:
        what = f"a Catalog on this machine ({mode}): reads its PMTiles"
    copy_id = (acc.get("public_copy") or {}).get("id") or ""
    if acc.get("launch_from") == "self":
        browser = "yes"
    elif acc.get("launch_from") == "public_copy":
        browser = f"yes, through the public copy {copy_id} (the same Dataset online)".replace("copy  ", "copy ")
    else:
        browser = "no" + (f", no public copy found: {acc['public_copy_problem']}"
                          if acc.get("public_copy_problem") else "")
    return [f"input     {what}", f"CartoScope {browser}"]


def _fmt_text(d, factors=None, genes=None, check=None):
    name = d["name"] + (f"  (= {d['id']})" if d.get("alias") else "")
    out = [f"dataset   {name}" + (f"  ({d['description']})" if d.get("description") else ""),
           f"catalog   {d['catalog']}"]
    if d.get("runbook"):
        out.append(f"runbook   {d['runbook']} (Alias {d['alias']})")
    ms = d.get("multi_sample_dataset")
    if ms:
        out.append(f"samples   {', '.join(d['samples'])}   (using: {d['sample']} = {d['sample_id']}; "
                   f"Multi-sample dataset {ms['id']})")
        if d["sample_catalog"] != d["catalog"]:
            out.append(f"  sample catalog {d['sample_catalog']}")
    else:
        out.append(f"sample    {d['sample']}" + ("   (Multi-sample fit)" if d["multi_sample"] else ""))
    acc, cap = d.get("access") or {}, d.get("capabilities") or {}
    if acc:
        out += _input_lines(acc, cap)
    cm = d["cell_model"] or (f"one of {', '.join(d['cell_models'])}: pass --cell-model"
                             if len(d.get("cell_models") or []) > 1 else "-")
    out.append(f"model     {d['model'] or '-'}   (cell model {cm})")
    if d.get("bbox"):
        x0, y0, x1, y1 = d["bbox"]
        out.append(f"bbox      x {x0:.2f}..{x1:.2f}  y {y0:.2f}..{y1:.2f} um  "
                   f"({x1 - x0:.0f} x {y1 - y0:.0f})")
    exp = d.get("expansion") or {}
    e = exp.get("factor", 1) or 1
    if d.get("platform") or e != 1:
        out.append(f"platform  {d.get('platform') or '-'}   expansion {e:g}x"
                   + (f" ({exp.get('source') or '-'}): coordinates are tissue um x {e:g}" if e != 1 else ""))
    if d.get("organism") or d.get("tissue"):
        out.append(f"context   organism {d.get('organism') or '-'}   tissue {d.get('tissue') or '-'}")
    if d.get("n_genes") is not None:
        out.append(f"genes     {d['n_genes']}   molecules {int(float(d['n_molecules'] or 0)):,}")
    out.append("models    (id  family  K  layers  [display name]; family = how to read the labels)")
    w = max([14] + [len(m["id"]) for m in d["models"]])
    for m in d["models"]:
        out.append(f"  {m['id']:<{w}} {m['kind']:<9} K={m['n_factors'] if m['n_factors'] else '?':<4} "
                   f"layers: {', '.join(m['layers']) or '-'}"
                   + (f"   [{m['display_name']}]" if m.get("display_name") else ""))
    fams = list(dict.fromkeys(m["kind"] for m in d["models"]))
    if fams:
        out.append("families")
        for f in fams:
            fd = MODEL_FAMILIES.get(f, {})
            out.append(f"  {f:<9} {fd.get('what', '?')}: read labels as {fd.get('read_as', '?')}")
    out.append(f"layers    {', '.join(d['layers'])}")
    out.append("assets")
    for k, v in d["assets"].items():
        if isinstance(v, list):
            v = ", ".join(v) or "-"
        out.append(f"  {k:<19} {v if v is not None else '-'}")
    return "\n".join(out + _fmt_sections(factors, genes, check))


def genes_all_check(ds, box=None, refresh=False):
    """Kept-fraction record of genes_all (molecules.genes_all_completeness) with 'status' for the molecules and
    'decode_status' per decode id (from decode_labelled, the labelled share of genes_all's exported molecules in
    the box): ok | warn (below GENES_ALL_WARN: commands warn) | fail (below GENES_ALL_FAIL: an export like this
    one exits 4 when read for that decode) | unchecked."""
    from cartoagent import molecules as M

    def grade(v):
        if v is None:
            return "unchecked"
        return "fail" if v < M.GENES_ALL_FAIL else "warn" if v < M.GENES_ALL_WARN else "ok"

    rec = M.genes_all_completeness(ds, box=M.parse_box(box) if box else None, refresh=refresh)
    return dict(rec, status=grade(rec.get("kept")),
                decode_status={i: grade(v) for i, v in (rec.get("decode_labelled") or {}).items()})


def _pct(v):
    return "-" if v is None else f"{100 * v:.1f}%"


def _fmt_check(c):
    from cartoagent import molecules as M
    if c.get("kept") is None:
        return [f"genes_all not checked: {c.get('reason') or '?'}"]
    b = c["box"]
    out = [f"genes_all kept {_pct(c['kept'])} of the gene-bin molecules ({int(c['genes_all_count']):,} of "
           f"{int(c['gene_bins_count']):,} in {c['n_gene_bins']} genes_bin files; box x {b[0]:.1f}..{b[1]:.1f}, "
           f"y {b[2]:.1f}..{b[3]:.1f} um)   {c['status']}" + ("   (cached)" if c.get("cached") else "")]
    dl, ds_ = c.get("decode_labelled") or {}, c.get("decode_status") or {}
    db = c.get("decode_labelled_gene_bins") or {}
    if dl or db:
        out.append("  exported molecules with a decode label (genes_all, gene bins; column in every gene bin?)")
        every = set(c.get("decode_in_gene_bins") or ())
        for i in dict.fromkeys(list(dl) + list(db)):
            out.append(f"    {i:<24} {_pct(dl.get(i)):>7} {_pct(db.get(i)):>7}  {ds_.get(i, '-'):<9} "
                       f"{'yes' if i in every else 'no'}")
    if c["status"] == "fail":
        out.append("  commands that read genes_all exit 4 here (CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1 overrides); "
                   "restrict them to a few genes (--genes / -g) to read the gene bins")
    elif c["status"] == "warn":
        out.append("  commands that read genes_all warn here: counts from it are low")
    low = [i for i, st in ds_.items() if st in ("warn", "fail")] + [
        i for i, v in db.items() if v is not None and v < M.GENES_ALL_WARN and i not in ds_]
    if low:
        out.append(f"  labels of {', '.join(dict.fromkeys(low))} are lost on export in this box: punkst "
                   "export-pmtiles writes a decode column empty for a whole tile when the tile mixes integer and "
                   "'NA' values (the tiles carry the labels). Every export read for a decode Layer is measured; "
                   "below 50% labelled it exits 4")
    return out


def _fmt_sections(factors=None, genes=None, check=None):
    out = []
    if check is not None:
        out += _fmt_check(check)
    if factors is not None:
        out.append(f"factors   {factors['layer']} (K  name  source/status  color  top genes)")
        for r in factors["rows"]:
            how = f"{r.get('source') or 'K'}/{r.get('status') or '-'}"
            out.append(f"  {r['K']:>3}  {r['name'][:34]:<34} {how:<22} {r['hex']}  {', '.join(r['top_genes'])}")
    if genes is not None:
        out.append("genes     (gene  in_panel  bin  count  pmtiles | suggestions)")
        for r in genes:
            if r["in_panel"]:
                out.append(f"  {r['gene']:<10} {'yes':<8} {r['bin']:>4} {r['count']:>9,}  {r['pmtiles']}")
            else:
                sug = ", ".join(r["suggest"]) or "-"
                out.append(f"  {r['gene']:<10} {'NO':<8} {'-':>4} {0:>9,}  (did you mean: {sug})")
        miss = [r["gene"] for r in genes if not r["in_panel"]]
        out.append(f"  {len(genes) - len(miss)}/{len(genes)} on the panel"
                   + (f"; not on the panel: {', '.join(miss)}" if miss else ""))
    return out


def run(args):
    ref = args.dataset or args.dataset_pos
    try:
        ds = open_from_args(args)
    except AmbiguousError as e:
        if args.sample or not getattr(e, "needs_sample", False):
            raise
        log.info("%s has several Samples; listing them (pass --sample for details)", ref)
        echo(f"dataset   {ref}\nsamples   {', '.join(e.choices)}   ({len(e.choices)}; pass --sample SAMPLE "
             "for models, layers, bbox and assets)")
        return {"name": ref, "samples": e.choices, "sample": None}
    d = ds.describe()
    factors = genes = check = None
    if args.box and not args.check_genes_all:
        raise UserFixableError("--box goes with --check-genes-all")
    if args.check_genes_all:
        check = genes_all_check(ds, args.box, args.refresh)
        d["genes_all_check"] = check
        d["genes_all_kept"] = check.get("kept")
    if args.factors is not None:
        layer = args.factors or ds.model
        if layer is None:
            ds.entry(None)   # several models: AmbiguousError with the model ids as choices
        factors = {"layer": canonical_layer_id(layer), "rows": factor_table(ds, layer, args.top)}
    if args.genes:
        genes = gene_table(ds, [g.strip() for g in args.genes.split(",") if g.strip()])
    if factors is not None:
        d["factors"] = factors
    if genes is not None:
        d["genes"] = genes
    if (factors is not None or genes is not None or check is not None) and not args.full:
        echo("\n".join([f"dataset   {d['name']}   sample {d['sample']}   model {d['model'] or '-'}"]
                       + _fmt_sections(factors, genes, check)))
    else:
        echo(_fmt_text(d, factors, genes, check))
    low = {i: st for i, st in (check or {}).get("decode_status", {}).items() if st in ("warn", "fail")}
    if check is not None and (check["status"] in ("warn", "fail") or low):
        log.warning("%s/%s: genes_all.pmtiles check: molecules %s (genes_all_kept=%s)%s", d["name"], d["sample"],
                    check["status"], check.get("kept"),
                    "".join(f"; decode {i} labelled {check['decode_labelled'][i]} {st} (lost on export)"
                            for i, st in low.items()))
    elif check is not None and check["status"] == "unchecked":
        log.warning("%s/%s: genes_all.pmtiles completeness not checked (%s)", d["name"], d["sample"],
                    check.get("reason"))
    if genes is not None:
        miss = [r["gene"] for r in genes if not r["in_panel"]]
        if miss:
            log.warning("not on the %s panel: %s", d["name"], ", ".join(miss))
    return d
