"""Fabrication marks (M2.2, task M2-T2.1): a model and a gate, and no marks.

A SteelSpec drawing identity (``SS-MBR-...``) is a traceability number.  It is not a fabrication mark,
a piece mark or an assembly mark, and nothing here turns one into the other.

What is true today, and it is a DECISION, not a gap (``MARK_DECISION``):

* Blair Ashton answered Q17 on the review page on 30 Nov 2026 with "The shop gives its own marks.
  SteelSpec prints no mark", and Chad Sunde decided on 1 Dec 2026, in chat, to go with that.  Both are named
  people, authority not verified.  So SteelSpec has no mark structure of its own to approve:
  ``MARK_POLICY_APPROVED`` stays False on purpose;
* so every member's mark is NOT ASSIGNED, and the member sheet and schedule keep saying so.  The shop
  assigns its own marks on its own drawings.

What this module provides for the day a policy is approved:

* ``MarkPolicy``: a stated structure, with the person who approved it and the date;
* ``FabricationMark``: one mark the caller supplies, with its source and the person who confirmed it;
* ``resolve_mark``: gives a mark only when there is an approved policy AND a supplied, confirmed mark for
  that member.  It never invents, derives, counts up or copies a mark: not from the design mark, the plan
  name, the drawing identity, a shop mark or a neighbouring member;
* ``check_marks``: marks must be unique, and no member may hold two.

A confirmed mark is "named person, authority not verified" (``PROJECT_ROLE_AUTHORITY_ESTABLISHED`` is
False in the evidence layer).  It is never labelled FACT.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "MARK_DECISION",
    "MARK_POLICY_APPROVED",
    "NOT_ASSIGNED",
    "STATUS_NOT_ASSIGNED",
    "STATUS_NAMED_PERSON",
    "MarkPolicy",
    "FabricationMark",
    "MarkResult",
    "resolve_mark",
    "check_marks",
    "mark_text",
]

#: SteelSpec has no mark structure of its own, by decision (see ``MARK_DECISION``).  Change this only when a
#: named person with the authority to decide has approved one and it is recorded in the project docs.
MARK_POLICY_APPROVED = False

#: The decision on marks, and whose it is.  Nothing reads this to print a mark; it is the record.
MARK_DECISION = {
    "decision": "SHOP_ASSIGNS_ITS_OWN_MARKS_STEELSPEC_PRINTS_NONE",
    "answered_by": "Blair Ashton, review page Q17 choice c, 30 Nov 2026 (account u_9vsyqxH4_V8f1EcQwbvGXw)",
    "decided_by": "Chad Sunde, in chat, 1 Dec 2026",
    "authority": "NAMED PEOPLE, AUTHORITY NOT VERIFIED",
}

NOT_ASSIGNED = "NOT ASSIGNED"
STATUS_NOT_ASSIGNED = "NOT_ASSIGNED"
STATUS_NAMED_PERSON = "ASSIGNED_NAMED_PERSON"


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


@dataclasses.dataclass(frozen=True)
class MarkPolicy:
    """A stated mark structure and who approved it."""

    structure: str
    approved_by: str = ""
    approved_on: str = ""

    @property
    def approved(self) -> bool:
        return bool(_text(self.structure)) and bool(_text(self.approved_by)) and bool(_text(self.approved_on))


@dataclasses.dataclass(frozen=True)
class FabricationMark:
    """One mark supplied by a person for one member."""

    member_id: str
    piece_mark: str
    source: str
    confirmed_by: str = ""
    confirmed_on: str = ""
    assembly_mark: str = ""

    @property
    def confirmed(self) -> bool:
        return (bool(_text(self.piece_mark)) and bool(_text(self.source))
                and bool(_text(self.confirmed_by)) and bool(_text(self.confirmed_on)))


@dataclasses.dataclass(frozen=True)
class MarkResult:
    member_id: str
    status: str
    piece_mark: str | None
    assembly_mark: str | None
    reasons: tuple[str, ...]
    confirmed_by: str = ""
    confirmed_on: str = ""

    @property
    def assigned(self) -> bool:
        return self.status == STATUS_NAMED_PERSON

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _not_assigned(member_id: str, *reasons: str) -> MarkResult:
    return MarkResult(member_id, STATUS_NOT_ASSIGNED, None, None, tuple(reasons))


def resolve_mark(
    member_id: str, supplied: FabricationMark | None = None, *, policy: MarkPolicy | None = None,
) -> MarkResult:
    """A mark for ``member_id``, or NOT ASSIGNED and why.  Nothing is ever made up."""
    member = _text(member_id)
    if not member:
        return _not_assigned("", "NO MEMBER IDENTITY")
    if not (isinstance(policy, MarkPolicy) and policy.approved):
        return _not_assigned(member, "NO APPROVED MARK STRUCTURE")
    if not isinstance(supplied, FabricationMark):
        return _not_assigned(member, "NO MARK SUPPLIED FOR THIS MEMBER")
    if _text(supplied.member_id) != member:
        return _not_assigned(member, "THE SUPPLIED MARK BELONGS TO A DIFFERENT MEMBER")
    if not supplied.confirmed:
        return _not_assigned(member, "THE SUPPLIED MARK IS NOT CONFIRMED BY A NAMED PERSON WITH A SOURCE")
    return MarkResult(member, STATUS_NAMED_PERSON, _text(supplied.piece_mark),
                      _text(supplied.assembly_mark) or None, (),
                      _text(supplied.confirmed_by), _text(supplied.confirmed_on))


def check_marks(results: Iterable[MarkResult]) -> list[str]:
    """Problems with a set of results: a piece mark used by two members, or a member listed twice."""
    problems: list[str] = []
    seen_members: dict[str, int] = {}
    owner: dict[str, str] = {}
    for result in results:
        seen_members[result.member_id] = seen_members.get(result.member_id, 0) + 1
        if not result.assigned or result.piece_mark is None:
            continue
        other = owner.get(result.piece_mark)
        if other is not None and other != result.member_id:
            problems.append(f"MARK {result.piece_mark} USED BY {other} AND {result.member_id}")
        owner.setdefault(result.piece_mark, result.member_id)
    for member, count in seen_members.items():
        if count > 1:
            problems.append(f"MEMBER {member or '(NONE)'} LISTED {count} TIMES")
    return problems


def mark_text(result: MarkResult | None) -> str:
    """The line a sheet or schedule prints for the mark."""
    if result is None or not result.assigned:
        return "FABRICATION MARK NOT ASSIGNED"
    text = f"FABRICATION MARK {result.piece_mark}"
    if result.assembly_mark:
        text += f" (ASSEMBLY {result.assembly_mark})"
    return (f"{text} (CONFIRMED BY {result.confirmed_by}, {result.confirmed_on}; AUTHORITY NOT VERIFIED)")


def marks_for_members(
    members: Sequence[str], supplied: Mapping[str, FabricationMark] | None = None,
    *, policy: MarkPolicy | None = None,
) -> list[MarkResult]:
    """One result per member, in order."""
    supplied = supplied or {}
    return [resolve_mark(m, supplied.get(m), policy=policy) for m in members]


__all__.append("marks_for_members")
