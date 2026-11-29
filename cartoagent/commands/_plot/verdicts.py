"""`cartoagent plot verdicts`: a confusion matrix of a verify pass.

    cartoagent plot verdicts OUT.verdicts.tsv [--vs annotator|inherited] -o PREFIX

Input: OUT.verdicts.tsv of `cartoagent annotate verify --merge` (or its OUT.agreement.tsv for --vs inherited).
  --vs annotator (default): the annotator's class (cell_type, program, unresolved) against the Verifier's class
                            (from its unit and verdict); off-diagonal cells are the class disagreements that go to
                            the user.
  --vs inherited:           the inherited verdict (inherited_verdict, written by --merge --inherited; or the
                            agreement table's prior) against the verified verdict, RELIABLE-PROGRAM /
                            REAL-BUT-UNSTABLE / UNCERTAIN / NOISE.
Counts are read from the table (annotate.verify.confusion); the subtitle is derived from the matrix itself. Writes
PREFIX.verdicts.vs_<vs>.pdf/.png, .caption.md, .message.md and .plot.provenance.json.

Ported from carto-ops scripts/factor_vet_figs.py (fig_agreement); see PROVENANCE.tsv.
"""

import logging
from pathlib import Path

from cartoagent import plotting as P
from cartoagent.annotate import verify as V
from cartoagent.commands import plot as PL
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KIND = "verdicts"
CLASS_TEXT = {"cell_type": "cell type", "program": "program", "unresolved": "unresolved / noise"}


def register(sub):
    p = sub.add_parser(
        KIND, help="confusion matrix of a verify pass: annotator vs Verifier class, or inherited vs verified verdict",
        description="Draw the confusion matrix of OUT.verdicts.tsv (`cartoagent annotate verify --merge`): --vs "
                    "annotator (default) the annotator's class against the Verifier's class; --vs inherited the "
                    "inherited verdict against the verified one (OUT.verdicts.tsv after --inherited, or "
                    "OUT.agreement.tsv). Counts come from the table; the title gives the agreement and the subtitle "
                    "is derived from the matrix.")
    p.add_argument("inputs", nargs=1, metavar="VERDICTS.tsv",
                   help="OUT.verdicts.tsv of `annotate verify --merge`, or OUT.agreement.tsv for --vs inherited")
    p.add_argument("--vs", choices=("annotator", "inherited"), default="annotator",
                   help="what the verified result is compared with [annotator]")
    p.add_argument("--out", "-o", help="output prefix; writes <out>.verdicts.vs_<vs>.pdf/.png, .caption.md, "
                                       ".message.md and .plot.provenance.json (default: the input without .tsv)")
    p.add_argument("--title", help="figure title (default: the agreement)")
    p.add_argument("--cell-mm", type=float, default=9.0, help="cell size in mm [9]")
    p.add_argument("--font-size", type=float, default=P.FONT_SIZE, help=f"base font size in pt [{P.FONT_SIZE}]")
    p.add_argument("--dpi", type=int, default=300, help="PNG resolution [300]")
    PL.T.add_options(p)
    p.set_defaults(func=run)


def draw(rl, cl, M, vs, args):
    import matplotlib.pyplot as plt
    import numpy as np
    fs = args.font_size
    A = np.array(M, dtype=float)
    n, ag = int(A.sum()), int(sum(M[i][cl.index(r)] for i, r in enumerate(rl) if r in cl))
    cell = args.cell_mm
    left, bottom = 30.0, 22.0
    w, h = cell * len(cl), cell * len(rl)
    fig = plt.figure(figsize=P.mm(left + w + 8, bottom + h + 16))
    ax = P.add_axes_mm(fig, left, bottom, w, h)
    ax.imshow(A, cmap="Greens", vmin=0, vmax=max(1.0, A.max()), aspect="auto")
    for i in range(len(rl)):
        for j in range(len(cl)):
            if M[i][j]:
                ax.text(j, i, str(M[i][j]), ha="center", va="center", fontsize=fs + 2, fontweight="bold",
                        color="white" if M[i][j] > A.max() * 0.6 else "black")
    if vs == "annotator":
        xt, yt = [CLASS_TEXT[c] for c in cl], [CLASS_TEXT[c] for c in rl]
        ax.set_xlabel("Verifier (final)")
        ax.set_ylabel("annotator")
    else:
        xt, yt = [V.SHORT[c] for c in cl], [V.SHORT[c] for c in rl]
        ax.set_xlabel("verified (final)")
        ax.set_ylabel("inherited")
    ax.set_xticks(range(len(cl)), xt, rotation=30 if vs == "annotator" else 0,
                  ha="right" if vs == "annotator" else "center")
    ax.set_yticks(range(len(rl)), yt)
    for sp in ax.spines.values():
        sp.set_visible(True)
    sub = V.miss_summary(rl, cl, M, vs)
    what = "class agreement" if vs == "annotator" else "verdict agreement"
    pct = f" ({100 * ag / n:.0f}%)" if n else ""
    ax.set_title(PL.title_of(args, f"{what} {ag}/{n}{pct}\n{sub}"), fontsize=fs + 0.5, loc="left")
    return fig, n, ag, sub


def run(args):
    PL._start(args)
    path = args.inputs[0]
    df = V.read_table(path)
    rl, cl, M, skipped = V.confusion(df, args.vs)
    if skipped:
        log.warning("%d row(s) without a %s value to compare were left out", skipped,
                    "class" if args.vs == "annotator" else "inherited verdict")
    if not sum(map(sum, M)):
        raise UserFixableError(f"{path}: no row to compare (--vs {args.vs})")
    fig, n, ag, sub = draw(rl, cl, M, args.vs, args)
    prefix = f"{PL._out_prefix(args, KIND, path)}.vs_{args.vs}"
    paths = PL._finish(fig, prefix, args, {"table": str(path)}, {"vs": args.vs},
                       {"rows": rl, "cols": cl, "counts": M, "n": n, "agree": ag, "skipped": skipped,
                        "subtitle": sub})
    outputs = list(paths)
    if paths:
        if args.vs == "annotator":
            cap = (f"Confusion matrix of the verify pass over {n} factors: rows are the annotator's class (cell type, "
                   "program, unresolved), columns the Verifier's final class (from its unit and verdict: "
                   "CELL-IDENTITY = cell type; CELL-STATE-PROGRAM or TISSUE-NICHE = program; NOISE or TECHNICAL = "
                   "unresolved / noise). Off-diagonal cells are class disagreements, flagged for the user. Names are "
                   "drafts until the user approves them.")
        else:
            cap = (f"Confusion matrix of {n} factors: rows are the inherited verdicts, columns the verified "
                   "verdicts (RP = RELIABLE-PROGRAM, RBU = REAL-BUT-UNSTABLE, UNC = UNCERTAIN). The inherited "
                   "verdicts were never shown to the Verifier.")
        msg = f"{'Class' if args.vs == 'annotator' else 'Verdict'} agreement {ag}/{n}; {sub}."
        for suf, text in (("caption.md", cap), ("message.md", msg)):
            q = Path(f"{prefix}.{suf}")
            q.write_text(text + "\n", encoding="utf-8")
            outputs.append(str(q))
    return PL._result(args, KIND, vs=args.vs, rows=rl, cols=cl, counts=M, n=n, agree=ag, subtitle=sub,
                      skipped=skipped, captions=outputs[len(paths):])
