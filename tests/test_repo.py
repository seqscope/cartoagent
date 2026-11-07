"""Group repositories (`repo add|list|pull`) and the Runbook tiers: personal, group, public."""

import shutil
import subprocess

import pytest

KIDNEY = "xenium-human-kidney-igan-bull2024-20260516"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@t"]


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


def test_repo_add_list_and_tier_choice(run_json, checkout, workspace, remote):
    code, payload = run_json("repo", "add", str(remote))
    assert code == 0, payload
    clone = workspace / "groups" / "cartoagent-seqscope"
    assert (clone / ".git").exists() and "runbooks/*/results/" in (clone / ".gitignore").read_text()
    assert run_json("repo", "add", str(remote))[1]["result"]["created"] is False      # attached already
    rows = run_json("repo", "list")[1]["result"]["groups"]
    assert [r["name"] for r in rows] == ["cartoagent-seqscope"]

    # a group is attached: an unspecified tier is the user's choice (exit 3)
    code, payload = run_json("runbook", "new", "undecided")
    assert code == 3 and payload["choices"] == ["--personal", "--group cartoagent-seqscope"]
    assert not (workspace / "personal" / "undecided").exists()
    code, payload = run_json("runbook", "new", "mine", "--personal")
    assert code == 0 and payload["result"]["location"] == "personal" and payload["result"]["note"] is None
    code, payload = run_json("runbook", "new", "ours", "--group")          # the only group
    assert code == 0 and payload["result"]["location"] == "group:cartoagent-seqscope"
    assert (clone / "runbooks" / "ours" / "runbook.yaml").is_file()
    code, payload = run_json("runbook", "new", "xyz", "--group", "nope")
    assert code == 4 and "no group repository 'nope'" in payload["message"]
    got = {(r["name"], r["location"]) for r in run_json("runbook", "list")[1]["result"]["runbooks"]}
    assert got == {("mine", "personal"), ("ours", "group:cartoagent-seqscope")}
    assert {r["name"] for r in run_json("runbook", "list", "--location", "group")[1]["result"]["runbooks"]} == {"ours"}
    code, payload = run_json("runbook", "new", "ours", "--personal")       # names are unique across tiers
    assert code == 4 and "already exists" in payload["message"]


def test_two_groups_need_a_name(run_json, checkout, workspace, remote, tmp_path):
    run_json("repo", "add", str(remote))
    other = tmp_path / "remotes" / "lab-b.git"
    _git("init", "-q", "--bare", str(other))
    run_json("repo", "add", str(other))
    code, payload = run_json("runbook", "new", "why", "--group")
    assert code == 3 and payload["choices"] == ["--group cartoagent-seqscope", "--group lab-b"]


def test_share_commit_push_pull(run_json, checkout, workspace, remote, tmp_path):
    run_json("runbook", "new", "draft", "--dataset", f"kidney={KIDNEY}")   # no group yet: personal
    run_json("repo", "add", str(remote))
    src = workspace / "personal" / "draft"
    (src / "results").mkdir()
    (src / "results" / "big.tsv").write_text("x\n")
    code, payload = run_json("runbook", "share", "draft")
    assert code == 0, payload
    dest = workspace / "groups" / "cartoagent-seqscope" / "runbooks" / "draft"
    assert dest.is_dir() and not src.exists() and (dest / "results" / "big.tsv").is_file()

    code, payload = run_json("--dry-run", "runbook", "commit", "draft")
    assert code == 0 and payload["result"]["changes"] and payload["result"]["commit"] is None
    code, payload = run_json("runbook", "commit", "draft", "-m", "draft: round 1", "--push")
    assert code == 0, payload.get("message")
    res = payload["result"]
    assert res["commit"] and res["pushed"]
    files = _git("--git-dir", str(remote), "ls-tree", "-r", "--name-only", "HEAD").split()
    assert "runbooks/draft/runbook.yaml" in files and ".gitignore" in files
    assert not any("results" in f for f in files)                      # results/ stays untracked
    st = run_json("repo", "list")[1]["result"]["groups"][0]
    assert st["uncommitted"] == [] and st["unpushed"] == 0
    assert run_json("runbook", "commit", "draft")[1]["result"]["commit"] is None   # nothing new

    # a colleague pushes another Runbook; pull brings it in
    peer = tmp_path / "peer"
    _git("clone", "-q", str(remote), str(peer))
    (peer / "runbooks" / "theirs").mkdir(parents=True)
    (peer / "runbooks" / "theirs" / "runbook.yaml").write_text("name: theirs\n")
    _git(*GIT_ID, "-C", str(peer), "add", "-A")
    _git(*GIT_ID, "-C", str(peer), "commit", "-qm", "theirs")
    _git("-C", str(peer), "push", "-q")
    code, payload = run_json("repo", "pull")
    assert code == 0 and payload["result"]["pulled"][0]["ok"]
    assert (workspace / "groups" / "cartoagent-seqscope" / "runbooks" / "theirs" / "runbook.yaml").is_file()


def test_commit_refuses_personal_runbooks(run_json, checkout, workspace):
    run_json("runbook", "new", "solo")
    code, payload = run_json("runbook", "commit", "solo")
    assert code == 4 and "no group runbook named 'solo'" in payload["message"]


def test_promote_a_group_runbook(run_json, checkout, workspace, remote):
    run_json("repo", "add", str(remote))
    run_json("runbook", "new", "ready", "--group", "cartoagent-seqscope", "--dataset", f"kidney={KIDNEY}")
    run_json("runbook", "commit", "ready")
    code, payload = run_json("runbook", "promote", "ready", "--no-transcripts", "--remove-private")
    assert code == 0, payload
    assert (checkout / "runbooks" / "ready" / "runbook.yaml").is_file()
    clone = workspace / "groups" / "cartoagent-seqscope"
    assert "D  runbooks/ready/" in _git("-C", str(clone), "status", "--short")   # staged removal, not committed


def test_repo_commands_need_a_workspace(run_json, checkout, monkeypatch, remote):
    monkeypatch.delenv("CARTOAGENT_WORKSPACE")
    monkeypatch.chdir(checkout)
    code, payload = run_json("repo", "add", str(remote))
    assert code == 4 and "workspace init" in payload["message"]


def test_commit_never_includes_results_even_in_a_hand_made_clone(run_json, checkout, workspace, remote):
    clone = workspace / "groups" / "lab"
    _git("clone", "-q", str(remote), str(clone))                      # plain git clone: no cartoagent ignore lines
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
    run_json("repo", "add", str(remote))
    run_json("runbook", "new", "twin", "--personal")
    other = workspace / "groups" / "cartoagent-seqscope" / "runbooks" / "twin"   # e.g. arrived by `repo pull`
    shutil.copytree(workspace / "personal" / "twin", other)
    code, payload = run_json("runbook", "check", "twin")
    assert code == 3 and payload["choices"] == ["--location personal", "--location group:cartoagent-seqscope"]
    code, payload = run_json("runbook", "check", "twin", "--location", "group:cartoagent-seqscope")
    assert payload["result"]["location"] == "group:cartoagent-seqscope"


def test_remove_private_never_loses_transcripts(run_json, checkout, workspace):
    run_json("runbook", "new", "talky", "--personal", "--dataset", f"kidney={KIDNEY}")
    src = workspace / "personal" / "talky"
    (src / "transcripts" / "2026-11-07_abcd.prompts.md").write_text("# s\n")
    code, payload = run_json("runbook", "promote", "talky", "--no-transcripts", "--remove-private")
    assert code == 4 and "transcripts" in payload["message"]
    assert src.is_dir() and not (checkout / "runbooks" / "talky").exists()


def test_repo_add_name_must_be_one_folder(run_json, checkout, workspace, remote):
    code, payload = run_json("repo", "add", str(remote), "--name", "../x")
    assert code == 4 and not (workspace / "x").exists()


def test_public_checks_refuse_symlinks(run_json, checkout, workspace, tmp_path):
    run_json("runbook", "new", "linky", "--personal", "--dataset", f"kidney={KIDNEY}")
    secret = tmp_path / "secret.tsv"
    secret.write_text("unpublished\n")
    (workspace / "personal" / "linky" / "summary" / "table.tsv").symlink_to(secret)
    code, payload = run_json("runbook", "promote", "linky", "--no-transcripts", "--check-only")
    assert code == 4 and "symbolic link" in payload["message"]
