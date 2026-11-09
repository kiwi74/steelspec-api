"""J63G2 (Stage 3F) — the AUTHENTICATED route that records a plate-hole SOURCE OBSERVATION.

WHAT THIS PROVES
================
`app.production_plate_hole_source.record_source_observation` composes an authenticated,
project-authorized write: it refuses unknown and server-owned fields, derives the recorder and the
`evidence_revision` SERVER-SIDE (a client never supplies a revision), verifies the document is the
project's OWN and the plate is one the project HAS, validates the observation through the contract,
and writes ONE row through the append-only repository. Duplicate, malformed, foreign-document and
unavailable-store outcomes map to the established named refusals; a correction is a NEW row at a
higher revision and never overwrites history.

OFFLINE BY CONSTRUCTION: fakes only — no database, no credentials, no production client, no
migration. Passing these tests proves the APPLICATION CONTRACT, not that a deployed database is ready
to accept writes — the source-evidence migration remains AUTHORED and UNAPPLIED.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2h.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2h-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_source_evidence import PlateHoleSourceEvidenceRead  # noqa: E402
from app.engineering_data.plate_hole_source_evidence_repository import (  # noqa: E402
    PlateHoleSourceEvidenceRefused,
)
from app.production_plate_hole_source import (  # noqa: E402
    PlateHoleSourceRouteRefused,
    parse_evidence_body,
    record_source_observation,
)

REPO = Path(__file__).resolve().parent.parent
PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLSYNTH"
DOCUMENT = "11111111-1111-4111-8111-111111111111"
ROUTE_PATH = "/production/review/{project_id}/plate-hole-source-evidence"


# ======================================================================================
# Doubles.
# ======================================================================================
class _Store:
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


class _Evidence:
    """The repository module as the route uses it: a read (with state) and a recording write."""

    def __init__(self, *, rows=(), store_read=True, refuse=None):
        self.rows = tuple(rows)
        self.store_read = store_read
        self.refuse = refuse
        self.calls = []
        self.reads = []

    def read_plate_hole_source_evidence(self, project_id, *, plate_mark=None, chain_axis=None,
                                        document_id=None, page_number=None, client=None):
        self.reads.append((plate_mark, chain_axis, document_id, page_number))
        return PlateHoleSourceEvidenceRead(evidence=self.rows, store_read=self.store_read)

    def record_plate_hole_source_evidence(self, project_id, **kwargs):
        if self.refuse:
            raise PlateHoleSourceEvidenceRefused(self.refuse, "the database said no")
        self.calls.append((project_id, kwargs))
        return {**kwargs, "id": "ev-1", "recorded_at": "2026-10-12T00:00:00Z"}


def _body(**overrides) -> dict:
    body = dict(plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=[30.0, 125.0], provenance="read off the sheet",
                issue_status="FOR_APPROVAL", competing_dimensions_mm=[30.0, 35.0], datum_end=None,
                drawing_number="TEST-001", revision_label="A")
    body.update(overrides)
    return body


def _record(body, *, store=None, claims=None, evidence=None, reviewer="r-1"):
    return record_source_observation(
        PROJECT, reviewer=reviewer, body=body, store=store or _Store(),
        claims=claims or _Claims(), evidence=evidence or _Evidence(), client=object())


# ======================================================================================
# 1. The body boundary — unknown and server-owned fields.
# ======================================================================================
class TestTheBodyBoundary:
    @pytest.mark.parametrize("field", ["project_id", "recorded_by", "evidence_revision", "id",
                                       "evidence_id", "recorded_at"])
    def test_every_server_owned_field_is_refused(self, field):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            parse_evidence_body(_body(**{field: "x"}))
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_SERVER_OWNED_FIELD"

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            parse_evidence_body(_body(surprise="x"))
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_UNKNOWN_FIELD"

    def test_a_missing_required_field_is_refused(self):
        body = _body()
        del body["document_id"]
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            parse_evidence_body(body)
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_MISSING_FIELD"

    def test_a_non_mapping_body_is_refused(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            parse_evidence_body(["no"])
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_NOT_A_MAPPING"

    @pytest.mark.parametrize("override", [
        {"plate_mark": "  "}, {"document_id": ""}, {"provenance": " "}, {"chain_axis": "AXIS"},
    ])
    def test_an_invalid_field_is_refused(self, override):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            parse_evidence_body(_body(**override))
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_INVALID_FIELD"

    def test_the_contract_rules_run_before_any_write(self):
        evidence = _Evidence()
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(chain_mm=[30.0, 120.0]), evidence=evidence)      # does not close on 155
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_INVALID_FIELD"
        assert evidence.calls == []


# ======================================================================================
# 2. Authorization-owned checks — plate membership and document ownership.
# ======================================================================================
class TestOwnership:
    def test_a_plate_the_project_does_not_have_is_refused(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), store=_Store(marks=("PL01",)))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_PLATE_UNKNOWN"

    def test_a_document_from_another_project_is_refused(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), store=_Store(document_ids=("other-doc",)))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_DOCUMENT_NOT_OWNED"

    def test_a_held_claim_is_refused_and_nothing_is_released(self):
        claims = _Claims(refuse="CLAIM_REFUSED_ACTIVE")
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), claims=claims)
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_CLAIM"
        assert claims.released == []

    def test_the_claim_is_released_on_success_and_on_refusal(self):
        claims = _Claims()
        _record(_body(), claims=claims)
        assert claims.released == ["tok-1"]
        claims = _Claims()
        with pytest.raises(PlateHoleSourceRouteRefused):
            _record(_body(), claims=claims,
                    evidence=_Evidence(refuse="PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"))
        assert claims.released == ["tok-1"]


# ======================================================================================
# 3. Server-derived identity and revision allocation.
# ======================================================================================
class TestServerDerivedAndRevisions:
    def test_the_recorder_is_the_authenticated_identity_not_the_body(self):
        evidence = _Evidence()
        _record(_body(), evidence=evidence, reviewer="the-authenticated-reviewer")
        _project, kwargs = evidence.calls[0]
        assert kwargs["recorded_by"] == "the-authenticated-reviewer"

    def test_the_first_observation_of_a_location_is_revision_one(self):
        evidence = _Evidence(rows=[])
        _record(_body(), evidence=evidence)
        assert evidence.calls[0][1]["evidence_revision"] == 1

    def test_a_correction_gets_the_next_revision(self):
        rows = [dict(plate_mark=PLATE, chain_axis="LENGTH", document_id=DOCUMENT, page_number=1,
                     evidence_revision=1),
                dict(plate_mark=PLATE, chain_axis="LENGTH", document_id=DOCUMENT, page_number=1,
                     evidence_revision=2)]
        evidence = _Evidence(rows=rows)
        _record(_body(), evidence=evidence)
        assert evidence.calls[0][1]["evidence_revision"] == 3
        # ...and the rows for a DIFFERENT location do not raise the revision
        other = _Evidence(rows=[dict(plate_mark=PLATE, chain_axis="LENGTH", document_id=DOCUMENT,
                                     page_number=9, evidence_revision=7)])
        _record(_body(), evidence=other)
        assert other.calls[0][1]["evidence_revision"] == 1

    def test_an_unreadable_store_is_a_named_refusal_not_a_silent_revision_one(self):
        evidence = _Evidence(store_read=False)
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), evidence=evidence)
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE"
        assert evidence.calls == []

    def test_the_observation_is_validated_against_the_projects_records(self):
        evidence = _Evidence()
        _record(_body(), evidence=evidence)
        assert evidence.reads == [(PLATE, "LENGTH", DOCUMENT, 1)]   # read at the SOURCE LOCATION


# ======================================================================================
# 4. Refusal mapping and issue-status preservation.
# ======================================================================================
class TestRefusalsAndStatus:
    def test_a_duplicate_refusal_from_the_store_is_mapped(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), evidence=_Evidence(refuse="PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"

    def test_a_foreign_document_refusal_from_the_store_is_mapped(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(),
                    evidence=_Evidence(refuse="PLATE_HOLE_SOURCE_REFUSED_UNKNOWN_DOCUMENT"))
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_DOCUMENT_NOT_OWNED"

    def test_the_issue_status_is_recorded_verbatim_and_never_promoted(self):
        evidence = _Evidence()
        observation = _record(_body(issue_status="FOR_APPROVAL"), evidence=evidence)
        assert evidence.calls[0][1]["issue_status"] == "FOR_APPROVAL"
        assert observation["issue_status"] == "FOR_APPROVAL"          # not rewritten to APPROVED

    def test_an_unstated_datum_is_recorded_as_none(self):
        evidence = _Evidence()
        _record(_body(datum_end=None), evidence=evidence)
        assert evidence.calls[0][1]["datum_end"] is None


# ======================================================================================
# 5. The route surface, the status map, and the write abstraction.
# ======================================================================================
class TestTheRouteSurface:
    def test_the_route_is_registered_post_only(self):
        from app.main import app

        methods = [tuple(sorted(r.methods)) for r in app.routes
                   if getattr(r, "path", None) == ROUTE_PATH]
        assert methods == [("POST",)]

    def test_the_status_map(self):
        from app.main import _status_for_plate_hole_source_refusal as status

        assert status("PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE") == 503
        assert status("PLATE_HOLE_SOURCE_REFUSED_CLAIM_UNAVAILABLE") == 503
        assert status("PLATE_HOLE_SOURCE_REFUSED_PLATE_UNKNOWN") == 404
        assert status("PLATE_HOLE_SOURCE_REFUSED_DOCUMENT_NOT_OWNED") == 404
        assert status("PLATE_HOLE_SOURCE_REFUSED_DUPLICATE") == 409
        assert status("PLATE_HOLE_SOURCE_REFUSED_CLAIM") == 409
        assert status("PLATE_HOLE_SOURCE_INPUT_REFUSED_INVALID_FIELD") == 422

    def test_the_handler_maps_refusals_through_the_status_map(self):
        source = (REPO / "app" / "main.py").read_text(encoding="utf-8")
        start = source.index("def production_plate_hole_source_observation")
        body = source[start:start + 900]
        assert "_status_for_plate_hole_source_refusal(refused.code)" in body
        assert "except PlateHoleSourceRouteRefused as refused" in body

    def test_the_route_writes_only_through_the_repository_abstraction(self):
        source = (REPO / "app" / "production_plate_hole_source.py").read_text(encoding="utf-8")
        for forbidden in (".insert(", ".table(", ".update(", ".upsert(", ".delete(",
                          "app.supabase_client"):
            assert forbidden not in source, forbidden
        assert "record_plate_hole_source_evidence" in source     # the only write path

    def test_no_pl028_observation_is_populated_automatically(self):
        source = (REPO / "app" / "production_plate_hole_source.py").read_text(encoding="utf-8")
        assert "PL028" not in source and "PL028_HOLE_DETAIL" not in source
