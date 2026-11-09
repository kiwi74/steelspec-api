"""M38 — synthetic tests for source coverage, query reassessment and decision consolidation."""
from __future__ import annotations

import pytest

from app.cad_engine.design_source_coverage import (
    METHOD_EMPTY,
    METHOD_OCR,
    METHOD_TEXT_LAYER,
    PageEvidence,
    SourceDocument,
    build_page_coverage_register,
    classify_page_patterns,
)
from app.cad_engine.m38_query_reassessment import (
    AMBIGUOUS_AT_DETAIL_LEVEL,
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    GENUINELY_ABSENT,
    GLOBAL_PATTERN_ONLY,
    INFERENCE_ONLY,
    RESOLVED_BY_DETAIL_EVIDENCE,
    RESOLVED_BY_EXISTING_FACT,
    build_clarification_register,
    build_decision_register,
    build_detail_evidence,
    reassess_query,
)


def _source(source_id: str = "synthetic-source") -> SourceDocument:
    return SourceDocument(
        source_id=source_id, file_name="SYNTHETIC.pdf",
        path="/synthetic.pdf", role="DESIGN_STRUCTURAL",
        sha256="0" * 64, page_count=1)


def _page(
    text: str, *, page_number: int = 1,
    method: str = METHOD_TEXT_LAYER, source_id: str = "synthetic-source",
) -> PageEvidence:
    words = tuple(
        {"text": word, "bbox_pt": [index * 10.0, 0.0, index * 10.0 + 9.0, 9.0],
         "confidence": None}
        for index, word in enumerate(text.split()))
    return PageEvidence(
        source=_source(source_id), page_number=page_number,
        drawing_number="S900", drawing_title="TEST", revision="A",
        method=method, words=words, text=text, word_count=len(words),
        pattern_hits=classify_page_patterns(words))


def _query(field: str, *, entity_id: str = "SS-PT-X",
           entity_type: str = "PART", detail: str | None = "24/S101",
           conflict_id: str | None = None) -> dict:
    return {
        "entity_type": entity_type, "entity_id": entity_id,
        "field": field, "status": "NOT_ESTABLISHED",
        "category": "ABSENT_FROM_DETAIL", "detail_reference": detail,
        "references": ["synthetic"], "reason": "not printed",
        "required_decision": "Confirm the parameter.",
        "conflict_id": conflict_id, "blocks_fabrication": True,
    }


# ======================================================================================
# Page coverage
# ======================================================================================
def test_page_pattern_classification():
    page = _page(
        "10mm BASE PLATE 4 M12 CHEMSETS DRILL 150 "
        "6mm FILLET WELD ALL ROUND S275 B14 24/S101")
    families = {hit.family for hit in page.pattern_hits}
    assert "dimension" in families
    assert "fastener" in families
    assert "embedment" in families
    assert "weld" in families
    assert "steel_grade" in families
    assert "member_mark" in families
    assert "detail_reference" in families


def test_page_coverage_register_records_every_page():
    pages = (
        _page("10mm BASE PLATE", page_number=1),
        _page("", page_number=2, method=METHOD_EMPTY),
        _page("6mm FILLET WELD", page_number=3, source_id="other"),
    )
    # Normalize the third page's source to a distinct document.
    other = SourceDocument(
        source_id="other", file_name="OTHER.pdf", path="/other.pdf",
        role="DESIGN_ARCHITECTURAL", sha256="1" * 64, page_count=1)
    pages = (pages[0], pages[1], PageEvidence(
        source=other, page_number=3, drawing_number="C-01",
        drawing_title="OTHER", revision="B", method=METHOD_TEXT_LAYER,
        words=pages[2].words, text=pages[2].text,
        word_count=pages[2].word_count, pattern_hits=pages[2].pattern_hits))
    register = build_page_coverage_register(pages)
    assert register["page_count"] == 3
    assert register["source_count"] == 2
    by_source = {item["source_id"]: item for item in register["sources"]}
    assert by_source["synthetic-source"]["pages_covered"] == 2
    assert by_source["synthetic-source"]["empty_pages"] == [2]
    assert by_source["other"]["pages_covered"] == 1


def test_page_methods_distinguish_text_ocr_and_empty():
    pages = (
        _page("some text", page_number=1, method=METHOD_TEXT_LAYER),
        _page("some text", page_number=2, method=METHOD_OCR),
        _page("", page_number=3, method=METHOD_EMPTY),
    )
    register = build_page_coverage_register(pages)
    methods = {item["page_number"]: item["method"] for item in register["pages"]}
    assert methods == {
        1: METHOD_TEXT_LAYER, 2: METHOD_OCR, 3: METHOD_EMPTY}


# ======================================================================================
# Detail evidence
# ======================================================================================
def test_detail_evidence_parses_size_thickness_fastener_weld_embedment():
    register = {
        "details": [{
            "detail_reference": "24/S101",
            "callouts": [
                {"callout_id": "C1", "kind": "SIZE", "page_number": 12,
                 "text": "180x70x8 CLEAT",
                 "parsed": {"length_mm": 180, "width_mm": 70,
                            "thickness_mm": 8, "dimension_form": "LxWxT"},
                 "bbox": [0, 0, 10, 10]},
                {"callout_id": "C2", "kind": "THICKNESS", "page_number": 12,
                 "text": "10mm BASE PLATE",
                 "parsed": {"thickness_mm": 10, "member_type": "BASE PLATE"},
                 "bbox": [0, 0, 10, 10]},
                {"callout_id": "C3", "kind": "FASTENER", "page_number": 12,
                 "text": "2-M12 CHEMSET, 200mm MIN EMBEDMENT",
                 "parsed": {"quantity": 2, "nominal_size": "M12",
                            "grade": "8.8/S", "fastener_type": "CHEMSET"},
                 "bbox": [0, 0, 10, 10]},
                {"callout_id": "C4", "kind": "WELD", "page_number": 12,
                 "text": "6mm FILLET WELD ALL ROUND",
                 "parsed": {"size_mm": 6, "weld_type": "fillet",
                            "extent": "all round"},
                 "bbox": [0, 0, 10, 10]},
            ],
        }],
    }
    evidence = build_detail_evidence(register)["24/S101"]
    fields = {(item.field, item.value) for item in evidence}
    assert ("outline_length_mm", 180) in fields
    assert ("outline_width_mm", 70) in fields
    assert ("outline_thickness_mm", 8) in fields
    assert ("outline_thickness_mm", 10) in fields
    assert ("bolt_quantity", 2) in fields
    assert ("bolt_size", "M12") in fields
    assert ("bolt_grade", "8.8/S") in fields
    assert ("weld_type", "fillet") in fields
    assert ("weld_size", 6) in fields
    assert ("weld_extent", "all round") in fields
    assert ("anchor_embedment_mm", 200) in fields


def test_cast_into_concrete_is_recorded_as_embedment():
    register = {
        "details": [{
            "detail_reference": "23/S101",
            "callouts": [{
                "callout_id": "C1", "kind": "FASTENER", "page_number": 12,
                "text": "2-M16 H.D. BOLTS x 300 LG CAST 230 MIN INTO CONCRETE",
                "parsed": {"quantity": 2, "nominal_size": "M16"},
                "bbox": [0, 0, 10, 10]}],
        }],
    }
    evidence = build_detail_evidence(register)["23/S101"]
    assert any(
        item.field == "anchor_embedment_mm" and item.value == 230
        for item in evidence)


# ======================================================================================
# Query reassessment
# ======================================================================================
def test_query_resolved_by_existing_fact():
    outcome = reassess_query(
        _query("bolt_quantity"),
        detail_evidence={"24/S101": ()},
        recorded={"bolt_quantity": 2},
        detail_entity_count=1,
        family_pages={"quantity": ()},
        entity_pages=set())
    # No detail evidence; the family is empty -> genuinely absent, not resolved.
    assert outcome.category == GENUINELY_ABSENT


def test_query_resolved_by_detail_evidence_for_a_shared_detail():
    from app.cad_engine.m38_query_reassessment import DetailEvidence

    evidence = {
        "28/S101": (
            DetailEvidence(
                detail_reference="28/S101", page_number=12,
                callout_id="C1", kind="EMBEDMENT", field="anchor_embedment_mm",
                value=200, unit="mm", text="200mm MIN EMBEDMENT",
                bbox=(0, 0, 10, 10)),)}
    outcome = reassess_query(
        _query("anchor_embedment_mm", detail="28/S101"),
        detail_evidence=evidence, recorded={}, detail_entity_count=2,
        family_pages={"embedment": ()}, entity_pages=set())
    assert outcome.category == RESOLVED_BY_DETAIL_EVIDENCE
    assert outcome.value == 200


def test_query_ambiguous_at_detail_level_for_entity_specific_field():
    from app.cad_engine.m38_query_reassessment import DetailEvidence

    evidence = {
        "28/S101": (
            DetailEvidence(
                detail_reference="28/S101", page_number=12,
                callout_id="C1", kind="FASTENER", field="bolt_size",
                value="M12", unit=None, text="2-M12", bbox=(0, 0, 10, 10)),)}
    outcome = reassess_query(
        _query("bolt_size", detail="28/S101"),
        detail_evidence=evidence, recorded={}, detail_entity_count=2,
        family_pages={"fastener": ()}, entity_pages=set())
    assert outcome.category == AMBIGUOUS_AT_DETAIL_LEVEL
    assert outcome.value == "M12"


def test_query_with_conflict_is_preserved():
    outcome = reassess_query(
        _query("bolt_grade", conflict_id="C-1"),
        detail_evidence={}, recorded={}, detail_entity_count=1,
        family_pages={}, entity_pages=set())
    assert outcome.category == CONFLICTED
    assert outcome.evidence_refs == ("C-1",)


def test_approval_query_is_approval_required():
    outcome = reassess_query(
        _query("engineering_approval"),
        detail_evidence={}, recorded={}, detail_entity_count=1,
        family_pages={}, entity_pages=set())
    assert outcome.category == ENGINEERING_APPROVAL_REQUIRED


def test_global_pattern_only_when_not_on_entity_page():
    page = _page("6mm FILLET WELD ALL ROUND", page_number=99)
    outcome = reassess_query(
        _query("weld_size"),
        detail_evidence={}, recorded={}, detail_entity_count=1,
        family_pages={"weld": (page,)}, entity_pages=set())
    assert outcome.category == GLOBAL_PATTERN_ONLY


def test_inference_only_when_pattern_is_on_the_entity_page():
    page = _page("6mm FILLET WELD ALL ROUND", page_number=12)
    outcome = reassess_query(
        _query("weld_size"),
        detail_evidence={}, recorded={}, detail_entity_count=1,
        family_pages={"weld": (page,)},
        entity_pages={("synthetic-source", 12)})
    assert outcome.category == INFERENCE_ONLY


def test_genuinely_absent_when_no_pattern_exists():
    outcome = reassess_query(
        _query("hole_diameter_mm"),
        detail_evidence={}, recorded={}, detail_entity_count=1,
        family_pages={}, entity_pages=set())
    assert outcome.category == GENUINELY_ABSENT


# ======================================================================================
# Decision consolidation
# ======================================================================================
def test_decisions_group_shared_fields_and_retain_entities():
    from app.cad_engine.m38_query_reassessment import QueryOutcome

    outcomes = [
        QueryOutcome(_query("interface_face", entity_id="SS-CX-1",
                            entity_type="CONNECTION"), GENUINELY_ABSENT),
        QueryOutcome(_query("interface_face", entity_id="SS-CX-2",
                            entity_type="CONNECTION"), GENUINELY_ABSENT),
        QueryOutcome(_query("interface_orientation", entity_id="SS-CX-1",
                            entity_type="CONNECTION"), GENUINELY_ABSENT),
        QueryOutcome(_query("hole_diameter_mm", entity_id="SS-PT-1"),
                     GENUINELY_ABSENT),
    ]
    decisions = build_decision_register(outcomes)
    by_family = {item.field_family: item for item in decisions}
    assert len(by_family["interface"].affects) == 3
    assert by_family["interface"].decision_id.startswith("M38-DEC-")
    assert by_family["hole_diameter"].blocks_fabrication is True


def test_decisions_keep_conflicts_and_priorities():
    from app.cad_engine.m38_query_reassessment import QueryOutcome

    outcomes = [
        QueryOutcome(_query("bolt_grade", conflict_id="C-1"), CONFLICTED),
        QueryOutcome(_query("engineering_approval"),
                     ENGINEERING_APPROVAL_REQUIRED),
    ]
    decisions = build_decision_register(outcomes)
    statuses = {item.field_family: item.status for item in decisions}
    assert statuses["bolt_grade"] == CONFLICTED
    assert statuses["approval"] == ENGINEERING_APPROVAL_REQUIRED
    clarification = build_clarification_register(decisions)
    assert clarification[0]["rank"] == 1
    assert all(item["blocks_fabrication"] is True for item in clarification)
