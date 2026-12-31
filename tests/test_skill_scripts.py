"""Skill helper scripts and skill pages: compare-annotations scripts/resolution_summary.py on synthetic composition and
crosstab tables (hand-made with known numbers, and made by cartoagent.summaries so the columns are the ones the
commands write), and a check that every command and option the gradient-profiles, visium-hd, tissue-domains and
annotate-factors skills name exists in the CLI."""

import importlib.util
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import cli, summaries as S

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "compare-annotations" / "reference" / "cartoagent" / "resolution_summary.py"


def _rs():
    spec = importlib.util.spec_from_file_location("resolution_summary", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tsv(df, path):
    df.to_csv(path, sep="\t", index=False)
    return path


def _comp_rows(roi, layer, fracs, coverage, total, sample="s1", names=None):
    lab = coverage * total
    return [{"roi": roi, "layer": layer, "K": k, "name": (names or {}).get(k, f"{layer}_{k}"), "color": "#808080",
             "mass": f * lab, "n_molecules": int(round(f * lab)), "fraction": f, "coverage": coverage,
             "total_count": total, "labeled_mass": lab, "sample": sample, "dataset": "ds"}
            for k, f in enumerate(fracs)]


def _ct_rows(roi, la, lb, joint, sample="s1"):
    """Crosstab rows from a joint matrix (rows = A labels, columns = B labels), as `cartoagent crosstab` derives
    expected, log2oe, frac_of_a and frac_of_b."""
    J = np.asarray(joint, dtype=float)
    rs, cs, tot = J.sum(1), J.sum(0), J.sum()
    rows = []
    for a in range(J.shape[0]):
        for b in range(J.shape[1]):
            exp = rs[a] * cs[b] / tot
            rows.append({"roi": roi, "layer_a": la, "K_a": a, "name_a": f"{la}_{a}", "layer_b": lb, "K_b": b,
                         "name_b": f"{lb}_{b}", "joint": J[a, b], "expected": exp,
                         "log2oe": np.log2((J[a, b] + 0.5) / (exp + 0.5)),
                         "frac_of_a": J[a, b] / rs[a] if rs[a] else np.nan,
                         "frac_of_b": J[a, b] / cs[b] if cs[b] else np.nan, "log10p": np.nan, "total": tot,
                         "both_coverage": 0.8, "sample": sample, "dataset": "ds"})
    return rows


@pytest.fixture()
def tables(tmp_path):
    """Two ROIs; layer 'prog' (4 labels) and 'seg-cell' (2 labels). In r1 the segmentation's label 0 (60%) splits
    over programs 0 (50%) and 1 (40%) and a little 2; program 3 is absent."""
    comp = pd.DataFrame(
        _comp_rows("r1", "prog", [0.45, 0.35, 0.2, 0.0], 0.9, 1000.0)
        + _comp_rows("r1", "seg-cell", [0.6, 0.4], 0.7, 1000.0)
        + _comp_rows("r2", "prog", [0.97, 0.01, 0.02, 0.0], 1.0, 500.0)
        + _comp_rows("r2", "seg-cell", [1.0, 0.0], 0.5, 500.0))
    ct = pd.DataFrame(_ct_rows("r1", "seg-cell", "prog", [[30, 24, 6, 0], [6, 4, 30, 0]])
                      + _ct_rows("r2", "seg-cell", "prog", [[90, 2, 8, 0], [0, 0, 0, 0]]))
    return _tsv(comp, tmp_path / "c.composition.tsv"), _tsv(ct, tmp_path / "x.crosstab.tsv")


def test_summary_numbers(tables):
    rs = _rs()
    comp, _ = tables
    res = rs.resolution_summary([comp], layers=["seg-cell", "prog"])
    s = res["summary"]
    assert list(s.columns) == rs.SUMMARY_COLS
    assert list(zip(s.roi, s.layer)) == [("r1", "seg-cell"), ("r1", "prog"), ("r2", "seg-cell"), ("r2", "prog")]
    r1p = s[(s.roi == "r1") & (s.layer == "prog")].iloc[0]
    assert r1p.coverage == pytest.approx(0.9) and r1p.total_count == 1000 and r1p.labeled_mass == pytest.approx(900)
    assert (r1p.n_labels_ge5pct, r1p.n_labels_ge1pct) == (3, 3)
    p = np.array([0.45, 0.35, 0.2])
    assert r1p.effective_n_labels == pytest.approx(np.exp(-(p * np.log(p)).sum()), abs=0.01)
    assert r1p.top3 == "0:prog_0 45.0%; 1:prog_1 35.0%; 2:prog_2 20.0%"
    r2p = s[(s.roi == "r2") & (s.layer == "prog")].iloc[0]
    assert (r2p.n_labels_ge5pct, r2p.n_labels_ge1pct) == (1, 3)
    r2s = s[(s.roi == "r2") & (s.layer == "seg-cell")].iloc[0]
    assert r2s.effective_n_labels == pytest.approx(1.0) and r2s.top3 == "0:seg-cell_0 100.0%"
    assert res["splits"] is None and res["shared"] is None


def test_splits_and_shared(tables):
    rs = _rs()
    comp, ct = tables
    res = rs.resolution_summary([comp], [ct])
    sp = res["splits"].set_index(["roi", "K_a"])
    assert list(res["splits"].columns) == rs.SPLITS_COLS
    a0 = sp.loc[("r1", 0)]
    assert a0.share_of_roi == pytest.approx(0.6) and a0.share_basis == "composition"
    assert a0.mass == pytest.approx(60.0) and a0.n_b_labels_ge_min == 3 and a0.top_b_share == pytest.approx(0.5)
    assert a0.b_labels.startswith("0:prog_0 50% (log2oe ") and "1:prog_1 40%" in a0.b_labels
    assert a0.both_coverage == pytest.approx(0.8)
    a1 = sp.loc[("r1", 1)]
    assert a1.b_labels.split(";")[0].startswith("2:prog_2 75%")
    assert ("r2", 1) not in sp.index            # 0% of r2: below --min-a
    sh = res["shared"].set_index(["roi", "K_b"])
    assert list(res["shared"].columns) == rs.SHARED_COLS
    b2 = sh.loc[("r1", 2)]                     # program 2 (20% of r1) gets 6 / 36 from seg 0 and 30 / 36 from seg 1
    assert b2.share_of_roi == pytest.approx(0.2) and b2.n_a_labels_ge_min == 2
    assert b2.a_labels == "1:seg-cell_1 83%; 0:seg-cell_0 17%"
    assert ("r1", 3) not in sh.index and ("r2", 1) not in sh.index    # 0% and 1% of the ROI
    strict = rs.resolution_summary([comp], [ct], min_split=0.45, min_share=0.5)
    assert strict["splits"].set_index(["roi", "K_a"]).loc[("r1", 0)].n_b_labels_ge_min == 1
    assert strict["shared"].set_index(["roi", "K_b"]).loc[("r1", 2)].a_labels == "1:seg-cell_1 83%"


def test_crosstab_only_layer_uses_crosstab_shares(tmp_path, tables):
    rs = _rs()
    comp, ct = tables
    only_prog = pd.read_csv(comp, sep="\t")
    only_prog = _tsv(only_prog[only_prog.layer == "prog"], tmp_path / "p.composition.tsv")
    res = rs.resolution_summary([only_prog], [ct])
    a0 = res["splits"].set_index(["roi", "K_a"]).loc[("r1", 0)]
    assert a0.share_basis == "crosstab" and a0.share_of_roi == pytest.approx(60 / 100)
    assert res["shared"].share_basis.unique().tolist() == ["composition"]
    assert res["crosstab_only"] == ["r1:seg-cell", "r2:seg-cell"]


def test_samples_keyed_consistently(tmp_path):
    """Composition tables of two Samples (one file each) and a crosstab of one: both key ROIs sample/roi."""
    rs = _rs()
    c1 = _tsv(pd.DataFrame(_comp_rows("r1", "prog", [0.5, 0.5], 1.0, 100.0, sample="sA")
                           + _comp_rows("r1", "seg-cell", [0.9, 0.1], 0.8, 100.0, sample="sA")), tmp_path / "a.tsv")
    c2 = _tsv(pd.DataFrame(_comp_rows("r1", "prog", [0.1, 0.9], 1.0, 100.0, sample="sB")
                           + _comp_rows("r1", "seg-cell", [0.2, 0.8], 0.8, 100.0, sample="sB")), tmp_path / "b.tsv")
    x2 = _tsv(pd.DataFrame(_ct_rows("r1", "seg-cell", "prog", [[2, 14], [8, 56]], sample="sB")), tmp_path / "x.tsv")
    res = rs.resolution_summary([c1, c2], [x2])
    assert sorted(res["summary"].roi.unique()) == ["sA/r1", "sB/r1"]
    sp = res["splits"].set_index(["roi", "K_a"])
    assert list(sp.index) == [("sB/r1", 1), ("sB/r1", 0)]      # sorted by share of the ROI
    assert sp.loc[("sB/r1", 1)].share_of_roi == pytest.approx(0.8)
    assert sp.loc[("sB/r1", 1)].share_basis == "composition"
    one = rs.resolution_summary([c1])
    assert one["summary"].roi.unique().tolist() == ["r1"]       # one Sample: plain ROI names


def test_missing_and_group_labels(tmp_path):
    rs = _rs()
    rows = _comp_rows("r1", "grp", [0.7, 0.3], 0.9, 100.0, names={0: "Epithelium", 1: "Immune"})
    rows.append(dict(rows[0], K=-1, name="NA", fraction=0.5))         # a stray missing row is never a label
    res = rs.resolution_summary([_tsv(pd.DataFrame(rows), tmp_path / "g.tsv")])
    r = res["summary"].iloc[0]
    assert r.n_labels_ge5pct == 2 and r.top3 == "0:Epithelium 70.0%; 1:Immune 30.0%"


def test_main_writes_tables_and_provenance(tmp_path, tables, capsys):
    rs = _rs()
    comp, ct = tables
    out = tmp_path / "out" / "res"
    assert rs.main(["--composition", str(comp), "--crosstab", str(ct), "--layers", "seg-cell,prog",
                    "-o", str(out)]) == 0
    printed = capsys.readouterr().out.split()
    assert printed == [f"{out}.summary.tsv", f"{out}.splits.tsv", f"{out}.shared.tsv"]
    for kind in ("summary", "splits", "shared"):
        assert len(pd.read_csv(f"{out}.{kind}.tsv", sep="\t"))
    prov = json.loads(Path(f"{out}.resolution.provenance.json").read_text())
    assert prov["inputs"]["composition"] == [str(comp)] and prov["params"]["min_share"] == 0.1
    assert "resolution_summary.py" in prov["notes"]


def test_main_rejects_bad_tables(tmp_path, tables, capsys):
    rs = _rs()
    comp, ct = tables
    out = str(tmp_path / "o")
    assert rs.main(["--composition", str(comp), "--composition", str(comp), "-o", out]) == 4
    assert "more than once" in capsys.readouterr().err
    assert rs.main(["--composition", str(ct), "-o", out]) == 4
    assert "not a cartoagent composition table" in capsys.readouterr().err
    assert rs.main(["--composition", str(comp), "--crosstab", str(comp), "-o", out]) == 4
    assert rs.main(["--composition", str(tmp_path / "absent.tsv"), "-o", out]) == 4


class _Layer:
    """Layer stand-in accepted by cartoagent.summaries (as in test_summaries.py)."""

    def __init__(self, lid, n, kind="decode"):
        self.ds, self.id, self.kind, self.n_labels = None, lid, kind, n
        self.names = {k: f"{lid}{k}" for k in range(n)}
        self.colors = pd.DataFrame({"K": range(n), "hex": ["#123456"] * n})

    @property
    def hard(self):
        return self.kind != "decode"

    @property
    def columns(self):
        return [f"{self.id}_{a}{i}" for i in range(1, (2 if self.hard else 4)) for a in "KP"]


def test_on_tables_made_by_cartoagent(tmp_path):
    """Composition and crosstab tables from cartoagent.summaries (the code behind `composition` / `crosstab`)."""
    rs = _rs()
    df = pd.DataFrame({
        "x": np.arange(6.0), "y": np.arange(6.0), "gene": list("abcabc"), "count": [1, 2, 1, 3, 1, 1],
        "roi": ["r1"] * 3 + ["r2"] * 3,
        "A_K1": [0, 1, 2, 0, -1, 1], "A_P1": [0.7, 0.6, 1.0, 0.5, 0.0, 0.9],
        "A_K2": [1, 0, -1, 2, -1, 2], "A_P2": [0.3, 0.4, 0.0, 0.5, 0.0, 0.1],
        "A_K3": [-1] * 6, "A_P3": [0.0] * 6,
        "B_K1": [0, 0, 1, 1, 0, -1], "B_P1": [1.0] * 5 + [0.0]})
    la, lb = _Layer("A", 3), _Layer("B", 2, kind="cell")
    comp = S.composition(None, df, layers=[la, lb])
    ct = S.crosstab(None, df, lb, la)
    assert set(rs.COMP_NEEDED) <= set(comp.columns) and set(rs.CT_NEEDED) <= set(ct.columns)
    res = rs.resolution_summary([_tsv(comp, tmp_path / "c.tsv")], [_tsv(ct, tmp_path / "x.tsv")])
    s = res["summary"].set_index(["roi", "layer"])
    assert s.loc[("r2", "A")].coverage == pytest.approx(0.8)          # one unlabelled count of 5
    assert s.loc[("r1", "A")].top3.startswith("0:A0 37.5%")            # masses 1.5, 1.5, 1.0 of 4
    sp = res["splits"].set_index(["roi", "K_a"])
    b0 = sp.loc[("r1", 0)]                                              # B label 0 in r1: molecules 0 and 1
    assert b0.layer_a == "B" and b0.layer_b == "A" and b0.mass == pytest.approx(3.0)
    assert b0.b_labels.startswith("0:A0 50%") and "1:A1 50%" in b0.b_labels


# ---------------------------------------------------------------- skills name only commands and options that exist

def _subparsers(parser):
    act = next((a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"), None)
    return act.choices if act is not None else {}


def _command_spans(text):
    """Command-like snippets: inline code spans and logical lines (backslash continuations joined) of code blocks."""
    spans, block, prose = [], [], []
    in_block = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if in_block:
                spans += "\n".join(block).replace("\\\n", " ").splitlines()
                block = []
            in_block = not in_block
            continue
        (block if in_block else prose).append(line)
    return spans + re.findall(r"`([^`]+)`", " ".join(prose))    # inline spans may break over two lines


def _check_span(top, span):
    """None if span is not a cartoagent command; else a list of problems (unknown command or option)."""
    toks = span.split("#")[0].split()
    explicit = bool(toks) and toks[0] == "cartoagent"
    if explicit:
        toks = toks[1:]
    if not toks or toks[0] not in top:
        return [f"unknown command in `{span}`"] if explicit and toks and not toks[0].startswith("-") else None
    parser, i = top[toks[0]], 1
    subs = _subparsers(parser)
    if subs:
        if i < len(toks) and toks[i] in subs:
            parser, i = subs[toks[i]], i + 1
            while (nested := _subparsers(parser)) and i < len(toks) and toks[i] in nested:
                parser, i = nested[toks[i]], i + 1     # a nested group: `annotate view build`
        elif explicit and i < len(toks):
            return [f"unknown subcommand in `{span}`"]
        else:
            return None                        # a group name used as a word ('profile', 'roi')
    elif not explicit and len(toks) > 1 and not toks[1].startswith("-"):
        return None                            # prose such as `composition table`
    opts = {o for a in parser._actions for o in a.option_strings}
    bad = []
    for t in toks[i:]:
        t = t.strip(",.;:()'\"")
        if re.fullmatch(r"--?[A-Za-z][\w-]*(=.*)?", t):
            if t.split("=")[0] not in opts:
                bad.append(f"option {t.split('=')[0]} of `{span}`")
    return bad


def test_command_check_catches_mistakes():
    top = _subparsers(cli.build_parser())
    assert _check_span(top, "cartoagent profile axis --band 100 -o x") == []
    assert _check_span(top, "cartoagent profile along -o x") == ["unknown subcommand in `cartoagent profile along -o x`"]
    assert _check_span(top, "draw molecules --source fic") == []        # ADR 0010: the fic Route is an option
    assert _check_span(top, "draw cells --source fic") == ["option --source of `draw cells --source fic`"]
    assert _check_span(top, "draw molecules --remote") == ["option --remote of `draw molecules --remote`"]
    assert _check_span(top, "cartoagent nosuch --x") == ["unknown command in `cartoagent nosuch --x`"]
    assert _check_span(top, "--depth-range=-50,100") is None and _check_span(top, "profile") is None
    assert _check_span(top, "cartoagent draw") is None and _check_span(top, "composition table") is None
    assert _check_span(top, "cartoagent annotate view build S --evidence E -o V") == []
    assert _check_span(top, "cartoagent annotate markers-ref check R -d D -m M") == []
    assert _check_span(top, "cartoagent annotate markers-ref check R --names x") == [
        "option --names of `cartoagent annotate markers-ref check R --names x`"]


GUARDED_SKILLS = ["gradient-profiles", "visium-hd", "tissue-domains", "annotate-factors", "spatial-annotation",
                  "define-regions", "spatial-maps", "find-datasets", "marker-dotplot", "cartoscope-roi-geojson"]


def _description(skill_md):
    import yaml
    front = skill_md.read_text(encoding="utf-8").split("---", 2)[1]
    return yaml.safe_load(front)["description"]


@pytest.mark.parametrize("skill_md", sorted((REPO / "skills").glob("*/SKILL.md")), ids=lambda p: p.parent.name)
def test_skill_description_fits(skill_md):
    """A coding agent may not load a skill whose description is longer than 1024 characters."""
    d = _description(skill_md)
    assert isinstance(d, str) and d.strip(), skill_md
    assert len(d) <= 1024, f"{skill_md.parent.name}: description has {len(d)} characters (at most 1024)"


# The skills are read by any coding agent. "Claude" stays only where it is the right name: the Claude API of API
# mode, its model ids, the browser driver "Claude in Chrome", and "Claude Code" in the few pages that say what
# differs for that one agent (its Transcript, its recorded name, its browser driver).
CLAUDE_RIGHTLY = re.compile(r"Claude API|Claude in Chrome|claude-(?:opus|sonnet|haiku)-[\d-]+")
CLAUDE_CODE_PAGES = {"runbooks/SKILL.md", "annotate-factors/reference/cartoagent/modes.md",
                     "cartoscope-roi-geojson/reference/cartoagent.md",
                     "cartoscope-roi-geojson/reference/cartoagent/harness.md"}
ONE_AGENT_WORDS = re.compile(r"the Claude Code agent|restart Claude|claude\.ai|Read (?:the|every|any) PNGs?\b"
                             r"|\b(?:Edit|Write) tool\b|Edit/Write|\bsubagents?\b")


def _one_agent_lines(rel, text):
    """Lines of a skill page that name one coding agent, or one agent's tools, where any agent is meant."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        rest = CLAUDE_RIGHTLY.sub("", line)
        if rel in CLAUDE_CODE_PAGES and not ONE_AGENT_WORDS.search(rest):
            rest = rest.replace("Claude Code", "")
        if re.search("claude", rest, re.I) or ONE_AGENT_WORDS.search(rest):
            bad.append(f"skills/{rel}:{n}: {line.strip()[:110]}")
    return bad


def test_skills_name_no_single_agent():
    root = REPO / "skills"
    bad = [b for p in sorted(root.rglob("*.md"))
           for b in _one_agent_lines(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8"))]
    assert not bad, "\n".join(bad)


def test_one_agent_wording_is_caught():
    assert _one_agent_lines("x/SKILL.md", "the Claude API (API mode), or Claude in Chrome; claude-opus-5-5") == []
    assert _one_agent_lines("runbooks/SKILL.md", "Claude Code: the latest session") == []
    assert _one_agent_lines("x/SKILL.md", "Claude Code: the latest session")
    assert _one_agent_lines("runbooks/SKILL.md", "with the Claude Code agent as the Annotator")
    assert _one_agent_lines("x/SKILL.md", "Read the PNG.") and _one_agent_lines("x/SKILL.md", "with the Edit tool")
    assert _one_agent_lines("x/SKILL.md", "no claude.ai artifacts") and _one_agent_lines("x/SKILL.md", "in subagent prompts")


@pytest.mark.parametrize("skill", GUARDED_SKILLS)
def test_skill_commands_exist(skill):
    top = _subparsers(cli.build_parser())
    folder = REPO / "skills" / skill
    problems, checked = [], 0
    for page in sorted(folder.rglob("*.md")):
        for span in _command_spans(page.read_text(encoding="utf-8")):
            res = _check_span(top, span)
            if res is not None:
                checked += 1
                problems += [f"{page.name}: {p}" for p in res]
    assert checked > 10
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("skill", GUARDED_SKILLS)
def test_skill_is_generic(skill):
    text = "\n".join(p.read_text(encoding="utf-8") for p in (REPO / "skills" / skill).rglob("*.md"))
    assert text.startswith("---\nname: ") or (REPO / "skills" / skill / "SKILL.md").read_text().startswith("---")
    assert not re.search(r"\bt\d+-f\d+\b", text)                # no model ids of a Dataset
    assert not re.search(r"\b[Ff]ig(ure)?\.? ?\d", text)         # no figure numbers
    assert "bin/ma" not in text and "extra_decodes" not in text and "extra_layers" not in text
    assert not _old_route_options(text), _old_route_options(text)


# ADR 0010: one --source auto|pmtiles|fic; the earlier analysis's sub-route values and its --remote flag stay out of the skills.
OLD_SOURCE_VALUES = {"bin", "tsv", "tiled"}


def _old_route_options(text):
    """the earlier route options a skill must not name: --remote, and --source with a bin, tsv or tiled value."""
    bad = [m.group(0) for m in re.finditer(r"(?<![\w-])--remote\b(?!-)", text)]
    for m in re.finditer(r"--source(?:=|\s+)`?([\w|,{}]+)", text):
        values = {v for v in re.split(r"[|,{}]", m.group(1)) if v}
        if values & OLD_SOURCE_VALUES:
            bad.append(m.group(0))
    return bad


def test_no_skill_names_old_route_options():
    pages = sorted((REPO / "skills").rglob("*.md"))
    bad = [f"{p.relative_to(REPO)}: {b}" for p in pages for b in _old_route_options(p.read_text(encoding="utf-8"))]
    assert not bad, "\n".join(bad)


def test_old_route_options_are_caught():
    assert _old_route_options("draw factors --source fic, then --source pmtiles; --source auto|pmtiles|fic") == []
    assert _old_route_options("--allow-remote-whole and `--source` alone") == []
    assert _old_route_options("draw factors --source bin") == ["--source bin"]
    assert _old_route_options("--source {auto,tiled}") == ["--source {auto,tiled}"]
    assert _old_route_options("--source=tsv and --remote") == ["--remote", "--source=tsv"]
