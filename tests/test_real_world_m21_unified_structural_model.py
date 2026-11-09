"""M21 — UNIFIED STRUCTURAL RELATIONSHIP AND ASSEMBLY MODEL.

Focused tests over the real Sarsfield M18–M20 package and M11 member relationships. No
database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m21-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m21-integration-placeholder-not-a-credential")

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
    connection_evidence_mapping,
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
from app.cad_engine.member_geometry_reconstruction import (  # noqa: E402
    build_project_spatial_model,
    reconstruct_relationships_and_assemblies,
    recover_member_geometry,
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
from app.cad_engine.unified_structural_model import (  # noqa: E402
    assembly_register_mapping,
    build_m21_result,
    node_relationship_mapping,
    structural_evidence_mapping,
    write_m21_registers,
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
M20_PACKAGE = REPO / "artifacts" / "a006-m20-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m21-recovery" /
    "pre-existing-dirty-baseline.json")
MEMBER_IDS = {
    "B14": "SS-M-0001", "B2": "SS-M-0002", "B5": "SS-M-0003",
    "B7": "SS-M-0004", "B8": "SS-M-0005", "C2": "SS-M-0006",
    "B1": "SS-M-0007", "B12": "SS-M-0008", "B15": "SS-M-0009",
    "B16": "SS-M-0010", "B17": "SS-M-0011", "B3": "SS-M-0012",
    "B6": "SS-M-0013", "C1": "SS-M-0014",
}


def _build_m21_package(output: Path, *, m14, m15, m16):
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
    reconstruction = recover_member_geometry(m18_package.package)
    spatial = build_project_spatial_model(
        reconstruction,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(m14[2])))
    m11 = reconstruct_relationships_and_assemblies(
        m18_package.package, reconstruction,
        location_evidence=inputs["location"], spatial_model=spatial)
    m21_result = build_m21_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        package_members=m18_package.package.members,
        package_parts=m18_package.package.parts,
        m20_result=m20_result,
        m11_relationships=m11,
        m19_result=m19_result,
        drawing_register=m18_package.drawing_register,
        package_assemblies=m18_package.package.assemblies,
        generated_on=DATE.isoformat(),
    )
    output.mkdir(parents=True, exist_ok=True)
    write_admission_registers(output, m14[1])
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m18_result)
    write_m19_registers(output, m19_result)
    write_m20_registers(output, m20_result)
    write_m21_registers(output, m21_result)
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
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m19_result, m20_result, m21_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m21-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m21-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m21-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m21-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m21(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m21-package") / "package"
    return _build_m21_package(output, m14=m14, m15=m15, m16=m16)


def _nodes(result):
    return {item.node_id: item for item in result.nodes}


def _relationships(result):
    return {item.relationship_id: item for item in result.relationships}


def _bom(package):
    return {row.steel_spec_id: row for row in package.bom}


# ======================================================================================
# 1. Graph identity and integrity
# ======================================================================================
def test_all_identities_are_represented_exactly_once(m21):
    _, _, result, package = m21
    assert len(result.nodes) == 56
    assert len({item.node_id for item in result.nodes}) == 56
    assert result.summary["member_count"] == 14
    assert result.summary["part_count"] == 16
    assert result.summary["connection_count"] == 26
    assert len(package.package.members) == 14
    assert len(package.package.parts) == 16
    assert len(package.package.connections) == 26


def test_every_relationship_endpoint_exists(m21):
    _, _, result, _ = m21
    node_ids = {item.node_id for item in result.nodes}
    assert result.relationships
    for relationship in result.relationships:
        assert relationship.source_node_id in node_ids
        assert relationship.target_node_id in node_ids
        assert relationship.source_node_id != relationship.target_node_id


def test_no_duplicate_or_contradictory_relationships(m21):
    _, _, result, _ = m21
    keys = [
        (item.source_node_id, item.target_node_id, item.relationship_type)
        for item in result.relationships]
    assert len(keys) == len(set(keys))
    assert result.summary["duplicate_relationship_count"] == 0
    assert result.summary["contradictory_relationship_count"] == 0


# ======================================================================================
# 2. Relationship classifications and provenance
# ======================================================================================
def test_relationship_classifications_and_counts(m21):
    _, _, result, _ = m21
    assert len(result.relationships) == 38
    assert result.summary["established_relationship_count"] == 35
    assert result.summary["unresolved_relationship_count"] == 3
    assert result.summary["classification_counts"] == {
        "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}
    assert result.summary["relationship_type_counts"] == {
        "CONNECTION_ASSOCIATED_TO_MEMBER": 11,
        "CONNECTION_ASSOCIATED_TO_PART": 20,
        "CONNECTION_BOLTED": 3,
        "DETAIL_ASSOCIATION_AT_B8": 1,
        "DETAIL_CALLOUT_AT_B8": 1,
        "LABELED_IN_SAME_DETAIL_GROUP": 2,
    }


def test_member_member_relationships_are_carried(m21):
    _, _, result, _ = m21
    relationships = _relationships(result)
    assert relationships["SS-REL-2D99F53E27"].classification == "UNRESOLVED"
    assert relationships["SS-REL-6291EFDC7C"].classification == "UNRESOLVED"
    assert relationships["SS-REL-FB6709E033"].classification == "FACT"
    assert relationships["SS-REL-FB6709E033"].confidence == "HIGH"
    assert relationships["SS-REL-FB6709E033"].source_citation
    assert relationships["SS-REL-FC5DFB69BC"].relationship_type == (
        "CONNECTION_BOLTED")


def test_connection_member_associations_are_carried(m21):
    _, _, result, _ = m21
    edges = [
        item for item in result.relationships
        if item.relationship_type == "CONNECTION_ASSOCIATED_TO_MEMBER"]
    assert len(edges) == 11
    asserted = [
        item for item in edges if item.classification == "FACT"]
    derived = [
        item for item in edges if item.classification == "DERIVED"]
    unresolved = [
        item for item in edges if item.classification == "UNRESOLVED"]
    assert len(asserted) == 9
    assert len(derived) == 1
    assert len(unresolved) == 1
    assert derived[0].source_node_id == "SS-CX-0026"
    assert derived[0].target_node_id == MEMBER_IDS["B15"]
    assert unresolved[0].source_node_id == "SS-CX-0001"
    assert unresolved[0].target_node_id == MEMBER_IDS["B1"]


def test_connection_part_associations_are_carried(m21):
    _, _, result, _ = m21
    edges = [
        item for item in result.relationships
        if item.relationship_type == "CONNECTION_ASSOCIATED_TO_PART"]
    assert len(edges) == 20
    assert all(item.classification == "FACT" for item in edges)
    targets = {item.target_node_id for item in edges}
    assert len(targets) == 16


def test_source_provenance_is_complete(m21):
    _, _, result, _ = m21
    assert result.summary["provenance_complete_node_count"] == 56
    assert result.summary["provenance_complete_relationship_count"] == 38
    for node in result.nodes:
        assert node.source_citation
    for relationship in result.relationships:
        assert relationship.source_citation
        assert relationship.evidence


# ======================================================================================
# 3. Assembly separation
# ======================================================================================
def test_design_grouping_is_not_promoted_to_an_assembly(m21):
    _, _, result, package = m21
    assert len(result.design_groupings) == 1
    assert len(result.assembly_candidates) == 1
    assert len(result.confirmed_assemblies) == 0
    candidate = result.assembly_candidates[0]
    assert candidate.candidate_id == "SS-ASC-0001"
    assert candidate.candidate_type == "DESIGN_GROUPING_ASSEMBLY_CANDIDATE"
    assert candidate.member_marks == ("B15", "B16", "B17")
    assert candidate.membership_classification == "FACT"
    assert candidate.geometry_status == "UNRESOLVED"
    assert candidate.confirmed is False
    assert "design grouping is not a fabrication assembly" in candidate.blockers
    assert package.package.assemblies == ()
    assert package.manifest["counts"]["assemblies"] == 0
    assert package.manifest["counts"]["assembly_drawing_pdfs"] == 0


def test_unassociated_identities_are_reported(m21):
    _, _, result, _ = m21
    assert result.summary["unassociated_member_count"] == 7
    assert result.summary["unassociated_part_count"] == 0
    assert result.summary["unassociated_connection_count"] == 7
    incident: set[str] = set()
    for relationship in result.relationships:
        incident.add(relationship.source_node_id)
        incident.add(relationship.target_node_id)
    for node in result.nodes:
        if node.node_type == "PART":
            assert node.node_id in incident


# ======================================================================================
# 4. Registers, BOM and package integration
# ======================================================================================
def test_relationship_and_assembly_registers_are_written(m21):
    _, _, result, package = m21
    root = Path(package.output_dir) / "registers"
    relationship_path = root / "structural-relationship-register.json"
    assembly_path = root / "assembly-reconstruction-register.json"
    assert relationship_path.is_file()
    assert assembly_path.is_file()
    relationship = json.loads(relationship_path.read_text())
    assert relationship["node_count"] == 56
    assert relationship["relationship_count"] == 38
    assert len(relationship["nodes"]) == 56
    assert len(relationship["relationships"]) == 38
    assembly = json.loads(assembly_path.read_text())
    assert assembly["design_grouping_count"] == 1
    assert assembly["assembly_candidate_count"] == 1
    assert assembly["confirmed_assembly_count"] == 0
    assert assembly_register_mapping(result)["confirmed_assembly_count"] == 0


def test_bom_rows_carry_relationship_ids(m21):
    _, _, result, package = m21
    bom = _bom(package)
    mapping = node_relationship_mapping(result)
    b15 = bom[MEMBER_IDS["B15"]]
    assert b15.relationship_ids
    assert set(b15.relationship_ids) == set(mapping[MEMBER_IDS["B15"]])
    part = bom["SS-PT-0002"]
    assert part.relationship_ids
    assert set(part.relationship_ids) == set(mapping["SS-PT-0002"])
    for row in package.bom:
        if row.steel_spec_id.startswith(("SS-M-", "SS-PT-")):
            assert row.relationship_ids is not None


def test_drawing_register_carries_relationship_ids(m21):
    _, _, result, package = m21
    mapping = node_relationship_mapping(result)
    entries = {
        item.related_identity: item for item in package.drawing_register}
    assert set(entries[MEMBER_IDS["B15"]].relationship_ids) == set(
        mapping[MEMBER_IDS["B15"]])
    assert entries["SS-CX-0003"].relationship_ids
    assert set(entries["SS-PT-0002"].relationship_ids) == set(
        mapping["SS-PT-0002"])


def test_m18_m19_m20_outputs_are_preserved(m21):
    _, _, result, package = m21
    counts = package.manifest["counts"]
    assert counts["admitted_parts"] == 16
    assert counts["steel_candidate_members"] == 14
    assert counts["connections"] == 26
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    root = Path(package.output_dir) / "registers"
    assert (root / "member-evidence-register.json").is_file()
    assert (root / "connection-evidence-register.json").is_file()


# ======================================================================================
# 5. QA, manifest and preservation
# ======================================================================================
def test_qa_and_unresolved_register_carry_the_graph(m21):
    _, _, result, package = m21
    codes = [item.code for item in package.qa]
    assert codes.count("STRUCTURAL_RELATIONSHIP_UNRESOLVED") == 3
    assert codes.count("ASSEMBLY_CANDIDATE_UNRESOLVED") == 1
    assert len(package.qa) == 711
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 135
    assert [item["code"] for item in unresolved["records"]].count(
        "STRUCTURAL_RELATIONSHIP_UNRESOLVED") == 3
    assert [item["code"] for item in unresolved["records"]].count(
        "ASSEMBLY_CANDIDATE_UNRESOLVED") == 1


def test_manifest_checksums_and_identity(m21):
    _, _, _, package = m21
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 83
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m20_manifest = json.loads(
        (M20_PACKAGE / "package-manifest.json").read_text())
    m20_pdfs = {
        item["path"]: item["sha256"]
        for item in m20_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m21_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m20_pdfs == m21_pdfs
    assert manifest["package_id"] == m20_manifest["package_id"]


def test_release_gates_are_preserved(m21):
    _, _, _, package = m21
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_drawing_eligibility_counts_are_unchanged(m21):
    _, _, result, _ = m21
    assert result.summary["part_drawing_entries"] == 16
    assert result.summary["part_drawing_pdfs"] == 6
    assert result.summary["member_drawing_entries"] == 14
    assert result.summary["member_drawing_pdfs"] == 0
    assert result.summary["connection_drawing_entries"] == 26
    assert result.summary["connection_drawing_pdfs"] == 21
    assert result.summary["assembly_drawing_entries"] == 0
    assert result.summary["assembly_drawing_pdfs"] == 0


def test_source_register_contains_only_design_sources(m21):
    _, _, _, package = m21
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "source-revision-register.json").read_text())
    assert len(register["sources"]) == 3
    assert {item["role"] for item in register["sources"]} == {
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m21_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)
    second = _build_m21_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)
    assert first[2].as_mapping() == second[2].as_mapping()
    assert first[3].manifest["counts"] == second[3].manifest["counts"]
    assert [item["sha256"] for item in first[3].manifest["artifacts"]] == [
        item["sha256"] for item in second[3].manifest["artifacts"]]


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
