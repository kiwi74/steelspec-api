"""M65 — TOPOLOGY-AWARE WELDED REVIEW EVIDENCE.

WHAT THIS PROVES
================
The existing M51A welded-evidence lifecycle now represents BOTH implemented welded
topologies with a typed dispatch:

  * T_JOINT_90 keeps its M48 specification/geometry/verifier and its existing behaviour;
  * SHS_PFC_TEE uses its own pure specification, actual section/weld builder and drawing
    verifier;
  * reconstruction selects the recorded topology's builder and verifier, rechecks the bytes,
    the persisted answer, the geometry and the drawing, and fails closed on an unknown or
    mismatched topology, changed bytes, spec drift, stale revision or missing member context.

The database topology CHECK and writer are widened only by the PREPARED M65 migration; it is
not applied and no live DB is contacted here.

No real A006 or Sarsfield decision is created.
"""
from __future__ import annotations

import dataclasses
import hashlib
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine.automation_pipeline import PIPELINE_STAGE_CONNECTION_TYPE
from app.cad_engine.connection_review_package import (
    ConnectionReviewSupplement,
    ai_connection_to_extraction,
    create_review_package,
)
from app.cad_engine.exception_resolution import TASK_PROVIDE_WELDED_JOINT, HumanResolution
from app.cad_engine.placement import MemberPlacement
from app.cad_engine.production_welded_dispatch import dispatch_supported_welded_connection
from app.cad_engine.project_workflow import resolve_project_connection
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    REVIEW_STATUS_APPROVED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.welded_connection import (
    JOINT_T_JOINT_90,
    WELDED_GEOMETRY_GENERATOR_VERSION,
    WeldedConnectionGeometry,
    WeldedJointSpecification,
)
from app.cad_engine.welded_review_evidence import (
    SUPPORTED_EVIDENCE_TOPOLOGIES,
    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
    WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
    WELDED_EVIDENCE_REFUSED_VERSION_MISSING,
    WeldedReviewEvidence,
    WeldedReviewEvidenceRefused,
    build_welded_review_evidence,
    canonical_reviewed_fields,
    reconstruct_welded_review_evidence,
)
from app.cad_engine.welded_shs_pfc import (
    JOINT_SHS_PFC_TEE,
    WELDED_SHS_PFC_GEOMETRY_VERSION,
    WeldedShsPfcGeometry,
    WeldedShsPfcSpecification,
)
from app.drawing_generator.welded_shs_pfc_drawing import (
    WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION,
)
from app.engineering_data.welded_review_evidence_repository import (
    load_welded_review_evidence,
    persist_review_snapshot_with_welded_evidence,
)
from tests.test_real_world_m51a_welded_review_evidence import (
    MIGRATION as M51A_MIGRATION,
    _evidence as _t_joint_evidence,
    _read_row,
)
from tests.test_real_world_m49_reviewed_welded_integration import _mapping as _t_joint_mapping
from tests.test_real_world_m50_production_welded_routing import (
    INSTANCE_ID as T_INSTANCE_ID,
    OWNER as T_REVIEWER_ID,
    PACKAGE_ID as T_PACKAGE_ID,
    PROJECT as T_PROJECT_ID,
)
from tests.test_real_world_m64_welded_shs_pfc import (
    MATCHER,
    PFC_ROW,
    SHS_ROW,
    _mapping as _shs_mapping,
)

REPO = Path(__file__).resolve().parent.parent
M65_MIGRATION = REPO / "supabase" / "migrations" / (
    "20261022000000_m65_welded_evidence_topology.sql")

S_PROJECT = "11111111-aaaa-4bbb-8ccc-dddddddddddd"
S_INSTANCE = "22222222-bbbb-4ccc-8ddd-eeeeeeeeeeee"
S_REVIEWER = "33333333-cccc-4ddd-8eee-ffffffffffff"


def _shs_dispatch(tmp_path):
    extraction = ai_connection_to_extraction({
        "connects_members": ["SHS-1", "PFC-1"],
        "connection_type": "SHS to PFC",
        "bolts": [],
        "plates": [],
        "welds": [],
        "confidence": 60,
    })
    package = create_review_package(
        extraction,
        ConnectionReviewSupplement(
            connection_type=CONNECTION_TYPE_WELDED,
            connected_member_marks=["SHS-1", "PFC-1"],
            review_status=REVIEW_STATUS_APPROVED,
            welded_joint=_shs_mapping(),
        ),
        known_member_marks=("SHS-1", "PFC-1"),
    )
    specification = ReviewedConnectionSpecification(
        connection_id="CONN-SHS-PFC-1",
        review_status=REVIEW_STATUS_APPROVED,
        connected_member_marks=["SHS-1", "PFC-1"],
        connection_type=CONNECTION_TYPE_WELDED,
    )
    return dispatch_supported_welded_connection(
        package,
        package_id="RP-0001",
        specification=specification,
        reviewer=S_REVIEWER,
        review_revision=1,
        evidence="synthetic M65 evidence",
        output_dir=tmp_path,
        generic_failure_stage=PIPELINE_STAGE_CONNECTION_TYPE,
        member_rows={"SHS-1": SHS_ROW, "PFC-1": PFC_ROW},
        member_placements={
            "SHS-1": MemberPlacement(), "PFC-1": MemberPlacement(x=100.0)},
        section_matcher=MATCHER,
    )


def _shs_evidence(tmp_path):
    dispatch = _shs_dispatch(tmp_path)
    assert dispatch.dispatched and dispatch.verified
    evidence = build_welded_review_evidence(
        project_id=S_PROJECT,
        review_revision=1,
        review_package_id="RP-0001",
        review_instance_id=S_INSTANCE,
        reviewer_id=S_REVIEWER,
        dispatch=dispatch,
    )
    return evidence, dispatch


def _reconstruct_shs(evidence, **overrides):
    kwargs = dict(
        persisted_answer=_shs_mapping(),
        expected_project_id=S_PROJECT,
        expected_review_revision=1,
        expected_review_package_id="RP-0001",
        expected_review_instance_id=S_INSTANCE,
        expected_reviewer_id=S_REVIEWER,
        member_rows={"SHS-1": SHS_ROW, "PFC-1": PFC_ROW},
        member_placements={
            "SHS-1": MemberPlacement(), "PFC-1": MemberPlacement(x=100.0)},
        section_matcher=MATCHER,
    )
    kwargs.update(overrides)
    return reconstruct_welded_review_evidence(evidence, **kwargs)


# ======================================================================================
# 1. T_JOINT_90 is unchanged.
# ======================================================================================
def test_t_joint_evidence_round_trips_unchanged(tmp_path):
    evidence, _resolved, _record = _t_joint_evidence(tmp_path)
    assert evidence.topology == JOINT_T_JOINT_90
    assert evidence.generator_version == WELDED_GEOMETRY_GENERATOR_VERSION

    reconstructed = reconstruct_welded_review_evidence(
        evidence,
        persisted_answer=_t_joint_mapping(),
        expected_project_id=T_PROJECT_ID,
        expected_review_revision=1,
        expected_review_package_id=T_PACKAGE_ID,
        expected_review_instance_id=T_INSTANCE_ID,
        expected_reviewer_id=T_REVIEWER_ID,
    )
    assert isinstance(reconstructed.specification, WeldedJointSpecification)
    assert isinstance(reconstructed.geometry, WeldedConnectionGeometry)
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.geometry_checks == evidence.verification_checks["geometry"]


# ======================================================================================
# 2. SHS_PFC_TEE evidence construction and reconstruction.
# ======================================================================================
def test_shs_pfc_evidence_round_trips(tmp_path):
    evidence, dispatch = _shs_evidence(tmp_path)
    assert evidence.topology == JOINT_SHS_PFC_TEE
    assert evidence.generator_version == WELDED_SHS_PFC_GEOMETRY_VERSION
    assert evidence.verifier_version == WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION
    assert evidence.welded_specification["joint_type"] == JOINT_SHS_PFC_TEE
    assert evidence.welded_specification["shs_member_mark"] == "SHS-1"
    assert evidence.welded_specification["pfc_member_mark"] == "PFC-1"
    assert evidence.geometry["weld_volume_mm3"] == pytest.approx(18000.0)
    assert evidence.verification_checks["drawing"]

    reconstructed = _reconstruct_shs(evidence)
    assert isinstance(reconstructed.specification, WeldedShsPfcSpecification)
    assert isinstance(reconstructed.geometry, WeldedShsPfcGeometry)
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.geometry_checks == evidence.verification_checks["geometry"]
    assert reconstructed.drawing_checks == evidence.verification_checks["drawing"]

    payload = evidence.to_rpc_payload()
    assert payload["topology"] == JOINT_SHS_PFC_TEE
    restored = WeldedReviewEvidence.from_read_row(_read_row(evidence))
    assert restored.topology == JOINT_SHS_PFC_TEE
    assert restored.welded_specification == evidence.welded_specification


def test_each_topology_uses_its_own_builder_and_verifier(tmp_path, monkeypatch):
    from app.cad_engine import welded_review_evidence as module

    calls: list[str] = []
    real_build = module.build_welded_shs_pfc_connection
    real_verify = module.verify_welded_shs_pfc_drawing

    def build_spy(*args, **kwargs):
        calls.append("shs-build")
        return real_build(*args, **kwargs)

    def verify_spy(*args, **kwargs):
        calls.append("shs-verify")
        return real_verify(*args, **kwargs)

    monkeypatch.setattr(module, "build_welded_shs_pfc_connection", build_spy)
    monkeypatch.setattr(module, "verify_welded_shs_pfc_drawing", verify_spy)
    evidence, _dispatch = _shs_evidence(tmp_path)
    _reconstruct_shs(evidence)
    assert calls == ["shs-build", "shs-verify"]

    t_root = tmp_path / "t"
    t_root.mkdir()
    evidence_t, _resolved, _record = _t_joint_evidence(t_root)
    t_calls: list[str] = []
    real_t_build = module.build_welded_t_joint
    real_t_verify = module.verify_welded_connection_drawing
    monkeypatch.setattr(
        module, "build_welded_t_joint",
        lambda *a, **k: (t_calls.append("t-build"), real_t_build(*a, **k))[1])
    monkeypatch.setattr(
        module, "verify_welded_connection_drawing",
        lambda *a, **k: (t_calls.append("t-verify"), real_t_verify(*a, **k))[1])
    reconstruct_welded_review_evidence(
        evidence_t, persisted_answer=_t_joint_mapping(),
        expected_project_id=T_PROJECT_ID, expected_review_revision=1,
        expected_review_package_id=T_PACKAGE_ID,
        expected_review_instance_id=T_INSTANCE_ID,
        expected_reviewer_id=T_REVIEWER_ID,
    )
    assert t_calls == ["t-build", "t-verify"]


# ======================================================================================
# 3. Unknown / mismatched topology and stale/member-context refusals.
# ======================================================================================
def test_unknown_topology_is_refused(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    broken = dataclasses.replace(evidence, topology="SOME_OTHER_TEE")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(broken)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY
    assert set(SUPPORTED_EVIDENCE_TOPOLOGIES) == {
        JOINT_T_JOINT_90, JOINT_SHS_PFC_TEE}


def _build(dispatch, **overrides):
    kwargs = dict(
        project_id=S_PROJECT,
        review_revision=1,
        review_package_id="RP-0001",
        review_instance_id=S_INSTANCE,
        reviewer_id=S_REVIEWER,
        dispatch=dispatch,
    )
    kwargs.update(overrides)
    return build_welded_review_evidence(**kwargs)


def test_build_refuses_a_topology_that_disagrees_with_its_outcome(tmp_path):
    shs_root = tmp_path / "shs"
    shs_root.mkdir()
    shs = _shs_dispatch(shs_root)
    shs_marked_as_t = dataclasses.replace(shs, topology=JOINT_T_JOINT_90)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _build(shs_marked_as_t)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY

    t_root = tmp_path / "t"
    t_root.mkdir()
    _evidence_t, _resolved, record_t = _t_joint_evidence(t_root)
    t_marked_as_shs = dataclasses.replace(
        record_t.welded_dispatch, topology=JOINT_SHS_PFC_TEE)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _build(t_marked_as_shs)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY


def test_build_refuses_an_unknown_topology(tmp_path):
    shs = _shs_dispatch(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _build(dataclasses.replace(shs, topology="SOME_OTHER_TEE"))
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY


def test_build_refuses_an_outcome_from_another_verifier(tmp_path):
    shs = _shs_dispatch(tmp_path)
    tampered = dataclasses.replace(
        shs, outcome=dataclasses.replace(
            shs.outcome, verifier_version="some-other-verifier"))
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _build(tampered)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_VERSION_MISSING


def test_a_mismatched_specification_schema_is_refused(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    spec = dict(evidence.welded_specification, joint_type=JOINT_T_JOINT_90)
    broken = dataclasses.replace(evidence, welded_specification=spec)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(broken)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


def test_spec_drift_is_refused(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    spec = dict(evidence.welded_specification, weld_size_mm=8.0)
    broken = dataclasses.replace(evidence, welded_specification=spec)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(broken)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


def test_changed_bytes_and_stale_revision_are_refused(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(tampered)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(evidence, expected_review_revision=2)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH


def test_missing_member_context_is_refused_for_shs_pfc(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(evidence, member_rows=None)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT


def test_a_changed_verifier_identifier_is_refused(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    broken = dataclasses.replace(evidence, verifier_version="other-verifier")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(broken)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED


# ======================================================================================
# 4. Prepared migration is structurally correct and safe.
# ======================================================================================
def test_the_m65_migration_widens_only_the_topology_vocabulary():
    source = M65_MIGRATION.read_text()
    assert "PREPARED FOR REVIEW ONLY" in source
    assert "check (topology in ('T_JOINT_90', 'SHS_PFC_TEE'))" in source
    assert "(v_evidence->>'topology') not in ('T_JOINT_90', 'SHS_PFC_TEE')" in source
    assert "create or replace function public.record_connection_review_snapshot_with_welded_evidence" \
        in source.lower()
    assert "drop table" not in source.lower()
    assert "disable trigger" not in source.lower()
    assert "security definer" not in source.lower()
    assert "revoke update, delete, truncate" not in source.lower()
    # The applied migrations are never edited.
    assert M51A_MIGRATION.exists()
    assert "check (topology = 'T_JOINT_90')" in M51A_MIGRATION.read_text()
    m52d = REPO / "supabase" / "migrations" / "20261020010000_m52d_fix_welded_evidence_json_key.sql"
    assert "if v_evidence->>'topology' <> 'T_JOINT_90' then" in m52d.read_text()


# ======================================================================================
# 5. Repository failure path is named, with isolated doubles.
# ======================================================================================
class _Response:
    def __init__(self, error=None):
        self.error = error

    def execute(self):
        if self.error is not None:
            raise self.error
        return self


class _Client:
    def __init__(self, error=None):
        self.error = error

    def rpc(self, name, params):
        return _Response(self.error)


class _DbError(Exception):
    def __init__(self, code, message, details=""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def test_a_topology_writer_refusal_is_named(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    # Minimal snapshot with one item at the evidence's revision/package/instance.
    from app.cad_engine.connection_review_snapshot import ReviewSnapshot, ReviewSnapshotItem

    item = ReviewSnapshotItem(
        review_package_id="RP-0001", connection_id=None, decision="REVIEW",
        output_status="GENERATED", verification_status="VERIFIED",
        last_processed_revision=1, blocker_codes=(), warning_codes=(),
        ai_readings={}, evidence={}, provenance={}, tasks=(), generated_files=(),
    )
    snapshot = ReviewSnapshot(
        project_id=S_PROJECT, review_revision=1, project_status="REVIEW",
        evidence_identity={}, evidence_run_ids=(), items=(item,),
    )
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        persist_review_snapshot_with_welded_evidence(
            snapshot, evidence, review_instance_id=S_INSTANCE,
            client=_Client(_DbError(
                "P0001",
                "WELDED_EVIDENCE_REFUSED_TOPOLOGY: SOME_OTHER_TEE is not one of the two "
                "supported welded topologies; nothing was written.",
            )),
        )
    assert refused.value.code == "WELDED_EVIDENCE_REFUSED_TOPOLOGY"
