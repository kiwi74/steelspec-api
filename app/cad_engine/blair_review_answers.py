"""Blair's answers on the Victoria review page, as read on 30 Nov 2026 (a record, not a rule engine).

SOURCE
======
The review page's database (collection ``answers``), read on 30 Nov 2026 after Chad said Blair had
submitted.  Every row was saved through the page (``via: page``) by ONE account (``u_9vsyqxH4_V8f1EcQwbvGXw``)
between 03:29 and 04:14 UTC.  The page records an account id, never a name, so each row carries the status
``ANSWERED_ON_REVIEW_PAGE_AUTHORITY_NOT_VERIFIED``: it is a named person's answer in the sense of the evidence
vocabulary (named, authority not verified), never a fact and never a ``CONFIRMED`` record.

17 of the 19 questions and all 12 statements were answered on 30 Nov.  Q4 (``title-suffix``) was answered on 1 Dec
(03:10 UTC, same account, choice a, no note) and is the last row below.  Q18 (``confirm-deduction``) is not answered.
Q20 to Q26 were published on 30 Nov and 1 Dec and have no saved answer.

WHAT EACH ROW SAYS ABOUT THE CODE (``application``)
===================================================
* ``IN_FORCE``: the code already behaves as the answer says; ``code`` names where, and a test pins it.
* ``BUILT_OPT_IN``: built as a reader or an opt-in builder (``code`` names it), flagged orange or unconfirmed as the
  answer says, and wired to nothing: no default output, sheet or pipeline uses it.
* ``NOT_YET_BUILT``: the answer is clear, no code reads it yet.  Nothing is hard-coded from it.
* ``HELD``: the answer is unclear or contradicts itself; a follow-up question is on the page (``followup``).
* ``NO_CODE_CHANGE``: the answer confirms a statement or a default that needs no change.

Nothing here is read by a drawing, a sheet or a pipeline.  It is a pinned record with a status per row, so
that "what did Blair say and what did we do with it" has one answer in the repository.
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "ACCOUNT", "STATUS_ANSWERED", "IN_FORCE", "BUILT_OPT_IN", "NOT_YET_BUILT", "HELD", "NO_CODE_CHANGE", "NOT_ANSWERED",
    "Answer", "ANSWERS", "UNANSWERED_QUESTIONS", "by_item", "held_items",
]

ACCOUNT = "u_9vsyqxH4_V8f1EcQwbvGXw"
STATUS_ANSWERED = "ANSWERED_ON_REVIEW_PAGE_AUTHORITY_NOT_VERIFIED"
IN_FORCE = "IN_FORCE"
BUILT_OPT_IN = "BUILT_OPT_IN"
NOT_YET_BUILT = "NOT_YET_BUILT"
HELD = "HELD"
NO_CODE_CHANGE = "NO_CODE_CHANGE"
NOT_ANSWERED = "NOT_ANSWERED"


@dataclass(frozen=True)
class Answer:
    item: str
    tag: str                    # Q1..Q19 or the statement id
    kind: str                   # "question" | "statement"
    choice: str                 # option letter, or "ok" / "wrong" for a statement
    option: str                 # the option's wording on the page ("" for a statement)
    note: str                   # his own words, verbatim (may be empty)
    at_ms: int                  # when the page saved it
    application: str
    code: str = ""              # where the code already behaves this way
    reading: str = ""           # what we take it to mean
    followup: str = ""          # the page question that settles a HELD row
    by: str = ACCOUNT
    status: str = STATUS_ANSWERED


def _q(item, tag, choice, option, note, at, application, **kw):
    return Answer(item, tag, "question", choice, option, note, at, application, **kw)


def _s(item, choice, note, at, application, **kw):
    return Answer(item, item, "statement", choice, "", note, at, application, **kw)


ANSWERS: tuple[Answer, ...] = (
    _q("seat-e27", "Q1", "d", "Show the scaled suggestion (about 160) in orange, unconfirmed and flagged",
       "", 1796009367580, BUILT_OPT_IN, code="plan_seat_scaling (E-27 about 160 mm, OBSERVED_SCALED, orange)",
       reading="E-27 seat may be shown as a scaled suggestion in orange, unconfirmed, flagged (OBSERVED_SCALED)."),
    _q("seat-e08", "Q2", "c", "Flag it: the engineer has to give the seat",
       "the 75mm measurement shows from the inside edge of the wall to the hole centre , use the same scaled "
       "method as the previous question", 1796009443487, HELD,
       reading="The option says flag only; the note says use the scaled method and calls the 75 a wall-edge-to-hole-"
               "centre dimension. No seat is taken from either.", followup="Q20 (seat-e08-again)"),
    _q("plate-owner", "Q3", "c", "The beam the plate is welded to in the shop (say which in the note)",
       "b11... 310uc158", 1796009563855, HELD,
       reading="The note names a beam, not a rule; a shared plate keeps its flag.", followup="Q21 (plate-owner-again)"),
    _q("title-order", "Q5", "b", "No: the order means nothing, read it off the plan", "", 1796009742838, IN_FORCE,
       code="plan_detail_reader.title_sections is kept as printed and no module reads its order as an end",
       reading="A detail title's section order never says which beam ends on which."),
    _q("junction-list", "Q6", "b", "Something is wrong or missing (say what in the note)",
       "B6 to B3 , E-21 is wrong  its is E 26D , because the detail circle captures those two beams, the two beams "
       "in E21 are B6 and B2", 1796010286416, HELD,
       reading="Read as: E-26D joins B6 to B3, E-21 joins B6 to B2. The list is not changed until he says so.",
       followup="Q23 (junction-e21)"),
    _q("catalogue", "Q7", "b", "Use the Easy Steel catalogue (say which edition or link in the note)",
       "online edition", 1796010350228, HELD,
       reading="Source named, edition not given, so no R11 figure is taken.", followup="Q25 (catalogue-edition)"),
    _q("shop-gap", "Q8", "a", "Always flag it. The shop is never used", "", 1796010359835, IN_FORCE,
       code="tests: shop data is not an input (test_plan_detail_reader, test_plan_weld_symbols)",
       reading="Shop drawings never fill a gap and are not shown as a hint."),
    _q("first-plate", "Q9", "a", "The SHS post base plate (E-07 / E-09)", "", 1796010389132, IN_FORCE,
       code="pilot_plate_victoria (E-07 base plate)", reading="The base plate was the first plate drawn."),
    _q("weld-notes", "Q10", "a", "The MDS notes state it (say where in the note)",
       "on detail MD 07 and MD 05 shows 6mm fwar , assume all other welds are 6mm but flag them in orange ",
       1796010865947, IN_FORCE,
       code="detailer_practice.assume_weld_size (R2, fillet only) and plan_weld_symbols (the printed 6 on E-07, "
            "E-09, E-21)",
       reading="A printed symbol size is printed; a fillet with no size gets 6 mm assumed and flagged. 'MD 07 and "
               "MD 05' is read as E-07 and E-09 (symbols are drawn there); E-05 draws none."),
    _q("e21-dims", "Q11", "a", "Use the 30 | 30 as printed",
       "always follow the printed measurements , if there is conflicting information flag it in orange ",
       1796010929152, BUILT_OPT_IN, code="printed_dimension_answers (E-21 3030 -> 30 | 30, orange, conflict carried)",
       reading="E-21 keeps the printed 30 | 30; a conflict is flagged orange. The reader already flags "
               "AMBIGUOUS_DIGITS on E-21."),
    _q("seat-e26", "Q12", "a", "Show the scaled suggestion (about 190, the full wall) in orange, unconfirmed and flagged",
       "", 1796010937443, BUILT_OPT_IN, code="plan_seat_scaling (E-26 about 190 mm, OBSERVED_SCALED, orange)",
       reading="E-26 seat may be a scaled suggestion in orange."),
    _q("anchors-e07", "Q13", "c", "Scaling is fine for these holes too (they would be shown in orange, unconfirmed)",
       "", 1796010987046, BUILT_OPT_IN,
       code="pilot_plate_victoria.build_model(blair_30nov=True): anchors (45, 75) and (165, 195), scaled, orange",
       reading="Anchor hole positions on E-07 and E-09 may be scaled, orange, unconfirmed. Extends scaling beyond "
               "seats; Chad gave the go-ahead on 30 Nov."),
    _q("plate-shape-e09", "Q14", "a", "Two different plates (E-07 square, E-09 L shape)",
       "E07 supports B23 and E09 supports B8", 1796011372418, BUILT_OPT_IN,
       code="pilot_plate_victoria.build_e09_base_plate_model (VIC-BP-E09, L shape, notch scaled, orange)",
       reading="Two plates: E-07 square under B23, E-09 L shape under B8. Both are drawn (E-07 and E-09 sheets); "
               "the B names are his statement, not read from the plans."),
    _q("endplate-depth", "Q15", "c", "Use a standard (put the depth, bolt rows and spacing in the note)",
       "keep the same 39/39 border from the 150x6 shs , flag in orange ", 1796011468913, BUILT_OPT_IN,
       code="pilot_plate_victoria.build_end_plate_model(blair_30nov=True): 306 deep, bolts 39 in, orange",
       reading="A 39 mm border, orange. He gave no depth or bolt rows: the build reads 'same border' as the printed "
               "width chain applied in the depth direction (306 deep, bolts 39 from each edge). Our reading, put back "
               "to him as a confirmation (review page Q26)."),
    _q("repeat-names", "Q16", "a", "A number added in plan order, B2-1, B2-2 and so on",
       "left to right or top to bottom ", 1796011521362, HELD,
       reading="Numbered in plan order, but 'left to right or top to bottom' is not one order.",
       followup="Q22 (repeat-order)"),
    _q("mark-policy", "Q17", "c", "The shop gives its own marks. SteelSpec prints no mark", "", 1796011539408, IN_FORCE,
       code="fabrication_marks (every member prints FABRICATION MARK NOT ASSIGNED; MARK_POLICY_APPROVED never set)",
       reading="No mark structure is needed; the default stands."),
    _q("weld-unsized", "Q19", "b", "Use the 6 mm fillet default (R2), flagged as assumed, only for fillet welds. "
       "A butt weld (E-06B) and the bent-and-welded flange (E-08) stay unsized and flagged",
       "", 1796011712867, IN_FORCE,
       code="detailer_practice.assume_weld_size returns None for a butt weld, an unnamed type or a printed size",
       reading="Matches R2 as built. He answered before the 30 Nov correction that the plans do print 6 on "
               "E-07, E-09 and E-21; his Q10 note shows he knew."),
    # --- statements ---
    _s("c-dims", "ok", "", 1796011726142, NO_CODE_CHANGE),
    _s("c-names", "ok", "", 1796011730811, NO_CODE_CHANGE),
    _s("c-individual", "ok", "", 1796011738652, NO_CODE_CHANGE),
    _s("c-platecode", "ok", "", 1796011745943, NO_CODE_CHANGE),
    _s("c-setback", "ok", "", 1796011759218, NO_CODE_CHANGE),
    _s("c-e18", "wrong",
       "steel spec adds the 40 and 40 measurements and allows for a 10mm gap from the cropped flange of B1 to the "
       "edge of the nearest flange of beam 4 use this formula were possible", 1796012025650, HELD,
       reading="E-18 should get a derived web-tip distance: 40 + 40 plus a 10 mm gap. The 10 mm is not printed, "
               "so it would be an assumed value in orange. Which beams 'B1' and 'beam 4' are is not clear.",
       followup="Q24 (e18-formula)"),
    _s("c-chemset", "ok", "", 1796012029881, NO_CODE_CHANGE),
    _s("c-holes", "ok", "", 1796012034032, NO_CODE_CHANGE),
    _s("c-grade", "ok", "", 1796012037869, NO_CODE_CHANGE),
    _s("c-plans", "ok", "", 1796012044855, NO_CODE_CHANGE),
    _s("c-scaled", "ok", "", 1796012051425, NO_CODE_CHANGE),
    _s("c-cutlength", "ok", "", 1796012063744, NO_CODE_CHANGE),
    # --- answered on 1 Dec 2026 (after the 30 Nov read) ---
    _q("title-suffix", "Q4", "a", "How many of that connection there are", "", 1796094640053, IN_FORCE,
       code="plan_detail_reader.PlanDetail.title_quantity (the bracketed number as a count; title_sections unchanged)",
       reading="(1) on most A-16 details, (3) on E-01 and E-15: a quantity of that connection, not a variant or a "
               "revision, and not a member. It creates no '2 off' rows and flags nothing. A title with no bracketed "
               "number has no quantity (None, not 1)."),
)

#: asked on the page and not answered when the page was last read (1 Dec 2026)
UNANSWERED_QUESTIONS: tuple[str, ...] = ("confirm-deduction",)


def by_item() -> dict[str, Answer]:
    return {a.item: a for a in ANSWERS}


def held_items() -> tuple[str, ...]:
    return tuple(a.item for a in ANSWERS if a.application == HELD)
