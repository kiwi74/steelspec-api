"""STAGE 6B — THE PER-CONNECTION WELD EVIDENCE FIELD.

WHAT THIS PROVES
================
`FIELD_WELD_REQUIREMENT` is one more CONNECTION-addressed evidence field: the weld an
independently recorded expectation states at a connection, compared against the weld the READING
recorded for that same connection.

  * it is declared at `ADDRESS_CONNECTION_DETAIL` and REFUSED in the member-mark namespace;
  * the captured token is built from the explicit `type` and `size_mm` a reading recorded, and an
    unsupported type or an implausible size CONTRIBUTES NOTHING — never coerced into a value;
  * a matching weld AGREES, a contradictory one DISAGREES, and a stated weld the capture never
    carried is NOT_IN_CAPTURE — which says the CAPTURE lacks it and nothing about the steel;
  * no expectation is derived from a capture, and the drawing-wide default is NOT turned into a
    per-connection expectation;
  * the five statuses, the Stage 4F reasons and the qualification wording are untouched.

WHAT THIS DOES NOT CLAIM
========================
Nothing about engineering correctness, and nothing about WHERE a weld goes, how long it runs or
which faces it joins — those are human decisions this field neither represents nor infers.

READ-ONLY: no capture, external drawing, production data, credential or migration is touched, and
**no registry entry was added** — the registered Sarsfield set carries no weld expectation.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://weld-evidence.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "weld-evidence-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import (  # noqa: E402
    SARSFIELD_EXPECTATIONS,
    sarsfield_documents,
    sarsfield_resolver,
)
from app.accuracy.scorecard import SourceExpectation  # noqa: E402
from app.cad_engine.weld_requirements import (  # noqa: E402
    MAX_WELD_SIZE_MM,
    MIN_WELD_SIZE_MM,
    SUPPORTED_WELD_TYPES,
    captured_weld_token,
)
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.source_expectation_registry import registered_sets  # noqa: E402

FABS = "fabs"
STRUCTURE = "structure"
PROJECT = "P-1"


def _pages(document=FABS):
    return sarsfield_documents()[document]


def _connection(document, page_number, detail_reference):
    page = next(p for p in _pages(document) if p["page_number"] == page_number)
    return next(c for c in page["raw_connections"] if c["detail_reference"] == detail_reference)


def _status(document, page_number, detail_reference, expected, **assess_kwargs):
    """The field's status for one connection, against an INDEPENDENTLY stated expectation."""
    pages = _pages(document)
    expectation_set = eq.SourceExpectationSet(
        identity=eq.reading_identity(pages), resolver_factory=sarsfield_resolver,
        expectations=(SourceExpectation(page=page_number, mark=detail_reference,
                                        field=eq.FIELD_WELD_REQUIREMENT,
                                        expected=expected, source="recorded off the sheet"),))
    quality = eq.assess(pages, (expectation_set,), project_id=PROJECT, **assess_kwargs)
    return quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, page_number, detail_reference,
                              eq.FIELD_WELD_REQUIREMENT)


# ======================================================================================
# 1-4 — the declaration, the namespace, and the token.
# ======================================================================================
class TestTheDeclarationAndTheToken:
    def test_the_field_is_declared_at_the_connection_detail_kind(self):
        assert eq.field_address_kind(eq.FIELD_WELD_REQUIREMENT) == eq.ADDRESS_CONNECTION_DETAIL
        assert eq.FIELD_WELD_REQUIREMENT in eq.EVIDENCE_FIELDS
        assert eq.FIELD_WELD_REQUIREMENT in eq.fields_at(eq.ADDRESS_CONNECTION_DETAIL)
        assert eq.FIELD_WELD_REQUIREMENT not in eq.fields_at(eq.ADDRESS_MEMBER_MARK)

    def test_the_field_is_refused_in_the_member_mark_namespace(self):
        """A weld lives on a CONNECTION; asking a member's mark for it is the wrong kind."""
        pages = _pages()
        quality = eq.assess(pages, registered_sets(), project_id=PROJECT)
        assert quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.NOT_EVALUATED
        assert quality.reason_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.REASON_WRONG_FIELD_KIND

    def test_a_valid_type_and_size_build_one_token(self):
        assert captured_weld_token({"welds": [{"type": "fillet", "size_mm": 6}]}) == "fillet 6"
        assert captured_weld_token({"welds": [{"type": "fillet", "size_mm": 6.0}]}) == "fillet 6"

    def test_unsupported_types_and_implausible_sizes_are_refused_not_coerced(self):
        assert SUPPORTED_WELD_TYPES == ("fillet",)
        for bad in ({"type": "butt", "size_mm": 6}, {"type": None, "size_mm": 6},
                    {"type": "fillet", "size_mm": MIN_WELD_SIZE_MM - 1},
                    {"type": "fillet", "size_mm": MAX_WELD_SIZE_MM + 1},
                    {"type": "fillet", "size_mm": 0}, {"type": "fillet", "size_mm": -6},
                    {"type": "fillet", "size_mm": "6"}, {"type": "fillet", "size_mm": True},
                    {"type": "fillet"}, {"size_mm": 6}):
            assert captured_weld_token({"welds": [bad]}) is None, bad

    def test_an_unreadable_entry_does_not_hide_a_readable_one(self):
        token = captured_weld_token({"welds": [{"type": "butt", "size_mm": 8},
                                               {"type": "fillet", "size_mm": 6}]})
        assert token == "fillet 6"

    def test_several_distinct_welds_are_order_independent(self):
        one = captured_weld_token({"welds": [{"type": "fillet", "size_mm": 6},
                                             {"type": "fillet", "size_mm": 8}]})
        two = captured_weld_token({"welds": [{"type": "fillet", "size_mm": 8},
                                             {"type": "fillet", "size_mm": 6}]})
        assert one == two == "fillet 6 + fillet 8"

    def test_no_weld_entry_yields_no_token(self):
        for connection in ({"welds": []}, {"welds": None}, {}, None, "not a connection"):
            assert captured_weld_token(connection) is None, connection


# ======================================================================================
# 5-8 — the four outcomes, on the real fixtures.
# ======================================================================================
class TestTheOutcomes:
    def test_a_matching_captured_weld_agrees(self):
        assert _connection(FABS, 34, "VIEW A-A")["welds"] == [{"type": "fillet", "size_mm": 6}]
        assert _status(FABS, 34, "VIEW A-A", "fillet 6") == eq.AGREES

    def test_a_contradictory_captured_weld_disagrees(self):
        assert _status(FABS, 34, "VIEW A-A", "fillet 12") == eq.DISAGREES
        # an expectation that the source states NO weld, against a captured one, is a contradiction
        assert _status(FABS, 34, "VIEW A-A", "") == eq.DISAGREES

    def test_a_stated_weld_the_capture_never_carried_is_not_in_capture(self):
        """A connection on the S401 sheet whose reading recorded no weld at all."""
        page = next(p for p in _pages(STRUCTURE) if p["page_number"] == 12)
        bare = next(c["detail_reference"] for c in page["raw_connections"]
                    if not (c.get("welds") or ()))
        assert _status(STRUCTURE, 12, bare, "fillet 6") == eq.NOT_IN_CAPTURE

    def test_the_gap_wording_never_implies_the_weld_does_not_exist(self):
        gap = "not recorded in the capture"
        assert gap  # the field reuses the existing NOT_IN_CAPTURE wording, asserted below
        assert "NOT claimed to be absent" in eq.qualification_text(eq.NOT_IN_CAPTURE)
        assert "physical" not in eq.qualification_text(eq.NOT_IN_CAPTURE).lower()

    def test_a_missing_expectation_set_is_not_evaluated_with_the_existing_reason(self):
        alien = [{"page_number": 34, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        quality = eq.assess(alien, registered_sets(), project_id=PROJECT)
        assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW A-A",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.NOT_EVALUATED
        assert quality.reason_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW A-A",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.REASON_NO_EXPECTATION_SET

    def test_an_address_with_no_expectation_reads_not_evaluated(self):
        """The expectation is recorded at `VIEW A-A`; asking it of `VIEW B-B` finds no expectation
        at THAT address, so it is NOT_EVALUATED — never borrowed from the neighbouring detail."""
        pages = _pages()
        expectation_set = eq.SourceExpectationSet(
            identity=eq.reading_identity(pages), resolver_factory=sarsfield_resolver,
            expectations=(SourceExpectation(page=34, mark="VIEW A-A",
                                            field=eq.FIELD_WELD_REQUIREMENT,
                                            expected="fillet 6", source="recorded"),))
        quality = eq.assess(pages, (expectation_set,), project_id=PROJECT)
        assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW A-A",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.AGREES          # the control
        assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW B-B",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.NOT_EVALUATED
        assert quality.reason_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW B-B",
                                  eq.FIELD_WELD_REQUIREMENT) == eq.REASON_ADDRESS_NOT_RECORDED


# ======================================================================================
# 9-11 — no derived expectations, no drawing-wide leakage, nothing else moved.
# ======================================================================================
class TestTheBoundaries:
    def test_no_registry_entry_was_added(self):
        """Expectations are recorded, never derived: the registered sets carry NO weld field."""
        for recorded in registered_sets():
            for expectation in recorded.expectations:
                assert expectation.field != eq.FIELD_WELD_REQUIREMENT

    def test_the_drawing_wide_default_is_not_a_per_connection_expectation(self):
        """`ALL WELDS 6 mm FWAR UNO` is a requirement about a DRAWING. It appears nowhere in the
        recorded per-connection expectations, and this field has no way to express it."""
        for document, expectations in SARSFIELD_EXPECTATIONS.items():
            for expectation in expectations:
                assert expectation.field != eq.FIELD_WELD_REQUIREMENT, (document, expectation.mark)
        assert "all welds" not in repr(SARSFIELD_EXPECTATIONS).lower()

    def test_the_captured_token_is_never_used_to_manufacture_an_expectation(self):
        """`captured_weld_token` reads a CAPTURE. Nothing in the registry module calls it."""
        from pathlib import Path

        registry_source = Path("app/validation/source_expectation_registry.py").read_text()
        assert "captured_weld_token" not in registry_source

    def test_project_scope_and_the_source_document_hash_still_apply(self):
        pages = _pages()
        ident = eq.reading_identity(pages)
        scoped = eq.SourceExpectationSet(
            identity=ident, resolver_factory=sarsfield_resolver, project_id="P-1",
            source_document_sha256="a" * 64,
            expectations=(SourceExpectation(page=34, mark="VIEW A-A",
                                            field=eq.FIELD_WELD_REQUIREMENT,
                                            expected="fillet 6", source="recorded"),))
        for kwargs, expected in (({"project_id": "P-1", "document_sha256": "a" * 64}, eq.AGREES),
                                 ({"project_id": "P-2", "document_sha256": "a" * 64},
                                  eq.NOT_EVALUATED),
                                 ({"project_id": "P-1", "document_sha256": "b" * 64},
                                  eq.NOT_EVALUATED),
                                 ({"project_id": "P-1"}, eq.NOT_EVALUATED)):
            quality = eq.assess(pages, (scoped,), **kwargs)
            assert quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "VIEW A-A",
                                      eq.FIELD_WELD_REQUIREMENT) == expected, kwargs

    def test_the_five_statuses_reasons_and_wording_are_unchanged(self):
        assert eq.EVIDENCE_STATUSES == (eq.AGREES, eq.DISAGREES, eq.UNRESOLVED,
                                        eq.NOT_IN_CAPTURE, eq.NOT_EVALUATED)
        assert eq.REASONS == (eq.REASON_NONE, eq.REASON_NO_EXPECTATION_SET,
                              eq.REASON_ADDRESS_NOT_RECORDED, eq.REASON_IDENTITY_MISSING,
                              eq.REASON_WRONG_FIELD_KIND, eq.REASON_EVIDENCE_UNAVAILABLE)
        assert "not a guarantee of engineering correctness" in eq.qualification_text(eq.AGREES)

    def test_the_field_has_a_human_label_for_the_report(self):
        from app.report import pdf_generator

        assert pdf_generator._EVIDENCE_FIELD_LABEL[eq.FIELD_WELD_REQUIREMENT]


# ======================================================================================
# 12 (STAGE 6D) — the PDF's weld specification row carries its evidence status.
# ======================================================================================
def _card_text(connection, quality) -> str:
    """The connection card, rendered to a real PDF and read back as text — offline."""
    from io import BytesIO

    from pypdf import PdfReader
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate

    from app.report import pdf_generator

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(
        pdf_generator._connection_card(connection, 1, pdf_generator._styles(), quality=quality))
    text = "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(buffer.getvalue())).pages)
    return " ".join(text.split())


def _quality(**statuses):
    from app.accuracy.scorecard import ExpectationOutcome, SourceExpectation

    return eq.EvidenceQuality(identity="i", evaluated=True, outcomes=tuple(
        ExpectationOutcome(SourceExpectation(page=5, mark="VIEW A-A", field=field,
                                             expected=None, source="recorded off the sheet"),
                           None, status)
        for field, status in statuses.items()))


def _weld_card():
    return {"connection_type": "welded", "source_page": 5, "detail_reference": "VIEW A-A",
            "description": None, "connection_members": [],
            "bolt_groups": [{"quantity": 2, "bolt_size": "M16", "bolt_grade": "8.8"}],
            "connection_plates": [], "weld_details": [{"weld_type": "fillet", "size": 6}]}


class TestThePdfWeldRowIsQualified:
    def test_a_matching_weld_is_qualified_like_its_siblings(self):
        text = _card_text(_weld_card(), _quality(**{eq.FIELD_BOLT_SIZES: eq.AGREES,
                                                    eq.FIELD_WELD_REQUIREMENT: eq.AGREES}))
        # BOTH assessed rows carry a tag, drawn from the one vocabulary.
        # the card text is whitespace-collapsed, so one space before the tag
        assert f"2× M16 Gr8.8 [{eq.qualification(eq.AGREES)}]" in text
        assert f"Fillet weld, 6mm [{eq.qualification(eq.AGREES)}]" in text

    def test_a_contradictory_weld_is_visibly_marked_as_a_disagreement(self):
        text = _card_text(_weld_card(), _quality(**{eq.FIELD_WELD_REQUIREMENT: eq.DISAGREES}))
        assert f"Fillet weld, 6mm [{eq.qualification(eq.DISAGREES)}]" in text
        # …and the weld row is no longer the one unqualified row in a mixed card.
        assert f"2× M16 Gr8.8 [{eq.qualification(eq.NOT_EVALUATED)}]" in text

    def test_an_unassessed_weld_is_marked_as_not_compared(self):
        for quality in (_quality(**{eq.FIELD_BOLT_SIZES: eq.AGREES}), eq.NO_EVIDENCE,
                        eq.UNAVAILABLE_EVIDENCE):
            text = _card_text(_weld_card(), quality)
            assert f"Fillet weld, 6mm [{eq.qualification(eq.NOT_EVALUATED)}]" in text

    def test_no_label_claims_location_length_treatment_or_correctness(self):
        text = _card_text(_weld_card(), _quality(**{eq.FIELD_WELD_REQUIREMENT: eq.AGREES}))
        row = text[text.find("Fillet weld, 6mm"):]
        row = row[:row.index("]") + 1]
        for word in ("located", "length", "continuous", "all round", "correct"):
            assert word not in row.lower(), word

    def test_the_gap_row_and_the_not_in_capture_wording_are_intact(self):
        from app.report import pdf_generator

        gap = pdf_generator._evidence_gap(eq.FIELD_BOLT_SIZES, eq.NO_EVIDENCE, 12, "29/S102")
        assert "not recorded in the capture" in gap
        assert "does NOT show it is absent" in gap
        assert eq.qualification(eq.NOT_IN_CAPTURE) in gap
        assert "NOT claimed to be absent" in eq.qualification_text(eq.NOT_IN_CAPTURE)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
