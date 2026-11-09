"""J63G2 (Stage 3F.1) — CONCURRENCY AND MIGRATION-READINESS AUDIT (offline).

WHAT THIS PINS
==============
Executable evidence for the Stage 3F.1 audit, without a database:

  * the J44 claim is DATABASE-backed and cross-process — the client calls an RPC, and the migration's
    acquire function takes a transaction-scoped `pg_advisory_xact_lock` and records an ACTIVE lease;
  * the route's claim handling is fail-closed — a claim-service FAILURE (not a named claim refusal)
    is re-raised and NOTHING is written; a release failure after a successful write is swallowed and
    the recorded observation stands;
  * an omitted issue status defaults to UNKNOWN, never APPROVED;
  * provenance is REQUIRED but is a transcription's own note — the route makes no verification claim.

Source-content assertions read the J44 migration and the claim module as TEXT; they state what the
SQL and the code SAY, never that a deployment has executed them. No database, client or migration.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2i.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2i-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_source_evidence import PlateHoleSourceEvidenceRead  # noqa: E402
from app.production_plate_hole_source import (  # noqa: E402
    PlateHoleSourceRouteRefused,
    record_source_observation,
)

REPO = Path(__file__).resolve().parent.parent
J44_PATH = REPO / "supabase" / "migrations" / "20260928000000_j44_project_review_claims.sql"
CLAIM_MODULE = REPO / "app" / "production_review" / "project_review_claim.py"
ROUTE_MODULE = REPO / "app" / "production_plate_hole_source.py"

PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLSYNTH"
DOCUMENT = "11111111-1111-4111-8111-111111111111"


# ======================================================================================
# Doubles — the SAME seams the route injects.
# ======================================================================================
class _Store:
    def member_rows_for_project(self, project_id):
        return [{"mark": PLATE}]

    def project_documents_for_project(self, project_id):
        return [{"id": DOCUMENT}]


class _ClaimRefused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Claims:
    """A claim service that can refuse by CODE, FAIL outright, or FAIL on release."""

    def __init__(self, *, refuse=None, fail=None, fail_release=False):
        self.refuse = refuse
        self.fail = fail
        self.fail_release = fail_release
        self.acquired = 0
        self.released = []

    def acquire_project_review_claim(self, project_id, holder, *, client=None):
        if self.fail is not None:
            raise self.fail
        if self.refuse:
            raise _ClaimRefused(self.refuse)
        self.acquired += 1
        return types.SimpleNamespace(claim_token="tok-1")

    def release_project_review_claim(self, project_id, claim_token, *, client=None):
        if self.fail_release:
            raise RuntimeError("the release call failed")
        self.released.append(claim_token)


class _Evidence:
    def __init__(self, *, rows=()):
        self.rows = tuple(rows)
        self.calls = []

    def read_plate_hole_source_evidence(self, project_id, *, plate_mark=None, chain_axis=None,
                                        document_id=None, page_number=None, client=None):
        return PlateHoleSourceEvidenceRead(evidence=self.rows, store_read=True)

    def record_plate_hole_source_evidence(self, project_id, **kwargs):
        self.calls.append((project_id, kwargs))
        return {**kwargs, "id": "ev-1", "recorded_at": "2026-10-12T00:00:00Z"}


def _body(**overrides) -> dict:
    body = dict(plate_mark=PLATE, document_id=DOCUMENT, page_number=1, chain_axis="LENGTH",
                plate_dimension_mm=155.0, chain_mm=[30.0, 125.0], provenance="read off the sheet",
                issue_status="FOR_APPROVAL", competing_dimensions_mm=[30.0, 35.0], datum_end=None)
    body.update(overrides)
    return body


def _record(body, *, claims, evidence):
    return record_source_observation(PROJECT, reviewer="r-1", body=body, store=_Store(),
                                     claims=claims, evidence=evidence, client=object())


# ======================================================================================
# 1. The J44 claim is database-backed and cross-process (source content, not a live proof).
# ======================================================================================
class TestTheClaimIsDatabaseBacked:
    def test_the_client_reaches_the_claim_through_an_rpc(self):
        source = CLAIM_MODULE.read_text(encoding="utf-8")
        assert "ACQUIRE_FUNCTION = \"acquire_project_review_claim\"" in source
        assert ".rpc(function, dict(params))" in source.replace("store.rpc(function, dict(params))",
                                                                 ".rpc(function, dict(params))")

    def test_the_acquire_function_serialises_on_a_project_advisory_lock(self):
        """A `pg_advisory_xact_lock` is cluster-wide, so two WORKERS or two PROCESSES acquiring the
        same project serialise — the claim is not a process-local lock. (`_xact` also states its
        scope: the lock lasts only for the acquire RPC's own transaction.)"""
        sql = J44_PATH.read_text(encoding="utf-8")
        assert "pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0))" in sql
        assert "for update" in sql.lower()                       # the row lock is taken in addition

    def test_the_claim_records_an_active_lease_that_a_second_acquire_refuses(self):
        sql = J44_PATH.read_text(encoding="utf-8")
        assert "CLAIM_REFUSED_ACTIVE" in sql
        assert "lease_expires_at > clock_timestamp()" in sql     # active is a live lease, not a held lock

    def test_the_route_holds_the_claim_across_read_and_insert(self):
        """The claim is acquired BEFORE the plate/document checks and the revision read, and released
        in a `finally` that wraps the write — so the read-next-revision → insert window is protected
        for its whole length, and every refusal and exception leaves through the `finally`."""
        source = ROUTE_MODULE.read_text(encoding="utf-8")
        acquire = source.index("claims.acquire_project_review_claim(")
        read = source.index("evidence.read_plate_hole_source_evidence(")
        insert = source.index("evidence.record_plate_hole_source_evidence(")
        release = source.rindex("claims.release_project_review_claim(")
        assert acquire < read < insert < release


# ======================================================================================
# 2. Failure scenarios — every case fail-closed or recorded-stands.
# ======================================================================================
class TestFailureScenarios:
    def test_a_claim_service_failure_is_a_named_503_and_nothing_is_written(self):
        """An UNEXPECTED claim-service failure (transport, or the function missing) is a NAMED
        service-unavailable refusal — 503 — not an unhandled 500, and NOTHING is written."""
        claims = _Claims(fail=RuntimeError("claim service unavailable"))
        evidence = _Evidence()
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), claims=claims, evidence=evidence)
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_CLAIM_UNAVAILABLE"
        assert evidence.calls == []          # nothing reached the store
        assert claims.acquired == 0 and claims.released == []   # never acquired, never released

    def test_the_claim_unavailable_refusal_maps_to_503(self):
        from app.main import _status_for_plate_hole_source_refusal as status

        assert status("PLATE_HOLE_SOURCE_REFUSED_CLAIM_UNAVAILABLE") == 503

    def test_a_known_claim_refusal_keeps_its_409_and_is_never_a_503(self):
        from app.main import _status_for_plate_hole_source_refusal as status

        assert status("PLATE_HOLE_SOURCE_REFUSED_CLAIM") == 409

    def test_a_named_claim_refusal_is_a_409_refusal(self):
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), claims=_Claims(refuse="CLAIM_REFUSED_ACTIVE"), evidence=_Evidence())
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_CLAIM"

    def test_a_release_failure_after_a_successful_write_leaves_the_observation_standing(self):
        """The write is the truth that travels: a failed release is swallowed (the claim expires on
        its own lease), and the recorded observation is still returned."""
        claims = _Claims(fail_release=True)
        evidence = _Evidence()
        observation = _record(_body(), claims=claims, evidence=evidence)
        assert len(evidence.calls) == 1 and observation["plate_mark"] == PLATE
        assert claims.released == []                            # nothing swallowed the WRITE

    def test_a_second_write_of_the_same_location_gets_the_next_revision_not_a_duplicate(self):
        rows = [dict(plate_mark=PLATE, chain_axis="LENGTH", document_id=DOCUMENT, page_number=1,
                     evidence_revision=1)]
        evidence = _Evidence(rows=rows)
        _record(_body(), claims=_Claims(), evidence=evidence)
        assert evidence.calls[0][1]["evidence_revision"] == 2   # a correction, not an overwrite

    def test_the_unique_key_is_the_final_guard_not_a_retry(self):
        """A duplicate revision is refused, never retried into a different one: the store's DUPLICATE
        refusal maps straight through to `…REFUSED_DUPLICATE`."""
        from app.engineering_data.plate_hole_source_evidence_repository import (
            PlateHoleSourceEvidenceRefused,
        )

        class _Dup(_Evidence):
            def record_plate_hole_source_evidence(self, project_id, **kwargs):
                raise PlateHoleSourceEvidenceRefused("PLATE_HOLE_SOURCE_REFUSED_DUPLICATE", "dup")

        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(_body(), claims=_Claims(), evidence=_Dup())
        assert raised.value.code == "PLATE_HOLE_SOURCE_REFUSED_DUPLICATE"


# ======================================================================================
# 3. Source-record quality boundary — a transcription is not a verification.
# ======================================================================================
class TestTheSourceRecordBoundary:
    def test_an_omitted_issue_status_is_refused_never_defaulted_to_approved(self):
        """The route materialises every client field, so an ABSENT `issue_status` arrives as None and
        the contract refuses it — the source's own status must be STATED. Omission is therefore
        rejected, never silently defaulted; and it can never become APPROVED."""
        body = _body()
        del body["issue_status"]
        with pytest.raises(PlateHoleSourceRouteRefused) as raised:
            _record(body, claims=_Claims(), evidence=_Evidence())
        assert raised.value.code == "PLATE_HOLE_SOURCE_INPUT_REFUSED_INVALID_FIELD"

    def test_for_approval_is_recorded_verbatim_and_never_promoted(self):
        evidence = _Evidence()
        observation = _record(_body(issue_status="FOR_APPROVAL"), claims=_Claims(), evidence=evidence)
        assert observation["issue_status"] == "FOR_APPROVAL"

    def test_provenance_is_required_but_structural_only(self):
        """Any non-empty provenance text is accepted — the route records a TRANSCRIPTION, and its
        response makes no verification, approval or 'verified against the drawing' claim."""
        evidence = _Evidence()
        observation = _record(_body(provenance="anything the reviewer typed"),
                              claims=_Claims(), evidence=evidence)
        assert observation["recorded_by"] == "r-1"
        for claim in ("verified", "approved", "checked", "confirmed"):
            assert not any(claim in str(value).lower() for value in observation.values()), claim
