"""STAGE 7H — REVIEWED MEMBER LENGTHS IN THE FABRICATION SCHEDULE.

WHAT THIS PROVES
================
A human reviewer may SUPPLY a member length through the MVP member-review answer, and that
value is recorded (never written back: `steel_members.length_mm` is untouched). The Steel
Member Schedule now shows it in a SEPARATE `Reviewed Length` column, read from the project's
CURRENT recorded review revision, so an extracted length can never be presented as a reviewed
one:

  * a valid reviewed length appears with its review-package provenance;
  * the extracted `length_mm` stays in the `Length (mm)` column, unchanged;
  * no recorded review reads `Not reviewed`;
  * a snapshot of ANOTHER project, and a review state that cannot be read, read `Unavailable`;
  * a mark reviewed by MORE THAN ONE package is `Ambiguous`, and neither value is shown — a
    reviewed value never silently attaches to another member sharing the same mark;
  * a recorded answer the existing validator refuses (bad mark, non-positive length), and one
    with no package identity, fail the whole read closed rather than show a value;
  * the Stage 7B `Review` and Stage 7D `Assembly Membership` columns and every other column
    remain, in BOTH schedule branches.

STAGE 7I-A adds one distinction (see `TestAbsentVersusUnreadable`): a project with genuinely no
recorded revision reads `Not reviewed`, but a project whose revision header EXISTS while its
snapshot cannot be reconstructed reads `Unavailable` — the two are told apart by the repository's
own header read, never inferred from the missing snapshot.

Everything is driven through the REAL `generate_report_pdf` and the REAL
`app.report.reviewed_lengths` read, offline, with the report's own fake read boundary and a
controlled fake answer to the ONE existing review read (`read_connection_review_state`). No
external drawing, third-party fixture, database, migration or write is touched.

READ-ONLY: nothing is persisted and nothing is written to the review store.
"""
from __future__ import annotations

import inspect
import os

os.environ.setdefault("SUPABASE_URL", "https://stage7h-reviewed-length.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7h-placeholder")

import pytest  # noqa: E402

from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    ReviewSnapshot,
    ReviewSnapshotItem,
    evidence_identity,
)
from app.cad_engine.exception_resolution import ANSWER_MEMBER_REVIEW_VALUES  # noqa: E402
from app.engineering_data.connection_review_repository import (  # noqa: E402
    NO_PERSISTED_CONNECTION_REVIEW_STATE,
    REVIEW_STATE_RECORDED,
    RecordedReviewState,
)
from app.report import pdf_generator, reviewed_lengths  # noqa: E402
from tests.test_real_world_j4_production_extraction_report_truth import (  # noqa: E402
    _ReportSupabase,
    _pdf_text,
)

PROJECT = "P-REVIEWED"
EXTRACTED = 4200

# --------------------------------------------------------------------------------------
# Fingerprinted evidence (STAGE 7I-D). Two row-sets differing ONLY in a column the existing
# fingerprint covers (`review_status`) — so their identities differ and the review is stale —
# and neither of which touches `length_mm`, which the fingerprint does NOT cover.
# --------------------------------------------------------------------------------------
EVIDENCE_ROWS = {
    "steel_members": ({"id": "m1", "mark": "X", "section_name": "150UB14",
                       "review_status": "extracted", "total_weight_kg": 62.4},),
    "connections": ({"review_status": "extracted"},),
}
EVIDENCE_ROWS_CHANGED = {
    "steel_members": ({"id": "m1", "mark": "X", "section_name": "150UB14",
                       "review_status": "review_required", "total_weight_kg": 62.4},),
    "connections": ({"review_status": "extracted"},),
}
_UNSET = object()


# --------------------------------------------------------------------------------------
# Controlled review state, built from the REAL dataclasses — no database is touched.
# --------------------------------------------------------------------------------------
def _answer(marks_lengths: dict[str, float]) -> dict[str, dict]:
    return {mark: {"status": "confirmed", "length_mm": length} for mark, length in marks_lengths.items()}


def _item(package_id, marks_lengths, *, revision=1):
    tasks = ()
    if marks_lengths is not None:
        tasks = ({
            "task_id": f"{package_id}-T01",
            "task_type": "MVP_MEMBER_REVIEW",
            "answer_type": ANSWER_MEMBER_REVIEW_VALUES,
            "resolution": {
                "task_id": f"{package_id}-T01",
                "task_type": "MVP_MEMBER_REVIEW",
                "answer_type": ANSWER_MEMBER_REVIEW_VALUES,
                "answer": marks_lengths,
                "evidence": "",
            },
        },)
    return ReviewSnapshotItem(
        review_package_id=package_id, connection_id=f"c-{package_id}", decision="REVIEW",
        output_status=None, verification_status=None, last_processed_revision=revision,
        blocker_codes=(), warning_codes=(), ai_readings={}, evidence={}, provenance={},
        tasks=tasks, generated_files=(),
    )


def _state(items, *, revision=1, project=PROJECT, code=REVIEW_STATE_RECORDED,
           evidence_rows=None, recorded_identity=_UNSET):
    """One recorded review state. The snapshot's `evidence_identity` is the REAL fingerprint of
    `evidence_rows` (default `EVIDENCE_ROWS`), so the staleness comparison runs against genuine
    digests; `recorded_identity` overrides it verbatim to exercise an absent/malformed record."""
    snapshot = None
    if items is not None:
        identity = (evidence_identity(evidence_rows if evidence_rows is not None else EVIDENCE_ROWS)
                    if recorded_identity is _UNSET else recorded_identity)
        snapshot = ReviewSnapshot(
            project_id=project, review_revision=revision, project_status="INCOMPLETE",
            evidence_identity=identity, evidence_run_ids=(), items=tuple(items),
        )
    return RecordedReviewState(project_id=PROJECT, code=code, snapshot=snapshot,
                              revisions=() if snapshot is None else (revision,))


def _patch(monkeypatch, state, *, raises=None, recorded_revision=None, revision_raises=None,
           current_rows=EVIDENCE_ROWS, evidence_raises=None, identity_raises=None):
    """Answer the existing review and evidence reads with controlled data (or a raised error).

    STAGE 7I-A: `reviewed_lengths` ALSO asks the repository's own header read
    (`latest_recorded_revision`) whenever the snapshot is None, to tell "no revision recorded"
    (→ Not reviewed) from "a revision is recorded but its snapshot could not be reconstructed"
    (→ Unavailable). `recorded_revision` is that read's answer.

    STAGE 7I-D: it ALSO asks the project's own evidence reader (`project_evidence_rows`) and
    fingerprints the result (`evidence_identity`) to compare via the REAL `snapshot_is_stale`.
    `current_rows` is the current evidence (default: the unchanged `EVIDENCE_ROWS` → not stale);
    `evidence_raises` makes that read fail; `identity_raises` makes the fingerprint fail.
    """
    def _read(project_id, *, review_instance_id=None, client=None):
        if raises is not None:
            raise raises
        return state

    def _latest(project_id, *, review_instance_id=None, client=None):
        if revision_raises is not None:
            raise revision_raises
        return recorded_revision

    def _evidence(project_id, *, repository=None):
        if evidence_raises is not None:
            raise evidence_raises
        return current_rows

    def _identity(rows):
        if identity_raises is not None:
            raise identity_raises
        return evidence_identity(rows)

    monkeypatch.setattr(reviewed_lengths, "read_connection_review_state", _read)
    monkeypatch.setattr(reviewed_lengths, "latest_recorded_revision", _latest)
    monkeypatch.setattr(reviewed_lengths, "project_evidence_rows", _evidence)
    monkeypatch.setattr(reviewed_lengths, "evidence_identity", _identity)


def _member(mark, *, length=EXTRACTED, page=3, drawing="003", legacy=False):
    row = {"mark": mark, "section_name": "150UB14", "section_name_raw": "150UB14",
           "length_mm": length, "quantity": 1, "total_weight_kg": 62.4, "weight_per_metre": 14.9,
           "source_page": page, "source_drawing": drawing, "source_drawing_id": "D-1",
           "review_status": "extracted", "section_resolution": "EXACT", "confidence": "high",
           "grade": "300"}
    if legacy:
        row["source_page"] = row["source_drawing"] = row["source_drawing_id"] = None
    return row


def _schedule_text(members, monkeypatch, *, state, **patch_kwargs):
    _patch(monkeypatch, state, **patch_kwargs)
    client = _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, members, [])
    monkeypatch.setattr(pdf_generator, "supabase", client)
    return " ".join(_pdf_text(pdf_generator.generate_report_pdf(PROJECT)).split())


# ======================================================================================
# 1-3 — a reviewed length is shown, the extracted one is kept, and their columns differ.
# ======================================================================================
class TestTheReviewedLengthIsShownApart:
    def test_the_read_attributes_the_value_to_the_package_and_revision(self, monkeypatch):
        _patch(monkeypatch, _state([_item("PKG-1", _answer({"X": 5000}))]))
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is True
        entry = read.by_mark["X"]
        assert (entry.length_mm, entry.review_package_id, entry.review_revision) == (5000.0, "PKG-1", 1)
        assert entry.provenance == "HUMAN_SUPPLEMENTED"

    def test_the_report_shows_the_reviewed_length_with_package_provenance(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert "Reviewed Length" in text
        assert "5000" in text                       # the reviewed value
        assert "PKG-1" in text and "rev 1" in text  # its provenance
        assert "4200" in text                       # the EXTRACTED length, still shown

    def test_the_extracted_length_column_is_unchanged_and_the_row_is_not_mutated(self, monkeypatch):
        member = _member("X", length=EXTRACTED)
        _schedule_text([member], monkeypatch, state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert member["length_mm"] == EXTRACTED     # nothing overwrote the row

    def test_no_recorded_member_review_reads_not_reviewed(self, monkeypatch):
        # A recorded revision that carries NO member-review answer at all.
        text = _schedule_text([_member("X")], monkeypatch, state=_state([_item("PKG-1", None)]))
        assert "Not reviewed" in text
        assert "5000" not in text

    def test_a_project_with_genuinely_no_review_state_reads_not_reviewed(self, monkeypatch):
        # No revision header exists at all (`latest_recorded_revision` → None): genuinely absent.
        _patch(monkeypatch, _state(None, code=NO_PERSISTED_CONNECTION_REVIEW_STATE),
               recorded_revision=None)
        client = _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, [_member("X")], [])
        monkeypatch.setattr(pdf_generator, "supabase", client)
        text = " ".join(_pdf_text(pdf_generator.generate_report_pdf(PROJECT)).split())
        assert "Not reviewed" in text
        assert "Unavailable" not in text


# ======================================================================================
# STAGE 7I-A — a missing snapshot is NOT "nothing was recorded".
# ======================================================================================
class TestAbsentVersusUnreadable:
    def test_a_recorded_revision_whose_snapshot_cannot_be_reconstructed_is_unavailable(self, monkeypatch):
        """The read boundary reports this the same way as "no revision" (snapshot=None,
        revisions=()); it is the repository's own header read that distinguishes them."""
        _patch(monkeypatch,
               _state(None, code=NO_PERSISTED_CONNECTION_REVIEW_STATE),
               recorded_revision=3)          # a revision IS recorded…
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is False and read.by_mark == {}
        client = _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, [_member("X")], [])
        monkeypatch.setattr(pdf_generator, "supabase", client)
        text = " ".join(_pdf_text(pdf_generator.generate_report_pdf(PROJECT)).split())
        assert "Unavailable" in text
        assert "Not reviewed" not in text

    def test_an_indeterminate_revision_read_is_unavailable(self, monkeypatch):
        """The header read itself failing is an indeterminate state, not an absence."""
        _patch(monkeypatch, _state(None), recorded_revision=None,
               revision_raises=RuntimeError("the revision header could not be read"))
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is False

    def test_a_verifiable_absent_state_is_not_reported_unavailable(self, monkeypatch):
        """The other side of the distinction: a header read that answers None is trustworthy."""
        _patch(monkeypatch, _state(None), recorded_revision=None)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is True and read.review_revision is None


# ======================================================================================
# STAGE 7I-B — a reviewed length keyed by a bare mark is not shown when the SCHEDULE carries
# that mark on more than one row.
# ======================================================================================
def _member_with_section(mark, section, **kwargs):
    row = _member(mark, **kwargs)
    row["section_name"] = row["section_name_raw"] = section
    return row


class TestDuplicateScheduleMarks:
    def test_a_mark_on_one_row_displays_its_reviewed_length(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert "5000" in text and "PKG-1" in text and "rev 1" in text

    def test_a_mark_on_two_rows_shows_no_reviewed_length_on_either(self, monkeypatch):
        members = [_member_with_section("X", "150UB14"), _member_with_section("X", "200UB25")]
        text = _schedule_text(members, monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert "Ambiguous" in text
        assert "5000" not in text and "PKG-1" not in text

    def test_duplicate_marks_remain_separate_schedule_rows(self, monkeypatch):
        members = [_member_with_section("X", "150UB14"), _member_with_section("X", "200UB25")]
        text = _schedule_text(members, monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert members[0]["mark"] == members[1]["mark"] == "X"   # neither row was merged away
        assert "150UB14" in text and "200UB25" in text           # both rows still render

    def test_a_reviewed_mark_with_no_schedule_member_is_ignored(self, monkeypatch):
        text = _schedule_text([_member("Z")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        assert "5000" not in text and "PKG-1" not in text
        assert "Not reviewed" in text                            # Z is simply not reviewed
        # No schedule row was invented for the unrelated reviewed mark X.
        table = text[text.find("Mark Section"):text.find("Total structural steel")]
        assert "Z" in table and " X " not in table

    def test_a_duplicate_mark_the_duplicate_does_not_mean_ambiguous_when_unreviewed(self, monkeypatch):
        # Two rows share the mark but NOTHING was reviewed for it: `Not reviewed` is accurate and
        # no ambiguity is claimed (the guard only blocks a reviewed value, it invents no review).
        members = [_member_with_section("X", "150UB14"), _member_with_section("X", "200UB25")]
        text = _schedule_text(members, monkeypatch, state=_state([_item("PKG-1", None)]))
        assert "Not reviewed" in text and "Ambiguous" not in text


# ======================================================================================
# STAGE 7I-D — the review's evidence fingerprint must still be current.
# ======================================================================================
class TestEvidenceStaleness:
    def test_changed_fingerprinted_evidence_suppresses_the_value_as_stale(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]),
                              current_rows=EVIDENCE_ROWS_CHANGED)
        assert "Stale" in text
        assert "5000" not in text and "PKG-1" not in text      # value AND provenance suppressed
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.stale is True and "X" in read.by_mark      # a value existed; it is withheld

    def test_unchanged_fingerprinted_evidence_keeps_the_value_and_provenance(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]),
                              current_rows=EVIDENCE_ROWS)
        assert "5000" in text and "PKG-1" in text and "rev 1" in text
        assert "Stale" not in text

    def test_an_absent_or_malformed_recorded_identity_is_unavailable(self, monkeypatch):
        # `{}` has no `evidence_kind`, so the comparison RAISES — indeterminate, not fresh.
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))],
                                           recorded_identity={}),
                              current_rows=EVIDENCE_ROWS)
        assert "Unavailable" in text
        assert "5000" not in text and "Stale" not in text

    def test_a_read_failure_for_the_current_evidence_is_unavailable(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]),
                              evidence_raises=RuntimeError("the evidence could not be read"))
        assert "Unavailable" in text
        assert "5000" not in text and "Stale" not in text

    def test_a_fingerprint_failure_is_unavailable(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]),
                              identity_raises=TypeError("the rows could not be fingerprinted"))
        assert "Unavailable" in text
        assert "5000" not in text and "Stale" not in text

    def test_staleness_is_not_computed_when_there_is_nothing_to_suppress(self, monkeypatch):
        # The item carries NO member-review answer, so `by_mark` is empty: no reviewed value can
        # be shown, the evidence read is skipped, and a failing evidence reader cannot leak in.
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", None)]),
                              evidence_raises=RuntimeError("should never be called"))
        assert "Not reviewed" in text
        assert "Unavailable" not in text and "Stale" not in text

    def test_a_non_stale_result_is_not_described_as_verification(self, monkeypatch):
        """The reviewed cell shows the value and provenance only. (The report's fixed cover
        disclaimer does contain the words 'verified against the original structural drawings';
        that boilerplate is outside the schedule, so the check is scoped to the table.)"""
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]),
                              current_rows=EVIDENCE_ROWS)
        table = text[text.find("Mark Section"):text.find("Total structural steel")].lower()
        assert "5000" in table
        for phrase in ("matches current", "current extracted", "matches the extraction",
                       "verified against", "up to date", "current length", "verified length",
                       "verified", "approved"):
            assert phrase not in table, phrase


# ======================================================================================
# 4-8 — every way the evidence can fail to establish identity, and each fails closed.
# ======================================================================================
class TestFailClosed:
    def test_the_read_boundary_takes_no_revision_so_a_stale_one_is_never_requested(self):
        params = inspect.signature(reviewed_lengths.reviewed_lengths_for_project).parameters
        assert "revision" not in params and "review_revision" not in params

    def test_a_snapshot_of_another_project_is_refused(self, monkeypatch):
        other = _state([_item("PKG-1", _answer({"X": 5000}))], project="P-OTHER")
        _patch(monkeypatch, other)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is False and read.by_mark == {}

    def test_an_unreadable_review_state_is_unavailable_not_not_reviewed(self, monkeypatch):
        # The read RAISING, as a database failure would: "could not read" is not "not reviewed".
        _patch(monkeypatch, _state(None),
               raises=RuntimeError("the review store could not be read"))
        client = _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, [_member("X")], [])
        monkeypatch.setattr(pdf_generator, "supabase", client)
        text = " ".join(_pdf_text(pdf_generator.generate_report_pdf(PROJECT)).split())
        assert "Unavailable" in text
        assert "Not reviewed" not in text

    def test_one_package_reviewing_a_mark_is_unambiguous(self, monkeypatch):
        _patch(monkeypatch, _state([_item("PKG-1", _answer({"X": 5000, "Y": 3000}))]))
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert set(read.by_mark) == {"X", "Y"} and read.ambiguous_marks == frozenset()

    def test_two_packages_reviewing_the_same_mark_is_ambiguous_and_neither_is_shown(self, monkeypatch):
        state = _state([_item("PKG-1", _answer({"X": 5000})),
                        _item("PKG-2", _answer({"X": 6000}))])
        _patch(monkeypatch, state)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert "X" not in read.by_mark and read.ambiguous_marks == frozenset({"X"})
        text = _schedule_text([_member("X")], monkeypatch, state=state)
        assert "Ambiguous" in text
        assert "5000" not in text and "6000" not in text

    def test_conflicting_values_for_one_mark_fail_closed(self, monkeypatch):
        state = _state([_item("PKG-1", _answer({"X": 5000})),
                        _item("PKG-2", _answer({"X": 5000}))])  # same value, still two packages
        _patch(monkeypatch, state)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.by_mark == {} and read.ambiguous_marks == frozenset({"X"})

    def test_a_non_positive_length_is_not_shown_as_a_valid_reviewed_length(self, monkeypatch):
        for bad in (0, -5):
            state = _state([_item("PKG-1", _answer({"X": bad}))])
            _patch(monkeypatch, state)
            read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
            # The existing validator refuses it, so no reviewed value is produced at all.
            assert read.available is False and read.by_mark == {}
            text = _schedule_text([_member("X")], monkeypatch, state=state)
            assert "Unavailable" in text
            assert "Not reviewed" not in text and "Ambiguous" not in text

    def test_a_blank_mark_is_refused_by_the_existing_validator(self, monkeypatch):
        state = _state([_item("PKG-1", _answer({"  ": 5000}))])
        _patch(monkeypatch, state)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is False

    def test_a_value_with_no_package_identity_fails_closed(self, monkeypatch):
        state = _state([_item("", _answer({"X": 5000}))])
        _patch(monkeypatch, state)
        read = reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert read.available is False and read.by_mark == {}


# ======================================================================================
# 9-11 — what must not change, and both branches behave the same.
# ======================================================================================
class TestNothingExistingWasDropped:
    def test_the_7b_review_and_7d_assembly_columns_remain(self, monkeypatch):
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        for heading in ("Mark", "Section", "Length (mm)", "Qty", "Total (kg)", "Source",
                        "Section Status", "AI Confidence", "Review", "Assembly Membership",
                        "Reviewed Length"):
            assert heading in text, heading
        assert pdf_generator.MEMBER_REVIEW_LABELS["extracted"][0] in text

    def test_both_schedule_branches_show_the_reviewed_length(self, monkeypatch):
        state = _state([_item("PKG-1", _answer({"X": 5000}))])
        sourced = _schedule_text([_member("X")], monkeypatch, state=state)
        legacy = _schedule_text([_member("X", legacy=True)], monkeypatch, state=state)
        for text in (sourced, legacy):
            assert "Reviewed Length" in text and "5000" in text and "PKG-1" in text

    def test_the_read_is_scoped_to_the_project_it_was_asked_for(self, monkeypatch):
        seen = {}

        def _read(project_id, *, review_instance_id=None, client=None):
            seen["project_id"] = project_id
            return _state([_item("PKG-1", _answer({"X": 5000}))])

        monkeypatch.setattr(reviewed_lengths, "read_connection_review_state", _read)
        reviewed_lengths.reviewed_lengths_for_project(PROJECT)
        assert seen["project_id"] == PROJECT

    def test_no_reviewed_length_label_claims_verification(self, monkeypatch):
        for label, _colour in (pdf_generator._REVIEWED_LENGTH_NOT_REVIEWED,
                               pdf_generator._REVIEWED_LENGTH_AMBIGUOUS,
                               pdf_generator._REVIEWED_LENGTH_UNAVAILABLE,
                               pdf_generator._REVIEWED_LENGTH_STALE):
            for word in ("Verified", "Approved", "Confirmed", "Human", "correct"):
                assert word not in label, (label, word)
        text = _schedule_text([_member("X")], monkeypatch,
                              state=_state([_item("PKG-1", _answer({"X": 5000}))]))
        for word in ("Verified", "Approved"):
            assert word not in text, word

    def test_no_new_authorization_mechanism_is_defined(self):
        # The read reuses the existing project-scoped review reader; it introduces no
        # authorization, claim or binding of its own.
        source = inspect.getsource(reviewed_lengths)
        for word in ("authorize", "authorization", "claim_token", "acquire_project_review_claim"):
            assert word not in source.lower()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
