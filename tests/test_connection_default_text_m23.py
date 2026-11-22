"""M2.3 — the default connection sheet is exactly what it was before M2.3.

The structured plate and weld text (and the hole block and weld symbols) are opt-in.  These
tests pin the default path, because the project's "existing PDFs are preserved" checks hold
the default connection sheets byte-for-byte.  Light harness, no database or network.
"""
from __future__ import annotations

import dataclasses
import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-default.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-default-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

from app.cad_engine.design_fabrication_package import PackageConnection  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    HOLES_WITHHELD_LINE,
    PLATE_OUTLINE_NOT_ESTABLISHED,
    ConnectionDrawingModel,
    build_connection_drawing_model,
    render_connection_drawing,
)

PARTIAL = {"type": "end plate", "thickness_mm": 12, "width_mm": 150}
WELD = {"type": "fillet", "size_mm": 8}
FASTENER = {"quantity": 2, "size": "M20", "grade": "8.8/S"}


def _connection(plates=(PARTIAL,), welds=(WELD,), bolts=(FASTENER,)):
    return PackageConnection(
        connection_id="SS-CX-TEST", detail_reference="25/S101", connection_type="bolted",
        connects_members=(), cited_by_marks=(), bolts=tuple(bolts), plates=tuple(plates),
        welds=tuple(welds), source_id="design", citation="S101 rev F p12",
        drawing_number="S101", revision="F", page_number=12,
        assembly_applicability="UNRESOLVED", evidence_classification="FACT",
        package_status="REVIEW_POSSIBLE", part_ids=())


def _package():
    return SimpleNamespace(
        identity=SimpleNamespace(package_id="PKG-M23", project_id="PRJ-M23"),
        members=(), parts=(), schedules=(), part_candidates=(), connections=(),
        assemblies=(), fabrication_ready=False)


def _model(*, structured=None, **kwargs):
    extra = {} if structured is None else {"structured_text": structured}
    return build_connection_drawing_model(_package(), _connection(**kwargs), **extra)


def _pdf(model, path, **kwargs):
    render_connection_drawing(model, path, package=_package(),
                              issue_date=datetime.date(2026, 11, 23), **kwargs)
    return path


def _text(path):
    return " ".join(
        "\n".join(page.extract_text() for page in PdfReader(str(path)).pages).split())


# ---- the model ---------------------------------------------------------------------------

def test_default_model_is_not_structured_and_leaves_it_out_of_the_mapping():
    model = _model()
    assert model.structured_text is False
    assert "structured_text" not in model.as_mapping()
    assert _model(structured=True).as_mapping() == dataclasses.replace(
        _model(structured=True), structured_text=False).as_mapping()


def test_default_evidence_note_is_the_long_standing_raw_text():
    note = _model().views[0].note
    assert note.startswith("PLATE 1: {")
    assert PLATE_OUTLINE_NOT_ESTABLISHED not in note


def test_default_evidence_note_with_no_plates_is_the_long_standing_gap_text():
    model = _model(plates=(), bolts=())
    assert model.views[0].note == "NO PLATE OR FASTENER GEOMETRY CAPTURED"
    assert _model(plates=(), bolts=(), structured=True).views[0].note == (
        PLATE_OUTLINE_NOT_ESTABLISHED + " | NO PLATE OR FASTENER GEOMETRY CAPTURED")


def test_default_note_with_a_fastener_but_no_plate_lists_only_the_fastener():
    note = _model(plates=()).views[0].note
    assert note.startswith("FASTENER:") and "PLATE" not in note


def test_default_weld_callout_is_the_long_standing_joined_text():
    texts = [c.text for c in _model().callouts if c.kind == "WELD"]
    assert texts == ["fillet 8"]


def test_default_weld_callout_prefers_the_printed_reading():
    model = _model(welds=({"verbatim": "6 FWAR", "type": "fillet", "size_mm": 6},))
    assert [c.text for c in model.callouts if c.kind == "WELD"] == ["6 FWAR"]


def test_the_flag_changes_text_only():
    plain, structured = _model(), _model(structured=True)
    keep = ("dimensions", "status", "can_render", "blockers", "category",
            "applicability_status", "plates", "bolts", "welds", "part_ids")
    for name in keep:
        assert getattr(plain, name) == getattr(structured, name), name
    assert [c.kind for c in plain.callouts] == [c.kind for c in structured.callouts]
    assert plain.views[0].kind == structured.views[0].kind
    assert plain.views[0].note != structured.views[0].note


# ---- the rendered sheet ------------------------------------------------------------------

def test_default_sheet_shows_the_raw_plate_record(tmp_path):
    text = _text(_pdf(_model(), tmp_path / "d.pdf"))
    assert "PLATE 1: {'type': 'end plate'" in text
    assert PLATE_OUTLINE_NOT_ESTABLISHED not in text


def test_default_sheet_keeps_the_withheld_holes_line(tmp_path):
    text = _text(_pdf(_model(welds=(), bolts=()), tmp_path / "h.pdf"))
    assert HOLES_WITHHELD_LINE in text


def test_default_sheet_is_unchanged_by_passing_the_other_options_as_off(tmp_path):
    model = _model()
    plain = _pdf(model, tmp_path / "a.pdf").read_bytes()
    off = _pdf(model, tmp_path / "b.pdf", weld_symbols=False, hole_rows=None).read_bytes()
    assert _text(tmp_path / "a.pdf") == _text(tmp_path / "b.pdf")
    assert len(plain) == len(off)


def test_default_sheet_with_no_plates_says_no_plate_geometry(tmp_path):
    text = _text(_pdf(_model(plates=()), tmp_path / "e.pdf"))
    assert "NO PLATE GEOMETRY CAPTURED" in text
    assert PLATE_OUTLINE_NOT_ESTABLISHED not in text


def test_structured_sheet_differs_from_default_only_when_asked(tmp_path):
    default = _text(_pdf(_model(), tmp_path / "f.pdf"))
    structured = _text(_pdf(_model(structured=True), tmp_path / "g.pdf"))
    assert default != structured
    assert PLATE_OUTLINE_NOT_ESTABLISHED in structured and "PLATE 1: {" not in structured


def test_a_directly_built_model_is_not_structured_by_default():
    field = ConnectionDrawingModel.__dataclass_fields__["structured_text"]
    assert field.default is False
