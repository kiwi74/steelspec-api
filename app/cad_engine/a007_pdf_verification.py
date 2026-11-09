"""M1.11E — a durable, independent verifier for the A007 elevation PDF.

WHAT THIS IS
============
One read-only verifier that inspects the ACTUAL generated A007 schematic elevation PDF and
checks it against the frozen M1.11A reproduction specification:

    ASSY.pdf, drawing A007, revision 2, page 7
    SPEC FINGERPRINT 1a97071d98e26857017742ec019c45eb29f80cfff39fab5ac98be49678fbe044

It does not import the drawing generator, its layout constants or its conflict-display
strings. Every expected value comes from the frozen specification or from this verifier's
own declared contract (layout headings, conflict wording, safety statements). Geometry is
measured from the PDF content stream, text association is measured from the PDF text
positions, and the page's own metadata is read with pypdf.

It is NOT an engineering sign-off. A PDF that passes is a faithful schematic reproduction
of the frozen specification — not a fabrication-ready drawing, not an engineering-approved
drawing, and not structurally adequate steelwork. Those states are deliberately absent from
the report.

WHAT IT CHECKS
==============
  A. PDF identity and integrity — readability, %%EOF, SHA-256 (when supplied), one page,
     A3 landscape, zero rotation, no encryption, no embedded files, no JavaScript.
  B. Specification content — the eight schedule rows with their exact cell associations,
     twelve occurrences, the eight dimension values with their contexts, the three notes,
     all seven unresolved conflicts with their competing values, and the PL038 disclosure.
  C. Geometry — the three member bands, 7821 / 7645 / 2772 / 2777 at 1:40, both 88 mm
     offsets, the four dimension lines and their endpoints, label-to-member association,
     and an allow-list that rejects any unexpected rectangle or curved geometry.
  D. Layout — nine content regions, content margins, text containment, text overlap,
     minimum 5.6 pt type, and the 035X label's distance to its member.
  E. Scale and safety — the output-scale declaration, A3/100% validity, schematic
     adjacency, uncontrolled-reproduction notice, pilot banner, the absence of NTS, and
     the absence of any positive readiness or approval claim.
  F. Evidence classification — presentation-only disclosures, bands not profiles, no
     connection geometry, unresolved conflicts, and no invented structural membership.

Every check returns PASS, FAIL, WARNING or NOT_VERIFIABLE with its identifier, description,
actual result, expected result, evidence and reason. A warning is never folded into a pass:
the report's aggregate status is WARNING whenever any check warns.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from pypdf import PdfReader
from pypdf.generic import ContentStream
from reportlab.pdfbase.pdfmetrics import getAscentDescent, stringWidth

from app.cad_engine import a007_reproduction_spec as spec_module

__all__ = [
    "STATUS_PASS",
    "STATUS_FAIL",
    "STATUS_WARNING",
    "STATUS_NOT_VERIFIABLE",
    "STATUSES",
    "SCOPE_STATEMENT",
    "FROZEN_SPEC_FINGERPRINT",
    "FROZEN_SPEC_SCHEMA",
    "M1_11D_PDF_SHA256",
    "VerificationCheck",
    "VerificationReport",
    "TextRun",
    "PageRect",
    "PageSegment",
    "PDF_INSPECTION",
    "verify_a007_assembly_elevation",
]

# ======================================================================================
# Statuses, scope and frozen expectations.
# ======================================================================================
STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_WARNING = "WARNING"
STATUS_NOT_VERIFIABLE = "NOT_VERIFIABLE"
STATUSES = (STATUS_PASS, STATUS_FAIL, STATUS_WARNING, STATUS_NOT_VERIFIABLE)

SCOPE_STATEMENT = (
    "This verifier inspects the actual A007 schematic elevation PDF against the frozen "
    "M1.11A reproduction specification. It is NOT an engineering sign-off and never "
    "claims engineering approval or fabrication readiness."
)

FROZEN_SPEC_FINGERPRINT = (
    "1a97071d98e26857017742ec019c45eb29f80cfff39fab5ac98be49678fbe044")
FROZEN_SPEC_SCHEMA = "steelspec-a007-reproduction-spec-1"
M1_11D_PDF_SHA256 = (
    "d189b3412161cd61121aae9769061f84725b4d7092f250b33af623b48938092f")

A3_WIDTH_PT = 1190.551
A3_HEIGHT_PT = 841.8898
PAGE_SIZE_TOLERANCE_PT = 1.0
PRESENTATION_DENOMINATOR = 40.0
GEOMETRY_TOLERANCE_MM = 0.02
LABEL_MAX_GAP_MM = 2.0
MIN_FONT_SIZE_PT = 5.6
CONTENT_MARGIN_MM = 16.0
TEXT_TOLERANCE_MM = 0.5
OVERLAP_TOLERANCE_MM = 0.2
MM_PER_PT = 25.4 / 72.0

#: The nine content regions, identified by their own heading text. The verifier does not
#: import the generator's layout-box table; it finds the rectangles in the content stream
#: and associates each heading with the region that contains it.
EXPECTED_REGION_HEADINGS = (
    "ELEVATION — SCHEMATIC FROM PRINTED DIMENSIONS",
    "PRINTED DIMENSIONS — ALL EIGHT VALUES AS STATED",
    "GEOMETRY / EVIDENCE GATE",
    "OMITTED GEOMETRY — NOT ESTABLISHED, NOT DRAWN",
    "MATERIAL SCHEDULE — 8 ROWS / 12 OCCURRENCES (SOURCE-STATED)",
    "GENERAL NOTES — SOURCE-STATED",
    "UNRESOLVED CONFLICTS — 7 OF 7 OPEN",
    "SOURCE / PROVENANCE",
    "STEELSPEC",
)

#: The verifier's own dimension-display contract. The value is checked against the frozen
#: specification; the label is the sheet's stated context for that value.
DIMENSION_DISPLAY_BY_ID = {
    "elevation-overall-7821": "overall",
    "elevation-inner-7645": "between verticals",
    "elevation-left-end-88": "left end",
    "elevation-right-end-88": "right end",
    "elevation-left-chain-105": "left chain",
    "elevation-left-chain-100": "left chain",
    "elevation-left-member-2772": "left member",
    "elevation-right-member-2777": "right member",
}

#: Each conflict's own line must identify the conflict and keep both competing sides.
CONFLICT_EXPECTATIONS = {
    "pl038-quantity": (
        "PL038 QUANTITY",
        ("A007 2", "FABS 032X 1", "035X 1", "NO QUANTITY CHOSEN")),
    "hole-diameter-22-vs-14": (
        "HOLE DIAMETER",
        ("A007 22 mm", "FABS 006X 14 mm", "NO DIAMETER CHOSEN", "NO HOLE DRAWN")),
    "mark-case-006x-032x-035x": (
        "MARK CASE",
        ("PRINTED 006X/032X/035X", "CAPTURE 006x/032x/035x", "NOT NORMALISED")),
    "capture-defect-pl022": (
        "PL022 CAPTURE",
        ("71x12PL/320", "68X10PL/175", "CAPTURE NOT REPAIRED")),
    "capture-defect-pl027": (
        "PL027 CAPTURE",
        ("180x6PL", "180X6FL", "CAPTURE NOT REPAIRED")),
    "capture-defect-pl013": (
        "PL013 CAPTURE",
        ("NULL SECTION/LENGTH/QTY", "75X12FL/200/2", "CAPTURE NOT REPAIRED")),
    "source-issue-governing-not-established": (
        "SOURCE ISSUE",
        ("REV 2 30-04-18", "ISSUED FOR FABRICATION", "30/5/18",
         "GOVERNING ISSUE NOT ESTABLISHED")),
}

DERIVED_NOTE_LINES = (
    "HOLES: 22 mm (A007) vs 14 mm (FABS 006X) — UNRESOLVED; NO HOLES DRAWN.",
    "LOCATED WELD / BOLT / HOLE GEOMETRY: NOT ESTABLISHED — GENERAL WELD NOTE ONLY.",
    "PLATES / PL038 POSITION: NOT ESTABLISHED — SCHEDULE ONLY.",
)

REQUIRED_DISCLOSURES = (
    "PRESENTATION-ONLY",
    "MEMBER CROSS-SECTION PROFILES — BANDS ONLY.",
    "MEMBER BAND WIDTHS",
    "SECTIONS A-A / B-B: CUT LOCATIONS NOT ESTABLISHED — NOT PLACED.",
    "LOCATED CONNECTION GEOMETRY NOT ESTABLISHED — GENERAL WELD NOTE ONLY.",
    "105 / 100 ARE PRINTED VALUES; THEIR REFERENCE IS NOT ESTABLISHED",
    "3D PLACEMENT / COORDINATES / FRAME — NOT ESTABLISHED.",
    "STRUCTURAL A007 MEMBERSHIP — NOT ESTABLISHED.",
)

SCALE_DECLARATION = "OUTPUT SCALE: 1:40 — PRESENTATION ONLY"
SCALE_LABEL = "OUTPUT SCALE"
SCALE_VALUE = "1:40 — PRESENTATION ONLY"
SCALE_NOTE = "VALID AT A3 / 100% PRINT SIZE ONLY"
ADJACENCY_NOTICE = (
    "MEMBER ADJACENCY IS SCHEMATIC — NO CONNECTION ARRANGEMENT IS ESTABLISHED")
DOCUMENT_CONTROL_NOTICE = "UNCONTROLLED REPRODUCTION — NOT THE ISSUED DRAWING"
PILOT_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"

FORBIDDEN_IDENTITY_TOKENS = ("B6", "B7", "S101", "S102", "S103", "S401", "250PFC")


# ======================================================================================
# Result records.
# ======================================================================================
@dataclass(frozen=True)
class VerificationCheck:
    """One independently observed check outcome.

    `reason` is populated for every FAIL, WARNING and NOT_VERIFIABLE check and is empty
    for a PASS. `evidence` is the measurement or the located text that supports the status.
    """
    check_id: str
    description: str
    status: str
    expected: str
    actual: str
    evidence: str
    reason: str = ""

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id must not be empty")
        if self.status not in STATUSES:
            raise ValueError(f"unknown status {self.status!r}")
        if not self.description:
            raise ValueError("description must not be empty")
        if self.status in (STATUS_FAIL, STATUS_WARNING, STATUS_NOT_VERIFIABLE) \
                and not self.reason:
            raise ValueError(f"{self.check_id}: {self.status} requires a reason")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "description": self.description,
            "status": self.status,
            "expected": self.expected,
            "actual": self.actual,
            "evidence": self.evidence,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class VerificationReport:
    """The immutable verification manifest for one PDF.

    The aggregate status is FAIL if any check failed, otherwise WARNING if any check
    warned, otherwise NOT_VERIFIABLE if any check could not be evaluated, otherwise PASS.
    A warning is therefore never folded into a pass.
    """
    pdf_sha256: str | None
    spec_fingerprint: str | None
    page_count: int | None
    checks: tuple[VerificationCheck, ...]
    scope: str = SCOPE_STATEMENT

    @property
    def status(self) -> str:
        statuses = {check.status for check in self.checks}
        if STATUS_FAIL in statuses:
            return STATUS_FAIL
        if STATUS_WARNING in statuses:
            return STATUS_WARNING
        if STATUS_NOT_VERIFIABLE in statuses:
            return STATUS_NOT_VERIFIABLE
        return STATUS_PASS

    @property
    def passed(self) -> bool:
        """True only when every check passed. A warning is not a pass."""
        return self.status == STATUS_PASS

    @property
    def failures(self) -> tuple[VerificationCheck, ...]:
        return tuple(c for c in self.checks if c.status == STATUS_FAIL)

    @property
    def warnings(self) -> tuple[VerificationCheck, ...]:
        return tuple(c for c in self.checks if c.status == STATUS_WARNING)

    @property
    def not_verifiable(self) -> tuple[VerificationCheck, ...]:
        return tuple(c for c in self.checks if c.status == STATUS_NOT_VERIFIABLE)

    @property
    def engineering_approved(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "status": self.status,
            "passed": self.passed,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
            "pdf_sha256": self.pdf_sha256,
            "spec_fingerprint": self.spec_fingerprint,
            "page_count": self.page_count,
            "counts": {
                "total": len(self.checks),
                "passed": sum(c.status == STATUS_PASS for c in self.checks),
                "failed": len(self.failures),
                "warnings": len(self.warnings),
                "not_verifiable": len(self.not_verifiable),
            },
            "checks": [check.as_mapping() for check in self.checks],
        }


# ======================================================================================
# PDF measurements.
# ======================================================================================
@dataclass(frozen=True)
class TextRun:
    """One text-showing operation, positioned in page millimetres."""
    text: str
    raw_text: str
    x0: float
    y0: float
    x1: float
    y1: float
    baseline_x: float
    baseline_y: float
    font: str
    size: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class PageRect:
    """One `re` rectangle, in page millimetres."""
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def contains_box(self, other: "PageRect", tolerance: float = 0.0) -> bool:
        return (
            other.x0 >= self.x0 - tolerance
            and other.y0 >= self.y0 - tolerance
            and other.x1 <= self.x1 + tolerance
            and other.y1 <= self.y1 + tolerance)

    def overlaps(self, other: "PageRect") -> bool:
        return (
            self.x0 < other.x1 and other.x0 < self.x1
            and self.y0 < other.y1 and other.y0 < self.y1)


@dataclass(frozen=True)
class PageSegment:
    """One straight `m`/`l` segment, in page millimetres."""
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def length(self) -> float:
        return ((self.x1 - self.x0) ** 2 + (self.y1 - self.y0) ** 2) ** 0.5

    @property
    def is_horizontal(self) -> bool:
        return abs(self.y1 - self.y0) <= GEOMETRY_TOLERANCE_MM

    @property
    def is_vertical(self) -> bool:
        return abs(self.x1 - self.x0) <= GEOMETRY_TOLERANCE_MM


@dataclass(frozen=True)
class PDF_INSPECTION:
    """Every PDF-derived fact the verifier needs, and nothing from the generator."""
    data: bytes
    sha256: str
    page_count: int
    width_pt: float
    height_pt: float
    rotation: int
    encrypted: bool
    attachments: bool
    javascript: bool
    trailer_ok: bool
    runs: tuple[TextRun, ...]
    rects: tuple[PageRect, ...]
    segments: tuple[PageSegment, ...]
    curve_count: int
    tf_sizes: tuple[float, ...]
    text_error: str | None
    content_error: str | None


def _mm(value_pt: float) -> float:
    return value_pt * MM_PER_PT


def _norm(text: str) -> str:
    return " ".join(text.split())


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return a * x + c * y + e, b * x + d * y + f


def _compose(first: Sequence[float], second: Sequence[float]) -> tuple[float, float, float,
                                                                        float, float, float]:
    """The matrix that applies `first` and then `second`."""
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = second
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _base_font(font_dict: Any) -> str:
    name = str(font_dict.get("/BaseFont", "/Helvetica")) if font_dict else "/Helvetica"
    name = name.lstrip("/")
    if "+" in name:
        name = name.split("+", 1)[1]
    return "Helvetica-Bold" if "Bold" in name else "Helvetica"


def _text_box(cm: Any, tm: Any, text: str, font: str, size: float) -> tuple[float, ...]:
    matrix_cm = tuple(float(value) for value in (cm if cm is not None else (1, 0, 0, 1, 0, 0)))
    matrix_tm = tuple(float(value) for value in (tm if tm is not None else (1, 0, 0, 1, 0, 0)))
    width = stringWidth(text, font, size)
    ascent, descent = getAscentDescent(font, size)
    points = ((0, descent), (width, descent), (width, ascent), (0, ascent))
    corners = []
    for px, py in points:
        tx, ty = _apply(matrix_tm, px, py)
        x, y = _apply(matrix_cm, tx, ty)
        corners.append((_mm(x), _mm(y)))
    xs = [point[0] for point in corners]
    ys = [point[1] for point in corners]
    origin_x, origin_y = _apply(matrix_cm, *_apply(matrix_tm, 0.0, 0.0))
    return (min(xs), min(ys), max(xs), max(ys), _mm(origin_x), _mm(origin_y))


def _has_javascript(value: Any, depth: int = 0) -> bool:
    if depth > 4:
        return False
    try:
        if hasattr(value, "get"):
            if value.get("/S") == "/JavaScript":
                return True
            return any(_has_javascript(item, depth + 1) for item in value.values())
        if isinstance(value, (list, tuple)):
            return any(_has_javascript(item, depth + 1) for item in value)
    except Exception:
        return False
    return False


def _inspect(data: bytes) -> PDF_INSPECTION:
    """Parse the PDF once. Raises if the bytes are not a readable PDF."""
    reader = PdfReader(io.BytesIO(data), strict=False)
    encrypted = bool(reader.is_encrypted)
    page_count = len(reader.pages)
    width_pt = height_pt = 0.0
    rotation = 0
    attachments = False
    javascript = False
    try:
        root = reader.trailer.get("/Root")
        names = root.get("/Names") if root is not None else None
        attachments = bool(
            (names is not None and names.get("/EmbeddedFiles"))
            or (root is not None and root.get("/AF")))
        javascript = bool(
            (names is not None and names.get("/JavaScript"))
            or (root is not None and _has_javascript(root.get("/OpenAction")))
            or (root is not None and _has_javascript(root.get("/AA")))
            or (page_count and _has_javascript(reader.pages[0].get("/AA"))))
    except Exception:
        pass

    runs: list[TextRun] = []
    text_error: str | None = None
    rects: list[PageRect] = []
    segments: list[PageSegment] = []
    curve_count = 0
    tf_sizes: list[float] = []
    content_error: str | None = None

    if page_count:
        page = reader.pages[0]
        rotation = int(page.get("/Rotate", 0) or 0) % 360
        box = page.mediabox
        width_pt = float(box.width)
        height_pt = float(box.height)

        def visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
            raw = str(text).replace("\n", " ").rstrip()
            if not raw.strip():
                return
            size = float(font_size or 0)
            font = _base_font(font_dict)
            x0, y0, x1, y1, bx, by = _text_box(cm, tm, raw, font, size)
            runs.append(TextRun(
                text=_norm(raw), raw_text=raw, x0=x0, y0=y0, x1=x1, y1=y1,
                baseline_x=bx, baseline_y=by, font=font, size=size))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception as exc:  # a PDF may have no usable text layer
            text_error = f"{type(exc).__name__}: {exc}"

        try:
            content = ContentStream(page.get_contents(), reader)
            ctm: tuple[float, float, float, float, float, float] = (1, 0, 0, 1, 0, 0)
            stack: list[tuple[float, float, float, float, float, float]] = []
            current: tuple[float, float] | None = None
            for operands, operator in content.operations:
                op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
                if op == "q":
                    stack.append(ctm)
                elif op == "Q":
                    ctm = stack.pop() if stack else (1, 0, 0, 1, 0, 0)
                elif op == "cm" and len(operands) >= 6:
                    ctm = _compose(ctm, tuple(float(item) for item in operands[:6]))
                elif op == "re" and len(operands) >= 4:
                    x, y, w, h = (float(item) for item in operands[:4])
                    corners = [
                        _apply(ctm, x, y), _apply(ctm, x + w, y),
                        _apply(ctm, x, y + h), _apply(ctm, x + w, y + h)]
                    xs = [_mm(point[0]) for point in corners]
                    ys = [_mm(point[1]) for point in corners]
                    rects.append(PageRect(min(xs), min(ys), max(xs), max(ys)))
                elif op == "m" and len(operands) >= 2:
                    current = _apply(ctm, float(operands[0]), float(operands[1]))
                elif op == "l" and len(operands) >= 2:
                    point = _apply(ctm, float(operands[0]), float(operands[1]))
                    if current is not None:
                        segments.append(PageSegment(
                            _mm(current[0]), _mm(current[1]), _mm(point[0]), _mm(point[1])))
                    current = point
                elif op in ("c", "v", "y"):
                    curve_count += 1
                elif op == "Tf" and len(operands) >= 2:
                    tf_sizes.append(float(operands[1]))
        except Exception as exc:
            content_error = f"{type(exc).__name__}: {exc}"

    return PDF_INSPECTION(
        data=data,
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=page_count,
        width_pt=width_pt,
        height_pt=height_pt,
        rotation=rotation,
        encrypted=encrypted,
        attachments=attachments,
        javascript=javascript,
        trailer_ok=data.rstrip(b"\r\n \t\x00").endswith(b"%%EOF"),
        runs=tuple(runs),
        rects=tuple(rects),
        segments=tuple(segments),
        curve_count=curve_count,
        tf_sizes=tuple(tf_sizes),
        text_error=text_error,
        content_error=content_error,
    )


# ======================================================================================
# Shared layout helpers.
# ======================================================================================
def _inside(region: PageRect, run: TextRun, tolerance: float = TEXT_TOLERANCE_MM) -> bool:
    return region.contains_box(
        PageRect(run.x0, run.y0, run.x1, run.y1), tolerance)


def _runs_in(region: PageRect, runs: Iterable[TextRun]) -> list[TextRun]:
    return [run for run in runs if _inside(region, run)]


def _group_lines(runs: Iterable[TextRun], tolerance: float = 1.0) -> list[list[TextRun]]:
    lines: list[list[TextRun]] = []
    for run in sorted(runs, key=lambda item: (-item.baseline_y, item.x0)):
        for line in lines:
            if abs(line[0].baseline_y - run.baseline_y) <= tolerance:
                line.append(run)
                break
        else:
            lines.append([run])
    for line in lines:
        line.sort(key=lambda item: item.x0)
    return lines


def _find_text(runs: Iterable[TextRun], text: str) -> list[TextRun]:
    return [run for run in runs if run.text == _norm(text)]


def _find_containing(runs: Iterable[TextRun], text: str) -> list[TextRun]:
    return [run for run in runs if text in run.text]


def _region_for_heading(
    regions: Sequence[PageRect], runs: Sequence[TextRun], heading: str,
) -> PageRect | None:
    for run in _find_text(runs, heading):
        for region in regions:
            if _inside(region, run):
                return region
    return None


def _fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


# ======================================================================================
# Check factories.
# ======================================================================================
def _pass(check_id: str, description: str, expected: str, actual: str,
          evidence: str) -> VerificationCheck:
    return VerificationCheck(check_id, description, STATUS_PASS, expected, actual, evidence)


def _fail(check_id: str, description: str, expected: str, actual: str, evidence: str,
          reason: str) -> VerificationCheck:
    return VerificationCheck(check_id, description, STATUS_FAIL, expected, actual, evidence,
                             reason)


def _warn(check_id: str, description: str, expected: str, actual: str, evidence: str,
          reason: str) -> VerificationCheck:
    return VerificationCheck(check_id, description, STATUS_WARNING, expected, actual,
                             evidence, reason)


def _unverifiable(check_id: str, description: str, expected: str, actual: str,
                  evidence: str, reason: str) -> VerificationCheck:
    return VerificationCheck(check_id, description, STATUS_NOT_VERIFIABLE, expected, actual,
                             evidence, reason)


# ======================================================================================
# A. Identity and integrity.
# ======================================================================================
def _identity_checks(inspection: PDF_INSPECTION,
                     expected_sha256: str | None) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    checks.append(_pass(
        "PDF_READABLE", "The bytes parse as a readable PDF.",
        "a readable PDF document", f"{inspection.page_count} page(s) read",
        f"pypdf parsed {len(inspection.data)} bytes"))

    tail = inspection.data.rstrip(b"\r\n \t\x00")[-8:]
    if inspection.trailer_ok:
        checks.append(_pass(
            "PDF_TRAILER", "The PDF ends with its %%EOF trailer marker.",
            "%%EOF at the end of the bytes", "present",
            f"last non-whitespace bytes: {tail!r}"))
    else:
        checks.append(_fail(
            "PDF_TRAILER", "The PDF ends with its %%EOF trailer marker.",
            "%%EOF at the end of the bytes", "missing",
            f"last non-whitespace bytes: {tail!r}",
            "the file is truncated or is not a complete PDF"))

    if expected_sha256 is None:
        checks.append(_unverifiable(
            "PDF_SHA256", "The PDF digest matches the expected digest.",
            "(no expected digest supplied)", inspection.sha256,
            f"computed SHA-256 {inspection.sha256}",
            "no expected digest was supplied, so byte identity cannot be confirmed"))
    elif inspection.sha256 == expected_sha256:
        checks.append(_pass(
            "PDF_SHA256", "The PDF digest matches the expected digest.",
            expected_sha256, inspection.sha256,
            f"computed SHA-256 {inspection.sha256}"))
    else:
        checks.append(_fail(
            "PDF_SHA256", "The PDF digest matches the expected digest.",
            expected_sha256, inspection.sha256,
            f"computed SHA-256 {inspection.sha256}",
            "the PDF bytes are not the expected artifact"))

    checks.append(_pass(
        "PDF_PAGE_COUNT", "The PDF contains exactly one page.",
        "1 page", f"{inspection.page_count} page(s)",
        f"pypdf reports {inspection.page_count} page(s)")
        if inspection.page_count == 1 else _fail(
        "PDF_PAGE_COUNT", "The PDF contains exactly one page.",
        "1 page", f"{inspection.page_count} page(s)",
        f"pypdf reports {inspection.page_count} page(s)",
        "the A007 demonstrator is a single-sheet PDF"))

    landscape = inspection.width_pt > inspection.height_pt
    size_ok = (
        landscape
        and abs(inspection.width_pt - A3_WIDTH_PT) <= PAGE_SIZE_TOLERANCE_PT
        and abs(inspection.height_pt - A3_HEIGHT_PT) <= PAGE_SIZE_TOLERANCE_PT)
    actual_size = f"{inspection.width_pt:.2f} x {inspection.height_pt:.2f} pt"
    if size_ok:
        checks.append(_pass(
            "PDF_PAGE_SIZE", "The page is A3 landscape.", "A3 landscape "
            f"({A3_WIDTH_PT:.2f} x {A3_HEIGHT_PT:.2f} pt)", actual_size,
            f"media box {actual_size}"))
    else:
        checks.append(_fail(
            "PDF_PAGE_SIZE", "The page is A3 landscape.", "A3 landscape "
            f"({A3_WIDTH_PT:.2f} x {A3_HEIGHT_PT:.2f} pt)", actual_size,
            f"media box {actual_size}",
            "the page is not the declared A3 landscape sheet"))

    if inspection.rotation == 0:
        checks.append(_pass(
            "PDF_ROTATION", "The page has no rotation.", "0 degrees",
            f"{inspection.rotation} degrees", f"/Rotate={inspection.rotation}"))
    else:
        checks.append(_fail(
            "PDF_ROTATION", "The page has no rotation.", "0 degrees",
            f"{inspection.rotation} degrees", f"/Rotate={inspection.rotation}",
            "a rotated page changes every page-space measurement"))

    checks.append(_pass(
        "PDF_ENCRYPTION", "The PDF is not encrypted.", "not encrypted",
        "encrypted" if inspection.encrypted else "not encrypted",
        "reader.is_encrypted is "
        f"{inspection.encrypted}")
        if not inspection.encrypted else _fail(
        "PDF_ENCRYPTION", "The PDF is not encrypted.", "not encrypted", "encrypted",
        "reader.is_encrypted is True",
        "an encrypted artifact cannot be verified as the controlled output"))

    checks.append(_pass(
        "PDF_ATTACHMENTS", "The PDF has no embedded file attachments.",
        "0 embedded files", "0 embedded files",
        "no /EmbeddedFiles name tree and no /AF array")
        if not inspection.attachments else _fail(
        "PDF_ATTACHMENTS", "The PDF has no embedded file attachments.",
        "0 embedded files", "embedded files present",
        "an /EmbeddedFiles name tree or /AF array is present",
        "an attachment is not part of the declared single-sheet artifact"))

    checks.append(_pass(
        "PDF_JAVASCRIPT", "The PDF contains no JavaScript.", "no JavaScript",
        "no JavaScript", "no /JavaScript name tree and no /JavaScript action")
        if not inspection.javascript else _fail(
        "PDF_JAVASCRIPT", "The PDF contains no JavaScript.", "no JavaScript",
        "JavaScript present", "a /JavaScript name tree or action is present",
        "executable PDF content is not part of the declared artifact"))

    if inspection.text_error is None and inspection.runs:
        checks.append(_pass(
            "PDF_TEXT_LAYER", "The PDF exposes a readable text layer.",
            "at least one text run", f"{len(inspection.runs)} text run(s)",
            f"pypdf text visitor returned {len(inspection.runs)} run(s)"))
    else:
        checks.append(_fail(
            "PDF_TEXT_LAYER", "The PDF exposes a readable text layer.",
            "at least one text run", f"{len(inspection.runs)} text run(s)",
            inspection.text_error or "no text runs were found",
            "every content check depends on the printed text"))

    if inspection.content_error is None and inspection.rects:
        checks.append(_pass(
            "PDF_CONTENT_STREAM", "The PDF content stream is readable.",
            "readable vector content", f"{len(inspection.rects)} rectangles, "
            f"{len(inspection.segments)} segments, {inspection.curve_count} curves",
            "pypdf ContentStream parsed the page content"))
    else:
        checks.append(_fail(
            "PDF_CONTENT_STREAM", "The PDF content stream is readable.",
            "readable vector content", "unreadable",
            inspection.content_error or "no vector content was found",
            "geometry checks cannot be evaluated without the content stream"))
    return checks


# ======================================================================================
# B. Frozen specification.
# ======================================================================================
def _spec_checks(spec: Any, runs: Sequence[TextRun]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    schema = getattr(spec, "schema", None)
    fingerprint = getattr(spec, "fingerprint", None)

    checks.append(_pass(
        "SPEC_SCHEMA", "The supplied specification is the frozen A007 schema.",
        FROZEN_SPEC_SCHEMA, str(schema), f"spec.schema={schema!r}")
        if schema == FROZEN_SPEC_SCHEMA else _fail(
        "SPEC_SCHEMA", "The supplied specification is the frozen A007 schema.",
        FROZEN_SPEC_SCHEMA, str(schema), f"spec.schema={schema!r}",
        "the verifier is not reviewing the declared specification"))

    if fingerprint == FROZEN_SPEC_FINGERPRINT:
        checks.append(_pass(
            "SPEC_FINGERPRINT", "The specification fingerprint is the frozen fingerprint.",
            FROZEN_SPEC_FINGERPRINT, fingerprint, f"spec.fingerprint={fingerprint}"))
    else:
        checks.append(_fail(
            "SPEC_FINGERPRINT", "The specification fingerprint is the frozen fingerprint.",
            FROZEN_SPEC_FINGERPRINT, str(fingerprint), f"spec.fingerprint={fingerprint!r}",
            "the supplied specification is not the frozen M1.11A specification"))

    row_count = getattr(spec, "row_count", None)
    occurrence_count = getattr(spec, "occurrence_count", None)
    dimensions = tuple(getattr(spec, "dimensions", ()) or ())
    notes = tuple(getattr(spec, "notes", ()) or ())
    conflicts = tuple(getattr(spec, "conflicts", ()) or ())
    shape_ok = (
        row_count == 8 and occurrence_count == 12 and len(dimensions) == 8
        and len(notes) == 3 and len(conflicts) == 7)
    checks.append(_pass(
        "SPEC_SHAPE", "The specification has the frozen 8 rows / 12 occurrences / "
        "8 dimensions / 3 notes / 7 conflicts.",
        "8 rows, 12 occurrences, 8 dimensions, 3 notes, 7 conflicts",
        f"{row_count} rows, {occurrence_count} occurrences, {len(dimensions)} dimensions, "
        f"{len(notes)} notes, {len(conflicts)} conflicts",
        "counts read from the supplied specification")
        if shape_ok else _fail(
        "SPEC_SHAPE", "The specification has the frozen 8 rows / 12 occurrences / "
        "8 dimensions / 3 notes / 7 conflicts.",
        "8 rows, 12 occurrences, 8 dimensions, 3 notes, 7 conflicts",
        f"{row_count} rows, {occurrence_count} occurrences, {len(dimensions)} dimensions, "
        f"{len(notes)} notes, {len(conflicts)} conflicts",
        "the supplied specification does not have the frozen shape"))

    if fingerprint is None:
        return checks
    provenance_runs = [
        run for run in runs
        if f"SPEC {schema} — SHA-256 {fingerprint}" in run.text]
    masthead_runs = [
        run for run in runs if f"SPEC SHA-256 {fingerprint}" in run.text]
    if provenance_runs and masthead_runs:
        checks.append(_pass(
            "PDF_SPEC_FINGERPRINT",
            "The PDF prints the specification schema and its frozen fingerprint in both "
            "the provenance block and the masthead.",
            f"provenance 'SPEC {schema} — SHA-256 {fingerprint}' and masthead "
            f"'SPEC SHA-256 {fingerprint}'",
            f"{len(provenance_runs)} provenance run(s), {len(masthead_runs)} masthead "
            "run(s)",
            f"provenance: {provenance_runs[0].text[:90]}"))
    else:
        checks.append(_fail(
            "PDF_SPEC_FINGERPRINT",
            "The PDF prints the specification schema and its frozen fingerprint in both "
            "the provenance block and the masthead.",
            f"provenance 'SPEC {schema} — SHA-256 {fingerprint}' and masthead "
            f"'SPEC SHA-256 {fingerprint}'",
            f"{len(provenance_runs)} provenance run(s), {len(masthead_runs)} masthead "
            "run(s)",
            "the schema/fingerprint pair is absent from the provenance block or the "
            "masthead",
            "the artifact does not identify the specification it reproduces in both "
            "places"))
    return checks


# ======================================================================================
# Region discovery.
# ======================================================================================
def _classify_rects(rects: Sequence[PageRect]) -> tuple[
        list[PageRect], list[PageRect], list[PageRect], list[PageRect], list[PageRect]]:
    borders = [r for r in rects if r.width > 380.0 and r.height > 260.0]
    banner = [r for r in rects if r.width > 300.0 and r.height < 12.0 and r.y0 > 270.0]
    regions = [
        r for r in rects
        if r not in borders and r not in banner and r.width >= 100.0 and r.height >= 15.0]
    bands = [
        r for r in rects
        if r not in borders and r not in banner and r not in regions
        and ((r.width > 100.0 and r.height <= 5.0)
             or (r.width <= 5.0 and r.height > 50.0))]
    other = [
        r for r in rects
        if r not in borders and r not in banner and r not in regions and r not in bands]
    return borders, banner, regions, bands, other


def _layout_checks(inspection: PDF_INSPECTION) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    borders, banner, regions, bands, other = _classify_rects(inspection.rects)

    regions_ok = len(regions) == 9 and len(borders) == 2 and len(banner) == 1
    checks.append(_pass(
        "LAYOUT_REGIONS", "Nine content regions are present with two borders and one banner.",
        "2 borders, 1 banner, 9 content regions",
        f"{len(borders)} border(s), {len(banner)} banner(s), {len(regions)} region(s)",
        "region boxes: " + "; ".join(
            f"({_fmt(r.x0, 1)},{_fmt(r.y0, 1)})-({_fmt(r.x1, 1)},{_fmt(r.y1, 1)})"
            for r in sorted(regions, key=lambda item: (-item.y1, item.x0))))
        if regions_ok else _fail(
        "LAYOUT_REGIONS", "Nine content regions are present with two borders and one banner.",
        "2 borders, 1 banner, 9 content regions",
        f"{len(borders)} border(s), {len(banner)} banner(s), {len(regions)} region(s)",
        "region boxes: " + "; ".join(
            f"({_fmt(r.x0, 1)},{_fmt(r.y0, 1)})-({_fmt(r.x1, 1)},{_fmt(r.y1, 1)})"
            for r in sorted(regions, key=lambda item: (-item.y1, item.x0))),
        "the expected nine-region sheet frame is not present"))

    outside = [
        r for r in regions
        if r.x0 < CONTENT_MARGIN_MM or r.y0 < CONTENT_MARGIN_MM
        or r.x1 > 404.0 or r.y1 > 281.0]
    checks.append(_pass(
        "LAYOUT_REGION_MARGINS", "Every content region is inside the 16 mm content margin.",
        "all regions inside 16..404 x 16..281 mm", f"{len(regions)} region(s) checked",
        "outer edges: " + ", ".join(
            f"x={_fmt(r.x0, 1)}..{_fmt(r.x1, 1)} y={_fmt(r.y0, 1)}..{_fmt(r.y1, 1)}"
            for r in regions[:2]))
        if not outside else _fail(
        "LAYOUT_REGION_MARGINS", "Every content region is inside the 16 mm content margin.",
        "all regions inside 16..404 x 16..281 mm",
        f"{len(outside)} region(s) outside", "offending regions: " + "; ".join(
            f"({_fmt(r.x0, 1)},{_fmt(r.y0, 1)})-({_fmt(r.x1, 1)},{_fmt(r.y1, 1)})"
            for r in outside),
        "a content region reaches outside the declared content margin"))

    overlaps = []
    for index, first in enumerate(regions):
        for second in regions[index + 1:]:
            if first.overlaps(second):
                overlaps.append((first, second))
    checks.append(_pass(
        "LAYOUT_REGION_OVERLAP", "The nine content regions do not overlap each other.",
        "0 overlapping region pairs", "0 overlapping pairs",
        "pairwise rectangle intersection over 9 regions")
        if not overlaps else _fail(
        "LAYOUT_REGION_OVERLAP", "The nine content regions do not overlap each other.",
        "0 overlapping region pairs", f"{len(overlaps)} overlapping pair(s)",
        "; ".join(f"({_fmt(a.x0, 1)},{_fmt(a.y0, 1)}) and "
                  f"({_fmt(b.x0, 1)},{_fmt(b.y0, 1)})" for a, b in overlaps),
        "two content regions occupy the same page area"))

    headings_found = []
    missing = []
    used: list[PageRect] = []
    for heading in EXPECTED_REGION_HEADINGS:
        region = _region_for_heading(regions, inspection.runs, heading)
        if region is None or region in used:
            missing.append(heading)
        else:
            used.append(region)
            headings_found.append(heading)
    checks.append(_pass(
        "LAYOUT_HEADINGS", "Each of the nine expected region headings is present in a "
        "distinct region.",
        "9 headings in 9 distinct regions", f"{len(headings_found)} heading(s) found",
        "found: " + "; ".join(headings_found))
        if not missing else _fail(
        "LAYOUT_HEADINGS", "Each of the nine expected region headings is present in a "
        "distinct region.",
        "9 headings in 9 distinct regions", f"{len(headings_found)} heading(s) found",
        "missing or duplicated: " + "; ".join(missing),
        "a region is missing its own heading or two headings share one region"))

    return checks


# ======================================================================================
# C. Schedule, dimensions, notes and conflicts.
# ======================================================================================
def _schedule_checks(spec: Any, runs: Sequence[TextRun],
                     regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    heading = (
        f"MATERIAL SCHEDULE — {spec.row_count} ROWS / {spec.occurrence_count} "
        "OCCURRENCES (SOURCE-STATED)")
    region = _region_for_heading(regions, runs, heading)
    if region is None:
        checks.append(_fail(
            "SCHEDULE_REGION", "The material schedule region and its row/occurrence "
            "heading are present.", heading, "region not found",
            "no region contains the expected schedule heading",
            "the schedule cannot be parsed without its own region"))
        for row in spec.rows:
            checks.append(_fail(
                f"SCHEDULE_ROW_{row.mark}",
                f"Schedule row {row.mark} is present with its exact cells.", "row present",
                "row not found", "schedule region not found",
                "the schedule region is absent"))
        checks.append(_fail(
            "SCHEDULE_OCCURRENCES", "The schedule accounts for all twelve occurrences.",
            "12 occurrences", "not measurable", "schedule region not found",
            "the schedule region is absent"))
        checks.append(_fail(
            "PL038_QUANTITY_DISCLOSURE",
            "PL038's quantity is printed with its unresolved-conflict disclosure.",
            "2 with a conflict marker and the footnote", "not measurable",
            "schedule region not found", "the schedule region is absent"))
        return checks

    lines = _group_lines(_runs_in(region, runs))
    header = None
    for line in lines:
        texts = {run.text for run in line}
        if {"MARK", "SECTION", "GRADE", "LENGTH mm", "QTY"} <= texts:
            header = line
            break
    if header is None:
        checks.append(_fail(
            "SCHEDULE_REGION", "The material schedule region has its column header.",
            "MARK / SECTION / GRADE / LENGTH mm / QTY", "header not found",
            "no line in the schedule region carries all five column labels",
            "the table cannot be parsed without its header"))
        for row in spec.rows:
            checks.append(_fail(
                f"SCHEDULE_ROW_{row.mark}",
                f"Schedule row {row.mark} is present with its exact cells.", "row present",
                "row not found", "schedule header not found",
                "the table cannot be parsed"))
        return checks

    header = sorted(header, key=lambda run: run.x0)
    anchors = [run.x0 for run in header]
    boundaries = [(anchors[i] + anchors[i + 1]) / 2.0 for i in range(len(anchors) - 1)]

    def column_of(x0: float) -> int:
        for index, boundary in enumerate(boundaries):
            if x0 < boundary:
                return index
        return len(boundaries)

    data_lines = [
        line for line in lines
        if line[0].baseline_y < header[0].baseline_y - 1.0
        and not line[0].text.startswith("†")]
    parsed: dict[str, tuple[str, str, str, str, str]] = {}
    row_evidence: list[str] = []
    structural_ok = len(data_lines) == 8
    for line in data_lines:
        cells = [""] * len(header)
        for run in line:
            index = column_of(run.x0)
            cells[index] = f"{cells[index]} {run.text}".strip()
        if not all(cells):
            structural_ok = False
        mark = cells[0]
        parsed[mark] = tuple(cells)  # type: ignore[assignment]
        row_evidence.append(
            f"y={_fmt(line[0].baseline_y, 1)}: " + " | ".join(cells))

    checks.append(_pass(
        "SCHEDULE_REGION", "The material schedule region and its row/occurrence heading "
        "are present.",
        heading, f"{len(data_lines)} data row(s)", "table rows: " + "; ".join(row_evidence))
        if structural_ok else _fail(
        "SCHEDULE_REGION", "The material schedule region and its row/occurrence heading "
        "are present.",
        heading, f"{len(data_lines)} data row(s), all five cells populated",
        "table rows: " + "; ".join(row_evidence),
        "a schedule row is missing a cell or the row set is not eight rows"))

    for row in spec.rows:
        expected_qty = f"{row.quantity} †" if row.mark == "PL038" else str(row.quantity)
        expected = (row.mark, row.section, row.grade, str(row.length_mm), expected_qty)
        actual_cells = parsed.get(row.mark)
        if actual_cells == expected:
            checks.append(_pass(
                f"SCHEDULE_ROW_{row.mark}",
                f"Schedule row {row.mark} is present with its exact cells.",
                " | ".join(expected), " | ".join(actual_cells),
                f"row {row.mark} read by column position: " + " | ".join(actual_cells)))
        else:
            checks.append(_fail(
                f"SCHEDULE_ROW_{row.mark}",
                f"Schedule row {row.mark} is present with its exact cells.",
                " | ".join(expected),
                " | ".join(actual_cells) if actual_cells else "row not found",
                f"row {row.mark} read by column position: "
                + (" | ".join(actual_cells) if actual_cells else "absent"),
                "the row is missing, altered, or its cells are associated with the wrong "
                "column"))

    total = 0
    for cells in parsed.values():
        try:
            total += int(cells[4].replace("†", "").strip())
        except (ValueError, IndexError):
            pass
    occurrences_ok = total == spec.occurrence_count and f"{spec.occurrence_count} " \
        "OCCURRENCES" in _norm(heading)
    checks.append(_pass(
        "SCHEDULE_OCCURRENCES",
        "The schedule accounts for all twelve occurrences.",
        f"{spec.occurrence_count} occurrences", f"{total} occurrences",
        f"sum of parsed QTY cells = {total}; heading = {heading}")
        if occurrences_ok else _fail(
        "SCHEDULE_OCCURRENCES",
        "The schedule accounts for all twelve occurrences.",
        f"{spec.occurrence_count} occurrences", f"{total} occurrences",
        f"sum of parsed QTY cells = {total}; heading = {heading}",
        "the printed quantities do not total the frozen occurrence count"))

    footnote = [
        run for run in _runs_in(region, runs)
        if run.text.startswith("† PL038 QTY 2 IS A CONFLICT")]
    pl038 = parsed.get("PL038")
    disclosure_ok = (
        pl038 is not None and pl038[4] == "2 †" and bool(footnote)
        and "NO QUANTITY IS CHOSEN." in footnote[0].text)
    checks.append(_pass(
        "PL038_QUANTITY_DISCLOSURE",
        "PL038's quantity is printed with its unresolved-conflict disclosure.",
        "2 † and the footnote 'PL038 QTY 2 IS A CONFLICT ... NO QUANTITY IS CHOSEN.'",
        f"QTY cell {pl038[4] if pl038 else 'missing'}; "
        f"{len(footnote)} footnote line(s)",
        footnote[0].text if footnote else "footnote not found")
        if disclosure_ok else _fail(
        "PL038_QUANTITY_DISCLOSURE",
        "PL038's quantity is printed with its unresolved-conflict disclosure.",
        "2 † and the footnote 'PL038 QTY 2 IS A CONFLICT ... NO QUANTITY IS CHOSEN.'",
        f"QTY cell {pl038[4] if pl038 else 'missing'}; "
        f"{len(footnote)} footnote line(s)",
        footnote[0].text if footnote else "footnote not found",
        "PL038's unresolved quantity is not disclosed next to its quantity"))
    return checks


def _dimension_checks(spec: Any, runs: Sequence[TextRun],
                      regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    heading = "PRINTED DIMENSIONS — ALL EIGHT VALUES AS STATED"
    region = _region_for_heading(regions, runs, heading)
    display = None
    if region is not None:
        for run in _runs_in(region, runs):
            if " overall · " in run.text:
                display = run
                break

    parsed: list[tuple[str, str]] = []
    if display is not None:
        for part in display.text.split(" · "):
            value, _, label = part.partition(" ")
            parsed.append((value, label))

    checks.append(_pass(
        "DIMENSION_TABLE", "The dimension table lists all eight values with their "
        "contexts.",
        "8 value/context pairs", f"{len(parsed)} pair(s)",
        "parsed pairs: " + "; ".join(f"{value} {label}" for value, label in parsed))
        if len(parsed) == 8 else _fail(
        "DIMENSION_TABLE", "The dimension table lists all eight values with their "
        "contexts.",
        "8 value/context pairs", f"{len(parsed)} pair(s)",
        "parsed pairs: " + ("; ".join(f"{value} {label}" for value, label in parsed)
                            or "display line not found"),
        "the eight dimension values and contexts could not be parsed"))

    for index, dimension in enumerate(getattr(spec, "dimensions", ())):
        expected_label = DIMENSION_DISPLAY_BY_ID.get(dimension.dimension_id)
        expected = f"{dimension.value_mm} {expected_label}"
        actual = (f"{parsed[index][0]} {parsed[index][1]}"
                  if index < len(parsed) else "not found")
        if expected_label is not None and actual == expected:
            checks.append(_pass(
                f"DIMENSION_{dimension.dimension_id}",
                f"Dimension {dimension.dimension_id} is printed as {expected}.",
                expected, actual, f"display pair {index + 1}: {actual}"))
        else:
            checks.append(_fail(
                f"DIMENSION_{dimension.dimension_id}",
                f"Dimension {dimension.dimension_id} is printed as {expected}.",
                expected, actual, f"display pair {index + 1}: {actual}",
                "the value or its context is missing or associated with the wrong label"))

    disclosure = [
        run for run in runs if "105 / 100 ARE PRINTED VALUES" in run.text]
    not_drawn = [
        run for run in runs if "105 / 100 ARE NOT DRAWN AS GEOMETRY" in run.text]
    checks.append(_pass(
        "DIMENSION_105_100_NOT_DRAWN",
        "The 105 / 100 values are printed without reference geometry.",
        "both values in the table only, with a no-geometry disclosure",
        f"{len(disclosure)} printed-value disclosure(s), {len(not_drawn)} "
        "not-drawn disclosure(s)",
        "; ".join(run.text for run in (disclosure + not_drawn)[:2]))
        if disclosure and not_drawn else _fail(
        "DIMENSION_105_100_NOT_DRAWN",
        "The 105 / 100 values are printed without reference geometry.",
        "both values in the table only, with a no-geometry disclosure",
        f"{len(disclosure)} printed-value disclosure(s), {len(not_drawn)} "
        "not-drawn disclosure(s)",
        "the no-reference-geometry disclosure is missing",
        "105 / 100 could be mistaken for a located dimension"))
    return checks


def _note_checks(spec: Any, runs: Sequence[TextRun],
                 regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    region = _region_for_heading(regions, runs, "GENERAL NOTES — SOURCE-STATED")
    if region is None:
        for note in getattr(spec, "notes", ()):
            checks.append(_fail(
                f"NOTE_{note.note_id}", f"General note {note.note_id} is printed verbatim.",
                note.text, "notes region not found", "no notes region",
                "the general-notes region is absent"))
        checks.append(_fail(
            "NOTES_DERIVED", "The three derived notes are printed.",
            "3 derived note lines", "notes region not found", "no notes region",
            "the general-notes region is absent"))
        return checks

    region_runs = _runs_in(region, runs)
    for note in getattr(spec, "notes", ()):
        matches = [run for run in region_runs if run.text == _norm(note.text)]
        if matches:
            checks.append(_pass(
                f"NOTE_{note.note_id}", f"General note {note.note_id} is printed verbatim.",
                note.text, matches[0].text,
                f"note at ({_fmt(matches[0].x0, 1)}, {_fmt(matches[0].baseline_y, 1)}) "
                "inside the general-notes region"))
        else:
            checks.append(_fail(
                f"NOTE_{note.note_id}", f"General note {note.note_id} is printed verbatim.",
                note.text, "not found", "no exact run inside the general-notes region",
                "the source-stated note is missing or altered"))

    found = [line for line in DERIVED_NOTE_LINES if _find_text(region_runs, line)]
    checks.append(_pass(
        "NOTES_DERIVED", "The three derived notes are printed.",
        "3 derived note lines", f"{len(found)} line(s) found",
        "; ".join(found))
        if len(found) == 3 else _fail(
        "NOTES_DERIVED", "The three derived notes are printed.",
        "3 derived note lines", f"{len(found)} line(s) found",
        "missing: " + "; ".join(line for line in DERIVED_NOTE_LINES if line not in found),
        "an evidence-limiting note is missing from the notes region"))
    return checks


def _conflict_checks(spec: Any, runs: Sequence[TextRun],
                     regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    region = _region_for_heading(regions, runs, "UNRESOLVED CONFLICTS — 7 OF 7 OPEN")
    spec_conflicts = tuple(getattr(spec, "conflicts", ()) or ())
    expected_ids = set(CONFLICT_EXPECTATIONS)
    actual_ids = {conflict.conflict_id for conflict in spec_conflicts}
    checks.append(_pass(
        "SPEC_CONFLICT_SET", "The specification carries the seven frozen conflicts.",
        "the seven frozen conflict ids", f"{len(actual_ids)} conflict id(s)",
        ", ".join(sorted(actual_ids)))
        if actual_ids == expected_ids else _fail(
        "SPEC_CONFLICT_SET", "The specification carries the seven frozen conflicts.",
        "the seven frozen conflict ids", f"{len(actual_ids)} conflict id(s)",
        ", ".join(sorted(actual_ids)),
        "the conflict set is not the frozen set"))

    if region is None:
        for conflict in spec_conflicts:
            checks.append(_fail(
                f"CONFLICT_{conflict.conflict_id}",
                f"Conflict {conflict.conflict_id} remains visible and unresolved.",
                CONFLICT_EXPECTATIONS.get(conflict.conflict_id, ("", ()))[0],
                "conflicts region not found", "no conflicts region",
                "the conflicts region is absent"))
        checks.append(_fail(
            "CONFLICT_RESOLUTION", "The sheet states that all seven conflicts are "
            "unresolved.", "RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS",
            "conflicts region not found", "no conflicts region",
            "the conflicts region is absent"))
        return checks

    lines = [line for line in _group_lines(_runs_in(region, runs))
             if line[0].text.startswith("UNRESOLVED — ")]
    checks.append(_pass(
        "CONFLICTS_HEADING", "The conflicts region carries exactly seven unresolved "
        "conflict lines.", "7 lines starting 'UNRESOLVED — '", f"{len(lines)} line(s)",
        "line starts: " + "; ".join(line[0].text[:32] for line in lines))
        if len(lines) == 7 else _fail(
        "CONFLICTS_HEADING", "The conflicts region carries exactly seven unresolved "
        "conflict lines.", "7 lines starting 'UNRESOLVED — '", f"{len(lines)} line(s)",
        "line starts: " + "; ".join(line[0].text[:32] for line in lines),
        "a conflict disclosure is missing, duplicated or no longer starts UNRESOLVED"))

    for conflict in spec_conflicts:
        keyword, required = CONFLICT_EXPECTATIONS.get(
            conflict.conflict_id, (conflict.conflict_id, ()))
        match = next(
            (line for line in lines if keyword in " ".join(run.text for run in line)), None)
        if match is None:
            checks.append(_fail(
                f"CONFLICT_{conflict.conflict_id}",
                f"Conflict {conflict.conflict_id} remains visible and unresolved.",
                "line containing " + keyword, "line not found",
                "no UNRESOLVED line contains the conflict's own keyword",
                "the conflict is no longer disclosed"))
            continue
        text = " ".join(run.text for run in match)
        missing = [item for item in required if item not in text]
        if not missing:
            checks.append(_pass(
                f"CONFLICT_{conflict.conflict_id}",
                f"Conflict {conflict.conflict_id} remains visible and unresolved.",
                "line containing " + "; ".join(required), text,
                f"line at y={_fmt(match[0].baseline_y, 1)}: {text}"))
        else:
            checks.append(_fail(
                f"CONFLICT_{conflict.conflict_id}",
                f"Conflict {conflict.conflict_id} remains visible and unresolved.",
                "line containing " + "; ".join(required), text,
                f"line at y={_fmt(match[0].baseline_y, 1)}: {text}",
                "a competing value or the unresolved statement is missing or altered"))

    resolution = [run for run in _runs_in(region, runs)
                  if run.text.startswith("RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS")]
    resolution_ok = bool(resolution
                         and "NO VALUE CHOSEN." in resolution[0].text)
    checks.append(_pass(
        "CONFLICT_RESOLUTION",
        "The sheet states that all seven conflicts are unresolved.",
        "RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS — NO VALUE CHOSEN.",
        resolution[0].text if resolution else "not found",
        f"line at y={_fmt(resolution[0].baseline_y, 1)}" if resolution else "absent")
        if resolution_ok else _fail(
        "CONFLICT_RESOLUTION",
        "The sheet states that all seven conflicts are unresolved.",
        "RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS — NO VALUE CHOSEN.",
        resolution[0].text if resolution else "not found", "resolution line missing",
        "the sheet does not state that no value was chosen"))

    spec_unresolved = all(
        getattr(conflict, "resolution", None) == "UNRESOLVED" for conflict in spec_conflicts)
    no_resolved_line = not any(
        line[0].text.startswith("RESOLVED — ") for line in
        _group_lines(_runs_in(region, runs)))
    checks.append(_pass(
        "CONFLICTS_UNRESOLVED",
        "Every conflict remains unresolved; no conflict line claims a resolution.",
        "all 7 resolutions UNRESOLVED", "all 7 UNRESOLVED",
        "specification resolutions are all UNRESOLVED; no line starts 'RESOLVED — '")
        if spec_unresolved and no_resolved_line else _fail(
        "CONFLICTS_UNRESOLVED",
        "Every conflict remains unresolved; no conflict line claims a resolution.",
        "all 7 resolutions UNRESOLVED",
        f"specification unresolved={spec_unresolved}, "
        f"resolved-line-present={not no_resolved_line}",
        "a conflict resolution is claimed",
        "a conflict must stay unresolved until a human decision is recorded"))
    return checks


# ======================================================================================
# D. Geometry and label association.
# ======================================================================================
def _geometry_allowlist_check(inspection: PDF_INSPECTION) -> VerificationCheck:
    borders, banner, region_rects, bands, other = _classify_rects(inspection.rects)
    allowlisted = not other and inspection.curve_count == 0
    expected = "2 borders, 1 banner, 9 regions, 3 bands, 0 curves"
    actual = (f"{len(inspection.rects)} rectangle(s), {inspection.curve_count} curve(s), "
              f"{len(other)} unclassified")
    classified = (f"classified: {len(borders)} borders, {len(banner)} banner, "
                  f"{len(region_rects)} regions, {len(bands)} bands, {len(other)} other")
    if allowlisted:
        return _pass(
            "GEOMETRY_ALLOWLIST",
            "Every rectangle is a declared frame, region or member band, and no curved "
            "geometry is drawn.", expected, actual, classified)
    detail = ("unexpected rectangles: " + "; ".join(
        f"({_fmt(r.x0, 1)},{_fmt(r.y0, 1)})-({_fmt(r.x1, 1)},{_fmt(r.y1, 1)})"
        for r in other)) if other else f"{inspection.curve_count} curved path(s)"
    return _fail(
        "GEOMETRY_ALLOWLIST",
        "Every rectangle is a declared frame, region or member band, and no curved "
        "geometry is drawn.", expected, actual, detail,
        "unsupported connection, plate, hole or other geometry is present")


def _geometry_checks(spec: Any, inspection: PDF_INSPECTION,
                     regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    borders, banner, region_rects, bands, other = _classify_rects(inspection.rects)
    horizontal = [r for r in bands if r.width > 100.0 and r.height <= 5.0]
    verticals = sorted(
        [r for r in bands if r.width <= 5.0 and r.height > 50.0], key=lambda r: r.x0)
    bands_ok = len(horizontal) == 1 and len(verticals) == 2 and len(bands) == 3
    checks.append(_pass(
        "GEOMETRY_MEMBER_BANDS", "The elevation draws one horizontal and two vertical "
        "member bands.",
        "1 horizontal band and 2 vertical bands",
        f"{len(horizontal)} horizontal, {len(verticals)} vertical, {len(bands)} band(s)",
        "; ".join(
            f"x={_fmt(r.x0, 2)}..{_fmt(r.x1, 2)} y={_fmt(r.y0, 2)}..{_fmt(r.y1, 2)}"
            for r in bands))
        if bands_ok else _fail(
        "GEOMETRY_MEMBER_BANDS", "The elevation draws one horizontal and two vertical "
        "member bands.",
        "1 horizontal band and 2 vertical bands",
        f"{len(horizontal)} horizontal, {len(verticals)} vertical, {len(bands)} band(s)",
        "; ".join(
            f"x={_fmt(r.x0, 2)}..{_fmt(r.x1, 2)} y={_fmt(r.y0, 2)}..{_fmt(r.y1, 2)}"
            for r in bands),
        "the schematic member bands are missing or duplicated"))
    if not bands_ok:
        for check_id in ("GEOMETRY_SPAN_7821", "GEOMETRY_SPACING_7645",
                         "GEOMETRY_VERTICAL_2772", "GEOMETRY_VERTICAL_2777",
                         "GEOMETRY_OFFSET_88_LEFT", "GEOMETRY_OFFSET_88_RIGHT",
                         "GEOMETRY_DIMENSION_LINES", "GEOMETRY_LABEL_032X",
                         "GEOMETRY_LABEL_035X"):
            checks.append(_unverifiable(
                check_id, "A band-dependent geometry check.", "measurable member bands",
                "bands not measurable", "no consistent band set",
                "the member bands could not be identified"))
        checks.append(_warn(
            "GEOMETRY_DIMENSION_REFERENCE",
            "Dimension reference semantics are stated by the source.",
            "source states face or centreline references",
            "not verifiable", "no consistent band set",
            "the source does not establish whether the dimensions are to faces or "
            "centrelines"))
        checks.append(_geometry_allowlist_check(inspection))
        return checks

    h = horizontal[0]
    left, right = verticals
    left_centre = (left.x0 + left.x1) / 2.0
    right_centre = (right.x0 + right.x1) / 2.0
    h_x0, h_x1 = h.x0, h.x1

    dimensions = {item.dimension_id: item.value_mm for item in getattr(spec, "dimensions", ())}
    overall = dimensions["elevation-overall-7821"]
    between_verticals = dimensions["elevation-inner-7645"]
    left_length = dimensions["elevation-left-member-2772"]
    right_length = dimensions["elevation-right-member-2777"]
    end_offset = dimensions["elevation-left-end-88"]

    def measure(check_id: str, description: str, measured_mm: float, expected_mm: float,
                evidence: str) -> VerificationCheck:
        delta = abs(measured_mm - expected_mm)
        actual = f"{_fmt(measured_mm)} mm ({_fmt(measured_mm * PRESENTATION_DENOMINATOR, 1)} "
        actual += "source mm at 1:40)"
        expected = f"{_fmt(expected_mm)} mm ({_fmt(expected_mm * PRESENTATION_DENOMINATOR, 1)} "
        expected += "source mm at 1:40)"
        if delta <= GEOMETRY_TOLERANCE_MM:
            return _pass(check_id, description, expected, actual, evidence)
        return _fail(check_id, description, expected, actual,
                     f"{evidence}; delta {_fmt(delta)} mm exceeds "
                     f"{_fmt(GEOMETRY_TOLERANCE_MM)} mm",
                     "the drawn geometry is outside the 1:40 tolerance")

    checks.append(measure(
        "GEOMETRY_SPAN_7821", "The horizontal band is the 7821 mm span at 1:40.",
        h.width, overall / PRESENTATION_DENOMINATOR,
        f"horizontal band x={_fmt(h_x0, 3)}..{_fmt(h_x1, 3)}"))
    checks.append(measure(
        "GEOMETRY_VERTICAL_2772", "The left band is the 2772 mm member at 1:40.",
        left.height, left_length / PRESENTATION_DENOMINATOR,
        f"left band y={_fmt(left.y0, 3)}..{_fmt(left.y1, 3)}"))
    checks.append(measure(
        "GEOMETRY_VERTICAL_2777", "The right band is the 2777 mm member at 1:40.",
        right.height, right_length / PRESENTATION_DENOMINATOR,
        f"right band y={_fmt(right.y0, 3)}..{_fmt(right.y1, 3)}"))
    checks.append(measure(
        "GEOMETRY_SPACING_7645", "The vertical members are 7645 mm apart at 1:40.",
        right_centre - left_centre, between_verticals / PRESENTATION_DENOMINATOR,
        f"left centre={_fmt(left_centre, 3)}, right centre={_fmt(right_centre, 3)}"))
    checks.append(measure(
        "GEOMETRY_OFFSET_88_LEFT",
        "The left member centre is 88 mm from the horizontal member's left end.",
        left_centre - h_x0, end_offset / PRESENTATION_DENOMINATOR,
        f"left centre={_fmt(left_centre, 3)}, span start={_fmt(h_x0, 3)}"))
    checks.append(measure(
        "GEOMETRY_OFFSET_88_RIGHT",
        "The right member centre is 88 mm from the horizontal member's right end.",
        h_x1 - right_centre, end_offset / PRESENTATION_DENOMINATOR,
        f"span end={_fmt(h_x1, 3)}, right centre={_fmt(right_centre, 3)}"))

    long_lines = [
        segment for segment in inspection.segments
        if segment.length > 20.0 and segment.x0 < 256.0 and segment.y0 > 100.0
        and segment.y0 < 250.0]
    horizontal_lines = [s for s in long_lines if s.is_horizontal]
    vertical_lines = [s for s in long_lines if s.is_vertical]
    dimension_ok = (
        len(long_lines) == 4 and len(horizontal_lines) == 2 and len(vertical_lines) == 2)
    line_evidence = "; ".join(
        f"({_fmt(s.x0, 2)},{_fmt(s.y0, 2)})->({_fmt(s.x1, 2)},{_fmt(s.y1, 2)}) "
        f"len={_fmt(s.length, 3)}"
        for s in long_lines)
    if dimension_ok:
        span_line = max(horizontal_lines, key=lambda s: s.length)
        spacing_line = min(horizontal_lines, key=lambda s: s.length)
        left_line = min(vertical_lines, key=lambda s: s.x0)
        right_line = max(vertical_lines, key=lambda s: s.x0)
        failures = []
        if abs(span_line.length * PRESENTATION_DENOMINATOR - overall) > (
                GEOMETRY_TOLERANCE_MM * PRESENTATION_DENOMINATOR):
            failures.append("7821 dimension-line length")
        if abs(spacing_line.length * PRESENTATION_DENOMINATOR - between_verticals) > (
                GEOMETRY_TOLERANCE_MM * PRESENTATION_DENOMINATOR):
            failures.append("7645 dimension-line length")
        if abs(left_line.length * PRESENTATION_DENOMINATOR - left_length) > (
                GEOMETRY_TOLERANCE_MM * PRESENTATION_DENOMINATOR):
            failures.append("2772 dimension-line length")
        if abs(right_line.length * PRESENTATION_DENOMINATOR - right_length) > (
                GEOMETRY_TOLERANCE_MM * PRESENTATION_DENOMINATOR):
            failures.append("2777 dimension-line length")
        if abs(min(span_line.x0, span_line.x1) - h_x0) > GEOMETRY_TOLERANCE_MM:
            failures.append("7821 line start / band edge")
        if abs(max(span_line.x0, span_line.x1) - h_x1) > GEOMETRY_TOLERANCE_MM:
            failures.append("7821 line end / band edge")
        if abs(min(spacing_line.x0, spacing_line.x1) - left_centre) > GEOMETRY_TOLERANCE_MM:
            failures.append("7645 line start / left centre")
        if abs(max(spacing_line.x0, spacing_line.x1) - right_centre) > GEOMETRY_TOLERANCE_MM:
            failures.append("7645 line end / right centre")
        for line, band in ((left_line, left), (right_line, right)):
            low, high = sorted((line.y0, line.y1))
            if abs(low - band.y0) > GEOMETRY_TOLERANCE_MM or \
                    abs(high - band.y1) > GEOMETRY_TOLERANCE_MM:
                failures.append(f"{_fmt(line.length * PRESENTATION_DENOMINATOR, 0)} line / "
                                "member extent")
        if not failures:
            checks.append(_pass(
                "GEOMETRY_DIMENSION_LINES",
                "Four dimension lines measure 7821, 7645, 2772 and 2777 at 1:40 and "
                "attach to the drawn references.",
                "4 dimension lines with matching lengths and endpoints", line_evidence,
                line_evidence))
        else:
            checks.append(_fail(
                "GEOMETRY_DIMENSION_LINES",
                "Four dimension lines measure 7821, 7645, 2772 and 2777 at 1:40 and "
                "attach to the drawn references.",
                "4 dimension lines with matching lengths and endpoints", line_evidence,
                line_evidence, "mismatch: " + ", ".join(failures)))
    else:
        checks.append(_fail(
            "GEOMETRY_DIMENSION_LINES",
            "Four dimension lines measure 7821, 7645, 2772 and 2777 at 1:40 and attach "
            "to the drawn references.",
            "4 long dimension lines in the elevation region",
            f"{len(long_lines)} long line(s): {len(horizontal_lines)} horizontal, "
            f"{len(vertical_lines)} vertical", line_evidence or "none",
            "the expected four dimension lines are missing or extra linework is present"))

    warning_reason = (
        "The frozen specification records the printed 88/7645 values but does not state "
        "whether they are taken to faces or centrelines. The drawn 7645 dimension attaches "
        "to the schematic band centrelines, so the source reference cannot be verified "
        "from this artifact.")
    checks.append(_warn(
        "GEOMETRY_DIMENSION_REFERENCE",
        "Dimension reference semantics are stated by the source.",
        "source states face or centreline references",
        "drawn to schematic band centrelines; source reference not established",
        f"7645 endpoints: {_fmt(left_centre, 3)} and {_fmt(right_centre, 3)} mm "
        "(band centres); vertical endpoints at band top/bottom edges",
        warning_reason))

    elevation_region = _region_for_heading(
        regions, inspection.runs, "ELEVATION — SCHEMATIC FROM PRINTED DIMENSIONS")
    elevation_runs = _runs_in(elevation_region, inspection.runs) \
        if elevation_region else list(inspection.runs)

    def label_check(mark: str, band: PageRect, other_band: PageRect) -> VerificationCheck:
        label = next((run for run in elevation_runs if run.text.startswith(mark + " ")),
                     None)
        if label is None:
            return _fail(
                f"GEOMETRY_LABEL_{mark}", f"The {mark} label is adjacent to its member.",
                f"{mark} label within {_fmt(LABEL_MAX_GAP_MM, 1)} mm of its band",
                "label not found", "no label run in the elevation region",
                "the member label is missing")
        gap = max(band.x0 - label.x1, label.x0 - band.x1, 0.0)
        other_gap = max(other_band.x0 - label.x1, label.x0 - other_band.x1, 0.0)
        if gap <= LABEL_MAX_GAP_MM and other_gap > gap:
            return _pass(
                f"GEOMETRY_LABEL_{mark}", f"The {mark} label is adjacent to its member.",
                f"label within {_fmt(LABEL_MAX_GAP_MM, 1)} mm of its band and nearer to "
                "it than the other member",
                f"gap {_fmt(gap, 3)} mm to its member; {_fmt(other_gap, 1)} mm to the "
                "other member",
                f"label x={_fmt(label.x0, 2)}..{_fmt(label.x1, 2)}, "
                f"band x={_fmt(band.x0, 2)}..{_fmt(band.x1, 2)}")
        return _fail(
            f"GEOMETRY_LABEL_{mark}", f"The {mark} label is adjacent to its member.",
            f"label within {_fmt(LABEL_MAX_GAP_MM, 1)} mm of its band and nearer to it "
            "than the other member",
            f"gap {_fmt(gap, 1)} mm to its member; {_fmt(other_gap, 1)} mm to the other",
            f"label x={_fmt(label.x0, 2)}..{_fmt(label.x1, 2)}, "
            f"band x={_fmt(band.x0, 2)}..{_fmt(band.x1, 2)}",
            "the member label is detached from the member it names or is associated "
            "with the wrong member")

    checks.append(label_check("032X", left, right))
    checks.append(label_check("035X", right, left))
    checks.append(_geometry_allowlist_check(inspection))
    return checks


# ======================================================================================
# E. Layout and readability.
# ======================================================================================
def _text_layout_checks(inspection: PDF_INSPECTION,
                        regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    outside = [
        run for run in inspection.runs
        if run.x0 < CONTENT_MARGIN_MM - TEXT_TOLERANCE_MM
        or run.y0 < CONTENT_MARGIN_MM - TEXT_TOLERANCE_MM
        or run.x1 > 404.0 + TEXT_TOLERANCE_MM
        or run.y1 > 281.0 + TEXT_TOLERANCE_MM]
    checks.append(_pass(
        "LAYOUT_TEXT_MARGIN", "Every text run is inside the page content margin.",
        f"all text inside {CONTENT_MARGIN_MM:g}..404 x {CONTENT_MARGIN_MM:g}..281 mm",
        f"{len(inspection.runs)} run(s) checked, {len(outside)} outside",
        "the text layer's page-space boxes were measured from the PDF matrices")
        if not outside else _fail(
        "LAYOUT_TEXT_MARGIN", "Every text run is inside the page content margin.",
        f"all text inside {CONTENT_MARGIN_MM:g}..404 x {CONTENT_MARGIN_MM:g}..281 mm",
        f"{len(outside)} run(s) outside", "; ".join(
            f"{run.text[:30]!r} at ({_fmt(run.x0, 1)},{_fmt(run.y0, 1)})"
            f"-({_fmt(run.x1, 1)},{_fmt(run.y1, 1)})" for run in outside[:4]),
        "text reaches outside the declared content margin"))

    stray = []
    for run in inspection.runs:
        if run.y0 >= 246.0 - TEXT_TOLERANCE_MM:
            continue
        containing = [region for region in regions if _inside(region, run)]
        if len(containing) != 1:
            stray.append(run)
    checks.append(_pass(
        "LAYOUT_TEXT_CONTAINMENT",
        "Every body text run sits inside exactly one content region.",
        "each run inside one of the nine regions (masthead above them)",
        f"{len(inspection.runs)} run(s) checked, {len(stray)} stray",
        "region containment measured from text boxes and the PDF's own rectangles")
        if not stray else _fail(
        "LAYOUT_TEXT_CONTAINMENT",
        "Every body text run sits inside exactly one content region.",
        "each run inside one of the nine regions (masthead above them)",
        f"{len(stray)} stray run(s)", "; ".join(
            f"{run.text[:30]!r} at ({_fmt(run.x0, 1)},{_fmt(run.y0, 1)})"
            for run in stray[:4]),
        "text is clipped, outside its block, or floating between regions"))

    overlaps = []
    for index, first in enumerate(inspection.runs):
        for second in inspection.runs[index + 1:]:
            overlap_x = min(first.x1, second.x1) - max(first.x0, second.x0)
            overlap_y = min(first.y1, second.y1) - max(first.y0, second.y0)
            if overlap_x > OVERLAP_TOLERANCE_MM and overlap_y > OVERLAP_TOLERANCE_MM:
                overlaps.append((first, second))
    checks.append(_pass(
        "LAYOUT_TEXT_OVERLAP", "No two text runs overlap.",
        "0 overlapping text pairs", f"{len(overlaps)} overlapping pair(s)",
        "pairwise page-space text-box intersection")
        if not overlaps else _fail(
        "LAYOUT_TEXT_OVERLAP", "No two text runs overlap.",
        "0 overlapping text pairs", f"{len(overlaps)} overlapping pair(s)",
        "; ".join(f"{a.text[:24]!r} / {b.text[:24]!r}" for a, b in overlaps[:3]),
        "overlapping text is unreadable and normally hides a value"))

    sizes = [run.size for run in inspection.runs]
    minimum = min(sizes) if sizes else 0.0
    checks.append(_pass(
        "LAYOUT_FONT_MIN", "Every printed text run is at least 5.6 pt.",
        f">= {MIN_FONT_SIZE_PT} pt", f"minimum {_fmt(minimum, 2)} pt",
        f"{len(sizes)} run(s); smallest run size {_fmt(minimum, 2)} pt")
        if sizes and minimum >= MIN_FONT_SIZE_PT - 0.001 else _fail(
        "LAYOUT_FONT_MIN", "Every printed text run is at least 5.6 pt.",
        f">= {MIN_FONT_SIZE_PT} pt", f"minimum {_fmt(minimum, 2)} pt",
        f"{len(sizes)} run(s); smallest run size {_fmt(minimum, 2)} pt",
        "text below the declared minimum note size is not comfortably legible"))
    return checks


# ======================================================================================
# F. Scale, safety statements and evidence classification.
# ======================================================================================
def _safety_checks(inspection: PDF_INSPECTION,
                   regions: Sequence[PageRect]) -> list[VerificationCheck]:
    checks: list[VerificationCheck] = []
    runs = inspection.runs
    all_text = " ".join(run.text for run in runs)

    title_region = _region_for_heading(regions, runs, "STEELSPEC")
    title_runs = _runs_in(title_region, runs) if title_region else []
    label = next((run for run in title_runs if run.text == SCALE_LABEL), None)
    value = next((run for run in title_runs if run.text == SCALE_VALUE), None)
    pair_ok = (
        label is not None and value is not None
        and abs(label.x0 - value.x0) <= 1.0
        and 2.0 <= label.baseline_y - value.baseline_y <= 8.0)
    contiguous = SCALE_DECLARATION in all_text
    if pair_ok or contiguous:
        evidence = (
            f"title-block label at ({_fmt(label.x0, 1)}, {_fmt(label.baseline_y, 1)}) "
            f"with value at ({_fmt(value.x0, 1)}, {_fmt(value.baseline_y, 1)})"
            if pair_ok and label is not None and value is not None
            else "colon-joined declaration found in the text layer")
        checks.append(_pass(
            "SAFETY_SCALE", "The output scale is declared presentation-only.",
            SCALE_DECLARATION, f"{SCALE_LABEL} / {SCALE_VALUE}", evidence))
    else:
        checks.append(_fail(
            "SAFETY_SCALE", "The output scale is declared presentation-only.",
            SCALE_DECLARATION,
            f"label={label.text if label else 'missing'}, "
            f"value={value.text if value else 'missing'}",
            f"title-block runs: {[run.text for run in title_runs]}",
            "the title block does not pair the output scale with its presentation-only "
            "declaration"))

    note = SCALE_NOTE in all_text
    checks.append(_pass(
        "SAFETY_SCALE_NOTE", "The sheet states that the scale is valid only at A3 / 100%.",
        SCALE_NOTE, "present", "exact statement found in the text layer")
        if note else _fail(
        "SAFETY_SCALE_NOTE", "The sheet states that the scale is valid only at A3 / 100%.",
        SCALE_NOTE, "missing", "no exact statement in the text layer",
        "the output scale's print-size limit is not disclosed"))

    adjacency = ADJACENCY_NOTICE in all_text
    checks.append(_pass(
        "SAFETY_ADJACENCY",
        "The sheet states that member adjacency is schematic and establishes no "
        "connection arrangement.", ADJACENCY_NOTICE, "present",
        "exact statement found in the text layer")
        if adjacency else _fail(
        "SAFETY_ADJACENCY",
        "The sheet states that member adjacency is schematic and establishes no "
        "connection arrangement.", ADJACENCY_NOTICE, "missing",
        "no exact statement in the text layer",
        "the drawn abutment could be mistaken for an established connection"))

    control = DOCUMENT_CONTROL_NOTICE in all_text
    checks.append(_pass(
        "SAFETY_DOC_CONTROL",
        "The sheet is marked as an uncontrolled reproduction, not the issued drawing.",
        DOCUMENT_CONTROL_NOTICE, "present", "exact statement found in the text layer")
        if control else _fail(
        "SAFETY_DOC_CONTROL",
        "The sheet is marked as an uncontrolled reproduction, not the issued drawing.",
        DOCUMENT_CONTROL_NOTICE, "missing", "no exact statement in the text layer",
        "the sheet reuses the real drawing identity without a document-control warning"))

    pilot_count = sum(PILOT_MARKING in run.text for run in runs)
    checks.append(_pass(
        "SAFETY_PILOT", "The pilot-review, not-for-construction marking is prominent.",
        f"at least 2 occurrences of {PILOT_MARKING!r}",
        f"{pilot_count} occurrence(s)", "banner, masthead and title-block status counted")
        if pilot_count >= 2 else _fail(
        "SAFETY_PILOT", "The pilot-review, not-for-construction marking is prominent.",
        f"at least 2 occurrences of {PILOT_MARKING!r}", f"{pilot_count} occurrence(s)",
        "occurrences counted across the text layer",
        "the not-for-construction marking is missing or not repeated"))

    tokens = set(re.findall(r"[A-Za-z]+", all_text))
    checks.append(_pass(
        "SAFETY_NO_NTS", "The contradictory NTS scale declaration is absent.",
        "no NTS token", "absent", "tokenised the whole text layer")
        if "NTS" not in tokens else _fail(
        "SAFETY_NO_NTS", "The contradictory NTS scale declaration is absent.",
        "no NTS token", "present", "an NTS token appears in the text layer",
        "NTS contradicts the declared 1:40 presentation geometry"))

    positive_problems = []
    for run in runs:
        text = run.text
        if "APPROVED" in text and "ENG APPROVED: NO" not in text:
            positive_problems.append(f"APPROVED in {text[:50]!r}")
        if "READY" in text and not (
                "NOT A FABRICATION-READY DRAWING" in text or "FAB READY: NO" in text):
            positive_problems.append(f"READY in {text[:50]!r}")
    for phrase in ("APPROVED FOR", "READY FOR", "FABRICATION READY", "READY TO",
                   "VERIFIED"):
        if phrase in all_text:
            positive_problems.append(f"positive phrase {phrase!r}")
    checks.append(_pass(
        "SAFETY_NO_READINESS",
        "The sheet claims neither engineering approval nor fabrication readiness.",
        "no positive approval/readiness claim", "no positive claim",
        "every APPROVED/READY occurrence is inside a negative statement")
        if not positive_problems else _fail(
        "SAFETY_NO_READINESS",
        "The sheet claims neither engineering approval nor fabrication readiness.",
        "no positive approval/readiness claim", "; ".join(positive_problems),
        "positive claim scan over the text layer",
        "a positive engineering or fabrication state is claimed"))

    disclosures = [item for item in REQUIRED_DISCLOSURES if item not in all_text]
    checks.append(_pass(
        "EVIDENCE_PRESENTATION_DISCLOSURES",
        "Every presentation-only and unestablished element is explicitly disclosed.",
        f"{len(REQUIRED_DISCLOSURES)} required disclosures", "all present",
        "; ".join(REQUIRED_DISCLOSURES))
        if not disclosures else _fail(
        "EVIDENCE_PRESENTATION_DISCLOSURES",
        "Every presentation-only and unestablished element is explicitly disclosed.",
        f"{len(REQUIRED_DISCLOSURES)} required disclosures",
        f"{len(disclosures)} missing", "missing: " + "; ".join(disclosures),
        "an evidence limitation is no longer disclosed"))

    _, _, _, bands, other = _classify_rects(inspection.rects)
    bands_ok = len(bands) == 3 and inspection.curve_count == 0
    checks.append(_pass(
        "EVIDENCE_BANDS_NOT_PROFILES",
        "The member bands are schematic rectangles, not PFC section profiles.",
        "3 plain rectangles, 0 curved/section paths",
        f"{len(bands)} band(s), {inspection.curve_count} curve(s)",
        "band dimensions: " + "; ".join(
            f"{_fmt(r.width, 2)} x {_fmt(r.height, 2)} mm" for r in bands))
        if bands_ok else _fail(
        "EVIDENCE_BANDS_NOT_PROFILES",
        "The member bands are schematic rectangles, not PFC section profiles.",
        "3 plain rectangles, 0 curved/section paths",
        f"{len(bands)} band(s), {inspection.curve_count} curve(s)",
        "the band set is not the three schematic rectangles",
        "a section profile or curved geometry has been introduced"))

    forbidden_geometry = [token for token in ("Ø", "BOLT GROUP", "WELD SYMBOL",
                                              "HOLE PATTERN", "CUT A-A AT",
                                              "DETAIL 30", "DETAIL 38")
                          if token in all_text]
    negative_geometry_text = (
        "LOCATED CONNECTION GEOMETRY NOT ESTABLISHED" in all_text
        and "BOLT GEOMETRY — NONE DRAWN." in all_text
        and "HOLE GEOMETRY / DIAMETER" in all_text)
    connection_ok = (
        not forbidden_geometry and not other and inspection.curve_count == 0
        and negative_geometry_text)
    checks.append(_pass(
        "EVIDENCE_NO_CONNECTION_GEOMETRY",
        "No unsupported connection, bolt, hole, weld or plate geometry is drawn.",
        "no located geometry; the negative disclosures are present",
        "no unsupported geometry", "rectangles classified; 0 curves; negative disclosures "
        "present")
        if connection_ok else _fail(
        "EVIDENCE_NO_CONNECTION_GEOMETRY",
        "No unsupported connection, bolt, hole, weld or plate geometry is drawn.",
        "no located geometry; the negative disclosures are present",
        f"forbidden={forbidden_geometry}, unclassified={len(other)}, "
        f"curves={inspection.curve_count}",
        "unsupported geometry or a missing negative disclosure",
        "the sheet must not invent connection geometry"))

    identity_hits = [token for token in FORBIDDEN_IDENTITY_TOKENS
                     if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])",
                                  all_text)]
    membership_statement = "NO A007 MEMBERSHIP" in all_text
    checks.append(_pass(
        "EVIDENCE_NO_MEMBERSHIP_IDENTITY",
        "No structural membership or mark identity is invented.",
        "no B/S/250PFC identity and an explicit no-membership statement",
        "no invented identity", "no forbidden identity token; the no-membership "
        "statement is present")
        if not identity_hits and membership_statement else _fail(
        "EVIDENCE_NO_MEMBERSHIP_IDENTITY",
        "No structural membership or mark identity is invented.",
        "no B/S/250PFC identity and an explicit no-membership statement",
        f"identity tokens={identity_hits}, membership statement={membership_statement}",
        "a structural identity or a missing no-membership statement",
        "the sheet must not infer structural membership"))
    return checks


# ======================================================================================
# Entry point.
# ======================================================================================
def _read_pdf(pdf: bytes | bytearray | str | Path) -> bytes:
    if isinstance(pdf, (bytes, bytearray)):
        return bytes(pdf)
    return Path(pdf).read_bytes()


def verify_a007_assembly_elevation(
    pdf: bytes | bytearray | str | Path,
    *,
    spec: Any | None = None,
    expected_sha256: str | None = None,
) -> VerificationReport:
    """Independently verify one A007 schematic elevation PDF.

    `pdf` may be bytes or a path. `spec` defaults to the frozen M1.11A specification; a
    supplied specification whose fingerprint differs from the frozen fingerprint is
    reported as a failure and content verification is not attempted against it.
    `expected_sha256` is optional; when supplied, a changed digest is a clear failure.
    """
    spec = spec if spec is not None else getattr(
        spec_module, "A007_REPRODUCTION_SPEC", None)
    fingerprint = getattr(spec, "fingerprint", None) if spec is not None else None

    try:
        data = _read_pdf(pdf)
    except Exception as exc:
        return VerificationReport(
            pdf_sha256=None, spec_fingerprint=fingerprint, page_count=None,
            checks=(_fail(
                "PDF_READABLE", "The supplied PDF can be read.",
                "a readable PDF file or bytes", f"unreadable: {type(exc).__name__}",
                str(exc), "the PDF could not be opened"),))
    sha = hashlib.sha256(data).hexdigest()

    try:
        inspection = _inspect(data)
    except Exception as exc:
        return VerificationReport(
            pdf_sha256=sha, spec_fingerprint=fingerprint, page_count=None,
            checks=(_fail(
                "PDF_READABLE", "The bytes parse as a readable PDF.",
                "a readable PDF document", f"unreadable: {type(exc).__name__}",
                f"{type(exc).__name__}: {exc}",
                "the bytes are not a valid PDF"),))

    checks: list[VerificationCheck] = []
    checks.extend(_identity_checks(inspection, expected_sha256))

    if inspection.page_count != 1:
        checks.append(_unverifiable(
            "CONTENT_CHECKS", "Content, geometry and layout checks can run.",
            "one page", f"{inspection.page_count} page(s)", "no single page to inspect",
            "the content checks need exactly one page"))
        return VerificationReport(
            pdf_sha256=sha, spec_fingerprint=fingerprint,
            page_count=inspection.page_count, checks=tuple(checks))

    checks.extend(_spec_checks(spec, inspection.runs) if spec is not None else (
        _fail("SPEC_SCHEMA", "The supplied specification is present.",
              FROZEN_SPEC_SCHEMA, "no specification supplied",
              "spec=None", "the verifier has no reference specification"),))

    if fingerprint != FROZEN_SPEC_FINGERPRINT:
        checks.append(_unverifiable(
            "CONTENT_CHECKS",
            "Content verification against the frozen specification.",
            "the frozen M1.11A specification", str(fingerprint),
            "the supplied specification is not the frozen specification",
            "content checks are not attempted against an unauthenticated reference"))
        return VerificationReport(
            pdf_sha256=sha, spec_fingerprint=fingerprint,
            page_count=inspection.page_count, checks=tuple(checks))

    _, _, regions, _, _ = _classify_rects(inspection.rects)
    checks.extend(_layout_checks(inspection))
    checks.extend(_schedule_checks(spec, inspection.runs, regions))
    checks.extend(_dimension_checks(spec, inspection.runs, regions))
    checks.extend(_note_checks(spec, inspection.runs, regions))
    checks.extend(_conflict_checks(spec, inspection.runs, regions))
    checks.extend(_geometry_checks(spec, inspection, regions))
    checks.extend(_text_layout_checks(inspection, regions))
    checks.extend(_safety_checks(inspection, regions))

    return VerificationReport(
        pdf_sha256=sha, spec_fingerprint=fingerprint,
        page_count=inspection.page_count, checks=tuple(checks))
