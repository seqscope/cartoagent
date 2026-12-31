"""Follow-ups to `coloc calls` and `plot coloc` after their first use in a Runbook.

1. `coloc calls` and `figures compose`: their Records name their input files the way every other command does
   (inputs.files), each file found and hashed.
2. One rule decides how many regions a replicated pair needs (exact for 2/3), and `plot coloc` (figure, drawn table,
   caption) agrees with `coloc calls`, also on a calls table written with the share rounded to 0.666667.

Offline: hand-made pairs tables (as in test_coloc)."""

import json
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX
from test_coloc import pairs_row

# ================================================================ synthetic tables

# partner -> [(region, kind)]: 'up' a clear call above x1, 'ns' a testable region without a call
CASES = {
    "31": ["up"] * 4 + ["ns"] * 2,               # 4 of 6: replicated (needs 4)
    "32": ["up"] * 6 + ["ns"] * 3,               # 6 of 9: replicated (needs 6)
    "33": ["up"] * 3 + ["ns"] * 3,               # 3 of 6: not replicated
}
REGIONS = [f"R{i}" for i in range(1, 10)]


def replication_tables():
    """Soft and hard pairs tables of focus 7 against 31, 32, 33 over up to nine regions."""
    S, H = [], []
    for b, kinds in CASES.items():
        for roi, kind in zip(REGIONS, kinds):
            lo, hi = (1.5, 2.6) if kind == "up" else (0.8, 2.6)
            S.append(pairs_row(roi, b, 2.0, lo, hi))
            H.append(pairs_row(roi, b, 1.8, 1.4, 2.2, mode="hard"))
    return pd.DataFrame(S), pd.DataFrame(H)


def write_pairs(folder):
    folder.mkdir(parents=True, exist_ok=True)
    soft, hard = replication_tables()
    soft.to_csv(folder / "x.soft.pairs.tsv", sep="\t", index=False)
    hard.to_csv(folder / "x.hard.pairs.tsv", sep="\t", index=False)
    return folder / "x.soft.pairs.tsv", folder / "x.hard.pairs.tsv"


def _png(path, color, size=(40, 30)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


# ================================================================ 1. Records of coloc calls and figures compose

def test_coloc_calls_and_compose_records_name_files_like_other_commands(tmp_path, run_json):
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    rec = json.loads((tmp_path / "x.coloc-calls.provenance.json").read_text())
    assert isinstance(rec["inputs"], dict)
    files = rec["inputs"]["files"]
    assert [f["file"] for f in files] == [str(soft), str(hard)]
    assert all(len(f["sha256"]) == 64 and f["size"] > 0 for f in files)
    _png(tmp_path / "a.png", "red")
    _png(tmp_path / "b.png", "blue")
    code, p = run_json("figures", "compose", "--row", f"{tmp_path / 'a.png'},{tmp_path / 'b.png'}", "--dpi", "50",
                       "-o", str(tmp_path / "page"))
    assert code == 0, p
    rec = json.loads((tmp_path / "page.compose.provenance.json").read_text())
    assert [f["file"] for f in rec["inputs"]["files"]] == [str(tmp_path / "a.png"), str(tmp_path / "b.png")]
    assert all(len(f["sha256"]) == 64 for f in rec["inputs"]["files"])


# ================================================================ 2. replicated: one rule, exact for 2/3

def test_the_share_is_read_exactly():
    for text in ("2/3", "4/6", "0.667", "0.666667", 0.666667, np.float64(0.666667), 2 / 3, Fraction(2, 3)):
        assert CX.as_share(text) == Fraction(2, 3), text
    assert CX.as_share("0.666666") == Fraction(333333, 500000)       # not the rounding of 2/3: kept as typed
    assert CX.as_share("0.3") == Fraction(3, 10) and CX.as_share("0.5") == Fraction(1, 2)
    assert CX.as_share("1") == 1 and CX.as_share("0.333") == Fraction(1, 3)
    # a two-digit share is the percentage typed, never a nearby fraction (0.55 is close to 6/11, 0.62 to 5/8)
    for text, want in (("0.55", Fraction(11, 20)), ("0.67", Fraction(67, 100)), ("0.62", Fraction(31, 50)),
                       (0.55, Fraction(11, 20)), ("0.33", Fraction(33, 100))):
        assert CX.as_share(text) == want, text
    assert CX.needed(11, "0.55") == 7 and CX.needed(6, "0.67") == 5      # as before this change
    # the share typed while the count was wrong (0.666666) keeps working and is stored as typed
    assert [CX.needed(t, "0.666666") for t in (6, 9)] == [4, 6] and CX.share_text("0.666666") == "0.666666"
    for text in ("2/3", "0.5", "0.75", "0.666666", "1", "7/13"):
        assert CX.as_share(CX.share_text(CX.as_share(text))) == CX.as_share(text)   # written and read back
    assert CX.share_text(Fraction(2, 3)) == "2/3" and CX.share_text(Fraction(1, 2)) == "0.5"
    for bad in ("x", "1/0", "", None):
        with pytest.raises(CX.ColocInputError):
            CX.as_share(bad)
    assert [CX.needed(t, share) for t in (6, 9, 3) for share in ("2/3", 0.666667)] == [4, 4, 6, 6, 2, 2]
    assert CX.is_replicated(4, 0, 6, 0.666667) and CX.is_replicated(6, 0, 9, "0.666667")
    assert not CX.is_replicated(3, 0, 6, 0.666667)


def _expected(rep):
    r = rep.set_index("partner")
    assert r.loc["31", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [6, 4, 4, True]
    assert r.loc["32", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [9, 6, 6, True]
    assert r.loc["33", ["n_testable", "n_clear_up", "needed", "replicated"]].tolist() == [6, 3, 4, False]


def _draw_and_capture(monkeypatch):
    """Keep the text colours of the counts column that `plot coloc` draws."""
    from cartoagent.commands._plot import coloc as PC
    seen = {}
    real = PC.draw

    def spy(cells, summ, *a, **kw):
        fig, W, H, info = real(cells, summ, *a, **kw)
        texts = {t.get_text(): t.get_color() for ax in fig.axes for t in ax.texts}
        seen.update({p: texts.get(t) for p, t in zip(summ["partner"].astype(str), summ["disk_text"])})
        return fig, W, H, info
    monkeypatch.setattr(PC, "draw", spy)
    return seen


@pytest.mark.parametrize("old", [False, True], ids=["as written now", "share rounded to 0.666667"])
def test_table_figure_and_caption_agree_on_replicated(tmp_path, run_json, monkeypatch, old):
    soft, hard = write_pairs(tmp_path)
    code, p = run_json("coloc", "calls", str(soft), str(hard), "--focus", "7", "--radius", "15",
                       "-o", str(tmp_path / "x"))
    assert code == 0, p
    assert sorted(p["result"]["replicated"]) == ["31", "32"]
    assert p["result"]["rules"]["replication_share"] == "2/3"
    calls_path = tmp_path / "x.calls.tsv"
    calls = pd.read_csv(calls_path, sep="\t", dtype=str)
    assert set(calls["replication_share"]) == {"2/3"}                  # reads back exactly
    if old:                                     # as the committed version wrote it
        calls["replication_share"] = "0.666667"
        calls.to_csv(calls_path, sep="\t", index=False)
    rep = pd.read_csv(tmp_path / "x.replication.tsv", sep="\t", dtype={"partner": str})
    _expected(rep)
    seen = _draw_and_capture(monkeypatch)
    code, p = run_json("plot", "coloc", str(calls_path), "-o", str(tmp_path / "fig"))
    assert code == 0, p
    assert sorted(p["result"]["replicated"]) == ["31", "32"]
    assert seen["31"] == "black" and seen["32"] == "black" and seen["33"] != "black"   # text colour in the figure
    drawn = pd.read_csv(tmp_path / "fig.coloc.tsv", sep="\t", dtype={"partner": str})
    counts = drawn[drawn.part == "counts"].set_index("partner")
    assert counts["replicated"].astype(str).str.lower().map({"true": True, "false": False}).to_dict() == \
        rep.set_index("partner")["replicated"].to_dict()                # the drawn table = replication.tsv
    assert counts.loc[["31", "32", "33"], "needed"].tolist() == [4, 6, 4]
    cap = (tmp_path / "fig.coloc.caption.md").read_text()
    assert "2 of 3 partners are replicated" in cap and "at least 2/3 of" in cap


# ================================================================ 4. draft names in the caption

# ================================================================ 8. label modes
