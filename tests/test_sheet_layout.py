"""Shared A3 sheet foundation: reserved zones, title block, status, revision and notes."""
from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.cad_engine.shop_part_sheet import _Canvas
from app.drawing_generator.sheet_layout import (
    MASTHEAD_LEFT_X_MM,
    MASTHEAD_RIGHT_LIMIT_MM,
    MASTHEAD_RIGHT_X_MM,
    SheetMetadata,
    draw_notes_area,
    draw_sheet_frame,
)

MM = 72.0 / 25.4


def _overlap(a, b) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return min(ax1, bx1) > max(ax0, bx0) and min(ay1, by1) > max(ay0, by0)


def _text(path: Path) -> str:
    return " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _metadata(**overrides) -> SheetMetadata:
    values = dict(
        project_name="38958 60 Sarsfield Street",
        package_id="SS-38958-DRAFT",
        drawing_number="SS-DWG-P-TEST",
        drawing_title="PART SS-PT-0014 — 10 PL 350 x 250",
        revision="A",
        date="2026-11-13",
        scale="1:2",
        units="mm",
        status="NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE",
    )
    values.update(overrides)
    return SheetMetadata(**values)


LONG_PROJECT = ("38958 60 Sarsfield Street — Herne Bay — Private Residential — Structural "
                "Steel Package — Stage 2 — Revision A Tender Issue")
LONG_TITLE = ("PART SS-PT-0014 — 10 PL 350 x 250 — END PLATE AND WELDED CLEAT ASSEMBLY "
              "WITH STIFFENERS AND HOLES")
LONG_PACKAGE = "SS-38958-DRAFT-PRODUCTION-PACKAGE-REV-A-2026-11-13"
LONG_APPROVAL = ("NOT APPROVED — ENGINEER APPROVAL REQUIRED — REVIEWED BY STEELSPEC ONLY — "
                 "CONFIRM AT ENGINEER APPROVAL")
LONG_STATUS = ("NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE — OPEN ITEMS "
               "REMAIN — CONFIRM BEFORE FABRICATION")


def test_reserved_zones_do_not_overlap(tmp_path):
    cv = _Canvas(tmp_path / "frame.pdf")
    zones = draw_sheet_frame(cv, _metadata())
    cv.save()
    boxes = {
        "drawing": zones.drawing,
        "tables": zones.tables,
        "notes": zones.notes,
        "title_block": zones.title_block,
        "revision": zones.revision,
    }
    names = list(boxes)
    for index, name in enumerate(names):
        for other in names[index + 1:]:
            assert not _overlap(boxes[name], boxes[other]), (name, other, boxes[name], boxes[other])


def test_title_block_has_project_drawing_revision_scale_status_and_admin_fields(tmp_path):
    out = tmp_path / "frame.pdf"
    cv = _Canvas(out)
    draw_sheet_frame(cv, _metadata())
    cv.save()
    text = _text(out)
    for field in ("PROJECT", "DRAWING NO.", "REV", "DATE", "PACKAGE", "SCALE", "UNITS",
                  "SHEET", "TITLE", "DRAWN", "CHECKED", "APPROVAL", "STATUS",
                  "STEELSPEC — PART SHOP DRAWING", "1 OF 1"):
        assert field in text, field
    for value in ("38958 60 Sarsfield Street", "SS-DWG-P-TEST", "SS-38958-DRAFT", "1:2",
                  "mm", "PART SS-PT-0014", "NOT CHECKED", "NOT APPROVED"):
        assert value in text, value
    assert "NOT FOR FABRICATION" in text
    assert "REVISIONS" in text and "GENERATED FIRST ISSUE" in text


def test_approval_is_a_status_not_an_invented_person():
    metadata = _metadata()
    assert "NOT APPROVED" in metadata.approval
    assert "ENGINEER APPROVAL REQUIRED" in metadata.approval
    assert not hasattr(metadata, "approved_by")


class _Recorder:
    def __init__(self):
        #: (x_mm, y_mm, value, size_pt, bold)
        self.texts: list[tuple[float, float, str, float, bool]] = []

    def text(self, x, y, value, *, size=7.0, bold=False, color=None):
        self.texts.append((float(x), float(y), str(value), float(size), bool(bold)))

    def line(self, *args, **kwargs):
        pass

    def rect(self, *args, **kwargs):
        pass


def _normalise(value: str) -> str:
    return " ".join(value.split())


def _joined(recorder: _Recorder) -> str:
    return _normalise(" ".join(text for _, _, text, _, _ in recorder.texts))


def test_long_title_block_values_wrap_without_losing_identifiers():
    metadata = _metadata(
        project_name=LONG_PROJECT,
        drawing_number="SS-DWG-P-E3B0A5CB-REV-A-EXTENDED-IDENTIFIER",
        package_id=LONG_PACKAGE,
        drawing_title=LONG_TITLE,
        approval=LONG_APPROVAL,
        status=LONG_STATUS,
    )
    recorder = _Recorder()
    zones = draw_sheet_frame(recorder, metadata)
    joined = _joined(recorder)
    for value in (metadata.project_name, metadata.drawing_number, metadata.package_id,
                  metadata.drawing_title, metadata.approval, metadata.status):
        assert _normalise(value) in joined, value
    assert "…" not in joined
    assert zones.title_block[3] <= 130.0
    assert zones.title_block[3] < zones.tables[1] <= 258.0


@pytest.mark.parametrize("field,value", [
    ("project_name", LONG_PROJECT),
    ("drawing_title", LONG_TITLE),
    ("package_id", LONG_PACKAGE),
    ("approval", LONG_APPROVAL),
    ("status", LONG_STATUS),
])
def test_each_long_title_block_field_is_kept_in_full(field, value):
    metadata = _metadata(**{field: value})
    recorder = _Recorder()
    draw_sheet_frame(recorder, metadata)
    joined = _joined(recorder)
    assert _normalise(value) in joined, field
    assert "…" not in joined, field
    # Field labels remain, so a wrapped value cannot be mistaken for another field.
    for label in ("PROJECT", "DRAWING NO.", "PACKAGE", "TITLE", "APPROVAL", "STATUS"):
        assert label in joined, label


def test_masthead_blocks_never_overlap_and_stay_on_the_sheet():
    metadata = _metadata(
        project_name=LONG_PROJECT,
        drawing_number="SS-DWG-P-E3B0A5CB-REV-A-EXTENDED-IDENTIFIER-FOR-A-VERY-LONG-SHEET",
        drawing_title=LONG_TITLE,
        package_id=LONG_PACKAGE,
        approval=LONG_APPROVAL,
        status=LONG_STATUS,
    )
    recorder = _Recorder()
    zones = draw_sheet_frame(recorder, metadata)
    masthead = [(x, y, value, size, bold) for x, y, value, size, bold in recorder.texts
                if y >= 258.0]
    assert masthead, "expected masthead text"
    for x, y, value, size, bold in masthead:
        width = stringWidth(value, "Helvetica-Bold" if bold else "Helvetica", size) / MM
        if x < MASTHEAD_RIGHT_X_MM:
            assert x >= MASTHEAD_LEFT_X_MM - 0.01, (value, x)
            assert x + width <= 292.0 + 0.01, (value, x, width)
        else:
            assert x + width <= MASTHEAD_RIGHT_LIMIT_MM + 0.01, (value, x, width)
        assert y >= 258.0, (value, y)
    assert zones.masthead_bottom >= 258.0
    assert all(size >= 5.2 for _, _, _, size, _ in recorder.texts)


def test_status_and_approval_remain_at_a_readable_size():
    metadata = _metadata(status=LONG_STATUS, approval=LONG_APPROVAL)
    recorder = _Recorder()
    draw_sheet_frame(recorder, metadata)
    values = {value: size for _, _, value, size, _ in recorder.texts}
    status_fragments = [value for value in values if "NOT FOR FABRICATION" in value]
    approval_fragments = [value for value in values if "NOT APPROVED" in value]
    assert status_fragments and approval_fragments
    assert min(values[value] for value in status_fragments) >= 5.8
    assert min(values[value] for value in approval_fragments) >= 5.8


def test_an_extremely_long_value_truncates_visibly_not_silently():
    metadata = _metadata(project_name="AN EXTREMELY LONG PROJECT NAME " * 40)
    recorder = _Recorder()
    draw_sheet_frame(recorder, metadata)
    joined = _joined(recorder)
    assert "…" in joined
    assert "PROJECT" in joined and "STATUS" in joined and "APPROVAL" in joined


def test_notes_stay_inside_the_reserved_area_and_truncate_visibly():
    class Recorder:
        def __init__(self):
            self.texts = []

        def text(self, x, y, value, **kwargs):
            self.texts.append((x, y, str(value)))

        def line(self, *args, **kwargs):
            pass

    recorder = Recorder()
    box = (0.0, 0.0, 100.0, 40.0)
    notes = ["a long note " * 200]
    draw_notes_area(recorder, notes, box)
    assert any("NOTES TRUNCATED" in value for _, _, value in recorder.texts)
    assert all(y >= box[1] for _, y, _ in recorder.texts)
    assert all(x >= box[0] and x <= box[2] for x, _, _ in recorder.texts)
