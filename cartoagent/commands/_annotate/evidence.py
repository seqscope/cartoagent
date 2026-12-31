"""`cartoagent annotate evidence`: the evidence of every label of a Layer, read from the Catalog, and the prompt the
annotator answers (agent mode: the agent writes the annotations JSON; no API key).

The evidence is cartloader's (annotate_factors_with_llm.py, joint.v2; cartoagent.annotate.scheme): marker genes,
abundance and DE support, per-gene specificity and, in a Multi-sample dataset, where each label lives and its
markers per Sample. Its inputs are read by model family (cartoagent.annotate.evidence). The prompt is cartloader's
text plus cartoagent's additions, fenced under "Additional evidence (cartoagent; not part of cartloader's scheme)"
and "Additional instructions (cartoagent; ...)"; --no-extensions writes cartloader's text exactly.

Spatial additions (agent mode; cartoagent.annotate.context): ROI shares (-r NAME=ROIS.geojson), the cell context of
each label (--context-layers), its spatial neighbours with the attractor baseline (--neighbor-um, --hotspot-frac,
--neighbours) and decoded markers (--decoded-markers), all from one molecule extract of the context region
(--context-region; the default extracts the whole Sample when it holds at most --molecule-limit molecules, otherwise
it exits 3 with the choices sample / rois / none).

Vetting evidence (agent mode, --vet; cartoagent.annotate.vetting): per factor its mass fraction, its cross-model
stability xk / xk_min against the Dataset's other factor models (--stability-models), eff_genes with an empty-slot
flag, its model territory, its concentration in the top 1% of hexagons, its enrichment in a focus region (--focus),
its hotspot neighbours with the attractor baseline, and its class shares over a partition (--partition), from the
model's hexagon Layer. The xk bands (--xk-bands or the Parameter file) are descriptive, never a gate.

Multi-sample evidence (agent mode; cartoagent.annotate.schema): in a Multi-sample dataset each label gets its
within-Sample share per Sample (from the per-Sample profiles the evidence read, post or PMTiles pseudobulk) and its
scope across units (none / unique / subset / shared; a unit is a Sample, or a value of the Sample sheet field named
with --scope-unit), plus <out>.samples.tsv. --no-sample-shares leaves it out.

Single-cell reference (agent mode, --reference REF.tsv; cartoagent.annotate.refproj): each label projected onto a
local gene x cell type reference (best and second type, margin, NNLS mixture, call, disease-minus-normal hint), plus
<out>.reference.tsv. The reference is a cohort, not this tissue's donors.

Outputs: <out>.evidence.json, <out>.names.json (the names in use, kept apart from the evidence), <out>.evidence.tsv,
<out>.columns.md (the columns of every evidence table, rendered from the files' own headers by
cartoagent.annotate.schema), <out>.schema.json, <out>.prompt.md (or <out>.batchNN.prompt.md per batch),
<out>.evidence.provenance.json; with the neighbours <out>.attractors.tsv; with --decoded-markers
<out>.decoded.pseudobulk.tsv and <out>.decoded.dechisq.tsv; with --vet <out>.vetting.tsv; in a Multi-sample dataset
<out>.samples.tsv; with --reference <out>.reference.tsv.
Next: the annotator writes <out>[.batchNN].annotations.json, then `cartoagent annotate apply` checks it.
"""

import json
import logging
import os
import time
from pathlib import Path

from cartoagent import layers as laymod, params as parmod, summaries as S_, tools
from cartoagent.annotate import context as C   # registers the spatial additions in E.EXTENSIONS
from cartoagent.annotate import evidence as E, scheme as S
from cartoagent.annotate import vetting as V   # registers the vetting extension after the spatial ones
from cartoagent.annotate import schema as SC
from cartoagent.annotate import refproj as R   # registers the multi-sample shares and the reference projection
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")


def register(sub):
    p = sub.add_parser(
        "evidence", help="the evidence of every label of a Layer (cartloader's scheme) and the annotator's prompt",
        description="Read the evidence of every label of one Layer from its Catalog, as cartloader's "
                    "annotate_factors_with_llm.py does (joint.v2): marker genes, abundance, DE support, per-gene "
                    "specificity and, in a Multi-sample dataset, the Samples each label lives in and its markers per "
                    "Sample. Profiles by model family: t{w}-f{n} the model matrix and its published DE; cell and "
                    "square clusters their cluster pseudobulk and its DE; external models the Catalog's tables, else "
                    "the Layer's PMTiles pseudobulk. Writes the prompt the agent answers (agent mode), "
                    "cartloader's text plus fenced cartoagent additions (--no-extensions: cartloader's text only). "
                    "The spatial additions (ROI shares, cell context, neighbours with the attractor baseline, "
                    "decoded markers) read one molecule extract of the context region: by default the whole Sample "
                    "when it holds at most --molecule-limit molecules, otherwise exit 3 asking for --context-region. "
                    "Outputs: <out>.evidence.json, <out>.names.json, <out>.evidence.tsv, <out>.schema.json, "
                    "<out>[.batchNN].prompt.md; <out>.attractors.tsv with the neighbours; "
                    "<out>.decoded.{pseudobulk,dechisq}.tsv with --decoded-markers; <out>.vetting.tsv with --vet; "
                    "<out>.samples.tsv in a Multi-sample dataset; <out>.reference.tsv with --reference; "
                    "<out>.columns.md documents the columns of every table, from the files' own headers. "
                    "--vet adds per-factor vetting checks (stability across models, empty slots, territory, "
                    "concentration, neighbours, class shares) as a fenced block in the prompt. In a Multi-sample "
                    "dataset each label also gets its within-Sample share per Sample and its scope across units "
                    "(none / unique / subset / shared). --reference projects the labels onto a local single-cell "
                    "reference.")
    add_dataset_args(p, roi=False, positional=True)
    add_output_args(p)
    p.add_argument("--layer", "-l", required=True,
                   help="Layer whose labels are annotated, e.g. t12-f48 (a factor model), xeniumranger or "
                        "xeniumranger-cell (cell clusters; both give the same evidence); see `cartoagent info`")
    g = p.add_argument_group("cartloader scheme")
    g.add_argument("--organism", help="e.g. human, mouse (default: runbook.yaml `organism` of the Alias, else the "
                                      "CartoStore index when it plainly says human or mouse; otherwise exit 3)")
    g.add_argument("--tissue", help="tissue context, e.g. 'kidney (IgA nephropathy)' (default: runbook.yaml `tissue` "
                                    "of the Alias; never guessed: exit 3 when missing)")
    g.add_argument("--sample-tissue", action="append", default=[], metavar="SAMPLE=TISSUE",
                   help="tissue context of one Sample of a Multi-sample dataset (default: runbook.yaml "
                        "`tissue` '<alias>/<sample>', else --tissue). Repeatable")
    g.add_argument("--single-sample", action="store_true",
                   help="annotate a Multi-sample dataset's model from its fit-level profiles only (no "
                        "distribution, found_in or markers_by_sample)")
    g.add_argument("--mode", choices=sorted(S.MODE_DESCRIPTIONS),
                   help="kind of label (default by model family: cell and square clusters cell_type, t{w}-f{n} and "
                        "external models either)")
    g.add_argument("--candidates", nargs="+", metavar="FILE|auto",
                   help="candidate label JSON file(s) in cartloader's format, or 'auto' for the cached list of each "
                        "tissue (made by `cartoagent annotate candidates`; exit 4 when one is missing)")
    g.add_argument("--closed", action="store_true", help="choose labels only from the candidate labels")
    g.add_argument("--top-n", type=int, default=10, help="top genes per ranking column [10]")
    g.add_argument("--primary-rank", default="Chi2", help="primary ranking column of the DE table [Chi2]")
    g.add_argument("--secondary-rank", default="FoldChange", help="secondary ranking column [FoldChange]")
    g.add_argument("--min-markers", "--min-marker-gene-count", dest="min_markers", type=int, default=5,
                   help="labels with fewer marker genes are not annotated (left Unresolved) [5]")
    g.add_argument("--no-specificity", action="store_true", help="leave out the per-gene specificity")
    g.add_argument("--no-sample-markers", action="store_true",
                   help="Multi-sample dataset: leave out the marker genes per Sample")
    g.add_argument("--batch-size", "--max-factors-per-call", dest="batch_size", type=int, default=0,
                   help="labels per prompt; 0 = all in one [0]. Each prompt lists the other labels for contrast, "
                        "as cartloader does")
    g.add_argument("--sample-source", choices=E.SAMPLE_SOURCES, default="auto",
                   help="per-Sample profiles of a Multi-sample dataset: 'pixel' the Catalog's per-Sample pseudobulk "
                        "(post, cartloader's input), 'pmtiles' the Layer's pseudobulk from each Sample's genes "
                        "PMTiles, 'fic' from each Sample's FICTURE2 output in a local Run directory, 'auto' pixel when "
                        "every Sample publishes it, else the molecule pseudobulk on the --source Route (with --source "
                        "auto: fic when every Sample has it, else pmtiles). Never mixed; fic or pmtiles here must not "
                        "contradict --source [auto]")
    S_.add_source_arg(p, "molecule Route of the spatial additions and of a Layer without published profiles: auto "
                         "(a Run directory's FICTURE2 output when it has the files, else the Catalog's PMTiles), "
                         "pmtiles (the Catalog route; reproduces the public numbers) or fic (exit 4 when unavailable). "
                         "The Route taken is in the provenance [auto]")
    p.add_argument("--refresh", action="store_true",
                   help="re-extract the cached inputs (PMTiles pseudobulks, the context region's molecules, the "
                        "hexagons of --vet) instead of reusing them")
    x = p.add_argument_group("cartoagent additions (agent mode; fenced in the prompt)")
    x.add_argument("--no-extensions", action="store_true",
                   help="write cartloader's prompt text only (no family note, gene panel or other additions, no "
                        "output instructions); the output path is then in the result's `next`")
    x.add_argument("--roi", "-r", dest="roi_groups", action="append", default=[], metavar="NAME=ROIS.geojson",
                   help="a named group of regions (CartoScope ROI GeoJSON; NAME defaults to the file stem): each "
                        "label's share of mass inside the group and its enrichment. Region names are hints for the "
                        "annotator, not labels. Repeatable")
    x.add_argument("--context-layers", metavar="L,L",
                   help="layers whose labels show where each label's molecules sit (cell context), shown by their "
                        "top 3 marker genes, never their names; 'none' for no cell context (default: '<cm>-cell' of "
                        "the cell model chosen with --cell-model, or of the Sample's only cell model; several cell "
                        "models and no --cell-model exit 3; for a cell layer, the default factor model)")
    x.add_argument("--context-region", choices=C.REGIONS[1:], default=None,
                   help="molecules the spatial additions read: 'sample' the whole Sample, 'rois' the union of the -r "
                        "regions, 'none' no ROI shares, cell context, neighbours or decoded markers (default: sample "
                        "when the Sample holds at most --molecule-limit molecules, otherwise exit 3 to ask)")
    x.add_argument("--molecule-limit", type=int, default=C.DEFAULTS["molecule_limit"],
                   help="largest whole-Sample extract taken without asking; a larger Sample exits 3 with the choices "
                        f"sample / rois / none (0 = no limit) [{C.DEFAULTS['molecule_limit']}]")
    x.add_argument("--neighbor-um", type=float, default=C.DEFAULTS["neighbor_um"],
                   help="side of the squares (um) for the spatial neighbours; 0 = no neighbours "
                        f"[{C.DEFAULTS['neighbor_um']:g}]")
    x.add_argument("--hotspot-frac", type=float, default=C.DEFAULTS["hotspot_frac"],
                   help="share of the squares that are a label's hotspots (its top squares by share) for the "
                        "hotspot neighbours; a display choice, not a gate (the earlier analysis used the top 1%% of "
                        "hexagons). Squares holding less than half the median labelled mass of a square are left out "
                        f"of the ranking, so sparse edge squares do not rank first [{C.DEFAULTS['hotspot_frac']:g}]")
    x.add_argument("--neighbours", "--neighbors", dest="neighbours", type=int, default=C.DEFAULTS["neighbours"],
                   help="neighbours listed per label, in the square and hotspot lists; the attractor baseline counts "
                        f"appearances in the hotspot lists [{C.DEFAULTS['neighbours']}]")
    x.add_argument("--decoded-markers", action="store_true",
                   help="t{w}-f{n} decode layers: also list the genes punkst de-chisq finds enriched in each label's "
                        "per-molecule decode of the context region (PMTiles pseudobulk) that are not already among "
                        "its marker genes")
    x.add_argument("--min-fc", type=float, default=C.DEFAULTS["min_fc"],
                   help=f"--decoded-markers: de-chisq fold change cutoff [{C.DEFAULTS['min_fc']:g}]")
    x.add_argument("--max-pval", type=float, default=C.DEFAULTS["max_pval"],
                   help=f"--decoded-markers: de-chisq p-value cutoff [{C.DEFAULTS['max_pval']:g}]")
    x.add_argument("--min-count", type=float, default=C.DEFAULTS["min_count"],
                   help=f"--decoded-markers: min count of the gene in the label [{C.DEFAULTS['min_count']:g}]")
    x.add_argument("--min-gene-total", type=float, default=C.DEFAULTS["min_gene_total"],
                   help=f"--decoded-markers: min total count of the gene [{C.DEFAULTS['min_gene_total']:g}]")
    v = p.add_argument_group("vetting (agent mode, --vet; fenced in the prompt, also <out>.vetting.tsv)")
    v.add_argument("--vet", action="store_true",
                   help="add the vetting evidence per factor: mass fraction, cross-model stability xk / xk_min, "
                        "eff_genes with an empty-slot flag, model territory (top 20 genes of P(gene|factor)), "
                        "conc_top1, hotspot neighbours with the attractor baseline (--hotspot-frac, --neighbours), "
                        "and with --focus / --partition the focus enrichment and class shares. Hexagon columns read "
                        "the model's hexagon Layer for the whole Sample, never a pixel decode")
    v.add_argument("--stability-models", default="auto", metavar="auto|none|M1,M2",
                   help="factor models xk compares with: 'auto' the Dataset's other t{w}-f{n} models fitted on the "
                        "same hexagon width, 'none', or a comma list of model ids. With no other model xk reads "
                        "'not measured', never low [auto]")
    v.add_argument("--xk-bands", default=None, metavar="STABLE,LOW",
                   help="descriptive bands for xk_min: stable >= STABLE, low < LOW, marginal between; shown, never "
                        "used as a gate. No default: the earlier analysis used 0.60,0.30, calibrated on one mouse pup model. Or "
                        "vetting.xk_stable_min / vetting.xk_low_max in --params (profiles name them "
                        "factor_xk.*: rename them). When xk is measured and no bands are given, the command exits 4")
    v.add_argument("--empty-slot-frac", type=float, default=None,
                   help="a factor is an empty slot when its eff_genes is at least this fraction of the genes in the "
                        "matrix. No default: the earlier analysis used 0.9 as a draft value on one mouse pup profile (relative "
                        "to the panel, never derived). Or vetting.empty_slot_frac in --params; with --vet and "
                        "neither, the command exits 4")
    v.add_argument("--focus", default=None, metavar="NAME=ROIS.geojson",
                   help="a focus region (ROI GeoJSON; NAME defaults to the file stem): each factor's mean posterior "
                        "in the hexagons whose centre lies inside over its mean elsewhere, and its hotspot neighbours "
                        "within the focus")
    v.add_argument("--focus-hotspot-frac", type=float, default=None,
                   help="share of the focus hexagons that are a factor's focus hotspots (or "
                        "vetting.focus_hotspot_frac in --params) [0.05: the earlier analysis's inherited display size]")
    v.add_argument("--partition", default=None, metavar="PARTITION.geojson",
                   help="class shares: the share of each factor's hexagon mass in each class, plus UNASSIGNED. A "
                        "`cartoagent domains partition` GeoJSON (domains grouped by class) or any ROI GeoJSON (each "
                        "named ROI one class); a hexagon inside several goes to the smallest. Listing: "
                        "vetting.class_share_top [5] classes above vetting.class_share_floor [0.005] in --params")
    parmod.add_params_arg(v)
    m = p.add_argument_group("multi-sample evidence (agent mode; a Multi-sample dataset only)")
    m.add_argument("--no-sample-shares", action="store_true",
                   help="leave out the per-Sample shares and the scope (and <out>.samples.tsv)")
    m.add_argument("--scope-unit", default=None, metavar="FIELD",
                   help="count the scope over the values of this Sample sheet field (e.g. donor, condition) instead "
                        "of over Samples: a label is unique when one value's Samples hold it, shared when every "
                        "value's do. The field must be given for every Sample (exit 3 lists the fields that are)")
    m.add_argument("--sample-sheet", default=None, metavar="TSV",
                   help="Sample sheet TSV (sample, fields..., basis) for --scope-unit, instead of runbook.yaml "
                        "`samples:` of the Dataset's Alias")
    r = p.add_argument_group("single-cell reference (agent mode, --reference; fenced in the prompt, also "
                             "<out>.reference.tsv)")
    r.add_argument("--reference", "--ref", dest="reference", default=None, metavar="REF.tsv",
                   help="project every label onto this local reference (gene x cell type TSV of counts or "
                        "normalised expression, not log): best and second type, margin, NNLS mixture, call, "
                        "disease-minus-normal hint for '<type> | normal' / '<type> | disease' columns. Same as "
                        "`cartoagent annotate reference`. The reference is a cohort, not this tissue's donors")
    R.add_options(r)
    p.set_defaults(func=run)


def _context_options(args):
    """The command's options as the extensions read them (ctx.options); the default region is 'auto'."""
    options = {k: v for k, v in vars(args).items() if k != "func"}
    options["context_region"] = args.context_region or "auto"
    return options


def _pairs(items, what):
    out = {}
    for it in items or []:
        k, sep, v = it.partition("=")
        if not sep or not k.strip() or not v.strip():
            raise UserFixableError(f"{what}: expected SAMPLE=TISSUE, got {it!r}")
        out[k.strip()] = v.strip()
    return out


def _next(evi):
    anns = [b["annotations"] for b in evi["batches"]]
    if not anns:
        return "no label has enough marker genes to annotate; lower --min-markers or check the Layer"
    prompts = ", ".join(b["prompt"] for b in evi["batches"])
    return (f"the annotator writes {', '.join(anns)} (the JSON object of {evi['out']}.schema.json), following "
            f"{prompts}; then run `{E.APPLY_COMMAND} {' '.join(anns)}`")


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    ds = open_from_args(args)
    ly = laymod.resolve(ds, args.layer)

    def open_sample(s):
        return open_from_args(args, sample=s)

    options = _context_options(args)
    if args.no_extensions and (args.roi_groups or args.decoded_markers or args.context_region or args.context_layers):
        log.warning("--no-extensions: the spatial options (-r, --context-*, --decoded-markers) are ignored")
    if not args.no_extensions:
        # the reference and the scope units are resolved before any input is read (exit 3 / 4 early)
        if args.reference:
            options["_reference_plan"] = R.plan(options)
        options["_scope_plan"] = SC.scope_plan(ds, options)
    elif args.reference or args.scope_unit:
        log.warning("--no-extensions: --reference and --scope-unit are ignored")
    vplan = None
    if args.vet and args.no_extensions:
        log.warning("--no-extensions: --vet is ignored")
    elif args.vet:
        # every vetting value and file is resolved before any input is read (exit 3 / 4 early)
        vplan = V.plan(ds, ly, E.layer_family(ds, ly), options)
    evi = E.build_evidence(
        ds, ly, out, organism=args.organism, tissue=args.tissue,
        sample_tissue=_pairs(args.sample_tissue, "--sample-tissue"), open_sample=open_sample,
        single_sample=args.single_sample, sample_source=args.sample_source, mode=args.mode,
        candidates=args.candidates, closed=args.closed, top_n=args.top_n, primary_rank=args.primary_rank,
        secondary_rank=args.secondary_rank, min_markers=args.min_markers, no_specificity=args.no_specificity,
        no_sample_markers=args.no_sample_markers, batch_size=args.batch_size, extensions=not args.no_extensions,
        options=options)
    if evi.get("dry_run"):
        # the extensions do not run in a dry run; their plan is checked here (exit 3 / 4 as in a real run) and the
        # molecule extraction is planned so its punkst / pmpoint commands are listed (nothing is read or written)
        context = None
        if not args.no_extensions:
            cplan = C.plan(ds, ly, evi["family"], options)
            context = C.describe_plan(cplan)
            if cplan["region"] != "none" and (cplan["groups"] or cplan["layers"] or cplan["neighbor_um"] > 0
                                              or cplan["decoded"]):
                C.load_context(ds, ly, cplan, source=args.source)
                evi["commands"] = tools.commands_run()
        evi["context"] = context
        if options.get("_reference_plan") is not None:
            evi["reference"] = R.describe(options["_reference_plan"])
        if options.get("_scope_plan") is not None:
            evi["sample_shares"] = {k: v for k, v in options["_scope_plan"].items()}
        if vplan is not None:
            evi["vetting"] = V.describe_plan(vplan)
            _plan_hexes(ds, ly, args.source)
            evi["commands"] = tools.commands_run()
        echo(f"dry run: {evi['layer']} ({evi['family']} family, mode {evi['mode']}); nothing written")
        if context and context["region"] != "none":
            echo(f"  spatial additions would read the molecules of the {context['region']} context region "
                 f"(context layers: {', '.join(context['context_layers']) or 'none'})")
        return evi
    evi["out"] = str(out)
    ctx_info = evi.get("context")
    batches = [{"prompt": b["prompt"], "annotations": b["annotations"], "factors": b["factors"]}
               for b in evi["batches"]]
    nxt = _next(evi)
    vet_info = evi.get("vetting")
    ref_info = evi.get("reference")
    share_info = evi.get("sample_shares")
    if tools.in_notebook_step():
        # A notebook step writes into tracked results: the files hold no folder of this machine, and no date
        # (it would change the file at every run; the Record has the time).
        evi.pop("created", None)
        evi["sources"] = tools.mask_machine_paths(evi["sources"], os.environ["CARTOAGENT_RECORD_ROOT"])
    paths = E.write_evidence(evi, out)
    outputs = [str(p) for p in paths] + [o for o in (ctx_info or {}).get("outputs", []) if o] + \
        [o for o in (vet_info or {}).get("outputs", []) if o] + \
        [o for o in (share_info or {}).get("outputs", []) if o] + [o for o in (ref_info or {}).get("outputs", []) if o]
    cols_md, undocumented = SC.write_columns_md(out)
    outputs.append(str(cols_md))
    if args.candidates == ["auto"] and evi.get("candidate_files"):
        # keep the cached lists used with the Runbook (names/candidates/, in the cache layout)
        from cartoagent.commands._annotate.candidates import copy_to_runbook
        try:
            used = json.loads(Path(evi["candidate_files"][0]).read_text(encoding="utf-8")).get("sources", [])
        except (OSError, ValueError):
            used = []
        outputs += copy_to_runbook(used, getattr(ds, "runbook_dir", None))
    n_usable = len(evi["usable"])
    route = _route(evi, ctx_info)
    prov = tools.write_provenance(
        out, kind="evidence",
        inputs={"dataset": S_.dataset_record(ds, route), "sample": ds.sample, "layer": ly.id, "route": route,
                "sources": evi["sources"], "candidates": evi["candidate_files"]},
        outputs=outputs,
        params=dict(evi["params"], mode=evi["mode"], mode_source=evi["mode_source"], closed=evi["closed"],
                    organism=evi["organism"], organism_source=evi["organism_source"], tissues=evi["tissues"],
                    context=_context_params(ctx_info), vetting=_vetting_params(vet_info),
                    reference=_reference_params(ref_info), sample_shares=_shares_params(share_info),
                    elapsed_s=round(time.time() - t0, 2)),
        notes={"prompt_source": evi["prompt_source"], "n_usable": n_usable, "family": evi["family"],
               "extensions": evi["ext_keys"], "undocumented_columns": undocumented, "next": nxt})
    samples = (f"{len(evi['samples'])} Samples ({', '.join(s['name'] for s in evi['samples'])}; "
               f"{evi['params']['sample_kind']} profiles)" if evi["samples"] else f"Sample {evi['sample']}")
    echo(f"{ds.name} {ly.id}: {evi['family']} family, mode {evi['mode']} ({evi['mode_source']}); "
         f"{evi['n_labels']} labels, {n_usable} with >= {args.min_markers} marker genes; {samples}; "
         f"{len(batches)} prompt(s){'' if not args.no_extensions else ' (cartloader text only)'}")
    if ctx_info and ctx_info["region"] != "none":
        echo(f"spatial additions ({', '.join(k for k in evi['ext_keys'] if k in SPATIAL_KEYS) or 'none'}) from the "
             f"{ctx_info['region']} context region ({ctx_info.get('n_molecules_read', 0)} molecules); context layers: "
             f"{', '.join(ctx_info['context_layers']) or 'none'}")
    if vet_info:
        hexes = vet_info.get("hexagons") or {}
        echo(f"vetting: xk against {', '.join(vet_info['stability_compared']) or 'no other model (not measured)'}; "
             f"{hexes.get('n', 0)} hexagons" + (f" ({hexes['note']})" if hexes.get("note") else ""))
    if share_info:
        sc = share_info.get("scopes") or {}
        unit = f"Sample sheet field {share_info['unit_field']}" if share_info.get("unit_field") else "Samples"
        echo(f"multi-sample: scope over {unit}: " + ", ".join(f"{k} {sc.get(k, 0)}" for k in SC.SCOPES))
    if ref_info:
        echo(f"reference {ref_info['name']}: {ref_info.get('n_types', '?')} types, {ref_info.get('n_genes', '?')} "
             f"shared genes. Caveat: {R.CAVEAT}")
    if undocumented:
        echo("columns with no description (listed as undocumented in the columns file): " +
             "; ".join(f"{t}: {', '.join(c)}" for t, c in undocumented.items()))
    for o in outputs + ([str(prov)] if prov else []):
        echo(f"  {o}")
    echo(f"next: {nxt}")
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "family": evi["family"], "mode": evi["mode"],
            "mode_source": evi["mode_source"], "n_labels": evi["n_labels"], "n_usable": n_usable,
            "organism": evi["organism"], "tissues": evi["tissues"], "extensions": not args.no_extensions,
            "batches": batches, "next": nxt, "outputs": outputs, "provenance": str(prov) if prov else None,
            "context": ctx_info, "ext_keys": evi["ext_keys"], "vetting": vet_info,
            "reference": _reference_params(ref_info), "sample_shares": _shares_params(share_info),
            "columns_doc": str(cols_md), "undocumented_columns": undocumented,
            "gates": (vet_info or {}).get("gates", []) + (ref_info or {}).get("gates", [])}


SPATIAL_KEYS = ("roi", "cell_context", "neighbours", "decoded_markers")


def _route(evi, ctx_info):
    """The molecule Route the evidence read (the context region's, else the per-Sample or no-profile pseudobulks'),
    or None when it read no molecules (published tables only)."""
    if ctx_info and ctx_info.get("route"):
        return ctx_info["route"]
    kinds = {v.get("source") for v in (evi["sources"].get("samples") or {}).values()} & {"pmtiles", "fic"}
    if len(kinds) == 1:
        return kinds.pop()
    es = evi["sources"].get("evidence_source") or ""
    if es:
        return "pmtiles" if "PMTiles pseudobulk" in es else "fic"
    return None


def _plan_hexes(ds, ly, source="auto"):
    """Dry run: list the hexagon export --vet would run on the command's Route (nothing is read or written; the
    fic Route reads the run's results.tsv.gz and exports nothing)."""
    from cartoagent import molecules as M
    if not ly.model:
        return
    try:
        route, _ = M._hex_route(ds, ly.model, source)
        ref = ds.hex_pmtiles(ly.model) if route == "pmtiles" else None
    except UserFixableError:
        ref = None
    if ref is not None:
        M.load_hexes(ds, model=ly.model, source="pmtiles")


def _vetting_params(info):
    """The vetting settings and gate values for the provenance (None without --vet)."""
    if not info:
        return None
    return {k: info.get(k) for k in ("stability_models", "stability_compared", "stability_skipped", "xk_bands",
                                     "empty_slot_frac", "focus", "partition", "partition_read", "hotspot_frac",
                                     "neighbours", "hexagons", "gates")}


def _reference_params(info):
    """The reference projection for the provenance and the result (None without --reference)."""
    if not info:
        return None
    return {k: v for k, v in info.items() if k != "gates"}


def _shares_params(info):
    """The multi-sample shares for the provenance and the result (None for a single Sample)."""
    if not info:
        return None
    return {k: info.get(k) for k in ("unit_field", "units", "sheet", "scopes", "outputs")}


def _context_params(info):
    """The spatial additions' settings for the provenance (None with --no-extensions)."""
    if not info:
        return None
    return {k: info.get(k) for k in ("region", "n_molecules", "n_molecules_read", "roi_groups", "context_layers",
                                     "neighbor_um", "hotspot_frac", "neighbours", "decoded_markers")}
