"""M67F — THE PACKAGE COMPOSITION DELIVERS THE ACCEPTED FABRICATION PACKAGE.

WHAT THIS PROVES
================
The production package composition:
  * calls the existing 7AQ acceptance and 7AR package builder unchanged;
  * composes only for exactly one AUTO/GENERATED/VERIFIED connection whose durable artifact
    exists and whose project pointer was recorded;
  * uploads every packaged drawing through the EXISTING `fabrication-drawings` PDF path, with
    the SHA-256 of the exact bytes it uploaded, using a review-instance-scoped key and
    `upsert=false`;
  * returns an additive package status, delivery status, manifest, durable paths, hashes,
    provenance and limitations;
  * never reports a READY delivery it did not store, never raises for a known
    acceptance/build/upload failure, and never publishes a local path or raw exception text;
  * refuses REVIEW/CONFIRM, multi-connection, non-durable, non-pointered and non-verified
    cases with an explicit reason;
  * carries reviewer-supplied limitations without claiming the list is complete, and reports
    unavailable source provenance / 7AS NOT_RUN explicitly.

THE REAL SOURCE CASE
====================
`tests.test_real_world_sarsfield_002_package._build` builds the genuine Sarsfield FABS 002
VIEW B-B single-connection workflow (002 SHS + PL001 plate, bolted, 4 x Ø22) from the real
captured page. These tests call `compose_production_package` directly (the exact function the
route calls); `tests/test_real_world_m67f_production_route_package.py` drives the real
`resolve_production_connection` composition over a fresh single-connection workflow.

WHAT IS NOT PROVEN
==================
The package is not engineering approval or fabrication readiness. 7AS was not run. Storage is
a local double; no production storage is touched.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67f-package.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67f-package-placeholder-not-a-credential")

import pytest  # noqa: E402
from storage3.exceptions import StorageApiError  # noqa: E402

import app.production_review_resolution as resolution  # noqa: E402
from app.production_fabrication_artifact import (  # noqa: E402
    ARTIFACT_REFUSED_NOT_VERIFIED,
    ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
    ArtifactRefused,
    connection_artifact_segment,
    durable_object_path,
    upload_package_drawing,
)
from tests.test_real_world_sarsfield_002_package import (  # noqa: E402
    SARSFIELD_002_ENGINEERING_LIMITATIONS,
    _build,
)

PROJECT_UUID = "00000000-0000-4000-8000-000000000002"
USER_UUID = "00000000-0000-4000-8000-000000000001"
INSTANCE_A = "11111111-1111-4111-8111-111111111111"
INSTANCE_B = "22222222-2222-4222-8222-222222222222"
_UNSET = object()


class _Storage:
    """The storage double: models upsert=false and records accepted objects only."""

    def __init__(self, *, error: Exception | None = None, fail_from: int | None = None):
        self.error = error
        self.fail_from = fail_from
        self.uploads: list[tuple[str, bytes, dict]] = []
        self.attempts: list[tuple[str, bytes, dict]] = []
        self.objects: dict[str, bytes] = {}
        # Retrieval side, for per-artifact durability tests.
        self.downloads: list[tuple[str, str]] = []
        self.download_attempts: list[tuple[str, str]] = []
        self.missing: set[str] = set()
        self.corrupt: dict[str, bytes] = {}
        self.current_bucket: str | None = None

    def download(self, path, options=None, query_params=None):
        bucket = self.current_bucket
        self.download_attempts.append((bucket, path))
        if path in self.missing or path not in self.objects:
            raise StorageApiError("Object not found", "NotFound", 404)
        self.downloads.append((bucket, path))
        return self.corrupt.get(path, self.objects[path])

    def upload(self, path, content, file_options=None):
        options = dict(file_options or {})
        self.attempts.append((path, bytes(content), options))
        if self.error is not None:
            raise self.error
        if self.fail_from is not None and len(self.uploads) >= self.fail_from:
            raise RuntimeError("storage unavailable")
        if options.get("upsert") == "false" and path in self.objects:
            raise StorageApiError("The resource already exists", "Duplicate", 400)
        self.objects[path] = bytes(content)
        self.uploads.append((path, bytes(content), options))
        return {"path": path}


class _ArtifactClient:
    def __init__(self, storage: _Storage):
        self.storage_object = storage
        self.buckets: list[str] = []

    @property
    def storage(self):
        return self

    def from_(self, bucket):
        self.buckets.append(bucket)
        self.storage_object.current_bucket = bucket
        return self.storage_object


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("m67f-sarsfield"))


def _state(built):
    return built.workflow.connections[0]


def _record(built):
    return built.workflow.connection_records[0]


def _segment(built, *, instance=INSTANCE_A, revision=1):
    return connection_artifact_segment(
        _state(built).package_id, instance, revision)


def _durable(built, *, instance=INSTANCE_A):
    return durable_object_path(USER_UUID, PROJECT_UUID, _segment(built, instance=instance))


def _package_path(built, drawing_number, *, instance=INSTANCE_A, revision=1):
    package_id = _state(built).package_id
    segment = (f"package-r{revision}-i{instance}-{package_id}-{drawing_number}")
    return f"{USER_UUID}/{PROJECT_UUID}/{segment}/fabrication.pdf"


def _compose(built, tmp_path, *, storage=None, workflow=None,
             review_instance_id=INSTANCE_A, durable_path=_UNSET,
             pointer_recorded=True, limitations=()):
    storage = storage if storage is not None else _Storage()
    client = _ArtifactClient(storage)
    delivery = resolution.compose_production_package(
        workflow if workflow is not None else built.workflow,
        project_id=PROJECT_UUID,
        user_id=USER_UUID,
        package_id=_state(built).package_id,
        review_instance_id=review_instance_id,
        working_root=tmp_path / "package-work",
        artifact_client=client,
        connection_artifact_durable_path=(
            _durable(built, instance=review_instance_id)
            if durable_path is _UNSET else durable_path),
        connection_artifact_segment=_segment(built, instance=review_instance_id),
        pointer_recorded=pointer_recorded,
        engineering_limitations=tuple(limitations),
    )
    return delivery, client, storage


def _walk_strings(value, path="$"):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_strings(key, path + ".<key>")
            yield from _walk_strings(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _walk_strings(item, f"{path}[{index}]")


def _assert_wire_safe(response, *, roots=()):
    rendered = json.dumps(response)
    for token in ("Traceback (most recent call last)", "[Errno", "<class '", " at 0x",
                  "FileNotFoundError", "PermissionError", "OSError", "RuntimeError",
                  "StorageApiError", "StorageException", "service_role", "apikey",
                  "Bearer ", "fabrication-drawings", "storage/v1", "supabase.co",
                  *roots):
        assert token not in rendered, token
    for path, value in _walk_strings(response):
        assert "source_artifact" not in value or path.endswith(".<key>")
        assert not re.search(
            r"(?:^|[\s'\"(=\[])(?:[A-Za-z]:[\\/]|\\\\|/(?:Users|home|tmp|private|var|"
            r"Volumes|opt|app|srv|root|etc)/)", value), (path, value)
        assert "drawings/" not in value, (path, value)


# ======================================================================================
# 1. READY/COMPLETE, hash identity, part sheets, provenance and readiness.
# ======================================================================================
def test_a_resolved_real_connection_returns_a_ready_verified_package(built, tmp_path):
    delivery, client, storage = _compose(built, tmp_path)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "COMPLETE"
    assert delivery.acceptance_status == "ACCEPTED"
    assert delivery.failures == ()
    assert len(delivery.artifacts) == 3
    assert [artifact.drawing_number for artifact in delivery.artifacts] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3"]
    assert all(artifact.uploaded and artifact.durable_path for artifact in delivery.artifacts)
    assert all(artifact.failure is None for artifact in delivery.artifacts)
    assert all(f"/package-r1-i{INSTANCE_A}-" in artifact.durable_path
               for artifact in delivery.artifacts)

    assert client.buckets == ["fabrication-drawings"] * 3
    assert len(storage.uploads) == 3
    assert all(options["content-type"] == "application/pdf"
               for _path, _content, options in storage.uploads)
    assert all(options["upsert"] == "false"
               for _path, _content, options in storage.uploads)


def test_every_manifest_sha256_matches_the_uploaded_bytes(built, tmp_path):
    delivery, _client, storage = _compose(built, tmp_path)
    uploaded = {path: content for path, content, _options in storage.uploads}

    for artifact in delivery.artifacts:
        assert artifact.durable_path in uploaded
        assert artifact.sha256 == hashlib.sha256(
            uploaded[artifact.durable_path]).hexdigest()
    recorded = {drawing["drawing_number"]: drawing["artifact_sha256"]
                for drawing in delivery.manifest["drawings"]}
    for artifact in delivery.artifacts:
        assert recorded[artifact.drawing_number] == artifact.sha256


def test_requested_part_sheets_are_included(built, tmp_path):
    delivery, _client, _storage = _compose(built, tmp_path)
    marks = {drawing.get("piece_mark") for drawing in delivery.manifest["drawings"]
             if drawing.get("piece_mark")}
    assert marks == {"002", "PL001"}
    assert {drawing.get("artifact_kind") for drawing in delivery.manifest["drawings"]
            if drawing.get("artifact_kind")} == {"SINGLE_PART"}


def test_two_review_instances_produce_distinct_package_paths(built, tmp_path):
    first, _client_a, storage_a = _compose(
        built, tmp_path / "a", review_instance_id=INSTANCE_A)
    second, _client_b, storage_b = _compose(
        built, tmp_path / "b", review_instance_id=INSTANCE_B)
    assert first.delivery_status == second.delivery_status == "COMPLETE"
    paths_a = {artifact.durable_path for artifact in first.artifacts}
    paths_b = {artifact.durable_path for artifact in second.artifacts}
    assert paths_a.isdisjoint(paths_b)
    assert set(storage_a.objects).isdisjoint(set(storage_b.objects))
    assert all(f"-i{INSTANCE_A}-" in path for path in paths_a)
    assert all(f"-i{INSTANCE_B}-" in path for path in paths_b)


def test_supplied_limitations_are_carried_without_claiming_completeness(built, tmp_path):
    delivery, _client, _storage = _compose(
        built, tmp_path, limitations=SARSFIELD_002_ENGINEERING_LIMITATIONS)
    for limitation in SARSFIELD_002_ENGINEERING_LIMITATIONS:
        assert limitation in delivery.limitations
        assert limitation in delivery.manifest["readiness"]["engineering_limitations"]
        assert limitation in delivery.to_response()["limitations"]
    assert delivery.provenance["engineering_limitations"] == {
        "status": "SUPPLIED", "count": len(SARSFIELD_002_ENGINEERING_LIMITATIONS)}
    assert delivery.provenance["limitation_completeness"] == "NOT_CLAIMED"
    assert delivery.provenance["fabricator_acceptance"] == "NOT_RUN"
    assert "every known unresolved engineering requirement" not in (
        delivery.manifest["readiness"]["statement"])


def test_absent_limitations_are_reported_as_not_supplied(built, tmp_path):
    delivery, _client, _storage = _compose(built, tmp_path)
    assert delivery.provenance["engineering_limitations"] == {
        "status": "NOT_SUPPLIED", "count": 0}
    assert delivery.provenance["limitation_completeness"] == "NOT_CLAIMED"
    assert delivery.provenance["source_issue_identity"] == "NOT_ASSERTED"
    assert delivery.provenance["source_document_sha256"] == "NOT_ASSERTED"
    assert delivery.provenance["source_revision"] == "NOT_ASSERTED"
    assert delivery.provenance["source_material_list"] == "NOT_SUPPLIED"
    assert delivery.provenance["source_notes"] == "NOT_SUPPLIED"
    readiness = delivery.manifest["readiness"]
    assert readiness["limitation_completeness"] == "NOT_CLAIMED"
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False


def test_the_package_manifest_never_claims_approval_or_fabrication_readiness(built, tmp_path):
    delivery, _client, _storage = _compose(built, tmp_path)
    readiness = delivery.manifest["readiness"]
    assert readiness["engineering_approved"] is False
    assert readiness["fabrication_ready"] is False
    assert readiness["artifacts_packaged_and_verified"] is True
    assert readiness["limitation_completeness"] == "NOT_CLAIMED"
    response = delivery.to_response()
    assert response["engineering_approved"] is False
    assert response["fabrication_ready"] is False
    assert response["provenance"]["fabricator_acceptance"] == "NOT_RUN"


def test_the_ready_response_is_recursively_free_of_local_paths(built, tmp_path):
    delivery, _client, _storage = _compose(built, tmp_path)
    _assert_wire_safe(delivery.to_response(), roots=(str(tmp_path),))


# ======================================================================================
# 2. Fail-closed outcomes and the pointer/durable gate.
# ======================================================================================
@pytest.mark.parametrize("decision", ["REVIEW", "CONFIRM"])
def test_review_and_confirm_return_no_package(built, tmp_path, decision):
    state = dataclasses.replace(_state(built), decision=decision)
    workflow = dataclasses.replace(built.workflow, connections=(state,))
    delivery, _client, storage = _compose(built, tmp_path, workflow=workflow)

    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.delivery_status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_DECISION"
    assert delivery.artifacts == ()
    assert storage.uploads == []


def test_a_multi_connection_workflow_skips_composition(built, tmp_path):
    workflow = dataclasses.replace(
        built.workflow,
        connections=built.workflow.connections * 2,
        connection_records=built.workflow.connection_records * 2,
    )
    delivery, _client, storage = _compose(built, tmp_path, workflow=workflow)
    response = delivery.to_response()
    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION"
    assert "does not hold exactly one connection" in response["reason"]
    assert storage.uploads == []


def test_no_durable_artifact_means_no_package(built, tmp_path):
    delivery, _client, storage = _compose(
        built, tmp_path, durable_path=None, pointer_recorded=True)
    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT"
    assert storage.uploads == []


def test_a_local_path_is_not_a_durable_identity(built, tmp_path):
    delivery, _client, storage = _compose(
        built, tmp_path, durable_path=str(tmp_path / "local.pdf"))
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT"
    assert storage.uploads == []


def test_an_unrecorded_pointer_means_no_package(built, tmp_path):
    delivery, _client, storage = _compose(
        built, tmp_path, pointer_recorded=False)
    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_NOT_POINTERED"
    assert storage.uploads == []


# ======================================================================================
# 3. Acceptance, builder, hash, collision and upload failures.
# ======================================================================================
def test_acceptance_failure_cannot_be_reported_as_ready(built, tmp_path, monkeypatch):
    refusal = types.SimpleNamespace(
        status="NOT_ACCEPTED",
        reason=f"a human decision has no provenance at {tmp_path}/x.pdf",
        connections=(types.SimpleNamespace(
            package_id=_state(built).package_id, accepted=False,
            reason=f"a human decision has no provenance at {tmp_path}/x.pdf"),),
        engineering_limitations=(),
    )
    monkeypatch.setattr(resolution, "accept_production_job", lambda *a, **k: refusal)
    delivery, _client, storage = _compose(built, tmp_path)
    response = delivery.to_response()

    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.delivery_status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_ACCEPTANCE"
    assert delivery.acceptance_status == "NOT_ACCEPTED"
    assert delivery.failures == ("PACKAGE_NOT_ATTEMPTED_ACCEPTANCE",)
    assert storage.uploads == []
    _assert_wire_safe(response, roots=(str(tmp_path),))


def test_builder_failure_cannot_be_reported_as_ready(built, tmp_path, monkeypatch):
    blocked = types.SimpleNamespace(
        status="BLOCKED",
        reason=f"a package check failed at {tmp_path}/x.pdf",
        issues=(types.SimpleNamespace(
            severity="BLOCKER", code="SOURCE_ARTIFACT_PRESENT",
            detail=f"the recorded artifact {tmp_path}/x.pdf was not readable"),),
        manifest=(),
        engineering_limitations=(),
    )
    monkeypatch.setattr(resolution, "build_fabrication_package", lambda *a, **k: blocked)
    delivery, _client, storage = _compose(built, tmp_path)

    assert delivery.status == "BLOCKED"
    assert delivery.delivery_status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_BUILD_BLOCKED"
    assert delivery.failures == ("SOURCE_ARTIFACT_PRESENT",)
    assert storage.uploads == []
    _assert_wire_safe(delivery.to_response(), roots=(str(tmp_path),))


def test_a_builder_exception_is_reported_not_raised(built, tmp_path, monkeypatch, caplog):
    def explode(*_args, **_kwargs):
        raise RuntimeError(f"builder exploded at {tmp_path}/x.pdf")

    monkeypatch.setattr(resolution, "build_fabrication_package", explode)
    delivery, _client, storage = _compose(built, tmp_path)
    response = delivery.to_response()

    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_BUILD_FAILED"
    assert "builder exploded" not in json.dumps(response)
    assert storage.uploads == []
    _assert_wire_safe(response, roots=(str(tmp_path),))
    assert "builder exploded" in caplog.text


def test_a_full_upload_failure_is_ready_but_not_stored(built, tmp_path):
    storage = _Storage(error=RuntimeError("storage unavailable"))
    delivery, _client, _storage = _compose(built, tmp_path, storage=storage)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "FAILED"
    assert delivery.failures == ("PACKAGE_UPLOAD_FAILED",)
    assert all(artifact.uploaded is False for artifact in delivery.artifacts)
    assert all(artifact.durable_path is None for artifact in delivery.artifacts)
    assert all(artifact.failure == "PACKAGE_UPLOAD_FAILED"
               for artifact in delivery.artifacts)
    _assert_wire_safe(delivery.to_response(), roots=(str(tmp_path),))


def test_a_partial_upload_names_exactly_what_was_and_was_not_stored(built, tmp_path):
    storage = _Storage(fail_from=1)
    delivery, _client, _storage = _compose(built, tmp_path, storage=storage)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "PARTIAL"
    assert len(storage.uploads) == 1
    delivered = [artifact for artifact in delivery.artifacts if artifact.uploaded]
    missing = [artifact for artifact in delivery.artifacts if not artifact.uploaded]
    assert len(delivered) == 1 and len(missing) == 2
    assert delivered[0].durable_path == storage.uploads[0][0]
    assert all(artifact.durable_path is None for artifact in missing)
    assert all(artifact.failure == "PACKAGE_UPLOAD_FAILED" for artifact in missing)


def test_an_existing_package_object_is_a_named_collision(built, tmp_path):
    storage = _Storage()
    existing = _package_path(built, "STEELSPEC-001")
    storage.objects[existing] = b"%PDF-OLD-ARTIFACT"
    delivery, _client, _storage = _compose(built, tmp_path, storage=storage)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "PARTIAL"
    first = delivery.artifacts[0]
    assert first.uploaded is False
    assert first.durable_path is None
    assert first.failure == "PACKAGE_UPLOAD_COLLISION"
    assert storage.objects[existing] == b"%PDF-OLD-ARTIFACT"
    assert existing not in [path for path, _content, _options in storage.uploads]


def test_a_sha256_mismatch_is_never_uploaded(built, tmp_path, monkeypatch):
    real_builder = resolution.build_fabrication_package

    def tampered(*args, **kwargs):
        package = real_builder(*args, **kwargs)
        items = list(package.items)
        items[0] = dataclasses.replace(items[0], artifact_sha256="0" * 64)
        return dataclasses.replace(package, items=tuple(items))

    monkeypatch.setattr(resolution, "build_fabrication_package", tampered)
    delivery, _client, storage = _compose(built, tmp_path)
    assert delivery.status == "READY"
    assert delivery.delivery_status == "PARTIAL"
    assert len(storage.uploads) == 2
    assert delivery.artifacts[0].failure == "PACKAGE_ARTIFACT_SHA256_MISMATCH"


def test_a_missing_packaged_file_is_reported_without_a_local_path(built, tmp_path, monkeypatch):
    real_builder = resolution.build_fabrication_package

    def missing(*args, **kwargs):
        package = real_builder(*args, **kwargs)
        target = Path(kwargs["output_dir"]) / package.items[0].packaged_path
        target.unlink()
        return package

    monkeypatch.setattr(resolution, "build_fabrication_package", missing)
    delivery, _client, storage = _compose(built, tmp_path)
    response = delivery.to_response()
    assert delivery.status == "READY"
    assert delivery.delivery_status == "PARTIAL"
    first = delivery.artifacts[0]
    assert first.failure == "PACKAGE_ARTIFACT_READ_FAILED"
    assert first.detail_code == "PACKAGE_ARTIFACT_MISSING"
    assert first.durable_path is None
    _assert_wire_safe(response, roots=(str(tmp_path),))


# ======================================================================================
# 4. The upload helper's own preconditions.
# ======================================================================================
def test_unverified_package_drawing_is_refused_before_storage():
    storage = _Storage()
    with pytest.raises(ArtifactRefused) as caught:
        upload_package_drawing(
            user_id=USER_UUID, project_id=PROJECT_UUID,
            review_instance_id=INSTANCE_A, package_id="RP-0001",
            review_revision=1, drawing_number="STEELSPEC-001",
            content=b"%PDF-1.4 test", verification_status="FAILED",
            client=_ArtifactClient(storage))
    assert caught.value.code == ARTIFACT_REFUSED_NOT_VERIFIED
    assert storage.attempts == []


def test_whitespace_drawing_number_is_refused():
    storage = _Storage()
    for value in (" STEELSPEC-001", "STEELSPEC-001 ", "STEELSPEC-001\n",
                  "\tSTEELSPEC-001"):
        with pytest.raises(ArtifactRefused) as caught:
            upload_package_drawing(
                user_id=USER_UUID, project_id=PROJECT_UUID,
                review_instance_id=INSTANCE_A, package_id="RP-0001",
                review_revision=1, drawing_number=value,
                content=b"%PDF-1.4 test", verification_status="VERIFIED",
                client=_ArtifactClient(storage))
        assert caught.value.code == ARTIFACT_REFUSED_UNSAFE_IDENTIFIER
    assert storage.attempts == []


def test_unknown_part_mark_is_a_controlled_generation_failure(built, tmp_path):
    from app.cad_engine.drawing_dispatch import (
        OUTPUT_STATUS_GENERATION_FAILED,
        dispatch_fabrication_drawing,
    )

    record = _record(built)
    result = dispatch_fabrication_drawing(
        record.gate_result, record.pipeline, tmp_path / "dispatch",
        single_part_member_marks=("NOPE",))
    assert result.output_status == OUTPUT_STATUS_GENERATION_FAILED
    assert "NOPE" in (result.generation_error or "")

    failed_record = dataclasses.replace(record, dispatch_result=result)
    failed_state = dataclasses.replace(
        _state(built), output_status=OUTPUT_STATUS_GENERATION_FAILED,
        verification_status=None)
    workflow = dataclasses.replace(
        built.workflow, connections=(failed_state,),
        connection_records=(failed_record,))
    delivery, _client, storage = _compose(built, tmp_path, workflow=workflow)

    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_NOT_GENERATED"
    assert "NOPE" not in json.dumps(delivery.to_response())
    assert storage.uploads == []
