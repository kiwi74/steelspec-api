"""M36 — synthetic tests for original-page verification and feature binding.

These tests use invented, clearly synthetic page evidence.  They exercise the generic
verification contracts and never claim real Sarsfield evidence.  Real-world tests live in
tests/test_real_world_m36_*.py.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine.component_geometry_engine import (
    ComponentContext,
    build_component_geometry,
)
from app.cad_engine.connection_geometry_engine import (
    build_connection_geometry,
)
from app.cad_engine.design_feature_binding import (
    VerifiedComponentBinding,
    VerifiedConnectionBinding,
    VerifiedFastenerGroup,
    VerifiedFeature,
    VerifiedWeld,
    apply_component_binding,
    apply_connection_binding,
)
from app.cad_engine.design_page_verification import (
    ASSOCIATION_UNRESOLVED,
    ASSOCIATION_VERIFIED,
    CONFLICTED,
    DERIVED,
    FACT,
    INFERENCE,
    METHOD_OCR,
    NOT_ESTABLISHED,
    PageIdentity,
    PageVerificationRefused,
    SourceIdentity,
    TextObservation,
    VectorSegment,
    bind_hole_centres,
    bind_leader,
    classify_segments,
    derive_dimension_chain,
    distance_point_to_bbox,
    distance_point_to_line_segment,
    extract_svg_stroke_segments,
    normalise_text,
    overlaps,
    verify_chain_ticks,
    verify_source_identity,
)
from app.cad_engine.geometry_evidence import GeometrySource
from app.drawing_generator.verified_geometry_sheet import (
    render_verified_component_sheet,
)

SOURCE = GeometrySource(
    source_id="synthetic-source", file_name="SYNTHETIC-design.pdf",
    role="DESIGN_STRUCTURAL", drawing_number="S900", revision="A",
    page_number=1, detail_reference="1/S900")


def _page() -> PageIdentity:
    return PageIdentity(
        page_number=1, drawing_number="S900", revision="A",
        page_width_pt=1000.0, page_height_pt=700.0)


def _source() -> SourceIdentity:
    return SourceIdentity(
        source_id="synthetic-source", file_name="SYNTHETIC-design.pdf",
        role="DESIGN_STRUCTURAL", sha256="0" * 64, page_count=1)


def _text(
    text: str, bbox: tuple[float, float, float, float],
    observation_id: str = "T1",
) -> TextObservation:
    return TextObservation(
        observation_id=observation_id, text=text, bbox=bbox,
        method=METHOD_OCR, confidence=90.0, page=_page(),
        source_sha256="0" * 64, status=FACT)


def _segment(
    points: tuple[tuple[float, float], ...], kind: str = "LINE",
) -> VectorSegment:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return VectorSegment(
        segment_id="V1", kind=kind, points=points,
        sbox=(min(xs), min(ys), max(xs), max(ys)), stroke_width=1.0)


def _synthetic_part(**overrides) -> dict:
    source = {
        "source_id": "synthetic-source", "drawing_number": "S900",
        "revision": "A", "page_number": 1, "detail_reference": "1/S900",
        "document_sha256": "0" * 64,
    }

    def entry(field, value, status="A_PRINTED_FACT", admitted=True):
        return {
            "value": value, "status": status, "admitted": admitted,
            "classification": "EXPLICITLY_SUPPORTED", "note": None,
            "source": dict(source, field=field),
        }

    evidence = {
        "outline_length_mm": entry("outline_length_mm", 400),
        "outline_width_mm": entry("outline_width_mm", 200),
        "outline_thickness_mm": entry("outline_thickness_mm", 12),
        "hole_centres_mm": entry(
            "hole_centres_mm", [[50, 50], [350, 50], [50, 150], [350, 150]]),
        "hole_count": entry("hole_count", 4, status="B_DERIVED"),
    }
    row = {
        "part_id": "SS-PT-SYNTH", "source_component_id": "SYN-COMP",
        "description": "SYNTHETIC PLATE", "kind": "PLATE",
        "quantity": None, "missing_fields": [], "connection_ids": [],
        "field_evidence": evidence,
    }
    row.update(overrides)
    return row


def _component():
    return build_component_geometry(
        _synthetic_part(),
        source_files={"synthetic-source": "SYNTHETIC-design.pdf"},
        source_roles={"synthetic-source": "DESIGN_STRUCTURAL"},
        context=ComponentContext(
            component_id="SS-PT-SYNTH", fastener_kind="CHEMICAL_ANCHOR"))


# ======================================================================================
# Source identity and page identity
# ======================================================================================
def test_source_identity_verifies_hash_and_page_count(tmp_path: Path):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"synthetic page")
    import hashlib

    sha = hashlib.sha256(b"synthetic page").hexdigest()
    source = SourceIdentity(
        source_id="s", file_name="source.pdf", role="DESIGN_STRUCTURAL",
        sha256=sha, page_count=1)
    assert verify_source_identity(
        source, path, expected_sha256=sha, expected_page_count=1) == sha
    with pytest.raises(PageVerificationRefused) as error:
        verify_source_identity(
            source, path, expected_sha256="f" * 64, expected_page_count=1)
    assert error.value.code == "SOURCE_SHA_MISMATCH"


def test_page_identity_mismatch_is_refused():
    with pytest.raises(PageVerificationRefused):
        _page().verify(PageIdentity(
            page_number=1, drawing_number="S901", revision="A",
            page_width_pt=1000.0, page_height_pt=700.0))


def test_svg_stroke_extraction_transforms_to_page_points(tmp_path: Path):
    svg = tmp_path / "page.svg"
    svg.write_text(
        '<svg><path stroke="black" stroke-width="1" '
        'transform="matrix(0.5, 0, 0, -0.5, 0, 700)" '
        'd="M 20 100 L 220 100"/></svg>', encoding="utf-8")
    segments = extract_svg_stroke_segments(svg)
    assert len(segments) == 1
    assert segments[0].points == ((10.0, 650.0), (110.0, 650.0))
    assert segments[0].kind == "LINE"


def test_segment_classification():
    hole = VectorSegment(
        segment_id="H", kind="UNCLASSIFIED",
        points=tuple((0.0, 0.0) for _ in range(16)),
        sbox=(0.0, 0.0, 4.3, 4.3), stroke_width=1.0)
    outline = VectorSegment(
        segment_id="O", kind="UNCLASSIFIED",
        points=((0, 0), (100, 0), (100, 50), (0, 50)),
        sbox=(0.0, 0.0, 100.0, 50.0), stroke_width=1.0)
    classified = classify_segments((hole, outline))
    assert classified[0].kind == "HOLE_SYMBOL"
    assert classified[1].kind == "OUTLINE_OR_LEADER"


# ======================================================================================
# Leader binding
# ======================================================================================
def test_leader_binds_only_when_it_starts_at_text_and_touches_one_target():
    text = _text("10mm PL + 4 - M16 CHEMSETS", (100.0, 80.0, 220.0, 95.0))
    leader = _segment(((220.0, 90.0), (240.0, 90.0), (150.0, 120.0)))
    binding = bind_leader(
        leader, leader_id="L1", text_observation=text,
        targets={"PLATE": (120.0, 110.0, 300.0, 200.0)},
        target_tolerance_pt=1.0)
    assert binding.association_status == ASSOCIATION_VERIFIED
    assert binding.target_feature_id == "PLATE"


def test_proximity_alone_is_rejected():
    text = _text("CALLOUT", (0.0, 0.0, 40.0, 10.0))
    leader = _segment(((300.0, 300.0), (250.0, 250.0)))
    binding = bind_leader(
        leader, leader_id="L1", text_observation=text,
        targets={"PLATE": (120.0, 110.0, 300.0, 200.0)})
    assert binding.association_status == ASSOCIATION_UNRESOLVED
    assert binding.target_feature_id is None


def test_ambiguous_leader_targets_remain_unresolved():
    text = _text("CALLOUT", (100.0, 80.0, 220.0, 95.0))
    leader = _segment(((220.0, 90.0), (150.0, 150.0)))
    binding = bind_leader(
        leader, leader_id="L1", text_observation=text,
        targets={
            "A": (120.0, 130.0, 200.0, 180.0),
            "B": (140.0, 140.0, 220.0, 190.0),
        })
    assert binding.association_status == ASSOCIATION_UNRESOLVED
    assert len(binding.candidates) == 2


def test_leader_can_bind_to_overlapping_outlines_by_linework():
    text = _text("WEB CLEAT", (100.0, 80.0, 200.0, 95.0))
    # Arrow tip lies on the cleat's top line but 6 pt below the plate top edge.
    leader = _segment(((200.0, 90.0), (130.0, 130.0)))
    plate_edge = _segment(((100.0, 124.0), (300.0, 124.0)))
    cleat_edge = _segment(((120.0, 130.0), (180.0, 130.0)))
    binding = bind_leader(
        leader, leader_id="L1", text_observation=text,
        targets={
            "PLATE": (100.0, 124.0, 300.0, 250.0),
            "CLEAT": (120.0, 130.0, 180.0, 200.0),
        },
        target_segments={"PLATE": (plate_edge,), "CLEAT": (cleat_edge,)},
        target_tolerance_pt=1.0)
    assert binding.target_feature_id == "CLEAT"
    assert binding.association_status == ASSOCIATION_VERIFIED


def test_distance_helpers():
    assert distance_point_to_bbox((0, 0), (3, 4, 10, 10)) == 5.0
    assert distance_point_to_line_segment(
        (0, 0), (0, 5), (10, 5)) == 5.0
    assert distance_point_to_line_segment(
        (5, 0), (0, 0), (10, 0)) == 0.0


# ======================================================================================
# Dimension chains and hole patterns
# ======================================================================================
def test_dimension_chain_is_derived_from_printed_labels():
    chain = derive_dimension_chain(
        chain_id="H", orientation="HORIZONTAL", labels=(170, 150, 30),
        ticks=(10.0, 60.0, 110.0, 120.0))
    assert chain.total == 350
    assert "170 + 150 + 30 = 350" in chain.calculation
    assert "not a scaled measurement" in chain.calculation
    verify_chain_ticks(
        chain, chain_segments=(
            _segment(((10.0, 10.0), (10.0, 0.0))),
            _segment(((60.0, 10.0), (60.0, 0.0))),
            _segment(((110.0, 10.0), (110.0, 0.0))),
            _segment(((120.0, 10.0), (120.0, 0.0))),
        ))


def test_dimension_chain_rejects_wrong_tick_count_and_non_monotonic_ticks():
    with pytest.raises(PageVerificationRefused) as error:
        derive_dimension_chain(
            chain_id="H", orientation="HORIZONTAL", labels=(170, 150, 30),
            ticks=(10.0, 60.0, 110.0))
    assert error.value.code == "CHAIN_TICK_COUNT_MISMATCH"
    with pytest.raises(PageVerificationRefused):
        derive_dimension_chain(
            chain_id="H", orientation="HORIZONTAL", labels=(170, 150),
            ticks=(10.0, 60.0, 50.0))


def test_verify_chain_ticks_reports_missing_ticks():
    chain = derive_dimension_chain(
        chain_id="H", orientation="HORIZONTAL", labels=(170, 30),
        ticks=(10.0, 60.0, 70.0))
    result = verify_chain_ticks(
        chain, chain_segments=(
            _segment(((10.0, 5.0), (10.0, 0.0))),
            _segment(((60.0, 5.0), (60.0, 0.0))),
        ))
    assert result["verified"] is False
    assert result["missing_ticks"] == [70.0]


def test_hole_centres_use_printed_tick_labels_not_scaled_distance():
    from app.cad_engine.design_page_verification import HoleSymbol

    symbols = (
        HoleSymbol("S1", (10.0, 5.0), (9.0, 4.0, 11.0, 6.0)),
        HoleSymbol("S2", (60.0, 5.0), (59.0, 4.0, 61.0, 6.0)),
    )
    bindings = bind_hole_centres(
        x_ticks=((10.0, 0.0), (60.0, 170.0)),
        y_ticks=((5.0, 40.0),), hole_symbols=symbols)
    assert bindings[0]["centre_mm"] == [0.0, 40.0]
    assert bindings[1]["centre_mm"] == [170.0, 40.0]
    assert all(item["status"] == DERIVED for item in bindings)


def test_misaligned_hole_symbol_is_unresolved():
    from app.cad_engine.design_page_verification import HoleSymbol

    bindings = bind_hole_centres(
        x_ticks=((10.0, 0.0), (60.0, 170.0)),
        y_ticks=((5.0, 40.0),),
        hole_symbols=(HoleSymbol("S1", (35.0, 5.0), (34.0, 4.0, 36.0, 6.0)),))
    assert bindings[0]["status"] == "UNRESOLVED"
    assert bindings[0]["centre_mm"] is None


def test_text_helpers():
    assert normalise_text(" 10mm  PL + 4 ") == "10MM PL + 4"
    assert overlaps((0, 0, 10, 10), (5, 5, 20, 20))
    assert not overlaps((0, 0, 1, 1), (2, 2, 3, 3))


# ======================================================================================
# Verified features and application
# ======================================================================================
def test_verified_feature_contract():
    with pytest.raises(Exception):
        VerifiedFeature(
            entity_type="PART", entity_id="P", field="hole_count",
            value=4, status=DERIVED)
    with pytest.raises(Exception):
        VerifiedFeature(
            entity_type="PART", entity_id="P", field="bolt_grade",
            value="8.8", status=CONFLICTED)
    feature = VerifiedFeature(
        entity_type="PART", entity_id="P", field="bolt_grade", value="8.8",
        status=CONFLICTED, conflict_id="C1", reason="competing readings")
    assert feature.established is False
    assert feature.to_geometry_field(SOURCE).conflict_id == "C1"


def test_apply_component_binding_keeps_missing_diameter_and_conflict():
    component = _component()
    binding = VerifiedComponentBinding(
        component_id="SS-PT-SYNTH", detail_reference="1/S900",
        source_sha256="0" * 64,
        features=(
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_length_mm", value=400, status=DERIVED,
                unit="mm", calculation="200 + 200 = 400 mm"),
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_width_mm", value=200, status=DERIVED,
                unit="mm", calculation="100 + 100 = 200 mm"),
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_thickness_mm", value=12, status=FACT,
                unit="mm"),
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="hole_diameters_mm", value=None,
                status=NOT_ESTABLISHED, unit="mm",
                reason="no diameter printed"),
        ),
        fastener_features=(
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="bolt_grade", value=None, status=CONFLICTED,
                conflict_id="C1", recorded_value="8.8",
                reason="no printed grade"),
        ),
        hole_centres_mm=((50.0, 50.0), (350.0, 50.0),
                         (50.0, 150.0), (350.0, 150.0)),
        hole_centre_derivation="printed chain ticks",
        status="PAGE_VERIFIED",
        observation_refs=("T1",), vector_refs=("V1",))
    verified = apply_component_binding(component, binding, source=SOURCE)
    assert verified.verification_status == "PAGE_VERIFIED"
    assert verified.outline.length.status == DERIVED
    assert verified.outline.length.value == 400
    assert [hole.centre.status for hole in verified.holes] == [DERIVED] * 4
    assert verified.hole_diameters.established is False
    assert verified.fastener_field("bolt_grade").status == CONFLICTED
    assert verified.fastener_field("bolt_grade").established is False


def _synthetic_connection():
    component = _component()
    source = {
        "source_id": "synthetic-source", "drawing_number": "S900",
        "revision": "A", "page_number": 1, "detail_reference": "1/S900",
        "document_sha256": "0" * 64,
    }
    row = {
        "connection_id": "SS-CX-SYNTH", "connection_type": "bolted",
        "detail_reference": "1/S900", "source_id": "synthetic-source",
        "drawing_number_source": "S900", "revision_source": "A",
        "page_number": 1, "part_ids": ["SS-PT-SYNTH"], "connects_members": [],
        "connection_field_evidence": {
            "connection_type": {
                "classification": "FACT", "admitted": True,
                "value": "bolted", "status": "PRINTED"},
            "detail_reference": {
                "classification": "FACT", "admitted": True,
                "value": "1/S900", "status": "PRINTED"},
            "member_association": {
                "classification": "NOT_ESTABLISHED", "admitted": False,
                "value": [], "status": "NOT_ESTABLISHED",
                "statement": "no member applicability printed."},
        },
        "bolt_evidence": [],
        "weld_evidence": [],
    }
    return build_connection_geometry(
        row, components_by_id={component.component_id: component},
        part_rows_by_id={component.component_id: _synthetic_part()},
        source_files={"synthetic-source": "SYNTHETIC-design.pdf"},
        source_roles={"synthetic-source": "DESIGN_STRUCTURAL"})


def test_apply_connection_binding_separates_groups_and_keeps_member_unresolved():
    connection = _synthetic_connection()
    binding = VerifiedConnectionBinding(
        connection_id="SS-CX-SYNTH", detail_reference="1/S900",
        source_sha256="0" * 64,
        features=(
            VerifiedFeature(
                entity_type="CONNECTION", entity_id="SS-CX-SYNTH",
                field="member_association", value=None,
                status=NOT_ESTABLISHED,
                reason="no member applicability printed"),
        ),
        fastener_groups=(
            VerifiedFastenerGroup(
                group_id="G-BOLT", connection_id="SS-CX-SYNTH",
                fastener_kind="BOLT",
                nominal_size=VerifiedFeature(
                    entity_type="FASTENER_GROUP", entity_id="G-BOLT",
                    field="nominal_size", value="M16", status=FACT),
                quantity=VerifiedFeature(
                    entity_type="FASTENER_GROUP", entity_id="G-BOLT",
                    field="quantity", value=2, status=FACT, unit="count"),
                grade=VerifiedFeature(
                    entity_type="FASTENER_GROUP", entity_id="G-BOLT",
                    field="grade", value="8.8/S", status=FACT),
                hole_diameter=VerifiedFeature(
                    entity_type="FASTENER_GROUP", entity_id="G-BOLT",
                    field="hole_diameter_mm", value=None,
                    status=NOT_ESTABLISHED, unit="mm",
                    reason="no diameter printed"),
                positions=(), position_derivation=None,
                part_ids=("SS-PT-SYNTH",), scope="test"),
        ),
        welds=(VerifiedWeld(
            weld_id="W1", connection_id="SS-CX-SYNTH",
            requirement=NOT_ESTABLISHED, weld_type=None, weld_size=None,
            weld_extent=None, weld_location=None,
            association="CONNECTION_PRINTED",
            reason="no weld callout printed"),),
        status="PAGE_VERIFIED")
    verified = apply_connection_binding(connection, binding, source=SOURCE)
    assert verified.verification_status == "PAGE_VERIFIED"
    assert verified.member_association.status == NOT_ESTABLISHED
    assert len(verified.fastener_groups) == 1
    group = verified.fastener_groups[0]
    assert group.fastener_kind == "BOLT"
    assert group.grade.value == "8.8/S"
    assert group.hole_diameter.status == NOT_ESTABLISHED
    assert verified.welds == ()


def test_member_applicability_is_not_inferred_from_nearby_geometry():
    connection = _synthetic_connection()
    assert connection.member_association.status == NOT_ESTABLISHED
    assert connection.interfaces_established is False


# ======================================================================================
# Drawing generation from incomplete geometry
# ======================================================================================
def test_verified_sheet_keeps_banner_and_no_hole_diameter(tmp_path: Path):
    component = _component()
    binding = VerifiedComponentBinding(
        component_id="SS-PT-SYNTH", detail_reference="1/S900",
        source_sha256="0" * 64,
        features=(
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_length_mm", value=400, status=DERIVED,
                unit="mm", calculation="200 + 200 = 400 mm"),
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_width_mm", value=200, status=DERIVED,
                unit="mm", calculation="100 + 100 = 200 mm"),
            VerifiedFeature(
                entity_type="PART", entity_id="SS-PT-SYNTH",
                field="outline_thickness_mm", value=12, status=FACT,
                unit="mm"),
        ),
        fastener_features=(),
        hole_centres_mm=((50.0, 50.0), (350.0, 50.0),
                         (50.0, 150.0), (350.0, 150.0)),
        hole_centre_derivation="printed chain ticks",
        status="PAGE_VERIFIED")
    verified = apply_component_binding(component, binding, source=SOURCE)
    detail = SimpleNamespace(
        page_evidence=SimpleNamespace(
            source=SimpleNamespace(
                file_name="SYNTHETIC-design.pdf", sha256="0" * 64)),
        chains=(), leaders=(),
        weld_verification={
            "detail_has_weld_callout": False,
            "verified_status": NOT_ESTABLISHED,
            "conflict_id": "C-WELD",
            "statement": "no weld callout printed"},
        member_applicability={"status": NOT_ESTABLISHED, "statement": ""})
    path = tmp_path / "verified.pdf"
    render_verified_component_sheet(
        verified, binding, detail, path, package_id="PKG",
        project_id="PROJECT", issue_date=datetime.date(2026, 11, 7),
        drawing_number="SS-DWG-VC-TEST")
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)
    assert "NOT FOR FABRICATION" in text
    assert "PAGE_VERIFIED" in text
    assert "Ø NOT ESTABLISHED" in text
    assert "Ø18" not in text and "Ø20" not in text
