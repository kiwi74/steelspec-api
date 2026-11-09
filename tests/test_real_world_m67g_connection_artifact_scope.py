"""M67G — TWO REVIEW INSTANCES KEEP DISTINCT CONNECTION ARTIFACTS AND REFERENCES.

THE DEFECT THIS FILE REPRODUCES
===============================
Before M67G the per-connection durable artifact was keyed only by
`<user>/<project>/<package_id>/fabrication.pdf`, and `RP-0001` is a submission-order label
that restarts for every document-scoped review collection. Two review instances of one
project therefore wrote the same object with `upsert=true`: the second silently replaced the
first, both responses named the same path, and the single project pointer could not attribute
the object to either instance.

WHAT THIS PROVES
================
Two genuinely different review instances, with the SAME project, owner, package ID and
revision, driven through the REAL `resolve_production_connection` over ONE shared storage
double, ONE shared working root, ONE review-store double and ONE project pointer double:

  * their connection artifact paths are distinct and instance-scoped;
  * their bytes are distinct and neither object is overwritten;
  * each response's `artifact_reference` names its own instance/revision/package and path;
  * their local workspaces are distinct;
  * their M67F package objects are distinct;
  * a pointer failure leaves that instance's object stored but unpointed, without affecting
    the other instance; a composition failure preserves the revision, pointer and object;
  * a legacy project-scoped chain keeps today's legacy path and reports scope `PROJECT`.

THE PROJECT POINTER
===================
`projects.fab_drawings_pdf_path` is a SINGLE project-level column. M67G makes the OBJECT and
the RESPONSE REFERENCE instance-safe, and the pointer writer is given the same scoped segment;
but the column itself can hold only one value. The tests below assert the pointer is a
last-write convenience, never a per-instance store. A persistent per-instance pointer requires
an additive column/table and the snapshot-writer RPC changes (a migration), which this task
does not apply.
"""
from __future__ import annotations

import hashlib
import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67g-scope.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67g-scope-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.cad_engine.connection_locations as locations  # noqa: E402
import app.production_review_resolution as resolution  # noqa: E402
from app.production_fabrication_artifact import (  # noqa: E402
    connection_artifact_segment,
    durable_object_path,
)
from app.production_review_resolution import (  # noqa: E402
    PACKAGE_BUILD_FAILED,
    PACKAGE_NOT_ATTEMPTED_NOT_POINTERED,
    POINTER_WRITE_FAILED,
)
from tests.test_real_world_m67f_production_route_package import (  # noqa: E402
    FRAME,
    OWNER,
    PROJECT,
    _binding,
    _fresh_workflow,
    _request,
)
from tests.test_real_world_sarsfield_002_package import _Matcher  # noqa: E402

INSTANCE_A = "11111111-1111-4111-8111-111111111111"
INSTANCE_B = "22222222-2222-4222-8222-222222222222"
DOC_A = "doc-sarsfield-002-rev2"
DOC_B = "doc-sarsfield-002-reread"

#: The genuine production functions, captured ONCE before any monkeypatch. Each drive
#: re-patches the module, so reading the attribute at drive time would capture the prior
#: drive's wrapper and double-apply it (and double-tag the payload).
_REAL_UPLOAD = resolution.upload_verified_artifact
_REAL_PACKAGE_UPLOAD = resolution.upload_package_drawing
_REAL_COMPOSE = resolution.compose_production_package
_REAL_RESOLVE = resolution.resolve_project_connection


class _SharedStorage:
    """One storage for both instances; records accepted writes and overwrites."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.accepted: list[tuple[str, bytes, dict]] = []
        self.attempts: list[tuple[str, bytes, dict]] = []
        self.overwrites: list[tuple[str, bytes, bytes]] = []

    def upload(self, path, content, file_options=None):
        options = dict(file_options or {})
        payload = bytes(content)
        self.attempts.append((path, payload, options))
        if path in self.objects:
            self.overwrites.append((path, self.objects[path], payload))
        self.objects[path] = payload
        self.accepted.append((path, payload, options))
        return {"path": path}


class _ArtifactClient:
    def __init__(self, storage):
        self.storage_object = storage
        self.buckets: list[str] = []

    @property
    def storage(self):
        return self

    def from_(self, bucket):
        self.buckets.append(bucket)
        return self.storage_object


class _ReviewStore:
    """Per-instance revision heads, never one project-global head."""

    def __init__(self):
        self.heads: dict[str | None, int] = {}
        self.recorded: list[tuple[str | None, object]] = []
        self.calls: list[str] = []

    def latest_recorded_revision(self, project_id, *, review_instance_id=None, client=None):
        self.calls.append("latest")
        return self.heads.get(review_instance_id, 0)

    def project_evidence_rows(self, project_id, *, repository=None):
        self.calls.append("evidence")
        return {}

    def record_project_review(self, binding, resolved, **kwargs):
        self.calls.append("record")
        instance = kwargs["review_instance_id"]
        self.recorded.append((instance, resolved))
        self.heads[instance] = resolved.revision
        return types.SimpleNamespace(review_revision=resolved.revision)


class _Claim:
    def __init__(self):
        self.acquires: list[tuple] = []
        self.releases: list[tuple] = []

    def acquire(self, project_id, holder, *, review_instance_id=None, client=None):
        self.acquires.append((project_id, holder, review_instance_id))
        return types.SimpleNamespace(claim_token=f"token-{review_instance_id}")

    def release(self, project_id, token, *, review_instance_id=None, client=None):
        self.releases.append((project_id, token, review_instance_id))


class _Pointer:
    """A project-level last-write pointer with an explicit write log."""

    def __init__(self):
        self.writes: list[dict] = []
        self.fail_for: set[str] = set()
        self.value: str | None = None

    def record(self, *, user_id, project_id, connection_id, durable_path,
               client=None, **kwargs):
        instance = kwargs.get("review_instance_id")
        if any(f"-i{failed}-" in connection_id for failed in self.fail_for):
            raise RuntimeError("pointer store unavailable")
        # Preserve the production equality invariant through the production helper.
        assert durable_path == durable_object_path(user_id, project_id, connection_id)
        self.writes.append(dict(
            user_id=user_id, project_id=project_id, connection_id=connection_id,
            durable_path=durable_path, review_instance_id=instance))
        self.value = durable_path
        return durable_path


def _tag(content: bytes, tag: str) -> bytes:
    return content + b"\n% M67G instance payload: " + tag.encode() + b"\n"


def _drive(monkeypatch, root, *, instance, document_id, storage, client,
           review_store, pointer, compose_raises=False):
    workflow, group = _fresh_workflow(root)
    request = _request(group)
    claim = _Claim()
    connection_payloads: list[bytes] = []
    resolution_calls: list[str] = []

    real_upload = _REAL_UPLOAD
    real_package_upload = _REAL_PACKAGE_UPLOAD
    real_compose = _REAL_COMPOSE

    def connection_upload(**kwargs):
        content = kwargs.pop("content")
        tagged = _tag(content, "instance-a" if instance == INSTANCE_A else (
            "instance-b" if instance == INSTANCE_B else "project"))
        connection_payloads.append(tagged)
        kwargs["client"] = client
        return real_upload(content=tagged, **kwargs)

    def package_upload(**kwargs):
        kwargs["client"] = client
        return real_package_upload(**kwargs)

    def compose(*args, **kwargs):
        resolution_calls.append(kwargs.get("review_instance_id"))
        if compose_raises and kwargs.get("review_instance_id") == instance:
            raise RuntimeError("composition exploded")
        return real_compose(*args, **kwargs)

    monkeypatch.setattr(resolution, "_review_store", lambda: review_store)
    monkeypatch.setattr(
        resolution, "instance_for_resolution",
        lambda project_id, *, document_id=None, review_client=None, registry=None:
            types.SimpleNamespace(review_instance_id=instance))
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(
        resolution, "resume_project_workflow",
        lambda *a, **k: types.SimpleNamespace(
            workflow=workflow, head_revision=0,
            source_disagreements_by_package_id={},
            capture_run_ids=(f"run-{instance}",), agreements=()))
    monkeypatch.setattr(
        resolution, "record_fabrication_pointer",
        lambda **kwargs: pointer.record(**kwargs))
    monkeypatch.setattr(resolution, "upload_verified_artifact", connection_upload)
    monkeypatch.setattr(resolution, "upload_package_drawing", package_upload)
    monkeypatch.setattr(resolution, "compose_production_package", compose)
    monkeypatch.setattr(locations, "current_frame_identity",
                        lambda project_id, *, client=None: FRAME)
    original_resolve = _REAL_RESOLVE

    def resolve(*args, **kwargs):
        resolution_calls.append("resolve")
        return original_resolve(*args, **kwargs)

    monkeypatch.setattr(resolution, "resolve_project_connection", resolve)

    outcome = resolution.resolve_production_connection(
        binding=_binding(), package_id=group.review_package_id, request=request,
        document_id=document_id, artifact_client=client, review_client=None,
        claim_client=None, pointer_client=None, section_matcher=_Matcher(),
        repository=None, history=(), working_dir=root)
    return outcome, group, claim, connection_payloads


def _paths(outcome_a, outcome_b):
    return outcome_a.durable_artifact_path, outcome_b.durable_artifact_path


def _assert_scoped_path(path, instance):
    assert path is not None
    parts = path.split("/")
    assert len(parts) == 4
    assert parts[0] == OWNER and parts[1] == PROJECT
    assert f"-i{instance}-" in parts[2]
    assert parts[3] == "fabrication.pdf"


# ======================================================================================
# 1. Two instances, one project/package/revision: distinct identities and bytes.
# ======================================================================================
def test_two_instances_of_one_package_store_distinct_connection_artifacts(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()

    outcome_a, group_a, claim_a, payload_a = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_A, document_id=DOC_A,
        storage=storage, client=client, review_store=review_store, pointer=pointer)
    outcome_b, group_b, claim_b, payload_b = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_B, document_id=DOC_B,
        storage=storage, client=client, review_store=review_store, pointer=pointer)

    assert group_a.review_package_id == group_b.review_package_id == "RP-0001"
    assert outcome_a.project_id == outcome_b.project_id == PROJECT
    assert outcome_a.review_revision == outcome_b.review_revision == 1
    a_path, b_path = _paths(outcome_a, outcome_b)
    assert a_path != b_path
    _assert_scoped_path(a_path, INSTANCE_A)
    _assert_scoped_path(b_path, INSTANCE_B)
    assert INSTANCE_B not in a_path and INSTANCE_A not in b_path

    assert storage.objects[a_path] == payload_a[0]
    assert storage.objects[b_path] == payload_b[0]
    assert payload_a[0] != payload_b[0]
    assert [p for p, _c, _o in storage.accepted].count(a_path) == 1
    assert [p for p, _c, _o in storage.accepted].count(b_path) == 1
    assert storage.overwrites == []

    # Each response's reference names its own instance and path, and the hash matches
    # the bytes actually stored at that path.
    for outcome, instance, path in (
            (outcome_a, INSTANCE_A, a_path), (outcome_b, INSTANCE_B, b_path)):
        reference = outcome.artifact_reference
        assert reference["review_instance_id"] == instance
        assert reference["review_revision"] == 1
        assert reference["review_package_id"] == "RP-0001"
        assert reference["durable_path"] == path
        assert reference["scope"] == "REVIEW_INSTANCE"
        response_reference = outcome.to_response()["artifact_reference"]
        assert response_reference["durable_path"] == path
        assert response_reference["review_instance_id"] == instance
        # The test tags the uploaded bytes to make the two instances distinguishable; the
        # reference's hash is the VERIFIED artifact's hash, so compare it to the untagged
        # bytes. In production the uploaded bytes ARE the verified bytes.
        untagged = storage.objects[path].split(
            b"\n% M67G instance payload: ", 1)[0]
        assert reference["sha256"] == hashlib.sha256(untagged).hexdigest()

    # The shared project pointer is a LAST-WRITE value; it names B's artifact now, and
    # A's artifact remains byte-identical and independently referenced by A's response.
    assert pointer.value == b_path
    assert pointer.writes[0]["durable_path"] == a_path
    assert pointer.writes[1]["durable_path"] == b_path
    assert storage.objects[a_path] == payload_a[0]

    # Distinct local workspaces, read from the recorded resolutions.
    local_paths = []
    for instance, resolved in review_store.recorded:
        local_paths.append(Path(resolved.connection_records[0]
                               .verification_result.artifact_path).parent)
    assert local_paths[0] != local_paths[1]
    assert not local_paths[0].is_relative_to(local_paths[1])
    assert not local_paths[1].is_relative_to(local_paths[0])
    assert f"-i{INSTANCE_A}-" in local_paths[0].name
    assert f"-i{INSTANCE_B}-" in local_paths[1].name

    # Claims are per instance.
    assert claim_a.acquires[0][2] == INSTANCE_A
    assert claim_b.acquires[0][2] == INSTANCE_B


def test_one_shared_store_holds_each_instance_package_object_once(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()
    outcome_a, _group_a, _claim_a, _payload_a = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_A, document_id=DOC_A,
        storage=storage, client=client, review_store=review_store, pointer=pointer)
    outcome_b, _group_b, _claim_b, _payload_b = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_B, document_id=DOC_B,
        storage=storage, client=client, review_store=review_store, pointer=pointer)

    assert outcome_a.package["status"] == "READY"
    assert outcome_a.package["delivery_status"] == "COMPLETE"
    assert outcome_b.package["status"] == "READY"
    assert outcome_b.package["delivery_status"] == "COMPLETE"

    # 6 writes per drive: the connection artifact, its two requested single-part
    # sheets, and the three package drawings. Every one is unique.
    assert len(storage.accepted) == 12
    assert len({path for path, _content, _options in storage.accepted}) == 12
    assert storage.overwrites == []

    for outcome, instance in ((outcome_a, INSTANCE_A), (outcome_b, INSTANCE_B)):
        for artifact in outcome.package["artifacts"]:
            assert f"-i{instance}-" in artifact["durable_path"]
            assert artifact["durable_path"] in storage.objects
            assert artifact["sha256"] == hashlib.sha256(
                storage.objects[artifact["durable_path"]]).hexdigest()

    # The connection artifact keeps its own-scope overwrite semantics (`upsert=true`);
    # package drawings are non-overwriting (`upsert=false`).
    connection_options = [
        options for path, _content, options in storage.accepted
        if path in (outcome_a.durable_artifact_path, outcome_b.durable_artifact_path)]
    assert all(options["upsert"] == "true" for options in connection_options)
    package_options = [
        options for path, _content, options in storage.accepted
        if path not in (outcome_a.durable_artifact_path, outcome_b.durable_artifact_path)]
    assert all(options["upsert"] == "false" for options in package_options)


# ======================================================================================
# 2. Failure paths: each instance's outcome is truthful and does not damage the other.
# ======================================================================================
def test_a_pointer_failure_leaves_that_instances_object_unpointed(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()
    pointer.fail_for = {INSTANCE_A}

    outcome_a, _group_a, _claim_a, payload_a = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_A, document_id=DOC_A,
        storage=storage, client=client, review_store=review_store, pointer=pointer)
    outcome_b, _group_b, _claim_b, _payload_b = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_B, document_id=DOC_B,
        storage=storage, client=client, review_store=review_store, pointer=pointer)

    a_path = outcome_a.durable_artifact_path
    assert a_path is not None
    assert outcome_a.pointer_recorded is False
    assert POINTER_WRITE_FAILED in outcome_a.failures
    assert outcome_a.package["status"] == "NOT_ATTEMPTED"
    assert outcome_a.package["reason_code"] == PACKAGE_NOT_ATTEMPTED_NOT_POINTERED
    assert storage.objects[a_path] == payload_a[0]
    assert review_store.heads[INSTANCE_A] == 1

    b_path = outcome_b.durable_artifact_path
    assert outcome_b.pointer_recorded is True
    assert outcome_b.package["delivery_status"] == "COMPLETE"
    assert pointer.value == b_path
    assert a_path != b_path
    assert storage.objects[a_path] == payload_a[0]


def test_a_composition_failure_preserves_revision_pointer_and_object(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()

    outcome_a, _group_a, _claim_a, payload_a = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_A, document_id=DOC_A,
        storage=storage, client=client, review_store=review_store, pointer=pointer,
        compose_raises=True)
    outcome_b, _group_b, _claim_b, _payload_b = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_B, document_id=DOC_B,
        storage=storage, client=client, review_store=review_store, pointer=pointer)

    a_path = outcome_a.durable_artifact_path
    assert outcome_a.review_revision == 1
    assert outcome_a.pointer_recorded is True
    assert outcome_a.failures == ()
    assert outcome_a.package["status"] == "NOT_ATTEMPTED"
    assert outcome_a.package["reason_code"] == PACKAGE_BUILD_FAILED
    assert storage.objects[a_path] == payload_a[0]
    assert review_store.heads[INSTANCE_A] == 1

    assert outcome_b.package["delivery_status"] == "COMPLETE"
    assert storage.objects[a_path] == payload_a[0]
    assert pointer.value == outcome_b.durable_artifact_path
    assert storage.overwrites == []


def test_a_second_instance_does_not_overwrite_the_first_object(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()

    outcome_a, group_a, _claim_a, payload_a = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_A, document_id=DOC_A,
        storage=storage, client=client, review_store=review_store, pointer=pointer)
    a_path = outcome_a.durable_artifact_path
    first_bytes = storage.objects[a_path]
    assert first_bytes == payload_a[0]

    # A second drive for the same instance/revision is the same logical deliverable. The
    # connection artifact's documented overwrite semantics replace its OWN object, never
    # another instance's.
    outcome_b, _group_b, _claim_b, payload_b = _drive(
        monkeypatch, tmp_path, instance=INSTANCE_B, document_id=DOC_B,
        storage=storage, client=client, review_store=review_store, pointer=pointer)
    assert outcome_b.durable_artifact_path != a_path
    assert storage.objects[a_path] == first_bytes
    assert storage.overwrites == []


# ======================================================================================
# 3. Legacy project-scoped chains keep today's identity and are never attributed.
# ======================================================================================
def test_a_legacy_project_chain_keeps_the_legacy_path_and_project_scope(
        monkeypatch, tmp_path):
    storage = _SharedStorage()
    client = _ArtifactClient(storage)
    review_store = _ReviewStore()
    pointer = _Pointer()

    outcome, group, _claim, _payload = _drive(
        monkeypatch, tmp_path, instance=None, document_id=None,
        storage=storage, client=client, review_store=review_store, pointer=pointer)

    legacy = durable_object_path(OWNER, PROJECT, group.review_package_id)
    assert outcome.durable_artifact_path == legacy
    assert outcome.artifact_reference["scope"] == "PROJECT"
    assert outcome.artifact_reference["review_instance_id"] is None
    assert outcome.artifact_reference["durable_path"] == legacy
    assert pointer.value == legacy
    assert storage.objects[legacy] is not None
