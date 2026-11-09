"""M50 — PRODUCTION REVIEW ROUTING FOR SUPPORTED WELDED CONNECTIONS.

WHAT THIS PROVES
================
The M49 dedicated welded dispatcher is reachable from the EXISTING production review
workflow, for one complete, authorised synthetic WELDED review, without weakening any
existing gate:

  1. an authorised complete synthetic WELDED review reaches the dedicated dispatcher;
  2. the generated PDF passes the M48 verification machinery;
  3. missing authority, an incomplete answer, a stale revision or invalid provenance
     blocks dispatch;
  4. unresolved assembly membership blocks dispatch;
  5. unsupported topology blocks dispatch without any END_PLATE fallback;
  6. BOLTED and BOLTED_AND_WELDED behaviour is unchanged (member-selection/member-hole
     suites are run in the same focused M50 regression batch);
  7. two independent reruns over identical reviewed inputs yield equivalent outcomes;
  8. engineering approval and fabrication readiness remain FALSE — the connection's 7Z
     decision stays REVIEW, the fabrication pointer is never written and production
     acceptance is NOT_ACCEPTED.

All data is synthetic. No A006 decision is created, no database/network call is made and no
fabrication package is produced.
"""
from __future__ import annotations

import hashlib

import pytest

from app.cad_engine.assembly_membership import ASSEMBLY_MEMBERSHIP_EXPLICIT
from app.cad_engine.assembly_schedule import AssemblySchedule, AssemblyScheduleRow
from app.cad_engine.automation_gate import AUTOMATION_DECISION_AUTO, AUTOMATION_DECISION_REVIEW
from app.cad_engine.automation_pipeline import PIPELINE_STAGE_CONNECTION_TYPE
from app.cad_engine.exception_resolution import HumanResolution, TASK_PROVIDE_WELDED_JOINT
from app.cad_engine.production_acceptance import (
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    accept_production_job,
)
from app.cad_engine.review_instance_identity import ReviewInstance
from app.cad_engine.production_welded_dispatch import (
    WELDED_PRODUCTION_REFUSED_MEMBERSHIP,
    WELDED_PRODUCTION_REFUSED_NO_EVIDENCE,
    WELDED_PRODUCTION_REFUSED_NO_REVIEWER,
    WELDED_PRODUCTION_REFUSED_SPECIFICATION,
)
from app.cad_engine.project_extraction_intake import ProjectExtractionIntake
from app.cad_engine.project_workflow import (
    StaleProjectWorkflowError,
    WorkflowStageFailureError,
    resolve_project_connection,
    start_project_workflow,
)
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_BOLTED,
    CONNECTION_TYPE_BOLTED_AND_WELDED,
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
)
from app.cad_engine.welded_connection import WELDED_DECISION_VERIFIED, build_welded_t_joint
from app.cad_engine.drawing_output_verification import (
    VERIFICATION_STATUS_NO_ARTIFACT,
    VERIFICATION_STATUS_VERIFIED,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_BLOCKED_REVIEW, OUTPUT_STATUS_GENERATED
from tests.test_automation_gate import KNOWN_MARKS, _reviewed_package
from tests.test_project_automation import (
    _collection as project_collection,
    _member_placements,
    _member_rows,
)
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT, _Wired
from tests.test_real_world_m47_connection_type_contract import (
    _package as m47_package,
    _run as m47_run,
)
from tests.test_real_world_m49_reviewed_welded_integration import (
    CAPTURED,
    EVIDENCE,
    _mapping,
    _setup,
)

PROJECT_ID = PROJECT  # the J47 production binding's own project id
PACKAGE_ID = "RP-0001"
REVIEWER = "reviewer-m50"
ASSEMBLY = "ASSY-M50"
INSTANCE_ID = "22222222-3333-4444-8555-666666666666"


# ======================================================================================
# Synthetic production workflow helpers — all local, no persistence.
# ======================================================================================
def _synthetic_workflow(project_id=PROJECT_ID):
    """A genuine revision-0 project workflow over the M49 synthetic WELDED package."""
    _extraction, package, _unused, _built, _task = _setup()
    collection = project_collection(package, project_id=project_id)
    intake = ProjectExtractionIntake(
        collection=collection, pages_received=1, parse_failed_pages=(),
        unusable_connection_entries=(), drawing_set_page_count=None,
        pages_not_analysed=None, scope_statement="synthetic M50 production proof",
        analysed_page_numbers=(1,),
    )
    return start_project_workflow(
        collection, intake=intake, member_rows={}, member_placements={},
        section_matcher=make_multi_member_matcher(),
    )


def _welded_task(workflow):
    group = workflow.exception_package.connection_tasks[0]
    return next(t for t in group.tasks if t.task_type == TASK_PROVIDE_WELDED_JOINT)


def _resolve(
    workflow, tmp_path, *,
    mapping=None, evidence=EVIDENCE, reviewer=REVIEWER,
    expected_revision=0, assembly_schedule=None,
):
    task = _welded_task(workflow)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _mapping() if mapping is None else mapping,
        evidence=evidence,
    )
    return resolve_project_connection(
        workflow,
        package_id=PACKAGE_ID,
        resolutions=[resolution],
        output_dir=tmp_path,
        expected_revision=expected_revision,
        assembly_schedule=assembly_schedule,
        reviewer=reviewer,
    )


def _row(mark):
    return AssemblyScheduleRow(
        mark=mark, section=None, length_mm=None, quantity=None, grade="",
        membership_state=ASSEMBLY_MEMBERSHIP_EXPLICIT,
        membership_reason="synthetic M50 membership statement",
        stated_assemblies=(ASSEMBLY,), statements=(), conflicts=(),
        unit_weight_kg_per_m=None, total_weight_kg=None,
    )


def _schedule(*marks):
    return AssemblySchedule(
        assembly_reference=ASSEMBLY,
        rows=tuple(_row(mark) for mark in marks),
        state=ASSEMBLY_MEMBERSHIP_EXPLICIT,
    )


def _record(workflow, package_id=PACKAGE_ID):
    index = [c.package_id for c in workflow.connections].index(package_id)
    return workflow.connections[index], workflow.connection_records[index]


# ======================================================================================
# 1-2. The authorised complete review reaches the dispatcher, and the PDF verifies.
# ======================================================================================
def test_an_authorised_complete_review_reaches_the_dedicated_dispatcher(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path)
    state, record = _record(resolved)

    welded = record.welded_dispatch
    assert welded is not None and welded.dispatched
    assert welded.outcome.decision == WELDED_DECISION_VERIFIED
    assert welded.outcome.reviewer == REVIEWER
    assert welded.outcome.review_revision == 1
    assert welded.outcome.evidence == EVIDENCE
    assert welded.outcome.welded_specification.captured_weld_descriptor == CAPTURED

    # The dedicated build's own measured geometry.
    geometry = welded.outcome.geometry
    assert geometry.weld_leg_mm == pytest.approx(6.0)
    assert geometry.weld_throat_mm == pytest.approx(6.0 / (2 ** 0.5))
    assert geometry.weld_volume_mm3 == pytest.approx(0.5 * 6.0 * 6.0 * 160.0)
    assert geometry.weld_bounding_box_mm == pytest.approx((-80.0, 80.0, 5.0, 11.0, 12.0, 18.0))
    assert geometry.base_plate.val().isValid() and geometry.web_plate.val().isValid()
    assert geometry.weld_solid.val().isValid()

    # The generic 7AA gate is STILL the recorded blocker: the welded path is separate.
    assert record.pipeline.validation_failure is not None
    assert record.pipeline.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    assert state.decision == AUTOMATION_DECISION_REVIEW
    # The visible projection nevertheless exposes the verified welded proof.
    assert state.output_status == OUTPUT_STATUS_GENERATED
    assert state.verification_status == VERIFICATION_STATUS_VERIFIED
    assert len(state.generated_files) == 1


def test_the_generated_welded_pdf_passes_the_m48_verification(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path)
    _state, record = _record(resolved)
    outcome = record.welded_dispatch.outcome
    assert outcome.drawing_path is not None
    assert outcome.drawing_path.read_bytes().startswith(b"%PDF")
    assert outcome.drawing_verification is not None
    assert outcome.drawing_verification.verified is True
    assert "SYNTHETIC WELDED T-JOINT" in outcome.drawing_verification.text
    assert "NOT an A006 decision" in outcome.drawing_verification.text
    assert "Not engineering approval" in outcome.drawing_verification.text
    assert "Not fabrication ready" in outcome.drawing_verification.text
    # The recorded verification manifest is the genuine M49 outcome, not a copy invented
    # here: the same geometry re-build is what the verifier compared.
    rebuilt = build_welded_t_joint(outcome.welded_specification)
    assert rebuilt.weld_bounding_box_mm == outcome.geometry.weld_bounding_box_mm
    assert record.verification_result.verification_status == VERIFICATION_STATUS_VERIFIED
    assert record.verification_result.page_count == 1
    assert record.verification_result.sha256 is not None


# ======================================================================================
# 3. Missing authority / incomplete answer / stale revision / invalid provenance.
# ======================================================================================
def test_missing_reviewer_authority_blocks_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path, reviewer=None)
    state, record = _record(resolved)
    welded = record.welded_dispatch
    assert welded is not None and not welded.dispatched
    assert welded.refusal_code == WELDED_PRODUCTION_REFUSED_NO_REVIEWER
    assert state.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
    assert state.verification_status == VERIFICATION_STATUS_NO_ARTIFACT
    assert state.generated_files == ()
    assert not list(tmp_path.glob("*.pdf"))


def test_an_incomplete_welded_answer_is_refused_before_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    missing = _mapping()
    missing.pop("weld_size_mm")
    with pytest.raises(ValueError, match="weld_size_mm"):
        _resolve(workflow, tmp_path, mapping=missing)
    assert not list(tmp_path.glob("*.pdf"))


def test_invalid_provenance_is_refused_before_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    mapping = _mapping()
    mapping["provenance"] = dict(mapping["provenance"])
    mapping["provenance"]["weld_size"] = PROVENANCE_AI_EXTRACTED
    with pytest.raises(ValueError, match="AI_EXTRACTED"):
        _resolve(workflow, tmp_path, mapping=mapping)
    assert not list(tmp_path.glob("*.pdf"))


def test_a_stale_revision_is_refused_before_any_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    with pytest.raises(StaleProjectWorkflowError):
        _resolve(workflow, tmp_path, expected_revision=1)
    assert not list(tmp_path.glob("*.pdf"))


def test_missing_reviewed_evidence_blocks_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path, evidence="")
    state, record = _record(resolved)
    welded = record.welded_dispatch
    assert welded is not None and not welded.dispatched
    assert welded.refusal_code == WELDED_PRODUCTION_REFUSED_NO_EVIDENCE
    assert state.generated_files == ()
    assert not list(tmp_path.glob("*.pdf"))


def test_a_missing_provenance_entry_is_refused_by_the_dispatcher(tmp_path):
    workflow = _synthetic_workflow()
    mapping = _mapping()
    mapping["provenance"] = dict(mapping["provenance"])
    mapping["provenance"].pop("run_start")
    resolved = _resolve(workflow, tmp_path, mapping=mapping)
    _state, record = _record(resolved)
    welded = record.welded_dispatch
    assert welded is not None and not welded.dispatched
    assert welded.refusal_code == WELDED_PRODUCTION_REFUSED_SPECIFICATION
    assert "run_start" in welded.refusal_detail
    assert not list(tmp_path.glob("*.pdf"))


def test_a_non_welded_type_with_a_welded_mapping_is_refused_as_contradictory(tmp_path):
    """Two contradictory reviewed values are never resolved by choosing one."""
    package = _reviewed_package(welded_joint=_mapping())  # reviewed type remains BOLTED
    collection = project_collection(
        package, project_id=PROJECT_ID, known_member_marks=KNOWN_MARKS)
    intake = ProjectExtractionIntake(
        collection=collection, pages_received=1, parse_failed_pages=(),
        unusable_connection_entries=(), drawing_set_page_count=None,
        pages_not_analysed=None, scope_statement="synthetic M50 contradiction",
        analysed_page_numbers=(1,),
    )
    workflow = start_project_workflow(
        collection, intake=intake, member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    task = workflow.exception_package.connection_tasks[0].tasks[0]
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        None if task.answer_type == "ACKNOWLEDGMENT" else True,
    )
    with pytest.raises(WorkflowStageFailureError, match="contradictory"):
        resolve_project_connection(
            workflow, package_id=PACKAGE_ID, resolutions=[resolution],
            output_dir=tmp_path, expected_revision=0,
        )
    assert not list(tmp_path.glob("*.pdf"))


# ======================================================================================
# 4. Assembly membership is the SAME M45 gate, and it blocks.
# ======================================================================================
def test_unresolved_membership_blocks_the_welded_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    # The schedule names only the base plate; the web plate is not placed in the assembly.
    resolved = _resolve(workflow, tmp_path, assembly_schedule=_schedule("BASE1"))
    state, record = _record(resolved)
    welded = record.welded_dispatch
    assert welded is not None and not welded.dispatched
    assert welded.refusal_code == WELDED_PRODUCTION_REFUSED_MEMBERSHIP
    assert "WEB1" in welded.refusal_detail
    assert "7AA_MEMBER_CONTEXT" in welded.refusal_detail
    assert state.generated_files == ()
    assert not list(tmp_path.glob("*.pdf"))


def test_satisfied_membership_allows_the_welded_dispatch(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path, assembly_schedule=_schedule("BASE1", "WEB1"))
    state, record = _record(resolved)
    assert record.welded_dispatch.dispatched
    assert state.output_status == OUTPUT_STATUS_GENERATED
    assert state.verification_status == VERIFICATION_STATUS_VERIFIED


# ======================================================================================
# 5. Unsupported topology blocks WITHOUT any END_PLATE fallback.
# ======================================================================================
def test_unsupported_welded_topology_blocks_without_end_plate_fallback(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path, mapping=_mapping(joint_type="T_JOINT_45"))
    state, record = _record(resolved)
    welded = record.welded_dispatch
    assert welded is not None and not welded.dispatched
    assert welded.refusal_code == WELDED_PRODUCTION_REFUSED_SPECIFICATION
    assert "joint_type" in welded.refusal_detail
    # The END_PLATE gate is exactly where it was, and no END_PLATE artifact was produced.
    assert record.pipeline.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    assert record.pipeline.reviewed_assembly is None
    assert state.decision == AUTOMATION_DECISION_REVIEW
    assert state.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
    assert state.generated_files == ()
    assert not list(tmp_path.glob("*.pdf"))


# ======================================================================================
# 6. Existing connection-type behaviour is unchanged.
# ======================================================================================
def test_bolted_and_bolted_and_welded_keep_the_end_plate_path():
    bolted = m47_run(m47_package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED))
    both = m47_run(m47_package(
        captured="welded and bolted", reviewed=CONNECTION_TYPE_BOLTED_AND_WELDED))
    assert bolted.validation_passed is True and bolted.reviewed_assembly is not None
    assert bolted.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert both.validation_passed is True and both.reviewed_assembly is not None
    assert both.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    # A pure WELDED package still blocks at the generic gate; its own path is separate.
    welded = m47_run(m47_package(captured="welded", reviewed=CONNECTION_TYPE_WELDED))
    assert welded.validation_passed is False
    assert welded.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    assert welded.reviewed_assembly is None


def test_a_bolted_workflow_never_creates_a_welded_task_or_record():
    """M50 adds nothing to the existing BOLTED task set or record."""
    package = m47_package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED)
    collection = project_collection(
        package, project_id=PROJECT_ID, known_member_marks=KNOWN_MARKS)
    intake = ProjectExtractionIntake(
        collection=collection, pages_received=1, parse_failed_pages=(),
        unusable_connection_entries=(), drawing_set_page_count=None,
        pages_not_analysed=None, scope_statement="synthetic M50 BOLTED control",
        analysed_page_numbers=(1,),
    )
    workflow = start_project_workflow(
        collection, intake=intake, member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    group = workflow.exception_package.connection_tasks[0]
    task_types = [task.task_type for task in group.tasks]
    assert TASK_PROVIDE_WELDED_JOINT not in task_types
    # Member-selection / member-review tasks are whatever they already were; the welded
    # integration does not add, remove or reclassify one.
    assert workflow.connection_records[0].welded_dispatch is None
    assert workflow.connections[0].decision == AUTOMATION_DECISION_REVIEW


# ======================================================================================
# 7. Two independent reruns over identical inputs are equivalent.
# ======================================================================================
def test_independent_reruns_over_identical_inputs_are_equivalent(tmp_path):
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    first = _resolve(_synthetic_workflow(), tmp_path / "first")
    second = _resolve(_synthetic_workflow(), tmp_path / "second")
    _state_a, record_a = _record(first)
    _state_b, record_b = _record(second)
    a, b = record_a.welded_dispatch, record_b.welded_dispatch
    assert a.dispatched and b.dispatched
    assert a.outcome.decision == b.outcome.decision == WELDED_DECISION_VERIFIED
    assert a.outcome.geometry.weld_leg_mm == b.outcome.geometry.weld_leg_mm
    assert a.outcome.geometry.weld_throat_mm == b.outcome.geometry.weld_throat_mm
    assert a.outcome.geometry.weld_volume_mm3 == b.outcome.geometry.weld_volume_mm3
    assert a.outcome.geometry.weld_bounding_box_mm == b.outcome.geometry.weld_bounding_box_mm
    assert a.outcome.checks == b.outcome.checks
    assert a.outcome.drawing_verification.verified is True
    assert b.outcome.drawing_verification.verified is True


# ======================================================================================
# 8. Engineering approval and fabrication readiness remain FALSE.
# ======================================================================================
def test_a_verified_welded_proof_is_not_acceptance_or_fabrication_readiness(tmp_path):
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path)
    state, record = _record(resolved)
    assert state.decision == AUTOMATION_DECISION_REVIEW
    assert record.welded_dispatch.dispatched
    assert "NOT engineering approval" in record.welded_dispatch.outcome.statement
    assert "NOT fabrication readiness" in record.welded_dispatch.outcome.statement

    acceptance = accept_production_job(resolved)
    assert acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    connection = acceptance.connections[0]
    assert connection.accepted is False
    assert connection.decision == AUTOMATION_DECISION_REVIEW


# ======================================================================================
# The production route: delivery is local, the pointer is never written, and the response
# carries only the verified identity/geometry (never a local path).
# ======================================================================================
def test_the_production_route_exposes_the_welded_proof_without_a_fabrication_pointer(
        monkeypatch, tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "workspace").mkdir()
    workflow = _synthetic_workflow()
    # The J47 binding's OWN authenticated identity is what the route must pass down. The
    # synthetic resolution is built with that same identity so the recorded welded outcome
    # and the route's authority input are the same value.
    resolved = _resolve(workflow, tmp_path / "source", reviewer=OWNER)
    wired = _Wired(monkeypatch, working_dir=tmp_path / "workspace")
    # M51A — a welded revision requires a resolved review instance; the production registry
    # is an in-memory double here, as it is for every J47 route test.
    wired.registry.instances = [
        ReviewInstance(instance_id=INSTANCE_ID, project_id=PROJECT, evidence_run_ids=("run-1",))
    ]
    wired.set_outcome(resolved)
    outcome = wired.run()

    # M51A — the route built the exact evidence record and handed it to the revision writer.
    evidence = wired.review_store.welded_evidence
    assert evidence is not None
    assert evidence.project_id == PROJECT
    assert evidence.review_revision == 1
    assert evidence.review_package_id == PACKAGE_ID
    assert evidence.review_instance_id == INSTANCE_ID
    assert evidence.reviewer_id == OWNER
    assert evidence.artifact_sha256 == outcome.welded["artifact"]["sha256"]
    assert hashlib.sha256(evidence.artifact_bytes).hexdigest() == evidence.artifact_sha256
    assert evidence.artifact_size_bytes == len(evidence.artifact_bytes)

    # The route resolved the reviewer from its OWN authenticated binding and passed it down;
    # it was never read from the request body.
    assert wired.resolver.calls[-1]["reviewer"] == wired.binding.identity.user_id

    assert outcome.welded is not None
    assert outcome.welded["status"] == "DISPATCHED"
    assert outcome.welded["decision"] == WELDED_DECISION_VERIFIED
    assert outcome.welded["reviewer"] == OWNER
    assert outcome.welded["artifact"]["verification_status"] == VERIFICATION_STATUS_VERIFIED
    assert outcome.welded["artifact"]["sha256"]
    assert outcome.welded["artifact"]["page_count"] == 1
    assert outcome.welded["geometry"]["weld_volume_mm3"] == pytest.approx(2880.0)

    # The connection's 7Z decision is untouched, and no fabrication output was published.
    assert outcome.decision == AUTOMATION_DECISION_REVIEW
    assert outcome.output_status == OUTPUT_STATUS_GENERATED
    assert outcome.verification_status == VERIFICATION_STATUS_VERIFIED
    assert outcome.generated_files == ()
    assert outcome.durable_artifact_path is None
    assert outcome.pointer_recorded is False
    assert outcome.failures == ()
    assert wired.artifacts.storage_object.uploads == []
    assert wired.pointer.updates == []
    # No local path leaks into the response.
    import json
    rendered = json.dumps(outcome.to_response())
    assert str(tmp_path) not in rendered


def test_the_production_route_reports_a_welded_refusal_without_an_artifact(
        monkeypatch, tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "workspace").mkdir()
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path / "source", reviewer=None)
    wired = _Wired(monkeypatch, working_dir=tmp_path / "workspace")
    wired.set_outcome(resolved)
    outcome = wired.run()

    assert outcome.welded is not None
    assert outcome.welded["status"] == "REFUSED"
    assert outcome.welded["refusal_code"] == WELDED_PRODUCTION_REFUSED_NO_REVIEWER
    assert outcome.welded["artifact"] is None
    assert outcome.generated_files == ()
    assert outcome.pointer_recorded is False
    assert wired.artifacts.storage_object.uploads == []
    assert wired.pointer.updates == []
