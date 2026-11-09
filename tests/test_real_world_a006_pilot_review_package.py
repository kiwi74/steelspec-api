"""A006 PILOT REVIEW PACKAGE — the first fabricator-reviewable artifact.

WHAT THIS PROVES
================
The A006 schedule that the existing compositor proves COMPLETE (with the three approved
decisions) can be rendered as a standalone schedule PDF, together with the one member sheet
the offline catalogue actually supports and a deterministic register of every blocked item.
The package is a PILOT/INCOMPLETE review artifact — never READY, never a fabrication package.

The source data is the repository's offline Sarsfield fixtures and the three approved-decision
fixtures. No live store, catalogue or service is touched.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-pilot.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "a006-pilot-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_pilot import (  # noqa: E402
    PILOT_STATUS,
    PILOT_STATUS_INCOMPLETE,
    PILOT_STATUSES,
    PILOT_SCOPE_STATEMENT,
    SourceReference,
    build_a006_pilot_package,
)
from app.cad_engine.fabrication_package import (  # noqa: E402
    PACKAGE_STATUS_READY,
    PACKAGE_STATUSES,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402
from app.production_assembly_schedule import assembly_schedule_for_project  # noqa: E402
from tests.test_real_world_assembly_decision_wiring import _all_three, _readers  # noqa: E402
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    PROJECT,
    SARSFIELD_FILES,
    _project_store,
)

ASSEMBLY = "A006"
MATCHER = CatalogueMatcher()

SOURCES = (
    SourceReference("A006", 6, "2", "ASSY assembly schedule"),
    SourceReference("054X", 44, "2", "FABS 054X/PL032"),
    SourceReference("055X", 45, "2", "FABS 055X/CL006/PL052"),
    # Drawing 046's PL032 row states assembly "1": it is the CONTRADICTION the schedule
    # reports, never an A006 statement. Its role says so, and the pilot cites it only under
    # `contradicting_statements`.
    SourceReference("046", 38, "2",
                    "FABS 046 PL032 row — states assembly '1'; NOT an A006 statement"),
)
MEMBER_SOURCES = {
    "054X": SourceReference("054X", 44, "2", "FABS 054X member"),
    "055X": SourceReference("055X", 45, "2", "FABS 055X member"),
    "CL006": SourceReference("055X", 45, "2", "FABS 055X cleat"),
    "PL032": SourceReference("054X", 44, "2", "FABS 054X plate"),
    "PL052": SourceReference("055X", 45, "2", "FABS 055X plate"),
}
# After the three source-backed A006 catalogue rows are added, 230X75PFC is
# the ONLY remaining missing section definition. 82x10FL is the captured
# PL032 error, not a missing catalogue target; the schedule row preserves it.
CATALOGUE_MISSING = (
    ("230X75PFC", "055X member sheet and weight are blocked; PFC flange/web thickness "
                  "and catalogue unit weight are not source-supported."),
)
SOURCE_WEIGHTS = {"054X": 290.3, "055X": 208.7, "CL006": 3.3, "PL032": 2.8, "PL052": 2.5}
WELD_NOTE = "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO"
WELD_SOURCES = (
    "ASSY A006 page 6 revision 2",
    "FABS 054X page 44 revision 2",
    "FABS 055X page 45 revision 2",
)
LIMITATIONS = (
    "No engineering or dimensional verification was performed.",
    "7AG identity/integrity checks only; 7AQ/7AR acceptance/packaging are not applied.",
    "Source FABS connection drawings are referenced, not regenerated.",
    "Catalogue weights are unresolved for the missing sections; source-stated weights are shown.",
)
# No hand-written row-source map: the pilot derives each row's SOURCE column from the
# row's OWN cited statements, so a label cannot name a page that never stated the row.


def _schedule(*, decided=True):
    return assembly_schedule_for_project(
        PROJECT, ASSEMBLY,
        repository=_project_store(*SARSFIELD_FILES),
        grade="300+",
        section_properties_for=MATCHER.match,
        decision_readers=_readers(_all_three() if decided else {}),
    )


def _build(output_dir, schedule=None):
    # M3 — the offline fixture package is a DIAGNOSTIC replay artifact. The builder now
    # requires this explicit opt-in; the default call is refused.
    return build_a006_pilot_package(
        schedule if schedule is not None else _schedule(),
        output_dir,
        diagnostic_replay=True,
        assembly_reference=ASSEMBLY,
        project_id=PROJECT,
        project_id_label=f"{PROJECT} (OFFLINE FIXTURE PROJECT ID)",
        source_references=SOURCES,
        source_weights_kg=SOURCE_WEIGHTS,
        weight_source="ASSY A006 page 6 revision 2 shop material list",
        weld_note=WELD_NOTE,
        weld_sources=WELD_SOURCES,
        catalogue_missing=CATALOGUE_MISSING,
        section_matcher=MATCHER,
        member_sources=MEMBER_SOURCES,
        limitations=LIMITATIONS,
    )


def _build_without_project_label(output_dir, project_id):
    """The same offline package, but without the caller supplying a project label."""
    return build_a006_pilot_package(
        _schedule(),
        output_dir,
        diagnostic_replay=True,
        assembly_reference=ASSEMBLY,
        project_id=project_id,
        source_references=SOURCES,
        source_weights_kg=SOURCE_WEIGHTS,
        weight_source="ASSY A006 page 6 revision 2 shop material list",
        weld_note=WELD_NOTE,
        weld_sources=WELD_SOURCES,
        catalogue_missing=CATALOGUE_MISSING,
        section_matcher=MATCHER,
        member_sources=MEMBER_SOURCES,
        limitations=LIMITATIONS,
    )


def _text(path):
    return " ".join(
        " ".join((page.extract_text() or "").split())
        for page in PdfReader(str(path)).pages
    )


def _manifest(package):
    return json.loads(package.manifest_path.read_text())


# ======================================================================================
# 1. The complete schedule, captured-vs-approved values and source citations.
# ======================================================================================
def test_the_schedule_sheet_carries_all_five_rows_and_source_values(tmp_path):
    package = _build(tmp_path)
    text = _text(package.artifacts[0].path)

    for mark in ("054X", "055X", "CL006", "PL032", "PL052"):
        assert mark in text
    # The schedule prints the CAPTURED spellings for the four undecided sections and the
    # approved `82X10PL` beside PL032's captured `82x10FL`; neither is case-folded.
    for section in ("250x90PFC", "230x75PFC", "75x5.0SHS", "82x10FL", "82X10PL", "180x10FL"):
        assert section in text
    for value in ("8178", "8314", "150", "218", "180"):
        assert value in text
    assert "300+" in text

    for source in (
        "A006 page 6 revision 2", "054X page 44 revision 2",
        "055X page 45 revision 2", "046 page 38 revision 2",
    ):
        assert source in text
    assert WELD_NOTE in text


def test_pl032_shows_the_captured_and_approved_sections_with_provenance(tmp_path):
    text = _text(_build(tmp_path).artifacts[0].path)
    assert "82x10FL" in text and "82X10PL" in text
    assert "HUMAN_REVIEWED" in text
    assert "054X" in text and "054x" in text  # both captured spellings in the decision block


def test_the_manifest_carries_the_decisions_and_rows(tmp_path):
    manifest = _manifest(_build(tmp_path))
    assert manifest["status"] == PILOT_STATUS
    assert manifest["assembly"]["schedule_state"] == "COMPLETE"

    rows = {row["mark"]: row for row in manifest["schedule_rows"]}
    assert set(rows) == {"054X", "055X", "CL006", "PL032", "PL052"}
    assert rows["PL032"]["section"] == "82x10FL"
    assert rows["PL032"]["approved_section"] == "82X10PL"
    assert rows["PL032"]["section_provenance"] == "HUMAN_REVIEWED"
    assert rows["PL032"]["approved_membership"] == "A006"
    assert rows["054X"]["drawing_tokens"] == ["054X", "054x"]

    decisions = {entry["field"]: entry for entry in manifest["decisions"]}
    assert decisions["PL032 section"]["provenance"] == "HUMAN_REVIEWED"
    assert decisions["PL032 assembly membership"]["provenance"] == "HUMAN_REVIEWED"
    assert decisions["054X mark identity"]["provenance"] == "HUMAN_REVIEWED"


def test_pl032s_contradicting_statement_is_cited_and_never_support(tmp_path):
    """FABS 046 page 38 states PL032 under assembly "1". It is the contradiction the
    schedule reports, so it must be cited — and it must NOT be cited as an A006 statement
    or as support for the A006 membership decision."""
    manifest = _manifest(_build(tmp_path))
    rows = {row["mark"]: row for row in manifest["schedule_rows"]}
    pl032 = rows["PL032"]

    assert any("drawing '046' page 38" in statement
               for statement in pl032["contradicting_statements"])
    assert not any("drawing '046'" in statement
                   for statement in pl032["statements"])

    membership = next(entry for entry in manifest["decisions"]
                      if entry["field"] == "PL032 assembly membership")
    assert "046 p38" in membership["contradictions"]
    assert "046 p38" not in membership["source"]
    # The decision is attributed to the pages that stated A006, not to the package's
    # whole source list.
    assert "A006 p6" in membership["source"]
    assert "054x p44" in membership["source"]
    assert "055X p45" not in membership["source"]


def test_the_row_source_column_is_derived_from_cited_statements(tmp_path):
    """The old hand-written map named "FABS p46" for PL032; page 46 is drawing 059 and
    states no PL032. The derived column can only name pages the row actually cited."""
    text = _text(_build(tmp_path).artifacts[0].path)

    assert "FABS p46" not in text
    assert "A006 p6" in text
    assert "054x p44" in text
    # The contradiction is cited, where a reader can check it.
    assert "CONTRADICTING ASSEMBLY STATEMENT" in text
    assert "drawing '046' page 38" in text


# ======================================================================================
# 2. Missing/conflicting decisions never produce a COMPLETE schedule.
# ======================================================================================
def test_missing_decisions_leave_the_pilot_incomplete_and_conflicted(tmp_path):
    package = _build(tmp_path, _schedule(decided=False))
    text = _text(package.artifacts[0].path)

    assert package.schedule_state == "CONFLICTED"
    assert package.status == PILOT_STATUS_INCOMPLETE
    assert "SCHEDULE STATE CONFLICTED" in text
    assert "SCHEDULE STATE COMPLETE" not in text
    assert any(item.code == "SCHEDULE_NOT_COMPLETE" for item in package.blocked_items)


def test_missing_decisions_do_not_release_disputed_member_sheets(tmp_path):
    """Unevidenced membership and an unresolved spelling collision must block their
    sheets, exactly as the production package does. Only the two trustworthy,
    catalogue-resolvable members are drawn."""
    package = _build(tmp_path, _schedule(decided=False))
    manifest = _manifest(package)
    names = {artifact.path.name for artifact in package.artifacts}

    assert "PL032-member.pdf" not in names
    assert "054X-member.pdf" not in names
    assert "054x-member.pdf" not in names
    assert "CL006-member.pdf" in names
    assert "PL052-member.pdf" in names

    blocked = {(item.code, item.mark) for item in package.blocked_items}
    assert ("MEMBER_SHEET_BLOCKED", "PL032") in blocked
    assert ("MEMBER_SHEET_BLOCKED", "054X") in blocked
    assert ("MEMBER_SHEET_BLOCKED", "054x") in blocked
    assert manifest["schedule_rows"], "the disputed rows stay in the schedule"
    assert manifest["spelling_variants"] == [["054X", "054x"]]
    # The sheet prints the first captured value, so it must also say that none was chosen.
    assert "UNRESOLVED CONFLICT" in _text(package.artifacts[0].path)


def test_a_schedule_for_another_assembly_is_refused(tmp_path):
    """The schedule's own assembly cannot be relabelled by the package."""
    with pytest.raises(ValueError, match="A007"):
        build_a006_pilot_package(
            _schedule(), tmp_path,
            assembly_reference="A007",
            source_references=SOURCES,
            weld_note=WELD_NOTE,
            weld_sources=WELD_SOURCES,
        )
    assert not list(tmp_path.iterdir())


# ======================================================================================
# 3. Catalogue and connection-drawing blockers are explicit.
# ======================================================================================
def test_missing_catalogue_sections_and_welded_connections_are_blocked(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)
    codes = {item["code"] for item in manifest["blocked_items"]}
    assert {
        "CONNECTION_DRAWINGS_UNSUPPORTED",
        "CATALOGUE_SECTION_MISSING",
        "MEMBER_SHEET_BLOCKED",
        "ENGINEERING_VERIFICATION_NOT_PERFORMED",
        "FABRICATION_READY_NOT_CLAIMED",
        "WEIGHTS_SOURCE_STATED_CATALOGUE_UNRESOLVED",
    } <= codes

    sections = {entry["section"] for entry in manifest["missing_catalogue_sections"]}
    assert sections == {"230X75PFC"}

    blocked_marks = {
        item["mark"] for item in manifest["blocked_items"]
        if item["code"] == "MEMBER_SHEET_BLOCKED"
    }
    assert blocked_marks == {"055X"}

    weight_block = next(
        item for item in manifest["blocked_items"]
        if item["code"] == "WEIGHTS_SOURCE_STATED_CATALOGUE_UNRESOLVED"
    )
    for mark in ("055X", "CL006", "PL032", "PL052"):
        assert mark in weight_block["detail"]
    assert not any(
        artifact["artifact_kind"] == "CONNECTION"
        for artifact in manifest["artifacts"]
    )


def test_only_the_supported_member_sheets_are_generated(tmp_path):
    package = _build(tmp_path)
    member_artifacts = [
        artifact for artifact in package.artifacts
        if artifact.artifact_kind == "SINGLE_PART"
    ]
    # Schedule order: 054X, 055X (blocked), CL006, PL032, PL052.
    assert [artifact.mark for artifact in member_artifacts] == [
        "054X", "CL006", "PL032", "PL052",
    ]
    expected = {
        "054X": ("FAB-054X", "250x90PFC", "8178"),
        "CL006": ("FAB-CL006", "75x5.0SHS", "150"),
        "PL032": ("FAB-PL032", "82X10PL", "218"),
        "PL052": ("FAB-PL052", "180x10FL", "180"),
    }
    for artifact in member_artifacts:
        text = _text(artifact.path)
        for needle in expected[artifact.mark]:
            assert needle in text, (artifact.mark, needle)
        # The new rows have NO catalogue unit weight; the sheet says NOT STATED.
        if artifact.mark != "054X":
            assert "NOT STATED" in text


# ======================================================================================
# 4. The weld note is verbatim, attributed and not a located weld.
# ======================================================================================
def test_every_generated_member_sheet_carries_the_pilot_warning(tmp_path):
    package = _build(tmp_path)
    member_artifacts = [
        artifact for artifact in package.artifacts
        if artifact.artifact_kind == "SINGLE_PART"
    ]
    assert [artifact.mark for artifact in member_artifacts] == [
        "054X", "CL006", "PL032", "PL052",
    ]
    for artifact in member_artifacts:
        text = _text(artifact.path).upper()
        assert "PILOT REVIEW" in text, artifact.mark
        assert "NOT FOR CONSTRUCTION" in text, artifact.mark
        assert "APPROVED" not in text, artifact.mark
        assert "READY" not in text, artifact.mark


def test_every_page_of_every_member_sheet_carries_the_pilot_warning(tmp_path):
    """The warning must survive BOTH individual distribution and any later multi-page sheet."""
    package = _build(tmp_path)
    member_artifacts = [
        artifact for artifact in package.artifacts
        if artifact.artifact_kind == "SINGLE_PART"
    ]
    assert member_artifacts
    for artifact in member_artifacts:
        pages = PdfReader(str(artifact.path)).pages
        assert pages, artifact.mark
        for page_number, page in enumerate(pages, start=1):
            text = " ".join((page.extract_text() or "").split()).upper()
            assert "PILOT REVIEW" in text, (artifact.mark, page_number)
            assert "NOT FOR CONSTRUCTION" in text, (artifact.mark, page_number)


def test_the_offline_fixture_project_id_is_labelled_without_a_caller_label(tmp_path):
    """`proj-7lq` is a known fixture ID, so the builder itself adds the qualification."""
    package = _build_without_project_label(tmp_path, PROJECT)
    expected = f"{PROJECT} (OFFLINE FIXTURE PROJECT ID)"

    assert package.project_id_label == expected
    text = _text(package.artifacts[0].path)
    assert f"PROJECT {expected}" in text
    manifest = _manifest(package)
    assert manifest["assembly"]["project_id_label"] == expected
    assert manifest["assembly"]["project_id"] == PROJECT


def test_an_unknown_project_id_is_refused_without_an_explicit_label(tmp_path):
    """No raw/unqualified project ID is ever rendered, even when the caller asks for one."""
    with pytest.raises(ValueError, match="project_id_label"):
        _build_without_project_label(tmp_path, "some-unverified-project")
    assert not list(tmp_path.iterdir())


def test_the_schedule_labels_the_fixture_project_and_source_line_weight(tmp_path):
    package = _build(tmp_path)
    text = _text(package.artifacts[0].path)
    manifest = _manifest(package)

    assert f"{PROJECT} (OFFLINE FIXTURE PROJECT ID)" in text
    assert "SOURCE LINE WEIGHT" in text
    assert "not a catalogue unit weight" in text
    assert manifest["assembly"]["project_id"] == PROJECT
    assert manifest["assembly"]["project_id_label"] == f"{PROJECT} (OFFLINE FIXTURE PROJECT ID)"
    assert manifest["weight_basis"]["kind"] == "SOURCE_LINE_TOTAL"
    assert manifest["status"] == PILOT_STATUS


def test_the_weld_note_is_verbatim_and_not_a_located_weld(tmp_path):
    text = _text(_build(tmp_path).artifacts[0].path)
    assert WELD_NOTE in text
    assert "GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD" in text
    for source in WELD_SOURCES:
        assert source in text
    for fabricated in ("WELD SYMBOL", "WELD LENGTH", "MM LONG", "ARROW SIDE",
                       "OTHER SIDE", "WELD AT", "JOINT", "X MM", "Y MM", "Z MM"):
        assert fabricated not in text, fabricated


# ======================================================================================
# 5. Determinism and the anti-READY boundary.
# ======================================================================================
def test_manifest_ordering_and_hashes_are_deterministic(tmp_path):
    one = _build(tmp_path / "one")
    two = _build(tmp_path / "two")

    first = _manifest(one)
    second = _manifest(two)
    assert [entry["filename"] for entry in first["artifacts"]] == \
        [entry["filename"] for entry in second["artifacts"]]
    assert [entry["sha256"] for entry in first["artifacts"]] == \
        [entry["sha256"] for entry in second["artifacts"]]
    assert first["schedule_rows"] == second["schedule_rows"]
    assert first["blocked_items"] == second["blocked_items"]
    assert (tmp_path / "one" / "pilot-manifest.json").read_text() == \
        (tmp_path / "two" / "pilot-manifest.json").read_text()


def test_no_path_can_return_ready_or_a_fabrication_claim(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)

    assert package.status in PILOT_STATUSES
    assert manifest["status"] in PILOT_STATUSES
    assert package.status != PACKAGE_STATUS_READY
    assert manifest["status"] != PACKAGE_STATUS_READY
    assert "PILOT" in manifest["status_meaning"]
    assert "NOT A FABRICATION-READY PACKAGE" in PILOT_SCOPE_STATEMENT
    # The existing fabrication-package vocabulary is untouched; the pilot has no READY member.
    assert PACKAGE_STATUS_READY in PACKAGE_STATUSES
    assert PACKAGE_STATUS_READY not in PILOT_STATUSES


def test_the_pilot_module_does_not_call_the_fabrication_release_chain():
    import ast

    import app.cad_engine.a006_pilot as pilot

    tree = ast.parse(Path(pilot.__file__).read_text())
    imported = {
        node.module for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    for forbidden in (
        "app.cad_engine.drawing_output_verification",
        "app.cad_engine.production_acceptance",
        "app.cad_engine.fabrication_package",
    ):
        assert forbidden not in imported, forbidden

    called = {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    for forbidden in ("verify_drawing_artifact", "accept_production_job",
                      "build_fabrication_package"):
        assert forbidden not in called, forbidden


def test_missing_weld_evidence_is_refused_not_invented(tmp_path):
    with pytest.raises(ValueError, match="weld note"):
        build_a006_pilot_package(
            _schedule(), tmp_path, source_references=SOURCES,
            weld_note="", weld_sources=WELD_SOURCES,
        )
    with pytest.raises(ValueError, match="attributed"):
        build_a006_pilot_package(
            _schedule(), tmp_path, source_references=SOURCES,
            weld_note=WELD_NOTE, weld_sources=(),
        )
