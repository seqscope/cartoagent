"""cartoagent.report.claims: the words file of a Report (summary/claims.yaml) and the record of its re-checks
(summary/claims.checked.json)."""

import json

import pytest
import yaml

from cartoagent.errors import UserFixableError
from cartoagent.report import claims as C
from cartoagent.report import shapes
from cartoagent.report.spec import _STATUS_ALIASES, STATUSES, Problems
from helpers import summary as S

A, B = "a" * 64, "b" * 64
NOW = "2026-11-20T10:02:11"
TOOL = "cartoagent 0.0.0-test"


def write_claims(tmp_path, obj):
    p = tmp_path / "claims.yaml"
    p.write_text(yaml.safe_dump(obj, sort_keys=False, allow_unicode=True))
    return p


def one_claim(**over):
    c = {"id": "c1", "title": "One", "status": "open", "statement": "Words."}
    c.update(over)
    return {"title": "t", "claims": [c]}


def state_of(fx, claims, claim_id, basis=True):
    """A state as `report recheck` will hand it over, with real hashes of the fixture."""
    c = C.claim(claims, claim_id)
    j = {"path": S.NAMES, "sha256": S.sha256(fx.root / S.NAMES), "record": S.NAMES_RECORD}
    if basis is not True:
        j["basis"] = basis
    return {"status": c["status"], "wording_sha256": shapes.wording_sha256(c),
            "numbers": {"share_a": {"display": "0.500", "value": 0.5, "tsv": S.FLOW_TABLE, "row": {"tile": "a"},
                                    "col": "share"}},
            "figures": {"flow": {"path": S.FLOW_JSON, "data_sha256": A, "image_sha256": None}},
            "judgements": [j]}


# ------------------------------------------------------------------------------------------------ loading

def test_load_the_fixture(tmp_path):
    fx = S.fixture_summary(tmp_path)
    got = C.load(fx.claims)
    assert set(got) == set(shapes.CLAIMS_KEYS)
    assert got["title"] == "toy: findings" and got["round"] == 1 and got["date"] == S.DATE
    assert got["lead"] == S.LEAD and got["context"] == S.CONTEXT and got["sections"] == S.SECTIONS
    assert [c["id"] for c in got["claims"]] == ["c_size", "c_red", "c_names"]
    assert [c["status"] for c in got["claims"]] == ["supported", "partial", "open"]
    for c in got["claims"]:
        assert set(c) == set(shapes.CLAIM_KEYS)
        assert isinstance(c["evidence"], list) and isinstance(c["caveats"], list) and isinstance(c["next"], list)
    assert got["claims"][0]["caveats"] == ["Only two tiles."] and got["claims"][2]["evidence"] == []
    assert got["questions"] == [{"id": "q1", "text": "Is a third tile needed?", "claim": "c_red"}]
    assert got["figures"]["panel"] == {"title": "Both tiles", "caption": "Tile a (left) and tile b (right).",
                                       "group": "Tiles"}
    assert got["figures"]["tiles"] == {"title": "The tiles table", "caption": None, "group": None}


def test_load_agrees_with_the_stand_in(tmp_path):
    fx = S.fixture_summary(tmp_path)
    real, stand_in = C.load(fx.claims), S.claims_load(fx.claims)
    for cid in ["c_size", "c_red", "c_names", shapes.LEAD_ID]:
        assert C.quoted(real, cid) == S.claims_quoted(stand_in, cid)
    for a, b in zip(real["claims"], stand_in["claims"]):
        assert shapes.wording_sha256(a) == shapes.wording_sha256(b)


def test_load_fills_what_is_left_out(tmp_path):
    got = C.load(write_claims(tmp_path, {"title": "t"}))
    assert got["claims"] == [] and got["questions"] == [] and got["sections"] == []
    assert got["context"] == {} and got["figures"] == {} and got["lead"] is None
    got = C.load(write_claims(tmp_path, one_claim(evidence=["seen by eye"], caveats="one", next=None)
                              | {"questions": ["Why?"], "figures": {"f": None, "g": {"wide": True}}}))
    c = got["claims"][0]
    assert c["evidence"] == [{"text": "seen by eye"}] and c["caveats"] == ["one"] and c["next"] == []
    assert got["questions"] == [{"id": "q1", "text": "Why?", "claim": None}]
    assert got["figures"] == {"f": {"title": None, "caption": None, "group": None},
                              "g": {"title": None, "caption": None, "group": None, "wide": True}}


def test_the_four_statuses_and_their_accepted_spellings(tmp_path):
    assert set(_STATUS_ALIASES.values()) == set(STATUSES) and len(STATUSES) == 4
    for spelling, status in _STATUS_ALIASES.items():
        for typed in (spelling, spelling.upper(), f" {spelling} "):
            got = C.load(write_claims(tmp_path, one_claim(status=typed, evidence=[{"number": "n"}])))
            assert got["claims"][0]["status"] == status, typed
    for typed, status in ((True, "supported"), (False, "not-supported")):     # YAML reads a bare yes / no so
        assert C.load(write_claims(tmp_path, one_claim(status=typed)))["claims"][0]["status"] == status


def test_a_wrong_or_missing_status_is_named(tmp_path):
    with pytest.raises(UserFixableError) as e:
        C.load(write_claims(tmp_path, one_claim(status="proven")))
    assert "claim c1" in str(e.value) and "'proven'" in str(e.value) and "not-supported" in str(e.value)
    c = one_claim()
    del c["claims"][0]["status"]
    pr = Problems()
    got = C.load(write_claims(tmp_path, c), pr)
    assert pr.errors == ["claim c1: no status (one of supported, partial, not-supported, open)"]
    assert got["claims"][0]["status"] == "open"           # still loaded, so the other checks can go on


def test_problems_go_to_the_collector_or_are_raised(tmp_path):
    bad = {"title": "t", "numbers": {"n": {"tsv": "x.tsv"}}, "summary": "old key",
           "claims": [{"id": "c1", "title": "One", "status": "open", "statement": "See {{claim:c9}}."},
                      {"id": "c1", "title": "Again", "status": "open"},
                      {"id": "c 2", "title": "Bad id", "status": "open"},
                      {"id": "c3", "status": "open", "evidence": [{"path": "x.tsv", "text": "a file"}]}],
           "questions": [{"text": "Why?", "claim": "c9"}],
           "figures": {"f": {"path": "x.png"}}}
    pr = Problems()
    got = C.load(write_claims(tmp_path, bad), pr)
    text = "\n".join(pr.errors)
    for part in ("key 'numbers' belongs to report.yaml", "the lead text is `lead:`", "claim c1: id used twice",
                 "id 'c 2' must match", "claim c3: no title", "evidence[0] names a file",
                 "questions[0]: claim 'c9' is not in claims", "figures f: unknown key 'path'",
                 "claim c1: {{claim:c9}} names a claim that is not in claims"):
        assert part in text, part
    assert [c["id"] for c in got["claims"]] == ["c1", "c 2", "c3"]     # the second c1 is left out
    with pytest.raises(UserFixableError) as e:
        C.load(tmp_path / "claims.yaml")
    assert all(line in str(e.value) for line in pr.errors)
    with pytest.raises(UserFixableError, match="not found"):
        C.load(tmp_path / "none.yaml")
    (tmp_path / "claims.yaml").write_text("- a\n- b\n")
    with pytest.raises(UserFixableError, match="must be a mapping"):
        C.load(tmp_path / "claims.yaml", Problems())
    (tmp_path / "claims.yaml").write_text("title: [unclosed\n")
    with pytest.raises(UserFixableError, match="cannot read"):
        C.load(tmp_path / "claims.yaml")


def test_a_status_with_no_figure_or_number_is_warned_as_today(tmp_path):
    pr = Problems()
    C.load(write_claims(tmp_path, one_claim(status="supported", evidence=["by eye"])), pr)
    assert pr.errors == [] and pr.warnings == ["claim c1: status 'supported' but no item/number evidence"]
    pr = Problems()
    C.load(write_claims(tmp_path, one_claim(status="open")), pr)
    C.load(write_claims(tmp_path, one_claim(status="partial", evidence=[{"item": "f"}])), pr)
    assert pr.errors == [] and pr.warnings == []
    fx = S.fixture_summary(tmp_path)
    pr = Problems()
    C.load(fx.claims, pr)
    assert pr.errors == [] and pr.warnings == []


# ------------------------------------------------------------------------------------------------ quoted ids

def test_quoted_ids_are_found_in_every_text_field(tmp_path):
    words = {"title": "t", "lead": "Lead {{num:n_lead}} and {{ item : f_lead }}.",
             "sections": [{"title": "S", "text": "Section {{num:n_sec}} {{claim:c1}}"}],
             "questions": [{"text": "Q {{item:f_q}}?"}, "Plain {{num:n_q}}"],
             "claims": [{"id": "c1", "title": "Title {{num:not_read}}", "status": "partial",
                         "statement": "S {{num:n_st}} {{item:f_st}} {{num:n_st}}",
                         "interpretation": "I {{num:n_in}} {{claim:c2}}",
                         "caveats": ["C {{num:n_cav}}", "{{item:f_cav}}"],
                         "next": ["N {{num:n_next}}"],
                         "evidence": [{"item": "f_ev", "note": "note {{num:n_note}}"}, {"number": "n_ev"},
                                      {"text": "text {{item:f_text}}"}, "bare {{num:n_bare}}",
                                      {"number": "n_st"}]},
                        {"id": "c2", "title": "Two", "status": "open"}]}
    got = C.load(write_claims(tmp_path, words))
    assert C.quoted(got, "c1") == {
        "numbers": ["n_ev", "n_st", "n_in", "n_cav", "n_next", "n_note", "n_bare"],
        "figures": ["f_ev", "f_st", "f_cav", "f_text"],
        "claims": ["c2"]}
    assert C.quoted(got, "c2") == {"numbers": [], "figures": [], "claims": []}
    assert C.quoted(got, shapes.LEAD_ID) == {"numbers": ["n_lead", "n_sec", "n_q"], "figures": ["f_lead", "f_q"],
                                             "claims": ["c1"]}
    with pytest.raises(KeyError, match="no claim 'c9'"):
        C.quoted(got, "c9")


def test_quoted_on_the_fixture(tmp_path):
    got = C.load(S.fixture_summary(tmp_path).claims)
    assert C.quoted(got, "c_red") == {"numbers": ["share_a", "red_a", "red_b"],
                                      "figures": ["flow", "tile_a", "tiles"], "claims": []}
    assert C.quoted(got, "c_names") == {"numbers": [], "figures": [], "claims": ["c_size"]}
    assert C.quoted(got, shapes.LEAD_ID) == {"numbers": ["share_a"], "figures": ["panel"], "claims": []}


def test_an_id_with_no_cell_is_named(tmp_path):
    got = C.load(S.fixture_summary(tmp_path).claims)
    numbers, figures = list(S.NUMBERS), list(S.FIGURE_WORDS)
    assert C.unmatched(got, numbers, figures) == []
    lines = C.unmatched(got, [n for n in numbers if n != "share_a"], [f for f in figures if f != "flow"])
    assert len(lines) == 4
    assert lines[0].startswith("claim c_red: number 'share_a' is quoted but no cell") and "nb.number" in lines[0]
    assert lines[1].startswith("claim c_red: figure 'flow' is quoted but no cell")
    assert lines[2].startswith("the lead text, sections and questions: number 'share_a'")
    assert lines[3].startswith("figures flow: claims.yaml has words for it but no cell")
    # one claim at a time, as nb.claim asks: the `figures:` entries are left alone
    assert C.unmatched(got, numbers, ["panel"], claim_id="c_size") == []
    assert len(C.unmatched(got, [], [], claim_id="c_size")) == 2
    assert len(C.unmatched(got, [], [], claim_id=shapes.LEAD_ID)) == 2
    assert C.unmatched(got, [], [], claim_id="c_names") == []


# ------------------------------------------------------------------------------------------------ re-checks

def test_no_file_reads_as_empty(tmp_path):
    fx = S.fixture_summary(tmp_path)
    assert C.load_checked(fx.root) == shapes.empty_checked()
    assert not shapes.files(fx.root)["checked"].exists()


def test_an_entry_is_written_and_read_back(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    finding = {"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.500",
               "message": "share_a was 0.412 and is 0.500"}
    entry = C.record_check(fx.root, "c_red", "  The share moved; partial is still right.  ", "agent", NOW,
                           state_of(fx, claims, "c_red"), [finding], "0123456789abcdef", tool=TOOL)
    assert tuple(entry) == shapes.CHECK_KEYS
    assert entry["by"] == "agent" and entry["date"] == NOW and entry["tool"] == TOOL
    assert entry["note"] == "The share moved; partial is still right."
    assert entry["status"] == "partial" and entry["pending_key"] == "0123456789abcdef"
    assert entry["cleared"] == [{"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.500"}]
    # the basis files of the Judgement's Record, with the hash each has now
    assert entry["judgements"] == [{"path": S.NAMES, "sha256": S.sha256(fx.root / S.NAMES),
                                    "record": S.NAMES_RECORD,
                                    "basis": [{"path": S.FLOW_TABLE, "sha256": S.sha256(fx.root / S.FLOW_TABLE)}]}]
    path = shapes.files(fx.root)["checked"]
    on_disk = json.loads(path.read_text())
    assert shapes.checked_problems(on_disk) == []
    assert on_disk == C.load_checked(fx.root)
    assert on_disk["claims"]["c_red"]["checks"] == [entry] and on_disk["removed"] == []
    assert shapes.last_check(on_disk, "c_red") == entry
    assert not list(path.parent.glob("*.tmp"))
    assert str(tmp_path) not in path.read_text()


def test_the_basis_is_as_it_is_at_the_check(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    before = S.sha256(fx.root / S.FLOW_TABLE)
    assert C.judgement_basis(fx.root, S.NAMES_RECORD) == [{"path": S.FLOW_TABLE, "sha256": before}]
    table = fx.root / S.FLOW_TABLE
    table.write_text(table.read_text() + "c\t1\t0.000001\n")
    after = S.sha256(table)
    assert after != before
    entry = C.record_check(fx.root, "c_names", "Names read again.", "agent", NOW, state_of(fx, claims, "c_names"),
                           [], "k1", tool=TOOL)
    assert entry["judgements"][0]["basis"] == [{"path": S.FLOW_TABLE, "sha256": after}]
    # a basis that is given is stored as given; a file that is gone has no hash to store
    given = [{"path": "common/x.json", "sha256": B}]
    entry = C.record_check(fx.root, "c_names", "Again.", "agent", NOW,
                           state_of(fx, claims, "c_names", basis=given), [], "k2", tool=TOOL)
    assert entry["judgements"][0]["basis"] == given
    table.unlink()
    assert C.judgement_basis(fx.root, S.NAMES_RECORD) == []
    assert C.judgement_basis(fx.root, None) == [] and C.judgement_basis(fx.root, "names/none.json") == []
    state = state_of(fx, claims, "c_names")
    state["judgements"][0]["record"] = None
    entry = C.record_check(fx.root, "c_names", "No Record.", "agent", NOW, state, [], "k3", tool=TOOL)
    assert entry["judgements"][0] == {"path": S.NAMES, "sha256": state["judgements"][0]["sha256"],
                                      "record": None, "basis": []}


def test_older_entries_are_kept_and_the_user_does_not_clear(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    first = C.record_check(fx.root, "c_red", "First.", "agent", "2026-11-20T10:00:00",
                           state_of(fx, claims, "c_red"), [], "k1", tool=TOOL)
    other = C.record_check(fx.root, "c_size", "Other claim.", "agent", "2026-11-20T10:30:00",
                           state_of(fx, claims, "c_size"), [], "k2", tool=TOOL)
    second = C.record_check(fx.root, "c_red", "Read by me.", "user", "2026-11-21T09:00:00",
                            state_of(fx, claims, "c_red"), [], "k3", tool=TOOL)
    lead = C.record_check(fx.root, shapes.LEAD_ID, "Lead read again.", "agent", "2026-11-21T09:30:00",
                          dict(state_of(fx, claims, "c_red"), status=None), [], "k4", tool=TOOL)
    removed = C.record_removed(fx.root, "c_old", " Folded into c_red. ", "agent", "2026-11-22T08:00:00")
    assert removed == {"id": "c_old", "date": "2026-11-22T08:00:00", "by": "agent", "note": "Folded into c_red."}
    got = C.load_checked(fx.root)
    assert shapes.checked_problems(got) == []
    assert got["claims"]["c_red"]["checks"] == [first, second]            # oldest first
    assert got["claims"]["c_size"]["checks"] == [other] and got["claims"]["lead"]["checks"] == [lead]
    assert got["removed"] == [removed]
    assert second["by"] == "user" and second["note"] == "Read by me."
    assert shapes.last_check(got, "c_red", clearing=False) == second     # what the page shows
    assert shapes.last_check(got, "c_red") == first                      # what the Draft is judged against
    again = C.record_removed(fx.root, "c_gone", "Dropped.", "user", "2026-11-23T08:00:00")
    assert again["by"] == "user"
    got2 = C.load_checked(fx.root)
    assert shapes.checked_problems(got2) == []
    assert got2["removed"] == [removed, again]
    assert got2["claims"] == got["claims"]
    # a removed entry by the user is stored and shown, and does not clear the finding `claim-removed`
    assert shapes.removed_ids(got2) == ["c_old"]
    assert shapes.removed_ids(got2, clearing=False) == ["c_old", "c_gone"]
    # the agent notes the same id later: now it clears
    C.record_removed(fx.root, "c_gone", "Dropped, as the user said.", "agent", "2026-11-24T08:00:00")
    assert shapes.removed_ids(C.load_checked(fx.root)) == ["c_old", "c_gone"]


def test_a_check_by_the_user_stores_no_cleared_list(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    finding = {"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.398", "message": "changed"}
    by_user = C.record_check(fx.root, "c_red", "Read by me.", "user", "2026-11-21T09:00:00",
                             state_of(fx, claims, "c_red"), [finding], "k1", tool=TOOL)
    by_agent = C.record_check(fx.root, "c_red", "Read again.", "agent", "2026-11-21T10:00:00",
                              state_of(fx, claims, "c_red"), [finding], "k1", tool=TOOL)
    assert by_user["cleared"] == []
    assert by_agent["cleared"] == [{"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.398"}]
    assert shapes.checked_problems(C.load_checked(fx.root)) == []


def test_the_tool_line_names_the_version(tmp_path):
    from cartoagent import __version__
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    entry = C.record_check(fx.root, "c_red", "Read.", "agent", NOW, state_of(fx, claims, "c_red"), [], "k")
    assert entry["tool"].startswith(f"cartoagent {__version__}")


def test_what_is_not_stored(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    path = shapes.files(fx.root)["checked"]
    good = state_of(fx, claims, "c_red")

    def refused(match, claim="c_red", note="Read.", by="agent", now=NOW, state=good, cleared=(), key="k"):
        with pytest.raises(UserFixableError, match=match):
            C.record_check(fx.root, claim, note, by, now, state, list(cleared), key, tool=TOOL)
        assert not path.exists()

    refused("a note is required", note="  ")
    refused("a note is required", note=None)
    refused("not one of agent, user", by="reviewer")
    refused("must match", claim="c red")
    refused("date", now="")
    refused("no key", key="")
    refused("status 'proven'", state=dict(good, status="proven"))
    refused("no 'figures'", state={k: v for k, v in good.items() if k != "figures"})
    refused("must be a mapping", state=None)
    refused("cannot clear 'not-clean'",
            cleared=[{"kind": "not-clean", "what": "common/03-flow/notebooks/flow.ipynb", "was": None, "now": None}])
    refused("cannot clear 'number-gone'",
            cleared=[{"kind": "number-gone", "what": "share_a", "was": "0.500", "now": None}])
    refused("unknown kind", cleared=[{"kind": "something", "what": "x", "was": None, "now": None}])
    with pytest.raises(UserFixableError, match="a note is required"):
        C.record_removed(fx.root, "c_old", "", "agent", NOW)
    with pytest.raises(UserFixableError, match="not one of agent, user"):
        C.record_removed(fx.root, "c_old", "Gone.", "someone", NOW)
    assert not path.exists()


def test_a_file_that_was_changed_by_hand_is_not_written_over(tmp_path):
    fx = S.fixture_summary(tmp_path)
    claims = C.load(fx.claims)
    C.record_check(fx.root, "c_red", "First.", "agent", NOW, state_of(fx, claims, "c_red"), [], "k1", tool=TOOL)
    path = shapes.files(fx.root)["checked"]
    obj = json.loads(path.read_text())
    obj["claims"]["c_red"]["checks"][0]["by"] = "nobody"
    broken = json.dumps(obj)
    path.write_text(broken)
    with pytest.raises(UserFixableError, match="'by' is 'nobody'"):
        C.load_checked(fx.root)
    with pytest.raises(UserFixableError, match="report recheck"):
        C.record_check(fx.root, "c_red", "Second.", "agent", NOW, state_of(fx, claims, "c_red"), [], "k2",
                       tool=TOOL)
    with pytest.raises(UserFixableError):
        C.record_removed(fx.root, "c_old", "Gone.", "agent", NOW)
    assert path.read_text() == broken
    path.write_text("{not json")
    with pytest.raises(UserFixableError, match="cannot read"):
        C.load_checked(fx.root)


def test_a_figure_may_have_a_short_name_for_use_inside_a_sentence(tmp_path):
    """`figures: ID: short:` is how a sentence names the figure. {{item:ID}} is then shown as those words, linked
    to the figure, on the Report as on the Front page; without it the whole title is put into the sentence."""
    import importlib
    RD = importlib.import_module("cartoagent.report.render")
    from cartoagent.report import collect
    fx = S.fixture_summary(tmp_path)
    words = yaml.safe_load(fx.claims.read_text())
    words["figures"]["panel"]["short"] = "the panel of both tiles"
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    assert shapes.claims_problems(words) == []
    got = C.load(fx.claims)
    assert got["figures"]["panel"]["short"] == "the panel of both tiles" and "short" not in got["figures"]["tiles"]
    item = collect._item({"id": "panel", "kind": "image", "path": "items/01-panel/results/panel.panel.png"},
                         got["figures"]["panel"], fx.root)
    assert item["short"] == "the panel of both tiles" and item["title"] == "Both tiles"
    ctx = RD.Ctx({}, None, {"panel": item, "plain": {"id": "plain", "kind": "image", "title": "A <long> title"}}, {})
    assert ctx.item("panel") == '<a href="#item-panel" data-open="panel">the panel of both tiles</a>'
    assert ctx.item("plain") == '<a href="#item-plain" data-open="plain">A &lt;long&gt; title</a>'
    assert RD.inline("See {{item:panel}}.", ctx) == ('See <a href="#item-panel" data-open="panel">the panel of both '
                                                    "tiles</a>.")
