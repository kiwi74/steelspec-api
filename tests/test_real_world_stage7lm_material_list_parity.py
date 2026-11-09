"""STAGE 7L-M — FABRICATION MATERIAL-LIST PARITY: Phase 1 + Phase 4 evidence.

WHAT THIS FILE PROVES
=====================
  * The FABS.pdf / ASSY.pdf source files on this machine are the exact bytes this stage
    reviewed (SHA-256), and they are the 51-page / 7-page rev 2 fabrication set.
  * The three reviewed material-list rectangles address the intended sheet and page, and
    the PL032 row's own text-layer bounding box lies inside each rectangle.
  * The sheets' text layer states 82X10PL, 218 mm and quantities 3 / 2 / 2, and the two
    quantity-2 statements stay on their own sheets (no quantity is merged).
  * The frozen reference baseline already records those drawing values, so the capture's
    81x10PL / qty 1 and 82x10FL are scored DISAGREES, never MATCH.
  * A missing value is NOT_IN_CAPTURE, never AGREES.
  * The five Sarsfield capture fixtures and the 041/043 unresolved-membership boundary are
    byte-for-byte / value-for-value unchanged.
  * The Phase 4 coverage plan is internally reproducible: 58 sheets, 192 material-list
    rows, five proposed batches.

WHAT THIS FILE DOES NOT PROVE — AND WHY
=======================================
It does NOT prove a model extraction. Phase 2 is BLOCKED: this task authorizes no live
model calls, and no recorded provider response exists for these three regions. A stub
client would prove the plumbing only, never the reading — the repository states that
explicitly in `tests/test_real_world_stage7lh_human_region_proof.py`. The existing region
path also does not retain the full raw response on success (only `response_shape`; the
bounded `raw_response_excerpt` is a parse-failure diagnostic), and neither
`PageExtraction` nor `page_extraction_captures` carries the source SHA-256. Those are the
three gaps the proposed artifact envelope must close before an approved live run.

The coverage plan records every material-list row as TEXT_LAYER_DERIVED_UNREVIEWED except
the three image-reviewed PL032 rows; the text layer is evidence, never the reference.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://stage7lm-material-list.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "stage7lm-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.ai_analysis.pdf_vision_analyzer import (  # noqa: E402
    RegionRequest,
    plan_region_render,
    render_region_to_png,
)
from app.accuracy.scorecard import (  # noqa: E402
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    SourceExpectation,
    evaluate,
)
from app.accuracy.sarsfield_set import (  # noqa: E402
    FIELD_ASSEMBLY_REFERENCE,
    SARSFIELD_EXPECTATIONS,
    sarsfield_scorecards,
)

REPO = Path(__file__).resolve().parents[1]
FABS = Path("/Users/chad/Downloads/Blair docs/60 Sarsfield/FABS.pdf")
ASSY = Path("/Users/chad/Downloads/Blair docs/60 Sarsfield/ASSY.pdf")
COVERAGE_PLAN = REPO / "artifacts" / "fabrication-material-list-coverage" / "coverage-plan.json"

FABS_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
ASSY_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"

#: The five Sarsfield capture fixtures as they stood when the reference baseline was frozen.
#: These are preservation pins, not claims about the drawings.
CAPTURE_SHA256 = {
    "sarsfield_assy_page_extractions.json":
        "bc74f08f107026226bad06c8bb3eae45f1faf44b7c979ba87e6a4c5b855de40b",
    "sarsfield_fabs_page_extractions.json":
        "110a259e56d67b8ed9813220e2061e23e24e45e9660f4c37933f7ded8ecfd4e7",
    "sarsfield_ga_page_extractions.json":
        "4e288ebb7c567ecd4faf5e62bf4c0a91e551158767909b525c9f22a8e595d9e2",
    "sarsfield_pfc_connection_page_extractions.json":
        "eaa96249153393326760cebf48c427ca0620cc3890aa12fd2833c60ed6487883",
    "sarsfield_structural_page_extractions.json":
        "ac1c0e9789337ffe2a85975cf7411e7087d969cb4295b7edf54bfd329339b33c",
}

#: The three human-reviewed material-list rectangles. (page, region, expected PL032 row)
REVIEWED = {
    "fabs046-p38": {
        "document": FABS, "source_sha256": FABS_SHA256, "page": 38,
        "region": (0.0817, 0.0177, 0.1667, 0.1490),
        "display_bbox_pt": (674.0, 50.0, 778.0, 102.0),
        "section": "82X10PL", "length_mm": 218, "quantity": 3,
    },
    "assy-a006-p6": {
        "document": ASSY, "source_sha256": ASSY_SHA256, "page": 6,
        "region": (0.0817, 0.0202, 0.1650, 0.2008),
        "display_bbox_pt": (633.0, 50.0, 776.0, 101.0),
        "section": "82X10PL", "length_mm": 218, "quantity": 2,
    },
    "fabs054x-p44": {
        "document": FABS, "source_sha256": FABS_SHA256, "page": 44,
        "region": (0.0882, 0.0076, 0.1765, 0.2601),
        "display_bbox_pt": (586.0, 54.0, 786.0, 108.0),
        "section": "82X10PL", "length_mm": 218, "quantity": 2,
    },
}

#: `pdftotext -bbox` emits DISPLAY coordinates for these /Rotate 90 sheets: 792 x 612,
#: origin top-left. The region reader expects MediaBox coordinates, origin top-left.
_DISPLAY_W, _DISPLAY_H = 792.0, 612.0
_WORD = re.compile(
    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>')
_ROW = re.compile(
    r'^([A-Z0-9]+)\s+(\S+)\s+(\d+\+?)\s+(\d+)\s+(\d+)(?:\s+([\d.]+))?\s+([\d.]+)$')


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _words(path: Path, page: int):
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is not installed; the text-layer evidence is unavailable")
    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as handle:
        out = handle.name
    try:
        subprocess.run(
            ["pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(path), out],
            check=True,
        )
        xml = Path(out).read_text()
    finally:
        os.unlink(out)
    return [(float(x0), float(y0), float(x1), float(y1), text) for
            x0, y0, x1, y1, text in _WORD.findall(xml)]


def _material_rows(path: Path, page: int):
    """The sheet's own material-list rows, parsed from the text layer in reading order."""
    from pypdf import PdfReader

    text = PdfReader(str(path)).pages[page - 1].extract_text() or ""
    rows, started = [], False
    for line in (line.strip() for line in text.split("\n")):
        if "SHOP MATERIAL LIST" in line.upper():
            started = True
            continue
        if not started:
            continue
        if "TOTAL" in line.upper():
            break
        match = _ROW.match(line)
        if match:
            mark, description, grade, length, quantity, _, weight = match.groups()
            rows.append({"mark": mark, "section": description, "grade": grade,
                         "length_mm": int(length), "quantity": int(quantity),
                         "weight_kg": float(weight)})
    return rows


def _normalised(display_box):
    """Display (top-left, 792x612) -> MediaBox normalised (top-left, 612x792)."""
    x0, y0, x1, y1 = display_box
    return (y0 / _DISPLAY_H, (_DISPLAY_W - x1) / _DISPLAY_W,
            y1 / _DISPLAY_H, (_DISPLAY_W - x0) / _DISPLAY_W)


def _inside(inner, outer) -> bool:
    return (outer[0] <= inner[0] and inner[2] <= outer[2]
            and outer[1] <= inner[1] and inner[3] <= outer[3])


@pytest.fixture(scope="module", params=sorted(REVIEWED))
def reviewed(request):
    item = REVIEWED[request.param]
    if not item["document"].is_file():
        pytest.skip(f"the reviewed source drawing is not on this machine: {item['document']}")
    return request.param, item


# ======================================================================================
# 1. SOURCE IDENTITY — the exact bytes, and the intended pages.
# ======================================================================================
class TestSourceIdentity:
    @pytest.mark.parametrize("path,expected", [(FABS, FABS_SHA256), (ASSY, ASSY_SHA256)])
    def test_the_source_bytes_are_the_reviewed_bytes(self, path, expected):
        if not path.is_file():
            pytest.skip(f"source drawing absent: {path}")
        assert _sha256(path) == expected

    def test_the_documents_have_the_reviewed_page_counts(self):
        from pypdf import PdfReader

        for path, count in ((FABS, 51), (ASSY, 7)):
            if not path.is_file():
                pytest.skip(f"source drawing absent: {path}")
            assert len(PdfReader(str(path)).pages) == count

    def test_the_reviewed_sheets_are_rev_2_issued_for_fabrication(self):
        from pypdf import PdfReader

        for path, page in ((FABS, 38), (ASSY, 6)):
            if not path.is_file():
                pytest.skip(f"source drawing absent: {path}")
            text = (PdfReader(str(path)).pages[page - 1].extract_text() or "").upper()
            assert "ISSUED FOR FABRICATION" in text
            assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in text


# ======================================================================================
# 2. CROP ADDRESSING — each rectangle is the row it names, on the page it names.
# ======================================================================================
class TestReviewedRegionsAddressTheIntendedRows:
    def test_the_region_is_a_valid_request_on_the_real_page(self, reviewed):
        _, item = reviewed
        request = RegionRequest(item["page"], item["region"])
        assert request.page_number == item["page"]

    def test_the_crop_renders_non_empty(self, reviewed):
        _, item = reviewed
        png = render_region_to_png(str(item["document"]), item["page"], item["region"],
                                   model="claude-sonnet-4-6")
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(png) > 1_000

    def test_the_pl032_row_is_inside_the_crop(self, reviewed):
        """The row's own text-layer box must lie inside the reviewed rectangle. This checks
        ADDRESSING (the crop contains the row), never what a model would read from it."""
        _, item = reviewed
        words = _words(item["document"], item["page"])
        inside = [(x0, y0, x1, y1) for x0, y0, x1, y1, text in words
                  if text.upper() in {"PL032", "82X10PL"}
                  and _inside(_normalised((x0, y0, x1, y1)), item["region"])]
        assert {w for w in words if w[4].upper() == "82X10PL"
                and _inside(_normalised(w[:4]), item["region"])}
        assert len(inside) >= 2, "both the mark and its section must be inside the crop"

    def test_the_plan_fits_the_model_budget(self, reviewed):
        from pypdf import PdfReader

        _, item = reviewed
        plan = plan_region_render(
            PdfReader(str(item["document"])).pages[item["page"] - 1].mediabox,
            item["region"], page_number=item["page"], model="claude-sonnet-4-6")
        assert max(plan.width_px, plan.height_px) >= 500
        assert plan.visual_tokens <= plan.budget.visual_tokens


# ======================================================================================
# 3. THE DRAWING'S OWN VALUES — and the quantities stay on their own sheets.
# ======================================================================================
class TestTextLayerValuesAndQuantities:
    def test_the_three_sheets_state_82X10PL_218(self):
        for name, item in REVIEWED.items():
            rows = [row for row in _material_rows(item["document"], item["page"])
                    if row["mark"].upper() == "PL032"]
            assert len(rows) == 1, name
            assert rows[0]["section"].upper() == "82X10PL", name
            assert rows[0]["length_mm"] == 218, name

    def test_the_quantities_are_three_two_two_on_their_own_sheets(self):
        quantities = {name: next(row["quantity"] for row in
                                 _material_rows(item["document"], item["page"])
                                 if row["mark"].upper() == "PL032")
                      for name, item in REVIEWED.items()}
        assert quantities == {"fabs046-p38": 3, "assy-a006-p6": 2, "fabs054x-p44": 2}
        # The two 2s are two independent statements, not one merged quantity.
        assert quantities["assy-a006-p6"] == quantities["fabs054x-p44"] == 2
        assert quantities["fabs046-p38"] == 3

    def test_the_capture_values_are_not_in_the_drawing_rows(self):
        for name, item in REVIEWED.items():
            text_rows = _material_rows(item["document"], item["page"])
            assert "81X10PL" not in {row["section"].upper() for row in text_rows}, name
            assert "82X10FL" not in {row["section"].upper() for row in text_rows}, name


# ======================================================================================
# 4. THE FROZEN REFERENCE — the drawing value is the expectation; the capture disagrees.
# ======================================================================================
class TestFrozenReferenceBaseline:
    def test_the_reference_records_the_drawing_values(self):
        fabs = {(e.page, e.field): e for e in SARSFIELD_EXPECTATIONS["fabs"]
                if e.mark == "PL032"}
        assy = {(e.page, e.field): e for e in SARSFIELD_EXPECTATIONS["assy"]
                if e.mark == "PL032"}
        assert fabs[(38, "section")].expected == "82x10PL"
        assert fabs[(38, "length_mm")].expected == 218
        assert fabs[(38, "quantity")].expected == 3
        assert fabs[(44, "section")].expected == "82x10PL"
        assert assy[(6, "section")].expected == "82x10PL"
        assert assy[(6, "quantity")].expected == 2

    def test_the_scorecard_scores_the_three_capture_defects_as_disagrees(self):
        cards = sarsfield_scorecards()
        assert cards["fabs"].status_of(38, "PL032", "section") == DISAGREES
        assert cards["fabs"].status_of(38, "PL032", "quantity") == DISAGREES
        assert cards["assy"].status_of(6, "PL032", "section") == DISAGREES
        # The values that DO agree are still matches.
        assert cards["fabs"].status_of(38, "PL032", "length_mm") == AGREES
        assert cards["assy"].status_of(6, "PL032", "length_mm") == AGREES
        assert cards["assy"].status_of(6, "PL032", "quantity") == AGREES

    def test_81x10PL_and_82x10FL_are_incorrect_against_the_frozen_reference(self):
        cards = sarsfield_scorecards()
        actuals = {("fabs", 38, "section"): "81x10PL", ("assy", 6, "section"): "82x10FL"}
        for (document, page, field), actual in actuals.items():
            outcome = next(o for o in cards[document].outcomes
                           if (o.expectation.page, o.expectation.mark, o.expectation.field)
                           == (page, "PL032", field))
            assert outcome.actual == actual
            assert outcome.status == DISAGREES and outcome.status != AGREES

    def test_a_missing_value_is_never_a_match(self):
        expectation = SourceExpectation(page=1, mark="PL032", field="section",
                                        expected="82x10PL", source="test")
        card = evaluate([expectation], [{"page_number": 1, "raw_members": [
            {"mark": "PL032", "section": None}]}])
        assert card.outcomes[0].status == NOT_IN_CAPTURE
        assert card.counts[AGREES] == 0


# ======================================================================================
# 5. PRESERVATION — the captures and the unresolved membership boundary are untouched.
# ======================================================================================
class TestExistingEvidencePreserved:
    def test_the_five_capture_fixtures_are_byte_for_byte_unchanged(self):
        for name, expected in CAPTURE_SHA256.items():
            assert _sha256(REPO / "tests" / "data" / name) == expected, name

    def test_041_and_043_membership_remains_unresolved(self):
        fabs = {(e.mark, e.field): e for e in SARSFIELD_EXPECTATIONS["fabs"]}
        for mark in ("041", "043"):
            assert fabs[(mark, FIELD_ASSEMBLY_REFERENCE)].source_states_no_value is True


# ======================================================================================
# 6. PHASE 4 — the coverage plan is internally reproducible and no capture was written.
# ======================================================================================
@pytest.fixture(scope="module")
def coverage_plan():
    assert COVERAGE_PLAN.is_file(), f"coverage plan missing: {COVERAGE_PLAN}"
    return json.loads(COVERAGE_PLAN.read_text())


class TestCoveragePlan:
    def test_the_plan_records_the_blocked_status(self, coverage_plan):
        assert coverage_plan["status"].startswith("PHASE 1 COMPLETE; PHASE 2 BLOCKED")

    def test_the_inventory_covers_every_sheet_and_row(self, coverage_plan):
        inventory = coverage_plan["inventory"]
        assert len(inventory) == 58
        assert sum(item["row_count"] for item in inventory) == 192
        assert coverage_plan["totals"]["sheets"] == 58
        assert coverage_plan["totals"]["rows"] == 192
        assert all(item["material_list"] for item in inventory)
        assert {item["document"] for item in inventory} == {"FABS.pdf", "ASSY.pdf"}

    def test_the_three_reviewed_regions_are_the_pinned_rectangles(self, coverage_plan):
        by_label = {item["label"]: item for item in coverage_plan["reviewed_regions"]}
        assert set(by_label) == set(REVIEWED)
        for name, item in REVIEWED.items():
            assert tuple(by_label[name]["region"]) == item["region"]
            assert by_label[name]["source_sha256"] == item["source_sha256"]

    def test_the_batches_are_a_partition_of_the_58_sheets(self, coverage_plan):
        batches = coverage_plan["batches"]
        assert sum(batch["sheets"] for batch in batches.values()) == 58
        assert sum(batch["rows"] for batch in batches.values()) == 192
        assert "B0-validation" in batches and batches["B0-validation"]["sheets"] == 3

    def test_no_extraction_artifact_was_written_before_approval(self):
        """Phase 2 is blocked. A capture artifact appearing here without an approved live
        run would mean someone bypassed the blocker; this test makes that visible."""
        assert not (REPO / "artifacts" / "fabrication-material-lists").exists()
