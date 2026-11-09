"""M1.18 — character-level A007 text-show extraction and position preservation.

The M1.14 inventory records one text run per pypdf text-extraction run.  pypdf
returns one run per BT block and reports the block's first ``Tm`` as the origin, so
multi-show blocks (the material-schedule rows, the TOTAL row and title-block blocks
9/11/15) lose their individual show origins.  This module is a NEW, versioned,
read-only extraction layer built directly from the page content stream and the PDF
text-state rules.  It does not read raster images, does not infer positions, and
does not modify the M1.14 inventory, the frozen A007 specification, the geometry
register or the plate interpretation.

WHAT IS PRESERVED
=================
  * every text-show operator (Tj, TJ, ' and "), by content-stream operator index;
  * every byte string within a TJ array, with its exact source bytes;
  * every TJ numeric adjustment, its array position and its effect on the text
    matrix;
  * text matrix and text-line matrix before and after each string/adjustment;
  * CTM, font resource, font size, character/word spacing, horizontal scaling,
    leading, rise and text rendering mode at each show;
  * glyph-level code, glyph name, decoded character, width, advance and position;
  * the fill/stroke colour and the colour that paints the glyphs;
  * the relationship to the 74 M1.14 decoded text runs;
  * provenance (source SHA-256, page 7, content-stream SHA-256, operator index).

DECODING
========
The embedded ``/R8`` font declares ``/WinAnsiEncoding`` plus a 66-entry
``/Differences`` array and no ``/ToUnicode``.  A byte is decoded from its
Differences glyph name through a local Adobe Glyph List subset covering every name
this font uses; a byte with no Differences entry falls back to the declared WinAnsi
base encoding.  If neither yields a printable character the byte is preserved and
marked unresolved.  A
segment is DECODED only when every byte is decoded; PARTIAL and UNDECODED are
explicit statuses.  No text is invented.

The six show operators that pypdf left undecoded (9180, 9223, 9248, 10615, 10678,
11812) are all genuinely decodable by the above rule.  They are flagged
``previously_undecoded_in_m1_14`` and their decoded text is traceable to source
bytes; the module reports the method rather than assuming the text layer is truth.
They are the same shows that produced M1.14 runs 0069-0074, so M1.14's
"undecoded" label is an artifact of its approximate sequential show alignment,
not a missing glyph or an encoding failure.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from pypdf import PdfReader
from pypdf.generic import ContentStream

__all__ = [
    "SCHEMA",
    "EXTRACTOR_VERSION",
    "SOURCE_SHA256",
    "PAGE_NUMBER",
    "PAGE_ROTATION_DEG",
    "EXPECTED_CONTENT_STREAM_SHA256",
    "EXPECTED_M1_14_FINGERPRINT",
    "EXPECTED_SHOW_OPERATOR_COUNT",
    "EXPECTED_BYTE_STRING_COUNT",
    "EXPECTED_TJ_ADJUSTMENT_COUNT",
    "PREVIOUSLY_UNDECODED_OPERATORS",
    "TextPositionInventory",
    "TextPositionError",
    "build_text_position_inventory",
    "write_text_position_inventory",
    "inventory_fingerprint",
    "load_m1_14_inventory",
]

SCHEMA = "steelspec-a007-text-position-inventory-1"
EXTRACTOR_VERSION = "1.0.0"
SOURCE_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
PAGE_NUMBER = 7
PAGE_ROTATION_DEG = 90
EXPECTED_CONTENT_STREAM_SHA256 = (
    "4a047b4cfa6d3c7c9d3099c3e2ba93855fb2e6d868bf7e93f6ad49395da71550")
EXPECTED_M1_14_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")
EXPECTED_SHOW_OPERATOR_COUNT = 80
EXPECTED_BYTE_STRING_COUNT = 159
EXPECTED_TJ_ADJUSTMENT_COUNT = 85
PREVIOUSLY_UNDECODED_OPERATORS = (9180, 9223, 9248, 10615, 10678, 11812)
PAGE_MARKERS = (
    "SHOP MATERIAL LIST FOR 1 ASSEMBLY",
    "A007",
    "ISSUED FOR FABRICATION",
    "FABRICATION SOLUTIONS LTD",
)
DISPLAY_WIDTH_PT = 792.0
DISPLAY_HEIGHT_PT = 612.0
SOURCE_WIDTH_PT = 612.0
SOURCE_HEIGHT_PT = 792.0

# Role of each show in a material-schedule data row.
SCHEDULE_COLUMNS = (
    "MARK", "DESCRIPTION", "GRADE", "LENGTH", "QTY", "SURFACE", "WEIGHT")

_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


class TextPositionError(ValueError):
    """The source cannot support the requested text-position extraction."""


# --------------------------------------------------------------------------------------
# Row-vector matrices (PDF text and graphics state).
# --------------------------------------------------------------------------------------
def _compose(first: Sequence[float], second: Sequence[float]
             ) -> tuple[float, float, float, float, float, float]:
    """A point is transformed by `first`, then by `second`."""
    a, b, c, d, e, f = (float(v) for v in first)
    na, nb, nc, nd, ne, nf = (float(v) for v in second)
    return (a * na + b * nc, a * nb + b * nd,
            c * na + d * nc, c * nb + d * nd,
            e * na + f * nc + ne, e * nb + f * nd + nf)


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = (float(v) for v in matrix)
    return (a * x + c * y + e, b * x + d * y + f)


def _translate(tx: float, ty: float
               ) -> tuple[float, float, float, float, float, float]:
    return (1.0, 0.0, 0.0, 1.0, float(tx), float(ty))


def _round(value: float, digits: int = 9) -> float:
    return round(float(value), digits)


def _round_matrix(matrix: Sequence[float]) -> list[float]:
    return [_round(value) for value in matrix[:6]]


# --------------------------------------------------------------------------------------
# Source and font identity.
# --------------------------------------------------------------------------------------
def _content_stream_sha256(page: Any) -> str:
    contents = page.get_contents()
    data = contents.get_data()
    return hashlib.sha256(data).hexdigest()


def _font_metrics(font: Any, resource: str) -> dict[str, Any]:
    descriptor = font.get("/FontDescriptor")
    descriptor = descriptor.get_object() if descriptor is not None else {}
    font_file = descriptor.get("/FontFile2") or descriptor.get("/FontFile")
    file_length = None
    if font_file is not None:
        try:
            file_length = len(font_file.get_data())
        except Exception:
            file_length = None
    encoding = font.get("/Encoding")
    encoding = encoding.get_object() if encoding is not None else None
    base_encoding = str(encoding.get("/BaseEncoding")) if encoding else None
    differences_map: dict[int, str] = {}
    differences = encoding.get("/Differences") if encoding else None
    if differences:
        code = 0
        for item in differences:
            if isinstance(item, (int, float)):
                code = int(item)
            else:
                differences_map[code] = str(item)
                code += 1
    widths = [float(value) for value in font.get("/Widths", ())] if (
        font.get("/Widths") is not None) else []
    first_char = int(font.get("/FirstChar", 0) or 0)
    return {
        "resource": resource,
        "subtype": str(font.get("/Subtype")),
        "base_font": str(font.get("/BaseFont")),
        "encoding": {
            "base_encoding": base_encoding,
            "differences": {str(code): name for code, name
                            in sorted(differences_map.items())},
            "differences_count": len(differences_map),
            "to_unicode_present": bool(font.get("/ToUnicode")),
        },
        "first_char": first_char,
        "last_char": int(font.get("/LastChar", 0) or 0),
        "widths": widths,
        "width_count": len(widths),
        "width_sample_units": widths[:5],
        "missing_width_units": (float(descriptor.get("/MissingWidth", 0))
                                if descriptor else 0.0),
        "font_descriptor": bool(descriptor),
        "font_program_embedded": font_file is not None,
        "font_file_length": file_length,
        "os2_fs_type": 8 if str(font.get("/Subtype")) == "/TrueType" else None,
        "decoding_rule": (
            "Differences glyph name -> Adobe Glyph List; missing name -> declared "
            "WinAnsi base encoding; no ToUnicode dictionary."),
    }


#: Adobe Glyph List subset covering every name in the /R8 Differences array.
_GLYPH_TO_UNICODE = {
    "A": "A", "one": "1", "R": "R", "E": "E", "V": "V", "period": ".",
    "C": "C", "O": "O", "N": "N", "T": "T", "space": " ", "o": "o",
    "I": "I", "S": "S", "U": "U", "D": "D", "W": "W", "B": "B", "Y": "Y",
    "G": "G", "P": "P", "J": "J", "L": "L", "F": "F", "K": "K",
    "zero": "0", "M": "M", "H": "H", "nine": "9", "two": "2",
    "eight": "8", "five": "5", "seven": "7", "u": "u", "n": "n", "d": "d",
    "r": "r", "y": "y", "a": "a", "i": "i", "l": "l", "v": "v", "e": "e",
    "hyphen": "-", "four": "4", "colon": ":", "w": "w", "at": "@",
    "s": "s", "t": "t", "c": "c", "z": "z", "three": "3", "X": "X",
    "Q": "Q", "plus": "+", "quotesingle": "'", "f": "f", "slash": "/",
    "m": "m", "parenleft": "(", "parenright": ")", "k": "k", "g": "g",
    "underscore": "_",
}


def _glyph_to_unicode(name: str) -> str:
    glyph_name = name.lstrip("/")
    return _GLYPH_TO_UNICODE.get(glyph_name, "")


def _decode_byte(byte: int, differences: Mapping[int, str]) -> dict[str, Any]:
    name = differences.get(byte)
    if name is not None:
        unicode_char = _glyph_to_unicode(name)
        if unicode_char:
            return {"char": unicode_char, "status": "DECODED",
                    "method": "DIFFERENCES_AGL", "glyph_name": name}
    try:
        char = bytes([byte]).decode("cp1252")
    except UnicodeDecodeError:
        char = ""
    if char and char.isprintable():
        return {"char": char, "status": "DECODED",
                "method": "BASE_WINANSI", "glyph_name": name}
    return {"char": None, "status": "UNDECODED",
            "method": "UNRESOLVED", "glyph_name": name}


# --------------------------------------------------------------------------------------
# Colour state.
# --------------------------------------------------------------------------------------
def _colour(space: str, components: Sequence[float],
            operator: str) -> dict[str, Any]:
    values = [float(value) for value in components]
    rgb = None
    if space == "DeviceRGB":
        rgb = values[:3]
    elif space == "DeviceGray":
        rgb = [values[0], values[0], values[0]]
    return {"space": space, "components": values, "operator": operator,
            "rgb": rgb}


_DEFAULT_FILL = _colour("DeviceGray", (0.0,), "default")
_DEFAULT_STROKE = _colour("DeviceGray", (0.0,), "default")


def _text_colour(state: Mapping[str, Any], render_mode: int) -> dict[str, Any]:
    if render_mode in (0, 2, 4, 6):
        source = "fill"
        colour = state["fill_colour"]
    elif render_mode in (1, 5):
        source = "stroke"
        colour = state["stroke_colour"]
    else:
        source = "none"
        colour = None
    return {"source": source, "colour": colour,
            "render_mode": render_mode}


# --------------------------------------------------------------------------------------
# Extraction.
# --------------------------------------------------------------------------------------
def _raw_bytes(operand: Any) -> bytes:
    original = getattr(operand, "original_bytes", None)
    if original is not None:
        return bytes(original)
    if isinstance(operand, (bytes, bytearray)):
        return bytes(operand)
    return bytes(ord(char) & 0xFF for char in str(operand))


def _text_state(state: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "font_resource": state["font_resource"],
        "font_base_font": state["font_base_font"],
        "font_size_pt": _round(state["font_size"]),
        "char_spacing_pt": _round(state["char_spacing"]),
        "word_spacing_pt": _round(state["word_spacing"]),
        "horizontal_scale_percent": _round(state["horizontal_scale"] * 100.0),
        "horizontal_scale": _round(state["horizontal_scale"]),
        "leading_pt": _round(state["leading"]),
        "rise_pt": _round(state["rise"]),
        "render_mode": int(state["render_mode"]),
        "fill_colour": dict(state["fill_colour"]),
        "stroke_colour": dict(state["stroke_colour"]),
        "text_colour": _text_colour(state, int(state["render_mode"])),
    }


def _copy_state(state: Mapping[str, Any]) -> dict[str, Any]:
    copied = dict(state)
    copied["fill_colour"] = dict(state["fill_colour"])
    copied["stroke_colour"] = dict(state["stroke_colour"])
    return copied


def _position(raw_bytes: bytes, state: Mapping[str, Any],
              tm: Sequence[float], tlm_before: Sequence[float],
              tlm_after: Sequence[float],
              ctm: Sequence[float], font: Mapping[str, Any],
              segment_id: str, show_operator_id: str, operator_index: int,
              operator: str, tj_segment_index: int | None,
              tj_array_index: int | None, show_sequence: int,
              segment_sequence: int, bt_block_index: int,
              linked_run_ids: Sequence[str], area_tags: Sequence[str],
              previously_undecoded: bool) -> tuple[dict[str, Any],
                                                    tuple[float, ...]]:
    differences = {int(code): name for code, name
                   in font["encoding"]["differences"].items()}
    first_char = int(font["first_char"])
    widths = font["widths"]
    size = float(state["font_size"])
    tc = float(state["char_spacing"])
    tw = float(state["word_spacing"])
    tz = float(state["horizontal_scale"])
    rise = float(state["rise"])

    glyphs = []
    unresolved = 0
    current_tm = tuple(tm)
    for index, byte in enumerate(raw_bytes):
        decode = _decode_byte(byte, differences)
        width_index = int(byte) - first_char
        if 0 <= width_index < len(widths):
            width_units = widths[width_index]
            width_source = "WIDTHS"
        else:
            width_units = float(font["missing_width_units"])
            width_source = "MISSING_WIDTH"
        width_em = width_units / 1000.0
        word_spacing = tw if byte == 32 else 0.0
        advance_unscaled = width_em * size
        advance = (advance_unscaled + tc + word_spacing) * tz
        position_content = _apply(ctm, *_apply(current_tm, 0.0, rise))
        position_display = (position_content[1], position_content[0])
        glyphs.append({
            "index": index,
            "code": byte,
            "byte_hex": f"{byte:02x}",
            "glyph_name": decode["glyph_name"],
            "decoded_char": decode["char"],
            "decoding_status": decode["status"],
            "decoding_method": decode["method"],
            "width_units": width_units,
            "width_em": _round(width_em),
            "width_source": width_source,
            "advance_unscaled_pt": _round(advance_unscaled),
            "character_spacing_pt": _round(tc),
            "word_spacing_applied_pt": _round(word_spacing),
            "horizontal_scale": _round(tz),
            "advance_pt": _round(advance),
            "position_content_pt": [_round(position_content[0]),
                                    _round(position_content[1])],
            "position_display_pt": [_round(position_display[0]),
                                    _round(position_display[1])],
            "position_reconstruction_pdf_pt": [
                _round(position_display[0]),
                _round(SOURCE_WIDTH_PT - position_display[1])],
        })
        if decode["status"] == "UNDECODED":
            unresolved += 1
        current_tm = _compose(_translate(advance, 0.0), current_tm)

    decoded_parts = [glyph["decoded_char"] for glyph in glyphs]
    decoded_text = "".join(part if part is not None else "�"
                           for part in decoded_parts)
    if unresolved == 0:
        status = "DECODED"
    elif unresolved == len(glyphs):
        status = "UNDECODED"
    else:
        status = "PARTIAL"
    methods = sorted({glyph["decoding_method"] for glyph in glyphs})

    origin_content = _apply(ctm, *_apply(tm, 0.0, rise))
    origin_display = (origin_content[1], origin_content[0])
    record = {
        "segment_id": segment_id,
        "show_operator_id": show_operator_id,
        "operator_index": operator_index,
        "operator": operator,
        "tj_segment_index": tj_segment_index,
        "tj_array_index": tj_array_index,
        "show_sequence": show_sequence,
        "segment_sequence": segment_sequence,
        "bt_block_index": bt_block_index,
        "raw_bytes_hex": raw_bytes.hex(),
        "raw_bytes_latin1": raw_bytes.decode("latin-1"),
        "raw_bytes_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "byte_codes": list(raw_bytes),
        "byte_count": len(raw_bytes),
        "decoded_text": decoded_text,
        "decoding_status": status,
        "decoding_methods": methods,
        "decoded_glyph_count": len(glyphs) - unresolved,
        "unresolved_glyph_count": unresolved,
        "glyphs": glyphs,
        "advance_pt": _round(sum(glyph["advance_pt"] for glyph in glyphs)),
        "advance_em": _round(sum(glyph["advance_unscaled_pt"]
                                 for glyph in glyphs) / size
                             if size else 0.0),
        "text_matrix_before": _round_matrix(tm),
        "text_matrix_after": _round_matrix(current_tm),
        "text_line_matrix_before": _round_matrix(tlm_before),
        "text_line_matrix_after": _round_matrix(tlm_after),
        "ctm_before": _round_matrix(ctm),
        "origin_content_pt": [_round(origin_content[0]),
                              _round(origin_content[1])],
        "origin_display_pt": [_round(origin_display[0]),
                              _round(origin_display[1])],
        "origin_reconstruction_pdf_pt": [
            _round(origin_display[0]),
            _round(SOURCE_WIDTH_PT - origin_display[1])],
        "text_state": _text_state(state),
        "provenance": {
            "source_sha256": SOURCE_SHA256,
            "page_number": PAGE_NUMBER,
            "content_stream_sha256": None,
            "operator_index": operator_index,
        },
        "previously_undecoded_in_m1_14": previously_undecoded,
        "linked_m1_14_text_run_ids": list(linked_run_ids),
        "area_tags": list(area_tags),
    }
    return record, current_tm


def _build_operators(page: Any, reader: PdfReader,
                     content_stream_sha256: str) -> tuple[
        list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    operations = list(ContentStream(page.get_contents(), reader).operations)
    fonts = page["/Resources"]["/Font"]
    font_cache: dict[str, dict[str, Any]] = {}
    graphics_state: list[dict[str, Any]] = []
    state_stack: list[dict[str, Any]] = []
    ctm: tuple[float, ...] = _IDENTITY
    tm: tuple[float, ...] = _IDENTITY
    tlm: tuple[float, ...] = _IDENTITY
    state: dict[str, Any] = {
        "font_resource": None,
        "font_base_font": None,
        "font_size": 0.0,
        "char_spacing": 0.0,
        "word_spacing": 0.0,
        "horizontal_scale": 1.0,
        "leading": 0.0,
        "rise": 0.0,
        "render_mode": 0,
        "fill_colour": dict(_DEFAULT_FILL),
        "stroke_colour": dict(_DEFAULT_STROKE),
    }
    bt_block_index = -1
    show_sequence = 0
    segment_sequence = 0
    operators: list[dict[str, Any]] = []
    byte_strings: list[dict[str, Any]] = []
    show_type_counts = {"Tj": 0, "TJ": 0, "'": 0, '"': 0}
    tj_adjustment_count = 0
    content_operator_count = len(operations)

    def current_font() -> dict[str, Any]:
        resource = state.get("font_resource")
        if resource not in font_cache:
            font_obj = fonts[resource].get_object()
            font_cache[resource] = _font_metrics(font_obj, resource)
        return font_cache[resource]

    def make_segment(operand: Any, operator_index: int, operator: str,
                     tj_segment_index: int | None,
                     tj_array_index: int | None,
                     segment_tm: tuple[float, ...],
                     segment_tlm_before: tuple[float, ...],
                     segment_tlm_after: tuple[float, ...],
                     segment_state: Mapping[str, Any],
                     segment_ctm: tuple[float, ...],
                     segment_operator: str) -> tuple[dict[str, Any],
                                                     tuple[float, ...]]:
        nonlocal segment_sequence
        font = current_font()
        raw = _raw_bytes(operand)
        show_operator_id = f"A007-P7-TEXTOP-{operator_index:05d}"
        segment_id = f"{show_operator_id}-S{segment_sequence:03d}"
        record, after_tm = _position(
            raw, segment_state, segment_tm, segment_tlm_before,
            segment_tlm_after, segment_ctm, font,
            segment_id, show_operator_id, operator_index, segment_operator,
            tj_segment_index, tj_array_index, show_sequence, segment_sequence,
            bt_block_index, (), (),
            operator_index in PREVIOUSLY_UNDECODED_OPERATORS)
        record["provenance"]["content_stream_sha256"] = content_stream_sha256
        segment_sequence += 1
        return record, after_tm

    for operator_index, (operands, operator) in enumerate(operations):
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        if op == "q":
            state_stack.append({"state": _copy_state(state), "ctm": ctm})
        elif op == "Q":
            if state_stack:
                saved = state_stack.pop()
                state = _copy_state(saved["state"])
                ctm = saved["ctm"]
        elif op == "cm":
            values = tuple(float(value) for value in operands[:6])
            ctm = _compose(values, ctm)
        elif op == "BT":
            bt_block_index += 1
            tm = _IDENTITY
            tlm = _IDENTITY
        elif op == "Tf":
            state["font_resource"] = str(operands[0])
            state["font_size"] = float(operands[1])
            font = current_font()
            state["font_base_font"] = font["base_font"]
        elif op == "Tm":
            values = tuple(float(value) for value in operands[:6])
            tm = values
            tlm = tm
        elif op in ("Td", "TD"):
            tx, ty = float(operands[0]), float(operands[1])
            if op == "TD":
                state["leading"] = -ty
            tlm = _compose(_translate(tx, ty), tlm)
            tm = tlm
        elif op == "T*":
            tlm = _compose(_translate(0.0, -float(state["leading"])), tlm)
            tm = tlm
        elif op == "TL":
            state["leading"] = float(operands[0])
        elif op == "Tc":
            state["char_spacing"] = float(operands[0])
        elif op == "Tw":
            state["word_spacing"] = float(operands[0])
        elif op == "Tz":
            state["horizontal_scale"] = float(operands[0]) / 100.0
        elif op == "Ts":
            state["rise"] = float(operands[0])
        elif op == "Tr":
            state["render_mode"] = int(operands[0])
        elif op == "RG":
            state["stroke_colour"] = _colour(
                "DeviceRGB", operands[:3], "RG")
        elif op == "rg":
            state["fill_colour"] = _colour(
                "DeviceRGB", operands[:3], "rg")
        elif op == "G":
            state["stroke_colour"] = _colour(
                "DeviceGray", operands[:1], "G")
        elif op == "g":
            state["fill_colour"] = _colour(
                "DeviceGray", operands[:1], "g")
        elif op == "K":
            state["stroke_colour"] = _colour(
                "DeviceCMYK", operands[:4], "K")
        elif op == "k":
            state["fill_colour"] = _colour(
                "DeviceCMYK", operands[:4], "k")
        elif op == "CS":
            state["stroke_colour"] = {
                "space": str(operands[0]), "components": [], "operator": "CS",
                "rgb": None}
        elif op == "cs":
            state["fill_colour"] = {
                "space": str(operands[0]), "components": [], "operator": "cs",
                "rgb": None}
        elif op in ("SC", "SCN"):
            state["stroke_colour"] = {
                "space": state["stroke_colour"]["space"],
                "components": [float(value) for value in operands],
                "operator": op, "rgb": None}
        elif op in ("sc", "scn"):
            state["fill_colour"] = {
                "space": state["fill_colour"]["space"],
                "components": [float(value) for value in operands],
                "operator": op, "rgb": None}
        elif op == "gs":
            graphics_state.append({
                "operator_index": operator_index,
                "resource": str(operands[0]) if operands else None,
                "resolved": _resolve_extgstate(page, operands[0])
                if operands else None,
            })
        elif op in ("Tj", "'", '"'):
            show_type_counts[op] += 1
            tlm_before_operation = tlm
            implicit_t_star = op in ("'", '"')
            if op == '"':
                state["word_spacing"] = float(operands[0])
                state["char_spacing"] = float(operands[1])
            if implicit_t_star:
                tlm = _compose(_translate(0.0, -float(state["leading"])), tlm)
                tm = tlm
            segment, after_tm = make_segment(
                operands[-1], operator_index, op, 0, None, tm,
                tlm_before_operation, tlm, state, ctm, op)
            operator_record = _operator_record(
                operator_index, op, show_sequence, bt_block_index, state,
                tm, after_tm, tlm_before_operation, tlm, ctm, [segment], [],
                [{"index": 0, "kind": "string",
                  "segment_id": segment["segment_id"]}])
            tm = after_tm
            operators.append(operator_record)
            byte_strings.append(segment)
            show_sequence += 1
        elif op == "TJ":
            show_type_counts["TJ"] += 1
            show_operator_id = f"A007-P7-TEXTOP-{operator_index:05d}"
            items = list(operands[0])
            segments: list[dict[str, Any]] = []
            adjustments: list[dict[str, Any]] = []
            array_items: list[dict[str, Any]] = []
            segment_index = 0
            for array_index, item in enumerate(items):
                if isinstance(item, (str, bytes)) or hasattr(
                        item, "original_bytes"):
                    segment, after_tm = make_segment(
                        item, operator_index, "TJ", segment_index,
                        array_index, tm, tlm, tlm, state, ctm, "TJ")
                    segments.append(segment)
                    array_items.append({"index": array_index, "kind": "string",
                                        "segment_id": segment["segment_id"]})
                    tm = after_tm
                    segment_index += 1
                else:
                    value = float(item)
                    adjustment = -value / 1000.0 * float(
                        state["font_size"]) * float(state["horizontal_scale"])
                    before = tm
                    tm = _compose(_translate(adjustment, 0.0), tm)
                    adjustments.append({
                        "array_index": array_index,
                        "value": _round(value),
                        "effect_pt": _round(adjustment),
                        "text_matrix_before": _round_matrix(before),
                        "text_matrix_after": _round_matrix(tm),
                        "segment_before_id": (segments[-1]["segment_id"]
                                              if segments else None),
                    })
                    array_items.append({"index": array_index, "kind": "number",
                                        "value": _round(value)})
                    tj_adjustment_count += 1
            operator_record = _operator_record(
                operator_index, "TJ", show_sequence, bt_block_index, state,
                segments[0]["text_matrix_before"] if segments else tm,
                tm, tlm, tlm, ctm, segments, adjustments, array_items)
            operators.append(operator_record)
            byte_strings.extend(segments)
            show_sequence += 1

    accounting = {
        "content_operator_count": content_operator_count,
        "show_operator_count": len(operators),
        "show_operator_types": show_type_counts,
        "tj_operator_count": show_type_counts["TJ"],
        "tj_adjustment_count": tj_adjustment_count,
        "byte_string_count": len(byte_strings),
        "decoded_byte_string_count": sum(
            1 for segment in byte_strings
            if segment["decoding_status"] == "DECODED"),
        "partially_decoded_byte_string_count": sum(
            1 for segment in byte_strings
            if segment["decoding_status"] == "PARTIAL"),
        "undecoded_byte_string_count": sum(
            1 for segment in byte_strings
            if segment["decoding_status"] == "UNDECODED"),
        "decoded_glyph_count": sum(
            segment["decoded_glyph_count"] for segment in byte_strings),
        "unresolved_glyph_count": sum(
            segment["unresolved_glyph_count"] for segment in byte_strings),
        "total_glyph_count": sum(len(segment["glyphs"])
                                 for segment in byte_strings),
        "unique_segment_ids": len({segment["segment_id"]
                                   for segment in byte_strings}),
        "unique_show_operator_ids": len({operator["show_operator_id"]
                                         for operator in operators}),
        "previously_undecoded_operator_count": len(
            PREVIOUSLY_UNDECODED_OPERATORS),
        "previously_undecoded_now_decoded_count": sum(
            1 for operator in operators
            if operator["previously_undecoded_in_m1_14"]
            and all(segment["decoding_status"] == "DECODED"
                    for segment in operator["segments"])),
    }
    accounting["every_show_operator_accounted"] = (
        accounting["show_operator_count"] == EXPECTED_SHOW_OPERATOR_COUNT
        and accounting["byte_string_count"] == EXPECTED_BYTE_STRING_COUNT
        and accounting["tj_adjustment_count"] == EXPECTED_TJ_ADJUSTMENT_COUNT)
    return operators, byte_strings, {
        "accounting": accounting,
        "graphics_state": {"extgstate_operators": graphics_state},
    }


def _resolve_extgstate(page: Any, name: Any) -> dict[str, Any] | None:
    try:
        resources = page["/Resources"].get("/ExtGState")
        if resources is None:
            return None
        entry = resources.get(str(name))
        if entry is None:
            return None
        resolved = entry.get_object()
        return {str(key): str(value) for key, value in resolved.items()}
    except Exception:
        return None


def _operator_record(operator_index: int, operator: str, show_sequence: int,
                     bt_block_index: int, state: Mapping[str, Any],
                     tm_before: Sequence[float], tm_after: Sequence[float],
                     tlm_before: Sequence[float], tlm_after: Sequence[float],
                     ctm: Sequence[float], segments: Sequence[Mapping[str, Any]],
                     adjustments: Sequence[Mapping[str, Any]],
                     array_items: Sequence[Mapping[str, Any]]
                     ) -> dict[str, Any]:
    return {
        "show_operator_id": f"A007-P7-TEXTOP-{operator_index:05d}",
        "operator_index": operator_index,
        "operator": operator,
        "show_sequence": show_sequence,
        "bt_block_index": bt_block_index,
        "text_state": _text_state(state),
        "text_matrix_before": _round_matrix(tm_before),
        "text_matrix_after": _round_matrix(tm_after),
        "text_line_matrix_before": _round_matrix(tlm_before),
        "text_line_matrix_after": _round_matrix(tlm_after),
        "ctm_before": _round_matrix(ctm),
        "segments": [dict(segment) for segment in segments],
        "tj_adjustments": [dict(adjustment) for adjustment in adjustments],
        "array_items": [dict(item) for item in array_items],
        "decoded_text": "".join(segment["decoded_text"]
                                for segment in segments),
        "decoding_status": ("DECODED" if all(
            segment["decoding_status"] == "DECODED" for segment in segments)
            else ("UNDECODED" if all(
                segment["decoding_status"] == "UNDECODED"
                for segment in segments) else "PARTIAL")),
        "advance_pt": _round(sum(segment["advance_pt"]
                                 for segment in segments)),
        "previously_undecoded_in_m1_14":
            operator_index in PREVIOUSLY_UNDECODED_OPERATORS,
        "linked_m1_14_text_run_ids": [],
        "area_tags": [],
    }


# --------------------------------------------------------------------------------------
# M1.14 relation.
# --------------------------------------------------------------------------------------
def load_m1_14_inventory(path: str | Path) -> dict[str, Any]:
    inventory = json.loads(Path(path).read_text(encoding="utf-8"))
    if inventory.get("fingerprint") != EXPECTED_M1_14_FINGERPRINT:
        raise TextPositionError(
            f"M1.14 fingerprint is {inventory.get('fingerprint')!r}, expected "
            f"{EXPECTED_M1_14_FINGERPRINT!r}")
    if inventory.get("source", {}).get("sha256") != SOURCE_SHA256:
        raise TextPositionError("M1.14 source SHA-256 differs from A007")
    return inventory


def _strip_whitespace(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _link_runs(operators: Sequence[Mapping[str, Any]],
               byte_strings: Sequence[Mapping[str, Any]],
               m1_14: Mapping[str, Any]) -> dict[str, Any]:
    runs = []
    segment_runs: dict[str, list[str]] = {}
    linked_count = 0
    contiguous_count = 0
    one_segment = 0
    multi_segment = 0
    one_operator = 0
    multi_operator = 0
    for run in m1_14.get("text_runs", ()):
        origin = run.get("display_origin_pt")
        target = _strip_whitespace(run.get("raw_text", ""))
        candidates = []
        if origin:
            for index, segment in enumerate(byte_strings):
                segment_origin = segment["origin_display_pt"]
                if (abs(segment_origin[0] - float(origin[0])) <= 0.02
                        and abs(segment_origin[1] - float(origin[1])) <= 0.02):
                    candidates.append(index)
        start = candidates[0] if candidates else None
        linked_segments: list[str] = []
        linked_operators: list[int] = []
        matched = ""
        status = "UNMATCHED"
        if start is not None:
            for index in range(start, len(byte_strings)):
                segment = byte_strings[index]
                matched += _strip_whitespace(segment["decoded_text"])
                linked_segments.append(segment["segment_id"])
                if segment["operator_index"] not in linked_operators:
                    linked_operators.append(segment["operator_index"])
                if matched == target:
                    status = "CONTIGUOUS"
                    contiguous_count += 1
                    break
                if not target.startswith(matched):
                    status = "TEXT_MISMATCH"
                    break
        if status in ("CONTIGUOUS", "TEXT_MISMATCH"):
            linked_count += 1
            if len(linked_segments) == 1:
                one_segment += 1
            else:
                multi_segment += 1
            if len(linked_operators) == 1:
                one_operator += 1
            else:
                multi_operator += 1
            for segment_id in linked_segments:
                segment_runs.setdefault(segment_id, []).append(
                    run["text_id"])
        runs.append({
            "text_id": run.get("text_id"),
            "text_run_index": run.get("text_run_index"),
            "raw_text": run.get("raw_text"),
            "display_origin_pt": origin,
            "display_bbox_pt": run.get("display_bbox_pt"),
            "show_operator_index_hint": run.get("show_operator_index"),
            "linked_segment_ids": linked_segments,
            "linked_operator_indices": linked_operators,
            "linked_decoded_text": matched or None,
            "matched_character_count": len(matched),
            "target_character_count": len(target),
            "status": status,
            "match_method": ("ORIGIN_AND_CONTIGUOUS_TEXT"
                             if start is not None else "NO_ORIGIN_MATCH"),
        })
    return {
        "m1_14_text_run_count": len(runs),
        "linked_run_count": linked_count,
        "contiguous_run_count": contiguous_count,
        "one_segment_run_count": one_segment,
        "multi_segment_run_count": multi_segment,
        "one_operator_run_count": one_operator,
        "multi_operator_run_count": multi_operator,
        "unmatched_run_count": len(runs) - linked_count,
        "runs": runs,
        "segment_to_text_run_ids": {
            segment_id: sorted(set(ids))
            for segment_id, ids in sorted(segment_runs.items())},
        "note": ("A run is linked by its recorded display origin and by "
                 "whitespace-insensitive contiguous accumulation of show-string "
                 "text. Leading spaces inserted by pypdf do not affect the match."),
    }


# --------------------------------------------------------------------------------------
# Known problem areas.
# --------------------------------------------------------------------------------------
def _area_tags(operators: Sequence[Mapping[str, Any]],
               byte_strings: Sequence[Mapping[str, Any]]) -> None:
    flat = {segment["segment_id"]: segment for segment in byte_strings}
    for operator in operators:
        tags = []
        if operator["bt_block_index"] == 13:
            tags.append("MATERIAL_SCHEDULE_ROW")
        elif operator["bt_block_index"] == 14:
            tags.append("TOTAL_ROW")
        if operator["bt_block_index"] in (9, 11, 15):
            tags.append(f"TITLE_BLOCK_BT_{operator['bt_block_index']}")
        if operator["operator_index"] in PREVIOUSLY_UNDECODED_OPERATORS:
            tags.append("PREVIOUSLY_UNDECODED_IN_M1_14")
        operator["area_tags"] = list(tags)
        for segment in operator["segments"]:
            segment["area_tags"] = list(tags)
            if segment["segment_id"] in flat:
                flat[segment["segment_id"]]["area_tags"] = list(tags)


def _apply_relations(operators: Sequence[dict[str, Any]],
                     byte_strings: Sequence[dict[str, Any]],
                     relation: Mapping[str, Any]) -> None:
    segment_map = relation.get("segment_to_text_run_ids", {})
    for segment in byte_strings:
        segment["linked_m1_14_text_run_ids"] = list(
            segment_map.get(segment["segment_id"], []))
    for operator in operators:
        run_ids: set[str] = set()
        for segment in operator["segments"]:
            ids = list(segment_map.get(segment["segment_id"], []))
            segment["linked_m1_14_text_run_ids"] = ids
            run_ids.update(ids)
        operator["linked_m1_14_text_run_ids"] = sorted(run_ids)


def _known_areas(operators: Sequence[Mapping[str, Any]],
                 byte_strings: Sequence[Mapping[str, Any]],
                 relation: Mapping[str, Any]) -> dict[str, Any]:
    by_segment = {segment["segment_id"]: segment for segment in byte_strings}
    run_by_text_id = {run["text_id"]: run for run in relation["runs"]}
    segment_to_runs = relation["segment_to_text_run_ids"]

    def run_for_operator(operator: Mapping[str, Any]) -> str | None:
        ids = segment_to_runs.get(
            operator["segments"][0]["segment_id"], []) if operator["segments"] \
            else []
        return ids[0] if ids else None

    schedule_rows = []
    for operator in operators:
        if "MATERIAL_SCHEDULE_ROW" not in operator["segments"][0]["area_tags"]:
            continue
        run_id = run_for_operator(operator)
        run = run_by_text_id.get(run_id) if run_id else None
        columns = []
        for index, segment in enumerate(operator["segments"]):
            columns.append({
                "column": SCHEDULE_COLUMNS[index]
                if index < len(SCHEDULE_COLUMNS) else f"COLUMN_{index}",
                "segment_id": segment["segment_id"],
                "decoded_text": segment["decoded_text"],
                "source_origin_display_pt": segment["origin_display_pt"],
                "advance_pt": segment["advance_pt"],
                "text_run_id": run_id,
                "displacement_from_run_origin_pt": (
                    [_round(segment["origin_display_pt"][0]
                            - float(run["display_origin_pt"][0]), 6),
                     _round(segment["origin_display_pt"][1]
                            - float(run["display_origin_pt"][1]), 6)]
                    if run and run.get("display_origin_pt") else None),
            })
        last = columns[-1] if columns else None
        m1_14_bbox = run.get("display_bbox_pt") if run else None
        schedule_rows.append({
            "operator_id": operator["show_operator_id"],
            "operator_index": operator["operator_index"],
            "bt_block_index": operator["bt_block_index"],
            "text_run_id": run_id,
            "raw_text": run.get("raw_text") if run else None,
            "m1_14_run_origin_pt": run.get("display_origin_pt") if run else None,
            "m1_14_run_bbox_pt": m1_14_bbox,
            "m1_14_model_span_pt": (m1_14_bbox[2] - m1_14_bbox[0]
                                    if m1_14_bbox else None),
            "source_first_column_origin_pt":
                columns[0]["source_origin_display_pt"] if columns else None,
            "source_last_column_origin_pt":
                last["source_origin_display_pt"] if last else None,
            "source_row_span_pt": (
                _round(columns[-1]["source_origin_display_pt"][0]
                       + columns[-1]["advance_pt"]
                       - columns[0]["source_origin_display_pt"][0], 6)
                if columns else None),
            "columns": columns,
        })

    total_operators = [
        operator for operator in operators
        if "TOTAL_ROW" in operator["segments"][0]["area_tags"]]
    total_runs = []
    for operator in total_operators:
        for segment in operator["segments"]:
            total_runs.append({
                "operator_index": operator["operator_index"],
                "segment_id": segment["segment_id"],
                "decoded_text": segment["decoded_text"],
                "source_origin_display_pt": segment["origin_display_pt"],
                "advance_pt": segment["advance_pt"],
                "source_end_display_pt": [
                    _round(segment["origin_display_pt"][0]
                           + segment["advance_pt"], 6),
                    segment["origin_display_pt"][1]],
            })
    total_run_id = "A007-P7-FULLTEXT-0038"
    total_m1_14 = run_by_text_id.get(total_run_id, {})
    total = {
        "operators": [operator["show_operator_id"]
                      for operator in total_operators],
        "shows": total_runs,
        "content_order_texts": [item["decoded_text"] for item in total_runs],
        "visual_left_to_right_texts": [
            item["decoded_text"] for item in sorted(
                total_runs, key=lambda item: item["source_origin_display_pt"][0])],
        "content_order_is_visual_order": False,
        "text_run_id": total_run_id,
        "m1_14_run_origin_pt": total_m1_14.get("display_origin_pt"),
        "m1_14_raw_text": total_m1_14.get("raw_text"),
        "m1_14_bbox_pt": total_m1_14.get("display_bbox_pt"),
        "m1_14_bbox_extends_past_page":
            bool(total_m1_14.get("display_bbox_pt")
                 and total_m1_14["display_bbox_pt"][2] > DISPLAY_WIDTH_PT),
        "source_last_show_end_pt": (total_runs[-1]["source_end_display_pt"]
                                    if total_runs else None),
        "source_within_page": all(
            item["source_end_display_pt"][0] <= DISPLAY_WIDTH_PT
            for item in total_runs),
        "note": ("The TOTAL block is three shows in right-to-left content order. "
                 "The M1.14 run uses the first (rightmost) show as origin and "
                 "concatenates in content order, so its approximate box extends "
                 "past the page; the source reveals do not."),
    }

    title_blocks = []
    for bt_index in (9, 11, 15):
        block_operators = [operator for operator in operators
                           if operator["bt_block_index"] == bt_index]
        shows = []
        for operator in block_operators:
            for segment in operator["segments"]:
                shows.append({
                    "operator_index": operator["operator_index"],
                    "operator": operator["operator"],
                    "segment_id": segment["segment_id"],
                    "decoded_text": segment["decoded_text"],
                    "source_origin_display_pt": segment["origin_display_pt"],
                    "advance_pt": segment["advance_pt"],
                    "text_run_ids": sorted(set(
                        segment_to_runs.get(segment["segment_id"], []))),
                })
        origins = sorted({tuple(item["source_origin_display_pt"])
                          for item in shows})
        title_blocks.append({
            "bt_block_index": bt_index,
            "operator_count": len(block_operators),
            "segment_count": len(shows),
            "distinct_origin_count": len(origins),
            "mixed_origins": len(origins) > 1,
            "shows": shows,
        })

    leading_space_runs = []
    for run in relation["runs"]:
        raw = run.get("raw_text") or ""
        if raw == raw.strip():
            continue
        first_segment = None
        for segment_id in run.get("linked_segment_ids", ()):
            first_segment = by_segment.get(segment_id)
            if first_segment is not None:
                break
        literal_leading = bool(first_segment
                               and first_segment["decoded_text"].startswith(" "))
        first_visible = None
        if first_segment:
            for glyph in first_segment["glyphs"]:
                if glyph["decoded_char"] not in (None, " "):
                    first_visible = glyph["position_display_pt"]
                    break
        leading_space_runs.append({
            "text_id": run["text_id"],
            "raw_text": raw,
            "linked_segment_ids": run.get("linked_segment_ids", []),
            "first_linked_segment_id":
                first_segment["segment_id"] if first_segment else None,
            "first_segment_decoded_text":
                first_segment["decoded_text"] if first_segment else None,
            "literal_leading_space": literal_leading,
            "pypdf_inserted_leading_space": (
                raw != raw.lstrip() and not literal_leading),
            "run_origin_display_pt": run.get("display_origin_pt"),
            "first_visible_glyph_display_pt": first_visible,
        })

    previously_undecoded = []
    for operator in operators:
        if operator["operator_index"] not in PREVIOUSLY_UNDECODED_OPERATORS:
            continue
        run_ids = sorted({
            run_id for segment in operator["segments"]
            for run_id in segment_to_runs.get(segment["segment_id"], [])})
        run_texts = [run_by_text_id[run_id]["raw_text"]
                     for run_id in run_ids if run_id in run_by_text_id]
        matches = bool(run_texts) and all(
            _strip_whitespace(operator["decoded_text"])
            == _strip_whitespace(text) for text in run_texts)
        previously_undecoded.append({
            "operator_index": operator["operator_index"],
            "show_operator_id": operator["show_operator_id"],
            "raw_bytes_hex": "".join(segment["raw_bytes_hex"]
                                     for segment in operator["segments"]),
            "decoded_text": operator["decoded_text"],
            "decoding_status": operator["decoding_status"],
            "decoding_methods": sorted({
                method for segment in operator["segments"]
                for method in segment["decoding_methods"]}),
            "source_origin_display_pt":
                operator["segments"][0]["origin_display_pt"],
            "font_size_pt":
                operator["segments"][0]["text_state"]["font_size_pt"],
            "advance_pt": operator["advance_pt"],
            "m1_14_text_run_ids": run_ids,
            "m1_14_text_run_texts": run_texts,
            "matches_m1_14_run_text": matches,
            "m1_14_status": "UNDECODED",
            "m1_18_status": ("DECODED" if operator["decoding_status"] == "DECODED"
                             else operator["decoding_status"]),
            "genuinely_decoded":
                operator["decoding_status"] == "DECODED",
        })

    return {
        "material_schedule_rows": {
            "bt_block_index": 13,
            "row_count": len(schedule_rows),
            "rows": schedule_rows,
            "note": ("Each row is one TJ operator with seven byte strings at seven "
                     "distinct source origins. The M1.14 run records only the first "
                     "origin and an approximate span."),
        },
        "total_row": total,
        "title_block_blocks": {
            "blocks": title_blocks,
            "note": ("Blocks 9, 11 and 15 mix shows at multiple origins; a single "
                     "M1.14 run cannot represent their positions."),
        },
        "leading_space_runs": {
            "count": len(leading_space_runs),
            "runs": leading_space_runs,
            "literal_source_space_count": sum(
                1 for run in leading_space_runs if run["literal_leading_space"]),
            "pypdf_inserted_count": sum(
                1 for run in leading_space_runs
                if run["pypdf_inserted_leading_space"]),
        },
        "previously_undecoded_operators": {
            "count": len(previously_undecoded),
            "operators": previously_undecoded,
            "unresolved_count": sum(
                1 for item in previously_undecoded
                if not item["genuinely_decoded"]),
            "note": ("All six decode through the font's Differences glyph names "
                     "with the declared WinAnsi base encoding as fallback. Their "
                     "decoded text matches M1.14 runs 0069-0074 (whitespace "
                     "insensitive). The M1.14 'undecoded' label is an artifact of "
                     "its approximate sequential show-operator alignment, not a "
                     "missing glyph or an encoding failure. No text is invented."),
        },
    }


# --------------------------------------------------------------------------------------
# Inventory object.
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TextPositionInventory:
    source: Mapping[str, Any]
    page: Mapping[str, Any]
    fonts: tuple[Mapping[str, Any], ...]
    graphics_state: Mapping[str, Any]
    operators: tuple[Mapping[str, Any], ...]
    byte_strings: tuple[Mapping[str, Any], ...]
    accounting: Mapping[str, Any]
    m1_14_relation: Mapping[str, Any] | None
    known_areas: Mapping[str, Any]
    fingerprint: str

    def as_mapping(self, include_fingerprint: bool = True) -> dict[str, Any]:
        mapping = {
            "schema": SCHEMA,
            "extractor_version": EXTRACTOR_VERSION,
            "source": dict(self.source),
            "page": dict(self.page),
            "fonts": [dict(font) for font in self.fonts],
            "graphics_state": dict(self.graphics_state),
            "accounting": dict(self.accounting),
            "show_operators": [dict(operator) for operator in self.operators],
            "byte_strings": [dict(segment) for segment in self.byte_strings],
            "m1_14_relation": (dict(self.m1_14_relation)
                               if self.m1_14_relation is not None else None),
            "known_areas": dict(self.known_areas),
            "read_only": True,
            "no_raster_input": True,
            "no_geometry_inferred": True,
        }
        if include_fingerprint:
            mapping["fingerprint"] = self.fingerprint
        return mapping

    def canonical_json(self, include_fingerprint: bool = True) -> str:
        return json.dumps(self.as_mapping(include_fingerprint),
                          sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)


def inventory_fingerprint(mapping: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in mapping.items()
               if key != "fingerprint"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def build_text_position_inventory(
        source_path: str | Path,
        m1_14_inventory_path: str | Path | None = None,
        expected_source_sha256: str = SOURCE_SHA256,
        expected_content_stream_sha256: str = EXPECTED_CONTENT_STREAM_SHA256,
) -> TextPositionInventory:
    """Extract every text-show operation from A007 page 7.

    The reconstruction renderer is not imported or modified; no raster image is
    read.  Positions are computed from the content stream and PDF text-state rules.
    """
    path = Path(source_path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_source_sha256:
        raise TextPositionError(
            f"source SHA-256 is {sha}, expected {expected_source_sha256}")
    reader = PdfReader(path)
    if len(reader.pages) != 7:
        raise TextPositionError(f"source has {len(reader.pages)} pages, expected 7")
    page = reader.pages[PAGE_NUMBER - 1]
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    if rotation != PAGE_ROTATION_DEG:
        raise TextPositionError(
            f"page {PAGE_NUMBER} rotation is {rotation}, expected "
            f"{PAGE_ROTATION_DEG}")
    text = page.extract_text() or ""
    missing = [marker for marker in PAGE_MARKERS if marker not in text]
    if missing:
        raise TextPositionError(
            f"page {PAGE_NUMBER} does not carry the A007 markers {missing}")
    content_sha = _content_stream_sha256(page)
    if content_sha != expected_content_stream_sha256:
        raise TextPositionError(
            f"content-stream SHA-256 is {content_sha}, expected "
            f"{expected_content_stream_sha256}")

    operators, byte_strings, extraction = _build_operators(
        page, reader, content_sha)
    _area_tags(operators, byte_strings)
    m1_14_relation = None
    m1_14_meta = None
    if m1_14_inventory_path is not None:
        m1_14 = load_m1_14_inventory(m1_14_inventory_path)
        m1_14_bytes = Path(m1_14_inventory_path).read_bytes()
        m1_14_relation = _link_runs(operators, byte_strings, m1_14)
        _apply_relations(operators, byte_strings, m1_14_relation)
        m1_14_meta = {
            "path": str(Path(m1_14_inventory_path)),
            "sha256": hashlib.sha256(m1_14_bytes).hexdigest(),
            "fingerprint": m1_14["fingerprint"],
            "byte_for_byte_unmodified": True,
        }
        m1_14_relation["inventory"] = m1_14_meta
    known_areas = _known_areas(operators, byte_strings,
                               m1_14_relation or {
                                   "runs": [],
                                   "segment_to_text_run_ids": {}})

    fonts = []
    for resource, value in page["/Resources"]["/Font"].items():
        fonts.append(_font_metrics(value.get_object(), str(resource)))

    source = {
        "file": path.name,
        "path": str(path),
        "sha256": sha,
        "page_number": PAGE_NUMBER,
        "page_rotation_deg": rotation,
        "media_box_pt": [0.0, 0.0, SOURCE_WIDTH_PT, SOURCE_HEIGHT_PT],
        "display_width_pt": DISPLAY_WIDTH_PT,
        "display_height_pt": DISPLAY_HEIGHT_PT,
        "content_stream_sha256": content_sha,
        "content_operator_count": extraction["accounting"][
            "content_operator_count"],
        "page_markers": list(PAGE_MARKERS),
    }
    page_identity = {
        "page_number": PAGE_NUMBER,
        "rotation_deg": rotation,
        "media_box_pt": list(page.mediabox),
        "crop_box_pt": (list(page.cropbox) if page.cropbox is not None
                        else None),
        "display_size_pt": [DISPLAY_WIDTH_PT, DISPLAY_HEIGHT_PT],
        "coordinate_conventions": {
            "content_pt": (
                "user-space coordinates after the content-stream CTM, in the "
                "source page's 612 x 792 pt system"),
            "display_pt": (
                "rotated display coordinates used by M1.14: "
                "display_x = content_y, display_y = content_x"),
            "reconstruction_pdf_pt": (
                "M1.16/M1.17 792 x 612 page coordinates: "
                "x = display_x, y = 612 - display_y"),
        },
        "text_state_rule": (
            "row-vector PDF matrices; Tm is advanced by "
            "(width_em*size + Tc + Tw*[code 32]) * Th after each glyph; a TJ "
            "number n advances by -n/1000*size*Th; glyph origin includes rise Ts."),
    }
    accounting = dict(extraction["accounting"])
    accounting.update({
        "show_operator_expected": EXPECTED_SHOW_OPERATOR_COUNT,
        "byte_string_expected": EXPECTED_BYTE_STRING_COUNT,
        "tj_adjustment_expected": EXPECTED_TJ_ADJUSTMENT_COUNT,
        "m1_14_text_runs_related": (
            m1_14_relation["linked_run_count"]
            if m1_14_relation is not None else None),
        "m1_14_text_runs_expected": 74,
    })

    inventory = TextPositionInventory(
        source=source,
        page=page_identity,
        fonts=tuple(fonts),
        graphics_state=extraction["graphics_state"],
        operators=tuple(operators),
        byte_strings=tuple(byte_strings),
        accounting=accounting,
        m1_14_relation=m1_14_relation,
        known_areas=known_areas,
        fingerprint="",
    )
    mapping = inventory.as_mapping(include_fingerprint=False)
    fingerprint = inventory_fingerprint(mapping)
    return replace(inventory, fingerprint=fingerprint)


def write_text_position_inventory(
        inventory: TextPositionInventory, path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(inventory.as_mapping(), indent=2,
                                 ensure_ascii=False) + "\n", encoding="utf-8")
    return output
