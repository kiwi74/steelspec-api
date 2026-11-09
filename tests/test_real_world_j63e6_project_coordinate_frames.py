"""J63E6 — THE PROJECT COORDINATE FRAME, offline.

Bands:

  A. the PURE frame record — a declaration is complete and self-consistent, or refused;
  B. DECLARE — every refusal, over injected seams;
  C. INVALIDATE — only the frame in force, with a rationale;
  D. RECONSTRUCTION — a placement is in force only when it references the frame in force, and
     an invalidated or absent frame EXCLUDES its placements rather than reinterpreting them;
  E. the SURFACES and the GUARDS — both routes are POST-only behind the existing credential,
     the page shows the declaration and states it is a human declaration, and the gate that
     matters (7AA) still refuses a member with no placement.

Everything is offline: the database (claim, frame store, project store) is doubled. The
single-current-frame guarantee is a DATABASE constraint (a partial unique index) and is verified
by reading the migration, not by a live test — see the report.
"""
from __future__ import annotations

import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63e6-frames.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63e6-placeholder-not-a-credential")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.cad_engine.project_coordinate_frames as frames  # noqa: E402
import app.production_coordinate_frames as route  # noqa: E402
from app.engineering_data.project_coordinate_frame_repository import (  # noqa: E402
    ProjectCoordinateFrameRefused,
)

REPO = Path(__file__).resolve().parent.parent
PURE_MODULE = REPO / "app" / "cad_engine" / "project_coordinate_frames.py"
ROUTE_MODULE = REPO / "app" / "production_coordinate_frames.py"
MAIN_PATH = REPO / "app" / "main.py"
MIGRATION_PATH = REPO / "supabase" / "migrations" / "20261009010000_j63e2_member_positions.sql"

PROJECT_ID = "PROJ-J63E6"
FRAME_ID = "11111111-1111-4111-8111-111111111111"

DECLARATION = {
    "name": "Selby Square project frame",
    "origin_description": "intersection of grid A and grid 1, ground floor, RL 0.000",
    "x_axis_description": "+X along grid 1",
    "y_axis_description": "+Y along grid A",
    "z_axis_description": "+Z vertically upward",
    "rationale": "set out from the structural GA and confirmed on site",
    "evidence_document_id": "doc-ga",
    "evidence_page": 1,
}


def _frame_row(revision=1, current=True, frame_id=FRAME_ID):
    return {
        "id": frame_id, "project_id": PROJECT_ID, "frame_revision": revision,
        "name": "Selby Square project frame", "origin_description": "grid A/1, RL 0.000",
        "x_axis_description": "+X grid 1", "y_axis_description": "+Y grid A",
        "z_axis_description": "+Z up", "units": "mm", "rotation_units": "degrees",
        "handedness": "RIGHT_HANDED", "rationale": "set out from the structural GA",
        "declared_by": "reviewer-1", "current": current, "evidence_document_id": "doc-ga",
        "evidence_page": 1, "declared_at": "T",
    }


# ======================================================================================
# Doubles.
# ======================================================================================
class _Store:
    def __init__(self, *, documents=(("doc-ga", "STRUCTURAL_GA"),)):
        self._documents = tuple(documents)

    def project_documents_for_project(self, project_id):
        return [{"id": doc_id, "role": role} for doc_id, role in self._documents]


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


class _Frames:
    """The frame store: what has been declared, and what is in force."""

    def __init__(self, *, rows=(), refuse=None, invalidated=False):
        self.rows = list(rows)
        self.refuse = refuse
        self.writes = []
        self.invalidations = []

    def frames_for_project(self, project_id, **kwargs):
        return [dict(row) for row in self.rows]

    def current_frame_rows_for_project(self, project_id, **kwargs):
        return [dict(row) for row in self.rows if row.get("current")]

    def record_project_coordinate_frame(self, project_id, **kwargs):
        if self.refuse:
            raise ProjectCoordinateFrameRefused(self.refuse, "the database said no")
        self.writes.append((project_id, kwargs))
        row = _frame_row(revision=kwargs["frame_revision"], frame_id="new-frame")
        row.update(kwargs)
        return row

    def record_project_coordinate_frame_invalidation(self, project_id, frame_id, **kwargs):
        if self.refuse:
            raise ProjectCoordinateFrameRefused(self.refuse, "the database said no")
        self.invalidations.append((project_id, frame_id, kwargs))
        return {"frame_id": frame_id, "invalidated_by": kwargs["invalidated_by"],
                "invalidated_at": "T"}


def _declare(body, *, store=None, claims=None, frames_store=None, head=0):
    return route.declare_project_frame(
        PROJECT_ID, reviewer="reviewer-1", body=body,
        store=store or _Store(), claims=claims or _Claims(),
        frames=frames_store or _Frames(), head_revision=head, client=object(),
    )


def _invalidate(body, *, claims=None, frames_store=None, head=0):
    return route.invalidate_project_frame(
        PROJECT_ID, reviewer="reviewer-1", body=body,
        claims=claims or _Claims(), frames=frames_store or _Frames(
            rows=[_frame_row()]), head_revision=head, client=object(),
    )


def _body(**overrides):
    body = {"expected_revision": 0, **DECLARATION}
    body.update(overrides)
    return body


# ======================================================================================
# A. THE PURE FRAME RECORD.
# ======================================================================================
class TestThePureFrame:
    def test_the_conventions_are_fixed(self):
        assert frames.UNITS_MM == "mm"
        assert frames.ROTATION_UNITS_DEGREES == "degrees"
        assert frames.HANDEDNESS_RIGHT_HANDED == "RIGHT_HANDED"

    def test_a_complete_declaration_is_accepted(self):
        frames.validate_frame_declaration(
            **DECLARATION, units="mm", rotation_units="degrees", handedness="RIGHT_HANDED")

    @pytest.mark.parametrize("missing", [
        "name", "origin_description", "x_axis_description", "y_axis_description",
        "z_axis_description", "rationale",
    ])
    def test_every_descriptive_element_is_required(self, missing):
        values = dict(DECLARATION)
        values[missing] = "  "
        with pytest.raises(ValueError):
            frames.validate_frame_declaration(
                **values, units="mm", rotation_units="degrees", handedness="RIGHT_HANDED")

    @pytest.mark.parametrize("field,value", [
        ("units", "m"), ("units", "feet"), ("rotation_units", "radians"),
        ("handedness", "LEFT_HANDED"),
    ])
    def test_a_second_unit_or_handedness_convention_is_refused(self, field, value):
        values = dict(DECLARATION)
        conventions = {"units": "mm", "rotation_units": "degrees",
                       "handedness": "RIGHT_HANDED", field: value}
        with pytest.raises(ValueError):
            frames.validate_frame_declaration(**values, **conventions)

    def test_the_frame_in_force_is_the_only_current_one(self):
        assert frames.current_frame([_frame_row(revision=2)]).frame_revision == 2
        assert frames.current_frame([_frame_row(current=False)]) is None

    def test_two_current_frames_are_refused_rather_than_guessed_between(self):
        rows = [_frame_row(revision=1), _frame_row(revision=2, frame_id="other")]
        assert frames.current_frame(rows) is None

    def test_a_preferred_source_role_is_a_preference_not_an_authority(self):
        assert frames.source_role_is_preferred("STRUCTURAL_GA")
        assert frames.source_role_is_preferred("SCHEDULE")
        assert not frames.source_role_is_preferred("DETAIL")
        assert not frames.source_role_is_preferred("ARCHITECTURAL")


# ======================================================================================
# B. DECLARE.
# ======================================================================================
class TestDeclaring:
    def test_a_valid_declaration_is_recorded_as_the_first_revision(self):
        frames_store = _Frames()
        outcome = _declare(_body(), frames_store=frames_store)
        assert outcome["frame_revision"] == 1
        assert outcome["units"] == "mm" and outcome["rotation_units"] == "degrees"
        assert outcome["handedness"] == "RIGHT_HANDED"
        project_id, kwargs = frames_store.writes[0]
        assert project_id == PROJECT_ID
        assert kwargs["declared_by"] == "reviewer-1"      # server-controlled
        assert kwargs["name"] == DECLARATION["name"]

    def test_the_claim_is_released_on_success_and_on_refusal(self):
        claims = _Claims()
        _declare(_body(), claims=claims)
        assert claims.released == ["tok-1"]
        # A refusal that happens AFTER the claim (a frame is already in force) still releases
        # it. A refusal raised while PARSING takes no claim at all, so there is nothing to
        # release — asserted here too, so the two are told apart.
        claims = _Claims()
        with pytest.raises(route.FrameRouteRefused):
            _declare(_body(), claims=claims, frames_store=_Frames(rows=[_frame_row()]))
        assert claims.released == ["tok-1"]

        claims = _Claims()
        with pytest.raises(route.FrameRouteRefused):
            _declare(_body(name=""), claims=claims)
        assert claims.released == []

    def test_a_second_declaration_while_a_frame_is_current_is_refused(self):
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(), frames_store=_Frames(rows=[_frame_row()]))
        assert caught.value.code == route.FRAME_REFUSED_ALREADY_CURRENT

    def test_a_declaration_after_invalidation_is_the_next_revision(self):
        frames_store = _Frames(rows=[_frame_row(revision=1, current=False)])
        outcome = _declare(_body(), frames_store=frames_store)
        assert outcome["frame_revision"] == 2

    def test_source_evidence_is_required_when_the_project_holds_documents(self):
        body = _body()
        del body["evidence_document_id"]
        del body["evidence_page"]
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(body)
        assert caught.value.code == route.FRAME_REFUSED_SOURCE_REQUIRED

    def test_a_document_of_another_project_is_refused(self):
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(evidence_document_id="doc-elsewhere"))
        assert caught.value.code == route.FRAME_REFUSED_DOCUMENT_NOT_OWNED

    def test_a_document_role_that_is_not_accepted_is_refused(self):
        store = _Store(documents=(("doc-ga", "ARCHITECTURAL"),))
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(), store=store)
        assert caught.value.code == route.FRAME_REFUSED_ROLE_NOT_ACCEPTED

    def test_a_detail_document_is_accepted(self):
        store = _Store(documents=(("doc-ga", "DETAIL"),))
        assert _declare(_body(), store=store)["frame_revision"] == 1

    def test_server_owned_fields_are_refused(self):
        for field, value in (("declared_by", "someone-else"), ("frame_revision", 7),
                             ("current", False), ("units", "m"), ("project_id", "another")):
            with pytest.raises(route.FrameRouteRefused) as caught:
                _declare(_body(**{field: value}))
            assert caught.value.code == route.FRAME_INPUT_REFUSED_SERVER_OWNED_FIELD, field

    def test_a_stale_revision_is_refused(self):
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(expected_revision=0), head=3)
        assert caught.value.code == route.FRAME_REFUSED_STALE_REVISION

    def test_a_claim_held_elsewhere_is_refused(self):
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(), claims=_Claims(refuse="CLAIM_REFUSED_ACTIVE"))
        assert caught.value.code == route.FRAME_REFUSED_CLAIM

    def test_an_incomplete_declaration_is_refused_before_any_write(self):
        frames_store = _Frames()
        with pytest.raises(route.FrameRouteRefused) as caught:
            _declare(_body(origin_description=""), frames_store=frames_store)
        assert caught.value.code == route.FRAME_INPUT_REFUSED_INVALID_FIELD
        assert frames_store.writes == []


# ======================================================================================
# C. INVALIDATE.
# ======================================================================================
class TestInvalidating:
    def test_the_frame_in_force_is_invalidated_with_a_rationale(self):
        frames_store = _Frames(rows=[_frame_row()])
        outcome = _invalidate({"expected_revision": 0, "frame_id": FRAME_ID,
                               "rationale": "the datum moved with the revised GA"},
                              frames_store=frames_store)
        assert outcome["frame_id"] == FRAME_ID
        assert frames_store.invalidations[0][2]["invalidated_by"] == "reviewer-1"

    def test_a_frame_that_is_not_in_force_is_refused(self):
        frames_store = _Frames(rows=[_frame_row(current=False)])
        with pytest.raises(route.FrameRouteRefused) as caught:
            _invalidate({"expected_revision": 0, "frame_id": FRAME_ID, "rationale": "why"},
                        frames_store=frames_store)
        assert caught.value.code == "FRAME_INVALIDATION_REFUSED_NOT_CURRENT"

    def test_an_unknown_frame_is_refused(self):
        frames_store = _Frames(rows=[_frame_row()])
        with pytest.raises(route.FrameRouteRefused) as caught:
            _invalidate({"expected_revision": 0, "frame_id": "not-a-frame", "rationale": "why"},
                        frames_store=frames_store)
        assert caught.value.code == "FRAME_INVALIDATION_REFUSED_NOT_CURRENT"

    def test_the_rationale_is_mandatory(self):
        with pytest.raises(route.FrameRouteRefused) as caught:
            _invalidate({"expected_revision": 0, "frame_id": FRAME_ID, "rationale": " "})
        assert caught.value.code == route.FRAME_INPUT_REFUSED_INVALID_FIELD

    def test_a_stale_revision_is_refused_and_the_claim_is_released(self):
        claims = _Claims()
        with pytest.raises(route.FrameRouteRefused) as caught:
            _invalidate({"expected_revision": 0, "frame_id": FRAME_ID, "rationale": "why"},
                        claims=claims, frames_store=_Frames(rows=[_frame_row()]), head=2)
        assert caught.value.code == route.FRAME_REFUSED_STALE_REVISION
        assert claims.released == ["tok-1"]

    def test_the_database_refusal_is_carried_verbatim(self):
        frames_store = _Frames(rows=[_frame_row()], refuse="FRAME_INVALIDATION_REFUSED_DUPLICATE")
        with pytest.raises(route.FrameRouteRefused) as caught:
            _invalidate({"expected_revision": 0, "frame_id": FRAME_ID, "rationale": "why"},
                        frames_store=frames_store)
        assert caught.value.code == "FRAME_INVALIDATION_REFUSED_DUPLICATE"


# ======================================================================================
# D. RECONSTRUCTION.
# ======================================================================================
class TestTheReconstruction:
    def _store(self, decisions, *, frame_row=..., invalidated=False):
        class _S:
            def member_position_decisions_for_project(self, project_id, **kwargs):
                return list(decisions)

            def current_project_coordinate_frame(self, project_id):
                if frame_row is ...:
                    return None if invalidated else _frame_row()
                return frame_row
        return _S()

    def _placement(self, revision=0, frame_id=FRAME_ID):
        return {"id": f"p{revision}", "member_mark": "005", "decision_state": "SUPPLIED",
                "rationale": "why", "review_revision": revision, "reviewer": "reviewer-1",
                "frame_id": frame_id, "x_mm": 1.0, "y_mm": 2.0, "z_mm": 3.0,
                "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
                "evidence_document_id": None, "evidence_page": None}

    def _project(self, decisions, **kwargs):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        return _member_placements_from_store(self._store(decisions, **kwargs), "P",
                                             {"005": {"mark": "005"}})

    def test_a_placement_on_the_frame_in_force_is_projected(self):
        assert list(self._project([self._placement()])) == ["005"]

    def test_a_placement_on_another_frame_is_excluded(self):
        assert self._project([self._placement(frame_id="other-frame")]) == {}

    def test_a_placement_is_excluded_when_the_frames_frame_is_invalidated(self):
        assert self._project([self._placement()], invalidated=True) == {}

    def test_a_placement_is_excluded_when_no_frame_is_declared(self):
        assert self._project([self._placement()], frame_row=None) == {}

    def test_a_superseding_unresolved_decision_still_removes_the_placement(self):
        unresolved = {"id": "p1", "member_mark": "005", "decision_state": "UNRESOLVED",
                      "rationale": "why", "review_revision": 1, "reviewer": "reviewer-1",
                      "frame_id": None, "evidence_document_id": None, "evidence_page": None}
        assert self._project([self._placement(), unresolved]) == {}


# ======================================================================================
# E. THE SURFACES AND THE GUARDS.
# ======================================================================================
class TestTheRouteSurface:
    def test_both_routes_are_registered_post_only(self):
        from app.main import app

        for path in (route.ROUTE_PATH, route.INVALIDATION_ROUTE_PATH):
            methods = [tuple(sorted(r.methods)) for r in app.routes
                       if getattr(r, "path", None) == path]
            assert methods == [("POST",)], (path, methods)

    def test_both_routes_require_the_existing_credential(self):
        from app.main import app

        client = TestClient(app)
        for path, body in ((route.ROUTE_PATH, _body()),
                           (route.INVALIDATION_ROUTE_PATH,
                            {"expected_revision": 0, "frame_id": FRAME_ID, "rationale": "why"})):
            response = client.post(f"/production/review/{PROJECT_ID}"
                                   f"/{path.rsplit('/', 1)[1]}", json=body)
            assert response.status_code == 401, path

    def test_the_routes_name_none_of_the_forbidden_vocabulary(self):
        j20_words = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        j29_words = ("member", "placement", "identity")
        for path in (route.ROUTE_PATH, route.INVALIDATION_ROUTE_PATH):
            lowered = path.lower()
            assert not [w for w in j20_words + j29_words if w in lowered], path

    def test_the_routes_authorize_before_they_write(self):
        source = MAIN_PATH.read_text()
        for name in ("production_declare_coordinate_frame",
                     "production_invalidate_coordinate_frame"):
            start = source.index(f"def {name}")
            body = source[start:start + 900]
            assert "_authorized_project(project_id, reviewer)" in body
            assert "reviewer.user_id" in body


class TestTheEvidenceSurface:
    """J63E8/D4 — the reviewer sees what the declaration RESTS ON, as the record states it."""

    def _page(self, *, document=("doc-ga", "GA_2018.pdf", "STRUCTURAL_GA", "C", 8),
              cited="doc-ga"):
        import types

        import app.production_reviewer_evidence as evidence

        frame = _frame_row()
        frame["evidence_document_id"] = cited

        class _Store:
            def current_project_coordinate_frame(self, project_id):
                return dict(frame)

            def member_position_decisions_for_project(self, project_id, **kwargs):
                return []

            def project_documents_for_project(self, project_id):
                if document is None:
                    return []
                doc_id, name, role, revision, pages = document
                return [{"id": doc_id, "file_name": name, "role": role,
                         "revision_label": revision, "page_count": pages}]

        class _EmptyReview:
            reconstructed = None
            view = None
            refusal_code = "PROJECT_NOT_FOUND"
            refusal_detail = "no project"
            identity = ()
            coverage = ()

        original_build = evidence.build_workflow_review
        original_matcher = evidence.section_matcher_for_review
        try:
            evidence.build_workflow_review = lambda *a, **k: _EmptyReview()
            evidence.section_matcher_for_review = lambda: types.SimpleNamespace(
                reference_identity=None)
            view = evidence.build_reviewer_evidence(
                PROJECT_ID, repository=_Store(),
                recorded_state=types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(),
                                                     snapshot=None))
        finally:
            evidence.build_workflow_review = original_build
            evidence.section_matcher_for_review = original_matcher
        return view, evidence.render_reviewer_evidence(view)

    def test_the_source_document_name_role_revision_and_page_are_shown(self):
        view, html = self._page()
        assert view.frame_source_document["file_name"] == "GA_2018.pdf"
        for expected in ("GA_2018.pdf", "STRUCTURAL_GA", "Document revision", "C", "Source page"):
            assert expected in html, expected
        # the declaration is a human one, and no page claims otherwise
        assert "HUMAN DECLARATION" in html
        assert "NOT engineering verification" in html
        assert "<form" not in html

    def test_a_document_that_is_not_the_projects_own_is_not_dressed_up(self):
        view, html = self._page(document=None, cited="doc-from-elsewhere")
        assert view.frame_source_document is None
        assert "this document is not among the project's own rows" in html
        assert "doc-from-elsewhere" in html          # named as what it is, nothing invented

    def test_no_source_is_stated_as_absent_rather_than_invented(self):
        view, html = self._page(cited=None)
        assert view.frame_source_document is None
        assert "Source document" in html


class TestTheGuards:
    def test_the_new_code_imports_no_gate_and_no_cad(self):
        for path in (PURE_MODULE, ROUTE_MODULE):
            source = path.read_text()
            for banned in ("automation_gate", "fabrication_output_gate", "drawing_dispatch",
                           "production_acceptance", "cadquery", "cad_engine.interface"):
                assert banned not in source, (path.name, banned)

    def test_the_pure_module_performs_no_io(self):
        source = PURE_MODULE.read_text()
        for banned in ("supabase", "requests", "urllib", "open(", "execute("):
            assert banned not in source, banned

    def test_7aa_still_requires_a_placement_per_member(self):
        """A member with no placement — or an excluded one — is absent from the mapping, so the
        pipeline's own requirement is untouched by the frame contract."""
        import inspect

        from app.cad_engine import automation_pipeline

        source = inspect.getsource(automation_pipeline)
        assert "No member placement was supplied for mark" in source
        assert "a member placement is never inferred" in source

    def test_no_free_text_frame_reaches_a_placement(self):
        """The placement module no longer knows a free-text frame at all."""
        source = PURE_MODULE.read_text()
        assert "FRAME_NON_DECLARATIONS" not in (REPO / "app" / "cad_engine"
                                                / "member_positions.py").read_text()
        assert "frame_id" in source and "frame_revision" in source


class TestTheMigration:
    def test_it_creates_the_frame_tables_and_references_the_frame(self):
        sql = MIGRATION_PATH.read_text()
        assert "create table if not exists public.project_coordinate_frames" in sql
        assert "create table if not exists public.project_coordinate_frame_invalidations" in sql
        assert "references public.project_coordinate_frames(id)" in sql
        assert "frame_id             uuid" in sql or "frame_id uuid" in sql

    def test_the_single_current_frame_guarantee_is_a_database_constraint(self):
        """The route refuses a second declaration for a clear message, but the ATOMIC guarantee
        that a project cannot have two current frames is this partial unique index — it holds
        whatever the caller does, including two concurrent submits."""
        sql = MIGRATION_PATH.read_text()
        assert "create unique index if not exists project_coordinate_frames_one_current" in sql
        assert "on public.project_coordinate_frames (project_id) where current" in sql
        assert "unique (frame_id)" in sql                 # a frame is invalidated at most once

    def test_the_frame_tables_are_append_only_except_retirement(self):
        sql = MIGRATION_PATH.read_text()
        assert "project_coordinate_frames_guard" in sql
        assert "before update or delete on public.project_coordinate_frames" in sql
        assert "(to_jsonb(new) - 'current') = (to_jsonb(old) - 'current')" in sql
        assert "project_coordinate_frame_invalidations_append_only" in sql

    def test_it_is_additive_and_names_no_forbidden_table_or_substring(self):
        sql = MIGRATION_PATH.read_text()
        assert "alter table" not in sql.lower()
        assert "steel_members" not in sql
        assert "J19" not in sql and "production_review" not in sql
        for table in ("connection_review_snapshots", "connection_review_items",
                      "connection_review_item_citations", "member_section_decisions"):
            assert table not in sql, table

    def test_it_is_authored_and_not_applied(self):
        assert "NOT APPLIED" in MIGRATION_PATH.read_text()
