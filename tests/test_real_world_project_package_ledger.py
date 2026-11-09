"""Whole-set package accounting on the real Selby C1136 capture corpus.

The goal is not another per-connection test: it is to prove that a complete captured set is
accounted for end-to-end — every page, every member occurrence (including repeated marks) and
every connection candidate, with the existing automation gate's own blocker codes. No member is
merged, no connection is dropped, and no REVIEW is relabelled AUTO.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.cad_engine.project_package_ledger import (
    LEDGER_SCOPE_STATEMENT,
    build_project_package_ledger,
)

REPO = Path(__file__).resolve().parent.parent
CAPTURE_FILES = (
    "selby_square_page_extractions.json",
    "selby_square_pages_6_10_extractions.json",
    "selby_square_pages_11_15_extractions.json",
    "selby_square_pages_16_20_extractions.json",
    "selby_square_pages_21_25_extractions.json",
    "selby_square_pages_26_30_extractions.json",
    "selby_square_pages_31_32_extractions.json",
)


def _selby_pages():
    pages = []
    for name in CAPTURE_FILES:
        data = json.loads((REPO / "tests" / "data" / name).read_text())
        pages.extend(data if isinstance(data, list) else data.get("pages", []))
    pages.sort(key=lambda page: page["page_number"])
    return pages


def _ledger():
    return build_project_package_ledger(
        _selby_pages(),
        project_id="SELBY-C1136",
        source_drawing_id="selby-c1136-fabs",
        drawing_set_page_count=32,
    )


def test_the_whole_selby_set_is_accounted_for():
    ledger = _ledger()

    assert ledger.pages_received == 32
    assert ledger.drawing_set_page_count == 32
    assert ledger.pages_not_analysed == 0
    assert ledger.parse_failed_pages == ()
    assert ledger.analysed_page_numbers == tuple(range(1, 33))

    assert ledger.member_occurrences == 87
    assert ledger.unique_member_marks == 71
    assert ledger.members_without_mark == 0
    assert ledger.duplicate_member_marks == (
        ("CL004", 2),
        ("PL001", 2),
        ("PL002", 2),
        ("PL008", 10),
        ("PL021", 2),
        ("PL025", 3),
        ("PL032", 2),
    )

    assert ledger.connections_total == 52
    assert ledger.capture_accounting_complete is True
    assert "capture_accounting_complete = true" in ledger.summary
    assert sorted(connection.submission_index for connection in ledger.connections) == list(
        range(52))
    assert len(ledger.connections) == ledger.connections_total
    assert all(connection.page_number in range(1, 33) for connection in ledger.connections)
    assert all(connection.blocker_codes for connection in ledger.connections)
    assert "connections accounted = 52 of 52 supplied" in ledger.summary
    assert ledger.summary[-1] == LEDGER_SCOPE_STATEMENT


def test_the_existing_gate_decisions_are_preserved_not_invented():
    ledger = _ledger()

    assert ledger.auto_count == 0
    assert ledger.confirm_count == 0
    assert ledger.review_count == 52
    assert all(connection.decision == "REVIEW" for connection in ledger.connections)
    assert dict(ledger.blockers_by_code) == {
        "AUTOMATION_BLOCKER_REVIEW_STATUS": 52,
        "AUTOMATION_BLOCKER_PROVENANCE": 52,
        "AUTOMATION_BLOCKER_POSITION": 52,
        "AUTOMATION_BLOCKER_PLATE": 50,
        "AUTOMATION_BLOCKER_HOLE_DIAMETER": 52,
        "AUTOMATION_BLOCKER_LOCATION": 52,
        "AUTOMATION_BLOCKER_ATTACHMENT": 52,
        "AUTOMATION_BLOCKER_SPECIFICATION": 52,
        "AUTOMATION_BLOCKER_VALIDATION": 52,
    }


def test_the_proven_page_five_pair_is_identified_in_the_wider_ledger():
    ledger = _ledger()
    page_five = [
        connection for connection in ledger.connections
        if connection.page_number == 5
        and connection.detail_reference in ("VIEW A-A", "VIEW B-B")
    ]

    assert [connection.detail_reference for connection in page_five] == [
        "VIEW A-A", "VIEW B-B"]
    assert page_five[0].connected_member_references == ("005", "PL008", "CL004")
    assert page_five[1].connected_member_references == ("005", "PL018", "PL032", "PL025")
    # The proven Selby sheet-005 package covers this pair; the ledger accounts for the other
    # 50 captured connections too, each with its own existing gate blockers.
    assert len(ledger.connections) - len(page_five) == 50


def test_repeated_marks_are_retained_not_merged():
    ledger = _ledger()
    pl008 = [
        connection for connection in ledger.connections
        if "PL008" in connection.connected_member_references
    ]
    assert pl008, "the ledger must retain connections that reference the repeated PL008 mark"
    assert all("PL008" in connection.connected_member_references for connection in pl008)
    assert ("PL008", 10) in ledger.duplicate_member_marks


def test_the_ledger_is_deterministic():
    assert _ledger() == _ledger()
