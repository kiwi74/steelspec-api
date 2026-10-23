"""
AI analysis module — the ONLY place in the codebase that talks to
Claude's vision API. Its job is narrow and deliberate: render PDF
pages to images, ask Claude what's on each page, and hand back
exactly what it said.

This module does NOT:
  - match sections against the steel_sections reference table
  - decide what's steel vs. timber vs. junk
  - resolve duplicate/conflicting marks across pages
  - write anything to steel_members, connections, or any other
    engineering-data table

Those are the validation and engineering_data modules' jobs. Keeping
this module "dumb" (it reports what it saw, nothing more) means the
one component making non-deterministic AI calls has the smallest
possible surface area, and every decision downstream of it is
ordinary, testable Python logic.
"""
import base64
import json
import math
from dataclasses import dataclass, field
from io import BytesIO

from pdf2image import convert_from_bytes, convert_from_path
from anthropic import Anthropic
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

from app.config import ANTHROPIC_API_KEY, PDF_VISION_MODEL
from app.engineering_data.repository import upload_page_image
# Wave 3J Phase B — these two conditions previously raised a bare `RuntimeError`,
# which made them indistinguishable by type from each other and from anything else
# in the process. Both subclass `RuntimeError`, so every existing handler (and every
# existing `except RuntimeError`) still catches them and no control flow changed;
# what changed is that the two conditions are now separately nameable, which is
# what lets a persistence boundary classify them without reading their text.
from app.validation.failure_classification import ProviderNotConfigured, SourceUnreadable

EXTRACTION_SYSTEM_PROMPT = """You are analysing a structural engineering or architectural drawing page for steel fabrication information.

STRICT RULES — these are non-negotiable:
- Extract only information explicitly present on this drawing page. Do not design, calculate, assume, or invent anything.
- If a value is not shown on the page, use null — never guess or infer a typical value.
- If something is ambiguous or you are not confident, still report your best reading but lower the confidence score accordingly.
- Every steel member or connection you report must actually appear on this page — do not report items you recall from a different page.
- Do not assume mark-letter conventions (e.g. "B" does not always mean beam). Use context on the page itself.
- Report the mark exactly as labelled — do not append the section size to the mark string. If a callout reads "P1 89x5 SHS", the mark is "P1" and the section is "89x5 SHS", reported as separate fields.
- For connections: only report bolt/plate/weld specifications that are explicitly shown or dimensioned on this page. If a connection is referenced (e.g. "see Detail 4/S102") but not shown here, do not guess its contents — just note the detail reference.
- Material: report a material grade/specification ONLY when it is explicitly stated on this page for the connection (or for the members it joins when clearly associated with them). Preserve the exact wording — never normalise one designation into another (e.g. "AS/NZS 3678-300" is not "300PLUS"). Never infer a grade from the member's section size, member type, project location, convention, history or any other context; null when no material is stated.

- Assembly membership: report a member's `assembly_reference` ONLY when THIS page explicitly states the assembly that member belongs to (for example, an assembly or fabrication drawing's own member schedule, or an explicit note naming the assembly). Do NOT report it merely because a mark appears near an assembly number, shares a sheet with one, or has a similar section, length, plate or connection detail — that is NOT membership, and the value is null. Never infer it from the mark's name, the member's section, a GA location or any other context.

For this page, identify:
1. Drawing metadata if visible: drawing number, title, revision.
2. Every identifiable steel member: mark, member type if stated, section/size, quantity if stated, length in mm if explicitly dimensioned (else null), grid or level reference if shown, detail reference if shown, and the assembly it belongs to if THIS page explicitly states it (else null).
3. Every identifiable connection: which member marks it joins, connection type, and any bolt/plate/weld specifications explicitly shown.

Respond with ONLY valid JSON, no other text, in exactly this shape:
{
  "drawing_number": "S101" or null,
  "drawing_title": "Framing Plan" or null,
  "revision": "B" or null,
  "members": [
    {
      "mark": "B8",
      "member_type": "beam",
      "section": "250UB37",
      "quantity": 1,
      "length_mm": null,
      "grid_reference": "A-B/2",
      "detail_reference": "D15",
      "assembly_reference": "A006" or null,
      "confidence": 92
    }
  ],
  "connections": [
    {
      "detail_reference": "D15",
      "grid_reference": "A-B/2",
      "connects_members": ["B8", "C1"],
      "connection_type": "bolted",
      "bolts": [{"quantity": 4, "size": "M20", "grade": "8.8"}],
      "plates": [{"type": "end_plate", "thickness_mm": 12, "width_mm": 180, "depth_mm": 250}],
      "welds": [{"type": "fillet", "size_mm": 8}],
      "material": "300PLUS" or null,
      "confidence": 88
    }
  ]
}

For "material": the exact designation as printed on the page (e.g. "300PLUS", "AS/NZS 3678-300", "S355") or null when the page states none.

Omit "bolts", "plates", or "welds" arrays entirely (or leave empty) if that information isn't shown for a connection — do not invent placeholder values.

If this page has no steel member or connection information at all (e.g. it's a cover sheet or an unrelated architectural elevation), respond with:
{"drawing_number": null, "drawing_title": null, "revision": null, "members": [], "connections": []}
"""


#: How much of an unparseable response is retained for diagnosis. Long enough to show
#: HOW the JSON broke — a prose preamble, a fence that was not stripped, a tail cut off
#: mid-object — and short enough that a whole page of the model's output is never
#: stored. E2E-002L could not tell "the model answered badly" from "the answer did not
#: fit" because nothing about the response survived the failure; this is the bound on
#: what survives.
DIAGNOSTIC_EXCERPT_CHARS = 500


@dataclass
class PageExtraction:
    """Exactly what Claude reported for one page — untouched, unmatched, unvalidated."""
    page_number: int
    drawing_number: str | None = None
    drawing_title: str | None = None
    revision: str | None = None
    raw_members: list[dict] = field(default_factory=list)
    raw_connections: list[dict] = field(default_factory=list)
    parse_failed: bool = False
    #: The provider's own reason for ending generation, recorded ONLY for a page whose
    #: response could not be parsed. `max_tokens` here is the whole difference between a
    #: model that answered badly and an answer that did not fit, and no amount of
    #: re-reading an empty payload can tell those apart afterwards. It is recorded, never
    #: interpreted: whatever the provider said is what is kept, including nothing.
    stop_reason: str | None = None
    #: The first `DIAGNOSTIC_EXCERPT_CHARS` characters of a response that could not be
    #: parsed, recorded for the same reason and under the same rule. Diagnosis only: no
    #: reader may treat it as a reading, and a page carrying one is still `parse_failed`
    #: with no members, no connections and no engineering data of any kind.
    raw_response_excerpt: str | None = None
    #: What the SUCCESSFUL response looked like around the contract object — recorded so
    #: that a reading which parsed can say whether it parsed trivially or only because the
    #: surrounding commentary was worked around (L12). Without it a successful extraction
    #: leaves no trace of the shape it came from, and "the parser recovered this" cannot
    #: be told from "the provider happened to answer plainly this time".
    #:
    #: Diagnosis only, and the strictest case of it: this is a statement ABOUT a response,
    #: never a statement about a drawing. It is not a contract key, it is never consulted
    #: by the parser, and no reader may treat it as a reading or as engineering evidence.
    #: `None` on a page that FAILED — a failure already says everything about its own
    #: response through `stop_reason` and `raw_response_excerpt`.
    response_shape: str | None = None
    #: The REGION of the page this reading was taken from, in normalised MediaBox
    #: coordinates (x0, y0, x1, y1) — origin TOP-LEFT, x increasing right, y increasing
    #: down, each in [0, 1]. `None` means the reading is of the WHOLE page, which is what
    #: every reading taken before this field existed is, so every existing constructor and
    #: consumer keeps its exact meaning and a page-level reading is never mistaken for a
    #: region reading. It is traceability, not a reading: it states WHERE the image came
    #: from, never any part of what it said. `page_number` stays the REAL page of the
    #: document, so a region reading is addressed by (page, region) like any other.
    source_region: tuple[float, float, float, float] | None = None


#: The five keys a response must carry to be an extraction of a drawing page. An object
#: without all of them is some other JSON — an example, a fragment, a decoy — and is not
#: a reading of anything, whatever else it happens to be.
CONTRACT_KEYS = ("drawing_number", "drawing_title", "revision", "members", "connections")


def _complete_json_objects(text: str) -> list[str]:
    """Every syntactically COMPLETE top-level `{...}` span in `text`, in the order they appear.

    A scanner rather than a search for the first `{` and the last `}`, because those two
    characters carry no meaning outside the string grammar: they appear inside quoted
    member marks and detail references, and in the commentary the model writes around its
    JSON. This walks the text once, tracking brace and bracket nesting, quoted strings,
    escaped quotes and escaped backslashes — so a brace inside a string is text, and a
    brace inside an unterminated string is nothing at all.

    Square brackets are tracked for the same reason braces are: an object inside an array
    is an element of that array, and a response whose answer is `[<contract>]` has not
    stated a contract at the top level. Counting only braces would have accepted exactly
    that, since a one-element array holds one object.

    An object that never closes produces NO span, and that is the whole of this module's
    answer to truncation: nothing here repairs, closes, balances, appends or completes
    anything, so a response cut off mid-object yields no candidate rather than a
    plausible-looking one.
    """
    spans: list[str] = []
    depth = 0
    brackets = 0
    start: int | None = None
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "[":
            brackets += 1
        elif char == "]":
            if brackets > 0:
                brackets -= 1
        elif char == "{":
            # A candidate starts only outside every other structure. An object inside an
            # array is an element of that array, not an answer standing on its own.
            if depth == 0 and brackets == 0:
                start = index
            depth += 1
        elif char == "}":
            if depth > 0:
                depth -= 1
                if depth == 0:
                    if start is not None and brackets == 0:
                        spans.append(text[start:index + 1])
                    start = None
    return spans


def _extract_json(text: str) -> dict:
    """The page's extraction, out of whatever else the model wrote around it.

    The model is asked for one JSON object and nothing else, and most of the time that is
    what comes back — sometimes bare, sometimes in a fenced block, sometimes with a
    sentence of explanation before or after it. All of those carry exactly one complete
    object with the extraction contract, and that object is the reading.

    What is NOT accepted is anything less definite than that. An object missing a
    contract key is not a reading; nor is an arbitrary object that merely parses; nor is
    a response with several contract-shaped objects in it, where which one is the reading
    is precisely what is unstated. Each of those raises rather than being resolved by
    picking one, because a wrongly chosen object is worse than a recorded failure: it
    attaches one page's reading to another page, or turns an arbitrary payload into a
    page that apparently held nothing, and neither is visible afterwards.

    A TRUNCATED response is refused for the same reason and by the same rule — it has no
    COMPLETE contract object, so it has no candidate. Raising the output ceiling is a
    separate question and this function does not answer it.

    Raises `json.JSONDecodeError`, which is the failure the caller already handles: a
    refusal here becomes `parse_failed=True` with no members and no connections, exactly
    as an unparseable response always has.
    """
    contracts: list[dict] = []
    for span in _complete_json_objects(text):
        try:
            candidate = json.loads(span)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and all(key in candidate for key in CONTRACT_KEYS):
            contracts.append(candidate)

    if len(contracts) == 1:
        return contracts[0]
    if not contracts:
        raise json.JSONDecodeError(
            "the response carries no complete JSON object with the extraction contract; a "
            "reading is not assembled out of a fragment, an arbitrary object, or a "
            "response cut off before its object closed",
            text, 0,
        )
    raise json.JSONDecodeError(
        f"the response carries {len(contracts)} complete JSON objects with the extraction "
        "contract; which of them is this page's reading is unstated, and one is not "
        "chosen over the others",
        text, 0,
    )


# ======================================================================================
# L12 — what a response looked like around the object that was read out of it.
#
# One vocabulary, so a shape is a fixed word rather than a description somebody invents
# at the call site. The distinction that matters is NOT cosmetic: the first two shapes
# parse under the rule this module has always had, and the third does not — it parses
# only because `_extract_json` now looks for the object rather than demanding the whole
# response be one. Recording which of them a reading came from is the difference between
# knowing that the parser recovered something and merely hoping it did.
# ======================================================================================
RESPONSE_SHAPE_CLEAN_JSON = "clean_json"
RESPONSE_SHAPE_FENCED_JSON = "fenced_json"
RESPONSE_SHAPE_FENCED_JSON_WITH_TRAILING_PROSE = "fenced_json_with_trailing_prose"
RESPONSE_SHAPE_UNKNOWN = "unknown"

RESPONSE_SHAPES = (
    RESPONSE_SHAPE_CLEAN_JSON,
    RESPONSE_SHAPE_FENCED_JSON,
    RESPONSE_SHAPE_FENCED_JSON_WITH_TRAILING_PROSE,
    RESPONSE_SHAPE_UNKNOWN,
)

#: The two fence spellings the module has always tolerated.
_OPENING_FENCES = ("```", "```json")


def _response_shape(text: str) -> str:
    """What surrounded the contract object in a response that parsed — nothing more.

    Read off the RAW response, before anything is normalised, because the whole point is
    to describe what the provider sent rather than what this module made of it.

    `fenced_json_with_trailing_prose` is the decisive word: it is the shape `_extract_json`
    could not read before L8 and can read now, so a reading carrying it is a reading the
    parser genuinely recovered. `clean_json` and `fenced_json` both parsed under the old
    rule as well, and a reading carrying either proves nothing about L8 either way.

    Anything outside that vocabulary — prose *before* the object, several objects, an
    object whose boundaries this function cannot describe — is `unknown`, which is stated
    rather than guessed at. `unknown` still means "not the plain case", so it carries the
    same signal as the trailing-prose word without claiming a shape that was not seen.
    """
    stripped = text.strip()
    spans = _complete_json_objects(stripped)
    if len(spans) != 1:
        return RESPONSE_SHAPE_UNKNOWN

    span = spans[0]
    at = stripped.find(span)
    before = stripped[:at].strip()
    after = stripped[at + len(span):].strip()

    opening_fence = before in _OPENING_FENCES
    if before and not opening_fence:
        # Prose ahead of the object. A real and recoverable shape, but not one of the
        # four words, so it is not dressed up as one.
        return RESPONSE_SHAPE_UNKNOWN

    if not after:
        return RESPONSE_SHAPE_CLEAN_JSON if not before else RESPONSE_SHAPE_FENCED_JSON
    if after == "```":
        return RESPONSE_SHAPE_FENCED_JSON

    # Something follows the object. A closing fence may precede it; prose is what matters.
    trailing = after[len(("```")):].strip() if after.startswith("```") else after
    if trailing:
        return RESPONSE_SHAPE_FENCED_JSON_WITH_TRAILING_PROSE
    return RESPONSE_SHAPE_UNKNOWN


def _stop_reason_of(response) -> str | None:
    """How the provider says generation ended, or None when it says nothing.

    Read defensively and recorded verbatim. A response that carries no stop reason is
    not an error — this is diagnosis, so an absent one is stored as absent rather than
    guessed at or defaulted to a value that would read as a finding.
    """
    reason = getattr(response, "stop_reason", None)
    return reason if isinstance(reason, str) and reason else None


def render_pages_to_png(filepath: str, max_pages: int, *, first_page: int = 1) -> list[bytes]:
    """Render `max_pages` PDF pages starting at 1-based `first_page` to PNGs
    at a resolution good enough for a vision model to read drawing text."""
    images = convert_from_path(
        filepath, dpi=200, fmt="png",
        first_page=first_page, last_page=first_page + max_pages - 1,
    )
    pages = []
    for img in images:
        buf = BytesIO()
        img.save(buf, format="PNG")
        pages.append(buf.getvalue())
    return pages


# --------------------------------------------------------------------------------------
# REGION RENDERING — how large a crop may be, and how to render exactly one rectangle.
#
# WHY THIS EXISTS. A whole A1 sheet rendered at 200 dpi is 6622 px wide. The provider
# downscales it to the model's own budget before the model ever sees it, so a 1:5 detail
# occupying ~15% of the sheet arrives at ~200 px and the model fills the gap by inventing
# values. A crop does not raise that budget — nothing can — it SPENDS it on the detail
# instead of on the rest of the sheet. That is the whole mechanism, and it is why the crop
# must be sized to the model's budget rather than to a fixed dpi.
#
# TWO DIFFERENT LIMITS, and they fail differently:
#   * the API's per-image dimension limit is a REJECTION (a 400), and it is hard;
#   * the model's own budget is a SILENT DOWNSCALE — the model simply never sees more.
# Both are enforced here, and the second one is the reason a "higher dpi" is not the goal.
#
# The per-model table is the one published by the provider (Vision docs, "Resolution and
# token cost"): images are measured in 28x28 px PATCHES ("visual tokens") and any image
# over EITHER the long-edge or the token limit is downscaled before processing. Unknown
# models deliberately resolve to the STANDARD budget: over-allocating would silently waste
# tokens and, worse, would assume a limit that may not exist. Under-allocating only loses
# resolution, and the sizing is derived from the model id at every call, so a model
# upgrade takes effect without touching this table.
# --------------------------------------------------------------------------------------
VISUAL_PATCH_PX = 28
API_MAX_IMAGE_EDGE_PX = 8000

#: Models on the provider's HIGH-RESOLUTION tier (Claude 4.7 and later). Everything else —
#: including every model id this module does not recognise — uses the standard budget.
_HIGH_RESOLUTION_MODELS = frozenset({
    "claude-fable-5-1", "claude-fable-5", "claude-mythos-5-1", "claude-mythos-5",
    "claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7",
    "claude-sonnet-5-5", "claude-sonnet-5", "claude-haiku-5-5",
})
_HIGH_RESOLUTION_LONG_EDGE_PX, _HIGH_RESOLUTION_VISUAL_TOKENS = 2576, 4784
_STANDARD_LONG_EDGE_PX, _STANDARD_VISUAL_TOKENS = 1568, 1568


@dataclass(frozen=True)
class ImageBudget:
    """The provider's limits for one model: the long-edge cap, the visual-token cap, and
    the hard per-image dimension limit that applies to every model."""
    long_edge_px: int
    visual_tokens: int
    model: str | None = None
    tier: str = "standard"


def image_budget_for_model(model: str | None) -> ImageBudget:
    """The published image budget for `model`, or the STANDARD budget when the model is
    unknown — never a guess at a higher one."""
    if model in _HIGH_RESOLUTION_MODELS:
        return ImageBudget(_HIGH_RESOLUTION_LONG_EDGE_PX, _HIGH_RESOLUTION_VISUAL_TOKENS,
                           model=model, tier="high_resolution")
    return ImageBudget(_STANDARD_LONG_EDGE_PX, _STANDARD_VISUAL_TOKENS,
                       model=model, tier="standard")


def visual_tokens_for(width_px: int, height_px: int) -> int:
    """An image's cost in 28x28 px patches: ceil(w/28) * ceil(h/28)."""
    return math.ceil(width_px / VISUAL_PATCH_PX) * math.ceil(height_px / VISUAL_PATCH_PX)


def _region_rect_pt(page_box, region) -> tuple[float, float, float, float]:
    """`region` (normalised, TOP-LEFT origin) -> an absolute PDF rectangle in POINTS
    (left, bottom, right, top) inside `page_box`.

    The conversion is the one thing here that is easy to get silently wrong: PDF user
    space has its origin at the BOTTOM-left with y increasing UP, while every normalised
    box in this codebase (and every `pdftotext -bbox` coordinate) is top-left with y
    increasing DOWN. So y is mirrored about the page box, and the page box's own origin is
    added so a MediaBox that does not start at (0, 0) still converts correctly."""
    x0, y0, x1, y1 = region
    left = float(page_box.left) + x0 * float(page_box.width)
    right = float(page_box.left) + x1 * float(page_box.width)
    top = float(page_box.top) - y0 * float(page_box.height)
    bottom = float(page_box.top) - y1 * float(page_box.height)
    return (left, bottom, right, top)


def validate_region(region) -> tuple[float, float, float, float]:
    """A normalised region, or a ValueError saying exactly what is wrong with it.

    Fail-closed and total: a box that is not four finite numbers, does not have
    x0 < x1 and y0 < y1, or is not inside [0, 1] is refused rather than clamped. Clamping
    would silently read a different rectangle from the one asked for, and a crop that is
    not the crop the caller named is worse than no crop at all."""
    if not isinstance(region, (tuple, list)) or len(region) != 4:
        raise ValueError(
            f"region must be (x0, y0, x1, y1) in normalised MediaBox coordinates "
            f"(got {region!r})."
        )
    values = []
    for name, value in zip(("x0", "y0", "x1", "y1"), region):
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"region {name} must be a real number (got {value!r}).")
        value = float(value)
        if math.isnan(value) or math.isinf(value):
            raise ValueError(f"region {name} must be finite (got {value}).")
        values.append(value)
    x0, y0, x1, y1 = values
    if not x0 < x1 or not y0 < y1:
        raise ValueError(
            f"region must have x0 < x1 and y0 < y1 (got x0={x0}, y0={y0}, x1={x1}, y1={y1})."
        )
    if not (0.0 <= x0 and x1 <= 1.0 and 0.0 <= y0 and y1 <= 1.0):
        raise ValueError(
            f"region must lie inside the unit square [0, 1] (got {region!r}); a box outside "
            "the page would read pixels that are not on it."
        )
    return (x0, y0, x1, y1)


@dataclass(frozen=True)
class RegionRenderPlan:
    """What `render_region_to_png` will do, decided before anything is rendered — so the
    sizing is inspectable (and testable) without a PDF or a model call."""
    page_number: int
    region: tuple[float, float, float, float]
    rect_pt: tuple[float, float, float, float]
    dpi: int
    width_px: int
    height_px: int
    visual_tokens: int
    budget: ImageBudget


def plan_region_render(page_box, region, *, page_number: int = 1,
                       model: str | None = None) -> RegionRenderPlan:
    """The largest integer DPI whose render stays inside BOTH provider limits.

    The analytic estimate `sqrt(budget / (w_in/28 * h_in/28))` is only a starting point:
    patch counting rounds UP on each axis, so the estimate can land one patch over budget.
    The search therefore walks down from it and re-counts, which is exact rather than
    approximate. `page_box` is the PDF page's own MediaBox (points)."""
    region = validate_region(region)
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
        raise ValueError(f"page_number must be a positive integer (got {page_number!r}).")
    rect = _region_rect_pt(page_box, region)
    width_in = (rect[2] - rect[0]) / 72.0
    height_in = (rect[3] - rect[1]) / 72.0
    if width_in <= 0 or height_in <= 0:
        raise ValueError(f"region {region!r} is degenerate on this page (zero extent).")
    budget = image_budget_for_model(model)

    def pixels_at(candidate_dpi: int) -> tuple[int, int]:
        # CEIL, not round: the rasteriser rounds a crop's device rectangle UP, so the
        # conservative estimate is the one that is never smaller than what is produced.
        # A plan that under-predicted by one pixel could admit a dpi whose render lands a
        # patch over the token budget — exactly the silent downscale this exists to avoid.
        return (max(1, math.ceil(width_in * candidate_dpi)),
                max(1, math.ceil(height_in * candidate_dpi)))

    def fits(candidate_dpi: int) -> bool:
        width_px, height_px = pixels_at(candidate_dpi)
        if max(width_px, height_px) > API_MAX_IMAGE_EDGE_PX:
            return False
        if max(width_px, height_px) > budget.long_edge_px:
            return False
        return visual_tokens_for(width_px, height_px) <= budget.visual_tokens

    estimate = int(math.sqrt(budget.visual_tokens / ((width_in / 28.0) * (height_in / 28.0))))
    dpi = max(1, estimate + 2)
    while dpi > 1 and not fits(dpi):
        dpi -= 1
    if not fits(dpi):
        raise ValueError(
            f"region {region!r} ({width_in:.2f} x {height_in:.2f} in) cannot be rendered "
            f"within the {budget.tier} image budget even at 1 dpi."
        )
    width_px, height_px = pixels_at(dpi)
    return RegionRenderPlan(
        page_number=page_number, region=region, rect_pt=rect, dpi=dpi,
        width_px=width_px, height_px=height_px,
        visual_tokens=visual_tokens_for(width_px, height_px), budget=budget,
    )


def _region_pdf_bytes(filepath: str, plan: RegionRenderPlan) -> bytes:
    """One single-page PDF whose page is CROPPED to the region, so the renderer never
    rasterises the rest of the sheet.

    Cropping here — rather than rendering the whole page and cropping the image — is what
    makes a small region affordable at a high dpi: rendering a full A1 at the dpi a small
    crop can sustain would exceed the image library's own decompression limits (and waste
    the work). The bytes stay in memory; nothing is written to disk or to storage."""
    left, bottom, right, top = plan.rect_pt
    reader = PdfReader(filepath)
    if plan.page_number > len(reader.pages):
        raise ValueError(
            f"page {plan.page_number} does not exist in this document "
            f"({len(reader.pages)} page(s))."
        )
    writer = PdfWriter()
    writer.add_page(reader.pages[plan.page_number - 1])
    writer.pages[0].cropbox = RectangleObject([left, bottom, right, top])
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def render_region_to_png(filepath: str, page_number: int, region,
                         *, model: str | None = None) -> bytes:
    """Render ONE region of ONE page to a PNG, sized to `model`'s image budget.

    `region` is (x0, y0, x1, y1) normalised to the page's MediaBox with the origin at the
    TOP-LEFT, x increasing right and y increasing down — the same convention as
    `pdftotext -bbox`, so a box recorded from the text layer can be used here unchanged.
    Returns the PNG bytes; it never uploads, stores or records anything."""
    reader = PdfReader(filepath)
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1 \
            or page_number > len(reader.pages):
        # Checked HERE, before the page is indexed: an out-of-range page is a caller's
        # error and must read as one, not as an IndexError from deep inside pypdf.
        raise ValueError(
            f"page_number must be a page of this document — 1 to {len(reader.pages)} "
            f"(got {page_number!r})."
        )
    plan = plan_region_render(reader.pages[page_number - 1].mediabox,
                              region, page_number=page_number, model=model)
    images = convert_from_bytes(_region_pdf_bytes(filepath, plan), dpi=plan.dpi,
                                fmt="png", use_cropbox=True, first_page=1, last_page=1)
    if not images:
        raise SourceUnreadable(
            f"Could not render region {region!r} of page {page_number} from this PDF."
        )
    buffer = BytesIO()
    images[0].save(buffer, format="PNG")
    return buffer.getvalue()


def page_count_of(filepath: str) -> int | None:
    """How many pages the PDF document itself contains, or None.

    Milestone J15. This is the drawing set's own page count, read from the
    document — NOT the number of pages a run chose to render, and not the
    number it managed to analyse. `render_pages_to_png` above is capped by
    MAX_PDF_PAGES and silently returns fewer images when the document is
    longer than the cap, so the count of rendered pages cannot answer "was the
    whole drawing set read?" Only the document can.

    Deliberately total and fail-closed: an unreadable, encrypted, truncated or
    absent file returns None rather than raising. A page count that could not
    be established is a real answer — it is the answer "coverage cannot be
    proven" — and must not be allowed to abort an extraction whose pages were
    read successfully, nor to be replaced by a count that is merely available.
    """
    try:
        reader = PdfReader(filepath)
        count = len(reader.pages)
    except Exception:
        return None
    return count if count > 0 else None


def analyze_pdf_pages(
    filepath: str, user_id: str, project_id: str, drawing_id: str, max_pages: int,
    *, first_page: int = 1, store_page_image: bool = True,
) -> list[PageExtraction]:
    """
    Renders the pages, asks Claude what it sees, and returns the raw
    per-page results. `max_pages` pages are analysed starting at the
    1-based `first_page` (default 1: the drawing's first pages, as before);
    page numbers stay true — a later slice of the set reports its real
    page numbers. No matching, no validation, no database writes
    to engineering-data tables (page images ARE persisted here, since
    that's source-of-truth storage, not an engineering interpretation).

    `store_page_image=False` reads the pages without storing them again, for a
    caller that is re-reading pages it has already rendered and stored once
    (Milestone J17's single-page retry of a page whose response could not be
    parsed). This function stores each page's image BEFORE it asks the model
    about it, so every page it has ever analysed — a parse failure included —
    already has its stored image; storing it a second time would record one page
    of one drawing twice. The default keeps every existing caller's behaviour
    exactly as it was.
    """
    if not ANTHROPIC_API_KEY:
        raise ProviderNotConfigured(
            "PDF drawing analysis requires ANTHROPIC_API_KEY to be set on the API service. "
            "Get one at console.anthropic.com and add it as a Railway environment variable."
        )

    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    pages = render_pages_to_png(filepath, max_pages, first_page=first_page)
    if not pages:
        raise SourceUnreadable("Could not render any pages from this PDF.")

    results: list[PageExtraction] = []

    for page_num, page_bytes in enumerate(pages, start=first_page):
        if store_page_image:
            upload_page_image(user_id, project_id, drawing_id, page_num, page_bytes)

        b64_image = base64.standard_b64encode(page_bytes).decode("utf-8")
        response = client.messages.create(
            model=PDF_VISION_MODEL,
            max_tokens=8000,
            system=EXTRACTION_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_image}},
                    {"type": "text", "text": f"This is page {page_num} of the drawing set. Extract per the instructions."},
                ],
            }],
        )

        raw_text = "".join(block.text for block in response.content if block.type == "text")
        try:
            page_data = _extract_json(raw_text)
        except (json.JSONDecodeError, AttributeError):
            # A single unparseable page shouldn't kill the whole extraction —
            # record it as failed and keep going with the rest of the set.
            #
            # The failure is recorded WITH what the provider said about it and a bounded
            # prefix of what it said, because those are the only two facts that separate
            # a model answering badly from an answer that did not fit — and once this
            # branch was taken, nothing else about the response survived anywhere.
            # Neither is a reading: the page is still parse_failed, with no members and
            # no connections, exactly as before.
            results.append(PageExtraction(
                page_number=page_num,
                parse_failed=True,
                stop_reason=_stop_reason_of(response),
                raw_response_excerpt=raw_text[:DIAGNOSTIC_EXCERPT_CHARS],
            ))
            continue

        results.append(PageExtraction(
            page_number=page_num,
            drawing_number=page_data.get("drawing_number"),
            drawing_title=page_data.get("drawing_title"),
            revision=page_data.get("revision"),
            raw_members=page_data.get("members", []),
            raw_connections=page_data.get("connections", []),
            # L12 — the shape this reading was recovered from, read off the raw response.
            # Diagnosis only: it is not a contract key, the parser never consults it, and
            # nothing downstream may read it as engineering evidence.
            response_shape=_response_shape(raw_text),
        ))

    return results


def _reading_of_image(client, image_bytes: bytes, page_number: int, *,
                      source_region=None, prompt_note: str | None = None) -> PageExtraction:
    """ONE image -> ONE `PageExtraction` for the REGION path.

    It reuses the module's behaviour rather than restating it: the same
    `EXTRACTION_SYSTEM_PROMPT`, the same `_extract_json`, the same `_stop_reason_of` /
    `DIAGNOSTIC_EXCERPT_CHARS` / `_response_shape`, and the same `PageExtraction` shape
    with the same failure semantics (a parse failure is still `parse_failed=True` with no
    members and no connections, carrying the provider's own stop reason and a bounded
    excerpt).

    WHY IT IS PARALLEL TO `analyze_pdf_pages` RATHER THAN SHARED WITH IT, which is a real
    cost and not an oversight: the page path's failure branch is pinned IN SOURCE by
    `tests/test_real_world_l1_extraction_failure_observability.py`, which locates the
    branch by its `except (json.JSONDecodeError, AttributeError):` line and slices to the
    following `continue`. A shared helper cannot contain a `continue` (it is not a loop),
    so factoring the two together would break that accepted observability guard. Keeping
    the page path byte-identical and giving the region path its own reading is the
    conservative choice; if the guard is ever relaxed, these two should be merged.

    `prompt_note` is the sentence telling the model which image it is looking at: the page
    path's wording is UNCHANGED, while a region reading says which region, because a crop
    has no page furniture to orient by."""
    b64_image = base64.standard_b64encode(image_bytes).decode("utf-8")
    response = client.messages.create(
        model=PDF_VISION_MODEL,
        max_tokens=8000,
        system=EXTRACTION_SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_image}},
                {"type": "text", "text": prompt_note if prompt_note is not None
                 else f"This is page {page_number} of the drawing set. Extract per the instructions."},
            ],
        }],
    )

    raw_text = "".join(block.text for block in response.content if block.type == "text")
    try:
        page_data = _extract_json(raw_text)
    except (json.JSONDecodeError, AttributeError):
        # A single unparseable page shouldn't kill the whole extraction —
        # record it as failed and keep going with the rest of the set.
        #
        # The failure is recorded WITH what the provider said about it and a bounded
        # prefix of what it said, because those are the only two facts that separate
        # a model answering badly from an answer that did not fit — and once this
        # branch was taken, nothing else about the response survived anywhere.
        # Neither is a reading: the page is still parse_failed, with no members and
        # no connections, exactly as before.
        return PageExtraction(
            page_number=page_number,
            parse_failed=True,
            stop_reason=_stop_reason_of(response),
            raw_response_excerpt=raw_text[:DIAGNOSTIC_EXCERPT_CHARS],
            source_region=source_region,
        )

    return PageExtraction(
        page_number=page_number,
        drawing_number=page_data.get("drawing_number"),
        drawing_title=page_data.get("drawing_title"),
        revision=page_data.get("revision"),
        raw_members=page_data.get("members", []),
        raw_connections=page_data.get("connections", []),
        # L12 — the shape this reading was recovered from, read off the raw response.
        # Diagnosis only: it is not a contract key, the parser never consults it, and
        # nothing downstream may read it as engineering evidence.
        response_shape=_response_shape(raw_text),
        source_region=source_region,
    )


@dataclass(frozen=True)
class RegionRequest:
    """One region of one page to read: the REAL page number, and the region in normalised
    MediaBox coordinates (see `render_region_to_png`). `label` is optional caller-supplied
    provenance (e.g. a detail reference) and is never sent to the model as an answer."""
    page_number: int
    region: tuple[float, float, float, float]
    label: str | None = None

    def __post_init__(self) -> None:
        validate_region(self.region)
        if not isinstance(self.page_number, int) or isinstance(self.page_number, bool) \
                or self.page_number < 1:
            raise ValueError(
                f"page_number must be a positive integer (got {self.page_number!r})."
            )


def analyze_pdf_regions(filepath: str, requests, *, model: str | None = None,
                        client=None) -> list[PageExtraction]:
    """Read ONE REGION at a time, sized to `model`'s image budget.

    Every region is rendered, asked about and parsed by the module's single existing path
    (`_reading_of_image`), so a region reading is the same kind of object as a page
    reading — same prompt, same parser, same failure recording — carrying the same real
    `page_number` plus the `source_region` it came from. A region reading is therefore
    addressed by (page, region), and `source_region is None` still means "whole page".

    READ-ONLY BY CONSTRUCTION. This function never calls `upload_page_image`, never writes
    a database row and never writes a file: the rendered crop lives in memory for the
    duration of one request. It is deliberately NOT called from `app/pipeline.py` — the
    page path there is unchanged, and nothing about production extraction changes because
    this exists.

    `client` is an injection seam for tests (default: a real client). `model` selects the
    image budget; it defaults to the configured model."""
    if not ANTHROPIC_API_KEY and client is None:
        raise ProviderNotConfigured(
            "PDF drawing analysis requires ANTHROPIC_API_KEY to be set on the API service. "
            "Get one at console.anthropic.com and add it as a Railway environment variable."
        )
    requests = list(requests)
    resolved_model = model if model is not None else PDF_VISION_MODEL
    reader = PdfReader(filepath)
    if client is None:
        client = Anthropic(api_key=ANTHROPIC_API_KEY)

    results: list[PageExtraction] = []
    for request in requests:
        if request.page_number > len(reader.pages):
            raise ValueError(
                f"page {request.page_number} does not exist in this document "
                f"({len(reader.pages)} page(s))."
            )
        image_bytes = render_region_to_png(
            filepath, request.page_number, request.region, model=resolved_model,
        )
        note = (
            f"This is a CROP of one detail from page {request.page_number} of the drawing "
            "set — it is not the whole page, and no other part of that page is shown. "
            "Extract per the instructions, and report only what is visible in this crop."
        )
        results.append(_reading_of_image(
            client, image_bytes, request.page_number,
            source_region=validate_region(request.region), prompt_note=note,
        ))
    return results
