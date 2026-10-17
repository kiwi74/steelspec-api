"""J63E1 — HUMAN-RECORDED MEMBER SECTION IDENTITY: the record, its rules, and its projection.

WHAT THIS IS
============
One immutable record of a human's decision about ONE member's section identity, and one pure
function that applies those decisions to the member rows a project reconstruction hands the
pipeline. Nothing here performs I/O, reads a database, calls a matcher, builds geometry or
decides anything: it is the vocabulary and the arithmetic.

THE FOUR KINDS, AND WHAT EACH HONESTLY IS
=========================================
    RESOLVED_DOCUMENT  a reviewer read the identity from an AUTHORITATIVE DOCUMENT, which is
                       named (document + page). Provenance label: HUMAN_REVIEWED.
    RESOLVED_HUMAN     a reviewer determined the identity themselves, with no document.
                       Provenance label: HUMAN_SUPPLEMENTED. This is a HUMAN DECISION and is
                       displayed as one — never as independent authoritative verification.
    UNRESOLVED         no valid identity could be established. Records the condition; names
                       no catalogue section.
    REJECTED           an identity was refused. Records the refusal; names no catalogue
                       section.

A RESOLVED row always names an existing catalogue section — the database's foreign key
enforces it — so an identity here is a real section or nothing. Nothing in this module
invents a section, invents a catalogue row, or resolves a suffix fallback.

THE PROJECTION PRESERVES THE DRAWING'S OWN TOKEN
================================================
`project_section_identities` returns NEW member-row mappings: for a mark with a RESOLVED
decision it replaces only `section_name` (the field the adapter consumes); every other field
is copied unchanged, and the ORIGINAL extracted token is never touched — it stays where the
pipeline put it (`section_name_raw` on the persisted row) and, verbatim, on the decision
record itself (`drawing_token`). Inputs are never mutated.
"""
from __future__ import annotations

import copy
import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "DECISION_PROVENANCE",
    "PROVENANCE_NONE",
    "MemberSectionDecision",
    "validate_decision_values",
    "project_section_identities",
    "decisions_from_rows",
]

#: The closed vocabulary of decisions. It is closed on purpose: a fifth kind has to be
#: declared in the migration's CHECK constraint as well as here, so the two cannot disagree.
DECISION_RESOLVED_DOCUMENT = "RESOLVED_DOCUMENT"
DECISION_RESOLVED_HUMAN = "RESOLVED_HUMAN"
DECISION_UNRESOLVED = "UNRESOLVED"
DECISION_REJECTED = "REJECTED"
DECISION_KINDS = (
    DECISION_RESOLVED_DOCUMENT, DECISION_RESOLVED_HUMAN, DECISION_UNRESOLVED, DECISION_REJECTED,
)
RESOLVED_KINDS = (DECISION_RESOLVED_DOCUMENT, DECISION_RESOLVED_HUMAN)

#: The provenance label each kind carries, in the EXISTING 7V vocabulary (`HUMAN_REVIEWED` /
#: `HUMAN_SUPPLEMENTED`). No new label is invented, and an unresolved or rejected decision
#: carries none — there is no value to own.
PROVENANCE_NONE = None
DECISION_PROVENANCE: Mapping[str, str | None] = {
    DECISION_RESOLVED_DOCUMENT: "HUMAN_REVIEWED",
    DECISION_RESOLVED_HUMAN: "HUMAN_SUPPLEMENTED",
    DECISION_UNRESOLVED: PROVENANCE_NONE,
    DECISION_REJECTED: PROVENANCE_NONE,
}


@dataclasses.dataclass(frozen=True)
class MemberSectionDecision:
    """One recorded decision, exactly as the database holds it.

    `drawing_token` is the drawing's own string, VERBATIM. `resolved_section_name` is set only
    for a resolved kind and is a real catalogue section name. `reviewer` and `recorded_at` are
    server-controlled; this type neither reads nor invents them."""
    member_mark: str
    drawing_token: str
    decision_kind: str
    rationale: str
    review_revision: int
    reviewer: str
    resolved_section_name: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def resolved(self) -> bool:
        """True exactly when this decision names a catalogue identity."""
        return self.decision_kind in RESOLVED_KINDS

    @property
    def provenance(self) -> str | None:
        """The 7V provenance label this decision's identity carries, or None."""
        return DECISION_PROVENANCE.get(self.decision_kind)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def validate_decision_values(
    *,
    decision_kind: Any,
    rationale: Any,
    resolved_section_name: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    member_mark: Any,
    drawing_token: Any,
) -> None:
    """Refuse a decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE rules only — the same ones the table's CHECK constraints state — so a
    caller that skips the database still cannot plant a contradictory record. Whether the named
    section exists, and whether the document belongs to the project, are separate questions
    answered by different authorities (the catalogue, and authorization).
    """
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r})."
        )
    if _text(member_mark) is None:
        raise ValueError("member_mark must be a non-empty string.")
    if _text(drawing_token) is None:
        raise ValueError("drawing_token must be a non-empty string.")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable."
        )
    name = _text(resolved_section_name)
    document = _text(evidence_document_id)
    if decision_kind in RESOLVED_KINDS:
        if name is None:
            raise ValueError(
                f"a {decision_kind} decision must name a catalogue section "
                "(resolved_section_name)."
            )
    elif name is not None:
        raise ValueError(
            f"a {decision_kind} decision names no catalogue section; resolved_section_name "
            "must be absent."
        )
    if decision_kind == DECISION_RESOLVED_DOCUMENT:
        if document is None:
            raise ValueError(
                "a RESOLVED_DOCUMENT decision must name the source document it was read from."
            )
        if isinstance(evidence_page, bool) or not isinstance(evidence_page, int) \
                or evidence_page < 1:
            raise ValueError(
                f"a RESOLVED_DOCUMENT decision must name a positive page "
                f"(got evidence_page={evidence_page!r})."
            )
    else:
        if document is not None or evidence_page is not None:
            raise ValueError(
                f"a {decision_kind} decision carries no document reference; "
                "evidence_document_id and evidence_page must be absent."
            )


def project_section_identities(
    member_rows: Mapping[str, Mapping[str, Any]],
    decisions: Iterable[MemberSectionDecision],
) -> tuple[dict[str, dict[str, Any]], tuple[MemberSectionDecision, ...]]:
    """Apply RESOLVED decisions to a member-row mapping, returning NEW rows and the applied set.

    `member_rows` is the mapping a reconstruction reads (mark -> the member row the pipeline
    persisted). For each mark with a RESOLVED decision, ONLY `section_name` is replaced — with
    the catalogue identity the human recorded — and every other field is copied verbatim. A
    mark with no decision, or with an UNRESOLVED / REJECTED decision, is copied UNCHANGED: an
    unresolved decision does not resolve anything.

    The second return value is exactly the decisions that were applied, in the caller's order,
    so a reader can state which identities a human supplied and which the matcher did.

    Inputs are never mutated: every returned row is a fresh dict.
    """
    by_mark: dict[str, MemberSectionDecision] = {}
    applied: list[MemberSectionDecision] = []
    for decision in decisions:
        if not decision.resolved:
            continue
        by_mark[decision.member_mark] = decision

    projected: dict[str, dict[str, Any]] = {}
    for mark, row in member_rows.items():
        new_row = copy.deepcopy(dict(row))
        decision = by_mark.get(mark)
        if decision is not None:
            new_row["section_name"] = decision.resolved_section_name
            applied.append(decision)
        projected[mark] = new_row
    return projected, tuple(applied)


def decisions_from_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[MemberSectionDecision, ...]:
    """The recorded rows as decision records, in the order given.

    A row missing a field the record requires is REFUSED rather than filled in — a stored row
    this module cannot describe is a fault to surface, not to paper over."""
    decisions: list[MemberSectionDecision] = []
    for row in rows:
        decisions.append(
            MemberSectionDecision(
                member_mark=row["member_mark"],
                drawing_token=row["drawing_token"],
                decision_kind=row["decision_kind"],
                rationale=row["rationale"],
                review_revision=row["review_revision"],
                reviewer=row["reviewer"],
                resolved_section_name=row.get("resolved_section_name"),
                evidence_document_id=row.get("evidence_document_id"),
                evidence_page=row.get("evidence_page"),
                decision_id=row.get("id"),
                recorded_at=row.get("recorded_at"),
            )
        )
    return tuple(decisions)
