"""Printed dimensions that the plan text runs together, resolved only by a named person's answer (Q11).

THE PROBLEM
===========
The MDS plan text of E-21 (7/8/19 issue) holds the end dimensions as ``3030``: two 30s whose gap the PDF
lost.  ``plan_detail_reader`` keeps ``3030`` raw and flags ``AMBIGUOUS_DIGITS``; nothing is assumed.

THE ANSWER (Blair, review page Q11, 30 Nov 2026)
================================================
"Use the 30 | 30 as printed", with the note "always follow the printed measurements, if there is
conflicting information flag it in orange".  That is a named person's reading of the printed text, so this
module lets the 3030 be read as 30 | 30 **on E-21 only** and says whose answer it is.

WHAT THIS MODULE DOES NOT DO
============================
* It reads nothing by itself: a run-together token is resolved only when an ``ANSWERS`` row names that
  detail and that exact token, and the row's parts must join back to the token (``30`` + ``30`` = ``3030``).
  ``3939`` on E-07 and E-09 has no answer, so it stays NOT ESTABLISHED.
* It applies no standard (the 40 | 40 rule is not used) and no default.
* The result is "named person, authority not verified": ``DESIGN_PRINTED_READ_BY_NAMED_PERSON``, never FACT
  and never CONFIRMED.
* Conflicting information is not hidden: Blair's 19 Nov note said one of the 30s is tied to a dotted line and
  reverts to 40.  The resolved dimension carries that as a conflict and ``display == "ORANGE"``, as he asked.
* It is a pure reader of a ``PlanDetail``; no renderer, schedule or pipeline uses it yet.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "STATUS_PRINTED", "STATUS_READ_BY_PERSON", "STATUS_NOT_ESTABLISHED", "DISPLAY_NORMAL", "DISPLAY_ORANGE",
    "PrintedReadingAnswer", "ANSWERS", "ResolvedDimension", "resolve_dimensions", "RUN_TOGETHER_MIN_DIGITS",
]

STATUS_PRINTED = "DESIGN_PRINTED"
STATUS_READ_BY_PERSON = "DESIGN_PRINTED_READ_BY_NAMED_PERSON (authority not verified)"
STATUS_NOT_ESTABLISHED = "NOT ESTABLISHED"
DISPLAY_NORMAL = "NORMAL"
DISPLAY_ORANGE = "ORANGE"

#: the reader treats a token of this many digits or more as possibly several numbers run together
RUN_TOGETHER_MIN_DIGITS = 4


@dataclass(frozen=True)
class PrintedReadingAnswer:
    detail_id: str
    token: str                       # the run-together text exactly as the reader gives it
    parts: tuple[float, ...]         # the numbers it is read as
    question: str
    by: str                          # account id, not a name
    at_ms: int
    note: str
    conflict: str = ""               # conflicting information that stays visible (orange)


ANSWERS: tuple[PrintedReadingAnswer, ...] = (
    PrintedReadingAnswer(
        detail_id="E-21", token="3030", parts=(30.0, 30.0), question="Q11 (e21-dims)",
        by="u_9vsyqxH4_V8f1EcQwbvGXw", at_ms=1796010929152,
        note="always follow the printed measurements , if there is conflicting information flag it in orange ",
        conflict=("Blair, 19 Nov: one of the 30s is tied to a dotted line and reverts to the standard 40 | 40; "
                  "Blair, 30 Nov (Q11): use the printed 30 | 30. The standard is not applied.")),
)


@dataclass(frozen=True)
class ResolvedDimension:
    detail_id: str
    printed_text: str
    parts: tuple[float, ...]
    status: str
    display: str
    source: str = ""
    conflicts: tuple[str, ...] = ()
    reason: str = ""


def _digits_only(token: str) -> bool:
    return token.isdigit()


def resolve_dimensions(detail: Any, answers: Iterable[PrintedReadingAnswer] = ANSWERS) -> list[ResolvedDimension]:
    """One ``ResolvedDimension`` per number printed in the detail's dimension items, in print order.

    A token shorter than ``RUN_TOGETHER_MIN_DIGITS`` digits, or not all digits (``81 5 81`` is three tokens),
    is the printed number as read.  A longer all-digit token is resolved only by a matching answer and
    otherwise is NOT ESTABLISHED, with the reader's own reason.
    """
    answers = tuple(answers)
    detail_id = str(getattr(detail, "detail_id", "") or "")
    out: list[ResolvedDimension] = []
    for item in getattr(detail, "items", None) or ():
        if getattr(item, "kind", None) != "dimension":
            continue
        for token in str(getattr(item, "text", "")).split():
            if not (_digits_only(token) and len(token) >= RUN_TOGETHER_MIN_DIGITS):
                try:
                    value = float(token)
                except ValueError:
                    out.append(ResolvedDimension(detail_id, token, (), STATUS_NOT_ESTABLISHED, DISPLAY_ORANGE,
                                                 reason="NOT A NUMBER"))
                    continue
                out.append(ResolvedDimension(detail_id, token, (value,), STATUS_PRINTED, DISPLAY_NORMAL))
                continue
            match = [a for a in answers if a.detail_id == detail_id and a.token == token]
            ok = [a for a in match if a.parts and all(p > 0 for p in a.parts)
                  and "".join(f"{p:g}" for p in a.parts) == token]
            if len(ok) == 1:
                a = ok[0]
                out.append(ResolvedDimension(
                    detail_id, token, a.parts, STATUS_READ_BY_PERSON, DISPLAY_ORANGE if a.conflict else DISPLAY_NORMAL,
                    source=f"{a.question}, account {a.by}, review page, {a.at_ms}",
                    conflicts=(a.conflict,) if a.conflict else ()))
            else:
                why = ("MORE THAN ONE ANSWER FOR THIS TOKEN" if len(match) > 1 else
                       "AN ANSWER EXISTS BUT ITS PARTS DO NOT JOIN BACK TO THE PRINTED TEXT" if match else
                       "NO ANSWER: THE DIGITS MAY BE ONE LONG NUMBER OR NUMBERS RUN TOGETHER")
                out.append(ResolvedDimension(detail_id, token, (), STATUS_NOT_ESTABLISHED, DISPLAY_ORANGE, reason=why))
    return out
