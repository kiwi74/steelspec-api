"""M67F — THE REAL SINGLE-CONNECTION PRODUCTION RESOLVE DELIVERS A READY PACKAGE.

WHAT THIS PROVES
================
This is the end-to-end proof the M67E review found missing. It drives the REAL
`resolve_production_connection` composition over a FRESH, genuine Sarsfield FABS 002 VIEW B-B
single-connection workflow:

    request -> resume (double carrying the genuine workflow) -> real 7AJ resolver
    -> real 7AF dispatch / 7AG verification -> J22 revision (double)
    -> real pointer writer (injected client double) -> real M67F package composition
    -> storage double -> response.

It asserts the connection gates, the recorded revision, the pointer, the package status,
every uploaded byte's hash, the review-instance-scoped package paths, the supplied Sarsfield
limitations, the provenance block, and the absence of local paths/raw exceptions.

WHAT IS DOUBLED, AND WHY
========================
Only the external collaborators the route cannot reach offline: the resume (no fixture stores
the Sarsfield capture in the review DB), the review-store writes, the claim, the pointer
client, the artifact storage client, and the current coordinate frame. The resolver, dispatch,
verifier, acceptance, package builder and composition are the real functions. No live
storage/DB/service is touched; no file is written outside pytest's tmp_path.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67f-route.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67f-route-placeholder-not-a-credential")

import pytest  # noqa: E402
from storage3.exceptions import StorageApiError  # noqa: E402

import app.cad_engine.connection_locations as locations  # noqa: E402
import app.production_review_resolution as resolution  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_LOCATION_VALUE,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_LOCATION,
    TASK_PROVIDE_PLATE,
    HumanResolution,
    build_exception_resolution_package,
)
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.plate_joint_readiness import JointDecisionRead  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.production_fabrication_artifact import (  # noqa: E402
    connection_artifact_segment,
    durable_object_path,
)
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    ANSWERS,
    EVIDENCE,
    MEMBER_ROWS,
    SARSFIELD_002_ENGINEERING_LIMITATIONS,
    SOURCE_DRAWING,
    SOURCE_PAGE,
    SOURCE_SHA256,
    _Matcher,
    _page,
)

PROJECT = "33333333-4444-4555-8666-777777777777"
OWNER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
INSTANCE = "11111111-1111-4111-8111-111111111111"
FRAME = "FRAME-SARSFIELD-1"
PACKAGE_LIMITATION = resolution.PRODUCTION_PACKAGE_LIMITATION


class _Storage:
    def __init__(self):
        self.uploads: list[tuple[str, bytes, dict]] = []
        self.objects: dict[str, bytes] = {}

    def upload(self, path, content, file_options=None):
        options = dict(file_options or {})
        if options.get("upsert") == "false" and path in self.objects:
            raise StorageApiError("The resource already exists", "Duplicate", 400)
        self.objects[path] = bytes(content)
        self.uploads.append((path, bytes(content), options))
        return {"path": path}


class _ArtifactClient:
    def __init__(self):
        self.storage_object = _Storage()
        self.buckets: list[str] = []

    @property
    def storage(self):
        return self

    def from_(self, bucket):
        self.buckets.append(bucket)
        return self.storage_object


class _ReviewStore:
    def __init__(self):
        self.calls: list[str] = []
        self.recorded: list[object] = []

    def latest_recorded_revision(self, project_id, *, review_instance_id=None, client=None):
        self.calls.append("latest_recorded_revision")
        return 0

    def project_evidence_rows(self, project_id, *, repository=None):
        self.calls.append("project_evidence_rows")
        return {}

    def record_project_review(self, binding, resolved, **kwargs):
        self.calls.append("record_project_review")
        self.recorded.append(resolved)
        return types.SimpleNamespace(review_revision=resolved.revision)


class _Claim:
    def __init__(self):
        self.acquires: list[tuple] = []
        self.releases: list[tuple] = []

    def acquire(self, project_id, holder, *, review_instance_id=None, client=None):
        self.acquires.append((project_id, holder, review_instance_id))
        return types.SimpleNamespace(claim_token="claim-token-1")

    def release(self, project_id, token, *, review_instance_id=None, client=None):
        self.releases.append((project_id, token, review_instance_id))


def _local_plate_joint(mark):
    return JointDecisionRead(
        decisions=({
            "project_id": PROJECT, "plate_mark": mark, "carrier_mark": "002",
            "decision_kind": "RESOLVED_HUMAN",
            "rationale": "HUMAN-SUPPLIED TEST DATA (M67F route fixture)",
            "joint_face_statement": (
                "PL001 welded to the 002 SHS face; ALL WELDS 6 mm CONT. F.W. UNO"),
            "datum_statement": "measured from the 002 member start (reviewer fixture)",
            "datum_offset_mm": None, "evidence_document_id": None, "evidence_page": None,
            "review_revision": 0,
        },),
        store_read=True,
    )


def _fresh_workflow(root: Path):
    """The genuine revision-0 Sarsfield 002 VIEW B-B single-connection workflow."""
    page = _page()
    marks = tuple(member["mark"] for member in page["raw_members"])
    bb = next(connection for connection in page["raw_connections"]
              if connection["detail_reference"] == "VIEW B-B")
    entry = {**bb, "page_num": SOURCE_PAGE,
             "source_drawing_number": page.get("drawing_number"),
             "source_revision": page.get("revision")}
    full = intake_page_extractions(
        [page], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks, drawing_set_page_count=51,
        source_document_sha256=SOURCE_SHA256)
    scoped = create_project_connection_collection(
        [entry], project_id=PROJECT, source_drawing_id=SOURCE_DRAWING,
        known_member_marks=marks, source_document_sha256=SOURCE_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    built = build_exception_resolution_package(initial, scoped, member_rows=MEMBER_ROWS)
    placements = {
        "002": MemberPlacement(x=0, y=0, z=0, rotation_x=0, rotation_y=0, rotation_z=0),
        "PL001": MemberPlacement(x=0, y=0, z=2286.0, rotation_x=0, rotation_y=0,
                                 rotation_z=0),
    }
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=MEMBER_ROWS,
        member_placements=placements, section_matcher=_Matcher(),
        plate_joint_reader=_local_plate_joint)
    assert workflow.revision == 0
    assert len(workflow.connections) == 1
    group = built.connection_tasks[0]
    return workflow, group


def _request(group, *, frame_id=FRAME):
    resolutions = []
    for task in group.tasks:
        answer = copy.deepcopy(ANSWERS[task.task_type])
        if task.answer_type == ANSWER_LOCATION_VALUE:
            answer["frame_id"] = frame_id
        resolutions.append(HumanResolution(
            task_id=task.task_id, task_type=task.task_type, answer_type=task.answer_type,
            answer=answer,
            evidence=(EVIDENCE if task.task_type in (
                TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                else "HUMAN-SUPPLIED TEST DATA (M67F route fixture)")))
    return resolution.ResolutionRequest(
        expected_revision=0, resolutions=tuple(resolutions),
        single_part_member_marks=("002", "PL001"),
        engineering_limitations=SARSFIELD_002_ENGINEERING_LIMITATIONS)


def _binding():
    return types.SimpleNamespace(
        project_id=PROJECT, identity=types.SimpleNamespace(user_id=OWNER))


def _drive(monkeypatch, tmp_path, *, frame_id=FRAME, pointer_fails=False,
           connection_upload_fails=False):
    workflow, group = _fresh_workflow(tmp_path)
    request = _request(group, frame_id=frame_id)
    store = _ReviewStore()
    claim = _Claim()
    pointer_calls: list[dict] = []
    artifacts = _ArtifactClient()
    log: list[str] = []

    real_upload = resolution.upload_verified_artifact
    real_package_upload = resolution.upload_package_drawing

    def connection_upload(**kwargs):
        if connection_upload_fails:
            raise RuntimeError(f"connection storage failed at {tmp_path}/x.pdf")
        log.append("upload:connection")
        kwargs["client"] = artifacts
        return real_upload(**kwargs)

    def package_upload(**kwargs):
        log.append(f"upload:{kwargs['drawing_number']}")
        kwargs["client"] = artifacts
        return real_package_upload(**kwargs)

    def pointer(**kwargs):
        log.append("pointer")
        if pointer_fails:
            raise RuntimeError(f"pointer failed at {tmp_path}/pointer")
        pointer_calls.append(dict(kwargs))

    monkeypatch.setattr(resolution, "_review_store", lambda: store)
    monkeypatch.setattr(resolution, "instance_for_resolution",
                        lambda *a, **k: types.SimpleNamespace(review_instance_id=INSTANCE))
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(
        resolution, "resume_project_workflow",
        lambda *a, **k: types.SimpleNamespace(
            workflow=workflow, head_revision=0,
            source_disagreements_by_package_id={}, capture_run_ids=("run-sarsfield",),
            agreements=()))
    monkeypatch.setattr(resolution, "record_fabrication_pointer", pointer)
    monkeypatch.setattr(resolution, "upload_verified_artifact", connection_upload)
    monkeypatch.setattr(resolution, "upload_package_drawing", package_upload)
    monkeypatch.setattr(locations, "current_frame_identity",
                        lambda project_id, *, client=None: FRAME)
    # The real resolver records the claim/revision order too.
    original_resolve = resolution.resolve_project_connection

    def resolve(*args, **kwargs):
        log.append("resolve")
        return original_resolve(*args, **kwargs)

    monkeypatch.setattr(resolution, "resolve_project_connection", resolve)
    original_record = store.record_project_review

    def record(binding, resolved, **kwargs):
        log.append("record")
        return original_record(binding, resolved, **kwargs)

    monkeypatch.setattr(store, "record_project_review", record)

    outcome = resolution.resolve_production_connection(
        binding=_binding(), package_id=group.review_package_id, request=request,
        artifact_client=artifacts, review_client=None, claim_client=None,
        pointer_client=None, section_matcher=_Matcher(), repository=None,
        history=(), working_dir=tmp_path)
    return outcome, artifacts, store, claim, pointer_calls, log, group


def test_the_real_single_connection_route_returns_the_accepted_package(
        monkeypatch, tmp_path):
    outcome, artifacts, store, claim, pointer_calls, log, group = _drive(
        monkeypatch, tmp_path)
    response = outcome.to_response()

    assert outcome.decision == "AUTO"
    assert outcome.output_status == "GENERATED"
    assert outcome.verification_status == "VERIFIED"
    assert outcome.review_revision == 1
    assert outcome.pointer_recorded is True
    assert outcome.failures == ()
    assert outcome.durable_artifact_path == durable_object_path(
        OWNER, PROJECT,
        connection_artifact_segment(group.review_package_id, INSTANCE, 1))
    assert outcome.artifact_reference is not None
    assert outcome.artifact_reference["durable_path"] == outcome.durable_artifact_path
    assert outcome.artifact_reference["review_instance_id"] == INSTANCE
    assert outcome.artifact_reference["scope"] == "REVIEW_INSTANCE"
    assert response["artifact_reference"]["durable_path"] == (
        outcome.durable_artifact_path)
    assert response["artifact_reference"]["review_instance_id"] == INSTANCE

    assert pointer_calls and pointer_calls[0]["durable_path"] == (
        outcome.durable_artifact_path)
    assert claim.acquires == [(PROJECT, OWNER, INSTANCE)]
    assert claim.releases == [(PROJECT, "claim-token-1", INSTANCE)]
    assert store.calls[-3:] == [
        "latest_recorded_revision", "project_evidence_rows", "record_project_review"]

    package = response["package"]
    assert package["status"] == "READY"
    assert package["delivery_status"] == "COMPLETE"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["reason_code"] is None
    assert len(package["artifacts"]) == 3
    assert all(artifact["uploaded"] for artifact in package["artifacts"])
    assert all(artifact["failure"] is None for artifact in package["artifacts"])
    assert all(f"/package-r1-i{INSTANCE}-" in artifact["durable_path"]
               for artifact in package["artifacts"])

    for artifact in package["artifacts"]:
        uploaded = artifacts.storage_object.objects[artifact["durable_path"]]
        assert artifact["sha256"] == hashlib.sha256(uploaded).hexdigest()
    recorded = {drawing["drawing_number"]: drawing["artifact_sha256"]
                for drawing in package["manifest"]["drawings"]}
    for artifact in package["artifacts"]:
        assert recorded[artifact["drawing_number"]] == artifact["sha256"]

    # 1 connection upload + its verified single-part sheets + 3 package uploads; the
    # primary keeps upsert=true, every component and package object is non-overwriting.
    assert len(artifacts.storage_object.uploads) == 6
    connection_upload = artifacts.storage_object.uploads[0]
    assert connection_upload[0] == outcome.durable_artifact_path
    assert connection_upload[2]["upsert"] == "true"
    assert all(options["upsert"] == "false"
               for _path, _content, options in artifacts.storage_object.uploads[1:])

    # Supplied limitations and provenance are carried; completeness is not claimed.
    for limitation in SARSFIELD_002_ENGINEERING_LIMITATIONS:
        assert limitation in package["limitations"]
        assert limitation in package["manifest"]["readiness"]["engineering_limitations"]
    assert package["provenance"]["engineering_limitations"] == {
        "status": "SUPPLIED", "count": len(SARSFIELD_002_ENGINEERING_LIMITATIONS)}
    assert package["provenance"]["limitation_completeness"] == "NOT_CLAIMED"
    assert package["provenance"]["fabricator_acceptance"] == "NOT_RUN"
    assert package["manifest"]["readiness"]["engineering_approved"] is False
    assert package["manifest"]["readiness"]["fabrication_ready"] is False

    # No local path or raw exception reaches the wire.
    rendered = json.dumps(response)
    assert str(tmp_path) not in rendered
    assert "drawings/" not in rendered
    assert "source_artifact" not in rendered
    assert "Traceback" not in rendered


def test_a_pointer_failure_is_not_papered_over_by_a_package(monkeypatch, tmp_path):
    outcome, artifacts, store, claim, pointer_calls, log, group = _drive(
        monkeypatch, tmp_path, pointer_fails=True)
    response = outcome.to_response()

    assert outcome.review_revision == 1
    assert outcome.pointer_recorded is False
    assert outcome.failures == (resolution.POINTER_WRITE_FAILED,)
    assert outcome.durable_artifact_path is not None
    package = response["package"]
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_NOT_ATTEMPTED_NOT_POINTERED"
    assert package["artifacts"] == []
    # The connection's own verified artifacts were uploaded; no package drawing was.
    assert len(artifacts.storage_object.uploads) == 3
    assert "record" in log and "pointer" in log
    assert all(not entry.startswith("upload:STEELSPEC") for entry in log)


def test_a_failed_connection_upload_blocks_the_package(monkeypatch, tmp_path):
    outcome, artifacts, store, claim, pointer_calls, log, group = _drive(
        monkeypatch, tmp_path, connection_upload_fails=True)
    response = outcome.to_response()

    assert outcome.durable_artifact_path is None
    assert resolution.ARTIFACT_UPLOAD_FAILED in outcome.failures
    assert outcome.pointer_recorded is False
    package = response["package"]
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT"
    assert package["artifacts"] == []
    assert artifacts.storage_object.uploads == []


def test_a_composition_exception_preserves_revision_and_pointer(monkeypatch, tmp_path):
    def explode(*_args, **_kwargs):
        raise RuntimeError(f"composition exploded at {tmp_path}/x.pdf")

    monkeypatch.setattr(resolution, "compose_production_package", explode)
    outcome, artifacts, store, claim, pointer_calls, log, group = _drive(
        monkeypatch, tmp_path)
    response = outcome.to_response()

    assert outcome.review_revision == 1
    assert outcome.pointer_recorded is True
    assert outcome.durable_artifact_path is not None
    assert outcome.failures == ()
    assert len(store.recorded) == 1
    assert len(pointer_calls) == 1
    assert response["package"]["status"] == "NOT_ATTEMPTED"
    assert response["package"]["reason_code"] == "PACKAGE_BUILD_FAILED"
    assert response["package"]["artifacts"] == []
    assert "composition exploded" not in json.dumps(response)
    # The connection's own verified artifacts were uploaded; the failed composition
    # added no package object.
    assert len(artifacts.storage_object.uploads) == 3


def test_a_stale_location_frame_is_refused_before_anything_is_recorded(
        monkeypatch, tmp_path):
    with pytest.raises(resolution.ResolutionRouteRefused) as caught:
        _drive(monkeypatch, tmp_path, frame_id="STALE-FRAME")
    assert caught.value.code == "RESOLUTION_REFUSED_LOCATION_FRAME"
