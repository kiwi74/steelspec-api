"""M2.7 golden images for the sheets added in M2.1 to M2.6.

Four sheets are built from SYNTHETIC inputs (no real job holds placement evidence, a cut length, an
approval or a design general-notes sheet), so each of those goldens is labelled SYNTHETIC in its sidecar.
The Cecil reconciliation golden is built from the pinned, committed Cecil pairing record
(tests/data/cecil/), so it shows real section strings.

To update a golden: run this file with UPDATE_DRAWING_GOLDEN=1, open the PNGs and read them, then
commit the PNG and its sidecar with the code change that caused the difference.  Never accept a
golden unread.  Method is the same as tests/test_m23_goldens.py: pdf2image at 100 dpi, pages stacked
top to bottom, mean channel difference <= 1.0 and no 20 x 20 px tile differing by more than 6.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m27-goldens.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "m27-goldens-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.assembly_register import build_assembly_register  # noqa: E402
from app.cad_engine.design_vs_shop_reconciliation import (  # noqa: E402
    build_reconciliation, load_pairing, render_reconciliation)
from app.cad_engine.shop_assembly_schedule import render_assembly_schedule  # noqa: E402
from app.cad_engine.shop_member_cutting_list import build_cutting_list, render_cutting_list  # noqa: E402
from app.cad_engine.shop_release_status_sheet import (  # noqa: E402
    build_release_status, render_design_general_notes, render_release_status)

DATE = datetime.date(2026, 11, 23)
ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "data" / "golden"
CECIL = ROOT / "tests" / "data" / "cecil" / "cecil-road-register-and-pairing.json"
TILE, TILE_LIMIT = 20, 6
SYNTHETIC = "SYNTHETIC — no real job supplies this evidence"


def _assembly_schedule(path):
    from tests.test_assembly_register_m24 import ROWS, asm, run
    fitted = asm()
    unfitted = asm(drawing_number="SS-ASM-D21", number="21", placements=[],
                   members=[{"run": "B6-a", "side": "START"}, {"run": "B7-c", "side": "END"}],
                   plates=[{"part_id": "SS-PT-2"}])
    register = build_assembly_register([fitted, unfitted], [run("B5-a"), run("B6-a"), run("B7-c")], ROWS)
    render_assembly_schedule(path, register=register, package_id="PKG-M27", project_id="PRJ-M27", issue_date=DATE)


def _cutting_list(path):
    from tests.test_cutting_list_m25 import run
    runs = [run("B5-a"), run("B5-b", cut=None, grid=None), run("B6-a", cut=1000, grid=1024, mark="B6", arithmetic="1024 - 12 - 12 = 1000")]
    grades = {r: {"grade": "300PLUS", "source": "S001 note 4"} for r in ("B5-a", "B6-a")}
    quantities = {"B5-a": {"quantity": 3, "source": "S102 schedule"}, "B6-a": {"quantity": 2, "source": "S102 schedule"}}
    render_cutting_list(path, cutting_list=build_cutting_list(runs, grades=grades, quantities=quantities),
                        package_id="PKG-M27", project_id="PRJ-M27", issue_date=DATE)


def _release_status(path):
    from tests.test_release_status_m25 import issue, sheet
    status = build_release_status(
        [sheet("SS-ASM-D21"), sheet("SS-SCH-M-003")],
        {"issues": [issue("Q1", title="WHAT IS THE MARK POLICY"), issue("Q2", owner="Chad Sunde", title="WHICH DEDUCTIONS APPLY"),
                    issue("Q3", status="ANSWERED", blocking=False, title="IS THE GRADE 300PLUS")]},
        revision="A", issue_date=DATE)
    render_release_status(path, status=status, package_id="PKG-M27", project_id="PRJ-M27", issue_date=DATE)


def _design_notes(path):
    notes = [{"sheet": "S001", "note": "4", "text": "ALL STRUCTURAL STEEL TO BE GRADE 300PLUS UNO."},
             {"sheet": "S001", "note": "7", "text": "ALL WELDS TO BE 6 MM CONTINUOUS FILLET UNO."}]
    render_design_general_notes(path, notes=notes, package_id="PKG-M27", project_id="PRJ-M27", issue_date=DATE)


def _cecil_reconciliation(path):
    render_reconciliation(path, build_reconciliation(load_pairing(CECIL)), package_id="SS-REC-DRAFT", issue_date=DATE)


CASES = {
    "m27_assembly_schedule": (_assembly_schedule, SYNTHETIC),
    "m27_cutting_list": (_cutting_list, SYNTHETIC),
    "m27_release_status": (_release_status, SYNTHETIC),
    "m27_design_general_notes": (_design_notes, SYNTHETIC),
    "m27_cecil_reconciliation": (_cecil_reconciliation, "REAL — tests/data/cecil/cecil-road-register-and-pairing.json (sha256 in its README)"),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_m27_sheet_matches_its_golden(name, tmp_path):
    try:
        from pdf2image import convert_from_path
        from PIL import Image, ImageChops, ImageStat
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"pdf2image/Pillow unavailable: {exc}")
    build, inputs = CASES[name]
    pdf = tmp_path / f"{name}.pdf"
    build(pdf)
    try:
        pages = convert_from_path(str(pdf), dpi=100)
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"poppler/pdf2image unavailable: {exc}")
    golden_path = GOLDEN_DIR / f"{name}.png"
    rgb = [p.convert("RGB") for p in pages]
    image = Image.new("RGB", (max(p.width for p in rgb), sum(p.height for p in rgb)), "white")
    top = 0
    for page in rgb:
        image.paste(page, (0, top))
        top += page.height
    if os.environ.get("UPDATE_DRAWING_GOLDEN") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        image.save(golden_path)
        (GOLDEN_DIR / f"{name}.json").write_text(json.dumps({
            "sheet": name, "dpi": 100, "date": DATE.isoformat(), "pages": len(pages), "inputs": inputs,
            "source": "tests/test_m27_goldens.py"}, indent=1) + "\n")
    assert golden_path.exists(), "golden missing: run with UPDATE_DRAWING_GOLDEN=1 and read the sheet before accepting it"
    assert len(pages) == json.loads((GOLDEN_DIR / f"{name}.json").read_text())["pages"]
    golden = Image.open(golden_path).convert("RGB")
    assert image.size == golden.size
    diff = ImageChops.difference(image, golden)
    mean = ImageStat.Stat(diff).mean
    assert max(mean) <= 1.0, f"{name} differs (mean channel difference {mean}); read the sheet before updating"
    tiles = diff.convert("L").resize((max(1, diff.width // TILE), max(1, diff.height // TILE)), Image.BOX)
    assert tiles.getextrema()[1] <= TILE_LIMIT, f"{name} differs locally; read the sheet before updating"


def test_goldens_are_real_drawings_and_differ_from_each_other():
    try:
        from PIL import Image, ImageChops, ImageStat
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Pillow unavailable: {exc}")
    images = {n: Image.open(GOLDEN_DIR / f"{n}.png").convert("L") for n in CASES}
    for name, image in images.items():
        assert image.getextrema()[0] < 128, f"{name} has no dark ink"
    names = sorted(images)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if images[a].size == images[b].size:
                assert max(ImageStat.Stat(ImageChops.difference(images[a], images[b])).mean) > 0.05, (a, b)


def test_every_sidecar_says_what_the_inputs_were():
    for name, (_build, inputs) in CASES.items():
        side = json.loads((GOLDEN_DIR / f"{name}.json").read_text())
        assert side["inputs"] == inputs and side["pages"] >= 1
