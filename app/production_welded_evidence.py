"""M53 — READ-ONLY WELDED REVIEW EVIDENCE FOR THE AUTHENTICATED ROUTE.

This module is the route's read composition. It performs NO authorization — `app.main` runs
the existing reviewer/project rule before calling it — and it writes nothing: no claim, no
review revision, no writer RPC, no fabrication pointer, no acceptance, no upload.

It turns the M51A repository's reconstruction into either a caller-visible response or a
named refusal. Keeping this composition here rather than in `app.main` preserves the existing
J25/E2E boundary: the main module takes no CAD-engine vocabulary, only the authenticated
route function below.
"""
from __future__ import annotations

import dataclasses
import re

from app.cad_engine import welded_review_evidence as welded_evidence_contract
from app.engineering_data import welded_review_evidence_repository as welded_evidence_store

__all__ = [
    "WELDED_EVIDENCE_UNAVAILABLE",
    "WeldedEvidenceReadOutcome",
    "WeldedEvidenceArtifactOutcome",
    "read_welded_review_evidence",
    "read_welded_review_evidence_artifact",
    "welded_evidence_filename",
]

WELDED_EVIDENCE_UNAVAILABLE = "WELDED_EVIDENCE_UNAVAILABLE"

_NOT_FOUND = frozenset({
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
})
_CONFLICT = frozenset({
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_NOT_VERIFIED,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_NO_ARTIFACT,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_SIZE_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_PAGE_COUNT_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_GEOMETRY_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_VERSION_MISSING,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
    welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE,
})


@dataclasses.dataclass(frozen=True)
class WeldedEvidenceReadOutcome:
    """One metadata read: a response, or a named refusal with the status it maps to."""
    response: dict | None
    status_code: int
    refusal: str | None = None
    reason: str | None = None


@dataclasses.dataclass(frozen=True)
class WeldedEvidenceArtifactOutcome:
    """One artifact read: the exact verified PDF bytes, or a named refusal."""
    content: bytes | None
    filename: str | None
    status_code: int
    refusal: str | None = None
    reason: str | None = None


_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def welded_evidence_filename(package_id: str, review_revision: int) -> str:
    """A safe, deterministic download filename for this record.

    Every character outside a conservative ASCII filename set is replaced, and the token is
    bounded. The caller-supplied package id therefore cannot inject a path separator, a
    quote, a newline or a second filename into the Content-Disposition header.
    """
    token = _UNSAFE_FILENAME.sub("_", str(package_id)).strip("._")[:80] or "connection"
    return f"welded-review-evidence-{token}-rev{int(review_revision)}.pdf"


def _status_for(refused) -> int:
    """The status a welded-evidence refusal is answered with, by its own code.

    A missing record/revision/connection is 404. A record that exists but is no longer
    consistent is 409. A malformed identity is 422. A store that cannot answer is 503.
    """
    if refused.code in _NOT_FOUND:
        return 404
    if refused.code == welded_evidence_contract.WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY:
        return 422
    if refused.code == welded_evidence_contract.WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE:
        return 503
    if refused.code == \
            welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE:
        return 503
    return 409


def _response(reconstructed) -> dict:
    """The authorized reviewer's view of one reconstructed evidence record.

    It returns the exact artifact IDENTITY and every verification check. It does not return
    the stored PDF bytes or any local path: the bytes were read and rechecked to produce this
    answer, and serving them is a separate surface. It is review evidence only — never an
    acceptance, an approval or a fabrication deliverable.
    """
    evidence = reconstructed.evidence
    verification = reconstructed.drawing_verification
    return {
        "project_id": evidence.project_id,
        "review_revision": evidence.review_revision,
        "review_package_id": evidence.review_package_id,
        "review_instance_id": evidence.review_instance_id,
        "reviewer_id": evidence.reviewer_id,
        "recorded_at": evidence.recorded_at,
        "artifact": {
            "sha256": evidence.artifact_sha256,
            "size_bytes": evidence.artifact_size_bytes,
            "page_count": evidence.artifact_page_count,
            "format": "pdf",
            "media_type": "application/pdf",
        },
        "topology": evidence.topology,
        "generator_version": evidence.generator_version,
        "verifier_version": evidence.verifier_version,
        "specification": dict(evidence.welded_specification),
        "geometry": dict(evidence.geometry),
        "verification": {
            "verified": bool(getattr(verification, "verified", False)),
            "geometry_checks": list(reconstructed.geometry_checks),
            "dispatch_checks": list(reconstructed.dispatch_checks),
            "drawing_checks": list(reconstructed.drawing_checks),
        },
        "statement": (
            "Read-only welded review evidence for the exact recorded revision. "
            "This is NOT engineering approval and NOT fabrication readiness."
        ),
    }


def _section_matcher_for_welded_evidence():
    """The section matcher seam, imported on use — constructing it performs a catalogue read."""
    from app.production_connection_review import section_matcher_for_review

    return section_matcher_for_review()


def _production_member_context_resolver():
    """M66 — the ONE revision-bound member-context resolver both read surfaces use.

    It is invoked ONLY by the repository and ONLY for SHS_PFC_TEE. It supplies the same
    `SectionMatcher` seam the review routes use and delegates the binding to
    `revision_bound_member_context`, which compares the revision's own recorded evidence
    identity before returning any member row. No current row is substituted for a historical
    one, and a decision recorded after the evidence revision is not applied.
    """
    def resolve(*, project_id, review_revision, review_instance_id, snapshot):
        from app.production_review.welded_member_context import (
            WELDED_MEMBER_CONTEXT_STALE,
            WeldedMemberContextRefused,
            revision_bound_member_context,
        )

        try:
            matcher = _section_matcher_for_welded_evidence()
        except Exception as error:  # noqa: BLE001 — a catalogue that cannot answer is 503
            raise welded_evidence_contract.WeldedReviewEvidenceRefused(
                welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE,
                "the section catalogue matcher could not be constructed "
                f"({type(error).__name__}); no current catalogue is substituted for the "
                "recorded revision.",
            ) from error
        try:
            return revision_bound_member_context(
                project_id=project_id,
                review_revision=review_revision,
                snapshot=snapshot,
                section_matcher=matcher,
            )
        except WeldedMemberContextRefused as refused:
            code = (
                welded_evidence_contract.WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_STALE
                if refused.code == WELDED_MEMBER_CONTEXT_STALE
                else welded_evidence_contract
                .WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE
            )
            raise welded_evidence_contract.WeldedReviewEvidenceRefused(
                code, refused.detail) from refused

    return resolve


def _reconstruct(
    project_id: str,
    review_revision: int,
    package_id: str,
    reviewer_id: str | None,
    *,
    member_rows=None,
    member_placements=None,
    section_matcher=None,
    member_context_resolver=None,
):
    """Run the ONE M51A reconstruction, returning (result, None) or (None, refusal).

    Both public readers below use this exact call: there is no second verification path and
    no second repository. For SHS_PFC_TEE the same call receives the revision-bound context
    resolver; T_JOINT_90 never invokes it.

    `reviewer_id` (M1.1.1) is OPTIONAL. When supplied, it binds the record to that exact
    reviewer — used by callers/tests that want the historical strict identity check. The
    production workspace read passes None, because any authenticated workspace member may
    read evidence recorded by another member; the record's own reviewer id is still read,
    returned verbatim and never inferred or re-labelled.
    """
    resolver = member_context_resolver or _production_member_context_resolver()
    try:
        return welded_evidence_store.reconstruct_project_welded_evidence(
            project_id,
            review_revision,
            package_id,
            expected_reviewer_id=reviewer_id,
            member_rows=member_rows,
            member_placements=member_placements,
            section_matcher=section_matcher,
            member_context_resolver=resolver,
        ), None
    except welded_evidence_contract.WeldedReviewEvidenceRefused as refused:
        return None, (
            _status_for(refused), refused.code, refused.detail,
        )
    except Exception:
        # No exception text is returned: a store or reconstruction failure is stated as
        # unavailable, with no local path, SQL, credential or unrelated record in it.
        return None, (
            503,
            WELDED_EVIDENCE_UNAVAILABLE,
            "the welded review evidence could not be read or reconstructed.",
        )


def read_welded_review_evidence(
    project_id: str,
    review_revision: int,
    package_id: str,
    reviewer_id: str | None,
    *,
    member_rows=None,
    member_placements=None,
    section_matcher=None,
    member_context_resolver=None,
) -> WeldedEvidenceReadOutcome:
    """Reconstruct one record and return its metadata response or its named refusal.

    The caller has ALREADY authenticated the reviewer and authorized the project. Under
    M1.1.1 the project authorization is workspace-wide, so `reviewer_id` is optional:
    None means "do not bind the record to the caller" (the workspace read), while a value
    keeps the historical strict binding. It never authorizes, never claims and never
    writes. SHS/PFC context is supplied by the same revision-bound resolver as the
    artifact reader (or by the caller for an isolated test).
    """
    reconstructed, refusal = _reconstruct(
        project_id, review_revision, package_id, reviewer_id,
        member_rows=member_rows, member_placements=member_placements,
        section_matcher=section_matcher,
        member_context_resolver=member_context_resolver)
    if refusal is not None:
        status_code, code, reason = refusal
        return WeldedEvidenceReadOutcome(
            response=None, status_code=status_code, refusal=code, reason=reason)
    return WeldedEvidenceReadOutcome(response=_response(reconstructed), status_code=200)


def read_welded_review_evidence_artifact(
    project_id: str,
    review_revision: int,
    package_id: str,
    reviewer_id: str | None,
    *,
    member_rows=None,
    member_placements=None,
    section_matcher=None,
    member_context_resolver=None,
) -> WeldedEvidenceArtifactOutcome:
    """Return the EXACT verified PDF bytes, or the same named refusal as the metadata read.

    The bytes are the `artifact_bytes` of the reconstruction's evidence record, which is
    produced only after the SHA/size/page, persisted-answer, geometry and drawing checks have
    all passed. Nothing here writes, uploads or serves a storage path. The metadata and
    artifact readers call the SAME `_reconstruct`, so the same revision-bound context and
    verifier decision govern both. `reviewer_id` is optional under M1.1.1 for the same
    workspace-read reason as the metadata reader.
    """
    reconstructed, refusal = _reconstruct(
        project_id, review_revision, package_id, reviewer_id,
        member_rows=member_rows, member_placements=member_placements,
        section_matcher=section_matcher,
        member_context_resolver=member_context_resolver)
    if refusal is not None:
        status_code, code, reason = refusal
        return WeldedEvidenceArtifactOutcome(
            content=None, filename=None, status_code=status_code,
            refusal=code, reason=reason,
        )
    evidence = reconstructed.evidence
    return WeldedEvidenceArtifactOutcome(
        content=evidence.artifact_bytes,
        filename=welded_evidence_filename(
            evidence.review_package_id, evidence.review_revision),
        status_code=200,
    )
