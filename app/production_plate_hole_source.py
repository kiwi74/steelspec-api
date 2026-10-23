"""J63G2 (Stage 3F) — THE PRODUCTION ROUTE THAT RECORDS A PLATE-HOLE SOURCE OBSERVATION.

WHAT THIS IS
============
One authenticated, project-authorized write route:

    POST /production/review/{project_id}/plate-hole-source-evidence

It records ONE transcription of what a specific drawing page states about ONE plate's hole chain —
the chain, its competing dimensions, and whether a datum end is stated — and nothing else. It
TRANSCRIBES; it does not decide (the datum decision is J63G2's own store) and it does not approve
(the source's stated issue status is recorded as a fact, and `FOR_APPROVAL` is never an approval).

WHAT IT COMPOSES, IN ORDER (every step an existing authority)
=============================================================
    AUTH              app/main.py (`require_reviewer`)
    AUTHORIZATION     app/main.py (`_authorized_project`)
    BODY PARSE        this module — strict, and the FIRST thing that runs
    SHAPE RULES       app.cad_engine.plate_hole_source_evidence (`validate_source_evidence`)
    CLAIM             app.production_review.project_review_claim (J44) — liveness
    PLATE KNOWN       the project's own member rows (a plate nobody has cannot be observed)
    DOCUMENT OWNED    the project's own documents — evidence from another project is refused
    REVISION ALLOC    the NEXT `evidence_revision` for this source location, computed from the rows
    WRITE             app.engineering_data.plate_hole_source_evidence_repository (one row)
    CLAIM RELEASE     J44

REVISION ALLOCATION IS SERVER-SIDE, AND THE CLAIM MAKES IT SAFE. A correction is a NEW row at a
HIGHER `evidence_revision`, so the route reads the existing revisions FOR THIS SOURCE LOCATION and
writes the next one. The client never supplies a revision (it is a server-owned field, refused if
named), and the J44 claim serialises writers for the project, so two concurrent requests cannot both
compute the same next revision; the table's unique key refuses a duplicate outright if they ever did.
An earlier observation is never overwritten — the history is append-only.

THE BODY CARRIES ONLY THE OBSERVATION. `project_id`, the recorder, the `evidence_revision` and the
timestamp are SERVER-CONTROLLED. A body naming any of them is REFUSED rather than quietly corrected.

WHAT THE ROUTE DOES NOT DO. It builds no geometry, draws nothing, places no hole, decides no datum
and takes no gate decision. Recording an observation clears NO gate; whether the evidence supports a
datum decision is a separate, later question.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.plate_hole_datum import CHAIN_AXES
from app.cad_engine.plate_hole_source_evidence import validate_source_evidence
from app.engineering_data.plate_hole_source_evidence_repository import (
    PlateHoleSourceEvidenceRefused,
    read_plate_hole_source_evidence,
    record_plate_hole_source_evidence as _record_observation,
)

__all__ = [
    "ROUTE_PATH",
    "INPUT_REFUSED_NOT_A_MAPPING",
    "INPUT_REFUSED_UNKNOWN_FIELD",
    "INPUT_REFUSED_SERVER_OWNED_FIELD",
    "INPUT_REFUSED_MISSING_FIELD",
    "INPUT_REFUSED_INVALID_FIELD",
    "REFUSED_PLATE_UNKNOWN",
    "REFUSED_DOCUMENT_NOT_OWNED",
    "REFUSED_DUPLICATE",
    "REFUSED_CLAIM",
    "REFUSED_CLAIM_UNAVAILABLE",
    "REFUSED_STORE_UNAVAILABLE",
    "PlateHoleSourceRouteRefused",
    "parse_evidence_body",
    "record_source_observation",
]

#: The route this module composes, declared here so "which path records an observation" has one answer.
ROUTE_PATH = "/production/review/{project_id}/plate-hole-source-evidence"

INPUT_REFUSED_NOT_A_MAPPING = "PLATE_HOLE_SOURCE_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "PLATE_HOLE_SOURCE_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "PLATE_HOLE_SOURCE_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_MISSING_FIELD = "PLATE_HOLE_SOURCE_INPUT_REFUSED_MISSING_FIELD"
INPUT_REFUSED_INVALID_FIELD = "PLATE_HOLE_SOURCE_INPUT_REFUSED_INVALID_FIELD"

REFUSED_PLATE_UNKNOWN = "PLATE_HOLE_SOURCE_REFUSED_PLATE_UNKNOWN"
REFUSED_DOCUMENT_NOT_OWNED = "PLATE_HOLE_SOURCE_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_DUPLICATE = "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"
REFUSED_CLAIM = "PLATE_HOLE_SOURCE_REFUSED_CLAIM"
#: The project's review CLAIM SERVICE could not be reached at all — a transport failure, or the
#: claim function absent from the deployment. Deliberately DISTINCT from a named claim refusal: an
#: active claim is a fact about the project (409), while this is the service being unavailable
#: (503). Nothing is recorded on this path.
REFUSED_CLAIM_UNAVAILABLE = "PLATE_HOLE_SOURCE_REFUSED_CLAIM_UNAVAILABLE"
REFUSED_STORE_UNAVAILABLE = "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE"

#: Fields a caller MAY send — the transcription itself.
_CLIENT_FIELDS = (
    "plate_mark", "document_id", "page_number", "chain_axis", "plate_dimension_mm", "chain_mm",
    "provenance", "issue_status", "competing_dimensions_mm", "datum_end", "drawing_number",
    "revision_label", "content_sha256",
)
#: Fields the SERVER owns. A body naming any of them is refused, not ignored. `evidence_revision` is
#: here on purpose: a correction's revision is ALLOCATED by the route, never supplied by a client.
_SERVER_FIELDS = (
    "project_id", "recorded_by", "evidence_revision", "id", "evidence_id", "recorded_at",
)
_REQUIRED = ("plate_mark", "document_id", "page_number", "chain_axis", "plate_dimension_mm",
             "chain_mm", "provenance")


class PlateHoleSourceRouteRefused(ValueError):
    """A refusal, named by its own code so the caller can branch on it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_evidence_body(body: Any) -> dict[str, Any]:
    """The request body as the fields this route accepts, or a stated refusal.

    Strict in both directions: an unknown field and a server-owned field are both refused, because a
    request that tries to name the recorder, the revision or the project is answered rather than
    quietly corrected.
    """
    if not isinstance(body, Mapping):
        raise PlateHoleSourceRouteRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body must be an object (got {type(body).__name__}).",
        )
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise PlateHoleSourceRouteRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request names field(s) the server owns: {owned}. The project, the recorder, the "
            "revision and the timestamp are decided by the server, never by a request.",
        )
    unknown = sorted(named - set(_CLIENT_FIELDS))
    if unknown:
        raise PlateHoleSourceRouteRefused(
            INPUT_REFUSED_UNKNOWN_FIELD, f"the request names unknown field(s): {unknown}.")
    missing = sorted(name for name in _REQUIRED if name not in body)
    if missing:
        raise PlateHoleSourceRouteRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request is missing required field(s): {missing}.",
        )
    for name in ("plate_mark", "document_id", "chain_axis", "provenance"):
        value = body.get(name)
        if not isinstance(value, str) or not value.strip():
            raise PlateHoleSourceRouteRefused(
                INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.")
    if body["chain_axis"] not in CHAIN_AXES:
        raise PlateHoleSourceRouteRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"chain_axis must be one of {list(CHAIN_AXES)} (got {body['chain_axis']!r}).",
        )
    return {name: body.get(name) for name in _CLIENT_FIELDS}


def _default_store():
    from app.engineering_data import repository as project_store

    return project_store


def _default_claims():
    from app.production_review import project_review_claim

    return project_review_claim


def _next_revision(rows, plate_mark: str, chain_axis: str, document_id: str, page_number) -> int:
    """The NEXT `evidence_revision` for this source location, from the rows already recorded."""
    revisions: list[int] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        if (row.get("plate_mark") != plate_mark or row.get("chain_axis") != chain_axis
                or row.get("document_id") != document_id or row.get("page_number") != page_number):
            continue
        value = row.get("evidence_revision")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            revisions.append(value)
    return max(revisions) + 1 if revisions else 1


def record_source_observation(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    evidence=None,
    client=None,
) -> Mapping[str, Any]:
    """Record one source observation, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline: `store` (the project's member rows and
    documents), `claims` (J44), `evidence` (the source-evidence repository module) and `client` (the
    database client the reads and the write use). The caller has already authenticated and authorized
    this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_evidence_body(body)

    # Shape rules first, before any read or write: an observation that does not hold together cannot
    # be built. The document's OWNERSHIP and the plate's MEMBERSHIP are checked below, against the
    # project's own records; the contract itself cannot see those.
    try:
        validate_source_evidence(
            project_id=project_id, plate_mark=values["plate_mark"],
            document_id=values["document_id"], page_number=values["page_number"],
            chain_axis=values["chain_axis"], plate_dimension_mm=values["plate_dimension_mm"],
            chain_mm=values["chain_mm"], provenance=values["provenance"],
            issue_status=values.get("issue_status"),
            competing_dimensions_mm=values.get("competing_dimensions_mm"),
            datum_end=values.get("datum_end"), drawing_number=values.get("drawing_number"),
            revision_label=values.get("revision_label"),
            content_sha256=values.get("content_sha256"),
        )
    except ValueError as invalid:
        raise PlateHoleSourceRouteRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    if evidence is None:
        from app.engineering_data import plate_hole_source_evidence_repository as evidence

    # CLAIM — liveness, and the serialisation that makes server-side revision allocation safe.
    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — a KNOWN claim refusal vs the service failing
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            # A KNOWN claim refusal is a fact about the PROJECT (an active claim, an unknown project,
            # a bad lease). It keeps its own 409 — it is never a 503.
            raise PlateHoleSourceRouteRefused(
                REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        # EVERYTHING ELSE is the claim SERVICE failing to answer — a transport failure, or the claim
        # function missing from the deployment. It is a NAMED service-unavailable refusal (503), not
        # an unhandled 500, and it is never mistaken for a project that is merely busy.
        raise PlateHoleSourceRouteRefused(
            REFUSED_CLAIM_UNAVAILABLE,
            "the project's review claim service could not be reached, so nothing was recorded; "
            "this is NOT a project under an active claim.",
        ) from refused

    try:
        # PLATE KNOWN — the plate must be a member the project actually has.
        marks = {
            row.get("mark") for row in store.member_rows_for_project(project_id)
            if isinstance(row, Mapping)
        }
        if values["plate_mark"] not in marks:
            raise PlateHoleSourceRouteRefused(
                REFUSED_PLATE_UNKNOWN,
                f"plate {values['plate_mark']!r} is not a member of project {project_id!r}; source "
                "evidence names a plate the project actually has.",
            )

        # DOCUMENT OWNED — evidence from another project is refused.
        documents = {
            row.get("id") for row in store.project_documents_for_project(project_id)
            if isinstance(row, Mapping)
        }
        if values["document_id"] not in documents:
            raise PlateHoleSourceRouteRefused(
                REFUSED_DOCUMENT_NOT_OWNED,
                f"document {values['document_id']!r} is not a document of project {project_id!r}; "
                "evidence is only ever the project's own.",
            )

        # REVISION ALLOCATION — the NEXT revision for THIS location, from the store's own rows. An
        # unreadable store is a NAMED refusal, never a silent revision 1.
        existing = evidence.read_plate_hole_source_evidence(
            project_id, plate_mark=values["plate_mark"], chain_axis=values["chain_axis"],
            document_id=values["document_id"], page_number=values["page_number"], client=client)
        if not existing.store_read:
            raise PlateHoleSourceRouteRefused(
                REFUSED_STORE_UNAVAILABLE,
                "the source-evidence store could not be read, so the next revision of this "
                "observation's location cannot be established; nothing was recorded.",
            )
        revision = _next_revision(existing.evidence, values["plate_mark"], values["chain_axis"],
                                  values["document_id"], values["page_number"])

        # WRITE — one row. The database has the last word on the document FK, the uniqueness of
        # (location, revision), the record's own constraints and append-only.
        try:
            return evidence.record_plate_hole_source_evidence(
                project_id,
                plate_mark=values["plate_mark"], document_id=values["document_id"],
                page_number=values["page_number"], chain_axis=values["chain_axis"],
                plate_dimension_mm=values["plate_dimension_mm"], chain_mm=values["chain_mm"],
                provenance=values["provenance"], recorded_by=reviewer,
                evidence_revision=revision,
                issue_status=values.get("issue_status"),
                competing_dimensions_mm=values.get("competing_dimensions_mm") or (),
                datum_end=values.get("datum_end"),
                drawing_number=values.get("drawing_number"),
                revision_label=values.get("revision_label"),
                content_sha256=values.get("content_sha256"),
                client=client,
            )
        except PlateHoleSourceEvidenceRefused as refused:
            code = {
                "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE": REFUSED_DUPLICATE,
                "PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT": REFUSED_DOCUMENT_NOT_OWNED,
                "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE": REFUSED_STORE_UNAVAILABLE,
            }.get(refused.code, refused.code)
            raise PlateHoleSourceRouteRefused(code, refused.detail) from refused
    finally:
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
