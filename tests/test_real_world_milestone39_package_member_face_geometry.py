"""MILESTONE 39 — PACKAGED MEMBER-FACE GEOMETRY CONSISTENCY.

The M38 package check compared the connection and part sheets' FACE/HOLES/CENTRES
text. These fixtures keep that text fully matching while changing the ACTUAL vector
circles in the packaged bytes: missing, moved, duplicated/extra. The reviewed answer is
synthetic; the real Selby CL004 decisions remain untouched.
"""
from __future__ import annotations

import hashlib
import os
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-package-member-face-geometry.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "ea-package-member-face-geometry-placeholder-not-a-credential")

import pytest  # noqa: E402
from reportlab.lib.pagesizes import A3, landscape  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app.cad_engine.drawing_output_verification import (  # noqa: E402
    ARTIFACT_KIND_SINGLE_PART,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_PROVIDE_MEMBER_HOLES,
)
from app.cad_engine.fabrication_package import (  # noqa: E402
    CHECK_FAILED,
    CHECK_PASSED,
    CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE,
    PACKAGE_STATUS_BLOCKED,
    _reviewed_member_face_checks,
    build_fabrication_package,
)
from tests.test_real_world_ea_member_hole_workflow import _prepare  # noqa: E402
from tests.test_real_world_milestone38_package_member_face_deliverables import (  # noqa: E402
    _acceptance as _genuine_acceptance,
    _replace_artifact,
)

PACKAGE_ID = "RP-0001"
MARK = "CL004"
REVIEWED_ANSWER = {
    "member_mark": MARK,
    "hole_count": 2,
    "diameter_mm": 18.0,
    "datum_end": "START",
    "length_mm": 165.0,
    "centres": [[30.0, 45.0], [120.0, 45.0]],
}
EVIDENCE_LINES = (
    "FACE: 90 × 165 × 10 mm",
    "HOLES: 2 × Ø18",
    "CENTRES: (45, 30) | (45, 120)",
    "REVIEW PROVENANCE: HUMAN_SUPPLEMENTED",
    "ASSEMBLY/DETAIL CONSISTENCY: VERIFIED",
)
# The documented connection face-view transform: origin (145, 40), scale 0.5.
CONNECTION_RECT = (145.0, 40.0, 45.0, 82.5)
CONNECTION_CIRCLES = ((167.5, 55.0, 4.5), (167.5, 100.0, 4.5))
# The part sheet's own face outline and the same reviewed pattern in it.
PART_RECT = (50.0, 50.0, 45.0, 82.5)
PART_CIRCLES = ((72.5, 65.0, 4.5), (72.5, 110.0, 4.5))


def _pdf(*, text_lines, circles=(), rectangles=()) -> bytes:
    buffer = BytesIO()
    sheet = canvas.Canvas(buffer, pagesize=landscape(A3))
    for index, line in enumerate(text_lines):
        sheet.drawString(20 * mm, (255 - index * 5) * mm, line)
    for x, y, radius in circles:
        sheet.circle(x * mm, y * mm, radius * mm, stroke=1, fill=0)
    for x, y, width, height in rectangles:
        sheet.rect(x * mm, y * mm, width * mm, height * mm, stroke=1, fill=0)
    sheet.showPage()
    sheet.save()
    return buffer.getvalue()


def _diamond_pdf(*, text_lines, rectangle, centres, radius) -> bytes:
    """Four cubic segments with endpoints on a circle but straight-line controls.

    The endpoints alone look circular; the curve interior is a diamond. This is the
    malformed-PDF control for the parser's interior validation.
    """
    buffer = BytesIO()
    sheet = canvas.Canvas(buffer, pagesize=landscape(A3))
    for index, line in enumerate(text_lines):
        sheet.drawString(20 * mm, (255 - index * 5) * mm, line)
    x, y, width, height = rectangle
    sheet.rect(x * mm, y * mm, width * mm, height * mm, stroke=1, fill=0)
    for centre_x, centre_y in centres:
        points = (
            ((centre_x + radius) * mm, centre_y * mm),
            (centre_x * mm, (centre_y + radius) * mm),
            ((centre_x - radius) * mm, centre_y * mm),
            (centre_x * mm, (centre_y - radius) * mm),
            ((centre_x + radius) * mm, centre_y * mm),
        )
        path = sheet.beginPath()
        path.moveTo(*points[0])
        for (start_x, start_y), (end_x, end_y) in zip(points, points[1:]):
            path.curveTo(start_x, start_y, end_x, end_y, end_x, end_y)
        sheet.drawPath(path, stroke=1, fill=0)
    sheet.showPage()
    sheet.save()
    return buffer.getvalue()


def _connection_diamond_pdf() -> bytes:
    return _diamond_pdf(
        text_lines=("MEMBER FACE — CL004", *EVIDENCE_LINES),
        rectangle=CONNECTION_RECT,
        centres=((167.5, 55.0), (167.5, 100.0)),
        radius=4.5,
    )


def _part_diamond_pdf() -> bytes:
    return _diamond_pdf(
        text_lines=("MARK CL004", *EVIDENCE_LINES),
        rectangle=PART_RECT,
        centres=((72.5, 65.0), (72.5, 110.0)),
        radius=4.5,
    )


def _connection_pdf(circles=CONNECTION_CIRCLES,
                    rectangles=(CONNECTION_RECT,)) -> bytes:
    return _pdf(
        text_lines=("MEMBER FACE — CL004", *EVIDENCE_LINES),
        circles=circles,
        rectangles=rectangles,
    )


def _part_pdf(circles=PART_CIRCLES, rectangles=(PART_RECT,)) -> bytes:
    return _pdf(
        text_lines=("MARK CL004", *EVIDENCE_LINES),
        circles=circles,
        rectangles=rectangles,
    )


def _item(package_id, *, kind, piece_mark, data, recorded_hash=None):
    evaluated = hashlib.sha256(data).hexdigest()
    return SimpleNamespace(
        package_id=package_id,
        artifact_kind=kind,
        piece_mark=piece_mark,
        source_bytes=data,
        artifact_sha256=evaluated,
        recorded_sha256=evaluated if recorded_hash is None else recorded_hash,
    )


def _acceptance(*, applied=True) -> SimpleNamespace:
    decision = SimpleNamespace(
        task_type=TASK_PROVIDE_MEMBER_HOLES,
        applied=applied,
        answer=dict(REVIEWED_ANSWER),
    )
    connection = SimpleNamespace(
        accepted=True,
        package_id=PACKAGE_ID,
        trace=SimpleNamespace(human_decisions=(decision,)),
    )
    return SimpleNamespace(connections=(connection,))


def _check(connection_pdf, part_pdf, *, acceptance=None, **item_changes):
    acceptance = acceptance or _acceptance()
    connection_item = _item(
        PACKAGE_ID, kind=None, piece_mark=None, data=connection_pdf,
        **item_changes.get("connection", {}))
    part_item = _item(
        PACKAGE_ID, kind=ARTIFACT_KIND_SINGLE_PART, piece_mark=MARK,
        data=part_pdf, **item_changes.get("part", {}))
    checks = _reviewed_member_face_checks(
        acceptance, (connection_item, part_item))
    return checks[0]


# ======================================================================================
# 1. Matching geometry and matching evidence passes.
# ======================================================================================
def test_matching_geometry_and_evidence_passes():
    check = _check(_connection_pdf(), _part_pdf())
    assert check.status == CHECK_PASSED
    assert "RP-0001/CL004" in check.detail


# ======================================================================================
# 2. Correct text, but a hole is missing in either artifact.
# ======================================================================================
def test_a_missing_hole_in_the_connection_drawing_fails():
    check = _check(
        _connection_pdf(CONNECTION_CIRCLES[:1]), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "connection drawing: expected 2 hole circle(s), found 1" in check.detail


def test_a_missing_hole_in_the_part_sheet_fails():
    check = _check(
        _connection_pdf(), _part_pdf(PART_CIRCLES[:1]))
    assert check.status == CHECK_FAILED
    assert "part sheet: expected 2 hole circle(s), found 1" in check.detail


# ======================================================================================
# 3. Correct text, but a hole is moved from its reviewed position.
# ======================================================================================
def test_a_moved_hole_in_the_connection_drawing_fails():
    moved = ((CONNECTION_CIRCLES[0][0] + 5.0, CONNECTION_CIRCLES[0][1],
              CONNECTION_CIRCLES[0][2]), CONNECTION_CIRCLES[1])
    check = _check(_connection_pdf(moved), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "connection drawing: hole" in check.detail
    assert "missing or misplaced" in check.detail


def test_a_moved_hole_in_the_part_sheet_fails():
    moved = ((PART_CIRCLES[0][0] + 5.0, PART_CIRCLES[0][1],
              PART_CIRCLES[0][2]), PART_CIRCLES[1])
    check = _check(_connection_pdf(), _part_pdf(moved))
    assert check.status == CHECK_FAILED
    assert "part sheet: hole" in check.detail
    assert "missing or misplaced" in check.detail


# ======================================================================================
# 4. Correct text, but a hole is duplicated or extra.
# ======================================================================================
def test_a_duplicated_hole_in_either_artifact_fails():
    duplicate_connection = (*CONNECTION_CIRCLES, CONNECTION_CIRCLES[0])
    duplicate_part = (*PART_CIRCLES, PART_CIRCLES[0])
    check = _check(
        _connection_pdf(duplicate_connection), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "connection drawing: expected 2 hole circle(s), found 3" in check.detail
    check = _check(
        _connection_pdf(), _part_pdf(duplicate_part))
    assert check.status == CHECK_FAILED
    assert "part sheet: expected 2 hole circle(s), found 3" in check.detail


# ======================================================================================
# 5. The bytes must be the bytes whose hash was accepted.
# ======================================================================================
def test_the_evaluated_bytes_must_match_the_recorded_hash():
    check = _check(
        _connection_pdf(), _part_pdf(),
        part={"recorded_hash": "0" * 64})
    assert check.status == CHECK_FAILED
    assert "do not match the acceptance's recorded artifact hash" in check.detail


# ======================================================================================
# 6. Packages with no applied reviewed member-hole decision are unaffected.
# ======================================================================================
def test_no_applied_reviewed_decision_is_unaffected():
    check = _check(
        _connection_pdf(), _part_pdf(),
        acceptance=_acceptance(applied=False))
    assert check.status == CHECK_PASSED
    assert "no applied reviewed member-face decision" in check.detail

    empty = SimpleNamespace(connections=())
    check = _reviewed_member_face_checks(empty, ())[0]
    assert check.status == CHECK_PASSED
    assert "no applied reviewed member-face decision" in check.detail


# ======================================================================================
# 7. Adversarial: wrong view, ambiguous outlines, unrelated rectangles, tolerance.
# ======================================================================================
def test_matching_circles_without_the_face_outline_fail():
    # Correct text and the expected circles, but no documented face-view outline:
    # the circles are not established as the MEMBER FACE view.
    check = _check(_connection_pdf(rectangles=()), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "documented member-face outline is missing or ambiguous" in check.detail


def test_matching_circles_with_a_face_outline_at_another_position_fail():
    shifted = (CONNECTION_RECT[0] + 20.0, CONNECTION_RECT[1],
               CONNECTION_RECT[2], CONNECTION_RECT[3])
    check = _check(_connection_pdf(rectangles=(shifted,)), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "documented member-face outline is missing or ambiguous" in check.detail


def test_multiple_connection_face_outlines_fail_closed():
    duplicated = (CONNECTION_RECT, CONNECTION_RECT)
    check = _check(_connection_pdf(rectangles=duplicated), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "documented member-face outline is missing or ambiguous" in check.detail


def test_multiple_part_face_outline_candidates_fail_closed():
    check = _check(
        _connection_pdf(),
        _part_pdf(rectangles=(PART_RECT, (10.0, 10.0, 45.0, 82.5))))
    assert check.status == CHECK_FAILED
    assert "face outline cannot be identified uniquely" in check.detail


def test_an_unrelated_rectangle_is_not_accepted_as_the_part_face():
    check = _check(
        _connection_pdf(),
        _part_pdf(rectangles=((10.0, 10.0, 45.0, 82.5),)))
    assert check.status == CHECK_FAILED
    assert "part sheet:" in check.detail
    assert "found 0" in check.detail or "missing or misplaced" in check.detail


def test_dimension_like_extra_circle_inside_the_face_fails():
    extra = (*PART_CIRCLES, (60.0, 60.0, 3.0))
    check = _check(_connection_pdf(), _part_pdf(extra))
    assert check.status == CHECK_FAILED
    assert "part sheet: expected 2 hole circle(s), found 3" in check.detail


def test_non_circular_bezier_paths_are_not_holes():
    # Endpoints on the reviewed circles, but straight-line controls: a diamond, not a
    # circle. The parser must not count it as a hole.
    check = _check(_connection_diamond_pdf(), _part_pdf())
    assert check.status == CHECK_FAILED
    assert "connection drawing: expected 2 hole circle(s), found 0" in check.detail
    check = _check(_connection_pdf(), _part_diamond_pdf())
    assert check.status == CHECK_FAILED
    assert "part sheet: expected 2 hole circle(s), found 0" in check.detail


PT_TO_MM = 25.4 / 72.0


@pytest.mark.parametrize("offset_pt, expected_status", [
    (0.04, CHECK_PASSED),
    (0.06, CHECK_FAILED),
])
def test_circle_tolerance_boundary(offset_pt, expected_status):
    offset = offset_pt * PT_TO_MM
    moved = (
        (CONNECTION_CIRCLES[0][0] + offset, CONNECTION_CIRCLES[0][1],
         CONNECTION_CIRCLES[0][2]),
        CONNECTION_CIRCLES[1],
    )
    check = _check(_connection_pdf(moved), _part_pdf())
    assert check.status == expected_status


# ======================================================================================
# 8. Full package: matching text, moved part geometry, genuine acceptance.
# ======================================================================================
@pytest.fixture(scope="module")
def prepared():
    return _prepare()


def test_a_full_package_with_matching_text_but_moved_part_geometry_blocks(
        prepared, tmp_path):
    workflow, acceptance = _genuine_acceptance(prepared, tmp_path)
    moved = (
        (PART_CIRCLES[0][0] + 5.0, PART_CIRCLES[0][1], PART_CIRCLES[0][2]),
        PART_CIRCLES[1],
    )
    crafted = _pdf(
        text_lines=(
            "STEELSPEC", "FABRICATION DRAWING",
            "MARK", "CL004", "SECTION", "90X10EA",
            "LENGTH", "165 mm", "QTY", "1",
            *EVIDENCE_LINES,
        ),
        circles=moved,
        rectangles=(PART_RECT,),
    )
    crafted_path = tmp_path / "CONN-SELBY-VIEW-AA-CL004-part.pdf"
    crafted_path.write_bytes(crafted)
    acceptance = _replace_artifact(
        acceptance, suffix="CL004-part.pdf", replacement=crafted_path)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_BLOCKED
    issue = next(i for i in package.issues
                 if i.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert "part sheet: hole" in issue.detail
    assert "missing or misplaced" in issue.detail
