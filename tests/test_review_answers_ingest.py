import copy

from app.cad_engine.end_connection_deductions import (
    BASIS_FABRICATOR_ANSWER,
    BASIS_PRINTED_DETAIL,
    UNKNOWN_END,
    cut_length,
    end_types_from_mapping,
    table_from_mapping,
)
from app.cad_engine.review_answers_ingest import (
    answers_from_export,
    apply_position_actions,
    build_classification,
    ingest_answers,
)
from app.cad_engine.shop_issues_list import RoleList

ROLES = RoleList.of("Blair Ashton", "Blair")
GRID = {"x": {"A": 0, "B": 10000}, "y": {"1": 0, "2": 6000}}


def doc(qid, choice, by="Blair Ashton", at="2026-11-10T01:02:03Z", **extra):
    base = {"qid": qid, "group": "x", "title": qid, "status": "ANSWERED", "choice": choice, "label": choice,
            "note": "", "by": by, "at": at, "source": "blair-review-page"}
    base.update(extra)
    return base


def entry(instance, mark, section, start, end, sheet="S102"):
    return {"instance": instance, "mark": mark, "schedule_section": section, "sheet": sheet,
            "start_mm": {"x": start[0], "y": start[1]}, "end_mm": {"x": end[0], "y": end[1]},
            "scaled_length_mm": abs(end[0] - start[0]) + abs(end[1] - start[1]),
            "status": "SCALED_UNCONFIRMED", "confidence": "HIGH"}


def register():
    return {"grid_mm_from_A_and_1": GRID, "entries": [
        entry("B5-a", "B5", "250UB31", (0, 3000), (9000, 3000)),
        entry("B7-C", "B7", "200PFC", (0, 0), (0, 6000)),
    ]}


def test_export_reading_drops_withdrawn_and_keeps_latest():
    raw = {"answers": [doc("rule-e0", "NO", at="2026-11-10T01:00:00Z"), doc("rule-e0", "YES", at="2026-11-10T02:00:00Z"),
                       doc("rule-e1", "YES", status="WITHDRAWN")]}
    out = answers_from_export(raw)
    assert [(d["qid"], d["choice"]) for d in out] == [("rule-e0", "YES")]
    listing = [{"id": "rule-e2", "data": doc("rule-e2", "YES")}]
    assert answers_from_export(listing)[0]["qid"] == "rule-e2"


def test_only_role_list_members_are_applied():
    result = ingest_answers([doc("rule-e0", "YES", by="Chad test"), doc("rule-e1", "YES", by="blair  ashton")], ROLES)
    assert result.rule_confirmations == {"E1": {"by": "blair  ashton", "on": "2026-11-10"}}
    assert result.ignored == [{"qid": "rule-e0", "by": "Chad test", "reason": "NOT ON THE FABRICATOR ROLE LIST"}]


def test_answer_without_name_or_date_is_ignored():
    result = ingest_answers([doc("rule-e0", "YES", by=""), doc("rule-e1", "YES", at="")], ROLES)
    assert result.rule_confirmations == {} and len(result.ignored) == 2


def test_rule_not_confirmed_goes_to_followups_and_unconfirmed_rule_stays_unused():
    result = ingest_answers([doc("rule-e1", "DEPENDS", note="not when the PFC is light")], ROLES)
    assert result.rule_confirmations == {}
    assert result.followups[0]["qid"] == "rule-e1" and "not confirmed" in result.followups[0]["what"]


def test_end_answer_needs_a_real_type_and_other_is_never_an_end_type():
    result = ingest_answers([doc("end-b5a-end", "BLOCK_WALL", note="wall at D"),
                             doc("end-b8a-end", "OTHER", note="fin plate"),
                             doc("end-b7j-start", "NOT_A_TYPE")], ROLES)
    item = result.end_answers["B5-a"]["end"]
    assert item["type"] == "BLOCK_WALL" and item["basis"] == BASIS_FABRICATOR_ANSWER
    assert item["confirmed_by"] == "Blair Ashton" and item["confirmed_on"] == "2026-11-10"
    assert "B8-a" not in result.end_answers and "B7-J" not in result.end_answers
    assert len(result.followups) == 2


def test_fabricator_answer_basis_is_used_only_with_a_name_and_a_date():
    ok = {"ends": {"X": {"start": {"type": "BLOCK_WALL", "basis": BASIS_FABRICATOR_ANSWER,
                                   "confirmed_by": "Blair", "confirmed_on": "2026-11-10"},
                         "end": {"type": "BLOCK_WALL", "basis": BASIS_FABRICATOR_ANSWER, "confirmed_by": "Blair"}}}}
    assert end_types_from_mapping(ok)["X"] == ("BLOCK_WALL", UNKNOWN_END)


def test_apply_similar_and_shop_scope_are_recorded():
    result = ingest_answers([doc("end-s103top-start", "BLOCK_WALL", scope="SHOP", standardKey="west-wall"),
                             doc("end-s103bot-start", "BLOCK_WALL", via="apply-similar", **{"from": "end-s103top-start"})], ROLES)
    assert result.shop_standards == [{"key": "west-wall", "choice": "BLOCK_WALL", "from": "end-s103top-start",
                                      "by": "Blair Ashton", "on": "2026-11-10"}]
    assert "applied from end-s103top-start" in result.end_answers["S103-B2-bottom"]["start"]["evidence"]


def test_deduction_table_becomes_a_valid_table_with_a_source():
    result = ingest_answers([doc("ded-table", "TABLE", values={
        "STEEL_BEAM_WEB_CLEAT": {"mm": 12, "varies": False}, "TIMBER_FRAMING": {"mm": None, "varies": True},
        "BLOCK_WALL": {"mm": None, "varies": False}})], ROLES)
    entries = result.deduction_table["entries"]
    assert entries["STEEL_BEAM_WEB_CLEAT"]["deduction_mm"] == 12
    assert "Blair Ashton" in entries["STEEL_BEAM_WEB_CLEAT"]["source"]
    assert entries["TIMBER_FRAMING"]["deduction_mm"] is None and "varies" in entries["TIMBER_FRAMING"]["note"]
    table = table_from_mapping(result.deduction_table)
    assert table.get("STEEL_BEAM_WEB_CLEAT").deduction_mm == 12 and table.get("TIMBER_FRAMING") is None


def test_bad_deduction_is_refused_not_applied():
    result = ingest_answers([doc("ded-table", "TABLE", values={"BLOCK_WALL": {"mm": -5, "varies": False}})], ROLES)
    assert result.deduction_table is None and "refused" in result.warnings[0]


def test_moved_position_keeps_scaled_status_and_original_register_is_untouched():
    reg = register()
    before = copy.deepcopy(reg)
    result = ingest_answers([doc("pos-b5a", "MOVED", values={"now": {"start": {"x": 0, "y": 3000}, "end": {"x": 8000, "y": 3000}}})], ROLES)
    out = apply_position_actions(reg, result.position_actions)
    moved = out["entries"][0]
    assert moved["scaled_length_mm"] == 8000 and moved["status"] == "SCALED_UNCONFIRMED"
    assert moved["moved_from"]["scaled_length_mm"] == 9000 and moved["position_set_by"]["by"] == "Blair Ashton"
    assert reg == before


def test_confirm_and_exclude_positions():
    result = ingest_answers([doc("pos-b5a", "RIGHT"), doc("pos-b7c", "NOT_A_MEMBER")], ROLES)
    out = apply_position_actions(register(), result.position_actions)
    assert out["entries"][0]["position_confirmed_by"]["by"] == "Blair Ashton"
    assert out["entries"][1]["excluded_by_fabricator"]["on"] == "2026-11-10"


def test_moved_with_unusable_points_is_not_applied():
    result = ingest_answers([doc("pos-b5a", "MOVED", values={"now": {"start": {"x": 1, "y": 1}}})], ROLES)
    assert result.position_actions == {} and "not applied" in result.warnings[0]


def test_rule_confirmation_makes_proposal_usable_and_cut_length_follows():
    reg = register()
    result = ingest_answers([doc("rule-e1", "YES"), doc("end-b5a-end", "BLOCK_WALL"),
                             doc("ded-table", "TABLE", values={"STEEL_BEAM_WEB_CLEAT": {"mm": 20, "varies": False},
                                                              "BLOCK_WALL": {"mm": 10, "varies": False}})], ROLES)
    classification = build_classification(reg, {"ends": {}}, result)
    ends = end_types_from_mapping(classification)
    # B5 starts side-on against B7's web (rule E1, confirmed) and ends on a wall (the fabricator said so)
    assert ends["B5-a"] == ("STEEL_BEAM_WEB_CLEAT", "BLOCK_WALL")
    cut = cut_length(grid_length_mm=9000, grid_length_status="SCALED_UNCONFIRMED", start_type=ends["B5-a"][0],
                     end_type=ends["B5-a"][1], table=table_from_mapping(result.deduction_table))
    assert cut.length_mm == 8970 and cut.status == "SCALED_UNCONFIRMED"


def test_without_the_rule_confirmed_the_proposal_is_not_used():
    result = ingest_answers([doc("end-b5a-end", "BLOCK_WALL")], ROLES)
    ends = end_types_from_mapping(build_classification(register(), {"ends": {}}, result))
    assert ends["B5-a"] == (UNKNOWN_END, "BLOCK_WALL")


def test_printed_detail_beats_a_fabricator_answer_and_the_clash_is_reported():
    base = {"ends": {"B5-a": {"end": {"type": "COLUMN_FLANGE", "basis": BASIS_PRINTED_DETAIL, "evidence": "detail 9"}}}}
    result = ingest_answers([doc("end-b5a-end", "BLOCK_WALL")], ROLES)
    merged = build_classification(register(), base, result)
    assert end_types_from_mapping(merged)["B5-a"][1] == "COLUMN_FLANGE"
    assert "printed detail says COLUMN_FLANGE" in merged["clashes"][0]


def test_excluded_run_leaves_the_member_list():
    from app.cad_engine.end_connection_deductions import members_from_register
    result = ingest_answers([doc("pos-b5a", "NOT_A_MEMBER")], ROLES)
    updated = apply_position_actions(register(), result.position_actions)
    members = members_from_register(updated, {"B5-a": ("BLOCK_WALL", "BLOCK_WALL"), "B7-C": ("BLOCK_WALL", "BLOCK_WALL")})
    assert [m["run"] for m in members] == ["B7-C"]


def test_engineer_referral_and_practice_settings_and_followups():
    result = ingest_answers([doc("end-b5a-end", "ASK_ENGINEER", note="not sure"), doc("rule-r7", "RESTART"),
                             doc("rule-j15", "SPLICED"), doc("pos-b14", "RUN_3900")], ROLES)
    assert result.referrals[0]["qid"] == "end-b5a-end" and result.end_answers == {}
    assert result.practice_settings["R7_plate_numbering"]["wired_into_engines"] is False
    assert {f["qid"] for f in result.followups} == {"rule-j15", "pos-b14"}
    assert result.counts["referred_to_engineer"] == 1


def test_unknown_question_is_warned_not_applied():
    result = ingest_answers([doc("zzz", "YES")], ROLES)
    assert "unknown question id" in result.warnings[0]


def test_a_later_answer_from_a_non_fabricator_cannot_hide_a_fabricators_answer():
    blair = doc("rule-e1", "YES", by="Blair Ashton", at="2026-11-10T01:00:00Z")
    chad = doc("rule-e1", "NO", by="Chad Sunde", at="2026-11-10T09:00:00Z")
    for order in ([blair, chad], [chad, blair]):
        dropped = []
        kept = answers_from_export(order, ROLES, dropped)
        assert [d["by"] for d in kept] == ["Blair Ashton"]
        assert dropped == [{"qid": "rule-e1", "by": "Chad Sunde",
                            "reason": "SUPERSEDED: ANOTHER ANSWER TO THIS QUESTION TAKES PRECEDENCE"}]
        assert "E1" in ingest_answers(kept, ROLES).rule_confirmations


def test_between_two_fabricator_answers_the_later_one_still_wins_and_without_roles_nothing_changes():
    early = doc("rule-e1", "NO", at="2026-11-10T01:00:00Z")
    late = doc("rule-e1", "YES", at="2026-11-10T02:00:00Z")
    assert answers_from_export([late, early], ROLES)[0]["choice"] == "YES"
    chad_late = doc("rule-e1", "NO", by="Chad Sunde", at="2026-11-10T09:00:00Z")
    assert answers_from_export([early, chad_late])[0]["by"] == "Chad Sunde"  # old behaviour without roles


def test_the_ingest_script_lists_the_superseded_answer_and_still_applies_the_fabricators(tmp_path):
    from scripts.ingest_review_answers import run
    answers = [doc("lib-weld", "YES", at="2026-11-10T01:00:00Z"),
               doc("lib-weld", "DIFFERENT", by="Chad Sunde", at="2026-11-10T09:00:00Z", values={"mm": 12})]
    store = tmp_path / "s.json"
    summary = run(answers, register(), {}, ["Blair Ashton"], tmp_path / "out", shop="Urban", library_store=store)
    assert summary["library"] == {"confirmed": 1, "refused": 0}
    assert summary["counts"]["ignored"] == 1
    ignored = __import__("json").loads((tmp_path / "out" / "review-ingest-result.json").read_text())["ignored"]
    assert ignored[0]["by"] == "Chad Sunde"


def test_the_ingest_script_writes_the_engineer_list_with_the_pages_wording(tmp_path):
    from scripts.ingest_review_answers import run
    answers = [doc("rule-e1", "ASK_ENGINEER", at="2026-11-10T01:00:00Z"),
               doc("rule-e2", "ASK_ENGINEER", by="Chad Sunde", at="2026-11-10T02:00:00Z")]
    page = {"rule-e1": {"title": "Beam ending on another beam's web", "ask": "Is that a web cleat?", "why": "Detail 32 shows it."}}
    summary = run(answers, register(), {}, ["Blair Ashton"], tmp_path / "out", questions=page, job="38958")
    assert summary["engineer_queries"] == 1  # Chad is not on the role list, so his referral is not passed on
    text = (tmp_path / "out" / "engineer-queries.txt").read_text()
    assert "38958" in text and "Is that a web cleat?" in text and "rule-e2" not in text
