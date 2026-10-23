"""M51A — THE TYPED WELDED REVIEW-EVIDENCE CONTRACT AND RECONSTRUCTION.

WHAT THIS IS
============
The canonical evidence record for ONE verified synthetic welded dispatch, and the pure
functions that build, validate and reconstruct it. It writes nothing and reads no database;
`app.engineering_data.welded_review_evidence_repository` is the only transport.

The record binds, for one `(project, review revision, review package)`:

  * the exact PDF bytes, their SHA-256, size and page count;
  * the canonical reviewed welded specification (the M48 inputs, including its own
    per-field provenance and approved review status);
  * the measured geometry;
  * every geometry, dispatch and drawing verification check;
  * the supported topology;
  * the authenticated reviewer and the review instance;
  * the generator and verifier versions RECORDED AT GENERATION TIME.

WHAT IT IS NOT
==============
Not a fabrication artifact, not an acceptance, not engineering approval and not fabrication
readiness. Reconstruction returns REVIEW EVIDENCE; nothing here writes
`projects.fab_drawings_pdf_path` or grants an acceptance.

A reconstructed record is valid only for the exact revision and bytes it names. The reader
recomputes the hash and size, compares the stored specification with the revision's own
persisted `WELDED_JOINT_VALUE` answer, re-runs the M48 geometry builder and PDF verifier, and
fails closed on every disagreement.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import tempfile
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import place_member_geometry
from app.cad_engine.production_welded_dispatch import ProductionWeldedDispatch
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    REVIEW_STATUS_APPROVED,
)
from app.cad_engine.welded_connection import (
    JOINT_T_JOINT_90,
    WELDED_GEOMETRY_GENERATOR_VERSION,
    PlateSpecification,
    ReviewedWeldedDispatchOutcome,
    WeldedConnectionGeometry,
    WeldedJointSpecification,
    build_welded_t_joint,
    welded_joint_specification_from_mapping,
)
from app.cad_engine.welded_shs_pfc import (
    JOINT_SHS_PFC_TEE,
    WELDED_SHS_PFC_GEOMETRY_VERSION,
    WeldedShsPfcDispatchOutcome,
    WeldedShsPfcGeometry,
    WeldedShsPfcSpecification,
    build_welded_shs_pfc_connection,
    welded_shs_pfc_specification_from_mapping,
)
from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.welded_connection_drawing import (
    WELDED_DRAWING_VERIFIER_VERSION,
    verify_welded_connection_drawing,
)
from app.drawing_generator.welded_shs_pfc_drawing import (
    WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION,
    verify_welded_shs_pfc_drawing,
)

#: The two topologies this evidence contract can represent. The database CHECK and the
#: writer RPC must agree with this closed set (M65 migration).
SUPPORTED_EVIDENCE_TOPOLOGIES = (JOINT_T_JOINT_90, JOINT_SHS_PFC_TEE)

__all__ = [
    "WELDED_EVIDENCE_REFUSED_NOT_VERIFIED",
    "WELDED_EVIDENCE_REFUSED_NO_ARTIFACT",
    "WELDED_EVIDENCE_REFUSED_HASH_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE",
    "WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER",
    "WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED",
    "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH",
    "WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY",
    "WELDED_EVIDENCE_REFUSED_VERSION_MISSING",
    "WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY",
    "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT",
    "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE",
    "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE",
    "WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE",
    "SUPPORTED_EVIDENCE_TOPOLOGIES",
    "WeldedReviewEvidenceRefused",
    "WeldedReviewEvidence",
    "ReconstructedWeldedReviewEvidence",
    "build_welded_review_evidence",
    "reconstruct_welded_review_evidence",
    "welded_specification_mapping",
    "welded_shs_pfc_specification_mapping",
    "canonical_reviewed_fields",
]

WELDED_EVIDENCE_REFUSED_NOT_VERIFIED = "WELDED_EVIDENCE_REFUSED_NOT_VERIFIED"
WELDED_EVIDENCE_REFUSED_NO_ARTIFACT = "WELDED_EVIDENCE_REFUSED_NO_ARTIFACT"
WELDED_EVIDENCE_REFUSED_HASH_MISMATCH = "WELDED_EVIDENCE_REFUSED_HASH_MISMATCH"
WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH = "WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH"
WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH = "WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH"
WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE = "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE"
WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER = (
    "WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER")
WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH = "WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH"
WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH = "WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH"
WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED = (
    "WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED")
WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH = "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH"
WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH = "WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH"
WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH = "WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH"
WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY = "WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY"
WELDED_EVIDENCE_REFUSED_VERSION_MISSING = "WELDED_EVIDENCE_REFUSED_VERSION_MISSING"
WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY = (
    "WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY")
#: SHS/PFC reconstruction needs the project member rows, placements and section matcher to
#: rebuild the actual section solids. Absence is a refusal, never a guessed member context.
WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT = "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT"
#: M66 — the project's persisted member rows no longer match the evidence identity the review
#: revision recorded. Current rows are never combined with a historical record.
WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE = (
    "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE")
#: M66 — the revision-bound member context could not be read (store unavailable, matcher
#: construction failed). Absence is stated; it is not filled in with current geometry.
WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE = (
    "WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE")
#: The evidence store/reader is not present or could not answer. Transport-level, stated
#: here so the contract's refusal vocabulary is complete and the route can map it.
WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE = (
    "WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE")

_CHECK_KINDS = ("geometry", "dispatch", "drawing")


class WeldedReviewEvidenceRefused(ValueError):
    """The evidence was not recorded or not reconstructed, for the stated reason."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _uuid_text(value: object, label: str) -> str:
    try:
        parsed = uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
            f"{label} must be a canonical UUID (got {value!r}); a reviewer, instance, "
            "project and revision are identities, never free text.",
        ) from error
    return str(parsed)


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
            f"{label} must be a non-blank string (got {value!r}).",
        )
    return value


def _json_value(value: object, label: str) -> Any:
    """A JSON value as PostgREST may return it: already decoded, or a JSON string."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"{label} is not valid JSON: {error}.",
            ) from error
    return value


def _plate_mapping(plate: PlateSpecification) -> dict[str, Any]:
    return {
        "mark": plate.mark,
        "length_x_mm": plate.length_x_mm,
        "width_y_mm": plate.width_y_mm,
        "thickness_z_mm": plate.thickness_z_mm,
        "placement": {
            "x_mm": plate.placement.x_mm,
            "y_mm": plate.placement.y_mm,
            "z_mm": plate.placement.z_mm,
            "rotation_x_deg": plate.placement.rotation_x_deg,
            "rotation_y_deg": plate.placement.rotation_y_deg,
            "rotation_z_deg": plate.placement.rotation_z_deg,
        },
    }


def welded_specification_mapping(spec: WeldedJointSpecification) -> dict[str, Any]:
    """The canonical reviewed specification, including its approved review status.

    The mapping's reviewed fields are exactly the M48 inputs, so it round-trips through
    `welded_joint_specification_from_mapping`. `review_status` is carried beside them (not
    inside the input mapping M48 accepts) because that builder refuses the server-owned key.
    """
    if not isinstance(spec, WeldedJointSpecification):
        raise TypeError(
            f"spec must be a WeldedJointSpecification (got {type(spec).__name__}).")
    return {
        "connection_type": spec.connection_type,
        "joint_type": spec.joint_type,
        "base_plate": _plate_mapping(spec.base_plate),
        "web_plate": _plate_mapping(spec.web_plate),
        "base_mating_surface": spec.base_mating_surface,
        "web_mating_surface": spec.web_mating_surface,
        "weld_side": spec.weld_side,
        "weld_type": spec.weld_type,
        "weld_size_mm": spec.weld_size_mm,
        "size_basis": spec.size_basis,
        "fillet_angle_deg": spec.fillet_angle_deg,
        "run_start_x_mm": spec.run_start_x_mm,
        "run_end_x_mm": spec.run_end_x_mm,
        "review_status": spec.review_status,
        "provenance": dict(spec.provenance),
        "captured_weld_descriptor": spec.captured_weld_descriptor,
        "captured_source_document_id": spec.captured_source_document_id,
        "captured_source_page": spec.captured_source_page,
    }


def welded_shs_pfc_specification_mapping(
    spec: WeldedShsPfcSpecification,
) -> dict[str, Any]:
    """The canonical SHS/PFC reviewed specification, including its approved status.

    It carries the topology/type explicitly so reconstruction can never read one topology's
    mapping as the other.
    """
    if not isinstance(spec, WeldedShsPfcSpecification):
        raise TypeError(
            f"spec must be a WeldedShsPfcSpecification (got {type(spec).__name__}).")
    return {
        "connection_type": CONNECTION_TYPE_WELDED,
        "joint_type": JOINT_SHS_PFC_TEE,
        "connection_id": spec.connection_id,
        "shs_member_mark": spec.shs_member_mark,
        "pfc_member_mark": spec.pfc_member_mark,
        "weld_type": spec.weld_type,
        "weld_size_mm": spec.weld_size_mm,
        "size_basis": spec.size_basis,
        "fillet_angle_deg": spec.fillet_angle_deg,
        "weld_root_start_mm": list(spec.weld_root_start_mm),
        "weld_root_end_mm": list(spec.weld_root_end_mm),
        "shs_leg_direction": list(spec.shs_leg_direction),
        "pfc_leg_direction": list(spec.pfc_leg_direction),
        "review_status": spec.review_status,
        "provenance": dict(spec.provenance),
        "captured_weld_descriptor": spec.captured_weld_descriptor,
        "source_document_id": spec.source_document_id,
        "source_page": spec.source_page,
    }


def _geometry_manifest_shs_pfc(geometry: WeldedShsPfcGeometry) -> dict[str, Any]:
    return {
        "shs_member_mark": geometry.shs_member.mark,
        "pfc_member_mark": geometry.pfc_member.mark,
        "run_length_mm": geometry.run_length_mm,
        "weld_leg_mm": geometry.weld_leg_mm,
        "weld_throat_mm": geometry.weld_throat_mm,
        "weld_bbox_mm": list(geometry.weld_bbox_mm),
        "weld_volume_mm3": geometry.weld_volume_mm3,
        "shs_distance_mm": geometry.shs_distance_mm,
        "pfc_distance_mm": geometry.pfc_distance_mm,
        "root_start_mm": list(geometry.root_start_mm),
        "root_end_mm": list(geometry.root_end_mm),
    }


def _placed_member(mark, *, member_rows, member_placements, section_matcher):
    row = (member_rows or {}).get(mark)
    placement = (member_placements or {}).get(mark)
    if not isinstance(row, Mapping) or placement is None or section_matcher is None:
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


def _geometry_manifest(geometry: WeldedConnectionGeometry) -> dict[str, Any]:
    return {
        "weld_leg_mm": geometry.weld_leg_mm,
        "weld_throat_mm": geometry.weld_throat_mm,
        "weld_run_length_mm": geometry.weld_run_length_mm,
        "weld_cross_section_yz": [list(pair) for pair in geometry.weld_cross_section_yz],
        "weld_bounding_box_mm": list(geometry.weld_bounding_box_mm),
        "base_bounding_box_mm": list(geometry.base_bounding_box_mm),
        "web_bounding_box_mm": list(geometry.web_bounding_box_mm),
        "weld_volume_mm3": geometry.weld_volume_mm3,
    }


def _split_checks(checks: Sequence[str]) -> dict[str, tuple[str, ...]]:
    split: dict[str, list[str]] = {kind: [] for kind in _CHECK_KINDS}
    for check in checks:
        if check.startswith("drawing:"):
            split["drawing"].append(check)
        elif check.startswith("dispatch:"):
            split["dispatch"].append(check)
        else:
            split["geometry"].append(check)
    return {kind: tuple(values) for kind, values in split.items()}


@dataclasses.dataclass(frozen=True)
class WeldedReviewEvidence:
    """The exact record persisted for one verified welded dispatch."""
    project_id: str
    review_revision: int
    review_package_id: str
    review_instance_id: str
    reviewer_id: str
    artifact_sha256: str
    artifact_size_bytes: int
    artifact_page_count: int
    artifact_bytes: bytes
    welded_specification: dict[str, Any]
    geometry: dict[str, Any]
    verification_checks: dict[str, tuple[str, ...]]
    topology: str
    generator_version: str
    verifier_version: str
    recorded_at: str | None = None

    def to_rpc_payload(self) -> dict[str, Any]:
        """The JSON payload the writer RPC validates and stores, atomically with the revision."""
        return {
            "project_id": self.project_id,
            "review_revision": self.review_revision,
            "review_package_id": self.review_package_id,
            "review_instance_id": self.review_instance_id,
            "reviewer_id": self.reviewer_id,
            "artifact_sha256": self.artifact_sha256,
            "artifact_size_bytes": self.artifact_size_bytes,
            "artifact_page_count": self.artifact_page_count,
            "artifact_bytes_hex": self.artifact_bytes.hex(),
            "welded_specification": dict(self.welded_specification),
            "geometry": dict(self.geometry),
            "verification_checks": {
                kind: list(values) for kind, values in self.verification_checks.items()
            },
            "topology": self.topology,
            "generator_version": self.generator_version,
            "verifier_version": self.verifier_version,
        }

    @classmethod
    def from_read_row(cls, row: Mapping[str, Any]) -> "WeldedReviewEvidence":
        """One row from `read_welded_review_evidence()` — decoded, never repaired."""
        if not isinstance(row, Mapping):
            raise TypeError(f"an evidence row must be a mapping (got {type(row).__name__}).")
        required = (
            "project_id", "review_revision", "review_package_id", "review_instance_id",
            "reviewer_id", "artifact_sha256", "artifact_size_bytes", "artifact_page_count",
            "artifact_bytes_hex", "welded_specification", "geometry", "verification_checks",
            "topology", "generator_version", "verifier_version",
        )
        missing = [name for name in required if name not in row]
        if missing:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
                f"the evidence row is missing {missing}; a partial row is never reconstructed.",
            )
        hex_bytes = row["artifact_bytes_hex"]
        if not isinstance(hex_bytes, str) or not hex_bytes:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
                "the evidence row carries no artifact bytes.",
            )
        try:
            content = bytes.fromhex(hex_bytes)
        except ValueError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
                f"the evidence row's artifact bytes are not hex: {error}.",
            ) from error
        checks = _json_value(row["verification_checks"], "verification_checks")
        if not isinstance(checks, Mapping):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
                "verification_checks is not an object.",
            )
        return cls(
            project_id=str(row["project_id"]),
            review_revision=int(row["review_revision"]),
            review_package_id=str(row["review_package_id"]),
            review_instance_id=str(row["review_instance_id"]),
            reviewer_id=str(row["reviewer_id"]),
            artifact_sha256=str(row["artifact_sha256"]),
            artifact_size_bytes=int(row["artifact_size_bytes"]),
            artifact_page_count=int(row["artifact_page_count"]),
            artifact_bytes=content,
            welded_specification=dict(_json_value(
                row["welded_specification"], "welded_specification")),
            geometry=dict(_json_value(row["geometry"], "geometry")),
            verification_checks={
                kind: tuple(checks.get(kind) or ()) for kind in _CHECK_KINDS
            },
            topology=str(row["topology"]),
            generator_version=str(row["generator_version"]),
            verifier_version=str(row["verifier_version"]),
            recorded_at=(
                None if row.get("recorded_at") is None else str(row.get("recorded_at"))),
        )


@dataclasses.dataclass(frozen=True)
class ReconstructedWeldedReviewEvidence:
    """A stored record, rechecked against its own bytes and its revision's review answer.

    `specification` and `geometry` are the recorded TOPOLOGY's own types:
    `WeldedJointSpecification` / `WeldedConnectionGeometry` for T_JOINT_90, or
    `WeldedShsPfcSpecification` / `WeldedShsPfcGeometry` for SHS_PFC_TEE.
    """
    evidence: WeldedReviewEvidence
    specification: WeldedJointSpecification | WeldedShsPfcSpecification
    geometry: WeldedConnectionGeometry | WeldedShsPfcGeometry
    drawing_verification: object
    geometry_checks: tuple[str, ...]
    dispatch_checks: tuple[str, ...]
    drawing_checks: tuple[str, ...]


def build_welded_review_evidence(
    *,
    project_id: str,
    review_revision: int,
    review_package_id: str,
    review_instance_id: str,
    reviewer_id: str,
    dispatch: ProductionWeldedDispatch,
) -> WeldedReviewEvidence:
    """Build the record from the genuine M50 dispatch, after its own verification."""
    if not isinstance(dispatch, ProductionWeldedDispatch):
        raise TypeError(
            f"dispatch must be the genuine ProductionWeldedDispatch (got "
            f"{type(dispatch).__name__}).")
    if not dispatch.dispatched or dispatch.outcome is None:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
            f"the welded dispatch did not build: {dispatch.refusal_code}: "
            f"{dispatch.refusal_detail}. No evidence is recorded for a refusal.",
        )
    if not dispatch.verified or dispatch.verification_result is None:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
            "the welded dispatch carries no VERIFIED artifact manifest; review evidence is "
            "recorded only for an artifact that actually verified.",
        )
    outcome = dispatch.outcome
    if outcome.drawing_verification is None or not outcome.drawing_verification.verified:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
            "the M48 drawing verification did not report verified.",
        )

    project = _uuid_text(project_id, "project_id")
    instance = _uuid_text(review_instance_id, "review_instance_id")
    reviewer = _uuid_text(reviewer_id, "reviewer_id")
    package = _text(review_package_id, "review_package_id")
    if not isinstance(review_revision, int) or isinstance(review_revision, bool) \
            or review_revision < 0:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
            f"review_revision must be a non-negative integer (got {review_revision!r}).",
        )

    manifest = dispatch.verification_result
    path = manifest.artifact_path
    if path is None or not Path(path).is_file():
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NO_ARTIFACT,
            "the verified welded artifact is not present, so its exact bytes cannot be "
            "recorded.",
        )
    content = Path(path).read_bytes()
    sha256 = hashlib.sha256(content).hexdigest()
    if manifest.sha256 is None or sha256 != manifest.sha256:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
            "the artifact's bytes no longer match the SHA-256 its verification manifest "
            "recorded; a changed artifact is never recorded as evidence.",
        )
    if manifest.file_size_bytes is None or len(content) != manifest.file_size_bytes:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH,
            "the artifact's size no longer matches its verification manifest.",
        )
    page_count = len(PdfReader(str(path)).pages)
    if manifest.page_count is None or page_count != manifest.page_count:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH,
            "the artifact's page count no longer matches its verification manifest.",
        )

    topology = getattr(dispatch, "topology", JOINT_T_JOINT_90)
    if topology not in SUPPORTED_EVIDENCE_TOPOLOGIES:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
            f"{topology!r} is not one of {list(SUPPORTED_EVIDENCE_TOPOLOGIES)}.",
        )
    if topology == JOINT_SHS_PFC_TEE:
        if not isinstance(outcome, WeldedShsPfcDispatchOutcome):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
                "the dispatch claims SHS_PFC_TEE but carries a different outcome type; the "
                "topology and the evidence schema must agree.")
        spec = outcome.geometry.specification
        spec_mapping = welded_shs_pfc_specification_mapping(spec)
        geometry_manifest = _geometry_manifest_shs_pfc(outcome.geometry)
        expected_generator = WELDED_SHS_PFC_GEOMETRY_VERSION
        expected_verifier = WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION
        expected_topology = JOINT_SHS_PFC_TEE
    elif topology == JOINT_T_JOINT_90:
        if not isinstance(outcome, ReviewedWeldedDispatchOutcome):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
                "the dispatch claims T_JOINT_90 but carries a different outcome type; the "
                "topology and the evidence schema must agree.")
        spec = outcome.welded_specification
        spec_mapping = welded_specification_mapping(spec)
        geometry_manifest = _geometry_manifest(outcome.geometry)
        expected_generator = WELDED_GEOMETRY_GENERATOR_VERSION
        expected_verifier = WELDED_DRAWING_VERIFIER_VERSION
        expected_topology = JOINT_T_JOINT_90
    else:  # pragma: no cover — guarded above
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
            f"{topology!r} is not supported.")

    if spec.review_status != REVIEW_STATUS_APPROVED:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
            f"the welded specification's review status is {spec.review_status!r}, not "
            f"{REVIEW_STATUS_APPROVED!r}.",
        )
    if expected_topology == JOINT_T_JOINT_90 and spec.joint_type != JOINT_T_JOINT_90:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
            f"{spec.joint_type!r} is not the supported M48 topology {JOINT_T_JOINT_90!r}.",
        )
    checks = _split_checks(outcome.checks)
    if not checks["drawing"]:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
            "the dispatch recorded no drawing verification checks.",
        )
    if not outcome.generator_version or not outcome.verifier_version:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_VERSION_MISSING,
            "the dispatch did not record both a generator and a verifier version; evidence "
            "is never recorded with a version inferred after the fact.",
        )
    if outcome.generator_version != expected_generator:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_VERSION_MISSING,
            f"the dispatch generator version {outcome.generator_version!r} is not this "
            f"topology's {expected_generator!r}.",
        )
    if outcome.verifier_version != expected_verifier:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_VERSION_MISSING,
            f"the dispatch verifier version {outcome.verifier_version!r} is not this "
            f"topology's {expected_verifier!r}; a record that cannot be re-verified by its "
            "own topology's verifier is never written.",
        )

    return WeldedReviewEvidence(
        project_id=project,
        review_revision=review_revision,
        review_package_id=package,
        review_instance_id=instance,
        reviewer_id=reviewer,
        artifact_sha256=sha256,
        artifact_size_bytes=len(content),
        artifact_page_count=page_count,
        artifact_bytes=content,
        welded_specification=spec_mapping,
        geometry=geometry_manifest,
        verification_checks=checks,
        topology=expected_topology,
        generator_version=outcome.generator_version,
        verifier_version=outcome.verifier_version,
    )


def canonical_reviewed_fields(
    mapping: object, *, topology: str = JOINT_T_JOINT_90,
) -> dict[str, Any]:
    """The reviewed welded fields of an answer mapping, normalized for comparison.

    Optional captured/source fields and the server-owned keys are excluded: the comparison
    is over the engineering inputs the reviewer supplied, not their audit envelope. The
    topology selects the canonical schema; one topology is never normalized as the other.
    """
    if not isinstance(mapping, Mapping):
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER,
            "the persisted welded answer is not a mapping.",
        )
    if topology == JOINT_SHS_PFC_TEE:
        required = (
            "connection_type", "joint_type", "shs_member_mark", "pfc_member_mark",
            "weld_type", "weld_size_mm", "size_basis", "fillet_angle_deg",
            "weld_root_start_mm", "weld_root_end_mm",
            "shs_leg_direction", "pfc_leg_direction", "provenance",
        )
        missing = [name for name in required if name not in mapping]
        if missing:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER,
                f"the persisted SHS/PFC welded answer is missing reviewed field(s) {missing}.",
            )

        def number(value: object, label: str) -> float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise WeldedReviewEvidenceRefused(
                    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                    f"{label} is not a number (got {value!r}).",
                )
            return float(value)

        def triple(value: object, label: str) -> list[float]:
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) \
                    or len(value) != 3:
                raise WeldedReviewEvidenceRefused(
                    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                    f"{label} is not a three-number vector (got {value!r}).",
                )
            return [number(item, f"{label}[{index}]")
                    for index, item in enumerate(value)]

        provenance = mapping.get("provenance")
        if not isinstance(provenance, Mapping):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                "the persisted SHS/PFC welded answer's provenance is not a mapping.",
            )
        if mapping.get("joint_type") != JOINT_SHS_PFC_TEE:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"the persisted answer's joint_type is {mapping.get('joint_type')!r}, not "
                f"{JOINT_SHS_PFC_TEE!r}.",
            )
        return {
            "connection_type": mapping.get("connection_type"),
            "joint_type": mapping.get("joint_type"),
            "shs_member_mark": mapping.get("shs_member_mark"),
            "pfc_member_mark": mapping.get("pfc_member_mark"),
            "weld_type": mapping.get("weld_type"),
            "weld_size_mm": number(mapping.get("weld_size_mm"), "weld_size_mm"),
            "size_basis": mapping.get("size_basis"),
            "fillet_angle_deg": number(
                mapping.get("fillet_angle_deg"), "fillet_angle_deg"),
            "weld_root_start_mm": triple(
                mapping.get("weld_root_start_mm"), "weld_root_start_mm"),
            "weld_root_end_mm": triple(
                mapping.get("weld_root_end_mm"), "weld_root_end_mm"),
            "shs_leg_direction": triple(
                mapping.get("shs_leg_direction"), "shs_leg_direction"),
            "pfc_leg_direction": triple(
                mapping.get("pfc_leg_direction"), "pfc_leg_direction"),
            "provenance": dict(provenance),
        }
    if topology != JOINT_T_JOINT_90:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
            f"{topology!r} is not one of {list(SUPPORTED_EVIDENCE_TOPOLOGIES)}.")
    required = (
        "connection_type", "joint_type", "base_plate", "web_plate",
        "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
        "weld_size_mm", "size_basis", "fillet_angle_deg", "run_start_x_mm",
        "run_end_x_mm", "provenance",
    )
    missing = [name for name in required if name not in mapping]
    if missing:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER,
            f"the persisted welded answer is missing reviewed field(s) {missing}.",
        )

    def number(value: object, label: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"{label} is not a number (got {value!r}).",
            )
        return float(value)

    def plate(value: object, label: str) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH, f"{label} is not a mapping.")
        placement = value.get("placement")
        if not isinstance(placement, Mapping):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"{label}.placement is not a mapping.",
            )
        return {
            "mark": value.get("mark"),
            "length_x_mm": number(value.get("length_x_mm"), f"{label}.length_x_mm"),
            "width_y_mm": number(value.get("width_y_mm"), f"{label}.width_y_mm"),
            "thickness_z_mm": number(
                value.get("thickness_z_mm"), f"{label}.thickness_z_mm"),
            "placement": {
                name: number(placement.get(name), f"{label}.placement.{name}")
                for name in ("x_mm", "y_mm", "z_mm",
                             "rotation_x_deg", "rotation_y_deg", "rotation_z_deg")
            },
        }

    provenance = mapping.get("provenance")
    if not isinstance(provenance, Mapping):
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
            "the persisted welded answer's provenance is not a mapping.",
        )
    return {
        "connection_type": mapping.get("connection_type"),
        "joint_type": mapping.get("joint_type"),
        "base_plate": plate(mapping.get("base_plate"), "base_plate"),
        "web_plate": plate(mapping.get("web_plate"), "web_plate"),
        "base_mating_surface": mapping.get("base_mating_surface"),
        "web_mating_surface": mapping.get("web_mating_surface"),
        "weld_side": mapping.get("weld_side"),
        "weld_type": mapping.get("weld_type"),
        "weld_size_mm": number(mapping.get("weld_size_mm"), "weld_size_mm"),
        "size_basis": mapping.get("size_basis"),
        "fillet_angle_deg": number(mapping.get("fillet_angle_deg"), "fillet_angle_deg"),
        "run_start_x_mm": number(mapping.get("run_start_x_mm"), "run_start_x_mm"),
        "run_end_x_mm": number(mapping.get("run_end_x_mm"), "run_end_x_mm"),
        "provenance": dict(provenance),
    }


def reconstruct_welded_review_evidence(
    evidence: WeldedReviewEvidence,
    *,
    persisted_answer: object,
    expected_project_id: str,
    expected_review_revision: int,
    expected_review_package_id: str,
    expected_review_instance_id: str | None = None,
    expected_reviewer_id: str | None = None,
    project_owner_id: str | None = None,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    member_placements: Mapping[str, object] | None = None,
    section_matcher: object = None,
) -> ReconstructedWeldedReviewEvidence:
    """Recheck a stored record against its bytes, its revision's answer and the M48 verifier."""
    if not isinstance(evidence, WeldedReviewEvidence):
        raise TypeError(
            f"evidence must be a WeldedReviewEvidence (got {type(evidence).__name__}).")
    project = _uuid_text(expected_project_id, "project_id")
    package = _text(expected_review_package_id, "review_package_id")
    if evidence.project_id != project:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
            f"the evidence belongs to project {evidence.project_id!r}, not {project!r}.",
        )
    if evidence.review_revision != expected_review_revision:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
            f"the evidence records revision {evidence.review_revision}, not "
            f"{expected_review_revision}; evidence is never reused across revisions.",
        )
    if evidence.review_package_id != package:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
            f"the evidence records package {evidence.review_package_id!r}, not {package!r}.",
        )
    if expected_review_instance_id is not None:
        instance = _uuid_text(expected_review_instance_id, "review_instance_id")
        if evidence.review_instance_id != instance:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
                f"the evidence records instance {evidence.review_instance_id!r}, not "
                f"{instance!r}.",
            )
    if expected_reviewer_id is not None:
        reviewer = _uuid_text(expected_reviewer_id, "reviewer_id")
        if evidence.reviewer_id != reviewer:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH,
                f"the evidence records reviewer {evidence.reviewer_id!r}, not {reviewer!r}.",
            )
    if project_owner_id is not None:
        owner = _uuid_text(project_owner_id, "project_owner_id")
        if evidence.reviewer_id != owner:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH,
                f"the recorded reviewer {evidence.reviewer_id!r} is not the project owner "
                f"{owner!r}.",
            )

    content = evidence.artifact_bytes
    if not content:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
            "the evidence carries no artifact bytes.",
        )
    sha256 = hashlib.sha256(content).hexdigest()
    if sha256 != evidence.artifact_sha256:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
            f"the stored bytes hash to {sha256}, not the recorded "
            f"{evidence.artifact_sha256}.",
        )
    if len(content) != evidence.artifact_size_bytes:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH,
            f"the stored bytes are {len(content)} bytes, not the recorded "
            f"{evidence.artifact_size_bytes}.",
        )
    try:
        page_count = len(PdfReader(io.BytesIO(content)).pages)
    except Exception as error:  # noqa: BLE001 — an unreadable artifact is a refusal
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_NO_ARTIFACT,
            f"the stored artifact is not a readable PDF ({type(error).__name__}: {error}).",
        ) from error
    if page_count != evidence.artifact_page_count:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH,
            f"the stored artifact has {page_count} page(s), not the recorded "
            f"{evidence.artifact_page_count}.",
        )

    if evidence.topology not in SUPPORTED_EVIDENCE_TOPOLOGIES:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
            f"the evidence records topology {evidence.topology!r}, which is not one of "
            f"{list(SUPPORTED_EVIDENCE_TOPOLOGIES)}.",
        )
    spec_json = dict(evidence.welded_specification)
    review_status = spec_json.pop("review_status", None)
    if review_status != REVIEW_STATUS_APPROVED:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
            f"the stored specification's review status is {review_status!r}, not "
            f"{REVIEW_STATUS_APPROVED!r}.",
        )

    if evidence.topology == JOINT_SHS_PFC_TEE:
        if spec_json.get("joint_type") != JOINT_SHS_PFC_TEE:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                "the evidence records SHS_PFC_TEE but its specification names a different "
                "joint_type; one topology is never read as the other.")
        try:
            specification = welded_shs_pfc_specification_from_mapping(
                spec_json, review_status=review_status)
        except GeometryValidationError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"the stored SHS/PFC specification no longer passes its own validation: "
                f"{error}",
            ) from error
        evidence_fields = canonical_reviewed_fields(
            spec_json, topology=JOINT_SHS_PFC_TEE)
        answer_fields = canonical_reviewed_fields(
            persisted_answer, topology=JOINT_SHS_PFC_TEE)
        if evidence_fields != answer_fields:
            differing = sorted(
                key for key in set(evidence_fields) | set(answer_fields)
                if evidence_fields.get(key) != answer_fields.get(key)
            )
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
                f"the stored SHS/PFC specification disagrees with this revision's persisted "
                f"WELDED_JOINT_VALUE answer on {differing}.",
            )
        if evidence.generator_version != WELDED_SHS_PFC_GEOMETRY_VERSION:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
                f"the evidence was generated by {evidence.generator_version!r}, but this "
                f"reconstruction runs {WELDED_SHS_PFC_GEOMETRY_VERSION!r}; a different "
                "generator is not silently substituted for the recorded one.",
            )
        if not isinstance(member_rows, Mapping) \
                or not isinstance(member_placements, Mapping) or section_matcher is None:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
                "reconstructing an SHS/PFC weld needs the project member rows, placements "
                "and section matcher to rebuild the actual section solids; none were "
                "supplied, and the member context is never guessed.",
            )
        try:
            shs = _placed_member(
                specification.shs_member_mark, member_rows=member_rows,
                member_placements=member_placements, section_matcher=section_matcher)
            pfc = _placed_member(
                specification.pfc_member_mark, member_rows=member_rows,
                member_placements=member_placements, section_matcher=section_matcher)
        except GeometryValidationError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
                f"a participating SHS/PFC member could not be rebuilt: {error}",
            ) from error
        if shs is None or pfc is None:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
                "the SHS/PFC marks do not both have a project member row and a placement; "
                "the section solids cannot be rebuilt.",
            )
        try:
            geometry = build_welded_shs_pfc_connection(
                specification, shs_member=shs, pfc_member=pfc)
        except GeometryValidationError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
                f"the stored SHS/PFC specification cannot be rebuilt: {error}",
            ) from error
        rebuilt_manifest = _geometry_manifest_shs_pfc(geometry)
        if rebuilt_manifest != evidence.geometry:
            differing = sorted(
                key for key in set(rebuilt_manifest) | set(evidence.geometry)
                if rebuilt_manifest.get(key) != evidence.geometry.get(key)
            )
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
                f"the rebuilt SHS/PFC geometry disagrees with the recorded geometry on "
                f"{differing}.",
            )
        with tempfile.NamedTemporaryFile("wb", suffix=".pdf", delete=False) as handle:
            handle.write(content)
            temporary = Path(handle.name)
        try:
            try:
                verification = verify_welded_shs_pfc_drawing(temporary, geometry)
            except DrawingValidationError as error:
                raise WeldedReviewEvidenceRefused(
                    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
                    f"the stored bytes no longer pass the SHS/PFC drawing verification: "
                    f"{error}",
                ) from error
        finally:
            temporary.unlink(missing_ok=True)
        if not getattr(verification, "verified", False):
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
                "the SHS/PFC drawing verifier did not report verified for the stored bytes.",
            )
        rechecked = tuple(f"drawing: {check}" for check in verification.checks)
        if rechecked != evidence.verification_checks["drawing"]:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
                "the re-run SHS/PFC drawing checks differ from the checks recorded at "
                "generation time.",
            )
        if evidence.verifier_version != WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
                f"the evidence was verified by {evidence.verifier_version!r}, but this "
                f"reconstruction runs {WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION!r}; a "
                "different verifier is not silently substituted for the recorded one.",
            )
        return ReconstructedWeldedReviewEvidence(
            evidence=evidence,
            specification=specification,
            geometry=geometry,
            drawing_verification=verification,
            geometry_checks=evidence.verification_checks["geometry"],
            dispatch_checks=evidence.verification_checks["dispatch"],
            drawing_checks=evidence.verification_checks["drawing"],
        )

    # T_JOINT_90 — the existing M48 path, unchanged.
    try:
        specification = welded_joint_specification_from_mapping(
            spec_json, review_status=review_status,
        )
    except GeometryValidationError as error:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
            f"the stored specification no longer passes M48 validation: {error}",
        ) from error

    evidence_fields = canonical_reviewed_fields(spec_json)
    answer_fields = canonical_reviewed_fields(persisted_answer)
    if evidence_fields != answer_fields:
        differing = sorted(
            key for key in set(evidence_fields) | set(answer_fields)
            if evidence_fields.get(key) != answer_fields.get(key)
        )
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
            f"the stored specification disagrees with this revision's persisted "
            f"WELDED_JOINT_VALUE answer on {differing}.",
        )

    if evidence.generator_version != WELDED_GEOMETRY_GENERATOR_VERSION:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
            f"the evidence was generated by {evidence.generator_version!r}, but this "
            f"reconstruction runs {WELDED_GEOMETRY_GENERATOR_VERSION!r}; a different "
            "generator is not silently substituted for the recorded one.",
        )

    try:
        geometry = build_welded_t_joint(specification)
    except GeometryValidationError as error:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
            f"the stored specification cannot be rebuilt: {error}",
        ) from error
    rebuilt_manifest = _geometry_manifest(geometry)
    if rebuilt_manifest != evidence.geometry:
        differing = sorted(
            key for key in set(rebuilt_manifest) | set(evidence.geometry)
            if rebuilt_manifest.get(key) != evidence.geometry.get(key)
        )
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
            f"the rebuilt geometry disagrees with the recorded geometry on {differing}.",
        )

    with tempfile.NamedTemporaryFile("wb", suffix=".pdf", delete=False) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    try:
        try:
            verification = verify_welded_connection_drawing(temporary, geometry)
        except DrawingValidationError as error:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
                f"the stored bytes no longer pass the M48 drawing verification: {error}",
            ) from error
    finally:
        temporary.unlink(missing_ok=True)

    if not getattr(verification, "verified", False):
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
            "the M48 drawing verifier did not report verified for the stored bytes.",
        )
    rechecked = tuple(f"drawing: {check}" for check in verification.checks)
    if rechecked != evidence.verification_checks["drawing"]:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
            "the re-run drawing checks differ from the checks recorded at generation time.",
        )
    if evidence.verifier_version != WELDED_DRAWING_VERIFIER_VERSION:
        raise WeldedReviewEvidenceRefused(
            WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
            f"the evidence was verified by {evidence.verifier_version!r}, but this "
            f"reconstruction runs {WELDED_DRAWING_VERIFIER_VERSION!r}; a different verifier "
            "is not silently substituted for the recorded one.",
        )

    return ReconstructedWeldedReviewEvidence(
        evidence=evidence,
        specification=specification,
        geometry=geometry,
        drawing_verification=verification,
        geometry_checks=evidence.verification_checks["geometry"],
        dispatch_checks=evidence.verification_checks["dispatch"],
        drawing_checks=evidence.verification_checks["drawing"],
    )
