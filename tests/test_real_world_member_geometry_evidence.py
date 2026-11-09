"""M5 — DESIGN-SOURCE MEMBER GEOMETRY AND SPATIAL EVIDENCE.

Focused, in-memory tests. No database, Storage, model or network is contacted. Synthetic
observations are labelled SYNTHETIC; they exercise the evidence mechanics and are not
Sarsfield facts.
"""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://member-geometry.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "member-geometry-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.cad_engine.member_geometry_evidence as geometry_module  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    DIRECTNESS_DRAWING_ESTABLISHED,
    KIND_MEMBER_TO_MEMBER,
    LocationSource,
    MemberLocationEvidence,
    MemberLocationObservation,
    STATUS_OBSERVED,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_INFERENCE,
    CLASS_NOT_ESTABLISHED,
    CLASS_UNRESOLVED,
    FIELD_END,
    FIELD_GRID_REFERENCE,
    FIELD_LENGTH,
    FIELD_LEVEL,
    FIELD_MEMBER_TYPE,
    FIELD_ORIENTATION,
    FIELD_QUANTITY,
    FIELD_SECTION,
    FIELD_START,
    GEOMETRY_REFUSED_SOURCE_ROLE,
    GEOMETRY_STATUS_BLOCKED,
    GeometryEvidenceRefused,
    GeometryObservation,
    GeometrySource,
    load_geometry_observations,
    member_geometry_evidence_for_project,
    parse_geometry_observations,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
)

ARTIFACT = (
    Path(__file__).resolve().parents[1]
    / "artifacts" / "a006-design-source-captures"
    / "a006-design-member-geometry-evidence.json"
)


def _member(mark="B6", section="250PFC"):
    return {
        "mark": mark,
        "member_type": "beam",
        "section": section,
        "quantity": None,
        "length_mm": None,
        "grid_reference": None,
        "detail_reference": None,
        "assembly_reference": None,
    }


def _page(number, *, members, drawing="S101", rev="F"):
    return {
        "page_number": number,
        "drawing_number": drawing,
        "revision": rev,
        "parse_failed": False,
        "raw_members": list(members),
        "raw_connections": [],
    }


def _store(*, sections=("250PFC", "250PFC")):
    return build_store([{
        "source": STRUCTURAL,
        "document_id": "doc-s",
        "drawing_id": "drawing-s",
        "pages": [
            _page(4, members=[_member(section=sections[0])]),
            _page(5, members=[_member(section=sections[1])]),
        ],
    }])


def _source(page=4, revision="F", drawing="S101"):
    return GeometrySource(
        source_id=STRUCTURAL.source_id,
        file_name=STRUCTURAL.file_name,
        role="DESIGN_STRUCTURAL",
        drawing_number=drawing,
        page_number=page,
        revision=revision,
        citation=f"{STRUCTURAL.file_name} {drawing} page {page} rev {revision}",
    )


def _obs(observation_id, *, mark="B6", field=FIELD_LENGTH, kind="LENGTH",
         value=6000, classification=CLASS_FACT, segments=(), complete=True,
         source=None, evidence_text="SYNTHETIC geometry observation",
         calculation=None):
    return GeometryObservation(
        observation_id=observation_id,
        mark=mark,
        field=field,
        kind=kind,
        value=value,
        unit="mm",
        classification=classification,
        source=source or _source(),
        evidence_text=evidence_text,
        segments_mm=tuple(segments),
        complete=complete,
        calculation=calculation,
    )


def _geometry(observations=(), *, store=None, location_evidence=None):
    return member_geometry_evidence_for_project(
        PROJECT,
        assembly_reference="A006",
        repository=store or _store(),
        location_evidence=location_evidence,
        geometry_observations=observations,
    )


# ======================================================================================
# 1. The real design evidence and the recorded plan-level chain.
# ======================================================================================
def test_the_real_geometry_artifact_is_design_sources_only_and_records_a_plan_chain():
    observations = load_geometry_observations(ARTIFACT)
    assert len(observations) == 3
    chain = next(item for item in observations if item.kind == "DIMENSION_CHAIN")
    assert chain.mark is None
    assert chain.segments_mm == (5950, 4000, 2000, 2000, 4000, 5950, 2050)
    assert chain.derived_total_mm == 25950
    assert chain.source.role == "DESIGN_ARCHITECTURAL"
    assert chain.source.drawing_number == "C-02.03"
    assert chain.source.revision == "C"
    assert all(item.source.source_id in {
        "a006-design-architectural-a1-160318",
        "a006-design-structural-38958",
    } for item in observations)


def test_the_real_design_set_has_no_member_length_position_or_quantity():
    from tests.test_real_world_a006_design_source_extraction import (
        capture_available, design_store, generate,
    )
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    observations = load_geometry_observations(ARTIFACT)
    geometry = member_geometry_evidence_for_project(
        store.project_id,
        assembly_reference="A006",
        repository=store,
        generation=generate(),
        geometry_observations=observations,
    )

    assert geometry.member_count >= 34
    assert geometry.steel_member_count == 11
    assert geometry.length_stated_count == 0
    assert geometry.derived_length_count == 0
    assert geometry.quantity_stated_count == 0
    assert geometry.position_stated_count == 0
    assert geometry.grid_stated_count == 0
    assert geometry.level_stated_count == 0
    assert geometry.orientation_stated_count == 0
    assert geometry.geometry_status == GEOMETRY_STATUS_BLOCKED
    assert geometry.fabrication_ready is False
    assert geometry.engineering_approved is False
    assert len(geometry.dimension_chains) == 1
    assert geometry.dimension_chains[0].total_mm == 25950
    assert len(geometry.plan_observations) == 3
    assert all(
        item.field(FIELD_LEVEL).classification == CLASS_NOT_ESTABLISHED
        for item in geometry.members)
    codes = {item["code"] for item in geometry.blockers}
    assert "MEMBER_LENGTH_NOT_ESTABLISHED" in codes
    assert "MEMBER_POSITION_NOT_ESTABLISHED" in codes
    assert "MEMBER_ASSEMBLY_MEMBERSHIP_NOT_ASSERTED" in codes


# ======================================================================================
# 2. Explicit facts.
# ======================================================================================
def test_the_design_section_type_and_detail_reference_are_facts():
    member = next(item for item in _geometry().members if item.mark == "B6")
    assert member.field(FIELD_SECTION).value == "250PFC"
    assert member.field(FIELD_SECTION).classification == CLASS_FACT
    assert member.field(FIELD_MEMBER_TYPE).value == "beam"
    assert member.field(FIELD_MEMBER_TYPE).classification == CLASS_FACT


def test_explicit_start_and_end_points_are_facts():
    observations = [
        _obs("start-B6", field=FIELD_START, kind="POINT",
             value={"x_mm": 0, "y_mm": 0}),
        _obs("end-B6", field=FIELD_END, kind="POINT",
             value={"x_mm": 6000, "y_mm": 0}),
    ]
    member = next(item for item in _geometry(observations).members
                  if item.mark == "B6")
    assert member.field(FIELD_START).value == {"x_mm": 0, "y_mm": 0}
    assert member.field(FIELD_END).value == {"x_mm": 6000, "y_mm": 0}
    assert member.field(FIELD_START).classification == CLASS_FACT
    assert member.field(FIELD_END).classification == CLASS_FACT


def test_an_explicit_member_length_is_a_fact():
    geometry = _geometry([_obs("length-B6")])
    member = next(item for item in geometry.members if item.mark == "B6")
    field = member.field(FIELD_LENGTH)
    assert field.value == 6000
    assert field.classification == CLASS_FACT
    assert field.statement == "SYNTHETIC geometry observation"
    assert field.sources[0].citation.endswith("S101 page 4 rev F")


def test_explicit_quantity_grid_level_and_orientation_are_facts():
    observations = [
        _obs("qty-B6", field=FIELD_QUANTITY, kind="QUANTITY", value=2),
        _obs("grid-B6", field=FIELD_GRID_REFERENCE, kind="GRID_REFERENCE",
             value="GRID C/3"),
        _obs("level-B6", field=FIELD_LEVEL, kind="LEVEL_REFERENCE",
             value="FFL 22.900"),
        _obs("orient-B6", field=FIELD_ORIENTATION, kind="ORIENTATION",
             value="VERTICAL"),
    ]
    member = next(item for item in _geometry(observations).members
                  if item.mark == "B6")
    assert member.field(FIELD_QUANTITY).value == 2
    assert member.field(FIELD_GRID_REFERENCE).value == "GRID C/3"
    assert member.field(FIELD_LEVEL).value == "FFL 22.900"
    assert member.field(FIELD_ORIENTATION).value == "VERTICAL"
    assert member.field(FIELD_ORIENTATION).classification == CLASS_FACT


def test_an_explicit_orientation_is_distinguished_from_an_inference():
    observations = [
        _obs("orient-B6", field=FIELD_ORIENTATION, kind="ORIENTATION",
             value="VERTICAL", classification=CLASS_INFERENCE),
    ]
    member = next(item for item in _geometry(observations).members
                  if item.mark == "B6")
    assert member.field(FIELD_ORIENTATION).classification == CLASS_INFERENCE
    assert member.field(FIELD_ORIENTATION).value == "VERTICAL"


# ======================================================================================
# 3. Dimension chains.
# ======================================================================================
def test_a_complete_member_assigned_dimension_chain_derives_a_length():
    chain = _obs(
        "chain-B6", field=FIELD_LENGTH, kind="DIMENSION_CHAIN", value=None,
        segments=(1000, 2000, 3000), complete=True,
        evidence_text="SYNTHETIC complete chain")
    member = next(item for item in _geometry([chain]).members
                  if item.mark == "B6")
    field = member.field(FIELD_LENGTH)
    assert field.value == 6000
    assert field.classification == CLASS_DERIVED
    assert "1000 + 2000 + 3000 = 6000" in field.calculation
    assert field.sources[0].citation.endswith("S101 page 4 rev F")


def test_an_incomplete_dimension_chain_derives_nothing():
    chain = _obs(
        "chain-B6", field=FIELD_LENGTH, kind="DIMENSION_CHAIN", value=None,
        segments=(1000, 2000), complete=False,
        evidence_text="SYNTHETIC incomplete chain")
    member = next(item for item in _geometry([chain]).members
                  if item.mark == "B6")
    field = member.field(FIELD_LENGTH)
    assert field.value is None
    assert field.classification == CLASS_UNRESOLVED
    assert "incomplete" in field.statement


def test_a_plan_level_dimension_chain_never_becomes_a_member_length():
    real = load_geometry_observations(ARTIFACT)
    geometry = _geometry(real)
    assert all(
        item.field(FIELD_LENGTH).classification == CLASS_NOT_ESTABLISHED
        for item in geometry.members)
    assert len(geometry.dimension_chains) == 1
    assert geometry.dimension_chains[0].mark is None


# ======================================================================================
# 4. Conflicts.
# ======================================================================================
def test_conflicting_explicit_lengths_are_unresolved():
    observations = [
        _obs("len-1", value=6000),
        _obs("len-2", value=6100, source=_source(page=5)),
    ]
    member = next(item for item in _geometry(observations).members
                  if item.mark == "B6")
    field = member.field(FIELD_LENGTH)
    assert field.value is None
    assert field.classification == CLASS_UNRESOLVED
    assert "disagree" in field.statement


def test_conflicting_member_sections_are_unresolved_and_not_promoted():
    geometry = _geometry(store=_store(sections=("250PFC", "200PFC")))
    member = next(item for item in geometry.members if item.mark == "B6")
    assert member.register_status == "CONFLICTED"
    assert member.field(FIELD_SECTION).value is None
    assert member.field(FIELD_SECTION).classification == CLASS_UNRESOLVED
    assert member.status == "BLOCKED"


def test_conflicting_revisions_are_unresolved_even_when_the_value_agrees():
    observations = [
        _obs("len-F", value=6000, source=_source(revision="F")),
        _obs("len-E", value=6000, source=_source(revision="E")),
    ]
    member = next(item for item in _geometry(observations).members
                  if item.mark == "B6")
    assert member.field(FIELD_LENGTH).value == 6000
    revision = member.field("revision_applicability")
    assert revision.value is None
    assert revision.classification == CLASS_UNRESOLVED
    assert "more than one revision" in revision.statement


# ======================================================================================
# 5. Missing geometry and relationships.
# ======================================================================================
def test_missing_geometry_stays_not_established_and_blocks_the_member():
    member = next(item for item in _geometry().members if item.mark == "B6")
    assert member.field(FIELD_LENGTH).classification == CLASS_NOT_ESTABLISHED
    assert member.field(FIELD_START).classification == CLASS_NOT_ESTABLISHED
    assert member.field(FIELD_END).classification == CLASS_NOT_ESTABLISHED
    assert member.field(FIELD_QUANTITY).classification == CLASS_NOT_ESTABLISHED
    assert member.status == "BLOCKED"
    assert FIELD_LENGTH in member.missing_fields


def test_member_relationships_from_the_location_evidence_are_carried_through():
    location = MemberLocationEvidence(observations=(
        MemberLocationObservation(
            evidence_id="relationship-B6-B8",
            mark="B6",
            kind=KIND_MEMBER_TO_MEMBER,
            source_native_label="B6",
            directness=DIRECTNESS_DRAWING_ESTABLISHED,
            status=STATUS_OBSERVED,
            source=LocationSource(
                source_id=STRUCTURAL.source_id,
                file_name=STRUCTURAL.file_name,
                drawing_number="S401",
                revision="E",
                page_number=12,
                citation="SYNTHETIC relationship citation",
            ),
            evidence_text="SYNTHETIC B6-B8 relationship",
            related_mark="B8",
            relationship="DETAIL_ASSOCIATION",
        ),
    ), notes=())
    member = next(item for item in _geometry(location_evidence=location).members
                  if item.mark == "B6")
    assert len(member.relationships) == 1
    assert member.relationships[0].related_mark == "B8"
    assert member.relationships[0].basis == CLASS_FACT


# ======================================================================================
# 6. Prohibited sources and preservation of the M1–M4 authority model.
# ======================================================================================
def test_a_comparison_source_cannot_supply_member_geometry():
    payload = {
        "schema": "steelspec-member-geometry-observations-1",
        "observations": [{
            "observation_id": "fab-length",
            "mark": "054X",
            "field": "length",
            "kind": "LENGTH",
            "value": 8178,
            "classification": "FACT",
            "source": {
                "source_id": FABS.source_id,
                "file_name": FABS.file_name,
                "role": FABS.role,
                "drawing_number": "FAB-044",
                "page_number": 44,
                "revision": "2",
            },
            "evidence_text": "SYNTHETIC prohibited-source observation",
        }],
    }
    with pytest.raises(GeometryEvidenceRefused) as refused:
        parse_geometry_observations(payload)
    assert refused.value.code == GEOMETRY_REFUSED_SOURCE_ROLE


def test_the_geometry_module_has_no_replay_or_diagnostic_authority():
    source = inspect.getsource(geometry_module)
    assert "GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY" not in source
    assert "diagnostic_replay" not in source
    assert "a006_pilot" not in source
    assert "build_shop_drawing_package" not in source
    parameters = inspect.signature(
        member_geometry_evidence_for_project).parameters
    assert "source_authority" not in parameters
    assert "diagnostic_replay" not in parameters


def test_the_geometry_evidence_is_json_serialisable_and_never_claims_readiness():
    geometry = _geometry([_obs("length-B6")])
    payload = json.loads(json.dumps(geometry.as_mapping(), sort_keys=True))
    assert payload["schema"] == "steelspec-member-geometry-evidence-1"
    assert payload["geometry_status"] == GEOMETRY_STATUS_BLOCKED
    assert payload["fabrication_ready"] is False
    assert payload["engineering_approved"] is False
    assert payload["independent_verification"] is False
    assert payload["members"]
