"""STAGE 8B — COEXISTENCE BETWEEN A LEGACY REVIEW CHAIN AND A DOCUMENT'S OWN.

WHY THIS MODULE EXISTS
======================
A review instance is `(project_id, selected_document_id)`. Every chain recorded before a
document was part of that identity carries NULL there, and `review_instance_identity` refuses
to give a named document to such a chain — because whether that chain IS the document's
picture is exactly what its row does not say.

The model can therefore state "this chain IS document X" and "unstated". It cannot state
"this chain is NOT document X". This module is the third statement: a human's decision about
whether a document's review may exist BESIDE a legacy chain.

WHAT A DECISION MEANS, AND WHAT IT DOES NOT
===========================================
`RESOLVED_SEPARATE` authorises a chain OF THE DOCUMENT'S OWN beside the legacy one. It says
NOTHING about what the legacy chain historically represented, and nothing in this module or
the table it reads relabels or reinterpreted a legacy instance.

`RESOLVED_SAME` says the document belongs to the same review identity as the legacy chain.
It REFUSES separate creation and deliberately does NOT assign the document to the legacy
instance: stating a document on a legacy chain is a separate, explicitly authorised identity
operation that does not exist, and it must not be smuggled in through a coexistence record.

PURE, AND DELIBERATELY PARANOID ABOUT MALFORMED HISTORY
======================================================
This module reads nothing, writes nothing and imports no client. It takes a set of recorded
decisions and answers one question: what is the effective decision for this pair, or is the
history too damaged to have one?

A MALFORMED history must never yield an authoritative decision. Six states are refused
rather than resolved:

    duplicate ids            the identity of a decision is not unique
    multiple heads           two rows are unsuperseded: which is current is not stated
    a cycle                  supersession that returns to itself has no head at all
    a fork                   one row superseded twice: the successor is not stated
    cross-pair supersession  a row superseding one about a DIFFERENT instance or document
    missing superseded row   a correction whose predecessor is not present

The first four are properties of the history as a whole; the last two are properties of the
group this question is about. A refusal here is a refusal to guess, and it is reachable from
data alone — no database is consulted and no default is applied.

The write path states the same rules in the database, in one transaction, under an advisory
lock. This module is the reader's half: the same rules, checked again, on data that may have
been written before those rules existed.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "COEXISTENCE_AUTHORISES_CREATE",
    "COEXISTENCE_NO_DECISION",
    "COEXISTENCE_REFUSALS",
    "COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION",
    "COEXISTENCE_REFUSED_CYCLE",
    "COEXISTENCE_REFUSED_DUPLICATE_ID",
    "COEXISTENCE_REFUSED_FORK",
    "COEXISTENCE_REFUSED_MISSING_PREDECESSOR",
    "COEXISTENCE_REFUSED_MULTIPLE_HEADS",
    "COEXISTENCE_REFUSES_CREATE",
    "DECISION_KINDS",
    "DECISION_RESOLVED_SAME",
    "DECISION_RESOLVED_SEPARATE",
    "CoexistenceDecision",
    "CoexistenceOutcome",
    "CoexistenceRefused",
    "decision_from_row",
    "decisions_from_rows",
    "effective_decision",
]

#: The document's review may exist BESIDE the legacy chain. Says nothing about the legacy
#: chain's own history.
DECISION_RESOLVED_SEPARATE = "RESOLVED_SEPARATE"

#: The document belongs to the legacy chain's review identity. Refuses separate creation and
#: does NOT assign the document to the legacy instance.
DECISION_RESOLVED_SAME = "RESOLVED_SAME"

DECISION_KINDS = (DECISION_RESOLVED_SEPARATE, DECISION_RESOLVED_SAME)

# ---------------------------------------------------------------- outcomes
#: A `RESOLVED_SEPARATE` decision is in force: the caller may create the document's own chain.
COEXISTENCE_AUTHORISES_CREATE = "COEXISTENCE_AUTHORISES_CREATE"

#: A `RESOLVED_SAME` decision is in force: creation is refused, and the document's identity
#: awaits a separate operation this module does not provide.
COEXISTENCE_REFUSES_CREATE = "COEXISTENCE_REFUSES_CREATE"

#: No decision has ever been recorded for this pair. That is NOT authority: the legacy
#: refusal stands exactly as it did before this module existed.
COEXISTENCE_NO_DECISION = "COEXISTENCE_NO_DECISION"

# ---------------------------------------------------------------- refusals
COEXISTENCE_REFUSED_DUPLICATE_ID = "COEXISTENCE_REFUSED_DUPLICATE_ID"
COEXISTENCE_REFUSED_MULTIPLE_HEADS = "COEXISTENCE_REFUSED_MULTIPLE_HEADS"
COEXISTENCE_REFUSED_CYCLE = "COEXISTENCE_REFUSED_CYCLE"
COEXISTENCE_REFUSED_FORK = "COEXISTENCE_REFUSED_FORK"
COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION = "COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION"
COEXISTENCE_REFUSED_MISSING_PREDECESSOR = "COEXISTENCE_REFUSED_MISSING_PREDECESSOR"

COEXISTENCE_REFUSALS = (
    COEXISTENCE_REFUSED_DUPLICATE_ID,
    COEXISTENCE_REFUSED_MULTIPLE_HEADS,
    COEXISTENCE_REFUSED_CYCLE,
    COEXISTENCE_REFUSED_FORK,
    COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION,
    COEXISTENCE_REFUSED_MISSING_PREDECESSOR,
)


class CoexistenceRefused(ValueError):
    """A recorded history this module will not read a decision out of.

    `code` is one of `COEXISTENCE_REFUSALS`. Nothing was written and nothing was chosen: a
    malformed history is a state to repair deliberately, not a state to interpret.
    """

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string (got {value!r}).")
    return value


# ======================================================================================
# The record.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class CoexistenceDecision:
    """One recorded decision, exactly as the table holds it. Nothing here is derived.

    `supersedes_id` is the row this one replaces, or None for an initial decision. The row it
    names is NEVER modified by that: the pointer is the whole of the correction, which is what
    keeps the history readable — what was decided, by whom and why survives every correction.
    """

    decision_id: str
    project_id: str
    legacy_instance_id: str
    document_id: str
    decision_kind: str
    rationale: str
    reviewer: str
    recorded_at: Any = None
    supersedes_id: str | None = None

    @property
    def address(self) -> tuple[str, str, str]:
        """`(project_id, legacy_instance_id, document_id)` — the decision's own group."""
        return (self.project_id, self.legacy_instance_id, self.document_id)

    @property
    def is_initial(self) -> bool:
        return self.supersedes_id is None


def decision_from_row(row: Mapping[str, Any]) -> CoexistenceDecision:
    """One table row as a record. A row this cannot describe is REFUSED, never filled in."""
    if not isinstance(row, Mapping):
        raise ValueError(
            f"a coexistence decision row is {type(row).__name__} rather than a mapping."
        )
    decision_id = row.get("id")
    if not isinstance(decision_id, str) or not decision_id.strip():
        raise ValueError(
            f"a coexistence decision row carries no usable id (got {decision_id!r}); a "
            "decision without its own identity cannot be referred to by a correction."
        )
    kind = row.get("decision_kind")
    if kind not in DECISION_KINDS:
        raise ValueError(
            f"coexistence decision {decision_id} carries decision_kind {kind!r}, which is "
            f"not one of {list(DECISION_KINDS)}."
        )
    supersedes = row.get("supersedes_id")
    if supersedes is not None and (not isinstance(supersedes, str) or not supersedes.strip()):
        raise ValueError(
            f"coexistence decision {decision_id} carries supersedes_id {supersedes!r}, which "
            "is neither a decision nor an explicit absence."
        )
    return CoexistenceDecision(
        decision_id=decision_id,
        project_id=_text(row.get("project_id"), "project_id"),
        legacy_instance_id=_text(row.get("legacy_instance_id"), "legacy_instance_id"),
        document_id=_text(row.get("document_id"), "document_id"),
        decision_kind=kind,
        rationale=_text(row.get("rationale"), "rationale"),
        reviewer=_text(row.get("reviewer"), "reviewer"),
        recorded_at=row.get("recorded_at"),
        supersedes_id=supersedes,
    )


def decisions_from_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[CoexistenceDecision, ...]:
    """Every row as a record, in the order given. One undecodable row refuses all."""
    return tuple(decision_from_row(row) for row in rows)


# ======================================================================================
# The outcome.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class CoexistenceOutcome:
    """What the recorded history says about one pair, or that it says nothing.

    `decision` is set for the two decided outcomes and None for `COEXISTENCE_NO_DECISION`,
    which is the statement that no decision exists — not that one was found to be permissive.
    """

    outcome: str
    project_id: str
    legacy_instance_id: str
    document_id: str
    decision: CoexistenceDecision | None = None

    @property
    def authorises_create(self) -> bool:
        return self.outcome == COEXISTENCE_AUTHORISES_CREATE

    @property
    def has_decision(self) -> bool:
        return self.decision is not None


def _find_head(group: Sequence[CoexistenceDecision], *, address) -> CoexistenceDecision | None:
    """The one row in `group` that nothing supersedes, or None when the group is empty.

    Refuses rather than chooses when the group does not have exactly one head.
    """
    by_id = {d.decision_id: d for d in group}
    superseded = [d.supersedes_id for d in group if d.supersedes_id is not None]

    for target in superseded:
        if target not in by_id:
            raise CoexistenceRefused(
                COEXISTENCE_REFUSED_MISSING_PREDECESSOR,
                f"a decision for {address} supersedes {target}, which is not present in the "
                "history; a correction whose predecessor is missing cannot be ordered against "
                "anything, and no decision is read out of the group",
            )

    superseded_counts: dict[str, int] = {}
    for target in superseded:
        superseded_counts[target] = superseded_counts.get(target, 0) + 1
    forks = sorted(target for target, n in superseded_counts.items() if n > 1)
    if forks:
        raise CoexistenceRefused(
            COEXISTENCE_REFUSED_FORK,
            f"{len(forks)} decision(s) for {address} are superseded more than once "
            f"({forks}); which successor is in force is not stated by the history",
        )

    heads = [d for d in group if d.decision_id not in superseded_counts]

    # A cycle leaves NO head: every member is superseded, so `heads` is empty while the group
    # is not. Told apart from "empty group" by the group's own size, never by inference.
    if not heads and group:
        raise CoexistenceRefused(
            COEXISTENCE_REFUSED_CYCLE,
            f"every decision for {address} supersedes another and none is unsuperseded, so "
            "the supersession chain returns to itself and no decision is in force",
        )
    if len(heads) > 1:
        raise CoexistenceRefused(
            COEXISTENCE_REFUSED_MULTIPLE_HEADS,
            f"{len(heads)} decisions for {address} are in force at once "
            f"({sorted(d.decision_id for d in heads)}); which is current is not stated, and "
            "none is chosen here",
        )
    return heads[0] if heads else None


def effective_decision(
    decisions: Iterable[CoexistenceDecision],
    *,
    project_id: str,
    legacy_instance_id: str,
    document_id: str,
) -> CoexistenceOutcome:
    """The decision in force for one pair, or the statement that there is none.

    Pure: reads nothing, writes nothing, calls nothing. Raises `CoexistenceRefused` when the
    recorded history is malformed — duplicate ids, several heads, a cycle, a fork, a
    supersession crossing to another pair, or a predecessor that is not present.

    `COEXISTENCE_NO_DECISION` is NOT authority. It means the legacy refusal applies exactly as
    it did before any of this existed.
    """
    project = _text(project_id, "project_id")
    instance = _text(legacy_instance_id, "legacy_instance_id")
    document = _text(document_id, "document_id")
    address = (project, instance, document)
    held = tuple(decisions)
    for decision in held:
        if not isinstance(decision, CoexistenceDecision):
            raise TypeError(
                f"decisions must hold CoexistenceDecision records (got "
                f"{type(decision).__name__}); a row this module cannot decode is not one it "
                "will reason over."
            )

    ids = [d.decision_id for d in held]
    if len(set(ids)) != len(ids):
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        raise CoexistenceRefused(
            COEXISTENCE_REFUSED_DUPLICATE_ID,
            f"the recorded history carries {len(duplicates)} decision id(s) more than once "
            f"({duplicates}); a decision that is not uniquely identified cannot be superseded "
            "unambiguously, and it is not ordered here",
        )

    by_id = {d.decision_id: d for d in held}
    for decision in held:
        target = decision.supersedes_id
        if target is None:
            continue
        predecessor = by_id.get(target)
        if predecessor is None:
            # Reported by the group's own check below when it belongs to this pair; reported
            # here when it does not exist at all AND the correction is about this pair.
            if decision.address == address:
                raise CoexistenceRefused(
                    COEXISTENCE_REFUSED_MISSING_PREDECESSOR,
                    f"a decision for {address} supersedes {target}, which is not present in "
                    "the history; no decision is read out of the group",
                )
            continue
        if predecessor.address != decision.address:
            raise CoexistenceRefused(
                COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION,
                f"decision {decision.decision_id} for {decision.address} supersedes "
                f"{target}, which is a decision about {predecessor.address}; a correction "
                "never crosses to another instance or document",
            )

    group = tuple(d for d in held if d.address == address)
    head = _find_head(group, address=address)
    if head is None:
        return CoexistenceOutcome(
            outcome=COEXISTENCE_NO_DECISION,
            project_id=project,
            legacy_instance_id=instance,
            document_id=document,
        )
    return CoexistenceOutcome(
        outcome=(
            COEXISTENCE_AUTHORISES_CREATE
            if head.decision_kind == DECISION_RESOLVED_SEPARATE
            else COEXISTENCE_REFUSES_CREATE
        ),
        project_id=project,
        legacy_instance_id=instance,
        document_id=document,
        decision=head,
    )
