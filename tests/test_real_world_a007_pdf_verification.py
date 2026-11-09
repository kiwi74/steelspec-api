"""M1.11E — independent A007 PDF verifier: focused proofs.

WHAT THIS PROVES
================
The verifier reads the ACTUAL PDF bytes, not the generator's metadata. The valid M1.11D
artifact verifies with no failures and one reported limitation; every controlled mutation
of the real PDF is caught by the specific check that owns it.

Every altered PDF is built in memory from the M1.11D bytes and written only under pytest's
`tmp_path`. The real `/tmp/m1_11d` artifact is never modified.
"""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import io
import re
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject

from app.cad_engine import a007_pdf_verification as verifier
from app.cad_engine import a007_reproduction_spec as spec_module

SPEC = spec_module.A007_REPRODUCTION_SPEC
REAL_PDF_PATH = Path("/tmp/m1_11d/a007_assembly_elevation.pdf")


@pytest.fixture(scope="module")
def base_pdf() -> bytes:
    """A byte-identical M1.11D artifact, built in memory (never written to the repo)."""
    from app.drawing_generator import a007_assembly_elevation as generator

    data = generator.build_a007_assembly_elevation_pdf()
    assert hashlib.sha256(data).hexdigest() == verifier.M1_11D_PDF_SHA256
    return data


def _mutate(base: bytes, transform) -> bytes:
    reader = PdfReader(io.BytesIO(base))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    original = reader.pages[0].get_contents().get_data()
    changed = transform(original)
    assert changed != original, "the mutation did not change the content stream"
    stream = DecodedStreamObject()
    stream.set_data(changed)
    writer.pages[0].replace_contents(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _replace(data: bytes, old: bytes, new: bytes) -> bytes:
    assert old in data, f"mutation anchor not found: {old!r}"
    return data.replace(old, new)


def _remove_run(data: bytes, marker: bytes) -> bytes:
    """Empty the single text-showing operator whose string contains `marker`."""
    pattern = re.compile(
        rb"\(" + rb"(?:\\.|[^()\\])*" + re.escape(marker) +
        rb"(?:\\.|[^()\\])*\) Tj")
    changed, count = pattern.subn(b"() Tj", data, count=1)
    assert count == 1, f"text run not found: {marker!r}"
    return changed


def _set_text_x(data: bytes, marker: bytes, x: bytes) -> bytes:
    pattern = re.compile(
        rb"(1 0 0 1 )([\d.]+)( [\d.]+ Tm \()" + re.escape(marker))
    changed, count = pattern.subn(rb"\g<1>" + x + rb"\g<3>" + re.escape(marker),
                                  data, count=1)
    assert count == 1, f"text matrix for {marker!r} not found"
    return changed


def _by_id(report: verifier.VerificationReport) -> dict[str, verifier.VerificationCheck]:
    return {check.check_id: check for check in report.checks}


def _verify(pdf: bytes, **kwargs) -> verifier.VerificationReport:
    return verifier.verify_a007_assembly_elevation(pdf, **kwargs)


# ======================================================================================
# 1. The valid artifact.
# ======================================================================================
def test_the_m1_11d_pdf_verifies_with_no_failures(base_pdf):
    report = _verify(base_pdf, expected_sha256=verifier.M1_11D_PDF_SHA256)
    assert report.pdf_sha256 == verifier.M1_11D_PDF_SHA256
    assert report.spec_fingerprint == verifier.FROZEN_SPEC_FINGERPRINT
    assert report.page_count == 1
    assert report.failures == (), [check.as_mapping() for check in report.failures]
    assert len(report.not_verifiable) == 0
    assert len(report.warnings) == 1
    assert report.warnings[0].check_id == "GEOMETRY_DIMENSION_REFERENCE"
    # A warning is not a pass.
    assert report.status == verifier.STATUS_WARNING
    assert report.passed is False

    checks = _by_id(report)
    for check_id in (
            "PDF_SHA256", "PDF_PAGE_SIZE", "LAYOUT_REGIONS", "LAYOUT_FONT_MIN",
            "SCHEDULE_ROW_PL038", "DIMENSION_elevation-overall-7821",
            "CONFLICT_pl038-quantity", "CONFLICT_hole-diameter-22-vs-14",
            "GEOMETRY_SPAN_7821", "GEOMETRY_SPACING_7645",
            "GEOMETRY_LABEL_032X", "GEOMETRY_LABEL_035X",
            "SAFETY_SCALE", "SAFETY_SCALE_NOTE", "SAFETY_ADJACENCY",
            "SAFETY_DOC_CONTROL", "SAFETY_NO_READINESS"):
        assert checks[check_id].status == verifier.STATUS_PASS, checks[check_id]
    assert len(report.checks) >= 70


def test_the_report_is_structured_and_never_claims_readiness(base_pdf):
    report = _verify(base_pdf, expected_sha256=verifier.M1_11D_PDF_SHA256)
    mapping = report.as_mapping()
    assert mapping["scope"] == verifier.SCOPE_STATEMENT
    assert mapping["engineering_approved"] is False
    assert mapping["fabrication_ready"] is False
    assert mapping["passed"] is False
    assert mapping["counts"]["failed"] == 0
    assert mapping["counts"]["warnings"] == 1
    required = {"check_id", "description", "status", "expected", "actual", "evidence",
                "reason"}
    for check in report.checks:
        assert set(check.as_mapping()) == required
        assert check.status in verifier.STATUSES
        if check.status != verifier.STATUS_PASS:
            assert check.reason
    assert "engineering_approved" not in mapping["checks"][0]


@pytest.mark.skipif(not REAL_PDF_PATH.exists(), reason="M1.11D artifact not present")
def test_the_actual_tmp_m1_11d_artifact_verifies():
    report = _verify(REAL_PDF_PATH, expected_sha256=verifier.M1_11D_PDF_SHA256)
    assert report.pdf_sha256 == verifier.M1_11D_PDF_SHA256
    assert report.failures == ()
    assert report.status == verifier.STATUS_WARNING


def test_the_verifier_accepts_bytes_and_a_path(base_pdf, tmp_path):
    path = tmp_path / "a007_assembly_elevation.pdf"
    path.write_bytes(base_pdf)
    from_path = _verify(path, expected_sha256=verifier.M1_11D_PDF_SHA256)
    from_bytes = _verify(base_pdf, expected_sha256=verifier.M1_11D_PDF_SHA256)
    assert from_path.status == from_bytes.status
    assert from_path.pdf_sha256 == from_bytes.pdf_sha256 == verifier.M1_11D_PDF_SHA256


# ======================================================================================
# 2. Controlled content mutations.
# ======================================================================================
def test_a_missing_schedule_row_is_caught(base_pdf):
    changed = _mutate(base_pdf, lambda data: _remove_run(data, b"PL026"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["SCHEDULE_ROW_PL026"].status == verifier.STATUS_FAIL
    assert report.status == verifier.STATUS_FAIL


def test_an_incorrect_quantity_is_caught(base_pdf):
    dagger = b"2 \\206"
    replacement = b"3 \\206"
    changed = _mutate(base_pdf, lambda data: _replace(data, dagger, replacement))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["SCHEDULE_ROW_PL038"].status == verifier.STATUS_FAIL
    assert checks["PL038_QUANTITY_DISCLOSURE"].status == verifier.STATUS_FAIL


def test_an_altered_dimension_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _replace(data, b"7821 overall", b"7822 overall"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["DIMENSION_elevation-overall-7821"].status == verifier.STATUS_FAIL
    assert report.status == verifier.STATUS_FAIL


def test_a_missing_conflict_disclosure_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _remove_run(data, b"HOLE DIAMETER"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["CONFLICT_hole-diameter-22-vs-14"].status == verifier.STATUS_FAIL
    assert checks["CONFLICTS_HEADING"].status == verifier.STATUS_FAIL


# ======================================================================================
# 3. Scale, safety and document control.
# ======================================================================================
def test_an_incorrect_scale_declaration_is_caught(base_pdf):
    old = b"1:40 \\227 PRESENTATION ONLY"
    new = b"1:50 \\227 PRESENTATION ONLY"
    changed = _mutate(base_pdf, lambda data: _replace(data, old, new))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["SAFETY_SCALE"].status == verifier.STATUS_FAIL


def test_a_missing_safety_warning_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _remove_run(data, b"MEMBER ADJACENCY"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["SAFETY_ADJACENCY"].status == verifier.STATUS_FAIL


def test_a_present_nts_declaration_is_caught(base_pdf):
    changed = _mutate(
        base_pdf,
        lambda data: _replace(
            data, b"1:40 \\227 PRESENTATION ONLY", b"NTS"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["SAFETY_NO_NTS"].status == verifier.STATUS_FAIL


# ======================================================================================
# 4. Geometry and label association.
# ======================================================================================
def test_a_detached_035x_label_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _set_text_x(data, b"035X", b"150.0"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["GEOMETRY_LABEL_035X"].status == verifier.STATUS_FAIL
    # It must still be caught by margin/containment if it is moved out of the page.
    moved = _mutate(
        base_pdf, lambda data: _set_text_x(data, b"035X", b"400.0"))
    moved_checks = _by_id(_verify(moved))
    assert moved_checks["GEOMETRY_LABEL_035X"].status == verifier.STATUS_FAIL


def test_geometry_outside_the_tolerance_is_caught(base_pdf):
    changed = _mutate(
        base_pdf,
        lambda data: _replace(data, b"554.2441 8.503937 re",
                              b"560.2441 8.503937 re"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["GEOMETRY_SPAN_7821"].status == verifier.STATUS_FAIL
    assert checks["GEOMETRY_DIMENSION_LINES"].status == verifier.STATUS_FAIL


def test_unexpected_geometry_is_caught(base_pdf):
    changed = _mutate(base_pdf, lambda data: data + b"\n100 100 10 10 re S\n")
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["GEOMETRY_ALLOWLIST"].status == verifier.STATUS_FAIL
    assert checks["EVIDENCE_NO_CONNECTION_GEOMETRY"].status == verifier.STATUS_FAIL


# ======================================================================================
# 5. Layout and readability.
# ======================================================================================
def test_text_below_the_minimum_font_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _replace(data, b"/F1 5.6 Tf", b"/F1 5.0 Tf"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["LAYOUT_FONT_MIN"].status == verifier.STATUS_FAIL


def test_clipped_or_out_of_page_text_is_caught(base_pdf):
    changed = _mutate(
        base_pdf, lambda data: _set_text_x(data, b"STEELSPEC", b"1200.0"))
    report = _verify(changed)
    checks = _by_id(report)
    assert checks["LAYOUT_TEXT_MARGIN"].status == verifier.STATUS_FAIL
    assert checks["LAYOUT_HEADINGS"].status == verifier.STATUS_FAIL


# ======================================================================================
# 6. Specification, digest and invalid input.
# ======================================================================================
def test_a_changed_specification_fingerprint_is_caught(base_pdf):
    altered_note = dataclasses.replace(
        SPEC.notes[0], text="ALL HOLES 22 mm DIAM UNO (ALTERED)")
    altered = dataclasses.replace(SPEC, notes=(altered_note,) + SPEC.notes[1:])
    assert altered.fingerprint != SPEC.fingerprint
    report = _verify(base_pdf, spec=altered,
                     expected_sha256=verifier.M1_11D_PDF_SHA256)
    checks = _by_id(report)
    assert checks["SPEC_FINGERPRINT"].status == verifier.STATUS_FAIL
    assert checks["CONTENT_CHECKS"].status == verifier.STATUS_NOT_VERIFIABLE
    assert report.status == verifier.STATUS_FAIL


def test_a_changed_pdf_hash_is_caught(base_pdf):
    report = _verify(base_pdf, expected_sha256="0" * 64)
    checks = _by_id(report)
    assert checks["PDF_SHA256"].status == verifier.STATUS_FAIL
    assert report.status == verifier.STATUS_FAIL
    assert report.pdf_sha256 == verifier.M1_11D_PDF_SHA256


def test_a_corrupted_or_invalid_pdf_is_caught():
    report = _verify(b"this is not a PDF", expected_sha256="0" * 64)
    checks = _by_id(report)
    assert checks["PDF_READABLE"].status == verifier.STATUS_FAIL
    assert report.status == verifier.STATUS_FAIL
    assert report.page_count is None


def test_a_missing_expected_hash_is_not_verifiable(base_pdf):
    report = _verify(base_pdf)
    checks = _by_id(report)
    assert checks["PDF_SHA256"].status == verifier.STATUS_NOT_VERIFIABLE
    # The independent limitation warning still dominates the aggregate.
    assert report.status == verifier.STATUS_WARNING


# ======================================================================================
# 7. Independence.
# ======================================================================================
def test_the_verifier_does_not_import_the_generator_or_its_layout_constants():
    source = Path(verifier.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert "app.cad_engine" in imported
    assert not any(name.startswith("app.drawing_generator") for name in imported)
    for forbidden in (
            "LAYOUT_BOXES", "CONFLICT_DISPLAY", "DIMENSION_DISPLAY_LINE",
            "VISUAL_ELEMENTS", "OMITTED_GEOMETRY"):
        assert forbidden not in source, forbidden
