"""G1.4 — B17 second-feature generalisation tests.

The fixture is self-contained: it transcribes the G1.1 evidence values and cites the
three admitted design documents.  It does not read the M40/A006/M30 production package.
"""
from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Mapping

import pytest

from app.cad_engine.feature_reconstruction import (
    FEATURE_STATUS_PARTIAL,
    FEATURE_STATUS_PROVISIONAL,
    FeatureReconstruction,
    FeatureReconstructionRefused,
    FeatureRegistry,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.member_geometry_reconstruction import (
    MemberReconstruction,
    reconstruct_member_from_design_evidence,
)
from app.cad_engine.geometry_evidence import GeometrySource
from app.cad_engine.sarsfield_feature_interpretations import (
    B17FeatureAdapter,
    ST2FeatureReconstructor,
    build_default_registry,
    default_sarsfield_design_sources,
)

STRUCT = "38958_60 Sarsfield Structural drawings.pdf"
A1 = "SAR16_construction_A1sheets_160318.pdf"
A3 = "SAR16_construction_A3sheets_160318.pdf"
SID_S = "a006-design-structural-38958"
SID_A1 = "a006-design-architectural-a1-160318"
SID_A3 = "a006-design-architectural-a3-160318"
A1_SHA = "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0"
A3_SHA = "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1"
STRUCT_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


def _evidence() -> dict:
    member = {
        "member_id": "SS-M-0011",
        "source_mark": "B17",
        "section": "250x250x8 SHS",
        "section_profile": {"depth": 250, "width": 250, "wall_thickness": 8},
        "citations": [
            f"{STRUCT} S101 page 4 rev F",
            f"{STRUCT} S401 page 12 rev E",
        ],
        "field_evidence": {
            "section": {
                "value": "250x250x8 SHS",
                "sources": [f"{STRUCT} S101 page 4 rev F"],
            },
            "section_profile": {
                "sources": [f"{STRUCT} S101 page 4 rev F"],
            },
            "connection_detail_references": {
                "value": ["38/S101"],
                "sources": [f"{STRUCT} S401 page 12 rev E"],
            },
            "grid": {
                "value": "J-K",
                "sources": [f"{STRUCT} S101 page 4 rev F"],
            },
            "grade": {
                "statement": "No member grade is printed.",
                "sources": [],
            },
            "material_standard": {
                "value": "NZS 3404",
                "sources": [f"{STRUCT} S001 page 2 rev 05.16"],
            },
        },
        "relationships": [
            {
                "kind": "CONNECTION_MEMBER_RELATIONSHIP",
                "connected_marks": ["B15", "B16"],
                "connection_id": "SS-CX-0020",
            }
        ],
    }
    spatial = {
        "floor_level_context": {
            "value": "FFL 22.900",
            "source": {
                "source_id": SID_S,
                "drawing_number": "S101",
                "page_number": 4,
                "revision": "F",
                "citation": f"{STRUCT} S101 page 4 rev F",
            },
        },
        "graphical_direction": {
            "value": "VERTICAL",
            "source": {
                "source_id": SID_S,
                "drawing_number": "S101",
                "page_number": 4,
                "revision": "F",
                "citation": f"{STRUCT} S101 page 4 rev F",
            },
        },
        "quantity": {"candidates": [{"candidate_physical_occurrences": 1}]},
        "grid_association": {
            "candidates": [
                {
                    "band_spans": [
                        {"span_mm": 2050, "from_grid": "J", "to_grid": "K"}
                    ],
                    "citation": f"{STRUCT} S101 page 4 rev F",
                }
            ]
        },
    }
    return dict(
        member_evidence=member,
        spatial_association=spatial,
        admitted_sources=default_sarsfield_design_sources(),
        section_admission={"member_id": "SS-M-0011"},
        annotation_association=None,
        detail_callout_evidence={
            "value": "38/S401",
            "source_citation": f"{STRUCT} S101 page 4 rev F",
            "text": "38/S401 callout at the B15/B17/B16 group",
        },
        length_candidate={
            "value_mm": 380,
            "source_citation": f"{A3} C-07.11 page 15 rev B",
            "detail": "detail 11",
            "levels": ["+22,880", "+22,500"],
            "calculation": "22,880 - 22,500 = 380 mm",
            "post_label": "250SHS",
            "association_status": "INFERENCE",
        },
        design_grouping_evidence={
            "members": [
                {"mark": "B15", "section": "250UC73"},
                {"mark": "B16", "section": "75x5 SHS"},
                {"mark": "B17", "section": "250x250x8 SHS"},
            ],
            "components": [
                "250x240x10 end plate",
                "6 FWAR",
                "60x8 steel flat-bar balustrade at 100 CRS",
            ],
            "connection_id": "SS-CX-0020",
            "detail": "Detail 38 on S401 page 12 rev E",
            "source_citation": f"{STRUCT} S401 page 12 rev E",
        },
        plan_location_evidence={
            "value": "S101 page 4 rev F",
            "source_citation": f"{STRUCT} S101 page 4 rev F",
            "bbox": [4130, 1300],
            "bbox_coordinate_system": "PAGE_IMAGE_FRAME_UNDECLARED",
            "annotation_id": "OBS-00019",
            "text": "B17",
        },
        grid_span_evidence={
            "span_mm": 2050,
            "from_grid": "J",
            "to_grid": "K",
            "source_citation": f"{A1} C-02.03 page 8 rev C",
        },
        provenance_notes=[],
    )


@pytest.fixture(scope="module")
def member() -> MemberReconstruction:
    return reconstruct_member_from_design_evidence(**_evidence())


@pytest.fixture(scope="module")
def b17(member) -> FeatureReconstruction:
    return B17FeatureAdapter().reconstruct(
        member, admitted_sources=default_sarsfield_design_sources())


def test_b17_wraps_g1_1_without_a_new_evidence_system(b17, member):
    assert b17.overall_status == FEATURE_STATUS_PARTIAL
    assert b17.identity == "B17"
    assert b17.field("member_identity").value == member.member_id
    assert b17.field("member_identity").status == FACT
    assert b17.field("mark").value == "B17"
    assert b17.field("section").value == "250x250x8 SHS"
    assert b17.sources
    source_ids = {source.source_id for source in b17.sources}
    assert source_ids == {SID_S, SID_A1, SID_A3}
    assert b17.trusted_attestation_verification.synthetic_test_only is False


def test_b17_preserves_g1_1_statuses(b17, member):
    expected = {
        "mark": (FACT, True),
        "section": (FACT, True),
        "detail_callout": (FACT, True),
        "actual_detail": (FACT, True),
        "detail_bubble_label": (FACT, True),
        "length": (INFERENCE, False),
        "quantity": (UNRESOLVED, False),
        "member_type": (CONFLICTED, False),
        "grade": (NOT_ESTABLISHED, False),
        "start": (NOT_ESTABLISHED, False),
        "end": (NOT_ESTABLISHED, False),
        "design_grouping": (FACT, True),
        "material_standard": (FACT, True),
        "fabrication_orientation": (NOT_ESTABLISHED, False),
        "fabrication_assembly": (NOT_ESTABLISHED, False),
    }
    for name, (status, admitted) in expected.items():
        field = b17.field(name)
        assert field.status == status, name
        assert field.admitted is admitted, name
    assert b17.field("detail_callout").value == "38/S401"
    assert b17.field("actual_detail").value == "Detail 38 on S401 page 12 rev E"
    assert b17.field("detail_bubble_label").value == "38/S101"
    assert b17.field("material_standard").annotations["is_material_grade"] is False
    assert b17.field("design_grouping").annotations["fabrication_assembly"] is False


def test_b17_380_candidate_is_inference_only(b17):
    length = b17.field("length")
    assert length.value == 380.0
    assert length.status == INFERENCE
    assert length.admitted is False
    assert length.geometry.calculation == "22,880 - 22,500 = 380 mm"
    derivation = next(
        item for item in b17.derivations
        if item.derivation_id == "B17-D-length-candidate")
    assert derivation.field == "length"
    assert derivation.role == "CANDIDATE_ONLY"
    assert derivation.status == INFERENCE
    assert derivation.fabrication_use == "PROHIBITED"
    assert b17.field("fabrication_assembly").status == NOT_ESTABLISHED


def test_b17_member_type_conflict_is_preserved(b17):
    member_type = b17.field("member_type")
    assert member_type.status == CONFLICTED
    assert member_type.admitted is False
    assert member_type.conflicts


def test_b17_sources_are_only_the_three_design_documents(b17):
    for source in b17.sources:
        assert source.document_sha256 in (STRUCT_SHA, A1_SHA, A3_SHA)
        assert "m40" not in source.file_name.lower()
        assert "a006-m30" not in source.file_name.lower()
    assert set(default_sarsfield_design_sources()) == {SID_S, SID_A1, SID_A3}


def test_b17_approval_levels_are_false(b17):
    assert b17.approval_record_validation.record_validated is False
    assert b17.verification_evidence_validation.verification_evidence_validated is False
    assert b17.trusted_attestation_verification.trusted_attestation_verified is False
    permission = b17.fabrication_permission
    assert permission.fabrication_permission_granted is False
    assert permission.cad_permitted is False
    assert permission.fabrication_package_permitted is False
    assert permission.context == "PRODUCTION"
    assert b17.completeness.reconstruction_complete is False
    assert "TEST-APPROVAL" not in repr(b17.as_mapping())


def test_b17_adapter_accepts_no_trust_inputs():
    signature = inspect.signature(B17FeatureAdapter.reconstruct)
    assert set(signature.parameters) == {"self", "evidence", "admitted_sources"}
    for name in ("trust_verifier", "attestation", "approval", "authenticity"):
        assert name not in signature.parameters


def test_same_registry_interface_handles_st2_b17_and_provisional(member):
    registry = build_default_registry()
    st2 = registry.reconstruct(
        "EXTERNAL_STAIR_ASSEMBLY",
        admitted_sources=default_sarsfield_design_sources())
    b17 = registry.reconstruct(
        "STEEL_MEMBER", member,
        admitted_sources=default_sarsfield_design_sources())
    provisional = registry.reconstruct(
        "UNREGISTERED_MEMBER_TYPE",
        {"mark": "B6", "section": "250PFC",
         "source": _source_for_b6(), "feature_type": "BEAM"},
        admitted_sources=default_sarsfield_design_sources())
    for result in (st2, b17, provisional):
        assert isinstance(result, FeatureReconstruction)
        assert hasattr(result, "fields")
        assert hasattr(result, "completeness")
        assert hasattr(result, "approval_record_validation")
        assert hasattr(result, "verification_evidence_validation")
        assert hasattr(result, "trusted_attestation_verification")
        assert hasattr(result, "fabrication_permission")
        assert result.fabrication_permission.fabrication_permission_granted is False
    assert st2.feature_type == "EXTERNAL_STAIR_ASSEMBLY"
    assert b17.feature_type == "STEEL_MEMBER"
    assert provisional.feature_type == "UNCLASSIFIED"
    assert provisional.overall_status == FEATURE_STATUS_PROVISIONAL


def _source_for_b6():
    from app.cad_engine.geometry_evidence import GeometrySource
    row = default_sarsfield_design_sources()[SID_S]
    return GeometrySource(
        source_id=SID_S, file_name=row["file_name"], role=row["role"],
        drawing_number="S101", page_number=4, revision="F",
        document_sha256=row["sha256"])


def test_b17_determinism(member):
    first = B17FeatureAdapter().reconstruct(
        member, admitted_sources=default_sarsfield_design_sources())
    second = B17FeatureAdapter().reconstruct(
        member, admitted_sources=default_sarsfield_design_sources())
    assert first.feature_id == second.feature_id
    assert first.as_mapping() == second.as_mapping()


def test_b17_mapping_cannot_be_used_as_fabrication_permission(b17):
    mapping = b17.as_mapping()
    assert "ready" not in mapping
    assert mapping["completeness"]["reconstruction_complete"] is False
    assert mapping["fabrication_permission"][
        "fabrication_permission_granted"] is False
    assert mapping["downstream_contract"][
        "reconstruction_complete_is_not_fabrication_permission"] is True


# --------------------------------------------------------------------------------------
# Source-admission bypass corrections
# --------------------------------------------------------------------------------------
def _valid_source(member: MemberReconstruction) -> dict:
    return next(
        dict(source) for source in member.sources
        if isinstance(source, Mapping) and source.get("source_id"))


def _with_member_source(member: MemberReconstruction, source) -> MemberReconstruction:
    return dataclasses.replace(
        member, sources=tuple(member.sources) + (source,))


def _with_field_source(member: MemberReconstruction, source) -> MemberReconstruction:
    fields = []
    injected = False
    for field in member.fields:
        if not injected and field.source:
            fields.append(dataclasses.replace(field, sources=(source,)))
            injected = True
        else:
            fields.append(field)
    assert injected
    return dataclasses.replace(member, fields=tuple(fields))


def _assert_b17_refused(member: MemberReconstruction, code: str):
    with pytest.raises(FeatureReconstructionRefused) as exc:
        B17FeatureAdapter().reconstruct(
            member, admitted_sources=default_sarsfield_design_sources())
    assert exc.value.code == code


def test_b17_rejects_prohibited_fabrication_side_source(member):
    bad = {
        "source_id": "a006-comparison-assy",
        "file_name": "ASSY.pdf",
        "role": "DESIGN_STRUCTURAL",
        "sha256": "a" * 64,
        "citation": "ASSY.pdf S999 page 1 rev A",
    }
    _assert_b17_refused(_with_member_source(member, bad), "PROHIBITED_SOURCE")
    _assert_b17_refused(_with_field_source(member, bad), "PROHIBITED_SOURCE")


def test_b17_rejects_unknown_source(member):
    bad = {
        "source_id": "unknown-source",
        "file_name": "unknown.pdf",
        "role": "DESIGN_STRUCTURAL",
        "sha256": "a" * 64,
        "citation": "unknown.pdf S101 page 4 rev F",
    }
    _assert_b17_refused(_with_member_source(member, bad), "SOURCE_NOT_ADMITTED")


def test_b17_rejects_mismatched_sha(member):
    bad = _valid_source(member)
    bad.pop("document_sha256", None)
    bad["sha256"] = "b" * 64
    _assert_b17_refused(_with_member_source(member, bad), "SOURCE_SHA_MISMATCH")


def test_b17_rejects_non_design_source_role(member):
    bad = _valid_source(member)
    bad["role"] = "FABRICATION"
    _assert_b17_refused(
        _with_member_source(member, bad), "SOURCE_ROLE_NOT_ADMITTED")


def test_b17_rejects_source_without_sha(member):
    bad = _valid_source(member)
    bad.pop("sha256", None)
    bad.pop("document_sha256", None)
    _assert_b17_refused(
        _with_member_source(member, bad), "B17_SOURCE_SHA_REQUIRED")


def test_b17_rejects_geometry_source_with_mismatched_sha(member):
    source = GeometrySource(
        source_id=SID_S,
        file_name=default_sarsfield_design_sources()[SID_S]["file_name"],
        role=default_sarsfield_design_sources()[SID_S]["role"],
        drawing_number="S101", page_number=4, revision="F",
        document_sha256="b" * 64)
    _assert_b17_refused(
        _with_member_source(member, source), "SOURCE_SHA_MISMATCH")


def test_b17_rejects_unrelated_member_identity(member):
    unrelated = dataclasses.replace(
        member, member_id="SS-M-9999", mark="B99")
    _assert_b17_refused(unrelated, "B17_IDENTITY_MISMATCH")


def test_b17_valid_member_sources_still_pass(member):
    result = B17FeatureAdapter().reconstruct(
        member, admitted_sources=default_sarsfield_design_sources())
    assert result.identity == "B17"
    assert result.completeness.reconstruction_complete is False
    assert result.fabrication_permission.fabrication_permission_granted is False
