#!/usr/bin/env python3
"""Lint the skills: they must stay generic and name only commands that exist.

Usage:
    .venv/bin/python scripts/check-skills.py [SKILLS_DIR] [--json] [--index DATASETS.parquet]

Checks every text file under SKILLS_DIR (default: skills/ of this repository) for:

  dataset-id     a CartoStore Dataset or Collection id (a platform-prefixed id such as xenium-human-..., an id with a
                 -YYYYMMDD date, a GEO accession, a CartoStore batch=YYYY_MM path), or with --index an exact id from a
                 local datasets.parquet
  model-id       a model id such as t12-f48 or t12_f48
  factor-id      a factor named by its number: F12, K=7, "factor 12", "cluster 3"
  figure-number  a figure number: Fig. 2, Figure S3, fig4, Extended Data Fig. 1
  absolute-path  a machine path: /Users/..., /home/..., /tmp/..., ~/code/..., C:\\... (dot folders such as
                 ~/.config are conventional locations and pass)
  command        `cartoagent <command> ...` in a code span or code block whose command, subcommand or option the CLI
                 does not have
  shared-copy    a skill kept in cartoagent-lite (scripts/shared-skills.txt) whose copy in skills/<name>/ differs
                 from lite/skills/<name>/, is missing a file, holds a file lite does not have (cartoagent owns only
                 reference/cartoagent.md and reference/cartoagent/), lacks reference/cartoagent.md, or whose
                 SKILL.md does not say which commands page to follow. Fix it in lite/, then run `make skills`
                 (scripts/build-skills.py). On by default for this repository's skills/; for another folder only
                 with both --lite-skills and --shared

A line may opt out of a rule (command too, not shared-copy) with an HTML comment naming it, e.g.
`<!-- check-skills: allow factor-id (a worked example) -->`; say why inside the comment. Placeholders
(t<w>-f<K>, K, <K>, `cartoagent <command>`) are never flagged. Every rule applies to the copied files as to any
other: a finding in a copy is fixed in lite/ and copied again.

Exit 0 when clean, 1 with findings (one `path:line: rule: text` line each, or one JSON object with --json), 2 on a
usage error. Run it after editing a skill; tests/test_skill_lint.py runs it on skills/.
"""

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".md", ".py", ".yaml", ".yml", ".json", ".txt", ".tsv", ".sh"}

PLATFORMS = (r"xenium|visium(?:-?hd)?|visiumhd|cosmx|merscope|seq-?scope(?:-?x)?|stereo-?seq|seqfish|starmap|codex"
             r"|g4x|salus|slide-?seq|pixel-?seq|open-?st")
RULES = {
    "dataset-id": [
        # a platform prefix and at least three more id segments (xenium-human-kidney-x; not xenium-ranger-cell)
        re.compile(rf"(?<![\w/.-])(?:{PLATFORMS})(?:[-_][a-z0-9]+){{3,}}(?![\w-])"),
        re.compile(r"(?<![\w.-])[a-z][a-z0-9]*(?:-[a-z0-9]+){2,}-20\d{6}[a-z]?(?:-[a-z0-9]+)*(?![\w-])"),
        re.compile(r"\b(?:GSE|GSM|gse|gsm)\d{4,}\b"),
        re.compile(r"\bbatch=\d{4}_\d{2}\b"),
    ],
    "model-id": [re.compile(r"(?<![\w<-])t\d+(?:\.\d+)?[-_]f\d+\b")],
    "factor-id": [
        re.compile(r"(?<![\w-])F\d{1,3}\b(?![-.]\d)"),
        # K=7 as a label's name (K=24 as a model's size is fine): after factor/label/cluster/program, or followed by
        # a name in brackets, a colon, ' is ' or '='. Known over-match: 'K=24 is ...' about a model's size is also
        # flagged; write 'a K=24 model' or 'K = 24 factors' there, or opt the line out.
        re.compile(r"\b(?:[Ff]actor|[Ll]abel|[Cc]luster|[Pp]rogram|[Tt]opic)s? K ?= ?\d+\b"),
        re.compile(r"(?<![\w-])K ?= ?\d+(?: ?\([A-Za-z]| ?: ?[A-Za-z]| is | ?= ?[A-Za-z])"),
        re.compile(r"\b(?:[Ff]actor|[Pp]rogram|[Cc]luster|[Tt]opic) #?\d+\b(?!\.\.)"),
    ],
    "figure-number": [
        re.compile(r"\b(?:[Ff]ig(?:ure)?s?\.?|FIG\.?) ?S?\d+[A-Za-z]?\b"),
        re.compile(r"\bfig_?s?\d+\b"),
        re.compile(r"\bExtended Data (?:Fig|Figure)\b"),
    ],
    "absolute-path": [
        # a path that starts the token (not `<dir>/home/...` or a URL's path)
        re.compile(r"(?:^|(?<=[\s`'\"(=:,]))/(?:Users|home|private|tmp|var|opt|mnt|data|scratch|nfs|net|gpfs|turbo"
                   r"|Volumes|lustre|projects?|work|storage)/[\w.~-]"),
        # a home folder path; ~/.config, ~/.local and other dot folders are conventional locations, not a machine's
        re.compile(r"(?:^|(?<=[\s`'\"(=:,]))~/[\w-]"),
        re.compile(r"\b[A-Z]:\\\\?[\w-]"),
    ],
}
ALLOW = re.compile(r"check-skills:\s*allow\s+((?:[a-z-]+(?:,\s*|\s+)?)+)")


# ---------------------------------------------------------------- text rules

def _allowed(line):
    m = ALLOW.search(line)
    return {r for r in m.group(1).replace(",", " ").split() if r in RULES or r == "command"} if m else set()


def lint_text(text, rules=RULES):
    """[(line number, rule, matched text)] of a file's text."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        skip = _allowed(line)
        for rule, pats in rules.items():
            if rule in skip:
                continue
            seen = set()
            for pat in pats:
                for m in pat.finditer(line):
                    end = m.end() + len(re.match(r"[^\s`'\"),;]*", line[m.end():]).group(0))   # the whole token
                    if m.start() not in seen:              # two patterns of one rule on the same text: once
                        seen.add(m.start())
                        out.append((n, rule, line[m.start():end]))
    return out


def index_ids(path):
    """Exact Dataset ids (and Collection ids) of a local CartoStore index file (datasets.parquet), longest first."""
    import pandas as pd
    path = Path(path)
    ids = set(pd.read_parquet(path)["id"].astype(str))
    coll = path.with_name("collections.parquet")
    if coll.exists():
        ids |= set(pd.read_parquet(coll)["collection"].astype(str))
    return sorted((i for i in ids if len(i) >= 8), key=len, reverse=True)


def lint_ids(text, ids):
    out = []
    if not ids:
        return out
    pat = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, ids)) + r")(?![\w-])")
    for n, line in enumerate(text.splitlines(), 1):
        if "dataset-id" in _allowed(line):
            continue
        out += [(n, "dataset-id", m.group(0)) for m in pat.finditer(line)]
    return out


# ---------------------------------------------------------------- `cartoagent <command>` spans

def command_spans(text):
    """[(line number, span)]: inline code spans, and logical lines of fenced code blocks (backslash continuations
    joined), that start with `cartoagent `."""
    spans, block, start = [], [], 0
    in_block = False
    lines = text.splitlines()
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            if in_block:
                joined, first = "", None
                for bn, bl in block:
                    first = bn if first is None else first
                    if bl.rstrip().endswith("\\"):
                        joined += bl.rstrip()[:-1] + " "
                        continue
                    spans.append((first, joined + bl))
                    joined, first = "", None
                block = []
            in_block = not in_block
            continue
        if in_block:
            block.append((n, line))
        else:
            spans += [(n, m.group(1)) for m in re.finditer(r"`([^`]+)`", line)]
    out = []
    for n, s in spans:
        s = s.strip().lstrip("$ ").strip()
        for part in re.split(r"\s*(?:&&|\|\||;|\|)\s*", s):
            part = re.sub(r"^\.venv/bin/", "", part.strip())
            if re.match(r"cartoagent\s+[a-z]", part):
                out.append((n, part))
    return out


def _subparsers(parser):
    import argparse
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a.choices
    return None


def check_span(top, span):
    """Problems of one `cartoagent ...` span: unknown command, subcommand or option ([] when it is fine)."""
    toks = span.split("#")[0].split()[1:]
    root_opts = {"--json", "--dry-run", "--threads", "-t", "-v", "-vv", "--verbose", "--version"}
    while toks and toks[0] in root_opts | {"-h", "--help"}:
        toks = toks[2:] if toks[0] in ("--threads", "-t") else toks[1:]
    if not toks:
        return []
    word = toks[0].strip(",;:)")
    if word not in top:
        if re.fullmatch(r"<[^>]+>|\.\.\.|[A-Z_]+|\[.*", word):
            return []                                       # a placeholder: `cartoagent <command>`
        return [f"unknown command `cartoagent {word}`"]
    parser, i, path = top[word], 1, [word]
    while (subs := _subparsers(parser)) and i < len(toks):
        w = toks[i].strip(",;:)")
        if w in subs:
            parser, i = subs[w], i + 1
            path.append(w)
            continue
        if w.startswith("-"):
            break                                           # `roi --help`: an option of the group parser itself
        if re.fullmatch(r"<[^>]+>|\.\.\.|…|[A-Z_]+|\{.*|\[.*|[a-z-]+(?:\|[a-z-]+)+", w):
            return []                                       # `roi <sub>`, `plot {a,b}`, `names approve|reject`
        return [f"unknown subcommand `cartoagent {' '.join(path)} {w}`"]
    opts = {o for a in parser._actions for o in a.option_strings} | root_opts
    bad = []
    for t in toks[i:]:
        t = t.strip(",.;:()'\"[]{}")
        m = re.fullmatch(r"(--?[A-Za-z][\w-]*)(=.*)?", t)
        if m and m.group(1) not in opts and not m.group(1).endswith("-"):
            bad.append(f"`cartoagent {' '.join(path)}` has no option {m.group(1)}")
    return bad


def lint_commands(text, top):
    out = []
    lines = text.splitlines()
    for n, span in command_spans(text):
        if "command" not in _allowed(lines[n - 1]):
            out += [(n, "command", p) for p in check_span(top, span)]
    return out


# ---------------------------------------------------------------- skills kept in cartoagent-lite

FOLLOW_LINE = "If `reference/cartoagent.md` is in this folder, follow it. Otherwise follow `reference/lite.md`."


def _build_skills():
    spec = importlib.util.spec_from_file_location("build_skills", REPO / "scripts" / "build-skills.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lint_shared(root, lite_skills, list_file):
    """[{file, line, rule: shared-copy, text}] for the shared skills of list_file: copies in root that differ from
    lite_skills, strays, missing commands pages, and a SKILL.md that does not name the commands page to follow.
    No allow comment switches this rule off."""
    bs = _build_skills()
    root = Path(root)
    base = root.parent
    if bs.lite_is_empty(lite_skills):
        return [{"file": str(Path(lite_skills)), "line": 1, "rule": "shared-copy", "text": bs.EMPTY_LITE}]
    names = bs.shared_names(list_file)
    out = []
    for action, name, rel, why in bs.plan(root, lite_skills, names):
        f = (root / name / rel).relative_to(base).as_posix()
        if action == "copy":
            text = (f"{'missing copy of' if why == 'missing' else 'differs from'} lite/skills/{name}/{rel}: "
                    "edit the file in lite/, then run make skills")
        elif action == "remove":
            text = (f"not in lite/skills/{name}/ and not cartoagent's own ({bs.OWN_FILE}): "
                    "move it to lite/ or delete it")
        else:
            if "must not be in lite" in why:
                p = (Path(lite_skills) / name / rel).resolve()
                f = (p.relative_to(base.resolve()) if base.resolve() in p.parents else p).as_posix()
            text = why
        out.append({"file": f, "line": 1, "rule": "shared-copy", "text": text})
    for name in names:
        skill_md = root / name / "SKILL.md"
        if skill_md.is_file() and not any(FOLLOW_LINE in line
                                          for line in skill_md.read_text(encoding="utf-8").splitlines()):
            out.append({"file": skill_md.relative_to(base).as_posix(), "line": 1, "rule": "shared-copy",
                        "text": "a shared SKILL.md must say which commands page to follow"})
    return out


# ---------------------------------------------------------------- driver

def skill_files(root):
    return sorted(p for p in Path(root).rglob("*") if p.is_file() and p.suffix in TEXT_SUFFIXES
                  and "__pycache__" not in p.parts)


def lint(root, ids=None, check_commands=True):
    """[{file, line, rule, text}] for every file under root."""
    top = None
    if check_commands:
        sys.path.insert(0, str(REPO))
        from cartoagent import cli
        top = _subparsers(cli.build_parser())
    findings = []
    root = Path(root)
    for f in skill_files(root):
        text = f.read_text(encoding="utf-8", errors="replace")
        hits = lint_text(text) + lint_ids(text, ids)
        if top is not None and f.suffix == ".md":
            hits += lint_commands(text, top)
        rel = f.relative_to(root.parent) if root.parent in f.parents else f
        seen = set()
        for n, rule, txt in sorted(hits):
            if (n, rule, txt) not in seen:
                seen.add((n, rule, txt))
                findings.append({"file": str(rel), "line": n, "rule": rule, "text": txt})
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lint skills/: no Dataset, model or factor ids, figure numbers or "
                                             "machine paths; every `cartoagent <command>` named exists.")
    ap.add_argument("root", nargs="?", default=str(REPO / "skills"), help="skills folder (default: skills/)")
    ap.add_argument("--json", action="store_true", help="print one JSON object: {ok, n, findings}")
    ap.add_argument("--index", metavar="DATASETS.parquet",
                    help="a local CartoStore datasets.parquet: also flag its exact Dataset and Collection ids")
    ap.add_argument("--no-commands", action="store_true", help="skip the `cartoagent <command>` check")
    ap.add_argument("--lite-skills", metavar="DIR",
                    help="lite's skills folder for the shared-copy rule (default for this repository's skills/: "
                         "lite/skills/)")
    ap.add_argument("--shared", metavar="FILE",
                    help="the list of shared skills (default for this repository's skills/: "
                         "scripts/shared-skills.txt)")
    args = ap.parse_args(argv)
    if not Path(args.root).is_dir():
        ap.error(f"{args.root}: not a folder")
    ids = index_ids(args.index) if args.index else None
    findings = lint(args.root, ids=ids, check_commands=not args.no_commands)
    lite_skills, shared = args.lite_skills, args.shared
    if Path(args.root).resolve() == (REPO / "skills").resolve():
        lite_skills = lite_skills or str(REPO / "lite" / "skills")
        shared = shared or str(REPO / "scripts" / "shared-skills.txt")
    if lite_skills and shared:
        findings += lint_shared(args.root, lite_skills, shared)
    if args.json:
        print(json.dumps({"ok": not findings, "n": len(findings), "findings": findings}, indent=1))
    else:
        for f in findings:
            print(f"{f['file']}:{f['line']}: {f['rule']}: {f['text']}")
        print(f"{len(findings)} finding(s) in {args.root}" if findings else f"skills clean: {args.root}",
              file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
