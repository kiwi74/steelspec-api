"""M8 — COMPLETE PACKAGE MODEL INTEGRATION.

Focused tests on the real admitted Sarsfield design evidence (structural S100–S402 plus the
two architectural sets A1/A3) and on the 19 M6B recovery records.

No database, Storage, network, secret or prohibited fabrication-side document is used. The
only files opened are the admitted design-source capture artifacts under
`artifacts/a006-design-source-captures/`.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m8-package.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m8-package-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_design_schedule_enrichment import (  # noqa: E402
    load_enrichment,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    FABRICATION_COMPARISON_SOURCE_ID,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_component_recoveries,
)
from app.cad_engine.design_fabrication_package import (  # noqa: E402
    ADDITIONAL_EVIDENCE_STATUS,
    COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED,
    COMPONENT_SEPARATION_SEPARATED,
    DRAWING_COMPONENT_CANDIDATE,
    DRAWING_COMPONENT_REVIEW,
    DRAWING_CONNECTION_REVIEW,
    DRAWING_MEMBER_PART,
    DRAWING_PLANNING_STATUSES,
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
    DRAWING_STATUS_FABRICATION_POSSIBLE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    PART_CANDIDATE_STATUS,
    PART_STATUS_FABRICATION_READY,
    RECOVERY_STATUS_ADDITIONAL_EVIDENCE,
    RECOVERY_STATUS_ATTACHED,
    RECOVERY_STATUS_CANDIDATE,
    RECOVERY_STATUS_GROUPED_UNRESOLVED,
    RECOVERY_STATUS_SEPARATED,
    drawing_status_for_part,
    generate_design_fabrication_package,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.design_fabrication_package import (  # noqa: E402
    build_design_fabrication_package,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = __import__("datetime").date(2026, 11, 6)

STRUCT = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
A1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_ARCHITECTURAL_SOURCE_ID)
A3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_ARCHITECTURAL_SOURCE_ID)

M4_COMPONENT_IDS = {
    "SS-24-S101-P11-01",
    "SS-20-S101-P12-01",
    "SS-25-S101-P12-01",
    "SS-26-S101-P12-01",
    "SS-26-S101-P12-01-OCC02",
    "SS-22-S101-P12-01",
    "SS-23-S101-P12-01",
    "SS-28-S101-P12-01",
    "SS-30-S102-P12-01",
    "SS-34-S102-P12-01",
    "SS-35-S102-P12-01",
    "SS-38-S101-P12-01",
    "SS-41-S101-P13-01",
    "SS-41-S101-P13-02",
}
ADDITIONAL_COMPONENT_RECOVERY_IDS = {
    "M6A-ADD-32-S102",
    "M6A-ADD-36-S102",
    "M6A-ADD-38-B17-END-PLATE",
}
ADDITIONAL_EVIDENCE_RECOVERY_IDS = {
    "M6A-ADD-20-STIFFENER-EA",
    "M6A-ADD-26-STIFFENERS",
    "M6A-ADD-23-ANCHOR-UBAR",
    "M6A-ADD-39-STIFFENER-EA",
}
RECOVERY_IDS = {
    "M6A-COMP-24-S101", "M6A-COMP-20-S101", "M6A-COMP-22-S101",
    "M6A-COMP-23-S101", "M6A-COMP-25-S101", "M6A-COMP-26-S101",
    "M6A-COMP-28-S101", "M6A-COMP-30-S102", "M6A-COMP-34-S102",
    "M6A-COMP-35-S102", "M6A-COMP-38-S101", "M6A-COMP-41-S101",
    *ADDITIONAL_COMPONENT_RECOVERY_IDS, *ADDITIONAL_EVIDENCE_RECOVERY_IDS,
}


def _load(name: str):
    return json.loads((CAPTURES / name).read_text(encoding="utf-8"))


def _pages() -> list[dict]:
    structural = _load("38958_structural_page_extractions.json")
    a1 = {
        page["page_number"]: page
        for page in _load("SAR16_A1_page_extractions_attempt1.json")}
    for page in _load("SAR16_A1_page_extractions_retry.json"):
        a1[page["page_number"]] = page
    return [
        {
            "source": STRUCT, "document_id": "doc-structural",
            "drawing_id": "dr-structural", "set_id": "set-structural",
            "pages": structural,
        },
        {
            "source": A1, "document_id": "doc-a1",
            "drawing_id": "dr-a1", "set_id": "set-a1",
            "pages": [a1[number] for number in sorted(a1)],
        },
        {
            "source": A3, "document_id": "doc-a3",
            "drawing_id": "dr-a3", "set_id": "set-a3",
            "pages": _load("SAR16_A3_page_extractions.json"),
        },
    ]


class _MultiSourceStore:
    """A read-only adapter over the admitted design capture artifacts."""

    def __init__(self) -> None:
        self.documents = _pages()

    def get_project(self, project_id):
        return {"id": project_id}

    def drawing_sets_for_project(self, project_id):
        return [{"id": item["set_id"]} for item in self.documents]

    def drawings_for_drawing_set(self, set_id):
        return [
            {"id": item["drawing_id"], "document_id": item["document_id"]}
            for item in self.documents if item["set_id"] == set_id]

    def page_extraction_captures_for_drawing(self, drawing_id):
        document = next(
            item for item in self.documents
            if item["drawing_id"] == drawing_id)
        return [{
            "drawing_id": drawing_id,
            "drawing_set_id": document["set_id"],
            "page_number": page["page_number"],
            "parse_failed": bool(page.get("parse_failed")),
            "payload": page,
            "captured_at": "2026-11-06T00:00:00+00:00",
            "analysis_run_id": f"m8-{document['document_id']}",
        } for page in document["pages"]]

    def project_documents_for_project(self, project_id):
        return [{
            "id": item["document_id"],
            "content_sha256": item["source"].content_sha256,
            "page_count": item["source"].page_count,
            "revision_label": item["source"].revision_label,
            "storage_path": f"uploads/{item['source'].file_name}",
            "byte_size": item["source"].byte_size,
            "source_format": "PDF",
        } for item in self.documents]


def _recoveries():
    return load_component_recoveries(
        CAPTURES / "a006-design-component-evidence-recoveries.json")


def _build_real():
    return build_design_fabrication_package(
        PROJECT,
        repository=_MultiSourceStore(),
        enrichment=load_enrichment(
            CAPTURES / "a006-design-member-schedule-enrichment.json"),
        location_evidence=load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        geometry_observations=load_geometry_observations(
            CAPTURES / "a006-design-member-geometry-evidence.json"),
        recoveries=_recoveries(),
        issue_date=DATE,
    )


@pytest.fixture(scope="module")
def real_package():
    return _build_real()


# ======================================================================================
# 1. Every M6B recovery is represented
# ======================================================================================
def test_all_19_recoveries_are_represented_in_the_package_model(real_package):
    links = {item.recovery_id: item for item in real_package.recovery_links}
    assert set(links) == RECOVERY_IDS
    assert len(links) == 19
    assert all(item.package_status for item in links.values())
    assert all(item.targets for item in links.values())
    assert all(item.original_preserved for item in links.values())
    assert all(item.field_recoveries for item in links.values())
    assert all(item.original_record is not None for item in links.values())
    assert all(item.recovered_evidence for item in links.values())
    assert all(item.classification in (
        "FACT", "INFERENCE", "UNRESOLVED", "NOT_ESTABLISHED")
        for item in links.values())

    codes = {item.code for item in real_package.unresolved}
    assert "RECOVERY_REPRESENTED_IN_PACKAGE" in codes
    represented = {
        item.subject for item in real_package.unresolved
        if item.code == "RECOVERY_REPRESENTED_IN_PACKAGE"}
    assert represented == RECOVERY_IDS


def test_all_14_original_m4_components_remain_accounted_for(real_package):
    part_component_ids = {
        part.source_component_id for part in real_package.parts}
    assert part_component_ids == M4_COMPONENT_IDS
    assert len(real_package.parts) == 14
    assert all(part.package_status for part in real_package.parts)
    assert all(
        part.source_component_id in M4_COMPONENT_IDS
        for part in real_package.parts)


def test_excluded_comparison_sources_are_identified_but_never_used():
    from tests.test_real_world_a006_source_role_gate import FABS
    from tests.test_real_world_m7_design_fabrication_package import (
        _build,
        _connection,
        _page,
        _store,
    )

    store = _store(extra_entries=[{
        "source": FABS,
        "document_id": "doc-fabs",
        "drawing_id": "drawing-fabs",
        "pages": [_page(
            44, connections=[_connection(detail="FAB-25/S101")],
            drawing="FAB-044", revision="2")],
    }])
    package = _build(store)

    excluded = [
        item for item in package.source_records if not item.included]
    assert excluded
    assert any(
        item.source_id == FABRICATION_COMPARISON_SOURCE_ID
        and item.role == "FABRICATION_COMPARISON"
        and item.exclusion_code
        for item in excluded)
    assert all(
        item.part_citation_count == 0
        and item.member_citation_count == 0
        and item.connection_citation_count == 0
        for item in excluded)
    assert any(
        item.code == "SOURCE_RECORD_EXCLUDED"
        for item in package.unresolved)
    assert all(
        part.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for part in package.parts)
    assert package.gate("consistency").allowed is True


# ======================================================================================
# 2. Additional components and additional evidence
# ======================================================================================
def test_three_additional_component_proposals_are_independent_candidates(real_package):
    candidates = {item.recovery_id: item for item in real_package.part_candidates}
    assert set(candidates) == ADDITIONAL_COMPONENT_RECOVERY_IDS
    assert len(candidates) == 3
    candidate_ids = {item.candidate_id for item in candidates.values()}
    assert candidate_ids == {"SS-PC-0001", "SS-PC-0002", "SS-PC-0003"}
    part_ids = {item.part_id for item in real_package.parts}
    assert not candidate_ids & part_ids
    assert not ({item.source_component_id for item in real_package.parts}
                & {item.recovery_id for item in candidates.values()})
    for candidate in candidates.values():
        assert candidate.package_status == PART_CANDIDATE_STATUS
        assert candidate.fabrication_ready is False
        assert candidate.missing_fields
        assert candidate.source_id == STRUCTURAL_DESIGN_SOURCE_ID
        assert candidate.citation
        assert candidate.confidence == "HIGH"


def test_four_additional_evidence_records_remain_evidence_not_parts(real_package):
    evidence = {
        item.recovery_id: item for item in real_package.additional_evidence}
    assert set(evidence) == ADDITIONAL_EVIDENCE_RECOVERY_IDS
    assert len(evidence) == 4
    candidate_recovery_ids = {
        item.recovery_id for item in real_package.part_candidates}
    assert not set(evidence) & candidate_recovery_ids
    part_ids = {item.part_id for item in real_package.parts}
    for item in evidence.values():
        assert item.package_status == ADDITIONAL_EVIDENCE_STATUS
        assert item.evidence_id.startswith("SS-AE-")
        assert item.evidence_id not in part_ids
        assert item.field_recoveries
        assert item.recovered_evidence

    by_recovery = {item.recovery_id: item for item in evidence.values()}
    assert len(by_recovery["M6A-ADD-20-STIFFENER-EA"].related_part_ids) == 1
    assert len(by_recovery["M6A-ADD-26-STIFFENERS"].related_part_ids) == 2
    assert len(by_recovery["M6A-ADD-23-ANCHOR-UBAR"].related_part_ids) == 1
    assert by_recovery["M6A-ADD-39-STIFFENER-EA"].related_member_marks == ("B14",)


# ======================================================================================
# 3. 26/S101 and 41/S101 identity separation
# ======================================================================================
def test_26_s101_keeps_two_identities_and_an_unresolved_physical_count(real_package):
    parts = {
        part.source_component_id: part for part in real_package.parts
        if part.detail_reference == "26/S101"}
    assert set(parts) == {
        "SS-26-S101-P12-01", "SS-26-S101-P12-01-OCC02"}
    assert parts["SS-26-S101-P12-01"].part_id != (
        parts["SS-26-S101-P12-01-OCC02"].part_id)

    separation = next(
        item for item in real_package.component_separations
        if item.detail_reference == "26/S101")
    assert separation.status == COMPONENT_SEPARATION_PHYSICAL_COUNT_UNRESOLVED
    assert set(separation.part_ids) == {
        parts["SS-26-S101-P12-01"].part_id,
        parts["SS-26-S101-P12-01-OCC02"].part_id}
    assert all(
        item.status == RECOVERY_STATUS_GROUPED_UNRESOLVED
        for item in real_package.part_recoveries
        if item.recovery_id == "M6A-COMP-26-S101")
    codes = {item.code for item in real_package.unresolved}
    assert "COMPONENT_PHYSICAL_COUNT_UNRESOLVED" in codes
    # No physical count is chosen.
    assert all(part.quantity is None for part in parts.values())


def test_41_s101_web_cleat_and_plate_have_own_identities_and_fasteners(real_package):
    parts = {
        part.source_component_id: part for part in real_package.parts
        if part.detail_reference == "41/S101"}
    assert set(parts) == {
        "SS-41-S101-P13-01", "SS-41-S101-P13-02"}
    cleat = parts["SS-41-S101-P13-01"]
    plate = parts["SS-41-S101-P13-02"]
    assert cleat.part_id != plate.part_id
    assert cleat.component_role == "WEB_CLEAT"
    assert plate.component_role == "PLATE"

    recoveries = {
        item.source_component_id: item for item in real_package.part_recoveries
        if item.recovery_id == "M6A-COMP-41-S101"}
    assert recoveries["SS-41-S101-P13-01"].recovered_fasteners == (
        {"description": "2 - M16 8.8/S BOLTS", "grade": "8.8/S",
         "quantity": 2, "size": "M16"},)
    assert recoveries["SS-41-S101-P13-02"].recovered_fasteners == (
        {"description": "4 - M16 8.8 CHEMESETS", "grade": "8.8",
         "quantity": 4, "size": "M16"},)

    separation = next(
        item for item in real_package.component_separations
        if item.detail_reference == "41/S101")
    assert separation.status == COMPONENT_SEPARATION_SEPARATED
    assert set(separation.part_ids) == {cleat.part_id, plate.part_id}
    assert separation.component_roles[cleat.part_id] == "WEB_CLEAT"
    assert separation.component_roles[plate.part_id] == "PLATE"


# ======================================================================================
# 4. Provenance and confidence are preserved
# ======================================================================================
def test_recovery_provenance_confidence_and_original_values_are_preserved(real_package):
    for link in real_package.recovery_links:
        assert link.source_id == STRUCTURAL_DESIGN_SOURCE_ID
        assert link.citation.startswith(
            "38958_60 Sarsfield Structural drawings.pdf")
        assert link.confidence in ("HIGH", "MEDIUM", "LOW", "UNRESOLVED")
        assert link.classification in (
            "FACT", "INFERENCE", "UNRESOLVED", "NOT_ESTABLISHED")
        assert link.original_record
        assert link.recovered_evidence

    for item in real_package.part_recoveries:
        assert item.m4_original_values["source_component_id"] == (
            item.source_component_id)
        assert item.original_values
        assert item.recovered_evidence
        assert item.confidence == "HIGH"
        assert item.citation
        assert item.source_id == STRUCTURAL_DESIGN_SOURCE_ID


def test_every_part_recovery_is_attached_to_a_distinct_part_identity(real_package):
    pairs = {(item.part_id, item.recovery_id) for item in real_package.part_recoveries}
    assert len(pairs) == len(real_package.part_recoveries) == 14
    part_ids = {part.part_id for part in real_package.parts}
    assert all(item.part_id in part_ids for item in real_package.part_recoveries)
    for item in real_package.part_recoveries:
        assert item.status in (
            RECOVERY_STATUS_ATTACHED,
            RECOVERY_STATUS_SEPARATED,
            RECOVERY_STATUS_GROUPED_UNRESOLVED,
            "PACKAGE_RECOVERY_RETAINED_NOT_PROMOTED")


# ======================================================================================
# 5. Structural vs architectural source authority
# ======================================================================================
def test_architectural_evidence_is_retained_without_structural_component_authority(
    real_package,
):
    records = {item.source_id: item for item in real_package.source_records}
    assert set(records) == {
        A1_ARCHITECTURAL_SOURCE_ID,
        A3_ARCHITECTURAL_SOURCE_ID,
        STRUCTURAL_DESIGN_SOURCE_ID,
    }
    assert records[A1_ARCHITECTURAL_SOURCE_ID].role == "DESIGN_ARCHITECTURAL"
    assert records[A3_ARCHITECTURAL_SOURCE_ID].role == "DESIGN_ARCHITECTURAL"
    assert records[STRUCTURAL_DESIGN_SOURCE_ID].role == "DESIGN_STRUCTURAL"
    assert records[A1_ARCHITECTURAL_SOURCE_ID].included is True
    assert records[A3_ARCHITECTURAL_SOURCE_ID].included is True
    assert records[A1_ARCHITECTURAL_SOURCE_ID].structural_component_authority is False
    assert records[A3_ARCHITECTURAL_SOURCE_ID].structural_component_authority is False
    assert records[STRUCTURAL_DESIGN_SOURCE_ID].structural_component_authority is True

    # Architectural sources cited no structural part.
    assert records[A1_ARCHITECTURAL_SOURCE_ID].part_citation_count == 0
    assert records[A3_ARCHITECTURAL_SOURCE_ID].part_citation_count == 0
    assert records[STRUCTURAL_DESIGN_SOURCE_ID].part_citation_count == 14
    assert all(
        part.source_id == STRUCTURAL_DESIGN_SOURCE_ID
        for part in real_package.parts)

    # The architectural connections are retained as connection evidence only.
    architectural_connections = [
        connection for connection in real_package.connections
        if connection.source_id == A3_ARCHITECTURAL_SOURCE_ID]
    assert architectural_connections
    assert all(
        not connection.part_ids for connection in architectural_connections)
    assert real_package.excluded_components
    assert real_package.gate("consistency").allowed is True


def test_duplicate_observations_keep_their_citations(real_package):
    multi = [
        member for member in real_package.members
        if member.observation_count > 1]
    assert multi, "no member carries a repeated observation"
    for member in multi:
        assert member.observation_count == len(member.citations)
        assert len(set(member.citations)) == len(member.citations)
    # Revisions remain distinct in the package, not collapsed to one.
    assert len({
        item.revision_label for item in real_package.source_records
        if item.included}) >= 2


def test_conflicting_revision_applicability_remains_unresolved(real_package):
    codes = {item.code for item in real_package.unresolved}
    assert "REVISION_APPLICABILITY_UNRESOLVED" in codes
    record = next(
        item for item in real_package.unresolved
        if item.code == "REVISION_APPLICABILITY_UNRESOLVED")
    assert record.severity == "CRITICAL"
    assert record.classification == "UNRESOLVED"


# ======================================================================================
# 6. Explicit status and expanded drawing plan
# ======================================================================================
def test_every_model_object_has_an_explicit_package_status(real_package):
    assert all(member.package_status for member in real_package.members)
    assert all(connection.package_status for connection in real_package.connections)
    assert all(part.package_status for part in real_package.parts)
    assert all(link.package_status for link in real_package.recovery_links)
    assert all(item.package_status for item in real_package.part_candidates)
    assert all(item.package_status for item in real_package.additional_evidence)


def test_drawing_plan_covers_every_subject_and_uses_the_four_outcomes(real_package):
    plan = real_package.drawing_plan
    assert all(item.status in DRAWING_PLANNING_STATUSES for item in plan)
    assert all(hasattr(item, "rendered") for item in plan)

    member_subjects = {
        item.subject_id for item in plan if item.kind == DRAWING_MEMBER_PART}
    connection_subjects = {
        item.subject_id for item in plan if item.kind == DRAWING_CONNECTION_REVIEW}
    part_subjects = {
        item.subject_id for item in plan if item.kind == DRAWING_COMPONENT_REVIEW}
    candidate_subjects = {
        item.subject_id for item in plan
        if item.kind == DRAWING_COMPONENT_CANDIDATE}
    assert member_subjects == {item.member_id for item in real_package.members}
    assert connection_subjects == {
        item.connection_id for item in real_package.connections}
    assert part_subjects == {item.part_id for item in real_package.parts}
    assert candidate_subjects == {
        item.candidate_id for item in real_package.part_candidates}

    statuses = {item.status for item in plan}
    assert DRAWING_STATUS_REVIEW_POSSIBLE in statuses
    assert DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE in statuses
    assert DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION in statuses

    # The fourth outcome is reachable and means "possible", never "ready".
    part = next(item for item in real_package.parts if item.gate_c.get("allowed"))
    fabrication_possible = dataclasses.replace(
        part, gate_d={"allowed": True, "status": "FABRICATION_READY"})
    assert drawing_status_for_part(fabrication_possible) == (
        DRAWING_STATUS_FABRICATION_POSSIBLE)
    assert real_package.fabrication_ready is False


def test_review_drawings_are_planned_not_for_fabrication(real_package):
    review = [
        item for item in real_package.drawing_plan
        if item.status == DRAWING_STATUS_REVIEW_POSSIBLE]
    assert review
    assert all(
        item.kind in (DRAWING_COMPONENT_REVIEW, DRAWING_MEMBER_PART)
        for item in review)
    assert real_package.fabrication_ready is False


# ======================================================================================
# 7. No fabrication readiness without evidence and approval
# ======================================================================================
def test_no_fabrication_ready_status_can_be_issued(real_package):
    assert real_package.fabrication_ready is False
    assert real_package.engineering_approved is False
    assert real_package.independent_verification is False
    assert real_package.gate("fabrication_readiness").allowed is False
    assert real_package.gate("fabrication_readiness").status == "NOT_READY"
    assert all(part.package_status != PART_STATUS_FABRICATION_READY
               for part in real_package.parts)
    assert all(not candidate.fabrication_ready
               for candidate in real_package.part_candidates)
    assert any(
        item.code == "ENGINEERING_APPROVAL_ABSENT"
        for item in real_package.unresolved)


# ======================================================================================
# 8. Manifest and unresolved-register completeness
# ======================================================================================
def test_manifest_represents_every_model_array_and_artifact(tmp_path):
    package = generate_design_fabrication_package(
        PROJECT,
        tmp_path,
        repository=_MultiSourceStore(),
        enrichment=load_enrichment(
            CAPTURES / "a006-design-member-schedule-enrichment.json"),
        location_evidence=load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        geometry_observations=load_geometry_observations(
            CAPTURES / "a006-design-member-geometry-evidence.json"),
        recoveries=_recoveries(),
        issue_date=DATE,
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    body = manifest["package"]

    assert manifest["schema"] == "steelspec-design-fabrication-package-1"
    assert manifest["engine_version"] == "2.0.0"
    assert len(body["recovery_links"]) == 19
    assert len(body["part_recoveries"]) == 14
    assert len(body["part_candidates"]) == 3
    assert len(body["additional_evidence"]) == 4
    assert len(body["component_separations"]) == 2
    assert len(body["source_records"]) == 3
    assert body["part_count"] == 14
    assert body["member_count"] == 14

    for artifact in body["artifacts"]:
        path = tmp_path / artifact["path"]
        assert path.exists(), artifact["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]

    rendered = [item for item in body["drawing_plan"] if item["rendered"]]
    assert rendered
    for item in rendered:
        path = tmp_path / item["path"]
        assert path.exists()
        text = " ".join(
            page.extract_text() or "" for page in PdfReader(str(path)).pages)
        assert "NOT FOR FABRICATION" in text

    register = json.loads((tmp_path / "unresolved-register.json").read_text())
    represented = {
        item["subject"] for item in register["records"]
        if item["code"] == "RECOVERY_REPRESENTED_IN_PACKAGE"}
    assert represented == RECOVERY_IDS

    assert manifest["readiness"]["fabrication_ready"] is False
    assert manifest["source_provenance"]["prohibited_sources_used"] == []
    assert manifest["source_provenance"]["a006_or_fabricator_identifiers_used"] == []
    assert package.fabrication_ready is False
