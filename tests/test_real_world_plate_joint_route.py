"""J63J1 — RECORDING A PLATE JOINT: the repository and the production route, offline.

WHAT THIS PROVES
================
The persistence slice of the plate-joint decision: `record_plate_joint_decision` stores ONE row
and lets the database have the last word, `plate_joint_decisions_for_project` reads the project's
own rows (and reports an UNAPPLIED store as having none), and the route
`POST /production/review/{project_id}/plate-joints` composes the SAME authorities every other
production decision route composes — credential, authorization, claim, expected revision, project
membership, document ownership — and takes the reviewer, the revision and the timestamp from the
SERVER.

WHAT IS A DOUBLE, AND WHAT IS NOT. The database client, the project store and the review claim
are DOUBLES; every rule under test is the real code. No test here makes a network call, opens a
database or calls a model.

THE SAFETY PROPERTY STANDS. A recorded joint places nothing, draws nothing and names no
coordinate or surface, and no assertion below builds geometry from a decision.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://plate-joint-route.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "plate-joint-route-placeholder-not-a-credential")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import production_plate_joints as route  # noqa: E402
from app.engineering_data import plate_joint_decision_repository as repo  # noqa: E402
from app.engineering_data.plate_joint_decision_repository import (  # noqa: E402
    PlateJointRefused,
    plate_joint_decisions_for_project,
    read_plate_joint_decisions,
    record_plate_joint_decision,
)

PROJECT_ID = "0d05e86d-0000-4000-8000-000000000001"
PLATE = "PL008"
CARRIER = "008"
DOCUMENT = "doc-a"
FACE = "welded across the beam's end, fillet all round"
DATUM = "measured from the beam's near end"


# ======================================================================================
# Doubles.
# ======================================================================================
class _Store:
    """The project store: its member rows and its own documents, and nothing else."""

    def __init__(self, *, marks=(CARRIER, PLATE), document_ids=(DOCUMENT,)):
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
            raise PlateJointRefused(self.refuse, "the database said no")
        self.calls.append((project_id, kwargs))
        return {
            "plate_mark": kwargs["plate_mark"], "carrier_mark": kwargs["carrier_mark"],
            "decision_kind": kwargs["decision_kind"],
            "joint_face_statement": kwargs.get("joint_face_statement"),
            "datum_statement": kwargs.get("datum_statement"),
            "datum_offset_mm": kwargs.get("datum_offset_mm"),
            "reviewer": kwargs["reviewer"], "review_revision": kwargs["review_revision"],
            "recorded_at": "2026-10-11T00:00:00Z",
        }


class _FakeClient:
    """The database client the repository calls: a chainable stub that records the insert."""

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


def _valid_body(**overrides):
    body = {
        "expected_revision": 0, "plate_mark": PLATE, "carrier_mark": CARRIER,
        "decision_kind": "RESOLVED_HUMAN", "rationale": "read off sheet 008 VIEW A-A",
        "joint_face_statement": FACE, "datum_statement": DATUM,
    }
    body.update(overrides)
    return body


def _record(body, *, store=None, claims=None, decisions=None, head=0):
    return route.record_plate_joint(
        PROJECT_ID, reviewer="reviewer-1", body=body, store=store or _Store(),
        claims=claims or _Claims(), decisions=decisions or _Decisions(),
        head_revision=head, client=object(),
    )


# ======================================================================================
# 1. Recording a valid decision — human and document-backed.
# ======================================================================================
class TestRecordingAValidDecision:
    def test_a_human_decision_is_recorded_with_the_reviewers_own_words(self):
        decisions = _Decisions()
        row = _record(_valid_body(), decisions=decisions)
        _, kwargs = decisions.calls[0]
        assert kwargs["joint_face_statement"] == FACE and kwargs["datum_statement"] == DATUM
        assert row["decision_kind"] == "RESOLVED_HUMAN"

    def test_a_document_decision_carries_its_evidence(self):
        decisions = _Decisions()
        _record(_valid_body(decision_kind="RESOLVED_DOCUMENT", evidence_document_id=DOCUMENT,
                            evidence_page=8), decisions=decisions)
        _, kwargs = decisions.calls[0]
        assert (kwargs["evidence_document_id"], kwargs["evidence_page"]) == (DOCUMENT, 8)

    def test_an_unresolved_decision_records_the_condition_and_names_nothing(self):
        decisions = _Decisions()
        row = _record(_valid_body(decision_kind="UNRESOLVED", rationale="sheet states no joint",
                                  joint_face_statement=None, datum_statement=None),
                      decisions=decisions)
        assert row["joint_face_statement"] is None and row["decision_kind"] == "UNRESOLVED"

    def test_a_rejected_decision_records_the_refusal(self):
        row = _record(_valid_body(decision_kind="REJECTED", rationale="printed joint unusable",
                                  joint_face_statement=None, datum_statement=None))
        assert row["decision_kind"] == "REJECTED"


# ======================================================================================
# 2. The refusals, by code.
# ======================================================================================
class TestTheRefusals:
    def _refuse(self, body, **kwargs):
        with pytest.raises(route.PlateJointRouteRefused) as raised:
            _record(body, **kwargs)
        return raised.value.code

    def test_missing_or_invalid_document_evidence_is_refused(self):
        assert self._refuse(_valid_body(decision_kind="RESOLVED_DOCUMENT")) == \
            route.INPUT_REFUSED_INVALID_FIELD                       # no document at all
        assert self._refuse(_valid_body(decision_kind="RESOLVED_DOCUMENT",
                                        evidence_document_id=DOCUMENT, evidence_page=0)) == \
            route.INPUT_REFUSED_INVALID_FIELD                       # a page must be positive

    def test_a_document_of_another_project_is_refused(self):
        assert self._refuse(_valid_body(decision_kind="RESOLVED_DOCUMENT",
                                        evidence_document_id="doc-other", evidence_page=1)) == \
            route.REFUSED_DOCUMENT_NOT_OWNED

    @pytest.mark.parametrize("offset", [float("nan"), float("inf"), -5.0, "5"])
    def test_an_invalid_offset_is_refused(self, offset):
        assert self._refuse(_valid_body(datum_offset_mm=offset)) == route.INPUT_REFUSED_INVALID_FIELD

    def test_a_non_project_plate_or_carrier_is_refused(self):
        assert self._refuse(_valid_body(plate_mark="PL999")) == route.REFUSED_MEMBER_UNKNOWN
        assert self._refuse(_valid_body(carrier_mark="999")) == route.REFUSED_MEMBER_UNKNOWN

    def test_an_empty_rationale_is_refused(self):
        assert self._refuse(_valid_body(rationale="   ")) == route.INPUT_REFUSED_INVALID_FIELD

    def test_an_unresolved_decision_may_not_carry_a_joint(self):
        assert self._refuse(_valid_body(decision_kind="UNRESOLVED")) == \
            route.INPUT_REFUSED_INVALID_FIELD

    def test_a_refused_claim_is_reported_as_a_claim_refusal(self):
        assert self._refuse(_valid_body(), claims=_Claims(refuse="CLAIM_REFUSED_HELD")) == \
            route.REFUSED_CLAIM

    def test_a_stale_expected_revision_is_refused(self):
        assert self._refuse(_valid_body(expected_revision=0), head=3) == \
            route.REFUSED_STALE_REVISION

    def test_a_duplicate_is_reported_as_a_duplicate(self):
        assert self._refuse(_valid_body(),
                            decisions=_Decisions(refuse="PLATE_JOINT_REFUSED_DUPLICATE")) == \
            route.REFUSED_DUPLICATE

    def test_the_claim_is_released_even_when_the_write_is_refused(self):
        claims = _Claims()
        with pytest.raises(route.PlateJointRouteRefused):
            _record(_valid_body(plate_mark="PL999"), claims=claims)
        assert claims.released == ["tok-1"]


# ======================================================================================
# 3. The body, and what the SERVER owns.
# ======================================================================================
class TestTheBodyBoundary:
    @pytest.mark.parametrize("field", ["project_id", "reviewer", "recorded_at", "review_revision"])
    def test_a_body_naming_a_server_owned_field_is_refused(self, field):
        with pytest.raises(route.PlateJointRouteRefused) as raised:
            _record(_valid_body(**{field: "x"}))
        assert raised.value.code == route.INPUT_REFUSED_SERVER_OWNED_FIELD

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(route.PlateJointRouteRefused) as raised:
            _record(_valid_body(weld_length_mm=6))
        assert raised.value.code == route.INPUT_REFUSED_UNKNOWN_FIELD

    def test_a_missing_required_field_is_refused(self):
        body = _valid_body()
        del body["carrier_mark"]
        with pytest.raises(route.PlateJointRouteRefused) as raised:
            _record(body)
        assert raised.value.code == route.INPUT_REFUSED_MISSING_FIELD

    def test_a_non_object_body_is_refused(self):
        with pytest.raises(route.PlateJointRouteRefused) as raised:
            _record(["not", "an", "object"])
        assert raised.value.code == route.INPUT_REFUSED_NOT_A_MAPPING

    def test_the_audit_fields_come_from_the_server_never_the_body(self):
        decisions = _Decisions()
        row = _record(_valid_body(), decisions=decisions, head=0)
        _, kwargs = decisions.calls[0]
        assert kwargs["reviewer"] == "reviewer-1"        # the authenticated identity
        assert kwargs["review_revision"] == 0            # the head, not a client value
        assert row["recorded_at"] == "2026-10-11T00:00:00Z"   # the table's own clock


# ======================================================================================
# 4. The repository — one insert, and the database's own refusals.
# ======================================================================================
class TestTheRepository:
    def test_the_insert_carries_the_decision_fields(self):
        client = _FakeClient()
        row = record_plate_joint_decision(
            PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
            decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0, reviewer="r-1",
            joint_face_statement=FACE, datum_statement=DATUM, client=client)
        assert client.inserted["plate_mark"] == PLATE
        assert client.inserted["joint_face_statement"] == FACE
        assert row["plate_mark"] == PLATE

    def test_an_invalid_record_is_refused_before_any_insert(self):
        client = _FakeClient()
        with pytest.raises(ValueError):
            record_plate_joint_decision(
                PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
                decision_kind="RESOLVED_HUMAN", rationale="", review_revision=0, reviewer="r-1",
                joint_face_statement=FACE, datum_statement=DATUM, client=client)
        assert client.inserted is None                     # nothing reached the database

    def test_a_duplicate_refusal_is_named(self):
        with pytest.raises(PlateJointRefused) as raised:
            record_plate_joint_decision(
                PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
                decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0, reviewer="r-1",
                joint_face_statement=FACE, datum_statement=DATUM,
                client=_FakeClient(error=_DbError(code="23505", message="duplicate key")))
        assert raised.value.code == "PLATE_JOINT_REFUSED_DUPLICATE"

    def test_an_unknown_document_fk_is_named(self):
        with pytest.raises(PlateJointRefused) as raised:
            record_plate_joint_decision(
                PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
                decision_kind="RESOLVED_DOCUMENT", rationale="why", review_revision=0, reviewer="r-1",
                joint_face_statement=FACE, datum_statement=DATUM,
                evidence_document_id="doc-x", evidence_page=1,
                client=_FakeClient(error=_DbError(code="23503",
                                                  message="violates foreign key on project_documents")))
        assert raised.value.code == "PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT"

    def test_an_append_only_trigger_refusal_is_named(self):
        with pytest.raises(PlateJointRefused) as raised:
            record_plate_joint_decision(
                PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
                decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0, reviewer="r-1",
                joint_face_statement=FACE, datum_statement=DATUM,
                client=_FakeClient(error=_DbError(
                    code="P0001", message="PLATE_JOINT_REFUSED_APPEND_ONLY: UPDATE on ...")))
        assert raised.value.code == "PLATE_JOINT_REFUSED_APPEND_ONLY"

    def test_an_unapplied_store_reads_as_no_decisions(self):
        client = _FakeClient(error=_DbError(code="PGRST205",
                                            message="table not in the schema cache"))
        assert plate_joint_decisions_for_project(PROJECT_ID, client=client) == ()

    def test_a_genuine_read_failure_is_not_reported_as_an_empty_store(self):
        client = _FakeClient(error=_DbError(code="500", message="boom"))
        with pytest.raises(_DbError):
            plate_joint_decisions_for_project(PROJECT_ID, client=client)


# ======================================================================================
# 4b. AN UNAPPLIED STORE IS A STATE, NOT A CRASH.
#
# With the plate-joint migration unauthorised, the table is not in the deployment at all. That is
# the SAME condition the read reports as UNAVAILABLE, and a WRITE must name it too — answered
# with 503, never an unhandled 500 carrying the database's own exception text, and never confused
# with an empty decision history.
# ======================================================================================
class TestTheUnavailableStoreIsNamedNotRaised:
    def _absent(self):
        return _DbError(code="PGRST205",
                        message="Could not find the table 'public.plate_joint_decisions' in the "
                                "schema cache")

    def test_the_insert_maps_an_absent_store_to_the_named_refusal(self):
        with pytest.raises(PlateJointRefused) as raised:
            record_plate_joint_decision(
                PROJECT_ID, plate_mark=PLATE, carrier_mark=CARRIER,
                decision_kind="RESOLVED_HUMAN", rationale="why", review_revision=0, reviewer="r-1",
                joint_face_statement=FACE, datum_statement=DATUM,
                client=_FakeClient(error=self._absent()))
        assert raised.value.code == "PLATE_JOINT_REFUSED_STORE_UNAVAILABLE"
        assert "schema cache" not in raised.value.detail      # the database's text is not carried out

    def test_the_route_answers_that_refusal_with_503(self):
        from app.main import _status_for_plate_joint_refusal

        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_STORE_UNAVAILABLE") == 503

    def test_the_other_refusal_codes_keep_their_statuses(self):
        from app.main import _status_for_plate_joint_refusal

        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_MEMBER_UNKNOWN") == 404
        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_DOCUMENT_NOT_OWNED") == 404
        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_STALE_REVISION") == 409
        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_DUPLICATE") == 409
        assert _status_for_plate_joint_refusal("PLATE_JOINT_REFUSED_CLAIM") == 409
        assert _status_for_plate_joint_refusal("PLATE_JOINT_INPUT_REFUSED_INVALID_FIELD") == 422

    def test_an_empty_history_is_not_the_unavailable_store(self):
        empty = plate_joint_decisions_for_project(PROJECT_ID, client=_FakeClient(data=[]))
        assert empty == ()                                    # the store ANSWERED, with no rows
        unavailable = read_plate_joint_decisions(PROJECT_ID, client=_FakeClient(error=self._absent()))
        assert unavailable.store_read is False and unavailable.decisions == ()

    def test_the_route_maps_its_refusals_through_the_status_map(self):
        """The handler answers a caught refusal with its code's own status — the one place a
        store-unavailable refusal becomes a 503 instead of an unhandled 500."""
        source = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text()
        start = source.index("def production_plate_joint_decision")
        body = source[start:start + 900]
        assert "_status_for_plate_joint_refusal(refused.code)" in body
        assert "except PlateJointRouteRefused as refused" in body


# ======================================================================================
# 5. The route surface — the existing credential, and POST only.
# ======================================================================================
class TestTheRouteSurface:
    def test_the_route_is_registered_post_only(self):
        from app.main import app

        methods = [tuple(sorted(r.methods)) for r in app.routes
                   if getattr(r, "path", None) == route.ROUTE_PATH]
        assert methods == [("POST",)], methods

    def test_the_route_requires_the_existing_credential(self):
        from app.main import app

        response = TestClient(app).post(
            f"/production/review/{PROJECT_ID}/plate-joints", json=_valid_body())
        assert response.status_code == 401

    def test_the_route_names_none_of_the_forbidden_vocabulary(self):
        j20_words = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        j29_words = ("member", "placement", "identity")
        lowered = route.ROUTE_PATH.lower()
        assert not [word for word in j20_words + j29_words if word in lowered]

    def test_the_route_authorizes_before_it_records(self):
        """`main.py`'s handler authorizes first, then composes — it names no writer of its own."""
        from pathlib import Path

        source = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text()
        start = source.index("def production_plate_joint_decision")
        body = source[start:start + 900]
        assert body.index("_authorized_project") < body.index("record_plate_joint")
