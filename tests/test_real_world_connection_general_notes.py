"""GENERAL NOTES ON A CONNECTION DRAWING — source evidence printed, nothing modelled.

WHAT THIS IS
============
An opt-in NOTES block on the two-member connection drawing
(`app.drawing_generator.pdf_builder.build_connection_pdf`, reached through
`app.drawing_generator.interface.generate_connection_fabrication_drawing_pdf`), for a
requirement a real sheet states as a general note rather than as a dimension. The motivating
case is Selby Square `C1136`, sheet `008`, whose notes block reads — verbatim —

    ALL WELDS 6 mm FWAR UNO

WHAT IT DOES NOT DO
===================
It DISPLAYS source evidence; it does not model what the note describes. No weld symbol, weld
solid, joint, length or location is drawn, added or implied, and `ValidatedConnection.welds`,
weld extraction, weld validation and the assembly-consistency rules are untouched. The sheet
makes no claim that a weld is modelled and is not an approved or complete fabrication drawing.

A note is only ever printed when a caller supplies it AND names the sheet it came from: a note
without its source, a source with no note, an empty note and a note too wide for the block are
each REFUSED rather than drawn, trimmed or reflowed.

FIXTURE PROVENANCE: the assembly is the existing 7O/7P/7Q/7R/7S primary fixture, reused through
`tests.test_reviewed_connection_assembly._build_primary_assembly` — not re-derived here.
"""
from __future__ import annotations

import datetime

import pypdf
import pytest

from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.interface import generate_connection_fabrication_drawing_pdf
from tests.test_reviewed_connection_assembly import _build_primary_assembly

#: The source's own wording, and the sheet it came from.
SELBY_WELD_NOTE = "ALL WELDS 6 mm FWAR UNO"
SELBY_WELD_NOTE_SOURCE = "Selby Square C1136 sheet 008, notes block"
DRAWING_DATE = datetime.date(2018, 10, 10)


def _draw(tmp_path, name="connection.pdf", **overrides):
    assembly, *_ = _build_primary_assembly()
    call = {"material": "300", "revision": "A", "date": DRAWING_DATE}
    call.update(overrides)
    return generate_connection_fabrication_drawing_pdf(assembly, tmp_path / name, **call)


def _text(path) -> str:
    return " ".join((pypdf.PdfReader(str(path)).pages[0].extract_text() or "").split())


def _drawn_ops(path):
    """Curve/line operator counts from the raw content stream — the notes block must add text
    only, never geometry."""
    content = pypdf.PdfReader(str(path)).pages[0].get_contents().get_data().decode("latin-1")
    curves = content.count(" c\n") + content.count(" c ")
    lines = content.count(" l\n") + content.count(" l ")
    return curves, lines


# ======================================================================================
# 1. Supplied notes and their attribution reach the sheet, verbatim.
# ======================================================================================
class TestSuppliedNotes:
    def test_the_note_and_its_source_appear_verbatim(self, tmp_path):
        produced = _draw(tmp_path, general_notes=(SELBY_WELD_NOTE,),
                         general_notes_source=SELBY_WELD_NOTE_SOURCE)
        text = _text(produced)
        assert "NOTES" in text
        assert SELBY_WELD_NOTE in text
        assert f"SOURCE: {SELBY_WELD_NOTE_SOURCE}" in text

    def test_several_notes_are_each_printed_and_share_one_source_line(self, tmp_path):
        text = _text(_draw(tmp_path, general_notes=("ALL HOLES 22 mm UNO", SELBY_WELD_NOTE),
                           general_notes_source=SELBY_WELD_NOTE_SOURCE))
        assert "ALL HOLES 22 mm UNO" in text and SELBY_WELD_NOTE in text
        assert text.count("SOURCE:") == 1


# ======================================================================================
# 2. Opt-in: no notes supplied means no notes block, and no change to the sheet.
# ======================================================================================
class TestOptIn:
    def test_no_notes_are_supplied_so_no_notes_block_is_drawn(self, tmp_path):
        text = _text(_draw(tmp_path))
        assert "NOTES" not in text
        assert "SOURCE:" not in text

    def test_the_default_and_an_explicit_empty_sequence_draw_the_same_sheet(self, tmp_path):
        default = _text(_draw(tmp_path, name="a.pdf"))
        explicit = _text(_draw(tmp_path, name="b.pdf", general_notes=(),
                               general_notes_source=None))
        assert default == explicit

    def test_the_notes_block_adds_text_and_no_geometry(self, tmp_path):
        """The block is SOURCE EVIDENCE on the sheet: it draws no symbol, no solid and no
        curve — the drawn geometry is identical with and without it."""
        without = _drawn_ops(_draw(tmp_path, name="without.pdf"))
        with_notes = _drawn_ops(_draw(tmp_path, name="with.pdf", general_notes=(SELBY_WELD_NOTE,),
                                      general_notes_source=SELBY_WELD_NOTE_SOURCE))
        assert without == with_notes


# ======================================================================================
# 3. Nothing about a weld is modelled or implied.
# ======================================================================================
class TestNothingIsModelled:
    def test_the_sheet_claims_no_weld_model(self, tmp_path):
        text = _text(_draw(tmp_path, general_notes=(SELBY_WELD_NOTE,),
                           general_notes_source=SELBY_WELD_NOTE_SOURCE))
        # the note is the ONLY weld wording on the sheet, and it is the source's own
        assert text.count("WELD") == 1 and SELBY_WELD_NOTE in text
        for claimed in ("WELDED", "WELD SYMBOL", "FILLET WELD MODELLED"):
            assert claimed not in text, claimed

    def test_the_parameters_do_not_reach_the_connection_model(self, tmp_path):
        """The notes are presentation only: `ValidatedConnection.welds` is untouched, so the
        assembly's own connection still carries whatever it carried."""
        assembly, *_ = _build_primary_assembly()
        before = list(assembly.connection.welds)
        generate_connection_fabrication_drawing_pdf(
            assembly, tmp_path / "unused.pdf", material="300", revision="A", date=DRAWING_DATE,
            general_notes=(SELBY_WELD_NOTE,), general_notes_source=SELBY_WELD_NOTE_SOURCE)
        assert assembly.connection.welds == before


# ======================================================================================
# 4. A note is refused unless it is complete and attributable.
# ======================================================================================
class TestRefusals:
    def test_a_note_without_its_source_is_refused(self, tmp_path):
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, general_notes=(SELBY_WELD_NOTE,))

    def test_a_source_without_a_note_is_refused(self, tmp_path):
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, general_notes_source=SELBY_WELD_NOTE_SOURCE)

    @pytest.mark.parametrize("notes", [("",), ("   ",)])
    def test_an_empty_note_is_refused(self, tmp_path, notes):
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, general_notes=notes, general_notes_source=SELBY_WELD_NOTE_SOURCE)

    def test_a_note_too_wide_for_the_block_is_refused_rather_than_clipped(self, tmp_path):
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, general_notes=("X" * 400,),
                  general_notes_source=SELBY_WELD_NOTE_SOURCE)

    def test_nothing_is_written_when_a_note_is_refused(self, tmp_path):
        target = tmp_path / "not-written.pdf"
        with pytest.raises(DrawingValidationError):
            _draw(tmp_path, name="not-written.pdf", general_notes=(SELBY_WELD_NOTE,))
        assert not target.exists()


# ======================================================================================
# 5. Existing callers remain compatible.
# ======================================================================================
class TestExistingCallers:
    def test_the_original_call_signature_still_works(self, tmp_path):
        produced = _draw(tmp_path, name="original.pdf")
        assert produced.exists() and produced.stat().st_size > 0

    def test_the_reviewed_assembly_drawing_gate_still_works(self, tmp_path):
        """The 7S/7T gate reaches the same builder and supplies none of the new arguments."""
        from app.cad_engine.reviewed_connection_drawing_gate import (
            generate_fabrication_drawing_from_reviewed_assembly,
        )

        assembly, *_ = _build_primary_assembly()
        out = tmp_path / "gate.pdf"
        generate_fabrication_drawing_from_reviewed_assembly(assembly, out)
        assert out.exists() and out.stat().st_size > 0
        assert "NOTES" not in _text(out)
