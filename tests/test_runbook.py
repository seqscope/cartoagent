import re
import subprocess
import sys
from pathlib import Path

import json
import pytest
import yaml

from cartoagent import runbook
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout as nblayout
from helpers import earlier_layout as EARLIER
from helpers import notebooks as NB

KIDNEY = "xenium-human-kidney-igan-bull2024-20260516"


@pytest.fixture(autouse=True)
def no_pages_by_themselves(monkeypatch):
    """The tests of this file change a Runbook by hand and then check it, so the commands do not write the pages
    for a web browser here (CARTOAGENT_PAGES=off). The tests that are about the pages write them by name; the
    automatic writing is covered by tests/test_pages_refresh.py."""
    monkeypatch.setenv("CARTOAGENT_PAGES", "off")


def test_new_runbook_is_personal_without_a_group(checkout, workspace, run_json):
    code, payload = run_json("runbook", "new", "kidney-first-look", "--dataset", f"kidney={KIDNEY}")
    assert code == 0 and payload["result"]["location"] == "personal"
    assert "runbook share kidney-first-look" in payload["result"]["note"]     # how to make it a group Runbook
    d = workspace / "personal" / "kidney-first-look"
    # the notebook layout from the start: common/ and items/, no run.sh and no top-level results/
    for part in ("runbook.yaml", "prompts", "transcripts", "summary", "names", "common", "items"):
        assert (d / part).exists(), part
    assert not (d / "run.sh").exists() and not (d / "results").exists() and not (d / "README.md").exists()
    assert runbook.tracking(d).notebook_layout
    # the empty folders are kept by a tracked file, so a clone or a promoted copy is in the same layout
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(d)}
    assert {"common/.gitkeep", "items/.gitkeep"} <= tracked
    assert not [str(i) for i in runbook.check(d).issues if "run.sh" in str(i)]
    text = (d / "runbook.yaml").read_text()
    meta = yaml.safe_load(text)
    assert meta["name"] == "kidney-first-look" and meta["datasets"] == {"kidney": KIDNEY}
    assert meta["status"] == "draft" and "prompt" not in meta and "asks" not in meta
    # the prompt: and asks: blocks are there as comments, also after --dataset filled in the datasets
    assert "# prompt:\n#   file: prompts/" in text and "# asks:" in text and "steps:" in text
    assert not (checkout / "runbooks" / "kidney-first-look").exists()


def test_new_needs_a_workspace(checkout, run_json, monkeypatch, tmp_path):
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    monkeypatch.chdir(checkout)                          # the checkout holds no private work
    code, payload = run_json("runbook", "new", "abc")
    assert code == 4 and "workspace init" in payload["message"]
    assert run_json("runbook", "new", "abc", "--public")[0] == 0


def test_new_public_and_duplicate_names(checkout, run_json):
    assert run_json("runbook", "new", "pub-one", "--public")[0] == 0
    assert (checkout / "runbooks" / "pub-one" / "runbook.yaml").is_file()
    assert not (checkout / "runbooks" / "pub-one" / "README.md").exists()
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
    assert got == {("priv-one", "personal"), ("pub-one", "public")}


def test_check_sizes(checkout, run_json):
    run_json("runbook", "new", "sizes")
    d = checkout.parent / "ws" / "personal" / "sizes"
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


def test_a_new_runbook_is_not_sent_to_the_report_of_the_earlier_layout(checkout, run_json):
    """`runbook new` leaves summary/.gitkeep, which is no finding. The first check of a new Runbook must not
    tell the agent to write summary/report.yaml and run `report build`: that is the earlier layout."""
    run_json("runbook", "new", "nopage")
    d = checkout.parent / "ws" / "personal" / "nopage"
    assert (d / "summary" / ".gitkeep").is_file()
    said = lambda: [str(i) for i in runbook.check(d).issues if i.path == "summary/"]   # noqa: E731
    for public in (None, True):
        every = [str(i) for i in runbook.check(d, public=public).issues]
        assert not [s for s in every if "report.yaml" in s or "report build" in s or "summary/" in s], every
    # something in summary/ and no Report: the way to the Report of this layout
    (d / "summary" / "scores.tsv").write_text("a\tb\n1\t2\n")
    assert said() == ["warning: summary/: no Report yet: start it with `cartoagent notebook new --report --runbook "
                      "nopage`, write the claims in summary/claims.yaml, then run `cartoagent report export "
                      "--runbook nopage` (skill session-report)"]


OLD_PAGE_WARNING = ("no Summary page summary/report.html: write summary/report.yaml and run "
                    "`cartoagent report build` (skill session-report)")


def _page_warnings(d):
    """The warnings of `runbook check` about the Runbook's page (the Summary page or the Report)."""
    return [(i.path, i.message) for i in runbook.check(d).warnings
            if "report.html" in i.message or "the Report is a draft" in i.message]


@pytest.mark.parametrize("stand_in", [False, True], ids=["old-layout", "stand-in-notebook"])
def test_check_without_claims_yaml_looks_for_the_summary_page_as_before(checkout, run_json, stand_in):
    """A Runbook of the earlier layout, and one whose summary notebook still builds from report.yaml: the same
    warning as before, about summary/report.html. A page at the Report's place does not count there."""
    run_json("runbook", "new", "oldpage")
    d = checkout.parent / "ws" / "personal" / "oldpage"
    summ = d / "summary"
    (summ / "report.yaml").write_text("title: t\n")
    if stand_in:
        from helpers import summary as S
        NB.write_nb(summ / "notebooks" / "summary.ipynb", S.STAND_IN_CELLS)
    else:
        (d / "run.sh").write_text("#!/usr/bin/env bash\n")
    assert _page_warnings(d) == [("summary/", OLD_PAGE_WARNING)]
    (summ / "results").mkdir(exist_ok=True)
    (summ / "results" / "report.html").write_text("<html></html>")
    (summ / "results" / "report.draft.html").write_text("<html></html>")
    assert _page_warnings(d) == [("summary/", OLD_PAGE_WARNING)]
    (summ / "report.html").write_text("<html></html>")
    assert _page_warnings(d) == []


def test_check_with_claims_yaml_looks_for_the_report_and_warns_about_a_draft(checkout, run_json):
    from cartoagent.report import shapes
    run_json("runbook", "new", "newpage")
    d = checkout.parent / "ws" / "personal" / "newpage"
    f = shapes.files(d)
    f["claims"].write_text("title: t\n")
    # no Report yet: the warning names its place and `report export`; the old place does not count
    (path, message), = _page_warnings(d)
    assert path == "summary/" and message.startswith("no Report summary/results/report.html: run `cartoagent "
                                                     "report export --runbook newpage`")
    (d / "summary" / "report.html").write_text("<html></html>")
    assert len(_page_warnings(d)) == 1 and "report build" not in _page_warnings(d)[0][1]
    (d / "summary" / "report.html").unlink()
    # the Report is there
    f["html"].parent.mkdir(parents=True, exist_ok=True)
    f["html"].write_text("<html></html>")
    assert _page_warnings(d) == []
    # a Draft is the newest export: the count comes from the export's Record
    f["draft"].write_text("<html></html>")
    finding = {"kind": "number-changed", "what": "n", "was": "1", "now": "2"}
    f["record"].write_text(json.dumps({"params": {"draft": True, "pending": {
        "claims": {"c_a": [finding, finding], "lead": [finding]}, "report": [finding]}}}))
    (path, message), = _page_warnings(d)
    assert path == "summary/results/report.draft.html"
    assert message.startswith("the Report is a draft: 4 findings not re-checked. Run `cartoagent report export "
                              "--runbook newpage`")
    assert "report recheck" in message and "no Report yet" not in message
    # the Draft has its own Record beside it; the Report's Record is then the one of the kept Report
    f["draft_record"].write_text(json.dumps({"params": {"draft": True, "pending": {
        "claims": {"c_a": [finding]}, "report": [finding]}}}))
    f["record"].write_text(json.dumps({"params": {"draft": False, "pending": {"claims": {}, "report": []}}}))
    assert _page_warnings(d)[0][1].startswith("the Report is a draft: 2 findings not re-checked.")
    f["draft_record"].unlink()
    # no Record (or one of an export that was not a Draft): the pending file in summary/cache/
    f["record"].write_text(json.dumps({"params": {"draft": False, "pending": {"claims": {}, "report": []}}}))
    f["pending"].parent.mkdir(parents=True, exist_ok=True)
    f["pending"].write_text(json.dumps({"claims": {"c_a": {"findings": [finding], "key": "k"}}, "report": []}))
    assert _page_warnings(d)[0][1].startswith("the Report is a draft: 1 finding not re-checked.")
    # neither says how many: the warning is still given
    f["pending"].unlink()
    f["record"].write_text("not json")
    assert _page_warnings(d)[0][1].startswith("the Report is a draft: findings not re-checked.")
    # a Draft and no Report at all: one warning, which says both
    f["html"].unlink()
    (path, message), = _page_warnings(d)
    assert "the Report is a draft" in message and "There is no Report yet (summary/results/report.html)" in message
    # the next export with nothing pending removes the Draft
    f["draft"].unlink()
    f["html"].write_text("<html></html>")
    assert _page_warnings(d) == []


PROMPT = "prompts/2026-11-21-question.md"


def _add_prompt(d, text="Compare the models in the glomeruli.\n", meta=True):
    """Give the Runbook folder `d` a prompt file, named in runbook.yaml (meta=True) or only in prompts/."""
    (d / PROMPT).parent.mkdir(parents=True, exist_ok=True)
    (d / PROMPT).write_text(text)
    if meta:
        m = yaml.safe_load((d / "runbook.yaml").read_text())
        m["prompt"] = {"file": PROMPT, "summary": ["Compare the models.", "In the glomeruli only."]}
        m["summary"] = m.get("summary") or "The models agree in the glomeruli."
        runbook.write_meta(d, m)


def test_public_rules_catch_paths_and_local_datasets(checkout, run_json):
    run_json("runbook", "new", "leaky", "--dataset", "local=/Users/someone/data/x")
    d = checkout.parent / "ws" / "personal" / "leaky"
    _add_prompt(d, "Data at /Users/someone/data and personal/other.\n")
    priv = runbook.check(d)
    assert not priv.errors                       # private rules: a local path is only a warning
    pub = runbook.check(d, public=True)
    msgs = " ".join(i.message for i in pub.errors)
    assert "local path" in msgs and "absolute path" in msgs and "private work" in msgs
    # transcripts: path findings are warnings for the user to review
    (d / PROMPT).write_text("Compare the models.\n")
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    meta["datasets"] = {"kidney": KIDNEY}
    runbook.write_meta(d, meta)
    (d / "transcripts" / "s.prompts.md").write_text("look in /Users/someone/x\n")
    rep = runbook.check(d, public=True)
    assert not rep.errors and any("absolute path" in i.message for i in rep.warnings)


def test_a_new_runbook_has_no_readme_and_warns_about_its_prompt(checkout, run_json):
    run_json("runbook", "new", "fresh")
    d = checkout.parent / "ws" / "personal" / "fresh"
    assert not (d / "README.md").exists()
    rep = runbook.check(d)
    assert not rep.errors, rep.issues
    assert not [i for i in rep.issues if "README" in str(i)]
    (warn,) = [i for i in rep.warnings if i.path == "prompts/"]
    assert warn.message.startswith("no prompt: put the prompt given to the agent, word for word")
    # the answer the Front page opens with is asked for too
    assert [i.message for i in rep.warnings if i.path == "runbook.yaml"] == [
        "summary: is empty: write the answer to the prompt there in two or three sentences; the Front page opens "
        "with it"]
    # under the public rules a Runbook without its prompt or its answer cannot be promoted
    assert [i.path for i in runbook.check(d, public=True).errors] == ["prompts/", "runbook.yaml"]
    # a Markdown file in prompts/ is the prompt when runbook.yaml names none; what was asked is still missing
    _add_prompt(d, meta=False)
    assert runbook.prompt_files(d) == ([PROMPT], [])
    about = [i for i in runbook.check(d).issues if "prompt:" in str(i)]
    assert [(i.level, i.path) for i in about] == [("warning", "runbook.yaml")]
    assert about[0].message.startswith("prompt: summary: is missing: say what was asked in 4 to 6 short bullets "
                                       "under prompt: summary:")
    assert "error: runbook.yaml: prompt: summary: is missing" in " ".join(
        str(i) for i in runbook.check(d, public=True).errors)
    _add_prompt(d)                                       # named, with its bullets, and the answer written
    assert not [i for i in runbook.check(d, public=True).issues if "prompt" in str(i) or "summary:" in str(i)]


def _pages(d):
    from cartoagent.pages import write as pages_write
    assert pages_write.write_all(d)["problems"] == []


def test_runbook_new_saves_the_prompt_it_is_given(checkout, run_json, tmp_path, monkeypatch):
    """Saving the prompt is one option of the command that creates the Runbook, the same for every agent."""
    monkeypatch.setenv("CARTOAGENT_AGENT", "Codex")
    asked = "Compare the two models:\n  (i) in the glomeruli;\n  (ii) in the infiltrate.\n\nName a winner.\n"
    (tmp_path / "asked.txt").write_text(asked)
    code, out = run_json("runbook", "new", "asked", "--prompt-file", str(tmp_path / "asked.txt"))
    assert code == 0, out
    d = checkout.parent / "ws" / "personal" / "asked"
    saved = out["result"]["prompt"]
    assert re.fullmatch(r"prompts/\d{4}-\d\d-\d\d-question\.md", saved)
    assert (d / saved).read_text() == asked                    # word for word, byte for byte
    meta = runbook.load_meta(d)
    assert meta["prompt"] == {"file": saved, "agent": "Codex", "date": saved[len("prompts/"):][:10]}
    text = (d / "runbook.yaml").read_text()
    assert "# prompt:" not in text and "  # summary:" in text  # the bullets are left to fill in, as a comment
    assert "# asks:" in text and "# untracked:" in text         # the other comments of the template stay
    assert runbook.prompt_files(d) == ([saved], [])
    from cartoagent.pages.context import Context
    assert Context(d).prompt == {"files": [saved], "label": None, "agent": "Codex", "date": meta["prompt"]["date"],
                                 "summary": []}
    _pages(d)
    assert "Name a winner." in (d / "prompt.html").read_text() and "Given to Codex" in (d / "index.html").read_text()
    said = [str(i) for i in runbook.check(d).issues]
    assert not [s for s in said if "no prompt" in s] and [s for s in said if "prompt: summary: is missing" in s]
    # without the option the prompt block stays a comment, and the command says what is still to do
    code, out = run_json("runbook", "new", "unasked")
    assert code == 0 and out["result"]["prompt"] is None
    text = (checkout.parent / "ws" / "personal" / "unasked" / "runbook.yaml").read_text()
    assert "# prompt:" in text
    # the block shown as comments asks for what the runbooks skill asks for, in the skill's words
    assert "#   agent: Claude Code  # the agent the prompt was given to" in text
    assert "#   date: '" in text and "# the day the prompt was given, in quotes" in text
    assert "#   # label: not a verbatim prompt; reconstructed post-hoc" in text
    assert "optional" not in text.split("# prompt:")[1].split("# Sentences")[0]
    assert "written down afterwards" not in text
    assert runbook.load_meta(checkout.parent / "ws" / "personal" / "unasked").get("prompt") is None
    block = "\n".join(ln[2:] for ln in text.split("# prompt:")[1].split("# Sentences")[0].splitlines()
                      if ln.startswith("#   ")).replace("# label:", "label:")
    filled = yaml.safe_load("prompt:\n" + block)["prompt"]              # the example is YAML when uncommented
    assert sorted(filled) == ["agent", "date", "file", "label", "summary"]
    assert filled["label"] == "not a verbatim prompt; reconstructed post-hoc"
    # an empty prompt and a missing file are refused before anything is created
    (tmp_path / "empty.txt").write_text(" \n")
    for bad in ("empty.txt", "none.txt"):
        code, out = run_json("runbook", "new", "refused", "--prompt-file", str(tmp_path / bad))
        assert code == 4 and "--prompt-file" in out["message"]
        assert not (checkout.parent / "ws" / "personal" / "refused").exists()


def test_runbook_new_reads_the_prompt_from_standard_input(checkout, run_json, monkeypatch):
    import io
    monkeypatch.delenv("CARTOAGENT_AGENT", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO("Find the glomeruli.\n"))
    code, out = run_json("runbook", "new", "piped", "--prompt-file", "-")
    assert code == 0, out
    d = checkout.parent / "ws" / "personal" / "piped"
    assert (d / out["result"]["prompt"]).read_text() == "Find the glomeruli.\n"
    assert "agent" not in runbook.load_meta(d)["prompt"]


def test_check_the_prompt_named_in_runbook_yaml(checkout, run_json):
    run_json("runbook", "new", "prompted")
    d = checkout.parent / "ws" / "personal" / "prompted"
    _add_prompt(d)
    assert runbook.prompt_files(d) == ([PROMPT], [])
    assert not [i for i in runbook.check(d).issues if "prompt" in str(i)]
    # an empty prompt file warns, and is an error under the public rules
    (d / PROMPT).write_text("  \n")
    assert [i.message for i in runbook.check(d).warnings if i.path == PROMPT] == [
        "the prompt file is empty: put the prompt given to the agent in it, word for word"]
    assert [i.path for i in runbook.check(d, public=True).errors] == [PROMPT]
    (d / PROMPT).write_text("Compare.\n")
    # several files; a missing one, one outside the folder and a prompt: that is not a mapping are errors
    (d / "prompts" / "b.md").write_text("Then redo the figures.\n")
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    meta["prompt"] = {"file": [PROMPT, "prompts/b.md"], "label": "reconstructed", "agent": "Codex"}
    runbook.write_meta(d, meta)
    assert runbook.prompt_files(d) == ([PROMPT, "prompts/b.md"], [])
    meta["prompt"]["file"] = [PROMPT, "prompts/gone.md", "../outside.md"]
    runbook.write_meta(d, meta)
    files, probs = runbook.prompt_files(d)
    assert files == [PROMPT] and [m for _, m in probs] == [
        "prompt: file: prompts/gone.md is not there",
        "prompt: file: '../outside.md' must be a path inside the Runbook, relative to this folder"]
    assert [i.message for i in runbook.check(d).errors] == [m for _, m in probs]
    meta["prompt"] = 7
    runbook.write_meta(d, meta)
    assert [i.message for i in runbook.check(d).errors][0].startswith("prompt: must be a mapping")
    # `prompt:` may be just the path, or a list of paths: the check reads it as the pages do
    from cartoagent.pages.context import prompt_of
    for value, files in ((PROMPT, [PROMPT]), ([PROMPT, "prompts/b.md"], [PROMPT, "prompts/b.md"])):
        meta["prompt"] = value
        runbook.write_meta(d, meta)
        assert runbook.prompt_files(d) == (files, []) and prompt_of(d)["files"] == files
        assert not runbook.check(d).errors
    # summary bullets and asks: lists of sentences
    meta["prompt"] = {"file": [PROMPT, "prompts/b.md"], "summary": "one line"}
    meta["asks"] = {"a": 1}
    runbook.write_meta(d, meta)
    warn = [i.message for i in runbook.check(d).warnings if i.path == "runbook.yaml"]
    assert any(w.startswith("prompt: summary: must be a list") for w in warn)
    assert any(w.startswith("asks: must be a list") for w in warn)
    # fewer than two bullets do not say what was asked
    meta["prompt"]["summary"] = ["Compare the models."]
    del meta["asks"]
    runbook.write_meta(d, meta)
    assert [i.message for i in runbook.check(d).warnings if i.path == "runbook.yaml"][0].startswith(
        "prompt: summary: is missing or has one bullet only")
    assert "runbook.yaml" in [i.path for i in runbook.check(d, public=True).errors]


def test_a_prompt_file_that_is_not_listed_is_named(checkout, run_json):
    """A follow-up prompt saved in prompts/ and not added to prompt: file: would be left off the Prompt page
    without a word."""
    run_json("runbook", "new", "followed")
    d = checkout.parent / "ws" / "personal" / "followed"
    _add_prompt(d)
    (d / "prompts" / "2026-11-22-followup.md").write_text("Then add CD4 to the dot plot.\n")
    _pages(d)
    assert "Then add CD4" not in (d / "prompt.html").read_text()
    warn = [i.message for i in runbook.check(d).warnings if i.path == "prompts/2026-11-22-followup.md"]
    assert warn == ["this prompt is not shown on the Prompt page: add it to prompt: file: in runbook.yaml (a list, "
                    "in the order the prompts were given) and bring the bullets of prompt: summary: up to date"]
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    meta["prompt"]["file"] = [PROMPT, "prompts/2026-11-22-followup.md"]
    runbook.write_meta(d, meta)
    assert not [i for i in runbook.check(d).issues if "followup" in str(i)]
    # without prompt: in runbook.yaml every Markdown file of prompts/ is shown, so none is named
    del meta["prompt"]
    runbook.write_meta(d, meta)
    assert not [i for i in runbook.check(d).issues if "not shown" in str(i)]


OLD_PAGE = ("<!-- Written by cartoagent (cartoagent runbook index toy). Do not edit: this page is written again "
            "after cartoagent commands run. -->\n<!doctype html>\n<html></html>\n")


def test_check_names_pages_that_are_no_longer_made_and_the_public_rules_refuse_them(workspace, checkout, run_json):
    fx = _toy(workspace / "personal")
    (fx.root / "guide.html").write_text(OLD_PAGE)
    (fx.tiles / "notebooks" / "01-tiles.html").write_text(OLD_PAGE)
    (fx.tiles / "results" / "flow.sankey.html").parent.mkdir(parents=True, exist_ok=True)
    (fx.tiles / "results" / "flow.sankey.html").write_text("<html></html>")
    nb = json.loads(fx.tiles_nb.read_text())
    nb["cells"].insert(0, {"cell_type": "markdown", "metadata": {}, "source": [
        "See [the page](01-tiles.html), [the guide](../../../guide.html), [the front](../../../index.html), "
        "[a flow](../results/flow.sankey.html) and [a notebook](../../02-loose/notebooks/02-loose.ipynb)."]})
    fx.tiles_nb.write_text(json.dumps(nb))
    rep = runbook.check(fx.root)
    assert not rep.errors, rep.errors
    warn = {i.path: i.message for i in rep.warnings}
    assert warn["guide.html"].startswith(f"this page is no longer made; cartoagent runbook index "
                                         f"{runbook.reach(fx.root)} deletes it.")
    assert "docs/guides/working-with-an-agent.md" in warn["guide.html"]
    page = "common/01-tiles/notebooks/01-tiles.html"
    assert warn[page] == (f"1 page beside a notebook: {page}. These pages are no longer made; cartoagent runbook "
                          f"index {runbook.reach(fx.root)} deletes them")
    nbw = warn["common/01-tiles/notebooks/01-tiles.ipynb"]
    assert nbw.startswith("a note links to a page for the web browser: 01-tiles.html, ../../../guide.html, "
                          "../../../index.html. A notebook links only to other notebooks")
    assert "sankey" not in nbw                   # a result file that is HTML is not a page
    assert runbook.old_notebook_pages(fx.root) == [page] and runbook.foreign_notebook_pages(fx.root) == []
    # under the public rules each of the three is an error, and Promotion refuses the Runbook
    errors = {i.path: i.message for i in runbook.check(fx.root, public=True).errors}
    assert set(errors) == {"guide.html", page, "common/01-tiles/notebooks/01-tiles.ipynb"}
    code, out = run_json("runbook", "check", "toy", "--public")
    assert code == 4 and "3 check(s)" in out["message"]
    code, out = run_json("runbook", "promote", "toy", "--no-transcripts", "--check-only")
    assert code == 4 and "fails the public checks" in out["message"] and "guide.html" in out["message"]
    assert not (checkout / "runbooks" / "toy").exists()
    # `runbook index` takes the two old pages away; the link in the notebook is for a person to change
    (fx.root / "index.html").write_text("")
    code, out = run_json("runbook", "index", "toy")
    assert code == 0 and sorted(out["result"]["removed"]) == sorted(["guide.html", page])
    assert set(i.path for i in runbook.check(fx.root, public=True).errors) == {
        "common/01-tiles/notebooks/01-tiles.ipynb"}


def test_a_page_that_cartoagent_did_not_write_is_named_and_never_deleted(workspace, run_json):
    """The user's own guide.html, or what `jupyter nbconvert --to html` leaves beside a notebook."""
    fx = _toy(workspace / "personal")
    page = "common/01-tiles/notebooks/01-tiles.html"
    mine = {"guide.html": "<html><body>my guide</body></html>", page: "<!DOCTYPE html>\n<html>nbconvert</html>"}
    for rel, text in mine.items():
        (fx.root / rel).write_text(text)
    assert runbook.old_notebook_pages(fx.root) == [] and runbook.foreign_notebook_pages(fx.root) == [page]
    warn = {i.path: i.message for i in runbook.check(fx.root).warnings}
    assert warn["guide.html"].startswith("a Runbook has no guide.html, and cartoagent did not write this one, so no "
                                         "command deletes it: move it out of the Runbook.")
    assert warn[page].startswith(f"1 HTML file beside a notebook, not written by cartoagent: {page}.")
    assert "move them out of notebooks/" in warn[page] and "runbook index" not in warn["guide.html"] + warn[page]
    assert {"guide.html", page} <= {i.path for i in runbook.check(fx.root, public=True).errors}
    code, out = run_json("runbook", "index", "toy")
    assert code == 0 and out["result"]["removed"] == [] and out["result"]["left"] == ["guide.html", page]
    for rel, text in mine.items():
        assert (fx.root / rel).read_text() == text


def test_promote_asks_about_transcripts_under_json(checkout, run_json):
    run_json("runbook", "new", "ready", "--dataset", f"kidney={KIDNEY}")
    code, payload = run_json("runbook", "promote", "ready")
    assert code == 3 and payload["choices"] == ["--transcripts", "--no-transcripts"]


def test_promote_copies_record_not_results(checkout, run_json):
    run_json("runbook", "new", "ready", "--dataset", f"kidney={KIDNEY}")
    src = checkout.parent / "ws" / "personal" / "ready"
    _add_prompt(src)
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
    src = checkout.parent / "ws" / "personal" / "ready"
    _add_prompt(src)
    (src / "transcripts" / "t.prompts.md").write_text("# s\n")
    (src / "results").mkdir()
    (src / "results" / "big.tsv").write_text("x\n")
    code, payload = run_json("runbook", "promote", "ready", "--transcripts", "--remove-private")
    assert code == 0, payload
    dest = checkout / "runbooks" / "ready"
    assert (dest / "transcripts" / "t.prompts.md").is_file()
    assert (dest / "results" / "big.tsv").is_file()          # moved, still untracked by the public .gitignore
    assert not src.exists()                                   # a personal copy is simply removed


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


# ---------------------------------------------------------------- local: / public: Aliases (ADR 0010)

def _set_datasets(d, datasets):
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    meta["datasets"] = datasets
    runbook.write_meta(d, meta)


def _msgs(issues):
    return " ".join(i.message for i in issues)


def test_alias_keys_local_and_public_are_read():
    meta = {"datasets": {"kidney": {"local": "../../data/run", "public": KIDNEY, "expansion": 1},
                         "old": {"ref": KIDNEY},
                         "both": {"ref": KIDNEY, "public": KIDNEY, "local": "~/data/run"},
                         "only": {"local": "../run"},
                         "plain": KIDNEY}}
    entries, probs = runbook.dataset_entries(meta)
    assert not probs, probs
    assert entries["kidney"] == {"ref": KIDNEY, "local": "../../data/run", "public": KIDNEY, "expansion": 1.0,
                                 "samples": None}
    assert entries["old"]["ref"] == KIDNEY and entries["old"]["local"] is None and entries["old"]["public"] is None
    assert entries["both"]["ref"] == KIDNEY                      # ref: is a synonym of public:
    assert entries["only"]["ref"] is None and entries["only"]["local"] == "../run"
    assert entries["plain"]["ref"] == KIDNEY
    assert runbook.alias_ref(meta["datasets"]["kidney"]) == KIDNEY
    assert runbook.alias_ref(meta["datasets"]["only"]) == "../run"
    assert runbook.local_aliases(meta) == {"kidney": {"local": "../../data/run", "public": KIDNEY},
                                           "both": {"local": "~/data/run", "public": KIDNEY},
                                           "only": {"local": "../run", "public": None}}


@pytest.mark.parametrize("entry, needle", [
    ({"ref": KIDNEY, "public": "other-id"}, "ref: is a synonym of public:"),
    ({"public": "../data/run"}, "put the path under local:"),
    ({"public": "/abs/catalog.yaml"}, "put the path under local:"),
    ({"local": "../run", "ref": "./cartl/catalog.yaml"}, "ref: is the public reference"),
    ({"local": "s3://bucket/x/catalog.yaml"}, "local: is a folder or Catalog on this machine"),
    ({"local": ["a", "b"], "public": KIDNEY}, "expected one reference"),
    ({"expansion": 2}, "no Dataset reference (ref:, public: or local:)"),
    ({"lokal": "../run", "public": KIDNEY}, "unknown key(s) lokal"),
])
def test_alias_keys_validation(entry, needle):
    _, probs = runbook.dataset_entries({"datasets": {"k": entry}})
    assert any(level == "error" and needle in msg for level, msg in probs), probs


def test_write_meta_orders_alias_keys(checkout, run_json):
    run_json("runbook", "new", "order")
    d = checkout.parent / "ws" / "personal" / "order"
    _set_datasets(d, {"kidney": {"samples": {"rep1": {"x": 1, "basis": "b"}}, "public": KIDNEY,
                                 "local": "../run"}})
    text = (d / "runbook.yaml").read_text()
    assert text.index("local:") < text.index("public:") < text.index("samples:")


def test_check_local_only_alias_warns_private_errors_public(checkout, run_json):
    run_json("runbook", "new", "localonly")
    d = checkout.parent / "ws" / "personal" / "localonly"
    _set_datasets(d, {"kidney": {"local": "../../data/run"}})
    priv = runbook.check(d)
    assert not priv.errors and "local path only" in _msgs(priv.warnings)
    pub = runbook.check(d, public=True)
    assert "local path only" in _msgs(pub.errors) and "add public:" in _msgs(pub.errors)


def test_check_local_and_public_alias_is_accepted(checkout, run_json):
    run_json("runbook", "new", "paired")
    d = checkout.parent / "ws" / "personal" / "paired"
    _add_prompt(d)
    for local in ("../../data/run", "~/data/run", "/Users/someone/data/run"):
        _set_datasets(d, {"kidney": {"local": local, "public": KIDNEY}})
        assert not [i for i in runbook.check(d).issues if i.path == "runbook.yaml"], local    # private: any path
    _set_datasets(d, {"kidney": {"local": "../../data/run", "public": KIDNEY},
                      "brain": {"local": "~/data/brain", "ref": "s3://cartostore/data/x/catalog.yaml"}})
    assert not runbook.check(d, public=True).errors           # public rules: relative or ~ is fine
    _set_datasets(d, {"kidney": {"local": "/data/lab/run", "public": KIDNEY}})
    errs = runbook.check(d, public=True).errors
    assert any("absolute path" in i.message and "relative to the Runbook folder" in i.message for i in errs)


def test_check_bare_relative_ref_on_disk_is_a_local_path(checkout, run_json):
    run_json("runbook", "new", "bare", "--dataset", "kidney=mydata")
    d = checkout.parent / "ws" / "personal" / "bare"
    assert "local path" not in _msgs(runbook.check(d).issues)                     # an id-shaped name: CartoStore id
    (d / "mydata").mkdir()                                     # ... until a folder of that name exists
    assert "is a local path (mydata)" in _msgs(runbook.check(d).warnings)
    assert "is a local path (mydata)" in _msgs(runbook.check(d, public=True).errors)
    assert runbook.is_local_ref("mydata", d) and not runbook.is_local_ref("mydata", d / "results")
    assert not runbook.is_local_ref("s3://b/k/catalog.yaml", d) and runbook.is_local_ref("../x", None)


def test_alias_resolution_prefers_local_then_public(checkout, run_json, capsys):
    from cartoagent import dataset as D
    run_json("runbook", "new", "resolve")
    d = checkout.parent / "ws" / "personal" / "resolve"
    _set_datasets(d, {"kidney": {"local": "run", "public": KIDNEY}})
    aliases, name, folder = D.runbook_aliases("resolve")
    assert aliases == {"kidney": KIDNEY} and name == "resolve"
    _, entries, _, _ = D._runbook_context("resolve")
    e = entries["kidney"]
    assert D._alias_target("kidney", e, folder) == (KIDNEY, None)          # local missing: public, with a warning
    assert "not found on this machine" in capsys.readouterr().err
    (d / "run").mkdir()
    assert D._alias_target("kidney", e, folder) == (str(d / "run"), KIDNEY)  # local exists: public: hints the public copy


def test_promote_requires_public_for_local_aliases(checkout, run_json):
    run_json("runbook", "new", "fromrun")
    src = checkout.parent / "ws" / "personal" / "fromrun"
    _add_prompt(src)
    _set_datasets(src, {"kidney": {"local": "../../data/run"}})
    code, payload = run_json("runbook", "promote", "fromrun", "--no-transcripts")
    assert code == 4 and "public checks" in payload["message"] and "add public:" in payload["message"]
    assert not (checkout / "runbooks" / "fromrun").exists()
    _set_datasets(src, {"kidney": {"local": "../../data/run", "public": KIDNEY}})
    (src / "results").mkdir()
    (src / "results" / "comp.provenance.json").write_text(
        '{"inputs": {"dataset": {"input_kind": "local-run", "route": "fic"}}}')
    (src / "results" / "other.provenance.json").write_text('{"inputs": {"dataset": {"route": "pmtiles"}}}')
    code, payload = run_json("runbook", "promote", "fromrun", "--no-transcripts")
    assert code == 0, payload
    res = payload["result"]
    assert res["local_aliases"] == {"kidney": {"local": "../../data/run", "public": KIDNEY}}
    assert res["fic_route_outputs"] == ["results/comp.provenance.json"]
    assert any("local-only" in w and "kidney" in w for w in res["warnings"])
    meta = yaml.safe_load((checkout / "runbooks" / "fromrun" / "runbook.yaml").read_text())
    assert meta["datasets"]["kidney"] == {"local": "../../data/run", "public": KIDNEY}


def test_fic_route_outputs_catch_mixed_routes(tmp_path):
    """A draw that mixes Routes records route None and routes [...]; a local record with fic files read counts too."""
    res = tmp_path / "results"
    res.mkdir()
    (res / "a.factors.provenance.json").write_text(json.dumps(
        {"inputs": {"dataset": {"input_kind": "local-run", "route": None, "fic_files": ["fic/x"]},
                    "routes": ["fic", "pmtiles"]}}))
    (res / "b.provenance.json").write_text(json.dumps(
        {"inputs": {"dataset": {"input_kind": "local-run", "route": None, "fic_files": ["fic/samples/s/s.tiled"]}}}))
    (res / "c.provenance.json").write_text(json.dumps(
        {"inputs": {"dataset": {"input_kind": "local-run", "route": "pmtiles", "fic_files": []}}}))
    assert runbook.fic_route_outputs(tmp_path) == ["results/a.factors.provenance.json", "results/b.provenance.json"]


def test_public_rules_catch_run_root_on_any_mount(checkout, run_json):
    """A Dataset record's run_root (or catalog) under /Volumes, /mnt, /data ... is a machine path too."""
    run_json("runbook", "new", "mounts")
    d = checkout.parent / "ws" / "personal" / "mounts"
    (d / "summary").mkdir(exist_ok=True)
    (d / "summary" / "comp.provenance.json").write_text(json.dumps(
        {"inputs": {"dataset": {"input_kind": "local-run", "run_root": "/Volumes/lab-data/runs/kidney-run",
                                "catalog": "cartl/samples/rep1/catalog.yaml"}}}))
    errs = _msgs(runbook.check(d, public=True).errors)
    assert "run_root: /Volumes/lab-data/runs/kidney-run" in errs and "catalog: cartl" not in errs


# ---------------------------------------------------------------- the notebook layout (ADR 0011, 0012)

NOTE = "left out (large): common/01-tiles/results/ 10 MB"
FIX = "cartoagent notebook run 02-loose"         # the short name: the unit has one notebook
DECL_CELL = 'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=["results/loose.tsv"])'


def _toy(base, name="toy"):
    """The small notebook Runbook of tests/helpers/notebooks.py under `base`, with a prompt, so that it passes."""
    fx = NB.fixture_runbook(base, made=True, name=name)
    _add_prompt(fx.root)
    # a Transcript, so that `runbook check` has no note about a missing one
    (fx.root / "transcripts").mkdir(exist_ok=True)
    (fx.root / "transcripts" / "2026-11-21_abcdef12.prompts.md").write_text("# Session\n")
    return fx


def _sized(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.truncate(size)


def _add_meta(root, text):
    meta = root / "runbook.yaml"
    meta.write_text(meta.read_text() + text)


def _at(rep, path, level=None):
    return [i.message for i in rep.issues if i.path == path and (level is None or i.level == level)]


def _stream(text, name="stdout"):
    return {"output_type": "stream", "name": name, "text": text}


def _shown(data):
    return {"output_type": "display_data", "metadata": {}, "data": data}


def _loose_nb(fx, *outputs, source="print('x')", decl=DECL_CELL, metadata=None):
    """Rewrite the notebook of common/02-loose: its declaration, then one cell with these stored outputs. The
    cells are numbered, as an editor leaves a notebook that was run and then changed: it is out of date, which
    a notebook that nothing reads may be, and it is not without the outputs of a run."""
    NB.write_nb(fx.loose_nb, [decl, {"cell_type": "code", "source": source, "outputs": list(outputs)}])
    NB.number_cells(fx.loose_nb)
    if metadata:
        nb = json.loads(fx.loose_nb.read_text())
        nb["metadata"].update(metadata)
        fx.loose_nb.write_text(json.dumps(nb))
    return "common/02-loose/notebooks/02-loose.ipynb"


def test_notebook_runbook_passes_and_needs_no_run_sh(workspace):
    fx = _toy(workspace / "personal")
    rep = runbook.check(fx.root)
    assert not rep.issues, [str(i) for i in rep.issues]            # no run.sh, and that is no warning here
    assert rep.as_dict()["notes"] == []
    rules = runbook.tracking(fx.root)
    assert rules.notebook_layout and not rules.left_out and not rules.gitignore_lines()
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert {"common/01-tiles/notebooks/01-tiles.ipynb", "common/01-tiles/notebooks/01-tiles.run.json",
            "common/01-tiles/scripts/tiles.py", "common/01-tiles/results/tiles.tsv",
            "items/01-panel/results/panel.panel.png"} <= tracked
    assert not hasattr(runbook, "TRACKED_PARTS")                   # the tracking rules decide (runbook.tracking)


def test_never_tracked_folders_at_any_depth(workspace):
    fx = _toy(workspace / "personal")
    for rel in ("common/01-tiles/cache/logs/step.log", "items/01-panel/cache/rebuilt/panel.panel.png",
                "backups/20261115-fix/common/01-tiles/results/tiles.tsv", "summary/cache/x.tsv",
                "common/01-tiles/notebooks/.ipynb_checkpoints/01-tiles-checkpoint.ipynb", "results/old.tsv"):
        _sized(fx.root / rel, 101 * 1024 ** 2)                     # over the hard limit, were it tracked
    rep = runbook.check(fx.root)
    # no size finding; the folder JupyterLab left is named, to be deleted
    assert [(i.level, i.path) for i in rep.issues] == [
        ("warning", "common/01-tiles/notebooks/.ipynb_checkpoints/")]
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert not [t for t in tracked if "cache" in t or "backups" in t or "checkpoint" in t or t.startswith("results")]


def test_large_group_is_left_out_by_check_and_promote(checkout, workspace, run_json):
    fx = _toy(workspace / "personal")
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)
    rep = runbook.check(fx.root)
    assert not rep.errors and not rep.warnings, [str(i) for i in rep.issues]   # no size warning: it is left out
    assert [str(i) for i in rep.notes] == [NOTE] and rep.as_dict()["notes"] == [NOTE]
    assert rep.as_dict()["ok"]
    code, payload = run_json("runbook", "check", "toy")
    assert code == 0 and payload["result"]["notes"] == [NOTE]
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert not [t for t in tracked if t.startswith("common/01-tiles/results/")]
    assert "common/01-tiles/notebooks/01-tiles.run.json" in tracked and "common/02-loose/results/loose.tsv" in tracked

    code, payload = run_json("runbook", "promote", "toy", "--no-transcripts")
    assert code == 0, payload
    res = payload["result"]
    assert res["left_out"] == [NOTE] and NOTE in res["warnings"]             # the command prints its warnings
    assert not [f for f in res["files"] if f.startswith("common/01-tiles/results/")]
    dest = checkout / "runbooks" / "toy"
    assert (dest / "common/01-tiles/notebooks/01-tiles.ipynb").is_file()
    assert (dest / "common/01-tiles/scripts/tiles.py").is_file()
    assert not (dest / "common/01-tiles/results").exists()
    assert (dest / "common/02-loose/results/loose.tsv").is_file()            # a small group is copied
    block = (dest / ".gitignore").read_text().splitlines()
    assert block == [runbook.GITIGNORE_BEGIN, "/common/01-tiles/results/", runbook.GITIGNORE_END]
    assert not (fx.root / ".gitignore").exists()                             # the private copy is not written to
    # the public copy holds no results of that group, and its block is still right: no word about .gitignore
    assert not _at(runbook.check(dest), ".gitignore")
    assert runbook.gitignore_state(dest)["current"]


def test_tracked_key_keeps_a_large_group_tracked(workspace):
    fx = _toy(workspace / "personal")
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)
    _add_meta(fx.root, "tracked:\n  - common/01-tiles\n  - common/09-none\n")
    rep = runbook.check(fx.root)
    assert not rep.notes and not rep.errors
    assert any("10 MB" in m for m in _at(rep, "common/01-tiles/results/big.bin", "warning"))   # the usual size rule
    assert any("'common/09-none' names no common group" in m for m in _at(rep, "runbook.yaml", "warning"))
    assert "common/01-tiles/results/big.bin" in {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}


@pytest.mark.parametrize("text, needle", [
    ("untracked: items/*/results/\n", "untracked: must be a list of path patterns"),
    ("tracked: {a: 1}\n", "tracked: must be a list of path patterns"),
    ("tracked:\n  - 3\n", "tracked: every entry must be a path pattern"),
    ("untracked:\n  - /Users/someone/x\n", "must be a path inside the Runbook"),
    ("untracked:\n  - ../other/results\n", "must be a path inside the Runbook"),
    ("untracked:\n  - common/**/results\n", "'**' is read only as the last part"),
    ("untracked:\n  - summary/x[1].html\n", "the characters [ ] and \\ are not read in a pattern"),
    ("untracked:\n  - runbook.yaml\n", "would take out runbook.yaml"),
    ("untracked:\n  - prompts/\n", "would take out the prompts/ folder"),
    ("untracked:\n  - '*.yaml'\n", "would take out runbook.yaml"),
    ("untracked:\n  - common\n", "would take out the notebooks/ folder of a common group"),
    ("untracked:\n  - common/02-loose\n", "would take out the notebooks/ folder of a common group"),
    ("untracked:\n  - items/*/scripts/\n", "would take out the scripts/ folder of an item"),
    ("untracked:\n  - summary/**\n", "would take out the notebooks/ folder of the summary"),
])
def test_untracked_and_tracked_must_be_lists_of_patterns(workspace, text, needle):
    fx = _toy(workspace / "personal")
    _add_meta(fx.root, text)
    assert any(needle in m for m in _at(runbook.check(fx.root), "runbook.yaml", "error"))


def test_untracked_patterns_are_written_for_git_as_cartoagent_reads_them(workspace):
    fx = _toy(workspace / "personal")
    _add_meta(fx.root, "untracked:\n  - ./items/01-panel/results\n  - '!keep'\n"
                       "  - common/02-loose/notebooks/02-loose.ipynb\n")       # one file of notebooks/ may be named
    rules = runbook.tracking(fx.root)
    assert not rules.problems
    assert rules.gitignore_lines() == ["/items/01-panel/results", "/!keep",
                                       "/common/02-loose/notebooks/02-loose.ipynb"]
    assert rules.skips("items/01-panel/results/panel.panel.png")
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert {"prompts/2026-11-21-question.md", "runbook.yaml"} <= tracked
    # a refused pattern is dropped, so the files a Runbook needs stay tracked
    _add_meta(fx.root, "  - runbook.yaml\n  - prompts\n  - common\n")
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert {"runbook.yaml", PROMPT, "common/01-tiles/notebooks/01-tiles.ipynb"} <= tracked


def test_untracked_key_is_honoured_by_check_and_promote(checkout, workspace, run_json):
    fx = _toy(workspace / "personal")
    _sized(fx.panel / "results" / "huge.bin", 101 * 1024 ** 2)
    (fx.root / "summary" / "results").mkdir(parents=True)
    (fx.root / "summary" / "results" / "report.v2.html").write_text("<p>at /Users/someone/x</p>")
    (fx.root / "summary" / "results" / "kept.tsv").write_text("a\n")
    assert any("100 MB" in i.message for i in runbook.check(fx.root).errors)
    assert "absolute path" in _msgs(runbook.check(fx.root, public=True).errors)
    _add_meta(fx.root, "untracked:\n  - items/*/results/\n  - summary/results/report*.html\n")
    for public in (False, True):
        rep = runbook.check(fx.root, public=public)
        assert not rep.errors, [str(i) for i in rep.errors]
    rules = runbook.tracking(fx.root)
    assert rules.untracked == ["items/*/results", "summary/results/report*.html"]
    assert rules.gitignore_lines() == ["/items/*/results", "/summary/results/report*.html"]
    assert rules.skips("items/01-panel/results/sub/x.png") and rules.skips("summary/results/report.v2.html")
    assert not rules.skips("summary/results/sub/report.html") and not rules.skips("items/01-panel/item.json")
    tracked = {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)}
    assert "items/01-panel/notebooks/01-panel.ipynb" in tracked and "summary/results/kept.tsv" in tracked
    assert not [t for t in tracked if t.startswith("items/01-panel/results/") or t.endswith(".html")]

    for p in runbook.transcript_files(fx.root):          # --remove-private refuses to lose a Transcript
        p.unlink()
    code, payload = run_json("runbook", "promote", "toy", "--no-transcripts", "--remove-private")
    assert code == 0, payload
    dest = checkout / "runbooks" / "toy"
    assert not [f for f in payload["result"]["files"] if "items/01-panel/results" in f or f.endswith(".html")]
    assert (dest / ".gitignore").read_text().splitlines()[1:-1] == ["/items/*/results",
                                                                    "/summary/results/report*.html"]
    # --remove-private deletes the private folder, so what tracking left out is moved over too (git ignores it)
    assert (dest / "items/01-panel/results/panel.panel.png").is_file()
    assert (dest / "summary/results/report.v2.html").is_file() and not fx.root.exists()


def test_gitignore_block_keeps_the_users_lines(tmp_path):
    fx = NB.fixture_runbook(tmp_path)
    gi = fx.root / ".gitignore"
    assert runbook.write_gitignore(fx.root)["changed"] is False and not gi.exists()     # nothing to list
    gi.write_text("*.tmp\n")
    _add_meta(fx.root, "untracked:\n  - items/*/results/\n")
    res = runbook.write_gitignore(fx.root)
    assert res["changed"] and res["lines"] == ["/items/*/results"]
    assert gi.read_text() == f"*.tmp\n\n{runbook.GITIGNORE_BEGIN}\n/items/*/results\n{runbook.GITIGNORE_END}\n"
    assert runbook.write_gitignore(fx.root)["changed"] is False                         # the same twice
    gi.write_text(gi.read_text() + "notes.txt\n")
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)
    runbook.write_gitignore(fx.root)
    assert gi.read_text().splitlines() == ["*.tmp", "", runbook.GITIGNORE_BEGIN, "/common/01-tiles/results/",
                                           "/items/*/results", runbook.GITIGNORE_END, "notes.txt"]
    assert runbook.gitignore_state(fx.root)["current"]
    (fx.tiles / "results" / "big.bin").unlink()
    meta = fx.root / "runbook.yaml"
    meta.write_text(meta.read_text().split("untracked:")[0])
    assert not runbook.gitignore_state(fx.root)["current"]
    runbook.write_gitignore(fx.root)
    assert gi.read_text() == "*.tmp\nnotes.txt\n"                                       # the block is gone


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def group_clone(tmp_path, workspace, monkeypatch):
    """A group repository cloned into the Workspace from an empty local stand-in (no network)."""
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)
    remote = tmp_path / "remotes" / "lab.git"
    remote.mkdir(parents=True)
    _git("init", "-q", "--bare", str(remote))
    clone = workspace / "groups" / "lab"
    _git("clone", "-q", str(remote), str(clone))
    return clone


def test_commit_skips_large_groups_and_untracked(checkout, group_clone, capsys):
    fx = _toy(group_clone / "runbooks")
    _add_meta(fx.root, "untracked:\n  - items/*/results/\n")
    _sized(fx.loose / "results" / "big.bin", 10 * 1024 ** 2 + 1)
    (fx.tiles / "cache" / "work.tsv").write_text("x\n")
    (fx.root / "backups" / "20261115-fix").mkdir(parents=True)
    (fx.root / "backups" / "20261115-fix" / "copy.tsv").write_text("x\n")
    (fx.tiles / "notebooks" / ".ipynb_checkpoints").mkdir()
    (fx.tiles / "notebooks" / ".ipynb_checkpoints" / "01-tiles-checkpoint.ipynb").write_text("{}")
    note = "left out (large): common/02-loose/results/ 10 MB"
    rep = runbook.check(fx.root)
    assert not rep.errors and [str(i) for i in rep.notes] == [note]
    assert any("not up to date" in m and "/common/02-loose/results/" in m for m in _at(rep, ".gitignore"))

    dry = runbook.commit("toy", dry_run=True)
    assert dry["left_out"] == [note] and dry["commit"] is None and not (fx.root / ".gitignore").exists()
    assert not [c for c in dry["changes"] if "02-loose/results" in c or "01-panel/results" in c or "cache" in c
                or "backups" in c or "checkpoint" in c]
    capsys.readouterr()
    res = runbook.commit("toy", message="toy: first")
    assert res["commit"] and res["left_out"] == [note]
    said = capsys.readouterr()                                               # one line, printed (stderr under --json)
    assert (said.out + said.err).splitlines().count(note) == 1
    files = _git("-C", str(group_clone), "ls-files").split()
    for kept in ("common/02-loose/notebooks/02-loose.ipynb", "common/02-loose/notebooks/02-loose.run.json",
                 "common/02-loose/scripts/loose.py", "common/01-tiles/results/tiles.tsv",
                 "items/01-panel/notebooks/01-panel.ipynb", ".gitignore"):
        assert f"runbooks/toy/{kept}" in files, kept
    assert not [f for f in files if "02-loose/results" in f or "01-panel/results" in f or "/cache/" in f
                or "backups" in f or "checkpoint" in f]
    assert (fx.root / ".gitignore").read_text().splitlines() == [
        runbook.GITIGNORE_BEGIN, "/common/02-loose/results/", "/items/*/results", runbook.GITIGNORE_END]
    assert not _at(runbook.check(fx.root), ".gitignore")                     # the block is up to date now
    # Nothing is left to commit, and git lists nothing: the group's .gitignore template names the never-tracked
    # folders (backups/ and .ipynb_checkpoints/), which cartoagent also took out of the commit itself.
    left = _git("-C", str(group_clone), "status", "--porcelain").split()
    assert left == []
    assert runbook.commit("toy")["commit"] is None


@pytest.mark.parametrize("rel, never, viewing", [
    ("items/01-x/cache", True, False),                      # the link of a unit to its cache folder
    ("summary/cache", True, False),
    ("common/01-a/cache/maps/a.png", True, False),
    ("cache", True, False),
    ("cache/items/01-x/maps/a.png", True, False),
    ("review", True, True),
    ("review/index.html", True, True),
    ("review/images/01-x/panel.png", True, True),
    ("items/01-x/previews", True, True),
    ("items/01-x/previews/01-x/maps--a.png", True, True),
    ("common/01-a/previews/01-a/plot--b.png", True, True),
    ("summary/previews/summary/a.png", True, True),
    ("items/01-x/results/previews/a.png", False, False),    # a results/ subfolder of that name is a result
    ("items/previews", False, False),
    ("common/01-a/results/cache.tsv", False, False),
    ("items/01-x/results/panel.png", False, False),
])
def test_never_tracked_covers_the_cache_link_review_and_previews(rel, never, viewing):
    assert runbook._never_tracked(rel) is never
    assert runbook.viewing_only(rel) is viewing


def _moved_cache(fx):
    """The toy Runbook in the layout of ADR 0021: each unit's cache is a link into <runbook>/cache, with a file;
    review/ and a unit's previews/ hold pictures."""
    import shutil
    from cartoagent.notebook import layout as nblayout
    for unit in (fx.tiles, fx.loose, fx.panel, fx.root / "summary"):
        if (unit / "cache").is_dir() and not (unit / "cache").is_symlink():
            shutil.rmtree(unit / "cache")
        if unit.is_dir():
            (nblayout.cache_dir(unit) / "work.tsv").write_text("x\n")
            assert (unit / "cache").is_symlink()
    (fx.root / "review" / "images" / "01-panel").mkdir(parents=True)
    (fx.root / "review" / "index.html").write_text("<html></html>")
    (fx.root / "review" / "images" / "01-panel" / "panel.panel.png").write_bytes(b"png")
    (fx.panel / "previews" / "01-panel").mkdir(parents=True)
    (fx.panel / "previews" / "01-panel" / "maps--a.png").write_bytes(b"png")


def test_commit_leaves_out_the_cache_links_review_and_previews(checkout, group_clone):
    fx = _toy(group_clone / "runbooks")
    _moved_cache(fx)
    assert not {rel.as_posix() for _, rel in runbook._tracked_files(fx.root)
                if rel.parts[0] in ("cache", "review") or "previews" in rel.parts or rel.name == "cache"}
    dry = runbook.commit("toy", dry_run=True)
    assert not [c for c in dry["changes"] if "cache" in c or "review" in c or "previews" in c], dry["changes"]
    assert runbook.commit("toy", message="toy: first")["commit"]
    files = _git("-C", str(group_clone), "ls-files").split()
    assert "runbooks/toy/items/01-panel/notebooks/01-panel.ipynb" in files
    assert not [f for f in files if "cache" in f.split("/") or "/review/" in f or "/previews/" in f], files
    # the group's .gitignore keeps them out: git lists nothing left to add
    assert _git("-C", str(group_clone), "status", "--porcelain").split() == []
    for rel in ("items/01-panel/cache", "cache/items/01-panel/work.tsv", "review/index.html",
                "items/01-panel/previews/01-panel/maps--a.png"):
        r = subprocess.run(["git", "-C", str(group_clone), "check-ignore", "-q", f"runbooks/toy/{rel}"])
        assert r.returncode == 0, rel


def test_committed_group_that_grew_is_reported_with_the_command(checkout, group_clone):
    fx = _toy(group_clone / "runbooks")
    assert runbook.commit("toy")["commit"]
    assert "runbooks/toy/common/01-tiles/results/tiles.tsv" in _git("-C", str(group_clone), "ls-files").split()
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)             # the group grows past the rule
    rep = runbook.check(fx.root)
    cmd = f"git -C {fx.root} rm -r --cached -- common/01-tiles/results"
    assert not rep.errors and [str(i) for i in rep.notes] == [NOTE]
    assert any("this folder is committed" in m and cmd in m for m in _at(rep, "common/01-tiles/results/", "warning"))
    (fx.tiles / "results" / "tiles.tsv").write_text("tile\tsize\tred_sum\nchanged\t1\t1\n")
    with pytest.raises(UserFixableError) as e:                               # a changed file of the left-out group
        runbook.commit("toy")
    msg = str(e.value)
    assert "would include untracked outputs" in msg and "runbooks/toy/common/01-tiles/results/tiles.tsv" in msg
    assert f"git -C {group_clone} rm -r --cached -- runbooks/toy/common/01-tiles/results" in msg
    # cartoagent does not run it; the user does, and then the commit goes through and the files stay on disk
    _git("-C", str(group_clone), "rm", "-r", "-q", "--cached", "--", "runbooks/toy/common/01-tiles/results")
    assert runbook.commit("toy")["commit"]
    files = _git("-C", str(group_clone), "ls-files").split()
    assert not [f for f in files if "01-tiles/results" in f] and "runbooks/toy/.gitignore" in files
    assert (fx.tiles / "results" / "tiles.tsv").is_file() and (fx.tiles / "results" / "big.bin").is_file()
    assert not [i for i in runbook.check(fx.root).warnings if "committed" in i.message]


def test_removal_from_git_is_refused_while_other_changes_are_staged(checkout, group_clone):
    fx = _toy(group_clone / "runbooks")
    assert runbook.commit("toy")["commit"]
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)
    (group_clone / "other.txt").write_text("x\n")
    _git("-C", str(group_clone), "add", "other.txt")
    _git("-C", str(group_clone), "rm", "-r", "-q", "--cached", "--", "runbooks/toy/common/01-tiles/results")
    head = _git("-C", str(group_clone), "rev-parse", "HEAD")
    with pytest.raises(UserFixableError) as e:
        runbook.commit("toy")
    assert "other changes are staged in this repository (other.txt)" in str(e.value)
    assert "Nothing was committed" in str(e.value)
    assert _git("-C", str(group_clone), "rev-parse", "HEAD") == head
    _git("-C", str(group_clone), "restore", "--staged", "--", "other.txt")   # the user unstages; then it goes through
    res = runbook.commit("toy")
    assert res["commit"] and any(c.startswith("D ") and "01-tiles/results/tiles.tsv" in c for c in res["changes"])
    files = _git("-C", str(group_clone), "ls-files").split()
    assert not [f for f in files if "01-tiles/results" in f] and "other.txt" not in files
    assert (fx.tiles / "results" / "tiles.tsv").is_file()


def test_committed_file_named_by_untracked_is_reported_with_the_command(checkout, group_clone):
    fx = _toy(group_clone / "runbooks")
    assert runbook.commit("toy")["commit"]
    assert not [i for i in runbook.check(fx.root).warnings if "already committed" in i.message]
    _add_meta(fx.root, "untracked:\n  - items/*/results/\n")
    warn = [m for m in _at(runbook.check(fx.root), "runbook.yaml", "warning") if "already committed" in m]
    cmd = f"git -C {fx.root} rm -r --cached --ignore-unmatch -- ':(glob)items/*/results' ':(glob)items/*/results/**'"
    assert len(warn) == 1 and "untracked: 'items/*/results' names" in warn[0] and cmd in warn[0]
    assert "items/01-panel/results/" in warn[0]
    # cartoagent does not run it; the user does (as the shell would pass it), and the next commit takes them out
    _git("-C", str(fx.root), "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", ":(glob)items/*/results",
         ":(glob)items/*/results/**")
    assert runbook.commit("toy")["commit"]
    files = _git("-C", str(group_clone), "ls-files").split()
    assert not [f for f in files if "01-panel/results" in f]
    assert "runbooks/toy/items/01-panel/notebooks/01-panel.ipynb" in files
    assert (fx.panel / "results" / "panel.panel.png").is_file()
    assert not [i for i in runbook.check(fx.root).warnings if "already committed" in i.message]


def test_notebook_output_over_the_size_rule_is_refused(workspace):
    fx = _toy(workspace / "personal")
    nb = _loose_nb(fx, _stream("x" * 99_000))
    assert not runbook.check(fx.root).issues
    _loose_nb(fx, _stream("x" * 100_001))
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "cell 1: one stored output is 100 kB, over the 100 kB limit" in errs[0]
    assert FIX in errs[0] and "clear the outputs" not in errs[0]      # a notebook keeps the outputs of its run
    _loose_nb(fx, *[_stream("x" * 95_000) for _ in range(11)])               # none too large alone
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "the stored outputs are 1.0 MB together, over the 1 MB limit" in errs[0]


def test_stored_image_is_refused_when_embedding_is_off(workspace):
    fx = _toy(workspace / "personal")
    nb = _loose_nb(fx, _shown({"image/png": "iVBORw0KGgo=", "text/plain": "<Figure>"}))
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "cell 1: an image is stored inside the notebook, but embed_images is off" in errs[0]
    assert "nb.show" in errs[0] and FIX in errs[0]
    _loose_nb(fx, _shown({"text/markdown": "![x](data:image/png;base64,iVBORw0KGgo=)"}))
    errs = _at(runbook.check(fx.root), nb, "error")            # a rerun keeps this one: the cell has to change
    assert len(errs) == 1 and "an image is written into the text" in errs[0]
    assert "Running the notebook again does not remove it" in errs[0] and "nb.show" in errs[0]
    _loose_nb(fx, _shown({"text/markdown": "![tiles.a.png](../../01-tiles/results/tiles.a.png)"}))   # shown by link
    assert not runbook.check(fx.root).issues
    on = 'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[], embed_images=True)'
    _loose_nb(fx, _shown({"image/png": "iVBORw0KGgo=", "text/plain": "<Figure>"}), decl=on)
    assert not runbook.check(fx.root).issues
    # an image stored on purpose is still under the size rule, and the message fits the setting
    _loose_nb(fx, _shown({"image/png": "A" * 200_000, "text/plain": "<Figure>"}), decl=on)
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "over the 100 kB limit" in errs[0]
    assert "store a smaller image, or turn embed_images off" in errs[0] and "nb.table" not in errs[0]


def test_absolute_path_in_a_notebook_output(workspace):
    fx = _toy(workspace / "personal")
    nb = _loose_nb(fx, _stream("wrote /Users/someone/work/toy/x.tsv\n"))
    rep = runbook.check(fx.root)
    assert not rep.errors
    warn = _at(rep, nb, "warning")
    assert len(warn) == 1 and "cell 1: a stored output holds a path of this machine ('/Users/someone')" in warn[0]
    assert "change the cell so that it does not print the path" in warn[0] and FIX in warn[0]
    assert any("a stored output holds a path of this machine" in m
               for m in _at(runbook.check(fx.root, public=True), nb, "error"))
    _loose_nb(fx, {"output_type": "error", "ename": "E", "evalue": "no /home/someone/x", "traceback": []})
    assert any("/home/someone" in m for m in _at(runbook.check(fx.root), nb, "warning"))
    # a path of this machine typed into the code: refused under the public rules only
    _loose_nb(fx, source="open('/Users/someone/data/x.tsv')")
    assert not runbook.check(fx.root).issues
    errs = _at(runbook.check(fx.root, public=True), nb, "error")
    assert len(errs) == 1 and "cell 1: the code holds a path of this machine ('/Users/someone')" in errs[0]


def test_widget_outputs_and_stderr_are_refused(workspace):
    fx = _toy(workspace / "personal")
    widget = _shown({"application/vnd.jupyter.widget-view+json": {"model_id": "abc", "version_major": 2},
                     "text/plain": "Map()"})
    nb = _loose_nb(fx, widget)
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "cell 1: a map (widget) output is stored" in errs[0] and FIX in errs[0]
    _loose_nb(fx, _stream("[12:00:01] reading tiles\n", name="stderr"))
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "(stderr) is stored in the notebook" in errs[0] and FIX in errs[0]
    shown_once = _shown({"text/plain": "working..."})
    shown_once["metadata"] = {"cartoagent": "transient"}                     # the runner removes these too
    _loose_nb(fx, shown_once)
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "marked transient" in errs[0] and FIX in errs[0]
    _loose_nb(fx, _stream("ok\n"), metadata={"widgets": {"application/vnd.jupyter.widget-state+json": {}}})
    errs = _at(runbook.check(fx.root), nb, "error")
    assert len(errs) == 1 and "metadata.widgets" in errs[0] and FIX in errs[0] and "clear the outputs" not in errs[0]
    fx.loose_nb.write_text("{not json")
    assert any("not a notebook file" in m for m in _at(runbook.check(fx.root), nb, "error"))
    _add_meta(fx.root, "untracked:\n  - common/02-loose/notebooks/02-loose.ipynb\n")   # not tracked: not checked
    assert not runbook.check(fx.root).errors


def test_two_step_cells_with_the_same_text_warn(workspace):
    fx = _toy(workspace / "personal")
    step = f'nb.script("scripts/loose.py", n={NB.ROWS}, out="results/loose")'
    show = 'nb.table("results/loose.tsv")'
    NB.store_outputs(NB.write_nb(fx.loose_nb, [DECL_CELL, step, show, ("md", "again"), step + "   ", show]))
    rep = runbook.check(fx.root)
    warn = _at(rep, "common/02-loose/notebooks/02-loose.ipynb", "warning")
    assert not rep.errors and len(warn) == 1                # the two cells that only show a table are fine
    assert "cells 1, 4 are step cells with the same text" in warn[0]


TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
LOOSE_NB = "common/02-loose/notebooks/02-loose.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"


def test_not_clean_notebooks_warn(workspace):
    fx = _toy(workspace / "personal")
    assert not runbook.check(fx.root).issues
    # a notebook that nothing reads may stay out of date (edited after its run, the outputs still in the file)
    NB.store_outputs(NB.write_nb(fx.loose_nb, [DECL_CELL, 'nb.script("scripts/loose.py", n=7, out="results/loose")']))
    assert not runbook.check(fx.root).issues
    # a result deleted by hand: its maker is out of date, and so is the item that reads it
    (fx.root / NB.TILE_A).unlink()
    rep = runbook.check(fx.root)
    assert not rep.errors and rep.as_dict()["ok"]                       # a warning, never blocking
    assert {i.path for i in rep.warnings} == {TILES_NB, PANEL_NB}
    tiles, panel = _at(rep, TILES_NB, "warning"), _at(rep, PANEL_NB, "warning")
    assert len(tiles) == 1 and tiles[0].startswith("not clean: a result was changed or deleted by hand.")
    assert "cartoagent notebook status --runbook toy" in tiles[0]
    assert "cartoagent notebook run 01-tiles --runbook toy" in tiles[0]
    assert len(panel) == 1 and "a file it needs is not ready" in panel[0]
    assert "something it reads has changed since its results were made" in panel[0]


NBK_RUN_SUFFIX = ".run.json"        # the run file beside a notebook


def test_a_notebook_without_its_outputs_is_an_error(workspace, checkout, run_json):
    """A notebook that was written but never run fails the check, under the private and the public rules alike,
    and so stops Promotion; also one that nothing reads."""
    fx = _toy(workspace / "personal")
    assert not runbook.check(fx.root).issues
    # written by hand, never run: no cell has a number or an output, and there is no run file
    NB.clear_outputs(fx.tiles_nb)
    fx.tiles_nb.with_name("01-tiles" + NBK_RUN_SUFFIX).unlink()
    said = ("this notebook was never run as a whole, so its file holds no outputs (4 code cells). "
            "Run: cartoagent notebook run 01-tiles --runbook toy")
    for public in (False, True):
        rep = runbook.check(fx.root, public=public)
        assert _at(rep, TILES_NB, "error") == [said]
        assert not _at(rep, TILES_NB, "warning")             # not also "not clean": one finding for one cause
        assert not rep.as_dict()["ok"]
    code, out = run_json("runbook", "check", "toy")
    assert code == 4
    code, out = run_json("runbook", "promote", "toy", "--no-transcripts", "--check-only")
    assert code == 4 and "never run as a whole" in out["message"]
    assert not (checkout / "runbooks" / "toy").exists()
    # a notebook that nothing reads (exploration) may be out of date, but not without the outputs of a run
    fx = _toy(workspace / "personal", name="toy2")
    NB.clear_outputs(fx.loose_nb)
    fx.loose_nb.with_name("02-loose" + NBK_RUN_SUFFIX).unlink()
    rep = runbook.check(fx.root)
    assert _at(rep, LOOSE_NB, "error") == [
        "this notebook was never run as a whole, so its file holds no outputs (2 code cells). "
        "Run: cartoagent notebook run 02-loose --runbook toy2"]
    assert [i.path for i in rep.issues] == [LOOSE_NB]
    NB.make_results(fx)
    assert not runbook.check(fx.root).issues
    # run as a whole, then the outputs of one step cleared: the cell is named
    nb = json.loads(fx.panel_nb.read_text())
    nb["cells"][NB.PANEL_STEP].update(execution_count=None, outputs=[])
    fx.panel_nb.write_text(json.dumps(nb))
    errs = _at(runbook.check(fx.root), PANEL_NB, "error")
    assert errs == [f"cell {NB.PANEL_STEP} holds no stored output. This happens when cells were run one at a "
                    "time, when a cell was added after the last run, when the notebook was run with --no-save, or when the outputs were cleared in an "
                    "editor. Run the whole notebook: cartoagent notebook run 01-panel --runbook toy2"]
    nb["cells"][NB.PANEL_STEP + 1].update(outputs=[])
    fx.panel_nb.write_text(json.dumps(nb))
    errs = _at(runbook.check(fx.root), PANEL_NB, "error")
    assert len(errs) == 1 and errs[0].startswith(f"cells {NB.PANEL_STEP}, {NB.PANEL_STEP + 1} hold no stored output. ")


def test_a_run_with_no_save_is_an_error_with_its_own_reason(workspace):
    """The run file records a run of the whole notebook, but its outputs were not stored: the file still shows
    those of an older run, so the notebook is without the outputs of its run."""
    fx = _toy(workspace / "personal")
    rf = fx.tiles_nb.with_name("01-tiles" + NBK_RUN_SUFFIX)
    obj = json.loads(rf.read_text())
    obj["clean"]["outputs_saved"] = False
    rf.write_text(json.dumps(obj))
    rep = runbook.check(fx.root)
    assert _at(rep, TILES_NB, "error") == [
        "the last run of this notebook did not store its outputs (it was run with --no-save, or the file was "
        "changed while it ran), so the file shows older outputs. Run: cartoagent notebook run 01-tiles "
        "--runbook toy"]
    assert [rel for rel, _ in runbook.without_outputs(fx.root)] == [TILES_NB]
    assert runbook.run_without_outputs(fx.root) == "cartoagent notebook run --out-of-date --all --runbook toy"


def test_an_edited_notebook_holds_its_outputs_and_a_never_run_one_is_never_called_edited(workspace):
    """Run as a whole, then edited: out of date (a warning), not "holds no outputs". And no notebook that was
    never run gets the words "edited since its results were made", also one the check does not track."""
    fx = _toy(workspace / "personal")
    cells = list(NB.TILES_CELLS)
    cells[NB.TILES_STEP] += "\n# a new line"
    NB.store_outputs(NB.write_nb(fx.tiles_nb, cells))
    assert runbook.without_outputs(fx.root) == []
    rep = runbook.check(fx.root)
    assert not rep.errors and any(i.path == TILES_NB and "edited since its results were made" in i.message
                                  for i in rep.warnings)
    fx = _toy(workspace / "personal", name="toy2")
    NB.clear_outputs(fx.tiles_nb)
    fx.tiles_nb.with_name("01-tiles" + NBK_RUN_SUFFIX).unlink()
    _add_meta(fx.root, "untracked:\n  - common/01-tiles/notebooks/01-tiles.ipynb\n")
    rep = runbook.check(fx.root)
    said = _at(rep, TILES_NB)
    assert len(said) == 1 and said[0].startswith("not clean: never run as a whole.")
    assert not [i for i in rep.issues if "edited since" in i.message]


def test_commit_refuses_a_notebook_that_was_never_run(checkout, group_clone):
    fx = _toy(group_clone / "runbooks")
    NB.clear_outputs(fx.panel_nb)
    fx.panel_nb.with_name("01-panel" + NBK_RUN_SUFFIX).unlink()
    with pytest.raises(UserFixableError) as e:
        runbook.commit("toy")
    assert "never run as a whole" in str(e.value) and "cartoagent notebook run 01-panel" in str(e.value)
    assert "runbooks/toy/runbook.yaml" not in _git("-C", str(group_clone), "ls-files").split()


def test_a_figure_of_the_report_drawn_by_a_script_gets_a_warning(workspace):
    """A hint, never an error: a figure the Report shows whose Record names a script. One a cartoagent command
    drew, and one with no Record, get no line."""
    fx = _toy(workspace / "personal")
    NB.store_outputs(NB.write_nb(fx.root / "summary" / "notebooks" / "summary.ipynb", REPORT_CELLS))
    (fx.root / "summary" / "sources.json").write_text(json.dumps({"version": 1, "entries": [
        {"id": "fig_a", "kind": "figure", "file": NB.TILE_A}, {"id": "fig_p", "kind": "figure", "file": NB.PANEL_PNG},
        {"id": "fig_x", "kind": "figure", "file": "common/01-tiles/results/none.png"},
        {"id": "t", "kind": "table", "file": NB.TILE_TABLE}]}))
    rep = runbook.check(fx.root)
    said = [(i.level, i.path, i.message) for i in rep.issues if "drawn by the script" in i.message]
    assert said == [("warning", NB.TILE_A,
                     "was drawn by the script common/01-tiles/scripts/tiles.py, not by a cartoagent command. If it "
                     "is a dot plot, crosstab, Sankey, composition bar chart or map, draw it with the command "
                     "instead: cartoagent agents figures lists them. If no command draws it, give the reason once in "
                     "runbook.yaml (own_scripts: {<script path>: <reason>}) and this warning becomes a note.")]
    assert not rep.errors
    # several figures of one script: one line for the script, which names them
    (fx.root / "summary" / "sources.json").write_text(json.dumps({"version": 1, "entries": [
        {"id": "fig_a", "kind": "figure", "file": NB.TILE_A}, {"id": "fig_b", "kind": "figure", "file": NB.TILE_B},
        {"id": "fig_p", "kind": "figure", "file": NB.PANEL_PNG}]}))
    said = [(i.level, i.path, i.message) for i in runbook.check(fx.root).issues if "drawn by the script" in i.message]
    assert said == [("warning", "summary/",
                     "2 figures were drawn by the script common/01-tiles/scripts/tiles.py, not by a cartoagent "
                     "command: tiles.a.png, tiles.b.png. If one of them is a dot plot, crosstab, Sankey, "
                     "composition bar chart or map, draw it with the command instead: cartoagent agents figures "
                     "lists them. If no command draws it, give the reason once in runbook.yaml (own_scripts: "
                     "{<script path>: <reason>}) and this warning becomes a note.")]


def test_a_report_page_that_report_export_did_not_write_is_an_error(checkout, run_json):
    from cartoagent.report import shapes
    run_json("runbook", "new", "sidepage")
    d = checkout.parent / "ws" / "personal" / "sidepage"
    f = shapes.files(d)
    f["claims"].write_text("title: t\n")
    f["html"].parent.mkdir(parents=True, exist_ok=True)
    f["html"].write_text("<html></html>")
    page = "summary/results/report.html"
    # no Record beside the page: nothing shows who wrote it
    assert _at(runbook.check(d), page, "error") == [
        "this page has no Record, so nothing shows that cartoagent report export wrote it. Run: cartoagent "
        "report export --runbook sidepage"]
    f["record"].write_text(json.dumps({"argv": ["cartoagent", "--json", "report", "export"],
                                       "inputs": {"claims": "summary/claims.yaml", "collected": {}}}))
    assert not _at(runbook.check(d), page)
    f["record"].write_text(json.dumps({"argv": ["cartoagent", "report", "build", "summary/local.yaml", "--out",
                                                page], "inputs": {"spec": "summary/local.yaml"}}))
    for public in (False, True):
        assert _at(runbook.check(d, public=public), page, "error") == [
            "this page was not written by `cartoagent report export` (its Record says: cartoagent report build), "
            "so no notebook was run or checked for it. Run: cartoagent report export --runbook sidepage"]
    # the command words are read as a pair: a Runbook named "build" exported by `report export` is fine, and
    # `report build` is not the export even when its Record names a claims file
    from cartoagent.pages import context
    assert context._record_of_export({"argv": ["cartoagent", "report", "export", "--runbook", "build"],
                                      "inputs": {"claims": "summary/claims.yaml"}}) is True
    assert context._record_of_export({"argv": ["cartoagent", "report", "export", "--runbook", "build"]}) is True
    assert context._record_of_export({"argv": ["cartoagent", "report", "build", "x.yaml"],
                                      "inputs": {"claims": "summary/claims.yaml"}}) is False
    f["record"].write_text(json.dumps({"argv": ["cartoagent", "report", "export", "--runbook", "build"],
                                       "inputs": {"claims": "summary/claims.yaml", "collected": {}}}))
    assert not _at(runbook.check(d), page)


def test_edited_and_undeclared_notebooks_warn(workspace):
    fx = _toy(workspace / "personal")
    cells = list(NB.PANEL_CELLS)
    cells[NB.PANEL_STEP] = cells[NB.PANEL_STEP] + "\n# a new line"
    NB.write_nb(fx.panel_nb, cells)
    NB.store_outputs(fx.panel_nb)          # an edit in an editor keeps the outputs of the last run
    rep = runbook.check(fx.root)
    assert [i.path for i in rep.warnings] == [PANEL_NB] and not rep.errors
    assert rep.warnings[0].message.startswith("not clean: notebook edited since its results were made.")
    # reads something it does not declare: running it again does not help, so no run command is given
    fx = _toy(workspace / "personal", name="toy2")
    NB.write_runfile(fx.panel_nb, [{"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                                    "record": "items/01-panel/results/panel.panel.plot.provenance.json",
                                    "reads": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE],
                                    "writes": [NB.PANEL_PNG, NB.PANEL_PDF]}])
    rep = runbook.check(fx.root)
    assert [i.path for i in rep.warnings] == [PANEL_NB]
    msg = rep.warnings[0].message
    assert msg.startswith("not clean: reads or writes something it does not declare.")
    assert "for what to change" in msg and "notebook run" not in msg


def test_record_with_an_absolute_path_in_tracked_results(workspace):
    fx = _toy(workspace / "personal")
    rec = json.dumps({"argv": ["cartoagent", "info", "/Users/someone/data/run"], "inputs": {}, "outputs": []})
    mount = json.dumps({"inputs": {"dataset": {"input_kind": "local-run", "run_root": "/Volumes/lab/run"}}})
    (fx.panel / "results" / "x.provenance.json").write_text(rec)
    (fx.tiles / "results" / "y.provenance.json").write_text(mount)
    (fx.tiles / "cache" / "z.provenance.json").write_text(rec)               # cache/: a working file
    rep = runbook.check(fx.root)
    assert not rep.errors
    one = _at(rep, "items/01-panel/results/x.provenance.json", "warning")
    assert len(one) == 1 and "this Record holds a path of this machine (/Users/someone)" in one[0]
    assert "cartoagent notebook run" in one[0]
    assert any("run_root: /Volumes/lab/run" in m for m in _at(rep, "common/01-tiles/results/y.provenance.json"))
    assert not _at(rep, "common/01-tiles/cache/z.provenance.json")
    pub = runbook.check(fx.root, public=True)                                # the public rules: errors
    assert any("absolute path" in m for m in _at(pub, "items/01-panel/results/x.provenance.json", "error"))
    assert any("run_root" in m for m in _at(pub, "common/01-tiles/results/y.provenance.json", "error"))
    _sized(fx.tiles / "results" / "big.bin", 10 * 1024 ** 2 + 1)             # a left-out group is not looked at
    assert not _at(runbook.check(fx.root), "common/01-tiles/results/y.provenance.json")


def test_fic_route_outputs_in_the_notebook_folders(tmp_path):
    fic = json.dumps({"inputs": {"dataset": {"input_kind": "local-run", "route": "fic"}}})
    for rel in ("common/01-a/results/a.provenance.json", "common/01-a/results/sub/b.provenance.json",
                "items/01-panel/results/c.provenance.json", "summary/results/d.provenance.json",
                "common/01-a/cache/e.provenance.json", "summary/cache/f.provenance.json",
                "items/01-panel/cache/rebuilt/g.provenance.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(fic)
    (tmp_path / "common/01-a/results/pm.provenance.json").write_text('{"inputs": {"dataset": {"route": "pmtiles"}}}')
    assert sorted(runbook.fic_route_outputs(tmp_path)) == [
        "common/01-a/results/a.provenance.json", "common/01-a/results/sub/b.provenance.json",
        "items/01-panel/results/c.provenance.json", "summary/results/d.provenance.json"]


def _about_pages(rep):
    return [i for i in rep.issues if "behind" in i.message or "not there" in i.message]


def _write_pages(root):
    from cartoagent.pages import write as pages_write
    res = pages_write.write_all(root)
    assert res["problems"] == []
    return res


@pytest.mark.parametrize("public", [None, True], ids=["private", "public-rules"])
def test_a_page_that_is_behind_is_a_warning(workspace, public):
    fx = _toy(workspace / "personal")
    assert not _about_pages(runbook.check(fx.root, public=public))    # no Front page: no pages are expected
    _write_pages(fx.root)
    assert not _about_pages(runbook.check(fx.root, public=public))    # just written: nothing to say
    assert not (fx.root / "guide.html").exists() and not runbook.old_notebook_pages(fx.root)
    # one page behind
    page = fx.root / "prompt.html"
    page.write_text(page.read_text() + "<!-- edited by hand -->\n")
    rep = runbook.check(fx.root, public=public)
    warn = _at(rep, "prompt.html", "warning")
    assert len(warn) == 1 and warn[0].startswith("this page is behind.")
    assert "cartoagent runbook index toy" in warn[0]
    assert not [i for i in _about_pages(rep) if i.level == "error"]
    # several pages behind: one warning that names them
    meta = runbook.load_meta(fx.root)
    meta["title"] = "Another title"
    runbook.write_meta(fx.root, meta)
    rep = runbook.check(fx.root, public=public)
    behind =[i for i in rep.issues if "behind" in i.message]
    assert len(behind) == 1 and behind[0].level == "warning"
    assert "pages are behind: " in behind[0].message and "index.html" in behind[0].message
    _write_pages(fx.root)
    assert not _about_pages(runbook.check(fx.root, public=public))


@pytest.mark.parametrize("public", [None, True], ids=["private", "public-rules"])
def test_a_link_to_a_file_that_is_not_there_is_a_warning(workspace, public):
    fx = _toy(workspace / "personal")
    _write_pages(fx.root)
    # in a page: the picture the Report shows was removed
    report = fx.root / "summary" / "results" / "report.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(f'<html><img src="../../{NB.TILE_A}" alt="a"> <a href="../../index.html">front</a></html>')
    assert not [i for i in runbook.check(fx.root, public=public).issues if "not there" in i.message]
    (fx.root / NB.TILE_A).unlink()
    rep = runbook.check(fx.root, public=public)
    found = [i for i in rep.issues if "not there" in i.message and str(i.path).endswith(".html")]
    assert found and all(i.level == "warning" for i in found)
    assert any(NB.TILE_A in i.message and "opens nothing" in i.message for i in found)
    # in a notebook: a note, a stored Markdown output and a stored HTML output; code and addresses are not links
    nb = "common/02-loose/notebooks/02-loose.ipynb"
    NB.write_nb(fx.loose_nb, [
        {"cell_type": "markdown", "source": "See [the tiles](../../01-tiles/notebooks/01-tiles.ipynb), "
                                            "[a lost one](../../09-gone/notebooks/09-gone.ipynb), "
                                            "[the web](https://example.org/x.html) and `[code](nowhere.tsv)`."},
        DECL_CELL,
        {"cell_type": "code", "source": "print('x')", "outputs": [
            _shown({"text/markdown": "Made by: [lost](../results/lost.tsv)"}),
            _shown({"text/html": '<a href="../results/other.tsv">other</a> <a href="#top">top</a>'})]}])
    rep = runbook.check(fx.root, public=public)
    warn = [m for m in _at(rep, nb, "warning") if "not there" in m]
    assert len(warn) == 1 and warn[0].startswith("3 links in this notebook")
    for lost in ("common/09-gone/notebooks/09-gone.ipynb", "common/02-loose/results/lost.tsv",
                 "common/02-loose/results/other.tsv"):
        assert lost in warn[0], lost
    assert "01-tiles.ipynb" not in warn[0] and "example.org" not in warn[0] and "nowhere" not in warn[0]
    assert not [m for m in _at(rep, nb, "error") if "not there" in m]


@pytest.mark.parametrize("public", [None, True], ids=["private", "public-rules"])
def test_links_to_cache_files_of_a_copy_without_cache_are_one_note(workspace, public):
    """The third walk: a copy that was sent without its cache folders got one warning for each notebook that
    shows a cache file by link (13 links, 3 warnings), with advice to see what is out of date, and nothing
    was. Cache folders are never tracked or copied, so this is one note, and no warning."""
    import shutil
    fx = _toy(workspace / "personal")

    def shows(*files):
        return [DECL_CELL, {"cell_type": "code", "source": "print('x')", "outputs": [
            _shown({"text/markdown": " ".join(f"[map](../cache/maps/{f})" for f in files)})]}]

    NB.write_nb(fx.loose_nb, shows("a.png", "b.png") + [
        {"cell_type": "markdown", "source": "[lost](../results/lost.tsv)"}])
    NB.write_nb(fx.tiles_nb, [*NB.TILES_CELLS, {"cell_type": "markdown", "source": "[c](../cache/maps/c.png)"}])
    # what a copy leaves out (ADR 0021): the one cache folder and the link of each unit
    for unit in ("common/01-tiles", "common/02-loose", "items/01-panel"):
        (fx.root / unit / "cache").unlink()
    shutil.rmtree(fx.root / "cache")
    rep = runbook.check(fx.root, public=public)
    about = [i for i in rep.issues if "cache" in i.message and "link" in i.message]
    assert [i.level for i in about] == ["note"]
    assert str(about[0]) == (
        "note: this copy came without its cache folders (3 links inside 2 notebooks lead to cache files). That is "
        "normal for a copy that was sent to you: the results and the pages are complete, and cache files are "
        "made again when the notebooks run. Nothing has to be done.")
    assert about[0].message in rep.as_dict()["notes"]
    # a link to a file that is tracked is still a warning, and names no cache file
    warn = [i.message for i in rep.warnings if "not there" in i.message]
    assert len(warn) == 1 and warn[0].startswith("1 link in this notebook") and "cache/" not in warn[0]
    assert "common/02-loose/results/lost.tsv" in warn[0]
    # a cache folder that is there, with the file gone: the note says how the file is made again
    (nblayout.cache_dir(fx.loose) / "maps").mkdir(parents=True)
    (fx.root / "common/02-loose/cache/maps/a.png").write_bytes(b"x")
    note = [str(i) for i in runbook.check(fx.root, public=public).issues if i.level == "note" and "cache" in str(i)]
    assert note == ["note: 2 links inside 2 notebooks lead to cache files that are not there. Cache folders hold "
                    "working files that are never tracked or copied; the results and the pages are complete. The "
                    "files are made again when the notebooks run: cartoagent notebook run 01-tiles 02-loose "
                    "--runbook toy"]


def test_a_copy_without_the_one_cache_folder_and_a_clone_without_previews_are_notes(workspace):
    """ADR 0021: a unit's cache is a link into <runbook>/cache. A copy without that folder keeps links that lead
    nowhere; links into them are the one "came without its cache folders" note. A picture in previews/ that is
    not there (a fresh clone: previews are not tracked in git) is a note of its own, never a warning."""
    import shutil
    fx = _toy(workspace / "personal")
    _moved_cache(fx)
    NB.write_nb(fx.loose_nb, [DECL_CELL, {"cell_type": "code", "source": "print('x')", "outputs": [
        _shown({"text/markdown": "[map](../cache/maps/a.png) ![a](../previews/02-loose/maps--a.png)"})]}])
    shutil.rmtree(fx.root / "cache")                        # the copy line leaves out cache/
    rep = runbook.check(fx.root)
    assert not [i for i in rep.warnings if "not there" in i.message], [str(i) for i in rep.warnings]
    notes = [str(i) for i in rep.notes if "link" in str(i)]
    assert notes == [
        "note: this copy came without its cache folders (1 link inside a notebook leads to a cache file). That is "
        "normal for a copy that was sent to you: the results and the pages are complete, and cache files are made "
        "again when the notebooks run. Nothing has to be done.",
        "note: 1 link inside a notebook leads to a picture in previews/ that is not there. previews/ holds small "
        "copies of the images the steps made; they are copied with the Runbook but never tracked in git, so a "
        "fresh clone has none. The results and the pages are complete. The pictures are made again when the "
        "notebook runs: cartoagent notebook run 02-loose --runbook toy"]


def test_old_layout_runbook_is_checked_as_before(checkout, workspace, run_json):
    run_json("runbook", "new", "oldone", "--dataset", f"kidney={KIDNEY}")
    d = EARLIER.make(workspace / "personal" / "oldone")
    _add_prompt(d)
    rules = runbook.tracking(d)
    assert not rules.notebook_layout and not rules.left_out and not rules.problems
    assert not [str(i) for i in runbook.check(d).issues if i.path == "summary/"]     # .gitkeep is no finding
    # the earlier layout keeps its own advice: findings in summary/ without the Summary page
    (d / "summary" / "scores.tsv").write_text("a\tb\n1\t2\n")
    before = [str(i) for i in runbook.check(d).issues]
    assert f"warning: summary/: {OLD_PAGE_WARNING}" in before
    assert not [m for m in before if "run.sh" in m or "left out" in m or "notebook" in m]
    assert runbook.check(d).as_dict()["notes"] == []
    # a notebook somewhere in an old Runbook is not looked into, and a large file follows the old size rule
    NB.write_nb(d / "summary" / "explore.ipynb", ["print(1)"])
    nb = json.loads((d / "summary" / "explore.ipynb").read_text())
    nb["cells"][0]["outputs"] = [_stream("x" * 200_000, name="stderr")]
    (d / "summary" / "explore.ipynb").write_text(json.dumps(nb))
    _sized(d / "summary" / "big.bin", 11 * 1024 ** 2)
    _sized(d / "results" / "huge.bin", 101 * 1024 ** 2)
    rep = runbook.check(d)
    new = [str(i) for i in rep.issues if str(i) not in before]
    assert new == ["warning: summary/big.bin: 11 MB; consider a smaller Summary file"]
    (d / "run.sh").unlink()
    assert "warning: run.sh: missing: the runbook cannot be reproduced" in [str(i) for i in runbook.check(d).issues]
    code, payload = run_json("runbook", "promote", "oldone", "--no-transcripts")
    assert code == 0 and payload["result"]["left_out"] == []
    assert not (checkout / "runbooks" / "oldone" / ".gitignore").exists()
    assert not (checkout / "runbooks" / "oldone" / "results").exists()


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
    text = (checkout.parent / "ws" / "personal" / "talk" / "transcripts" /
            "2026-11-03_abcdef12.dialogue.md").read_text()
    assert "Find glomeruli" in text and "hidden" not in text and "Detecting circles." in text


def _claude_session(path):
    import json
    lines = [
        {"type": "user", "timestamp": "2026-11-03T10:00:00Z", "message": {"content": "Find the glomeruli"}},
        {"type": "assistant", "timestamp": "2026-11-03T10:04:05Z",
         "message": {"content": [{"type": "text", "text": "Detecting circles."}]}},
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def test_transcript_names_the_session_span_and_first_prompt(checkout, run_json, tmp_path, capsys):
    from cartoagent import cli
    run_json("runbook", "new", "talk")
    session = _claude_session(tmp_path / "abcdef1234.jsonl")
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(session))
    res = payload["result"]
    assert code == 0 and res["kind"] == "claude-code" and res["entries"] == 1
    assert res["span"] == "2026-11-03 10:00:00 to 2026-11-03 10:04:05" and res["first_prompt"] == "Find the glomeruli"
    with pytest.raises(SystemExit):
        cli.main(["runbook", "transcript", "talk", "--session", str(session)])
    out = capsys.readouterr().out
    assert str(session) in out and "2026-11-03 10:00:00 to 2026-11-03 10:04:05" in out
    assert "first prompt: Find the glomeruli" in out


def test_transcript_keeps_the_export_of_another_agent_unchanged(checkout, run_json, tmp_path):
    run_json("runbook", "new", "talk")
    folder = checkout.parent / "ws" / "personal" / "talk"
    text = "# Chat\n\n**User**: find the glomeruli <system-reminder>kept</system-reminder>\n\n$ tool output\n"
    for name in ("chat.md", "chat.json", "chat.HTML", "chat.txt"):
        export = tmp_path / name
        export.write_text(text)
        code, payload = run_json("runbook", "transcript", "talk", "--session", str(export), "--date", "2026-11-21")
        res = payload["result"]
        assert code == 0 and res["kind"] == "export" and res["entries"] is None
        out = folder / "transcripts" / f"2026-11-21_chat.export{export.suffix.lower()}"
        assert res["out"] == str(out) and out.read_text() == text          # not filtered
        assert "not filtered" in res["note"] and "review before Promotion" in res["note"]
    # the same export again changes nothing; another conversation under the same name gets a number, and the
    # earlier Transcript stays
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(tmp_path / "chat.md"),
                             "--date", "2026-11-21")
    assert payload["result"]["target"] == "same" and payload["result"]["out"].endswith("2026-11-21_chat.export.md")
    (tmp_path / "chat.md").write_text("# Another conversation\n")
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(tmp_path / "chat.md"),
                             "--date", "2026-11-21")
    assert code == 0 and payload["result"]["target"] == "numbered"
    assert payload["result"]["out"] == str(folder / "transcripts" / "2026-11-21_chat-2.export.md")
    assert (folder / "transcripts" / "2026-11-21_chat.export.md").read_text() == text
    assert (folder / "transcripts" / "2026-11-21_chat-2.export.md").read_text() == "# Another conversation\n"
    assert len(runbook.transcript_files(folder)) == 5
    # without --date: the date the export was last written
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(tmp_path / "chat.txt"))
    assert code == 0 and payload["result"]["out"].endswith("_chat.export.txt")
    # an export counts as a Transcript: Promotion asks about it and --remove-private does not lose it
    assert all("_chat" in p.name and ".export." in p.name for p in runbook.transcript_files(folder))
    assert any("transcripts will be public" in str(i) for i in runbook.check(folder, public=True).issues)


def test_transcript_refuses_a_file_it_cannot_read(checkout, run_json, tmp_path):
    import json
    run_json("runbook", "new", "talk")
    foreign = tmp_path / "events.jsonl"                        # JSON lines that say nothing a person said
    foreign.write_text(json.dumps({"timestamp": "2026-11-21T10:00:00Z", "type": "tool_result", "output": "hi"})
                       + "\nnot json\n" + json.dumps(["a", "list"]) + "\n")
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(foreign))
    assert code == 4 and "neither a Claude Code session nor a log" in payload["message"]
    assert "your agent's own command" in payload["message"]
    other = tmp_path / "chat.pdf"
    other.write_bytes(b"%PDF")
    assert run_json("runbook", "transcript", "talk", "--session", str(other))[0] == 4
    assert run_json("runbook", "transcript", "talk", "--session", str(tmp_path / "nothing.md"))[0] == 4
    assert runbook.transcript_files(checkout.parent / "ws" / "personal" / "talk") == []


def test_transcript_needs_a_file_when_another_agent_is_named(checkout, run_json, tmp_path, monkeypatch):
    run_json("runbook", "new", "talk")
    session = _claude_session(tmp_path / "abcdef1234.jsonl")
    monkeypatch.setattr(runbook, "latest_session", lambda cwd=None: session)
    monkeypatch.setenv("CARTOAGENT_AGENT", "Codex agent")
    code, payload = run_json("runbook", "transcript", "talk")
    assert code == 4 and "Codex agent" in payload["message"] and "--session FILE" in payload["message"]
    assert run_json("runbook", "transcript", "talk", "--session", str(session))[0] == 0   # a file is still read
    monkeypatch.setenv("CARTOAGENT_AGENT", "Claude Code agent")
    code, payload = run_json("runbook", "transcript", "talk")
    assert code == 0 and payload["result"]["found"] and payload["result"]["session"] == str(session)
    monkeypatch.delenv("CARTOAGENT_AGENT")
    assert run_json("runbook", "transcript", "talk")[0] == 0


# ---------------------------------------------------------------- the words of the Report (summary/claims.yaml)

REPORT_CELLS = ['from cartoagent.nb import notebook\n\nnb = notebook(needs=["claims.yaml"], makes=[])',
                'nb.number("n_a", "../common/01-tiles/results/tiles.tsv", row={"tile": "a"}, col="size")\n'
                'nb.figure("fig_a", "../common/01-tiles/results/tiles.a.png")',
                'nb.claim("c_shown")']
TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
LOOSE = "common/02-loose/notebooks/02-loose.ipynb"


def _words(root, claims, steps):
    (root / "summary").mkdir(exist_ok=True)
    (root / "summary" / "claims.yaml").write_text(yaml.safe_dump(
        {"title": "Toy", "round": 1, "lead": "Found.", "claims": claims, "steps": steps}, sort_keys=False))


def _about_words(root, public=None):
    return [(i.level, i.message) for i in runbook.check(root, public=public).issues
            if i.path == "summary/claims.yaml"]


def test_check_asks_for_the_evidence_of_a_claim_and_the_result_of_each_step(workspace):
    """What the Front page shows under "Findings" and "How the analysis was done" comes from claims.yaml. The
    check holds for every agent: a claim that is not open names its evidence and is shown by a cell of the
    Report notebook, and each notebook of a common group has its result line."""
    fx = _toy(workspace / "personal")
    root = fx.root
    assert _about_words(root) == []                      # no claims.yaml yet: nothing to say about its words
    NB.write_nb(root / "summary" / "notebooks" / "summary.ipynb", REPORT_CELLS)
    good = [{"id": "c_shown", "title": "Tile a is wider", "status": "supported", "statement": "It is {{num:n_a}}.",
             "evidence": [{"item": "fig_a"}, {"number": "n_a"}]}]
    steps = [{"notebook": TILES, "result": "Tile a is {{num:n_a}} wide; see {{item:fig_a}} and {{claim:c_shown}}."},
             {"notebook": LOOSE, "result": "A loose table."}]
    _words(root, good, steps)
    assert _about_words(root) == [] and _about_words(root, public=True) == []

    # a claim with a status and no evidence, and one that no cell of the Report notebook shows
    bare = {"id": "c_bare", "title": "A claim with no evidence", "status": "supported", "statement": "It is so."}
    still_open = {"id": "c_open", "title": "Not settled", "status": "open", "statement": "Perhaps.",
                  "evidence": [{"text": "to be looked at"}]}
    _words(root, good + [bare, still_open], steps)
    said = _about_words(root)
    assert [level for level, _ in said] == ["warning"] * 3
    assert said[0][1].startswith("claim c_bare has the status supported and names no evidence: under evidence: "
                                 "name the figure ({item: ID}) or the number ({number: ID}) it rests on")
    assert said[1][1].startswith('claim c_bare is not shown by any cell of the Report notebook, so the Report '
                                 'cannot check it: add a cell nb.claim("c_bare") to summary/notebooks/summary.ipynb')
    assert said[2][1].startswith("claim c_open is not shown by any cell")     # open: no evidence is asked for
    assert [level for level, _ in _about_words(root, public=True)] == ["error"] * 3
    # evidence that is only words does not count for a claim that is called supported
    _words(root, [dict(good[0], evidence=[{"text": "seen by eye"}])], steps)
    assert [m for _, m in _about_words(root)][0].startswith("claim c_shown has the status supported and names no "
                                                           "evidence")

    # steps: a misspelt notebook, a result that cites what the Report does not have, a notebook with no result
    _words(root, good, [
        {"notebook": "common/01-tile/notebooks/01-tiles.ipynb", "result": "Never shown."},
        {"notebook": TILES, "result": "{{num:n_a}} {{num:nope}} {{item:gone}} {{claim:c_none}} {{claim:c_shown}}"},
        {"notebook": LOOSE}])
    said = [m for _, m in _about_words(root)]
    assert said == [
        "steps: names the notebook common/01-tile/notebooks/01-tiles.ipynb, which is not there; the Front page "
        "shows no result for a notebook that is misspelt here",
        f"steps: the result of {TILES} cites {{{{num:nope}}}}, and the Report has no number with this id (no cell "
        "of summary/notebooks/summary.ipynb gives it)",
        f"steps: the result of {TILES} cites {{{{item:gone}}}}, and the Report has no figure, flow or table with "
        "this id (no cell of summary/notebooks/summary.ipynb gives it)",
        f"steps: the result of {TILES} cites {{{{claim:c_none}}}}, and the Report has no claim with this id",
        f"steps: has no result for {LOOSE}: add `- notebook: {LOOSE}` with `result:` saying in one line what this "
        "step found; the Front page shows it under \"How the analysis was done\""]
    assert {level for level, _ in _about_words(root, public=True)} == {"error"}
    # a Display item and the Report notebook need no result line
    assert not [m for m in said if "items/" in m or "summary/notebooks" in m.split(":")[1]]

    # a claims.yaml that cannot be used is said here too, not only by `report export`
    (root / "summary" / "claims.yaml").write_text("claims: [{id: a, status: supported}, {id: a}]\nwrong: 1\n")
    assert _about_words(root) and _about_words(root)[0][0] == "warning"


def test_check_names_a_number_the_report_never_shows(workspace):
    """A number typed in digits into the answer or into the result of a step, and shown nowhere in the Report,
    is one a reader cannot check: `runbook check` names it. A number that is part of a name, a number cited by
    its id and a number the Report shows are left alone."""
    fx = _toy(workspace / "personal")
    root = fx.root
    NB.write_nb(root / "summary" / "notebooks" / "summary.ipynb", REPORT_CELLS)
    good = [{"id": "c_shown", "title": "Tile a is wider", "status": "supported", "statement": "It is {{num:n_a}}.",
             "evidence": [{"item": "fig_a"}, {"number": "n_a"}]}]
    steps = [{"notebook": TILES, "result": "13 of 103 labels in t12-f48 were named; F1 0.47, {{num:n_a}} wide, "
                                           "1,234 cells (see `07-x/9.tsv`, 2026-11-21)."},
             {"notebook": LOOSE, "result": "A loose table with 13 rows."}]
    _words(root, good, steps)
    meta = yaml.safe_load((root / "runbook.yaml").read_text())
    meta["summary"] = "The finer model wins in 4 of 5 glomeruli."
    runbook.write_meta(root, meta)

    def said(public=None):
        return [(i.level, i.path, i.message) for i in runbook.check(root, public=public).issues
                if "quotes the number" in i.message]

    assert said() == []                                   # no Report page yet: nothing to compare with
    page = root / "summary" / "results" / "report.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("<html><head><style>p { margin: 103px }</style><script>var n = 103;</script></head><body>"
                    '<p data-n="103">Named: 13 labels. F1 0.47 over 1234 cells; 4 of 5 glomeruli.</p>'
                    "<!-- 103 --></body></html>")
    assert said() == [("warning", "summary/claims.yaml",
                       f"steps: the result of {TILES} quotes the number 103, which the Report does not show "
                       "anywhere, so a reader cannot check it: show it in the Report (give it with nb.number in "
                       "summary/notebooks/summary.ipynb and cite it as {{num:ID}}), or take it out of this "
                       "sentence")]
    assert [level for level, _, _ in said(public=True)] == ["warning"]     # a warning under the public rules too
    # the answer on the Front page is read the same way, and several numbers are named in one line
    meta["summary"] = "The finer model wins in 4 of 6 glomeruli, by 0.9."
    runbook.write_meta(root, meta)
    first = said()[0]
    assert first[:2] == ("warning", "runbook.yaml")
    assert first[2].startswith("summary: (the answer on the Front page) quotes the numbers 6, 0.9, which the "
                               "Report does not show anywhere, so a reader cannot check them")
    # a Draft report that waits is the newest page: it is the one read
    (page.parent / "report.draft.html").write_text("<html><body><p>103 labels, 13 named; 4 of 6, by 0.9; F1 0.47; "
                                                   "1,234 cells.</p></body></html>")
    assert said() == []
    (page.parent / "report.draft.html").write_text("<html><body><p>13 named; 4 of 6, by 0.9; F1 0.47; "
                                                   "1,234 cells.</p></body></html>")
    assert [m for _, _, m in said()] and "which the Draft report does not show anywhere" in said()[0][2]


def test_a_runbook_that_breaks_the_structure_is_not_promoted(workspace, checkout, run_json):
    """`runbook check --public` and Promotion refuse a Runbook whose Front page would be thin: no answer, no
    bullets of what was asked, a claim without evidence, a step without its result."""
    fx = _toy(workspace / "personal")
    root = fx.root
    NB.store_outputs(NB.write_nb(root / "summary" / "notebooks" / "summary.ipynb", REPORT_CELLS))
    _words(root, [{"id": "c_shown", "title": "T", "status": "supported", "statement": "It is so."}], [])
    meta = yaml.safe_load((root / "runbook.yaml").read_text())
    meta["summary"] = ""
    meta["prompt"] = {"file": PROMPT}
    runbook.write_meta(root, meta)
    errors = [str(i) for i in runbook.check(root, public=True).errors]
    for words in ("runbook.yaml: summary: is empty", "runbook.yaml: prompt: summary: is missing",
                  "summary/claims.yaml: claim c_shown has the status supported and names no evidence",
                  f"summary/claims.yaml: steps: has no result for {TILES}"):
        assert [e for e in errors if words in e], words
    code, out = run_json("runbook", "promote", "toy", "--no-transcripts", "--check-only")
    assert code == 4 and "summary: is empty" in out["message"] and "names no evidence" in out["message"]
    assert not (checkout / "runbooks" / "toy").exists()
    # the same Runbook as a private one: every one of them is a warning, and the check passes
    private = runbook.check(root)
    assert not private.errors and len([i for i in private.warnings if i.path in ("runbook.yaml",
                                                                                 "summary/claims.yaml")]) >= 4


# ================================================================ the conversation log of another coding agent

def _antigravity_log(path):
    """Lines shaped like Antigravity's transcript_full.jsonl: who spoke is in `type` and `source`."""
    lines = [
        {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
         "created_at": "2026-11-23T02:58:53Z",
         "content": "<USER_REQUEST>\nCompare the three models\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-11-23T02:58:55Z",
         "model": "m", "input_tokens": 3, "thinking": "secret thoughts", "tool_calls": [{"name": "read_file"}]},
        {"step_index": 2, "source": "MODEL", "type": "GENERIC", "created_at": "2026-11-23T02:59:00Z",
         "content": "tool output that is not a reply", "media": [{"mime_type": "image/jpeg"}]},
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-11-23T03:01:00Z",
         "content": "The table is written.", "a_new_field": {"nested": [1, 2]}},
        {"step_index": 4, "source": "SYSTEM", "type": "CHECKPOINT", "content": "# Resuming from a compaction"},
        {"step_index": 5, "source": "USER_EXPLICIT", "type": "USER_INPUT", "created_at": "2026-11-23T03:05:00Z",
         "content": "Now the infiltrate"},
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json at all\n42\n")
    return path


def test_transcript_reads_the_conversation_log_of_another_agent(checkout, run_json, tmp_path):
    from cartoagent import transcript
    run_json("runbook", "new", "talk")
    log = _antigravity_log(tmp_path / "transcript_full.jsonl")
    assert transcript.kind_of(log) == "log"
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(log))
    assert code == 0, payload
    res = payload["result"]
    assert res["kind"] == "log" and res["entries"] == 2 and res["first_prompt"] == "Compare the three models"
    assert res["span"] == "2026-11-23 02:58:53 to 2026-11-23 03:05:00"
    out = Path(res["out"])
    assert re.fullmatch(r"2026-11-23_transcript_full-[0-9a-f]{8}\.prompts\.md", out.name)
    text = out.read_text()
    assert "## User · 2026-11-23 02:58:53" in text and "Compare the three models" in text and "Now the infiltrate" in text
    # only what the user typed: no wrapper, no reply, no tool output, no thinking
    for gone in ("USER_REQUEST", "ADDITIONAL_METADATA", "The table is written", "tool output", "secret", "Resuming"):
        assert gone not in text
    # with --replies the agent's replies too, and still neither tool output nor thinking
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(log), "--replies")
    assert code == 0 and payload["result"]["entries"] == 3
    text = Path(payload["result"]["out"]).read_text()
    assert "## Agent · 2026-11-23 03:01:00" in text and "The table is written." in text
    assert "tool output" not in text and "secret" not in text
    # another conversation in a file of the same name gets a name of its own
    other = tmp_path / "b"
    other.mkdir()
    (other / "transcript_full.jsonl").write_text(json.dumps({"role": "user", "content": "Another question"}) + "\n")
    code, payload = run_json("runbook", "transcript", "talk", "--session", str(other / "transcript_full.jsonl"),
                             "--date", "2026-11-23")
    assert code == 0 and Path(payload["result"]["out"]).name != out.name
    assert len(runbook.transcript_files(checkout.parent / "ws" / "personal" / "talk")) == 3


def test_log_entries_takes_role_and_text_wherever_a_tool_puts_them(tmp_path):
    from cartoagent import transcript
    log = tmp_path / "rollout.jsonl"
    lines = [
        {"role": "system", "content": "You are an agent"},
        {"role": "user", "content": "plain text"},
        {"role": "assistant", "content": [{"type": "output_text", "text": "a reply"}, {"type": "tool_use"}]},
        {"timestamp": 1795000000, "type": "response_item",
         "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "one level down"}]}},
        {"role": "tool", "content": "tool output"},
        {"sender": "human", "text": "by sender"},
        {"role": "user", "content": None},
        {"role": 7, "content": {"unknown": True}},
    ]
    log.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    rows = list(transcript.log_entries(log, replies=True))
    assert [(who, text) for _, who, text in rows] == [("User", "plain text"), ("Agent", "a reply"),
                                                      ("User", "one level down"), ("User", "by sender")]
    assert rows[2][0].startswith("20") and [r[2] for r in transcript.log_entries(log)] == [
        "plain text", "one level down", "by sender"]
    # a Claude Code session is still read as one
    assert transcript.kind_of(_claude_session(tmp_path / "abcdef1234.jsonl")) == "claude-code"


# ================================================================ a Runbook that was copied from another one

def _name_the_run(notebook, name):
    """Write into the run file of `notebook` that its last run of the whole notebook was made in `name`."""
    rf = NB.read_runfile(notebook)
    rf["clean"]["runbook"] = name
    path = Path(notebook).with_name(Path(notebook).stem + ".run.json")
    path.write_text(json.dumps(rf, indent=1) + "\n")


def test_a_notebook_run_in_another_runbook_is_an_error(workspace):
    from cartoagent.notebook import runfile
    fx = _toy(workspace / "personal")
    # run files written before the name was kept say nothing: no finding
    assert runfile.made_in(NB.read_runfile(fx.tiles_nb)) is None
    assert runbook.run_elsewhere(fx.root) == [] and not runbook.check(fx.root).issues
    # made here: no finding
    _name_the_run(fx.tiles_nb, "toy")
    assert runbook.run_elsewhere(fx.root) == [] and not runbook.check(fx.root).issues
    # the record names another Runbook: the notebook was copied here with its outputs
    _name_the_run(fx.tiles_nb, "compare-models-kidney")
    tiles = "common/01-tiles/notebooks/01-tiles.ipynb"
    assert runbook.run_elsewhere(fx.root) == [(tiles, "compare-models-kidney")]
    rep = runbook.check(fx.root)
    assert [(i.level, i.path, i.message) for i in rep.issues] == [(
        "error", tiles, "this notebook was run in another Runbook (compare-models-kidney), so its outputs were not "
                        "made here. Run: cartoagent notebook run --out-of-date --all --runbook toy")]
    # the name is the `name:` of runbook.yaml, also in a folder that was renamed (a second copy on the disk)
    assert runfile.runbook_name(fx.root) == "toy"
    moved = fx.root.with_name("toy 2")
    fx.root.rename(moved)
    assert runfile.runbook_name(moved) == "toy"
    (moved / "runbook.yaml").write_text("not: [yaml")
    assert runfile.runbook_name(moved) == "toy 2"


def test_claims_checked_in_another_runbook_are_an_error(workspace):
    fx = _toy(workspace / "personal")
    checked = fx.root / "summary" / "claims.checked.json"
    checked.parent.mkdir(parents=True, exist_ok=True)

    def write(*runbooks):
        entries = [dict({"date": "2026-11-21", "by": "agent", "note": "read"}, **({"runbook": r} if r else {}))
                   for r in runbooks]
        checked.write_text(json.dumps({"format": "cartoagent claim checks", "format_version": 1, "removed": [],
                                       "claims": {"c_one": {"checks": entries}, "c_old": {"checks": entries[:1]}}}))

    write(None, "toy")                           # an entry without the name, then one made here
    assert runbook.claims_checked_elsewhere(fx.root) == {}
    write("reference", "toy")                    # copied, and c_one read again here; c_old was not
    assert runbook.claims_checked_elsewhere(fx.root) == {"reference": ["c_old"]}
    write(None, "reference")
    assert runbook.claims_checked_elsewhere(fx.root) == {"reference": ["c_one"]}
    found = []
    runbook._check_claims_checked(fx.root, found.append)
    assert [(i.level, i.path, i.message) for i in found] == [(
        "error", "summary/claims.checked.json",
        "the claims were checked in another Runbook (reference), so nobody has read them against the results of "
        "this one: c_one. Delete summary/claims.checked.json, then run: cartoagent report export --runbook toy (it "
        "writes a Draft that lists every claim to read again here)")]
    checked.write_text("not json")               # a file that cannot be read is another check's finding
    assert runbook.claims_checked_elsewhere(fx.root) == {}


def test_recheck_entry_may_name_its_runbook():
    from cartoagent.report import shapes
    entry = {"date": "2026-11-21T10:00:00", "by": "agent", "note": "read again", "status": "open",
             "wording_sha256": "0" * 64, "numbers": {}, "figures": {}, "judgements": [], "cleared": [],
             "pending_key": "k", "tool": "cartoagent 0"}
    obj = {"format": shapes.CHECKED_FORMAT, "format_version": shapes.CHECKED_VERSION, "removed": [],
           "claims": {"c_one": {"checks": [entry]}}}
    base = shapes.checked_problems(obj)
    obj["claims"]["c_one"]["checks"] = [dict(entry, runbook="toy")]
    assert shapes.checked_problems(obj) == base
    obj["claims"]["c_one"]["checks"] = [dict(entry, runbook=3)]
    assert [p for p in shapes.checked_problems(obj) if p not in base] == ["claims.c_one.checks[0]: 'runbook' must be text"]


# ================================================================ what a hand-over tends to leave behind

def test_check_warns_on_checkpoint_folders_and_notes_a_missing_transcript(workspace):
    fx = _toy(workspace / "personal")
    for rel in ("common/01-tiles/notebooks/.ipynb_checkpoints", "summary/.ipynb_checkpoints",
                "common/01-tiles/cache/.ipynb_checkpoints"):
        (fx.root / rel).mkdir(parents=True)
        (fx.root / rel / "x-checkpoint.ipynb").write_text("{}")
    rep = runbook.check(fx.root)
    assert [(i.level, i.path, i.message) for i in rep.issues] == [
        ("warning", rel + "/", "left by JupyterLab; delete the folder (it holds old copies of notebooks that "
                               "nothing reads)")
        for rel in ("common/01-tiles/notebooks/.ipynb_checkpoints", "summary/.ipynb_checkpoints")]
    # no Transcript: a note with the command, which fails no check
    for p in (fx.root / "transcripts").iterdir():
        p.unlink()
    rep = runbook.check(fx.root)
    notes = [i for i in rep.issues if i.level == "note"]
    assert not rep.errors and len(rep.warnings) == 2 and [str(i) for i in notes] == [
        "no Transcript was saved; to keep the record of this session, in Claude Code run: cartoagent runbook "
        "transcript toy  In another coding agent, export the conversation to a local file with that agent's own "
        "command, then run: cartoagent runbook transcript toy --session FILE"]
    # a public Runbook may have left its Transcripts out on purpose
    assert not [i for i in runbook.check(fx.root, public=True).issues if "Transcript" in i.message]


def test_check_warns_on_the_starter_note_of_notebook_new(workspace):
    from cartoagent.commands._notebook import new
    assert runbook.STARTER_SENTENCE in new.NOTE          # the one text, in the two places
    fx = _toy(workspace / "personal")
    nb = json.loads(fx.tiles_nb.read_text())
    first = next(i for i, c in enumerate(nb["cells"]) if c["cell_type"] == "markdown")
    nb["cells"][first]["source"] = new.NOTE.format(title="Tiles").splitlines(keepends=True)
    fx.tiles_nb.write_text(json.dumps(nb, indent=1) + "\n")
    said = [i.message for i in runbook.check(fx.root).issues if "notebook new" in i.message]
    assert said == [f"cell {first}: the note still holds the text that `cartoagent notebook new` puts there "
                    "(\"Say here what this notebook is for. ...\"). Replace it with one or two sentences that say "
                    "what this notebook does"]


def test_report_ids_built_by_code_are_taken_from_what_the_notebook_wrote_down(tmp_path):
    from cartoagent.notebook import hashing
    root = tmp_path / "rb"
    path = root / runbook.REPORT_NOTEBOOK
    path.parent.mkdir(parents=True)
    NB.write_nb(path, ["# Report", 'for i in range(1, 3):\n    nb.number(f"n_glom_{i}", "t.tsv")\n',
                       'nb.number("n_all", "t.tsv")\nnb.claim("c_one")\n'])
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all"})      # the pattern alone misses the loop
    collected = root / "summary" / "cache" / "summary.collected.json"
    collected.parent.mkdir()

    def write(code):
        collected.write_text(json.dumps({"code_sha256": code, "numbers": {"n_glom_1": {}, "n_glom_2": {}},
                                         "figures": [{"id": "fig_a"}, "odd"], "claims": ["c_one", "c_two"]}))

    write(hashing.code_sha256(path))
    assert runbook._report_cells(root) == ({"c_one", "c_two"}, {"n_all", "n_glom_1", "n_glom_2", "fig_a"})
    write("0" * 64)                                # written by a run of other code: not current, not used
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all"})
    collected.write_text("not json")
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all"})
    # a copy without its cache has no such file: the ids of the last export (summary/sources.json, tracked)
    # are used, as long as the notebook's code is the code of its last run from the top (its run file, tracked)
    from cartoagent.notebook import runfile
    collected.unlink()
    (root / "summary" / "sources.json").write_text(json.dumps({"version": 1, "entries": [
        {"id": "n_glom_1", "kind": "number", "claims": ["c_two"]}, {"id": "fig_a", "kind": "figure"}, "odd"]}))
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all"})          # never run: not used
    obj = runfile.empty(runbook.REPORT_NOTEBOOK)
    obj["clean"] = {"ok": True, "code_sha256": hashing.code_sha256(path)}
    runfile.save(path, obj)
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all", "n_glom_1", "fig_a"})
    obj["clean"]["code_sha256"] = "0" * 64                                # edited since that run: not used
    runfile.save(path, obj)
    assert runbook._report_cells(root) == ({"c_one"}, {"n_all"})


def test_record_with_a_machine_path_gets_advice_that_can_be_followed(tmp_path):
    def advice(argv):
        p = tmp_path / "x.provenance.json"
        p.write_text(json.dumps({"argv": argv, "cwd": "/Users/someone/ws"}))
        assert runbook._record_machine_path(p) == "/Users/someone"
        return runbook._record_path_advice(p)

    for words, argv in (("annotate apply", ["cartoagent", "annotate", "apply", "a.json", "--names-out", "n.tsv"]),
                        ("annotate verify", ["cartoagent", "--threads", "4", "annotate", "verify", "--merge", "r"])):
        said = advice(argv)
        assert said.startswith(f"This one was written by `cartoagent {words}`, a command that is typed in a")
        assert "typed in a terminal and not run by a notebook" in said and "Workspace folder" in said
        assert "running its notebook" not in said
    assert advice(["cartoagent", "plot", "dotplot"]).startswith("Make the file again by running its notebook")
    assert advice(["python", "scripts/x.py"]).startswith("Make the file again by running its notebook")
