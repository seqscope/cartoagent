import subprocess

import pytest
import yaml

from cartoagent import runbook
from cartoagent.errors import UserFixableError

KIDNEY = "xenium-human-kidney-igan-bull2024-20260516"


def test_new_runbook_is_private_by_default(checkout, run_json):
    code, payload = run_json("runbook", "new", "kidney-first-look", "--dataset", f"kidney={KIDNEY}")
    assert code == 0 and payload["result"]["location"] == "private"
    d = checkout / "private" / "runbooks" / "kidney-first-look"
    for part in ("README.md", "runbook.yaml", "run.sh", "prompts", "transcripts", "summary"):
        assert (d / part).exists(), part
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    assert meta["name"] == "kidney-first-look" and meta["datasets"] == {"kidney": KIDNEY}
    assert meta["status"] == "draft"
    assert not (checkout / "runbooks" / "kidney-first-look").exists()


def test_new_requires_private_repo(checkout, run_json):
    subprocess.run(["rm", "-rf", str(checkout / "private")], check=True)
    code, payload = run_json("runbook", "new", "abc")
    assert code == 4 and "private init" in payload["message"]


def test_new_public_and_duplicate_names(checkout, run_json):
    assert run_json("runbook", "new", "pub-one", "--public")[0] == 0
    assert (checkout / "runbooks" / "pub-one" / "README.md").is_file()
    code, payload = run_json("runbook", "new", "pub-one")
    assert code == 4 and "already exists" in payload["message"]


@pytest.mark.parametrize("bad", ["A", "ab", "Has_Upper", "-lead", "trail-", "x" * 70])
def test_invalid_names(bad):
    with pytest.raises(UserFixableError):
        runbook.validate_name(bad)


def test_list(checkout, run_json):
    run_json("runbook", "new", "priv-one")
    run_json("runbook", "new", "pub-one", "--public")
    code, payload = run_json("runbook", "list")
    got = {(r["name"], r["location"]) for r in payload["result"]["runbooks"]}
    assert got == {("priv-one", "private"), ("pub-one", "public")}


def test_check_sizes(checkout, run_json):
    run_json("runbook", "new", "sizes")
    d = checkout / "private" / "runbooks" / "sizes"
    with open(d / "summary" / "big.bin", "wb") as fh:
        fh.truncate(11 * 1024 ** 2)
    rep = runbook.check(d)
    assert not rep.errors and any("MB" in i.message for i in rep.warnings)
    with open(d / "summary" / "huge.bin", "wb") as fh:
        fh.truncate(101 * 1024 ** 2)
    assert any("100 MB" in i.message for i in runbook.check(d).errors)
    # results/ is never tracked, so its size never matters
    (d / "summary" / "huge.bin").rename(d / "results.bin")
    (d / "results").mkdir()
    (d / "results.bin").rename(d / "results" / "huge.bin")
    assert not runbook.check(d).errors


def test_check_warns_without_summary_page(checkout, run_json):
    run_json("runbook", "new", "nopage")
    d = checkout / "private" / "runbooks" / "nopage"
    page = lambda: [i for i in runbook.check(d).warnings if "report.html" in i.message]   # noqa: E731
    for p in (d / "summary").iterdir():                  # a fresh Runbook: nothing summarised yet, no warning
        if p.is_file():
            p.unlink()
    assert not page()
    (d / "summary" / "scores.tsv").write_text("a\tb\n1\t2\n")
    assert page()                                         # findings without their Summary page
    (d / "summary" / "report.html").write_text("<html></html>")
    assert not page()


def test_public_rules_catch_paths_and_local_datasets(checkout, run_json):
    run_json("runbook", "new", "leaky", "--dataset", "local=/Users/someone/data/x")
    d = checkout / "private" / "runbooks" / "leaky"
    template = (d / "README.md").read_text()
    (d / "README.md").write_text(template + "\nData at /Users/someone/data and private/runbooks/other.\n")
    priv = runbook.check(d)
    assert not priv.errors                       # private rules: a local path is only a warning
    pub = runbook.check(d, public=True)
    msgs = " ".join(i.message for i in pub.errors)
    assert "local path" in msgs and "absolute path" in msgs and "private repository" in msgs
    # transcripts: path findings are warnings for the user to review
    (d / "README.md").write_text(template)
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    meta["datasets"] = {"kidney": KIDNEY}
    runbook.write_meta(d, meta)
    (d / "transcripts" / "s.prompts.md").write_text("look in /Users/someone/x\n")
    rep = runbook.check(d, public=True)
    assert not rep.errors and any("absolute path" in i.message for i in rep.warnings)


def test_template_readme_has_the_sections_in_order(checkout, run_json):
    run_json("runbook", "new", "fresh")
    d = checkout / "private" / "runbooks" / "fresh"
    heads = [h for h, _ in runbook.readme_sections((d / "README.md").read_text())]
    assert heads == list(runbook.README_SECTIONS)
    assert "Decisions" not in heads
    rep = runbook.check(d)
    assert not rep.errors, rep.issues
    # an unfilled template passes the structure checks but warns about every placeholder
    warn = [i.message for i in rep.warnings if i.path == "README.md"]
    assert "the answer paragraph is still the template text" in warn
    for name in runbook.REQUIRED_SECTIONS:
        assert f"section '## {name}' is empty or still the template text" in warn


def test_check_filled_readme_has_no_template_warnings(checkout, run_json):
    run_json("runbook", "new", "filled")
    d = checkout / "private" / "runbooks" / "filled"
    readme = d / "README.md"
    text = readme.read_text()
    text = text.replace("One paragraph: what was asked, and the answer in brief.", "Glomeruli differ by model.")
    text = text.replace("\n> \n", "\n> Compare the models in the glomeruli.\n")
    text = text.replace("checked along the way. Describe each scientific choice (which region, which model) where it "
                        "was made.", "checked along the way.\n\nWe drew one ROI per glomerulus.")
    text = text.replace("question in the prompt.", "question in the prompt.\n\nModel A wins (confirmed).")
    text = text.replace("1. `cartoagent ...`: what this step does.", "1. `cartoagent roi ...`: draws the ROIs.")
    readme.write_text(text)
    warn = [i.message for i in runbook.check(d).warnings if i.path == "README.md"]
    assert not [w for w in warn if "template" in w], warn


def _readme(*sections, intro="The answer in brief.\n"):
    return "# T\n\n" + intro + "".join(f"\n## {s}\n\ntext\n" for s in sections)


def test_check_readme_sections(checkout, run_json):
    run_json("runbook", "new", "sections")
    d = checkout / "private" / "runbooks" / "sections"
    readme = d / "README.md"
    # the four required sections; Open questions is optional (warning)
    readme.write_text(_readme("Prompt", "How the prompt was handled", "Results", "Reproduce"))
    rep = runbook.check(d)
    assert not rep.errors and any("Open questions" in i.message for i in rep.warnings)
    # a missing required section is an error; headings inside a code fence do not count
    readme.write_text(_readme("Prompt", "Results", "Reproduce", "Open questions")
                      + "\n```\n## How the prompt was handled\n```\n")
    msgs = [i.message for i in runbook.check(d).errors]
    assert msgs == ["missing section '## How the prompt was handled'"]
    code, payload = run_json("runbook", "check", "sections")
    assert code == 4 and "fails 1 check" in payload["message"]
    # out of order, a Decisions section, no answer paragraph: warnings only
    readme.write_text(_readme("Results", "Prompt", "How the prompt was handled", "Reproduce", "Decisions",
                              "Open questions", intro=""))
    rep = runbook.check(d)
    warn = " ".join(i.message for i in rep.warnings)
    assert not rep.errors
    assert "out of order" in warn and "Decisions" in warn and "answer paragraph" in warn


def test_promote_asks_about_transcripts_under_json(checkout, run_json):
    run_json("runbook", "new", "ready", "--dataset", f"kidney={KIDNEY}")
    code, payload = run_json("runbook", "promote", "ready")
    assert code == 3 and payload["choices"] == ["--transcripts", "--no-transcripts"]


def test_promote_copies_record_not_results(checkout, run_json):
    run_json("runbook", "new", "ready", "--dataset", f"kidney={KIDNEY}")
    src = checkout / "private" / "runbooks" / "ready"
    (src / "transcripts" / "2026-11-03_abc.prompts.md").write_text("# s\n")
    (src / "summary" / "fig.png").write_bytes(b"png")
    (src / "results").mkdir()
    (src / "results" / "big.tsv").write_text("x\n")
    code, payload = run_json("runbook", "promote", "ready", "--no-transcripts")
    assert code == 0, payload
    dest = checkout / "runbooks" / "ready"
    assert (dest / "summary" / "fig.png").is_file()
    assert not (dest / "results").exists()
    assert not list((dest / "transcripts").glob("*.md"))
    meta = yaml.safe_load((dest / "runbook.yaml").read_text())
    assert meta["promoted"]["transcripts"] is False
    assert src.is_dir()                          # private copy kept unless --remove-private


def test_promote_with_transcripts_and_remove_private(checkout, run_json):
    run_json("runbook", "new", "ready", "--dataset", f"kidney={KIDNEY}")
    src = checkout / "private" / "runbooks" / "ready"
    (src / "transcripts" / "t.prompts.md").write_text("# s\n")
    (src / "results").mkdir()
    (src / "results" / "big.tsv").write_text("x\n")
    priv = checkout / "private"
    subprocess.run(["git", "-C", str(priv), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(priv), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   check=True)
    code, payload = run_json("runbook", "promote", "ready", "--transcripts", "--remove-private")
    assert code == 0, payload
    dest = checkout / "runbooks" / "ready"
    assert (dest / "transcripts" / "t.prompts.md").is_file()
    assert (dest / "results" / "big.tsv").is_file()          # moved, still untracked by the public .gitignore
    assert not src.exists()
    status = subprocess.run(["git", "-C", str(priv), "status", "--short"], capture_output=True, text=True).stdout
    assert "D  runbooks/ready/" in status                     # staged removal, not committed


def test_promote_refuses_failing_runbook(checkout, run_json):
    run_json("runbook", "new", "leaky", "--dataset", "local=/Users/someone/data/x")
    code, payload = run_json("runbook", "promote", "leaky", "--no-transcripts")
    assert code == 4 and "public checks" in payload["message"]
    assert not (checkout / "runbooks" / "leaky").exists()


def test_promote_refuses_existing_public(checkout, run_json):
    run_json("runbook", "new", "twice", "--dataset", f"kidney={KIDNEY}")
    (checkout / "runbooks" / "twice").mkdir()
    code, payload = run_json("runbook", "promote", "twice", "--no-transcripts")
    assert code == 4 and "already exists" in payload["message"]


def test_transcript_export(checkout, run_json, tmp_path):
    import json
    run_json("runbook", "new", "talk")
    session = tmp_path / "abcdef1234.jsonl"
    lines = [
        {"type": "user", "timestamp": "2026-11-03T10:00:00Z",
         "message": {"content": "Find glomeruli <system-reminder>hidden</system-reminder>"}},
        {"type": "assistant", "timestamp": "2026-11-03T10:00:05Z",
         "message": {"content": [{"type": "text", "text": "Detecting circles."}]}},
        {"type": "user", "timestamp": "2026-11-03T10:01:00Z",
         "message": {"content": [{"type": "tool_result", "content": "x"}]}},
    ]
    session.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(session), "--replies")
    assert code == 0 and payload["result"]["entries"] == 2
    text = (checkout / "private" / "runbooks" / "talk" / "transcripts" /
            "2026-11-03_abcdef12.dialogue.md").read_text()
    assert "Find glomeruli" in text and "hidden" not in text and "Detecting circles." in text
