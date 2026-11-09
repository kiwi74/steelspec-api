"""DESIGN-SOURCE COMPONENT INVENTORY — design details into the existing component gates.

Focused, in-memory tests. No database, Storage, model or network is contacted. The synthetic
pages are labelled SYNTHETIC; they exercise the intake mechanics and are not A006 facts.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("SUPABASE_URL", "https://design-component.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "design-component-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.design_component_inventory import (  # noqa: E402
    COMPONENT_REFUSED_PLATE_NOT_A_COMPONENT,
    COMPONENT_REFUSED_SOURCE_ADDRESS_INCOMPLETE,
    COMPONENT_REFUSED_SOURCE_NOT_STRUCTURAL,
    PACKAGE_STATUS_BLOCKED,
    design_component_inventory_for_project,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    A1,
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
)

ASSEMBLY = "A006"


def _member(mark="B6", section="250PFC", assembly=None):
    return {
        "mark": mark,
        "member_type": "beam",
        "section": section,
        "quantity": None,
        "length_mm": None,
        "grid_reference": None,
        "detail_reference": None,
        "assembly_reference": assembly,
    }


def _connection(detail, *, plates, bolts=(), connects=()):
    return {
        "detail_reference": detail,
        "grid_reference": None,
        "connects_members": list(connects),
        "connection_type": "bolted",
        "bolts": list(bolts),
        "plates": list(plates),
        "welds": [],
        "material": None,
        "confidence": 70,
    }


def _page(number, *, members=(), connections=(), drawing="S101", rev="F"):
    return {
        "page_number": number,
        "drawing_number": drawing,
        "revision": rev,
        "parse_failed": False,
        "raw_members": list(members),
        "raw_connections": list(connections),
    }


def _store(*, source=STRUCTURAL, members=None, connections=None, drawing="S101", rev="F"):
    return build_store([{
        "source": source,
        "document_id": "doc-design",
        "drawing_id": "drawing-design",
        "pages": [
            _page(4, members=members or [_member()], drawing=drawing, rev=rev),
            _page(5, members=members or [_member()], drawing=drawing, rev=rev),
            _page(12, connections=connections or [], drawing=drawing, rev=rev),
        ],
    }])


def _inventory(store):
    return design_component_inventory_for_project(
        PROJECT, assembly_reference=ASSEMBLY, repository=store)


TOP_PLATE = {
    "type": "top plate",
    "thickness_mm": 10,
    "width_mm": 250,
    "depth_mm": 90,
}
BOLTS = [{"quantity": 2, "size": "M20", "grade": "8.8/S"}]


# ======================================================================================
# 1. A printed plate becomes a component record and runs the existing gates.
# ======================================================================================
def test_a_printed_plate_becomes_an_admitted_component_and_gate_c_review_is_allowed():
    store = _store(connections=[
        _connection("25/S101", plates=[TOP_PLATE], bolts=BOLTS),
    ])
    inventory = _inventory(store)

    assert len(inventory.components) == 1
    component = inventory.components[0]
    assert component.component_id.startswith("SS-25-S101-P12-01")
    assert component.detail_reference == "25/S101"
    assert component.kind == "PLATE"
    assert component.gate_a["allowed"] is True
    assert component.gate_b["allowed"] is False       # holes are not stated
    assert component.gate_c["allowed"] is True        # outline is complete enough to review
    assert component.gate_d["allowed"] is False       # never fabrication-ready
    assert component.evidence_scope == "OPERATIONAL"
    assert "hole_count" in component.missing_fields
    assert "material_grade" in component.missing_fields
    assert "weld_evidence" in component.missing_fields

    assert inventory.admitted_count == 1
    assert inventory.review_allowed_count == 1
    assert inventory.geometry_sufficient_count == 0
    assert inventory.fabrication_ready_count == 0
    assert inventory.package_status == PACKAGE_STATUS_BLOCKED
    assert inventory.fabrication_ready is False
    assert inventory.independent_verification is False
    assert inventory.engineering_approved is False


def test_the_inventory_is_deterministic_and_json_serialisable():
    store = _store(connections=[
        _connection("25/S101", plates=[TOP_PLATE], bolts=BOLTS),
    ])
    first = _inventory(store).as_mapping()
    second = _inventory(store).as_mapping()
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    decoded = json.loads(json.dumps(first))
    assert decoded["schema"] == "steelspec-design-component-inventory-1"
    assert decoded["package_status"] == PACKAGE_STATUS_BLOCKED
    assert decoded["components"][0]["gate_d"]["allowed"] is False


def test_an_incomplete_outline_is_a_refused_review_not_a_fabrication_drawing():
    partial = {"type": "end plate", "thickness_mm": 10, "width_mm": 150,
               "depth_mm": None}
    inventory = _inventory(_store(connections=[
        _connection("20/S101", plates=[partial], bolts=BOLTS),
    ]))
    component = inventory.components[0]
    assert component.gate_a["allowed"] is True
    assert component.gate_c["allowed"] is False
    assert component.gate_d["allowed"] is False
    assert "outline_length_mm" in component.missing_fields
    assert inventory.review_allowed_count == 0


# ======================================================================================
# 2. Refusals: non-structural, incomplete address, no plate.
# ======================================================================================
def test_an_architectural_connection_is_not_a_component_source():
    store = _store(
        source=A1,
        drawing="SYNTHETIC-A1.01", rev="160318",
        connections=[_connection("25/S101", plates=[TOP_PLATE], bolts=BOLTS)],
    )
    inventory = _inventory(store)
    assert inventory.components == ()
    assert {item.code for item in inventory.refused_components} == {
        COMPONENT_REFUSED_SOURCE_NOT_STRUCTURAL}


def test_a_record_without_a_detail_reference_is_refused():
    inventory = _inventory(_store(connections=[
        _connection(None, plates=[TOP_PLATE], bolts=BOLTS),
    ]))
    assert inventory.components == ()
    assert {item.code for item in inventory.refused_components} == {
        COMPONENT_REFUSED_SOURCE_ADDRESS_INCOMPLETE}


def test_a_connection_without_a_plate_is_not_a_component():
    inventory = _inventory(_store(connections=[
        _connection("25/S101", plates=[], bolts=BOLTS),
    ]))
    assert inventory.components == ()
    assert {item.code for item in inventory.refused_components} == {
        COMPONENT_REFUSED_PLATE_NOT_A_COMPONENT}


def test_fabrication_documents_never_enter_the_component_inventory():
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
         "pages": [_page(4, members=[_member()]),
                   _page(5, members=[_member()]),
                   _page(12, connections=[
                       _connection("25/S101", plates=[TOP_PLATE], bolts=BOLTS)])]},
        {"source": FABS, "document_id": "doc-fabs", "drawing_id": "drawing-fabs",
         "pages": [_page(44, connections=[
             _connection("FAB-25", plates=[TOP_PLATE], bolts=BOLTS)],
             drawing="FAB-044", rev="2")]},
    ])
    inventory = _inventory(store)
    assert all(item.citation.file_name != FABS.file_name
               for item in inventory.components)
    assert all(item.citation.file_name != FABS.file_name
               for item in inventory.refused_components)
    assert inventory.fabrication_ready_count == 0


# ======================================================================================
# 3. Multiple printed records and real design evidence.
# ======================================================================================
def test_repeated_plate_records_get_distinct_component_ids():
    inventory = _inventory(_store(connections=[
        _connection("25/S101", plates=[TOP_PLATE, dict(TOP_PLATE)], bolts=BOLTS),
    ]))
    ids = [item.component_id for item in inventory.components]
    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert ids[0].endswith("-01")
    assert ids[1].endswith("-02")


def test_the_real_design_evidence_yields_a_blocked_component_inventory():
    from tests.test_real_world_a006_design_source_extraction import (
        capture_available, design_store, generate,
    )
    if not capture_available():
        pytest.skip("the real design captures are not present")
    inventory = design_component_inventory_for_project(
        "proj-a006-design-m2",
        assembly_reference=ASSEMBLY,
        repository=design_store(),
        generation=generate(),
    )
    assert inventory.components, "the design details print plates"
    assert inventory.admitted_count >= 1
    assert inventory.fabrication_ready_count == 0
    assert inventory.package_status == PACKAGE_STATUS_BLOCKED
    assert inventory.fabrication_ready is False
    assert inventory.engineering_approved is False
    assert inventory.membership_status == "NOT_ASSERTED"
    # Every component is a printed record, not an A006 member/assembly claim.
    assert all(item.citation.role == "DESIGN_STRUCTURAL"
               for item in inventory.components)
    assert all(item.gate_d["allowed"] is False for item in inventory.components)
