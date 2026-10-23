"""J63J2 — IS A PLATE'S JOINT DECIDED ENOUGH TO PLACE THE PLATE? (readiness, not geometry)

WHAT THIS IS
============
One pure preflight over evidence the system ALREADY holds — the recorded plate-joint decisions
for one plate — that answers: may an assembly proceed for this plate, and if not, WHAT must be
decided first. It reads mappings and returns codes; it performs no I/O, builds nothing, imports no
CAD, and places nothing.

IT DECIDES NOTHING AND CHANGES NOTHING. Every judgement it reports is one an existing authority
already made: the decision KIND is `plate_joint.py`'s own vocabulary, and the membership,
authorisation and store questions were settled before it is called.

THE STATES, AND WHY THEY ARE NOT TWO BUT THREE
==============================================
    a RESOLVED decision        -> no joint blocker. Necessary, NOT sufficient: a resolved joint
                                  creates no placement, selects no face, supplies no coordinate
                                  and generates no weld. Frame and placements are separate
                                  blockers and stay.
    UNRESOLVED / REJECTED      -> `PLATE_JOINT_REVIEW_REQUIRED`
    NO DECISION AT ALL         -> `PLATE_JOINT_REVIEW_REQUIRED` (a different persisted fact, the
                                  same remedy: a human must decide)
    CONTRADICTORY / UNREADABLE -> `PLATE_JOINT_REVIEW_REQUIRED` — two decisions at one revision,
                                  a row that does not hold together, or a decision naming a
                                  DIFFERENT carrier than the joint under review. It is never
                                  resolved by picking one.
    STORE UNAVAILABLE          -> `PLATE_JOINT_STORE_UNAVAILABLE`, and NEVER the empty answer.
                                  An unapplied migration or a failed read is a state a caller
                                  must be able to see; reporting it as "no decisions" would
                                  silently turn an unknown into a decided-nothing.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.cad_engine.plate_joint import RESOLVED_KINDS, validate_joint_decision
from app.cad_engine.reviewed_core import (
    GOVERNING_AMBIGUOUS,
    GOVERNING_NO_USABLE_REVISION,
    PLATE_CATALOGUE_FAMILIES,
    STORE_READ,
    STORE_UNAVAILABLE,
    StoreRead,
    governing_row,
    is_plate_family,
)

__all__ = [
    "PLATE_JOINT_REVIEW_REQUIRED",
    "PLATE_JOINT_STORE_UNAVAILABLE",
    "STORE_READ",
    "STORE_UNAVAILABLE",
    "BLOCKER_CODES",
    "PLATE_FAMILIES",
    "JointDecisionRead",
    "JointReadiness",
    "plate_marks_in_connection",
    "joint_readiness",
    "assembly_blockers",
]

#: A human must decide the joint: none is recorded, the latest one is unresolved or rejected, or
#: the recorded history cannot be interpreted unambiguously.
PLATE_JOINT_REVIEW_REQUIRED = "PLATE_JOINT_REVIEW_REQUIRED"
#: The decision store could not be read at all — an unapplied migration, or a read that failed.
#: Deliberately DISTINCT from an empty history: one is unknown, the other is decided-nothing.
PLATE_JOINT_STORE_UNAVAILABLE = "PLATE_JOINT_STORE_UNAVAILABLE"
BLOCKER_CODES = (PLATE_JOINT_REVIEW_REQUIRED, PLATE_JOINT_STORE_UNAVAILABLE)

#: The store-state literals are the SHARED reviewed-record vocabulary (imported above).


@dataclasses.dataclass(frozen=True)
class JointDecisionRead(StoreRead):
    """What ONE read of the decision store produced — the rows, AND whether it answered.

    This is the whole reason it is a type and not a bare sequence: a store that could not be read
    and a store with no decisions are DIFFERENT facts, and a reader that returned `()` for both
    would erase the difference at the boundary. `store_read=False` is the honest statement that
    the store did not answer, whichever way it failed.
    """
    decisions: tuple[Mapping[str, Any], ...]
    store_read: bool

    @classmethod
    def unavailable(cls) -> "JointDecisionRead":
        return cls(decisions=(), store_read=False)


@dataclasses.dataclass(frozen=True)
class JointReadiness:
    """One plate's joint readiness, as plain data.

    `store_state` distinguishes a store that was READ from one that was UNAVAILABLE, so a caller
    can never read "no decisions" out of a store nobody could open. `decision_kind` is the kind
    the governing decision states, or None. `blockers` is a subset of `BLOCKER_CODES`.
    """
    plate_mark: str
    carrier_mark: str | None
    decision_kind: str | None
    store_state: str
    blockers: tuple[str, ...]
    note: str

    @property
    def decided(self) -> bool:
        """True exactly when a resolved joint governs and the store was read — NOT ready to
        place, only decided. Placement still needs a frame and explicit member placements."""
        return self.store_state == STORE_READ and not self.blockers


def _row_holds_together(row: Mapping[str, Any]) -> bool:
    """Whether a recorded row still describes a decision the record would accept."""
    try:
        validate_joint_decision(
            project_id=row.get("project_id"), plate_mark=row.get("plate_mark"),
            carrier_mark=row.get("carrier_mark"), decision_kind=row.get("decision_kind"),
            rationale=row.get("rationale"),
            joint_face_statement=row.get("joint_face_statement"),
            datum_statement=row.get("datum_statement"),
            datum_offset_mm=row.get("datum_offset_mm"),
            evidence_document_id=row.get("evidence_document_id"),
            evidence_page=row.get("evidence_page"),
        )
    except ValueError:
        return False
    return True


#: The catalogue FAMILIES that are a plate. A plate joint is scoped from these, and from the
#: connection's own member list — never from a mark like 'PL008', a drawing's proximity, or a
#: caller's boolean. The catalogue is the authority on what a section IS.
PLATE_FAMILIES = PLATE_CATALOGUE_FAMILIES


def plate_marks_in_connection(member_rows: Mapping[str, Mapping[str, Any]],
                              matcher: object) -> tuple[str, ...]:
    """The connected marks that ARE plates, or () when the connection is not a plate joint.

    A plate-to-carrier joint is in scope when the connection joins at least one member whose
    CATALOGUE family is a plate (PL/FL) AND at least one member that is not — the carrier. A
    connection of plates alone has no carrier, so it is not this joint and is left alone. Each
    mark's family is read through the supplied matcher from the member's own recorded section;
    a mark whose family cannot be determined is NOT treated as a plate (this gate never guesses
    a scope, and a connection it cannot scope is out of scope, exactly as before).
    """
    plates: list[str] = []
    carriers: list[str] = []
    for mark, row in (member_rows or {}).items():
        if not isinstance(mark, str) or not isinstance(row, Mapping):
            continue
        token = row.get("section_name") or row.get("section")
        family = None
        if isinstance(token, str) and token.strip() and matcher is not None:
            matched = matcher.match(token)
            family = (matched or {}).get("family") if isinstance(matched, Mapping) else None
        (plates if is_plate_family(family) else carriers).append(mark)
    return tuple(plates) if plates and carriers else ()


def joint_readiness(plate_mark: str, decisions: Sequence[Mapping[str, Any]], *,
                    store_read: bool, project_id: str | None = None,
                    carrier_marks: Iterable[str] | None = None) -> JointReadiness:
    """Whether this plate's joint is decided enough to proceed, and what is missing if not.

    `decisions` is what the store returned FOR THIS PLATE — every recorded row, any revision.
    `store_read` says whether the store answered AT ALL. When it did not, the result is
    `PLATE_JOINT_STORE_UNAVAILABLE` and the empty history is never reported as a decision.

    THE LATEST DECISION GOVERNS, AT WHATEVER REVISION IT WAS RECORDED. A project's workflow is
    reconstructed from a revision-0 baseline, but a human's decision is recorded against the
    revision the review was AT when they made it — so requiring the decision to sit at the
    baseline would make every later, valid decision permanently stale. The revision is therefore
    an ORDERING (the highest governs), not a requirement; a later decision supersedes an earlier
    one whatever either of them says. The write-side expected-revision check is untouched: it
    still refuses a write made against a revision the project has moved past.

    THE GOVERNING DECISION MUST MATCH THIS CONNECTION, EXACTLY:

      * `project_id`, when given, must be the project the decision was recorded for;
      * the row's own `plate_mark` must BE this plate — a decision for another plate does not
        govern here merely because its mark exists elsewhere in the project;
      * `carrier_marks` are this connection's OWN candidate carriers. The decision must name one
        of them. Where several are present and the decision names none of them, it does not
        identify which carrier it is joined to — and this gate BLOCKS rather than choosing.
    """
    if not isinstance(plate_mark, str) or not plate_mark.strip():
        raise ValueError("plate_mark must be a non-empty str.")

    if not store_read:
        return JointReadiness(plate_mark, None, None, STORE_UNAVAILABLE,
                              (PLATE_JOINT_STORE_UNAVAILABLE,),
                              "the decision store could not be read; this is NOT a plate with no "
                              "decision — it is a plate whose decisions are unknown.")

    rows = [row for row in decisions if isinstance(row, Mapping)]
    if not rows:
        return JointReadiness(plate_mark, None, None, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              "no joint decision is recorded for this plate.")

    # The governing decision is the one at the HIGHEST revision. Two at that revision cannot be
    # told apart, and neither can a row that no longer holds together — so neither is chosen.
    selection = governing_row(rows)
    if selection.reason == GOVERNING_NO_USABLE_REVISION:
        return JointReadiness(plate_mark, None, None, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              "every recorded row for this plate lacks a usable review revision.")
    if selection.reason == GOVERNING_AMBIGUOUS:
        return JointReadiness(plate_mark, None, None, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              f"{selection.count} decisions share revision {selection.revision}; "
                              "which governs cannot be told from the record.")
    latest = selection.row

    kind = latest.get("decision_kind")
    if not _row_holds_together(latest):
        return JointReadiness(plate_mark, None, kind, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              "the governing decision does not hold together; it is not read as "
                              "one that resolved anything.")
    if project_id is not None and latest.get("project_id") != project_id:
        return JointReadiness(plate_mark, None, kind, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              f"the governing decision was recorded for project "
                              f"{latest.get('project_id')!r}, not this one.")
    if latest.get("plate_mark") != plate_mark:
        return JointReadiness(plate_mark, None, kind, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              f"the governing decision records plate "
                              f"{latest.get('plate_mark')!r}, not {plate_mark!r}.")
    if carrier_marks is not None:
        candidates = {mark for mark in carrier_marks if isinstance(mark, str)}
        stated = latest.get("carrier_mark")
        if stated not in candidates:
            if len(candidates) > 1:
                note = (f"this connection joins the plate to ONE of {sorted(candidates)}, and the "
                        f"decision names {stated!r}, which is not among them — which carrier it "
                        "is joined to is not established here, and this gate does not choose.")
            else:
                note = f"the governing decision joins this plate to {stated!r}, not to this " \
                       "connection's carrier."
            return JointReadiness(plate_mark, stated if isinstance(stated, str) else None, kind,
                                  STORE_READ, (PLATE_JOINT_REVIEW_REQUIRED,), note)
    if kind not in RESOLVED_KINDS:
        return JointReadiness(plate_mark, None, kind, STORE_READ,
                              (PLATE_JOINT_REVIEW_REQUIRED,),
                              f"the governing decision is {kind}: a human must decide the joint.")

    return JointReadiness(plate_mark, None, kind, STORE_READ, (),
                          "a resolved joint governs. This authorises NO geometry: a frame and "
                          "explicit member placements are still required.")


def assembly_blockers(joint: JointReadiness, *, other_blockers: Sequence[str] = (),
                      frame_declared: bool, placements_supplied: bool) -> tuple[str, ...]:
    """Every blocker standing between this plate and an assembly — the joint's, plus the rest.

    `other_blockers` is whatever OTHER authorities already reported for this plate and its carrier
    (an unresolved carrier identity, a contradictory carrier length, a member that cannot build).
    They are carried through UNCHANGED: this function introduces no code for them and narrows
    none. The frame and the placements are the prerequisites that a resolved joint does NOT
    supply, so they are added here and never satisfied by a decision.
    """
    from app.validation.member_readiness import REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED

    blockers = list(joint.blockers)
    blockers.extend(other_blockers)
    if not frame_declared or not placements_supplied:
        blockers.append(REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED)
    # The order is stable and de-duplicated so two callers with the same inputs agree exactly.
    seen: list[str] = []
    for blocker in blockers:
        if blocker not in seen:
            seen.append(blocker)
    return tuple(seen)
