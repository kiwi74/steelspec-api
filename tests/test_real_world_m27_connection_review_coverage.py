"""M27 — COMPLETE CONNECTION REVIEW COVERAGE.

Focused tests over the real Sarsfield M26 package with the opt-in connection evidence
review sheet pipeline. No database, Storage, network, secret, prohibited fabrication
document or fabrication drawing is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m27-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m27-integration-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.whole_project_completeness import (  # noqa: E402
    completeness_evidence_mapping,
)
from app.drawing_generator.connection_review_sheet import BANNER  # noqa: E402
from tests.test_real_world_m25_member_review_coverage import (  # noqa: E402
    _build_m25_package,
    m13_baseline,
    m14,
    m15,
    m16,
)

REPO = Path(__file__).resolve().parents[1]
M26_PACKAGE = REPO / "artifacts" / "a006-m26-production-package"
DATE = datetime.date(2026, 11, 6)
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m27-recovery" /
    "pre-existing-dirty-baseline.json")


@pytest.fixture(scope="module")
def m27(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m27-package") / "package"
    return _build_m25_package(
        output, m14=m14, m15=m15, m16=m16, part_review_sheets=True,
        connection_review_sheets=True)


def _connections(package):
    return {item.connection_id: item for item in package.package.connections}


def _register(package):
    return json.loads(
        (Path(package.output_dir) / "registers" /
         "connection-review-register.json").read_text())


def _schedule(package):
    return {
        row["connection_id"]: row
        for row in package.schedules["connection_schedule"]}


def _completeness(m27_result):
    return completeness_evidence_mapping(m27_result.completeness)["connections"]


# ======================================================================================
# 1. Coverage and identity
# ======================================================================================
def test_26_connections_receive_exactly_one_sheet(m27):
    _, package = m27
    connections = _connections(package)
    register = _register(package)
    assert len(connections) == 26
    assert register["sheet_count"] == 26
    assert len(register["sheets"]) == 26
    assert {item["connection_id"] for item in register["sheets"]} == set(
        connections)
    assert len({item["drawing_number"] for item in register["sheets"]}) == 26
    assert len({item["package_path"] for item in register["sheets"]}) == 26
    counts = package.manifest["counts"]
    assert counts["connection_review_sheet_pdfs"] == 26
    assert counts["connection_review_register_entries"] == 26
    assert counts["part_review_sheet_pdfs"] == 16
    assert counts["member_review_sheet_pdfs"] == 14
    assert counts["member_drawing_pdfs"] == 0


def test_sheet_identity_citations_and_banner(m27):
    _, package = m27
    connections = _connections(package)
    for item in _register(package)["sheets"]:
        connection = connections[item["connection_id"]]
        assert item["detail_reference"] == connection.detail_reference
        assert item["citations"]
        assert item["banner"] == BANNER
        assert item["not_for_fabrication"] is True
        assert item["plate_geometry_status"] in (
            "COMPLETE_PRINTED", "COMPLETE_FROM_COMPONENT", "PARTIAL",
            "INCOMPLETE", "NO_PLATE_RECORD")
        assert item["unresolved_fields"]
        assert item["fabrication_blockers"]


def test_sheet_files_and_checksums_exist(m27):
    _, package = m27
    root = Path(package.output_dir)
    register = _register(package)
    for item in register["sheets"]:
        path = root / item["package_path"]
        assert path.is_file()
        assert path.stat().st_size == item["byte_size"]
        assert path.stat().st_size > 1000
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    manifest = json.loads((root / "package-manifest.json").read_text())
    artifact_paths = {item["path"] for item in manifest["artifacts"]}
    assert {item["package_path"] for item in register["sheets"]} <= artifact_paths
    assert "registers/connection-review-register.json" in artifact_paths
    assert manifest["connection_review"]["sha256"] == hashlib.sha256(
        (root / "registers" / "connection-review-register.json").read_bytes()
    ).hexdigest()


def test_every_pdf_carries_the_not_for_fabrication_banner(m27):
    _, package = m27
    root = Path(package.output_dir)
    for item in _register(package)["sheets"]:
        text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(root / item["package_path"]).pages)
        assert BANNER in text, item["connection_id"]
        assert "NOT FOR FABRICATION" in text
        if item["plate_geometry_status"] in (
                "COMPLETE_PRINTED", "COMPLETE_FROM_COMPONENT"):
            assert "NOT TO SCALE" in text, item["connection_id"]
        assert "ZERO" not in text.upper().replace("NOT ZERO", "")


def test_source_address_and_structural_relationships_are_carried(m27):
    _, package = m27
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    for item in register.values():
        assert item["source_drawing"], item["connection_id"]
        assert item["source_revision"], item["connection_id"]
        assert item["source_page"] >= 1
        assert "structural_relationships" in item
    first = register["SS-CX-0001"]
    assert first["structural_relationship_ids"]
    relationship = first["structural_relationships"][0]
    assert relationship["classification"] in (
        "FACT", "DERIVED", "INFERENCE", "NOT_ESTABLISHED", "UNRESOLVED")
    assert relationship["relationship_type"]
    assert relationship["source_citation"]
    # The relationship is evidence, never a confirmed fabrication assembly.
    assert "not a fabrication assembly" in json.dumps(
        relationship).lower() or relationship["classification"] == "UNRESOLVED"


def test_part_associations_carry_provenance_and_classification(m27):
    _, package = m27
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    association = register["SS-CX-0006"]["part_associations"][0]
    assert association["part_id"] == "SS-PT-0003"
    assert association["source_component_id"]
    assert association["classification"] == "FACT"
    assert association["provenance"]
    assert "not connection applicability" in association["note"]
    assert len(register["SS-CX-0006"]["part_associations"]) == 1
    assert register["SS-CX-0025"]["part_associations"] == []


def test_register_blockers_are_current_not_stale(m27):
    _, package = m27
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    # SS-CX-0006 has a complete DERIVED plate from SS-PT-0003, so the stale
    # "no complete plate outline" blocker must not survive.
    blockers = " ".join(register["SS-CX-0006"]["fabrication_blockers"]).lower()
    assert "plate outline" not in blockers
    assert "hole geometry not established" in blockers
    # SS-CX-0017 has admitted component weld evidence, so the stale weld blocker
    # is not repeated.
    blockers = " ".join(register["SS-CX-0017"]["fabrication_blockers"]).lower()
    assert "weld requirement not established" not in blockers


# ======================================================================================
# 2. Association and evidence classifications
# ======================================================================================
def test_member_associations_retain_classifications(m27):
    _, package = m27
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    asserted = {
        "SS-CX-0003": "B15", "SS-CX-0004": "B15", "SS-CX-0007": "B15",
        "SS-CX-0008": "B15", "SS-CX-0013": "B2", "SS-CX-0014": "C1",
        "SS-CX-0020": "B15, B16, B17"}
    for connection_id in asserted:
        assert register[connection_id]["member_association_status"] == (
            "PRINTED_AND_ASSERTED_BY_MEMBER")
        assert register[connection_id]["member_classification"] == "FACT"
    assert register["SS-CX-0001"]["member_association_status"] == (
        "PRINTED_MEMBER_MARK_ONLY")
    assert register["SS-CX-0001"]["member_classification"] == "UNRESOLVED"
    assert register["SS-CX-0026"]["member_association_status"] == (
        "DERIVED_MEMBER_ASSOCIATION")
    assert register["SS-CX-0026"]["member_classification"] == "DERIVED"
    assert register["SS-CX-0025"]["member_association_status"] == (
        "NOT_ESTABLISHED")
    assert register["SS-CX-0025"]["member_classification"] == "NOT_ESTABLISHED"
    assert sum(
        1 for item in register.values()
        if item["member_association_status"] == "NOT_ESTABLISHED") == 17


def test_part_associations_are_carried_without_promotion(m27):
    _, package = m27
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    assert register["SS-CX-0006"]["part_ids"] == ["SS-PT-0003"]
    assert register["SS-CX-0017"]["part_ids"] == ["SS-PT-0011"]
    assert register["SS-CX-0021"]["part_ids"] == ["SS-PT-0015"]
    assert register["SS-CX-0025"]["part_ids"] == []
    for item in register.values():
        for part_id in item["part_ids"]:
            assert part_id.startswith("SS-PT-")
            assert part_id in {part.part_id for part in package.package.parts}


# ======================================================================================
# 3. Critical evidence rules
# ======================================================================================
def test_no_hole_diameter_is_inferred_from_bolt_designation(m27):
    _, package = m27
    for connection in package.package.connections:
        for hole in connection.hole_evidence or ():
            assert hole.get("hole_diameter_mm") is None
            assert hole.get("hole_count") is None
            assert hole.get("hole_centres_mm") is None
            assert hole.get("slot_geometry") is None
    for item in _register(package)["sheets"]:
        assert "hole_geometry" in item["unresolved_fields"]


def test_missing_bolt_quantities_and_welds_remain_unresolved(m27):
    _, package = m27
    connections = _connections(package)
    assert connections["SS-CX-0017"].bolt_evidence[0]["quantity"] is None
    assert connections["SS-CX-0025"].bolt_evidence == ()
    for connection in package.package.connections:
        assert "NO_WELD" not in json.dumps(connection.weld_evidence).upper()
    completeness = _completeness(m27[0])
    assert completeness["SS-CX-0005"]["weld_evidence_status"] == (
        "NOT_STATED_NOT_NO_WELD")
    assert completeness["SS-CX-0017"]["weld_evidence_status"] == (
        "COMPONENT_EVIDENCE_AVAILABLE")
    for item in _register(package)["sheets"]:
        if item["connection_id"] == "SS-CX-0005":
            assert "NO_WELD" not in " ".join(item["unresolved_fields"]).upper()


def test_conflicting_and_superseded_evidence_is_traceable(m27):
    _, package = m27
    completeness = _completeness(m27[0])
    assert completeness["SS-CX-0017"]["bolt_group_status"] == "CONFLICTED"
    assert completeness["SS-CX-0024"]["bolt_group_status"] == "CONFLICTED"
    assert completeness["SS-CX-0006"]["plate_geometry_status"] == (
        "COMPLETE_FROM_COMPONENT")
    # 28/S101 retains both the printed 13 mm connection plate capture and the
    # admitted component's 10 mm thickness.
    connection = _connections(package)["SS-CX-0011"]
    assert connection.plate_evidence[0]["thickness_mm"] == 13
    part = next(
        part for part in package.package.parts if part.part_id == "SS-PT-0008")
    assert part.outline_thickness_mm == 10
    assert completeness["SS-CX-0011"]["plate_geometry_status"] == "PARTIAL"


def test_three_m23_derived_transfers_remain_derived(m27):
    m27_result, package = m27
    completeness = _completeness(m27_result)
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    expected = {
        "SS-CX-0006": (250, 90, 10, "SS-PT-0003"),
        "SS-CX-0012": (180, 70, 8, "SS-PT-0001"),
        "SS-CX-0021": (150, 80, 6, "SS-PT-0015"),
    }
    for connection_id, (length, width, thickness, part_id) in expected.items():
        cell = completeness[connection_id]
        assert cell["plate_geometry_status"] == "COMPLETE_FROM_COMPONENT"
        recovered = cell["recovered_values"]["plate_geometry"]
        assert recovered["classification"] == "DERIVED"
        assert recovered["method"] == "COMPONENT_ASSOCIATED_PLATE"
        assert recovered["source"]
        assert recovered["value"]["length_mm"] == length
        assert recovered["value"]["width_mm"] == width
        assert recovered["value"]["thickness_mm"] == thickness
        assert recovered["value"]["part_id"] == part_id
        assert register[connection_id]["plate_geometry_status"] == (
            "COMPLETE_FROM_COMPONENT")


def test_m22_component_completed_plate_keeps_derived_provenance(m27):
    m27_result, package = m27
    completeness = _completeness(m27_result)
    cell = completeness["SS-CX-0020"]
    assert cell["plate_geometry_status"] == "COMPLETE_FROM_COMPONENT"
    recovered = cell["recovered_values"]["plate_1_geometry"]
    assert recovered["classification"] == "DERIVED"
    assert recovered["method"] == "COMPONENT_ASSOCIATED_OUTLINE"
    assert recovered["source"]
    assert recovered["value"]["length_mm"] == 240
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    assert register["SS-CX-0020"]["plate_geometry_status"] == (
        "COMPLETE_FROM_COMPONENT")


def test_missing_geometry_remains_missing(m27):
    _, package = m27
    completeness = _completeness(m27[0])
    assert completeness["SS-CX-0017"]["plate_geometry_status"] == "INCOMPLETE"
    assert completeness["SS-CX-0025"]["plate_geometry_status"] == (
        "NO_PLATE_RECORD")
    assert completeness["SS-CX-0024"]["plate_geometry_status"] == "PARTIAL"
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    assert "plate_geometry" in register["SS-CX-0017"]["unresolved_fields"]
    assert "plate_geometry" in register["SS-CX-0025"]["unresolved_fields"]


# ======================================================================================
# 4. Package integration and gates
# ======================================================================================
def test_connection_schedule_references_review_sheets(m27):
    _, package = m27
    schedule = _schedule(package)
    register = {
        item["connection_id"]: item for item in _register(package)["sheets"]}
    assert len(schedule) == 26
    for connection_id, row in schedule.items():
        sheet = register[connection_id]
        assert row["connection_review_sheet_number"] == sheet["drawing_number"]
        assert row["connection_review_sheet_path"] == sheet["package_path"]
        assert row["connection_review_sheet_sha256"] == sheet["sha256"]
    assert len(package.schedules["plate_schedule"]) == 16
    assert all(
        row.get("part_review_sheet_number")
        for row in package.schedules["plate_schedule"])
    assert all(
        row.get("member_review_sheet_number")
        for row in package.schedules["member_schedule"])


def test_member_and_part_review_sheets_are_preserved(m27):
    _, package = m27
    m26_manifest = json.loads(
        (M26_PACKAGE / "package-manifest.json").read_text())
    for needle in ("member-review", "part-review"):
        m26_hashes = {
            item["path"]: item["sha256"]
            for item in m26_manifest["artifacts"]
            if needle in item["path"]}
        m27_hashes = {
            item["path"]: item["sha256"]
            for item in package.manifest["artifacts"]
            if needle in item["path"]}
        assert m26_hashes == m27_hashes
def test_existing_part_and_connection_pdfs_are_unchanged(m27):
    _, package = m27
    m26_manifest = json.loads(
        (M26_PACKAGE / "package-manifest.json").read_text())
    m26_pdfs = {
        item["path"]: item["sha256"]
        for item in m26_manifest["artifacts"]
        if item["path"].endswith("-part.pdf")
        or item["path"].endswith("-connection.pdf")}
    m27_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if (item["path"].endswith("-part.pdf")
            or item["path"].endswith("-connection.pdf"))
        and "part-review" not in item["path"]
        and "member-review" not in item["path"]
        and "connection-review" not in item["path"]}
    assert m26_pdfs == m27_pdfs


def test_manifest_checksums_and_counts(m27):
    _, package = m27
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 145
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    counts = manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["connection_review_sheet_pdfs"] == 26
    assert counts["connection_review_register_entries"] == 26
    assert counts["part_review_sheet_pdfs"] == 16
    assert counts["member_review_sheet_pdfs"] == 14
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_pdfs_total"] == 27
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30


def test_fabrication_gates_are_unchanged(m27):
    _, package = m27
    assert package.readiness.fabrication_ready is False
    assert package.readiness.engineering_approved is False
    assert package.readiness.independent_verification is False
    assert package.readiness.release_authorized is False
    assert package.readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    for connection in package.package.connections:
        assert connection.drawing_eligibility["fabrication_supported"] is False


def test_qa_register_records_connection_review_sheets(m27):
    _, package = m27
    codes = [item.code for item in package.qa]
    assert codes.count("CONNECTION_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("PART_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("MEMBER_REVIEW_SHEETS_GENERATED") == 1
    assert len(package.qa) == 719
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 137


def test_m21_graph_and_m23_decisions_are_unchanged(m27):
    m23_result, package = m27
    graph = json.loads(
        (Path(package.output_dir) / "registers" /
         "structural-relationship-register.json").read_text())
    assert len(graph["nodes"]) == 56
    assert len(graph["relationships"]) == 38
    assert graph["summary"]["classification_counts"] == {
        "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}
    assert len(m23_result.decision_fields) == 177
    assert m23_result.class_counts == {
        "C_CONNECTED_ADMITTED_EVIDENCE": 3,
        "C_NOT_ESTABLISHED_IN_SOURCE": 77,
        "D_GENUINE_ENGINEERING_DECISION": 97,
    }


def test_no_duplicate_identities_or_broken_references(m27):
    _, package = m27
    register = _register(package)
    assert len({item["connection_id"] for item in register["sheets"]}) == 26
    assert len({item["drawing_number"] for item in register["sheets"]}) == 26
    assert len({item["path"] for item in register["sheets"]}) == 26
    part_ids = {part.part_id for part in package.package.parts}
    connection_ids = {
        connection.connection_id for connection in package.package.connections}
    for item in register["sheets"]:
        assert item["connection_id"] in connection_ids
        assert set(item["part_ids"]) <= part_ids
        assert item["citations"]


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m25_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True, connection_review_sheets=True)
    second = _build_m25_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True, connection_review_sheets=True)
    assert first[0].as_mapping() == second[0].as_mapping()
    assert first[1].manifest["counts"] == second[1].manifest["counts"]
    assert [item["sha256"] for item in first[1].manifest["artifacts"]] == [
        item["sha256"] for item in second[1].manifest["artifacts"]]


def test_unrelated_dirty_work_is_unchanged():
    assert DIRTY_BASELINE.is_file()
    baseline = json.loads(DIRTY_BASELINE.read_text())
    assert baseline["file_count"] == len(baseline["files"])
    assert baseline["file_count"] > 0
    for relative, digest in baseline["files"].items():
        path = REPO / relative
        assert path.is_file(), f"pre-existing file disappeared: {relative}"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == digest, f"pre-existing file changed: {relative}"
