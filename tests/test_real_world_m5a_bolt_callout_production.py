"""M5A — REVIEWED BOLT CALL-OUT THROUGH THE PRODUCTION REVIEW CONTRACT (SYNTHETIC FIXTURE).

WHAT THIS PROVES
================
M5 established the pure contract (`BoltSpecification`, the source-address binding, the
printed call-out rows and the verifier). M5A supplies the missing production entry point:

  * the connection's OPTIONAL `PROVIDE_BOLT_CALLOUT` task is emitted only when the caller
    explicitly asks for it, is never a blocker, and shows the AI `bolts[]` observation as an
    OBSERVATION (never as an answer or a default);
  * a reviewed call-out is validated, bound to the SAME recorded address the connection was
    captured from, applied through the existing supplement/specification, and printed on the
    generated connection drawing;
  * the VERIFIER independently re-parses the printed rows and compares quantity, nominal
    designation, verbatim grade token and source address with the reviewed record;
  * the MANIFEST states, in the item's own observed fields, that this is a SOURCE CALL-OUT,
    not confirmation that hardware is supplied, and lists what is not asserted;
  * a wrong drawing/page/detail/hash, a literal that disagrees with its structured fields,
    and a missing reviewer evidence statement are REFUSED before any artifact exists;
  * the AI `bolts[]` observation alone produces no call-out row, no manifest statement and
    no specification;
  * the recorded task is recovered from the append-only review history, so a later
    reconstruction re-emits it and the recorded answer stays replayable.

PROOF KIND AND LIMITS — READ THIS BEFORE CITING THE TEST
========================================================
EVERY VALUE IN THIS FILE IS SYNTHETIC. The source identity (`TEST-M5A-SYNTHETIC` / page 1 /
`TEST-VIEW` / revision `T`), the document digest, the members M1/P1, the plate, the hole
pattern and the reviewer evidence all name a TEST document. They are NOT Sarsfield, NOT S401
and NOT Detail 26/S101, and no synthetic row is stamped with a real sheet's provenance. The
call-out string is the M5 grammar example only.

The genuine Sarsfield evidence is exercised WITHOUT geometry in
`test_real_world_m5a_bolt_callout_source_evidence.py` (S401 Rev E page 12 Detail 26/S101,
the human-transcribed literal, and the real S401 document SHA). S401 Detail 38/S101 was
reviewed as a candidate and is NOT a complete M5A case: the drawing prints no hole pattern
and the human audit pins only the grade fragment `8.8/S BOLTS`; that file pins the finding.

No database, Storage, migration or network is touched, and engineering approval /
fabrication readiness remain FALSE.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import json
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://m5a-bolt-callout.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m5a-bolt-callout-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.bolt_specification import (  # noqa: E402
    BOLT_BINDING_DETAIL_MISMATCH,
    BOLT_BINDING_DRAWING_MISMATCH,
    BOLT_BINDING_PAGE_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_MISMATCH,
)
from app.cad_engine.connection_review_snapshot import build_review_snapshot  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_BOLT_CALLOUT_VALUE,
    STATUS_OPEN,
    TASK_COMPLETE_REVIEW,
    TASK_CONFIRM_AI_VALUES,
    TASK_PROVIDE_BOLT_CALLOUT,
    TASK_PROVIDE_CONNECTION_IDENTITY,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_LOCATION,
    TASK_PROVIDE_PLATE,
    TASK_REVIEW_SPECIFICATION,
    TASK_REVIEW_VALIDATION,
    TASK_SELECT_ATTACHMENT,
    TASK_SELECT_CONNECTION_TYPE,
    TASK_SELECT_MEMBER,
    TASK_SELECT_MEMBER_POSITION_ATTACHMENT,
    TASK_SELECT_POSITION,
    HumanResolution,
    build_resolved_supplement,
)
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.plate_joint_readiness import JointDecisionRead  # noqa: E402
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.project_workflow import (  # noqa: E402
    WorkflowStageFailureError,
    resolve_project_connection,
    start_project_workflow,
)
from app.production_review.project_workflow_resumption import (  # noqa: E402
    RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
    ResumptionRefused,
    bolt_callout_requested_package_ids,
)
from app.production_review_resolution import (  # noqa: E402
    INPUT_REFUSED_BOLT_CALLOUT,
    ResolutionInputRefused,
    _resolutions_with_reviewed_bolt_callout,
    parse_resolution_request,
)

PROJECT_ID = "PROJ-TEST-M5A-SYNTHETIC"
#: SYNTHETIC source identity. This is a TEST document, not Sarsfield/S401/26/S101.
SOURCE_DRAWING_ID = "TEST-M5A-SYNTHETIC"
#: A TEST document digest. It is the digest BOTH the module collection and the reviewed
#: source binding declare; it is not claimed to be any real drawing's hash.
SOURCE_SHA256 = "6f3c1e57a0d24b9c8e15d7f2a493c6b8d0e1f4a7c2b5d8e3f6a9c0b1d2e3f4a5"
SOURCE_PAGE = 1
SOURCE_DETAIL = "TEST-VIEW"
SOURCE_DRAWING_NUMBER = "TEST-M5A"
SOURCE_REVISION = "T"
CONNECTION_ID = "CONN-TEST-M5A-001"

#: SYNTHETIC AI observation, used only to prove the task shows an observation and never a
#: default. It deliberately drops any grade suffix; it is not evidence for anything.
CAPTURED_BOLTS = [{"quantity": 4, "size": "M20", "grade": "8.8"}]

PAGE = {
    "page_number": SOURCE_PAGE,
    "drawing_number": SOURCE_DRAWING_NUMBER,
    "drawing_title": "SYNTHETIC M5A OUTPUT-PATH FIXTURE",
    "revision": SOURCE_REVISION,
    "raw_members": [
        # SYNTHETIC member context. Not a real drawing row; the source identity above is a
        # TEST document, so nothing here is attributed to a real sheet.
        {
            "mark": "M1", "member_type": None, "section": "89x6.0SHS",
            "quantity": 1, "length_mm": 1000, "grid_reference": None,
            "detail_reference": None, "assembly_reference": None, "confidence": 95,
        },
        {
            "mark": "P1", "member_type": "plate", "section": "250x10FL",
            "quantity": 1, "length_mm": 210, "grid_reference": None,
            "detail_reference": None, "assembly_reference": None, "confidence": 95,
        },
    ],
    "raw_connections": [
        {
            # SYNTHETIC connection record. It exercises the production path; it is not a
            # captured drawing record and it makes no masonry/steel claim.
            "detail_reference": SOURCE_DETAIL, "grid_reference": None,
            "connects_members": [], "connection_type": "bolted",
            "bolts": copy.deepcopy(CAPTURED_BOLTS),
            "plates": [{"type": "flange end plate", "thickness_mm": 10,
                        "width_mm": 250, "depth_mm": None}],
            "welds": [], "material": None, "confidence": 65,
        },
    ],
    "parse_failed": False,
    "stop_reason": None,
    "raw_response_excerpt": None,
    "response_shape": "fenced_json",
    "source_region": None,
}

MEMBER_ROWS = {
    "M1": {
        "mark": "M1", "section_name": "89X6.0SHS", "section_name_raw": "89X6.0SHS",
        "section_family": "SHS", "length_mm": 1000, "grade": "450", "quantity": 1,
        "review_status": "approved", "source_page": SOURCE_PAGE,
        "source_drawing_id": SOURCE_DRAWING_ID,
    },
    "P1": {
        "mark": "P1", "section_name": "250X10FL", "section_name_raw": "250X10FL",
        "section_family": "FL", "length_mm": 210, "grade": "300+", "quantity": 1,
        "review_status": "approved", "source_page": SOURCE_PAGE,
        "source_drawing_id": SOURCE_DRAWING_ID, "plate_orientation": "FACE",
    },
}

PLACEMENTS = {
    "M1": MemberPlacement(x=0, y=0, z=0, rotation_x=0, rotation_y=0, rotation_z=0),
    "P1": MemberPlacement(x=0, y=0, z=1000, rotation_x=0, rotation_y=0, rotation_z=0),
}

PLATE = {
    "type": "end_plate", "thickness_mm": 10.0, "width_mm": 250.0,
    "depth_mm": 210.0, "plate_mark": "P1", "hole_pattern_owner_mark": "P1",
}

#: SYNTHETIC reviewed hole pattern: a plain 2x2 grid of clearance holes with NO located-hole
#: source binding. This fixture deliberately does not claim a transcribed hole callout or a
#: source address for the holes: the M5A subject is the bolt call-out, and a synthetic hole
#: pattern must not borrow a real detail's provenance.
HOLES = {
    "quantity": 4,
    "diameter_mm": 22.0,
    # A plain grid spacing is enough for the CAD builder; no centres and no located-hole
    # source binding are claimed, so no hole callout or provenance is borrowed.
    "vertical_spacing_mm": 160.0,
    "horizontal_spacing_mm": 120.0,
}

#: A SYNTHETIC reviewed call-out for the contract/output-path test. The literal is the M5
#: grammar example; the address names the TEST document, never Sarsfield.
BOLT_ANSWER = {
    "source_callout": "4 - M20 8.8/S BOLTS",
    "quantity": 4,
    "nominal_size": "M20",
    "grade_token": "8.8/S",
    "source_binding": {
        "document_sha256": SOURCE_SHA256,
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": SOURCE_REVISION,
        "page_number": SOURCE_PAGE,
        "detail_reference": SOURCE_DETAIL,
    },
}
BOLT_EVIDENCE = (
    "TEST FIXTURE (SYNTHETIC): contract grammar example `4 - M20 8.8/S BOLTS`; "
    "not a source reading.")

ANSWERS = {
    TASK_COMPLETE_REVIEW: None,
    TASK_SELECT_MEMBER: ("M1", "P1"),
    # The grouped member/position/attachment task, when this fixture produces it.
    TASK_SELECT_MEMBER_POSITION_ATTACHMENT: (
        ("M1", "P1"), "END",
        ({"member_mark": "M1", "surface_reference": "END"},
         {"member_mark": "P1", "surface_reference": "START"}),
    ),
    TASK_SELECT_CONNECTION_TYPE: "BOLTED",
    TASK_SELECT_POSITION: "END",
    TASK_SELECT_ATTACHMENT: [
        {"member_mark": "M1", "surface_reference": "END"},
        {"member_mark": "P1", "surface_reference": "START"},
    ],
    TASK_CONFIRM_AI_VALUES: (),
    TASK_PROVIDE_PLATE: PLATE,
    TASK_PROVIDE_HOLE_DIAMETER: HOLES,
    TASK_PROVIDE_LOCATION: {
        "x": 0.0, "y": 0.0, "z": 1000.0,
        "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0,
    },
    TASK_REVIEW_SPECIFICATION: None,
    TASK_REVIEW_VALIDATION: None,
    TASK_PROVIDE_CONNECTION_IDENTITY: CONNECTION_ID,
}


class _Matcher:
    SECTIONS = {
        "89X6.0SHS": {
            "name": "89X6.0SHS", "family": "SHS", "depth": 89.0, "width": 89.0,
            "thickness": 6.0, "weight_per_metre": 14.7,
        },
        "250X10FL": {
            "name": "250X10FL", "family": "FL", "width": 250.0, "thickness": 10.0,
        },
    }

    def match(self, raw_name):
        return self.SECTIONS.get((raw_name or "").strip().upper())


def _plate_joint(mark):
    return JointDecisionRead(decisions=({
        "project_id": PROJECT_ID,
        "plate_mark": mark,
        "carrier_mark": "M1",
        "decision_kind": "RESOLVED_HUMAN",
        "rationale": "M5A SYNTHETIC FIXTURE: reviewed plate at the captured source address",
        "joint_face_statement": "P1 is the reviewed connection plate at the M1 end.",
        "datum_statement": "measured from the M1 member start (test fixture)",
        "datum_offset_mm": None,
        "evidence_document_id": None,
        "evidence_page": None,
        "review_revision": 0,
    },), store_read=True)


@dataclasses.dataclass(frozen=True)
class _Built:
    workflow: object
    acceptance: object
    package: object
    root: Path
    package_id: str


def _start(root: Path, *, request_bolt: bool) -> tuple[object, object, str]:
    page = copy.deepcopy(PAGE)
    marks = tuple(member["mark"] for member in page["raw_members"])
    entry = {
        **page["raw_connections"][0],
        "page_num": SOURCE_PAGE,
        "source_drawing_number": page["drawing_number"],
        "source_revision": page["revision"],
    }
    full = intake_page_extractions(
        [page], project_id=PROJECT_ID, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=1)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT_ID, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, source_document_sha256=SOURCE_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    package_id = scoped.candidates[0].review_package_id
    workflow = start_project_workflow(
        scoped, intake=intake, member_rows=MEMBER_ROWS,
        member_placements=PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint,
        request_bolt_callout_package_ids=(package_id,) if request_bolt else (),
    )
    return workflow, intake, package_id


def _resolutions(workflow, *, bolt_answer=None, bolt_evidence=BOLT_EVIDENCE):
    group = workflow._exception_package.connection_tasks[0]
    answers = copy.deepcopy(ANSWERS)
    if bolt_answer is not None:
        answers[TASK_PROVIDE_BOLT_CALLOUT] = copy.deepcopy(bolt_answer)
    resolutions = []
    for task in group.tasks:
        resolutions.append(HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            copy.deepcopy(answers[task.task_type]),
            evidence=(
                bolt_evidence if task.task_type == TASK_PROVIDE_BOLT_CALLOUT
                else ("TEST FIXTURE" if task.task_type not in
                      (TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                      else "TEST FIXTURE: reviewed plate and hole pattern.")),
        ))
    return resolutions


def _build(root: Path, *, request_bolt=True, bolt_answer=BOLT_ANSWER) -> _Built:
    workflow, _intake, package_id = _start(root, request_bolt=request_bolt)
    resolutions = _resolutions(workflow, bolt_answer=bolt_answer)
    workflow = resolve_project_connection(
        workflow, package_id=package_id, resolutions=resolutions,
        output_dir=root / "drawings",
        general_notes=("TEST FIXTURE: reviewed connection.",),
        general_notes_source="TEST FIXTURE",
        drawing_date=datetime.date(2026, 1, 1))
    acceptance = accept_production_job(workflow)
    package = build_fabrication_package(acceptance, output_dir=root / "package")
    return _Built(workflow=workflow, acceptance=acceptance, package=package,
                  root=root, package_id=package_id)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m5a-bolt-callout"))


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


def _primary_text(package, package_dir: Path) -> str:
    primary = next(item for item in package.items if item.artifact_kind is None)
    return _text(package_dir / primary.packaged_path)


# ======================================================================================
# 1. The optional task is explicit, non-blocking, and shows only an observation.
# ======================================================================================
def test_the_bolt_callout_task_is_emitted_only_when_explicitly_requested(tmp_path):
    requested, _intake, _pid = _start(tmp_path / "requested", request_bolt=True)
    tasks = requested._exception_package.connection_tasks[0].tasks
    bolt = [task for task in tasks if task.task_type == TASK_PROVIDE_BOLT_CALLOUT]
    assert len(bolt) == 1
    task = bolt[0]
    assert task.answer_type == ANSWER_BOLT_CALLOUT_VALUE
    assert task.blocker_codes == ()                # never a blocker
    assert task.field_name is None                 # addresses no engineering field
    assert task.status == STATUS_OPEN
    # The AI observation is displayed as an OBSERVATION, not an answer or a default.
    assert "AI bolt observation (NOT a specification)" in (task.current_ai_value or "")
    assert "M20" in (task.current_ai_value or "")

    baseline, _intake, _pid = _start(tmp_path / "baseline", request_bolt=False)
    baseline_tasks = baseline._exception_package.connection_tasks[0].tasks
    assert not any(
        task.task_type == TASK_PROVIDE_BOLT_CALLOUT for task in baseline_tasks)


def test_the_request_payload_parses_the_source_callout(tmp_path):
    request = parse_resolution_request({
        "expected_revision": 0,
        "resolutions": [{
            "task_id": "task-1", "task_type": TASK_COMPLETE_REVIEW,
            "answer_type": "APPROVE_REVIEW", "answer": True,
        }],
        "reviewed_bolt_specifications": [{
            **BOLT_ANSWER, "evidence": BOLT_EVIDENCE,
        }],
    })
    assert len(request.reviewed_bolt_specifications) == 1
    callout = request.reviewed_bolt_specifications[0]
    assert callout.evidence == BOLT_EVIDENCE
    spec = callout.specification
    assert (spec.quantity, spec.nominal_size, spec.grade_token) == (4, "M20", "8.8/S")
    assert spec.source_address.drawing_id == SOURCE_DRAWING_ID
    assert spec.source_address.page_number == SOURCE_PAGE
    assert spec.source_address.detail_reference == SOURCE_DETAIL


@pytest.mark.parametrize("payload, marker", [
    # A literal that disagrees with its own structured fields.
    ({**BOLT_ANSWER, "quantity": 2, "evidence": BOLT_EVIDENCE}, "do not agree"),
    # The capture's AI grade token instead of the source's verbatim token.
    ({**BOLT_ANSWER, "grade_token": "8.8", "evidence": BOLT_EVIDENCE}, "do not agree"),
    # A location bearing field — a call-out never locates a weld/hole.
    ({**BOLT_ANSWER, "evidence": BOLT_EVIDENCE, "location": "p12"}, "carries ['location']"),
    # No reviewer evidence.
    ({**BOLT_ANSWER, "evidence": "   "}, "evidence"),
])
def test_a_malformed_request_callout_is_refused(payload, marker):
    with pytest.raises(ResolutionInputRefused) as refused:
        parse_resolution_request({
            "expected_revision": 0,
            "resolutions": [{
                "task_id": "task-1", "task_type": TASK_COMPLETE_REVIEW,
                "answer_type": "APPROVE_REVIEW", "answer": True,
            }],
            "reviewed_bolt_specifications": [payload],
        })
    assert refused.value.code == INPUT_REFUSED_BOLT_CALLOUT
    assert marker in str(refused.value)


def test_the_production_conversion_records_the_answer_against_the_connection_task(tmp_path):
    workflow, _intake, package_id = _start(tmp_path / "convert", request_bolt=True)
    callout = parse_resolution_request({
        "expected_revision": 0,
        "resolutions": [{
            "task_id": "task-1", "task_type": TASK_COMPLETE_REVIEW,
            "answer_type": "APPROVE_REVIEW", "answer": True,
        }],
        "reviewed_bolt_specifications": [{
            **BOLT_ANSWER, "evidence": BOLT_EVIDENCE}],
    }).reviewed_bolt_specifications[0]
    effective = _resolutions_with_reviewed_bolt_callout(
        resolutions=(), callouts=(callout,), package_id=package_id,
        exception_package=workflow._exception_package,
    )
    assert len(effective) == 1
    recorded = effective[0]
    assert recorded.task_type == TASK_PROVIDE_BOLT_CALLOUT
    assert recorded.answer_type == ANSWER_BOLT_CALLOUT_VALUE
    assert recorded.evidence == BOLT_EVIDENCE
    assert recorded.answer["source_callout"] == "4 - M20 8.8/S BOLTS"
    assert recorded.answer["grade_token"] == "8.8/S"
    assert recorded.answer["source_binding"]["detail_reference"] == SOURCE_DETAIL

    # The same task answered twice is refused, never applied twice.
    with pytest.raises(Exception, match="supplied twice"):
        _resolutions_with_reviewed_bolt_callout(
            resolutions=effective, callouts=(callout,), package_id=package_id,
            exception_package=workflow._exception_package,
        )


# ======================================================================================
# 2. Fail-closed binding — nothing is generated from an unbound call-out.
# ======================================================================================
@pytest.mark.parametrize("override, reason", [
    ({"drawing_id": "TEST-M5A-OTHER"}, BOLT_BINDING_DRAWING_MISMATCH),
    ({"page_number": 2}, BOLT_BINDING_PAGE_MISMATCH),
    ({"detail_reference": "TEST-OTHER-VIEW"}, BOLT_BINDING_DETAIL_MISMATCH),
    ({"document_sha256": "b" * 64}, BOLT_BINDING_SOURCE_SHA_MISMATCH),
])
def test_a_mismatched_source_address_is_refused_before_generation(
        tmp_path, override, reason):
    broken = copy.deepcopy(BOLT_ANSWER)
    broken["source_binding"].update(override)
    with pytest.raises(WorkflowStageFailureError, match="does not bind") as refused:
        _build(tmp_path / "mismatch", bolt_answer=broken)
    assert reason in str(refused.value)
    assert not (tmp_path / "mismatch" / "drawings").exists() or not any(
        (tmp_path / "mismatch" / "drawings").rglob("*.pdf"))


def test_a_literal_that_disagrees_with_its_fields_is_refused(tmp_path):
    broken = copy.deepcopy(BOLT_ANSWER)
    broken["quantity"] = 2
    with pytest.raises(Exception, match="do not agree"):
        _build(tmp_path / "literal", bolt_answer=broken)


# ======================================================================================
# 3. The valid reviewed call-out reaches the drawing, the verifier and the manifest.
# ======================================================================================
def test_the_valid_callout_is_printed_and_verified(built):
    assert built.acceptance.status == "ACCEPTED"
    assert built.package.status == "READY"
    connection = built.workflow.connections[0]
    assert connection.verification_status == "VERIFIED"

    package_dir = Path(built.package.manifest_path).parent
    text = _primary_text(built.package, package_dir)
    assert ('BOLT CALL-OUT (SOURCE): 4 × M20, GRADE TOKEN "8.8/S" — '
            "NOMINAL DESIGNATION ONLY") in text
    assert "BOLT CALL-OUT SOURCE: TEST-M5A-SYNTHETIC PAGE 1 DETAIL TEST-VIEW" in text
    assert "NOT HARDWARE SUPPLIED" in text

    # The reviewed specification reached the connection and the drawing verifier.
    record = built.workflow.connection_records[0]
    assert record.verification_result.verification_status == "VERIFIED"
    specification = record.pipeline.specification
    assert len(specification.reviewed_bolt_specifications) == 1
    recorded = specification.reviewed_bolt_specifications[0]
    assert (recorded.quantity, recorded.nominal_size, recorded.grade_token) == (
        4, "M20", "8.8/S")
    assert recorded.source_address.detail_reference == SOURCE_DETAIL


def test_the_manifest_states_source_callout_not_hardware(built):
    manifest_path = Path(built.package.manifest_path)
    manifest = json.loads(manifest_path.read_text())
    primary = next(
        item for item in manifest["drawings"] if "artifact_kind" not in item)
    observed = dict(primary["observed"])
    assert observed["source_bolt_callout"] == '4 x M20, GRADE TOKEN "8.8/S"'
    assert observed["source_bolt_callout_source"] == (
        "TEST-M5A-SYNTHETIC PAGE 1 DETAIL TEST-VIEW")
    statement = observed["source_bolt_callout_statement"]
    assert "SOURCE CALL-OUT" in statement
    assert "NOT CONFIRMATION THAT HARDWARE IS SUPPLIED" in statement
    for absent in ("LENGTH", "STANDARD", "THREAD", "FINISH", "NUTS", "WASHERS",
                   "ANCHORS"):
        assert absent in statement
    # The manifest never claims engineering approval or fabrication readiness.
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False


def test_the_ai_observation_alone_authorizes_nothing(tmp_path):
    built = _build(tmp_path / "no-callout", request_bolt=False)
    assert built.acceptance.status == "ACCEPTED"
    package_dir = Path(built.package.manifest_path).parent
    text = _primary_text(built.package, package_dir)
    assert "BOLT CALL-OUT (SOURCE):" not in text
    assert "BOLT CALL-OUT SOURCE:" not in text
    manifest = json.loads(Path(built.package.manifest_path).read_text())
    primary = next(
        item for item in manifest["drawings"] if "artifact_kind" not in item)
    observed = dict(primary["observed"])
    assert "source_bolt_callout_statement" not in observed
    specification = built.workflow.connection_records[0].pipeline.specification
    assert tuple(specification.reviewed_bolt_specifications or ()) == ()


# ======================================================================================
# 4. The recorded task is durable — a later reconstruction recovers it.
# ======================================================================================
def test_the_recorded_bolt_task_is_recovered_from_history(tmp_path):
    workflow, _intake, package_id = _start(tmp_path / "history", request_bolt=True)
    evidence_rows = {"steel_members": [], "connections": []}
    # Revision 0: the task is OPEN but its REQUEST is already recorded.
    revision0 = build_review_snapshot(
        workflow, project_id=PROJECT_ID, evidence_rows=evidence_rows)
    assert bolt_callout_requested_package_ids((revision0,)) == (package_id,)
    open_task = next(
        task for task in revision0.items[0].tasks
        if task.get("task_type") == TASK_PROVIDE_BOLT_CALLOUT)
    assert open_task.get("resolution") is None

    # Revision 1: the reviewed ANSWER is recorded through the connection's own task.
    resolutions = _resolutions(workflow, bolt_answer=BOLT_ANSWER)
    workflow = resolve_project_connection(
        workflow, package_id=package_id, resolutions=resolutions,
        output_dir=tmp_path / "history" / "drawings",
        general_notes=("TEST FIXTURE: reviewed connection.",),
        general_notes_source="TEST FIXTURE",
        drawing_date=datetime.date(2026, 1, 1))
    revision1 = build_review_snapshot(
        workflow, project_id=PROJECT_ID, evidence_rows=evidence_rows,
        previous_revision=0,
        prior_items={item.review_package_id: item for item in revision0.items},
    )
    recorded_task = next(
        task for task in revision1.items[0].tasks
        if task.get("task_type") == TASK_PROVIDE_BOLT_CALLOUT)
    resolution = recorded_task.get("resolution")
    assert isinstance(resolution, dict)
    assert resolution["answer_type"] == ANSWER_BOLT_CALLOUT_VALUE
    assert resolution["answer"]["source_callout"] == "4 - M20 8.8/S BOLTS"
    assert resolution["answer"]["grade_token"] == "8.8/S"
    assert resolution["evidence"] == BOLT_EVIDENCE
    assert bolt_callout_requested_package_ids((revision0, revision1)) == (package_id,)

    # A recorded task with the wrong answer shape is refused, never guessed.
    item = dataclasses.replace(
        revision1.items[0],
        tasks=tuple(
            {**task, "answer_type": "SOME_OTHER_VALUE"}
            if task.get("task_type") == TASK_PROVIDE_BOLT_CALLOUT else task
            for task in revision1.items[0].tasks),
    )
    broken = dataclasses.replace(revision1, items=(item,))
    with pytest.raises(ResumptionRefused) as refused:
        bolt_callout_requested_package_ids((broken,))
    assert refused.value.code == RESUMPTION_BOLT_CALLOUT_CONTRADICTORY
