"""M1.56H7 — REAL SARSFIELD MEMBER OCCURRENCE AND TAKEOFF TESTS.

The tests use the actual registered Sarsfield architectural A1/A3 PDFs and the registered
structural PDF.  No production database, Supabase, migration, catalogue, deployment, CAD,
drawing or fabrication output is touched.

What the tests prove:

  * five printed plan occurrences are recorded (B5 S102; B6 S101 line with two labels;
    B6 S102; B14 S101; ST2 A1), and schedule rows are not counted as members;
  * B6's two labels on one S101 line are counted once, and the S101/S102 occurrences are
    not proven to be the same or different physical members;
  * B5 and B6 grid assignments are partial (letter band only); B14 and ST2 have printed
    grid witnesses;
  * no member length, support-to-support distance or quantity is established anywhere;
  * the ST2 pitch length is a separately labelled derived estimate, never a takeoff or
    fabrication dimension;
  * no quantity defaults to one;
  * AI readings cannot be promoted;
  * nothing is fabrication-ready;
  * the H1–H6 and M1.56G protections remain intact.
"""
from __future__ import annotations

import csv
import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://member-takeoff.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "member-takeoff-placeholder-not-a-credential")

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
    MEMBER_ASSEMBLY_SCHEMA,
    MEMBER_B5,
    MEMBER_B6,
    MEMBER_B14,
    MEMBER_ST2_STRINGERS,
)
from app.cad_engine.member_occurrence_takeoff import (  # noqa: E402
    A1_SOURCE_ID,
    A3_SOURCE_ID,
    DERIVED_STATUS,
    GRID_ESTABLISHED,
    GRID_PARTIAL,
    LENGTH_DERIVED,
    LENGTH_NOT_ESTABLISHED,
    LENGTH_PRINTED,
    MEMBER_TAKEOFF_SCHEMA,
    MEMBER_TAKEOFF_VERSION,
    OCCURRENCE_ARCHITECTURAL_ONLY,
    OCCURRENCE_PHYSICAL_UNRESOLVED,
    OCCURRENCE_REPEATED_SAME_LINE,
    QTY_NOT_ESTABLISHED,
    STRUCTURAL_SOURCE_ID,
    DerivedGeometry,
    MarkTakeoffSummary,
    MemberOccurrence,
    build_member_takeoff_report,
    write_member_takeoff_report,
)
from app.cad_engine.stair_identity_reconciliation import (  # noqa: E402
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
    return build_member_takeoff_report(sources)


@pytest.fixture(scope="module")
def written(report, sources, tmp_path_factory):
    directory = tmp_path_factory.mktemp("m156h7-member-takeoff")
    files = write_member_takeoff_report(report, sources, directory)
    payload = json.loads(files["json"].read_text(encoding="utf-8"))
    csv_rows = list(csv.DictReader(
        files["csv"].read_text(encoding="utf-8").splitlines()))
    return files, payload, csv_rows


def _occurrence(report, occurrence_id):
    return next(
        occurrence for occurrence in report.occurrences
        if occurrence.occurrence_id == occurrence_id)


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
    assert len(architectural) == 16
    assert len(structural) == 26
    assert len(report.observations) == 42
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
# 2. Occurrences and grids
# ======================================================================================
def test_five_printed_plan_occurrences_are_recorded(report):
    assert len(report.occurrences) == 5
    assert {occurrence.occurrence_id for occurrence in report.occurrences} == {
        "B5-S102-LABEL-1",
        "B6-S101-LINE-1",
        "B6-S102-LINE-1",
        "B14-S101-LABEL-1",
        "ST2-A1-P8-LABEL-1",
    }


def test_b5_occurrence_is_a_partial_grid_with_no_length_or_quantity(report):
    b5 = _occurrence(report, "B5-S102-LABEL-1")
    assert (b5.mark, b5.section, b5.sheet, b5.revision, b5.page) == \
        (MEMBER_B5, "250UB31", "S102", "F", 5)
    assert b5.grid_assignment_status == GRID_PARTIAL
    assert b5.adjacent_gridlines == ("C", "D")
    assert "C and D" in b5.grid_location
    assert b5.printed_label_count == 1
    assert b5.length_status == LENGTH_NOT_ESTABLISHED
    assert b5.member_length_mm is None
    assert b5.support_to_support_mm is None
    assert b5.quantity_status == QTY_NOT_ESTABLISHED
    assert b5.quantity is None
    assert "B8" in b5.adjacent_printed_marks


def test_b6_repeated_labels_are_counted_once_per_line(report):
    s101 = _occurrence(report, "B6-S101-LINE-1")
    s102 = _occurrence(report, "B6-S102-LINE-1")
    assert s101.printed_label_count == 2
    assert s101.occurrence_status == OCCURRENCE_REPEATED_SAME_LINE
    assert "same S101 beam line" in " ".join(s101.notes)
    assert s102.printed_label_count == 1
    summary = report.mark_summaries[MEMBER_B6]
    assert summary.printed_label_occurrences == 3
    assert summary.candidate_physical_occurrences == 2
    assert "UNRESOLVED" in summary.cross_sheet_identity_status
    assert summary.quantity is None
    assert summary.quantity_status == QTY_NOT_ESTABLISHED


def test_b14_occurrence_uses_the_printed_numeric_grid_witnesses(report):
    b14 = _occurrence(report, "B14-S101-LABEL-1")
    assert b14.grid_assignment_status == GRID_ESTABLISHED
    assert b14.adjacent_gridlines == ("5", "6")
    assert set(b14.grid_witness_observation_ids) == {
        "S101-P4-GRID-5", "S101-P4-GRID-6", "S101-P4-B14-STAIR-LOCATION"}
    assert b14.printed_label_count == 1
    assert b14.member_length_mm is None
    assert b14.quantity is None


def test_st2_occurrence_is_architectural_only_with_no_structural_quantity(report):
    st2 = _occurrence(report, "ST2-A1-P8-LABEL-1")
    assert st2.occurrence_status == OCCURRENCE_ARCHITECTURAL_ONLY
    assert st2.sheet == "A1" and st2.page == 8 and st2.revision == "C"
    assert st2.grid_assignment_status == GRID_ESTABLISHED
    assert st2.adjacent_gridlines == ("K", "1", "2")
    assert st2.printed_dimensions
    assert st2.member_length_mm is None
    assert st2.quantity is None
    summary = report.mark_summaries[MEMBER_ST2_STRINGERS]
    assert summary.quantity is None
    assert summary.quantity_status == QTY_NOT_ESTABLISHED
    assert summary.architectural_quantity == 2
    assert "each side" in summary.architectural_quantity_basis
    assert "architectural" in summary.architectural_quantity_basis.lower()


# ======================================================================================
# 3. Dimensions and derived geometry
# ======================================================================================
def test_no_takeoff_occurrence_has_a_member_length(report):
    for occurrence in report.occurrences:
        assert occurrence.length_status == LENGTH_NOT_ESTABLISHED
        assert occurrence.member_length_mm is None
        assert occurrence.support_to_support_status == LENGTH_NOT_ESTABLISHED
        assert occurrence.support_to_support_mm is None
        assert occurrence.dimension_reference is None or \
            occurrence.mark == MEMBER_ST2_STRINGERS


def test_st2_derived_pitch_is_labelled_and_not_a_fabrication_dimension(report):
    geometry = report.derived_geometry
    assert geometry.risers == 15
    assert geometry.riser_mm == 181
    assert geometry.treads == 14
    assert geometry.tread_mm == 305
    assert geometry.going_mm == 280
    assert geometry.width_mm == 1000
    assert geometry.total_rise_mm == 2715
    assert geometry.total_going_mm == 3920
    assert abs(geometry.pitch_length_mm - 4768.399) < 0.01
    assert abs(geometry.pitch_angle_deg - 34.707) < 0.01
    assert geometry.status == DERIVED_STATUS
    payload = geometry.as_dict()
    assert payload["fabrication_dimension"] is False
    assert payload["status"] == DERIVED_STATUS
    assert payload["stringer_cut_length_status"] == LENGTH_NOT_ESTABLISHED
    assert payload["end_preparation_status"] == LENGTH_NOT_ESTABLISHED
    assert payload["structural_design_status"] == \
        "NO_STRUCTURAL_MEMBER_MARK_OR_SECTION_LOCATED"


# ======================================================================================
# 4. Adversarial guards
# ======================================================================================
def test_incorrect_physical_instance_counts_are_refused(report):
    occurrence = _occurrence(report, "B5-S102-LABEL-1")
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, quantity=2)
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, quantity=1)
    summary = report.mark_summaries[MEMBER_B6]
    with pytest.raises(ValueError):
        dataclasses.replace(summary, quantity=3)


def test_incorrect_grid_assignment_is_refused(report):
    occurrence = _occurrence(report, "B5-S102-LABEL-1")
    with pytest.raises(ValueError):
        dataclasses.replace(
            occurrence,
            grid_assignment_status=GRID_ESTABLISHED,
            grid_witness_observation_ids=())
    assert occurrence.grid_assignment_status == GRID_PARTIAL


def test_unsupported_member_lengths_are_refused(report):
    occurrence = _occurrence(report, "B14-S101-LABEL-1")
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, member_length_mm=5000)
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, length_status=LENGTH_PRINTED)
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, length_status=LENGTH_DERIVED)
    summary = report.mark_summaries[MEMBER_B14]
    with pytest.raises(ValueError):
        dataclasses.replace(summary, length_status=LENGTH_PRINTED)


def test_incorrect_support_to_support_assumptions_are_refused(report):
    occurrence = _occurrence(report, "B6-S102-LINE-1")
    with pytest.raises(ValueError):
        dataclasses.replace(occurrence, support_to_support_mm=4000)
    assert occurrence.support_to_support_mm is None


def test_scaled_or_derived_dimensions_cannot_be_labelled_printed(report):
    geometry = report.derived_geometry
    with pytest.raises(ValueError):
        dataclasses.replace(geometry, status="PRINTED")
    assert geometry.status == DERIVED_STATUS
    assert geometry.as_dict()["fabrication_dimension"] is False


def test_missing_quantities_never_default_to_one(report):
    assert all(occurrence.quantity is None for occurrence in report.occurrences)
    assert all(
        summary.quantity is None
        for summary in report.mark_summaries.values())
    assert report.mark_summaries[MEMBER_B5].quantity_status == \
        QTY_NOT_ESTABLISHED
    assert report.mark_summaries[MEMBER_B6].quantity_status == \
        QTY_NOT_ESTABLISHED
    assert report.mark_summaries[MEMBER_B14].quantity_status == \
        QTY_NOT_ESTABLISHED
    assert report.mark_summaries[MEMBER_ST2_STRINGERS].quantity_status == \
        QTY_NOT_ESTABLISHED
    assert report.mark_summaries[MEMBER_ST2_STRINGERS].architectural_quantity == 2


def test_ai_pending_structural_reading_cannot_be_promoted(sources, report):
    observation = next(
        observation for observation in report.observations
        if observation.observation_id == "S101-P4-GRID-K-B6-WITNESS")
    confirmation = ReviewerConfirmation(
        reviewer_identity="test-reviewer-not-a-real-human",
        reviewer_role="TEST_FIXTURE",
        confirmed_at="2026-11-04T00:00:00+13:00",
        review_reference="H7-TEST-ONLY",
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


def test_nothing_is_fabrication_ready(report):
    payload = report.as_dict()
    assert payload["fabrication_authority"] is False
    assert payload["fabrication_ready"] is False
    assert payload["human_confirmation"]["obtained"] is False
    assert all(
        occurrence.fabrication_ready is False
        for occurrence in report.occurrences)
    assert all(
        summary.fabrication_ready is False
        for summary in report.mark_summaries.values())
    assert assess_fabrication_ready(d32_evidence()).status == \
        GATE_D_FABRICATION_REFUSED


# ======================================================================================
# 5. Existing protections
# ======================================================================================
def test_existing_h1_h6_and_m156g_protections_remain(sources):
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
    assert MEMBER_ASSEMBLY_SCHEMA == \
        "steelspec-member-assembly-resolution-1"
    assert len(H4_SHEETS) == 3
    assert {
        fact.observation_id
        for fact in H4_FACTS_BY_SHEET[H4_SHEETS[0].label]
    } >= {"S101-P4-B5-SECTION", "S101-P4-B6-SECTION", "S101-P4-B14-SECTION"}


# ======================================================================================
# 6. Commercial artifact
# ======================================================================================
def test_takeoff_artifact_contains_the_schedule_and_blockers(written):
    files, payload, csv_rows = written
    assert payload["schema"] == MEMBER_TAKEOFF_SCHEMA
    assert payload["version"] == MEMBER_TAKEOFF_VERSION
    assert len(payload["observations"]) == 42
    assert len(payload["occurrences"]) == 5
    assert len(payload["mark_summaries"]) == 4
    assert payload["derived_geometry"]["status"] == DERIVED_STATUS
    assert payload["derived_geometry"]["fabrication_dimension"] is False
    assert len(payload["unresolved_facts"]) == 7
    assert len(payload["fabrication_blockers"]) == 8
    assert payload["fabrication_authority"] is False
    assert payload["fabrication_ready"] is False
    assert payload["human_confirmation"]["obtained"] is False
    assert len(payload["artifacts"]) == 42
    assert len(files) == 45
    assert files["json"].name == "member_occurrence_takeoff.json"
    assert files["csv"].name == "member_occurrence_schedule.csv"
    assert files["markdown"].name == "member_occurrence_schedule.md"
    assert len(csv_rows) == 5
    assert {row["occurrence_id"] for row in csv_rows} == {
        "B5-S102-LABEL-1", "B6-S101-LINE-1", "B6-S102-LINE-1",
        "B14-S101-LABEL-1", "ST2-A1-P8-LABEL-1"}
    for row in csv_rows:
        assert row["quantity"] == QTY_NOT_ESTABLISHED
        assert row["length_mm"] == ""
        assert row["length_status"] == LENGTH_NOT_ESTABLISHED
    st2_row = next(row for row in csv_rows
                   if row["occurrence_id"] == "ST2-A1-P8-LABEL-1")
    assert st2_row["architectural_quantity"] == "2 per stair (architectural only)"
    b6_rows = [row for row in csv_rows if row["mark"] == MEMBER_B6]
    assert sum(int(row["printed_label_count"]) for row in b6_rows) == 3
    markdown = files["markdown"].read_text(encoding="utf-8")
    assert "QTY NOT ESTABLISHED" in markdown
    assert DERIVED_STATUS in markdown
    assert "No fabrication authority" in markdown
    for document in payload["source_documents"]:
        registered = DEFAULT_SOURCE_REGISTRY.by_id(document["source_id"])
        assert registered is not None
        assert document["document_sha256"] == registered.content_sha256


def test_takeoff_artifact_never_claims_human_confirmation_or_authority(written):
    _, payload, _ = written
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
    for occurrence in payload["occurrences"]:
        assert occurrence["fabrication_authority"] is False
        assert occurrence["fabrication_ready"] is False
        assert occurrence["quantity"] is None
        assert occurrence["member_length_mm"] is None
    for summary in payload["mark_summaries"].values():
        assert summary["fabrication_authority"] is False
        assert summary["fabrication_ready"] is False
        assert summary["quantity"] is None
