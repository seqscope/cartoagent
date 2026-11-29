"""Tiny notebooks and a small notebook-layout Runbook for the notebook tests. Standard library plus Pillow; no
kernel, no network, no Dataset.

    from helpers import notebooks as NB
    NB.write_nb(path, ["nb = notebook(needs=[], makes=[])", ("md", "a note"), "nb.step('info', out='cache/x')"])
    fx = NB.fixture_runbook(tmp_path)              # a Runbook whose status is "up to date", made without a kernel
    NB.write_runfile(fx.tiles_nb, [{"cell": 2, "command": "python scripts/tiles.py", "writes": [...]}])

write_nb(path, cells)       nbformat 4.5 JSON. A cell is code text, ("md", text), ("code", text) or a whole cell
                            dict. Cell ids are c0, c1, ... so two calls with the same cells give the same file.
fixture_runbook(tmp, made=True, name="toy")
                            <tmp>/<name>/ with runbook.yaml and three units:
                              common/01-tiles   scripts/tiles.py draws results/tiles.a.png, tiles.b.png and
                                                tiles.tsv from --seed and --size and calls record.write
                              common/02-loose   exploration: scripts/loose.py writes results/loose.tsv (rows from
                                                -n or --n); nothing reads it
                              items/01-panel    its notebook runs `plot panel` on the two PNGs of 01-tiles
                                                (results/panel.panel.png and .pdf)
                            made=True also writes every result (the tiles and loose files with the same code the
                            scripts run, so their bytes are those of a real run; the panel image and the Records
                            are stand-ins) and the three run files with write_runfile, all steps clean.
                            made=False leaves results/ empty and writes no run file (a Runbook never run).
store_outputs(path)         the notebook file as a run of the whole notebook leaves it: every code cell numbered
                            and with an output (one line of text where it had none). clear_outputs(path) is the
                            opposite: a notebook written and never run. number_cells(path) only numbers the
                            code cells and leaves their outputs as they are.
write_runfile(notebook, steps, clean=True, root=None, last_failure=None, outputs=None)
                            the run file beside a notebook, in the agreed shape
                            (cartoagent.notebook.runfile_problems), with hashes of the notebook and the files as
                            they are on disk now. With a clean block the notebook file also gets its stored
                            outputs (store_outputs), as a run of the whole notebook leaves them; outputs=False
                            leaves the file as it is. Each step is a dict:
                              cell      index of the step's cell in the notebook (hashes are taken from it), or
                                        give cell_sha256 and context_sha256 yourself
                              n         number of the helper call inside the cell (default 0)
                              command   text, e.g. "cartoagent plot panel"
                              record    path of the Record, or None
                              reads, needs, writes   paths relative to the Runbook (hashed now), or ready
                                        {path, sha256, size} dicts
                              datasets  ready [{alias, sha256}] dicts (default [])
                              clean     default: whether the run file gets a clean block
                            clean: True (a clean block for the code as it is now), False or None (never run
                            clean), or a dict of fields that replace those of the clean block.
"""

import hashlib
import inspect
import json
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from cartoagent import __version__
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing
from cartoagent.notebook import layout

CLEAN_DATE = "2026-11-15T10:02:11"
SEED, SIZE, ROWS = 1, 24, 3


# ------------------------------------------------------------------------------------------------ notebooks

def _cell(i, c):
    if isinstance(c, dict):
        cell = dict(c)
        cell.setdefault("id", f"c{i}")
        cell.setdefault("metadata", {})
        if cell.get("cell_type") == "code":
            cell.setdefault("outputs", [])
            cell.setdefault("execution_count", None)
        return cell
    kind, text = ("code", c) if isinstance(c, str) else c
    source = text.splitlines(keepends=True)
    if kind in ("md", "markdown"):
        return {"cell_type": "markdown", "id": f"c{i}", "metadata": {}, "source": source}
    if kind == "raw":
        return {"cell_type": "raw", "id": f"c{i}", "metadata": {}, "source": source}
    return {"cell_type": "code", "id": f"c{i}", "metadata": {}, "execution_count": None, "outputs": [],
            "source": source}


def write_nb(path, cells):
    """Write a notebook (nbformat 4.5) with these cells and return its path."""
    nb = {"cells": [_cell(i, c) for i, c in enumerate(cells)],
          "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                       "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


# ------------------------------------------------------------------------------------------------ run files

def find_root(path):
    """The Runbook folder (the one with runbook.yaml) above a path."""
    for p in Path(path).resolve().parents:
        if (p / "runbook.yaml").is_file():
            return p
    raise ValueError(f"no runbook.yaml above {path}")


def file_entry(root, f):
    """{path, sha256, size} of a file given relative to the Runbook (hashed as it is now), or f itself when it
    is already such a dict."""
    if isinstance(f, dict):
        return dict(f)
    p = Path(root) / f
    data = p.read_bytes()
    return {"path": Path(f).as_posix(), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


RAN_TEXT = "ran\n"        # what `store_outputs` puts under a cell that had no output


def store_outputs(path):
    """Make the notebook file look as a run of the whole notebook leaves it, without a kernel: every code cell
    that holds code gets a number, and one line of printed text when it has no output yet. The code is not
    touched, so every hash of the notebook stays what it was. Returns the path."""
    path = Path(path)
    nb = json.loads(path.read_text(encoding="utf-8"))
    n = 0
    for cell in nb["cells"]:
        source = cell.get("source")
        if cell.get("cell_type") != "code" or not "".join(source if isinstance(source, list) else [source or ""]).strip():
            continue
        n += 1
        if cell.get("execution_count") is None:
            cell["execution_count"] = n
        if not cell.get("outputs"):
            cell["outputs"] = [{"output_type": "stream", "name": "stdout", "text": [RAN_TEXT]}]
    path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def number_cells(path):
    """Give every code cell that holds code a number, as a run does, and leave the outputs as they are (a cell
    that prints nothing is numbered and empty). Returns the path."""
    path = Path(path)
    nb = json.loads(path.read_text(encoding="utf-8"))
    n = 0
    for cell in nb["cells"]:
        source = cell.get("source")
        if cell.get("cell_type") != "code" or not "".join(source if isinstance(source, list) else [source or ""]).strip():
            continue
        n += 1
        if cell.get("execution_count") is None:
            cell["execution_count"] = n
    path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def clear_outputs(path):
    """The opposite of `store_outputs`: no cell has a number or an output (a notebook written and never run,
    or one whose outputs were cleared in an editor). Returns the path."""
    path = Path(path)
    nb = json.loads(path.read_text(encoding="utf-8"))
    for cell in nb["cells"]:
        if cell.get("cell_type") == "code":
            cell["execution_count"], cell["outputs"] = None, []
    path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_runfile(notebook, steps, clean=True, root=None, last_failure=None, outputs=None):
    """Write notebooks/<stem>.run.json for `notebook` (see the module text) and return the object written.
    outputs: whether the notebook file also gets the stored outputs of that run (`store_outputs`); default:
    when the run file gets a clean block, as a run of the whole notebook stores them."""
    notebook = Path(notebook)
    root = Path(root).resolve() if root is not None else find_root(notebook)
    if bool(clean) if outputs is None else outputs:
        store_outputs(notebook)
    nb = hashing.read(notebook)
    rows = {r["index"]: r for r in hashing.cells(nb)}
    entries = []
    for s in steps:
        if "cell" in s:
            row = rows[s["cell"]]
            cell_sha, ctx_sha = row["cell_sha256"], row["context_sha256"]
        else:
            cell_sha, ctx_sha = s["cell_sha256"], s["context_sha256"]
        entries.append({
            "key": hashing.step_key(cell_sha, s.get("n", 0)),
            "cell_sha256": cell_sha, "context_sha256": ctx_sha,
            "clean": bool(s["clean"]) if "clean" in s else bool(clean),
            "command": s.get("command", "cartoagent info"),
            "record": s.get("record"),
            "reads": [file_entry(root, f) for f in s.get("reads", ())],
            "needs": [file_entry(root, f) for f in s.get("needs", ())],
            "writes": [file_entry(root, f) for f in s.get("writes", ())],
            "datasets": [dict(d) for d in s.get("datasets", ())],
        })
    block = None
    if clean:
        block = {"ok": True, "date": CLEAN_DATE, "code_sha256": hashing.code_sha256(nb), "seconds": 1,
                 "cartoagent": {"version": __version__, "commit": None}}
        if isinstance(clean, dict):
            block.update(clean)
    obj = {"format": NBK.RUN_FORMAT, "format_version": NBK.RUN_FORMAT_VERSION,
           "notebook": notebook.resolve().relative_to(root).as_posix(),
           "steps": entries, "clean": block, "last_failure": last_failure}
    out = notebook.with_name(notebook.stem + NBK.RUN_SUFFIX)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8")
    tmp.replace(out)
    return obj


def read_runfile(notebook):
    """The run file beside a notebook, or None."""
    p = Path(notebook).with_name(Path(notebook).stem + NBK.RUN_SUFFIX)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


# ------------------------------------------------------------------------------------------------ the scripts

def make_tiles(prefix, seed, size):
    """Draw <prefix>.a.png and <prefix>.b.png (size x size pixels, colours from the seed) and <prefix>.tsv
    (one row per tile); return the three paths."""
    import random
    from pathlib import Path
    from PIL import Image
    rng = random.Random(seed)
    outs, rows = [], []
    for name in ("a", "b"):
        img = Image.new("RGB", (size, size))
        pixels = [(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(size * size)]
        img.putdata(pixels)
        path = Path(f"{prefix}.{name}.png")
        img.save(path)
        outs.append(path)
        rows.append(f"{name}\t{size}\t{sum(p[0] for p in pixels)}")
    table = Path(f"{prefix}.tsv")
    table.write_text("tile\tsize\tred_sum\n" + "\n".join(rows) + "\n")
    return outs + [table]


def make_loose(prefix, n):
    """Write <prefix>.tsv with n rows; return its path in a list."""
    from pathlib import Path
    table = Path(f"{prefix}.tsv")
    table.write_text("row\tsquare\n" + "".join(f"{i}\t{i * i}\n" for i in range(n)))
    return [table]


def _script(doc, func, options, call, params):
    """The text of a saved script around one of the two functions above: options from the command line, the
    function, then record.write."""
    # an option with a one-letter name also takes the short form (-n), which is how the cell helper writes n=3
    adds = "\n".join('    ap.add_argument(' + (f'"-{name}", ' if len(name) == 1 else "")
                     + f'"--{name}", type={typ}, default={default!r})' for name, typ, default in options)
    return (f'"""{doc}"""\n'
            "import argparse\n"
            "from pathlib import Path\n\n"
            "from cartoagent import record\n\n\n"
            + inspect.getsource(func)
            + "\n\ndef main():\n"
              "    ap = argparse.ArgumentParser()\n"
            + adds + "\n"
              '    ap.add_argument("--out", required=True)\n'
              "    a = ap.parse_args()\n"
              "    Path(a.out).parent.mkdir(parents=True, exist_ok=True)\n"
              f"    outs = {call}\n"
              f"    record.write(a.out, outputs=outs, params={params}, script=__file__)\n\n\n"
              'if __name__ == "__main__":\n'
              "    main()\n")


TILES_SCRIPT = _script("Draw two small tiles and a table of them. Values to change come from the options.",
                       make_tiles, [("seed", "int", SEED), ("size", "int", SIZE)],
                       "make_tiles(a.out, a.seed, a.size)", '{"seed": a.seed, "size": a.size}')
LOOSE_SCRIPT = _script("Write a small table. Nothing reads it.", make_loose, [("n", "int", ROWS)],
                       "make_loose(a.out, a.n)", '{"n": a.n}')


# ------------------------------------------------------------------------------------------------ the fixture

TILE_A = "common/01-tiles/results/tiles.a.png"
TILE_B = "common/01-tiles/results/tiles.b.png"
TILE_TABLE = "common/01-tiles/results/tiles.tsv"
LOOSE_TABLE = "common/02-loose/results/loose.tsv"
PANEL_PNG = "items/01-panel/results/panel.panel.png"
PANEL_PDF = "items/01-panel/results/panel.panel.pdf"

TILES_CELLS = [
    ("md", "# Tiles\n\nTwo small tiles and a table, for the item."),
    textwrap.dedent("""\
        from cartoagent.nb import notebook

        nb = notebook(
            needs=[],
            makes=[
                "results/tiles.a.png",
                "results/tiles.b.png",
                "results/tiles.tsv",
            ],
        )"""),
    f"SEED = {SEED}\nSIZE = {SIZE}",
    'nb.script("scripts/tiles.py", seed=SEED, size=SIZE, out="results/tiles")',
    'nb.table("results/tiles.tsv")',
]
LOOSE_CELLS = [
    textwrap.dedent("""\
        from cartoagent.nb import notebook

        nb = notebook(needs=[], makes=["results/loose.tsv"])"""),
    f'nb.script("scripts/loose.py", n={ROWS}, out="results/loose")',
]
PANEL_CELLS = [
    ("md", "# Panel\n\nThe two tiles side by side."),
    textwrap.dedent("""\
        from cartoagent.nb import notebook

        nb = notebook(
            needs=[
                "../../common/01-tiles/results/tiles.a.png",
                "../../common/01-tiles/results/tiles.b.png",
            ],
            makes=[
                "results/panel.panel.png",
                "results/panel.panel.pdf",
            ],
        )"""),
    textwrap.dedent("""\
        nb.step("plot panel", "../../common/01-tiles/results/tiles.a.png",
                "../../common/01-tiles/results/tiles.b.png", titles="a,b", out="results/panel")"""),
    'nb.show("results/panel.panel.png")',
]
TILES_STEP, LOOSE_STEP, PANEL_STEP = 3, 1, 2        # index of the cell that makes files, in each notebook
PANEL_ARGS = ["plot", "panel", "../../common/01-tiles/results/tiles.a.png",
              "../../common/01-tiles/results/tiles.b.png", "--titles", "a,b", "--out", "results/panel"]


@dataclass
class Fixture:
    root: Path                       # the Runbook folder
    tiles: Path                      # common/01-tiles
    loose: Path                      # common/02-loose (exploration)
    panel: Path                      # items/01-panel
    tiles_nb: Path
    loose_nb: Path
    panel_nb: Path
    notebooks: list = field(default_factory=list)

    def rel(self, path):
        return Path(path).resolve().relative_to(self.root).as_posix()


def _unit(root, rel):
    """The folders of a unit as `notebook new` makes them: notebooks/, scripts/, results/, and the link `cache`
    to <runbook>/cache/<rel> (ADR 0021)."""
    unit = root / rel
    for sub in NBK.UNIT_KEPT_FOLDERS:
        (unit / sub).mkdir(parents=True, exist_ok=True)
    layout.cache_dir(unit)
    return unit


def _stand_in_record(root, path, argv, outputs, step, script=None):
    """A small Record with the keys the notebook code reads (argv, outputs, step, script), paths relative to
    the Runbook. It stands in for the Record a real step writes."""
    rec = {"cartoagent_version": __version__, "argv": argv, "cwd": ".", "inputs": {}, "outputs": outputs,
           "params": {}, "notes": "stand-in written by tests/helpers/notebooks.py", "record_version": 2,
           "output_checksums": [file_entry(root, o) for o in outputs], "step": step}
    if script is not None:
        rec["script"] = {"path": script, "sha256": hashlib.sha256((root / script).read_bytes()).hexdigest(),
                         "role": "build"}
    (root / path).write_text(json.dumps(rec, indent=2) + "\n")


def _stand_in_panel(root):
    """The item's image without running `plot panel`: the two tiles side by side, and a one-line PDF."""
    from PIL import Image
    a, b = Image.open(root / TILE_A), Image.open(root / TILE_B)
    img = Image.new("RGB", (a.width + b.width, a.height), "white")
    img.paste(a, (0, 0))
    img.paste(b, (a.width, 0))
    img.save(root / PANEL_PNG)
    (root / PANEL_PDF).write_bytes(b"%PDF-1.4\n% stand-in for the panel\n")


def fixture_runbook(tmp_path, made=True, name="toy"):
    """Build the small notebook-layout Runbook (see the module text) and return a Fixture."""
    root = Path(tmp_path).resolve() / name
    root.mkdir(parents=True)
    (root / "runbook.yaml").write_text(
        f"name: {name}\ntitle: A small notebook Runbook\nsummary: ''\nstatus: draft\ncreated: '2026-11-15'\n"
        "datasets: {}\nnames: {}\nskills: []\n")
    (root / "README.md").write_text(f"# {name}\n\nA small Runbook for the notebook tests.\n")
    tiles, loose, panel = (_unit(root, r) for r in ("common/01-tiles", "common/02-loose", "items/01-panel"))
    (tiles / "scripts" / "tiles.py").write_text(TILES_SCRIPT)
    (loose / "scripts" / "loose.py").write_text(LOOSE_SCRIPT)
    fx = Fixture(root=root, tiles=tiles, loose=loose, panel=panel,
                 tiles_nb=write_nb(tiles / "notebooks" / "01-tiles.ipynb", TILES_CELLS),
                 loose_nb=write_nb(loose / "notebooks" / "02-loose.ipynb", LOOSE_CELLS),
                 panel_nb=write_nb(panel / "notebooks" / "01-panel.ipynb", PANEL_CELLS))
    fx.notebooks = [fx.tiles_nb, fx.loose_nb, fx.panel_nb]
    if made:
        make_results(fx)
    return fx


def make_results(fx):
    """Write every result of the fixture and its three run files, all steps clean, without a kernel."""
    root = fx.root
    make_tiles(fx.tiles / "results" / "tiles", SEED, SIZE)
    make_loose(fx.loose / "results" / "loose", ROWS)
    _stand_in_panel(root)
    plan = [
        (fx.tiles_nb, TILES_STEP, "python scripts/tiles.py", "common/01-tiles/results/tiles.provenance.json",
         ["python", "common/01-tiles/scripts/tiles.py", "--seed", str(SEED), "--size", str(SIZE),
          "--out", "common/01-tiles/results/tiles"],
         ["common/01-tiles/scripts/tiles.py"], [TILE_A, TILE_B, TILE_TABLE], "common/01-tiles/scripts/tiles.py"),
        (fx.loose_nb, LOOSE_STEP, "python scripts/loose.py", "common/02-loose/results/loose.provenance.json",
         ["python", "common/02-loose/scripts/loose.py", "--n", str(ROWS), "--out",
          "common/02-loose/results/loose"],
         ["common/02-loose/scripts/loose.py"], [LOOSE_TABLE], "common/02-loose/scripts/loose.py"),
        (fx.panel_nb, PANEL_STEP, "cartoagent plot panel", "items/01-panel/results/panel.panel.plot.provenance.json",
         ["cartoagent", "plot", "panel", TILE_A, TILE_B, "--titles", "a,b", "--out",
          "items/01-panel/results/panel"],
         [TILE_A, TILE_B], [PANEL_PNG, PANEL_PDF], None),
    ]
    for nb_path, cell, command, record, argv, reads, writes, script in plan:
        row = {r["index"]: r for r in hashing.cells(nb_path)}[cell]
        step = {"notebook": fx.rel(nb_path), "key": hashing.step_key(row["cell_sha256"], 0),
                "cell_sha256": row["cell_sha256"], "reads": []}
        _stand_in_record(root, record, argv, writes, step, script=script)
        write_runfile(nb_path, [{"cell": cell, "command": command, "record": record, "reads": reads,
                                 "writes": writes}], clean=True, root=root)
    return fx
