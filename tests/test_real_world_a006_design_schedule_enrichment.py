"""A006 DESIGN MEMBER SCHEDULE ENRICHMENT — ADDITIVE, SOURCE-VERIFIED VALUES.

WHAT THIS PROVES
================
The enrichment overlay adds only values printed on the cited schedule/detail, keeps a
superseded capture visible, leaves a conflicted field null, and never fills a length,
quantity or grid reference the drawings do not state. It admits no fabrication source and
does not change the frozen generation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-enrichment.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-enrichment-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import (  # noqa: E402
    generation_fingerprint,
)
from app.cad_engine.a006_design_member_register import (  # noqa: E402
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    design_member_schedule_candidates,
)
from app.cad_engine.a006_design_schedule_enrichment import (  # noqa: E402
    ENRICHMENT_SCHEMA,
    load_enrichment,
    parse_enrichment,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from tests.test_real_world_a006_design_source_extraction import (  # noqa: E402
    capture_available,
    design_store,
    generate,
)

REPO = Path(__file__).resolve().parents[1]
ENRICHMENT_PATH = (
    REPO / "artifacts" / "a006-design-source-captures" /
    "a006-design-member-schedule-enrichment.json")


@pytest.fixture(scope="module")
def setup():
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    enrichment = load_enrichment(ENRICHMENT_PATH)
    projection = design_member_schedule_candidates(
        register, enrichment=enrichment)
    base = design_member_schedule_candidates(register)
    return store, generation, register, enrichment, projection, base


def _row(projection, mark):
    return next(row for row in projection.rows if row.mark == mark)


def _observation(row, field, value, *, active=True):
    return next(
        item for item in row.field_observations
        if item["field"] == field and item["value"] == value
        and item["active"] is active)


# ======================================================================================
# 1. Only printed values are added, with their citation.
# ======================================================================================
def test_enrichment_adds_only_the_printed_values(setup):
    _, _, _, _, projection, base = setup

    f3 = _row(projection, "F3")
    assert f3.detail_reference == "9/S301"
    assert f3.stated_dimensions == ("1200x400x400D",)
    assert f3.length_mm is None
    citations = {item["citation"] for item in f3.field_observations
                 if item["field"] == "detail_reference" and item["active"]}
    assert any("S100 page 3 rev F" in citation for citation in citations)
    assert any("S101 page 4 rev F" in citation for citation in citations)
    assert any("S103 page 6 rev F" in citation for citation in citations)

    f1 = _row(projection, "F1")
    assert f1.detail_reference == "1/S100"
    assert f1.stated_dimensions == ("300W",)
    obs = _observation(f1, "detail_reference", "1/S100")
    assert obs["citation"] == (
        "38958_60 Sarsfield Structural drawings.pdf S301 page 9 rev F")

    f4 = _row(projection, "F4")
    assert f4.stated_dimensions == ("400Wx500D",)

    c1 = _row(projection, "C1")
    assert c1.detail_reference == "30/S102"
    assert c1.connection_references == ("30/S102",)

    b8 = _row(projection, "B8")
    assert b8.detail_reference == "30/S401"
    assert b8.connection_references == ("30/S401",)

    b16 = _row(projection, "B16")
    assert b16.detail_reference == "38/S101"
    assert b16.connection_references == ("38/S101",)

    # The base projection, without the overlay, has none of these new detail values.
    assert _row(base, "F3").detail_reference is None
    assert _row(base, "F1").detail_reference is None
    assert _row(base, "C1").detail_reference is None
    assert _row(base, "B8").detail_reference is None


# ======================================================================================
# 2. A superseded capture stays visible and the printed value resolves the field.
# ======================================================================================
def test_superseded_captures_are_preserved_and_the_printed_value_stands(setup):
    _, _, _, _, projection, _ = setup
    f3 = _row(projection, "F3")
    assert f3.detail_reference == "9/S301"
    assert "detail_reference" not in f3.conflicting_evidence

    for previous, page in (("SS301", 4), ("3/S301", 6)):
        item = _observation(f3, "detail_reference", previous, active=False)
        assert item["page_number"] == page
        assert item["note"]
        assert "Superseded by 9/S301" in item["note"]
        assert item["citation"].endswith(f"page {page} rev F")


# ======================================================================================
# 3. A contradicted detail is flagged, not chosen.
# ======================================================================================
def test_conflicting_evidence_is_flagged_and_left_null(setup):
    _, _, _, _, projection, _ = setup
    f4 = _row(projection, "F4")
    assert f4.detail_reference is None
    assert "detail_reference" in f4.conflicting_evidence
    conflict = next(item for item in f4.field_observations
                    if item["field"] == "detail_reference"
                    and item["classification"] == "CONFLICTING")
    assert "1000-wide pad/F5" in conflict["evidence_text"]
    assert any("400Wx500D" in item["evidence_text"]
               for item in f4.field_observations
               if item["field"] == "detail_reference")

    b8 = _row(projection, "B8")
    # The detail callout is retained; the detail's 250PFC is not substituted for B8's
    # schedule section.
    assert b8.section == "230PFC"
    assert b8.detail_reference == "30/S401"
    assert b8.evidence_conflicts
    assert any("250PFC" in statement and "230PFC" in statement
               for statement in b8.evidence_conflicts)


# ======================================================================================
# 4. Lengths, quantities and grid references stay null.
# ======================================================================================
def test_length_quantity_and_grid_are_not_filled(setup):
    _, _, _, _, projection, _ = setup
    for row in projection.rows:
        assert row.length_mm is None
        assert row.quantity is None
        assert row.grid_reference is None
        assert "length_mm" in row.missing_evidence
        assert "quantity" in row.missing_evidence
        assert "grid_reference" in row.missing_evidence
    f3 = _row(projection, "F3")
    assert f3.stated_dimensions == ("1200x400x400D",)
    assert f3.length_mm is None


# ======================================================================================
# 5. No fabrication source or mark enters, and only design roles are cited.
# ======================================================================================
def test_no_fabrication_source_enters(setup):
    _, _, register, enrichment, projection, _ = setup
    admitted = set(register.admitted_source_ids)
    for row in projection.rows:
        for item in row.field_observations:
            if item["source_id"] is not None:
                assert item["source_id"] in admitted
    assert all(observation.source.source_id in admitted
               for observation in enrichment.observations)
    assert all(rule.source.source_id in admitted for rule in enrichment.supersedes)
    assert all(source.source_id in admitted
               for conflict in enrichment.conflicts for source in conflict.sources)
    assert FABRICATION_COMPARISON_SOURCE_ID not in {
        observation.source.source_id for observation in enrichment.observations}


# ======================================================================================
# 6. Determinism and frozen-generation invariance.
# ======================================================================================
def test_enriched_projection_is_deterministic(setup):
    _, _, register, enrichment, projection, _ = setup
    again = design_member_schedule_candidates(register, enrichment=enrichment)
    assert json.dumps(projection.as_mapping(), sort_keys=True) == json.dumps(
        again.as_mapping(), sort_keys=True)


def test_frozen_generation_is_unchanged(setup):
    _, generation, register, enrichment, projection, _ = setup
    before = generation_fingerprint(generation)
    before_mapping = generation.as_mapping()
    before_rows = generation.schedule.rows
    assert projection.generation_fingerprint == before
    assert register.generation_fingerprint == before
    design_member_schedule_candidates(register, enrichment=enrichment)
    assert generation_fingerprint(generation) == before
    assert generation.as_mapping() == before_mapping
    assert generation.schedule.rows == before_rows
    assert generation.schedule.rows == ()
    assert projection.as_mapping()["design_generation_impact"] == "NONE"
    assert projection.as_mapping()["independent_verification"] is False
    assert projection.as_mapping()["fabrication_ready"] is False


# ======================================================================================
# 7. The overlay is validated, not silently accepted.
# ======================================================================================
def test_enrichment_schema_is_validated():
    with pytest.raises(ValueError):
        parse_enrichment({"schema": "not-the-schema"})
    with pytest.raises(ValueError):
        parse_enrichment({
            "schema": ENRICHMENT_SCHEMA,
            "observations": [{
                "mark": "X", "field": "detail_reference", "value": "1/S1",
                "classification": "INVENTED", "evidence_text": "x",
                "source": {"source_id": "s", "file_name": "f",
                           "drawing_number": "S1", "revision": "A",
                           "page_number": 1, "citation": "f S1 page 1 rev A"},
            }],
        })
