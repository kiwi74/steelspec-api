"""M1.56G — OPERATIONAL SOURCE ADMISSION AND IMMUTABLE EVIDENCE PROVENANCE.

Adversarial proofs for the safety corrections identified by M1.56F.  The operational D32/S102
record is admitted against the A006 registry and remains fabrication-refused.  A complete
synthetic fixture exercises the successful D path but can never become operational.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://component-evidence.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "component-evidence-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.component_evidence import (  # noqa: E402
    APPROVAL_APPROVED_FOR_FABRICATION,
    APPROVAL_NOT_APPROVED,
    CLASS_AMBIGUOUS_OR_CONFLICTED,
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_NOT_STATED,
    CLASS_REQUIRES_ENGINEER_CONFIRMATION,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    COMPONENT_EVIDENCE_SCHEMA,
    COMPONENT_EVIDENCE_VERSION,
    COMPONENT_REFUSED_APPROVAL_MISSING,
    COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING,
    COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE,
    COMPONENT_REFUSED_FABRICATION_MARK_MISSING,
    COMPONENT_REFUSED_FABRICATION_NOT_READY,
    COMPONENT_REFUSED_HOLE_CENTRES_MISSING,
    COMPONENT_REFUSED_HOLE_DIAMETER_MISSING,
    COMPONENT_REFUSED_MATERIAL_GRADE_MISSING,
    COMPONENT_REFUSED_PROVENANCE_MISSING,
    COMPONENT_REFUSED_QUANTITY_MISSING,
    COMPONENT_REFUSED_RECORD_CHANGED,
    COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED,
    COMPONENT_REFUSED_SOURCE_NOT_ADMITTED,
    COMPONENT_REFUSED_SOURCE_ROLE,
    COMPONENT_REFUSED_SOURCE_UNREGISTERED,
    COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL,
    COMPONENT_REFUSED_WELD_EVIDENCE_MISSING,
    COMPONENT_REFUSED_WELD_PROVENANCE_MISSING,
    COMPONENT_REVIEW_STATEMENT,
    EVIDENCE_SCOPE_OPERATIONAL,
    EVIDENCE_SCOPE_SYNTHETIC_FIXTURE,
    GATE_A_VALID,
    GATE_B_SUFFICIENT,
    GATE_C_REVIEW_ALLOWED,
    GATE_C_REVIEW_ALLOWED_INCOMPLETE,
    GATE_D_FABRICATION_READY_SYNTHETIC_FIXTURE,
    GATE_D_FABRICATION_REFUSED,
    WELD_STATUS_NO_WELD_CONFIRMED,
    ApprovalEvidence,
    ComponentEvidence,
    ComponentEvidenceRefused,
    ComponentIdentity,
    ComponentSource,
    EvidenceValue,
    FieldSource,
    OperationalSourceAdmission,
    SyntheticFixtureAdmission,
    WeldEvidence,
    admit_component_source,
    admit_operational_record,
    as_synthetic_fixture,
    assess_fabrication_ready,
    assess_geometry,
    assess_review_drawing,
    component_evidence_dict,
    d32_evidence,
    missing_evidence,
    record_fingerprint,
    require_operational_fabrication_ready,
    review_record,
    validate_evidence,
    write_review_artifact,
    write_review_record,
)
from app.cad_engine.source_address import SourceAddress  # noqa: E402

REVIEW_DATE = datetime.date(2026, 11, 3)
SYNTHETIC_HASH = "a" * 64
SYNTHETIC_SOURCE_ID = "synthetic-source"
FABS_SOURCE_ID = "a006-comparison-fabs"
FABS_HASH = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"


def _synthetic_source(field: str, *, interpretation=None, scope_limitation=None):
    return FieldSource(
        source_id=SYNTHETIC_SOURCE_ID,
        document_sha256=SYNTHETIC_HASH,
        drawing_number="SYN-1",
        page_number=1,
        revision="A",
        field=field,
        detail_reference="SYN-D32",
        interpretation=interpretation,
        scope_limitation=scope_limitation,
    )


def _ev(value, field, classification=CLASS_EXPLICITLY_SUPPORTED, *, source=None, note=None):
    if source is None and classification in (
            CLASS_EXPLICITLY_SUPPORTED, CLASS_SUPPORTED_WITH_SCOPE_LIMITATION):
        source = _synthetic_source(field)
    return EvidenceValue(
        value=value, classification=classification, source=source, note=note)


def _synthetic_identity(mark=None):
    return ComponentIdentity(
        component_id="SYNTHETIC-CLEAT-001",
        description="cleat",
        kind="CLEAT",
        source_fabrication_mark=(
            mark if mark is not None else _ev("SYN-010", "source_fabrication_mark")),
    )


def _synthetic_unadmitted(**overrides) -> ComponentEvidence:
    record = ComponentEvidence(
        schema=COMPONENT_EVIDENCE_SCHEMA,
        version=COMPONENT_EVIDENCE_VERSION,
        admission=None,
        identity=_synthetic_identity(),
        source=ComponentSource(
            document_name="SYNTHETIC FIXTURE — NOT A REAL SOURCE",
            document_sha256=SYNTHETIC_HASH,
            page_count=1,
            address=SourceAddress(
                drawing_id=SYNTHETIC_SOURCE_ID,
                page_number=1,
                detail_reference="SYN-D32",
                document_sha256=SYNTHETIC_HASH,
                drawing_number="SYN-1",
                revision="A",
            ),
        ),
        outline_length_mm=_ev(150.0, "outline_length_mm"),
        outline_width_mm=_ev(80.0, "outline_width_mm"),
        outline_thickness_mm=_ev(6.0, "outline_thickness_mm"),
        hole_count=_ev(2, "hole_count"),
        hole_diameter_mm=_ev(22.0, "hole_diameter_mm"),
        hole_centres_mm=_ev(((25.0, 40.0), (125.0, 40.0)), "hole_centres_mm"),
        bolt_quantity=_ev(2, "bolt_quantity"),
        bolt_size=_ev("M20", "bolt_size"),
        bolt_grade=_ev("8.8/S", "bolt_grade"),
        associated_members=_ev("200UB30 / 200PFC", "associated_members"),
        material_grade=_ev("300", "material_grade"),
        quantity=_ev(5, "quantity"),
        weld_evidence=WeldEvidence(
            WELD_STATUS_NO_WELD_CONFIRMED, None, _synthetic_source("weld_evidence")),
        approval_status=APPROVAL_APPROVED_FOR_FABRICATION,
        approval_evidence=ApprovalEvidence(
            approver_identity="Synthetic Reviewer",
            approver_role="TEST FIXTURE",
            approval_date="2026-11-03",
            approval_reference="SYN-APPROVAL",
            approval_scope="Synthetic test only",
            source=_synthetic_source("approval_evidence"),
        ),
        component_mark_approval=None,
        notes=("Synthetic fixture for the successful D path only.",),
    )
    if overrides:
        record = dataclasses.replace(record, **overrides)
    return record


def synthetic_complete(**overrides) -> ComponentEvidence:
    return as_synthetic_fixture(
        _synthetic_unadmitted(**overrides), "SYNTHETIC-CLEAT-001")


def _flat_text(path: Path) -> str:
    page = PdfReader(str(path)).pages[0]
    return " ".join((page.extract_text() or "").split())


# ======================================================================================
# 1. D32 is operationally admitted and remains incomplete / refusal
# ======================================================================================
def test_d32_is_admitted_against_the_registered_structural_source():
    record = d32_evidence()
    assert isinstance(record.admission, OperationalSourceAdmission)
    assert record.evidence_scope == EVIDENCE_SCOPE_OPERATIONAL
    admission = admit_component_source(record)
    assert admission.admitted is True
    assert admission.source_id == "a006-design-structural-38958"
    assert admission.document_sha256 == (
        "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
    assert admission.page_count == 13
    assert admission.role == "DESIGN_STRUCTURAL"
    assert validate_evidence(record).status == GATE_A_VALID


def test_d32_field_provenance_is_structured_and_traceable():
    record = d32_evidence()
    for field in (
            "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
            "bolt_quantity", "bolt_size", "bolt_grade", "associated_members"):
        evidence = getattr(record, field)
        assert isinstance(evidence.source, FieldSource), field
        assert evidence.source.source_id == "a006-design-structural-38958"
        assert evidence.source.document_sha256 == record.source.document_sha256
        assert evidence.source.drawing_number == "S401"
        assert evidence.source.page_number == 12
        assert evidence.source.revision == "E"
        assert evidence.source.detail_reference == "32/S102"
        assert evidence.source.field == field
    # The hole count is an interpretation, not a separately printed count.
    assert record.hole_count.classification == CLASS_SUPPORTED_WITH_SCOPE_LIMITATION
    assert record.hole_count.source.interpretation
    assert record.hole_count.source.scope_limitation


def test_d32_unknowns_remain_unknown_and_are_reported():
    record = d32_evidence()
    for field in ("hole_diameter_mm", "material_grade", "quantity"):
        evidence = getattr(record, field)
        assert evidence.value is None
        assert evidence.classification == CLASS_NOT_STATED
        assert evidence.source is None
    assert record.hole_centres_mm.value is None
    assert record.hole_centres_mm.classification == CLASS_REQUIRES_ENGINEER_CONFIRMATION
    assert record.weld_evidence is None
    assert record.approval_evidence is None
    assert record.component_mark_approval is None
    assert record.identity.source_fabrication_mark.value is None
    codes = {item.code for item in missing_evidence(record)}
    for code in (
            COMPONENT_REFUSED_HOLE_DIAMETER_MISSING,
            COMPONENT_REFUSED_HOLE_CENTRES_MISSING,
            COMPONENT_REFUSED_MATERIAL_GRADE_MISSING,
            COMPONENT_REFUSED_QUANTITY_MISSING,
            COMPONENT_REFUSED_WELD_EVIDENCE_MISSING,
            COMPONENT_REFUSED_APPROVAL_MISSING,
            COMPONENT_REFUSED_FABRICATION_MARK_MISSING):
        assert code in codes, code


def test_d32_is_geometry_insufficient_reviewable_and_fabrication_refused():
    record = d32_evidence()
    assert assess_geometry(record).status == "GEOMETRY_INSUFFICIENT"
    assert assess_review_drawing(record).status == GATE_C_REVIEW_ALLOWED_INCOMPLETE
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is False
    assert fabrication.operational is False
    assert fabrication.status == GATE_D_FABRICATION_REFUSED
    with pytest.raises(ComponentEvidenceRefused) as error:
        require_operational_fabrication_ready(record)
    assert error.value.code == COMPONENT_REFUSED_FABRICATION_NOT_READY


def test_post_admission_dataclass_replace_is_refused():
    record = d32_evidence()
    changed = dataclasses.replace(
        record,
        outline_length_mm=EvidenceValue(
            value=151.0, classification=CLASS_EXPLICITLY_SUPPORTED,
            source=record.outline_length_mm.source),
    )
    gate = validate_evidence(changed)
    assert gate.allowed is False
    assert COMPONENT_REFUSED_RECORD_CHANGED in " ".join(gate.reasons)
    assert assess_fabrication_ready(changed).allowed is False


# ======================================================================================
# 2. Synthetic isolation — relabel, hash, unregistered, direct construction
# ======================================================================================
def test_synthetic_fixture_is_useful_but_never_operational():
    record = synthetic_complete()
    assert isinstance(record.admission, SyntheticFixtureAdmission)
    assert record.evidence_scope == EVIDENCE_SCOPE_SYNTHETIC_FIXTURE
    assert validate_evidence(record).allowed is True
    assert assess_geometry(record).status == GATE_B_SUFFICIENT
    assert assess_review_drawing(record).status == GATE_C_REVIEW_ALLOWED
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is True
    assert fabrication.status == GATE_D_FABRICATION_READY_SYNTHETIC_FIXTURE
    assert fabrication.operational is False
    with pytest.raises(ComponentEvidenceRefused) as error:
        require_operational_fabrication_ready(record)
    assert error.value.code == COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL


def test_synthetic_fixture_cannot_be_relabelled_by_scope():
    record = synthetic_complete()
    with pytest.raises(TypeError):
        dataclasses.replace(record, evidence_scope=EVIDENCE_SCOPE_OPERATIONAL)
    unadmitted = dataclasses.replace(record, admission=None)
    with pytest.raises(ComponentEvidenceRefused) as error:
        admit_operational_record(unadmitted)
    assert error.value.code == COMPONENT_REFUSED_SOURCE_NOT_ADMITTED


def test_synthetic_source_hash_cannot_pass_operational_admission():
    unadmitted = _synthetic_unadmitted()
    admission = admit_component_source(unadmitted)
    assert admission.admitted is False
    assert COMPONENT_REFUSED_SOURCE_UNREGISTERED in " ".join(admission.reasons)
    with pytest.raises(ComponentEvidenceRefused):
        admit_operational_record(unadmitted)


def test_synthetic_fixture_admission_objects_cannot_be_constructed_directly():
    with pytest.raises(TypeError):
        OperationalSourceAdmission(
            source_id="a006-design-structural-38958",
            document_sha256="2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
            page_count=13,
            role="DESIGN_STRUCTURAL",
            record_digest="a" * 64,
        )
    with pytest.raises(ValueError):
        OperationalSourceAdmission(
            source_id="a006-design-structural-38958",
            document_sha256="2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
            page_count=13,
            role="DESIGN_STRUCTURAL",
            record_digest="a" * 64,
            _token=object(),
        )


def test_unregistered_source_cannot_pass_operational_admission():
    record = _synthetic_unadmitted()
    bad_source = ComponentSource(
        document_name="unregistered.pdf",
        document_sha256="b" * 64,
        page_count=1,
        address=SourceAddress(
            drawing_id="not-a-registered-source",
            page_number=1,
            detail_reference="X/1",
            document_sha256="b" * 64,
            drawing_number="X",
            revision="A",
        ),
    )
    record = dataclasses.replace(record, source=bad_source)
    admission = admit_component_source(record)
    assert admission.admitted is False
    assert COMPONENT_REFUSED_SOURCE_UNREGISTERED in " ".join(admission.reasons)


def test_comparison_source_cannot_pass_operational_admission():
    record = dataclasses.replace(d32_evidence(), admission=None)
    fabs_source = ComponentSource(
        document_name="FABS.pdf",
        document_sha256=FABS_HASH,
        page_count=51,
        address=SourceAddress(
            drawing_id=FABS_SOURCE_ID,
            page_number=1,
            detail_reference="X",
            document_sha256=FABS_HASH,
            drawing_number="FABS",
            revision="2",
        ),
    )
    record = dataclasses.replace(record, source=fabs_source)
    admission = admit_component_source(record)
    assert admission.admitted is False
    reasons = " ".join(admission.reasons)
    assert COMPONENT_REFUSED_SOURCE_NOT_ADMITTED in reasons or \
        COMPONENT_REFUSED_SOURCE_ROLE in reasons


# ======================================================================================
# 3. Field-level provenance
# ======================================================================================
def test_supported_field_without_provenance_fails_gate_a():
    record = synthetic_complete()
    changed = dataclasses.replace(
        record,
        outline_length_mm=EvidenceValue(
            value=150.0, classification=CLASS_EXPLICITLY_SUPPORTED, source=None),
    )
    gate = validate_evidence(changed)
    assert gate.allowed is False
    reasons = " ".join(gate.reasons)
    assert COMPONENT_REFUSED_PROVENANCE_MISSING in reasons
    assert COMPONENT_REFUSED_RECORD_CHANGED in reasons


def test_scope_limited_field_without_interpretation_fails_admission():
    record = _synthetic_unadmitted(
        hole_count=EvidenceValue(
            value=2, classification=CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
            source=_synthetic_source("hole_count")),
    )
    with pytest.raises(ComponentEvidenceRefused) as error:
        as_synthetic_fixture(record, "SYNTHETIC-CLEAT-001")
    assert COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED in str(error.value)


def test_field_source_for_another_field_is_refused():
    record = synthetic_complete()
    changed = dataclasses.replace(
        record,
        outline_length_mm=EvidenceValue(
            value=150.0, classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_synthetic_source("outline_width_mm")),
    )
    gate = validate_evidence(changed)
    assert gate.allowed is False
    assert "COMPONENT_REFUSED_PROVENANCE_MISMATCH" in " ".join(gate.reasons)


# ======================================================================================
# 4. Approval, fabrication mark, weld
# ======================================================================================
def test_approval_status_string_without_evidence_fails_gate_d():
    record = synthetic_complete(
        approval_status=APPROVAL_APPROVED_FOR_FABRICATION,
        approval_evidence=None,
    )
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is False
    reasons = " ".join(fabrication.reasons)
    assert COMPONENT_REFUSED_APPROVAL_MISSING in reasons
    assert COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE in reasons


def test_approval_evidence_without_provenance_fails_gate_d():
    record = synthetic_complete()
    changed = dataclasses.replace(
        record,
        approval_evidence=ApprovalEvidence(
            approver_identity="Synthetic Reviewer",
            approver_role="TEST FIXTURE",
            approval_date="2026-11-03",
            approval_reference="SYN-APPROVAL",
            approval_scope="Synthetic test only",
            source=None,
        ),
    )
    fabrication = assess_fabrication_ready(changed)
    assert fabrication.allowed is False
    reasons = " ".join(fabrication.reasons)
    assert COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING in reasons
    assert COMPONENT_REFUSED_RECORD_CHANGED in reasons


def test_missing_source_and_component_marks_fail_gate_d():
    record = synthetic_complete(
        identity=_synthetic_identity(
            mark=EvidenceValue(value=None, classification=CLASS_NOT_STATED)),
        component_mark_approval=None,
    )
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is False
    assert COMPONENT_REFUSED_FABRICATION_MARK_MISSING in " ".join(fabrication.reasons)


def test_empty_weld_without_no_weld_confirmation_fails_gate_d():
    record = synthetic_complete(weld_evidence=None)
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is False
    assert COMPONENT_REFUSED_WELD_EVIDENCE_MISSING in " ".join(fabrication.reasons)


def test_weld_evidence_without_provenance_fails_gate_d():
    record = synthetic_complete()
    changed = dataclasses.replace(
        record,
        weld_evidence=WeldEvidence(WELD_STATUS_NO_WELD_CONFIRMED, None, source=None),
    )
    fabrication = assess_fabrication_ready(changed)
    assert fabrication.allowed is False
    assert COMPONENT_REFUSED_WELD_PROVENANCE_MISSING in " ".join(fabrication.reasons)


def test_unsupported_grade_and_quantity_cannot_pass_gate_d():
    record = synthetic_complete(
        material_grade=EvidenceValue(value=None, classification=CLASS_NOT_STATED),
        quantity=EvidenceValue(value=None, classification=CLASS_NOT_STATED),
    )
    assert assess_geometry(record).allowed is True
    assert assess_review_drawing(record).allowed is True
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is False
    reasons = " ".join(fabrication.reasons)
    assert COMPONENT_REFUSED_MATERIAL_GRADE_MISSING in reasons
    assert COMPONENT_REFUSED_QUANTITY_MISSING in reasons


# ======================================================================================
# 5. Review artifact completeness and prominence
# ======================================================================================
def test_b_sufficient_d_refused_review_lists_missing_properties(tmp_path):
    record = synthetic_complete(
        material_grade=EvidenceValue(value=None, classification=CLASS_NOT_STATED),
        quantity=EvidenceValue(value=None, classification=CLASS_NOT_STATED),
    )
    assert assess_geometry(record).allowed is True
    assert assess_fabrication_ready(record).allowed is False
    path = write_review_artifact(record, tmp_path / "B-SUFFICIENT-D-REFUSED.pdf",
                                 date=REVIEW_DATE)
    text = _flat_text(path)
    assert COMPONENT_REVIEW_STATEMENT in text
    assert "MISSING: steel grade" in text
    assert "MISSING: physical quantity" in text
    # B passed, so the reviewed holes are drawn rather than withheld.
    assert "HOLES: 2 × Ø22" in text
    assert "HOLES WITHHELD" not in text


def test_d32_review_artifact_lists_all_missing_facts_and_withholds_holes(tmp_path):
    path = write_review_artifact(d32_evidence(), tmp_path / "D32.pdf", date=REVIEW_DATE)
    assert path.exists() and path.stat().st_size > 0
    assert len(PdfReader(str(path)).pages) == 1
    text = _flat_text(path)
    assert COMPONENT_REVIEW_STATEMENT in text
    assert "INCOMPLETE" in text
    for expected in (
            "MISSING: steel grade",
            "MISSING: physical quantity",
            "MISSING: hole diameter",
            "MISSING: confirmed hole coordinates",
            "MISSING: weld requirement or NO_WELD_CONFIRMED evidence",
            "MISSING: structured approval evidence",
            "MISSING: sourced fabrication mark or approved component mark",
            "SCOPE LIMITATION: hole count",
            "HOLES WITHHELD"):
        assert expected in text, expected
    assert "QTY" in text and "NOT STATED" in text
    assert "S401" in text and "rev E" in text and "page 12" in text
    assert "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7" in text
    assert "HOLE FEATURE" not in text
    assert "Ø" not in text


def test_review_record_json_is_deterministic_and_lists_missing(tmp_path):
    record = d32_evidence()
    path = write_review_record(record, tmp_path / "D32.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload == json.loads(json.dumps(review_record(record), sort_keys=True))
    assert payload["evidence_scope"] == EVIDENCE_SCOPE_OPERATIONAL
    assert payload["fabrication_ready"] is False
    assert payload["statement"] == COMPONENT_REVIEW_STATEMENT
    assert payload["gates"]["A"]["status"] == GATE_A_VALID
    assert payload["gates"]["B"]["status"] == "GEOMETRY_INSUFFICIENT"
    assert payload["gates"]["C"]["status"] == GATE_C_REVIEW_ALLOWED_INCOMPLETE
    assert payload["gates"]["D"]["status"] == GATE_D_FABRICATION_REFUSED
    fields = {item["field"] for item in payload["missing_evidence"]}
    assert {"hole_diameter_mm", "hole_centres_mm", "material_grade", "quantity",
            "weld_evidence", "approval_evidence", "fabrication_mark"} <= fields


def test_d32_quantity_placeholder_never_appears_as_a_quantity(tmp_path):
    path = write_review_artifact(d32_evidence(), tmp_path / "D32-QTY.pdf", date=REVIEW_DATE)
    text = _flat_text(path)
    assert "QTY NOT STATED" in text
    assert "QTY 1" not in text
    payload = component_evidence_dict(d32_evidence())
    assert payload["evidence"]["quantity"]["value"] is None
    assert payload["evidence"]["quantity"]["classification"] == CLASS_NOT_STATED


def test_synthetic_fixture_can_render_a_component_detail(tmp_path):
    path = write_review_artifact(
        synthetic_complete(), tmp_path / "SYNTHETIC-CLEAT-001.pdf", date=REVIEW_DATE)
    text = _flat_text(path)
    assert "SYNTHETIC FIXTURE — COMPONENT DETAIL; NOT A REAL FABRICATION DRAWING" in text
    assert "COMPONENT DETAIL — DEMONSTRATOR" in text
    assert "SYNTHETIC-CLEAT-001" in text
    assert "150X80X6PL" in text
    assert "QTY" in text and "5" in text
    assert "300" in text
    assert "HOLES: 2 × Ø22" in text


# ======================================================================================
# 6. Existing renderer compatibility
# ======================================================================================
def test_existing_component_plate_pdf_still_renders_with_known_quantity(tmp_path):
    from app.cad_engine.connections import build_end_plate_with_holes
    from app.drawing_generator.interface import generate_component_plate_detail_pdf

    solid = build_end_plate_with_holes(
        {"width": 210.0, "height": 130.0, "thickness": 10.0},
        {"diameter": 18.0, "quantity": 4,
         "horizontal_spacing": 150.0, "vertical_spacing": 70.0},
        "PL002",
    )
    path = generate_component_plate_detail_pdf(
        solid, tmp_path / "PL002.pdf",
        mark="PL002", section="130X10FL", length_mm=210.0, quantity=1,
        material="300", revision="A", date=REVIEW_DATE,
    )
    text = _flat_text(path)
    assert "COMP-PL002" in text
    assert "QTY" in text and "1" in text
    assert "HOLES: 4 × Ø18" in text
    assert "4-HOLE PLATE" in text


def test_unknown_quantity_label_is_rendered_not_defaulted(tmp_path):
    from app.cad_engine.connections import build_plate_without_holes
    from app.drawing_generator.interface import generate_component_plate_detail_pdf

    solid = build_plate_without_holes(
        {"width": 150.0, "height": 80.0, "thickness": 6.0}, "TEST")
    path = generate_component_plate_detail_pdf(
        solid, tmp_path / "UNKNOWN-QTY.pdf",
        mark="TEST", section="150X80X6PL", length_mm=150.0,
        quantity=1, quantity_label="NOT STATED",
        incomplete_notes=("MISSING: quantity",), incomplete_source="synthetic test",
        date=REVIEW_DATE,
    )
    text = _flat_text(path)
    assert "QTY" in text and "NOT STATED" in text
    assert "INCOMPLETE" in text


def test_warning_banner_is_drawn_for_an_incomplete_component(tmp_path):
    path = write_review_artifact(d32_evidence(), tmp_path / "D32-BANNER.pdf", date=REVIEW_DATE)
    # The exact banner is present in the artifact text; the renderer draws it in the bold
    # view-title face when warning_banner is supplied.
    assert COMPONENT_REVIEW_STATEMENT in _flat_text(path)


def test_approved_component_mark_can_satisfy_the_fabrication_identity_gate():
    record = synthetic_complete(
        identity=_synthetic_identity(
            mark=EvidenceValue(value=None, classification=CLASS_NOT_STATED)),
        component_mark_approval=ApprovalEvidence(
            approver_identity="Synthetic Reviewer",
            approver_role="TEST FIXTURE",
            approval_date="2026-11-03",
            approval_reference="SYN-MARK-APPROVAL",
            approval_scope="Synthetic SteelSpec mark only",
            source=_synthetic_source("component_mark_approval"),
        ),
    )
    missing = {item.field for item in missing_evidence(record)}
    assert "fabrication_mark" not in missing
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is True
    assert fabrication.operational is False


def test_sourced_required_weld_can_satisfy_the_weld_gate():
    from app.cad_engine.component_evidence import WELD_STATUS_REQUIRED

    record = synthetic_complete(
        weld_evidence=WeldEvidence(
            WELD_STATUS_REQUIRED, "6 mm fillet, all round",
            _synthetic_source("weld_evidence")),
    )
    fabrication = assess_fabrication_ready(record)
    assert fabrication.allowed is True
    assert fabrication.operational is False
