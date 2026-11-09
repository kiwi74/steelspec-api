"""J63B — the READ-ONLY reviewer evidence surface, proved over the genuine Selby reading.

WHAT THIS FILE IS

The proof for one additive, read-only page:

    GET /production/review/{project_id}/evidence

over the four Selby Square VIEW B-B members (`005`, `PL018`, `PL032`, `PL025`): their raw
section tokens, the page they were read from, their lengths, the catalogue's answer, the
identity resolution and the readiness diagnostic — beside the connection's own review
requirements. It is the surface the section-reference audit asked for so that a human can
see WHAT SteelSpec knows and WHERE it came from before any drawing is attempted.

WHAT IS REAL, AND WHAT IS DOUBLED

    REAL      the composition (`build_reviewer_evidence`), J24A's reconstruction over the
              GENUINE 32-page Selby capture (J23's own loaders, reused verbatim through
              `j24a`), the 7AK/7AM contract and view, `member_readiness`'s own findings,
              and the renderer.

    DOUBLED   the database (J24A's own `_selby_store`) and the section matcher — the two
              stages no offline test can perform. The matcher double answers EXACTLY the
              live catalogue's own confirmed outcomes for these tokens and nothing else:
              `310UB40` by the ".0"..".9" fallback to `310UB40.4`, the three PL tokens with
              no answer at all, and `250x12FL` exactly.

THE CLAIMS THAT ARE CHECKED, NOT ASSERTED

  * READ-ONLY: the module imports no writer and names no write method (AST);
  * MEMBER READINESS STAYS DIAGNOSTIC-ONLY: the module imports no gate, no dispatcher and
    no artifact writer, and consumes no remedy to advance anything;
  * NO INVENTION: every member token, length and page is the capture's own; every
    requirement is an existing contract task's own; a field the record does not state is
    absent;
  * NOT FABRICATION-READY: 310UB40 resolves only by substitution and the three PL tokens
    have no catalogue answer, so the page shows review required — it never resolves them.
"""
from __future__ import annotations

import ast
import os
import types

# `app.config` reads these at IMPORT time, so they are set before anything under `app` is
# imported — the same per-file placeholder pattern the other offline tests use
# (`test_member_readiness_preflight`, `test_real_world_l1/l8/l12/l14/l19/l32/l37`). In a
# full-suite run the alphabetically-first setter wins and every other `setdefault` is a
# no-op, so this file's own value never leaks into a sibling.
os.environ.setdefault("SUPABASE_URL", "https://j63b-evidence.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63b-placeholder-not-a-credential")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.production_reviewer_evidence as evidence  # noqa: E402
from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    RESOLUTION_SUFFIX_FALLBACK,
    SectionMatch,
)
from tests import test_real_world_j20_connection_review_persistence_gap as j20  # noqa: E402
from tests import test_real_world_j24a_revision_zero_producer as j24a  # noqa: E402

REPO = j24a.REPO
MODULE_PATH = REPO / "app" / "production_reviewer_evidence.py"
MAIN_PATH = REPO / "app" / "main.py"

EVIDENCE_ROUTE = "/production/review/{project_id}/evidence"
PROJECT_ID = j24a.SELBY_PROJECT

#: The four members the drawing's VIEW B-B names, in the capture's own order.
BB_MARKS = ("005", "PL018", "PL032", "PL025")
#: What the live catalogue confirmed for each — the audit's own findings, reproduced by the
#: matcher double below and asserted here rather than assumed.
EXPECTED_SECTION_TOKENS = {
    "005": "310UB40", "PL018": "160x10PL", "PL032": "165x10PL", "PL025": "81x10PL",
}
EXPECTED_LENGTHS = {"005": 5017, "PL018": 298, "PL032": 304, "PL025": 80}

#: The module must not name any of these — a read-only surface imports no writer.
_WRITER_MODULES = (
    "app.engineering_data.repository",
    "app.supabase_client",
    "app.production_fabrication_artifact",
    "app.production_fabrication_pointer",
    "app.production_review_resolution",
    "app.cad_engine.drawing_dispatch",
    "app.cad_engine.project_workflow",
    "app.cad_engine.automation_pipeline",
)
_WRITE_METHOD_PREFIXES = (
    "insert", "update", "upsert", "delete", "persist", "record", "upload", "dispatch",
    "generate", "apply", "write", "save", "create", "resolve",
)


# ======================================================================================
# The matcher double — the live catalogue's confirmed outcomes, and nothing more.
# ======================================================================================
_LIVE_UB_SIBLING = {
    "name": "310UB40.4", "family": "UB", "depth": 304.0, "flange_width": 165.0,
    "flange_thickness": 10.2, "web_thickness": 6.1, "weight_per_metre": 40.4,
}
_LIVE_FLAT_EXACT = {"name": "250x12FL", "family": "FLAT", "width": 250.0, "thickness": 12.0}


class _ConfirmedLiveMatcher:
    """The live catalogue's own recorded behaviour for the tokens under review.

    A token whose row is named exactly as asked resolves EXACT; a token answered by a
    ".0"..".9" sibling resolves SUFFIX_FALLBACK (the one route by which the real matcher
    answers a DIFFERENT section); an unknown token resolves NONE. This is the same shape
    `tests/test_member_readiness_preflight.py` models, over the two rows the audit named.
    """

    def __init__(self):
        self.rows = {row["name"].lower(): row for row in (_LIVE_UB_SIBLING, _LIVE_FLAT_EXACT)}
        self.reference_identity = types.SimpleNamespace(
            source_kind="LIVE_SUPABASE", identity_status="UNVERSIONED",
            reference_data_digest="f" * 64,
        )

    def resolve(self, token):
        asked = str(token).strip()
        row = self.rows.get(asked.lower())
        if row is not None:
            return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                                catalogue_row=row, resolution=RESOLUTION_EXACT)
        for digit in range(10):
            sibling = self.rows.get(f"{asked.lower()}.{digit}")
            if sibling is not None:
                return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                                    catalogue_row=sibling,
                                    resolution=RESOLUTION_SUFFIX_FALLBACK)
        return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                            catalogue_row=None, resolution=RESOLUTION_NONE)

    def match(self, token):
        return self.resolve(token).catalogue_row


def _no_recorded_review():
    """The review state of a project with no recorded snapshot — the ordinary case."""
    return types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(), snapshot=None)


@pytest.fixture(scope="module")
def selby_evidence():
    store = j24a._selby_store()
    built = evidence.build_reviewer_evidence(
        PROJECT_ID, section_matcher=_ConfirmedLiveMatcher(), repository=store,
        recorded_state=_no_recorded_review(),
    )
    return built, store


def _bb_connection(view):
    matches = [c for c in view.connections if set(c.member_marks) == set(BB_MARKS)]
    assert len(matches) == 1, [c.member_marks for c in matches]
    return matches[0]


# ======================================================================================
# A. READ-ONLY BY CONSTRUCTION — over the module's own source, not a promise.
# ======================================================================================
def _imported_modules(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _called_attribute_names(tree):
    return {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }


class TestReadOnlyByConstruction:
    def test_the_module_imports_no_writer(self):
        source = MODULE_PATH.read_text()
        imported = _imported_modules(ast.parse(source))
        offending = sorted(name for name in _WRITER_MODULES if name in imported)
        assert offending == [], offending

    def test_the_module_names_no_write_method(self):
        tree = ast.parse(MODULE_PATH.read_text())
        called = _called_attribute_names(tree)
        offending = sorted(
            name for name in called
            if any(name.startswith(prefix) for prefix in _WRITE_METHOD_PREFIXES)
        )
        assert offending == [], offending

    def test_the_module_registers_no_route_of_its_own(self):
        """The surface is registered by `app.main`; this module composes and renders, so it
        names no application and declares no route decorator."""
        source = MODULE_PATH.read_text()
        imported = _imported_modules(ast.parse(source))
        assert "app.main" not in imported
        assert "@app." not in source and "APIRouter" not in source

    def test_member_readiness_stays_diagnostic_only(self):
        """No gate, no dispatcher, no artifact writer is imported or called: the readiness
        remedy is rendered, never consumed to advance the workflow."""
        imported = _imported_modules(ast.parse(MODULE_PATH.read_text()))
        forbidden = (
            "app.cad_engine.automation_gate",
            "app.cad_engine.fabrication_output_gate",
            "app.cad_engine.drawing_dispatch",
            "app.cad_engine.production_acceptance",
            "app.production_review_resolution",
        )
        assert sorted(name for name in forbidden if name in imported) == []

    def test_the_production_route_is_a_viewer(self):
        """`main.py`'s route authorizes first and composes nothing else — the writer
        vocabulary of the other routes (`expected_revision`, `resolutions`) is absent."""
        source = MAIN_PATH.read_text()
        start = source.index("def production_reviewer_evidence")
        body = source[start:start + 800]
        assert "_authorized_project(project_id, reviewer)" in body
        assert "render_reviewer_evidence(build_reviewer_evidence(project_id))" in body
        assert "expected_revision" not in body and "resolutions" not in body


# ======================================================================================
# B. THE ROUTE — declared, GET-only, frozen, and behind the existing credential.
# ======================================================================================
class TestTheRoute:
    def test_the_route_is_declared_get_only_and_frozen(self):
        from app.main import app

        methods = [
            tuple(sorted(route.methods))
            for route in app.routes if getattr(route, "path", None) == EVIDENCE_ROUTE
        ]
        assert methods == [("GET",)], methods
        assert (("GET",), EVIDENCE_ROUTE) in j20.FROZEN_ROUTES

    def test_the_route_requires_the_existing_credential(self):
        """No token -> 401, before any project is read. The surface reuses J19's own
        authentication rather than inventing a second one."""
        from app.main import app

        response = TestClient(app).get(f"/production/review/{PROJECT_ID}/evidence")
        assert response.status_code == 401

    def test_the_route_names_none_of_the_forbidden_vocabulary(self):
        forbidden = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        assert not [word for word in forbidden if word in EVIDENCE_ROUTE.lower()]

    def test_the_route_renders_the_real_composition(self, monkeypatch):
        """The authorized path, end to end through `main`'s own route function: the
        authorization guard is the only thing stood in for (the JWT harness is J19's and is
        not rebuilt here); the composition, the matcher seam and the reader are the genuine
        ones, over the genuine Selby store."""
        import app.main as main_module
        import app.production_reviewer_evidence as evidence_module
        from app.production_connection_review import build_workflow_review as real_build

        store = j24a._selby_store()
        state = _no_recorded_review()
        monkeypatch.setattr(main_module, "_authorized_project",
                            lambda project_id, reviewer: {"id": project_id})
        monkeypatch.setattr(evidence_module, "section_matcher_for_review",
                            lambda: _ConfirmedLiveMatcher())
        monkeypatch.setattr(
            evidence_module, "build_workflow_review",
            lambda project_id, **kwargs: real_build(
                project_id, **{**kwargs, "repository": store, "recorded_state": state}),
        )
        # J63E1 added a second read (recorded section-identity decisions) through the store
        # seam. This test injects the reconstruction's store, not a decision store, so the
        # decision read is stood in for here too — the same seam the production default uses.
        monkeypatch.setattr(evidence_module, "_recorded_decisions", lambda *a, **k: ())
        monkeypatch.setattr(evidence_module, "_recorded_positions", lambda *a, **k: ())
        monkeypatch.setattr(evidence_module, "_current_frame", lambda *a, **k: None)
        html = main_module.production_reviewer_evidence(PROJECT_ID, reviewer=object())
        assert "310UB40" in html and "VIEW B-B" in html
        assert "<form" not in html


# ======================================================================================
# C. THE FOUR MEMBERS — the genuine tokens, pages and lengths, with the catalogue answer.
# ======================================================================================
class TestTheFourMembers:
    def test_the_connection_is_the_view_b_b_one(self, selby_evidence):
        view, _ = selby_evidence
        connection = _bb_connection(view)
        assert connection.detail_reference == "VIEW B-B"
        assert connection.member_marks == BB_MARKS
        assert connection.source_page == 5

    def test_each_member_carries_the_capture_token_and_length(self, selby_evidence):
        view, _ = selby_evidence
        connection = _bb_connection(view)
        members = {member.mark: member for member in connection.members}
        assert set(members) == set(BB_MARKS)
        for mark, token in EXPECTED_SECTION_TOKENS.items():
            member = members[mark]
            assert member.section_token == token, mark
            assert member.length_mm == EXPECTED_LENGTHS[mark], mark
            assert member.source_page == 5, mark

    def test_the_beam_is_a_naming_case_and_is_never_promoted(self, selby_evidence):
        """310UB40 resolves ONLY by substitution: the catalogue name is absent, the
        alternative is recorded as an alternative, and the remedy names the decision."""
        view, _ = selby_evidence
        member = {m.mark: m for m in _bb_connection(view).members}["005"]
        assert member.catalogue_name is None
        assert member.alternative_name == "310UB40.4"
        assert member.resolution == RESOLUTION_SUFFIX_FALLBACK
        assert member.remedy == "NAMING_REVIEW_REQUIRED"

    def test_the_three_plates_have_no_catalogue_answer(self, selby_evidence):
        view, _ = selby_evidence
        members = {m.mark: m for m in _bb_connection(view).members}
        for mark in ("PL018", "PL032", "PL025"):
            member = members[mark]
            assert member.catalogue_name is None, mark
            assert member.alternative_name is None, mark
            assert member.resolution == RESOLUTION_NONE, mark
            assert member.remedy == "REFERENCE_DATA_MISSING", mark

    def test_no_member_is_reported_exact_match_ready(self, selby_evidence):
        """The connection is NOT fabrication-ready on section identity, and the page says
        so: no referenced member is EXACT_MATCH_READY."""
        view, _ = selby_evidence
        for member in _bb_connection(view).members:
            assert member.remedy != "EXACT_MATCH_READY"

    def test_every_placement_is_unresolved(self, selby_evidence):
        view, _ = selby_evidence
        for member in _bb_connection(view).members:
            assert member.placement_blocked is True


# ======================================================================================
# D. THE REQUIREMENTS — captured vs missing vs recorded, from the task's own fields.
# ======================================================================================
class TestTheRequirements:
    def test_the_requirements_cover_the_audited_decisions(self, selby_evidence):
        view, _ = selby_evidence
        by_source = {"review task": set(), "member readiness diagnostic": set()}
        for requirement in _bb_connection(view).requirements:
            by_source[requirement.source].add(requirement.title)
        assert "Member placement" in by_source["member readiness diagnostic"]
        tasks = by_source["review task"]
        for title in ("Select the connection position", "Select the attachment surfaces",
                      "Provide the plate details", "Provide the connection location"):
            assert title in tasks, title

    def test_states_are_the_declared_vocabulary_and_never_invented(self, selby_evidence):
        view, _ = selby_evidence
        for requirement in _bb_connection(view).requirements:
            assert requirement.state in evidence.REQUIREMENT_STATES
            if requirement.state == evidence.REQUIREMENT_MISSING:
                assert requirement.current_value is None
                assert requirement.recorded_value is None
            if requirement.state == evidence.REQUIREMENT_CAPTURED:
                assert requirement.current_value is not None

    def test_nothing_is_recorded_at_revision_zero(self, selby_evidence):
        """No human answer exists yet: the surface shows captured AI values and missing
        requirements, but claims no resolution."""
        view, _ = selby_evidence
        for requirement in _bb_connection(view).requirements:
            assert requirement.state != evidence.REQUIREMENT_RECORDED
            assert requirement.recorded_value is None

    def test_the_member_placement_requirement_is_the_diagnostic_not_a_task(self, selby_evidence):
        view, _ = selby_evidence
        placement = [
            r for r in _bb_connection(view).requirements
            if r.title == "Member placement"
        ]
        assert len(placement) == 1
        assert placement[0].source == "member readiness diagnostic"
        assert placement[0].state == evidence.REQUIREMENT_MISSING
        assert placement[0].required is True


# ======================================================================================
# E. PROVENANCE — stated where known, absent where not.
# ======================================================================================
class TestProvenance:
    def test_the_reference_dataset_is_stated_as_unversioned(self, selby_evidence):
        view, _ = selby_evidence
        assert view.provenance.source_kind == "LIVE_SUPABASE"
        assert view.provenance.identity_status == "UNVERSIONED"
        assert view.provenance.missing == ()
        assert "UNVERSIONED" in view.provenance.statement

    def test_a_matcher_that_states_no_identity_states_none(self):
        """Absence is recorded, never filled in."""
        class _Silent:
            def match(self, token):
                return None

            def resolve(self, token):
                return SectionMatch(drawing_token=str(token), drawing_token_raw=str(token),
                                    catalogue_row=None, resolution=RESOLUTION_NONE)

        store = j24a._selby_store()
        view = evidence.build_reviewer_evidence(
            PROJECT_ID, section_matcher=_Silent(), repository=store,
            recorded_state=_no_recorded_review(),
        )
        assert view.provenance.source_kind is None
        assert set(view.provenance.missing) == {
            "source_kind", "identity_status", "reference_data_digest",
        }


# ======================================================================================
# F. THE RENDER — a viewer with no form and no control.
# ======================================================================================
class TestTheRender:
    def test_the_page_shows_the_tokens_and_no_form(self, selby_evidence):
        view, _ = selby_evidence
        html = evidence.render_reviewer_evidence(view)
        for token in EXPECTED_SECTION_TOKENS.values():
            assert token in html, token
        assert "310UB40.4" in html          # the refused alternative, shown as an alternative
        assert "NAMING_REVIEW_REQUIRED" in html
        assert "REFERENCE_DATA_MISSING" in html
        assert "<form" not in html
        assert "Member placement" in html

    def test_the_page_claims_no_fabrication_readiness(self, selby_evidence):
        view, _ = selby_evidence
        html = evidence.render_reviewer_evidence(view).lower()
        assert "fabrication" not in html
        assert "ready for fabrication" not in html


# ======================================================================================
# G. NO INVENTION — the composition reads only what it is allowed to.
# ======================================================================================
class TestNoInvention:
    def test_the_composition_makes_no_forbidden_read(self, selby_evidence):
        _, store = selby_evidence
        made = [name for name, _ in store.calls if name in j24a.FORBIDDEN_READS]
        assert made == [], made

    def test_absent_project_is_a_stated_refusal_not_a_crash(self):
        store = j24a._selby_store()
        view = evidence.build_reviewer_evidence(
            "PROJ-J63B-NOT-A-PROJECT", section_matcher=_ConfirmedLiveMatcher(),
            repository=store, recorded_state=_no_recorded_review(),
        )
        assert view.refusal_code == "PROJECT_NOT_FOUND"
        assert view.connections == ()
        assert view.limitations, "an unreconstructed reading states its limitation"

    def test_an_empty_project_id_is_refused(self):
        with pytest.raises(ValueError):
            evidence.build_reviewer_evidence("")
