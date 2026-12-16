"""A small notebook-layout Runbook with a Report notebook, for the tests of the Report (the page a Clean run of
the Report notebook is exported to). Standard library plus Pillow and PyYAML; no kernel, no network, no Dataset.

    from helpers import summary as S
    fx = S.fixture_summary(tmp_path)        # the new route: summary/claims.yaml and a Report notebook
    old = S.fixture_spec(tmp_path)          # the same findings on today's route: summary/report.yaml
    res = S.build_old_route(old)            # `report build` of it, with the build time fixed
    S.SAVED_PAGE                            # tests/data/summary/old-route.report.html: the page that call makes

Both fixtures stand on helpers.notebooks.fixture_runbook (common/01-tiles, common/02-loose, items/01-panel) and
add the same things to it:

    common/03-flow        scripts/flow.py reads the tiles table and writes results/flow.shares.tsv (a share with
                          six decimals, for tests of "changed at the digits displayed"), flow.sankey.json and
                          flow.sankey.png, and calls record.write
    items/01-panel        item.json (format 2, status verified) and results/panel.panel.caption.md, so the panel
                          is a Display item
    names/toy.tsv         a Judgement file, with a Record (names/toy.apply.provenance.json, command `annotate
                          apply`) that stores the hash of flow.shares.tsv as its basis

Every PNG is written again with a fixed, uncompressed encoding (same pixels), so its bytes do not depend on the
version of Pillow or zlib, and the hashes in the Records, run files and item.json are brought in line. The
Report notebook of `fixture_summary` has no run file: it has not been run (the cell forms are run by the tests
of the cell helper).

fixture_summary(tmp, name="toy")
        summary/claims.yaml (CLAIMS_YAML: three claims, the lead text, a section, a question and the words about
        four figures) and summary/notebooks/summary.ipynb in the cell forms (SUMMARY_CELLS): four numbers, one
        figure that is a Display item, one figure that is a result of a common group (with copy=), one flow,
        one table shown in full, one Judgement, three claims and the lead.
Both fixtures take parts=True: the words then also hold every optional part of the page (PAGE_PARTS,
CLAIM_PARTS, QUESTION_PARTS, put in by `with_page_parts`): kicker, key counts, source, introduction, terms,
limits, and for the claims a glance sentence, a strength, a figure with its "look" line and a crop, and a
question with a prompt and what it settles. Without it the words are those of a file written before these parts.

fixture_spec(tmp, name="toy")
        summary/report.yaml (spec_dict(): the same numbers, claims, figures, flow, table, section and question)
        and the stand-in notebook that today's Runbooks have (a FIGURES list of image copies, `report check`,
        `report build`). The image items of the spec point at the PNGs their notebooks made, not at WebP copies,
        so that the page's bytes do not depend on a WebP encoder.
build_old_route(fx, out=None)
        cartoagent.report.build on fx.spec with the build time, command, version and commit fixed (BUILT,
        BUILD_CMD, VERSION), written to summary/report.html. This is the one call that makes SAVED_PAGE; the
        tests that compare with the saved page make their page with it.

Stand-ins for code that other packages build in the same wave (plain, no checks beyond what a test needs):

claims_load(path)                       for cartoagent.report.claims.load
claims_quoted(claims, claim_id)         for cartoagent.report.claims.quoted
check_typed_percentages(where, text)    for the three check functions of cartoagent.report.spec
check_draft_names(item_id, title, caption, records)
check_display_item(base, item_id, image, shown=None, items=None)

Their signatures and results are the ones written in cartoagent/report/shapes.py.
"""

import copy
import hashlib
import json
import struct
import textwrap
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from cartoagent.notebook import hashing
from cartoagent.report import shapes
from helpers import notebooks as NB

SAVED_PAGE = Path(__file__).resolve().parents[1] / "data" / "summary" / "old-route.report.html"
BUILT = "2026-11-15T12:00:00"                 # the build time printed in the saved page
BUILD_CMD = "cartoagent report build"
VERSION = "0.0.0-test"
DATE = "2026-11-15"

FLOW_TABLE = "common/03-flow/results/flow.shares.tsv"
FLOW_JSON = "common/03-flow/results/flow.sankey.json"
FLOW_PNG = "common/03-flow/results/flow.sankey.png"
FLOW_RECORD = "common/03-flow/results/flow.provenance.json"
FLOW_SCRIPT = "common/03-flow/scripts/flow.py"
TILES_RECORD = "common/01-tiles/results/tiles.provenance.json"
PANEL_RECORD = "items/01-panel/results/panel.panel.plot.provenance.json"
PANEL_CAPTION = "items/01-panel/results/panel.panel.caption.md"
PANEL_ITEM = "items/01-panel/item.json"
NAMES = "names/toy.tsv"
NAMES_RECORD = "names/toy.apply.provenance.json"
ITEM_NAME = "01-panel"
COPY = "tile-a.webp"                          # the small copy of tile a for the README
PNGS = (NB.TILE_A, NB.TILE_B, NB.PANEL_PNG, FLOW_PNG)


# ------------------------------------------------------------------------------------------------ fixed PNGs

def png_bytes(size, rgb):
    """The bytes of an 8-bit RGB PNG of `size` (width, height) with the pixel bytes `rgb`, not compressed: the
    same bytes with every version of Pillow and zlib."""
    w, h = size
    raw = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    blocks = b""
    for i in range(0, len(raw), 65535):
        part = raw[i:i + 65535]
        blocks += bytes([1 if i + 65535 >= len(raw) else 0]) + struct.pack("<HH", len(part), len(part) ^ 0xFFFF) + part
    data = b"\x78\x01" + blocks + struct.pack(">I", zlib.adler32(raw))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", data) + chunk(b"IEND", b""))


def fix_png(path):
    """Write a PNG again with the fixed encoding (same pixels)."""
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        size, rgb = im.size, im.tobytes()
    Path(path).write_bytes(png_bytes(size, rgb))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rehash(root, rels):
    """Bring every {path, sha256[, size]} entry for the files `rels` (relative to the Runbook) in line with the
    files as they are now, in every Record, run file and item.json of the Runbook."""
    root = Path(root)
    now = {r: (sha256(root / r), (root / r).stat().st_size) for r in rels}

    def walk(o):
        changed = False
        if isinstance(o, dict):
            if o.get("path") in now and "sha256" in o:
                sha, size = now[o["path"]]
                changed = o["sha256"] != sha
                o["sha256"] = sha
                if "size" in o:
                    o["size"] = size
            for v in o.values():
                changed = walk(v) or changed
        elif isinstance(o, list):
            for v in o:
                changed = walk(v) or changed
        return changed

    for p in sorted(root.rglob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if walk(obj):
            p.write_text(json.dumps(obj, indent=2 if p.name.endswith(".provenance.json") else 1) + "\n",
                         encoding="utf-8")


# ------------------------------------------------------------------------------------------------ common/03-flow

def make_flow(prefix, table):
    """Write <prefix>.shares.tsv (each tile's share of the red signal), <prefix>.sankey.json (tile -> all tiles)
    and <prefix>.sankey.png (one bar per tile) from the tiles table; return the three paths."""
    import json
    from pathlib import Path
    from PIL import Image
    rows = [line.split("\t") for line in Path(table).read_text().splitlines()[1:]]
    total = sum(int(r[2]) for r in rows)
    shares = Path(f"{prefix}.shares.tsv")
    shares.write_text("tile\tred_sum\tshare\n"
                      + "".join(f"{r[0]}\t{r[2]}\t{int(r[2]) / total:.6f}\n" for r in rows))
    spec = {"title": "Red signal by tile", "unit": "red", "stages": ["tile", "all"],
            "nodes": [{"id": f"t:{r[0]}", "label": f"tile {r[0]}"} for r in rows]
                     + [{"id": "all", "label": "all tiles"}],
            "links": [{"source": f"t:{r[0]}", "target": "all", "value": int(r[2])} for r in rows]}
    sankey = Path(f"{prefix}.sankey.json")
    sankey.write_text(json.dumps(spec, indent=1) + "\n")
    img = Image.new("RGB", (40, 10 * len(rows)), "white")
    for i, r in enumerate(rows):
        img.paste((200, 40, 40), (0, 10 * i + 1, max(1, round(40 * int(r[2]) / total)), 10 * i + 9))
    png = Path(f"{prefix}.sankey.png")
    img.save(png)
    return [shares, sankey, png]


def _flow_script():
    import inspect
    return ('"""Each tile\'s share of the red signal: a table, a flow and its image. Reads the tiles table."""\n'
            "import argparse\n"
            "from pathlib import Path\n\n"
            "from cartoagent import record\n\n\n"
            + inspect.getsource(make_flow)
            + "\n\ndef main():\n"
              "    ap = argparse.ArgumentParser()\n"
              '    ap.add_argument("--table", required=True)\n'
              '    ap.add_argument("--out", required=True)\n'
              "    a = ap.parse_args()\n"
              "    Path(a.out).parent.mkdir(parents=True, exist_ok=True)\n"
              "    outs = make_flow(a.out, a.table)\n"
              "    record.write(a.out, inputs=[a.table], outputs=outs, params={}, script=__file__)\n\n\n"
              'if __name__ == "__main__":\n'
              "    main()\n")


FLOW_CELLS = [
    ("md", "# Flow\n\nEach tile's share of the red signal."),
    textwrap.dedent("""\
        from cartoagent.nb import notebook

        nb = notebook(
            needs=["../01-tiles/results/tiles.tsv"],
            makes=[
                "results/flow.shares.tsv",
                "results/flow.sankey.json",
                "results/flow.sankey.png",
            ],
        )"""),
    'nb.script("scripts/flow.py", table="../01-tiles/results/tiles.tsv", out="results/flow")',
]
FLOW_STEP = 2


# ------------------------------------------------------------------------------------------------ the words

LEAD = "Tile a carries {{num:share_a}} of the red signal of the two tiles. Both tiles: {{item:panel}}.\n"
CONTEXT = {"Dataset": "none (two synthetic tiles)", "Layers": "`tiles`"}
CLAIMS = [
    {"id": "c_size", "title": "The two tiles have the same size", "status": "supported",
     "statement": "Tile a is {{num:size_a}} pixels wide, as tile b is. {{item:panel}}",
     "evidence": [{"item": "panel", "note": "both tiles side by side"}, {"number": "size_a"}],
     "interpretation": "The tiles can be compared pixel by pixel.",
     "caveats": ["Only two tiles."]},
    {"id": "c_red", "title": "Tile a carries about half of the red signal", "status": "partial",
     "statement": "Its share is {{num:share_a}} (red sum {{num:red_a}}; tile b: {{num:red_b}}). {{item:flow}}",
     "evidence": [{"item": "flow"}, {"item": "tile_a", "note": "tile a alone"}, {"number": "share_a"},
                  {"item": "tiles"}],
     "next": ["Draw a third tile."]},
    {"id": "c_names", "title": "The tile names are settled", "status": "open",
     "statement": "The names are in the names table; they follow {{claim:c_size}}."},
]
SECTIONS = [{"title": "How the tiles were made", "text": "Colours are drawn from a seed; see the tiles notebook."}]
QUESTIONS = [{"text": "Is a third tile needed?", "claim": "c_red"}]
FIGURE_WORDS = {
    "panel": {"title": "Both tiles", "caption": "Tile a (left) and tile b (right).", "group": "Tiles"},
    "tile_a": {"title": "Tile a", "caption": "Tile a alone.", "group": "Tiles"},
    "flow": {"title": "Red signal by tile", "caption": "Each tile's red sum.", "group": "Flows"},
    "tiles": {"title": "The tiles table"},
}
# id -> (table relative to the Runbook, row, col, format, label): the numbers, in the order of their cells
NUMBERS = {
    "size_a": (NB.TILE_TABLE, {"tile": "a"}, "size", None, "tile a, side in pixels"),
    "red_a": (NB.TILE_TABLE, {"tile": "a"}, "red_sum", None, "tile a, red sum"),
    "red_b": (NB.TILE_TABLE, {"tile": "b"}, "red_sum", None, "tile b, red sum"),
    "share_a": (FLOW_TABLE, {"tile": "a"}, "share", ".3f", "tile a, share of the red signal"),
}
TABLE_COLUMNS = ["tile", "size", "red_sum"]
TABLE_MAX_ROWS = 50


def claims_dict():
    """What fixture_summary writes to summary/claims.yaml."""
    return copy.deepcopy({"title": "toy: findings", "round": 1, "date": DATE, "lead": LEAD, "context": CONTEXT,
                          "claims": CLAIMS, "sections": SECTIONS, "questions": QUESTIONS,
                          "figures": FIGURE_WORDS})


def spec_dict():
    """What fixture_spec writes to summary/report.yaml: the same findings in today's form."""
    numbers = {}
    for nid, (tsv, row, col, fmt, label) in NUMBERS.items():
        numbers[nid] = {"label": label, "tsv": tsv, "row": dict(row), "col": col}
        if fmt:
            numbers[nid]["format"] = fmt
    items = [
        dict(id="panel", kind="image", path=NB.PANEL_PNG, **FIGURE_WORDS["panel"]),
        dict(id="tile_a", kind="image", path=NB.TILE_A, **FIGURE_WORDS["tile_a"]),
        dict(id="flow", kind="sankey", spec=FLOW_JSON, png=FLOW_PNG, **FIGURE_WORDS["flow"]),
        dict(id="tiles", kind="table", path=NB.TILE_TABLE, columns=list(TABLE_COLUMNS), max_rows=TABLE_MAX_ROWS,
             **FIGURE_WORDS["tiles"]),
    ]
    return copy.deepcopy({"title": "toy: findings", "runbook": "toy", "round": 1, "date": DATE, "base": "..",
                          "summary": LEAD, "context": CONTEXT, "numbers": numbers, "claims": CLAIMS,
                          "items": items, "sections": SECTIONS, "questions": QUESTIONS,
                          "commands": [{"title": "README.md", "path": "README.md"}],
                          "provenance": ["common/*/results/*.provenance.json",
                                         "items/*/results/*.provenance.json"]})


# The optional parts of the page, the same in claims.yaml and in report.yaml. Neither fixture has them (the
# saved page is that of a file without them); `with_page_parts` adds them to a copy of either dict.
PAGE_PARTS = {
    "kicker": "Synthetic tiles \u00b7 two colours \u00b7 a toy",
    "key_counts": [{"value": 2, "label": "tiles"}, {"value": "{{num:size_a}}", "label": "pixels a side"}],
    "source": "Made for the tests; see [the helper](https://example.org/helper).",
    "introduction": {
        "question": "Two tiles were drawn from a seed. We asked whether they can be compared.",
        "approach": "We measured each tile and summed its red signal.",
        "follows": "Finding 1 gives the sizes and Finding 2 the red signal; `Finding 3` is code, and "
                   "Finding 9 is no claim. See also {{claim:c_names}}.",
    },
    "terms": {"Tile": "a small square image", "Red sum": "the sum of the red channel, {{num:red_a}} for tile a"},
    "limits": ["**Sample size.** Only two tiles, of {{num:size_a}} pixels.", "**Names.** Not reviewed."],
}
CLAIM_PARTS = {
    "c_size": {"glance": "Both tiles are {{num:size_a}} pixels wide.", "strength": "solid", "figure": "panel",
               "look": "Tile a is on the **left**.", "crop": "0-0.5"},
    "c_red": {"strength": "suggestive", "figure": "tile_a"},
}
QUESTION_PARTS = {"settles": "whether two tiles are enough.",
                  "prompt": "Draw a third tile and compare its red sum\nwith <the other two> & report."}


def with_page_parts(doc):
    """A copy of claims_dict() or spec_dict() with every optional part of the page: PAGE_PARTS at the top,
    CLAIM_PARTS in the claims, QUESTION_PARTS in the first question and one more question as plain text."""
    doc = copy.deepcopy(doc)
    doc.update(copy.deepcopy(PAGE_PARTS))
    for c in doc["claims"]:
        c.update(CLAIM_PARTS.get(c["id"], {}))
    first = doc["questions"][0]
    first = dict({"text": first} if isinstance(first, str) else first, **QUESTION_PARTS)
    doc["questions"] = [first] + doc["questions"][1:] + ["Is the seed recorded?"]
    return doc


# ------------------------------------------------------------------------------------------------ the notebooks

SUMMARY_NEEDS = [
    "claims.yaml",
    "../" + NB.TILE_TABLE, "../" + NB.TILE_A, "../" + TILES_RECORD,
    "../" + FLOW_TABLE, "../" + FLOW_JSON, "../" + FLOW_PNG, "../" + FLOW_RECORD,
    "../" + NB.PANEL_PNG, "../" + PANEL_RECORD, "../" + PANEL_ITEM, "../" + PANEL_CAPTION,
    "../" + NAMES, "../" + NAMES_RECORD,
]


def _declaration(needs, note=""):
    lines = "".join(f'        "{n}",\n' for n in needs)
    return ("from cartoagent.nb import notebook\n\n"
            "nb = notebook(\n"
            "    needs=[\n" + lines + "    ],\n"
            f"    makes=[],{note}\n"
            ")")


SUMMARY_CELLS = [
    ("md", "# Report\n\nThe findings of the toy Runbook. The words are in `claims.yaml`; the cells below say where "
           "each number, figure and table comes from. Notes like this one are not carried into the Report."),
    _declaration(SUMMARY_NEEDS),
    f'TILES = "../{NB.TILE_TABLE}"\nSHARES = "../{FLOW_TABLE}"',
    textwrap.dedent("""\
        nb.number("size_a", TILES, row={"tile": "a"}, col="size", label="tile a, side in pixels")
        nb.number("red_a", TILES, row={"tile": "a"}, col="red_sum", label="tile a, red sum")
        nb.number("red_b", TILES, row={"tile": "b"}, col="red_sum", label="tile b, red sum")"""),
    'nb.number("share_a", SHARES, row={"tile": "a"}, col="share", format=".3f", '
    'label="tile a, share of the red signal")',
    f'nb.figure("panel", item="{ITEM_NAME}")',
    f'nb.figure("tile_a", "../{NB.TILE_A}", copy="{COPY}")',
    f'nb.sankey("flow", "../{FLOW_JSON}", image="../{FLOW_PNG}")',
    f'nb.data_table("tiles", TILES, columns={json.dumps(TABLE_COLUMNS)}, max_rows={TABLE_MAX_ROWS})',
    f'nb.judgement("../{NAMES}", claims=["c_names"])',
    'nb.claim("c_size")',
    'nb.claim("c_red")',
    'nb.claim("c_names")',
    "nb.lead()",
]
# index of the cell of each form in SUMMARY_CELLS
CELL_NUMBERS, CELL_SHARE, CELL_ITEM_FIGURE, CELL_FIGURE, CELL_SANKEY, CELL_TABLE, CELL_JUDGEMENT = 3, 4, 5, 6, 7, 8, 9
CELL_CLAIMS, CELL_LEAD = (10, 11, 12), 13

STAND_IN_CELLS = [
    ("md", "# Summary\n\nThis notebook stands in for the Summary: it copies the figures, checks `report.yaml` and "
           "builds the page."),
    _declaration(["report.yaml", "../README.md"] + [n for n in SUMMARY_NEEDS if n != "claims.yaml"]),
    f'FIGURES = [\n    ("../{NB.TILE_A}", "{COPY}"),\n]',
    'for FIGURE, COPY in FIGURES:\n    nb.step("report image", FIGURE, COPY)',
    'nb.step("report check", "report.yaml", numbers=True, text=True)',
    'nb.step("report build", "report.yaml", out="report.html")',
]


# ------------------------------------------------------------------------------------------------ the fixtures

@dataclass
class SummaryFixture:
    root: Path                       # the Runbook folder
    base: NB.Fixture                 # the Runbook of helpers.notebooks (tiles, loose, panel)
    flow: Path                       # common/03-flow
    flow_nb: Path
    summary: Path                    # summary/
    notebook: Path                   # summary/notebooks/summary.ipynb
    claims: Path = None              # summary/claims.yaml (fixture_summary)
    spec: Path = None                # summary/report.yaml (fixture_spec)
    notebooks: list = field(default_factory=list)

    def rel(self, path):
        return Path(path).resolve().relative_to(self.root).as_posix()


def _base(tmp_path, name):
    """The Runbook both fixtures share: everything but summary/."""
    from PIL import Image
    base = NB.fixture_runbook(tmp_path, made=True, name=name)
    root = base.root
    # common/03-flow
    flow = NB._unit(root, "common/03-flow")
    (root / FLOW_SCRIPT).write_text(_flow_script())
    flow_nb = NB.write_nb(flow / "notebooks" / "03-flow.ipynb", FLOW_CELLS)
    make_flow(flow / "results" / "flow", root / NB.TILE_TABLE)
    for rel in PNGS:
        fix_png(root / rel)
    rehash(root, PNGS)
    row = {r["index"]: r for r in hashing.cells(flow_nb)}[FLOW_STEP]
    writes = [FLOW_TABLE, FLOW_JSON, FLOW_PNG]
    NB._stand_in_record(root, FLOW_RECORD,
                        ["python", FLOW_SCRIPT, "--table", NB.TILE_TABLE, "--out", "common/03-flow/results/flow"],
                        writes, {"notebook": "common/03-flow/notebooks/03-flow.ipynb",
                                 "key": hashing.step_key(row["cell_sha256"], 0),
                                 "cell_sha256": row["cell_sha256"], "reads": []}, script=FLOW_SCRIPT)
    NB.write_runfile(flow_nb, [{"cell": FLOW_STEP, "command": "python scripts/flow.py", "record": FLOW_RECORD,
                                "reads": [FLOW_SCRIPT, NB.TILE_TABLE], "needs": [NB.TILE_TABLE],
                                "writes": writes}], clean=True, root=root)
    # the panel as a Display item
    from cartoagent import items as I
    with Image.open(root / NB.PANEL_PNG) as im:
        size = list(im.size)
    pixels = I.pixel_digest(root / NB.PANEL_PNG)[0]
    (root / PANEL_CAPTION).write_text("The two tiles side by side.\n")
    item = {"format": "cartoagent display item", "format_version": 2, "name": ITEM_NAME, "title": None,
            "figure": None, "added": NB.CLEAN_DATE, "notebook": "notebooks/01-panel.ipynb",
            "image": {"file": "results/panel.panel.png", "sha256": sha256(root / NB.PANEL_PNG),
                      "pixel_sha256": pixels, "size_px": size},
            "files": [{"path": "results/panel.panel.pdf", "sha256": sha256(root / NB.PANEL_PDF)}],
            "status": "verified",
            "made_from": {"code_sha256": hashing.code_sha256(hashing.read(base.panel_nb)),
                          "reads": [{"path": p, "sha256": sha256(root / p)} for p in (NB.TILE_A, NB.TILE_B)],
                          "needs": [], "datasets": []},
            "record": "results/panel.panel.plot.provenance.json",
            "checks": [{"date": NB.CLEAN_DATE, "result": "verified", "pixels_differ": 0,
                        "pixels_total": size[0] * size[1], "common": "on disk"}]}
    (root / PANEL_ITEM).write_text(json.dumps(item, indent=2) + "\n")
    # a Judgement file and its Record
    (root / "names").mkdir()
    (root / NAMES).write_text("tile\tname\tstatus\na\tTile A\tapproved\nb\tTile B\tapproved\n")
    (root / NAMES_RECORD).write_text(json.dumps({
        "cartoagent_version": NB.__version__, "argv": ["cartoagent", "annotate", "apply", "--names-out", NAMES],
        "cwd": ".", "time": NB.CLEAN_DATE,
        "inputs": {"evidence": FLOW_TABLE, "evidence_sha256": sha256(root / FLOW_TABLE)},
        "outputs": [NAMES], "params": {}, "record_version": 2,
        "notes": "stand-in written by tests/helpers/summary.py"}, indent=2) + "\n")
    summary = root / "summary"
    for sub in ("notebooks", "scripts", "results"):
        (summary / sub).mkdir(parents=True)
    from cartoagent.notebook import layout
    layout.cache_dir(summary)
    fx = SummaryFixture(root=root, base=base, flow=flow, flow_nb=flow_nb, summary=summary,
                        notebook=summary / "notebooks" / "summary.ipynb")
    fx.notebooks = [base.tiles_nb, base.loose_nb, flow_nb, base.panel_nb, fx.notebook]
    return fx


def fixture_summary(tmp_path, name="toy", parts=False):
    """The Runbook on the new route (see the module text). The Report notebook has not been run. `parts`:
    claims.yaml also has every optional part of the page (`with_page_parts`)."""
    fx = _base(tmp_path, name)
    fx.claims = fx.summary / shapes.CLAIMS_FILE
    words = with_page_parts(claims_dict()) if parts else claims_dict()
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    NB.write_nb(fx.notebook, SUMMARY_CELLS)
    return fx


def fixture_spec(tmp_path, name="toy", parts=False):
    """The Runbook on today's route, with the same findings as a report.yaml (see the module text). `parts`:
    report.yaml also has every optional part of the page (`with_page_parts`)."""
    fx = _base(tmp_path, name)
    fx.spec = fx.summary / "report.yaml"
    words = with_page_parts(spec_dict()) if parts else spec_dict()
    fx.spec.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    NB.write_nb(fx.notebook, STAND_IN_CELLS)
    return fx


def build_old_route(fx, out=None, **options):
    """`report build` of fx.spec as a library call, with the build time, command, version and commit fixed, so
    that two builds give the same bytes. Returns what cartoagent.report.build returns."""
    from cartoagent import report as R
    keep = R.now_iso
    R.now_iso = lambda: BUILT
    try:
        return R.build(fx.spec, out or fx.summary / "report.html", build_cmd=BUILD_CMD, version=VERSION,
                       git_commit=None, **options)
    finally:
        R.now_iso = keep


# ------------------------------------------------------------------------------------------------ stand-ins

def claims_load(path, problems=None):
    """Stand-in for cartoagent.report.claims.load: the words file as a plain dict with every key of
    shapes.CLAIMS_KEYS present, claims and questions with their defaults filled in. It checks nothing."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    out = {k: raw.get(k) for k in shapes.CLAIMS_KEYS}
    out["context"] = dict(raw.get("context") or {})
    out["sections"] = list(raw.get("sections") or [])
    out["figures"] = {str(k): dict(v or {}) for k, v in (raw.get("figures") or {}).items()}
    out["claims"] = []
    for c in raw.get("claims") or []:
        c = dict(c)
        c["evidence"] = [dict(e) for e in c.get("evidence") or []]
        c["caveats"] = [str(x) for x in c.get("caveats") or []]
        c["next"] = [str(x) for x in c.get("next") or []]
        out["claims"].append(c)
    out["questions"] = [dict({"id": f"q{i + 1}"}, **(q if isinstance(q, dict) else {"text": q}))
                        for i, q in enumerate(raw.get("questions") or [])]
    return out


def claims_quoted(claims, claim_id):
    """Stand-in for cartoagent.report.claims.quoted: the ids a claim (or the entry `lead`) quotes."""
    from cartoagent.report.spec import REF_RE
    texts, out = [], {"numbers": [], "figures": [], "claims": []}
    if claim_id == shapes.LEAD_ID:
        texts = [claims.get("lead")] + [s.get("text") for s in claims.get("sections") or []] \
            + [q.get("text") for q in claims.get("questions") or []]
    else:
        c = next(c for c in claims["claims"] if c["id"] == claim_id)
        texts = [c.get("statement"), c.get("interpretation")] + list(c.get("caveats") or []) \
            + list(c.get("next") or [])
        for e in c.get("evidence") or []:
            texts.append(e.get("note") or e.get("text"))
            if "number" in e:
                out["numbers"].append(str(e["number"]))
            if "item" in e:
                out["figures"].append(str(e["item"]))
    key = {"num": "numbers", "item": "figures", "claim": "claims"}
    for t in texts:
        for kind, rid in REF_RE.findall(str(t or "")):
            out[key[kind]].append(rid)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def check_typed_percentages(where, text):
    """Stand-in for cartoagent.report.spec.check_typed_percentages: today's warning for one text."""
    import re
    from cartoagent.report.spec import _TYPED_PCT, REF_RE
    hits = _TYPED_PCT.findall(re.sub(r"`[^`]*`", "", REF_RE.sub("", str(text or ""))))
    if not hits:
        return []
    return [f"{where}: typed percentage(s) {', '.join(dict.fromkeys(h.replace(' ', '') for h in hits))}; "
            "if a result, cite it as {{num:<id>}} from a TSV row"]


def check_draft_names(item_id, title, caption, records):
    """Stand-in for cartoagent.report.spec.check_draft_names: today's warning for one figure."""
    from cartoagent.report.spec import _used_draft_names
    if "draft names" in f"{title or ''} {caption or ''}".lower():
        return []
    for f in records or ():
        try:
            prov = json.loads(Path(f).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(prov, dict) and _used_draft_names(prov):
            return [f"item {item_id}: drawn with draft names ({Path(f).name}) but its caption does not say "
                    "\"draft names\""]
    return []


def check_display_item(base, item_id, image, shown=None, items=None):
    """Stand-in for cartoagent.report.spec.check_display_item: today's warning for one image, for the two
    cases the fixture has (not a Display item; a Display item that is not verified)."""
    from cartoagent import items as I
    base, image = Path(base), Path(image)
    shown = shown if shown is not None else image.resolve().relative_to(base.resolve()).as_posix()
    if not (base / "runbook.yaml").is_file() or not image.is_file():
        return []
    d = I.item_for_image(base, image, I.list_items(base) if items is None else items)
    if d is None:
        return [f"item {item_id}: {shown} is not a display item; make it one with `cartoagent figures add "
                "<its source image>` so that it can be rebuilt without an agent"]
    if d.get("status") != "verified":
        return [f"item {item_id}: display item {d['name']} is {d.get('status', 'unchecked')} "
                f"(`{I._cmd('verify', d)}`)"]
    return []
