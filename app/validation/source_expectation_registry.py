"""THE RECORDED SOURCE-EXPECTATION REGISTRY — which drawings a human has actually read.

WHAT THIS IS
============
The ONE place the product asks "has anyone recorded what this drawing states?". It returns the
expectation set whose CONTENT IDENTITY equals the reading in hand, or None — and None is the
ordinary, honest answer for every drawing whose values nobody has recorded.

WHY THIS IS NOT "SARSFIELD AS UNIVERSAL TRUTH"
==============================================
The Sarsfield sets are registered here BOUND TO THE SARSFIELD READING'S OWN CONTENT IDENTITY
(`app.validation.evidence_quality.reading_identity`). They match a reading only when that
reading IS the Sarsfield reading — byte for byte over the members and connections it recorded.
A different project's drawing, a different revision, or even a re-read that produced different
values all miss, and every field of that reading is reported `NOT_EVALUATED`. A Sarsfield
expected value therefore cannot be applied to another project's drawing; that is enforced by
the identity, not promised by a comment.

WHAT IT IS NOT
==============
  * NOT a gate. It resolves expectations; `evidence_quality` compares; a consumer decides.
  * NOT the fixture path. It never reads a file by name and never says "Sarsfield": a set is
    registered once, under its content identity, and looked up by content.
  * NOT extendable by a caller. The registry is a fixed module-level list, so a new drawing's
    expectations are added by recording them, never by passing them in from a request.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.accuracy.sarsfield_set import sarsfield_expectation_sets
from app.validation import evidence_quality
from app.validation.evidence_quality import EvidenceQuality, SourceExpectationSet

__all__ = [
    "registered_sets",
    "resolve",
    "evidence_quality_for",
    "evidence_quality_for_captures",
]


def registered_sets() -> tuple[SourceExpectationSet, ...]:
    """Every recorded expectation set, each bound to its drawing's own content identity."""
    sets: list[SourceExpectationSet] = []
    for set_for_document in sarsfield_expectation_sets():
        if set_for_document.expectations:
            sets.append(set_for_document)
    return tuple(sets)


def resolve(pages: Sequence[Mapping[str, Any]] | None, *, project_id: str | None = None,
            document_sha256: str | None = None) -> SourceExpectationSet | None:
    """The recorded expectation set that belongs to this reading, or None.

    `document_sha256` is the caller's J61 source-document identity, when it has one; a set that
    names a source document matches only that hash, and a caller that states none is given none.
    """
    return evidence_quality.resolve_set(pages, registered_sets(), project_id=project_id,
                                        document_sha256=document_sha256)


def evidence_quality_for(pages: Sequence[Mapping[str, Any]] | None, *,
                         project_id: str | None = None,
                         document_sha256: str | None = None) -> EvidenceQuality:
    """The comparison of one reading against the expectations recorded for it.

    A reading nobody has recorded expectations for yields `NO_EVIDENCE`-shaped quality: every
    field NOT_EVALUATED. That is not an error and never an agreement.
    """
    return evidence_quality.assess(pages, registered_sets(), project_id=project_id,
                                   document_sha256=document_sha256)


def evidence_quality_for_captures(rows: Sequence[Mapping[str, Any]] | None, *,
                                  project_id: str | None = None,
                                  document_sha256: str | None = None) -> EvidenceQuality:
    """The same comparison, from a drawing's raw capture ROWS (as the store returns them).

    The rows are reduced to the document's accumulated reading by the capture layer's own rule
    (`accumulated_page_mappings`), never by a rule of this module's. A store that cannot supply
    rows is a reading nobody recorded against — NOT_EVALUATED, never an exception.
    """
    if not rows:
        return evidence_quality.NO_EVIDENCE
    from app.engineering_data.page_extraction_capture import accumulated_page_mappings

    return evidence_quality_for(accumulated_page_mappings(rows), project_id=project_id,
                                document_sha256=document_sha256)
