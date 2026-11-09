"""MILESTONE — EXPLICIT-ONLY ASSEMBLY MEMBERSHIP.

WHAT THIS PROVES
================
`app.cad_engine.assembly_membership.assembly_membership` classifies a fabrication mark's
membership in an assembly as EXPLICIT ONLY when a source statement says so, and otherwise
UNRESOLVED with a reason — never from co-location, a similar member, a nearby label or a GA
location. A failed or unreadable extraction is NOT read as evidence of absence.

`app.production_reviewer_evidence` exposes the source-stated assembly per member, VERBATIM, on the
read-only authenticated evidence surface, and the surface stays GET-only.

FIXTURES ARE SYNTHETIC. The marks and the assembly name here are TEST values; the audit's
041/043/A006 relationship is NOT claimed to be verified (the Sarsfield source set is unavailable in
this environment).
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://assembly-membership.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "assembly-membership-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_CONFLICTING_ASSEMBLY,
    MEMBERSHIP_EXPLICIT_STATEMENT,
    MEMBERSHIP_MARK_NOT_FOUND,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
    MEMBERSHIP_NO_CAPTURE,
    MEMBERSHIP_UNREADABLE_EXTRACTION,
    assembly_membership,
)

MARK = "041"                       # a SYNTHETIC mark, not a verified Sarsfield identity
ASSEMBLY = "A006"


def _page(page_number=1, drawing="003", *, parse_failed=False, members=()):
    return {"page_number": page_number, "drawing_number": drawing, "parse_failed": parse_failed,
            "raw_members": list(members)}


def _member(mark=MARK, *, assembly_reference=None, section="89x6 SHS"):
    row = {"mark": mark, "section": section, "length_mm": 1200.0}
    if assembly_reference is not None:
        row["assembly_reference"] = assembly_reference
    return row


# ======================================================================================
# 1. The one positive result — an explicit source statement.
# ======================================================================================
class TestExplicit:
    def test_an_explicit_schedule_entry_is_explicit(self):
        pages = [_page(5, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        result = assembly_membership(MARK, ASSEMBLY, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_EXPLICIT and result.explicit is True
        assert result.reason == MEMBERSHIP_EXPLICIT_STATEMENT
        assert result.provenance == ("drawing A006 page 5",)

    def test_the_explicit_statement_is_repeated_across_pages_once(self):
        pages = [_page(1, "A006", members=[_member(assembly_reference=ASSEMBLY)]),
                 _page(2, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        result = assembly_membership(MARK, ASSEMBLY, pages)
        assert result.explicit and len(result.provenance) == 2


# ======================================================================================
# 2. Everything else is UNRESOLVED — with a reason, never a confident guess.
# ======================================================================================
class TestUnresolved:
    def test_a_mark_merely_colocated_with_the_assembly_is_not_membership(self):
        """The assembly number and the mark appear on the SAME page, but no row states the link."""
        pages = [_page(2, "GA2002", members=[_member(), _member(mark="A006", section="note")])]
        result = assembly_membership(MARK, ASSEMBLY, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_a_missing_assembly_reference_is_unresolved(self):
        result = assembly_membership(MARK, ASSEMBLY, [_page(members=[_member()])])
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_a_mark_not_found_at_all_is_unresolved(self):
        result = assembly_membership(MARK, ASSEMBLY, [_page(members=[_member(mark="054X")])])
        assert result.reason == MEMBERSHIP_MARK_NOT_FOUND

    def test_no_captures_is_unresolved_not_absence(self):
        assert assembly_membership(MARK, ASSEMBLY, []) .reason == MEMBERSHIP_NO_CAPTURE
        assert assembly_membership(MARK, ASSEMBLY, None).reason == MEMBERSHIP_NO_CAPTURE

    def test_a_row_naming_a_different_assembly_conflicts(self):
        pages = [_page(members=[_member(assembly_reference="A007")])]
        result = assembly_membership(MARK, ASSEMBLY, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY

    def test_an_explicit_statement_with_a_contradicting_row_is_not_confident(self):
        pages = [_page(1, "A006", members=[_member(assembly_reference=ASSEMBLY)]),
                 _page(2, "A007", members=[_member(assembly_reference="A007")])]
        assert assembly_membership(MARK, ASSEMBLY, pages).reason == MEMBERSHIP_CONFLICTING_ASSEMBLY

    def test_a_failed_extraction_is_not_evidence_of_absence(self):
        pages = [_page(parse_failed=True, members=[])]
        result = assembly_membership(MARK, ASSEMBLY, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_UNREADABLE_EXTRACTION

    def test_an_explicit_statement_still_wins_over_an_unreadable_page(self):
        pages = [_page(1, "A006", members=[_member(assembly_reference=ASSEMBLY)]),
                 _page(2, parse_failed=True)]
        assert assembly_membership(MARK, ASSEMBLY, pages).explicit is True


# ======================================================================================
# 3. Compatibility and input guards.
# ======================================================================================
class TestCompatibility:
    def test_an_old_capture_with_no_assembly_field_is_unresolved_not_a_crash(self):
        old = {"page_number": 1, "drawing_number": "001",
               "raw_members": [{"mark": MARK, "section": "89x6 SHS", "length_mm": 1200.0}]}
        result = assembly_membership(MARK, ASSEMBLY, [old])
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_a_pageextraction_object_is_accepted_as_well_as_a_mapping(self):
        import dataclasses

        from app.ai_analysis.pdf_vision_analyzer import PageExtraction

        page = PageExtraction(page_number=5, drawing_number="A006",
                              raw_members=[_member(assembly_reference=ASSEMBLY)])
        assert assembly_membership(MARK, ASSEMBLY, [page]).explicit is True
        assert dataclasses.is_dataclass(page)

    @pytest.mark.parametrize("bad", ["", "  ", None, 5])
    def test_a_blank_mark_or_assembly_is_refused(self, bad):
        with pytest.raises(ValueError):
            assembly_membership(bad, ASSEMBLY, [])
        with pytest.raises(ValueError):
            assembly_membership(MARK, bad, [])


# ======================================================================================
# 4. The read-only reviewer surface exposes the source-stated assembly.
# ======================================================================================
class TestTheReviewerSurface:
    def _member_evidence(self, assembly_reference):
        from app.production_reviewer_evidence import MemberEvidence

        return MemberEvidence(mark=MARK, section_token="89x6 SHS", source_drawing="A006",
                              source_page=5, length_mm=1200.0, catalogue_name=None,
                              resolution="NONE", alternative_name=None, remedy="REVIEW",
                              placement_blocked=False, notes=(), assembly_reference=assembly_reference)

    def test_the_member_carries_the_source_stated_assembly_verbatim(self):
        from app.production_reviewer_evidence import MemberEvidence

        assert "assembly_reference" in {f.name for f in __import__("dataclasses").fields(MemberEvidence)}
        assert self._member_evidence("A006").assembly_reference == "A006"

    def test_the_render_shows_the_assembly_or_not_stated(self):
        from app.review_ui import render

        shown = "".join(render._member_evidence_rows([self._member_evidence("A006")]))
        assert "A006" in shown
        absent = "".join(render._member_evidence_rows([self._member_evidence(None)]))
        assert "not stated" in absent

    def test_the_evidence_route_is_read_only_get(self):
        from app.main import app

        methods = [tuple(sorted(r.methods)) for r in app.routes
                   if getattr(r, "path", None) == "/production/review/{project_id}/evidence"]
        assert methods == [("GET",)]


# ======================================================================================
# 5. ALL-PAGES reconciliation (the resolver used per member over EVERY capture).
# ======================================================================================
def _across(mark, pages, **kw):
    from app.cad_engine.assembly_membership import assembly_membership_across_pages

    return assembly_membership_across_pages(mark, pages, **kw)


class TestAcrossPages:
    def test_a_statement_on_a_later_page_is_preserved(self):
        pages = [_page(1, "GA2002", members=[_member()]),          # first occurrence: no reference
                 _page(9, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        result = _across(MARK, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_EXPLICIT and result.explicit is True
        assert result.assembly_reference == ASSEMBLY
        assert result.provenance == ("drawing A006 page 9",)

    def test_consistent_statements_preserve_every_page(self):
        pages = [_page(9, "A006", members=[_member(assembly_reference=ASSEMBLY)]),
                 _page(10, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        result = _across(MARK, pages)
        assert result.explicit and result.provenance == ("drawing A006 page 9", "drawing A006 page 10")

    def test_the_provenance_names_the_revision_when_the_page_states_one(self):
        page = _page(9, "A006", members=[_member(assembly_reference=ASSEMBLY)])
        page["revision"] = "2"
        assert _across(MARK, [page]).provenance == ("drawing A006 page 9 revision 2",)

    def test_a_mark_co_located_with_an_assembly_stays_unresolved(self):
        pages = [_page(2, "GA2002", members=[_member(), _member(mark="A006")])]
        result = _across(MARK, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE and result.assembly_reference is None

    def test_two_different_assemblies_are_never_resolved_to_one(self):
        pages = [_page(1, "A006", members=[_member(assembly_reference="A006")]),
                 _page(2, "A007", members=[_member(assembly_reference="A007")])]
        result = _across(MARK, pages)
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY and result.assembly_reference is None

    def test_no_stated_reference_uses_the_resolvers_own_absence_reason(self):
        assert _across(MARK, [_page(members=[_member()])]).reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE
        assert _across(MARK, [_page(members=[_member(mark="054X")])]).reason == MEMBERSHIP_MARK_NOT_FOUND
        assert _across(MARK, [_page(parse_failed=True)]).reason == MEMBERSHIP_UNREADABLE_EXTRACTION
        assert _across(MARK, []).reason == MEMBERSHIP_NO_CAPTURE

    def test_a_failed_page_does_not_become_absence(self):
        pages = [_page(5, parse_failed=True)]
        result = _across(MARK, pages)
        assert result.reason == MEMBERSHIP_UNREADABLE_EXTRACTION and result.assembly_reference is None

    def test_a_requested_assembly_is_tested_directly(self):
        pages = [_page(1, "A006", members=[_member(assembly_reference="A006")])]
        assert _across(MARK, pages, requested_assembly="A006").explicit is True
        other = _across(MARK, pages, requested_assembly="A007")
        assert other.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert other.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY

    def test_stated_references_are_distinct_and_in_page_order(self):
        from app.cad_engine.assembly_membership import stated_references

        pages = [_page(1, members=[_member(assembly_reference="A006")]),
                 _page(2, members=[_member(assembly_reference="A006")]),
                 _page(3, members=[_member(assembly_reference="A007")])]
        assert stated_references(MARK, pages) == ("A006", "A007")


# ======================================================================================
# 6. The reviewer page shows the all-pages reconciliation (later page -> render).
# ======================================================================================
def _finding(mark=MARK, **overrides):
    from app.validation.member_readiness import MemberReadinessFinding

    fields = dict(mark=mark, section_token="89x6 SHS", length_mm=1200.0, source_page=1,
                  source_drawing="A006", analysis_run_id=None, catalogue_name=None,
                  resolution="NONE", alternative_name=None, category=None, review_status=None,
                  adapter_admitted=False, adapter_refusal=None, geometry_built=False,
                  geometry_length_mm=None, geometry_refusal=None, remedy="MEMBER_REVIEW_REQUIRED",
                  drawing_blockers=(), notes=())
    fields.update(overrides)
    return MemberReadinessFinding(**fields)


class TestTheReviewerWiring:
    def test_a_later_page_statement_reaches_the_member_row(self):
        from app.production_reviewer_evidence import _member_evidence
        from app.review_ui import render

        pages = [_page(1, "GA2002", members=[_member()]),
                 _page(9, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        member = _member_evidence(_finding(), {"source_drawing": "GA2002"},
                                  membership=_across(MARK, pages))
        assert member.assembly_state == ASSEMBLY_MEMBERSHIP_EXPLICIT
        assert member.assembly_reference == ASSEMBLY
        assert member.assembly_provenance == ("drawing A006 page 9",)
        html = "".join(render._member_evidence_rows([member]))
        assert ASSEMBLY in html and "EXPLICIT" in html and "page 9" in html

    def test_a_ga_only_member_shows_unresolved_with_its_reason(self):
        from app.production_reviewer_evidence import _member_evidence
        from app.review_ui import render

        member = _member_evidence(_finding(), {"source_drawing": "GA2002"},
                                  membership=_across(MARK, [_page(2, "GA2002", members=[_member()])]))
        assert member.assembly_state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        html = "".join(render._member_evidence_rows([member]))
        assert "UNRESOLVED" in html and MEMBERSHIP_NO_ASSEMBLY_REFERENCE in html
        assert "not stated" in html

    def test_without_a_membership_the_row_defaults_to_unresolved(self):
        from app.production_reviewer_evidence import _member_evidence
        from app.review_ui import render

        member = _member_evidence(_finding(), {"source_drawing": "GA2002"})
        assert member.assembly_state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert member.assembly_provenance == ()
        assert "UNRESOLVED" in "".join(render._member_evidence_rows([member]))

    def test_the_first_occurrence_member_consolidation_is_unchanged_for_other_fields(self):
        """The membership is computed over ALL pages, but the member's OWN fields keep the
        pipeline's first-occurrence rule (a later page does not overwrite the section)."""
        from app.production_reviewer_evidence import _source_members

        pages = [_page(1, "001", members=[{"mark": MARK, "section": "89x6 SHS", "length_mm": 1200.0}]),
                 _page(9, "A006", members=[{"mark": MARK, "section": "DIFFERENT", "length_mm": 999.0,
                                            "assembly_reference": ASSEMBLY}])]
        sources = _source_members(pages)
        assert sources[MARK]["section"] == "89x6 SHS" and sources[MARK]["length_mm"] == 1200.0


# ======================================================================================
# 7. The REQUESTED-assembly view (asked of one assembly, over every capture).
# ======================================================================================
def _section(assembly, pages, marks=(MARK, "054X")):
    from app.production_reviewer_evidence import _assembly_membership_evidence

    return _assembly_membership_evidence(assembly, pages, marks)


def _render_section(view):
    from app.production_reviewer_evidence import ProvenanceStatement, ReviewerEvidence
    from app.review_ui import render

    evidence = ReviewerEvidence(
        project_id="P", document_id=None, refusal_code="", refusal_detail="", identity=(),
        coverage=(), provenance=ProvenanceStatement(source_kind=None, identity_status=None,
                                                    reference_data_digest=None, statement="(none)",
                                                    missing=()),
        connections=(), limitations=(), assembly_membership=view)
    return render.render_reviewer_evidence_page(evidence)


class TestTheRequestedAssemblyView:
    def test_an_explicit_membership_is_shown_with_its_provenance(self):
        pages = [_page(9, "A006", members=[_member(assembly_reference=ASSEMBLY)])]
        view = _section(ASSEMBLY, pages)
        assert view.explicit_marks == (MARK,) and MARK not in view.unresolved_marks
        explicit = next(m for m in view.members if m.mark == MARK)
        assert explicit.state == ASSEMBLY_MEMBERSHIP_EXPLICIT
        assert explicit.provenance == ("drawing A006 page 9",)
        assert explicit.observed_references == (ASSEMBLY,)          # what the source states
        html = _render_section(view)
        assert "Assembly membership" in html and "EXPLICIT" in html and "page 9" in html

    def test_requested_and_observed_are_distinct_columns(self):
        html = _render_section(_section(ASSEMBLY, [_page(members=[_member()])]))
        assert "Requested assembly" in html and "Observed (source)" in html
        assert "not stated" in html                                 # the observed reference is absent

    def test_a_ga_only_mark_is_unresolved(self):
        pages = [_page(2, "GA2002", members=[_member(), _member(mark="A006")])]
        view = _section(ASSEMBLY, pages)
        assert view.explicit_marks == () and view.unresolved_marks == (MARK, "054X")
        entry = next(m for m in view.members if m.mark == MARK)
        assert entry.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE
        assert MEMBERSHIP_NO_ASSEMBLY_REFERENCE in _render_section(view)

    def test_conflicting_references_stay_unresolved(self):
        pages = [_page(1, "A007", members=[_member(assembly_reference="A007")])]
        entry = next(m for m in _section(ASSEMBLY, pages).members if m.mark == MARK)
        assert entry.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert entry.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY
        assert entry.observed_references == ("A007",)

    def test_a_failed_page_is_not_reported_as_absence(self):
        entry = next(m for m in _section(ASSEMBLY, [_page(parse_failed=True)]).members
                     if m.mark == MARK)
        assert entry.reason == MEMBERSHIP_UNREADABLE_EXTRACTION

    def test_an_assembly_with_no_evidence_is_not_a_verified_empty_assembly(self):
        view = _section(ASSEMBLY, [_page(members=[_member()])])
        assert view.explicit_marks == ()
        assert "NOT a verified empty assembly" in view.note
        assert "NOT a verified empty assembly" in _render_section(view)

    def test_an_empty_capture_set_is_stated_not_claimed_empty(self):
        view = _section(ASSEMBLY, [], marks=())
        assert view.members == () and "NOT a verified empty assembly" in view.note

    def test_a_requested_assembly_is_not_proof_on_its_own(self):
        """Passing the assembly name to a mark with NO source statement is not membership."""
        view = _section(ASSEMBLY, [_page(members=[_member()])])
        assert all(m.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED for m in view.members)

    def test_the_section_is_absent_unless_an_assembly_is_requested(self):
        from app.production_reviewer_evidence import ProvenanceStatement, ReviewerEvidence
        from app.review_ui import render

        evidence = ReviewerEvidence(
            project_id="P", document_id=None, refusal_code="", refusal_detail="", identity=(),
            coverage=(), provenance=ProvenanceStatement(source_kind=None, identity_status=None,
                                                        reference_data_digest=None, statement="(none)",
                                                        missing=()),
            connections=(), limitations=())
        assert evidence.assembly_membership is None
        assert "Assembly membership" not in render.render_reviewer_evidence_page(evidence)

    def test_the_evidence_route_stays_get_only_and_accepts_the_assembly_query(self):
        import inspect

        from app.main import app

        route = next(r for r in app.routes
                     if getattr(r, "path", None) == "/production/review/{project_id}/evidence")
        assert tuple(sorted(route.methods)) == ("GET",)
        assert "assembly" in inspect.signature(route.endpoint).parameters
