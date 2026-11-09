"""
HIGH-RESOLUTION REGION EXTRACTION — offline proof.

WHAT THIS FILE IS. Every test here runs with NO network, NO model call, NO database and
NO file written outside pytest's tmp_path. The one real-model test at the bottom is
skipped unless an operator both asks for it and has the source drawings.

WHY REGIONS EXIST AT ALL, in one line: the provider downscales any image to the model's
own image budget before the model sees it, so a whole A1 sheet arrives with each 1:5
detail reduced to a couple of hundred pixels — and a crop does not raise that budget, it
SPENDS it on the detail instead of on the rest of the sheet. These tests pin the sizing
arithmetic, the coordinate convention (the part that is silently wrong if it is wrong),
the read-only property of the region path, and the field rules that catch the mistakes
real readings of these sheets actually made.

THE FROZEN FIXTURE. `FIXTURE_REGIONS` below is the frozen region set and `FIXTURE_SHA256`
the source hashes, from the fixture report. They are asserted for internal consistency
here (in the unit square, captions inside their own box) and used for real only by the
opt-in test, which needs PDFs that live outside this repository.

FIELDS MARKED `visual_ground_truth_required` ARE NOT ASSERTED ANYWHERE. They are listed so
the gap is visible, not so it can be guessed at: a plate's CLASSIFICATION and the
association between a callout and the member it labels are not in the text layer, and
this file never claims them.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path


import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from reportlab.lib.pagesizes import A1  # noqa: E402
from reportlab.pdfgen import canvas as pdf_canvas  # noqa: E402


# ======================================================================================
# THE FROZEN FIXTURE (from the fixture report; not re-derived here)
# ======================================================================================
FIXTURE_DIR = Path.home() / "Downloads" / "Blair docs"

FIXTURE_SHA256 = {
    "HAMA.2006 Steel Details 1.pdf":
        "cdb329ac86969fa5dcac88276a2bdd3fc32e4c8c070547020392e0e134ef8c6f",
    "HAMA.2007 Steel Details 2.pdf":
        "c15705fa6875a319d3aba3576f51c37f439f72055cc24a62403f0cfee60ecd87",
}

#: region = (x0, y0, x1, y1) normalised to the PDF MediaBox, origin TOP-LEFT,
#: x increasing right, y increasing DOWN. Each detail's own caption is inside its box —
#: asserted below — and no other detail's caption is.
FIXTURE_REGIONS = {
    "1/SD14": {
        "file": "HAMA.2006 Steel Details 1.pdf", "page": 1,
        "region": (0.4700, 0.3750, 0.7350, 0.6680),
        "caption": "1-SD14", "caption_xy": (0.613, 0.648),
        "evidence_class": "ARCHITECT_REPRODUCED",
        "engineer_issued_verified": False,
    },
    "3/SD11": {
        "file": "HAMA.2007 Steel Details 2.pdf", "page": 1,
        "region": (0.0450, 0.0283, 0.3700, 0.3858),
        "caption": "3-SD11", "caption_xy": (0.078, 0.361),
        "evidence_class": "ARCHITECT_REPRODUCED",
        "engineer_issued_verified": False,
    },
    "4/SD11": {
        "file": "HAMA.2007 Steel Details 2.pdf", "page": 1,
        "region": (0.0300, 0.4248, 0.2350, 0.6301),
        "caption": "4-SD11", "caption_xy": (0.087, 0.599),
        "evidence_class": "ARCHITECT_REPRODUCED",
        "engineer_issued_verified": False,
    },
    "2/SD12": {
        "file": "HAMA.2007 Steel Details 2.pdf", "page": 1,
        "region": (0.0200, 0.6372, 0.2700, 0.9345),
        "caption": "2-SD12", "caption_xy": (0.120, 0.899),
        "evidence_class": "ARCHITECT_REPRODUCED",
        "engineer_issued_verified": False,
    },
}

#: Callout strings the SHEETS' OWN TEXT LAYER carries inside each box (`pdftotext -bbox`,
#: attributed by bounding-box centre). These are the values a reading must agree with.
FIXTURE_EXPECTED_TEXT = {
    "1/SD14": ["1-SD14", "FRAME", "DETAILS", "GRID", "J", "4mm", "CAP", "PLATE.", "FWAR",
               "150", "x", "100", "x", "5", "RHS", "100", "x", "4", "SHS", "50", "x", "4",
               "SHS.", "5FWAR", "4/M16", "150", "PFC", "200", "x", "120", "x", "6", "PLATE",
               "NOTE:", "DELIVER", "AS", "FRAME.", "NO", "SITE", "WELD"],
    # NOTE: tokens are VERBATIM from the text layer, punctuation included — the sheet's
    # own word is "(CENTRAL" and "POST)", not "CENTRAL" and "POST". A fixture that
    # tidied them would stop being a check on what the text layer actually carries.
    "3/SD11": ["3-SD11", "GRID", "8/B", "CONNECTION", "150", "x", "75", "x", "6", "PLATE.",
               "6FWAR.", "2/M16", "150PFC", "100", "x", "6", "SHS", "200UB25", "TRANSOM",
               "(CENTRAL", "TO", "POST)", "6FW", "2/M12", "TOP", "BRACED", "WALL",
               "OFFSET", "FROM", "POST"],
    "4/SD11": ["4-SD11", "CORNER", "DETAIL", "B", "8", "150PFC", "100", "x", "6", "SHS",
               "150", "x", "75", "x", "6", "PLATE.", "6FWAR", "2/M16", "45°", "MITRE"],
    "2/SD12": ["2-SD12", "PLAN", "VIEW", "ON", "8/E", "E", "8", "200UB25", "150", "x", "75",
               "x", "6", "PLATE.", "2/M16", "200UB25.", "6FWAR", "100", "x", "6", "SHS",
               "150", "PFC", "2/M12", "50", "CRS", "100", "x", "75", "x", "8", "T", "CUT",
               "FROM", "250UB26"],
}

#: Fields the text layer CANNOT settle. Listed so the gap is visible; never asserted.
VISUAL_GROUND_TRUTH_REQUIRED = {
    "1/SD14": ["plate_type", "callout_to_member_association", "member_marks"],
    "3/SD11": ["plate_type", "callout_to_member_association", "member_marks",
               "bolt_group_to_plate_association"],
    "4/SD11": ["plate_type", "callout_to_member_association", "member_marks"],
    "2/SD12": ["plate_type", "callout_to_member_association", "member_marks"],
}

_FIXTURES_PRESENT = all((FIXTURE_DIR / name).is_file() for name in FIXTURE_SHA256)
_OPT_IN = "STEELSPEC_HAMA_REGION_FIXTURES"

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

# ======================================================================================
# THE MODULES UNDER TEST, IMPORTED INSIDE A FIXTURE RATHER THAN AT MODULE SCOPE
# ======================================================================================
# `app/config.py` reads its environment at IMPORT time (`os.environ["SUPABASE_URL"]`), so
# importing anything under `app` requires a placeholder first — and once `app.config` is
# cached it keeps that placeholder for the rest of the session, however the environment is
# restored afterwards.
#
# THAT IS A GLOBAL SIDE EFFECT, AND IT IS LOAD-BEARING TO UNDO IT. This module's name
# sorts before every `test_real_world_*` module, so a placeholder left in `os.environ` or
# in `sys.modules` would be handed to the live tests that load the repo's own `.env` —
# `test_real_world_j4_*` adopts a key only when it is NOT ALREADY SET ("an operator-
# supplied environment always wins") — and they would dial a host that does not exist
# instead of doing their work. That is the identical failure `test_real_world_l12_*`
# already causes for `test_real_world_j15_*` when it happens to be collected first; this
# module must not add a second instance of it, so it changes nothing globally at all.
#
# Both halves are therefore saved and given back, and the modules this import ADDED are
# dropped again — the same teardown `test_real_world_j21_*::env_bound_modules` performs,
# for the same reason.
_PLACEHOLDER_ENV = {
    "SUPABASE_URL": "https://region-extraction.test.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "region-test-placeholder-not-a-credential",
}
_MODULES = None


@pytest.fixture(scope="module", autouse=True)
def _app_modules():
    """The modules under test, imported under a placeholder environment that is given back
    afterwards along with the `sys.modules` entries the import added."""
    global _MODULES
    import importlib
    import types

    saved = {name: os.environ.get(name) for name in _PLACEHOLDER_ENV}
    before = set(sys.modules)
    for name, value in _PLACEHOLDER_ENV.items():
        os.environ.setdefault(name, value)
    try:
        _MODULES = types.SimpleNamespace(
            analyzer=importlib.import_module("app.ai_analysis.pdf_vision_analyzer"),
            rules=importlib.import_module("app.validation.extraction_field_rules"),
        )
        _MODULES.ValidationIssue = _MODULES.rules.ValidationIssue
        yield _MODULES
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        for name in set(sys.modules) - before:
            if name == "app" or name.startswith("app."):
                del sys.modules[name]


# ======================================================================================
# A synthetic A1 page, so the rendering tests need no external file.
# ======================================================================================
A1_W_PT, A1_H_PT = A1          # 1683.78 x 2383.94 -> we lay it out LANDSCAPE
PAGE_W_PT, PAGE_H_PT = max(A1), min(A1)


def _synthetic_pdf(path: Path, *, text: str = "SYNTHETIC DETAIL") -> Path:
    """One landscape A1 page with a full-page frame and one mark in each quadrant, so a
    crop of any quadrant can be told apart from the whole page by its own pixels."""
    c = pdf_canvas.Canvas(str(path), pagesize=(PAGE_W_PT, PAGE_H_PT))
    c.setLineWidth(2)
    c.rect(20, 20, PAGE_W_PT - 40, PAGE_H_PT - 40)
    for fx, fy, label in ((0.25, 0.75, "TL"), (0.75, 0.75, "TR"),
                          (0.25, 0.25, "BL"), (0.75, 0.25, "BR")):
        c.setFont("Helvetica-Bold", 120)
        c.drawCentredString(fx * PAGE_W_PT, fy * PAGE_H_PT, label)
    c.setFont("Helvetica", 24)
    c.drawString(40, 40, text)
    c.showPage()
    c.save()
    return path


@pytest.fixture()
def synthetic_pdf(tmp_path):
    return _synthetic_pdf(tmp_path / "synthetic.pdf")


# ======================================================================================
# 1. Region validation
# ======================================================================================
class TestRegionValidation:
    def test_a_well_formed_region_is_returned_unchanged_as_floats(self):
        assert _MODULES.analyzer.validate_region((0, 0, 1, 1)) == (0.0, 0.0, 1.0, 1.0)
        assert _MODULES.analyzer.validate_region([0.25, 0.5, 0.75, 0.9]) == (0.25, 0.5, 0.75, 0.9)

    @pytest.mark.parametrize("bad,why", [
        ((0.5, 0.5, 0.4, 0.6), "x0 >= x1"),
        ((0.1, 0.6, 0.5, 0.4), "y0 >= y1"),
        ((0.5, 0.5, 0.5, 0.6), "zero width"),
        ((-0.1, 0, 0.5, 0.5), "outside the unit square"),
        ((0, 0, 1.2, 1), "outside the unit square"),
        ((0, -0.5, 1, 1), "outside the unit square"),
        (("a", 0, 1, 1), "not a number"),
        ((0, 0, 1, None), "not a number"),
        ((0, 0, 1, True), "boolean"),
        ((0, 0, 1, float("nan")), "NaN"),
        ((0, 0, 1, float("inf")), "infinite"),
        ((0, 0, 1), "wrong length"),
        (None, "wrong type"),
        ("0,0,1,1", "wrong type"),
    ])
    def test_a_malformed_region_is_refused_rather_than_clamped(self, bad, why):
        """Clamping would read a rectangle the caller did not ask for, which is worse
        than refusing: the reading would look like it answered the question asked."""
        with pytest.raises(ValueError):
            _MODULES.analyzer.validate_region(bad)

    def test_the_unit_square_corners_are_accepted(self):
        assert _MODULES.analyzer.validate_region((0.0, 0.0, 1.0, 1.0)) == (0.0, 0.0, 1.0, 1.0)


# ======================================================================================
# 2. The coordinate convention — the part that is silently wrong if it is wrong
# ======================================================================================
class TestCoordinateConvention:
    class _Box:
        def __init__(self, left, bottom, width, height):
            self.left, self.bottom, self.width, self.height = left, bottom, width, height
            self.top = bottom + height
            self.right = left + width

    def test_the_origin_is_top_left_and_y_grows_downward(self):
        """Normalised (0,0) is the page's TOP-left corner, so its PDF point has the
        LARGEST y — PDF user space puts the origin bottom-left with y increasing UP."""
        box = self._Box(0, 0, 1000, 500)
        left, bottom, right, top = _MODULES.analyzer._region_rect_pt(box, (0.0, 0.0, 0.5, 0.5))
        assert (left, right) == (0.0, 500.0)
        assert top == 500.0 and bottom == 250.0       # the TOP half

    def test_the_bottom_right_corner_lands_at_the_pdf_origin(self):
        box = self._Box(0, 0, 1000, 500)
        left, bottom, right, top = _MODULES.analyzer._region_rect_pt(box, (0.5, 0.5, 1.0, 1.0))
        assert (left, bottom, right, top) == (500.0, 0.0, 1000.0, 250.0)

    def test_a_mediabox_that_does_not_start_at_zero_is_respected(self):
        """A page box with a non-zero origin is added in, not ignored."""
        box = self._Box(100, 50, 1000, 500)
        left, bottom, right, top = _MODULES.analyzer._region_rect_pt(box, (0.0, 0.0, 1.0, 1.0))
        assert (left, bottom, right, top) == (100.0, 50.0, 1100.0, 550.0)


# ======================================================================================
# 3. Model-aware sizing
# ======================================================================================
class TestSizing:
    def test_the_configured_model_is_the_standard_tier(self):
        budget = _MODULES.analyzer.image_budget_for_model(_MODULES.analyzer.PDF_VISION_MODEL)
        assert budget.tier == "standard"
        assert (budget.long_edge_px, budget.visual_tokens) == (1568, 1568)

    def test_a_later_model_gets_the_high_resolution_budget(self):
        budget = _MODULES.analyzer.image_budget_for_model("claude-opus-5-5")
        assert budget.tier == "high_resolution"
        assert (budget.long_edge_px, budget.visual_tokens) == (2576, 4784)

    def test_an_unknown_model_falls_back_to_the_STANDARD_budget(self):
        """Never a bigger one: assuming a limit that may not exist would silently waste
        tokens, while assuming a smaller one only loses resolution."""
        for model in ("some-future-model", "", None, "claude-sonnet-4-5"):
            assert _MODULES.analyzer.image_budget_for_model(model).tier == "standard"

    def test_no_model_limit_is_hard_coded_as_a_single_universal_number(self):
        """The 1568/2576 split must come from the table, not from one constant."""
        assert _MODULES.analyzer.image_budget_for_model("claude-opus-5-5").long_edge_px != \
            _MODULES.analyzer.image_budget_for_model("claude-sonnet-4-6").long_edge_px

    def test_visual_tokens_round_up_on_each_axis(self):
        assert _MODULES.analyzer.visual_tokens_for(28, 28) == 1
        assert _MODULES.analyzer.visual_tokens_for(29, 28) == 2      # one px over -> a second patch
        assert _MODULES.analyzer.visual_tokens_for(1, 1) == 1
        assert _MODULES.analyzer.visual_tokens_for(560, 560) == 400  # 20 x 20

    @pytest.mark.parametrize("model", ["claude-sonnet-4-6", "claude-opus-5-5"])
    def test_a_planned_region_stays_inside_every_limit(self, model):
        box = TestCoordinateConvention._Box(0, 0, PAGE_W_PT, PAGE_H_PT)
        plan = _MODULES.analyzer.plan_region_render(box, (0.045, 0.028, 0.37, 0.386), model=model)
        budget = _MODULES.analyzer.image_budget_for_model(model)
        assert max(plan.width_px, plan.height_px) <= budget.long_edge_px
        assert max(plan.width_px, plan.height_px) <= _MODULES.analyzer.API_MAX_IMAGE_EDGE_PX
        assert plan.visual_tokens <= budget.visual_tokens
        # and it is the LARGEST such dpi: one more would break a limit. The next-dpi size
        # is computed with the SAME ceiling the module uses, so this compares like with
        # like rather than testing the module against a rounding it does not use.
        import math
        nxt_w = max(1, math.ceil((plan.rect_pt[2] - plan.rect_pt[0]) / 72 * (plan.dpi + 1)))
        nxt_h = max(1, math.ceil((plan.rect_pt[3] - plan.rect_pt[1]) / 72 * (plan.dpi + 1)))
        assert (max(nxt_w, nxt_h) > budget.long_edge_px
                or _MODULES.analyzer.visual_tokens_for(nxt_w, nxt_h) > budget.visual_tokens)

    def test_the_8000_px_hard_cap_binds_when_the_token_budget_would_not(self, monkeypatch):
        """A tiny region could otherwise be rendered at a dpi whose pixel dimensions break
        the provider's hard per-image limit. The cap must bind first."""
        box = TestCoordinateConvention._Box(0, 0, PAGE_W_PT, PAGE_H_PT)
        huge = _MODULES.analyzer.ImageBudget(long_edge_px=10 ** 9, visual_tokens=10 ** 12,
                                    model="unlimited", tier="test")
        monkeypatch.setattr(_MODULES.analyzer, "image_budget_for_model", lambda m: huge)
        plan = _MODULES.analyzer.plan_region_render(box, (0.0, 0.0, 0.01, 0.01), model="x")
        assert max(plan.width_px, plan.height_px) <= _MODULES.analyzer.API_MAX_IMAGE_EDGE_PX

    def test_a_degenerate_region_is_refused(self):
        box = TestCoordinateConvention._Box(0, 0, PAGE_W_PT, PAGE_H_PT)
        with pytest.raises(ValueError):
            _MODULES.analyzer.plan_region_render(box, (0.5, 0.5, 0.5, 0.6))

    def test_a_bad_page_number_is_refused(self):
        box = TestCoordinateConvention._Box(0, 0, PAGE_W_PT, PAGE_H_PT)
        for bad in (0, -1, "1", 1.5, True):
            with pytest.raises(ValueError):
                _MODULES.analyzer.plan_region_render(box, (0, 0, 0.5, 0.5), page_number=bad)


# ======================================================================================
# 4. Rendering one region (offline, from a synthetic page)
# ======================================================================================
class TestRegionRendering:
    def test_a_region_renders_only_that_region(self, synthetic_pdf):
        """A left-half crop must be about half as wide as the whole page rendered at the
        same dpi — that is the whole point of cropping rather than rendering and cutting."""
        from PIL import Image
        region_png = _MODULES.analyzer.render_region_to_png(str(synthetic_pdf), 1, (0.0, 0.0, 0.5, 1.0))
        image = Image.open(BytesIO(region_png))
        plan = _MODULES.analyzer.plan_region_render(
            PdfReader(str(synthetic_pdf)).pages[0].mediabox, (0.0, 0.0, 0.5, 1.0))
        # The plan is an upper bound: the rasteriser may produce one pixel less.
        assert abs(image.size[0] - plan.width_px) <= 1
        assert abs(image.size[1] - plan.height_px) <= 1
        assert image.size[0] < PAGE_W_PT          # far narrower than the A1 page in points
        # half the page's WIDTH, the full height: the crop's aspect is half the A1
        # page's own aspect (2383.94 / 1683.78), i.e. ~0.708 — not 0.5
        assert abs(image.size[0] / image.size[1] - (PAGE_W_PT / PAGE_H_PT) / 2) < 0.02

    def test_what_is_actually_rendered_stays_inside_the_budget(self, synthetic_pdf):
        """The property that matters is about the IMAGE, not the plan: whatever the
        rasteriser produces must still fit the model's budget, or it would be silently
        downscaled all over again."""
        from PIL import Image
        region = (0.02, 0.03, 0.51, 0.77)
        image = Image.open(BytesIO(
            _MODULES.analyzer.render_region_to_png(str(synthetic_pdf), 1, region)))
        budget = _MODULES.analyzer.image_budget_for_model(_MODULES.analyzer.PDF_VISION_MODEL)
        assert max(image.size) <= budget.long_edge_px
        assert _MODULES.analyzer.visual_tokens_for(*image.size) <= budget.visual_tokens

    def test_the_rendered_bytes_are_a_png(self, synthetic_pdf):
        png = _MODULES.analyzer.render_region_to_png(str(synthetic_pdf), 1, (0.1, 0.1, 0.4, 0.4))
        assert png.startswith(b"\x89PNG\r\n\x1a\n")

    def test_a_region_off_the_page_is_refused(self, synthetic_pdf):
        with pytest.raises(ValueError):
            _MODULES.analyzer.render_region_to_png(str(synthetic_pdf), 2, (0.1, 0.1, 0.4, 0.4))

    def test_the_renderer_touches_no_storage(self, synthetic_pdf, monkeypatch):
        """It renders and returns bytes. It never uploads, records or writes a file."""
        def explode(*a, **k):                     # pragma: no cover - must not run
            raise AssertionError("the region renderer must not persist anything")
        monkeypatch.setattr(_MODULES.analyzer, "upload_page_image", explode)
        before = set(Path(synthetic_pdf).parent.iterdir())
        _MODULES.analyzer.render_region_to_png(str(synthetic_pdf), 1, (0.1, 0.1, 0.4, 0.4))
        assert set(Path(synthetic_pdf).parent.iterdir()) == before


# ======================================================================================
# 5. Region extraction is read-only, and keeps the real page identity
# ======================================================================================
class _StubBlock:
    def __init__(self, text): self.type, self.text = "text", text


class _StubResponse:
    def __init__(self, text): self.content, self.stop_reason = [_StubBlock(text)], "end_turn"


class _StubMessages:
    def __init__(self, owner): self._owner = owner
    def create(self, **kwargs):
        self._owner.calls.append(kwargs)
        return _StubResponse(self._owner.reply)


class _StubClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.messages = _StubMessages(self)


CONTRACT = (
    '{"drawing_number": "A.2007", "drawing_title": "Steel Details 2", "revision": null,'
    ' "members": [], "connections": [{"detail_reference": "3-SD11", "connects_members": [],'
    ' "connection_type": "bolted", "bolts": [{"quantity": 2, "size": "M16", "grade": null}],'
    ' "plates": [{"type": null, "thickness_mm": 6, "width_mm": 75, "depth_mm": 150}],'
    ' "welds": [{"type": "fillet", "size_mm": 6}], "material": null, "confidence": 80}]}'
)


class TestRegionExtractionIsReadOnly:
    def test_it_returns_a_reading_addressed_by_page_and_region(self, synthetic_pdf):
        client = _StubClient(CONTRACT)
        out = _MODULES.analyzer.analyze_pdf_regions(
            str(synthetic_pdf), [_MODULES.analyzer.RegionRequest(1, (0.1, 0.1, 0.4, 0.4))],
            model="claude-sonnet-4-6", client=client)
        assert len(out) == 1
        page = out[0]
        assert page.page_number == 1                      # the REAL page, not an ordinal
        assert page.source_region == (0.1, 0.1, 0.4, 0.4)
        assert page.parse_failed is False
        assert page.raw_connections[0]["detail_reference"] == "3-SD11"
        assert len(client.calls) == 1

    def test_the_region_reaches_the_model_as_a_crop_and_says_so(self, synthetic_pdf):
        client = _StubClient(CONTRACT)
        _MODULES.analyzer.analyze_pdf_regions(
            str(synthetic_pdf), [_MODULES.analyzer.RegionRequest(1, (0.0, 0.0, 0.5, 1.0))],
            model="claude-sonnet-4-6", client=client)
        message = client.calls[0]
        assert message["system"] == _MODULES.analyzer.EXTRACTION_SYSTEM_PROMPT     # the SAME prompt
        assert message["model"] == _MODULES.analyzer.PDF_VISION_MODEL
        text = message["messages"][0]["content"][1]["text"]
        assert "CROP" in text and "page 1" in text

    def test_a_page_reading_still_carries_no_region(self, synthetic_pdf):
        """`source_region is None` is what distinguishes a whole-page reading — the
        default must never make a page reading look like a region reading."""
        assert _MODULES.analyzer.PageExtraction(page_number=1).source_region is None

    def test_an_unparseable_region_response_is_recorded_as_a_failure(self, synthetic_pdf):
        client = _StubClient("not json at all")
        out = _MODULES.analyzer.analyze_pdf_regions(
            str(synthetic_pdf), [_MODULES.analyzer.RegionRequest(1, (0.1, 0.1, 0.4, 0.4))],
            model="claude-sonnet-4-6", client=client)
        assert out[0].parse_failed is True
        assert out[0].raw_members == [] and out[0].raw_connections == []
        assert out[0].source_region == (0.1, 0.1, 0.4, 0.4)
        assert out[0].stop_reason == "end_turn"
        assert out[0].raw_response_excerpt == "not json at all"

    def test_it_never_uploads_or_writes_anything(self, synthetic_pdf, monkeypatch):
        def explode(*a, **k):                     # pragma: no cover - must not run
            raise AssertionError("region extraction must not persist anything")
        monkeypatch.setattr(_MODULES.analyzer, "upload_page_image", explode)
        before = set(Path(synthetic_pdf).parent.iterdir())
        _MODULES.analyzer.analyze_pdf_regions(
            str(synthetic_pdf), [_MODULES.analyzer.RegionRequest(1, (0.1, 0.1, 0.4, 0.4))],
            model="claude-sonnet-4-6", client=_StubClient(CONTRACT))
        assert set(Path(synthetic_pdf).parent.iterdir()) == before

    def test_a_region_off_the_page_is_refused_before_any_call(self, synthetic_pdf):
        client = _StubClient(CONTRACT)
        with pytest.raises(ValueError):
            _MODULES.analyzer.analyze_pdf_regions(
                str(synthetic_pdf), [_MODULES.analyzer.RegionRequest(7, (0.1, 0.1, 0.4, 0.4))],
                model="claude-sonnet-4-6", client=client)
        assert client.calls == []                 # refused before the model was asked

    def test_a_malformed_request_is_refused_at_construction(self):
        for region in [(0.5, 0.5, 0.4, 0.6), (0, 0, 1.2, 1)]:
            with pytest.raises(ValueError):
                _MODULES.analyzer.RegionRequest(1, region)
        with pytest.raises(ValueError):
            _MODULES.analyzer.RegionRequest(0, (0.1, 0.1, 0.4, 0.4))

    def test_the_region_path_keeps_the_recorded_payload_shape_for_a_page(self):
        """A page reading's stored payload is unchanged by this feature: the new field is
        absent when it says nothing, exactly as the failure diagnostics are."""
        from app.engineering_data import page_extraction_capture as capture

        page_payload = capture._payload_of(_MODULES.analyzer.PageExtraction(page_number=1))
        assert "source_region" not in page_payload
        region_payload = capture._payload_of(
            _MODULES.analyzer.PageExtraction(page_number=1, source_region=(0.1, 0.2, 0.3, 0.4)))
        assert region_payload["source_region"] == (0.1, 0.2, 0.3, 0.4)


# ======================================================================================
# 6. The field rules — every rule, with the positive control that proves it can pass
# ======================================================================================
PAGE_TEXT = ("150 x 75 x 6 PLATE. 6FWAR 2/M16 45 MITRE 150PFC 100 x 6 SHS "
             "200UB25 250UB26 100 x 75 x 8 6FWAR 15 25 50 75")
PAGE_CAPTIONS = {"3-SD11", "4-SD11", "1-SD12", "2-SD12", "1-SD13", "1-SD16"}


def _conn(**over):
    base = {"detail_reference": "4-SD11", "connects_members": [], "connection_type": "bolted",
            "bolts": [{"quantity": 2, "size": "M16", "grade": None}],
            "plates": [{"type": "plate", "thickness_mm": 6, "width_mm": 75, "depth_mm": 150}],
            "welds": [{"type": "fillet", "size_mm": 6}], "material": None}
    base.update(over)
    return base


def _rules_of(issues):
    return sorted(i.rule for i in issues)


class TestFieldRulesAreReportOnly:
    def test_every_finding_is_a_ValidationIssue(self):
        issues = _MODULES.rules.check_region_extraction(
            [], [_conn(material="6FWAR")], page_text=PAGE_TEXT, page_captions=PAGE_CAPTIONS)
        assert issues and all(isinstance(i, _MODULES.ValidationIssue) for i in issues)

    def test_a_clean_reading_produces_no_findings(self):
        """The positive control: the rules must be able to pass."""
        assert _MODULES.rules.check_region_extraction(
            [], [_conn(detail_reference="3-SD11")],
            page_text=PAGE_TEXT, page_captions=PAGE_CAPTIONS) == []

    def test_nothing_is_mutated(self):
        connections = [_conn(material="6FWAR")]
        before = repr(connections)
        _MODULES.rules.check_region_extraction([], connections,
                                      page_text=PAGE_TEXT, page_captions=PAGE_CAPTIONS)
        assert repr(connections) == before

    def test_the_page_dependent_rules_do_not_fire_without_the_page(self):
        """No evidence supplied is not evidence of a mistake: the rules that need the page
        are skipped rather than guessed at."""
        conn = _conn(detail_reference="1-SD19",
                     plates=[{"type": "base plate", "thickness_mm": 6,
                              "width_mm": 120, "depth_mm": 200}],
                     welds=[{"type": "fillet", "size_mm": 15}])
        assert _MODULES.rules.check_region_extraction([], [conn]) == []

    def test_a_rule_that_needs_no_page_still_fires_without_one(self):
        """The complement of the rule above, so 'skipped' cannot silently become 'never':
        a weld callout in the material field is wrong whatever page it came from."""
        issues = _MODULES.rules.check_region_extraction([], [_conn(material="6FWAR")])
        assert _rules_of(issues) == ["MATERIAL_IS_A_WELD_CALLOUT"]


class TestN2InventedDetailReference:
    def test_a_reference_absent_from_the_pages_captions_is_reported(self):
        """The observed failure: `1-SD19` and `2-SD18` on a sheet whose captions are
        SD10/SD11/SD14/SD15."""
        issues = _MODULES.rules.check_detail_references(
            [_conn(detail_reference="1-SD19")], page_captions={"1-SD14", "2-SD11"})
        assert _rules_of(issues) == ["DETAIL_REFERENCE_NOT_ON_PAGE"]
        assert "1-SD19" in issues[0].message

    @pytest.mark.parametrize("reference", ["3-SD11", "3/SD11", "3 SD11", "3-sd11"])
    def test_every_spelling_of_a_real_reference_is_accepted(self, reference):
        assert _MODULES.rules.check_detail_references(
            [_conn(detail_reference=reference)], page_captions=PAGE_CAPTIONS) == []

    def test_an_absent_reference_is_not_reported(self):
        assert _MODULES.rules.check_detail_references([_conn(detail_reference=None)],
                                             page_captions=PAGE_CAPTIONS) == []


class TestN4WeldCalloutInMaterial:
    def test_a_weld_callout_reported_as_material_is_reported(self):
        issues = _MODULES.rules.check_material_field([_conn(material="6FWAR")], page_text=PAGE_TEXT)
        assert _rules_of(issues) == ["MATERIAL_IS_A_WELD_CALLOUT"]

    def test_a_section_reported_as_material_is_reported(self):
        issues = _MODULES.rules.check_material_field([_conn(material="150 PFC")])
        assert _rules_of(issues) == ["MATERIAL_IS_A_SECTION"]

    def test_a_real_grade_is_accepted(self):
        for grade in ("300PLUS", "AS/NZS 3678-300", "S355"):
            assert _MODULES.rules.check_material_field([_conn(material=grade)]) == []

    def test_a_missing_material_is_accepted(self):
        assert _MODULES.rules.check_material_field([_conn(material=None)]) == []


class TestN5DimensionAsWeldSize:
    def test_a_size_the_pages_callouts_do_not_state_is_reported(self):
        """Observed: callout `6FWAR`, a nearby 15 mm dimension, reported as a 15 mm weld."""
        issues = _MODULES.rules.check_weld_sizes([_conn(welds=[{"type": "fillet", "size_mm": 15}])],
                                        page_text="150 x 75 x 6 PLATE. 6FWAR")
        assert _rules_of(issues) == ["WELD_SIZE_NOT_ON_PAGE"]

    def test_the_stated_size_is_accepted(self):
        assert _MODULES.rules.check_weld_sizes([_conn(welds=[{"type": "fillet", "size_mm": 6}])],
                                      page_text=PAGE_TEXT) == []

    def test_an_implausible_size_is_reported_even_without_the_page(self):
        issues = _MODULES.rules.check_weld_sizes([_conn(welds=[{"type": "fillet", "size_mm": 120}])])
        assert _rules_of(issues) == ["WELD_SIZE_IMPLAUSIBLE"]

    def test_a_non_numeric_size_is_reported(self):
        issues = _MODULES.rules.check_weld_sizes([_conn(welds=[{"type": "fillet", "size_mm": "6"}])])
        assert _rules_of(issues) == ["WELD_SIZE_INVALID"]


#: Each frozen region's own text layer, joined — the page evidence the page-dependent rules
#: read. Traceable to `FIXTURE_EXPECTED_TEXT`, which is `pdftotext -bbox` output verbatim.
REGION_PAGE_TEXT = {name: " ".join(tokens) for name, tokens in FIXTURE_EXPECTED_TEXT.items()}

# ======================================================================================
# The readings the REAL high-resolution experiment produced, transcribed verbatim from
# /tmp/probe/real_region_report.json. Every value here was extracted from a real call on
# the hashed source; nothing is invented for the tests. Each is ARCHITECT_REPRODUCED.
# ======================================================================================

#: 2/SD12's third connection: bolts recorded, NO plate — the omitted component. The sheet
#: states `100 x 75 x 8 6FWAR. 2/M12 TO T CUT FROM 250UB26`.
OBSERVED_2SD12_OMITTED_PLATE = {
    "detail_reference": "2-SD12", "grid_reference": "8/E",
    "connects_members": ["T CUT FROM 250UB26", "100 x 6 SHS"],
    "connection_type": "bolted and welded",
    "bolts": [{"quantity": 2, "size": "M12", "grade": None}],
    "plates": None,
    "welds": [{"type": "fillet", "size_mm": 6}], "material": None,
}
#: The two 2/SD12 connections that DID record their plate — the controls that show the
#: omission is specific to the third rather than to the reading.
OBSERVED_2SD12_COMPLETE = {
    "detail_reference": "2-SD12", "grid_reference": "E",
    "connects_members": ["200UB25", "100 x 6 SHS"],
    "connection_type": "bolted and welded",
    "bolts": [{"quantity": 2, "size": "M16", "grade": None}],
    "plates": [{"type": "cleat plate", "thickness_mm": 6, "width_mm": 75, "depth_mm": 150}],
    "welds": [{"type": "fillet", "size_mm": 6}], "material": None,
}
#: 4/SD11: the weld callout `6FWAR` landed in `material` and the weld list is EMPTY.
OBSERVED_4SD11_WELD_IN_MATERIAL = {
    "detail_reference": "4-SD11", "grid_reference": "B/8",
    "connects_members": ["100 x 6 SHS", "150PFC", "150PFC"],
    "connection_type": "bolted with plate, 45° mitre",
    "bolts": [{"quantity": 2, "size": "M16", "grade": None}],
    "plates": [{"type": "cleat/gusset plate", "thickness_mm": 6,
                "width_mm": 75, "depth_mm": 150}],
    "welds": [], "material": "6FWAR",
}
#: 1/SD14's three connections. The third claims a 6 mm weld; the region's callouts are
#: `FWAR` (no size) and `5FWAR`, and 6 is the PLATE THICKNESS of that same connection —
#: which is the whole point of the N5 regression.
OBSERVED_1SD14_CONNECTIONS = [
    {"detail_reference": "1-SD14", "grid_reference": "J",
     "connects_members": ["150 x 100 x 5 RHS"], "connection_type": "welded cap plate",
     "bolts": None, "plates": [{"type": "cap_plate", "thickness_mm": 4}],
     "welds": [{"type": "fillet", "description": "FWAR"}], "material": None},
    {"detail_reference": "1-SD14", "grid_reference": "J/10",
     "connects_members": ["50 x 4 SHS", "150 x 100 x 5 RHS"], "connection_type": "welded",
     "bolts": None, "plates": None,
     "welds": [{"type": "fillet", "size_mm": 5, "description": "5FWAR"}], "material": None},
    {"detail_reference": "1-SD14", "grid_reference": "10",
     "connects_members": ["150 PFC"], "connection_type": "bolted plate",
     "bolts": [{"quantity": 4, "size": "M16"}],
     "plates": [{"type": "plate", "thickness_mm": 6, "width_mm": 120, "depth_mm": 200}],
     "welds": [{"type": "fillet", "size_mm": 6}], "material": None},
]


class TestN7MissingComponents:
    """A component the page states that the reading did not record — reported, never
    supplied. The observed case: 2/SD12's third connection omitted its plate."""

    def test_a_bolted_connection_with_no_plate_is_reported(self):
        issues = _MODULES.rules.check_missing_components(
            [OBSERVED_2SD12_OMITTED_PLATE], page_text=REGION_PAGE_TEXT["2/SD12"])
        assert _rules_of(issues) == ["MISSING_PLATE_COMPONENT"]
        assert issues[0].status == "REVIEW_REQUIRED" and issues[0].severity == "HIGH"

    def test_the_sibling_connections_that_recorded_their_plate_are_not_reported(self):
        """The control: the omission is specific to the connection that lost its plate,
        not a property of the reading."""
        assert _MODULES.rules.check_missing_components(
            [OBSERVED_2SD12_COMPLETE], page_text=REGION_PAGE_TEXT["2/SD12"]) == []

    def test_the_omission_is_reported_without_inventing_an_association(self):
        """The finding names the KIND and the connection — never a member, and never which
        callout was the missing one; and the reading is handed back untouched."""
        conn = dict(OBSERVED_2SD12_OMITTED_PLATE)
        before = repr(conn)
        issues = _MODULES.rules.check_missing_components(
            [conn], page_text=REGION_PAGE_TEXT["2/SD12"])
        assert len(issues) == 1
        message = issues[0].message
        for member in conn["connects_members"]:
            assert member not in message            # no member association is asserted
        assert "100 x 75 x 8" not in message        # and no callout is named as the plate
        assert "WHICH plate" in message             # it says so rather than guessing
        assert repr(conn) == before                 # nothing added, moved or removed
        assert conn["plates"] is None               # still missing — never filled in

    def test_an_all_welded_connection_is_not_reported(self):
        """The false positive this rule must NOT make: 1/SD14's welded-only connection
        has no bolts, so the absence of a plate is correct, not an omission."""
        welded_only = OBSERVED_1SD14_CONNECTIONS[1]
        assert _MODULES.rules.check_missing_components(
            [welded_only], page_text=REGION_PAGE_TEXT["1/SD14"]) == []

    def test_a_bolted_connection_that_has_its_plate_is_not_reported(self):
        assert _MODULES.rules.check_missing_components(
            [_conn()], page_text=REGION_PAGE_TEXT["1/SD14"]) == []

    def test_a_page_stating_no_plate_reports_nothing(self):
        """No page, no evidence of a missing component — the rule is skipped, not guessed."""
        bolted_no_plate = [{"detail_reference": "X", "bolts": [{"quantity": 2, "size": "M16"}],
                            "plates": None, "welds": None}]
        assert _MODULES.rules.check_missing_components(bolted_no_plate) == []
        assert _MODULES.rules.check_missing_components(
            bolted_no_plate, page_text="150 x 75 x 6 SHS 2/M16") == []

    def test_a_reading_with_no_connections_reports_nothing(self):
        assert _MODULES.rules.check_missing_components(
            [], page_text=REGION_PAGE_TEXT["2/SD12"]) == []

    def test_a_connection_with_no_bolts_and_no_plate_is_not_reported(self):
        """Bolts are the evidence that a plate is expected. Without them, none is."""
        assert _MODULES.rules.check_missing_components(
            [{"detail_reference": "X", "bolts": None, "plates": None,
              "welds": [{"type": "fillet", "size_mm": 5}]}],
            page_text=REGION_PAGE_TEXT["1/SD14"]) == []


class TestN8ObservedWeldInMaterialConflict:
    """The 4/SD11 conflict, end to end: `6FWAR` is in `material` AND the weld list is
    empty. Both sides are reported, and the value is NOT moved between fields."""

    def test_both_sides_of_the_conflict_are_reported(self):
        """Asserted through the two rules that carry each side, so the claim is about the
        conflict itself rather than about everything else the reading also trips (it does
        also carry a section in `connects_members` and an unstated plate type, and both of
        those are reported too — see the exact-set assertion below)."""
        conn = OBSERVED_4SD11_WELD_IN_MATERIAL
        text = REGION_PAGE_TEXT["4/SD11"]
        assert _rules_of(_MODULES.rules.check_material_field([conn], page_text=text)) == \
            ["MATERIAL_IS_A_WELD_CALLOUT"]
        assert _rules_of(_MODULES.rules.check_missing_components([conn], page_text=text)) == \
            ["MISSING_WELD_COMPONENT"]
        # and the aggregate reports both, beside the other real findings for this reading
        assert set(_rules_of(_MODULES.rules.check_region_extraction(
            [], [conn], page_text=text))) == {
                "MATERIAL_IS_A_WELD_CALLOUT", "MISSING_WELD_COMPONENT",
                "PLATE_TYPE_NOT_ON_PAGE", "SECTION_USED_AS_MEMBER_MARK"}

    def test_the_value_is_not_moved_between_fields(self):
        conn = dict(OBSERVED_4SD11_WELD_IN_MATERIAL)
        conn["welds"] = []
        before = repr(conn)
        _MODULES.rules.check_region_extraction([], [conn],
                                               page_text=REGION_PAGE_TEXT["4/SD11"])
        assert repr(conn) == before
        assert conn["material"] == "6FWAR"      # still in material — not relocated
        assert conn["welds"] == []              # and the weld list is still empty

    def test_a_reading_that_did_record_its_weld_is_not_reported(self):
        """The control: the same page, a reading that kept the callout where it belongs.
        Neither side of the conflict fires — the plate type and the member-list problems
        are separate findings and are not part of this claim."""
        kept = dict(OBSERVED_4SD11_WELD_IN_MATERIAL,
                    welds=[{"type": "fillet", "size_mm": 6}], material=None)
        text = REGION_PAGE_TEXT["4/SD11"]
        assert _MODULES.rules.check_material_field([kept], page_text=text) == []
        assert _MODULES.rules.check_missing_components([kept], page_text=text) == []

    def test_the_weld_question_is_asked_of_the_reading_not_of_one_connection(self):
        """Documented granularity: a weld callout carries no address, so a reading that
        recorded A weld is not reported even if another connection has none."""
        other = dict(OBSERVED_4SD11_WELD_IN_MATERIAL, detail_reference="4-SD11b",
                     welds=[])
        with_weld = dict(OBSERVED_4SD11_WELD_IN_MATERIAL,
                         welds=[{"type": "fillet", "size_mm": 6}], material=None)
        issues = _MODULES.rules.check_missing_components(
            [with_weld, other], page_text=REGION_PAGE_TEXT["4/SD11"])
        assert [i.rule for i in issues] == []


class TestN9ObservedWeldSizeRegression:
    """1/SD14: the sheet states `5FWAR`, not a 6 mm weld — and 6 is that connection's own
    PLATE THICKNESS, which must never be read as a weld size."""

    def test_the_six_millimetre_weld_is_reported_and_five_is_not(self):
        issues = _MODULES.rules.check_weld_sizes(
            OBSERVED_1SD14_CONNECTIONS, page_text=REGION_PAGE_TEXT["1/SD14"])
        assert [i.rule for i in issues] == ["WELD_SIZE_NOT_ON_PAGE"]
        assert "6" in issues[0].message and "5" in issues[0].message

    def test_the_plate_thickness_is_not_used_to_infer_a_weld_size(self):
        """A 6 mm plate beside a weld does not make the weld 6 mm. The plate is unchanged
        and the weld size is still reported as unsupported."""
        conn = next(c for c in OBSERVED_1SD14_CONNECTIONS
                    if c["plates"] and c["plates"][0].get("thickness_mm") == 6)
        before = repr(conn)
        issues = _MODULES.rules.check_region_extraction(
            [], [conn], page_text=REGION_PAGE_TEXT["1/SD14"])
        assert "WELD_SIZE_NOT_ON_PAGE" in _rules_of(issues)
        assert repr(conn) == before
        assert conn["plates"][0]["thickness_mm"] == 6     # the plate keeps its thickness
        assert [w["size_mm"] for w in conn["welds"]] == [6]   # and the weld keeps its claim

    def test_the_correct_one_sd14_reading_is_clean_on_components(self):
        """1/SD14 recorded both its plates and its welds, so no MISSING_* finding fires
        even though the page states plates and welds."""
        issues = _MODULES.rules.check_missing_components(
            OBSERVED_1SD14_CONNECTIONS, page_text=REGION_PAGE_TEXT["1/SD14"])
        assert [i.rule for i in issues] == []


class TestTheFourDistinctionsHold:
    """A text-backed dimension, an unsupported classification, a missing component and an
    ambiguous association are four different findings — never one, and never merged."""

    def test_a_text_backed_plate_dimension_produces_no_finding(self):
        """The values the sheet states (200 x 120 x 6) are clean: no dimension finding and,
        because the connection also records its weld, no missing-component finding either."""
        conn = {"detail_reference": "1-SD14", "bolts": None,
                "welds": [{"type": "fillet", "size_mm": 5}],
                "plates": [{"type": None, "thickness_mm": 6, "width_mm": 120,
                            "depth_mm": 200}]}
        assert _MODULES.rules.check_plate_dimensions([conn]) == []
        assert _MODULES.rules.check_missing_components(
            [conn], page_text=REGION_PAGE_TEXT["1/SD14"]) == []

    def test_an_unsupported_classification_is_a_finding_about_the_LABEL_only(self):
        conn = {"detail_reference": "1-SD14", "bolts": None,
                "plates": [{"type": "base plate", "thickness_mm": 6, "width_mm": 120,
                            "depth_mm": 200}]}
        issues = _MODULES.rules.check_plate_types(
            [conn], page_text=REGION_PAGE_TEXT["1/SD14"])
        assert _rules_of(issues) == ["PLATE_TYPE_NOT_ON_PAGE"]
        assert _MODULES.rules.check_plate_dimensions([conn]) == []   # the values are clean

    def test_a_missing_component_is_a_finding_about_ABSENCE_not_about_a_value(self):
        conn = OBSERVED_2SD12_OMITTED_PLATE
        text = REGION_PAGE_TEXT["2/SD12"]
        assert _rules_of(_MODULES.rules.check_missing_components(
            [conn], page_text=text)) == ["MISSING_PLATE_COMPONENT"]
        # The exact set for this reading: the missing plate, plus the member-list problem
        # the sheet's own lack of marks causes — and NOT a dimension, type or reference
        # complaint, because there is no plate here to have a bad dimension or label.
        assert set(_rules_of(_MODULES.rules.check_region_extraction(
            [], [conn], page_text=text))) == {
                "MISSING_PLATE_COMPONENT", "SECTION_USED_AS_MEMBER_MARK"}
        assert _MODULES.rules.check_plate_dimensions([conn]) == []
        assert _MODULES.rules.check_plate_types([conn], page_text=text) == []

    def test_an_ambiguous_association_is_reported_as_an_association_problem_only(self):
        """Sections in `connects_members` are reported as the wrong KIND of string. No rule
        asserts which member a callout belongs to, and none invents a mark."""
        conn = dict(OBSERVED_4SD11_WELD_IN_MATERIAL)
        before = repr(conn)
        issues = _MODULES.rules.check_section_used_as_mark([], [conn])
        assert _rules_of(issues) == ["SECTION_USED_AS_MEMBER_MARK"] * 3
        for issue in issues:
            assert "never a member mark" in issue.message
            assert issue.entity_type == "connection"     # never a member
        # The reading is handed back exactly as it came in: no mark is proposed for any of
        # the three section strings, and nothing is rewritten to look like one.
        assert repr(conn) == before


class TestN6SectionDesignationAsMemberMark:
    def test_a_section_in_a_member_mark_is_reported(self):
        issues = _MODULES.rules.check_section_used_as_mark([{"mark": "150 x 100 x 5 RHS"}], [])
        assert _rules_of(issues) == ["SECTION_USED_AS_MARK"]

    def test_a_section_among_connects_members_is_reported(self):
        """The observed failure: `connects_members: ["150PFC", "100 x 6 SHS"]`."""
        issues = _MODULES.rules.check_section_used_as_mark(
            [], [_conn(connects_members=["150PFC", "100 x 6 SHS"])])
        assert _rules_of(issues) == ["SECTION_USED_AS_MEMBER_MARK"] * 2

    def test_a_real_mark_is_accepted(self):
        assert _MODULES.rules.check_section_used_as_mark([{"mark": "RB5"}, {"mark": "L1"}],
                                                [_conn(connects_members=["RB5", "L1"])]) == []

    def test_no_mark_is_inferred_from_a_section(self):
        """The rule reports; it never proposes the mark that should have been there."""
        issues = _MODULES.rules.check_section_used_as_mark([{"mark": "310UB40"}], [])
        assert issues and "310UB40" in issues[0].message
        assert not any(hasattr(i, "corrected") or getattr(i, "mark", None) for i in issues)


class TestPlateRules:
    def test_an_incomplete_plate_is_reported(self):
        issues = _MODULES.rules.check_plate_dimensions(
            [_conn(plates=[{"type": "plate", "thickness_mm": 6}])])
        assert _rules_of(issues) == ["PLATE_DIMENSIONS_INCOMPLETE"]
        assert "width_mm" in issues[0].message and "depth_mm" in issues[0].message

    def test_a_plate_with_no_dimensions_at_all_is_reported(self):
        issues = _MODULES.rules.check_plate_dimensions([_conn(plates=[{"type": "plate"}])])
        assert _rules_of(issues) == ["PLATE_DIMENSIONS_INCOMPLETE"]

    def test_a_non_positive_dimension_is_reported(self):
        issues = _MODULES.rules.check_plate_dimensions(
            [_conn(plates=[{"type": "plate", "thickness_mm": 0, "width_mm": 75,
                            "depth_mm": 150}])])
        assert _rules_of(issues) == ["PLATE_DIMENSION_INVALID"]

    def test_complete_dimensions_are_accepted(self):
        assert _MODULES.rules.check_plate_dimensions([_conn()]) == []

    def test_an_unsupported_plate_classification_is_reported(self):
        """The observed failure on 1/SD14 — and note what is NOT reported: the plate's
        dimensions are the sheet's own and are never called invented."""
        conn = _conn(plates=[{"type": "base plate", "thickness_mm": 6,
                              "width_mm": 120, "depth_mm": 200}])
        issues = _MODULES.rules.check_region_extraction(
            [], [conn], page_text=PAGE_TEXT, page_captions=PAGE_CAPTIONS)
        assert _rules_of(issues) == ["PLATE_TYPE_NOT_ON_PAGE"]
        assert _MODULES.rules.check_plate_dimensions([conn]) == []       # dimensions: clean

    def test_a_type_the_page_states_is_accepted(self):
        conn = _conn(plates=[{"type": "base plate", "thickness_mm": 6,
                              "width_mm": 120, "depth_mm": 200}])
        assert _MODULES.rules.check_plate_types(
            [conn], page_text="FIX TO 200 x 120 x 6 BASE PLATE") == []


class TestBoltRules:
    def test_an_unquantified_group_is_reported(self):
        issues = _MODULES.rules.check_bolt_groups([_conn(bolts=[{"quantity": None, "size": "M16"}])])
        assert _rules_of(issues) == ["BOLT_GROUP_UNQUANTIFIED"]

    def test_an_unrecognised_size_is_reported(self):
        issues = _MODULES.rules.check_bolt_groups([_conn(bolts=[{"quantity": 2, "size": "16mm"}])])
        assert _rules_of(issues) == ["BOLT_SIZE_UNRECOGNISED"]

    def test_an_invalid_quantity_is_reported(self):
        for quantity in (0, -1, 2.5, "2", True):
            issues = _MODULES.rules.check_bolt_groups(
                [_conn(bolts=[{"quantity": quantity, "size": "M16"}])])
            assert _rules_of(issues) == ["BOLT_QUANTITY_INVALID"], quantity

    def test_a_quantified_recognised_group_is_accepted(self):
        assert _MODULES.rules.check_bolt_groups([_conn()]) == []


class TestTheCorrectOneSD14Values:
    """The values the SHEET states, asserted as correct — separately from the plate's
    unsupported CLASSIFICATION, which is a different claim about a different field."""

    CONN = {"detail_reference": "1-SD14", "connects_members": [],
            "connection_type": "bolted and welded",
            "bolts": [{"quantity": 4, "size": "M16", "grade": None}],
            "plates": [{"type": "plate", "thickness_mm": 6, "width_mm": 120,
                        "depth_mm": 200}],
            "welds": [{"type": "fillet", "size_mm": 5}], "material": None}
    ONE_SD14_TEXT = ("150 x 100 x 5 RHS 100 x 4 SHS 50 x 4 SHS 4mm CAP PLATE. FWAR "
                     "5FWAR TO 150 x 100 x 5 RHS 4/M16 TO 150 PFC 200 x 120 x 6 PLATE 150 PFC")

    def test_the_plate_and_bolt_values_are_not_reported_as_wrong(self):
        issues = _MODULES.rules.check_region_extraction(
            [], [self.CONN], page_text=self.ONE_SD14_TEXT,
            page_captions={"1-SD14", "2-SD14", "1-SD11", "2-SD11"})
        assert [i.rule for i in issues] == []

    def test_the_dimensions_and_the_bolt_count_are_the_sheets_own(self):
        """A control against a later rule being tightened into calling these invented."""
        assert _MODULES.rules.check_plate_dimensions([self.CONN]) == []
        assert _MODULES.rules.check_bolt_groups([self.CONN]) == []
        assert _MODULES.rules.check_section_used_as_mark([], [self.CONN]) == []

    def test_only_the_classification_is_unsupported_and_it_is_a_separate_case(self):
        classified = dict(self.CONN, plates=[dict(self.CONN["plates"][0],
                                                  type="base plate")])
        issues = _MODULES.rules.check_region_extraction(
            [], [classified], page_text=self.ONE_SD14_TEXT,
            page_captions={"1-SD14", "2-SD14"})
        assert [i.rule for i in issues] == ["PLATE_TYPE_NOT_ON_PAGE"]
        # the values are still clean: the finding is about the label, nothing else
        assert _MODULES.rules.check_plate_dimensions([classified]) == []
        assert _MODULES.rules.check_bolt_groups([classified]) == []


class TestTheWithdrawnGridCaseIsNotARule:
    def test_8_over_B_is_a_valid_grid_label_and_no_rule_touches_it(self):
        """The sheets write `8/B` and `8/E` (grid intersections). Nothing here may treat
        that as a misreading — the withdrawn false positive is pinned out."""
        assert _MODULES.rules.check_region_extraction(
            [], [_conn(detail_reference="3-SD11")],
            page_text=PAGE_TEXT, page_captions=PAGE_CAPTIONS) == []

    def test_no_rule_in_this_module_mentions_grid_or_digit_confusion(self):
        source = Path(_MODULES.rules.__file__).read_text()
        for forbidden in ("grid", "GRID"):
            assert forbidden not in source.replace("GRID 8/B", "").replace("8/E", "")


# ======================================================================================
# 7. The frozen fixture — asserted for internal consistency, always
# ======================================================================================
class TestTheFrozenFixture:
    def test_every_box_is_inside_the_unit_square_and_ordered(self):
        for name, spec in FIXTURE_REGIONS.items():
            x0, y0, x1, y1 = _MODULES.analyzer.validate_region(spec["region"])
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, name

    def test_every_box_contains_its_own_caption(self):
        """The caption sits at its detail's bottom edge, so this is the objective check
        that the box holds the detail rather than a neighbouring one."""
        for name, spec in FIXTURE_REGIONS.items():
            x0, y0, x1, y1 = spec["region"]
            cx, cy = spec["caption_xy"]
            assert x0 <= cx <= x1 and y0 <= cy <= y1, name

    def test_no_box_contains_another_details_caption(self):
        for name, spec in FIXTURE_REGIONS.items():
            x0, y0, x1, y1 = spec["region"]
            for other, other_spec in FIXTURE_REGIONS.items():
                if other == name or other_spec["file"] != spec["file"]:
                    continue
                cx, cy = other_spec["caption_xy"]
                assert not (x0 <= cx <= x1 and y0 <= cy <= y1), (name, other)

    def test_the_evidence_class_never_claims_engineer_verification(self):
        """These are the architect's reproductions of the engineer's details. Nothing in
        this fixture may claim otherwise."""
        for name, spec in FIXTURE_REGIONS.items():
            assert spec["evidence_class"] == "ARCHITECT_REPRODUCED", name
            assert spec["engineer_issued_verified"] is False, name

    def test_the_visual_ground_truth_gaps_are_declared_and_not_asserted(self):
        for name, spec in FIXTURE_REGIONS.items():
            assert "plate_type" in VISUAL_GROUND_TRUTH_REQUIRED[name], name
            assert "callout_to_member_association" in VISUAL_GROUND_TRUTH_REQUIRED[name], name
        # and no expectation anywhere claims one of them
        for claims in FIXTURE_EXPECTED_TEXT.values():
            assert "base plate" not in claims
            assert not any("mark" in c for c in claims)


# ======================================================================================
# 8. Opt-in: the real sheets (skipped unless asked for AND present)
# ======================================================================================
@pytest.mark.skipif(not _FIXTURES_PRESENT,
                    reason=f"the HAMA source PDFs are not present at {FIXTURE_DIR}")
@pytest.mark.skipif(not os.environ.get(_OPT_IN),
                    reason=f"opt in with {_OPT_IN}=1 (reads real drawings; needs a key)")
class TestRealSheetsOptIn:
    def test_the_sources_are_the_hashed_ones(self):
        for name, expected in FIXTURE_SHA256.items():
            digest = hashlib.sha256((FIXTURE_DIR / name).read_bytes()).hexdigest()
            assert digest == expected, name

    def test_each_box_renders_the_text_its_own_region_carries(self):
        """The expected strings come from the sheets' text layer; this proves each box
        still lands on the detail whose text that is, at a size inside the budget."""
        import subprocess
        for name, spec in FIXTURE_REGIONS.items():
            path = FIXTURE_DIR / spec["file"]
            bbox = subprocess.run(["pdftotext", "-bbox", "-q", str(path), "-"],
                                  capture_output=True, text=True).stdout
            page_w = float(PdfReader(str(path)).pages[0].mediabox.width)
            page_h = float(PdfReader(str(path)).pages[0].mediabox.height)
            x0, y0, x1, y1 = spec["region"]
            inside = set()
            for m in re.finditer(
                    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>',
                    bbox):
                wx0, wy0, wx1, wy1 = (float(m.group(1)) / page_w, float(m.group(2)) / page_h,
                                      float(m.group(3)) / page_w, float(m.group(4)) / page_h)
                if x0 <= (wx0 + wx1) / 2 <= x1 and y0 <= (wy0 + wy1) / 2 <= y1:
                    if m.group(5).strip():
                        inside.add(m.group(5))
            missing = [t for t in FIXTURE_EXPECTED_TEXT[name] if t not in inside]
            assert not missing, f"{name}: text layer no longer carries {missing}"

    def test_the_plan_for_each_box_stays_inside_the_budget(self):
        for name, spec in FIXTURE_REGIONS.items():
            box = PdfReader(str(FIXTURE_DIR / spec["file"])).pages[0].mediabox
            plan = _MODULES.analyzer.plan_region_render(box, spec["region"],
                                               model=_MODULES.analyzer.PDF_VISION_MODEL)
            assert plan.visual_tokens <= plan.budget.visual_tokens, name
            assert max(plan.width_px, plan.height_px) <= plan.budget.long_edge_px, name
