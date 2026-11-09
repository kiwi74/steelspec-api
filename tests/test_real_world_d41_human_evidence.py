"""M1.36 — tests for the D41 human evidence update.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_d41_human_evidence.py -q

The tests are self-contained: they build the model from the module and do not
require the /tmp/m1_36 reports.  A build-time provenance check is included for
the pinned source and prior-milestone files when they are present.
"""
from __future__ import annotations

import copy

import pytest

from app.cad_engine import d41_human_evidence as m36


@pytest.fixture(scope="module")
def model():
    return m36.build_model(generated_at_utc="2026-11-01T00:00:00+00:00")


def test_model_is_deterministic():
    first = m36.build_model(generated_at_utc="2026-11-01T00:00:00+00:00")
    second = m36.build_model(generated_at_utc="2026-11-01T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    assert m36.model_fingerprint(first) == first["fingerprint"]


def test_pinned_inputs_unchanged():
    problems = m36.verify_pinned_inputs()
    assert problems == [], problems


def test_information_source_is_blair_and_not_engineering_approval(model):
    source = model["information_source"]
    assert source["name"] == "Blair"
    assert source["date"] == "2026-11-01"
    assert source["signed_engineering_confirmation"] is False
    assert source["design_authority"] is False
    assert source["evidence_class"] == "HUMAN_CONFIRMATION"
    assert "not engineering approval" in source["statement"]


def test_human_confirmation_register(model):
    register = model["human_confirmation_register"]
    assert register["count"] == 18
    ids = [item["confirmation_id"] for item in register["confirmations"]]
    assert ids == [f"HC-{index:02d}" for index in range(1, 18)] + ["HC-18"]
    topics = {item["topic"] for item in register["confirmations"]}
    for required in (
            "plate_dimensions", "bolt_designation", "cleat_thickness",
            "cleat_outline", "cleat_hole_positions", "bolt_positions",
            "weld_specification", "member_b14_designation",
            "member_b14_name", "member_b14_location", "fabrication_mark",
            "quantity", "fwar_definition", "hole_sizing_convention",
            "hole_sizing_exception", "hole_sizing_clarification",
            "fabs_010_authority"):
        assert required in topics, required
    by_id = {item["confirmation_id"]: item for item in register["confirmations"]}
    assert by_id["HC-15"]["status"] == "SUPERSEDED_PRESERVED"
    assert by_id["HC-16"]["status"] == "SUPERSEDED_PRESERVED"
    assert by_id["HC-18"]["status"] == "CURRENT"
    assert by_id["HC-18"]["value"]["general_allowance_mm"] == 4
    assert by_id["HC-18"]["provenance"]["information_source"] == \
        "User clarification supplied for M1.37"
    assert by_id["HC-18"]["provenance"][
        "signed_engineering_confirmation"] is False
    for item in register["confirmations"]:
        assert item["classification"] in m36.CLASSIFICATIONS
        assert item["scope"]


def test_b14_correction_preserves_prior_and_corrects_location(model):
    b14 = model["b14_correction"]
    assert b14["prior"]["location"] == "C3-C5"
    assert b14["prior"]["status"] == "CANDIDATE_SOURCE_GROUNDED"
    assert b14["prior"]["preserved"] is True
    assert b14["prior"]["preserved_status"] == "SUPERSEDED_PRESERVED"
    assert b14["corrected"]["mark"] == "B14"
    assert b14["corrected"]["name"] == "B14 STRINGER"
    assert b14["corrected"]["section"] == "150UB18"
    assert b14["corrected"]["location"] == "gridlines 5-6"
    assert b14["corrected"]["status"] == "HUMAN_CORRECTED_CONFIRMED"
    assert "not deleted" in b14["preservation_rule"]


def test_hole_sizing_rule_current_and_historical(model):
    rule = model["hole_sizing_rule"]
    current = rule["current_rule"]
    historical = rule["historical_rule"]
    assert current["confirmation_id"] == "HC-18"
    assert current["allowance_mm"] == 4
    assert current["example"] == {"bolt": "M16", "hole_mm": 20}
    assert current["is_engineering_standard"] is False
    assert current["is_universal_rule"] is False
    assert len(current["application_conditions"]) == 3
    assert historical["status"] == "SUPERSEDED_PRESERVED"
    assert historical["confirmation_ids"] == ["HC-15", "HC-16"]
    assert historical["normal_allowance_mm"] == 2
    assert historical["normal_example"] == {"bolt": "M16", "hole_mm": 18}
    assert historical["masonry_exception_mm"] == 4
    assert historical["superseded_by"] == "HC-18"
    assert rule["applied_to_d41"] is False
    assert rule["is_engineering_standard"] is False
    assert rule["is_universal_rule"] is False
    assert rule["d41_project_hole_diameter"] is None
    assert rule["d41_status"] == "UNRESOLVED"
    joined = " ".join(rule["observations"])
    assert "arithmetically consistent" in joined
    assert "not applied" in joined


def test_m136_correction_preserves_historical_rule(model):
    correction = model["m136_correction"]
    assert correction["previous_status"] == "SUPERSEDED_PRESERVED"
    assert correction["current_status"] == "CURRENT"
    assert correction["current_confirmation_id"] == "HC-18"
    assert correction["historical_confirmation_ids"] == ["HC-15", "HC-16"]
    assert correction["historical_statement_preserved"] is True
    assert correction["historical_statement_deleted"] is False
    assert correction["d41_gate_changed"] is False
    assert correction["d41_gate"] == "REFUSED"
    assert correction["d41_hole_diameter_resolved"] is False
    assert len(correction["previous_locations"]) >= 10
    assert any("HC-15" in item for item in correction["previous_locations"])
    assert any("D41-F16" in item for item in correction["previous_locations"])


def test_confirmed_and_corrected_facts(model):
    facts = {fact["fact_id"]: fact for fact in
             model["evidence_register"]["facts"]}
    assert facts["D41-F01"]["value"] == {"width_mm": 350, "height_mm": 250}
    assert facts["D41-F02"]["value"] == 10
    assert facts["D41-F05"]["value"] == 10
    assert facts["D41-F06"]["value"].startswith("6 mm continuous fillet")
    assert facts["D41-F07"]["value"] == "B14"
    assert facts["D41-F08"]["value"] == "150UB18"
    assert facts["D41-F09"]["value"] == "B14 STRINGER"
    assert facts["D41-F10"]["value"] == "gridlines 5-6"
    assert facts["D41-F10"]["resolution"] == "HUMAN_CORRECTED"
    assert facts["D41-F11"]["value"] == "010"
    assert facts["D41-F12"]["value"] == 1


def test_missing_geometry_stays_missing(model):
    facts = {fact["fact_id"]: fact for fact in
             model["evidence_register"]["facts"]}
    for fact_id in ("D41-F13", "D41-F14", "D41-F15", "D41-F16",
                    "D41-F17", "D41-F23", "D41-F24"):
        assert facts[fact_id]["value"] is None, fact_id
        assert facts[fact_id]["blocking"] is True, fact_id
    assert facts["D41-F16"]["resolution"] == "UNRESOLVED"
    assert facts["D41-F17"]["resolution"] == "UNRESOLVED"
    assert facts["D41-F19"]["value"] is None  # steel grade


def test_fabs_010_authority_is_recorded_but_not_promoted(model):
    fabs = model["fabs_010_register"]
    statement = fabs["human_authority_statement"]
    assert statement["represents_approved_engineering_design"] is True
    assert statement[
        "contains_fabrication_decisions_not_explicitly_shown_on_structural_drawings"
    ] is True
    assert statement["engineering_approval"] is False
    assert statement["item_level_classification"] == "UNRESOLVED"
    policy = fabs["promotion_policy"]
    assert policy["fabs_010_is_generation_evidence"] is False
    assert policy["design_authority"] is False
    assert policy["non_explicit_values_require_item_level_confirmation"] is True


def test_s402_vs_fabs_010_comparison(model):
    comparison = model["s402_vs_fabs_010"]
    assert comparison["count"] == 17
    rows = {row["row_id"]: row for row in comparison["rows"]}
    assert rows["CMP-02"]["explicit_on_s402"] is True   # thickness
    assert rows["CMP-06"]["explicit_on_s402"] is False  # cleat outline
    assert rows["CMP-06"]["fabs_010_role"].startswith("REPRESENTED_IN_FABS_010")
    assert rows["CMP-08"]["explicit_on_s402"] is False  # cleat holes
    assert rows["CMP-09"]["explicit_on_s402"] is False  # bolt positions
    assert rows["CMP-10"]["classification"] == \
        "CONVENTION_RECORDED_DESIGN_VALUE_UNRESOLVED"
    assert rows["CMP-15"]["classification"] == "HUMAN_CONFIRMED"
    assert rows["CMP-16"]["classification"] == "UNRESOLVED"
    assert not any(row["promotion_allowed"] for row in comparison["rows"])
    assert comparison["summary"]["promotion_allowed_rows"] == []


def test_readiness_refuses_fabrication_and_approval(model):
    readiness = model["readiness"]
    assert readiness["gate"] == "REFUSED"
    assert readiness["fabrication_ready"] is False
    assert readiness["engineering_approved"] is False
    assert readiness["engineering_review_candidate"] is False
    assert readiness["partial_controlled_geometry_draft_permitted"] is True
    assert readiness["verdict"] == m36.VERDICT
    status = {item["field_id"]: item for item in readiness["seven_item_status"]}
    assert status["fabrication_mark_and_quantity"]["status"] == "HUMAN_CONFIRMED"
    assert status["member_b14_150ub18_occurrence"]["status"] == \
        "HUMAN_CORRECTED_CONFIRMED"
    assert status["cleat_outline_and_dimensions"]["status"] == \
        "PARTIAL_THICKNESS_ONLY"
    assert status["hole_diameter_and_spec"]["status"] == \
        "PARTIAL_CONVENTION_RECORDED"
    assert status["steel_grade"]["status"] == "UNRESOLVED"
    assert status["bolt_positions_and_allocation"]["status"] == "UNRESOLVED"
    assert status["drawing_units"]["status"] == "UNRESOLVED"
    assert not any(item["gate_eligible"] for item in status.values())
    assert readiness["counts"] == {
        "seven_items": 7,
        "human_confirmed_or_corrected": 2,
        "partial": 2,
        "unresolved": 3,
        "gate_eligible": 0,
    }


def test_documentary_observations_keep_fwar_and_heading_open(model):
    observations = {item["subject"]: item for item in
                    model["documentary_observations"]}
    assert observations["FWAR definition"]["status"] == "UNRESOLVED"
    assert observations[
        "Applicable standards and general fabrication notes section"
    ]["status"] == "HUMAN_REPORTED_HEADING_NOT_LOCATED"
    assert observations["FABS 010 hole note"]["status"] == \
        "OBSERVATION_NOT_APPLIED"


def test_knowledge_status_and_fabs_value_classification(model):
    knowledge = model["knowledge_status"]
    assert any("+4 mm" in item for item in
               knowledge["recorded_convention_not_project_value"])
    assert any("superseded" in item for item in
               knowledge["recorded_convention_not_project_value"])
    assert any("not an application" in item for item in
               knowledge["inferred_explicitly_not_adopted"])
    assert any("Cleat outline" in item for item in knowledge["unresolved"])
    for item in model["fabs_010_register"]["represented_values"]:
        assert item["classification"] in m36.FABS_VALUE_CLASSIFICATIONS
        if not item["explicit_on_s402"]:
            assert item["classification"] != \
                "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402"
    cleat = [item for item in model["fabs_010_register"]["represented_values"]
             if item["property"] == "cleat"][0]
    assert cleat["classification"] == (
        "NOT_EXPLICIT_ON_S402_UNCLASSIFIED_DESIGN_OR_FABRICATION_DECISION")


def test_validate_model_accepts_the_honest_model(model):
    assert m36.validate_model(model) == []


def test_forged_hole_diameter_is_rejected(model):
    forged = copy.deepcopy(model)
    facts = {fact["fact_id"]: fact for fact in
             forged["evidence_register"]["facts"]}
    facts["D41-F16"]["value"] = 18
    problems = m36.validate_model(forged)
    assert any("hole diameter 18 was adopted" in problem
               for problem in problems)


def test_forged_missing_geometry_is_rejected(model):
    forged = copy.deepcopy(model)
    facts = {fact["fact_id"]: fact for fact in
             forged["evidence_register"]["facts"]}
    facts["D41-F13"]["value"] = {"width_mm": 80, "length_mm": 120}
    problems = m36.validate_model(forged)
    assert any("D41-F13: missing geometry was populated" in problem
               for problem in problems)


def test_forged_correction_cannot_delete_history_or_change_gate(model):
    forged = copy.deepcopy(model)
    forged["m136_correction"]["historical_statement_preserved"] = False
    forged["m136_correction"]["historical_statement_deleted"] = True
    forged["m136_correction"]["d41_gate_changed"] = True
    forged["m136_correction"]["d41_gate"] = "PASS"
    problems = m36.validate_model(forged)
    assert any("historical hole statement was not preserved" in problem
               for problem in problems)
    assert any("historical hole statement was deleted" in problem
               for problem in problems)
    assert any("hole correction changed the D41 gate" in problem
               for problem in problems)
    assert any("hole correction set the D41 gate to PASS" in problem
               for problem in problems)


def test_forged_hole_rule_application_is_rejected(model):
    forged = copy.deepcopy(model)
    forged["hole_sizing_rule"]["applied_to_d41"] = True
    forged["hole_sizing_rule"]["d41_project_hole_diameter"] = 18
    problems = m36.validate_model(forged)
    assert any("hole convention is applied to D41" in problem
               for problem in problems)
    assert any("supplied a project hole diameter" in problem
               for problem in problems)


def test_forged_b14_prior_deletion_is_rejected(model):
    forged = copy.deepcopy(model)
    forged["b14_correction"]["prior"]["location"] = "gridlines 5-6"
    problems = m36.validate_model(forged)
    assert any("B14 prior location C3-C5 was not preserved" in problem
               for problem in problems)


def test_forged_fabs_promotion_is_rejected(model):
    forged = copy.deepcopy(model)
    forged["fabs_010_register"]["promotion_policy"]["design_authority"] = True
    forged["s402_vs_fabs_010"]["rows"][5]["promotion_allowed"] = True
    problems = m36.validate_model(forged)
    assert any("FABS 010 is promoted to design authority" in problem
               for problem in problems)
    assert any("non-explicit FABS 010 value promoted" in problem
               for problem in problems)


def test_forged_fabs_value_promotion_is_rejected(model):
    forged = copy.deepcopy(model)
    cleat = [item for item in forged["fabs_010_register"]["represented_values"]
             if item["property"] == "cleat"][0]
    cleat["classification"] = \
        "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402"
    problems = m36.validate_model(forged)
    assert any("promoted to design representation without being explicit" in
               problem for problem in problems)


def test_forged_readiness_and_approval_are_rejected(model):
    forged = copy.deepcopy(model)
    forged["readiness"]["gate"] = "PASS"
    forged["readiness"]["fabrication_ready"] = True
    forged["readiness"]["engineering_approved"] = True
    forged["readiness"]["engineering_review_candidate"] = True
    problems = m36.validate_model(forged)
    assert any("readiness gate is not REFUSED" in problem
               for problem in problems)
    assert any("fabrication readiness" in problem for problem in problems)
    assert any("engineering approval" in problem for problem in problems)
    assert any("engineering-review candidate" in problem
               for problem in problems)


def test_forged_gate_eligible_field_is_rejected(model):
    forged = copy.deepcopy(model)
    forged["readiness"]["seven_item_status"][4]["gate_eligible"] = True
    problems = m36.validate_model(forged)
    assert any("field is gate-eligible without signed engineering evidence"
               in problem for problem in problems)


def test_forged_source_and_signed_confirmation_are_rejected(model):
    forged = copy.deepcopy(model)
    forged["information_source"]["name"] = "Anonymous"
    forged["information_source"]["signed_engineering_confirmation"] = True
    problems = m36.validate_model(forged)
    assert any("information_source is not Blair" in problem
               for problem in problems)
    assert any("presented as signed engineering confirmation" in problem
               for problem in problems)


def test_forged_fwar_closure_is_rejected(model):
    forged = copy.deepcopy(model)
    for item in forged["documentary_observations"]:
        if item["subject"] == "FWAR definition":
            item["status"] = "RESOLVED"
    problems = m36.validate_model(forged)
    assert any("FWAR definition is not recorded as unresolved" in problem
               for problem in problems)


def test_report_and_csv_do_not_claim_approval(model):
    report = m36.report_markdown(model)
    for marker in ("M1.36", "Blair", "gridlines 5-6", "C3-C5",
                   "18 mm", "20 mm", "REFUSED", "not fabrication",
                   "not engineering-approved", "FABS 010"):
        assert marker in report, marker
    for forbidden in ("FABRICATION READY: YES",
                      "ENGINEERING APPROVED: TRUE",
                      "APPROVED FOR FABRICATION"):
        assert forbidden not in report
    csv_text = m36.comparison_csv(model)
    assert csv_text.count("\n") == 18  # header + 17 rows
    assert "CMP-10" in csv_text
    assert "CONVENTION_RECORDED_DESIGN_VALUE_UNRESOLVED" in csv_text
