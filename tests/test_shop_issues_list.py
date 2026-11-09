import json

import pytest

from app.cad_engine import shop_issues_list as S

ROLES = S.RoleList.of("Blair Ashton")


def _issue(field="quantity", **kw):
    base = dict(title="t", question="q", entity="B2", field=field, why_blocking="w",
                options=(("A", "a"), ("B", "b")), source="test", kind="k")
    base.update(kw)
    return S.new_issue(**base)


# ---- routing -------------------------------------------------------------
def test_chads_ownership_decisions():
    assert S.route_owner("quantity") == S.OWNER_FABRICATOR
    assert S.route_owner("mark_scheme") == S.OWNER_FABRICATOR
    assert S.route_owner("fabrication_mark") == S.OWNER_FABRICATOR


def test_design_facts_route_to_engineer():
    for f in ("section", "grade", "length", "bolt_grade", "bolt_size", "stair_geometry", "member_type"):
        assert S.route_owner(f) == S.OWNER_ENGINEER


def test_unknown_field_is_unresolved_not_guessed():
    assert S.route_owner("something_new") == S.OWNER_UNRESOLVED
    assert S.route_owner("") == S.OWNER_UNRESOLVED
    assert S.route_owner(None) == S.OWNER_UNRESOLVED


def test_owner_cannot_contradict_routing():
    with pytest.raises(S.IssueError) as e:
        _issue("quantity", owner=S.OWNER_ENGINEER)
    assert e.value.code == "ISSUE_OWNER_CONFLICT"


def test_owner_can_be_set_for_unresolved_field():
    i = _issue("something_new", owner=S.OWNER_ENGINEER)
    assert i.owner == S.OWNER_ENGINEER


# ---- issue construction -----------------------------------------------------
def test_incomplete_issue_refused():
    with pytest.raises(S.IssueError) as e:
        _issue(question=" ")
    assert e.value.code == "ISSUE_INCOMPLETE"


def test_duplicate_option_keys_refused():
    with pytest.raises(S.IssueError) as e:
        _issue(options=(("A", "a"), ("A", "again")))
    assert e.value.code == "ISSUE_OPTIONS_DUPLICATE"


def test_issue_id_is_deterministic():
    assert _issue().issue_id == _issue().issue_id
    assert _issue().issue_id != _issue(kind="other").issue_id
    assert _issue().issue_id.startswith("ISS-")


# ---- answering ---------------------------------------------------------------
def test_blair_on_role_list_is_authoritative_on_fabricator_issue():
    i = S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES, answered_at="2026-11-10")
    assert i.status == S.STATUS_ANSWERED
    assert i.standing == S.STANDING_AUTHORITATIVE
    assert i.answers[0].identity_status == S.IDENTITY_ROLE_LIST


def test_name_match_ignores_case_and_spacing():
    i = S.record_answer(_issue(), answered_by="  blair   ASHTON ", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES)
    assert i.standing == S.STANDING_AUTHORITATIVE


def test_fabricator_not_on_list_is_recorded_only():
    i = S.record_answer(_issue(), answered_by="Someone Else", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES)
    assert i.status == S.STATUS_ANSWERED
    assert i.standing == S.STANDING_RECORDED_ONLY


def test_empty_role_list_makes_nothing_authoritative():
    i = S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="A", roles=S.RoleList())
    assert i.standing == S.STANDING_RECORDED_ONLY


def test_engineer_tap_is_recorded_never_authoritative():
    iss = _issue("bolt_grade")
    i = S.record_answer(iss, answered_by="Engineer", claimed_role="ENGINEER",
                        answer_key="A", roles=ROLES)
    assert i.status == S.STATUS_ANSWERED
    assert i.standing == S.STANDING_RECORDED_ONLY


def test_engineer_cannot_become_authoritative_even_if_named_on_list():
    roles = S.RoleList.of("Engineer")
    i = S.record_answer(_issue("bolt_grade"), answered_by="Engineer", claimed_role="ENGINEER",
                        answer_key="A", roles=roles)
    assert i.standing == S.STANDING_RECORDED_ONLY


def test_role_list_identity_cannot_be_claimed_by_non_fabricator():
    with pytest.raises(S.IssueError) as e:
        S.record_answer(_issue("bolt_grade"), answered_by="Engineer", claimed_role="ENGINEER",
                        answer_key="A", roles=ROLES, identity_status=S.IDENTITY_ROLE_LIST)
    assert e.value.code == "ANSWER_IDENTITY_INVALID"


def test_fabricator_on_design_fact_is_referred_not_applied():
    i = S.record_answer(_issue("section"), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES)
    assert i.status == S.STATUS_REFERRED
    assert i.standing == S.STANDING_NONE
    assert len(i.answers) == 1 and i.answers[0].applied is False  # kept in the history


def test_unresolved_issue_is_never_applied():
    i = S.record_answer(_issue("something_new"), answered_by="Blair Ashton",
                        claimed_role="FABRICATOR", answer_key="A", roles=ROLES)
    assert i.status == S.STATUS_REFERRED


def test_external_respondent_is_referred():
    i = S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES, identity_status=S.IDENTITY_EXTERNAL)
    assert i.status == S.STATUS_REFERRED
    assert i.standing == S.STANDING_NONE


def test_user_confirmation_is_recorded_only():
    iss = _issue("roof_pitch_match")
    assert iss.owner == S.OWNER_USER
    i = S.record_answer(iss, answered_by="Chad", claimed_role="USER", answer_key="A", roles=ROLES)
    assert i.status == S.STATUS_ANSWERED and i.standing == S.STANDING_RECORDED_ONLY


def test_answer_must_be_an_option_or_other_with_note():
    with pytest.raises(S.IssueError) as e:
        S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="Z", roles=ROLES)
    assert e.value.code == "ANSWER_NOT_AN_OPTION"
    with pytest.raises(S.IssueError) as e:
        S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="OTHER", roles=ROLES)
    assert e.value.code == "ANSWER_NOTE_REQUIRED"
    ok = S.record_answer(_issue(), answered_by="Blair Ashton", claimed_role="FABRICATOR",
                         answer_key="OTHER", roles=ROLES, note="we use a 1-per-mark scheme")
    assert ok.status == S.STATUS_ANSWERED


def test_missing_answerer_and_bad_role_refused():
    with pytest.raises(S.IssueError):
        S.record_answer(_issue(), answered_by=" ", claimed_role="FABRICATOR", answer_key="A", roles=ROLES)
    with pytest.raises(S.IssueError):
        S.record_answer(_issue(), answered_by="x", claimed_role="BOSS", answer_key="A", roles=ROLES)


def test_answering_does_not_mutate_and_keeps_history():
    first = _issue()
    second = S.record_answer(first, answered_by="Blair Ashton", claimed_role="FABRICATOR",
                             answer_key="A", roles=ROLES)
    assert first.answers == () and first.status == S.STATUS_OPEN
    third = S.record_answer(second, answered_by="Blair Ashton", claimed_role="FABRICATOR",
                            answer_key="B", roles=ROLES)
    assert [a.answer_key for a in third.answers] == ["A", "B"]
    assert third.current_answer.answer_key == "B"


def test_withdrawn_issue_refuses_answers():
    w = S.withdraw(_issue())
    with pytest.raises(S.IssueError) as e:
        S.record_answer(w, answered_by="Blair Ashton", claimed_role="FABRICATOR",
                        answer_key="A", roles=ROLES)
    assert e.value.code == "ISSUE_WITHDRAWN"


def test_answer_cannot_be_an_approval_or_permission():
    base = dict(issue_id="i", answered_by="x", claimed_role="FABRICATOR", identity_status="NOT_RECORDED",
                answer_key="A", note="", answered_at="", standing="NONE", applied=False)
    for bad in (dict(approval_status="APPROVED"), dict(fabrication_permission_granted=True),
                dict(changes_design_value=True)):
        with pytest.raises(S.IssueError) as e:
            S.Answer(**base, **bad)
        assert e.value.code == "ANSWER_CANNOT_APPROVE"


# ---- summary ---------------------------------------------------------------
def test_summary_counts_and_package_status_never_changes():
    a = _issue("quantity", kind="1")
    b = _issue("bolt_grade", kind="2")
    c = _issue("section", kind="3", blocking=False)
    a = S.record_answer(a, answered_by="Blair Ashton", claimed_role="FABRICATOR", answer_key="A", roles=ROLES)
    b = S.record_answer(b, answered_by="Engineer", claimed_role="ENGINEER", answer_key="A", roles=ROLES)
    s = S.summarise([a, b, c])
    assert s["total"] == 3 and s["waiting"] == 1 and s["blocking_waiting"] == 0
    assert s["answered_authoritative"] == 1 and s["answered_recorded_only"] == 1
    assert s["package_status"] == "FOR ENGINEER APPROVAL"
    assert s["waiting_by_owner"][S.OWNER_ENGINEER] == 1


def test_withdrawn_not_counted():
    s = S.summarise([S.withdraw(_issue())])
    assert s["total"] == 0


def test_sort_puts_blocking_first_then_owner():
    x = _issue("section", kind="x", blocking=False)
    y = _issue("quantity", kind="y")
    z = _issue("bolt_grade", kind="z")
    order = S.sort_issues([x, y, z])
    assert order[0].owner == S.OWNER_FABRICATOR and order[-1] is x


def test_json_is_deterministic_and_parses():
    items = [_issue(kind="1"), _issue("section", kind="2")]
    a, b = S.issues_as_json(items), S.issues_as_json(list(reversed(items)))
    assert a == b
    assert json.loads(a)["summary"]["package_status"] == "FOR ENGINEER APPROVAL"


# ---- generation from the register ---------------------------------------------
REG = {
    "entries": [
        {"instance": "B2-a", "mark": "B2", "confidence": "HIGH"},
        {"instance": "B16", "mark": "B16", "confidence": "LOW",
         "open_question": "Is B16 a full-height beam?", "evidence_crop": "S101-b16.png"},
        {"instance": "B3-h", "mark": "B3", "confidence": "low"},
    ],
    "roof_pitches": [
        {"roof": "central hip roof", "pitch_deg": 33,
         "status": "PRINTED_ON_ARCHITECTURAL_PLAN_MATCHED_BY_POSITION"},
        {"roof": "lower roofs", "pitch_deg": 8,
         "status": "PRINTED_ON_ARCHITECTURAL_PLAN_LOCATED_NOT_MATCHED_TO_MEMBERS"},
    ],
}


def test_register_generates_end_basis_low_rows_and_pitch():
    issues = S.issues_from_register(REG)
    fields = sorted(i.field for i in issues)
    assert fields == ["end_basis", "reading_confirmation", "reading_confirmation", "roof_pitch_match"]
    owners = {i.field: i.owner for i in issues}
    assert owners["end_basis"] == S.OWNER_FABRICATOR
    assert owners["roof_pitch_match"] == S.OWNER_USER
    b16 = next(i for i in issues if i.entity == "B16")
    assert b16.evidence == ("S101-b16.png",) and "full-height" in b16.question


def test_unmatched_lower_roofs_do_not_become_pitch_questions():
    issues = S.issues_from_register(REG)
    assert not any("8 degrees" in i.title for i in issues)


def test_empty_register_makes_no_end_basis_question():
    assert S.issues_from_register({"entries": []}) == []


def test_observations_route_by_field():
    obs = [dict(entity="connection 17", field="bolt_size", title="M45 bolts?",
                question="Connection 17 shows M45; is that right?", why_blocking="Outside the usual hole table."),
           dict(entity="job", field="quantity", title="How many of each?",
                question="How many times does each detail occur?", why_blocking="No job totals without it.")]
    issues = S.issues_from_observations(obs)
    assert [i.owner for i in issues] == [S.OWNER_ENGINEER, S.OWNER_FABRICATOR]
