import subprocess

import json
import pytest
import yaml

from cartoagent import runbook
from cartoagent.errors import UserFixableError

KIDNEY = "xenium-human-kidney-igan-bull2024-20260516"


def test_new_runbook_is_personal_without_a_group(checkout, workspace, run_json):
    code, payload = run_json("runbook", "new", "kidney-first-look", "--dataset", f"kidney={KIDNEY}")
    assert code == 0 and payload["result"]["location"] == "personal"
    assert "runbook share kidney-first-look" in payload["result"]["note"]     # how to make it a group Runbook
    d = workspace / "personal" / "kidney-first-look"
    for part in ("README.md", "runbook.yaml", "run.sh", "prompts", "transcripts", "summary"):
        assert (d / part).exists(), part
    meta = yaml.safe_load((d / "runbook.yaml").read_text())
    assert meta["name"] == "kidney-first-look" and meta["datasets"] == {"kidney": KIDNEY}
    assert meta["status"] == "draft"
    assert not (checkout / "runbooks" / "kidney-first-look").exists()


def test_new_needs_a_workspace(checkout, run_json, monkeypatch, tmp_path):
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    monkeypatch.chdir(checkout)                          # the checkout holds no private work
    code, payload = run_json("runbook", "new", "abc")
    assert code == 4 and "workspace init" in payload["message"]
    assert run_json("runbook", "new", "abc", "--public")[0] == 0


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


def test_check_warns_without_summary_page(checkout, run_json):
    run_json("runbook", "new", "nopage")
    d = checkout.parent / "ws" / "personal" / "nopage"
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
    d = checkout.parent / "ws" / "personal" / "leaky"
    template = (d / "README.md").read_text()
    (d / "README.md").write_text(template + "\nData at /Users/someone/data and personal/other.\n")
    priv = runbook.check(d)
    assert not priv.errors                       # private rules: a local path is only a warning
    pub = runbook.check(d, public=True)
    msgs = " ".join(i.message for i in pub.errors)
    assert "local path" in msgs and "absolute path" in msgs and "private work" in msgs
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
    d = checkout.parent / "ws" / "personal" / "fresh"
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
    d = checkout.parent / "ws" / "personal" / "filled"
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
    d = checkout.parent / "ws" / "personal" / "sections"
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
    src = checkout.parent / "ws" / "personal" / "ready"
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
    assert not [i for i in runbook.check(d).issues if i.path == "runbook.yaml"]   # an id-shaped name: CartoStore id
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
