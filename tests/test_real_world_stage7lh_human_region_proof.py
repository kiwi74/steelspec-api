"""
STAGE 7L-H — HUMAN-DEFINED REGION EXTRACTION PROOF.

WHAT THIS FILE IS
=================
A proof that the EXISTING high-resolution region reader can address two known regions of the
real Sarsfield structural PDF — the C1 row of S100's COLUMN SCHEDULE, and Detail 30 on S401 —
using rectangles that were REVIEWED VISUALLY against the rendered sheet. Nothing here derives a
rectangle: each one is a stated constant, and the evidence for it is recorded beside it.

WHAT THIS FILE PROVES, AND WHAT IT DOES NOT
===========================================
PROVES  — RENDERING. That each stated rectangle renders from the page it names, at a resolution
          that materially exceeds what the whole-page path gives the model for the same region;
          that the two S401 regions are disjoint; and that a region read which cannot be parsed
          records a FAILURE rather than borrowing another region's content.

DOES NOT PROVE — EXTRACTION ACCURACY. That the model, shown these crops, actually reads
          `89x6 SHS` and Detail 30's own annotations. Every reading here is produced by a STUB
          client, so this file cannot say what the model would answer. A live call would be
          needed and is deliberately not made here: a stub proves the plumbing, never the
          reading, and a clear crop is not evidence that the model read it clearly.

WHERE THE RECTANGLES CAME FROM
==============================
Read off the rendered original sheet by eye — not from a text layer (the PDF has none: zero
text operators on pages 3 and 12), not from a tile grid, and not from inferred geometry. Each
rectangle was then rendered through `render_region_to_png` and INSPECTED before being pinned
here; the first attempt at the schedule rectangle cut the C1 row in half and was corrected,
which is the whole reason the review step exists.

STAGE 7L-K — THE REVIEWED REGION AUDIT SET (SECTION F)
======================================================
Sections A–E prove each rectangle RENDERS and is ADDRESSED correctly. Section F proves the
AUDIT SET built on those same rectangles (`app/accuracy/sarsfield_regions.py`): that it pins the
same three rectangles rather than a second, drifting copy of them; that it binds itself to the
source document's own bytes; that it scores every region on that region's OWN reading through the
EXISTING scorecard; that a reading of one rectangle can never answer another's question; and that
no region reading can become, or substitute for, a whole-page capture. Every reading in section F
comes from an INJECTED client, so nothing in this file makes a live call.

The source PDF lives outside the repository, so this file SKIPS when it is absent rather than
failing — the rectangles are the finding, and they outlive the machine they were read on.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import os
from pathlib import Path

import pytest

# The application reads its environment at import; placeholders the same way every other
# fixture-driven Sarsfield test does, so nothing here needs a real configuration.
os.environ.setdefault("SUPABASE_URL", "https://stage7lh-region.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lh-placeholder-not-a-credential")

from app.ai_analysis.pdf_vision_analyzer import (  # noqa: E402
    PageExtraction,
    RegionRequest,
    analyze_pdf_regions,
    image_budget_for_model,
    plan_region_render,
    render_region_to_png,
)
# STAGE 7L-K — the reviewed region AUDIT SET built on these same rectangles.
from app.accuracy import sarsfield_regions as REGIONS  # noqa: E402
from app.accuracy.scorecard import (  # noqa: E402
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    UNRESOLVED,
    agrees,
)
from app.accuracy.sarsfield_set import (  # noqa: E402
    SARSFIELD_EXPECTATIONS,
    sarsfield_scorecards,
)
from app.validation.evidence_quality import (  # noqa: E402
    FIELD_ASSEMBLY_REFERENCE,
    FIELD_CONNECTION_CONTENT,
)

SOURCE_PDF = Path.home() / "sarsfield-source" / "38958_60 Sarsfield Structural drawings.pdf"

MODEL = "claude-sonnet-4-6"
#: What the pipeline itself renders a page at before the model ever sees it.
PAGE_RENDER_DPI = 200

# --------------------------------------------------------------------------------------
# THE THREE REVIEWED RECTANGLES. Normalised MediaBox coordinates, origin TOP-LEFT, x right,
# y down, each in [0, 1] — the convention `validate_region` enforces and `render_region_to_png`
# documents. Each entry records the page, the rectangle, and how it was chosen.
# --------------------------------------------------------------------------------------
#: S100 (PDF page 3), the COLUMN SCHEDULE table including its header AND the whole `C1  89x6 SHS`
#: row. Chosen by eye from the rendered sheet; the first attempt ended just above the C1 row and
#: was extended downward after the render was inspected.
SCHEDULE_C1 = (3, (0.2189, 0.6755, 0.3156, 0.7290))

#: S401 (PDF page 12), the whole of DRAWN Detail 30 — `230PFC`, `250PFC`, `75x5 SHS`,
#: `89x6 SHS (C1)`, `10mm STIFFENER`, `10mm CAP PL / 6mm FWAR TO PFC` — together with its own
#: `DETAIL 30 / 1:10 / S102` label. The top edge is drawn just below the neighbouring bubble's
#: arc and the bottom just below the label, so the label is inside and the neighbour is not.
DETAIL_30 = (12, (0.2084, 0.4640, 0.3775, 0.7150))

#: S401 (PDF page 12), the NEIGHBOURING detail, kept separate: the timber detail whose own
#: annotations are `90x45 TOP PLATE M12`, `80x6mm CLEAT  2-M12 BOLTS`, `90x45 DOUBLING STUD` and
#: `2-90x45 TIMBER STUDS`. Its top edge starts BELOW Detail 30's label bubble, so this region
#: carries none of Detail 30's furniture — the detail's own label sits below the rectangle.
NEIGHBOUR = (12, (0.2114, 0.7160, 0.3699, 0.8978))

ALL_REGIONS = {"schedule_c1": SCHEDULE_C1, "detail_30": DETAIL_30, "neighbour": NEIGHBOUR}


@pytest.fixture(scope="module")
def source_pdf() -> str:
    if not SOURCE_PDF.is_file():
        pytest.skip(f"the reviewed source drawing is not on this machine: {SOURCE_PDF}")
    return str(SOURCE_PDF)


class _StubClient:
    """The existing harness's injected client: a fixed reply, and a record of what was asked."""

    class _Messages:
        def __init__(self, owner):
            self._owner = owner

        def create(self, **kwargs):
            self._owner.calls.append(kwargs)
            return self._owner.reply

    def __init__(self, reply):
        self.reply = reply
        self.calls: list[dict] = []
        self.messages = self._Messages(self)


def _reply(text: str):
    block = type("Block", (), {"type": "text", "text": text})()
    return type("Reply", (), {"content": [block], "stop_reason": "end_turn"})()


# ======================================================================================
# A. RENDERING — each reviewed rectangle renders from the sheet it names.
# ======================================================================================
class TestEachRegionRendersFromItsOwnSheet:
    @pytest.mark.parametrize("name", sorted(ALL_REGIONS))
    def test_the_rectangle_renders_to_a_non_empty_png(self, source_pdf, name):
        page, region = ALL_REGIONS[name]
        png = render_region_to_png(source_pdf, page, region, model=MODEL)
        assert png[:8] == b"\x89PNG\r\n\x1a\n", "a region must render as a PNG"
        assert len(png) > 1000, "a region that renders empty is not a region"

    @pytest.mark.parametrize("name", sorted(ALL_REGIONS))
    def test_the_rectangle_is_valid_and_addressed_by_the_real_page(self, source_pdf, name):
        page, region = ALL_REGIONS[name]
        request = RegionRequest(page, region)
        assert request.page_number == page
        assert request.region == region

    def test_a_region_off_the_document_is_refused_before_the_model_is_asked(self, source_pdf):
        """The proof's rectangles are only meaningful if a bad one cannot quietly be read
        as its neighbour: an off-page rectangle raises, and no call is made."""
        client = _StubClient(_reply("{}"))
        with pytest.raises(ValueError):
            analyze_pdf_regions(source_pdf, [RegionRequest(99, (0.1, 0.1, 0.2, 0.2))],
                                model=MODEL, client=client)
        assert client.calls == []

    def test_a_degenerate_or_inverted_rectangle_cannot_be_constructed(self):
        for bad in [(0.5, 0.5, 0.4, 0.6), (0.0, 0.0, 1.2, 1.0), (0.1, 0.1, 0.1, 0.9)]:
            with pytest.raises(ValueError):
                RegionRequest(3, bad)


# ======================================================================================
# B. RESOLUTION — the C1 crop gives the model far more of the cell than the whole-page path.
#
# This is the MECHANISM behind the 89x5 misread, stated as a measurable property rather than
# as an opinion about legibility. It is NOT a claim that the model reads it correctly.
# ======================================================================================
class TestTheCropSpendsTheBudgetOnTheRegion:
    def _model_pixels_for_region(self, page: int, region, dpi: int) -> tuple[float, float]:
        from pypdf import PdfReader

        box = PdfReader(SOURCE_PDF).pages[page - 1].mediabox
        page_width_pt = float(box.width)
        # What the model receives across the region when the WHOLE page is sent: the page is
        # rendered at PAGE_RENDER_DPI and then downscaled to the model's own long-edge budget.
        render_px = page_width_pt / 72.0 * PAGE_RENDER_DPI
        budget = image_budget_for_model(MODEL).long_edge_px
        whole_page_px = (region[2] - region[0]) * render_px * min(1.0, budget / render_px)
        # What it receives when the REGION is sent: the crop is sized to the budget directly.
        crop_px = (region[2] - region[0]) * page_width_pt / 72.0 * dpi
        return whole_page_px, crop_px

    @pytest.mark.parametrize("name", sorted(ALL_REGIONS))
    def test_the_crop_delivers_materially_more_pixels_than_a_whole_page_read(
        self, source_pdf, name
    ):
        from pypdf import PdfReader

        page, region = ALL_REGIONS[name]
        plan = plan_region_render(PdfReader(source_pdf).pages[page - 1].mediabox, region,
                                  page_number=page, model=MODEL)
        whole_page_px, crop_px = self._model_pixels_for_region(page, region, plan.dpi)
        assert crop_px / whole_page_px >= 2.0, (
            f"{name}: the crop must spend the budget on the region "
            f"({crop_px:.0f} px vs {whole_page_px:.0f} px)")

    def test_the_schedule_region_is_the_one_that_gains_most(self, source_pdf):
        """The cell that was misread is the smallest region, so cropping is what makes it
        legible at all: the model sees it at roughly a tenth of the pixels otherwise."""
        from pypdf import PdfReader

        page, region = SCHEDULE_C1
        plan = plan_region_render(PdfReader(source_pdf).pages[page - 1].mediabox, region,
                                  page_number=page, model=MODEL)
        whole_page_px, crop_px = self._model_pixels_for_region(page, region, plan.dpi)
        assert crop_px / whole_page_px >= 5.0, (
            f"the schedule region should gain at least 5x; got {crop_px / whole_page_px:.1f}x")


# ======================================================================================
# C. SEPARATION — Detail 30's region is its own, and the neighbour's is kept apart.
# ======================================================================================
class TestDetail30AndItsNeighbourAreSeparateRegions:
    def test_the_two_s401_regions_do_not_intersect(self):
        _, d30 = DETAIL_30
        _, nb = NEIGHBOUR
        overlap = not (d30[2] <= nb[0] or nb[2] <= d30[0] or d30[3] <= nb[1] or nb[3] <= d30[1])
        assert overlap is False, "a shared rectangle could read one detail's content as the other's"

    def test_detail_30s_region_reaches_below_its_own_label_band(self):
        """Detail 30's label is printed BELOW its drawing, so the rectangle must extend past
        the label to contain it — and must stop before the neighbour's drawing begins."""
        _, d30 = DETAIL_30
        _, nb = NEIGHBOUR
        assert d30[3] < nb[1], "Detail 30's region must end above the neighbour's region"

    def test_the_neighbour_region_starts_below_detail_30s_label(self):
        _, nb = NEIGHBOUR
        assert nb[1] > DETAIL_30[1][3], "the neighbour region must not reach into Detail 30's label"

    def test_both_s401_regions_name_page_12(self):
        assert DETAIL_30[0] == 12 and NEIGHBOUR[0] == 12


# ======================================================================================
# D. FAILURE CANNOT BORROW. A region read that cannot be parsed reports a failure; it never
#    returns the neighbouring region's content, and it never returns the whole page's.
# ======================================================================================
class TestAFailedRegionReadBorrowsNothing:
    @pytest.mark.parametrize("name", sorted(ALL_REGIONS))
    def test_an_unparseable_reply_is_recorded_as_a_failure(self, source_pdf, name):
        page, region = ALL_REGIONS[name]
        client = _StubClient(_reply("this is not the contract at all"))
        out = analyze_pdf_regions(source_pdf, [RegionRequest(page, region)],
                                  model=MODEL, client=client)
        assert len(out) == 1
        assert out[0].parse_failed is True
        assert out[0].raw_members == [] and out[0].raw_connections == []
        assert out[0].source_region == region
        assert out[0].page_number == page
        assert out[0].raw_response_excerpt, "the failure keeps what the provider actually said"

    def test_a_region_reading_carries_its_own_address_not_another(self, source_pdf):
        """Each reading is addressed by (real page, region) — so two readings of one page can
        never be confused for each other."""
        contract = (
            '{"drawing_number": "S401", "drawing_title": "Steel Details Sheet", "revision": "E",'
            ' "members": [], "connections": []}'
        )
        client = _StubClient(_reply(contract))
        out = analyze_pdf_regions(
            source_pdf,
            [RegionRequest(*DETAIL_30), RegionRequest(*NEIGHBOUR)],
            model=MODEL, client=client,
        )
        assert [r.source_region for r in out] == [DETAIL_30[1], NEIGHBOUR[1]]
        assert {r.page_number for r in out} == {12}
        assert len(client.calls) == 2

    @pytest.mark.parametrize("name", sorted(ALL_REGIONS))
    def test_the_model_is_told_it_is_reading_a_crop(self, source_pdf, name):
        """A crop has no page furniture to orient by, so the prompt must say which image it is
        — otherwise the model answers as if it had the whole sheet."""
        page, region = ALL_REGIONS[name]
        client = _StubClient(_reply("{}"))
        analyze_pdf_regions(source_pdf, [RegionRequest(page, region)], model=MODEL, client=client)
        text = client.calls[0]["messages"][0]["content"][1]["text"]
        assert "CROP" in text and f"page {page}" in text


# ======================================================================================
# E. THE WHOLE-PAGE PATH IS UNCHANGED.
# ======================================================================================
class TestTheWholePagePathIsUntouched:
    def test_a_page_reading_still_carries_no_region(self):
        """`source_region is None` is exactly what marks a whole-page reading, so no page
        reading can be mistaken for a region reading."""
        assert PageExtraction(page_number=12).source_region is None

    def test_the_production_pipeline_does_not_call_the_region_reader(self):
        """This proof adds no production integration: the page path still calls only
        `analyze_pdf_pages`."""
        pipeline = (Path(__file__).resolve().parents[1] / "app" / "pipeline.py").read_text()
        assert "analyze_pdf_regions" not in pipeline
        assert "analyze_pdf_pages" in pipeline


# ======================================================================================
# F. THE REVIEWED REGION AUDIT SET — STAGE 7L-K (`app/accuracy/sarsfield_regions.py`).
#
# Sections A–E above prove that each reviewed rectangle RENDERS and is ADDRESSED correctly.
# This section proves the AUDIT SET built on those same three rectangles: that it pins the
# same rectangles rather than a second, drifting copy of them; that it binds itself to the
# source document's own bytes; that it scores EVERY region on that region's OWN reading
# through the EXISTING scorecard; and that no region reading can become, or substitute for,
# a whole-page capture.
#
# Every reading here is produced by an INJECTED client, so this section makes no live call.
# A stub proves the audit's plumbing and its comparison contract. It does NOT prove what the
# model would read in a crop, and nothing here claims that: a clear crop is not evidence that
# the model read it clearly, and only a live call could say.
# ======================================================================================

#: WHAT EACH CROP'S FACTS SOUND LIKE IN A READING — phrased the way a MODEL phrases this field:
#: briefly, in its own words, and deliberately NOT in the audit's.
#:
#: That is the whole point of Stage 7L-M. A reading which has every fact right must agree
#: however it words them, so a reading here that quoted the audit's own sentences would prove
#: nothing at all. These are STUB replies, written to be CORRECT; they are never a prediction of
#: what a live model returns.
_DETAIL_30_READING = (
    "230 PFC and 250 PFC joined by a 75x5 SHS, welded",
    "10 mm cap plate with 6 mm fillet weld to PFC, plus a 10 mm stiffener",
)
_NEIGHBOUR_READING = (
    "90x45 top plate fixed with M12 bolts",
    "80x6mm cleat, 2-M12 bolts",
    "90x45 doubling stud",
)


def _region(label: str):
    """The audit's review of one rectangle, by the audit's own label for it."""
    return next(r for r in REGIONS.REVIEWED_REGIONS if r.label == label)


def _connection(connection_type: str, detail_reference: str | None = None) -> dict:
    """One connection entry in the reader's own contract shape."""
    entry = {"connection_type": connection_type, "members": [], "plates": [], "bolts": []}
    if detail_reference is not None:
        entry["detail_reference"] = detail_reference
    return entry


def _contract(members=(), connections=()) -> str:
    """One region reply, as the reader's parser expects to receive it."""
    return json.dumps({
        "drawing_number": "S401", "drawing_title": "Steel Details Sheet", "revision": "E",
        "members": list(members), "connections": list(connections),
    })


def _page_dict(page_number: int, *, members=(), connections=(), parse_failed=False,
               source_region=None) -> dict:
    """One page row of a reading, in the shape the scorecard and the identity digests read."""
    return {
        "page_number": page_number, "drawing_number": None, "drawing_title": None,
        "revision": None, "parse_failed": parse_failed,
        "raw_members": list(members), "raw_connections": list(connections),
        "source_region": source_region,
    }


def _facts_of(label: str):
    """The `VisibleFact`s one region expects — its own, in review order."""
    return tuple(e.expected for e in _region(label).expectations
                 if e.field == REGIONS.FIELD_REGION_FACT)


def _reading_stating(facts, *, page_number: int = 12,
                     source_region=None) -> tuple[dict, ...]:
    """A reading whose text states exactly `facts` and nothing else.

    Used to DROP one fact (to show a missing fact is a gap) and to LEND one region another
    region's content (to show cross-detail contamination does not pass).
    """
    return (_page_dict(page_number,
                       connections=[_connection(f.token) for f in facts],
                       source_region=source_region),)


def _perfect_readings() -> dict[str, tuple[dict, ...]]:
    """One reading per region that states every fact its crop shows, in the MODEL's own words."""
    return {
        "schedule_c1": (
            _page_dict(3, members=[{"mark": "C1", "section": "89x6 SHS"}],
                       source_region=_region("schedule_c1").rectangle),
        ),
        "detail_30": (
            _page_dict(12, members=[{"mark": "C1", "section": "89x6 SHS"}],
                       connections=[_connection(c) for c in _DETAIL_30_READING],
                       source_region=_region("detail_30").rectangle),
        ),
        "neighbour": (
            _page_dict(12, connections=[_connection(c) for c in _NEIGHBOUR_READING],
                       source_region=_region("neighbour").rectangle),
        ),
    }


#: Keys that ADDRESS evidence rather than carry its wording. Respelling an address is not a
#: wording difference — it is a different address — so the wording helpers leave these alone.
_ADDRESS_KEYS = frozenset({"mark", "detail_reference"})


def _rewording(value, change, *, _key=None):
    """`change` applied to every string that carries WORDING, addresses left untouched."""
    if isinstance(value, str):
        return value if _key in _ADDRESS_KEYS else change(value)
    if isinstance(value, dict):
        return {k: _rewording(v, change, _key=k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_rewording(v, change, _key=_key) for v in value)
    return value


def _recased(value):
    """The same reading with every wording string upper-cased — a wording difference only."""
    return _rewording(value, str.upper)


def _respaced(value):
    """The same reading with its spacing disturbed — runs widened and a leading space added.

    Whitespace only, deliberately: the scorecard's folded `section` comparison tolerates case
    and whitespace, and this stage does not change that rule. (The fact fields fold punctuation
    away too, which `test_punctuation_does_not_change_a_fact_outcome` pins separately.)

    Addresses are exempt: respacing a member's MARK would address a member that does not exist,
    which is a different reading rather than the same one spelled differently.
    """
    return _rewording(value, lambda s: "  " + s.replace(" ", "   "))


class _SequencedClient:
    """The injected client for the AUDIT SET: one reply PER REGION READ, in call order.

    `read_regions` issues one request per reviewed rectangle, so the nth call answers the nth
    rectangle. A single fixed reply could not tell the regions apart — and a test that reused
    one reply across them would be unable to show that they are kept separate at all, which is
    the property most of this section exists to pin.
    """

    class _Messages:
        def __init__(self, owner):
            self._owner = owner

        def create(self, **kwargs):
            self._owner.calls.append(kwargs)
            replies = self._owner.replies
            index = len(self._owner.calls) - 1
            return _reply(replies[index] if index < len(replies) else replies[-1])

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.messages = self._Messages(self)


def _read_all(source_pdf, replies, *, model=MODEL):
    """Every region read once, through an injected client. No live call is ever made."""
    client = _SequencedClient(replies)
    return REGIONS.read_regions(source_pdf, model=model, client=client), client


# --------------------------------------------------------------------------------------
# F.1 — the three exact page/rectangle pairs, and the one review they came from.
# --------------------------------------------------------------------------------------
class TestTheAuditPinsTheThreeReviewedRectangles:
    def test_the_audit_pins_exactly_the_three_reviewed_rectangles(self):
        assert [(r.label, r.page_number, r.rectangle) for r in REGIONS.REVIEWED_REGIONS] == [
            ("schedule_c1", 3, (0.2189, 0.6755, 0.3156, 0.7290)),
            ("detail_30", 12, (0.2084, 0.4640, 0.3775, 0.7150)),
            ("neighbour", 12, (0.2114, 0.7160, 0.3699, 0.8978)),
        ]

    @pytest.mark.parametrize("label", sorted(ALL_REGIONS))
    def test_the_audit_and_the_visual_proof_pin_the_same_rectangle(self, label):
        """The audit set and sections A–E must never drift apart. The audit IS this file's
        rectangles made repeatable, so a rectangle reviewed in one place and changed in the
        other would be two different reviews wearing one name."""
        assert (_region(label).page_number, _region(label).rectangle) == ALL_REGIONS[label]

    def test_every_rectangle_becomes_the_readers_own_request_type(self):
        requests = REGIONS.region_requests()
        assert len(requests) == len(REGIONS.REVIEWED_REGIONS) == 3
        for request, region in zip(requests, REGIONS.REVIEWED_REGIONS):
            assert isinstance(request, RegionRequest)
            assert (request.page_number, request.region) == (region.page_number, region.rectangle)
            assert request.label == region.label

    def test_each_expectation_cites_its_page_image_its_rectangle_and_its_annotation(self):
        """Every expected value has to be checkable against the sheet by a reader who was not
        here: the page image, the reviewed rectangle, and the annotation it was read from."""
        for region in REGIONS.REVIEWED_REGIONS:
            image = f"sarsfield_structural_page_extractions_page_images/page-{region.page_number}.png"
            assert str(region.rectangle) in region.citation
            assert image in region.citation
            for expectation in region.expectations:
                assert expectation.page == region.page_number
                assert str(region.rectangle) in expectation.source
                assert image in expectation.source

    def test_no_rectangle_is_derived_from_the_document(self):
        """This drawing has no text layer, so a bound, a tile grid or an inferred geometry
        could only produce a rectangle by inventing one. Every rectangle is a stated literal,
        which is what makes it a HUMAN review of where a value lives."""
        source = Path(REGIONS.__file__).read_text()
        assert "_SCHEDULE_C1_RECT = (" in source
        assert "_DETAIL_30_RECT = (" in source
        assert "_NEIGHBOUR_RECT = (" in source
        assert "extract_text" not in source


# --------------------------------------------------------------------------------------
# F.2 — the binding to the source document's own bytes.
# --------------------------------------------------------------------------------------
class TestTheAuditIsBoundToTheSourceDocumentsOwnBytes:
    def test_the_pinned_digest_is_the_reviewed_drawings_digest(self, source_pdf):
        assert REGIONS.sha256_of(source_pdf) == REGIONS.SOURCE_PDF_SHA256

    def test_the_digest_is_a_literal_and_never_read_back_from_the_file(self):
        """The constant is the finding. If it were derived from whatever file is present, the
        binding would assert nothing about which pixels were reviewed."""
        assert REGIONS.SOURCE_PDF_SHA256 == (
            "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")

    def test_the_audit_accepts_the_reviewed_drawing(self, source_pdf):
        assert REGIONS.assert_source_document(source_pdf) == REGIONS.SOURCE_PDF_SHA256

    def test_another_drawing_is_refused_and_both_hashes_are_named(self, tmp_path):
        """A drawing that hashes differently is a DIFFERENT drawing: these rectangles were
        reviewed against these pixels, and reading them from another file would be reading a
        region nobody looked at."""
        other = tmp_path / "some-other-drawing.pdf"
        other.write_bytes(b"%PDF-1.4\n% not the reviewed drawing\n")
        with pytest.raises(REGIONS.SourceDocumentMismatch) as raised:
            REGIONS.assert_source_document(other)
        assert raised.value.expected == REGIONS.SOURCE_PDF_SHA256
        assert raised.value.observed == REGIONS.sha256_of(other)
        assert raised.value.observed != REGIONS.SOURCE_PDF_SHA256
        assert REGIONS.SOURCE_PDF_SHA256 in str(raised.value)
        assert raised.value.observed in str(raised.value)

    def test_a_one_byte_change_to_the_reading_side_file_is_refused(self, tmp_path):
        changed = tmp_path / "changed.pdf"
        changed.write_bytes(b"x")
        with pytest.raises(REGIONS.SourceDocumentMismatch):
            REGIONS.assert_source_document(changed)

    def test_a_missing_drawing_is_refused_rather_than_assumed_to_match(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            REGIONS.assert_source_document(tmp_path / "absent.pdf")

    def test_every_expectation_set_is_scoped_to_the_source_documents_bytes(self):
        """A region set is narrower than a page set, never wider: the reading's own content
        identity AND the file's bytes."""
        for source_set in REGIONS.region_expectation_sets(_perfect_readings()):
            assert source_set.source_document_sha256 == REGIONS.SOURCE_PDF_SHA256
            assert source_set.identity.startswith("sha256:")
            assert source_set.name.startswith("sarsfield-region:")
            assert source_set.project_id is None

    def test_two_different_readings_do_not_share_a_region_identity(self):
        identities = [s.identity for s in REGIONS.region_expectation_sets(_perfect_readings())]
        assert len(set(identities)) == len(identities) == 3


# --------------------------------------------------------------------------------------
# F.3 — each region is scored on its OWN reading, through the existing scorecard.
# --------------------------------------------------------------------------------------
class TestEachRegionIsScoredOnItsOwnReading:
    def test_a_reading_that_states_the_pinned_facts_scores_agrees(self):
        cards = REGIONS.region_scorecards(_perfect_readings())
        # one preference cell, Detail 30's seven visible facts plus its two foreign checks, and
        # the neighbour's four facts — every one of them agreement, in the MODEL's own words.
        assert cards["schedule_c1"].counts[AGREES] == 1
        assert cards["detail_30"].counts[AGREES] == 9
        assert cards["neighbour"].counts[AGREES] == 4
        for card in cards.values():
            assert card.counts[DISAGREES] == 0
            assert card.counts[NOT_IN_CAPTURE] == 0
            assert card.counts[UNRESOLVED] == 0

    def test_every_outcome_uses_the_scorecards_own_four_outcomes(self):
        cards = REGIONS.region_scorecards(_perfect_readings())
        for card in cards.values():
            for outcome in card.outcomes:
                assert outcome.status in (AGREES, DISAGREES, UNRESOLVED, NOT_IN_CAPTURE)

    def test_the_recorded_89x5_misread_scores_disagrees_not_agrees(self):
        """The audit must catch the very misread that motivated region reading: a crop read as
        `89x5 SHS` where the drawing states `89x6 SHS`. The drawing's own value is never moved
        to meet the reading."""
        readings = _perfect_readings()
        readings["schedule_c1"] = (
            _page_dict(3, members=[{"mark": "C1", "section": "89x5 SHS"}]),
        )
        outcome = REGIONS.region_scorecards(readings)["schedule_c1"].outcomes[0]
        assert outcome.status == DISAGREES
        assert outcome.actual == "89x5 SHS"
        assert outcome.expectation.expected == "89x6 SHS"

    def test_a_reading_that_states_nothing_is_a_gap_and_never_a_pass(self):
        readings = _perfect_readings()
        readings["schedule_c1"] = (_page_dict(3, members=[]),)
        outcome = REGIONS.region_scorecards(readings)["schedule_c1"].outcomes[0]
        assert outcome.status == NOT_IN_CAPTURE

    def test_a_region_states_one_expectation_per_fact(self):
        """Fact-per-expectation is what lets an outcome NAME the fact that is missing. The old
        single prose expectation could only say that the whole phrase was wrong."""
        for label in ("detail_30", "neighbour"):
            facts = _facts_of(label)
            assert facts, f"{label} must state its facts separately"
            assert len({f.token for f in facts}) == len(facts), "fact tokens must be distinct"
        assert {f.token for f in _facts_of("detail_30")} >= {
            "89x6 SHS", "230PFC", "250PFC", "75x5 SHS",
            "10mm CAP PL", "10mm STIFFENER", "6mm FWAR TO PFC",
        }

    def test_a_scorecard_reports_the_region_it_was_built_for(self):
        cards = REGIONS.region_scorecards(_perfect_readings())
        assert set(cards) == {r.label for r in REGIONS.REVIEWED_REGIONS}
        for label, card in cards.items():
            assert card.checked == len(_region(label).expectations)


# --------------------------------------------------------------------------------------
# F.4 — provenance: every result carries its own rectangle and its real page.
# --------------------------------------------------------------------------------------
class TestARegionReadCarriesItsOwnProvenance:
    @pytest.fixture()
    def read(self, source_pdf):
        return _read_all(source_pdf, [_contract(
            members=[{"mark": "C1", "section": "89x6 SHS"}])] + [
            _contract(members=[{"mark": "C1", "section": "89x6 SHS"}],
                      connections=[_connection(c) for c in _DETAIL_30_READING]),
            _contract(connections=[_connection(c) for c in _NEIGHBOUR_READING]),
        ])

    def test_each_region_is_read_exactly_once_and_on_its_own(self, read):
        result, client = read
        assert sorted(result) == sorted(ALL_REGIONS)
        assert len(client.calls) == 3, "one request per region, never one request for two"
        for region in REGIONS.REVIEWED_REGIONS:
            assert len(result[region.label]) == 1

    def test_every_result_carries_its_own_rectangle_and_the_real_page(self, read):
        result, _ = read
        for region in REGIONS.REVIEWED_REGIONS:
            page = result[region.label][0]
            assert page["page_number"] == region.page_number
            assert tuple(page["source_region"]) == region.rectangle

    def test_the_two_page_12_regions_are_never_confused_for_each_other(self, read):
        """Detail 30 and its neighbour are BOTH page 12: the rectangle is the only thing that
        separates them, so a reading that lost its rectangle could not be told from the other."""
        result, _ = read
        detail_30 = result["detail_30"][0]["source_region"]
        neighbour = result["neighbour"][0]["source_region"]
        assert detail_30 != neighbour
        assert tuple(detail_30) == _region("detail_30").rectangle
        assert tuple(neighbour) == _region("neighbour").rectangle

    def test_the_model_is_told_which_crop_each_read_is(self, read):
        _, client = read
        for call, region in zip(client.calls, REGIONS.REVIEWED_REGIONS):
            text = call["messages"][0]["content"][1]["text"]
            assert "CROP" in text and f"page {region.page_number}" in text

    def test_the_readings_and_the_scorecards_agree_about_what_was_read(self, read):
        """End to end through the injected client: the stub states the pinned facts, so the
        region scorecards built on those readings report agreement — and nothing else."""
        result, _ = read
        cards = REGIONS.region_scorecards(result)
        assert cards["schedule_c1"].counts[AGREES] == 1
        assert cards["detail_30"].counts[AGREES] == 9
        assert cards["neighbour"].counts[AGREES] == 4
        for card in cards.values():
            assert card.counts[DISAGREES] == 0


# --------------------------------------------------------------------------------------
# F.5 — no region reading is promoted to, or substituted for, a whole-page capture.
# --------------------------------------------------------------------------------------
class TestNoRegionReadingBecomesAWholePageReading:
    def test_every_result_keeps_a_source_region(self, source_pdf):
        """`source_region is None` is exactly what marks a whole-page reading, so a region
        reading that dropped its rectangle would be indistinguishable from a page reading."""
        result, _ = _read_all(source_pdf, [
            _contract(members=[{"mark": "C1", "section": "89x6 SHS"}]),
            _contract(connections=[_connection(c) for c in _DETAIL_30_READING]),
            _contract(connections=[_connection(c) for c in _NEIGHBOUR_READING]),
        ])
        for pages in result.values():
            for page in pages:
                assert page["source_region"] is not None

    def test_the_audit_writes_nothing_to_the_capture_store(self):
        """The capture store holds ONE reading per (drawing, page) and a later parsed reading
        DISPLACES an earlier one, so persisting a region reading as an ordinary capture would
        silently replace that page's whole-page reading.

        The check is over the module's IMPORTS AND CALLS, not its prose: the module names
        `page_extraction_captures` in a docstring precisely to say it is not written to, and a
        substring test could only report that sentence back.
        """
        tree = ast.parse(Path(REGIONS.__file__).read_text())
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert not any("engineering_data" in name for name in imported), (
            "the audit set must have no access to the capture store")
        assert not any("page_extraction_capture" in name for name in imported)

        called = {node.func.id for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        called |= {node.func.attr for node in ast.walk(tree)
                   if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        for writer in ("upload_page_image", "save_capture", "store_page_image",
                       "save_page_capture", "upsert"):
            assert writer not in called, f"the audit set must not write captures ({writer})"

    def test_the_audit_set_is_not_imported_by_any_application_module(self):
        """No production integration, stated as a guard rather than as a promise: nothing
        under `app/` except the module itself may reference it."""
        app_dir = Path(REGIONS.__file__).resolve().parents[1]
        referencing = sorted(
            str(path.relative_to(app_dir)) for path in app_dir.rglob("*.py")
            if "sarsfield_regions" in path.read_text()
        )
        assert referencing == [], "region reading must stay out of production"

    def test_the_production_pipeline_does_not_call_the_audit_set(self):
        pipeline = (Path(__file__).resolve().parents[1] / "app" / "pipeline.py").read_text()
        assert "sarsfield_regions" not in pipeline
        assert "read_regions" not in pipeline
        assert "region_scorecards" not in pipeline

    def test_the_audit_exposes_no_capture_writing_or_region_stamping_entry_point(self):
        """The boundary stated positively: the module's whole public surface is reading and
        comparison. There is no function that persists a reading and none that stamps a
        rectangle onto a reading the audit did not crop itself."""
        public = {name for name in REGIONS.__all__}
        for forbidden in ("save", "write", "persist", "store", "capture", "stamp", "register"):
            assert not {name for name in public if forbidden in name.lower()}
        assert public >= {"read_regions", "region_scorecards", "region_expectation_sets"}


# --------------------------------------------------------------------------------------
# F.6 — the neighbouring detail stays separate from Detail 30.
# --------------------------------------------------------------------------------------
class TestTheNeighbourStaysSeparateFromDetail30:
    def test_the_neighbour_is_keyed_by_its_own_facts_not_by_a_drawing_reference(self):
        """The neighbour crop carries NO detail reference of its own, so its expectations are
        keyed by the facts it visibly states — never by an annotation the drawing does not
        print there."""
        neighbour = _region("neighbour")
        assert {e.mark for e in neighbour.expectations} == {
            f.token for f in _facts_of("neighbour")}
        assert "no detail reference of its own" in neighbour.citation
        assert all("/S" not in e.mark for e in neighbour.expectations)

    def test_detail_30s_foreign_expectations_name_the_neighbours_annotations(self):
        """The recorded mis-association is pinned by NAME, not merely left to be inferred from
        the facts Detail 30 would have lost."""
        detail_30 = _region("detail_30")
        foreign = {e.expected.token for e in detail_30.expectations
                   if e.field == REGIONS.FIELD_REGION_FOREIGN}
        assert foreign == {"90x45 TOP PLATE", "80x6mm CLEAT"}
        for expectation in detail_30.expectations:
            if expectation.field == REGIONS.FIELD_REGION_FOREIGN:
                assert "NOT drawn in this rectangle" in expectation.source
        # …and the neighbour's call-outs are not among Detail 30's OWN facts.
        assert {f.token for f in _facts_of("detail_30")}.isdisjoint(foreign)

    def test_the_two_s401_regions_still_disagree_about_which_facts_are_theirs(self):
        """Marks are a fact's own token, so the two regions legitimately share the tokens of
        the facts one owns and the other must not carry. What must stay disjoint is their OWN
        facts."""
        detail_30 = {f.token for f in _facts_of("detail_30")}
        neighbour = {f.token for f in _facts_of("neighbour")}
        assert detail_30.isdisjoint(neighbour)

    def test_swapping_the_two_readings_is_detected_and_never_scores_agrees(self):
        """The strongest form of the separation: give Detail 30 the NEIGHBOUR's reading and
        the neighbour Detail 30's, and the audit must report no agreement at all. A pair of
        regions that could be swapped unnoticed would not be two regions."""
        readings = _perfect_readings()
        readings["detail_30"], readings["neighbour"] = (
            readings["neighbour"], readings["detail_30"])
        cards = REGIONS.region_scorecards(readings)
        assert cards["detail_30"].counts[AGREES] == 0
        assert cards["neighbour"].counts[AGREES] == 0

    def test_the_neighbours_bolt_content_is_not_asserted_as_detail_30s(self):
        """The capture attributes the neighbour's `90x45 TOP PLATE` / `80x6mm CLEAT` content to
        30/S102. The audit keeps the two apart: Detail 30's OWN facts are the PFC/SHS detail the
        sheet actually draws there, and the neighbour's call-outs are pinned as FOREIGN."""
        own = {f.token for f in _facts_of("detail_30")}
        assert {"230PFC", "250PFC", "75x5 SHS"} <= own
        assert not {"90x45 TOP PLATE", "80x6mm CLEAT", "M12 BOLTS"} & own


# --------------------------------------------------------------------------------------
# F.7 — the 041/043-to-C1/A006 fabrication identity stays UNRESOLVED.
# --------------------------------------------------------------------------------------
class TestTheFabricationMarkIdentityStaysUnresolved:
    def test_no_region_expectation_asserts_an_assembly_reference(self):
        fields = {e.field for r in REGIONS.REVIEWED_REGIONS for e in r.expectations}
        assert FIELD_ASSEMBLY_REFERENCE not in fields

    def test_no_region_expectation_names_a_fabrication_mark_or_an_assembly(self):
        """Nothing in the region audit resolves a fabrication-mark or assembly identity: no
        expectation's address, and no expected fact, names 041, 043 or A006."""
        fields = set()
        for region in REGIONS.REVIEWED_REGIONS:
            for expectation in region.expectations:
                fields.add(expectation.field)
                token = (expectation.expected.token
                         if isinstance(expectation.expected, REGIONS.VisibleFact)
                         else str(expectation.expected))
                for unresolvable in ("041", "043", "A006", "054X", "055X"):
                    assert unresolvable not in expectation.mark
                    assert unresolvable not in token
        assert fields == {"section", REGIONS.FIELD_REGION_FACT, REGIONS.FIELD_REGION_FOREIGN}

    def test_scoring_the_regions_never_resolves_that_identity(self):
        cards = REGIONS.region_scorecards(_perfect_readings())
        for card in cards.values():
            for outcome in card.outcomes:
                assert outcome.expectation.field != FIELD_ASSEMBLY_REFERENCE
                assert outcome.expectation.mark not in {"041", "043"}

    def test_the_page_set_still_leaves_041_and_043_unresolved(self):
        """Neither set touches it: both fabrication marks carry `source_states_no_value` on the
        assembly reference, which makes the identity unreachable for ANY reading rather than
        merely unasserted in the region set."""
        fabs = {(e.mark, e.field): e for e in SARSFIELD_EXPECTATIONS["fabs"]}
        for mark in ("041", "043"):
            assert fabs[(mark, FIELD_ASSEMBLY_REFERENCE)].source_states_no_value is True

    def test_a_reading_that_volunteers_an_identity_cannot_make_it_agree(self):
        """If a crop reading invented `A006` or the mark `041`, there is nothing for it to agree
        WITH: no region expectation states an assembly reference, so the identity is not
        evaluated at all — it can neither be the reason a region agrees nor a verdict on
        whether the identity is right."""
        readings = _perfect_readings()
        readings["neighbour"] = (
            _page_dict(12, connections=[_connection(c) for c in _NEIGHBOUR_READING]
                       + [_connection("welded to assembly A006 (fabrication mark 041)")]),
        )
        card = REGIONS.region_scorecards(readings)["neighbour"]
        # every outcome is one of the neighbour's own facts …
        assert {o.expectation.mark for o in card.outcomes} == {
            f.token for f in _facts_of("neighbour")}
        # … the invented identity resolved nothing …
        assert not any(o.expectation.field == FIELD_ASSEMBLY_REFERENCE for o in card.outcomes)
        # … and the region agrees only about the facts the reading actually states.
        assert card.counts[AGREES] == 4


# --------------------------------------------------------------------------------------
# F.8 — failure: a region that cannot be read scores a gap, and borrows nothing.
# --------------------------------------------------------------------------------------
class TestAFailedAuditRegionReadBorrowsNothing:
    def test_an_unparseable_region_reply_keeps_its_own_address_and_no_content(self, source_pdf):
        result, _ = _read_all(source_pdf, ["not the contract at all"] * 3)
        for region in REGIONS.REVIEWED_REGIONS:
            page = result[region.label][0]
            assert page["parse_failed"] is True
            assert page["raw_members"] == [] and page["raw_connections"] == []
            assert page["page_number"] == region.page_number
            assert tuple(page["source_region"]) == region.rectangle
            assert page["raw_response_excerpt"], "the failure keeps what the provider said"

    def test_a_failed_region_scores_gaps_and_never_agreement(self):
        readings = {
            "schedule_c1": (_page_dict(3, parse_failed=True),),
            "detail_30": (_page_dict(12, parse_failed=True),),
            "neighbour": (_page_dict(12, parse_failed=True),),
        }
        cards = REGIONS.region_scorecards(readings)
        for card in cards.values():
            assert card.counts[AGREES] == 0
            assert card.counts[NOT_IN_CAPTURE] == card.checked

    def test_one_failed_region_does_not_borrow_another_regions_content(self, source_pdf):
        """Each rectangle is read SEPARATELY, so a region whose reply cannot be parsed keeps an
        empty reading: its neighbour's content is never substituted for it."""
        result, _ = _read_all(
            source_pdf,
            ["not the contract at all",
             _contract(members=[{"mark": "C1", "section": "89x6 SHS"}],
                       connections=[_connection(c) for c in _DETAIL_30_READING]),
             _contract(connections=[_connection(c) for c in _NEIGHBOUR_READING])],
        )
        failed = result["schedule_c1"][0]
        assert failed["parse_failed"] is True
        assert failed["raw_members"] == [] and failed["raw_connections"] == []
        assert result["detail_30"][0]["raw_members"] != []
        assert result["neighbour"][0]["raw_connections"] != []

    def test_a_failed_region_gains_nothing_from_its_neighbours_success(self, source_pdf):
        result, _ = _read_all(
            source_pdf,
            ["not the contract at all",
             _contract(members=[{"mark": "C1", "section": "89x6 SHS"}],
                       connections=[_connection(c) for c in _DETAIL_30_READING]),
             _contract(connections=[_connection(c) for c in _NEIGHBOUR_READING])],
        )
        cards = REGIONS.region_scorecards(result)
        assert cards["schedule_c1"].counts[AGREES] == 0
        assert cards["schedule_c1"].counts[NOT_IN_CAPTURE] == 1
        # …while the two regions that DID parse state their facts, in the same run.
        assert cards["detail_30"].counts[AGREES] == 9
        assert cards["neighbour"].counts[AGREES] == 4

    def test_a_region_whose_fact_is_absent_is_a_gap_not_a_borrowed_value(self):
        """Detail 30's crop names the column `89x6 SHS`. A reading of that crop that omits it —
        even one that states every other fact — reports a GAP for that fact, and never the
        section the schedule crop carries."""
        readings = _perfect_readings()
        readings["detail_30"] = _reading_stating(
            [f for f in _facts_of("detail_30") if f.token != "89x6 SHS"],
            source_region=_region("detail_30").rectangle)
        card = REGIONS.region_scorecards(readings)["detail_30"]
        assert card.status_of(12, "89x6 SHS", REGIONS.FIELD_REGION_FACT) == NOT_IN_CAPTURE
        assert card.counts[NOT_IN_CAPTURE] == 1
        assert card.counts[AGREES] == 8

    def test_an_empty_reading_cannot_be_credited_with_a_vacuous_agreement(self):
        """`region_foreign` asks a crop NOT to carry another detail's content. A reading that
        recorded nothing at all must not be credited with that: its silence is not evidence."""
        readings = _perfect_readings()
        readings["detail_30"] = (_page_dict(12),)
        card = REGIONS.region_scorecards(readings)["detail_30"]
        assert card.counts[AGREES] == 0
        assert card.counts[NOT_IN_CAPTURE] == card.checked == 9


# --------------------------------------------------------------------------------------
# F.9 — STAGE 7L-M: a FACTUAL disagreement must be separable from a WORDING one.
#
# 7L-L measured the defect: `connection_content` is compared by the shared scorecard's EXACT
# rule, so one long prose expectation reported a reading that had every fact right as
# DISAGREES — the same outcome as a reading that had the facts wrong. The region audit now
# states its facts separately and asks whether each is STATED. These tests pin that the change
# works, that it did not become permissive, and that nothing shared was weakened for it.
# --------------------------------------------------------------------------------------
class TestAConciseReadingOfTheRightFactsAgrees:
    def test_the_model_phrased_readings_agree_everywhere(self):
        """The objective, stated directly: readings that get every fact right agree, however
        briefly they phrase them. None of them quotes the audit's own wording."""
        cards = REGIONS.region_scorecards(_perfect_readings())
        for label, card in cards.items():
            assert card.counts[AGREES] == card.checked, f"{label}: {card.summary()}"
            assert card.counts[DISAGREES] == 0

    def test_a_correct_reading_agrees_without_the_drawings_own_phrasing(self):
        """The reading says `10 mm cap plate` and `6 mm fillet weld to PFC` where the drawing
        prints `10mm CAP PL` and `6mm FWAR TO PFC` — the same facts, spelled differently."""
        reading = json.dumps(_perfect_readings()["detail_30"], default=str)
        assert "10 mm cap plate" in reading
        assert "6 mm fillet weld to PFC" in reading
        assert "10mm CAP PL" not in reading
        assert "6mm FWAR TO PFC" not in reading
        assert REGIONS.region_scorecards(_perfect_readings())["detail_30"].counts[AGREES] == 9

    def test_the_prose_expectation_this_stage_removed_would_have_rejected_that_reading(self):
        """The regression, pinned. `connection_content` is still compared EXACTLY by the shared
        scorecard — this stage did not weaken it — so the former prose expectation scores that
        correct reading DISAGREES. That is exactly why the region audit no longer uses it."""
        former = ("230PFC and 250PFC joined by a 75x5 SHS and an 89x6 SHS (C1); "
                  "10mm CAP PL; 6mm FWAR TO PFC; 10mm STIFFENER")
        assert agrees(former, " ".join(_DETAIL_30_READING),
                      FIELD_CONNECTION_CONTENT) is False
        assert REGIONS.region_scorecards(_perfect_readings())["detail_30"].counts[AGREES] == 9


class TestHarmlessWordingDoesNotCauseFalseDisagreement:
    def test_case_alone_changes_no_outcome(self):
        base = REGIONS.region_scorecards(_perfect_readings())
        shouted = REGIONS.region_scorecards(_recased(_perfect_readings()))
        for label in base:
            assert shouted[label].counts == base[label].counts, label
            assert shouted[label].counts[DISAGREES] == 0

    def test_spacing_alone_changes_no_outcome(self):
        base = REGIONS.region_scorecards(_perfect_readings())
        respaced = REGIONS.region_scorecards(_respaced(_perfect_readings()))
        for label in base:
            assert respaced[label].counts == base[label].counts, label
            assert respaced[label].counts[NOT_IN_CAPTURE] == 0

    def test_punctuation_does_not_change_a_fact_outcome(self):
        """The fact fields fold punctuation away: a comma or a bracket leaves the meaning of an
        annotation unchanged, so it must leave its outcome unchanged too."""
        readings = _perfect_readings()
        readings["detail_30"] = _reading_stating(
            [dataclasses.replace(f, token=f"({f.token}),") for f in _facts_of("detail_30")],
            source_region=_region("detail_30").rectangle)
        assert REGIONS.region_scorecards(readings)["detail_30"].counts[AGREES] == 9

    def test_reordering_the_facts_changes_no_outcome(self):
        readings = _perfect_readings()
        readings["neighbour"] = _reading_stating(
            list(reversed(_facts_of("neighbour"))),
            source_region=_region("neighbour").rectangle)
        assert REGIONS.region_scorecards(readings)["neighbour"].counts[AGREES] == 4


class TestMissingMaterialFactsDoNotPass:
    @pytest.mark.parametrize("label", ["detail_30", "neighbour"])
    def test_dropping_any_single_fact_never_passes(self, label):
        facts = _facts_of(label)
        assert facts
        for dropped in facts:
            readings = _perfect_readings()
            readings[label] = _reading_stating(
                [f for f in facts if f is not dropped],
                source_region=_region(label).rectangle)
            card = REGIONS.region_scorecards(readings)[label]
            assert card.status_of(
                12, dropped.token, REGIONS.FIELD_REGION_FACT) != AGREES, dropped.token
            assert card.counts[NOT_IN_CAPTURE] >= 1, dropped.token

    def test_a_partial_reading_is_not_a_pass(self):
        """Five of Detail 30's seven facts is not a pass, however fluent the reading."""
        readings = _perfect_readings()
        readings["detail_30"] = _reading_stating(
            _facts_of("detail_30")[:5], source_region=_region("detail_30").rectangle)
        card = REGIONS.region_scorecards(readings)["detail_30"]
        assert card.counts[NOT_IN_CAPTURE] == 2
        assert card.checked == 9


class TestIncorrectFactsAndCrossDetailContaminationDoNotPass:
    def test_the_neighbours_content_read_as_detail_30_does_not_pass(self):
        """The recorded mis-association, as a reading. Every one of Detail 30's facts is a gap,
        and the two facts it wrongly carries are named DISAGREES rather than left implicit."""
        readings = _perfect_readings()
        readings["detail_30"] = _reading_stating(
            _facts_of("neighbour"), source_region=_region("detail_30").rectangle)
        card = REGIONS.region_scorecards(readings)["detail_30"]
        assert card.counts[AGREES] == 0
        assert card.counts[DISAGREES] == 2
        assert card.counts[NOT_IN_CAPTURE] == 7

    def test_detail_30s_content_read_as_the_neighbour_does_not_pass(self):
        readings = _perfect_readings()
        readings["neighbour"] = _reading_stating(
            _facts_of("detail_30"), source_region=_region("neighbour").rectangle)
        card = REGIONS.region_scorecards(readings)["neighbour"]
        assert card.counts[AGREES] == 0
        assert card.counts[NOT_IN_CAPTURE] == 4

    def test_the_recorded_89x5_misread_cannot_satisfy_the_89x6_fact(self):
        readings = _perfect_readings()
        readings["detail_30"] = (
            _page_dict(12, members=[{"mark": "C1", "section": "89x5 SHS"}],
                       connections=[_connection(c) for c in _DETAIL_30_READING],
                       source_region=_region("detail_30").rectangle),
        )
        card = REGIONS.region_scorecards(readings)["detail_30"]
        assert card.status_of(12, "89x6 SHS", REGIONS.FIELD_REGION_FACT) == NOT_IN_CAPTURE
        assert card.counts[AGREES] == 8

    def test_the_neighbour_is_not_credited_with_detail_30s_facts(self):
        """The direction that matters for the recorded mis-association: carrying Detail 30's
        content is never a reason for the neighbouring crop to agree with anything of Detail 30's."""
        readings = _perfect_readings()
        readings["neighbour"] = _reading_stating(
            _facts_of("detail_30"), source_region=_region("neighbour").rectangle)
        card = REGIONS.region_scorecards(readings)["neighbour"]
        for outcome in card.outcomes:
            assert outcome.expectation.field == REGIONS.FIELD_REGION_FACT
            assert outcome.status == NOT_IN_CAPTURE


class TestTheSharedScorecardAndWholePageBehaviourAreUnchanged:
    def test_the_shared_comparison_rules_are_exactly_as_they_were(self):
        assert agrees("89x6 SHS", "89x6 shs", "section") is True        # folded
        assert agrees("89x6 SHS", "89x6 SHS (C1)", "section") is False
        assert agrees("89x6 SHS", "89x5 SHS", "section") is False
        assert agrees("bolted end plate", "BOLTED END PLATE",
                      FIELD_CONNECTION_CONTENT) is False                # still EXACT

    def test_the_whole_page_sarsfield_sets_still_produce_their_own_outcomes(self):
        """The page-level sets are untouched: same documents, same counts, and the same genuine
        failures they exist to report."""
        cards = sarsfield_scorecards()
        # One card per document the page-level set records expectations for.
        assert set(cards) == set(SARSFIELD_EXPECTATIONS)
        assert cards["structure"].summary() == (
            "checked 39 | AGREES 18 | DISAGREES 14 | UNRESOLVED 1 | NOT_IN_CAPTURE 6")
        for page in (3, 4, 5, 6):   # the four column-schedule misreads
            assert cards["structure"].status_of(page, "C1", "section") == DISAGREES
        # …and the one detail whose captured content matches what the sheet draws.
        assert cards["structure"].status_of(
            12, "38/S101", FIELD_CONNECTION_CONTENT) == AGREES

    def test_the_shared_scorecard_was_not_touched_for_this_audit(self):
        """The fix is Sarsfield-specific. No field this audit invented appears anywhere in the
        shared scorecard, and no comparison rule was relaxed to accommodate it."""
        import app.accuracy.scorecard as scorecard
        source = Path(scorecard.__file__).read_text()
        for invented in (REGIONS.FIELD_REGION_FACT, REGIONS.FIELD_REGION_FOREIGN):
            assert invented not in source
        assert not hasattr(scorecard, "FIELD_REGION_FACT")
        assert not hasattr(scorecard, "FIELD_REGION_FOREIGN")


# --------------------------------------------------------------------------------------
# F.10 — the 7L-H tests above must still be COLLECTED, which is not the same as still
#        passing: a duplicate top-level class name silently replaces the earlier one.
# --------------------------------------------------------------------------------------
class TestTheEarlierProofsAreStillCollected:
    def test_no_top_level_name_in_this_module_is_defined_twice(self):
        """A second `class` or `def` of the same name REPLACES the first in the module
        namespace, so pytest would collect only the survivor — the earlier tests would vanish
        from the run rather than fail, and the run would look green. This section's names are
        checked against sections A–E's for exactly that reason."""
        tree = ast.parse(Path(__file__).read_text())
        names = [node.name for node in tree.body
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef))]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        assert duplicates == [], f"these names would shadow earlier definitions: {duplicates}"

    def test_the_five_earlier_proof_classes_are_present_and_distinct(self):
        tree = ast.parse(Path(__file__).read_text())
        classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
        for earlier in ("TestEachRegionRendersFromItsOwnSheet",
                        "TestTheCropSpendsTheBudgetOnTheRegion",
                        "TestDetail30AndItsNeighbourAreSeparateRegions",
                        "TestAFailedRegionReadBorrowsNothing",
                        "TestTheWholePagePathIsUntouched"):
            assert classes.count(earlier) == 1, f"{earlier} must survive exactly once"

    def test_the_name_this_section_could_have_taken_over_still_binds_section_d(self, request):
        """`TestAFailedRegionReadBorrowsNothing` is the name this section's own failure tests
        came closest to reusing. The module namespace must still bind section D's class there,
        carrying section D's methods and none of this section's."""
        survivor = getattr(request.module, "TestAFailedRegionReadBorrowsNothing")
        assert hasattr(survivor, "test_a_region_reading_carries_its_own_address_not_another")
        assert not hasattr(survivor, "test_a_failed_region_scores_gaps_and_never_agreement")
