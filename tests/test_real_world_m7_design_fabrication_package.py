"""M7 — DESIGN-TO-FABRICATION PACKAGE ENGINE (DESIGN SOURCE ONLY).

Focused, in-memory tests. No database, Storage, model, network or prohibited document is
contacted. The synthetic pages are labelled SYNTHETIC and exercise the engine mechanics;
they are not Sarsfield facts. The tests prove:

  * the engine composes members, connections, parts and assemblies into one model;
  * independent SteelSpec identities are deterministic, unique and namespaced;
  * only evidence-supported outputs are rendered; every blocked output says why;
  * component review drawing and member review sheet use the EXISTING renderers and carry
    NOT FOR FABRICATION / REVIEW marking;
  * ASSY/FAB comparison sources and A006/fabricator identifiers never enter generation;
  * missing or conflicting values are never filled, promoted or overwritten;
  * the package can never report fabrication readiness or engineering approval.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m7-package.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m7-package-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    ASSEMBLY_COMPARISON_SOURCE_ID,
    FABRICATION_COMPARISON_SOURCE_ID,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    ComponentRecovery,
    ReconciliationSource,
)
from app.cad_engine.design_fabrication_package import (  # noqa: E402
    DRAWING_ASSEMBLY,
    DRAWING_ASSEMBLY_SCHEDULE,
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    DRAWING_COMPONENT_REVIEW,
    DRAWING_MEMBER_PART,
    OUTPUT_BLOCKED,
    OUTPUT_GENERATED,
    PACKAGE_STATE_PARTIAL,
    PKG_REFUSED_PROHIBITED_INPUT,
    PKG_REFUSED_OVERWRITE,
    PKG_REFUSED_SUPPLEMENTAL_EVIDENCE,
    SEVERITY_CRITICAL,
    SupplementalFieldEvidence,
    build_design_fabrication_package,
    generate_design_fabrication_package,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    A1,
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
)

DATE = datetime.date(2026, 11, 6)
GRADE_CITATION = (
    "38958_60 Sarsfield Structural drawings.pdf S101 page 4 rev F")
GRADE = SupplementalFieldEvidence(
    evidence_id="SYNTHETIC-EV-B6-GRADE",
    mark="B6",
    field="grade",
    value="300PLUS",
    classification="FACT",
    source_id=STRUCTURAL_DESIGN_SOURCE_ID,
    drawing_number="S101",
    revision="F",
    page_number=4,
    citation=GRADE_CITATION,
    statement="SYNTHETIC: grade 300PLUS is stated on S101 p4 rev F.",
)


def _member(
    mark="B6", section="200PFC", *, length=4000, quantity=2,
    grid="C-D/2", detail="25/S101", assembly="SAR16-ASM-1", member_type="beam",
):
    return {
        "mark": mark,
        "member_type": member_type,
        "section": section,
        "length_mm": length,
        "quantity": quantity,
        "grid_reference": grid,
        "detail_reference": detail,
        "assembly_reference": assembly,
    }


def _connection(detail="25/S101", *, connects=("B6",), plate=None, bolts=None):
    return {
        "detail_reference": detail,
        "grid_reference": None,
        "connects_members": list(connects),
        "connection_type": "bolted",
        "bolts": list(bolts if bolts is not None else [
            {"quantity": 2, "size": "M20", "grade": "8.8/S"}]),
        "plates": list(plate if plate is not None else [{
            "type": "top plate", "thickness_mm": 10,
            "width_mm": 250, "depth_mm": 90}]),
        "welds": [],
        "material": None,
        "confidence": 70,
    }


def _page(number, *, members=(), connections=(), drawing="S101", revision="F"):
    return {
        "page_number": number,
        "drawing_number": drawing,
        "revision": revision,
        "parse_failed": False,
        "raw_members": list(members),
        "raw_connections": list(connections),
    }


def _store(*, member_rows=None, connections=None, extra_entries=()):
    rows = list(member_rows if member_rows is not None else [_member()])
    return build_store([
        {
            "source": STRUCTURAL,
            "document_id": "doc-design",
            "drawing_id": "drawing-design",
            "pages": [
                _page(4, members=rows),
                _page(5, members=rows),
                _page(12, connections=connections if connections is not None else [
                    _connection()]),
            ],
        },
        *extra_entries,
    ])


def _build(store, **kwargs):
    return build_design_fabrication_package(
        PROJECT, repository=store, issue_date=DATE, **kwargs)


def _generate(store, output_dir, **kwargs):
    return generate_design_fabrication_package(
        PROJECT, output_dir, repository=store, issue_date=DATE, **kwargs)


def _pdf_text(path: Path) -> str:
    return " ".join(
        page.extract_text() or "" for page in PdfReader(str(path)).pages)


# ======================================================================================
# 1. Unified model and independent identities
# ======================================================================================
def test_design_evidence_builds_one_unified_partial_package():
    package = _build(_store())

    assert package.state == PACKAGE_STATE_PARTIAL
    assert package.member_count == 1
    assert package.connection_count == 1
    assert package.part_count == 1
    assert package.assembly_count == 1

    member = package.members[0]
    assert member.member_id == "SS-M-0001"
    assert member.source_mark == "B6"
    assert member.section == "200PFC"
    assert member.length_mm == 4000
    assert member.quantity == 2
    assert member.field_classifications["length"] == "FACT"
    assert member.assembly_ids == ("SS-ASM-0001",)

    connection = package.connections[0]
    assert connection.connection_id == "SS-CX-0001"
    assert connection.source_id == STRUCTURAL_DESIGN_SOURCE_ID
    assert connection.part_ids == ("SS-PT-0001",)

    part = package.parts[0]
    assert part.part_id == "SS-PT-0001"
    assert part.source_component_id.startswith("SS-25-S101-")
    assert part.connection_ids == ("SS-CX-0001",)
    assert part.gate_d["allowed"] is False
    assert part.approval_status == "NOT_APPROVED"

    assert package.independent_verification is False
    assert package.engineering_approved is False
    assert package.fabrication_ready is False
    assert package.gate("fabrication_readiness").allowed is False
    assert package.gate("fabrication_readiness").status == "NOT_READY"


def test_independent_identities_are_deterministic_unique_and_namespaced():
    first = _build(_store()).as_mapping()
    second = _build(_store()).as_mapping()
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)

    identifiers = [first["identity"]["package_id"]]
    identifiers += [item["member_id"] for item in first["members"]]
    identifiers += [item["part_id"] for item in first["parts"]]
    identifiers += [item["connection_id"] for item in first["connections"]]
    identifiers += [item["assembly_id"] for item in first["assemblies"]]
    assert len(identifiers) == len(set(identifiers))
    assert all(value.startswith("SS-") for value in identifiers)


def test_architectural_design_evidence_is_admitted_for_members_but_not_components():
    architectural = {
        "source": A1,
        "document_id": "doc-arch",
        "drawing_id": "drawing-arch",
        "pages": [
            _page(6, members=[_member(
                mark="M-ARCH", section="100X10FL", assembly=None)],
                drawing="SYNTHETIC-A1.01"),
            _page(7, members=[_member(
                mark="M-ARCH", section="100X10FL", assembly=None)],
                drawing="SYNTHETIC-A1.01"),
            _page(8, connections=[_connection(
                detail="A1-CONN", connects=("M-ARCH",))],
                drawing="SYNTHETIC-A1.01"),
        ],
    }
    package = _build(_store(extra_entries=[architectural]))

    roles = {item["source_id"]: item["role"]
             for item in package.identity.source_documents}
    assert roles[A1.source_id] == "DESIGN_ARCHITECTURAL"
    assert any(member.source_mark == "M-ARCH" for member in package.members)
    # The component gate admits DESIGN_STRUCTURAL only; an architectural connection
    # never becomes a package part.
    assert all(part.source_id != A1.source_id for part in package.parts)
    assert package.gate("consistency").allowed is True


# ======================================================================================
# 2. Partial generation: missing evidence blocks only its output
# ======================================================================================
def test_missing_member_geometry_blocks_only_the_member_drawing():
    store = _store(member_rows=[_member(length=None, quantity=None, grid=None)])
    package = _build(store)

    member = package.members[0]
    assert member.length_mm is None
    assert member.quantity is None
    assert member.part_drawing_status == OUTPUT_BLOCKED
    assert set(member.missing_fields) >= {"length", "quantity", "grade"}

    # The package itself still exists; the part and schedules are still built.
    assert package.part_count == 1
    assert package.connection_count == 1
    assert package.gate("consistency").allowed is True
    assert package.gate("design_completeness").allowed is False

    codes = {item.code for item in package.unresolved}
    assert "MEMBER_PART_DRAWING_BLOCKED" in codes
    assert "MEMBER_LENGTH_NOT_ESTABLISHED" in codes
    assert package.fabrication_ready is False


def test_unresolved_member_marks_keep_their_evidence_status():
    # Two pages disagree on the section: the register refuses to choose one.
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-design",
        "drawing_id": "drawing-design",
        "pages": [
            _page(4, members=[_member(section="200PFC")]),
            _page(5, members=[_member(section="250PFC")]),
        ],
    }])
    package = _build(store)
    # A conflicted steel mark stays in the model as an explicit UNRESOLVED candidate:
    # no section is chosen, no value is promoted and no drawing is generated.
    assert package.member_count == 1
    member = package.members[0]
    assert member.source_mark == "B6"
    assert member.evidence_status == "UNRESOLVED_DESIGN_EVIDENCE"
    assert member.section is None
    assert member.candidate_sections == ("200PFC", "250PFC")
    assert member.part_drawing_status == OUTPUT_BLOCKED
    assert not any(
        item["source_mark"] == "B6" for item in package.excluded_members)


# ======================================================================================
# 3. Drawing outputs use the existing renderers and never claim fabrication
# ======================================================================================
def test_component_review_drawing_is_generated_with_not_for_fabrication_banner(tmp_path):
    package = _generate(_store(), tmp_path)

    part = package.parts[0]
    assert part.review_drawing_status == OUTPUT_GENERATED
    artifact = next(
        item for item in package.artifacts
        if item.kind == DRAWING_COMPONENT_REVIEW)
    text = _pdf_text(tmp_path / artifact.path)
    assert "NOT FOR FABRICATION" in text
    assert package.fabrication_ready is False


def test_member_review_drawing_requires_a_cited_grade(tmp_path):
    blocked_package = _generate(_store(), tmp_path / "blocked")
    blocked_member = blocked_package.members[0]
    assert blocked_member.grade is None
    assert blocked_member.part_drawing_status == OUTPUT_BLOCKED
    assert not list(
        (tmp_path / "blocked" / "drawings").glob("SS-M-*-review.pdf"))

    package = _generate(_store(), tmp_path / "ready", supplemental_evidence=[GRADE])
    member = package.members[0]
    assert member.grade == "300PLUS"
    assert member.field_classifications["grade"] == "FACT"
    assert member.part_drawing_status == OUTPUT_GENERATED
    artifact = next(
        item for item in package.artifacts
        if item.kind == DRAWING_MEMBER_PART)
    text = _pdf_text(tmp_path / "ready" / artifact.path)
    assert "NOT FOR FABRICATION" in text
    assert "REVIEW" in text
    # Even with every member input present, the package is never fabrication-ready.
    assert package.fabrication_ready is False
    assert package.gate("fabrication_readiness").allowed is False


def test_assembly_drawing_is_blocked_but_an_assembly_schedule_sheet_is_generated(tmp_path):
    package = _generate(_store(), tmp_path)
    assert package.assembly_count == 1
    assembly = package.assemblies[0]
    assert assembly.source_reference == "SAR16-ASM-1"
    assert assembly.drawing_status == OUTPUT_BLOCKED

    assembly_plan = next(
        item for item in package.drawing_plan if item.kind == DRAWING_ASSEMBLY)
    assert assembly_plan.status == DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE
    assert "placement/orientation" in " ".join(assembly_plan.blockers)

    schedule_plan = next(
        item for item in package.drawing_plan
        if item.kind == DRAWING_ASSEMBLY_SCHEDULE)
    assert schedule_plan.status == DRAWING_STATUS_REVIEW_POSSIBLE
    assert schedule_plan.rendered is True
    assert schedule_plan.path is not None
    text = _pdf_text(tmp_path / schedule_plan.path)
    assert "PILOT REVIEW" in text
    assert "NOT FOR CONSTRUCTION" in text


# ======================================================================================
# 4. Prohibited sources and identifiers
# ======================================================================================
def test_fabrication_comparison_documents_never_enter_the_package():
    store = _store(extra_entries=[{
        "source": FABS,
        "document_id": "doc-fabs",
        "drawing_id": "drawing-fabs",
        "pages": [
            _page(44, connections=[_connection(
                detail="FAB-25/S101", plate=[{
                    "type": "end plate", "thickness_mm": 99,
                    "width_mm": 999, "depth_mm": 999}])],
                drawing="FAB-044", revision="2"),
        ],
    }])
    package = _build(store)
    assert all(
        item.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for item in package.connections)
    assert all(
        item.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for item in package.parts)
    assert FABRICATION_COMPARISON_SOURCE_ID not in {
        item["source_id"] for item in package.identity.source_documents}
    assert package.gate("consistency").allowed is True


def test_a006_and_fabricator_identifiers_are_refused_as_input():
    from app.cad_engine.design_fabrication_package import PackageRefused

    with pytest.raises(PackageRefused) as raised:
        _build(_store(), package_reference="A006")
    assert raised.value.code == PKG_REFUSED_PROHIBITED_INPUT

    with pytest.raises(PackageRefused) as raised:
        _build(_store(), package_reference="FAB-ASSEMBLY-01")
    assert raised.value.code == PKG_REFUSED_PROHIBITED_INPUT


def test_a_design_page_naming_a006_never_creates_a_steelspec_assembly():
    store = _store(member_rows=[_member(assembly="A006")])
    package = _build(store)
    assert package.assemblies == ()
    assert any(
        item.code == "PROHIBITED_ASSEMBLY_REFERENCE_IGNORED"
        and item.severity == SEVERITY_CRITICAL
        for item in package.unresolved)
    assert all(
        not assembly.source_reference.upper().startswith("A006")
        for assembly in package.assemblies)


# ======================================================================================
# 5. No unsupported value is filled, promoted or overwritten
# ======================================================================================
def test_supplemental_evidence_never_overrides_an_admitted_value():
    conflicting = SupplementalFieldEvidence(
        evidence_id="SYNTHETIC-EV-B6-LENGTH-CONFLICT",
        mark="B6",
        field="length",
        value=4500,
        classification="FACT",
        source_id=STRUCTURAL_DESIGN_SOURCE_ID,
        drawing_number="S101",
        revision="F",
        page_number=4,
        citation=GRADE_CITATION,
        statement="SYNTHETIC: a conflicting length statement.",
    )
    package = _build(_store(), supplemental_evidence=[conflicting])
    member = package.members[0]
    assert member.length_mm == 4000                      # admitted value preserved
    assert any(
        item.code == "SUPPLEMENTAL_VALUE_CONFLICTS_WITH_ADMITTED_VALUE"
        and item.severity == SEVERITY_CRITICAL
        for item in package.unresolved)


def test_inference_and_unresolved_supplemental_values_are_refused():
    from app.cad_engine.design_fabrication_package import PackageRefused

    inferred = SupplementalFieldEvidence(
        evidence_id="SYNTHETIC-EV-B6-LENGTH-INFERRED",
        mark="B6",
        field="length",
        value=4000,
        classification="INFERENCE",
        source_id=STRUCTURAL_DESIGN_SOURCE_ID,
        drawing_number="S101",
        revision="F",
        page_number=4,
        citation=GRADE_CITATION,
        statement="SYNTHETIC: inferred length.",
    )
    with pytest.raises(PackageRefused) as raised:
        _build(_store(), supplemental_evidence=[inferred])
    assert raised.value.code == PKG_REFUSED_SUPPLEMENTAL_EVIDENCE


def test_missing_holes_material_and_quantity_are_never_invented():
    package = _build(_store())
    part = package.parts[0]
    assert part.hole_count is None
    assert part.hole_diameter_mm is None
    assert part.hole_centres_mm is None
    assert part.material_grade is None
    assert part.quantity is None
    assert part.weld_evidence is None
    assert part.gate_d["allowed"] is False
    assert package.fabrication_ready is False


# ======================================================================================
# 6. Recovered evidence is retained, never silently promoted
# ======================================================================================
def _recovery(*, confidence="MEDIUM", subject_type="ADDITIONAL_COMPONENT"):
    return ComponentRecovery(
        recovery_id="SYNTHETIC-RECOVERY-32",
        subject="32/S102",
        subject_type=subject_type,
        component_ids=(),
        source=ReconciliationSource(
            source_id=STRUCTURAL_DESIGN_SOURCE_ID,
            file_name="38958_60 Sarsfield Structural drawings.pdf",
            drawing_number="S401",
            page_number=12,
            revision="E",
            citation=(
                "38958_60 Sarsfield Structural drawings.pdf S401 page 12 rev E"),
        ),
        original_record={},
        recovered_evidence={"plate": "150x80x6 CLEAT"},
        field_observations=(),
        proposed_reconciliation="Proposed only.",
        confidence=confidence,
        original_preserved=True,
        notes=(),
    )


def test_recovered_evidence_is_retained_and_not_promoted_to_a_part():
    package = _build(_store(), recoveries=[_recovery()])
    assert [item.recovery_id for item in package.recovery_links] == [
        "SYNTHETIC-RECOVERY-32"]
    assert package.recovery_links[0].applied is False
    assert len(package.part_candidates) == 1
    assert package.part_candidates[0].recovery_id == "SYNTHETIC-RECOVERY-32"
    assert package.part_candidates[0].package_status == (
        "STEELSPEC_PART_CANDIDATE_NOT_A_FABRICATED_PART")
    assert all(part.source_component_id != "32/S102" for part in package.parts)
    codes = {item.code for item in package.unresolved}
    assert "ADDITIONAL_COMPONENT_CANDIDATE_NOT_ADMITTED" in codes
    assert "RECOVERY_REPRESENTED_IN_PACKAGE" in codes


# ======================================================================================
# 7. Manifest, traceability and safe repeated generation
# ======================================================================================
def test_manifest_hashes_every_artifact_and_records_design_provenance(tmp_path):
    package = _generate(_store(), tmp_path, supplemental_evidence=[GRADE])
    manifest = json.loads((tmp_path / "manifest.json").read_text())

    assert manifest["schema"] == "steelspec-design-fabrication-package-1"
    assert manifest["package"]["identity"]["package_id"].startswith("SS-PKG-")
    assert manifest["readiness"]["fabrication_ready"] is False
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["release_status"] == "NOT_RELEASED"
    assert manifest["source_provenance"]["prohibited_sources_used"] == []
    assert manifest["source_provenance"]["a006_or_fabricator_identifiers_used"] == []

    documents = manifest["source_provenance"]["documents"]
    assert documents
    assert all(item["role"] in (
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL") for item in documents)
    assert all(
        item["source_id"] != ASSEMBLY_COMPARISON_SOURCE_ID for item in documents)

    for artifact in manifest["package"]["artifacts"]:
        path = tmp_path / artifact["path"]
        assert path.exists(), artifact["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
        assert artifact["byte_size"] == path.stat().st_size

    assert (tmp_path / "unresolved-register.json").exists()
    assert (tmp_path / "schedules" / "member_schedule.csv").exists()
    assert (tmp_path / "schedules" / "plate_schedule.json").exists()
    assert package.artifacts


def test_repeated_generation_refuses_to_overwrite_a_prior_package(tmp_path):
    from app.cad_engine.design_fabrication_package import PackageRefused

    _generate(_store(), tmp_path)
    with pytest.raises(PackageRefused) as raised:
        _generate(_store(), tmp_path)
    assert raised.value.code == PKG_REFUSED_OVERWRITE

    # An explicit overwrite is allowed and preserves the same deterministic model.
    package = _generate(_store(), tmp_path, overwrite=True)
    assert package.identity.package_id.startswith("SS-PKG-")
