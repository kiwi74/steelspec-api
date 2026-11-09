"""SOURCE-BYTE IDENTITY — the pure contract for one observed source-object read.

This module holds the schema, the closed status set, the claim wording and the block
validator shared by the package builder and the schedule-artifact verifier. It performs
NO I/O and reads no source bytes.

A MATCH means only: the object at the document row's recorded storage key was read during
this build, and its SHA-256 equals the server-recorded content SHA-256 for that document,
with an agreeing PDF page count. It is NOT issuer authenticity, engineering verification,
7AG, project-wide acceptance or fabrication readiness.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

__all__ = [
    "SOURCE_BYTE_IDENTITY_SCHEMA",
    "SOURCE_BYTE_MATCH",
    "SOURCE_BYTE_UNAVAILABLE",
    "SOURCE_BYTE_MISMATCH",
    "SOURCE_BYTE_MALFORMED",
    "SOURCE_BYTE_STATUSES",
    "SOURCE_BYTE_CLAIM_MATCH",
    "SOURCE_BYTE_CLAIM_NOT_ESTABLISHED",
    "SOURCE_BYTE_UNAVAILABLE_REASONS",
    "SOURCE_BYTE_NON_CLAIMS",
    "validate_source_byte_identity_block",
]

SOURCE_BYTE_IDENTITY_SCHEMA = "steelspec-source-byte-identity-1"
SOURCE_BYTE_MATCH = "MATCH"
SOURCE_BYTE_UNAVAILABLE = "UNAVAILABLE"
SOURCE_BYTE_MISMATCH = "MISMATCH"
SOURCE_BYTE_MALFORMED = "MALFORMED"
SOURCE_BYTE_STATUSES = (
    SOURCE_BYTE_MATCH, SOURCE_BYTE_UNAVAILABLE, SOURCE_BYTE_MISMATCH,
    SOURCE_BYTE_MALFORMED,
)
SOURCE_BYTE_CLAIM_MATCH = "SOURCE_BYTE_IDENTITY_MATCH"
SOURCE_BYTE_CLAIM_NOT_ESTABLISHED = "SOURCE_BYTE_IDENTITY_NOT_ESTABLISHED"
SOURCE_BYTE_UNAVAILABLE_REASONS = frozenset({
    "STORAGE_PATH_ABSENT",
    "READER_NOT_CONFIGURED",
    "READ_FAILED",
    "OBJECT_MISSING",
    "TOO_LARGE",
})
SOURCE_BYTE_NON_CLAIMS = (
    "A MATCH states only that the bytes read from the recorded storage object during "
    "this build hashed to the content SHA-256 recorded for this document. It is NOT "
    "issuer authenticity, authorship, provenance, chain of custody, revision correctness "
    "or engineering validity.",
    "The recorded content SHA-256 is the server's own record and is trusted only as that "
    "record; this block does not independently establish where that record came from.",
    "This is NOT 7AG verification, engineering approval, project-wide acceptance or "
    "fabrication readiness.",
    "No claim is made about any other document, object, byte range, or any moment after "
    "the build.",
    "UNAVAILABLE is not a match and not a mismatch; it states the check could not be "
    "performed. MISMATCH and MALFORMED are refusals and are never delivered.",
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def validate_source_byte_identity_block(
    block: Any,
    *,
    expected_scope: Mapping[str, Any] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Validate the shape and the server-scope agreement of one block.

    This does NOT re-read the source object. A MATCH is accepted only when every recorded
    and computed field is present, typed, and equal to the expected server scope. The
    verifier additionally recomputes from supplied bytes; this pure check is the schema
    and identity-agreement gate.
    """
    errors: list[str] = []
    if not isinstance(block, Mapping):
        return False, ("the source-byte identity block is not a mapping.",)
    if block.get("schema") != SOURCE_BYTE_IDENTITY_SCHEMA:
        errors.append("the source-byte identity schema is not the expected contract.")
    status = block.get("status")
    if status not in SOURCE_BYTE_STATUSES:
        errors.append(f"the source-byte identity status {status!r} is not a closed value.")
    if block.get("source_authenticity") != "SOURCE_AUTHENTICITY_NOT_VERIFIED":
        errors.append("the block must keep source authenticity NOT_VERIFIED.")
    if block.get("seven_ag_verified") is not False:
        errors.append("the block must not claim 7AG verification.")
    if block.get("engineering_approval") != "NOT_GRANTED":
        errors.append("the block must not claim engineering approval.")
    if block.get("fabrication_ready") is not False:
        errors.append("the block must not claim fabrication readiness.")
    non_claims = block.get("non_claims")
    if not isinstance(non_claims, (list, tuple)) or not non_claims:
        errors.append("the block must carry its non-claims.")

    if status == SOURCE_BYTE_MATCH:
        recorded = block.get("recorded")
        computed = block.get("computed")
        reading = block.get("reading")
        if not isinstance(recorded, Mapping) or not isinstance(computed, Mapping):
            errors.append("a MATCH requires recorded and computed fields.")
        else:
            if not _sha(recorded.get("content_sha256")):
                errors.append("the recorded content SHA-256 is not lowercase 64-hex.")
            if computed.get("content_sha256") != recorded.get("content_sha256"):
                errors.append("the computed hash does not equal the recorded hash.")
            if not _sha(computed.get("content_sha256")):
                errors.append("the computed content SHA-256 is not lowercase 64-hex.")
            if not isinstance(computed.get("page_count"), int) or isinstance(
                    computed.get("page_count"), bool) or computed.get("page_count") < 1:
                errors.append("a MATCH requires a positive PDF page count.")
            recorded_pages = recorded.get("page_count")
            if recorded_pages is not None and recorded_pages != computed.get("page_count"):
                errors.append("the recorded and computed page counts disagree.")
            if block.get("page_count_agreement") is not True:
                errors.append("a MATCH requires page_count_agreement = true.")
        if block.get("scoped_pages_present") is not True:
            errors.append("a MATCH requires every scoped page to be present.")
        if not isinstance(reading, Mapping) or reading.get("basis") != (
                "WHOLE_OBJECT_BYTES"):
            errors.append("a MATCH requires a whole-object byte reading.")
        if block.get("claim") != SOURCE_BYTE_CLAIM_MATCH:
            errors.append("a MATCH must carry the match claim.")
        if expected_scope is not None:
            if block.get("document_id") != expected_scope.get("document_id"):
                errors.append("the block names a different document than the scope.")
            if isinstance(recorded, Mapping) and recorded.get(
                    "content_sha256") != expected_scope.get("content_sha256"):
                errors.append("the recorded hash disagrees with the server scope.")
    elif status == SOURCE_BYTE_UNAVAILABLE:
        if block.get("claim") != SOURCE_BYTE_CLAIM_NOT_ESTABLISHED:
            errors.append("UNAVAILABLE must carry the not-established claim.")
        if block.get("unavailable_reason") not in SOURCE_BYTE_UNAVAILABLE_REASONS:
            errors.append("UNAVAILABLE must carry a known reason.")
        if block.get("computed") is not None:
            errors.append("UNAVAILABLE must not carry computed bytes or hashes.")
        if block.get("page_count_agreement") is not None:
            errors.append("UNAVAILABLE must not claim page-count agreement.")
    elif status in (SOURCE_BYTE_MISMATCH, SOURCE_BYTE_MALFORMED):
        # The builder never delivers these; the verifier fails them explicitly.
        pass
    return not errors, tuple(errors)
