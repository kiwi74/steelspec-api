"""M1.56H6 — REAL SARSFIELD MEMBER-TO-ASSEMBLY RESOLUTION TESTS.

The tests use the actual registered Sarsfield architectural A1/A3 PDFs and the registered
structural PDF.  No production database, Supabase, migration, catalogue, deployment, CAD,
drawing or fabrication output is touched.

What the tests prove:

  * the source documents hash to the A006 registry;
  * B5, B6 and B14 are printed member marks with printed sections; B5 has one S102 plan
    label, B6 has S101 and S102 plan labels, and B14 prints STRINGER and sits in the
    numeric grid 5-6 band;
  * S103 prints B5/B6 only in the schedule, and no plan label locates them there;
  * ST2 is architectural-only: no structural stringer mark, section or connection;
  * a matching section size and a nearby detail call-out are not member identity;
  * only details that print the member mark are treated as established associations;
  * the 200PFC/250PFC B6 capture conflict is preserved, not silently resolved;
  * AI readings cannot be promoted to human-confirmed;
  * nothing in the register is fabrication-ready;
  * the H1–H5 and M1.56G protections remain intact.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://member-assembly.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "member-assembly-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (  # noqa: E402
    ARCHITECTURAL_COORDINATION_SCHEMA,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    GATE_D_FABRICATION_REFUSED,
    OBSERVATION_KIND_TEXT,
    OBSERVATION_KIND_VISUAL,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    PAGE_VERIFICATION_VERIFIED,
    PageObservationRefused,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    REVIEW_NOT_REQUIRED,
    ReviewerConfirmation,
    admit_page_observation,
    assess_fabrication_ready,
    d32_evidence,
)
from app.cad_engine.member_assembly_resolution import (  # noqa: E402
    A1_SOURCE_ID,
    A3_SOURCE_ID,
    ASSEMBLY_DIFFERENT_PHYSICAL_STAIRS,
    ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
    ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED,
    ASSEMBLY_UNRESOLVED,
    CONNECTION_DIFFERENT_MEMBER,
    CONNECTION_ESTABLISHED,
    CONNECTION_NO_MARK,
    CONNECTION_NOT_SAME_MEMBER,
    CONNECTION_PLAN_ADJACENT,
    CONNECTION_PRINTED_MARK,
    CONNECTION_SECTION_ONLY,
    CONNECTION_UNRESOLVED,
    MEMBER_ASSEMBLY_SCHEMA,
    MEMBER_ASSEMBLY_VERSION,
    MEMBER_B5,
    MEMBER_B6,
    MEMBER_B14,
    MEMBER_IDENTITY_ARCHITECTURAL_ONLY,
    MEMBER_IDENTITY_ESTABLISHED,
    MEMBER_ST2_STRINGERS,
    STRUCTURAL_SOURCE_ID,
    ConnectionAssociation,
    MemberRecord,
    build_member_assembly_report,
    write_member_assembly_report,
)
from app.cad_engine.stair_identity_reconciliation import (  # noqa: E402
    IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE,
    STAIR_RECONCILIATION_SCHEMA,
)
from app.cad_engine.structural_evidence_verification import (  # noqa: E402
    FACTS_BY_SHEET as H4_FACTS_BY_SHEET,
    H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW,
    SHEETS as H4_SHEETS,
    STRUCTURAL_VERIFICATION_SCHEMA,
    verify_structural_observations,
)
from app.drawing_reading.source_document import (  # noqa: E402
    source_document_sha256_of_bytes,
)

SOURCE_ROOT_ENV = "STEELSPEC_SARSFIELD_SOURCE_DIR"
_A1_NAME = "CONSTRUCTION PLANS/SAR16_construction_A1sheets_160318.pdf"
_A3_NAME = "CONSTRUCTION PLANS/SAR16_construction_A3sheets_160318.pdf"
_STRUCTURAL_NAME = "38958_60 Sarsfield Structural drawings.pdf"


def _candidate_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    env = os.environ.get(SOURCE_ROOT_ENV)
    if env:
        roots.append(Path(env).expanduser())
    roots.extend((
        Path("/Users/chad/Downloads/Blair docs/60 Sarsfield"),
        Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield",
    ))
    return tuple(roots)


def _registered_bytes(name: str, source_id: str) -> bytes:
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    assert registered is not None
    for root in _candidate_roots():
        path = root / name
        if not path.exists():
            continue
        data = path.read_bytes()
        if source_document_sha256_of_bytes(data) != registered.content_sha256:
            pytest.skip(f"{path} does not hash to the registered {source_id}")
        return data
    pytest.skip(
        f"the real registered source {name!r} is not available locally; set "
        f"{SOURCE_ROOT_ENV} to the Sarsfield source directory")


@pytest.fixture(scope="module")
def sources() -> dict[str, bytes]:
    return {
        A1_SOURCE_ID: _registered_bytes(_A1_NAME, A1_ARCHITECTURAL_SOURCE_ID),
        A3_SOURCE_ID: _registered_bytes(_A3_NAME, A3_ARCHITECTURAL_SOURCE_ID),
        STRUCTURAL_SOURCE_ID: _registered_bytes(
            _STRUCTURAL_NAME, STRUCTURAL_DESIGN_SOURCE_ID),
    }


@pytest.fixture(scope="module")
def report(sources):
    return build_member_assembly_report(sources)


@pytest.fixture(scope="module")
def written(sources, tmp_path_factory):
    directory = tmp_path_factory.mktemp("m156h6-member-assembly-resolution")
    files = write_member_assembly_report(sources, directory)
    payload = json.loads(files["report"].read_text(encoding="utf-8"))
    return files, payload


def _member(report, mark):
    return report.members[mark]


def _connection(report, association_id):
    return next(
        connection for connection in report.connections
        if connection.association_id == association_id)


def _group(report, reference_id):
    return next(
        group for group in report.assembly_groups
        if group.reference_id == reference_id)


# ======================================================================================
# 1. Real sources and evidence status
# ======================================================================================
def test_registered_sources_are_the_real_sarsfield_documents(sources):
    for source_id in (A1_SOURCE_ID, A3_SOURCE_ID, STRUCTURAL_SOURCE_ID):
        registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
        assert registered is not None
        assert source_document_sha256_of_bytes(sources[source_id]) == \
            registered.content_sha256
    assert DEFAULT_SOURCE_REGISTRY.by_id(A1_SOURCE_ID).page_count == 25
    assert DEFAULT_SOURCE_REGISTRY.by_id(A3_SOURCE_ID).page_count == 58
    assert DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_SOURCE_ID).page_count == 13


def test_observations_verify_and_keep_their_evidence_status(report):
    architectural = [
        observation for observation in report.observations
        if observation.discipline == DISCIPLINE_ARCHITECTURAL]
    structural = [
        observation for observation in report.observations
        if observation.discipline == DISCIPLINE_STRUCTURAL]
    assert len(architectural) == 11
    assert len(structural) == 23
    assert len(report.observations) == 34
    assert all(
        observation.observation_kind == OBSERVATION_KIND_TEXT
        and observation.review_status == REVIEW_NOT_REQUIRED
        for observation in architectural)
    assert all(
        observation.observation_kind == OBSERVATION_KIND_VISUAL
        and observation.review_status == REVIEW_AI_AWAITING_REVIEW
        and observation.reviewer_confirmation is None
        for observation in structural)
    for observation, verification in zip(
            report.observations, report.verifications):
        if observation.discipline == DISCIPLINE_ARCHITECTURAL:
            assert verification.status == PAGE_VERIFICATION_VERIFIED
        else:
            assert verification.status == PAGE_VERIFICATION_AWAITING_REVIEW
            assert verification.operational_verified is False


# ======================================================================================
# 2. Member identity findings
# ======================================================================================
def test_b5_member_identity_is_mark_section_and_one_printed_plan_occurrence(report):
    b5 = _member(report, MEMBER_B5)
    assert b5.mark == "B5"
    assert b5.section == "250UB31"
    assert b5.identity_status == MEMBER_IDENTITY_ESTABLISHED
    assert b5.section_observation_ids == (
        "S101-P4-B5-SECTION", "S102-P5-B5-SECTION", "S103-P6-B5-SECTION")
    assert b5.plan_label_observation_ids == ("S102-P5-B5-PLAN-LABEL",)
    assert b5.plan_sheets == ("S102",)
    assert b5.schedule_only_sheets == ("S101", "S103")
    assert b5.conflict_status == \
        "RAW_AND_PRINTED_AGREE_PENDING_HUMAN_REVIEW"
    assert b5.assembly_status == \
        ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED
    assert b5.human_review_status == REVIEW_AI_AWAITING_REVIEW
    assert b5.fabrication_authority is False
    assert "no connection detail prints b5" in " ".join(
        b5.missing_information).lower()


def test_b6_member_identity_is_mark_section_and_two_printed_plan_occurrences(report):
    b6 = _member(report, MEMBER_B6)
    assert b6.mark == "B6"
    assert b6.section == "250PFC"
    assert b6.identity_status == MEMBER_IDENTITY_ESTABLISHED
    assert b6.section_observation_ids == (
        "S101-P4-B6-SECTION", "S102-P5-B6-SECTION", "S103-P6-B6-SECTION")
    assert b6.plan_label_observation_ids == (
        "S101-P4-B6-PLAN-LABEL", "S102-P5-B6-PLAN-LABEL")
    assert b6.plan_sheets == ("S101", "S102")
    assert b6.schedule_only_sheets == ("S103",)
    assert b6.conflict_status == \
        "PRINTED_SUPPORTS_RECORDED_CORRECTION_PENDING_HUMAN_REVIEW"
    assert b6.assembly_status == \
        ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED
    assert b6.human_review_status == REVIEW_AI_AWAITING_REVIEW
    assert b6.fabrication_authority is False


def test_b14_member_identity_keeps_stringer_and_grid_5_6_evidence(report):
    b14 = _member(report, MEMBER_B14)
    assert b14.mark == "B14"
    assert b14.section == "150UB18"
    assert b14.identity_status == MEMBER_IDENTITY_ESTABLISHED
    assert b14.section_observation_ids == ("S101-P4-B14-SECTION",)
    assert b14.plan_label_observation_ids == ("S101-P4-B14-STRINGER",)
    assert "STRINGER" in b14.structural_role
    assert "5 and 6" in b14.physical_location
    assert b14.assembly_status == \
        ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT
    assert set(b14.human_evidence_referenced) == {"HC-08", "HC-09"}
    assert b14.human_review_status == REVIEW_AI_AWAITING_REVIEW
    assert b14.fabrication_authority is False
    assert "not extended" in " ".join(b14.reasons)


def test_st2_stringers_remain_architectural_only(report):
    st2 = _member(report, MEMBER_ST2_STRINGERS)
    assert st2.identity_status == MEMBER_IDENTITY_ARCHITECTURAL_ONLY
    assert st2.section_observation_ids == ()
    assert st2.architectural_reference_observation_ids == (
        "A3-P57-250PFC-STRINGERS",)
    assert "A1-P8-ST2" in st2.plan_label_observation_ids
    assert "gridline K" in st2.physical_location
    assert "1 and 2" in st2.physical_location
    assert st2.assembly_status == ASSEMBLY_UNRESOLVED
    assert st2.fabrication_authority is False
    assert "no structural member mark" in " ".join(
        st2.missing_information).lower()


# ======================================================================================
# 3. Same section is not identity; details need a printed mark
# ======================================================================================
def test_same_section_size_is_not_member_identity(report):
    b6 = _connection(report, "B6-A3P8-LINTEL")
    assert b6.evidence_kind == CONNECTION_SECTION_ONLY
    assert b6.status == CONNECTION_UNRESOLVED
    assert b6.established is False
    assert b6.printed_member_mark is None
    b5 = _connection(report, "B5-A3P8-250UB31")
    assert b5.evidence_kind == CONNECTION_SECTION_ONLY
    assert b5.status == CONNECTION_UNRESOLVED
    assert b5.established is False


def test_only_a_printed_mark_establishes_a_connection(report):
    control = _connection(report, "B15-D20-CONTROL")
    assert control.evidence_kind == CONNECTION_PRINTED_MARK
    assert control.status == CONNECTION_ESTABLISHED
    assert control.established is True
    assert control.printed_member_mark == "B15"
    control2 = _connection(report, "B15-B16-B17-D38-CONTROL")
    assert control2.established is True
    assert control2.printed_member_mark == "B15"

    for association_id, evidence_kind in (
            ("B6-D21", CONNECTION_PLAN_ADJACENT),
            ("B6-D30", CONNECTION_SECTION_ONLY),
            ("B5-D29", CONNECTION_NO_MARK),
            ("B14-D31", CONNECTION_NO_MARK),
            ("B14-D34-D39", CONNECTION_PLAN_ADJACENT),
            ("ST2-D31", CONNECTION_NO_MARK)):
        connection = _connection(report, association_id)
        assert connection.evidence_kind == evidence_kind, association_id
        assert connection.established is False, association_id
        assert connection.status == CONNECTION_UNRESOLVED, association_id
        assert connection.printed_member_mark is None, association_id
        assert connection.fabrication_authority is False


def test_b14_is_not_the_exterior_st2_stair(report):
    association = _connection(report, "B14-A3P57-STRINGERS")
    assert association.evidence_kind == CONNECTION_DIFFERENT_MEMBER
    assert association.status == CONNECTION_NOT_SAME_MEMBER
    assert association.established is False
    group = _group(report, "B14-VS-ST2")
    assert group.status == ASSEMBLY_DIFFERENT_PHYSICAL_STAIRS
    assert "different_physical_stairs" in " ".join(group.reasons).lower()
    assert IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE == \
        "DIFFERENT_PHYSICAL_STAIRS_BY_LOCATION_AND_TYPE"


# ======================================================================================
# 4. Missing location and search summary
# ======================================================================================
def test_missing_plan_locations_are_recorded_not_invented(report):
    b5 = _member(report, MEMBER_B5)
    b6 = _member(report, MEMBER_B6)
    assert b5.plan_sheets == ("S102",)
    assert b5.schedule_only_sheets == ("S101", "S103")
    assert b6.plan_sheets == ("S101", "S102")
    assert b6.schedule_only_sheets == ("S103",)
    summary = report.search_summary
    assert summary["plan_labels_located"]["B5"] == ["S102"]
    assert summary["plan_labels_located"]["B6"] == ["S101", "S102"]
    assert summary["plan_labels_located"]["B14"] == ["S101"]
    assert summary["schedule_only"]["B5"] == ["S101", "S103"]
    assert summary["schedule_only"]["B6"] == ["S103"]
    assert summary["s401_details_printing_b5"] == []
    assert summary["s401_details_printing_b6"] == []
    assert summary["s401_details_printing_b14"] == []


def test_assembly_groups_distinguish_established_members_from_connections(report):
    assert _group(report, "ASSEMBLY-B5").status == \
        ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED
    assert _group(report, "ASSEMBLY-B6").status == \
        ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED
    assert _group(report, "ASSEMBLY-B14-INTERNAL-STAIR").status == \
        ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT
    assert _group(report, "ASSEMBLY-ST2-EXTERIOR-STAIR").status == \
        ASSEMBLY_UNRESOLVED


# ======================================================================================
# 5. Conflicting source drawings
# ======================================================================================
def test_b6_capture_conflict_is_preserved_not_resolved(report):
    verification = report.section_verifications["B6"]
    assert verification.overall_status == \
        "PRINTED_SUPPORTS_RECORDED_CORRECTION_PENDING_HUMAN_REVIEW"
    assert verification.human_confirmed is False
    comparisons = {
        comparison.drawing_number: comparison
        for comparison in verification.sheet_comparisons}
    assert comparisons["S101"].raw_section == "250PFC"
    assert comparisons["S101"].printed_section == "250PFC"
    for drawing_number in ("S102", "S103"):
        comparison = comparisons[drawing_number]
        assert comparison.printed_section == "250PFC"
        assert comparison.raw_section == "200PFC"
        assert comparison.status == \
            "RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED"
        assert comparison.correction_previous == "200PFC"
        assert comparison.correction_corrected == "250PFC"
    assert report.section_verifications["B5"].overall_status == \
        "RAW_AND_PRINTED_AGREE_PENDING_HUMAN_REVIEW"
    assert report.section_verifications["B14"].overall_status == \
        "RAW_AND_PRINTED_AGREE_PENDING_HUMAN_REVIEW"


# ======================================================================================
# 6. Incorrect identities, assignments and authorities are refused
# ======================================================================================
def test_incorrect_member_identity_is_refused(report):
    b5 = _member(report, MEMBER_B5)
    with pytest.raises(ValueError):
        dataclasses.replace(
            b5,
            identity_status=MEMBER_IDENTITY_ESTABLISHED,
            plan_label_observation_ids=())
    with pytest.raises(ValueError):
        dataclasses.replace(b5, human_review_status=REVIEW_HUMAN_CONFIRMED)
    with pytest.raises(ValueError):
        dataclasses.replace(b5, fabrication_authority=True)


def test_unsupported_connection_to_member_association_is_refused(report):
    connection = _connection(report, "B6-D21")
    with pytest.raises(ValueError):
        dataclasses.replace(
            connection,
            established=True,
            evidence_kind=CONNECTION_SECTION_ONLY,
            printed_member_mark="B6",
            status=CONNECTION_ESTABLISHED)
    with pytest.raises(ValueError):
        dataclasses.replace(
            connection,
            established=True,
            evidence_kind=CONNECTION_PRINTED_MARK,
            printed_member_mark="B7",
            status=CONNECTION_ESTABLISHED)
    with pytest.raises(ValueError):
        dataclasses.replace(connection, fabrication_authority=True)


def test_incorrect_assembly_assignment_cannot_gain_authority(report):
    group = _group(report, "ASSEMBLY-B5")
    with pytest.raises(ValueError):
        dataclasses.replace(group, fabrication_authority=True)
    with pytest.raises(ValueError):
        dataclasses.replace(report, human_confirmation_obtained=True)
    with pytest.raises(ValueError):
        dataclasses.replace(report, members={})  # member set is fixed


def test_ai_pending_structural_reading_cannot_be_promoted(sources, report):
    observation = next(
        observation for observation in report.observations
        if observation.observation_id == "S101-P4-B6-SECTION")
    confirmation = ReviewerConfirmation(
        reviewer_identity="test-reviewer-not-a-real-human",
        reviewer_role="TEST_FIXTURE",
        confirmed_at="2026-11-04T00:00:00+13:00",
        review_reference="H6-TEST-ONLY",
        notes="test carrier; never accepted as a real human confirmation")
    changed = dataclasses.replace(
        observation,
        admission=None,
        review_status=REVIEW_HUMAN_CONFIRMED,
        reviewer_confirmation=confirmation)
    changed = admit_page_observation(changed)
    with pytest.raises(PageObservationRefused) as excinfo:
        verify_structural_observations((changed,), sources)
    assert excinfo.value.code == H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW


# ======================================================================================
# 7. Nothing is fabrication-ready
# ======================================================================================
def test_unresolved_facts_are_not_treated_as_fabrication_ready(report):
    payload = report.as_dict()
    assert payload["fabrication_authority"] is False
    assert payload["fabrication_ready"] is False
    assert payload["human_confirmation"]["obtained"] is False
    assert len(payload["unresolved_facts"]) == 7
    for member in payload["members"].values():
        assert member["fabrication_authority"] is False
        assert member["fabrication_ready"] is False
        assert member["missing_information"]
    for connection in payload["connections"]:
        assert connection["fabrication_authority"] is False
        assert connection["fabrication_ready"] is False
    for group in payload["assembly_groups"]:
        assert group["fabrication_authority"] is False
        assert group["fabrication_ready"] is False
    assert assess_fabrication_ready(d32_evidence()).status == \
        GATE_D_FABRICATION_REFUSED


# ======================================================================================
# 8. Existing protections remain intact
# ======================================================================================
def test_existing_h1_h5_and_m156g_protections_remain(sources):
    from scripts.detail32_review import build_detail32_review_pack

    assert assess_fabrication_ready(d32_evidence()).status == \
        GATE_D_FABRICATION_REFUSED
    pack = build_detail32_review_pack(sources[STRUCTURAL_SOURCE_ID])
    assert pack.status == "AWAITING_REVIEW"
    assert pack.human_confirmation is None
    assert ARCHITECTURAL_COORDINATION_SCHEMA == \
        "steelspec-architectural-coordination-1"
    assert STRUCTURAL_VERIFICATION_SCHEMA == \
        "steelspec-structural-evidence-verification-1"
    assert STAIR_RECONCILIATION_SCHEMA == \
        "steelspec-stair-identity-reconciliation-1"
    assert len(H4_SHEETS) == 3
    assert H4_SHEETS[0].drawing_number == "S101"
    assert H4_SHEETS[0].revision == "F"
    assert {
        fact.observation_id
        for fact in H4_FACTS_BY_SHEET[H4_SHEETS[0].label]
    } >= {"S101-P4-B5-SECTION", "S101-P4-B6-SECTION", "S101-P4-B14-SECTION"}


# ======================================================================================
# 9. The written artifact
# ======================================================================================
def test_report_artifact_contains_the_real_evidence(written):
    files, payload = written
    assert payload["schema"] == MEMBER_ASSEMBLY_SCHEMA
    assert payload["version"] == MEMBER_ASSEMBLY_VERSION
    assert len(payload["observations"]) == 34
    assert len(payload["members"]) == 4
    assert len(payload["connections"]) == 11
    assert len(payload["assembly_groups"]) == 5
    assert len(payload["unresolved_facts"]) == 7
    assert payload["members"][MEMBER_B5]["section"] == "250UB31"
    assert payload["members"][MEMBER_B6]["section"] == "250PFC"
    assert payload["members"][MEMBER_B14]["section"] == "150UB18"
    assert payload["members"][MEMBER_ST2_STRINGERS]["identity_status"] == \
        MEMBER_IDENTITY_ARCHITECTURAL_ONLY
    assert payload["section_verifications"]["B6"]["overall_status"] == \
        "PRINTED_SUPPORTS_RECORDED_CORRECTION_PENDING_HUMAN_REVIEW"
    assert payload["prior_evidence"] == {
        "M1.56H3": ARCHITECTURAL_COORDINATION_SCHEMA,
        "M1.56H4": STRUCTURAL_VERIFICATION_SCHEMA,
        "M1.56H5": STAIR_RECONCILIATION_SCHEMA,
    }
    assert len(payload["artifacts"]) == 34
    assert len(files) == 35
    assert files["report"].name == "member_assembly_resolution_report.json"
    for observation_id, name in payload["artifacts"].items():
        path = files[observation_id]
        assert path.name == name
        assert path.stat().st_size > 0
    for document in payload["source_documents"]:
        registered = DEFAULT_SOURCE_REGISTRY.by_id(document["source_id"])
        assert registered is not None
        assert document["document_sha256"] == registered.content_sha256


def test_report_artifact_never_claims_human_confirmation_or_authority(written):
    _, payload = written
    assert payload["human_confirmation"]["obtained"] is False
    assert payload["fabrication_authority"] is False
    assert payload["fabrication_ready"] is False
    for observation in payload["observations"]:
        assert observation["reviewer_confirmation"] is None
        assert observation["authority"]["fabrication_authority"] is False
        if observation["discipline"] == DISCIPLINE_STRUCTURAL:
            assert observation["review_status"] == REVIEW_AI_AWAITING_REVIEW
        else:
            assert observation["review_status"] == REVIEW_NOT_REQUIRED
    for member in payload["members"].values():
        assert member["human_review_status"] != REVIEW_HUMAN_CONFIRMED
        assert member["fabrication_authority"] is False
        assert member["fabrication_ready"] is False
