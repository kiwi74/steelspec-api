"""Part-sheet pilot: shared layout, truthfulness fields and representative golden image."""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine import detailer_practice as dp
from app.cad_engine.drawing_production_engine import build_part_drawing_model
from app.cad_engine.shop_part_sheet import render_shop_part_sheet
from tests.test_real_world_m8_package_model_integration import _build_real

DATE = datetime.date(2026, 11, 13)
PACKAGE_ID = "SS-38958-DRAFT"
PROJECT_ID = "38958 60 Sarsfield Street"
GENERAL_NOTES = [("ALL STEELWORK HOT DIP GALVANISED", "S001 general note 3")]
GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "data" / "golden" / "part_sheet.png"


def _model():
    package = _build_real()
    base = next(p for p in package.parts if p.part_id == "SS-PT-0014")
    part = dataclasses.replace(
        base, outline_length_mm=350, outline_width_mm=250, outline_thickness_mm=10,
        hole_count=4, hole_diameter_mm=None,
        hole_centres_mm=[[170, 40], [320, 40], [170, 210], [320, 210]],
        bolt_quantity=4, bolt_size="M16", bolt_grade="8.8", gate_c={"allowed": True},
        conflicted_fields=("bolt_grade",), field_status={"bolt_grade": "CONFLICTED"},
        conflict_statements={"bolt_grade": "anchor grade not printed on detail 41/S101"})
    return build_part_drawing_model(package, part, practice=dp.PILOT_PROFILE)


def _render(tmp_path: Path) -> Path:
    out = tmp_path / "part-sheet.pdf"
    render_shop_part_sheet(_model(), out, package_id=PACKAGE_ID, project_id=PROJECT_ID,
                           issue_date=DATE, general_notes=GENERAL_NOTES)
    return out


def _text(path: Path) -> str:
    return " ".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def test_part_sheet_has_title_block_tables_and_truthful_status(tmp_path):
    text = _text(_render(tmp_path))
    for value in ("PART SHOP DRAWING", "PROJECT", "DRAWING NO.", "SS-DWG-P-E3B0A5CB",
                  "REV", "DATE", "PACKAGE", "SS-38958-DRAFT", "SCALE", "1:2", "UNITS",
                  "mm", "SHEET", "1 OF 1", "TITLE", "DRAWN", "STEELSPEC", "CHECKED",
                  "NOT CHECKED", "APPROVAL", "NOT APPROVED", "STATUS",
                  "NOT FOR FABRICATION", "TABLE C — PART DATA", "TABLE D — HOLES",
                  "TABLE A — ASSUMPTIONS", "TABLE B — OPEN ITEMS", "HOLES", "DERIVED",
                  "CONFLICTED", "ASSUMED R1", "NOT ESTABLISHED", "GENERAL NOTES",
                  "REVISIONS", "GENERATED FIRST ISSUE", "S001 general note 3"):
        assert value in text, value


def test_part_sheet_preserves_the_legacy_drawing_number(tmp_path):
    model = _model()
    text = _text(_render(tmp_path))
    assert model.drawing_number in text
    assert "SS-PLT" not in text


def test_part_sheet_does_not_print_raw_python_containers(tmp_path):
    text = _text(_render(tmp_path))
    assert "{'type'" not in text
    assert "None}" not in text


def test_part_sheet_matches_the_representative_golden(tmp_path):
    try:
        from pdf2image import convert_from_path
        from PIL import Image, ImageChops, ImageStat
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"pdf2image/Pillow unavailable: {exc}")

    pdf = _render(tmp_path)
    try:
        pages = convert_from_path(str(pdf), dpi=100, first_page=1, last_page=1)
    except Exception as exc:  # pragma: no cover - poppler guard
        pytest.skip(f"poppler/pdf2image unavailable: {exc}")
    image = pages[0].convert("RGB")
    if os.environ.get("UPDATE_DRAWING_GOLDEN") == "1":
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        image.save(GOLDEN)
        (GOLDEN.parent / "part_sheet.json").write_text(json.dumps({
            "sheet": "part",
            "package_id": PACKAGE_ID,
            "project_id": PROJECT_ID,
            "date": DATE.isoformat(),
            "dpi": 100,
            "source": "tests/test_shop_part_sheet_layout.py::_model",
        }, indent=1) + "\n")
    assert GOLDEN.exists(), ("golden missing: run with UPDATE_DRAWING_GOLDEN=1 and review the "
                             "rendered part sheet before accepting it")
    golden = Image.open(GOLDEN).convert("RGB")
    assert image.size == golden.size
    diff = ImageChops.difference(image, golden)
    mean = ImageStat.Stat(diff).mean
    assert max(mean) <= 1.0, f"part-sheet golden differs (mean channel difference {mean}); review before updating"
