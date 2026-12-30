"""cartoagent/figures.py and `cartoagent figures`, `plot panel` print options, and the display-items k_lists script
(offline: synthetic images, PDFs and manifests; pypdf reads the PDFs back).

Ported from carto-ops-custom tests/test_figure_composite.py, test_paper_build.py and test_paper_style.py."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from PIL import Image, ImageDraw, ImageFont

from cartoagent import figures as F, tools

pypdf = pytest.importorskip("pypdf")

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ---------------------------------------------------------------- letters and Pillow text (figure_composite, figtext)

def test_letters_continue_past_z():
    assert [F.letter_name(i) for i in (0, 1, 25, 26, 27, 36, 51, 52)] == \
        ["A", "B", "Z", "AA", "AB", "AK", "AZ", "BA"]
    assert all(F.letter_index(F.letter_name(i)) == i for i in range(800)) and F.letter_index("P") == 15
    assert F.letters_from("Y", 4) == ["Y", "Z", "AA", "AB"]
    assert F.letters_from("y", 3) == ["y", "z", "aa"]


def test_legend_with_scale_bar_wraps_like_legend_row():
    d = ImageDraw.Draw(Image.new("RGB", (400, 100), "white"))
    f = ImageFont.load_default()
    items = [("Prox1", "#ff00ff"), ("Dcx", "#ffff00")]
    one = F.legend_row(d, 0, 0, 1000, items, f, 8, 6)
    assert F.legend_bar_row(d, 0, 0, 1000, items, f, 8, 6, (30, "200 µm", 2)) == one     # fits one line
    assert F.legend_bar_row(d, 0, 0, 60, items, f, 8, 6, (30, "200 µm", 2)) > one        # bar wraps


def test_long_words_break_to_fit():
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    f = ImageFont.load_default()
    width = d.textlength("Scope-", font=f)
    out = F.split_long_words(d, "Seq-Scope-X (MERSCOPE) liver", f, width)
    assert all(d.textlength(w, font=f) <= width for w in out.split()), out
    assert out.split()[:3] == ["Seq-", "Scope-", "X"], out          # broken after its own hyphens first
    assert out.split()[-1] == "liver"
    assert F.split_long_words(d, "short words", f, 1000) == "short words"
    assert F.wrap(d, "a b c", f, 1000) == ["a b c"]


def test_font_never_fails_and_is_recorded(monkeypatch):
    path, fam = F.font_file()
    assert Path(path).exists() and fam in F.FONT_FAMILIES
    rec = F.font_record(F.mpl_family())
    assert rec["family"] in F.FONT_FAMILIES and rec["arial"] == (rec["family"] == "Arial")
    monkeypatch.setattr(F, "FONT_DIRS", ())                         # no Arial, no Liberation: DejaVu, no error
    path, fam = F.font_file()
    assert fam == "DejaVu Sans" and Path(path).exists()
    assert F.pil_font(20).size == 20


def test_vector_pdf_keeps_text_live(tmp_path):
    """Recorded page -> PDF: text stays text at the PNG's size; images and rects placed."""
    import matplotlib
    ttf = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    f = ImageFont.truetype(str(ttf), 42)                    # 5 pt at 600 dpi
    im = Image.new("RGB", (600, 300), "white")
    d = F.Recorder(im)
    d.rectangle([10, 10, 109, 59], fill="black")
    d.paste(Image.new("RGB", (50, 20), (255, 0, 255)), (20, 20))
    d.text((300, 150), "200 µm", fill="white", font=f, anchor="rd", stroke_width=3, stroke_fill="black")
    d.text((20, 200), "Seq-Scope (3′-mRNA)", fill="black", font=f)
    d.polygon([(5, 5), (50, 5), (50, 40)], outline="white", width=2)
    F.vector_pdf(tmp_path / "x.pdf", im.size, 600, d.ops)
    page = pypdf.PdfReader(str(tmp_path / "x.pdf")).pages[0]
    assert abs(float(page.mediabox.width) - 72) < 0.01 and abs(float(page.mediabox.height) - 36) < 0.01
    m = F.measure_pdf(tmp_path / "x.pdf")
    texts = {s["text"] for s in m["spans"]}
    # depending on how the prime is encoded, pypdf reads that line whole or in two pieces
    joined = " ".join(sorted(texts))
    assert "200 µm" in texts and "Seq-Scope (3" in joined and "-mRNA)" in joined, m["spans"]
    assert all(abs(s["size"] - 5.04) < 0.01 for s in m["spans"])
    assert len(m["images"]) == 1 and m["images"][0]["px"] == 50
    F.vector_pdf(tmp_path / "y.pdf", im.size, 600, d.ops)
    assert _sha(tmp_path / "x.pdf") == _sha(tmp_path / "y.pdf")      # no creation date: the bytes repeat


# ---------------------------------------------------------------- mm pages (paper_style)

def _page(plt, out):
    P = F.Page(plt, 60.0, 40.0, dpi=150, out=str(out))
    b = P.tile(0, 0, 60.0, 40.0, "A", "Label")
    ax = F.image_axes(P, b[0] + 2, b[1] + 6, 30, 30, (0, 10, 0, 10))
    ax.imshow(np.arange(100).reshape(10, 10), extent=(0, 10, 0, 10))
    F.inline_legend(P, 34, 10, [("#ff4d4d", "Edge"), ("#4d9fff", "Plateau", "italic")], 24)
    F.page_scalebar(P, 34, 30, 10, "100 µm")
    P.save("page")


def test_save_is_byte_stable(tmp_path):
    plt = F.setup()                     # any installed family: no Arial skip any more
    a, b = tmp_path / "a", tmp_path / "b"
    _page(plt, a)
    _page(plt, b)
    for ext in ("png", "pdf", "svg"):
        assert _sha(a / f"page.{ext}") == _sha(b / f"page.{ext}"), ext
    pdf = (a / "page.pdf").read_bytes()
    assert b"/CreationDate" not in pdf
    svg = (a / "page.svg").read_text()
    assert "<dc:date>" not in svg and ">Label<" in svg or "Label" in svg     # editable SVG text
    assert F.Page(plt, 10, 10).view(0, 0, shift=2).L("A") == "C"
    plt.close("all")


def test_parse_text_pt():
    assert F.parse_text_pt("label=7, letter=13", {"label": 6, "letter": 11})["letter"] == 13
    for bad in ("size=3", "label", "label=x", "label=0"):
        with pytest.raises(Exception):
            F.parse_text_pt(bad, {"label": 6})


# ---------------------------------------------------------------- manifest numbering (paper_build)

def _man(*figs):
    return {"figures": [dict(f) for f in figs]}


def test_numbers_follow_order_and_parents():
    man = _man({"id": "a", "kind": "main"}, {"id": "a-s", "kind": "supp", "of": "a"},
               {"id": "b", "kind": "main", "draft": True}, {"id": "b-s1", "kind": "supp", "of": "b"},
               {"id": "b-s2", "kind": "supp", "of": "b"})
    assert F.numbers(man) == {"a": "1", "a-s": "S1", "b": "2*", "b-s1": "S2a", "b-s2": "S2b"}


def test_reorder_renumbers_references():
    a, b = {"id": "lens", "kind": "main"}, {"id": "brain", "kind": "main"}
    s = {"id": "lens-s", "kind": "supp", "of": "lens"}
    txt = "See {fig:lens:B} and {fig:lens-s:C}; compare {fig:brain}."
    assert F.resolve_refs(txt, _man(a, s, b)) == "See Fig. 1B and Fig. S1C; compare Fig. 2."
    assert F.resolve_refs(txt, _man(b, a, s)) == "See Fig. 2B and Fig. S2C; compare Fig. 1."
    with pytest.raises(Exception):
        F.resolve_refs("{fig:nope}", _man(a))


def test_draft_star_dropped_in_labels():
    man = _man({"id": "x", "kind": "main", "draft": True})
    assert F.fig_label("x", "D", man) == "Fig. 1D"


def test_manifest_validation(tmp_path):
    bad = {"figures": [{"id": "a", "kind": "main"}, {"id": "a", "kind": "supp", "of": "zz"},
                       {"id": "c", "kind": "main", "parts": [{"source": "built", "file": "x.pdf"}]},
                       {"id": "d", "kind": "main", "text_waiver": {"min_pt": 4}}]}
    probs = F.validate(bad)
    text = " ".join(probs)
    assert "repeated figure ids: a" in text and "`of` must name a main figure" in text
    assert "needs file, build and inputs" in text and "text_waiver needs" in text
    p = tmp_path / "figures.yaml"
    p.write_text(yaml.safe_dump(bad))
    with pytest.raises(Exception) as e:
        F.load(p)
    assert getattr(e.value, "exit_code", None) == 4


# ---------------------------------------------------------------- print checks (pypdf)

def _pdf(path, w_mm, h_mm, text_pt=6.0, img_px=None, img_mm=None):
    """A PDF w x h mm with one text line at text_pt and optionally an image img_px wide placed img_mm wide."""
    import matplotlib
    from matplotlib.figure import Figure
    with matplotlib.rc_context(F.print_rc()):
        fig = Figure(figsize=(w_mm / 25.4, h_mm / 25.4))
        fig.text(0.05, 0.9, "A Panel label", size=text_pt)
        if img_px:
            ax = fig.add_axes([0.05, 0.05, img_mm / w_mm, img_mm / w_mm * h_mm / w_mm])
            ax.imshow(np.random.default_rng(0).random((img_px // 2, img_px)), interpolation="none", aspect="auto")
            ax.set_axis_off()
        F.save_exact(fig, str(path)[:-4], dpi=300, formats=("pdf", "png"), native_pdf_images=True, close=False)
    return path


def _manifest(tmp_path, figs, **extra):
    man = {"title": "Test figures", "figures": figs, **extra}
    p = tmp_path / "figures.yaml"
    p.write_text(yaml.safe_dump(man, sort_keys=False))
    return p


def test_check_fails_small_text_and_low_dpi(tmp_path):
    (tmp_path / "results").mkdir()
    _pdf(tmp_path / "results/good.pdf", 120, 60, text_pt=6.0, img_px=600, img_mm=40)      # 381 dpi
    _pdf(tmp_path / "results/tiny.pdf", 120, 60, text_pt=4.0)
    _pdf(tmp_path / "results/coarse.pdf", 120, 60, text_pt=6.0, img_px=236, img_mm=40)    # 150 dpi
    _pdf(tmp_path / "results/wide.pdf", 200, 60, text_pt=6.0)
    Image.new("RGB", (300, 150), "white").save(tmp_path / "results/raster.png", dpi=(300, 300))
    figs = [{"id": n, "kind": "main", "parts": [{"source": "external", "file": f"results/{n}.{ext}"}]}
            for n, ext in (("good", "pdf"), ("tiny", "pdf"), ("coarse", "pdf"), ("wide", "pdf"), ("raster", "png"))]
    man = F.load(_manifest(tmp_path, figs))
    res = {f["id"]: F.check_figure(man, f) for f in man["figures"]}
    msgs = {k: " | ".join(m for _, iss, _ in v for _, m in iss) for k, v in res.items()}
    assert F.verdict(res["good"]) in ("pass", "WARN"), msgs["good"]           # WARN only when Arial is missing
    assert res["good"][0][2]["min_pt"] == pytest.approx(6.0, abs=0.01) and res["good"][0][2]["min_dpi"] >= 300
    assert F.verdict(res["tiny"]) == "FAIL" and "below 5 pt" in msgs["tiny"]
    assert res["tiny"][0][2]["min_pt"] == pytest.approx(4.0, abs=0.01)
    assert F.verdict(res["coarse"]) == "FAIL" and "dpi at print (< 300)" in msgs["coarse"]
    assert 140 <= res["coarse"][0][2]["min_dpi"] <= 160
    assert F.verdict(res["wide"]) == "FAIL" and "content box" in msgs["wide"] and "shrunk" in msgs["wide"]
    assert F.verdict(res["raster"]) == "FAIL" and "no vector text" in msgs["raster"]
    # the owner's waiver lowers the floor for that figure only
    man["figures"][1]["text_waiver"] = {"min_pt": 4.0, "note": "owner, 2026-11-04: dense axis labels"}
    assert F.verdict(F.check_figure(man, man["figures"][1])) != "FAIL"


def _wrap_in_form(src, dst, extra=b"", missing_xobject=False):
    """dst: one page that paints src's page through one Form XObject (/Fm0 Do), as Illustrator, Inkscape, cairo
    and pdfpages exports do; extra: content appended to the page (e.g. an inline image)."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject
    pg = PdfReader(str(src)).pages[0]
    w = PdfWriter()
    page = w.add_blank_page(float(pg.mediabox.width), float(pg.mediabox.height))
    form = DecodedStreamObject()
    form.set_data(pg.get_contents().get_data())
    form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                 NameObject("/BBox"): ArrayObject([FloatObject(v) for v in pg.mediabox]),
                 NameObject("/Matrix"): ArrayObject([FloatObject(v) for v in (1, 0, 0, 1, 0, 0)]),
                 NameObject("/Resources"): pg["/Resources"].get_object().clone(w)})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject("/Fm0"): w._add_object(form)})})
    c = DecodedStreamObject()
    c.set_data(b"q /Fm0 Do Q" + (b" /Fm9 Do" if missing_xobject else b"") + extra)
    page[NameObject("/Contents")] = w._add_object(c)
    w.write(str(dst))
    return dst


def test_check_measures_images_in_forms_and_inline(tmp_path):
    (tmp_path / "results").mkdir()
    _pdf(tmp_path / "coarse.pdf", 120, 60, text_pt=6.0, img_px=236, img_mm=40)            # 150 dpi
    _wrap_in_form(tmp_path / "coarse.pdf", tmp_path / "results/form.pdf")
    _pdf(tmp_path / "good.pdf", 120, 60, text_pt=6.0)
    # an inline image 59 px wide painted 40 mm wide: 37 dpi
    inline = (b" q 113.386 0 0 20 10 10 cm BI /W 59 /H 2 /BPC 8 /CS /G ID " + bytes(118) + b"\nEI Q")
    _wrap_in_form(tmp_path / "good.pdf", tmp_path / "results/inline.pdf", extra=inline)
    _wrap_in_form(tmp_path / "good.pdf", tmp_path / "results/unread.pdf", missing_xobject=True)
    figs = [{"id": n, "kind": "main", "parts": [{"source": "external", "file": f"results/{n}.pdf"}]}
            for n in ("form", "inline", "unread")]
    man = F.load(_manifest(tmp_path, figs))
    res = {f["id"]: F.check_figure(man, f) for f in man["figures"]}
    msgs = {k: " | ".join(m for _, iss, _ in v for _, m in iss) for k, v in res.items()}
    m = F.measure_pdf(tmp_path / "results/form.pdf")
    assert [i["px"] for i in m["images"]] == [236] and m["spans"][0]["size"] == pytest.approx(6.0, abs=0.01)
    assert F.verdict(res["form"]) == "FAIL" and "dpi at print (< 300)" in msgs["form"]
    assert 140 <= res["form"][0][2]["min_dpi"] <= 160
    assert F.verdict(res["inline"]) == "FAIL" and 30 <= res["inline"][0][2]["min_dpi"] <= 45
    assert F.verdict(res["unread"]) == "WARN"
    assert "not fully measured" in msgs["unread"] and "Fm9" in msgs["unread"]


def test_caption_lookup_for_kind_and_dotted_names(tmp_path):
    (tmp_path / "overview.caption.md").write_text("item\n")
    assert F.caption_for(tmp_path / "overview.panel.pdf") == tmp_path / "overview.caption.md"
    (tmp_path / "overview.panel.caption.md").write_text("part\n")
    assert F.caption_for(tmp_path / "overview.panel.pdf") == tmp_path / "overview.panel.caption.md"
    (tmp_path / "fig.caption.md").write_text("other\n")
    assert F.caption_for(tmp_path / "fig.v2.pdf") is None                   # .v2 is not a plot kind
    (tmp_path / "fig.v2.caption.md").write_text("v2\n")
    assert F.caption_for(tmp_path / "fig.v2.png") == tmp_path / "fig.v2.caption.md"


def test_cli_check_exit_4_and_status(tmp_path, run_json):
    (tmp_path / "results").mkdir()
    _pdf(tmp_path / "results/tiny.pdf", 120, 60, text_pt=4.0)
    p = _manifest(tmp_path, [{"id": "small", "kind": "main", "title": "Small text",
                              "parts": [{"source": "external", "file": "results/tiny.pdf"}]}])
    code, res = run_json("figures", "check", "--manifest", str(p))
    assert code == 4 and res["result"]["fails"] == 1
    assert res["result"]["figures"][0]["verdict"] == "FAIL"
    code, res = run_json("figures", "status", "--manifest", str(tmp_path), "--write")
    assert code == 0, res
    row = res["result"]["figures"][0]
    assert row["number"] == "1" and row["check"].startswith("FAIL") and row["next"] == "owner review (not approved)"
    assert "| 1 | `small` |" in (tmp_path / "results/figures/STATUS.md").read_text()
    code, res = run_json("figures", "label", "small", "B", "--manifest", str(p))
    assert code == 0 and res["result"]["label"] == "Fig. 1B"


# ---------------------------------------------------------------- build record, stale detection, assembly, legends

MAKE = """import sys
import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
src, out = sys.argv[1], sys.argv[2]
n = open(src).read().strip()
fig = Figure(figsize=(100 / 25.4, 40 / 25.4))
fig.text(0.05, 0.6, "A  value " + n, size=7)
fig.savefig(out, metadata={"CreationDate": None})
fig.savefig(out[:-4] + ".png", dpi=150)
"""


def test_build_stale_assemble_legends(tmp_path, run_json):
    (tmp_path / "data").mkdir()
    (tmp_path / "script").mkdir()
    (tmp_path / "results").mkdir()
    (tmp_path / "data/value.txt").write_text("1\n")
    (tmp_path / "script/make.py").write_text(MAKE)
    _pdf(tmp_path / "results/supp.pdf", 150, 80, text_pt=6.0)
    (tmp_path / "results/overview.caption.md").write_text("Overview of the tissue; detail in {fig:detail:C}.\n")
    (tmp_path / "legends.md").write_text("## Detail\nA magnified view; see {fig:overview:A}.\n\n## Other\nx\n")
    build = f"{sys.executable} script/make.py data/value.txt results/overview.pdf"
    figs = [{"id": "overview", "kind": "main", "title": "Overview",
             "parts": [{"source": "built", "file": "results/overview.pdf", "build": build,
                        "inputs": ["data/value.txt", "script/make.py"]}], "approved": "2026-11-04 (owner)"},
            {"id": "detail-s", "kind": "supp", "of": "overview", "parts": [{"source": "external",
                                                                            "file": "results/supp.pdf"}],
             "legend": {"file": "legends.md", "section": "Detail"}},
            {"id": "detail", "kind": "main", "hold": "waiting for the owner's schematic", "use": "scheme",
             "parts": [{"source": "built", "file": "results/detail.pdf", "inputs": ["data/value.txt"],
                        "build": f"{sys.executable} script/make.py data/value.txt results/detail.pdf"}]}]
    p = _manifest(tmp_path, figs)
    man = F.load(p)
    assert F.freshness(man, man["figures"][0], F.load_record(man)) == "unrecorded"
    code, res = run_json("figures", "build", "--stale", "--manifest", str(p))
    assert code == 0, res
    assert [b["status"] for b in res["result"]["built"]] == ["built", "hold"]
    assert (tmp_path / "results/overview.pdf").exists()
    man = F.load(p)
    assert F.freshness(man, man["figures"][0], F.load_record(man)) == "ok"
    (tmp_path / "data/value.txt").write_text("2\n")                     # an input changed
    assert F.freshness(man, man["figures"][0], F.load_record(man)) == "stale"
    code, res = run_json("figures", "build", "overview", "--manifest", str(p))
    assert code == 0 and F.freshness(man, man["figures"][0], F.load_record(man)) == "ok"
    code, res = run_json("figures", "record", "overview", "--manifest", str(p))
    assert code == 0 and res["result"]["recorded"] == ["overview#0"]

    code, res = run_json("figures", "assemble", "--manifest", str(p), "--proof")
    assert code == 0, res
    pdf = Path(res["result"]["pdf"])
    r = pypdf.PdfReader(str(pdf))
    assert len(r.pages) == 3
    assert abs(float(r.pages[0].mediabox.width) - 190.5 * 72 / 25.4) < 0.01
    heads = [pg.extract_text() for pg in r.pages]
    assert "Figure 1" in heads[0] and "value 2" in heads[0] and "Figure S1" in heads[1] and "Figure 2" in heads[2]
    assert [q["header"] for q in res["result"]["pages"]] == ["Figure 1", "Figure S1", "Figure 2"]
    # the placed part keeps its print size: 7 pt text stays 7 pt on the assembled page
    m = F.measure_pdf(pdf, 0)
    assert any(abs(s["size"] - 7) < 0.01 and "value" in s["text"] for s in m["spans"])
    first = _sha(pdf)
    code, res = run_json("figures", "assemble", "--manifest", str(p))
    assert code == 0 and _sha(pdf) == first                           # the same bytes on every run
    proofs = sorted((tmp_path / "results/figures/proof").glob("page_*.png"))
    assert len(proofs) == 3 and Image.open(proofs[0]).size == (round(190.5 / 25.4 * 150), round(254 / 25.4 * 150))

    code, res = run_json("figures", "legends", "--manifest", str(p))
    assert code == 0, res
    text = (tmp_path / "results/figures/legends.md").read_text()
    assert "## Figure 1 | Overview" in text and "detail in Fig. 2C." in text        # from the part's caption.md
    assert "## Figure S1\n" in text and "see Fig. 1A." in text and "\nx\n" not in text
    assert "## Figure 2\n\n(legend not written yet)" in text


def _two(tmp_path, page=None, **fig):
    """The bytes of the PDF, the proofs and the result of `figures assemble` of a 100 x 40 mm part."""
    p = _manifest(tmp_path, [{"id": "a", "kind": "main", "parts": [{"source": "external", "file": "part.pdf"}], **fig}],
                  **({"page": page} if page else {}))
    man = F.load(p)
    res = F.assemble(man, tmp_path / "out.pdf", proof_dir=tmp_path / "proof")
    return (tmp_path / "out.pdf").read_bytes(), Image.open(res["proofs"][0]).convert("RGB"), man


def test_assemble_page_keys(tmp_path):
    _pdf(tmp_path / "part.pdf", 100, 40)
    raw, proof, _ = _two(tmp_path)
    same, proof2, _ = _two(tmp_path, {"margin_mm": {s: 5.25 for s in F.SIDES}, "header_place": "edge"})
    assert same == raw and proof2.tobytes() == proof.tobytes()            # the defaults written out
    # the header of one figure, and its colours
    _, colour, _ = _two(tmp_path, {"header_fill": "#102030"}, header="Panel {num}")
    assert colour.getpixel((colour.width - 2, 1)) == (16, 32, 48)
    assert "Panel 1" in pypdf.PdfReader(str(tmp_path / "out.pdf")).pages[0].extract_text()
    # letter, the tag inside the margins, in the PDF and in the proof
    page = {"size": "letter", "margin_mm": "10,top=4", "header_place": "margin", "header_gap_mm": 1}
    _, im, man = _two(tmp_path, page)
    r = pypdf.PdfReader(str(tmp_path / "out.pdf")).pages[0]
    assert [float(r.mediabox.width), float(r.mediabox.height)] == pytest.approx([612, 792], abs=1e-3)
    tag = next(s for s in F.measure_pdf(tmp_path / "out.pdf")["spans"] if s["text"].startswith("Figure"))
    assert tag["size"] == pytest.approx(8, abs=0.05) and (215.9 - 10 - 20) * F.MM_PT < tag["x"] < (215.9 - 10) * F.MM_PT
    assert (4 + 3.75) * F.MM_PT > 792 - tag["y"] > 4 * F.MM_PT
    k = 150 / 25.4
    grey = (np.asarray(im) == (217, 217, 217)).all(2)
    right, top = round(205.9 * k), round(4 * k)
    assert not grey[:, right:].any()                                      # the last column of the box
    assert np.flatnonzero(grey[:, right - 1]).tolist() == list(range(top, top + round(3.75 * k)))
    rects, scale = F.layout(man, [{"w": 100.0, "h": 50.0}])
    assert scale == 1 and rects[0][1] == pytest.approx((4 + 3.75 + 1) * F.MM_PT)
    # no header: no box, and its room is not kept; a width written beside the size wins
    _, im, man = _two(tmp_path, {"size": "a4", "width_mm": 200, "header_place": "none"})
    assert man["page"]["width_mm"] == 200 and man["page"]["height_mm"] == 297
    assert "Figure" not in pypdf.PdfReader(str(tmp_path / "out.pdf")).pages[0].extract_text()
    assert F.layout(man, [{"w": 100.0, "h": 50.0}], F._tagged(man, man["figures"][0]))[0][0][1] == \
        pytest.approx(5.25 * F.MM_PT)


@pytest.mark.parametrize("page, message", [({"size": "legal"}, "page: size takes letter"),
                                           ({"margin_mm": "x"}, "page: margin_mm takes MM"),
                                           ({"header_place": "left"}, "header_place is one of edge, margin, none"),
                                           ({"header_fill": "nocolour"}, "header_fill 'nocolour' is not a colour")])
def test_manifest_page_is_checked(tmp_path, page, message):
    with pytest.raises(Exception, match=message) as e:
        F.load(_manifest(tmp_path, [], page=page))
    assert e.value.exit_code == 4


def test_build_rejects_shell_syntax():
    with pytest.raises(Exception) as e:
        F.build_commands({"build": "python make.py > out.pdf"})
    assert "shell syntax" in str(e.value)
    assert F.build_commands({"build": ["a b", "c 'd e'"]}) == [["a", "b"], ["c", "d e"]]


# ---------------------------------------------------------------- plot panel print options

def _img(path, seed, size=(400, 300), upp=0.25):
    a = (np.random.default_rng(seed).random((size[1], size[0], 3)) * 255).astype("uint8")
    Image.fromarray(a).save(path)
    Path(f"{path}.json").write_text(json.dumps({"um_per_px": upp, "bounds": [0, 0, size[0] * upp,
                                                                             size[1] * upp]}))
    return str(path)


def test_panel_print_width_letters_text_and_absent(tmp_path, run_json):
    imgs = [_img(tmp_path / f"roi.{n}.png", i, size=(800, 600)) for i, n in enumerate(("prog", "cells", "dapi"))]
    args = ["plot", "panel", *imgs, str(tmp_path / "gone.png"), "--ncol", "2", "--print-width-mm", "89",
            "--letters", "top", "--first-letter", "Y", "--absent-note", "not on this panel",
            "--titles", "Programs,Cells,DAPI,Other", "--text-pt", "label=7,letter=13", "--svg"]
    code, res = run_json(*args, "-o", str(tmp_path / "a"))
    assert code == 0, res
    r = res["result"]
    pdf = tmp_path / "a.panel.pdf"
    page = pypdf.PdfReader(str(pdf)).pages[0]
    assert float(page.mediabox.width) == pytest.approx(89 * 72 / 25.4, abs=0.01)    # exactly the print width
    assert r["size_mm"][0] == pytest.approx(89, abs=0.01)
    assert [x["letter"] for x in r["letters"]] == ["Y", "Z", "AA", "AB"]
    assert r["images"][3]["absent"] and r["images"][3]["panel_mm"] == r["images"][2]["panel_mm"]
    spans = F.measure_pdf(pdf)["spans"]
    size = {s["text"]: round(s["size"], 2) for s in spans}
    assert size["AA"] == 13 and size["Programs"] == 7 and size["not on this panel"] == 6
    assert len(F.measure_pdf(pdf)["images"]) == 3
    assert r["font"]["family"] in F.FONT_FAMILIES
    prov = json.loads((tmp_path / "a.panel.plot.provenance.json").read_text())
    assert prov["params"]["font"]["family"] == r["font"]["family"] and prov["params"]["print_width_mm"] == 89
    if r["font"]["arial"]:
        assert all(s["font"].split("+")[-1].startswith("Arial") for s in spans)
    svg = (tmp_path / "a.panel.svg").read_text()
    assert "Programs" in svg                              # text, not paths (svg.fonttype none)
    code, _ = run_json(*args, "-o", str(tmp_path / "b"))
    assert code == 0
    for ext in ("pdf", "svg", "png"):                      # the same bytes on every run
        assert _sha(tmp_path / f"a.panel.{ext}") == _sha(tmp_path / f"b.panel.{ext}"), ext
    # the print checks accept it: 7 / 13 pt text, 800 px over ~43 mm = ~470 dpi
    man = F.load(_manifest(tmp_path, [{"id": "p", "kind": "main", "parts": [{"source": "external",
                                                                              "file": "a.panel.pdf"}]}]))
    assert F.verdict(F.check_figure(man, man["figures"][0])) in ("pass", "WARN")


def test_panel_print_left_letters_and_missing_image(tmp_path, run_json):
    imgs = [_img(tmp_path / f"r.{n}.png", i) for i, n in enumerate(("a", "b"))]
    code, res = run_json("plot", "panel", *imgs, "--print-width-mm", "120", "--letters", "-o", str(tmp_path / "c"))
    assert code == 0, res
    r = res["result"]
    assert [x["letter"] for x in r["letters"]] == ["a", "b"] and r["text_pt"]["label"] == 7
    assert r["size_mm"][0] == pytest.approx(120, abs=0.01)
    assert sum(m["panel_mm"][0] for m in r["images"]) < 120 - 2      # gap and letter gutters inside the width
    code, res = run_json("plot", "panel", imgs[0], str(tmp_path / "nope.png"), "-o", str(tmp_path / "d"))
    assert code == 4 and "--absent-note" in res["message"]
    code, res = run_json("plot", "panel", imgs[0], "--text-pt", "size=3", "-o", str(tmp_path / "e"))
    assert code == 4


def test_panel_print_style_does_not_leak(tmp_path, run_json):
    import matplotlib
    keys = ("mathtext.fontset", "mathtext.rm", "svg.hashsalt", "font.sans-serif")
    before = {k: matplotlib.rcParams[k] for k in keys}
    img = _img(tmp_path / "r.a.png", 0)
    code, res = run_json("plot", "panel", img, "--print-width-mm", "60", "-o", str(tmp_path / "p"))
    assert code == 0, res
    assert {k: matplotlib.rcParams[k] for k in keys} == before


# ---------------------------------------------------------------- display-items scripts/k_lists.py

def _k_lists():
    path = REPO / "skills" / "display-items" / "scripts" / "k_lists.py"
    spec = importlib.util.spec_from_file_location("k_lists", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_k_lists_on_a_composition_table(tmp_path, capsys):
    kl = _k_lists()
    comp = pd.DataFrame([
        ("glom_1", "t12-f48", 3, 0.50), ("glom_1", "t12-f48", 7, 0.30), ("glom_1", "t12-f48", 9, 0.005),
        ("glom_1", "t12-f48", -1, 0.40), ("glom_2", "t12-f48", 9, 0.20), ("glom_2", "t12-f48", 3, 0.10),
        ("glom_1", "cm-cell", 0, 0.9), ("glom_2", "cm-cell", 2, 0.02), ("glom_2", "cm-cell", 5, 0.001)],
        columns=["roi", "layer", "K", "fraction"])
    res = kl.k_lists(comp, 0.01)
    assert res[(None, "t12-f48")] == [3, 7, 9]               # union over ROIs, by largest share; missing never listed
    assert res[(None, "cm-cell")] == [0, 2]
    res = kl.k_lists(comp, 0.01, layers=["t12-f48"], always={"t12-f48": [11]})
    assert list(res) == [(None, "t12-f48")] and res[(None, "t12-f48")] == [3, 7, 9, 11]
    res = kl.k_lists(comp, 0.01, per_roi=True)
    assert res[("glom_1", "t12-f48")] == [3, 7] and res[("glom_2", "t12-f48")] == [9, 3]
    two = comp.assign(sample="s1")
    two.loc[two["roi"] == "glom_2", "sample"] = "s2"
    assert ("s2/glom_2", "cm-cell") in kl.k_lists(two, 0.01, per_roi=True)
    tsv = tmp_path / "c.composition.tsv"
    comp.to_csv(tsv, sep="\t", index=False)
    assert kl.main([str(tsv), "--layers", "t12-f48", "-o", str(tmp_path / "k.tsv")]) == 0
    assert capsys.readouterr().out.strip() == "t12-f48\t3,7,9"
    assert (tmp_path / "k.tsv").read_text().splitlines() == ["layer\tK", "t12-f48\t3,7,9"]


def test_k_lists_keeps_non_numeric_labels(capsys):
    kl = _k_lists()
    comp = pd.DataFrame([("r1", "groups", "immune", 0.6), ("r1", "groups", "stroma", 0.3),
                         ("r1", "groups", "tiny", 0.001), ("r1", "f", "4", 0.5), ("r1", "f", "-1", 0.5)],
                        columns=["roi", "layer", "K", "fraction"])
    res = kl.k_lists(comp, 0.01, always={"groups": ["tiny"]})
    assert res[(None, "groups")] == ["immune", "stroma", "tiny"] and res[(None, "f")] == [4]
    assert "non-numeric K kept as text in layer(s): groups" in capsys.readouterr().err
