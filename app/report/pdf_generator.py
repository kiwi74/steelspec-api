"""
SteelSpec PDF report generator — premium edition.

Pulls a project's real extracted data from Supabase and produces a
polished, professional steel schedule + connection report.

IMPORTANT DISTINCTION — this is a DATA REPORT, not a technical
drawing: tables, schedules, a cover page, prose. It has no geometry,
no dimensioned orthographic views, no to-scale member elevations.
The future drawing_generator module (Slice C, not built yet) is a
completely different tool that will consume 3D geometry from
cad_engine and produce actual fabrication drawings. Do not conflate
the two, and do not move this module under drawing_generator/ — the
two serve genuinely different purposes and audiences.
"""
from io import BytesIO
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white, black
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT

from app.supabase_client import supabase
from app.cad_engine.assembly_membership import assembly_membership_across_pages
from app.validation import evidence_quality
from app.validation import source_expectation_registry as evidence_registry
from app.validation.dxf_drop_accounting import headline_from_warnings

RUST = HexColor("#c4633a")
RUST_LIGHT = HexColor("#d4722a")
RUST_DARK = HexColor("#9e4e2c")
RUST_BG = HexColor("#faf1ec")
RUST_BORDER = HexColor("#eeddd3")
DARK_NAVY = HexColor("#141414")
INK = HexColor("#1a1a1a")
INK2 = HexColor("#444444")
GREY = HexColor("#8a857e")
GREY_LIGHT = HexColor("#b5b0a8")
BG = HexColor("#faf9f7")
BORDER = HexColor("#e9e5df")
BORDER_LIGHT = HexColor("#f1eee9")
GREEN = HexColor("#2d8a4e")
GREEN_BG = HexColor("#edf7f0")
AMBER = HexColor("#b07d18")
AMBER_BG = HexColor("#faf4e6")
BLUE = HexColor("#2d5f8a")
BLUE_BG = HexColor("#ecf2f8")
TABLE_ALT_ROW = HexColor("#faf8f6")

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 15 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

CONNECTION_TYPE_LABELS = {
    "bolted": "Bolted", "welded": "Welded",
    "bolted_and_welded": "Bolted & Welded", "unspecified": "Unspecified",
}


def _hex(c) -> str:
    return "#{:02x}{:02x}{:02x}".format(int(round(c.red * 255)), int(round(c.green * 255)), int(round(c.blue * 255)))


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="SectionLabel", fontName="Helvetica-Bold", fontSize=9.5, textColor=RUST, spaceAfter=2 * mm))
    styles.add(ParagraphStyle(name="SectionHeading", fontName="Helvetica-Bold", fontSize=17, textColor=INK, spaceAfter=2 * mm, leading=20))
    styles.add(ParagraphStyle(name="SectionDesc", fontName="Helvetica", fontSize=9.5, textColor=GREY, spaceAfter=5 * mm, leading=14))
    styles.add(ParagraphStyle(name="CellText", fontName="Helvetica", fontSize=8, textColor=INK, leading=11))
    styles.add(ParagraphStyle(name="CellTextMono", fontName="Helvetica", fontSize=7.5, textColor=INK2, leading=10))
    styles.add(ParagraphStyle(name="CellHeader", fontName="Helvetica-Bold", fontSize=7.5, textColor=white, leading=10))
    styles.add(ParagraphStyle(name="CardTitle", fontName="Helvetica-Bold", fontSize=11, textColor=INK, spaceAfter=1 * mm))
    styles.add(ParagraphStyle(name="CardMeta", fontName="Helvetica", fontSize=8, textColor=GREY, leading=12))
    return styles


def _draw_cover(canvas_obj, project: dict, reference_identity_text: str = ""):
    w, h = A4
    canvas_obj.saveState()
    canvas_obj.setFillColor(white)
    canvas_obj.rect(0, 0, w, h, fill=1, stroke=0)

    logo_x, logo_y = MARGIN, h - 28 * mm
    canvas_obj.setFillColor(RUST)
    canvas_obj.roundRect(logo_x, logo_y, 9 * mm, 9 * mm, 2 * mm, fill=1, stroke=0)
    canvas_obj.setFillColor(white)
    canvas_obj.setFont("Helvetica-Bold", 14)
    canvas_obj.drawCentredString(logo_x + 4.5 * mm, logo_y + 2.6 * mm, "S")

    canvas_obj.setFillColor(INK)
    canvas_obj.setFont("Helvetica-Bold", 11)
    canvas_obj.drawString(logo_x + 13 * mm, logo_y + 3 * mm, "STEELSPEC")

    canvas_obj.setFillColor(GREY)
    canvas_obj.setFont("Helvetica", 8)
    canvas_obj.drawRightString(w - MARGIN, logo_y + 3 * mm, "STRUCTURAL STEEL TAKEOFF REPORT")

    canvas_obj.setStrokeColor(BORDER)
    canvas_obj.setLineWidth(0.5)
    canvas_obj.line(MARGIN, logo_y - 8 * mm, w - MARGIN, logo_y - 8 * mm)

    canvas_obj.setFillColor(RUST)
    canvas_obj.setFont("Helvetica-Bold", 9)
    eyebrow_y = h - 65 * mm
    canvas_obj.drawString(MARGIN, eyebrow_y, "— STRUCTURAL STEEL TAKEOFF")

    name = project.get("name") or "Steel Takeoff Report"
    canvas_obj.setFillColor(INK)
    canvas_obj.setFont("Helvetica-Bold", 30)
    max_width = w - 2 * MARGIN
    title_y = eyebrow_y - 16 * mm
    words = name.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if canvas_obj.stringWidth(trial, "Helvetica-Bold", 30) > max_width and current:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    for i, line in enumerate(lines[:2]):
        canvas_obj.drawString(MARGIN, title_y - i * 12 * mm, line)

    subtitle_y = title_y - (len(lines[:2])) * 12 * mm - 8 * mm
    canvas_obj.setFillColor(GREY)
    canvas_obj.setFont("Helvetica", 12)
    canvas_obj.drawString(MARGIN, subtitle_y, "Structural Steel Schedule & Connection Report")

    divider_y = subtitle_y - 10 * mm
    canvas_obj.setStrokeColor(RUST)
    canvas_obj.setLineWidth(1.5)
    canvas_obj.line(MARGIN, divider_y, MARGIN + 30 * mm, divider_y)

    details = [
        ("Client", project.get("client")),
        ("Structural Engineer", project.get("structural_engineer")),
        ("Engineer Reference", project.get("engineer_reference")),
        ("Source File", project.get("source_file")),
        ("Date Generated", datetime.now().strftime("%d %B %Y")),
    ]
    detail_y = divider_y - 14 * mm
    for label, value in details:
        if not value:
            continue
        canvas_obj.setFillColor(GREY)
        canvas_obj.setFont("Helvetica", 9.5)
        canvas_obj.drawString(MARGIN, detail_y, label)
        canvas_obj.setFillColor(INK)
        canvas_obj.setFont("Helvetica-Bold", 10.5)
        canvas_obj.drawString(MARGIN + 44 * mm, detail_y, str(value))
        detail_y -= 8 * mm

    canvas_obj.restoreState()

    canvas_obj.saveState()
    footer_top = 52 * mm
    canvas_obj.setFillColor(BG)
    canvas_obj.rect(0, 0, w, footer_top, fill=1, stroke=0)
    canvas_obj.setStrokeColor(BORDER)
    canvas_obj.setLineWidth(0.5)
    canvas_obj.line(0, footer_top, w, footer_top)

    contact_y = footer_top - 12 * mm
    canvas_obj.setFillColor(RUST)
    canvas_obj.setFont("Helvetica-Bold", 9)
    canvas_obj.drawString(MARGIN, contact_y, "STEELSPEC")
    canvas_obj.setFillColor(GREY)
    canvas_obj.setFont("Helvetica", 8.5)
    contact_line = "steelspec.co.nz    \u2022    hello@steelspec.co.nz    \u2022    +64 9 123 4567"
    canvas_obj.drawString(MARGIN + 24 * mm, contact_y, contact_line)
    canvas_obj.drawRightString(w - MARGIN, contact_y, "Made in Aotearoa")

    disc_top = footer_top - 20 * mm
    disc_height = 24 * mm
    canvas_obj.setFillColor(white)
    canvas_obj.rect(MARGIN, disc_top - disc_height, w - 2 * MARGIN, disc_height, fill=1, stroke=0)
    canvas_obj.setStrokeColor(RUST)
    canvas_obj.setLineWidth(1.5)
    canvas_obj.line(MARGIN, disc_top - disc_height, MARGIN, disc_top)

    text = (
        "IMPORTANT: This report is an automated extraction of structural steel data from the "
        "uploaded design file. It is intended for estimating and fabrication planning purposes "
        "only. All quantities and connection details should be verified against the original "
        "structural drawings before fabrication. This report does not constitute engineering "
        "design or advice."
    )
    canvas_obj.setFillColor(INK2)
    canvas_obj.setFont("Helvetica", 7.5)
    _wrap_text_canvas(canvas_obj, text, MARGIN + 5 * mm, disc_top - 6 * mm, w - 2 * MARGIN - 10 * mm, 7.5, "Helvetica", 10)

    # Provenance metadata, subordinate to the disclaimer above it and inside the
    # same block. Rendered from the STORED identities on the member rows this
    # report read — never recomputed, never a fresh catalogue read.
    if reference_identity_text:
        canvas_obj.setFillColor(GREY)
        canvas_obj.setFont("Helvetica", 6.5)
        _wrap_text_canvas(
            canvas_obj, reference_identity_text,
            MARGIN + 5 * mm, disc_top - disc_height + 4 * mm,
            w - 2 * MARGIN - 10 * mm, 6.5, "Helvetica", 8.5,
        )
    canvas_obj.restoreState()


def _wrap_text_canvas(canvas_obj, text, x, y, max_width, font_size, font_name, line_height):
    words = text.split()
    line, lines = "", []
    for word in words:
        trial = f"{line} {word}".strip()
        if canvas_obj.stringWidth(trial, font_name, font_size) > max_width and line:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    for i, l in enumerate(lines):
        canvas_obj.drawString(x, y - i * line_height, l)


def _page_chrome(canvas_obj, doc_obj, project_name: str):
    canvas_obj.saveState()
    w, h = A4
    canvas_obj.setStrokeColor(RUST)
    canvas_obj.setLineWidth(0.6)
    canvas_obj.line(MARGIN, h - MARGIN, w - MARGIN, h - MARGIN)
    canvas_obj.setFont("Helvetica-Bold", 7.5)
    canvas_obj.setFillColor(RUST)
    canvas_obj.drawString(MARGIN, h - MARGIN + 3 * mm, "STEELSPEC")
    canvas_obj.setFont("Helvetica", 7.5)
    canvas_obj.setFillColor(GREY)
    canvas_obj.drawRightString(w - MARGIN, h - MARGIN + 3 * mm, project_name or "")

    canvas_obj.setStrokeColor(BORDER)
    canvas_obj.setLineWidth(0.5)
    canvas_obj.line(MARGIN, MARGIN, w - MARGIN, MARGIN)
    canvas_obj.setFont("Helvetica", 6.5)
    canvas_obj.setFillColor(GREY_LIGHT)
    canvas_obj.drawString(MARGIN, MARGIN - 5 * mm, f"Generated {datetime.now().strftime('%d %b %Y at %H:%M')}")
    canvas_obj.drawRightString(w - MARGIN, MARGIN - 5 * mm, f"Page {doc_obj.page}")
    canvas_obj.restoreState()


def _styled_table(data, col_widths, has_totals_row=False):
    table = Table(data, colWidths=col_widths, repeatRows=1)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), RUST),
        ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 5), ("BOTTOMPADDING", (0, 1), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, RUST_DARK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, BORDER_LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for i in range(1, len(data)):
        if i % 2 == 0:
            cmds.append(("BACKGROUND", (0, i), (-1, i), TABLE_ALT_ROW))
    if has_totals_row:
        cmds += [("LINEABOVE", (0, -1), (-1, -1), 1.2, INK), ("BACKGROUND", (0, -1), (-1, -1), RUST_BG)]
    table.setStyle(TableStyle(cmds))
    return table


def _metric_card(value: str, label: str, styles, accent=RUST):
    value_p = Paragraph(f'<font color="{_hex(INK)}"><b>{value}</b></font>',
                         ParagraphStyle("MetricValue", fontName="Helvetica-Bold", fontSize=22, leading=26, alignment=TA_CENTER))
    label_p = Paragraph(f'<font color="{_hex(GREY)}">{label.upper()}</font>',
                         ParagraphStyle("MetricLabel", fontName="Helvetica", fontSize=7.5, leading=10, alignment=TA_CENTER))
    content = [value_p, Spacer(1, 3 * mm), label_p]
    inner = Table([[content]], colWidths=[38 * mm])
    inner.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEABOVE", (0, 0), (-1, 0), 2.5, accent),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
    ]))
    return inner


# === The section match status (Milestone J5) ===
# Whether a member's section is settled is an ENGINEERING question, answered by
# the section authority boundary and persisted as steel_members.section_resolution.
# It is not a confidence question, so it is never computed from, and never
# downgraded by, the AI extraction confidence — those are shown separately.
#
# Only an EXACT resolution asserts a match. A refused substitution and an
# unresolved token are both shown as needing review, and a row whose resolution
# was never recorded (any row written before J5, or any matcher that cannot
# report one) gets a NEUTRAL review state: this report does not guess a match it
# cannot evidence. No scoring, ranking or confidence value takes part.
SECTION_STATUS_LABELS = {
    "EXACT": ("Confirmed", GREEN, "&#10003;"),
    "SUFFIX_FALLBACK": ("Substitution refused", AMBER, "&#9679;"),
    "NONE": ("Unresolved", AMBER, "&#9679;"),
}
SECTION_STATUS_UNRECORDED = ("Review", GREY, "&#9679;")


def _section_status_pill(resolution: str, styles):
    """The ENGINEERING status of a member's section, from section_resolution."""
    label, colour, glyph = SECTION_STATUS_LABELS.get(
        resolution if isinstance(resolution, str) else None, SECTION_STATUS_UNRECORDED,
    )
    return Paragraph(
        f'<font color="{_hex(colour)}"><b>{glyph}</b></font> '
        f'<font color="{_hex(colour)}">{label}</font>',
        styles["CellText"],
    )


def _confidence_pill(confidence: str, styles):
    """The AI EXTRACTION confidence, on its own terms.

    Deliberately makes no claim about the section: "Matched" and "Verify" were
    section-authority words decided by extraction confidence, which is exactly
    how an unmatched member came to be reported as matched. This only reports
    how sure the reader was.
    """
    tier = (confidence or "").lower()
    if tier == "low":
        colour = AMBER
    elif tier == "high":
        colour = INK2
    else:
        colour = GREY
    label = {"high": "High", "medium": "Medium", "low": "Low", "manual": "Manual"}.get(tier)
    if label is None:
        return Paragraph("-", styles["CellTextMono"])
    return Paragraph(f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])


#: MILESTONE 7B — the MEMBER's own review state, as the pipeline recorded it on the row. This
#: says whether the SYSTEM flagged the row for a human; it never says a human verified it, and no
#: value here is a synonym for "approved".
MEMBER_REVIEW_LABELS = {
    # The ordinary state. Deliberately NOT "Verified", "Approved" or "Confirmed": the member was
    # extracted and nothing in the pipeline flagged it — which is not the same as a human check.
    "extracted": ("Extracted", INK2, "&#9679;"),
    # The pipeline saying a human must look at this row: a conflicting mark definition, a refused
    # substitution, an unmatched section, or a low-confidence read.
    "review_required": ("Review required", AMBER, "&#9679;"),
}
#: A status the report cannot read — NULL, missing, or a value a future milestone wrote — is shown
#: as NOT STATED rather than defaulted to either state: a row whose review state cannot be read
#: must never be presented as settled.
MEMBER_REVIEW_UNRECORDED = ("Not stated", GREY, "&#9679;")


def _member_review_pill(review_status, styles):
    """The member's own review state, from `review_status` — and nothing more.

    It reports what the PIPELINE recorded about this row and makes no claim about the steel, the
    section or any human review. An unrecognised value falls back to NOT STATED, never to the
    ordinary state, so a future status cannot silently read as settled here.
    """
    label, colour, glyph = MEMBER_REVIEW_LABELS.get(
        review_status if isinstance(review_status, str) else None, MEMBER_REVIEW_UNRECORDED,
    )
    return Paragraph(
        f'<font color="{_hex(colour)}"><b>{glyph}</b></font> '
        f'<font color="{_hex(colour)}">{label}</font>',
        styles["CellText"],
    )


#: STAGE 7D — how each of the RESOLVER's own reasons is worded in the schedule. It is a wording
#: map, not a second vocabulary: the keys are `app.cad_engine.assembly_membership`'s constants, and
#: a reason this map does not know falls back to the resolver's own "no capture" wording rather
#: than to a confident one.
_ASSEMBLY_MEMBERSHIP_LABELS = {
    "EXPLICIT_SOURCE_STATEMENT": ("explicit source statement", INK2),   # + the reference itself
    "CONFLICTING_ASSEMBLY": ("Conflicting", AMBER),
    "NO_ASSEMBLY_REFERENCE": ("Not stated", GREY),
    "MARK_NOT_FOUND": ("No captured row", GREY),
    "UNREADABLE_EXTRACTION": ("Evidence unreadable", GREY),
    "NO_CAPTURE": ("Evidence unavailable", GREY),
}
#: Shown when an applicable drawing's captures could not be READ at all. The page set is then
#: incomplete and any mark's result could be wrong, so every member says so rather than showing a
#: result the report cannot stand behind. The wording is the resolver's own `NO_CAPTURE` wording.
_ASSEMBLY_UNAVAILABLE = ("Evidence unavailable", GREY)


def _assembly_membership_pill(membership, *, unavailable: bool, styles):
    """The assembly a member's OWN source statement names, as the resolver reported it.

    `EXPLICIT` here means exactly what the resolver means by it — **a recorded source statement**,
    recorded off the drawing. It is NOT human approval, and no label this function can produce says
    Verified, Approved or reviewed. A member the source does not place in an assembly reads
    `Not stated`; two different references read `Conflicting` and NEITHER is chosen; a reading that
    could not be made at all reads its own unavailable wording. The source page the statement was
    read from is printed beneath, verbatim, when the resolver supplies it.
    """
    if unavailable:
        label, colour = _ASSEMBLY_UNAVAILABLE
        return Paragraph(f'<font color="{_hex(colour)}"><b>&#9679;</b></font> '
                         f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])
    reason = getattr(membership, "reason", None)
    reference = getattr(membership, "assembly_reference", None)
    label, colour = _ASSEMBLY_MEMBERSHIP_LABELS.get(reason, _ASSEMBLY_UNAVAILABLE)
    if reason == "EXPLICIT_SOURCE_STATEMENT" and reference:
        label = f"{reference} — {label}"
    lines = [f'<font color="{_hex(colour)}"><b>&#9679;</b></font> '
             f'<font color="{_hex(colour)}">{label}</font>']
    if reason == "EXPLICIT_SOURCE_STATEMENT":
        for provenance in getattr(membership, "provenance", ()) or ():
            lines.append(f'<font color="{_hex(GREY)}" size="7">{provenance}</font>')
    return Paragraph("<br/>".join(lines), styles["CellText"])


#: STAGE 7H — the wording for a reviewed length that cannot be shown, and `Not reviewed` for a
#: mark no package reviewed. It is a wording map for `app.report.reviewed_lengths`'s own states;
#: a state it does not know falls back to the unavailable wording rather than to a confident one.
_REVIEWED_LENGTH_NOT_REVIEWED = ("Not reviewed", GREY)
_REVIEWED_LENGTH_AMBIGUOUS = ("Ambiguous", AMBER)
_REVIEWED_LENGTH_UNAVAILABLE = ("Unavailable", GREY)
#: STAGE 7I-D — the review was recorded against evidence that has since changed, so its values
#: are withheld. "Stale" means ONLY that: it does NOT mean the reviewed length is wrong, that it
#: disagrees with the current extracted length, or that anything was verified.
_REVIEWED_LENGTH_STALE = ("Stale", AMBER)


def _reviewed_length_pill(mark, reviewed, styles, *, duplicate_marks=frozenset()):
    """The length a human REVIEWED for this mark — shown apart from, never in place of, the
    extracted one.

    `Not reviewed` means no review package recorded one for this mark. `Ambiguous` means a bare
    mark does NOT identify one member, so no value is chosen — either more than one review
    package recorded one for the mark, or the SCHEDULE ITSELF carries the mark on more than one
    member row (`duplicate_marks`, STAGE 7I-B). `Stale` (STAGE 7I-D) means the recorded review's
    evidence has changed since it was recorded, so the value is withheld — it does NOT mean the
    reviewed length is wrong or disagrees with the current extracted length. `Unavailable` means
    the recorded review state could not be read. A shown value is the reviewer's own number with
    the recorded revision and review package beneath it — provenance, and NOT a claim that the
    length is verified, approved or technically correct.
    """
    if not getattr(reviewed, "available", False):
        label, colour = _REVIEWED_LENGTH_UNAVAILABLE
        return Paragraph(f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])
    label, colour = _REVIEWED_LENGTH_AMBIGUOUS
    ambiguous = Paragraph(f'<font color="{_hex(colour)}"><b>&#9679;</b></font> '
                          f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])
    if mark in reviewed.ambiguous_marks:
        return ambiguous
    entry = reviewed.by_mark.get(mark)
    if entry is None:
        label, colour = _REVIEWED_LENGTH_NOT_REVIEWED
        return Paragraph(f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])
    # A reviewed value exists for this mark, but the review was computed against evidence that has
    # since changed: the value is withheld (its provenance with it).
    if getattr(reviewed, "stale", False):
        label, colour = _REVIEWED_LENGTH_STALE
        return Paragraph(f'<font color="{_hex(colour)}"><b>&#9679;</b></font> '
                         f'<font color="{_hex(colour)}">{label}</font>', styles["CellText"])
    # A reviewed value exists for this mark, but the mark names more than one schedule member:
    # it cannot be shown against either row without implying it belongs to a particular physical
    # member, so neither is shown.
    if mark in duplicate_marks:
        return ambiguous
    return Paragraph(
        f'{entry.length_mm:.0f}<br/>'
        f'<font color="{_hex(GREY)}" size="6.5">rev {entry.review_revision}'
        f' &middot; {entry.review_package_id}</font>',
        styles["CellText"],
    )


def _duplicate_member_marks(members) -> frozenset:
    """The member marks this schedule carries on MORE THAN ONE row.

    STAGE 7I-B. A reviewed length is recorded against a bare MARK, and a mark that the schedule
    lists twice does not identify one member — so a value read against it cannot be shown on
    either row without implying it belongs to a particular physical member. The count is taken
    from the schedule's OWN rows and nothing else: no identity is inferred, no row is merged or
    dropped, and a mark carried by a single member (the ordinary case) is absent from the result.
    A blank or non-string mark names no member and is never counted.
    """
    counts: dict[str, int] = {}
    for member in members or ():
        mark = (member or {}).get("mark")
        if isinstance(mark, str) and mark.strip():
            counts[mark] = counts.get(mark, 0) + 1
    return frozenset(mark for mark, count in counts.items() if count > 1)


def _type_pill(conn_type: str, styles):
    label = CONNECTION_TYPE_LABELS.get(conn_type, (conn_type or "Unspecified").title())
    color = RUST if "bolt" in (conn_type or "") else BLUE
    return Paragraph(f'<font color="{_hex(color)}"><b>{label}</b></font>', styles["CellText"])


# ---------------------------------------------------------------------------
# REFERENCE-DATA PROVENANCE (Milestone J6). Metadata, and only metadata.
#
# The report describes the identity records ALREADY STORED on the member rows
# it read. It never constructs a SectionMatcher, never queries steel_sections
# and never computes a digest — so it is structurally incapable of presenting
# today's catalogue as the reference dataset a member was resolved against,
# and incapable of inventing an identity for a row that recorded none.
#
# This line must not affect member matching, resolution, geometry, quantities,
# weights, schedule rows, status pills, confidence or review decisions. It is
# drawn on the cover only, inside the existing footer/disclaimer block.
# ---------------------------------------------------------------------------

IDENTITY_NOT_RECORDED_TEXT = (
    "Reference data: no reference-data identity was recorded for the members in this schedule."
)
IDENTITY_MULTI_TEXT = (
    "Reference data: this schedule spans more than one reference-data identity — "
)
IDENTITY_UNREADABLE_TEXT = (
    "Reference data: identity records are present on {rows} of this schedule's member rows but "
    "could not be read, so none are displayed."
)

# The three accepted keys, and the only shape this report will read. A stored
# value that is anything else is reported as unreadable rather than partially
# printed or silently treated as absent.
_IDENTITY_KEYS = ("source_kind", "identity_status", "reference_data_digest")

_UNREADABLE = object()


def _stored_identity(value):
    """
    One member row's stored reference identity as its three accepted values, or
    None when the row carries none, or `_UNREADABLE` when the row carries a
    value this report cannot read.

    NULL is the recorded absence: every row written before this column existed,
    and every row written by a matcher that declared no identity, stores SQL
    NULL, which reads back here as None and means "no identity was recorded for
    this row" — not "an identity is present and unreadable". That distinction is
    the whole point of persisting the absence, so it is drawn explicitly.

    Read-only and total: it never raises and never fills anything in. The three
    outcomes are kept distinct because collapsing them would be a claim — a
    record that cannot be read is not the same as a record that is absent.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        return _UNREADABLE
    if set(value.keys()) != set(_IDENTITY_KEYS):
        return _UNREADABLE
    source_kind = value.get("source_kind")
    identity_status = value.get("identity_status")
    digest = value.get("reference_data_digest")
    if not isinstance(source_kind, str) or not source_kind:
        return _UNREADABLE
    if not isinstance(identity_status, str) or not identity_status:
        return _UNREADABLE
    if not (
        isinstance(digest, str)
        and len(digest) == 64
        and all(c in "0123456789abcdef" for c in digest)
    ):
        return _UNREADABLE
    return (source_kind, identity_status, digest)


def _reference_identity_provenance(members) -> str:
    """
    The report's provenance line, from the stored identities only.

    CASE A — exactly one distinct recorded identity: render it, using its own
             stored values.
    CASE B — no member recorded an identity: say so neutrally. No digest is
             invented and today's catalogue is never shown.
    CASE C — more than one distinct recorded identity: say the schedule spans
             more than one, and list every distinct stored digest, sorted. None
             is selected and none is presented as current.

    A row whose stored value is present but unreadable produces its own
    statement instead — the report cannot honestly say "none was recorded" for
    a row that has one, and will not print a value it did not store. This case
    is unreachable from the production writer, which only ever stores the
    projection's three keys.
    """
    records = set()
    unreadable_rows = 0
    for member in members:
        parsed = _stored_identity((member or {}).get("reference_data_identity"))
        if parsed is _UNREADABLE:
            unreadable_rows += 1
        elif parsed is not None:
            records.add(parsed)

    if unreadable_rows:
        return IDENTITY_UNREADABLE_TEXT.format(rows=unreadable_rows)
    if not records:
        return IDENTITY_NOT_RECORDED_TEXT
    if len(records) == 1:
        source_kind, identity_status, digest = next(iter(records))
        return f"Reference data: {source_kind} · {identity_status} · {digest}"
    digests = sorted({digest for (_, _, digest) in records})
    return IDENTITY_MULTI_TEXT + ", ".join(digests)


def generate_report_pdf(project_id: str) -> bytes:
    styles = _styles()

    project = supabase.table("projects").select("*").eq("id", project_id).single().execute().data
    members = supabase.table("steel_members").select("*").eq("project_id", project_id).order("mark").execute().data
    connections = (
        supabase.table("connections")
        .select("*, bolt_groups(*), weld_details(*), connection_plates(*), connection_members(steel_members(mark, section_name))")
        .eq("project_id", project_id).execute().data
    )

    # SOURCE-EVIDENCE QUALITY — per drawing, the comparison of its recorded reading against the
    # expectations a human recorded for it. A drawing nobody has recorded expectations for is
    # NOT_EVALUATED and its values print unchanged; a capture read that fails degrades to
    # NOT_EVALUATED, never to an error, because the report must still print. Nothing here is
    # persisted and nothing is written.
    from app.engineering_data.page_extraction_capture import accumulated_page_mappings
    from app.engineering_data.repository import (
        document_for_drawing,
        drawing_sets_for_project,
        drawings_for_drawing_set,
        page_extraction_captures_for_drawing,
    )
    from app.report.reviewed_lengths import reviewed_lengths_for_project

    quality_by_drawing: dict[str, object] = {}
    captures_by_drawing: dict[str, tuple] = {}

    def _captures_for(drawing_id: str):
        """This drawing's recorded capture rows, cached — or (None, True) when the read fails.

        ONE read per drawing, shared by the source-evidence quality and by the assembly-membership
        derivation below, so the report never reads a drawing's captures twice and never adds a
        second, differently-scoped capture query.
        """
        if drawing_id not in captures_by_drawing:
            try:
                captures_by_drawing[drawing_id] = (page_extraction_captures_for_drawing(drawing_id), False)
            except Exception:
                captures_by_drawing[drawing_id] = (None, True)
        return captures_by_drawing[drawing_id]

    def _source_document_sha256(drawing_id: str):
        """The J61 `content_sha256` of this drawing's source document, or None.

        ONE narrow read through the repository's own `document_for_drawing`. A drawing that names
        no document (DXF, or one created before J61), a NULL hash — IDENTITY NOT PROVEN, never a
        wildcard — and a read that fails all return None, so the caller states NO source hash and
        a document-scoped expectation does not match. Nothing is inferred from a file name, a
        drawing number or the reading's digest.
        """
        try:
            document = document_for_drawing(drawing_id)
        except Exception:
            return None
        value = document.get("content_sha256") if isinstance(document, dict) else None
        return value if isinstance(value, str) and value else None

    def _quality_for(connection: dict):
        drawing_id = connection.get("source_drawing_id")
        if not drawing_id:
            return evidence_quality.NO_EVIDENCE
        if drawing_id not in quality_by_drawing:
            try:
                rows, unreadable = _captures_for(drawing_id)
                if unreadable:
                    raise RuntimeError("the drawing's captures could not be read")
                quality_by_drawing[drawing_id] = evidence_registry.evidence_quality_for_captures(
                    rows, project_id=project_id,
                    document_sha256=_source_document_sha256(drawing_id))
            except Exception:
                # STAGE 4F — a FAILED READ is not "no expectation set exists". The reading was
                # never obtained, so every value stays visibly unverified and says so.
                quality_by_drawing[drawing_id] = evidence_quality.UNAVAILABLE_EVIDENCE
        return quality_by_drawing[drawing_id]

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=22 * mm)
    story = []
    project_name = project.get("name") or "Untitled project"

    story.append(PageBreak())

    total_weight_kg = sum(float(m.get("total_weight_kg") or 0) for m in members)
    unique_sections = len(set(m.get("section_name") for m in members if m.get("section_name")))

    story.append(Paragraph("SUMMARY", styles["SectionLabel"]))
    story.append(Paragraph("Project Summary", styles["SectionHeading"]))
    story.append(Paragraph(
        "Key figures extracted from the uploaded structural model, calculated automatically against the NZ/AU steel section database.",
        styles["SectionDesc"],
    ))

    cards = [[
        _metric_card(str(len(members)), "Members", styles),
        _metric_card(str(unique_sections), "Sections", styles, accent=BLUE),
        _metric_card(str(len(connections)), "Connections", styles, accent=RUST_DARK),
        _metric_card(f"{total_weight_kg / 1000:.2f}t", "Total Weight", styles, accent=GREEN),
    ]]
    card_table = Table(cards, colWidths=[CONTENT_WIDTH / 4] * 4)
    card_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(card_table)

    # A DXF SOURCE THAT DISCARDED EVIDENCE (Milestone J11). The four figures
    # above count only what was extracted. When the DXF reader recorded that it
    # did not extract something, the report says so HERE, beside those figures,
    # so the totals cannot be read as a claim that the drawing was fully read.
    # The detail — how many, and why — is in Data Quality Notes below, from the
    # same accounting, which the DXF path now persists exactly as the PDF path
    # persists its own warnings. No disclosure means nothing was discarded,
    # never that nothing was checked.
    dxf_disclosure = headline_from_warnings(project.get("warnings"))
    if dxf_disclosure:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            f"<b>Extraction not complete.</b> {dxf_disclosure} The figures above cover only "
            "the members that were extracted. See Data Quality Notes for what was not "
            "extracted, and why.",
            ParagraphStyle("DXFAccounting", fontName="Helvetica", fontSize=9.5, textColor=GREY,
                           leading=14, backColor=BG,
                           borderPadding=(5 * mm, 5 * mm, 5 * mm, 5 * mm)),
        ))
    story.append(Spacer(1, 10 * mm))

    story.append(Paragraph("SCHEDULE", styles["SectionLabel"]))
    story.append(Paragraph("Steel Member Schedule", styles["SectionHeading"]))
    story.append(Paragraph(
        "Every structural steel member extracted from the design file, matched against the steel section database with calculated weights.",
        styles["SectionDesc"],
    ))

    # ASSEMBLY MEMBERSHIP (STAGE 7D) — derived HERE, at report time, from the project's OWN
    # captured pages, by the EXISTING explicit-only resolver. Nothing is persisted and no second
    # membership rule is written: the resolver's own state, reason and provenance are what the
    # schedule prints. The pages are EVERY drawing of this project — enumerated from the project's
    # own drawing sets, the existing authorized repository path — read through the SAME cached,
    # project-scoped boundary used above. A mark's assembly can be stated on a sheet other than its
    # own (an assembly drawing lists its members), and a sheet that states one can have no member
    # or connection row of its own, so the WHOLE set is used: enumerating only the drawings its
    # persisted rows happen to name could hide a cross-drawing conflict (STAGE 7E).
    def _membership_by_mark():
        # The project's drawings, from the project's own drawing sets — never from the member and
        # connection rows, whose `source_drawing_id` set is a subset of these and would omit a
        # captured sheet that produced no persisted row. Deduplicated and sorted, so the page order
        # the resolver reconciles over is deterministic. An enumeration the report cannot complete
        # is a page set it cannot vouch for: every member says so, exactly as an unreadable
        # capture does below.
        unavailable = False
        try:
            drawing_ids = sorted({
                drawing_id
                for drawing_set in (drawing_sets_for_project(project_id) or [])
                if isinstance((drawing_set or {}).get("id"), str) and drawing_set.get("id")
                for drawing in (drawings_for_drawing_set(drawing_set["id"]) or [])
                for drawing_id in [(drawing or {}).get("id")]
                if isinstance(drawing_id, str) and drawing_id
            })
        except Exception:
            drawing_ids = []
            unavailable = True
        pages: list = []
        for drawing_id in drawing_ids:
            rows, unreadable = _captures_for(drawing_id)
            if unreadable:
                # A drawing the report cannot read is a page set it cannot vouch for, so EVERY
                # member says so rather than showing a result that could be wrong.
                unavailable = True
                continue
            pages.extend(accumulated_page_mappings(rows or []))
        derived = {}
        for member in members:
            mark = (member or {}).get("mark")
            if isinstance(mark, str) and mark.strip():
                derived[mark] = assembly_membership_across_pages(mark, pages)
        return derived, unavailable

    membership_by_mark, membership_unavailable = _membership_by_mark()

    # REVIEWED MEMBER LENGTHS (STAGE 7H) — the length a human reviewer recorded for a member,
    # read from the project's CURRENT recorded review revision through the EXISTING review read,
    # with the report's own client so it is the same authorized boundary. NOTHING here overwrites
    # the extracted `length_mm` the Length (mm) column prints: the reviewed value is shown in its
    # own column, so an extracted length can never read as a reviewed one. A project with no
    # recorded review, and a review state that cannot be read, are both stated rather than raised.
    reviewed_lengths = reviewed_lengths_for_project(project_id, client=supabase)
    # A mark the schedule carries on more than one row cannot take a reviewed length (STAGE 7I-B).
    duplicate_member_marks = _duplicate_member_marks(members)

    has_source_pages = any(m.get("source_page") for m in members)
    if has_source_pages:
        header = [Paragraph(h, styles["CellHeader"]) for h in
                  ["Mark", "Section", "Length (mm)", "Qty", "Total (kg)", "Source",
                   "Section Status", "AI Confidence", "Review", "Assembly Membership",
                   "Reviewed Length"]]
    else:
        header = [Paragraph(h, styles["CellHeader"]) for h in
                  ["Mark", "Section", "Grade", "Length (mm)", "Qty", "kg/m", "Total (kg)",
                   "Section Status", "AI Confidence", "Review", "Assembly Membership",
                   "Reviewed Length"]]
    data = [header]
    for m in members:
        w = float(m.get("total_weight_kg") or 0)
        if has_source_pages:
            source = "-"
            if m.get("source_drawing") or m.get("source_page"):
                bits = [b for b in [m.get("source_drawing"), f"p{m['source_page']}" if m.get("source_page") else None] if b]
                source = " ".join(bits) if bits else "-"
            data.append([
                Paragraph(m.get("mark") or "-", styles["CellText"]),
                Paragraph(m.get("section_name") or m.get("section_name_raw") or "?", styles["CellTextMono"]),
                Paragraph(f'{m.get("length_mm"):.0f}' if m.get("length_mm") else "NOT SPECIFIED", styles["CellTextMono"]),
                Paragraph(str(m.get("quantity") or 1), styles["CellTextMono"]),
                Paragraph(f"{w:.1f}" if w else "-", styles["CellTextMono"]),
                Paragraph(source, styles["CellTextMono"]),
                _section_status_pill(m.get("section_resolution"), styles),
                _confidence_pill(m.get("confidence"), styles),
                # MILESTONE 7B — the member's own review state, so a row the pipeline flagged
                # can never be mistaken for a settled fabrication record.
                _member_review_pill(m.get("review_status"), styles),
                _assembly_membership_pill(membership_by_mark.get(m.get("mark")),
                                          unavailable=membership_unavailable, styles=styles),
                _reviewed_length_pill(
                    m.get("mark"), reviewed_lengths, styles,
                    duplicate_marks=duplicate_member_marks),
            ])
        else:
            data.append([
                Paragraph(m.get("mark") or "-", styles["CellText"]),
                Paragraph(m.get("section_name") or m.get("section_name_raw") or "?", styles["CellTextMono"]),
                Paragraph(m.get("grade") or "-", styles["CellText"]),
                Paragraph(f'{m.get("length_mm"):.0f}' if m.get("length_mm") else "-", styles["CellTextMono"]),
                Paragraph(str(m.get("quantity") or 1), styles["CellTextMono"]),
                Paragraph(f'{m.get("weight_per_metre"):.1f}' if m.get("weight_per_metre") else "-", styles["CellTextMono"]),
                Paragraph(f"{w:.1f}" if w else "-", styles["CellTextMono"]),
                _section_status_pill(m.get("section_resolution"), styles),
                _confidence_pill(m.get("confidence"), styles),
                _member_review_pill(m.get("review_status"), styles),
                _assembly_membership_pill(membership_by_mark.get(m.get("mark")),
                                          unavailable=membership_unavailable, styles=styles),
                _reviewed_length_pill(
                    m.get("mark"), reviewed_lengths, styles,
                    duplicate_marks=duplicate_member_marks),
            ])

    totals_row_len = len(header)
    blank_cells = [""] * (totals_row_len - 2)
    # One cell per column, in both branches. The sourced row is derived from `len(header)` and
    # grows with it; the legacy row is written out and was extended by the Reviewed Length column.
    data.append(blank_cells + [Paragraph(f"<b>{total_weight_kg:.1f}</b>", styles["CellText"]), ""] if has_source_pages else
                ["", "", "", "", "", "", Paragraph(f"<b>{total_weight_kg:.1f}</b>", styles["CellText"]),
                 "", "", "", "", ""])

    # STAGE 7H — the Reviewed Length column is added within the SAME content width; the existing
    # columns are narrowed to make room rather than the table being allowed to overflow.
    if has_source_pages:
        col_widths = [12 * mm, 19 * mm, 14 * mm, 9 * mm, 13 * mm, 14 * mm, 21 * mm, 19 * mm,
                      17 * mm, 20 * mm, 20 * mm]
    else:
        col_widths = [11 * mm, 15 * mm, 12 * mm, 14 * mm, 9 * mm, 11 * mm, 12 * mm, 20 * mm,
                      19 * mm, 17 * mm, 20 * mm, 20 * mm]
    story.append(_styled_table(data, col_widths, has_totals_row=True))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f'<font color="{_hex(RUST)}"><b>Total structural steel weight: {total_weight_kg:.0f} kg ({total_weight_kg / 1000:.2f} tonnes)</b></font>',
        ParagraphStyle("Tonnage", fontName="Helvetica-Bold", fontSize=12, alignment=TA_RIGHT),
    ))

    story.append(PageBreak())
    story.append(Paragraph("CONNECTIONS", styles["SectionLabel"]))
    story.append(Paragraph("Connection Summary", styles["SectionHeading"]))

    if connections:
        story.append(Paragraph(
            "Connections identified in the design file with bolt, weld, and plate details as specified, cross-referenced to the members they join.",
            styles["SectionDesc"],
        ))
        # STAGE 4 — what each status label means, printed ONCE for the whole report so the rows
        # stay readable. The wording is `evidence_quality`'s own, the same sentences the review
        # page prints, so the report and the reviewer surface cannot describe a status two ways.
        story.append(Paragraph(
            _evidence_quality_legend(),
            ParagraphStyle("EvidenceLegend", fontName="Helvetica", fontSize=8.5, textColor=GREY,
                           leading=12, backColor=BG,
                           borderPadding=(4 * mm, 4 * mm, 4 * mm, 4 * mm)),
        ))
        story.append(Spacer(1, 4 * mm))
        for idx, c in enumerate(connections, start=1):
            story.append(KeepTogether(_connection_card(c, idx, styles, quality=_quality_for(c))))
            story.append(Spacer(1, 5 * mm))
    else:
        story.append(Paragraph(
            "No connection details were identified in this file. Connection extraction (bolts, plates, welds) covers "
            "models where the engineer has specified this information explicitly in the drawing — it may not be "
            "present in every source file.",
            ParagraphStyle("Note", fontName="Helvetica", fontSize=9.5, textColor=GREY, leading=14, backColor=BG,
                           borderPadding=(5 * mm, 5 * mm, 5 * mm, 5 * mm)),
        ))

    # STAGE 4D — the MEMBER-addressed evidence, in its OWN section. These are the fields a MEMBER
    # states (its bolt group and its assembly reference), resolved at the member's own mark and
    # page; they are not the connection's fields and a member mark is never treated as a
    # connection reference. Each status LABEL's meaning is the shared one printed in the legend
    # above this section, so the tables stay readable however long the member list is.
    story.extend(_member_evidence_section(_member_evidence_rows(members, _quality_for), styles))

    unmatched = project.get("unmatched_sections") or []
    if unmatched:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("UNMATCHED SECTIONS", styles["SectionLabel"]))
        story.append(Paragraph("The following section callouts could not be matched to the steel section database and require manual review:", styles["SectionDesc"]))
        for s in unmatched:
            story.append(Paragraph(f"&bull; {s}", styles["CellText"]))

    warnings = project.get("warnings") or []
    if warnings:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("DATA QUALITY NOTES", styles["SectionLabel"]))
        # The wording is deliberately neutral about WHERE the note came from
        # (Milestone J11): this list now carries the DXF reader's own drop
        # accounting as well as the PDF path's validation findings, and the
        # earlier "the validation system flagged" preamble would have been
        # false for every DXF project — the reader records those, not the
        # validation rules. What is true of both is kept: they are notes
        # recorded during extraction, and they are not necessarily errors.
        story.append(Paragraph(
            "The following was recorded during extraction. These are not necessarily "
            "errors, but should be reviewed before relying on this schedule:",
            styles["SectionDesc"],
        ))
        for w in warnings:
            story.append(Paragraph(f"&bull; {w}", ParagraphStyle(
                "WarningItem", fontName="Helvetica", fontSize=9, textColor=AMBER, leading=13, spaceAfter=2 * mm,
            )))

    def _on_page(canvas_obj, doc_obj):
        if doc_obj.page == 1:
            _draw_cover(canvas_obj, project, _reference_identity_provenance(members))
        else:
            _page_chrome(canvas_obj, doc_obj, project_name)

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return buffer.getvalue()


#: The human name of each assessed field, for the rows and notes this report prints.
_EVIDENCE_FIELD_LABEL = {
    evidence_quality.FIELD_BOLT_SIZES: "Bolts",
    evidence_quality.FIELD_BOLT_GRADE: "Bolt grade",
    evidence_quality.FIELD_PLATE_THICKNESS: "Plate",
    evidence_quality.FIELD_CONNECTION_CONTENT: "Connection type",
    evidence_quality.FIELD_WELD_REQUIREMENT: "Weld",
    evidence_quality.FIELD_BOLT_GROUP: "Bolt group",
    evidence_quality.FIELD_ASSEMBLY_REFERENCE: "Assembly reference",
}


def _qualified(value: str, quality, page, reference, field: str) -> str:
    """A specification value with the recorded comparison's own label appended.

    EVERY status is labelled, `AGREES` and `NOT_EVALUATED` included (see
    `evidence_quality.qualification`): a value nobody has compared must not sit in a
    specification table looking like a verified one. The label is a TOKEN — what it means is
    printed once, in this report's legend — so a row stays a row.
    """
    # The row's value belongs to a CONNECTION, so the lookup states that kind: a field stated at
    # a MEMBER's mark can never be qualified by a connection's detail reference.
    status = quality.status_for(evidence_quality.ADDRESS_CONNECTION_DETAIL, page, reference, field)
    return f"{value}  [{evidence_quality.qualification(status)}]"


def _evidence_gap(field: str, quality, page, reference) -> str:
    """The row text for a field the RECORDED SOURCE states and the capture never carried.

    It says exactly that, and nothing more: the capture is the thing that lacks the value. It
    never claims the feature is physically absent — "no bolt group was recorded" and "there are
    no bolts" are different statements, and this report makes only the first.
    """
    label = evidence_quality.qualification(evidence_quality.NOT_IN_CAPTURE)
    noun = _EVIDENCE_FIELD_LABEL.get(field, field).lower()
    return (f"not recorded in the capture — the recorded source states a {noun} here; "
            f"this does NOT show it is absent  [{label}]")


def _assessment_note(quality, page, reference) -> str:
    """The card's own source-evidence sentence, or "" when every assessed value AGREES.

    Composed from the SAME vocabulary the rows carry, so a reader who sees the note and a reader
    who sees a row are told the same thing in the same words.
    """
    # ONLY the fields a CONNECTION address can carry. A member-keyed field is not this card's to
    # state: listing it as NOT COMPARED would say something about a value the card does not
    # render, and would read as a gap in the connection's evidence rather than a different
    # question with a different address.
    statuses = {
        field: quality.status_for(evidence_quality.ADDRESS_CONNECTION_DETAIL, page, reference, field)
        for field in evidence_quality.EVIDENCE_FIELDS
        if evidence_quality.field_address_kind(field) == evidence_quality.ADDRESS_CONNECTION_DETAIL
    }
    if all(status == evidence_quality.AGREES for status in statuses.values()):
        return ""
    if all(status == evidence_quality.NOT_EVALUATED for status in statuses.values()):
        # STAGE 4F — the cause comes from the RESOLVER's own diagnostic, never from a guess here.
        # In this branch every connection-addressed field failed the same way (a per-value outcome
        # would have made it compared), so one field's reason speaks for the card.
        reason = quality.reason_for(evidence_quality.ADDRESS_CONNECTION_DETAIL, page, reference,
                                    next(iter(statuses)))
        if reason == evidence_quality.REASON_EVIDENCE_UNAVAILABLE:
            return ("source-evidence quality: NOT COMPARED — the recorded evidence could not be "
                    "read for this drawing, so every value here is unverified")
        if reason == evidence_quality.REASON_IDENTITY_MISSING:
            return ("source-evidence quality: NOT COMPARED — the page or detail reference this "
                    "value would be compared at is not recorded, so it is unverified")
        if reason == evidence_quality.REASON_NO_EXPECTATION_SET:
            return ("source-evidence quality: NOT COMPARED — no recorded comparison exists for "
                    "this drawing, so every value here is unverified")
        return ("source-evidence quality: NOT COMPARED — no comparison applies to this value; "
                "it is unverified")
    named = "; ".join(
        f"{_EVIDENCE_FIELD_LABEL[field]}: {evidence_quality.qualification(status)}"
        for field, status in statuses.items() if status != evidence_quality.AGREES)
    return f"source-evidence quality: {named}"


def _member_evidence_rows(members, quality_for) -> tuple[tuple[str, object, str, str], ...]:
    """One row per (member, MEMBER-addressed field): `(mark, page, field, status)`.

    The SAME comparison the reviewer surfaces use — `evidence_quality.fields_at(ADDRESS_MEMBER_MARK)`
    and the typed `status_for(ADDRESS_MEMBER_MARK, page, mark, field)` — resolved at the MEMBER's
    own mark and the page the schedule states for it. Nothing here looks at a connection, a nearby
    detail reference, a shared mark or a drawing's geometry, so no member-to-connection or
    member-to-assembly association is invented; and a member whose mark or page matches no recorded
    expectation resolves to NOT_EVALUATED rather than borrowing a neighbour's status.

    A row with no mark carries no identity and is skipped rather than given one — the same rule the
    pipeline applies when it consolidates members.
    """
    rows: list[tuple[str, object, str, str, str]] = []
    member_fields = evidence_quality.fields_at(evidence_quality.ADDRESS_MEMBER_MARK)
    for member in members or ():
        mark = member.get("mark") if isinstance(member, dict) else None
        if not isinstance(mark, str) or not mark.strip():
            continue
        page = member.get("source_page")
        quality = quality_for(member)
        for field in member_fields:
            status = quality.status_for(evidence_quality.ADDRESS_MEMBER_MARK, page, mark, field)
            rows.append((mark, page, field, status,
                         # STAGE 4F — the diagnostic, separate from the status.
                         quality.reason_for(evidence_quality.ADDRESS_MEMBER_MARK,
                                            page, mark, field)))
    return tuple(rows)


def _member_evidence_section(member_evidence, styles) -> list:
    """The MEMBER EVIDENCE section — its own section, or NOTHING AT ALL when there are no rows.

    A member's bolt group and assembly reference are the member's OWN fields; they are printed
    apart from the connection cards, and no connection is named here, because a member mark is
    not a connection reference. Each row's Status is the shared LABEL (`qualification`), whose
    meaning is the shared sentence in the report's Source-evidence quality legend — one copy for
    the whole report, so the section stays readable however long the member list is and the two
    surfaces cannot describe a status differently.
    """
    if not member_evidence:
        return []
    header = [Paragraph(f"<b>{h}</b>", styles["CellText"])
              for h in ("Mark", "Page", "Field", "Status", "Reason")]
    rows = [header] + [
        [Paragraph(str(mark), styles["CellText"]),
         Paragraph("" if page is None else str(page), styles["CellText"]),
         Paragraph(_EVIDENCE_FIELD_LABEL.get(field, field), styles["CellText"]),
         Paragraph(evidence_quality.qualification(status), styles["CellTextMono"]),
         # STAGE 4F — why a NOT_EVALUATED lookup failed, and EMPTY for a compared value: a
         # failure reason is never attached to a value that was compared.
         Paragraph(reason, styles["CellTextMono"])]
        for mark, page, field, status, reason in member_evidence
    ]
    table = Table(rows, colWidths=[24 * mm, 14 * mm, 34 * mm, 34 * mm, CONTENT_WIDTH - 106 * mm],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BG),
        ("BACKGROUND", (0, 1), (-1, -1), white),
        ("GRID", (0, 0), (-1, -1), 0.25, HexColor("#cccccc")),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return [
        PageBreak(),
        Paragraph("MEMBER EVIDENCE", styles["SectionLabel"]),
        Paragraph("Member Evidence", styles["SectionHeading"]),
        Paragraph(
            "For each member the schedule carries, whether a recorded comparison exists for the "
            "fields a MEMBER states — its bolt group and its assembly reference — and what that "
            "comparison found. These are the member's OWN fields, resolved at the member's own "
            "mark and page, never at a connection's, and no connection is named beside them. Each "
            "status label's meaning is in the Source-evidence quality legend. NOT_EVALUATED means "
            "nobody has compared it.",
            styles["SectionDesc"],
        ),
        table,
    ]


def _evidence_quality_legend() -> str:
    """What each status label means — the ONE place this report spells them out.

    Reuses `qualification_text`, the same sentences the reviewer surfaces print, so the report
    and the review page cannot describe a status two different ways.
    """
    lines = " ".join(
        f"<b>{evidence_quality.qualification(status)}</b> — "
        f"{evidence_quality.qualification_text(status)}"
        for status in evidence_quality.EVIDENCE_STATUSES
    )
    return (
        "<b>Source-evidence quality.</b> Every specification value below carries the recorded "
        "comparison of it against the drawing it was read from. " + lines
    )


def _connection_card(c: dict, idx: int, styles, quality=None):
    if quality is None:
        quality = evidence_quality.NO_EVIDENCE
    page = c.get("source_page")
    reference = c.get("detail_reference")
    elements = []
    conn_type = c.get("connection_type") or "unspecified"
    members_linked = [cm["steel_members"]["mark"] for cm in (c.get("connection_members") or []) if cm.get("steel_members")]
    members_str = ", ".join(members_linked) if members_linked else "Not linked to a specific member"

    header_row = Table([[Paragraph(f"<b>Connection {idx}</b>", styles["CardTitle"]), _type_pill(conn_type, styles)]],
                        colWidths=[CONTENT_WIDTH - 40 * mm, 40 * mm])
    header_row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    elements.append(header_row)

    meta_bits = []
    if c.get("grid_reference"):
        meta_bits.append(f"Grid {c['grid_reference']}")
    meta_bits.append(f"Connects: {members_str}")
    elements.append(Paragraph(" &nbsp;•&nbsp; ".join(meta_bits), styles["CardMeta"]))

    # The card's evidence-quality sentence, printed ONCE per card and covering every assessed
    # field — the connection type in the header included. A reader cannot see a contradicted or
    # uncompared value, here or in the prose below, without also seeing its status.
    assessment = _assessment_note(quality, page, reference)
    if assessment:
        elements.append(Spacer(1, 2 * mm))
        elements.append(Paragraph(assessment, styles["CardMeta"]))

    if c.get("description"):
        elements.append(Spacer(1, 2 * mm))
        # The description is built from the same captured values the table renders, so it is
        # qualified the SAME way: a value labelled in the table never appears here as
        # unqualified prose.
        described = c["description"]
        if assessment:
            described = f"{described}  — {assessment}"
        elements.append(Paragraph(described, styles["CellText"]))

    spec_rows = []
    for bg in c.get("bolt_groups") or []:
        spec_rows.append(["Bolts", _qualified(
            f'{bg.get("quantity", "?")}× {bg.get("bolt_size", "?")} Gr{bg.get("bolt_grade", "?")}',
            quality, page, reference, evidence_quality.FIELD_BOLT_SIZES)])
    for p in c.get("connection_plates") or []:
        dims = f'{p.get("thickness", "?")}mm'
        if p.get("width") and p.get("depth"):
            dims += f' × {p["width"]} × {p["depth"]}'
        spec_rows.append([(p.get("plate_type") or "Plate").replace("_", " ").title(),
                          _qualified(dims, quality, page, reference,
                                     evidence_quality.FIELD_PLATE_THICKNESS)])
    for w in c.get("weld_details") or []:
        wd = f'{(w.get("weld_type") or "").title()} weld, {w.get("size", "?")}mm'
        if w.get("length"):
            wd += f', {w["length"]}mm long'
        # STAGE 6D — the weld row is qualified with the SAME helper its bolt and plate siblings
        # use, so a weld the recorded source CONTRADICTS, or one nobody has compared, can never
        # sit in the table looking like an ordinary, settled specification. The label is the
        # evidence-quality vocabulary's own, and it says nothing about where the weld goes, how
        # long it runs, whether it is continuous, or whether it is correct.
        spec_rows.append(["Weld", _qualified(
            wd, quality, page, reference, evidence_quality.FIELD_WELD_REQUIREMENT)])

    # EVIDENCE GAPS. A field the RECORDED SOURCE states that the capture carried no row for is
    # printed as a row of its own rather than left out: omitting it would let "the capture holds
    # no bolt group" pass for "the connection has no bolts", which is a different statement and
    # one this evidence does not support.
    rendered_fields = set()
    if c.get("bolt_groups"):
        rendered_fields.add(evidence_quality.FIELD_BOLT_SIZES)
    if c.get("connection_plates"):
        rendered_fields.add(evidence_quality.FIELD_PLATE_THICKNESS)
    for field in evidence_quality.EVIDENCE_FIELDS:
        if field in rendered_fields:
            continue
        if quality.status_for(evidence_quality.ADDRESS_CONNECTION_DETAIL, page, reference, field) \
                == evidence_quality.NOT_IN_CAPTURE:
            spec_rows.append([_EVIDENCE_FIELD_LABEL.get(field, field),
                              _evidence_gap(field, quality, page, reference)])

    if spec_rows:
        spec_table = Table(
            [[Paragraph(f"<b>{label}</b>", styles["CellText"]), Paragraph(val, styles["CellTextMono"])] for label, val in spec_rows],
            colWidths=[30 * mm, CONTENT_WIDTH - 30 * mm],
        )
        spec_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), BG),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(Spacer(1, 2 * mm))
        elements.append(spec_table)

    card = Table([[elements]], colWidths=[CONTENT_WIDTH])
    card.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
        ("LINEBEFORE", (0, 0), (0, 0), 2.5, RUST),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    return [card]
