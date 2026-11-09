"""The shop-standards questions: generated from the library, and every option means something to the ingest."""
import importlib.util
import json
from pathlib import Path

from app.cad_engine import review_answers_ingest as ingest

_spec = importlib.util.spec_from_file_location("standards_questions", Path(__file__).resolve().parents[1] / "scripts" / "standards_questions.py")
sq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sq)

LIB = {"observed": {
    "weld_size_mm|ALL|6": {"kind": "weld_size_mm", "topic": "ALL", "value": "6", "jobs": {"cecil": {}, "victoria": {}}},
    "hole_diameter_mm|ALL|14": {"kind": "hole_diameter_mm", "topic": "ALL", "value": "14", "jobs": {"sarsfield": {}}},
    "hole_diameter_mm|ALL|22": {"kind": "hole_diameter_mm", "topic": "ALL", "value": "22", "jobs": {"cecil": {}, "selby": {}}},
    "grade_by_family|PLATE|300": {"kind": "grade_by_family", "topic": "PLATE", "value": "300", "jobs": {"selby": {}}},
    "grade_by_family|PLATE|300+": {"kind": "grade_by_family", "topic": "PLATE", "value": "300+", "jobs": {"cecil": {}}},
    "grade_by_family|SHS|450": {"kind": "grade_by_family", "topic": "SHS", "value": "450", "jobs": {"sarsfield": {}}},
}, "shops": {}}

SAMPLE_VALUES = {"lib-weld": {"mm": 8}, "lib-hole-bolt": {"M12": 13, "M16": 17, "M20": 21},
                 "lib-grade-open": {"grade": "350"}, "lib-grade-hollow": {"grade": "350"}, "lib-notes": {}}


def test_ids_match_the_ingest():
    qs = sq.build_standards(LIB)["questions"]
    assert tuple(q["id"] for q in qs) == ingest.LIBRARY_QUESTIONS
    assert all(q["group"] == "standards" for q in qs)


def test_every_option_is_usable_by_the_ingest():
    for q in sq.build_standards(LIB)["questions"]:
        for opt in q["options"]:
            values = SAMPLE_VALUES[q["id"]] if opt["key"] == q.get("inputsFor") else {}
            items = ingest._library_items(q["id"], opt["key"], values)
            if q["id"] == "lib-notes" and opt["key"] == "NO":
                assert items is None
            else:
                assert items, (q["id"], opt["key"])


def test_input_keys_are_the_ones_the_ingest_reads():
    by_id = {q["id"]: q for q in sq.build_standards(LIB)["questions"]}
    assert [i["key"] for i in by_id["lib-weld"]["inputs"]] == ["mm"]
    assert [i["key"] for i in by_id["lib-hole-bolt"]["inputs"]] == ["M12", "M16", "M20"]
    assert [i["key"] for i in by_id["lib-grade-open"]["inputs"]] == ["grade"]


def test_observed_values_are_context_only():
    by_id = {q["id"]: q for q in sq.build_standards(LIB)["questions"]}
    assert "6 mm: Cecil Road, Victoria" in by_id["lib-weld"]["observed"]["rows"][0][1]
    assert [o["key"] for o in by_id["lib-grade-open"]["options"]] == ["300", "300+", "DIFFERENT"]
    assert [o["key"] for o in by_id["lib-grade-hollow"]["options"]] == ["450", "DIFFERENT"]
    # no option is pre-selected or marked as suggested from the jobs
    assert not any("suggested" in q or any("default" in o for o in q["options"]) for q in by_id.values())


def test_empty_library_still_builds_and_offers_only_a_typed_grade():
    built = sq.build_standards({"observed": {}, "shops": {}})
    by_id = {q["id"]: q for q in built["questions"]}
    assert [o["key"] for o in by_id["lib-grade-open"]["options"]] == ["DIFFERENT"]
    assert by_id["lib-weld"]["observed"]["rows"][0][1] == "Not read on any job yet"


def test_cli_writes_json(tmp_path):
    lib = tmp_path / "lib.json"; out = tmp_path / "q.json"
    lib.write_text(json.dumps(LIB))
    assert sq.main(["--library", str(lib), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text())["questions"]) == 5
