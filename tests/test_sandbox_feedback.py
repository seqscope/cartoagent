"""What a run under a sandbox on a cluster showed: a folder that cannot be written is said plainly, the pages
switch is an option, a free rotation can be smoothed, a line break in a dot plot name stays on one table line,
a manifest build uses this installation's Python, and a script that draws a figure can be given its reason."""

import errno
import os
import sys

import numpy as np
import pandas as pd

from cartoagent import cli, dotplot, figures, orient, runbook


def test_a_folder_that_cannot_be_written_is_not_called_a_bug(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_WORKSPACE", str(tmp_path))
    target = tmp_path / "personal" / "x"
    said = cli._cannot_write(OSError(errno.EROFS, "Read-only file system", str(target)))
    assert said.startswith(f"cannot write {target}: the file system is read-only. Nothing is wrong with the command")
    assert "CARTOAGENT_WORKSPACE" in said and "cartoagent doctor" in said
    other = cli._cannot_write(PermissionError(errno.EACCES, "Permission denied", "/somewhere/else/file"))
    assert "permission was refused" in other and "CARTOAGENT_WORKSPACE" not in other
    assert cli._cannot_write(FileNotFoundError(errno.ENOENT, "No such file", "/x")) is None


def test_the_error_reaches_the_user_as_exit_4(monkeypatch):
    from cartoagent.commands import doctor

    def boom(args):
        raise OSError(errno.EROFS, "Read-only file system", "/net/ro/personal/x")
    monkeypatch.setattr(doctor, "cmd_doctor", boom)
    code, payload = cli.invoke(["doctor", "--offline"])
    assert code == 4 and payload["error"] == "CannotWrite" and "read-only" in payload["message"]


def test_no_pages_is_an_option_and_lasts_one_command(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    seen = {}
    from cartoagent.commands import doctor
    monkeypatch.setattr(doctor, "cmd_doctor", lambda args: seen.update(pages=os.environ.get("CARTOAGENT_PAGES")) or {})
    code, _ = cli.invoke(["--no-pages", "doctor", "--offline"])
    assert code == 0 and seen["pages"] == "off" and "CARTOAGENT_PAGES" not in os.environ


def test_doctor_says_when_a_folder_cannot_be_written(tmp_path):
    from cartoagent.commands import doctor
    assert doctor._can_write(tmp_path) == (True, None)
    assert doctor._can_write(tmp_path / "not" / "there" / "yet") == (True, None)
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        if os.access(locked, os.W_OK):      # running as root: nothing is refused
            return
        ok, why = doctor._can_write(locked)
        assert ok is False and why
    finally:
        locked.chmod(0o700)


def test_a_free_rotation_can_be_smoothed():
    a = np.zeros((40, 60, 3), np.uint8)
    a[:, :30] = (255, 0, 0)
    a[:, 30:] = (0, 0, 255)
    o = orient.Orient.parse("raw", 28)
    plain = o.apply(a)
    o.smooth = 3
    smooth = o.apply(a)
    assert plain.shape == smooth.shape
    colours = lambda x: len(np.unique(x.reshape(-1, 3), axis=0))     # noqa: E731
    assert colours(plain) == 3 and colours(smooth) > 3              # red, blue, black corners; then blends
    q = orient.Orient.parse("rot90")
    q.smooth = 3
    assert np.array_equal(q.apply(a), orient.Orient.parse("rot90").apply(a))   # a quarter turn stays exact
    assert orient.Orient.from_meta({"rotate_cw_deg": 28, "rotate_smooth": 2}).smooth == 2


def test_a_line_break_in_a_name_stays_on_one_table_line(tmp_path):
    t = pd.DataFrame({"block": ["A"], "label": ["x"], "theme": ["Proximal\ntubule"], "gene": ["LRP2"]})
    p = tmp_path / "t.tsv"
    dotplot.breaks_as_text(t).to_csv(p, sep="\t", index=False)
    assert len(p.read_text().splitlines()) == 2 and "Proximal\\ntubule" in p.read_text()
    back = dotplot.text_as_breaks(pd.read_csv(p, sep="\t"))
    assert back["theme"][0] == "Proximal\ntubule" and t["theme"][0] == "Proximal\ntubule"
    assert dotplot.parse_genes(r"Proximal\ntubule:LRP2,CUBN") == [("Proximal\ntubule", ["LRP2", "CUBN"])]


def test_a_manifest_build_runs_this_installation():
    assert figures._own_interpreter(["python", "s.py", "--x"]) == [sys.executable, "s.py", "--x"]
    assert figures._own_interpreter(["cartoagent", "plot", "panel"]) == [sys.executable, "-m", "cartoagent", "plot",
                                                                         "panel"]
    assert figures._own_interpreter(["bash", "run.sh"]) == ["bash", "run.sh"]


def test_a_script_with_a_reason_is_a_note_not_a_warning(tmp_path, monkeypatch):
    from cartoagent.report import export as E
    pairs = [("summary/results/page.png", "/old/machine/rb/summary/scripts/layout.py"),
             ("common/01-a/results/x.png", "common/01-a/scripts/draw.py")]
    monkeypatch.setattr(E, "script_figures", lambda folder: pairs)
    found = []
    meta = {"own_scripts": {"summary/scripts/layout.py": "places finished panels on one page; no command does"}}
    runbook._check_script_figures(tmp_path, found.append, meta)
    by = {i.level: i for i in found}
    assert set(by) == {"note", "warning"}
    assert by["note"].path == "summary/scripts/layout.py" and "places finished panels" in by["note"].message
    assert by["warning"].path == "common/01-a/results/x.png" and "own_scripts" in by["warning"].message
    assert runbook.own_scripts({"own_scripts": [{"script": "a.py", "why": "w"}]}) == {"a.py": "w"}


def test_compose_lays_rows_and_stacks_out_on_one_page(tmp_path):
    from PIL import Image
    from cartoagent.commands._figures import compose as C
    for name, size in (("a", (400, 200)), ("b", (200, 200)), ("c", (200, 100)), ("d", (600, 150))):
        Image.new("RGB", size, "red").save(tmp_path / f"{name}.png")
    f = lambda n: str(tmp_path / f"{n}.png")      # noqa: E731
    boxes, height = C.layout([[[2.0], [1.0, 2.0]], [[4.0]]], 100.0, 2.0)
    (ax, ay, aw, ah), (bx, by, bw, bh), (cx, cy, cw, ch), (dx, dy, dw, dh) = boxes
    assert abs(aw + 2.0 + bw - 100.0) < 1e-6 and abs(dw - 100.0) < 1e-6          # each row fills the width
    assert abs(ah - (bh + 2.0 + ch)) < 1e-6 and abs(bw - cw) < 1e-6              # one row height; a stack's width
    assert abs(aw / ah - 2.0) < 1e-6 and abs(dy - (ah + 2.0)) < 1e-6 and abs(height - (ah + 2.0 + dh)) < 1e-6
    assert C.letters_from("A", 3) == ["A", "B", "C"] and C.letters_from("y", 3) == ["y", "z", "aa"]
    out = tmp_path / "out" / "page"
    code, payload = cli.invoke(["figures", "compose", "--row", f"{f('a')},{f('b')}+{f('c')}", "--row", f("d"),
                                "--letters", "--width-mm", "100", "--max-height-mm", "40", "--dpi", "100",
                                "--format", "png,tif,pdf", "-o", str(out)])
    res = payload["result"]
    assert code == 0 and res["height_mm"] <= 40.0 + 1e-3 and res["width_mm"] < 100.0
    assert [p["letter"] for p in res["panels"]] == ["A", "B", "C", "D"]
    for ext in ("png", "tiff", "pdf", "provenance.json"):
        assert (tmp_path / "out" / f"page.compose.{ext}").is_file()
    with Image.open(tmp_path / "out" / "page.compose.png") as im:
        assert abs(im.size[0] - res["width_mm"] / 25.4 * 100) <= 1
    code, payload = cli.invoke(["figures", "compose", "--row", str(tmp_path / "none.png"), "-o", str(out)])
    assert code == 4 and "image not found" in payload["message"]
