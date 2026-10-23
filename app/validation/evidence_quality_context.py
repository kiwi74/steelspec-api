"""STAGE 1 — THE READ-ONLY EVIDENCE-QUALITY CONTEXT.

WHAT THIS IS
============
The ONE place a reconstruction's recorded reading is compared against the expectations a human
recorded for it, producing the evidence quality of EVERY drawing the reconstruction covers. It
computes nothing new: it hands the accumulated pages to `app.validation.evidence_quality.assess`
(the existing comparison) through the existing registry, and keys the result by the drawing
identity the connection packages already carry.

    quality_for_reconstruction(reconstructed, *, project_id) -> Mapping[drawing_id, EvidenceQuality]

THE KEY IS THE DRAWING THE PACKAGES ADDRESS
===========================================
A reconstruction is of ONE document, and the intake that produced its packages was built with
`source_drawing_id = reconstructed.drawing_id` (`app/production_review/project_workflow_reconstruction.py`).
So every `package.extraction.source_drawing_id` equals `reconstructed.drawing_id`, and that is the
key. A caller answers one package by looking up its own drawing:

    qualities = quality_for_reconstruction(reconstructed, project_id=project_id)
    quality = qualities.get(extraction.source_drawing_id, evidence_quality.NO_EVIDENCE)
    quality.status_of(extraction.source_page, extraction.detail_reference, field)

`quality_for_extraction` is that lookup written once, so a caller cannot forget the default and
KeyError instead of failing closed. A drawing the mapping does not cover — an id the reconstruction
never stated — resolves to `NO_EVIDENCE`, whose every field is `NOT_EVALUATED`.

FAIL-CLOSED, EVERY WAY
======================
  * no reconstruction, no accumulated pages, no drawing id  -> an EMPTY mapping (nothing to address)
  * no expectation set matches the reading's content         -> NOT_EVALUATED for every field
  * the reconstruction states a DIFFERENT project than the caller -> NOT_EVALUATED, never another
    project's expectations (a mis-addressed review fails closed rather than borrowing)
  * a caller that names NO project                          -> the registry is asked with None, and
    Stage 0's rule means a project-scoped set does NOT match it
Nothing here infers AGREES from missing evidence, and nothing creates an expectation set for a
drawing because its name, number or position resembles a recorded one: the ONLY match is the
reading's content identity (plus the project scope Stage 0 made exact).

WHAT IT NEVER DOES
==================
It writes nothing, reads no database, calls no model, and touches no network. It does not mutate
the reconstructed pages, the packages, the registry or the captures — it builds a new mapping and
returns it. A caller that mutates the returned mapping changes only its own copy.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.validation import evidence_quality, source_expectation_registry
from app.validation.evidence_quality import EvidenceQuality, SourceExpectationSet

__all__ = [
    "quality_for_reconstruction", "quality_for_extraction",
    "source_disagreements", "source_disagreements_by_package",
]


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _pages(reconstructed: Any) -> tuple[Mapping[str, Any], ...]:
    """The reconstruction's accumulated page readings, or an empty tuple when it states none.

    Read off the reconstruction's OWN accumulated state (`accumulated.pages`), which the
    incremental-continuation layer already reduced to the document's readings — this module
    re-derives nothing. A non-mapping entry is kept out (the identity rule skips it anyway); a
    reconstruction that states no pages contributes none, which never matches a recorded set.
    """
    accumulated = getattr(reconstructed, "accumulated", None)
    pages = getattr(accumulated, "pages", None) or ()
    return tuple(page for page in pages if isinstance(page, Mapping))


def quality_for_reconstruction(
    reconstructed: Any,
    *,
    project_id: str | None,
    expectation_sets: Sequence[SourceExpectationSet] | None = None,
    document_sha256: str | None = None,
) -> Mapping[str, EvidenceQuality]:
    """The evidence quality of every drawing this reconstruction covers, keyed by drawing id.

    `reconstructed` is the existing `ReconstructedProjectWorkflow` (duck-typed: only `drawing_id`,
    `project_id` and `accumulated.pages` are read, so no layer's type is imported here).
    `project_id` is the project the CALLER states this review is about; it is passed to the
    registry, so Stage 0's rule decides whether a project-scoped expectation set admits it.

    `expectation_sets` is a SEAM (default: the registered sets): production callers state none, and
    a test may pass its own to exercise the scope rule without inventing a production expectation.

    An empty mapping is returned when there is no drawing to address — nothing was compared, and
    that is not an agreement.
    """
    if project_id is not None and not isinstance(project_id, str):
        raise TypeError(f"project_id must be None or a str (got {type(project_id).__name__}).")

    drawing_id = _text(getattr(reconstructed, "drawing_id", None))
    if drawing_id is None:
        return {}

    # A reconstruction that states a DIFFERENT project than the caller is mis-addressed. Neither
    # claim is trusted: the drawing fails closed rather than resolving another project's
    # expectations. (A caller may state None — that is handled by the registry's scope rule.)
    stated = _text(getattr(reconstructed, "project_id", None))
    if stated is not None and project_id is not None and stated != project_id:
        return {drawing_id: evidence_quality.NO_EVIDENCE}

    sets = (source_expectation_registry.registered_sets()
            if expectation_sets is None else tuple(expectation_sets))
    # STAGE 5B — the caller's source-document identity, forwarded unchanged. None means the
    # caller could not establish one, and a document-scoped set then simply does not match.
    quality = evidence_quality.assess(_pages(reconstructed), sets, project_id=project_id,
                                      document_sha256=document_sha256)
    return {drawing_id: quality}


def quality_for_extraction(qualities: Mapping[str, EvidenceQuality], extraction: Any
                           ) -> EvidenceQuality:
    """One extraction's evidence quality, looked up by the drawing id the package carries.

    The documented query, written once so a caller cannot KeyError instead of failing closed: an
    extraction whose `source_drawing_id` is absent, None, or simply not in the mapping resolves to
    `NO_EVIDENCE` — every field `NOT_EVALUATED`, never AGREES.
    """
    drawing_id = getattr(extraction, "source_drawing_id", None)
    if isinstance(drawing_id, str) and drawing_id in qualities:
        return qualities[drawing_id]
    return evidence_quality.NO_EVIDENCE


def source_disagreements(qualities: Mapping[str, EvidenceQuality], extraction: Any
                         ) -> tuple[tuple[str, str], ...]:
    """The SUPPLY's view of ONE extraction: only the fields the recorded drawing CONTRADICTS.

    Exactly `DISAGREES`, and nothing else. `AGREES` is an agreement; `NOT_IN_CAPTURE` is a gap;
    `UNRESOLVED` is a value the drawing does not fix; `NOT_EVALUATED` (and a lookup that finds no
    quality at all) is a value nobody compared. NONE of those is a disagreement, and none is
    reported here — a missing comparison is never turned into a contradiction.

    The address is the extraction's OWN `(source_page, detail_reference)`, so an entry belongs to
    the connection that stated it, never to every connection on the drawing.
    """
    quality = quality_for_extraction(qualities, extraction)
    page = getattr(extraction, "source_page", None)
    reference = getattr(extraction, "detail_reference", None)
    reference = reference if isinstance(reference, str) else None
    return tuple(
        (field, evidence_quality.DISAGREES)
        for field in evidence_quality.EVIDENCE_FIELDS
        # A CONNECTION's address: only a field declared at that kind can match, so a member's
        # expectation is never consumed by a connection that happens to spell the same string.
        if quality.status_for(evidence_quality.ADDRESS_CONNECTION_DETAIL, page, reference, field)
        == evidence_quality.DISAGREES
    )


def source_disagreements_by_package(candidates, qualities: Mapping[str, EvidenceQuality]
                                    ) -> dict[str, tuple[tuple[str, str], ...]]:
    """`review_package_id` -> that connection's DISAGREES pairs, OMITTING every package with none.

    Scoped by the candidate's OWN extraction address (asserted below), so a disagreement is never
    applied indiscriminately to every connection on a drawing. An empty result is the ordinary
    state — the mapping nobody has recorded expectations for — and it changes no decision.
    """
    mapping: dict[str, tuple[tuple[str, str], ...]] = {}
    for candidate in candidates or ():
        package_id = getattr(candidate, "review_package_id", None)
        extraction = getattr(getattr(candidate, "package", None), "extraction", None)
        if not isinstance(package_id, str) or extraction is None:
            continue
        findings = source_disagreements(qualities, extraction)
        if findings:
            mapping[package_id] = findings
    return mapping
