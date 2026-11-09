"""
STAGE 7L-U — A HUMAN'S ANSWER TO "WHICH ASSEMBLY DOES THIS MARK BELONG TO?".

WHAT THIS FILE IS
=================
The proof of the assembly-membership decision mechanism: the typed record
(`app.cad_engine.member_assembly_membership_decisions`), the write path that refuses what it may
not hold (`app.production_assembly_memberships` + its repository), the route that carries it, and
the ONE thing an approved decision changes — the derived assembly schedule.

THE POINT OF IT
===============
Membership is established from a member row's own `assembly_reference` and from nothing else. That
rule leaves a real gap: A006's PL032 is captured against assembly `"1"` on a sheet that prints no
allocation table, so the assembly can never be drawn — correctly, but permanently. A decision
settles that, and ONLY that: it resolves a disagreement the evidence records, and it can never
create a relationship no source stated.

WHAT IT DOES NOT DO
===================
It does not resolve PL032's section, does not merge `054X`/`054x`, and does not infer that 041 or
043 belongs to A006. Those are separate decisions, and the tests below show A006 staying blocked
while any one of them is outstanding.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lu-membership.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lu-placeholder-not-a-credential")

import app.drawing_generator.pdf_builder as pdf_builder  # noqa: E402
import app.main as main_module  # noqa: E402
import app.production_assembly_memberships as membership  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    assembly_schedule,
)
from app.cad_engine.member_assembly_membership_decisions import (  # noqa: E402
    DECISION_REJECTED,
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    MemberAssemblyMembershipDecision,
    decisions_from_rows,
    project_membership_decisions,
    validate_membership_decision,
)
from app.cad_engine.member_mark_identities import MemberMarkIdentityDecision  # noqa: E402
from app.cad_engine.member_section_identities import MemberSectionDecision  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
ASSEMBLY = "A006"
SARSFIELD_FILES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)


def _captures() -> tuple[dict, ...]:
    return tuple(page for name in SARSFIELD_FILES
                 for page in json.loads((DATA / name).read_text()))


def _membership(*, mark="PL032", references=("A006", "1"), approved="A006",
                kind=DECISION_RESOLVED_DOCUMENT, page=44, document="doc-fabs",
                revision=0) -> MemberAssemblyMembershipDecision:
    documented = kind == DECISION_RESOLVED_DOCUMENT
    return MemberAssemblyMembershipDecision(
        member_mark=mark, captured_references=tuple(references), decision_kind=kind,
        rationale="the allocation table names A006", review_revision=revision, reviewer="r",
        approved_assembly_reference=approved,
        evidence_document_id=document if documented else None,
        evidence_page=page if documented else None,
    )


def _identity():
    return MemberMarkIdentityDecision(
        candidate_marks=("054X", "054x"), decision_kind=DECISION_RESOLVED_DOCUMENT,
        rationale="r", review_revision=0, reviewer="r", canonical_mark="054X",
        evidence_document_id="doc-fabs", evidence_page=44)


def _section():
    return MemberSectionDecision(
        member_mark="PL032", drawing_token="82X10PL", decision_kind=DECISION_RESOLVED_DOCUMENT,
        rationale="r", review_revision=0, reviewer="r", resolved_section_name="82X10PL",
        evidence_document_id="doc-fabs", evidence_page=44)


def _stub(marks):
    return SimpleNamespace(members=tuple(SimpleNamespace(mark=mark) for mark in marks))


# ======================================================================================
# A. THE DECISION'S SHAPE.
# ======================================================================================
class TestTheDecisionShape:
    def test_a_membership_may_only_be_one_the_captures_already_state(self):
        """THE SAFETY PROPERTY: a decision settles a contested membership and never creates an
        unstated one."""
        with pytest.raises(ValueError, match="never creates an unstated one"):
            validate_membership_decision(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r", member_mark="PL032",
                captured_references=["1"], approved_assembly_reference="A006",
                evidence_document_id="d", evidence_page=44)

    def test_a_resolved_decision_must_name_the_assembly_it_approved(self):
        with pytest.raises(ValueError, match="must name the assembly"):
            validate_membership_decision(
                decision_kind=DECISION_RESOLVED_HUMAN, rationale="r", member_mark="PL032",
                captured_references=["A006", "1"], approved_assembly_reference=None,
                evidence_document_id=None, evidence_page=None)

    def test_a_document_backed_decision_must_cite_its_page(self):
        with pytest.raises(ValueError, match="must name the source document"):
            validate_membership_decision(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r", member_mark="PL032",
                captured_references=["A006", "1"], approved_assembly_reference="A006",
                evidence_document_id=None, evidence_page=None)

    def test_an_unresolved_decision_approves_no_assembly(self):
        with pytest.raises(ValueError, match="must be absent"):
            validate_membership_decision(
                decision_kind=DECISION_UNRESOLVED, rationale="r", member_mark="PL032",
                captured_references=["A006", "1"], approved_assembly_reference="A006",
                evidence_document_id=None, evidence_page=None)

    def test_every_kind_must_carry_a_rationale(self):
        with pytest.raises(ValueError, match="rationale"):
            validate_membership_decision(
                decision_kind=DECISION_RESOLVED_HUMAN, rationale="  ", member_mark="PL032",
                captured_references=["A006", "1"], approved_assembly_reference="A006",
                evidence_document_id=None, evidence_page=None)

    def test_the_provenance_vocabulary_is_the_existing_one(self):
        assert _membership().provenance == "HUMAN_REVIEWED"
        assert _membership(kind=DECISION_RESOLVED_HUMAN).provenance == "HUMAN_SUPPLEMENTED"
        for kind in (DECISION_UNRESOLVED, DECISION_REJECTED):
            assert _membership(kind=kind, approved=None).provenance is None
            assert _membership(kind=kind, approved=None).resolved is False


# ======================================================================================
# B. ONLY AN APPROVAL CHANGES THE SCHEDULE.
# ======================================================================================
class TestOnlyAnApprovalChangesTheSchedule:
    def test_an_unapproved_decision_leaves_the_membership_exactly_as_it_was(self):
        for kind in (DECISION_UNRESOLVED, DECISION_REJECTED):
            schedule = assembly_schedule(ASSEMBLY, _captures(),
                                         memberships=(_membership(kind=kind, approved=None),))
            row = next(r for r in schedule.rows if r.mark == "PL032")
            assert row.approved_membership is None
            assert row.placed is False
            assert row.membership_reason == "CONFLICTING_ASSEMBLY"
            assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_an_approved_decision_places_the_mark_and_the_captures_still_say_otherwise(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), memberships=(_membership(),))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_membership == "A006"
        assert row.membership_decision_kind == DECISION_RESOLVED_DOCUMENT
        assert row.membership_provenance == "HUMAN_REVIEWED"
        assert row.placed is True
        # …and the captured statement is PRESERVED verbatim, beside it.
        assert row.membership_state == "UNRESOLVED"
        assert row.membership_reason == "CONFLICTING_ASSEMBLY"
        assert set(row.stated_assemblies) == {"A006", "1"}

    def test_an_approval_for_another_assembly_places_nothing_here(self):
        """The decision is about A006 as much as about PL032: an approval for a different assembly
        must not place this mark in the one being composed."""
        schedule = assembly_schedule(ASSEMBLY, _captures(),
                                     memberships=(_membership(approved="1"),))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_membership is None
        assert row.placed is False

    def test_a_decision_about_another_mark_leaves_this_one_alone(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(),
                                     memberships=(_membership(mark="054X",
                                                              references=("A006",)),))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_membership is None
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED      # A006 still blocked

    def test_two_approved_decisions_naming_different_assemblies_place_nothing(self):
        """A human contradiction is reported, not resolved by picking one."""
        # The SAME revision: two approvals that contradict each other at one point in time. A
        # later revision is not a contradiction — it is a review that changed its mind.
        first = _membership(approved="A006", revision=1)
        second = _membership(approved="1", revision=1, kind=DECISION_RESOLVED_HUMAN)
        projection = project_membership_decisions((first, second))
        assert projection.conflicting_marks() == (("PL032", ("A006", "1")),)

        schedule = assembly_schedule(ASSEMBLY, _captures(), memberships=(first, second))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_membership is None
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_a_later_revision_is_the_answer_and_the_earlier_record_survives(self):
        first = _membership(approved="1", kind=DECISION_RESOLVED_HUMAN, revision=0)
        second = _membership(approved="A006", revision=1)
        assert first.approved_assembly_reference == "1"      # untouched
        schedule = assembly_schedule(ASSEMBLY, _captures(), memberships=(first, second))
        row = next(r for r in schedule.rows if r.mark == "PL032")
        assert row.approved_membership == "A006"


# ======================================================================================
# C. THE CAPTURES ARE NEVER REWRITTEN.
# ======================================================================================
class TestTheCapturesAreUntouched:
    def test_composing_with_every_decision_leaves_the_fixtures_byte_for_byte(self):
        on_disk = {name: (DATA / name).read_text() for name in SARSFIELD_FILES}
        assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),),
                          sections=(_section(),), memberships=(_membership(),))
        for name in SARSFIELD_FILES:
            assert (DATA / name).read_text() == on_disk[name], name

    def test_a_stored_row_that_does_not_hold_together_is_refused_not_filled_in(self):
        with pytest.raises(ValueError, match="never creates an unstated one"):
            decisions_from_rows([{
                "member_mark": "PL032", "captured_references": ["1"],
                "approved_assembly_reference": "A006", "decision_kind": DECISION_RESOLVED_DOCUMENT,
                "rationale": "r", "review_revision": 0, "reviewer": "r",
                "evidence_document_id": "d", "evidence_page": 44}])

    def test_a_well_formed_row_round_trips(self):
        (decision,) = decisions_from_rows([{
            "id": "m1", "member_mark": "PL032", "captured_references": ["A006", "1"],
            "approved_assembly_reference": "A006", "decision_kind": DECISION_RESOLVED_DOCUMENT,
            "rationale": "r", "review_revision": 3, "reviewer": "r",
            "evidence_document_id": "d", "evidence_page": 44}])
        assert decision.resolved and decision.assembly_reference == "A006"
        assert decision.review_revision == 3


# ======================================================================================
# D. THE WRITE PATH.
# ======================================================================================
class _Store:
    def __init__(self, marks=("PL032", "054X"), documents=("doc-fabs",)):
        self._marks, self._documents = marks, documents

    def member_rows_for_project(self, project_id):
        return [{"mark": mark} for mark in self._marks]

    def project_documents_for_project(self, project_id):
        return [{"id": document} for document in self._documents]


class _Claims:
    def acquire_project_review_claim(self, project_id, reviewer, client=None):
        return SimpleNamespace(claim_token="tok")

    def release_project_review_claim(self, project_id, token, client=None):
        pass


def _evidence(**overrides):
    references = overrides.pop("references", ("A006", "1"))
    def stated(project_id, mark, store):
        return tuple(references)
    return stated


def _record(body, *, store=None, stated=None, decision=None):
    written: dict = {}

    def writer(project_id, **kwargs):
        written.update(kwargs)
        return {"id": "m1", **kwargs}

    out = membership.record_assembly_membership(
        "proj-1", reviewer="reviewer-1", body={"expected_revision": 0, **body},
        store=store if store is not None else _Store(),
        claims=_Claims(),
        decisions=decision if decision is not None else writer,
        stated_references_for=stated if stated is not None else _evidence(),
        head_revision=0,
    )
    return out, written


def _valid_body(**overrides):
    body = {"member_mark": "PL032", "captured_references": ["A006", "1"],
            "approved_assembly_reference": "A006", "decision_kind": DECISION_RESOLVED_DOCUMENT,
            "rationale": "the allocation table names A006",
            "evidence_document_id": "doc-fabs", "evidence_page": 44}
    body.update(overrides)
    return body


class TestTheWritePath:
    def test_a_well_formed_decision_is_written_with_the_servers_own_revision(self):
        out, written = _record(_valid_body())
        assert written["captured_references"] == ["A006", "1"]
        assert written["approved_assembly_reference"] == "A006"
        assert written["review_revision"] == 0            # the server's, not the body's
        assert written["reviewer"] == "reviewer-1"

    @pytest.mark.parametrize("field", ["project_id", "reviewer", "review_revision",
                                       "recorded_at", "id"])
    def test_a_server_owned_field_is_refused_by_name(self, field):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(**{field: "x"}))
        assert raised.value.code == membership.INPUT_REFUSED_SERVER_OWNED_FIELD

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(nonsense=1))
        assert raised.value.code == membership.INPUT_REFUSED_UNKNOWN_FIELD

    def test_a_member_the_project_does_not_have_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(member_mark="NOPE"))
        assert raised.value.code == membership.REFUSED_MEMBER_UNKNOWN

    def test_an_assembly_the_evidence_never_stated_is_refused(self):
        """A claim the cited evidence does not support is not silently accepted."""
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(approved_assembly_reference="A007"))
        assert raised.value.code == membership.INPUT_REFUSED_INVALID_FIELD

    def test_candidates_that_are_not_the_evidences_are_refused(self):
        """The sharpest form: a caller who could name its own candidates could invent a
        disagreement and then approve one side of it."""
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A006", "A007"]))
        assert raised.value.code == membership.REFERENCES_NOT_STATED
        assert "A006" in raised.value.detail and "1" in raised.value.detail

    def test_evidence_from_another_project_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(evidence_document_id="someone-elses-doc"))
        assert raised.value.code == membership.REFUSED_DOCUMENT_NOT_OWNED

    def test_a_stale_revision_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record({"expected_revision": 9, **_valid_body()})
        assert raised.value.code == membership.REFUSED_STALE_REVISION

    def test_unreadable_evidence_is_refused_rather_than_guessed_at(self):
        def unavailable(project_id, mark, store):
            raise membership.MembershipRefused(
                membership.REFUSED_EVIDENCE_UNAVAILABLE, "the project's evidence is unreadable")

        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(), stated=unavailable)
        assert raised.value.code == membership.REFUSED_EVIDENCE_UNAVAILABLE

    def test_an_unresolved_decision_is_recordable_and_approves_nothing(self):
        out, written = _record(_valid_body(decision_kind=DECISION_UNRESOLVED,
                                           approved_assembly_reference=None,
                                           evidence_document_id=None, evidence_page=None))
        assert written["approved_assembly_reference"] is None
        assert written["decision_kind"] == DECISION_UNRESOLVED


# ======================================================================================
# E. THE ROUTE RESPECTS THE ESTABLISHED CONVENTIONS.
# ======================================================================================
class TestTheRoute:
    ROUTE = "/production/review/{project_id}/assembly-memberships"

    def test_the_route_exists_and_is_post_only(self):
        methods = [tuple(sorted(route.methods)) for route in main_module.app.routes
                   if getattr(route, "path", None) == self.ROUTE]
        assert methods == [("POST",)]

    def test_it_is_declared_in_the_frozen_route_registry(self):
        import app.main as _main

        from tests.test_real_world_j20_connection_review_persistence_gap import FROZEN_ROUTES

        assert (("POST",), self.ROUTE) in FROZEN_ROUTES

    def test_it_requires_the_existing_credential(self):
        """No token -> 401, before any project is read. The surface reuses J19's own
        authentication rather than inventing a second one."""
        from fastapi.testclient import TestClient

        response = TestClient(main_module.app).post(
            "/production/review/00000000-0000-0000-0000-000000000000/assembly-memberships",
            json=_valid_body())
        assert response.status_code == 401

    def test_its_refusal_statuses_are_by_code(self):
        # `__all__` holds NAMES, so the vocabulary's presence is asserted by name.
        for name in ("REFUSED_STORE_UNAVAILABLE", "REFUSED_MEMBER_UNKNOWN",
                     "REFERENCES_NOT_STATED", "REFUSED_DOCUMENT_NOT_OWNED"):
            assert name in membership.__all__, name
        assert main_module._status_for_membership_refusal(
            membership.REFUSED_STORE_UNAVAILABLE) == 503
        assert main_module._status_for_membership_refusal(
            membership.REFUSED_MEMBER_UNKNOWN) == 404
        assert main_module._status_for_membership_refusal(
            membership.REFUSED_STALE_REVISION) == 409
        assert main_module._status_for_membership_refusal("something-else") == 422

    def test_the_route_names_no_forbidden_vocabulary(self):
        forbidden = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        assert not [word for word in forbidden if word in self.ROUTE.lower()]


# ======================================================================================
# F. A006 BECOMES DRAWABLE ONLY WHEN EVERY CONFLICT IS SETTLED.
# ======================================================================================
class TestA006NeedsAllThree:
    def _stub(self, marks):
        return SimpleNamespace(members=tuple(SimpleNamespace(mark=mark) for mark in marks))

    def test_every_single_decision_alone_leaves_a006_blocked(self):
        only_membership = assembly_schedule(ASSEMBLY, _captures(),
                                            memberships=(_membership(),))
        assert only_membership.state == ASSEMBLY_SCHEDULE_CONFLICTED
        only_identity = assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),))
        assert only_identity.state == ASSEMBLY_SCHEDULE_CONFLICTED
        only_section = assembly_schedule(ASSEMBLY, _captures(), sections=(_section(),))
        assert only_section.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_all_three_together_make_the_assembly_complete(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),),
                                     sections=(_section(),), memberships=(_membership(),))
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert schedule.spelling_variants == ()
        assert schedule.untrustworthy == ()
        assert schedule.marks == ("054X", "055X", "CL006", "PL032", "PL052")

    def test_the_approved_row_still_reports_what_the_captures_said(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),),
                                     sections=(_section(),), memberships=(_membership(),))
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"   # the record survives
        assert set(pl032.stated_assemblies) == {"A006", "1"}
        assert pl032.section == "82x10FL"                          # the capture's own value
        assert pl032.approved_section == "82X10PL"
        assert pl032.approved_membership == "A006"

    def test_041_and_043_are_still_not_in_a006(self):
        """Nothing here infers a membership the sources do not state."""
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),),
                                     sections=(_section(),), memberships=(_membership(),))
        assert "041" not in schedule.marks and "043" not in schedule.marks

    def test_a_membership_conflict_alone_still_refuses_the_sheet(self):
        schedule = assembly_schedule(ASSEMBLY, _captures(), identities=(_identity(),),
                                     sections=(_section(),))
        assert [row.mark for row in schedule.untrustworthy] == ["PL032"]
        with pytest.raises(DrawingValidationError, match="cannot be printed as settled"):
            pdf_builder._schedule_material_rows(self._stub(schedule.marks), schedule)


# ======================================================================================
# G. 7M — `expected_revision` IS MANDATORY, AND THE REFERENCES COMPARE AS A SET.
# ======================================================================================
class TestExpectedRevisionIsMandatory:
    def _raw(self, body):
        from app.production_assembly_memberships import record_assembly_membership

        return record_assembly_membership(
            "proj-1", reviewer="reviewer-1", body=body, store=_Store(), claims=_Claims(),
            decisions=lambda *a, **k: {"id": "m1"}, stated_references_for=_evidence(),
            head_revision=0)

    def test_a_body_omitting_expected_revision_is_refused(self):
        body = _valid_body()
        assert "expected_revision" not in body
        with pytest.raises(membership.MembershipRefused) as raised:
            self._raw(body)
        assert raised.value.code == membership.INPUT_REFUSED_MISSING_FIELD
        assert "expected_revision" in raised.value.detail

    def test_a_current_revision_is_accepted(self):
        from app.production_review.project_workflow_resumption import check_expected_revision

        check_expected_revision(0, head_revision=0)      # the validation layer's own rule
        out, written = _record(_valid_body())
        assert written["review_revision"] == 0           # the head, server-supplied

    def test_a_stale_revision_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record({"expected_revision": 9, **_valid_body()})
        assert raised.value.code == membership.REFUSED_STALE_REVISION


class TestTheReferencesCompareAsASet:
    def test_the_same_references_in_another_order_are_accepted(self):
        """THE FIX. The order the recorded evidence yields is the accumulation's, not a finding,
        and a caller cannot be expected to reproduce it — so the comparison is over the SET."""
        out, written = _record(_valid_body(captured_references=["1", "A006"]))
        assert written["captured_references"] == ["1", "A006"]   # stored as submitted

    def test_the_evidences_own_order_is_of_course_accepted(self):
        out, written = _record(_valid_body(captured_references=["A006", "1"]))
        assert written["captured_references"] == ["A006", "1"]

    def test_a_missing_reference_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A006"]))
        assert raised.value.code == membership.REFERENCES_NOT_STATED
        assert "missing ['1']" in raised.value.detail

    def test_an_extra_reference_is_refused(self):
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A006", "1", "A007"]))
        assert raised.value.code == membership.REFERENCES_NOT_STATED
        assert "not stated by the evidence ['A007']" in raised.value.detail

    def test_a_duplicated_reference_is_refused_rather_than_collapsed(self):
        """A submitted list is what the human STATED: naming one reference twice is a malformed
        claim, not an ordering, and it is refused rather than quietly de-duplicated."""
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A006", "A006", "1"]))
        assert raised.value.code == membership.REFERENCES_NOT_STATED
        assert "more than once" in raised.value.detail and "A006" in raised.value.detail

    def test_an_entirely_different_reference_is_still_refused(self):
        """Nothing about the set comparison relaxed the evidence rule: a claim the evidence does
        not record is refused as it always was. The approved reference is one of the CANDIDATES
        here, so the shape rule passes and it is the EVIDENCE comparison that refuses."""
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A007", "A008"],
                                approved_assembly_reference="A007"))
        assert raised.value.code == membership.REFERENCES_NOT_STATED
        assert "A006" in raised.value.detail and "1" in raised.value.detail

    def test_an_approval_the_candidates_do_not_contain_is_refused_even_earlier(self):
        """The shape rule fires FIRST when the approved assembly is not among the candidates —
        a membership may only be one the captures already state."""
        with pytest.raises(membership.MembershipRefused) as raised:
            _record(_valid_body(captured_references=["A007", "A008"],
                                approved_assembly_reference="A006"))
        assert raised.value.code == membership.INPUT_REFUSED_INVALID_FIELD
