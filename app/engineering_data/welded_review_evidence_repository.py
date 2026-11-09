"""M51A — TRANSPORT FOR THE WELDED REVIEW-EVIDENCE RECORD.

This module is the ONLY code that writes or reads `public.welded_review_evidence`. It is
transport: the contract, the validation and the reconstruction live in
`app.cad_engine.welded_review_evidence`, and this module neither invents a value nor decides
whether evidence is correct.

ATOMICITY
=========
`persist_review_snapshot_with_welded_evidence` calls ONE RPC,
`record_connection_review_snapshot_with_welded_evidence`, which delegates to the existing
review-snapshot writer and then inserts the evidence row in the same transaction. There is no
second call, no follow-up write and no compensating delete: either the revision and its
evidence both commit, or neither does.

WHAT IT NEVER DOES
==================
No fabrication-bucket write, no `projects.fab_drawings_pdf_path` update, no acceptance and no
engineering-approval claim. Absence is returned as absence; a missing row is never turned into
an empty evidence record.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from app.cad_engine.welded_review_evidence import (
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE,
    WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE,
    WeldedReviewEvidence,
    WeldedReviewEvidenceRefused,
    reconstruct_welded_review_evidence,
)
from app.cad_engine.welded_shs_pfc_spec import JOINT_SHS_PFC_TEE
from app.engineering_data import connection_review_repository as review_store

__all__ = [
    "WELDED_EVIDENCE_WRITER_FUNCTION",
    "WELDED_EVIDENCE_READER_FUNCTION",
    "WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE",
    "StoredWeldedReviewEvidence",
    "persist_review_snapshot_with_welded_evidence",
    "load_welded_review_evidence",
    "reconstruct_project_welded_evidence",
]

WELDED_EVIDENCE_WRITER_FUNCTION = "record_connection_review_snapshot_with_welded_evidence"
WELDED_EVIDENCE_READER_FUNCTION = "read_welded_review_evidence"


@dataclasses.dataclass(frozen=True)
class StoredWeldedReviewEvidence:
    """One evidence row plus the project owner the read RPC returned beside it."""
    evidence: WeldedReviewEvidence
    project_owner_id: str | None


def _welded_refusal_from(exc: Exception) -> WeldedReviewEvidenceRefused | None:
    """A `WELDED_EVIDENCE_REFUSED_*` raised by the RPC, preserved verbatim, or None."""
    fields = review_store._error_fields(exc)  # noqa: SLF001 — same package's transport seam
    message = fields.get("message", "")
    if message.startswith("WELDED_EVIDENCE_REFUSED_"):
        return WeldedReviewEvidenceRefused(message.split(":", 1)[0], message)
    return None


def _raise_write_refusal(exc: Exception) -> None:
    """Translate one failed RPC write into the named refusal it is, or re-raise it."""
    welded = _welded_refusal_from(exc)
    if welded is not None:
        raise welded from exc
    snapshot = review_store._refusal_from(exc)  # noqa: SLF001
    if snapshot is not None:
        raise snapshot from exc
    raise exc


def persist_review_snapshot_with_welded_evidence(
    snapshot,
    evidence: WeldedReviewEvidence,
    *,
    review_instance_id: str | None,
    client=None,
):
    """Persist one revision and its welded evidence in ONE transaction.

    Returns the snapshot it was given, after the RPC returned. The caller must then read the
    revision back through the ordinary readers if it wants proof of what is stored.
    """
    if not isinstance(snapshot, review_store.ReviewSnapshot):
        raise TypeError(
            f"snapshot must be a ReviewSnapshot (got {type(snapshot).__name__}).")
    if not isinstance(evidence, WeldedReviewEvidence):
        raise TypeError(
            f"evidence must be a WeldedReviewEvidence (got {type(evidence).__name__}).")
    if review_instance_id is None:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_NO_REVIEW_INSTANCE",
            "welded evidence names the review instance it belongs to and is never recorded "
            "against an unnamed picture.",
        )
    instance = review_store._instance_id(review_instance_id)  # noqa: SLF001

    header, items = snapshot.to_rows()
    item_rows = [dict(item) for item in items]
    if evidence.project_id != str(header["project_id"]):
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_PROJECT_MISMATCH",
            f"the evidence belongs to project {evidence.project_id!r}, but this revision is "
            f"for {header['project_id']!r}.",
        )
    if evidence.review_revision != header["review_revision"]:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
            f"the evidence records revision {evidence.review_revision}, but this revision is "
            f"{header['review_revision']}.",
        )
    packages = {row.get("review_package_id") for row in item_rows}
    if evidence.review_package_id not in packages:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_PACKAGE_NOT_IN_REVISION",
            f"package {evidence.review_package_id!r} is not an item of this revision.",
        )
    if evidence.review_instance_id != instance:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_INSTANCE_MISMATCH",
            f"the evidence records instance {evidence.review_instance_id!r}, but this "
            f"revision is being recorded against {instance!r}.",
        )

    params = {
        "p_project_id": header["project_id"],
        "p_review_revision": header["review_revision"],
        "p_evidence_identity": review_store._json_text(header["evidence_identity"]),  # noqa: SLF001
        "p_evidence_run_ids": review_store._json_text(header["evidence_run_ids"]),  # noqa: SLF001
        "p_project_status": header["project_status"],
        "p_items": review_store._json_text(item_rows),  # noqa: SLF001
        "p_welded_evidence": review_store._json_text(evidence.to_rpc_payload()),  # noqa: SLF001
        "p_review_instance_id": instance,
    }
    response = review_store._client(client).rpc(  # noqa: SLF001
        WELDED_EVIDENCE_WRITER_FUNCTION, params)
    try:
        response.execute()
    except Exception as exc:  # noqa: BLE001 — translated to the named refusal it is
        _raise_write_refusal(exc)
    return snapshot


def load_welded_review_evidence(
    project_id: str,
    review_revision: int,
    review_package_id: str,
    *,
    client=None,
) -> StoredWeldedReviewEvidence | None:
    """One connection's evidence at one revision, or None when none is recorded."""
    project = review_store._project_id(project_id)  # noqa: SLF001
    if not isinstance(review_revision, int) or isinstance(review_revision, bool):
        raise TypeError("review_revision must be an int.")
    if not isinstance(review_package_id, str) or not review_package_id.strip():
        raise ValueError("review_package_id must be a non-empty string.")
    response = review_store._client(client).rpc(  # noqa: SLF001
        WELDED_EVIDENCE_READER_FUNCTION,
        {
            "p_project_id": project,
            "p_review_revision": review_revision,
            "p_review_package_id": review_package_id,
        },
    )
    try:
        executed = response.execute()
    except Exception as exc:  # noqa: BLE001 — a store that cannot answer is named
        fields = review_store._error_fields(exc)  # noqa: SLF001
        if fields.get("code") in {"PGRST202", "42883"}:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE,
                "the welded review-evidence reader is not present in this database; the "
                "M51A migration has not been applied.",
            ) from exc
        raise
    rows = review_store._rows(executed)  # noqa: SLF001
    if not rows:
        return None
    row = rows[0]
    return StoredWeldedReviewEvidence(
        evidence=WeldedReviewEvidence.from_read_row(row),
        project_owner_id=(
            None if row.get("project_owner_id") is None
            else str(row.get("project_owner_id"))),
    )


def reconstruct_project_welded_evidence(
    project_id: str,
    review_revision: int,
    review_package_id: str,
    *,
    review_instance_id: str | None = None,
    expected_reviewer_id: str | None = None,
    client=None,
    member_rows=None,
    member_placements=None,
    section_matcher=None,
    member_context_resolver=None,
):
    """Load one record and recheck it against its revision's persisted review answer.

    `member_rows`/`member_placements`/`section_matcher` are the project member context. The
    T_JOINT_90 path does not need them; SHS_PFC_TEE reconstruction does, and refuses with
    `WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT` when they are absent.

    `member_context_resolver` (M66) is the ONE revision-bound composition for the SHS/PFC
    path: when the context is not supplied directly, it is called with the evidence's own
    review revision and recorded snapshot. It must return an object carrying `member_rows`,
    `member_placements` and `section_matcher`; a resolver that cannot bind the context to the
    revision raises, and the reconstruction refuses. The resolver is never called for
    T_JOINT_90, so the existing path is unchanged.
    """
    stored = load_welded_review_evidence(
        project_id, review_revision, review_package_id, client=client,
    )
    if stored is None:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE",
            f"no welded review evidence is recorded for project {project_id!r}, revision "
            f"{review_revision}, package {review_package_id!r}.",
        )
    evidence = stored.evidence
    # M66 — the revision is checked BEFORE any member-context read. A record stored at another
    # revision is not this revision, so it is never reconstructed from today's context merely
    # because the context happens to be available.
    if evidence.review_revision != review_revision:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
            f"the stored evidence records revision {evidence.review_revision}, not the "
            f"requested {review_revision}; a record is never reconstructed against another "
            "revision's member context.",
        )

    # The evidence names its instance; read the snapshot in THAT instance's chain. A revision
    # from another picture is not the revision this evidence belongs to.
    snapshot = review_store.load_review_snapshot(  # noqa: SLF001
        project_id,
        review_revision,
        review_instance_id=evidence.review_instance_id,
        client=client,
    )
    if snapshot is None:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
            f"the evidence names project {project_id!r}, revision {review_revision}, but that "
            "revision is not recorded in its review instance.",
        )
    item = next(
        (candidate for candidate in snapshot.items
         if candidate.review_package_id == review_package_id),
        None,
    )
    if item is None:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH",
            f"package {review_package_id!r} is not an item of revision {review_revision}.",
        )

    # The visible review state and the dedicated evidence must describe the same outcome:
    # REVIEW (never AUTO), GENERATED, VERIFIED. A snapshot that says otherwise is not this
    # evidence's revision.
    if item.decision != "REVIEW" or item.output_status != "GENERATED" \
            or item.verification_status != "VERIFIED":
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
            "the recorded review item is "
            f"decision={item.decision!r}, output={item.output_status!r}, "
            f"verification={item.verification_status!r}; the welded evidence belongs to a "
            "REVIEW / GENERATED / VERIFIED revision only.",
        )

    answer = None
    for task in item.tasks:
        if task.get("answer_type") == "WELDED_JOINT_VALUE":
            resolution = task.get("resolution")
            if isinstance(resolution, Mapping):
                answer = resolution.get("answer")
            break
    if answer is None:
        raise WeldedReviewEvidenceRefused(
            "WELDED_EVIDENCE_REFUSED_MISSING_REVIEW_ANSWER",
            f"revision {review_revision} records no WELDED_JOINT_VALUE answer for package "
            f"{review_package_id!r}; the stored evidence is never matched to an inferred "
            "specification.",
        )

    # M66 — THE SHS/PFC CONTEXT, BOUND TO THIS REVISION. The recorded topology decides: the
    # T_JOINT_90 path never asks for context and is unchanged. For SHS_PFC_TEE the existing
    # reconstruction requires member rows, placements and a matcher; when the caller supplied
    # none (the production read routes), the ONE resolver composes them from the revision's
    # own recorded evidence identity. A resolver that cannot bind them raises, and nothing is
    # reconstructed from current mutable geometry.
    if evidence.topology == JOINT_SHS_PFC_TEE and (
            member_rows is None or member_placements is None or section_matcher is None):
        if member_context_resolver is None:
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
                "reconstructing an SHS/PFC weld needs the project member rows, placements and "
                "section matcher; no revision-bound member-context resolver was supplied, and "
                "current geometry is never substituted for the recorded revision.",
            )
        try:
            context = member_context_resolver(
                project_id=project_id,
                review_revision=review_revision,
                review_instance_id=evidence.review_instance_id,
                snapshot=snapshot,
            )
        except WeldedReviewEvidenceRefused:
            raise
        except Exception as error:  # noqa: BLE001 — an unassembled context is unavailable
            raise WeldedReviewEvidenceRefused(
                WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT_UNAVAILABLE,
                "the revision-bound member context could not be assembled "
                f"({type(error).__name__}); nothing was reconstructed.",
            ) from error
        member_rows = getattr(context, "member_rows", None)
        member_placements = getattr(context, "member_placements", None)
        section_matcher = getattr(context, "section_matcher", None)

    return reconstruct_welded_review_evidence(
        evidence,
        persisted_answer=answer,
        expected_project_id=project_id,
        expected_review_revision=review_revision,
        expected_review_package_id=review_package_id,
        expected_review_instance_id=review_instance_id,
        expected_reviewer_id=expected_reviewer_id,
        # M1.1.1 — TWO READER MODES. When a caller explicitly binds a reviewer id, the
        # historical single-user rule still applies and the record's reviewer must be the
        # project owner. The production workspace read binds NO caller, because the person
        # reading the evidence need not be the person who recorded it; in that mode the
        # recorded reviewer is AUDIT IDENTITY, returned verbatim, not an access predicate.
        # Every other check (project, revision, package, instance, SHA, size, page,
        # geometry and drawing) is unconditional and unchanged.
        project_owner_id=(
            stored.project_owner_id if expected_reviewer_id is not None else None),

        member_rows=member_rows,
        member_placements=member_placements,
        section_matcher=section_matcher,
    )
