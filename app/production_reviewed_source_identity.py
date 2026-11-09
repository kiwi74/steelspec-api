"""STAGE 51K6 — THE REVIEWED WORKFLOW'S SOURCE IDENTITY BOUNDARY.

WHAT THIS MODULE IS
===================
The one place that answers two questions Stage 51K5 left open:

  A. PAGE COUNT — is every page a reviewed extraction or a reviewer's supplied
     source evidence cites actually a page of the authoritative document?
  B. DOCUMENT IDENTITY — does the `project_documents` row the reviewed stage
     binding persists agree with the project, the drawing, the revision and the
     server-recorded content hash the decision was made from?

Both questions are answered from values the caller already holds. Nothing here
reads Storage, a database, a credential or a model, and nothing here writes.
The repository read that assembles `ReviewedDocumentIdentity` is the callers'
(the route's or the pipeline's own), made through the module they already use.

THE THREE IDENTITIES STAY DISTINCT
==================================
  * the `project_documents` row id      — WHICH recorded document this is;
  * the recorded content SHA-256 (J61)  — the document's server-recorded bytes;
  * the reviewed artifact's own SHA-256 — the generated drawing's bytes.

This module compares the first two and the page numbers that cite them. It never
compares, substitutes or derives the third. A matching document identity is NOT
a claim that the source bytes were re-read here: that is the 51K3/51K4 seam's
job, and this module deliberately does not repeat it.

FAIL-CLOSED, WITHOUT FABRICATION
================================
A document that is NAMED must have a row of this project, a proven page count
before any page is bounded, and a content hash that agrees with the collection's
recorded hash whenever both are stated. An UNSCOPED workflow (no document
named) is left exactly as it was: no document id is fabricated, no row is read,
and no page is bounded against a count no record supplied.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "REVIEWED_SOURCE_DOCUMENT_UNKNOWN",
    "REVIEWED_SOURCE_DOCUMENT_PROJECT_MISMATCH",
    "REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH",
    "REVIEWED_SOURCE_DOCUMENT_REVISION_MISMATCH",
    "REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT",
    "REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN",
    "REVIEWED_SOURCE_PAGE_OUT_OF_RANGE",
    "ReviewedDocumentIdentity",
    "document_identity_from_row",
    "document_identity_from_documents",
    "reviewed_page_failure",
    "reviewed_source_identity_failure",
    "authoritative_page_count",
]

REVIEWED_SOURCE_DOCUMENT_UNKNOWN = "REVIEWED_SOURCE_DOCUMENT_UNKNOWN"
REVIEWED_SOURCE_DOCUMENT_PROJECT_MISMATCH = (
    "REVIEWED_SOURCE_DOCUMENT_PROJECT_MISMATCH")
REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH = "REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH"
REVIEWED_SOURCE_DOCUMENT_REVISION_MISMATCH = (
    "REVIEWED_SOURCE_DOCUMENT_REVISION_MISMATCH")
REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT = "REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT"
REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN = "REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN"
REVIEWED_SOURCE_PAGE_OUT_OF_RANGE = "REVIEWED_SOURCE_PAGE_OUT_OF_RANGE"

_SHA256_HEX = frozenset("0123456789abcdef")


@dataclasses.dataclass(frozen=True)
class ReviewedDocumentIdentity:
    """One `project_documents` row, as the records state it — nothing inferred.

    `page_count` is the DOCUMENT row's own count. It is None when the row states
    none or states something that is not a positive whole number; a drawing row's
    count is never substituted for it. `drawing_ids` are the drawings the project's
    own records link to this document — an empty tuple means no link was read, not
    that no drawing exists.
    """

    document_id: str
    project_id: str | None
    page_count: int | None
    content_sha256: str | None
    revision_label: str | None
    drawing_ids: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "project_id": self.project_id,
            "page_count": self.page_count,
            "content_sha256": self.content_sha256,
            "revision_label": self.revision_label,
            "drawing_ids": list(self.drawing_ids),
        }


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _page_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _sha256(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    lowered = value.strip().lower()
    if len(lowered) != 64 or any(character not in _SHA256_HEX for character in lowered):
        return None
    return lowered


def document_identity_from_row(
    row: Mapping[str, Any],
    *,
    document_id: str | None = None,
    drawing_ids: Iterable[str] = (),
) -> ReviewedDocumentIdentity | None:
    """The identity one document row states, or None when it is not a document row.

    The row's own `id` must be a non-empty string; a row without one is not a
    document and is never given an identity from the caller's argument. When
    `document_id` is supplied it must equal the row's id — a caller that hands in
    a row about a different document gets None rather than a merged identity.
    """
    if not isinstance(row, Mapping):
        return None
    row_id = _text(row.get("id"))
    if row_id is None:
        return None
    if document_id is not None and _text(document_id) != row_id:
        return None
    linked = tuple(
        sorted({_text(value) for value in drawing_ids if _text(value) is not None}))
    return ReviewedDocumentIdentity(
        document_id=row_id,
        project_id=_text(row.get("project_id")),
        page_count=_page_count(row.get("page_count")),
        content_sha256=_sha256(row.get("content_sha256")),
        revision_label=_text(row.get("revision_label")),
        drawing_ids=linked,
    )


def document_identity_from_documents(
    documents: Sequence[Mapping[str, Any]],
    *,
    project_id: str,
    document_id: str,
    drawing_ids: Iterable[str] = (),
) -> ReviewedDocumentIdentity | None:
    """The identity of `document_id` among THIS project's own document rows.

    There is no lookup by bare id: a row of another project is not reachable, so
    the cross-project case is structurally impossible here rather than compared
    and rejected. The project is checked on the row too, because a store that
    returned a foreign row is not one whose answer this module may use.
    """
    wanted = _text(document_id)
    if wanted is None:
        return None
    for row in documents or ():
        if not isinstance(row, Mapping) or _text(row.get("id")) != wanted:
            continue
        row_project = _text(row.get("project_id"))
        if row_project is not None and row_project != project_id:
            return None
        return document_identity_from_row(
            row, document_id=wanted, drawing_ids=drawing_ids)
    return None


def authoritative_page_count(identity: ReviewedDocumentIdentity | None) -> int | None:
    """The document row's own page count, or None when it states none."""
    return None if identity is None else identity.page_count


def reviewed_page_failure(
    page: Any,
    *,
    identity: ReviewedDocumentIdentity | None,
    subject: str,
) -> str | None:
    """Why ONE cited page is not a page of the authoritative document, or None.

    The count is the DOCUMENT row's. An unproven count is a failure, not a
    wildcard: a page cannot be accepted as "within the document" when no record
    states how long the document is. A malformed or non-positive page is a
    failure for the same reason.
    """
    if page is None:
        return None
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        return (
            f"{REVIEWED_SOURCE_PAGE_OUT_OF_RANGE}: {subject} cites {page!r}, which is not a "
            "positive whole page number")
    count = authoritative_page_count(identity)
    if count is None:
        return (
            f"{REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN}: {subject} cites page {page}, but the "
            "authoritative document row states no established page count")
    if page > count:
        return (
            f"{REVIEWED_SOURCE_PAGE_OUT_OF_RANGE}: {subject} cites page {page}, but the "
            f"authoritative document records {count} page(s)")
    return None


def reviewed_source_identity_failure(
    *,
    project_id: str,
    document_id: str | None,
    identity: ReviewedDocumentIdentity | None,
    collection_source_sha256: Any = None,
    recorded_pages: Sequence[Any] = (),
    supplied_pages: Sequence[Any] = (),
    recorded_drawing_ids: Sequence[Any] = (),
    recorded_revision: Any = None,
    supplied_revision: Any = None,
) -> str | None:
    """Why the reviewed source identity does not hold together, or None.

    `document_id` is the document the review is scoped to. When it is None the
    workflow is UNSCOPED and this function returns None: the legitimate unscoped
    workflow is preserved and no document id is fabricated for it.

    When it is named, every stated fact must agree:

      * the identity exists and is THAT document of THAT project;
      * the collection's server-recorded SHA-256 equals the document row's hash
        (when both state one);
      * every recorded drawing is linked to that document (when links were read);
      * the recorded source revision equals the document row's revision label
        (when both state one);
      * every recorded and supplied page is a page of the document.

    Every failure is a single named reason, so a caller can answer it as itself
    rather than as a generic refusal.
    """
    if document_id is None:
        return None
    if identity is None:
        return (
            f"{REVIEWED_SOURCE_DOCUMENT_UNKNOWN}: document {document_id!r} has no "
            f"project_documents row of project {project_id!r}, so nothing can be bound to it")
    if identity.document_id != document_id:
        return (
            f"{REVIEWED_SOURCE_DOCUMENT_UNKNOWN}: the supplied identity names "
            f"{identity.document_id!r}, not the addressed document {document_id!r}")
    if identity.project_id is not None and identity.project_id != project_id:
        return (
            f"{REVIEWED_SOURCE_DOCUMENT_PROJECT_MISMATCH}: document {document_id!r} belongs "
            f"to project {identity.project_id!r}, not {project_id!r}")

    recorded_hash = _sha256(collection_source_sha256)
    if recorded_hash is not None and identity.content_sha256 is not None \
            and recorded_hash != identity.content_sha256:
        return (
            f"{REVIEWED_SOURCE_DOCUMENT_HASH_MISMATCH}: the review's recorded source "
            f"SHA-256 {recorded_hash} is not document {document_id!r}'s "
            f"{identity.content_sha256}")

    if identity.drawing_ids:
        known = set(identity.drawing_ids)
        for drawing_id in recorded_drawing_ids:
            text = _text(drawing_id)
            if text is not None and text not in known:
                return (
                    f"{REVIEWED_SOURCE_DRAWING_NOT_IN_DOCUMENT}: drawing {text!r} is not "
                    f"linked to document {document_id!r} by this project's records")

    document_revision = _text(identity.revision_label)
    for subject, revision in (
        ("the recorded extraction", recorded_revision),
        ("the supplied source evidence", supplied_revision),
    ):
        stated = _text(revision)
        if stated is not None and document_revision is not None \
                and stated != document_revision:
            return (
                f"{REVIEWED_SOURCE_DOCUMENT_REVISION_MISMATCH}: the revision "
                f"{subject} states ({stated!r}) is not document {document_id!r}'s "
                f"{document_revision!r}")

    for subject, pages in (
        ("the recorded extraction", recorded_pages),
        ("the supplied source evidence", supplied_pages),
    ):
        for page in pages:
            failure = reviewed_page_failure(page, identity=identity, subject=subject)
            if failure is not None:
                return failure
    return None


def pages_of(value: Any) -> tuple[int, ...]:
    """Every whole page number in a scalar or sequence, verbatim (test helper).

    Exposed because both the review route and the extraction pipeline need the
    same reading of "a cited page": a value that is not a positive whole number
    is kept as-is so `reviewed_page_failure` can refuse it by name.
    """
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    if isinstance(value, Mapping):
        return ()
    return (value,)
