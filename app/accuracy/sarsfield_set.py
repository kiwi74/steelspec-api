"""THE SARSFIELD DRAWING SET — the source values the scorecard measures the extraction against.

WHAT THIS IS
============
The EXPECTATION side of the accuracy scorecard for the Sarsfield package (60 Sarsfield Street,
Herne Bay), as plain data: which capture document, which page, which record, which field, the value
the DRAWING states, and the `source` it was read from. It reads the five capture fixtures; it
compares nothing itself — `app/accuracy/scorecard.py` does that, unchanged. It writes nothing and
rewrites no capture: a capture fixture stays exactly what the model recorded.

WHERE EVERY EXPECTED VALUE COMES FROM (never the extraction's own answer)
=========================================================================
Every `source` cites a PAGE IMAGE of the drawing (for example "FABS drawing 041 image, VIEW A-A"),
read during the read-only evidence audit. A value the audit could NOT read off the image is never an
expectation with `expected=`: it is either `source_states_no_value=True` (the drawing does not fix
it) or it is not stated here at all.

THE EXTRACTION-QUALITY DEFECTS THIS SET PINS
============================================
  1. DETAIL 30/S102 DESCRIBES A DIFFERENT DETAIL. The capture's `30/S102` connection reads
     `connection_type="bolted top plate connection"` with 2xM12 bolts — which is the sheet's drawn
     Detail 36 (a 90x45 top plate, 2-M12 bolts). The drawn Detail 30/S102 joins a 230PFC and a
     250PFC with a 75x5 SHS and an 89x6 SHS (C1), using a 10 mm cap plate, a 10 mm stiffener and a
     6 mm FWAR — NO bolt group. The outcome
     is DISAGREES: the record is QUARANTINED as evidence for Detail 30's content, and the capture is
     never rewritten. Detail 38/S101 is pinned alongside it, so a CORRECT association is checked at
     the same time as the incorrect one.
  2. PL032's ASSEMBLY REFERENCE IS NOT ON THE PAGE. FABS drawing 046 prints `PL032 82X10PL 300+ 218
     3` and shows no assembly-allocation table, so the captured `assembly_reference="1"` is not a
     source statement: UNRESOLVED, never AGREES. The section, length and quantity the sheet DOES
     print are pinned separately, and A006's own material list states `PL032 82X10PL 300+ 218 2`;
     the FABS 054x allocation table states A006. Those rows are pinned from their own sources, so
     the CONFIRMED capture defects (046 recorded `81x10PL` qty 1; A006 recorded `82x10FL`) stay
     distinct from the UNCONFIRMED assembly-reference field. No source conflict is manufactured
     from the unverified field.
     A 2026-10-18 re-review against the page images and the PDF text layer found the earlier
     baseline had copied the extraction's `81x10PL`/qty 1 and `82x10FL` into the expectations.
     The drawing values are `82X10PL` qty 3 (FABS 046 p38) and `82X10PL` qty 2 (ASSY A006 p6);
     all three are therefore DISAGREES against the capture, never MATCHES.
  3. MARK 041's BOLT GROUP IS MISSING. FABS drawing 041's VIEW A-A prints `2 x 24`; the capture
     recorded the connection as welded only, with no bolt entry — NOT_IN_CAPTURE. Mark 043's sheet
     prints its OWN `1 x 24` twice, which the capture DID record. The two are pinned from two
     different page images, so neither value is copied onto the other.
  4. THE COLUMN SCHEDULE'S SECTION FOR C1 IS MISREAD. Each of the four plan sheets (S100, S101,
     S102, S103) prints its OWN `COLUMN SCHEDULE` table, and every one states `C1  89x6 SHS`. The
     capture recorded `89x5 SHS` at `raw_members[].section` on all four — a single-glyph misread
     repeated on four sheets, not a one-off. The expectation is pinned from the schedule cell on
     each sheet, so the capture's value scores DISAGREES; the drawing's own `89x6` is never moved
     to meet it. This is the same failure mode as defect 1 at a smaller scale: a dense, small
     region read from a whole-page image.

THE S401 FASTENER SWEEP
=======================
A bounded sweep of the structural sheet S401 (rev E) checks every detail reference whose printed
FASTENER SIZES and PLATE THICKNESS the image fixes, one expectation per value, each keyed by its
detail reference and cited to the sheet's image. It reports the details the capture got right
(21/23/26/31/32/34/35/36 fasteners; 21/22/23/25/26/34/38 plates) beside the ones it got wrong
(20/22/25/30 fastener groups; 28/30 plate thickness) and the ones it MISSED (24/37 fasteners;
24/29/32/36 plates) — a gap is NOT_IN_CAPTURE, never agreement. It asserts no quantity or grade a
call-out does not print, and carries no value across a detail boundary.

WHY IT IS DRIVEN ONE DOCUMENT AT A TIME
=======================================
The five captures are five SEPARATE drawings whose page numbers overlap (page 6 is the ASSY sheet
A006, the FABS sheet 006X and a GA plan at once). The scorecard keys pages by `page_number`, so this
set feeds it one document at a time and keeps one `Scorecard` per document.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.accuracy.scorecard import (
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    UNRESOLVED,
    SourceExpectation,
    ExpectationOutcome,
    Scorecard,
    agrees,
    evaluate,
)
# The reading-field vocabulary is the trust boundary's own (`app.validation.evidence_quality`),
# so this set and the surfaces that qualify a value share ONE set of field names. The names this
# module's readers already use are kept as aliases; the values are evidence_quality's.
from app.cad_engine.weld_requirements import captured_weld_token
from app.validation.evidence_quality import (
    FIELD_ASSEMBLY_REFERENCE,
    FIELD_BOLT_GROUP,
    FIELD_BOLT_GRADE as FIELD_DETAIL_BOLT_GRADE,
    FIELD_BOLT_SIZES as FIELD_DETAIL_BOLT_SIZES,
    FIELD_CONNECTION_CONTENT as FIELD_DETAIL_CONTENT,
    FIELD_PLATE_THICKNESS as FIELD_DETAIL_PLATE_THICKNESS,
    FIELD_WELD_REQUIREMENT,
    SourceExpectationSet,
    reading_identity,
)

__all__ = [
    "FIELD_ASSEMBLY_REFERENCE", "FIELD_DETAIL_CONTENT", "FIELD_BOLT_GROUP",
    "FIELD_DETAIL_BOLT_SIZES", "FIELD_DETAIL_PLATE_THICKNESS",
    "FABRICATION_ISSUE_REVISION", "STRUCTURAL_TO_FABRICATION_LINKAGE",
    "CAPTURE_FILES", "SOURCE_DOCUMENTS", "SARSFIELD_EXPECTATIONS", "sarsfield_documents",
    "sarsfield_resolver", "sarsfield_scorecards", "sarsfield_expectation_sets",
]

REPO = Path(__file__).resolve().parents[2]
CAPTURE_DIR = REPO / "tests" / "data"

# The comparison fields are `app.validation.evidence_quality`'s own vocabulary, imported above:
#   FIELD_DETAIL_CONTENT       — what a detail reference's connection DESCRIBES
#   FIELD_BOLT_GROUP           — the bolts a member's connections carry
#   FIELD_DETAIL_BOLT_SIZES    — the printed fastener sizes ("M20", "M12+M20", "" when none)
#   FIELD_DETAIL_PLATE_THICKNESS — the printed plate thicknesses ("10", "" when unrecorded)
#   FIELD_DETAIL_BOLT_GRADE    — the printed fastener grade ("4.6"), or unresolved when none
#   FIELD_ASSEMBLY_REFERENCE   — a member row's own assembly statement
# A quantity or a grade a call-out does not print is never asserted here.

#: The five Sarsfield captures, by document. Each is a SEPARATE drawing (their page numbers overlap).
CAPTURE_FILES = {
    "assy": "sarsfield_assy_page_extractions.json",
    "fabs": "sarsfield_fabs_page_extractions.json",
    "ga": "sarsfield_ga_page_extractions.json",
    "structure": "sarsfield_structural_page_extractions.json",
    "pfc": "sarsfield_pfc_connection_page_extractions.json",
}

#: THE SOURCE PDF EACH CAPTURE WAS RECORDED FROM — file name, byte identity and page count.
#:
#: A capture JSON carries the model's reading only: no file name, no hash, no page count. The
#: binding therefore lives HERE, as plain data, and `tests/test_real_world_sarsfield_source_
#: integration.py` re-proves it against the local source directory when that directory is
#: present. A missing local directory is a SKIP (the evidence is not available), never a pass:
#: this map is an assertion about WHICH PDF a capture belongs to, and nothing in the capture
#: file can be used to establish it by itself.
#:
#: `page_count` is the PDF's own page count, not the number of pages a capture happened to
#: include; a capture that covers fewer pages is an extraction slice, and the test says so.
SOURCE_DOCUMENTS = {
    "assy": {
        "file_name": "ASSY.pdf",
        "sha256": "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14",
        "page_count": 7,
        "revision": "2",
    },
    "fabs": {
        "file_name": "FABS.pdf",
        "sha256": "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a",
        "page_count": 51,
        "revision": "2",
    },
    "ga": {
        "file_name": "GA.pdf",
        "sha256": "d3d11114b05e9cb741cd2c80022cfa4d22201256022c62448943abf4739ed11f",
        "page_count": 11,
        "revision": "2",
    },
    "structure": {
        "file_name": "38958_60 Sarsfield Structural drawings.pdf",
        "sha256": "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
        "page_count": 13,
        # This is a BUILDING CONSENT SET whose sheets carry DIFFERENT revisions (S100-S105 F,
        # S301 F, S302 E, S303 D, S401 E, S402 B). A single revision would be an invention.
        "revision": None,
    },
    "pfc": {
        "file_name": "PFC Connection Detail 30:5:18.pdf",
        "sha256": "1a0b49620e20e46641d348333f00e021a6d96027d69ee7209d78160beca58d1a",
        "page_count": 1,
        "revision": None,
    },
}

_IMG = "tests/data/sarsfield_{doc}_page_extractions_page_images/{image}"
_FABS_041 = "FABS drawing 041 image (" + _IMG.format(doc="fabs", image="page-34.png") + ")"
_FABS_043 = "FABS drawing 043 image (" + _IMG.format(doc="fabs", image="page-36.png") + ")"
_FABS_046 = "FABS drawing 046 image (" + _IMG.format(doc="fabs", image="page-38.png") + ")"
_FABS_054 = "FABS drawing 054x image (" + _IMG.format(doc="fabs", image="page-44.png") + ")"
_ASSY_A006 = "ASSY drawing A006 image (" + _IMG.format(doc="assy", image="page-6.png") + ")"
_S401 = "Structural drawing S401 image (" + _IMG.format(doc="structural", image="page-12.png") + ")"
#: The four plan sheets that each print their OWN COLUMN SCHEDULE table.
_S100 = "Structural drawing S100 image (" + _IMG.format(doc="structural", image="page-3.png") + ")"
_S101 = "Structural drawing S101 image (" + _IMG.format(doc="structural", image="page-4.png") + ")"
_S102 = "Structural drawing S102 image (" + _IMG.format(doc="structural", image="page-5.png") + ")"
_S103 = "Structural drawing S103 image (" + _IMG.format(doc="structural", image="page-6.png") + ")"

#: THE REVISION RELATIONSHIP, as the LOCAL documents establish it.
#:
#: FABRICATION ISSUE — VERIFIED. FABS.pdf and ASSY.pdf carry title-block REV 2, "ISSUED FOR
#: FABRICATION" dated 30-04-18, and `FOR CONSTRUCTION/Transmittal 2 Sarsfield.pdf` (Issue 1,
#: 1/05/2018) lists every FABRICATION/ASSEMBLY/FITTING mark — including 046, A006 and PL032 — at
#: REV 2.
#:
#: STRUCTURAL-TO-FABRICATION LINKAGE — UNVERIFIED. No local register names the structural
#: (S-series) revision that FABS/ASSY rev 2 derive from. The pinned structural PDF
#: (SHA-256 2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7) is a BUILDING
#: CONSENT set, PROJECT No 38958, created 2018-02-23; its sheets are S100-S105 rev F, S301 rev F,
#: S302 rev E, S303 rev D, S401 rev E, S402 rev B. The MSC structural steel shop drawing review
#: (REF 38958R, 27-4-18) stamps the fabrication sheets at REV 0 "ISSUED FOR APPROVAL" and names no
#: structural revision. The relationship therefore stays UNVERIFIED; the shared project number is
#: not evidence of a revision link.
FABRICATION_ISSUE_REVISION = "VERIFIED"
STRUCTURAL_TO_FABRICATION_LINKAGE = "UNVERIFIED"

#: PL032's material-list row, cited to the page image AND the PDF text layer. The text-layer value
#: is recorded beside the human-reviewed image value so the two can be compared, never substituted.
_FABS_046_PL032 = (
    f"{_FABS_046} SHOP MATERIAL LIST, PL032 row (top-right table; image-reviewed 2026-10-18): "
    "'PL032 82X10PL 300+ 218 3 4.2'. PDF text layer: 'PL032 82X10PL 300+   218  3   4.2'."
)
_ASSY_A006_PL032 = (
    f"{_ASSY_A006} SHOP MATERIAL LIST, PL032 row (top-right table; image-reviewed 2026-10-18): "
    "'PL032 82X10PL 300+ 218 2 0.08 2.8'. PDF text layer: "
    "'PL032 82X10PL 300+   218  2   0.08   2.8'."
)


def sarsfield_documents() -> dict[str, list[dict]]:
    """Every Sarsfield capture, by document name, in file order. The ACTUAL side of the scorecard."""
    return {name: json.loads((CAPTURE_DIR / name_file).read_text())
            for name, name_file in CAPTURE_FILES.items()}


def _bolt_group(connection: dict) -> str | None:
    """A connection's bolt group as one comparable token, or None when it records none."""
    parts: list[str] = []
    for bolt in connection.get("bolts") or []:
        quantity, size = bolt.get("quantity"), bolt.get("size")
        if quantity is None or size is None:
            return None
        parts.append(f"{quantity} x {size}")
    return " + ".join(sorted(parts)) if parts else None


def _distinct(values) -> str:
    """Distinct values as ONE comparable token, sorted — never invented, never counted twice."""
    return "+".join(sorted({value for value in values if value}))


def _connections_at(page, detail_reference: str) -> list[dict]:
    return [c for c in (page.get("raw_connections") or [] if page else ())
            if c.get("detail_reference") == detail_reference]


def _printable(expectation_value) -> str:
    return "" if expectation_value is None else str(expectation_value)


def sarsfield_resolver(pages):
    """The scorecard's resolver for the CONNECTION-scoped fields, over one document's pages.

    `detail_content` reads the connection the capture files under a detail reference. `bolt_group`
    reads the bolt entries on every connection that names a member. `detail_bolt_sizes` and
    `detail_plate_thickness` read the SAME connection's printed fastener sizes and plate
    thicknesses. All answer from the CAPTURE — the comparison against the drawing still happens in
    `scorecard.agrees`, and an expected `""` means "the sheet prints none here".
    """
    by_page = {page.get("page_number"): page for page in pages}

    def _values_outcome(expectation, actual: str) -> ExpectationOutcome:
        """`""` means "none recorded"; an expected `""` means "the sheet prints none here"."""
        if expectation.source_states_no_value:
            return ExpectationOutcome(
                expectation, None, UNRESOLVED,
                "the drawing does not fix this value; no reading is scored as correct.")
        expected = _printable(expectation.expected)
        if actual == expected:
            return ExpectationOutcome(expectation, actual or None, AGREES)
        if not actual:
            return ExpectationOutcome(
                expectation, None, NOT_IN_CAPTURE,
                f"the sheet states {expected!r} at {expectation.mark}; the capture records none.")
        return ExpectationOutcome(
            expectation, actual, DISAGREES,
            f"the sheet states {expected!r} at {expectation.mark}; the capture records {actual!r}.")

    def resolve(expectation) -> ExpectationOutcome | None:
        page = by_page.get(expectation.page)
        if expectation.field == FIELD_DETAIL_BOLT_SIZES:
            calls = _connections_at(page, expectation.mark)
            return _values_outcome(expectation, _distinct(
                b.get("size") for c in calls for b in (c.get("bolts") or [])))
        if expectation.field == FIELD_DETAIL_PLATE_THICKNESS:
            calls = _connections_at(page, expectation.mark)
            return _values_outcome(expectation, _distinct(
                str(p.get("thickness_mm")) for c in calls for p in (c.get("plates") or [])
                if p.get("thickness_mm") is not None))
        if expectation.field == FIELD_DETAIL_BOLT_GRADE:
            calls = _connections_at(page, expectation.mark)
            return _values_outcome(expectation, _distinct(
                b.get("grade") for c in calls for b in (c.get("bolts") or [])))
        if expectation.field == FIELD_WELD_REQUIREMENT:
            # STAGE 6B — the weld the connection's OWN captured entries state, as the SAME
            # `""`-means-none token the other printed-value fields use. A malformed or
            # out-of-range entry contributes nothing (see `captured_weld_token`), so an
            # unreadable weld never becomes a value; no entry at all reads as no capture of a
            # weld, which is a statement about the CAPTURE and never about the steel.
            calls = _connections_at(page, expectation.mark)
            token = captured_weld_token(calls[0]) if calls else None
            return _values_outcome(expectation, token or "")
        if expectation.field == FIELD_DETAIL_CONTENT:
            calls = [c for c in (page.get("raw_connections") or [] if page else ())
                     if c.get("detail_reference") == expectation.mark]
            if not calls:
                return ExpectationOutcome(expectation, None, NOT_IN_CAPTURE,
                                          f"the capture records no connection at {expectation.mark!r}.")
            actual = calls[0].get("connection_type")
            if agrees(expectation.expected, actual, FIELD_DETAIL_CONTENT):
                return ExpectationOutcome(expectation, actual, AGREES)
            return ExpectationOutcome(
                expectation, actual, DISAGREES,
                f"the captured {expectation.mark} entry reads {actual!r}; the DESCRIBED detail is "
                "not the detail the sheet draws at this reference.")
        if expectation.field == FIELD_BOLT_GROUP:
            groups = [group for group in (_bolt_group(c)
                                          for c in (page.get("raw_connections") or [] if page else ())
                                          if expectation.mark in (c.get("connects_members") or []))
                      if group]
            distinct = sorted(set(groups))
            if not distinct:
                return ExpectationOutcome(
                    expectation, None, NOT_IN_CAPTURE,
                    f"the sheet states a bolt group for {expectation.mark!r}; the capture recorded "
                    "no bolt entry on its connections.")
            actual = distinct[0] if len(distinct) == 1 else distinct
            status = (AGREES if len(distinct) == 1
                      and agrees(expectation.expected, distinct[0], FIELD_BOLT_GROUP) else DISAGREES)
            return ExpectationOutcome(expectation, actual, status)
        return None
    return resolve


def _e(page, key, field, expected, source, *, unresolved=False) -> SourceExpectation:
    """`key` is what the capture ADDRESSES the evidence by: a member mark, or a detail reference."""
    return SourceExpectation(page=page, mark=key, field=field, expected=expected, source=source,
                             source_states_no_value=unresolved)


def _d(ref: str, text: str) -> str:
    """An S401 detail's own call-out text, cited to the sheet's image and its detail reference."""
    return f"{_S401}, DETAIL {ref}: {text}"


#: The S401 sweep — every detail reference whose PRINTED fastener sizes and/or plate thickness the
#: audit could read off the image. `""` means "the sheet prints none here". Values are quoted
#: verbatim; a quantity the call-out does not print is never asserted, and no value is carried over
#: from a neighbouring detail.
_S401_BOLT_SIZES = (
    ("20/S101", "", "'SE62 MESH', 'D12 STA - 400 CRS, PLUG WELD TO FLANGE', '10 STIFFENER - 600 CRS', "
                    "'100x10 EA FWAR', 250UC73 (B15) — no bolt call-out is printed"),
    ("21/S101", "M20", "'150x10 END PL', '2 - M20 8.8/S BOLTS', 'SOLID PACK'"),
    ("22/S101", "", "'200x80x8 PL', '3 - 8G SCREWS' (screws, no bolt call-out)"),
    ("23/S101", "M16", "'90x10mm BASE PL 30 DRYPACK', '2 - M16 H.D. BOLTS x 300 LG'"),
    ("24/S101", "M12", "'6KN STRAP - 400 CRS', 190x45 SG8 (J2), '180x70x8 CL[EAT]', '2 - M12'"),
    ("25/S101", "M20", "'250x90x10 PL + 2 - M20 8.8/S CHEMSET, DRILL 120 INTO CONC.'"),
    ("26/S101", "M20", "'250x10 PL', '4 - M20 8.8/S BOLTS', 'MASONRY WALL'"),
    ("28/S101", "M12", "'10mm BASE PLATE', '2-M12 CHEMSET ANCHORS'"),
    ("29/S102", "M12", "'FULL DEPTH 6mm CLEATS + 2 - M12 BOLTS - 60 CRS', 200UB30 (B2)"),
    ("30/S102", "", "'75x5 SHS' / '230PFC' / '10mm CAP PL' / '10mm STIFFENER' — no bolt call-out"),
    ("31/S102", "M12", "'90x10', 'M12 BOLTS, 6KN STRAP - 600 CRS', '60x6 - 100 CRS'"),
    ("32/S102", "M20", "'2 - M20 8.8/S BOLTS', '150x80x6 CLEAT', 200UB30 / 200 PFC"),
    ("33/S102", "M12", "'45mm TIMBER PLATE BOLTED TO TOP AND SIDES OF PORTAL', 'M12-800 BOLTS', "
                       "'50x50x3mm WASHERS'"),
    ("34/S102", "M16", "'10mm END PLATE', '2-M16 8.8/S BOLTS' (PFC beam to SHS post)"),
    ("35/S102", "M12", "'TOP PLATE', '2-M12 COACH SCREWS AT GAUGE'"),
    ("36/S102", "M12", "'90x45 TOP PLATE M12 4.6/S BOLTS AT 800 CRS', '80x6mm CLEAT 2-M12 BOLTS'"),
    ("37/S102", "M12", "'M12 4.6/S BOLTS AT 800 CRS', 'JOIST HANGER ... (JH95x165 TO DOUBLE JOIST)'"),
)

_S401_PLATE_THICKNESS = (
    ("21/S101", "10", "'150x10 END PL' end plate"),
    ("22/S101", "8", "'200x80x8 PL'"),
    ("23/S101", "10", "'90x10mm BASE PL'"),
    ("24/S101", "8", "'180x70x8 CL[EAT]'"),
    ("25/S101", "10", "'250x90x10 PL'"),
    ("26/S101", "10", "'250x10 PL'"),
    ("28/S101", "10", "'10mm BASE PLATE'"),
    ("29/S102", "6", "'FULL DEPTH 6mm CLEATS'"),
    ("30/S102", "10", "'10mm CAP PL'"),
    ("32/S102", "6", "'150x80x6 CLEAT'"),
    ("33/S102", "45", "'45mm TIMBER PLATE BOLTED TO TOP AND SIDES OF PORTAL'"),
    ("34/S102", "10", "'10mm END PLATE'"),
    ("36/S102", "6", "'80x6mm CLEAT'"),
    ("38/S101", "10", "'250x240x10PL END PLATE'"),
)


#: Fastener grades the audit could settle. 31/S102 prints a size and NO grade, so its grade is not
#: a source statement at all (UNRESOLVED); 36/S102 prints '4.6/S', which the capture contradicts.
_S401_BOLT_GRADES = (
    ("31/S102", None, "'M12 BOLTS, 6KN STRAP - 600 CRS' — the call-out prints no grade", True),
    ("36/S102", "4.6", "'90x45 TOP PLATE M12 4.6/S BOLTS AT 800 CRS'", False),
)


def _s401_fastener_sweep() -> tuple[SourceExpectation, ...]:
    """One expectation per (detail, field) the image fixes — sizes, thicknesses, then grades."""
    expectations = [_e(12, ref, FIELD_DETAIL_BOLT_SIZES, expected, _d(ref, text))
                    for ref, expected, text in _S401_BOLT_SIZES]
    expectations += [_e(12, ref, FIELD_DETAIL_PLATE_THICKNESS, expected, _d(ref, text))
                     for ref, expected, text in _S401_PLATE_THICKNESS]
    expectations += [_e(12, ref, FIELD_DETAIL_BOLT_GRADE, expected, _d(ref, text),
                        unresolved=unresolved)
                     for ref, expected, text, unresolved in _S401_BOLT_GRADES]
    return tuple(expectations)


#: The expectation set, keyed by document. A value with no `source` read off the page image does not
#: appear here as a fixed expectation.
SARSFIELD_EXPECTATIONS: dict[str, tuple[SourceExpectation, ...]] = {
    # ---- FABS: marks 041/043, the PL032 record on sheet 046, the A006 allocation on sheet 054x ----
    "fabs": (
        # Mark 041 — identity and the plates it is welded to (both image-verified).
        _e(34, "041", "section", "89x6.0SHS", f"{_FABS_041} material list: '041 89X6.0SHS 450 2715 1 39.9'"),
        _e(34, "041", "length_mm", 2715, f"{_FABS_041} material list: '041 89X6.0SHS 450 2715 1 39.9'"),
        _e(34, "PL006", "section", "105x10PL", f"{_FABS_041} material list: 'PL006 105X10PL 300+ 280 1 2.3'"),
        _e(34, "PL031", "section", "90x6FL", f"{_FABS_041} material list: 'PL031 90X6FL 300+ 90 1 0.4'"),
        # The bolt call-out the sheet prints on VIEW A-A; the capture recorded none (defect 3).
        _e(34, "041", FIELD_BOLT_GROUP, "2 x 24",
           f"{_FABS_041}, VIEW A-A bolt call-out: '2 x 24' (two 24 mm bolts to PL006 FAR)"),
        # No assembly is stated on the sheet — membership is not established here.
        _e(34, "041", FIELD_ASSEMBLY_REFERENCE, None,
           f"{_FABS_041}: the sheet prints no 'ALLOCATION TO MULTI-MEMBER ASSEMBLIES' table and no "
           "assembly mark.", unresolved=True),

        # Mark 043 — identity and the plates it is welded to (both image-verified).
        _e(36, "043", "section", "89x6.0SHS", f"{_FABS_043} material list: '043 89X6.0SHS 450 2785 1 40.9'"),
        _e(36, "043", "length_mm", 2785, f"{_FABS_043} material list: '043 89X6.0SHS 450 2785 1 40.9'"),
        _e(36, "PL030", "section", "175x10PL", f"{_FABS_043} material list: 'PL030 175X10PL 300+ 175 1 2.0'"),
        _e(36, "PL031", "section", "90x6FL", f"{_FABS_043} material list: 'PL031 90X6FL 300+ 90 1 0.4'"),
        # Sheet 043 prints its OWN two '1 x 24' call-outs — pinned from THIS image, not page 34's.
        _e(36, "043", FIELD_BOLT_GROUP, "2 x 24",
           f"{_FABS_043}, VIEW A-A: two '1 x 24' bolt call-outs (two 24 mm bolts to PL030 FAR)"),
        _e(36, "043", FIELD_ASSEMBLY_REFERENCE, None,
           f"{_FABS_043}: the sheet prints no 'ALLOCATION TO MULTI-MEMBER ASSEMBLIES' table and no "
           "assembly mark.", unresolved=True),

        # PL032 on sheet 046 — what the sheet DOES print (confirmed). The page image and the PDF
        # text layer both state 82X10PL, 218 mm, qty 3. The earlier baseline copied the capture's
        # 81x10PL/qty 1; those rows are now the capture's DISAGREES, never MATCHES.
        _e(38, "PL032", "section", "82x10PL", _FABS_046_PL032),
        _e(38, "PL032", "length_mm", 218, _FABS_046_PL032),
        _e(38, "PL032", "quantity", 3, _FABS_046_PL032),
        # … and what it does NOT: no assembly-allocation table is printed (defect 2).
        _e(38, "PL032", FIELD_ASSEMBLY_REFERENCE, None,
           f"{_FABS_046}: no 'ALLOCATION TO MULTI-MEMBER ASSEMBLIES' table is printed.", unresolved=True),

        # Sheet 054x states PL032's assembly explicitly, in its own allocation table.
        _e(44, "PL032", "section", "82x10PL", f"{_FABS_054} material list: 'PL032 82X10PL 300+ 218 2 2.8'"),
        _e(44, "PL032", FIELD_ASSEMBLY_REFERENCE, "A006",
           f"{_FABS_054}, 'ALLOCATION TO MULTI-MEMBER ASSEMBLIES': ASSEMBLY MARK 'A006', NO. PER "
           "ASSEMBLY 1."),
    ),
    # ---- ASSY: A006's own schedule, stated on the assembly sheet's own material list -------------
    "assy": (
        # A006's own material list states 82X10PL, 218 mm, qty 2. The earlier baseline copied the
        # capture's 82x10FL; the section row is now the capture's DISAGREES, never a MATCH.
        _e(6, "PL032", "section", "82x10PL", _ASSY_A006_PL032),
        _e(6, "PL032", "length_mm", 218, _ASSY_A006_PL032),
        _e(6, "PL032", "quantity", 2, _ASSY_A006_PL032),
        _e(6, "054X", "section", "250x90PFC", f"{_ASSY_A006} material list: '054X 250X90PFC 300+ 8178 1'"),
        _e(6, "055X", "section", "230x75PFC", f"{_ASSY_A006} material list: '055X 230X75PFC 300+ 8314 1'"),
    ),
    # ---- STRUCTURAL: the four column schedules, and the detail references on S401 -----------------
    "structure": (
        # COLUMN SCHEDULE, C1 — read from each sheet's OWN schedule table (defect 4). All four print
        # '89x6 SHS'; the capture recorded '89x5 SHS' on every one of them.
        _e(3, "C1", "section", "89x6 SHS", f"{_S100}, COLUMN SCHEDULE: 'C1  89x6 SHS'."),
        _e(4, "C1", "section", "89x6 SHS", f"{_S101}, COLUMN SCHEDULE: 'C1  89x6 SHS'."),
        _e(5, "C1", "section", "89x6 SHS", f"{_S102}, COLUMN SCHEDULE: 'C1  89x6 SHS'."),
        _e(6, "C1", "section", "89x6 SHS", f"{_S103}, COLUMN SCHEDULE: 'C1  89x6 SHS'."),

        # Detail 30/S102 — the detail the sheet DRAWS at this reference, from its own annotations.
        # The capture describes a NEIGHBOURING detail instead (defect 1), so this is a DISAGREES.
        _e(12, "30/S102", FIELD_DETAIL_CONTENT,
           "230PFC and 250PFC joined by a 75x5 SHS and an 89x6 SHS (C1); 10 mm cap plate; "
           "10 mm stiffener; 6 mm FWAR to PFC",
           f"{_S401}, DETAIL 30 / S102 (1:10): '230PFC', '250PFC', '75x5 SHS', '89x6 SHS (C1)', "
           "'10mm CAP PL 6mm FWAR TO PFC', '10mm STIFFENER'. The capture's own 30/S102 entry reads "
           "'bolted top plate connection' with a 90x45 top plate and 2xM12 bolts — a neighbouring "
           "detail's annotations, never this detail's."),
        # Detail 38/S101 — the one detail whose captured content matches what the sheet draws.
        _e(12, "38/S101", FIELD_DETAIL_CONTENT, "bolted end plate",
           f"{_S401}, DETAIL 38 / S101 (1:10): '250x240x10PL END PLATE 6 FWAR', B15/B17/B16, "
           "'8.8/S BOLTS'."),
    ) + _s401_fastener_sweep(),
}


def sarsfield_scorecards() -> dict[str, Scorecard]:
    """One Scorecard per capture document — the page numbers collide ACROSS documents, never within."""
    documents = sarsfield_documents()
    return {name: evaluate(expectations, documents[name], None, sarsfield_resolver(documents[name]))
            for name, expectations in SARSFIELD_EXPECTATIONS.items()}


def sarsfield_expectation_sets() -> tuple[SourceExpectationSet, ...]:
    """This set's expectations, each bound to the CONTENT IDENTITY of the reading it was read from.

    The binding is the reading's own digest, so the trust boundary
    (`app.validation.source_expectation_registry`) matches these expectations only to the Sarsfield
    reading itself — never to another project's drawing, another revision, or a differently-read
    page. Each set is project-agnostic (`project_id=None`): the identity is content.
    """
    documents = sarsfield_documents()
    return tuple(
        SourceExpectationSet(
            identity=reading_identity(documents[name]),
            expectations=expectations,
            resolver_factory=sarsfield_resolver,
            matcher=None,
            project_id=None,
            name=f"sarsfield:{name}",
        )
        for name, expectations in SARSFIELD_EXPECTATIONS.items()
    )
