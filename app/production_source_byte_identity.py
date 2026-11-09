"""READ AND CHECK THE SOURCE PDF BYTES AGAINST THE RECORDED DOCUMENT HASH.

The document is addressed by the SERVER-RESOLVED `SourceDocumentScope`: its
`storage_path` came from the same `project_documents` row as its `content_sha256`, and
the scope was just re-proven current against the store. This module performs the one
remaining observation: read that object once, hash it, and check it is the PDF the scope
describes.

It never accepts a caller-supplied path, bytes or digest. It reads no database. The
Storage reader is injected (production default wraps `download_from_uploads`), so tests
never touch live Storage.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pypdf import PdfReader

from app.cad_engine.source_byte_identity import (
    SOURCE_BYTE_CLAIM_MATCH,
    SOURCE_BYTE_CLAIM_NOT_ESTABLISHED,
    SOURCE_BYTE_IDENTITY_SCHEMA,
    SOURCE_BYTE_MALFORMED,
    SOURCE_BYTE_MATCH,
    SOURCE_BYTE_MISMATCH,
    SOURCE_BYTE_NON_CLAIMS,
    SOURCE_BYTE_UNAVAILABLE,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

__all__ = [
    "MAX_SOURCE_DOCUMENT_BYTES",
    "SOURCE_BYTE_IDENTITY_MISMATCH",
    "SOURCE_BYTE_IDENTITY_MALFORMED",
    "SOURCE_DOCUMENT_IDENTITY_SCHEMA",
    "SOURCE_DOCUMENT_IDENTITY_UNBOUND",
    "SOURCE_DOCUMENT_IDENTITY_UNPROVEN",
    "SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN",
    "SOURCE_DOCUMENT_PAGES_UNPROVEN",
    "SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE",
    "SOURCE_DOCUMENT_LINEAGE_INCONSISTENT",
    "SOURCE_DOCUMENT_STORAGE_PATH_ABSENT",
    "SOURCE_DOCUMENT_BYTES_UNAVAILABLE",
    "SOURCE_IDENTITY_REFUSALS",
    "SourceByteReadUnavailable",
    "SourceByteIdentityResult",
    "SourceDocumentIdentityRefused",
    "ProjectSourceIdentities",
    "check_source_byte_identity",
    "check_project_source_identities",
    "validate_source_document_identity_block",
    "validate_project_source_identity_block",
]

#: 64 MiB, matching the fabrication-artifact cap and leaving ample headroom over the
#: largest known source (~22 MB). The reader's own total deadline is 900 s.
MAX_SOURCE_DOCUMENT_BYTES = 64 * 1024 * 1024
SOURCE_BYTE_IDENTITY_MISMATCH = "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH"
SOURCE_BYTE_IDENTITY_MALFORMED = "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED"
_PDF_MAGIC = b"%PDF-"


class SourceByteReadUnavailable(Exception):
    """The injected source reader could not return the object's bytes."""


@dataclasses.dataclass(frozen=True)
class SourceByteIdentityResult:
    status: str
    document_id: str
    storage_path: str | None
    recorded_sha256: str | None
    recorded_page_count: int | None
    computed_sha256: str | None
    byte_size: int | None
    page_count: int | None
    page_count_agreement: bool | None
    scoped_pages_present: bool | None
    reading: Mapping[str, Any]
    unavailable_reason: str | None
    refusal_code: str | None
    statement: str
    source_bytes: bytes | None = dataclasses.field(
        default=None, repr=False, compare=False)

    def manifest_block(self) -> dict[str, Any]:
        recorded = {
            "content_sha256": self.recorded_sha256,
            "page_count": self.recorded_page_count,
            "sha_algorithm": "sha256",
        }
        computed = (
            {
                "content_sha256": self.computed_sha256,
                "byte_size": self.byte_size,
                "page_count": self.page_count,
                "sha_algorithm": "sha256",
            }
            if self.status == SOURCE_BYTE_MATCH else None
        )
        return {
            "schema": SOURCE_BYTE_IDENTITY_SCHEMA,
            "status": self.status,
            "document_id": self.document_id,
            "recorded": recorded,
            "computed": computed,
            "page_count_agreement": self.page_count_agreement,
            "scoped_pages_present": self.scoped_pages_present,
            "reading": dict(self.reading),
            "unavailable_reason": self.unavailable_reason,
            "claim": (
                SOURCE_BYTE_CLAIM_MATCH if self.status == SOURCE_BYTE_MATCH
                else SOURCE_BYTE_CLAIM_NOT_ESTABLISHED
            ),
            "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
            "seven_ag_verified": False,
            "engineering_approval": "NOT_GRANTED",
            "fabrication_ready": False,
            "non_claims": list(SOURCE_BYTE_NON_CLAIMS),
        }


def _reading(scope, basis: str) -> dict[str, Any]:
    return {
        "basis": basis,
        "bucket": "uploads",
        "storage_path": getattr(scope, "storage_path", None),
        "reader": "storage_object",
        "page_count_reader": "pdf",
    }


def _unavailable(scope, reason: str, statement: str) -> SourceByteIdentityResult:
    return SourceByteIdentityResult(
        status=SOURCE_BYTE_UNAVAILABLE,
        document_id=scope.document_id,
        storage_path=getattr(scope, "storage_path", None),
        recorded_sha256=getattr(scope, "content_sha256", None),
        recorded_page_count=getattr(scope, "page_count", None),
        computed_sha256=None,
        byte_size=None,
        page_count=None,
        page_count_agreement=None,
        scoped_pages_present=None,
        reading=_reading(scope, "NOT_READ"),
        unavailable_reason=reason,
        refusal_code=None,
        statement=statement,
    )


def _refused(scope, status: str, code: str, statement: str) -> SourceByteIdentityResult:
    return SourceByteIdentityResult(
        status=status,
        document_id=scope.document_id,
        storage_path=getattr(scope, "storage_path", None),
        recorded_sha256=getattr(scope, "content_sha256", None),
        recorded_page_count=getattr(scope, "page_count", None),
        computed_sha256=None,
        byte_size=None,
        page_count=None,
        page_count_agreement=None,
        scoped_pages_present=None,
        reading=_reading(scope, "NOT_READ"),
        unavailable_reason=None,
        refusal_code=code,
        statement=statement,
    )


def _unavailable_reason(error: BaseException) -> str:
    name = type(error).__name__
    if name == "StorageDownloadTooLarge":
        return "TOO_LARGE"
    status = (
        getattr(error, "status", None)
        or getattr(error, "statusCode", None)
        or getattr(error, "code", None)
    )
    if status in (404, "404", "NotFound"):
        return "OBJECT_MISSING"
    return "READ_FAILED"


def check_source_byte_identity(
    scope: Any,
    *,
    reader: Callable[[str], bytes] | None = None,
) -> SourceByteIdentityResult:
    """Read the scope's recorded source object once and check its identity.

    MATCH requires every one of: a server-recorded path; bytes read; non-empty; the
    recorded byte size (when present); the recorded SHA-256; PDF magic; a readable PDF;
    the recorded page count (when present); and every scoped page inside the PDF.
    MISMATCH/MALFORMED are refusals. UNAVAILABLE means the check could not be performed
    and is never reported as a match.
    """
    source_format = getattr(scope, "source_format", None)
    if source_format not in (None, "PDF"):
        return _refused(
            scope, SOURCE_BYTE_MALFORMED, SOURCE_BYTE_IDENTITY_MALFORMED,
            "the recorded document is not a PDF source, so no source-byte identity can "
            "be established.")
    path = getattr(scope, "storage_path", None)
    if not isinstance(path, str) or not path.strip():
        return _unavailable(
            scope, "STORAGE_PATH_ABSENT",
            "the document row carries no usable storage path; the source bytes could "
            "not be checked.")
    if reader is None:
        return _unavailable(
            scope, "READER_NOT_CONFIGURED",
            "no source-document reader is configured; the source bytes could not be "
            "checked.")
    try:
        payload = reader(path)
    except Exception as error:  # noqa: BLE001 — every failure is a non-match
        return _unavailable(
            scope, _unavailable_reason(error),
            "the recorded source object could not be read; no byte identity is claimed.")
    if not isinstance(payload, (bytes, bytearray)):
        return _refused(
            scope, SOURCE_BYTE_MALFORMED, SOURCE_BYTE_IDENTITY_MALFORMED,
            "the source reader did not return bytes; no byte identity is claimed.")
    payload = bytes(payload)
    if not payload:
        return _refused(
            scope, SOURCE_BYTE_MISMATCH, SOURCE_BYTE_IDENTITY_MISMATCH,
            "the source object is empty; it cannot be the recorded document.")
    recorded_size = getattr(scope, "byte_size", None)
    if (isinstance(recorded_size, int) and not isinstance(recorded_size, bool)
            and recorded_size > 0 and len(payload) != recorded_size):
        return _refused(
            scope, SOURCE_BYTE_MISMATCH, SOURCE_BYTE_IDENTITY_MISMATCH,
            "the source object's byte size does not match the recorded size; a "
            "truncated or substituted body is not accepted.")
    computed = source_document_sha256_of_bytes(payload)
    recorded = getattr(scope, "content_sha256", None)
    if computed != recorded:
        return _refused(
            scope, SOURCE_BYTE_MISMATCH, SOURCE_BYTE_IDENTITY_MISMATCH,
            "the source object's SHA-256 does not match the server-recorded document "
            "hash.")
    if not payload.startswith(_PDF_MAGIC):
        return _refused(
            scope, SOURCE_BYTE_MALFORMED, SOURCE_BYTE_IDENTITY_MALFORMED,
            "the source object is not a PDF, so no PDF page identity can be claimed.")
    try:
        parsed = PdfReader(io.BytesIO(payload))
        actual_pages = len(parsed.pages)
    except Exception:  # noqa: BLE001 — an unreadable PDF is a refusal
        return _refused(
            scope, SOURCE_BYTE_MALFORMED, SOURCE_BYTE_IDENTITY_MALFORMED,
            "the source object could not be parsed as a PDF.")
    if actual_pages < 1:
        return _refused(
            scope, SOURCE_BYTE_MALFORMED, SOURCE_BYTE_IDENTITY_MALFORMED,
            "the source PDF has no pages.")
    recorded_pages = getattr(scope, "page_count", None)
    agreement = None if recorded_pages is None else recorded_pages == actual_pages
    if agreement is False:
        return _refused(
            scope, SOURCE_BYTE_MISMATCH, SOURCE_BYTE_IDENTITY_MISMATCH,
            "the source PDF's page count does not match the recorded page count.")
    page_numbers = tuple(getattr(scope, "page_numbers", ()) or ())
    if any(page > actual_pages for page in page_numbers):
        return _refused(
            scope, SOURCE_BYTE_MISMATCH, SOURCE_BYTE_IDENTITY_MISMATCH,
            "a scoped page lies beyond the source PDF's page count.")
    return SourceByteIdentityResult(
        status=SOURCE_BYTE_MATCH,
        document_id=scope.document_id,
        storage_path=path,
        recorded_sha256=recorded,
        recorded_page_count=recorded_pages,
        computed_sha256=computed,
        byte_size=len(payload),
        page_count=actual_pages,
        page_count_agreement=agreement,
        scoped_pages_present=True,
        reading=_reading(scope, "WHOLE_OBJECT_BYTES"),
        unavailable_reason=None,
        refusal_code=None,
        statement=(
            "The recorded source object was read once during this build and its "
            "SHA-256 matches the server-recorded document hash; its PDF page count "
            "agrees with the scope. Byte identity only, not authenticity."),
        source_bytes=payload,
    )


# ======================================================================================
# PROJECT-WIDE SOURCE IDENTITY — EVERY contributing document, not only the primary one.
#
# A project-wide schedule is composed over every recorded document. Verifying only the
# document a caller happened to name would leave the rest of the schedule resting on
# captures whose source was never read. This boundary verifies EACH contributing document
# before composition, and refuses when any one of them is unbound, unproven, unreadable,
# out of range or inconsistent. There is no fallback to unverified captures.
# ======================================================================================
SOURCE_DOCUMENT_IDENTITY_SCHEMA = "steelspec-source-document-identity-1"
SOURCE_DOCUMENT_IDENTITY_UNBOUND = "SHOP_DRAWING_PACKAGE_SOURCE_DOCUMENT_UNBOUND"
SOURCE_DOCUMENT_IDENTITY_UNPROVEN = "SHOP_DRAWING_PACKAGE_SOURCE_DOCUMENT_UNPROVEN"
SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN = "SHOP_DRAWING_PACKAGE_SOURCE_PAGE_COUNT_UNPROVEN"
SOURCE_DOCUMENT_PAGES_UNPROVEN = "SHOP_DRAWING_PACKAGE_SOURCE_PAGES_UNPROVEN"
SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE = "SHOP_DRAWING_PACKAGE_SOURCE_PAGE_OUT_OF_RANGE"
SOURCE_DOCUMENT_LINEAGE_INCONSISTENT = (
    "SHOP_DRAWING_PACKAGE_SOURCE_LINEAGE_INCONSISTENT")
SOURCE_DOCUMENT_STORAGE_PATH_ABSENT = "SHOP_DRAWING_PACKAGE_SOURCE_STORAGE_PATH_ABSENT"
SOURCE_DOCUMENT_BYTES_UNAVAILABLE = "SHOP_DRAWING_PACKAGE_SOURCE_BYTES_UNAVAILABLE"

SOURCE_IDENTITY_REFUSALS = (
    SOURCE_DOCUMENT_IDENTITY_UNBOUND,
    SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
    SOURCE_DOCUMENT_PAGES_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
    SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
    SOURCE_DOCUMENT_STORAGE_PATH_ABSENT,
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
    SOURCE_BYTE_IDENTITY_MISMATCH,
    SOURCE_BYTE_IDENTITY_MALFORMED,
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


class SourceDocumentIdentityRefused(Exception):
    """A contributing document whose source identity this build cannot verify."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(statement)
        self.code = code
        self.statement = statement


@dataclasses.dataclass(frozen=True)
class ProjectSourceIdentities:
    """The verified identity of every document contributing evidence to a composition."""

    documents: tuple[Mapping[str, Any], ...]

    def manifest_block(self) -> dict[str, Any]:
        return {
            "schema": SOURCE_DOCUMENT_IDENTITY_SCHEMA,
            "status": SOURCE_BYTE_MATCH,
            "document_count": len(self.documents),
            "documents": [dict(document) for document in self.documents],
            "claim": SOURCE_BYTE_CLAIM_MATCH,
            "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
            "seven_ag_verified": False,
            "engineering_approval": "NOT_GRANTED",
            "fabrication_ready": False,
            "non_claims": list(SOURCE_BYTE_NON_CLAIMS),
        }


def _valid_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _document_value(document: Any, name: str, default: Any = None) -> Any:
    if isinstance(document, Mapping):
        return document.get(name, default)
    return getattr(document, name, default)


@dataclasses.dataclass(frozen=True)
class _DocumentScope:
    """The minimum a recorded document must state before its bytes can be checked."""

    document_id: str
    storage_path: str
    content_sha256: str
    page_count: int
    page_numbers: tuple[int, ...]
    byte_size: int | None = None
    source_format: str | None = None


def _document_identity_failure(document: Any) -> tuple[str, str] | None:
    """The first identity fact this document does not state, or None when it states all."""
    document_id = _document_value(document, "document_id")
    if not isinstance(document_id, str) or not document_id.strip():
        return (
            SOURCE_DOCUMENT_IDENTITY_UNBOUND,
            "a contributing source document is not bound to a project_documents row; the "
            "captures it supplies cannot be attributed to an identified source.",
        )
    if not _document_value(document, "lineage_consistent", True):
        return (
            SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
            f"the capture rows read for document {document_id!r} do not all name this "
            "document's drawing and drawing set; a capture filed under another lineage is "
            "not evidence for this document.",
        )
    if not _valid_sha(_document_value(document, "content_sha256")):
        return (
            SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
            f"document {document_id!r} carries no valid server-recorded content SHA-256; "
            "its identity is not proven and no source-backed composition may claim it.",
        )
    storage_path = _document_value(document, "storage_path")
    if not isinstance(storage_path, str) or not storage_path.strip():
        return (
            SOURCE_DOCUMENT_STORAGE_PATH_ABSENT,
            f"document {document_id!r} carries no usable storage path, so its source bytes "
            "cannot be read and no identity can be established.",
        )
    page_count = _document_value(document, "page_count")
    if (isinstance(page_count, bool) or not isinstance(page_count, int)
            or page_count < 1):
        return (
            SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
            f"document {document_id!r} carries no established page count on its own "
            "document row; the drawing row's count is not a substitute.",
        )
    pages = tuple(_document_value(document, "pages") or ())
    numbers = []
    for page in pages:
        number = page.get("page_number") if isinstance(page, Mapping) else None
        if (isinstance(number, bool) or not isinstance(number, int) or number < 1):
            return (
                SOURCE_DOCUMENT_PAGES_UNPROVEN,
                f"document {document_id!r} carries a recorded page without a positive page "
                "number; a page that cannot be named cannot be verified.",
            )
        numbers.append(number)
    if not numbers:
        return (
            SOURCE_DOCUMENT_PAGES_UNPROVEN,
            f"document {document_id!r} carries no recorded page, so it contributes no "
            "evidence and cannot be verified.",
        )
    beyond = sorted({number for number in numbers if number > page_count})
    if beyond:
        return (
            SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
            f"document {document_id!r} records page(s) {beyond} beyond its own "
            f"{page_count}-page count; a page outside the verified source is never composed.",
        )
    return None


def check_project_source_identities(
    documents: Sequence[Any],
    *,
    reader: Callable[[str], bytes] | None = None,
) -> ProjectSourceIdentities:
    """Read and verify EVERY contributing document's bytes, or refuse the build.

    Each unique `document_id` is checked once. The manifest record keeps every LINEAGE that
    contributed (drawing, drawing set and page numbers), because the same document may have
    been read by more than one drawing. A document that is unbound, unproven, unreadable,
    out of range or internally inconsistent is a refusal — never a silently skipped source.
    """
    if not documents:
        raise SourceDocumentIdentityRefused(
            SOURCE_DOCUMENT_IDENTITY_UNBOUND,
            "no contributing document was read, so there is no source identity to verify.",
        )
    if reader is None:
        raise SourceDocumentIdentityRefused(
            SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
            "no source-document reader is configured; the contributing source bytes could "
            "not be checked and no source-backed composition is released.",
        )

    order: list[str] = []
    lineages: dict[str, list[dict[str, Any]]] = {}
    records: dict[str, Any] = {}
    for document in documents:
        failure = _document_identity_failure(document)
        if failure is not None:
            raise SourceDocumentIdentityRefused(*failure)
        document_id = _document_value(document, "document_id")
        if document_id not in records:
            records[document_id] = document
            order.append(document_id)
            lineages[document_id] = []
        pages = tuple(
            page.get("page_number")
            for page in (_document_value(document, "pages") or ())
            if isinstance(page, Mapping)
        )
        lineages[document_id].append({
            "drawing_id": _document_value(document, "drawing_id"),
            "drawing_set_id": _document_value(document, "drawing_set_id"),
            "page_numbers": list(pages),
        })

    blocks: list[dict[str, Any]] = []
    for document_id in order:
        document = records[document_id]
        scope = _DocumentScope(
            document_id=document_id,
            storage_path=_document_value(document, "storage_path"),
            content_sha256=_document_value(document, "content_sha256"),
            page_count=_document_value(document, "page_count"),
            page_numbers=tuple(sorted({
                number
                for lineage in lineages[document_id]
                for number in lineage["page_numbers"]
            })),
            byte_size=_document_value(document, "byte_size"),
            source_format=_document_value(document, "source_format"),
        )
        result = check_source_byte_identity(scope, reader=reader)
        if result.status != SOURCE_BYTE_MATCH:
            code = result.refusal_code
            if result.status == SOURCE_BYTE_UNAVAILABLE:
                code = SOURCE_DOCUMENT_BYTES_UNAVAILABLE
            raise SourceDocumentIdentityRefused(
                code or SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
                f"document {document_id!r}: {result.statement}",
            )
        blocks.append({
            "schema": SOURCE_DOCUMENT_IDENTITY_SCHEMA,
            "status": SOURCE_BYTE_MATCH,
            "document_id": document_id,
            "storage_path": result.storage_path,
            "lineages": [dict(lineage) for lineage in lineages[document_id]],
            "recorded": {
                "content_sha256": result.recorded_sha256,
                "page_count": result.recorded_page_count,
                "byte_size": scope.byte_size,
                "sha_algorithm": "sha256",
            },
            "computed": {
                "content_sha256": result.computed_sha256,
                "page_count": result.page_count,
                "byte_size": result.byte_size,
                "sha_algorithm": "sha256",
            },
            "page_count_agreement": result.page_count_agreement,
            "claim": SOURCE_BYTE_CLAIM_MATCH,
            "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
            "seven_ag_verified": False,
            "engineering_approval": "NOT_GRANTED",
            "fabrication_ready": False,
            "statement": result.statement,
            "non_claims": list(SOURCE_BYTE_NON_CLAIMS),
        })
    return ProjectSourceIdentities(documents=tuple(blocks))


def validate_source_document_identity_block(block: Any) -> tuple[bool, tuple[str, ...]]:
    """The pure shape/value gate for one project-wide document block. Performs no I/O."""
    errors: list[str] = []
    if not isinstance(block, Mapping):
        return False, ("the source-document identity block is not a mapping.",)
    if block.get("schema") != SOURCE_DOCUMENT_IDENTITY_SCHEMA:
        errors.append("the source-document identity schema is not the expected contract.")
    if block.get("status") != SOURCE_BYTE_MATCH:
        errors.append("a delivered source-document block must be a MATCH.")
    if not isinstance(block.get("document_id"), str) or not block.get("document_id"):
        errors.append("the source-document block carries no document id.")
    recorded = block.get("recorded")
    computed = block.get("computed")
    if not isinstance(recorded, Mapping) or not isinstance(computed, Mapping):
        errors.append("a source-document block requires recorded and computed fields.")
    else:
        if not _valid_sha(recorded.get("content_sha256")):
            errors.append("the recorded content SHA-256 is not lowercase 64-hex.")
        if computed.get("content_sha256") != recorded.get("content_sha256"):
            errors.append("the computed hash does not equal the recorded hash.")
        if not _valid_sha(computed.get("content_sha256")):
            errors.append("the computed content SHA-256 is not lowercase 64-hex.")
        if (isinstance(computed.get("page_count"), bool)
                or not isinstance(computed.get("page_count"), int)
                or computed.get("page_count") < 1):
            errors.append("a MATCH requires a positive computed page count.")
        if computed.get("page_count") != recorded.get("page_count"):
            errors.append("the computed page count does not equal the recorded count.")
    if block.get("claim") != SOURCE_BYTE_CLAIM_MATCH:
        errors.append("a MATCH block must carry the MATCH claim.")
    if block.get("source_authenticity") != "SOURCE_AUTHENTICITY_NOT_VERIFIED":
        errors.append("the block must keep source authenticity NOT_VERIFIED.")
    if block.get("seven_ag_verified") is not False:
        errors.append("the block must not claim 7AG verification.")
    if block.get("engineering_approval") != "NOT_GRANTED":
        errors.append("the block must not claim engineering approval.")
    if block.get("fabrication_ready") is not False:
        errors.append("the block must not claim fabrication readiness.")
    lineages = block.get("lineages")
    if not isinstance(lineages, (list, tuple)) or not lineages:
        errors.append("the block must name at least one contributing lineage.")
    return not errors, tuple(errors)


def validate_project_source_identity_block(block: Any) -> tuple[bool, tuple[str, ...]]:
    """The pure gate for the aggregate project-wide source-identity block."""
    if not isinstance(block, Mapping):
        return False, ("the project source-identity block is not a mapping.",)
    errors: list[str] = []
    if block.get("schema") != SOURCE_DOCUMENT_IDENTITY_SCHEMA:
        errors.append("the project source-identity schema is not the expected contract.")
    if block.get("status") != SOURCE_BYTE_MATCH:
        errors.append("a delivered project source-identity block must be a MATCH.")
    documents = block.get("documents")
    if not isinstance(documents, (list, tuple)) or not documents:
        return False, (*errors, "the block names no contributing document.")
    if block.get("document_count") != len(documents):
        errors.append("the document count does not equal the documents recorded.")
    seen: set[str] = set()
    for document in documents:
        valid, document_errors = validate_source_document_identity_block(document)
        errors.extend(document_errors)
        if isinstance(document, Mapping):
            document_id = document.get("document_id")
            if document_id in seen:
                errors.append(f"document {document_id!r} is recorded more than once.")
            seen.add(document_id)
    return not errors, tuple(errors)
