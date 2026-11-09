"""M8D — THE RECORDED PLACEMENT ANSWER REACHES THE PRODUCTION COMPOSITION.

WHAT THIS PROVES
================
A reviewed `COMPONENT_PLACEMENTS_VALUE` answer submitted through the real
`resolve_production_connection` path is persisted on the connection's task, decoded from
the PERSISTED/REPLAYED exception package (never the request object), validated against the
project's actual CURRENT frame, composed into an occurrence-aware assembly, drawn, verified
by the real independent verifier, and consumed by the real package composition.

The source fixture is the M5A SYNTHETIC page (`TEST-M5A-SYNTHETIC`), not a captured drawing.
Every placement transform and citation is explicitly synthetic. No database, Storage,
network, migration or Git mutation is performed; the route's external collaborators are the
existing M67F/M5A test doubles.

WHAT IS NOT CLAIMED
===================
A technically VERIFIED sheet is a software-readiness outcome. `engineering_approved` and
`fabrication_ready` remain False. No Sarsfield/A001 assembly is instantiated, and no source
coordinate is claimed.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m8d-route.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m8d-route-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.cad_engine.connection_locations as locations  # noqa: E402
import app.production_coordinate_frames as frames_module  # noqa: E402
import app.production_review_resolution as resolution  # noqa: E402
from app.cad_engine.component_placements import (  # noqa: E402
    PLACEMENT_PROBLEM_UNEXPECTED,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    dispatch_reviewed_placement_drawing,
)
from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    ReviewSnapshot,
    ReviewSnapshotItem,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    CHECK_ARTIFACT_HASH,
    CHECK_FAILED,
    VERIFICATION_STATUS_FAILED,
    verify_reviewed_placement_drawing,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    TASK_PROVIDE_COMPONENT_PLACEMENTS as TASK_PLACEMENT,
)
from app.production_review.project_workflow_resumption import (  # noqa: E402
    RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
    ResumptionRefused,
    component_placement_recorded_assemblies,
    component_placement_requested_package_ids,
)
from app.production_review_resolution import (  # noqa: E402
    INPUT_REFUSED_COMPONENT_PLACEMENT,
    ResolutionInputRefused,
    parse_resolution_request,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_LOCATION_VALUE,
    TASK_PROVIDE_COMPONENT_PLACEMENTS,
    HumanResolution,
)
from app.cad_engine.project_coordinate_frames import (  # noqa: E402
    HANDEDNESS_RIGHT_HANDED,
    ROTATION_UNITS_DEGREES,
    UNITS_MM,
)
from app.production_review_resolution import (  # noqa: E402
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME,
    ResolutionRequest,
    ResolutionRouteRefused,
    ReviewedComponentPlacements,
)
from tests.m8g_synthetic_schedule import (  # noqa: E402
    schedule_provider,
    synthetic_schedule,
)
from tests.test_real_world_m5a_bolt_callout_production import (  # noqa: E402
    ANSWERS,
    MEMBER_ROWS,
    PAGE,
    PLACEMENTS,
    SOURCE_DRAWING_ID,
    SOURCE_SHA256,
    _Matcher,
)
from tests.test_real_world_m67f_production_route_package import (  # noqa: E402
    OWNER,
    _ArtifactClient,
    _Claim,
    _ReviewStore,
)

ASSEMBLY_ID = "A001-SYNTHETIC-M5A"
FRAME_ID = "FRAME-M8D-SYNTHETIC"
INSTANCE = "11111111-1111-4111-8111-111111111111"
#: A canonical UUID is required by the production artifact identity rule. The fixture is
#: still the M5A SYNTHETIC page; only its project identity is provided as a UUID.
PROJECT = "33333333-4444-4555-8666-777777777777"
CITATION = "SYNTHETIC M8D CONTRACT VALUE — not a reviewed drawing decision"
EVIDENCE = "SYNTHETIC M8D reviewer evidence; no source coordinate exists."


def _binding():
    import types

    return types.SimpleNamespace(
        project_id=PROJECT,
        identity=types.SimpleNamespace(user_id=OWNER))


def _plate_joint(mark):
    from app.cad_engine.plate_joint_readiness import JointDecisionRead

    return JointDecisionRead(decisions=({
        "project_id": PROJECT, "plate_mark": mark, "carrier_mark": "M1",
        "decision_kind": "RESOLVED_HUMAN",
        "rationale": "SYNTHETIC M8D fixture: reviewed plate at the test address",
        "joint_face_statement": "P1 is the reviewed connection plate at the M1 end.",
        "datum_statement": "measured from the M1 member start (test fixture)",
        "datum_offset_mm": None, "evidence_document_id": None, "evidence_page": None,
        "review_revision": 0,
    },), store_read=True)


def _frame_row() -> dict:
    return {
        "project_id": PROJECT,
        "frame_revision": 1,
        "name": "M8D SYNTHETIC PROJECT FRAME",
        "origin_description": "SYNTHETIC origin at the test member start",
        "x_axis_description": "SYNTHETIC project X",
        "y_axis_description": "SYNTHETIC project Y",
        "z_axis_description": "SYNTHETIC project Z (member length)",
        "units": UNITS_MM,
        "rotation_units": ROTATION_UNITS_DEGREES,
        "handedness": HANDEDNESS_RIGHT_HANDED,
        "rationale": "SYNTHETIC M8D test frame; not a reviewed engineering frame",
        "declared_by": OWNER,
        "current": True,
        "id": FRAME_ID,
    }


def _start_with_placements(root: Path):
    """The M5A synthetic workflow, with the optional placement task explicitly requested."""
    import dataclasses as _dc

    from app.cad_engine.project_connection_review import (
        create_project_connection_collection,
    )
    from app.cad_engine.project_extraction_intake import intake_page_extractions
    from app.cad_engine.project_workflow import start_project_workflow

    page = copy.deepcopy(PAGE)
    marks = tuple(member["mark"] for member in page["raw_members"])
    entry = {
        **page["raw_connections"][0],
        "page_num": 1,
        "source_drawing_number": page["drawing_number"],
        "source_revision": page["revision"],
    }
    full = intake_page_extractions(
        [page], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=1)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING_ID,
        known_member_marks=marks, source_document_sha256=SOURCE_SHA256)
    intake = _dc.replace(full, collection=scoped)
    package_id = scoped.candidates[0].review_package_id
    workflow = start_project_workflow(
        scoped, intake=intake, member_rows=MEMBER_ROWS,
        member_placements=PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint,
        request_component_placement_package_ids=(package_id,),
        component_placement_assembly_reference=ASSEMBLY_ID,
    )
    return workflow, package_id


def _placement_answer(*, frame_id=FRAME_ID, extra_occurrence=False,
                      unresolved=False) -> dict:
    def entry(kind, mark, occurrence, transform):
        return {
            "component_id": f"{kind}:{mark}", "component_kind": kind,
            "component_mark": mark, "occurrence": occurrence,
            "decision_state": "UNRESOLVED" if unresolved and kind == "MEMBER"
            and mark == "M1" else "SUPPLIED",
            "rationale": "SYNTHETIC M8D reviewer placement decision",
            "frame_id": frame_id,
            "x_mm": transform[0], "y_mm": transform[1], "z_mm": transform[2],
            "rotation_x_deg": transform[3], "rotation_y_deg": transform[4],
            "rotation_z_deg": transform[5],
            "geometry_provenance": "HUMAN_REVIEWED",
            "source_citation": CITATION,
        }

    if unresolved:
        components = [{
            "component_id": "MEMBER:M1", "component_kind": "MEMBER",
            "component_mark": "M1", "occurrence": 1,
            "decision_state": "UNRESOLVED",
            "rationale": "SYNTHETIC M8D: reviewer could not establish the placement",
            "unresolved_dofs": [
                "x", "y", "z", "rotation_x", "rotation_y", "rotation_z"],
            "geometry_provenance": "HUMAN_REVIEWED",
        }]
    else:
        components = [
            entry("MEMBER", "M1", 1, (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
            entry("MEMBER", "P1", 1, (0.0, 0.0, 1000.0, 0.0, 0.0, 0.0)),
            entry("PLATE", "P1", 1, (0.0, 0.0, 1000.0, 0.0, 0.0, 0.0)),
        ]
        if extra_occurrence:
            components.append(
                entry("MEMBER", "M1", 2, (500.0, 0.0, 0.0, 0.0, 0.0, 0.0)))
    return {"assembly_id": ASSEMBLY_ID, "components": components}


def _request(workflow, *, frame_id=FRAME_ID, answer=None) -> ResolutionRequest:
    group = workflow._exception_package.connection_tasks[0]
    resolutions = []
    for task in group.tasks:
        if task.task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS:
            continue
        task_answer = copy.deepcopy(ANSWERS[task.task_type])
        if task.answer_type == ANSWER_LOCATION_VALUE and isinstance(task_answer, dict):
            # The location answer is bound to the real frame; the placement answer's own
            # frame is the subject of the separate frame tests.
            task_answer["frame_id"] = FRAME_ID
        resolutions.append(HumanResolution(
            task.task_id, task.task_type, task.answer_type, task_answer,
            evidence="SYNTHETIC M8D fixture answer"))
    return ResolutionRequest(
        expected_revision=0, resolutions=tuple(resolutions),
        reviewed_component_placements=ReviewedComponentPlacements(
            assembly_id=ASSEMBLY_ID,
            answer=_placement_answer(frame_id=frame_id)
            if answer is None else answer,
            evidence=EVIDENCE),
    )


def _drive(monkeypatch, tmp_path, *, frame_id=FRAME_ID, frame_state="CURRENT",
           answer=None, schedule_mapping=None):
    workflow, package_id = _start_with_placements(tmp_path)
    request = _request(workflow, frame_id=frame_id, answer=answer)
    store = _ReviewStore()
    store.recorded_kwargs = []
    original_record = store.record_project_review

    def record(binding, resolved, **kwargs):
        store.recorded_kwargs.append(kwargs)
        return original_record(binding, resolved, **kwargs)

    store.record_project_review = record
    claim = _Claim()
    pointer_calls: list[dict] = []
    artifacts = _ArtifactClient()
    # M8G — an EXPLICIT test membership source for the synthetic assembly. Production
    # always composes the schedule from recorded evidence; this helper is never reachable
    # from a request.
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider(
            {ASSEMBLY_ID: synthetic_schedule(ASSEMBLY_ID, ("M1", "P1"))}
            if schedule_mapping is None else schedule_mapping))

    monkeypatch.setattr(resolution, "_review_store", lambda: store)
    monkeypatch.setattr(
        resolution, "instance_for_resolution",
        lambda *a, **k: type("I", (), {"review_instance_id": INSTANCE})())
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(
        resolution, "resume_project_workflow",
        lambda *a, **k: type("R", (), {
            "workflow": workflow, "head_revision": 0,
            "source_disagreements_by_package_id": {},
            "capture_run_ids": ("run-m8d",), "agreements": (),
        })())
    monkeypatch.setattr(
        resolution, "record_fabrication_pointer",
        lambda **kwargs: pointer_calls.append(dict(kwargs)))
    # The location binder reads the frame identity; the placement branch reads the
    # project's state + id. Keeping the identity present isolates the placement refusal.
    monkeypatch.setattr(locations, "current_frame_identity",
                        lambda project_id, *, client=None: FRAME_ID)
    monkeypatch.setattr(
        frames_module, "current_frame_rows_for_project",
        lambda project_id, *, client=None: (
            (_frame_row(),) if frame_state == "CURRENT" else ()))
    real_upload = resolution.upload_verified_artifact
    real_package_upload = resolution.upload_package_drawing

    def connection_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_upload(**kwargs)

    def package_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_package_upload(**kwargs)

    monkeypatch.setattr(resolution, "upload_package_drawing", package_upload)
    monkeypatch.setattr(resolution, "upload_verified_artifact", connection_upload)

    outcome = resolution.resolve_production_connection(
        binding=_binding(), package_id=package_id, request=request,
        artifact_client=artifacts, review_client=None, claim_client=None,
        pointer_client=None, section_matcher=_Matcher(), repository=None,
        history=(), working_dir=tmp_path)
    return outcome, workflow, package_id, store, claim, artifacts


def _sheet_text(path: Path) -> str:
    raw = " ".join((page.extract_text() or "") for page in PdfReader(path).pages)
    return " ".join(raw.split())


# ======================================================================================
# 1. The recorded answer reaches the real composition.
# ======================================================================================
def test_the_recorded_placement_answer_is_persisted_composed_drawn_and_verified(
        monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)

    # Persisted on the connection's task, not only in the request object.
    recorded = store.recorded[-1]
    group = next(g for g in recorded.exception_package.connection_tasks
                 if g.review_package_id == package_id)
    task = next(t for t in group.tasks
                if t.task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS)
    assert task.resolution is not None
    assert task.resolution.answer["assembly_id"] == ASSEMBLY_ID
    assert len(task.resolution.answer["components"]) == 3

    # Composed from the RECORDED package; all three occurrences applied.
    assert outcome.placement is not None
    assert outcome.placement["complete"] is True, outcome.placement
    assert outcome.placement["applied_count"] == 3
    assert outcome.placement["assembly_id"] == ASSEMBLY_ID
    assert outcome.placement["verification_status"] == "VERIFIED"
    assert outcome.placement["artifact_filename"].endswith("-assembly.pdf")
    assert "COMPONENT_PLACEMENT_VERIFIABLE" in {
        check["code"] for check in outcome.placement["checks"]}

    package = outcome.to_response()["package"]
    assert package["status"] == "READY", (package, outcome.placement)
    block = package["manifest"]["reviewed_placement"]
    assert block["validation"] == {"complete": True, "problems": []}
    labels = {row["component_id"] + f"#{row['occurrence']}"
              for row in block["components"]}
    assert labels == {"MEMBER:M1#1", "MEMBER:P1#1", "PLATE:P1#1"}
    for row in block["components"]:
        assert row["geometry_provenance"] == "HUMAN_REVIEWED"
        assert row["placement_provenance"] == "HUMAN_SUPPLEMENTED"
        assert row["source_citation"] == CITATION
        assert row["review_evidence"] == EVIDENCE
        assert "never a source-derived fact" in row["statement"]

    readiness = package["manifest"]["readiness"]
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False

    # The actual sheet exists and carries the occurrence-qualified rows and disclaimers.
    sheet = next(
        path for path in tmp_path.rglob(outcome.placement["artifact_filename"])
        if path.is_file())
    text = _sheet_text(sheet)
    for label in ("MEMBER M1 #1", "MEMBER P1 #1", "PLATE P1 #1"):
        assert text.count(label) >= 2, label
    assert "NO SOURCE COORDINATE OR ORIENTATION EXISTS" in text
    assert "NOT ENGINEERING APPROVAL; NOT FABRICATION-READY" in text
    # No local paths or raw exception text on the wire.
    rendered = json.dumps(outcome.to_response())
    assert str(tmp_path) not in rendered


# ======================================================================================
# 2. Frame binding.
# ======================================================================================
def test_a_stale_frame_is_refused_before_anything_is_recorded(monkeypatch, tmp_path):
    workflow, package_id = _start_with_placements(tmp_path / "stale")
    request = _request(workflow, frame_id="STALE-FRAME")
    store = _ReviewStore()
    claim = _Claim()

    monkeypatch.setattr(resolution, "_review_store", lambda: store)
    monkeypatch.setattr(
        resolution, "instance_for_resolution",
        lambda *a, **k: type("I", (), {"review_instance_id": INSTANCE})())
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(
        resolution, "resume_project_workflow",
        lambda *a, **k: type("R", (), {
            "workflow": workflow, "head_revision": 0,
            "source_disagreements_by_package_id": {},
            "capture_run_ids": (), "agreements": (),
        })())
    monkeypatch.setattr(
        frames_module, "current_frame_rows_for_project",
        lambda project_id, *, client=None: (_frame_row(),))
    monkeypatch.setattr(locations, "current_frame_identity",
                        lambda project_id, *, client=None: FRAME_ID)
    monkeypatch.setattr(
        resolution, "record_fabrication_pointer", lambda **kwargs: None)

    with pytest.raises(ResolutionRouteRefused) as refused:
        resolution.resolve_production_connection(
            binding=_binding(), package_id=package_id, request=request,
            artifact_client=_ArtifactClient(), review_client=None,
            claim_client=None, pointer_client=None, section_matcher=_Matcher(),
            repository=None, history=(), working_dir=tmp_path)
    assert refused.value.code == RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME
    assert store.recorded == []
    assert claim.releases


def test_no_current_frame_is_refused(monkeypatch, tmp_path):
    with pytest.raises(ResolutionRouteRefused) as refused:
        _drive(monkeypatch, tmp_path, frame_state="NONE")
    assert refused.value.code == RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME


def test_unresolved_placements_block_the_package_with_named_problems(
        monkeypatch, tmp_path):
    outcome, *_ = _drive(
        monkeypatch, tmp_path, answer=_placement_answer(unresolved=True))
    assert outcome.placement["complete"] is False
    assert any("PLACEMENT_UNRESOLVED" in problem
               for problem in outcome.placement["problems"])
    package = outcome.to_response()["package"]
    assert package["status"] == "BLOCKED"
    block = package["manifest"]["reviewed_placement"]
    assert block["validation"]["complete"] is False


def test_an_occurrence_above_the_source_quantity_blocks_the_package(
        monkeypatch, tmp_path):
    outcome, *_ = _drive(
        monkeypatch, tmp_path, answer=_placement_answer(extra_occurrence=True))
    assert outcome.placement["complete"] is False
    assert any(PLACEMENT_PROBLEM_UNEXPECTED in problem
               for problem in outcome.placement["problems"])
    assert outcome.to_response()["package"]["status"] == "BLOCKED"


def test_a_missing_occurrence_blocks_the_package(monkeypatch, tmp_path):
    answer = _placement_answer()
    answer["components"] = [
        component for component in answer["components"]
        if component["component_id"] != "PLATE:P1"]
    outcome, *_ = _drive(monkeypatch, tmp_path, answer=answer)
    assert outcome.placement["complete"] is False
    assert any("PLACEMENT_MISSING" in problem
               for problem in outcome.placement["problems"])
    assert outcome.to_response()["package"]["status"] == "BLOCKED"


def test_a_placements_only_request_records_a_real_answer():
    request = parse_resolution_request({
        "expected_revision": 0,
        "resolutions": [],
        "reviewed_component_placements": {
            **_placement_answer(), "evidence": EVIDENCE,
        },
    })
    assert request.resolutions == ()
    assert request.reviewed_component_placements.assembly_id == ASSEMBLY_ID
    assert len(request.reviewed_component_placements.answer["components"]) == 3


def test_an_empty_request_without_placements_is_still_refused():
    with pytest.raises(ResolutionInputRefused) as refused:
        parse_resolution_request({"expected_revision": 0, "resolutions": []})
    assert refused.value.code == "INPUT_REFUSED_NO_RESOLUTIONS"


def test_a_duplicate_occurrence_is_refused_at_the_request_boundary():
    answer = _placement_answer()
    answer["components"].append(copy.deepcopy(answer["components"][0]))
    with pytest.raises(ResolutionInputRefused) as refused:
        parse_resolution_request({
            "expected_revision": 0,
            "resolutions": [{
                "task_id": "task-1", "task_type": "COMPLETE_REVIEW",
                "answer_type": "APPROVE_REVIEW", "answer": None,
            }],
            "reviewed_component_placements": {
                **answer, "evidence": EVIDENCE,
            },
        })
    assert refused.value.code == INPUT_REFUSED_COMPONENT_PLACEMENT


# ======================================================================================
# 4. Reconstruction/resumption recovery.
# ======================================================================================
def _snapshot(*, answer=None, answered=True) -> ReviewSnapshot:
    task = {
        "task_id": "RP-0001-T09",
        "task_type": TASK_PLACEMENT,
        "answer_type": ANSWER_COMPONENT_PLACEMENTS_VALUE,
        "assembly_reference": ASSEMBLY_ID,
        "resolution": (
            {"answer_type": ANSWER_COMPONENT_PLACEMENTS_VALUE,
             "answer": answer if answer is not None else _placement_answer(),
             "evidence": EVIDENCE}
            if answered else None),
    }
    item = ReviewSnapshotItem(
        review_package_id="RP-0001", connection_id="C-1", decision="AUTO",
        output_status="GENERATED", verification_status="VERIFIED",
        last_processed_revision=1, blocker_codes=(), warning_codes=(),
        ai_readings={}, evidence={}, provenance={}, tasks=(task,),
        generated_files=())
    return ReviewSnapshot(
        project_id=PROJECT, review_revision=1, project_status="READY",
        evidence_identity={}, evidence_run_ids=(), items=(item,))


def test_the_recorded_assembly_reference_is_recovered_per_package():
    snapshot = _snapshot()
    assert component_placement_requested_package_ids((snapshot,)) == ("RP-0001",)
    assert component_placement_recorded_assemblies((snapshot,)) == {
        "RP-0001": ASSEMBLY_ID}


def test_an_unanswered_placement_task_recovers_its_structured_assembly():
    snapshot = _snapshot(answered=False)
    assert component_placement_requested_package_ids((snapshot,)) == ("RP-0001",)
    # M8F — the assembly reference is a STRUCTURED task field, so an OPEN task can be
    # re-emitted on a later resume without parsing the question prose.
    assert component_placement_recorded_assemblies((snapshot,)) == {
        "RP-0001": ASSEMBLY_ID}


def test_two_recorded_assemblies_for_one_package_are_refused():
    first = _snapshot()
    other = _snapshot(answer={
        **_placement_answer(), "assembly_id": "A002-OTHER-SYNTHETIC"})
    with pytest.raises(ResumptionRefused) as refused:
        component_placement_recorded_assemblies((first, other))
    assert refused.value.code == RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY


# ======================================================================================
# 3. Verifier tamper detection.
# ======================================================================================
def test_the_verifier_refuses_bytes_changed_after_dispatch(tmp_path):
    from tests.test_real_world_m8b_placement_review_to_drawing import _build

    assembly = _build()
    dispatch = dispatch_reviewed_placement_drawing(assembly, tmp_path)
    assert dispatch.artifact_sha256 is not None
    sheet = dispatch.generated_files[0]
    sheet.write_bytes(sheet.read_bytes() + b"\n% M8D TAMPER\n")

    result = verify_reviewed_placement_drawing(dispatch, assembly=assembly)
    assert result.verification_status == VERIFICATION_STATUS_FAILED
    check = next(c for c in result.checks if c.code == CHECK_ARTIFACT_HASH)
    assert check.status == CHECK_FAILED
