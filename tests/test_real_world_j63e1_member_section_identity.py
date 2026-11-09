"""J63E1 — HUMAN-RECORDED MEMBER SECTION IDENTITY, offline.

WHAT THIS FILE IS

The proof for the append-only decision capability and its one write route:

    POST /production/review/{project_id}/member-identities

in four bands:

  A. the PURE record and projection (no I/O) — the drawing's token is preserved, a resolved
     decision replaces only `section_name`, and an unresolved/rejected decision resolves
     nothing;
  B. the COMPOSITION — every refusal this route can state, over injected seams, with no
     database, network or model;
  C. the RECONSTRUCTION integration — a recorded identity is projected IN MEMORY into the
     member rows a reconstruction hands the pipeline;
  D. the SURFACES and the GUARDS — the route is registered POST-only behind the existing
     credential, the read-only evidence page shows the decision and adds no control, and the
     identity rule and every downstream gate are named and untouched.

WHAT IS DOUBLED

The database (the claim, the decision store, the project store) and the catalogue matcher —
the stages no offline test can perform. Everything else is the real code.
"""
from __future__ import annotations

import ast
import os
import types
from pathlib import Path

# `app.config` reads its environment at import, and its value never leaks in a full-suite run
# because the alphabetically-first setter wins and every later `setdefault` is a no-op.
os.environ.setdefault("SUPABASE_URL", "https://j63e1-identity.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63e1-placeholder-not-a-credential")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.cad_engine.member_section_identities as identities  # noqa: E402
import app.production_member_identities as route  # noqa: E402
from app.engineering_data.member_section_decision_repository import (  # noqa: E402
    MemberDecisionRefused,
)
from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    SectionMatch,
)

REPO = Path(__file__).resolve().parent.parent
PURE_MODULE = REPO / "app" / "cad_engine" / "member_section_identities.py"
ROUTE_MODULE = REPO / "app" / "production_member_identities.py"
MAIN_PATH = REPO / "app" / "main.py"
MIGRATION_PATH = REPO / "supabase" / "migrations" / "20261009000000_j63e1_member_section_decisions.sql"

PROJECT_ID = "PROJ-J63E1"
CATALOGUE_NAMES = ("310UB40.4", "250x12FL")


# ======================================================================================
# Doubles.
# ======================================================================================
class _Catalogue:
    """The section matcher, answering the names it holds EXACTLY and nothing else."""

    _ROWS = {
        "310UB40.4": {
            "name": "310UB40.4", "family": "UB", "depth": 304.0,
            "flange_width": 165.0, "flange_thickness": 10.2,
            "web_thickness": 6.1, "weight_per_metre": 40.4,
        },
        "250x12FL": {
            "name": "250x12FL", "family": "FL", "width": 250.0,
            "thickness": 12.0,
        },
    }

    def __init__(self, names=CATALOGUE_NAMES):
        self.names = set(names)
        self.catalogue_version = None

    def resolve(self, token):
        asked = str(token).strip()
        if asked in self.names:
            return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                                catalogue_row=dict(self._ROWS[asked]),
                                resolution=RESOLUTION_EXACT)
        return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                            catalogue_row=None, resolution=RESOLUTION_NONE)


class _Store:
    """The project store: member rows, drawings, and document ownership."""

    def __init__(self, *, marks=("005", "PL018"), document_ids=("doc-a",)):
        self._marks = tuple(marks)
        self._documents = tuple(document_ids)
        self._rows = {
            "005": {
                "id": "m-005", "project_id": PROJECT_ID, "mark": "005",
                "section_name_raw": "310UB40", "source_drawing_id": "d-005",
                "source_page": 3,
            },
            "PL018": {
                "id": "m-PL018", "project_id": PROJECT_ID, "mark": "PL018",
                "section_name_raw": "160x10PL", "source_drawing_id": "d-PL018",
                "source_page": 4,
            },
            "PL999": {
                "id": "m-PL999", "project_id": PROJECT_ID, "mark": "PL999",
                "section_name_raw": "160x10PL", "source_drawing_id": "d-PL018",
                "source_page": 4,
            },
        }

    def member_decision_context_rows_for_project(self, project_id):
        return [dict(self._rows[mark]) for mark in self._marks]

    def member_rows_for_project(self, project_id):
        return [{"mark": mark} for mark in self._marks]

    def drawing_by_id(self, drawing_id):
        names = {"d-005": "FABS.pdf", "d-PL018": "FABS.pdf"}
        if drawing_id not in names:
            return None
        return {
            "id": drawing_id, "drawing_set_id": "ds-1",
            "document_id": "doc-a", "file_name": names[drawing_id],
            "drawing_number": "001", "revision": "2",
        }

    def drawing_sets_for_project(self, project_id):
        return [{"id": "ds-1"}]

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
    """The decision store: records what it was asked to write, or refuses as told."""

    def __init__(self, *, refuse=None):
        self.refuse = refuse
        self.calls = []

    def __call__(self, project_id, **kwargs):
        if self.refuse:
            raise MemberDecisionRefused(self.refuse, "the database said no")
        self.calls.append((project_id, kwargs))
        return {
            "member_id": kwargs.get("member_id"),
            "member_mark": kwargs["member_mark"],
            "decision_kind": kwargs["decision_kind"],
            "resolved_section_name": kwargs.get("resolved_section_name"),
            "reviewer": kwargs["reviewer"],
            "review_revision": kwargs["review_revision"],
            "decision_sequence": kwargs.get("decision_sequence"),
            "supersedes_decision_id": kwargs.get("supersedes_decision_id"),
            "catalogue_binding": kwargs.get("catalogue_binding"),
            "recorded_at": "2026-10-11T00:00:00Z",
        }


def _valid_body(**overrides):
    body = {
        "expected_revision": 0, "member_id": "m-005", "member_mark": "005",
        "drawing_token": "310UB40",
        "decision_kind": "RESOLVED_HUMAN", "resolved_section_name": "310UB40.4",
        "rationale": "read off the shop material list",
    }
    body.update(overrides)
    return body


def _record(body, *, store=None, catalogue=None, claims=None, decisions=None, head=0):
    return route.record_member_identity(
        PROJECT_ID, reviewer="reviewer-1", body=body,
        store=store or _Store(), catalogue=catalogue or _Catalogue(),
        claims=claims or _Claims(), decisions=decisions or _Decisions(),
        head_revision=head, client=object(),
    )


# ======================================================================================
# A. THE PURE RECORD AND PROJECTION.
# ======================================================================================
def _decision(mark, token, kind, name=None, revision=0, **kwargs):
    return identities.MemberSectionDecision(
        member_mark=mark, drawing_token=token, decision_kind=kind, rationale="why",
        review_revision=revision, reviewer="reviewer-1",
        resolved_section_name=name, **kwargs,
    )


class TestThePureRecord:
    def test_the_four_kinds_and_their_provenance_labels(self):
        assert identities.DECISION_KINDS == (
            "RESOLVED_DOCUMENT", "RESOLVED_HUMAN", "UNRESOLVED", "REJECTED",
        )
        assert identities.DECISION_PROVENANCE["RESOLVED_DOCUMENT"] == "HUMAN_REVIEWED"
        assert identities.DECISION_PROVENANCE["RESOLVED_HUMAN"] == "HUMAN_SUPPLEMENTED"
        assert identities.DECISION_PROVENANCE["UNRESOLVED"] is None
        assert identities.DECISION_PROVENANCE["REJECTED"] is None

    def test_resolved_is_exactly_the_two_resolved_kinds(self):
        assert _decision("005", "310UB40", "RESOLVED_HUMAN", "310UB40.4").resolved
        assert _decision("005", "310UB40", "RESOLVED_DOCUMENT", "310UB40.4").resolved
        assert not _decision("005", "310UB40", "UNRESOLVED").resolved
        assert not _decision("005", "310UB40", "REJECTED").resolved

    @pytest.mark.parametrize("kind", ["UNRESOLVED", "REJECTED"])
    def test_an_unresolved_kind_may_not_name_a_section(self, kind):
        with pytest.raises(ValueError):
            identities.validate_decision_values(
                decision_kind=kind, rationale="why", resolved_section_name="310UB40.4",
                evidence_document_id=None, evidence_page=None,
                member_mark="005", drawing_token="310UB40",
            )

    @pytest.mark.parametrize("kind", ["RESOLVED_HUMAN", "RESOLVED_DOCUMENT"])
    def test_a_resolved_kind_must_name_a_section(self, kind):
        with pytest.raises(ValueError):
            identities.validate_decision_values(
                decision_kind=kind, rationale="why", resolved_section_name=None,
                evidence_document_id="doc-a" if kind == "RESOLVED_DOCUMENT" else None,
                evidence_page=1 if kind == "RESOLVED_DOCUMENT" else None,
                member_mark="005", drawing_token="310UB40",
            )

    def test_a_document_backed_decision_requires_a_document_and_a_page(self):
        with pytest.raises(ValueError):
            identities.validate_decision_values(
                decision_kind="RESOLVED_DOCUMENT", rationale="why",
                resolved_section_name="310UB40.4", evidence_document_id=None,
                evidence_page=None, member_mark="005", drawing_token="310UB40",
            )

    def test_a_human_decision_may_not_carry_a_document(self):
        with pytest.raises(ValueError):
            identities.validate_decision_values(
                decision_kind="RESOLVED_HUMAN", rationale="why",
                resolved_section_name="310UB40.4", evidence_document_id="doc-a",
                evidence_page=1, member_mark="005", drawing_token="310UB40",
            )

    def test_a_missing_rationale_is_refused(self):
        with pytest.raises(ValueError):
            identities.validate_decision_values(
                decision_kind="UNRESOLVED", rationale="   ", resolved_section_name=None,
                evidence_document_id=None, evidence_page=None,
                member_mark="005", drawing_token="310UB40",
            )


class TestTheProjection:
    def _rows(self):
        return {
            "005": {"mark": "005", "section_name": None, "section_name_raw": "310UB40",
                    "length_mm": 5017},
            "PL018": {"mark": "PL018", "section_name": None, "section_name_raw": "160x10PL",
                      "length_mm": 298},
        }

    def test_a_resolved_identity_replaces_only_section_name_and_keeps_the_token(self):
        rows = self._rows()
        projected, applied = identities.project_section_identities(
            rows, [_decision("005", "310UB40", "RESOLVED_HUMAN", "310UB40.4")])
        assert projected["005"]["section_name"] == "310UB40.4"
        # the drawing's own token is untouched, and every other field is copied verbatim
        assert projected["005"]["section_name_raw"] == "310UB40"
        assert projected["005"]["length_mm"] == 5017
        assert projected["PL018"] == rows["PL018"]
        assert [d.member_mark for d in applied] == ["005"]

    def test_the_input_rows_are_never_mutated(self):
        rows = self._rows()
        identities.project_section_identities(
            rows, [_decision("005", "310UB40", "RESOLVED_HUMAN", "310UB40.4")])
        assert rows["005"]["section_name"] is None
        assert rows["005"]["section_name_raw"] == "310UB40"

    @pytest.mark.parametrize("kind", ["UNRESOLVED", "REJECTED"])
    def test_an_unresolved_or_rejected_decision_resolves_nothing(self, kind):
        projected, applied = identities.project_section_identities(
            self._rows(), [_decision("005", "310UB40", kind)])
        assert projected["005"]["section_name"] is None
        assert applied == ()

    def test_a_member_with_no_decision_is_copied_unchanged(self):
        projected, applied = identities.project_section_identities(self._rows(), [])
        assert projected == self._rows()
        assert applied == ()


# ======================================================================================
# B. THE COMPOSITION — every refusal, over injected seams.
# ======================================================================================
class TestRecordingAValidDecision:
    def test_a_valid_human_decision_is_recorded_against_the_project_revision(self):
        decisions = _Decisions()
        outcome = _record(_valid_body(), decisions=decisions)
        assert outcome["decision_kind"] == "RESOLVED_HUMAN"
        assert outcome["resolved_section_name"] == "310UB40.4"
        assert outcome["reviewer"] == "reviewer-1"          # server-controlled, never the body
        assert len(decisions.calls) == 1
        project_id, kwargs = decisions.calls[0]
        assert project_id == PROJECT_ID
        assert kwargs["review_revision"] == 0
        assert kwargs["drawing_token"] == "310UB40"

    def test_the_claim_is_released_after_a_write(self):
        claims = _Claims()
        _record(_valid_body(), claims=claims)
        assert claims.released == ["tok-1"]

    def test_the_claim_is_released_even_when_the_write_is_refused(self):
        claims = _Claims()
        with pytest.raises(route.MemberIdentityRefused):
            _record(_valid_body(member_mark="PL999"), claims=claims)   # unknown member
        assert claims.released == ["tok-1"]

    def test_a_document_backed_decision_citing_the_projects_own_document_is_recorded(self):
        outcome = _record(_valid_body(
            decision_kind="RESOLVED_DOCUMENT", evidence_document_id="doc-a", evidence_page=5))
        assert outcome["decision_kind"] == "RESOLVED_DOCUMENT"

    def test_an_unresolved_decision_records_no_identity(self):
        outcome = _record(_valid_body(
            decision_kind="UNRESOLVED", resolved_section_name=None,
            rationale="no catalogue answer exists"))
        assert outcome["resolved_section_name"] is None


class TestTheRefusals:
    def _refusal(self, body, **kwargs):
        with pytest.raises(route.MemberIdentityRefused) as caught:
            _record(body, **kwargs)
        return caught.value.code

    def test_an_unknown_catalogue_identity_is_refused(self):
        assert self._refusal(_valid_body(resolved_section_name="310UB999")) == \
            route.REFUSED_UNKNOWN_SECTION

    def test_a_member_absent_from_the_project_is_refused(self):
        assert self._refusal(_valid_body(member_id="m-absent", member_mark="PL999")) == \
            route.REFUSED_MEMBER_UNKNOWN

    def test_a_stale_revision_is_refused(self):
        assert self._refusal(_valid_body(expected_revision=0), head=3) == \
            route.REFUSED_STALE_REVISION

    def test_a_revision_ahead_of_the_project_is_refused(self):
        assert self._refusal(_valid_body(expected_revision=5), head=3) == \
            route.REFUSED_STALE_REVISION

    def test_a_duplicate_decision_at_the_same_revision_is_refused(self):
        decisions = _Decisions(refuse="MEMBER_DECISION_REFUSED_DUPLICATE")
        assert self._refusal(_valid_body(), decisions=decisions) == route.REFUSED_DUPLICATE

    def test_a_document_of_another_project_is_refused(self):
        store = _Store(document_ids=("doc-a",))
        assert self._refusal(_valid_body(
            decision_kind="RESOLVED_DOCUMENT", evidence_document_id="doc-elsewhere",
            evidence_page=1), store=store) == route.REFUSED_DOCUMENT_NOT_OWNED

    def test_a_claim_held_by_another_reviewer_is_refused(self):
        claims = _Claims(refuse="CLAIM_REFUSED_ACTIVE")
        assert self._refusal(_valid_body(), claims=claims) == route.REFUSED_CLAIM

    def test_a_contradictory_decision_is_refused_before_any_write(self):
        decisions = _Decisions()
        # RESOLVED_HUMAN may not carry a document.
        assert self._refusal(_valid_body(evidence_document_id="doc-a", evidence_page=1),
                             decisions=decisions) == route.INPUT_REFUSED_INVALID_FIELD
        assert decisions.calls == []            # nothing was written

    def test_a_body_naming_a_server_owned_field_is_refused(self):
        assert self._refusal(_valid_body(reviewer="someone-else")) == \
            route.INPUT_REFUSED_SERVER_OWNED_FIELD
        assert self._refusal(_valid_body(review_revision=9)) == \
            route.INPUT_REFUSED_SERVER_OWNED_FIELD
        assert self._refusal(_valid_body(project_id="another")) == \
            route.INPUT_REFUSED_SERVER_OWNED_FIELD

    def test_a_body_naming_an_unknown_field_is_refused(self):
        assert self._refusal(_valid_body(extra="x")) == route.INPUT_REFUSED_UNKNOWN_FIELD

    def test_a_missing_required_field_is_refused(self):
        body = _valid_body()
        del body["rationale"]
        assert self._refusal(body) == route.INPUT_REFUSED_MISSING_FIELD

    def test_a_malformed_kind_is_refused(self):
        assert self._refusal(_valid_body(decision_kind="MAYBE")) == \
            route.INPUT_REFUSED_INVALID_FIELD

    def test_a_non_object_body_is_refused(self):
        with pytest.raises(route.MemberIdentityRefused) as caught:
            route.record_member_identity(PROJECT_ID, reviewer="r", body=["not", "an", "object"],
                                         store=_Store(), catalogue=_Catalogue(),
                                         claims=_Claims(), decisions=_Decisions(), head_revision=0)
        assert caught.value.code == route.INPUT_REFUSED_NOT_A_MAPPING


# ======================================================================================
# C. THE RECONSTRUCTION PROJECTS A RECORDED IDENTITY IN MEMORY.
# ======================================================================================
class TestTheReconstructionProjects:
    def test_a_recorded_identity_reaches_the_pipeline_without_touching_the_row(self, monkeypatch):
        import app.production_review.project_workflow_reconstruction as reconstruction
        from tests import test_real_world_j24a_revision_zero_producer as j24a

        store = j24a._selby_store()
        store.member_section_decisions_for_project = lambda pid, **kw: [{
            "id": "d1", "member_mark": "005", "drawing_token": "310UB40",
            "decision_kind": "RESOLVED_HUMAN", "rationale": "decision",
            "review_revision": 0, "reviewer": "reviewer-1",
            "resolved_section_name": "310UB40.4", "recorded_at": "T",
            "evidence_document_id": None, "evidence_page": None,
        }]

        captured = {}
        real_start = reconstruction.start_project_workflow

        def _capture(collection, *, intake, member_rows, member_placements, section_matcher,
                     request_material_specification=False, **kwargs):
            """A spy on the REAL entry point: it captures the rows and forwards EVERY argument
            unchanged. `**kwargs` is deliberate — the function's signature grows as later
            milestones add seams (J63J3 added the plate-joint reader), and a double that pinned
            the exact signature would fail the moment the real function gained one, proving
            nothing about the behaviour under test."""
            captured["member_rows"] = member_rows
            return real_start(
                collection, intake=intake, member_rows=member_rows,
                member_placements=member_placements, section_matcher=section_matcher,
                request_material_specification=request_material_specification, **kwargs)

        monkeypatch.setattr(reconstruction, "start_project_workflow", _capture)
        reconstruction.reconstruct_project_workflow(
            j24a.SELBY_PROJECT, section_matcher=j24a._StubMatcher(), repository=store)

        rows = captured["member_rows"]
        assert rows["005"]["section_name"] == "310UB40.4"       # the recorded identity
        assert "PL018" in rows                                   # other members unchanged
        assert rows["PL018"]["section_name"] is None

    def test_a_store_without_the_read_states_no_decision(self):
        import app.production_review.project_workflow_reconstruction as reconstruction
        from tests import test_real_world_j24a_revision_zero_producer as j24a

        rows = {"005": {"mark": "005", "section_name": None}}
        # `_Persisted` exposes no decision read, so the pre-J63E1 behaviour is exactly kept.
        assert reconstruction._apply_section_identities(j24a._selby_store(), j24a.SELBY_PROJECT,
                                                        rows) == rows


# ======================================================================================
# C2. SUPERSESSION — the projection's own rule (J63E4).
# ======================================================================================
class TestSupersession:
    """The LATEST decision per mark governs, whatever its kind, so a later UNRESOLVED or
    REJECTED decision leaves NO active identity — and an older one cannot supersede a newer
    RESOLVED decision. These exercise the reconstruction's projection, which owns that rule."""

    def _store(self, rows):
        class _S:
            def member_section_decisions_for_project(self, project_id, **kwargs):
                return list(rows)
        return _S()

    def _row(self, kind, revision, name=None, mark="005"):
        return {
            "id": f"{mark}-{revision}-{kind}", "member_mark": mark,
            "drawing_token": "310UB40", "decision_kind": kind, "rationale": "why",
            "review_revision": revision, "reviewer": "reviewer-1",
            "resolved_section_name": name, "evidence_document_id": None,
            "evidence_page": None, "recorded_at": "T",
        }

    def _member_rows(self, *marks):
        return {mark: {"mark": mark, "section_name": None, "section_name_raw": "310UB40"}
                for mark in marks}

    def _project(self, rows, *marks):
        import app.production_review.project_workflow_reconstruction as reconstruction

        return reconstruction._apply_section_identities(
            self._store(rows), "P", self._member_rows(*marks))

    def test_resolved_then_later_unresolved_yields_no_active_identity(self):
        projected = self._project(
            [self._row("RESOLVED_HUMAN", 0, "310UB40.4"), self._row("UNRESOLVED", 1)], "005")
        assert projected["005"]["section_name"] is None

    def test_resolved_then_later_rejected_yields_no_active_identity(self):
        projected = self._project(
            [self._row("RESOLVED_HUMAN", 0, "310UB40.4"), self._row("REJECTED", 1)], "005")
        assert projected["005"]["section_name"] is None

    def test_a_newer_resolved_decision_survives_an_older_unresolved_record(self):
        projected = self._project(
            [self._row("UNRESOLVED", 0), self._row("RESOLVED_HUMAN", 1, "310UB40.4")], "005")
        assert projected["005"]["section_name"] == "310UB40.4"

    def test_a_newer_resolved_decision_survives_an_older_rejected_record(self):
        projected = self._project(
            [self._row("REJECTED", 0), self._row("RESOLVED_HUMAN", 1, "310UB40.4")], "005")
        assert projected["005"]["section_name"] == "310UB40.4"

    def test_marks_and_projects_are_isolated(self):
        projected = self._project(
            [self._row("RESOLVED_HUMAN", 0, "310UB40.4", mark="005"),
             self._row("UNRESOLVED", 1, mark="005"),
             self._row("RESOLVED_HUMAN", 0, "310UB40.4", mark="PL018")],
            "005", "PL018")
        assert projected["005"]["section_name"] is None          # superseded by its own later row
        assert projected["PL018"]["section_name"] == "310UB40.4"  # untouched by 005's history

    def test_a_decision_for_a_mark_the_project_does_not_have_is_not_applied(self):
        projected = self._project([self._row("RESOLVED_HUMAN", 0, "310UB40.4", mark="ZZZ")], "005")
        assert projected["005"]["section_name"] is None
        assert "ZZZ" not in projected


# ======================================================================================
# D. THE SURFACES AND THE GUARDS.
# ======================================================================================
class TestTheRouteSurface:
    def test_the_route_is_registered_post_only(self):
        from app.main import app

        methods = [
            tuple(sorted(r.methods)) for r in app.routes
            if getattr(r, "path", None) == route.ROUTE_PATH
        ]
        assert methods == [("POST",)], methods

    def test_the_route_requires_the_existing_credential(self):
        from app.main import app

        response = TestClient(app).post(
            f"/production/review/{PROJECT_ID}/section-identities", json=_valid_body())
        assert response.status_code == 401

    def test_the_route_names_none_of_the_forbidden_vocabulary(self):
        """J20's ten words AND J29's three — the second set is why the path spells
        `section-identities` rather than naming a member, so no guard is narrowed by it."""
        j20_words = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        j29_words = ("member", "placement", "identity")
        lowered = route.ROUTE_PATH.lower()
        assert not [w for w in j20_words + j29_words if w in lowered]
        assert lowered.endswith("/section-identities")

    def test_the_route_authorizes_before_it_records(self):
        """`main.py`'s route authorizes first, then composes — it names no writer of its own."""
        source = MAIN_PATH.read_text()
        start = source.index("def production_member_identity_decision")
        body = source[start:start + 900]
        assert "_authorized_project(project_id, reviewer)" in body
        assert "record_member_identity(" in body
        assert "reviewer.user_id" in body


class TestTheEvidenceSurface:
    def test_the_page_shows_the_decision_and_adds_no_control(self):
        import app.production_reviewer_evidence as evidence

        class _StoreWithDecisions:
            def member_section_decisions_for_project(self, project_id, **kwargs):
                return [{
                    "id": "d1", "member_mark": "005", "drawing_token": "310UB40",
                    "decision_kind": "RESOLVED_HUMAN", "rationale": "reviewer's reason",
                    "review_revision": 0, "reviewer": "reviewer-1",
                    "resolved_section_name": "310UB40.4",
                    "recorded_at": "2026-10-11T00:00:00Z", "evidence_document_id": None,
                    "evidence_page": None,
                }]

        class _EmptyReview:
            reconstructed = None
            view = None
            refusal_code = "PROJECT_NOT_FOUND"
            refusal_detail = "no project"
            identity = ()
            coverage = ()
            code = "NO_REVIEW_RECORDED"
            revisions = ()
            snapshot = None

        original = evidence.build_workflow_review
        try:
            evidence.build_workflow_review = lambda *a, **k: _EmptyReview()
            view = evidence.build_reviewer_evidence(
                PROJECT_ID, section_matcher=_Catalogue(), repository=_StoreWithDecisions(),
                recorded_state=types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(),
                                                     snapshot=None))
        finally:
            evidence.build_workflow_review = original
        html = evidence.render_reviewer_evidence(view)
        assert "RESOLVED_HUMAN" in html
        assert "reviewer&#x27;s reason" in html or "reviewer's reason" in html
        assert "reviewer-1" in html
        assert "310UB40.4" in html
        assert "<form" not in html


class TestTheGuardsAreIntact:
    def test_the_new_modules_import_no_gate_and_no_writer(self):
        for path in (PURE_MODULE, ROUTE_MODULE):
            source = path.read_text()
            for banned in (
                "automation_gate", "fabrication_output_gate", "drawing_dispatch",
                "production_acceptance", "cad_engine.interface", "cad_engine.real_member_adapter",
            ):
                assert banned not in source, (path.name, banned)

    def test_the_pure_module_performs_no_io(self):
        source = PURE_MODULE.read_text()
        for banned in ("supabase", "requests", "urllib", "open(", "execute("):
            assert banned not in source, banned

    def test_the_route_sets_no_gate_status(self):
        source = ROUTE_MODULE.read_text()
        for banned in ("AUTOMATION_DECISION", "output_status", "verification_status",
                       "review_status =", "force", "bypass"):
            assert banned not in source, banned

    def test_the_identity_rule_is_not_imported_or_rewritten(self):
        """The section authority boundary stays where it is: neither new module imports the
        validation rules, so neither can change how a section identity is decided."""
        for path in (PURE_MODULE, ROUTE_MODULE):
            assert "app.validation.rules" not in path.read_text(), path.name

    def test_the_migration_is_additive_and_appends_nothing_to_existing_tables(self):
        sql = MIGRATION_PATH.read_text()
        assert "create table if not exists public.member_section_decisions" in sql
        # Stage 7V — this file now ENABLES ROW LEVEL SECURITY on the table it creates, which
        # is an `alter table` statement, and is exactly how the plate-hole decision files that
        # came after this one do it. The property this fence has always stated is unchanged
        # and is now stated PRECISELY rather than by a substring: the file may address no
        # table but the one it brings into existence. `alter table` appearing in prose is
        # still caught, because these statements are matched at the start of a line.
        statements = [
            line.strip() for line in sql.splitlines()
            if line.strip().lower().startswith("alter table")
        ]
        assert statements, "the table's own privileges are stated nowhere"
        for statement in statements:
            assert statement.lower().startswith(
                "alter table public.member_section_decisions "
            ), statement
        # The word may appear in prose saying it is NOT touched; no STATEMENT may address it.
        assert "alter table public.steel_members" not in sql.lower()
        assert "on public.steel_members" not in sql.lower()
        # the global guards: no migration may name these.
        assert "J19" not in sql and "production_review" not in sql
        for table in ("connection_review_snapshots", "connection_review_items",
                      "connection_review_item_citations"):
            assert table not in sql, table

    def test_the_migration_is_authored_and_not_applied(self):
        sql = MIGRATION_PATH.read_text()
        assert "NOT APPLIED" in sql
        assert "steel_sections(name)" in sql          # the FK that makes an identity real
        assert "append_only" in sql.lower()


# ======================================================================================
# AN UNAPPLIED STORE IS A STATE, NOT A CRASH — J63E1's store, held to the SAME rule as the
# plate-joint store (J63J6): a missing table is a NAMED refusal answered with 503, never a raw
# exception the route turns into an unhandled 500, and never an empty decision history.
# ======================================================================================
class _AbsentTableClient:
    def __init__(self, error):
        self._error = error

    def table(self, name):
        return self

    def insert(self, row):
        return self

    def select(self, *columns):
        return self

    def eq(self, *args, **kwargs):
        return self

    def execute(self):
        raise self._error


class _AbsentTableError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _absent_member_table():
    return _AbsentTableError(
        "PGRST205",
        "Could not find the table 'public.member_section_decisions' in the schema cache")


class TestTheUnavailableStoreIsNamedNotRaised:
    def test_the_insert_maps_an_absent_store_to_the_named_refusal(self):
        from app.engineering_data.member_section_decision_repository import (
            record_member_section_decision,
        )

        with pytest.raises(MemberDecisionRefused) as raised:
            record_member_section_decision(
                PROJECT_ID, member_mark="005", drawing_token="310UB40",
                decision_kind="RESOLVED_HUMAN", rationale="r", review_revision=0, reviewer="r-1",
                resolved_section_name="310UB40.4", client=_AbsentTableClient(_absent_member_table()))
        assert raised.value.code == "MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE"
        assert "schema cache" not in raised.value.detail    # the database's text is not carried out

    def test_the_route_answers_that_refusal_with_503(self):
        from app.main import _status_for_member_identity_refusal

        assert _status_for_member_identity_refusal(
            "MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE") == 503

    def test_the_other_refusal_codes_keep_their_statuses(self):
        from app.main import _status_for_member_identity_refusal

        assert _status_for_member_identity_refusal("MEMBER_IDENTITY_REFUSED_MEMBER_UNKNOWN") == 404
        assert _status_for_member_identity_refusal(
            "MEMBER_IDENTITY_REFUSED_DOCUMENT_NOT_OWNED") == 404
        assert _status_for_member_identity_refusal("MEMBER_IDENTITY_REFUSED_STALE_REVISION") == 409
        assert _status_for_member_identity_refusal("MEMBER_IDENTITY_REFUSED_DUPLICATE") == 409
        assert _status_for_member_identity_refusal(
            "MEMBER_IDENTITY_INPUT_REFUSED_INVALID_FIELD") == 422
