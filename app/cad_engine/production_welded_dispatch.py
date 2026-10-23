"""M50 — PRODUCTION ROUTING FOR SUPPORTED REVIEWED WELDED CONNECTIONS.

WHAT THIS IS
============
The ONE integration point between the production review-completion workflow and M49's
dedicated welded dispatcher. It is reached only from `project_workflow.resolve_project_connection`
after the existing review, rerun and re-obtain have produced the current reviewed package.

It decides NOTHING itself. Every engineering question is already decided by the recorded
review; this module only:

  1. states the preconditions the production path requires;
  2. calls M49's `dispatch_reviewed_welded_connection()` — the same dedicated dispatcher the
     M49 tests prove — with the reviewed specification and its recorded evidence;
  3. re-expresses that genuine outcome in the EXISTING dispatch/verification manifest types
     so the existing result and acceptance surfaces can carry it, without inventing a
     decision, an output status or a verification verdict.

WHY THE GENERIC 7AA GATE STAYS EXACTLY AS IT IS
===============================================
M47's `7AA_CONNECTION_TYPE` gate continues to block every WELDED connection from the
END_PLATE path. This module never weakens it: a WELDED connection reaches here only when
that gate is still the recorded blocker, and the production state keeps the 7Z decision
(REVIEW). A successful welded build is a geometry/drawing proof, not an automation decision,
not engineering approval and not fabrication readiness.

PRECONDITIONS (all fail closed)
===============================
  * a non-blank, already-authenticated reviewer identity is supplied by the route;
  * the package's reviewed connection type is WELDED;
  * a complete `supplement.welded_joint` exists;
  * the welded answer carries supporting evidence text;
  * the established M45 assembly-membership validator accepts every connected member when
    an assembly was named (the same validator END_PLATE uses; no second rule);
  * M48/M49 validate provenance, topology, plate/member identity and the generated PDF.

Nothing here reads the captured weld descriptor to fill a missing reviewed value, and no
A006 decision or fabrication package is created.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.cad_engine.automation_pipeline import (
    PIPELINE_STAGE_CONNECTION_TYPE,
    assembly_membership_failure,
)
from app.cad_engine.connection_review_package import ConnectionReviewPackage
from app.cad_engine.drawing_dispatch import (
    OUTPUT_STATUS_BLOCKED_REVIEW,
    OUTPUT_STATUS_GENERATED,
    DrawingDispatchResult,
)
from app.cad_engine.drawing_output_verification import (
    ARTIFACT_KIND_CONNECTION,
    CHECK_PASSED,
    VERIFICATION_STATUS_NO_ARTIFACT,
    VERIFICATION_STATUS_VERIFIED,
    ArtifactCheck,
    ArtifactVerificationResult,
    VerifiedArtifact,
)
from app.cad_engine.assembly import PlacedMember
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import place_member_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.welded_connection import (
    ReviewedWeldedDispatchOutcome,
    WeldedDispatchRefused,
    dispatch_reviewed_welded_connection,
)
from app.cad_engine.welded_shs_pfc import (
    JOINT_SHS_PFC_TEE,
    WeldedShsPfcDispatchOutcome,
    WeldedShsPfcDispatchRefused,
    dispatch_reviewed_welded_shs_pfc,
)
from app.drawing_generator.errors import DrawingValidationError

__all__ = [
    "WELDED_PRODUCTION_REFUSED_NOT_WELDED",
    "WELDED_PRODUCTION_REFUSED_GENERIC_GATE",
    "WELDED_PRODUCTION_REFUSED_NO_REVIEWER",
    "WELDED_PRODUCTION_REFUSED_NO_EVIDENCE",
    "WELDED_PRODUCTION_REFUSED_MEMBERSHIP",
    "WELDED_PRODUCTION_REFUSED_SPECIFICATION",
    "WELDED_PRODUCTION_REFUSED_DRAWING",
    "ProductionWeldedDispatch",
    "dispatch_supported_welded_connection",
]

WELDED_PRODUCTION_REFUSED_NOT_WELDED = "WELDED_PRODUCTION_REFUSED_NOT_WELDED"
WELDED_PRODUCTION_REFUSED_GENERIC_GATE = "WELDED_PRODUCTION_REFUSED_GENERIC_GATE"
WELDED_PRODUCTION_REFUSED_NO_REVIEWER = "WELDED_PRODUCTION_REFUSED_NO_REVIEWER"
WELDED_PRODUCTION_REFUSED_NO_EVIDENCE = "WELDED_PRODUCTION_REFUSED_NO_EVIDENCE"
WELDED_PRODUCTION_REFUSED_MEMBERSHIP = "WELDED_PRODUCTION_REFUSED_MEMBERSHIP"
WELDED_PRODUCTION_REFUSED_SPECIFICATION = "WELDED_PRODUCTION_REFUSED_SPECIFICATION"
WELDED_PRODUCTION_REFUSED_DRAWING = "WELDED_PRODUCTION_REFUSED_DRAWING"

_WELDED_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclasses.dataclass(frozen=True)
class ProductionWeldedDispatch:
    """One production attempt at the dedicated WELDED path.

    `outcome` is M49's genuine `ReviewedWeldedDispatchOutcome` when the dispatcher ran and
    verified the drawing; it is None on every refusal. `dispatch_result` and
    `verification_result` are the SAME outcome re-expressed in the existing 7AF/7AG manifest
    types, and are None on refusal. Nothing here is a decision, approval or release.
    """
    attempted: bool
    #: M49's plate T-joint outcome or M64's SHS/PFC outcome. Both carry the reviewed
    #: specification, actual geometry, a verified drawing path and measured checks.
    outcome: ReviewedWeldedDispatchOutcome | WeldedShsPfcDispatchOutcome | None
    refusal_code: str | None
    refusal_detail: str | None
    dispatch_result: DrawingDispatchResult | None
    verification_result: ArtifactVerificationResult | None
    output_status: str
    verification_status: str
    generated_files: tuple[Path, ...]
    reviewer: str | None
    review_revision: int | None
    evidence: str | None
    #: The reviewed welded topology this attempt addressed. Existing callers default to the
    #: M48 plate T-joint, so their behaviour is unchanged.
    topology: str = "T_JOINT_90"

    @property
    def dispatched(self) -> bool:
        return self.outcome is not None

    @property
    def verified(self) -> bool:
        return (
            self.verification_result is not None
            and self.verification_result.verification_status == VERIFICATION_STATUS_VERIFIED
        )

    def to_response(self) -> dict[str, Any]:
        """The caller-visible summary. No local path, token or credential appears here."""
        outcome = self.outcome
        return {
            "status": "DISPATCHED" if self.dispatched else "REFUSED",
            "decision": outcome.decision if outcome is not None else None,
            "refusal_code": self.refusal_code,
            "refusal_detail": self.refusal_detail,
            "reviewer": self.reviewer,
            "review_revision": self.review_revision,
            "evidence": self.evidence,
            "output_status": self.output_status,
            "verification_status": self.verification_status,
            "geometry": (
                (
                    {
                        "shs_member_mark": outcome.geometry.shs_member.mark,
                        "pfc_member_mark": outcome.geometry.pfc_member.mark,
                        "run_length_mm": outcome.geometry.run_length_mm,
                        "weld_leg_mm": outcome.geometry.weld_leg_mm,
                        "weld_throat_mm": outcome.geometry.weld_throat_mm,
                        "weld_bbox_mm": list(outcome.geometry.weld_bbox_mm),
                        "weld_volume_mm3": outcome.geometry.weld_volume_mm3,
                    }
                    if self.topology == JOINT_SHS_PFC_TEE
                    else {
                        "weld_leg_mm": outcome.geometry.weld_leg_mm,
                        "weld_throat_mm": outcome.geometry.weld_throat_mm,
                        "weld_run_length_mm": outcome.geometry.weld_run_length_mm,
                        "weld_bounding_box_mm": list(
                            outcome.geometry.weld_bounding_box_mm),
                        "weld_volume_mm3": outcome.geometry.weld_volume_mm3,
                    }
                )
                if outcome is not None
                else None
            ),
            # The verified artifact's identity only — never a local path. This is a synthetic
            # geometry/drawing proof, not a stored fabrication deliverable.
            "artifact": (
                {
                    "filename": self.verification_result.artifact_path.name,
                    "format": self.verification_result.artifact_format,
                    "file_size_bytes": self.verification_result.file_size_bytes,
                    "sha256": self.verification_result.sha256,
                    "page_count": self.verification_result.page_count,
                    "verification_status": self.verification_result.verification_status,
                }
                if self.verification_result is not None
                and self.verification_result.artifact_path is not None
                else None
            ),
            "checks": list(outcome.checks) if outcome is not None else [],
            "statement": (
                outcome.statement
                if outcome is not None
                else "The dedicated welded path refused this connection; nothing was built or "
                     "released."
            ),
        }


def _refused(
    code: str,
    detail: str,
    *,
    reviewer: str | None,
    review_revision: int | None,
    evidence: str | None,
    topology: str = "T_JOINT_90",
) -> ProductionWeldedDispatch:
    return ProductionWeldedDispatch(
        attempted=True,
        outcome=None,
        refusal_code=code,
        refusal_detail=detail,
        dispatch_result=None,
        verification_result=None,
        output_status=OUTPUT_STATUS_BLOCKED_REVIEW,
        verification_status=VERIFICATION_STATUS_NO_ARTIFACT,
        generated_files=(),
        reviewer=reviewer,
        review_revision=review_revision,
        evidence=evidence,
        topology=topology,
    )


def _drawing_path(output_dir: str | Path, package_id: str) -> Path:
    token = _WELDED_FILENAME.sub("_", package_id).strip("._") or "connection"
    return Path(output_dir) / f"{token}-welded-t-joint.pdf"


def _shs_pfc_drawing_path(output_dir: str | Path, package_id: str) -> Path:
    token = _WELDED_FILENAME.sub("_", package_id).strip("._") or "connection"
    return Path(output_dir) / f"{token}-welded-shs-pfc.pdf"


def _verified_manifest(
    outcome: ReviewedWeldedDispatchOutcome,
    *,
    package_id: str,
    connection_id: str | None,
) -> tuple[DrawingDispatchResult, ArtifactVerificationResult]:
    """Re-express the genuine welded outcome in the existing 7AF/7AG manifest types.

    The values are the outcome's OWN measured/verified values. Nothing is recomputed from
    the PDF and no verdict is supplied by a caller.
    """
    if outcome.drawing_path is None or outcome.drawing_verification is None:
        raise DrawingValidationError(
            "the welded dispatch returned no drawing or no verification manifest; a "
            "production result is never recorded without both.")
    path = Path(outcome.drawing_path)
    if not path.is_file():
        raise DrawingValidationError(
            f"the welded drawing {path.name!r} does not exist after the dispatcher verified it.")
    content = path.read_bytes()
    file_size = len(content)
    sha256 = hashlib.sha256(content).hexdigest()
    page_count = len(PdfReader(str(path)).pages)

    checks = tuple(
        ArtifactCheck(
            code="WELDED_GEOMETRY_AND_DRAWING_CHECK",
            status=CHECK_PASSED,
            detail=check,
        )
        for check in outcome.checks
    )
    record = VerifiedArtifact(
        artifact_path=path,
        artifact_kind=ARTIFACT_KIND_CONNECTION,
        verification_status=VERIFICATION_STATUS_VERIFIED,
        artifact_format="pdf",
        file_size_bytes=file_size,
        sha256=sha256,
        page_count=page_count,
        checks=checks,
        failures=(),
    )
    verification = ArtifactVerificationResult(
        connection_id=connection_id,
        dispatch_output_status=OUTPUT_STATUS_GENERATED,
        verification_status=VERIFICATION_STATUS_VERIFIED,
        artifact_path=path,
        artifact_format="pdf",
        file_size_bytes=file_size,
        sha256=sha256,
        page_count=page_count,
        checks=checks,
        failures=(),
        summary=(
            outcome.statement,
            f"weld leg {outcome.geometry.weld_leg_mm:.2f} mm; "
            f"throat {outcome.geometry.weld_throat_mm:.2f} mm; "
            f"run {outcome.geometry.weld_run_length_mm:.2f} mm; "
            f"volume {outcome.geometry.weld_volume_mm3:.2f} mm3",
            f"M48 topology {outcome.welded_specification.joint_type}; "
            f"weld side {outcome.welded_specification.weld_side}",
        ),
        reference_identity=None,
        artifacts=(record,),
    )
    dispatch = DrawingDispatchResult(
        connection_id=connection_id,
        decision=outcome.decision,
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=("pdf",),
        generated_files=(path,),
        generation_error=None,
        catalogue_version=None,
        reference_identity=None,
        single_part_expectations=(),
    )
    return dispatch, verification


def _placed_member(mark, *, member_rows, member_placements, section_matcher):
    row = (member_rows or {}).get(mark)
    placement = (member_placements or {}).get(mark)
    if not isinstance(row, Mapping) or placement is None:
        return None
    validated = real_member_to_validated_member(row, section_matcher)
    geometry = generate_geometry(validated)
    return PlacedMember(
        mark=validated.mark,
        geometry=place_member_geometry(geometry, placement),
        placement=placement,
        validated_member=validated,
        quantity=row.get("quantity"),
    )


def _verified_manifest_shs_pfc(
    outcome: WeldedShsPfcDispatchOutcome,
    *,
    package_id: str,
    connection_id: str | None,
) -> tuple[DrawingDispatchResult, ArtifactVerificationResult]:
    """Re-express the SHS/PFC outcome in the existing 7AF/7AG manifest types."""
    if outcome.drawing_path is None or outcome.drawing_verification is None:
        raise DrawingValidationError(
            "the SHS/PFC welded outcome carries no drawing/verification; it is not "
            "deliverable.")
    if not getattr(outcome.drawing_verification, "verified", False):
        raise DrawingValidationError(
            "the SHS/PFC welded drawing verification did not pass: "
            + "; ".join(getattr(outcome.drawing_verification, "failures", ())))
    path = Path(outcome.drawing_path)
    data = path.read_bytes()
    page_count = len(PdfReader(path).pages)
    checks = tuple(
        ArtifactCheck(
            code="WELDED_SHS_PFC_CHECK", status=CHECK_PASSED,
            detail=f"{check}",
        )
        for check in outcome.checks
    ) + tuple(
        ArtifactCheck(
            code="WELDED_SHS_PFC_DRAWING_CHECK", status=CHECK_PASSED,
            detail=f"{check}",
        )
        for check in getattr(outcome.drawing_verification, "checks", ())
    )
    verification = ArtifactVerificationResult(
        connection_id=connection_id,
        dispatch_output_status=OUTPUT_STATUS_GENERATED,
        verification_status=VERIFICATION_STATUS_VERIFIED,
        artifact_path=path,
        artifact_format="pdf",
        file_size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=page_count,
        checks=checks,
        failures=(),
        summary=(
            outcome.statement,
            f"SHS {outcome.geometry.shs_member.mark} / PFC {outcome.geometry.pfc_member.mark}; "
            f"run {outcome.geometry.run_length_mm:.2f} mm; leg "
            f"{outcome.geometry.weld_leg_mm:.2f} mm; throat "
            f"{outcome.geometry.weld_throat_mm:.2f} mm; volume "
            f"{outcome.geometry.weld_volume_mm3:.2f} mm3",
            "M64 topology SHS_PFC_TEE",
        ),
        reference_identity=None,
        artifacts=(
            VerifiedArtifact(
                artifact_path=path,
                artifact_kind=ARTIFACT_KIND_CONNECTION,
                verification_status=VERIFICATION_STATUS_VERIFIED,
                artifact_format="pdf",
                file_size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                page_count=page_count,
                checks=checks,
                failures=(),
            ),
        ),
    )
    dispatch = DrawingDispatchResult(
        connection_id=connection_id,
        decision=outcome.decision,
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=("pdf",),
        generated_files=(path,),
        generation_error=None,
        catalogue_version=None,
        reference_identity=None,
        single_part_expectations=(),
    )
    return dispatch, verification


def _dispatch_shs_pfc(
    *,
    package: ConnectionReviewPackage,
    package_id: str,
    specification: ReviewedConnectionSpecification,
    welded_joint: Mapping,
    reviewer: str | None,
    review_revision: int | None,
    evidence: str | None,
    output_dir: str | Path,
    member_rows,
    member_placements,
    section_matcher,
) -> ProductionWeldedDispatch:
    """The M64 branch: actual SHS/PFC sections + explicit weld + verified drawing."""
    if section_matcher is None or not isinstance(member_rows, Mapping) \
            or not isinstance(member_placements, Mapping):
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            "the SHS/PFC welded topology needs the project's member rows, placements and "
            "section matcher; none were supplied, so no section solid can be built.",
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    shs_mark = welded_joint.get("shs_member_mark")
    pfc_mark = welded_joint.get("pfc_member_mark")
    if not isinstance(shs_mark, str) or not isinstance(pfc_mark, str):
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            "the SHS/PFC answer does not name both participating marks.",
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    if set(specification.connected_member_marks) != {shs_mark, pfc_mark}:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            f"the SHS/PFC marks {sorted({shs_mark, pfc_mark})} do not match the reviewed "
            f"connection members {sorted(set(specification.connected_member_marks))}.",
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    try:
        shs = _placed_member(
            shs_mark, member_rows=member_rows,
            member_placements=member_placements, section_matcher=section_matcher)
        pfc = _placed_member(
            pfc_mark, member_rows=member_rows,
            member_placements=member_placements, section_matcher=section_matcher)
    except GeometryValidationError as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            f"a participating SHS/PFC member could not be built: {refused}",
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    if shs is None or pfc is None:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            "the SHS/PFC marks do not both have a project member row and a placement; the "
            "sections cannot be built.",
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    path = _shs_pfc_drawing_path(output_dir, package_id)
    try:
        outcome = dispatch_reviewed_welded_shs_pfc(
            specification, welded_joint,
            shs_member=shs, pfc_member=pfc,
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            drawing_path=path,
            captured_weld_descriptor=welded_joint.get("captured_weld_descriptor"),
        )
    except WeldedShsPfcDispatchRefused as refused:
        return _refused(
            refused.code, refused.detail,
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    except DrawingValidationError as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_DRAWING, str(refused),
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    except GeometryValidationError as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION, str(refused),
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    try:
        dispatch_result, verification_result = _verified_manifest_shs_pfc(
            outcome, package_id=package_id, connection_id=specification.connection_id)
    except (DrawingValidationError, OSError) as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_DRAWING, str(refused),
            reviewer=reviewer, review_revision=review_revision, evidence=evidence,
            topology=JOINT_SHS_PFC_TEE,
        )
    return ProductionWeldedDispatch(
        attempted=True,
        outcome=outcome,
        refusal_code=None,
        refusal_detail=None,
        dispatch_result=dispatch_result,
        verification_result=verification_result,
        output_status=OUTPUT_STATUS_GENERATED,
        verification_status=VERIFICATION_STATUS_VERIFIED,
        generated_files=(Path(outcome.drawing_path),),
        reviewer=reviewer,
        review_revision=review_revision,
        evidence=evidence,
        topology=JOINT_SHS_PFC_TEE,
    )


def dispatch_supported_welded_connection(
    package: ConnectionReviewPackage,
    *,
    package_id: str,
    specification: ReviewedConnectionSpecification,
    assembly_schedule: object = None,
    reviewer: str | None,
    review_revision: int | None,
    evidence: str | None,
    output_dir: str | Path,
    generic_failure_stage: str | None,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    member_placements: Mapping[str, object] | None = None,
    section_matcher: object = None,
) -> ProductionWeldedDispatch:
    """Run the dedicated WELDED path for one reviewed production connection.

    Returns a `ProductionWeldedDispatch` for a WELDED package — dispatched/verified or
    refused, never raising for an expected refusal. A non-WELDED package is refused as
    `WELDED_PRODUCTION_REFUSED_NOT_WELDED`; callers should only invoke it for WELDED.
    """
    reviewer_text = reviewer.strip() if isinstance(reviewer, str) and reviewer.strip() else None
    evidence_text = evidence.strip() if isinstance(evidence, str) and evidence.strip() else None

    if specification.connection_type != CONNECTION_TYPE_WELDED:
        return _refused(
            WELDED_PRODUCTION_REFUSED_NOT_WELDED,
            f"the reviewed connection type is {specification.connection_type!r}; the "
            "dedicated welded path accepts only WELDED. BOLTED and BOLTED_AND_WELDED remain "
            "on the existing END_PLATE path.",
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    if generic_failure_stage != PIPELINE_STAGE_CONNECTION_TYPE:
        return _refused(
            WELDED_PRODUCTION_REFUSED_GENERIC_GATE,
            "the dedicated welded path is entered only while the generic 7AA connection-type "
            f"gate is the recorded blocker (got {generic_failure_stage!r}); the generic gate "
            "is never bypassed.",
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    if reviewer_text is None:
        return _refused(
            WELDED_PRODUCTION_REFUSED_NO_REVIEWER,
            "no authenticated reviewer identity reached the welded dispatch; the reviewer "
            "who recorded the decision is part of the result and is never invented.",
            reviewer=None, review_revision=review_revision, evidence=evidence_text,
        )
    if not isinstance(package, ConnectionReviewPackage):
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            "the production welded path was given no reviewed package.",
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    welded_joint = package.supplement.welded_joint
    if welded_joint is None:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION,
            "the reviewed connection type is WELDED but no complete reviewed welded-joint "
            "specification is recorded; the captured weld descriptor never substitutes for it.",
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    if evidence_text is None:
        return _refused(
            WELDED_PRODUCTION_REFUSED_NO_EVIDENCE,
            "the welded-joint answer carries no supporting source evidence; a reviewed "
            "engineering input is not dispatched without the evidence its reviewer stated.",
            reviewer=reviewer_text, review_revision=review_revision, evidence=None,
        )

    # THE ESTABLISHED M45 GATE, NOT A SECOND RULE. It is opt-in by naming an assembly, so a
    # caller that named none behaves exactly as it did before that gate existed.
    membership = assembly_membership_failure(
        list(specification.connected_member_marks), assembly_schedule,
    )
    if membership is not None:
        return _refused(
            WELDED_PRODUCTION_REFUSED_MEMBERSHIP,
            f"{membership.stage}: {membership.message}",
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )

    # M64 — the second supported welded topology. It uses the SAME reviewed WELDED type,
    # answer, membership gate and evidence rule, but its own explicit SHS/PFC mapping and
    # actual section solids. It never falls back to the plate T-joint or END_PLATE.
    joint_type = welded_joint.get("joint_type") if isinstance(welded_joint, Mapping) else None
    if joint_type == JOINT_SHS_PFC_TEE:
        return _dispatch_shs_pfc(
            package=package,
            package_id=package_id,
            specification=specification,
            welded_joint=welded_joint,
            reviewer=reviewer_text,
            review_revision=review_revision,
            evidence=evidence_text,
            output_dir=output_dir,
            member_rows=member_rows,
            member_placements=member_placements,
            section_matcher=section_matcher,
        )

    path = _drawing_path(output_dir, package_id)
    try:
        outcome = dispatch_reviewed_welded_connection(
            specification,
            welded_joint,
            reviewer=reviewer_text,
            review_revision=review_revision,
            evidence=evidence_text,
            drawing_path=path,
        )
    except WeldedDispatchRefused as refused:
        return _refused(
            refused.code, refused.detail,
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    except DrawingValidationError as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_DRAWING, str(refused),
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )
    except GeometryValidationError as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_SPECIFICATION, str(refused),
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )

    try:
        dispatch_result, verification_result = _verified_manifest(
            outcome, package_id=package_id, connection_id=specification.connection_id,
        )
    except (DrawingValidationError, OSError) as refused:
        return _refused(
            WELDED_PRODUCTION_REFUSED_DRAWING, str(refused),
            reviewer=reviewer_text, review_revision=review_revision, evidence=evidence_text,
        )

    return ProductionWeldedDispatch(
        attempted=True,
        outcome=outcome,
        refusal_code=None,
        refusal_detail=None,
        dispatch_result=dispatch_result,
        verification_result=verification_result,
        output_status=OUTPUT_STATUS_GENERATED,
        verification_status=VERIFICATION_STATUS_VERIFIED,
        generated_files=(Path(outcome.drawing_path),),
        reviewer=reviewer_text,
        review_revision=review_revision,
        evidence=evidence_text,
    )
