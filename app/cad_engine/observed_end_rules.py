"""Support-relative end rules observed on 49 Victoria Ave (C1152), unconfirmed.

Victoria is the first job on file with both the engineer's steel setouts (MDS, A-12 and A-16,
the 7/08/19 issue) and the shop set a detailer produced from them (Fabrication Solutions, DLR,
Rev 1, 10/09/19).  Comparing the two, beam by beam (project docs
steelspec-victoria-design-vs-shop-2026-11-12.md, Findings 6 to 10):

* the shop's bolted beam-to-beam cut lengths fit "supporting web minus 80 mm": applied to the
  plan geometry this reproduced shop cut lengths to 0 mm (M040) and 10 mm (M036).  CORRECTION,
  19 Nov 2026: the plan details do NOT print that.  On E-18 (and E-25) the printed 40 | 40 chain
  runs from the supporting member's flange tip, through the bolt line, to the tip of the web
  projecting from the cropped flanges, and that tip stops short of the supporting web by a
  distance the detail does not dimension.  "80 mm short of the web" is a fit to the shop's
  cut lengths, not a plan value;
* where the supporting member is a 200UC46 the detailer cut AT the web (zero setback) on both
  such ends; the plan detail (E-18) leaves its web tip short of the 46's web;
* masonry seat lengths are per detail, not one number: A-12's detail prints 200 Seating, the
  shop cuts net ~150 per plain seated end and ~170 with a bearing plate; A-16's implied seats
  run 137 to 162 and its details print no seat length.

Everything here is OBSERVED on one job, by one detailer, against one engineer's details.  So:

* every rule carries ``reviewed: False`` and the Blair checklist question that would confirm it
  ("SteelSpec: rule review and package acceptance checklist", Part F, added 12-13 Nov 2026);
* nothing is applied unless the caller passes confirmations naming who confirmed which rule and
  when, mirroring ``end_type_proposer.apply_confirmed_rules``;
* a result is never FACT: it keeps the status of the span it started from, capped at
  SCALED_UNCONFIRMED, and carries its arithmetic and sources so a reader can challenge it;
* a seat length is an input with its own source, never a default.

The reference span is SUPPORT TO SUPPORT, not the drawn member: the supporting member's web at a
bolted end, the masonry face at a seated end.  Victoria showed the drawn member rectangles follow
no one convention at junctions (stopping at the near face on A-12, drawn through the support on
A-16), so drawn footprints are a cross-check, never the measurement basis.

BLAIR'S ANSWER, 17 NOV 2026: THESE ARE NOT RULES
================================================
Asked whether 80 mm is his standard setback, whether the 200UC46 cut-at-the-web is what he would
do, and what seat length he cuts to, Blair Ashton answered that none of it is a rule: the setback
varies and the product must FOLLOW THE DETAIL PRINTED ON THE MDS PLANS for each connection
("don't copy" the shop detailer's cut; the plan detail overrides what the shop drew).  A printed
seat length (E-06 prints 200) is followed; where the plan prints none (E-27, E-08) he will talk it
through.  So V1 to V3 will not be confirmed as SteelSpec rules.  They stay as OBSERVED evidence of
what one detailer did.  Nothing here may supply an end
deduction for production: the value must come from the connection's own printed detail, or the
end stays unresolved.  See ``BLAIR_17_NOV`` and each rule's ``blair_answer``.

BLAIR'S RULE, 19 NOV 2026: THE PLANS DECIDE, THE SHOP NEVER OVERRIDES
====================================================================
"Always go by the architectural and structural steel plans.  Never replace a measurement off the
Fabrication Solutions drawings.  They will never override the structural and architectural
plans."  Everything in this module was derived from the shop's cut lengths, so none of it may
stand in for, or replace, a measurement on the plans.  On E-18 Blair said the beam's end is the
web (the web tip, flanges cropped back) and that the distance from the web tip to the supporting
web, which the detail does not dimension, is not worked out but FLAGGED.  See ``BLAIR_19_NOV``.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

from app.cad_engine.end_connection_deductions import (
    STATUS_CONFLICTED,
    STATUS_FACT,
    STATUS_NOT_ESTABLISHED,
    STATUS_SCALED,
    CutLength,
)

__all__ = [
    "OBSERVED_RULES", "BLAIR_17_NOV", "BLAIR_19_NOV", "BOLTED_TO_WEB", "MASONRY_SEAT", "SETBACK_BOLTED_MM", "NARROW_SUPPORTS",
    "ObservedEnd", "end_contribution_mm", "observed_cut_length", "draft_table_mapping",
]

#: Rules for fabricator confirmation.  ``reviewed`` stays False until a named person confirms.
OBSERVED_RULES: Mapping[str, Mapping[str, Any]] = {
    "V1_BOLTED_WEB_SETBACK": {
        "text": "SHOP OBSERVATION ONLY: the shop cut a beam bolted side-on into another member's "
                "web about 80 mm short of the supporting web.  The plan details do not print "
                "this (their 40 | 40 chain starts at the supporting flange tip).",
        "evidence": "Fits the shop cut lengths on Victoria (M040 to 0 mm, M036 to 10 mm); fab "
                    "sheets show web holes 40 from the cut end.  Not a plan value (19 Nov 2026).",
        "checklist": "Blair checklist Part F question 1",
        "blair_answer": "Blair 17 Nov 2026: not a rule; it varies, always follow the detail printed on the plans for each connection.",
        "reviewed": False,
    },
    "V2_NARROW_SUPPORT_WEB_CUT": {
        "text": "Where the supporting member is a 200UC46, the supported beam is cut AT the "
                "supporting web (zero setback), not 80 mm short.",
        "evidence": "Observed on both such ends on Victoria (M022's E-18 end, M044's E-21 end, "
                    "each within 2 mm of the web).  E-18 itself leaves the web tip short of the 46's "
                    "web by an undimensioned distance.",
        "checklist": "Blair checklist Part F question 5",
        "blair_answer": "Blair 17 Nov 2026: do not copy the shop's cut; follow the plan detail.",
        "reviewed": False,
    },
    "V3_MASONRY_SEAT_PER_DETAIL": {
        "text": "A masonry seat length comes from the job's own detail, never a default: Victoria "
                "A-12 prints 200 Seating (shop cut ~150 per plain end, ~170 with a bearing "
                "plate); A-16 prints none (implied 137 to 162).",
        "evidence": "Victoria Findings 8 to 10.",
        "checklist": "Blair checklist Part F question 2",
        "blair_answer": "Blair 17 Nov 2026: follow the seat printed on the plan detail (E-06 prints 200); where none is printed (E-27, E-08) he will talk it through.",
        "reviewed": False,
    },
}

#: Blair's rule, relayed by Chad Sunde, 19 Nov 2026.  Shop drawings are never a measurement source.
BLAIR_19_NOV = ("Always go by the architectural and structural steel plans; a measurement off the "
                "Fabrication Solutions drawings never replaces or overrides the plans.")

#: Blair's position, relayed by Chad Sunde, 17 Nov 2026.  The observed rules are evidence only.
BLAIR_17_NOV = ("End geometry is not a SteelSpec rule: follow the detail printed on the MDS plans "
                "for each connection, never the shop detailer's cut.")

BOLTED_TO_WEB = "BOLTED_TO_WEB"
MASONRY_SEAT = "MASONRY_SEAT"

SETBACK_BOLTED_MM = 80.0

#: Supports on which the zero-setback deviation was observed.  Deliberately only what was seen:
#: generalising "narrow support" beyond the 200UC46 is Blair's call, not ours.
NARROW_SUPPORTS: tuple[str, ...] = ("200UC46",)


class ObservedRuleError(ValueError):
    """An end description or confirmation is malformed."""


@dataclasses.dataclass(frozen=True)
class ObservedEnd:
    """One member end, described relative to its support.

    ``kind`` is BOLTED_TO_WEB (reference point: the supporting member's web; needs
    ``supporting_section``) or MASONRY_SEAT (reference point: the masonry face the seat starts
    from; needs ``seat_mm`` and ``seat_source``).  ``detail`` names the printed detail (E-25)
    for the arithmetic trail.
    """

    kind: str
    supporting_section: str | None = None
    seat_mm: float | None = None
    seat_source: str = ""
    detail: str = ""


def _norm_section(section: str | None) -> str:
    return "".join(str(section or "").upper().split())


def _confirmed(confirmations: Mapping[str, Mapping[str, Any]] | None, rule: str) -> Mapping[str, Any] | None:
    got = (confirmations or {}).get(rule)
    if isinstance(got, Mapping) and got.get("confirmed_by") and got.get("confirmed_on"):
        return got
    return None


def end_contribution_mm(
    end: ObservedEnd, confirmations: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[float | None, str, str]:
    """(contribution past the reference point, source, reason-if-none) for one end.

    Negative means the cut stops short of the reference (a setback); positive means the member
    runs past it (a seat).  ``None`` with a reason means the end cannot be established yet.
    """
    if end.kind == BOLTED_TO_WEB:
        if not end.supporting_section:
            return None, "", "BOLTED END NEEDS ITS SUPPORTING SECTION"
        if _norm_section(end.supporting_section) in NARROW_SUPPORTS:
            got = _confirmed(confirmations, "V2_NARROW_SUPPORT_WEB_CUT")
            if not got:
                return None, "", ("RULE V2_NARROW_SUPPORT_WEB_CUT NOT CONFIRMED "
                                  f"({OBSERVED_RULES['V2_NARROW_SUPPORT_WEB_CUT']['checklist']})")
            return 0.0, f"V2 confirmed by {got['confirmed_by']} {got['confirmed_on']}", ""
        got = _confirmed(confirmations, "V1_BOLTED_WEB_SETBACK")
        if not got:
            return None, "", ("RULE V1_BOLTED_WEB_SETBACK NOT CONFIRMED "
                              f"({OBSERVED_RULES['V1_BOLTED_WEB_SETBACK']['checklist']})")
        return -SETBACK_BOLTED_MM, f"V1 confirmed by {got['confirmed_by']} {got['confirmed_on']}", ""
    if end.kind == MASONRY_SEAT:
        value = end.seat_mm
        good = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        if not good or not end.seat_source.strip():
            return None, "", ("SEAT LENGTH NOT ESTABLISHED: needs seat_mm and its source "
                              f"({OBSERVED_RULES['V3_MASONRY_SEAT_PER_DETAIL']['checklist']})")
        return float(value), end.seat_source.strip(), ""
    return None, "", f"UNKNOWN END KIND {end.kind!r}"


def observed_cut_length(
    *, reference_span_mm: Any, span_status: str, start: ObservedEnd, end: ObservedEnd,
    confirmations: Mapping[str, Mapping[str, Any]] | None = None,
) -> CutLength:
    """Cut length = reference span plus each end's contribution, or NOT_ESTABLISHED and why.

    ``reference_span_mm`` runs between the two ends' reference points (web or masonry face).
    The result is never FACT; a FACT span still yields SCALED_UNCONFIRMED because the rules
    behind the contributions are observed practice, not the engineer's dimension.
    """
    def label(e: ObservedEnd) -> str:
        bits = [e.kind] + ([e.detail] if e.detail else [])
        return " ".join(bits)

    def none(reason: str) -> CutLength:
        span = float(reference_span_mm) if isinstance(reference_span_mm, (int, float)) else None
        return CutLength(None, STATUS_NOT_ESTABLISHED, span, label(start), label(end),
                         None, None, "", reason)

    if not isinstance(reference_span_mm, (int, float)) or isinstance(reference_span_mm, bool) \
            or not math.isfinite(reference_span_mm) or reference_span_mm <= 0:
        return none("NO REFERENCE SPAN TO WORK FROM")
    if span_status not in (STATUS_FACT, STATUS_SCALED):
        return none(f"SPAN STATUS {span_status or 'NOT STATED'} CANNOT BE WORKED FROM")
    c_start, src_start, why_start = end_contribution_mm(start, confirmations)
    c_end, src_end, why_end = end_contribution_mm(end, confirmations)
    waiting = [w for w in (why_start, why_end) if w]
    if waiting:
        return none("; ".join(dict.fromkeys(waiting)))
    length = float(reference_span_mm) + c_start + c_end
    arithmetic = (f"{reference_span_mm:g} {c_start:+g} ({label(start)}) {c_end:+g} ({label(end)})")
    sources = tuple(dict.fromkeys(s for s in (src_start, src_end) if s))
    if length <= 0:
        return CutLength(None, STATUS_CONFLICTED, float(reference_span_mm), label(start), label(end),
                         -c_start, -c_end, arithmetic,
                         "CONTRIBUTIONS LEAVE NO POSITIVE LENGTH: CHECK THE ENDS", sources)
    # never FACT: the rules are observed practice awaiting confirmation at engineer approval.
    return CutLength(length, STATUS_SCALED, float(reference_span_mm), label(start), label(end),
                     -c_start, -c_end, arithmetic, "", sources)


def draft_table_mapping() -> dict[str, Any]:
    """A PRE-FILLED draft of the R12 deduction table for Blair to confirm or correct.

    Loadable by ``end_connection_deductions.table_from_mapping``.  Only what Victoria actually
    showed is filled: the web-cleat setback.  The masonry entry stays null because Victoria
    showed seat lengths are per detail (V3), so one number would be a guess.
    """
    src = ("observed, 49 Victoria Ave C1152: MDS design 7/08/19 vs Fabrication Solutions shop set, "
           "read 12-13 Nov 2026, UNCONFIRMED")
    return {
        "basis": "DRAFT pre-filled from the Victoria design-vs-shop comparison. Deductions are per "
                 "end, taken off a SUPPORT-TO-SUPPORT span (supporting web at a bolted end). "
                 "Confirm or correct via the Blair checklist Part F before use.",
        "entries": {
            "STEEL_BEAM_WEB_CLEAT": {
                "deduction_mm": SETBACK_BOLTED_MM, "source": src,
                "note": "Printed 40+40 on the Victoria details; closes M040 to 0 mm, M036 to 10 mm. "
                        "Exception observed: 0 on a 200UC46 support (Part F question 5).",
            },
            "BLOCK_WALL": {
                "deduction_mm": None, "source": "",
                "note": "Per detail, not one number: Victoria A-12 prints 200 Seating, shop nets "
                        "~150/end (~170 with a bearing plate); A-16 implied 137-162 (Part F question 2).",
            },
        },
    }
