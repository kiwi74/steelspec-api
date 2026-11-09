"""A006 PROVISIONAL CROSS-DRAWING IDENTITY MATCHING.

WHAT THIS IS
============
A reversible review layer that records a PROPOSED correspondence between a mark on a
design drawing and a mark on a fabrication/comparison drawing, without requiring the two
drawings to use the same label. It is deliberately separate from generation and comparison:

    design generation (frozen)  ──►  identity review (this module)  ◄──  shop evidence
                                      │
                                      └── review output only; no schedule rows

The layer never composes, edits or replaces a schedule. A match carries the frozen
generation's fingerprint so a reviewer can see which result it was reviewed against; no
review operation changes that result.

WHAT A MATCH RECORD PRESERVES
=============================
  * the source drawing, page, revision and registered role for each side;
  * the ORIGINAL mark on each side (never overwritten);
  * the proposed corresponding mark;
  * section, dimension, length, quantity, location and connection evidence where available;
  * rationale, contradictions and missing evidence;
  * a categorical assessment and confidence, with its basis (no invented numeric score);
  * review status, reviewer decision, reviewer and note;
  * provenance (registered source identity) and an append-only audit trail.

THE FOUR STATUSES
=================
    PROVISIONAL  a supported but unconfirmed proposal; useful for comparison/navigation
    CONFIRMED    a reviewer accepted the correspondence; still not independent verification
    REJECTED     a reviewer refused the correspondence
    AMBIGUOUS    contradictory or missing evidence; no counterpart chosen

A CONFIRMED match is a HUMAN REVIEW DECISION, not engineering approval and not independent
verification. This module has no vocabulary for either.

WHAT IT DOES NOT DO
===================
It reads no PDF, calls no model, matches by filename, finds no dimensions, invents no
counterpart and writes nothing. It does not consult ASSY/FABS to fill design evidence: shop
evidence is admitted only on the SHOP side, for comparison/navigation, and is refused as a
DESIGN-side source. It does not import the comparison harness or the schedule compositor.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from app.cad_engine.a006_design_generation import (
    DesignSourceGeneration,
    generation_fingerprint,
)
from app.cad_engine.a006_source_registry import (
    COMPARISON_ONLY_ROLES,
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    RegisteredSource,
    SourceRegistry,
)

__all__ = [
    "STATUS_PROVISIONAL",
    "STATUS_CONFIRMED",
    "STATUS_REJECTED",
    "STATUS_AMBIGUOUS",
    "STATUSES",
    "SIDE_DESIGN",
    "SIDE_SHOP",
    "SIDES",
    "ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE",
    "ASSESSMENT_CONTRADICTED",
    "ASSESSMENT_INSUFFICIENT_EVIDENCE",
    "ASSESSMENT_NO_DESIGN_COUNTERPART",
    "ASSESSMENT_NO_SHOP_COUNTERPART",
    "ASSESSMENTS",
    "CONFIDENCE_NONE",
    "CONFIDENCE_LOW",
    "CONFIDENCE_MEDIUM",
    "CONFIDENCE_HIGH",
    "CONFIDENCE_LEVELS",
    "EVIDENCE_DIRECT_REFERENCE",
    "EVIDENCE_DRAWING_SCHEDULE",
    "EVIDENCE_DETAIL_REFERENCE",
    "EVIDENCE_CONNECTION",
    "EVIDENCE_SECTION",
    "EVIDENCE_DIMENSION",
    "EVIDENCE_LENGTH",
    "EVIDENCE_QUANTITY",
    "EVIDENCE_LOCATION",
    "EVIDENCE_VISUAL_REVIEW",
    "EVIDENCE_CONTRADICTION",
    "EVIDENCE_ABSENCE",
    "EVIDENCE_KINDS",
    "CONFIRMING_KINDS",
    "IdentityMatchRefused",
    "REFUSED_SOURCE_UNREGISTERED",
    "REFUSED_ROLE_INELIGIBLE",
    "REFUSED_ROLE_MISMATCH",
    "REFUSED_PAGE_REQUIRED",
    "REFUSED_PAGE_OUT_OF_RANGE",
    "REFUSED_NO_SIDES",
    "REFUSED_CONTRADICTION",
    "REFUSED_NO_CONFIRMING_EVIDENCE",
    "REFUSED_PROPOSAL_UNSUPPORTED",
    "REFUSED_NOT_PROPOSED",
    "REFUSED_NOT_A_GENERATION",
    "REFUSED_DESIGN_SOURCE_NOT_ADMITTED",
    "REFUSED_SHOP_SOURCE_ADMITTED",
    "REFUSED_GENERATION_MISMATCH",
    "REFUSED_NO_CHANGE",
    "REFUSED_INITIAL_STATUS",
    "MatchSide",
    "MatchEvidence",
    "AuditEntry",
    "CrossDrawingMatch",
    "A006IdentityReview",
    "propose_match",
    "confirm_match",
    "confirmation_blocker",
    "reject_match",
    "correct_match",
    "defer_match",
    "seed_a006_identity_hypotheses",
]

STATUS_PROVISIONAL = "PROVISIONAL"
STATUS_CONFIRMED = "CONFIRMED"
STATUS_REJECTED = "REJECTED"
STATUS_AMBIGUOUS = "AMBIGUOUS"
STATUSES = (STATUS_PROVISIONAL, STATUS_CONFIRMED, STATUS_REJECTED, STATUS_AMBIGUOUS)

SIDE_DESIGN = "DESIGN"
SIDE_SHOP = "SHOP"
SIDES = (SIDE_DESIGN, SIDE_SHOP)

ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE = "SECTION_AND_DETAIL_COMPATIBLE"
ASSESSMENT_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
ASSESSMENT_CONTRADICTED = "CONTRADICTED"
ASSESSMENT_NO_DESIGN_COUNTERPART = "NO_DESIGN_COUNTERPART"
ASSESSMENT_NO_SHOP_COUNTERPART = "NO_SHOP_COUNTERPART"
ASSESSMENTS = (
    ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE,
    ASSESSMENT_INSUFFICIENT_EVIDENCE,
    ASSESSMENT_CONTRADICTED,
    ASSESSMENT_NO_DESIGN_COUNTERPART,
    ASSESSMENT_NO_SHOP_COUNTERPART,
)

CONFIDENCE_NONE = "NONE"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_MEDIUM = "MEDIUM"
CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_LEVELS = (
    CONFIDENCE_NONE, CONFIDENCE_LOW, CONFIDENCE_MEDIUM, CONFIDENCE_HIGH)

EVIDENCE_DIRECT_REFERENCE = "DIRECT_REFERENCE"
EVIDENCE_DRAWING_SCHEDULE = "DRAWING_SCHEDULE"
EVIDENCE_DETAIL_REFERENCE = "DETAIL_REFERENCE"
EVIDENCE_CONNECTION = "CONNECTION"
EVIDENCE_SECTION = "SECTION"
EVIDENCE_DIMENSION = "DIMENSION"
EVIDENCE_LENGTH = "LENGTH"
EVIDENCE_QUANTITY = "QUANTITY"
EVIDENCE_LOCATION = "LOCATION"
EVIDENCE_VISUAL_REVIEW = "VISUAL_REVIEW"
EVIDENCE_CONTRADICTION = "CONTRADICTION"
EVIDENCE_ABSENCE = "ABSENCE"
EVIDENCE_KINDS = (
    EVIDENCE_DIRECT_REFERENCE,
    EVIDENCE_DRAWING_SCHEDULE,
    EVIDENCE_DETAIL_REFERENCE,
    EVIDENCE_CONNECTION,
    EVIDENCE_SECTION,
    EVIDENCE_DIMENSION,
    EVIDENCE_LENGTH,
    EVIDENCE_QUANTITY,
    EVIDENCE_LOCATION,
    EVIDENCE_VISUAL_REVIEW,
    EVIDENCE_CONTRADICTION,
    EVIDENCE_ABSENCE,
)

#: Section similarity alone is never enough to confirm. At least one of these kinds must be
#: present, and it must be DESIGN-side evidence: a drawing schedule, a detail reference, a
#: connection, a location or an explicit cross-reference.
CONFIRMING_KINDS = frozenset({
    EVIDENCE_DIRECT_REFERENCE,
    EVIDENCE_DRAWING_SCHEDULE,
    EVIDENCE_DETAIL_REFERENCE,
    EVIDENCE_CONNECTION,
    EVIDENCE_LOCATION,
})

REFUSED_SOURCE_UNREGISTERED = "A006_IDENTITY_REFUSED_SOURCE_UNREGISTERED"
REFUSED_ROLE_INELIGIBLE = "A006_IDENTITY_REFUSED_ROLE_INELIGIBLE"
REFUSED_ROLE_MISMATCH = "A006_IDENTITY_REFUSED_ROLE_MISMATCH"
REFUSED_PAGE_REQUIRED = "A006_IDENTITY_REFUSED_PAGE_REQUIRED"
REFUSED_PAGE_OUT_OF_RANGE = "A006_IDENTITY_REFUSED_PAGE_OUT_OF_RANGE"
REFUSED_NO_SIDES = "A006_IDENTITY_REFUSED_NO_SIDES"
REFUSED_CONTRADICTION = "A006_IDENTITY_REFUSED_CONTRADICTION"
REFUSED_NO_CONFIRMING_EVIDENCE = "A006_IDENTITY_REFUSED_NO_CONFIRMING_EVIDENCE"
REFUSED_PROPOSAL_UNSUPPORTED = "A006_IDENTITY_REFUSED_PROPOSAL_UNSUPPORTED"
REFUSED_NOT_PROPOSED = "A006_IDENTITY_REFUSED_NOT_PROPOSED"
REFUSED_NOT_A_GENERATION = "A006_IDENTITY_REFUSED_NOT_A_GENERATION"
REFUSED_DESIGN_SOURCE_NOT_ADMITTED = (
    "A006_IDENTITY_REFUSED_DESIGN_SOURCE_NOT_ADMITTED"
)
REFUSED_SHOP_SOURCE_ADMITTED = "A006_IDENTITY_REFUSED_SHOP_SOURCE_ADMITTED"
REFUSED_GENERATION_MISMATCH = "A006_IDENTITY_REFUSED_GENERATION_MISMATCH"
REFUSED_NO_CHANGE = "A006_IDENTITY_REFUSED_NO_CHANGE"
REFUSED_INITIAL_STATUS = "A006_IDENTITY_REFUSED_INITIAL_STATUS"


class IdentityMatchRefused(ValueError):
    """A proposed/reviewed match this layer will not record, named by its own code."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


@dataclasses.dataclass(frozen=True)
class MatchSide:
    """One drawing's original mark, with the identity of the drawing that carries it.

    `original_mark` and `section` are READ from the drawing and are never rewritten by a
    review. A correction changes the proposal, not this side.
    """
    source_id: str
    role: str
    drawing_number: str | None
    page_number: int | None
    revision: str | None
    original_mark: str
    section: str | None = None
    length_mm: float | int | None = None
    quantity: int | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "role": self.role,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "original_mark": self.original_mark,
            "section": self.section,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
        }


@dataclasses.dataclass(frozen=True)
class MatchEvidence:
    """One observed fact supporting (or contradicting) a proposed correspondence."""
    side: str
    source_id: str
    role: str
    drawing_number: str | None
    page_number: int | None
    revision: str | None
    kind: str
    statement: str
    value: str | None = None
    direct_link: bool = False
    supports_confirmation: bool = False

    def __post_init__(self) -> None:
        if self.side not in SIDES:
            raise ValueError(f"evidence side must be one of {list(SIDES)}.")
        if self.kind not in EVIDENCE_KINDS:
            raise ValueError(f"evidence kind must be one of {list(EVIDENCE_KINDS)}.")
        if not (isinstance(self.statement, str) and self.statement.strip()):
            raise ValueError("evidence must state what was observed.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "source_id": self.source_id,
            "role": self.role,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "kind": self.kind,
            "statement": self.statement,
            "value": self.value,
            "direct_link": self.direct_link,
            "supports_confirmation": self.supports_confirmation,
        }


@dataclasses.dataclass(frozen=True)
class AuditEntry:
    """One immutable review event. The audit is append-only; no entry is ever edited."""
    action: str
    reviewer: str
    recorded_on: str
    note: str
    previous_status: str | None = None
    new_status: str | None = None
    previous_proposed_mark: str | None = None
    new_proposed_mark: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "reviewer": self.reviewer,
            "recorded_on": self.recorded_on,
            "note": self.note,
            "previous_status": self.previous_status,
            "new_status": self.new_status,
            "previous_proposed_mark": self.previous_proposed_mark,
            "new_proposed_mark": self.new_proposed_mark,
        }


@dataclasses.dataclass(frozen=True)
class CrossDrawingMatch:
    """A reversible proposal that two differently-labelled drawing marks are the same item."""
    match_id: str
    assembly_reference: str
    design_side: MatchSide | None
    shop_side: MatchSide | None
    proposed_corresponding_mark: str | None
    evidence: tuple[MatchEvidence, ...]
    rationale: tuple[str, ...]
    contradictions: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    assessment: str
    confidence: str
    confidence_basis: str
    status: str
    hypothesis: str | None
    reviewer_decision: str | None
    reviewer: str | None
    review_note: str | None
    audit: tuple[AuditEntry, ...]
    design_generation_fingerprint: str | None
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)}.")
        if self.assessment not in ASSESSMENTS:
            raise ValueError(f"assessment must be one of {list(ASSESSMENTS)}.")
        if self.confidence not in CONFIDENCE_LEVELS:
            raise ValueError(f"confidence must be one of {list(CONFIDENCE_LEVELS)}.")
        if self.design_side is None and self.shop_side is None:
            raise IdentityMatchRefused(
                REFUSED_NO_SIDES,
                "a match record must carry at least one drawing side.",
            )

    @property
    def engineering_confirmed(self) -> bool:
        """A reviewer's CONFIRMED decision. Not independent verification."""
        return self.status == STATUS_CONFIRMED

    @property
    def independently_verified(self) -> bool:
        """This layer has no independent verification capability, ever."""
        return False

    @property
    def design_generation_impact(self) -> str:
        return "NONE"

    @property
    def comparison_navigation_allowed(self) -> bool:
        """Provisional and confirmed matches may navigate/compare. Others may not."""
        return self.status in (STATUS_PROVISIONAL, STATUS_CONFIRMED)

    @property
    def original_marks(self) -> tuple[str, ...]:
        marks: list[str] = []
        if self.design_side is not None:
            marks.append(self.design_side.original_mark)
        if self.shop_side is not None:
            marks.append(self.shop_side.original_mark)
        return tuple(marks)

    @property
    def confirming_evidence(self) -> tuple[MatchEvidence, ...]:
        return tuple(
            item for item in self.evidence
            if item.side == SIDE_DESIGN
            and item.kind in CONFIRMING_KINDS
            and item.supports_confirmation
        )

    def evidence_of(self, kind: str) -> tuple[MatchEvidence, ...]:
        return tuple(item for item in self.evidence if item.kind == kind)

    def as_review_mapping(self) -> dict[str, Any]:
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for item in self.evidence:
            by_kind.setdefault(item.kind, []).append(item.as_mapping())
        return {
            "match_id": self.match_id,
            "assembly_reference": self.assembly_reference,
            "hypothesis": self.hypothesis,
            "design_side": self.design_side.as_mapping()
            if self.design_side is not None else None,
            "shop_side": self.shop_side.as_mapping()
            if self.shop_side is not None else None,
            "original_marks": list(self.original_marks),
            "proposed_corresponding_mark": self.proposed_corresponding_mark,
            "evidence_by_kind": by_kind,
            "rationale": list(self.rationale),
            "contradictions": list(self.contradictions),
            "missing_evidence": list(self.missing_evidence),
            "assessment": self.assessment,
            "confidence": self.confidence,
            "confidence_basis": self.confidence_basis,
            "status": self.status,
            "review_status": self.status,
            "reviewer_decision": self.reviewer_decision,
            "reviewer": self.reviewer,
            "review_note": self.review_note,
            "engineering_confirmed": self.engineering_confirmed,
            "independently_verified": self.independently_verified,
            "design_generation_impact": self.design_generation_impact,
            "comparison_navigation_allowed": self.comparison_navigation_allowed,
            "design_generation_fingerprint": self.design_generation_fingerprint,
            "provenance": list(self.provenance),
            "audit": [entry.as_mapping() for entry in self.audit],
        }


@dataclasses.dataclass(frozen=True)
class A006IdentityReview:
    """The review set. It is separate from, and cannot mutate, the frozen generation."""
    matches: tuple[CrossDrawingMatch, ...]
    generation_fingerprint: str | None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        ids = [match.match_id for match in self.matches]
        if len(ids) != len(set(ids)):
            raise ValueError("match_id values must be unique in a review set.")

    def match(self, match_id: str) -> CrossDrawingMatch:
        for match in self.matches:
            if match.match_id == match_id:
                return match
        raise KeyError(match_id)

    def with_match(self, match: CrossDrawingMatch) -> "A006IdentityReview":
        if not any(item.match_id == match.match_id for item in self.matches):
            raise KeyError(match.match_id)
        if match.design_generation_fingerprint != self.generation_fingerprint:
            raise IdentityMatchRefused(
                REFUSED_GENERATION_MISMATCH,
                "the reviewed match belongs to a different frozen generation; a review "
                "never silently crosses generation results.",
            )
        return dataclasses.replace(
            self,
            matches=tuple(
                match if item.match_id == match.match_id else item
                for item in self.matches
            ),
        )

    def of_status(self, status: str) -> tuple[CrossDrawingMatch, ...]:
        return tuple(match for match in self.matches if match.status == status)

    @property
    def provisional(self) -> tuple[CrossDrawingMatch, ...]:
        return self.of_status(STATUS_PROVISIONAL)

    @property
    def confirmed(self) -> tuple[CrossDrawingMatch, ...]:
        return self.of_status(STATUS_CONFIRMED)

    @property
    def rejected(self) -> tuple[CrossDrawingMatch, ...]:
        return self.of_status(STATUS_REJECTED)

    @property
    def ambiguous(self) -> tuple[CrossDrawingMatch, ...]:
        return self.of_status(STATUS_AMBIGUOUS)

    def as_review_view(self) -> dict[str, Any]:
        counts = {status: len(self.of_status(status)) for status in STATUSES}
        review_items = []
        for match in self.matches:
            if match.status not in (STATUS_PROVISIONAL, STATUS_AMBIGUOUS):
                continue
            review_items.append({
                "match_id": match.match_id,
                "status": match.status,
                "question": (
                    f"Review {match.original_marks} "
                    f"(proposed {match.proposed_corresponding_mark!r}): "
                    + ("; ".join(match.contradictions) if match.contradictions
                       else "; ".join(match.missing_evidence)
                       or "confirm, reject or correct the proposal")
                ),
            })
        return {
            "schema": "steelspec-a006-identity-review-1",
            "assembly_reference": "A006",
            "design_generation_fingerprint": self.generation_fingerprint,
            "design_generation_impact": "NONE",
            "independent_verification": False,
            "fabrication_ready": False,
            "status_counts": counts,
            "provisional_matches": len(self.provisional),
            "engineering_confirmed_matches": len(self.confirmed),
            "review_items": review_items,
            "matches": [match.as_review_mapping() for match in self.matches],
            "notes": list(self.notes),
        }


def _registry(registry: SourceRegistry | None) -> SourceRegistry:
    return registry if registry is not None else DEFAULT_SOURCE_REGISTRY


def _validate_page(entry: RegisteredSource, page_number: int | None, *, label: str) -> int:
    if page_number is None:
        raise IdentityMatchRefused(
            REFUSED_PAGE_REQUIRED,
            f"{label} must cite a page; a correspondence without a page is not traceable.",
        )
    if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
        raise IdentityMatchRefused(
            REFUSED_PAGE_OUT_OF_RANGE,
            f"{label} page {page_number!r} is not a positive page number.",
        )
    if page_number > entry.page_count:
        raise IdentityMatchRefused(
            REFUSED_PAGE_OUT_OF_RANGE,
            f"{label} page {page_number} is beyond {entry.file_name!r}'s "
            f"{entry.page_count}-page registered count.",
        )
    return page_number


def _validate_side(
    side: MatchSide, *, side_kind: str, registry: SourceRegistry,
) -> RegisteredSource:
    if not isinstance(side, MatchSide):
        raise TypeError("a match side must be a MatchSide.")
    entry = registry.by_id(side.source_id)
    if entry is None:
        raise IdentityMatchRefused(
            REFUSED_SOURCE_UNREGISTERED,
            f"{side_kind} source {side.source_id!r} is not registered; only registered "
            "sources may take part in an identity proposal.",
        )
    if side.role != entry.role:
        raise IdentityMatchRefused(
            REFUSED_ROLE_MISMATCH,
            f"{side_kind} source {side.source_id!r} is registered {entry.role!r}, not "
            f"{side.role!r}.",
        )
    eligible = DESIGN_SOURCE_ROLES if side_kind == SIDE_DESIGN else COMPARISON_ONLY_ROLES
    if entry.role not in eligible:
        raise IdentityMatchRefused(
            REFUSED_ROLE_INELIGIBLE,
            f"{side_kind} side source {side.source_id!r} is registered {entry.role!r}; "
            f"that role is not eligible for the {side_kind} side. Fabrication/comparison "
            "evidence never becomes design-side evidence.",
        )
    if not (isinstance(side.original_mark, str) and side.original_mark.strip()):
        raise IdentityMatchRefused(
            REFUSED_NOT_PROPOSED,
            f"{side_kind} side must carry the original mark read from the drawing.",
        )
    _validate_page(entry, side.page_number, label=f"{side_kind} side {side.original_mark}")
    return entry


def _validate_evidence(
    item: MatchEvidence, *, registry: SourceRegistry,
) -> RegisteredSource:
    entry = registry.by_id(item.source_id)
    if entry is None:
        raise IdentityMatchRefused(
            REFUSED_SOURCE_UNREGISTERED,
            f"evidence source {item.source_id!r} is not registered.",
        )
    if item.role != entry.role:
        raise IdentityMatchRefused(
            REFUSED_ROLE_MISMATCH,
            f"evidence source {item.source_id!r} is registered {entry.role!r}, not "
            f"{item.role!r}.",
        )
    eligible = DESIGN_SOURCE_ROLES if item.side == SIDE_DESIGN else COMPARISON_ONLY_ROLES
    if entry.role not in eligible:
        raise IdentityMatchRefused(
            REFUSED_ROLE_INELIGIBLE,
            f"{item.side} evidence source {item.source_id!r} is registered {entry.role!r}; "
            "a comparison/fabrication source is never design-side evidence.",
        )
    _validate_page(entry, item.page_number, label=f"{item.side} evidence")
    return entry


def _provenance(
    sides: Sequence[MatchSide | None],
    evidence: Sequence[MatchEvidence],
    registry: SourceRegistry,
) -> tuple[str, ...]:
    items: set[str] = set()
    for side in sides:
        if side is None:
            continue
        entry = registry.by_id(side.source_id)
        assert entry is not None
        items.add(
            f"{entry.source_id}:{entry.content_sha256}:"
            f"{side.drawing_number or 'UNSTATED'}:p{side.page_number}:r{side.revision or 'UNSTATED'}"
        )
    for item in evidence:
        entry = registry.by_id(item.source_id)
        assert entry is not None
        items.add(
            f"{entry.source_id}:{entry.content_sha256}:"
            f"{item.drawing_number or 'UNSTATED'}:p{item.page_number}:r{item.revision or 'UNSTATED'}"
        )
    return tuple(sorted(items))


def _proposal_supported(match: CrossDrawingMatch) -> bool:
    """Whether the proposed mark appears in the SHOP-side evidence or the shop original."""
    if match.proposed_corresponding_mark is None:
        return False
    if (match.shop_side is not None
            and match.proposed_corresponding_mark == match.shop_side.original_mark):
        return True
    needle = match.proposed_corresponding_mark
    for item in match.evidence:
        if item.side != SIDE_SHOP:
            continue
        if item.value == needle or needle in item.statement:
            return True
    return False


def _reviewed(
    match: CrossDrawingMatch,
    *,
    status: str,
    decision: str,
    reviewer: str,
    recorded_on: str,
    note: str,
    proposed_corresponding_mark: str | None = None,
) -> CrossDrawingMatch:
    if not (isinstance(reviewer, str) and reviewer.strip()):
        raise ValueError("a review decision needs a reviewer.")
    if not (isinstance(recorded_on, str) and recorded_on.strip()):
        raise ValueError("a review decision needs its recorded_on date.")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {list(STATUSES)}.")
    new_proposed = (
        match.proposed_corresponding_mark
        if proposed_corresponding_mark is None else proposed_corresponding_mark
    )
    entry = AuditEntry(
        action=decision,
        reviewer=reviewer,
        recorded_on=recorded_on,
        note=note,
        previous_status=match.status,
        new_status=status,
        previous_proposed_mark=match.proposed_corresponding_mark,
        new_proposed_mark=new_proposed,
    )
    return dataclasses.replace(
        match,
        status=status,
        proposed_corresponding_mark=new_proposed,
        reviewer_decision=decision,
        reviewer=reviewer,
        review_note=note,
        audit=match.audit + (entry,),
    )


def propose_match(
    *,
    match_id: str,
    design_side: MatchSide | None,
    shop_side: MatchSide | None,
    proposed_corresponding_mark: str | None,
    evidence: Sequence[MatchEvidence],
    rationale: Sequence[str],
    contradictions: Sequence[str],
    missing_evidence: Sequence[str],
    assessment: str,
    confidence: str,
    confidence_basis: str,
    status: str | None = None,
    hypothesis: str | None = None,
    assembly_reference: str = "A006",
    registry: SourceRegistry | None = None,
    generation: DesignSourceGeneration | None = None,
    reviewer: str = "SYSTEM_SEED",
    recorded_on: str = "2026-10-29",
    note: str = "",
) -> CrossDrawingMatch:
    """Record a reversible correspondence proposal, or refuse it.

    Validation is fail-closed: sides and evidence must be registered, role-eligible, and on
    a page within the registered document. If a frozen generation is supplied, the design
    side must be one the gate admitted and the shop side must NOT be; the result binds the
    generation's fingerprint and never changes the generation itself.
    """
    if not (isinstance(match_id, str) and match_id.strip()):
        raise ValueError("match_id must be a non-empty string.")
    if design_side is None and shop_side is None:
        raise IdentityMatchRefused(
            REFUSED_NO_SIDES, "a match record must carry at least one drawing side.")
    if status is not None and status not in STATUSES:
        raise ValueError(f"status must be one of {list(STATUSES)}.")
    if status not in (None, STATUS_PROVISIONAL, STATUS_AMBIGUOUS):
        raise IdentityMatchRefused(
            REFUSED_INITIAL_STATUS,
            "a proposal begins PROVISIONAL or AMBIGUOUS; CONFIRMED and REJECTED are "
            "reviewer decisions, never an initial proposal state.",
        )
    if assessment not in ASSESSMENTS:
        raise ValueError(f"assessment must be one of {list(ASSESSMENTS)}.")
    if confidence not in CONFIDENCE_LEVELS:
        raise ValueError(f"confidence must be one of {list(CONFIDENCE_LEVELS)}.")

    reg = _registry(registry)
    if design_side is not None:
        _validate_side(design_side, side_kind=SIDE_DESIGN, registry=reg)
    if shop_side is not None:
        _validate_side(shop_side, side_kind=SIDE_SHOP, registry=reg)
    evidence_tuple = tuple(evidence)
    for item in evidence_tuple:
        if not isinstance(item, MatchEvidence):
            raise TypeError("every evidence item must be a MatchEvidence.")
        _validate_evidence(item, registry=reg)

    fingerprint = None
    if generation is not None:
        if not isinstance(generation, DesignSourceGeneration):
            raise IdentityMatchRefused(
                REFUSED_NOT_A_GENERATION,
                "the review binds only to a frozen DesignSourceGeneration.",
            )
        if (design_side is not None
                and design_side.source_id not in generation.admitted_source_ids):
            raise IdentityMatchRefused(
                REFUSED_DESIGN_SOURCE_NOT_ADMITTED,
                f"design source {design_side.source_id!r} is not admitted to the frozen "
                "generation; a review cannot make it a design input.",
            )
        if (shop_side is not None
                and shop_side.source_id in generation.admitted_source_ids):
            raise IdentityMatchRefused(
                REFUSED_SHOP_SOURCE_ADMITTED,
                f"shop source {shop_side.source_id!r} is admitted to the frozen "
                "generation; fabrication evidence must remain comparison-only.",
            )
        fingerprint = generation_fingerprint(generation)

    resolved_status = status
    if resolved_status is None:
        resolved_status = (
            STATUS_AMBIGUOUS
            if contradictions
            or assessment != ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE
            or design_side is None or shop_side is None
            or proposed_corresponding_mark is None
            else STATUS_PROVISIONAL
        )
    if resolved_status == STATUS_PROVISIONAL and (
        contradictions
        or assessment != ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE
        or design_side is None or shop_side is None
        or proposed_corresponding_mark is None
    ):
        raise IdentityMatchRefused(
            REFUSED_INITIAL_STATUS,
            "a contradicted or incomplete record cannot begin PROVISIONAL; record it as "
            "AMBIGUOUS until the missing or conflicting evidence is addressed.",
        )

    audit = (AuditEntry(
        action="PROPOSED",
        reviewer=reviewer,
        recorded_on=recorded_on,
        note=note or "Proposal recorded.",
        previous_status=None,
        new_status=resolved_status,
        previous_proposed_mark=None,
        new_proposed_mark=proposed_corresponding_mark,
    ),)

    return CrossDrawingMatch(
        match_id=match_id,
        assembly_reference=assembly_reference,
        design_side=design_side,
        shop_side=shop_side,
        proposed_corresponding_mark=proposed_corresponding_mark,
        evidence=evidence_tuple,
        rationale=tuple(rationale),
        contradictions=tuple(contradictions),
        missing_evidence=tuple(missing_evidence),
        assessment=assessment,
        confidence=confidence,
        confidence_basis=confidence_basis,
        status=resolved_status,
        hypothesis=hypothesis,
        reviewer_decision="PROPOSED",
        reviewer=reviewer,
        review_note=note or None,
        audit=audit,
        design_generation_fingerprint=fingerprint,
        provenance=_provenance((design_side, shop_side), evidence_tuple, reg),
    )


def confirmation_blocker(match: CrossDrawingMatch) -> str | None:
    """Why confirmation is unavailable, or None when it is available.

    The workflow surface uses this so it offers exactly the actions the immutable
    confirmation rule would accept; it does not re-implement or weaken that rule.
    """
    if match.status == STATUS_REJECTED:
        return "REJECTED"
    if match.proposed_corresponding_mark is None:
        return "NO_PROPOSAL"
    if match.contradictions:
        return "CONTRADICTION"
    if match.assessment != ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE:
        return "ASSESSMENT"
    if not match.confirming_evidence:
        return "NO_CONFIRMING_EVIDENCE"
    if not _proposal_supported(match):
        return "PROPOSAL_UNSUPPORTED"
    return None


def confirm_match(
    match: CrossDrawingMatch, *, reviewer: str, recorded_on: str, note: str,
) -> CrossDrawingMatch:
    """Accept a proposed correspondence as a HUMAN review decision.

    Refused when the proposal is missing, contradicted, has no DESIGN-side confirming
    evidence beyond section similarity, or proposes a mark not present in the SHOP evidence.
    CONFIRMED still means only "a reviewer accepted this match"; it is not engineering
    approval, independent verification or fabrication readiness.
    """
    blocker = confirmation_blocker(match)
    if blocker == "REJECTED":
        raise IdentityMatchRefused(
            REFUSED_NOT_PROPOSED, "a rejected match is not confirmed; propose it again.")
    if blocker == "NO_PROPOSAL":
        raise IdentityMatchRefused(
            REFUSED_NOT_PROPOSED, "there is no proposed corresponding mark to confirm.")
    if blocker == "CONTRADICTION":
        raise IdentityMatchRefused(
            REFUSED_CONTRADICTION,
            "contradictory evidence must be resolved or deferred before confirmation: "
            + "; ".join(match.contradictions),
        )
    if blocker == "ASSESSMENT":
        raise IdentityMatchRefused(
            REFUSED_NO_CONFIRMING_EVIDENCE,
            f"the assessment is {match.assessment!r}; only a compatible, non-contradicted "
            "record can be confirmed.",
        )
    if blocker == "NO_CONFIRMING_EVIDENCE":
        raise IdentityMatchRefused(
            REFUSED_NO_CONFIRMING_EVIDENCE,
            "section-size similarity alone is insufficient; confirmation needs DESIGN-side "
            "schedule/detail/connection/location/direct-reference evidence.",
        )
    if blocker == "PROPOSAL_UNSUPPORTED":
        raise IdentityMatchRefused(
            REFUSED_PROPOSAL_UNSUPPORTED,
            f"the proposed mark {match.proposed_corresponding_mark!r} does not appear in "
            "the SHOP-side evidence, so the proposal is not supported by the record.",
        )
    return _reviewed(
        match, status=STATUS_CONFIRMED, decision="CONFIRMED",
        reviewer=reviewer, recorded_on=recorded_on, note=note,
    )


def reject_match(
    match: CrossDrawingMatch, *, reviewer: str, recorded_on: str, note: str,
) -> CrossDrawingMatch:
    """Refuse the proposed correspondence. The original marks are unchanged."""
    return _reviewed(
        match, status=STATUS_REJECTED, decision="REJECTED",
        reviewer=reviewer, recorded_on=recorded_on, note=note,
    )


def correct_match(
    match: CrossDrawingMatch, *, corrected_mark: str, reviewer: str,
    recorded_on: str, note: str,
) -> CrossDrawingMatch:
    """Replace the PROPOSAL with a corrected mark, preserving both original marks.

    A correction reopens the match as PROVISIONAL. It never edits a drawing, a source mark
    or the earlier audit entry; the audit records the previous and new proposal.
    """
    if not (isinstance(corrected_mark, str) and corrected_mark.strip()):
        raise ValueError("corrected_mark must be a non-empty string.")
    if corrected_mark == match.proposed_corresponding_mark:
        raise IdentityMatchRefused(
            REFUSED_NO_CHANGE, "the corrected mark is the same as the proposal.")
    return _reviewed(
        match, status=STATUS_PROVISIONAL, decision="CORRECTED",
        reviewer=reviewer, recorded_on=recorded_on, note=note,
        proposed_corresponding_mark=corrected_mark,
    )


def defer_match(
    match: CrossDrawingMatch, *, reviewer: str, recorded_on: str, note: str,
) -> CrossDrawingMatch:
    """Leave the correspondence unresolved. DEFERRED is recorded as AMBIGUOUS."""
    return _reviewed(
        match, status=STATUS_AMBIGUOUS, decision="DEFERRED",
        reviewer=reviewer, recorded_on=recorded_on, note=note,
    )


# ======================================================================================
# THE A006 SEED — evidence recorded from the design sources and FABS.
#
# All design-side citations are the permitted structural set. All shop-side citations are
# FABS, registered FABRICATION_COMPARISON. No ASSY/GA fact is used. No direct A006/mark
# cross-reference exists on any of these pages, so nothing is seeded CONFIRMED.
# ======================================================================================
_STRUCTURAL = "a006-design-structural-38958"
_FABS = "a006-comparison-fabs"


def _side(source_id: str, role: str, drawing: str, page: int, revision: str,
          mark: str, section: str | None, *, length_mm=None, quantity=None) -> MatchSide:
    return MatchSide(
        source_id=source_id, role=role, drawing_number=drawing, page_number=page,
        revision=revision, original_mark=mark, section=section,
        length_mm=length_mm, quantity=quantity,
    )


def _ev(side: str, source_id: str, role: str, drawing: str, page: int, revision: str,
        kind: str, statement: str, *, value: str | None = None,
        direct_link: bool = False, supports_confirmation: bool = False) -> MatchEvidence:
    return MatchEvidence(
        side=side, source_id=source_id, role=role, drawing_number=drawing,
        page_number=page, revision=revision, kind=kind, statement=statement,
        value=value, direct_link=direct_link,
        supports_confirmation=supports_confirmation,
    )


def seed_a006_identity_hypotheses(
    *, generation: DesignSourceGeneration,
    registry: SourceRegistry | None = None,
    recorded_on: str = "2026-10-29",
) -> A006IdentityReview:
    """The A006 hypotheses, recorded against their actual source pages.

    `generation` is REQUIRED: the design-derived result is produced and frozen first, and
    every seeded match is bound to its fingerprint. The review never generates a schedule.

    B8↔055X, B16↔CL006 and B6↔054X are AMBIGUOUS; none is PROVISIONAL or CONFIRMED. The B6
    schedule reads 250PFC on S101-S103, but detail applicability and 054X's connection
    geometry remain unresolved. PL032, PL052 and C1 89x6 SHS have no invented counterpart.
    """
    reg = _registry(registry)
    structural_entry = reg.by_id(_STRUCTURAL)
    fab_entry = reg.by_id(_FABS)
    if structural_entry is None or fab_entry is None:
        raise IdentityMatchRefused(
            REFUSED_SOURCE_UNREGISTERED,
            "the A006 seed requires the registered structural design source and FABS "
            "comparison source.",
        )
    design_role = structural_entry.role
    shop_role = fab_entry.role

    def design(drawing, page, revision, mark, section, **kwargs):
        return _side(_STRUCTURAL, design_role, drawing, page, revision, mark, section, **kwargs)

    def shop(drawing, page, revision, mark, section, **kwargs):
        return _side(_FABS, shop_role, drawing, page, revision, mark, section, **kwargs)

    def dev(drawing, page, revision, kind, statement, **kwargs):
        return _ev(SIDE_DESIGN, _STRUCTURAL, design_role, drawing, page, revision,
                   kind, statement, **kwargs)

    def sev(drawing, page, revision, kind, statement, **kwargs):
        return _ev(SIDE_SHOP, _FABS, shop_role, drawing, page, revision,
                   kind, statement, **kwargs)

    matches: list[CrossDrawingMatch] = []

    # B8 230PFC <-> 055X 230x75PFC -------------------------------------------------
    matches.append(propose_match(
        match_id="a006-id-b8-055x",
        hypothesis="Structural B8, 230 PFC ↔ fabrication 055X, 230×75 PFC",
        design_side=design("S101", 4, "F", "B8", "230PFC"),
        shop_side=shop("055X", 45, "2", "055X", "230x75PFC",
                       length_mm=8314, quantity=1),
        proposed_corresponding_mark="055X",
        evidence=(
            dev("S101", 4, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B8 = 230PFC.",
                value="230PFC", supports_confirmation=True),
            dev("S102", 5, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B8 = 230PFC.",
                value="230PFC", supports_confirmation=True),
            dev("S102", 5, "F", EVIDENCE_DETAIL_REFERENCE,
                "Visual review: the S102 plan calls out detail 30/S401 at the B8 beam.",
                value="30/S401 at B8", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_DETAIL_REFERENCE,
                "Detail 30 (keyed S102) shows a 89x6 SHS (C1) with a 10 mm cap plate and "
                "6 mm FWAR to a PFC. It does not show a 75x5 SHS, CL006 cleats or PL052.",
                value="30/S102", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_CONNECTION,
                "Detail 30's connection is the C1 89x6 SHS column to the PFC; it is not the "
                "2x150 mm 75x5 SHS cleat arrangement drawn on 055X.",
                value="C1 89x6 SHS", supports_confirmation=False),
            sev("055X", 45, "2", EVIDENCE_SECTION,
                "FABS p45 states 055X = 230x75PFC.", value="230x75PFC"),
            sev("055X", 45, "2", EVIDENCE_LENGTH,
                "FABS p45 states 055X length 8314 mm.", value="8314"),
            sev("055X", 45, "2", EVIDENCE_QUANTITY,
                "FABS p45 states 055X quantity 1.", value="1"),
            sev("055X", 45, "2", EVIDENCE_SECTION,
                "FABS p45 also states CL006 = 75x5.0SHS, 150 mm, qty 2.",
                value="CL006 75x5.0SHS"),
            sev("055X", 45, "2", EVIDENCE_SECTION,
                "FABS p45 also states PL052 = 180x10FL, 180 mm, qty 1.",
                value="PL052 180x10FL"),
        ),
        rationale=(
            "B8 is explicitly scheduled as 230PFC, and the S102 plan calls detail 30/S401 "
            "at B8. The 230PFC section is compatible with 055X 230x75PFC.",
            "The B8 callout detail 30 is the C1 89x6 SHS column connection to a PFC, not "
            "the 75x5 SHS/180x10 cleat arrangement shown on 055X. The section/location "
            "evidence does not establish that B8 is 055X.",
            "No design page states 055X or A006; no design detail shows CL006 or PL052.",
        ),
        contradictions=(
            "The prior B8 evidence treating detail 29/30 as 230PFC + 75x5 SHS is not what "
            "the sheet shows: detail 29 is the B1/B2 brace, detail 30 is the C1 89x6 SHS "
            "connection.",
            "Detail 30 at B8 shows a C1 89x6 SHS connection, while 055X carries two 150 mm "
            "75x5 SHS cleats and a 180x10 FL plate; the connection geometry does not match.",
        ),
        missing_evidence=(
            "No design detail shows the 2xCL006 / PL052 arrangement at B8.",
            "No design page states 055X or A006.",
            "The design schedule states no length, quantity or location for B8.",
        ),
        assessment=ASSESSMENT_INSUFFICIENT_EVIDENCE,
        confidence=CONFIDENCE_LOW,
        confidence_basis=(
            "B8's 230PFC section and plan location are explicit, but the only B8 detail "
            "callout is the C1 89x6 SHS connection; no 055X/CL006/PL052 geometry or direct "
            "cross-reference exists."
        ),
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    # B16 75x5 SHS <-> CL006 75x5.0SHS ---------------------------------------------
    matches.append(propose_match(
        match_id="a006-id-b16-cl006",
        hypothesis="Structural B16, 75×5 SHS ↔ fabrication CL006, 75×5.0 SHS",
        design_side=design("S101", 4, "F", "B16", "75x5 SHS"),
        shop_side=shop("055X", 45, "2", "CL006", "75x5.0SHS",
                       length_mm=150, quantity=2),
        proposed_corresponding_mark="CL006",
        evidence=(
            dev("S101", 4, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B16 = 75x5 SHS.",
                value="75x5 SHS", supports_confirmation=True),
            dev("S102", 5, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B16 = 75x5 SHS.",
                value="75x5 SHS", supports_confirmation=True),
            dev("S103", 6, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B16 = 75x5 SHS.",
                value="75x5 SHS", supports_confirmation=True),
            dev("S101", 4, "F", EVIDENCE_VISUAL_REVIEW,
                "Visual review: the S101 plan calls out detail 38/S401 at the B15/B16/B17 "
                "group.",
                value="38/S401 at B16", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_DETAIL_REFERENCE,
                "Detail 38 (keyed S101) names B17 and B16 and shows a 75x5 SHS member with "
                "a 250x240x10 end plate, 6 FWAR, and a 60x8 flat bar balustrade at 100 CRS.",
                value="38/S101", supports_confirmation=True),
            dev("S401", 12, "E", EVIDENCE_DIMENSION,
                "Detail 38 dimensions a 250x240x10 end plate at the B16/B17 member.",
                value="250x240x10 end plate", supports_confirmation=False),
            sev("055X", 45, "2", EVIDENCE_SECTION,
                "FABS p45 states CL006 = 75x5.0SHS.", value="75x5.0SHS"),
            sev("055X", 45, "2", EVIDENCE_LENGTH,
                "FABS p45 states CL006 length 150 mm.", value="150"),
            sev("055X", 45, "2", EVIDENCE_QUANTITY,
                "FABS p45 states CL006 quantity 2.", value="2"),
            sev("055X", 45, "2", EVIDENCE_CONNECTION,
                "FABS p45 draws 2xCL006 welded at one end of the 055X member; they are a "
                "cleat pair, not a member with a 250x240x10 end plate.",
                value="2xCL006 on 055X", supports_confirmation=False),
        ),
        rationale=(
            "B16 is scheduled as 75x5 SHS on S101, S102 and S103 (Rev F, 23.02.18), and "
            "detail 38 shows B16 as a 75x5 SHS member with a 250x240x10 end plate in the "
            "B15/B16/B17 group.",
            "CL006 is two 150 mm 75x5.0SHS cleats welded to 055X (qty 2). The section is "
            "equal, but the quantity, end-plate geometry, role and location differ.",
            "No design page states CL006 or A006; equal section is insufficient.",
        ),
        contradictions=(
            "Detail 38 shows one B16 75x5 SHS member with a 250x240x10 end plate; FABS p45 "
            "shows two 150 mm CL006 cleats welded to 055X, with no 250x240x10 end plate.",
        ),
        missing_evidence=(
            "No B16 member length or full end-connection geometry is dimensioned.",
            "No direct CL006 or A006 reference appears on any design page.",
        ),
        assessment=ASSESSMENT_CONTRADICTED,
        confidence=CONFIDENCE_LOW,
        confidence_basis=(
            "Design detail 38 and FABS p45 show different quantities, end-plate geometry "
            "and roles for B16 and CL006; only the section size is equal."
        ),
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    # B6 250PFC <-> 054X 250x90PFC — section agrees; connection/detail do not --------
    matches.append(propose_match(
        match_id="a006-id-b6-054x",
        hypothesis="Structural B6, 250 PFC ↔ fabrication 054X, 250×90 PFC",
        design_side=design("S101", 4, "F", "B6", "250PFC"),
        shop_side=shop("054x", 44, "2", "054x", "250x90PFC",
                       length_mm=8178, quantity=1),
        proposed_corresponding_mark="054X",
        evidence=(
            dev("S101", 4, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B6 = 250PFC.",
                value="250PFC", supports_confirmation=False),
            dev("S102", 5, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B6 = 250PFC.",
                value="250PFC", supports_confirmation=False),
            dev("S103", 6, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Beam schedule states B6 = 250PFC.",
                value="250PFC", supports_confirmation=False),
            dev("S101", 4, "F", EVIDENCE_VISUAL_REVIEW,
                "Visual review: detail bubble 21/S401 is called out at the B6 beam; S401 "
                "detail 21/S101 is a 250PFC end-plate detail and does not name B6, so its "
                "applicability to B6 is unconfirmed.",
                value="21/S401", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_DETAIL_REFERENCE,
                "Detail 21/S101 shows a 250PFC with a 150x90 end plate and 2-M20 8.8/S "
                "bolts; it does not name B6.",
                value="21/S101", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_DIMENSION,
                "Detail 21/S101 dimensions a 150x90 end plate with 2-M20 8.8/S bolts.",
                value="150x90 end plate", supports_confirmation=False),
            sev("054x", 44, "2", EVIDENCE_SECTION,
                "FABS p44 states 054x = 250x90PFC.", value="250x90PFC"),
            sev("054x", 44, "2", EVIDENCE_LENGTH,
                "FABS p44 states 054x length 8178 mm.", value="8178"),
            sev("054x", 44, "2", EVIDENCE_QUANTITY,
                "FABS p44 states 054x quantity 1.", value="1"),
            sev("054x", 44, "2", EVIDENCE_DIMENSION,
                "FABS p44 draws PL032 82x10PL at the 054x ends and 14 mm holes at 600 CRS; "
                "detail 21 shows a 150x90 end plate and 2-M20 bolts, with no 82x10PL or "
                "600 CRS holes.",
                value="PL032 82x10PL / 600 CRS"),
        ),
        rationale=(
            "The B6↔054X hypothesis cannot be seeded as PROVISIONAL. The corrected source "
            "evidence states B6 = 250PFC on S101, S102 and S103 (Rev F, 23.02.18), so the "
            "section agrees with 054X's 250x90PFC. But no design page names 054X or A006, "
            "and detail 21/S101 does not name B6.",
            "Although B6 is 250PFC, 054X's 82x10PL end plates and 600 CRS hole pattern do "
            "not match detail 21's 150x90 end plate and 2-M20 bolts. No correspondence is "
            "asserted.",
        ),
        contradictions=(
            "Visual review: detail 21/S401 at the B6 beam is a 250PFC detail; detail "
            "21/S101 does not name B6.",
            "FABS 054X has 82x10PL plates and 600 CRS holes; detail 21 has a 150x90 EP and "
            "2-M20 bolts, so the connection geometry differs even at 250PFC.",
        ),
        missing_evidence=(
            "No design page links B6 to the 054X member or to A006 membership.",
            "No design page states 054X or A006.",
        ),
        assessment=ASSESSMENT_CONTRADICTED,
        confidence=CONFIDENCE_LOW,
        confidence_basis=(
            "The schedule explicitly states B6 = 250PFC on S101-S103, but detail 21/S101 "
            "does not name B6 and 054X's connection geometry differs; no source links B6 "
            "to 054X or A006."
        ),
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    # PL032 — no design counterpart -------------------------------------------------
    matches.append(propose_match(
        match_id="a006-id-pl032-unresolved",
        hypothesis="Fabrication PL032, 82×10 PL — structural counterpart unresolved",
        design_side=None,
        shop_side=shop("054x", 44, "2", "PL032", "82x10PL",
                       length_mm=218, quantity=2),
        proposed_corresponding_mark=None,
        evidence=(
            sev("054x", 44, "2", EVIDENCE_SECTION,
                "FABS p44 states PL032 = 82x10PL.", value="82x10PL"),
            sev("054x", 44, "2", EVIDENCE_LENGTH,
                "FABS p44 states PL032 length 218 mm.", value="218"),
            sev("054x", 44, "2", EVIDENCE_QUANTITY,
                "FABS p44 states PL032 quantity 2.", value="2"),
            dev("S401", 12, "E", EVIDENCE_ABSENCE,
                "S401 plate details show 250x20 PL, 250x90x10 PL, 10 mm plates and 100x10 "
                "stiffeners; no 82x10 plate is shown or named PL032."),
            dev("S402", 13, "B", EVIDENCE_ABSENCE,
                "S402 shows a 100x10 stiffener and 10 mm plates; no 82x10 plate is shown "
                "or named PL032."),
        ),
        rationale=(
            "PL032 is a fabrication plate mark. The design steel details show different "
            "plate sizes and never name PL032 or an 82x10 plate.",
            "No structural counterpart is proposed; inventing one from plate similarity "
            "would be an unsupported identity claim.",
        ),
        contradictions=(),
        missing_evidence=(
            "No design-source 82x10 plate or PL032 mark.",
            "No design location, connection or A006 membership for PL032.",
        ),
        assessment=ASSESSMENT_NO_DESIGN_COUNTERPART,
        confidence=CONFIDENCE_NONE,
        confidence_basis="No design-source counterpart was found.",
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    # PL052 — no design counterpart -------------------------------------------------
    matches.append(propose_match(
        match_id="a006-id-pl052-unresolved",
        hypothesis="Fabrication PL052, 180×10 FL — structural counterpart unresolved",
        design_side=None,
        shop_side=shop("055X", 45, "2", "PL052", "180x10FL",
                       length_mm=180, quantity=1),
        proposed_corresponding_mark=None,
        evidence=(
            sev("055X", 45, "2", EVIDENCE_SECTION,
                "FABS p45 states PL052 = 180x10FL.", value="180x10FL"),
            sev("055X", 45, "2", EVIDENCE_LENGTH,
                "FABS p45 states PL052 length 180 mm.", value="180"),
            sev("055X", 45, "2", EVIDENCE_QUANTITY,
                "FABS p45 states PL052 quantity 1.", value="1"),
            dev("S401", 12, "E", EVIDENCE_ABSENCE,
                "S401 flat bars are 60x5/60x6; no 180x10 flat bar or PL052 mark is shown."),
            dev("S402", 13, "B", EVIDENCE_ABSENCE,
                "S402 shows a 100x10 stiffener and 10 mm plates; no 180x10 flat bar or "
                "PL052 mark is shown."),
        ),
        rationale=(
            "PL052 is a fabrication flat-bar mark. The design steel details show 60x5/60x6 "
            "flat bars and no 180x10 flat bar; no counterpart is proposed.",
        ),
        contradictions=(),
        missing_evidence=(
            "No design-source 180x10 flat bar or PL052 mark.",
            "No design location, connection or A006 membership for PL052.",
        ),
        assessment=ASSESSMENT_NO_DESIGN_COUNTERPART,
        confidence=CONFIDENCE_NONE,
        confidence_basis="No design-source counterpart was found.",
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    # C1 89x6 SHS — design mark with no A006 counterpart ----------------------------
    matches.append(propose_match(
        match_id="a006-id-c1-89x6-unresolved",
        hypothesis="Structural C1, 89×6 SHS — A006 relationship unresolved",
        design_side=design("S101", 4, "F", "C1", "89x6 SHS"),
        shop_side=None,
        proposed_corresponding_mark=None,
        evidence=(
            dev("S100", 3, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Column schedule states C1 = 89x6 SHS.",
                value="89x6 SHS", supports_confirmation=False),
            dev("S101", 4, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Column schedule states C1 = 89x6 SHS.",
                value="89x6 SHS", supports_confirmation=False),
            dev("S102", 5, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Column schedule states C1 = 89x6 SHS.",
                value="89x6 SHS", supports_confirmation=False),
            dev("S103", 6, "F", EVIDENCE_DRAWING_SCHEDULE,
                "Column schedule states C1 = 89x6 SHS.",
                value="89x6 SHS", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_DETAIL_REFERENCE,
                "Visual review: detail 30 (keyed S102) shows the C1 89x6 SHS with a 10 mm "
                "cap plate and 6 mm FWAR to a PFC; the S102 plan calls detail 30/S401 at B8.",
                value="30/S102 C1 89x6 SHS", supports_confirmation=False),
            dev("S401", 12, "E", EVIDENCE_VISUAL_REVIEW,
                "No A006 shop mark names an 89x6 SHS; the A006 shop material list has 054X, "
                "055X, CL006, PL032 and PL052 only.",
                supports_confirmation=False),
        ),
        rationale=(
            "C1 is a design column mark; S100-S103 all schedule C1 = 89x6 SHS (Rev F, "
            "23.02.18), and detail 30 shows it connected to a PFC at B8. A006's shop "
            "material list contains no 89x6 SHS, and no page links C1 to A006. The A006 "
            "relationship remains unresolved; C1 may be a separate support column.",
        ),
        contradictions=(),
        missing_evidence=(
            "No A006 fabrication mark names an 89x6 SHS.",
            "No design note defines whether C1 is part of A006 or a separate support "
            "column.",
        ),
        assessment=ASSESSMENT_NO_SHOP_COUNTERPART,
        confidence=CONFIDENCE_NONE,
        confidence_basis=(
            "The design C1 column is identified and has a detail-30 PFC connection, but "
            "A006's shop material list has no 89x6 SHS counterpart."
        ),
        status=STATUS_AMBIGUOUS,
        recorded_on=recorded_on,
        generation=generation,
    ))

    review = A006IdentityReview(
        matches=tuple(matches),
        generation_fingerprint=(
            generation_fingerprint(generation) if generation is not None else None),
        notes=(
            "Seeded from visual review of S100-S103/S401/S402 and FABS p44/p45; no "
            "direct A006 or mark cross-reference exists on any page.",
            "The S100-S103 section readings were source-verified against the original "
            "page images (B6 250PFC, B16 75x5 SHS, C1 89x6 SHS; Rev F, 23.02.18). The "
            "correction establishes no A006 membership and no fabrication identity.",
            "B6↔054X is AMBIGUOUS/CONTRADICTED: the corrected schedule reads B6 = 250PFC on "
            "S101-S103, but detail 21 does not name B6 and 054X's connection geometry "
            "differs. The section alone does not establish the fabrication identity.",
            "B8↔055X is AMBIGUOUS/INSUFFICIENT: detail 30 at B8 is the C1 89x6 SHS "
            "connection, not the 230PFC + 75x5 SHS arrangement previously claimed.",
            "B16↔CL006 is AMBIGUOUS/CONTRADICTED: equal 75x5 section on S101-S103, but B16 "
            "is a detail-38 member with a 250x240x10 end plate and CL006 is two 150 mm "
            "cleats on 055X.",
            "No match is PROVISIONAL or CONFIRMED; no engineering decision is implied.",
        ),
    )
    # Seed records must be bound to the generation they were reviewed against.
    if generation is not None:
        for match in review.matches:
            if match.design_generation_fingerprint != review.generation_fingerprint:
                raise IdentityMatchRefused(
                    REFUSED_GENERATION_MISMATCH,
                    "a seeded match carries a different generation fingerprint.",
                )
    return review
