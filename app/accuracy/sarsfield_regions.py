"""STAGE 7L-K — THE REVIEWED REGION AUDIT SET FOR THE SARSFIELD STRUCTURAL DRAWING.

WHAT THIS IS
============
Three rectangles of the real Sarsfield structural drawing, each REVIEWED BY EYE against the
rendered sheet and then pinned here, and the facts the drawing states inside each one. It reads
each rectangle with the EXISTING region reader (`analyze_pdf_regions` / `RegionRequest`) and
measures the reading with the EXISTING scorecard (`app.accuracy.scorecard`), so a region reading
is the same kind of object, and gets the same four outcomes, as any other reading.

WHY REGIONS AT ALL
==================
The whole-page path loses small regions to the model's image budget: the pipeline renders a page
at 200 dpi and the model downscales it to 1568 px, so a schedule cell arrives at roughly a tenth
of the pixels a crop of it delivers. That is the measured mechanism behind the recorded
`89x5 SHS` misread and the Detail 30 mis-association. A crop does not raise the budget — it
SPENDS it on the region.

WHERE THE RECTANGLES CAME FROM, AND WHAT THEY ARE NOT
=====================================================
Every rectangle was read off the rendered sheet by eye and then RENDERED AND INSPECTED before
being pinned: the first schedule rectangle cut the C1 row in half, and the neighbour's reached
into Detail 30's label, and both were corrected. **No rectangle is derived.** This drawing has no
text layer at all — zero text operators, zero fonts, the text is vector outlines — so no
text-bound, tile-grid or geometry method can produce one without inferring it.

A rectangle is a HUMAN REVIEW of WHERE A VALUE LIVES, and nothing more. It is not a claim about
what the value is, and it never establishes which fabrication mark a drawn member is.

HOW A REGION READING IS COMPARED — FACTS, NOT PHRASES
=====================================================
A crop is a picture of ANNOTATIONS, so each reviewed rectangle states the FACTS it visibly
contains — a PFC, a plate thickness, a weld — one expectation per fact, and a reading is asked
whether it states each one. Wording is not engineering content: case, spacing and punctuation
are folded away, and where a correct reading may reasonably spell a fact differently (expanding
the drawing's `FWAR` to 'fillet weld') the accepted spellings are recorded as data beside the
fact, so widening what counts as one fact is an explicit edit rather than a hidden loosening.

What is NOT relaxed is the fact itself. A fact the reading never states is a GAP, never a pass,
and an outcome names WHICH fact is missing. Stage 7L-L measured the alternative: one long prose
expectation compared exactly, which reported a reading that had every fact right as DISAGREES —
indistinguishable from one that had the facts wrong. Detail 30 additionally carries
`region_foreign` expectations, the neighbouring detail's own call-outs, which that rectangle must
NOT carry: attributing them to Detail 30 is reported as a DISAGREES on the fact wrongly carried
rather than left to be inferred from the facts it lost.

WHAT THIS SET DELIBERATELY DOES NOT DO
======================================
It does NOT write to `page_extraction_captures`, and it is not called by `app/pipeline.py`. The
capture store identifies one reading per (drawing, page) and a parsed later reading displaces an
earlier one, so persisting a region reading as an ordinary capture would silently replace the
page's whole-page reading. Region readings therefore stay in the caller's hands, keyed by their
own label, beside the page reading and never in place of it.
"""
from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from app.accuracy.sarsfield_set import sarsfield_resolver
from app.accuracy.scorecard import (
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    UNRESOLVED,
    SourceExpectation,
    ExpectationOutcome,
    Scorecard,
    evaluate,
)
from app.validation.evidence_quality import (
    SourceExpectationSet,
    reading_identity,
)

__all__ = [
    "SOURCE_PDF",
    "SOURCE_PDF_SHA256",
    "FIELD_REGION_FACT",
    "FIELD_REGION_FOREIGN",
    "VisibleFact",
    "ReviewedRegion",
    "REVIEWED_REGIONS",
    "DETAIL_32_RECT",
    "DETAIL_32_FACTS",
    "DETAIL_32_REGION",
    "DETAIL_32_REVIEWED_REGIONS",
    "detail_32_region_requests",
    "SourceDocumentMismatch",
    "sha256_of",
    "assert_source_document",
    "region_requests",
    "read_regions",
    "region_scorecards",
    "sarsfield_region_resolver",
    "region_expectation_sets",
]

REPO = Path(__file__).resolve().parents[2]

#: The original drawing. It lives OUTSIDE the repository, so every reader here must be prepared
#: for it to be absent — the rectangles and the expectations are the finding, and they outlive
#: the machine they were read on.
SOURCE_PDF = Path.home() / "sarsfield-source" / "38958_60 Sarsfield Structural drawings.pdf"

#: The exact bytes this audit was reviewed against. A drawing that hashes differently is a
#: DIFFERENT drawing: the rectangles were reviewed against these pixels, and reading them from
#: another file would be reading a region nobody looked at.
SOURCE_PDF_SHA256 = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"

#: Where a page's rendered image sits in the repository — the same image the citation names.
_PAGE_IMAGE = "tests/data/sarsfield_structural_page_extractions_page_images/page-{page}.png"

#: THE TWO FIELDS THIS SET ADDS, and the reason neither is in `evidence_quality`'s vocabulary: an
#: existing connection-scoped field is answered from a connection a capture files under a DETAIL
#: REFERENCE, and two of these crops state no reference at all — the neighbour crop carries no
#: label by design. A crop is a PICTURE OF ANNOTATIONS, so the question it can be asked is
#: whether a FACT is visible in it, not whether some field of a record equals a phrase.
#:
#:   `region_fact`    — a fact the crop VISIBLY STATES: a section, a plate thickness, a weld.
#:   `region_foreign` — a fact this crop must NOT carry, because it belongs to another detail.
#:
#: WHY THE EXPECTATION IS NO LONGER A PROSE PHRASE. Stage 7L-L measured the behaviour while it
#: was one. `connection_content` is compared by the scorecard's EXACT rule, so a reading that
#: captured every one of Detail 30's facts but described them in its own words scored DISAGREES —
#: indistinguishable from a reading that had the facts outright wrong. One 118-character
#: expectation also could not say WHICH fact was missing.
#:
#: The comparison is a PRESENCE test over the reading's own text (`_reading_text`), so where a
#: model chooses to file a crop's annotation is its own business. It is deliberately NOT a
#: similarity measure: a fact is either stated or it is not, and a fact that is not stated is a
#: GAP — never a pass.
FIELD_REGION_FACT = "region_fact"
FIELD_REGION_FOREIGN = "region_foreign"


def _comparable(text) -> str:
    """A fact's comparable form: letters and digits only, upper-cased.

    Case, spacing and punctuation are not engineering content. `89x6 SHS`, `89X6 SHS` and
    `89 x 6 shs` are one section, and `10 mm cap plate` is the same plate as `10mm CAP PL`.
    """
    return "".join(ch for ch in str(text).upper() if ch.isalnum())


@dataclasses.dataclass(frozen=True)
class VisibleFact:
    """One thing a crop VISIBLY states, and the spellings a correct reading may use for it.

    `token` is the drawing's OWN spelling, quoted from the annotation. `alternatives` are the
    other spellings a correct reading of the SAME annotation may legitimately use — a model that
    expands the drawing's `FWAR` to `fillet weld`, say. That list is a HUMAN review decision
    recorded as data, so widening what counts as one fact is an explicit, testable edit rather
    than an implicit loosening of a comparison rule.
    """
    token: str
    citation: str
    alternatives: tuple[str, ...] = ()

    def spellings(self) -> tuple[str, ...]:
        """Every accepted spelling, the drawing's own first."""
        return (self.token, *self.alternatives)

    def stated_in(self, comparable_text: str) -> bool:
        """True when the reading states this fact under ANY accepted spelling.

        `comparable_text` is already `_comparable` form (see `_reading_text`).
        """
        return any(_comparable(s) and _comparable(s) in comparable_text
                   for s in self.spellings())


class SourceDocumentMismatch(ValueError):
    """The file offered is not the drawing this audit was reviewed against."""

    def __init__(self, expected: str, observed: str):
        super().__init__(
            f"the source document hashes {observed}; this audit was reviewed against {expected}."
        )
        self.expected = expected
        self.observed = observed


def sha256_of(path: Path | str) -> str:
    """The SHA-256 of a file's bytes, read in chunks. Reads only; writes nothing."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assert_source_document(path: Path | str = SOURCE_PDF) -> str:
    """The digest when `path` IS this audit's drawing, else a refusal. Never a silent fallback."""
    candidate = Path(path)
    if not candidate.is_file():
        raise FileNotFoundError(f"the reviewed source drawing is not present: {candidate}")
    observed = sha256_of(candidate)
    if observed != SOURCE_PDF_SHA256:
        raise SourceDocumentMismatch(SOURCE_PDF_SHA256, observed)
    return observed


@dataclasses.dataclass(frozen=True)
class ReviewedRegion:
    """One reviewed rectangle, and the facts the drawing states inside it.

    `label` is the AUDIT's own name for the rectangle — never a drawing annotation, and never
    read as one. `citation` names the page image, the rectangle itself, and the annotation each
    expected value was read from, so every expectation can be checked against the sheet.
    """
    label: str
    page_number: int
    rectangle: tuple[float, float, float, float]
    citation: str
    expectations: tuple[SourceExpectation, ...]

    def request(self):
        """This rectangle as the region reader's own request type."""
        from app.ai_analysis.pdf_vision_analyzer import RegionRequest

        return RegionRequest(self.page_number, self.rectangle, label=self.label)


def _cited(page_number: int, rectangle, annotation: str) -> str:
    return (
        f"{SOURCE_PDF.name} page {page_number} image ({_PAGE_IMAGE.format(page=page_number)}), "
        f"reviewed rectangle (x0, y0, x1, y1) = {rectangle}: {annotation}"
    )


# ======================================================================================
# THE THREE REVIEWED RECTANGLES. Normalised MediaBox coordinates, origin TOP-LEFT.
# ======================================================================================
_SCHEDULE_C1_RECT = (0.2189, 0.6755, 0.3156, 0.7290)
_DETAIL_30_RECT = (0.2084, 0.4640, 0.3775, 0.7150)
_NEIGHBOUR_RECT = (0.2114, 0.7160, 0.3699, 0.8978)

def _visible(page_number: int, rectangle, token: str, annotation: str,
             alternatives: tuple[str, ...] = ()) -> VisibleFact:
    """One visible fact, cited to the annotation that prints it inside a reviewed rectangle."""
    return VisibleFact(token=token, citation=_cited(page_number, rectangle, annotation),
                       alternatives=alternatives)


def _fact(page: int, fact: VisibleFact) -> SourceExpectation:
    """A fact the crop states. The fact's own token is the address, so one fact's outcome can
    be read back by name (`Scorecard.status_of`)."""
    return SourceExpectation(page=page, mark=fact.token, field=FIELD_REGION_FACT,
                             expected=fact, source=fact.citation)


def _foreign(page: int, fact: VisibleFact) -> SourceExpectation:
    """A fact this crop must NOT carry — another detail's content, named so that attributing it
    to this detail is reported rather than merely inferred from a missing value."""
    return SourceExpectation(page=page, mark=fact.token, field=FIELD_REGION_FOREIGN,
                             expected=fact, source=fact.citation)


#: WHAT DETAIL 30'S CROP VISIBLY STATES — one expectation per fact, each quoted from its own
#: annotation. These are the facts the 7L-L review re-read off the rendered crop, so an outcome
#: names WHICH fact is missing rather than reporting one prose phrase as wrong.
_DETAIL_30_FACTS: tuple[VisibleFact, ...] = (
    _visible(12, _DETAIL_30_RECT, "89x6 SHS",
             "the vertical member annotated '89x6 SHS (C1)' — quoted from the crop's own "
             "member label, and the column the schedule lists as C1."),
    _visible(12, _DETAIL_30_RECT, "230PFC", "the PFC drawn on the left, annotated '230PFC'."),
    _visible(12, _DETAIL_30_RECT, "250PFC", "the PFC drawn on the right, annotated '250PFC'."),
    _visible(12, _DETAIL_30_RECT, "75x5 SHS",
             "the horizontal SHS annotating the join between the two PFCs: '75x5 SHS'."),
    _visible(12, _DETAIL_30_RECT, "10mm CAP PL",
             "the cap plate call-out '10mm CAP PL 6mm FWAR TO PFC'.",
             alternatives=("10mm cap plate",)),
    _visible(12, _DETAIL_30_RECT, "10mm STIFFENER",
             "the stiffener call-out '10mm STIFFENER'."),
    _visible(12, _DETAIL_30_RECT, "6mm FWAR TO PFC",
             "the weld call-out on the cap plate: '6mm FWAR TO PFC' — 'FWAR' being fillet weld "
             "all round, which a correct reading may expand.",
             alternatives=("6mm fillet weld to PFC", "6mm weld to PFC", "6mm FWAR")),
)

#: WHAT DETAIL 30'S CROP MUST NOT CARRY — the neighbouring timber detail's own call-outs, quoted
#: from the crop below it. The capture attributes exactly this content to 30/S102, so a reading
#: that repeats the mis-association is reported as DISAGREES on the fact it wrongly carries,
#: rather than only as a gap on the facts it lost.
_DETAIL_30_FOREIGN: tuple[VisibleFact, ...] = (
    _visible(12, _DETAIL_30_RECT, "90x45 TOP PLATE",
             "the neighbouring detail's top plate call-out '90x45 TOP PLATE M12  4.6/S BOLTS AT "
             "800 CRS  50x50x3mm WASHERS'. It is NOT drawn in this rectangle."),
    _visible(12, _DETAIL_30_RECT, "80x6mm CLEAT",
             "the neighbouring detail's cleat call-out '80x6mm CLEAT  2-M12 BOLTS  50x50x3mm "
             "WASHERS'. It is NOT drawn in this rectangle.",
             alternatives=("80x6 CLEAT",)),
)

#: WHAT THE NEIGHBOURING CROP VISIBLY STATES — its top plate, its cleat, the M12 bolts fixing
#: both, and the doubling stud. Kept separate from Detail 30's facts on purpose: the two crops
#: are adjacent, and a result that assigns these to Detail 30 must not pass.
_NEIGHBOUR_FACTS: tuple[VisibleFact, ...] = (
    _visible(12, _NEIGHBOUR_RECT, "90x45 TOP PLATE",
             "'90x45 TOP PLATE M12  4.6/S BOLTS AT 800 CRS  50x50x3mm WASHERS' — the top plate "
             "the timber studs are bolted through."),
    _visible(12, _NEIGHBOUR_RECT, "80x6mm CLEAT",
             "'80x6mm CLEAT  2-M12 BOLTS  50x50x3mm WASHERS' — the cleat fixing the stud to the "
             "beam.",
             alternatives=("80x6 CLEAT",)),
    _visible(12, _NEIGHBOUR_RECT, "M12 BOLTS",
             "the M12 bolts the top plate and the cleat are both fixed with: 'M12  4.6/S BOLTS "
             "AT 800 CRS' and '2-M12 BOLTS'.",
             alternatives=("M12",)),
    _visible(12, _NEIGHBOUR_RECT, "90x45 DOUBLING STUD",
             "'90x45 DOUBLING STUD WELL SPIKED'."),
)


REVIEWED_REGIONS: tuple[ReviewedRegion, ...] = (
    ReviewedRegion(
        label="schedule_c1",
        page_number=3,
        rectangle=_SCHEDULE_C1_RECT,
        citation=_cited(
            3, _SCHEDULE_C1_RECT,
            "S100 COLUMN SCHEDULE: the header table and the whole 'C1   89x6 SHS' row.",
        ),
        expectations=(
            # A schedule CELL is a value a reading files as a member, so this stays the scorecard's
            # own folded `section` comparison: it answers "what size does the schedule state for
            # C1?", and it is the expectation that catches the recorded 89x5 misread.
            SourceExpectation(
                page=3, mark="C1", field="section", expected="89x6 SHS",
                source=_cited(3, _SCHEDULE_C1_RECT,
                              "the schedule row printing the column mark 'C1' against the size "
                              "'89x6 SHS'."),
            ),
        ),
    ),
    ReviewedRegion(
        label="detail_30",
        page_number=12,
        rectangle=_DETAIL_30_RECT,
        citation=_cited(
            12, _DETAIL_30_RECT,
            "S401 DETAIL 30 / 1:10 / S102: the drawn detail and its own label bubble.",
        ),
        expectations=(
            tuple(_fact(12, fact) for fact in _DETAIL_30_FACTS)
            + tuple(_foreign(12, fact) for fact in _DETAIL_30_FOREIGN)
        ),
    ),
    ReviewedRegion(
        label="neighbour",
        page_number=12,
        rectangle=_NEIGHBOUR_RECT,
        citation=_cited(
            12, _NEIGHBOUR_RECT,
            "S401: the neighbouring timber detail, drawn between Detail 30's label bubble "
            "above and its own label below. The rectangle starts BELOW Detail 30's bubble, so "
            "this crop carries none of Detail 30's furniture, and it carries no detail "
            "reference of its own — which is why its expectations are keyed by the audit's own "
            "facts rather than by a drawing annotation. Its content is the content the capture "
            "attributes to 30/S102.",
        ),
        expectations=tuple(_fact(12, fact) for fact in _NEIGHBOUR_FACTS),
    ),
)


# ======================================================================================
# M1.56H2 — DETAIL 32 / S102, S401 PAGE 12
#
# A SEPARATE reviewed region, deliberately not added to the Stage 7L-K three-region audit
# set above: that set is pinned as exactly three rectangles by its own tests, and changing
# its membership would silently redefine a completed audit. Detail 32 reuses the same
# `ReviewedRegion` / `VisibleFact` mechanism, the same normalised top-left coordinates and
# the same source-document SHA-256.
# ======================================================================================
_DETAIL_32_RECT = (0.48, 0.55, 0.68, 0.72)

DETAIL_32_FACTS: tuple[VisibleFact, ...] = (
    _visible(
        12, _DETAIL_32_RECT, "150x80x6 CLEAT",
        "the cleat call-out '150x80x6 CLEAT' in Detail 32/S102.",
        alternatives=("150 x 80 x 6 CLEAT",),
    ),
    _visible(
        12, _DETAIL_32_RECT, "2 - M20 8.8/S BOLTS",
        "the bolt call-out '2 - M20 8.8/S BOLTS' in Detail 32/S102.",
        alternatives=("2-M20 8.8/S BOLTS", "2 - M20 8.8S BOLTS"),
    ),
    _visible(
        12, _DETAIL_32_RECT, "200UB30",
        "the member label '200UB30' in Detail 32/S102.",
        alternatives=("200 UB30",),
    ),
    _visible(
        12, _DETAIL_32_RECT, "200 PFC",
        "the member label '200 PFC' in Detail 32/S102.",
        alternatives=("200PFC",),
    ),
)

DETAIL_32_REGION = ReviewedRegion(
    label="detail_32",
    page_number=12,
    rectangle=_DETAIL_32_RECT,
    citation=_cited(
        12, _DETAIL_32_RECT,
        "S401 DETAIL 32 / 1:10 / S102: the drawn cleat detail, its call-outs "
        "'2 - M20 8.8/S BOLTS' and '150x80x6 CLEAT', the member labels '200UB30' and "
        "'200 PFC', and its own 'DETAIL 32 / S102' label bubble. This is the region "
        "reviewed for M1.56H2; it is not one of the Stage 7L-K audit rectangles.",
    ),
    expectations=tuple(_fact(12, fact) for fact in DETAIL_32_FACTS),
)

DETAIL_32_REVIEWED_REGIONS: tuple[ReviewedRegion, ...] = (DETAIL_32_REGION,)


def detail_32_region_requests():
    """The Detail 32 reviewed rectangle as the reader's own request object(s)."""
    return tuple(region.request() for region in DETAIL_32_REVIEWED_REGIONS)


def region_requests():
    """The three reviewed rectangles as the reader's own request objects, in order."""
    return tuple(region.request() for region in REVIEWED_REGIONS)


def _reading_text(pages: Sequence[Mapping[str, Any]]) -> str:
    """Everything a reading holds, as ONE comparable string.

    A fact is looked for across the reading's whole surface — its member sections, connection
    descriptions, plate and bolt entries, titles — because where a model files a crop's
    annotation is its own choice, and a fact that WAS read is a fact that was read wherever it
    was filed.
    """
    parts: list[str] = []

    def collect(value) -> None:
        if isinstance(value, Mapping):
            for item in value.values():
                collect(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                collect(item)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (str, int, float)):
            parts.append(str(value))

    collect(list(pages))
    return _comparable(" ".join(parts))


def _holds_content(pages: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the reading recorded ANY member or connection.

    A crop's annotations can only be carried by what a reading recorded, so a reading with
    neither holds nothing to ask about. That matters for `region_foreign`: an empty reading
    must not be credited with a VACUOUS agreement about content it never had.
    """
    return any((page.get("raw_members") or page.get("raw_connections"))
               for page in pages if isinstance(page, Mapping))


def _fact_outcome(expectation: SourceExpectation, text: str,
                  holds_content: bool) -> ExpectationOutcome:
    """Whether ONE fact is stated in the reading. A presence test, never a similarity measure."""
    fact: VisibleFact = expectation.expected
    if expectation.source_states_no_value:
        return ExpectationOutcome(
            expectation, None, UNRESOLVED,
            "the drawing does not fix this value; no reading is scored as correct.")
    stated = fact.stated_in(text)
    if expectation.field == FIELD_REGION_FOREIGN:
        # The expectation is the ABSENCE of another detail's fact, so here AGREES means
        # "correctly absent" and DISAGREES means this crop's reading carries content that is not
        # this detail's. That reports the recorded mis-association by name — but only a reading
        # that recorded something can be credited with correctly not carrying it.
        if stated:
            return ExpectationOutcome(
                expectation, fact.token, DISAGREES,
                f"this crop's reading carries {fact.token!r}, which belongs to another detail — "
                "the rectangle does not show it.")
        if not holds_content:
            return ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE,
                "the reading of this rectangle recorded no member and no connection, so not "
                "carrying this other detail's content says nothing.")
        return ExpectationOutcome(expectation, None, AGREES,
                                  "the crop's reading does not carry this other detail's content.")
    if stated:
        return ExpectationOutcome(expectation, fact.token, AGREES)
    return ExpectationOutcome(
        expectation, None, NOT_IN_CAPTURE,
        f"the drawing states {fact.token!r} inside this rectangle; the reading records nothing "
        "that states it.")


def sarsfield_region_resolver(pages: Sequence[Mapping[str, Any]]) -> Callable:
    """The region set's resolver: the EXISTING `sarsfield_resolver` first, then this set's two
    fact fields.

    Nothing about the existing fields changes — a `section`, the bolt fields, the assembly
    reference and the weld requirement are answered exactly as they are for a page reading, and
    the shared scorecard's comparison rules are untouched. `region_fact` and `region_foreign`
    are the additions, and they are the only ones.
    """
    base = sarsfield_resolver(pages)
    text = _reading_text(pages)
    holds_content = _holds_content(pages)

    def resolve(expectation: SourceExpectation) -> ExpectationOutcome | None:
        if expectation.field in (FIELD_REGION_FACT, FIELD_REGION_FOREIGN):
            return _fact_outcome(expectation, text, holds_content)
        return base(expectation)

    return resolve


def read_regions(filepath: Path | str = SOURCE_PDF, *, model: str | None = None,
                 client: Any = None) -> dict[str, tuple[dict[str, Any], ...]]:
    """Read EACH reviewed rectangle on its own: `{label: (page dict, ...)}`.

    One request per region, so no two rectangles are ever combined into one read and each result
    stays addressed by its own label, page and rectangle. `client` is the reader's own injection
    seam — a test supplies one and makes no live call.

    READ-ONLY: this writes nothing, and in particular nothing to `page_extraction_captures`.
    """
    from app.ai_analysis.pdf_vision_analyzer import analyze_pdf_regions

    readings: dict[str, tuple[dict[str, Any], ...]] = {}
    for region in REVIEWED_REGIONS:
        extracted = analyze_pdf_regions(
            str(filepath), [region.request()], model=model, client=client,
        )
        readings[region.label] = tuple(dataclasses.asdict(page) for page in extracted)
    return readings


def region_scorecards(readings: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Scorecard]:
    """One `Scorecard` per region, over THAT region's own reading and no other."""
    return {
        region.label: evaluate(
            region.expectations, readings[region.label], None,
            sarsfield_region_resolver(readings[region.label]),
        )
        for region in REVIEWED_REGIONS
    }


def region_expectation_sets(
    readings: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[SourceExpectationSet, ...]:
    """This set's expectations, each bound to the CONTENT IDENTITY of its region's reading AND
    to the source document's own bytes.

    The binding is deliberately two things at once: the reading's digest, so the expectations
    match only the reading they were recorded against; and `source_document_sha256`, so they
    match only that PDF. A region set is therefore narrower than a page set, never wider.
    """
    return tuple(
        SourceExpectationSet(
            identity=reading_identity(readings[region.label]),
            expectations=region.expectations,
            resolver_factory=sarsfield_region_resolver,
            matcher=None,
            source_document_sha256=SOURCE_PDF_SHA256,
            project_id=None,
            name=f"sarsfield-region:{region.label}",
        )
        for region in REVIEWED_REGIONS
    )
