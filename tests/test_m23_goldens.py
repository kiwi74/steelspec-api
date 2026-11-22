"""M2.3 golden images: the new structured connection-sheet text and schedule pages.

Every input is synthetic (no real job holds hole details or weld length/side/location yet), so
each golden is labelled SYNTHETIC in its sidecar.  A golden is reviewed by eye before it is
accepted: run with UPDATE_DRAWING_GOLDEN=1, open the PNGs, then commit them with the tests.
Same mechanism as tests/test_shop_part_sheet_layout.py: pdf2image at 100 dpi, mean channel
difference <= 1.0.  A multi-page PDF is stacked top to bottom so that every page is compared.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-goldens.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-goldens-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import hole_schedule as hs  # noqa: E402
from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from app.cad_engine.design_fabrication_package import PackageConnection  # noqa: E402
from app.cad_engine.detailer_practice import PILOT_PROFILE  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    build_connection_drawing_model,
    render_connection_drawing,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail  # noqa: E402

DATE = datetime.date(2026, 11, 23)
GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tests" / "data" / "golden"
TILE, TILE_LIMIT = 20, 6
KW = dict(package_id="PKG-M23", project_id="PRJ-M23", issue_date=DATE)

SOURCED_WELD = {"type": "fillet", "size_mm": 8, "side": "arrow", "location": "web to flange",
                "length_mm": 150}
PLATES = ({"type": "end plate", "thickness_mm": 12, "width_mm": 150, "depth_mm": 300},)
INCOMPLETE_PLATES = ({"type": "end plate", "thickness_mm": 12},
                     {"type": "cleat plate", "width_mm": 100})


def _package():
    return SimpleNamespace(
        identity=SimpleNamespace(package_id="PKG-M23", project_id="PRJ-M23"),
        members=(), parts=(), schedules=(), part_candidates=(), connections=(),
        assemblies=(), fabrication_ready=False)


def _connection(*, welds=(), plates=PLATES, connection_id="SS-CX-TEST"):
    return PackageConnection(
        connection_id=connection_id, detail_reference="25/S101", connection_type="welded",
        connects_members=(), cited_by_marks=(), bolts=(), plates=tuple(plates),
        welds=tuple(welds), source_id="design", citation="S101 rev F p12",
        drawing_number="S101", revision="F", page_number=12,
        assembly_applicability="UNRESOLVED", evidence_classification="FACT",
        package_status="REVIEW_POSSIBLE", part_ids=())


def _hole_part(part_id, *, length=340, width=180):
    return SimpleNamespace(
        part_id=part_id, detail_reference="25/S101", outline_length_mm=length,
        outline_width_mm=width, hole_count=None, hole_diameter_mm=None,
        hole_centres_mm=None, bolt_size=None, bolt_quantity=None, conflicted_fields=())


def _hole_detail():
    return PlateHoleDetail(
        quantity=4, diameter_mm=22.0, chain_along_length_mm=(85.0, 170.0, 85.0),
        chain_along_width_mm=(45.0, 90.0, 45.0), source_drawing="S101", source_page=12,
        datum_origin=None, competing_dimensions_mm=())


def _hole_rows(parts):
    supplied = {
        parts[0].part_id: hs.SuppliedHoleDetail(
            _hole_detail(), "SYNTHETIC REVIEWER", "2026-11-23"),
    }
    return hs.build_hole_rows(SimpleNamespace(parts=tuple(parts)), supplied, PILOT_PROFILE)


def _weld_symbol_sheet(path):
    package = _package()
    model = build_connection_drawing_model(package, _connection(welds=[SOURCED_WELD]),
                                           structured_text=True)
    render_connection_drawing(model, path, package=package, issue_date=DATE,
                              weld_symbols=True)


def _hole_block_sheet(path):
    package = _package()
    parts = [_hole_part("SS-PT-9001"), _hole_part("SS-PT-9002", length=None)]
    model = build_connection_drawing_model(package, _connection(), structured_text=True)
    model = dataclasses.replace(model, part_ids=tuple(p.part_id for p in parts))
    render_connection_drawing(model, path, package=package, issue_date=DATE,
                              hole_rows=_hole_rows(parts))


def _incomplete_outline_sheet(path):
    package = _package()
    model = build_connection_drawing_model(
        package, _connection(plates=INCOMPLETE_PLATES), structured_text=True)
    render_connection_drawing(model, path, package=package, issue_date=DATE)


def _schedules_sheet(path):
    plate_part = lambda part_id, **kw: SimpleNamespace(  # noqa: E731
        part_id=part_id, plate_type="end plate", kind="plate", detail_reference="25/S101",
        outline_thickness_mm=kw.get("t", 12), outline_width_mm=kw.get("w", 150),
        outline_length_mm=kw.get("l", 300), material_grade=kw.get("grade", "300PLUS"),
        quantity=kw.get("qty", 2), conflicted_fields=())
    plate_rows = sc.build_plate_rows(SimpleNamespace(parts=(
        plate_part("SS-PT-9001"), plate_part("SS-PT-9002", l=None, grade=None, qty=None))))
    welded = _connection(welds=[SOURCED_WELD, {"type": "fillet", "size_mm": 8}],
                         connection_id="SS-CX-1")
    unwelded = _connection(welds=[], connection_id="SS-CX-2")
    weld_rows = sc.build_weld_rows(
        SimpleNamespace(connections=(welded, unwelded)), include_missing=True)
    parts = [_hole_part("SS-PT-9001"), _hole_part("SS-PT-9002")]
    sc.render_connection_schedules(
        path, bolt_rows=[], weld_rows=weld_rows, plate_rows=plate_rows,
        hole_rows=_hole_rows(parts), **KW)


CASES = {
    "m23_weld_symbol_sheet": _weld_symbol_sheet,
    "m23_hole_block_sheet": _hole_block_sheet,
    "m23_incomplete_outline_sheet": _incomplete_outline_sheet,
    "m23_connection_schedules": _schedules_sheet,
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_m23_sheet_matches_its_golden(name, tmp_path):
    try:
        from pdf2image import convert_from_path
        from PIL import Image, ImageChops, ImageStat
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"pdf2image/Pillow unavailable: {exc}")
    pdf = tmp_path / f"{name}.pdf"
    CASES[name](pdf)
    try:
        pages = convert_from_path(str(pdf), dpi=100)
    except Exception as exc:  # pragma: no cover - poppler guard
        pytest.skip(f"poppler/pdf2image unavailable: {exc}")
    golden_path = GOLDEN_DIR / f"{name}.png"
    # every page is compared: the pages are stacked into one image, top to bottom
    rgb = [page.convert("RGB") for page in pages]
    image = Image.new("RGB", (max(p.width for p in rgb), sum(p.height for p in rgb)), "white")
    top = 0
    for page in rgb:
        image.paste(page, (0, top))
        top += page.height
    if os.environ.get("UPDATE_DRAWING_GOLDEN") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        image.save(golden_path)
        (GOLDEN_DIR / f"{name}.json").write_text(json.dumps({
            "sheet": name, "dpi": 100, "date": DATE.isoformat(), "pages": len(pages),
            "inputs": "SYNTHETIC — no real job supplies this evidence",
            "source": "tests/test_m23_goldens.py",
        }, indent=1) + "\n")
    assert golden_path.exists(), (
        "golden missing: run with UPDATE_DRAWING_GOLDEN=1 and review the rendered sheet "
        "before accepting it")
    expected_pages = json.loads((GOLDEN_DIR / f"{name}.json").read_text())["pages"]
    assert len(pages) == expected_pages
    golden = Image.open(golden_path).convert("RGB")
    assert image.size == golden.size
    diff = ImageChops.difference(image, golden)
    mean = ImageStat.Stat(diff).mean
    assert max(mean) <= 1.0, f"{name} golden differs (mean channel difference {mean}); review before updating"
    # These pages are mostly white, so a moved or reworded line barely moves the page mean.
    # The worst 20 x 20 pixel tile catches it: antialiasing noise stays far below the limit.
    tiles = diff.convert("L").resize((max(1, diff.width // TILE), max(1, diff.height // TILE)),
                                     Image.BOX)
    worst = tiles.getextrema()[1]
    assert worst <= TILE_LIMIT, (
        f"{name} golden differs locally (worst {TILE}-px tile difference {worst} > {TILE_LIMIT}); "
        "review before updating")


def test_goldens_are_not_trivially_blank_or_identical():
    """Guard the goldens themselves: each is a real drawing and the four differ."""
    try:
        from PIL import Image, ImageChops, ImageStat
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Pillow unavailable: {exc}")
    images = {n: Image.open(GOLDEN_DIR / f"{n}.png").convert("L") for n in CASES}
    for name, image in images.items():
        low, _high = image.getextrema()
        assert low < 128, f"{name} golden has no dark ink"
    names = sorted(images)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if images[a].size == images[b].size:
                assert max(ImageStat.Stat(ImageChops.difference(images[a], images[b])).mean) > 0.05, (a, b)
