"""M10 — CONNECTION DRAWING PRODUCTION ENGINE.

Focused tests over the real 26 Sarsfield connection records and synthetic category/evidence
fixtures. No database, Storage, network, secret or prohibited fabrication-side document is
used.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m10-connections.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m10-connections-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from app.cad_engine.design_fabrication_package import (  # noqa: E402
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
    DRAWING_STATUS_REVIEW_POSSIBLE,
)
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    CONNECTION_CATEGORIES,
    DRAWING_CLASS_CONNECTION,
    QA_BROKEN_REFERENCE,
    QA_CONFLICTING_REVISION,
    QA_DRAWING_BLOCKED,
    QA_MISSING_DETAIL_REFERENCE,
    QA_MISSING_FASTENER_EVIDENCE,
    QA_MISSING_HOLE_EVIDENCE,
    QA_MISSING_MEMBER_IDENTITY,
    QA_MISSING_PLATE_GEOMETRY,
    QA_MISSING_SOURCE_REFERENCE,
    QA_MISSING_WELD_EVIDENCE,
    QA_SCHEDULE_MISMATCH,
    QA_UNRESOLVED_CONNECTION_APPLICABILITY,
    QA_UNSUPPORTED_GEOMETRY,
    REVIEW_BANNER,
    assess_drawing_models,
    build_connection_drawing_model,
    connection_category,
    drawing_number_for,
    generate_drawing_package,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    build_store,
)
from tests.test_real_world_m7_design_fabrication_package import (  # noqa: E402
    _build,
    _connection,
    _page,
    _store,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    _build_real,
)
from tests.test_real_world_m9_drawing_production import (  # noqa: E402
    _placements,
    _synthetic_member_package,
)

DATE = datetime.date(2026, 11, 6)


def _pdf_text(path: Path) -> str:
    return " ".join(
        page.extract_text() or "" for page in PdfReader(str(path)).pages)


@pytest.fixture(scope="module")
def real_package():
    return _build_real()


@pytest.fixture(scope="module")
def real_result(tmp_path_factory):
    output = tmp_path_factory.mktemp("m10-real")
    result = generate_drawing_package(
        _build_real(), output, issue_date=DATE)
    return result, output


def _connection_model(result, connection_id):
    return next(
        item for item in result.connection_models
        if item.connection_id == connection_id)


# ======================================================================================
# 1. Every real connection is modelled
# ======================================================================================
def test_all_26_real_connections_are_modelled(real_package, real_result):
    result, _ = real_result
    assert len(real_package.connections) == 26
    assert len(result.connection_models) == 26
    assert {item.connection_id for item in result.connection_models} == {
        item.connection_id for item in real_package.connections}
    assert all(item.status for item in result.connection_models)
    assert all(item.category in CONNECTION_CATEGORIES
               for item in result.connection_models)
    assert result.rendered_connection_count == 21
    assert sum(1 for item in result.connection_models if not item.can_render) == 5


def test_connection_plan_accounts_for_every_connection(real_result):
    result, _ = real_result
    connection_plan = [
        item for item in result.plan
        if item.drawing_class == DRAWING_CLASS_CONNECTION]
    assert len(connection_plan) == 26
    assert {item.subject_id for item in connection_plan} == {
        item.connection_id for item in result.connection_models}
    blocked = [item for item in connection_plan if not item.rendered]
    assert len(blocked) == 5
    assert all(item.blockers for item in blocked)


# ======================================================================================
# 2. Review drawings and faithful evidence rendering
# ======================================================================================
def test_plate_connection_review_drawing_is_generated(real_result):
    result, output = real_result
    model = _connection_model(result, "SS-CX-0005")
    assert model.can_render is True
    assert model.status == DRAWING_STATUS_REVIEW_POSSIBLE
    assert model.dimensions
    artifact = next(
        item for item in result.artifacts
        if item.subject_id == "SS-CX-0005")
    text = _pdf_text(output / artifact.path)
    assert model.drawing_number in text
    assert REVIEW_BANNER in text
    assert "25/S101" in text
    assert "S401" in text
    assert "90" in text and "250" in text and "10" in text
    assert "M20" in text
    assert "HOLE" in text


def test_connection_without_complete_plate_outline_renders_detail_evidence(real_result):
    result, output = real_result
    model = _connection_model(result, "SS-CX-0002")
    assert model.can_render is True
    assert model.views[0].kind == "EVIDENCE"
    artifact = next(
        item for item in result.artifacts
        if item.subject_id == "SS-CX-0002")
    text = _pdf_text(output / artifact.path)
    assert "DETAIL EVIDENCE" in text
    assert "PLATE 1" in text
    assert "PLAN VIEW" not in text


def test_blocked_connections_have_explicit_reasons_and_no_sheet(real_result):
    result, output = real_result
    for connection_id, expected_status in (
            ("SS-CX-0001", DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE),
            ("SS-CX-0022", DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE),
            ("SS-CX-0023", DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE),
            ("SS-CX-0025", DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION),
            ("SS-CX-0026", DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE)):
        model = _connection_model(result, connection_id)
        assert model.can_render is False
        assert model.status == expected_status
        assert model.blockers
        assert not any(
            item.subject_id == connection_id for item in result.artifacts)
    source = _connection_model(result, "SS-CX-0025")
    codes = {item.code for item in source.qa}
    assert QA_MISSING_DETAIL_REFERENCE in codes


def test_connection_applicability_is_never_assumed(real_result):
    result, output = real_result
    applicable = _connection_model(result, "SS-CX-0020")
    assert applicable.applicability_status == "MEMBER_NOT_IN_PACKAGE_ASSEMBLY"
    assert QA_UNRESOLVED_CONNECTION_APPLICABILITY in {
        item.code for item in applicable.qa}
    artifact = next(
        item for item in result.artifacts
        if item.subject_id == "SS-CX-0020")
    text = _pdf_text(output / artifact.path)
    assert "APPLICABILITY" in text
    assert "MEMBER_NOT_IN_PACKAGE_ASSEMBLY" in text


# ======================================================================================
# 3. Evidence distinctions and categories
# ======================================================================================
def test_connection_geometry_is_evidence_driven_and_holes_are_withheld(real_result):
    result, _ = real_result
    model = _connection_model(result, "SS-CX-0005")
    assert len(model.dimensions) == 3
    assert all(item.supported for item in model.dimensions)
    assert all(item.classification == "FACT" for item in model.dimensions)
    assert not any(view.holes for view in model.views)
    codes = {item.code for item in model.qa}
    assert QA_MISSING_HOLE_EVIDENCE in codes


def test_supported_connection_categories_are_classified():
    package = _synthetic_member_package()
    connection = package.connections[0]

    def category(**changes):
        return connection_category(
            dataclasses.replace(connection, **changes), package)

    assert category(
        connection_type="bolted", plates=(), connects_members=("B6", "B7")
    ) == "BEAM_TO_BEAM_CONNECTION"
    package_column = dataclasses.replace(
        package,
        members=tuple(
            dataclasses.replace(item, member_type="column")
            if item.source_mark == "B7" else item
            for item in package.members))
    assert connection_category(
        dataclasses.replace(
            connection, connects_members=("B6", "B7"), plates=()),
        package_column) == "BEAM_TO_COLUMN_CONNECTION"
    assert category(
        connection_type="bolted",
        plates=({"type": "base plate", "thickness_mm": 10},)
    ) == "COLUMN_BASE_CONNECTION"
    assert category(
        connection_type="bolted",
        plates=({"type": "end plate", "thickness_mm": 10},)
    ) == "END_PLATE_CONNECTION"
    assert category(
        connection_type="bolted",
        plates=({"type": "web_cleat", "thickness_mm": 10},)
    ) == "CLEAT_CONNECTION"
    assert category(
        connection_type="bolted",
        plates=({"type": "cap plate", "thickness_mm": 10},)
    ) == "CAP_PLATE_CONNECTION"
    assert category(
        connection_type="bolted",
        plates=({"type": "stiffener", "thickness_mm": 10},)
    ) == "STIFFENER_CONNECTION"
    assert category(
        connection_type="bolted to concrete wall",
        plates=({"type": "base plate", "thickness_mm": 10},)
    ) == "ANCHORED_CONNECTION"
    assert category(
        connection_type="welded", plates=()
    ) == "WELDED_CONNECTION"
    assert category(
        connection_type="mixed", plates=()
    ) == "MIXED_CONNECTION"
    assert category(
        connection_type="bolted", plates=(), connects_members=()
    ) == "GENERAL_CONNECTION"


def test_conflicting_revision_and_unsupported_geometry_are_qa_records(real_result):
    result, _ = real_result
    model = _connection_model(result, "SS-CX-0020")
    changed = dataclasses.replace(
        model,
        plates=(
            {"type": "end plate", "depth_mm": -1,
             "width_mm": 250, "thickness_mm": 10},))
    # Build a model through the builder so revision/geometry QA is recomputed.
    package = _build_real()
    build_changed = build_connection_drawing_model(
        package,
        next(
            item for item in package.connections
            if item.connection_id == "SS-CX-0020"))
    codes = {item.code for item in build_changed.qa}
    assert QA_CONFLICTING_REVISION in codes
    assert QA_UNSUPPORTED_GEOMETRY not in codes  # real geometry is valid

    invalid_package = dataclasses.replace(
        package,
        connections=tuple(
            dataclasses.replace(item, plates=(
                {"type": "end plate", "depth_mm": -1,
                 "width_mm": 250, "thickness_mm": 10},))
            if item.connection_id == "SS-CX-0020" else item
            for item in package.connections))
    invalid_connection = next(
        item for item in invalid_package.connections
        if item.connection_id == "SS-CX-0020")
    invalid_model = build_connection_drawing_model(
        invalid_package, invalid_connection)
    assert QA_UNSUPPORTED_GEOMETRY in {
        item.code for item in invalid_model.qa}


# ======================================================================================
# 4. Cross-references and integration
# ======================================================================================
def test_connection_links_to_member_part_and_assembly_identities(real_result):
    result, _ = real_result
    model = _connection_model(result, "SS-CX-0020")
    assert model.member_ids
    assert model.member_drawing_numbers
    assert model.part_ids == ("SS-PT-0012",)
    assert model.part_drawing_numbers
    cleat = _connection_model(result, "SS-CX-0024")
    assert cleat.part_ids == ("SS-PT-0013", "SS-PT-0014")
    assert len(cleat.part_drawing_numbers) == 2


def test_part_and_member_drawings_include_connection_references(tmp_path):
    package = _synthetic_member_package()
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE, placements=_placements())
    part_connection = next(
        item for item in result.connection_models if item.part_ids)
    part = next(
        item for item in result.part_models
        if item.part_id in part_connection.part_ids)
    assert part.connection_drawing_numbers
    part_artifact = next(
        item for item in result.artifacts
        if item.subject_id == part.part_id)
    part_text = _pdf_text(tmp_path / part_artifact.path)
    assert part.connection_drawing_numbers[0] in part_text

    member = next(
        item for item in result.member_models
        if item.connection_drawing_numbers)
    member_artifact = next(
        item for item in result.artifacts
        if item.subject_id == member.member_id)
    member_text = _pdf_text(tmp_path / member_artifact.path)
    assert member.connection_drawing_numbers[0] in member_text


# ======================================================================================
# 5. Numbering, QA, manifest and source restrictions
# ======================================================================================
def test_connection_drawing_numbers_are_deterministic_and_steelspec_owned(real_package):
    first = drawing_number_for(
        real_package.identity.package_id, DRAWING_CLASS_CONNECTION,
        "SS-CX-0001")[1]
    second = drawing_number_for(
        real_package.identity.package_id, DRAWING_CLASS_CONNECTION,
        "SS-CX-0001")[1]
    assert first == second
    assert first.startswith("SS-DWG-X-")
    for forbidden in ("A006", "FAB-", "ISO-", "ASSY"):
        assert forbidden not in first


def test_qa_covers_missing_detail_source_member_plate_bolts_and_welds(real_result):
    result, _ = real_result
    codes = {item.code for item in result.qa}
    for code in (
            QA_MISSING_DETAIL_REFERENCE,
            QA_MISSING_MEMBER_IDENTITY,
            QA_UNRESOLVED_CONNECTION_APPLICABILITY,
            QA_MISSING_PLATE_GEOMETRY,
            QA_MISSING_HOLE_EVIDENCE,
            QA_MISSING_FASTENER_EVIDENCE,
            QA_MISSING_WELD_EVIDENCE):
        assert code in codes, code


def test_qa_detects_missing_source_citation():
    package = _synthetic_member_package()
    connection = dataclasses.replace(
        package.connections[0], citation="", drawing_number=None, revision=None)
    model = build_connection_drawing_model(package, connection)
    assert QA_MISSING_SOURCE_REFERENCE in {item.code for item in model.qa}


def test_qa_detects_broken_connection_references_and_duplicates(real_package):
    model = build_connection_drawing_model(
        real_package,
        next(item for item in real_package.connections
             if item.connection_id == "SS-CX-0005"))
    broken = dataclasses.replace(model, part_ids=("SS-PT-9999",))
    records = assess_drawing_models(
        real_package, (), (), (), (), (broken,))
    assert QA_BROKEN_REFERENCE in {item.code for item in records}

    duplicates = assess_drawing_models(
        real_package, (), (), (), (), (model, model))
    assert "QA_DUPLICATE_IDENTITY" in {item.code for item in duplicates}


def test_qa_detects_connection_bolt_schedule_mismatch(real_package, tmp_path):
    package = dataclasses.replace(
        real_package,
        schedules={
            name: rows for name, rows in real_package.schedules.items()
            if name != "bolt_schedule"})
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    assert QA_SCHEDULE_MISMATCH in {item.code for item in result.qa}


def test_manifest_and_qa_register_include_every_connection(real_result):
    result, output = real_result
    manifest = json.loads((output / "drawing-manifest.json").read_text())
    qa_register = json.loads(
        (output / "drawing-qa-register.json").read_text())
    plan = json.loads((output / "drawing-plan.json").read_text())
    connection_plan = [
        item for item in plan["plan"]
        if item["drawing_class"] == DRAWING_CLASS_CONNECTION]
    assert len(connection_plan) == 26
    assert len(manifest["connection_models"]) == 26
    assert manifest["connection_drawings_rendered"] == 21
    for artifact in manifest["artifacts"]:
        path = output / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    assert len(qa_register["records"]) == len(manifest["qa"])
    assert manifest["readiness"]["fabrication_ready"] is False
    assert manifest["source_provenance"]["prohibited_sources_used"] == []


def test_fabrication_comparison_source_never_becomes_a_connection_drawing(tmp_path):
    store = _store(extra_entries=[{
        "source": FABS,
        "document_id": "doc-fabs",
        "drawing_id": "drawing-fabs",
        "pages": [_page(
            44, connections=[_connection(detail="FAB-25/S101")],
            drawing="FAB-044", revision="2")],
    }])
    package = _build(store)
    result = generate_drawing_package(
        package, tmp_path, issue_date=DATE)
    assert all(
        item.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for item in result.connection_models)
    for artifact in result.artifacts:
        text = _pdf_text(tmp_path / artifact.path)
        assert "FAB-044" not in text
        assert "FAB-25/S101" not in text
