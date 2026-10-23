"""J63H1 — THE ACCURACY SCORECARD: drawing evidence measured against the extraction.

WHAT THIS IS
============
A pure comparison, for one known set of drawings, between what a DRAWING states (the EXPECTATION,
quoted with the source it was read from) and what SteelSpec's extraction ACTUALLY recorded (the
ACTUAL, read from a capture fixture). It extracts nothing, builds nothing and writes nothing: it
reads two records and reports where they agree.

THE FOUR OUTCOMES, AND WHY THERE ARE FOUR
=========================================
    AGREES          the extraction recorded exactly what the drawing states.
    DISAGREES       the extraction recorded a different value.
    UNRESOLVED      the DRAWING does not fix the value — an ambiguous dimension, or an identity
                    the drawing prints but no authority has established. The model picking one
                    reading does NOT make it AGREES, and this module never scores it as one.
    NOT_IN_CAPTURE  the drawing states the value but the extraction recorded NOTHING for it. This
                    is a GAP, not a pass: a drawing-read plate dimension the capture never
                    carries is reported here, never silently omitted.

THE COUNTS ARE COUNTS, NOT A GRADE
==================================
`Scorecard` reports counts. A count in a bucket is not a score, a rank or a priority — the same
rule the Step E/F audits state — and no comparison is ever "close enough": it is exact (lengths
within a stated tolerance) or it DISAGREES.
"""
from __future__ import annotations

import dataclasses

__all__ = [
    "AGREES", "DISAGREES", "UNRESOLVED", "NOT_IN_CAPTURE", "STATUSES",
    "FIELD_MARK", "FIELD_MEMBER_TYPE", "FIELD_SECTION", "FIELD_LENGTH_MM", "FIELD_QUANTITY",
    "FIELD_MATERIAL", "FIELD_SECTION_IDENTITY", "FIELD_DRAWING_NUMBER", "FIELD_REVISION",
    "FIELD_HOLE_COUNT", "FIELD_HOLE_DIAMETER_MM", "FIELD_HOLE_PATTERN", "LENGTH_TOLERANCE_MM",
    "SourceExpectation", "ExpectationOutcome", "Scorecard", "evaluate", "agrees",
]

#: The four outcomes. Closed on purpose: a fifth kind has to be declared here, so a caller cannot
#: invent one and a test cannot silently accept it.
AGREES = "AGREES"
DISAGREES = "DISAGREES"
UNRESOLVED = "UNRESOLVED"
NOT_IN_CAPTURE = "NOT_IN_CAPTURE"
STATUSES = (AGREES, DISAGREES, UNRESOLVED, NOT_IN_CAPTURE)

#: Where in a capture page's own row an expectation's actual value is read from. The first six are
#: MEMBER fields; `section_identity` is DERIVED (the token against the catalogue); the last three
#: are PAGE fields. `hole_count`/`hole_diameter_mm` are DRAWING-side expectations the extraction
#: has no member field for at all — they report NOT_IN_CAPTURE, which is the honest gap.
FIELD_MARK = "mark"
FIELD_MEMBER_TYPE = "member_type"
FIELD_SECTION = "section"
FIELD_LENGTH_MM = "length_mm"
FIELD_QUANTITY = "quantity"
FIELD_MATERIAL = "material"
FIELD_SECTION_IDENTITY = "section_identity"
FIELD_DRAWING_NUMBER = "drawing_number"
FIELD_REVISION = "revision"
FIELD_HOLE_COUNT = "hole_count"
FIELD_HOLE_DIAMETER_MM = "hole_diameter_mm"
FIELD_HOLE_PATTERN = "hole_pattern"     # the chains that LOCATE the holes on the plate

_MEMBER_FIELDS = (FIELD_MARK, FIELD_MEMBER_TYPE, FIELD_SECTION, FIELD_LENGTH_MM, FIELD_QUANTITY)
_PAGE_FIELDS = (FIELD_MATERIAL, FIELD_DRAWING_NUMBER, FIELD_REVISION)
_NUMERIC_FIELDS = (FIELD_LENGTH_MM, FIELD_QUANTITY, FIELD_HOLE_COUNT, FIELD_HOLE_DIAMETER_MM)
#: Text fields compared as ONE spelling (case and whitespace folded): a section token's case is a
#: transcription difference, never an engineering one, so `180X20FL` and `180x20FL` are one value.
_FOLDED_FIELDS = (FIELD_SECTION, FIELD_SECTION_IDENTITY, FIELD_MARK)

LENGTH_TOLERANCE_MM = 1e-6


def _folded(value) -> str:
    return " ".join(str(value).split()).upper()


@dataclasses.dataclass(frozen=True)
class SourceExpectation:
    """One value a DRAWING states, with the source it was read from — and nothing else.

    `expected` is the drawing's own value. When `source_states_no_value` is True the drawing does
    NOT fix the value (an ambiguous dimension, or an identity no authority has established), and
    `expected` is ignored: the outcome is UNRESOLVED regardless of what any model chose.
    """
    page: int
    mark: str
    field: str
    expected: object
    source: str
    source_states_no_value: bool = False


@dataclasses.dataclass(frozen=True)
class ExpectationOutcome:
    """One expectation, the value actually found, and the comparison — kept together."""
    expectation: SourceExpectation
    actual: object
    status: str
    note: str = ""

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)} (got {self.status!r}).")


@dataclasses.dataclass(frozen=True)
class Scorecard:
    """The outcomes, and their counts. Nothing ranked, nothing scored."""
    outcomes: tuple[ExpectationOutcome, ...]

    def of(self, status: str) -> tuple[ExpectationOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.status == status)

    @property
    def counts(self) -> dict[str, int]:
        return {status: len(self.of(status)) for status in STATUSES}

    @property
    def checked(self) -> int:
        return len(self.outcomes)

    def status_of(self, page: int, mark: str, field: str) -> str | None:
        """The status recorded for one (page, mark, field), or None when it was not checked."""
        for outcome in self.outcomes:
            e = outcome.expectation
            if (e.page, e.mark, e.field) == (page, mark, field):
                return outcome.status
        return None

    def summary(self) -> str:
        counts = self.counts
        return ("checked {checked} | AGREES {0} | DISAGREES {1} | UNRESOLVED {2} | "
                "NOT_IN_CAPTURE {3}".format(*(counts[s] for s in STATUSES),
                                            checked=self.checked))


def agrees(expected, actual, field: str) -> bool:
    if field in _NUMERIC_FIELDS:
        if isinstance(expected, bool) or isinstance(actual, bool):
            return False
        if not isinstance(expected, (int, float)) or not isinstance(actual, (int, float)):
            return False
        return abs(float(expected) - float(actual)) <= LENGTH_TOLERANCE_MM
    if field in _FOLDED_FIELDS:
        return _folded(expected) == _folded(actual)
    return expected == actual


def _page_material(page: dict):
    """The page's own material: the one grade its connections state, or None when they differ."""
    materials = {c.get("material") for c in (page.get("raw_connections") or []) if c.get("material")}
    return materials.pop() if len(materials) == 1 else None


def _actual(page: dict, member: dict | None, field: str, matcher):
    if field in _PAGE_FIELDS:
        if field == FIELD_MATERIAL:
            return _page_material(page)
        return page.get(field)
    if member is None:
        return None
    if field == FIELD_SECTION_IDENTITY:
        token = member.get("section")
        if not isinstance(token, str) or not token.strip() or matcher is None:
            return None
        row = matcher.match(token)
        if not row:
            return "NONE"
        return "EXACT" if _folded(row.get("name")) == _folded(token) else "SUFFIX_FALLBACK"
    return member.get(field)


def evaluate(expectations, pages, matcher=None, resolver=None) -> Scorecard:
    """Compare every expectation against the capture. `pages` is the capture's own page list.

    `resolver`, when given, is asked FIRST for each expectation and may return its own
    `ExpectationOutcome` — used for a field whose evidence lives somewhere other than a member
    row (the plate hole call-outs, which sit on a connection's bolt entry). Returning None hands
    the expectation back to the generic path below.
    """
    by_page = {page.get("page_number"): page for page in pages}
    outcomes: list[ExpectationOutcome] = []
    for expectation in expectations:
        if resolver is not None:
            resolved = resolver(expectation)
            if resolved is not None:
                outcomes.append(resolved)
                continue
        page = by_page.get(expectation.page)
        member = None
        if page is not None and expectation.field not in _PAGE_FIELDS:
            member = next((m for m in (page.get("raw_members") or [])
                           if m.get("mark") == expectation.mark), None)

        if expectation.source_states_no_value:
            outcomes.append(ExpectationOutcome(
                expectation, None, UNRESOLVED,
                "the drawing does not fix this value; no reading is scored as correct."))
            continue
        if page is None:
            outcomes.append(ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE, "no capture page for this drawing page."))
            continue
        if expectation.field in _MEMBER_FIELDS and member is None:
            outcomes.append(ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE,
                f"the extraction recorded no member {expectation.mark!r} on this page."))
            continue

        actual = _actual(page, member, expectation.field, matcher)
        if actual is None:
            outcomes.append(ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE,
                "the drawing states this value; the extraction recorded nothing for it."))
        elif agrees(expectation.expected, actual, expectation.field):
            outcomes.append(ExpectationOutcome(expectation, actual, AGREES))
        else:
            outcomes.append(ExpectationOutcome(
                expectation, actual, DISAGREES,
                f"the drawing states {expectation.expected!r}; the extraction recorded {actual!r}."))
    return Scorecard(tuple(outcomes))
