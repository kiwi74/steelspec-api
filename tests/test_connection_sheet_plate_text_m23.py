"""M2.3 (T3.4) — connection sheet plate text is structured, never a Python dict.

Light harness: builds ``PackageConnection`` records and a duck-typed package directly, so
it needs no database, Storage, network or fabrication-side document.
"""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-connections.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-connections-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.design_fabrication_package import (  # noqa: E402
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    PackageConnection,
)
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    PLATE_OUTLINE_NOT_ESTABLISHED,
    build_connection_drawing_model,
    plate_evidence_line,
    render_connection_drawing,
)


def _connection(plates, *, detail="25/S101", bolts=None, citation="S101 rev F p12",
                drawing_number="S101", revision="F"):
    return PackageConnection(
        connection_id="SS-CX-TEST", detail_reference=detail,
        connection_type="bolted", connects_members=(), cited_by_marks=(),
        bolts=tuple(bolts if bolts is not None else (
            {"quantity": 2, "size": "M20", "grade": "8.8/S"},)),
        plates=tuple(plates), welds=(), source_id="design", citation=citation,
        drawing_number=drawing_number, revision=revision, page_number=12,
        assembly_applicability="UNRESOLVED", evidence_classification="FACT",
        package_status="REVIEW_POSSIBLE", part_ids=())


def _package():
    return SimpleNamespace(
        identity=SimpleNamespace(package_id="PKG-M23", project_id="PRJ-M23"),
        members=(), parts=(), schedules=(), part_candidates=(), connections=(),
        assemblies=(), fabrication_ready=False)


def _model(plates, **kwargs):
    return build_connection_drawing_model(
        _package(), _connection(plates, **kwargs), structured_text=True)


def _pdf_text(model, tmp_path):
    path = render_connection_drawing(
        model, tmp_path / "c.pdf", package=_package(),
        issue_date=datetime.date(2026, 11, 21))
    return "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)


PARTIAL = {"type": "end plate", "thickness_mm": 12, "width_mm": 150}
COMPLETE = {"type": "end plate", "thickness_mm": 12, "width_mm": 150, "depth_mm": 300}


# ---- the line itself --------------------------------------------------------------------

def test_line_is_label_value_text_not_a_dict():
    line = plate_evidence_line(1, PARTIAL)
    assert line.startswith("PLATE 1: ")
    assert "{" not in line and "}" not in line and "'" not in line
    assert "TYPE END PLATE" in line
    assert "WIDTH (MM) 150" in line
    assert "THICKNESS (MM) 12" in line


def test_missing_dimension_is_stated_not_filled():
    line = plate_evidence_line(1, PARTIAL)
    assert "LENGTH (MM) NOT ESTABLISHED" in line


@pytest.mark.parametrize("bad", [0, -5, "300", True, float("nan")])
def test_unusable_printed_value_is_not_converted(bad):
    line = plate_evidence_line(1, {**COMPLETE, "depth_mm": bad})
    assert "LENGTH (MM) NOT ESTABLISHED (PRINTED" in line
    assert "IS NOT USABLE)" in line


def test_whole_floats_print_without_decimal_and_fractions_are_kept():
    assert "WIDTH (MM) 150" in plate_evidence_line(1, {**PARTIAL, "width_mm": 150.0})
    assert "WIDTH (MM) 150.5" in plate_evidence_line(1, {**PARTIAL, "width_mm": 150.5})


def test_extra_keys_are_shown_in_sorted_order_and_nested_values_stay_plain():
    line = plate_evidence_line(
        2, {**COMPLETE, "extra": {"note": "chamfer", "n": [1, 2]}, "a_key": None})
    assert line.startswith("PLATE 2: ")
    assert "A_KEY NOT STATED" in line
    assert "EXTRA NOTE chamfer, N 1, 2" in line
    assert line.index("A_KEY") < line.index("EXTRA")
    assert "{" not in line and "[" not in line


def test_missing_type_is_not_invented():
    assert "TYPE NOT STATED" in plate_evidence_line(1, {"thickness_mm": 10})


def test_non_mapping_record_is_reported_unreadable():
    assert plate_evidence_line(3, "junk") == "PLATE 3: RECORD NOT READABLE"


# ---- the model --------------------------------------------------------------------------

def test_incomplete_outline_gives_evidence_view_with_placeholder_first():
    model = _model([PARTIAL])
    assert model.status == DRAWING_STATUS_REVIEW_POSSIBLE
    assert [view.kind for view in model.views] == ["EVIDENCE"]
    note = model.views[0].note
    assert note.startswith(PLATE_OUTLINE_NOT_ESTABLISHED)
    assert "PLATE 1: TYPE END PLATE" in note
    assert "{" not in note
    assert "no complete plate outline" in model.blockers or any(
        "plate outline" in item for item in model.blockers)


def test_complete_outline_has_no_placeholder_and_real_views():
    model = _model([COMPLETE])
    assert [view.kind for view in model.views] == ["PLAN", "FRONT", "SIDE"]
    assert all(PLATE_OUTLINE_NOT_ESTABLISHED not in (view.note or "")
               for view in model.views)


def test_no_plate_no_bolt_evidence_stays_blocked_and_has_no_views():
    model = _model([], bolts=[])
    assert model.status == DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE
    assert model.views == ()


def test_plates_without_fasteners_still_state_capture_gap_only_when_empty():
    model = _model([], bolts=[{"size": "M20", "quantity": 4}])
    assert [view.kind for view in model.views] == ["EVIDENCE"]
    note = model.views[0].note
    assert note.startswith(PLATE_OUTLINE_NOT_ESTABLISHED)
    assert "NO PLATE OR FASTENER GEOMETRY CAPTURED" not in note
    assert "FASTENER: 4 × M20" in note


def test_empty_bolt_record_is_not_shown_as_a_fastener_callout():
    model = _model([], bolts=[{"grade": ""}])
    assert [view.kind for view in model.views] == ["EVIDENCE"]
    note = model.views[0].note
    assert note.startswith(PLATE_OUTLINE_NOT_ESTABLISHED)
    assert "FASTENER:" not in note
    assert "NO PLATE OR FASTENER GEOMETRY CAPTURED" in note


def test_invalid_detail_reference_stays_blocked_even_with_complete_plate():
    model = _model([COMPLETE], detail="NOT A DETAIL")
    assert model.status == DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE
    assert model.views == ()


def test_missing_source_keeps_connection_blocked():
    model = _model([COMPLETE], citation="")
    assert model.status == DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE


# ---- the rendered sheet -----------------------------------------------------------------

def test_rendered_sheet_has_no_python_dict_text(tmp_path):
    text = _pdf_text(_model([PARTIAL]), tmp_path)
    assert "{" not in text and "}" not in text
    assert "'type'" not in text and "thickness_mm" not in text
    assert "DETAIL EVIDENCE" in text
    assert "PLATE 1" in text
    assert PLATE_OUTLINE_NOT_ESTABLISHED.replace("—", "").split()[0] in text
    assert "NOT ESTABLISHED" in text


def test_rendered_sheet_shows_placeholder_and_each_plate(tmp_path):
    text = _pdf_text(_model([PARTIAL, {"type": "stiffener", "thickness_mm": 8}]), tmp_path)
    assert "PLATE OUTLINE NOT ESTABLISHED" in text
    assert "PLATE 1" in text and "PLATE 2" in text
    assert "TYPE STIFFENER" in text


def test_complete_outline_sheet_has_no_placeholder(tmp_path):
    text = _pdf_text(_model([COMPLETE]), tmp_path)
    assert "PLAN VIEW" in text
    assert "PLATE OUTLINE NOT ESTABLISHED" not in text
    assert "{" not in text


def test_blocked_connection_with_no_plate_renders_capture_gap(tmp_path):
    text = _pdf_text(_model([], bolts=[]), tmp_path)
    assert "NO PLATE GEOMETRY CAPTURED" in text
    assert "PLATE OUTLINE NOT ESTABLISHED" in text
    assert "{" not in text


def test_capture_gap_line_is_absent_when_a_plate_was_captured(tmp_path):
    text = _pdf_text(_model([PARTIAL]), tmp_path)
    assert "NO PLATE GEOMETRY CAPTURED" not in text
