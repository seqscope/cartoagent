"""Group repositories and the Runbook tiers: personal, group, public. The user clones, pulls and pushes with git;
cartoagent never contacts the remote (`repo list` is local, `runbook commit` commits locally)."""

from pathlib import Path
import shutil
import subprocess

import pytest

KIDNEY = "xenium-human-kidney-igan-bull2024-20260516"


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd, check=True).stdout


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """An empty bare repository standing in for the group's private GitHub repository."""
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)
    r = tmp_path / "remotes" / "cartoagent-seqscope.git"
    r.mkdir(parents=True)
    _git("init", "-q", "--bare", str(r))
    return r


def _clone(remote, workspace, name="cartoagent-seqscope"):
    """What the user does: git clone <url> groups/<name>."""
    dest = workspace / "groups" / name
    _git("clone", "-q", str(remote), str(dest))
    return dest


def test_repo_list_is_local_and_gives_the_git_commands(run_json, checkout, workspace, remote):
    code, payload = run_json("repo", "list")
    assert code == 0 and payload["result"]["groups"] == []
    assert payload["result"]["clone_command"].startswith("git clone https://github.com/")
    clone = _clone(remote, workspace)
    rows = run_json("repo", "list")[1]["result"]["groups"]
    assert [r["name"] for r in rows] == ["cartoagent-seqscope"]
    assert rows[0]["commands"]["pull"] == f"git -C {clone} pull --ff-only"
    assert rows[0]["commands"]["push"].startswith(f"git -C {clone} push")


def test_tier_choice(run_json, checkout, workspace, remote):
    clone = _clone(remote, workspace)
    code, payload = run_json("runbook", "new", "undecided")         # a group is there: the user chooses
    assert code == 3 and payload["choices"] == ["--personal", "--group cartoagent-seqscope"]
    assert not (workspace / "personal" / "undecided").exists()
    code, payload = run_json("runbook", "new", "mine", "--personal")
    assert code == 0 and payload["result"]["location"] == "personal" and payload["result"]["note"] is None
    code, payload = run_json("runbook", "new", "ours", "--group")    # the only group
    assert code == 0 and payload["result"]["location"] == "group:cartoagent-seqscope"
    assert (clone / "runbooks" / "ours" / "runbook.yaml").is_file()
    code, payload = run_json("runbook", "new", "xyz", "--group", "nope")
    assert code == 4 and "no group repository 'nope'" in payload["message"]
    assert "git clone https://github.com/" in payload["message"]
    got = {(r["name"], r["location"]) for r in run_json("runbook", "list")[1]["result"]["runbooks"]}
    assert got == {("mine", "personal"), ("ours", "group:cartoagent-seqscope")}
    assert {r["name"] for r in run_json("runbook", "list", "--location", "group")[1]["result"]["runbooks"]} == {"ours"}
    code, payload = run_json("runbook", "new", "ours", "--personal")       # names are unique across tiers
    assert code == 4 and "already exists" in payload["message"]


def test_personal_without_a_group_says_how_to_clone(run_json, checkout, workspace):
    code, payload = run_json("runbook", "new", "solo-one")
    note = payload["result"]["note"]
    assert code == 0 and "git clone https://github.com/" in note and "runbook share solo-one" in note
    assert "git@" not in note


def test_two_groups_need_a_name(run_json, checkout, workspace, remote, tmp_path):
    _clone(remote, workspace)
    other = tmp_path / "remotes" / "lab-b.git"
    _git("init", "-q", "--bare", str(other))
    _clone(other, workspace, "lab-b")
    code, payload = run_json("runbook", "new", "why", "--group")
    assert code == 3 and payload["choices"] == ["--group cartoagent-seqscope", "--group lab-b"]


def test_share_and_local_commit_never_push(run_json, checkout, workspace, remote, tmp_path):
    run_json("runbook", "new", "draft", "--dataset", f"kidney={KIDNEY}")   # no group yet: personal
    clone = _clone(remote, workspace)
    src = workspace / "personal" / "draft"
    (src / "results").mkdir()
    (src / "results" / "big.tsv").write_text("x\n")
    code, payload = run_json("runbook", "share", "draft")
    assert code == 0, payload
    dest = clone / "runbooks" / "draft"
    assert dest.is_dir() and not src.exists() and (dest / "results" / "big.tsv").is_file()

    code, payload = run_json("--dry-run", "runbook", "commit", "draft")
    assert code == 0 and payload["result"]["changes"] and payload["result"]["commit"] is None
    code, payload = run_json("runbook", "commit", "draft", "-m", "draft: round 1")
    assert code == 0, payload.get("message")
    res = payload["result"]
    assert res["commit"] and res["push_command"] == f"git -C {clone} push -u origin HEAD"   # empty remote
    files = _git("-C", str(clone), "ls-files").split()
    assert "runbooks/draft/runbook.yaml" in files and ".gitignore" in files
    assert not any("results" in f for f in files)                      # results/ stays untracked
    assert _git("--git-dir", str(remote), "rev-parse", "--all").strip() == ""   # nothing reached the remote
    st = run_json("repo", "list")[1]["result"]["groups"][0]
    assert st["uncommitted"] == [] and st["unpushed"] == 1
    assert run_json("runbook", "commit", "draft")[1]["result"]["commit"] is None   # nothing new

    _git("-C", str(clone), "push", "-q", "-u", "origin", "HEAD")      # the user pushes
    st = run_json("repo", "list")[1]["result"]["groups"][0]
    assert st["unpushed"] == 0 and st["commands"]["push"] == f"git -C {clone} push"


def test_commit_refuses_personal_runbooks(run_json, checkout, workspace):
    run_json("runbook", "new", "solo")
    code, payload = run_json("runbook", "commit", "solo")
    assert code == 4 and "no group runbook named 'solo'" in payload["message"]


def _asked(folder):
    """What every Runbook records before anything else: the prompt, what was asked in bullets, and the answer."""
    from cartoagent import runbook
    folder = Path(folder)
    (folder / "prompts" / "2026-11-21-question.md").write_text("> Which factors mark the glomeruli?\n")
    meta = runbook.load_meta(folder)
    meta["summary"] = "Factors 3 and 7 mark the glomeruli."
    meta["prompt"] = {"file": "prompts/2026-11-21-question.md",
                      "summary": ["One kidney section.", "Which factors mark the glomeruli?"]}
    runbook.write_meta(folder, meta)


def test_promote_a_group_runbook(run_json, checkout, workspace, remote):
    clone = _clone(remote, workspace)
    made = run_json("runbook", "new", "ready", "--group", "cartoagent-seqscope", "--dataset", f"kidney={KIDNEY}")
    _asked(made[1]["result"]["path"])
    run_json("runbook", "commit", "ready")
    code, payload = run_json("runbook", "promote", "ready", "--no-transcripts", "--remove-private")
    assert code == 0, payload
    assert (checkout / "runbooks" / "ready" / "runbook.yaml").is_file()
    assert "D  runbooks/ready/" in _git("-C", str(clone), "status", "--short")   # staged removal, not committed


def test_repo_list_needs_a_workspace(run_json, checkout, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    monkeypatch.chdir(checkout)
    code, payload = run_json("repo", "list")
    assert code == 4 and "workspace init" in payload["message"]


def test_commit_never_includes_results_even_in_a_hand_made_clone(run_json, checkout, workspace, remote):
    clone = _clone(remote, workspace, "lab")                           # no cartoagent ignore lines yet
    run_json("runbook", "new", "rb-one", "--group", "lab")
    rb = clone / "runbooks" / "rb-one"
    (rb / "results").mkdir()
    (rb / "results" / "big.tsv").write_text("x\n")
    (rb / "cache").mkdir()
    (rb / "cache" / "c.json").write_text("{}\n")
    code, payload = run_json("runbook", "commit", "rb-one")
    assert code == 0, payload.get("message")
    files = _git("-C", str(clone), "ls-files").split()
    assert "runbooks/rb-one/runbook.yaml" in files and ".gitignore" in files
    assert not [f for f in files if "/results/" in f or "/cache/" in f]


def test_a_folder_that_is_not_a_clone_is_not_a_group(run_json, checkout, workspace):
    (workspace / "groups" / "notgit").mkdir()
    code, payload = run_json("runbook", "new", "foo-bar")              # no group repository: personal
    assert code == 0 and payload["result"]["location"] == "personal"
    code, payload = run_json("runbook", "new", "foo-baz", "--group", "notgit")
    assert code == 4 and "no group repository 'notgit'" in payload["message"]
    assert run_json("repo", "list")[1]["result"]["groups"] == []


def test_same_name_in_two_private_tiers_is_never_guessed(run_json, checkout, workspace, remote):
    clone = _clone(remote, workspace)
    run_json("runbook", "new", "twin", "--personal")
    shutil.copytree(workspace / "personal" / "twin", clone / "runbooks" / "twin")   # e.g. arrived by a git pull
    code, payload = run_json("runbook", "check", "twin")
    assert code == 3 and payload["choices"] == ["--location personal", "--location group:cartoagent-seqscope"]
    code, payload = run_json("runbook", "check", "twin", "--location", "group:cartoagent-seqscope")
    assert payload["result"]["location"] == "group:cartoagent-seqscope"


def test_remove_private_never_loses_transcripts(run_json, checkout, workspace):
    run_json("runbook", "new", "talky", "--personal", "--dataset", f"kidney={KIDNEY}")
    src = workspace / "personal" / "talky"
    _asked(src)
    (src / "transcripts" / "2026-11-07_abcd.prompts.md").write_text("# s\n")
    code, payload = run_json("runbook", "promote", "talky", "--no-transcripts", "--remove-private")
    assert code == 4 and "transcripts" in payload["message"]
    assert src.is_dir() and not (checkout / "runbooks" / "talky").exists()


def test_public_checks_refuse_symlinks(run_json, checkout, workspace, tmp_path):
    run_json("runbook", "new", "linky", "--personal", "--dataset", f"kidney={KIDNEY}")
    secret = tmp_path / "secret.tsv"
    secret.write_text("unpublished\n")
    (workspace / "personal" / "linky" / "summary" / "table.tsv").symlink_to(secret)
    code, payload = run_json("runbook", "promote", "linky", "--no-transcripts", "--check-only")
    assert code == 4 and "symbolic link" in payload["message"]
