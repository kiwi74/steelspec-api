"""M2.1 (T1.1): the evidence-only renderers can print a visible banner, and print none by default.

Uses the real Sarsfield package and the synthetic member package from the M9 tests, so it needs
Python 3.12.  No database, Storage or network.
"""
from __future__ import annotations

import hashlib
import inspect
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m21-banner.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "m21-banner-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import drawing_production_engine as dpe  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    DRAWING_CLASS_ASSEMBLY, DRAWING_CLASS_CONNECTION, DRAWING_CLASS_MEMBER, DRAWING_CLASS_PART,
    EVIDENCE_ONLY_BANNER, REVIEW_BANNER, generate_drawing_package)
from tests.test_real_world_m8_package_model_integration import _build_real  # noqa: E402
from tests.test_real_world_m9_drawing_production import (  # noqa: E402
    DATE, _placements, _synthetic_member_package)


def _flat(path: Path) -> str:
    return " ".join(" ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).split())


def _hashes(root: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((root / "drawings").glob("*.pdf"))}


@pytest.fixture(scope="module")
def real():
    return _build_real()


@pytest.fixture(scope="module")
def synthetic():
    return _synthetic_member_package()


def _by_class(result, root: Path, drawing_class: str) -> list[Path]:
    return [root / a.path for a in result.artifacts if a.drawing_class == drawing_class]


def test_banner_text_names_the_production_route_and_says_not_a_production_drawing():
    assert "NOT A PRODUCTION DRAWING" in EVIDENCE_ONLY_BANNER
    assert "scripts/run_package_pipeline.py" in EVIDENCE_ONLY_BANNER
    assert EVIDENCE_ONLY_BANNER != REVIEW_BANNER


def test_every_evidence_only_renderer_takes_the_option_and_defaults_it_off():
    for name in dpe.EVIDENCE_ONLY_RENDERERS:
        param = inspect.signature(getattr(dpe, name)).parameters["evidence_only_banner"]
        assert param.default is False, name


@pytest.mark.parametrize("which", ["real", "synthetic"])
def test_no_banner_by_default_on_any_sheet(which, request, tmp_path):
    package = request.getfixturevalue(which)
    result = generate_drawing_package(package, tmp_path, issue_date=DATE, placements=_placements())
    assert result.artifacts
    for artifact in result.artifacts:
        text = _flat(tmp_path / artifact.path)
        assert EVIDENCE_ONLY_BANNER not in text and "NOT A PRODUCTION DRAWING" not in text


def test_the_banner_appears_on_every_part_sheet_when_asked(real, tmp_path):
    result = generate_drawing_package(real, tmp_path, issue_date=DATE, evidence_only_banner=True)
    sheets = _by_class(result, tmp_path, DRAWING_CLASS_PART)
    assert sheets
    for path in sheets:
        text = _flat(path)
        assert EVIDENCE_ONLY_BANNER in text and REVIEW_BANNER in text


def test_the_banner_appears_on_member_and_assembly_sheets_when_asked(synthetic, tmp_path):
    result = generate_drawing_package(synthetic, tmp_path, issue_date=DATE,
                                      placements=_placements(), evidence_only_banner=True)
    for drawing_class in (DRAWING_CLASS_MEMBER, DRAWING_CLASS_ASSEMBLY):
        sheets = _by_class(result, tmp_path, drawing_class)
        assert sheets, drawing_class
        for path in sheets:
            assert EVIDENCE_ONLY_BANNER in _flat(path), (drawing_class, path.name)


def test_the_banner_appears_on_connection_sheets_when_asked(synthetic, tmp_path):
    result = generate_drawing_package(synthetic, tmp_path, issue_date=DATE,
                                      placements=_placements(), evidence_only_banner=True)
    sheets = _by_class(result, tmp_path, DRAWING_CLASS_CONNECTION)
    assert sheets
    for path in sheets:
        assert EVIDENCE_ONLY_BANNER in _flat(path)


def test_asking_for_the_banner_changes_only_sheets_that_gain_it(real, tmp_path):
    plain, flagged = tmp_path / "plain", tmp_path / "flagged"
    generate_drawing_package(real, plain, issue_date=DATE)
    generate_drawing_package(real, flagged, issue_date=DATE, evidence_only_banner=True)
    a, b = _hashes(plain), _hashes(flagged)
    assert a.keys() == b.keys() and a
    assert all(a[name] != b[name] for name in a)


def test_default_output_is_byte_identical_to_an_explicit_false(real, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    generate_drawing_package(real, one, issue_date=DATE)
    generate_drawing_package(real, two, issue_date=DATE, evidence_only_banner=False)
    assert _hashes(one) == _hashes(two) and _hashes(one)


def test_the_production_pipeline_never_asks_for_the_banner():
    root = Path(__file__).resolve().parents[1]
    assert "evidence_only_banner" not in (root / "scripts" / "run_package_pipeline.py").read_text()
