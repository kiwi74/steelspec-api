"""A006 ASSEMBLY RECONSTRUCTION — DESIGN EVIDENCE, FACT VERSUS INFERENCE.

Focused, in-memory tests for app.cad_engine.a006_assembly_reconstruction. No database,
Storage, model or network is contacted.

The synthetic pages below are labelled SYNTHETIC. They exercise the reconstruction
mechanics; they are not A006 facts. The real capture tests at the end use only the admitted
design captures.
"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://a006-reconstruction.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-reconstruction-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    BASIS_FACT,
    BASIS_INFERENCE,
    BASIS_NOT_ESTABLISHED,
    CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER,
    CONNECTION_APPLICABILITY_MEMBER_NOT_A006,
    CONNECTION_APPLICABILITY_NOT_ESTABLISHED,
    MEMBERSHIP_ASSERTED_BY_SOURCE,
    MEMBERSHIP_NOT_ASSERTED,
    RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED,
    RECONSTRUCTION_STATE_EMPTY,
    RECONSTRUCTION_STATE_EVIDENCE_ONLY,
    UNRESOLVED_CONNECTIONS_NOT_ASSOCIATED,
    UNRESOLVED_MEMBER_CITATION_INCOMPLETE,
    UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED,
    UNRESOLVED_MEMBER_RELATIONSHIP_UNSUPPORTED,
    UNRESOLVED_MEMBERSHIP_NOT_ASSERTED,
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_generation import (  # noqa: E402
    design_source_schedule_for_project,
    generation_fingerprint,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    DIRECTNESS_AMBIGUOUS,
    KIND_MEMBER_TO_MEMBER,
    LocationSource,
    MemberLocationEvidence,
    MemberLocationObservation,
    STATUS_CONFLICTED,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    A1,
    A3,
    ASSY,
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
    real_pages,
)

ASSEMBLY = "A006"


def _member(mark, section, *, member_type="beam", assembly=None, quantity=None,
            length=None, grid=None, detail=None):
    return {
        "mark": mark,
        "member_type": member_type,
        "section": section,
        "quantity": quantity,
        "length_mm": length,
        "grid_reference": grid,
        "detail_reference": detail,
        "assembly_reference": assembly,
    }


def _page(number, members=(), connections=(), *, drawing="SYNTHETIC-S101", rev="F"):
    return {
        "page_number": number,
        "drawing_number": drawing,
        "revision": rev,
        "parse_failed": False,
        "raw_members": list(members),
        "raw_connections": list(connections),
    }


def _connection(detail=None, *, connects=(), connection_type="bolted", bolts=(),
                plates=(), welds=(), confidence=70):
    return {
        "detail_reference": detail,
        "grid_reference": None,
        "connects_members": list(connects),
        "connection_type": connection_type,
        "bolts": list(bolts),
        "plates": list(plates),
        "welds": list(welds),
        "material": None,
        "confidence": confidence,
    }


def _reconstruct(store, **kwargs):
    return reconstruct_a006_assembly_for_project(
        PROJECT, assembly_reference=ASSEMBLY, repository=store, **kwargs)


def _codes(result):
    return {item.code for item in result.unresolved}


# ======================================================================================
# 1. Membership is asserted only by an explicit design-page statement.
# ======================================================================================
def test_design_marks_alone_do_not_establish_a006_membership():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B6", "250PFC"), _member("B16", "75x5 SHS")]),
            _page(5, [_member("B6", "250PFC"), _member("B16", "75x5 SHS")]),
        ],
    }])
    result = _reconstruct(store)

    assert result.membership_status == MEMBERSHIP_NOT_ASSERTED
    assert result.state == RECONSTRUCTION_STATE_EMPTY
    assert result.assembly_members == ()
    assert {item.mark for item in result.member_evidence} == {"B6", "B16"}
    assert all(item.a006_membership == MEMBERSHIP_NOT_ASSERTED
               for item in result.member_evidence)
    assert "no admitted design page states A006" in result.membership_basis
    assert UNRESOLVED_MEMBERSHIP_NOT_ASSERTED in _codes(result)


def test_an_explicit_design_assembly_reference_establishes_membership():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B6", "250PFC", assembly="A006")]),
            _page(5, [_member("B6", "250PFC", assembly="A006")]),
        ],
    }])
    result = _reconstruct(store)

    assert result.membership_status == MEMBERSHIP_ASSERTED_BY_SOURCE
    assert result.state == RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED
    assert result.assembly_members == ("B6",)
    row = next(item for item in result.member_evidence if item.mark == "B6")
    assert row.a006_membership == MEMBERSHIP_ASSERTED_BY_SOURCE
    assert UNRESOLVED_MEMBERSHIP_NOT_ASSERTED not in _codes(result)


def test_membership_asserted_without_an_agreed_section_stays_evidence_only():
    """A mark's A006 membership can be stated while its section is conflicting; the
    reconstruction records the membership but does not put the mark in the assembly."""
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B6", "250PFC", assembly="A006")]),
            _page(5, [_member("B6", "200PFC", assembly="A006")]),
        ],
    }])
    result = _reconstruct(store)

    assert result.membership_status == MEMBERSHIP_ASSERTED_BY_SOURCE
    assert result.state == RECONSTRUCTION_STATE_EVIDENCE_ONLY
    assert result.assembly_members == ()
    excluded = next(item for item in result.excluded_members if item.mark == "B6")
    assert excluded.status == "CONFLICTED"
    assert excluded.a006_membership == MEMBERSHIP_ASSERTED_BY_SOURCE
    assert UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED in _codes(result)


# ======================================================================================
# 2. Fact provenance and missing references.
# ======================================================================================
def test_every_member_fact_carries_drawing_page_and_revision():
    store = build_store([{
        "source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
        "pages": [
            _page(1, [_member("D1", "100x10FL")],
                  drawing="SYNTHETIC-A1.01", rev="160318"),
            _page(2, [_member("D1", "100x10FL")],
                  drawing="SYNTHETIC-A1.01", rev="160318"),
        ],
    }])
    result = _reconstruct(store)
    row = next(item for item in result.member_evidence if item.mark == "D1")
    assert row.evidence_basis == BASIS_FACT
    assert {citation.drawing_number for citation in row.citations} == {"SYNTHETIC-A1.01"}
    assert {citation.page_number for citation in row.citations} == {1, 2}
    assert {citation.revision for citation in row.citations} == {"160318"}
    assert all(citation.complete for citation in row.citations)


def test_missing_drawing_reference_is_reported_not_guessed():
    store = build_store([{
        "source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
        "pages": [
            _page(1, [_member("D1", "100x10FL")], drawing=None, rev=None),
            _page(2, [_member("D1", "100x10FL")], drawing=None, rev=None),
        ],
    }])
    result = _reconstruct(store)
    row = next(item for item in result.member_evidence if item.mark == "D1")
    assert all(not citation.complete for citation in row.citations)
    assert UNRESOLVED_MEMBER_CITATION_INCOMPLETE in _codes(result)


# ======================================================================================
# 3. Conflicting member evidence.
# ======================================================================================
def test_conflicting_member_evidence_is_not_resolved_or_promoted():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B6", "250PFC")]),
            _page(5, [_member("B6", "200PFC")]),
        ],
    }])
    result = _reconstruct(store)
    assert result.assembly_members == ()
    excluded = next(item for item in result.excluded_members if item.mark == "B6")
    assert excluded.status == "CONFLICTED"
    assert set(excluded.sections) == {"250PFC", "200PFC"}
    assert UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED in _codes(result)


# ======================================================================================
# 4. Member relationships: facts, inferences and unsupported relationships.
# ======================================================================================
def _location_observation(*, directness, status, mark="B8", related="C1"):
    return MemberLocationObservation(
        evidence_id="synthetic-relationship",
        mark=mark,
        kind=KIND_MEMBER_TO_MEMBER,
        source_native_label=mark,
        directness=directness,
        status=status,
        source=LocationSource(
            source_id=STRUCTURAL.source_id,
            file_name=STRUCTURAL.file_name,
            drawing_number="SYNTHETIC-S102",
            revision="F",
            page_number=5,
            citation="synthetic citation",
        ),
        evidence_text="SYNTHETIC member relationship",
        related_mark=related,
        relationship="DETAIL_ASSOCIATION",
    )


def test_an_ambiguous_relationship_is_an_inference_not_a_membership():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B8", "230PFC")]),
            _page(5, [_member("B8", "230PFC")]),
        ],
    }])
    evidence = MemberLocationEvidence(observations=(
        _location_observation(
            directness=DIRECTNESS_AMBIGUOUS, status=STATUS_CONFLICTED),
    ), notes=())
    result = _reconstruct(store, location_evidence=evidence)

    assert len(result.relationships) == 1
    relationship = result.relationships[0]
    assert relationship.basis == BASIS_INFERENCE
    assert relationship.a006_applicability == "NOT_ASSERTED"
    assert UNRESOLVED_MEMBER_RELATIONSHIP_UNSUPPORTED in _codes(result)
    assert result.assembly_members == ()


def test_a_relationship_naming_an_a006_member_is_asserted_by_that_member():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B8", "230PFC", assembly="A006")]),
            _page(5, [_member("B8", "230PFC", assembly="A006")]),
        ],
    }])
    from app.cad_engine.a006_member_location_evidence import (
        DIRECTNESS_DRAWING_ESTABLISHED,
        STATUS_OBSERVED,
    )
    evidence = MemberLocationEvidence(observations=(
        _location_observation(
            directness=DIRECTNESS_DRAWING_ESTABLISHED, status=STATUS_OBSERVED),
    ), notes=())
    result = _reconstruct(store, location_evidence=evidence)
    relationship = result.relationships[0]
    assert relationship.basis == BASIS_FACT
    assert relationship.a006_applicability == "ASSERTED_BY_MEMBER"


# ======================================================================================
# 5. Connections: printed fact, separate applicability.
# ======================================================================================
def _connection_store(connects, *, assembly=None):
    return build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [
            _page(4, [_member("B6", "250PFC", assembly=assembly)]),
            _page(5, [_member("B6", "250PFC", assembly=assembly)]),
            _page(12, [], connections=[
                _connection("24/S101", connects=connects),
            ], drawing="SYNTHETIC-S401", rev="E"),
        ],
    }])


def test_a_connection_without_a_member_is_not_established_for_a006():
    result = _reconstruct(_connection_store(()))
    connection = result.connections[0]
    assert connection.detail_reference == "24/S101"
    assert connection.a006_applicability == CONNECTION_APPLICABILITY_NOT_ESTABLISHED
    assert connection.basis == BASIS_NOT_ESTABLISHED
    assert "same drawing set" in connection.statement
    assert UNRESOLVED_CONNECTIONS_NOT_ASSOCIATED in _codes(result)


def test_a_connection_naming_a_design_member_is_not_an_a006_connection():
    result = _reconstruct(_connection_store(("B6",)))
    connection = result.connections[0]
    assert connection.connects_members == ("B6",)
    assert connection.a006_applicability == CONNECTION_APPLICABILITY_MEMBER_NOT_A006
    assert connection.basis == BASIS_INFERENCE


def test_a_connection_naming_an_a006_member_is_associated():
    result = _reconstruct(_connection_store(("B6",), assembly="A006"))
    connection = result.connections[0]
    assert connection.a006_applicability == \
        CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER
    assert connection.basis == BASIS_FACT


# ======================================================================================
# 6. FAB / ISO exclusion throughout reconstruction.
# ======================================================================================
def test_fabrication_documents_are_excluded_from_members_relationships_and_connections():
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
         "pages": [_page(4, [_member("B6", "250PFC")]),
                   _page(5, [_member("B6", "250PFC")])]},
        {"source": FABS, "document_id": "doc-fabs", "drawing_id": "drawing-fabs",
         "pages": [_page(44, [_member("054X", "250x90PFC", assembly="A006")],
                         connections=[_connection("FAB-1", connects=("054X",))],
                         drawing="FAB-044", rev="2")]},
    ])
    result = _reconstruct(store)

    assert "054X" not in {item.mark for item in result.member_evidence}
    assert "054X" not in {item.mark for item in result.excluded_members}
    assert all("FAB-044" not in item.citation.citation
               for item in result.connections)
    assert {source.source_id for source in result.excluded_sources} == {
        FABS.source_id}
    assert result.membership_status == MEMBERSHIP_NOT_ASSERTED


def test_an_unregistered_isometric_document_is_excluded():
    iso = SimpleNamespace(
        source_id="unregistered-iso",
        file_name="ISO-001.pdf",
        content_sha256="f" * 64,
        byte_size=4096,
        page_count=1,
        revision_label="1",
        role="ISOMETRIC",
    )
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
         "pages": [_page(4, [_member("B6", "250PFC")]),
                   _page(5, [_member("B6", "250PFC")])]},
        {"source": iso, "document_id": "doc-iso", "drawing_id": "drawing-iso",
         "pages": [_page(1, [_member("ISO-1", "90x90x6 SHS", assembly="A006")],
                         drawing="ISO-01", rev="1")]},
    ])
    result = _reconstruct(store)
    assert "ISO-1" not in {item.mark for item in result.member_evidence}
    assert {source.code for source in result.excluded_sources} == {
        "A006_SOURCE_REFUSED_UNREGISTERED"}
    assert result.membership_status == MEMBERSHIP_NOT_ASSERTED


# ======================================================================================
# 7. EMPTY preservation, real design evidence, and no mutation.
# ======================================================================================
def test_the_real_structural_capture_is_evidence_but_not_a006_membership():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-structural",
        "drawing_id": "drawing-structural",
        "pages": real_pages("sarsfield_structural_page_extractions.json"),
    }])
    result = _reconstruct(store)

    assert result.membership_status == MEMBERSHIP_NOT_ASSERTED
    assert result.state == RECONSTRUCTION_STATE_EMPTY
    assert result.assembly_members == ()
    assert result.member_evidence  # design evidence is still visible and cited
    assert UNRESOLVED_MEMBERSHIP_NOT_ASSERTED in _codes(result)
    assert result.fabrication_ready is False
    assert result.independent_verification is False
    assert result.design_generation_impact == "NONE"


def test_the_reconstruction_does_not_mutate_the_frozen_generation():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-s", "drawing_id": "drawing-s",
        "pages": [_page(4, [_member("B6", "250PFC")]),
                  _page(5, [_member("B6", "250PFC")])],
    }])
    generation = design_source_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store)
    before = generation_fingerprint(generation)
    result = _reconstruct(store, generation=generation)
    assert result.generation_fingerprint == before
    assert generation_fingerprint(generation) == before
    assert result.frozen_schedule_populated is False


def test_the_result_is_json_serialisable_and_states_the_basis_legend():
    result = _reconstruct(_connection_store(()))
    payload = json.loads(json.dumps(result.as_mapping(), sort_keys=True))
    assert payload["schema"] == "steelspec-a006-assembly-reconstruction-1"
    assert payload["membership_status"] == MEMBERSHIP_NOT_ASSERTED
    assert payload["basis_legend"][BASIS_FACT]
    assert payload["basis_legend"][BASIS_INFERENCE]
    assert payload["basis_legend"][BASIS_NOT_ESTABLISHED]
    assert payload["fabrication_ready"] is False
    assert payload["independent_verification"] is False
