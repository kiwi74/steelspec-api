"""M8F — PACKAGE-SCOPE PLACEMENT CONSISTENCY.

WHAT THIS PROVES
================
* A connection's placement review state is derived from the RECORDED task: not requested,
  OPEN, answered-unresolved, answered-refused, or answered-accepted. An OPEN or refused
  review blocks a package; "not requested" does not.
* Every INCLUDED connection's recorded placement artifact is collected for the package,
  attributed to its own connection, downloaded with its recorded digest, and its rows are
  reproduced from the recorded answer. A missing/tampered artifact blocks.
* The manifest can represent MULTIPLE placement reviews without pairing one connection's
  drawing with another's rows.
* The builder refuses a package with duplicate item/view identities and refuses an unsafe
  view drawing number before writing anything.

Fixtures are synthetic (the M5A TEST document and generic PDFs). No database, Storage,
migration or Git mutation occurs.
"""
from __future__ import annotations

import hashlib
import io
from types import SimpleNamespace

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

import app.production_review_resolution as resolution
from app.cad_engine.component_placements import (
    PLACEMENT_STATE_ANSWERED_ACCEPTED,
    PLACEMENT_STATE_ANSWERED_REFUSED,
    PLACEMENT_STATE_ANSWERED_UNRESOLVED,
    PLACEMENT_STATE_NOT_REQUESTED,
    PLACEMENT_STATE_OPEN,
    ComponentPlacementProjection,
    component_placement_review_state,
)
from app.cad_engine.fabrication_package import (
    CHECK_NO_DUPLICATE_IDENTITY,
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    PACKAGE_VIEW_STATUS_FAILED,
    _evaluate_view,
    _manifest_projection,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import accept_production_job
from app.production_fabrication_artifact import durable_object_path
from tests.test_real_world_m5a_bolt_callout_production import (
    _Matcher,
    _build as _m5a_build,
)
from tests.m8g_synthetic_schedule import (
    schedule_provider,
    synthetic_schedule,
)
from tests.test_real_world_m8d_placement_production_acceptance import (
    ASSEMBLY_ID,
    INSTANCE,
    OWNER,
    PROJECT,
    _binding,
    _frame_row,
    _placement_answer,
    _request,
    _start_with_placements,
)
from tests.test_real_world_production_package_composition import (
    _ArtifactClient,
    _Storage,
)
from tests.test_real_world_m67f_production_route_package import _Claim
from app.cad_engine.connection_review_snapshot import (
    STAGE_EVIDENCE_KEY,
    build_review_snapshot,
    snapshot_from_rows,
)
from app.production_review.project_workflow_resumption import replay_revision
from app.production_fabrication_artifact import connection_artifact_segment

FRAME = "FRAME-M8F-SYNTHETIC"
CITATION = "SYNTHETIC M8F CONTRACT VALUE — not a reviewed drawing decision"


def _task(*, status="OPEN", resolution=None) -> dict:
    return {
        "task_id": "RP-0001-T09",
        "task_type": "PROVIDE_COMPONENT_PLACEMENTS",
        "answer_type": "COMPONENT_PLACEMENTS_VALUE",
        "status": status,
        "resolution": resolution,
    }


def _answer(*, unresolved=False) -> dict:
    answer = _placement_answer()
    answer["assembly_id"] = ASSEMBLY_ID
    if unresolved:
        answer["components"] = [{
            "component_id": "MEMBER:M1", "component_kind": "MEMBER",
            "component_mark": "M1", "occurrence": 1,
            "decision_state": "UNRESOLVED",
            "rationale": "SYNTHETIC M8F: reviewer could not establish the placement",
            "unresolved_dofs": [
                "x", "y", "z", "rotation_x", "rotation_y", "rotation_z"],
            "geometry_provenance": "HUMAN_REVIEWED",
        }]
    return answer


def _resolved_answer(**kwargs) -> dict:
    return {
        "task_id": "RP-0001-T09",
        "task_type": "PROVIDE_COMPONENT_PLACEMENTS",
        "answer_type": "COMPONENT_PLACEMENTS_VALUE",
        "answer": _answer(**kwargs),
        "evidence": "SYNTHETIC M8F reviewer evidence",
    }


# ======================================================================================
# 1. Review-task state classification.
# ======================================================================================
class TestReviewTaskState:
    def test_no_task_is_not_requested_and_does_not_block(self):
        state = component_placement_review_state((), review_package_id="RP-0001")
        assert state.state == PLACEMENT_STATE_NOT_REQUESTED
        assert state.blocks_package is False

    def test_open_is_not_treated_as_complete(self):
        state = component_placement_review_state(
            (_task(status="OPEN"),), review_package_id="RP-0001")
        assert state.state == PLACEMENT_STATE_OPEN
        assert state.blocks_package is True

    def test_answered_unresolved_is_distinguished(self):
        projection = ComponentPlacementProjection(
            applied=(), problems=("PLACEMENT_UNRESOLVED:RP-0001/MEMBER:M1/1",))
        state = component_placement_review_state(
            (_task(status="RESOLVED", resolution=_resolved_answer(unresolved=True)),),
            review_package_id="RP-0001", projection=projection)
        assert state.state == PLACEMENT_STATE_ANSWERED_UNRESOLVED
        assert state.blocks_package is True

    def test_answered_accepted_requires_a_complete_projection(self):
        projection = ComponentPlacementProjection(
            applied=(object(),), problems=())
        state = component_placement_review_state(
            (_task(status="RESOLVED", resolution=_resolved_answer()),),
            review_package_id="RP-0001", projection=projection)
        assert state.state == PLACEMENT_STATE_ANSWERED_ACCEPTED
        assert state.blocks_package is False

    def test_answered_without_a_projection_is_refused_not_accepted(self):
        state = component_placement_review_state(
            (_task(status="RESOLVED", resolution=_resolved_answer()),),
            review_package_id="RP-0001")
        assert state.state == PLACEMENT_STATE_ANSWERED_REFUSED
        assert state.blocks_package is True

    def test_open_task_carrying_a_resolution_is_contradictory(self):
        with pytest.raises(ValueError, match="OPEN but carries a resolution"):
            component_placement_review_state(
                (_task(status="OPEN", resolution=_resolved_answer()),),
                review_package_id="RP-0001")

    def test_resolved_task_without_a_resolution_is_contradictory(self):
        with pytest.raises(ValueError, match="without a resolution"):
            component_placement_review_state(
                (_task(status="RESOLVED", resolution=None),),
                review_package_id="RP-0001")


# ======================================================================================
# 2. Scope collection: every included connection, fail-closed.
# ======================================================================================
def _recorded_entry(tmp_path, *, package_id, assembly_id, sha, drawing_number):
    segment = f"package-r1-i-{package_id}-placement"
    durable = durable_object_path(OWNER, PROJECT, segment)
    return {
        "artifact_kind": "REVIEWED_PLACEMENT",
        "review_package_id": package_id,
        "assembly_id": assembly_id,
        "drawing_number": drawing_number,
        "filename": f"{drawing_number}.pdf",
        "durable_path": durable,
        "durable_segment": segment,
        "sha256": sha,
        "verification_status": "VERIFIED",
        "review_revision": 1,
        "source_document_sha256": "a" * 64,
        "source_citation": "SYNTHETIC M8F recorded decision",
        "answer": _answer(),
        "reviewer": OWNER,
        "decision_id": f"{package_id}/1/PROVIDE_COMPONENT_PLACEMENTS",
        "review_evidence": "SYNTHETIC M8F recorded evidence",
    }


def _fake_resolved(*, connections, records, tasks_by_package, revision=2):
    groups = tuple(
        SimpleNamespace(review_package_id=package_id, tasks=tuple(tasks))
        for package_id, tasks in tasks_by_package.items())
    return SimpleNamespace(
        connections=tuple(connections), connection_records=tuple(records),
        revision=revision,
        exception_package=SimpleNamespace(connection_tasks=groups))


def _connection(package_id):
    return SimpleNamespace(package_id=package_id, connection_id=f"C-{package_id}")


def _record(stage=None):
    return SimpleNamespace(recorded_stage_evidence=stage)


def _pdf_bytes(path) -> bytes:
    return path.read_bytes()


def test_a_prior_verified_placement_is_collected_with_its_own_rows(
        monkeypatch, tmp_path):
    content = b"%PDF-1.4 synthetic recorded placement"
    sha = hashlib.sha256(content).hexdigest()
    local = tmp_path / "recorded.pdf"
    local.write_bytes(content)
    entry = _recorded_entry(
        tmp_path, package_id="RP-0001", assembly_id=ASSEMBLY_ID, sha=sha,
        drawing_number=f"FAB-RP-0001-{ASSEMBLY_ID}")
    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, sha))
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    resolved = _fake_resolved(
        connections=(_connection("RP-0001"),),
        records=(_record({"placement_artifact": entry}),),
        tasks_by_package={"RP-0001": [_task(
            status="RESOLVED", resolution=_resolved_answer())]})
    reviews = resolution._scope_placement_reviews(
        resolved, project_id=PROJECT, user_id=OWNER, working_root=tmp_path,
        artifact_client=None, package_id="RP-0001", scope_package_ids=("RP-0001",))
    assert len(reviews) == 1
    review = reviews[0]
    assert review["review_package_id"] == "RP-0001"
    assert review["state"] == PLACEMENT_STATE_ANSWERED_ACCEPTED
    assert review["artifact"]["artifact_sha256"] == sha
    assert review["view"].pdf_bytes == content
    assert review["rows"], "the recorded answer reproduces the placement rows"


@pytest.mark.parametrize("status,answer_resolution,code", [
    ("OPEN", None, "PLACEMENT_REVIEW_OPEN"),
    ("RESOLVED", _resolved_answer(), "PLACEMENT_ARTIFACT_MISSING"),
])
def test_a_prior_open_or_answered_but_missing_review_blocks(
        status, answer_resolution, code, tmp_path):
    resolved = _fake_resolved(
        connections=(_connection("RP-0001"),),
        records=(_record(None),),
        tasks_by_package={"RP-0001": [_task(
            status=status, resolution=answer_resolution)]})
    reviews = resolution._scope_placement_reviews(
        resolved, project_id=PROJECT, user_id=OWNER, working_root=tmp_path,
        artifact_client=None, package_id="RP-0001", scope_package_ids=("RP-0001",))
    assert len(reviews) == 1
    assert reviews[0]["artifact"] is None
    assert any(code in problem for problem in reviews[0]["problems"])


def test_two_included_connections_are_accounted_for_independently(
        monkeypatch, tmp_path):
    content = b"%PDF-1.4 synthetic recorded placement"
    sha = hashlib.sha256(content).hexdigest()
    local = tmp_path / "recorded.pdf"
    local.write_bytes(content)
    entry = _recorded_entry(
        tmp_path, package_id="RP-0001", assembly_id=ASSEMBLY_ID, sha=sha,
        drawing_number=f"FAB-RP-0001-{ASSEMBLY_ID}")
    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, sha))
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    resolved = _fake_resolved(
        connections=(_connection("RP-0001"), _connection("RP-0002")),
        records=(_record({"placement_artifact": entry}), _record(None)),
        tasks_by_package={
            "RP-0001": [_task(status="RESOLVED", resolution=_resolved_answer())],
            # The second included connection has a REQUESTED but unanswered review.
            "RP-0002": [_task(status="OPEN")],
        })
    reviews = resolution._scope_placement_reviews(
        resolved, project_id=PROJECT, user_id=OWNER, working_root=tmp_path,
        artifact_client=None, package_id="RP-0001",
        scope_package_ids=("RP-0001", "RP-0002"))
    assert [review["review_package_id"] for review in reviews] == [
        "RP-0001", "RP-0002"]
    assert reviews[0]["state"] == PLACEMENT_STATE_ANSWERED_ACCEPTED
    assert reviews[0]["artifact"]["artifact_sha256"] == sha
    assert reviews[1]["state"] == PLACEMENT_STATE_OPEN
    assert reviews[1]["artifact"] is None


def test_a_prior_connection_with_no_review_is_not_required(tmp_path):
    resolved = _fake_resolved(
        connections=(_connection("RP-0001"),),
        records=(_record(None),),
        tasks_by_package={"RP-0001": []})
    assert resolution._scope_placement_reviews(
        resolved, project_id=PROJECT, user_id=OWNER, working_root=tmp_path,
        artifact_client=None, package_id="RP-0001",
        scope_package_ids=("RP-0001",)) == ()


def test_a_tampered_recorded_artifact_blocks(monkeypatch, tmp_path):
    content = b"%PDF-1.4 tampered, not the recorded bytes"
    local = tmp_path / "tampered.pdf"
    local.write_bytes(content)
    entry = _recorded_entry(
        tmp_path, package_id="RP-0001", assembly_id=ASSEMBLY_ID, sha="b" * 64,
        drawing_number=f"FAB-RP-0001-{ASSEMBLY_ID}")
    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, entry["sha256"]))
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    resolved = _fake_resolved(
        connections=(_connection("RP-0001"),),
        records=(_record({"placement_artifact": entry}),),
        tasks_by_package={"RP-0001": [_task(
            status="RESOLVED", resolution=_resolved_answer())]})
    reviews = resolution._scope_placement_reviews(
        resolved, project_id=PROJECT, user_id=OWNER, working_root=tmp_path,
        artifact_client=None, package_id="RP-0001", scope_package_ids=("RP-0001",))
    assert reviews[0]["artifact"] is None
    assert any("PLACEMENT_ARTIFACT_UNAVAILABLE" in problem
               for problem in reviews[0]["problems"])


# ======================================================================================
# 3. Manifest can represent multiple placement reviews without misattribution.
# ======================================================================================
def _review(package_id, assembly_id, drawing_number, sha, rows):
    return {
        "review_package_id": package_id,
        "connection_id": f"C-{package_id}",
        "assembly_id": assembly_id,
        "state": PLACEMENT_STATE_ANSWERED_ACCEPTED,
        "rows": rows,
        "problems": (),
        "artifact": {
            "drawing_number": drawing_number,
            "filename": f"{drawing_number}.pdf",
            "artifact_sha256": sha,
            "verification_status": "VERIFIED",
            "review_revision": 1,
            "assembly_id": assembly_id,
        },
    }


def _view(review, sha):
    return SimpleNamespace(
        drawing_number=review["artifact"]["drawing_number"],
        filename=review["artifact"]["filename"],
        parent_assembly=review["assembly_id"],
        source_view="COMPONENT PLACEMENT",
        source_document_sha256="a" * 64,
        source_citation="SYNTHETIC M8F",
        artifact_sha256=sha,
        page_count=1,
        status="VERIFIED",
        checks=(),
        observed=(),
        artifact_kind="REVIEWED_PLACEMENT",
        review_package_id=review["review_package_id"],
        placement_state=review["state"],
    )


def test_the_manifest_attributes_each_placement_to_its_own_connection():
    from app.cad_engine.fabrication_package import (
        FabricationDrawingPackage,
        FabricationPackageSummary,
    )

    rows_a = ({"component_id": "MEMBER:M1", "occurrence": 1},)
    rows_b = ({"component_id": "MEMBER:M2", "occurrence": 1},)
    review_a = _review("RP-0001", "ASSY-A", "FAB-RP-0001-ASSY-A", "1" * 64, rows_a)
    review_b = _review("RP-0002", "ASSY-A", "FAB-RP-0002-ASSY-A", "2" * 64, rows_b)
    package = FabricationDrawingPackage(
        status=PACKAGE_STATUS_READY, reason="synthetic", project_id=PROJECT,
        source_drawing_id=None, workflow_revision=2, acceptance_status="ACCEPTED",
        caller_revision=2, items=(), manifest_path=None,
        summary=FabricationPackageSummary(
            total_accepted_connections=2, total_drawing_artifacts=0,
            verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
            package_issues=0, final_package_status=PACKAGE_STATUS_READY,
            total_views=2),
        issues=(), manifest=(),
        views=(_view(review_a, "1" * 64), _view(review_b, "2" * 64)),
        placement_reviews=(review_a, review_b),
    )
    block = dict(_manifest_projection(package))["reviewed_placement"]
    assert len(block["placements"]) == 2
    by_id = {entry["review_package_id"]: entry for entry in block["placements"]}
    assert by_id["RP-0001"]["artifact"]["artifact_sha256"] == "1" * 64
    assert by_id["RP-0002"]["artifact"]["artifact_sha256"] == "2" * 64
    assert by_id["RP-0001"]["components"] == list(rows_a)
    assert by_id["RP-0002"]["components"] == list(rows_b)


# ======================================================================================
# 4. Builder gating and identity protections.
# ======================================================================================
def _sheet(drawing_number, *, source_hash="a" * 64, parent="ASSY-A"):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer)
    c.drawString(
        72, 780,
        f"STEELSPEC FABRICATION DRAWING {drawing_number} {source_hash} "
        f"COMPONENT PLACEMENT {parent}")
    c.save()
    return buffer.getvalue()


def _package_view(drawing_number, data):
    return SimpleNamespace(
        drawing_number=drawing_number, parent_assembly="ASSY-A",
        source_view="COMPONENT PLACEMENT", source_document_sha256="a" * 64,
        source_citation="SYNTHETIC M8F", required_text=(), pdf_bytes=data,
        artifact_kind="REVIEWED_PLACEMENT", review_package_id="RP-0001",
        placement_state=PLACEMENT_STATE_ANSWERED_ACCEPTED)


def _acceptance(tmp_path):
    built = _m5a_build(tmp_path / "m5a")
    return built.acceptance


def test_a_blocking_review_prevents_a_ready_package(tmp_path):
    acceptance = _acceptance(tmp_path)
    review = _review("RP-0001", "ASSY-A", "FAB-RP-0001-ASSY-A", "1" * 64, ())
    review["state"] = PLACEMENT_STATE_OPEN
    review["artifact"] = None
    review["problems"] = ("PLACEMENT_REVIEW_OPEN",)
    package = build_fabrication_package(
        acceptance, output_dir=tmp_path / "blocked",
        placement_reviews=(review,),
        views=(_package_view("FAB-RP-0001-ASSY-A", _sheet("FAB-RP-0001-ASSY-A")),))
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert any(issue.code == "PLACEMENT_COMPLETENESS" for issue in package.issues)


def test_an_unsafe_view_drawing_number_is_refused(tmp_path):
    view = SimpleNamespace(
        drawing_number="../escape", parent_assembly="ASSY-A",
        source_view="COMPONENT PLACEMENT", source_document_sha256="a" * 64,
        source_citation="SYNTHETIC M8F", required_text=(),
        pdf_bytes=_sheet("../escape"), artifact_kind="REVIEWED_PLACEMENT",
        review_package_id="RP-0001",
        placement_state=PLACEMENT_STATE_ANSWERED_ACCEPTED)
    evaluated = _evaluate_view(view)
    assert evaluated.status == PACKAGE_VIEW_STATUS_FAILED
    assert evaluated.filename == "view.pdf"
    acceptance = _acceptance(tmp_path)
    package = build_fabrication_package(
        acceptance, output_dir=tmp_path / "unsafe", views=(view,),
        placement_reviews=(_review(
            "RP-0001", "ASSY-A", "../escape", "1" * 64, ()),))
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert not (tmp_path / "escape.pdf").exists()


class _SnapshotStore:
    """Persists/decodes the REAL snapshot rows for one project/revision chain."""

    def __init__(self):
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


def _install_replay_seams(monkeypatch, workflow0, store, artifacts):
    claim = _Claim()

    def resume(project_id, *, section_matcher=None, expected_revision=0,
               repository=None, history=None, document_id=None,
               review_instance_id=None, **kwargs):
        head = store.latest_recorded_revision(
            project_id, review_instance_id=review_instance_id)
        replayed = workflow0
        for revision in range(1, (head or 0) + 1):
            snapshot = store.load_review_snapshot(
                project_id, revision, review_instance_id=review_instance_id)
            replayed = replay_revision(replayed, snapshot=snapshot)
        return SimpleNamespace(
            workflow=replayed, head_revision=head or 0,
            source_disagreements_by_package_id={}, capture_run_ids=(),
            agreements=())

    # M8G — explicit test membership for the synthetic assembly used by this route test.
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    monkeypatch.setattr(resolution, "_review_store", lambda: store)
    monkeypatch.setattr(
        resolution, "instance_for_resolution",
        lambda *a, **k: SimpleNamespace(review_instance_id=INSTANCE))
    monkeypatch.setattr(resolution, "acquire_project_review_claim", claim.acquire)
    monkeypatch.setattr(resolution, "release_project_review_claim", claim.release)
    monkeypatch.setattr(resolution, "resume_project_workflow", resume)
    monkeypatch.setattr(
        resolution, "record_fabrication_pointer", lambda **kwargs: None)
    monkeypatch.setattr(
        resolution, "read_fabrication_pointer", lambda **kwargs: None)
    import app.cad_engine.connection_locations as locations
    import app.production_coordinate_frames as frames_module
    monkeypatch.setattr(locations, "current_frame_identity",
                        lambda project_id, *, client=None: "FRAME-M8D-SYNTHETIC")
    monkeypatch.setattr(
        frames_module, "current_frame_rows_for_project",
        lambda project_id, *, client=None: (_frame_row(),))
    real_upload = resolution.upload_verified_artifact
    real_package_upload = resolution.upload_package_drawing

    def connection_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_upload(**kwargs)

    def package_upload(**kwargs):
        kwargs["client"] = artifacts
        return real_package_upload(**kwargs)

    monkeypatch.setattr(resolution, "upload_verified_artifact", connection_upload)
    monkeypatch.setattr(resolution, "upload_package_drawing", package_upload)
    # The real download path: `_materialize_pdf` performs the digest/PDF checks.
    monkeypatch.setattr(
        "app.production_fabrication_artifact._download_object_bytes",
        lambda path, *, client, max_bytes, read_timeout, deadline:
            client.storage.from_("fabrication-drawings").download(path))
    return claim


def test_the_full_replay_to_package_path_reuses_the_recorded_sheet(
        monkeypatch, tmp_path):
    workflow0, package_id = _start_with_placements(tmp_path / "workflow")
    store = _SnapshotStore()
    store.seed(workflow0)
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    _install_replay_seams(monkeypatch, workflow0, store, artifacts)
    (tmp_path / "request-1").mkdir()
    (tmp_path / "request-2").mkdir()

    first = resolution.resolve_production_connection(
        binding=_binding(), package_id=package_id,
        request=_request(workflow0), artifact_client=artifacts,
        review_client=store, claim_client=None, pointer_client=None,
        section_matcher=_Matcher(),
        repository=store, history=None, working_dir=tmp_path / "request-1")
    assert first.review_revision == 1
    assert first.placement["artifact_sha256"] is not None

    # REAL persisted rows, decoded by the same codec production uses.
    snapshot = store.load_review_snapshot(PROJECT, 1, review_instance_id=INSTANCE)
    item = next(i for i in snapshot.items if i.review_package_id == package_id)
    entry = item.evidence[STAGE_EVIDENCE_KEY]["placement_artifact"]
    stored = storage.objects[entry["durable_path"]]
    assert hashlib.sha256(stored).hexdigest() == entry["sha256"]

    import shutil

    shutil.rmtree(tmp_path / "request-1")  # local bytes are gone

    # Request 1 also DELIVERED its package drawings. A replay at the SAME revision would
    # legitimately collide on the upsert=false package keys. Keep the durable connection
    # and placement objects, drop the revision-1 package deliveries, and prove the
    # recorded placement artifact is recovered and re-delivered.
    for path in list(storage.objects):
        if "-STEELSPEC-" in path or "-FAB-" in path:
            del storage.objects[path]

    replayed = replay_revision(workflow0, snapshot=snapshot)
    segment = connection_artifact_segment(package_id, INSTANCE, 1)
    delivery = resolution.compose_production_package(
        replayed, project_id=PROJECT, user_id=OWNER, package_id=package_id,
        review_instance_id=INSTANCE, working_root=tmp_path / "request-2",
        artifact_client=artifacts,
        connection_artifact_segment=segment,
        connection_artifact_durable_path=durable_object_path(
            OWNER, PROJECT, segment),
        pointer_recorded=True)

    assert delivery.status == PACKAGE_STATUS_READY, delivery.reason
    assert delivery.delivery_status == "COMPLETE"
    block = delivery.manifest["reviewed_placement"]
    assert block["artifact"]["artifact_sha256"] == entry["sha256"]
    assert block["placements"][0]["review_package_id"] == package_id
    delivered = next(
        artifact for artifact in delivery.artifacts
        if artifact.drawing_number == entry["drawing_number"])
    assert delivered.uploaded is True
    assert storage.objects[delivered.durable_path] == stored


def test_a_multi_connection_package_accounts_for_every_placement_bearing_connection(
        tmp_path):
    acceptance = _acceptance(tmp_path)
    drawing_a = "FAB-RP-0001-ASSY-A"
    drawing_b = "FAB-RP-0002-ASSY-B"
    data_a = _sheet(drawing_a, source_hash="a" * 64, parent="ASSY-A")
    data_b = _sheet(drawing_b, source_hash="b" * 64, parent="ASSY-B")
    review_a = _review("RP-0001", "ASSY-A", drawing_a,
                       hashlib.sha256(data_a).hexdigest(), ())
    review_b = _review("RP-0002", "ASSY-B", drawing_b,
                       hashlib.sha256(data_b).hexdigest(), ())
    view_a = _package_view(drawing_a, data_a)
    view_b = _package_view(drawing_b, data_b)
    view_b.review_package_id = "RP-0002"
    view_b.parent_assembly = "ASSY-B"
    view_b.source_document_sha256 = "b" * 64

    package = build_fabrication_package(
        acceptance, output_dir=tmp_path / "two",
        views=(view_a, view_b), placement_reviews=(review_a, review_b))
    assert package.status == PACKAGE_STATUS_READY, package.reason
    block = dict(package.manifest)["reviewed_placement"]
    assert {entry["review_package_id"] for entry in block["placements"]} == {
        "RP-0001", "RP-0002"}
    for drawing in (drawing_a, drawing_b):
        assert (tmp_path / "two" / "drawings" / f"{drawing}.pdf").exists()

    # One blocking review among the two blocks the WHOLE package.
    blocked = dict(review_b)
    blocked["state"] = PLACEMENT_STATE_OPEN
    blocked["artifact"] = None
    blocked["problems"] = ("PLACEMENT_REVIEW_OPEN",)
    package = build_fabrication_package(
        acceptance, output_dir=tmp_path / "two-blocked",
        views=(view_a, view_b), placement_reviews=(review_a, blocked))
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert any("RP-0002" in issue.detail for issue in package.issues
               if issue.code == "PLACEMENT_COMPLETENESS")
    assert not (tmp_path / "two-blocked" / "drawings").exists()


def test_a_view_colliding_with_an_item_identity_blocks_the_package(tmp_path):
    acceptance = _acceptance(tmp_path)
    # The M5A acceptance's first item is STEELSPEC-001.
    colliding = _sheet("STEELSPEC-001")
    package = build_fabrication_package(
        acceptance, output_dir=tmp_path / "collision",
        views=(_package_view("STEELSPEC-001", colliding),))
    assert package.status == PACKAGE_STATUS_BLOCKED
    assert any(issue.code == CHECK_NO_DUPLICATE_IDENTITY
               for issue in package.issues)
    assert not (tmp_path / "collision" / "drawings").exists()
