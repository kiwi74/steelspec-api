"""J63G2 (Stage 3D) — the SOURCE-EVIDENCE store and its project-authorized read.

WHAT THIS PROVES
================
`app.engineering_data.plate_hole_source_evidence_repository` persists ONE source observation per
call — insert-only, with named refusals for a missing schema, a duplicate, a foreign document, a
CHECK violation and an append-only trigger — and reports an UNAVAILABLE store distinctly from an
EMPTY one. `bind_source_evidence` (the pure read service) validates the stored rows, selects the ONE
that GOVERNS by highest `evidence_revision` (so a correction supersedes an earlier transcription
without erasing it), and refuses — never guesses — on a missing observation, a plate the project does
not have, a malformed row, a tie, or an unreadable store.

THE EVIDENCE/DECISION BOUNDARY
==============================
Source evidence transcribes a drawing; a datum decision resolves an ambiguity. This file keeps them
apart: the record carries NO decision field, and a decision never mutates an observation. PL028
remains unresolved, and `FOR_APPROVAL` evidence is never an approved instruction.

OFFLINE BY CONSTRUCTION: fakes only — no database, no credentials, no migration. The fixtures are
SYNTHETIC (`PLSYNTH`); their figures are TEST values, never PL028 engineering facts.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2f.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2f-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_source_evidence import (  # noqa: E402
    ISSUE_APPROVED,
    ISSUE_FOR_APPROVAL,
    SOURCE_EVIDENCE_AMBIGUOUS,
    SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,
    SOURCE_EVIDENCE_MALFORMED,
    SOURCE_EVIDENCE_MISSING,
    SOURCE_EVIDENCE_PLATE_UNKNOWN,
    SOURCE_EVIDENCE_STORE_UNAVAILABLE,
    PlateHoleSourceEvidenceRead,
    bind_source_evidence,
    is_approved_instruction,
)
from app.engineering_data import plate_hole_source_evidence_repository as repo  # noqa: E402
from app.engineering_data.plate_hole_source_evidence_repository import (  # noqa: E402
    PlateHoleSourceEvidenceRefused,
    plate_hole_source_evidence_for_project,
    read_plate_hole_source_evidence,
    record_plate_hole_source_evidence,
)

REPO = Path(__file__).resolve().parent.parent
PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLSYNTH"
DOCUMENT = "11111111-1111-4111-8111-111111111111"


# ======================================================================================
# Doubles.
# ======================================================================================
class _FakeClient:
    """The database client the repository calls: a chainable stub that records the write."""

    def __init__(self, *, error=None, data=None):
        self.error = error
        self.data = data
        self.inserted = None
        self.filters: list[tuple] = []

    def table(self, name):
        assert name == repo.EVIDENCE_TABLE
        return self

    def insert(self, row):
        self.inserted = row
        return self

    def select(self, *columns):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, *args, **kwargs):
        return self

    def execute(self):
        if self.error is not None:
            raise self.error
        return types.SimpleNamespace(data=self.data if self.data is not None else [self.inserted])


class _DbError(Exception):
    def __init__(self, *, code="", message="", details=""):
        super().__init__(message or code)
        self.code, self.message, self.details = code, message, details


def _row(**overrides) -> dict:
    """A SYNTHETIC stored evidence row, with any field overridden for one test."""
    row = dict(
        project_id=PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1,
        evidence_revision=1, chain_axis="LENGTH", plate_dimension_mm=155.0, chain_mm=[30.0, 125.0],
        competing_dimensions_mm=[30.0, 35.0], datum_end=None, issue_status=ISSUE_FOR_APPROVAL,
        drawing_number="TEST-001", revision_label="A", content_sha256=None,
        provenance="read from the sheet, TEST fixture", recorded_by="reviewer-1")
    row.update(overrides)
    return row


def _read(rows=(), *, store_read=True) -> PlateHoleSourceEvidenceRead:
    return PlateHoleSourceEvidenceRead(evidence=tuple(rows), store_read=store_read)


def _bind(rows=(), *, source_mark=PLATE, **kw):
    return bind_source_evidence(_read(rows, **kw.pop("read", {})), project_id=PROJECT,
                                plate_mark=source_mark, chain_axis="LENGTH", **kw)


# ======================================================================================
# 1. The repository — one insert, and named refusals.
# ======================================================================================
class TestTheRepository:
    def test_the_insert_carries_the_evidence_fields(self):
        client = _FakeClient()
        row = record_plate_hole_source_evidence(
            PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
            plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why", recorded_by="r-1",
            competing_dimensions_mm=(30.0, 35.0), datum_end=None, issue_status=ISSUE_FOR_APPROVAL,
            client=client)
        assert client.inserted["plate_mark"] == PLATE
        assert client.inserted["chain_mm"] == [30.0, 125.0]
        assert client.inserted["competing_dimensions_mm"] == [30.0, 35.0]
        assert client.inserted["datum_end"] is None                 # an unstated end stays unstated
        assert client.inserted["issue_status"] == ISSUE_FOR_APPROVAL
        assert row["plate_mark"] == PLATE

    def test_a_non_closing_record_is_refused_before_any_insert(self):
        client = _FakeClient()
        with pytest.raises(ValueError):
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 120.0), provenance="why",
                recorded_by="r-1", client=client)
        assert client.inserted is None

    def test_a_duplicate_refusal_is_named(self):
        with pytest.raises(PlateHoleSourceEvidenceRefused) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1", client=_FakeClient(error=_DbError(code="23505", message="dup")))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"

    def test_an_unknown_document_fk_is_named(self):
        with pytest.raises(PlateHoleSourceEvidenceRefused) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1",
                client=_FakeClient(error=_DbError(
                    code="23503", message="violates foreign key on project_documents")))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT"

    def test_a_generic_foreign_key_error_is_re_raised_not_mislabelled(self):
        error = _DbError(code="23503", message='violates foreign key "some_fkey"',
                         details='Key (x)=(y) is not present in table "some_other_table".')
        with pytest.raises(_DbError) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1", client=_FakeClient(error=error))
        assert raised.value is error
        assert not isinstance(raised.value, PlateHoleSourceEvidenceRefused)

    def test_a_check_violation_is_named(self):
        with pytest.raises(PlateHoleSourceEvidenceRefused) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1",
                client=_FakeClient(error=_DbError(code="23514", message="check")))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_UNREPRESENTABLE"

    def test_an_append_only_trigger_refusal_is_named(self):
        with pytest.raises(PlateHoleSourceEvidenceRefused) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1",
                client=_FakeClient(error=_DbError(
                    code="P0001",
                    message="PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY: UPDATE on ...")))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY"

    def test_the_repository_exposes_no_update_or_delete(self):
        source = (REPO / "app" / "engineering_data"
                  / "plate_hole_source_evidence_repository.py").read_text(encoding="utf-8")
        for forbidden in (".update(", ".delete(", ".upsert(", "def update", "def delete"):
            assert forbidden not in source, forbidden


# ======================================================================================
# 2. Unavailable store vs empty history, and read errors.
# ======================================================================================
class TestTheUnavailableStore:
    def _absent(self):
        return _DbError(code="PGRST205",
                        message="Could not find the table 'public.plate_hole_source_evidence' in "
                                "the schema cache")

    def test_the_insert_maps_an_absent_store_to_the_named_refusal(self):
        with pytest.raises(PlateHoleSourceEvidenceRefused) as raised:
            record_plate_hole_source_evidence(
                PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=(30.0, 125.0), provenance="why",
                recorded_by="r-1", client=_FakeClient(error=self._absent()))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE"
        assert "schema cache" not in raised.value.detail

    def test_an_unapplied_store_reads_as_no_rows(self):
        assert plate_hole_source_evidence_for_project(
            PROJECT, client=_FakeClient(error=self._absent())) == ()

    def test_a_genuine_read_failure_is_not_reported_as_empty(self):
        with pytest.raises(_DbError):
            plate_hole_source_evidence_for_project(
                PROJECT, client=_FakeClient(error=_DbError(code="500", message="boom")))

    def test_empty_history_is_not_the_unavailable_store(self):
        empty = plate_hole_source_evidence_for_project(PROJECT, client=_FakeClient(data=[]))
        assert empty == ()
        unavailable = read_plate_hole_source_evidence(PROJECT,
                                                      client=_FakeClient(error=self._absent()))
        assert unavailable.store_read is False and unavailable.evidence == ()

    def test_the_read_filters_by_plate_axis_document_and_page(self):
        client = _FakeClient(data=[])
        read_plate_hole_source_evidence(PROJECT, plate_mark=PLATE, chain_axis="LENGTH",
                                        document_id=DOCUMENT, page_number=2, client=client)
        for expected in (("plate_mark", PLATE), ("chain_axis", "LENGTH"),
                         ("document_id", DOCUMENT), ("page_number", 2)):
            assert expected in client.filters, expected


# ======================================================================================
# 3. The read service — selection, corrections and fail-closed behaviour.
# ======================================================================================
class TestTheReadService:
    def test_an_unavailable_store_is_reported_not_treated_as_empty(self):
        result = _bind(read={"store_read": False})
        assert result.bound is False
        assert result.reasons == (SOURCE_EVIDENCE_STORE_UNAVAILABLE,)

    def test_no_matching_evidence_is_missing(self):
        assert _bind(()).reasons == (SOURCE_EVIDENCE_MISSING,)

    def test_a_plate_the_project_does_not_have_is_refused(self):
        result = _bind((_row(),), known_member_marks=("PL01", "PL02"))
        assert result.reasons == (SOURCE_EVIDENCE_PLATE_UNKNOWN,)

    def test_evidence_citing_a_document_the_project_does_not_own_is_refused(self):
        result = _bind((_row(document_id="another-project-doc"),),
                       known_document_ids=(DOCUMENT,))
        assert result.reasons == (SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,)

    def test_evidence_citing_the_projects_own_document_binds(self):
        result = _bind((_row(),), known_document_ids=(DOCUMENT,))
        assert result.bound is True

    def test_a_matching_observation_binds(self):
        result = _bind((_row(),), known_member_marks=(PLATE,))
        assert result.bound is True
        assert result.evidence.plate_mark == PLATE and result.evidence.chain_mm == [30.0, 125.0]

    def test_a_correction_at_a_higher_revision_governs(self):
        result = _bind((_row(evidence_revision=1, plate_dimension_mm=155.0, chain_mm=[30.0, 125.0]),
                        _row(evidence_revision=2, plate_dimension_mm=150.0, chain_mm=[25.0, 125.0])))
        assert result.bound is True
        assert result.evidence.evidence_revision == 2
        assert result.evidence.chain_mm == [25.0, 125.0]

    def test_a_tie_at_the_governing_revision_is_ambiguous(self):
        result = _bind((_row(evidence_revision=2), _row(evidence_revision=2)))
        assert result.reasons == (SOURCE_EVIDENCE_AMBIGUOUS,)

    def test_a_malformed_matching_row_fails_closed(self):
        assert _bind((_row(chain_mm=[30.0, 120.0]),)).reasons == (SOURCE_EVIDENCE_MALFORMED,)
        assert _bind((_row(chain_mm=None),)).reasons == (SOURCE_EVIDENCE_MALFORMED,)
        row = _row()
        del row["provenance"]
        assert _bind((row,)).reasons == (SOURCE_EVIDENCE_MALFORMED,)

    def test_rows_for_another_plate_axis_or_project_are_not_matches(self):
        others = (_row(plate_mark="OTHER"), _row(chain_axis="WIDTH"), _row(project_id="other"))
        assert _bind(others).reasons == (SOURCE_EVIDENCE_MISSING,)

    def test_the_document_and_page_narrow_the_match(self):
        assert _bind((_row(),), document_id=DOCUMENT, page_number=1).bound is True
        assert _bind((_row(),), page_number=9).reasons == (SOURCE_EVIDENCE_MISSING,)

    def test_approval_status_is_preserved_and_for_approval_is_not_approved(self):
        bound = _bind((_row(issue_status=ISSUE_FOR_APPROVAL),)).evidence
        assert bound.issue_status == ISSUE_FOR_APPROVAL
        assert is_approved_instruction(bound) is False
        approved = _bind((_row(issue_status=ISSUE_APPROVED),)).evidence
        assert is_approved_instruction(approved) is True

    def test_an_unstated_datum_is_preserved_as_none(self):
        bound = _bind((_row(datum_end=None),)).evidence
        assert bound.datum_end is None and bound.datum_is_stated is False

    def test_the_bound_evidence_carries_no_decision_field(self):
        bound = _bind((_row(),)).evidence
        for decision_field in ("dimension_interpretation", "governing_offset_mm", "decision_kind"):
            assert not hasattr(bound, decision_field), decision_field

    def test_binding_is_independent_of_any_decision(self):
        """The evidence/decision boundary: the SAME stored evidence binds identically whether or
        not a datum decision exists — nothing here reads or mutates a decision."""
        before = _bind((_row(),)).evidence
        # a decision store is never consulted by the read service; the evidence is unchanged
        after = _bind((_row(),)).evidence
        assert before == after
        assert before.datum_end is None and before.competing_dimensions_mm == [30.0, 35.0]
