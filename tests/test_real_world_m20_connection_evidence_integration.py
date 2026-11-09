"""M20 — END-TO-END CONNECTION EVIDENCE INTEGRATION.

Focused tests over the real Sarsfield M14–M19 connection evidence and the M19 package. No
database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m20-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m20-integration-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    write_m17_registers,
)
from app.cad_engine.connection_evidence_integration import (  # noqa: E402
    build_m20_result,
    connection_drawing_eligibility_mapping,
    connection_evidence_mapping,
    connection_unresolved_mapping,
    write_m20_registers,
)
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
    write_m19_registers,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    write_m16_registers,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    section_admissions_mapping,
    write_admission_registers,
)
from tests.test_real_world_m13_autonomous_design_evidence_recovery import (  # noqa: E402
    _build_package as _build_m13_package,
)
from tests.test_real_world_m14_evidence_admission import (  # noqa: E402
    _build_m14_package,
    _inputs as _m14_inputs,
)
from tests.test_real_world_m15_member_geometry_material import (  # noqa: E402
    _build_m15_package,
)
from tests.test_real_world_m16_member_occurrence_spatial import (  # noqa: E402
    _build_m16_package,
)
from tests.test_real_world_m18_component_evidence_integration import (  # noqa: E402
    _build_m18_package,
)

REPO = Path(__file__).resolve().parents[1]
M19_PACKAGE = REPO / "artifacts" / "a006-m19-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m20-recovery" /
    "pre-existing-dirty-baseline.json")
BLOCKED_CONNECTION_IDS = {
    "SS-CX-0001", "SS-CX-0022", "SS-CX-0023", "SS-CX-0025", "SS-CX-0026"}
ASSERTED_ASSOCIATIONS = {
    "SS-CX-0003": {"B15"},
    "SS-CX-0004": {"B15"},
    "SS-CX-0007": {"B15"},
    "SS-CX-0008": {"B15"},
    "SS-CX-0013": {"B2"},
    "SS-CX-0014": {"C1"},
    "SS-CX-0020": {"B15", "B16", "B17"},
}


def _build_m20_package(output: Path, *, m14, m15, m16):
    m18_result, m18_package, inventory = _build_m18_package(
        output.parent / f"{output.name}-m18",
        m14=m14[0], admission=m14[1], recovery=m14[2],
        m15_result=m15[0], m16_result=m16[0], m16_package=m16[1])
    m15_result = m15[0]
    m16_result, m16_package = m16
    m19_result = build_m19_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        package_members=m18_package.package.members,
        admission=m14[1],
        m15=m15_result,
        m16=m16_result,
        package_connections=m18_package.package.connections,
        generated_on=DATE.isoformat(),
    )
    m20_result = build_m20_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        package_connections=m18_package.package.connections,
        package_parts=m18_package.package.parts,
        m15=m15_result,
        admission=m14[1],
        m16=m16_result,
        drawing_register=m18_package.drawing_register,
        generated_on=DATE.isoformat(),
    )
    inputs = _m14_inputs()
    output.mkdir(parents=True, exist_ok=True)
    write_admission_registers(output, m14[1])
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m18_result)
    write_m19_registers(output, m19_result)
    write_m20_registers(output, m20_result)
    package = build_project_package(
        "7801b2e5-8991-4283-90cf-731fda82c57d", output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(m14[2])),
        recoveries=(
            tuple(inputs["recoveries"])
            + component_recovery_records(m14[2])),
        connection_applicability=m14[2].connection_applicability(),
        section_admissions=section_admissions_mapping(m14[1]),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m19_result, m20_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m20-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m20-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m20-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m20-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m20(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m20-package") / "package"
    return _build_m20_package(output, m14=m14, m15=m15, m16=m16)


def _records(result):
    return {item.connection_id: item for item in result.connections}


def _schedule(package):
    return {
        row["connection_id"]: row
        for row in package.schedules["connection_schedule"]}


def _bom(package):
    return {row.steel_spec_id: row for row in package.bom}


# ======================================================================================
# 1. Identity and uniqueness
# ======================================================================================
def test_all_26_connections_are_represented_once(m20):
    _, result, package = m20
    connections = package.package.connections
    assert len(connections) == 26
    assert len({item.connection_id for item in connections}) == 26
    assert len(result.connections) == 26
    assert len(_schedule(package)) == 26
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "connection-evidence-register.json").read_text())
    assert register["connection_count"] == 26
    assert len(register["records"]) == 26


# ======================================================================================
# 2. Member association and part linkage
# ======================================================================================
def test_member_association_evidence_is_separate(m20):
    _, result, package = m20
    records = _records(result)
    for connection_id, marks in ASSERTED_ASSOCIATIONS.items():
        record = records[connection_id]
        assert record.member_association["member_marks"] == sorted(marks)
        assert record.member_association["status"] == (
            "PRINTED_AND_ASSERTED_BY_MEMBER")
        assert record.member_association["admitted"] is True
    printed_only = records["SS-CX-0001"]
    assert printed_only.member_association["member_marks"] == ["B1"]
    assert printed_only.member_association["status"] == (
        "PRINTED_MEMBER_MARK_ONLY")
    assert printed_only.member_association["admitted"] is False
    derived = records["SS-CX-0026"]
    assert derived.member_association["member_marks"] == ["B15"]
    assert derived.member_association["status"] == (
        "DERIVED_MEMBER_ASSOCIATION")
    assert derived.member_association["admitted"] is False
    assert result.summary["member_association_count"] == 9
    assert result.summary["asserted_member_association_count"] == 7
    assert result.summary["derived_member_association_count"] == 1
    assert result.summary["no_member_association_count"] == 17


def test_associated_parts_are_carried_separately(m20):
    _, result, _ = m20
    records = _records(result)
    record = records["SS-CX-0011"]
    assert [part["part_id"] for part in record.related_parts] == ["SS-PT-0008"]
    part = record.related_parts[0]
    assert part["outline_width_mm"] == 70
    assert part["outline_thickness_mm"] == 10
    assert part["outline_length_mm"] is None
    record = records["SS-CX-0017"]
    part = record.related_parts[0]
    assert part["part_id"] == "SS-PT-0011"
    assert part["bolt_type"] == "coach screw"
    assert part["bolt_size"] == "M12"
    assert part["bolt_quantity"] == 2


# ======================================================================================
# 3. Plate, bolt, hole and weld separation
# ======================================================================================
def test_plate_geometry_and_supersession_are_preserved(m20):
    _, result, _ = m20
    records = _records(result)
    record = records["SS-CX-0011"]
    plate = record.plates[0]
    assert plate["thickness_mm"] == 13
    assert plate["width_mm"] is None
    assert plate["length_mm"] is None
    assert plate["outline_complete"] is False
    superseded = record.superseded_observations[0]
    assert superseded["field"] == "plate_thickness_mm"
    assert superseded["connection_value"] == 13
    assert superseded["component_value"] == 10
    assert superseded["classification"] == "SUPERSEDED_BY_ADMITTED_COMPONENT"
    record = records["SS-CX-0017"]
    plate = record.plates[0]
    assert plate["width_mm"] == 90
    assert plate["thickness_mm"] == 12
    assert plate["length_mm"] is None
    assert result.summary["plate_complete_count"] == 0
    assert result.summary["component_outline_complete_count"] > 0


def test_bolt_and_hole_fields_are_separate(m20):
    _, result, package = m20
    records = _records(result)
    record = records["SS-CX-0010"]
    bolt = record.bolts[0]
    assert bolt["quantity"] == 2
    assert bolt["nominal_size"] == "M16"
    assert bolt["grade"] == "HD"
    assert bolt["diameter_mm"] is None
    assert bolt["hole_count"] is None
    assert bolt["hole_diameter_mm"] is None
    assert bolt["hole_centres_mm"] is None
    assert bolt["slot_geometry"] is None
    assert record.holes["hole_count"] is None
    assert record.holes["hole_diameter_mm"] is None
    assert record.holes["classification"] == "NOT_ESTABLISHED"
    bom = _bom(package)["SS-CX-0010"] if "SS-CX-0010" in _bom(package) else None
    assert bom is None  # connections are relationships, not BOM physical items


def test_bolt_size_conflict_is_not_promoted(m20):
    _, result, _ = m20
    records = _records(result)
    record = records["SS-CX-0017"]
    assert record.bolts[0]["nominal_size"] == "M45"
    assert record.bolts[0]["classification"] == "UNRESOLVED"
    conflict = record.superseded_observations[0]
    assert conflict["field"] == "bolt_size"
    assert conflict["connection_value"] == "M45"
    assert conflict["component_value"] == "M12"
    assert conflict["classification"] == "CONFLICTED_COMPONENT_EVIDENCE"
    record = records["SS-CX-0006"]
    conflict = record.superseded_observations[0]
    assert conflict["connection_value"] == "M12"
    assert conflict["component_value"] == "M20"
    assert conflict["classification"] == "CONFLICTED_COMPONENT_EVIDENCE"


def test_weld_absence_is_not_no_weld(m20):
    _, result, _ = m20
    records = _records(result)
    record = records["SS-CX-0011"]
    assert record.welds == ()
    welds = record.field_evidence["welds"]
    assert welds["classification"] == "NOT_ESTABLISHED"
    assert welds["status"] == "NOT_STATED"
    assert "not NO_WELD" in welds["statement"]
    plug = records["SS-CX-0004"]
    assert plug.welds[0]["type"] == "plug weld"
    fillet = records["SS-CX-0013"]
    assert fillet.welds[0]["type"] == "fillet"
    assert fillet.welds[0]["size_mm"] == 6


# ======================================================================================
# 4. Applicability, source and cross-revision evidence
# ======================================================================================
def test_design_applicability_is_not_a_fabrication_assembly(m20):
    _, result, package = m20
    assert package.manifest["counts"]["assemblies"] == 0
    for record in result.connections:
        assert record.field_evidence["fabrication_assembly"]["admitted"] is False
        assert record.field_evidence["fabrication_assembly"]["status"] == (
            "DESIGN_RELATIONSHIP_ONLY")
        assert "fabrication_assembly_membership" in record.unresolved_fields


def test_source_detail_and_type_are_carried(m20):
    _, result, _ = m20
    record = _records(result)["SS-CX-0003"]
    assert record.detail_reference == "20/S101"
    assert record.connection_type == "bolted"
    assert record.drawing_number == "S401"
    assert record.page_number == 12
    assert record.revision == "E"
    assert record.evidence_classification == "FACT"
    blocked = _records(result)["SS-CX-0025"]
    assert blocked.detail_reference == "refer engineer detail"
    assert blocked.drawing_eligibility["review_supported"] is False


def test_cross_revision_observations_are_carried(m20):
    _, result, _ = m20
    assert result.summary["cross_revision_count"] == 7
    record = _records(result)["SS-CX-0003"]
    assert record.cross_revision_observations
    observation = record.cross_revision_observations[0]
    assert observation["decision"] == "DRAWING_LOCAL_REVISIONS_NO_MATERIAL_CONFLICT"
    assert observation["member_marks"] == ["B15"]
    assert record.field_evidence["governing_revision"]["admitted"] is True


def test_cross_sheet_observations_are_carried(m20):
    _, result, _ = m20
    assert result.summary["cross_sheet_count"] == 9
    record = _records(result)["SS-CX-0020"]
    assert {item["member_mark"] for item in record.cross_sheet_observations} == {
        "B15", "B16", "B17"}
    for observation in record.cross_sheet_observations:
        assert observation["status"] == "REVIEW_ONLY"
        assert "not applicability evidence" in observation["statement"]


# ======================================================================================
# 5. Schedule and BOM relationships
# ======================================================================================
def test_connection_schedule_carries_evidence(m20):
    _, _, package = m20
    row = _schedule(package)["SS-CX-0017"]
    assert row["plate_evidence"][0]["width_mm"] == 90
    assert row["plate_evidence"][0]["thickness_mm"] == 12
    assert row["bolt_evidence"][0]["nominal_size"] == "M45"
    assert row["bolt_evidence"][0]["diameter_mm"] is None
    assert row["hole_evidence"][0]["hole_diameter_mm"] is None
    assert row["connection_field_evidence"]["holes"]["status"] == "NOT_PRINTED"
    assert row["unresolved_fields"]
    assert row["drawing_eligibility"]["review_supported"] is True
    assert row["member_association_evidence"]["status"] == "NOT_ESTABLISHED"


def test_bom_member_and_part_relationships_are_consistent(m20):
    _, _, package = m20
    bom = _bom(package)
    b15 = next(item for item in package.package.members
               if item.source_mark == "B15")
    member_row = bom[b15.member_id]
    assert set(member_row.connection_ids) == {
        "SS-CX-0003", "SS-CX-0004", "SS-CX-0007", "SS-CX-0008", "SS-CX-0020"}
    part_row = bom["SS-PT-0002"]
    assert set(part_row.connection_ids) == {"SS-CX-0003", "SS-CX-0004"}
    for row in package.bom:
        if row.steel_spec_id.startswith(("SS-M-", "SS-PT-")):
            assert row.connection_ids is not None


# ======================================================================================
# 6. Drawing eligibility and preservation
# ======================================================================================
def test_connection_drawing_eligibility_is_separate(m20):
    _, result, package = m20
    eligibility = connection_drawing_eligibility_mapping(result)
    assert eligibility["summary"] == {
        "review_drawings_supported": 21,
        "fabrication_drawings_supported": 0,
        "blocked": 5,
    }
    blocked = {
        item.connection_id for item in result.connections
        if not item.drawing_eligibility["review_supported"]}
    assert blocked == BLOCKED_CONNECTION_IDS
    for item in result.connections:
        assert item.drawing_eligibility["fabrication_supported"] is False
        assert item.drawing_eligibility["fabrication_reasons"]


def test_connection_and_part_pdfs_are_unchanged(m20):
    _, _, package = m20
    counts = package.manifest["counts"]
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    m19_manifest = json.loads(
        (M19_PACKAGE / "package-manifest.json").read_text())
    m19_pdfs = {
        item["path"]: item["sha256"]
        for item in m19_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m20_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m19_pdfs == m20_pdfs


def test_m18_and_m19_outputs_are_preserved(m20):
    m19_result, _, package = m20
    counts = package.manifest["counts"]
    assert counts["admitted_parts"] == 16
    assert counts["steel_candidate_members"] == 14
    assert counts["assemblies"] == 0
    assert len(package.package.parts) == 16
    assert len(package.package.members) == 14
    assert len(m19_result.members) == 14
    root = Path(package.output_dir) / "registers"
    member_register = json.loads(
        (root / "member-evidence-register.json").read_text())
    assert member_register["member_count"] == 14
    assert (root / "member-drawing-eligibility.json").is_file()


# ======================================================================================
# 7. QA, manifests and preservation
# ======================================================================================
def test_qa_and_unresolved_register_carry_connection_evidence(m20):
    _, _, package = m20
    codes = [item.code for item in package.qa]
    assert codes.count("CONNECTION_EVIDENCE_UNRESOLVED") == 26
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 131
    assert [item["code"] for item in unresolved["records"]].count(
        "CONNECTION_EVIDENCE_UNRESOLVED") == 26
    assert len(package.qa) == 707


def test_connection_unresolved_register_is_machine_readable(m20):
    _, result, package = m20
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "connection-evidence-unresolved.json").read_text())
    assert unresolved["connection_count"] == 26
    assert len(unresolved["records"]) == 26
    record = next(
        item for item in unresolved["records"]
        if item["connection_id"] == "SS-CX-0025")
    assert "hole_geometry" in record["unresolved_fields"]
    assert record["drawing_eligibility"]["review_supported"] is False


def test_manifest_checksums_and_identity(m20):
    _, _, package = m20
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 81
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m19_manifest = json.loads(
        (M19_PACKAGE / "package-manifest.json").read_text())
    assert manifest["package_id"] == m19_manifest["package_id"]


def test_release_gates_are_preserved(m20):
    _, _, package = m20
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_source_register_contains_only_design_sources(m20):
    _, _, package = m20
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "source-revision-register.json").read_text())
    assert len(register["sources"]) == 3
    assert all(item["included"] for item in register["sources"])
    assert {item["role"] for item in register["sources"]} == {
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first_result, first_package = _build_m20_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)[1:]
    second_result, second_package = _build_m20_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)[1:]
    assert first_result.as_mapping() == second_result.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]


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
