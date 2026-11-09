"""ASSOCIATE A LOCATED WELD CALLOUT WITH A JOINT ONLY ON EXPLICIT, SAME-RECORD EVIDENCE.

WHY THIS EXISTS
===============
The corpus contains one located weld whose address matches a connection perfectly while its
CONTENT belongs to a different detail (Sarsfield S401 p12, Detail 30/S102). Every address term —
page 12, detail 30/S102 — and even the weld size (fillet 6) agree, so an address-only, leader, or
size-matching rule would confidently associate the wrong record. The association question is not
"does the address match?" but "does the same record state the joint this callout joins?".

This module answers only that question, from explicit evidence:

  1. The callout must be a LOCATED callout whose wording was interpreted.
  2. The addressed detail's CONTENT must be verified. A quarantined record is refused for every
     field — a matching weld size never clears it.
  3. The callout's detail reference must be the connection's own recorded detail reference.
  4. The connection must name at least one member, by mark, in its own recorded member set.
  5. If the callout names a target section family ("TO PFC"), at least one named member must be
     that family; the family is a filter, never a member identity.
  6. If the callout names no target, the member cannot be established and the result is
     UNRESOLVED — never guessed from proximity, page, section resemblance or weld size.

An `ASSOCIATED` result means the same record states the detail and the member family. It still
does NOT prove the weld size, side, length or run are correct; those remain the interpretation's
and the reviewer's business.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping

from app.cad_engine.weld_interpretation import (
    SCOPE_LOCATED,
    WeldInterpretation,
)

__all__ = [
    "STATUS_ASSOCIATED",
    "STATUS_REFUSED",
    "STATUS_UNRESOLVED",
    "REASON_NOT_LOCATED",
    "REASON_CONTENT_QUARANTINED",
    "REASON_DETAIL_MISMATCH",
    "REASON_NO_MEMBERS",
    "REASON_TARGET_UNSTATED",
    "REASON_NO_TARGET_MEMBER",
    "WeldAssociation",
    "associate_located_weld",
]

STATUS_ASSOCIATED = "ASSOCIATED"
STATUS_REFUSED = "REFUSED"
STATUS_UNRESOLVED = "UNRESOLVED"

REASON_NOT_LOCATED = "WELD_ASSOCIATION_NOT_A_LOCATED_CALLOUT"
REASON_CONTENT_QUARANTINED = "WELD_ASSOCIATION_CONTENT_QUARANTINED"
REASON_DETAIL_MISMATCH = "WELD_ASSOCIATION_DETAIL_MISMATCH"
REASON_NO_MEMBERS = "WELD_ASSOCIATION_NO_RECORDED_MEMBERS"
REASON_TARGET_UNSTATED = "WELD_ASSOCIATION_TARGET_NOT_STATED"
REASON_NO_TARGET_MEMBER = "WELD_ASSOCIATION_NO_MEMBER_OF_THE_NAMED_FAMILY"


def _normalise(value: object) -> str:
    return " ".join(str(value).split()).casefold()


@dataclasses.dataclass(frozen=True)
class WeldAssociation:
    """The association decision, its named reasons, and the member marks it rests on."""
    status: str
    reasons: tuple[str, ...] = ()
    member_marks: tuple[str, ...] = ()

    @property
    def associated(self) -> bool:
        return self.status == STATUS_ASSOCIATED


def associate_located_weld(
    callout: WeldInterpretation,
    *,
    callout_detail: str | None,
    connection_detail: str | None,
    member_families: Mapping[str, str],
    content_verified: bool,
) -> WeldAssociation:
    """Associate one located callout with one connection, or name why it cannot be.

    `member_families` is the connection's OWN recorded member set (mark -> catalogue family).
    `content_verified` is the addressed detail's content agreement, not its address. The captured
    weld token is deliberately NOT an input: a matching size is never evidence of association.
    """
    if not isinstance(callout, WeldInterpretation):
        raise TypeError(
            f"callout must be a WeldInterpretation (got {type(callout).__name__}).")
    if callout.scope != SCOPE_LOCATED or callout.status != "INTERPRETED":
        return WeldAssociation(STATUS_REFUSED, (REASON_NOT_LOCATED,))
    if not content_verified:
        return WeldAssociation(STATUS_REFUSED, (REASON_CONTENT_QUARANTINED,))
    if not (isinstance(connection_detail, str) and connection_detail.strip()) \
            or _normalise(callout_detail) != _normalise(connection_detail):
        return WeldAssociation(STATUS_REFUSED, (REASON_DETAIL_MISMATCH,))

    named = {mark: family for mark, family in (member_families or {}).items()
             if isinstance(mark, str) and isinstance(family, str)}
    if not named:
        return WeldAssociation(STATUS_UNRESOLVED, (REASON_NO_MEMBERS,))

    if callout.target_family is None:
        return WeldAssociation(STATUS_UNRESOLVED, (REASON_TARGET_UNSTATED,))

    matches = tuple(sorted(mark for mark, family in named.items()
                           if _normalise(family) == _normalise(callout.target_family)))
    if not matches:
        return WeldAssociation(STATUS_UNRESOLVED, (REASON_NO_TARGET_MEMBER,))
    return WeldAssociation(STATUS_ASSOCIATED, (), matches)
