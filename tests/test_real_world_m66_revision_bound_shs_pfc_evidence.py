"""M66 — REVISION-BOUND SHS/PFC EVIDENCE RECONSTRUCTION.

WHAT THIS PROVES
================
The existing M51A/M65 read path can now reconstruct a recorded ``SHS_PFC_TEE`` evidence row
WITHOUT the caller supplying geometry context: the production composition reads the project's
member rows, reviewed section identities and placements, and binds them to the evidence's own
review revision through the revision's recorded ``evidence_identity`` (J21's digest over the
persisted ``steel_members`` and ``connections`` rows).

  * ``T_JOINT_90`` never asks for context and is unchanged.
  * ``SHS_PFC_TEE`` succeeds only when the current member rows are exactly those the revision
    fingerprinted, the reviewed decisions were in force at that revision, and the rebuilt
    geometry/drawing match the recorded evidence.
  * A changed fingerprint, a missing row, a post-revision decision, an unresolved section, a
    changed length/placement, a changed answer, altered bytes or a changed verifier all fail
    closed with a named refusal.
  * The metadata and artifact readers call the SAME reconstruction composition.

All fixtures are synthetic and isolated. No live database, migration, catalogue or evidence
row is contacted, and the M65 migration remains unapplied.
"""
from __future__ import annotations

import dataclasses
import hashlib

import pytest

from app.cad_engine.connection_review_snapshot import (
    ReviewSnapshot,
    ReviewSnapshotItem,
    evidence_identity,
)
from app.cad_engine.welded_review_evidence import (
    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE,
    WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WeldedReviewEvidence,
    WeldedReviewEvidenceRefused,
)
from app.cad_engine.welded_shs_pfc import JOINT_SHS_PFC_TEE
from app.engineering_data import welded_review_evidence_repository as repo
from app.engineering_data.welded_review_evidence_repository import (
    StoredWeldedReviewEvidence,
)
from app.production_review.welded_member_context import (
    WELDED_MEMBER_CONTEXT_STALE,
    WELDED_MEMBER_CONTEXT_UNAVAILABLE,
    RevisionBoundMemberContext,
    WeldedMemberContextRefused,
    revision_bound_member_context,
)
from app.production_welded_evidence import (
    read_welded_review_evidence,
    read_welded_review_evidence_artifact,
)
from tests.test_real_world_m51a_welded_review_evidence import (
    INSTANCE_ID as T_INSTANCE,
    OWNER as T_OWNER,
    PACKAGE_ID as T_PACKAGE,
    PROJECT as T_PROJECT,
    _evidence as _t_joint_evidence,
    _snapshot as _t_joint_snapshot,
)
from tests.test_real_world_m64_welded_shs_pfc import (
    MATCHER,
    PFC_ROW,
    SHS_ROW,
    _mapping as _shs_mapping,
)
from tests.test_real_world_m65_topology_aware_welded_evidence import (
    S_INSTANCE,
    S_PROJECT,
    S_REVIEWER,
    _shs_evidence,
)

SHS_MARK = SHS_ROW["mark"]
PFC_MARK = PFC_ROW["mark"]
PACKAGE_ID = "RP-0001"
REVISION = 1
FRAME_ID = "frame-0001"

READ_METHODS = (
    "member_rows_for_project",
    "connection_rows_for_project",
    "member_geometry_rows_for_project",
    "member_section_decisions_for_project",
    "member_position_decisions_for_project",
    "current_project_coordinate_frame",
)


def _fingerprint_row(row, row_id):
    """The J21 evidence-identity row: exactly the five columns the digest covers."""
    return {
        "id": row_id,
        "mark": row["mark"],
        "section_name": row.get("section_name"),
        "review_status": row.get("review_status"),
        "total_weight_kg": None,
    }


def _geometry_row(row, row_id):
    return {"id": row_id, **row}


def _position(mark, x_mm, *, revision=REVISION, frame_id=FRAME_ID):
    return {
        "id": f"position-{mark}",
        "member_mark": mark,
        "decision_state": "SUPPLIED",
        "rationale": "synthetic M66 placement fixture",
        "review_revision": revision,
        "reviewer": S_REVIEWER,
        "x_mm": x_mm,
        "y_mm": 0.0,
        "z_mm": 0.0,
        "rotation_x_deg": 0.0,
        "rotation_y_deg": 0.0,
        "rotation_z_deg": 0.0,
        "frame_id": frame_id,
    }


class _Store:
    """An isolated read-only project store, recording every method called."""

    def __init__(
        self,
        *,
        fingerprint=None,
        geometry=None,
        positions=None,
        frame=None,
        section_rows=(),
        fingerprint_error=None,
        geometry_error=None,
    ):
        self.fingerprint = (
            list(fingerprint) if fingerprint is not None
            else [
                _fingerprint_row(SHS_ROW, "row-shs"),
                _fingerprint_row(PFC_ROW, "row-pfc"),
            ]
        )
        self.geometry = (
            list(geometry) if geometry is not None
            else [
                _geometry_row(SHS_ROW, "row-shs"),
                _geometry_row(PFC_ROW, "row-pfc"),
            ]
        )
        self.positions = (
            list(positions) if positions is not None
            else [_position(SHS_MARK, 0.0), _position(PFC_MARK, 100.0)]
        )
        self.frame = frame if frame is not None else {"id": FRAME_ID}
        self.section_rows = list(section_rows)
        self.fingerprint_error = fingerprint_error
        self.geometry_error = geometry_error
        self.calls: list[str] = []

    def member_rows_for_project(self, project_id):
        self.calls.append("member_rows_for_project")
        if self.fingerprint_error is not None:
            raise self.fingerprint_error
        return list(self.fingerprint)

    def connection_rows_for_project(self, project_id):
        self.calls.append("connection_rows_for_project")
        return []

    def member_geometry_rows_for_project(self, project_id):
        self.calls.append("member_geometry_rows_for_project")
        if self.geometry_error is not None:
            raise self.geometry_error
        return list(self.geometry)

    def member_section_decisions_for_project(self, project_id, *, review_revision=None):
        self.calls.append("member_section_decisions_for_project")
        return list(self.section_rows)

    def member_position_decisions_for_project(self, project_id, *, review_revision=None):
        self.calls.append("member_position_decisions_for_project")
        return list(self.positions)

    def current_project_coordinate_frame(self, project_id):
        self.calls.append("current_project_coordinate_frame")
        return dict(self.frame) if self.frame is not None else None


def _snapshot(store, *, answer=None, revision=REVISION, project=S_PROJECT):
    identity = evidence_identity({
        "steel_members": tuple(store.member_rows_for_project(project)),
        "connections": (),
    })
    item = ReviewSnapshotItem(
        review_package_id=PACKAGE_ID,
        connection_id=None,
        decision="REVIEW",
        output_status="GENERATED",
        verification_status="VERIFIED",
        last_processed_revision=revision,
        blocker_codes=(),
        warning_codes=(),
        ai_readings={},
        evidence={},
        provenance={},
        tasks=(
            {
                "answer_type": "WELDED_JOINT_VALUE",
                "resolution": {"answer": answer if answer is not None else _shs_mapping()},
            },
        ),
        generated_files=(),
    )
    return ReviewSnapshot(
        project_id=project,
        review_revision=revision,
        project_status="REVIEW",
        evidence_identity=identity,
        evidence_run_ids=(),
        items=(item,),
    )


def _wire(monkeypatch, evidence, snapshot):
    monkeypatch.setattr(
        repo,
        "load_welded_review_evidence",
        lambda *args, **kwargs: StoredWeldedReviewEvidence(
            evidence=evidence, project_owner_id=None),
    )
    monkeypatch.setattr(
        repo.review_store,
        "load_review_snapshot",
        lambda *args, **kwargs: snapshot,
    )


def _resolver(store, matcher=MATCHER):
    """The same mapping the production resolver performs: context codes -> welded codes."""
    def resolve(*, project_id, review_revision, review_instance_id, snapshot):
        try:
            return revision_bound_member_context(
                project_id=project_id,
                review_revision=review_revision,
                snapshot=snapshot,
                section_matcher=matcher,
                store=store,
            )
        except WeldedMemberContextRefused as refused:
            code = (
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE
                if refused.code == WELDED_MEMBER_CONTEXT_STALE
                else WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE
            )
            raise WeldedReviewEvidenceRefused(code, refused.detail) from refused
    return resolve


def _reconstruct_shs(
    monkeypatch,
    tmp_path,
    *,
    store=None,
    evidence=None,
    snapshot=None,
    revision=REVISION,
    resolver=None,
):
    if evidence is None:
        evidence, _dispatch = _shs_evidence(tmp_path)
    store = store if store is not None else _Store()
    snapshot = snapshot if snapshot is not None else _snapshot(store)
    _wire(monkeypatch, evidence, snapshot)
    return repo.reconstruct_project_welded_evidence(
        S_PROJECT,
        revision,
        PACKAGE_ID,
        expected_reviewer_id=S_REVIEWER,
        member_context_resolver=(
            resolver if resolver is not None else _resolver(store)),
    ), evidence


# ======================================================================================
# 1. The revision-bound context itself.
# ======================================================================================
def test_the_context_binds_the_fingerprinted_rows_and_reviewed_placements():
    store = _Store()
    snapshot = _snapshot(store)
    context = revision_bound_member_context(
        project_id=S_PROJECT,
        review_revision=REVISION,
        snapshot=snapshot,
        section_matcher=MATCHER,
        store=store,
    )
    assert isinstance(context, RevisionBoundMemberContext)
    assert context.evidence_digest == snapshot.evidence_identity["evidence_digest"]
    assert set(context.member_rows) == {SHS_MARK, PFC_MARK}
    assert context.member_rows[SHS_MARK]["length_mm"] == SHS_ROW["length_mm"]
    assert context.member_rows[PFC_MARK]["section_name"] == PFC_ROW["section_name"]
    assert context.member_placements[SHS_MARK].x == 0.0
    assert context.member_placements[PFC_MARK].x == 100.0
    assert context.section_matcher is MATCHER
    assert set(store.calls) <= set(READ_METHODS)
    assert "member_geometry_rows_for_project" in store.calls


def test_a_changed_fingerprint_is_stale():
    store = _Store()
    snapshot = _snapshot(store)
    store.fingerprint[0] = dict(store.fingerprint[0], section_name="DIFFERENT-SECTION")
    with pytest.raises(WeldedMemberContextRefused) as refused:
        revision_bound_member_context(
            project_id=S_PROJECT, review_revision=REVISION, snapshot=snapshot,
            section_matcher=MATCHER, store=store)
    assert refused.value.code == WELDED_MEMBER_CONTEXT_STALE


def test_a_missing_geometry_row_is_stale():
    store = _Store(geometry=[_geometry_row(SHS_ROW, "row-shs")])
    snapshot = _snapshot(store)
    with pytest.raises(WeldedMemberContextRefused) as refused:
        revision_bound_member_context(
            project_id=S_PROJECT, review_revision=REVISION, snapshot=snapshot,
            section_matcher=MATCHER, store=store)
    assert refused.value.code == WELDED_MEMBER_CONTEXT_STALE


def test_a_decision_recorded_after_the_revision_is_not_applied():
    store = _Store(positions=[_position(SHS_MARK, 0.0), _position(PFC_MARK, 100.0, revision=2)])
    snapshot = _snapshot(store)
    context = revision_bound_member_context(
        project_id=S_PROJECT, review_revision=REVISION, snapshot=snapshot,
        section_matcher=MATCHER, store=store)
    assert SHS_MARK in context.member_placements
    assert PFC_MARK not in context.member_placements


def test_a_missing_section_matcher_is_unavailable():
    store = _Store()
    with pytest.raises(WeldedMemberContextRefused) as refused:
        revision_bound_member_context(
            project_id=S_PROJECT, review_revision=REVISION, snapshot=_snapshot(store),
            section_matcher=None, store=store)
    assert refused.value.code == WELDED_MEMBER_CONTEXT_UNAVAILABLE


# ======================================================================================
# 2. T_JOINT_90 is unchanged and never asks for context.
# ======================================================================================
def test_t_joint_90_never_invokes_the_context_resolver(monkeypatch, tmp_path):
    evidence, resolved, _record = _t_joint_evidence(tmp_path)
    snapshot = _t_joint_snapshot(resolved)
    _wire(monkeypatch, evidence, snapshot)
    calls = []

    def must_not_be_called(**kwargs):
        calls.append(kwargs)
        raise AssertionError("the member-context resolver was called for T_JOINT_90")

    reconstructed = repo.reconstruct_project_welded_evidence(
        T_PROJECT, 1, T_PACKAGE,
        expected_reviewer_id=T_OWNER,
        member_context_resolver=must_not_be_called,
    )
    assert calls == []
    assert reconstructed.evidence.topology == "T_JOINT_90"
    assert reconstructed.drawing_verification.verified is True


# ======================================================================================
# 3. SHS_PFC_TEE reconstruction through the revision-bound context.
# ======================================================================================
def test_shs_pfc_reconstruction_succeeds_with_revision_bound_context(monkeypatch, tmp_path):
    reconstructed, evidence = _reconstruct_shs(monkeypatch, tmp_path)
    assert reconstructed.evidence.topology == JOINT_SHS_PFC_TEE
    assert reconstructed.evidence.artifact_sha256 == evidence.artifact_sha256
    assert reconstructed.geometry.weld_volume_mm3 == pytest.approx(18000.0)
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.drawing_checks == evidence.verification_checks["drawing"]


def test_shs_pfc_without_a_resolver_refuses_member_context(monkeypatch, tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    store = _Store()
    _wire(monkeypatch, evidence, _snapshot(store))
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        repo.reconstruct_project_welded_evidence(
            S_PROJECT, REVISION, PACKAGE_ID,
            expected_reviewer_id=S_REVIEWER,
            member_context_resolver=None,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT


def test_a_missing_member_row_refuses_stale(monkeypatch, tmp_path):
    store = _Store(geometry=[_geometry_row(SHS_ROW, "row-shs")])
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, store=store)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE


def test_an_unresolved_section_identity_refuses_member_context(monkeypatch, tmp_path):
    unresolved = dict(PFC_ROW, section_name=None)
    store = _Store(
        fingerprint=[
            _fingerprint_row(SHS_ROW, "row-shs"),
            _fingerprint_row(unresolved, "row-pfc"),
        ],
        geometry=[
            _geometry_row(SHS_ROW, "row-shs"),
            _geometry_row(unresolved, "row-pfc"),
        ],
    )
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, store=store)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT


def test_a_changed_revision_refuses_before_any_reconstruction(monkeypatch, tmp_path):
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, revision=2)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH


# ======================================================================================
# 4. Context/answer/byte/verifier changes fail closed.
# ======================================================================================
def test_a_changed_member_length_is_caught_by_the_geometry_manifest(monkeypatch, tmp_path):
    short = dict(SHS_ROW, length_mm=900)
    store = _Store(geometry=[
        _geometry_row(short, "row-shs"),
        _geometry_row(PFC_ROW, "row-pfc"),
    ])
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, store=store)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH


def test_a_mismatched_placement_is_refused(monkeypatch, tmp_path):
    store = _Store(positions=[_position(SHS_MARK, 10.0), _position(PFC_MARK, 100.0)])
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, store=store)
    # The weld manifest can still match while the actual member solids moved; in that case
    # the topology's PDF verifier is the check that catches it. Both are fail-closed.
    assert refused.value.code in {
        WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
        WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    }


def test_a_changed_reviewed_answer_is_refused(monkeypatch, tmp_path):
    store = _Store()
    snapshot = _snapshot(store, answer=_shs_mapping(weld_size_mm=8.0))
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, store=store, snapshot=snapshot)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


def test_altered_pdf_bytes_are_refused(monkeypatch, tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, evidence=tampered)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH


def test_a_changed_verifier_version_is_refused(monkeypatch, tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    tampered = dataclasses.replace(evidence, verifier_version="some-other-verifier")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(monkeypatch, tmp_path, evidence=tampered)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED


# ======================================================================================
# 5. The production resolver maps context failures to the welded refusal vocabulary.
# ======================================================================================
def test_the_production_resolver_maps_stale_context(monkeypatch):
    import app.production_welded_evidence as surface
    import app.production_review.welded_member_context as context_module

    monkeypatch.setattr(surface, "_section_matcher_for_welded_evidence", lambda: MATCHER)

    def stale(**kwargs):
        raise WeldedMemberContextRefused(WELDED_MEMBER_CONTEXT_STALE, "stale")

    monkeypatch.setattr(context_module, "revision_bound_member_context", stale)
    resolver = surface._production_member_context_resolver()
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        resolver(project_id=S_PROJECT, review_revision=REVISION,
                 review_instance_id=S_INSTANCE, snapshot=object())
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE


def test_the_production_resolver_delegates_to_the_revision_bound_context(monkeypatch):
    import app.production_welded_evidence as surface
    import app.production_review.welded_member_context as context_module

    seen = {}
    marker = object()

    def captured(**kwargs):
        seen.update(kwargs)
        return "the-bound-context"

    monkeypatch.setattr(context_module, "revision_bound_member_context", captured)
    monkeypatch.setattr(surface, "_section_matcher_for_welded_evidence", lambda: MATCHER)
    resolver = surface._production_member_context_resolver()
    result = resolver(
        project_id=S_PROJECT,
        review_revision=REVISION,
        review_instance_id=S_INSTANCE,
        snapshot=marker,
    )
    assert result == "the-bound-context"
    assert seen["project_id"] == S_PROJECT
    assert seen["review_revision"] == REVISION
    assert seen["snapshot"] is marker
    assert seen["section_matcher"] is MATCHER


def test_a_matcher_that_cannot_be_built_is_unavailable(monkeypatch):
    import app.production_welded_evidence as surface

    def broken():
        raise RuntimeError("catalogue unavailable")

    monkeypatch.setattr(surface, "_section_matcher_for_welded_evidence", broken)
    resolver = surface._production_member_context_resolver()
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        resolver(project_id=S_PROJECT, review_revision=REVISION,
                 review_instance_id=S_INSTANCE, snapshot=object())
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE


# ======================================================================================
# 6. Metadata and artifact readers use ONE reconstruction composition.
# ======================================================================================
def test_both_readers_use_the_same_reconstruction_and_verification_path(
    monkeypatch, tmp_path,
):
    reconstructed, evidence = _reconstruct_shs(monkeypatch, tmp_path)
    calls = []

    def one_reconstruction(*args, **kwargs):
        calls.append((args, kwargs))
        return reconstructed

    monkeypatch.setattr(
        repo, "reconstruct_project_welded_evidence", one_reconstruction)
    resolver = _resolver(_Store())

    metadata = read_welded_review_evidence(
        S_PROJECT, REVISION, PACKAGE_ID, S_REVIEWER,
        member_context_resolver=resolver)
    artifact = read_welded_review_evidence_artifact(
        S_PROJECT, REVISION, PACKAGE_ID, S_REVIEWER,
        member_context_resolver=resolver)

    assert len(calls) == 2
    for _args, kwargs in calls:
        assert kwargs["member_context_resolver"] is resolver
        assert kwargs["expected_reviewer_id"] == S_REVIEWER
    assert metadata.status_code == 200
    assert metadata.response["artifact"]["sha256"] == evidence.artifact_sha256
    assert artifact.status_code == 200
    assert artifact.content == evidence.artifact_bytes
    assert hashlib.sha256(artifact.content).hexdigest() == evidence.artifact_sha256
    assert artifact.filename == (
        f"welded-review-evidence-{PACKAGE_ID}-rev{REVISION}.pdf")
    assert metadata.response["topology"] == JOINT_SHS_PFC_TEE


def test_both_readers_surface_the_same_refusal(monkeypatch, tmp_path):
    _, _evidence = _reconstruct_shs(monkeypatch, tmp_path)

    def refuses(*args, **kwargs):
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE,
            "the member rows no longer match the recorded revision",
        )

    monkeypatch.setattr(repo, "reconstruct_project_welded_evidence", refuses)
    resolver = _resolver(_Store())

    metadata = read_welded_review_evidence(
        S_PROJECT, REVISION, PACKAGE_ID, S_REVIEWER,
        member_context_resolver=resolver)
    artifact = read_welded_review_evidence_artifact(
        S_PROJECT, REVISION, PACKAGE_ID, S_REVIEWER,
        member_context_resolver=resolver)

    assert metadata.status_code == artifact.status_code == 409
    assert metadata.refusal == artifact.refusal == \
        WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE
    assert metadata.response is None
    assert artifact.content is None


def test_neither_reader_names_a_writer_claim_pointer_or_acceptance():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for relative in (
        "app/production_welded_evidence.py",
        "app/production_review/welded_member_context.py",
    ):
        source = (root / relative).read_text()
        for forbidden in (
            "persist_review_snapshot",
            "record_connection_review_snapshot",
            "acquire_project_review_claim",
            "fab_drawings_pdf_path",
            "insert(",
            "upsert(",
            "update(",
        ):
            assert forbidden not in source, (relative, forbidden)
