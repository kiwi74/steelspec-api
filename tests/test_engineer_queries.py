from app.cad_engine.engineer_queries import build_engineer_queries

REFS = [{"qid": "rule-j15", "title": "B15 over the grid J column", "note": "drawing unclear", "by": "Blair Ashton", "on": "2026-11-10"},
        {"qid": "rule-j15", "title": "B15 over the grid J column", "note": "", "by": "Blair Ashton", "on": "2026-11-10"},
        {"qid": "lib-weld", "title": "Fillet weld size", "note": "", "by": "Blair Ashton", "on": "2026-11-10"}]
PAGE = {"rule-j15": {"title": "B15 over the grid J column", "ask": "Is B15 spliced at the column?", "why": "It decides one member or two."}}


def test_numbers_dedupes_and_uses_page_text():
    out = build_engineer_queries(REFS, PAGE, job="38958", issue_date="2026-11-10")
    assert [i["qid"] for i in out["items"]] == ["rule-j15", "lib-weld"]
    first = out["items"][0]
    assert first["ask"] == "Is B15 spliced at the column?" and first["text_from_page"] and first["note"] == "drawing unclear"
    assert not out["items"][1]["text_from_page"]
    assert "1. B15 over the grid J column" in out["text"] and "Passed on by Blair Ashton on 2026-11-10" in out["text"]


def test_says_nothing_is_answered_or_approved():
    out = build_engineer_queries(REFS, PAGE)
    assert "has not answered them" in out["text"] and "approve" not in out["text"].lower().replace("approval", "")


def test_empty_list_is_stated():
    out = build_engineer_queries([], None)
    assert out["items"] == [] and "No questions have been passed" in out["text"]
