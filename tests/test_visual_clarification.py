"""M1.56H10 — visual assisted fabrication and project clarifications.

These tests use the REAL Sarsfield evidence pack (crops produced by M1.56H5/H6/H9,
each verified against its source SHA and its own crop SHA) and a LOCAL JSON store
in a temporary directory outside the repository.

What is proven here:

  * the evidence pack is real and tamper-refusing;
  * the five questions are the five real subjects and are not duplicates;
  * a one-click fabricator answer is recorded as a fabricator interpretation,
    updates only the preliminary model, and never becomes an approval;
  * an engineering share link is scoped, role-limited, expiring and revocable;
  * a conflicting answer preserves both values and requires review;
  * a source revision supersedes the decision, preserves it in history and
    refuses to re-issue from stale crops;
  * no path in this milestone releases fabrication.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import pathlib
import shutil

import pytest

from app.visual_clarification.domain import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    CATEGORY_2,
    CATEGORY_3,
    CHECK_BLOCKED,
    CHECK_RESOLVED,
    ClarificationRefused,
    IDENTITY_UNVERIFIED_LINK,
    PROJECT_SARSFIELD,
    READINESS_AWAITING_ENGINEER,
    READINESS_CONFLICTED,
    REFUSAL_CLARIFICATION_CLOSED,
    REFUSAL_CLARIFICATION_NOT_EDITABLE,
    REFUSAL_EVIDENCE_PACK_INVALID,
    REFUSAL_OPTION_NOT_FOUND,
    REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING,
    REFUSAL_RESPONSE_TEXT_REQUIRED,
    REFUSAL_ROLE_NOT_PERMITTED,
    REFUSAL_SHARE_TOKEN_CLOSED,
    REFUSAL_SHARE_TOKEN_EXPIRED,
    REFUSAL_SHARE_TOKEN_ROLE_MISMATCH,
    REFUSAL_SOURCE_REVISION_UNCHANGED,
    ROLE_DESIGNER,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    STATUS_ACCEPTED,
    STATUS_DRAFT,
    STATUS_REJECTED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SUPERSEDED,
)
from app.visual_clarification.evidence import EvidencePack, sha256_file
from app.visual_clarification.service import ClarificationService
from app.visual_clarification.store import Store, state_digest

UTC = datetime.timezone.utc
STRUCTURAL = "a006-design-structural-38958"
STRUCTURAL_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


class Clock:
    def __init__(self) -> None:
        self.now = datetime.datetime(2026, 11, 4, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime.datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now = self.now + datetime.timedelta(**kwargs)


@pytest.fixture(scope="module")
def pack() -> EvidencePack:
    return EvidencePack.load()


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def service(pack: EvidencePack, tmp_path: pathlib.Path, clock: Clock
            ) -> ClarificationService:
    store = Store(PROJECT_SARSFIELD, tmp_path / "store")
    return ClarificationService(store, pack, clock=clock)


def by_component(service: ClarificationService, component: str):
    matches = [item for item in service.list_clarifications()
               if item.component == component]
    assert len(matches) == 1
    return matches[0]


# ======================================================================================
# 1. Real evidence
# ======================================================================================
def test_evidence_pack_is_real_and_every_crop_verifies(pack):
    assert len(pack.ids()) == 25
    assert set(pack.sources) == {
        "a006-design-architectural-a1-160318",
        "a006-design-architectural-a3-160318",
        "a006-design-structural-38958",
    }
    assert pack.sources["a006-design-structural-38958"]["sha256"] == STRUCTURAL_SHA
    for evidence_id in pack.ids():
        ref = pack.ref(evidence_id)
        assert len(ref.source_sha256) == 64
        assert len(ref.crop_sha256) == 64
        data = pack.crop_bytes(evidence_id)
        assert data.startswith(b"\x89PNG\r\n\x1a\n")
        assert sha256_file(pack.crop_path(evidence_id)) == ref.crop_sha256
        assert ref.document_name
        assert ref.drawing_number
        assert ref.revision


def test_registered_source_bytes_verify_when_present(pack):
    checked = pack.verify_external_sources()
    if not checked:
        pytest.skip("the registered Sarsfield PDFs are not present locally")
    assert STRUCTURAL in checked
    assert sha256_file(checked[STRUCTURAL]) == STRUCTURAL_SHA


def test_category_1_items_are_derived_and_kept_separate(service):
    overview = service.overview()
    assert len(overview["resolved_items"]) >= 2
    authorities = {item["authority"] for item in overview["resolved_items"]}
    assert authorities <= {"AI_AWAITING_REVIEW", "DERIVED_BY_STEELSPEC"}
    assert "AI_AWAITING_REVIEW" not in {
        decision.authority_state for decision in service.all_decisions()}


def test_b6_crops_carry_their_exact_drawing_address(pack):
    s101 = pack.ref("B6-S101-PLAN")
    s102 = pack.ref("B6-S102-PLAN")
    assert (s101.drawing_number, s101.page_number, s101.revision) == ("S101", 4, "F")
    assert (s102.drawing_number, s102.page_number, s102.revision) == ("S102", 5, "F")
    assert s101.source_id == s102.source_id == STRUCTURAL
    assert s101.source_sha256 == s102.source_sha256 == STRUCTURAL_SHA
    assert s101.crop_sha256 != s102.crop_sha256


def test_evidence_pack_refuses_a_tampered_crop(pack, tmp_path):
    copied = tmp_path / "pack"
    shutil.copytree(pack.directory, copied)
    target = copied / "crops" / "B6-S101-PLAN.png"
    data = bytearray(target.read_bytes())
    data[-1] ^= 0xFF
    target.write_bytes(bytes(data))
    with pytest.raises(ClarificationRefused) as refused:
        EvidencePack.load(copied / "manifest.json")
    assert refused.value.code == REFUSAL_EVIDENCE_PACK_INVALID


def test_evidence_pack_refuses_a_changed_source_sha(tmp_path, pack):
    copied = tmp_path / "pack2"
    shutil.copytree(pack.directory, copied)
    manifest_path = copied / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["sources"][STRUCTURAL]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ClarificationRefused) as refused:
        EvidencePack.load(manifest_path)
    assert refused.value.code == REFUSAL_EVIDENCE_PACK_INVALID


# ======================================================================================
# 2. The real question set
# ======================================================================================
def test_the_five_real_subjects_and_roles(service):
    clarifications = service.list_clarifications()
    assert [item.component for item in clarifications] == [
        "B6", "B5", "B14", "ST2", "DETAIL31"]
    assert [item.category for item in clarifications] == [
        CATEGORY_2, CATEGORY_2, CATEGORY_2, CATEGORY_3, CATEGORY_3]
    assert [item.intended_role for item in clarifications] == [
        ROLE_FABRICATOR, ROLE_FABRICATOR, ROLE_FABRICATOR, ROLE_ENGINEER,
        ROLE_DESIGNER]
    assert all(item.status == STATUS_DRAFT for item in clarifications)
    assert all(item.evidence_ids for item in clarifications)
    assert all(item.options for item in clarifications)
    for item in clarifications:
        assert any(option.is_not_sure or option.response_kind == "REFER_TO_ENGINEER"
                   for option in item.options)


def test_questions_do_not_ask_for_printed_information(service):
    b6 = by_component(service, "B6")
    b5 = by_component(service, "B5")
    b14 = by_component(service, "B14")
    st2 = by_component(service, "ST2")
    d31 = by_component(service, "DETAIL31")
    assert "250PFC" not in b6.question
    assert "250UB31" not in b5.question
    assert "150UB18" not in b14.question
    assert "250PFC" in st2.question  # states the printed architectural note
    assert "no structural member mark" in st2.question.lower()
    assert "does not identify the stair" in d31.question.lower()
    assert b6.suggested_option_id is None
    assert b14.suggested_option_id is None


def test_composer_is_idempotent_and_prevents_duplicate_questions(service):
    first = service.list_clarifications()
    assert service.compose_all() == ()
    assert [item.clarification_id for item in service.list_clarifications()] == \
        [item.clarification_id for item in first]
    assert len(service.list_clarifications()) == 5


# ======================================================================================
# 3. One-click fabricator review
# ======================================================================================
def test_one_click_fabricator_answer_updates_only_the_preliminary_model(service):
    b6 = by_component(service, "B6")
    before = service.overview()["components"]
    before_b6 = next(item for item in before if item["component_id"] == "B6")
    assert before_b6["readiness"] == "AWAITING_FABRICATOR_CONFIRMATION"

    result = service.respond_as_owner(
        b6.clarification_id, "SEPARATE-MEMBERS",
        "Separate beams either side of the roof band.")

    assert result.clarification.status == STATUS_ACCEPTED
    assert result.decision.authority_state == AUTHORITY_FABRICATOR_INTERPRETATION
    assert result.decision.approval_status == "NOT_AN_APPROVAL"
    assert result.decision.fabrication_authority == "NONE"
    assert result.decision.respondent_role == ROLE_FABRICATOR
    assert result.decision.identity_status == "LOCAL_PROJECT_OWNER"
    assert result.decision.free_text == "Separate beams either side of the roof band."
    assert result.model_after["facts"]["physical_arrangement"]["value"] == \
        "SEPARATE_MEMBERS"
    assert result.model_after["facts"]["physical_arrangement"]["authority"] == \
        AUTHORITY_FABRICATOR_INTERPRETATION
    assert result.model_after["readiness"] == READINESS_AWAITING_ENGINEER
    assert result.model_after["fabrication_ready"] is False
    assert "b6-physical-arrangement" in result.invalidated_checks
    assert result.model_after["checks"]["b6-fabrication-release"] == CHECK_BLOCKED
    assert result.model_after["checks"]["b6-length-cut"] == CHECK_BLOCKED
    service.assert_no_release()


def test_fabricator_response_cannot_carry_engineer_authority(service):
    b6 = by_component(service, "B6")
    result = service.respond_as_owner(b6.clarification_id, "SAME-CONTINUOUS")
    assert result.decision.authority_state != AUTHORITY_ENGINEER_CONFIRMATION
    assert result.decision.approval_status == "NOT_AN_APPROVAL"
    assert result.decision.fabrication_authority == "NONE"
    for component in service.overview()["components"]:
        assert component["fabrication_ready"] is False
        assert component["readiness"] != "APPROVED_FOR_RELEASE"


def test_not_sure_routes_the_same_question_to_an_engineer_without_a_duplicate(service):
    b6 = by_component(service, "B6")
    result = service.respond_as_owner(b6.clarification_id, "NOT-SURE-ENGINEER",
                                      "Site condition is unclear.")
    assert result.clarification.status == STATUS_ROUTED_TO_ENGINEER
    assert result.clarification.intended_role == ROLE_ENGINEER
    assert result.share_token and result.share_path.startswith("/share/")
    assert result.decision.authority_state == AUTHORITY_REFERRAL
    assert result.decision.approval_status == "NOT_AN_APPROVAL"
    assert len(service.list_clarifications()) == 5
    assert service.get_clarification(b6.clarification_id).evidence_ids == \
        b6.evidence_ids
    assert result.model_after["facts"]["physical_arrangement"]["value"] is None
    service.assert_no_release()


def test_reissue_link_does_not_open_a_draft(service):
    b6 = by_component(service, "B6")
    with pytest.raises(ClarificationRefused) as refused:
        service.reissue_link(b6.clarification_id)
    assert refused.value.code == REFUSAL_CLARIFICATION_NOT_EDITABLE


def test_owner_queue_skips_questions_the_owner_cannot_answer(service):
    assert service.overview()["current_clarification_id"] == "CLR-0001"
    st2 = by_component(service, "ST2")
    service.send(st2.clarification_id)
    # Sending an engineer question does not put it in the owner's answer queue.
    assert service.overview()["current_clarification_id"] == "CLR-0001"
    b6 = by_component(service, "B6")
    service.respond_as_owner(b6.clarification_id, "NOT-SURE-ENGINEER")
    # The B6 referral is now with an engineer; B5 is the next owner-actionable one.
    assert service.overview()["current_clarification_id"] == "CLR-0002"


def test_referred_fabricator_question_answered_by_an_engineer_becomes_engineer_confirmation(service):
    b6 = by_component(service, "B6")
    referral = service.respond_as_owner(b6.clarification_id, "NOT-SURE-ENGINEER")
    assert referral.share_token
    result = service.respond_with_token(
        referral.share_token, "SEPARATE-MEMBERS",
        "Engineer confirms separate members.", "Engineer A")
    assert result.decision.respondent_role == ROLE_ENGINEER
    assert result.decision.authority_state == AUTHORITY_ENGINEER_CONFIRMATION
    assert result.decision.approval_status == "NOT_AN_APPROVAL"
    assert result.model_after["facts"]["physical_arrangement"]["authority"] == \
        AUTHORITY_ENGINEER_CONFIRMATION
    assert result.model_after["fabrication_ready"] is False
    service.assert_no_release()


def test_owner_cannot_answer_an_engineering_question(service):
    st2 = by_component(service, "ST2")
    with pytest.raises(ClarificationRefused) as refused:
        service.respond_as_owner(st2.clarification_id, "CONFIRM-ARCHITECTURAL-NOTE")
    assert refused.value.code == REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING
    assert service.get_clarification(st2.clarification_id).decision_ids == ()


def test_closed_question_refuses_a_second_response(service):
    b6 = by_component(service, "B6")
    service.respond_as_owner(b6.clarification_id, "SEPARATE-MEMBERS")
    with pytest.raises(ClarificationRefused) as refused:
        service.respond_as_owner(b6.clarification_id, "SAME-CONTINUOUS")
    assert refused.value.code == REFUSAL_CLARIFICATION_CLOSED


# ======================================================================================
# 4. Share links and engineering clarification
# ======================================================================================
def test_share_link_is_scoped_and_records_an_unverified_link_holder(service):
    st2 = by_component(service, "ST2")
    sent, token, path = service.send(st2.clarification_id, "Engineer A")
    assert sent.status == "SENT"
    assert path == f"/share/{token}"
    view = service.share_view(token)
    assert view.clarification.clarification_id == st2.clarification_id
    assert view.role == ROLE_ENGINEER
    assert service.get_clarification(st2.clarification_id).status == "VIEWED"
    result = service.respond_with_token(
        token, "CONFIRM-ARCHITECTURAL-NOTE",
        "C-07.74's 250PFC note is the design basis.", "Engineer A")
    assert result.decision.respondent_role == ROLE_ENGINEER
    assert result.decision.identity_status == IDENTITY_UNVERIFIED_LINK
    assert result.decision.authority_state == AUTHORITY_ENGINEER_CONFIRMATION
    assert result.decision.approval_status == "NOT_AN_APPROVAL"
    assert result.model_after["facts"]["structural_design_basis"]["value"] == \
        "ARCHITECTURAL_250PFC_CONFIRMED_BY_ENGINEER"
    assert result.model_after["checks"]["st2-formal-approval"] == CHECK_BLOCKED
    assert result.model_after["readiness"] == READINESS_AWAITING_ENGINEER
    assert result.model_after["fabrication_ready"] is False
    service.assert_no_release()


def test_closed_share_token_stays_viewable_but_cannot_respond(service):
    st2 = by_component(service, "ST2")
    _sent, token, _path = service.send(st2.clarification_id)
    service.respond_with_token(token, "CONFIRM-ARCHITECTURAL-NOTE", "ok")
    view = service.share_view(token)
    assert view.clarification.status == STATUS_ACCEPTED
    with pytest.raises(ClarificationRefused) as refused:
        service.respond_with_token(token, "CONFIRM-ARCHITECTURAL-NOTE", "again")
    assert refused.value.code == REFUSAL_SHARE_TOKEN_CLOSED


def test_share_token_can_be_revoked(service):
    b6 = by_component(service, "B6")
    sent, token, _path = service.send(b6.clarification_id)
    service.revoke_token(sent.token_ids[-1])
    with pytest.raises(ClarificationRefused) as refused:
        service.share_view(token)
    assert refused.value.code == "SHARE_TOKEN_REVOKED"


def test_share_token_expires(service, clock):
    b6 = by_component(service, "B6")
    _sent, token, _path = service.send(b6.clarification_id)
    clock.advance(days=8)
    with pytest.raises(ClarificationRefused) as refused:
        service.share_view(token)
    assert refused.value.code == REFUSAL_SHARE_TOKEN_EXPIRED


def test_share_token_role_mismatch_is_refused(service):
    st2 = by_component(service, "ST2")
    sent, _token, _path = service.send(st2.clarification_id)
    state = service.store.load()
    _token_id, plaintext, _p = service._issue_token(
        state, sent, ROLE_FABRICATOR, "", 3600)
    service.store.save(state)
    with pytest.raises(ClarificationRefused) as refused:
        service.share_view(plaintext)
    assert refused.value.code == REFUSAL_SHARE_TOKEN_ROLE_MISMATCH


def test_engineering_need_information_is_review_required_and_applies_nothing(service):
    st2 = by_component(service, "ST2")
    _sent, token, _path = service.send(st2.clarification_id)
    result = service.respond_with_token(
        token, "ST2-NEED-INFO", "Missing foundation detail.", "Engineer A")
    assert result.clarification.status == STATUS_REVIEW_REQUIRED
    assert result.decision.authority_state == AUTHORITY_REFERRAL
    assert result.model_after["facts"]["structural_design_basis"]["value"] is None
    assert result.model_after["fabrication_ready"] is False


def test_answer_that_requires_free_text_is_refused_without_it(service):
    d31 = by_component(service, "DETAIL31")
    _sent, token, _path = service.send(d31.clarification_id)
    with pytest.raises(ClarificationRefused) as refused:
        service.respond_with_token(token, "APPLIES-ELSEWHERE", "", "Designer")
    assert refused.value.code == REFUSAL_RESPONSE_TEXT_REQUIRED
    result = service.respond_with_token(
        token, "APPLIES-ELSEWHERE", "The lower-level entry stair.", "Designer")
    assert result.clarification.status == STATUS_ACCEPTED
    assert result.model_after["facts"]["applicability"]["value"] == "OTHER_LOCATION"


# ======================================================================================
# 5. Conflicts
# ======================================================================================
def test_conflicting_applicability_preserves_both_values_and_requires_review(service):
    d31 = by_component(service, "DETAIL31")
    _sent, token, _path = service.send(d31.clarification_id)
    result = service.respond_with_token(
        token, "APPLIES-ST2", "I believe this is the exterior stair balustrade.",
        "Designer A")
    assert result.conflict is True
    assert result.clarification.status == STATUS_REVIEW_REQUIRED
    assert result.decision.conflict_status == "PRINTED_EVIDENCE_DISAGREES"
    assert result.decision.authority_state == AUTHORITY_CONFLICTED
    assert "Applies to ST2" in result.decision.chosen_option_label
    assert result.model_after["facts"]["applicability"]["value"] is None
    assert result.model_after["readiness"] == READINESS_CONFLICTED
    assert result.model_after["conflicts"]
    assert result.model_after["fabrication_ready"] is False
    # The decision still carries the exact evidence the recipient saw.
    assert result.decision.evidence_snapshot
    assert any(item["evidence_id"] == "D31-OVERALL"
               for item in result.decision.evidence_snapshot)
    # A conflict can be escalated, and escalation still does not apply the value.
    escalated, _new_token, _new_path = service.escalate(
        d31.clarification_id, "Designer and printed evidence disagree.")
    assert escalated.status == STATUS_ROUTED_TO_ENGINEER
    assert service.get_clarification(d31.clarification_id).status == \
        STATUS_ROUTED_TO_ENGINEER
    assert service.overview()["components"][4]["conflicts"]
    service.assert_no_release()


# ======================================================================================
# 6. Revision supersession
# ======================================================================================
def test_source_revision_supersedes_the_decision_and_refuses_to_reissue_from_stale_crops(
        service):
    b6 = by_component(service, "B6")
    result = service.respond_as_owner(b6.clarification_id, "SEPARATE-MEMBERS")
    decision_id = result.decision.decision_id
    old_status = service.get_clarification(b6.clarification_id).status
    assert old_status == STATUS_ACCEPTED

    summary = service.supersede_for_revision(
        STRUCTURAL, "f" * 64, "Structural set reissued for building consent.")
    assert summary["reissue_required"] is True
    assert summary["new_draft_created"] is False
    assert b6.clarification_id in summary["superseded_clarifications"]
    assert decision_id in summary["superseded_decisions"]
    assert "B5" in {service.get_clarification(cid).component
                    for cid in summary["superseded_clarifications"]}
    assert "DETAIL31" in {service.get_clarification(cid).component
                          for cid in summary["superseded_clarifications"]}
    assert "ST2" not in {service.get_clarification(cid).component
                         for cid in summary["superseded_clarifications"]}

    superseded = service.get_clarification(b6.clarification_id)
    assert superseded.status == STATUS_SUPERSEDED
    decision = service.get_decision(decision_id)
    assert decision.review_status == STATUS_SUPERSEDED
    assert "preserved in the history" in " ".join(decision.notes)
    assert decision.chosen_option_label == "Separate members"

    b6_component = service.overview()["components"][0]
    assert b6_component["readiness"] == "BLOCKED_INCOMPLETE"
    assert service.compose_all() == ()
    assert len(service.list_clarifications()) == 5
    with pytest.raises(ClarificationRefused) as refused:
        service.supersede_for_revision(STRUCTURAL, "f" * 64)
    assert refused.value.code == REFUSAL_SOURCE_REVISION_UNCHANGED


# ======================================================================================
# 7. Provenance, editing, storage
# ======================================================================================
def test_decision_provenance_is_complete(service):
    b6 = by_component(service, "B6")
    result = service.respond_as_owner(b6.clarification_id, "SEPARATE-MEMBERS")
    decision = result.decision
    assert decision.clarification_id == b6.clarification_id
    assert decision.project_id == PROJECT_SARSFIELD
    assert decision.component == "B6"
    assert decision.source_id == STRUCTURAL
    assert decision.source_sha256 == STRUCTURAL_SHA
    assert decision.revision == "F"
    assert decision.source_document == "38958_60 Sarsfield Structural drawings.pdf"
    assert decision.question == b6.question
    assert set(decision.options_offered) == {option.option_id for option in b6.options}
    assert decision.evidence_snapshot
    for item in decision.evidence_snapshot:
        assert len(item["crop_sha256"]) == 64
        assert len(item["source_sha256"]) == 64
        assert item["drawing_number"]
        assert item["page_number"]
        assert item["revision"]
    assert decision.model_before["facts"]["physical_arrangement"]["value"] is None
    assert decision.model_after["facts"]["physical_arrangement"]["value"] == \
        "SEPARATE_MEMBERS"
    assert decision.downstream_components_affected == ("B6",)
    assert decision.approval_status == "NOT_AN_APPROVAL"
    assert decision.fabrication_authority == "NONE"
    assert decision.model_after["readiness"] == result.model_after["readiness"]


def test_draft_can_be_edited_but_a_sent_question_cannot(service):
    b6 = by_component(service, "B6")
    options_before = b6.options
    evidence_before = b6.evidence_ids
    edited = service.edit_question(
        b6.clarification_id,
        "B6 appears on S101 and S102. Is it one physical member?",
        "The mark is a type designation and does not prove continuity.")
    assert edited.question.startswith("B6 appears")
    assert edited.options == options_before
    assert edited.evidence_ids == evidence_before
    service.send(b6.clarification_id)
    with pytest.raises(ClarificationRefused) as refused:
        service.edit_question(b6.clarification_id, "Rewritten after sending")
    assert refused.value.code == REFUSAL_CLARIFICATION_NOT_EDITABLE


def test_store_must_live_outside_the_repository(tmp_path):
    repo = pathlib.Path(__file__).resolve().parents[1]
    with pytest.raises(ValueError):
        Store(PROJECT_SARSFIELD, repo / "artifacts" / "h10-state")


def test_store_detects_tampering(service):
    state = service.store.load()
    state["model"]["statement"] = "tampered"
    # Bypass save's digest so the file on disk carries a bad digest.
    service.store.path.write_text(json.dumps(state))
    with pytest.raises(ValueError):
        service.overview()


def test_unknown_option_is_refused(service):
    b6 = by_component(service, "B6")
    with pytest.raises(ClarificationRefused) as refused:
        service.respond_as_owner(b6.clarification_id, "MADE-UP")
    assert refused.value.code == REFUSAL_OPTION_NOT_FOUND


def test_no_path_produces_an_approval_or_release(service):
    # Fabricator answer, engineer answer, and a conflict.
    b6 = by_component(service, "B6")
    service.respond_as_owner(b6.clarification_id, "SEPARATE-MEMBERS")
    st2 = by_component(service, "ST2")
    _s, token, _p = service.send(st2.clarification_id)
    service.respond_with_token(token, "CONFIRM-ARCHITECTURAL-NOTE", "Confirmed.")
    d31 = by_component(service, "DETAIL31")
    _s, token2, _p = service.send(d31.clarification_id)
    service.respond_with_token(token2, "APPLIES-ST2", "Perhaps ST2.", "Designer")
    service.assert_no_release()
    for decision in service.all_decisions():
        assert decision.approval_status == "NOT_AN_APPROVAL"
        assert decision.fabrication_authority == "NONE"
    assert service.overview()["fabrication_released"] == 0
