"""Sequential two-request production-route test for Selby C1136 sheet 005.

Request 1 resolves VIEW A-A and persists the review revision. Request 2 resumes
that persisted chain — it does NOT receive a hand-built in-memory workflow — and
resolves VIEW B-B, then composes the two-connection package.

The review store persists exactly `ReviewSnapshot.to_rows()` and reads back
exactly `snapshot_from_rows()`, so any field the persistence layer does not
round-trip is lost and the assertions are meaningful. The route, resolver,
7AQ and 7AR are the real implementations; only the external collaborators
(claim, pointer, Storage, frame lookup) are doubles.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import os
import shutil
import types
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://selby-two-request.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon")

from app import production_review_resolution as resolution  # noqa: E402
from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    POINTER_ATTESTATION_KEY,
    STAGE_EVIDENCE_KEY,
    build_review_snapshot,
    snapshot_from_rows,
)
from app.cad_engine.exception_resolution import ANSWER_LOCATION_VALUE  # noqa: E402
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.production_fabrication_artifact import (  # noqa: E402
    connection_artifact_segment,
    durable_object_path,
    durable_single_part_object_path,
)
from app.production_review.project_workflow_resumption import (  # noqa: E402
    ResumptionRefused,
    replay_revision,
)
from tests import test_real_world_selby_sheet_005_complete as selby  # noqa: E402
from tests.test_real_world_m67f_production_route_package import _Claim  # noqa: E402
from tests.test_real_world_production_package_composition import (  # noqa: E402
    INSTANCE_A,
    PROJECT_UUID,
    USER_UUID,
    _ArtifactClient,
    _Storage,
)

FRAME_ID = "FRAME-SELBY-1"
PROJECT = PROJECT_UUID
OWNER = USER_UUID
INSTANCE = INSTANCE_A


class _Store:
    """Persists and returns the REAL snapshot rows for one project/revision chain."""

    def __init__(self) -> None:
        self.headers: list[dict] = []
        self.items: list[dict] = []
        self.reads: list[tuple[int, str | None]] = []

    def project_evidence_rows(self, project_id, *, repository=None):
        return {"steel_members": (), "connections": ()}

    def latest_recorded_revision(self, project_id, *, review_instance_id=None,
                                 client=None):
        revisions = [header["review_revision"] for header in self.headers]
        return max(revisions) if revisions else None

    def load_review_snapshot(self, project_id, revision, *, review_instance_id=None,
                             client=None):
        self.reads.append((revision, review_instance_id))
        header = next(
            (row for row in self.headers if row["review_revision"] == revision), None)
        if header is None:
            return None
        rows = [row for row in self.items if row["review_revision"] == revision]
        rows.sort(key=lambda row: row["review_package_id"])
        return snapshot_from_rows(header, rows)

    def _persist(self, snapshot) -> None:
        header, rows = snapshot.to_rows()
        header["review_instance_id"] = snapshot.review_instance_id
        for row in rows:
            row["review_instance_id"] = snapshot.review_instance_id
        self.headers.append(header)
        self.items.extend(rows)

    def seed(self, workflow) -> None:
        self._persist(build_review_snapshot(
            workflow, project_id=PROJECT,
            evidence_rows=self.project_evidence_rows(PROJECT),
            previous_revision=None, review_instance_id=INSTANCE))

    def record_project_review(self, binding, workflow, *, evidence_rows,
                              evidence_run_ids=(), review_instance_id=None,
                              welded_evidence=None, durable_references=None,
                              stage_evidence=None, pointer_observations=None,
                              client=None):
        head = self.latest_recorded_revision(
            binding.project_id, review_instance_id=review_instance_id)
        prior_items = None
        if head is not None:
            prior = self.load_review_snapshot(
                binding.project_id, head, review_instance_id=review_instance_id)
            prior_items = {item.review_package_id: item for item in prior.items}
        snapshot = build_review_snapshot(
            workflow, project_id=binding.project_id, evidence_rows=evidence_rows,
            evidence_run_ids=evidence_run_ids, previous_revision=head,
            prior_items=prior_items, durable_references=durable_references,
            review_instance_id=review_instance_id, stage_evidence=stage_evidence,
            pointer_observations=pointer_observations)
        self._persist(snapshot)
        return snapshot


class _Pointer:
    def __init__(self) -> None:
        self.current: str | None = None
        self.calls: list[dict] = []

    def record(self, **kwargs):
        self.calls.append(dict(kwargs))
        self.current = kwargs["durable_path"]
        return self.current

    def read(self, *, project_id, client=None):
        return self.current


def _binding():
    return types.SimpleNamespace(
        project_id=PROJECT, identity=types.SimpleNamespace(user_id=OWNER))


def _rev0_workflow():
    """The genuine Selby page-5 two-connection workflow at revision 0."""
    page5 = selby._page5_capture()
    marks = tuple(member["mark"] for member in page5["raw_members"])
    aa = next(c for c in page5["raw_connections"] if c["detail_reference"] == "VIEW A-A")
    bb = next(c for c in page5["raw_connections"] if c["detail_reference"] == "VIEW B-B")
    entries = [
        {**entry, "page_num": selby.SOURCE_PAGE_NUMBER,
         "source_drawing_number": page5.get("drawing_number"),
         "source_revision": page5.get("revision")}
        for entry in (aa, bb)
    ]
    full = selby.intake_page_extractions(
        [page5], project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=selby.SELBY_PAGE_COUNT)
    scoped = selby.create_project_connection_collection(
        entries, project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks)
    intake = dataclasses.replace(full, collection=scoped)
    initial = selby.evaluate_project_for_automation(scoped, intake=intake)
    built = selby.build_exception_resolution_package(
        initial, scoped, member_rows=selby._MEMBER_ROWS)
    groups = {group.review_package_id: group for group in built.connection_tasks}
    workflow = selby.workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=selby._MEMBER_ROWS,
        member_placements=selby._MEMBER_PLACEMENTS,
        section_matcher=selby._Matcher(), plate_joint_reader=selby._plate_joint)
    # The storage identity requires a canonical UUID; the SOURCE project label is a
    # human reference. Re-label the workflow's project identity only.
    collection = dataclasses.replace(
        scoped, project_id=PROJECT,
        source_document_sha256=selby.SOURCE_DOCUMENT_SHA256)
    workflow = dataclasses.replace(
        workflow, project_id=PROJECT, _collection=collection)
    addressed = {}
    for package_id in groups:
        candidate = next(
            c for c in scoped.candidates if c.review_package_id == package_id)
        addressed[candidate.package.extraction.detail_reference] = package_id
    return workflow, groups, addressed


def _with_frame(resolution_value):
    if resolution_value.answer_type != ANSWER_LOCATION_VALUE:
        return resolution_value
    answer = dict(resolution_value.answer)
    answer["frame_id"] = FRAME_ID
    return dataclasses.replace(resolution_value, answer=answer)


def _request(*, expected_revision, resolutions, single_parts, scope):
    return resolution.ResolutionRequest(
        expected_revision=expected_revision,
        resolutions=tuple(_with_frame(entry) for entry in resolutions),
        single_part_member_marks=tuple(single_parts),
        engineering_limitations=tuple(selby.UNVERIFIED_ITEMS),
        scope_package_ids=tuple(scope),
        source_issue=selby.SELBY_SHEET_005_REV_A_ISSUE,
        source_material_list=selby.SOURCE_MATERIAL_LIST,
        general_notes=tuple(selby.GENERAL_NOTES),
        general_notes_source=selby.GENERAL_NOTES_SOURCE,
        drawing_date=selby.SOURCE_ISSUE_DATE,
        project_name=selby.SOURCE_PROJECT_NAME,
    )


def _install(monkeypatch, store, pointer, artifacts):
    claim = _Claim()

    def resume(project_id, *, section_matcher, expected_revision, repository,
               history, document_id=None, review_instance_id=None, **kwargs):
        head = store.latest_recorded_revision(
            project_id, review_instance_id=review_instance_id)
        if expected_revision != head:
            raise ResumptionRefused(
                "RESUMPTION_EXPECTED_REVISION_STALE",
                f"expected {expected_revision}, head {head}")
        workflow = _install.workflow0
        for revision in range(1, (head or 0) + 1):
            snapshot = store.load_review_snapshot(
                project_id, revision, review_instance_id=review_instance_id)
            workflow = replay_revision(workflow, snapshot=snapshot)
        return types.SimpleNamespace(
            workflow=workflow, head_revision=head,
            source_disagreements_by_package_id={}, capture_run_ids=(),
            agreements=())

    real_upload = resolution.upload_verified_artifact
    real_package_upload = resolution.upload_package_drawing

    def connection_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_upload(**kwargs)

    def package_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_package_upload(**kwargs)

    monkeypatch.setattr(resolution, "_review_store", lambda: store)
    monkeypatch.setattr(resolution, "instance_for_resolution",
                        lambda *a, **k: types.SimpleNamespace(
                            review_instance_id=INSTANCE))
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(resolution, "resume_project_workflow", resume)
    monkeypatch.setattr(resolution, "record_fabrication_pointer", pointer.record)
    monkeypatch.setattr(resolution, "read_fabrication_pointer", pointer.read)
    monkeypatch.setattr(resolution, "upload_verified_artifact", connection_upload)
    monkeypatch.setattr(resolution, "upload_package_drawing", package_upload)

    def download_object(path, *, client, max_bytes, read_timeout, deadline):
        # Faithful use of the storage double's download; the bucket is asserted by the
        # double's recorded `downloads` entries.
        return client.storage.from_("fabrication-drawings").download(path)

    monkeypatch.setattr(
        "app.production_fabrication_artifact._download_object_bytes",
        download_object)
    monkeypatch.setattr(
        "app.cad_engine.connection_locations.current_frame_identity",
        lambda project_id, *, client=None: FRAME_ID)
    return claim


def _drive(monkeypatch, tmp_path):
    """Every test drives the durable path: request 1's local root is removed."""
    outcome = _durable_drive(monkeypatch, tmp_path)
    return (outcome.first, outcome.second, outcome.store, outcome.pointer,
            outcome.storage, outcome.claim, outcome.a_id, outcome.b_id)


def test_the_second_request_does_not_crash_and_persists_revision_two(
        monkeypatch, tmp_path):
    first, second, store, pointer, storage, claim, a_id, b_id = _drive(
        monkeypatch, tmp_path)
    assert first.decision == "AUTO"
    assert second.decision == "AUTO"
    assert [header["review_revision"] for header in store.headers] == [0, 1, 2]
    # Request 2 resumed revision 1 from the persisted rows.
    assert (1, INSTANCE) in store.reads
    assert len(claim.acquires) == 2
    assert len(claim.releases) == 2
    assert len(pointer.calls) == 2


def test_the_second_request_composes_the_eight_artifact_package(
        monkeypatch, tmp_path):
    first, second, store, pointer, storage, claim, a_id, b_id = _drive(
        monkeypatch, tmp_path)
    package = second.package
    assert package["status"] == "READY", (
        package.get("reason_code"), package.get("failures"), package.get("reason"))
    assert package["delivery_status"] == "COMPLETE"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["failures"] == []
    artifacts = package["artifacts"]
    assert len(artifacts) == 8
    assert all(artifact["uploaded"] for artifact in artifacts)
    assert [artifact["drawing_number"] for artifact in artifacts] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3",
        "STEELSPEC-002", "STEELSPEC-002-2", "STEELSPEC-002-3",
        "STEELSPEC-002-4", "STEELSPEC-002-5",
    ]
    for artifact in artifacts:
        assert artifact["sha256"] == hashlib.sha256(
            storage.objects[artifact["durable_path"]]).hexdigest()

    manifest = package["manifest"]
    assert len(manifest["drawings"]) == 8
    assert manifest["scope"]["package_ids"] == [a_id, b_id]
    assert manifest["scope"]["excluded_package_ids"] == []
    assert manifest["scope"]["project_wide_acceptance"] is False
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False
    for limitation in selby.UNVERIFIED_ITEMS:
        assert limitation in package["limitations"]
        assert limitation in manifest["readiness"]["engineering_limitations"]


def test_the_first_request_persists_the_recorded_stage_evidence(
        monkeypatch, tmp_path):
    first, second, store, pointer, storage, claim, a_id, b_id = _drive(
        monkeypatch, tmp_path)
    revision_one = [
        row for row in store.items if row["review_revision"] == 1]
    a_item = next(row for row in revision_one if row["review_package_id"] == a_id)
    stage = a_item["evidence"].get(STAGE_EVIDENCE_KEY)
    assert isinstance(stage, dict)
    assert stage["contract"] == "production_stages.v2"
    assert stage["binding"]["review_package_id"] == a_id
    assert stage["acceptance"]["accepted"] is True
    assert stage["durable_artifacts"], "the durable primary address is recorded"
    # Revision 2 carries A's recorded stage evidence forward, adding ONLY the pointer
    # observation it made before overwriting the project column.
    revision_two = [
        row for row in store.items if row["review_revision"] == 2]
    a_later = next(row for row in revision_two if row["review_package_id"] == a_id)
    carried = copy.deepcopy(a_later["evidence"].get(STAGE_EVIDENCE_KEY))
    attestation = carried.pop(POINTER_ATTESTATION_KEY)
    assert carried == stage
    assert attestation["observation"] == "PROJECT_POINTER_EQUALS_DURABLE_PATH"
    assert attestation["producing_revision"] == 1
    assert attestation["observed_at_revision"] == 2
    assert attestation["durable_path"] == a_later["durable_artifact_path"]
    assert attestation["connection_id"] == "CONN-SELBY-VIEW-AA"


def _durable_drive(monkeypatch, root, *, first_fail_from=None, before_second=None):
    """Request 1 in one directory, delete it, then request 2 in a fresh directory.

    Deleting request 1's whole root makes durable retrieval load-bearing: any read of
    a producing-request local file fails instead of silently succeeding. `first_fail_from`
    lets request 1's storage fail from a chosen accepted-upload count; `before_second`
    runs after the deletion and before request 2 for fault injection.
    """
    workflow0, groups, addressed = _rev0_workflow()
    _install.workflow0 = workflow0
    store = _Store()
    store.seed(workflow0)
    pointer = _Pointer()
    storage = _Storage(fail_from=first_fail_from)
    artifacts = _ArtifactClient(storage)
    claim = _install(monkeypatch, store, pointer, artifacts)
    a_id = addressed["VIEW A-A"]
    b_id = addressed["VIEW B-B"]
    request1 = root / "request-1"
    request2 = root / "request-2"
    request1.mkdir()
    request2.mkdir()
    first = resolution.resolve_production_connection(
        binding=_binding(), package_id=a_id,
        request=_request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request1)
    # Request 1 must really have written files, or deleting the root proves nothing.
    local_before = sorted(str(path) for path in request1.glob("**/*.pdf"))
    assert local_before, "request 1 produced no local artifact to remove"
    item = next(row for row in store.items
                if row["review_revision"] == 1
                and row["review_package_id"] == a_id)
    stage = copy.deepcopy(item["evidence"].get(STAGE_EVIDENCE_KEY))
    uploads_after_first = len(storage.uploads)
    downloads_after_first = len(storage.downloads)
    attempts_after_first = len(storage.download_attempts)
    shutil.rmtree(request1)
    assert not request1.exists()
    if first_fail_from is not None:
        storage.fail_from = None
    assert not (request2 / PROJECT).exists(), (
        "the fresh root must not already hold request 1's A workspace")
    if before_second is not None:
        before_second(store=store, a_id=a_id, storage=storage)
    second = resolution.resolve_production_connection(
        binding=_binding(), package_id=b_id,
        request=_request(
            expected_revision=1,
            resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
            single_parts=("005", "PL018", "PL032", "PL025"),
            scope=(a_id, b_id)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request2)
    assert not request1.exists(), "request 2 recreated request 1's root"
    return types.SimpleNamespace(
        first=first, second=second, store=store, pointer=pointer,
        storage=storage, claim=claim, a_id=a_id, b_id=b_id, stage=stage,
        local_before=local_before,
        uploads_after_first=uploads_after_first,
        downloads_after_first=downloads_after_first,
        attempts_after_first=attempts_after_first,
        request1=request1, request2=request2)


def _a_artifact_paths(a_id):
    segment = connection_artifact_segment(a_id, INSTANCE, 1)
    return [
        durable_object_path(OWNER, PROJECT, segment),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-AA", "PL008"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-AA", "CL004"),
    ]


def _b_artifact_paths(b_id):
    segment = connection_artifact_segment(b_id, INSTANCE, 2)
    return [
        durable_object_path(OWNER, PROJECT, segment),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-BB", "005"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-BB", "PL018"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-BB", "PL032"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, "CONN-SELBY-VIEW-BB", "PL025"),
    ]


def test_request_two_recovers_every_prior_artifact_from_durable_storage(
        monkeypatch, tmp_path):
    outcome = _durable_drive(monkeypatch, tmp_path)
    storage = outcome.storage
    second = outcome.second
    # Request 1's local directory is gone; every A artifact is recovered from Storage,
    # and only A's three objects are downloaded.
    assert not outcome.request1.exists()
    expected = _a_artifact_paths(outcome.a_id)
    recovered = storage.downloads[outcome.downloads_after_first:]
    assert recovered == [("fabrication-drawings", path) for path in expected]
    assert {bucket for bucket, _path in storage.downloads} == {"fabrication-drawings"}

    package = second.package
    assert package["status"] == "READY", package.get("reason_code")
    assert package["delivery_status"] == "COMPLETE"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["failures"] == []
    assert len(package["artifacts"]) == 8
    assert [artifact["drawing_number"] for artifact in package["artifacts"]] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3",
        "STEELSPEC-002", "STEELSPEC-002-2", "STEELSPEC-002-3",
        "STEELSPEC-002-4", "STEELSPEC-002-5",
    ]
    # A's three verified artifacts are recovered, not re-uploaded; B's five are new,
    # followed by the eight revision-2 package drawings.
    second_uploads = [
        path for path, _content, _options in storage.uploads[outcome.uploads_after_first:]]
    assert not any(path in second_uploads for path in expected)
    for path in _b_artifact_paths(outcome.b_id):
        assert path in second_uploads
    assert len(second_uploads) == 13
    assert all(artifact["uploaded"] for artifact in package["artifacts"])
    assert len(outcome.store.headers) == 3


def test_each_package_drawing_is_tied_to_its_connection_and_producing_revision(
        monkeypatch, tmp_path):
    outcome = _durable_drive(monkeypatch, tmp_path)
    drawings = {drawing["drawing_number"]: drawing
                for drawing in outcome.second.package["manifest"]["drawings"]}
    assert set(drawings) == {
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3",
        "STEELSPEC-002", "STEELSPEC-002-2", "STEELSPEC-002-3",
        "STEELSPEC-002-4", "STEELSPEC-002-5",
    }
    expected_marks = {
        "STEELSPEC-001-2": ("CONN-SELBY-VIEW-AA", "PL008"),
        "STEELSPEC-001-3": ("CONN-SELBY-VIEW-AA", "CL004"),
        "STEELSPEC-002-2": ("CONN-SELBY-VIEW-BB", "005"),
        "STEELSPEC-002-3": ("CONN-SELBY-VIEW-BB", "PL018"),
        "STEELSPEC-002-4": ("CONN-SELBY-VIEW-BB", "PL032"),
        "STEELSPEC-002-5": ("CONN-SELBY-VIEW-BB", "PL025"),
    }
    for drawing_number, drawing in drawings.items():
        a_side = drawing_number.startswith("STEELSPEC-001")
        connection_id = "CONN-SELBY-VIEW-AA" if a_side else "CONN-SELBY-VIEW-BB"
        package_id = outcome.a_id if a_side else outcome.b_id
        detail = "VIEW A-A" if a_side else "VIEW B-B"
        assert drawing["connection_id"] == connection_id
        assert drawing["audit"]["package_id"] == package_id
        assert drawing["audit"]["drawing_evidence"]["detail_reference"] == detail
        assert drawing["audit"]["drawing_evidence"]["source_page"] == selby.SOURCE_PAGE_NUMBER
        if drawing_number in expected_marks:
            expected_connection, mark = expected_marks[drawing_number]
            assert drawing["connection_id"] == expected_connection
            assert drawing["artifact_kind"] == "SINGLE_PART"
            assert drawing["piece_mark"] == mark
        else:
            assert "artifact_kind" not in drawing
            assert "piece_mark" not in drawing

    # The recorded addresses are generated by the production helpers, not the test:
    # index 0 is the connection artifact and each later index is its single-part sheet.
    stage = outcome.stage
    assert stage["binding"]["review_package_id"] == outcome.a_id
    assert stage["binding"]["review_revision"] == stage["processed_revision"] == 1
    assert stage["binding"]["connection_id"] == "CONN-SELBY-VIEW-AA"
    expected = _a_artifact_paths(outcome.a_id)
    assert [entry["durable_path"] for entry in stage["durable_artifacts"]] == expected
    assert [entry["artifact_index"] for entry in stage["durable_artifacts"]] == [0, 1, 2]
    assert [entry["role"] for entry in stage["durable_artifacts"]] == [
        "CONNECTION", "SINGLE_PART", "SINGLE_PART"]

    # B's own stage names the producing revision it was actually resolved at.
    b_item = next(row for row in outcome.store.items
                  if row["review_revision"] == 2
                  and row["review_package_id"] == outcome.b_id)
    b_stage = b_item["evidence"][STAGE_EVIDENCE_KEY]
    assert b_stage["binding"]["review_revision"] == b_stage["processed_revision"] == 2
    assert b_stage["binding"]["connection_id"] == "CONN-SELBY-VIEW-BB"
    assert [entry["durable_path"] for entry in b_stage["durable_artifacts"]] == (
        _b_artifact_paths(outcome.b_id))

    # The revision-2 snapshot keeps A at the revision that PROCESSED it (1), not at 2.
    snapshot = outcome.store.load_review_snapshot(PROJECT, 2)
    by_package = {item.review_package_id: item for item in snapshot.items}
    assert by_package[outcome.a_id].last_processed_revision == 1
    assert by_package[outcome.a_id].durable_artifact_path == expected[0]
    assert by_package[outcome.b_id].last_processed_revision == 2
    assert by_package[outcome.b_id].durable_artifact_path == (
        _b_artifact_paths(outcome.b_id)[0])


def test_the_second_request_preserves_source_evidence_limitations_and_scope(
        monkeypatch, tmp_path):
    outcome = _durable_drive(monkeypatch, tmp_path)
    second = outcome.second
    package = second.package
    manifest = package["manifest"]
    assert tuple(package["limitations"]) == (
        resolution.PRODUCTION_PACKAGE_LIMITATION, *selby.UNVERIFIED_ITEMS)
    assert tuple(manifest["readiness"]["engineering_limitations"]) == tuple(
        package["limitations"])
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False
    assert manifest["scope"]["package_ids"] == [outcome.a_id, outcome.b_id]
    assert manifest["scope"]["excluded_package_ids"] == []
    assert manifest["scope"]["project_wide_acceptance"] is False
    assert second.scope_package_ids == (outcome.a_id, outcome.b_id)
    assert second.excluded_connections == ()

    provenance = package["provenance"]
    assert provenance["limitation_completeness"] == (
        resolution.LIMITATION_COMPLETENESS_NOT_CLAIMED)
    assert provenance["fabricator_acceptance"] == (
        resolution.FABRICATOR_ACCEPTANCE_NOT_RUN)
    assert provenance["source_issue_identity"] in (
        "SUPPLIED", "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND")
    assert provenance["source_material_list"] == "SUPPLIED"
    assert provenance["source_notes"] == "SUPPLIED"
    assert provenance["project_name"] == "SUPPLIED"
    # Each connection's own producing scope is preserved, not rewritten by request 2.
    assert outcome.stage["source_evidence"]["scope_package_ids"] == [outcome.a_id]
    b_item = next(row for row in outcome.store.items
                  if row["review_revision"] == 2
                  and row["review_package_id"] == outcome.b_id)
    b_stage = b_item["evidence"][STAGE_EVIDENCE_KEY]
    assert b_stage["source_evidence"]["scope_package_ids"] == [
        outcome.a_id, outcome.b_id]


def test_a_missing_durable_prior_artifact_prevents_delivery(monkeypatch, tmp_path):
    workflow0, groups, addressed = _rev0_workflow()
    _install.workflow0 = workflow0
    store = _Store()
    store.seed(workflow0)
    pointer = _Pointer()
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    _install(monkeypatch, store, pointer, artifacts)
    a_id = addressed["VIEW A-A"]
    b_id = addressed["VIEW B-B"]
    request1 = tmp_path / "request-1"
    request2 = tmp_path / "request-2"
    request1.mkdir(); request2.mkdir()
    resolution.resolve_production_connection(
        binding=_binding(), package_id=a_id,
        request=_request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request1)
    shutil.rmtree(request1)
    storage.missing.add(_a_artifact_paths(a_id)[1])
    uploads_before = len(storage.uploads)
    second = resolution.resolve_production_connection(
        binding=_binding(), package_id=b_id,
        request=_request(
            expected_revision=1,
            resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
            single_parts=("005", "PL018", "PL032", "PL025"),
            scope=(a_id, b_id)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request2)
    assert second.package["status"] == "NOT_ATTEMPTED"
    assert second.package["reason_code"] == "PACKAGE_ARTIFACT_NOT_FOUND"
    assert second.package["artifacts"] == []
    assert not any(
        "STEELSPEC" in path for path, _content, _options in storage.uploads[uploads_before:])


def test_a_tampered_durable_prior_artifact_prevents_delivery(monkeypatch, tmp_path):
    workflow0, groups, addressed = _rev0_workflow()
    _install.workflow0 = workflow0
    store = _Store()
    store.seed(workflow0)
    pointer = _Pointer()
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    _install(monkeypatch, store, pointer, artifacts)
    a_id = addressed["VIEW A-A"]
    b_id = addressed["VIEW B-B"]
    request1 = tmp_path / "request-1"
    request2 = tmp_path / "request-2"
    request1.mkdir(); request2.mkdir()
    resolution.resolve_production_connection(
        binding=_binding(), package_id=a_id,
        request=_request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request1)
    shutil.rmtree(request1)
    storage.corrupt[_a_artifact_paths(a_id)[2]] = b"%PDF-1.4\ntampered\n"
    second = resolution.resolve_production_connection(
        binding=_binding(), package_id=b_id,
        request=_request(
            expected_revision=1,
            resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
            single_parts=("005", "PL018", "PL032", "PL025"),
            scope=(a_id, b_id)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=request2)
    assert second.package["status"] == "NOT_ATTEMPTED"
    assert second.package["reason_code"] == "PACKAGE_ARTIFACT_SHA256_MISMATCH"
    # The reason names the digest refusal, never the package builder.
    assert "did not match the digest recorded" in second.package["reason"]
    assert second.package["artifacts"] == []


def _tamper_recorded_digest(*, store, a_id, storage):
    item = next(row for row in store.items
                if row["review_revision"] == 1 and row["review_package_id"] == a_id)
    stage = item["evidence"][STAGE_EVIDENCE_KEY]
    stage["acceptance"]["artifacts"][0]["sha256"] = "0" * 64


def test_a_tampered_recorded_artifact_digest_prevents_delivery(
        monkeypatch, tmp_path):
    outcome = _durable_drive(
        monkeypatch, tmp_path, before_second=_tamper_recorded_digest)
    package = outcome.second.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_ARTIFACT_REFERENCE_MISMATCH"
    assert package["artifacts"] == []
    # The reference mismatch is detected before any download or package upload.
    assert outcome.storage.downloads[outcome.downloads_after_first:] == []
    assert not any(
        "STEELSPEC" in path
        for path, _content, _options
        in outcome.storage.uploads[outcome.uploads_after_first:])
    assert len(outcome.store.headers) == 3


def test_a_dangling_recorded_local_path_is_not_a_fallback(monkeypatch, tmp_path):
    gone = tmp_path / "gone"

    def dangle(*, store, a_id, storage):
        item = next(row for row in store.items
                    if row["review_revision"] == 1
                    and row["review_package_id"] == a_id)
        acceptance = item["evidence"][STAGE_EVIDENCE_KEY]["acceptance"]
        acceptance["verified_artifact"] = str(gone / "fabrication.pdf")
        for artifact in acceptance["artifacts"]:
            artifact["path"] = str(gone / Path(artifact["path"]).name)
        assert not gone.exists(), "the recorded local paths must be dead"

    outcome = _durable_drive(monkeypatch, tmp_path, before_second=dangle)
    package = outcome.second.package
    assert package["status"] == "READY", package.get("reason_code")
    assert package["delivery_status"] == "COMPLETE"
    assert len(package["artifacts"]) == 8
    assert outcome.storage.downloads[outcome.downloads_after_first:] == [
        ("fabrication-drawings", path)
        for path in _a_artifact_paths(outcome.a_id)]


def test_a_partial_prior_upload_cannot_be_composed(monkeypatch, tmp_path):
    outcome = _durable_drive(monkeypatch, tmp_path, first_fail_from=2)
    stage = outcome.stage
    # The CL004 sheet failed to store: two durable references for three artifacts.
    assert len(stage["durable_artifacts"]) == 2
    assert len(stage["acceptance"]["artifacts"]) == 3
    assert resolution.ARTIFACT_UPLOAD_FAILED in outcome.first.failures

    package = outcome.second.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_ARTIFACT_REFERENCE_MISSING"
    assert package["artifacts"] == []
    assert outcome.storage.downloads[outcome.downloads_after_first:] == []
    assert len(outcome.store.headers) == 3


def test_a_wrong_producing_revision_is_refused_before_download(monkeypatch, tmp_path):
    def rewind(*, store, a_id, storage):
        item = next(row for row in store.items
                    if row["review_revision"] == 1
                    and row["review_package_id"] == a_id)
        item["evidence"][STAGE_EVIDENCE_KEY]["binding"]["review_revision"] = 0

    outcome = _durable_drive(monkeypatch, tmp_path, before_second=rewind)
    package = outcome.second.package
    assert package["status"] == "NOT_ATTEMPTED"
    # A stage whose binding contradicts its producing revision cannot support a pointer
    # observation, so the prior connection is unattested and the package fails closed
    # before any download.
    assert package["reason_code"] == "PACKAGE_POINTER_ATTESTATION_MISSING"
    assert package["artifacts"] == []
    assert outcome.storage.downloads[outcome.downloads_after_first:] == []
    assert len(outcome.store.headers) == 3


def test_a_partial_package_upload_is_never_complete(monkeypatch, tmp_path):
    def fail_package_uploads(*, store, a_id, storage):
        # B's five source uploads are accepted; four of the eight package drawings are.
        storage.fail_from = len(storage.uploads) + 5 + 4

    outcome = _durable_drive(
        monkeypatch, tmp_path, before_second=fail_package_uploads)
    package = outcome.second.package
    assert package["status"] == "READY"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["delivery_status"] == "PARTIAL"
    assert package["reason_code"] == resolution.PACKAGE_UPLOAD_FAILED
    assert package["failures"] == [resolution.PACKAGE_UPLOAD_FAILED]
    assert [artifact["uploaded"] for artifact in package["artifacts"]] == (
        [True] * 4 + [False] * 4)
    assert len(package["artifacts"]) == 8
    assert len(outcome.store.headers) == 3


def test_a_stale_second_request_is_refused_before_any_write(
        monkeypatch, tmp_path):
    workflow0, groups, addressed = _rev0_workflow()
    _install.workflow0 = workflow0
    store = _Store()
    store.seed(workflow0)
    pointer = _Pointer()
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    _install(monkeypatch, store, pointer, artifacts)
    a_id = addressed["VIEW A-A"]
    b_id = addressed["VIEW B-B"]
    resolution.resolve_production_connection(
        binding=_binding(), package_id=a_id,
        request=_request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,)),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=tmp_path)
    revisions = [header["review_revision"] for header in store.headers]
    with pytest.raises(ResumptionRefused) as refused:
        resolution.resolve_production_connection(
            binding=_binding(), package_id=b_id,
            request=_request(
                expected_revision=0,
                resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
                single_parts=("005", "PL018", "PL032", "PL025"),
                scope=(a_id, b_id)),
            artifact_client=artifacts, review_client=store, claim_client=None,
            pointer_client=None, section_matcher=selby._Matcher(),
            repository=store, history=None, working_dir=tmp_path)
    assert refused.value.code == "RESUMPTION_EXPECTED_REVISION_STALE"
    assert [header["review_revision"] for header in store.headers] == revisions
