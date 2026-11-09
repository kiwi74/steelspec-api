"""STAGE 7X — A DOCUMENT-SCOPED READ CANNOT BE ANSWERED FROM ANOTHER DOCUMENT'S REVIEW.

WHAT THIS FILE PROVES
=====================
Stage 7V gave the review chain an instance identity and Stage 7W scoped the WRITE paths to
it. The READ paths were still project-scoped: `GET /review` and `GET /workflow` took an
optional `document_id` and then read the PROJECT's newest chain — so a request scoped to
ASSY.pdf could be answered with the ISO review's revision, its reviewed lengths and its
connection locations.

This file proves the three reads are now scoped, and that the scope is reached in every one
of them:

    the recorded revision       `production_connection_review.recorded_review_state`
    the reviewed lengths        `app.report.reviewed_lengths`
    the connection locations    `app.cad_engine.connection_locations`

Together with the store-level isolation Stage 7V already pinned (`connection_review_repository`
narrowing its head and snapshot reads), that is the whole of the leak.

Every client here is a double. No test in this file reads the environment or reaches a
database, and none of them sets one — a module that fixed an environment variable would
change the configuration of every later module in the same run.

WHAT IT DOES NOT DO
===================
It creates no review instance (a GET never does), backfills no historical row, records no
decision and writes nothing.
"""
from __future__ import annotations

import types

import pytest

from app.cad_engine.connection_locations import connection_locations_for_project
from app.cad_engine.review_instance_identity import ReviewInstance
from app.engineering_data import review_instance_repository as registry
from app.production_connection_review import (
    ReviewInstanceRefused,
    recorded_review_state,
    review_instance_for_read,
)
from app.report.reviewed_lengths import reviewed_lengths_for_project

# The real application object, from the suite's own fixture module. Imported rather than
# redefined, so this file composes the SAME app every other route test composes.
from tests.test_real_world_j4_production_extraction_report_truth import (  # noqa: F401
    production,
)

PROJECT = "11111111-1111-4111-8111-111111111111"
ISO = "aaaaaaaa-1111-4111-8111-111111111111"
ASSY = "bbbbbbbb-2222-4222-8222-222222222222"
ISO_INSTANCE = "i-iso"
ASSY_INSTANCE = "i-assy"


# ======================================================================================
# The doubles.
# ======================================================================================
class _Registry:
    """The instance registry, doubled — the STORE only, never the rule."""

    def __init__(self, instances=(), *, absent=False):
        self.instances = list(instances)
        self.absent = absent
        self.asked: list[tuple[str, object]] = []

    def resolve_for_document(self, project_id, *, document_id=None, recorded_revisions=(),
                             may_create=False, client=None):
        from app.cad_engine.review_instance_identity import resolve_review_instance

        self.asked.append(("resolve_for_document", document_id, may_create))
        if self.absent:
            raise ReviewInstanceRefused(
                registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
                "the review instance registry is not present in this deployment",
            )
        return resolve_review_instance(
            self.instances, project_id=project_id, document_id=document_id,
            recorded_revisions=recorded_revisions, may_create=may_create,
        )


class _ScopedReviews:
    """The review store, doubled, holding ONE CHAIN PER INSTANCE.

    This is the state the leak needed: one project, two reviews, each with its own revision,
    its own reviewed length and its own connection location. A read that is not scoped sees
    the project's maximum revision and the newest chain's contents — which is exactly how an
    ISO answer could be served for an ASSY request.
    """

    def __init__(self, chains):
        #: `{review_instance_id: {"revision": int, "length_mm": float|None,
        #:                        "location": tuple|None}}`
        self.chains = dict(chains)
        self.asked: list[object] = []

    def latest_recorded_revision(self, project_id, *, review_instance_id=None, client=None):
        self.asked.append(("head", review_instance_id))
        if review_instance_id is None:
            return max((c["revision"] for c in self.chains.values()), default=None)
        chain = self.chains.get(review_instance_id)
        return None if chain is None else chain["revision"]

    def read_connection_review_state(self, project_id, *, review_instance_id=None, client=None):
        self.asked.append(("state", review_instance_id))
        if review_instance_id is None:
            # The PROJECT-scoped read, modelled as the store really answers it: J21's
            # `latest_snapshot` rule, i.e. the chain with the highest revision. That is the
            # answer that leaks when a document-scoped request is not scoped.
            if not self.chains:
                return _state(None)
            newest = max(self.chains.values(), key=lambda chain: chain["revision"])
            return _state(newest)
        chain = self.chains.get(review_instance_id)
        if chain is None:
            return _state(None)
        return _state(chain)

    def project_evidence_rows(self, project_id, *, repository=None):
        return {}


def _state(chain):
    """One `RecordedReviewState`, built from the chain's own contents.

    A chain of `None` is the project's recorded-nothing state, which is what an UNSCOPED read
    of a two-instance project must NOT return for a scoped request.
    """
    from app.engineering_data.connection_review_repository import (
        NO_PERSISTED_CONNECTION_REVIEW_STATE,
        REVIEW_STATE_RECORDED,
        RecordedReviewState,
    )

    if chain is None:
        return RecordedReviewState(
            project_id=PROJECT, code=NO_PERSISTED_CONNECTION_REVIEW_STATE, snapshot=None,
            revisions=(),
        )
    revision = chain["revision"]
    return RecordedReviewState(
        project_id=PROJECT, code=REVIEW_STATE_RECORDED,
        snapshot=types.SimpleNamespace(
            project_id=PROJECT, review_revision=revision, items=(),
            evidence_identity={}, evidence_run_ids=(),
        ),
        revisions=(revision,),
    )


def _instance(instance_id, document_id):
    return ReviewInstance(instance_id=instance_id, project_id=PROJECT,
                          selected_document_id=document_id)


# ======================================================================================
# A. THE RESOLUTION — which picture a read is about, and what happens when none is stated.
# ======================================================================================
def _for_read(monkeypatch, *, instances, document_id, head=0, absent=False, registry_double=None):
    """`review_instance_for_read` over doubled collaborators."""
    import app.production_connection_review as surface

    reviews = _ScopedReviews({}) if head is None else _ScopedReviews(
        {None: {"revision": head}}
    )
    doubled = registry_double if registry_double is not None else _Registry(
        instances, absent=absent
    )
    monkeypatch.setattr(surface, "_instance_store", lambda: doubled)
    monkeypatch.setattr(surface, "latest_recorded_revision", reviews.latest_recorded_revision)
    return surface.review_instance_for_read(PROJECT, document_id=document_id), doubled, reviews


class TestTheReadScopeIsResolved:
    def test_an_unnamed_read_is_the_project_scoped_read_and_touches_no_registry(self, monkeypatch):
        import app.production_connection_review as surface

        doubled = _Registry([_instance(ASSY_INSTANCE, ASSY)])
        monkeypatch.setattr(surface, "_instance_store", lambda: doubled)
        monkeypatch.setattr(
            surface, "latest_recorded_revision",
            lambda project_id, *, review_instance_id=None, client=None: pytest.fail(
                "an unnamed read consulted the review chain"
            ),
        )
        assert surface.review_instance_for_read(PROJECT, document_id=None) is None
        assert doubled.asked == [], (
            "an unnamed read must reach no new collaborator: it is the pre-existing request"
        )

    def test_a_named_document_resolves_to_its_own_instance(self, monkeypatch):
        scope, doubled, _reviews = _for_read(
            monkeypatch,
            instances=[_instance(ISO_INSTANCE, ISO), _instance(ASSY_INSTANCE, ASSY)],
            document_id=ASSY,
        )
        assert scope == ASSY_INSTANCE
        assert doubled.asked == [("resolve_for_document", ASSY, False)], (
            "the GET path may not create an instance"
        )

    def test_a_document_the_registry_does_not_state_is_refused_and_not_fallen_back(self, monkeypatch):
        """The whole point: a document-scoped read NEVER silently returns the project head."""
        with pytest.raises(ReviewInstanceRefused) as refused:
            _for_read(monkeypatch, instances=[], document_id=ASSY, head=3)
        assert refused.value.code == "REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE"

    def test_a_legacy_instance_is_never_claimed_for_a_named_document(self, monkeypatch):
        with pytest.raises(ReviewInstanceRefused) as refused:
            _for_read(monkeypatch, instances=[_instance("legacy", None)], document_id=ASSY)
        assert refused.value.code == "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"

    def test_a_read_path_may_not_create_an_instance(self, monkeypatch):
        with pytest.raises(ReviewInstanceRefused) as refused:
            _for_read(monkeypatch, instances=[], document_id=ASSY, head=None)
        assert refused.value.code == "REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED"

    def test_an_absent_registry_fails_closed_rather_than_reading_the_project(self, monkeypatch):
        with pytest.raises(ReviewInstanceRefused) as refused:
            _for_read(monkeypatch, instances=[], document_id=ASSY, absent=True)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE


# ======================================================================================
# B. THE LEAK — an ASSY read cannot be answered from the ISO review.
# ======================================================================================
class TestTheThreeReadsAreScoped:
    def _wire(self, monkeypatch):
        import app.cad_engine.connection_locations as locations
        import app.production_connection_review as surface
        import app.report.reviewed_lengths as lengths

        reviews = _ScopedReviews({
            ISO_INSTANCE: {"revision": 2, "length_mm": 9000.0, "location": None},
            ASSY_INSTANCE: {"revision": 0, "length_mm": 4200.0, "location": None},
        })
        for module in (surface, lengths, locations):
            monkeypatch.setattr(
                module, "read_connection_review_state", reviews.read_connection_review_state
            )
            monkeypatch.setattr(
                module, "latest_recorded_revision", reviews.latest_recorded_revision
            )
        import app.production_connection_review as surface_module

        monkeypatch.setattr(surface_module, "review_store_client", lambda: None)
        return reviews, surface, lengths, locations

    def test_the_recorded_revision_is_the_instances_own(self, monkeypatch):
        reviews, surface, _lengths, _locations = self._wire(monkeypatch)

        iso = surface.recorded_review_state(PROJECT, review_instance_id=ISO_INSTANCE)
        assy = surface.recorded_review_state(PROJECT, review_instance_id=ASSY_INSTANCE)

        assert iso.latest_revision == 2
        assert assy.latest_revision == 0, (
            "the ASSY review is at revision 0; the ISO review's two later revisions are not "
            "its history"
        )
        assert [r for r in reviews.asked if r[0] == "state"] == [
            ("state", ISO_INSTANCE), ("state", ASSY_INSTANCE),
        ]

    def test_the_unnamed_read_is_unchanged_and_still_sees_the_project(self, monkeypatch):
        reviews, surface, _lengths, _locations = self._wire(monkeypatch)
        assert surface.recorded_review_state(PROJECT).latest_revision == 2
        assert reviews.asked[-1] == ("state", None)

    def test_the_reviewed_lengths_are_the_instances_own(self, monkeypatch):
        reviews, _surface, lengths, _locations = self._wire(monkeypatch)
        lengths.reviewed_lengths_for_project(PROJECT, review_instance_id=ASSY_INSTANCE)
        assert ("state", ASSY_INSTANCE) in reviews.asked
        assert ("state", None) not in reviews.asked, (
            "a scoped read that also performed an unscoped one is the leak, not the fix"
        )

    def test_the_connection_locations_are_the_instances_own(self, monkeypatch):
        reviews, _surface, _lengths, locations = self._wire(monkeypatch)
        locations.connection_locations_for_project(PROJECT, review_instance_id=ASSY_INSTANCE)
        assert ("state", ASSY_INSTANCE) in reviews.asked
        assert ("state", None) not in reviews.asked

    def test_every_reader_that_reports_an_absence_asks_at_the_same_scope(self, monkeypatch):
        """The header read that tells "nothing recorded" from "unreadable" is scoped too, so
        the two readings cannot describe different chains."""
        reviews, _surface, lengths, locations = self._wire(monkeypatch)
        lengths.reviewed_lengths_for_project(PROJECT, review_instance_id=ISO_INSTANCE)
        locations.connection_locations_for_project(PROJECT, review_instance_id=ISO_INSTANCE)
        assert all(asked[1] == ISO_INSTANCE for asked in reviews.asked), reviews.asked

    def test_the_three_readers_take_the_scope_as_an_optional_keyword(self):
        import inspect

        for function in (recorded_review_state, reviewed_lengths_for_project,
                         connection_locations_for_project):
            parameter = inspect.signature(function).parameters.get("review_instance_id")
            assert parameter is not None, function.__name__
            assert parameter.default is None, (
                f"{function.__name__} must default to the project-scoped read, which is what "
                "every unnamed caller already gets"
            )
            assert parameter.kind is inspect.Parameter.KEYWORD_ONLY, function.__name__


# ======================================================================================
# C. THE ROUTE — the scope follows the ownership check, and a refusal is stated.
# ======================================================================================
class TestTheRouteScope:
    """The route's scope helper, driven directly.

    It is called with the answer of the ownership check and nothing else, so driving it is
    driving the whole of what the route does with a document. The status mapping is asserted
    here rather than through an HTTP client because a client would have to reproduce the
    suite's token harness to reach the three lines under test; the route body's ORDER — that
    ownership precedes the scope, which precedes the composition — is pinned separately by
    `test_the_scope_helper_follows_the_ownership_check_in_the_route_source` and by the
    route's own source fence in the review-surface suite.
    """

    def _helper(self, production, monkeypatch, *, resolved):
        def _resolve(project_id, *, document_id=None):
            if isinstance(resolved, Exception):
                raise resolved
            return resolved

        monkeypatch.setattr(production.main, "review_instance_for_read", _resolve)
        return production.main._review_instance_scope

    def test_an_unnamed_request_names_no_instance(self, production, monkeypatch):
        """The helper passes `None` through. The property that an unnamed request reaches no
        registry at all lives in `review_instance_for_read` — asserted in section A — and is
        not restated here."""
        helper = self._helper(production, monkeypatch, resolved=None)
        assert helper(PROJECT, None) is None

    def test_a_named_document_is_passed_through_as_its_instance(self, production, monkeypatch):
        helper = self._helper(production, monkeypatch, resolved="instance-a")
        assert helper(PROJECT, ASSY) == "instance-a"

    def test_an_unresolvable_scope_is_a_conflict_not_a_fallback(self, production, monkeypatch):
        from fastapi import HTTPException

        helper = self._helper(
            production, monkeypatch,
            resolved=ReviewInstanceRefused(
                "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE", "the picture is not stated"
            ),
        )
        with pytest.raises(HTTPException) as raised:
            helper(PROJECT, ASSY)
        assert raised.value.status_code == 409, (
            "a state of the project is a conflict; it is never a fallback to the project head"
        )
        assert "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE" in str(raised.value.detail)

    def test_an_absent_registry_is_a_deployment_failure(self, production, monkeypatch):
        from fastapi import HTTPException

        helper = self._helper(
            production, monkeypatch,
            resolved=ReviewInstanceRefused(
                registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE, "absent"
            ),
        )
        with pytest.raises(HTTPException) as raised:
            helper(PROJECT, ASSY)
        assert raised.value.status_code == 503, raised.value.detail


# ======================================================================================
# D. THE SHAPE OF THE CHANGE — no write, no creation, no new route.
# ======================================================================================
class TestTheChangeIsReadOnly:
    def test_the_read_surface_creates_no_instance_and_writes_nothing(self):
        """Read against the CODE, not the prose: this module's docstrings explain what it does
        not do, and one of them names the writer to do so."""
        import ast
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "app" / "production_connection_review.py"
        source = path.read_text()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module,
                                 ast.ClassDef)):
                body = getattr(node, "body", None)
                if body and isinstance(body[0], ast.Expr) and isinstance(
                    body[0].value, ast.Constant
                ) and isinstance(body[0].value.value, str):
                    body.pop(0)          # drop the docstring
        code = ast.unparse(tree)

        resolver = code[code.index("def review_instance_for_read("):]
        assert "may_create=False" in resolver
        for absent in ("ensure_instance_for_document", "persist_review_snapshot",
                       "record_project_review", ".insert(", "record_member", "decision_kind"):
            assert absent not in code, absent

    def test_no_route_was_added_and_no_route_changed_its_method(self):
        from app.main import app

        routes = {
            (tuple(sorted(route.methods)) if getattr(route, "methods", None) else (),
             route.path)
            for route in app.routes
            if getattr(route, "path", "").startswith("/production/review")
        }
        assert (("GET",), "/production/review/{project_id}/review") in routes
        assert (("GET",), "/production/review/{project_id}/workflow") in routes
        assert len([path for _m, path in routes if path.endswith("/review")]) == 1

    def test_the_scope_helper_follows_the_ownership_check_in_the_route_source(self):
        import inspect

        from app.main import production_review_read, production_workflow_review

        for route in (production_workflow_review, production_review_read):
            source = inspect.getsource(route)
            assert source.index("_authorized_project") < source.index("_review_document_scope")
            assert source.index("_review_document_scope") < source.index(
                "_review_instance_scope"
            ), "a document must be verified as this project's BEFORE it becomes an instance"
