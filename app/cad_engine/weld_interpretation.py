"""INTERPRET A WELD CALLOUT ONLY AS FAR AS THE SOURCE ACTUALLY STATES IT.

WHY THIS EXISTS
===============
The corpus contains exactly five distinct source weld callouts, and no parser: the two drawing-wide
notes and the three located callouts are hand-transcribed in accuracy modules. That means the
literal text is never validated, two different note wordings can be conflated, and an attribute
the source does not state can be supplied by habit.

This module reads ONLY the wordings present in the captured corpus:

    ALL WELDS <n> mm FWAR UNO                              -> fillet, n, ALL ROUND, default scope
    ALL WELDS <n> mm CONT. F.W. (SP <electrode>) UNO        -> fillet, n, CONTINUOUS, default scope
    <n>mm FWAR TO PFC                                      -> located fillet, n, ALL ROUND, target PFC
    <n> FWAR                                               -> located fillet, n, ALL ROUND, target unstated
    <dims> EA FWAR                                         -> AMBIGUOUS (no weld size stated)

Every other wording is UNINTERPRETED: the literal callout is preserved and no typed claim is made.
`CONT. F.W.` is NEVER read as all-round; `FWAR` is NEVER read as continuous. Nothing here locates a
weld, decides a joint, or infers a side, length, pitch or member — those are separate questions.

An interpretation is a READING, not a verification. `INTERPRETED` means the wording supports these
attributes; it does not mean the drawing was read correctly or that the weld applies to any joint.
"""
from __future__ import annotations

import dataclasses
import re

from app.cad_engine.weld_requirements import MAX_WELD_SIZE_MM, MIN_WELD_SIZE_MM

__all__ = [
    "SCOPE_GENERAL",
    "SCOPE_LOCATED",
    "STATUS_INTERPRETED",
    "STATUS_UNINTERPRETED",
    "STATUS_AMBIGUOUS",
    "REASON_NO_WELD_WORDING",
    "REASON_NO_WELD_SIZE",
    "REASON_SIZE_OUT_OF_RANGE",
    "REASON_TARGET_UNSTATED",
    "WeldInterpretation",
    "interpret_general_note",
    "interpret_located_callout",
]

SCOPE_GENERAL = "GENERAL"
SCOPE_LOCATED = "LOCATED"

STATUS_INTERPRETED = "INTERPRETED"
STATUS_UNINTERPRETED = "UNINTERPRETED"
STATUS_AMBIGUOUS = "AMBIGUOUS"

REASON_NO_WELD_WORDING = "NO_SUPPORTED_WELD_WORDING"
REASON_NO_WELD_SIZE = "NO_WELD_SIZE_STATED"
REASON_SIZE_OUT_OF_RANGE = "WELD_SIZE_OUT_OF_PLAUSIBLE_RANGE"
REASON_TARGET_UNSTATED = "WELD_TARGET_NOT_STATED"

_NUMBER = r"(\d+(?:\.\d+)?)"
_GENERAL_FWAR = re.compile(rf"^ALL WELDS {_NUMBER} ?mm FWAR UNO$", re.IGNORECASE)
_GENERAL_CONT = re.compile(
    rf"^ALL WELDS {_NUMBER} ?mm CONT\.? ?F\.?W\.? ?(?:\(SP [A-Z0-9]+\) ?)?UNO$", re.IGNORECASE)
_LOCATED = re.compile(
    rf"^{_NUMBER}\s*(?:mm)?\s*FWAR(?:\s+TO\s+([A-Z0-9]+))?$", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class WeldInterpretation:
    """What a callout's own wording supports — and nothing more."""
    callout: str
    scope: str
    status: str
    weld_type: str | None = None
    size_mm: float | None = None
    all_round: bool | None = None
    default_scope: bool | None = None
    continuity: str | None = None
    target_family: str | None = None
    reasons: tuple[str, ...] = ()

    @property
    def interpreted(self) -> bool:
        return self.status == STATUS_INTERPRETED


def _size(value: str) -> tuple[float | None, tuple[str, ...]]:
    size = float(value)
    if not (MIN_WELD_SIZE_MM <= size <= MAX_WELD_SIZE_MM):
        return None, (REASON_SIZE_OUT_OF_RANGE,)
    return size, ()


def _general(callout: str, *, fwar: bool) -> WeldInterpretation:
    match = _GENERAL_FWAR.match(callout) if fwar else _GENERAL_CONT.match(callout)
    if match is None:
        return WeldInterpretation(
            callout=callout, scope=SCOPE_GENERAL, status=STATUS_UNINTERPRETED,
            reasons=(REASON_NO_WELD_WORDING,))
    size, reasons = _size(match.group(1))
    if size is None:
        return WeldInterpretation(
            callout=callout, scope=SCOPE_GENERAL, status=STATUS_UNINTERPRETED, reasons=reasons)
    return WeldInterpretation(
        callout=callout, scope=SCOPE_GENERAL, status=STATUS_INTERPRETED,
        weld_type="fillet", size_mm=size,
        all_round=True if fwar else False,
        default_scope=True,
        # `CONT.` is continuity; it is NOT all-round. `FWAR` states all-round; it is NOT continuity.
        continuity=None if fwar else "CONTINUOUS",
    )


def interpret_general_note(callout: str) -> WeldInterpretation:
    """Interpret a DRAWING-WIDE weld note, or refuse to interpret it.

    Only the two wordings evidenced in the corpus are supported. Anything else — including a
    located callout, an electrode-only note, or a wording with an unstated size — is
    UNINTERPRETED and keeps its literal text.
    """
    text = " ".join(str(callout).split())
    for fwar in (True, False):
        result = _general(text, fwar=fwar)
        if result.status == STATUS_INTERPRETED:
            return result
    if _GENERAL_FWAR.match(text) or _GENERAL_CONT.match(text):
        # The wording matched but the size was implausible; return that named refusal.
        return _general(text, fwar=bool(_GENERAL_FWAR.match(text)))
    return WeldInterpretation(
        callout=text, scope=SCOPE_GENERAL, status=STATUS_UNINTERPRETED,
        reasons=(REASON_NO_WELD_WORDING,))


def interpret_located_callout(callout: str) -> WeldInterpretation:
    """Interpret a LOCATED weld callout's own wording, or say why it cannot be read.

    A located callout states a size and treatment; it does NOT state which member, face, side or
    run it applies to. `target_family` records a section family the callout names ("TO PFC"), and
    is still only a family, never a member mark.
    """
    text = " ".join(str(callout).split())
    match = _LOCATED.match(text)
    if match is None:
        # A callout with no number immediately before FWAR (e.g. `100x10 EA FWAR`) does not
        # state a weld size; the leading numbers are plate dimensions.
        return WeldInterpretation(
            callout=text, scope=SCOPE_LOCATED, status=STATUS_AMBIGUOUS,
            reasons=(REASON_NO_WELD_SIZE,))
    size, reasons = _size(match.group(1))
    if size is None:
        return WeldInterpretation(
            callout=text, scope=SCOPE_LOCATED, status=STATUS_UNINTERPRETED, reasons=reasons)
    target = match.group(2).upper() if match.group(2) else None
    return WeldInterpretation(
        callout=text, scope=SCOPE_LOCATED, status=STATUS_INTERPRETED,
        weld_type="fillet", size_mm=size, all_round=True, default_scope=False,
        target_family=target,
        reasons=() if target is not None else (REASON_TARGET_UNSTATED,))
