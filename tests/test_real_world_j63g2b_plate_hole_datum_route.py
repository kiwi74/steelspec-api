"""J63G2 (Stage 2B) — the plate hole datum DECISION STORE and its authenticated ROUTE.

WHAT THIS PROVES
================
`app.engineering_data.plate_hole_datum_decision_repository` persists ONE datum decision per call —
insert-only, with named refusals for a missing schema, a duplicate, a foreign document, a CHECK
violation and an append-only trigger — and reports an UNAVAILABLE store distinctly from an EMPTY
one. `app.production_plate_holes` composes an authenticated, project-authorized route that derives
the reviewer and the revision SERVER-SIDE, refuses server-owned body fields, verifies plate
membership and document ownership, and releases the project claim on every path.

WHAT THIS ALSO PROVES — THE POINT
=================================
A RECORDED DECISION CLEARS NO GATE. Nothing here builds geometry, and the PL028 source detail is
asserted to remain exactly as it was: unresolved, no coordinates. Persisting a claim and applying it
are different acts, and this stage performs only the first.

OFFLINE BY CONSTRUCTION: no database, no credentials, no migration. Every seam is a double.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2b.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2b-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.engineering_data import plate_hole_datum_decision_repository as repo  # noqa: E402
from app.engineering_data.plate_hole_datum_decision_repository import (  # noqa: E402
    PlateHoleDatumRefused,
    plate_hole_datum_decisions_for_project,
    read_plate_hole_datum_decisions,
    record_plate_hole_datum_decision,
)
from app.production_plate_holes import (  # noqa: E402
    PlateHoleDatumRouteRefused,
    parse_datum_body,
    record_plate_hole_datum,
)

REPO = Path(__file__).resolve().parent.parent
PROJECT_ID = "0d05e86d-0000-4000-8000-000000000001"
PLATE = "PL028"
OTHER_PLATE = "PL999"
DOCUMENT = "doc-a"
FOREIGN_DOCUMENT = "doc-from-another-project"

#: A valid RESOLVED_HUMAN body: a named end, an explicit edge statement, and an explicit reading of
#: the competing dimensions with the offset the chain uses.
def _body(**overrides) -> dict:
    body = {
        "expected_revision": 0,
        "plate_mark": PLATE,
        "chain_axis": "LENGTH",
        "decision_kind": "RESOLVED_HUMAN",
        "rationale": "read off sheet 001's own plate detail",
        "datum_end": "START",
        "datum_end_statement": "the 155 mm edge at the START of the length chain",
        "dimension_interpretation": "SAME_DIMENSION",
        "governing_offset_mm": 30.0,
        "governing_chain_mm": [30.0, 125.0],
    }
    body.update(overrides)
    return body


# ======================================================================================
# Doubles.
# ======================================================================================
class _Store:
    """The project store: its member rows and its own documents, and nothing else."""

    def __init__(self, *, marks=(PLATE,), document_ids=(DOCUMENT,)):
        self._marks = tuple(marks)
        self._documents = tuple(document_ids)

    def member_rows_for_project(self, project_id):
        return [{"mark": mark} for mark in self._marks]

    def project_documents_for_project(self, project_id):
        return [{"id": document} for document in self._documents]


class _ClaimRefused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Claims:
    def __init__(self, *, refuse=None):
        self.refuse = refuse
        self.released = []

    def acquire_project_review_claim(self, project_id, holder, *, client=None):
        if self.refuse:
            raise _ClaimRefused(self.refuse)
        return types.SimpleNamespace(claim_token="tok-1")

    def release_project_review_claim(self, project_id, claim_token, *, client=None):
        self.released.append(claim_token)


class _Decisions:
    """The decision store the route writes through: records the call, or refuses as told."""

    def __init__(self, *, refuse=None):
        self.refuse = refuse
        self.calls = []

    def __call__(self, project_id, **kwargs):
        if self.refuse:
            raise PlateHoleDatumRefused(self.refuse, "the database said no")
        self.calls.append((project_id, kwargs))
        return {
            "plate_mark": kwargs["plate_mark"], "chain_axis": kwargs["chain_axis"],
            "decision_kind": kwargs["decision_kind"], "datum_end": kwargs.get("datum_end"),
            "dimension_interpretation": kwargs.get("dimension_interpretation"),
            "governing_offset_mm": kwargs.get("governing_offset_mm"),
            "reviewer": kwargs["reviewer"], "review_revision": kwargs["review_revision"],
            "recorded_at": "2026-10-12T00:00:00Z",
        }


class _FakeClient:
    """The database client the repository calls: a chainable stub that records the write."""

    def __init__(self, *, error=None, data=None):
        self.error = error
        self.data = data
        self.inserted = None
        self.filters: list[tuple] = []

    def table(self, name):
        assert name == repo.DECISION_TABLE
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


def _record(body, *, store=None, claims=None, decisions=None, head=0, reviewer="reviewer-1"):
    return record_plate_hole_datum(
        PROJECT_ID, reviewer=reviewer, body=body, store=store or _Store(),
        claims=claims or _Claims(), decisions=decisions or _Decisions(),
        head_revision=head, client=object(),
    )


# ======================================================================================
# 1. The repository — one insert, and named refusals.
# ======================================================================================
class TestTheRepository:
    def test_the_insert_carries_the_decision_fields(self):
        client = _FakeClient()
        row = record_plate_hole_datum_decision(
            PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
            rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
            datum_end_statement="the START edge", dimension_interpretation="SAME_DIMENSION",
            governing_offset_mm=30.0, governing_chain_mm=(30.0, 125.0), client=client)
        assert client.inserted["plate_mark"] == PLATE
        assert client.inserted["chain_axis"] == "LENGTH"
        assert client.inserted["dimension_interpretation"] == "SAME_DIMENSION"
        assert client.inserted["governing_chain_mm"] == [30.0, 125.0]   # a JSON array, not a tuple
        assert client.inserted["reviewer"] == "r-1" and client.inserted["review_revision"] == 0
        assert row["plate_mark"] == PLATE

    def test_a_document_backed_decision_is_accepted(self):
        client = _FakeClient()
        record_plate_hole_datum_decision(
            PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_DOCUMENT",
            rationale="read from the document", review_revision=0, reviewer="r-1", datum_end="END",
            datum_end_statement="the far edge", dimension_interpretation="DISTINCT_DIMENSION",
            evidence_document_id=DOCUMENT, evidence_page=1, client=client)
        assert client.inserted["evidence_document_id"] == DOCUMENT

    def test_an_invalid_record_is_refused_before_any_insert(self):
        client = _FakeClient()
        with pytest.raises(ValueError):        # a resolved decision with no interpretation
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
                rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
                datum_end_statement="the START edge", dimension_interpretation=None,
                client=client)
        assert client.inserted is None         # nothing reached the database

    def test_a_duplicate_refusal_is_named(self):
        with pytest.raises(PlateHoleDatumRefused) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
                rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
                datum_end_statement="edge", dimension_interpretation="DISTINCT_DIMENSION",
                client=_FakeClient(error=_DbError(code="23505", message="duplicate key")))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_DUPLICATE"

    def test_an_unknown_document_fk_is_named(self):
        with pytest.raises(PlateHoleDatumRefused) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH",
                decision_kind="RESOLVED_DOCUMENT", rationale="why", review_revision=0, reviewer="r-1",
                datum_end="START", datum_end_statement="edge",
                dimension_interpretation="DISTINCT_DIMENSION",
                evidence_document_id="doc-x", evidence_page=1,
                client=_FakeClient(error=_DbError(
                    code="23503", message="violates foreign key on project_documents")))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_UNKNOWN_DOCUMENT"

    def test_a_check_violation_is_named(self):
        with pytest.raises(PlateHoleDatumRefused) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
                rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
                datum_end_statement="edge", dimension_interpretation="DISTINCT_DIMENSION",
                client=_FakeClient(error=_DbError(
                    code="23514", message="violates check constraint")))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_UNREPRESENTABLE"

    def test_an_append_only_trigger_refusal_is_named(self):
        with pytest.raises(PlateHoleDatumRefused) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
                rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
                datum_end_statement="edge", dimension_interpretation="DISTINCT_DIMENSION",
                client=_FakeClient(error=_DbError(
                    code="P0001",
                    message="PLATE_HOLE_DATUM_REFUSED_APPEND_ONLY: UPDATE on ... is refused")))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_APPEND_ONLY"

    def test_the_repository_exposes_no_update_or_delete(self):
        source = (REPO / "app" / "engineering_data"
                  / "plate_hole_datum_decision_repository.py").read_text(encoding="utf-8")
        for forbidden in (".update(", ".delete(", ".upsert(", "def update", "def delete"):
            assert forbidden not in source, forbidden

    def test_a_generic_foreign_key_error_is_re_raised_not_mislabelled(self):
        """A 23503 whose message AND details do not identify the evidence-document FK is NOT
        mapped to a document refusal — it is re-raised unchanged. Only a foreign-key violation
        the database itself attributes to `project_documents` becomes UNKNOWN_DOCUMENT."""
        error = _DbError(code="23503",
                         message='insert or update violates foreign key constraint "some_fkey"',
                         details='Key (other_id)=(x) is not present in table "some_other_table".')
        with pytest.raises(_DbError) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH",
                decision_kind="RESOLVED_DOCUMENT", rationale="why", review_revision=0,
                reviewer="r-1", datum_end="START", datum_end_statement="edge",
                dimension_interpretation="DISTINCT_DIMENSION",
                evidence_document_id="doc-x", evidence_page=1,
                client=_FakeClient(error=error))
        assert raised.value is error                             # the same error, re-raised
        assert not isinstance(raised.value, PlateHoleDatumRefused)


# ======================================================================================
# 2. An unapplied store is a STATE, not a crash — and NOT an empty history.
# ======================================================================================
class TestTheUnavailableStoreIsNamedNotRaised:
    def _absent(self):
        return _DbError(code="PGRST205",
                        message="Could not find the table 'public.plate_hole_datum_decisions' in "
                                "the schema cache")

    def test_the_insert_maps_an_absent_store_to_the_named_refusal(self):
        with pytest.raises(PlateHoleDatumRefused) as raised:
            record_plate_hole_datum_decision(
                PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH", decision_kind="RESOLVED_HUMAN",
                rationale="why", review_revision=0, reviewer="r-1", datum_end="START",
                datum_end_statement="edge", dimension_interpretation="DISTINCT_DIMENSION",
                client=_FakeClient(error=self._absent()))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_STORE_UNAVAILABLE"
        assert "schema cache" not in raised.value.detail     # the database's text is not carried out

    def test_an_unapplied_store_reads_as_no_decisions(self):
        client = _FakeClient(error=self._absent())
        assert plate_hole_datum_decisions_for_project(PROJECT_ID, client=client) == ()

    def test_a_genuine_read_failure_is_not_reported_as_an_empty_store(self):
        client = _FakeClient(error=_DbError(code="500", message="boom"))
        with pytest.raises(_DbError):
            plate_hole_datum_decisions_for_project(PROJECT_ID, client=client)

    def test_an_empty_history_is_not_the_unavailable_store(self):
        empty = plate_hole_datum_decisions_for_project(PROJECT_ID, client=_FakeClient(data=[]))
        assert empty == ()                                   # the store ANSWERED, with no rows
        unavailable = read_plate_hole_datum_decisions(PROJECT_ID,
                                                      client=_FakeClient(error=self._absent()))
        assert unavailable.store_read is False and unavailable.decisions == ()

    def test_a_read_that_answered_is_marked_read(self):
        read = read_plate_hole_datum_decisions(PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH",
                                               client=_FakeClient(data=[{"plate_mark": PLATE}]))
        assert read.store_read is True and read.decisions == ({"plate_mark": PLATE},)

    def test_the_read_filters_by_the_plate_and_axis(self):
        client = _FakeClient(data=[])
        read_plate_hole_datum_decisions(PROJECT_ID, plate_mark=PLATE, chain_axis="LENGTH",
                                        client=client)
        assert ("plate_mark", PLATE) in client.filters and ("chain_axis", "LENGTH") in client.filters


# ======================================================================================
# 3. The route — valid writes, derived server values, and claim discipline.
# ======================================================================================
class TestRecordingAValidDecision:
    def test_a_human_decision_is_recorded_with_the_reviewers_own_words(self):
        decisions = _Decisions()
        placed = _record(_body(), decisions=decisions)
        _project, kwargs = decisions.calls[0]
        assert kwargs["datum_end"] == "START"
        assert kwargs["datum_end_statement"] == "the 155 mm edge at the START of the length chain"
        assert kwargs["dimension_interpretation"] == "SAME_DIMENSION"
        assert placed["plate_mark"] == PLATE

    def test_a_document_decision_is_recorded(self):
        decisions = _Decisions()
        _record(_body(decision_kind="RESOLVED_DOCUMENT", evidence_document_id=DOCUMENT,
                      evidence_page=1), decisions=decisions)
        assert decisions.calls[0][1]["evidence_document_id"] == DOCUMENT

    def test_the_reviewer_and_the_revision_are_derived_server_side(self):
        decisions = _Decisions()
        _record(_body(expected_revision=7), decisions=decisions, head=7,
                reviewer="the-authenticated-reviewer")
        _project, kwargs = decisions.calls[0]
        assert kwargs["reviewer"] == "the-authenticated-reviewer"
        assert kwargs["review_revision"] == 7                 # J22's head, never the body

    def test_the_claim_is_released_on_success(self):
        claims = _Claims()
        _record(_body(), claims=claims)
        assert claims.released == ["tok-1"]

    def test_the_claim_is_released_on_a_refusal(self):
        claims = _Claims()
        with pytest.raises(PlateHoleDatumRouteRefused):
            _record(_body(), claims=claims, decisions=_Decisions(refuse="PLATE_HOLE_DATUM_REFUSED_DUPLICATE"))
        assert claims.released == ["tok-1"]                   # a refusal still releases the claim


# ======================================================================================
# 4. The refusals — the body boundary, authorization, ownership and revision.
# ======================================================================================
class TestTheBodyBoundary:
    @pytest.mark.parametrize("field", ["project_id", "reviewer", "recorded_at", "review_revision",
                                       "id", "decision_id"])
    def test_every_server_owned_field_is_refused(self, field):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            parse_datum_body(_body(**{field: "x"}))
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_SERVER_OWNED_FIELD"

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            parse_datum_body(_body(surprise="x"))
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_UNKNOWN_FIELD"

    def test_a_missing_required_field_is_refused(self):
        body = _body()
        del body["plate_mark"]
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            parse_datum_body(body)
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_MISSING_FIELD"

    def test_a_non_mapping_body_is_refused(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            parse_datum_body(["not", "a", "mapping"])
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_NOT_A_MAPPING"

    @pytest.mark.parametrize("override", [
        {"chain_axis": "AXIS"}, {"decision_kind": "MAYBE"}, {"plate_mark": "  "},
        {"expected_revision": -1}, {"expected_revision": True}, {"expected_revision": "0"},
    ])
    def test_an_invalid_field_is_refused(self, override):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            parse_datum_body(_body(**override))
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"

    def test_a_record_refused_by_the_shape_rules_is_refused_as_invalid_input(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(_body(dimension_interpretation=None))
        assert raised.value.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"


# ======================================================================================
# 4b. Non-integral and non-finite numbers are refused by the ROUTE's own validator, BEFORE
#     any claim, revision read, membership read or write — the record's own rules, reached
#     through the route, with an offline double that records any call.
# ======================================================================================
class TestNonIntegralAndNonFiniteNumbersAreRefused:
    def _refused_before_any_write(self, body) -> PlateHoleDatumRouteRefused:
        decisions = _Decisions()                      # records any call it receives
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(body, decisions=decisions)
        assert decisions.calls == []                  # nothing reached the decision store
        return raised.value

    @pytest.mark.parametrize("page", [True, False, 1.5, 0.0])
    def test_a_non_integral_evidence_page_is_refused_before_any_write(self, page):
        raised = self._refused_before_any_write(_body(
            decision_kind="RESOLVED_DOCUMENT", evidence_document_id=DOCUMENT, evidence_page=page))
        assert raised.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_governing_offset_is_refused_before_any_write(self, value):
        raised = self._refused_before_any_write(_body(governing_offset_mm=value))
        assert raised.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"

    @pytest.mark.parametrize("segment", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_governing_chain_segment_is_refused_before_any_write(self, segment):
        raised = self._refused_before_any_write(_body(governing_chain_mm=[30.0, segment]))
        assert raised.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"

    @pytest.mark.parametrize("value", [float("nan"), float("inf")])
    def test_a_non_finite_governing_offset_on_an_unresolved_decision_is_refused(self, value):
        raised = self._refused_before_any_write(_body(
            decision_kind="UNRESOLVED", datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=value, governing_chain_mm=None))
        assert raised.code == "PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD"


class TestTheRefusals:
    def test_a_plate_that_is_not_a_member_is_refused(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(_body(plate_mark=OTHER_PLATE))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_PLATE_UNKNOWN"

    def test_a_document_from_another_project_is_refused(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(_body(decision_kind="RESOLVED_DOCUMENT",
                          evidence_document_id=FOREIGN_DOCUMENT, evidence_page=1),
                    store=_Store(document_ids=(DOCUMENT,)))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_DOCUMENT_NOT_OWNED"

    def test_a_stale_or_ahead_revision_is_refused(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as ahead:
            _record(_body(expected_revision=1), head=0)
        assert ahead.value.code == "PLATE_HOLE_DATUM_REFUSED_STALE_REVISION"
        with pytest.raises(PlateHoleDatumRouteRefused) as stale:
            _record(_body(expected_revision=0), head=3)
        assert stale.value.code == "PLATE_HOLE_DATUM_REFUSED_STALE_REVISION"

    def test_a_held_claim_is_refused_and_nothing_is_released(self):
        claims = _Claims(refuse="CLAIM_REFUSED_ACTIVE")
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(_body(), claims=claims)
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_CLAIM"
        assert claims.released == []

    def test_a_foreign_document_refusal_from_the_store_is_mapped(self):
        with pytest.raises(PlateHoleDatumRouteRefused) as raised:
            _record(_body(decision_kind="RESOLVED_DOCUMENT", evidence_document_id=DOCUMENT,
                          evidence_page=1),
                    decisions=_Decisions(refuse="PLATE_HOLE_DATUM_REFUSED_UNKNOWN_DOCUMENT"))
        assert raised.value.code == "PLATE_HOLE_DATUM_REFUSED_DOCUMENT_NOT_OWNED"


# ======================================================================================
# 5. The route surface and the status map — and the gate that did NOT move.
# ======================================================================================
class TestTheRouteSurface:
    def test_the_route_is_registered_post_only(self):
        from app.main import app

        methods = [tuple(sorted(r.methods)) for r in app.routes
                   if getattr(r, "path", None) == "/production/review/{project_id}/plate-hole-data"]
        assert methods == [("POST",)]

    def test_the_status_map(self):
        from app.main import _status_for_plate_hole_datum_refusal

        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_STORE_UNAVAILABLE") == 503
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_PLATE_UNKNOWN") == 404
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_DOCUMENT_NOT_OWNED") == 404
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_STALE_REVISION") == 409
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_DUPLICATE") == 409
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_REFUSED_CLAIM") == 409
        assert _status_for_plate_hole_datum_refusal("PLATE_HOLE_DATUM_INPUT_REFUSED_INVALID_FIELD") == 422

    def test_the_handler_maps_refusals_through_the_status_map(self):
        source = (REPO / "app" / "main.py").read_text(encoding="utf-8")
        start = source.index("def production_plate_hole_datum_decision")
        body = source[start:start + 900]
        assert "_status_for_plate_hole_datum_refusal(refused.code)" in body
        assert "except PlateHoleDatumRouteRefused as refused" in body

    def test_the_pl028_source_detail_is_unchanged_and_still_unresolved(self):
        """The gate did NOT move: the shipped PL028 evidence still places NO hole."""
        from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement

        detail = PlateHoleDetail(
            quantity=2, diameter_mm=18.0, chain_along_length_mm=(30.0, 125.0),
            chain_along_width_mm=(55.0, 140.0, 55.0), source_drawing="Selby Square C1136",
            source_page=1, datum_origin=None, competing_dimensions_mm=(30.0, 35.0))
        placement = resolve_hole_placement(detail, plate_along_length_mm=155.0,
                                            plate_along_width_mm=250.0)
        assert placement.resolved is False and placement.centres == ()

    def test_the_route_module_builds_no_geometry(self):
        source = (REPO / "app" / "production_plate_holes.py").read_text(encoding="utf-8").lower()
        for forbidden in ("cadquery", "resolve_hole_placement", "generate_geometry",
                          "generate_component_plate_detail_pdf", "build_plate_with_hole_centres"):
            assert forbidden not in source, forbidden
