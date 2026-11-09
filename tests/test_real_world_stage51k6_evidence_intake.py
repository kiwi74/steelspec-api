"""STAGE 51K6 — EVIDENCE INTAKE, REVIEWED SOURCE IDENTITY AND A006 READINESS.

WHAT THIS FILE PROVES
=====================
  * a valid SYNTHETIC catalogue record passes through the existing catalogue
    matcher and resolves the section — and is labelled synthetic;
  * an incomplete or contradictory catalogue record is refused and the catalogue
    is unchanged;
  * a complete SYNTHETIC welded-joint record is NOT accepted until a genuine
    review decision approves it;
  * missing attachment/location evidence continues to block the connection;
  * the five-member A006 topology stays blocked by the implementation boundary;
  * page-count and document-ID enforcement refuse BEFORE a review is persisted;
  * the unscoped workflow keeps its pre-existing behaviour and gets no fabricated
    document id;
  * the stage binding records the document id, its page count and its recorded
    hash beside the artifact digest — the two identities stay distinct;
  * A006 stays PILOT/BLOCKED and is never reported fabrication-ready;
  * the readiness report separates verified, missing, rejected and
    reviewer-required items.

Every fixture here is local and explicitly synthetic. No production store,
database, Storage, model or credential is touched.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://stage51k6.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "stage51k6-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import a006_evidence_readiness as readiness  # noqa: E402
from app.cad_engine import evidence_intake  # noqa: E402
from app.cad_engine.evidence_intake import (  # noqa: E402
    INTAKE_STATUS_ACCEPTED,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
    INTAKE_STATUS_INCOMPLETE,
    INTAKE_STATUS_REJECTED,
    INTAKE_STATUS_REVIEWER_REQUIRED,
    EvidenceIntakeLedger,
    WeldedReviewDecision,
    admit_welded_joint,
    catalogue_matcher_with_accepted_sections,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    WELDED_JOINT_REQUIRED_FIELDS,
)
from app.engineering_data import section_property_intake as section_intake  # noqa: E402
from app.engineering_data.section_catalogue import (  # noqa: E402
    CATALOGUE,
    CatalogueMatcher,
)
from app.production_connection_review import review_document_identity  # noqa: E402
from app.production_reviewed_source_identity import (  # noqa: E402
    REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH,
    REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT,
    REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN,
    REVIEWED_SOURCE_PAGE_OUT_OF_RANGE,
    ReviewedDocumentIdentity,
    reviewed_source_identity_failure,
)

PROJECT = "11111111-2222-4333-8444-555555555555"
OTHER_PROJECT = "99999999-8888-4777-8666-555555555555"
DOCUMENT = "doc-055x"
DRAWING = "drawing-055x"
SOURCE_HASH = "a" * 64
OTHER_HASH = "b" * 64
SECTION = "230X75PFC"

#: EXPLICITLY SYNTHETIC. These are test-fixture values, never presented as the real
#: properties of 230X75PFC. The real source states only depth 230 and width 75.
SYNTHETIC_SECTION_VALUES = {
    "depth_mm": 230.0,
    "flange_width_mm": 75.0,
    "flange_thickness_mm": 12.0,
    "web_thickness_mm": 6.5,
    "unit_weight_kg_per_m": 25.3,
}


def _section_record(**overrides):
    record = {
        "designation": SECTION,
        "family": "PFC",
        **SYNTHETIC_SECTION_VALUES,
        "provenance": {
            "catalogue_or_record": "SYNTHETIC TEST CATALOGUE (not a real catalogue)",
            "source_reference": "synthetic fixture page",
            "source_page": 1,
            "approval_status": section_intake.APPROVAL_AUTHORITATIVE_CATALOGUE,
            "revision": "SYNTHETIC-TEST-REV",
            "value_sources": {
                name: section_intake.VALUE_SOURCE_CATALOGUE_STATED
                for name in section_intake.SECTION_PROPERTY_FIELDS
            },
        },
    }
    record.update(overrides)
    return record


def _plate(mark="PL-SYNTHETIC"):
    return {
        "mark": mark,
        "length_x_mm": 120.0,
        "width_y_mm": 80.0,
        "thickness_z_mm": 10.0,
        "placement": {
            "x_mm": 0.0, "y_mm": 0.0, "z_mm": 0.0,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
        },
    }


def _joint(**overrides):
    record = {
        "connection_type": "WELDED",
        "joint_type": "T_JOINT_90",
        "base_plate": _plate("PL-BASE-SYNTHETIC"),
        "web_plate": _plate("PL-WEB-SYNTHETIC"),
        "base_mating_surface": "SYNTHETIC base top face",
        "web_mating_surface": "SYNTHETIC web end face",
        "weld_side": "BOTH",
        "weld_type": "FILLET",
        "weld_size_mm": 6.0,
        "size_basis": "LEG",
        "fillet_angle_deg": 90.0,
        "run_start_x_mm": 0.0,
        "run_end_x_mm": 120.0,
        "provenance": {
            name: "HUMAN_REVIEWED" for name in WELDED_JOINT_REQUIRED_FIELDS},
    }
    record.update(overrides)
    return record


def _supporting(**overrides):
    evidence = {
        "member_placements": {
            "BM-BASE": {"x_mm": 0.0},
            "BM-WEB": {"x_mm": 120.0},
        },
        "frame_reference": "SYNTHETIC-FRAME-A",
        "mating_surfaces": {
            "base": "SYNTHETIC base top face",
            "web": "SYNTHETIC web end face",
        },
        "attachment_location": {"x_mm": 10.0, "y_mm": 20.0},
        "source_pages": [6],
        "document_page_count": 45,
    }
    evidence.update(overrides)
    return evidence


def _approval(**overrides):
    decision = {
        "decision": "APPROVED",
        "reviewer": "SYNTHETIC REVIEWER (test fixture)",
        "reviewed_at": "2026-10-29",
        "evidence": "SYNTHETIC review record",
        "source_pages": (6,),
    }
    decision.update(overrides)
    return WeldedReviewDecision(**decision)


# ======================================================================================
# A. THE CATALOGUE INTAKE PATH
# ======================================================================================
class TestCatalogueIntake:
    def test_the_section_is_not_in_the_catalogue_and_no_row_is_invented(self):
        assert SECTION not in CATALOGUE
        assert CatalogueMatcher().match(SECTION) is None

    def test_a_valid_synthetic_record_is_resolved_by_the_existing_matcher(self):
        admission = section_intake.admit_section_properties(
            _section_record(), synthetic=True)
        assert admission.status == section_intake.SECTION_INTAKE_STATUS_ACCEPTED
        assert admission.catalogue_row is not None
        assert admission.catalogue_row["intake_synthetic"] is True

        ledger = EvidenceIntakeLedger()
        recorded = ledger.record_section_properties(_section_record(), synthetic=True)
        assert recorded.status == INTAKE_STATUS_ACCEPTED and recorded.synthetic

        matcher = catalogue_matcher_with_accepted_sections(ledger)
        row = matcher.match("230x75pfc")
        assert row is not None
        assert row["name"] == SECTION
        assert row["family"] == "PFC"
        assert row["depth"] == 230.0
        assert row["flange_width"] == 75.0
        assert row["flange_thickness"] == 12.0
        assert row["weight_per_metre"] == 25.3
        assert row["intake_synthetic"] is True

    def test_an_incomplete_record_is_refused_and_leaves_the_catalogue_unchanged(self):
        record = _section_record()
        for name in ("flange_thickness_mm", "web_thickness_mm", "unit_weight_kg_per_m"):
            record.pop(name)
        before = CatalogueMatcher().match(SECTION)
        admission = section_intake.admit_section_properties(record, synthetic=True)
        assert admission.status == section_intake.SECTION_INTAKE_STATUS_INCOMPLETE
        assert admission.catalogue_row is None
        assert set(admission.missing) == {
            "flange_thickness_mm", "web_thickness_mm", "unit_weight_kg_per_m"}
        assert before is None
        assert CatalogueMatcher().match(SECTION) is None

    def test_a_depth_that_contradicts_the_designation_is_rejected(self):
        admission = section_intake.admit_section_properties(
            _section_record(depth_mm=240.0), synthetic=True)
        assert admission.status == section_intake.SECTION_INTAKE_STATUS_REJECTED
        assert any("contradicts designation" in item for item in admission.contradictions)

    def test_every_property_must_name_where_its_value_came_from(self):
        record = _section_record()
        record["provenance"] = dict(record["provenance"])
        record["provenance"]["value_sources"] = {"depth_mm": "CATALOGUE_STATED"}
        admission = section_intake.admit_section_properties(record, synthetic=True)
        assert admission.status == section_intake.SECTION_INTAKE_STATUS_INCOMPLETE
        assert any("value_sources" in item for item in admission.missing)

    def test_an_unapproved_record_requires_a_reviewer_and_is_not_accepted(self):
        record = _section_record()
        record["provenance"] = dict(
            record["provenance"],
            approval_status=section_intake.APPROVAL_PENDING)
        admission = section_intake.admit_section_properties(record, synthetic=True)
        assert admission.status == section_intake.SECTION_INTAKE_STATUS_REVIEWER_REQUIRED
        assert admission.catalogue_row is None
        assert admission.reviewer_required

    def test_a_conflicting_row_is_refused_rather_than_overwriting_the_catalogue(self):
        accepted = section_intake.admit_section_properties(_section_record()).catalogue_row
        base = {SECTION: {
            "name": SECTION, "family": "PFC",
            "depth": 240.0, "flange_width": 75.0,
            "flange_thickness": 12.0, "web_thickness": 6.5,
            "weight_per_metre": 25.3,
        }}
        with pytest.raises(section_intake.SectionPropertyIntakeRefused):
            section_intake.merge_section_rows({SECTION: accepted}, base=base)

    def test_the_module_catalogue_is_never_mutated(self):
        before = dict(CATALOGUE)
        wallet = EvidenceIntakeLedger()
        wallet.record_section_properties(_section_record(), synthetic=True)
        catalogue_matcher_with_accepted_sections(wallet)
        assert dict(CATALOGUE) == before
        assert SECTION not in CATALOGUE


# ======================================================================================
# B. THE WELDED-JOINT INTAKE PATH
# ======================================================================================
class TestWeldedIntake:
    def test_a_complete_record_without_a_review_decision_is_reviewer_required(self):
        decision = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(), synthetic=True)
        assert decision.status == INTAKE_STATUS_REVIEWER_REQUIRED
        assert decision.accepted_payload is None
        assert decision.reviewer_required

    def test_the_same_record_is_accepted_only_with_an_approved_decision(self):
        decision = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_ACCEPTED
        assert decision.synthetic is True
        # The accepted payload is the EXISTING answer shape, not a new one.
        assert decision.accepted_payload["joint_type"] == "T_JOINT_90"
        assert set(WELDED_JOINT_REQUIRED_FIELDS) <= set(decision.accepted_payload)

    def test_a_pending_decision_is_not_an_approval(self):
        decision = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(decision="PENDING", reviewer=None,
                                      reviewed_at=None, evidence=None),
            synthetic=True)
        assert decision.status == INTAKE_STATUS_REVIEWER_REQUIRED

    def test_missing_attachment_location_evidence_keeps_the_connection_blocked(self):
        evidence = _supporting()
        evidence.pop("attachment_location")
        decision = admit_welded_joint(
            _joint(), supporting_evidence=evidence,
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_INCOMPLETE
        assert "supporting_evidence.attachment_location" in decision.missing

    def test_missing_member_placement_keeps_the_connection_blocked(self):
        evidence = _supporting()
        evidence.pop("member_placements")
        decision = admit_welded_joint(
            _joint(), supporting_evidence=evidence,
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_INCOMPLETE
        assert "supporting_evidence.member_placements" in decision.missing

    def test_five_member_evidence_is_blocked_by_the_implementation(self):
        evidence = _supporting(member_placements={
            f"M{index}": {"x_mm": float(index)} for index in range(5)})
        decision = admit_welded_joint(
            _joint(), supporting_evidence=evidence,
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY
        assert decision.accepted_payload is None

    def test_a_joint_type_the_dispatcher_does_not_support_is_blocked(self):
        decision = admit_welded_joint(
            _joint(joint_type="FIVE_MEMBER_WELDED"), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY

    def test_a_source_page_outside_the_document_is_rejected(self):
        decision = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(source_pages=[46]),
            review_decision=_approval(), synthetic=True)
        assert decision.status == INTAKE_STATUS_REJECTED
        assert any("outside the authoritative document" in item
                   for item in decision.contradictions)

    def test_a_technically_complete_record_is_not_approved_by_completeness_alone(self):
        # The only difference from the accepted case is the review decision.
        technically_complete = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(), synthetic=True)
        approved = admit_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True)
        assert technically_complete.status != approved.status
        assert technically_complete.status == INTAKE_STATUS_REVIEWER_REQUIRED
        assert approved.status == INTAKE_STATUS_ACCEPTED


# ======================================================================================
# C. THE LEDGER: SUPERSESSION WITHOUT OVERWRITING
# ======================================================================================
class TestLedgerHistory:
    def test_a_rejected_revision_supersedes_without_destroying_accepted_evidence(self):
        ledger = EvidenceIntakeLedger()
        accepted = ledger.record_section_properties(_section_record(), synthetic=True)
        assert accepted.status == INTAKE_STATUS_ACCEPTED

        rejected = ledger.record_section_properties(
            _section_record(depth_mm=240.0), synthetic=True, supersedes=accepted.sequence)
        assert rejected.status == INTAKE_STATUS_REJECTED

        history = ledger.records_for(SECTION)
        assert [record.sequence for record in history] == [
            accepted.sequence, rejected.sequence]
        # The accepted record is unchanged and still readable.
        assert history[0].status == INTAKE_STATUS_ACCEPTED
        assert history[0].accepted_payload is not None
        # But the latest decision is the rejection, and no row is offered.
        assert ledger.latest_for(SECTION).status == INTAKE_STATUS_REJECTED
        assert ledger.accepted_section_rows() == {}
        assert ledger.superseded_sequences() == frozenset({accepted.sequence})

    def test_a_supersede_must_name_a_prior_record_of_the_same_subject(self):
        ledger = EvidenceIntakeLedger()
        ledger.record_section_properties(_section_record(), synthetic=True)
        with pytest.raises(evidence_intake.EvidenceIntakeRefused):
            ledger.record_section_properties(
                _section_record(), synthetic=True, supersedes=99)


# ======================================================================================
# D. THE REVIEWED SOURCE IDENTITY BOUNDARY (STAGE 51K5'S TWO GAPS)
# ======================================================================================
def _identity(**overrides):
    values = {
        "document_id": DOCUMENT,
        "project_id": PROJECT,
        "page_count": 3,
        "content_sha256": SOURCE_HASH,
        "revision_label": "2",
        "drawing_ids": (DRAWING,),
    }
    values.update(overrides)
    return ReviewedDocumentIdentity(**values)


class TestReviewedSourceIdentity:
    def test_an_out_of_range_reviewed_page_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT, identity=_identity(),
            collection_source_sha256=SOURCE_HASH, recorded_pages=(4,))
        assert failure is not None
        assert REVIEWED_SOURCE_PAGE_OUT_OF_RANGE in failure

    def test_an_unproven_page_count_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT,
            identity=_identity(page_count=None),
            collection_source_sha256=SOURCE_HASH, recorded_pages=(1,))
        assert failure is not None
        assert REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN in failure

    def test_a_source_hash_mismatch_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT, identity=_identity(),
            collection_source_sha256=OTHER_HASH, recorded_pages=(1,))
        assert failure is not None
        assert REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH in failure

    def test_a_drawing_not_linked_to_the_document_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT, identity=_identity(),
            collection_source_sha256=SOURCE_HASH,
            recorded_drawing_ids=("drawing-elsewhere",))
        assert failure is not None
        assert REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT in failure

    def test_a_revision_that_contradicts_the_document_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT, identity=_identity(),
            collection_source_sha256=SOURCE_HASH, recorded_revision="1")
        assert failure is not None
        assert "REVISION_MISMATCH" in failure

    def test_an_unscoped_workflow_is_not_refused_and_gets_no_fabricated_id(self):
        assert reviewed_source_identity_failure(
            project_id=PROJECT, document_id=None,
            identity=_identity(), recorded_pages=(99,)) is None

    def test_a_document_of_another_project_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=OTHER_PROJECT, document_id=DOCUMENT, identity=_identity(),
            collection_source_sha256=SOURCE_HASH)
        assert failure is not None
        assert "PROJECT_MISMATCH" in failure

    def test_a_named_document_without_a_row_is_refused(self):
        failure = reviewed_source_identity_failure(
            project_id=PROJECT, document_id=DOCUMENT, identity=None)
        assert failure is not None
        assert "REVIEWED_SOURCE_DOCUMENT_UNKNOWN" in failure


class _Candidate:
    review_package_id = "pkg-1"
    extraction = SimpleNamespace(
        source_page=4, source_drawing_id=DRAWING, source_revision="2")


class _Workflow:
    class Collection:
        candidates = (_Candidate(),)
        source_document_sha256 = SOURCE_HASH

    collection = Collection()


_REQUEST = SimpleNamespace(source_material_list=None, source_issue=None)


class TestTheResolutionBindingRefusesBeforePersisting:
    def _failure(self, **overrides):
        from app import production_review_resolution as resolution

        identity = _identity(**overrides)
        return resolution._reviewed_source_identity_failure(
            _Workflow(), _REQUEST, "pkg-1",
            project_id=PROJECT, document_id=DOCUMENT,
            document_identity=identity, repository=None)

    def test_an_out_of_range_recorded_extraction_page_is_refused(self):
        failure = self._failure()
        assert failure is not None and REVIEWED_SOURCE_PAGE_OUT_OF_RANGE in failure

    def test_a_page_inside_the_document_is_not_refused(self):
        from app import production_review_resolution as resolution

        candidate = SimpleNamespace(
            review_package_id="pkg-1",
            extraction=SimpleNamespace(
                source_page=3, source_drawing_id=DRAWING, source_revision="2"))
        workflow = SimpleNamespace(collection=SimpleNamespace(
            candidates=(candidate,), source_document_sha256=SOURCE_HASH))
        assert resolution._reviewed_source_identity_failure(
            workflow, _REQUEST, "pkg-1", project_id=PROJECT,
            document_id=DOCUMENT, document_identity=_identity(),
            repository=None) is None

    def test_an_identity_can_be_derived_from_a_callers_own_repository(self):
        from app import production_review_resolution as resolution

        store = SimpleNamespace(project_documents_for_project=lambda project_id: [{
            "id": DOCUMENT, "project_id": PROJECT, "page_count": 3,
            "content_sha256": SOURCE_HASH, "revision_label": "2"}])
        assert resolution._reviewed_source_identity_failure(
            _Workflow(), _REQUEST, "pkg-1", project_id=PROJECT,
            document_id=DOCUMENT, document_identity=None,
            repository=store) is not None  # page 4 > 3


class TestTheStageBindingRecordsTheAuthoritativeDocument:
    def test_document_id_page_count_and_hash_are_recorded_apart_from_the_artifact(
            self, monkeypatch):
        from app import production_review_resolution as resolution

        acceptance = SimpleNamespace(
            package_id="pkg-1", accepted=True,
            connection_id="config-1", reason=None, decision="AUTO",
            output_status="GENERATED", verification_status="VERIFIED",
            verified_artifact="artifact.pdf", source_document_sha256=SOURCE_HASH,
            artifact_exists=True, sha256="c" * 64, page_count=1,
            checks=(), failures=(), failure_notes=(), artifacts=(),
            trace=SimpleNamespace(human_decisions=()))
        monkeypatch.setattr(
            resolution, "accept_production_job",
            lambda *args, **kwargs: SimpleNamespace(connections=(acceptance,)))
        resolved = SimpleNamespace(
            project_id=PROJECT, revision=1,
            connection_records=(SimpleNamespace(gate_result=None),),
            collection=SimpleNamespace(source_document_sha256=SOURCE_HASH),
        )
        request = SimpleNamespace(
            engineering_limitations=(), source_issue=None,
            source_material_list=None, general_notes=None, project_name=None,
            scope_package_ids=None)

        record = resolution._stage_evidence_record(
            resolved, 0, "pkg-1", request, durable=None, durable_sha=None,
            review_instance_id="instance-1", document_id=DOCUMENT,
            document_identity=_identity())

        binding = record["binding"]
        assert binding["document_id"] == DOCUMENT
        assert binding["project_id"] == PROJECT
        assert binding["document_page_count"] == 3
        assert binding["document_content_sha256"] == SOURCE_HASH
        # The source identity stays DISTINCT from the artifact digest.
        assert record["acceptance"]["sha256"] == "c" * 64
        assert record["acceptance"]["sha256"] != binding["document_content_sha256"]

    def test_an_unscoped_review_records_no_fabricated_document_id(self, monkeypatch):
        from app import production_review_resolution as resolution

        acceptance = SimpleNamespace(
            package_id="pkg-1", accepted=True,
            connection_id="config-1", reason=None, decision="AUTO",
            output_status="GENERATED", verification_status="VERIFIED",
            verified_artifact=None, source_document_sha256=None,
            artifact_exists=False, sha256=None, page_count=None,
            checks=(), failures=(), failure_notes=(), artifacts=(),
            trace=SimpleNamespace(human_decisions=()))
        monkeypatch.setattr(
            resolution, "accept_production_job",
            lambda *args, **kwargs: SimpleNamespace(connections=(acceptance,)))
        resolved = SimpleNamespace(
            project_id=PROJECT, revision=1,
            connection_records=(SimpleNamespace(gate_result=None),),
            collection=SimpleNamespace(source_document_sha256=None),
        )
        request = SimpleNamespace(
            engineering_limitations=(), source_issue=None,
            source_material_list=None, general_notes=None, project_name=None,
            scope_package_ids=None)
        record = resolution._stage_evidence_record(
            resolved, 0, "pkg-1", request, durable=None, durable_sha=None,
            review_instance_id=None, document_id=None, document_identity=None)
        assert record["binding"]["document_id"] is None
        assert record["binding"]["document_page_count"] is None
        assert record["binding"]["document_content_sha256"] is None


class TestTheExtractionPathsBoundAnAddressedDocument:
    def _store(self, page_count):
        return SimpleNamespace(project_documents_for_project=lambda project_id: [{
            "id": DOCUMENT, "project_id": PROJECT, "page_count": page_count,
            "content_sha256": SOURCE_HASH, "revision_label": "2"}])

    def test_an_addressed_retry_or_window_page_is_bounded_by_the_document(self, monkeypatch):
        from app import pipeline

        monkeypatch.setattr(pipeline, "repo", self._store(3))
        out_of_range = pipeline._document_page_bound_failure(
            PROJECT, DOCUMENT, (4,), total_pages=3, subject="the retry of page 4")
        assert out_of_range is not None
        assert out_of_range[0] == REVIEWED_SOURCE_PAGE_OUT_OF_RANGE
        assert pipeline._document_page_bound_failure(
            PROJECT, DOCUMENT, (3,), total_pages=3) is None

    def test_a_total_that_disagrees_with_the_document_is_refused(self, monkeypatch):
        from app import pipeline

        monkeypatch.setattr(pipeline, "repo", self._store(3))
        failure = pipeline._document_page_bound_failure(
            PROJECT, DOCUMENT, (1,), total_pages=5)
        assert failure is not None
        assert failure[0] == "CONTINUATION_DOCUMENT_TOTAL_MISMATCH"

    def test_an_unscoped_path_reads_no_document_row(self, monkeypatch):
        from app import pipeline

        def explode(project_id):  # pragma: no cover — must not be called
            raise AssertionError("an unscoped path must not read project_documents")

        monkeypatch.setattr(
            pipeline, "repo",
            SimpleNamespace(project_documents_for_project=explode))
        assert pipeline._document_page_bound_failure(
            PROJECT, None, (99,), total_pages=1) is None

    def test_a_document_without_a_count_keeps_the_existing_checks(self, monkeypatch):
        from app import pipeline

        monkeypatch.setattr(pipeline, "repo", self._store(None))
        assert pipeline._document_page_bound_failure(
            PROJECT, DOCUMENT, (99,), total_pages=1) is None


class TestTheRouteReadsTheAuthoritativeDocumentIdentity:
    def _store(self):
        return SimpleNamespace(
            project_documents_for_project=lambda project_id: [{
                "id": DOCUMENT, "project_id": PROJECT, "page_count": 45,
                "content_sha256": SOURCE_HASH, "revision_label": "2"}],
            drawing_sets_for_project=lambda project_id: [{"id": "set-1"}],
            drawings_for_drawing_set=lambda set_id: [{
                "id": DRAWING, "drawing_set_id": set_id,
                "document_id": DOCUMENT}],
        )

    def test_the_identity_carries_the_row_facts_and_linked_drawings(self):
        identity = review_document_identity(PROJECT, DOCUMENT, repository=self._store())
        assert identity is not None
        assert identity.document_id == DOCUMENT
        assert identity.project_id == PROJECT
        assert identity.page_count == 45
        assert identity.content_sha256 == SOURCE_HASH
        assert identity.revision_label == "2"
        assert identity.drawing_ids == (DRAWING,)

    def test_a_document_of_another_project_has_no_identity_here(self):
        identity = review_document_identity(OTHER_PROJECT, DOCUMENT, repository=self._store())
        assert identity is None


# ======================================================================================
# E. THE READINESS REPORT
# ======================================================================================
class TestTheReadinessReport:
    def _ledger(self):
        ledger = EvidenceIntakeLedger()
        # verified (synthetic) section evidence
        ledger.record_section_properties(_section_record(), synthetic=True)
        # missing: incomplete welded joint
        incomplete = _supporting()
        incomplete.pop("attachment_location")
        ledger.record_welded_joint(
            _joint(), supporting_evidence=incomplete, synthetic=True,
            subject="WELDED:INCOMPLETE")
        # rejected: source page outside the document
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(source_pages=[46]),
            review_decision=_approval(), synthetic=True,
            subject="WELDED:REJECTED")
        # reviewer-required: technically complete, no decision
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(), synthetic=True,
            subject="WELDED:REVIEWER-REQUIRED")
        return ledger

    def test_missing_rejected_and_reviewer_required_are_separate_categories(self):
        report = readiness.build_a006_evidence_readiness(ledger=self._ledger())
        missing = report.items_in(readiness.ITEM_MISSING_EVIDENCE)
        rejected = report.items_in(readiness.ITEM_REJECTED)
        reviewer = report.items_in(readiness.ITEM_REVIEWER_REQUIRED)
        verified = report.items_in(readiness.ITEM_VERIFIED)
        assert any("attachment_location" in (item.evidence_needed or "")
                   for item in missing)
        assert any("failed validation" in item.statement for item in rejected)
        assert any("NOT approved" in item.statement for item in reviewer)
        assert any(SECTION in item.subject for item in verified)

    def test_a_synthetic_acceptance_is_never_presented_as_a_real_decision(self):
        report = readiness.build_a006_evidence_readiness(ledger=self._ledger())
        assert "SYNTHETIC TEST FIXTURES ONLY" in report.evidence_basis
        verified = report.items_in(readiness.ITEM_VERIFIED)
        assert all(item.synthetic for item in verified)
        assert "SYNTHETIC TEST FIXTURE" in report.as_text()

    def test_the_report_never_claims_fabrication_readiness(self):
        report = readiness.build_a006_evidence_readiness(ledger=self._ledger())
        assert report.status == readiness.READINESS_STATUS_PILOT_BLOCKED
        assert report.fabrication_ready is False
        text = report.as_text()
        assert "NOT fabrication-ready" in text
        assert "PILOT_BLOCKED" in text

    def test_automated_checks_and_reviewer_decisions_are_named(self):
        report = readiness.build_a006_evidence_readiness(ledger=self._ledger())
        assert report.automated_checks
        assert report.reviewer_required
        text = report.as_text()
        assert "AUTOMATED CHECKS" in text
        assert "REQUIRES A GENUINE ENGINEERING REVIEWER" in text

    def test_a_blocked_topology_is_reported_as_an_implementation_boundary(self):
        ledger = EvidenceIntakeLedger()
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(member_placements={
                f"M{index}": {"x_mm": float(index)} for index in range(5)}),
            review_decision=_approval(), synthetic=True, subject="WELDED:FIVE-MEMBER")
        report = readiness.build_a006_evidence_readiness(ledger=ledger)
        blocked = report.items_in(readiness.ITEM_BLOCKED)
        assert blocked and "dispatcher" in blocked[0].statement
        assert any("five-member" in item for item in report.next_evidence)


# ======================================================================================
# F. THE REAL A006 PILOT STILL CANNOT BECOME READY
# ======================================================================================
@pytest.fixture(scope="module")
def pilot_package(tmp_path_factory):
    from tests.test_real_world_a006_pilot_review_package import _build

    return _build(tmp_path_factory.mktemp("stage51k6-pilot"))


class TestA006StaysBlocked:
    def test_the_pilot_is_pilot_or_incomplete_and_never_ready(self, pilot_package):
        assert pilot_package.status in ("PILOT", "INCOMPLETE")
        assert pilot_package.status != "READY"

    def test_the_report_names_the_055x_gap_and_stays_pilot_blocked(self, pilot_package):
        report = readiness.build_a006_evidence_readiness(
            pilot_package=pilot_package)
        text = report.as_text()
        assert report.status == readiness.READINESS_STATUS_PILOT_BLOCKED
        assert report.fabrication_ready is False
        assert SECTION in text
        missing = report.items_in(readiness.ITEM_MISSING_EVIDENCE)
        assert any(SECTION in item.subject for item in missing)
        # The pilot's own blocked register is not turned into a readiness claim.
        assert "READY" not in text

    def test_synthetic_acceptance_does_not_make_a006_fabrication_ready(
            self, pilot_package):
        ledger = EvidenceIntakeLedger()
        ledger.record_section_properties(_section_record(), synthetic=True)
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True, subject="WELDED:SYNTH")

        report = readiness.build_a006_evidence_readiness(
            pilot_package=pilot_package, ledger=ledger)
        assert report.status == readiness.READINESS_STATUS_PILOT_BLOCKED
        assert report.fabrication_ready is False
        assert "SYNTHETIC TEST FIXTURES ONLY" in report.evidence_basis
        # Still unresolved: the real review must occur; a fixture does not replace it.
        assert report.reviewer_required
