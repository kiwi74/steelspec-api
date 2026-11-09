"""J63G2 (Stage 3E) — DATUM READINESS FROM BOUND SOURCE EVIDENCE.

WHAT THIS PROVES
================
`app.cad_engine.plate_hole_datum_source.bound_hole_datum_readiness` answers the datum-readiness
question using SOURCE IDENTITY FROM PERSISTED, PROJECT-OWNED EVIDENCE — not an independently
asserted `source_mark`. It fails closed on an unavailable store, a missing/malformed/ambiguous
observation, a plate the project does not have and a document it does not own; it runs Stage 3A
readiness against the evidence's OWN facts (the decision matched to the same project, plate and
axis); and it NEVER builds a `PlateHoleDetail`, manufactures a field or produces a coordinate.

FABRICATION AUTHORITY IS SEPARATE: the result carries the source's stated issue status, `FOR_APPROVAL`
is never an approved instruction (`fabrication_ready` is always False), and PL028 stays unresolved.

OFFLINE BY CONSTRUCTION: pure functions and fakes only — no database, no network, no production
client. Fixtures are SYNTHETIC (`PLSYNTH`); PL028 appears only to show it stays unresolved.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2g.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2g-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_datum import PlateHoleDatumDecisionRead  # noqa: E402
from app.cad_engine.plate_hole_source_evidence import (  # noqa: E402
    ISSUE_APPROVED,
    ISSUE_FOR_APPROVAL,
    SOURCE_EVIDENCE_AMBIGUOUS,
    SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,
    SOURCE_EVIDENCE_MALFORMED,
    SOURCE_EVIDENCE_MISSING,
    SOURCE_EVIDENCE_PLATE_UNKNOWN,
    SOURCE_EVIDENCE_STORE_UNAVAILABLE,
    PlateHoleSourceEvidenceRead,
)
from app.cad_engine.plate_hole_datum_source import (  # noqa: E402
    BoundDatumReadiness,
    bound_hole_datum_readiness,
)

REPO = Path(__file__).resolve().parent.parent
PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLSYNTH"
DOCUMENT = "11111111-1111-4111-8111-111111111111"


def _ev_row(**overrides) -> dict:
    """A SYNTHETIC evidence row (two competing values, an UNSTATED datum end)."""
    row = dict(project_id=PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1,
               evidence_revision=1, chain_axis="LENGTH", plate_dimension_mm=155.0,
               chain_mm=[30.0, 125.0], competing_dimensions_mm=[30.0, 35.0], datum_end=None,
               issue_status=ISSUE_FOR_APPROVAL, drawing_number="TEST-001", revision_label="A",
               provenance="read from the sheet, TEST fixture", recorded_by="reviewer-1")
    row.update(overrides)
    return row


def _ev_read(rows=(), *, store_read=True) -> PlateHoleSourceEvidenceRead:
    return PlateHoleSourceEvidenceRead(evidence=tuple(rows), store_read=store_read)


def _dec_row(**overrides) -> dict:
    """A SYNTHETIC resolved decision: START, SAME_DIMENSION, offset 30 (one of the source values)."""
    row = dict(project_id=PROJECT, plate_mark=PLATE, chain_axis="LENGTH",
               decision_kind="RESOLVED_HUMAN", rationale="a test decision", datum_end="START",
               datum_end_statement="the START edge", dimension_interpretation="SAME_DIMENSION",
               governing_offset_mm=30.0, governing_chain_mm=[30.0, 125.0],
               evidence_document_id=None, evidence_page=None, review_revision=1)
    row.update(overrides)
    return row


def _dec_read(rows=(), *, store_read=True) -> PlateHoleDatumDecisionRead:
    return PlateHoleDatumDecisionRead(decisions=tuple(rows), store_read=store_read)


def _run(ev_rows=(), dec_rows=(), *, ev_store=True, dec_store=True, plate=PLATE, **kw):
    return bound_hole_datum_readiness(
        PROJECT, plate, "LENGTH", decision_read=_dec_read(dec_rows, store_read=dec_store),
        evidence_read=_ev_read(ev_rows, store_read=ev_store), **kw)


# ======================================================================================
# 1. The evidence layer fails closed.
# ======================================================================================
class TestTheEvidenceLayerFailsClosed:
    def test_an_unavailable_evidence_store_is_not_an_empty_history(self):
        result = _run(ev_store=False)
        assert result.readiness is None and result.ready is False
        assert result.issues == (SOURCE_EVIDENCE_STORE_UNAVAILABLE,)

    def test_no_evidence_is_missing(self):
        assert _run(()).issues == (SOURCE_EVIDENCE_MISSING,)

    def test_a_plate_the_project_does_not_have_is_refused(self):
        assert _run((_ev_row(),), known_member_marks=("PL01",)).issues == \
            (SOURCE_EVIDENCE_PLATE_UNKNOWN,)

    def test_a_document_the_project_does_not_own_is_refused(self):
        assert _run((_ev_row(document_id="other-doc"),), known_document_ids=(DOCUMENT,)).issues == \
            (SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,)

    def test_a_malformed_evidence_row_fails_closed(self):
        assert _run((_ev_row(chain_mm=[30.0, 120.0]),)).issues == (SOURCE_EVIDENCE_MALFORMED,)

    def test_an_ambiguous_evidence_history_fails_closed(self):
        assert _run((_ev_row(evidence_revision=2), _ev_row(evidence_revision=2))).issues == \
            (SOURCE_EVIDENCE_AMBIGUOUS,)

    def test_evidence_for_another_project_plate_or_axis_is_not_a_match(self):
        others = (_ev_row(project_id="other"), _ev_row(plate_mark="OTHER"),
                  _ev_row(chain_axis="WIDTH"))
        assert _run(others).issues == (SOURCE_EVIDENCE_MISSING,)


# ======================================================================================
# 2. With bound evidence, Stage 3A readiness runs on the EVIDENCE'S facts.
# ======================================================================================
class TestReadinessOnTheBoundEvidence:
    def test_no_decision_requires_a_review(self):
        result = _run((_ev_row(),))
        assert result.readiness is not None and result.ready is False
        assert "PLATE_HOLE_DATUM_REVIEW_REQUIRED" in result.blockers

    def test_a_supported_resolved_decision_is_ready(self):
        result = _run((_ev_row(),), (_dec_row(),), known_member_marks=(PLATE,),
                      known_document_ids=(DOCUMENT,))
        assert result.ready is True
        assert result.governing is not None and result.governing.datum_end == "START"

    def test_a_newer_unresolved_decision_supersedes_an_older_resolved_one(self):
        result = _run((_ev_row(),), (_dec_row(review_revision=1),
                                     _dec_row(review_revision=2, decision_kind="UNRESOLVED",
                                              datum_end=None, datum_end_statement=None,
                                              dimension_interpretation=None,
                                              governing_offset_mm=None, governing_chain_mm=None)))
        assert result.ready is False
        assert "PLATE_HOLE_DATUM_REVIEW_REQUIRED" in result.blockers

    def test_a_newer_rejected_decision_supersedes_a_resolved_one(self):
        result = _run((_ev_row(),), (_dec_row(review_revision=1),
                                     _dec_row(review_revision=2, decision_kind="REJECTED",
                                              datum_end=None, datum_end_statement=None,
                                              dimension_interpretation=None,
                                              governing_offset_mm=None, governing_chain_mm=None)))
        assert result.ready is False

    def test_a_decision_for_another_project_is_refused(self):
        result = _run((_ev_row(),), (_dec_row(project_id="other"),))
        assert result.ready is False

    def test_a_decision_for_another_plate_or_axis_is_refused(self):
        assert _run((_ev_row(),), (_dec_row(plate_mark="OTHER"),)).ready is False
        assert _run((_ev_row(),), (_dec_row(chain_axis="WIDTH"),)).ready is False

    def test_an_offset_the_source_does_not_print_is_unsupported(self):
        result = _run((_ev_row(),), (_dec_row(governing_offset_mm=33.0, governing_chain_mm=None),))
        assert result.ready is False
        assert "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED" in result.blockers

    def test_a_decision_chain_that_does_not_close_on_the_source_is_unsupported(self):
        result = _run((_ev_row(),), (_dec_row(governing_offset_mm=30.0,
                                              governing_chain_mm=[30.0, 120.0]),))
        assert result.ready is False
        assert "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED" in result.blockers

    def test_a_decision_end_the_source_contradicts_is_unsupported(self):
        result = _run((_ev_row(datum_end="START"),), (_dec_row(datum_end="END"),))
        assert result.ready is False
        assert "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED" in result.blockers


# ======================================================================================
# 3. Corrections: a higher source-evidence revision governs, and the checks follow it.
# ======================================================================================
class TestCorrectionHistory:
    def test_a_higher_evidence_revision_governs(self):
        result = _run((_ev_row(evidence_revision=1, plate_dimension_mm=155.0, chain_mm=[30.0, 125.0]),
                       _ev_row(evidence_revision=2, plate_dimension_mm=150.0, chain_mm=[30.0, 120.0])),
                      (_dec_row(governing_offset_mm=30.0, governing_chain_mm=[30.0, 120.0]),))
        assert result.ready is True                       # checked against the CORRECTED chain
        assert result.evidence.evidence_revision == 2

    def test_a_decision_matching_the_superseded_revision_is_not_silently_combined(self):
        """The governing evidence is revision 2 (chain closes on 150); a decision carrying the OLD
        chain (30 | 125) does not close on the corrected dimension, so the checks against the
        GOVERNING evidence refuse rather than combining revision 1's chain."""
        result = _run((_ev_row(evidence_revision=1, plate_dimension_mm=155.0, chain_mm=[30.0, 125.0]),
                       _ev_row(evidence_revision=2, plate_dimension_mm=150.0, chain_mm=[30.0, 120.0])),
                      (_dec_row(governing_offset_mm=30.0, governing_chain_mm=[30.0, 125.0]),))
        assert result.ready is False
        assert "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED" in result.blockers


# ======================================================================================
# 4. Fabrication authority is separate, and PL028 stays unresolved.
# ======================================================================================
class TestFabricationAuthorityIsSeparate:
    def test_for_approval_is_preserved_and_is_not_approved(self):
        result = _run((_ev_row(issue_status=ISSUE_FOR_APPROVAL),), (_dec_row(),))
        assert result.issue_status == ISSUE_FOR_APPROVAL
        assert result.approved_instruction is False
        assert result.fabrication_ready is False

    def test_an_approved_source_is_reported_but_datum_readiness_is_still_not_fabrication(self):
        result = _run((_ev_row(issue_status=ISSUE_APPROVED),), (_dec_row(),))
        assert result.approved_instruction is True
        assert result.fabrication_ready is False              # a datum is not a fabrication

    def test_no_evidence_bound_still_reports_no_approval(self):
        result = _run(())
        assert result.issue_status is None and result.approved_instruction is False
        assert result.fabrication_ready is False

    def test_the_result_is_plain_data_with_no_coordinate_field(self):
        result = _run((_ev_row(),), (_dec_row(),))
        assert isinstance(result, BoundDatumReadiness)
        for field in ("centres", "coordinates", "placement", "x", "y"):
            assert not hasattr(result, field), field


class TestPL028StaysUnresolved:
    def _pl028(self, **overrides):
        return _ev_row(plate_mark="PL028", plate_dimension_mm=155.0, chain_mm=[30.0, 125.0],
                       competing_dimensions_mm=[30.0, 35.0], datum_end=None,
                       issue_status=ISSUE_FOR_APPROVAL, **overrides)

    def test_with_no_decision_pl028_is_not_ready_and_generates_no_coordinate(self):
        result = _run((self._pl028(),), (), plate="PL028")
        assert result.ready is False and result.fabrication_ready is False
        assert result.issue_status == ISSUE_FOR_APPROVAL

    def test_even_a_hypothetical_resolved_decision_is_not_fabrication_approval(self):
        """A test decision, never PL028 engineering data: readiness may succeed, but the source is
        still FOR APPROVAL and nothing here authorises fabrication or builds a coordinate."""
        result = _run((self._pl028(),), (_dec_row(plate_mark="PL028"),), plate="PL028")
        assert result.ready is True
        assert result.approved_instruction is False and result.fabrication_ready is False

    def test_the_evidence_is_never_mutated(self):
        row = self._pl028()
        result = _run((row,), (_dec_row(plate_mark="PL028"),), plate="PL028")
        assert result.evidence.competing_dimensions_mm == [30.0, 35.0]
        assert result.evidence.datum_end is None              # the unstated end stays unstated


# ======================================================================================
# 5. Purity — no database, no geometry, no coordinate, and no manufactured PlateHoleDetail.
# ======================================================================================
class TestTheModuleIsPure:
    def _imports(self) -> set[str]:
        tree = ast.parse((REPO / "app" / "cad_engine"
                          / "plate_hole_datum_source.py").read_text(encoding="utf-8"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
            elif isinstance(node, ast.Import):
                imports |= {alias.name for alias in node.names}
        return imports

    def test_it_reaches_no_client_and_no_geometry(self):
        imports = self._imports()
        for module in imports:
            assert not module.startswith("cadquery"), module
            assert not module.startswith("app.supabase_client"), module
            assert not module.startswith("app.engineering_data"), module
            assert module not in ("requests", "httpx"), module

    def test_it_builds_no_plate_hole_detail(self):
        source = (REPO / "app" / "cad_engine"
                  / "plate_hole_datum_source.py").read_text(encoding="utf-8")
        assert "PlateHoleDetail(" not in source                 # it never manufactures one
        assert "resolve_hole_placement" not in source

    @pytest.mark.parametrize("axis", ["AXIS", "", None])
    def test_an_unknown_axis_is_refused(self, axis):
        with pytest.raises(ValueError):
            bound_hole_datum_readiness(PROJECT, PLATE, axis,
                                       decision_read=_dec_read(), evidence_read=_ev_read())


class TestTheRevisionLinkageGap:
    def test_the_decision_evidence_revision_linkage_is_reported_as_unlinked(self):
        """The schema does not tie a decision to a source-evidence revision, so the result STATES the
        gap rather than implying the decision was recorded against the governing revision."""
        from app.cad_engine.plate_hole_datum_source import DECISION_EVIDENCE_REVISION_LINKAGE

        assert DECISION_EVIDENCE_REVISION_LINKAGE == "UNLINKED"
        assert _run((_ev_row(),), (_dec_row(),)).revision_linkage == "UNLINKED"
        assert _run(()).revision_linkage == "UNLINKED"                  # even with no evidence bound
