"""CLI parity guard: every command and subcommand keeps the options it is expected to have.

The expected options come from frozen tables, so a dropped option fails here instead of in a user's session:

- MINIAGENT_OPTIONS: the options of miniagent's CLI (`ma`, commit fb32def) that this port keeps, keyed by the
  cartoagent command that now carries them (`ma de pois` is `de samples`, `ma profile` is `profile axis`, and
  `--json` moved to the root parser). The options it did not keep are in MINIAGENT_NOT_PORTED with the reason
  (--remote under ADR 0001, plus a few renamed ones). The fic route came back with ADR 0010 as one option,
  `--source auto|pmtiles|fic`: MINIAGENT_CHOICES keeps miniagent's choice sets with its bin and tiled values
  named fic and its tsv value (extra-layer TSVs, deferred) dropped.
- PLAN_OPTIONS / PLAN_CHOICES / PLAN_COMMANDS: the options, choices and subcommands that the wave specs of this
  port named for cartoagent commands.
- BASELINE_OPTIONS: every option shown in `cartoagent <command> --help` on 2026-11-08, after the port and the fic
  route (ADR 0010). It catches an option dropped from a command that neither miniagent nor the plan covers.

An option or a command may be added freely (a new command is guarded once its row is in BASELINE_OPTIONS). To
drop or rename one on purpose, remove it from the table it is in (and say why in MINIAGENT_NOT_PORTED when it came
from miniagent). `python tests/test_cli_parity.py` prints a fresh
BASELINE_OPTIONS table from the live parser.

Options hidden from help (argparse.SUPPRESS) are not expected: the help text is the CLI reference.
"""

import argparse
import sys
import textwrap

import pytest

from cartoagent import cli

# miniagent options (commit fb32def) kept by the port, keyed by the cartoagent command that carries them.
MINIAGENT_OPTIONS = {
    '': '--dry-run --threads --verbose --version',
    'annotate apply': '--allow-errors --annotator --evidence --out --title',
    'annotate candidates': '--author --force --ingest --mode --organism --tissue',
    'annotate evidence': (
        '--batch-size --candidates --closed --context-layers --dataset --decoded-markers --layer '
        '--max-factors-per-call --max-pval --min-count --min-fc --min-gene-total '
        '--min-marker-gene-count --min-markers --mode --model --neighbor-um --no-extensions '
        '--no-sample-markers --no-specificity --organism --out --primary-rank --refresh --roi --sample '
        '--sample-source --sample-tissue --secondary-rank --single-sample --source --tissue --top-n'
    ),
    'colors match': (
        '--dataset --include-ref --layer-a --layer-b --min-score --out --ref-colors --reverse --roi '
        '--sample --score'
    ),
    'compare-models': (
        '--a --b --bbox --cell-mm --dataset --dpi --font-size --genes --label-mode --metric '
        '--min-join --min-similarity --models --no-plot --out --pvalue --roi --sample --spatial '
        '--top-genes --transform'
    ),
    'composition': (
        '--bbox --dataset --from-molecules --groups --hard --layers --model --out --refresh --roi --sample '
        '--source'
    ),
    'crosstab': (
        '--a --b --bbox --dataset --groups --hard --model --no-pvalue --out --refresh --roi --sample --source'
    ),
    'de cells': (
        '--cell-model --compare --dataset --fc-version --groups --groups-tsv --label --low-spec --methods '
        '--mex --min-cells-per-sample --min-count --min-pct --min-samples --norm --out --rscript '
        '--sens-count --sens-pct --seurat-rscript --spec-min-cells'
    ),
    'de datasets': (
        '--allow-remote-whole --contrast --dataset --grid-size --labels --layer --layers --max-pval '
        '--min-count --min-gene-total --min-prob --min-units --model --out --perm --roi --sample '
        '--samples --seed'
    ),
    'de region': (
        '--allow-remote-whole --dataset --grid-size --layer --layers --max-pval --min-count '
        '--min-gene-total --min-prob --min-units --model --out --perm --ref-label --roi --sample --seed'
    ),
    'de samples': (
        '--dataset --keep-untestable --labels --link --min-count --min-gene-total --min-units --model '
        '--out --sample --samples --se-method'
    ),
    'draw cells': (
        '--bbox --cell-model --colors --dataset --edge-width --edges --group-background --groups --grow '
        '--model --no-scalebar-label --opacity --orient --out --outline --outline-width --pad --refresh '
        '--roi --rotate-deg --sample --scale --scale-bar --scalebar --unlabeled'
    ),
    'draw factors': (
        '--bbox --channels --colors --dataset --fill-dim --fill-empty --fill-empty-islands '
        '--group-background --groups --island-smooth --layers --min-prob --model --no-scalebar-label '
        '--orient --others --out --outline --outline-width --pad --refresh --roi --rotate-deg --sample '
        '--scale --scale-bar --scalebar --source --top-only'
    ),
    'draw genes': (
        '--background-max --bbox --colors --dataset --density-background --density-quantile --fill-dim '
        '--fill-empty --genes --model --no-scalebar-label --orient --out --outline --outline-width --pad '
        '--refresh --roi --rotate-deg --sample --scale --scale-bar --scalebar --source'
    ),
    'draw hex': (
        '--bbox --colors --dataset --model --no-scalebar-label --orient --out --outline --outline-width '
        '--pad --radius --refresh --roi --rotate-deg --sample --scale --scale-bar --scalebar --soft'
    ),
    'draw molecules': (
        '--alpha-by-density --background-color --background-max --bbox --channels --cmap --colors '
        '--dataset --density --density-background --density-max --density-quantile --fill-dim '
        '--fill-empty --genes --jitter --layers --model --no-expand --no-scalebar-label --orient '
        '--others --out --outline --outline-width --pad --point-edge --point-um --refresh --roi '
        '--rotate-deg --sample --scale --scale-bar --scalebar --seed --source --unlabeled'
    ),
    'draw raster': (
        '--background --bbox --dataset --no-scalebar-label --orient --out --outline --outline-width '
        '--pad --raster --refresh --resample --roi --rotate-deg --sample --scale --scale-bar --scalebar '
        '--zoom'
    ),
    'extract': (
        '--background --bbox --cells --dataset --genes --gz --hex --layers --model --no-molecules --out '
        '--pad --raster --refresh --roi --sample --source --zoom'
    ),
    'groups draft': '--background --color --dataset --fallback --layers --model --no-k-match --out --rule --sample',
    'groups show': '--dataset --layers --model --out --sample',
    'info': '--dataset --factors --full --genes --model --sample --top',
    'markers': (
        '--compare --dataset --factors --labels --layer --layers --max-pval --min-count --min-factor-total '
        '--min-fc --min-gene-total --model --neighbors --out --pseudobulk --published --rank-by --refresh '
        '--rest --roi --sample --source --top'
    ),
    'plot composition': (
        '--colors --dataset --dpi --font-size --group-by --groups --keep --label-mode --layers '
        '--min-fraction --missing --out --rois --sample --segment-labels --title --top --width'
    ),
    'plot crosstab': (
        '--annot --cell-mm --colors --cols --dataset --dpi --font-size --groups --label-mode --layer-a '
        '--layer-b --min-cell --min-share --order --out --roi --row-share --rows --sample --title '
        '--top-cols --top-rows --value --vmax --width'
    ),
    'plot de': (
        '--cell-mm --colors --contrast --dataset --dpi --factors --fdr --font-size --genes --keep-low-n '
        '--label-mode --label-top --layer --max-factors --ncol --out --panel-mm --sample --style --title '
        '--top --vmax --width --ymax'
    ),
    'plot markers': (
        '--cell-mm --colors --dataset --dpi --factors --font-size --keep-low-n --label-mode --layer '
        '--no-transpose --orient --out --pseudobulk --sample --size --style --title --top --transpose '
        '--vmax --width'
    ),
    'plot panel': (
        '--background --colors --dataset --dpi --font-size --label-mode --legend --legend-merge '
        '--legend-ncol --legend-title --letters --ncol --orient --out --panel-mm --roi --rotate-deg '
        '--sample --scale-bar --scale-bar-color --title --titles --um-per-px --width'
    ),
    'plot profile': (
        '--breaks --colors --dataset --dpi --facet-height --font-size --heatmap --keep --label-mode '
        '--layers --min-count --others --out --sample --smooth --stacked --title --top --value --vmax '
        '--width --xlabel'
    ),
    'plot similarity': (
        '--annot --cell-mm --colors --cols --dataset --dpi --font-size --label-mode --min-col-value '
        '--no-box --order --out --rows --sample --title --value --vmax --vmin --width'
    ),
    'profile axis': (
        '--axis --axis-file --band --bbox --bin --catalog-id --dataset --depth-bin --depth-range '
        '--genes --hard --layers --mask --model --out --peak-min-count --refresh --roi --sample '
        '--source --weight --write-zones'
    ),
    'pseudobulk': (
        '--bbox --dataset --hard --layer --layers --min-count --model --out --pool --refresh --roi '
        '--sample --source --verify --write-punkst'
    ),
    'raster show': '--dataset --raster --sample',
    'report build': (
        '--base --history-dir --keep-going --max-image-mb --max-px --no-cdn --no-history --out '
        '--warn-mb'
    ),
    'report check': '--base --numbers --strict',
    'report init': '--force --out',
    'roi detect': (
        '--bbox --catalog-id --color --dataset --factors --grid --layer --layers --marker-genes '
        '--max-radius --min-density --min-frac --min-mass --min-radius --model --name --no-overview --out '
        '--pad --pick-min-share --sample --scale --shape --sigma'
    ),
    'roi make': '--buffer --catalog-id --circle --color --from --from-name --name --out --rect',
    'roi show': (
        '--bbox --colors --dataset --factors --layer --layers --model --orient --others --out --pad --roi '
        '--rotate-deg --sample --scale --title --zoom'
    ),
    'sankey': (
        '--band-color --bbox --bold-labels --colors --column-title-size --dataset --dpi --drop-unlabeled '
        '--font-size --footer-size --groups --hard --height --label-mode --layers --min-label --min-node '
        '--model --no-html --no-title --node-outline --order --out --pool --refresh --roi --sample --source '
        '--title --titles --width'
    ),
    'sc mex': '--cell-model --dataset --force --out --sample',
}

# miniagent options deliberately not ported: (miniagent command, option) -> reason.
REMOTE = "S3-only mode is now the only mode: Catalogs are read anonymously (ADR 0001)"
MINIAGENT_NOT_PORTED = {
    ('', '--datasets'): 'datasets.yaml registry replaced by Catalogs and Runbook Aliases',
    ('composition', '--remote'): REMOTE,
    ('crosstab', '--remote'): REMOTE,
    ('de datasets', '--remote'): REMOTE,
    ('de pois', '--hex'): ("now `de samples --method pois --source fic --hex-size N`: a Run directory's own "
                         "<s>.hex_<N> files are reused when N equals --hex-size (ADR 0010), else hexagon units "
                         "come from the Catalog"),
    ('de pois', '--nb'): 'now `de samples --method nb`',
    ('de region', '--remote'): REMOTE,
    ('draw cells', '--remote'): REMOTE,
    ('draw factors', '--remote'): REMOTE,
    ('draw genes', '--remote'): REMOTE,
    ('draw hex', '--remote'): REMOTE,
    ('draw molecules', '--remote'): REMOTE,
    ('draw raster', '--model'): 'a raster is named by --raster; draw raster reads no model',
    ('draw raster', '--remote'): REMOTE,
    ('extract', '--remote'): REMOTE,
    ('info', '--remote'): REMOTE,
    ('markers', '--remote'): REMOTE,
    ('profile', '--remote'): REMOTE,
    ('pseudobulk', '--remote'): REMOTE,
    ('raster show', '--remote'): REMOTE,
    ('report init', '--use-case'): 'replaced by Runbooks',
    ('sankey', '--remote'): REMOTE,
}

# miniagent choice sets that the cartoagent option must still accept. The fic route (ADR 0010) is one value, fic:
# miniagent's `bin` (a decode .bin; markers, annotate evidence, draw factors) and `tiled` (draw genes) are named
# fic, and draw factors' `tsv` (extra-layer TSVs) is dropped with extra_layers (deferred). Every molecule
# --source is narrowed to auto pmtiles fic (draw factors adds table).
MINIAGENT_CHOICES = {
    ('annotate candidates', '--mode'): 'cell_type either program',
    ('annotate evidence', '--mode'): 'cell_type either program',
    ('annotate evidence', '--sample-source'): 'auto fic pixel',
    ('annotate evidence', '--source'): 'auto fic pmtiles',
    ('colors match', '--score'): 'auto frac similarity spatial_frac',
    ('compare-models', '--label-mode'): 'K K:name name',
    ('compare-models', '--metric'): 'cosine pearson spearman',
    ('compare-models', '--transform'): 'clr enrich log none sqrt',
    ('composition', '--source'): 'auto fic pmtiles',
    ('crosstab', '--source'): 'auto fic pmtiles',
    ('de cells', '--fc-version'): '4 5',
    ('de cells', '--norm'): 'TMM none',
    ('de samples', '--link'): 'log log1p',
    ('de samples', '--se-method'): '1 2 3',
    ('draw factors', '--source'): 'auto fic pmtiles table',
    ('draw genes', '--source'): 'auto fic pmtiles',
    ('draw molecules', '--source'): 'auto fic pmtiles',
    ('draw raster', '--resample'): 'bicubic bilinear box lanczos nearest',
    ('extract', '--source'): 'auto fic pmtiles',
    ('markers', '--published'): 'model sample',
    ('markers', '--rank-by'): 'fc log10p',
    ('markers', '--source'): 'auto fic pmtiles',
    ('plot composition', '--group-by'): 'layer roi',
    ('plot composition', '--label-mode'): 'K K:name name',
    ('plot composition', '--segment-labels'): 'K name none',
    ('plot crosstab', '--annot'): 'auto no yes',
    ('plot crosstab', '--label-mode'): 'K K:name name',
    ('plot crosstab', '--order'): 'K cluster diagonal mass',
    ('plot crosstab', '--value'): 'frac_of_a frac_of_b log2oe',
    ('plot de', '--label-mode'): 'K K:name name',
    ('plot de', '--style'): 'both dot volcano',
    ('plot markers', '--label-mode'): 'K K:name name',
    ('plot markers', '--orient'): 'auto factors-rows genes-rows',
    ('plot markers', '--size'): 'count share',
    ('plot markers', '--style'): 'dot heatmap',
    ('plot panel', '--label-mode'): 'K K:name name',
    ('plot profile', '--label-mode'): 'K K:name name',
    ('plot profile', '--others'): 'drop sum',
    ('plot profile', '--value'): 'frac mass per1k',
    ('plot similarity', '--annot'): 'auto no yes',
    ('plot similarity', '--label-mode'): 'K K:name name',
    ('plot similarity', '--order'): 'K matched',
    ('plot similarity', '--value'): 'similarity spatial_frac_of_a spatial_frac_of_b spatial_log2oe',
    ('profile axis', '--source'): 'auto fic pmtiles',
    ('profile axis', '--weight'): 'posterior top',
    ('pseudobulk', '--source'): 'auto fic pmtiles',
    ('roi detect', '--shape'): 'blob circle',
    ('sankey', '--band-color'): 'grey source target',
    ('sankey', '--label-mode'): 'K K:name name',
    ('sankey', '--order'): 'auto barycenter groups mass',
    ('sankey', '--source'): 'auto fic pmtiles',
}

# options the wave specs of this port named for cartoagent commands.
PLAN_OPTIONS = {
    '': '--dry-run --threads',
    'align apply': '--roi',
    'align search': '--angles --channels --fixed --groups --mirror --moving --refine --um-per-px',
    'annotate apply': '--allow-errors --annotator --evidence --names-out --title',
    'annotate call': (
        '--allow-extensions --effort --max-output-tokens --model-name --no-fallbacks --no-reuse '
        '--report-only'
    ),
    'annotate candidates': '--api --author --effort --force --ingest --mode --model-name --organism --tissue',
    'annotate combine': '--label --pass',
    'annotate evidence': (
        '--batch-size --candidates --closed --min-markers --mode --no-extensions '
        '--no-sample-markers --no-specificity --organism --primary-rank --sample-source '
        '--sample-tissue --secondary-rank --single-sample --tissue --top-n --vet'
    ),
    'annotate gate check': '--anatomy --ref',
    'annotate gate run': '--adjacency --anatomy --pass --persist --ref',
    'annotate ingest': '--audit --from --store',
    'annotate packets': '--kinds --pass --proposals --ref --regions --round --top',
    'annotate reference': '--name --reference',
    'annotate round': '--round',
    'annotate run': '--api --organism --tissue',
    'annotate status': '--ref --verdicts',
    'annotate stop': '--budget --fail-if-continue',
    'annotate subfactorize': '--k-child --prep --seeds',
    'annotate verify': '--annotator --batch --model',
    'annotate view build': '--cartoscope-url --evidence --maps --probes --verdicts',
    'annotate view serve': '--port',
    'cartoscope script alias-upload': '--aliases --allow-draft --bookmark --layers',
    'composition': '--gene-sets --seg-metrics --top-factors --with-genes',
    'crosstab': '--a --b --pool-samples --samples',
    'da samples': '--blocks --covariate --group-by --order --pair-by --replicates-by --sample-sheet',
    'datasets search': '--collection --platform',
    'de cells': (
        '--compare --fc-version --groups --groups-tsv --methods --mex --min-cells-per-sample --min-count '
        '--min-pct --rscript --seurat-rscript'
    ),
    'de genes': '--background --block-um --min-total --test',
    'de samples': '--method',
    'domains compose': '--base-cut --expand --expand-all --max-kb --tree',
    'domains partition': (
        '--alpha --cos-cut --labels --link-factor --min-area-um2 --min-hex --model --params '
        '--smooth'
    ),
    'domains subfloor': '--factors --floor --prep',
    'domains tree': '--cut --labels',
    'draw cells': '--rigid',
    'draw factors': '--rigid',
    'draw genes': '--rigid',
    'draw hex': '--heat --rigid --sample --vmax',
    'draw molecules': '--density --jitter --rigid',
    'draw raster': '--raster --rigid',
    'extract': '--cells',
    'figures assemble': '--manifest',
    'figures build': '--manifest',
    'figures check': '--manifest',
    'figures label': '--manifest',
    'figures legends': '--manifest',
    'figures record': '--manifest',
    'figures status': '--manifest',
    'fit lda': '--features --k --seeds',
    'fit prep': '--model',
    'fit sbatch': '--params',
    'fit transform': '--model',
    'genes count': '--collection',
    'genes enrich': '--background --mask-gene --quantile --reference --top --zoom',
    'genes score': '--bin',
    'genesets ora': '--background --score-col --sets --top',
    'hosts': '--genes --group --sample --top',
    'info': '--box --check-genes-all',
    'marker-ceiling': '--bins --cell-model --gene-sets --layer',
    'models qc': (
        '--artefact --cells --min-gain --models --noise-max-share --quick --sample --seed-groups '
        '--twin-max-share'
    ),
    'names merge': '--labels --pass',
    'names release': '--allow-open --budget --version',
    'params init': '--from',
    'params show': '--module',
    'plot ceiling': '--unit',
    'plot crosstab': '--style',
    'plot dotplot': '--block --cell-mm --colors --genes --genes-tsv --groups --label-mode --names --rows --vlim',
    'plot marker-shares': '--colors --dots --groups --label-mode --layers --match',
    'plot panel': '--connectors --overview --overview-box --overview-mm --overview-scale-bar --same-scale',
    'plot presence': '--enrich --pair',
    'plot profile': '--breaks --groups --heatmap --label-mode --others --smooth --stacked --top --value',
    'plot verdicts': '--vs',
    'profile axis': '--axis --axis-file --band --bin --depth-bin --depth-range --mask --weight --write-zones',
    'profile axis-options': '--factors --links --min-points --model --sections',
    'profile axis-pick': '--chains --link --section',
    'profile band': '--center --depth --theta',
    'profile distance': '--all-genes --bands --null --sample --structure-factors --structure-genes --units',
    'profile meta': '--donor-field --sample-sheet',
    'pseudobulk': '--long',
    'qc artefact': '--controls --grid-um --off-roi --proliferation --query --reference --roi --smooth-um',
    'qc nuclear': '--anchor --contrast --genes --raster --shift-step-um --shift-um',
    'raster register': '--bbox --min-corr --raster --window',
    'roi concordance': '--anchors --min-cover --regions --rename',
    'roi detect': '--min-tissue --sample --shape --size --step-um --target --top --within-factors',
    'roi export': '--asks --limitations',
    'roi from-bookmark': '--title-prefix --titles',
    'roi from-cells': (
        '--bbox --boundaries --cell-model --color --exclude --exclude-distance --factors --max-rois '
        '--prefix'
    ),
    'roi from-hex': (
        '--bbox --factors --label-col --labels --min-hex --min-prob --model --prefix --sections-col '
        '--simplify'
    ),
    'roi make': '--from --from-name --name --ring --within-factors --within-layer',
    'roi pack': '--catalog-id --color-by --js --target-kb',
    'roi review build': '--boundaries --colors --geojson --group --order --select --sheet-cols --stage-js',
    'roi review merge': '--cells --id-col --sheet',
    'roi show': '--highlight --highlight-colors',
    'samples profile': '--markers --top',
    'sc mex': '--allow-remote-whole --bin-um --cell-model --force --min-tx --samples --whole',
    'sections catalog': '--mapping --sections',
    'sections detect': '--min-count --min-count-auto --params --source --um-per-bin',
    'sections pin': '--fixture --groups',
    'tissue-domains figures': '--max-zooms --orient --zoom-mm',
    'tissue-domains init': '--k --model --params --seeds',
}

PLAN_CHOICES = {
    ("de samples", "--method"): "pixel pois nb",
    ("roi detect", "--shape"): "circle blob window",
    ("plot crosstab", "--style"): "heatmap dot",
}

# The command groups and subcommands the port plan adds ("/" joins the words of one command).
PLAN_COMMANDS = """
annotate/candidates annotate/evidence annotate/apply annotate/call annotate/run annotate/verify annotate/ingest
annotate/view annotate/view/build annotate/view/serve annotate/reference annotate/markers-ref annotate/packets
annotate/gate annotate/gate/check annotate/gate/run annotate/status annotate/round annotate/stop annotate/combine
annotate/subfactorize
names/show names/approve names/reject names/check names/export names/merge names/release
sc/mex de/cells de/genes de/samples de/region da/samples samples/profile hosts
genes/count genes/score genes/enrich genesets/ora genesets/fetch models/qc
profile/axis profile/distance profile/band profile/meta profile/axis-options profile/axis-pick
align/search align/apply params/show params/init
roi/from-cells roi/from-hex roi/pack roi/concordance roi/review/build roi/review/merge roi/export roi/from-bookmark
sections/detect sections/pin sections/catalog
domains/partition domains/tree domains/compose domains/subfloor
fit/prep fit/lda fit/transform fit/sbatch
tissue-domains/init tissue-domains/dry-run tissue-domains/run tissue-domains/status tissue-domains/figures
qc/nuclear qc/artefact
cartoscope/url cartoscope/stage cartoscope/script cartoscope/serve
figures/status figures/check figures/build figures/assemble figures/legends
marker-ceiling raster/register
plot/dotplot plot/marker-shares plot/ceiling plot/profile plot/verdicts plot/presence plot/da
"""

# every option shown in --help on 2026-11-08, after the fic route (ADR 0010) (regenerate: python tests/test_cli_parity.py).
BASELINE_OPTIONS = {
    '': '--dry-run --json --no-pages --threads --verbose --version',
    'agents': '',
    'agents check': '',
    'agents figures': '--markdown',
    'agents skills': '',
    'align': '',
    'align apply': '--catalog-id --inverse --out --roi',
    'align search': (
        '--angles --channels --fixed --groups --layer --mirror --moving --moving-layer --no-scale-check '
        '--out --refine --refine-angles --runbook --smooth-px --source --tissue-frac --um-per-px'
    ),
    'annotate': '',
    'annotate apply': '--allow-errors --annotator --evidence --names-out --out --runbook --title',
    'annotate call': (
        '--allow-extensions --effort --max-output-tokens --model-name --no-fallbacks --no-reuse '
        '--report-only --threads'
    ),
    'annotate candidates': (
        '--api --author --effort --force --ingest --max-output-tokens --mode --model-name '
        '--no-fallbacks --organism --out --threads --tissue'
    ),
    'annotate combine': '--by --dry-run --k --label --lineage --min-share --note --pass --regions',
    'annotate evidence': (
        '--batch-size --candidates --cell-model --closed --context-layers --context-region '
        '--dataset --decoded-markers --draft-names --empty-slot-frac --focus --focus-hotspot-frac '
        '--hotspot-frac --layer --max-factors-per-call --max-pval --min-count --min-fc '
        '--min-gene-total --min-genes --min-margin --min-marker-gene-count --min-markers '
        '--min-nuclei --min-r --min-weight --mode --model --molecule-limit --names --neighbor-um '
        '--neighbors --neighbours --no-call --no-extensions --no-sample-markers --no-sample-shares '
        '--no-specificity --organism --out --params --partition --primary-rank --ref --ref-name '
        '--reference --reference-name --refresh --roi --runbook --sample --sample-sheet '
        '--sample-source --sample-tissue --scope-unit --secondary-rank --single-sample --source '
        '--stability-models --tissue --top-n --vet --xk-bands'
    ),
    'annotate gate': '',
    'annotate gate check': '--anatomy --ref --regions --sections',
    'annotate gate run': (
        '--adjacency --anatomy --by --dry-run --out --params --pass --persist --ref --regions '
        '--sections --touch-um'
    ),
    'annotate ingest': (
        '--audit --by --dataset --draft-names --from --layer --names --out --runbook --sample '
        '--store'
    ),
    'annotate markers-ref': '',
    'annotate markers-ref check': '--dataset --model --runbook --sample --universe',
    'annotate packets': (
        '--by --dataset --genes --independent --kinds --out --packets --params --pass --proposals '
        '--ref --regions --round --runbook --sample --stage --top --verdicts'
    ),
    'annotate reference': (
        '--block --blocks --cell-model --cell-type-col --census --collection --dataset '
        '--draft-names --genes --layer --min-genes --min-margin --min-nuclei --min-r --min-weight '
        '--model --name --names --no-call --organism --out --params --ref --reference --runbook '
        '--sample --seed --split --title'
    ),
    'annotate round': '--lineage --round',
    'annotate run': (
        '--allow-errors --api --batch-size --candidates --cell-model --closed --dataset --draft-names '
        '--effort --layer --max-factors-per-call --max-output-tokens --min-marker-gene-count '
        '--min-markers --mode --model --model-name --names --names-out --no-fallbacks --no-reuse '
        '--no-sample-markers --no-specificity --organism --out --primary-rank --report-only --runbook '
        '--sample --sample-source --sample-tissue --secondary-rank --single-sample --threads --tissue '
        '--title --top-n'
    ),
    'annotate status': '--dataset --genes --lineage --out --packets --params --ref --runbook --sample --verdicts',
    'annotate stop': '--budget --fail-if-continue',
    'annotate subfactorize': (
        '--cos-min --dataset --dry-run --features --k-child --lineage --min-count-train '
        '--min-epochs --min-rows --min-share --minibatch-size --missing-max --model --n-epochs '
        '--no-reproducible-init --note --out --params --prep --regions --runbook --sample '
        '--seeds --seeds-min --spec-share-min --top-genes --unit-epochs'
    ),
    'annotate verify': (
        '--annotator --batch --effort --inherited --max-output-tokens --merge --model --model-name '
        '--no-anchor --no-fallbacks --no-reuse --threads --verifier'
    ),
    'annotate view': '',
    'annotate view build': (
        '--allu-order --cartoscope-url --evidence --maps --max-embed-mb --out --packets --probes '
        '--regions --verdicts'
    ),
    'annotate view handoff': '--layer --region',
    'annotate view handoff-done': '--bookmark --id',
    'annotate view serve': '--host --port',
    'bookmark': '',
    'bookmark check': '--colors --dataset --draft-names --names --report --rois --runbook --settings --tol-um',
    'bookmark read': '--out',
    'bookmark script': '',
    'bookmark script download': '--description --name --save-as --title',
    'bookmark script upload': '--name --site',
    'bookmark write': '--colors --dataset --draft-names --names --out --runbook --site',
    'cartoscope': '',
    'cartoscope script': '',
    'cartoscope script alias-upload': (
        '--aliases --allow-draft --bookmark --check-only --dataset --host --layers '
        '--model --out --roi-count --runbook --sample'
    ),
    'cartoscope script review-session': (
        '--dataset --first-roi --gene-radius --genes-over --host --layers-under '
        '--out --roi-opacity --rois --runbook --sample --zoom'
    ),
    'cartoscope script save-bookmark': '--description --out --public --rois --title',
    'cartoscope serve': '--port',
    'cartoscope stage': '--color --dataset --group --name --out --playwright --roi --runbook --sample --zoom',
    'cartoscope url': '--bookmark --dataset --host --runbook --sample',
    'coexp': (
        '--bbox --boot --contacts-table --dataset --draft-names --engine --expect --factors --hard --layer '
        '--min-ci-windows --min-e --min-o --min-points --min-window-area --min-window-tokens --min-windows '
        '--model --names --no-self --out --pixel-um --radii --refresh --report-min-share --roi --runbook '
        '--sample --seed --self --self-null --soft --source --window-um --windows-table'
    ),
    'coexp calls': (
        '--focus --min-log2-fold --min-share --min-testable --min-windows --out --radius '
        '--replication-share --ring'
    ),
    'coloc': (
        '--bbox --boot --contacts-table --dataset --draft-names --engine --expect --factors --hard --layer '
        '--min-ci-windows --min-e --min-o --min-points --min-window-area --min-window-tokens --min-windows '
        '--model --names --no-self --out --pixel-um --radii --refresh --report-min-share --roi --runbook '
        '--sample --seed --self --self-null --soft --source --window-um --windows-table'
    ),
    'coloc calls': (
        '--focus --min-log2-fold --min-share --min-testable --min-windows --out --radius '
        '--replication-share --ring'
    ),
    'colors': '',
    'colors export': '--cell-model --dataset --draft-names --layers --model --names --out --runbook --sample',
    'colors match': (
        '--dataset --include-ref --layer-a --layer-b --min-score --out --ref-colors --reverse --roi '
        '--runbook --sample --score'
    ),
    'compare-models': (
        '--a --b --bbox --cell-mm --dataset --dpi --font-size --genes --label-mode --metric '
        '--min-join --min-similarity --models --no-plot --out --pvalue --roi --runbook --sample '
        '--source --spatial --top-genes --transform'
    ),
    'composition': (
        '--bbox --by --cell-model --count-overlaps --dataset --draft-names --exclude-labels '
        '--from-molecules --gene-set --gene-sets --genes --groups --hard --layers --list-min --mask '
        '--mask-not --model --names --out --per --pool --pool-samples --refresh --roi --runbook --sample '
        '--sample-fields --sample-sheet --samples --seg-metrics --soft --source --top-factors '
        '--with-genes --within'
    ),
    'crosstab': (
        '--a --b --bbox --by --cell-model --count-overlaps --dataset --draft-names --genes --groups --hard '
        '--mask --mask-not --model --names --no-pvalue --out --pool --pool-samples --refresh --roi '
        '--runbook --sample --sample-fields --sample-sheet --samples --source --top'
    ),
    'da': '',
    'da samples': (
        '--block-min-hex --blocks --composition --composition-roi --covariate --covariate-r --dataset '
        '--descriptive --draft-names --group-by --icc-min --icc-p --icc-perm --layer --min-fold '
        '--min-log2fc --min-share --model --n-perm --names --order --out --pair-by --params --q-max '
        '--replicate-min-pct --replicates-by --runbook --sample-sheet --section-fold --seed --source'
    ),
    'datasets': '',
    'datasets collections': '--multisample --no-multisample --refresh',
    'datasets search': (
        '--collection --disease --limit --multisample --no-multisample --organism --platform '
        '--refresh --tissue'
    ),
    'datasets show': '--refresh',
    'de': '',
    'de cells': (
        '--cell-model --compare --dataset --draft-names --factors --fc-version --groups --groups-tsv '
        '--label --low-spec --methods --mex --min-cells-per-sample --min-count --min-pct --min-samples '
        '--model --names --norm --out --params --rscript --runbook --sample --sens-count --sens-pct '
        '--seurat-rscript --spec-min-cells'
    ),
    'de datasets': (
        '--allow-remote-whole --cell-model --contrast --dataset --draft-names --grid-size --hex-size '
        '--keep-untestable --labels --layer --layers --link --max-pval --method --min-count '
        '--min-gene-total --min-prob --min-units --min-units-per-feature --model --names --out --perm '
        '--roi --runbook --sample --samples --se-method --seed --source'
    ),
    'de genes': (
        '--background --bg-box-um --bg-boxes --bg-label --block-um --dataset --draft-names '
        '--keep-control-probes --min-total --names --out --roi --runbook --sample --seed --source --test'
    ),
    'de region': (
        '--allow-remote-whole --cell-model --dataset --draft-names --grid-size --layer --layers --max-pval '
        '--min-count --min-gene-total --min-prob --min-units --model --names --out --perm --ref-label '
        '--roi --runbook --sample --seed --source'
    ),
    'de samples': (
        '--allow-remote-whole --cell-model --contrast --dataset --draft-names --grid-size --hex-size '
        '--keep-untestable --labels --layer --layers --link --max-pval --method --min-count '
        '--min-gene-total --min-prob --min-units --min-units-per-feature --model --names --out --perm '
        '--roi --runbook --sample --samples --se-method --seed --source'
    ),
    'doctor': '--offline --strict',
    'domains': '',
    'domains compose': '--base-cut --expand --expand-all --max-kb --out --roi --tree',
    'domains partition': (
        '--alpha --catalog-id --cell-model --cos-cut --dataset --draft-names --labels '
        '--link-factor --min-area-um2 --min-hex --model --names --orient --out --params --roi '
        '--rotate-deg --rotate-smooth --runbook --sample --smooth --source'
    ),
    'domains subfloor': '--factors --floor --out --prep --top',
    'domains tree': '--cut --group-cut --labels --out --params --supergroups',
    'draw': '',
    'draw cells': (
        '--bbox --caption-file --caption-hide --caption-text --cell-model --colors --dataset '
        '--draft-names --dump-spec --edge-width --edges --group-background --groups --grow --hide-text '
        '--list-caption --list-caption-fields --list-texts --mask-roi --model --names --no-scalebar-label '
        '--opacity --orient --out --outline --outline-width --pad --print-width-mm --refresh --rigid '
        '--roi --rotate-deg --rotate-smooth --runbook --sample --scale --scale-bar --scale-bar-pt '
        '--scalebar --scalebar-pt --set --spec --text --unlabeled'
    ),
    'draw factors': (
        '--bbox --caption-file --caption-hide --caption-text --cell-model --channels --colors --dataset '
        '--draft-names --dump-spec --fill-dim --fill-empty --fill-empty-islands --fill-empty-um --gamma '
        '--group-background --groups --grow --grow-min --grow-order --hide-text --island-smooth '
        '--layers --list-caption --list-caption-fields --list-texts --mask-roi --min-prob --model '
        '--molecules --names --no-scalebar-label --orient --others --others-as-background --out '
        '--outline --outline-width --pad --pixel-mode --print-width-mm --refresh --rigid --roi '
        '--rotate-deg --rotate-smooth --runbook --sample --scale --scale-bar --scale-bar-pt --scalebar '
        '--scalebar-pt --set --source --spec --stretch --stretch-quantile --stretch-target --text '
        '--top-only'
    ),
    'draw genes': (
        '--background-max --bbox --caption-file --caption-hide --caption-text --cell-model --colors '
        '--dataset --density-background --density-quantile --draft-names --dump-spec --fill-dim '
        '--fill-empty --fill-empty-um --genes --hide-text --list-caption --list-caption-fields '
        '--list-texts --mask-roi --model --molecules --names --no-scalebar-label --orient --out --outline '
        '--outline-width --pad --print-width-mm --refresh --rigid --roi --rotate-deg --rotate-smooth '
        '--runbook --sample --scale --scale-bar --scale-bar-pt --scalebar --scalebar-pt --set --source '
        '--spec --text'
    ),
    'draw hex': (
        '--bbox --caption-file --caption-hide --caption-text --cell-model --colors --dataset --draft-names '
        '--dump-spec --gamma --heat --hide-text --list-caption --list-caption-fields --list-texts '
        '--mask-roi --model --names --no-scalebar-label --orient --out --outline --outline-width --pad '
        '--print-width-mm --radius --refresh --rigid --roi --rotate-deg --rotate-smooth --runbook --sample '
        '--scale --scale-bar --scale-bar-pt --scalebar --scalebar-pt --set --soft --source --spec --stretch '
        '--stretch-quantile --stretch-target --text --vmax'
    ),
    'draw molecules': (
        '--alpha-by-density --background-color --background-max --bbox --caption-file --caption-hide '
        '--caption-text --cell-model --channels --cmap --colors --dataset --density '
        '--density-background --density-max --density-quantile --draft-names --dump-spec --fill-dim '
        '--fill-empty --fill-empty-um --genes --hide-text --jitter --layers --list-caption '
        '--list-caption-fields --list-texts --mask-roi --model --molecules --names --no-expand '
        '--no-scalebar-label --orient --others --out --outline --outline-width --pad --point-edge '
        '--point-um --print-width-mm --refresh --rigid --roi --rotate-deg --rotate-smooth --runbook '
        '--sample --scale --scale-bar --scale-bar-pt --scalebar --scalebar-pt --seed --set --source '
        '--spec --text --unlabeled'
    ),
    'draw overlay': (
        '--auto --bbox --caption-file --caption-hide --caption-text --dataset --dump-spec --from '
        '--height --hide-text --layer --list-caption --list-caption-fields --list-texts --no-scalebar --out '
        '--pad --roi --runbook --sample --scale --scale-bar --scalebar --set --spec --text --width'
    ),
    'draw raster': (
        '--background --bbox --caption-file --caption-hide --caption-text --dataset --draft-names '
        '--dump-spec --hide-text --list-caption --list-caption-fields --list-texts --mask-roi --names '
        '--no-scalebar-label --orient --out --outline --outline-width --pad --print-width-mm --raster '
        '--refresh --resample --rigid --roi --rotate-deg --rotate-smooth --runbook --sample --scale '
        '--scale-bar --scale-bar-pt --scalebar --scalebar-pt --set --spec --text --zoom'
    ),
    'explained': (
        '--contrast --dataset --genes --group-by --layer --min-molecules --out --params --profiles '
        '--pseudocount --runbook --sample-sheet --samples --totals'
    ),
    'extract': (
        '--background --bbox --cell-model --cells --dataset --draft-names --extra-columns --genes --gz --hex '
        '--layers --model --names --no-molecules --out --pad --raster --refresh --roi --runbook --sample '
        '--source --zoom'
    ),
    'figures': '',
    'figures accept': '--manifest --runbook',
    'figures add': '--figure --item --manifest --max-data-mb --name --runbook',
    'figures assemble': '--manifest --out --proof --proof-dpi --runbook --scheme-all',
    'figures build': '--force --manifest --runbook --stale',
    'figures check': '--manifest --runbook --use',
    'figures collect': '--flat --manifest --out --runbook',
    'figures compose': (
        '--background --caption-file --caption-hide --caption-text --dpi --dump-spec --format '
        '--gap-mm --hide-text --letter-place --letter-pt --letters --list-caption '
        '--list-caption-fields --list-texts --margin-mm --max-height-mm --out --page-size '
        '--panel-size --pdf --pdf-compression --row --row-gap-mm --set --spec --stack-gap-mm --tag '
        '--tag-style --text --trim --trim-margin-mm --width-mm'
    ),
    'figures items': '--manifest --runbook',
    'figures label': '--manifest --runbook',
    'figures legends': '--manifest --out --runbook',
    'figures record': '--manifest --runbook',
    'figures refresh': '--manifest --runbook',
    'figures remove': '--manifest --runbook',
    'figures rename': '--manifest --runbook',
    'figures review': '--items --manifest --open --reference --runbook',
    'figures status': '--manifest --runbook --write',
    'figures verify': '--from-source --keep --manifest --recompute --runbook',
    'fit': '',
    'fit lda': (
        '--exclude-feature-regex --features --k --min-count-per-feature --min-count-train --min-epochs '
        '--minibatch-size --n-epochs --no-reproducible-init --params --refresh --seeds --sort-topics '
        '--unit-epochs'
    ),
    'fit prep': (
        '--allow-remote-whole --cell-model --dataset --draft-names --model --names --out --refresh --roi '
        '--runbook --sample --seed --source'
    ),
    'fit sbatch': '--out --params --template',
    'fit transform': '--model --model-file --out-name --overwrite',
    'genes': '',
    'genes count': '--collection --genes --organism --out --platform --runbook --sample --tissue',
    'genes enrich': (
        '--background --bbox --bin --dataset --draft-names --genes --mask-gene --min-reference '
        '--min-roi --names --out --params --quantile --reference --reference-sample --refresh --roi '
        '--runbook --sample --top --zoom'
    ),
    'genes score': '--bin --genes --out --params --refresh --runbook --sample --zoom',
    'genesets': '',
    'genesets fetch': '--base-url --collections --out --refresh --release --species',
    'genesets ora': (
        '--background --direction --exclude --gene-col --ignore-case --max-size --min-overlap '
        '--min-size --out --score-col --sets --threshold --top --top-sets'
    ),
    'groups': '',
    'groups draft': (
        '--background --cell-model --color --dataset --draft-names --fallback --layers --model --names '
        '--no-k-match --out --rule --runbook --sample'
    ),
    'groups show': '--cell-model --dataset --draft-names --layers --model --names --out --runbook --sample',
    'hosts': (
        '--cell-model --dataset --draft-names --factors --genes --group --high --layer --model --names --out '
        '--params --refresh --roi --runbook --sample --source --top'
    ),
    'info': (
        '--box --cell-model --check-genes-all --dataset --draft-names --factors --full --genes --model --names '
        '--refresh --runbook --sample --top'
    ),
    'marker-ceiling': (
        '--bbox --bins --cell-model --dataset --draft-names --gene-sets --groups --layer --model '
        '--names --no-cells --out --refresh --roi --runbook --sample'
    ),
    'markers': (
        '--allow-remote-whole --cell-model --compare --dataset --draft-names --factors --labels --layer '
        '--layers --max-pval --min-count --min-factor-total --min-fc --min-gene-total --model --names '
        '--neighbors --out --pseudobulk --published --rank-by --refresh --rest --roi --runbook --sample '
        '--source --top'
    ),
    'models': '',
    'models qc': (
        '--art-share --artefact --bbox --cells --controls --dataset --distinct-max --draft-names '
        '--fine-coh-tol --fine-stab-tol --gate-k-rule --low-coh-tol --low-stab-tol --max-ghost --max-lost '
        '--min-cells --min-coverage --min-gain --models --names --noise-max-share --out --params --quick '
        '--roi --runbook --sample --seed-groups --source --twin-max-share'
    ),
    'names': '',
    'names approve': '--all --by --k --no-store --note',
    'names check': '--location --no-coverage --runbook',
    'names export': '--draft --format --out',
    'names merge': '--by --independent --labels --no-build-check --pass',
    'names reject': '--by --k --note',
    'names release': (
        '--allow-open --budget --dataset --genes --lineage --out --packets --params --persist --ref '
        '--regions --runbook --sample --verdicts --version'
    ),
    'names show': '--cell-model --dataset --draft-names --layer --model --names --runbook --sample',
    'notebook': '',
    'notebook backup': '--label --list --reason --restore --runbook',
    'notebook graph': '--format --out --runbook',
    'notebook made-by': '--runbook',
    'notebook new': '--common --item --report --runbook --title',
    'notebook open': '--no-browser --runbook',
    'notebook run': '--all --cells --keep-going --no-save --out-of-date --runbook --threads --timeout',
    'notebook show': '--cells --outputs --runbook',
    'notebook status': '--files --runbook --strict',
    'params': '',
    'params init': '--force --from --module --out',
    'params show': '--module',
    'plot': '',
    'plot ceiling': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --hide-text --label-mode --layer-label --list-caption '
        '--list-caption-fields --list-texts --max-members --name-genes --names --out --page --runbook '
        '--sample --set --spec --text --title --trim --trim-margin-mm --unit --width'
    ),
    'plot coexp': (
        '--caption --caption-file --caption-hide --caption-text --cell-mm --col-labels --col-rotation '
        '--color-ticks --color-title --colors --cols --dataset --dpi --draft-names --dump-spec '
        '--estimate-only --focus --font-size --groups --hide-text --label-mode --list-caption '
        '--list-caption-fields --list-texts --mark-clear --mark-color --mark-label --mark-size-mm '
        '--mark-width-pt --max-members --min-estimated --na-color --na-label --name-genes --names '
        '--no-call --no-call-color --no-call-label --out --page --print-width-mm --rows --runbook '
        '--sample --set --spec --style --text --title --transpose --trim --trim-margin-mm --width'
    ),
    'plot coloc': (
        '--caption --caption-file --caption-hide --caption-text --cell-mm --col-labels --col-rotation '
        '--color-ticks --color-title --colors --cols --dataset --dpi --draft-names --dump-spec '
        '--estimate-only --focus --font-size --groups --hide-text --label-mode --list-caption '
        '--list-caption-fields --list-texts --mark-clear --mark-color --mark-label --mark-size-mm '
        '--mark-width-pt --max-members --min-estimated --na-color --na-label --name-genes --names '
        '--no-call --no-call-color --no-call-label --out --page --print-width-mm --rows --runbook '
        '--sample --set --spec --style --text --title --transpose --trim --trim-margin-mm --width'
    ),
    'plot composition': (
        '--bar-labels --caption-file --caption-hide --caption-text --colors --dataset --dpi '
        '--draft-names --dump-spec --font-size --group-by --groups --hide-text --keep --label-mode '
        '--layers --legend-pos --legend-title --list-caption --list-caption-fields --list-texts '
        '--max-members --min-fraction --missing --name-genes --names --no-coverage --out --page '
        '--relative --rois --runbook --sample --segment-labels --segment-order --set --spec --text '
        '--title --top --trim --trim-margin-mm --width --xlabel'
    ),
    'plot crosstab': (
        '--annot --bar-labels --bar-titles --bars --caption-file --caption-hide --caption-text '
        '--cell-mm --cluster-metric --cluster-on --col-rotation --color --color-title --colors --cols '
        '--composition --coverage --dataset --dot-max-mm --dpi --draft-names --dump-spec --font-size '
        '--grid --groups --hide-text --label-mode --layer-a --layer-b --legend-below --legend-pos '
        '--legend-rotate --list-caption --list-caption-fields --list-texts --max-members --min-cell '
        '--min-share --name-genes --names --no-row-share --order --others --out --page '
        '--print-width-mm --right-bar-mm --roi --row-mm --row-share --rows --runbook --same-order '
        '--sample --set --size --size-ref --size-s0 --size-scale --size-title --spec --style --text --title --titles '
        '--top-cols --top-rows --trim --trim-margin-mm --value --vlim --vmax --width'
    ),
    'plot da': (
        '--caption-file --caption-hide --caption-text --colors --contrast --dataset --dpi --draft-names '
        '--dump-spec --factors --font-size --hide-text --label-mode --list-caption --list-caption-fields '
        '--list-texts --log-y --max-members --name-genes --names --ncol --out --page --pairs --runbook '
        '--sample --set --spec --text --title --top --trim --trim-margin-mm --width'
    ),
    'plot de': (
        '--caption-file --caption-hide --caption-text --cell-mm --colors --contrast --dataset --dpi '
        '--draft-names --dump-spec --factors --fdr --font-size --genes --hide-text --keep-low-n --label-mode '
        '--label-top --layer --list-caption --list-caption-fields --list-texts --max-factors --max-members '
        '--name-genes --names --ncol --out --page --panel-mm --runbook --sample --set --spec --style --text '
        '--title --top --trim --trim-margin-mm --vmax --width --ymax'
    ),
    'plot dotplot': (
        '--block --block-title-align --caption-file --caption-hide --caption-text --cell-mm --colors '
        '--dataset --dpi --draft-names --dump-spec --font-size --genes --genes-tsv --groups --hide-text '
        '--label-mode --list-caption --list-caption-fields --list-texts --max-members --name-genes '
        '--names --others-name --out --page --published --rows --runbook --sample --set --size-ref '
        '--size-scale --spec --text --theme-font-pt --theme-headings --theme-valign --theme-wrap --tidy '
        '--title --top --trim --trim-margin-mm --vlim'
    ),
    'plot marker-shares': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dots --dpi '
        '--draft-names --dump-spec --font-size --groups --hide-text --highlight --highlight-label '
        '--label-mode --layers --legend-ncol --list-caption --list-caption-fields --list-texts '
        '--match --max-genes --max-members --min-fraction --name-genes --names --out --page '
        '--runbook --sample --set --sets --spec --text --title --trim --trim-margin-mm --width '
        '--xlabel'
    ),
    'plot markers': (
        '--caption-file --caption-hide --caption-text --cell-mm --colors --dataset --dpi --draft-names '
        '--dump-spec --factors --font-size --hide-text --keep-low-n --label-mode --layer --list-caption '
        '--list-caption-fields --list-texts --max-members --name-genes --names --no-transpose --orient '
        '--out --page --pseudobulk --runbook --sample --set --size --size-scale --spec --style --text '
        '--title --top --transpose --trim --trim-margin-mm --vmax --width'
    ),
    'plot neighbors': (
        '--band --by-roi --caption-file --caption-hide --caption-text --cell-mm --cluster-metric '
        '--cluster-on --colors --cols --dataset --diagonal --dot-max-mm --dpi --draft-names '
        '--dump-spec --font-size --hide-text --label-mode --layout --legend-pos --legend-rotate '
        '--list-caption --list-caption-fields --list-texts --lower --mark --max-members --min-regions '
        '--min-share --name-genes --names --order --out --page --panel-cols --print-width-mm --roi '
        '--row-share --rows --runbook --sample --set --share-of --size-max --size-s0 --size-scale '
        '--spec --style --summary --text --title --trim --trim-margin-mm --vlim --width'
    ),
    'plot neighbours': (
        '--band --by-roi --caption-file --caption-hide --caption-text --cell-mm --cluster-metric '
        '--cluster-on --colors --cols --dataset --diagonal --dot-max-mm --dpi --draft-names '
        '--dump-spec --font-size --hide-text --label-mode --layout --legend-pos --legend-rotate '
        '--list-caption --list-caption-fields --list-texts --lower --mark --max-members '
        '--min-regions --min-share --name-genes --names --order --out --page --panel-cols '
        '--print-width-mm --roi --row-share --rows --runbook --sample --set --share-of --size-max '
        '--size-s0 --size-scale --spec --style --summary --text --title --trim --trim-margin-mm '
        '--vlim --width'
    ),
    'plot panel': (
        '--absent-note --background --caption-file --caption-hide --caption-text --colors --connectors '
        '--dataset --dpi --draft-names --dump-spec --first-letter --font-size --groups --hide-text '
        '--inset --inset-frac --inset-pos --inset-scale-bar --label-mode --legend --legend-gap-mm --legend-inside '
        '--legend-inside-box --legend-inside-chip --legend-inside-ncol --legend-inside-offset-mm '
        '--legend-inside-weight --legend-inside-where --legend-merge --legend-ncol --legend-no-title '
        '--legend-pad-mm --legend-shares --legend-title --letter --letters --list-caption --list-caption-fields --list-texts '
        '--max-members --name-genes --names --ncol --one-letter --orient --out --overlay --overview '
        '--overview-box --overview-connectors --overview-mm --overview-scale-bar --page --panel-mm '
        '--print-width-mm --roi --roi-colors --roi-highlight --roi-label-color --roi-label-pt '
        '--roi-labels --roi-style --rotate-deg --runbook --same-scale --sample --scale-bar '
        '--scale-bar-color --scale-bar-label --scale-bar-pt --scale-bar-where --set --spec --strip-mm '
        '--svg --text --text-pt --title --title-gap-mm --titles --trim --trim-margin-mm --um-per-px '
        '--width'
    ),
    'plot presence': (
        '--caption-file --caption-hide --caption-text --dpi --dump-spec --enrich --font-size '
        '--hide-text --list-caption --list-caption-fields --list-texts --out --page --pair --params '
        '--ref-line --set --spec --text --title --trim --trim-margin-mm'
    ),
    'plot profile': (
        '--breaks --caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --facet-height --font-size --groups --heatmap --hide-text --keep --label-mode '
        '--layers --line-color --lines --list-caption --list-caption-fields --list-texts --max-members '
        '--median --min-count --name-genes --names --ncol --others --out --page --panels --runbook '
        '--sample --set --share-y --smooth --spec --stacked --text --title --top --trim '
        '--trim-margin-mm --value --vmax --width --xlabel'
    ),
    'plot similarity': (
        '--annot --caption-file --caption-hide --caption-text --cell-mm --colors --cols --dataset '
        '--dpi --draft-names --dump-spec --font-size --hide-text --label-mode --list-caption '
        '--list-caption-fields --list-texts --max-members --min-col-value --name-genes --names '
        '--no-box --order --out --page --rows --runbook --sample --set --spec --text --title --trim '
        '--trim-margin-mm --value --vmax --vmin --width'
    ),
    'plot table': '',
    'plot table bars': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --group --height-mm --hide-text --high --horizontal --label '
        '--label-mode --layer --layer-col --list-caption --list-caption-fields --list-texts --low '
        '--name-genes --names --order --out --page --print-width-mm --runbook --sample --set --sort '
        '--spec --spread --svg --text --title --trim --trim-margin-mm --value --vertical --where '
        '--x-label --y-label'
    ),
    'plot table box': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --group --height-mm --hide-text --label-mode --layer --layer-col '
        '--list-caption --list-caption-fields --list-texts --name-genes --names --order --out --page '
        '--print-width-mm --runbook --sample --set --sort --spec --svg --text --title --trim '
        '--trim-margin-mm --value --where --x-label --y-label --ylim'
    ),
    'plot table forest': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --estimate --font-size --group --height-mm --hide-text --high --label '
        '--label-mode --layer --layer-col --list-caption --list-caption-fields --list-texts '
        '--log-x --low --name-genes --names --no-ref --order --out --page --print-width-mm --ref '
        '--runbook --sample --set --sort --spec --svg --text --title --trim --trim-margin-mm '
        '--where --x-label --xlim --y-label'
    ),
    'plot table heatmap': (
        '--annotate --caption-file --caption-hide --caption-text --center --cmap --col '
        '--col-order --colors --columns --dataset --dpi --draft-names --dump-spec --font-size '
        '--height-mm --hide-text --label-mode --layer --layer-col --list-caption '
        '--list-caption-fields --list-texts --name-genes --names --order --out --page '
        '--print-width-mm --row --runbook --sample --set --spec --svg --text --title --trim '
        '--trim-margin-mm --value --value-label --vmax --vmin --where --x-label --y-label'
    ),
    'plot table lines': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --group --height-mm --hide-text --high --label-mode --layer '
        '--layer-col --list-caption --list-caption-fields --list-texts --low --name-genes --names '
        '--order --out --page --print-width-mm --runbook --sample --set --spec --spread --svg '
        '--text --title --trim --trim-margin-mm --where --x --x-label --xlim --y --y-label --ylim'
    ),
    'plot table points': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --height-mm --hide-text --label --label-mode --layer --layer-col '
        '--list-caption --list-caption-fields --list-texts --name-genes --names --order --out '
        '--page --point-size --print-width-mm --runbook --sample --set --show-n --sort --spec '
        '--svg --text --title --trim --trim-margin-mm --value --vline --where --x-label --xlim '
        '--y-label'
    ),
    'plot table ridge': (
        '--bandwidth --caption-file --caption-hide --caption-text --colors --dataset --dpi '
        '--draft-names --dump-spec --font-size --group --height-mm --hide-text --label-mode --layer '
        '--layer-col --list-caption --list-caption-fields --list-texts --median --name-genes '
        '--names --order --out --page --print-width-mm --runbook --sample --set --sort --spec --svg '
        '--text --title --trim --trim-margin-mm --value --weight --where --x-label --xlim --y-label'
    ),
    'plot table scatter': (
        '--caption-file --caption-hide --caption-text --colors --dataset --diagonal --dpi '
        '--draft-names --dump-spec --font-size --genes --group --height-mm --hide-text --hline '
        '--label --label-mode --layer --layer-col --list-caption --list-caption-fields '
        '--list-texts --log-x --log-y --max-labels --name-genes --names --order --out --page '
        '--print-width-mm --runbook --sample --set --size --size-label --size-max --size-scale '
        '--spec --svg --text --title --trim --trim-margin-mm --vline --where --x --x-label --xlim '
        '--y --y-label --ylim'
    ),
    'plot table upset': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --height-mm --hide-text --label-mode --layer --layer-col '
        '--list-caption --list-caption-fields --list-texts --max-bars --member --name-genes --names '
        '--order --out --page --print-width-mm --runbook --sample --set --set-col --sets --spec '
        '--svg --text --title --trim --trim-margin-mm --where --x-label --y-label'
    ),
    'plot table violin': (
        '--caption-file --caption-hide --caption-text --colors --dataset --dpi --draft-names '
        '--dump-spec --font-size --group --height-mm --hide-text --label-mode --layer --layer-col '
        '--list-caption --list-caption-fields --list-texts --name-genes --names --order --out '
        '--page --print-width-mm --runbook --sample --set --sort --spec --svg --text --title '
        '--trim --trim-margin-mm --value --where --x-label --y-label --ylim'
    ),
    'plot table volcano': (
        '--caption-file --caption-hide --caption-text --colors --dataset --down-label --dpi '
        '--draft-names --dump-spec --effect --font-size --genes --group --height-mm --hide-text '
        '--hline --label --label-mode --layer --layer-col --list-caption --list-caption-fields '
        '--list-texts --min-effect --name-genes --names --order --out --p --p-is-log --p-max '
        '--page --print-width-mm --runbook --sample --set --spec --svg --text --title --top '
        '--trim --trim-margin-mm --up-label --vline --where --x-label --xlim --y-label --ylim'
    ),
    'plot verdicts': (
        '--caption-file --caption-hide --caption-text --cell-mm --dpi --dump-spec --font-size '
        '--hide-text --list-caption --list-caption-fields --list-texts --out --page --set --spec '
        '--text --title --trim --trim-margin-mm --vs'
    ),
    'profile': '',
    'profile axis': (
        '--axis --axis-file --band --bbox --bin --catalog-id --cell-model --dataset --depth-bin '
        '--depth-range --draft-names --genes --hard --layers --mask --model --names --out '
        '--peak-min-count --refresh --roi --runbook --sample --source --weight --write-zones'
    ),
    'profile axis-options': (
        '--cell-model --dataset --draft-names --factors --links --max-chains --min-points '
        '--min-posterior --model --names --out --params --refresh --roi --runbook --sample '
        '--sections --sections-gap-um --sections-min-mm2 --sections-small-slide-share --source'
    ),
    'profile axis-pick': '--chains --link --out --reverse --section',
    'profile band': (
        '--angle-bins --arc-bin --band-mask --bbox --catalog-id --cell-model --center --dataset --depth '
        '--draft-names --genes --layers --model --names --out --quantiles --refresh --roi --runbook '
        '--sample --source --theta --weight'
    ),
    'profile distance': (
        '--all-genes --bands --cell-model --covariate --covariate-min-density '
        '--covariate-min-fraction --dataset --draft-names --exclude-genes --genes --host-factors '
        '--host-min-fraction --map-image --map-scale --min-unit-count --model --names --null '
        '--orient --out --params --per-roi --refresh --roi --rotate-deg --rotate-smooth --runbook '
        '--sample --seed --size-classes --source --structure-factors --structure-genes '
        '--structure-min-area --structure-min-count --structure-min-density '
        '--structure-min-fraction --structure-sigma --units'
    ),
    'profile edge': (
        '--bbox --bins --blocks --cell-model --compare --dataset --draft-names --draws --exclude-labels '
        '--grid --layers --mask --min-count --model --names --out --params --refresh --roi --runbook '
        '--sample --seed --source --structure-factors --structure-file --structure-genes '
        '--structure-labels --structure-min-area --structure-min-fraction --structure-sigma '
        '--tissue-min-density --units --weight --within --zones'
    ),
    'profile meta': '--donor-field --far --min-units --out --params --rim --sample-sheet',
    'pseudobulk': (
        '--bbox --by --cell-model --count-overlaps --dataset --draft-names --factors --genes --hard '
        '--layer --layers --long --mask --mask-not --min-count --model --names --out --pool '
        '--pool-samples --refresh --roi --runbook --sample --sample-fields --sample-sheet --samples '
        '--source --verify --write-punkst'
    ),
    'qc': '',
    'qc artefact': (
        '--classes --controls --dataset --draft-names --grid-um --lawn-min-counts --min-class-bins '
        '--names --off-roi --out --params --proliferation --query --r-art-min --r-margin --reference '
        '--refresh --roi --runbook --sample --smooth-um --source'
    ),
    'qc nuclear': (
        '--anchor --contrast --dataset --draft-names --genes --names --out --params --raster --refresh '
        '--roi --runbook --sample --shift-step-um --shift-um --source --zoom'
    ),
    'raster': '',
    'raster crop': (
        '--background --bbox --dataset --draft-names --names --out --pad --raster --roi --runbook '
        '--sample --zoom'
    ),
    'raster register': (
        '--bbox --dataset --draft-names --min-corr --molecules --names --out --raster --refresh '
        '--roi --runbook --sample --search --smooth --source --step --um-per-px --window --zoom'
    ),
    'raster show': '--dataset --draft-names --names --raster --runbook --sample',
    'repo': '',
    'repo list': '',
    'report': '',
    'report build': (
        '--base --history-dir --keep-going --max-image-mb --max-px --no-cdn --no-history --out '
        '--runbook --warn-mb'
    ),
    'report check': '--base --numbers --runbook --strict',
    'report convert': '--figure --runbook',
    'report export': '--max-image-mb --max-px --no-cdn --out --runbook --strict --warn-mb',
    'report image': '--max-mb',
    'report init': '--force --out --runbook --title',
    'roi': '',
    'roi concordance': '--anchors --min-cover --out --params --region-level --regions --rename',
    'roi detect': (
        '--bbox --catalog-id --cell-model --color --dataset --draft-names --erode --factors '
        '--gene-weights --grid --layer --layers --marker-genes --max-radius --max-ratio --min-density '
        '--min-frac --min-host --min-inside --min-mass --min-radius --min-tissue --model --name --names '
        '--no-overview --out --pad --params --pick-min-share --report-factors --roi --runbook --sample '
        '--scale --score --shape --sigma --size --source --step-um --target --top --within-factors'
    ),
    'roi export': (
        '--asks --cell-model --dataset --draft-names --force --limitations --model --names --out --roi '
        '--runbook --sample'
    ),
    'roi from-bookmark': '--out --title-prefix --titles',
    'roi from-cells': (
        '--bbox --boundaries --catalog-id --cell-model --color --dataset --draft-names --exclude '
        '--exclude-distance --factors --margin --max-rois --model --names --one-file --out --params '
        '--prefix --roi --runbook --sample'
    ),
    'roi from-hex': (
        '--bbox --catalog-id --cell-model --color --dataset --draft-names --factors --label-col '
        '--labels --min-hex --min-prob --model --names --out --prefix --roi --runbook --sample '
        '--sections-col --simplify --source'
    ),
    'roi make': (
        '--box --buffer --catalog-id --circle --color --dataset --draft-names --from --from-name --name '
        '--names --out --polygon --rect --ring --runbook --sample --within-factors --within-layer'
    ),
    'roi pack': '--catalog-id --color-by --dataset --js --out --runbook --sample --target-kb --zoom',
    'roi review': '',
    'roi review build': (
        '--boundaries --catalog-id --colors --dataset --draft-names --geojson --group --id-col '
        '--names --order --out --runbook --sample --select --sheet-cols --stage-js --zoom'
    ),
    'roi review merge': '--cells --id-col --out --sheet',
    'roi show': (
        '--bbox --cell-model --colors --dataset --draft-names --factors --highlight --highlight-colors '
        '--layer --layers --map --model --names --no-labels --orient --others --out --pad --roi '
        '--rotate-deg --rotate-smooth --runbook --sample --scale --source --title --zoom'
    ),
    'runbook': '',
    'runbook check': '--location --public',
    'runbook commit': '--location --message',
    'runbook copy-rules': '--location --out --to',
    'runbook index': '--check --location --runbook',
    'runbook list': '--location',
    'runbook move-cache': '--dry-run --location',
    'runbook new': '--dataset --group --personal --prompt-file --public --title',
    'runbook promote': '--check-only --location --no-transcripts --remove-private --transcripts',
    'runbook share': '--group',
    'runbook transcript': '--date --location --replies --session --title',
    'samples': '',
    'samples profile': (
        '--dataset --draft-names --female-y-cpm --layer --male-y-cpm --markers --min-per10k --model '
        '--names --out --params --runbook --source --top --y-relative'
    ),
    'sankey': (
        '--align --band-alpha --band-color --bbox --bold-labels --caption-file --caption-hide --caption-text '
        '--cell-model --colors --column-title-size --dataset --dpi --draft-names --drop-unlabeled --dump-spec '
        '--font-size --footer-size --genes --group-headers --group-mode --groups --hard --height --hide-text '
        '--label-collide --label-mode --layers --list-caption --list-caption-fields --list-texts '
        '--max-members --min-label --min-node --model --name-genes --names --no-html --no-label-box '
        '--no-title --node-gap-mm --node-outline --node-outline-color --order --out --page --pool --refresh '
        '--roi --runbook --sample --set --source --spec --text --title --titles --total-width-mm --trim '
        '--trim-margin-mm --width'
    ),
    'sc': '',
    'sc mex': (
        '--allow-remote-whole --bin-um --cell-model --dataset --force --keep-strips --layers --min-tx --out '
        '--refresh --roi --runbook --sample --samples --source --strip-um --whole --zoom'
    ),
    'sections': '',
    'sections catalog': '--mapping --out --rois --sections',
    'sections detect': (
        '--accept-flags --catalog-id --cell-model --close-px --core-ratio --cores '
        '--count-valley-bins --count-valley-depth --count-valley-min-peak --count-valley-sigma '
        '--dataset --draft-names --erode-px --extent-thresh --fill-holes --flag-frag-frac '
        '--flag-pair-mult --flag-reach-um --lattice-share --merge-absorb-frac --merge-diameter-um '
        '--merge-frag-reach-um --merge-gap-um --merge-max-area-mult --merge-min-jump '
        '--merge-size-frac --merge-touch-um --min-area-um2 --min-count --min-count-auto --model '
        '--names --open-px --out --params --prefix --row-gap-um --runbook --sample --source '
        '--split-core-ratio --split-disc-pitch --split-mult --split-occ --title --um-per-bin'
    ),
    'sections pin': (
        '--fixture --groups --merge-absorb-frac --merge-diameter-um --merge-frag-reach-um '
        '--merge-gap-um --merge-max-area-mult --merge-min-jump --merge-size-frac --merge-touch-um '
        '--params'
    ),
    'spec': '',
    'spec check': '--for',
    'spec keys': '--grep',
    'tissue-domains': '',
    'tissue-domains dry-run': '--lam --min-classes --regions --target-classes',
    'tissue-domains figures': (
        '--dataset --draft-names --lam --max-zooms --min-classes --min-programs --names '
        '--no-names --orient --out --regions --rotate-deg --rotate-smooth --runbook --sample '
        '--target-classes --title --zoom-mm'
    ),
    'tissue-domains init': (
        '--allow-remote-whole --cell-model --dataset --draft-names --force --k --model --name '
        '--names --out --params --refresh --regions --runbook --sample --seeds'
    ),
    'tissue-domains run': (
        '--accept-sections --draw --lam --min-classes --only --proceed-descended --regions '
        '--remove-stale --target-classes --until'
    ),
    'tissue-domains status': '--regions',
    'uninstall': '--bin-dir --workspace',
    'video': '',
    'video check': '--headed --out --site --window',
    'video from-bookmark': '--max-points --out --site',
    'video record': '--headed --keep-frames --no-bookmark --no-voice --out --pace --site --window',
    'workspace': '',
    'workspace cache': '--clear --dataset --region --runbook --sample',
    'workspace init': '--copy-skills --no-copy-skills --no-offline --offline --runbook --threads',
    'workspace remove': '',
}


# ---------------------------------------------------------------- reading the live parser

def _split(value):
    return set(value.split()) if isinstance(value, str) else set(" ".join(value).split())


def _subparsers(parser):
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def walk(parser, path=()):
    """Yield (command path, parser) for the root parser and every command and subcommand, depth first."""
    yield " ".join(path), parser
    subs = _subparsers(parser)
    if subs is not None:
        for name, sp in subs.choices.items():
            yield from walk(sp, path + (name,))


def shown_options(parser):
    """The long options of a parser that its help shows (not argparse.SUPPRESS), without --help."""
    return {o for a in parser._actions if a.option_strings and a.help != argparse.SUPPRESS
            for o in a.option_strings if o.startswith("--") and o != "--help"}


def choices_of(parser, option):
    for a in parser._actions:
        if option in a.option_strings:
            return {str(c) for c in a.choices} if a.choices else None
    raise KeyError(option)


@pytest.fixture(scope="module")
def tree():
    """{command path: (parser, help text)} for the whole CLI, built once."""
    return {path: (p, p.format_help()) for path, p in walk(cli.build_parser())}


def option_strings(parser):
    """Every option string of a parser's actions that its help shows (not argparse.SUPPRESS)."""
    return {o for a in parser._actions if a.option_strings and a.help != argparse.SUPPRESS
            for o in a.option_strings}


def _missing(table, tree):
    """[(path, option)] of a table whose option is not an option of that command's parser (or whose command is
    gone). It reads the parser's actions, not the help text: an option that was removed but is still named in the
    description, the epilog or another option's help is reported."""
    out = []
    for path, value in sorted(table.items()):
        if path not in tree:
            out.append((path, "<command missing>"))
            continue
        have = option_strings(tree[path][0])
        out += [(path, o) for o in sorted(_split(value)) if o not in have]
    return out


def _fmt(missing):
    return "\n".join(f"  cartoagent {p} --help: {o}" for p, o in missing)


# ---------------------------------------------------------------- tests

def test_miniagent_options_are_kept(tree):
    missing = _missing(MINIAGENT_OPTIONS, tree)
    assert not missing, ("miniagent options dropped (port them, or move them to MINIAGENT_NOT_PORTED with the "
                         "reason):\n" + _fmt(missing))


def test_miniagent_tables_do_not_overlap():
    """An option is either kept (MINIAGENT_OPTIONS) or not ported, never both."""
    pathmap = {"de pois": "de samples", "profile": "profile axis"}
    both = [(p, o) for (p, o) in MINIAGENT_NOT_PORTED
            if o in _split(MINIAGENT_OPTIONS.get(pathmap.get(p, p), ""))]
    assert not both, both


ROUTE_VALUES = {"auto", "pmtiles", "fic", "table"}


def test_fic_route_is_one_source_value(tree):
    """ADR 0010: the fic route is one value, `--source fic`. No option accepts miniagent's bin, tsv or tiled
    values, and no command has --remote (ADR 0001)."""
    bad = []
    for path, (p, _) in tree.items():
        for a in p._actions:
            if not a.option_strings:
                continue
            if "--remote" in a.option_strings:
                bad.append((path, "--remote"))
            if a.choices and "-source" in max(a.option_strings, key=len):
                vals = {str(c) for c in a.choices}
                bad += [(path, a.option_strings[-1], c) for c in sorted(vals & {"bin", "tsv", "tiled"})]
                if "fic" in vals and "--source" in a.option_strings:     # --sample-source adds pixel
                    bad += [(path, a.option_strings[-1], c) for c in sorted(vals - ROUTE_VALUES)]
    assert not bad, bad


@pytest.fixture
def fic_run(tmp_path, monkeypatch):
    """The synthetic Run directory (tests/data/run), offline, its public copy seeded in an isolated cache."""
    from helpers import run as RUN
    from cartoagent import dataset as D
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    D._read_metainfo.cache_clear()
    root = RUN.copy_run(tmp_path)
    RUN.seed_public_copy(tmp_path / "cache", root)
    yield tmp_path, root, RUN.PUBLIC_COPY_URL
    D._read_metainfo.cache_clear()


def test_fic_route_unreachable_in_lambda_and_remote(fic_run, monkeypatch):
    """ADR 0010: `--source fic` exits 4 saying why in AWS Lambda (even on a Run directory) and on a remote Catalog;
    `--source auto` there is the pmtiles Route. On the same Run directory outside Lambda auto is fic."""
    from cartoagent import lambda_handler
    from cartoagent import molecules as M
    from cartoagent.dataset import open_dataset
    tmp, root, public_copy = fic_run
    monkeypatch.setattr(lambda_handler, "WORKDIR", str(tmp / "work"))
    cmds = {"composition": ["--layers", "t12-f3"], "extract": ["--bbox", "0,0,10,10"]}
    for cmd, extra in cmds.items():
        out = lambda_handler.handler({"argv": [cmd, "-d", str(root), "--source", "fic", "--out",
                                               str(tmp / "lambda" / cmd), *extra]})
        assert out["exit_code"] == 4 and "Lambda" in out["message"], out
        code, payload = cli.invoke(["--json", cmd, "-d", public_copy, "--source", "fic",
                                    "--out", str(tmp / "remote" / cmd), *extra])
        assert code == 4 and "remote Catalog" in payload["message"], payload
    assert M.choose_source(open_dataset(str(root)), "t12-f3") == "fic"
    assert M.choose_source(open_dataset(public_copy), "t12-f3") == "pmtiles"
    monkeypatch.setenv("CARTOAGENT_LAMBDA", "1")
    assert M.choose_source(open_dataset(str(root)), "t12-f3") == "pmtiles"


def test_plan_options_are_present(tree):
    missing = _missing(PLAN_OPTIONS, tree)
    assert not missing, "options named by the port plan are missing:\n" + _fmt(missing)


def test_plan_commands_exist(tree):
    missing = [c for c in PLAN_COMMANDS.split() if c.replace("/", " ") not in tree]
    assert not missing, f"commands named by the port plan are missing: {missing}"


@pytest.mark.parametrize("table", ["MINIAGENT_CHOICES", "PLAN_CHOICES"])
def test_choices_are_kept(tree, table):
    lost = []
    for (path, option), values in sorted(globals()[table].items()):
        have = choices_of(tree[path][0], option)
        gone = _split(values) - (have or set())
        if gone:
            lost.append(f"  cartoagent {path} {option}: {sorted(gone)}")
    assert not lost, f"choices dropped ({table}):\n" + "\n".join(lost)


def test_baseline_options_are_kept(tree):
    missing = _missing(BASELINE_OPTIONS, tree)
    assert not missing, ("options shown in --help on 2026-11-08 are gone (if on purpose, remove them from "
                         "BASELINE_OPTIONS, or regenerate it with `python tests/test_cli_parity.py`):\n"
                         + _fmt(missing))


def _drop_action(parser, option):
    """Remove the action that owns `option` from `parser`, the way deleting its add_argument call would."""
    act = next(a for a in parser._actions if option in a.option_strings)
    parser._remove_action(act)
    for group in parser._action_groups:
        if act in group._group_actions:
            group._group_actions.remove(act)
    for o in act.option_strings:
        parser._option_string_actions.pop(o, None)


def test_missing_catches_an_option_still_named_in_other_help():
    """A dropped option is reported even when another option's help or the epilog still names it."""
    parsers = dict(walk(cli.build_parser()))
    dropped = [("annotate apply", "--names-out"), ("roi detect", "--within-factors")]
    for path, option in dropped:
        _drop_action(parsers[path], option)
    fresh = {path: (p, p.format_help()) for path, p in parsers.items()}
    assert any(option in fresh[path][1] for path, option in dropped), "self-test no longer covers help prose"
    for table in (PLAN_OPTIONS, BASELINE_OPTIONS):
        missing = _missing(table, fresh)
        for path, option in dropped:
            if option in _split(table.get(path, "")):
                assert (path, option) in missing, (path, option)
    assert set(dropped) <= set(_missing(BASELINE_OPTIONS, fresh))


def test_help_runs_through_the_entry_point(tree, capsys):
    """`cartoagent <path> --help` exits 0 through cli.main for a sample of commands at each depth (the tables above
    read every command's help from the parser)."""
    paths = [p for p in tree if p.count(" ") == 2][:3] + [p for p in tree if p.count(" ") == 1][:5] + [""]
    for path in paths:
        with pytest.raises(SystemExit) as e:
            cli.main([*path.split(), "--help"])
        assert e.value.code == 0, path
        assert "usage: cartoagent" in capsys.readouterr().out


# ---------------------------------------------------------------- regenerating BASELINE_OPTIONS

def baseline_table(parser=None, width=116):
    """Python source of BASELINE_OPTIONS for the live parser."""
    rows = ["BASELINE_OPTIONS = {"]
    for path, p in sorted(walk(parser or cli.build_parser())):
        opts = " ".join(sorted(shown_options(p)))
        lines = textwrap.wrap(opts, width - 8 - len(repr(path)), break_on_hyphens=False) or [""]
        if len(lines) == 1:
            rows.append(f"    {path!r}: {lines[0]!r},")
        else:
            rows.append(f"    {path!r}: (")
            rows += [f"        {line + ' '!r}" if i < len(lines) - 1 else f"        {line!r}"
                     for i, line in enumerate(lines)]
            rows.append("    ),")
    rows.append("}")
    return "\n".join(rows)


if __name__ == "__main__":
    sys.stdout.write(baseline_table() + "\n")
