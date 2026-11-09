from app.cad_engine.end_connection_deductions import UNKNOWN_END, end_types_from_mapping
from app.cad_engine.end_type_proposer import (
    BASIS_CONFIRMED_RULE,
    BASIS_PROPOSED,
    apply_confirmed_rules,
    propose_end_types,
    runs_from_register,
    section_family,
    summarise,
)

GRID = {"x": {"A": 0, "B": 10000}, "y": {"1": 0, "2": 6000}}


def entry(instance, mark, section, start, end, confidence="HIGH", sheet="S102"):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": sheet,
            "start_mm": {"x": start[0], "y": start[1]}, "end_mm": {"x": end[0], "y": end[1]}, "confidence": confidence}


def propose(entries, classification=None):
    return propose_end_types(runs_from_register({"entries": entries}), classification, grid=GRID)


def printed(instance_ends):
    return {"ends": {i: {s: {"type": t, "basis": b, "evidence": "detail"} for s, (t, b) in sides.items()}
                     for i, sides in instance_ends.items()}}


def test_section_family():
    assert section_family("200UB30") == "UB"
    assert section_family("250UC73") == "UC"
    assert section_family("230PFC") == "PFC"
    assert section_family("250x250x8 SHS") == "SHS"
    assert section_family("200x100x5 RHJ") == "RHS"
    assert section_family("2/190x45 SG8 (timber, not steel)") == "TIMBER"
    assert section_family(None) is None


def test_ub_on_pfc_web_proposes_cleat_with_host_named():
    out = propose([entry("A", "B2", "200UB30", (0, 3000), (10000, 3000)),
                   entry("H", "B7", "200PFC", (10000, 0), (10000, 6000))])
    end = out["A"]["end"]
    assert (end.status, end.end_type, end.confidence, end.rule, end.basis) == (
        "PROPOSED", "STEEL_BEAM_WEB_CLEAT", "MEDIUM", "E1", BASIS_PROPOSED)
    assert end.host == "H" and "B7" in end.evidence and "grid B" in end.evidence


def test_member_on_shs_face_proposes_end_plate():
    out = propose([entry("A", "B15", "250UC73", (0, 3000), (10000, 3000)),
                   entry("H", "B17", "250x250x8 SHS", (10000, 0), (10000, 6000), confidence="MEDIUM")])
    end = out["A"]["end"]
    assert (end.end_type, end.rule, end.confidence) == ("END_PLATE_TO_SHS_FACE", "E2", "MEDIUM")


def test_uc_host_is_asked_not_guessed():
    out = propose([entry("A", "B5", "250UB31", (0, 3000), (10000, 3000)),
                   entry("H", "B15", "250UC73", (10000, 0), (10000, 6000))])
    assert out["A"]["end"].status == "ASK" and "flange or its web" in out["A"]["end"].evidence


def test_host_with_unknown_far_end_is_low_confidence():
    host = entry("H", "B7", "200PFC", (10000, 0), (10000, 0))
    host["end_mm"]["y"] = None
    out = propose([entry("A", "B5", "250UB31", (0, 3000), (10000, 3000)), host])
    end = out["A"]["end"]
    assert end.status == "PROPOSED" and end.confidence == "LOW" and "far end is not established" in end.evidence


def test_corner_and_continuation_are_asked():
    corner = propose([entry("A", "B15", "250UC73", (0, 0), (10000, 0)),
                      entry("H", "B17", "250x250x8 SHS", (10000, 0), (10000, 6000), confidence="MEDIUM")])
    assert corner["A"]["end"].status == "ASK" and "corner" in corner["A"]["end"].evidence
    inline = propose([entry("A", "B2", "200UB30", (0, 0), (5000, 0)), entry("C", "B2", "200UB30", (5000, 0), (10000, 0))])
    assert inline["A"]["end"].status == "ASK" and "splice" in inline["A"]["end"].evidence


def test_no_host_is_asked_and_names_the_grid():
    out = propose([entry("A", "B8", "230PFC", (0, 3000), (10000, 3000))])
    assert out["A"]["end"].status == "ASK" and "grid B" in out["A"]["end"].evidence


def test_low_confidence_run_is_not_read():
    out = propose([entry("A", "B8", "230PFC", (0, 3000), (10000, 3000), confidence="LOW")])
    assert out["A"]["start"].status == "ASK" and "LOW" in out["A"]["start"].evidence


def test_timber_runs_are_never_subjects():
    out = propose([entry("T", "B3", "2/190x45 SG8 (timber)", (0, 0), (5000, 0))])
    assert out == {}


def test_printed_ends_pass_through_unchanged():
    cl = printed({"A": {"end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    out = propose([entry("A", "B2", "200UB30", (0, 3000), (10000, 3000)),
                   entry("H", "B7", "200PFC", (10000, 0), (10000, 6000))], cl)
    assert out["A"]["end"].status == "PLACED" and out["A"]["end"].basis == "PRINTED_DETAIL"


def test_inferred_basis_is_not_treated_as_printed():
    cl = printed({"A": {"end": ("STEEL_BEAM_WEB_CLEAT", "INFERRED")}})
    out = propose([entry("A", "B2", "200UB30", (0, 3000), (10000, 3000)),
                   entry("H", "B7", "200PFC", (10000, 0), (10000, 6000))], cl)
    assert out["A"]["end"].status == "PROPOSED" and out["A"]["end"].rule == "E1"


def twin_entries(second_host=True):
    entries = [entry("A", "B2", "200UB30", (0, 1000), (10000, 1000)),
               entry("B", "B2", "200UB30", (0, 5000), (10000, 5000)),
               entry("H", "B7", "200PFC", (10000, 0), (10000, 6000 if second_host else 2000))]
    return entries


def test_twin_of_a_printed_end_is_proposed_high_via_e0():
    cl = printed({"A": {"start": ("TIMBER_FRAMING", "PRINTED_DETAIL"), "end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    out = propose(twin_entries(), cl)
    assert (out["B"]["start"].rule, out["B"]["start"].end_type, out["B"]["start"].confidence) == ("E0", "TIMBER_FRAMING", "HIGH")
    assert (out["B"]["end"].rule, out["B"]["end"].end_type) == ("E0", "STEEL_BEAM_WEB_CLEAT")


def test_twin_needs_the_same_host_and_the_same_grid_line():
    cl = printed({"A": {"start": ("TIMBER_FRAMING", "PRINTED_DETAIL"), "end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    no_host = propose(twin_entries(second_host=False), cl)   # B's end no longer meets B7
    assert no_host["B"]["end"].status == "ASK"
    shifted = twin_entries()
    shifted[1]["start_mm"]["x"] = 3000                      # B's free start is on a different line
    assert propose(shifted, cl)["B"]["start"].status == "ASK"


def test_proposals_are_not_usable_until_the_rule_is_confirmed():
    cl = printed({"A": {"end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    out = propose(twin_entries(), cl)
    mapping = apply_confirmed_rules(out, {})
    assert end_types_from_mapping(mapping)["B"] == (UNKNOWN_END, UNKNOWN_END)
    raw = {"ends": {"B": {"start": {"type": "TIMBER_FRAMING", "basis": BASIS_PROPOSED},
                          "end": {"type": "STEEL_BEAM_WEB_CLEAT", "basis": BASIS_PROPOSED}}}}
    assert end_types_from_mapping(raw)["B"] == (UNKNOWN_END, UNKNOWN_END)


def test_confirmation_needs_a_name_and_a_date():
    cl = printed({"A": {"start": ("TIMBER_FRAMING", "PRINTED_DETAIL"), "end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    out = propose(twin_entries(), cl)
    assert end_types_from_mapping(apply_confirmed_rules(out, {"E0": {"by": "Blair"}}))["B"] == (UNKNOWN_END, UNKNOWN_END)
    mapping = apply_confirmed_rules(out, {"E0": {"by": "Blair", "on": "2026-11-09"}})
    item = mapping["ends"]["B"]["end"]
    assert item["basis"] == BASIS_CONFIRMED_RULE and item["confirmed_by"] == "Blair" and item["rule"] == "E0"
    assert end_types_from_mapping(mapping)["B"] == ("TIMBER_FRAMING", "STEEL_BEAM_WEB_CLEAT")


def test_confirmed_rule_basis_without_a_person_is_refused_by_the_engine():
    raw = {"ends": {"B": {"start": {"type": "TIMBER_FRAMING", "basis": BASIS_CONFIRMED_RULE},
                          "end": {"type": "TIMBER_FRAMING", "basis": BASIS_CONFIRMED_RULE,
                                  "confirmed_by": "Blair", "confirmed_on": "2026-11-09"}}}}
    assert end_types_from_mapping(raw)["B"] == (UNKNOWN_END, "TIMBER_FRAMING")


def test_summary_counts_add_up():
    cl = printed({"A": {"end": ("STEEL_BEAM_WEB_CLEAT", "PRINTED_DETAIL")}})
    summary = summarise(propose(twin_entries(), cl))
    assert summary["counts"]["total"] == 6 and summary["counts"]["PLACED"] == 1
    assert summary["counts"]["PROPOSED_HIGH"] == 1 and summary["proposals_by_rule"] == {"E0": 1}
