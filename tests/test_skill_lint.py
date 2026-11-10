"""scripts/check-skills.py: the skills stay generic (no Dataset, model or factor ids, figure numbers or machine paths)
and every `cartoagent <command>` they name exists. The first test lints the real skills/; the others pin each rule on
a synthetic skills folder. Offline."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from cartoagent import cli

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "check-skills.py"


@pytest.fixture(scope="module")
def cs():
    spec = importlib.util.spec_from_file_location("check_skills", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def top(cs):
    return cs._subparsers(cli.build_parser())


def _run(*args):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, cwd=REPO)
    return r.returncode, r.stdout, r.stderr


def _skill(root, text, name="demo", page="SKILL.md"):
    p = root / "skills" / name / page
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return root / "skills"


# ---------------------------------------------------------------- the real skills

def test_repository_skills_are_clean():
    code, out, err = _run("--json")
    res = json.loads(out)
    lines = [f"{f['file']}:{f['line']}: {f['rule']}: {f['text']}" for f in res["findings"]]
    assert code == 0 and res["ok"], "skills/ lint findings:\n" + "\n".join(lines)


def test_the_command_check_reads_many_spans(cs):
    n = sum(len(cs.command_spans(f.read_text(encoding="utf-8"))) for f in cs.skill_files(REPO / "skills")
            if f.suffix == ".md")
    assert n > 100, n


# ---------------------------------------------------------------- text rules

@pytest.mark.parametrize("text, rule", [
    ("open xenium-human-kidney-igan-bull2024-20260615-sc first", "dataset-id"),
    ("the cosmx-human-pancreas-stp-multisample-20260819-s9 Sample", "dataset-id"),
    ("a merscope-mouse-brain-slice1-rep2 section", "dataset-id"),
    ("from GSE311609", "dataset-id"),
    ("s3://cartostore/data/batch=2026_05/x/catalog.yaml", "dataset-id"),
    ("the t12-f48 model", "model-id"),
    ("t18_f192 hexagons", "model-id"),
    ("F12 is the podocyte program", "factor-id"),
    ("factor 12 is injured", "factor-id"),
    ("cluster 3 holds B cells", "factor-id"),
    ("K=7 (podocytes)", "factor-id"),
    ("label K=3 is noise", "factor-id"),
    ("as in Fig. 2", "figure-number"),
    ("Figure S3B shows", "figure-number"),
    ("the fig4 panels", "figure-number"),
    ("Extended Data Fig. 1", "figure-number"),
    ("write to /Users/someone/run", "absolute-path"),
    ("`/tmp/out/x.tsv`", "absolute-path"),
    ("--out=/scratch/lab/x", "absolute-path"),
    ("~/code/project/x", "absolute-path"),
    ("C:\\Users\\x", "absolute-path"),
])
def test_rule_flags(cs, text, rule):
    assert rule in {r for _, r, _ in cs.lint_text(text)}, cs.lint_text(text)


@pytest.mark.parametrize("text", [
    "a model id such as t<w>-f<K>", "a K=24 model has nothing to do with a K=48 one", "Factor 0..K-1",
    "the Catalog's K = 10, 24, 48", "the visium-hd skill", "xenium-ranger-cell layer", "`~/.config/cartoagent/x.json`",
    "links into ~/.local/bin", "<dir>/home/pair_verdicts.tsv", "https://example.org/home/page", "label K and name",
    "s3://cartostore/ (public)", "figures.yaml", "a 2-figure panel", "names/<alias>.<model>.tsv",
])
def test_rule_passes(cs, text):
    assert cs.lint_text(text) == []


def test_allow_comment_skips_only_the_named_rule(cs):
    line = "F12 in Fig. 2 <!-- check-skills: allow factor-id (a worked example) -->"
    assert {r for _, r, _ in cs.lint_text(line)} == {"figure-number"}
    line = "F12 in Fig. 2 <!-- check-skills: allow factor-id, figure-number -->"
    assert cs.lint_text(line) == []


def test_allow_comment_skips_a_command(cs, top):
    text = "`cartoagent nosuch x` <!-- check-skills: allow command (a planned command) -->\n`cartoagent nosuch y`\n"
    assert cs.lint_commands(text, top) == [(2, "command", "unknown command `cartoagent nosuch`")]


def test_reported_text_is_the_whole_token(cs):
    assert cs.lint_text("x /Users/someone/run.tsv y") == [(1, "absolute-path", "/Users/someone/run.tsv")]


# ---------------------------------------------------------------- `cartoagent <command>`

@pytest.mark.parametrize("span, problem", [
    ("cartoagent names approve T --k 1 --by X", None),
    ("cartoagent annotate view build S --evidence E -o V", None),
    ("cartoagent --json roi from-cells D -o x", None),
    ("cartoagent <command> --help", None),
    ("cartoagent roi ...", None),
    ("cartoagent names approve|reject T", None),
    ("cartoagent plot {composition,crosstab} x", None),
    ("cartoagent nosuch --x", "unknown command `cartoagent nosuch`"),
    ("cartoagent profile along -o x", "unknown subcommand `cartoagent profile along`"),
    ("cartoagent annotate view publish S", "unknown subcommand `cartoagent annotate view publish`"),
    ("cartoagent draw molecules --remote", "`cartoagent draw molecules` has no option --remote"),
    ("cartoagent composition -d D --from-molecules", None),          # restored with the fic Route (ADR 0010)
    ("cartoagent draw cells -d D --source fic", "`cartoagent draw cells` has no option --source"),
    ("cartoagent composition -d D --extra-decodes x", "`cartoagent composition` has no option --extra-decodes"),
    ("cartoagent roi --help", None),
    ("cartoagent roi --bogus", "`cartoagent roi` has no option --bogus"),
    ("cartoagent annotate view --bogus", "`cartoagent annotate view` has no option --bogus"),
])
def test_check_span(top, cs, span, problem):
    assert cs.check_span(top, span) == ([] if problem is None else [problem])


def test_command_spans(cs):
    text = ("Run `cartoagent info D` then `.venv/bin/cartoagent names show D`; prose `composition table`.\n"
            "```bash\n"
            "cartoagent fit prep D \\\n"
            "    --model M -o P   # a comment\n"
            "$ cartoagent doctor && cartoagent runbook list\n"
            "echo done\n"
            "```\n")
    spans = cs.command_spans(text)
    assert [s for _, s in spans] == ["cartoagent info D", "cartoagent names show D",
                                     "cartoagent fit prep D      --model M -o P   # a comment",
                                     "cartoagent doctor", "cartoagent runbook list"]
    assert [n for n, _ in spans] == [1, 1, 3, 5, 5]


# ---------------------------------------------------------------- the script

def test_script_reports_and_exits(tmp_path):
    root = _skill(tmp_path, "---\nname: demo\n---\nUse `cartoagent nosuch`, the t12-f48 model, F7 and Fig. 3 "
                            "from /Users/someone/data.\n")
    _skill(tmp_path, "nothing to flag\n", page="reference/ok.md")
    code, out, err = _run(root)
    assert code == 1
    rows = out.strip().splitlines()
    assert rows == ["skills/demo/SKILL.md:4: absolute-path: /Users/someone/data.",
                    "skills/demo/SKILL.md:4: command: unknown command `cartoagent nosuch`",
                    "skills/demo/SKILL.md:4: factor-id: F7",
                    "skills/demo/SKILL.md:4: figure-number: Fig. 3",
                    "skills/demo/SKILL.md:4: model-id: t12-f48"]
    assert "5 finding(s)" in err
    code, out, _ = _run(root, "--json", "--no-commands")
    res = json.loads(out)
    assert code == 1 and res["n"] == 4 and {f["rule"] for f in res["findings"]} == {
        "absolute-path", "factor-id", "figure-number", "model-id"}
    clean = _skill(tmp_path / "clean", "---\nname: ok\n---\nRun `cartoagent info DATASET`.\n")
    code, out, err = _run(clean)
    assert code == 0 and out == "" and "skills clean" in err
    assert _run(tmp_path / "missing")[0] == 2


def test_index_flags_exact_ids(tmp_path):
    idx = tmp_path / "metadb"
    idx.mkdir()
    pd.DataFrame({"id": ["toy-kidney-section-one", "short"]}).to_parquet(idx / "datasets.parquet")
    pd.DataFrame({"collection": ["toy-collection-of-kidneys"]}).to_parquet(idx / "collections.parquet")
    root = _skill(tmp_path, "open toy-kidney-section-one from toy-collection-of-kidneys; short is a word\n")
    code, out, _ = _run(root, "--json", "--index", idx / "datasets.parquet")
    res = json.loads(out)
    assert code == 1 and sorted(f["text"] for f in res["findings"]) == ["toy-collection-of-kidneys",
                                                                        "toy-kidney-section-one"]
    assert _run(root, "--no-commands")[0] == 0         # without --index those ids look like plain words
