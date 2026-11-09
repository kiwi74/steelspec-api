"""THE SHARED VOCABULARY OF A REVIEWED RECORD — kinds, provenance, evidence, revision.

WHY THIS MODULE EXISTS
======================
Five dependency-light decision modules each defined the SAME four-kind vocabulary and the
same provenance mapping, and three readiness/evidence modules each defined the same revision
parser and "highest revision, one only" rule. They were copied rather than imported because
the one canonical provenance definition (`reviewed_connection_specification`) reaches CadQuery
at import time, and because these record modules are deliberately dependency-light. The copies
had already begun to drift, and no test compared any two of them.

This module is the ONE leaf they can share. It imports only the standard library. It must never
import `app.config`, `app.supabase_client`, CadQuery/OCP, `pypdf`, or any sibling `app` module:
the moment it does, every light decision module inherits that weight and the re-exports below
become circular.

WHAT IS SHARED, AND WHAT IS DELIBERATELY NOT
============================================
SHARED because the implementations are genuinely identical:
  - the four decision kinds and `RESOLVED_KINDS`;
  - the provenance labels and `DECISION_PROVENANCE`;
  - the revision parser (including `^\\d+$`, which accepts a trailing newline — copying the
    existing rule exactly matters more than tidying it);
  - `governing_row`, used ONLY by the plate-hole datum and plate-joint readiness gates, whose
    row eligibility, unusable-revision handling and tie refusal are identical;
  - the `StoreRead` marker (a read that did NOT answer is not an empty history);
  - the two-term DECISION evidence address (`evidence_document_id` + `evidence_page`), which is
    uniform across the six decision records;
  - `is_plate_family`, the one classification of a CATALOGUE family as a plate.

NOT shared, because the semantics genuinely differ:
  - `plate_hole_source_evidence` orders eligible rows BEFORE selecting and treats an unusable
    revision in an eligible row as fatal; it uses `revision_of` only.
  - `member_section_identities` orders by `(decision_sequence, review_revision, recorded_at)`;
    a highest-revision rule would select the wrong decision.
  - The source-address shapes are different granularities (document id vs SHA vs display
    drawing); they are not interchangeable and are not collapsed here.
  - Decision RECORD dataclasses and their validators stay in their own modules.

NOTHING HERE DECIDES AN IDENTITY. A decision row that exists is not a resolved identity; only
`RESOLVED_*` with an actual value may authorise, and that rule remains in each record module.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from typing import Any

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "PROVENANCE_NONE",
    "PROVENANCE_HUMAN_REVIEWED",
    "PROVENANCE_HUMAN_SUPPLEMENTED",
    "PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS",
    "DECISION_PROVENANCE",
    "STORE_READ",
    "STORE_UNAVAILABLE",
    "GOVERNING_NO_ROWS",
    "GOVERNING_NO_USABLE_REVISION",
    "GOVERNING_AMBIGUOUS",
    "GOVERNING_REASONS",
    "PLATE_CATALOGUE_FAMILIES",
    "PLATE_ORIENTATION_FACE",
    "PLATE_ORIENTATIONS",
    "revision_of",
    "GoverningRow",
    "governing_row",
    "StoreRead",
    "DecisionEvidenceAddress",
    "is_plate_family",
]

# --------------------------------------------------------------------------------------
# Decision kinds — the SAME four strings every decision table's CHECK constraint permits.
# Order is part of the observable behaviour (refusal messages interpolate it), so it is
# fixed here exactly as the five modules already spell it.
# --------------------------------------------------------------------------------------
DECISION_RESOLVED_DOCUMENT = "RESOLVED_DOCUMENT"
DECISION_RESOLVED_HUMAN = "RESOLVED_HUMAN"
DECISION_UNRESOLVED = "UNRESOLVED"
DECISION_REJECTED = "REJECTED"
DECISION_KINDS = (
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    DECISION_REJECTED,
)
RESOLVED_KINDS = (DECISION_RESOLVED_DOCUMENT, DECISION_RESOLVED_HUMAN)

# --------------------------------------------------------------------------------------
# Provenance labels — the strings persisted in review provenance JSON and wire payloads.
# --------------------------------------------------------------------------------------
PROVENANCE_NONE = None
PROVENANCE_HUMAN_REVIEWED = "HUMAN_REVIEWED"
PROVENANCE_HUMAN_SUPPLEMENTED = "HUMAN_SUPPLEMENTED"
PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS = "DERIVED_FROM_ATTACHMENT_PLACEMENTS"

DECISION_PROVENANCE = {
    DECISION_RESOLVED_DOCUMENT: PROVENANCE_HUMAN_REVIEWED,
    DECISION_RESOLVED_HUMAN: PROVENANCE_HUMAN_SUPPLEMENTED,
    DECISION_UNRESOLVED: PROVENANCE_NONE,
    DECISION_REJECTED: PROVENANCE_NONE,
}

# --------------------------------------------------------------------------------------
# The store-read boundary. A store that could not be read is NOT a store with no rows.
# --------------------------------------------------------------------------------------
STORE_READ = "READ"
STORE_UNAVAILABLE = "UNAVAILABLE"


class StoreRead:
    """Marker for a read that distinguishes "no rows" from "the store did not answer".

    Concrete read types keep their own fields and names (`decisions` or `evidence`) and their
    frozen dataclass shape; this base adds only the shared accessor. It is deliberately NOT a
    dataclass: a frozen subclass must remain free to declare its own fields.
    """

    store_read: bool

    @property
    def answered(self) -> bool:
        """True exactly when the store answered — an empty answer is still an answer."""
        return bool(self.store_read)


# --------------------------------------------------------------------------------------
# Revision parsing and governing-row selection.
# --------------------------------------------------------------------------------------
#: Copied EXACTLY from the three existing parsers. `$` (not `\Z`) is intentional: it also
#: matches before a trailing newline, and the stored values that parse today must keep parsing.
_REVISION = re.compile(r"^\d+$")

GOVERNING_NO_ROWS = "NO_ROWS"
GOVERNING_NO_USABLE_REVISION = "NO_USABLE_REVISION"
GOVERNING_AMBIGUOUS = "AMBIGUOUS"
GOVERNING_REASONS = (GOVERNING_NO_ROWS, GOVERNING_NO_USABLE_REVISION, GOVERNING_AMBIGUOUS)


def revision_of(row: Mapping[str, Any], key: str) -> int | None:
    """The row's usable revision, or None. Never coerces, never accepts a bool or a float.

    `bool` is checked first because Python makes it an `int` subclass. A digit-only string is
    accepted exactly as the existing records accept it; anything else is an unusable revision.
    """
    value = row.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _REVISION.match(value):
        return int(value)
    return None


@dataclasses.dataclass(frozen=True)
class GoverningRow:
    """The ONE governing row, or the named reason none governs.

    `row` is set and `reason` is None exactly when a unique highest revision was found.
    `count` is the number of rows sharing the highest revision (1 when governing; >1 when
    ambiguous; 0 otherwise), so a caller can state the ambiguity without re-deriving it.
    """
    row: Mapping[str, Any] | None
    revision: int | None
    reason: str | None
    count: int = 0

    @property
    def governs(self) -> bool:
        return self.row is not None and self.reason is None


def governing_row(
    rows: Iterable[Any], *, revision_key: str = "review_revision",
) -> GoverningRow:
    """The row at the unique highest revision, or why none governs.

    Semantics are those of the plate-hole datum and plate-joint readiness gates, which are
    identical: non-mapping rows are ignored; rows without a usable revision cannot govern and
    are dropped; the highest revision wins; two or more at that revision cannot be told apart
    and NONE is chosen. This selector is used ONLY by those two gates — source evidence and
    member-section decisions have different rules and must not call it.
    """
    mappings = [row for row in rows if isinstance(row, Mapping)]
    usable: list[tuple[int, Mapping[str, Any]]] = []
    for row in mappings:
        revision = revision_of(row, revision_key)
        if revision is not None:
            usable.append((revision, row))
    if not usable:
        # Distinguish "no rows at all" from "rows, none usable": the two messages differ.
        return GoverningRow(
            None, None,
            GOVERNING_NO_ROWS if not mappings else GOVERNING_NO_USABLE_REVISION)
    highest = max(revision for revision, _ in usable)
    governing = [row for revision, row in usable if revision == highest]
    if len(governing) != 1:
        return GoverningRow(None, highest, GOVERNING_AMBIGUOUS, len(governing))
    return GoverningRow(governing[0], highest, None, 1)


# --------------------------------------------------------------------------------------
# The two-term DECISION evidence address. Six decision records carry exactly
# `evidence_document_id` + `evidence_page`, and nothing else in common.
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class DecisionEvidenceAddress:
    """Where a reviewed decision says it was read: the project document and its page.

    This is NOT a drawing/page capture address: `document_id` is the project document's own
    identity, not a drawing id, and the two are never substituted for one another. A record
    with no evidence holds `None`, not an empty address.
    """
    document_id: str
    page: int

    def __post_init__(self) -> None:
        if not isinstance(self.document_id, str) or not self.document_id.strip():
            raise ValueError(
                f"document_id must be a non-blank string (got {self.document_id!r}).")
        if isinstance(self.page, bool) or not isinstance(self.page, int) or self.page < 1:
            raise ValueError(f"page must be a positive whole number (got {self.page!r}).")


# --------------------------------------------------------------------------------------
# Plate-family classification.
#
# The LIVE catalogue's authoritative flat-bar family is `FLAT`; the local catalogue and the CAD
# engine spell plates `FL` and `PL`. Before this rule, the plate-joint readiness gate compared
# the raw catalogue family against `("PL", "FL")`, so a live FLAT plate was classified as a
# CARRIER while the CAD routing boundary — which maps FLAT to FL — drew it as a plate. This is
# the one classification both meanings must agree on.
#
# It takes the AUTHORITATIVE catalogue family only. It does NOT accept a section token, a mark,
# a matcher, or a dimension, and it performs no stripping, case-folding or suffix matching: an
# unknown, `OTHER`, `None`, `"flat"`, `" FLAT "`, `"PL008"` or `"250X90PFC"` is NOT a plate.
# --------------------------------------------------------------------------------------
PLATE_CATALOGUE_FAMILIES: tuple[str, ...] = ("PL", "FL", "FLAT")

#: The ONE reviewed plate orientation this product records: a plate mounted
#: perpendicular to the connection axis, its broad face against the member end. The
#: existing longitudinal flat-bar build is the ABSENT value, never a second vocabulary
#: word — absence already means it, and a spelling for "absent" would invite a caller to
#: state it as a decision.
PLATE_ORIENTATION_FACE = "FACE"
PLATE_ORIENTATIONS: tuple[str, ...] = (PLATE_ORIENTATION_FACE,)


def is_plate_family(catalogue_family: object, /) -> bool:
    """Whether an AUTHORITATIVE catalogue family denotes a plate. Exact values only.

    Classification only: this never admits geometry. `sections.cad_family_for` remains the one
    CAD admission decision, and `PLATE_CATALOGUE_FAMILIES` is pinned to its projection by test
    rather than read from it (importing `sections` would pull CadQuery into every caller).
    """
    return isinstance(catalogue_family, str) \
        and catalogue_family in PLATE_CATALOGUE_FAMILIES
